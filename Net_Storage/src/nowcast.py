"""Nowcast the unobserved months from EIA weekly regional storage.

The RRC and the EIA state series both run two to four months behind, so a
six-month forecast really starts three to eight months after the last
observation. EIA's *weekly* regional series is published within about a week,
and the Mountain region is substantially our own asset: New Mexico is 81% of
the Permian storage footprint and a large share of that region.

Measured over the de-seasonalised monthly changes, Mountain's correlation with
the footprint is +0.62 and barely falls when seasonality is removed, so the
signal is real rather than a shared seasonal shape. South Central's drops from
+0.66 to +0.26 -- that one is mostly seasonality, as expected, since the
Permian is a percent or so of it.

The model is deliberately one parameter:

    change = seasonal_median + beta * (regional_change - regional_seasonal_median)
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

REGIONS = {
    "mountain": "Mountain Region",
    "south_central": "South Central  Region",
}
MIN_SEASONAL_SAMPLES = 2


def parse_weekly_regional(path):
    """Weekly working gas by region, in Bcf, indexed by date."""
    frame = pd.read_excel(path, sheet_name="Data 1", skiprows=2)
    frame = frame.rename(columns={frame.columns[0]: "date"})
    frame["date"] = pd.to_datetime(frame.date)
    frame = frame.dropna(subset=["date"]).set_index("date")
    columns = {}
    for key, label in REGIONS.items():
        matches = [c for c in frame.columns if label in str(c)]
        if not matches:
            raise ValueError(f"no column for {label!r}; EIA layout changed")
        columns[key] = matches[0]
    return frame[list(columns.values())].astype(float).rename(
        columns={v: k for k, v in columns.items()}
    )


def regional_monthly_change(weekly, region):
    """Month-on-month change in a region's working gas, in Bcf."""
    monthly = weekly[region].resample("ME").last()
    change = monthly.diff().dropna()
    change.index = change.index.to_period("M")
    return change


def _seasonal_residual(series):
    """Series minus its expanding, point-in-time seasonal median."""
    residual = {}
    for position, (period, value) in enumerate(series.items()):
        prior = series.iloc[:position]
        same = prior[prior.index.month == period.month]
        if len(same) >= MIN_SEASONAL_SAMPLES:
            residual[period] = value - float(same.median())
    return pd.Series(residual, dtype=float)


def _seasonal_median(series, period):
    same = series[series.index.month == period.month]
    return float(same.median()) if len(same) >= MIN_SEASONAL_SAMPLES else np.nan


@dataclass
class Nowcast:
    beta: float
    residual_correlation: float
    observations: int
    target_change: pd.Series
    regional_change: pd.Series

    def estimate(self, last_observed, through):
        """Estimated monthly changes for the months after `last_observed`."""
        months, values = [], []
        period = last_observed + 1
        while period <= through:
            regional = self.regional_change.get(period, np.nan)
            seasonal = _seasonal_median(self.target_change, period)
            regional_seasonal = _seasonal_median(self.regional_change, period)
            if np.isnan(regional) or np.isnan(seasonal):
                values.append(seasonal)
            else:
                values.append(seasonal + self.beta * (regional - regional_seasonal))
            months.append(period)
            period += 1
        return pd.Series(values, index=pd.PeriodIndex(months, freq="M"))


def fit_nowcast(inventory, regional_change):
    """Fit the one-parameter nowcast on overlapping, de-seasonalised months."""
    target_change = inventory.diff().dropna()
    target_residual = _seasonal_residual(target_change)
    regional_residual = _seasonal_residual(regional_change)
    shared = target_residual.index.intersection(regional_residual.index)
    if len(shared) < 12:
        raise ValueError(f"only {len(shared)} overlapping months; cannot fit")
    y = target_residual[shared].to_numpy()
    x = regional_residual[shared].to_numpy()
    beta = float(np.cov(y, x, ddof=1)[0, 1] / np.var(x, ddof=1))
    return Nowcast(
        beta=beta,
        residual_correlation=float(np.corrcoef(y, x)[0, 1]),
        observations=len(shared),
        target_change=target_change,
        regional_change=regional_change,
    )
