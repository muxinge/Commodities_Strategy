"""Solve the disposal problem and read the price off the dual.

The price is not a primal variable. It is the shadow price on the balance
constraint: what one more Mcf of gas needing to leave the Permian does to
the producer's total profit from getting rid of it. With the routes sorted
by what they earn, that is the netback of the marginal route -- the last one
the gas reaches.

A greedy sort gives the identical allocation today, and `greedy_dual` is
here so the tests can say so. The solver is here because the sort does not
hand back a dual, and because adding an interior node -- a hub where two
routes compete for the same upstream segment -- should be a change to
`disposal.mod` rather than a rewrite of a sort.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from amplpy import AMPL, OutputHandler

MODEL = Path(__file__).resolve().parent.parent / "model" / "disposal.mod"
# Read once: the nine scenarios times the forward strip is a few hundred
# solves per run and the model text never changes between them.
MODEL_TEXT = MODEL.read_text()

SOLVER = "highs"

#: How close two routes' netbacks have to be, in $/MMBtu, before the answer
#: is called a knife edge. Not a solver tolerance -- a reporting threshold.
#: At a boundary the dual is genuinely ambiguous: the last Mcf earned one
#: route's netback and the next would earn the other's, and both are valid
#: shadow prices. A published price that could legitimately be a dollar
#: different is not a price to hand over quietly, so it is flagged.
DEGENERACY_TOL_BCF_D = 1e-6


class _Quiet(OutputHandler):
    """Swallow solver banners; a run does hundreds of solves."""

    def output(self, kind, message):
        pass


def _as_routes(routes) -> list[tuple[str, float, float]]:
    """Normalise either accepted input to `(name, netback, capacity)`.

    `stack.netbacks` returns a frame and that is the canonical input; the
    tuple list is the convenience that makes the tests readable on paper.
    """
    if isinstance(routes, pd.DataFrame):
        missing = {"route", "netback_usd_mmbtu", "capacity_bcf_d"} - set(routes.columns)
        if missing:
            raise ValueError(
                f"routes frame is missing column(s) {sorted(missing)}; it "
                f"should come from `stack.netbacks()`."
            )
        return [
            (str(row.route), float(row.netback_usd_mmbtu), float(row.capacity_bcf_d))
            for row in routes.itertuples()
        ]
    return [(str(name), float(netback), float(cap)) for name, netback, cap in routes]


def greedy_dual(must_leave: float, routes) -> float:
    """The marginal route's netback, by hand.

    Only correct because this is a single-node problem with parallel routes.
    It exists to check the solver, not to replace it: the moment the network
    has an interior node this stops being right and `disposal.mod` keeps
    being right.
    """
    ordered = sorted(_as_routes(routes), key=lambda route: -route[1])
    remaining = float(must_leave)
    for _, netback, capacity in ordered:
        if remaining <= capacity:
            return netback
        remaining -= capacity
    raise RuntimeError(
        f"the stack holds {sum(c for _, _, c in ordered)} Bcf/d and "
        f"{must_leave} has to leave, so there is no marginal route."
    )


def solve(must_leave: float, routes) -> dict:
    """Dispose of `must_leave` Bcf/d at the best total profit, and price it.

    Returns `dual_usd_mmbtu` (the Waha price), `marginal_route`,
    `allocation`, `binding` (whether any route ran out), `degenerate`
    (whether the answer sits on a capacity boundary, where the dual is
    ambiguous) and `objective`.
    """
    must_leave = float(must_leave)
    if must_leave < 0.0:
        raise ValueError(
            f"must_leave = {must_leave} Bcf/d. Negative gas to dispose of is "
            f"not a physical state, and the LP would return a dual for it."
        )
    ordered = _as_routes(routes)
    if not ordered:
        raise ValueError("no disposal routes given, so there is nowhere to put the gas.")
    names = [name for name, _, _ in ordered]
    if len(set(names)) != len(names):
        raise ValueError(f"duplicate route name(s) in {names}.")

    ampl = AMPL()
    ampl.set_output_handler(_Quiet())
    ampl.eval(MODEL_TEXT)
    ampl.set["ROUTES"] = names
    ampl.param["netback"] = {name: netback for name, netback, _ in ordered}
    ampl.param["capacity"] = {name: capacity for name, _, capacity in ordered}
    ampl.param["must_leave"] = must_leave
    ampl.option["solver"] = SOLVER
    ampl.option["solver_msg"] = 0
    # Solved to optimality, not to a gap. The output is a DUAL, and a dual
    # read off a solution that stopped early is a price for a plan nobody
    # chose.
    ampl.eval("option highs_options 'outlev=0';")
    ampl.solve(verbose=False)

    status = ampl.solve_result
    if status != "solved":
        total = sum(capacity for _, _, capacity in ordered)
        raise RuntimeError(
            f"the disposal LP did not solve: {status}. {must_leave} Bcf/d has "
            f"to leave and the stack holds {total:.3f}. Every stack needs a "
            f"shut-in route, which is unbounded, because a producer can "
            f"always stop producing -- without one the problem is infeasible "
            f"and an infeasible solve has no price to report."
        )

    allocation = {name: float(ampl.var["q"][name].value()) for name in names}
    dual = float(ampl.get_constraint("balance").dual())

    # The marginal route is the one the last Mcf reached: partly used, or --
    # at a boundary -- the worst route carrying anything.
    carrying = [(name, netback, cap) for name, netback, cap in ordered if allocation[name] > DEGENERACY_TOL_BCF_D]
    partial = [
        (name, netback)
        for name, netback, cap in carrying
        if allocation[name] < cap - DEGENERACY_TOL_BCF_D
    ]
    if partial:
        marginal = min(partial, key=lambda route: route[1])[0]
        degenerate = False
    elif carrying:
        marginal = min(carrying, key=lambda route: route[1])[0]
        # Every route carrying gas is exactly full, so the next Mcf would go
        # to a different route at a different netback: the dual is ambiguous.
        unused = [c for n, _, c in ordered if allocation[n] <= DEGENERACY_TOL_BCF_D]
        degenerate = bool(unused) and must_leave > DEGENERACY_TOL_BCF_D
    else:
        marginal = max(ordered, key=lambda route: route[1])[0]
        degenerate = False

    binding = any(
        allocation[name] >= cap - DEGENERACY_TOL_BCF_D and cap > 0.0
        for name, _, cap in ordered
    )

    return {
        "dual_usd_mmbtu": dual,
        "marginal_route": marginal,
        "allocation": allocation,
        "binding": binding,
        "degenerate": degenerate,
        "objective": float(ampl.get_objective("value").value()),
        "must_leave": must_leave,
    }
