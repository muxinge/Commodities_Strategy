#!/usr/bin/env python3
"""Fetch ERCOT actual hourly load for the Far West and West weather zones
from ERCOT's keyless public "Native Load" archive -- no ERCOT_USERNAME /
ERCOT_PASSWORD / ERCOT_SUBSCRIPTION_KEY required.

The archive's listing page, https://www.ercot.com/gridinfo/load/load_hist,
is plain HTML (no JS) with absolute hrefs of the form
https://www.ercot.com/files/docs/<YYYY>/<MM>/<DD>/Native_Load_<year>.zip,
one per year from 2016 on (2015 and earlier use a different, unsupported
.xls layout). The href's own date segments are the file's *publish* date,
not the data year, and are not derivable from the year alone -- so
archive_urls() scrapes the page for them rather than constructing the URL.

Each zip holds exactly one workbook, Native_Load_<year>.xlsx, with an hour
column (named "HourEnding" in some years, "Hour Ending" -- with a space --
in others; both are handled) followed by hourly MW columns COAST, EAST,
FWEST, NORTH, NCENT, SOUTH, SCENT, WEST, ERCOT. FWEST is the Far West
weather zone, WEST is West -- the two this project's power-burn model uses.

The current year's file is overwritten by ERCOT in place as the year
progresses, so despite its (irrelevant) publish-date path segment it is
current only through the end of last month -- requesting a range whose
`end` runs past that point raises ValueError rather than silently
returning a short frame.

DST is encoded directly in each year's row set, not inferred: the
spring-forward day is simply missing its "03:00" hour-ending row (23 rows
that day); the fall-back day repeats one hour-ending, with the second
occurrence's row carrying a literal " DST" suffix (25 rows that day). Both
are handled by _parse_hour_ending / _parse_workbook below, which strip the
suffix and let the resulting *duplicate* timestamp stand -- it is correct,
not a bug, and daily_mwh still sums both readings into that day's total.

Downloaded workbooks are cached under CACHE_DIR (git-ignored): a past
year's cache is immutable and reused forever; the current year's cache is
gated by contract.require_fresh with a 7-day window (this archive is
updated roughly monthly, so a 1-day window would re-download a ~1MB file
on every run for no benefit) and re-fetched once stale.

hourly_load() and daily_mwh() return the same index name (`local_time`)
and column names (far_west_mw, west_mw, ercot_total_mw) that
ercot_client.hourly_load / ercot_client.daily_mwh do -- but the two are NOT
interchangeable. Measured over 2025, the two sources correlate 0.997 on the
ERCOT total and only 0.780 on Far West, the zone this model is about, with
an hourly difference whose standard deviation (299 MW) is about two thirds
of the series' own (419-469 MW). They publish different quantities. Fit and
backtest on one of them end to end; splicing them puts a regime break at
the join. See README.md.

This module trades ercot_client's up-to-the-day freshness and wind/solar
coverage for needing no credentials, at the cost of stopping at the end of
last month and covering load only (wind and solar are not available
keylessly at weather-zone granularity).
"""
from __future__ import annotations

import datetime as _dt
import functools
import io
import re
import sys
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import requests

# Make pricing/contract.py importable regardless of how this module is
# invoked -- resolve the path from our own location rather than relying on
# the caller's cwd or sys.path (same approach as ercot_client.py).
_PRICING_DIR = Path(__file__).resolve().parents[2]
if str(_PRICING_DIR) not in sys.path:
    sys.path.insert(0, str(_PRICING_DIR))

from contract import StaleInputError, require_fresh  # noqa: E402

ARCHIVE_INDEX = "https://www.ercot.com/gridinfo/load/load_hist"
CACHE_DIR = Path(__file__).resolve().parent / ".cache"

_CURRENT_YEAR_FRESHNESS_DAYS = 7

_ARCHIVE_HREF_RE = re.compile(
    r"https://www\.ercot\.com/files/docs/\d{4}/\d{2}/\d{2}/Native_Load_(\d{4})\.zip"
)

# Both spellings seen across years' workbooks.
_HOUR_COLUMN_NAMES = ("HourEnding", "Hour Ending")

# Workbook column -> this module's output column.
_ZONE_COLUMNS = {"FWEST": "far_west_mw", "WEST": "west_mw", "ERCOT": "ercot_total_mw"}


def _fetch_listing_html() -> str:
    resp = requests.get(ARCHIVE_INDEX, timeout=30)
    resp.raise_for_status()
    return resp.text


def archive_urls() -> dict[int, str]:
    """Scrape the ERCOT load-history listing page; {year: zip url} for
    every Native_Load_<year>.zip href found.

    Raises ValueError if the page has no such hrefs at all (its layout may
    have changed) -- never returns an empty dict silently.
    """
    html = _fetch_listing_html()
    urls: dict[int, str] = {}
    for match in _ARCHIVE_HREF_RE.finditer(html):
        urls[int(match.group(1))] = match.group(0)
    if not urls:
        raise ValueError(
            f"no Native_Load_<year>.zip hrefs found on {ARCHIVE_INDEX} "
            "(listing page layout may have changed)"
        )
    return urls


def _parse_hour_ending(value) -> pd.Timestamp:
    """Convert one raw hour-ending cell to a naive local wall-clock
    *start*-of-hour timestamp, matching ercot_client._index_by_local_hour's
    convention exactly: the moment the hour-ending label names, minus one
    hour -- so "24:00" (the hour-ending moment is midnight of the *next*
    day) lands on 23:00 of the *same* day, not midnight of the next.

    Most cells hold the documented "MM/DD/YYYY HH:MM[ DST]" string; the
    " DST" suffix (marking the second occurrence of a repeated fall-back
    hour) is stripped before parsing, leaving the row mapped to the same
    wall-clock hour as its non-DST twin -- which is what produces the
    intentional duplicate timestamp on the fall-back day.

    A handful of cells in the real archive (observed in the 2022 file) are
    instead stored as genuine Excel datetimes rather than text, because the
    source workbook is not perfectly uniform. Both representations name
    the same hour-ending moment, so both are handled by the same
    minus-one-hour step; only how that moment is first read out differs.
    """
    if isinstance(value, _dt.datetime):
        ending_moment = pd.Timestamp(value)
    else:
        raw = str(value).strip()
        if raw.endswith(" DST"):
            raw = raw[: -len(" DST")]
        date_part, hour_part = raw.split(" ")
        month, day, year = (int(part) for part in date_part.split("/"))
        hour = int(hour_part.split(":")[0])
        ending_moment = pd.Timestamp(year=year, month=month, day=day) + pd.Timedelta(hours=hour)
    return ending_moment - pd.Timedelta(hours=1)


def _parse_workbook(path: Path, year: int) -> pd.DataFrame:
    """Parse one Native_Load_<year>.xlsx into a DataFrame indexed by naive
    local timestamp (`local_time`) with columns far_west_mw, west_mw,
    ercot_total_mw.

    Raises ValueError -- naming the columns actually found -- if neither
    hour-column spelling is present, or if FWEST/WEST/ERCOT is missing.
    Never returns an empty or partial frame.
    """
    raw = pd.read_excel(path, sheet_name=0)
    columns = list(raw.columns)

    hour_col = next((name for name in _HOUR_COLUMN_NAMES if name in columns), None)
    if hour_col is None:
        raise ValueError(
            f"Native_Load_{year}.xlsx has neither 'HourEnding' nor "
            f"'Hour Ending' as a column; found columns: {columns}"
        )

    missing = [zone for zone in _ZONE_COLUMNS if zone not in columns]
    if missing:
        raise ValueError(
            f"Native_Load_{year}.xlsx is missing required column(s) "
            f"{missing}; found columns: {columns}"
        )

    local_time = pd.DatetimeIndex(
        [_parse_hour_ending(value) for value in raw[hour_col]], name="local_time"
    )
    out = pd.DataFrame(
        {
            out_col: raw[zone_col].astype(float).values
            for zone_col, out_col in _ZONE_COLUMNS.items()
        },
        index=local_time,
    )
    return out.sort_index(kind="stable")


def _cache_path(year: int) -> Path:
    return CACHE_DIR / f"native_load_{year}.xlsx"


def _download_zip_xlsx(url: str, year: int) -> bytes:
    """Download `url` and return the bytes of the single .xlsx member
    inside it.

    Raises ValueError if the zip does not hold exactly one .xlsx member
    (the documented layout), naming what it found.
    """
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        xlsx_names = [name for name in zf.namelist() if name.lower().endswith(".xlsx")]
        if len(xlsx_names) != 1:
            raise ValueError(
                f"expected exactly one .xlsx member inside Native_Load_{year}.zip, "
                f"found: {zf.namelist()!r}"
            )
        return zf.read(xlsx_names[0])


def _ensure_cached_workbook(year: int, today: date) -> Path:
    """Return a local path to `year`'s workbook, downloading it if needed.

    A historical year (year < today.year) is immutable: any existing cache
    is reused regardless of age. The current year's cache is gated by
    contract.require_fresh with a 7-day freshness window; once stale, it is
    re-downloaded.
    """
    path = _cache_path(year)

    if path.exists():
        use_cache = True
        if year == today.year:
            cached_on = date.fromtimestamp(path.stat().st_mtime)
            try:
                require_fresh(
                    f"ERCOT native load cache ({year})",
                    cached_on,
                    _CURRENT_YEAR_FRESHNESS_DAYS,
                    today,
                )
            except StaleInputError:
                use_cache = False
        if use_cache:
            return path

    urls = archive_urls()
    url = urls.get(year)
    if url is None:
        available = sorted(urls)
        raise ValueError(
            f"no Native_Load_{year}.zip found on {ARCHIVE_INDEX}; "
            f"available years: {available}"
        )

    payload = _download_zip_xlsx(url, year)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


@functools.lru_cache(maxsize=16)
def _parse_workbook_cached(path: Path, year: int, mtime: float) -> pd.DataFrame:
    """Parse one archive workbook, memoised on the file it actually read.

    Keyed on the resolved path and its modification time, not on the year:
    keying on the year alone lets a test that points CACHE_DIR at a
    synthetic workbook poison the entry every later caller reads, and would
    keep serving a stale parse after the current year's file is refreshed.
    """
    return _parse_workbook(path, year)


def _year_frame(year: int, today: date | None = None) -> pd.DataFrame:
    today = today or date.today()
    path = _ensure_cached_workbook(year, today)
    return _parse_workbook_cached(path, year, path.stat().st_mtime)


def hourly_load(start: date, end: date, *, today: date | None = None) -> pd.DataFrame:
    """Hourly MW by weather zone for [start, end], inclusive.

    Returns a DataFrame indexed by naive local wall-clock timestamp
    (`local_time`) with columns far_west_mw, west_mw, ercot_total_mw -- the
    same index name and column names ercot_client.hourly_load produces.

    Raises ValueError if `end` runs past the last timestamp any fetched
    year's file actually contains (the current year's file stops at the
    end of last month, regardless of its publish-date path segment), or if
    a requested year has no entry on the listing page at all.
    """
    today = today or date.today()
    frames = [_year_frame(year, today) for year in range(start.year, end.year + 1)]
    combined = pd.concat(frames).sort_index(kind="stable")

    last_available = combined.index.max()
    if end > last_available.date():
        raise ValueError(
            f"requested end {end.isoformat()} is beyond the archive's coverage: "
            f"last available timestamp is {last_available.isoformat()}"
        )

    mask = (combined.index.date >= start) & (combined.index.date <= end)
    return combined.loc[mask]


def daily_mwh(hourly: pd.Series) -> pd.Series:
    """Sum hourly MW readings (indexed by local naive timestamp, as
    produced by hourly_load) into local-calendar-day MWh totals.

    Grouping by calendar date naturally sums however many hourly readings
    each local day actually has -- 23 on the spring-forward day, 25 on the
    fall-back day (including its intentionally-duplicated timestamp) --
    rather than assuming every day has 24, exactly like
    ercot_client.daily_mwh.
    """
    index = pd.DatetimeIndex(hourly.index)
    return hourly.groupby(index.date).sum()
