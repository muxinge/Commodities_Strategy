"""Rolling intrinsic: re-solve as the curve moves, keep the first decision.

For each simulated curve path the optimizer is re-run at every monthly
rebalance over the remaining strip, and only the front month's decision is
committed before rolling forward. That is the operating heuristic the
MathWorks webinar describes, used here to forecast quantity rather than value:
the output is a distribution of `S_net` per delivery month.

The valuation in this module -- `schedule_value`, `path_values`,
`rebalance_increments` -- is not part of that deliverable. It exists to test
the one falsifiable claim the webinar makes about the heuristic, that rolling
intrinsic never values below the intrinsic, and it is deliberately the LP's
own objective rather than a second opinion about what storage is worth.

Be careful which quantity the claim is about. What is non-negative here is the
*increment at each rebalance*: the plan already held stays feasible for the
remaining subproblem, so re-optimising at the new prices cannot value the
remaining plan below the carried one. The webinar's aggregate claim follows
from that only for a position whose intrinsic is hedged forward at t0 and
whose increments are hedged as they are captured. This loop keeps no hedge
ledger -- it re-optimises the physical schedule and commits the front month --
so the *realised physical* value along a path, `path_values` at the prices
actually struck, takes unhedged price risk and can land below the intrinsic.
That is the market moving, not a defect in the loop.
"""
import numpy as np
import pandas as pd
from dataclasses import replace
from typing import NamedTuple

from simulate import simulate_paths
from solve import MMBTU_PER_BCF, Asset, default_salvage, solve_schedule

#: **The shipped Monte Carlo configuration, and the single home for it.**
#:
#: `forecast.py` publishes the p50 across these paths and `backtest.py`
#: scores it. Those two constants used to live separately -- 300/7 in
#: `forecast`, 200/0 in `backtest` -- so the measured model was not the
#: shipped one. They are defined here, where the loop that consumes them
#: lives, and both import them; neither keeps its own copy, so they cannot
#: drift apart again.
#:
#: `rolling_intrinsic` performs `paths x months` MILP solves per curve, at a
#: zero branch-and-bound gap, so the count is a real cost: an 18-origin
#: backtest is `paths x 108` solves. Measured on the full Texas + New Mexico
#: footprint, 18 origins, seed 0:
#:
#:     paths   change MAE   mean |p50|   wall clock
#:        50       4.6123        4.996         156s
#:       100       4.9189        5.073         276s
#:       200       4.9005        5.148         539s
#:       300       4.9926        5.149         589s
#:
#: **That ladder is not path-count evidence, and must not be read as any.**
#: Every row is one draw at seed 0, and at 300 paths the seed alone moves
#: the scored MAE by 0.12 Bcf (4.9926 at seed 0, 4.8714 at seed 7) -- as
#: much as the entire 100-to-300 spread in the column above it. So the
#: ladder conflates Monte Carlo noise with the path-count effect and cannot
#: separate them; a second seed per row is the only thing that would. What
#: it does show is that 50 paths is visibly too few, 0.3 Bcf off the cluster
#: the other three form, and that nothing in the 100-300 range moves the
#: scored statistic by more than a fraction of the 2.0 Bcf gap to the best
#: baseline. The count was settled on that, not on which row scored best.
#:
#: The ladder's *direction* is a seed-0 property too, and it reverses: the
#: shipped 300 is the least flattering row at seed 0 and, at the seed
#: actually published, 4.87 is more flattering than three of the four rows
#: above. Neither statement is evidence about the path count.
PATHS = 300

#: In the backtest this is common random numbers across origins: every
#: origin draws its shocks from this seed, so two origins' paths differ
#: because their curves and calibrations differ, not because their draws
#: did. Only one seed has ever been run at the shipped count, and one
#: (seed 0) at the ladder above -- see the caveat there before reading any
#: difference between two rolling figures as a result.
SEED = 7


def fixed_salvage(curve, asset):
    """`asset` with its salvage credit pinned from the full strip.

    Salvage stands for gas carried past the horizon, so it is fixed once from
    the curve as observed. Letting each rebalance recompute it from the
    shrinking strip makes the final month's salvage equal its own price, which
    leaves that month's decision economically arbitrary -- and, because each
    subproblem would then carry a different terminal credit, breaks the chain
    that makes a rebalance's increment non-negative.

    Valuing a path at the prices its decisions were struck at has to use the
    same pinned credit the solves used, not a median of whatever prices
    happened to be struck, so callers of `path_values` pass an asset through
    here first.
    """
    if asset.salvage is not None:
        return asset
    return replace(asset, salvage=default_salvage(curve, asset))


def _salvage_price(prices, asset):
    """The salvage credit the LP would use for this strip, in $/MMBtu.

    Mirrors `solve_schedule`: an unset salvage falls back to the strip median
    net of withdrawal cost, and the credit is floored at zero.
    """
    salvage = default_salvage(prices, asset) if asset.salvage is None else asset.salvage
    return max(float(salvage), 0.0)


def schedule_value(schedule, prices, asset):
    """Dollar value of one schedule at `prices`, mirroring the LP objective.

    This is `model/storage.mod`'s `maximize value` recomputed in Python:
    injection pays `ask + cost_inject` and withdrawal receives
    `bid - cost_withdraw`, where `solve_schedule` sets `ask = F + half_spread`
    and `bid = F - half_spread`; monthly cashflows are discounted from the
    front of the strip; and terminal inventory is credited at salvage,
    undiscounted. Volumes are Bcf and prices $/MMBtu, converted at the repo's
    `MMBTU_PER_BCF` heat content.

    `schedule` carries `inject` / `withdraw` / `inventory` columns -- the
    frame `solve_schedule` returns -- and `prices` is a Series of $/MMBtu
    indexed by the same delivery months. The two are matched on their indexes
    rather than by position: the consumers here slice shrinking strips, and a
    silent off-by-one between a plan and the prices it is valued at would
    show up as an invariant violation rather than as an error.
    """
    aligned = pd.Series(prices).reindex(schedule.index)
    if aligned.isna().any():
        missing = list(aligned.index[aligned.isna()])
        raise ValueError(f"no price for delivery month(s) {missing}")
    prices = aligned.to_numpy(dtype=float)
    inject = np.asarray(schedule.inject, dtype=float)
    withdraw = np.asarray(schedule.withdraw, dtype=float)
    terminal = float(schedule.inventory.iloc[-1])
    return _value(inject, withdraw, terminal, prices, asset)


def _value(inject, withdraw, terminal, prices, asset):
    """The objective, on bare arrays, for one strip's worth of decisions."""
    discount = (1 + asset.annual_discount) ** (-np.arange(len(prices)) / 12)
    paid = prices + asset.half_spread + asset.cost_inject
    received = prices - asset.half_spread - asset.cost_withdraw
    flows = discount * (received * withdraw - paid * inject)
    return MMBTU_PER_BCF * (
        float(flows.sum()) + _salvage_price(prices, asset) * terminal
    )


def path_values(scenarios, levels, prices, asset):
    """Dollar value of each path's committed schedule, as a Series by path.

    `scenarios` and `levels` are the two frames `rolling_intrinsic` returns:
    the committed `s_net` per delivery month and the inventory each committed
    decision left behind. `prices` is either a Series of $/MMBtu indexed by
    delivery month -- valuing every path on one curve, which is how the
    intrinsic is measured -- or a `paths x months` frame of the price each
    decision was actually struck at, which is the realised physical value of
    operating the field along that path.

    `asset` must already carry a salvage credit, so pass it through
    `fixed_salvage` first. An unset credit means "take the median of this
    strip", which is right for a curve and wrong for a row of struck prices,
    and the substitution is silent and path-dependent. Required for a Series
    too, though the two agree there: a precondition that holds only for the
    harmless argument is one every caller tests green and discovers in the
    run that matters.

    `s_net` recovers injection and withdrawal separately because the model's
    `inject_mode` / `withdraw_mode` pair allows only one direction per month,
    so a positive net is all injection and a negative net all withdrawal.
    """
    if asset.salvage is None:
        raise ValueError(
            "path_values needs a pinned salvage credit: pass the asset through "
            "fixed_salvage(curve, asset) first. Left unset, terminal gas would "
            "be credited at the median of the prices handed in here rather "
            "than at the credit the schedules were solved against."
        )
    net = scenarios.to_numpy(dtype=float)
    inject = np.clip(net, 0.0, None)
    withdraw = np.clip(-net, 0.0, None)
    terminal = levels.to_numpy(dtype=float)[:, -1]
    if isinstance(prices, pd.DataFrame):
        struck = prices.reindex(columns=scenarios.columns).to_numpy(dtype=float)
    else:
        row = pd.Series(prices).reindex(scenarios.columns).to_numpy(dtype=float)
        struck = np.broadcast_to(row, net.shape)
    if np.isnan(struck).any():
        raise ValueError("prices do not cover every delivery month in scenarios")
    return pd.Series(
        [
            _value(inject[i], withdraw[i], terminal[i], struck[i], asset)
            for i in range(net.shape[0])
        ],
        index=scenarios.index,
    )


class Rebalance(NamedTuple):
    """One re-optimisation performed by the rolling loop.

    `prices` is the strip that solve saw -- delivery months `step` onward of
    the path's simulated curve -- and `schedule` is its whole plan over those
    months, of which the loop commits only the front row. `asset` carries the
    salvage credit pinned from the full strip, so a consumer values every
    rebalance on the terms the solves were given.
    """

    path: int
    step: int
    prices: pd.Series
    schedule: pd.DataFrame
    asset: Asset


def rebalances(curve, asset, factors, ratchets=None, paths=PATHS, seed=SEED,
               simulate=None):
    """Yield every re-optimisation the rolling loop performs, in order.

    The loop itself, exposed so that something other than the committed
    decision can be read off it: `rolling_intrinsic` keeps the front row,
    `rebalance_increments` compares each plan with the one it replaced. A
    generator rather than a list because a 300-path run over a six-month
    strip is 1,800 solved schedules and no consumer needs them all at once.
    """
    simulate = simulate or simulate_paths
    months = list(curve.index)
    drawn = simulate(curve, factors, months=len(months), paths=paths, seed=seed)
    asset = fixed_salvage(curve, asset)

    for path in range(paths):
        inventory = asset.inv_start
        for step in range(len(months)):
            remaining = pd.Series(
                drawn[path, step, step:], index=pd.PeriodIndex(months[step:], freq="M")
            )
            # The strip always ends on the original final month, so the
            # terminal floor and the salvage credit stay attached to the true
            # horizon however far the path has walked forward.
            schedule = solve_schedule(
                remaining,
                replace(asset, inv_start=inventory),
                ratchets=ratchets,
            )
            yield Rebalance(path, step, remaining, schedule, asset)
            inventory = float(schedule.inventory.iloc[0])


def rolling_intrinsic(curve, asset, factors, ratchets, paths=PATHS, seed=SEED,
                      simulate=None):
    """S_net per delivery month per path, in Bcf.

    Returns (scenarios, inventories): both DataFrames indexed by path with
    delivery months as columns.
    """
    months = list(curve.index)
    s_net = np.zeros((paths, len(months)))
    levels = np.zeros((paths, len(months)))
    for record in rebalances(
        curve, asset, factors, ratchets, paths=paths, seed=seed, simulate=simulate
    ):
        s_net[record.path, record.step] = record.schedule.s_net.iloc[0]
        levels[record.path, record.step] = float(record.schedule.inventory.iloc[0])
    index = pd.PeriodIndex(months, freq="M")
    return (
        pd.DataFrame(s_net, columns=index),
        pd.DataFrame(levels, columns=index),
    )


def rebalance_increments(curve, asset, factors, ratchets=None, paths=PATHS, seed=SEED,
                         simulate=None):
    """Dollar value each rebalance adds by re-optimising the remaining plan.

    A `paths x (months - 1)` frame; the column for delivery month `m` holds
    the increment captured at the rebalance that commits `m`, so the frame
    starts at the second delivery month. Each entry is the newly optimised
    remaining plan's value at the current prices less the
    value, at those same prices, of the plan carried in from the month
    before. The opening solve has no predecessor, so it has no increment.

    Non-negative by construction. The carried plan is still feasible for the
    subproblem being re-solved -- it opens on the inventory the committed
    decision actually left, runs over the same remaining months, and faces
    the same terminal floor and ratchet envelope -- so the optimum cannot
    come in below it. This is the per-rebalance statement that makes the
    MathWorks webinar's aggregate claim about rolling intrinsic true, and it
    holds without any hedge ledger: it says re-optimising never destroys
    value, not that the physical operation earns at least the intrinsic.
    """
    months = list(curve.index)
    out = np.zeros((paths, len(months) - 1))
    held = None
    for record in rebalances(
        curve, asset, factors, ratchets, paths=paths, seed=seed, simulate=simulate
    ):
        if record.step:
            carried = held.iloc[1:]  # the previous plan, minus the month now past
            out[record.path, record.step - 1] = schedule_value(
                record.schedule, record.prices, record.asset
            ) - schedule_value(carried, record.prices, record.asset)
        held = record.schedule
    return pd.DataFrame(out, columns=pd.PeriodIndex(months[1:], freq="M"))


def scenario_table(scenarios, quantiles=(0.05, 0.25, 0.5, 0.75, 0.95)):
    """Months x scenarios summary of S_net, in Bcf."""
    table = scenarios.quantile(list(quantiles)).T
    table.columns = [f"p{int(q * 100):02d}" for q in quantiles]
    table.insert(0, "mean", scenarios.mean())
    table.insert(1, "worst", scenarios.min())
    table.insert(2, "best", scenarios.max())
    return table
