"""Tests that the net-storage forecast emits the shared output contract.

Run (from pricing/net-storage/): .venv/bin/python -m pytest tests -q
"""
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

# `contract.py` lives in pricing/, two levels up from this test file
# (tests -> net-storage -> pricing). Mirrors the bootstrap in
# pricing/tests/conftest.py. conftest.py in this directory already puts
# src/ on sys.path for `forecast`.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contract import SCENARIOS, CORE_COLUMNS, ContractError, validate  # noqa: E402
from forecast import to_contract  # noqa: E402

TODAY = date(2026, 11, 13)

# Native shape, as produced by `_long_format(scenario_table(...), ...)`:
# component/month/scenario/value(Bcf)/unit/sign_convention/method/issued/
# curve_as_of. Deliberately starts at "2026-11" (today's bom month) so the
# contract horizon (2026-11 bom + 2026-12..2027-05) is fully covered without
# needing a fill, except we drop "2027-05" below to exercise the nearest-
# month backfill required by ambiguity 5.
_MONTHS_BCF = {
    # month: (mean, worst, best, p05, p25, p50, p75, p95), all Bcf/month,
    # sign convention positive = injection. May is an injection month.
    "2026-11": (-40, -70, -10, -65, -50, -40, -30, -15),
    "2026-12": (-55, -85, -20, -80, -65, -55, -45, -25),
    "2027-01": (-60, -90, -25, -85, -70, -60, -50, -30),
    "2027-02": (-50, -80, -15, -75, -60, -50, -40, -20),
    "2027-03": (10, -15, 40, -10, 2, 10, 20, 35),
    "2027-04": (45, 15, 75, 20, 35, 45, 55, 70),
    # 2027-05 intentionally omitted from the native frame.
}
_LABELS = ("mean", "worst", "best", "p05", "p25", "p50", "p75", "p95")


def _native_storage_rows():
    rows = []
    for month, values in _MONTHS_BCF.items():
        for label, value in zip(_LABELS, values):
            rows.append(dict(
                component="NetStorage", month=month, scenario=label,
                value=float(value), unit="Bcf",
                sign_convention="positive = net injection (storage as demand)",
                method="rolling_intrinsic", issued="2026-11-13",
                curve_as_of="2026-11-10",
            ))
    return pd.DataFrame(rows)


NATIVE_STORAGE = _native_storage_rows()


def test_net_storage_sign_convention_is_positive_for_injection():
    f = to_contract(NATIVE_STORAGE, TODAY)
    inject = f[(f.period == "2027-05") & (f.scenario == "base")].value.iloc[0]
    assert inject > 0  # May is an injection month


def test_net_storage_values_are_bcf_per_day_not_bcf_per_month():
    f = to_contract(NATIVE_STORAGE, TODAY)
    validate(f, "NetStorage")  # magnitude band catches Bcf/month


def test_net_storage_emits_only_the_netstorage_component_and_no_total():
    f = to_contract(NATIVE_STORAGE, TODAY)
    assert set(f.component) == {"NetStorage"}


def test_net_storage_core_columns_in_order():
    f = to_contract(NATIVE_STORAGE, TODAY)
    assert list(f.columns[: len(CORE_COLUMNS)]) == list(CORE_COLUMNS)


def test_net_storage_all_nine_scenarios_present():
    f = to_contract(NATIVE_STORAGE, TODAY)
    assert set(f.scenario) == set(SCENARIOS)


def test_net_storage_warm_cold_and_production_scenarios_repeat_base():
    f = to_contract(NATIVE_STORAGE, TODAY)
    row = f[f.period == "2026-12"].set_index("scenario").value
    for scenario in ("warm", "cold", "high_production", "low_production"):
        assert row[scenario] == pytest.approx(row["base"])


def test_net_storage_bcf_per_month_divided_by_days_in_month():
    f = to_contract(NATIVE_STORAGE, TODAY)
    base_dec = f[(f.period == "2026-12") & (f.scenario == "base")].value.iloc[0]
    assert base_dec == pytest.approx(-55 / 31, abs=1e-6)  # December has 31 days


def test_net_storage_missing_month_is_filled_from_nearest_available_and_noted():
    """2027-05 has no native row; it must be backfilled from the nearest
    available native month (2027-04), not invented."""
    f = to_contract(NATIVE_STORAGE, TODAY)
    row = f[(f.period == "2027-05") & (f.scenario == "base")]
    assert len(row) == 1
    assert row.value.iloc[0] == pytest.approx(45 / 30)  # April's base, April has 30 days
    assert "2027-04" in row.method.iloc[0]


def test_net_storage_daily_periods_repeat_the_owning_months_value():
    f = to_contract(NATIVE_STORAGE, TODAY)
    days = f[(f.period_type == "day") & (f.scenario == "base")]
    assert len(days) == 14
    # today is 2026-11-13; the 14-day window (11-14..11-27) stays in November.
    expected = -40 / 30  # November has 30 days
    assert all(v == pytest.approx(expected) for v in days.value)
    assert days.method.str.contains("owning month").all()


def test_the_band_warning_reaches_the_file_the_pricing_model_reads():
    """The p05/p95 warning lived in `README.md` and `summary.json`. A
    consumer reads neither: it reads `net_storage_contract.csv`, whose
    `method` column is the caveat channel the contract provides and which
    already carries other caveats inline. Measured coverage is 70% against
    a nominal 90%, so "90% interval" must not be inferable from the file
    itself."""
    f = to_contract(NATIVE_STORAGE, TODAY)
    for scenario in ("p05", "p95"):
        methods = f[f.scenario == scenario].method
        assert len(methods)
        assert methods.str.contains("NOT a 90% interval").all()
        assert methods.str.contains("70%").all()
    # and it is not pasted onto rows it does not describe
    assert not f[f.scenario == "base"].method.str.contains("90% interval").any()


def test_the_unscored_inner_band_says_so_on_the_contract():
    """p25/p75 ship as first-class contract scenarios and were never
    scored at all -- `backtest.score` emits only p05/p95. A reader told
    that p05/p95 are not a 90% interval would reasonably assume the inner
    pair had been checked."""
    f = to_contract(NATIVE_STORAGE, TODAY)
    for scenario in ("p25", "p75"):
        methods = f[f.scenario == scenario].method
        assert len(methods)
        assert methods.str.contains("NEVER been scored").all()
    assert not f[f.scenario == "p05"].method.str.contains("NEVER been scored").any()


def test_validate_rejects_a_frame_missing_a_core_column():
    f = to_contract(NATIVE_STORAGE, TODAY).drop(columns=["node"])
    with pytest.raises(ContractError):
        validate(f, "NetStorage")
