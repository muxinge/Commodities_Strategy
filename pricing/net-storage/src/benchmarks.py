"""Point-in-time benchmarks for the net storage quantity forecast.

These establish the bar. A rolling-intrinsic schedule is only worth feeding to
the pricing model if it beats forecasting the seasonal median change -- and,
on this data, the seasonal median is a stronger null than it looks.

Everything here is strictly point-in-time. At an origin month the only
inventory available is what the RRC had actually *published* by then, which
runs one to four months behind, so a six-month forecast is really projecting
three to eight months past the last observation.
"""
import numpy as np
import pandas as pd

# The Texas half of the Permian storage footprint, as the RRC names them.
# The New Mexico half -- Washington Ranch (Eddy) and Grama Ridge (Lea) -- is
# not reported per facility anywhere public, but both fields are Permian and
# together they are exactly the EIA New Mexico statewide series, so that
# series enters as `extra`. Seven facilities in total; see
# config/permian_storage_facilities.json.
PERMIAN_TX = (
    "Keystone Gas Storage",   # Winkler
    "WAHA (Gas Storage)",     # Reeves
    "Salado (Loop Yates)",    # Gaines
    "Loop (Yates)",           # Gaines
    "Felmac (Yates)",         # Gaines
)
MIN_HISTORY = 24
HORIZONS = range(1, 7)
# EIA publishes no vintage dates for its state series, so unlike the RRC
# reports -- whose publication date is read from each PDF -- New Mexico's
# availability has to be assumed. The Natural Gas Monthly carries month M at
# the end of M+2.
EIA_ASSUMED_LAG_MONTHS = 2


def select_fields(history, fields):
    """History rows for `fields`, with month cast to a period.

    The common first step for every consumer that filters the raw history
    down to one facility set; see also facilities.derive_parameters and
    report.facility_panel.
    """
    frame = history[history.field.isin(fields)].copy()
    frame["month"] = pd.PeriodIndex(frame.month, freq="M")
    return frame


def _prepare(history, fields):
    frame = select_fields(history, fields)
    frame["published_at"] = pd.to_datetime(
        frame.published_at, utc=True, format="mixed"
    )
    return frame


def aggregate_inventory(history, fields, extra=None):
    """Combined month-end working gas in Bcf for a set of facilities.

    `extra` adds a separately sourced regional series, such as the EIA's
    statewide New Mexico figure, which has no facility detail.
    """
    frame = _prepare(history, fields)
    inventory = frame.groupby("month").working_gas_mmcf.sum(min_count=1) / 1000
    if extra is None:
        return inventory
    shared = inventory.index.intersection(extra.index)
    return (inventory[shared] + extra[shared]).rename("working_gas_bcf")


def published_by(history, fields):
    """When each month's inventory first became knowable."""
    return _prepare(history, fields).groupby("month").published_at.max()


def assumed_publication(months):
    """When the EIA's statewide figure for each month becomes knowable.

    The one place this convention lives. `score_benchmarks` holds a
    combined series back by it and `latest_observation` picks its anchor
    with it, so the two cannot drift into disagreeing about when New
    Mexico was available.
    """
    return pd.Series(
        {
            month: pd.Timestamp(
                (month + EIA_ASSUMED_LAG_MONTHS + 1).to_timestamp(), tz="UTC"
            )
            for month in months
        },
        dtype="datetime64[ns, UTC]",
    )


def _forecast(known, target, model):
    """One benchmark's prediction of the change in `target`, or NaN."""
    if model == "zero":
        return 0.0
    if model == "persistence":
        return float(known.iloc[-1])
    same = known[known.index.month == target.month]
    return float(same.median()) if len(same) >= 2 else np.nan


def _inventory_change(history, fields, extra=None):
    """(inventory, published-by, month-on-month change), in Bcf."""
    inventory = aggregate_inventory(history, fields, extra=extra)
    published = published_by(history, fields)
    change = inventory.diff().dropna()
    return inventory, published, change


def _published_through(inventory, published, extra):
    """Publication dates for the combined series, held back by the slower
    of the two sources when `extra` is present."""
    if extra is None:
        return published
    return pd.concat(
        [published, assumed_publication(inventory.index)], axis=1
    ).max(axis=1)


def _known_changes(change, published, as_of):
    """The monthly changes an observer at `as_of` had actually been shown."""
    return change[[
        month
        for month in change.index
        if month in published.index and published[month] <= as_of
    ]]


def seasonal_forecast(history, months, as_of, fields=PERMIAN_TX, extra=None):
    """The seasonal benchmark pointed forward, in Bcf per delivery month.

    `score_benchmarks` evaluates this same rule -- the median of the changes
    already *published* for the same calendar month, and only where at least
    two of them exist -- at past origins. This is the identical rule applied
    to delivery months that have not happened yet, which is what the live
    forecast ships as the contract's `base`. Both read `_forecast`, so the
    scored benchmark and the published base cannot drift apart.

    Strictly point-in-time: a month enters only once `published` (or, for
    `extra`, `assumed_publication`) says it was knowable by `as_of`. Months
    with fewer than two same-calendar-month observations come back NaN
    rather than as a single stale reading.
    """
    inventory, published, change = _inventory_change(history, fields, extra=extra)
    known = _known_changes(
        change, _published_through(inventory, published, extra), as_of
    )
    months = pd.PeriodIndex(months, freq="M")
    return pd.Series(
        [_forecast(known, month, "seasonal") for month in months],
        index=months, dtype=float, name="seasonal_bcf",
    )


def score_benchmarks(history, fields=PERMIAN_TX, horizons=HORIZONS, extra=None):
    """Rolling-origin benchmark forecasts of the monthly change, in Bcf.

    One row per (origin, horizon): the realized change and what each null
    model would have predicted using only reports published by the origin.
    """
    inventory, published, change = _inventory_change(history, fields, extra=extra)
    published = _published_through(inventory, published, extra)
    rows = []
    for origin in inventory.index:
        as_of = pd.Timestamp(origin.to_timestamp(), tz="UTC")
        known = _known_changes(change, published, as_of)
        if len(known) < MIN_HISTORY:
            continue
        for horizon in horizons:
            target = origin + horizon
            if target not in change.index:
                continue
            rows.append(
                dict(
                    origin=origin,
                    horizon=horizon,
                    target=target,
                    actual=change[target],
                    **{
                        model: _forecast(known, target, model)
                        for model in ("zero", "persistence", "seasonal")
                    },
                    stale_months=(origin - known.index[-1]).n,
                )
            )
    return pd.DataFrame(rows).dropna(subset=["seasonal"]).reset_index(drop=True)


def scorecard(scored, models=("zero", "persistence", "seasonal")):
    """MAE in Bcf per model, overall and by horizon."""
    def mae(frame, column):
        return float((frame[column] - frame.actual).abs().mean())

    overall = {model: mae(scored, model) for model in models}
    by_horizon = {
        int(horizon): {model: mae(group, model) for model in models}
        for horizon, group in scored.groupby("horizon")
    }
    return dict(
        observations=len(scored),
        origins=int(scored.origin.nunique()),
        overall=overall,
        by_horizon=by_horizon,
    )


def project_inventory(history, fields, origin, model, scored, extra=None,
                      horizons=HORIZONS):
    """The inventory path a model implies from one origin, in Bcf.

    The path starts at the last inventory actually published by the origin and
    accumulates forecast changes for **every** month from there to the end of
    the horizon -- including the two to four unobserved months between the
    last report and the origin. Skipping that gap anchors the path to a stale
    level and biases the whole trajectory.
    """
    inventory, published, change = _inventory_change(history, fields, extra=extra)
    as_of = pd.Timestamp(origin.to_timestamp(), tz="UTC")
    known = change[[
        month
        for month in change.index
        if month in published.index and published[month] <= as_of
    ]]
    start_month = known.index[-1]
    last = origin + max(horizons)
    months = [start_month + step for step in range(1, last.ordinal - start_month.ordinal + 1)]
    steps = [_forecast(known, month, model) for month in months]
    path = pd.Series(float(inventory[start_month]) + np.cumsum(steps), index=months)
    path.attrs["start"] = float(inventory[start_month])
    path.attrs["start_month"] = start_month
    path.attrs["months_projected"] = len(months)
    return path


def latest_observation(history, fields, as_of, use_preliminary=True, extra=None):
    """The freshest inventory reading published by `as_of`.

    Every G-3 report carries its own month-end working gas *and* a
    preliminary figure for the middle of the following month. Using the
    preliminary moves the anchor about fifteen days closer to the present,
    which matters when the published data is already two to four months old.

    The preliminary is partial -- all five Texas facilities report it in only
    42 of 92 months -- so it is scaled onto the month-end basis by the ratio
    of the facilities that did report, rather than summed as if complete.
    That ratio is a *Texas* figure and scales only the Texas level: New
    Mexico has no preliminary, and it is 81% of the footprint, so scaling
    it by Texas' mid-month move would swing the reading by several Bcf.

    With `extra`, the anchor is the latest month for which **both** sources
    had published by `as_of` -- the RRC from each report's own date, the EIA
    from `assumed_publication`. Taking the latest *Texas* month and adding
    `extra` only when that month happens to be in the series reads an EIA
    figure the EIA had not released yet, and silently drops 81% of the
    asset whenever the series is the staler of the two. Both are refused
    here, at the cost of an anchor one to two months older.
    """
    frame = _prepare(history, fields)
    visible = frame[frame.published_at <= as_of]
    if visible.empty:
        raise ValueError(f"no reports published by {as_of}")
    if extra is None:
        month = visible.month.max()
    else:
        assumed = assumed_publication(extra.index)
        shared = sorted(set(visible.month.unique()) & set(assumed.index[assumed <= as_of]))
        if not shared:
            eia = assumed.index[assumed <= as_of]
            raise ValueError(
                f"no month by {as_of} has both a published report and a published "
                f"`extra` figure: reports run through {visible.month.max()}, "
                f"`extra` is assumed published through "
                f"{eia.max() if len(eia) else 'nothing'} on a "
                f"{EIA_ASSUMED_LAG_MONTHS}-month lag -- refusing to omit it"
            )
        month = shared[-1]
    final = visible[visible.month == month]
    texas = final.working_gas_mmcf.sum() / 1000
    elsewhere = 0.0 if extra is None else float(extra[month])
    observed_on = pd.Timestamp(month.to_timestamp(how="end").date(), tz="UTC")
    reading = dict(
        observed_on=observed_on,
        level_bcf=float(texas + elsewhere),
        source="month-end",
        month=month,
    )
    if not use_preliminary:
        return reading

    both = final.dropna(subset=["working_gas_mmcf", "preliminary_mmcf"])
    if both.empty:
        return reading
    # Scale the reported preliminary onto the full month-end basis.
    ratio = both.preliminary_mmcf.sum() / both.working_gas_mmcf.sum()
    midpoint = pd.Timestamp((month + 1).to_timestamp().date(), tz="UTC") + pd.Timedelta(
        days=14
    )
    return dict(
        observed_on=midpoint,
        level_bcf=float(texas * ratio + elsewhere),
        source="mid-month preliminary",
        month=month + 1,
    )
