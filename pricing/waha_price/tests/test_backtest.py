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

from backtest import COVERAGE_BAND, COVERAGE_THRESHOLD, coverage, sign_accuracy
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
