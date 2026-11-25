"""Tests for risk/risk_measurement. Run from the repo root:
    python -m pytest risk/tests/test_risk_measurement.py -q
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

RISK_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RISK_DIR))

from risk_measurement import core as R  # noqa: E402
from risk_measurement.__main__ import main as cli_main  # noqa: E402


@pytest.fixture
def prices():
    rng = np.random.default_rng(0)
    dates = pd.bdate_range("2024-01-01", periods=300)
    common = rng.normal(0, 0.05, len(dates))
    a = -1.0 + np.cumsum(common + rng.normal(0, 0.02, len(dates)))
    b = -0.8 + np.cumsum(0.9 * common + rng.normal(0, 0.02, len(dates)))
    c = -0.5 + np.cumsum(rng.normal(0, 0.04, len(dates)))
    return pd.DataFrame({"A": a, "B": b, "C": c}, index=dates)


@pytest.fixture
def positions():
    return pd.DataFrame({"position_id": ["AB", "C"], "near_contract_id": ["A", "C"],
                         "far_contract_id": ["B", "A"], "direction": [-1, 1], "units": [40, 10]})


def test_units_are_consistent(prices, positions):
    legs = R.position_legs(positions)
    u = R.position_units(legs, prices)
    ab_near = u[(u.position_id == "AB") & (u.leg == "near")].iloc[0]
    assert ab_near.contracts == -40
    assert ab_near.mmbtu == -100_000
    assert ab_near.pnl_per_tick_usd == pytest.approx(-1_000)
    assert ab_near.dollar_exposure_usd == pytest.approx(-100_000 * prices["A"].iloc[-1])
    # a calendar spread is flat outright: legs cancel per $0.01 parallel move
    assert u[u.position_id == "AB"].pnl_per_tick_usd.sum() == 0


def test_rolling_vol_windows(prices):
    v = R.rolling_volatility(prices)
    assert set(v.window) == {30, 60, 120}
    last = v[(v.contract_id == "A") & (v.window == 60)].iloc[-1]
    assert last.daily_vol_usd_per_mmbtu == pytest.approx(prices["A"].diff().tail(60).std())


def test_portfolio_vol_matches_replayed_pnl_and_contributions_sum(prices, positions):
    u = R.position_units(R.position_legs(positions), prices)
    cov, corr, chg = R.covariance_matrix(prices, ["A", "B", "C"], lookback=120)
    assert np.allclose(np.diag(corr), 1)
    w = R.net_exposure(u)
    sigma = R.portfolio_volatility(w, cov)
    assert sigma == pytest.approx(R.pnl_history(w.reindex(cov.index), chg).std())
    s, by_c, by_p = R.risk_contributions(u, cov)
    assert by_c.component_vol_usd.sum() == pytest.approx(s)
    assert by_p.component_vol_usd.sum() == pytest.approx(s)
    assert by_p.pct_of_portfolio_vol.sum() == pytest.approx(1)


def test_var_es_ordering(prices, positions):
    rep = R.run_risk(prices, positions)
    for r in rep.var_es.itertuples():
        assert r.historical_es_usd >= r.historical_var_usd > 0
        assert r.parametric_es_usd > r.parametric_var_usd > 0
    v95, v99 = rep.var_es.parametric_var_usd
    assert v99 / v95 == pytest.approx(2.326348 / 1.644854, rel=1e-5)
    assert v95 == pytest.approx(1.644854 * rep.portfolio_vol_usd, rel=1e-5)


def test_horizon_scales_by_sqrt_time(prices, positions):
    one = R.run_risk(prices, positions, horizon_days=1).var_es
    ten = R.run_risk(prices, positions, horizon_days=10).var_es
    assert (ten.parametric_var_usd / one.parametric_var_usd).to_numpy() == pytest.approx(np.sqrt(10))


def test_signal_buckets_monotone_passes():
    scores = np.repeat([0.25, 0.75, 1.25, 1.75, 2.5], 10)
    pnl = scores * 1000 + np.tile(np.linspace(-50, 50, 10), 5)
    res = R.signal_bucket_table(pd.DataFrame({"signal_score": -scores,
                                              "forward_pnl_after_costs_usd": pnl}))
    assert list(res.table.trades) == [10] * 5
    assert not res.review_required


def test_signal_buckets_flag_when_stronger_does_not_earn_more():
    scores = np.repeat([0.25, 0.75, 1.25, 1.75, 2.5], 10)
    pnl = np.repeat([500, 800, 300, 200, 100], 10).astype(float)
    res = R.signal_bucket_table(pd.DataFrame({"signal_score": scores,
                                              "forward_pnl_after_costs_usd": pnl}))
    assert res.review_required
    assert any("falls" in r for r in res.reasons)
    assert "REVIEW REQUIRED" in R.RiskReport(
        pd.Timestamp("2024-01-01"), pd.DataFrame({"mmbtu": [0], "pnl_per_tick_usd": [0]}),
        None, None, None, 0.0, None, pd.DataFrame(columns=["position_id", "component_vol_usd",
                                                           "pct_of_portfolio_vol", "standalone_vol_usd"]),
        pd.DataFrame(columns=["confidence"]), 0, res).summary()


def test_bucket_edges_are_left_closed():
    res = R.signal_bucket_table(pd.DataFrame({"signal_score": [0.5, 1.0, 2.0],
                                              "forward_pnl_after_costs_usd": [1, 2, 3]}), min_trades=1)
    assert list(res.table.trades) == [0, 1, 1, 0, 1]


def test_forward_pnl_from_signals(prices):
    sig = pd.DataFrame({"forecast_date": [prices.index[10]], "target_date": [prices.index[30]],
                        "near_contract_id": ["A"], "far_contract_id": ["B"], "direction": [-1],
                        "signal_score": [-1.2], "round_trip_cost_usd_per_mmbtu": [0.1]})
    t = R.forward_pnl_from_signals(sig, prices, units=40)
    spread = prices["A"] - prices["B"]
    expected = -(spread.iloc[30] - spread.iloc[10]) * 100_000 - 0.1 * 100_000
    assert t.forward_pnl_after_costs_usd.iloc[0] == pytest.approx(expected)


def test_cli_runs_on_repo_sample_data(tmp_path):
    cli_main(["--out", str(tmp_path)])
    for f in ["var_es.csv", "correlation.csv", "signal_buckets.csv", "risk_contribution_by_position.csv",
              "position_units.csv", "volatility_rolling.csv", "summary.txt"]:
        assert (tmp_path / f).exists(), f
    assert "SYNTHETIC" in (tmp_path / "summary.txt").read_text(encoding="utf-8")
