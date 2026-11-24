"""Tests for the point-in-time benchmark scoring."""
from pathlib import Path

import pandas as pd
import pytest

from benchmarks import PERMIAN_TX, aggregate_inventory, score_benchmarks

HISTORY = Path(__file__).parent.parent / "runs" / "history" / "facility_history.csv"

pytestmark = pytest.mark.skipif(
    not HISTORY.exists(),
    reason="run `python src/refresh.py data_cache/reports runs/history --offline`",
)


@pytest.fixture(scope="module")
def history():
    return pd.read_csv(HISTORY)


def test_aggregate_inventory_is_in_bcf(history):
    inventory = aggregate_inventory(history, PERMIAN_TX)
    assert inventory.index.freqstr == "M"
    assert 5 < inventory.max() < 25  # Bcf, not MMcf


def test_every_origin_forecasts_from_stale_data(history):
    """The reports lag publication, so no origin may see its own month."""
    scored = score_benchmarks(history, PERMIAN_TX)
    assert (scored.stale_months >= 1).all()


def test_truncating_future_reports_does_not_change_past_forecasts(history):
    """The real look-ahead test: hiding later reports must leave earlier
    origins untouched. If it does not, the scoring is peeking."""
    cutoff = pd.Timestamp("2025-01-01", tz="UTC")
    full = score_benchmarks(history, PERMIAN_TX)
    truncated = score_benchmarks(
        history[pd.to_datetime(history.published_at, utc=True, format="mixed") < cutoff],
        PERMIAN_TX,
    )
    shared = truncated.merge(
        full, on=["origin", "horizon"], suffixes=("_truncated", "_full")
    )
    assert len(shared) > 50
    for column in ("zero", "persistence", "seasonal"):
        pd.testing.assert_series_equal(
            shared[f"{column}_truncated"],
            shared[f"{column}_full"],
            check_names=False,
        )


def test_seasonal_median_beats_forecasting_zero(history):
    """The bar the optimizer has to clear, and the reason it is not zero."""
    scored = score_benchmarks(history, PERMIAN_TX)
    error = lambda column: (scored[column] - scored.actual).abs().mean()
    assert error("seasonal") < error("zero") < error("persistence")


# --- The seasonal median as a *forward* forecast ---------------------------
#
# `score_benchmarks` evaluates the seasonal median at past origins. The live
# forecast ships it as the contract's `base`, which needs the same rule
# pointed at delivery months that have not happened yet -- same point-in-time
# filter, same >= 2 same-calendar-month observations, same `extra` lag.


def test_seasonal_forecast_follows_the_same_rule_the_backtest_scores(history):
    """The live base must BE the benchmark, not a second implementation of
    it. At a past origin, `seasonal_forecast` has to return exactly what
    `score_benchmarks` recorded for that origin's horizons."""
    from benchmarks import seasonal_forecast

    scored = score_benchmarks(history, PERMIAN_TX)
    origin = scored.origin.iloc[40]
    rows = scored[scored.origin == origin].set_index("target").seasonal
    forward = seasonal_forecast(
        history, rows.index, pd.Timestamp(origin.to_timestamp(), tz="UTC")
    )
    assert len(rows) >= 5
    pd.testing.assert_series_equal(
        forward.astype(float), rows.astype(float), check_names=False
    )


def test_seasonal_forecast_reproduces_the_live_horizon(history, new_mexico):
    """The six delivery months the component actually ships, at the curve's
    own as-of, on the full Texas + New Mexico footprint. These are the
    numbers that reach `base`."""
    from benchmarks import seasonal_forecast

    months = pd.period_range("2026-12", "2027-05", freq="M")
    forecast = seasonal_forecast(
        history, months, pd.Timestamp("2026-11-11", tz="UTC"), extra=new_mexico
    )
    expected = dict(zip(
        [str(m) for m in months], [-0.76, -4.86, -4.05, 1.71, 2.67, 3.70]
    ))
    assert {str(m) for m in forecast.index} == set(expected)
    for month, value in forecast.items():
        assert value == pytest.approx(expected[str(month)], abs=0.005)


def test_seasonal_forecast_sees_only_what_was_published_by_the_as_of(history):
    """Point-in-time or it is not a forecast. Hiding every report published
    after an earlier as-of must leave that as-of's answer untouched."""
    from benchmarks import seasonal_forecast

    as_of = pd.Timestamp("2025-01-01", tz="UTC")
    months = pd.period_range("2025-02", "2025-07", freq="M")
    published_at = pd.to_datetime(history.published_at, utc=True, format="mixed")
    full = seasonal_forecast(history, months, as_of)
    truncated = seasonal_forecast(history[published_at < as_of], months, as_of)
    assert full.notna().all()
    pd.testing.assert_series_equal(full, truncated)
    # and a later as-of, which has seen more Februaries, says something else
    later = seasonal_forecast(history, months, pd.Timestamp("2026-11-11", tz="UTC"))
    assert not later.equals(full)


def test_seasonal_forecast_refuses_a_month_with_one_observation(history):
    """The benchmark's own rule: fewer than two same-calendar-month changes
    is not a median, so it is NaN rather than a single stale number."""
    from benchmarks import seasonal_forecast

    early = pd.Timestamp("2020-03-01", tz="UTC")
    forecast = seasonal_forecast(history, pd.period_range("2020-04", "2020-09", freq="M"), early)
    assert forecast.isna().any()


def test_including_new_mexico_raises_the_inventory_level(history):
    """New Mexico adds ~39 Bcf to a ~12 Bcf Texas Permian footprint."""
    from eia import parse_state_series

    new_mexico = parse_state_series(
        (Path(__file__).parent / "fixtures" / "eia-new-mexico.html").read_text()
    )
    texas_only = aggregate_inventory(history, PERMIAN_TX)
    with_nm = aggregate_inventory(history, PERMIAN_TX, extra=new_mexico)
    shared = texas_only.index.intersection(with_nm.index)
    assert (with_nm[shared] > texas_only[shared] + 10).all()


def test_new_mexico_is_held_back_by_its_assumed_publication_lag(history):
    """EIA publishes no per-vintage dates, so the lag is an assumption and
    must still keep the series out of an origin's view."""
    from eia import parse_state_series

    new_mexico = parse_state_series(
        (Path(__file__).parent / "fixtures" / "eia-new-mexico.html").read_text()
    )
    scored = score_benchmarks(history, PERMIAN_TX, extra=new_mexico)
    assert (scored.stale_months >= 1).all()
    assert len(scored) > 100


def test_projected_path_compounds_the_forecast_changes(history):
    """Monthly changes are what the model predicts; the inventory path is their
    running sum, which is how a small per-month bias becomes a large drift."""
    from benchmarks import project_inventory

    scored = score_benchmarks(history, PERMIAN_TX)
    origin = scored.origin.iloc[20]
    path = project_inventory(history, PERMIAN_TX, origin, "seasonal", scored)
    assert path.index[-1] == origin + 6
    assert path.index[0] == path.attrs["start_month"] + 1
    steps = path.diff()
    steps.iloc[0] = path.iloc[0] - path.attrs["start"]
    assert path.iloc[-1] == pytest.approx(path.attrs["start"] + steps.sum())


def test_projection_fills_the_unobserved_gap_before_the_origin(history):
    """The last published inventory is 2-4 months stale. A path that jumps
    straight from it to origin+1 omits the gap months' flows entirely, which
    biases the whole level path."""
    from benchmarks import project_inventory

    scored = score_benchmarks(history, PERMIAN_TX)
    origin = scored.origin.iloc[30]
    path = project_inventory(history, PERMIAN_TX, origin, "seasonal", scored)
    start_month = path.attrs["start_month"]
    gap = origin.ordinal - start_month.ordinal
    assert gap >= 1
    # every month from the last observation to the end of the horizon is covered
    assert path.attrs["months_projected"] == gap + 6


def test_the_mid_month_preliminary_gives_a_fresher_anchor(history):
    """Each report carries its own month-end AND the next mid-month
    preliminary, so the freshest observation is ~15 days newer than
    month-end alone. That is the LP's starting inventory."""
    from benchmarks import latest_observation

    from eia import parse_state_series

    new_mexico = parse_state_series(
        (Path(__file__).parent / "fixtures" / "eia-new-mexico.html").read_text()
    )
    as_of = pd.Timestamp("2026-11-12", tz="UTC")
    final = latest_observation(
        history, PERMIAN_TX, as_of, use_preliminary=False, extra=new_mexico
    )
    fresh = latest_observation(
        history, PERMIAN_TX, as_of, use_preliminary=True, extra=new_mexico
    )
    assert fresh["observed_on"] > final["observed_on"]
    assert (fresh["observed_on"] - final["observed_on"]).days >= 14
    assert fresh["source"] == "mid-month preliminary"
    assert 20 < fresh["level_bcf"] < 80


# --- The `extra` series' own publication lag -----------------------------
#
# New Mexico is 81% of the 73.4 Bcf Permian working capacity, so the
# `extra` series is not a rounding error on the anchor -- it is most of the
# asset. `latest_observation` used to pick the latest *Texas*-published
# month and then add `extra[month]` only `if month in extra.index`, which
# fails two ways: it reads an EIA figure the EIA had not published yet
# (a look-ahead, which is what today's data actually does), and when the
# month is missing from the series it drops 81% of the level in silence.


@pytest.fixture(scope="module")
def new_mexico():
    from eia import parse_state_series

    return parse_state_series(
        (Path(__file__).parent / "fixtures" / "eia-new-mexico.html").read_text()
    )


def _assumed_publication(month):
    from benchmarks import EIA_ASSUMED_LAG_MONTHS

    return pd.Timestamp((month + EIA_ASSUMED_LAG_MONTHS + 1).to_timestamp(), tz="UTC")


def test_the_anchor_waits_for_the_extra_series_own_publication_lag(history, new_mexico):
    """The binding case on today's data: the month is in the series, but
    the EIA had not published it by this as-of, so the anchor has to fall
    back to one that was."""
    from benchmarks import latest_observation

    as_of = pd.Timestamp("2024-12-31", tz="UTC")
    texas = latest_observation(history, PERMIAN_TX, as_of, use_preliminary=False)
    both = latest_observation(
        history, PERMIAN_TX, as_of, use_preliminary=False, extra=new_mexico
    )
    assert texas["month"] in new_mexico.index          # not an index gap
    assert _assumed_publication(texas["month"]) > as_of  # but not published yet
    assert both["month"] < texas["month"]
    assert _assumed_publication(both["month"]) <= as_of
    assert both["level_bcf"] > texas["level_bcf"] + 20  # New Mexico is in it


def test_the_anchor_falls_back_when_the_extra_series_lacks_the_month(history):
    """The silent-omission case: the EIA page is staler than the RRC. The
    level must not quietly become Texas-only."""
    from benchmarks import latest_observation

    as_of = pd.Timestamp("2026-11-12", tz="UTC")
    texas = latest_observation(history, PERMIAN_TX, as_of, use_preliminary=False)
    short = pd.Series(
        40.0, index=pd.period_range("2019-01", texas["month"] - 2, freq="M")
    )
    both = latest_observation(
        history, PERMIAN_TX, as_of, use_preliminary=False, extra=short
    )
    assert both["month"] == texas["month"] - 2
    assert both["level_bcf"] > texas["level_bcf"] + 30  # the 40 Bcf is there


def test_an_extra_series_with_nothing_published_raises(history):
    """Refusing is the only honest answer: 81% of the asset cannot be
    omitted, and no month is available to carry it."""
    from benchmarks import latest_observation

    as_of = pd.Timestamp("2026-11-12", tz="UTC")
    unpublished = pd.Series(40.0, index=pd.period_range("2026-10", "2026-12", freq="M"))
    with pytest.raises(ValueError, match="extra"):
        latest_observation(history, PERMIAN_TX, as_of, extra=unpublished)


def test_the_texas_preliminary_scales_only_the_texas_level(history):
    """The mid-month preliminary is a Texas G-3 figure and New Mexico has
    no equivalent, so the preliminary adjustment cannot depend on how big
    the `extra` series is. Across the scored origins that ratio runs 0.87
    to 1.16, so applying it to a ~40 Bcf New Mexico level would move the
    LP's starting inventory by several Bcf on an MAE scale of ~2.5."""
    from benchmarks import latest_observation

    as_of = pd.Timestamp("2026-11-12", tz="UTC")
    months = pd.period_range("2019-01", "2026-08", freq="M")

    def adjustment(level):
        extra = pd.Series(level, index=months)
        final = latest_observation(
            history, PERMIAN_TX, as_of, use_preliminary=False, extra=extra
        )
        fresh = latest_observation(
            history, PERMIAN_TX, as_of, use_preliminary=True, extra=extra
        )
        assert fresh["month"] == final["month"] + 1  # same anchor report
        return fresh["level_bcf"] - final["level_bcf"]

    assert adjustment(10.0) != pytest.approx(0.0)  # not a vacuous comparison
    assert adjustment(10.0) == pytest.approx(adjustment(50.0))
