"""Tests for the net-exports dispatch and its contract output.

The dispatch is the whole point of the component: net exports is `min(capacity,
what wants to leave)`, and the gap is the constrained volume that drives basis.
A residual definition would set that gap to zero by construction.
"""
import datetime

import pandas as pd
import pytest

import balance
import contract
from forecast import INNER, dispatch, sidecar, to_contract


# --- the dispatch -----------------------------------------------------------


def test_net_exports_is_clipped_at_capacity_not_a_free_residual():
    """The whole point. An unbounded residual sets constrained_volume to
    zero by construction, which is why the balance has never produced a
    price signal."""
    d = dispatch(supply_dry=28.0, local_demand=1.8, net_storage=0.0, capacity=25.0)
    assert d["net_exports"] == pytest.approx(25.0)
    assert d["constrained_volume"] == pytest.approx(1.2)
    assert d["binding"]


def test_slack_capacity_leaves_no_constrained_volume():
    d = dispatch(supply_dry=22.0, local_demand=1.8, net_storage=0.0, capacity=25.0)
    assert d["constrained_volume"] == 0.0
    assert not d["binding"]
    assert d["net_exports"] == pytest.approx(20.2)


def test_what_wants_to_leave_is_supply_less_local_demand_and_storage():
    """Injection absorbs gas that would otherwise have to leave; withdrawal
    adds to what must."""
    inject = dispatch(supply_dry=24.0, local_demand=2.0, net_storage=1.0, capacity=25.0)
    withdraw = dispatch(supply_dry=24.0, local_demand=2.0, net_storage=-1.0, capacity=25.0)
    assert inject["wants_to_leave"] == pytest.approx(21.0)
    assert withdraw["wants_to_leave"] == pytest.approx(23.0)


def test_curtailment_is_a_tail_term_not_the_first_response():
    """Shut-in is the last resort -- the price collapses first, and that is
    the mechanism that avoids it. Curtailment only populates past the point
    where even a deeply negative basis cannot clear the gas."""
    # 28.0 - 1.8 = 26.2 wants to leave against 25.0 of capacity
    mild = dispatch(supply_dry=28.0, local_demand=1.8, net_storage=0.0, capacity=25.0)
    assert mild["constrained_volume"] == pytest.approx(1.2)
    assert mild["curtailed_supply"] == 0.0


def test_curtailment_appears_only_past_the_shut_in_threshold():
    """Past CURTAILMENT_THRESHOLD_BCF_D of excess, the game of chicken ends:
    somebody's marginal well cannot bear the price and shuts in."""
    from forecast import CURTAILMENT_THRESHOLD_BCF_D as T

    extreme = dispatch(
        supply_dry=25.0 + 1.8 + T + 0.5, local_demand=1.8, net_storage=0.0, capacity=25.0
    )
    assert extreme["curtailed_supply"] == pytest.approx(0.5)


def test_exports_never_go_negative():
    """A basin consuming more than it produces imports; it does not export
    a negative quantity."""
    d = dispatch(supply_dry=1.0, local_demand=2.0, net_storage=0.0, capacity=25.0)
    assert d["net_exports"] == 0.0


# --- the contract output ----------------------------------------------------


def _frame():
    """A six-month dispatch, one row per month, binding in the last two."""
    periods = pd.period_range("2026-12", periods=6, freq="M")
    supply = [23.8, 23.2, 23.8, 24.0, 26.5, 27.0]
    rows = [
        dispatch(supply_dry=s, local_demand=1.8, net_storage=0.0, capacity=25.0)
        for s in supply
    ]
    return pd.DataFrame(rows, index=periods)


def test_the_contract_carries_one_component_only():
    """Capacity and constrained volume are not components of the balance --
    adding them would double-count. They go to the sidecar."""
    out = to_contract(_frame(), datetime.date(2026, 11, 21))
    assert set(out.component) == {"NetExports"}


def test_the_contract_validates(tmp_path):
    out = to_contract(_frame(), datetime.date(2026, 11, 21))
    contract.validate(out, "NetExports")


def test_every_contract_scenario_is_present():
    out = to_contract(_frame(), datetime.date(2026, 11, 21))
    for period, group in out.groupby("period"):
        assert set(group.scenario) == set(contract.SCENARIOS), period


def test_the_bom_row_says_it_is_filled_from_the_first_forward_month():
    """The dispatch has no view of a month already under way, exactly as
    the other components do not."""
    out = to_contract(_frame(), datetime.date(2026, 11, 21))
    bom = out[out.period_type == "bom"]
    assert len(bom) == len(contract.SCENARIOS)
    assert all("filled from" in m for m in bom.method)


def test_a_binding_month_records_that_in_its_method():
    """A consumer reading the contract alone must be able to tell that a
    month's exports were capped rather than freely dispatched."""
    out = to_contract(_frame(), datetime.date(2026, 11, 21))
    base = out[(out.scenario == "base") & (out.period_type == "month")]
    assert any("capacity binds" in m for m in base.method)


def test_values_are_bcf_per_day_not_per_month():
    out = to_contract(_frame(), datetime.date(2026, 11, 21))
    base = out[out.scenario == "base"]
    assert base.value.max() < 30.0


# --- the sidecar ------------------------------------------------------------


def test_the_sidecar_carries_what_the_contract_cannot():
    daily_capacity = pd.Series(
        25.0, index=pd.date_range("2026-12-01", "2027-05-31", freq="D")
    )
    side = sidecar(_frame(), daily_capacity)
    assert {"capacity_bcf_d", "constrained_volume_bcf_d", "binding_days",
            "days_in_month", "binding_frequency"} <= set(side.columns)


def test_binding_frequency_is_days_not_a_monthly_average():
    """A regime that switches within a month cannot be represented by a
    monthly mean -- the frequency is the number the pricing model needs."""
    index = pd.date_range("2026-12-01", "2026-12-31", freq="D")
    capacity = pd.Series(25.0, index=index)
    capacity.iloc[:10] = 20.0  # ten days derated below what wants to leave
    side = sidecar(_frame().head(1), capacity)
    assert side.binding_days.iloc[0] == 10
    assert side.binding_frequency.iloc[0] == pytest.approx(10 / 31, abs=1e-6)


# --- the shared layer -------------------------------------------------------


def test_net_exports_is_not_added_to_required_components():
    """Existing runs without the component must still assemble."""
    assert "NetExports" not in balance.REQUIRED_COMPONENTS


def test_a_magnitude_band_now_exists_so_a_bad_value_cannot_pass():
    """contract.validate skips a component with no band entirely -- a
    NetExports file 100x too large assembled with no error before this."""
    assert "NetExports" in contract.MAGNITUDE
    low, high = contract.MAGNITUDE["NetExports"]
    assert low == 0.0 and 25 <= high <= 40


def test_an_out_of_band_net_exports_value_is_rejected():
    out = to_contract(_frame(), datetime.date(2026, 11, 21))
    out.loc[out.scenario == "base", "value"] *= 31  # Bcf/month by mistake
    with pytest.raises(contract.ContractError):
        contract.validate(out, "NetExports")


def test_the_balance_reports_both_export_numbers_and_their_gap():
    """balance.py already computes implied_exports as a residual. A
    NetExports component is a second, independently sourced number for the
    same quantity, and neither may win silently."""
    assembled = balance.assemble(_balance_paths())
    assert {"implied_exports", "NetExports", "net_exports_discrepancy"} <= set(
        assembled.columns
    )
    row = assembled.iloc[0]
    assert row.net_exports_discrepancy == pytest.approx(
        row.implied_exports - row.NetExports
    )


def test_the_balance_still_assembles_without_a_net_exports_file():
    """The discrepancy column is absent rather than NaN-filled, so nobody
    reads a missing component as agreement."""
    assembled = balance.assemble(_balance_paths(include_net_exports=False))
    assert "implied_exports" in assembled.columns
    assert "net_exports_discrepancy" not in assembled.columns


# --- fixtures for the balance ----------------------------------------------

_TMP: list = []


def _balance_paths(include_net_exports=True):
    """Minimal contract files for every required component, plus optionally
    a NetExports file."""
    import tempfile

    directory = tempfile.mkdtemp()
    _TMP.append(directory)
    root = pd.Timestamp("2026-11-21")
    periods = contract.periods(root.date())
    paths = []
    levels = {
        "Supply": 23.8, "Residential": 0.03, "Commercial": 0.02,
        "Industrial": 0.26, "FieldUse": 1.19, "PowerBurn": 0.44,
        "NetStorage": -0.1,
    }
    if include_net_exports:
        levels["NetExports"] = 21.5
    for name, level in levels.items():
        rows = [
            {
                "component": name, "period": p.period, "period_type": p.period_type,
                "scenario": s, "value": level, "node": "permian",
                "issued_at": "2026-11-21", "source_vintage": "2026-11-21",
                "method": "synthetic test fixture",
            }
            for p in periods.itertuples()
            for s in contract.SCENARIOS
        ]
        path = f"{directory}/{name}.csv"
        pd.DataFrame(rows).to_csv(path, index=False)
        paths.append(__import__("pathlib").Path(path))
    return paths
