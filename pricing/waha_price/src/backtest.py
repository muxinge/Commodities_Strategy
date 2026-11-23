"""The gate: does realised history fall inside the fan, and is the sign right?

This module decides whether the component may call itself validated, and it
deliberately does not measure the thing that would be easiest to measure.

**The gate reports no magnitude MAE, and it must not.** Three facts make a
price level unvalidatable in sample on this panel: it is 56 months long; the
regressor is a logit extrapolated well past its support, since every forecast
month runs at 83-97% utilisation against a 82.5% non-summer observed top; and
the realised series is a daily spot scrape, not the monthly index the basis
actually settles against -- the two correlate at -0.905 on the one overlap we
can check. An MAE computed across those three would be a number with a dollar
sign on it and no claim behind it, and it would be read as a verdict. What
this panel CAN answer in sample is whether the realised month fell inside the
interval the model quoted, and whether the direction was right.

`out_of_sample` DOES report one, and the exception is the rule's own logic
rather than a retreat from it. What makes a bare MAE unreadable is having
nothing to read it against; a MAE on months the model did not see, quoted
beside the three baselines that cost nothing to compute, is a verdict
whichever way it falls.

**AND A MAE QUOTED BESIDE THREE BASELINES AND NOTHING ELSE WAS STILL NOT
ENOUGH, WHICH IS THIS FILE'S MOST EXPENSIVE LESSON.** For three commits the
holdout reported four MAEs, pooled it came in under all three implementable
baselines on the 25-month panel -- $2.34 against $3.23, $2.78 and $2.51 --
and that was published as the result. On 56 months **it loses to all three,
$2.26 against $1.91, $1.86 and $2.19**, which is the same model measured
against the same baselines on a longer window: the MAE table was never the
finding, in either direction. What was the finding is beside it. The
predictions correlate with the outcomes at **+0.14**. R2 is **-1.07**. RMSE
**$2.91** exceeds the realised series' own sd of $2.03. The model emits a
near-constant level, sd(predicted) $0.56 against $2.03, and a single
constant at the model's own average scores $2.17 and still beats the model.
So `_diagnostics` ships the correlation, the R2, the RMSE and the predicted
spread alongside every MAE this file reports, at every level it reports one,
and the correlation sits directly beneath the MAE wherever the two appear
together.

**EVERY FIGURE IN THE NOTES THIS MODULE EMITS IS COMPUTED, NOT TYPED**, and
the paragraph above is why: the ones that were typed all went false at once
when the panel doubled, and three of them inverted rather than merely
moving. `baseline_verdict`, `horizons_lost` and `_discrimination` exist so
that a sentence stating which model beat which is derived from the numbers
printed next to it. Three functions below, and the third is the one to read
first.

WHY COVERAGE IS THE GATE
------------------------
Because the failure this component was rebuilt to fix is a coverage failure.
An earlier version drew the month's binding days independently, which gave a
p05-p95 of $1.30 against a realised span of $8.92, and scored **4/25 = 16%**
against a 90% band -- a fan seven times too narrow, quoted with a straight
face. A gate that cannot report that number is decoration, so the gate
itself now rebuilds that construction on every run: `_discrimination`
shrinks the residual pool to a quarter and scores it, which on this pool
gives a mean band of **$1.9056** and **17/56 = 0.3036**, a fail. It does not
reproduce the $1.30 width, because a 56-atom pool has an sd of $1.68 against
$1.01; what it reproduces is the construction. That is what this statistic
is for.

WHAT IT MEASURES: 50/56 = 0.89, WHICH PASSES BY ELEVEN MONTHS
---------------------------------------------------------------
Seed 7, the default 20,000 paths, a $3.00 Henry Hub reference: **50 of 56
months fall inside the 90% band**, against a 0.70 bar that is 39.2 months.
On the 25-month panel it passed by half a month and the honest statement was
"a pass with one month to spare". It now passes by 10.8, and that makes the
gate WEAKER evidence rather than stronger: 28 of the 56 months printed no
negative day at all, so their fans are the residual pool shifted and they
are contained more or less by construction.

The six misses are not six separate stories. Two (2024-10, 2025-10) are
October months the panel calls summer, where the curve says the pipe
essentially cannot bind -- q of 0.9% and 3.9% -- and 59% and 41% of days
printed negative anyway; SUMMER_MONTHS runs July to October and the Octobers
are the shoulder, not the peak. Two (2022-05 at +$7.34 and 2022-08 at
+$7.68) print ABOVE the top of a fan whose upper edge is a residual order
statistic. 2026-04 at -$5.71 is the deepest month in the panel, sitting
below a p05 that a 56-residual bootstrap cannot reach past its own worst
draw. 2024-11 is the outlier the last section of this docstring is about.

One month, 2022-06, sits exactly ON its p95 to the last representable bit
and is counted as CONTAINED, which is the FLOATING-POINT TIE-BREAK that
bounds the headline -- and it runs the other way from the 25-month panel's,
where two at-edge months were counted as misses. It is structural: where `q`
is essentially zero every path draws a share of zero, the fan IS the
56-residual pool shifted by the intercept and the Henry Hub leg, and a month
whose own residual is an extreme order statistic of that pool must land on
the edge of the band it is being scored against. 2022-06 carries the 54th of
the 56 residuals. **Counting an at-the-edge atom as a miss gives 49/56 =
0.875**, and it is the only month in the panel that moves across seeds 1, 2,
3, 7, 11 and 42. That the statistic's own value moves by a month on a
rounding rule is written into the result's `note`, because it makes
`validated: false` better evidenced, not worse.

WHAT THIS GATE CANNOT DISTINGUISH, MEASURED EVERY RUN
------------------------------------------------------
Two controls bound how far the number above may be pushed, and `coverage`
now RUNS both rather than describing what they once gave. They are in
`discrimination` and in the note.

Running the same panel with `overdispersion=1.0` -- independent days, the
original error -- scores **39/56 = 0.6964**, eleven months below the shipped
fan. On the 25-month panel it scored the same 18/25 as the shipped one and
the gate could not see the error it exists to catch; on this panel it can.

The second control is the finding to carry out of this module, and it
CHANGED SIDES. The seasonless `q` -- the documented expensive error of this
component, which predicted -$2.41 where +$1.97 realised -- used to score
higher than the shipped curve, 21/25 against 18/25, because a model that
says anything could happen is never caught out. On 56 months it scores
**47/56 = 0.8393 against the shipped 50/56**, three months lower, because
the seasonless fit here is not flat at all (slope 34.0 against 37.1,
half-binding at 84.8% against 82.5%) and buys no vagueness. The conclusion
is unchanged and is better supported by the reversal than it was by either
ordering: three months on 56 is 1.3 binomial standard errors, and a
statistic that ranks the rejected model first on one panel and the shipped
model first on the next is measuring neither. It is a floor against a fan
that is too narrow and evidence of nothing else; the season term is
justified by the fit in `congestion` and by the direction call below, never
by this.

WHAT THE NUMBER IS NOT
----------------------
It is **in sample**. The 56 months scored are the 56 months the congestion
curve and the basis line were fitted on, and the residual each month
realised is one of the 56 atoms the fan resamples -- so each month is, in
part, being asked to contain itself. For the months where `q` is essentially
zero that is not a figure of speech: every path draws a share of exactly
zero, the fan collapses to the residual sample shifted by the intercept, and
containment reduces to whether that month's own residual is an extreme order
statistic of the sample it belongs to. 28 of these 56 months are in that
state, which is half the headline.

A fixed holdout is still not worth building here: a 5-month one would score
the band on five draws, where binomial noise alone is +-20 points. An
EXPANDING WINDOW is a different object and it is worth building, because it
spends the panel twenty-six times instead of once -- `out_of_sample` below.
It does not rescue the headline. It lowers it: **0.65 pooled against 50/56 =
0.89**, which fails the same 0.70 bar the in-sample number clears by eleven
months. Read that section before quoting anything above.

So `COVERAGE_THRESHOLD` is 0.70 on a 90% band, and that gap is not slack for
the model to live in. It is there because this statistic can only be trusted
to separate a working fan from a catastrophically narrow one. It cannot tell
a well-calibrated fan from one 30% too wide -- an over-wide fan scores 1.00
and passes -- and over-wide is the direction this component errs in, by
construction, since the overdispersion is a measured 3.5x applied uniformly
and the residual bootstrap carries Henry Hub's own movement. Read the share
as a floor against a known catastrophe, never as a calibration certificate.

OUT OF SAMPLE, POINT IN TIME, 1 TO 6 MONTHS AHEAD
--------------------------------------------------
`out_of_sample` is the prediction the gate above is not. At each origin it
fits `congestion.fit` and `price.fit_basis` on the months realised THROUGH
that origin, and forecasts each of the next six months from that fit alone.
$3.00 Henry Hub, 8,000 paths, seed 7, common random numbers.

**THE INPUT IS THE RELEASE THE ORIGIN COULD SEE, AND THE PREVIOUS VERSION'S
WAS NOT.** The first version of this function fitted the coefficients
point-in-time and then predicted month k+1 from `monthly_panel()`'s
utilisation for month k+1 -- which is built from the nov26 STEO release, i.e.
near-final data that did not exist at the origin. Forecasting December from
September needs September's FORECAST of December supply, from the release
actually published by then, which is what `point_in_time_utilisation`
supplies. It is not a rounding difference: over the 141 pairs the two inputs
differ by **0.0227 on average and 0.0745 at worst** in utilisation, and the
worst case takes a fitted q from 0.103 to 0.652.

**AND IT IS NOT HORIZON 1.** The traded instrument is a calendar spread, so
2-6 months is the range that matters. Horizon 1 -- the only one the previous
version measured -- is where the free baseline wins by the widest margin,
and on this panel it wins at five of the six.

    h    n   cover    corr   model   persist   seasonal   exp. mean   dir
    1   26    0.65   +0.16   $2.28     $1.25      $1.92       $2.22   0.42
    2   25    0.60   +0.02   $2.35     $1.74      $1.90       $2.23   0.56
    3   24    0.58   +0.19   $2.25     $2.23      $1.83       $2.18   0.46
    4   23    0.61   +0.39   $2.26     $2.33      $1.83       $2.18   0.48
    5   22    0.73   +0.37   $2.21     $2.10      $1.82       $2.17   0.45
    6   21    0.76   +0.11   $2.18     $1.92      $1.83       $2.16   0.57

The correlation column goes beside the MAE column and not in a separate
table, because the MAE column alone is what produced an overstatement that
stood for three commits. Pooled: correlation **+0.14**, R2 **-1.07**, RMSE
**$2.91** against a realised sd of **$2.03**, sd(predicted) **$0.56**, and
coverage 92/141 = **0.65**, failing the 0.70 bar the in-sample gate clears.
The MAE is **$2.26** against **$1.91** for last month's print repeated,
**$1.86** for the same calendar month a year earlier and **$2.19** for the
expanding mean -- **above all three**, where on the 25-month panel it was
beneath all three. The model did not change; the window did. A single flat
line at the model's own average of +$2.18 scores **$2.17** and still beats
the model, which is the part that did not move. On RMSE the model loses to
all three as well, $2.91 against $2.50, $2.44 and $2.88. Per horizon the MAE
beats a baseline exactly once in eighteen comparisons: persistence at h=4,
by seven cents.

THREE THINGS THAT BOUND IT, ALL MEASURED
----------------------------------------
**The sample is 26 delivery months, not 141 pairs.** The pairs overlap: a
month is scored once per horizon that reaches it, 2024-12 by six origins.
108 origin-horizon pairs were once treated as 108 independent observations
elsewhere in this project and inflated a t-statistic to -2.06, so the pooled
block states its effective `n` as 26.

**$2.26 is well above the unconditional level, not at it.** Realised Waha
over these 26 months has an sd of **$1.98**, so a forecast knowing only the
window's own mean would score about 0.8 x sd = **$1.58**, and the realised
mean absolute deviation about that mean is **$1.45**. The model scores 1.43
times the first of those: it comes in under none of the four, where on the
shorter panel it came in under the three a trader could have run and not
under the one nobody could.

**The margin that used to look interesting is gone, and it was always
thin.** On the 25-month panel the widest MAE margins over persistence were
+$2.06 and +$2.29, at h=5 and h=6, on seven and six observations. At 22 and
21 pairs those same horizons are -$0.11 and -$0.26. Three separate
statistics that rested on six or seven long-horizon observations all
reverted to nothing when the sample reached twenty.

WHERE IT MISSES, AND IT IS NO LONGER ONE STRETCH OF THE PANEL
--------------------------------------------------------------
All **49** misses are the model pricing a month ABOVE what printed, and they
come from 18 of the 26 origins across 14 delivery months. On the 25-month
panel there were 16, all from the five earliest origins and concentrated in
three months, which read as a bad patch of history. It is not a patch. It is
a **level error of $2.09** applied to everything: the bias is positive at
every horizon, $1.96 to $2.20, and the median absolute error is $2.035
against that bias of $2.0866. The model does not price one stretch of
history too high; it prices all of it too high by two dollars.

So the curve is also not one model across these origins. The utilisation
slope runs 23.36 to 45.29 across the 26 fitted windows -- a 1.94x swing,
down from 4.7x on the shorter panel -- and the summer coefficient changes
SIGN across them, running -1.387 to +0.856 and coming out positive at 18 of
the 26, summer making binding MORE likely, which is the reverse of the
mechanism the term exists for.

WHAT IS STILL OPTIMISTIC
------------------------
The TRAINING panel is not point-in-time: both fits see `monthly_panel()`'s
utilisation for the months before the origin, which is the nov26 release's
estimate of that history rather than what was on the screen. An estimate of
the past leaks far less than a forecast taken from the future, and it is
still a leak. And the magnitude comparison carries a flat $3.00 Henry Hub
where persistence and the seasonal naive inherit whatever Henry Hub actually
did; netting that out needs the monthly Henry Hub history `price.py` says
this repo does not have.

`validated` stays false.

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

Measured: the model calls **28 of 54** correctly against persistence's **26
of 54**, 0.5185 against 0.4815. That is a margin of two months on 54 paired
observations, well inside one standard error, and both shares are a coin.
On the 25-month panel it was 15 of 23 against 12 of 23 -- 0.652 against
0.522 -- which read as a small edge; at twice the sample it is not there.
Ahead, not demonstrated, and barely ahead: this is still the only statistic
in the file that prefers the seasoned curve at all, and it now prefers it by
almost nothing.

AND WHY `n` IS SMALLER THAN THE NUMBER OF SCORED PAIRS LOOKS
-------------------------------------------------------------
A scar from elsewhere in this project: 108 origin-horizon pairs were treated
as 108 independent observations when they were 18 delivery months seen at 6
overlapping horizons, which inflated a t-statistic to -2.06 while no single
horizon reached significance on its own. `sign_accuracy` returns `n`, and `n`
is the count of scored one-month changes -- one horizon only, never pooled
across horizons, and at most `len(panel)` because a change needs two months.
Adjacent
changes still share an endpoint, which makes them negatively correlated
rather than independent; that is stated in the result's `note` and is the
reason no p-value is computed here.

THE 2024-11 OUTLIER IS IN THE OUTPUT ON PURPOSE
-----------------------------------------------
That month printed **44.4% negative days at 74.2% utilisation**, where the
fitted curve expects 4.3% -- ten times its own expectation, and twice the
ratio the 25-month fit gave at 8.4%. (The plan quotes 0.5%; that figure does
not reproduce on this panel for a non-summer month at that utilisation, and
the measured 4.3% is what the per-month row carries.) Nothing in this model
explains it, and no hypothesis has been tested. On the 56-month panel the
month is OUTSIDE the band -- it prints -$0.12 against a p05 of +$0.54 -- so
it is one of the six misses rather than a contained embarrassment, which is
the one way this particular reading got better. `coverage` emits one row per
month
carrying the model's `q` beside the realised share precisely so that the
month stays visible in the output rather than being averaged into a headline
share. A gate that hides its worst case is worse than one that fails.
"""
from __future__ import annotations

import dataclasses
import datetime
import functools

import numpy as np
import pandas as pd

import congestion
from congestion import QFit
from congestion import fit as fit_congestion
from dispersion import OVERDISPERSION
from price import PATHS, BasisFit, fit_basis, simulate

# The two sibling components the point-in-time utilisation is rebuilt from,
# reached through `congestion`'s own handles rather than spec-loaded a second
# time. `congestion._load_sibling_component` execs the file under a private
# name, so loading `pricing/supply/fetch.py` again here would create a SECOND
# module object with its own `lru_cache`, re-parsing every STEO workbook this
# backtest touches (11 releases at ~1.6s each) and leaving two caches that
# disagree about what is current. One load, one cache, one series.
supply_fetch = congestion.supply_fetch
capacity = congestion.capacity

#: The nominal interval the fan is quoted on, in percent. 90 rather than 95
#: because the tails of this fan are the panel's bootstrapped residuals --
#: 56 of them: the p02 and p98 are order statistics of a sample that small,
#: so a 95% band would be scoring the model on the two most poorly measured
#: numbers it produces.
COVERAGE_BAND = 90

#: The share of months that must fall inside the band for the component to
#: claim validation. Deliberately far below the nominal 0.90: on 56 months
#: the binomial sd of a perfectly calibrated 90% band is 0.040 -- 2.2 months
#: -- so a 0.90 bar would fail a correct model about one run in two. On the
#: 25-month panel that sd was 0.06 and the gate cleared this bar by half a
#: month; it now clears it by 10.8, which is a reason to trust the bar less
#: rather than the model more. See the module docstring and `_discrimination`
#: for what the threshold can and cannot distinguish -- it is a floor against
#: a catastrophically narrow fan, not a calibration test.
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
#: the last bit, and 28 of these 56 months printed no negative day at all.
#: Those months still carry different prices and different residuals, so the
#: swap is caught by `REFERENCE_TOL` instead. Neither check is a fingerprint;
#: the stronger fix is for `BasisFit` to record the panel it was fitted on,
#: which lives in `price.py` and not here.
FIT_TOL = 1e-9

#: The smallest expanding-window training size `out_of_sample` will forecast
#: from.
#:
#: 14 WAS the first size `congestion.fit` would serve: on the 25-month panel
#: the 10-, 11-, 12- and 13-month windows all produced a NEGATIVE utilisation
#: slope (-37.617, -45.852, -13.708, -20.532), congestion falling as the
#: pipes fill, and the fit's own sign guard refused them. So the number was
#: forced, not chosen.
#:
#: On the 56-month panel it is no longer forced. Every window from 10 months
#: up now fits with a positive slope, because the panel starts in 2022 when
#: utilisation ran near 59% and so spans a real range rather than one level.
#: 14 is therefore a floor this module ships, and what actually bounds the
#: scored sample is the STEO archive: `jun24` is the first release carrying
#: the Permian breakout, which refuses every origin before 2024-06
#: regardless of how much training data precedes it. `min_train_note` states
#: whichever of the two is binding at run time rather than asserting it here.
MIN_TRAIN = 14

#: The lowest `min_train` `out_of_sample` will accept at all. Below 6 months
#: the fit has fewer than three residual degrees of freedom against its three
#: coefficients, so a refusal there says more about the arithmetic than about
#: the data -- on the 25-month panel 4 and 5 months refused for the same
#: negative-slope reason 10 through 13 did, and on this one 10 through 13 all
#: fit with a positive slope (+8.085 at 10 months, +35.672 at 13), so the
#: comparison no longer holds and only the degrees-of-freedom argument does.
#: It is a floor on the ARGUMENT, not the window the sweep starts at: the
#: shipped sweep fits only the windows it forecasts from, which is why
#: `refused_windows` carried 10-13 at `min_train=10` on the 25-month panel.
#: On the 56-month panel the negative-slope refusal does not fire at any
#: window size, and `refused_windows` instead carries the origins whose STEO
#: release predates the Permian breakout.
MIN_CANDIDATE_TRAIN = 6

#: The horizons scored, in months ahead of the origin. 1 through 6 because
#: THE TRADED INSTRUMENT IS A CALENDAR SPREAD: a position in the 2-6 month
#: part of the curve is the thing this model would be used for, and a backtest
#: that measures only the month after the origin measures the one horizon
#: nobody trades. Horizon 1 is kept because it is the figure the previous
#: version published alone, and it is the single horizon the free baseline
#: wins.
HORIZONS: tuple[int, ...] = (1, 2, 3, 4, 5, 6)

#: The fewest past errors the expanding debias in `_debias` will correct
#: from. A mean built on one or two errors is that pair's own noise moved onto
#: the next forecast, which would be measuring the correction rather than the
#: model; 5 is the first count at which the correction is a level rather than
#: a draw, and it costs the first origin's h=1..5 pairs (n = 46 of 51).
#:
#: It is a choice, not a measurement, and the figure is not sensitive to it:
#: MAE runs $2.61-$2.68 and RMSE $3.01-$3.08 for every minimum from 1 to 8.
DEBIAS_MIN_HISTORY = 5

#: Paths per fan in the holdout, against `price.PATHS` = 20,000 for a
#: published month. 141 origin-horizon pairs draw 141 fans where the
#: in-sample gate draws 56, and what is read off each one is a median and a
#: p05-p95 rather than the published percentiles.
#:
#: Measured across seeds 1, 2, 3, 7, 11 and 42: every coverage count and
#: every direction count is identical EXCEPT at horizon 5, where the
#: coverage count is 16 at seeds 2, 3 and 7 and 15 at 1, 11 and 42, and the
#: direction count moves with it, 11 against 10. On the 25-month panel every
#: count was stable and this docstring said so; one is not, and narrowing
#: the claim is cheaper than discovering it downstream. The MAEs are not
#: stable to the cent either: the pooled figure runs $2.2238 to $2.2587 over
#: those seeds and horizon 1 runs $2.26 to $2.28, a spread of $0.035 against
#: the shorter panel's $0.010 -- more pairs on one shared stream widens it.
#: That residual is a consequence of the common random numbers: one shared
#: stream removes the noise BETWEEN pairs, which is what makes the
#: per-horizon comparison clean, and leaves a common component in the level
#: that more paths shrink and more seeds do not. So every MAE here is quoted
#: to two decimals and no ranking is made on a margin of a cent. THE
#: VERDICTS do not move: all four `beats_*` flags are False at every one of
#: those seeds.
OOS_PATHS = 8_000

#: The residual pool is multiplied by this to rebuild a catastrophically
#: narrow fan, which is the one thing the coverage gate is demonstrably good
#: for: a floor. The first attempt at this component drew each day's binding
#: independently and published a p05-p95 of $1.30 against a realised span of
#: $8.92, scoring 4/25 = 16% on a 90% band.
#:
#: A quarter no longer REPRODUCES $1.30 -- on a residual pool with an sd of
#: $1.68 rather than $1.01 the same quarter gives about $1.91 -- so what it
#: reproduces is the construction and not the width. `discrimination` scores
#: it on every run and reports the share, because a gate that cannot show
#: the failure it was built to catch has not been shown to catch it.
NARROW_RESIDUAL_FACTOR = 0.25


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


def _discrimination(
    panel: pd.DataFrame,
    qfit: QFit,
    basisfit: BasisFit,
    rows: list[dict],
    *,
    rng: np.random.Generator,
    band: int,
    paths: int,
    overdispersion: float,
    threshold: float,
    hh_reference: float | np.ndarray | None,
    reference: np.ndarray,
    compare: bool,
) -> dict:
    """What this gate can and cannot tell apart, SCORED on this panel.

    Three claims used to live in the gate's `note` as prose, each measured
    once on the 25-month panel and then carried forward as a sentence: that
    an independent-day fan scores the same as the shipped one, that the
    seasonless `q` scores HIGHER, and that two at-the-edge months move the
    headline by two. On the 56-month panel all three moved and one of them
    changed sides, so the note published an ordering the code contradicted.
    They are measured here instead, every run, and the note reads off what
    comes back rather than asserting what came back last time.

    The two controls are run from a FRESH generator rebuilt from the
    caller's own SeedSequence -- the same trick `write_summary` uses for the
    holdout -- so each is the same seed as the headline rather than whatever
    the headline's own draws left in the stream. Without that the counts
    would not be comparable to the number they are being compared against.
    """
    inside = sum(row["inside"] for row in rows)
    at_edge = [row["month"] for row in rows if row["at_band_edge"]]
    edge_inside = [
        row["month"] for row in rows if row["at_band_edge"] and row["inside"]
    ]
    edge_outside = [
        row["month"] for row in rows
        if row["at_band_edge"] and not row["inside"]
    ]
    nominal = float(band) / 100.0
    out = {
        # The months whose realised print lands ON an edge of their own
        # band to the last representable bit, and therefore decide the
        # headline on a rounding rule rather than on anything the model did.
        "at_band_edge": at_edge,
        "at_band_edge_contained": edge_inside,
        "at_band_edge_missing": edge_outside,
        # The headline if every one of those were counted the other way.
        "alternative_inside": inside - len(edge_inside) + len(edge_outside),
        # One binomial sd of a perfectly calibrated band, in MONTHS, so the
        # ordering between two models can be read against the noise in it.
        "binomial_sd_months": round(
            float(np.sqrt(nominal * (1.0 - nominal) * len(rows))), 2
        ),
        "independent_day_inside": None,
        "independent_day_is_this_run": bool(overdispersion == 1.0),
        "seasonless_inside": None,
        "seasonless_refused": None,
        "narrow_fan_inside": None,
        "narrow_fan_width": None,
        "narrow_fan_factor": NARROW_RESIDUAL_FACTOR,
    }
    if not compare:
        return out
    if overdispersion == 1.0:
        out["independent_day_inside"] = inside
    else:
        out["independent_day_inside"] = coverage(
            panel, qfit, basisfit,
            rng=np.random.default_rng(rng.bit_generator.seed_seq),
            band=band, paths=paths, overdispersion=1.0, threshold=threshold,
            hh_reference=hh_reference, compare=False,
        )["inside"]
    try:
        seasonless = fit_congestion(panel.assign(summer=False))
    except ValueError as refusal:
        # A panel the seasonless fit refuses is a fact about the panel, and
        # it belongs in the artefact rather than in a traceback: the note
        # then says the control could not be run instead of quoting a number
        # from a panel this is not.
        out["seasonless_refused"] = " ".join(str(refusal).split())
    else:
        out["seasonless_inside"] = coverage(
            panel, seasonless, basisfit,
            rng=np.random.default_rng(rng.bit_generator.seed_seq),
            band=band, paths=paths, overdispersion=overdispersion,
            threshold=threshold, hh_reference=hh_reference, compare=False,
        )["inside"]

    # The floor the gate IS good for: the catastrophically narrow fan. The
    # reference has to be STATED here -- shrinking the residuals makes this
    # a hypothetical fan rather than a fit of this panel, so the recovery
    # from the fit's own residuals no longer lands on a constant and the
    # gate refuses it, which is exactly the check working.
    narrow = coverage(
        panel,
        qfit,
        dataclasses.replace(
            basisfit, residuals=basisfit.residuals * NARROW_RESIDUAL_FACTOR
        ),
        rng=np.random.default_rng(rng.bit_generator.seed_seq),
        band=band, paths=paths, overdispersion=1.0, threshold=threshold,
        hh_reference=reference, compare=False,
    )
    out["narrow_fan_inside"] = narrow["inside"]
    out["narrow_fan_width"] = round(
        float(
            np.mean([
                row["p_high"] - row["p_low"] for row in narrow["per_month"]
            ])
        ),
        4,
    )
    return out


def _coverage_note(
    months: int,
    inside: int,
    share: float,
    band: int,
    threshold: float,
    disc: dict,
) -> str:
    """The gate's own account of itself, computed from `disc`.

    Every figure here was a literal until the panel grew from 25 months to
    56 and three of them went false at once -- including the ordering
    between the shipped curve and the seasonless one, which REVERSED. A
    consumer reads this string out of `summary.json`, so it is assembled
    from the measurement rather than from memory, and the comparisons are
    worded as whichever way the counts actually came out.
    """
    parts = [
        f"IN SAMPLE: these are the months the curve and the basis line were "
        f"fitted on, and each month's own residual is one of the {months} "
        f"the fan resamples. The {threshold:.2f} threshold on a {band}% band "
        f"is a floor against a catastrophically narrow fan, not a "
        f"calibration test -- it cannot distinguish a well-calibrated fan "
        f"from one 30% too wide, and over-wide is the direction this fan "
        f"errs in."
    ]

    independent = disc["independent_day_inside"]
    seasonless = disc["seasonless_inside"]
    if independent is None and seasonless is None:
        parts.append(
            "The two controls that bound what this number may be quoted for "
            "-- an independent-day fan and the seasonless q -- were not "
            "scored on this run, so nothing here says what the gate can "
            "tell apart."
        )
    else:
        parts.append(
            "MEASURED LIMITS OF THE STATISTIC, both scored on this panel at "
            "this seed rather than quoted from the panel they were first "
            "measured on."
        )
    if independent is not None and not disc["independent_day_is_this_run"]:
        if independent == inside:
            parts.append(
                f"An independent-day fan -- the draw this component was "
                f"rebuilt to replace -- scores exactly the same "
                f"{independent}/{months} as the shipped one, so the gate "
                f"cannot see the error it exists to catch."
            )
        else:
            direction = "BELOW" if independent < inside else "ABOVE"
            parts.append(
                f"An independent-day fan -- the draw this component was "
                f"rebuilt to replace -- scores {independent}/{months} = "
                f"{independent / months:.4f}, {direction} the shipped "
                f"{inside}/{months} = {share:.4f} by "
                f"{months_phrase(abs(inside - independent))}, so on this panel the "
                f"gate does separate the two."
            )
    if seasonless is None and disc["seasonless_refused"]:
        parts.append(
            f"The seasonless control could not be scored: "
            f"{disc['seasonless_refused']}"
        )
    elif seasonless is not None:
        if seasonless > inside:
            ordering = (
                f"HIGHER than the shipped {inside}/{months} = {share:.4f}. "
                f"COVERAGE REWARDS VAGUENESS: a model that says anything "
                f"could happen is never caught out, and a statistic that "
                f"ranks a rejected model ABOVE the shipped one cannot be "
                f"evidence for any term in the fit."
            )
        elif seasonless == inside:
            ordering = (
                f"exactly the shipped {inside}/{months} = {share:.4f}. The "
                f"gate cannot separate the shipped curve from the rejected "
                f"one at all, so it is not evidence for any term in the fit."
            )
        else:
            gap = inside - seasonless
            sd = disc["binomial_sd_months"]
            ordering = (
                f"LOWER than the shipped {inside}/{months} = {share:.4f}, "
                f"which is the ordering the component's 'coverage rewards "
                f"vagueness' finding was built on RUNNING THE OTHER WAY. It "
                f"is still not evidence for the season term, and the "
                f"reversal is why: {months_phrase(gap)} on {months} is "
                f"{gap / sd:.1f} binomial standard error(s) of a perfectly "
                f"calibrated {band}% band ({sd} months), so the ranking is "
                f"inside noise read on its own terms, and a statistic that "
                f"put the rejected curve FIRST on the shorter panel and the "
                f"shipped one first here is measuring neither."
            )
        parts.append(
            f"The SEASONLESS q -- this component's documented expensive "
            f"error, which predicted -$2.41 where +$1.97 realised -- scores "
            f"{seasonless}/{months} = {seasonless / months:.4f}, {ordering}"
        )

    narrow = disc["narrow_fan_inside"]
    if narrow is not None:
        parts.append(
            f"WHAT IT DOES ESTABLISH IS A FLOOR, and that is the whole of "
            f"it: shrinking the residual pool to "
            f"{disc['narrow_fan_factor']:.0%} of its spread rebuilds a "
            f"catastrophically narrow fan -- a mean band of "
            f"${disc['narrow_fan_width']:.4f} -- and the gate reports "
            f"{narrow}/{months} = {narrow / months:.4f} and FAILS it. Read "
            f"the share as a floor against a known catastrophe, never as a "
            f"calibration certificate."
        )

    at_edge = disc["at_band_edge"]
    alternative = disc["alternative_inside"]
    if at_edge:
        named = ", ".join(at_edge)
        counted = (
            f"{len(disc['at_band_edge_contained'])} counted as contained and "
            f"{len(disc['at_band_edge_missing'])} as missing"
        )
        moves = abs(inside - alternative)
        tie = (
            f"AND THE HEADLINE ITSELF SITS A FLOATING-POINT TIE-BREAK AWAY "
            f"FROM A DIFFERENT ANSWER: {named} "
            f"{'sits' if len(at_edge) == 1 else 'sit'} exactly on an edge of "
            f"{'its' if len(at_edge) == 1 else 'their'} own band to the last "
            f"representable bit ({counted}), so counting an at-the-edge atom "
            f"the other way gives {alternative}/{months} = "
            f"{alternative / months:.4f} rather than {inside}/{months} = "
            f"{share:.4f}. That is structural, not a near miss -- where q is "
            f"essentially zero every path draws a share of zero, the fan IS "
            f"the {months}-residual pool shifted by the intercept and the "
            f"Henry Hub leg, and a month whose own residual is an extreme "
            f"order statistic of that pool must land on the edge of the band "
            f"it is being scored against. It STRENGTHENS the refusal to read "
            f"the gate as validation: the headline moves by "
            f"{months_phrase(moves)} on a rounding rule"
        )
        if seasonless is not None:
            tie += (
                f", against the {months_phrase(abs(inside - seasonless))} "
                f"that separate the shipped curve from the seasonless one this "
                f"statistic is being asked to rank it against."
            )
        else:
            tie += "."
        parts.append(tie)
    else:
        parts.append(
            f"AND NO MONTH LANDS ON AN EDGE OF ITS OWN BAND on this panel, "
            f"so the floating-point tie-break that moved the headline by two "
            f"months on the 25-month one does not arise here: "
            f"{inside}/{months} = {share:.4f} is the whole of it."
        )

    parts.append(
        f"No magnitude error is reported: {months} months, a regressor "
        f"extrapolated past its support and a settlement reference we do not "
        f"have cannot validate a level."
    )
    return " ".join(parts)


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
    compare: bool = True,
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
    independent-day draw this component was rebuilt to replace, and a gate
    that cannot reproduce the failure it was built to catch has not been
    shown to catch it.

    `compare` RUNS that control, and the seasonless one beside it, and puts
    both counts in `discrimination` and in `note`. They used to be prose --
    "an independent-day fan scores the same 18/25", "the seasonless q scores
    HIGHER, 21/25" -- measured once on a 25-month panel and then carried as
    a sentence. Both figures moved when the panel grew and one of them
    changed sides, so the note now scores the two alternative models here,
    on the panel in front of it, and states whichever ordering it finds. It
    is three fans instead of one; it is also the only way the sentence stays
    true. Set it False in the two recursive calls, and nowhere else.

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
        # Measured on the UNROUNDED edges, because the whole point of the
        # tie-break is that it is decided below the fourth decimal: a month
        # whose own residual is an extreme order statistic of the pool its
        # fan resamples lands ON the edge rather than near it.
        at_edge = min(abs(realised - low), abs(realised - high)) < 1e-9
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
                "at_band_edge": bool(at_edge),
            }
        )

    inside = sum(row["inside"] for row in rows)
    share = round(inside / len(rows), 4) if rows else 0.0
    spread = reference.max() - reference.min()

    # THE TWO CONTROLS, SCORED RATHER THAN REMEMBERED. Both were sentences
    # in this note for three commits, measured once on a 25-month panel; one
    # of the two changed sides when the panel grew and the sentence did not.
    # A fresh generator rebuilt from the caller's own SeedSequence, so each
    # control is the same seed as the headline rather than whatever the
    # headline's draws left behind -- and so the three counts are comparable.
    discrimination = _discrimination(
        panel, qfit, basisfit, rows,
        rng=rng, band=band, paths=paths, overdispersion=overdispersion,
        threshold=threshold, hh_reference=hh_reference, reference=reference,
        compare=compare,
    )
    return {
        "months": len(rows),
        "inside": inside,
        "share": share,
        "band": band,
        "threshold": threshold,
        "passes": bool(share >= threshold),
        "paths": paths,
        "overdispersion": overdispersion,
        # What the gate can and cannot tell apart, measured on this panel
        # rather than quoted from the last one. `note` reads off these.
        "discrimination": discrimination,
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
        "note": _coverage_note(
            len(rows), inside, share, band, threshold, discrimination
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


def _min_train_note(min_train: int, panel: pd.DataFrame, refused: list[dict]) -> str:
    """Why the window starts where it does, measured rather than asserted.

    This note used to be a hard-coded sentence naming the slopes that
    refused the 12- and 13-month windows. Those slopes were real on the
    25-month panel and are false on the 56-month one, where every window
    fits -- so the sentence became a published claim that the code
    contradicted. It is derived now, and says whichever constraint is
    actually binding.
    """
    archive = [row for row in refused if "predates" in row["reason"]]
    slope = [row for row in refused if "congestion falling" in row["reason"]]
    parts = [
        f"min_train = {min_train} over a {len(panel)}-month panel, leaving "
        f"{len(panel) - min_train} candidate windows."
    ]
    if slope:
        sizes = ", ".join(str(row["train_months"]) for row in slope)
        parts.append(
            f"`congestion.fit` refuses {len(slope)} of them ({sizes} months "
            f"of training) for a negative utilisation slope -- congestion "
            f"falling as the pipes fill -- so for those the window size is "
            f"the binding constraint."
        )
    else:
        parts.append(
            f"`congestion.fit` serves every one of them, so the window size "
            f"is NOT the binding constraint: it was on the 25-month panel, "
            f"where 10 through 13 months all produced a falling slope, and "
            f"it is not here."
        )
    if archive:
        through = [row["trained_through"] for row in archive]
        parts.append(
            f"What bounds the scored sample is the STEO archive: "
            f"{len(archive)} window(s), {through[0]} through {through[-1]}, "
            f"are refused because the release current at that origin "
            f"predates {supply_fetch.FIRST_PERMIAN_RELEASE!r}, the first one "
            f"carrying the Permian breakout. No amount of training data "
            f"recovers them -- the vintage does not exist."
        )
    return " ".join(parts)


@functools.lru_cache(maxsize=4)
def _archived_releases(today: datetime.date) -> frozenset[str]:
    """The STEO releases whose workbooks carry the Permian breakout."""
    return frozenset(supply_fetch.permian_vintages(today))


@functools.lru_cache(maxsize=64)
def _marketed_as_of(release: str) -> pd.Series:
    """Permian marketed gas, Bcf/d, as one STEO release saw it.

    Cached per release because the holdout asks each of 11 releases for up to
    six delivery months, and `supply_fetch` memoises the parsed workbook but
    not the extracted series.
    """
    return supply_fetch.steo_series(supply_fetch.MARKETED_GAS, release=release)


@functools.lru_cache(maxsize=512)
def _capacity_level(month: str, today: datetime.date) -> float:
    """Takeaway capacity for one month, Bcf/d, from the survey as of `today`.

    NOT point-in-time, and it does not need to be: `capacity.monthly` is a
    step function walked outward from one measured anchor by dated in-service
    additions, so a month's level is a fact about announced pipelines rather
    than a forecast that gets revised. The forecast leg of utilisation is the
    production numerator, which is what `point_in_time_utilisation` vintages.
    """
    series = capacity.monthly(month, month, today=today)
    return float(series.iloc[0])


def release_at(origin: str | pd.Period) -> str:
    """The STEO release a forecaster standing at the end of `origin` had.

    `current_release` resolves the release name for the month containing a
    date, so the end of the origin month is the right date: a forecaster
    working on the last day of 2025-11 had the `nov25` release and not
    `dec25`.
    """
    return supply_fetch.current_release(
        pd.Period(origin, freq="M").end_time.date()
    )


def point_in_time_utilisation(
    origin: str | pd.Period,
    delivery: str | pd.Period,
    *,
    today: datetime.date = congestion.CAPACITY_SURVEY_DATE,
) -> float:
    """Utilisation for `delivery` as the release current at `origin` saw it.

    **This function is the whole correction.** `monthly_panel()` builds
    utilisation from `congestion.STEO_RELEASE` -- nov26, near-final data --
    for every month including ones that were still forecasts at the origin.
    Scoring a forecast of 2026-04 made in 2025-12 against nov26's view of
    2026-04 supply is look-ahead: the number did not exist in 2025-12, and
    what did exist was dec25's FORECAST of 2026-04, which is what this
    returns.

    The arithmetic is `monthly_panel`'s own, deliberately rebuilt here from
    the same two components rather than reading a saved panel column, so the
    regression's denominator and the holdout's cannot drift apart:

        (marketed * DRY_FACTOR - local demand - net storage) / takeaway

    Measured on the 141 scored pairs, the point-in-time number differs from
    the final vintage by **0.0227 on average and 0.0745 at worst**, and the
    worst case is not cosmetic: 2026-08 seen from the mar26 release is 79.0%
    against the final 86.4%, which is the difference between a `q` of 0.103
    and one of 0.652. The `vintage` note finds that pair at run time rather
    than naming one, because the worst case moved month, origin and horizon
    when the panel grew and the sentence describing it did not.
    """
    release = release_at(origin)
    marketed = _marketed_as_of(release)
    period = pd.Period(delivery, freq="M")
    if period not in marketed.index:
        raise ValueError(
            f"release {release!r} -- the one current at origin "
            f"{pd.Period(origin, freq='M')} -- does not carry {period}, so "
            f"there is no forecast of that month's supply that origin could "
            f"have read. Filling it from a later release is the look-ahead "
            f"this function exists to remove."
        )
    dry = float(marketed[period]) * supply_fetch.DRY_FACTOR
    local_demand, net_storage = _local_balance_before(str(pd.Period(origin, freq="M")), period.month)
    return (dry - local_demand - net_storage) / _capacity_level(str(period), today)


@functools.lru_cache(maxsize=256)
def _local_balance_before(origin: str, calendar_month: int) -> tuple[float, float]:
    """Local demand and net storage for a future month, as of `origin`.

    The delivery month has not happened at the origin, so there is nothing
    to observe: what an origin HAS is the demand and storage components'
    history through that month. This takes the mean of the same calendar
    month across every month strictly before the origin, which is the
    seasonal level a forecaster standing there would have used, and falls
    back to the whole prior mean when that calendar month has not come
    round yet.

    This replaced `congestion.LOCAL_DEMAND_BCF_D`, a flat 1.8 Bcf/d. The
    constant made this function trivially point-in-time by making it
    constant, which is not the same as correct: over the panel the real
    series runs 1.30 to 1.87.

    **This is TRAINING point-in-time, not VINTAGE point-in-time, and the two
    are different claims.** Only months before the origin are used, so no
    future month leaks in. But the values are the latest vintage's estimate
    of those months rather than the vintage on the screen at the time,
    because the R/C/I and field-use component is a transformation of the
    current EIA release with no archive behind it. `pricing/balance_history.py`'s
    `contaminated_inputs()` names that, and `out_of_sample`'s note repeats
    it beside the training-panel leak it already declared.
    """
    origin_period = pd.Period(origin, freq="M")
    balance = congestion.history.monthly_balance(
        congestion.BALANCE_START, congestion.BALANCE_END
    )
    months = pd.PeriodIndex(balance["month"], freq="M")
    before = balance[months < origin_period]
    if before.empty:
        raise ValueError(
            f"no published balance month precedes origin {origin}, so there "
            f"is no demand level that origin could have used. The panel "
            f"starts at {congestion.BALANCE_START}."
        )
    before_months = pd.PeriodIndex(before["month"], freq="M")
    seasonal = before[before_months.month == calendar_month]
    source = seasonal if not seasonal.empty else before
    return (
        float(source["local_demand"].mean()),
        float(source["net_storage"].mean()),
    )


def _mae(rows: list[dict], key: str) -> float:
    """Mean of the per-row absolute errors, as reported.

    Averaged over the ROUNDED per-row figures, following `sign_accuracy` and
    the old `out_of_sample`: a headline has to be recomputable from the rows
    in front of a reader rather than taken on hidden digits.
    """
    return round(float(np.mean([row[key] for row in rows])), 4)


def _month_ordinal(label: str) -> int:
    """`2026-04` to a month count, for ordering the debias history."""
    year, month = label.split("-")
    return int(year) * 12 + int(month)


#: The three baselines every MAE and RMSE in this module is quoted against,
#: as `(field prefix, how a reader should think of it)`. Named once so that
#: the verdict sentences below cannot drift out of step with the numbers
#: beside them: the model used to beat all three on MAE and now loses to all
#: three, and the strings that said so were literals.
IMPLEMENTABLE: tuple[tuple[str, str], ...] = (
    ("persistence", "last month's print repeated"),
    ("seasonal_naive", "the same calendar month a year earlier"),
    ("expanding_mean", "the expanding mean of the training months"),
)


def usd(value: float) -> str:
    """A signed dollar figure with the sign OUTSIDE the dollar sign.

    `f"${x:+.2f}"` prints `$+2.18` and `$-0.45`, which is not how anyone
    writes money and is how the sign gets lost when a reader skims. One
    helper, because these strings quote a dozen signed levels and the
    convention has to be the same in all of them.
    """
    return f"{'-' if value < 0 else '+'}${abs(value):.2f}"


def months_phrase(count: int) -> str:
    """`1 month` / `3 months`, so the notes do not print `month(s)`."""
    return f"{count} month" + ("" if abs(count) == 1 else "s")


def _beaten(block: dict, measure: str) -> list[str]:
    """Which of the three implementable baselines `block` comes in under."""
    return [
        name for name, _ in IMPLEMENTABLE
        if block[measure] < block[f"{name}_{measure}"]
    ]


def baseline_verdict(block: dict, measure: str) -> str:
    """`beneath all three` / `above all three` / `beneath only the ...`.

    The sentence, not just the number. "On that one statistic the model is
    beneath all three" was a literal in `validated_reason`, in two notes
    here and in the README; the panel grew and the model started losing to
    all three while every one of those strings went on saying it won. So
    the comparison is made here, from the figures the same block publishes,
    and worded whichever way it comes out.
    """
    beaten = _beaten(block, measure)
    if len(beaten) == len(IMPLEMENTABLE):
        return "BENEATH all three"
    if not beaten:
        return "ABOVE all three, losing to every one of them"
    return "beneath only the " + " and the ".join(
        name.replace("_", " ") for name in beaten
    )


def horizons_lost(per_horizon: list[dict], name: str, measure: str) -> str:
    """Where a baseline beats the model, horizon by horizon, as a phrase."""
    lost = [
        row["horizon"] for row in per_horizon
        if row[measure] >= row[f"{name}_{measure}"]
    ]
    if not lost:
        return "at no horizon"
    if len(lost) == len(per_horizon):
        return f"at every one of the {len(per_horizon)} horizons"
    listed = ", h=".join(str(h) for h in lost)
    return f"at {len(lost)} of the {len(per_horizon)} horizons (h={listed})"


def _diagnostics(subset: list[dict]) -> dict:
    """Everything the MAE does not say, on one subset of scored pairs.

    **This function exists because MAE alone was the overstatement.** For
    three commits `out_of_sample` reported four MAEs and nothing else, and on
    that table the model beat all three implementable benchmarks pooled --
    $2.34 against $3.23, $2.78 and $2.51 on the 25-month panel -- which was
    published as the result. It was arithmetically true and materially
    misleading, and on 56 months the same table says the opposite: **$2.26
    against $1.91, $1.86 and $2.19**, beneath none of them. The diagnostics
    said the same thing throughout, which is the argument for them. The
    predictions correlate with the outcomes at **+0.14** pooled, positively
    but negligibly at all six horizons; R2 is **-1.07**, worse than a flat
    line at the realised mean; the RMSE **$2.91** is above the realised
    series' own sd of $2.03; and sd(predicted) is **$0.56** against
    sd(realised) $2.03. The model emits a near-constant level, and a
    near-constant level is what the MAE column was measuring in both
    directions.

    So these ship ALONGSIDE the MAEs, permanently and at every level the MAEs
    are reported at. MAE is the one error measure a constant forecast can win
    on a series like this, and a result that reports only the statistic the
    model happens to win is not a result.

    THE TWO MEASURES AGREE NOW, AND THE DISAGREEMENT IS STILL THE LESSON
    ---------------------------------------------------------------------
    On the 25-month panel the model beat the expanding mean on MAE ($2.3374
    against $2.5060) and LOST to it on RMSE ($3.2369 against $3.0515), at
    five of the six horizons -- MAE forgives the large errors RMSE does not.
    On 56 months it loses on both ($2.2552 against $2.1927; $2.9052 against
    $2.8775), so the disagreement has closed from the side that was never
    the favourable one. Both comparisons are still reported from the same
    rows, because a measure that agrees today is not evidence that one
    measure would have done.

    CONSTRUCTION
    ------------
    Computed from the per-pair rows' ROUNDED `predicted_price` and
    `realised_price`, following `_mae`: every figure here is recomputable
    from the rows in `summary.json` rather than resting on hidden digits.

    `correlation`, `r2` and the skill scores are `None` rather than NaN where
    they are undefined -- a single pair, a constant realised series, a
    benchmark with zero RMSE -- because `summary.json` has to stay parseable
    JSON and a NaN there is a consumer's crash rather than a missing value.

    `sd_realised` is taken over the pairs in the subset, not over the distinct
    delivery months, so it is the sd of exactly the numbers the RMSE above it
    was computed against. Pooled that double-counts the overlapping months and
    gives $2.0281 against the $1.9769 `realised_sd` takes over the 26 distinct
    months -- five cents apart here against seven ten-thousandths on the
    25-month panel, which is why `realised_sd_note` computes the gap instead
    of asserting the two are the same number.
    """
    predicted = np.array([row["predicted_price"] for row in subset], dtype=float)
    realised = np.array([row["realised_price"] for row in subset], dtype=float)
    error = predicted - realised
    n = len(subset)

    model_rmse = float(np.sqrt(np.mean(error**2)))
    sd_predicted = float(np.std(predicted, ddof=1)) if n > 1 else 0.0
    sd_realised = float(np.std(realised, ddof=1)) if n > 1 else 0.0

    correlation: float | None = None
    if n > 1 and sd_predicted > 0.0 and sd_realised > 0.0:
        correlation = round(float(np.corrcoef(predicted, realised)[0, 1]), 4)

    # 1 - SSE/SST against the realised MEAN, which is what makes a negative
    # figure mean "worse than a flat line at the mean of the thing being
    # forecast" rather than merely "some error".
    r2: float | None = None
    total = float(((realised - realised.mean()) ** 2).sum())
    if total > 0.0:
        r2 = round(1.0 - float((error**2).sum()) / total, 4)

    def rmse_of(key: str) -> float:
        other = np.array([row[key] for row in subset], dtype=float)
        return float(np.sqrt(np.mean((other - realised) ** 2)))

    benchmarks = {
        "persistence": rmse_of("persistence_price"),
        "seasonal_naive": rmse_of("seasonal_naive_price"),
        "expanding_mean": rmse_of("expanding_mean_price"),
    }

    out = {
        "correlation": correlation,
        "r2": r2,
        "rmse": round(model_rmse, 4),
        "mse": round(model_rmse**2, 4),
        # Signed `predicted - realised`, so POSITIVE means the model priced
        # the month above what printed. Stated in the field's own
        # documentation because the opposite convention (`realised -
        # predicted`) is equally common and the sign is the whole content:
        # this model's bias is +$1.38, over-pricing, which is also the
        # direction all 16 coverage misses point in.
        "bias_me": round(float(error.mean()), 4),
        "mean_predicted": round(float(predicted.mean()), 4),
        "mean_realised": round(float(realised.mean()), 4),
        "medae": round(float(np.median(np.abs(error))), 4),
        "sd_predicted": round(sd_predicted, 4),
        "sd_realised": round(sd_realised, 4),
        # The negative R2 restated in dollars, which is the unit the MAE table
        # is read in: an RMSE above the sd of the series being forecast is
        # negative explanatory power by construction.
        "rmse_above_realised_sd": bool(model_rmse > sd_realised),
    }
    for name, value in benchmarks.items():
        out[f"{name}_rmse"] = round(value, 4)
        # 1 - model/benchmark, so positive is better than the benchmark and
        # the sign reads the same way the `beats_*` flags do.
        out[f"rmse_skill_{name}"] = (
            round(1.0 - model_rmse / value, 4) if value > 0.0 else None
        )
        out[f"beats_{name}_rmse"] = bool(model_rmse < value)
    return out


def _debias_note(
    bias: float,
    in_sample: dict,
    expanding_block: dict,
    point_in_time: dict,
    benchmark_mae: float,
    benchmark_rmse: float,
    sd_predicted: float,
) -> str:
    """Why removing the level bias is not a repair, worded from the numbers.

    This note used to assert its own conclusion -- "the two implementable
    variants are worse than just running the expanding mean on MAE" -- and
    then quote two figures that, on the 56-month panel, are both BETTER than
    the expanding mean it names. A sentence contradicting the numbers inside
    it is worse than no sentence, because a reader who checks stops trusting
    the ones they cannot check. So the MAE comparison is computed here and
    stated whichever way it comes out, and the load-bearing half -- that a
    location shift cannot move the correlation, and that R2 stays negative
    -- is the part that does not depend on it.
    """
    def against(block: dict, what: str) -> str:
        better = block["mae"] < benchmark_mae
        return (
            f"{block['mae']:.4f} {'BEATS' if better else 'is worse than'} "
            f"the expanding mean's {benchmark_mae:.4f} {what}"
        )

    implementable = [expanding_block, point_in_time]
    beaten = [b for b in implementable if b["mae"] < benchmark_mae]
    if len(beaten) == len(implementable):
        verdict = (
            f"BOTH implementable variants also come in under the expanding "
            f"mean on MAE -- {expanding_block['mae']:.4f} over the errors "
            f"generated so far (which still peeks at forecasts that have "
            f"not resolved) and {point_in_time['mae']:.4f} over the errors "
            f"whose delivery month had printed by the origin, against "
            f"{benchmark_mae:.4f}. That is not a rescue and it is the "
            f"clearest case in this block for why MAE is not the measure: "
            f"what the debias removes is a ${abs(bias):.2f} LEVEL error, so "
            f"the corrected series is a flat line at roughly the realised "
            f"mean, and a flat line at the realised mean is exactly the "
            f"thing R2 = 0 describes"
        )
    elif not beaten:
        verdict = (
            f"The two implementable variants are worse than just running "
            f"the expanding mean on MAE: {expanding_block['mae']:.4f} over "
            f"the errors generated so far (which still peeks at forecasts "
            f"that have not resolved) and {point_in_time['mae']:.4f} over "
            f"the errors whose delivery month had printed by the origin, "
            f"against {benchmark_mae:.4f}. The more honest the debias the "
            f"worse it scores, which is the direction a correction with "
            f"real information in it would not go"
        )
    else:
        verdict = (
            f"The two implementable variants split against the expanding "
            f"mean on MAE: {expanding_block['mae']:.4f} over the errors "
            f"generated so far (which still peeks at forecasts that have "
            f"not resolved) and {point_in_time['mae']:.4f} over the errors "
            f"whose delivery month had printed by the origin, against "
            f"{benchmark_mae:.4f}. The more honest the debias is the worse "
            f"it scores, which is the direction a correction with real "
            f"information in it would not go"
        )
    return (
        f"the model's errors average {bias:+.4f}, so removing the level "
        f"bias is the obvious repair, and it cannot rescue this for a "
        f"reason no single figure below carries: A DEBIAS IS A LOCATION "
        f"SHIFT, so it cannot change the correlation at all. `in_sample` "
        f"carries exactly the {in_sample['correlation']:+.4f} the raw model "
        f"does and the same ${sd_predicted:.2f} sd(predicted). R2 improves, "
        f"because the bias was a pure level error, and STAYS NEGATIVE in "
        f"all three variants: {in_sample['r2']:+.4f} with hindsight, "
        f"{expanding_block['r2']:+.4f} expanding, "
        f"{point_in_time['r2']:+.4f} point-in-time -- and the hindsight "
        f"figure is the one to read, because at {in_sample['r2']:+.4f} it "
        f"says that with the level error removed the model is a flat line "
        f"at the realised mean and no better. On MAE and RMSE the hindsight "
        f"debias ({against(in_sample, 'on MAE')} and "
        f"{in_sample['rmse']:.4f} against {benchmark_rmse:.4f} on RMSE) -- "
        f"stated rather than rounded into the argument -- and it is not a "
        f"forecast, since the correction is the mean of the errors being "
        f"corrected. {verdict}."
    )


def _debias(
    rows: list[dict],
    *,
    benchmark_mae: float,
    benchmark_rmse: float,
    sd_predicted: float,
) -> dict:
    """Does removing the level bias rescue it? Measured three ways. No.

    The model's errors average **+$2.0866** -- it prices these months above
    what printed, at every horizon -- so the obvious repair is to subtract
    that. Three versions, from the most generous to the only one a trader
    could have run:

    - **`in_sample`**: subtract the pooled bias from every prediction, using
      the whole sample to compute it. Not a forecast; the best case by
      construction. n=141, MAE **$1.5814**, RMSE **$2.0215**, R2
      **-0.0006**.
    - **`expanding`**: subtract the mean of the errors generated before this
      pair, requiring `DEBIAS_MIN_HISTORY`. n=136, MAE **$1.5753**, RMSE
      **$2.0733**, R2 **-0.0205**. This one STILL PEEKS and says so in
      `uses_unresolved_errors`: at origin k it averages the errors of
      forecasts for months that have not printed yet.
    - **`point_in_time`**: subtract the mean of the errors whose delivery
      month had already printed by the origin -- the same information set
      `persistence_price` uses. n=135, MAE **$1.7815**, RMSE **$2.3162**, R2
      **-0.2735**. The worst of the three, and the honest one.

    WHY NONE OF THEM IS A RESCUE, AND WHY THE MAE COLUMN IS NOT THE REASON
    -----------------------------------------------------------------------
    The claim this function was written to check was that all three come out
    "at or worse than the expanding mean". **That does not reproduce, and on
    this panel it does not reproduce three times over**: all three variants
    now come in under the expanding mean's $2.1927, where only `in_sample`
    did on the 25-month panel. The note states that comparison from the
    numbers rather than asserting a direction for it, because the sentence
    that asserted one outlived the measurement by a whole panel.

    The reason debiasing cannot rescue this is structural and is stronger
    than any of the nine numbers above. **A debias is a location shift, so
    it cannot change the correlation at all**: `in_sample` carries exactly
    the +0.1371 the raw model does, to the last digit, and sd(predicted) is
    unchanged at $0.5602. R2 improves because the bias was a pure level
    error, and the hindsight variant lands at **-0.0006** -- which is the
    sharpest statement available of what this model is. With the level error
    removed it is a flat line at the realised mean and no better, and a
    $1.58 MAE on a series whose mean absolute deviation is $1.45 is what
    that looks like in dollars.

    `expanding`'s correlation of +0.1778 is the one figure here that could
    be mistaken for a finding. It is not the model's: the correction varies
    by pair, so that number is the correlation of a model-plus-error-history
    composite on a different sample of 136, and the composite is still at R2
    -0.0205.
    """
    predicted = np.array([row["predicted_price"] for row in rows], dtype=float)
    realised = np.array([row["realised_price"] for row in rows], dtype=float)
    error = predicted - realised
    origin = np.array([_month_ordinal(row["origin"]) for row in rows])
    delivery = np.array([_month_ordinal(row["month"]) for row in rows])

    low = np.array([row["p_low"] for row in rows], dtype=float)
    high = np.array([row["p_high"] for row in rows], dtype=float)

    def scored(adjusted: np.ndarray, kept: np.ndarray, peeks: bool) -> dict:
        """One debias variant, with the R2 and the correlation beside the MAE.

        The MAE and the RMSE alone would repeat the mistake this whole
        function documents: a debias is a location shift, so the figures that
        say whether it added information are the correlation (it cannot
        change) and the R2 (it can, and which stays negative).
        """
        outcome = realised[kept]
        # The debiased prediction, recovered from the adjusted error it was
        # scored on: `adjusted = shifted - outcome` by construction.
        shifted = outcome + adjusted
        # And the shift itself, which the band moves by too.
        shift_applied = predicted[kept] - shifted
        total = float(((outcome - outcome.mean()) ** 2).sum())
        return {
            "n": int(kept.size),
            "mae": round(float(np.mean(np.abs(adjusted))), 4),
            "rmse": round(float(np.sqrt(np.mean(adjusted**2))), 4),
            "r2": (
                round(1.0 - float((adjusted**2).sum()) / total, 4)
                if total > 0.0
                else None
            ),
            "correlation": (
                round(float(np.corrcoef(shifted, outcome)[0, 1]), 4)
                if shifted.std() > 0.0 and outcome.std() > 0.0
                else None
            ),
            "uses_unresolved_errors": peeks,
            #: What the band does when the same shift is applied to it.
            #: This is the figure a consumer who brings their own
            #: directional view asks for: not whether the point estimate
            #: is good, but whether the published interval contains the
            #: outcome. Every raw miss is BELOW the band, so the interval
            #: is mis-centred rather than too narrow, and a location shift
            #: is exactly the repair for that -- while changing nothing
            #: about the correlation, as the docstring above insists.
            "band_coverage": round(
                float(
                    (
                        (outcome >= low[kept] - shift_applied)
                        & (outcome <= high[kept] - shift_applied)
                    ).mean()
                ),
                4,
            ),
        }

    def expanding(history) -> tuple[np.ndarray, np.ndarray]:
        adjusted, kept = [], []
        for i in range(len(rows)):
            past = history(i)
            if past.size < 1:
                continue
            kept.append(i)
            adjusted.append(error[i] - float(error[past].mean()))
        return np.array(adjusted, dtype=float), np.array(kept, dtype=int)

    # Generation order -- origin, then horizon within origin -- with a floor
    # on how many errors the correction may be built from.
    def generated_before(i: int) -> np.ndarray:
        past = np.arange(i)
        return past if past.size >= DEBIAS_MIN_HISTORY else past[:0]

    # The errors a forecaster AT THE ORIGIN actually had: a prior forecast is
    # resolved once its delivery month has printed, and prices through the
    # origin month are known (that is what `persistence_price` is).
    def resolved_by_origin(i: int) -> np.ndarray:
        return np.flatnonzero(delivery <= origin[i])

    everything = np.arange(len(rows))
    expanding_adjusted, expanding_kept = expanding(generated_before)
    pit_adjusted, pit_kept = expanding(resolved_by_origin)
    in_sample = scored(error - error.mean(), everything, True)
    expanding_block = scored(expanding_adjusted, expanding_kept, True)
    point_in_time = scored(pit_adjusted, pit_kept, False)
    return {
        "bias_removed": round(float(error.mean()), 4),
        "min_history": DEBIAS_MIN_HISTORY,
        "in_sample": in_sample,
        "expanding": expanding_block,
        "point_in_time": point_in_time,
        "r2_stays_negative": bool(
            in_sample["r2"] < 0.0
            and expanding_block["r2"] < 0.0
            and point_in_time["r2"] < 0.0
        ),
        "note": _debias_note(
            float(error.mean()),
            in_sample,
            expanding_block,
            point_in_time,
            benchmark_mae,
            benchmark_rmse,
            sd_predicted,
        ),
    }


def _skill_note(
    pooled: dict,
    per_horizon: list[dict],
    flat_line: float,
    flat_line_mae: float,
) -> str:
    """The holdout's verdict on itself, every clause of it computed.

    The clause this exists for used to read "NEGATIVE at four of the six
    horizons (+0.35, +0.10, -0.11, -0.26, -0.18, -0.04)" beside an
    interpolated pooled correlation. On the 56-month panel all six are
    POSITIVE, so the note contradicted the figure it was standing next to
    -- the one failure mode a diagnostics block cannot have, since its whole
    job is to be the sentence a reader trusts when the numbers look wrong.
    Every count, every sign and every comparison here is read off `pooled`
    and `per_horizon` at run time, and the wording follows whichever way
    they came out.
    """
    correlations = [
        row["correlation"] for row in per_horizon
        if row["correlation"] is not None
    ]
    negative = [c for c in correlations if c < 0.0]
    quoted = ", ".join(f"{c:+.2f}" for c in correlations)
    if not correlations:
        sign_clause = "no per-horizon correlation is defined on this sample"
    elif not negative:
        sign_clause = (
            f"POSITIVE at all {len(correlations)} horizons ({quoted}) and "
            f"small at every one of them -- a sign is not a skill, and "
            f"{max(correlations):+.2f} at its best explains "
            f"{100.0 * max(correlations) ** 2:.0f}% of the variance of the "
            f"month it is forecasting"
        )
    elif len(negative) == len(correlations):
        sign_clause = (
            f"NEGATIVE at all {len(correlations)} horizons ({quoted}): the "
            f"prediction moves against the outcome everywhere"
        )
    else:
        sign_clause = (
            f"NEGATIVE at {len(negative)} of the {len(correlations)} "
            f"horizons ({quoted})"
        )

    longest = per_horizon[-1] if per_horizon else None
    far = (
        f", and ${longest['sd_predicted']:.2f} at h={longest['horizon']}"
        if longest is not None else ""
    )

    mae_verdict = baseline_verdict(pooled, "mae")
    rmse_verdict = baseline_verdict(pooled, "rmse")
    mae_table = ", ".join(
        f"${pooled[f'{name}_mae']:.2f} for {how}"
        for name, how in IMPLEMENTABLE
    )
    flat_beats = [
        name for name, _ in IMPLEMENTABLE
        if flat_line_mae < pooled[f"{name}_mae"]
    ]
    if flat_beats == [name for name, _ in IMPLEMENTABLE]:
        flat_clause = (
            f"BETTER than the model's ${pooled['mae']:.2f} and better than "
            f"all three benchmarks, with no inputs and no fit"
        )
    elif flat_beats:
        flat_clause = (
            f"{'BETTER' if flat_line_mae < pooled['mae'] else 'worse'} than "
            f"the model's ${pooled['mae']:.2f}, and better than "
            + " and the ".join(
                ("the " if i == 0 else "") + n.replace("_", " ")
                for i, n in enumerate(flat_beats)
            )
            + ", with no inputs and no fit"
        )
    else:
        flat_clause = (
            f"{'BETTER' if flat_line_mae < pooled['mae'] else 'worse'} than "
            f"the model's ${pooled['mae']:.2f} though beneath none of the "
            f"three benchmarks, with no inputs and no fit"
        )
    expanding_losses = horizons_lost(
        per_horizon, "expanding_mean", "rmse"
    )
    return (
        f"NO DEMONSTRATED FORECASTING SKILL. The predictions carry no "
        f"information about the outcomes: correlation with realised "
        f"{pooled['correlation']:+.2f} over {pooled['pairs']} pairs, "
        f"{sign_clause}; R2 {pooled['r2']:+.2f}, worse than a flat line at "
        f"the realised mean; RMSE ${pooled['rmse']:.2f} ABOVE the realised "
        f"series' own sd of ${pooled['sd_realised']:.2f}. The model emits a "
        f"NEAR-CONSTANT LEVEL -- sd(predicted) "
        f"${pooled['sd_predicted']:.2f} against sd(realised) "
        f"${pooled['sd_realised']:.2f}{far} -- which is what the MAE table "
        f"beneath is a property of rather than a verdict from. ON MAE the "
        f"model is {mae_verdict}: ${pooled['mae']:.2f} against {mae_table}. "
        f"Measured, and the control that settles it: a single constant at "
        f"the model's own mean prediction of {usd(flat_line)} scores "
        f"${flat_line_mae:.2f}, {flat_clause}. ON RMSE, which does not "
        f"forgive the large errors, the model is {rmse_verdict}: "
        f"${pooled['rmse']:.2f} against "
        f"${pooled['persistence_rmse']:.2f} persistence, "
        f"${pooled['seasonal_naive_rmse']:.2f} seasonal naive and "
        f"${pooled['expanding_mean_rmse']:.2f} expanding mean, losing to "
        f"the expanding mean {expanding_losses} -- the same rows read with "
        f"the large errors no longer forgiven. It is also biased "
        f"{usd(pooled['bias_me'])}, pricing these months at "
        f"{usd(pooled['mean_predicted'])} where they averaged "
        f"{usd(pooled['mean_realised'])}, and removing that bias does not "
        f"rescue it (see `debias`)."
    )


def _pooled_note(
    pooled: dict,
    delivery_months: int,
    realised_sd: float,
    unconditional_mae: float,
    mean_abs_deviation: float,
    flat_line: float,
    flat_line_mae: float,
) -> str:
    """The pooled block's own caveat, with the MAE verdict computed.

    "On MAE the model is beneath all three implementable naive rules
    POOLED" was a literal sentence here. It is now false and the field
    beside it says so, so the sentence is assembled from `baseline_verdict` and the
    ceiling comparison is a ratio rather than the word "AT".
    """
    verdict = baseline_verdict(pooled, "mae")
    table = ", ".join(
        f"${pooled[f'{name}_mae']:.2f} for {how}"
        for name, how in IMPLEMENTABLE
    )
    ratio = (
        pooled["mae"] / unconditional_mae if unconditional_mae > 0.0 else 0.0
    )
    if ratio >= 1.05:
        ceiling = (
            f"${pooled['mae']:.2f} is {ratio:.2f} TIMES that level, well "
            f"above it"
        )
    elif ratio <= 0.95:
        ceiling = (
            f"${pooled['mae']:.2f} is {ratio:.2f} times that level, beneath "
            f"it"
        )
    else:
        ceiling = f"${pooled['mae']:.2f} is AT that level, not beneath it"
    return (
        f"READ `skill_note` FIRST. Correlation with realised is "
        f"{pooled['correlation']:+.2f}, R2 {pooled['r2']:+.2f} and RMSE "
        f"${pooled['rmse']:.2f} against a realised sd of "
        f"${pooled['sd_realised']:.2f}, so nothing below is evidence of "
        f"skill. Against the implementable naive rules POOLED the model is "
        f"{verdict} on MAE -- ${pooled['mae']:.2f} against {table} -- and "
        f"whichever way that table falls it is a property of a "
        f"near-constant forecast rather than a verdict: the flat line at "
        f"{usd(flat_line)} scores ${flat_line_mae:.2f} and "
        f"{'beats' if flat_line_mae < pooled['mae'] else 'does not beat'} "
        f"the model. It does not beat an idealised unconditional forecast "
        f"either. Realised Waha over these {delivery_months} months has an "
        f"sd of ${realised_sd:.2f}, so a forecast knowing only the window's "
        f"own mean would score about 0.8 x sd = ${unconditional_mae:.2f} in "
        f"MAE, and the realised mean absolute deviation about that mean is "
        f"${mean_abs_deviation:.2f}. {ceiling}."
    )


def _holdout_note(
    pooled: dict,
    per_horizon: list[dict],
    delivered: list[str],
    wanted: tuple[int, ...],
    paths: int,
    releases: list[str],
    vintage: dict,
    realised_sd: float,
    unconditional_mae: float,
    flat_line: float,
    flat_line_mae: float,
    min_train: int,
) -> str:
    """The block's headline, construction and bounds, all computed.

    Four literals in the sentence this replaces went false together when
    the panel grew: "negative at four of the six horizons", "beneath all
    three implementable baselines pooled", "$2.08 against $1.76" at h=1,
    and "the 0.70 bar the in-sample gate clears at 18/25 = 0.72". The last
    one is the instructive case -- this function cannot measure the
    in-sample gate, it refits at every origin and never fits the shipped
    curve -- so it now points at the field that does carry that number
    rather than restating a figure it is in no position to check.
    """
    correlations = [
        row["correlation"] for row in per_horizon
        if row["correlation"] is not None
    ]
    negative = [c for c in correlations if c < 0.0]
    if not correlations:
        sign_clause = "with no per-horizon correlation defined"
    elif not negative:
        sign_clause = f"and POSITIVE but negligible at all {len(correlations)} horizons"
    elif len(negative) == len(correlations):
        sign_clause = f"and negative at all {len(correlations)} horizons"
    else:
        sign_clause = (
            f"and negative at {len(negative)} of the {len(correlations)} "
            f"horizons"
        )
    longest = per_horizon[-1] if per_horizon else None
    far = (
        f", ${longest['sd_predicted']:.2f} at h={longest['horizon']}"
        if longest is not None else ""
    )
    mae_table = ", ".join(
        f"${pooled[f'{name}_mae']:.2f} {name.replace('_', ' ')}"
        for name, _ in IMPLEMENTABLE
    )
    per_horizon_clause = "; ".join(
        f"to {name.replace('_', ' ')} "
        f"{horizons_lost(per_horizon, name, 'mae')}"
        for name, _ in IMPLEMENTABLE
    )
    ratio = (
        pooled["mae"] / unconditional_mae if unconditional_mae > 0.0 else 0.0
    )
    return (
        f"THE MODEL HAS NO DEMONSTRATED FORECASTING SKILL ON THIS HOLDOUT. "
        f"Correlation between predicted and realised is "
        f"{pooled['correlation']:+.2f} over {pooled['pairs']} pairs "
        f"{sign_clause}; R2 is {pooled['r2']:+.2f}, worse than a flat line "
        f"at the realised mean; RMSE ${pooled['rmse']:.2f} is ABOVE the "
        f"realised series' own sd of ${pooled['sd_realised']:.2f}; and "
        f"sd(predicted) is ${pooled['sd_predicted']:.2f} against "
        f"sd(realised) ${pooled['sd_realised']:.2f}{far}. The model emits a "
        f"near-constant level. See `pooled.skill_note`. AGAINST THE THREE "
        f"IMPLEMENTABLE BASELINES POOLED it is {baseline_verdict(pooled, 'mae')} on "
        f"MAE -- ${pooled['mae']:.2f} against {mae_table} -- and that table "
        f"is "
        f"what a near-constant forecast does to those benchmarks rather "
        f"than a verdict either way: a single constant at "
        f"{usd(flat_line)} scores ${flat_line_mae:.2f} and "
        f"{'beats' if flat_line_mae < pooled['mae'] else 'does not beat'} "
        f"the model, and on RMSE the model is {baseline_verdict(pooled, 'rmse')} "
        f"(${pooled['rmse']:.2f} against "
        f"${pooled['persistence_rmse']:.2f} / "
        f"${pooled['seasonal_naive_rmse']:.2f} / "
        f"${pooled['expanding_mean_rmse']:.2f}), losing to the expanding "
        f"mean {horizons_lost(per_horizon, 'expanding_mean', 'rmse')}. "
        f"Per horizon the MAE loses {per_horizon_clause}. "
        f"THE CONSTRUCTION: {pooled['pairs']} origin-horizon pairs over "
        f"{len(delivered)} DELIVERY MONTHS ({delivered[0]} to "
        f"{delivered[-1]}), horizons {wanted[0]}-{wanted[-1]}, "
        f"{paths:,} paths, out of sample and point in time, from a "
        f"{min_train}-month minimum training window. At each origin both "
        f"fits are re-estimated on the months realised through it, and the "
        f"utilisation the forecast is driven by is the STEO release "
        f"published by then ({releases[0]} through {releases[-1]}) rather "
        f"than the panel's {congestion.STEO_RELEASE} -- the previous "
        f"version of this function used the final vintage for the month it "
        f"was forecasting, which was look-ahead, and it measured horizon 1 "
        f"alone. The point-in-time input differs from the final vintage by "
        f"{vintage['mean_abs_diff']} mean and {vintage['max_abs_diff']} max "
        f"in utilisation. THREE BOUNDS ON READING ANY OF IT AS A VERDICT. "
        f"The effective sample is {len(delivered)} delivery months, not "
        f"{pooled['pairs']} pairs, and they overlap heavily. The realised "
        f"sd over the window is ${realised_sd:.2f}, so an idealised "
        f"unconditional forecast scores about ${unconditional_mae:.2f} and "
        f"${pooled['mae']:.2f} is {ratio:.2f} times that. And the TRAINING "
        f"utilisation is still the {congestion.STEO_RELEASE} view of the "
        f"months before each origin -- an estimate of history, not a "
        f"forecast, but a residual optimism all the same. Coverage is "
        f"{pooled['inside']}/{pooled['pairs']} = {pooled['coverage']:.2f} "
        f"against the {COVERAGE_THRESHOLD:.2f} bar, which it "
        f"{'clears' if pooled['passes'] else 'FAILS'}; the in-sample gate "
        f"is scored against the same bar in the `coverage` block beside "
        f"this one, and that one is fitted on the months it scores. "
        f"`validated` stays false."
    )


def out_of_sample(
    panel: pd.DataFrame,
    *,
    min_train: int = MIN_TRAIN,
    horizons=HORIZONS,
    hh_forward: float = 3.00,
    paths: int = OOS_PATHS,
    rng: np.random.Generator,
    band: int = COVERAGE_BAND,
    today: datetime.date = congestion.CAPACITY_SURVEY_DATE,
) -> dict:
    """Refit at every origin and forecast 1 to 6 months out, point in time.

    At origin `k` the congestion curve and the basis line are fitted on
    `panel.iloc[:k + 1]` -- the months realised THROUGH the origin -- and the
    delivery month `k + h` is simulated from that fit and scored against
    `panel.iloc[k + h]["price"]`, a print the model has not seen.

    TWO THINGS THE PREVIOUS VERSION OF THIS FUNCTION GOT WRONG
    ----------------------------------------------------------
    **The input was look-ahead.** It fitted the coefficients point-in-time
    and then predicted the delivery month from `monthly_panel()`'s
    utilisation for that month, which comes from the nov26 STEO release --
    near-final data nobody had at the origin. Forecasting December from
    September needs September's FORECAST of December supply, from the release
    actually published by then, and that is what
    `point_in_time_utilisation` now supplies. It is not a rounding
    difference: 0.0227 mean and 0.0745 maximum absolute difference in
    utilisation over the 141 pairs, enough to move one `q` from 0.103 to
    0.652.

    **It was horizon 1 only.** The traded instrument is a calendar spread, so
    the horizons that matter are 2-6 months, and horizon 1 is where the free
    baseline wins by the widest margin of the six.

    WHAT IT MEASURES: NO DEMONSTRATED FORECASTING SKILL
    ---------------------------------------------------
    141 origin-horizon pairs over **26 distinct delivery months**, 2024-07
    to 2026-08. 16 origins are refused, not for want of training data but
    for want of a STEO vintage: `jun24` is the first archived release
    carrying the Permian breakout, so no origin before it has a
    point-in-time supply forecast to read. Per horizon, with each horizon's
    own `n` because they are not one sample, and with the correlation beside
    the MAE because the two must not be read apart:

        h    n   cover    corr   model   persist   seasonal   exp. mean
        1   26    0.65   +0.16   $2.28     $1.25      $1.92       $2.22
        2   25    0.60   +0.02   $2.35     $1.74      $1.90       $2.23
        3   24    0.58   +0.19   $2.25     $2.23      $1.83       $2.18
        4   23    0.61   +0.39   $2.26     $2.33      $1.83       $2.18
        5   22    0.73   +0.37   $2.21     $2.10      $1.82       $2.17
        6   21    0.76   +0.11   $2.18     $1.92      $1.83       $2.16

    **The predictions carry no information about the outcomes.** Pooled
    correlation **+0.1371** -- positive at all six horizons now, where it
    was negative at four of them on the 25-month panel, and negligible at
    every one of them. R2 **-1.0667**, worse than a flat line at the
    realised mean. RMSE **$2.9052** against a realised sd of **$2.0281**,
    which is negative explanatory power by construction. sd(predicted)
    **$0.5602** against sd(realised) $2.0281, and **$0.2305** at h=6, where
    the 21 forecasts span +$1.70 to +$2.56.

    Pooled coverage is 0.65. The MAE is **$2.2552** against **$1.9131**
    persistence, **$1.8573** seasonal naive and **$2.1927** expanding mean,
    so it comes in under NONE of them -- on the 25-month panel it came in
    under all three -- and per horizon it beats a baseline exactly once in
    eighteen comparisons, persistence at h=4 by $0.07.

    AND THE MAE TABLE IS A PROPERTY OF THE NEAR-CONSTANT LEVEL EITHER WAY
    ----------------------------------------------------------------------
    Measured, not argued: replace the model with a **single constant** equal
    to its own mean prediction of +$2.1844 and score that on the same pairs.
    MAE **$2.1743** -- better than the model's $2.2552 with no inputs, no
    fit and no correlation with anything. `pooled.flat_line_mae` carries it.
    The constant no longer beats all three benchmarks, only the expanding
    mean, and the reason is the series rather than the model.

    Waha's monthly basis over these 56 months is strongly PERSISTENT (lag-1
    autocorrelation +0.86, still +0.38 at lag 5 and +0.32 at lag 6), where
    over the 25 months it mean-reverted (+0.69, -0.10, -0.02). So
    persistence runs $1.25 to $2.33 across the horizons without decaying,
    and there is no window at the long horizons for a near-constant forecast
    to win in. On RMSE -- which does not forgive the large errors -- the
    model loses to all three, $2.9052 against $2.5007, $2.4406 and $2.8775,
    and to the expanding mean at five of the six horizons (skill +1.6%,
    -2.0%, -0.4%, -1.6%, -1.8%, -1.8%).

    It is also biased **+$2.0866**, pricing these months at +$2.1844 where
    they averaged +$0.0978, which is the direction all 49 coverage misses
    point in. `_debias` shows that removing it is not a repair: a location
    shift cannot change the correlation at all, and the hindsight variant's
    R2 of -0.0006 says that what is left is a flat line at the realised
    mean.

    AND THE CEILING ON READING ANY OF IT AS AN EDGE
    -----------------------------------------------
    Realised Waha over the 26 scored months has a standard deviation of
    **$1.98**, so a forecast knowing only the window's own mean would score
    about 0.8 x sd = **$1.58** in MAE, and the realised mean absolute
    deviation about that mean is **$1.45**. The model's $2.26 is 1.43 TIMES
    that level -- which is the same fact the flat-line control states more
    sharply, since a constant is exactly a forecast that knows only a level.

    The MAE margin that used to be concentrated at h=5-6 -- $2.06 and $2.29
    over persistence, on seven and six pairs -- is gone. At 22 and 21 pairs
    those horizons are -$0.11 and -$0.26.

    WHAT IS STILL OPTIMISTIC
    ------------------------
    The training panel is not point-in-time. `congestion.fit` and
    `price.fit_basis` see `monthly_panel()`'s utilisation for the months
    before the origin, which is the nov26 release's estimate of that HISTORY
    rather than what was on the screen at the time. An estimate of the past
    is a far smaller leak than a forecast taken from the future, and it is
    still a leak; removing it needs each origin's own release read for its own
    training months, which is 26 releases x up to 55 months of vintaged
    history this component does not assemble.

    CONSTRUCTION NOTES
    ------------------
    `hh_forward` must be a SCALAR, and it is both the reference the basis is
    fitted against and the forward every fan is simulated at -- the same
    number, because a fan centred on a different Henry Hub than its own fit
    is centred $3 away from the print it is scored against. Per-month
    references are refused until a monthly Henry Hub history exists.

    COMMON RANDOM NUMBERS, as in `publish.scenario_frame`: every pair's fan
    starts from the same generator state, so two pairs differ by their
    utilisation, their fit and their print count and never by stream
    position. It also makes the result independent of generation order, which
    is what makes a refused window harmless to everything after it. The
    caller's generator is left advanced exactly as if ONE fan had been drawn.

    `refused_windows` keeps its old behaviour and its old finding: a training
    window `congestion.fit` declines to serve is recorded with the guard's own
    message and scores nothing. At the shipped `min_train` it is EMPTY,
    because every window the horizons forecast from is 14 months or longer;
    at `min_train=10` it carries 10-13, where the fitted utilisation slope
    comes out negative, and the scored pairs are identical.
    """
    required = {"month", "util", "summer", "days", "price", "share"}
    missing = required - set(panel.columns)
    if missing:
        raise ValueError(
            f"panel is missing column(s) {sorted(missing)}; each origin "
            f"refits the curve and the basis line on the months through it "
            f"and simulates every horizon from that fit, so every column "
            f"`coverage` needs is needed here too, per origin."
        )
    if not 0 < band < 100:
        raise ValueError(
            f"band = {band} is not a central interval in percent. The fan is "
            f"quoted on {COVERAGE_BAND}%, and a band outside (0, 100) has no "
            f"percentiles to take."
        )

    stated = np.asarray(hh_forward, dtype=float)
    if stated.ndim != 0:
        raise ValueError(
            f"hh_forward has shape {stated.shape} and has to be a scalar "
            f"here. Every origin refits the basis on its own training "
            f"months, so a per-month reference would have to be sliced with "
            f"the panel; broadcasting one month's value across a training "
            f"window would fit each basis against a Henry Hub level that "
            f"never printed. Pass the scalar the panel's basis is taken "
            f"against."
        )
    reference = float(stated)

    wanted = sorted({int(h) for h in horizons})
    if not wanted:
        raise ValueError(
            "no horizons given, so there is nothing to forecast. The shipped "
            f"set is {list(HORIZONS)}: 2-6 months is the range a calendar "
            f"spread trades over and horizon 1 is the one the previous "
            f"version measured alone."
        )
    if wanted[0] < 1:
        raise ValueError(
            f"horizon {wanted[0]} is not a forecast: at horizon 0 the "
            f"delivery month is the last month of the training window, so "
            f"the fan would be scored against a print its own fit was "
            f"estimated on. That is the in-sample gate wearing the holdout's "
            f"name -- see `coverage`."
        )

    if not MIN_CANDIDATE_TRAIN <= min_train < len(panel):
        raise ValueError(
            f"min_train = {min_train} leaves no scored origin in a "
            f"{len(panel)}-month panel: an origin needs at least "
            f"{MIN_CANDIDATE_TRAIN} months of training through it and at "
            f"least one month ahead of it to score. The shipped value is "
            f"{MIN_TRAIN}, which is the first size `congestion.fit` accepts."
        )

    labels = _month_labels(panel)
    periods = [pd.Period(m, freq="M") for m in panel["month"]]
    index_of = {label: i for i, label in enumerate(labels)}
    prices = panel["price"].to_numpy(float)
    tail = (100.0 - float(band)) / 2.0

    origin_range = range(min_train - 1, len(panel) - 1)

    # The state every fan starts from -- common random numbers, as in
    # `publish.scenario_frame`. Captured and restored through the bit
    # generator's own `state` property rather than by spawning, so the whole
    # measurement is a function of the seed and the path count and not of the
    # order the pairs happen to be generated in.
    common = rng.bit_generator.state
    after_first: dict | None = None

    refused: list[dict] = []
    window_fits: list[dict] = []
    rows: list[dict] = []

    for k in origin_range:
        train_months = k + 1
        train = panel.iloc[:train_months]
        try:
            qfit = fit_congestion(train)
            basisfit = fit_basis(train, hh_reference=reference)
        except ValueError as refusal:
            # The guard's own message, collapsed to one line for the JSON. It
            # carries the slope it refused, which is the finding: an entry
            # saying only "the fit raised" would not tell a reader that
            # congestion came out FALLING as the pipes filled.
            refused.append(
                {
                    "train_months": train_months,
                    "trained_through": labels[k],
                    "origin": labels[k],
                    "horizons_lost": [h for h in wanted if k + h < len(panel)],
                    "scored": False,
                    "reason": " ".join(str(refusal).split()),
                }
            )
            continue

        release = release_at(periods[k])
        if release not in _archived_releases(today):
            # The panel now reaches back to 2022-01, where the published
            # balance starts. STEO's archive only carries the Permian
            # breakout from `jun24`, so an earlier origin has no vintage to
            # read and the workbook parser fails deep inside a sheet lookup.
            # Refusing it here puts the reason in `refused_windows` instead
            # of in a traceback, and keeps the scored sample the one the
            # headline is documented on.
            refused.append(
                {
                    "train_months": train_months,
                    "trained_through": labels[k],
                    "origin": labels[k],
                    "horizons_lost": [h for h in wanted if k + h < len(panel)],
                    "scored": False,
                    "reason": (
                        f"release {release!r} predates "
                        f"{supply_fetch.FIRST_PERMIAN_RELEASE!r}, the first "
                        f"STEO archive release carrying the Permian "
                        f"breakout, so this origin has no point-in-time "
                        f"supply forecast to read."
                    ),
                }
            )
            continue

        expanding_mean = float(train["price"].mean())
        window_fits.append(
            {
                "train_months": train_months,
                "trained_through": labels[k],
                "release": release,
                "slope": round(qfit.slope, 4),
                "summer_coef": round(qfit.summer_coef, 4),
                "half_bind_util": round(qfit.half_bind_util, 4),
                "pseudo_r2": round(qfit.pseudo_r2, 4),
                "basis_slope": round(basisfit.slope, 4),
            }
        )

        for h in wanted:
            j = k + h
            if j >= len(panel):
                continue

            # Same calendar month last year, or the seasonal baseline would be
            # measured on a different subset than the model -- which is not a
            # comparison. Refused loudly rather than averaged over whatever
            # is available: a benchmark quietly computed on 8 of 11 months
            # beside a model computed on 11 is how a wrong panel gets
            # published. Checked HERE, per scored pair, rather than over the
            # candidate delivery months up front, so that a window the fit
            # refuses -- which scores nothing -- cannot refuse the whole run
            # on a month it was never going to forecast.
            seasonal_label = str(periods[j] - 12)
            if seasonal_label not in index_of:
                raise ValueError(
                    f"the seasonal-naive baseline for {labels[j]} needs "
                    f"{seasonal_label}, the same calendar month one year "
                    f"earlier, and this panel starts at {labels[0]}. All "
                    f"four benchmarks are scored on exactly the pairs the "
                    f"model is scored on, so a panel that cannot supply one "
                    f"of them is refused rather than scored on a different "
                    f"sample than the headline."
                )

            util = point_in_time_utilisation(periods[k], periods[j], today=today)
            final_util = float(panel["util"].iat[j])
            summer = bool(panel["summer"].iat[j])
            days = int(panel["days"].iat[j])

            rng.bit_generator.state = common
            draws = simulate(
                util,
                summer,
                reference,
                qfit,
                basisfit,
                paths=paths,
                rng=rng,
                days=days,
                # Names the month in `dispersion`'s concentration warning, as
                # in the gate: a short month swapping its share distribution
                # is useless to a reader who cannot tell which one did it.
                label=labels[j],
            )
            if after_first is None:
                after_first = rng.bit_generator.state

            low, high = (
                float(x) for x in np.percentile(draws, [tail, 100.0 - tail])
            )
            predicted = float(np.median(draws))
            realised = float(prices[j])
            anchor = float(prices[k])
            seasonal = float(prices[index_of[seasonal_label]])
            call = float(np.sign(predicted - anchor))
            truth = float(np.sign(realised - anchor))
            rows.append(
                {
                    "origin": labels[k],
                    "month": labels[j],
                    "horizon": h,
                    "train_months": train_months,
                    # The release this forecast was allowed to read, which is
                    # the field a reader checks the look-ahead claim against.
                    "release": release,
                    "util": round(util, 4),
                    "final_vintage_util": round(final_util, 4),
                    "vintage_diff": round(util - final_util, 4),
                    "summer": summer,
                    "days": days,
                    # The q this origin's curve put on the utilisation it
                    # could see, beside the q the same curve would have put on
                    # the final vintage. The pair is the look-ahead, measured.
                    "q": round(qfit.q(util, summer), 4),
                    "final_vintage_q": round(qfit.q(final_util, summer), 4),
                    "slope": round(qfit.slope, 4),
                    "realised_share": round(float(panel["share"].iat[j]), 4),
                    "realised_price": round(realised, 4),
                    "predicted_price": round(predicted, 4),
                    "p_low": round(low, 4),
                    "p_high": round(high, 4),
                    "inside": bool(low <= realised <= high),
                    "abs_error": round(abs(predicted - realised), 4),
                    "persistence_price": round(anchor, 4),
                    "persistence_abs_error": round(abs(anchor - realised), 4),
                    "seasonal_naive_month": seasonal_label,
                    "seasonal_naive_price": round(seasonal, 4),
                    "seasonal_naive_abs_error": round(abs(seasonal - realised), 4),
                    "expanding_mean_price": round(expanding_mean, 4),
                    "expanding_mean_abs_error": round(
                        abs(expanding_mean - realised), 4
                    ),
                    "direction_correct": bool(call == truth and call != 0.0),
                }
            )

    if not rows:
        raise ValueError(
            f"no origin at or above {min_train} months of training produced "
            f"a fit, so there is nothing scored. The refusals were: "
            + "; ".join(
                f"{window['train_months']} months: {window['reason']}"
                for window in refused
            )
        )

    # The caller's generator is left as if ONE fan had been drawn, so `rng`
    # carries no trace of how many pairs ran -- the same contract
    # `scenario_frame` keeps for its scenarios.
    if after_first is not None:
        rng.bit_generator.state = after_first

    def block(subset: list[dict]) -> dict:
        """The four MAEs, the diagnostics, the coverage and the direction call.

        The diagnostics are not optional and are not a separate block. MAE
        alone is what let "the model beats all three pooled" be published as
        a result for three commits, so `_diagnostics` ships inside the same
        dict at the same level -- a reader who reaches the MAE reaches the
        correlation.
        """
        inside = sum(row["inside"] for row in subset)
        mae = _mae(subset, "abs_error")
        persistence_mae = _mae(subset, "persistence_abs_error")
        seasonal_mae = _mae(subset, "seasonal_naive_abs_error")
        expanding_mae = _mae(subset, "expanding_mean_abs_error")
        direction = sum(row["direction_correct"] for row in subset)
        return {
            "n": len(subset),
            "delivery_months": len({row["month"] for row in subset}),
            "inside": inside,
            "coverage": round(inside / len(subset), 4),
            "passes": bool(round(inside / len(subset), 4) >= COVERAGE_THRESHOLD),
            "mae": mae,
            # DIRECTLY BENEATH THE MAE, here and in the README table, because
            # the two must never be read apart: the MAE is what a
            # near-constant forecast wins and the correlation is what says it
            # is one.
            **_diagnostics(subset),
            "persistence_mae": persistence_mae,
            "seasonal_naive_mae": seasonal_mae,
            "seasonal_naive_n": len(subset),
            "expanding_mean_mae": expanding_mae,
            # From the rounded figures above, so every verdict is the
            # comparison a reader can make from the two numbers reported.
            "beats_persistence": bool(mae < persistence_mae),
            "beats_seasonal_naive": bool(mae < seasonal_mae),
            "beats_expanding_mean": bool(mae < expanding_mae),
            "direction_correct": direction,
            "direction_share": round(direction / len(subset), 4),
        }

    per_horizon = []
    for h in wanted:
        subset = [row for row in rows if row["horizon"] == h]
        if not subset:
            continue
        entry = {"horizon": h}
        entry.update(block(subset))
        entry["origins"] = len({row["origin"] for row in subset})
        entry["window"] = f"{subset[0]['month']}..{subset[-1]['month']}"
        per_horizon.append(entry)

    delivered = sorted({row["month"] for row in rows})
    realised_delivered = np.array(
        [prices[index_of[label]] for label in delivered], dtype=float
    )
    # Sample sd, n-1: 11 months is a sample of the regime and not the
    # population of it, and the n-1 figure is the conservative one here
    # because it makes the benchmark the model is compared against LARGER.
    realised_sd = float(np.std(realised_delivered, ddof=1))
    # What a forecast that knew the window's own mean and nothing else would
    # score. sqrt(2/pi) is the Gaussian E|X - mu| / sd; the realised mean
    # absolute deviation is reported beside it rather than assumed equal to
    # it, because 11 months is not a Gaussian.
    unconditional_mae = round(float(np.sqrt(2.0 / np.pi) * realised_sd), 4)
    mean_abs_deviation = round(
        float(np.mean(np.abs(realised_delivered - realised_delivered.mean()))), 4
    )

    pooled = {"pairs": len(rows)}
    pooled.update(block(rows))
    pooled.pop("n")
    pooled["delivery_months"] = len(delivered)
    # STATED, because the pooled figures are the ones that get quoted and 51
    # is not the sample size. 108 origin-horizon pairs elsewhere in this
    # project were treated as 108 independent observations when they were 18
    # delivery months at 6 overlapping horizons, and that inflated a
    # t-statistic to -2.06 while no single horizon reached significance.
    pooled["effective_n"] = len(delivered)
    # Measured off the rows rather than written out, so the illustration
    # cannot go stale against a different panel: which month is scored most
    # often, and how many of the five largest errors are one month seen
    # repeatedly rather than five independent failures.
    scored_per_month = pd.Series([row["month"] for row in rows]).value_counts()
    most_scored = str(scored_per_month.index[0])
    worst_five = [
        row["month"] for row in sorted(rows, key=lambda r: -r["abs_error"])[:5]
    ]
    pooled["most_scored_month"] = [most_scored, int(scored_per_month.iloc[0])]
    pooled["effective_n_note"] = (
        f"{len(rows)} pairs, but {len(delivered)} delivery months: the pairs "
        f"OVERLAP heavily, since a month is scored once per horizon that "
        f"reaches it. {most_scored} is scored by "
        f"{int(scored_per_month.iloc[0])} different origins, and the five "
        f"largest absolute errors in the whole set contain "
        f"{len([m for m in worst_five if m == worst_five[0]])} drawn from "
        f"the single month {worst_five[0]}, seen from different origins "
        f"rather than failing independently. Treat the effective sample "
        f"size as "
        f"{len(delivered)}, never {len(rows)}, and read the per-horizon rows "
        f"-- which are non-overlapping within themselves -- before the "
        f"pooled ones."
    )
    pooled["realised_sd"] = round(realised_sd, 4)
    # Whether the two sd's agree at the precision a reader quotes them at,
    # stated rather than asserted: they were both "$2.76" on the 25-month
    # panel and the note said so in words, which stopped being true at
    # $1.9769 against $2.0281 while the sentence did not.
    pair_sd = float(pooled["sd_realised"])
    agreement = (
        "the same to the cent"
        if round(pair_sd, 2) == round(realised_sd, 2)
        else f"${abs(pair_sd - realised_sd):.4f} apart"
    )
    pooled["realised_sd_note"] = (
        f"over the {len(delivered)} DISTINCT delivery months. `sd_realised` "
        f"beside it is over the {len(rows)} pairs, which double-counts the "
        f"overlapping months: ${pair_sd:.4f} against ${realised_sd:.4f}, "
        f"{agreement}. The RMSE comparison uses the pair-level one, so it "
        f"is taken over exactly the numbers the RMSE was computed against, "
        f"and the distinction is recorded here rather than left to be "
        f"noticed."
    )
    pooled["unconditional_mae"] = unconditional_mae
    pooled["mean_abs_deviation"] = mean_abs_deviation
    pooled["beats_unconditional"] = bool(pooled["mae"] < unconditional_mae)

    # THE CONTROL THAT EXPLAINS THE MAE TABLE, and the reason it is computed
    # here rather than described in prose: replace the model with a single
    # constant equal to its own mean prediction and score that constant on
    # the same pairs. It wins. A number that embarrasses the model has to be
    # in the artefact, not only in the README.
    flat_line = float(np.mean([row["predicted_price"] for row in rows]))
    flat_line_mae = round(
        float(
            np.mean([abs(flat_line - row["realised_price"]) for row in rows])
        ),
        4,
    )
    pooled["flat_line_level"] = round(flat_line, 4)
    pooled["flat_line_mae"] = flat_line_mae
    pooled["flat_line_beats_model"] = bool(flat_line_mae < pooled["mae"])
    pooled["debias"] = _debias(
        rows,
        # The baseline the three variants are judged against, PASSED in
        # rather than written into the note: it moved from $2.5060 to
        # $2.1927 when the panel grew, which turned the note's closing
        # sentence into the opposite of the figures beside it.
        benchmark_mae=pooled["expanding_mean_mae"],
        benchmark_rmse=pooled["expanding_mean_rmse"],
        sd_predicted=pooled["sd_predicted"],
    )
    pooled["skill_note"] = _skill_note(
        pooled, per_horizon, flat_line, flat_line_mae
    )
    pooled["note"] = _pooled_note(
        pooled, len(delivered), realised_sd, unconditional_mae,
        mean_abs_deviation, flat_line, flat_line_mae,
    )

    diffs = np.array([row["vintage_diff"] for row in rows], dtype=float)
    # The pair the point-in-time correction actually costs the most, found
    # rather than remembered: the illustration used to name one month's q
    # moving "from 0.025 to 0.919", which was a different pair on a
    # different panel and is the kind of detail nobody re-checks.
    worst_vintage = max(rows, key=lambda row: abs(row["vintage_diff"]))
    # In ORIGIN order, which is already chronological, rather than sorted --
    # `sorted` on release names would put apr26 before nov25, and reaching
    # into `supply_fetch._release_to_month_index` to fix that would be this
    # module depending on a sibling's private API for a list it already has
    # in the right order.
    releases = list(dict.fromkeys(row["release"] for row in rows))
    vintage = {
        "point_in_time": True,
        "releases": releases,
        "final_release": congestion.STEO_RELEASE,
        "mean_abs_diff": round(float(np.abs(diffs).mean()), 4),
        "max_abs_diff": round(float(np.abs(diffs).max()), 4),
        "diff_range": [round(float(diffs.min()), 4), round(float(diffs.max()), 4)],
        "training_release": congestion.STEO_RELEASE,
        "training_is_point_in_time": False,
        "note": (
            f"the INPUT to every forecast is the release that origin could "
            f"actually read -- {releases[0]} at the first origin through "
            f"{releases[-1]} at the last -- against "
            f"{congestion.STEO_RELEASE} for the panel. It differs from the "
            f"final vintage by {round(float(np.abs(diffs).mean()), 4)} on "
            f"average and {round(float(np.abs(diffs).max()), 4)} at worst in "
            f"utilisation, and the worst case is not cosmetic: "
            f"{worst_vintage['month']} seen from {worst_vintage['release']} "
            f"at h={worst_vintage['horizon']} is "
            f"{worst_vintage['util']:.1%} against the final "
            f"{worst_vintage['final_vintage_util']:.1%}, which moves that "
            f"pair's q from {worst_vintage['q']:.4f} to "
            f"{worst_vintage['final_vintage_q']:.4f}. The TRAINING panel is "
            f"still the "
            f"{congestion.STEO_RELEASE} view of the months before each "
            f"origin: an estimate of history rather than a forecast of the "
            f"future, and a residual optimism that remains."
        ),
    }

    served = [window["slope"] for window in window_fits]
    slope_range = [min(served), max(served)]
    slope_swing = round(slope_range[1] / slope_range[0], 2)

    return {
        "pairs": len(rows),
        "origins": len({row["origin"] for row in rows}),
        "delivery_months": len(delivered),
        "horizons": wanted,
        "window": f"{delivered[0]}..{delivered[-1]}",
        "band": band,
        # The in-sample gate's own bar, not a parameter: a holdout scored
        # against a different threshold is not an answer to the same question.
        "threshold": COVERAGE_THRESHOLD,
        "paths": paths,
        "in_sample": False,
        "point_in_time": True,
        "hh_forward": round(reference, 9),
        "min_train": min_train,
        "min_train_note": _min_train_note(min_train, panel, refused),
        "candidate_windows": len(window_fits) + len(refused),
        "refused_windows": refused,
        "window_fits": window_fits,
        "slope_range": slope_range,
        "slope_swing": slope_swing,
        "per_horizon": per_horizon,
        "pooled": pooled,
        "vintage": vintage,
        # `origin+horizon`, because a month alone does not name a pair: five
        # different origins score 2026-04 and three of them miss it.
        "misses": [
            f"{row['origin']}+{row['horizon']}"
            for row in rows if not row["inside"]
        ],
        "per_pair": rows,
        "note": _holdout_note(
            pooled, per_horizon, delivered, wanted, paths, releases,
            vintage, realised_sd, unconditional_mae, flat_line,
            flat_line_mae, min_train,
        ),
    }
