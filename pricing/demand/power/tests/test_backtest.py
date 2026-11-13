"""Tests for backtest.py: rolling-origin, point-in-time scoring.

HISTORY is built once, here, from real ERCOT data -- the keyless
native_load archive, so these tests need no credentials -- as a plain
daily Far West load series with two small calendar features. It is
deliberately not forecast.py's full feature set: Task 7's mechanics
(point-in-time correctness, the scorecard shape) should hold regardless
of which features a candidate uses, and keeping this file free of a
forecast.py import keeps Task 7 testable independently of Task 6. See
test_forecast.py for CANDIDATES-driven histories.

A 2-year window (2019-2020) is used rather than the component's full
2019-2026 archive so this file runs in a few seconds; the real multi-year,
multi-candidate measurement reported in README.md is run separately (see
`scripts/run_measurement.py`), not as part of this test suite.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

import native_load
from backtest import (
    MIN_HISTORY,
    TARGET_COLUMN,
    fit_linear,
    predict_linear,
    score,
    scorecard,
)


def _build_history(start: date, end: date) -> pd.DataFrame:
    hourly = native_load.hourly_load(start, end, today=date(2026, 11, 13))
    daily = hourly["far_west_mw"].groupby(hourly.index.date).mean()
    index = pd.DatetimeIndex(daily.index)
    doy = index.dayofyear.to_numpy(dtype=float)
    year_length = np.where(index.is_leap_year, 366.0, 365.0)
    angle = 2 * np.pi * doy / year_length
    return pd.DataFrame(
        {
            "target": daily.to_numpy(),
            "is_weekend": (index.dayofweek >= 5).astype(float),
            "annual_sin": np.sin(angle),
            "annual_cos": np.cos(angle),
        },
        index=index,
    )


HISTORY = _build_history(date(2019, 1, 1), date(2020, 12, 31))


# ---------------------------------------------------------------------------
# Given tests (plan, verbatim starting point)
# ---------------------------------------------------------------------------


def test_every_origin_uses_only_prior_data():
    s = score(HISTORY, range(1, 7))
    assert len(s) > 0
    assert (s.origin < s.target).all()


def test_truncating_later_history_leaves_earlier_origins_unchanged():
    full = score(HISTORY, range(1, 7))
    part = score(HISTORY[HISTORY.index < "2020-07"], range(1, 7))
    merged = part.merge(full, on=["origin", "horizon"], suffixes=("_p", "_f"))
    assert len(merged) > 0
    assert (merged.model_p == merged.model_f).all()
    # and the baselines agree too: neither depends on data after origin either.
    assert (merged.persistence_p == merged.persistence_f).all()
    assert (merged.seasonal_naive_p == merged.seasonal_naive_f).all()


def test_scorecard_reports_model_and_both_baselines():
    c = scorecard(score(HISTORY, range(1, 7)))
    assert {"model", "persistence", "seasonal_naive"} <= set(c["overall"])


# ---------------------------------------------------------------------------
# Additional tests
# ---------------------------------------------------------------------------


def test_persistence_repeats_the_origins_own_value_across_every_horizon():
    s = score(HISTORY, range(1, 4))
    for origin, group in s.groupby("origin"):
        assert group["persistence"].nunique() == 1
        assert group["persistence"].iloc[0] == HISTORY.loc[origin, "target"]


def test_seasonal_naive_is_the_value_exactly_seven_days_before_the_target():
    s = score(HISTORY, range(1, 7))
    sample = s.sample(min(200, len(s)), random_state=0)
    for _, row in sample.iterrows():
        seasonal_date = row["target"] - pd.Timedelta(days=7)
        expected = HISTORY.loc[seasonal_date, "target"]
        assert row["seasonal_naive"] == pytest.approx(expected)


def test_no_origin_is_scored_with_fewer_than_min_history_training_rows():
    s = score(HISTORY, range(1, 7))
    first_origin = HISTORY.index[MIN_HISTORY - 1]
    assert s["origin"].min() >= first_origin


def test_a_feature_column_with_a_gap_drops_only_the_affected_rows():
    history = HISTORY.copy()
    gap_date = history.index[200]
    history.loc[gap_date, "annual_sin"] = np.nan
    s = score(history, range(1, 3))
    # No row may use the gap date as its target (features incomplete there)...
    assert not (s["target"] == gap_date).any()
    # ...but origins far away from the gap are completely unaffected.
    far_origin = history.index[MIN_HISTORY + 50]
    untouched = score(HISTORY, range(1, 3))
    before = untouched[untouched.origin == far_origin]
    after = s[s.origin == far_origin]
    merged = before.merge(after, on=["origin", "horizon"], suffixes=("_before", "_after"))
    assert len(merged) == len(before)
    assert (merged.model_before == merged.model_after).all()


def test_scorecard_by_horizon_covers_every_requested_horizon():
    c = scorecard(score(HISTORY, range(1, 5)))
    assert set(c["by_horizon"]) == {1, 2, 3, 4}


def test_scorecard_metrics_include_mae_and_wape():
    c = scorecard(score(HISTORY, range(1, 3)))
    for model in ("model", "persistence", "seasonal_naive"):
        assert "mae" in c["overall"][model]
        assert "wape" in c["overall"][model]
        assert c["overall"][model]["wape"] >= 0


def test_fit_linear_and_predict_linear_recover_an_exact_linear_relationship():
    frame = pd.DataFrame({"target": [2.0, 4.0, 6.0, 8.0], "x": [1.0, 2.0, 3.0, 4.0]})
    coefficients = fit_linear(frame)
    predicted = predict_linear(coefficients, frame, ["x"])
    assert np.allclose(predicted, frame["target"].to_numpy())


def test_empty_scored_frame_produces_a_well_formed_scorecard():
    empty = pd.DataFrame(columns=["origin", "horizon", "target", "actual", "model", "persistence", "seasonal_naive"])
    c = scorecard(empty)
    assert c["observations"] == 0
    assert c["origins"] == 0
    assert {"model", "persistence", "seasonal_naive"} <= set(c["overall"])


def test_monthly_horizons_are_months_not_days():
    """The contract this component feeds is mostly 1-6 MONTHS ahead, and the
    horizon unit changes the answer completely: at 1-6 days daily load is so
    autocorrelated that persistence is near-unbeatable, while at 1-6 months
    it is a much weaker baseline. Scoring only days would answer a question
    the forecast is never asked."""
    index = pd.date_range("2019-01-01", periods=60, freq="MS")
    frame = pd.DataFrame(
        {
            TARGET_COLUMN: np.linspace(3000, 7000, 60),
            "feature": np.linspace(0.0, 1.0, 60),
        },
        index=index,
    )

    scored = score(frame, range(1, 7), step="MS", seasonal_lag=12, min_history=24)

    assert not scored.empty
    gaps = (scored.target.dt.year - scored.origin.dt.year) * 12 + (
        scored.target.dt.month - scored.origin.dt.month
    )
    assert (gaps == scored.horizon).all(), "horizon must advance by months"


def test_an_unknown_step_is_refused():
    index = pd.date_range("2019-01-01", periods=10, freq="MS")
    frame = pd.DataFrame({TARGET_COLUMN: range(10), "feature": range(10)}, index=index)
    with pytest.raises(ValueError, match="step"):
        score(frame, range(1, 3), step="W")


def test_a_feature_equal_to_the_future_target_does_not_score_perfectly():
    """The backtest must not hand the model the target date's own features.

    `score` fits on `history.loc[:origin]` -- correct -- but then predicts
    from `history.loc[[target_date], columns]`, the REALIZED features at the
    target. For `cdd`/`hdd` that is the observed weather; for
    `permian_production_bcfd` it is a revised figure published months later.
    Neither is knowable at the origin, and persistence and seasonal-naive
    get no equivalent help, so the comparison is not like-for-like.

    A feature identical to the target is the limit case: if the backtest is
    honest the model cannot use it to predict the future, because at the
    origin it does not have it. If the backtest leaks, the model scores
    almost exactly zero error.
    """
    index = pd.date_range("2019-01-01", periods=72, freq="MS")
    rng = np.random.default_rng(0)
    target = 5000 + rng.normal(0, 400, len(index)).cumsum()
    frame = pd.DataFrame(
        {TARGET_COLUMN: target, "oracle": target},   # the feature IS the answer
        index=index,
    )

    scored = score(frame, range(1, 4), step="MS", seasonal_lag=12, min_history=24)
    wape = (scored.model - scored.actual).abs().sum() / scored.actual.abs().sum()

    assert wape > 0.005, (
        f"model scored {wape:.5f} WAPE against a feature equal to the target "
        "-- the backtest is predicting from information the origin did not have"
    )
