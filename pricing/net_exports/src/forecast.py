"""Net exports as a capacity-constrained dispatch.

Net exports is neither a residual nor a free forecast. The power-market
production-cost framework splits the balance identity into terms that are
forecast exogenously — demand, and transmission *ratings* — and terms that
fall out of dispatch: flows, and the prices that are the duals on the binding
constraints. Mapped onto gas, the rating is takeaway capacity and the flow is

    net_exports = min(capacity, supply_dry - local_demand - net_storage)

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
cannot bear the price. The component's real output is the **constrained
volume**; converting that into a $/MMBtu basis needs the shut-in cost curve,
which is oil economics and belongs to the pricing model.
"""
from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path

import pandas as pd

import contract
import reconcile

#: Excess beyond which curtailment begins, Bcf/d. Below it the market clears
#: on price alone: producers pay to move gas rather than curtail oil, and the
#: basis absorbs the whole imbalance. This is a *stated assumption*, not a
#: measurement -- we have no shut-in cost curve, and the 2024 and 2026 Waha
#: episodes show the price going to -$9 without production visibly stopping,
#: so the threshold is deliberately high.
CURTAILMENT_THRESHOLD_BCF_D = 2.0

#: Scenarios that carry a view of their own versus those that repeat base.
#: Net exports inherits its spread from the components it dispatches, so it
#: has no independent weather or production view -- a warm month reaches it
#: as less local demand, not as a separate warm export case.
INNER = ("p25", "p75")
OUTER = ("p05", "p95")


def dispatch(supply_dry, local_demand, net_storage, capacity) -> dict:
    """One period's dispatch, Bcf/d.

    Returns ``wants_to_leave``, ``capacity``, ``net_exports``,
    ``constrained_volume``, ``curtailed_supply`` and ``binding``.

    Injection absorbs gas that would otherwise have to leave the basin, so it
    reduces what wants to go; withdrawal adds to it. Exports floor at zero: a
    basin consuming more than it produces imports, it does not export a
    negative quantity.
    """
    wants = supply_dry - local_demand - net_storage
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


def dispatch_frame(supply_dry, local_demand, net_storage, capacity) -> pd.DataFrame:
    """`dispatch` over aligned monthly Series, one row per period."""
    index = supply_dry.index
    rows = [
        dispatch(
            supply_dry[p], local_demand[p], net_storage[p], capacity[p]
        )
        for p in index
    ]
    return pd.DataFrame(rows, index=index)


def to_contract(frame: pd.DataFrame, today) -> pd.DataFrame:
    """The dispatch on the shared nine-scenario contract, Bcf/d.

    `NetExports` is the only component emitted. Capacity and constrained
    volume are not components of the balance — adding them would double-count
    — so they go to `sidecar` instead.

    A month whose capacity binds says so in `method`, because a consumer
    reading the contract alone otherwise cannot tell a capped export from a
    freely dispatched one.
    """
    horizon = contract.periods(today)
    available = sorted(frame.index, key=lambda p: (p.year, p.month))
    if not available:
        raise ValueError("to_contract: the dispatch frame has no periods")
    issued = str(today)

    rows = []
    for period, period_type in zip(horizon.period, horizon.period_type):
        key = period[:7]
        want = pd.Period(key, freq="M")
        if want in frame.index:
            row, fill = frame.loc[want], ""
        else:
            nearest = min(available, key=lambda p: abs((p - want).n))
            row = frame.loc[nearest]
            fill = f"; filled from the first forward month {nearest}"
        note = (
            "capacity binds: exports capped at "
            f"{row.capacity:.3f} Bcf/d, {row.constrained_volume:.3f} constrained"
            if row.binding
            else "dispatched freely; capacity not binding"
        )
        for scenario in contract.SCENARIOS:
            rows.append({
                "component": "NetExports",
                "period": period,
                "period_type": period_type,
                "scenario": scenario,
                "value": round(float(row.net_exports), 6),
                "node": "permian",
                "issued_at": issued,
                "source_vintage": issued,
                "method": (
                    f"min(capacity, supply_dry - local_demand - net_storage); {note}"
                    + ("; repeats base -- net exports inherits its spread from the "
                       "components it dispatches and has no independent view"
                       if scenario != "base" else "")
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
            "constrained_volume_bcf_d": round(float(row.constrained_volume), 6),
            "curtailed_supply_bcf_d": round(float(row.curtailed_supply), 6),
            "binding_days": binding_days,
            "days_in_month": len(days),
            "binding_frequency": round(binding_days / len(days), 6) if len(days) else 0.0,
            "synthetic": False,
        })
    return pd.DataFrame(rows)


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
        description="Write the NetExports forecast as a contract CSV."
    )
    parser.add_argument("--out", required=True)
    parser.add_argument("--sidecar", default=None)
    parser.add_argument("--today", default=None)
    args = parser.parse_args()
    today = (
        datetime.date.fromisoformat(args.today) if args.today else datetime.date.today()
    )
    raise SystemExit(
        "net exports has no standalone CLI yet: the dispatch needs supply, "
        "local demand and storage from their own component runs. Build it "
        "from `dispatch_frame` once those are assembled."
    )


if __name__ == "__main__":
    _main()
