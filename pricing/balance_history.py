"""The months that actually happened, assembled from the components.

Named `balance_history` and not `history`, which is what it was first
called. `pricing/net-storage/src/history.py` already exists, and net-storage
puts `pricing/` on `sys.path` to reach the shared contract -- so a module
called `history.py` here shadowed theirs and broke their suite at
collection. It is the same name collision `congestion.py` documents for
`fetch.py`, walked into from the other direction.

Every model in this project is fitted or scored against the observed
Permian balance, and until now each one assembled it for itself. That is
how `waha_price` came to carry `LOCAL_DEMAND_BCF_D = 1.8`: assembling the
real series meant reaching into three components with three different
month conventions, and a constant was easier. One module doing it once
removes the excuse.

Two things here are deliberately awkward rather than hidden.

**Provenance.** Every column but power burn and `local_demand` is observed.
Power burn is reconstructed -- there is no meter on Permian gas-fired
generation, so it is inferred from Far West zone load through a conversion
calibrated on one year -- and `local_demand` contains it, so it inherits
that. The frame says so in `.attrs["provenance"]`, because a panel that
does not say which columns are measured invites the reader to trust all of
them equally.

**Point-in-time.** `as_of` means what was *published* by that date, not
what the data is nominally about. For STEO that is the newest release whose
own modelling-completion date precedes `as_of` -- not the release named
after the month, which is published a week or two into it and would hand a
backtest a vintage nobody had. Net storage filters on `published_at` the
same way. The other two components cannot do it: R/C/I and field use are a
transformation of the latest EIA vintage with no archive behind them, and
the power conversion carries one scalar fitted on 2025 and applied to every
period. `contaminated_inputs()` names both rather than letting them pass.

**Field use is not demand here.** Lease fuel burns at the wellhead and plant
fuel inside the processing plant, so neither is ever pipeline gas. `rci` is
R/C/I only, `local_demand` is `rci + power_burn`, and field use is deducted
from supply -- on the marketed basis it was measured on, so the deduction is
`field_use x DRY_FACTOR` and the column consumers close the identity against
is `pipeline_supply`. `balance.py` does the same thing to the forward
components and its docstring derives the arithmetic.
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import date
from functools import lru_cache
from pathlib import Path

import pandas as pd

PRICING_DIR = Path(__file__).resolve().parent

#: The column each caller reads, and whether the number in it was measured.
PROVENANCE: dict[str, str] = {
    "supply_dry": "observed",
    "net_storage": "observed",
    "rci": "observed",
    "field_use": "observed",
    "field_use_dry": "observed",
    "pipeline_supply": "observed",
    "power_burn": "reconstructed",
    "local_demand": "reconstructed",
}


def _load_by_path(name: str, path: Path):
    """Load a module by file path, under a private name.

    Two components ship a `fetch.py`, and `net-storage` has a hyphen in its
    directory name, so neither can be reached by a bare import: whichever
    lands on `sys.path` first would win for the whole process. The
    convention is `congestion.py`'s, copied here.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def _supply_fetch():
    return _load_by_path("history_supply_fetch", PRICING_DIR / "supply" / "fetch.py")


@lru_cache(maxsize=1)
def _storage_benchmarks():
    return _load_by_path(
        "history_storage_benchmarks",
        PRICING_DIR / "net-storage" / "src" / "benchmarks.py",
    )


@lru_cache(maxsize=1)
def _rci_history():
    """`model/permian` is a real package using relative imports, so its
    parent directory goes on `sys.path` and it is imported by name."""
    model_dir = PRICING_DIR / "demand" / "res&comm+industrial" / "model"
    if str(model_dir) not in sys.path:
        sys.path.insert(0, str(model_dir))
    import permian.history as rci  # noqa: PLC0415 -- deliberate late import

    return rci


@lru_cache(maxsize=1)
def _power_forecast():
    """The power component, loaded BY PATH under a private name.

    A bare `import forecast` was wrong and two separate callers hit it on
    the same day: `pricing/supply/forecast.py` and
    `pricing/net_exports/src/forecast.py` are both called `forecast`, so
    whichever landed on `sys.path` first won and this returned the wrong
    module -- failing with `AttributeError: module 'forecast' has no
    attribute 'history_for'`. The same name collision as the one that
    made this file `balance_history.py` rather than `history.py`, from
    the other direction.
    """
    power_dir = PRICING_DIR / "demand" / "power"
    if str(power_dir) not in sys.path:
        sys.path.append(str(power_dir))
    return _load_by_path(
        "balance_history_power_forecast", power_dir / "forecast.py"
    )


def _months(start: str, end: str) -> pd.PeriodIndex:
    return pd.period_range(start=start, end=end, freq="M")


# --------------------------------------------------------------------------
# Supply
# --------------------------------------------------------------------------


@lru_cache(maxsize=32)
def _release_as_of(release: str) -> date:
    """EIA's own modelling-completion date for a release."""
    return _supply_fetch().release_metadata(release)["as_of"]


def release_published_by(as_of: date) -> str:
    """The newest STEO release actually in the world on `as_of`.

    `current_release` names the release *after* the month it belongs to, and
    that release is published a week or two into the month. Using it for a
    backtest origin of the 1st hands the model a vintage nobody had -- which
    is the quiet kind of look-ahead, the kind that makes a backtest look
    better and tells you nothing.
    """
    fetch = _supply_fetch()
    for release in reversed(fetch.permian_vintages(as_of)):
        if _release_as_of(release) <= as_of:
            return release
    raise ValueError(
        f"no STEO release was published by {as_of}; the Permian breakout "
        f"starts at {fetch.FIRST_PERMIAN_RELEASE}"
    )


def supply_dry(months: pd.PeriodIndex, as_of: date) -> pd.Series:
    """Permian dry gas production, Bcf/d, as published on `as_of`.

    Trimmed at the release's own `last_historical_month`: past that point a
    STEO workbook is EIA's forecast, and a panel of "what happened" has no
    business carrying it.
    """
    fetch = _supply_fetch()
    release = release_published_by(as_of)
    meta = fetch.release_metadata(release)
    series = fetch.dry_series(release=release)
    series = series[series.index <= meta["last_historical_month"]]
    return series.reindex(months).rename("supply_dry")


# --------------------------------------------------------------------------
# Net storage
# --------------------------------------------------------------------------

FACILITY_HISTORY = PRICING_DIR / "net-storage" / "runs" / "history" / "facility_history.csv"


@lru_cache(maxsize=1)
def _facility_history() -> pd.DataFrame:
    frame = pd.read_csv(FACILITY_HISTORY)
    frame["published_at"] = pd.to_datetime(frame["published_at"], utc=True, errors="coerce")
    return frame


def net_storage(months: pd.PeriodIndex, as_of: date) -> pd.Series:
    """Monthly net injection, Bcf/d, signed positive into storage.

    `aggregate_inventory` reports a month-end *level* in Bcf, so the flow is
    its first difference spread over the days in the month. Positive is
    injection, which is the balance identity's convention: storage acting as
    demand.
    """
    benchmarks = _storage_benchmarks()
    frame = _facility_history()
    cutoff = pd.Timestamp(as_of, tz="UTC")
    frame = frame[frame["published_at"].notna() & (frame["published_at"] <= cutoff)]
    if frame.empty:
        raise ValueError(f"no facility history had been published by {as_of}")
    level_bcf = benchmarks.aggregate_inventory(frame, benchmarks.PERMIAN_TX)
    change = level_bcf.sort_index().diff()
    per_day = change / change.index.days_in_month
    return per_day.reindex(months).rename("net_storage")


# --------------------------------------------------------------------------
# R/C/I and field use
# --------------------------------------------------------------------------


#: How the component names field use in its own `history()` keys. R/C/I keep
#: their contract names; this one does not.
_FIELD_USE_KEY = "Field Use"


def _rci_parts(wanted: set[str], name: str) -> pd.Series:
    """Sum the component's `(component, state)` series whose component is wanted."""
    parts = _rci_history().history()
    available = {component for component, _ in parts}
    unknown = wanted - available
    if unknown:
        raise ValueError(
            f"the demand component published no series for "
            f"{', '.join(sorted(unknown))}; it published "
            f"{', '.join(sorted(available))}"
        )
    total: pd.Series | None = None
    for (component, _state), series in parts.items():
        if component not in wanted:
            continue
        on_periods = series.copy()
        on_periods.index = pd.PeriodIndex(on_periods.index, freq="M")
        total = on_periods if total is None else total.add(on_periods, fill_value=0.0)
    if total is None:
        raise ValueError(f"the demand component returned no series for {name}")
    return total.rename(name)


def rci(months: pd.PeriodIndex) -> pd.Series:
    """Residential + commercial + industrial, Bcf/d.

    Pipeline deliveries, which is what the balance identity means by local
    demand. Field use is NOT in here and is not demand at all -- it is
    burned before the gas is pipeline gas, so it comes off supply. See
    `field_use`.

    No `as_of`: this component is a transformation of the latest EIA
    vintage with no archive behind it, so every call sees today's revisions.
    `contaminated_inputs` says so.
    """
    parts = _rci_parts({"Residential", "Commercial", "Industrial"}, "rci")
    return parts.reindex(months).rename("rci")


def field_use(months: pd.PeriodIndex) -> pd.Series:
    """Lease fuel + plant fuel, Bcf/d, measured WET at the wellhead.

    Every input is a wellhead or plant measurement with no marketed-to-dry
    conversion anywhere: RRC disposition-code-1 lease fuel, RRC county gas
    production times `PLANT_FUEL_RATE`, and OCD Eddy+Lea produced gas times
    the borrowed Texas rates. So it is on the MARKETED basis, not the dry
    basis `supply_dry` is on, and `field_use_dry` is what the balance
    actually subtracts.

    It is reported because it is worth reading, not because it is demand.
    """
    parts = _rci_parts({_FIELD_USE_KEY}, "field_use")
    return parts.reindex(months).rename("field_use")


# --------------------------------------------------------------------------
# Power burn
# --------------------------------------------------------------------------


@lru_cache(maxsize=8)
def _power_replay(as_of: date) -> pd.Series:
    """Monthly Permian power burn, Bcf/d, replayed from observed load.

    Mirrors `forecast()`'s own conversion: the fitting history's mean load
    is the reference, `observed_burn_scale` anchors the conversion on
    EIA-923's measured burn, and New Mexico is added per calendar month.
    """
    power = _power_forecast()
    frame = power.history_for("archive", today=as_of)
    #: `history_for(today=)` does NOT truncate -- it returns rows through
    #: 2026-10 whatever date it is handed, and `today` only moves some
    #: internal cutoffs. So the truncation has to happen here, and it has
    #: to happen for BOTH consumers. It used to happen for the load series
    #: that gets averaged and NOT for the frame handed to
    #: `observed_burn_scale`, which reads `history.loc["2025"]` -- so a
    #: 2024-07 origin calibrated its conversion on load eleven months in
    #: its own future.
    frame = frame[frame.index.date <= as_of]
    load = frame["target"].dropna()
    if load.empty:
        raise ValueError(f"no Far West load had been observed by {as_of}")
    reference_load_mw = float(load.mean())

    #: And once the frame is honestly truncated, an origin before the
    #: calibration year has nothing to calibrate against. It falls back to
    #: the raw anchoring and SAYS SO, because silently reusing a scalar
    #: fitted on the future is the leak and silently dropping to raw is a
    #: different number under the same name.
    calibration_year = str(power.CALIBRATION_YEAR)
    available = calibration_year in frame.index.year.astype(str)
    if available:
        scale = power.observed_burn_scale(frame, reference_load_mw)
        calibration = "observed"
    else:
        scale = 1.0
        calibration = "raw"
    monthly = load.groupby(pd.PeriodIndex(load.index, freq="M")).mean()
    texas = pd.Series(
        [float(power.texas_burn_bcfd(mw, reference_load_mw, scale)) for mw in monthly],
        index=monthly.index,
    )
    new_mexico = pd.Series(
        [power.new_mexico_bcfd_for_month(p.month) for p in monthly.index],
        index=monthly.index,
    )
    series = (texas + new_mexico).rename("power_burn")
    series.attrs["calibration"] = calibration
    series.attrs["calibration_year_available"] = bool(available)
    series.attrs["calibrated_on"] = (
        f"{calibration_year} EIA-923" if available else "nothing -- raw anchoring"
    )
    series.attrs["burn_scale"] = float(scale)
    return series


def power_burn(months: pd.PeriodIndex, as_of: date) -> pd.Series:
    return _power_replay(as_of).reindex(months).rename("power_burn")


# --------------------------------------------------------------------------
# The panel
# --------------------------------------------------------------------------


def contaminated_inputs() -> list[str]:
    """Every input in this panel that a point-in-time claim cannot cover.

    Named rather than fixed. Each one is a measurement we do not have, and
    writing it down is the difference between a known limit and a quiet
    one.
    """
    power = _power_forecast()
    return [
        f"observed_burn_scale: one scalar fitted on CALIBRATION_YEAR="
        f"{power.CALIBRATION_YEAR} against EIA-923 and applied to every "
        f"period, so power_burn is in-sample everywhere it is available. "
        f"An as_of before that year has nothing to calibrate against and "
        f"falls back to the RAW anchoring, which is a different conversion "
        f"under the same column name -- the series' attrs say which was "
        f"used",
        "rci and field_use: a transformation of the latest EIA vintage, "
        "with no archive to replay, so every backtest origin sees today's "
        "revisions",
        f"supply_dry and field_use_dry: DRY_FACTOR="
        f"{_supply_fetch().DRY_FACTOR} is a fixed marketed-to-dry scalar, "
        f"not a per-month measurement, and pipeline_supply applies it to "
        f"both terms",
    ]


@lru_cache(maxsize=16)
def _monthly_balance_cached(start: str, end: str, as_of: date) -> pd.DataFrame:
    """Assemble once per (window, vintage).

    Four fetches, about fifty seconds, and every model in the project wants
    the same window. Without this the waha_price suite alone would pay for
    it nine times. Callers get a copy, so a caller mutating the frame cannot
    corrupt the next caller's.
    """
    months = _months(start, end)
    frame = pd.DataFrame(
        {
            "supply_dry": supply_dry(months, as_of),
            "net_storage": net_storage(months, as_of),
            "rci": rci(months),
            "field_use": field_use(months),
            "power_burn": power_burn(months, as_of),
        },
        index=months,
    )
    # Field use is burned before the gas is pipeline gas, so it comes off
    # SUPPLY, and it comes off the marketed basis it was measured on -- which
    # means the dry-basis deduction is `field_use x DRY_FACTOR`:
    #
    #     pipeline_supply = (marketed - field_use) x DRY_FACTOR
    #                     = supply_dry - field_use x DRY_FACTOR
    #
    # `balance.py` does the identical arithmetic on the forward components.
    frame["field_use_dry"] = frame["field_use"] * _supply_fetch().DRY_FACTOR
    frame["pipeline_supply"] = frame["supply_dry"] - frame["field_use_dry"]
    frame["local_demand"] = frame["rci"] + frame["power_burn"]
    frame.insert(0, "month", [str(p) for p in months])
    frame = frame.reset_index(drop=True)
    frame.attrs["provenance"] = dict(PROVENANCE)
    frame.attrs["as_of"] = as_of.isoformat()
    frame.attrs["steo_release"] = release_published_by(as_of)
    frame.attrs["contaminated_inputs"] = contaminated_inputs()
    return frame


def monthly_balance(
    start: str, end: str, *, as_of: date | None = None
) -> pd.DataFrame:
    """The observed monthly Permian balance over `start`..`end`, inclusive.

    Months are `"YYYY-MM"` strings, matching the contract's convention so
    this frame joins to component output without a cast. Every quantity is
    Bcf/d. `local_demand` is PIPELINE deliveries -- R/C/I plus power burn --
    which is what the balance identity means by it; it is derived, so it
    inherits power burn's provenance rather than claiming to be observed.

    The identity closes on `pipeline_supply`, not `supply_dry`:
    `pipeline_supply = local_demand + net_exports + net_storage`. Field use
    is lease and plant fuel burned before the gas reaches a pipeline, so it
    is deducted from supply rather than counted as demand, and because it is
    measured WET the deduction is the shrunk `field_use_dry`. `field_use`
    itself is carried beside it to be read, not to be summed into demand.
    """
    cached = _monthly_balance_cached(start, end, as_of or date.today())
    frame = cached.copy()
    frame.attrs = dict(cached.attrs)
    return frame
