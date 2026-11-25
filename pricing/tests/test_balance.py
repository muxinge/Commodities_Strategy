"""Tests for assembling component contract files into the Waha balance."""
from pathlib import Path

import pandas as pd
import pytest

from balance import (
    DEMAND_COMPONENTS,
    REQUIRED_COMPONENTS,
    SUPPLY_DEDUCTIONS,
    assemble,
    cross_check,
    dry_factor,
    resolve_components,
)
from contract import ContractError

#: Pipeline deliveries. FieldUse is NOT here: lease fuel burns at the
#: wellhead and plant fuel inside the processing plant, so neither is ever
#: pipeline gas. It is a deduction from supply instead -- see
#: `test_field_use_is_deducted_from_supply_not_from_the_pipeline`.
_DEMAND = ("Residential", "Commercial", "Industrial", "PowerBurn")

#: What `pricing/runs/demand.csv` carries in one file, which is R/C/I plus
#: FieldUse -- the res&comm+industrial component publishes all four. The
#: grouped-file fixtures below need that grouping, not the demand sum.
_DEMAND_FILE = ("Residential", "Commercial", "Industrial", "FieldUse")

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


def test_implied_exports_is_pipeline_supply_minus_demand_minus_storage(tmp_path):
    a = assemble(_all_seven(tmp_path))
    row = a[(a.period == "2026-12") & (a.scenario == "base")].iloc[0]
    assert row.implied_exports == pytest.approx(
        row.pipeline_supply - row.local_demand - row.NetStorage
    )


def test_local_demand_sums_the_four_pipeline_delivery_components(tmp_path):
    a = assemble(_all_seven(tmp_path))
    row = a[(a.period == "2026-12") & (a.scenario == "base")].iloc[0]
    assert row.local_demand == pytest.approx(sum(_VALUES[c] for c in _DEMAND))
    # And explicitly: field use is not in it.
    assert row.local_demand < row.FieldUse + sum(_VALUES[c] for c in _DEMAND)


# --------------------------------------------------------------------------
# Field use leaves the basin's accounts before the pipeline, not after
# --------------------------------------------------------------------------


def test_field_use_is_deducted_from_supply_not_from_the_pipeline(tmp_path):
    """Lease and plant fuel are burned before the gas is pipeline gas.

    `FieldUse` is a WET wellhead volume -- RRC disposition-code-1 lease fuel
    plus county gas times a plant-fuel rate, and OCD Eddy+Lea produced gas --
    while `Supply` is already `marketed x DRY_FACTOR`. Removing the fuel from
    marketed BEFORE the shrink is the arithmetic the owner asked for:

        pipeline_supply = (marketed - FieldUse) x DRY_FACTOR
                        = Supply - FieldUse x DRY_FACTOR

    so the deduction is the SHRUNK field use, and the balance identity it
    closes is `pipeline_supply = local_demand + net_exports + net_storage`.
    """
    a = assemble(_all_seven(tmp_path))
    row = a[(a.period == "2026-12") & (a.scenario == "base")].iloc[0]

    assert row.field_use_dry == pytest.approx(row.FieldUse * dry_factor())
    assert row.pipeline_supply == pytest.approx(row.Supply - row.field_use_dry)


def test_egress_rises_by_exactly_the_field_use_shrink(tmp_path):
    """Versus the old construction, which subtracted WET field use as demand.

    Moving the subtraction to the other side of the shrink does not remove
    it; it removes only the part of the fuel that was never going to survive
    processing anyway. The whole effect on egress is therefore
    `FieldUse x (1 - DRY_FACTOR)`, and nothing else.
    """
    a = assemble(_all_seven(tmp_path))
    row = a[(a.period == "2026-12") & (a.scenario == "base")].iloc[0]

    old_egress = row.Supply - (row.local_demand + row.FieldUse) - row.NetStorage
    assert row.implied_exports - old_egress == pytest.approx(
        row.FieldUse * (1.0 - dry_factor())
    )


def test_dropping_field_use_without_shrinking_supply_is_rejected(tmp_path):
    """The tempting wrong implementation, pinned so it cannot creep back.

    Simply deleting `FieldUse` from the demand side and leaving `Supply`
    alone keeps gas that is burned before the plant: on the committed
    2026-12 figures it overstates egress by 0.900 Bcf/d, which is
    `FieldUse x DRY_FACTOR`. The deduction moves; it does not vanish.
    """
    a = assemble(_all_seven(tmp_path))
    row = a[(a.period == "2026-12") & (a.scenario == "base")].iloc[0]

    naive = row.Supply - row.local_demand - row.NetStorage
    assert row.implied_exports != pytest.approx(naive)
    assert naive - row.implied_exports == pytest.approx(
        row.FieldUse * dry_factor()
    )


def test_field_use_is_still_published_in_the_balance_output(tmp_path):
    """It stopped being a demand term; it did not stop being a number the
    owner needs to see. Both the wet volume and the shrunk deduction are
    columns of the balance."""
    a = assemble(_all_seven(tmp_path))
    assert "FieldUse" in a.columns and "field_use_dry" in a.columns
    row = a[(a.period == "2026-12") & (a.scenario == "base")].iloc[0]
    assert row.FieldUse == pytest.approx(_VALUES["FieldUse"])


def test_field_use_is_required_but_is_not_a_demand_component():
    assert "FieldUse" not in DEMAND_COMPONENTS
    assert SUPPLY_DEDUCTIONS == ("FieldUse",)
    assert "FieldUse" in REQUIRED_COMPONENTS


def test_the_dry_factor_is_the_supply_component_s_own_constant():
    """Not a second 0.763 to keep in step. `pricing/supply/fetch.py` owns
    the shrink and its value is an open decision; a copy here would be a
    second place to edit and a chance to disagree."""
    import importlib.util
    from pathlib import Path as _Path

    spec = importlib.util.spec_from_file_location(
        "_test_supply_fetch",
        _Path(__file__).resolve().parents[1] / "supply" / "fetch.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert dry_factor() == module.DRY_FACTOR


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


# --------------------------------------------------------------------------
# Resolving components to files: read the contract, not the filename
# --------------------------------------------------------------------------


def _write_grouped(tmp_path: Path, filename: str, components, periods=_NOV) -> Path:
    """Write several components into ONE file, as pricing/runs/demand.csv does."""
    path = tmp_path / filename
    frames = [_contract_frame(name, periods) for name in components]
    pd.concat(frames, ignore_index=True).to_csv(path, index=False)
    return path


def test_resolve_finds_components_grouped_into_one_file(tmp_path):
    """The real pricing/runs/ packs four demand components into demand.csv.

    `net_exports/src/forecast.py` demanded one file NAMED per component --
    Supply.csv, Residential.csv and five more -- and those names have never
    existed in that directory, so its documented command failed immediately
    on a layout that holds every component it needs. Every row carries its
    own `component`, so the file names are redundant information and the
    only robust question is which file CARRIES a component."""
    _write_grouped(tmp_path, "demand.csv", _DEMAND_FILE)
    _write_grouped(tmp_path, "supply.csv", ["Supply"])
    _write_grouped(tmp_path, "power_observed.csv", ["PowerBurn"])
    _write_grouped(tmp_path, "net_storage.csv", ["NetStorage"])

    found = resolve_components(tmp_path)

    assert set(found) == set(REQUIRED_COMPONENTS)
    assert found["Residential"].name == "demand.csv"
    assert found["FieldUse"].name == "demand.csv"
    assert found["Supply"].name == "supply.csv"
    assert found["PowerBurn"].name == "power_observed.csv"
    # One path per component, so balance.assemble's double-count guard holds.
    assert len(set(found.values())) == 4


def test_resolve_ignores_files_that_are_not_contract_output(tmp_path):
    """pricing/runs/ also holds balance.csv, which is assemble's OUTPUT: it has
    a column per component and no `component` column at all. Globbing *.csv
    without checking the schema would feed the balance its own output."""
    _write_grouped(tmp_path, "demand.csv", (*_DEMAND_FILE, "PowerBurn"))
    _write_grouped(tmp_path, "supply.csv", ["Supply"])
    _write_grouped(tmp_path, "net_storage.csv", ["NetStorage"])
    pd.DataFrame({"period": ["2026-11"], "scenario": ["base"],
                  "Supply": [28.0], "local_demand": [5.45]}).to_csv(
        tmp_path / "balance.csv", index=False)

    found = resolve_components(tmp_path)

    assert set(found) == set(REQUIRED_COMPONENTS)
    assert "balance.csv" not in {p.name for p in found.values()}


def test_resolve_refuses_an_ambiguous_component_and_names_the_candidates(tmp_path):
    """pricing/runs/ holds power.csv, power_observed.csv AND power_raw.csv, all
    carrying PowerBurn. The choice between them is a real modelling decision --
    waha_netback wants the EIA-923-anchored observed calibration because that is
    what balance_history.py replays -- so guessing is worse than refusing."""
    _write_grouped(tmp_path, "demand.csv", _DEMAND_FILE)
    _write_grouped(tmp_path, "supply.csv", ["Supply"])
    _write_grouped(tmp_path, "net_storage.csv", ["NetStorage"])
    _write_grouped(tmp_path, "power.csv", ["PowerBurn"])
    _write_grouped(tmp_path, "power_observed.csv", ["PowerBurn"])

    with pytest.raises(ContractError) as excinfo:
        resolve_components(tmp_path)

    message = str(excinfo.value)
    assert "PowerBurn" in message
    assert "power.csv" in message and "power_observed.csv" in message


def test_resolve_takes_an_explicit_preference_for_an_ambiguous_component(tmp_path):
    """A caller that knows which calibration it wants says so by filename."""
    _write_grouped(tmp_path, "demand.csv", _DEMAND_FILE)
    _write_grouped(tmp_path, "supply.csv", ["Supply"])
    _write_grouped(tmp_path, "net_storage.csv", ["NetStorage"])
    _write_grouped(tmp_path, "power.csv", ["PowerBurn"])
    _write_grouped(tmp_path, "power_observed.csv", ["PowerBurn"])

    found = resolve_components(tmp_path, prefer=("power_observed.csv",))

    assert found["PowerBurn"].name == "power_observed.csv"


def test_resolve_names_what_is_missing_rather_than_a_filename_it_invented(tmp_path):
    """The old error named seven files the directory was never going to have.
    The useful error names the COMPONENT that nothing supplies."""
    _write_grouped(tmp_path, "supply.csv", ["Supply"])
    _write_grouped(tmp_path, "net_storage.csv", ["NetStorage"])

    with pytest.raises(ContractError) as excinfo:
        resolve_components(tmp_path)

    message = str(excinfo.value)
    assert "FieldUse" in message and "PowerBurn" in message
    assert "FieldUse.csv" not in message
