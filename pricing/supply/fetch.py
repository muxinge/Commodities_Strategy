"""Fetch EIA Short-Term Energy Outlook (STEO) archive data at run time.

No API key is needed. The source is the published archive workbook:

    https://www.eia.gov/outlooks/steo/archives/{mon}{yy}_base.xlsx

e.g. ``nov26_base.xlsx`` for the November 2026 release. This resolves for
the current release, every past monthly vintage, and back to ``jan19``.

Downloaded workbooks are cached under ``pricing/supply/.cache/`` (git
ignored): past releases are immutable once published, so re-downloading
them is pure waste. The *current* release is re-fetched if the cached copy
is more than a day old, since STEO revises its own in-progress release
during the month.

Two series are known to this module:

- ``MARKETED_GAS`` (``NGMPPM``): Permian marketed natural gas production,
  already reported in Bcf/d — do not re-convert it.
- ``CRUDE`` (``COPRPM``): Permian crude oil production, reported in million
  barrels/day (its own native STEO unit, not Bcf/d).

A changed upstream layout (missing sheet, missing header, missing series
row) raises ``ValueError`` rather than silently returning an empty/partial
series — an empty result is the dangerous failure mode here, since it would
flow downstream looking like a valid (if sparse) forecast input.
"""
from __future__ import annotations

import time
import urllib.request
from datetime import date
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.workbook import Workbook

MARKETED_GAS = "NGMPPM"
CRUDE = "COPRPM"

# The sheet that carries each series' row in the STEO archive workbook.
_SERIES_SHEET = {
    MARKETED_GAS: "5atab",
    CRUDE: "4atab",
}

_ARCHIVE_URL = "https://www.eia.gov/outlooks/steo/archives/{release}_base.xlsx"
_CACHE_DIR = Path(__file__).resolve().parent / ".cache"
_CURRENT_RELEASE_MAX_AGE_SECONDS = 24 * 60 * 60

_MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_MONTH_NUMBER = {abbr: i + 1 for i, abbr in enumerate(_MONTH_ABBR)}


def current_release(today: date) -> str:
    """The archive release name for the month containing ``today``.

    e.g. ``current_release(date(2026, 11, 13)) == "nov26"``.
    """
    return f"{_MONTH_ABBR[today.month - 1].lower()}{today.year % 100:02d}"


def _cache_path(release: str) -> Path:
    return _CACHE_DIR / f"{release}_base.xlsx"


def _download(release: str) -> Path:
    """Return a local path to ``release``'s workbook, fetching it if needed.

    Past releases are immutable: once cached, they are reused forever. The
    current release's cache is honoured for up to a day, after which it is
    re-fetched to pick up any in-month STEO revision.
    """
    path = _cache_path(release)
    if path.exists():
        is_current_release = release == current_release(date.today())
        if not is_current_release:
            return path
        age_seconds = time.time() - path.stat().st_mtime
        if age_seconds < _CURRENT_RELEASE_MAX_AGE_SECONDS:
            return path

    url = _ARCHIVE_URL.format(release=release)
    with urllib.request.urlopen(url, timeout=60) as response:
        payload = response.read()

    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def _month_columns(sheet, series_id: str, sheet_name: str) -> dict[int, "pd.Period"]:
    """Map each data column on ``sheet`` to the month Period it represents.

    Geometry is read from the workbook itself rather than assumed: row 3
    carries a year in the first column of each year's 12-column block (and
    is blank elsewhere), and row 4 carries 'Jan'..'Dec' across every data
    column. A relabelled or reordered header raises instead of silently
    mis-mapping values to the wrong month.
    """
    year_by_col = {
        col: sheet.cell(row=3, column=col).value
        for col in range(1, sheet.max_column + 1)
        if isinstance(sheet.cell(row=3, column=col).value, int)
    }
    if not year_by_col:
        raise ValueError(
            f"{series_id} not found: no year header in sheet {sheet_name!r} "
            "row 3 (layout may have changed)"
        )

    starts = sorted(year_by_col)
    periods_by_col: dict[int, pd.Period] = {}
    for i, start_col in enumerate(starts):
        year = year_by_col[start_col]
        end_col = starts[i + 1] - 1 if i + 1 < len(starts) else sheet.max_column
        for col in range(start_col, end_col + 1):
            label = sheet.cell(row=4, column=col).value
            month = _MONTH_NUMBER.get(label)
            if month is not None:
                periods_by_col[col] = pd.Period(year=year, month=month, freq="M")

    if not periods_by_col:
        raise ValueError(
            f"{series_id} not found: no month columns in sheet {sheet_name!r} "
            "row 4 (layout may have changed)"
        )
    return periods_by_col


def _extract(workbook: Workbook, series_id: str) -> pd.Series:
    """Pull one series' monthly values out of an STEO archive workbook.

    Raises ``ValueError`` -- rather than returning an empty or partial
    Series -- if the workbook's layout does not match what is expected: a
    missing sheet, a missing year/month header, or a missing series row.
    """
    sheet_name = _SERIES_SHEET.get(series_id)
    if sheet_name is None:
        raise ValueError(f"No known STEO sheet for series {series_id!r}")

    if sheet_name not in workbook.sheetnames:
        raise ValueError(
            f"{series_id} not found: sheet {sheet_name!r} is missing from "
            "the workbook (layout may have changed)"
        )
    sheet = workbook[sheet_name]

    periods_by_col = _month_columns(sheet, series_id, sheet_name)

    series_row = None
    for row in range(1, sheet.max_row + 1):
        if sheet.cell(row=row, column=1).value == series_id:
            series_row = row
            break
    if series_row is None:
        raise ValueError(
            f"{series_id} not found in sheet {sheet_name!r} "
            "(layout may have changed)"
        )

    data = {
        period: sheet.cell(row=series_row, column=col).value
        for col, period in periods_by_col.items()
    }
    data = {period: value for period, value in data.items() if value is not None}
    if not data:
        raise ValueError(
            f"{series_id} found in sheet {sheet_name!r} but its row holds "
            "no values (layout may have changed)"
        )

    series = pd.Series(data).sort_index()
    series.index = pd.PeriodIndex(series.index, freq="M")
    series.name = series_id
    return series


def steo_release(mon_yy: str) -> pd.DataFrame:
    """One archive release's known series, as series x month.

    Values are each series' own native STEO unit (Bcf/d for
    ``MARKETED_GAS``; million barrels/day for ``CRUDE``) -- no unit
    conversion is applied here.
    """
    path = _download(mon_yy)
    workbook = load_workbook(path, data_only=True)
    series = {series_id: _extract(workbook, series_id) for series_id in _SERIES_SHEET}
    return pd.DataFrame(series).T


def steo_series(series_id: str, release: str | None = None) -> pd.Series:
    """One series from one release (the current release, by default).

    Returns a ``pd.Series`` with a monthly ``PeriodIndex``.
    """
    if release is None:
        release = current_release(date.today())
    path = _download(release)
    workbook = load_workbook(path, data_only=True)
    return _extract(workbook, series_id)
