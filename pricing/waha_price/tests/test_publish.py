"""Tests for the scenario fan, the contract rows, the paths file and the chart.

This is the module that ships, so most of these tests are about the shape of
what leaves the component rather than about the physics, which the four
modules below it already pin.

Four groups are load-bearing.

The **scenario mapping**: `p05`-`p95` have to be percentiles of the base fan
and not four more assumptions, and `warm`/`cold`/`high_production`/
`low_production` have to dispatch at their own utilisation rather than
repeating `base` -- the bug net exports shipped. The fixture path for those
tests deliberately sits INSIDE the panel's own 58.7-86.4% utilisation range,
because above **93.0%** off-summer `q` is pinned at its cap and every
scenario collapses onto `base`: a fan drawn up there cannot tell "used its
own utilisation" from "repeated base", so a test drawn up there would pass
against the very bug it is written to catch. (That cap crossing was 88.8% on
the 25-month panel; the 56-month fit is flatter, so it takes four more points
of utilisation to saturate, and the full collapse no longer happens anywhere
inside the live forecast's range.)

The **regime**: it buckets this model's own predicted price, so the model has
one set of errors rather than a price model plus a separately-fitted regime
classifier. `test_the_regime_boundaries_are_price_thresholds_not_utilisation`
pins the signature itself, because the tempting shortcut -- classify on
utilisation -- reintroduces the cliff `congestion` exists to smooth.

The **vintage**: `contract.require_fresh` reads `source_vintage`, so writing
the run date there makes every stale input report as fresh.

The **magnitude bands**: `contract.validate` SKIPS a component it has no band
for, so without the two entries added here a $/MMBtu series emitted in the
wrong units assembles into the balance in silence.
"""
import datetime
import json
import inspect

import numpy as np
import pandas as pd
import pytest

import contract
import publish
from congestion import Q_MAX, fit, monthly_panel, panel_inputs
from price import fit_basis
from publish import (
    chart, paths_frame, regime, scenario_frame, to_contract, write_summary,
)

#: The run date the contract horizon in these tests is built from. Fixed, not
#: `date.today()`: the horizon is seven months wide and a floating run date
#: would silently change which months the fixture frame has to cover.
TODAY = datetime.date(2026, 11, 21)

#: The date the inputs were observed, deliberately NOT `TODAY`. Every test
#: that touches `source_vintage` needs the two to differ, or a run date
#: written into the vintage field would read as correct.
VINTAGE = datetime.date(2026, 11, 20)

#: The contract's own month horizon as of `TODAY`: balance-of-month plus six.
MONTHS = (
    "2026-11", "2026-12", "2027-01", "2027-02", "2027-03", "2027-04", "2027-05",
)

#: Base takeaway utilisation per delivery month. These sit inside the panel's
#: measured 58.7-86.4% range rather than at the live forecast's 83-97%, and
#: that is the point: off-summer `q` reaches its 0.98 cap at 93.0%, and above
#: it the whole scenario fan is bit-identical from one utilisation to the
#: next. A scenario test run up there would pass whether or not each
#: scenario actually dispatched at its own utilisation.
#: `test_the_scenarios_collapse_where_q_is_capped` covers the live regime.
BASE_UTIL = dict(zip(MONTHS, (0.818, 0.826, 0.834, 0.830, 0.838, 0.842, 0.846)))

#: Utilisation shifts per named scenario, in utilisation points. Warm is a
#: HIGHER utilisation than base and cold a lower one: a warm winter burns
#: less gas inside the basin, so more of it has to leave against a fixed
#: takeaway. Production moves the numerator directly and by more.
SHIFTS = {
    "warm": +0.012,
    "cold": -0.016,
    "high_production": +0.026,
    "low_production": -0.038,
}

UTIL_BY_SCENARIO = {"base": BASE_UTIL} | {
    name: {month: util + shift for month, util in BASE_UTIL.items()}
    for name, shift in SHIFTS.items()
}

#: A winter-peaking Henry Hub strip, $/MMBtu. Henry Hub enters every path
#: additively and untouched, so its only job here is to keep the published
#: price on a realistic level; nothing in these tests depends on its shape.
HH_FORWARD = dict(zip(MONTHS, (3.90, 4.30, 4.60, 4.30, 3.80, 3.40, 3.45)))

#: Paths per month in these tests. Far below the 20,000 the forecast runs at,
#: because every assertion here is about structure rather than about the
#: third decimal of a percentile.
TEST_PATHS = 8_000

SEED = 7


@pytest.fixture(scope="module")
def panel():
    return monthly_panel(**panel_inputs())


@pytest.fixture(scope="module")
def qfit(panel):
    return fit(panel)


@pytest.fixture(scope="module")
def basisfit(panel):
    return fit_basis(panel, hh_reference=3.00)


@pytest.fixture(scope="module")
def frame(qfit, basisfit):
    return scenario_frame(
        UTIL_BY_SCENARIO,
        HH_FORWARD,
        qfit,
        basisfit,
        paths=TEST_PATHS,
        rng=np.random.default_rng(SEED),
    )


@pytest.fixture(scope="module")
def paths(qfit, basisfit):
    return paths_frame(
        BASE_UTIL,
        HH_FORWARD,
        qfit,
        basisfit,
        paths=TEST_PATHS,
        rng=np.random.default_rng(SEED),
        issued_at=TODAY,
        source_vintage=VINTAGE,
    )


@pytest.fixture(scope="module")
def published(frame):
    return to_contract(frame, TODAY, VINTAGE)


def test_both_price_and_basis_have_magnitude_bands():
    """`validate` SKIPS a component with no band, so a $/MMBtu series in the
    wrong units would assemble silently."""
    assert contract.MAGNITUDE["WahaPrice"] == (-20.0, 20.0)
    assert contract.MAGNITUDE["WahaBasis"] == (-20.0, 5.0)


def test_the_magnitude_bands_actually_bite(published):
    """Restating the constants only pins the dictionary. What the entry buys
    is `validate` rejecting the row, so that is what gets asserted: a basis
    row published in cents per therm -- a plausible units slip, and ten times
    too large -- has to raise rather than assemble."""
    wrong = published.copy()
    base_basis = (wrong.component == "WahaBasis") & (wrong.scenario == "base")
    wrong.loc[base_basis, "value"] = wrong.loc[base_basis, "value"] * 10.0
    with pytest.raises(contract.ContractError, match="WahaBasis"):
        contract.validate(wrong, "WahaPrice")


def test_the_contract_validates_and_carries_both_series(published):
    contract.validate(published, "WahaPrice")
    assert set(published.component) == {"WahaPrice", "WahaBasis"}


def test_every_period_carries_all_nine_scenarios_for_both_series(published):
    """`write_forecast` refuses a component missing a scenario, and a
    consumer pivoting on scenario gets a NaN rather than an error."""
    for component, rows in published.groupby("component"):
        for period, by_period in rows.groupby("period"):
            assert set(by_period.scenario) == set(contract.SCENARIOS), (
                f"{component} {period}"
            )


def test_the_inner_percentiles_come_from_the_simulation_not_an_assumption(frame):
    """p05/p25/p75/p95 are percentiles of the base-utilisation fan."""
    for month in MONTHS:
        rows = frame[frame.period == month].set_index("scenario")["value"]
        assert rows["p05"] < rows["p25"] <= rows["base"] <= rows["p75"] < rows["p95"]


def test_the_inner_percentiles_are_the_base_fans_own_quantiles(frame, paths):
    """Not merely ordered around base -- the same numbers the drawn fan has.

    A band that is ordered but invented (base +/- a spread, say) passes the
    ordering test above and is a second model nobody fitted.
    """
    for month in MONTHS:
        drawn = paths[paths.period == month]["waha_usd_mmbtu"].to_numpy()
        rows = frame[frame.period == month].set_index("scenario")["value"]
        for scenario, probability in (
            ("p05", 5), ("p25", 25), ("base", 50), ("p75", 75), ("p95", 95)
        ):
            assert rows[scenario] == pytest.approx(
                float(np.percentile(drawn, probability)), abs=1e-6
            ), f"{month} {scenario}"


def test_the_named_scenarios_use_their_own_utilisation_path(frame):
    """high_production must dispatch at high_production utilisation, not
    repeat base -- the mistake net exports shipped and had to fix."""
    for month in MONTHS:
        rows = frame[frame.period == month].set_index("scenario")["value"]
        assert rows["high_production"] != rows["base"], month
        assert rows["low_production"] != rows["base"], month
        assert rows["warm"] != rows["base"], month
        assert rows["cold"] != rows["base"], month


def test_more_production_prices_lower_than_less_production(frame):
    """Direction, not just difference: a scenario frame that drew its named
    scenarios from the right utilisation but wired the sign backwards would
    pass the inequality test above.

    More production at a fixed takeaway means more binding days, and the
    basis slope is negative, so high_production is the CHEAPER scenario.
    """
    for month in MONTHS:
        rows = frame[frame.period == month].set_index("scenario")["value"]
        assert rows["high_production"] < rows["base"] < rows["low_production"], month
        assert rows["warm"] < rows["base"] < rows["cold"], month


def test_five_scenarios_at_one_utilisation_produce_one_number(qfit, basisfit):
    """COMMON RANDOM NUMBERS, and the sharpest test in this file.

    Feed all five utilisation paths the same number. Every scenario is then
    the same distribution, so every published value must be identical -- any
    difference at all is sampling noise masquerading as a view.

    Before this, one generator was advanced sequentially through base and
    then each named fan, so the scenarios differed by stream position as
    well as by utilisation. At a capped q that produced a 14-cent gap
    between `cold` and `base` while `method` said the two were
    indistinguishable: a consumer trusting numbers over prose read a weather
    view that did not exist. It also made
    `test_the_named_scenarios_use_their_own_utilisation_path` unsound,
    because noise alone would have satisfied it.
    """
    one = {"2027-01": 0.90}
    util = {name: one for name in ("base", *SHIFTS)}
    rows = scenario_frame(
        util, {"2027-01": 4.60}, qfit, basisfit,
        paths=TEST_PATHS, rng=np.random.default_rng(SEED),
    ).set_index("scenario")
    values = rows.loc[["base", *SHIFTS], "value"]
    assert float(values.max() - values.min()) == 0.0, (
        f"five scenarios at one utilisation span "
        f"${float(values.max() - values.min()):.4f}, which can only be "
        f"sampling noise -- the fans are not sharing random numbers"
    )


def test_the_scenarios_collapse_where_q_is_capped(qfit, basisfit):
    """The documented limit, pinned rather than left to be rediscovered.

    Off-summer, `q` is at its 0.98 cap from **93.0%** utilisation up. Up
    there every named scenario draws from the identical distribution, so with
    common random numbers the nine scenarios collapse to EXACTLY one number --
    not one number plus noise. This is accepted -- the fix would be a larger
    `Q_MAX` or more than 56 residuals, neither of which this panel supports --
    but it is not allowed to be a surprise, and it is not allowed to be
    hidden behind noise that makes the CSV contradict its own `method` text.

    THE FIXTURE HAD TO MOVE FROM 94% TO 98%, and that is a finding rather
    than a fixture detail. The collapse needs EVERY scenario capped, and
    `low_production` sits 3.8 points below base, so base must reach 96.8%.
    On the 25-month panel, whose cap crossing was 88.8%, 94% did that; on this
    one 94% leaves low_production at 90.2% with a q of 0.946, where it still
    prices $0.16 away from base. So the total collapse no longer happens
    anywhere in the live forecast's 83-97% range -- it is a property of the
    construction, measured at 98%, and the partial version is what the live
    run actually ships.
    """
    live = 0.98
    util = {"base": {"2027-01": live}} | {
        name: {"2027-01": live + shift} for name, shift in SHIFTS.items()
    }
    rows = scenario_frame(
        util, {"2027-01": 4.60}, qfit, basisfit,
        paths=TEST_PATHS, rng=np.random.default_rng(SEED),
    ).set_index("scenario")

    # Five different utilisations, one q -- so five draws from one and the
    # same distribution. The collapse is structural, not a seed coincidence.
    assert qfit.q(live, False) == Q_MAX
    assert {qfit.q(live + shift, False) for shift in SHIFTS.values()} == {Q_MAX}
    central = rows.loc[["base", *SHIFTS], "value"]
    assert float(central.max() - central.min()) == 0.0
    # The band around them is the documented frozen one, to the cent. $3.82
    # on the 25-month residual pool, $6.27 on this one -- the width is a
    # property of the atoms, which is why nothing downstream hard-codes it.
    assert float(rows.loc["p95", "value"] - rows.loc["p05", "value"]) == pytest.approx(
        6.27, abs=0.01
    )
    assert "capped" in rows.loc["high_production", "method"]
    # And 94%, where this test used to run, is NOT a full collapse any more.
    half = {"base": {"2027-01": 0.94}} | {
        name: {"2027-01": 0.94 + shift} for name, shift in SHIFTS.items()
    }
    partial = scenario_frame(
        half, {"2027-01": 4.60}, qfit, basisfit,
        paths=TEST_PATHS, rng=np.random.default_rng(SEED),
    ).set_index("scenario")
    still_moving = partial.loc[["base", *SHIFTS], "value"]
    assert float(still_moving.max() - still_moving.min()) == pytest.approx(
        0.163, abs=0.005
    )
    assert qfit.q(0.94 + SHIFTS["low_production"], False) < Q_MAX


def test_a_scenario_that_still_moves_the_price_is_not_called_collapsed(
    qfit, basisfit
):
    """`q >= Q_MAX` is not the same question as "did this scenario matter".

    At 89.8% utilisation base and the named scenarios still price **$0.79**
    apart, because base itself is below the cap here and the low-production
    path is far below it. Labelling that "numerically indistinguishable from
    base" would be false in the one channel a reader reaches for when a
    number looks wrong, so the note has to fire on the measured gap and not
    on the cap alone.

    The spread at this utilisation was $0.20 on the 25-month panel, where
    89.8% was already past the 88.8% cap crossing and only low_production
    escaped it. On this panel the cap crossing is 93.0%, so 89.8% is a
    regime where every scenario still moves -- which makes the point more
    strongly, with the same fixture.
    """
    live = 0.898
    util = {"base": {"2027-01": live}} | {
        name: {"2027-01": live + shift} for name, shift in SHIFTS.items()
    }
    rows = scenario_frame(
        util, {"2027-01": 4.60}, qfit, basisfit,
        paths=TEST_PATHS, rng=np.random.default_rng(SEED),
    ).set_index("scenario")
    moved = [
        name for name in SHIFTS
        if abs(float(rows.loc[name, "value"] - rows.loc["base", "value"])) > 0.01
    ]
    assert moved, "the fixture no longer exercises a scenario that moves"
    for name in moved:
        assert "indistinguishable" not in rows.loc[name, "method"], name


def test_a_percentile_scenario_cannot_be_supplied_as_a_utilisation_assumption(
    qfit, basisfit
):
    """The whole decision of this module: p05 is a simulation percentile. A
    caller handing one a utilisation path has a different model in mind, and
    quietly ignoring it would publish the band under the wrong provenance."""
    util = dict(UTIL_BY_SCENARIO) | {"p05": BASE_UTIL}
    with pytest.raises(ValueError, match="percentile"):
        scenario_frame(
            util, HH_FORWARD, qfit, basisfit,
            paths=200, rng=np.random.default_rng(SEED),
        )


def test_a_missing_named_scenario_is_refused_rather_than_repeating_base(
    qfit, basisfit
):
    """Repeating base is exactly the failure this component is told not to
    ship, so the absent path has to be an error and not a default."""
    util = {k: v for k, v in UTIL_BY_SCENARIO.items() if k != "cold"}
    with pytest.raises(ValueError, match="cold"):
        scenario_frame(
            util, HH_FORWARD, qfit, basisfit,
            paths=200, rng=np.random.default_rng(SEED),
        )


def test_the_basis_is_the_price_less_the_henry_hub_forward(published):
    """Both series ship, and they have to be the same statement twice."""
    price = published[published.component == "WahaPrice"].set_index(
        ["period", "scenario"]
    )["value"]
    basis = published[published.component == "WahaBasis"].set_index(
        ["period", "scenario"]
    )["value"]
    for (period, scenario), value in price.items():
        hh = HH_FORWARD[period[:7]] if period[:7] in HH_FORWARD else None
        if hh is None:
            continue
        assert basis[(period, scenario)] == pytest.approx(value - hh, abs=1e-5)


def test_source_vintage_is_the_input_observation_date_not_the_run_date(frame):
    out = to_contract(frame, datetime.date(2027, 3, 1), datetime.date(2026, 11, 20))
    assert set(out.source_vintage) == {"2026-11-20"}
    assert set(out.issued_at) == {"2027-03-01"}


def test_a_vintage_later_than_the_run_date_is_refused(frame):
    """An input observed after the run that read it is not a late input, it
    is a swapped pair of arguments -- and the swap writes the run date into
    the field `require_fresh` reads."""
    with pytest.raises(ValueError, match="vintage"):
        to_contract(frame, datetime.date(2026, 11, 21), datetime.date(2026, 11, 22))


def test_the_paths_file_carries_one_row_per_path_per_month(paths):
    assert len(paths) == TEST_PATHS * len(MONTHS)
    assert set(paths.period) == set(MONTHS)
    assert paths.groupby("period")["path_id"].nunique().eq(TEST_PATHS).all()


def test_the_paths_file_names_its_columns_the_way_the_consumer_fixture_does(paths):
    """`pricing/pricing-output-fixture` is the synthetic stand-in the risk
    model was built against. Matching its column names is the difference
    between dropping this file in and rewriting the consumer."""
    assert {
        "path_id", "period", "node",
        "hh_usd_mmbtu", "waha_basis_usd_mmbtu", "waha_usd_mmbtu",
    } <= set(paths.columns)


def test_the_paths_file_the_risk_model_consumes_carries_a_vintage(paths):
    """The file this component's docs argue hardest about, and the one field
    those docs say is the field that matters.

    `source_vintage` is the input observation date; `contract.require_fresh`
    reads that field and nothing else. The contract CSV carries it, the
    summary carries it, the consumer fixture
    (`pricing_output_paths.csv`) carries it -- and the per-path file the risk
    model actually loads shipped with no vintage at all, so a consumer had no
    way to tell a fresh fan from a six-month-old one. There is no defaulting
    it: a run date in that field makes stale input report as same-day fresh,
    which is why both dates are required arguments here."""
    assert {"issued_at", "source_vintage", "synthetic"} <= set(paths.columns)
    assert set(paths.issued_at) == {TODAY.isoformat()}
    assert set(paths.source_vintage) == {VINTAGE.isoformat()}
    # Not the fixture: this file is a model output, and a consumer filtering
    # the synthetic stand-in out must not filter this out with it.
    assert set(paths.synthetic) == {False}


def test_the_paths_file_refuses_a_vintage_later_than_the_run_date(
    qfit, basisfit
):
    """The realistic failure is the two dates arriving the wrong way round,
    exactly as in `to_contract` and `write_summary`. Caught here too, because
    this is the file the risk model reads."""
    with pytest.raises(ValueError, match="wrong way round"):
        paths_frame(
            BASE_UTIL, HH_FORWARD, qfit, basisfit,
            paths=100, rng=np.random.default_rng(SEED),
            issued_at=VINTAGE, source_vintage=TODAY,
        )


def test_the_paths_file_node_is_the_hub_not_the_basin(paths):
    """`node = "waha"`, against the quantity components' "permian". A
    consumer filtering `node == "permian"` gets zero rows from this file, and
    that is deliberate: labelling a hub settle as a basin-wide number invites
    a join that treats the two as the same thing. The README's consumer
    section says so, because a consumer who does not read it sees an empty
    frame and no error."""
    assert set(paths.node) == {"waha"}
    assert publish.NODE == "waha"


def test_the_charted_fan_is_the_fan_the_contract_publishes(frame, paths):
    """One seed, one fan. The chart is drawn from `paths_frame` and the
    contract band is read off the base draw inside `scenario_frame`; if
    those were two different draws the picture and the CSV would disagree,
    and the picture is what gets looked at."""
    for month in MONTHS:
        drawn = paths[paths.period == month]["waha_usd_mmbtu"].to_numpy()
        base = frame[(frame.period == month) & (frame.scenario == "base")]
        # 1e-6 rather than exact: both read the same draws, and the published
        # value is rounded to the paths file's own six decimals.
        assert float(np.median(drawn)) == pytest.approx(
            float(base.value.iloc[0]), abs=1e-6
        )


def test_the_chart_is_written(paths, panel, tmp_path):
    assert chart(paths, tmp_path / "monte_carlo.png").exists()
    assert chart(paths, tmp_path / "with_history.png", history=panel).exists()


def test_the_regime_is_classified_FROM_the_predicted_price():
    """The regime is a bucketing of this model's output, not a second model
    with its own fitted boundaries -- so there is one set of errors, not two.
    Cut points are the measured non-summer regime means: loose +$1.57,
    tight +$0.65, binding -$3.15."""
    assert regime(1.60) == "loose"
    assert regime(0.65) == "tight"
    assert regime(-3.15) == "binding"


def test_the_regime_cut_points_sit_midway_between_the_measured_means():
    """+$1.10 is midway between +$1.57 and +$0.65; -$1.25 between +$0.65 and
    -$3.15. Both boundaries are inclusive upward, so a price exactly on one
    takes the looser label."""
    assert regime(1.10) == "loose"
    assert regime(1.09) == "tight"
    assert regime(-1.25) == "tight"
    assert regime(-1.26) == "binding"


def test_every_contract_row_carries_its_regime(published):
    price = published[published.component == "WahaPrice"]
    assert set(published.regime) <= {"loose", "tight", "binding"}
    assert (price.regime == [regime(v) for v in price.value]).all()


def test_the_basis_row_carries_the_regime_of_its_months_price(published):
    """DELIBERATE departure from `regime(row.value)` on every row.

    The regime is a statement about the month, and the cut points were
    measured on outright monthly means (+$1.57 / +$0.65 / -$3.15). A Waha
    basis sits several dollars below its price, so bucketing a basis with
    price cut points labels every basis row "binding" whatever the price
    did -- the same units error the magnitude bands in this task exist to
    catch. The basis row therefore carries its month's PRICE regime.
    """
    price = published[published.component == "WahaPrice"].set_index(
        ["period", "scenario"]
    )["regime"]
    basis = published[published.component == "WahaBasis"].set_index(
        ["period", "scenario"]
    )
    for key, label in price.items():
        assert basis.loc[key, "regime"] == label
    assert not (basis.regime == [regime(v) for v in basis.value]).all()


def test_the_regime_boundaries_are_price_thresholds_not_utilisation():
    """Classifying on utilisation would reintroduce the cliff: utilisation
    saturates q above ~82% while the price keeps falling, so two months at
    the same utilisation can sit in different regimes."""
    assert "util" not in inspect.signature(publish.regime).parameters


def test_the_method_records_the_utilisation_the_q_and_the_path_count(published):
    """`method` is the only caveat channel the published CSV has, and a
    reader cannot reproduce a price without knowing which utilisation drew
    it."""
    for _, row in published.iterrows():
        assert "utilisation" in row.method
        assert "q = " in row.method
        assert str(TEST_PATHS) in row.method.replace(",", "")


def test_the_band_rows_declare_the_frozen_width_where_q_is_capped(
    qfit, basisfit
):
    """The p05-p95 width is $6.2666 for every off-summer utilisation from
    93.0% up. The band rows are the ones a reader reads as uncertainty, so
    they are the ones that have to say the uncertainty stopped moving.

    This is the TRIVIAL side of the freeze: at 94% `q` is pinned at its cap,
    so the band's equality with the capped band is input identity. The test
    below covers what used to be the side that was a finding.

    THE FIXTURE MOVED FROM 92% TO 94%. At 92% this panel's `q` is 0.971, under
    the 0.98 cap, and the measured width is $5.91 -- 35 cents off the
    fully-bound $6.2666, so the note correctly does not fire there. 92% was
    past the cap on the 25-month panel and is not on this one."""
    util = {"base": {"2027-01": 0.94}} | {
        name: {"2027-01": 0.94 + shift} for name, shift in SHIFTS.items()
    }
    rows = scenario_frame(
        util, {"2027-01": 4.60}, qfit, basisfit,
        paths=TEST_PATHS, rng=np.random.default_rng(SEED),
    ).set_index("scenario")
    for scenario in ("p05", "p25", "p75", "p95"):
        assert "FROZEN" in rows.loc[scenario, "method"]
        assert "off-summer" in rows.loc[scenario, "method"]
        # The measured width is quoted rather than a hard-coded "$3.82": the
        # width is a property of the residual pool, and this is the proof --
        # the pool grew from 25 atoms to 56 and the string followed it to
        # $6.2666 with no code change.
        assert "$6.2666" in rows.loc[scenario, "method"]
        assert "3.8225" not in rows.loc[scenario, "method"]
    assert "FROZEN" not in rows.loc["base", "method"]


@pytest.mark.parametrize("base_util", (0.870, 0.880, 0.885))
def test_the_granularity_freeze_has_closed_and_the_note_follows_it(
    qfit, basisfit, base_util
):
    """THE REGIME THE CAVEAT EXISTS FOR NO LONGER EXISTS, which is why this
    test now asserts the note's SILENCE at the three utilisations it used to
    demand the note at.

    The note was once triggered on `base_q >= Q_MAX`. That was wrong, because
    equality above the cap is input identity -- `q` has returned exactly
    `Q_MAX` and nothing has been learned -- while the genuine granularity
    freeze on the 25-month panel was 87.0-88.5%, where `q` still moved (0.959
    -> 0.977) and the measured band did not. Triggering on the cap fired in
    the inverse of the regime it was written for, and the live run showed what
    that cost: five of seven published months shipped a p05-p95 of exactly
    $3.822488 with no note at all, and only the one month at the cap carried
    it. The fix was to trigger on the MEASURED band width against the measured
    width of a fully bound month.

    That fix is what makes this test's reversal free. On 56 residual atoms the
    band is finer-grained and keeps reading utilisation through 87.0-88.5%:
    the measured widths are **$7.3445, $6.8088 and $6.4861** against a
    fully-bound $6.2666, so the gaps are $1.08, $0.54 and $0.22 -- all far
    outside the half-cent tolerance -- and the note correctly stays off. The
    only frozen regime left is the cap itself at 93.0%, which the test above
    covers, and the remaining sub-cap plateau is 90.75-91.25%, too narrow and
    too far from the fully-bound width to trigger anything
    (`test_price.py` pins it).

    So this is now the regression test for the CLOSED plateau: if a future
    panel re-freezes this band, the note's trigger has to be re-examined
    rather than rediscovered from a published CSV."""
    assert qfit.q(base_util, False) < Q_MAX
    util = {"base": {"2027-01": base_util}} | {
        name: {"2027-01": base_util + shift} for name, shift in SHIFTS.items()
    }
    rows = scenario_frame(
        util, {"2027-01": 4.60}, qfit, basisfit,
        paths=TEST_PATHS, rng=np.random.default_rng(SEED),
    ).set_index("scenario")
    expected_width = {0.870: 7.3445, 0.880: 6.8088, 0.885: 6.4861}[base_util]
    width = float(rows.loc["p95", "value"] - rows.loc["p05", "value"])
    assert width == pytest.approx(expected_width, abs=0.01)
    # Still reading utilisation here, so still well clear of the fully-bound
    # $6.2666 -- which is the measurement the note is triggered on.
    assert width - 6.2666 > publish.COLLAPSE_TOL_USD
    for scenario in ("p05", "p25", "p75", "p95"):
        method = rows.loc[scenario, "method"]
        assert "FROZEN" not in method, (base_util, method)


def test_a_fan_below_the_granularity_band_carries_no_frozen_note(
    qfit, basisfit
):
    """The discriminating twin of the CAPPED test above. A note that fired
    everywhere would tell a reader nothing, so a utilisation where the band
    genuinely still reads utilisation must NOT carry it: at 84% `q` is 0.64
    and the measured width, $8.75, is $2.48 clear of the fully-bound
    $6.2666.

    `q` at 84% was 0.77 on the 25-month panel; the flatter 56-month curve
    reads 0.64 at the same utilisation, so this fixture is further below the
    cap than it was rather than closer to it."""
    assert qfit.q(0.84, False) < 0.90
    util = {"base": {"2027-01": 0.84}} | {
        name: {"2027-01": 0.84 + shift} for name, shift in SHIFTS.items()
    }
    rows = scenario_frame(
        util, {"2027-01": 4.60}, qfit, basisfit,
        paths=TEST_PATHS, rng=np.random.default_rng(SEED),
    ).set_index("scenario")
    for scenario in ("p05", "p25", "p75", "p95"):
        assert "FROZEN" not in rows.loc[scenario, "method"]


def test_the_frozen_band_note_does_not_call_a_summer_month_off_summer(
    qfit, basisfit
):
    """Summer `q` reaches the cap too -- q(1.05, summer) = 0.98, the crossing
    being 97.6% on this panel against about 103% on the 25-month one -- so a
    hardcoded "off-summer" in the one channel a reader reaches for when a
    number already looks wrong would state the wrong season at exactly the
    wrong moment. The fully-bound summer band is $6.4429 against off-summer's
    $6.2666, which is the other reason the season is a parameter: the two
    seasons do not even freeze at the same width."""
    assert qfit.q(1.05, True) == Q_MAX
    util = {"base": {"2027-08": 1.05}} | {
        name: {"2027-08": 1.05 + shift} for name, shift in SHIFTS.items()
    }
    rows = scenario_frame(
        util, {"2027-08": 3.20}, qfit, basisfit,
        paths=2_000, rng=np.random.default_rng(SEED),
    ).set_index("scenario")
    assert "FROZEN" in rows.loc["p05", "method"]
    assert "off-summer" not in rows.loc["p05", "method"]


def test_a_daily_row_repeats_its_owning_month(published):
    """There is no daily resolution in this model -- the month is the unit of
    variation -- so a day takes its month's number and says so."""
    days = published[published.period_type == "day"]
    assert len(days) == 14 * len(contract.SCENARIOS) * 2
    for _, row in days.iterrows():
        owning = published[
            (published.component == row.component)
            & (published.period == row.period[:7])
            & (published.scenario == row.scenario)
        ]
        assert float(owning.value.iloc[0]) == pytest.approx(float(row.value))
        assert "repeats owning month" in row.method


def test_a_horizon_month_the_frame_cannot_reach_is_filled_and_says_so(frame):
    """The frame covers seven months; a run date far enough forward asks for
    months past them. Carrying the nearest month silently would publish an
    invented forecast under a real month's label."""
    out = to_contract(frame, datetime.date(2027, 6, 1), VINTAGE)
    filled = out[out.period == "2027-10"]
    assert len(filled)
    assert "filled from nearest available" in filled.method.iloc[0]


def test_the_contract_frame_survives_a_round_trip_to_disk(published, tmp_path):
    """`write_forecast` validates again on the way out and refuses a missing
    scenario, so this is the real gate the file passes before a consumer
    sees it."""
    path = tmp_path / "waha_price_contract.csv"
    contract.write_forecast(published, path)
    assert pd.read_csv(path).shape[0] == published.shape[0]


# --- summary.json ----------------------------------------------------------
# The component's own account of itself. Three things have to survive to disk,
# because a consumer reads the file and not this docstring: the parameter
# count, the fact that `validated` is false and why, and that every forecast
# month sits above the utilisation the curve was fitted on.


@pytest.fixture(scope="module")
def summary_body(tmp_path_factory, panel, qfit, basisfit):
    path = write_summary(
        tmp_path_factory.mktemp("summary") / "summary.json",
        panel,
        qfit,
        basisfit,
        UTIL_BY_SCENARIO,
        rng=np.random.default_rng(SEED),
        today=TODAY,
        source_vintage=VINTAGE,
    )
    assert path.exists()
    return json.loads(path.read_text())


def test_the_summary_lists_every_fitted_parameter(summary_body):
    """At most 7 on 56 observations, and the file must say which.

    The budget: 3 for `q` (intercept, slope, summer term), 1 for the
    overdispersion, 2 for the basis line, and the 56-atom residual pool as
    one. A parameter hidden in a module constant is still a parameter, so the
    file also names the ones that were CHOSEN rather than fitted -- otherwise
    the budget is satisfied by relabelling.

    The observation count went from 25 to 56 and the parameter count did not
    move, which is the one unambiguously good consequence of the longer
    panel: the same seven parameters now rest on twice the data.
    """
    assert len(summary_body["fitted_parameters"]) <= 7
    assert summary_body["observations"] == 56
    names = {entry["name"] for entry in summary_body["fitted_parameters"]}
    assert {"q.intercept", "q.slope", "q.summer_coef"} <= names
    assert {"basis.intercept", "basis.slope"} <= names
    assert summary_body["chosen_not_fitted"]


def test_validated_is_false_because_the_gate_does_not_discriminate(summary_body):
    """Hard-coded false, and NOT tracking `coverage.passes`.

    The gate passes at 50/56 = 0.89. It scores 39/56 for an independent-day
    fan -- the error this model was built to fix -- and 47/56 for the
    seasonless `q`, which is known wrong because it predicted -$2.41 where
    +$1.97 realised. On the 25-month panel that last ordering ran the other
    way, 21/25 against 18/25, and a statistic that ranks the rejected model
    first on one panel and the shipped model first on the next is measuring
    neither, so tying `validated` to it would publish a pass the measurement
    does not support.

    EVERY COUNT IS READ OUT OF THE GATE rather than typed. This test asserted
    "21/25", "18/25" and "8/25" and passed on a string that had been false
    since the panel grew; the only version of it that cannot go stale is one
    that demands the published reason agree with the block beside it."""
    assert summary_body["validated"] is False
    assert summary_body["coverage"]["passes"] is True
    reason = summary_body["validated_reason"]
    gate = summary_body["coverage"]
    disc = gate["discrimination"]
    months = gate["months"]
    assert f"{gate['inside']}/{months}" in reason
    assert f"{disc['independent_day_inside']}/{months}" in reason
    assert f"{disc['seasonless_inside']}/{months}" in reason
    assert "seasonless" in reason.lower()
    # The narrowed-fan control is the one number in this string that makes the
    # rest mean anything -- it is the floor the gate IS good for. Measured
    # 17/56 = 0.30, not the 13/25 = 0.52 that shipped here for two commits;
    # `test_backtest.py` reproduces it from the same construction.
    assert f"{disc['narrow_fan_inside']}/{months}" in reason
    assert "13/25" not in reason
    # And the three 25-month counts this field used to publish are gone.
    for stale in ("21/25", "18/25", "8/25"):
        assert stale not in reason


def test_the_chosen_constants_include_the_ones_that_move_the_output(
    summary_body
):
    """`chosen_not_fitted` exists so the seven-parameter budget cannot be met
    by relabelling, which only works if it is complete.

    Three were missing, and all three move the published number more than a
    fitted parameter does. `congestion.SHARE_CLIP` sets the utilisation slope
    outright -- 29.4 at 1e-2, the shipped 40.9 at 1e-3, 52.4 at 1e-4, 75.4 at
    1e-6 -- while leaving the half-binding point at 79.3%, so it is invisible
    in every diagnostic the fit reports. `congestion.SUMMER_MONTHS` decides
    which months carry the season term at all: dropping October takes the
    slope to 46.3 and the summer shift from -5.91 to -7.13. And
    `backtest.COVERAGE_BAND` is the band the gate is scored on: 13/25 at 50,
    18/25 at 80 and 90, 24/25 at 95 -- so the one number the component reports
    as evidence can be moved from a fail to a 0.96 by changing a constant that
    was not previously listed."""
    names = {entry["name"] for entry in summary_body["chosen_not_fitted"]}
    assert "congestion.SHARE_CLIP" in names
    assert "congestion.SUMMER_MONTHS" in names
    assert "backtest.COVERAGE_BAND" in names


def test_the_summary_records_the_extrapolation(summary_body):
    """Every forecast month runs above the utilisation the slope was fitted
    on, and the range recorded covers every scenario's path rather than base
    alone -- `high_production` is the one that reaches furthest."""
    assert summary_body["max_observed_utilisation"] == pytest.approx(0.822, abs=0.01)
    low, high = summary_body["forecast_utilisation_range"]
    assert high > 0.822
    assert low <= min(UTIL_BY_SCENARIO["low_production"].values()) + 1e-9
    assert high >= max(UTIL_BY_SCENARIO["high_production"].values()) - 1e-9


def test_the_summary_carries_the_limits_the_risk_model_has_to_know(
    summary_body, qfit, basisfit
):
    """The fan is consumed for tail metrics, so the two facts that break a
    tail have to be in the file: where it stops widening, and that it cannot
    print worse than the worst residual it owns.

    THE FREEZE IS NOW SCANNED PER RUN and this test re-runs the scan rather
    than asserting a width. It used to assert `"3.82" in limits`, which was
    the p05-p95 of a 25-atom residual pool quoted as a property of the
    model; on 56 atoms the frozen width is wider, the cap crossing it starts
    at is four points higher, and the 87-88.5% range the limit named as
    frozen is the range the band most visibly still reads. Pinning the
    measurement against the published sentence is the only form of this test
    that catches that class of drift."""
    limits = " ".join(summary_body["known_limits"])
    assert "-0.905" in limits

    grain = publish._band_grain(
        qfit, basisfit, 3.00, rng=np.random.default_rng(SEED), paths=publish.PATHS
    )
    fan = next(limit for limit in summary_body["known_limits"] if "FAN" in limit)
    # The width and the utilisation it freezes at, both as measured.
    assert f"${grain['frozen_width']:.4f}" in fan
    assert f"{grain['cap_util']:.1%}" in fan
    # And the clause that went false has to be withdrawn by name, with the
    # three widths that withdraw it quoted.
    assert "WITHDRAWN" in fan
    for _, width in grain["named_range"]:
        assert f"${width:.2f}" in fan
    assert "3.82" not in limits


def test_the_published_tail_bound_is_the_basis_one_not_the_dollar_at_three(
    summary_body, basisfit
):
    """The one claim in this file a risk model would provision against.

    It used to read "THE TAIL CANNOT PRINT WORSE THAN -$5.90 ... to the cent",
    unconditionally. That is false in the shipped run: `waha_price_paths.csv`
    reaches -$6.245 in 2027-04, because -$5.90 was the bound at a $3.00
    forward and that month's forward is $2.466. The forward-independent
    invariant is the BASIS bound, `intercept + slope + min(residual)`, which
    is **-$8.7112** on the 56-month residual pool against -$8.8952 on the 25,
    and the outright bound is that plus whatever Henry Hub is quoted at. That
    the published figure moved by 18 cents when the panel grew is the second
    reason it has to be computed rather than written down.

    So the file must publish the basis bound and must not publish a bare
    outright one. `price.py` has always stated this correctly; this test is
    here because the two consumer-facing copies did not."""
    bound = float(
        basisfit.intercept + basisfit.slope + basisfit.residuals.min()
    )
    assert bound == pytest.approx(-8.7112, abs=1e-4)
    tail = next(
        limit for limit in summary_body["known_limits"] if "TAIL" in limit
    )
    assert "-$8.71" in tail
    assert "basis" in tail.lower()
    # -$5.90 may only appear WITH the forward it was measured at.
    if "-$5.90" in tail:
        assert "$3.00" in tail


def test_the_published_collapse_limit_is_not_the_pre_fix_monte_carlo_residue(
    summary_body
):
    """Common random numbers made the capped spread exactly $0.0000. The
    README was updated and this string was not, so `summary.json` still told a
    consumer that "the $0.14 that remains is Monte Carlo noise" -- a number
    that stopped existing when the scenarios started sharing a generator
    state, quoted in the one channel a risk model reads. $0.14 may be named
    as the thing that WAS there before common random numbers; it may not be
    published as what remains."""
    collapse = next(
        limit for limit in summary_body["known_limits"] if "COLLAPSE" in limit
    )
    assert "that remains" not in collapse
    assert "$0.0000" in collapse
    assert "common random numbers" in collapse.lower()


def test_the_summary_runs_the_gate_itself_rather_than_being_told_the_answer(
    summary_body
):
    """`write_summary` computes coverage, sign accuracy and the out-of-sample
    backtest from the panel it is given. Accepting them as arguments would let
    a caller publish a result measured on months the model was never scored
    against."""
    assert summary_body["coverage"]["months"] == 56
    assert summary_body["coverage"]["in_sample"] is True
    assert summary_body["sign_accuracy"]["n"] == 54
    assert summary_body["sign_accuracy"]["n"] <= 56
    taken = inspect.signature(publish.write_summary).parameters
    assert "coverage" not in taken
    assert "out_of_sample" not in taken


def test_the_summary_carries_the_out_of_sample_block_beside_the_coverage_one(
    summary_body
):
    """The headline a consumer reads is in sample, and until this block
    existed the file did not say so and offered nothing to compare it with.

    Both blocks ship, side by side, because the comparison IS the finding,
    and on the 56-month panel the two have pulled 24 points apart: **0.65
    coverage point-in-time out of sample against 50/56 = 0.89 in sample**,
    failing the same bar the in-sample figure now clears by eleven months,
    with all four magnitude benchmarks per horizon and pooled. It was 0.69
    against 0.72 -- three points -- so a reader of the in-sample figure alone
    is being misled by four times as much as before.

    The holdout also runs at its OWN path count rather than the published
    fan's, because the figures it produces are quoted in `validated_reason`
    and in the README and have to be reproducible from the house seed alone."""
    gate = summary_body["coverage"]
    oos = summary_body["out_of_sample"]
    pooled = oos["pooled"]
    assert oos["pairs"] == 141
    assert oos["delivery_months"] == 26
    assert oos["horizons"] == [1, 2, 3, 4, 5, 6]
    assert oos["window"] == "2024-07..2026-08"
    assert oos["in_sample"] is False
    assert oos["point_in_time"] is True
    assert oos["paths"] == 8_000
    assert gate["in_sample"] is True
    assert pooled["coverage"] < gate["share"]
    # The gate passes and the holdout fails, on the same panel and the same
    # 0.70 bar. Both verdicts are in the file.
    assert gate["passes"] is True
    assert pooled["passes"] is False
    assert oos["threshold"] == gate["threshold"]
    # All four benchmarks, pooled and per horizon. ALL THREE IMPLEMENTABLE
    # BASELINES NOW BEAT THE MODEL, where on the 25-month panel it beat all
    # three ($2.34 against $3.2331, $2.7774 and $2.5060). The artefact has to
    # carry that reversal, because the README and `validated_reason` were
    # written when the MAE table read the other way.
    assert pooled["mae"] == pytest.approx(2.26, abs=0.01)
    assert pooled["persistence_mae"] == pytest.approx(1.9131, abs=1e-4)
    assert pooled["seasonal_naive_mae"] == pytest.approx(1.8573, abs=1e-4)
    assert pooled["expanding_mean_mae"] == pytest.approx(2.1927, abs=1e-4)
    assert pooled["beats_persistence"] is False
    assert pooled["beats_seasonal_naive"] is False
    assert pooled["beats_expanding_mean"] is False
    # And the ceiling: the model does not beat an unconditional forecast
    # either, by a wider margin than before.
    assert pooled["realised_sd"] == pytest.approx(1.9769, abs=1e-4)
    assert pooled["beats_unconditional"] is False
    assert pooled["effective_n"] == 26
    per = {row["horizon"]: row for row in oos["per_horizon"]}
    assert [per[h]["n"] for h in range(1, 7)] == [26, 25, 24, 23, 22, 21]
    assert per[1]["beats_persistence"] is False
    assert per[3]["beats_expanding_mean"] is False
    assert per[4]["beats_expanding_mean"] is False
    # 16 windows ARE refused at the shipped min_train, and not for the reason
    # the old panel's refusals had: the STEO archive has no release before
    # `jun24` carrying the Permian breakout, so origins 2023-02..2024-05 have
    # no point-in-time input to forecast from at all.
    assert len(oos["refused_windows"]) == 16
    assert all(
        "predates 'jun24'" in w["reason"] for w in oos["refused_windows"]
    )
    assert oos["vintage"]["mean_abs_diff"] == pytest.approx(0.0227, abs=1e-4)
    assert oos["vintage"]["training_is_point_in_time"] is False
    # THE DIAGNOSTICS THAT MAKE THE MAE TABLE READABLE, in the file and not
    # only in the README. Three commits published "beats all three pooled"
    # from this block with no correlation beside it; a consumer reading the
    # artefact has to get both. The MAE table no longer says that, and these
    # are what said so first.
    assert pooled["correlation"] == pytest.approx(0.1371, abs=1e-4)
    assert pooled["r2"] == pytest.approx(-1.0667, abs=1e-4)
    assert pooled["rmse"] == pytest.approx(2.9052, abs=1e-4)
    assert pooled["sd_predicted"] == pytest.approx(0.5602, abs=1e-4)
    assert pooled["sd_realised"] == pytest.approx(2.0281, abs=1e-4)
    assert pooled["rmse_above_realised_sd"] is True
    assert pooled["beats_expanding_mean_rmse"] is False
    for row in oos["per_horizon"]:
        assert "correlation" in row and "r2" in row and "rmse" in row


def test_the_validated_reason_says_the_headline_is_in_sample(summary_body):
    """`validated` was already false; this is about the artefact stating WHY
    the in-sample share beside it is not a prediction. A consumer reads this
    string, so the holdout's figures, the three baselines and the
    unconditional ceiling have to be in it and not only in the block above.

    It also has to WITHDRAW the earlier holdout figures in so many words.
    Two have now been withdrawn: 6/11 = 0.55 with "$2.30 against $1.76",
    from a backtest whose forecast input was the nov26 release's utilisation
    for the month being forecast -- look-ahead -- at one horizon; and the
    $2.34-against-$3.23 table that replaced it, which was correctly measured
    on a 25-month panel this component no longer has. A consumer who quoted
    either needs to be told, not to find them quietly replaced.

    THE FIGURES ARE TAKEN OUT OF THE BLOCKS THEY DESCRIBE. This test used to
    assert "18/25", "$2.34", "$2.78", "$2.51", "11 DELIVERY MONTHS", "$2.76"
    and "$2.20", all of which passed while the field published a holdout
    verdict that had inverted. A string that quotes a sibling block must be
    tested against that block."""
    reason = summary_body["validated_reason"]
    gate = summary_body["coverage"]
    pooled = summary_body["out_of_sample"]["pooled"]
    assert summary_body["validated"] is False
    assert f"{gate['inside']}/{gate['months']}" in reason
    assert "IN SAMPLE" in reason or "in sample" in reason
    assert "persistence" in reason.lower()
    # The withdrawals, by name and by number. Both are historical figures
    # that cannot be re-measured, so these three stay literal on purpose.
    assert "LOOK-AHEAD" in reason.upper()
    assert "6/11" in reason and "withdrawn" in reason
    assert "$2.30" in reason
    assert "$2.34" in reason and "$3.23" in reason
    # The CURRENT figures, each read off the block it belongs to.
    assert f"${pooled['mae']:.2f}" in reason
    for name in ("persistence", "seasonal_naive", "expanding_mean"):
        assert f"${pooled[f'{name}_mae']:.2f}" in reason
    assert f"{pooled['delivery_months']} DELIVERY MONTHS" in reason.upper()
    assert f"${pooled['realised_sd']:.2f}" in reason
    assert f"${pooled['unconditional_mae']:.2f}" in reason
    # The measured verdict against the three, stated rather than implied.
    assert ("BENEATH all three" in reason) is (
        pooled["mae"] < min(
            pooled["persistence_mae"], pooled["seasonal_naive_mae"],
            pooled["expanding_mean_mae"],
        )
    )


def test_the_validated_reason_leads_with_no_forecasting_skill(summary_body):
    """The second overstatement this field carried, and the more expensive one.

    It published "the model beats ALL THREE pooled" as the out-of-sample
    headline. That was arithmetically true on the 25-month panel and
    materially misleading there; on 56 months the model loses to all three
    on MAE and on RMSE, and the sentence was still in the artefact. Either
    way the correlation is the thing that settles it: +0.14 pooled, R2
    -1.07, RMSE $2.91 above the realised series' own sd of $2.03.

    So the correlation has to come FIRST in this string, and the MAE table
    must not be stated before it or without it. A consumer who stops reading
    after one sentence must not come away thinking this forecasts anything.

    ORDER IS THE REQUIREMENT AND THE FIGURES ARE THE BLOCK'S. The literal
    "+0.06", "-0.41" and "$3.24" this test used to demand were the reason it
    could not see the field go stale."""
    reason = summary_body["validated_reason"]
    pooled = summary_body["out_of_sample"]["pooled"]
    correlation = f"{pooled['correlation']:+.2f}"
    assert "NO DEMONSTRATED FORECASTING SKILL" in reason.upper()
    assert correlation in reason
    assert f"{pooled['r2']:+.2f}" in reason
    assert f"${pooled['rmse']:.2f}" in reason
    assert f"${pooled['sd_realised']:.2f}" in reason
    assert "near-constant" in reason.lower()
    # ORDER, which is the whole requirement: the correlation is stated before
    # the MAE comparison, never after it, and the headline is the first thing
    # in the field rather than a qualification three paragraphs down.
    assert reason.upper().index("NO DEMONSTRATED FORECASTING SKILL") < 60
    assert reason.index(correlation) < reason.index("MAE TABLE")
    assert reason.index(correlation) < reason.index(f"${pooled['mae']:.2f}")
    assert reason.index(correlation) < reason.index(
        f"${pooled['persistence_mae']:.2f}"
    )
    # And the phrase that WAS the overstatement cannot come back as a claim.
    # It survives only inside the withdrawal, in quotation marks.
    assert "beats ALL THREE" not in reason
    assert "beats all three" not in reason


# --- the CLI ---------------------------------------------------------------
# `run` is the only thing in this component that produces the deliverable:
# four files in one directory from inputs it resolves itself. Until it
# existed the component was a library nothing drove, and the Monte Carlo
# chart the whole model is for did not get built.


@pytest.fixture(scope="module")
def cli_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("waha_run")
    body = publish.run(
        out=out, today=TODAY, source_vintage=VINTAGE, paths=400, seed=SEED
    )
    return out, body


def test_the_cli_writes_all_four_deliverables(cli_run):
    out, _ = cli_run
    for name in (
        "waha_price.csv", "waha_price_paths.csv", "monte_carlo.png", "summary.json"
    ):
        assert (out / name).exists(), name
        assert (out / name).stat().st_size > 0, name


def test_the_cli_output_passes_the_shared_contract(cli_run):
    """`write_forecast` validates on the way out, so a file that landed has
    already been checked -- but the magnitude bands are new and the live
    utilisation is past anything the panel saw, so it is checked again here
    against the frame as a consumer would read it."""
    out, _ = cli_run
    rows = pd.read_csv(out / "waha_price.csv")
    contract.validate(rows, "WahaPrice")
    assert set(rows.component) == {"WahaPrice", "WahaBasis"}
    assert set(rows.scenario) == set(contract.SCENARIOS)
    assert set(rows.regime) <= {"loose", "tight", "binding"}


def test_the_cli_writes_the_input_vintage_not_the_run_date(cli_run):
    out, body = cli_run
    rows = pd.read_csv(out / "waha_price.csv")
    assert set(rows.source_vintage) == {VINTAGE.isoformat()}
    assert set(rows.issued_at) == {TODAY.isoformat()}
    assert body["source_vintage"] == VINTAGE.isoformat()


def test_the_cli_reports_the_gate_and_declines_to_call_it_validation(cli_run):
    """The one-line summary has to carry both, because a run that prints a
    passing gate and nothing else reads as a validated model."""
    _, body = cli_run
    assert body["validated"] is False
    assert "passes" in body["coverage"]


def test_the_cli_runs_at_the_live_utilisation_the_readme_quotes(cli_run):
    """The utilisation path is rebuilt from STEO and the capacity survey --
    the same two series the panel's own denominator uses -- rather than
    typed in, so the forecast and the regression cannot drift apart.

    Measured: **83.2% to 97.0%** across the six months and nine scenarios,
    against the 87-94% this test was written at. The denominator moved with
    the panel repair (utilisation now nets net storage as well as local
    demand), so a hard-coded band here would have been asserting a range the
    run no longer produces."""
    _, body = cli_run
    low, high = body["forecast_utilisation_range"]
    assert 0.80 < low < high < 0.98
    assert low == pytest.approx(0.832, abs=0.01)
    assert high == pytest.approx(0.970, abs=0.01)
    assert high > body["max_observed_utilisation"]
    # The top of the range is now ABOVE the 93.0% cap crossing, so the
    # highest-utilisation scenario months publish a frozen band. That was not
    # true of the 25-month panel's 87-94% range against an 88.8% crossing
    # either -- but there only the last month reached it, and here five of the
    # six scenarios do at the top month.
    assert high > 0.93


def test_a_missing_input_file_is_named_rather_than_guessed(tmp_path):
    """A run that quietly skipped an absent input would publish a fan built
    on less than it claims."""
    with pytest.raises(SystemExit, match="nowhere"):
        publish.run(
            out=tmp_path, today=TODAY, source_vintage=VINTAGE, paths=100,
            seed=SEED, curve_dir=tmp_path / "nowhere",
        )


# --------------------------------------------------------------------------
# Scenarios come from the components, not from two chosen numbers
# --------------------------------------------------------------------------


def test_the_scenario_shift_constants_are_gone():
    """The nine scenarios used to separate by +/-0.80 Bcf/d of production and
    +/-0.35 of demand, both read out of `pricing-output-fixture` because the
    risk model had been built against those magnitudes. Four of the nine
    scenarios were exactly as wide as two numbers nobody estimated."""
    import publish

    assert not hasattr(publish, "PRODUCTION_SCENARIO_BCF_D")
    assert not hasattr(publish, "WEATHER_SCENARIO_BCF_D")


def test_high_production_utilisation_derives_from_high_production_supply():
    """The whole point of the repair. `high_production` must enter this
    model as the supply component's own high_production path, not as base
    plus a constant."""
    import publish

    paths = publish.utilisation_paths(publish.component_months())
    for month in paths["base"]:
        assert paths["high_production"][month] > paths["base"][month]
        assert paths["low_production"][month] < paths["high_production"][month]


def test_warm_sends_more_gas_out_of_the_basin_in_the_heating_months():
    """The sign that catches people out, and it is seasonal.

    November through March, warm means less gas burned heating buildings
    inside the basin, so MORE of it has to leave against a fixed takeaway:
    warm RAISES utilisation and weakens Waha. The demand component's own
    warm path is 0.032 to 0.071 Bcf/d below cold across those months.

    This test originally asserted the sign for every month and failed on
    2027-05, where warm is 0.0012 Bcf/d ABOVE cold. The component is right
    and the assertion was wrong: by May the binding weather sensitivity is
    cooling load, not heating, so a warm May burns MORE gas in basin. The
    crossover is pinned below rather than smoothed away, because a model
    that applied one sign all year would have the weather view backwards
    for a third of the year."""
    import publish

    paths = publish.utilisation_paths(publish.component_months())
    heating = [m for m in paths["base"] if m.endswith(("-11", "-12", "-01", "-02", "-03"))]
    assert len(heating) >= 5
    for month in heating:
        assert paths["warm"][month] > paths["cold"][month], month


def test_the_weather_sign_crosses_over_by_late_spring():
    """The cooling-season half of the same mechanism, asserted so a future
    change that imposes one sign on every month fails here."""
    import publish

    paths = publish.utilisation_paths(publish.component_months())
    if "2027-05" in paths["base"]:
        assert paths["warm"]["2027-05"] < paths["cold"]["2027-05"]


def test_the_published_weather_spread_is_far_narrower_than_the_old_constant():
    """Reported rather than hidden: the demand component's own warm/cold
    scenarios differ by about 0.042 Bcf/d, where the deleted constant
    asserted 0.70. The price fan will narrow by roughly that ratio, and
    that is the components speaking instead of a fixture."""
    import publish

    paths = publish.utilisation_paths(publish.component_months())
    month = sorted(paths["base"])[0]
    takeaway_spread = abs(paths["warm"][month] - paths["cold"][month])
    assert 0.0 < takeaway_spread < 0.70 / 25.254


def test_the_dry_conversion_is_applied_to_the_published_supply_leg():
    """`supply.csv` publishes STEO MARKETED gas under the contract's `Supply`
    name -- 31.201 Bcf/d for 2026-12, where dry is 23.806. Takeaway capacity
    moves dry gas, so utilisation must be taken on the dry leg. Without the
    conversion every scenario prints above 100% utilisation and the model
    saturates everywhere."""
    import publish

    paths = publish.utilisation_paths(publish.component_months())
    for scenario, by_month in paths.items():
        for month, util in by_month.items():
            assert 0.3 < util < 1.05, (scenario, month, util)


def test_the_assumptions_manifest_carries_no_superseded_literals(panel, qfit, basisfit):
    """The manifest describes the constants and justifies them with
    measurements. Those measurements were typed in against a 25-month
    panel, so when the panel doubled the justifications became false while
    the constants stayed right -- the quiet failure, because nothing about
    the code changed and nothing complained.

    Every figure is derived now. This asserts the superseded ones are
    absent, naming each, because a derived string can be reintroduced as a
    literal by anyone editing the sentence around it."""
    import json

    import publish

    text = json.dumps(
        {
            "fitted": publish._fitted_parameters(qfit, basisfit, panel),
            "chosen": publish._chosen_not_fitted(panel),
        }
    )
    superseded = (
        "25-month panel",
        "Seven on 25 observations",
        "72.7-82.2",
        "17.4% negative days",
        "500 daily prints over 25 months",
        "13 of the 25 months",
        "the shipped 40.9 at 1e-3",
        "the two Octobers",
        "13/25 on a 50% band",
    )
    present = [literal for literal in superseded if literal in text]
    assert present == [], present


def test_the_manifest_measures_this_panel(panel, qfit, basisfit):
    """And the positive half: the figures it does carry are this panel's."""
    import json

    import publish

    text = json.dumps(
        {
            "fitted": publish._fitted_parameters(qfit, basisfit, panel),
            "chosen": publish._chosen_not_fitted(panel),
        }
    )
    assert f"{int(panel['days'].sum()):,} daily prints over {len(panel)} months" in text
    assert f"{publish._saturated_months(panel)} of the {len(panel)} months" in text
    assert publish._non_summer_span(panel) in text
