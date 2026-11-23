"""Tests for the overdispersed month-level binding-share draw.

These tests exist because of a specific, costly failure. A first attempt drew
binding days independently, which is the natural thing to do and is wrong:
congestion is persistent, so the realised monthly share is far more variable
than independent days allow. The resulting price fan was 7x too narrow --
$1.30 from p05 to p95 against an $8.92 realised span -- and could never reach
the -$5.90 month that actually printed.

So the sharpest thing here is a *pair*. One test asserts this module's draw
reproduces the measured monthly-share sd of 0.379; its twin asserts that a
plain binomial over ~20 days gives 0.108. The twin is not decoration -- it is
what proves the first test discriminates between the right answer and the
wrong one that shipped.
"""
import ast
import warnings
from pathlib import Path

import numpy as np
import pytest

import dispersion
from dispersion import DAYS_REF, OVERDISPERSION, beta_params, draw_shares


def test_the_draw_reproduces_the_measured_overdispersion():
    """Observed monthly-share sd is 0.379. Independent days would give
    0.108 -- a 3.5x understatement, and the reason the first fan was 7x too
    narrow and could never reach -$5.90."""
    rng = np.random.default_rng(7)
    s = draw_shares(0.370, size=200_000, rng=rng)
    assert s.std() == pytest.approx(0.379, abs=0.03)


def test_an_independent_day_draw_would_be_rejected_by_that_test():
    """Proves the test above discriminates: a binomial over ~20 days gives
    sd 0.108, nowhere near 0.379."""
    rng = np.random.default_rng(7)
    binom = rng.binomial(20, 0.370, size=200_000) / 20
    assert binom.std() == pytest.approx(0.108, abs=0.01)


def test_the_draw_is_centred_on_q():
    rng = np.random.default_rng(7)
    for q in (0.1, 0.37, 0.9):
        assert draw_shares(q, 100_000, rng).mean() == pytest.approx(q, abs=0.01)


def test_shares_stay_within_the_unit_interval():
    rng = np.random.default_rng(7)
    s = draw_shares(0.5, 50_000, rng)
    assert s.min() >= 0.0 and s.max() <= 1.0


def test_a_degenerate_q_is_handled_without_nan():
    """q saturates at 1.0 above ~82% utilisation, and the live forecast runs
    87-94%, so this is the normal case, not an edge case."""
    rng = np.random.default_rng(7)
    for q in (0.0, 1.0):
        s = draw_shares(q, 1000, rng)
        assert np.isfinite(s).all()


def test_a_degenerate_q_returns_that_q_rather_than_something_near_it():
    """The live path runs here. A saturated month means every print binds, so
    the share must be exactly 1.0 -- not 0.9999 and certainly not a NaN that
    propagates into the basis and poisons the whole path."""
    rng = np.random.default_rng(7)
    assert (draw_shares(0.0, 1000, rng) == 0.0).all()
    assert (draw_shares(1.0, 1000, rng) == 1.0).all()


def test_an_overdispersion_of_one_collapses_to_the_binomial_width():
    """The widening is entirely in OVERDISPERSION, so setting it to 1 must
    land back on the independent-day answer this module exists to replace.
    That is what makes 3.5 a measured parameter rather than a fudge: dial it
    out and you recover the known-wrong case exactly."""
    rng = np.random.default_rng(7)
    s = draw_shares(0.370, 200_000, rng, overdispersion=1.0)
    assert s.std() == pytest.approx(0.108, abs=0.01)


def test_the_draw_reaches_the_fully_bound_months_a_binomial_never_could():
    """The realised -$5.90 month needed nearly every day to bind. Under
    independent days at q=0.37 a 20-day month binds on every day with
    probability 0.37^20, about 6e-9 -- so that month was unreachable, which
    is precisely why the first fan failed. The Beta puts real mass there."""
    rng = np.random.default_rng(7)
    s = draw_shares(0.370, 200_000, rng)
    binom = rng.binomial(20, 0.370, size=200_000) / 20
    assert (s > 0.95).mean() > 0.05
    assert (binom > 0.95).mean() < 1e-4


def test_beta_params_hit_the_requested_mean_and_variance():
    """The parameters are solved from the first two moments, so the moments
    have to come back out. Beta(a, b) has mean a/(a+b) and variance
    mean*(1-mean)/(a+b+1)."""
    q = 0.37
    a, b = beta_params(q)
    nu = a + b
    assert a / nu == pytest.approx(q, abs=1e-12)
    target = OVERDISPERSION**2 * q * (1 - q) / DAYS_REF
    assert q * (1 - q) / (nu + 1) == pytest.approx(target, rel=1e-12)


def test_the_concentration_is_clamped_rather_than_going_negative():
    """The variance formula can ask for more than q*(1-q), the most a
    distribution on [0, 1] with that mean can have. Above an overdispersion
    of sqrt(DAYS_REF) ~ 4.47 the implied concentration goes negative, and
    numpy's beta raises on a non-positive parameter rather than returning
    anything a caller could notice. So it is clamped, and the clamped draw is
    the maximum-variance case: a coin flip between a fully bound month and an
    unbound one."""
    a, b = beta_params(0.37, overdispersion=10.0)
    assert a > 0.0 and b > 0.0
    rng = np.random.default_rng(7)
    s = draw_shares(0.37, 50_000, rng, overdispersion=10.0)
    assert np.isfinite(s).all()
    assert s.min() >= 0.0 and s.max() <= 1.0
    assert s.std() == pytest.approx(np.sqrt(0.37 * 0.63), abs=0.02)


def test_the_clamp_is_reachable_at_the_shipped_overdispersion_and_warns():
    """The clamp was recorded as unreachable at the shipped 3.5 against a
    sqrt(DAYS_REF) = 4.47 threshold. That premise was false.

    `price.simulate` rescales the width by `overdispersion *
    sqrt(DAYS_REF/days)`, so a SHORT month asks for more spread than the
    constant states: 11 prints give 3.5*sqrt(20/11) = 4.719 > 4.472, the
    concentration goes negative, the clamp engages, and the month is drawn
    as a Bernoulli on {0, 1} rather than the sqrt-rescaled Beta this module
    documents.

    **No month in the shipped panel trips it any more.** When this was
    written the panel's 2024-10 carried 11 prints, from a 500-print daily
    source; the panel now reads a longer source where that month has 22 and
    the shortest month in 56 has 17, which asks 3.796 against the 4.472
    threshold. So the clamp is an unexercised guard, and this test is now a
    property of the function rather than a report about the data -- which
    is why it passes 11 explicitly instead of reading it off the panel."""
    short = OVERDISPERSION * np.sqrt(DAYS_REF / 11.0)
    assert short > np.sqrt(DAYS_REF)
    assert short == pytest.approx(4.7194, abs=1e-4)
    assert DAYS_REF / short**2 - 1.0 < 0.0

    with pytest.warns(dispersion.ConcentrationClamped, match="11"):
        beta_params(0.0003, overdispersion=short, context="2024-10, 11 prints")

    rng = np.random.default_rng(7)
    with pytest.warns(dispersion.ConcentrationClamped):
        drawn = draw_shares(0.37, 50_000, rng, overdispersion=short)
    # Numerically the coin flip: all but a handful of draws in 50,000 sit
    # within a denormal of 0 or 1, which is the maximum-variance case and not
    # the Beta that was asked for.
    assert (np.minimum(drawn, 1.0 - drawn) < 1e-30).mean() > 0.999
    assert drawn.mean() == pytest.approx(0.37, abs=0.01)
    assert drawn.std() == pytest.approx(np.sqrt(0.37 * 0.63), abs=0.01)


def test_a_full_length_month_does_not_trip_the_clamp():
    """The discriminating twin: a warning that fired on every month would be
    filtered out and tell nobody anything. On the shipped 56-month panel
    NO month trips it -- the shortest carries 17 prints and asks 3.796
    against the 4.472 threshold -- so the guard is unexercised and the
    range below is the one the panel actually occupies."""
    for days in (17, 18, 19, 20, 21, 22):
        spread = OVERDISPERSION * np.sqrt(DAYS_REF / float(days))
        assert spread < np.sqrt(DAYS_REF)
        with warnings.catch_warnings():
            warnings.simplefilter("error", dispersion.ConcentrationClamped)
            beta_params(0.37, overdispersion=spread)


def test_the_constants_carry_their_measured_provenance():
    """Both are numbers someone has to be able to find and argue with, not
    literals inside a formula.

    3.5 was 0.379/0.108, measured on 500 daily prints over 25 months. On
    the shipped 1,135-print, 56-month panel the same ratio is **3.32**, and
    the constant is INHERITED rather than re-centred -- see the module
    docstring for what keeping it costs (a share draw about 5% wider than
    the current panel supports). 20 remains the panel's mean prints per
    month, now 20.3."""
    assert OVERDISPERSION == 3.5
    assert DAYS_REF == 20
    assert draw_shares(0.37, 100, np.random.default_rng(7)).std() == pytest.approx(
        draw_shares(
            0.37, 100, np.random.default_rng(7), overdispersion=OVERDISPERSION
        ).std()
    )


def test_a_q_outside_the_unit_interval_is_refused():
    """q is a fraction of days. A value outside [0, 1] means the congestion
    fit upstream extrapolated off its own support, and silently clipping it
    would hide that."""
    rng = np.random.default_rng(7)
    for bad in (-0.01, 1.01, float("nan")):
        with pytest.raises(ValueError, match="fraction"):
            draw_shares(bad, 10, rng)


def test_beta_params_refuses_a_degenerate_q_and_says_where_to_go():
    """There is no Beta with mean exactly 0 or 1, so this cannot be answered
    in Beta parameters. Returning NaN would push the problem downstream into
    the price path; raising sends the caller to draw_shares, which handles
    the saturated month that the live forecast actually sits in."""
    for q in (0.0, 1.0):
        with pytest.raises(ValueError, match="draw_shares"):
            beta_params(q)


def test_this_module_does_not_import_congestion():
    """q arrives as a bare float on purpose. The expected binding frequency
    and the spread around it are separate claims measured from separate
    things, and keeping the import out is what lets either be replaced
    without touching the other."""
    tree = ast.parse(Path(dispersion.__file__).read_text())
    imported = {
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    } | {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert "congestion" not in imported
