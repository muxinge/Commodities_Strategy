"""Tests for the rolling-origin storage backtest.

The two tests that matter most are the look-ahead guarantees, asserted on
the *output rows* rather than inferred from the construction:

* no quote dated after the origin reached the optimizer;
* no G-3 report published after the origin reached the starting inventory.

Three days before this was written, the power component's backtest in this
same repo was found to train point-in-time and then predict each target
month from that month's *realized* features, which scored 1.6e-16 WAPE and
reversed its headline claim once fixed. So the look-ahead tests here are
written with teeth: each one also demonstrates that the withheld
information would have changed the answer, so "unchanged" cannot pass
trivially.
"""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from backtest import (
    DROP_DIRECTORIES,
    level_rmse,
    load_backtest_curve,
    new_mexico,
    score,
    scorecard,
)
from benchmarks import PERMIAN_TX, latest_observation
from curve import BLOOMBERG_DROP, strip_as_of
from rolling import rolling_intrinsic, scenario_table
from simulate import Factors, fit_factors

HISTORY_CSV = Path(__file__).parent.parent / "runs" / "history" / "facility_history.csv"
DROP_PRESENT = all((BLOOMBERG_DROP / d).is_dir() for d in DROP_DIRECTORIES)

real_data = pytest.mark.skipif(
    not (HISTORY_CSV.exists() and DROP_PRESENT),
    reason="needs runs/history/facility_history.csv and the Bloomberg drop",
)


@pytest.fixture(scope="module")
def history():
    return pd.read_csv(HISTORY_CSV)


@pytest.fixture(scope="module")
def tidy():
    return load_backtest_curve()


@pytest.fixture(scope="module")
def scored(history, tidy):
    return score(history, tidy)


@pytest.fixture(scope="module")
def rolling_sample(history, tidy):
    """`method="rolling"` over the real panel at two paths.

    Two paths is not a measurement -- the scored run uses a path count
    chosen on the p50's stability, which is in the task report -- but the
    look-ahead guarantee it exercises does not depend on the path count,
    and 18 origins x 6 rebalances x 2 paths is 216 solves, which a test
    suite can afford.
    """
    return score(history, tidy, method="rolling", paths=2)


# --- Synthetic fixtures ---------------------------------------------------
#
# Hermetic, and built directly rather than through load_curve/_read: the
# real drop is slow-ish to read and, more importantly, these tests need to
# control exactly which (leg, delivery_month, as_of) rows exist and what a
# report's publication date is. Every synthetic history sets
# preliminary_mmcf == working_gas_mmcf so `latest_observation`'s
# preliminary scaling ratio is exactly 1.0 and the expected starting
# inventory is the anchor month's level itself.

# Two of the real PERMIAN_TX names, so `score`'s default `fields` selects
# the synthetic rows without every test having to pass a field list.
SYNTHETIC_FIELDS = ("Keystone Gas Storage", "WAHA (Gas Storage)")
ORIGIN_MONTH = pd.Period("2025-06", freq="M")
#: The only month-end origin the synthetic curves span.
QUOTE_DATES = ("2025-06-20", "2025-06-30")
#: The seasonal sawtooth the synthetic history follows before the origin:
#: enough spread across fill fractions to populate the ratchet bins, and
#: enough months for the 24-change minimum the benchmarks impose.
_SEASONAL = np.array([13.0, 10.0, 7.0, 6.0, 8.0, 11.0, 13.0, 15.0, 16.0, 16.0, 15.0, 14.0])


def _seasonal_inventory(first="2019-01", last="2026-12"):
    months = pd.period_range(first, last, freq="M")
    return pd.Series([_SEASONAL[m.month - 1] for m in months], index=months, dtype=float)


def _synthetic_history(inventory, lag_months=2, fields=SYNTHETIC_FIELDS,
                       published_at=None):
    """A facility_history-shaped frame carrying `inventory` (Bcf).

    Each month's working gas is split evenly over `fields`. A month is
    published `lag_months` after it closes unless `published_at` overrides
    it per month -- which is how the publication-lag leak tests hide a
    recent report from an origin that must not see it.
    """
    published_at = published_at or {}
    rows = []
    for month, level in inventory.items():
        when = published_at.get(
            month,
            pd.Timestamp((month + lag_months + 1).to_timestamp(), tz="UTC")
            + pd.Timedelta(hours=14),
        )
        for field in fields:
            mmcf = level * 1000 / len(fields)
            rows.append(
                dict(
                    field=field,
                    month=str(month),
                    published_at=str(when),
                    working_gas_mmcf=mmcf,
                    preliminary_mmcf=mmcf,
                )
            )
    return pd.DataFrame(rows)


def score_synthetic(history, tidy, **kwargs):
    """`score` over a synthetic, single-source footprint.

    The synthetic fixtures are an invented facility set with invented
    publication dates, built to exercise the loop's own mechanics. The
    real New Mexico series -- which `score` resolves by default, because
    it is 81% of the shipped asset -- has nothing to do with them, so
    these tests opt out of it explicitly rather than mixing a real ~40 Bcf
    series into a 6-16 Bcf invented one. `extra`'s own semantics are
    tested on the real footprint below and in test_benchmarks.py.
    """
    return score(history, tidy, extra=None, **kwargs)


def _synthetic_tidy(quotes):
    """`quotes` is [(as_of, delivery_month, hh, basis)] -> a tidy frame.

    The frame's as-of span decides which month-end origins `score`
    considers, so a strip quoted on `QUOTE_DATES` spans exactly one.

    A `None` price emits no row for that leg, which is how a delivery month
    whose two legs print on different days is built -- real behaviour, since
    the basis reprints far more often than Henry Hub.
    """
    rows = []
    for as_of, delivery_month, hh, basis in quotes:
        month = pd.Period(delivery_month, freq="M")
        for leg, last in (("hh", hh), ("waha_basis", basis)):
            if last is None:
                continue
            rows.append(
                dict(
                    as_of=pd.Timestamp(as_of),
                    delivery_month=month,
                    leg=leg,
                    security=f"{leg} {month}",
                    last=last,
                    bid=pd.NA,
                    stale=False,
                )
            )
    return pd.DataFrame(rows)


def _strip_quotes(as_of=QUOTE_DATES, basis=-0.50, hh=3.00, months=6, first=None):
    first = first or (ORIGIN_MONTH + 1)
    dates = [as_of] if isinstance(as_of, str) else list(as_of)
    return [
        (date, first + step, hh, basis(step) if callable(basis) else basis)
        for date in dates
        for step in range(months)
    ]


def _winter_premium(step):
    """A basis shape with a real intrinsic spread, so the LP actually moves
    gas: cheap in the first months, dear in the last."""
    return -2.50 + 0.45 * step


FLAT_TIDY = _synthetic_tidy(_strip_quotes())
SHAPED_TIDY = _synthetic_tidy(_strip_quotes(basis=_winter_premium))


def _daily_quotes(first, last, live=6, seed=5, volatility=0.06, jump=None,
                  split_legs=()):
    """A staggered daily panel: the `live` nearest forward delivery months
    quote every business day.

    That is the shape `fit_factors` needs and the two-date strips above
    cannot give it: a covariance in promptness space is estimated on the
    days when every level has a one-day move, and a panel quoted twice has
    one such day. Here a month-end origin still sees a contiguous `live`-
    month strip, and the calibration has a joint window on every day of the
    month it stands at the end of.

    Henry Hub walks per contract at `volatility` $/MMBtu a day -- ten times
    that from `jump` onward, so a panel can carry a regime the earlier
    origins must not be able to see. The basis is a fixed six-month
    calendar sawtooth, so every strip has a spread worth cycling on
    whichever six months it spans. A delivery month in `split_legs` prints
    its two legs on alternating days: `strip_as_of` admits it, because both
    legs are quoted by the origin, but it never joins the promptness panel,
    because that is built from Henry Hub *plus* basis on one day.
    """
    days = pd.bdate_range(first, last)
    rng = np.random.default_rng(seed)
    jump = pd.Timestamp(jump) if jump else None
    months = sorted({day.to_period("M") + k for day in days for k in range(1, live + 1)})
    quotes = []
    for month in months:
        quoting = [
            day for day in days
            if 1 <= month.ordinal - day.to_period("M").ordinal <= live
        ]
        basis = -2.50 + 0.45 * ((month.month - 1) % 6)
        level = 3.00
        for index, day in enumerate(quoting):
            level += rng.normal(0.0, volatility * (10.0 if jump and day >= jump else 1.0))
            if month in split_legs:
                quotes.append(
                    (day, month, round(level, 4), None) if index % 2
                    else (day, month, None, basis)
                )
            else:
                quotes.append((day, month, round(level, 4), basis))
    return quotes


#: Four month-end origins (2025-04-30 .. 2025-07-31) whose curve volatility
#: jumps tenfold on 2025-07-01. A calibration that read the whole panel at
#: the first origin would be fitting on a regime that had not happened yet,
#: and that is the leak this fixture has teeth for.
DAILY_TIDY = _synthetic_tidy(_daily_quotes("2025-04-01", "2025-07-31", jump="2025-07-01"))

#: The same panel over three origins, but the sixth delivery month of every
#: strip prints its legs on alternating days, so the promptness panel never
#: reaches level 6 while `strip_as_of` still returns six months.
SPLIT_LEG_TIDY = _synthetic_tidy(
    _daily_quotes(
        "2025-04-01", "2025-06-30",
        split_legs=tuple(pd.period_range("2025-10", "2025-12", freq="M")),
    )
)


# --- The look-ahead guarantees, asserted on the output rows --------------


@real_data
def test_every_origin_uses_only_reports_published_by_then(scored):
    assert len(scored)
    assert (scored.origin >= scored.report_published_at).all()
    # the same guarantee on the reading itself, not just its vintage
    assert (scored.anchor_observed_on <= scored.origin).all()


@real_data
def test_every_origin_uses_only_quotes_dated_by_then(scored):
    assert len(scored)
    assert (scored.quote_date <= scored.origin).all()
    # the stronger guarantee: no month *anywhere* in the solved strip was
    # quoted after the origin, not merely the row's own target month
    assert (scored.strip_quote_date <= scored.origin).all()


@real_data
def test_truncating_later_history_leaves_earlier_origins_unchanged(history, tidy):
    full = score(history, tidy)
    part = score(history[history.month < "2026-01"], tidy)
    merged = part.merge(full, on=["origin", "horizon"], suffixes=("_p", "_f"))
    assert len(merged) > 20
    assert (merged.model_bcf_p == merged.model_bcf_f).all()
    assert (merged.actual_bcf_p == merged.actual_bcf_f).all()
    assert (merged.inv_start_bcf_p == merged.inv_start_bcf_f).all()


@real_data
def test_scorecard_reports_the_model_and_all_three_baselines(scored):
    card = scorecard(scored)
    assert {"model", "zero", "persistence", "seasonal"} <= set(card["overall"])
    assert card["observations"] == len(scored)
    assert card["origins"] == scored.origin.nunique()
    assert set(card["by_horizon"]) == set(int(h) for h in scored.horizon.unique())


@real_data
def test_level_rmse_reports_the_model_and_all_three_baselines(history, scored):
    card = level_rmse(scored, history)
    assert {"model", "zero", "persistence", "seasonal"} <= set(card["overall"])
    assert card["observations"] == len(scored)
    assert card["origins"] == scored.origin.nunique()
    assert set(card["by_horizon"]) == set(int(h) for h in scored.horizon.unique())


def test_level_rmse_pins_the_flat_zero_baseline_against_known_levels():
    """`level_rmse` compounds each model's own monthly *change* forecasts
    from the origin's `inv_start_bcf` anchor into a level, in horizon
    order, and compares that against the actual inventory at the target
    month. The zero model forecasts no change at all, so its implied
    level is flat at `inv_start_bcf` for every horizon -- which can be
    checked against the known synthetic seasonal levels by hand, entirely
    independently of the function's own arithmetic, rather than by
    re-deriving the same formula a second way.
    """
    history = _synthetic_history(_seasonal_inventory())
    scored = score_synthetic(history, SHAPED_TIDY)
    assert scored.origin.nunique() == 1  # one origin, so "by hand" stays simple
    inv_start = scored.inv_start_bcf.iloc[0]

    # 2025-07 .. 2025-12, read straight off _SEASONAL by calendar month.
    actual_level_by_horizon = {1: 13.0, 2: 15.0, 3: 16.0, 4: 16.0, 5: 15.0, 6: 14.0}

    card = level_rmse(scored, history)
    assert card["observations"] == len(scored)
    assert card["origins"] == 1
    for horizon, level in actual_level_by_horizon.items():
        assert card["by_horizon"][horizon]["zero"] == pytest.approx(abs(inv_start - level))
    expected_overall = float(
        np.sqrt(np.mean([(inv_start - level) ** 2 for level in actual_level_by_horizon.values()]))
    )
    assert card["overall"]["zero"] == pytest.approx(expected_overall)


# --- The same guarantees, with teeth, on synthetic data -----------------


def test_a_quote_printed_after_the_origin_does_not_reach_the_model():
    """The curve channel. A quote dated after the origin must not change
    the schedule -- and the test proves it could have, by also solving
    from the same extreme prices dated *before* the origin."""
    history = _synthetic_history(_seasonal_inventory())
    # The reverse of SHAPED_TIDY's shape: dear in the first months, cheap
    # in the last, which turns the intrinsic schedule around.
    reversed_shape = lambda step: -0.50 - 1.20 * step  # noqa: E731
    leaked = pd.concat(
        [SHAPED_TIDY, _synthetic_tidy(_strip_quotes("2025-07-15", basis=reversed_shape))],
        ignore_index=True,
    )
    knowable = _synthetic_tidy(_strip_quotes(basis=reversed_shape))

    baseline = score_synthetic(history, SHAPED_TIDY)
    with_future_quotes = score_synthetic(history, leaked)
    with_those_prices_knowable = score_synthetic(history, knowable)

    shared = baseline.merge(
        with_future_quotes, on=["origin", "horizon"], suffixes=("_b", "_l")
    )
    assert len(shared) == len(baseline) > 0
    assert (shared.model_bcf_b == shared.model_bcf_l).all()
    # teeth: those same prices, dated before the origin, move the schedule
    teeth = baseline.merge(
        with_those_prices_knowable, on=["origin", "horizon"], suffixes=("_b", "_k")
    )
    assert (teeth.model_bcf_b - teeth.model_bcf_k).abs().max() > 0.5


def test_a_report_published_after_the_origin_does_not_set_the_inventory():
    """The inventory channel, which is the easier one to get wrong: the
    G-3 reports lag their nominal month by one to four months and the lag
    varies, so "the report for month X" is not knowable at the end of X.

    Here the two freshest months an origin would normally see close far
    off the seasonal path, and their reports are published long after the
    origin. The backtest must anchor on the last report actually published
    by then.
    """
    inventory = _seasonal_inventory()
    # On the two-month lag these are the freshest months an origin at the
    # end of 2025-06 would normally see, so withholding them is a real
    # change in what is knowable rather than a no-op.
    hidden = [ORIGIN_MONTH - 4, ORIGIN_MONTH - 3]
    surprised = inventory.copy()
    surprised[hidden] = 6.5  # nothing before the origin hints at this

    late = pd.Timestamp("2025-12-01", tz="UTC")  # published long after the origin
    withheld = _synthetic_history(surprised, published_at={m: late for m in hidden})
    leaked = _synthetic_history(surprised)  # same levels, published on the usual lag

    honest = score_synthetic(withheld, SHAPED_TIDY)
    assert len(honest)
    assert (honest.origin >= honest.report_published_at).all()
    assert (honest.anchor_observed_on <= honest.origin).all()
    assert (honest.anchor_month <= ORIGIN_MONTH - 5).all()
    assert honest.inv_start_bcf.unique() == pytest.approx([13.0])  # not the hidden 6.5

    # teeth: the same levels, published in time, do reach the optimizer
    visible = score_synthetic(leaked, SHAPED_TIDY)
    merged = honest.merge(visible, on=["origin", "horizon"], suffixes=("_h", "_v"))
    assert len(merged) == len(honest)
    assert merged.inv_start_bcf_v.unique() == pytest.approx([6.5])
    assert (merged.model_bcf_h != merged.model_bcf_v).any()


def test_the_model_does_not_predict_what_was_unknowable_at_the_origin():
    """The power component's catch, transplanted. After the origin the
    realized inventory alternates between two extremes, a path no
    point-in-time input hints at and one the asset's own observed rate
    caps cannot physically produce. A backtest that read the realization
    into its model column -- the power component's exact defect -- would
    score near-zero error here; a point-in-time one cannot.
    """
    inventory = _seasonal_inventory()
    future = inventory.index[inventory.index > ORIGIN_MONTH]
    inventory[future] = [2.0 if i % 2 else 18.0 for i in range(len(future))]
    history = _synthetic_history(inventory)

    scored = score_synthetic(history, SHAPED_TIDY)
    assert len(scored)
    error = (scored.model_bcf - scored.actual_bcf).abs()
    assert (scored.actual_bcf.abs() > 5.0).all()  # the realization is extreme
    assert error.min() > 2.0  # and the model gets none of it right


def test_the_baselines_cannot_predict_it_either():
    """Guard on the comparison, not the model: if a baseline column were
    computed from the realization the whole scorecard would be worthless,
    and the model would look terrible rather than good -- so this failure
    mode would not announce itself."""
    inventory = _seasonal_inventory()
    future = inventory.index[inventory.index > ORIGIN_MONTH]
    inventory[future] = [2.0 if i % 2 else 18.0 for i in range(len(future))]
    scored = score_synthetic(_synthetic_history(inventory), SHAPED_TIDY)
    for column in ("zero_bcf", "persistence_bcf", "seasonal_bcf"):
        assert ((scored[column] - scored.actual_bcf).abs() > 2.0).all()


# --- The loop's own contract --------------------------------------------


def test_origins_are_month_ends():
    """Ruling: a mid-month origin would mix a partially-elapsed delivery
    month into the strip. The origin is the month's last instant, so it is
    also the knowledge cutoff the two look-ahead tests compare against."""
    scored = score_synthetic(_synthetic_history(_seasonal_inventory()), FLAT_TIDY)
    assert len(scored)
    for origin in scored.origin.unique():
        stamp = pd.Timestamp(origin)
        assert stamp.tz is not None
        assert stamp.day == stamp.days_in_month      # the month's last day
        assert (stamp.hour, stamp.minute, stamp.second) == (23, 59, 59)  # its last instant


def test_the_target_month_is_the_origin_month_plus_the_horizon():
    scored = score_synthetic(_synthetic_history(_seasonal_inventory()), FLAT_TIDY)
    assert len(scored)
    assert all(
        row.target_month == row.origin_month + row.horizon
        for row in scored.itertuples()
    )


def test_the_scored_quantity_is_the_realized_monthly_change():
    """Not the level: the published benchmark is a change-in-Bcf MAE."""
    inventory = _seasonal_inventory()
    history = _synthetic_history(inventory)
    scored = score_synthetic(history, FLAT_TIDY)
    change = inventory.diff()
    for row in scored.itertuples():
        assert row.actual_bcf == pytest.approx(change[row.target_month])


def test_a_skipped_origin_is_counted_not_silently_dropped():
    """Ruling: skip an origin whose strip raises, and count the skips."""
    history = _synthetic_history(_seasonal_inventory())
    # Extending the panel into August brings a second month-end origin
    # into range, and that one can only see five delivery months.
    tidy = pd.concat(
        [SHAPED_TIDY, _synthetic_tidy(_strip_quotes("2025-08-15"))], ignore_index=True
    )
    scored = score(history, tidy)
    skipped = scored.attrs["skipped"]
    assert sum(skipped.values()) > 0
    assert scored.attrs["origins_considered"] == (
        scored.origin.nunique() + sum(skipped.values())
    )


def test_an_origin_whose_strip_is_short_is_skipped_not_shortened():
    """Ruling: do not substitute a shorter strip. A four-month strip puts
    the LP's terminal condition two months closer, which would make its
    horizon-4 row incomparable with every other origin's."""
    history = _synthetic_history(_seasonal_inventory())
    short = _synthetic_tidy(_strip_quotes(basis=_winter_premium, months=4))
    scored = score_synthetic(history, short)
    assert len(scored) == 0
    assert scored.attrs["skipped"]["short_strip"] == 1


# --- The two internal consistency raises --------------------------------
#
# Neither of these can fire on data: `_published_inventory` and
# `latest_observation` filter the same rows by the same rule, and the
# reports lag by one to four months so even the mid-month preliminary
# reading falls inside the origin month. They are the *second* line of
# defence on the task's most load-bearing property, and the review proved
# they are load-bearing: with the primary filter removed,
# `report_published_at` derived the naive way from the visible rows, and
# both of these raises disabled, a leaked future anchor becomes invisible
# to the row-level assertions the brief asks for. So they are tested the
# only way they can be -- by forcing the divergence a refactor would
# introduce -- rather than left to read as dead code that a future reader
# deletes.


def test_a_disagreement_about_the_anchor_month_raises(monkeypatch):
    """`latest_observation` owns the anchor and `_published_inventory`
    owns the envelope. If they ever disagree about the freshest published
    month, one of them is reading a partially published report -- or a
    second, drifting copy of the publication rule has appeared."""
    import backtest as module

    real = module.latest_observation

    def one_month_off(history, fields, as_of, use_preliminary=True, extra=None):
        reading = dict(
            real(history, fields, as_of, use_preliminary=use_preliminary, extra=extra)
        )
        reading["month"] = reading["month"] - 1
        return reading

    monkeypatch.setattr(module, "latest_observation", one_month_off)
    with pytest.raises(ValueError, match="disagrees with latest_observation"):
        score_synthetic(_synthetic_history(_seasonal_inventory()), SHAPED_TIDY)


def test_an_anchor_observed_after_the_origin_raises(monkeypatch):
    """The inventory leak channel's last tripwire: whatever route a
    reading arrives by, it cannot have been observed after the origin."""
    import backtest as module

    real = module.latest_observation

    def observed_later(history, fields, as_of, use_preliminary=True, extra=None):
        reading = dict(
            real(history, fields, as_of, use_preliminary=use_preliminary, extra=extra)
        )
        reading["observed_on"] = pd.Timestamp(as_of) + pd.Timedelta(days=1)
        return reading

    monkeypatch.setattr(module, "latest_observation", observed_later)
    with pytest.raises(ValueError, match="after the origin"):
        score_synthetic(_synthetic_history(_seasonal_inventory()), SHAPED_TIDY)


def test_an_origin_whose_published_inventory_has_a_hole_is_skipped():
    """The G-3 lag varies from one to four months, so a late report can be
    overtaken by a later one and leave a hole in what an origin can see.
    The asset's rate caps and ratchets come from the *differences* of that
    series, and a hole makes one difference silently span two months."""
    inventory = _seasonal_inventory()
    overtaken = ORIGIN_MONTH - 5
    history = _synthetic_history(
        inventory, published_at={overtaken: pd.Timestamp("2025-12-01", tz="UTC")}
    )
    scored = score_synthetic(history, SHAPED_TIDY)
    assert len(scored) == 0
    assert scored.attrs["skipped"]["published_gap"] == 1
    # and the same history without the inversion does score
    assert len(score_synthetic(_synthetic_history(inventory), SHAPED_TIDY)) == 6


def test_an_origin_whose_strip_skips_a_delivery_month_is_skipped():
    """A hole in the strip is not a shorter strip: the LP carries
    inventory from one row to the next, so a missing month silently
    misstates the carry -- and horizon h has no row to read."""
    history = _synthetic_history(_seasonal_inventory())
    quotes = _strip_quotes(basis=_winter_premium, months=7)
    holed = [q for q in quotes if q[1] != ORIGIN_MONTH + 3]
    scored = score_synthetic(history, _synthetic_tidy(holed))
    assert len(scored) == 0
    assert scored.attrs["skipped"]["strip_not_contiguous"] == 1


@real_data
def test_the_inventory_anchor_is_always_stale(scored):
    """Every G-3 report lags, so no origin may anchor on its own month."""
    assert (scored.stale_months >= 1).all()
    assert (scored.anchor_month < scored.origin_month).all()


@real_data
def test_the_anchor_month_is_the_one_latest_observation_would_use(history, scored):
    """`latest_observation` owns the publication-lag rule; this asserts the
    reported anchor is its answer and not a second, drifting copy."""
    for origin, group in scored.groupby("origin"):
        final = latest_observation(
            history, PERMIAN_TX, pd.Timestamp(origin), use_preliminary=False,
            extra=new_mexico(),
        )
        assert group.anchor_month.unique().tolist() == [final["month"]]


@real_data
def test_the_model_column_is_the_schedule_the_live_solver_produces(history, tidy, scored):
    """The backtest must score the model that ships, so the row's
    model_bcf has to be reproducible by re-solving that origin's strip."""
    from solve import solve_schedule

    row = scored.iloc[0]
    inputs = scored.attrs["inputs"]
    strip = strip_as_of(tidy, pd.Timestamp(row.origin).tz_localize(None), months=6)
    pd.testing.assert_frame_equal(strip, inputs.strips[row.origin_month])
    schedule = solve_schedule(
        strip.set_index("delivery_month")["waha"],
        inputs.assets[row.origin_month],
        ratchets=inputs.ratchets[row.origin_month],
    )
    assert schedule.s_net[row.target_month] == pytest.approx(row.model_bcf)


@real_data
def test_the_default_footprint_is_the_whole_asset_not_just_texas(history, tidy, scored):
    """New Mexico is 81% of the 73.4 Bcf working capacity (README.md:28),
    so a Texas-only backtest validates 19% of the shipped asset and cannot
    carry a ship/no-ship decision. The combined footprint has to be what
    you get without asking for it; Texas alone is the explicit opt-out."""
    texas_only = score(history, tidy, extra=None)
    assert scored.attrs["footprint"] == "texas+extra"
    assert texas_only.attrs["footprint"] == "texas"
    assert scored.inv_start_bcf.min() > texas_only.inv_start_bcf.max() + 20


@real_data
def test_including_new_mexico_costs_anchor_freshness(history, tidy, scored):
    """The EIA publishes no vintage dates, so New Mexico's availability is
    an assumed two-month lag -- and it is the binding one. Waiting for both
    sources is the price of a level that is 81% right rather than 19%
    fresh, and it has to be a visible price, not a silent one."""
    texas_only = score(history, tidy, extra=None)
    merged = scored.merge(
        texas_only, on=["origin", "horizon"], suffixes=("_both", "_tx")
    )
    assert len(merged) == len(scored)
    assert (merged.anchor_month_both < merged.anchor_month_tx).all()
    assert (merged.stale_months_both > merged.stale_months_tx).all()
    lost = merged.stale_months_both - merged.stale_months_tx
    assert lost.max() <= 2  # one to two months, never more


@real_data
def test_the_baselines_are_scored_on_the_model_s_own_origins(scored):
    """The published benchmark figures were scored over 64 origins from
    2021-04; the model can only be scored from mid-2024, so comparing
    against them would be meaningless. Every row carries its own
    baselines."""
    assert scored[["zero_bcf", "persistence_bcf", "seasonal_bcf"]].notna().all().all()
    assert (scored.zero_bcf == 0.0).all()
    assert scored.origin_month.min() >= pd.Period("2024-01", freq="M")


# --- method="rolling": scoring the model that actually ships -------------
#
# `forecast.py` ships the p50 across simulated paths of
# `rolling.rolling_intrinsic` as its central estimate, and everything above
# scores `solve.solve_schedule` -- the single deterministic up-front solve.
# So the model that ships had never been measured and the published verdict
# scored a cousin of it. `method="rolling"` closes that gap, and
# `method="deterministic"` stays as it was, pinned below against the figures
# it published, so a change to the rolling path cannot quietly move it.
#
# Calibration is a *third* look-ahead channel, after the curve and the
# inventory, and the one that would invalidate everything: fitting the curve
# factors on the whole panel at every origin leaks the future into the
# simulated paths while `quote_date`, `report_published_at` and
# `anchor_observed_on` all stay <= origin. That is a self-consistent leak no
# existing assertion here catches, which is why `factor_fit_through` is
# carried on every row.


def test_an_unknown_method_is_refused():
    with pytest.raises(ValueError, match="unknown method"):
        score_synthetic(_synthetic_history(_seasonal_inventory()), FLAT_TIDY,
                        method="handwave")


@pytest.mark.parametrize("paths", [0, -1, 2.5])
def test_a_path_count_that_cannot_be_simulated_is_refused(paths):
    """`paths=0` used to return a full set of rows whose every `model_bcf`
    was NaN, and a scorecard whose `model` was NaN, announced by nothing
    but a NumPy RuntimeWarning: `rolling_intrinsic` hands back a frame with
    no rows, and every quantile of no rows is NaN. A scripted caller sees a
    scorecard, not a warning, so it reads as a measurement.

    Refused for either method, so the argument means one thing however the
    call is spelled -- a fractional count silently floors otherwise, and
    `paths=2.5` is a request nobody can reproduce.
    """
    history = _synthetic_history(_seasonal_inventory())
    with pytest.raises(ValueError, match="paths must be a positive integer"):
        score_synthetic(history, DAILY_TIDY, method="rolling", paths=paths)
    with pytest.raises(ValueError, match="paths must be a positive integer"):
        score_synthetic(history, DAILY_TIDY, paths=paths)


def test_the_scored_configuration_is_the_shipped_one():
    """`backtest` scored 200 paths at seed 0 while `forecast` shipped 300 at
    seed 7, so the measured configuration was not the shipped one even once
    the measured *model* was. Both now read `rolling`'s constants, and this
    fails if either module grows its own copy again.

    Every channel the configuration can reach the two paths through is
    pinned, not only the module constants: `score`'s signature defaults,
    `forecast.build`'s signature defaults, and the CLI's own defaults --
    which is why `forecast._parser` exists. A default nobody can see is a
    default nobody pins, and `python src/forecast.py` is how this component
    is actually run.
    """
    import inspect

    import backtest
    import forecast
    import rolling
    import simulate

    assert (backtest.PATHS, backtest.SEED) == (rolling.PATHS, rolling.SEED)
    assert (forecast.PATHS, forecast.SEED) == (rolling.PATHS, rolling.SEED)
    defaults = inspect.signature(score).parameters
    assert defaults["paths"].default == rolling.PATHS
    assert defaults["seed"].default == rolling.SEED

    built = inspect.signature(forecast.build).parameters
    assert built["paths"].default == rolling.PATHS
    assert built["seed"].default == rolling.SEED

    cli = forecast._parser()
    assert cli.get_default("paths") == rolling.PATHS
    assert cli.get_default("seed") == rolling.SEED


def test_the_factor_count_has_one_home_too():
    """`n_factors` was the same defect `PATHS`/`SEED` had: a literal `3` in
    `forecast.build` against a separate `N_FACTORS = 3` in `backtest`, held
    together by a comment. A backtest that fits a differently-sized factor
    model is scoring a tuning of the model rather than the model, which is
    exactly the class of error this plan existed to close.
    """
    import inspect

    import backtest
    import forecast
    import simulate

    assert backtest.N_FACTORS is simulate.N_FACTORS
    assert forecast.N_FACTORS is simulate.N_FACTORS
    assert inspect.signature(simulate.fit_factors).parameters[
        "n_factors"
    ].default is simulate.N_FACTORS
    # and nobody re-states it as a literal on either path
    for module in (forecast, backtest):
        assert "n_factors=3" not in inspect.getsource(module)


@real_data
def test_the_deterministic_method_reproduces_the_published_figures(scored):
    """The regression oracle. These are the figures the README publishes in
    its *deterministic* column -- 18 origins, 102 origin-horizon pairs,
    change MAE 5.448 Bcf against zero 3.140, persistence 4.989 and seasonal
    2.896 -- and they were verified stable to twelve decimals under the
    solver's pinned branch-and-bound gaps. The headline is now the rolling
    median, 4.87 Bcf at `rolling.PATHS`/`rolling.SEED`, which is a Monte
    Carlo statistic and so is pinned by reproducibility from its seed rather
    than by a literal here. If anything moves the numbers below, it changed
    the deterministic path, and that is a defect rather than a result.
    """
    assert len(scored) == 102
    assert scored.origin.nunique() == 18
    card = scorecard(scored)
    assert card["overall"]["model"] == pytest.approx(5.447893215612275, rel=1e-12)
    assert card["overall"]["zero"] == pytest.approx(3.1403137254901963, rel=1e-12)
    assert card["overall"]["persistence"] == pytest.approx(4.988637254901961, rel=1e-12)
    assert card["overall"]["seasonal"] == pytest.approx(2.89596568627451, rel=1e-12)
    assert float(scored.model_bcf.sum()) == pytest.approx(-85.071781456440, abs=1e-10)


@real_data
def test_the_default_method_is_the_deterministic_one(history, tidy, scored):
    """Existing callers pass no `method` and must get what they got."""
    explicit = score(history, tidy, method="deterministic")
    assert explicit.attrs["method"] == "deterministic"
    pd.testing.assert_frame_equal(scored, explicit)


def test_the_deterministic_method_emits_no_calibration_and_no_band():
    """A single solve on the point curve is not a distribution, and saying
    so with NaT/NaN beats filling the columns with the point estimate --
    which would make a degenerate band indistinguishable from a real one."""
    scored = score_synthetic(_synthetic_history(_seasonal_inventory()), SHAPED_TIDY)
    assert len(scored)
    assert scored.factor_fit_through.isna().all()
    assert scored.model_p05_bcf.isna().all()
    assert scored.model_p95_bcf.isna().all()


def test_rolling_calibration_uses_no_quote_after_the_origin():
    """Calibration is a THIRD leak channel, after the curve and the
    inventory. Fitting factors on the full panel at every origin would
    leak the future into the paths while every existing guarantee still
    held.
    """
    history = _synthetic_history(_seasonal_inventory())
    scored = score_synthetic(history, DAILY_TIDY, method="rolling", paths=2)
    assert len(scored)
    assert (scored.factor_fit_through <= scored.origin).all()
    # not a constant standing in for the panel's own end date: each origin
    # fitted on its own window, and the windows differ.
    assert scored.factor_fit_through.nunique() == scored.origin.nunique() > 1
    assert scored.factor_fit_through.min() < DAILY_TIDY.as_of.max().tz_localize("UTC")


def test_the_rolling_calibration_is_the_one_fitted_on_the_visible_panel():
    """Teeth on the test above. `factor_fit_through <= origin` can be
    satisfied by a column that reports the cutoff while the fit itself read
    the whole panel, so the recorded `Factors` are compared against a fit
    on the visible slice -- and against a fit on the full panel, whose
    volatility is a regime that had not happened at the first origin.
    """
    history = _synthetic_history(_seasonal_inventory())
    scored = score_synthetic(history, DAILY_TIDY, method="rolling", paths=2)
    inputs = scored.attrs["inputs"]
    full = fit_factors(DAILY_TIDY, n_factors=3, months=6)
    for origin_month in sorted(inputs.factors):
        cutoff = origin_month.to_timestamp(how="end")
        expected = fit_factors(
            DAILY_TIDY[DAILY_TIDY.as_of <= cutoff], n_factors=3, months=6
        )
        fitted = inputs.factors[origin_month]
        assert fitted.observations == expected.observations
        assert np.array_equal(fitted.components, expected.components)
    # and the full-panel fit is a materially different calibration at the
    # first origin -- a wider window and, because of the regime change,
    # triple the volatility -- so the slicing is not a no-op
    first = inputs.factors[min(inputs.factors)]
    assert first.observations < full.observations
    assert full.volatility.mean() > 3 * first.volatility.mean()


def test_the_shipped_statistic_is_the_median_not_the_mean():
    """forecast.py ships scenario_table's p50 as `base`; the backtest must
    score that same statistic or it scores a model nobody runs.

    Checked by re-running one origin's rolling loop from the inputs the row
    was produced with, so `model_bcf` is reproducible rather than merely
    self-consistent, and with teeth: on at least one target month the mean
    across paths is a different number, so scoring the mean would fail here.
    """
    history = _synthetic_history(_seasonal_inventory())
    scored = score_synthetic(history, DAILY_TIDY, method="rolling", paths=9, seed=1)
    assert len(scored)
    inputs = scored.attrs["inputs"]

    origin_month = scored.origin_month.iloc[0]
    rerun, _ = rolling_intrinsic(
        inputs.strips[origin_month].set_index("delivery_month")["waha"],
        inputs.assets[origin_month],
        inputs.factors[origin_month],
        inputs.ratchets[origin_month],
        paths=9,
        seed=1,
    )
    table = scenario_table(rerun)
    rows = scored[scored.origin_month == origin_month]
    assert len(rows) == 6
    for row in rows.itertuples():
        assert row.model_bcf == pytest.approx(table.p50[row.target_month])
        assert row.model_p05_bcf == pytest.approx(table.p05[row.target_month])
        assert row.model_p95_bcf == pytest.approx(table.p95[row.target_month])

    tables = {
        month: scenario_table(frame) for month, frame in inputs.scenarios.items()
    }
    gap = max(
        abs(tables[row.origin_month].loc[row.target_month, "mean"] - row.model_bcf)
        for row in scored.itertuples()
    )
    # Well outside pytest.approx's default tolerance, so an implementation
    # that scored the mean would fail the assertions above rather than
    # slipping through on a degenerate set of paths.
    assert gap > 0.01, "the paths are degenerate here, so the teeth are blunt"


#: Factors written out by hand rather than fitted, with no volatility at
#: all: every simulated path is the observed curve at every rebalance. A
#: fitted calibration cannot express this -- a motionless panel has no
#: covariance to estimate -- so it is injected over `fit_factors`, which
#: also pins that the rolling path reads the calibration through the
#: module-level name the point-in-time slicing lives behind.
STILL_FACTORS = Factors(
    components=np.zeros((1, 6)),
    volatility=np.zeros(6),
    explained=1.0,
    observations=500,
    months=pd.RangeIndex(1, 7, name="promptness"),
)


def test_deterministic_and_rolling_agree_when_volatility_is_zero(monkeypatch):
    """With no curve movement there is nothing to rebalance into, so the
    rolling result must collapse onto the single solve.

    Each rebalance re-prices the same strip one month shorter, from the
    inventory the committed decision left, against the same terminal floor
    and the same pinned salvage credit -- so the chain of subproblems has
    to compose back into the up-front schedule. The band collapses with it:
    every path is the observed curve, so p05 == p50 == p95.
    """
    import backtest as module

    monkeypatch.setattr(module, "fit_factors", lambda *a, **k: STILL_FACTORS)
    history = _synthetic_history(_seasonal_inventory())
    deterministic = score_synthetic(history, SHAPED_TIDY)
    rolling = score_synthetic(history, SHAPED_TIDY, method="rolling", paths=3)
    merged = deterministic.merge(rolling, on=["origin", "horizon"], suffixes=("_d", "_r"))
    assert len(merged) == len(deterministic) == 6
    assert merged.model_bcf_r.to_numpy() == pytest.approx(merged.model_bcf_d.to_numpy())
    assert merged.model_p05_bcf_r.to_numpy() == pytest.approx(merged.model_bcf_d.to_numpy())
    assert merged.model_p95_bcf_r.to_numpy() == pytest.approx(merged.model_bcf_d.to_numpy())
    # and the schedule is not trivially zero, so the agreement means something
    assert merged.model_bcf_d.abs().max() > 1.0


def test_the_two_methods_cannot_disagree_at_horizon_one():
    """A structural limit on what scoring the rolling median can show, and
    one a reader of the scorecard has to know about.

    The first rebalance is taken on the *observed* curve -- `simulate_paths`
    puts it at index 0 of the rebalance axis, so every path starts from
    today -- from the same opening inventory, with the same ratchets and
    the same pinned salvage credit. So every path's opening solve is the
    identical LP, the committed horizon-1 decision is the same on all of
    them, and their median is the deterministic answer exactly. Horizon 1
    is therefore the same number in both columns however many paths are
    drawn, and its band is degenerate by construction rather than because
    the schedule is bang-bang.
    """
    history = _synthetic_history(_seasonal_inventory())
    deterministic = score_synthetic(history, DAILY_TIDY)
    rolling = score_synthetic(history, DAILY_TIDY, method="rolling", paths=4, seed=2)
    merged = deterministic.merge(rolling, on=["origin", "horizon"], suffixes=("_d", "_r"))
    front = merged[merged.horizon == 1]
    assert len(front) == deterministic.origin.nunique() > 1
    assert (front.model_bcf_d == front.model_bcf_r).all()
    assert (front.model_p05_bcf_r == front.model_bcf_r).all()
    assert (front.model_p95_bcf_r == front.model_bcf_r).all()
    # and the later horizons do move, so this is a statement about the
    # front month and not about the whole run collapsing
    later = merged[merged.horizon > 1]
    assert (later.model_bcf_d != later.model_bcf_r).any()
    assert (later.model_p95_bcf_r > later.model_p05_bcf_r).any()
    _assert_the_band_is_mostly_not_degenerate(later)


def _assert_the_band_is_mostly_not_degenerate(later):
    """A real gate on the *share* of degenerate bands past horizon 1.

    `(p95 > p05).any()` is satisfied by one qualifying row out of eighty,
    so it cannot see the regression it looks like it guards: a change that
    took the degenerate share from the published 14.3% back to the 80% it
    would be if the simulation stopped dispersing the later months passes
    it untouched. That share is a published result -- 29.4% of backtested
    target months are `p05 == p50 == p95`, 14.3% excluding horizon 1, and
    the live forecast's identical-schedule share moved 59% -> 39% *because
    of* the promptness remap -- so the share is what has to be gated.

    Measured here at 0.20-0.30, stable across path counts 4-12 and three
    seeds, so 0.5 is a wide threshold on a stable statistic rather than a
    fit to one run. Mutation-verified: zeroing `_step_loadings` (no shocks
    at any rebalance, every path identical) takes it to 1.00 and fails
    this. It does *not* catch a loadings off-by-one -- that stays near
    0.30 -- which is what `test_simulate`'s own loadings tests are for;
    this one catches the band collapsing, not the band being misaligned.

    The thresholds are deliberately not the published real-panel figures:
    this run is a four-path synthetic, and the 300-path real-panel
    measurement costs ten minutes a footprint.
    """
    degenerate = (later.model_p95_bcf_r == later.model_p05_bcf_r)
    assert len(later) >= 20
    assert degenerate.mean() < 0.5, (
        f"{degenerate.mean():.0%} of target months past horizon 1 have a "
        f"single-point band; the simulation has stopped dispersing the "
        f"later months and the published interior forecast is gone"
    )


def test_an_origin_whose_calibration_cannot_be_fitted_is_skipped_and_counted():
    """A two-date strip gives one day of joint curve moves, which is not a
    covariance. The origin has to be skipped and counted, not crashed on
    and not silently dropped -- a run whose rolling column quietly covered
    fewer origins than its deterministic column would not be comparable
    with it."""
    history = _synthetic_history(_seasonal_inventory())
    scored = score_synthetic(history, SHAPED_TIDY, method="rolling", paths=2)
    assert len(scored) == 0
    assert scored.attrs["skipped"]["no_factors"] == 1
    assert scored.attrs["origins_considered"] == 1


def test_an_origin_the_calibration_is_too_narrow_for_is_skipped_and_counted():
    """`simulate_paths` refuses a width mismatch in either direction, and
    this is how one arises point-in-time: the sixth delivery month's two
    legs print on alternating days, so `strip_as_of` admits it -- both legs
    are quoted by the origin -- while the promptness panel, built from
    Henry Hub *plus* basis on a single day, never reaches level six.

    Slicing a six-level fit down to five is not the repair: the components
    are eigenvectors of the full 6x6 covariance, and five of their columns
    are not the five-level calibration.
    """
    history = _synthetic_history(_seasonal_inventory())
    narrow = fit_factors(SPLIT_LEG_TIDY, n_factors=3, months=6)
    assert len(narrow.months) == 5  # the mismatch this fixture creates
    scored = score_synthetic(history, SPLIT_LEG_TIDY, method="rolling", paths=2)
    assert len(scored) == 0
    assert scored.attrs["skipped"]["factor_width"] == 3
    assert scored.attrs["origins_considered"] == 3
    # and the same panel does score deterministically, so the skip is the
    # calibration's and not the strip's
    assert len(score_synthetic(history, SPLIT_LEG_TIDY)) == 18


def test_a_shorter_horizon_calibrates_its_own_width():
    """The calibration width follows the strip, for any number of horizons.

    A day joins the joint window only once *every* level being calibrated
    has moved on it and on the day before, so three levels are fitted on a
    window that contains the six-level one -- never a smaller sample, and
    on a ragged panel like the real drop a strictly larger one.

    Had the fit been pinned at `simulate.STRIP_MONTHS`, this run would have
    scored nothing at all: six calibrated levels against a three-month
    strip is exactly the width mismatch `simulate_paths` refuses, and the
    loop would have skipped every origin as `factor_width`.
    """
    history = _synthetic_history(_seasonal_inventory())
    scored = score_synthetic(
        history, DAILY_TIDY, horizons=range(1, 4), method="rolling", paths=3
    )
    assert len(scored) == 4 * 3  # four origins, three horizons each
    assert sorted(scored.horizon.unique()) == [1, 2, 3]
    assert not scored.attrs["skipped"]
    inputs = scored.attrs["inputs"]
    first = min(inputs.factors)
    narrow = inputs.factors[first]
    wide = fit_factors(
        DAILY_TIDY[DAILY_TIDY.as_of <= first.to_timestamp(how="end")],
        n_factors=3, months=6,
    )
    assert len(narrow.months) == 3
    assert narrow.observations >= wide.observations


def test_the_rolling_band_brackets_the_scored_median():
    """p05 and p95 are quantiles of the same paths the p50 came from, so a
    row whose band does not contain its own point forecast would mean the
    three columns were read off different runs."""
    scored = score_synthetic(
        _synthetic_history(_seasonal_inventory()), DAILY_TIDY,
        method="rolling", paths=4, seed=3,
    )
    assert len(scored)
    assert (scored.model_p05_bcf <= scored.model_bcf + 1e-9).all()
    assert (scored.model_bcf <= scored.model_p95_bcf + 1e-9).all()
    assert scored.attrs["method"] == "rolling"
    assert (scored.attrs["paths"], scored.attrs["seed"]) == (4, 3)


def test_a_rolling_run_is_reproducible_from_its_seed():
    """The paths are simulated, so a scored figure nobody can reproduce is
    not a measurement. One seed, one answer -- including the band."""
    history = _synthetic_history(_seasonal_inventory())
    first = score_synthetic(history, DAILY_TIDY, method="rolling", paths=4, seed=3)
    again = score_synthetic(history, DAILY_TIDY, method="rolling", paths=4, seed=3)
    assert len(first)
    pd.testing.assert_frame_equal(first, again)


@real_data
def test_the_real_calibration_is_point_in_time_at_every_origin(rolling_sample, tidy):
    """The same guarantee on the real panel, where the joint window grows
    monotonically from under 200 observations at the first origin to the
    whole panel's 488 -- so a single full-panel fit would be a large, and
    entirely invisible, leak at the early origins. Two earlier incarnations
    of this project shipped exactly this class of defect.

    The window at the *last* origin does equal the full panel's, because
    the deferred contracts stop quoting after it and the days beyond add no
    row where all six promptness levels moved. That is why the guarantee is
    the date the fit could see and not the size of the sample it got.
    """
    assert rolling_sample.origin.nunique() == 18
    assert (rolling_sample.factor_fit_through <= rolling_sample.origin).all()
    assert (rolling_sample.quote_date <= rolling_sample.origin).all()
    assert (rolling_sample.origin >= rolling_sample.report_published_at).all()
    inputs = rolling_sample.attrs["inputs"]
    full = fit_factors(tidy, n_factors=3)
    counts = [inputs.factors[m].observations for m in sorted(inputs.factors)]
    assert counts == sorted(counts)                 # monotone in the window
    assert counts[0] < 200 < full.observations
    # teeth: the full panel is a different calibration at the first origin,
    # not merely a larger sample of the same one
    first = inputs.factors[min(inputs.factors)]
    assert full.volatility.mean() > 1.5 * first.volatility.mean()


@real_data
def test_the_real_rolling_calibration_is_the_one_fitted_on_the_visible_panel(
    rolling_sample, tidy
):
    """Teeth on the test above, on the panel that matters.

    The aggregates asserted there -- a monotone window, a first origin
    under 200 observations, a full-panel volatility half again as large --
    are all *survived* by a calibration fitted on a one-month-wider slice
    while `factor_fit_through` goes on reporting the honest cutoff. That
    mutation was run: 147 observations at the first origin become 168, the
    window is still monotone, 168 is still under 200, and this file's real
    look-ahead test still passed. Only the synthetic version of this test
    caught it -- and the real panel is where both previous incarnations of
    this defect class shipped in this project, so the sharp form belongs
    here too and not only on a fixture.

    So each origin's recorded `Factors` is compared against a fit
    recomputed on exactly `tidy[tidy.as_of <= cutoff]`, which is a
    statement about the sample the fit read rather than about the date a
    column says it read to. `months=6` because every scored origin's strip
    is six delivery months wide, which is the width `_rolling` calibrates.
    """
    inputs = rolling_sample.attrs["inputs"]
    assert len(inputs.factors) == 18
    for origin_month in sorted(inputs.factors):
        cutoff = origin_month.to_timestamp(how="end")
        expected = fit_factors(tidy[tidy.as_of <= cutoff], n_factors=3, months=6)
        fitted = inputs.factors[origin_month]
        assert fitted.observations == expected.observations, origin_month
        assert np.array_equal(fitted.volatility, expected.volatility), origin_month
        assert np.array_equal(fitted.components, expected.components), origin_month


# --- The Bloomberg drop's known defect ----------------------------------


@pytest.mark.skipif(not DROP_PRESENT, reason="Bloomberg drop absent")
def test_the_positive_basis_defect_is_recorded_not_silently_swallowed(tidy):
    """`curve.load_curve` refuses the whole drop over BWAHM J26's final two
    sign-flipped prints. Dropping those two prints keeps the 2026-04
    delivery month -- which six origins need -- but the repair has to be
    visible, not quiet."""
    defects = tidy.attrs["defects"]
    assert len(defects) == 1
    defect = defects[0]
    assert defect["security"] == "BWAHM J26 AMRX Index"
    assert defect["delivery_month"] == pd.Period("2026-04", freq="M")
    assert defect["prints_dropped"] == 2
    assert defect["action"] == "drop_prints"
    # and the month survives
    basis = tidy[(tidy.leg == "waha_basis") & (tidy.delivery_month == defect["delivery_month"])]
    assert len(basis) > 200
    assert (basis.last < 0).all()


@pytest.mark.skipif(not DROP_PRESENT, reason="Bloomberg drop absent")
def test_excluding_the_defective_contract_is_available_and_costs_the_month():
    """The stricter reading of the same defect, kept runnable so the
    sensitivity can be checked rather than argued about."""
    strict = load_backtest_curve(on_defect="exclude_contract")
    assert strict.attrs["defects"][0]["action"] == "exclude_contract"
    months = set(strict[strict.leg == "waha_basis"].delivery_month)
    assert pd.Period("2026-04", freq="M") not in months


def test_a_wholly_defective_contract_raises_rather_than_vanishing(tmp_path):
    """Dropping the bad prints from a contract whose every print is bad
    would delete the delivery month in silence. That has to be loud."""
    block = [
        ["", "BWAHM J26 AMRX Index", "", ""],
        ["", "Start Date", "", ""],
        ["", "End Date", "", ""],
        ["", "Period", "", ""],
        ["", "Currency", "", ""],
        ["", "", "", ""],
        ["Date", "PX_ASK", "PX_BID", "PX_LAST"],
        [pd.Timestamp("2026-03-31"), 6.32, 6.32, 6.32],
        [pd.Timestamp("2026-03-30"), 6.30, 6.30, 6.30],
    ]
    (tmp_path / "basis").mkdir()
    pd.DataFrame(block).to_excel(
        tmp_path / "basis" / "BWAHM_J26.xlsx", header=False, index=False
    )
    with pytest.raises(ValueError, match="every print"):
        load_backtest_curve(directories=("basis",), root=tmp_path)


def test_the_defect_rule_matches_the_loader_s_own(tmp_path):
    """The per-file loader applies the same positive-basis rule
    `curve.load_curve` raises on. Pinned so the two cannot drift: a
    directory this accepts unrepaired must be one load_curve accepts too."""
    from curve import load_curve

    block = [
        ["", "BWAHM F26 AMRX Index", "", ""],
        ["", "Start Date", "", ""],
        ["", "End Date", "", ""],
        ["", "Period", "", ""],
        ["", "Currency", "", ""],
        ["", "", "", ""],
        ["Date", "PX_ASK", "PX_BID", "PX_LAST"],
        [pd.Timestamp("2026-01-02"), -6.1, -6.1, -6.1],
        [pd.Timestamp("2026-01-01"), -6.2, -6.2, -6.2],
    ]
    (tmp_path / "basis").mkdir()
    pd.DataFrame(block).to_excel(
        tmp_path / "basis" / "BWAHM_F26.xlsx", header=False, index=False
    )
    clean = load_backtest_curve(directories=("basis",), root=tmp_path)
    assert clean.attrs["defects"] == []
    assert len(load_curve(tmp_path / "basis")) == len(clean)
