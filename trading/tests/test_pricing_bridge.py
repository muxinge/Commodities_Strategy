"""The pricing bridge: the risk model's forecast now comes from pricing/.

These tests bind the LIVE package, trading/waha_spread_system/src. Stale parallel
copies of the same modules exist at trading/src and trading/src_manual_backup, so
the path order below plus test_the_tests_read_the_live_package keep this file
pointed at the live one instead of silently passing against a backup.
"""

import inspect
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = REPO_ROOT / "trading" / "waha_spread_system"
# trading/ is APPENDED, never inserted: trading/ contains a stale src/ package and
# prepending it would let `from src import ...` resolve to the stale copy.
for entry in (str(REPO_ROOT), str(REPO_ROOT / "trading")):
    if entry not in sys.path:
        sys.path.append(entry)
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from pricing import contract  # noqa: E402

import pricing_bridge  # noqa: E402
from pricing_bridge import (PricingCoverageError, backtest_metrics,  # noqa: E402
                            forecast_source_label, load_pricing_forecast,
                            pricing_periods, spread_forecast,
                            stress_scenarios_from_pricing)

from src import step00_settings as S  # noqa: E402
from src import step03_pricing_model as step03  # noqa: E402
from src import step04_trading_signals as step04  # noqa: E402
from src import step05_risk_model as step05  # noqa: E402

# The columns steps 05-08 actually read out of the 45 in signals.csv. Every one of
# these must exist AND be populated, or the risk model breaks on a hole.
SIGNALS_COLUMNS_REQUIRED_BY_RISK = [
    "base_filters_pass", "candidate", "cost_method", "decision_time", "direction",
    "far_contract_id", "far_delivery_month", "filter_reasons", "forecast_date",
    "forecast_spread_usd_per_mmbtu", "latest_exit_date", "liquidity_status",
    "n_spread_error_observations", "near_contract_id", "near_delivery_month",
    "net_benefit_usd_per_mmbtu", "projected_change_usd_per_mmbtu",
    "recommendation_id", "round_trip_cost_usd_per_mmbtu", "signal_score", "source",
    "spread_rmse_usd_per_mmbtu", "spread_usd_per_mmbtu", "target_date",
]

_RUN_CACHE: dict = {}


def _pipeline_state() -> dict:
    """Run step02 -> step05 once and reuse it; a real run, not a stub."""
    if "state" not in _RUN_CACHE:
        from src import step02_load_and_check_data as step02
        state = step02.main()
        state = step03.main(state)
        state = step04.main(state)
        _RUN_CACHE["state"] = step05.main(state)
    return _RUN_CACHE["state"]


def build_signals_from_pricing() -> pd.DataFrame:
    """The signals table steps 05-08 consume, built from the pricing forecast."""
    return _pipeline_state()["signals"]


def test_the_tests_read_the_live_package():
    """A pass against trading/src or src_manual_backup would prove nothing."""
    for module in (S, step03, step04, step05):
        assert Path(module.__file__).resolve().parent == PACKAGE_ROOT / "src"
    assert Path(pricing_bridge.__file__).resolve() == REPO_ROOT / "trading" / "pricing_bridge.py"


def test_the_bridge_reads_the_pricing_contract_not_a_fixture():
    """The fixture used `series` with HenryHub/WahaBasis/WahaOutright and
    carried `unit` and `synthetic` columns. The live contract uses
    `component` with WahaNetback/WahaNetbackBasis and has neither. The
    bridge reads the live contract."""
    frame = load_pricing_forecast("waha_netback")
    assert set(frame.scenario) == set(contract.SCENARIOS)
    assert len(frame) == 9 * frame.delivery_month.nunique()


def test_the_bridge_reads_the_competing_model_through_the_same_door():
    """waha_price is the other live component. Same contract, same shape."""
    frame = load_pricing_forecast("waha_price")
    assert set(frame.scenario) == set(contract.SCENARIOS)
    assert len(frame) == 9 * frame.delivery_month.nunique()
    assert frame["basis_usd_per_mmbtu"].notna().all()
    assert frame["outright_usd_per_mmbtu"].notna().all()


def test_the_bridge_refuses_the_retired_fixture_schema():
    """pricing/pricing-output-fixture/ used `series`, `unit` and `synthetic` and
    carried a HenryHub series we no longer emit. Asking for it must fail loudly
    rather than quietly return the fixture's shape."""
    with pytest.raises(ValueError):
        load_pricing_forecast("pricing-output-fixture")


def test_all_nine_scenarios_survive_the_join():
    """Review Focus 4: nine in, nine out, none dropped or doubled."""
    rows = stress_scenarios_from_pricing("2026-12", "2027-01")
    assert len(rows) == 9
    assert rows.scenario_name.nunique() == 9
    assert set(rows.scenario_name) == set(contract.SCENARIOS)


def test_the_stress_table_keeps_the_schema_the_risk_model_validates():
    """step05.validate_scenarios reads three named fields; scenario_variants reads
    scenario_name and basis_for_numbers. The pricing-derived table is a drop-in."""
    rows = stress_scenarios_from_pricing("2026-12", "2027-01")
    expected = ["scenario_name", "near_month_shock_usd_per_mmbtu",
                "far_month_shock_usd_per_mmbtu", "exit_cost_multiplier",
                "basis_for_numbers", "source"]
    assert list(rows.columns) == expected
    assert step05.validate_scenarios({"stress_scenarios": rows}, 1.0) == ""


def test_a_stress_row_is_the_scenario_minus_base():
    """The shock the risk model wants IS our scenario deviation. base is
    therefore a zero shock, and that row proves the arithmetic."""
    rows = stress_scenarios_from_pricing("2026-12", "2027-01").set_index("scenario_name")
    assert rows.at["base", "near_month_shock_usd_per_mmbtu"] == pytest.approx(0.0, abs=1e-9)
    assert rows.at["base", "far_month_shock_usd_per_mmbtu"] == pytest.approx(0.0, abs=1e-9)


def test_the_shocks_are_the_published_scenario_deviations_not_a_chosen_number():
    """Derived, never typed: recompute one shock straight off the contract CSV."""
    published = load_pricing_forecast("waha_netback").set_index(["delivery_month", "scenario"])
    rows = stress_scenarios_from_pricing("2026-12", "2027-01").set_index("scenario_name")
    for scenario in contract.SCENARIOS:
        near = (published.at[("2026-12", scenario), "basis_usd_per_mmbtu"]
                - published.at[("2026-12", "base"), "basis_usd_per_mmbtu"])
        far = (published.at[("2027-01", scenario), "basis_usd_per_mmbtu"]
               - published.at[("2027-01", "base"), "basis_usd_per_mmbtu"])
        assert rows.at[scenario, "near_month_shock_usd_per_mmbtu"] == pytest.approx(near)
        assert rows.at[scenario, "far_month_shock_usd_per_mmbtu"] == pytest.approx(far)


def test_the_shocks_are_in_dollars_per_mmbtu_not_per_contract():
    """Review Focus 1. A shock multiplied by 2,500 would show up as a
    plausible-looking number and be wrong by the contract size."""
    rows = stress_scenarios_from_pricing("2026-12", "2027-01")
    assert rows[["near_month_shock_usd_per_mmbtu",
                 "far_month_shock_usd_per_mmbtu"]].abs().max().max() < 5.0


def test_the_provenance_says_which_model_and_which_run():
    rows = stress_scenarios_from_pricing("2026-12", "2027-01")
    assert rows.basis_for_numbers.str.contains("waha_netback").all()
    assert not rows.basis_for_numbers.str.contains("fictional").any()


def test_the_provenance_is_neither_synthetic_nor_a_real_vendor():
    """A forecast our model produced over synthetic market prices is neither
    SYNTHETIC nor a vendor print. Reusing either label is the lie this guards."""
    label = forecast_source_label("waha_netback")
    assert "PRICING MODEL" in label
    assert "waha_netback" in label
    assert "SYNTHETIC" not in label.upper()
    for vendor in ("IFERC", "NYMEX", "PLATTS", "ARGUS", "ICE", "CME", "NGTXOASI"):
        assert vendor not in label.upper()
    rows = stress_scenarios_from_pricing("2026-12", "2027-01")
    assert (rows["source"] == label).all()


def test_the_bridge_refuses_a_delivery_month_the_pricing_model_never_published():
    """The pricing horizon stops at 2027-05. A June contract has no forecast and
    must raise, not silently borrow the nearest month."""
    assert "2027-06" not in pricing_periods("waha_netback")
    with pytest.raises(PricingCoverageError):
        spread_forecast("2027-06", "2027-07", "waha_netback")


def test_the_spread_forecast_is_the_two_published_basis_levels():
    """A calendar spread on a basis contract is the difference of the two
    published basis levels; nothing here is refitted on the trading side."""
    published = load_pricing_forecast("waha_netback").set_index(["delivery_month", "scenario"])
    forecast = spread_forecast("2026-12", "2027-01", "waha_netback")
    expected = (published.at[("2026-12", "base"), "basis_usd_per_mmbtu"]
                - published.at[("2027-01", "base"), "basis_usd_per_mmbtu"])
    assert forecast["forecast_spread_usd_per_mmbtu"] == pytest.approx(expected)
    assert forecast["near_forecast_usd_per_mmbtu"] == pytest.approx(
        published.at[("2026-12", "base"), "basis_usd_per_mmbtu"])


def test_the_spread_rmse_is_the_nine_scenario_envelope():
    """spread_rmse_usd_per_mmbtu no longer comes from matured errors. It is the
    root-mean-square deviation of the nine published scenario spreads from base."""
    published = load_pricing_forecast("waha_netback").set_index(["delivery_month", "scenario"])
    spreads = {s: (published.at[("2026-12", s), "basis_usd_per_mmbtu"]
                   - published.at[("2027-01", s), "basis_usd_per_mmbtu"])
               for s in contract.SCENARIOS}
    deviations = np.array([spreads[s] - spreads["base"] for s in contract.SCENARIOS])
    forecast = spread_forecast("2026-12", "2027-01", "waha_netback")
    assert forecast["spread_rmse_usd_per_mmbtu"] == pytest.approx(
        float(np.sqrt(np.mean(deviations ** 2))))
    assert forecast["n_scenarios"] == len(contract.SCENARIOS)
    assert forecast["spread_rmse_usd_per_mmbtu"] > 0


def test_the_envelope_is_carried_beside_the_models_own_published_error():
    """The envelope carries capacity uncertainty and none of the model's own mean
    error, so it understates the real thing. The bridge READS the component's
    published backtest instead of typing a number, and carries both."""
    metrics = backtest_metrics("waha_netback")
    assert metrics["n"] > 0 and metrics["rmse"] > 0
    forecast = spread_forecast("2026-12", "2027-01", "waha_netback")
    assert forecast["model_backtest_rmse_usd_per_mmbtu"] == pytest.approx(metrics["rmse"])
    assert forecast["n_backtest_months"] == metrics["n"]
    assert forecast["spread_rmse_usd_per_mmbtu"] < forecast["model_backtest_rmse_usd_per_mmbtu"]
    assert forecast["uncertainty_caveat"]


def test_the_module_docstring_does_not_launder_the_forecast():
    """The bridge imports a model that is not validated and loses to the market's
    own forward. The docstring must say so and cite where the figures live."""
    text = pricing_bridge.__doc__
    assert "not validated" in text.lower()
    assert "pricing/waha_netback/README.md" in text
    assert "metrics.json" in text
    assert "understate" in text.lower()


def test_the_risk_models_own_forecast_is_gone():
    """The partner's instruction: delete the overlapping part. step03's
    OLS price model is replaced, not left beside ours for someone to pick."""
    source = (REPO_ROOT / "trading/waha_spread_system/src/step03_pricing_model.py").read_text()
    assert "fit_ols" not in source
    assert "PRICING_FEATURES" not in source


def test_the_deleted_forecast_leaves_no_unread_machinery_behind():
    """An unread helper is a forecast somebody re-enables. fit_ols, predict_ols,
    the training-row filter and their settings were read ONLY by step03."""
    from src import step01_helpers as H
    for name in ("fit_ols", "predict_ols", "eligible_training_rows"):
        assert not hasattr(H, name), name
    for name in ("PRICING_FEATURES", "MIN_TRAINING_ROWS_PER_PREDICTOR",
                 "MIN_SPREAD_ERROR_OBSERVATIONS"):
        assert not hasattr(S, name), name


def test_step04_no_longer_estimates_uncertainty_from_matured_errors():
    """The forecast half is the pricing model's; the matured-error RMSE it
    replaced must not survive beside it."""
    source = inspect.getsource(step04)
    assert "_past_rmse" not in source
    assert "MIN_SPREAD_ERROR_OBSERVATIONS" not in source
    assert "spread_forecast" in source


def test_every_column_steps_05_to_08_read_is_still_populated():
    """Review Focus 2. Deleting the forecast must not leave a hole in the
    45-column signals contract that the risk model consumes."""
    signals = build_signals_from_pricing()
    assert not signals.empty
    for column in SIGNALS_COLUMNS_REQUIRED_BY_RISK:
        assert column in signals.columns
        assert signals[column].notna().all(), column


def test_the_signals_carry_the_pricing_runs_provenance():
    """A reader of signals.csv must be able to tell which pricing run produced
    the forecast, and that it is a model output rather than a market print."""
    signals = build_signals_from_pricing()
    assert signals["forecast_source"].notna().all()
    assert signals["forecast_source"].str.contains("PRICING MODEL").all()
    assert signals["pricing_issued_at"].notna().all()
    assert signals["pricing_source_vintage"].notna().all()


def test_the_desk_target_caps_the_approved_size():
    """CARRIED FINDING from Task 1: TARGET_LEG_MMBTU was defined and read by
    nothing, so size_search approved 56-67 contracts against a 40-contract
    target. The approved size is now min(risk-permitted, desk target)."""
    summary = _pipeline_state()["risk_summary"]
    assert not summary.empty
    target_units = S.TARGET_LEG_MMBTU / S.CONTRACT_MULTIPLIER_MMBTU
    assert summary["max_units"].max() <= target_units
    # and the cap must actually be what bound, not a coincidence of the budget
    assert summary["risk_permitted_units"].max() > target_units
    assert summary["desk_target_units"].eq(target_units).all()
    capped = summary[summary["max_units"] == target_units]
    assert capped["risk_reason"].str.contains("desk target").all()


def test_the_cap_is_read_from_the_contracts_own_multiplier():
    """TARGET_LEG_MMBTU is MMBtu per leg, not contracts. Dividing by the wrong
    multiplier is a size error of 2,500x, so it comes from contract metadata."""
    from src import step01_helpers as H
    assert H.desk_target_units(S.CONTRACT_MULTIPLIER_MMBTU) == int(
        S.TARGET_LEG_MMBTU // S.CONTRACT_MULTIPLIER_MMBTU)
    # half-size contracts mean twice the units for the same MMBtu per leg
    assert H.desk_target_units(S.CONTRACT_MULTIPLIER_MMBTU / 2) == 2 * int(
        S.TARGET_LEG_MMBTU // S.CONTRACT_MULTIPLIER_MMBTU)
    assert H.desk_target_units(0) == 0
    assert H.desk_target_units(float("nan")) == 0
