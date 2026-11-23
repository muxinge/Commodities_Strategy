"""The LP, and the dual that is the price.

The Waha price this component publishes is not a primal variable. It is the
shadow price on the balance constraint -- what one more Mcf of gas needing
to leave the basin does to the producer's total profit from disposal. That
is why there is a solver here at all: a greedy sort gives the identical
allocation today, and the whole point of the LP is the number the sort does
not hand back.

One node and parallel routes do sort by hand, so every test below is
checkable on paper, and one of them checks the solver against the hand
answer directly. The LP is here so that adding an interior node later is a
model change rather than a rewrite.
"""

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from lp import greedy_dual, solve  # noqa: E402

#: (name, netback $/MMBtu, capacity Bcf/d). The real stack's shape, rounded
#: so every answer below is arithmetic a reader can do.
GULF = ("gulf_coast", 2.0, 9.57)
DSW = ("desert_southwest", 1.0, 3.4)
FLARE = ("flare", 0.0, 0.323)
SHUT_IN = ("shut_in", -9.95, 1_000.0)


def test_the_dual_equals_the_marginal_routes_netback():
    """The whole model in one assertion: the price is what the last Mcf
    earns. 12.0 Bcf/d has to leave, the Gulf Coast takes 9.57 of it at
    $2.00, and the remaining 2.43 goes Desert Southwest at $1.00. The last
    Mcf earns a dollar, so the price is a dollar."""
    result = solve(must_leave=12.0, routes=[GULF, DSW])
    assert result["marginal_route"] == "desert_southwest"
    assert result["dual_usd_mmbtu"] == pytest.approx(1.0)
    assert result["allocation"]["gulf_coast"] == pytest.approx(9.57)
    assert result["allocation"]["desert_southwest"] == pytest.approx(2.43)


def test_slack_capacity_prices_at_the_best_route_available():
    """With only 5.0 Bcf/d to move, nothing but the Gulf Coast is needed, so
    the last Mcf earns the Gulf Coast netback and the cheaper routes never
    come into it."""
    result = solve(must_leave=5.0, routes=[GULF, DSW])
    assert result["marginal_route"] == "gulf_coast"
    assert result["dual_usd_mmbtu"] == pytest.approx(2.0)
    assert result["binding"] is False


def test_exhausting_the_pipes_drops_the_price_to_the_flare_route():
    """The cliff. Gulf Coast and Desert Southwest together are 12.97 Bcf/d;
    at 13.2 the only route left is flaring, which earns nothing. The price
    goes from a dollar to zero on 0.23 Bcf/d of extra gas, because the flare
    route is 1.3% of takeaway and there is almost nothing between full pipes
    and shutting wells in."""
    result = solve(must_leave=13.2, routes=[GULF, DSW, FLARE])
    assert result["marginal_route"] == "flare"
    assert result["dual_usd_mmbtu"] == pytest.approx(0.0)
    assert result["binding"] is True


def test_past_the_flare_route_the_price_is_the_shut_in_floor():
    """Everything full and still gas arriving: the producer is choosing
    between paying someone to take it and forgoing the oil, and the floor is
    what the oil was worth."""
    result = solve(must_leave=20.0, routes=[GULF, DSW, FLARE, SHUT_IN])
    assert result["marginal_route"] == "shut_in"
    assert result["dual_usd_mmbtu"] == pytest.approx(-9.95)


def test_the_dual_never_falls_below_the_shut_in_floor():
    """However much gas arrives. The floor is a choice the producer always
    has, so no amount of supply can price below it."""
    for must_leave in (20.0, 50.0, 200.0):
        result = solve(must_leave=must_leave, routes=[GULF, DSW, FLARE, SHUT_IN])
        assert result["dual_usd_mmbtu"] >= -9.95 - 1e-9


def test_the_solver_matches_the_hand_answer():
    """AMPL is here for the dual and for the interior nodes this model will
    grow, not because the arithmetic is hard. Where the arithmetic is easy
    it must agree with it, or the solver is set up wrong."""
    for must_leave in (1.0, 5.0, 9.57, 11.0, 12.97, 13.1, 14.0, 30.0):
        result = solve(must_leave=must_leave, routes=[GULF, DSW, FLARE, SHUT_IN])
        assert result["dual_usd_mmbtu"] == pytest.approx(
            greedy_dual(must_leave, [GULF, DSW, FLARE, SHUT_IN])
        ), must_leave


def test_the_allocation_fills_the_best_routes_first():
    result = solve(must_leave=13.2, routes=[GULF, DSW, FLARE, SHUT_IN])
    allocation = result["allocation"]
    assert allocation["gulf_coast"] == pytest.approx(9.57)
    assert allocation["desert_southwest"] == pytest.approx(3.4)
    assert allocation["flare"] == pytest.approx(0.23)
    assert allocation["shut_in"] == pytest.approx(0.0)


def test_the_allocation_sums_to_what_had_to_leave():
    """The balance constraint is an equality: associated gas arrives whether
    or not anyone wants it, so every Mcf is disposed of somehow. An
    inequality would let the model quietly make gas disappear, and a model
    that can make gas disappear never prices a shortage."""
    result = solve(must_leave=13.2, routes=[GULF, DSW, FLARE, SHUT_IN])
    assert sum(result["allocation"].values()) == pytest.approx(13.2)


def test_a_stack_that_cannot_absorb_the_gas_is_refused_loudly():
    """Without the shut-in route the LP is infeasible past 12.97 Bcf/d. An
    infeasible solve must say so: returning a dual from an infeasible
    problem would publish a price for a world that does not exist."""
    with pytest.raises(RuntimeError, match="infeasible|did not solve"):
        solve(must_leave=30.0, routes=[GULF, DSW])


def test_the_knife_edge_is_reported_rather_than_hidden():
    """At exactly 9.57 Bcf/d the Gulf Coast is precisely full and the dual
    is ambiguous -- either $2.00 or $1.00 is a valid shadow price, because
    the next Mcf costs a dollar and the last one earned two. The solver
    picks one; what matters is that the caller is told the answer sits on a
    boundary, since a published price that could legitimately be a dollar
    different is not a price to trade on quietly."""
    result = solve(must_leave=9.57, routes=[GULF, DSW])
    assert result["degenerate"] is True
    assert result["dual_usd_mmbtu"] in (pytest.approx(2.0), pytest.approx(1.0))


def test_an_ordinary_month_is_not_called_degenerate():
    assert solve(must_leave=12.0, routes=[GULF, DSW])["degenerate"] is False


def test_a_netbacks_frame_can_be_passed_straight_in():
    """`stack.netbacks` returns a frame and this is what consumes it, so the
    frame is the canonical input and the tuple list is the convenience."""
    import pandas as pd

    frame = pd.DataFrame(
        [
            {"route": name, "netback_usd_mmbtu": netback, "capacity_bcf_d": cap}
            for name, netback, cap in (GULF, DSW, FLARE, SHUT_IN)
        ]
    )
    assert solve(must_leave=12.0, routes=frame)["dual_usd_mmbtu"] == pytest.approx(1.0)


def test_negative_gas_to_dispose_of_is_refused():
    """Not a thing that can happen physically, and it would hand back a
    nonsense dual rather than failing."""
    with pytest.raises(ValueError, match="must_leave"):
        solve(must_leave=-1.0, routes=[GULF, DSW])
