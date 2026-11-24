"""Tests for the shared pricing output contract (pricing/contract.py)."""
from datetime import date

import pandas as pd
import pytest

from contract import (
    CORE_COLUMNS,
    SCENARIOS,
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


def _complete_frame(component: str = "Supply", value: float = 30.0) -> pd.DataFrame:
    """Every scenario for one period -- what a real component writes, and
    what write_forecast now requires."""
    return pd.DataFrame(
        [_valid_row(component=component, scenario=s, value=value) for s in SCENARIOS]
    )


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


def test_out_of_band_message_does_not_claim_bcf_per_day_for_a_price_component():
    """WahaNetback and WahaNetbackBasis are $/MMBtu, not Bcf/d. The out-of-band
    message's "are these Bcf/month instead of Bcf/d?" hint is only sound for
    the nine volume components; sending a price-series consumer off to check
    a gas-volume unit is wrong for these two of the MAGNITUDE entries.

    This used to assert against WahaPrice, which was retired with the Monte
    Carlo component. The defect it guards against is unchanged: the hint and
    the band table must agree about which components are prices."""
    with pytest.raises(ContractError) as excinfo:
        validate(_valid_frame("WahaNetback", value=-25.0), "WahaNetback")
    assert "Bcf/d" not in str(excinfo.value)


def test_require_fresh_raises_with_source_and_age():
    with pytest.raises(StaleInputError, match="RRC G-3.*47 days"):
        require_fresh("RRC G-3", date(2026, 9, 27), 30, date(2026, 11, 13))


def test_write_forecast_round_trips(tmp_path):
    frame = _complete_frame("Supply")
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


# --- hardening: failure cases the contract did not catch --------------------

def test_a_nan_value_is_rejected():
    """NaN slips through every comparison silently.

    `value < low` and `value > high` are both False for NaN, so a NaN base
    row passes the magnitude band and reaches the balance, where it poisons
    local_demand and implied_exports for that whole period.
    """
    frame = _valid_frame("Supply", value=float("nan"))
    with pytest.raises(ContractError, match="NaN|not a number|missing"):
        validate(frame, "Supply")


def test_a_duplicated_period_and_scenario_is_rejected():
    """One row per (component, period, scenario) is the whole shape of the
    contract. A duplicate is summed by the balance's pivot, so the component
    is silently double-counted."""
    frame = pd.concat([_valid_frame("Supply"), _valid_frame("Supply")], ignore_index=True)
    with pytest.raises(ContractError, match="duplicate"):
        validate(frame, "Supply")


def test_write_forecast_refuses_an_empty_frame(tmp_path):
    """An empty frame passes every check -- no bad column, no bad scenario,
    no bad value -- and writes a header-only CSV that reads downstream as a
    component with nothing to say."""
    empty = _valid_frame("Supply").iloc[0:0]
    with pytest.raises(ContractError, match="empty|no rows"):
        write_forecast(empty, tmp_path / "supply.csv")


def test_write_forecast_requires_all_nine_scenarios(tmp_path):
    """Components repeat `base` where they have no view rather than dropping
    the scenario, so a file missing one means something went wrong upstream.
    Catching it at the write gate is the last chance before the balance
    tries to build a band out of scenarios that are not there."""
    partial = pd.concat(
        [_valid_frame("Supply", scenario=s) for s in ("base", "p05", "p95")],
        ignore_index=True,
    )
    with pytest.raises(ContractError, match="scenario"):
        write_forecast(partial, tmp_path / "supply.csv")


def test_the_netback_component_has_a_magnitude_band():
    """`validate` SKIPS any component it has no band for. That is how a
    NetExports file a hundred times too large once assembled in silence,
    and the same hole would swallow a WahaNetback file emitted in cents, or
    an outright emitted where a basis was meant."""
    from contract import MAGNITUDE

    assert "WahaNetback" in MAGNITUDE
    assert "WahaNetbackBasis" in MAGNITUDE


def test_a_netback_price_outside_the_band_is_refused():
    """The band only earns its place if it fires."""
    import pandas as pd
    import pytest

    from contract import CORE_COLUMNS, ContractError, validate

    row = {
        "component": "WahaNetback",
        "period": "2027-01",
        "period_type": "month",
        "scenario": "base",
        "value": 250.0,
        "node": "waha",
        "issued_at": "2026-11-22",
        "source_vintage": "2026-11-11",
        "method": "a price in cents, or a units error",
    }
    frame = pd.DataFrame([row])[list(CORE_COLUMNS)]
    with pytest.raises(ContractError):
        validate(frame, "WahaNetback")


def test_every_price_component_declares_its_unit():
    """MAGNITUDE and UNITS have to be extended together. When the netback
    bands were added and UNITS was not, an out-of-band netback price was
    reported in Bcf/d -- the exact defect the sibling test above exists to
    prevent, reintroduced by adding a component rather than by editing a
    message."""
    from contract import MAGNITUDE, UNITS

    price_components = [name for name in MAGNITUDE if "Price" in name or "Basis" in name
                        or "Netback" in name]
    missing = [name for name in price_components if name not in UNITS]
    assert missing == [], missing


def test_an_out_of_band_netback_price_is_not_described_in_bcf_per_day():
    import pandas as pd
    import pytest

    from contract import CORE_COLUMNS, ContractError, validate

    row = {
        "component": "WahaNetback", "period": "2027-01", "period_type": "month",
        "scenario": "base", "value": 250.0, "node": "waha",
        "issued_at": "2026-11-22", "source_vintage": "2026-11-11",
        "method": "a price in cents, or a units error",
    }
    frame = pd.DataFrame([row])[list(CORE_COLUMNS)]
    with pytest.raises(ContractError) as raised:
        validate(frame, "WahaNetback")
    assert "Bcf/d" not in str(raised.value)
    assert "$/MMBtu" in str(raised.value)
