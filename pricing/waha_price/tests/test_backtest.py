"""Tests for the gate: coverage of the fan, and direction against persistence.

This is the file that decides whether the component may call itself validated,
so the tests here are written to be capable of failing, and four of them pin
findings that are not flattering.

EVERY NUMBER IN THIS FILE WAS RE-MEASURED ON THE 56-MONTH PANEL (2022-01 to
2026-08, 1,135 prints, 262 negative days), which replaced the 25-month one.
Two of the findings it used to pin changed sides and say so where they are
measured; the out-of-sample section below changed verdict outright.

`test_a_fan_narrowed_to_a_quarter_of_its_residual_spread_fails_the_gate` is
the one that makes the rest mean anything. A coverage function that returned
1.0 unconditionally would pass every other assertion in this file; that test
shrinks the residual pool to a quarter and demands the gate report the
collapse. It scores 17/56 = 0.3036, and the assertion PINS that number rather
than merely checking it is under the threshold -- the loose version was
satisfied for two commits while three places published 13/25.

`test_coverage_now_ranks_the_seasoned_curve_above_the_seasonless_one` pins
what used to be the opposite finding. On the 25 months the seasonless `q` --
the documented error that predicted -$2.41 where +$1.97 realised -- scored
**higher** coverage than the shipped curve, 21/25 against 18/25, because a
vague model covers more. On 56 months the ordering is the other way, 47/56
against 50/56, and that is still not evidence for the season term: three
months on 56 is 1.3 binomial standard errors, and the statistic that ranked
the rejected model first on one panel cannot certify the shipped one on the
next. Coverage is a calibration floor and nothing else.

Everything here is IN SAMPLE. The 56 months scored are the 56 months the
curve and the basis line were fitted on, and the residual each month realised
is one of the 56 atoms the fan resamples -- which
`test_a_month_that_cannot_bind_is_scored_against_a_residual_it_belongs_to`
makes concrete: for a month the model says cannot bind, containment reduces
to whether that month's own residual is an extreme order statistic of the
sample it is a member of.
"""
import dataclasses

import numpy as np
import pandas as pd
import pytest

from backtest import (
    COVERAGE_BAND, COVERAGE_THRESHOLD, coverage, out_of_sample, sign_accuracy,
)
from congestion import fit, monthly_panel, panel_inputs
from price import fit_basis, simulate

#: The scalar Henry Hub the panel's basis is taken against, as in
#: `test_price.py`. The gate recovers it back out of the fit so that the
#: simulated fan and the realised print are on the same scale; a test below
#: pins that the recovery is exact.
HH = 3.00


@pytest.fixture(scope="module")
def panel():
    return monthly_panel(**panel_inputs())


@pytest.fixture(scope="module")
def qfit(panel):
    return fit(panel)


@pytest.fixture(scope="module")
def basisfit(panel):
    return fit_basis(panel, hh_reference=HH)


@pytest.fixture(scope="module")
def gate(panel, qfit, basisfit):
    """The shipped configuration: seed 7, the default 20,000 paths."""
    return coverage(panel, qfit, basisfit, rng=np.random.default_rng(7))


def test_coverage_is_reported_against_the_nominal_band(gate):
    """The first attempt scored 4/25 = 16% on a 90% band, by drawing days
    independently. That failure is what this gate exists to catch. (That
    figure was measured on the 25-month panel this one replaced; it is quoted
    as the history of the construction, not as a score on these 56 months.)"""
    assert gate["months"] == 56
    assert gate["band"] == 90
    assert gate["inside"] == sum(r["inside"] for r in gate["per_month"])


def test_the_fan_contains_most_of_realised_history(gate):
    assert gate["share"] >= COVERAGE_THRESHOLD, gate["per_month"]


def test_sign_accuracy_is_scored_against_persistence_not_against_zero(
    panel, qfit, basisfit
):
    """A direction call has to beat 'next month looks like this month'."""
    s = sign_accuracy(panel, qfit, basisfit)
    assert "persistence_share" in s
    assert s["beats_persistence"] is (s["share"] > s["persistence_share"])


def test_the_2024_11_outlier_is_reported_not_smoothed(gate):
    """44.4% negative days at 74.2% utilisation, where the fitted q says
    4.3%. (The plan quotes 0.5%; that figure reproduces for neither season on
    this panel, and the measured one is in the row.) On the 25-month panel the
    same month read 73.4% utilisation and q = 8.4% -- the utilisation moved
    with the recomputed denominator and the q halved with the flatter fitted
    curve, so the month is twice as anomalous as it was, not less. It is not
    understood, and a gate that hides it is worse than one that fails."""
    assert any(r["month"] == "2024-11" for r in gate["per_month"])


def test_a_pooled_statistic_records_its_effective_sample_size(panel, qfit, basisfit):
    """108 origin-horizon pairs are 18 delivery months at 6 overlapping
    horizons. Treating them as independent inflated a t-statistic to -2.06
    when no horizon reached significance on its own.

    So the direction call's own `n` may never exceed the number of months in
    the panel. On 56 months it is 54 -- one change per month boundary, less
    the first, which the persistence baseline has nothing before."""
    s = sign_accuracy(panel, qfit, basisfit)
    assert s["n"] == 54
    assert s["n"] <= len(panel)


def test_the_gate_passes_by_eleven_months_rather_than_half_of_one(gate):
    """50 of 56 at seed 7 and the default 20,000 paths: 0.8929 against a 0.70
    bar, which is 39.2 months. The margin is **10.8 months**, where on the
    25-month panel it was half a month (18 of 25 = 0.72 against 17.5), and
    that is the single largest change the longer panel made to this file.

    The reason is not a better model. 28 of these 56 months printed no
    negative day at all and sit in the middle of a residual pool two thirds
    wider than the old one, so the fan contains them easily; the gate is
    measuring that the 2022-2023 months were quiet, not that the curve
    predicts anything. It makes the statistic WEAKER as evidence, not
    stronger -- a floor at 0.70 that a model clears by eleven months cannot
    discriminate between models at all.

    One month still moves with the seed: 50 at seeds 1, 2, 7 and 11, 49 at 3
    and 42, and the month that flips is always 2022-06, which sits exactly on
    its own p95 (see
    `test_the_at_edge_month_is_structural_and_the_headline_moves_by_one`). It
    is no longer path-sensitive: 50 at 5,000 paths and at 40,000 alike, where
    the old panel's two knife-edge months could land either way below about
    10,000."""
    assert gate["inside"] == 50
    assert gate["share"] == pytest.approx(0.8929, abs=1e-9)
    assert gate["passes"] is True


def test_a_fan_narrowed_to_a_quarter_of_its_residual_spread_fails_the_gate(
    panel, qfit, basisfit
):
    """The discriminating test, and the reason any other number here means
    anything: a coverage function that always returned 1.0 would pass every
    other assertion in this file.

    The construction is unchanged -- independent days AND a residual spread a
    quarter of the measured one, which is both halves of the first attempt's
    error -- but it NO LONGER REPRODUCES THE $1.30 WIDTH the first attempt
    quoted. On the 25-month pool a quarter of the residuals gave a mean band
    of $1.3344; on this pool, whose residual sd is $1.68 against $1.01, the
    same quarter gives **$1.9056**. So the test is named for what it does
    rather than for a width it used to land on.

    At that width the gate reports **17/56 = 0.3036** and fails, against
    8/25 = 0.32 before -- the same share from a band half again as wide,
    which is the point: it does not reach the 16% the first attempt scored,
    and that gap is the honest limit of an in-sample gate. Each month's fan is
    centred on its own fitted value and resamples its own residual, so even a
    fan this narrow catches three months in ten."""
    narrow = dataclasses.replace(basisfit, residuals=basisfit.residuals * 0.25)
    # Shrinking the residuals makes this a hypothetical fan rather than a fit
    # of this panel, so the reference can no longer be recovered from it and
    # has to be stated. The gate refuses it otherwise, which is the point of
    # the check two tests below.
    c = coverage(
        panel,
        qfit,
        narrow,
        rng=np.random.default_rng(7),
        overdispersion=1.0,
        hh_reference=HH,
    )
    width = np.mean([r["p_high"] - r["p_low"] for r in c["per_month"]])
    assert width == pytest.approx(1.9056, abs=0.01)
    # PINNED, not merely below the threshold. `share < COVERAGE_THRESHOLD` can
    # never catch a wrong figure quoted elsewhere -- it was satisfied for two
    # commits while this module, `summary.json` and the README all published
    # 13/25 = 0.52 for a construction that measured 8/25 = 0.32.
    assert c["inside"] == 17
    assert c["share"] == pytest.approx(0.3036, abs=1e-9)
    assert c["share"] < COVERAGE_THRESHOLD
    assert c["passes"] is False


def test_coverage_now_ranks_the_seasoned_curve_above_the_seasonless_one(
    panel, basisfit, gate
):
    """THE FINDING THAT BOUNDS WHAT THIS GATE MAY BE QUOTED FOR, AND IT
    CHANGED SIDES ON THE LONGER PANEL. The bound did not.

    The seasonless `q` is the documented expensive error of this component:
    fitted on utilisation alone it predicted -$2.41 where +$1.97 realised. On
    the 25 months it covered **more** of history than the shipped curve,
    21/25 against 18/25, because its flat slope (7.8, half-binding at 105%
    utilisation) put every month at a middling q where the U-shaped share
    draw opens the band at both ends: a model that says 'anything could
    happen' is never caught out.

    On 56 months the ordering reverses -- **47/56 = 0.8393 seasonless against
    50/56 = 0.8929 shipped** -- because the seasonless fit here is not flat
    at all (slope 34.0 against the shipped 37.1, half-binding at 84.8%
    against 82.5%), so it no longer buys the vagueness that used to win.

    THE CONCLUSION IS UNCHANGED, AND THE REVERSAL IS WHY. A statistic that
    ranked the rejected model first on one panel and the shipped model first
    on the next is not measuring the season term either time. Three months on
    56 is 1.3 binomial standard errors at a nominal 0.90 (sd 0.040 = 2.2
    months), so this ordering is inside noise even read on its own terms.
    Coverage is a floor against a fan that is too narrow and evidence of
    nothing else; the season term is justified by the fit and by the direction
    call, and this test exists so that the gate is never cited as having
    validated it.

    Pinned as counts in both directions: an inequality in EITHER direction
    would now be a claim this file cannot support."""
    seasonless = fit(panel.assign(summer=False))
    assert seasonless.summer_coef == pytest.approx(0.0, abs=1e-9)
    assert seasonless.slope == pytest.approx(33.96, abs=0.01)
    assert seasonless.half_bind_util == pytest.approx(0.8482, abs=1e-4)
    c = coverage(panel, seasonless, basisfit, rng=np.random.default_rng(7))
    assert c["inside"] == 47
    assert c["share"] == pytest.approx(0.8393, abs=1e-9)
    assert gate["inside"] - c["inside"] == 3
    # 1.3 binomial sd of a perfectly calibrated 90% band on 56 months, which
    # is the size of the thing the gate is being asked to rank models on.
    assert abs(gate["share"] - c["share"]) < 2.0 * (0.9 * 0.1 / 56) ** 0.5


def test_the_misses_are_the_summer_classified_october_shoulder_months(gate):
    """Two of the six misses are one failure, not two: the two Octobers,
    which the panel classifies as summer, where the curve says the pipe
    essentially cannot bind (q = 0.9% and 3.9%) and 41% and 59% of days
    printed negative anyway. The fan at a near-zero q has no room to be wrong
    in, so these months miss by dollars rather than cents.

    It points somewhere specific -- SUMMER_MONTHS runs July to October, and
    the Octobers are the shoulder, not the peak -- but that is a hypothesis
    about `congestion`, measured here and not acted on.

    ON THE 56-MONTH PANEL IT IS TWO MONTHS AND NOT THREE. 2025-09 was the
    third; it is now contained (q 7.9%, realised share 52%, band -$1.24 to
    +$6.71 against a -$0.49 print), because the wider residual pool reaches
    down far enough to hold it. The Septembers are no longer part of the
    finding, and the two Octobers still are.

    The other four misses are three different failures and are not this one:
    2022-05 and 2022-08 printed +$7.34 and +$7.68, ABOVE the top of a fan
    whose upper edge is a residual order statistic (they are the two largest
    residuals in the pool); 2024-11 is the documented anomaly two tests up;
    and 2026-04 printed -$5.71 below a p05 of -$4.51, the deepest month in the
    panel and the one the fan's own lower bound cannot reach."""
    shoulder = {"2024-10", "2025-10"}
    assert shoulder <= set(gate["misses"])
    assert sorted(gate["misses"]) == [
        "2022-05", "2022-08", "2024-10", "2024-11", "2025-10", "2026-04"
    ]
    for row in gate["per_month"]:
        if row["month"] in shoulder:
            assert row["summer"] is True
            assert row["q"] < 0.04
            assert row["realised_share"] > 0.40
        # The September that used to be the third one, now contained.
        if row["month"] == "2025-09":
            assert row["summer"] is True
            assert row["realised_share"] > 0.40
            assert row["inside"] is True


def test_a_month_that_cannot_bind_is_scored_against_a_residual_it_belongs_to(
    gate, basisfit
):
    """What in-sample costs, made concrete.

    When q is essentially zero every path draws a share of exactly zero, so
    the fan collapses to the 56 residuals shifted by the intercept and the
    Henry Hub leg -- and the realised month contributed one of those 56. For
    2022-08, which printed no negative day at all, containment therefore
    reduces to whether its own residual is an extreme order statistic of the
    sample it is a member of. It is the LARGEST of the 56, and the p95 of that
    pool lands on the third-largest, so the month prints above its own band
    and is scored as a miss. No property of the model was tested.

    The 25-month panel made this point with 2025-08 at the bottom of the pool
    rather than 2022-08 at the top -- that month's residual is now the
    second-lowest of 56 and its fan reaches it comfortably. The failure mode
    is the membership, not the month, which is why the test follows whichever
    month is currently on the edge of the pool it belongs to."""
    row = next(r for r in gate["per_month"] if r["month"] == "2022-08")
    assert row["q"] < 0.01
    assert row["realised_share"] == 0.0
    assert row["inside"] is False
    # Its own residual IS the largest atom in the pool its fan resamples.
    # To 1e-4 because the row's price is published to four decimals.
    own_residual = row["realised_price"] - HH - basisfit.intercept
    assert own_residual == pytest.approx(float(basisfit.residuals.max()), abs=1e-4)
    # And the band's top is the third-largest of the same 56, so a month
    # holding the largest cannot be contained by its own fan.
    third_highest = float(np.sort(basisfit.residuals)[-3])
    assert row["p_high"] == pytest.approx(
        HH + basisfit.intercept + third_highest, abs=0.05
    )
    assert row["realised_price"] > row["p_high"]


def test_the_at_edge_month_is_structural_and_the_headline_moves_by_one(
    panel, qfit, basisfit, gate
):
    """"By cents" was wrong by ten orders of magnitude, and the correction
    STRENGTHENS the refusal to call the gate validation. On the 56-month
    panel it is ONE month rather than two, and it falls on the contained side
    rather than the missing one.

    2022-06 sits ON its p95 to the last representable bit -- `realised - p95`
    is exactly 0.0 -- and is therefore counted as inside. It is not a near
    miss: in a month where q is essentially zero (0.0015 here) the fan IS the
    56-residual pool shifted by the intercept and the Henry Hub leg, so a
    month whose own residual is an extreme order statistic of that pool is
    guaranteed to land on the edge. 2022-06's residual is the 54th of 56, and
    the p95 of that pool lands exactly on it; the month lands exactly on its
    own atom.

    THE TIE-BREAK NOW RUNS THE OTHER WAY, and it is observable rather than
    hypothetical. Counting an at-the-edge atom as a miss gives 49/56 = 0.875
    against the headline 50/56 = 0.8929, and the seed does the counting:
    2022-06 is inside at seeds 1, 2, 7 and 11 and outside at 3 and 42, which
    is the only month in the panel that moves at all across those six seeds.
    So the headline is still a floating-point tie-break away from a different
    answer -- one month now rather than two, on a panel where the
    shipped-versus-seasonless ordering the gate is asked to certify is three.

    On the 25-month panel the two at-edge months were 2025-01 (9e-12 above
    its p95) and 2025-08 (on its p05), both misses, and counting them as
    contained gave 20/25 = 0.80 against the 18/25 headline."""
    rng = np.random.default_rng(7)
    edges = {}
    for i in range(len(panel)):
        draws = simulate(
            float(panel["util"].iat[i]),
            bool(panel["summer"].iat[i]),
            HH,
            qfit,
            basisfit,
            paths=20_000,
            rng=rng,
            days=int(panel["days"].iat[i]),
        )
        low, high = (float(x) for x in np.percentile(draws, [5.0, 95.0]))
        realised = float(panel["price"].iat[i])
        edges[str(pd.Period(panel["month"].iat[i], freq="M"))] = (
            realised - low, realised - high
        )

    assert edges["2022-06"][1] == pytest.approx(0.0, abs=1e-12)
    assert edges["2022-06"][1] == 0.0

    # No month is at the edge AND outside the band: the one at-edge month is
    # counted as contained, which is the direction that changed.
    at_edge_miss = [
        month for month, (lo, hi) in edges.items()
        if not (lo >= 0.0 and hi <= 0.0) and (abs(lo) < 1e-9 or abs(hi) < 1e-9)
    ]
    assert at_edge_miss == []
    at_edge_inside = [
        month for month, (lo, hi) in edges.items()
        if (lo >= 0.0 and hi <= 0.0) and (abs(lo) < 1e-9 or abs(hi) < 1e-9)
    ]
    assert sorted(at_edge_inside) == ["2022-06"]
    assert gate["inside"] - len(at_edge_inside) == 49

    # The structural half: the month's own residual is an extreme order
    # statistic of the pool its own fan resamples, and its band's top is that
    # same atom.
    order = list(np.argsort(basisfit.residuals))
    months = [str(pd.Period(m, freq="M")) for m in panel["month"]]
    assert order.index(months.index("2022-06")) == 53
    # That atom is the TOP OF THE BAND FOR EVERY near-zero-q month, not just
    # for the month that owns it: five different months with five different
    # utilisations publish the same p95 to the cent, because all five fans
    # are the same pool.
    own_atom = round(
        HH + basisfit.intercept + float(basisfit.residuals[months.index("2022-06")]), 4
    )
    shared = {
        row["month"]: row["p_high"] for row in gate["per_month"]
        if row["month"] in ("2022-01", "2022-05", "2022-06", "2022-08", "2022-09")
    }
    assert set(shared.values()) == {own_atom}
    zero_share = [m for m, s in zip(months, panel["share"]) if s == 0.0]
    assert len(zero_share) == 28
    pool = {m: basisfit.residuals[months.index(m)] for m in zero_share}
    assert max(pool, key=pool.get) == "2022-08"
    assert min(pool, key=pool.get) == "2025-08"


def test_the_gate_note_is_built_from_the_controls_it_just_measured(gate):
    """A consumer reads `summary.json`, not this test. The note already says
    the gate cannot tell a good fan from an over-wide one; it has to also say
    that its own headline moves on a rounding rule, and what the two
    alternative models it was asked to rank actually scored.

    THIS TEST USED TO ASSERT THE LITERAL "20/25", which passed only because
    the note was a 25-month transcript that the 56-month panel had already
    falsified -- the tie-break now runs the other way, from 50/56 to 49/56,
    and the seasonless ordering reversed outright. So what is pinned here is
    the STRUCTURE: every count the note cites must be the one the gate
    measured on the panel in front of it, and the wording must follow
    whichever way the comparison came out. A literal here would rot the next
    time the panel grows, which is exactly how the last one rotted."""
    note = gate["note"]
    disc = gate["discrimination"]
    months = gate["months"]

    # The tie-break, and the alternative headline it produces.
    assert "tie-break" in note.lower()
    assert f"{gate['inside']}/{months}" in note
    if disc["at_band_edge"]:
        assert f"{disc['alternative_inside']}/{months}" in note
        for month in disc["at_band_edge"]:
            assert month in note
    assert disc["alternative_inside"] == 49
    assert disc["at_band_edge"] == ["2022-06"]

    # The two controls that bound what the share may be quoted for, by count
    # AND by direction -- the direction is the half that inverted.
    assert f"{disc['independent_day_inside']}/{months}" in note
    assert f"{disc['seasonless_inside']}/{months}" in note
    assert "seasonless" in note.lower()
    if disc["seasonless_inside"] > gate["inside"]:
        assert "COVERAGE REWARDS VAGUENESS" in note
    else:
        assert "RUNNING THE OTHER WAY" in note

    # The floor the gate IS good for, scored rather than remembered.
    assert f"{disc['narrow_fan_inside']}/{months}" in note
    assert f"${disc['narrow_fan_width']:.4f}" in note

    # And no figure from the 25-month panel survives anywhere in it.
    for stale in ("18/25", "20/25", "21/25", "4/25", "25 residual"):
        assert stale not in note


def test_the_gate_is_deterministic_under_a_fixed_seed(panel, qfit, basisfit):
    first = coverage(panel, qfit, basisfit, rng=np.random.default_rng(7))
    second = coverage(panel, qfit, basisfit, rng=np.random.default_rng(7))
    assert first == second


def test_a_wider_band_cannot_contain_less_than_a_narrower_one(
    panel, qfit, basisfit, gate
):
    narrow = coverage(panel, qfit, basisfit, rng=np.random.default_rng(7), band=50)
    assert narrow["band"] == 50
    assert narrow["inside"] <= gate["inside"]


def test_the_2024_11_row_carries_the_model_q_beside_the_realised_share(gate):
    """The row has to be diagnosable, not merely present: this month is a
    failure of the curve, and the only way to see that in the output is to
    have the model's q and the realised share side by side.

    Measured on the shipped fit, q is 0.0434 rather than the 0.005 the plan
    quotes -- that figure does not reproduce on this panel for a non-summer
    month at 74.2% utilisation. The point survives the correction and sharpens
    on the longer panel: 44.4% of days bound where the curve expected 4.3%,
    TEN times its own expectation (five times, at the 25-month panel's 8.4%),
    and nothing in this model explains it."""
    row = next(r for r in gate["per_month"] if r["month"] == "2024-11")
    assert row["util"] == pytest.approx(0.7415, abs=0.01)
    assert row["realised_share"] == pytest.approx(0.444, abs=0.01)
    assert row["q"] == pytest.approx(0.0434, abs=0.005)
    assert row["realised_share"] > 5 * row["q"]


def test_the_model_and_persistence_are_scored_on_the_same_months(
    panel, qfit, basisfit
):
    """Different samples would make the comparison meaningless: a direction
    call scored on 24 months against a baseline scored on 23 is not a
    comparison, it is two numbers."""
    s = sign_accuracy(panel, qfit, basisfit)
    assert s["correct"] <= s["n"]
    assert s["persistence_correct"] <= s["n"]
    assert s["share"] == pytest.approx(s["correct"] / s["n"], abs=5e-5)
    assert s["persistence_share"] == pytest.approx(
        s["persistence_correct"] / s["n"], abs=5e-5
    )


def test_the_direction_call_is_ahead_of_persistence_by_two_months_of_54(
    panel, qfit, basisfit
):
    """28 of 54 against 26 of 54: **0.5185 against 0.4815**. The margin is two
    months, which on 54 paired observations is well under one standard error
    -- ahead, not demonstrated. It is pinned at the month level rather than
    the share so that the size of the claim is visible in the assertion.

    THE CALL GOT WORSE AND CLOSER TO A COIN on the longer panel. On the 25
    months it was 15 of 23 against 12 of 23, 0.652 against 0.522 -- a
    three-month margin on a quarter of the sample. 0.519 on 54 months is two
    months from chance in a construction where the thing being called is the
    sign of a one-month change, and it is the same direction of travel as the
    out-of-sample section below: the 2022-2023 months the panel gained are
    months this model has nothing to say about."""
    s = sign_accuracy(panel, qfit, basisfit)
    assert s["n"] == 54
    assert s["correct"] == 28
    assert s["persistence_correct"] == 26
    assert s["share"] == pytest.approx(0.5185, abs=1e-4)
    assert s["persistence_share"] == pytest.approx(0.4815, abs=1e-4)
    assert s["beats_persistence"] is True


def test_the_window_names_the_months_whose_direction_was_called(
    panel, qfit, basisfit
):
    """The window goes into the published summary, so it has to name the
    months that were scored and not the months they were measured from.

    A change is a call about where the basis lands, so the month a change
    belongs to is the month it lands IN. The 56-month panel gives 55
    one-month changes landing in 2022-02..2026-08, and the first is dropped
    because the persistence baseline has nothing before it -- so the scored
    months are 2022-03..2026-08, 54 of them, and the span must agree with the
    `n` reported beside it."""
    s = sign_accuracy(panel, qfit, basisfit)
    assert s["window"] == "2022-03..2026-08"
    first, last = s["window"].split("..")
    assert (
        pd.Period(last, freq="M") - pd.Period(first, freq="M")
    ).n + 1 == s["n"]


def test_neither_verdict_is_a_magnitude_error(panel, qfit, basisfit, gate):
    """56 months, a regressor extrapolated past its support, and a settlement
    reference we do not have cannot validate a price LEVEL. An MAE reported
    here would be read as a verdict, so there is none to read."""
    s = sign_accuracy(panel, qfit, basisfit)
    for result in (gate, s):
        assert not any("mae" in key.lower() for key in result)
        assert not any("rmse" in key.lower() for key in result)


def test_the_gate_refuses_a_panel_the_basis_was_not_fitted_on(panel, qfit, basisfit):
    """The Henry Hub level each month's basis was taken against is recovered
    out of the fit's own residuals, so a panel of a different length has no
    reference to recover and would silently be scored against the wrong
    level."""
    with pytest.raises(ValueError, match="fitted on"):
        coverage(panel.iloc[:-3], qfit, basisfit, rng=np.random.default_rng(7))


def test_the_gate_refuses_a_reordered_panel_of_the_same_length(
    panel, qfit, basisfit
):
    """A same-length panel in a different order manufactures a PASS, which is
    the one failure mode a gate must not have.

    Reordering pairs every month with another month's residual, so the
    recovered reference stops being a constant $3.00 and spans -$0.82 to
    +$6.39 -- and the fans, now centred on the wrong Henry Hub, score 0.80
    against the honest 0.72. Nothing calls the gate this way today, which
    makes it latent rather than live, and a latent way to score better is
    still a way to score better."""
    shuffled = panel.sample(frac=1, random_state=7)
    with pytest.raises(ValueError, match="fitted on"):
        coverage(shuffled, qfit, basisfit, rng=np.random.default_rng(7))
    with pytest.raises(ValueError, match="fitted on"):
        sign_accuracy(shuffled, qfit, basisfit)


def test_the_gate_refuses_a_swap_of_two_months_with_the_same_binding_share(
    panel, qfit, basisfit
):
    """The case the fit's own normal equations cannot see, which is why the
    check is not one test but two.

    A least-squares fit leaves `share . residual = 0`, and that identity is
    what catches a reordered panel -- but it is blind to a swap of two months
    that share a binding share, because the dot product is unchanged to the
    last bit. **28 of these 56 months printed no negative day at all** (10 of
    25 before), so the blind spot is half the panel wide and growing, not a
    curiosity. Those months still carry
    different prices and different residuals, so a swap still scores each
    against the other's Henry Hub; the recovered reference stops being
    constant, and that is the check that catches it."""
    zeros = [i for i, s in enumerate(panel["share"]) if s == 0.0]
    assert len(zeros) >= 2
    order = list(range(len(panel)))
    order[zeros[0]], order[zeros[1]] = order[zeros[1]], order[zeros[0]]
    swapped = panel.iloc[order]

    assert float(
        swapped["share"].to_numpy(float) @ basisfit.residuals
    ) == pytest.approx(
        float(panel["share"].to_numpy(float) @ basisfit.residuals), abs=1e-12
    )
    with pytest.raises(ValueError, match="fitted on"):
        coverage(swapped, qfit, basisfit, rng=np.random.default_rng(7))


def test_the_recovered_henry_hub_reference_is_the_one_the_basis_was_fitted_on(gate):
    """Exact arithmetic, not an assumption: basis = price - reference and
    residual = basis - (intercept + slope*share), so price minus the fitted
    value minus the residual IS the reference. If this drifts, every realised
    print is being compared against a fan centred somewhere else."""
    assert gate["hh_reference"] == pytest.approx(HH, abs=1e-9)


def test_the_nominal_band_is_the_default_and_the_threshold_is_below_it(gate):
    """0.70 on a 90% band is a floor against the 16% catastrophe, not a
    calibration test -- it cannot tell a well-calibrated fan from one 30% too
    wide, and the module says so."""
    assert gate["band"] == COVERAGE_BAND
    assert COVERAGE_THRESHOLD < COVERAGE_BAND / 100.0
    assert gate["passes"] is (gate["share"] >= COVERAGE_THRESHOLD)




# --- out of sample, point in time, 2 to 6 months ahead ---------------------
# Everything above this line is IN SAMPLE and says so. The tests below are
# the holdout, and the first of them is the reason this section was rewritten:
# the previous version fitted point-in-time and then fed the fit the nov26
# STEO release's utilisation for the month being forecast, which is near-final
# data nobody had at the origin. Forecasting December from September needs
# SEPTEMBER's forecast of December supply, and
# `test_the_utilisation_is_the_release_the_origin_could_actually_see` is what
# stops that look-ahead being reintroduced by a refactor.
#
# The horizons are 1 to 6 because the traded instrument is a calendar spread,
# so 2-6 months is the range that matters and horizon 1 is the one the old
# version measured alone.


@pytest.fixture(scope="module")
def oos(panel):
    """The shipped configuration: expanding window from the first training
    size the congestion fit accepts, horizons 1-6, seed 7, 8,000 paths, a
    $3.00 Henry Hub -- the same scalar the in-sample gate recovers."""
    return out_of_sample(panel, rng=np.random.default_rng(7), hh_forward=HH)


def test_the_backtest_scores_141_pairs_over_twenty_six_delivery_months(oos):
    """PINNED, counts and all. 141 origin-horizon pairs, 26 origins, six
    horizons, and -- the number that matters for every statistic below -- 26
    distinct delivery months, 2024-07 to 2026-08.

    The 56-month panel offers 42 candidate windows and **16 of them are
    refused**, which is the structural change in this section: the window
    size is no longer what bounds the sample. Every one of the 42 fits with a
    positive slope, and what cuts the sample is the STEO ARCHIVE -- the
    release current at origins 2023-02 through 2024-05 predates `jun24`, the
    first one carrying the Permian breakout, so those origins have no
    point-in-time supply forecast to read at all. No amount of training data
    recovers them; the vintage does not exist.

    On the 25-month panel this read 51 pairs over 11 delivery months with
    nothing refused, and the refusals that did exist at a lower `min_train`
    were negative-slope fits. Both halves of that have changed."""
    assert oos["pairs"] == 141
    assert oos["origins"] == 26
    assert oos["delivery_months"] == 26
    assert oos["horizons"] == [1, 2, 3, 4, 5, 6]
    assert oos["window"] == "2024-07..2026-08"
    assert oos["in_sample"] is False
    assert oos["point_in_time"] is True
    assert [h["n"] for h in oos["per_horizon"]] == [26, 25, 24, 23, 22, 21]
    assert sum(h["n"] for h in oos["per_horizon"]) == 141
    assert len(oos["per_pair"]) == 141
    assert len({row["month"] for row in oos["per_pair"]}) == 26
    assert oos["candidate_windows"] == 42
    assert len(oos["refused_windows"]) == 16
    assert [w["origin"] for w in oos["refused_windows"]][:2] == ["2023-02", "2023-03"]
    assert [w["origin"] for w in oos["refused_windows"]][-1] == "2024-05"
    assert all(
        "predates 'jun24'" in w["reason"] for w in oos["refused_windows"]
    )
    assert oos["paths"] == 8_000


def test_the_utilisation_is_the_release_the_origin_could_actually_see(oos):
    """THE POINT OF THIS CHANGE, and the one assertion a future refactor must
    not be able to satisfy by accident.

    The previous version fitted the coefficients point-in-time and then
    predicted month k+1 using `monthly_panel()`'s utilisation for month k+1 --
    which comes from the nov26 STEO release, i.e. near-final data that did not
    exist at the origin. Here each origin reads the release that was actually
    published by then: `jun24` at the 2024-06 origin through `jul26` at the
    2026-07 one, 26 releases for 26 origins.

    It is not a cosmetic difference. Across the 141 pairs the point-in-time
    utilisation differs from the final vintage by **0.0227 on average and
    0.0745 at worst**, and the worst case is not a rounding error in the
    third decimal: forecasting 2026-08 from the 2026-03 release gives 79.0%
    where the final vintage says 86.4%, which moves the fitted `q` from
    **0.652 to 0.103** -- from a month more likely than not to bind to one
    that essentially cannot.

    Both gaps narrowed on the longer sample (0.0313 / 0.0862 over the 51
    pairs, where the worst pair moved q from 0.919 to 0.025) because the
    archive window now starts at `jun24` and the revisions after it are
    smaller than the breakout revision was."""
    assert oos["vintage"]["mean_abs_diff"] == pytest.approx(0.0227, abs=1e-4)
    assert oos["vintage"]["max_abs_diff"] == pytest.approx(0.0745, abs=1e-4)
    assert oos["vintage"]["final_release"] == "nov26"
    # Not one pair reuses the final vintage's number, which is what makes the
    # input a forecast rather than an outcome.
    assert all(
        row["util"] != row["final_vintage_util"] for row in oos["per_pair"]
    )
    by_origin = {row["origin"]: row["release"] for row in oos["per_pair"]}
    assert by_origin["2024-06"] == "jun24"
    assert by_origin["2025-11"] == "nov25"
    assert by_origin["2026-03"] == "mar26"
    assert by_origin["2026-07"] == "jul26"
    assert "nov26" not in set(by_origin.values())

    worst = max(oos["per_pair"], key=lambda row: abs(row["vintage_diff"]))
    assert (worst["origin"], worst["month"], worst["horizon"]) == (
        "2026-03", "2026-08", 5
    )
    assert worst["util"] == pytest.approx(0.7895, abs=1e-4)
    assert worst["final_vintage_util"] == pytest.approx(0.8640, abs=1e-4)
    assert worst["q"] == pytest.approx(0.1028, abs=1e-4)
    assert worst["final_vintage_q"] == pytest.approx(0.6516, abs=1e-4)


def test_the_model_loses_to_persistence_at_every_horizon_but_the_fourth(oos):
    """THE VERDICT TURNED OVER ON THE LONGER PANEL, and this is the first of
    three tests that carry it.

    The model loses to last month's print repeated at **five of the six
    horizons and pooled**: $2.26 against $1.91 pooled, and $2.28 against
    $1.25 at horizon 1. It wins only at horizon 4, by 7 cents.

    THE MECHANISM IS IN THE PANEL, NOT IN THE MODEL. On the 25 months
    persistence degraded fast with distance -- $1.76, $2.62, $3.54, $4.40,
    $4.46, $3.52 -- which is what the model's near-constant level was beating
    at the long horizons. On 56 months it barely degrades at all: $1.25,
    $1.74, $2.23, $2.33, $2.10, $1.92, because the monthly basis over this
    window is strongly persistent rather than mean-reverting. Lag-1
    autocorrelation is **+0.86** against the +0.69 measured before, and it is
    still +0.38 at lag 5 and +0.32 at lag 6 where it used to be -0.10 and
    -0.02. A series that does not revert is one last month's print forecasts
    well at every horizon, and there is no window left for a flat line to win
    in."""
    per = {h["horizon"]: h for h in oos["per_horizon"]}
    assert per[1]["mae"] == pytest.approx(2.2814, abs=5e-3)
    assert per[1]["persistence_mae"] == pytest.approx(1.2532, abs=1e-4)
    assert per[1]["beats_persistence"] is False
    assert [h for h in range(1, 7) if per[h]["beats_persistence"]] == [4]
    assert per[4]["persistence_mae"] - per[4]["mae"] == pytest.approx(
        0.0712, abs=5e-3
    )
    assert [
        round(per[h]["persistence_mae"], 2) for h in range(1, 7)
    ] == [1.25, 1.74, 2.23, 2.33, 2.10, 1.92]
    assert oos["pooled"]["persistence_mae"] == pytest.approx(1.9131, abs=1e-4)
    assert oos["pooled"]["beats_persistence"] is False


def test_the_model_loses_to_the_seasonal_naive_pooled_and_at_every_horizon(oos):
    """Same calendar month last year, which is the baseline a seasonal story
    has to beat: pooled **$2.26 against $1.86**, and the model loses at all
    six horizons.

    On the 25 months it was $2.34 against $2.78 and the model won pooled and
    at five of six. The baseline got better rather than the model getting
    worse -- $1.86 against $2.78 -- because 56 months give every scored month
    a same-calendar-month predecessor drawn from the same regime, where on 25
    months the lag reached back across the 2024 breakout. A seasonal story
    this model is supposed to carry is told better by the calendar alone."""
    pooled = oos["pooled"]
    assert pooled["seasonal_naive_mae"] == pytest.approx(1.8573, abs=1e-4)
    assert pooled["mae"] == pytest.approx(2.2552, abs=5e-3)
    assert pooled["beats_seasonal_naive"] is False
    per = {h["horizon"]: h for h in oos["per_horizon"]}
    assert [h for h in range(1, 7) if per[h]["beats_seasonal_naive"]] == []
    assert [h["seasonal_naive_mae"] for h in oos["per_horizon"]] == [
        1.9199, 1.9035, 1.8317, 1.8260, 1.8158, 1.8316
    ]
    # Every benchmark is scored on exactly the pairs the model is scored on;
    # a baseline measured on a different subset is not a comparison.
    assert all(h["seasonal_naive_n"] == h["n"] for h in oos["per_horizon"])


def test_the_model_loses_to_the_expanding_mean_at_every_horizon_and_pooled(oos):
    """The weakest baseline in the set -- the mean of every month the model
    trained on, a number with no view at all -- now beats the model at ALL
    SIX horizons and pooled: **$2.19 against $2.26** pooled, and by 5 to 11
    cents at each horizon.

    On the 25 months it won at horizons 3 and 4 only and lost pooled, $2.51
    against $2.34. The baseline barely moved ($2.51 -> $2.19); what moved is
    the model, from $2.34 to $2.26 against a window whose own variation is
    much smaller. Losing to the training mean is the cheapest possible way to
    say a forecast carries no information, and it is now the pooled result
    rather than a two-horizon footnote."""
    per = {h["horizon"]: h for h in oos["per_horizon"]}
    assert per[3]["mae"] == pytest.approx(2.2460, abs=5e-3)
    assert per[3]["expanding_mean_mae"] == pytest.approx(2.1843, abs=1e-4)
    assert per[3]["beats_expanding_mean"] is False
    assert per[4]["mae"] == pytest.approx(2.2554, abs=5e-3)
    assert per[4]["expanding_mean_mae"] == pytest.approx(2.1831, abs=1e-4)
    assert per[4]["beats_expanding_mean"] is False
    assert [h for h in range(1, 7) if per[h]["beats_expanding_mean"]] == []
    assert oos["pooled"]["expanding_mean_mae"] == pytest.approx(2.1927, abs=1e-4)
    assert oos["pooled"]["beats_expanding_mean"] is False


def test_all_four_benchmarks_are_reported_at_every_horizon(oos):
    """Persistence, seasonal naive, expanding mean and the model, per horizon,
    each with its own `n`. The four are the whole content of the measurement:
    a MAE with nothing beside it is unreadable, and three baselines that cost
    nothing to compute are what make it a verdict either way -- which on this
    panel they do, in the other direction. All three beat the model pooled."""
    for row in oos["per_horizon"]:
        for key in (
            "n", "mae", "persistence_mae", "seasonal_naive_mae",
            "expanding_mean_mae", "coverage", "direction_share",
        ):
            assert key in row, key
        assert row["n"] == 27 - row["horizon"]
    assert [round(h["mae"], 2) for h in oos["per_horizon"]] == [
        2.28, 2.35, 2.25, 2.26, 2.21, 2.18
    ]
    # Reported to four decimals, not two, and asserted there: on the 25-month
    # panel horizon 2's seasonal naive was $2.8350, a half-cent tie that
    # printed as $2.84 from the unrounded mean and $2.83 through Python's
    # round(), so pinning the two-decimal form would pin a rounding rule
    # rather than a measurement.
    assert [h["seasonal_naive_mae"] for h in oos["per_horizon"]] == [
        1.9199, 1.9035, 1.8317, 1.8260, 1.8158, 1.8316
    ]
    assert [h["expanding_mean_mae"] for h in oos["per_horizon"]] == [
        2.2172, 2.2300, 2.1843, 2.1831, 2.1701, 2.1619
    ]


def test_there_is_no_longer_an_edge_at_the_long_horizons_to_sit_on(oos):
    """WHERE THE OLD HEADLINE CAME FROM AND WHERE IT WENT.

    The 25-month version of this test pinned the model's margin over
    persistence at **+$2.06 at horizon 5 and +$2.29 at horizon 6** -- the two
    widest, carried on 7 and 6 pairs -- and said so because those are the
    horizons a calendar spread actually trades: the interesting part of the
    measurement and the thinnest part of it at once.

    On 56 months the margin at those horizons is **-$0.11 and -$0.26**: the
    model loses. Only horizon 4 is positive and it is +$0.07. The thinness
    was not the problem; the sign was. Those horizons now carry 22 and 21
    pairs, three times the observations, and with the sample tripled the
    apparent edge went to zero rather than becoming significant."""
    per = {h["horizon"]: h for h in oos["per_horizon"]}
    assert per[5]["n"] == 22
    assert per[6]["n"] == 21
    assert per[5]["persistence_mae"] - per[5]["mae"] == pytest.approx(-0.11, abs=0.01)
    assert per[6]["persistence_mae"] - per[6]["mae"] == pytest.approx(-0.26, abs=0.01)
    margins = {
        h["horizon"]: h["persistence_mae"] - h["mae"] for h in oos["per_horizon"]
    }
    assert sorted(margins, key=margins.get)[-1] == 4
    assert max(margins.values()) == pytest.approx(0.0712, abs=5e-3)
    assert sum(1 for m in margins.values() if m > 0.0) == 1


def test_the_pooled_sample_is_twenty_six_delivery_months_and_not_one_forty_one(oos):
    """The scar this project already has: 108 origin-horizon pairs were once
    treated as 108 independent observations when they were 18 delivery months
    at 6 overlapping horizons, which inflated a t-statistic to -2.06.

    So the pooled block states its effective sample size as **26 delivery
    months**, not 141 pairs, and says the pairs overlap heavily -- 2026-04's
    print is now scored by all six origins that reach it, and missed by all
    six."""
    pooled = oos["pooled"]
    assert pooled["pairs"] == 141
    assert pooled["delivery_months"] == 26
    assert pooled["effective_n"] == 26
    note = pooled["effective_n_note"]
    assert "26" in note and "141" in note
    assert "overlap" in note.lower()
    scored_per_month = pd.Series(
        [row["month"] for row in oos["per_pair"]]
    ).value_counts()
    assert scored_per_month.max() == 6
    assert scored_per_month["2026-04"] == 6


def test_the_pooled_mae_is_well_above_the_unconditional_benchmark(oos):
    """The honest ceiling on how much any of this says, and the model is no
    longer AT it -- it is **43% above** it (55% above the realised mean
    absolute deviation).

    Realised Waha over the 26 scored months has a standard deviation of
    **$1.98**, so a forecast that knew the window's mean and nothing else
    would score about 0.8 x sd = **$1.58** in MAE -- and the mean absolute
    deviation about that mean is **$1.45** on these months. The model's
    **$2.26** is $0.68 worse than the weaker of the two.

    On the 25-month window the three figures were $2.76 / $2.20 / $2.31
    against a model MAE of $2.34, which was "at that level, not beneath it".
    The window these 26 months cover is a calmer one -- the realised sd fell
    by $0.78 -- and the model's error did not fall with it, because a
    near-constant forecast's error is set by its distance from the mean rather
    than by the spread around it."""
    pooled = oos["pooled"]
    assert pooled["realised_sd"] == pytest.approx(1.9769, abs=1e-4)
    assert pooled["unconditional_mae"] == pytest.approx(1.5773, abs=1e-4)
    assert pooled["mean_abs_deviation"] == pytest.approx(1.4549, abs=1e-4)
    assert pooled["mae"] > pooled["unconditional_mae"]
    assert pooled["mae"] / pooled["unconditional_mae"] == pytest.approx(
        1.43, abs=0.02
    )
    assert pooled["beats_unconditional"] is False


# --- the MAE table was the overstatement, and these are the diagnostics that
# --- make it readable ------------------------------------------------------
# For three commits this component published "pooled the model beats all three
# naive benchmarks, $2.34 against $3.23, $2.78 and $2.51" as its out-of-sample
# result. That was arithmetically true on the 25-month panel and materially
# misleading, because the predictions carried no information about the
# outcomes: pooled correlation +0.06, R2 -0.41, RMSE above the realised
# series' own standard deviation, and a predicted level whose spread was a
# sixth of the realised one.
#
# ON THE 56-MONTH PANEL THE MAE TABLE NO LONGER SAYS EVEN THAT. The model is
# beneath all three baselines pooled -- $2.26 against $1.91, $1.86 and $2.19
# -- so the overstatement is not available to make any more. The diagnostics
# below are what said so first, a panel before the MAE table agreed, and they
# are the reason the claim was never shipped as an edge.
#
# Nothing below is a new measurement of the model. Every one of these numbers
# was computable from the `per_pair` rows the whole time and none of them was
# reported, which is exactly how MAE alone came to be the headline. They ship
# in the result permanently so that a future version cannot reclaim an edge by
# reporting the one statistic a near-constant forecast happens to win.


def test_the_prediction_carries_no_information_about_the_outcome(oos):
    """THE FINDING, and the reason this section exists. It survives the
    longer panel; the shape of it changed.

    Pooled correlation between predicted and realised is **+0.1371** on 141
    pairs -- 1.9% of the variance, indistinguishable from zero on 26
    effective observations -- and R2 is **-1.0667**, which is worse than a
    flat line at the realised mean by more than the variance of the series.
    Per horizon the correlation is now POSITIVE at all six (+0.1649, +0.0190,
    +0.1884, +0.3867, +0.3745, +0.1079) where on the 25-month panel it was
    NEGATIVE at four of six (+0.3530, +0.1026, -0.1059, -0.2641, -0.1773,
    -0.0384).

    THAT IS NOT AN IMPROVEMENT TO READ AS ONE. R2 went from -0.41 to -1.07,
    three times worse, while the correlation turned positive: the two move
    independently because R2 is dominated by the $2.09 LEVEL BIAS and the
    correlation is not. A forecast can track the ups and downs slightly and
    still be further from the outcome than a horizontal line, and this one
    does both. Nothing in the MAE table rescues it either -- the model is
    beneath all three baselines there now.

    Pinned as values, not as inequalities. `correlation < 0.5` would have been
    satisfied by every version of this function ever written, and an
    inequality that cannot fail is what let the MAE table stand alone. The one
    inequality here is on the EXPLAINED SHARE, which is the quantity the claim
    is about: under 2% of the variance."""
    pooled = oos["pooled"]
    assert pooled["correlation"] == pytest.approx(0.1371, abs=1e-4)
    assert pooled["correlation"] ** 2 < 0.02
    assert pooled["r2"] == pytest.approx(-1.0667, abs=1e-4)
    assert pooled["r2"] < 0.0
    per = {row["horizon"]: row for row in oos["per_horizon"]}
    assert [per[h]["correlation"] for h in range(1, 7)] == [
        pytest.approx(x, abs=1e-4)
        for x in (0.1649, 0.0190, 0.1884, 0.3867, 0.3745, 0.1079)
    ]
    assert sum(per[h]["correlation"] < 0.0 for h in range(1, 7)) == 0
    # Every horizon's R2 is negative too, so the pooled figure is not one bad
    # horizon dragging five good ones down -- and every one is below -0.96,
    # which the 25-month panel's -0.41 pooled was not.
    assert all(per[h]["r2"] < -0.9 for h in range(1, 7))
    assert [per[h]["r2"] for h in range(1, 7)] == [
        pytest.approx(x, abs=1e-4)
        for x in (-1.0755, -1.2110, -1.0630, -1.0719, -1.0166, -0.9641)
    ]
    # The single horizon where the MAE beats persistence is also the one with
    # the highest correlation, h=4 -- which is the one encouraging thing in
    # this block and is worth exactly nothing: it is 7 cents of margin and
    # 15% of the variance on 23 pairs that are 23 overlapping views of the
    # same months, and h=4's R2 is -1.07 like everything else.
    margins = {h: per[h]["persistence_mae"] - per[h]["mae"] for h in range(1, 7)}
    assert sorted(margins, key=margins.get)[-1] == 4
    assert sorted(range(1, 7), key=lambda h: per[h]["correlation"])[-1] == 4
    assert per[4]["correlation"] ** 2 == pytest.approx(0.15, abs=0.01)
    assert per[4]["r2"] < -1.0


def test_the_rmse_exceeds_the_realised_series_own_standard_deviation(oos):
    """A forecast whose RMSE is larger than the sd of the thing it forecasts
    has negative explanatory power by construction, and this one's is:
    **$2.9052 against $2.0281**, 43% above it where on the 25-month panel it
    was 17% above ($3.2369 against $2.7551).

    This is the same fact as the negative R2 stated in dollars, and it is
    stated in dollars because that is the unit the MAE table is read in.

    THE ASYMMETRY THAT USED TO SOFTEN IT IS GONE. On the 25 months the MAE
    was BELOW the same sd -- $2.34 against $2.76 -- because MAE forgives the
    large errors RMSE does not, and that model's errors were concentrated in
    three deep months. Here the MAE is $2.2552 against a pair-level sd of
    $2.0281 and so is ABOVE it too: the error is a level bias spread over
    every pair rather than a few big misses, and no error measure forgives
    that."""
    pooled = oos["pooled"]
    assert pooled["rmse"] == pytest.approx(2.9052, abs=1e-4)
    assert pooled["mse"] == pytest.approx(8.4401, abs=1e-3)
    assert pooled["sd_realised"] == pytest.approx(2.0281, abs=1e-4)
    assert pooled["rmse"] > pooled["sd_realised"]
    assert pooled["rmse_above_realised_sd"] is True
    assert pooled["mae"] > pooled["sd_realised"]


def test_the_model_loses_to_all_three_baselines_on_rmse_as_well_as_on_mae(oos):
    """THE CONTRADICTION THIS TEST EXISTED TO EXPOSE HAS RESOLVED ITSELF, in
    the direction the diagnostics pointed in.

    On the 25-month panel the model beat the expanding mean on MAE ($2.3374
    against $2.5060) and lost to it on RMSE ($3.2369 against $3.0515, a skill
    score of -6.1%), and that disagreement between two error measures on the
    same pairs was the sharpest available statement that the MAE row was not a
    verdict. On 56 months there is no disagreement left to find: the model
    loses to the expanding mean on both, and to persistence and the seasonal
    naive on both.

    Pooled RMSE **$2.9052** against **$2.8775** expanding mean (skill -1.0%),
    **$2.5007** persistence (-16.2%) and **$2.4406** seasonal naive (-19.0%).
    Per horizon the expanding-mean skill is still negative at five of six and
    positive only at h=1, as it was, but the whole table has shifted down.

    A running mean of the months realised so far is the cheapest forecast in
    this file. Being beaten by it on both error measures is the finding."""
    pooled = oos["pooled"]
    assert pooled["expanding_mean_rmse"] == pytest.approx(2.8775, abs=1e-4)
    assert pooled["rmse"] > pooled["expanding_mean_rmse"]
    assert pooled["beats_expanding_mean_rmse"] is False
    assert pooled["rmse_skill_expanding_mean"] == pytest.approx(-0.0096, abs=1e-4)
    # And it loses on MAE to the same baseline. Two error measures, one
    # verdict -- which is the opposite of what this test used to pin.
    assert pooled["beats_expanding_mean"] is False
    per = {row["horizon"]: row for row in oos["per_horizon"]}
    assert [per[h]["rmse_skill_expanding_mean"] for h in range(1, 7)] == [
        pytest.approx(x, abs=1e-4)
        for x in (0.0158, -0.0201, -0.0036, -0.0159, -0.0181, -0.0176)
    ]
    assert sum(per[h]["rmse_skill_expanding_mean"] < 0.0 for h in range(1, 7)) == 5
    # The other two skill scores are NEGATIVE pooled now -- they were +18.7%
    # and +3.4% -- and they are reported beside the RMSEs they are computed
    # from so a reader is never handed a ratio with no levels under it.
    assert pooled["rmse_skill_persistence"] == pytest.approx(-0.1618, abs=1e-4)
    assert pooled["rmse_skill_seasonal_naive"] == pytest.approx(-0.1904, abs=1e-4)
    assert pooled["persistence_rmse"] == pytest.approx(2.5007, abs=1e-4)
    assert pooled["seasonal_naive_rmse"] == pytest.approx(2.4406, abs=1e-4)
    assert pooled["beats_persistence_rmse"] is False
    assert pooled["beats_seasonal_naive_rmse"] is False


def test_the_predicted_level_is_very_nearly_a_constant(oos):
    """sd(predicted) is **$0.5602** against sd(realised) **$2.0281** -- barely
    a quarter -- and at horizon 6 it is **$0.2305**, where the 21 predictions
    span +$1.703 to +$2.559. The model barely moves, and it moves LESS than it
    did: $1.2504 against $2.7551 was 45% of the realised spread on the
    25-month panel, and $0.5602 against $2.0281 is 28% of it here.

    This is the mechanism behind every number above. A forecast that is almost
    a constant cannot correlate with anything, which is the +0.14; it cannot
    reach the deep months, which is the -1.07 R2 and the RMSE above the
    series' own sd; and it cannot beat benchmarks that track a persistent
    series, which is why the MAE table turned over too. The near-constancy is
    the one thing every panel of this backtest has agreed on."""
    pooled = oos["pooled"]
    assert pooled["sd_predicted"] == pytest.approx(0.5602, abs=1e-4)
    assert pooled["sd_realised"] == pytest.approx(2.0281, abs=1e-4)
    assert pooled["sd_predicted"] < 0.5 * pooled["sd_realised"]
    per = {row["horizon"]: row for row in oos["per_horizon"]}
    assert per[6]["sd_predicted"] == pytest.approx(0.2305, abs=1e-4)
    assert [per[h]["sd_predicted"] for h in range(1, 7)] == [
        pytest.approx(x, abs=1e-4)
        for x in (0.8947, 0.7695, 0.4197, 0.3082, 0.1727, 0.2305)
    ]
    # Every horizon's predicted spread is under its realised one, and all six
    # are now under half rather than five of the six.
    assert all(per[h]["sd_predicted"] < per[h]["sd_realised"] for h in range(1, 7))
    assert all(
        per[h]["sd_predicted"] < 0.5 * per[h]["sd_realised"] for h in range(1, 7)
    )
    at_six = [row for row in oos["per_pair"] if row["horizon"] == 6]
    assert min(row["predicted_price"] for row in at_six) == pytest.approx(1.703, abs=1e-3)
    assert max(row["predicted_price"] for row in at_six) == pytest.approx(2.559, abs=1e-3)


def test_the_model_is_beaten_by_a_flat_line_at_its_own_mean_prediction(oos):
    """The explanation, measured rather than argued -- and on this panel the
    flat line no longer beats the benchmarks either, which is a sharper
    result than the one this test used to carry.

    Replace the model with a SINGLE CONSTANT equal to its own mean prediction,
    +$2.1844, and score that constant on the same 141 pairs: MAE **$2.1743**,
    which is BETTER than the model's $2.2552. The constant has no inputs, no
    fit and no correlation with anything, and the whole apparatus does not
    improve on it.

    WHAT CHANGED, AND IT IS THE BENCHMARK RATHER THAN THE MODEL. On the 25
    months the flat line beat all three naive rules as well, because Waha's
    basis mean-reverted there -- lag-1 autocorrelation +0.69, -0.10 at lag 5
    and -0.02 at lag 6 -- so persistence decayed from $1.76 at h=1 to $4.46 at
    h=5 while a flat line does not decay at all. Over 56 months the series is
    strongly PERSISTENT instead: lag-1 +0.86, lag-5 +0.38, lag-6 +0.32, and
    persistence runs $1.25 to $2.33 across the horizons without decaying. So
    the flat line now loses to persistence ($2.17 against $1.91) and to the
    seasonal naive ($1.86), and beats only the expanding mean and the model.

    The model being beaten by its own mean is the part that did not change."""
    pooled = oos["pooled"]
    assert pooled["flat_line_mae"] == pytest.approx(2.1743, abs=1e-4)
    assert pooled["flat_line_beats_model"] is True
    assert pooled["flat_line_mae"] < pooled["mae"]
    assert pooled["flat_line_mae"] < pooled["expanding_mean_mae"]
    # And the two the flat line no longer beats, pinned so the mechanism is
    # not quoted from the old panel: a flat line only wins where the
    # benchmark decays with horizon, and these do not.
    assert pooled["flat_line_mae"] > pooled["persistence_mae"]
    assert pooled["flat_line_mae"] > pooled["seasonal_naive_mae"]
    # Recomputable from the rows in front of the reader, which is the house
    # rule for every headline in this file.
    rows = oos["per_pair"]
    constant = np.mean([row["predicted_price"] for row in rows])
    assert constant == pytest.approx(2.1844, abs=1e-4)
    by_hand = np.mean(
        [abs(constant - row["realised_price"]) for row in rows]
    )
    assert pooled["flat_line_mae"] == pytest.approx(by_hand, abs=1e-4)
    # Persistence NOT decaying with horizon is the other half of the
    # mechanism, and it is the half that reversed.
    per = {row["horizon"]: row for row in oos["per_horizon"]}
    assert per[1]["persistence_mae"] == pytest.approx(1.2532, abs=1e-4)
    assert per[5]["persistence_mae"] == pytest.approx(2.0974, abs=1e-4)
    assert max(
        per[h]["persistence_mae"] for h in range(1, 7)
    ) == pytest.approx(2.3266, abs=1e-4)


def test_the_model_priced_every_horizon_above_what_printed(oos):
    """A bias of **$2.0866**, half again the $1.3846 it was: the model
    averages **+$2.1844** where these months averaged **+$0.0978**. Signed
    `predicted - realised`, so a positive figure means the model priced the
    month ABOVE the print -- which is also what all 49 coverage misses are.

    The bias is positive at every horizon, $1.96 to $2.20, so it is a level
    error rather than one stretch of the panel -- and it is now a TIGHTER
    band of biases than the 25-month panel's $0.97-$1.80, around a larger
    centre. The model does not price one stretch of history too high; it
    prices everything too high by two dollars, which is also the whole of its
    MAE: the median absolute error is $2.035 against a bias of $2.0866."""
    pooled = oos["pooled"]
    assert pooled["bias_me"] == pytest.approx(2.0866, abs=1e-4)
    assert pooled["mean_predicted"] == pytest.approx(2.1844, abs=1e-4)
    assert pooled["mean_realised"] == pytest.approx(0.0978, abs=1e-4)
    assert pooled["bias_me"] == pytest.approx(
        pooled["mean_predicted"] - pooled["mean_realised"], abs=1e-4
    )
    assert pooled["medae"] == pytest.approx(2.0350, abs=1e-4)
    per = {row["horizon"]: row for row in oos["per_horizon"]}
    assert all(per[h]["bias_me"] > 1.9 for h in range(1, 7))
    assert [per[h]["bias_me"] for h in range(1, 7)] == [
        pytest.approx(x, abs=1e-4)
        for x in (1.9578, 2.0526, 2.0877, 2.1958, 2.1497, 2.0995)
    ]
    # The same direction the coverage misses point in: all 49 are the model
    # pricing a month above what printed.
    assert len(oos["misses"]) == 49


def test_removing_the_bias_does_not_rescue_it(oos):
    """The obvious repair, measured three ways, and none of them produces a
    model worth having -- for a reason that is structural rather than a close
    scoreboard.

    **A debias is a location shift, so it cannot change the correlation at
    all.** The hindsight debias carries exactly the raw model's +0.1371 and
    exactly its $0.5602 sd(predicted). R2 improves, because the bias was a
    pure level error, and stays NEGATIVE in all three variants: **-0.0006**
    with hindsight, **-0.0205** expanding, **-0.2735** point-in-time. There
    is no debias that puts information into a near-constant forecast, and
    -0.0006 is the sharpest form of that statement available: with the level
    error removed, the model is a flat line at the realised mean to within
    six parts in ten thousand and no better.

    WHAT CHANGED, AND IT IS A FIGURE THIS TEST USED TO PIN THE OTHER WAY

    On the 25-month panel the two debiases a forecaster could actually have
    run were WORSE than simply running the expanding mean on MAE -- $2.62 and
    $3.41 against $2.51 -- and that was the comparison this test said
    mattered. On 56 months all three variants beat the expanding mean on MAE:
    **$1.5814 hindsight, $1.5753 expanding, $1.7815 point-in-time against
    $2.1927**. The expanding variant even edges the hindsight one, which is
    noise rather than a finding (6 fewer pairs and 6 hundredths).

    So the honest statement is now narrower and it is the one that was always
    load-bearing: a debias improves the ERROR a lot, because the error was
    almost entirely a level, and cannot improve the INFORMATION at all,
    because a location shift leaves the correlation untouched. A forecast
    scoring $1.58 MAE with an R2 of -0.0006 is a constant, not a model.

    `debias["note"]` used to quote the 25-month panel's $2.5060 / $3.0515
    expanding-mean figures and to assert that "the two implementable
    variants are worse than just running the expanding mean", a sentence
    that contradicted the two figures printed inside it. The benchmark is
    passed into the note now and the comparison is computed, so this test
    pins that the note agrees with the block it sits in rather than pinning
    a direction."""
    pooled = oos["pooled"]
    debias = pooled["debias"]
    assert debias["bias_removed"] == pytest.approx(2.0866, abs=1e-4)
    assert debias["min_history"] == 5
    assert debias["in_sample"]["n"] == 141
    assert debias["in_sample"]["mae"] == pytest.approx(1.5814, abs=1e-4)
    assert debias["in_sample"]["rmse"] == pytest.approx(2.0215, abs=1e-4)
    assert debias["expanding"]["n"] == 136
    assert debias["expanding"]["mae"] == pytest.approx(1.5753, abs=1e-4)
    assert debias["expanding"]["rmse"] == pytest.approx(2.0733, abs=1e-4)
    assert debias["point_in_time"]["n"] == 135
    assert debias["point_in_time"]["mae"] == pytest.approx(1.7815, abs=1e-4)
    assert debias["point_in_time"]["rmse"] == pytest.approx(2.3162, abs=1e-4)
    # THE STRUCTURAL POINT: a location shift leaves the correlation alone, so
    # the hindsight debias is the same model with the same +0.14.
    assert debias["in_sample"]["correlation"] == pytest.approx(
        pooled["correlation"], abs=1e-4
    )
    # And no variant reaches a positive R2.
    assert debias["in_sample"]["r2"] == pytest.approx(-0.0006, abs=1e-4)
    assert debias["expanding"]["r2"] == pytest.approx(-0.0205, abs=1e-4)
    assert debias["point_in_time"]["r2"] == pytest.approx(-0.2735, abs=1e-4)
    assert debias["r2_stays_negative"] is True
    # ALL THREE variants now beat the expanding mean on MAE, where only the
    # hindsight one did before. The exclusion of the first two is therefore
    # entirely on what they are -- corrections built from errors that had not
    # resolved at the origin -- and not on where they scored.
    assert debias["in_sample"]["mae"] < pooled["expanding_mean_mae"]
    assert debias["in_sample"]["rmse"] < pooled["expanding_mean_rmse"]
    assert debias["expanding"]["mae"] < pooled["expanding_mean_mae"]
    assert debias["point_in_time"]["mae"] < pooled["expanding_mean_mae"]
    assert debias["in_sample"]["uses_unresolved_errors"] is True
    assert debias["expanding"]["uses_unresolved_errors"] is True
    assert debias["point_in_time"]["uses_unresolved_errors"] is False
    # The more honest the debias the worse it still scores, which is the
    # direction a correction with real information in it would not go.
    assert debias["point_in_time"]["mae"] > debias["expanding"]["mae"]
    # The note has to carry the correction that was NOT in the brief.
    note = debias["note"]
    assert "LOCATION SHIFT" in note.upper()
    # And it has to state the comparison against the expanding mean from the
    # figures rather than asserting a direction for it. All three variants
    # beat $2.1927 here; two of three lost to $2.5060 before, and the
    # sentence that said so outlived the measurement.
    assert f"{debias['in_sample']['mae']:.4f} BEATS" in note
    assert f"{pooled['expanding_mean_mae']:.4f}" in note
    assert f"{debias['expanding']['mae']:.4f}" in note
    assert f"{debias['point_in_time']['mae']:.4f}" in note
    assert "2.5060" not in note and "3.0515" not in note


def test_every_diagnostic_ships_per_horizon_and_pooled(oos):
    """MAE alone is what allowed the overstatement, so these ship ALONGSIDE it
    permanently and at every level the MAE is reported at.

    A reader who reaches the per-horizon table and not the pooled block, or
    the pooled block and not the table, has to be handed the correlation
    either way."""
    keys = (
        "mae", "correlation", "r2", "rmse", "mse", "bias_me", "medae",
        "sd_predicted", "sd_realised", "mean_predicted", "mean_realised",
        "persistence_rmse", "seasonal_naive_rmse", "expanding_mean_rmse",
        "rmse_skill_persistence", "rmse_skill_seasonal_naive",
        "rmse_skill_expanding_mean", "beats_persistence_rmse",
        "beats_seasonal_naive_rmse", "beats_expanding_mean_rmse",
        "rmse_above_realised_sd",
    )
    for row in oos["per_horizon"]:
        for key in keys:
            assert key in row, (row["horizon"], key)
    for key in keys:
        assert key in oos["pooled"], key
    # And the headline note states the correlation. A consumer who reads one
    # string out of this block reads that one.
    note = oos["note"]
    assert "+0.14" in note
    assert "-1.07" in note or "R2" in note
    assert "no demonstrated forecasting skill" in note.lower()
    skill = oos["pooled"]["skill_note"]
    assert "near-constant" in skill.lower()
    assert "+0.14" in skill


def test_coverage_is_reported_per_horizon_and_pooled(oos):
    """17/26, 15/25, 14/24, 14/23, 16/22, 16/21 -- **92 of 141 pooled, 0.65**
    against the 0.70 bar the in-sample gate clears at 50/56 = 0.89. It was
    35/51 = 0.69 against an in-sample 0.72, so the holdout coverage fell
    slightly while the in-sample figure rose by 17 points: the gap between
    the two is now 24 points rather than 3, which is the clearest measure in
    the component of what in-sample buys.

    Pinned as counts: a `share < threshold` assertion was satisfied for two
    commits in this component while three places published a figure the
    construction does not make."""
    assert [h["inside"] for h in oos["per_horizon"]] == [17, 15, 14, 14, 16, 16]
    assert [round(h["coverage"], 2) for h in oos["per_horizon"]] == [
        0.65, 0.60, 0.58, 0.61, 0.73, 0.76
    ]
    assert oos["pooled"]["inside"] == 92
    assert oos["pooled"]["coverage"] == pytest.approx(92 / 141, abs=1e-4)
    assert oos["pooled"]["passes"] is False
    assert oos["band"] == COVERAGE_BAND
    assert oos["threshold"] == COVERAGE_THRESHOLD


def test_the_direction_call_is_a_coin_at_every_horizon(oos):
    """0.42, 0.56, 0.46, 0.48, 0.45, 0.57 against last month's print, and
    **69 of 141 = 0.49 pooled**: a coin, with no gradient in it.

    THE GRADIENT WENT WITH THE SAMPLE. On the 25-month panel this read 0.45,
    0.60, 0.56, 0.62, 0.71, 0.83 and the rise with horizon looked like the
    MAE table's -- both of them resting on the same 6 and 7 observations at
    the end, where one month either way moved the share by 14 to 17 points.
    With 21 and 22 observations at those horizons the rise is gone and the
    pooled figure is under a half. Three tests in this section measured the
    same thin tail and all three of them have now reverted to nothing, which
    is what a thin tail does."""
    assert [h["direction_correct"] for h in oos["per_horizon"]] == [
        11, 14, 11, 11, 10, 12
    ]
    assert [round(h["direction_share"], 2) for h in oos["per_horizon"]] == [
        0.42, 0.56, 0.46, 0.48, 0.45, 0.57
    ]
    assert oos["pooled"]["direction_correct"] == 69
    assert oos["pooled"]["direction_share"] == pytest.approx(0.4894, abs=1e-4)
    # No horizon reaches 0.60, where three of six did before.
    assert max(h["direction_share"] for h in oos["per_horizon"]) < 0.60


def test_a_lower_min_train_refuses_the_archive_windows_and_buys_no_pairs(panel, oos):
    """`refused_windows` still works and the finding it carries HAS CHANGED
    COMPLETELY.

    It used to be a fit refusal: at 10, 11, 12 and 13 months of training the
    fitted utilisation slope came out NEGATIVE and `congestion.fit`'s own
    sign guard raised rather than serving a curve where congestion falls as
    the pipes fill. On the 56-month panel that refusal never fires at any
    window size, so what `refused_windows` carries is the STEO ARCHIVE
    refusal instead: at `min_train=10` there are 20 of them, origins 2022-10
    through 2024-05, each because the release current at that origin predates
    `jun24` and there is no point-in-time supply forecast to read.

    Asking for origins from 10 months still returns the IDENTICAL 141 pairs,
    because those windows are refused before a path is drawn -- and because
    every fan starts from the same generator state, so a refusal cannot shift
    the draws of anything after it. That is the property this test is for,
    and it is the one thing here that did not change."""
    low = out_of_sample(
        panel, min_train=10, rng=np.random.default_rng(7), hh_forward=HH
    )
    assert [w["train_months"] for w in low["refused_windows"]] == list(range(10, 30))
    assert [w["origin"] for w in low["refused_windows"]][0] == "2022-10"
    assert [w["origin"] for w in low["refused_windows"]][-1] == "2024-05"
    for window in low["refused_windows"]:
        assert "predates 'jun24'" in window["reason"]
        assert "congestion falling" not in window["reason"]
    assert low["candidate_windows"] == 46
    assert low["pairs"] == oos["pairs"] == 141
    assert low["per_pair"] == oos["per_pair"]


def test_min_train_is_a_shipped_floor_and_the_steo_archive_is_the_real_bound(
    panel, oos
):
    """Why the window starts where it does, which is what a reader of "26
    origins out of 56 months" will ask -- and the answer is no longer
    `min_train`.

    On the 25-month panel 14 was FORCED: 12 and 13 months produced no curve
    at all, because the fitted slope came out negative and the sign guard
    refused it. On 56 months every window from 10 up fits with a positive
    slope -- 10: +8.09, 11: +5.12, 12: +24.88, 13: +35.67 -- because the panel
    starts in 2022 when utilisation ran near 59%, so the earliest windows
    span a real range of utilisation instead of one level.

    So 14 is now a FLOOR THIS MODULE SHIPS rather than a measurement, and
    what actually bounds the scored sample is the STEO archive: `jun24` is
    the first release carrying the Permian breakout, so every origin before
    2024-06 is refused however much training data precedes it. 16 windows go
    that way at the shipped `min_train` and 20 at `min_train=10`, and the
    first scored origin is 2024-06 either way."""
    assert oos["min_train"] == 14
    note = oos["min_train_note"]
    # The note states what is binding at run time, which is the archive.
    assert "jun24" in note
    assert "STEO archive" in note
    assert "NOT the binding constraint" in note
    # The negative-slope refusal does not fire anywhere, so there is nothing
    # left for `min_train` to be forced by.
    for size in (10, 11, 12, 13, 14):
        assert fit(panel.iloc[:size]).slope > 0.0
    assert fit(panel.iloc[:10]).slope == pytest.approx(8.085, abs=0.01)
    assert fit(panel.iloc[:13]).slope == pytest.approx(35.672, abs=0.01)
    # And the refusal that DOES fire is the archive one, at the origin the
    # shipped sweep starts from.
    assert len(oos["refused_windows"]) == 16
    assert oos["refused_windows"][0]["train_months"] == 14
    assert "predates 'jun24'" in oos["refused_windows"][0]["reason"]


def test_the_fitted_curve_is_not_one_model_across_the_origins(oos):
    """The 26 origins are 26 different curves, which bounds how much any of
    the above is a measurement of ONE model.

    The utilisation slope runs **23.85 at the first origin, 23.36 at its
    lowest (the 2025-08 origin), 45.29 at its highest (2026-05) and 41.04 at
    the last**, a **1.9x swing** -- much tighter than the 4.7x the 25-month
    panel gave (19.55 to 92.12 to 44.93), because each window here is more
    than twice as long and one month weighs less.

    The summer coefficient is still the unstable one, and it still changes
    SIGN across the origins: **-0.59 at the first, +0.86 at the 2025-06
    origin, -1.39 at the last**, and it is POSITIVE at 18 of the 26 -- summer
    making binding more likely, the reverse of the mechanism the term exists
    for. That is a worse reading than the old panel's single positive origin,
    and it is the term the in-sample gate declines to certify two sections up.

    Five of the 49 misses belong to the first origin, as five of sixteen did
    before."""
    fits = {window["train_months"]: window for window in oos["window_fits"]}
    assert sorted(fits) == list(range(30, 56))
    assert fits[30]["slope"] == pytest.approx(23.85, abs=0.01)
    assert fits[44]["slope"] == pytest.approx(23.36, abs=0.01)
    assert fits[53]["slope"] == pytest.approx(45.29, abs=0.01)
    assert fits[55]["slope"] == pytest.approx(41.04, abs=0.01)
    assert fits[30]["summer_coef"] == pytest.approx(-0.586, abs=0.01)
    assert fits[42]["summer_coef"] == pytest.approx(0.856, abs=0.01)
    assert fits[55]["summer_coef"] == pytest.approx(-1.387, abs=0.01)
    assert sum(1 for w in oos["window_fits"] if w["summer_coef"] > 0.0) == 18
    assert oos["slope_swing"] == pytest.approx(1.94, abs=0.01)
    assert len([m for m in oos["misses"] if m.startswith("2024-06+")]) == 5


def test_every_miss_is_the_model_pricing_a_month_above_what_printed(oos):
    """The 49 misses are one direction of error and NO LONGER one stretch of
    the panel, which is the half of this that changed.

    Every one of them has the model above the print -- that is the $2.09 bias
    two tests up, and it is unanimous over 49 misses where it was unanimous
    over 16. But they now come from **18 of the 26 origins** rather than the
    five earliest, and they land in 14 different delivery months rather than
    three. A level error that misses a third of the sample from most of the
    origins is not a stretch of history the model got wrong; it is the model.

    **2026-04 is missed by all six origins that forecast it**, at every
    horizon from 1 to 6, and those six are the six largest absolute errors in
    the whole set ($7.40 to $7.96). Even one month out, on 51 months of
    training, the whole 90% band sat above -$3.49 against a realised -$5.71."""
    misses = [row for row in oos["per_pair"] if not row["inside"]]
    assert len(misses) == 49
    assert all(row["predicted_price"] > row["realised_price"] for row in misses)
    assert len({row["origin"] for row in misses}) == 18
    assert sorted({row["origin"] for row in misses})[0] == "2024-06"
    assert sorted({row["origin"] for row in misses})[-1] == "2026-03"
    assert len({row["month"] for row in misses}) == 14
    april = [row for row in oos["per_pair"] if row["month"] == "2026-04"]
    assert len(april) == 6
    assert not any(row["inside"] for row in april)
    one_month_out = next(row for row in april if row["horizon"] == 1)
    assert one_month_out["train_months"] == 51
    assert one_month_out["p_low"] == pytest.approx(-3.49, abs=0.05)
    assert one_month_out["realised_price"] == pytest.approx(-5.7112, abs=1e-4)
    # The six views of 2026-04 are the six worst errors in the set, which is
    # what "26 effective observations, not 141" means in practice.
    worst_six = sorted(
        oos["per_pair"], key=lambda row: -row["abs_error"]
    )[:6]
    assert {row["month"] for row in worst_six} == {"2026-04"}


def test_the_training_utilisation_is_still_the_current_vintage(oos):
    """The residual optimism that remains, stated in the result rather than
    only in the README.

    The INPUT to each forecast is now point-in-time. The TRAINING panel is
    not: `congestion.fit` and `price.fit_basis` see `monthly_panel()`'s
    utilisation for the months before the origin, which is the nov26
    release's estimate of that history rather than what was on the screen at
    the time. It is an estimate of the past and not a forecast of the future,
    so it is a far smaller leak than the one this change removed -- and it is
    a leak."""
    note = oos["note"]
    assert "training" in note.lower()
    assert "nov26" in note
    assert oos["vintage"]["training_release"] == "nov26"
    assert oos["vintage"]["training_is_point_in_time"] is False


def test_the_verdicts_do_not_move_across_seeds_but_one_coverage_count_does(
    panel, oos
):
    """What this construction measures and what one draw of it gave, kept
    apart, because the previous version published a figure as seed-stable
    that was not -- and on the longer panel ONE COUNT is no longer stable
    either, so the claim is narrowed rather than repeated.

    At seeds 1, 2, 3, 7, 11 and 42 every coverage count is identical except
    at horizon 5, which is 16 at seeds 2, 3 and 7 and 15 at 1, 11 and 42; the
    direction count moves at the same horizon, 11 against 10. Every other
    horizon holds. The MAEs are not stable to the cent: the pooled figure
    runs **$2.2238 to $2.2587** over those seeds, rounding to $2.22 through
    $2.26, and horizon 1 runs $2.26 to $2.28.

    That is a consequence of the common random numbers rather than a defect
    in them: sharing one stream across all 141 pairs removes the noise BETWEEN
    pairs, which is what makes the per-horizon comparison clean, and leaves a
    common component in the level that more paths shrink and more seeds do
    not. So the MAEs are quoted to two decimals, asserted to the $0.018 that
    spread actually spans, and never used to rank two things a cent apart.
    The spread widened from the 25-month panel's $0.010, which is the
    direction more pairs on one shared stream moves it.

    THE VERDICTS DO NOT MOVE, and on this panel all four of them are
    negative: the model is beneath persistence, the seasonal naive, the
    expanding mean and an unconditional forecast at every one of the six
    seeds. That is the part that is quoted."""
    for seed in (1, 2, 42):
        other = out_of_sample(
            panel, rng=np.random.default_rng(seed), hh_forward=HH
        )
        assert [h["inside"] for h in other["per_horizon"]][:4] == [17, 15, 14, 14]
        assert other["per_horizon"][4]["inside"] in (15, 16)
        assert other["per_horizon"][5]["inside"] == 16
        assert [h["direction_correct"] for h in other["per_horizon"]][:4] == [
            11, 14, 11, 11
        ]
        assert other["per_horizon"][4]["direction_correct"] in (10, 11)
        assert other["per_horizon"][5]["direction_correct"] == 12
        assert other["pooled"]["mae"] == pytest.approx(2.2413, abs=0.018)
        # The verdicts do not turn over, which is the part that is quoted.
        assert other["pooled"]["beats_persistence"] is False
        assert other["pooled"]["beats_seasonal_naive"] is False
        assert other["pooled"]["beats_expanding_mean"] is False
        assert other["pooled"]["beats_unconditional"] is False
        # The three baselines take no draws at all.
        assert other["pooled"]["persistence_mae"] == oos["pooled"]["persistence_mae"]
        assert other["pooled"]["seasonal_naive_mae"] == (
            oos["pooled"]["seasonal_naive_mae"]
        )
        assert other["pooled"]["expanding_mean_mae"] == (
            oos["pooled"]["expanding_mean_mae"]
        )


def test_every_pair_is_drawn_from_the_same_generator_state(panel):
    """Common random numbers, as in `publish.scenario_frame`. Two pairs differ
    by their utilisation, their fit and their print count -- never by stream
    position -- so a difference between two horizons is signal and not part
    sampling error. The observable consequence: the pairs come out identical
    whichever order they are generated in, which is what makes a refused
    window harmless to everything after it."""
    first = out_of_sample(
        panel, rng=np.random.default_rng(7), paths=2_000, hh_forward=HH
    )
    second = out_of_sample(
        panel, rng=np.random.default_rng(7), paths=2_000, hh_forward=HH
    )
    assert first["per_pair"] == second["per_pair"]
    # Two origins that forecast the same delivery month at the same print
    # count and (nearly) the same utilisation draw the same residual stream,
    # so their bands differ only by the fit.
    one_horizon = out_of_sample(
        panel, rng=np.random.default_rng(7), paths=2_000, horizons=[1],
        hh_forward=HH,
    )
    assert len(one_horizon["per_pair"]) == 26
    assert one_horizon["per_pair"] == [
        row for row in first["per_pair"] if row["horizon"] == 1
    ]


def test_a_per_month_henry_hub_forward_is_refused_rather_than_broadcast(panel):
    """Each origin re-fits the basis on its own training months, so a
    per-month reference would have to be sliced the way the panel is.
    Broadcasting one month's value across a 14-month training window would
    centre every fitted basis on a Henry Hub that never printed."""
    with pytest.raises(ValueError, match="scalar"):
        out_of_sample(
            panel,
            rng=np.random.default_rng(7),
            paths=100,
            hh_forward=np.full(len(panel), HH),
        )


def test_an_origin_outside_the_panel_is_refused(panel):
    with pytest.raises(ValueError, match="origin"):
        out_of_sample(
            panel, min_train=len(panel), rng=np.random.default_rng(7), paths=100
        )


def test_a_horizon_of_zero_or_less_is_refused(panel):
    """Horizon 0 would score a month the training window already contains,
    which is the in-sample gate wearing the holdout's name."""
    with pytest.raises(ValueError, match="horizon"):
        out_of_sample(
            panel, horizons=[0, 1], rng=np.random.default_rng(7), paths=100
        )


# --------------------------------------------------------------------------
# Band coverage -- the acceptance test the consumer actually named
# --------------------------------------------------------------------------


def test_every_band_miss_is_the_realised_price_falling_below(oos):
    """THE DIAGNOSIS, and it is not a width problem.

    Fifty of 141 pairs miss the 90% band. All fifty miss because the
    realised monthly average came in BELOW the band; not one came in above.
    A band that is too narrow misses on both sides. A band that misses only
    downwards is mis-CENTRED, and the model's +$2.09 pooled bias is where
    it is mis-centred by."""
    rows = oos["per_pair"]
    above = [r for r in rows if r["realised_price"] > r["p_high"]]
    below = [r for r in rows if r["realised_price"] < r["p_low"]]
    assert len(below) > 40
    assert above == []


def test_widening_the_band_is_the_wrong_repair(oos):
    """Keeping the midpoint where it is, reaching 90% coverage needs a band
    about $10.70 wide against the $7.80 it already is -- on a series whose
    own standard deviation is $2.03. A five-sd interval that still misses
    one month in ten is not an interval anybody can trade against."""
    import numpy as np

    rows = oos["per_pair"]
    width = np.array([r["p_high"] - r["p_low"] for r in rows])
    mid = np.array([(r["p_high"] + r["p_low"]) / 2 for r in rows])
    realised = np.array([r["realised_price"] for r in rows])
    needed = float(np.percentile(np.abs(realised - mid) * 2, 90))
    assert needed > width.mean() + 2.0
    assert needed / oos["pooled"]["sd_realised"] > 4.0


def test_a_point_in_time_debias_fixes_the_band_without_widening_it(oos):
    """And this is the repair that follows from the diagnosis.

    Correcting each origin by the mean error of the forecasts that had
    ALREADY RESOLVED by then -- the same information set `persistence_price`
    uses, no look-ahead -- takes band coverage from 0.645 to about 0.86,
    with the band exactly as wide as before.

    This does NOT make the model skilful. It is the right repair for a
    DIFFERENT question -- whether the published band contains the outcome --
    and that is the question a consumer who brings their own directional
    view actually asks.

    A detail worth keeping straight. A CONSTANT shift cannot change the
    correlation, and the `in_sample` variant demonstrates it exactly: its
    correlation equals the pooled figure to the last digit. The
    point-in-time variant's shift is not constant -- it is re-estimated at
    every origin -- so it CAN move the correlation, and it moves it the
    wrong way, from +0.13 to -0.13. Coverage up, directional content down.
    Both are reported because a reader choosing to apply this needs both."""
    debias = oos["pooled"]["debias"]
    raw = sum(r["inside"] for r in oos["per_pair"]) / len(oos["per_pair"])
    pit = debias["point_in_time"]["band_coverage"]
    assert raw == pytest.approx(0.645, abs=0.03)
    assert pit > 0.85
    assert pit - raw > 0.20

    # A constant shift provably cannot change the correlation.
    assert debias["in_sample"]["correlation"] == pytest.approx(
        oos["pooled"]["correlation"], abs=1e-9
    )
    # A per-origin shift can, and here it costs the model its sign.
    assert debias["point_in_time"]["correlation"] < 0.0
