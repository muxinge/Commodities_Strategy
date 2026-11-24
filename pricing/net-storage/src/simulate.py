"""Monte Carlo simulation of the Waha forward curve.

Follows the MathWorks webinar's factor approach: estimate the covariance of
daily curve returns, reduce it with PCA, and simulate. Three deliberate
departures, all forced by the data:

* Calibration is in *promptness* space -- distance to delivery -- not in
  calendar delivery months. The exports stagger: a contract quotes for
  roughly a year before delivery, so six *specific* delivery months rarely
  or never quote together, and on the full history they never do. A prompt
  month, a prompt+1 and so on quote every day, which is the window a
  covariance can actually be estimated on.
* The webinar conditions the covariance on the front month, giving twelve
  matrices. That needs years of curve history. One covariance is all this
  data can support.
* Repeated prints are excluded. Deferred basis months repeat for days at a
  time, and counting those as zero moves biases volatility down -- which would
  understate how much the schedule can move.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

TRADING_DAYS_PER_MONTH = 21

#: How many promptness levels to calibrate: the length of the strip the LP
#: solves (`curve.strip_as_of`'s default `months`). Deeper levels are in the
#: panel -- the full export history reaches level 12 -- but each one added
#: costs joint observations, because a day only joins the window once every
#: level it covers has quoted on it and on the day before: six levels gives
#: 488 observations on that history, twelve gives 213.
STRIP_MONTHS = 6

#: **How many PCA factors the shipped calibration keeps, and the single home
#: for that number.** `forecast.build` and `backtest.score` both have to fit
#: the same calibration -- a backtest that scores a differently-sized factor
#: model is scoring a tuning of the model, not the model -- and they used to
#: say `3` twice, in two files, with only a comment holding them together.
#: `fit_factors` defaults to it and both callers import it; neither keeps a
#: local copy, exactly as `rolling.PATHS`/`rolling.SEED` are handled.
N_FACTORS = 3


@dataclass(frozen=True)
class Factors:
    """Curve factors in promptness space.

    `components` is `(n_factors, N)` with the volatility scale already
    folded in: they are the eigenvectors of `correlation * outer(vol, vol)`,
    each scaled by `sqrt(eigenvalue)`, so they are in price units per day
    and a simulator applies `shocks @ components` without multiplying by
    `volatility` again. Column `i` is promptness level `months[i]`: the
    `months[i]`-th nearest forward delivery month quoted, not a calendar
    month. `curve.strip_as_of` orders a strip the same way, nearest first,
    so a caller aligns loadings to a strip position for position -- see
    `promptness_panel` on rank versus month count.
    """

    components: np.ndarray      # (n_factors, N), promptness order, vol folded in
    volatility: np.ndarray      # per-promptness daily volatility, price units
    explained: float
    observations: int
    months: pd.Index            # promptness levels, 1..N


def _waha_panel(tidy):
    """Daily Waha outright strip by calendar delivery month, and a matching
    stale mask. The mask is reindexed onto the price panel's own axes: a
    contract can carry a stale flag on a day it has no `last` price, which
    would otherwise leave the two frames different shapes."""
    frame = tidy[tidy.leg != "waha_spot"]
    last = frame.pivot_table(index="as_of", columns=["leg", "delivery_month"], values="last")
    stale = frame.pivot_table(index="as_of", columns=["leg", "delivery_month"], values="stale")
    hh, basis = last["hh"], last["waha_basis"]
    waha = (hh + basis).sort_index(axis=1)
    either_stale = (
        stale["hh"].astype(float).add(stale["waha_basis"].astype(float), fill_value=0) > 0
    ).sort_index(axis=1)
    either_stale = (
        either_stale.reindex(index=waha.index, columns=waha.columns)
        .fillna(False)
        .astype(bool)
    )
    return waha, either_stale


def _promptness_labels(waha):
    """(quoted, promptness) masks over the calendar panel.

    `quoted` is True where a delivery month strictly after the quote date's
    own month has a price that day -- the delivery month under way is not a
    forward. `promptness` is that quote's 1-based rank among the forward
    months quoted on its day, so 1 is the nearest delivery month quoted and
    0 marks a cell that is not a forward quote at all. The panel's columns
    are sorted ascending by delivery month, so the running count along a row
    *is* the rank.
    """
    delivery = np.array([month.ordinal for month in waha.columns])
    quote_month = np.array([day.to_period("M").ordinal for day in waha.index])
    forward = delivery[None, :] > quote_month[:, None]
    quoted = waha.notna().to_numpy() & forward
    return quoted, np.where(quoted, quoted.cumsum(axis=1), 0)


def _in_promptness(values, mask, promptness, index, months):
    """Calendar-month values re-laid onto promptness columns 1..`months`."""
    out = np.full((len(index), months), np.nan)
    keep = mask & (promptness >= 1) & (promptness <= months)
    rows, columns = np.nonzero(keep)
    out[rows, promptness[rows, columns] - 1] = values[rows, columns]
    return pd.DataFrame(
        out, index=index, columns=pd.RangeIndex(1, months + 1, name="promptness")
    )


def promptness_panel(tidy):
    """Waha outright by trading day and months to delivery.

    Rows are trading days; columns are `1..N`, where 1 is the nearest
    delivery month quoted that day -- not the first calendar column, and not
    a delivery month already under way. Promptness is measured from the
    quote date, so a contract walks leftward across this panel as delivery
    approaches: on 2025-06-16 promptness 1 is the 2025-07 contract, on
    2025-07-16 it is 2025-08's. That is what makes a column comparable from
    one day to the next, and it is also why this panel must never be
    differenced down its rows -- see `fit_factors`.

    Promptness is a *rank*, not a month count: level `k` is the k-th
    nearest forward delivery month quoted that day, which is k months to
    delivery only when the quoted strip runs contiguously from the prompt
    month. A full exchange strip does; a hand-assembled set of exports need
    not, and on this component's own drop -- thirteen export files covering
    **six** delivery months, 2026-12 through 2027-05 -- level 1 is the
    2026-12 contract on every day of the panel, **one to thirteen** months
    out. Ranking is what lets such a panel calibrate at all -- and it is
    the order `curve.strip_as_of` returns a strip in, so a loading lines up
    with a solved strip position for position.
    """
    waha, _ = _waha_panel(tidy)
    quoted, promptness = _promptness_labels(waha)
    return _in_promptness(
        waha.to_numpy(), quoted, promptness, waha.index, int(promptness.max())
    )


def fit_factors(tidy, n_factors=N_FACTORS, drop_stale=True, months=STRIP_MONTHS):
    """PCA factors of daily curve moves, in promptness space.

    Correlation comes from the joint window -- the days on which every
    promptness level has a one-day move -- because a covariance needs
    complete rows. Volatility is estimated per promptness level from its own
    non-stale moves, which uses more of each series and avoids the downward
    bias that repeated prints cause. Dropping whole days from the
    correlation instead would cost a third of an already thin sample for
    little gain: no day has more than a quarter of its series stale.

    Every return is one contract's own one-day move, labelled with the
    promptness that contract stood at on the day the move landed. The
    promptness *price* panel is never differenced down its rows: at a roll
    two different contracts occupy one column on consecutive days, and
    differencing them would book the whole calendar spread as a one-day
    move.

    `months` caps how many promptness levels are calibrated; a panel with
    fewer levels than that is calibrated on all it has.
    """
    waha, stale = _waha_panel(tidy)
    quoted, promptness = _promptness_labels(waha)
    width = min(months, int(promptness.max()))
    if width == 0:
        raise ValueError(
            "only 0 joint observations; no delivery month is a forward on "
            "any quote date in this panel"
        )
    changes = waha.diff()  # down each contract's own series, never across one
    moved = quoted & changes.notna().to_numpy()
    returns = _in_promptness(changes.to_numpy(), moved, promptness, waha.index, width)
    joint_returns = returns.dropna()
    if len(joint_returns) <= n_factors:
        raise ValueError(f"only {len(joint_returns)} joint observations; cannot fit")

    correlation = np.corrcoef(joint_returns.to_numpy(), rowvar=False)
    fresh = moved & ~stale.to_numpy() if drop_stale else moved
    volatility = (
        _in_promptness(changes.to_numpy(), fresh, promptness, waha.index, width)
        .std(ddof=1)
        .to_numpy()
    )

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
        months=returns.columns,
    )


def _step_loadings(factors, width, step):
    """`(n_factors, width)` loadings for the move that lands on rebalance
    `step`, in **calendar** column order.

    `factors.components` is stated in promptness, `curve` in calendar
    delivery months, and this is the only place the two meet: column `j` of
    the strip stands at promptness `j - step + 1` once the path has walked
    `step` months forward, so it is handed that level's loadings -- looked
    up through `factors.months` rather than assumed to be column `j - step`
    of `components`. Position and rank coincide here because
    `curve.strip_as_of` returns a contiguous nearest-first strip; on a panel
    they need not, which is what `promptness_panel` ranks.

    Nothing is reordered: the simulated array stays in calendar order, so a
    consumer slicing it by position (`rolling.rolling_intrinsic` reads
    `drawn[path, step, step:]`) still finds delivery month `j` in column
    `j`. Only the loadings move.

    A column whose promptness has fallen below 1 is in delivery and no
    longer a forward: it has no level, so it gets zero loadings and holds
    the price it was committed at. By the time delivery month `j` is
    committed -- at step `j`, the last rebalance that reads it -- it has
    taken one monthly shock at each of promptness `j, j-1, ... 1`, which is
    exactly its walk in to delivery.
    """
    level_column = {int(level): column for column, level in enumerate(factors.months)}
    loadings = np.zeros((factors.components.shape[0], width))
    for j in range(width):
        column = level_column.get(j - step + 1)
        if column is not None:
            loadings[:, j] = factors.components[:, column]
    return loadings


def simulate_paths(curve, factors, months, paths, seed=0, days=TRADING_DAYS_PER_MONTH):
    """Simulated curves at each monthly rebalance.

    Returns an array shaped (paths, months + 1, len(curve)), in the curve's
    own calendar order; index 0 on the rebalance axis is the observed curve,
    so every path starts from today. Each delivery month is simulated with
    the volatility and loadings of its *own* distance to delivery, which
    shortens by a month at every rebalance -- see `_step_loadings`.

    `factors` must cover exactly as many promptness levels as the strip has
    delivery months, and a mismatch is refused in either direction. Letting
    NumPy decide is not an option: a wider strip than the calibration dies
    on an opaque shape message, and a single calibrated level broadcasts
    silently, handing every delivery month the identical prompt shock.

    Prices are floored at zero rather than modelled as log-normal: Waha trades
    negative in reality, but a storage optimizer handed a negative price will
    cycle on it, and that is a pricing-model question, not a storage one.

    The floor is one-sided, so it lifts the mean -- most on the cheap months,
    which is exactly where this curve lives. A forward curve should be a
    martingale, today's forward being the expectation of tomorrow's, so each
    step is re-centred on the observed curve, month by month on that month's
    own forward, after flooring.
    """
    rng = np.random.default_rng(seed)
    start = np.asarray(curve, dtype=float)
    levels = [int(level) for level in factors.months]
    if len(start) != len(levels):
        raise ValueError(
            f"strip has {len(start)} delivery months but the factors cover "
            f"{len(levels)} promptness level(s) {levels}: a strip is simulated "
            f"position for position against promptness, so the two widths have "
            f"to agree -- cut the strip to the nearest {len(levels)} months, or "
            f"refit with months={len(start)}, which costs joint observations"
        )
    n_factors = factors.components.shape[0]
    out = np.empty((paths, months + 1, len(start)))
    out[:, 0, :] = start
    scale = np.sqrt(days)
    for step in range(1, months + 1):
        loadings = _step_loadings(factors, len(start), step)
        shocks = rng.standard_normal((paths, n_factors)) * scale
        stepped = np.maximum(out[:, step - 1, :] + shocks @ loadings, 0.0)
        out[:, step, :] = np.maximum(stepped - (stepped.mean(axis=0) - start), 0.0)
    return out
