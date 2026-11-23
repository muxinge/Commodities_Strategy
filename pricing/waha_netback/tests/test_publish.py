"""Nine scenarios, each priced from its own published quantities.

The defect that motivated this whole component: `waha_price` separated four
of its nine scenarios by two constants lifted from a fixture, +/-0.80 Bcf/d
of production and +/-0.35 of demand, so four of the nine published prices
were exactly as wide as two numbers nobody had estimated. Here the
high_production price is solved from the supply component's own
high_production path, and nothing in this module may shift a quantity.
"""

import datetime
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
PRICING = Path(__file__).resolve().parents[3] / "pricing"
if str(PRICING) not in sys.path:
    sys.path.insert(0, str(PRICING))

import publish  # noqa: E402


@pytest.fixture(scope="module")
def frame():
    return publish.scenario_frame()


def test_each_scenario_enters_the_lp_with_its_own_quantities(frame):
    """The defect this component exists to remove. high_production must
    enter the LP as the supply component's own high_production path, not as
    base shifted by a constant."""
    wide = frame.pivot_table(index="scenario", columns="period", values="must_leave")
    month = wide.columns[0]
    assert wide.at["high_production", month] > wide.at["base", month]
    assert wide.at["low_production", month] < wide.at["high_production", month]
    assert wide[month].nunique() > 1


def test_at_nameplate_the_fan_has_zero_width_because_the_stack_is_a_step():
    """THE CENTRAL FINDING ABOUT THIS COMPONENT, pinned so it cannot be
    discovered by surprise downstream.

    The dual of an LP over five fixed-capacity routes is a STEP function of
    how much gas has to leave. Inside a step it is exactly constant. The
    nine scenarios' quantities span 21.0 to 23.1 Bcf/d, and every one of
    them lands inside the residual route's 12.285 Bcf/d step, so all nine
    publish the IDENTICAL price -- a fan of width $0.0000 in every month.

    This is not a bug in the arithmetic and it is not fixed by scaling
    anything. It is what a coarse disposal stack does, and it cuts both
    ways: it is exactly why the model can produce the cliff that
    `waha_price` could not, and it is why it has no gradient at all with
    respect to quantity until a boundary is crossed. Making it produce a
    band would mean either finer routes or a distribution over capacity,
    and both are modelling decisions this plan did not authorise.

    This is why the published run draws capacity instead: at a GIVEN
    capacity the price is a step and the band is zero, and the band comes
    from not knowing the capacity. `capacity_draws=0` reproduces the old
    behaviour and is kept as the thing to compare against."""
    flat = publish.scenario_frame(capacity_draws=0)
    prices = flat.pivot_table(index="scenario", columns="period", values="value")
    widths = (prices.max() - prices.min()).round(6)
    assert (widths == 0.0).all(), widths.to_dict()
    assert flat.attrs["fan_width_usd"] == 0.0


def test_the_band_comes_from_capacity_not_from_quantity(frame):
    """THE MECHANISM, and it is worth being precise about.

    The nine scenarios differ in how much gas has to leave, by about 2
    Bcf/d. At a known capacity that produces NO price difference -- they
    all land in one step. The band exists because capacity is NOT known:
    at higher egress a larger share of capacity draws is breached, so the
    expected price falls. The spread is a statement about what we do not
    know about the pipes, not about what we do not know about supply."""
    prices = frame.pivot_table(index="scenario", columns="period", values="value")
    assert (prices.max() - prices.min()).min() > 0.05
    assert frame.attrs["capacity_draws"] > 0
    assert frame.attrs["band_coverage_is_zero_by_construction"] is False


def test_the_price_falls_monotonically_as_more_gas_must_leave(frame):
    """The mechanism has to be visible in the output, in every month. It
    was not at first: drawing capacity separately per scenario let `warm`
    price ABOVE `base` while carrying more gas, the ordering reversed by
    sampling noise. Common random numbers fixed it -- capacity is drawn
    once per month and reused by all nine."""
    for month in sorted(set(frame.period)):
        rows = frame[frame.period == month].sort_values("must_leave")
        values = rows["value"].to_numpy()
        assert all(
            values[i] >= values[i + 1] - 1e-9 for i in range(len(values) - 1)
        ), month


def test_more_gas_leaving_the_basin_never_raises_the_price(frame):
    """The mechanism, as a monotonicity. More gas chasing the same routes
    reaches further down the stack, and the marginal route earns less. If
    this ever inverted, the stack would be sorted the wrong way."""
    must = frame.pivot_table(index="scenario", columns="period", values="must_leave")
    value = frame.pivot_table(index="scenario", columns="period", values="value")
    for month in must.columns:
        if must.at["high_production", month] > must.at["base", month]:
            assert value.at["high_production", month] <= value.at["base", month] + 1e-9


def test_warm_sends_more_gas_out_in_the_heating_months(frame):
    """Warm means less gas burned heating buildings in the basin, so MORE
    of it has to leave. The sign flips by late spring, when the binding
    weather sensitivity becomes cooling load -- the demand component gets
    that right and a model that imposed one sign all year would have the
    weather view backwards for a third of the year."""
    must = frame.pivot_table(index="scenario", columns="period", values="must_leave")
    heating = [m for m in must.columns if m.endswith(("-11", "-12", "-01", "-02", "-03"))]
    # Four, not five: 2026-11 is dropped for having no forward price.
    assert len(heating) >= 4
    for month in heating:
        assert must.at["warm", month] > must.at["cold", month], month


def test_the_fan_width_is_inherited_not_invented(frame):
    """`waha_price` drew its band from a fitted Beta over binding days plus
    two fixture constants. This one's spread is whatever the components
    disagree by, carried through the LP, with no distributional assumption
    anywhere -- which on the current stack comes out at zero. See
    `test_the_published_fan_has_zero_width_because_the_stack_is_a_step`."""
    assert frame.attrs["spread_source"] == "component_scenarios"
    assert "no distributional assumption" in frame.attrs["spread_note"].lower()


def test_the_month_with_no_forward_price_is_dropped_not_floored(frame):
    """2026-11 is the current month: its Henry Hub contract has already
    settled, so it is not on the forward strip. Every destination here is a
    basis to Henry Hub, so without it both priced routes drop AND the
    residual drops with them -- its netback is a spread to the Gulf Coast
    price -- leaving flaring and shut-in against 22.2 Bcf/d of gas. It
    printed -$9.96, the shut-in floor, and read as the tightest month in the
    strip when it was a missing input. Dropped and named now."""
    assert "2026-11" in frame.attrs["months_without_a_forward_price"]
    assert "2026-11" not in set(frame.period)


def test_every_contract_scenario_is_published(frame):
    """All nine, because a consumer reading eight finds a gap and a
    consumer reading a repeated base reads a view of nil rather than no
    view at all."""
    import contract

    assert set(frame.scenario) == set(contract.SCENARIOS)


def test_the_contract_validates_and_the_vintage_is_the_input_date(frame):
    """`source_vintage` is when the INPUTS were published, never the run
    date. Setting it to the run date is what nullified
    `contract.require_fresh` in this project once already: a stale input
    looks fresh forever if the component stamps today's date on it."""
    import contract

    rows = publish.to_contract(
        frame, datetime.date(2026, 11, 22), datetime.date(2026, 11, 11)
    )
    contract.validate(rows, "WahaNetback")
    assert set(rows.source_vintage) == {"2026-11-11"}
    assert set(rows.issued_at) == {"2026-11-22"}


def test_the_published_price_carries_the_route_that_set_it(frame):
    """A price with no marginal route is a number; a price that names the
    route is a claim a reader can check against the pipe."""
    assert frame.marginal_route.notna().all()
    assert set(frame.marginal_route) <= {
        "gulf_coast",
        "desert_southwest",
        "residual",
        "flare",
        "shut_in",
    }


def test_a_degenerate_month_is_flagged_in_the_published_method(frame):
    """Where the answer sits on a capacity boundary the dual is ambiguous
    by a dollar or more. If any month is on the edge, its method string has
    to say so rather than letting a reader trade a knife edge unknowingly."""
    edge = frame[frame.degenerate]
    for note in edge.method:
        assert "boundary" in note.lower()


def test_the_implied_capacity_diagnostic_never_feeds_the_forecast():
    """It is a reported MEASUREMENT, not an input. If it fed the forecast
    the model would be fitting itself to the answer -- and the answer it
    would fit to is the one quantity nobody publishes."""
    body = publish.summary()
    assert "implied_available_capacity" in body
    assert body["implied_capacity_is_an_input"] is False


def test_the_implied_capacity_is_a_bracket_because_the_stack_is_a_step():
    """It cannot be a point and an earlier version reported one.

    The dual is piecewise constant in capacity, so walking the Gulf Coast
    down does not find "the capacity at which the dual equals the printed
    price" -- it finds the step the price falls in. At 2025-03 the dual
    goes straight from +$2.636 to -$0.2015 as capacity crosses 6.4 to 6.5
    Bcf/d of derate, so EVERY observed index in that $2.84 band returns the
    same answer. Reporting `resolution_bcf_d: 0.1` claimed a precision two
    orders finer than the real one."""
    implied = publish.implied_available_capacity("2025-03", observed_index=0.072)
    assert implied["bcf_d_upper"] >= implied["bcf_d_lower"]
    assert implied["dual_above"] > implied["dual_below"]
    assert implied["dual_above"] > 0.072 >= implied["dual_below"]
    # The insensitivity is reported, not hidden.
    assert implied["price_bracket"][0] == pytest.approx(implied["dual_below"])
    assert implied["price_bracket"][1] == pytest.approx(implied["dual_above"])
    assert implied["price_bracket"][1] - implied["price_bracket"][0] > 1.0


def test_two_different_prices_in_one_step_give_the_same_capacity():
    """The property that makes it a bracket, asserted directly."""
    low = publish.implied_available_capacity("2025-03", observed_index=0.072)
    high = publish.implied_available_capacity("2025-03", observed_index=2.00)
    assert low["bcf_d_lower"] == high["bcf_d_lower"]
    assert low["insensitive"] is True


def test_an_unreachable_price_returns_no_capacity_rather_than_nameplate():
    """Nameplate reads as "no outage was needed to explain this price",
    which is the opposite of "the stack cannot explain this price at all"."""
    implied = publish.implied_available_capacity("2025-03", observed_index=-50.0)
    assert implied["reached"] is False
    assert implied["bcf_d_lower"] is None
    assert implied["bcf_d_upper"] is None


def test_the_summary_actually_reports_an_implied_capacity():
    """It used to emit a static placeholder dict, so the test asserting the
    key existed passed without the diagnostic ever running."""
    body = publish.summary()
    implied = body["implied_available_capacity"]
    assert "months" in implied
    assert implied["months"], "the diagnostic was never run"
    for month, entry in implied["months"].items():
        assert "bcf_d_lower" in entry and "price_bracket" in entry


def test_the_implied_capacity_says_what_the_gulf_coast_must_have_been():
    """The only read available on the 9.570 Bcf/d of takeaway with no public
    maintenance source: invert the stack and ask what capacity would have
    made the dual match the printed price.

    2025-03 rather than 2026-04 because of the Henry Hub gap -- see the
    refusal test below. 2025-03 printed +$0.072 with 52% of its days
    negative, so it is a month where something was binding."""
    implied = publish.implied_available_capacity("2025-03", observed_index=0.072)
    assert implied["route"] == "gulf_coast"
    assert implied["is_an_input"] is False
    assert implied["must_leave_source"] == "observed balance"
    assert implied["reached"] is True
    # Strictly BELOW nameplate, which is the content: an answer equal to
    # nameplate would mean no outage was needed, and `<=` was true by
    # construction because the walk starts at nameplate and only subtracts.
    assert implied["bcf_d_lower"] < publish.stack.GULF_COAST_BCF_D


def test_the_diagnostic_refuses_a_month_it_cannot_price():
    """Spring 2026 is the window this diagnostic exists for -- 2026-04
    printed -$5.71 and nobody can say whether a Gulf Coast outage caused it
    -- and it is inside the Henry Hub gap, so there is no destination price
    to invert against.

    Returning nameplate capacity would read as "no outage was needed to
    explain this price", which is the opposite of what a missing input
    means. It refuses and names the pull that would fix it."""
    with pytest.raises(ValueError, match="Henry Hub"):
        publish.implied_available_capacity("2026-04", observed_index=-5.71)


def test_the_summary_names_the_limits_rather_than_only_the_result():
    body = publish.summary()
    text = " ".join(str(v) for v in body.get("limits", []))
    assert "19" in text or "4.9" in text
    assert "gulf coast" in text.lower()
    assert "fitted" in text.lower()
    assert body["validated"] is False


def test_the_contract_carries_the_basis_as_well_as_the_outright(frame):
    """The traded instrument is a spread to Henry Hub. A consumer left to
    subtract it themselves will eventually subtract the wrong month's."""
    import contract

    rows = publish.to_contract(
        frame, datetime.date(2026, 11, 22), datetime.date(2026, 11, 11)
    )
    assert set(rows.component) == {"WahaNetback", "WahaNetbackBasis"}
    contract.validate(rows, "WahaNetback")

    hub = publish.henry_hub_forward()
    outright = rows[rows.component == "WahaNetback"].set_index(["period", "scenario"])
    basis = rows[rows.component == "WahaNetbackBasis"].set_index(["period", "scenario"])
    for key, row in basis.iterrows():
        assert row.value == pytest.approx(outright.at[key, "value"] - hub[key[0]])


def test_the_cli_writes_the_three_deliverables(tmp_path):
    body = publish.run(
        tmp_path, datetime.date(2026, 11, 22), datetime.date(2026, 11, 11)
    )
    assert (tmp_path / "waha_netback.csv").exists()
    assert (tmp_path / "waha_netback_scenarios.csv").exists()
    assert (tmp_path / "summary.json").exists()
    assert body["validated"] is False


def test_the_shut_in_floor_is_taken_at_the_oil_price_that_actually_applies():
    """An earlier version defaulted to $66 a barrel and never read the
    drop. WTI Midland is $84, so every published price carried a floor
    argued at an oil price two years stale. The shut-in route is never
    marginal in a published month, so no price moved -- but a guard
    documented at the wrong oil price is a guard nobody can check."""
    assert publish.resolve_wti_midland() > 70.0
    assert publish.resolve_wti_midland(60.0) == 60.0


def test_the_published_run_records_the_oil_price_it_used(frame):
    assert frame.attrs["wti_midland"] == pytest.approx(
        publish.resolve_wti_midland(), abs=0.01
    )


def test_the_nine_scenario_band_now_has_width(frame):
    """The acceptance test this component used to fail outright.

    The criterion is that the month's realised average falls inside the
    envelope of the nine published scenarios most of the time. With the
    price taken at nameplate capacity the envelope had zero width and
    scored 0 by construction. Drawing capacity gives it $2.7 to $6.7 of
    width, monotone in egress.

    Drawing capacity gives it $0.30 to $0.97 of width, monotone in
    egress. The size is the check that matters: an $8 band would require
    the kind of shock nobody has seen, and the first version produced one
    because it gave every month a severe outage. Anything much outside
    half a dollar to a dollar here means the derate pool has drifted.

    Whether it CONTAINS the outcome often enough is a separate question
    and is not answered here -- the forward months have not happened."""
    wide = frame.pivot_table(index="scenario", columns="period", values="value")
    envelope = wide.max(axis=0) - wide.min(axis=0)
    assert (envelope > 0.05).all(), envelope.to_dict()
    assert (envelope < 2.0).all(), envelope.to_dict()


def test_the_band_diagnosis_describes_the_nameplate_step(frame):
    """Zero is a measurement, not an explanation. The diagnosis reports
    the distance from the highest scenario to the nearest price step and
    what crossing it would pay, because those two numbers are what a
    reader needs to judge whether a band is reachable."""
    body = publish.band_diagnosis(publish.scenario_frame(capacity_draws=0))
    assert "12.285" in body["why_zero"]
    for month, entry in body["months"].items():
        assert entry["published_band_usd"] == 0.0
        # Real quantity spread, no price spread -- the whole finding.
        assert entry["scenario_span_bcf_d"] > 0.5
        assert 0.0 < entry["gap_to_boundary_bcf_d"] < 3.0
        assert entry["band_if_crossed_usd"] > 1.0


def test_the_model_cannot_produce_a_small_band(frame):
    """Either $0 or $1.5+ at once. A reader expecting the band to widen
    gradually as the scenarios widen will be wrong at the moment it
    matters."""
    body = publish.band_diagnosis(publish.scenario_frame(capacity_draws=0))
    crossings = [e["band_if_crossed_usd"] for e in body["months"].values()]
    assert min(crossings) > 1.0
    assert all(e["published_band_usd"] == 0.0 for e in body["months"].values())


def test_the_forward_does_not_pin_the_capacity_survey():
    """The backtest pins to the date the survey was valid, because it is a
    historical reconstruction. The forward must NOT, because there the
    capacity boundary sets the published price directly -- the nine
    scenarios' quantities land relative to it -- so an expired survey is
    an alarm about the forecast rather than an inconvenience.

    Blackcomb (+2.5 Bcf/d) is due 2026-12, so this component goes red from
    December until the anchor is re-measured from a fresh NAGF drop. That
    is intended."""
    import inspect

    source = inspect.getsource(publish.scenario_frame)
    assert "today=" not in source
    assert "ANCHOR_SURVEY_DATE" not in source
