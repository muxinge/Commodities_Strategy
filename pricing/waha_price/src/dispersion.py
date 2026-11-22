"""From an expected binding frequency to a DRAW of the month's realised share.

A month's Waha price depends on what fraction of that month's days printed a
negative price, and `congestion` gives the *expected* fraction `q` from
pipeline utilisation. This module turns that expectation into a draw of the
share actually realised. The whole point of it is that the draw must be far
wider than a binomial, and it exists because a first attempt got that wrong.

WHY NOT INDEPENDENT DAYS
------------------------
Congestion is persistent, not independent day to day. Measured on 500 daily
Waha prints, the binding-day indicator has lag-1 autocorrelation **+0.844**
and lag-5 **+0.672**; the mean consecutive run is **10.1 days** and the
longest is **90**. Under independent draws at q=0.36 the mean run would be
**1.6 days**. A pipeline does not decongest overnight -- the thing that bound
yesterday is a physical constraint that is still there today -- so a bound
day is strong evidence the next day binds too.

That persistence lands entirely in the monthly aggregate. The observed
monthly binding share has sd **0.379**; an independent-day binomial over ~20
prints gives **0.108**. The ratio is **3.5x**, and that ratio is this
module's only free parameter.

THE FAILURE THIS PREVENTS
-------------------------
A first attempt drew days independently. The resulting price fan was **7x too
narrow** -- $1.30 from p05 to p95 against an $8.92 realised span -- and it
could never reach the realised **-$5.90** month, because that month needed
nearly every day to bind and independent days make that outcome a 1-in-10^8
event. Coverage, which is this layer's gate, is unreachable with a fan that
narrow. Everything below is in service of not doing that again.

HOW
---
A Beta with mean `q` and variance `OVERDISPERSION**2 * q*(1-q)/DAYS_REF`.
Beta(a, b) has mean `a/(a+b)` and variance `mean*(1-mean)/(a+b+1)`, so
writing `nu = a + b` for the concentration, matching the two moments gives

    nu = DAYS_REF / overdispersion**2 - 1,   a = q*nu,   b = (1-q)*nu

Note `nu` does not depend on `q`: the widening is the same multiple of the
binomial width everywhere, which is what "3.5x overdispersion" should mean.
At the measured constants nu is 0.633, so both `a` and `b` are below 1 and
the density is **U-shaped**. That is not an artefact to fix -- with runs
averaging 10.1 days against a 20-day month, months really are mostly-bound or
mostly-free, and the thin middle is the measurement showing through.

Two cases need care, and the first of them is the live one:

- **`q` at exactly 0.0 or 1.0 returns a constant array.** This is the LIVE
  case, not an edge case: `q` saturates at 1.0 above roughly 82% utilisation
  and the forecast runs **87-94%**, so the forecast sits mostly *past* the
  saturation point. There is no Beta with mean exactly 0 or 1, and numpy
  raises on a zero shape parameter, so a saturated month is served as the
  constant it is. A NaN here would travel straight into the basis.

- **The requested variance can exceed `q*(1-q)`**, which is the most any
  distribution on [0, 1] with mean `q` can have -- it is the variance of the
  coin flip on {0, 1}. That happens once `overdispersion` passes
  `sqrt(DAYS_REF)` ~ 4.47, and it drives `nu` negative, which numpy rejects
  outright. The concentration is clamped to stay strictly positive instead,
  which serves the maximum-variance case rather than a crash.

  **That clamp is reachable at the shipped `OVERDISPERSION = 3.5`, and it
  fires in the shipped coverage gate.** It was once recorded as unreachable,
  on the grounds that 3.5 is well under 4.47; the premise was false, because
  the constant is not what reaches this function. `price.simulate` rescales
  it to the month's own print count, `overdispersion * sqrt(DAYS_REF/days)`,
  so a SHORT month asks for more spread than the constant states. The
  panel's 2024-10 has **11 prints** and asks for `3.5*sqrt(20/11) = 4.719`,
  past the ceiling -- so that one month of the 25 is drawn as a Bernoulli on
  {0, 1} rather than the sqrt-rescaled Beta described above. Its practical
  impact is near-nil, since its `q` is 0.0003 and both distributions put
  essentially all their mass on a share of zero. But a distribution silently
  substituted for a different one inside the component's own gate is not
  something to find out from the source, so the clamp emits a
  `ConcentrationClamped` warning naming the month and the print count.

This module deliberately does NOT import `congestion`. `q` arrives as a bare
float. The expected frequency and the spread around it are separate claims
measured from separate things, and either should be replaceable without
touching the other.
"""
from __future__ import annotations

import warnings

import numpy as np


class ConcentrationClamped(UserWarning):
    """The Beta concentration hit its floor, so the draw is a Bernoulli.

    Its own class rather than a bare `UserWarning` so a caller can promote it
    to an error (`warnings.simplefilter("error", ConcentrationClamped)`) or
    silence it deliberately. It is raised rather than merely documented
    because the substitution is otherwise invisible: the draw still has the
    requested mean, still lies in [0, 1] and still looks like a share.
    """

#: Days per month the dispersion is referenced to. The panel's mean number of
#: Waha prints per month is 20 -- business days, not calendar days, because a
#: day with no print is not a day that failed to bind. This is the `n` in the
#: binomial being compared against, so it sets what "3.5x wider" is wider
#: THAN; changing it rescales the variance.
DAYS_REF = 20

#: The measured ratio of realised monthly-share sd to the independent-day
#: binomial sd: 0.379 / 0.108 = 3.5, on 500 daily prints over 25 months. It is
#: the aggregate shadow of the day-to-day persistence -- lag-1 autocorrelation
#: +0.844, lag-5 +0.672, runs averaging 10.1 days and reaching 90 -- which is
#: why a parameter this large is a measurement rather than a widening fudge.
#: Setting it to 1.0 recovers the independent-day draw that produced a fan 7x
#: too narrow, and a test pins that.
OVERDISPERSION = 3.5

#: Floor on the Beta concentration when the requested variance exceeds the
#: maximum a distribution on [0, 1] can have. At this value the draw is
#: effectively the coin flip on {0, 1} with P(1) = q, which IS that maximum --
#: so the clamp degrades to the widest honest answer rather than raising.
MIN_CONCENTRATION = 1e-6

#: How close to 0 or 1 counts as saturated. The Beta solution has no limit at
#: the boundary, and the live forecast sits at the boundary rather than near
#: it, so the saturated case is answered directly instead of by a shape
#: parameter small enough to be luck.
DEGENERATE_TOL = 1e-12


def _check_q(q: float) -> float:
    """Reject a `q` that is not a fraction of days.

    `q` is a frequency, so it lives in [0, 1] by construction. A value
    outside means the congestion fit upstream extrapolated off its own
    support; clipping it here would hide that from the only place that could
    still notice.
    """
    q = float(q)
    if not np.isfinite(q) or q < 0.0 or q > 1.0:
        raise ValueError(
            f"q = {q} is not a fraction of days. The expected binding "
            f"frequency must lie in [0, 1]; a value outside it means the "
            f"congestion fit extrapolated off its own support, which is "
            f"worth fixing there rather than clipping here."
        )
    return q


def _is_saturated(q: float) -> bool:
    """Whether this month binds on every print, or on none.

    The live case. `q` saturates at 1.0 above roughly 82% utilisation and the
    forecast runs 87-94%, so most forecast months land here.
    """
    return q <= DEGENERATE_TOL or q >= 1.0 - DEGENERATE_TOL


def beta_params(
    q: float,
    overdispersion: float = OVERDISPERSION,
    *,
    context: str = "",
) -> tuple[float, float]:
    """Beta shape parameters with mean `q` and the overdispersed variance.

    Solved from the first two moments: Beta(a, b) has mean `a/(a+b)` and
    variance `mean*(1-mean)/(a+b+1)`, so asking for variance
    `overdispersion**2 * q*(1-q)/DAYS_REF` fixes the concentration at
    `nu = DAYS_REF/overdispersion**2 - 1` and splits it as `(q*nu, (1-q)*nu)`.

    `nu` carries no `q`, so the draw is the same multiple of the binomial
    width at every frequency -- which is what the measured 3.5x claims.

    The concentration is clamped at `MIN_CONCENTRATION`. Past an
    overdispersion of `sqrt(DAYS_REF)` ~ 4.47 the requested variance exceeds
    `q*(1-q)`, the most a distribution on [0, 1] with this mean can have, and
    `nu` goes negative -- which numpy's `beta` rejects. The clamp serves that
    maximum-variance case instead, and **warns**: it is reachable at the
    shipped constant once `simulate` rescales for a short month, it fires on
    the panel's 11-print 2024-10 inside the coverage gate, and the Bernoulli
    it degrades to is not the distribution this module documents. `context`
    is whatever the caller can say about which month that was -- it is
    appended to the warning and used for nothing else.

    Raises on a saturated `q`, because no Beta has mean exactly 0 or 1. That
    is a real case rather than a malformed input -- see `draw_shares`, which
    answers it directly.
    """
    q = _check_q(q)
    overdispersion = float(overdispersion)
    if not np.isfinite(overdispersion) or overdispersion <= 0.0:
        raise ValueError(
            f"overdispersion = {overdispersion} is not a positive multiple of "
            f"the binomial width. Use 1.0 for the independent-day case; "
            f"{OVERDISPERSION} is the measured value."
        )
    if _is_saturated(q):
        raise ValueError(
            f"q = {q} saturates, and no Beta has mean exactly 0 or 1, so "
            f"there are no shape parameters to return. This is the normal "
            f"case above ~82% utilisation and the forecast runs 87-94%, so "
            f"call `draw_shares`, which serves a saturated month as the "
            f"constant share it is."
        )

    concentration = DAYS_REF / overdispersion**2 - 1.0
    # The requested variance has exceeded q*(1-q) -- the coin flip on {0, 1}
    # is already the widest this mean allows, so take it rather than raise.
    # Announced, because the caller asked for a Beta and is getting a
    # Bernoulli: same mean, same support, different distribution.
    if concentration <= MIN_CONCENTRATION:
        warnings.warn(
            f"concentration clamped to {MIN_CONCENTRATION:g}: an "
            f"overdispersion of {overdispersion:.4f} is past the "
            f"sqrt(DAYS_REF) = {np.sqrt(DAYS_REF):.4f} ceiling, so the "
            f"requested variance exceeds q*(1-q) = {q * (1.0 - q):.3e} and "
            f"this draw is the Bernoulli on {{0, 1}} with P(1) = {q:g}, NOT "
            f"the sqrt-rescaled Beta this module documents"
            + (f" [{context}]" if context else ""),
            ConcentrationClamped,
            stacklevel=2,
        )
        concentration = MIN_CONCENTRATION
    return q * concentration, (1.0 - q) * concentration


def draw_shares(
    q: float,
    size: int,
    rng: np.random.Generator,
    overdispersion: float = OVERDISPERSION,
    *,
    context: str = "",
) -> np.ndarray:
    """Draw `size` realised monthly binding shares around an expected `q`.

    The output is the fraction of a month's prints that bind, which is what
    the basis stage prices. It is wider than a binomial by the measured 3.5x,
    because congestion persists: the month that printed -$5.90 bound on
    nearly every day, and independent days put that at roughly 1-in-10^8.

    A saturated `q` -- exactly 0.0 or 1.0 -- returns a constant array. **This
    is the live case**, not an edge case: `q` saturates at 1.0 above about
    82% utilisation and the forecast runs 87-94%. A fully congested month has
    share 1.0 with no uncertainty left to draw, and NaN here would propagate
    into the basis and silently take the whole path with it.

    `context` names the month this draw is for, if the caller knows it. It
    reaches `beta_params` and appears only in the `ConcentrationClamped`
    warning, which the shipped gate does raise -- see that function.
    """
    q = _check_q(q)
    if _is_saturated(q):
        return np.full(size, q, dtype=float)
    a, b = beta_params(q, overdispersion=overdispersion, context=context)
    return rng.beta(a, b, size=size)
