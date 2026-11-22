"""Tests for the gate: coverage of the fan, and direction against persistence.

This is the file that decides whether the component may call itself validated,
so the tests here are written to be capable of failing, and four of them pin
findings that are not flattering.

`test_a_fan_narrowed_to_the_first_attempts_width_fails_the_gate` is the one
that makes the rest mean anything. A coverage function that returned 1.0
unconditionally would pass every other assertion in this file; that test
narrows the fan to the $1.30 p05-p95 the first attempt quoted and demands the
gate report the collapse. It scores 8/25 = 0.32, and the assertion PINS that
number rather than merely checking it is under the threshold -- the loose
version was satisfied for two commits while three places published 13/25.

`test_coverage_cannot_tell_the_seasoned_curve_from_the_seasonless_one` pins
the opposite finding, and it is the important one. The seasonless `q` — the
documented error that predicted -$2.41 where +$1.97 realised — scores
**higher** coverage than the shipped curve, 21/25 against 18/25, because a
vague model covers more. Coverage is a calibration floor and nothing else;
the evidence for the season term is in the fit and in the direction call, not
here, and this test exists so nobody reads the gate as having validated it.

Everything here is IN SAMPLE. The 25 months scored are the 25 months the
curve and the basis line were fitted on, and the residual each month realised
is one of the 25 atoms the fan resamples -- which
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
from congestion import fit, monthly_panel
from price import fit_basis, simulate

#: The scalar Henry Hub the panel's basis is taken against, as in
#: `test_price.py`. The gate recovers it back out of the fit so that the
#: simulated fan and the realised print are on the same scale; a test below
#: pins that the recovery is exact.
HH = 3.00


@pytest.fixture(scope="module")
def panel():
    return monthly_panel()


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
    independently. That failure is what this gate exists to catch."""
    assert gate["months"] == 25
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
    """44.4% negative days at 73.4% utilisation, where the fitted q says
    8.4%. (The plan quotes 0.5%; that figure reproduces for neither season on
    this panel -- 8.4% off-summer, 0.02% summer -- and the measured one is in
    the row.) It is not understood, and a gate that hides it is worse than
    one that fails."""
    assert any(r["month"] == "2024-11" for r in gate["per_month"])


def test_a_pooled_statistic_records_its_effective_sample_size(panel, qfit, basisfit):
    """108 origin-horizon pairs are 18 delivery months at 6 overlapping
    horizons. Treating them as independent inflated a t-statistic to -2.06
    when no horizon reached significance on its own."""
    s = sign_accuracy(panel, qfit, basisfit)
    assert s["n"] <= 25


def test_the_gate_passes_by_half_a_month(gate):
    """18 of 25 at seed 7 and the default 20,000 paths: 0.72 against a 0.70
    bar, which is 17.5 months. The margin is pinned because it is half a
    month wide and the next person needs to see that before quoting the
    share. It is seed-sensitive at that margin -- 18 at seeds 7, 2 and 3; 19
    at 1 and 11 -- and path-sensitive below about 10,000 paths, where two
    knife-edge months (2025-01 and 2025-08, each missing by cents) can land
    the other way."""
    assert gate["inside"] == 18
    assert gate["share"] == pytest.approx(0.72, abs=1e-9)
    assert gate["passes"] is True


def test_a_fan_narrowed_to_the_first_attempts_width_fails_the_gate(
    panel, qfit, basisfit
):
    """The discriminating test, and the reason any other number here means
    anything: a coverage function that always returned 1.0 would pass every
    other assertion in this file.

    The first attempt's fan was $1.30 from p05 to p95 against an $8.92
    realised span. Reproducing that width takes both halves of the error --
    independent days AND a residual spread a quarter of the measured one,
    since the 25-residual bootstrap alone is already $2.15 wide. At a mean
    band width of $1.3344 the gate reports **8/25 = 0.32** and fails.

    It does not reach the 16% the first attempt scored, and that gap is the
    honest limit of an in-sample gate: each month's fan is centred on its own
    fitted value and resamples its own residual, so even a fan this narrow
    catches a third of the panel."""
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
    assert width == pytest.approx(1.3344, abs=0.01)
    # PINNED, not merely below the threshold. `share < COVERAGE_THRESHOLD` can
    # never catch a wrong figure quoted elsewhere -- it was satisfied for two
    # commits while this module, `summary.json` and the README all published
    # 13/25 = 0.52 for a construction that measures 8/25 = 0.32.
    assert c["inside"] == 8
    assert c["share"] == pytest.approx(0.32, abs=1e-9)
    assert c["share"] < COVERAGE_THRESHOLD
    assert c["passes"] is False


def test_coverage_cannot_tell_the_seasoned_curve_from_the_seasonless_one(
    panel, basisfit, gate
):
    """The finding that bounds what this gate may be quoted for.

    The seasonless `q` is the documented expensive error of this component:
    fitted on utilisation alone it predicted -$2.41 where +$1.97 realised.
    Scored here it covers **more** of history than the shipped curve, 21/25
    against 18/25, because its flat slope (7.8, half-binding at 105%
    utilisation) puts every month at a middling q where the U-shaped share
    draw opens the band at both ends. A model that says 'anything could
    happen' is never caught out.

    So coverage is a floor against a fan that is too narrow and is evidence
    of nothing else. The season term is justified by the fit and by the
    direction call, and this test exists so that the gate is never cited as
    having validated it."""
    seasonless = fit(panel.assign(summer=False))
    assert seasonless.summer_coef == pytest.approx(0.0, abs=1e-9)
    c = coverage(panel, seasonless, basisfit, rng=np.random.default_rng(7))
    assert c["share"] >= gate["share"]


def test_the_misses_are_the_summer_classified_shoulder_months_that_bound(gate):
    """Three of the seven misses are one failure, not three: September and
    October months the panel classifies as summer, where the curve says the
    pipe essentially cannot bind (q below 1%) and 41-73% of days printed
    negative anyway. The fan at q = 0 has no room to be wrong in, so these
    months miss by dollars rather than cents.

    It points somewhere specific -- SUMMER_MONTHS runs July to October, and
    the two Octobers in the panel are the shoulder, not the peak -- but that
    is a hypothesis about `congestion`, measured here and not acted on."""
    shoulder = {"2024-10", "2025-09", "2025-10"}
    assert shoulder <= set(gate["misses"])
    for row in gate["per_month"]:
        if row["month"] in shoulder:
            assert row["summer"] is True
            assert row["q"] < 0.01
            assert row["realised_share"] > 0.40


def test_a_month_that_cannot_bind_is_scored_against_a_residual_it_belongs_to(
    gate, basisfit
):
    """What in-sample costs, made concrete.

    When q is essentially zero every path draws a share of exactly zero, so
    the fan collapses to the 25 residuals shifted by the intercept and the
    Henry Hub leg -- and the realised month contributed one of those 25. For
    2025-08, which printed no negative day at all, containment therefore
    reduces to whether its own residual is an extreme order statistic of the
    sample it is a member of. It is the second-lowest of the 25, so it sits
    on the empirical p05 and the month is scored as a miss. No property of
    the model was tested."""
    row = next(r for r in gate["per_month"] if r["month"] == "2025-08")
    assert row["q"] < 0.01
    assert row["realised_share"] == 0.0
    assert row["inside"] is False
    second_lowest = float(np.sort(basisfit.residuals)[1])
    assert row["p_low"] == pytest.approx(
        HH + basisfit.intercept + second_lowest, abs=0.05
    )


def test_the_two_knife_edge_misses_are_structural_not_near_misses(
    panel, qfit, basisfit, gate
):
    """"By cents" was wrong by ten orders of magnitude, and the correction
    STRENGTHENS the refusal to call the gate validation.

    2025-01 sits 9e-12 ABOVE its p95 and 2025-08 sits ON its p05 to the last
    representable bit. Neither is a near miss: in a month where q is
    essentially zero the fan IS the 25-residual pool shifted by the intercept
    and the Henry Hub leg, so a month whose own residual is an extreme order
    statistic of that pool is guaranteed to land on the edge. 2025-01's
    residual is the 24th of 25 -- the largest of the ten months that printed
    no negative day at all -- and 2025-08's is the 2nd, the smallest of those
    ten. Both months land exactly on their own atom.

    Counting an at-the-edge atom as contained gives 20/25 = 0.80. That is the
    point: the gate's headline 18/25 is a floating-point tie-break away from
    0.80, which is wider than the 18-versus-21 ordering the component already
    refuses to read as evidence. A statistic whose own value moves by two
    months on a rounding rule cannot rank two models three months apart."""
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

    assert edges["2025-01"][1] == pytest.approx(0.0, abs=1e-9)
    assert 0.0 < edges["2025-01"][1] < 1e-9
    assert edges["2025-08"][0] == pytest.approx(0.0, abs=1e-12)

    at_edge = [
        month for month, (lo, hi) in edges.items()
        if not (lo >= 0.0 and hi <= 0.0) and (abs(lo) < 1e-9 or abs(hi) < 1e-9)
    ]
    assert sorted(at_edge) == ["2025-01", "2025-08"]
    assert gate["inside"] + len(at_edge) == 20

    # The structural half: each month's own residual is an extreme order
    # statistic of the pool its own fan resamples.
    order = list(np.argsort(basisfit.residuals))
    months = [str(pd.Period(m, freq="M")) for m in panel["month"]]
    assert order.index(months.index("2025-01")) == 23
    assert order.index(months.index("2025-08")) == 1
    zero_share = [m for m, s in zip(months, panel["share"]) if s == 0.0]
    assert len(zero_share) == 10
    pool = {m: basisfit.residuals[months.index(m)] for m in zero_share}
    assert max(pool, key=pool.get) == "2025-01"
    assert min(pool, key=pool.get) == "2025-08"


def test_the_gate_note_says_the_headline_is_a_tie_break_from_20_of_25(gate):
    """A consumer reads `summary.json`, not this test. The note already says
    the gate cannot tell a good fan from an over-wide one; it has to also say
    that its own headline moves by two months on a rounding rule, because
    that is the sharpest available statement of the same limitation."""
    assert "20/25" in gate["note"]
    assert "tie-break" in gate["note"]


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

    Measured on the shipped fit, q is 0.084 rather than the 0.005 the plan
    quotes -- that figure does not reproduce on this panel for a non-summer
    month at 73.4% utilisation. The point survives the correction: 44.4% of
    days bound where the curve expected 8.4%, five times its own
    expectation, and nothing in this model explains it."""
    row = next(r for r in gate["per_month"] if r["month"] == "2024-11")
    assert row["util"] == pytest.approx(0.734, abs=0.01)
    assert row["realised_share"] == pytest.approx(0.444, abs=0.01)
    assert row["q"] == pytest.approx(0.084, abs=0.02)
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


def test_the_direction_call_is_ahead_of_persistence_by_three_months_of_23(
    panel, qfit, basisfit
):
    """15 of 23 against 12 of 23: 0.652 against 0.522. The margin is three
    months, which on 23 paired observations is about one standard error --
    ahead, not demonstrated. It is pinned at the month level rather than the
    share so that the size of the claim is visible in the assertion."""
    s = sign_accuracy(panel, qfit, basisfit)
    assert s["n"] == 23
    assert s["correct"] == 15
    assert s["persistence_correct"] == 12
    assert s["beats_persistence"] is True


def test_the_window_names_the_months_whose_direction_was_called(
    panel, qfit, basisfit
):
    """The window goes into the published summary, so it has to name the
    months that were scored and not the months they were measured from.

    A change is a call about where the basis lands, so the month a change
    belongs to is the month it lands IN. The 25-month panel gives 24
    one-month changes landing in 2024-11..2026-10, and the first is dropped
    because the persistence baseline has nothing before it -- so the scored
    months are 2024-12..2026-10, 23 of them, and the span must agree with the
    `n` reported beside it."""
    s = sign_accuracy(panel, qfit, basisfit)
    assert s["window"] == "2024-12..2026-10"
    first, last = s["window"].split("..")
    assert (
        pd.Period(last, freq="M") - pd.Period(first, freq="M")
    ).n + 1 == s["n"]


def test_neither_verdict_is_a_magnitude_error(panel, qfit, basisfit, gate):
    """25 months, a regressor extrapolated past its support, and a settlement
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
    last bit. Ten of these 25 months printed no negative day at all, so the
    blind spot is 10 months wide, not a curiosity. Those months still carry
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


def test_the_backtest_scores_51_pairs_over_eleven_delivery_months(oos):
    """PINNED, counts and all. 51 origin-horizon pairs, 11 origins, six
    horizons, and -- the number that matters for every statistic below -- only
    **11 distinct delivery months**, 2025-12 to 2026-10.

    Nothing is refused: every training window the horizons forecast from is
    14 months or longer, and `congestion.fit` serves all of them."""
    assert oos["pairs"] == 51
    assert oos["origins"] == 11
    assert oos["delivery_months"] == 11
    assert oos["horizons"] == [1, 2, 3, 4, 5, 6]
    assert oos["window"] == "2025-12..2026-10"
    assert oos["in_sample"] is False
    assert oos["point_in_time"] is True
    assert [h["n"] for h in oos["per_horizon"]] == [11, 10, 9, 8, 7, 6]
    assert sum(h["n"] for h in oos["per_horizon"]) == 51
    assert len(oos["per_pair"]) == 51
    assert len({row["month"] for row in oos["per_pair"]}) == 11
    assert oos["refused_windows"] == []
    assert oos["candidate_windows"] == 11
    assert oos["paths"] == 8_000


def test_the_utilisation_is_the_release_the_origin_could_actually_see(oos):
    """THE POINT OF THIS CHANGE, and the one assertion a future refactor must
    not be able to satisfy by accident.

    The previous version fitted the coefficients point-in-time and then
    predicted month k+1 using `monthly_panel()`'s utilisation for month k+1 --
    which comes from the nov26 STEO release, i.e. near-final data that did not
    exist at the origin. Here each origin reads the release that was actually
    published by then: `nov25` at the 2025-11 origin through `sep26` at the
    2026-09 one.

    It is not a cosmetic difference. Across the 51 pairs the point-in-time
    utilisation differs from the final vintage by **0.0313 on average and
    0.0862 at worst**, and the worst case is not a rounding error in the
    third decimal: forecasting 2026-09 from the 2026-03 release gives 78.0%
    where the final vintage says 86.6%, which moves the fitted `q` from
    **0.919 to 0.025** -- from a month that essentially must bind to one that
    essentially cannot."""
    assert oos["vintage"]["mean_abs_diff"] == pytest.approx(0.0313, abs=1e-4)
    assert oos["vintage"]["max_abs_diff"] == pytest.approx(0.0862, abs=1e-4)
    assert oos["vintage"]["final_release"] == "nov26"
    # Not one pair reuses the final vintage's number, which is what makes the
    # input a forecast rather than an outcome.
    assert all(
        row["util"] != row["final_vintage_util"] for row in oos["per_pair"]
    )
    by_origin = {row["origin"]: row["release"] for row in oos["per_pair"]}
    assert by_origin["2025-11"] == "nov25"
    assert by_origin["2026-03"] == "mar26"
    assert by_origin["2026-09"] == "sep26"
    assert "nov26" not in set(by_origin.values())

    worst = max(oos["per_pair"], key=lambda row: abs(row["vintage_diff"]))
    assert (worst["origin"], worst["month"], worst["horizon"]) == (
        "2026-03", "2026-09", 6
    )
    assert worst["util"] == pytest.approx(0.7802, abs=1e-4)
    assert worst["final_vintage_util"] == pytest.approx(0.8664, abs=1e-4)
    assert worst["q"] == pytest.approx(0.0246, abs=1e-4)
    assert worst["final_vintage_q"] == pytest.approx(0.9186, abs=1e-4)


def test_the_model_loses_to_persistence_at_horizon_one_and_beats_it_beyond(oos):
    """The horizon-1 result the old version reported alone survives: the model
    loses to last month's print repeated at **$2.08 against $1.76**.

    It is also the only horizon where that happens. Persistence degrades fast
    with distance -- $1.76, $2.62, $3.54, $4.40, $4.46, $3.52 -- because last
    month's print is a forecast of next month and not of next June, while the
    model's error does not degrade the same way. So the one horizon the old
    measurement looked at is the one horizon the free baseline wins."""
    per = {h["horizon"]: h for h in oos["per_horizon"]}
    assert per[1]["mae"] == pytest.approx(2.0842, abs=5e-3)
    assert per[1]["persistence_mae"] == pytest.approx(1.7648, abs=1e-4)
    assert per[1]["beats_persistence"] is False
    for horizon in (2, 3, 4, 5, 6):
        assert per[horizon]["beats_persistence"] is True
    assert [
        round(per[h]["persistence_mae"], 2) for h in range(1, 7)
    ] == [1.76, 2.62, 3.54, 4.40, 4.46, 3.52]


def test_the_model_beats_the_seasonal_naive_pooled_but_not_at_every_horizon(oos):
    """Same calendar month last year, which is the baseline a seasonal story
    has to beat: pooled **$2.34 against $2.78**.

    At horizon 4 it does not -- $2.99 against $2.89 -- and that is asserted
    rather than left out of the prose. Four horizons beat it comfortably and
    one loses."""
    pooled = oos["pooled"]
    assert pooled["seasonal_naive_mae"] == pytest.approx(2.7774, abs=1e-4)
    assert pooled["mae"] == pytest.approx(2.3374, abs=5e-3)
    assert pooled["beats_seasonal_naive"] is True
    per = {h["horizon"]: h for h in oos["per_horizon"]}
    assert per[4]["beats_seasonal_naive"] is False
    assert per[4]["seasonal_naive_mae"] == pytest.approx(2.8916, abs=1e-4)
    assert [h for h in range(1, 7) if not per[h]["beats_seasonal_naive"]] == [4]
    # Every benchmark is scored on exactly the pairs the model is scored on;
    # a baseline measured on a different subset is not a comparison.
    assert all(h["seasonal_naive_n"] == h["n"] for h in oos["per_horizon"])


def test_the_model_loses_to_the_expanding_mean_at_horizons_three_and_four(oos):
    """The weakest baseline in the set -- the mean of every month the model
    trained on, a number with no view at all -- beats the model at horizons 3
    and 4: $2.78 against $2.84, and $2.83 against $2.99.

    Pooled the model is ahead, $2.34 against $2.51. Both facts are pinned,
    because quoting only the pooled one would be the same error as quoting
    horizon 1 alone."""
    per = {h["horizon"]: h for h in oos["per_horizon"]}
    assert per[3]["mae"] == pytest.approx(2.8435, abs=5e-3)
    assert per[3]["expanding_mean_mae"] == pytest.approx(2.7833, abs=1e-4)
    assert per[3]["beats_expanding_mean"] is False
    assert per[4]["mae"] == pytest.approx(2.9858, abs=5e-3)
    assert per[4]["expanding_mean_mae"] == pytest.approx(2.8335, abs=1e-4)
    assert per[4]["beats_expanding_mean"] is False
    assert [h for h in range(1, 7) if not per[h]["beats_expanding_mean"]] == [3, 4]
    assert oos["pooled"]["expanding_mean_mae"] == pytest.approx(2.5060, abs=1e-4)
    assert oos["pooled"]["beats_expanding_mean"] is True


def test_all_four_benchmarks_are_reported_at_every_horizon(oos):
    """Persistence, seasonal naive, expanding mean and the model, per horizon,
    each with its own `n`. The four are the whole content of the measurement:
    a MAE with nothing beside it is unreadable, and three baselines that cost
    nothing to compute are what make it a verdict either way."""
    for row in oos["per_horizon"]:
        for key in (
            "n", "mae", "persistence_mae", "seasonal_naive_mae",
            "expanding_mean_mae", "coverage", "direction_share",
        ):
            assert key in row, key
        assert row["n"] == 12 - row["horizon"]
    assert [round(h["mae"], 2) for h in oos["per_horizon"]] == [
        2.08, 2.26, 2.84, 2.99, 2.40, 1.23
    ]
    # Reported to four decimals, not two, and asserted there. Horizon 2's
    # seasonal naive is $2.8350 -- a half-cent tie that prints as $2.84 from
    # the unrounded mean and $2.83 through Python's round(), so pinning the
    # two-decimal form would pin a rounding rule rather than a measurement.
    assert [h["seasonal_naive_mae"] for h in oos["per_horizon"]] == [
        2.8697, 2.8350, 3.0063, 2.8916, 2.7504, 2.0481
    ]
    assert [h["expanding_mean_mae"] for h in oos["per_horizon"]] == [
        2.4383, 2.5582, 2.7833, 2.8335, 2.5113, 1.6845
    ]


def test_the_apparent_edge_sits_on_seven_and_six_observations(oos):
    """Where the pooled $2.34 comes from, and the reason it is not a result.

    The model's margin over persistence is $2.06 at horizon 5 and $2.29 at
    horizon 6 -- the two widest -- and those horizons carry **7 and 6 pairs**.
    They are also the horizons a calendar spread actually trades, so this is
    the interesting part of the measurement and the thinnest part of it at the
    same time."""
    per = {h["horizon"]: h for h in oos["per_horizon"]}
    assert per[5]["n"] == 7
    assert per[6]["n"] == 6
    assert per[5]["persistence_mae"] - per[5]["mae"] == pytest.approx(2.06, abs=0.01)
    assert per[6]["persistence_mae"] - per[6]["mae"] == pytest.approx(2.29, abs=0.01)
    margins = {
        h["horizon"]: h["persistence_mae"] - h["mae"] for h in oos["per_horizon"]
    }
    assert sorted(margins, key=margins.get)[-2:] == [5, 6]


def test_the_pooled_sample_is_eleven_delivery_months_and_not_fifty_one(oos):
    """The scar this project already has: 108 origin-horizon pairs were once
    treated as 108 independent observations when they were 18 delivery months
    at 6 overlapping horizons, which inflated a t-statistic to -2.06.

    So the pooled block states its effective sample size as **11 delivery
    months**, not 51 pairs, and says the pairs overlap heavily -- 2026-04's
    print is scored by five different origins."""
    pooled = oos["pooled"]
    assert pooled["pairs"] == 51
    assert pooled["delivery_months"] == 11
    assert pooled["effective_n"] == 11
    note = pooled["effective_n_note"]
    assert "11" in note and "51" in note
    assert "overlap" in note.lower()
    scored_per_month = pd.Series(
        [row["month"] for row in oos["per_pair"]]
    ).value_counts()
    assert scored_per_month.max() == 6
    assert scored_per_month["2026-04"] == 5


def test_the_pooled_mae_is_at_the_unconditional_benchmark_not_beneath_it(oos):
    """The honest ceiling on how much any of this says.

    Realised Waha over the 11 scored months has a standard deviation of
    **$2.76**, so a forecast that knew the window's mean and nothing else
    would score about 0.8 x sd = **$2.20** in MAE -- and the mean absolute
    deviation about that mean is **$2.31** on these months. The model's
    **$2.34** is at that level, not beneath it. It beats all three
    *implementable* naive rules and does not beat the unconditional one, which
    is why nothing here is read as an edge."""
    pooled = oos["pooled"]
    assert pooled["realised_sd"] == pytest.approx(2.7558, abs=1e-4)
    assert pooled["unconditional_mae"] == pytest.approx(2.1988, abs=1e-4)
    assert pooled["mean_abs_deviation"] == pytest.approx(2.3127, abs=1e-4)
    assert pooled["mae"] > pooled["unconditional_mae"]
    assert pooled["mae"] == pytest.approx(pooled["mean_abs_deviation"], abs=0.05)
    assert pooled["beats_unconditional"] is False


# --- the MAE table was the overstatement, and these are the diagnostics that
# --- make it readable ------------------------------------------------------
# For three commits this component published "pooled the model beats all three
# naive benchmarks, $2.34 against $3.23, $2.78 and $2.51" as its out-of-sample
# result. That is arithmetically true and it is materially misleading, because
# the predictions carry no information about the outcomes: pooled correlation
# +0.06, R2 -0.41, RMSE above the realised series' own standard deviation, and
# a predicted level whose spread is a sixth of the realised one.
#
# Nothing below is a new measurement of the model. Every one of these numbers
# was computable from the `per_pair` rows the whole time and none of them was
# reported, which is exactly how MAE alone came to be the headline. They ship
# in the result permanently so that a future version cannot reclaim an edge by
# reporting the one statistic a near-constant forecast happens to win.


def test_the_prediction_carries_no_information_about_the_outcome(oos):
    """THE FINDING, and the reason this section exists.

    Pooled correlation between predicted and realised is **+0.0613** on 51
    pairs -- indistinguishable from zero -- and R2 is **-0.4079**, which is
    worse than a flat line at the realised mean. Per horizon the correlation
    is NEGATIVE at four of the six: +0.3530, +0.1026, -0.1059, -0.2641,
    -0.1773, -0.0384.

    Read that against the MAE table and the point is unavoidable. The two
    horizons where the MAE margin over persistence is widest -- h=5 at $2.06
    and h=6 at $2.29 -- are both horizons where the correlation is negative.
    The apparent edge is not the model tracking anything.

    Pinned as values, not as inequalities. `correlation < 0.5` would have been
    satisfied by every version of this function ever written, and an
    inequality that cannot fail is what let the MAE table stand alone."""
    pooled = oos["pooled"]
    assert pooled["correlation"] == pytest.approx(0.0613, abs=1e-4)
    assert pooled["correlation"] < 0.10
    assert pooled["r2"] == pytest.approx(-0.4079, abs=1e-4)
    assert pooled["r2"] < 0.0
    per = {row["horizon"]: row for row in oos["per_horizon"]}
    assert [per[h]["correlation"] for h in range(1, 7)] == [
        pytest.approx(x, abs=1e-4)
        for x in (0.3530, 0.1026, -0.1059, -0.2641, -0.1773, -0.0384)
    ]
    assert sum(per[h]["correlation"] < 0.0 for h in range(1, 7)) == 4
    # Every horizon's R2 is negative too, so the pooled figure is not one bad
    # horizon dragging five good ones down.
    assert all(per[h]["r2"] < 0.0 for h in range(1, 7))
    # And the two widest MAE margins sit on negative correlations.
    margins = {h: per[h]["persistence_mae"] - per[h]["mae"] for h in range(1, 7)}
    for h in sorted(margins, key=margins.get)[-2:]:
        assert per[h]["correlation"] < 0.0, h


def test_the_rmse_exceeds_the_realised_series_own_standard_deviation(oos):
    """A forecast whose RMSE is larger than the sd of the thing it forecasts
    has negative explanatory power by construction, and this one's is:
    **$3.2369 against $2.7551**.

    This is the same fact as the negative R2 stated in dollars, and it is
    stated in dollars because that is the unit the MAE table is read in."""
    pooled = oos["pooled"]
    assert pooled["rmse"] == pytest.approx(3.2369, abs=1e-4)
    assert pooled["mse"] == pytest.approx(10.4774, abs=1e-3)
    assert pooled["sd_realised"] == pytest.approx(2.7551, abs=1e-4)
    assert pooled["rmse"] > pooled["sd_realised"]
    assert pooled["rmse_above_realised_sd"] is True
    # The MAE is BELOW the same sd, which is the whole asymmetry: MAE forgives
    # the large errors that RMSE does not, and this model's errors are
    # concentrated in the three deep months it priced $4-5 too high.
    assert pooled["mae"] < pooled["sd_realised"]


def test_the_model_loses_to_the_expanding_mean_on_rmse(oos):
    """On MAE the model beats the expanding mean, $2.3374 against $2.5060. On
    RMSE it LOSES to it, **$3.2369 against $3.0515** -- a skill score of
    **-6.1%** -- and it loses at five of the six horizons: -1.7%, -8.7%,
    -13.4%, -11.7%, -4.8%, winning only h=1 at +4.5%.

    A running mean of the months realised so far is the cheapest forecast in
    this file. Being beaten by it on the error measure that penalises the big
    misses is the comparison the MAE row was hiding."""
    pooled = oos["pooled"]
    assert pooled["expanding_mean_rmse"] == pytest.approx(3.0515, abs=1e-4)
    assert pooled["rmse"] > pooled["expanding_mean_rmse"]
    assert pooled["beats_expanding_mean_rmse"] is False
    assert pooled["rmse_skill_expanding_mean"] == pytest.approx(-0.0608, abs=1e-4)
    # And on MAE it beats the same baseline, which is the contradiction that
    # has to be visible in one place or the MAE row reads as a verdict.
    assert pooled["beats_expanding_mean"] is True
    per = {row["horizon"]: row for row in oos["per_horizon"]}
    assert [per[h]["rmse_skill_expanding_mean"] for h in range(1, 7)] == [
        pytest.approx(x, abs=1e-4)
        for x in (0.0448, -0.0172, -0.0868, -0.1337, -0.1166, -0.0481)
    ]
    assert sum(per[h]["rmse_skill_expanding_mean"] < 0.0 for h in range(1, 7)) == 5
    # The other two skill scores are positive pooled, and they are reported
    # beside the RMSEs they are computed from so a reader is never handed a
    # ratio with no levels under it.
    assert pooled["rmse_skill_persistence"] == pytest.approx(0.1865, abs=1e-4)
    assert pooled["rmse_skill_seasonal_naive"] == pytest.approx(0.0339, abs=1e-4)
    assert pooled["persistence_rmse"] == pytest.approx(3.9791, abs=1e-4)
    assert pooled["seasonal_naive_rmse"] == pytest.approx(3.3505, abs=1e-4)


def test_the_predicted_level_is_very_nearly_a_constant(oos):
    """sd(predicted) is **$1.2504** against sd(realised) **$2.7551** -- under
    half -- and at horizon 6 it is **$0.2160**, where the six predictions span
    +$1.433 to +$1.942. The model barely moves.

    This is the mechanism behind every number above. A forecast that is almost
    a constant cannot correlate with anything, which is the +0.06; it cannot
    reach the deep months, which is the negative R2 and the RMSE above the
    series' own sd; and it beats a benchmark that moves a lot and wrongly,
    which is the MAE table."""
    pooled = oos["pooled"]
    assert pooled["sd_predicted"] == pytest.approx(1.2504, abs=1e-4)
    assert pooled["sd_realised"] == pytest.approx(2.7551, abs=1e-4)
    assert pooled["sd_predicted"] < 0.5 * pooled["sd_realised"]
    per = {row["horizon"]: row for row in oos["per_horizon"]}
    assert per[6]["sd_predicted"] == pytest.approx(0.2160, abs=1e-4)
    assert [per[h]["sd_predicted"] for h in range(1, 7)] == [
        pytest.approx(x, abs=1e-4)
        for x in (1.6807, 1.1166, 1.1887, 1.3880, 1.1133, 0.2160)
    ]
    # Every horizon's predicted spread is under its realised one, and five of
    # the six are under half.
    assert all(per[h]["sd_predicted"] < per[h]["sd_realised"] for h in range(1, 7))
    at_six = [row for row in oos["per_pair"] if row["horizon"] == 6]
    assert min(row["predicted_price"] for row in at_six) == pytest.approx(1.433, abs=1e-3)
    assert max(row["predicted_price"] for row in at_six) == pytest.approx(1.942, abs=1e-3)


def test_the_whole_apparent_edge_is_a_flat_line_beating_persistence(oos):
    """The explanation, measured rather than argued.

    Replace the model with a SINGLE CONSTANT equal to its own mean prediction,
    +$0.9300, and score that constant on the same 51 pairs: MAE **$2.2571**,
    which is BETTER than the model's $2.3374 and better than all three naive
    benchmarks. The constant has no inputs, no fit and no correlation with
    anything.

    That is the whole of the apparent edge. Waha's monthly basis mean-reverts
    -- lag-1 autocorrelation +0.69 over the panel, +(-0.10) at lag 5 and
    -0.02 at lag 6 -- so persistence decays from $1.76 at h=1 to $4.46 at h=5
    while a flat line does not decay at all. Beating persistence at 5-6 months
    on a mean-reverting seasonal series is a property of the benchmark, not of
    the model."""
    pooled = oos["pooled"]
    assert pooled["flat_line_mae"] == pytest.approx(2.2571, abs=1e-4)
    assert pooled["flat_line_beats_model"] is True
    assert pooled["flat_line_mae"] < pooled["mae"]
    assert pooled["flat_line_mae"] < pooled["persistence_mae"]
    assert pooled["flat_line_mae"] < pooled["seasonal_naive_mae"]
    assert pooled["flat_line_mae"] < pooled["expanding_mean_mae"]
    # Recomputable from the rows in front of the reader, which is the house
    # rule for every headline in this file.
    rows = oos["per_pair"]
    constant = np.mean([row["predicted_price"] for row in rows])
    assert constant == pytest.approx(0.9300, abs=1e-4)
    by_hand = np.mean(
        [abs(constant - row["realised_price"]) for row in rows]
    )
    assert pooled["flat_line_mae"] == pytest.approx(by_hand, abs=1e-4)
    # Persistence decaying with horizon is the other half of the mechanism.
    per = {row["horizon"]: row for row in oos["per_horizon"]}
    assert per[1]["persistence_mae"] == pytest.approx(1.7648, abs=1e-4)
    assert per[5]["persistence_mae"] == pytest.approx(4.4557, abs=1e-4)
    assert per[1]["persistence_mae"] < per[5]["persistence_mae"]


def test_the_model_priced_every_horizon_above_what_printed(oos):
    """A bias of **$1.3846**: the model averages **+$0.9300** where these
    months averaged **-$0.4546**. Signed `predicted - realised`, so a positive
    figure means the model priced the month ABOVE the print -- which is also
    what all 16 coverage misses are.

    The bias is positive at every horizon, $0.97 to $1.80, so it is a level
    error rather than one stretch of the panel."""
    pooled = oos["pooled"]
    assert pooled["bias_me"] == pytest.approx(1.3846, abs=1e-4)
    assert pooled["mean_predicted"] == pytest.approx(0.9300, abs=1e-4)
    assert pooled["mean_realised"] == pytest.approx(-0.4546, abs=1e-4)
    assert pooled["bias_me"] == pytest.approx(
        pooled["mean_predicted"] - pooled["mean_realised"], abs=1e-4
    )
    assert pooled["medae"] == pytest.approx(1.3374, abs=1e-4)
    per = {row["horizon"]: row for row in oos["per_horizon"]}
    assert all(per[h]["bias_me"] > 0.9 for h in range(1, 7))
    assert [per[h]["bias_me"] for h in range(1, 7)] == [
        pytest.approx(x, abs=1e-4)
        for x in (1.0764, 1.3479, 1.8040, 1.6051, 1.4832, 0.9727)
    ]
    # The same direction the coverage misses point in: all 16 are the model
    # pricing a month above what printed.
    assert len(oos["misses"]) == 16


def test_removing_the_bias_does_not_rescue_it(oos):
    """The obvious repair, measured three ways, and none of them produces a
    model worth having -- for a reason that is structural rather than a close
    scoreboard.

    **A debias is a location shift, so it cannot change the correlation at
    all.** The hindsight debias carries exactly the raw model's +0.0613 and
    exactly its $1.2504 sd(predicted). R2 improves, because the bias was a
    pure level error, and stays NEGATIVE in all three variants: **-0.1503**
    with hindsight, **-0.2728** expanding, **-1.1348** point-in-time. There
    is no debias that puts information into a near-constant forecast.

    TWO FIGURES THE BRIEF FOR THIS CHANGE GOT WRONG, AND THE MEASUREMENT
    STANDS

    The brief said both debiases come out "at or worse than the expanding
    mean". They do not. The **hindsight** debias is $2.4381 / $2.9258 against
    the expanding mean's $2.5060 / $3.0515, which beats it on BOTH -- and
    it is not a forecast, because the correction is the mean of the errors it
    is correcting. The **expanding** debias ($2.6177 / $3.0238) is worse on
    MAE and a hair better on RMSE, not worse on both. Pinned as measured.

    What does hold is the comparison that matters: the two debiases a
    forecaster could actually have run are worse than simply running the
    expanding mean on MAE -- $2.62 and $3.41 against $2.51 -- and the more
    honest the debias, the worse it scores."""
    pooled = oos["pooled"]
    debias = pooled["debias"]
    assert debias["bias_removed"] == pytest.approx(1.3846, abs=1e-4)
    assert debias["min_history"] == 5
    assert debias["in_sample"]["n"] == 51
    assert debias["in_sample"]["mae"] == pytest.approx(2.4381, abs=1e-4)
    assert debias["in_sample"]["rmse"] == pytest.approx(2.9258, abs=1e-4)
    assert debias["expanding"]["n"] == 46
    assert debias["expanding"]["mae"] == pytest.approx(2.6177, abs=1e-4)
    assert debias["expanding"]["rmse"] == pytest.approx(3.0238, abs=1e-4)
    assert debias["point_in_time"]["n"] == 45
    assert debias["point_in_time"]["mae"] == pytest.approx(3.4060, abs=1e-4)
    assert debias["point_in_time"]["rmse"] == pytest.approx(3.9028, abs=1e-4)
    # THE STRUCTURAL POINT: a location shift leaves the correlation alone, so
    # the hindsight debias is the same model with the same +0.06.
    assert debias["in_sample"]["correlation"] == pytest.approx(
        pooled["correlation"], abs=1e-4
    )
    # And no variant reaches a positive R2.
    assert debias["in_sample"]["r2"] == pytest.approx(-0.1503, abs=1e-4)
    assert debias["expanding"]["r2"] == pytest.approx(-0.2728, abs=1e-4)
    assert debias["point_in_time"]["r2"] == pytest.approx(-1.1348, abs=1e-4)
    assert debias["r2_stays_negative"] is True
    # The hindsight variant DOES beat the expanding mean, and the artefact
    # says so rather than rounding it into the argument. It is excluded on
    # what it is, not on where it scored.
    assert debias["in_sample"]["mae"] < pooled["expanding_mean_mae"]
    assert debias["in_sample"]["rmse"] < pooled["expanding_mean_rmse"]
    assert debias["in_sample"]["uses_unresolved_errors"] is True
    # The two a forecaster could have run lose to the expanding mean on MAE.
    assert debias["expanding"]["mae"] > pooled["expanding_mean_mae"]
    assert debias["point_in_time"]["mae"] > pooled["expanding_mean_mae"]
    assert debias["expanding"]["uses_unresolved_errors"] is True
    assert debias["point_in_time"]["uses_unresolved_errors"] is False
    # The note has to carry the correction that was NOT in the brief.
    assert "LOCATION SHIFT" in debias["note"].upper()
    assert "DOES beat" in debias["note"]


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
    assert "+0.06" in note
    assert "-0.41" in note or "R2" in note
    assert "no demonstrated forecasting skill" in note.lower()
    skill = oos["pooled"]["skill_note"]
    assert "near-constant" in skill.lower()
    assert "+0.06" in skill


def test_coverage_is_reported_per_horizon_and_pooled(oos):
    """8/11, 7/10, 5/9, 5/8, 5/7, 5/6 -- 35 of 51 pooled, 0.69 against the
    0.70 bar the in-sample gate clears at 18/25. Pinned as counts: a `share <
    threshold` assertion was satisfied for two commits in this component
    while three places published a figure the construction does not make."""
    assert [h["inside"] for h in oos["per_horizon"]] == [8, 7, 5, 5, 5, 5]
    assert [round(h["coverage"], 2) for h in oos["per_horizon"]] == [
        0.73, 0.70, 0.56, 0.62, 0.71, 0.83
    ]
    assert oos["pooled"]["inside"] == 35
    assert oos["pooled"]["coverage"] == pytest.approx(35 / 51, abs=1e-4)
    assert oos["pooled"]["passes"] is False
    assert oos["band"] == COVERAGE_BAND
    assert oos["threshold"] == COVERAGE_THRESHOLD


def test_the_direction_call_is_a_coin_at_one_month_and_better_further_out(oos):
    """0.45, 0.60, 0.56, 0.62, 0.71, 0.83 against last month's print. The
    gradient is the same shape as the MAE one and it rests on the same 6 and 7
    observations at the end, where one month either way moves the share by 14
    to 17 points."""
    assert [h["direction_correct"] for h in oos["per_horizon"]] == [5, 6, 5, 5, 5, 5]
    assert [round(h["direction_share"], 2) for h in oos["per_horizon"]] == [
        0.45, 0.60, 0.56, 0.62, 0.71, 0.83
    ]
    assert oos["pooled"]["direction_correct"] == 31


def test_a_lower_min_train_refuses_four_windows_and_buys_no_pairs(panel, oos):
    """`refused_windows` still works, and the finding it carries is unchanged:
    at 10, 11, 12 and 13 months of training the fitted utilisation slope comes
    out NEGATIVE and `congestion.fit`'s own sign guard raises rather than
    serving a curve where congestion falls as the pipes fill.

    Asking for origins from 10 months returns the IDENTICAL 51 pairs, because
    those four windows are refused before a path is drawn -- and because every
    fan starts from the same generator state, so a refusal cannot shift the
    draws of anything after it."""
    low = out_of_sample(
        panel, min_train=10, rng=np.random.default_rng(7), hh_forward=HH
    )
    assert [w["train_months"] for w in low["refused_windows"]] == [10, 11, 12, 13]
    for window in low["refused_windows"]:
        assert "congestion falling as the pipes fill" in window["reason"]
    assert ["-37.617", "-45.852", "-13.708", "-20.532"] == [
        window["reason"].split("slope is ")[1].split(",")[0]
        for window in low["refused_windows"]
    ]
    assert low["pairs"] == oos["pairs"] == 51
    assert low["per_pair"] == oos["per_pair"]


def test_min_train_is_14_because_12_and_13_do_not_fit_at_all(panel, oos):
    """Why the window starts at 14, which is what a reader of "11 origins out
    of 25 months" will ask. It is not a power choice: 12 and 13 months do not
    produce a curve at all."""
    assert oos["min_train"] == 14
    note = oos["min_train_note"]
    assert "12" in note and "13" in note
    with pytest.raises(ValueError, match="congestion falling"):
        fit(panel.iloc[:12])
    with pytest.raises(ValueError, match="congestion falling"):
        fit(panel.iloc[:13])
    assert fit(panel.iloc[:14]).slope > 0.0


def test_the_fitted_curve_is_not_one_model_across_the_origins(oos):
    """The eleven origins are eleven different curves, which bounds how much
    any of the above is a measurement of ONE model.

    The utilisation slope runs **19.55 at the first origin to 92.12 at
    2026-05 and back to 44.93 at the last**, a 4.7x swing, and the summer
    coefficient is **POSITIVE (+0.04) at the first origin** -- summer making
    binding more likely, the reverse of the mechanism the term exists for --
    before settling to -5.67. So the first origin forecasts from a curve that
    says the pipes essentially never bind, and five of the sixteen misses are
    its own."""
    fits = {window["train_months"]: window for window in oos["window_fits"]}
    assert sorted(fits) == list(range(14, 25))
    assert fits[14]["slope"] == pytest.approx(19.55, abs=0.01)
    assert fits[20]["slope"] == pytest.approx(92.12, abs=0.01)
    assert fits[24]["slope"] == pytest.approx(44.93, abs=0.01)
    assert fits[14]["summer_coef"] == pytest.approx(0.04, abs=0.01)
    assert fits[24]["summer_coef"] == pytest.approx(-5.67, abs=0.01)
    assert oos["slope_swing"] == pytest.approx(4.71, abs=0.01)
    assert len([m for m in oos["misses"] if m.startswith("2025-11+")]) == 5


def test_every_miss_is_the_model_pricing_a_month_above_what_printed(oos):
    """The 16 misses are one stretch of the panel and one direction of error.

    Every one of them has the model above the print, every one comes from the
    five earliest origins, and fourteen of them are 2026-03, 2026-04 and
    2026-05 -- the three deepest months in the panel. **2026-04 is missed by
    all five origins that forecast it, at every horizon from 1 to 5**: even
    one month out, on 18 months of training, the whole 90% band sat above
    -$2.86 against a realised -$5.90. The origins from 2026-04 on miss
    nothing, because what they forecast is the summer that recovered."""
    misses = [row for row in oos["per_pair"] if not row["inside"]]
    assert len(misses) == 16
    assert all(row["predicted_price"] > row["realised_price"] for row in misses)
    assert sorted({row["origin"] for row in misses}) == [
        "2025-11", "2025-12", "2026-01", "2026-02", "2026-03"
    ]
    april = [row for row in oos["per_pair"] if row["month"] == "2026-04"]
    assert len(april) == 5
    assert not any(row["inside"] for row in april)
    one_month_out = next(row for row in april if row["horizon"] == 1)
    assert one_month_out["train_months"] == 18
    assert one_month_out["p_low"] == pytest.approx(-2.86, abs=0.05)
    assert one_month_out["realised_price"] == pytest.approx(-5.8952, abs=1e-4)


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


def test_the_counts_do_not_move_across_seeds_but_the_maes_move_by_a_cent(
    panel, oos
):
    """What this construction measures and what one draw of it gave, kept
    apart, because the previous version published a figure as seed-stable
    that was not.

    Every coverage count and every direction count is IDENTICAL at seeds 1,
    2, 3, 7, 11 and 42, and at 8,000 and 40,000 paths alike. The MAEs are NOT
    stable to the cent: the pooled figure runs **$2.3372 to $2.3473** over
    those seeds, which rounds to $2.34 at five of the six and to $2.35 at
    seed 42, and horizon 1 runs $2.08 to $2.10.

    That is a consequence of the common random numbers rather than a defect
    in them: sharing one stream across all 51 pairs removes the noise BETWEEN
    pairs, which is what makes the per-horizon comparison clean, and leaves a
    common component in the level that more paths shrink and more seeds do
    not. So the MAEs are quoted to two decimals, asserted to half a cent, and
    never used to rank two things a cent apart."""
    for seed in (1, 2, 42):
        other = out_of_sample(
            panel, rng=np.random.default_rng(seed), hh_forward=HH
        )
        assert [h["inside"] for h in other["per_horizon"]] == [8, 7, 5, 5, 5, 5]
        assert [h["direction_correct"] for h in other["per_horizon"]] == [
            5, 6, 5, 5, 5, 5
        ]
        assert other["pooled"]["mae"] == pytest.approx(2.34, abs=0.01)
        # The verdicts do not turn over, which is the part that is quoted.
        assert other["pooled"]["beats_persistence"] is True
        assert other["pooled"]["beats_seasonal_naive"] is True
        assert other["pooled"]["beats_expanding_mean"] is True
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
    assert len(one_horizon["per_pair"]) == 11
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
