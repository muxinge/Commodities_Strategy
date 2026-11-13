"""Tests for assembling component contract files into the Waha balance."""
from pathlib import Path

import pandas as pd
import pytest

from balance import assemble, cross_check
from contract import ContractError

_DEMAND = ("Residential", "Commercial", "Industrial", "FieldUse", "PowerBurn")

# Base-scenario Bcf/d per component, chosen inside each one's MAGNITUDE band.
_VALUES = {
    "Supply": 28.0,
    "Residential": 0.30,
    "Commercial": 0.25,
    "Industrial": 1.10,
    "FieldUse": 3.40,
    "PowerBurn": 0.40,
    "NetStorage": -0.20,
}


def _contract_frame(component: str, periods: list[tuple[str, str]]) -> pd.DataFrame:
    rows = []
    for period, period_type in periods:
        for scenario in ("base", "p05", "p95"):
            offset = {"base": 0.0, "p05": -0.05, "p95": 0.05}[scenario]
            rows.append({
                "component": component,
                "period": period,
                "period_type": period_type,
                "scenario": scenario,
                "value": _VALUES[component] + offset,
                "node": "permian",
                "issued_at": "2026-11-13",
                "source_vintage": "2026-11-01",
                "method": "test-fixture",
            })
    return pd.DataFrame(rows)


def _write(tmp_path: Path, component: str, periods: list[tuple[str, str]]) -> Path:
    path = tmp_path / f"{component}.csv"
    _contract_frame(component, periods).to_csv(path, index=False)
    return path


_NOV = [("2026-11", "bom"), ("2026-12", "month")]
_DEC = [("2026-12", "month"), ("2027-01", "month")]


def _all_seven(tmp_path: Path, periods=_NOV) -> list[Path]:
    return [_write(tmp_path, component, periods) for component in _VALUES]


def test_assemble_rejects_components_on_different_horizons(tmp_path):
    supply = _write(tmp_path, "Supply", _NOV)
    storage = _write(tmp_path, "NetStorage", _DEC)
    with pytest.raises(ContractError, match="period"):
        assemble([supply, storage])


def test_implied_exports_is_supply_minus_demand_minus_storage(tmp_path):
    a = assemble(_all_seven(tmp_path))
    row = a[(a.period == "2026-12") & (a.scenario == "base")].iloc[0]
    assert row.implied_exports == pytest.approx(
        row.Supply - row.local_demand - row.NetStorage
    )


def test_local_demand_sums_the_five_consuming_components(tmp_path):
    a = assemble(_all_seven(tmp_path))
    row = a[(a.period == "2026-12") & (a.scenario == "base")].iloc[0]
    assert row.local_demand == pytest.approx(sum(_VALUES[c] for c in _DEMAND))


def test_a_missing_component_is_named_rather_than_silently_zeroed(tmp_path):
    """A dropped component would make implied_exports look larger, which is
    exactly the number the exports member compares against."""
    paths = [p for p in _all_seven(tmp_path) if p.stem != "PowerBurn"]
    with pytest.raises(ContractError, match="PowerBurn"):
        assemble(paths)


def test_assemble_validates_each_input_against_the_contract(tmp_path):
    paths = _all_seven(tmp_path)
    bad = pd.read_csv(paths[0]).drop(columns=["method"])
    bad.to_csv(paths[0], index=False)
    with pytest.raises(ContractError, match="method"):
        assemble(paths)


def test_scenarios_are_kept_separate_not_averaged(tmp_path):
    a = assemble(_all_seven(tmp_path))
    assert set(a.scenario) == {"base", "p05", "p95"}
    base = a[(a.period == "2026-12") & (a.scenario == "base")].Supply.iloc[0]
    low = a[(a.period == "2026-12") & (a.scenario == "p05")].Supply.iloc[0]
    assert base != low


def test_cross_check_flags_power_disagreeing_with_eia_n3045(tmp_path):
    a = assemble(_all_seven(tmp_path))
    doubled = pd.Series(
        [_VALUES["PowerBurn"] * 2] * 2,
        index=pd.PeriodIndex(["2026-11", "2026-12"], freq="M"),
    )
    out = cross_check(a, doubled)
    assert out.loc["PowerBurn", "flag"] == "disagrees"


def test_cross_check_agrees_when_the_independent_series_matches(tmp_path):
    a = assemble(_all_seven(tmp_path))
    matching = pd.Series(
        [_VALUES["PowerBurn"]] * 2,
        index=pd.PeriodIndex(["2026-11", "2026-12"], freq="M"),
    )
    assert cross_check(a, matching).loc["PowerBurn", "flag"] == "agrees"


def test_cross_check_says_so_when_the_periods_do_not_overlap(tmp_path):
    a = assemble(_all_seven(tmp_path))
    elsewhere = pd.Series([0.4], index=pd.PeriodIndex(["2019-01"], freq="M"))
    assert cross_check(a, elsewhere).loc["PowerBurn", "flag"] == "no overlap"


# --- hardening: failure cases the balance did not catch ---------------------

def test_the_same_component_from_two_files_is_rejected(tmp_path):
    """Power now writes two files -- one per calibration -- and both carry
    PowerBurn. Passing both sums them, so PowerBurn lands in the balance at
    roughly double, with no warning and a plausible-looking number.
    """
    paths = _all_seven(tmp_path)
    second = tmp_path / "PowerBurn_observed.csv"
    _contract_frame("PowerBurn", _NOV).to_csv(second, index=False)

    with pytest.raises(ContractError, match="PowerBurn"):
        assemble(paths + [second])


def test_a_nan_in_one_component_does_not_silently_zero_the_balance(tmp_path):
    paths = _all_seven(tmp_path)
    bad = pd.read_csv(paths[0])
    bad.loc[0, "value"] = float("nan")
    bad.to_csv(paths[0], index=False)

    with pytest.raises(ContractError, match="NaN|not a number"):
        assemble(paths)
