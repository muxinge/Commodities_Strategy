#!/usr/bin/env python3
"""Rolling-origin, strictly point-in-time backtest for the power-burn
regression (forecast.py), mirroring pricing/net-storage/src/benchmarks.py's
shape -- `score`/`scorecard`, with `origin`/`horizon`/`target`/`actual`
columns and an `overall` + `by_horizon` scorecard -- so the two components'
scorecards sit side by side.

This module knows nothing about forecast.py's CANDIDATES or load sources:
`score(history, horizons)` fits one plain linear regression (an intercept
plus whichever columns `history` carries besides `target`) at every
origin, trained on rows at or before that origin only, and compares its
forecast against two naive baselines:

- `persistence`: the last known actual value, held flat across every
  horizon (today's load repeated as tomorrow's, etc.) -- the usual
  day-ahead load-forecasting null.
- `seasonal_naive`: the actual value exactly 7 days before the target
  (same weekday, the prior week) -- which for any horizon in 1..6 is
  always itself knowable as of the origin, so this needs no separate
  "known" bookkeeping the way net-storage's monthly seasonal median does.

Scoring one candidate regressor set means building a `history` frame with
just that candidate's feature columns (plus `target`) before calling
`score` -- see forecast.py's CANDIDATES and its measurement script.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TARGET_COLUMN = "target"

# Days of complete (no-NaN) training history required before an origin is
# scored at all. Below this a regression with several features is barely
# identified; 90 days (three months) also means a candidate whose feature
# only exists for part of the window (e.g. production, 2020-01 on) gets a
# visibly later first scoreable origin than a calendar-only candidate --
# that's a real fact about the data, not a bug to paper over.
MIN_HISTORY = 90

# Daily series with weekly seasonality: "last week, same weekday" is the
# natural seasonal-naive lag for a 1-6 day-ahead horizon.
SEASONAL_LAG_DAYS = 7


def _feature_columns(history: pd.DataFrame) -> list[str]:
    return [c for c in history.columns if c != TARGET_COLUMN]


def fit_linear(frame: pd.DataFrame) -> np.ndarray:
    """OLS fit (closed-form, via `numpy.linalg.lstsq`) of `target` on an
    intercept plus every other column in `frame`.

    Rows with any NaN (in the target or a feature) are dropped before
    fitting -- never silently coerced to 0, which would quietly bias the
    fit rather than just shrinking its training window.
    """
    cols = _feature_columns(frame)
    clean = frame[[TARGET_COLUMN] + cols].dropna()
    design = np.column_stack(
        [np.ones(len(clean)), clean[cols].to_numpy(dtype=float)]
    )
    target = clean[TARGET_COLUMN].to_numpy(dtype=float)
    coefficients, *_ = np.linalg.lstsq(design, target, rcond=None)
    return coefficients


def predict_linear(coefficients: np.ndarray, frame: pd.DataFrame, columns: list[str]) -> np.ndarray:
    """Apply `fit_linear`'s coefficients to `frame`'s `columns`, in that
    same order, plus the intercept."""
    design = np.column_stack(
        [np.ones(len(frame)), frame[columns].to_numpy(dtype=float)]
    )
    return design @ coefficients


# Columns a forecaster really does know for a future date, because they are
# pure calendar arithmetic. Everything else -- weather, production -- has to
# be stood in for with what the origin had actually seen.
DETERMINISTIC_COLUMNS = ("is_weekend", "annual_sin", "annual_cos")


def _origin_feature_row(history, origin, target_date, columns):
    """The feature row as the origin could have built it.

    Taking `history.loc[[target_date], columns]` instead hands the model the
    realized weather and the revised production figure for a date it is
    being asked to forecast -- neither knowable at the origin, and neither
    available to persistence or seasonal-naive. A feature equal to the
    target then scores 1.6e-16 WAPE, which is the test that caught this.

    Weather is replaced by the calendar-month normal over the data the
    origin had seen; anything else by its last observed value, which is the
    honest stand-in for a forecast nobody has stored.
    """
    row = history.loc[[target_date], list(columns)].copy()
    past = history.loc[:origin]
    for column in columns:
        if column in DETERMINISTIC_COLUMNS:
            continue
        if column in ("cdd", "hdd"):
            same_month = past.loc[past.index.month == target_date.month, column].dropna()
            fallback = past[column].dropna()
            source = same_month if len(same_month) else fallback
        else:
            source = past[column].dropna()
        if source.empty:
            return None
        row[column] = float(source.mean() if column in ("cdd", "hdd") else source.iloc[-1])
    return row


def score(
    history: pd.DataFrame,
    horizons: range,
    *,
    step: str = "D",
    seasonal_lag: int | None = None,
    min_history: int | None = None,
) -> pd.DataFrame:
    """Rolling-origin forecasts of `history`'s `target` column.

    One row per (origin, horizon) that is actually scoreable: `origin`
    needs at least MIN_HISTORY complete training rows at or before it, and
    `target_date = origin + horizon steps` must exist in `history`'s index
    with a non-null target and complete features. `model` is refit at
    every origin using only `history.loc[:origin]` -- never a row at or
    after `target_date`, let alone one that arrives only once `history` is
    extended further -- so truncating `history` after some later date
    leaves every earlier origin's row byte-for-byte unchanged.

    `step` is "D" for daily origins or "MS" for monthly ones. The horizon
    unit matters more than it looks: at 1-6 DAYS ahead, daily load is so
    autocorrelated that persistence is a brutally strong baseline, while
    the contract this component feeds is mostly 1-6 MONTHS ahead, where
    persistence is weak and seasonal-naive is the real competitor. Scoring
    only days would answer a question the forecast is not asked.

    `seasonal_lag` is how far back the seasonal-naive baseline reaches, in
    the same units as `step`; it defaults to SEASONAL_LAG_DAYS for daily
    origins and 12 for monthly ones. `min_history` is the training-row
    floor, defaulting to MIN_HISTORY -- a monthly run needs a much lower
    one, since 90 months is most of the available history.
    """
    history = history.sort_index()
    columns = _feature_columns(history)
    rows: list[dict] = []

    if step == "D":
        offset = pd.Timedelta(days=1)
        lag = pd.Timedelta(days=SEASONAL_LAG_DAYS if seasonal_lag is None else seasonal_lag)
    elif step == "MS":
        offset = pd.DateOffset(months=1)
        lag = pd.DateOffset(months=12 if seasonal_lag is None else seasonal_lag)
    else:
        raise ValueError(f"step must be 'D' or 'MS', got {step!r}")

    floor = MIN_HISTORY if min_history is None else min_history

    for origin in history.index:
        train = history.loc[:origin]
        if len(train.dropna()) < floor:
            continue

        persistence_value = history.loc[origin, TARGET_COLUMN]
        if pd.isna(persistence_value):
            continue

        coefficients = fit_linear(train)

        for horizon in horizons:
            target_date = origin + offset * int(horizon)
            if target_date not in history.index:
                continue

            actual = history.loc[target_date, TARGET_COLUMN]
            if pd.isna(actual):
                continue

            feature_row = _origin_feature_row(history, origin, target_date, columns)
            if feature_row is None or bool(feature_row.isna().to_numpy().any()):
                continue

            model_prediction = float(predict_linear(coefficients, feature_row, columns)[0])

            seasonal_date = target_date - lag
            seasonal_prediction = np.nan
            if seasonal_date in history.index:
                seasonal_value = history.loc[seasonal_date, TARGET_COLUMN]
                if not pd.isna(seasonal_value):
                    seasonal_prediction = float(seasonal_value)

            rows.append(
                {
                    "origin": origin,
                    "horizon": int(horizon),
                    "target": target_date,
                    "actual": float(actual),
                    "model": model_prediction,
                    "persistence": float(persistence_value),
                    "seasonal_naive": seasonal_prediction,
                }
            )

    return pd.DataFrame(
        rows,
        columns=["origin", "horizon", "target", "actual", "model", "persistence", "seasonal_naive"],
    )


def _metrics(frame: pd.DataFrame, column: str) -> dict:
    """MAE and WAPE (in `actual`'s own units) for one model column, plus
    the row count they're computed over -- rows where either the model's
    own prediction or `actual` is NaN are excluded rather than propagating
    NaN into the summary silently."""
    usable = frame.dropna(subset=[column, "actual"])
    if usable.empty:
        return {"mae": float("nan"), "wape": float("nan"), "n": 0}
    error = (usable[column] - usable["actual"]).abs()
    denominator = usable["actual"].abs().sum()
    wape = float(error.sum() / denominator) if denominator else float("nan")
    return {"mae": float(error.mean()), "wape": wape, "n": int(len(usable))}


def scorecard(scored: pd.DataFrame, models: tuple[str, ...] = ("model", "persistence", "seasonal_naive")) -> dict:
    """Error summary per model, overall and by horizon.

    Mirrors net-storage's benchmarks.scorecard shape (`observations`,
    `origins`, `overall`, `by_horizon`) so the two components' scorecards
    read the same way; `overall`/`by_horizon` here report MAE and WAPE
    (not just MAE) in the target's own units, since the whole point of
    this backtest is to say plainly whether the model beats persistence --
    and WAPE is the metric the project has previously reported that
    comparison in (see README.md).
    """
    overall = {model: _metrics(scored, model) for model in models}
    by_horizon = {
        int(horizon): {model: _metrics(group, model) for model in models}
        for horizon, group in scored.groupby("horizon")
    }
    return dict(
        observations=len(scored),
        origins=int(scored["origin"].nunique()) if len(scored) else 0,
        overall=overall,
        by_horizon=by_horizon,
    )
