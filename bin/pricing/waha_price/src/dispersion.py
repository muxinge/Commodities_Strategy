"""From an expected binding frequency to a DRAW of the month's realised share.

A month's Waha price depends on what fraction of that month's days printed a
negative price, and `congestion` gives the *expected* fraction `q` from
pipeline utilisation. This module turns that expectation into a draw of the
share actually realised. The whole point of it is that the draw must be far
wider than a binomial, and it exists because a first attempt got that wrong.

WHY NOT INDEPENDENT DAYS
------------------------
Congestion is persistent, not independent day to day. Measured on the 1,135
daily Waha prints the 56-month panel is built from, the binding-day indicator
has lag-1 autocorrelation **+0.792** and lag-5 **+0.553**; the mean
consecutive binding run is **6.2 days** and the longest is **90**. Under
independent draws at the panel's q=0.231 the mean binding run would be
**1.3 days**. A pipeline does not decongest overnight -- the thing that bound
yesterday is a physical constraint that is still there today -- so a bound
day is strong evidence the next day binds too.

Those four numbers read **+0.844**, **+0.672**, **10.1 days** and **90** on
the 500-print, 25-month file this module was written against. The persistence
is weaker on the longer window and it is the same phenomenon: the 2022-2023
stretch the new source adds ran almost no negative days at all -- before PHP
and Matterhorn and before the 2024 takeaway squeeze -- so the runs it
contributes are clear-day runs rather than binding ones.

That persistence lands entirely in the monthly aggregate. The observed
monthly binding share has sd **0.3132**; an independent-day binomial over 20
prints at the same mean gives **0.0942**. The ratio is **3.32x** -- the
shipped `OVERDISPERSION` is 3.5, measured as 0.379/0.108 on the old file and
deliberately kept; see that constant for why, and for what keeping it costs.

THE FAILURE THIS PREVENTS
-------------------------
A first attempt drew days independently. The resulting price fan was **$1.30
from p05 to p95** -- 10x too narrow against the 56-month panel's $13.39
realised span, 7x against its own p05-p95 of $8.80 -- and it could never
reach the realised **-$5.71** month, because that month needed nearly every
day to bind and independent days make that outcome a 1-in-10^8 event.
Coverage, which is this layer's gate, is unreachable with a fan that narrow:
it scored 4/25 = 16% on a 90% band, and `backtest.py` still rebuilds the
construction on every run. Everything below is in service of not doing that
again.

HOW
---
A Beta with mean `q` and variance `OVERDISPERSION**2 * q*(1-q)/DAYS_REF`.
Beta(a, b) has mean `a/(a+b)` and variance `mean*(1-mean)/(a+b+1)`, so
writing `nu = a + b` for the concentration, matching the two moments gives

    nu = DAYS_REF / overdispersion**2 - 1,   a = q*nu,   b = (1-q)*nu

Note `nu` does not depend on `q`: the widening is the same multiple of the
binomial width everywhere, which is what "3.5x overdispersion" should mean.
At the shipped constants nu is 0.633, so both `a` and `b` are below 1 and
the density is **U-shaped**. That is not an artefact to fix -- **31 of the
panel's 56 months print a share of exactly 0 or exactly 1** (28 and 3), and
with binding runs averaging 6.2 days against a 20-print month, months really
are mostly-bound or mostly-free. The thin middle is the measurement showing
through.

Two cases need care:

- **`q` at exactly 0.0 or 1.0 returns a constant array.** There is no Beta
  with mean exactly 0 or 1, and numpy raises on a zero shape parameter, so a
  saturated month is served as the constant it is. A NaN here would travel
  straight into the basis.

  **This is a guard, not the live case, and it used to be documented as the
  live case.** The claim was that `q` saturates at 1.0 above roughly 82%
  utilisation while the forecast runs 87-94%. Neither half holds: on the
  56-month fit the off-summer logit passes 0.95 only at 90.4%, and
  `congestion.Q_MAX` caps the returned `q` at **0.98**, so `QFit.q` cannot
  return 1.0 at any utilisation at all. Every month of the live forecast --
  which runs **83-97%** -- arrives here as an ordinary Beta draw, the top of
  the band at q = 0.98 exactly. The branch is reached only by a caller
  passing 0.0 or 1.0 directly, which is worth keeping: it is a real value of
  the argument's type, and the sqrt-rescaled alternative is a crash.

- **The requested variance can exceed `q*(1-q)`**, which is the most any
  distribution on [0, 1] with mean `q` can have -- it is the variance of the
  coin flip on {0, 1}. That happens once `overdispersion` passes
  `sqrt(DAYS_REF)` ~ 4.47, and it drives `nu` negative, which numpy rejects
  outright. The concentration is clamped to stay strictly positive instead,
  which serves the maximum-variance case rather than a crash.

  **The clamp is reachable at the shipped `OVERDISPERSION = 3.5`, and it no
  longer fires on any month of the panel.** The reachability is real and is
  the half that survived: the constant is not what reaches this function,
  because `price.simulate` rescales it to the month's own print count,
  `overdispersion * sqrt(DAYS_REF/days)`, so a SHORT month asks for more
  spread than the constant states. The ceiling is crossed at **12 prints or
  fewer** (`3.5*sqrt(20/12) = 4.518` against 4.472), and `MIN_PRINTS_PER_MONTH
  = 10` lets such a month into the panel.

  What changed is that this panel does not contain one. On the 25-month
  panel 2024-10 carried **11 prints** and asked for `3.5*sqrt(20/11) =
  4.719`, so one month of the 25 was drawn as a Bernoulli on {0, 1} rather
  than the sqrt-rescaled Beta described above, inside the component's own
  coverage gate. On the 56-month panel that month has 22, and the shortest
  months are the four with **17 prints** (2022-07, 2022-11, 2023-06,
  2025-11), which ask 3.796 and stay inside the ceiling. So the clamp is now
  a guard on a month shape the panel does not have rather than a live
  substitution. It still warns, because the substitution is otherwise
  invisible and the next short month to arrive should announce itself rather
  than be found out from the source: `ConcentrationClamped` names the month
  and the print count.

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
#: Waha prints per month is **20.27** over the 56 months and 1,135 prints --
#: business days, not calendar days, because a day with no print is not a day
#: that failed to bind -- so 20 is still the right reference and this is one
#: of the few numbers here the longer panel left alone. This is the `n` in the
#: binomial being compared against, so it sets what "wider than binomial" is
#: wider THAN; changing it rescales the variance.
DAYS_REF = 20

#: The ratio of realised monthly-share sd to the independent-day binomial sd.
#: **INHERITED, not currently measured.** 3.5 is 0.379 / 0.108, measured on
#: the 500 daily prints over 25 months this module was built against. On the
#: shipped panel -- 1,135 prints over 56 months -- the same measurement is
#: **0.3132 / 0.0942 = 3.32**, and the constant has deliberately not been
#: moved to it.
#:
#: Why not: re-centring a live parameter is a modelling decision, not a
#: docstring repair. This number sets the width of every share draw, which
#: sets the published p05-p95 and the `coverage` the gate is scored on, so
#: changing it changes the component's headline result and would have to be
#: argued and re-backtested rather than slipped in while fixing prose. The
#: precedent is `publish.LOOSE_FLOOR` / `publish.BINDING_CEILING`, which are
#: inherited from the same 25-month panel for the same reason.
#:
#: What keeping it costs, measured: the share draw is **5.3% wider** than
#: this panel supports (3.5 / 3.32), and on the price fan that is worth less
#: than it sounds because the residual bootstrap dominates the width -- the
#: p05-p95 at a $3.00 forward and seed 7 is 3.2% wider at 80% utilisation,
#: 1.6% at 90% and 0.9% at 85%. So the shipped fan is slightly conservative,
#: in the direction that flatters coverage, by a margin of roughly a nickel
#: on a six-dollar band. A coverage number that passed by less than that
#: should not be read as passing.
#:
#: It remains the aggregate shadow of the day-to-day persistence -- lag-1
#: autocorrelation +0.792, lag-5 +0.553, binding runs averaging 6.2 days and
#: reaching 90 -- which is why a parameter this large is a measurement
#: rather than a widening fudge, even at the inherited value. Setting it to
#: 1.0 recovers the independent-day draw that produced a fan 7x too narrow,
#: and a test pins that.
OVERDISPERSION = 3.5

#: Floor on the Beta concentration when the requested variance exceeds the
#: maximum a distribution on [0, 1] can have. At this value the draw is
#: effectively the coin flip on {0, 1} with P(1) = q, which IS that maximum --
#: so the clamp degrades to the widest honest answer rather than raising.
MIN_CONCENTRATION = 1e-6

#: How close to 0 or 1 counts as saturated. The Beta solution has no limit at
#: the boundary, so the saturated case is answered directly instead of by a
#: shape parameter small enough to be luck. The live forecast does NOT sit at
#: the boundary -- `congestion.Q_MAX` holds it at 0.98 -- which this comment
#: used to assert the opposite of; the tolerance is here for a caller that
#: hands in a bare 0.0 or 1.0, not for the shipped path.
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

    Not the live case, whatever this docstring used to say. `congestion.Q_MAX`
    caps `q` at 0.98, so `QFit.q` never returns 1.0 at any utilisation, and
    the live forecast's 83-97% band arrives as ordinary Beta draws. This is
    the guard for a caller handing in 0.0 or 1.0 directly.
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
    width at every frequency -- which is what the inherited 3.5x claims. (The
    current panel measures 3.32; see `OVERDISPERSION` for why the constant is
    kept where it is and what that costs.)

    The concentration is clamped at `MIN_CONCENTRATION`. Past an
    overdispersion of `sqrt(DAYS_REF)` ~ 4.47 the requested variance exceeds
    `q*(1-q)`, the most a distribution on [0, 1] with this mean can have, and
    `nu` goes negative -- which numpy's `beta` rejects. The clamp serves that
    maximum-variance case instead, and **warns**: it is still reachable at
    the shipped constant once `simulate` rescales for a month of 12 prints or
    fewer, and the Bernoulli it degrades to is not the distribution this
    module documents. It no longer fires inside the coverage gate -- on the
    25-month panel the 11-print 2024-10 tripped it; the 56-month panel's
    shortest months carry 17 prints. `context` is whatever the caller can say
    about which month that was -- it is appended to the warning and used for
    nothing else.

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
            f"{OVERDISPERSION} is the shipped value, inherited from the "
            f"25-month measurement against the current panel's 3.32."
        )
    if _is_saturated(q):
        raise ValueError(
            f"q = {q} saturates, and no Beta has mean exactly 0 or 1, so "
            f"there are no shape parameters to return. `congestion.QFit.q` "
            f"caps at Q_MAX and cannot produce this, so it came from a "
            f"caller passing a bare 0.0 or 1.0; call `draw_shares`, which "
            f"serves a saturated month as the constant share it is."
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
    the basis stage prices. It is wider than a binomial by the shipped 3.5x
    (the panel now measures 3.32; see `OVERDISPERSION`), because congestion
    persists: 2026-04, the month that printed -$5.71, bound on every one of
    its 21 prints, and independent days put that at roughly 1-in-10^8.

    A saturated `q` -- exactly 0.0 or 1.0 -- returns a constant array. **This
    is a guard and not the live case**, which is the reverse of what this
    docstring used to say: `congestion.Q_MAX` caps `q` at 0.98, so the
    83-97% band the live forecast runs in arrives here as Beta draws and
    never as a constant. A fully congested month would have share 1.0 with no
    uncertainty left to draw, and NaN here would propagate into the basis and
    silently take the whole path with it, so the case is answered rather than
    left to a shape parameter small enough to be luck.

    `context` names the month this draw is for, if the caller knows it. It
    reaches `beta_params` and appears only in the `ConcentrationClamped`
    warning, which no month of the shipped panel now raises -- see that
    function.
    """
    q = _check_q(q)
    if _is_saturated(q):
        return np.full(size, q, dtype=float)
    a, b = beta_params(q, overdispersion=overdispersion, context=context)
    return rng.beta(a, b, size=size)
