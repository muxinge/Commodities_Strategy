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
from forecast import dispatch, sidecar, to_contract


# --- the dispatch -----------------------------------------------------------


def test_net_exports_is_clipped_at_capacity_not_a_free_residual():
    """The whole point. An unbounded residual sets constrained_volume to
    zero by construction, which is why the balance has never produced a
    price signal."""
    d = dispatch(pipeline_supply=28.0, local_demand=1.8, net_storage=0.0, capacity=25.0)
    assert d["net_exports"] == pytest.approx(25.0)
    assert d["constrained_volume"] == pytest.approx(1.2)
    assert d["binding"]


def test_slack_capacity_leaves_no_constrained_volume():
    d = dispatch(pipeline_supply=22.0, local_demand=1.8, net_storage=0.0, capacity=25.0)
    assert d["constrained_volume"] == 0.0
    assert not d["binding"]
    assert d["net_exports"] == pytest.approx(20.2)


def test_what_wants_to_leave_is_supply_less_local_demand_and_storage():
    """Injection absorbs gas that would otherwise have to leave; withdrawal
    adds to what must."""
    inject = dispatch(pipeline_supply=24.0, local_demand=2.0,
                      net_storage=1.0, capacity=25.0)
    withdraw = dispatch(pipeline_supply=24.0, local_demand=2.0,
                        net_storage=-1.0, capacity=25.0)
    assert inject["wants_to_leave"] == pytest.approx(21.0)
    assert withdraw["wants_to_leave"] == pytest.approx(23.0)


def test_curtailment_is_a_tail_term_not_the_first_response():
    """Shut-in is the last resort -- the price collapses first, and that is
    the mechanism that avoids it. Curtailment only populates past the point
    where even a deeply negative basis cannot clear the gas."""
    # 28.0 - 1.8 = 26.2 wants to leave against 25.0 of capacity
    mild = dispatch(pipeline_supply=28.0, local_demand=1.8,
                    net_storage=0.0, capacity=25.0)
    assert mild["constrained_volume"] == pytest.approx(1.2)
    assert mild["curtailed_supply"] == 0.0


def test_curtailment_appears_only_past_the_shut_in_threshold():
    """Past CURTAILMENT_THRESHOLD_BCF_D of excess, the game of chicken ends:
    somebody's marginal well cannot bear the price and shuts in."""
    from forecast import CURTAILMENT_THRESHOLD_BCF_D as T

    extreme = dispatch(
        pipeline_supply=25.0 + 1.8 + T + 0.5, local_demand=1.8,
        net_storage=0.0, capacity=25.0
    )
    assert extreme["curtailed_supply"] == pytest.approx(0.5)


def test_exports_never_go_negative():
    """A basin consuming more than it produces imports; it does not export
    a negative quantity."""
    d = dispatch(pipeline_supply=1.0, local_demand=2.0, net_storage=0.0, capacity=25.0)
    assert d["net_exports"] == 0.0


# --- the contract output ----------------------------------------------------


_SUPPLY = [23.8, 23.2, 23.8, 24.0, 26.5, 27.0]


def _frame():
    """A six-month single-scenario dispatch, binding in the last two. This
    is the shape `sidecar` consumes -- `to_contract` needs `_scenario_frame`."""
    periods = pd.period_range("2026-12", periods=6, freq="M")
    rows = [
        dispatch(pipeline_supply=s, local_demand=1.8, net_storage=0.0, capacity=25.0)
        for s in _SUPPLY
    ]
    return pd.DataFrame(rows, index=periods)


def _scenario_frame():
    """The same six months dispatched at every contract scenario, which is
    what `to_contract` requires. `high_production` runs 1.5 Bcf/d hotter so
    the scenario dimension is actually exercised."""
    from forecast import dispatch_scenarios

    periods = pd.period_range("2026-12", periods=6, freq="M")
    supply = pd.DataFrame(
        {
            s: [v + (1.5 if s == "high_production" else 0.0) for v in _SUPPLY]
            for s in contract.SCENARIOS
        },
        index=periods,
    )
    flat = lambda v: pd.DataFrame(  # noqa: E731
        {s: [v] * len(periods) for s in contract.SCENARIOS}, index=periods
    )
    return dispatch_scenarios(
        supply, flat(1.8), flat(0.0), pd.Series(25.0, index=periods)
    )


def test_the_contract_carries_one_component_only():
    """Capacity and constrained volume are not components of the balance --
    adding them would double-count. They go to the sidecar."""
    out = to_contract(
        _scenario_frame(), datetime.date(2026, 11, 21), datetime.date(2026, 11, 20)
    )
    assert set(out.component) == {"NetExports"}


def test_the_contract_validates(tmp_path):
    out = to_contract(
        _scenario_frame(), datetime.date(2026, 11, 21), datetime.date(2026, 11, 20)
    )
    contract.validate(out, "NetExports")


def test_every_contract_scenario_is_present():
    out = to_contract(
        _scenario_frame(), datetime.date(2026, 11, 21), datetime.date(2026, 11, 20)
    )
    for period, group in out.groupby("period"):
        assert set(group.scenario) == set(contract.SCENARIOS), period


def test_the_bom_row_says_it_is_filled_from_the_first_forward_month():
    """The dispatch has no view of a month already under way, exactly as
    the other components do not."""
    out = to_contract(
        _scenario_frame(), datetime.date(2026, 11, 21), datetime.date(2026, 11, 20)
    )
    bom = out[out.period_type == "bom"]
    assert len(bom) == len(contract.SCENARIOS)
    assert all("filled from" in m for m in bom.method)


def test_a_binding_month_records_that_in_its_method():
    """A consumer reading the contract alone must be able to tell that a
    month's exports were capped rather than freely dispatched."""
    out = to_contract(
        _scenario_frame(), datetime.date(2026, 11, 21), datetime.date(2026, 11, 20)
    )
    base = out[(out.scenario == "base") & (out.period_type == "month")]
    assert any("capacity binds" in m for m in base.method)


def test_values_are_bcf_per_day_not_per_month():
    out = to_contract(
        _scenario_frame(), datetime.date(2026, 11, 21), datetime.date(2026, 11, 20)
    )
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
    out = to_contract(
        _scenario_frame(), datetime.date(2026, 11, 21), datetime.date(2026, 11, 20)
    )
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


# --- the scenario dimension (review C3) -------------------------------------


def _scenarios(base_supply=26.0, high_supply=28.5):
    """Per-scenario inputs, one month, as the component CSVs supply them."""
    periods = pd.period_range("2026-12", periods=1, freq="M")
    names = list(contract.SCENARIOS)
    supply = pd.DataFrame(
        {s: [high_supply if s == "high_production" else base_supply] for s in names},
        index=periods,
    )
    demand = pd.DataFrame({s: [1.8] for s in names}, index=periods)
    storage = pd.DataFrame({s: [0.0] for s in names}, index=periods)
    return supply, demand, storage, pd.Series([25.0], index=periods)


def test_a_supply_surprise_becomes_constrained_volume_not_more_exports():
    """The whole mechanism. Once capacity binds, a high_production case must
    NOT export more -- the extra gas has nowhere to go and becomes
    constrained volume. Repeating base across the nine scenarios defeats
    exactly this, and makes the balance's discrepancy column a fabrication."""
    from forecast import dispatch_scenarios

    out = dispatch_scenarios(*_scenarios())
    month = pd.Period("2026-12", freq="M")
    assert out.loc[(month, "base"), "net_exports"] == pytest.approx(24.2)
    assert out.loc[(month, "base"), "constrained_volume"] == pytest.approx(0.0)
    assert out.loc[(month, "high_production"), "net_exports"] == pytest.approx(25.0)
    assert out.loc[(month, "high_production"), "constrained_volume"] == pytest.approx(1.7)


def test_the_contract_value_differs_by_scenario_once_capacity_binds():
    from forecast import dispatch_scenarios

    out = to_contract(
        dispatch_scenarios(*_scenarios()),
        datetime.date(2026, 11, 21),
        datetime.date(2026, 11, 20),
    )
    months = out[out.period_type == "month"]
    base = months[months.scenario == "base"].value.iloc[0]
    high = months[months.scenario == "high_production"].value.iloc[0]
    assert high != base


def test_a_period_indexed_frame_is_refused_rather_than_repeated_as_base():
    """Silently repeating base is the defect. Refusing is the fix."""
    from forecast import dispatch_scenarios  # noqa: F401

    with pytest.raises(ValueError, match="scenario"):
        to_contract(_frame(), datetime.date(2026, 11, 21), datetime.date(2026, 11, 20))


# --- source_vintage (review C1) ---------------------------------------------


def test_source_vintage_is_the_input_observation_date_not_the_run_date():
    """`contract.require_fresh` reads `source_vintage`. Writing the run date
    into it makes a months-old NAGF drop report as fresh -- nullifying the
    one guarantee this component's README leads with."""
    from forecast import dispatch_scenarios

    out = to_contract(
        dispatch_scenarios(*_scenarios()),
        datetime.date(2027, 3, 1),
        datetime.date(2026, 11, 20),
    )
    assert set(out.source_vintage) == {"2026-11-20"}
    assert set(out.issued_at) == {"2027-03-01"}


def test_a_stale_drop_now_fails_the_shared_freshness_check():
    """The regression guard for C1: before this, a run in March 2027 off a
    November 2026 drop passed require_fresh with an age of zero days."""
    from forecast import dispatch_scenarios

    out = to_contract(
        dispatch_scenarios(*_scenarios()),
        datetime.date(2027, 3, 1),
        datetime.date(2026, 11, 20),
    )
    vintage = datetime.date.fromisoformat(out.source_vintage.iloc[0])
    with pytest.raises(contract.StaleInputError):
        contract.require_fresh("NetExports", vintage, 45, datetime.date(2027, 3, 1))


def test_the_marketed_supply_series_has_a_magnitude_band_too():
    """`validate` SKIPS a component with no band. This branch added
    SupplyMarketed (~31 Bcf/d) and gave it none, so a Bcf/month error in the
    wet series assembles silently -- the same hole NetExports got a band for."""
    assert "SupplyMarketed" in contract.MAGNITUDE
    low, high = contract.MAGNITUDE["SupplyMarketed"]
    assert low <= 31.0 <= high


# --- a runnable path (I6) ---------------------------------------------------


def test_the_dispatch_is_built_from_component_contract_csvs():
    """The gate's `passes` was asserted from a hand-typed 21.836, which
    proves two numbers are within 8% of each other -- arithmetic, not a
    property of the component. This builds the dispatch the way a run does:
    pipeline supply, summed local demand and storage off the contract CSVs.

    The number moved from 21.96 when field use stopped being a demand term.
    It is now a deduction from marketed production taken BEFORE the
    marketed-to-dry shrink, because lease and plant fuel burns at the
    wellhead and in the plant and never reaches a pipeline, so what comes
    off the dry series is `FieldUse x DRY_FACTOR` rather than `FieldUse`.
    The difference is `1.19 x (1 - 0.763) = 0.282`, and that is the whole of
    it -- see `pricing/tests/test_balance.py`.
    """
    from forecast import build

    frame = build(
        _balance_paths(include_net_exports=False),
        today=datetime.date(2026, 11, 21),
    )
    month = pd.Period("2026-12", freq="M")
    # (23.8 dry - 1.19 field use x 0.763) pipeline supply
    #   - (0.03+0.02+0.26+0.44) local demand - (-0.1) storage
    assert frame.loc[(month, "base"), "net_exports"] == pytest.approx(22.24, abs=0.01)
    assert frame.loc[(month, "base"), "capacity"] == pytest.approx(25.254, abs=0.001)
    assert not frame.loc[(month, "base"), "binding"]


def test_that_built_dispatch_passes_the_reconciliation_gate():
    """Now a property of the component rather than of a literal."""
    import reconcile
    from forecast import build

    frame = build(
        _balance_paths(include_net_exports=False),
        today=datetime.date(2026, 11, 21),
    )
    gate = reconcile.reconcile(
        frame.xs("base", level="scenario"),
        {"exports_bcf_d": 19.471, "residual_share": 0.080},
    )
    assert gate["passes"], gate


def test_a_run_writes_the_contract_the_sidecar_and_the_summary(tmp_path):
    """`_main` parsed three arguments, discarded all of them and raised, so
    `validated: false` and the gate's verdict never reached disk at all."""
    import json

    from forecast import run

    written = run(
        _balance_paths(include_net_exports=False),
        out=tmp_path,
        today=datetime.date(2026, 11, 21),
        source_vintage=datetime.date(2026, 11, 20),
        nagf={"exports_bcf_d": 19.471, "residual_share": 0.080},
    )
    for name in ("net_exports.csv", "net_exports_sidecar.csv", "summary.json"):
        assert (tmp_path / name).exists(), name
    body = json.loads((tmp_path / "summary.json").read_text())
    assert body["validated"] is False
    assert body["reconciliation"]["passes"] is True
    assert written["contract_rows"] > 0
    contract.validate(pd.read_csv(tmp_path / "net_exports.csv"), "NetExports")


def test_a_run_without_a_drop_records_that_the_gate_could_not_run():
    """No reconciliation is honest. A fabricated pass is not."""
    from forecast import run

    body = run(
        _balance_paths(include_net_exports=False),
        out=None,
        today=datetime.date(2026, 11, 21),
        source_vintage=datetime.date(2026, 11, 20),
        nagf=None,
    )
    assert body["reconciliation"] is None
    assert "no NAGF drop" in body["reconciliation_note"]
    assert body["validated"] is False


# --- utilisation as a continuous feature, not a binary cliff ---------------


def test_the_sidecar_emits_utilisation():
    """Measured on 25 months of Waha SPOT: the congestion premium is a
    convex RAMP in utilisation, not a cliff at nameplate. Non-summer
    utilisation tertiles run +1.57 / +0.65 / -3.15 $/MMBtu with 11% / 43% /
    92% of days below zero -- monotonic, with no regression at all. A binary
    `binding` flag that fires only above 100% cannot carry that, so the
    pricing model needs the continuous level."""
    daily_capacity = pd.Series(
        25.0, index=pd.date_range("2026-12-01", "2027-05-31", freq="D")
    )
    side = sidecar(_frame(), daily_capacity)
    assert "utilisation" in side.columns
    first = side.iloc[0]
    assert first.utilisation == pytest.approx(
        first.net_exports_bcf_d / first.capacity_bcf_d, abs=1e-6
    )
    assert 0.0 < first.utilisation < 1.0
