#!/usr/bin/env python3
"""Far West (Permian, ERCOT) power-burn demand forecast.

The recipe: regress daily Far West zone load (MW) on a choice of
calendar / weather / production regressors, turn the predicted load into a
gas-fleet capacity factor, dispatch the EIA-860/923 merit order
cheapest-heat-rate-first to that capacity factor for an implied Texas
gas-fired generation burn, then add New Mexico's monthly Bcf/d (Eddy +
Lea, outside ERCOT, no daily resolution) as a flat additive term.

Two choices are deliberately left open here, both discussed at length in
README.md -- this module implements every option and measures them, it
does not pick a winner:

1. **Which load source.** `ercot_client`'s credentialed API and
   `native_load`'s keyless archive disagree by ~300 MW sd in Far West --
   enough that fitting on one and backtesting on the other would put a
   regime break at the join. `history_for(source)` builds a self-contained
   history end to end on exactly one of them; the two are never spliced.
   `forecast`'s `source` keyword defaults to "archive" only because it
   needs no credentials to run unattended, not because it has been shown
   more accurate -- README.md reports both, it does not resolve this.
2. **Which candidate regressor set.** `select_model` picks automatically
   by holdout error (never seen during selection), so no CANDIDATES entry
   is hardcoded as "the" model; `forecast` calls it rather than assuming
   an answer.

A third thing is a plain limitation, not a choice: the *registered* gas
fleet EIA-860/923 can see is 2,681 MW against a ~7,500 MW zone load --
most Far West load is served by behind-the-meter generation and imports
EIA-860 cannot see (see build_far_west_inputs.py's TODO.md), so there is
no daily series of actual Far West gas burn to fit the load-to-burn step
against. `texas_burn_bcfd`'s *level* is therefore an assumption, not a
fit: the fleet's capacity factor is scaled linearly with predicted load
and anchored to the single cross-checked capacity factor TODO.md measured
(45-50%, via an independent route). Which exact point in that range is
right, and whether capacity factor really moves linearly with zone load,
is a product decision, flagged, not resolved, by this code.

What is *not* assumed any more is how a capacity factor becomes a burn.
That step is the merit order itself: units dispatch in ascending heat
rate and each running unit burns its own MW x its own heat rate. Charging
every MW the fleet's single capacity-weighted 9.556 MMBtu/MWh -- which is
what this module did -- threw the 7.00-12.57 spread away and overstated
burn at every capacity factor below 100%. The one measured check that
exists, EIA-923's monthly observed burn for this same fleet
(`observed_burn_scale`, `texas_monthly_burn`), is fleet-level and monthly:
enough to say the raw path runs 29% high on 2025, not enough to fit a
daily conversion on.
"""
from __future__ import annotations

import calendar
import functools
import importlib.util
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

_POWER_DIR = Path(__file__).resolve().parent
if str(_POWER_DIR) not in sys.path:
    sys.path.insert(0, str(_POWER_DIR))

_PRICING_DIR = _POWER_DIR.parents[1]
if str(_PRICING_DIR) not in sys.path:
    sys.path.insert(0, str(_PRICING_DIR))

from contract import CORE_COLUMNS, periods, validate  # noqa: E402

import backtest  # noqa: E402
import native_load  # noqa: E402
import weather  # noqa: E402
from build_far_west_inputs import (  # noqa: E402
    MMBTU_PER_MCF,
    new_mexico_monthly_burn,
    texas_merit_order,
    texas_monthly_burn,
)

# pricing/supply/fetch.py is read via its own file path (not a bare `import
# fetch`) so this never collides with another module of the same name on
# sys.path -- e.g. pricing/supply's own tests, which also do `import fetch`
# with pricing/supply on sys.path -- if both ever load in one process.
_SUPPLY_FETCH_PATH = _PRICING_DIR / "supply" / "fetch.py"
_supply_fetch_spec = importlib.util.spec_from_file_location("power_supply_fetch", _SUPPLY_FETCH_PATH)
supply_fetch = importlib.util.module_from_spec(_supply_fetch_spec)
_supply_fetch_spec.loader.exec_module(supply_fetch)

API_LOAD_CSV = _POWER_DIR / "data" / "ercot_permian_load_2025.csv"

LOAD_SOURCES: tuple[str, ...] = ("archive", "api", "spliced")

# Incremental on top of "weekend" (calendar effects only): temperature adds
# weather, production adds STEO Permian marketed-gas production, both adds
# both. See select_model for how one of these is actually chosen.
CANDIDATES: dict[str, list[str]] = {
    "weekend": ["is_weekend", "annual_sin", "annual_cos"],
    "temperature": ["is_weekend", "annual_sin", "annual_cos", "cdd", "hdd"],
    "production": ["is_weekend", "annual_sin", "annual_cos", "permian_production_bcfd"],
    "both": ["is_weekend", "annual_sin", "annual_cos", "cdd", "hdd", "permian_production_bcfd"],
}

CDD_HDD_BASE_F = 65.0

# Midpoint of the 45-50% Far West gas-fleet capacity factor that
# build_far_west_inputs.py's TODO.md cross-check implies (0.594 Bcf/d at
# 100% CF against New Mexico's independently measured ~0.140 Bcf/d /
# 32-34% share). There is no observed burn series to calibrate this
# against directly -- see the module docstring. Picking the exact point in
# that range is a product decision left open; this is a placeholder.
CAPACITY_FACTOR_AT_REFERENCE_LOAD = 0.475

# Muxin's ruling, 2026-11-13: ship `both` (temperature + production).
# It wins at every monthly horizon and is the only candidate that beats
# persistence from horizon 3 on. Pass candidate="auto" to let select_model
# choose instead; the selection report is emitted either way.
DEFAULT_CANDIDATE = "both"

# Muxin's ruling, 2026-11-13: publish the conversion both ways.
#   "raw"      - the original anchoring, CAPACITY_FACTOR_AT_REFERENCE_LOAD
#                against the whole fitting window's mean load.
#   "observed" - anchored so the conversion reproduces what EIA-923 says
#                these plants actually burned in CALIBRATION_YEAR. On 2025
#                the raw path runs 46% high, because it scales burn with a
#                zone load that grew 122% while the gas fleet did not.
CALIBRATIONS = ("raw", "observed")
DEFAULT_CALIBRATION = "raw"
CALIBRATION_YEAR = 2025

DEFAULT_HOLDOUT = 60
DEFAULT_HORIZONS = range(1, 7)


# ---------------------------------------------------------------------------
# History assembly
# ---------------------------------------------------------------------------


def _daily_mean(hourly_mw: pd.Series) -> pd.Series:
    daily = hourly_mw.groupby(hourly_mw.index.date).mean()
    daily.index = pd.DatetimeIndex(daily.index)
    return daily


def _daily_load_mw_archive(start: date, end: date, *, today: date | None = None) -> pd.Series:
    hourly = native_load.hourly_load(start, end, today=today)
    return _daily_mean(hourly["far_west_mw"])


def _daily_load_mw_api() -> pd.Series:
    """The committed ercot_client API extract for 2025 -- the one source
    this component can use without ERCOT credentials (which nobody has
    set here). Index built exactly as instructed: date + (hour_ending's
    leading two digits - 1) hours."""
    raw = pd.read_csv(API_LOAD_CSV)
    hour = raw["hour_ending"].str.slice(0, 2).astype(int) - 1
    index = pd.to_datetime(raw["date"]) + pd.to_timedelta(hour, unit="h")
    hourly = pd.Series(raw["far_west_mw"].to_numpy(dtype=float), index=pd.DatetimeIndex(index)).sort_index()
    return _daily_mean(hourly)


def _calendar_features(index: pd.DatetimeIndex) -> pd.DataFrame:
    day_of_year = index.dayofyear.to_numpy(dtype=float)
    year_length = np.where(index.is_leap_year, 366.0, 365.0)
    angle = 2 * np.pi * day_of_year / year_length
    return pd.DataFrame(
        {
            "is_weekend": (index.dayofweek >= 5).astype(float),
            "annual_sin": np.sin(angle),
            "annual_cos": np.cos(angle),
        },
        index=index,
    )


def _degree_days(temp_f: pd.Series) -> pd.DataFrame:
    cdd = (temp_f - CDD_HDD_BASE_F).clip(lower=0.0)
    hdd = (CDD_HDD_BASE_F - temp_f).clip(lower=0.0)
    return pd.DataFrame({"cdd": cdd, "hdd": hdd}, index=temp_f.index)


@functools.lru_cache(maxsize=1)
def permian_production_history() -> pd.Series:
    """Monthly Permian marketed-gas production, Bcf/d, PeriodIndex.

    Combines the `jun24` STEO vintage (the earliest with the Permian
    breakout; covers 2020-01 on) with the current release (which revises
    recent months and extends into EIA's own forward STEO forecast) --
    the current release wins on any overlapping month.
    """
    base = supply_fetch.steo_series(supply_fetch.MARKETED_GAS, release="jun24")
    current = supply_fetch.steo_series(supply_fetch.MARKETED_GAS)
    return current.combine_first(base).sort_index()


def historical_production_cutoff(today: date) -> pd.Period:
    """STEO's last actually-*historical* month as of `today`: the month
    before the one `today` falls in. Later months in
    `permian_production_history()` are EIA's own forecast and must not be
    used as a historical regressor (only as a forward input, in `forecast`)."""
    return pd.Period(today.isoformat(), freq="M") - 1


def _daily_production(index: pd.DatetimeIndex, monthly: pd.Series) -> pd.Series:
    months = pd.PeriodIndex(index, freq="M")
    return pd.Series(months.map(monthly).to_numpy(dtype=float), index=index, name="permian_production_bcfd")


def monthly_source_offset() -> pd.Series:
    """API minus archive Far West load, mean MW, by calendar month.

    The two ERCOT publications measure different things, so they differ by
    a systematic, seasonal amount rather than by noise: about +200 to +300
    MW November through April and -40 to -70 MW in July and August. The
    offset is measured on the overlap, never assumed.
    """
    archive = _daily_load_mw_archive(date(2019, 1, 1), date(2026, 10, 31))
    api = _daily_load_mw_api()
    common = pd.DatetimeIndex(archive.index).intersection(pd.DatetimeIndex(api.index))
    if len(common) < 90:
        raise ValueError(
            f"only {len(common)} overlapping days between the archive and API load "
            "series -- too few to measure the offset between them"
        )
    difference = pd.Series(
        api.reindex(common).to_numpy(dtype=float) - archive.reindex(common).to_numpy(dtype=float),
        index=common,
    )
    return difference.groupby(difference.index.month).mean()


def _daily_load_mw_spliced(*, today: date | None = None) -> pd.Series:
    """The API series where it exists, the archive elsewhere, both on the
    API's basis.

    Muxin's ruling, 2026-11-13: use the API as far back as it reaches and
    the archive for older history. Splicing them raw does not work --
    measured, it pushes the model from 3.897% WAPE to 4.333% and from
    beating persistence (4.156%) to losing to it. Correcting the archive by
    `monthly_source_offset` first recovers it exactly: 3.896%. So the
    splice happens on one basis, not two.
    """
    archive = _daily_load_mw_archive(date(2019, 1, 1), date(2026, 10, 31), today=today)
    api = _daily_load_mw_api()
    offset = monthly_source_offset()

    index = pd.DatetimeIndex(archive.index)
    adjusted = pd.Series(
        archive.to_numpy(dtype=float) + index.month.map(offset).to_numpy(dtype=float),
        index=index,
    )
    api_index = pd.DatetimeIndex(api.index)
    combined = adjusted.copy()
    combined.loc[combined.index.intersection(api_index)] = api.reindex(
        combined.index.intersection(api_index)
    ).to_numpy(dtype=float)
    return combined.sort_index()


def history_for(source: str, *, today: date | None = None) -> pd.DataFrame:
    """The full daily regression dataset for one load source: `target`
    (Far West zone load, MW) plus every CANDIDATES feature column.

    Never mixes load sources (see module docstring). `source="api"` is
    confined to whatever the committed 2025 extract covers; any candidate
    using `permian_production_bcfd` is further confined to the months
    STEO's historical data actually covers (2020-01 on, per the jun24
    vintage) within that window.
    """
    today = today or date.today()
    if source == "archive":
        daily = _daily_load_mw_archive(date(2019, 1, 1), date(2026, 10, 31), today=today)
    elif source == "api":
        daily = _daily_load_mw_api()
    elif source == "spliced":
        daily = _daily_load_mw_spliced(today=today)
    else:
        raise ValueError(f"unknown load source {source!r}; expected one of {LOAD_SOURCES}")

    index = pd.DatetimeIndex(daily.index)
    frame = _calendar_features(index)
    frame["target"] = daily.to_numpy(dtype=float)

    temp = weather.daily_temperature_f(index.min().date(), index.max().date(), today=today)
    temp = temp.reindex(index)
    frame = frame.join(_degree_days(temp))

    cutoff = historical_production_cutoff(today)
    monthly_production = permian_production_history()
    monthly_production = monthly_production[monthly_production.index <= cutoff]
    frame["permian_production_bcfd"] = _daily_production(index, monthly_production)

    return frame[
        ["target", "is_weekend", "annual_sin", "annual_cos", "cdd", "hdd", "permian_production_bcfd"]
    ]


# ---------------------------------------------------------------------------
# Model selection (Task 6)
# ---------------------------------------------------------------------------


def select_model(
    history: pd.DataFrame, holdout: int, *, horizons: range = DEFAULT_HORIZONS
) -> tuple[str, pd.DataFrame]:
    """Pick the CANDIDATES entry with the lowest selection-window MAE.

    "Selection window" means every rolling-origin score (`backtest.score`)
    whose origin is NOT one of the last `holdout` origins any candidate
    was scored at -- the holdout tail is never looked at while choosing,
    only reported alongside the choice, so a holdout-vs-selection gap
    (selection overfitting) is visible rather than silently absorbed into
    the winning pick. See README.md's selection-vs-holdout table.

    Returns `(chosen, report)`. `report` carries, per candidate: selection-
    and holdout-window MAE (`selection_mae_mw`/`holdout_mae_mw`), how many
    scored rows each covered (`selection_n`/`holdout_n`), and the full
    `selection_origins`/`holdout_origins` sets (padded to the longer
    column's length with NaT, so the two are directly comparable with
    `.isin` -- see test_selection_uses_a_holdout_never_seen_during_selection).
    """
    per_candidate = {
        name: backtest.score(history[["target"] + columns], horizons)
        for name, columns in CANDIDATES.items()
    }

    all_origins = sorted(
        set().union(*(set(scored["origin"]) for scored in per_candidate.values()))
    )
    if len(all_origins) <= holdout:
        raise ValueError(
            f"only {len(all_origins)} scoreable origins available for a holdout of {holdout}"
        )
    holdout_origins = all_origins[-holdout:]
    selection_origins = all_origins[:-holdout]
    holdout_set = set(holdout_origins)
    selection_set = set(selection_origins)

    def _mae(frame: pd.DataFrame) -> float:
        if frame.empty:
            return float("nan")
        return float((frame["model"] - frame["actual"]).abs().mean())

    rows = []
    for name, scored in per_candidate.items():
        selection_rows = scored[scored["origin"].isin(selection_set)]
        holdout_rows = scored[scored["origin"].isin(holdout_set)]
        rows.append(
            {
                "candidate": name,
                "selection_mae_mw": _mae(selection_rows),
                "holdout_mae_mw": _mae(holdout_rows),
                "selection_n": int(len(selection_rows)),
                "holdout_n": int(len(holdout_rows)),
            }
        )
    scores = pd.DataFrame(rows)
    chosen = str(scores.loc[scores["selection_mae_mw"].idxmin(), "candidate"])

    report = pd.DataFrame(
        {
            "candidate": scores["candidate"],
            "selection_mae_mw": scores["selection_mae_mw"],
            "holdout_mae_mw": scores["holdout_mae_mw"],
            "selection_n": scores["selection_n"],
            "holdout_n": scores["holdout_n"],
            "selection_origins": pd.Series(selection_origins),
            "holdout_origins": pd.Series(holdout_origins),
        }
    )
    return chosen, report


# ---------------------------------------------------------------------------
# Load -> Texas gas burn
# ---------------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def _fleet_capacity_and_heat_rate() -> tuple[float, float]:
    """The fleet's total MW and its capacity-weighted heat rate (9.556
    MMBtu/MWh). The weighted average is still the right number for "what
    does the whole fleet burn flat out" -- it is only wrong as the heat
    rate charged to a *partly* dispatched fleet, which is what
    `_dispatch_stack` below exists to fix."""
    units = _dispatch_units()
    capacity_mw = float(units["nameplate_mw"].sum())
    weighted_heat_rate = float(
        (units["nameplate_mw"] * units["heat_rate_mmbtu_per_mwh"]).sum() / capacity_mw
    )
    return capacity_mw, weighted_heat_rate


@functools.lru_cache(maxsize=1)
def _dispatch_units() -> pd.DataFrame:
    """The merit order, cheapest heat rate first, as the dispatch stack.

    Units EIA-860 gives no nameplate capacity for are dropped -- exactly as
    the capacity-weighted average dropped them, NaN falling out of both its
    numerator and its denominator -- so the two paths still agree exactly
    at 100% capacity factor.
    """
    units = texas_merit_order()[["nameplate_mw", "heat_rate_mmbtu_per_mwh"]].dropna()
    units = units[units["nameplate_mw"] > 0.0]
    if units.empty:
        raise ValueError("merit order carries no dispatchable capacity")
    return units.sort_values("heat_rate_mmbtu_per_mwh", kind="stable").reset_index(drop=True)


@functools.lru_cache(maxsize=1)
def _dispatch_stack() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """`(cumulative_mw, cumulative_mmbtu_per_hour, heat_rate)`.

    Cumulative burn against cumulative MW is the fleet's dispatch curve: a
    continuous, increasing, piecewise-linear function whose slope in each
    segment is that unit's own heat rate. Both cumulative arrays start at
    0, so segment `i` runs from `cumulative_mw[i]` to `cumulative_mw[i+1]`
    at `heat_rate[i]` -- which makes `np.interp` an exact evaluator
    (partial dispatch of the marginal unit included, no rounding to whole
    units) and the ladder exactly invertible.
    """
    units = _dispatch_units()
    nameplate = units["nameplate_mw"].to_numpy(dtype=float)
    heat_rate = units["heat_rate_mmbtu_per_mwh"].to_numpy(dtype=float)
    cumulative_mw = np.concatenate(([0.0], np.cumsum(nameplate)))
    cumulative_burn = np.concatenate(([0.0], np.cumsum(nameplate * heat_rate)))
    # Memoised and handed to every caller, so make it impossible for one of
    # them to edit the stack every later dispatch reads.
    for array in (cumulative_mw, cumulative_burn, heat_rate):
        array.flags.writeable = False
    return cumulative_mw, cumulative_burn, heat_rate


def dispatch_burn_mmbtu_per_hour(required_mw):
    """What the fleet burns, MMBtu/h, serving `required_mw` cheapest-first.

    `sum(dispatched MW_i x heat_rate_i)` over the units actually running --
    NOT `required_mw x fleet-average heat rate`, which charges the fleet's
    worst units against MW they are not producing. The marginal unit is
    part-loaded, as it is in reality.

    Outside `[0, fleet capacity]` this saturates: 0 below, and the whole
    fleet's flat-out burn above, which is the `[0, fleet_max_bcfd()]` clip
    `texas_burn_bcfd` has always applied.
    """
    cumulative_mw, cumulative_burn, _ = _dispatch_stack()
    return np.interp(required_mw, cumulative_mw, cumulative_burn)


def dispatched_mw_for_burn(burn_mmbtu_per_hour):
    """The inverse: the MW a cheapest-first dispatch must serve to burn
    `burn_mmbtu_per_hour`. Exact, because the dispatch curve is increasing
    and piecewise linear."""
    cumulative_mw, cumulative_burn, _ = _dispatch_stack()
    return np.interp(burn_mmbtu_per_hour, cumulative_burn, cumulative_mw)


def marginal_heat_rate(dispatched_mw: float) -> float:
    """The heat rate of the unit serving the last of `dispatched_mw` --
    7.83 MMBtu/MWh at 30% of this fleet, 10.17 at 50%, 10.81 at 70%,
    12.57 at 95%."""
    cumulative_mw, _, heat_rate = _dispatch_stack()
    unit = int(np.searchsorted(cumulative_mw[1:], float(dispatched_mw), side="left"))
    return float(heat_rate[min(unit, len(heat_rate) - 1)])


def dispatched_average_heat_rate(required_mw: float) -> float:
    """The average heat rate of the units actually running to serve
    `required_mw`. Below 100% capacity factor this sits below the fleet's
    capacity-weighted 9.556 (7.74 at CAPACITY_FACTOR_AT_REFERENCE_LOAD),
    because the units left idle are the inefficient ones."""
    required_mw = float(required_mw)
    if required_mw <= 0.0:
        return float("nan")
    capacity_mw, _ = _fleet_capacity_and_heat_rate()
    served = min(required_mw, capacity_mw)
    return float(dispatch_burn_mmbtu_per_hour(served)) / served


def _bcfd_from_mmbtu_per_hour(mmbtu_per_hour):
    return mmbtu_per_hour * 24.0 / (1e6 * MMBTU_PER_MCF)


def fleet_max_bcfd() -> float:
    """What the Far West gas fleet would burn, Bcf/d, with every unit
    running flat out at its own heat rate -- the hard physical ceiling
    `texas_burn_bcfd` clips to.

    This is identical to the old `capacity x capacity-weighted heat rate`,
    and necessarily so: with the whole fleet dispatched,
    `sum(MW_i x heat_rate_i)` IS `total_MW x weighted-average heat rate`.
    100% capacity factor is the one case the single-average conversion got
    right; see tests/test_forecast.py::
    test_dispatch_at_full_output_equals_the_average_heat_rate_path.
    """
    capacity_mw, _ = _fleet_capacity_and_heat_rate()
    return float(_bcfd_from_mmbtu_per_hour(dispatch_burn_mmbtu_per_hour(capacity_mw)))


def observed_burn_scale(history: pd.DataFrame, reference_load_mw: float) -> float:
    """How far the raw conversion is from what EIA-923 actually measured.

    Returned as a multiplier on the raw slope, so the two calibrations
    differ by exactly one number the output can report.

    Both sides must be measured over the SAME period. The observed burn is
    CALIBRATION_YEAR's, so it is compared against CALIBRATION_YEAR's mean
    load -- not against `reference_load_mw`, which is the whole fitting
    window's mean and sits far below it. Anchoring to the reference load
    instead gives a number above 1, implying the raw path is *low*; the
    honest figure against 2025's own load is **0.8584 at the shipped
    reference load of 5,653 MW, i.e. the raw path runs 16.5% high**. That
    gap is the whole finding, so getting the denominator right is the
    point.

    The figures here were 0.815 and "23% high" and were measured before
    the reference load became the dropna'd fit frame's mean rather than
    the full history's. Re-measure them with `observed_burn_scale` rather
    than trusting this paragraph if the fit window moves again.

    `scale` multiplies the capacity factor, so the correction is measured
    in capacity-factor space: the MW a cheapest-first dispatch needs to
    reproduce the observed burn, over the MW the raw path dispatches. With
    the burn curve no longer linear in MW, a ratio of Bcf/d would not
    reproduce the observed burn when fed back through `texas_burn_bcfd`;
    this ratio does, exactly.

    It was 0.685 before the load-to-burn step dispatched the merit order,
    when every MW was charged the fleet's 9.556 average instead of the 8.43
    the units actually running average at 2025's load. One consequence to
    be explicit about: because efficient units burn less per MW, the same
    observed 0.269 Bcf/d now implies 1,446 MW running (CF 0.539) rather
    than the 0.453 `build_far_west_inputs.observed_capacity_factor` reads
    off the flat fleet average -- above TODO.md's 45-50% cross-check band,
    not inside it. CAPACITY_FACTOR_AT_REFERENCE_LOAD is left alone here
    regardless; where the anchor should sit stays a product decision.
    """
    observed_bcfd = float(texas_monthly_burn(CALIBRATION_YEAR).mean())
    year_load = history.loc[str(CALIBRATION_YEAR), "target"].dropna()
    if year_load.empty:
        raise ValueError(
            f"no load history in {CALIBRATION_YEAR} to calibrate against; "
            "the observed-burn calibration needs the year EIA-923 covers"
        )
    if observed_bcfd >= fleet_max_bcfd():
        raise ValueError(
            f"observed {CALIBRATION_YEAR} burn {observed_bcfd:.4f} Bcf/d is at or above "
            f"the fleet's flat-out {fleet_max_bcfd():.4f} Bcf/d; no capacity factor "
            "reproduces it, so the registered fleet is not the one that burned it"
        )
    capacity_mw, _ = _fleet_capacity_and_heat_rate()
    raw_mw = (
        CAPACITY_FACTOR_AT_REFERENCE_LOAD
        * float(year_load.mean())
        / reference_load_mw
        * capacity_mw
    )
    observed_mw = float(
        dispatched_mw_for_burn(observed_bcfd / _bcfd_from_mmbtu_per_hour(1.0))
    )
    return observed_mw / raw_mw


def texas_burn_bcfd(load_mw, reference_load_mw: float, scale: float = 1.0):
    """Implied Far West Texas gas-fired generation burn, Bcf/d, from a
    predicted Far West zone load level.

    Two steps, and only the first is an assumption. The fleet's capacity
    factor is assumed proportional to zone load, anchored so
    `reference_load_mw` (the fitting history's own mean load) implies
    CAPACITY_FACTOR_AT_REFERENCE_LOAD -- see the module docstring for why
    there is no observed burn series to fit that anchor against. The
    capacity factor then becomes a burn through the EIA-860/923 merit
    order itself: `dispatch_burn_mmbtu_per_hour` dispatches the required MW
    cheapest-heat-rate-first and sums each running unit's own MW x its own
    heat rate.

    It used to charge every MW the fleet's single capacity-weighted average
    of 9.556 MMBtu/MWh, which threw the merit order away. Generators
    dispatch cheapest-first, so below 100% capacity factor the running
    units are the efficient end of a 7.00-12.57 range: at
    CAPACITY_FACTOR_AT_REFERENCE_LOAD they average 7.74, not 9.556, and the
    average overstated their burn by 19%. The average is right only when
    the whole fleet runs flat out, and there the two paths agree exactly.

    Still clipped to [0, fleet_max_bcfd()] -- now "every unit running at its
    own heat rate" -- since the registered fleet cannot burn more than that
    regardless of how far load runs above the reference level.
    """
    capacity_mw, _ = _fleet_capacity_and_heat_rate()
    capacity_factor = (
        CAPACITY_FACTOR_AT_REFERENCE_LOAD * np.asarray(load_mw, dtype=float)
        / reference_load_mw
        * scale
    )
    required_mw = np.clip(capacity_factor * capacity_mw, 0.0, capacity_mw)
    return _bcfd_from_mmbtu_per_hour(dispatch_burn_mmbtu_per_hour(required_mw))


@functools.lru_cache(maxsize=1)
def _nm_monthly_normal() -> pd.Series:
    """New Mexico Permian (Eddy + Lea) burn, Bcf/d, by calendar month, for
    the only year EIA-860/923 give us (2025) -- used as a standing
    seasonal normal for any requested month, in or out of 2025. NM is
    outside ERCOT, has no daily resolution, and is a flat additive term
    regardless of which TX candidate/source is in play."""
    return new_mexico_monthly_burn(2025)


def new_mexico_bcfd_for_month(month: int) -> float:
    return float(_nm_monthly_normal()[pd.Period(f"2025-{month:02d}", freq="M")])


# ---------------------------------------------------------------------------
# Forecast (Task 6)
# ---------------------------------------------------------------------------


def _period_days(period: str, period_type: str, today: date) -> list[pd.Timestamp]:
    """The calendar days one `periods()` row stands for.

    "day" periods are exactly their own date. "bom"/"month" periods are
    the forecastable remainder of that calendar month: for "bom" that is
    tomorrow (today's own gas day is already the present, like the 14
    "day" periods, which also start tomorrow) through month end; for a
    full forward "month" it is the whole month. If "today" is itself the
    last day of its month, "bom" would otherwise be empty, so it falls
    back to month-end (today) itself rather than emitting nothing.
    """
    if period_type == "day":
        return [pd.Timestamp(period)]

    year, month = (int(part) for part in period.split("-"))
    last_day = calendar.monthrange(year, month)[1]
    month_start = pd.Timestamp(year=year, month=month, day=1)
    month_end = pd.Timestamp(year=year, month=month, day=last_day)
    if period_type == "bom":
        start = max(pd.Timestamp(today) + pd.Timedelta(days=1), month_start)
        if start > month_end:
            start = month_end
    else:
        start = month_start
    return list(pd.date_range(start, month_end, freq="D"))


def _climatological_temp_by_month(history: pd.DataFrame) -> pd.Series:
    """Recovers the original daily temperature from cdd/hdd (cdd - hdd ==
    temp - base) and averages it by calendar month -- the "normal" used
    for every future period, since no short-range weather forecast feed
    is wired in (see README.md's open product decisions)."""
    temp_proxy = CDD_HDD_BASE_F + history["cdd"] - history["hdd"]
    return temp_proxy.groupby(history.index.month).mean()


def _future_features(
    days: pd.DatetimeIndex,
    history: pd.DataFrame,
    monthly_production: pd.Series,
    *,
    temp_shift_f: float = 0.0,
    production_multiplier: float = 1.0,
) -> pd.DataFrame:
    frame = _calendar_features(days)
    temp_normal = _climatological_temp_by_month(history)
    temp = pd.Series(days.month, index=days).map(temp_normal).astype(float) + temp_shift_f
    frame = frame.join(_degree_days(pd.Series(temp.to_numpy(), index=days, name="temp_f")))
    frame["permian_production_bcfd"] = _daily_production(days, monthly_production * production_multiplier)
    return frame


def forecast(
    today: date,
    *,
    source: str = "archive",
    holdout: int = DEFAULT_HOLDOUT,
    candidate: str = DEFAULT_CANDIDATE,
    calibration: str = DEFAULT_CALIBRATION,
) -> pd.DataFrame:
    """PowerBurn forecast for Far West (Permian, ERCOT) plus New Mexico,
    conforming to pricing.contract.

    `candidate` is the regressor set to fit. It defaults to
    DEFAULT_CANDIDATE; pass "auto" to have `select_model` choose, which
    costs a full rolling-origin refit of every candidate and is why it is
    not the default.

    `source` picks which load series drives the regression end to end
    ("archive" by default, for credential-free operation -- see the
    module docstring; this is a default, not a finding). The candidate
    regressor set is chosen automatically by `select_model`.
    """
    today_ = today
    history = history_for(source, today=today_)
    # select_model refits every candidate at every origin, which is the
    # bulk of a run. With the candidate already decided it was being run
    # and then discarded, so it now runs only when it is actually asked to
    # choose.
    if candidate == "auto":
        chosen, selection_report = select_model(history, holdout=holdout)
    elif candidate in CANDIDATES:
        chosen, selection_report = candidate, None
    else:
        raise ValueError(
            f"unknown candidate {candidate!r}; expected one of "
            f"{tuple(CANDIDATES)} or 'auto'"
        )
    columns = CANDIDATES[chosen]

    fit_frame = history[["target"] + columns]
    coefficients = backtest.fit_linear(fit_frame)
    clean = fit_frame.dropna()
    fitted = backtest.predict_linear(coefficients, clean, columns)
    residuals = clean["target"].to_numpy(dtype=float) - fitted
    residual_quantiles = {q: float(np.quantile(residuals, q)) for q in (0.05, 0.25, 0.75, 0.95)}

    reference_load_mw = float(clean["target"].mean())
    # The newest load observation behind the fit -- this is what source_vintage means.
    load_vintage = pd.Timestamp(history["target"].dropna().index.max()).date()

    if calibration not in CALIBRATIONS:
        raise ValueError(f"unknown calibration {calibration!r}; expected one of {CALIBRATIONS}")
    burn_scale = 1.0 if calibration == "raw" else observed_burn_scale(history, reference_load_mw)

    temp_proxy = CDD_HDD_BASE_F + history["cdd"] - history["hdd"]
    monthly_climatology = temp_proxy.groupby(history.index.month).mean()
    anomaly = temp_proxy - history.index.month.map(monthly_climatology).astype(float)
    temp_anomaly_std = float(anomaly.std())

    cutoff = historical_production_cutoff(today_)
    monthly_production_full = permian_production_history()
    monthly_production_hist = monthly_production_full[monthly_production_full.index <= cutoff]
    production_spread = float(monthly_production_hist.pct_change().dropna().std())
    if not np.isfinite(production_spread):
        production_spread = 0.0

    rows: list[dict] = []
    for _, period_row in periods(today_).iterrows():
        period, period_type = period_row["period"], period_row["period_type"]
        days = pd.DatetimeIndex(_period_days(period, period_type, today_))
        month = int(days[0].month)
        nm_bcfd = new_mexico_bcfd_for_month(month)

        def _load(temp_shift: float = 0.0, production_multiplier: float = 1.0) -> np.ndarray:
            future = _future_features(
                days, history, monthly_production_full,
                temp_shift_f=temp_shift, production_multiplier=production_multiplier,
            )
            return backtest.predict_linear(coefficients, future, columns)

        scenario_load = {
            "base": _load(),
            "warm": _load(temp_shift=temp_anomaly_std),
            "cold": _load(temp_shift=-temp_anomaly_std),
            "high_production": _load(production_multiplier=1 + production_spread),
            "low_production": _load(production_multiplier=1 - production_spread),
        }

        is_daily = period_type == "day"
        for scenario, loads in scenario_load.items():
            load_value = float(loads[0]) if is_daily else float(np.mean(loads))
            burn = float(texas_burn_bcfd(load_value, reference_load_mw, burn_scale)) + nm_bcfd
            rows.append(_contract_row(period, period_type, scenario, burn, today_, source, chosen,
                                      calibration, load_vintage))

        base_load_value = (
            float(scenario_load["base"][0]) if is_daily else float(np.mean(scenario_load["base"]))
        )
        for quantile_name, quantile in (("p05", 0.05), ("p25", 0.25), ("p75", 0.75), ("p95", 0.95)):
            shifted_load = base_load_value + residual_quantiles[quantile]
            burn = float(texas_burn_bcfd(shifted_load, reference_load_mw, burn_scale)) + nm_bcfd
            rows.append(_contract_row(period, period_type, quantile_name, burn, today_, source, chosen,
                                      calibration, load_vintage))

    frame = pd.DataFrame(rows, columns=list(CORE_COLUMNS))
    frame.attrs["new_mexico_bcfd"] = new_mexico_bcfd_for_month(today_.month)
    frame.attrs["chosen_candidate"] = chosen
    frame.attrs["load_source"] = source
    frame.attrs["selection_report"] = selection_report
    return frame


def _contract_row(period, period_type, scenario, value, today, source, chosen,
                  calibration=DEFAULT_CALIBRATION, source_vintage=None) -> dict:
    """One contract row.

    `source_vintage` is the newest input observation date, which is what the
    contract asks for and what contract.require_fresh checks. It used to
    carry "{source}:{chosen}" -- a configuration string, not a date -- which
    made the freshness check meaningless and put the configuration in the
    wrong field. The configuration belongs in `method`, and now is there.
    """
    return {
        "component": "PowerBurn",
        "period": period,
        "period_type": period_type,
        "scenario": scenario,
        "value": float(value),
        "node": "permian",
        "issued_at": today.isoformat(),
        "source_vintage": (source_vintage or today).isoformat(),
        "method": (
            "far_west_load_regression+merit_order_capacity_factor+nm_monthly_normal"
            f"({source},{chosen},{calibration})"
        ),
    }


if __name__ == "__main__":
    today_ = date.today()
    result = forecast(today_)
    validate(result, "PowerBurn")
    print(result.to_string(index=False))
    print(f"chosen candidate: {result.attrs['chosen_candidate']}")
    print(f"load source: {result.attrs['load_source']}")
    print(f"new mexico bcfd: {result.attrs['new_mexico_bcfd']:.4f}")
