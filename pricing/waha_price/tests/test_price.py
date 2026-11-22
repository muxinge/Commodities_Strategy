"""Tests for the basis-on-share fit, the Henry Hub leg, and the path draw.

This is where the three stages become a price, so the tests here are mostly
about things the earlier stages cannot see.

Three groups are load-bearing. The floor pair says no path prints below the
shut-in floor, and -- because at a $60 netback nothing reaches it and a
missing clip would pass -- that the clip does fire once the netback is
dropped to $20. The bootstrap pair says the residual draw is the empirical
one and not a Gaussian: the worst residual is -$2.94 and a Gaussian with sd
$1.01 reaches that about once in 500 draws against the once-in-25 the panel
actually measured, which is the difference between a fan that can contain the
-$5.90 month and one that cannot.

The third group is the fan in the 87-94% utilisation band the live forecast
runs in, past the top of the panel, which is exactly where a quietly
collapsing fan would never be noticed. It does not collapse -- $3.82 p05-p95
at 90% against $6.23 at 80% -- but two tests here pin something that was
found rather than expected: across 87%, 90%, 94% and 100% that width is the
same to the eighth decimal, because at a saturated q two thirds of the draws
land on 25 residual atoms and both edges of the band sit inside one. The
central interval stops reading utilisation at 87%. Those two tests exist so
that the limitation is a documented, failing-on-change fact rather than
something the next person rediscovers from a coverage backtest.
"""
import warnings

import numpy as np
import pytest

from congestion import QFit, fit, monthly_panel
from dispersion import OVERDISPERSION, ConcentrationClamped
from floor import shut_in_floor
from price import fit_basis, simulate

#: The scalar Henry Hub the panel's basis is taken against in these tests.
#: The slope and the R2 do not depend on it -- only the intercept shifts --
#: and a test below pins that.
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


def test_the_basis_on_share_relationship_matches_the_measurement(basisfit):
    """price = +1.984 - 4.935*s, R2 0.780, residual sd $1.01 on outright.
    Fitted on basis the slope is the same; only the intercept shifts by HH."""
    assert basisfit.slope == pytest.approx(-4.935, abs=0.3)
    assert basisfit.r2 == pytest.approx(0.780, abs=0.05)
    assert basisfit.residual_sd == pytest.approx(1.01, abs=0.25)


def test_the_share_beats_utilisation_as_the_regressor(panel, basisfit):
    """R2 0.780 on the share against 0.047 on utilisation directly -- which
    is why the model has three stages and not one. The comparison is measured
    here rather than quoted, and measuring it is the point: the plan's figure
    for the utilisation regression was 0.218, and this panel gives 0.047
    unweighted, 0.056 day-weighted, 0.172 with the summer term added. None of
    those is 0.218, so the plan's number was measured on some other
    utilisation series. The architecture argument survives either way, and
    survives it more strongly at 0.047."""
    util = panel["util"].to_numpy(float)
    price = panel["price"].to_numpy(float)
    design = np.column_stack([np.ones(len(util)), util])
    beta, *_ = np.linalg.lstsq(design, price, rcond=None)
    on_util = 1.0 - np.sum((price - design @ beta) ** 2) / np.sum(
        (price - price.mean()) ** 2
    )
    assert on_util == pytest.approx(0.047, abs=0.02)
    assert basisfit.r2 > on_util + 0.3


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
    -$1.48 (all 25 months), -$1.66 (day-weighted), -$8.64 (non-summer) and
    -$8.88 (non-summer day-weighted); at u = 1.00 the deepest of those is
    -$11.79. Not one of them is below the floor, so nothing in the
    extrapolation is impossible and the floor is not currently holding
    anything up. `test_the_floor_actually_clips_when_it_is_reachable` is what
    keeps the clip honest instead."""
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

    A price-on-utilisation line read at 94.5% gives -$1.48 unweighted and
    -$8.64 on the non-summer months -- the steepest honest reading, and the
    one the winter forecast rides. The floor is -$12.89. The gap is more than
    $4 even at u = 1.00, so the floor bounds an extrapolation that nothing
    reaches: an unexercised guard, which is a different and weaker claim than
    the one this component used to publish."""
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
    assert at(0.945, everything) == pytest.approx(-1.48, abs=0.01)
    assert at(0.945, everything, days) == pytest.approx(-1.66, abs=0.01)
    assert at(0.945, non_summer) == pytest.approx(-8.64, abs=0.01)
    assert at(0.945, non_summer, days) == pytest.approx(-8.88, abs=0.01)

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
    deepest path there is -$5.8952 (the -$8.8952 basis bound plus the $3.00
    forward) against a -$12.89 floor, so nothing is clipped and a missing
    clip would not be noticed. At a $20 netback the floor is -$4.30 and the
    clip has to fire."""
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
    """The realised monthly span is $8.92. The first attempt produced a
    p05-p95 of $1.30 -- 7x too narrow -- by drawing days independently."""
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
    """The live forecast runs 87-94% utilisation, where q sits on its 0.98
    cap and the share draw is nearly a point mass. The fan there must stay a
    fan: this is the regime the model exists to speak about and the one place
    a silent collapse would never be seen.

    Measured: $6.23 p05-p95 at 80% utilisation and $3.82 at 90%. It narrows
    by 39%, which is the cap's doing and is recorded rather than smoothed
    over -- $3.82 is narrower than the panel's own $5.93 p05-p95, so the band
    in the live regime is tighter than the history behind it."""
    assert _width(qfit, basisfit, 0.80) == pytest.approx(6.23, abs=0.4)
    assert _width(qfit, basisfit, 0.90) == pytest.approx(3.82, abs=0.4)
    assert _width(qfit, basisfit, 0.90) > 0.5 * _width(qfit, basisfit, 0.80)


def test_off_summer_the_band_stops_reading_utilisation_at_87_percent(
    qfit, basisfit
):
    """A limitation, pinned so it is noticed rather than rediscovered. The
    demonstrated effect is GRANULARITY: at 87%, 88% and 88.5% utilisation q
    is 0.9592, 0.9725 and 0.9775 -- three genuinely different share
    distributions -- and the p05-p95 width is the same to the eighth decimal,
    $3.82248744, because both edges of the band land inside the same residual
    atom and stay there as q moves.

    The utilisations are deliberately all BELOW the cap. Above 88.8% `q`
    returns exactly Q_MAX, so `simulate` is fed an identical input and
    returns a bit-identical array; equality there is input identity and
    proves nothing about the fan. The consequence is the same either way --
    across 87-94% the central interval does not respond to utilisation -- but
    only the sub-cap points are evidence for it.

    In summer the same utilisations give three different widths, which is
    what shows this is the share saturating rather than the code ignoring its
    argument."""
    flat = [_width(qfit, basisfit, u) for u in (0.87, 0.88, 0.885)]
    for width in flat[1:]:
        assert width == pytest.approx(flat[0], abs=1e-8)

    summer = [_width(qfit, basisfit, u, summer=True) for u in (0.87, 0.90, 0.94)]
    assert len({round(w, 6) for w in summer}) == 3

    # BOTH edges on an atom at the bottom of the band, which is the mechanism
    # the published caveat names. The *share of draws* sitting on an atom is
    # NOT two thirds down here -- it is 46% at 87% utilisation, rising to 67%
    # only at the cap -- so the caveat quotes both figures rather than the
    # capped one alone.
    atoms = HH + basisfit.intercept + basisfit.slope + basisfit.residuals
    on_atom = []
    for util in (0.87, 0.90):
        out = simulate(
            util=util, summer=False, hh_forward=HH, qfit=qfit,
            basisfit=basisfit, paths=20_000, rng=np.random.default_rng(7),
        )
        low, high = np.percentile(out, [5, 95])
        # To the published six decimals rather than to the bit: at 87% the
        # p95 interpolates between an atom draw and a share-0.99999999 one,
        # landing 2.6e-9 off. That is still inside an atom as far as anything
        # downstream can tell, and it is why the width agrees to 1e-8.
        assert np.abs(low - atoms).min() < 1e-6, util
        assert np.abs(high - atoms).min() < 1e-6, util
        on_atom.append(
            float((np.abs(out[:, None] - atoms[None, :]).min(axis=1) < 1e-12).mean())
        )
    assert on_atom[0] == pytest.approx(0.46, abs=0.02)
    assert on_atom[1] == pytest.approx(0.67, abs=0.02)


def test_the_lower_edge_of_the_live_band_is_one_of_the_panel_residuals(
    qfit, basisfit
):
    """Why that band stops moving. At q = 0.98 the Beta's concentration is
    0.633, so 61% of draws come back at a share of exactly 1.0 and two thirds
    of the distribution's mass sits on 25 atoms -- intercept, full slope, one
    residual. The p05 lands on one of them, which is to say the lower edge of
    the quoted interval is a residual order statistic and carries no share
    information whatsoever. The p95 is the only edge the share draw still
    moves, and it moves it $1.60 above the residuals' own p95.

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
    assert on_atom.mean() == pytest.approx(0.68, abs=0.05)

    lo, hi = np.percentile(out, [5, 95])
    assert np.abs(lo - atoms).min() < 1e-9
    lift = hi - (bound + np.percentile(basisfit.residuals, 95))
    assert lift == pytest.approx(1.60, abs=0.2)


def test_the_tail_bound_is_on_the_basis_and_moves_with_the_forward(
    qfit, basisfit
):
    """The deepest print this fan can draw is bounded on the BASIS, not on the
    outright, and the difference is the whole of the risk model's tail.

    The invariant is `basis >= intercept + slope + min(residual)` = -$8.8952:
    a share of 1.00 and the worst of 25 residuals, with no Henry Hub in it at
    all. The OUTRIGHT bound is that number plus the forward, so the famous
    -$5.90 is only its value at a $3.00 forward. The live run's own
    `waha_price_paths.csv` prints -$6.429 in 2027-04 against a $2.466 forward,
    which is $0.53 worse than a consumer told "-$5.90, to the cent" would
    provision for.

    Pinned across four forwards because a bound quoted without the forward it
    was measured at is the one thing the risk model must not be handed."""
    bound = float(
        basisfit.intercept + basisfit.slope + basisfit.residuals.min()
    )
    assert bound == pytest.approx(-8.8952, abs=1e-4)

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
    # below a -$4.00 forward, since -8.8952 + hh < -12.8944 needs hh < -4.00.
    assert shut_in_floor() - bound == pytest.approx(-4.00, abs=0.01)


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
    Gaussian had been slipped in anywhere, the 25 unique values would become
    5000 of them."""
    never_binds = QFit(
        intercept=-1e3,
        slope=1.0,
        summer_coef=0.0,
        pseudo_r2=0.0,
        half_bind_util=1e3,
        n=25,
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


def test_a_gaussian_residual_would_understate_the_worst_month(basisfit):
    """The discriminating twin. The panel's worst residual is -$2.94, one
    month in 25, so the empirical draw reaches it 4% of the time. A Gaussian
    with the same sd of $1.01 reaches it about 0.2% of the time -- twenty
    times rarer -- which is how a fan ends up unable to contain the -$5.90
    month that actually printed."""
    assert basisfit.residuals.min() == pytest.approx(-2.94, abs=0.4)
    worst = basisfit.residuals.min()
    empirical = float((basisfit.residuals <= worst + 1e-9).mean())
    gaussian = float(
        (
            np.random.default_rng(7).normal(0.0, basisfit.residual_sd, 200_000)
            <= worst
        ).mean()
    )
    assert empirical > 10 * gaussian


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
    is 4.719 at 11 prints against a 4.472 ceiling, so the panel's 2024-10 is
    drawn as a Bernoulli rather than the documented Beta. It fires inside the
    shipped coverage gate, which is why the signal has to name the month and
    the print count rather than leaving a reader to work out which of 25
    months substituted its distribution."""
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
    two is what the overdispersion is worth."""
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
