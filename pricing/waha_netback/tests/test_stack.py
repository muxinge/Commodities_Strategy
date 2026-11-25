"""The disposal routes and what each one earns the producer.

This is NOT a merit order. A merit order ranks generators by the marginal
cost of producing the next unit, and nothing here is a cost of production:
Permian associated gas arrives because somebody is drilling for oil, and
arrives whether or not anyone wants the gas. What this module ranks is the
**economic profit a producer derives from getting rid of it** -- what the
gas earns at each destination after the tariff, against what it costs to
flare it or to stop producing the oil.

The distinction is not pedantic. It is why the price can be negative at
all: a producer with nowhere to put gas will pay to have it taken, up to
the point where shutting the well and forgoing the oil is cheaper. A merit
order cannot produce a negative price; a disposal problem produces one
whenever every route is full.
"""

import datetime
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import stack  # noqa: E402
from stack import (  # noqa: E402
    DESERT_SOUTHWEST_BCF_D,
    GULF_COAST_BCF_D,
    NET_REVENUE_INTEREST,
    RESIDUAL_BCF_D,
    available_capacity,
    netbacks,
    oil_netback,
    shut_in_netback,
)

#: Destination prices for a tight month, $/MMBtu. Gulf Coast is the Houston
#: Ship Channel level; the Desert Southwest is El Paso San Juan, which trades
#: at a discount to Henry Hub and is why that route is the second rung and
#: not the first.
PRICES = {"gulf_coast": 3.05, "desert_southwest": 2.10}
WTI_MIDLAND = 66.0

#: How far BELOW the Gulf Coast destination price the residual route earns,
#: $/MMBtu. REQUIRED of every caller and never defaulted: 49% of takeaway
#: has no observable destination price, and a default here would be the same
#: mistake as the flat local demand this project just spent a day removing.
#:
#: A spread and not a level, because a level fitted over 2022-2026 and
#: applied to a 2027 forward is a four-year-old dollar figure in a market
#: whose Henry Hub halved. `fit_residual_spread` produces it from slack
#: months.
RESIDUAL_SPREAD = 1.85


def test_the_routes_sort_by_what_the_gas_earns_not_by_what_it_cost_to_produce():
    """The ordering claim, stated as the thing it is. Each route's number is
    revenue at the destination less the tariff to reach it -- a profit from
    disposal, descending. Nothing in the sort reads a production cost,
    because the gas is a by-product and its production cost is already sunk
    in the oil well."""
    frame = netbacks("2026-05", PRICES, wti_midland=WTI_MIDLAND, residual_spread_usd=RESIDUAL_SPREAD)
    values = list(frame.netback_usd_mmbtu)
    assert values == sorted(values, reverse=True)
    assert frame.attrs["quantity"] == "economic profit from disposal, $/MMBtu"


def test_the_gulf_coast_earns_more_than_the_desert_southwest():
    """9.570 Bcf/d of Gulf Coast capacity against 3.399 to the Desert
    Southwest, and the Gulf Coast destination prices higher. If this ever
    inverted, the stack would fill the small route first and the dual would
    be wrong in every tight month."""
    frame = netbacks("2026-05", PRICES, wti_midland=WTI_MIDLAND, residual_spread_usd=RESIDUAL_SPREAD).set_index("route")
    assert (
        frame.at["gulf_coast", "netback_usd_mmbtu"]
        > frame.at["desert_southwest", "netback_usd_mmbtu"]
    )


def test_flaring_earns_less_than_any_pipe_and_more_than_shutting_in():
    """The two rungs below the pipes, in the only order they can be in. A
    producer flares rather than shuts in because flaring forgoes the gas
    revenue and keeps the oil; shutting in forgoes the oil too, and the oil
    is worth about fifty times the gas per barrel-equivalent."""
    frame = netbacks("2026-05", PRICES, wti_midland=WTI_MIDLAND, residual_spread_usd=RESIDUAL_SPREAD).set_index("route")
    pipes = frame.loc[["gulf_coast", "desert_southwest"], "netback_usd_mmbtu"].min()
    assert frame.at["flare", "netback_usd_mmbtu"] < pipes
    assert frame.at["shut_in", "netback_usd_mmbtu"] < frame.at["flare", "netback_usd_mmbtu"]


def test_the_shut_in_floor_uses_net_revenue_interest():
    """The operator forgoes their NET share of the oil and stops paying
    royalty on it, so the loss is scaled by NRI.

    At $66 WTI Midland, NRI gives -$13.05 and working interest -$16.95. Both
    sit below the worst Waha daily print on record, -$9.52, so neither is
    excluded by it. An earlier version of this test read -$9.96 and concluded
    "the data picks NRI" from a 40-cent margin; that was wrong twice over --
    the comparison is against a fixed $66 barrel rather than each day's own
    oil price, and the floor was missing the dry-gas shrink. See
    `test_the_data_does_not_discriminate_nri_from_working_interest`."""
    assert shut_in_netback(wti_midland=WTI_MIDLAND) == pytest.approx(-13.05, abs=0.15)
    assert shut_in_netback(wti_midland=WTI_MIDLAND) < -9.52


def test_nri_and_the_oil_netback_are_separate_constants():
    """So they cannot quietly merge into one fudge factor that explains any
    floor you like."""
    import ast
    import inspect

    assert NET_REVENUE_INTEREST == 0.77
    # The docstring is allowed to mention it -- and should, since a reader
    # needs to know where the interest went. The CODE may not read it.
    tree = ast.parse(inspect.getsource(oil_netback).strip())
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert "NET_REVENUE_INTEREST" not in names


def test_the_oil_netback_is_the_stated_form():
    """`(WTI_Midland - 2.00) * (1 - 0.052) - 0.50`: a flat gathering and
    quality deduct, then severance, then a variable marketing deduct. At $66
    that is $60.17, a ratio of 0.912, which sits inside the 96-99% of WTI
    Cushing that operators report realising -- the two deducts and the
    Midland differential together."""
    assert oil_netback(66.0) == pytest.approx(60.172, abs=0.001)
    assert oil_netback(66.0) / 66.0 == pytest.approx(0.912, abs=0.002)


def test_only_the_usage_component_of_the_tariff_enters_the_netback():
    """The reservation charge is sunk: it is paid whether or not gas flows,
    so including it would wrongly demote a route that is already paid for.
    `tariffs.OBJECTIVE_COLUMNS` enforces this upstream and the frame
    declares it here, so a reader can see the demand charge was left out on
    purpose rather than forgotten."""
    frame = netbacks("2026-05", PRICES, wti_midland=WTI_MIDLAND, residual_spread_usd=RESIDUAL_SPREAD)
    assert frame.attrs["tariff_basis"] == "usage + EPC + fuel retention; reservation excluded"


def test_the_capacities_sum_to_the_measured_takeaway():
    """25.254 Bcf/d, measured off the NAGF Origin_Dest survey over 23
    complete days. The three route capacities must account for all of it:
    a route left out is gas the stack thinks has nowhere to go."""
    total = GULF_COAST_BCF_D + DESERT_SOUTHWEST_BCF_D + RESIDUAL_BCF_D
    assert total == pytest.approx(25.254, abs=0.01)


def test_the_residual_route_is_declared_as_fitted_not_observed():
    """Mexico, Mid-Continent and Other Intrastate are 12.285 Bcf/d, 49% of
    takeaway, and none of the three has an independent destination price --
    Mexico settles against Waha itself, and NAGF reports Other Intrastate's
    destination as `***Unspecified***`. Its netback is fitted from slack
    months, which is a weaker claim than the other two routes make, and the
    frame has to say so."""
    frame = netbacks("2026-05", PRICES, wti_midland=WTI_MIDLAND, residual_spread_usd=RESIDUAL_SPREAD).set_index("route")
    assert frame.at["residual", "basis"] == "fitted"
    assert frame.at["residual", "netback_usd_mmbtu"] == pytest.approx(
        PRICES["gulf_coast"] - RESIDUAL_SPREAD
    )
    assert frame.at["gulf_coast", "basis"] == "observed"


def test_a_derate_is_refused_for_a_route_with_no_maintenance_source():
    """EPNG and Transwestern publish outage notices and are 4.9 of 25.254
    Bcf/d. The 9.570 Bcf/d Gulf Coast swing route publishes NOTHING --
    Whistler and Matterhorn post no notices at all, GCX and PHP post empty
    pages. Accepting a Gulf Coast derate would be inventing an observation,
    and inventing it in the direction that makes the model look better in
    exactly the spring months it currently misses."""
    with pytest.raises(ValueError, match="no maintenance source"):
        netbacks(
            "2026-05",
            PRICES,
            wti_midland=WTI_MIDLAND,
            residual_spread_usd=RESIDUAL_SPREAD,
            derates={"gulf_coast": 1.0},
        )


def test_a_derate_is_accepted_where_a_source_exists_and_reduces_capacity():
    frame = netbacks(
        "2026-05",
        PRICES,
        wti_midland=WTI_MIDLAND,
        residual_spread_usd=RESIDUAL_SPREAD,
        derates={"desert_southwest": 0.5},
    ).set_index("route")
    assert frame.at["desert_southwest", "capacity_bcf_d"] == pytest.approx(
        DESERT_SOUTHWEST_BCF_D - 0.5
    )


def test_a_derate_cannot_drive_capacity_negative():
    with pytest.raises(ValueError, match="exceeds"):
        netbacks(
            "2026-05",
            PRICES,
            wti_midland=WTI_MIDLAND,
            residual_spread_usd=RESIDUAL_SPREAD,
            derates={"desert_southwest": 99.0},
        )


def test_the_flare_route_is_capped_at_the_most_ever_observed():
    """0.3228 Bcf/d, the highest Permian flared-plus-vented month in the RRC
    summary tables. That is 1.3% of takeaway, and it is a revealed LOWER
    bound on what is permitted, not a legal ceiling -- Rule 32's actual
    limit is granted per permit and is not published. Capping at the
    observed maximum is the conservative reading: it is the cushion between
    full pipes and shut-in, and it being this thin is why the price falls
    off a cliff rather than drifting down."""
    frame = netbacks("2026-05", PRICES, wti_midland=WTI_MIDLAND, residual_spread_usd=RESIDUAL_SPREAD).set_index("route")
    assert frame.at["flare", "capacity_bcf_d"] == pytest.approx(0.3228, abs=0.001)
    assert frame.at["flare", "capacity_bcf_d"] / 25.254 < 0.02


def test_the_shut_in_route_absorbs_whatever_is_left():
    """A producer can always stop producing, so the last route has no
    capacity limit. Without it the LP would be infeasible in any month
    where supply exceeds every other route combined, and an infeasible LP
    publishes no price at all."""
    frame = netbacks("2026-05", PRICES, wti_midland=WTI_MIDLAND, residual_spread_usd=RESIDUAL_SPREAD).set_index("route")
    assert frame.at["shut_in", "capacity_bcf_d"] > 25.254


def test_a_route_whose_destination_has_no_price_is_dropped_not_zeroed():
    """A zero destination price would make the route look like the most
    expensive disposal available and its netback like the cheapest, which
    is the error that puts a priced rung in the wrong half of the stack."""
    frame = netbacks(
        "2026-05", {"gulf_coast": 3.05}, wti_midland=WTI_MIDLAND, residual_spread_usd=RESIDUAL_SPREAD
    )
    assert "desert_southwest" not in set(frame.route)
    assert "unpriced" in " ".join(frame.attrs["dropped"]).lower()


def test_available_capacity_refuses_a_route_it_does_not_know():
    with pytest.raises(ValueError, match="unknown route"):
        available_capacity("2026-05", derates={"not_a_route": 0.1})


def test_the_residual_spread_has_no_default():
    """49% of takeaway has no observable destination price. A default here
    would be the same defect as the flat 1.8 Bcf/d of local demand that
    `waha_price` carried for its whole life: a number nobody measured,
    sitting in the middle of the model, impossible to see from the outside."""
    import inspect

    parameter = inspect.signature(netbacks).parameters["residual_spread_usd"]
    assert parameter.default is inspect.Parameter.empty


def test_a_residual_spread_below_the_transport_cost_is_refused():
    """If the fit ever says the unpriced 49% earns MORE than the Gulf Coast,
    the stack's whole structure is wrong -- gas would be leaving by the route
    nobody can price in preference to the one everybody can. That is a
    finding to report, not an ordering to silently accept."""
    with pytest.raises(ValueError, match="not above"):
        netbacks("2026-05", PRICES, wti_midland=WTI_MIDLAND, residual_spread_usd=-1.0)


def test_the_residual_spread_is_fitted_from_months_that_did_not_bind():
    """A month with zero negative daily prints is the observable signature
    of capacity not binding. In such a month the marginal route IS the
    residual -- Gulf Coast and Desert Southwest together are 12.97 Bcf/d
    against roughly 21 of egress, so the residual is always partly in use
    and is what the last Mcf clears against. The Waha price in those months
    therefore measures the residual netback directly.

    This is the model's weakest link and the frame says so: the normal-month
    level is fitted to normal-month prices, so the model earns its keep on
    the TIGHT months, where the cliff structure does the work."""
    import pandas as pd

    panel = pd.DataFrame(
        {
            "month": pd.PeriodIndex(
                ["2025-06", "2025-07", "2025-08", "2026-03", "2026-04"], freq="M"
            ),
            # Three slack months, two that bound solidly.
            "share": [0.0, 0.0, 0.0, 1.0, 1.0],
            "price": [1.54, 1.39, 0.77, -3.30, -5.71],
        }
    )
    gulf = {"2025-06": 3.00, "2025-07": 3.00, "2025-08": 3.00,
            "2026-03": 3.00, "2026-04": 3.00}
    fitted = stack.fit_residual_spread(panel, gulf)
    # median over the three slack months of 3.00 - waha: 1.46, 1.61, 2.23
    assert fitted == pytest.approx(1.61, abs=0.01)


def test_a_panel_with_no_slack_month_cannot_fit_the_residual():
    """Every month binding means the residual was never marginal, so the
    panel contains no observation of what it earns. Returning a number
    anyway would be inventing the 49% of takeaway nobody can price."""
    import pandas as pd

    panel = pd.DataFrame(
        {
            "month": pd.PeriodIndex(["2026-03", "2026-04"], freq="M"),
            "share": [1.0, 1.0],
            "price": [-3.30, -5.71],
        }
    )
    with pytest.raises(ValueError, match="no slack month"):
        stack.fit_residual_spread(panel, {"2026-03": 3.0, "2026-04": 3.0})


# --------------------------------------------------------------------------
# The floor, tested against the oil price that actually applied
# --------------------------------------------------------------------------


def test_no_print_has_ever_breached_the_floor_at_that_days_oil_price():
    """The floor is a FUNCTION of the oil price, and the evidence has to be
    read that way.

    Evaluated at a fixed $66 WTI Midland, the worst Waha print on record --
    -$10.0298 on 2026-04-24 -- sits 7 cents THROUGH the NRI floor of
    -$9.9572, which would make the floor something the market has already
    pierced. It did not. WTI Midland was $100.49 that day, so that day's
    floor was -$15.37 and the print was $5.34 above it.

    Checked against each day's own oil price: 0 of 1,401 prints breach."""
    import pandas as pd

    prints = stack.congestion_prints()
    oil = stack.wti_midland_daily()
    joined = prints.merge(oil, on="date", how="inner")
    assert len(joined) > 1_300
    floors = [stack.shut_in_netback(w) for w in joined["wti_midland"]]
    breaches = [
        (d, p, f)
        for d, p, f in zip(joined["date"], joined["waha_usd_mmbtu"], floors)
        if p < f
    ]
    assert breaches == [], breaches[:3]


def test_the_closest_approach_is_a_low_oil_day_not_the_deepest_print():
    """And this is why the fixed-$66 reading misleads in BOTH directions.

    The tightest the market has ever come to the floor is 2025-10-02 --
    about $3.15 on the dry basis -- when Waha printed -$8.91 and WTI Midland
    was $61.19. That is not the deepest gas print; it is the deepest gas
    print relative to a cheap barrel. A floor that scales with oil is
    approached on cheap oil days, not on cheap gas days.

    The gap was 30 cents before the floor was put on a dry-gas basis. The
    DATE is the finding and it does not move; the margin widened because the
    floor deepened from -$9.96 to -$13.05 at a $66 barrel."""
    import pandas as pd

    prints = stack.congestion_prints()
    oil = stack.wti_midland_daily()
    joined = prints.merge(oil, on="date", how="inner")
    gap = pd.Series(
        [
            p - stack.shut_in_netback(w)
            for p, w in zip(joined["waha_usd_mmbtu"], joined["wti_midland"])
        ],
        index=joined["date"],
    )
    assert gap.min() == pytest.approx(3.154, abs=0.03)
    assert str(gap.idxmin().date()) == "2025-10-02"


def test_the_data_does_not_discriminate_nri_from_working_interest():
    """And the plan said it did, so this records the correction.

    The claim was that the worst print sat 40 cents above the NRI floor and
    three dollars above the working-interest one, so "the data picks NRI".
    Against each day's own oil price neither floor is ever reached: on the
    dry basis the closest approach is $3.15 to NRI and $6.76 to working
    interest, on the same day. Nothing has come near enough to the wider
    floor to rule it out, and putting the floor on a dry-gas basis widened
    both gaps -- so the history discriminates even less than when this
    correction was first recorded.

    NRI is still the right choice, on reasoning rather than evidence: an
    operator shutting a well in forgoes their NET share of the oil and
    stops paying royalty on it. That argument is unaffected. What is no
    longer true is that the price history settles it."""
    import pandas as pd

    prints = stack.congestion_prints()
    oil = stack.wti_midland_daily()
    joined = prints.merge(oil, on="date", how="inner")
    working_interest = [
        stack.shut_in_netback(w, net_revenue_interest=1.0)
        for w in joined["wti_midland"]
    ]
    gap = min(
        p - f for p, f in zip(joined["waha_usd_mmbtu"], working_interest)
    )
    assert gap == pytest.approx(6.757, abs=0.15)
    assert gap > 1.0, "a floor the market came within a dollar of would be ruled out"


# --------------------------------------------------------------------------
# Where the capacity boundary comes from
# --------------------------------------------------------------------------


def test_capacity_is_read_per_month_not_pinned_to_the_anchor():
    """The boundary that decides the price is a cumulative capacity, and
    capacity is a TIME SERIES, not a constant.

    `net_exports.capacity.monthly()` publishes 21.134 Bcf/d for 2022 rising
    to 25.254 by 2026, stepped by documented in-service dates. This module
    pinned the 2026 anchor and used it for every month, which priced 2022
    against four Bcf/d of pipe that did not exist -- the same defect class
    this whole branch exists to remove, committed in the component built to
    replace the one that had it."""
    early = available_capacity("2022-06", today=datetime.date(2026, 11, 21))
    late = available_capacity("2026-08", today=datetime.date(2026, 11, 21))
    assert sum(early.values()) < sum(late.values())
    assert sum(late.values()) == pytest.approx(25.254 + stack.SHUT_IN_CAPACITY_BCF_D
                                               + stack.FLARE_CAPACITY_BCF_D, abs=0.02)


def test_every_addition_lands_on_the_gulf_coast():
    """Not spread proportionally. Every modelled addition is a Gulf Coast
    leg -- GCX, PHP, Whistler, Matterhorn -- and so is every unmodelled
    one. Scaling all three routes together would invent Desert Southwest
    capacity that nobody built."""
    early = available_capacity("2022-06", today=datetime.date(2026, 11, 21))
    late = available_capacity("2026-08", today=datetime.date(2026, 11, 21))
    assert early["desert_southwest"] == pytest.approx(late["desert_southwest"])
    assert early["residual"] == pytest.approx(late["residual"])
    assert early["gulf_coast"] < late["gulf_coast"]


def test_the_stale_survey_guard_is_not_bypassed():
    """THE POINT OF READING IT RATHER THAN PINNING IT.

    `capacity._check_survey` refuses to serve a series once a documented
    addition has come due -- Blackcomb, +2.5 Bcf/d, due 2026-12. Pinned
    constants never ask, so this component would have gone on publishing a
    boundary from an expired survey in silence. It asks now, and it will go
    red in December until the anchor is re-measured. That is the alarm
    working, not a regression."""
    with pytest.raises(ValueError, match="stale|Blackcomb"):
        available_capacity("2027-01", today=datetime.date(2026, 12, 1))


def test_the_unmodelled_additions_dwarf_the_gap_to_the_boundary():
    """And this is why the band question cannot be settled from here.

    Blackcomb (2.5), Hugh Brinson phase 1 (1.5) and phase 2 (0.7) are all
    documented with in-service dates inside the forecast window and all
    excluded from the series for low confidence -- 4.7 Bcf/d. The gap from
    the highest scenario to the price boundary is 0.75 to 2.17 Bcf/d. The
    uncertainty in where the boundary IS is more than twice the distance
    being measured to it."""
    unmodelled = sum(
        e["bcf_d_added"]
        for e in stack.capacity.KNOWN_UNMODELLED
        if e["month"] <= "2027-05"
    )
    assert unmodelled == pytest.approx(4.7, abs=0.01)
    assert unmodelled > 2.17 * 2


def test_the_derate_pool_counts_the_quiet_months():
    """The bug that blew the band out to $8 and the guard against it
    returning.

    The pool must be one entry per MONTH, including the months with no
    outage -- 32 of 34 of them. Sampling the 49 notice magnitudes instead
    gave every draw an outage, which is about one month in seventeen in
    reality, and a notice's magnitude is not a month's derate either:
    median duration is 11 days in a 30-day month. Together that inflated
    the expected derate roughly fortyfold."""
    pool = stack.observed_derate_fractions()
    assert len(pool) >= 12
    quiet = sum(1 for x in pool if x == 0.0)
    assert quiet / len(pool) > 0.75, f"{quiet}/{len(pool)} quiet months"
    assert sum(pool) / len(pool) < 0.02
    assert max(pool) < 0.25


# --------------------------------------------------------------------------
# The shut-in floor prices DRY gas, because that is what the LP disposes
# --------------------------------------------------------------------------


def test_the_shut_in_floor_is_per_dry_mmbtu_not_per_wet_mmbtu():
    """The GOR is Mcf of MARKETED (wet) gas per barrel, but Waha is a pipeline
    interconnect index: it settles on processed, pipeline-spec gas in $/MMBtu
    of DRY gas, and the NGLs in the wet stream are sold at NGL prices, not at
    the gas index. The LP's decision variable is dry gas disposed, so shutting
    in to dispose of one dry Mcf means not producing 1/DRY_FACTOR wet Mcf and
    forgoing the oil that came with all of it.

    Without the shrink the floor divides the oil loss over 4.4872 wet Mcf as
    though every one reached the pipeline; only about 3.42 do. That understated
    the floor's depth by 23.7% -- and understating depth is the failure that
    matters for a LOWER bound, because it makes the model claim producers shut
    in sooner than they would."""
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location(
        "floor_dry_check",
        Path(__file__).resolve().parents[2] / "supply" / "fetch.py",
    )
    fetch = importlib.util.module_from_spec(spec)
    sys.modules["floor_dry_check"] = fetch
    spec.loader.exec_module(fetch)

    wet_only = -(
        oil_netback(66.0) * NET_REVENUE_INTEREST / stack.floor.gor()
    ) / stack.floor.MMBTU_PER_MCF
    expected = wet_only / fetch.DRY_FACTOR

    assert shut_in_netback(wti_midland=66.0) == pytest.approx(expected, abs=0.01)
    # The shrink makes it deeper, never shallower.
    assert shut_in_netback(wti_midland=66.0) < wet_only
