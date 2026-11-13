"""Tests for the shared pricing output contract (pricing/contract.py)."""
from datetime import date

import pandas as pd
import pytest

from contract import (
    CORE_COLUMNS,
    ContractError,
    StaleInputError,
    periods,
    require_fresh,
    validate,
    write_forecast,
)


def _valid_row(component: str = "Supply", scenario: str = "base", value: float = 30.0) -> dict:
    """A single row that satisfies the contract for the given component/scenario/value."""
    return {
        "component": component,
        "period": "2026-11",
        "period_type": "bom",
        "scenario": scenario,
        "value": value,
        "node": "permian",
        "issued_at": "2026-11-13",
        "source_vintage": "2026-11-13",
        "method": "test-fixture",
    }


def _valid_frame(component: str = "Supply", scenario: str = "base", value: float = 30.0) -> pd.DataFrame:
    return pd.DataFrame([_valid_row(component=component, scenario=scenario, value=value)])


def frame_with_scenario(scenario: str) -> pd.DataFrame:
    return _valid_frame(scenario=scenario)


def frame_without(column: str) -> pd.DataFrame:
    return _valid_frame().drop(columns=[column])


def frame_with_value(value: float) -> pd.DataFrame:
    return _valid_frame(value=value)


def test_periods_cover_bom_plus_six_months_plus_fourteen_days():
    p = periods(date(2026, 11, 13))
    assert list(p[p.period_type == "bom"].period) == ["2026-11"]
    assert list(p[p.period_type == "month"].period) == [
        "2026-12", "2027-01", "2027-02", "2027-03", "2027-04", "2027-05"]
    assert len(p[p.period_type == "day"]) == 14
    assert p[p.period_type == "day"].period.iloc[0] == "2026-11-14"


def test_daily_window_crosses_month_and_year_boundaries():
    p = periods(date(2026, 12, 28))
    days = list(p[p.period_type == "day"].period)
    assert days[0] == "2026-12-29" and days[-1] == "2027-01-11"


def test_bom_on_last_day_of_month_is_still_one_period():
    p = periods(date(2026, 11, 30))
    assert list(p[p.period_type == "bom"].period) == ["2026-11"]


def test_validate_rejects_unknown_scenario():
    with pytest.raises(ContractError, match="scenario"):
        validate(frame_with_scenario("p50"), "Supply")


def test_validate_rejects_missing_core_column():
    with pytest.raises(ContractError, match="node"):
        validate(frame_without("node"), "Supply")


def test_validate_rejects_monthly_magnitude_in_a_daily_field():
    # Supply as Bcf/month (~900) instead of Bcf/d (~30)
    with pytest.raises(ContractError, match="magnitude"):
        validate(frame_with_value(900.0), "Supply")


def test_require_fresh_raises_with_source_and_age():
    with pytest.raises(StaleInputError, match="RRC G-3.*47 days"):
        require_fresh("RRC G-3", date(2026, 9, 27), 30, date(2026, 11, 13))


def test_write_forecast_round_trips(tmp_path):
    frame = _valid_frame("Supply")
    out = tmp_path / "nested" / "supply.csv"
    write_forecast(frame, out)
    assert out.exists()
    back = pd.read_csv(out)
    assert list(back.columns)[: len(CORE_COLUMNS)] == list(CORE_COLUMNS)
    assert len(back) == len(frame)


def test_write_forecast_refuses_an_invalid_frame(tmp_path):
    """Writing is the last gate; an unvalidated frame must not reach disk."""
    bad = _valid_frame("Supply")
    bad.loc[bad.index[0], "scenario"] = "p50"
    out = tmp_path / "supply.csv"
    with pytest.raises(ContractError):
        write_forecast(bad, out)
    assert not out.exists()


def test_each_component_is_checked_against_its_own_band():
    """A multi-component frame must not hold every component to one band.

    The demand model emits Residential, Commercial, Industrial and FieldUse
    together. FieldUse legitimately runs to 5 Bcf/d, far outside
    Residential's (0, 1); validating the joint frame must not reject it.
    """
    frame = pd.concat([
        _valid_frame("Residential", value=0.4),
        _valid_frame("FieldUse", value=4.2),
    ], ignore_index=True)

    validate(frame, "Residential")   # must not raise


def test_a_bad_row_is_caught_even_when_another_component_is_named():
    frame = pd.concat([
        _valid_frame("Residential", value=0.4),
        _valid_frame("FieldUse", value=4200.0),   # Bcf/month by mistake
    ], ignore_index=True)

    with pytest.raises(ContractError, match="FieldUse"):
        validate(frame, "Residential")
