"""Tests for forward-curve simulation."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from curve import load_curve, waha_curve
from simulate import (
    TRADING_DAYS_PER_MONTH,
    fit_factors,
    promptness_panel,
    simulate_paths,
)

DATA = Path(__file__).parent.parent / "data"

LIVE_MONTHS = 6
#: True daily volatility per promptness in the staggered fixture, in $/MMBtu:
#: the webinar's term structure, nearer contracts moving more.
FIXTURE_VOL = (0.30, 0.24, 0.19, 0.15, 0.12, 0.10)

#: A flat six-month strip, which is what `curve.strip_as_of` returns the
#: shape of: nearest delivery month first. Flat so that a difference in
#: spread between two columns can only come from the loadings applied to
#: them, and high enough above zero that `simulate_paths`'s floor never
#: binds on the fixture's volatility.
FLAT_STRIP = pd.Series(
    10.0, index=pd.period_range("2026-01", periods=LIVE_MONTHS, freq="M")
)


def _promptness(delivery_month, day):
    """Months from `day` to `delivery_month`; 1 is the prompt contract."""
    return delivery_month.ordinal - day.to_period("M").ordinal


def _tidy_frame(legs):
    """A tidy panel from {(leg, delivery month): price series by day}.

    `stale` is recomputed exactly as `curve.load_curve` computes it, per
    contract, so a fixture cannot disagree with the loader about what a
    repeated print is.
    """
    frames = []
    for (leg, month), series in sorted(legs.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        frame = pd.DataFrame(
            dict(
                as_of=pd.DatetimeIndex(series.index),
                delivery_month=pd.PeriodIndex([month] * len(series), freq="M"),
                leg=leg,
                security=f"{leg} {month}",
                last=series.to_numpy(dtype=float),
                bid=np.nan,
            )
        )
        frame["stale"] = frame.last.diff().fillna(1) == 0
        frames.append(frame)
    tidy = pd.concat(frames, ignore_index=True)
    return tidy.sort_values(["leg", "delivery_month", "as_of"]).reset_index(drop=True)


def _staggered_legs(days, live=LIVE_MONTHS):
    """(day, delivery month) pairs where only the `live` nearest forward
    months quote -- a contract quotes from `live` months out to the month
    before delivery, so the quoted set rolls forward every month."""
    months = sorted({day.to_period("M") + k for day in days for k in range(1, live + 1)})
    for month in months:
        quoting = [day for day in days if 1 <= _promptness(month, day) <= live]
        if quoting:
            yield month, pd.DatetimeIndex(quoting)


def staggered_tidy(first="2024-07-01", last="2025-12-31", live=LIVE_MONTHS, seed=7):
    """A staggered panel: six contracts quote on any given day, but which
    six rolls forward each month, so no single day has every delivery month
    quoting. Each contract's daily move is drawn with the volatility of the
    promptness it is standing at, which is the Samuelson effect the
    promptness panel is supposed to recover.
    """
    days = pd.bdate_range(first, last)
    rng = np.random.default_rng(seed)
    legs = {}
    for month, quoting in _staggered_legs(days, live):
        level, hh, basis = 3.0 + 0.25 * (month.month % 4), [], []
        for day in quoting:
            level += rng.normal(0.0, FIXTURE_VOL[_promptness(month, day) - 1])
            hh.append(round(level, 3))
            basis.append(round(-0.60 + rng.normal(0.0, 0.03), 3))
        legs[("hh", month)] = pd.Series(hh, index=quoting)
        legs[("waha_basis", month)] = pd.Series(basis, index=quoting)
    return _tidy_frame(legs)


def month_coded_tidy(first="2025-05-01", last="2025-08-29"):
    """A fixed, non-staggered panel: twelve 2025 delivery months all quoting
    every day, each priced at its own month number ($7.00 for 2025-07, and
    so on), so a panel column can be read back as the contract sitting in
    it."""
    days = pd.bdate_range(first, last)
    legs = {}
    for month in pd.period_range("2025-01", "2025-12", freq="M"):
        legs[("hh", month)] = pd.Series(month.month + 0.25, index=days)
        legs[("waha_basis", month)] = pd.Series(-0.25, index=days)
    return _tidy_frame(legs)


def flat_contracts_wide_spreads_tidy(first="2024-07-01", last="2025-12-31",
                                     live=LIVE_MONTHS):
    """A staggered panel where every contract barely moves but neighbouring
    delivery months are $1.00 apart.

    Each contract's outright price alternates by 0.015 either side of its own
    level, so a true one-day move is +/-0.03 and nothing else. The calendar
    spread is 1.00 a month, so booking a roll as a one-day move -- which is
    what differencing the promptness panel down its rows does -- shows up as
    roughly a 7x volatility.
    """
    days = pd.bdate_range(first, last)
    parity = {day: (-1.0) ** index for index, day in enumerate(days)}
    legs = {}
    for month, quoting in _staggered_legs(days, live):
        level = 1.00 * month.ordinal
        legs[("hh", month)] = pd.Series(
            [level + 0.010 * parity[day] for day in quoting], index=quoting
        )
        legs[("waha_basis", month)] = pd.Series(
            [-0.50 + 0.005 * parity[day] for day in quoting], index=quoting
        )
    return _tidy_frame(legs)


@pytest.fixture(scope="module")
def tidy():
    if not DATA.exists():
        pytest.skip("Bloomberg exports absent")
    return load_curve(DATA)


@pytest.fixture(scope="module")
def factors(tidy):
    return fit_factors(tidy, n_factors=3)


def test_factors_are_fitted_only_on_the_joint_window(factors, tidy):
    """A covariance needs complete rows, so the six promptness levels can
    only be fitted on days where *every* level has a one-day move -- which
    is far fewer days than the prompt level alone has.

    Stated as that relation rather than as a magic window on the count. The
    bounds this used to carry (100 < obs < 160, against a measured 132) were
    tuned to one drop and would have to be re-tuned on every refresh, and
    they were justified in calendar-delivery-month terms, which is not the
    space this panel is fitted in.
    """
    prompt_only = fit_factors(tidy, n_factors=1, months=1)
    assert 0 < factors.observations < prompt_only.observations
    assert factors.observations < tidy.as_of.nunique()
    assert len(factors.months) == 6


def test_three_factors_explain_most_of_the_curve_variance(factors):
    assert 0.80 < factors.explained < 1.0
    assert factors.components.shape[0] == 3


def test_stale_prints_are_excluded_from_the_covariance(tidy, factors):
    """Including repeated prints as zero moves biases volatility downward."""
    naive = fit_factors(tidy, n_factors=3, drop_stale=False)
    assert factors.volatility.mean() > naive.volatility.mean()


def test_simulated_paths_start_at_the_observed_curve(tidy, factors):
    curve = waha_curve(tidy, tidy.as_of.max())
    paths = simulate_paths(curve.waha, factors, months=6, paths=50, seed=1)
    assert paths.shape == (50, 7, 6)  # paths x rebalances x delivery months
    assert np.allclose(paths[:, 0, :], curve.waha.to_numpy())


def test_simulated_spread_widens_with_horizon(tidy, factors):
    """`-2`, not `-1`: the last row on the rebalance axis is simulated and
    never read -- `rolling_intrinsic` reads `drawn[path, step, step:]` for
    `step` in `0 .. months - 1` -- so the measurement is taken on the last
    row an optimizer actually solves against."""
    curve = waha_curve(tidy, tidy.as_of.max())
    paths = simulate_paths(curve.waha, factors, months=6, paths=400, seed=2)
    early = paths[:, 1, :].std(axis=0).mean()
    late = paths[:, -2, :].std(axis=0).mean()
    assert late > early


def test_simulated_curves_stay_centred_on_the_observed_curve(tidy, factors):
    """A forward curve is a martingale: today's forward is the expectation of
    tomorrow's. Flooring prices at zero breaks that, pushing the mean up most
    on the cheapest months, so the floor's drift is removed."""
    curve = waha_curve(tidy, tidy.as_of.max())
    paths = simulate_paths(curve.waha, factors, months=6, paths=800, seed=11)
    observed = curve.waha.to_numpy()
    for step in range(1, paths.shape[1]):
        drift = paths[:, step, :].mean(axis=0) - observed
        assert np.abs(drift).max() < 0.05, (step, drift)


def test_fit_factors_works_on_a_staggered_panel():
    """Six specific delivery months never all quote on one day; a prompt
    month, a prompt+1 and so on always do. Calibrating on calendar months
    finds no joint window at all here and cannot fit; promptness has one
    on every day of the panel."""
    factors = fit_factors(staggered_tidy(), n_factors=3)
    assert factors.observations > 100


def test_promptness_one_is_the_nearest_delivery_month_not_the_first_column():
    """On 2025-06-16 the nearest forward delivery month is 2025-07, priced
    7.00 in this fixture -- not the panel's first calendar column (2025-01,
    priced 1.00), and not the far end of the strip (2025-12, priced 12.00).
    The delivery month under way, 2025-06, is not a forward at all."""
    panel = promptness_panel(month_coded_tidy())
    day = panel.loc[pd.Timestamp("2025-06-16")]
    assert day[1] == pytest.approx(7.0)


def test_volatility_rises_into_expiry():
    """The webinar's term structure: nearer contracts move more. Every
    contract in the staggered fixture moves with the volatility of the
    promptness it is standing at, from 0.30 prompt down to 0.10 six months
    out, so that is the term structure a promptness calibration must
    recover. Calendar-space volatility cannot see it -- each contract has
    stood at every level and averages them away."""
    factors = fit_factors(staggered_tidy(), n_factors=3)
    assert factors.volatility[0] > factors.volatility[-1]
    assert list(factors.volatility) == sorted(factors.volatility, reverse=True)
    assert factors.volatility[0] == pytest.approx(FIXTURE_VOL[0], abs=0.05)
    assert factors.volatility[-1] == pytest.approx(FIXTURE_VOL[-1], abs=0.05)


def test_returns_follow_one_contract_and_are_not_differenced_across_the_roll():
    """A one-day return must be differenced along a single contract's own
    price series and only then labelled by that contract's promptness. The
    fixture's contracts move 0.03 a day at most while neighbouring delivery
    months are 1.00 apart, so differencing the promptness panel down its
    rows -- two different contracts in one column on consecutive days --
    would book that spread as a one-day move at every roll."""
    factors = fit_factors(flat_contracts_wide_spreads_tidy(), n_factors=3)
    assert factors.volatility.max() < 0.05


def test_factors_are_labelled_by_promptness_not_calendar_month():
    """`Factors.months` is the axis `components` is stated in, and a
    consumer aligns a strip to it. In promptness space that axis is 1..N
    months to delivery; a calendar PeriodIndex would promise the specific
    delivery months the panel happened to hold."""
    factors = fit_factors(staggered_tidy(), n_factors=3)
    assert list(factors.months) == [1, 2, 3, 4, 5, 6]
    assert factors.components.shape == (3, 6)


@pytest.fixture(scope="module")
def promptness_factors():
    """The staggered fixture's factors, with every factor kept.

    Keeping all six makes `components.T @ components` the fitted covariance
    exactly, so each promptness level's column norm is its own daily
    volatility -- the fixture's 0.30-down-to-0.10 term structure -- and a
    simulated spread can be compared against a known number rather than
    against whatever three factors happened to retain. (The fixture's
    contracts move independently, so three factors keep only the three
    prompt levels' variance and would leave the back of the strip nearly
    still for reasons that have nothing to do with promptness.)
    """
    return fit_factors(staggered_tidy(), n_factors=LIVE_MONTHS)


def test_each_delivery_month_gets_its_own_promptness_volatility(promptness_factors):
    """One rebalance from now the strip's second month *is* the prompt
    contract, so it must be simulated with the prompt's volatility -- not
    with the volatility of the promptness it stands at today. Every column
    shifts one level in, which on this fixture's term structure is a fifth
    more movement at the front and twice as much at the back."""
    drawn = simulate_paths(FLAT_STRIP, promptness_factors, months=6, paths=8000, seed=0)
    monthly = np.sqrt(TRADING_DAYS_PER_MONTH) * promptness_factors.volatility
    sd = drawn[:, 1, :].std(axis=0)
    assert sd[1:] == pytest.approx(monthly[:-1], abs=0.05)


def test_a_delivery_month_under_way_is_no_longer_a_forward(promptness_factors):
    """One rebalance from now the front month is in delivery: it has no
    promptness, so there are no loadings to apply and nothing left to
    simulate. Its price was committed today, at today's observed forward --
    and `rolling.py`, which slices `[step:]`, never reads it again."""
    drawn = simulate_paths(FLAT_STRIP, promptness_factors, months=6, paths=500, seed=0)
    assert (drawn[:, 1:, 0] == FLAT_STRIP.to_numpy()[0]).all()


def test_promptness_shifts_as_the_path_steps_forward(promptness_factors):
    """At step 1 the old second month is the new prompt. Following one
    delivery month instead: the back of the strip moves with the five-month
    volatility over the first rebalance and with the prompt's over its last,
    so its own one-step spread has to grow as it walks in. With the loadings
    fixed across steps the two are the same draw twice."""
    drawn = simulate_paths(FLAT_STRIP, promptness_factors, months=6, paths=4000, seed=0)
    far = (drawn[:, 1, -1] - drawn[:, 0, -1]).std()   # promptness 5
    near = (drawn[:, 5, -1] - drawn[:, 4, -1]).std()  # the same month, prompt
    assert near > 2 * far


def test_the_martingale_property_survives_the_remap(tidy, factors):
    """Re-centring is per delivery month on that month's *own* observed
    forward, and the remap must not disturb which month that is: today's
    forward is the expectation of tomorrow's forward for its own delivery
    month, not for whichever month now stands at its promptness.

    Centring is arithmetic rather than sampling, so it is exact up to the
    one place it cannot be -- the zero floor re-binding on the re-centred
    draw. This curve dips under a dollar, so about one cell in twenty is
    floored and the residual drift is a fraction of a cent; the 2c bound is
    the floor's room, not sampling error, and it holds at any path count.
    """
    curve = waha_curve(tidy, tidy.as_of.max()).waha
    drawn = simulate_paths(curve, factors, months=6, paths=2000, seed=0)
    for step in range(1, drawn.shape[1]):
        assert drawn[:, step, :].mean(axis=0) == pytest.approx(
            curve.to_numpy(), abs=0.02
        ), step


def test_a_strip_wider_than_the_calibrated_levels_is_refused(promptness_factors):
    """A seventh delivery month in the drop has no seventh promptness level
    to be simulated with -- the calibration is capped at the strip length.
    NumPy's own refusal names shapes, not the mismatch; this one has to say
    which widths disagree, because the fix is a `months=` argument."""
    seven = pd.Series(10.0, index=pd.period_range("2026-01", periods=7, freq="M"))
    with pytest.raises(ValueError, match="7 delivery months.*6 promptness"):
        simulate_paths(seven, promptness_factors, months=7, paths=10, seed=0)


def test_a_strip_narrower_than_the_calibrated_levels_is_refused(promptness_factors):
    """The other direction is just as unaligned: a three-month strip against
    six calibrated levels cannot be read off position for position."""
    three = pd.Series(10.0, index=pd.period_range("2026-01", periods=3, freq="M"))
    with pytest.raises(ValueError, match="3 delivery months.*6 promptness"):
        simulate_paths(three, promptness_factors, months=3, paths=10, seed=0)


def test_one_calibrated_level_is_not_broadcast_onto_every_delivery_month():
    """The silent mismatch: with a single promptness level the loadings are
    `(n_factors, 1)`, which NumPy broadcasts across the whole strip without
    complaint -- handing every delivery month the identical prompt shock,
    perfectly correlated and far too volatile at the back. It has to be
    refused like any other width mismatch."""
    one_level = fit_factors(staggered_tidy(), n_factors=3, months=1)
    assert one_level.components.shape[1] == 1  # the shape that broadcasts
    with pytest.raises(ValueError, match="6 delivery months.*1 promptness"):
        simulate_paths(FLAT_STRIP, one_level, months=6, paths=10, seed=0)


def test_a_panel_with_no_forward_months_says_so():
    """Every delivery month in this panel is already under way or past by
    the time it is quoted, so promptness has nothing to rank. The empty
    window has to be named, not met with an opaque linear-algebra error:
    the backtest walks origins forward and will hand this in."""
    expired = month_coded_tidy(first="2026-05-01", last="2026-05-29")
    with pytest.raises(ValueError, match="joint observations"):
        fit_factors(expired, n_factors=3)
