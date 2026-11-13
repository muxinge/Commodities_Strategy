#!/usr/bin/env python3
"""Daily mean temperature for Midland, TX (Permian), fetched keylessly from
Open-Meteo's historical-weather archive API (ERA5 reanalysis) -- no API key,
registration or environment variable required.

This exists so forecast.py does not have to import across components: a
daily weather fetcher already exists at
pricing/demand/res&comm+industrial/model/permian/sources/weather.py, but
importing it would make this component depend on a sibling's module (and,
if read directly instead, on a sibling's cached data file) -- not
independently runnable. The approach (Open-Meteo's /v1/archive endpoint,
Midland's coordinates, daily temperature_2m_mean) is the same; the code is
local to this component on purpose.

ercot_client.download_weather already confirms the same endpoint needs no
credentials (it is the legacy hourly dbt/dpt fetcher kept there for
regenerating data/midland_weather_2025.csv); this module instead fetches
daily means directly -- Open-Meteo's `daily` parameter aggregates
server-side, so no hourly download/resample round-trip is needed.

Downloaded rows are cached under CACHE_DIR (git-ignored) as one running
CSV, topped up rather than re-fetched whenever a requested range extends
past what is already cached.
"""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

_POWER_DIR = Path(__file__).resolve().parent
if str(_POWER_DIR) not in sys.path:
    sys.path.insert(0, str(_POWER_DIR))

# Midland International Airport -- the same point ercot_client.py's legacy
# download_weather() and the sibling res&comm+industrial model use.
MIDLAND_LAT, MIDLAND_LON = 31.94, -102.20

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
CACHE_DIR = _POWER_DIR / ".cache"
CACHE_PATH = CACHE_DIR / "midland_daily_temp_f.csv"

# ERA5 reanalysis is not available right up to the present; requesting a
# window that runs past this lag comes back short rather than erroring, so
# callers' `end` is clipped to `today - LAG_DAYS` before any request is made.
LAG_DAYS = 5


class WeatherFetchError(Exception):
    """Raised when Open-Meteo's archive responds with no usable daily rows."""


def _download(start: date, end: date) -> pd.Series:
    """One Open-Meteo archive call for [start, end], inclusive.

    Raises WeatherFetchError -- naming the requested range -- if the
    response carries no daily rows at all, instead of returning an empty
    Series that would look like a (if sparse) valid result downstream.
    """
    resp = requests.get(
        ARCHIVE_URL,
        params={
            "latitude": MIDLAND_LAT,
            "longitude": MIDLAND_LON,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "daily": "temperature_2m_mean",
            "temperature_unit": "fahrenheit",
            "timezone": "America/Chicago",
        },
        timeout=60,
    )
    resp.raise_for_status()
    daily = resp.json().get("daily", {})
    times = daily.get("time") or []
    if not times:
        raise WeatherFetchError(
            f"Open-Meteo archive returned no daily rows for {start}..{end}"
        )
    return pd.Series(
        daily["temperature_2m_mean"],
        index=pd.DatetimeIndex(times, name="date"),
        name="temp_f",
    ).sort_index()


def _read_cache() -> pd.Series | None:
    if not CACHE_PATH.exists():
        return None
    frame = pd.read_csv(CACHE_PATH, index_col="date", parse_dates=["date"])
    return frame["temp_f"]


def _write_cache(series: pd.Series) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    series.sort_index().to_csv(CACHE_PATH, index_label="date")


def daily_temperature_f(start: date, end: date, *, today: date | None = None) -> pd.Series:
    """Daily mean temperature (Fahrenheit) at Midland for [start, end],
    inclusive, indexed by a naive daily DatetimeIndex.

    Served from CACHE_PATH when it already covers the request; otherwise
    the missing part of the range is fetched and merged in. `end` is
    clipped to `today - LAG_DAYS` to stay inside what ERA5 reanalysis
    actually has published; requesting a range that is entirely beyond
    that lag raises ValueError rather than silently returning nothing.
    """
    today = today or date.today()
    safe_end = min(end, today - timedelta(days=LAG_DAYS))
    if safe_end < start:
        raise ValueError(
            f"requested range {start}..{end} is entirely beyond Open-Meteo's "
            f"archive lag ({LAG_DAYS} days behind {today})"
        )

    cached = _read_cache()
    need_fetch = (
        cached is None
        or cached.index.min().date() > start
        or cached.index.max().date() < safe_end
    )
    if need_fetch:
        fetch_start = start if cached is None else min(start, cached.index.min().date())
        fetch_end = safe_end if cached is None else max(safe_end, cached.index.max().date())
        fetched = _download(fetch_start, fetch_end)
        combined = fetched if cached is None else pd.concat([cached, fetched])
        combined = combined[~combined.index.duplicated(keep="last")].sort_index()
        _write_cache(combined)
        cached = combined

    mask = (cached.index.date >= start) & (cached.index.date <= safe_end)
    result = cached.loc[mask]
    if result.empty:
        raise ValueError(f"no cached/fetched temperature rows for {start}..{safe_end}")
    return result
