"""Tests for the basis-on-share fit, the Henry Hub leg, and the path draw.

This is where the three stages become a price, so the tests here are mostly
about things the earlier stages cannot see.

Three groups are load-bearing. The floor pair says no path prints below the
shut-in floor, and -- because at a $60 netback nothing reaches it and a
missing clip would pass -- that the clip does fire once the netback is
dropped to $20. The bootstrap pair says the residual draw is the empirical
one and not a Gaussian, and ON THE 56-MONTH PANEL THE REASON FOR THAT HAS
CHANGED SIDES. The worst residual is now -$2.38 against a residual sd of
$1.68 -- 1.42 sd rather than the 2.9 sd the 25-month panel's -$2.94 was
against $1.01 -- so a Gaussian reaches it 7.8% of the time against the
once-in-56 (1.8%) the pool actually measures. The Gaussian is now the FATTER
lower tail, and what the empirical draw buys is the BOUND: 56 atoms cannot
produce a 57th, so no path's basis can print below -$8.7112, where a Gaussian
would break that invariant on nearly a tenth of its draws. The pool's long
tail is on the UPSIDE (+$4.74 = 2.82 sd, skew +1.21), which is where a
Gaussian understates it.

The third group is the fan in the 87-94% utilisation band the live forecast
runs in, past the top of the panel, which is exactly where a quietly
collapsing fan would never be noticed. It does not collapse -- $6.17 p05-p95
at 90% against $9.89 at 80% -- and the granularity freeze that used to start
at 87% has MOVED AND NARROWED: 56 residual atoms give the band a finer grain
than 25 did, so it keeps reading utilisation down to a plateau at
90.75-91.25%, where the width is $6.01510263 to the eighth decimal while q
moves 0.955 -> 0.962 and both edges sit inside one atom. Off-summer q now
reaches its cap at 93.0% rather than 88.8%, and above that the fan is
bit-identical by input identity. Those two tests exist so that the limitation
is a documented, failing-on-change fact rather than something the next person
rediscovers from a coverage backtest.
"""
import warnings

import numpy as np
import pytest

from congestion import QFit, fit, monthly_panel, panel_inputs
from dispersion import OVERDISPERSION, ConcentrationClamped
from floor import shut_in_floor
from price import fit_basis, simulate

#: The scalar Henry Hub the panel's basis is taken against in these tests.
#: The slope and the R2 do not depend on it -- only the intercept shifts --
#: and a test below pins that.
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


def test_the_basis_on_share_relationship_matches_the_measurement(basisfit):
    """price = +2.943 - 6.277*s, R2 0.583, residual sd $1.68 on outright.
    Fitted on basis the slope is the same; only the intercept shifts by HH.

    All three moved with the panel. On the 25 months it was +1.984 - 4.935*s,
    R2 0.780, residual sd $1.01; the 56-month panel reaches back to 2022,
    when utilisation ran near 59% and the basis printed +$7, so the line is
    steeper, the fit is looser and the residual pool is two thirds wider.
    The wider pool is what every band in this file is drawn from."""
    assert basisfit.slope == pytest.approx(-6.277, abs=0.3)
    assert basisfit.r2 == pytest.approx(0.583, abs=0.05)
    assert basisfit.residual_sd == pytest.approx(1.678, abs=0.25)


def test_the_share_beats_utilisation_as_the_regressor(panel, basisfit):
    """THE MARGIN THIS ARGUMENT RESTED ON HAS ALL BUT GONE, and that is the
    measurement rather than a complaint about it.

    R2 0.583 on the share against **0.564** on utilisation directly. On the
    25-month panel the same comparison was 0.780 against 0.047 -- a 0.73 gap,
    which is what "three stages and not one" was argued from. On 56 months
    the gap is **0.019**, because a panel spanning 59%-86% utilisation has
    enough range for a straight line to track the price without the logistic
    in between. The architecture is still ahead, by a margin no longer worth
    quoting as evidence; what justifies the share stage now is that it is a
    bounded quantity with a mechanism, not its R2.

    Measured four ways on this panel: 0.564 unweighted, 0.557 day-weighted,
    0.629 with the summer term added. The plan's figure for this regression
    was 0.218, which is not any of them -- on the 25-month panel it was not
    any of 0.047/0.056/0.172 either, so that number was measured on some
    other utilisation series and the comparison has to be run here."""
    util = panel["util"].to_numpy(float)
    price = panel["price"].to_numpy(float)
    design = np.column_stack([np.ones(len(util)), util])
    beta, *_ = np.linalg.lstsq(design, price, rcond=None)
    on_util = 1.0 - np.sum((price - design @ beta) ** 2) / np.sum(
        (price - price.mean()) ** 2
    )
    assert on_util == pytest.approx(0.564, abs=0.02)
    # PINNED as a gap, not as `> on_util + 0.3`: the old inequality held by
    # 0.73 and now holds by 0.019, so an inequality with slack in it would
    # have hidden the collapse instead of reporting it.
    assert basisfit.r2 > on_util
    assert basisfit.r2 - on_util == pytest.approx(0.019, abs=0.005)


def test_the_henry_hub_reference_moves_only_the_intercept(panel, basisfit):
    """HH is not modelled, so the share relationship cannot depend on which
    level the basis is taken against. If the slope moved with it, the model
    would be quietly fitting Henry Hub."""
    other = fit_basis(panel, hh_reference=HH + 1.50)
    assert other.slope == pytest.approx(basisfit.slope, abs=1e-9)
    assert other.r2 == pytest.approx(basisfit.r2, abs=1e-9)
    assert other.residual_sd == pytest.approx(basisfit.residual_sd, abs=1e-9)
    assert other.intercept == pytest.approx(basisfit.intercept - 1.50, abs=1e-9)


def test_a_per_month_henry_hub_reference_is_accepted(panel, basisfit):
    """A scalar reference leaves Henry Hub's own month-to-month movement in
    the residuals, which widens the fan with risk the model says it does not
    carry. Passing the realised monthly HH is the fix, so the signature has
    to take it."""
    flat = np.full(len(panel), HH)
    assert fit_basis(panel, hh_reference=flat).intercept == pytest.approx(
        basisfit.intercept, abs=1e-9
    )

    varying = HH + np.linspace(-0.75, 0.75, len(panel))
    moved = fit_basis(panel, hh_reference=varying)
    assert moved.residual_sd != pytest.approx(basisfit.residual_sd, abs=1e-6)

    with pytest.raises(ValueError, match="scalar nor one value"):
        fit_basis(panel, hh_reference=np.zeros(len(panel) - 1))


def test_no_simulated_path_prints_below_the_shut_in_floor(qfit, basisfit):
    """The floor is an UNEXERCISED economic guard, not the thing that rescues
    an impossible extrapolation.

    The claim this test used to carry -- that the slope fitted on the observed
    range reaches an impossible -$18.01 at 94.5% utilisation, below the
    -$12.89 floor -- does not reproduce on this panel. Regressing the
    monthly price on utilisation directly and reading it at 94.5% gives
    -$4.84 (all 56 months), -$4.83 (day-weighted), -$6.02 (non-summer) and
    -$6.14 (non-summer day-weighted); at u = 1.00 the deepest of those is
    -$8.16. Not one of them is below the floor, so nothing in the
    extrapolation is impossible and the floor is not currently holding
    anything up. `test_the_floor_actually_clips_when_it_is_reachable` is what
    keeps the clip honest instead.

    The 25-month panel read -$1.48/-$1.66/-$8.64/-$8.88 here, and -$11.79 at
    u = 1.00. The unweighted readings got three dollars deeper and the
    non-summer ones two and a half dollars shallower, because the 2022 months
    put real low-utilisation, high-price observations under the line; the
    four readings now sit within $1.30 of each other instead of spanning
    $7.40, and the conclusion is the same at every one of them."""
    out = simulate(
        util=1.00,
        summer=False,
        hh_forward=HH,
        qfit=qfit,
        basisfit=basisfit,
        paths=5000,
        rng=np.random.default_rng(7),
    )
    assert out.min() >= shut_in_floor() - 1e-9


def test_the_utilisation_extrapolation_does_not_reach_the_floor(panel):
    """The honest version of the -$18.01 claim, measured four ways.

    A price-on-utilisation line read at 94.5% gives -$4.84 unweighted and
    -$6.14 on the non-summer day-weighted months -- the steepest honest
    reading, and the one the winter forecast rides. The floor is -$12.89. The
    gap is more than $4.70 even at u = 1.00, so the floor bounds an
    extrapolation that nothing reaches: an unexercised guard, which is a
    different and weaker claim than the one this component used to publish.

    On the 25-month panel these four read -$1.48/-$1.66/-$8.64/-$8.88 and the
    deepest at u = 1.00 was -$11.79, within $1.10 of the floor. The 56-month
    panel pulls the non-summer readings UP, so the guard is further from
    binding than it was, not closer."""
    util = panel["util"].to_numpy(float)
    price = panel["price"].to_numpy(float)
    days = panel["days"].to_numpy(float)
    non_summer = ~panel["summer"].to_numpy(bool)

    def at(u, mask, weights=None):
        x, y = util[mask], price[mask]
        design = np.column_stack([np.ones(len(x)), x])
        if weights is None:
            beta, *_ = np.linalg.lstsq(design, y, rcond=None)
        else:
            root = np.sqrt(weights[mask])
            beta, *_ = np.linalg.lstsq(design * root[:, None], y * root, rcond=None)
        return float(beta[0] + beta[1] * u)

    everything = slice(None)
    assert at(0.945, everything) == pytest.approx(-4.84, abs=0.01)
    assert at(0.945, everything, days) == pytest.approx(-4.83, abs=0.01)
    assert at(0.945, non_summer) == pytest.approx(-6.02, abs=0.01)
    assert at(0.945, non_summer, days) == pytest.approx(-6.14, abs=0.01)

    floor = shut_in_floor()
    assert floor == pytest.approx(-12.89, abs=0.01)
    for u in (0.945, 1.00):
        for mask, weights in (
            (everything, None), (everything, days),
            (non_summer, None), (non_summer, days),
        ):
            assert at(u, mask, weights) > floor + 1.0


def test_the_floor_actually_clips_when_it_is_reachable(qfit, basisfit):
    """The test above passes vacuously at a $60 netback and a $3 forward: the
    deepest path there is -$5.7112 (the -$8.7112 basis bound plus the $3.00
    forward) against a -$12.89 floor, so nothing is clipped and a missing
    clip would not be noticed. At a $20 netback the floor is -$4.30 and the
    clip has to fire.

    The bound was -$8.8952 on the 25-month panel; the 56-month pool's worst
    residual is shallower (-$2.38 against -$2.94) and its slope steeper, and
    the two nearly cancel."""
    shallow = shut_in_floor(oil_netback=20.0)
    out = simulate(
        util=1.00,
        summer=False,
        hh_forward=HH,
        qfit=qfit,
        basisfit=basisfit,
        paths=5000,
        rng=np.random.default_rng(7),
        floor=shallow,
    )
    assert out.min() == pytest.approx(shallow, abs=1e-9)
    assert (out <= shallow + 1e-9).mean() > 0.01


def test_higher_utilisation_lowers_the_median_price(qfit, basisfit):
    def median(util):
        return float(
            np.median(
                simulate(
                    util=util,
                    summer=False,
                    hh_forward=HH,
                    qfit=qfit,
                    basisfit=basisfit,
                    paths=20_000,
                    rng=np.random.default_rng(7),
                )
            )
        )

    assert median(0.90) < median(0.74)


def test_summer_lifts_the_price_at_the_same_utilisation(qfit, basisfit):
    """The season sits inside q, so it reaches the price only through the
    share. Summer 2026 ran the panel's highest utilisation with zero negative
    days, and the price has to show that."""

    def median(summer):
        return float(
            np.median(
                simulate(
                    util=0.86,
                    summer=summer,
                    hh_forward=HH,
                    qfit=qfit,
                    basisfit=basisfit,
                    paths=20_000,
                    rng=np.random.default_rng(7),
                )
            )
        )

    assert median(True) > median(False)


def test_the_price_moves_one_for_one_with_the_henry_hub_forward(qfit, basisfit):
    """HH is not modelled. A $1 change in the forward must move the price by
    $1, because only the basis is ours."""

    def median(hh_forward):
        return float(
            np.median(
                simulate(
                    util=0.80,
                    summer=False,
                    hh_forward=hh_forward,
                    qfit=qfit,
                    basisfit=basisfit,
                    paths=20_000,
                    rng=np.random.default_rng(7),
                )
            )
        )

    assert median(4.00) - median(3.00) == pytest.approx(1.00, abs=0.05)


def test_the_fan_is_wide_enough_to_contain_the_realised_span(qfit, basisfit):
    """The realised monthly span is $13.39 over the 56-month panel (-$5.71 to
    +$7.68), against $8.92 over the 25 months this was first measured on. The
    first attempt produced a p05-p95 of $1.30 -- 10x too narrow against the
    span, 7x against the panel's own p05-p95 of $8.80 -- by drawing days
    independently."""
    out = simulate(
        util=0.80,
        summer=False,
        hh_forward=HH,
        qfit=qfit,
        basisfit=basisfit,
        paths=20_000,
        rng=np.random.default_rng(7),
    )
    lo, hi = np.percentile(out, [5, 95])
    assert hi - lo > 3.0


def _width(qfit, basisfit, util, summer=False, **kwargs):
    out = simulate(
        util=util,
        summer=summer,
        hh_forward=HH,
        qfit=qfit,
        basisfit=basisfit,
        paths=20_000,
        rng=np.random.default_rng(7),
        **kwargs,
    )
    lo, hi = np.percentile(out, [5, 95])
    return float(hi - lo)


def test_the_fan_does_not_collapse_where_the_forecast_actually_runs(qfit, basisfit):
    """The live forecast runs 83-97% utilisation, the top of it above the
    0.98 cap, where the share draw is nearly a point mass. The fan there must
    stay a fan: this is the regime the model exists to speak about and the one
    place a silent collapse would never be seen.

    Measured: $9.89 p05-p95 at 80% utilisation and $6.17 at 90%. It narrows
    by 38%, which is the cap's doing and is recorded rather than smoothed
    over -- $6.17 is narrower than the panel's own $8.80 p05-p95, so the band
    in the live regime is tighter than the history behind it.

    Both widths grew with the panel, $6.23 -> $9.89 and $3.82 -> $6.17,
    because the residual pool they bootstrap from went from 25 atoms with an
    sd of $1.01 to 56 with $1.68. The ratio is what the test is about and it
    barely moved: 61% then, 62% now."""
    assert _width(qfit, basisfit, 0.80) == pytest.approx(9.89, abs=0.4)
    assert _width(qfit, basisfit, 0.90) == pytest.approx(6.17, abs=0.4)
    assert _width(qfit, basisfit, 0.90) > 0.5 * _width(qfit, basisfit, 0.80)


def test_off_summer_the_band_stops_reading_utilisation_in_a_plateau_at_91_percent(
    qfit, basisfit
):
    """A limitation, pinned so it is noticed rather than rediscovered -- and
    on the 56-month panel it MOVED UP AND NARROWED, which is the finding.

    It used to sit at 87.0-88.5%, where q ran 0.9592 -> 0.9775 and the
    p05-p95 width was $3.82248744 at all three. On 56 residual atoms the band
    has a finer grain, so it keeps reading utilisation through that range
    ($7.38 at 87%, $6.80 at 88%, $6.49 at 88.5%) and the plateau has shrunk
    to **90.75-91.25%**: q is 0.9551, 0.9590 and 0.9625 -- three genuinely
    different share distributions -- and the width is the same to the eighth
    decimal, **$6.01510263**, because both edges of the band land inside the
    same residual atom and stay there as q moves. The plateau is not even
    contiguous: 91.3% breaks it at $6.17 before 91.4-91.75% returns to
    $6.01510263.

    The utilisations are deliberately all BELOW the cap. Above 93.0% `q`
    returns exactly Q_MAX -- 88.8% on the old panel, and the shift is the
    slope going from 40.9 to 37.1 against a lower intercept -- so `simulate`
    is fed an identical input and returns a bit-identical array; equality
    there is input identity and proves nothing about the fan. Only the
    sub-cap points are evidence.

    In summer the same utilisations give three different widths, which is
    what shows this is the share saturating rather than the code ignoring its
    argument."""
    flat = [_width(qfit, basisfit, u) for u in (0.9075, 0.910, 0.9125)]
    for width in flat[1:]:
        assert width == pytest.approx(flat[0], abs=1e-8)
    assert flat[1] == pytest.approx(6.0151026, abs=1e-6)
    # Three different q at those three utilisations, all under the cap: the
    # width is not responding to an input that is moving.
    assert [round(float(qfit.q(u, False)), 4) for u in (0.9075, 0.910, 0.9125)] == [
        0.9551, 0.9590, 0.9625
    ]
    # And the range that USED to be the plateau now moves $0.89 across it,
    # which is the half of this measurement that changed.
    moving = [_width(qfit, basisfit, u) for u in (0.87, 0.88, 0.885)]
    assert moving == [
        pytest.approx(x, abs=0.05) for x in (7.3817, 6.8009, 6.4904)
    ]
    assert moving[0] - moving[2] == pytest.approx(0.89, abs=0.05)

    summer = [_width(qfit, basisfit, u, summer=True) for u in (0.87, 0.90, 0.94)]
    assert len({round(w, 6) for w in summer}) == 3

    # BOTH edges on an atom inside the plateau, which is the mechanism the
    # published caveat names. The *share of draws* sitting on an atom is NOT
    # two thirds down here -- it is 42% at 90.75% utilisation and 48% at
    # 91.25%, rising to 67% only at the cap -- so the caveat quotes both
    # figures rather than the capped one alone.
    atoms = HH + basisfit.intercept + basisfit.slope + basisfit.residuals
    on_atom = []
    for util in (0.9075, 0.9125):
        out = simulate(
            util=util, summer=False, hh_forward=HH, qfit=qfit,
            basisfit=basisfit, paths=20_000, rng=np.random.default_rng(7),
        )
        low, high = np.percentile(out, [5, 95])
        # To the published six decimals rather than to the bit: at 90.75% the
        # p95 interpolates between an atom draw and a share-0.99999999 one,
        # landing 4.4e-9 off. That is still inside an atom as far as anything
        # downstream can tell, and it is why the width agrees to 1e-8.
        assert np.abs(low - atoms).min() < 1e-6, util
        assert np.abs(high - atoms).min() < 1e-6, util
        on_atom.append(
            float((np.abs(out[:, None] - atoms[None, :]).min(axis=1) < 1e-12).mean())
        )
    assert on_atom[0] == pytest.approx(0.42, abs=0.02)
    assert on_atom[1] == pytest.approx(0.48, abs=0.02)


def test_the_lower_edge_of_the_live_band_is_one_of_the_panel_residuals(
    qfit, basisfit
):
    """Why that band stops moving. At 90% utilisation q is 0.9416 -- no
    longer the capped 0.98 the old panel gave here, since the cap has moved
    to 93% -- and 33% of the distribution's mass still sits on 56 atoms:
    intercept, full slope, one residual. The p05 lands on one of them, which
    is to say the lower edge of the quoted interval is a residual order
    statistic and carries no share information whatsoever. The p95 is the
    only edge the share draw still moves, and it moves it $0.68 above the
    residuals' own p95.

    Both figures fell with the panel -- 68% of draws on an atom and a $1.60
    lift on 25 residuals -- for the same reason the plateau narrowed: 56
    atoms are a finer grid, so a given percentile is less often pinned to one
    of them.

    This is the sharp version of the test above: it says *why* the width is
    frozen, so that a change in Q_MAX or in the residual count shows up here
    as a specific failure rather than a vague one."""
    out = simulate(
        util=0.90,
        summer=False,
        hh_forward=HH,
        qfit=qfit,
        basisfit=basisfit,
        paths=20_000,
        rng=np.random.default_rng(7),
    )
    bound = HH + basisfit.intercept + basisfit.slope
    atoms = bound + basisfit.residuals
    on_atom = np.abs(out[:, None] - atoms[None, :]).min(axis=1) < 1e-12
    assert on_atom.mean() == pytest.approx(0.33, abs=0.05)

    lo, hi = np.percentile(out, [5, 95])
    assert np.abs(lo - atoms).min() < 1e-9
    lift = hi - (bound + np.percentile(basisfit.residuals, 95))
    assert lift == pytest.approx(0.68, abs=0.2)


def test_the_tail_bound_is_on_the_basis_and_moves_with_the_forward(
    qfit, basisfit
):
    """The deepest print this fan can draw is bounded on the BASIS, not on the
    outright, and the difference is the whole of the risk model's tail.

    The invariant is `basis >= intercept + slope + min(residual)` = -$8.7112:
    a share of 1.00 and the worst of 56 residuals, with no Henry Hub in it at
    all. The OUTRIGHT bound is that number plus the forward, so the -$5.71
    this panel's deepest month printed is only its value at a $3.00 forward.
    The live run's own `waha_price_paths.csv` reaches -$6.245 in 2027-04
    against a $2.466 forward, which is $0.53 worse than a consumer told
    "-$5.71, to the cent" would provision for.

    The 25-month pool bounded the basis at -$8.8952 and the outright at
    -$5.8952 at a $3.00 forward. Both moved by 18 cents, and the point of
    this test is that neither of them is a constant: a bound quoted without
    the forward it was measured at is the one thing the risk model must not be
    handed, and a bound quoted without the residual pool it came from goes
    stale the next time the panel grows.

    Pinned across four forwards for the first reason."""
    bound = float(
        basisfit.intercept + basisfit.slope + basisfit.residuals.min()
    )
    assert bound == pytest.approx(-8.7112, abs=1e-4)

    for hh in (0.00, 2.466, HH, 5.50):
        out = simulate(
            util=1.00,
            summer=False,
            hh_forward=hh,
            qfit=qfit,
            basisfit=basisfit,
            paths=20_000,
            rng=np.random.default_rng(7),
        )
        basis = out - hh
        # The bound holds...
        assert basis.min() >= bound - 1e-9
        # ...and is REACHED, so it is the bound rather than merely an
        # inequality nothing tests.
        assert basis.min() == pytest.approx(bound, abs=1e-9)
        # The outright bound is forward-dependent, which is the correction.
        assert out.min() == pytest.approx(hh + bound, abs=1e-9)

    # And the one case the clip changes the answer: the floor can only bite
    # below a -$4.18 forward, since -8.7112 + hh < -12.8944 needs hh < -4.18.
    # It was -$4.00 against the 25-month pool's deeper bound.
    assert shut_in_floor() - bound == pytest.approx(-4.18, abs=0.01)


def test_the_simulation_is_finite_beyond_the_observed_range(qfit, basisfit):
    for util in (0.95, 1.00):
        out = simulate(
            util=util,
            summer=False,
            hh_forward=HH,
            qfit=qfit,
            basisfit=basisfit,
            paths=5000,
            rng=np.random.default_rng(7),
        )
        assert np.isfinite(out).all()


def test_the_residual_draw_is_the_empirical_one(basisfit):
    """Every residual added to a path must be one the panel actually
    produced. Held at a share of exactly zero, the whole simulated
    distribution is the residual set shifted by the intercept -- so if a
    Gaussian had been slipped in anywhere, the 56 unique values would become
    5000 of them."""
    never_binds = QFit(
        intercept=-1e3,
        slope=1.0,
        summer_coef=0.0,
        pseudo_r2=0.0,
        half_bind_util=1e3,
        n=56,
    )
    out = simulate(
        util=0.80,
        summer=False,
        hh_forward=HH,
        qfit=never_binds,
        basisfit=basisfit,
        paths=5000,
        rng=np.random.default_rng(7),
    )
    drawn = out - HH - basisfit.intercept
    gap = np.abs(drawn[:, None] - basisfit.residuals[None, :]).min(axis=1)
    assert gap.max() < 1e-9
    assert len(np.unique(out)) <= len(basisfit.residuals)


def test_a_gaussian_would_break_the_lower_bound_the_empirical_pool_guarantees(
    basisfit
):
    """The discriminating twin, and THE ONE FINDING IN THIS FILE THAT CHANGED
    SIDES on the longer panel.

    It used to read: the worst residual is -$2.94, one month in 25, so the
    empirical draw reaches it 4% of the time against a Gaussian's 0.2% --
    twenty times rarer -- which is how a fan ends up unable to contain the
    month that actually printed. That is no longer true and the opposite is.
    The 56-month pool's worst residual is **-$2.38 against a residual sd of
    $1.68**, which is only 1.42 sd out, so a Gaussian with the same sd goes
    at least that deep **7.8%** of the time against the once-in-56 (1.8%) the
    pool measures. The Gaussian is now four times the FATTER lower tail.

    The empirical draw is still the right choice, for the other reason, and
    it is the reason a risk model cares about: 56 atoms cannot produce a 57th,
    so `basis >= intercept + slope + min(residual)` = -$8.7112 is a hard
    invariant, and a Gaussian would violate it on nearly a tenth of its draws
    with no bound at all beneath. The pool's long tail is on the UPSIDE --
    +$4.74, 2.82 sd, where a Gaussian gives 0.24% against the same
    once-in-56 -- so the shape is right-skewed (+1.21) rather than
    symmetric, and a Gaussian gets both tails wrong in opposite directions."""
    assert basisfit.residuals.min() == pytest.approx(-2.377, abs=0.4)
    assert basisfit.residual_sd == pytest.approx(1.678, abs=0.25)
    worst = basisfit.residuals.min()
    empirical = float((basisfit.residuals <= worst + 1e-9).mean())
    gaussian = float(
        (
            np.random.default_rng(7).normal(0.0, basisfit.residual_sd, 200_000)
            <= worst
        ).mean()
    )
    assert empirical == pytest.approx(1 / 56, abs=1e-6)
    assert gaussian == pytest.approx(0.0777, abs=2e-3)
    # The direction is now the reverse of the 25-month panel's, and it is
    # asserted as a direction so that a future panel flipping it back fails
    # here rather than quietly restoring a claim nobody re-measured.
    assert gaussian > 4 * empirical
    # The bound is what the empirical draw actually buys. A Gaussian has none.
    assert worst / basisfit.residual_sd == pytest.approx(-1.42, abs=0.05)
    best = float(basisfit.residuals.max())
    assert best / basisfit.residual_sd == pytest.approx(2.82, abs=0.05)
    upper_gaussian = float(
        (
            np.random.default_rng(7).normal(0.0, basisfit.residual_sd, 200_000)
            >= best
        ).mean()
    )
    assert upper_gaussian == pytest.approx(0.0024, abs=1e-3)
    assert empirical > 4 * upper_gaussian


def test_a_shorter_month_is_drawn_wider(qfit, basisfit):
    """`days` is the month's print count, and the share of a 22-print month
    is a tighter measurement than that of an 11-print one. Leaving it out
    prices every month as the panel's 20-print average."""

    def width(days):
        out = simulate(
            util=0.80,
            summer=False,
            hh_forward=HH,
            qfit=qfit,
            basisfit=basisfit,
            paths=20_000,
            rng=np.random.default_rng(7),
            days=days,
        )
        lo, hi = np.percentile(out, [5, 95])
        return float(hi - lo)

    assert width(11) > width(22)


def test_a_month_short_enough_to_trip_the_dispersion_clamp_says_so(
    qfit, basisfit
):
    """The clamp lives in `dispersion`, but `days` is what reaches it and
    `simulate` is what rescales by it: `overdispersion * sqrt(DAYS_REF/days)`
    is 4.719 at 11 prints against a 4.472 ceiling, so an 11-print month is
    drawn as a Bernoulli rather than the documented Beta. The signal has to
    name the month and the print count rather than leaving a reader to work
    out which month substituted its distribution.

    IT NO LONGER FIRES INSIDE THE SHIPPED COVERAGE GATE. On the 25-month
    panel 2024-10 carried 11 prints and tripped this; on the 56-month panel
    that month has 22, and the shortest months in the panel are the four with
    17 prints (2022-07, 2022-11, 2023-06, 2025-11), which ask 3.796 and stay
    inside the ceiling. So the clamp is now a guard on a month shape the
    panel does not contain, and `days=11` here is a constructed input rather
    than a reproduction of a panel month -- which is why the label is passed
    explicitly."""
    with pytest.warns(ConcentrationClamped, match="2024-10") as caught:
        simulate(
            util=0.7396,
            summer=True,
            hh_forward=HH,
            qfit=qfit,
            basisfit=basisfit,
            paths=2_000,
            rng=np.random.default_rng(7),
            days=11,
            label="2024-10",
        )
    assert "11" in str(caught[0].message)

    # 21 prints asks for 3.416 and stays inside the ceiling.
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConcentrationClamped)
        simulate(
            util=0.7396, summer=True, hh_forward=HH, qfit=qfit,
            basisfit=basisfit, paths=2_000, rng=np.random.default_rng(7),
            days=21, label="2024-12",
        )


def test_the_same_seed_gives_the_same_paths(qfit, basisfit):
    """The fan is a claim about a distribution, so a reviewer has to be able
    to reproduce the exact numbers it was read off."""
    kwargs = dict(
        util=0.85,
        summer=False,
        hh_forward=HH,
        qfit=qfit,
        basisfit=basisfit,
        paths=1000,
    )
    first = simulate(rng=np.random.default_rng(7), **kwargs)
    second = simulate(rng=np.random.default_rng(7), **kwargs)
    assert np.array_equal(first, second)


def test_a_panel_without_a_price_column_is_refused(panel):
    """The basis is fitted on the level, and `monthly_panel` carries `price`
    only because this stage needs it. A panel without it is a different
    object, not a panel with a column to be imputed."""
    with pytest.raises(ValueError, match="price"):
        fit_basis(panel.drop(columns=["price"]), hh_reference=HH)


def test_the_overdispersion_is_the_one_the_draw_was_measured_with(
    qfit, basisfit
):
    """The fan's width is the measured 3.5x overdispersion showing through,
    so this stage must not quietly pass its own. Dialling it to 1.0 recovers
    the independent-day fan that was 7x too narrow, and the gap between the
    two is what the overdispersion is worth.

    Measured on the 56-month panel: $9.89 at the shipped 3.5x against $6.29
    at 1.0, a ratio of 1.57 -- so the 1.5x bar below has four points of
    margin and not forty. The ratio is smaller than it was because the wider
    residual pool contributes the same spread to both fans; the overdispersion
    only widens the share draw."""
    def width(overdispersion):
        out = simulate(
            util=0.80,
            summer=False,
            hh_forward=HH,
            qfit=qfit,
            basisfit=basisfit,
            paths=20_000,
            rng=np.random.default_rng(7),
            overdispersion=overdispersion,
        )
        lo, hi = np.percentile(out, [5, 95])
        return float(hi - lo)

    assert width(OVERDISPERSION) > 1.5 * width(1.0)
