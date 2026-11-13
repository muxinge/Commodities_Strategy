"""Monthly EIA state natural-gas series, fetched at run time without an API key.

EIA's Natural Gas Navigator publishes every state series as a plain
workbook at

    https://www.eia.gov/dnav/ng/hist_xls/{SERIES}m.xls

which needs no API key and no registration. Verified against the live
site: `N3045TX2m.xls` returns Texas deliveries to electric power from
2001-01 through 2026-08, and `N3010NM2m.xls` returns New Mexico
residential consumption from 1989-01. This matters because the project is
meant to run unattended on AWS or SMU's M3 cluster, where no EIA key is
set, and because an independent power-burn series is the only outside
check the bottom-up power model has.

The published workbooks are legacy BIFF `.xls`, so reading them needs
`xlrd` (already present in this environment). Workbooks are cached under a
git-ignored `.cache/`; a month-old file is fine because these series are
revised monthly, so the cache is keyed only by series and refreshed when
`max_age_days` says so.

Values arrive in MMcf per month and are returned in Bcf per month, or
Bcf/d via `monthly_bcf_per_day`.
"""
from __future__ import annotations

import time
import urllib.request
from pathlib import Path

import pandas as pd

RESIDENTIAL = "n3010"
COMMERCIAL = "n3020"
INDUSTRIAL = "n3035"
ELECTRIC_POWER = "n3045"

# The two Permian states. EIA's dnav names use the postal abbreviation.
STATES: tuple[str, ...] = ("TX", "NM")

DNAV_URL = "https://www.eia.gov/dnav/ng/hist_xls/{code}m.xls"
CACHE_DIR = Path(__file__).resolve().parent / ".cache"
_DEFAULT_MAX_AGE_SECONDS = 7 * 24 * 60 * 60


def series_code(sector: str, state: str) -> str:
    """The dnav series name for one sector in one state, e.g. "N3045TX2"."""
    state = state.upper()
    if state not in STATES:
        raise ValueError(
            f"unknown state {state!r}; known states are {', '.join(STATES)}"
        )
    return f"{sector.upper()}{state}2"


def _download(code: str, max_age_seconds: float) -> Path:
    """Return a local path to `code`'s workbook, fetching it when the cached
    copy is missing or older than `max_age_seconds`.
    """
    path = CACHE_DIR / f"{code}.xls"
    if path.exists() and time.time() - path.stat().st_mtime < max_age_seconds:
        return path

    with urllib.request.urlopen(DNAV_URL.format(code=code), timeout=60) as response:
        payload = response.read()

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def _read(path: Path, code: str) -> pd.Series:
    """Parse one dnav workbook into a monthly Series in Bcf.

    Raises ValueError rather than returning an empty or partial Series when
    the sheet is missing or its columns are not the expected Date + value
    pair: an empty series here would flow downstream looking like a real
    (if sparse) history.
    """
    frame = pd.read_excel(path, sheet_name="Data 1", skiprows=2)

    if len(frame.columns) < 2 or str(frame.columns[0]).strip() != "Date":
        raise ValueError(
            f"{code}: unexpected layout in sheet 'Data 1' -- expected a 'Date' "
            f"column then one value column, found {list(frame.columns)}"
        )

    values = pd.to_numeric(frame.iloc[:, 1], errors="coerce")
    dates = pd.to_datetime(frame.iloc[:, 0], errors="coerce")
    keep = values.notna() & dates.notna()
    if not keep.any():
        raise ValueError(
            f"{code}: sheet 'Data 1' parsed to no usable rows "
            f"(column {frame.columns[1]!r}); the layout may have changed"
        )

    series = pd.Series(
        values[keep].to_numpy() / 1000.0,                      # MMcf -> Bcf
        index=pd.PeriodIndex(dates[keep], freq="M"),
        name=code,
    ).sort_index()
    return series


def monthly_bcf(sector: str, state: str, max_age_days: int = 7) -> pd.Series:
    """One sector's monthly consumption for one state, in Bcf per month.

    Trailing months EIA has not yet published are absent, not zero.
    """
    code = series_code(sector, state)
    return _read(_download(code, max_age_days * 24 * 60 * 60), code)


def monthly_bcf_per_day(sector: str, state: str, max_age_days: int = 7) -> pd.Series:
    """`monthly_bcf`, divided by the days in each month, for the contract's
    Bcf/d convention."""
    series = monthly_bcf(sector, state, max_age_days)
    return series / series.index.days_in_month
