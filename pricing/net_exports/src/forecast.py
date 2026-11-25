"""Net exports as a capacity-constrained dispatch.

Net exports is neither a residual nor a free forecast. The power-market
production-cost framework splits the balance identity into terms that are
forecast exogenously — demand, and transmission *ratings* — and terms that
fall out of dispatch: flows, and the prices that are the duals on the binding
constraints. Mapped onto gas, the rating is takeaway capacity and the flow is

    net_exports = min(capacity, pipeline_supply - local_demand - net_storage)

and the dual on that constraint is the Waha basis.

**Why the residual definition is the thing that breaks the model.** If net
exports is *defined* as `supply - demand - storage`, the identity always
closes, every supply surprise exports costlessly, and the gap between what
wants to leave and what can is zero by construction. All of the informational
content lives in that gap, so defining it away is why the balance has never
produced a price signal.

**What happens when the constraint binds** is a game of chicken, not a
curtailment. Permian gas is *associated*: it comes out with the oil whether
or not anyone wants it, because oil revenue carries the economics. So
producers pay to have the gas taken rather than shut in oil — which is why
Waha reaches −$3.70 monthly and −$9.52 intraday instead of stopping at zero.
It is the same mechanism that makes must-run renewables drive power prices
negative: inelastic supply that cannot back down.

Shut-in is therefore the **last** resort, and the price collapse is what
avoids it. `curtailed_supply` stays zero until the excess passes
`CURTAILMENT_THRESHOLD_BCF_D`, past which somebody's marginal well finally
cannot bear the price.

**What the price map downstream actually consumes is `utilisation`, not
`constrained_volume`.** This docstring used to name the constrained volume as
this component's real output. That was wrong in a way worth recording: the
constrained volume is zero in every month ever reconstructed, because
utilisation has never reached nameplate -- so it carries no information at
all. The price response is a convex ramp in utilisation that begins around
76%, long before the constraint binds, which is why `sidecar` emits
`utilisation` as the continuous feature.

Converting utilisation into a $/MMBtu basis still needs the shut-in cost
curve, which is oil economics and belongs to the pricing model. That curve is
measurable: Permian gas is associated, so to avoid flowing a marginal Mcf a
producer forgoes `oil_netback / GOR` of oil revenue, and STEO publishes both
Permian crude and marketed gas -- GOR is 4.49 Mcf/bbl and rising, putting the
floor near -$12.90/MMBtu at a $60/bbl netback. That floor is what bounds a
forecast into utilisation levels never observed, where a fitted slope
extrapolates to an impossible -$18.
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path

import pandas as pd

# Run as a script (`python src/forecast.py`) this file has to find both its
# own siblings and the shared pricing layer. Under pytest conftest.py already
# does it; doing it here too means the CLI does not depend on the test setup.
for _dir in (Path(__file__).resolve().parent, Path(__file__).resolve().parents[2]):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))

import contract  # noqa: E402
import reconcile  # noqa: E402

#: Excess beyond which curtailment begins, Bcf/d. Below it the market clears
#: on price alone: producers pay to move gas rather than curtail oil, and the
#: basis absorbs the whole imbalance. This is a *stated assumption*, not a
#: measurement -- we have no shut-in cost curve, and the 2024 and 2026 Waha
#: episodes show the price going to -$9 without production visibly stopping,
#: so the threshold is deliberately high.
CURTAILMENT_THRESHOLD_BCF_D = 2.0

def dispatch(pipeline_supply, local_demand, net_storage, capacity) -> dict:
    """One period's dispatch, Bcf/d.

    Returns ``wants_to_leave``, ``capacity``, ``net_exports``,
    ``constrained_volume``, ``curtailed_supply`` and ``binding``.

    Injection absorbs gas that would otherwise have to leave the basin, so it
    reduces what wants to go; withdrawal adds to it. Exports floor at zero: a
    basin consuming more than it produces imports, it does not export a
    negative quantity.
    """
    wants = pipeline_supply - local_demand - net_storage
    flow = max(min(wants, capacity), 0.0)
    excess = max(wants - capacity, 0.0)
    return {
        "wants_to_leave": wants,
        "capacity": capacity,
        "net_exports": flow,
        "constrained_volume": excess,
        "curtailed_supply": max(excess - CURTAILMENT_THRESHOLD_BCF_D, 0.0),
        "binding": bool(excess > 0),
    }


def dispatch_frame(pipeline_supply, local_demand, net_storage,
                   capacity) -> pd.DataFrame:
    """`dispatch` over aligned monthly Series, one row per period."""
    index = pipeline_supply.index
    rows = [
        dispatch(
            pipeline_supply[p], local_demand[p], net_storage[p], capacity[p]
        )
        for p in index
    ]
    return pd.DataFrame(rows, index=index)


def dispatch_scenarios(pipeline_supply, local_demand, net_storage,
                       capacity) -> pd.DataFrame:
    """Dispatch every contract scenario, indexed by ``(period, scenario)``.

    `pipeline_supply`, `local_demand` and `net_storage` are period-indexed frames
    with one column per scenario, as the component CSVs supply them; capacity
    is a Series, because a pipeline's rating is exogenous and does not vary
    by weather or production case.

    **This is the component's mechanism, and it only exists per scenario.**
    Run one dispatch and repeat it across the nine, and a `high_production`
    supply surprise shows up as more exports -- which is precisely what a
    bound pipeline cannot deliver. Dispatched per scenario, the same surprise
    lands in `constrained_volume` once capacity binds, and the balance's
    `net_exports_discrepancy` stays honest instead of reporting a gap that is
    an artifact of the repeat.
    """
    scenarios = [s for s in contract.SCENARIOS if s in pipeline_supply.columns]
    missing = [s for s in contract.SCENARIOS if s not in pipeline_supply.columns]
    if missing:
        raise ValueError(
            "dispatch_scenarios: pipeline_supply is missing scenario(s) "
            f"{missing}; the dispatch has no view of its own and cannot "
            "invent one -- supply it from the component's contract rows"
        )
    rows, index = [], []
    for period in pipeline_supply.index:
        for scenario in scenarios:
            rows.append(dispatch(
                pipeline_supply.at[period, scenario],
                local_demand.at[period, scenario],
                net_storage.at[period, scenario],
                capacity[period],
            ))
            index.append((period, scenario))
    return pd.DataFrame(
        rows, index=pd.MultiIndex.from_tuples(index, names=["period", "scenario"])
    )


def to_contract(frame: pd.DataFrame, today, source_vintage) -> pd.DataFrame:
    """The dispatch on the shared nine-scenario contract, Bcf/d.

    `NetExports` is the only component emitted. Capacity and constrained
    volume are not components of the balance — adding them would double-count
    — so they go to `sidecar` instead.

    `frame` must carry the `(period, scenario)` index `dispatch_scenarios`
    produces. A period-only frame is **refused**, not quietly repeated across
    the nine: the repeat is what turns a bound pipeline into one that exports
    a supply surprise it cannot physically move.

    `source_vintage` is the newest input observation date — the NAGF drop's
    `as_of`, not the run date. `contract.require_fresh` reads this field, so
    writing `today` into it reports a months-old manual drop as zero days
    old, nullifying the one guarantee this component leads with.

    A month whose capacity binds says so in `method`, because a consumer
    reading the contract alone otherwise cannot tell a capped export from a
    freely dispatched one.
    """
    if not isinstance(frame.index, pd.MultiIndex) or "scenario" not in (
        frame.index.names or ()
    ):
        raise ValueError(
            "to_contract: the dispatch frame needs a (period, scenario) index "
            "from dispatch_scenarios. A period-only frame would be repeated "
            "across all nine scenarios, which reports a bound pipeline as "
            "exporting a supply surprise it cannot move"
        )
    months = frame.index.get_level_values("period")
    available = sorted(set(months), key=lambda p: (p.year, p.month))
    if not available:
        raise ValueError("to_contract: the dispatch frame has no periods")
    issued, vintage = str(today), str(source_vintage)

    horizon = contract.periods(today)
    rows = []
    for period, period_type in zip(horizon.period, horizon.period_type):
        want = pd.Period(period[:7], freq="M")
        if want in available:
            source, fill = want, ""
        else:
            source = min(available, key=lambda p: abs((p - want).n))
            fill = (
                f"; filled from {source}, the nearest month the dispatch covers"
                if want < available[0] or want > available[-1]
                else f"; filled from {source}"
            )
        for scenario in contract.SCENARIOS:
            row = frame.loc[(source, scenario)]
            note = (
                "capacity binds: exports capped at "
                f"{row.capacity:.3f} Bcf/d, {row.constrained_volume:.3f} constrained"
                if row.binding
                else "dispatched freely; capacity not binding"
            )
            rows.append({
                "component": "NetExports",
                "period": period,
                "period_type": period_type,
                "scenario": scenario,
                "value": round(float(row.net_exports), 6),
                "node": "permian",
                "issued_at": issued,
                "source_vintage": vintage,
                "method": (
                    f"min(capacity, pipeline_supply - local_demand - "
                    f"net_storage); {note}"
                    + f"; dispatched at the {scenario} case of supply, local "
                      "demand and storage -- capacity is exogenous and does "
                      "not vary by scenario"
                    + fill
                ),
            })
    return pd.DataFrame(rows, columns=list(contract.CORE_COLUMNS))


def sidecar(frame: pd.DataFrame, daily_capacity: pd.Series) -> pd.DataFrame:
    """What the contract schema cannot carry, for the pricing model.

    Capacity and constrained volume are flows but not components; binding
    frequency is not a flow at all. And the frequency is the number that
    matters: a regime that switches within a month cannot be represented by
    a monthly mean, which is exactly why the monthly headroom regression
    found nothing.

    `utilisation` ships beside them because that is the variable the price
    actually responds to. It is continuous and the response is convex, so a
    binary `binding` flag -- which cannot fire below nameplate -- discards
    the signal entirely.
    """
    rows = []
    for period, row in frame.iterrows():
        days = daily_capacity[daily_capacity.index.to_period("M") == period]
        binding_days = int((days < row.wants_to_leave).sum())
        rows.append({
            "period": str(period),
            "capacity_bcf_d": round(float(row.capacity), 6),
            "wants_to_leave_bcf_d": round(float(row.wants_to_leave), 6),
            "net_exports_bcf_d": round(float(row.net_exports), 6),
            # Continuous, because the congestion premium measured on 25
            # months of Waha spot is a convex RAMP in this number, not a
            # cliff at nameplate: non-summer utilisation tertiles run
            # +1.57 / +0.65 / -3.15 $/MMBtu with 11% / 43% / 92% of days
            # below zero. `binding` fires only above 100% and so carries
            # none of that -- see README, "what the loading curve shows".
            "utilisation": round(
                float(row.net_exports) / float(row.capacity), 6
            ) if float(row.capacity) else 0.0,
            "constrained_volume_bcf_d": round(float(row.constrained_volume), 6),
            "curtailed_supply_bcf_d": round(float(row.curtailed_supply), 6),
            "binding_days": binding_days,
            "days_in_month": len(days),
            "binding_frequency": round(binding_days / len(days), 6) if len(days) else 0.0,
            "synthetic": False,
        })
    return pd.DataFrame(rows)


def build(paths, today, capacity_series=None) -> pd.DataFrame:
    """The dispatch, built from the other components' contract CSVs.

    `paths` are the component files `balance.assemble` reads, and the supply
    term is its `pipeline_supply` column — **not** `Supply`. `pricing/supply`
    emits `Supply` as dry gas and `SupplyMarketed` beside it, which gets the
    NGLs right; `pipeline_supply` goes one step further and takes off the
    lease and plant fuel, which is burned at the wellhead and in the plant
    and so never reaches a pipeline at all. Dispatching `Supply` instead
    would offer the stack 0.900 Bcf/d of gas that does not exist.

    Capacity comes from `capacity.monthly`, pinned to `today` so the survey's
    staleness guard applies to the one path the forecast actually takes.
    """
    import balance
    import capacity as capacity_mod

    wide = balance.assemble(list(paths))
    rows = wide[wide.period_type == "month"].copy()
    rows["month"] = [pd.Period(p[:7], freq="M") for p in rows.period]

    def pivot(column):
        return rows.pivot(index="month", columns="scenario", values=column)

    pipeline_supply = pivot("pipeline_supply")
    local_demand = pivot("local_demand")
    net_storage = pivot("NetStorage")
    months = pipeline_supply.index
    if capacity_series is None:
        capacity_series = capacity_mod.monthly(
            str(months.min()), str(months.max()), today=today
        )
    return dispatch_scenarios(
        pipeline_supply, local_demand, net_storage, capacity_series
    )


def run(paths, out, today, source_vintage, nagf=None, basis=None,
        capacity_series=None) -> dict:
    """One end-to-end run: dispatch, contract, sidecar, `summary.json`.

    `nagf` is the measured balance the reconciliation gate compares against.
    Without it the gate **does not run and says so** — `reconciliation` is
    null with a note. A component that reported a pass it could not compute
    would be worse than one that reports nothing.

    `out=None` builds everything and writes nothing, which is what the tests
    and a dry run want.
    """
    import reconcile

    frame = build(paths, today=today, capacity_series=capacity_series)
    base = frame.xs("base", level="scenario")
    rows = to_contract(frame, today, source_vintage)

    months = base.index
    span = pd.date_range(months.min().start_time, months.max().end_time, freq="D")
    daily_capacity = pd.Series(
        [float(base.capacity[day.to_period("M")]) for day in span], index=span
    )
    side = sidecar(base, daily_capacity)

    if nagf is None:
        body = {
            "component": "NetExports",
            "validated": False,
            "validated_reason": reconcile.VALIDATED_REASON,
            "reconciliation": None,
            "reconciliation_note": (
                "the gate did not run: no NAGF drop was supplied. The drop is "
                "a manual terminal export and there is no API, so a run "
                "without one is normal -- but a pass it could not compute "
                "would be a fabrication, so nothing is claimed here."
            ),
        }
    else:
        body = reconcile.summary(
            base, nagf, base, pd.Series(dtype="float64") if basis is None else basis
        )
    body["issued_at"] = str(today)
    body["source_vintage"] = str(source_vintage)
    body["contract_rows"] = int(len(rows))
    body["months"] = [str(m) for m in months]
    body["capacity_bcf_d"] = round(float(base.capacity.iloc[0]), 4)
    # Documented-but-excluded capacity, so a flat forward strip is not read
    # as knowledge we do not have. See capacity.KNOWN_UNMODELLED.
    import capacity as capacity_mod

    body["unmodelled_additions_bcf_d"] = {
        str(m): capacity_mod.unmodelled_additions(m) for m in months
    }

    if out is not None:
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        rows.to_csv(out / "net_exports.csv", index=False)
        side.to_csv(out / "net_exports_sidecar.csv", index=False)
        (out / "summary.json").write_text(json.dumps(body, indent=2) + "\n")
    return body


def write_summary(path, dispatch_frame, nagf, indicator, basis) -> Path:
    """Write `summary.json` -- the component's own account of itself.

    A consumer reads the file, not the dict, so the negative finding has to
    survive to disk: a mechanism that could not be demonstrated, published
    beside a summary that is silent about it, reads as one that works.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = reconcile.summary(dispatch_frame, nagf, indicator, basis)
    path.write_text(json.dumps(body, indent=2) + "\n")
    return path


def _main() -> None:
    parser = argparse.ArgumentParser(
        description="Dispatch net exports and write the contract, sidecar and "
                    "summary. Supply must be the DRY series."
    )
    parser.add_argument(
        "--inputs", required=True,
        help="directory of the other components' contract CSVs (Supply, "
             "Residential, Commercial, Industrial, PowerBurn, FieldUse, "
             "NetStorage); resolved by component, not by filename",
    )
    parser.add_argument("--out", required=True, help="output directory")
    parser.add_argument(
        "--source-vintage", required=True,
        help="newest input observation date -- the NAGF drop's as_of. NOT the "
             "run date: contract.require_fresh reads this field, so a run "
             "date here reports a months-old manual drop as fresh.",
    )
    parser.add_argument("--today", default=None)
    parser.add_argument(
        "--nagf-exports", type=float, default=None,
        help="measured exports Bcf/d from the NAGF drop. Omit it and the "
             "reconciliation gate does not run, and says so.",
    )
    args = parser.parse_args()
    today = (
        datetime.date.fromisoformat(args.today) if args.today else datetime.date.today()
    )
    inputs = Path(args.inputs)
    # Resolve by COMPONENT, not by filename. This used to build one path per
    # component -- Supply.csv, Residential.csv, FieldUse.csv and four more --
    # and those names have never existed in pricing/runs/, which packs the four
    # non-power demand components into demand.csv. The documented command
    # therefore failed on a directory holding every component it needs. Every
    # contract row states its own component, so balance.resolve_components asks
    # which file CARRIES one instead of guessing what it is called.
    #
    # `prefer` states the PowerBurn calibration: pricing/runs/ holds power.csv,
    # power_observed.csv and power_raw.csv, all carrying PowerBurn. power.csv is
    # what this component's own publish.py reads, so the two stay consistent.
    import balance

    try:
        resolved = balance.resolve_components(inputs, prefer=("power.csv",))
    except Exception as error:
        raise SystemExit(str(error))
    paths = sorted(set(resolved.values()))
    body = run(
        paths,
        out=Path(args.out),
        today=today,
        source_vintage=datetime.date.fromisoformat(args.source_vintage),
        nagf=(
            None if args.nagf_exports is None
            else {"exports_bcf_d": args.nagf_exports}
        ),
    )
    gate = body.get("reconciliation")
    verdict = (
        "gate did not run (no NAGF drop)" if gate is None
        else f"gate {'PASSES' if gate['passes'] else 'FAILS'} "
             f"at {gate['gap_share']:.1%} against a {gate['tolerance']:.1%} tolerance"
    )
    print(f"net exports: {body['contract_rows']} contract rows, {verdict}, "
          f"validated={body['validated']}")


if __name__ == "__main__":
    _main()
