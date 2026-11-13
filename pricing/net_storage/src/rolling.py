"""Rolling intrinsic: re-solve as the curve moves, keep the first decision.

For each simulated curve path the optimizer is re-run at every monthly
rebalance over the remaining strip, and only the front month's decision is
committed before rolling forward. That is the operating heuristic the
MathWorks webinar describes, used here to forecast quantity rather than value:
the output is a distribution of `S_net` per delivery month.
"""
import numpy as np
import pandas as pd
from dataclasses import replace

from solve import solve_schedule


def rolling_intrinsic(curve, asset, factors, ratchets, paths=200, seed=0,
                      simulate=None):
    """S_net per delivery month per path, in Bcf.

    Returns (scenarios, inventories): both DataFrames indexed by path with
    delivery months as columns.
    """
    from simulate import simulate_paths

    simulate = simulate or simulate_paths
    months = list(curve.index)
    drawn = simulate(curve, factors, months=len(months), paths=paths, seed=seed)

    # Salvage stands for gas carried past the horizon, so it is fixed once
    # from the full strip. Letting each rebalance recompute it from the
    # shrinking strip makes the final month's salvage equal its own price,
    # which leaves that month's decision economically arbitrary.
    if asset.salvage is None:
        asset = replace(
            asset, salvage=float(np.median(curve.to_numpy())) - asset.cost_withdraw
        )

    s_net = np.zeros((paths, len(months)))
    levels = np.zeros((paths, len(months)))
    for path in range(paths):
        inventory = asset.inv_start
        for step, month in enumerate(months):
            remaining = pd.Series(drawn[path, step, step:], index=months[step:])
            # The terminal condition applies to the end of the original strip.
            schedule = solve_schedule(
                remaining,
                replace(asset, inv_start=inventory),
                ratchets=ratchets,
            )
            s_net[path, step] = schedule.s_net.iloc[0]
            inventory = float(schedule.inventory.iloc[0])
            levels[path, step] = inventory
    index = pd.PeriodIndex(months, freq="M")
    return (
        pd.DataFrame(s_net, columns=index),
        pd.DataFrame(levels, columns=index),
    )


def scenario_table(scenarios, quantiles=(0.05, 0.25, 0.5, 0.75, 0.95)):
    """Months x scenarios summary of S_net, in Bcf."""
    table = scenarios.quantile(list(quantiles)).T
    table.columns = [f"p{int(q * 100):02d}" for q in quantiles]
    table.insert(0, "mean", scenarios.mean())
    table.insert(1, "worst", scenarios.min())
    table.insert(2, "best", scenarios.max())
    return table
