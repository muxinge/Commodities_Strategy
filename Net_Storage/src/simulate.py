"""Monte Carlo simulation of the Waha forward curve.

Follows the MathWorks webinar's factor approach: estimate the covariance of
daily curve returns, reduce it with PCA, and simulate. Two deliberate
departures, both forced by the data:

* The webinar conditions the covariance on the front month, giving twelve
  matrices. That needs years of curve history. All six Waha basis contracts
  quote together on only ~136 days, so one covariance is all this data can
  support.
* Repeated prints are excluded. Deferred basis months repeat for days at a
  time, and counting those as zero moves biases volatility down -- which would
  understate how much the schedule can move.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

TRADING_DAYS_PER_MONTH = 21


@dataclass(frozen=True)
class Factors:
    components: np.ndarray      # (n_factors, n_months) loadings
    volatility: np.ndarray      # per-month daily volatility
    explained: float
    observations: int
    months: pd.PeriodIndex


def _waha_panel(tidy):
    """Daily Waha outright strip, and a matching stale mask."""
    frame = tidy[tidy.leg != "waha_spot"]
    last = frame.pivot_table(index="as_of", columns=["leg", "delivery_month"], values="last")
    stale = frame.pivot_table(index="as_of", columns=["leg", "delivery_month"], values="stale")
    complete = last.dropna().index
    hh, basis = last["hh"], last["waha_basis"]
    waha = (hh + basis).sort_index(axis=1)
    either_stale = (
        stale["hh"].astype(float).add(stale["waha_basis"].astype(float), fill_value=0) > 0
    ).sort_index(axis=1)
    return waha, either_stale, complete


def fit_factors(tidy, n_factors=3, drop_stale=True):
    """PCA factors of daily curve moves.

    Correlation comes from the joint window -- the days when every contract
    quotes -- because a covariance needs complete rows. Volatility is
    estimated per contract from its own non-stale moves, which uses more of
    each series and avoids the downward bias that repeated prints cause.
    Dropping whole days instead would cost a third of an already thin sample
    for little gain: no day has more than a quarter of its series stale.
    """
    waha, stale, complete = _waha_panel(tidy)
    joint = waha.loc[complete]
    joint_returns = joint.diff().dropna()
    if len(joint_returns) <= n_factors:
        raise ValueError(f"only {len(joint_returns)} joint observations; cannot fit")

    correlation = np.corrcoef(joint_returns.to_numpy(), rowvar=False)
    changes = waha.diff()
    volatility = []
    for column in waha.columns:
        series = changes[column]
        if drop_stale:
            series = series[~stale[column].reindex(series.index).fillna(False)]
        volatility.append(float(series.dropna().std(ddof=1)))
    volatility = np.asarray(volatility)

    covariance = correlation * np.outer(volatility, volatility)
    values, vectors = np.linalg.eigh(covariance)
    order = np.argsort(values)[::-1]
    values, vectors = values[order], vectors[:, order]
    kept = np.clip(values[:n_factors], 0, None)
    components = (vectors[:, :n_factors] * np.sqrt(kept)).T
    return Factors(
        components=components,
        volatility=volatility,
        explained=float(kept.sum() / np.clip(values, 0, None).sum()),
        observations=len(joint_returns),
        months=waha.columns,
    )


def simulate_paths(curve, factors, months, paths, seed=0, days=TRADING_DAYS_PER_MONTH):
    """Simulated curves at each monthly rebalance.

    Returns an array shaped (paths, months + 1, len(curve)); index 0 on the
    rebalance axis is the observed curve, so every path starts from today.
    Prices are floored at zero rather than modelled as log-normal: Waha trades
    negative in reality, but a storage optimizer handed a negative price will
    cycle on it, and that is a pricing-model question, not a storage one.

    The floor is one-sided, so it lifts the mean -- most on the cheap months,
    which is exactly where this curve lives. A forward curve should be a
    martingale, today's forward being the expectation of tomorrow's, so each
    step is re-centred on the observed curve after flooring.
    """
    rng = np.random.default_rng(seed)
    start = np.asarray(curve, dtype=float)
    n_factors = factors.components.shape[0]
    out = np.empty((paths, months + 1, len(start)))
    out[:, 0, :] = start
    scale = np.sqrt(days)
    for step in range(1, months + 1):
        shocks = rng.standard_normal((paths, n_factors)) * scale
        stepped = np.maximum(out[:, step - 1, :] + shocks @ factors.components, 0.0)
        out[:, step, :] = np.maximum(stepped - (stepped.mean(axis=0) - start), 0.0)
    return out
