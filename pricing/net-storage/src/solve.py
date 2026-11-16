"""Drive the AMPL storage model from Python.

AMPL does the optimization and nothing else: the ratchet envelope, the curve,
and every scenario loop are built here and passed in as data.

The deliverable is the primal schedule -- `s_net = inject - withdraw` in Bcf --
not the objective value. What the storage is *worth* is the pricing model's
question; this component only forecasts how much gas moves.
"""
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from amplpy import AMPL, OutputHandler

MODEL = Path(__file__).parent.parent / "model" / "storage.mod"
# Read once: the rolling loop calls solve_schedule hundreds of times per run,
# and the model text never changes between calls.
MODEL_TEXT = MODEL.read_text()


class _Quiet(OutputHandler):
    """Swallow solver banners; the loop runs thousands of solves."""

    def output(self, kind, message):
        pass


MMBTU_PER_BCF = 1.036e6  # the repo's existing heat-content assumption
SOLVER = "highs"


@dataclass(frozen=True)
class Asset:
    """Physical storage parameters, all in Bcf and Bcf/day."""

    inv_start: float
    inv_min: float
    inv_max: float
    inv_target: float
    peak_inject_bcf_d: float
    peak_withdraw_bcf_d: float
    cost_inject: float = 0.02        # $/MMBtu
    cost_withdraw: float = 0.02
    eta_inject: float = 1.0
    eta_withdraw: float = 1.0
    half_spread: float = 0.01        # $/MMBtu, assumed; Waha basis has no bid/ask
    # Gas left at the end is credited at this price. None means "the median of
    # the strip, net of withdrawal cost" -- it stands for the value of gas
    # carried into the next cycle. Crediting at the *final* month's price
    # instead makes selling in that month exactly break-even, so the last
    # decision becomes arbitrary.
    salvage: float | None = None
    # Off by default. Forward prices are already prices for future delivery,
    # so discounting them injects a pure time-value incentive: against a flat
    # curve the model sells early and buys back late purely to earn the
    # discount, producing cycling unrelated to any physical spread. The
    # deliverable here is the schedule, so that artifact matters more than the
    # second-order valuation effect. Turn it on when valuing, not scheduling.
    annual_discount: float = 0.0


def _upper_concave_lines(fill, value, capacity):
    """Lines whose minimum is the concave envelope over the fill points.

    The ratchet curve enters the LP as `rate <= intercept + slope * inventory`
    for each line, so the feasible set stays convex and the model stays linear.
    """
    inventory = np.asarray(fill) * capacity
    value = np.asarray(value, dtype=float)
    order = np.argsort(inventory)
    inventory, value = inventory[order], value[order]
    hull = [0]
    for index in range(1, len(inventory)):
        while len(hull) >= 2:
            (x0, y0), (x1, y1) = (
                (inventory[hull[-2]], value[hull[-2]]),
                (inventory[hull[-1]], value[hull[-1]]),
            )
            x2, y2 = inventory[index], value[index]
            # drop the middle point if it sits below the chord (not on the
            # upper hull)
            if (y1 - y0) * (x2 - x1) <= (y2 - y1) * (x1 - x0):
                hull.pop()
            else:
                break
        hull.append(index)
    lines = []
    for left, right in zip(hull[:-1], hull[1:]):
        x0, y0, x1, y1 = inventory[left], value[left], inventory[right], value[right]
        slope = (y1 - y0) / (x1 - x0) if x1 != x0 else 0.0
        lines.append((y0 - slope * x0, slope))
    if not lines:
        lines = [(float(value.max()), 0.0)]
    return lines


def _ratchet_lines(ratchets, capacity):
    inject = _upper_concave_lines(ratchets.fill, ratchets.max_inject_bcf_d, capacity)
    withdraw = _upper_concave_lines(ratchets.fill, ratchets.max_withdraw_bcf_d, capacity)
    # One LINES index set covers both; pad the shorter with a slack bound.
    width = max(len(inject), len(withdraw))
    loose = (1e3, 0.0)
    return (inject + [loose] * width)[:width], (withdraw + [loose] * width)[:width]


def default_ratchets(asset):
    """Flat limits, used when no estimated ratchet curve is supplied."""
    return pd.DataFrame(
        dict(
            fill=[0.0, 1.0],
            max_inject_bcf_d=[asset.peak_inject_bcf_d] * 2,
            max_withdraw_bcf_d=[asset.peak_withdraw_bcf_d] * 2,
        )
    )


def default_salvage(curve, asset):
    """Median strip price minus withdrawal cost, used when no salvage is set.

    Stands for the value of gas carried past the horizon. See `Asset.salvage`
    for why this has to be fixed from a curve that does not shrink.
    """
    return float(np.median(np.asarray(curve, dtype=float))) - asset.cost_withdraw


def solve_schedule(waha_curve, asset, ratchets=None, relax=False):
    """Optimal monthly schedule against one Waha outright strip.

    `waha_curve` is a Series of $/MMBtu indexed by delivery month.
    Returns a frame of inject / withdraw / inventory / s_net, in Bcf.
    """
    months = list(waha_curve.index)
    ratchets = default_ratchets(asset) if ratchets is None else ratchets
    inject_lines, withdraw_lines = _ratchet_lines(ratchets, asset.inv_max)

    ampl = AMPL()
    ampl.set_output_handler(_Quiet())
    ampl.eval(MODEL_TEXT)
    ampl.set["MONTHS"] = [str(m) for m in months]
    ampl.set["LINES"] = list(range(len(inject_lines)))
    labels = [str(m) for m in months]

    ampl.param["days"] = dict(zip(labels, [m.days_in_month for m in months]))
    ampl.param["ask"] = dict(zip(labels, waha_curve.to_numpy() + asset.half_spread))
    ampl.param["bid"] = dict(zip(labels, waha_curve.to_numpy() - asset.half_spread))
    ampl.param["discount"] = dict(
        zip(labels, [(1 + asset.annual_discount) ** (-i / 12) for i in range(len(months))])
    )
    ampl.param["mmbtu_per_bcf"] = MMBTU_PER_BCF
    ampl.param["cost_inject"] = asset.cost_inject
    ampl.param["cost_withdraw"] = asset.cost_withdraw
    ampl.param["eta_inject"] = asset.eta_inject
    ampl.param["eta_withdraw"] = asset.eta_withdraw
    ampl.param["inv_min"] = asset.inv_min
    ampl.param["inv_max"] = asset.inv_max
    ampl.param["inv_start"] = asset.inv_start
    ampl.param["inv_target"] = asset.inv_target
    salvage = default_salvage(waha_curve, asset) if asset.salvage is None else asset.salvage
    ampl.param["salvage"] = max(salvage, 0.0)
    ampl.param["inject_intercept"] = {i: a for i, (a, _) in enumerate(inject_lines)}
    ampl.param["inject_slope"] = {i: b for i, (_, b) in enumerate(inject_lines)}
    ampl.param["withdraw_intercept"] = {i: a for i, (a, _) in enumerate(withdraw_lines)}
    ampl.param["withdraw_slope"] = {i: b for i, (_, b) in enumerate(withdraw_lines)}
    ampl.param["big_m"] = max(asset.inv_max, asset.peak_withdraw_bcf_d * 31) * 2

    ampl.option["solver"] = SOLVER
    if relax:
        ampl.eval("option relax_integrality 1;")
    ampl.option["solver_msg"] = 0
    # Pin the branch-and-bound gaps shut. HiGHS defaults to mip_rel_gap=1e-4,
    # which is not a rounding tolerance but a licence to stop early: on a book
    # of this size it accepts a schedule thousands of dollars below the
    # optimum, and on a lossy-efficiency asset it does. Everything downstream
    # assumes an optimum -- the rolling loop's rebalance increments are
    # non-negative only because each subproblem is solved to optimality, and
    # the backtest scores schedules against each other across origins, where
    # an arbitrary 1e-4 of slack per solve is noise in the comparison.
    ampl.eval("option highs_options 'outlev=0 mip_rel_gap=0 mip_abs_gap=0';")
    ampl.solve(verbose=False)
    status = ampl.solve_result
    if status != "solved":
        raise RuntimeError(f"storage model did not solve: {status}")

    frame = pd.DataFrame(
        dict(
            inject=[ampl.var["inject"][m].value() for m in labels],
            withdraw=[ampl.var["withdraw"][m].value() for m in labels],
            inventory=[ampl.var["inventory"][m].value() for m in labels],
        ),
        index=pd.PeriodIndex(months, freq="M"),
    )
    frame["s_net"] = frame.inject - frame.withdraw
    frame.attrs["objective"] = ampl.get_objective("value").value()
    return frame
