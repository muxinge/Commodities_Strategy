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

One series is known to this module:

- ``MARKETED_GAS`` (``NGMPPM``): Permian marketed natural gas production,
  already reported in Bcf/d — do not re-convert it.
A changed upstream layout (missing sheet, missing header, missing series
row) raises ``ValueError`` rather than silently returning an empty/partial
series — an empty result is the dangerous failure mode here, since it would
flow downstream looking like a valid (if sparse) forecast input.
"""
from __future__ import annotations

import datetime as _dt
import functools
import time
import urllib.request
from datetime import date
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.workbook import Workbook

MARKETED_GAS = "NGMPPM"

#: Permian dry gas as a fraction of marketed. EIA, December 2025: dry 22.2
#: Bcf/d against marketed 29.1. The balance closes on DRY gas because that
#: is the physical quantity -- marketed still carries the NGLs that get
#: extracted before the gas enters a pipeline.
#:
#: STEO publishes dry gas only at the US level (118.04 / 130.02 = 0.908 in
#: nov26), and that national ratio is far too generous for the Permian: it
#: averages wet Permian gas with dry Appalachian gas, and applying it here
#: leaves 6.2 Bcf/d unexplained against measured pipeline receipts.
#:
#: CAVEAT, unresolved: EIA's 22.2 is "shale and tight formations within the
#: Permian Basin" while 29.1 is "the geographic Permian region" -- different
#: footprints, so this ratio may understate dry gas by excluding
#: conventional production. One constant, one edit to correct.
DRY_FACTOR = 0.763

# The first archive release whose workbook carries the Permian breakout
# (NGMPPM / COPRPM). Verified by scanning the archive: every release before
# this one has only NGMPPUS/NGMPPAK/NGMPPGLF, no Permian row.
FIRST_PERMIAN_RELEASE = "jun24"

# The sheet that carries each series' row in the STEO archive workbook.
_SERIES_SHEET = {
    MARKETED_GAS: "5atab",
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


def _release_to_month_index(release: str) -> int:
    """A monotonic integer (year*12 + month) for a ``mon_yy`` release name.

    Assumes the 21st century (``yy`` in 00..99 maps to 2000..2099), which
    covers every release this module deals with.
    """
    abbr = release[:3].title()
    month = _MONTH_NUMBER[abbr]
    year = 2000 + int(release[3:])
    return year * 12 + (month - 1)


def _month_index_to_release(month_index: int) -> str:
    year, month0 = divmod(month_index, 12)
    return f"{_MONTH_ABBR[month0].lower()}{year % 100:02d}"


def permian_vintages(today: date) -> list[str]:
    """Usable STEO releases that carry the Permian breakout, chronological.

    Runs from ``FIRST_PERMIAN_RELEASE`` ("jun24") through the release
    current as of ``today``, inclusive, with no gaps -- STEO is published
    monthly without skipping. Pure month arithmetic: no network access.

    Returns an empty list if ``today`` is before the first Permian release
    (the function never emits a release earlier than ``FIRST_PERMIAN_RELEASE``).
    """
    first_index = _release_to_month_index(FIRST_PERMIAN_RELEASE)
    current_index = _release_to_month_index(current_release(today))
    if current_index < first_index:
        return []
    return [_month_index_to_release(i) for i in range(first_index, current_index + 1)]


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


@functools.lru_cache(maxsize=40)
def _parse_workbook(path: Path, mtime: float) -> Workbook:
    """Parse one workbook, memoised on the file it actually read.

    The key is the resolved path AND its modification time, not the
    release name. Keying on the name alone is wrong twice over: a test
    that points _CACHE_DIR at a synthetic workbook would poison the entry
    for every later caller asking for the real one, and a re-downloaded
    current release would keep serving the stale parse.
    """
    return load_workbook(path, data_only=True)


def _workbook(release: str) -> Workbook:
    """The parsed workbook for one release.

    openpyxl costs ~1.6s per parse even when the file is already cached on
    disk, and a single forecast() loads about 30 vintages twice over --
    once for the series, once for the Dates sheet -- which was roughly 100
    seconds of re-parsing the same bytes.
    """
    path = _download(release)
    return _parse_workbook(path, path.stat().st_mtime)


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


_DATES_SHEET = "Dates"
_DATES_LABEL_COL = 1
_DATES_VALUE_COL = 4

# label (as it appears in the workbook, trailing dashes/spaces and all) for
# each metadata field, keyed by what `release_metadata` returns it as.
_DATES_LABELS = {
    "forecast_month": "Forecast Month -",
    "as_of": "Modeling and analysis completion - ",
    "table_beginning_year": "Table Beginning Year--- ",
    "table_beginning_month": "Table Beginning Month--- ",
    "last_historical_month": "Last Historical Month--- ",
}


def _normalize_dates_label(value: object) -> str:
    """Strip the trailing dashes/spaces the real 'Dates' sheet labels carry,
    so labels are matched by content rather than exact punctuation.
    """
    if not isinstance(value, str):
        return ""
    return value.strip().rstrip("-").strip()


def _parse_yyyymm(value: object, release: str, label: str) -> pd.Period:
    if not isinstance(value, int):
        raise ValueError(
            f"{release}: {label!r} value {value!r} is not an integer YYYYMM "
            "(layout may have changed)"
        )
    year, month = divmod(value, 100)
    return pd.Period(year=year, month=month, freq="M")


def _parse_month_name(value: object, release: str, label: str) -> pd.Period:
    if not isinstance(value, str):
        raise ValueError(
            f"{release}: {label!r} value {value!r} is not a month-name string "
            "(layout may have changed)"
        )
    try:
        parsed = _dt.datetime.strptime(value.strip(), "%B %Y")
    except ValueError as exc:
        raise ValueError(
            f"{release}: {label!r} value {value!r} could not be parsed as a "
            "'Month YYYY' string (layout may have changed)"
        ) from exc
    return pd.Period(parsed, freq="M")


def release_metadata(release: str) -> dict:
    """Read the 'Dates' sheet of ``release``'s archive workbook.

    Returns a dict with (at least):
      - ``release``: the release name passed in
      - ``as_of``: a ``date``, EIA's "Modeling and analysis completion" date
        -- the vintage's true as-of date
      - ``last_historical_month``: a monthly ``pd.Period``, the last month
        EIA treats as history in this vintage (months after it are EIA's
        forecast)
      - ``forecast_month``: a monthly ``pd.Period``, the release's own
        nominal month

    Raises ``ValueError`` -- naming the missing sheet or label -- rather
    than returning a partial dict with silent defaults, if the 'Dates'
    sheet or any of its expected labels is absent.
    """
    workbook = _workbook(release)

    if _DATES_SHEET not in workbook.sheetnames:
        raise ValueError(
            f"{release}: sheet {_DATES_SHEET!r} is missing from the workbook "
            "(layout may have changed)"
        )
    sheet = workbook[_DATES_SHEET]

    wanted = {key: _normalize_dates_label(label) for key, label in _DATES_LABELS.items()}
    found: dict[str, object] = {}
    for row in range(1, sheet.max_row + 1):
        label = _normalize_dates_label(sheet.cell(row=row, column=_DATES_LABEL_COL).value)
        if not label:
            continue
        for key, wanted_label in wanted.items():
            if key not in found and label == wanted_label:
                found[key] = sheet.cell(row=row, column=_DATES_VALUE_COL).value

    missing = [key for key in _DATES_LABELS if key not in found]
    if missing:
        missing_labels = [_DATES_LABELS[key] for key in missing]
        raise ValueError(
            f"{release}: 'Dates' sheet is missing label(s) {missing_labels} "
            "(layout may have changed)"
        )

    as_of_raw = found["as_of"]
    if not isinstance(as_of_raw, (_dt.date, _dt.datetime)):
        raise ValueError(
            f"{release}: 'Modeling and analysis completion' value "
            f"{as_of_raw!r} is not a date (layout may have changed)"
        )
    as_of = as_of_raw.date() if isinstance(as_of_raw, _dt.datetime) else as_of_raw

    return {
        "release": release,
        "as_of": as_of,
        "last_historical_month": _parse_yyyymm(
            found["last_historical_month"], release, "Last Historical Month"
        ),
        "forecast_month": _parse_month_name(
            found["forecast_month"], release, "Forecast Month"
        ),
        "table_beginning_year": found["table_beginning_year"],
        "table_beginning_month": _parse_yyyymm(
            found["table_beginning_month"], release, "Table Beginning Month"
        ),
    }


def steo_release(mon_yy: str) -> pd.DataFrame:
    """One archive release's known series, as series x month.

    Values are the series' own native STEO unit -- Bcf/d for
    ``MARKETED_GAS``. No unit conversion is applied here.
    """
    workbook = _workbook(mon_yy)
    series = {series_id: _extract(workbook, series_id) for series_id in _SERIES_SHEET}
    return pd.DataFrame(series).T


def steo_series(series_id: str, release: str | None = None) -> pd.Series:
    """One series from one release (the current release, by default).

    Returns a ``pd.Series`` with a monthly ``PeriodIndex``.
    """
    if release is None:
        release = current_release(date.today())
    return _extract(_workbook(release), series_id)


def dry_series(release: str | None = None) -> pd.Series:
    """Permian DRY gas production, Bcf/d, with a monthly ``PeriodIndex``.

    ``DRY_FACTOR`` times the marketed series. See that constant for why the
    factor is Permian-specific rather than STEO's US-level dry ratio.
    """
    return steo_series(MARKETED_GAS, release=release) * DRY_FACTOR
