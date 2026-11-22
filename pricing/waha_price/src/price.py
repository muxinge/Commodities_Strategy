"""The basis given the share, the Henry Hub leg, and the path draw.

This is the last stage of layer 2 and the one that produces a price:

    WahaPrice = HH_forward + basis
    basis     = intercept + slope * share + bootstrapped residual
    price     = max(price, shut_in_floor())

`share` is the fraction of the month's prints that bind, drawn by
`dispersion` around the frequency `congestion` expects at that utilisation.
So utilisation does not reach the price directly; it reaches it through how
often the pipe binds. That indirection is the whole architecture, and it is
there because it is where the signal is: regressing the monthly price level
on the binding share gives **R2 0.780**, while regressing it on utilisation
directly gives **0.047** on this panel -- 0.172 even with the summer term
added. A one-stage model throws away almost everything on the way past.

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
month-to-month movement over 2024-10..2026-10 stays in the residuals and is
bootstrapped back into the fan. The fan is then a little wider than a true
basis fan, carrying HH risk the model claims not to carry. Passing a
per-month HH series -- which `fit_basis` accepts -- removes it, and is the
right thing to do as soon as a monthly HH history is wired in beside the
forward curve in `pricing/net-storage/src/curve.py`.

WHY THE RESIDUALS ARE BOOTSTRAPPED AND NOT GAUSSIAN
----------------------------------------------------
The residual sd is $1.01, and a Gaussian with that sd would be the obvious
thing to add. It would also be wrong in the only direction that matters. The
worst residual in the panel is **-$2.94**, at a share of 1.00 in 2026-04, the
month that realised -$5.90. That is one month in 25, so the empirical draw
reaches it 4% of the time; a Gaussian with sd $1.01 reaches it about 0.2% of
the time, twenty times rarer. The failure mode this component is trying to
avoid is a fan too narrow to contain the months that actually printed, and
assuming normality in the tail is the second way to produce one after
drawing days independently. The residuals are resampled with replacement
instead -- 25 of them, which is few, and that small sample is the honest
limit on how well the tail is known.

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
`intercept + slope + min(residual)` = **-$8.8952** -- the full slope at a
share of 1.00 and the worst of 25 residuals, with no Henry Hub in it. The
OUTRIGHT bound is that plus the forward, so the -$5.90 this component is
known for is only its value at the $3.00 reference the panel's basis was
taken against; the shipped run prints -$6.429 in 2027-04, where the forward
is $2.466. The clip needs `hh_forward + (-8.8952) < -12.8944`, i.e. a
forward below **-$4.00**, so a missing clip would pass every test run at a
$60 netback. That is why
`test_the_floor_actually_clips_when_it_is_reachable` drops the netback to
$20 instead of asserting the vacuous case twice, and why the floor is best
described as an unexercised economic guard rather than as the thing holding
an impossible extrapolation up -- see `floor.py`, where the -$18.01 that
argument rested on turned out not to reproduce.

WHAT THE FAN DOES AT THE UTILISATIONS THE FORECAST ACTUALLY RUNS AT
--------------------------------------------------------------------
The live forecast runs 87-94% utilisation, above the panel's 82.2% top, where
off-summer `q` sits on or near its 0.98 cap. Measured p05-p95 at a $3.00
forward, seed 7, 20k paths: **$6.23 at 80% utilisation and $3.82 at 90%**,
against a realised monthly span of $8.92 and a panel p05-p95 of $5.93. The
band narrows by 39% across that step, and in the live regime it is narrower
than the history it is calibrated on -- the wrong direction for a forecast
extrapolating past its support.

Worse, and this is the thing to carry out of this module: **the band stops
moving at 87% utilisation.** The p05-p95 width is $3.82248744 at 87%, 88%
and 88.5%, where q is 0.9592, 0.9725 and 0.9775 -- three genuinely different
share distributions agreeing to the eighth decimal. Above 88.8% q is pinned
at its cap, so the identity there is trivial and proves nothing; 87-88.5% is
where the effect is real. Either way, across the entire band the forecast
actually runs in, the central interval does not read
utilisation at all. The reason is granularity, not the Q_MAX cap. At q = 0.98
the Beta's concentration is 0.633, which puts **61% of draws at a share of
exactly 1.0** and 69% within a trillionth of it; those paths are the
intercept, the full slope and one of 25 residuals, so two thirds of the
distribution's mass sits on 25 atoms. Both edges of the band land inside an
atom and stay there as q moves. Specifically:

- the **p05 is a residual order statistic** at a fully bound month and
  nothing else -- -$4.1688, which is the bootstrap's own p05 shifted by
  intercept + slope + forward to within 7c (-$4.0967). Not to the cent: the
  bootstrap percentile interpolates between two of 25 atoms while the fan's
  lands on one, and quoting the two as identical overstates how tidy this is;
- the **p95 is lifted $1.5997** above the residuals' own p95 by the 3.8% of
  paths that draw a low share, which is the only place the share
  distribution still does any work. That one IS exact to the cent.

So the Q_MAX cap buys width in the tails rather than in the central band: the
p02-p98 width is $5.55 at 90% against $7.156 at 80%, a 22% narrowing instead
of 39%. That is the cap doing its job, but doing it outside the interval the
forecast is quoted on. If coverage at high utilisation comes in below its
band, the fix is a larger `Q_MAX` or a larger residual set, not anything
here.

In summer none of this applies: q runs 0.06 at 87% to 0.53 at 94%, the median
falls from +$1.81 to -$0.77, and the band widens from $3.99 to $6.21. The
flat spot is off-summer only, which is what shows it is the saturation and
not the code.

One more tail limit, for the same reason. **The deepest BASIS this fan can
draw is -$8.8952**, reached at every utilisation because it needs only a
share of 1.00 and the worst of 25 residuals: a 25-residual bootstrap cannot
print worse than the worst month it was built from. At the $3.00 reference
that is an outright of -$5.90, matching the realised 2026-04 to the cent,
which is where the memorable number comes from -- but it is the BASIS bound
that a risk model should hold, because the outright one moves dollar for
dollar with the forward.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from congestion import QFit
from dispersion import DAYS_REF, OVERDISPERSION, draw_shares
from floor import shut_in_floor

#: Default number of simulated paths. The p05 and p95 of the fan move by
#: about three cents across seeds at this count, which matters because those
#: two numbers are what the forecast is read off; the draw is vectorised so
#: the cost is milliseconds. Pass fewer in a loop over many months.
PATHS = 20_000


@dataclass(frozen=True)
class BasisFit:
    """The fitted basis-on-share line, with its residuals kept for resampling.

    `intercept` and `slope` are in $/MMBtu: the intercept is the basis of a
    month that never binds, and the slope is what a month that binds on every
    day costs relative to it -- about -$4.94. `residuals` is the empirical
    draw the simulation resamples, and it is a field rather than a summary
    statistic on purpose: `residual_sd` alone would invite a Gaussian, and the
    tail is the one thing a Gaussian gets wrong here.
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
    weaker measurement for having 11 prints behind it rather than 22 -- it is
    a mean of fewer days, which is what `days` in `simulate` is for. Day
    weighting moves the slope from -4.935 to -5.023 and the R2 from 0.780 to
    0.787, so this is a statement about which quantity is being measured
    rather than a material choice -- and the unweighted fit is the more
    conservative of the two.

    `residual_sd` is the regression standard error, dividing by `n - 2` for
    the two fitted coefficients rather than by `n`. On 25 months that is a 4%
    widening, and it is the right 4%: with a sample this small the naive sd
    understates what a new month could do.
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
    to `days` instead of the panel's 20-print average; below about 12 prints
    the requested width exceeds what any distribution on [0, 1] can have and
    `dispersion` serves the maximum-variance case instead. Leave it `None` to
    price an average month.

    **That substitution is live, not hypothetical.** `3.5*sqrt(20/11)` is
    4.719 against a 4.472 ceiling, so the panel's 11-print 2024-10 is drawn
    as a Bernoulli inside the shipped coverage gate. It warns
    (`dispersion.ConcentrationClamped`), and `label` is what puts the month's
    name in that warning: one of 25 months swapping its distribution is
    useless to a reader who cannot tell which one.

    `floor` overrides the shut-in floor, which is the right knob for sweeping
    the oil netback -- the floor is linear in it (-$8.60 at $40/bbl, -$12.89
    at $60, -$17.19 at $80) and the netback is an assumption, not a
    measurement. `overdispersion` is exposed for the same reason: setting it
    to 1.0 recovers the independent-day draw that produced a fan 7x too
    narrow, which is what makes 3.5 arguable rather than magic.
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
        # for `days` instead is a rescaling of the same measured 3.5x rather
        # than a second dispersion parameter. It is also the step that makes
        # the concentration clamp reachable at the shipped 3.5, which is why
        # the print count travels with the month's name into the warning.
        spread = overdispersion * np.sqrt(DAYS_REF / float(days))
        context = f"{label + ', ' if label else ''}{days} prints"

    q = qfit.q(util, summer)
    shares = draw_shares(q, paths, rng, overdispersion=spread, context=context)

    # Resampled with replacement from the 25 residuals the panel produced --
    # not a Gaussian. The worst of them is -$2.94 and a Gaussian with the
    # same sd reaches that twenty times more rarely; see the module docstring.
    drawn = basisfit.residuals[rng.integers(0, basisfit.residuals.size, paths)]
    price = hh_forward + basisfit.intercept + basisfit.slope * shares + drawn

    # Clipped on the OUTRIGHT price: the shut-in decision compares what the
    # gas fetches against the oil revenue forgone, and what it fetches
    # includes the Henry Hub leg.
    return np.maximum(price, shut_in_floor() if floor is None else float(floor))
