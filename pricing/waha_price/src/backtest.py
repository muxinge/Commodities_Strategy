"""The gate: does realised history fall inside the fan, and is the sign right?

This module decides whether the component may call itself validated, and it
deliberately does not measure the thing that would be easiest to measure.

**There is no magnitude MAE here, and there must not be.** Three facts make a
price level unvalidatable on this panel: it is 25 months long; the regressor
is a logit extrapolated well past its support, since every forecast month
runs at 87-94% utilisation against a 82.2% observed top; and the realised
series is a daily spot scrape, not the monthly index the basis actually
settles against -- the two correlate at -0.905 on the one overlap we can
check. An MAE computed across those three would be a number with a dollar
sign on it and no claim behind it, and it would be read as a verdict. What
this panel CAN answer is whether the realised month fell inside the interval
the model quoted, and whether the direction was right. Those are the two
functions below.

WHY COVERAGE IS THE GATE
------------------------
Because the failure this component was rebuilt to fix is a coverage failure.
An earlier version drew the month's binding days independently, which gave a
p05-p95 of $1.30 against a realised span of $8.92, and scored **4/25 = 16%**
against a 90% band -- a fan seven times too narrow, quoted with a straight
face. A gate that cannot report that number is decoration, so a test narrows
the fan back to that width and demands the collapse: at a mean band width of
$1.3344 it reports **8/25 = 0.32** and fails. That is what this statistic is
for.

WHAT IT MEASURES: 18/25 = 0.72, WHICH PASSES BY HALF A MONTH
--------------------------------------------------------------
Seed 7, the default 20,000 paths, a $3.00 Henry Hub reference: **18 of 25
months fall inside the 90% band**, against a 0.70 bar that is 17.5 months. It
is seed-sensitive at that margin -- 18 at seeds 7, 2 and 3; 19 at 1 and 11 --
so the honest statement is 0.72-0.76 and a pass with one month to spare, not
a comfortable one.

The seven misses are not seven separate stories. Three (2024-10, 2025-09,
2025-10) are September and October months the panel calls summer, where the
curve says the pipe essentially cannot bind and 41-73% of days printed
negative anyway; SUMMER_MONTHS runs July to October and the Octobers are the
shoulder, not the peak. Two (2026-03 at -$3.81, 2026-04 at -$5.90) are the
deepest months in the panel sitting below a p05 that a 25-residual bootstrap
cannot reach past its own worst draw.

The last two, 2025-01 and 2025-08, miss by a FLOATING-POINT TIE-BREAK rather
than by cents, and the difference matters because it bounds the headline.
2025-01 sits 9e-12 above its p95; 2025-08 sits on its p05 to the last
representable bit. Both are structural: where `q` is essentially zero every
path draws a share of zero, the fan IS the 25-residual pool shifted by the
intercept and the Henry Hub leg, and a month whose own residual is an extreme
order statistic of that pool must land on the edge of the band it is being
scored against. 2025-01 carries the 24th of the 25 residuals -- the largest
of the ten months that printed no negative day at all -- and 2025-08 the
2nd, the smallest of those ten. **Counting an at-the-edge atom as contained
gives 20/25 = 0.80**, and that is the sharpest thing in this file: the
statistic's own value moves by two months on a rounding rule, which is most
of the 18-versus-21 ordering it was being asked to rank two models with. It
is written into the result's `note` because it makes `validated: false`
better evidenced, not worse.

WHAT THIS GATE CANNOT DISTINGUISH, MEASURED
-------------------------------------------
Two checks bound how far the number above may be pushed, and both were run.

Running the same panel with `overdispersion=1.0` -- independent days, the
original error -- also scores **18/25**. The in-sample band is dominated by
the 25-residual bootstrap, which is $2.15 wide on its own, so removing the
3.5x share spread does not narrow it enough to be caught. Reproducing the
first attempt's $1.30 fan needs the residual spread cut to a quarter as well.

Worse, and this is the finding to carry out of this module: the **seasonless
`q` scores higher than the shipped curve, 21/25 against 18/25.** That curve
is the documented expensive error of this component -- it predicted -$2.41
where +$1.97 realised -- but its flat slope (7.8, half-binding at 105%
utilisation) puts every month at a middling q where the U-shaped share draw
opens the band at both ends, and a model that says anything could happen is
never caught out. **Coverage rewards vagueness.** It is a floor against a fan
that is too narrow and evidence of nothing else; the season term is justified
by the fit in `congestion` and by the direction call below, never by this.

WHAT THE NUMBER IS NOT
----------------------
It is **in sample**. The 25 months scored are the 25 months the congestion
curve and the basis line were fitted on, and the residual each month realised
is one of the 25 atoms the fan resamples -- so each month is, in part, being
asked to contain itself. For the months where `q` is essentially zero that is
not a figure of speech: every path draws a share of exactly zero, the fan
collapses to the residual sample shifted by the intercept, and containment
reduces to whether that month's own residual is an extreme order statistic of
the sample it belongs to. 2025-08 is scored as a miss for exactly that
reason -- its residual is the second-lowest of the 25 -- and no property of
the model was tested in doing so.

There is no holdout, and on 25 months there is no honest way to build one: a
5-month holdout would score the band on five draws, where binomial noise
alone is +-20 points.

So `COVERAGE_THRESHOLD` is 0.70 on a 90% band, and that gap is not slack for
the model to live in. It is there because this statistic can only be trusted
to separate a working fan from a catastrophically narrow one. It cannot tell
a well-calibrated fan from one 30% too wide -- an over-wide fan scores 1.00
and passes -- and over-wide is the direction this component errs in, by
construction, since the overdispersion is a measured 3.5x applied uniformly
and the residual bootstrap carries Henry Hub's own movement. Read the share
as a floor against a known catastrophe, never as a calibration certificate.

WHY SIGN IS SCORED AGAINST PERSISTENCE AND NOT AGAINST ZERO
-----------------------------------------------------------
"Did the basis go the way the model said" is trivially 50% from a coin, and
better than 50% from nothing at all on a series with any autocorrelation.
The baseline a direction call has to beat is the free one: that next month's
move looks like this month's. So `sign_accuracy` scores the model and that
baseline on **the same months** and reports both shares plus the comparison,
rather than reporting the model's hit rate alone where it would read as
skill.

Persistence here means persistence of the *direction*, last month's move
repeated. Persistence of the *level* -- "next month prints what this month
printed" -- forecasts a change of exactly zero and therefore makes no
direction call at all, which is the degenerate baseline anything beats and
precisely the comparison this is meant to avoid.

Measured: the model calls **15 of 23** correctly against persistence's **12
of 23**, 0.652 against 0.522. That is a margin of three months on 23 paired
observations, roughly one standard error. Ahead, not demonstrated -- and the
direction of the error matters more than the hit rate, since this is the only
statistic in the file that prefers the seasoned curve at all.

AND WHY `n` IS SMALLER THAN THE NUMBER OF SCORED PAIRS LOOKS
-------------------------------------------------------------
A scar from elsewhere in this project: 108 origin-horizon pairs were treated
as 108 independent observations when they were 18 delivery months seen at 6
overlapping horizons, which inflated a t-statistic to -2.06 while no single
horizon reached significance on its own. `sign_accuracy` returns `n`, and `n`
is the count of scored one-month changes -- one horizon only, never pooled
across horizons, and at most 25 because the panel is 25 months. Adjacent
changes still share an endpoint, which makes them negatively correlated
rather than independent; that is stated in the result's `note` and is the
reason no p-value is computed here.

THE 2024-11 OUTLIER IS IN THE OUTPUT ON PURPOSE
-----------------------------------------------
That month printed **44.4% negative days at 73.4% utilisation**, where the
fitted curve expects 8.4% -- five times its own expectation. (The plan quotes
0.5%; that figure does not reproduce on this panel for a non-summer month at
that utilisation, and the measured 8.4% is what the per-month row carries.)
Nothing in this model explains it, and no hypothesis has been tested. The
month is nevertheless *inside* the band, which is its own comment on the
band. `coverage` emits one row per month
carrying the model's `q` beside the realised share precisely so that the
month stays visible in the output rather than being averaged into a headline
share. A gate that hides its worst case is worse than one that fails.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from congestion import QFit
from dispersion import OVERDISPERSION
from price import PATHS, BasisFit, simulate

#: The nominal interval the fan is quoted on, in percent. 90 rather than 95
#: because the tails of this fan are 25 bootstrapped residuals: the p02 and
#: p98 are order statistics of a sample that small, so a 95% band would be
#: scoring the model on the two most poorly measured numbers it produces.
COVERAGE_BAND = 90

#: The share of months that must fall inside the band for the component to
#: claim validation. Deliberately far below the nominal 0.90: on 25 months the
#: binomial sd of a perfectly calibrated 90% band is 0.06, so a 0.90 bar would
#: fail a correct model one run in two. See the module docstring for what this
#: threshold can and cannot distinguish -- it is a floor against the 16%
#: independent-day failure, not a calibration test.
COVERAGE_THRESHOLD = 0.70

#: How close two recovered Henry Hub references must be to count as the same
#: scalar. The recovery is exact arithmetic on the fit's own residuals, so the
#: only spread it should ever show is float noise. It is also the check that
#: catches a panel the fit was not fitted on: mismatched months pair each
#: price with another month's residual, and a reordered panel's recovered
#: reference spans -$0.82 to +$6.39 instead of sitting on $3.00.
REFERENCE_TOL = 1e-9

#: Relative tolerance on the fitted line's own first-order condition,
#: `share . residual = 0`, which holds for any least-squares fit and is
#: therefore a property this panel must still have if it is the panel the fit
#: was built from. Measured: 1.1e-14 on the true panel against a median 0.14
#: over 20,000 random reorderings, with the smallest of those 1.35e-6 -- so
#: 1e-9 sits six orders above the float noise and three below anything a
#: reordering produced.
#:
#: It has one blind spot, and that is why it is not the only check. Swapping
#: two months with the SAME binding share leaves the dot product unchanged to
#: the last bit, and ten of these 25 months printed no negative day at all.
#: Those months still carry different prices and different residuals, so the
#: swap is caught by `REFERENCE_TOL` instead. Neither check is a fingerprint;
#: the stronger fix is for `BasisFit` to record the panel it was fitted on,
#: which lives in `price.py` and not here.
FIT_TOL = 1e-9


def _month_labels(panel: pd.DataFrame) -> list[str]:
    """`2024-11`, whatever the panel stores -- Period, Timestamp or string.

    The per-month rows are read by humans and written to `summary.json`, and a
    `Period('2024-11', 'M')` repr in a JSON file is not a month anybody can
    index on.
    """
    return [str(pd.Period(m, freq="M")) for m in panel["month"]]


def _hh_reference(
    panel: pd.DataFrame,
    basisfit: BasisFit,
    hh_reference: float | np.ndarray | None = None,
) -> np.ndarray:
    """Recover the Henry Hub level each month's basis was taken against.

    `fit_basis` does not store its `hh_reference`, and the gate needs it: the
    realised print in `panel["price"]` is an OUTRIGHT price, so a fan
    simulated at the wrong Henry Hub would be centred $3 away from the thing
    it is being asked to contain, and coverage would collapse for a reason
    that has nothing to do with the model.

    It is recoverable exactly, not assumed. The fit sets
    `residual = (price - reference) - (intercept + slope*share)`, so

        reference = price - intercept - slope*share - residual

    month by month. Pass `hh_reference` to skip the recovery -- the right
    thing to do once a per-month Henry Hub history is wired in, since a
    stated series beats an inferred one.

    THE PANEL IS CHECKED, AND IT HAS TO BE
    ---------------------------------------
    Every month of the recovery pairs a price with a residual by position, so
    a panel the fit was not built from pairs each month with somebody else's
    residual. That does not fail loudly: it quietly recentres each fan on a
    different Henry Hub, and a reordered panel scores **0.80 against the
    honest 0.72**. A gate that scores better on a corrupted input is worse
    than no gate, so three things are checked:

    - the length, which catches a truncated panel;
    - `share . residual = 0`, the fitted line's own first-order condition,
      which catches a reordering or a substitution (see `FIT_TOL`);
    - that the recovered reference is a constant, which catches the swaps the
      dot product is blind to -- two months with the same binding share.

    The last is why `hh_reference` exists as a parameter rather than being
    recovered unconditionally: a genuine per-month reference cannot be told
    apart from a corrupted recovery, so it must be stated rather than
    inferred. None of this is a fingerprint. A panel with the same shares and
    different prices would still pass, and the real fix -- `BasisFit`
    recording the panel it was fitted on -- belongs in `price.py`.
    """
    if basisfit.residuals.size != len(panel) or basisfit.n != len(panel):
        raise ValueError(
            f"the basis was fitted on {basisfit.n} month(s) and this panel "
            f"has {len(panel)}. The Henry Hub level each basis was taken "
            f"against is recovered from the fit's own residuals, month by "
            f"month, so a panel the fit was not fitted on would be scored "
            f"against a reference assembled from the wrong months."
        )

    share = panel["share"].to_numpy(float)
    residuals = basisfit.residuals
    drift = abs(float(share @ residuals))
    scale = max(float(np.abs(share * residuals).sum()), 1.0)
    if drift > FIT_TOL * scale:
        raise ValueError(
            f"this panel's binding shares are not orthogonal to the basis "
            f"fit's residuals: share . residual = {drift:.3e} against a "
            f"scale of {scale:.3f}, where any least-squares fit leaves zero. "
            f"The months are in a different order than the fit was fitted "
            f"on, or they are different months, and either way each price "
            f"would be paired with another month's residual and scored "
            f"against a Henry Hub level it never traded at."
        )

    if hh_reference is not None:
        stated = np.asarray(hh_reference, dtype=float)
        if stated.ndim == 0:
            return np.full(len(panel), float(stated))
        if stated.ndim != 1 or stated.size != len(panel):
            raise ValueError(
                f"hh_reference has shape {stated.shape}, which is neither a "
                f"scalar nor one value per each of the {len(panel)} panel "
                f"months."
            )
        return stated

    fitted = basisfit.intercept + basisfit.slope * share
    recovered = panel["price"].to_numpy(float) - fitted - residuals
    spread = float(recovered.max() - recovered.min())
    if spread > REFERENCE_TOL:
        raise ValueError(
            f"the Henry Hub reference recovered from this panel is not a "
            f"constant: it spans {recovered.min():+.4f} to "
            f"{recovered.max():+.4f}, a spread of {spread:.4f}. Either the "
            f"basis was fitted on a per-month reference, in which case pass "
            f"it as `hh_reference` so it is stated rather than inferred, or "
            f"this is not the panel the fit was fitted on and its months are "
            f"being paired with the wrong residuals."
        )
    return recovered


def coverage(
    panel: pd.DataFrame,
    qfit: QFit,
    basisfit: BasisFit,
    *,
    rng: np.random.Generator,
    band: int = COVERAGE_BAND,
    paths: int = PATHS,
    overdispersion: float = OVERDISPERSION,
    threshold: float = COVERAGE_THRESHOLD,
    hh_reference: float | np.ndarray | None = None,
) -> dict:
    """Does the realised monthly mean fall inside the central `band`?

    One fan per panel month, simulated from that month's own utilisation,
    season and print count -- `days` is passed through because a month with 11
    prints has a looser share than one with 22, and scoring a short month
    against a 20-print fan would be scoring it against a month it was not.

    `rng` is keyword-only and has no default, following `simulate`: a fan
    nobody can reproduce is not evidence, and seed 7 is the house convention.
    The months are drawn in panel order from one generator, so the result is
    fixed by the seed and the path count together.

    `overdispersion` is exposed for one reason: setting it to 1.0 rebuilds the
    independent-day draw that scored 4/25, and a gate that cannot reproduce
    the failure it was built to catch has not been shown to catch it.

    The result is **in sample** -- see the module docstring before quoting the
    share. `per_month` carries one row per month, with the model's `q` beside
    the realised share, so that 2024-11 stays visible.
    """
    required = {"month", "util", "summer", "days", "price", "share"}
    missing = required - set(panel.columns)
    if missing:
        raise ValueError(
            f"panel is missing column(s) {sorted(missing)}; the gate scores "
            f"each month's realised price against a fan built from that "
            f"month's own utilisation, season and print count, and all of "
            f"them come from `monthly_panel()`."
        )
    if not 0 < band < 100:
        raise ValueError(
            f"band = {band} is not a central interval in percent. The fan is "
            f"quoted on {COVERAGE_BAND}%, and a band outside (0, 100) has no "
            f"percentiles to take."
        )

    reference = _hh_reference(panel, basisfit, hh_reference)
    tail = (100.0 - float(band)) / 2.0
    labels = _month_labels(panel)

    rows: list[dict] = []
    for i, label in enumerate(labels):
        util = float(panel["util"].iat[i])
        summer = bool(panel["summer"].iat[i])
        days = int(panel["days"].iat[i])
        realised = float(panel["price"].iat[i])
        draws = simulate(
            util,
            summer,
            float(reference[i]),
            qfit,
            basisfit,
            paths=paths,
            rng=rng,
            days=days,
            overdispersion=overdispersion,
            # So that `dispersion`'s concentration clamp names the month it
            # fired on. It DOES fire here: 2024-10 has 11 prints, which asks
            # for 3.5*sqrt(20/11) = 4.72 against a 4.47 ceiling, and that
            # month is therefore drawn as a Bernoulli rather than the
            # sqrt-rescaled Beta. Near-nil at its q of 0.0003, and still a
            # different distribution from the documented one.
            label=label,
        )
        low, high = (float(x) for x in np.percentile(draws, [tail, 100.0 - tail]))
        rows.append(
            {
                "month": label,
                "util": round(util, 4),
                "summer": summer,
                "days": days,
                # The model's expected binding frequency beside the share the
                # month actually printed. This pair is the diagnosis: a month
                # inside the band for the wrong reason, or 2024-11's 0.444
                # against a q of 0.084, is invisible without it.
                "q": round(qfit.q(util, summer), 4),
                "realised_share": round(float(panel["share"].iat[i]), 4),
                "realised_price": round(realised, 4),
                "p_low": round(low, 4),
                "p_high": round(high, 4),
                "inside": bool(low <= realised <= high),
            }
        )

    inside = sum(row["inside"] for row in rows)
    share = round(inside / len(rows), 4) if rows else 0.0
    spread = reference.max() - reference.min()
    return {
        "months": len(rows),
        "inside": inside,
        "share": share,
        "band": band,
        "threshold": threshold,
        "passes": bool(share >= threshold),
        "paths": paths,
        "overdispersion": overdispersion,
        # Scalar when the basis was fitted against a scalar, which is the
        # live case; the full series otherwise, because a per-month reference
        # is a different claim about what is in the residuals.
        "hh_reference": (
            round(float(reference[0]), 9)
            if spread <= REFERENCE_TOL
            else [round(float(x), 9) for x in reference]
        ),
        "in_sample": True,
        "misses": [row["month"] for row in rows if not row["inside"]],
        "per_month": rows,
        "note": (
            "IN SAMPLE: these are the months the curve and the basis line "
            "were fitted on, and each month's own residual is one of the 25 "
            f"the fan resamples. The {threshold:.2f} threshold on a {band}% "
            "band is a floor against the independent-day failure that scored "
            "4/25 = 16%, not a calibration test -- it cannot distinguish a "
            "well-calibrated fan from one 30% too wide, and over-wide is the "
            "direction this fan errs in. Measured limits of the statistic, "
            "both on this panel: an independent-day fan scores the same 18/25 "
            "as the shipped one, and the SEASONLESS q -- this component's "
            "documented expensive error -- scores HIGHER, 21/25, because a "
            "vaguer model is harder to catch out. Coverage rewards vagueness; "
            "it is not evidence for any term in the fit. And the headline "
            "itself sits a floating-point tie-break away from a different "
            "answer: 2025-01 is 9e-12 ABOVE its p95 and 2025-08 sits ON its "
            "p05 to the last representable bit, so counting an at-the-edge "
            "atom as contained gives 20/25 = 0.80 rather than 18/25 = 0.72. "
            "Both are structural, not near misses -- where q is essentially "
            "zero the fan IS the 25-residual pool shifted, and a month whose "
            "own residual is an extreme order statistic of that pool must "
            "land on the edge. This STRENGTHENS the refusal to read the gate "
            "as validation: its own value moves by two months on a rounding "
            "rule, which is most of the 18-versus-21 ordering it was being "
            "asked to certify a model with. No magnitude error is reported: "
            "25 months, a regressor extrapolated past its support and a "
            "settlement reference we do not have cannot validate a level."
        ),
    }


def sign_accuracy(
    panel: pd.DataFrame,
    qfit: QFit,
    basisfit: BasisFit,
    *,
    hh_reference: float | np.ndarray | None = None,
) -> dict:
    """Does the model call the month-on-month direction better than momentum?

    The model's predicted change is `slope * (q_t - q_{t-1})` -- the intercept
    and the Henry Hub leg both cancel in a difference, so this is a pure test
    of the congestion curve's direction, read through a negative basis slope.
    No `rng`: the expected basis at a given utilisation is deterministic, and
    a direction call that needed a random draw would be a different claim.

    The baseline is **persistence of direction**: last month's move repeated.
    Scoring against zero instead would be scoring against a baseline that
    makes no call, which any model beats by making one. Both are scored on
    exactly the same months -- the ones where last month's change exists and
    is a genuine one-month step -- so the two shares are comparable.

    `n` is the number of those months. One horizon, never pooled: the 108
    origin-horizon pairs that were really 18 delivery months are the reason
    this function returns its own sample size rather than leaving a reader to
    assume one. Adjacent changes share an endpoint, so even these are not
    independent -- they are negatively correlated -- which is why no p-value
    is quoted beside the share.
    """
    required = {"month", "util", "summer", "price", "share"}
    missing = required - set(panel.columns)
    if missing:
        raise ValueError(
            f"panel is missing column(s) {sorted(missing)}; the direction "
            f"check needs the realised basis and the utilisation behind the "
            f"model's own expectation, and both come from `monthly_panel()`."
        )
    if len(panel) < 3:
        raise ValueError(
            f"{len(panel)} month(s) give no scored change: a change needs "
            f"two months and the persistence baseline needs the change "
            f"before it, so three months is the minimum."
        )

    reference = _hh_reference(panel, basisfit, hh_reference)
    realised = panel["price"].to_numpy(float) - reference
    expected = basisfit.intercept + basisfit.slope * np.array(
        [
            qfit.q(float(u), bool(s))
            for u, s in zip(panel["util"], panel["summer"])
        ]
    )

    # Only genuine one-month steps. A gap in the panel would otherwise be
    # differenced as if it were a month, which is a change over a span the
    # model never claimed anything about.
    ordinal = np.array(
        [pd.Period(m, freq="M").ordinal for m in panel["month"]], dtype=np.int64
    )
    step = np.diff(ordinal) == 1
    d_model = np.diff(expected)
    d_real = np.diff(realised)

    # `d[i]` is the move from month `i` into month `i + 1`, so a scored index
    # names its ORIGIN and the month whose direction was actually called is
    # `i + 1`. The `window` below reports the latter; reporting the origins
    # would name a span a month short at both ends of what was scored.
    scored: list[int] = [i for i in range(1, len(step)) if step[i] and step[i - 1]]
    correct = 0
    persistence_correct = 0
    ties = 0
    for i in scored:
        truth = np.sign(d_real[i])
        call = np.sign(d_model[i])
        if call == 0.0:
            # A month where the curve expects no change makes no direction
            # call, so it cannot be scored as one. Counted, not dropped:
            # dropping it would quietly shrink the denominator the baseline
            # is compared on.
            ties += 1
        elif call == truth:
            correct += 1
        if np.sign(d_real[i - 1]) == truth != 0.0:
            persistence_correct += 1

    n = len(scored)
    labels = _month_labels(panel)
    share = round(correct / n, 4)
    persistence_share = round(persistence_correct / n, 4)
    return {
        "n": n,
        "correct": correct,
        "share": share,
        "persistence_correct": persistence_correct,
        "persistence_share": persistence_share,
        # Computed from the rounded shares that are reported, so the verdict
        # is the comparison a reader can make from the two numbers in front
        # of them rather than one made on hidden digits.
        "beats_persistence": bool(share > persistence_share),
        "horizon_months": 1,
        "model_ties": ties,
        # The months the direction was called FOR, not the months it was
        # measured from: a change is a claim about where the basis lands.
        "window": (
            f"{labels[scored[0] + 1]}..{labels[scored[-1] + 1]}" if scored else ""
        ),
        "note": (
            f"the model is ahead by {correct - persistence_correct} month(s) "
            f"of {n}, which on a sample this size is about one standard "
            "error: ahead, not demonstrated. The baseline is persistence of "
            "DIRECTION, last month's move repeated; persistence of the level "
            "forecasts a change of exactly zero and so makes no direction "
            "call to score. "
            f"{n} one-month changes, scored on the months where the "
            "persistence baseline also exists so that the two shares are "
            "comparable. ONE horizon, never pooled across horizons: 108 "
            "origin-horizon pairs elsewhere in this project were 18 delivery "
            "months at 6 overlapping horizons and inflated a t-statistic to "
            "-2.06. Adjacent changes still share an endpoint and are "
            "therefore negatively correlated, not independent, which is why "
            "no p-value is quoted here. In sample, like the coverage gate."
        ),
    }
