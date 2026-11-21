"""Tests for the reconciliation gate and the directional check.

This component has no backtest and never will: 23 days of measured truth
cannot validate a six-month forecast. So `validated` is permanently false and
the gate is a reconciliation — does our independently-built balance agree
with NAGF's measurement, to within NAGF's own unclosed residual.
"""
import json

import pandas as pd
import pytest

from reconcile import binding_hit_rate, reconcile, summary


def _dispatch(net_exports=21.836):
    """Six months at a single export level, as the live dispatch runs."""
    index = pd.period_range("2026-12", periods=6, freq="M")
    return pd.DataFrame(
        {
            "wants_to_leave": net_exports,
            "capacity": 25.254,
            "net_exports": net_exports,
            "constrained_volume": 0.0,
            "curtailed_supply": 0.0,
            "binding": False,
        },
        index=index,
    )


NAGF = {"exports_bcf_d": 19.471, "residual_share": 0.080}


# --- the gate ---------------------------------------------------------------


def test_the_tolerance_is_nagfs_own_residual():
    """The reference does not balance: +1.758 Bcf/d, 8.0% of supply. A
    tighter tolerance than the source supports manufactures failures."""
    assert reconcile(_dispatch(), NAGF)["tolerance"] == pytest.approx(0.080, abs=0.001)


def test_the_measurement_is_put_on_a_dry_basis_before_comparing():
    """NAGF measures its own reporting universe. Comparing a dry-gas balance
    against it directly is what produced the original 50% 'discrepancy'."""
    r = reconcile(_dispatch(), NAGF)
    assert r["nagf_dry_equivalent_bcf_d"] == pytest.approx(19.471 / 0.927, abs=0.01)


def test_the_dry_basis_balance_closes_within_that_tolerance():
    """Our 21.836 against NAGF's 21.00 dry-equivalent: ~4%, inside 8%."""
    r = reconcile(_dispatch(), NAGF)
    assert r["gap_share"] < r["tolerance"]
    assert r["passes"]


def test_a_wet_basis_balance_would_fail_the_gate():
    """The regression guard for the bug this component was built to catch:
    29.25 Bcf/d of marketed-basis exports against a 21.00 measurement."""
    r = reconcile(_dispatch(net_exports=29.25), NAGF)
    assert not r["passes"]
    assert r["gap_share"] > 0.30


def test_the_gate_reports_the_gap_in_both_units():
    r = reconcile(_dispatch(), NAGF)
    assert r["gap_bcf_d"] == pytest.approx(21.836 - 19.471 / 0.927, abs=0.01)


# --- the directional check --------------------------------------------------


def _basis():
    """Near-dated monthly Waha basis over the sample, $/MMBtu. The spring
    2026 collapse is the thing a binding indicator has to see."""
    return pd.Series(
        {
            pd.Period("2026-01", "M"): -3.47, pd.Period("2026-02", "M"): -4.02,
            pd.Period("2026-03", "M"): -4.66, pd.Period("2026-04", "M"): -5.74,
            pd.Period("2026-05", "M"): -5.51, pd.Period("2026-06", "M"): -3.11,
            pd.Period("2026-07", "M"): -1.47, pd.Period("2026-08", "M"): -1.14,
        }
    )


def _never_binds():
    index = _basis().index
    return pd.DataFrame({"binding": False, "constrained_volume": 0.0}, index=index)


def _binds_in_spring():
    index = _basis().index
    frame = pd.DataFrame({"binding": False, "constrained_volume": 0.0}, index=index)
    for month in ("2026-04", "2026-05"):
        frame.loc[pd.Period(month, "M"), ["binding", "constrained_volume"]] = [True, 1.2]
    return frame


def test_an_indicator_that_never_fires_is_reported_as_such():
    """A capacity series that never binds cannot explain a basis that
    collapsed to -5.74. Saying so is the finding."""
    hits = binding_hit_rate(_never_binds(), _basis())
    assert hits["binding_months"] == 0
    assert hits["worst_basis_months_flagged"] == 0
    assert not hits["explains_the_collapse"]


def test_the_check_flags_the_spring_collapse_when_the_indicator_fires():
    hits = binding_hit_rate(_binds_in_spring(), _basis())
    assert hits["worst_basis_months_flagged"] >= 1
    assert hits["explains_the_collapse"]


def test_the_two_worst_basis_months_are_the_ones_checked():
    """2026-04 at -5.74 and 2026-05 at -5.51 are the sample's worst."""
    hits = binding_hit_rate(_never_binds(), _basis())
    assert set(hits["worst_basis_months"]) == {"2026-04", "2026-05"}


def test_the_sample_size_travels_with_the_result():
    """35 monthly observations and no holdout. A hit rate quoted without
    its sample reads as evidence it is not."""
    hits = binding_hit_rate(_never_binds(), _basis())
    assert hits["months"] == len(_basis())
    assert hits["holdout"] is False


def test_the_seasonal_benchmark_is_carried_so_the_comparison_is_not_lost():
    """The bar is not zero -- a spring dummy alone explains R2 0.388 of
    detrended basis, and headroom managed 0.029. An indicator that does not
    beat the dummy has not earned its data."""
    hits = binding_hit_rate(_never_binds(), _basis())
    assert hits["seasonal_dummy_r2"] == pytest.approx(0.388, abs=0.001)
    assert hits["headroom_regression_r2"] == pytest.approx(0.029, abs=0.001)


# --- the summary ------------------------------------------------------------


def test_validated_stays_false():
    """Permanently. There is no measured series to score against, and the
    reconciliation gate is not a backtest."""
    s = summary(_dispatch(), NAGF, _never_binds(), _basis())
    assert s["validated"] is False
    assert "reconciliation" in s["validated_reason"].lower()


def test_the_summary_records_what_cannot_be_observed():
    s = summary(_dispatch(), NAGF, _never_binds(), _basis())
    assert s["capacity_observable_share"] < 0.30
    assert s["nagf_residual_share"] == pytest.approx(0.080, abs=0.001)


def test_the_summary_is_json_serialisable():
    json.dumps(summary(_dispatch(), NAGF, _never_binds(), _basis()))


# --- the written file -------------------------------------------------------


def _write(tmp_path):
    import forecast

    return forecast.write_summary(
        tmp_path / "summary.json", _dispatch(), NAGF, _never_binds(), _basis()
    )


def test_the_written_summary_says_validated_is_false(tmp_path):
    """A consumer reads the file, not the dict. The file has to say it."""
    assert json.loads(_write(tmp_path).read_text())["validated"] is False


def test_the_written_summary_carries_the_directional_result(tmp_path):
    """The negative finding has to survive to the file, or it is not
    published at all -- a mechanism that could not be demonstrated and a
    summary that is silent about it read as a mechanism that works."""
    written = json.loads(_write(tmp_path).read_text())
    assert written["directional_check"]["binding_months"] == 0
    assert written["directional_check"]["explains_the_collapse"] is False
    assert written["reconciliation"]["passes"] is True


# --- the benchmark literals (I7) --------------------------------------------


def test_the_regression_window_travels_with_the_r2_values():
    """The two R2 figures are literals measured on 2023-10..2026-08, sitting
    in the same dict as `months`, which IS computed from the input. Called on
    a different sample they would have read as that sample's result."""
    hits = binding_hit_rate(_never_binds(), _basis())
    assert hits["regression_window"] == "2023-10..2026-08"


def test_the_sample_is_flagged_when_it_is_not_the_measured_window():
    hits = binding_hit_rate(_never_binds(), _basis())
    assert hits["sample_matches_regression_window"] is False


def test_the_verdict_against_the_seasonal_dummy_is_answered_not_null():
    """0.029 against 0.388 makes the answer determinate. `null` reads as
    'not computed' where the honest value is 'no'."""
    hits = binding_hit_rate(_never_binds(), _basis())
    assert hits["beats_the_seasonal_dummy"] is False
