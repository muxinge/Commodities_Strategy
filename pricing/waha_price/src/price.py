"""The basis given the share, the Henry Hub leg, and the path draw.

This is the last stage of layer 2 and the one that produces a price:

    WahaPrice = HH_forward + basis
    basis     = intercept + slope * share + bootstrapped residual
    price     = max(price, shut_in_floor())

`share` is the fraction of the month's prints that bind, drawn by
`dispersion` around the frequency `congestion` expects at that utilisation.
So utilisation does not reach the price directly; it reaches it through how
often the pipe binds.

**THE R2 ARGUMENT FOR THAT INDIRECTION HAS ALL BUT GONE, and that is the
measurement rather than a complaint about it.** This module used to say the
stage was there because it is where the signal is: regressing the monthly
price level on the binding share gave **R2 0.780** against **0.047** on
utilisation directly -- 0.172 even with the summer term added -- a 0.73 gap,
which is what "three stages and not one" was argued from. On the 56-month
panel the same regressions read **0.583** on the share against **0.564** on
utilisation unweighted, 0.557 day-weighted and **0.629** with the summer term
added. The like-for-like gap is **0.019**, and once utilisation is allowed
the summer term the one-stage model is AHEAD. A panel spanning 58.7%-86.4%
utilisation has enough range for a
straight line to track the price without the logistic in between; the
25-month panel did not.

So the share stage is not justified by its R2 any more, and the justification
it does have is the one that should always have been load-bearing: the share
is a bounded quantity in [0, 1] with a physical mechanism under it, it is
what the spread in `dispersion` is measured on, and it is what keeps the fan
from being a straight line extrapolated to utilisations nobody has observed.
A one-stage model is now nearly as accurate in sample and still has none of
that.

HENRY HUB IS NOT MODELLED, AND THAT IS A DESIGN CHOICE WITH A PRICE
-------------------------------------------------------------------
The forward curve is the market's own best estimate and this component has
nothing to add to it, so `hh_forward` enters additively and untouched. A $1
move in the forward moves every path by exactly $1, which is what makes the
trade signal `model - (HH_fwd + Basis_fwd)` reduce to a pure Waha view with
Henry Hub cancelling out. Measured on 346 months of EIA spot, the YoY rule
that would otherwise be reached for has MAE $1.516 against $0.490 for a
one-month lag -- so modelling HH would inject about a quarter of the basis
range as pure noise.

The price of that choice shows up in `hh_reference`. The panel's basis is
`price - hh_reference`, and when the reference is a scalar, Henry Hub's own
month-to-month movement over 2022-01..2026-08 stays in the residuals and is
bootstrapped back into the fan -- fifty-six months of it now rather than
twenty-five, and a stretch that contains the 2022 spike, so the contaminating
term is larger than it was. The fan is then a little wider than a true
basis fan, carrying HH risk the model claims not to carry. Passing a
per-month HH series -- which `fit_basis` accepts -- removes it, and is the
right thing to do as soon as a monthly HH history is wired in beside the
forward curve in `pricing/net-storage/src/curve.py`.

WHY THE RESIDUALS ARE BOOTSTRAPPED AND NOT GAUSSIAN
----------------------------------------------------
**The reason changed sides on the 56-month panel.** It used to read: the
residual sd is $1.01, the worst residual is -$2.94 at a share of 1.00 in
2026-04, that is one month in 25 so the empirical draw reaches it 4% of the
time against a Gaussian's 0.2% -- twenty times rarer -- which is how a fan
ends up unable to contain the month that actually printed. Every number in
that sentence has moved and the conclusion it supported has inverted.

Measured now: the residual sd is **$1.678** and the worst residual is
**-$2.377**, still at a share of 1.00 in 2026-04, still the month that
realised the panel's deepest print. But -$2.377 is only **1.42 sd** out, so a
Gaussian with the same sd goes at least that deep **7.8%** of the time
against the once-in-56 (**1.8%**) the pool actually measures. On the lower
tail the Gaussian is now four times the FATTER distribution, not the thinner
one. The pool's long tail is on the UPSIDE -- **+$4.736, 2.82 sd**, where a
Gaussian gives 0.24% against the same once-in-56 -- so the residuals are
right-skewed (**+1.21**) rather than symmetric, and a Gaussian gets both
tails wrong in opposite directions. The 2022 months, utilisation near 59%
and the basis printing +$7, are where that upside came from.

The empirical draw is still the right choice, for the reason a risk model
actually cares about: **56 atoms cannot produce a 57th.** `basis >=
intercept + slope + min(residual)` = **-$8.7112** is a hard invariant of the
bootstrap, and a Gaussian would break it on nearly a tenth of its draws with
nothing beneath. The residuals are resampled with replacement instead -- 56
of them, which is still few, and that small sample is the honest limit on how
well either tail is known.

THE FLOOR IS ON THE OUTRIGHT PRICE, NOT ON THE BASIS
-----------------------------------------------------
A producer compares what the gas fetches against the oil revenue forgone by
shutting the well in, and what the gas fetches is the outright price. So the
clip is applied after `hh_forward` is added: `price >= shut_in_floor()`,
which at a $60/bbl netback is -$12.89 and implies a basis floor of
-$15.89 at a $3.00 forward. Clipping the basis at -$12.89 instead would bound
the model $3 too tight and would make the bound move with the forward, which
is not how the shut-in decision works.

At the current netback the clip never fires, and it cannot fire at any
forward anyone quotes. The bound is on the BASIS and is forward-independent:
`intercept + slope + min(residual)` = **-$8.7112** -- the full slope at a
share of 1.00 and the worst of 56 residuals, with no Henry Hub in it. It was
-$8.8952 on the 25-month pool; the longer pool's worst residual is shallower
(-$2.38 against -$2.94) and its slope steeper (-6.28 against -4.94), and the
two nearly cancel, which is luck and not a law. The OUTRIGHT bound is that
plus the forward, so the **-$5.71** this component now prints at the bottom
is only its value at the $3.00 reference the panel's basis was taken against:
at the $2.466 forward 2027-04 carries in the shipped run, the same bound is
an outright of **-$6.245**, which is 53 cents worse than a consumer told
"-$5.71, to the cent" would provision for. The clip needs `hh_forward +
(-8.7112) < -12.8944`, i.e. a forward below **-$4.18**, so a missing clip
would pass every test run at a $60 netback. That is why
`test_the_floor_actually_clips_when_it_is_reachable` drops the netback to
$20 instead of asserting the vacuous case twice, and why the floor is best
described as an unexercised economic guard rather than as the thing holding
an impossible extrapolation up -- see `floor.py`, where the -$18.01 that
argument rested on turned out not to reproduce.

WHAT THE FAN DOES AT THE UTILISATIONS THE FORECAST ACTUALLY RUNS AT
--------------------------------------------------------------------
The live forecast runs **83-97% utilisation**, above the panel's 86.4% top
(82.5% off-summer), and off-summer `q` reaches its 0.98 cap at 93.0%. Measured
p05-p95 at a $3.00 forward, seed 7, 20k paths: **$9.89 at 80% utilisation and
$6.17 at 90%**, against a realised monthly span of $13.39 and a panel p05-p95
of $8.80. The band narrows by 38% across that step, and in the live regime it
is narrower than the history it is calibrated on -- the wrong direction for a
forecast extrapolating past its support. Both widths grew with the panel,
$6.23 -> $9.89 and $3.82 -> $6.17, because the residual pool they bootstrap
from went from 25 atoms with an sd of $1.01 to 56 with $1.68; the ratio
barely moved, 61% then and 62% now, and the ratio is the finding.

**The band also stops reading utilisation somewhere, and that flat spot MOVED
UP AND NARROWED when the panel grew.** It used to sit at 87.0-88.5%, where q
ran 0.9592 -> 0.9775 and the p05-p95 width was $3.82248744 at all three. On
56 residual atoms the grid is finer, so the band keeps reading utilisation
right through that range -- **$7.38 at 87%, $6.80 at 88%, $6.49 at 88.5%**,
$0.89 of movement where there used to be none -- and the plateau has shrunk
to **90.75-91.25%**: q is 0.9551, 0.9590 and 0.9625, three genuinely
different share distributions, and the width is **$6.01510263** to the eighth
decimal at all of them. It is not even contiguous: 91.3% breaks it at $6.17
before 91.4-91.75% returns to $6.01510263 again.

Above 93.0% q is pinned at the cap, so `simulate` is fed an identical input
and the identity there is trivial and proves nothing. Only the sub-cap points
are evidence, which is the half of this claim that matters and the half the
old 87-88.5% reading did not have cleanly.

The reason is granularity, not the Q_MAX cap. At q = 0.98 the Beta's
concentration is 0.633, which puts **62% of draws at a share of exactly 1.0**
and 70% within a trillionth of it; those paths are the intercept, the full
slope and one of 56 residuals, so two thirds of the distribution's mass sits
on 56 atoms. Lower down it is less extreme and still decisive -- **33% on an
atom at 90% utilisation, 42% at 90.75%, 48% at 91.25%** -- and both edges of
the band land inside an atom and stay there as q moves. Specifically, at 90%:

- the **p05 is a residual order statistic** at a fully bound month and
  nothing else -- -$4.9564, against the bootstrap's own p05 shifted by
  intercept + slope + forward at -$5.0862. Thirteen cents apart, not to the
  cent: the bootstrap percentile interpolates between two of 56 atoms while
  the fan's lands on one, and quoting the two as identical overstates how
  tidy this is;
- the **p95 is lifted $0.68** above the residuals' own p95 by the 4.9% of
  paths that draw a share below 0.5, which is the only place the share
  distribution still does any work. It was a $1.60 lift on 25 residuals; both
  figures fell for the same reason the plateau narrowed.

The claim that the Q_MAX cap buys width in the tails rather than in the
central band **no longer holds either**: the p02-p98 width is $7.55 at 90%
against $11.63 at 80%, a 35% narrowing against the central band's 38%, where
on the 25-month pool it was 22% against 39%. The two intervals now narrow at
nearly the same rate, so the cap is not doing anything useful outside the
quoted interval that it fails to do inside it. If coverage at high
utilisation comes in below its band, the fix is a larger `Q_MAX` or a larger
residual set, not anything here.

In summer the same utilisations give three different widths, which is what
shows this is the share saturating rather than the code ignoring its
argument. But summer is no longer the gentle case it was: q runs **0.494 at
87% to 0.929 at 94%** against the 0.06 and 0.53 the 25-month fit gave, the
median falls from **+$0.10 to -$3.31** rather than from +$1.81 to -$0.77, and
the band **narrows** from $9.24 to $6.36 where it used to widen from $3.99 to
$6.21. That is the summer shift halving, -1.69 log-odds against -5.91, and it
means the off-summer story above now describes the summer months too, four or
five points further up the utilisation axis.

One more tail limit, for the same reason. **The deepest BASIS this fan can
draw is -$8.7112**, reached at every utilisation because it needs only a
share of 1.00 and the worst of 56 residuals: a 56-residual bootstrap cannot
print worse than the worst month it was built from. At the $3.00 reference
that is an outright of -$5.71, matching the realised 2026-04 to the cent,
which is where the memorable number comes from -- but it is the BASIS bound
that a risk model should hold, because the outright one moves dollar for
dollar with the forward, and because the basis bound itself moved 18 cents
the last time this panel grew.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from congestion import QFit
from dispersion import DAYS_REF, OVERDISPERSION, draw_shares
from floor import shut_in_floor

#: Default number of simulated paths. Seed noise at this count is NOT
#: symmetric between the two edges, and the "about three cents" this comment
#: used to quote was only ever true of one of them. Measured over 30 seeds at
#: a $3.00 forward: at 80% utilisation the p05 has sd $0.02 (range $0.08)
#: while the p95 has sd $0.13 (range $0.51); at 90% the p05 is identical
#: across every seed, because it has landed on a residual atom, and the p95
#: has sd $0.06. So the lower edge is quotable to the cent and the UPPER edge
#: is quotable to about a dime -- which matters because those two numbers are
#: what the forecast is read off. The draw is vectorised so the cost is
#: milliseconds. Pass fewer in a loop over many months.
PATHS = 20_000


@dataclass(frozen=True)
class BasisFit:
    """The fitted basis-on-share line, with its residuals kept for resampling.

    `intercept` and `slope` are in $/MMBtu: the intercept is the basis of a
    month that never binds, and the slope is what a month that binds on every
    day costs relative to it -- **-$6.277** on the 56-month panel, against
    -$4.94 on the 25 months this field was first documented against. The
    line is steeper because the longer panel reaches back to 2022, when
    utilisation ran near 59% and the basis printed +$7, so the no-binding end
    of it sits much higher. `residuals` is the empirical draw the simulation
    resamples, and it is a field rather than a summary statistic on purpose:
    `residual_sd` alone would invite a Gaussian, and both tails are what a
    Gaussian gets wrong here -- see the module docstring, where the direction
    of that argument has changed.
    """

    intercept: float
    slope: float
    r2: float
    residual_sd: float
    residuals: np.ndarray
    n: int


def fit_basis(panel: pd.DataFrame, hh_reference: float | np.ndarray) -> BasisFit:
    """Least squares of the monthly basis on the monthly binding share.

    `hh_reference` is the Henry Hub level the basis is taken against: a
    scalar, or one value per panel month. It shifts the intercept and nothing
    else -- the slope, the R2 and the residual sd are identical under any
    constant reference -- so the choice is about what ends up in the
    residuals, not about the fit. See the module docstring: a scalar leaves
    HH's own movement in them.

    **Unweighted**, unlike the day-weighted logit in `congestion`. The
    regressand here is a monthly mean price, and a month's mean is not a
    weaker measurement for having 17 prints behind it rather than 23 -- it is
    a mean of fewer days, which is what `days` in `simulate` is for. Day
    weighting moves the slope from **-6.277 to -6.275** and the R2 from
    **0.583 to 0.587**, so the choice is now immaterial to two decimal places:
    on the 25-month panel it moved the slope from -4.935 to -5.023, nearly
    nine cents, and the unweighted fit could be called the more conservative
    of the two. At two tenths of a cent, and with the sign of the difference
    flipped, that is no longer an argument for anything. It stays unweighted
    because of which quantity is being measured, which was always the real
    reason.

    `residual_sd` is the regression standard error, dividing by `n - 2` for
    the two fitted coefficients rather than by `n`. On 56 months that is a
    **1.8%** widening, against 4% on 25, and it is still the right 1.8%:
    with a sample this small the naive sd understates what a new month could
    do. The correction shrank because the sample doubled, which is the
    correction working as intended rather than mattering less.
    """
    required = {"price", "share"}
    missing = required - set(panel.columns)
    if missing:
        raise ValueError(
            f"panel is missing column(s) {sorted(missing)}; the basis is "
            f"fitted on the monthly price level against the binding share, "
            f"and both come from `monthly_panel()`."
        )

    share = panel["share"].to_numpy(float)
    reference = np.asarray(hh_reference, dtype=float)
    if reference.ndim not in (0, 1) or (
        reference.ndim == 1 and reference.size != len(panel)
    ):
        raise ValueError(
            f"hh_reference has shape {reference.shape}, which is neither a "
            f"scalar nor one value per each of the {len(panel)} panel "
            f"months. A reference that does not line up with the months "
            f"would put a different HH level under each basis than the one "
            f"that printed."
        )
    basis = panel["price"].to_numpy(float) - reference

    design = np.column_stack([np.ones(len(panel)), share])
    if len(panel) <= design.shape[1]:
        raise ValueError(
            f"{len(panel)} month(s) cannot identify an intercept and a "
            f"slope, and the residuals this fit exists to supply would be "
            f"an empty bootstrap."
        )

    beta, *_ = np.linalg.lstsq(design, basis, rcond=None)
    intercept, slope = (float(b) for b in beta)
    residuals = basis - design @ beta

    total = float(np.sum((basis - basis.mean()) ** 2))
    r2 = 1.0 - float(np.sum(residuals**2)) / total
    residual_sd = float(np.sqrt(np.sum(residuals**2) / (len(panel) - 2)))

    if slope >= 0.0:
        raise ValueError(
            f"fitted basis slope is {slope:+.3f} $/MMBtu per unit of binding "
            f"share, i.e. Waha strengthening as more of the month binds. "
            f"That is a sign error or a broken share upstream, not a flat "
            f"relationship, and simulating from it would invert the whole "
            f"forecast."
        )

    return BasisFit(
        intercept=intercept,
        slope=slope,
        r2=r2,
        residual_sd=residual_sd,
        residuals=residuals,
        n=len(panel),
    )


def simulate(
    util: float,
    summer: bool,
    hh_forward: float,
    qfit: QFit,
    basisfit: BasisFit,
    *,
    paths: int = PATHS,
    rng: np.random.Generator,
    days: int | None = None,
    floor: float | None = None,
    overdispersion: float = OVERDISPERSION,
    label: str = "",
) -> np.ndarray:
    """`paths` draws of one month's Waha price, in $/MMBtu.

    One month, one utilisation, one season: the month is the unit of
    variation, so each path is a whole month's realised binding share and the
    price that goes with it, never an average of independent days.

    `summer` has no default, following `QFit.q`, for the reason stated there:
    the seasonless call is the error this layer exists to prevent. `rng` has
    no default either, and is keyword-only, because a fan nobody can
    reproduce is not evidence -- seed 7 is the house convention.

    `days` is the month's expected print count. The share of a short month is
    a looser quantity than that of a long one, so the dispersion is referenced
    to `days` instead of the panel's 20-print average; at **12 prints or
    fewer** the requested width exceeds what any distribution on [0, 1] can
    have and `dispersion` serves the maximum-variance case instead. Leave it
    `None` to price an average month.

    **That substitution is no longer live on this panel, and it was.**
    `3.5*sqrt(20/11)` is 4.719 against a 4.472 ceiling, so on the 25-month
    panel the 11-print 2024-10 was drawn as a Bernoulli inside the shipped
    coverage gate. On the 56-month panel that month carries 22 prints, and
    the shortest months are the four with **17** (2022-07, 2022-11, 2023-06,
    2025-11), which ask 3.796 and stay inside the ceiling. The clamp is
    therefore a guard on a month shape this panel does not contain. It still
    warns (`dispersion.ConcentrationClamped`), and `label` is what puts the
    month's name in that warning: one month of 56 swapping its distribution
    is useless to a reader who cannot tell which one.

    `floor` overrides the shut-in floor, which is the right knob for sweeping
    the oil netback -- the floor is linear in it (-$8.60 at $40/bbl, -$12.89
    at $60, -$17.19 at $80) and the netback is an assumption, not a
    measurement. `overdispersion` is exposed for the same reason: setting it
    to 1.0 recovers the independent-day draw, which on this panel gives $6.29
    p05-p95 at 80% utilisation against the shipped 3.5x's $9.89, a ratio of
    1.57. That ratio is smaller than the 7x the original failure is named
    for, because the wider 56-month residual pool contributes the same spread
    to both fans and only the share draw is widened -- so the number that
    makes 3.5 arguable rather than magic is now 1.57, not 7.
    """
    if paths <= 0:
        raise ValueError(f"paths = {paths} draws no fan at all.")
    if not np.isfinite(hh_forward):
        raise ValueError(
            f"hh_forward = {hh_forward} is not a price. Henry Hub is read "
            f"from the forward curve and enters every path additively, so a "
            f"non-finite one takes the whole fan with it."
        )

    if days is None:
        spread = overdispersion
        context = label
    else:
        if days <= 0:
            raise ValueError(
                f"days = {days} is not a count of prints. It scales the width "
                f"of the share draw, and a non-positive one is not a shorter "
                f"month, it is no month."
            )
        # `draw_shares` measures its width against DAYS_REF prints, so asking
        # for `days` instead is a rescaling of the same shipped 3.5x rather
        # than a second dispersion parameter. It is also the step that makes
        # the concentration clamp reachable at 3.5 -- at 12 prints or fewer,
        # which no month of this panel has -- which is why the print count
        # travels with the month's name into the warning.
        spread = overdispersion * np.sqrt(DAYS_REF / float(days))
        context = f"{label + ', ' if label else ''}{days} prints"

    q = qfit.q(util, summer)
    shares = draw_shares(q, paths, rng, overdispersion=spread, context=context)

    # Resampled with replacement from the 56 residuals the panel produced --
    # not a Gaussian. The worst of them is -$2.377, which a Gaussian with the
    # same $1.678 sd reaches four times MORE often, not more rarely; what the
    # empirical pool buys is the bound beneath it. See the module docstring,
    # where that argument changed sides when the panel grew.
    drawn = basisfit.residuals[rng.integers(0, basisfit.residuals.size, paths)]
    price = hh_forward + basisfit.intercept + basisfit.slope * shares + drawn

    # Clipped on the OUTRIGHT price: the shut-in decision compares what the
    # gas fetches against the oil revenue forgone, and what it fetches
    # includes the Henry Hub leg.
    return np.maximum(price, shut_in_floor() if floor is None else float(floor))
