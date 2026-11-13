"""Tests that the demand model's forecast emits the shared output contract.

Run: python -m pytest tests -q   (from the `model/` directory, under the
dedicated /tmp venv -- see task-9-report.md for why).
"""
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

# `contract.py` lives in pricing/, four levels up from this test file
# (tests -> model -> res&comm+industrial -> demand -> pricing). Mirrors the
# bootstrap in pricing/tests/conftest.py.
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from contract import SCENARIOS, CORE_COLUMNS, ContractError, validate  # noqa: E402
from permian.forecast import to_contract  # noqa: E402

TODAY = date(2026, 11, 13)

# Native forecast shape, as produced by `long` in forecast.run(): one row per
# component per forecast month, wide across scenario columns. Deliberately
# starts the month *after* today's balance-of-month (2026-12, not 2026-11) --
# matching the real model, whose native horizon starts at the next full
# calendar month -- so `to_contract` must backfill the "2026-11" bom period
# from the nearest available native month.
NATIVE_DEMAND = pd.DataFrame([
    {"component": "Residential", "month": "2026-12", "base": 0.05, "low": 0.03, "high": 0.09, "warm": 0.04, "cold": 0.08, "unit": "Bcf/d"},
    {"component": "Residential", "month": "2027-01", "base": 0.06, "low": 0.04, "high": 0.10, "warm": 0.05, "cold": 0.09, "unit": "Bcf/d"},
    {"component": "Residential", "month": "2027-02", "base": 0.06, "low": 0.04, "high": 0.10, "warm": 0.05, "cold": 0.09, "unit": "Bcf/d"},
    {"component": "Residential", "month": "2027-03", "base": 0.05, "low": 0.03, "high": 0.09, "warm": 0.04, "cold": 0.08, "unit": "Bcf/d"},
    {"component": "Residential", "month": "2027-04", "base": 0.04, "low": 0.02, "high": 0.07, "warm": 0.03, "cold": 0.06, "unit": "Bcf/d"},
    {"component": "Residential", "month": "2027-05", "base": 0.03, "low": 0.02, "high": 0.06, "warm": 0.02, "cold": 0.05, "unit": "Bcf/d"},

    {"component": "Commercial", "month": "2026-12", "base": 0.06, "low": 0.04, "high": 0.10, "warm": 0.05, "cold": 0.09, "unit": "Bcf/d"},
    {"component": "Commercial", "month": "2027-01", "base": 0.07, "low": 0.05, "high": 0.11, "warm": 0.06, "cold": 0.10, "unit": "Bcf/d"},
    {"component": "Commercial", "month": "2027-02", "base": 0.07, "low": 0.05, "high": 0.11, "warm": 0.06, "cold": 0.10, "unit": "Bcf/d"},
    {"component": "Commercial", "month": "2027-03", "base": 0.06, "low": 0.04, "high": 0.10, "warm": 0.05, "cold": 0.09, "unit": "Bcf/d"},
    {"component": "Commercial", "month": "2027-04", "base": 0.05, "low": 0.03, "high": 0.08, "warm": 0.04, "cold": 0.07, "unit": "Bcf/d"},
    {"component": "Commercial", "month": "2027-05", "base": 0.04, "low": 0.02, "high": 0.07, "warm": 0.03, "cold": 0.06, "unit": "Bcf/d"},

    {"component": "Industrial", "month": "2026-12", "base": 0.20, "low": 0.15, "high": 0.28, "warm": 0.18, "cold": 0.24, "unit": "Bcf/d"},
    {"component": "Industrial", "month": "2027-01", "base": 0.22, "low": 0.16, "high": 0.30, "warm": 0.20, "cold": 0.26, "unit": "Bcf/d"},
    {"component": "Industrial", "month": "2027-02", "base": 0.22, "low": 0.16, "high": 0.30, "warm": 0.20, "cold": 0.26, "unit": "Bcf/d"},
    {"component": "Industrial", "month": "2027-03", "base": 0.21, "low": 0.15, "high": 0.29, "warm": 0.19, "cold": 0.25, "unit": "Bcf/d"},
    {"component": "Industrial", "month": "2027-04", "base": 0.19, "low": 0.14, "high": 0.26, "warm": 0.17, "cold": 0.23, "unit": "Bcf/d"},
    {"component": "Industrial", "month": "2027-05", "base": 0.18, "low": 0.13, "high": 0.25, "warm": 0.16, "cold": 0.22, "unit": "Bcf/d"},

    {"component": "Field Use", "month": "2026-12", "base": 0.35, "low": 0.28, "high": 0.45, "warm": 0.32, "cold": 0.40, "unit": "Bcf/d"},
    {"component": "Field Use", "month": "2027-01", "base": 0.37, "low": 0.30, "high": 0.47, "warm": 0.34, "cold": 0.42, "unit": "Bcf/d"},
    {"component": "Field Use", "month": "2027-02", "base": 0.37, "low": 0.30, "high": 0.47, "warm": 0.34, "cold": 0.42, "unit": "Bcf/d"},
    {"component": "Field Use", "month": "2027-03", "base": 0.36, "low": 0.29, "high": 0.46, "warm": 0.33, "cold": 0.41, "unit": "Bcf/d"},
    {"component": "Field Use", "month": "2027-04", "base": 0.34, "low": 0.27, "high": 0.43, "warm": 0.31, "cold": 0.39, "unit": "Bcf/d"},
    {"component": "Field Use", "month": "2027-05", "base": 0.32, "low": 0.25, "high": 0.41, "warm": 0.29, "cold": 0.37, "unit": "Bcf/d"},
])


def test_demand_maps_warm_cold_and_band_onto_the_nine_scenarios():
    f = to_contract(NATIVE_DEMAND, date(2026, 11, 13))
    validate(f, "Residential")
    assert set(f.scenario) == set(SCENARIOS)


def test_four_components_are_emitted_separately_without_a_total_row():
    f = to_contract(NATIVE_DEMAND, date(2026, 11, 13))
    assert set(f.component) == {"Residential", "Commercial", "Industrial", "FieldUse"}
    assert "Total" not in set(f.component)


def test_core_columns_are_present_in_order():
    f = to_contract(NATIVE_DEMAND, TODAY)
    assert list(f.columns[: len(CORE_COLUMNS)]) == list(CORE_COLUMNS)


def test_production_scenarios_repeat_base_and_say_so():
    f = to_contract(NATIVE_DEMAND, TODAY)
    row = f[(f.component == "Residential") & (f.period == "2026-12")]
    base = row[row.scenario == "base"].value.iloc[0]
    for scenario in ("high_production", "low_production"):
        sub = row[row.scenario == scenario]
        assert sub.value.iloc[0] == pytest.approx(base)
        assert "no production scenario" in sub.method.iloc[0]


def test_quartiles_are_interpolated_between_base_and_tail():
    f = to_contract(NATIVE_DEMAND, TODAY)
    row = f[(f.component == "Residential") & (f.period == "2026-12")].set_index("scenario").value
    assert row["p25"] == pytest.approx((row["base"] + row["p05"]) / 2)
    assert row["p75"] == pytest.approx((row["base"] + row["p95"]) / 2)


def test_bom_period_is_backfilled_from_nearest_native_month_and_noted():
    """The native forecast has no row for 2026-11 (today's bom month); it
    must be filled from the nearest available native month, not invented."""
    f = to_contract(NATIVE_DEMAND, TODAY)
    bom = f[(f.component == "Residential") & (f.period == "2026-11") & (f.scenario == "base")]
    assert len(bom) == 1
    assert bom.value.iloc[0] == pytest.approx(0.05)  # 2026-12's base value
    assert "2026-12" in bom.method.iloc[0]


def test_daily_periods_repeat_the_owning_months_value():
    f = to_contract(NATIVE_DEMAND, TODAY)
    days = f[(f.component == "Residential") & (f.period_type == "day") & (f.scenario == "base")]
    assert len(days) == 14
    # every day in the 14-day window following 2026-11-13 falls in November,
    # which is the bom period, backfilled from 2026-12.
    assert all(v == pytest.approx(0.05) for v in days.value)
    assert days.method.str.contains("owning month").all()


def test_validate_rejects_a_frame_missing_a_core_column():
    f = to_contract(NATIVE_DEMAND, TODAY).drop(columns=["node"])
    with pytest.raises(ContractError):
        validate(f, "Residential")
