"""Tests for the run-time EIA STEO archive fetcher.

The real archive workbook (~1MB) is never committed as a fixture. The main
geometry test builds a small synthetic workbook with openpyxl that mimics
the real layout (sparse year header in row 3, month abbreviations in row 4,
series id in column A). One additional test cross-checks against the real
workbook, but only runs if a copy has been cached locally; it is skipped in
a fresh checkout / CI where no such cache exists.
"""
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook

import fetch

_MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# A real cached copy may exist here from a prior manual `_download("jul25")`
# run (pricing/supply/.cache/ is git-ignored, so it is never committed).
_REAL_FIXTURE = Path(__file__).resolve().parent.parent / ".cache" / "jul25_base.xlsx"


def _build_workbook(sheet_name: str, series_id: str, description: str,
                     year: int, values: list[float]) -> Workbook:
    """A minimal workbook mimicking the real STEO archive table geometry:
    row 3 holds the year at the first column of a 12-column block, row 4
    holds 'Jan'..'Dec' across the data columns, and each series occupies
    one row with its id in column A, description in column B, and monthly
    values starting at column C.
    """
    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet(sheet_name)
    ws.cell(row=1, column=2, value="Table X.  Some STEO table")
    ws.cell(row=2, column=2,
            value="U.S. Energy Information Administration  |  Short-Term Energy Outlook")
    ws.cell(row=3, column=3, value=year)
    for i, abbr in enumerate(_MONTH_ABBR):
        ws.cell(row=4, column=3 + i, value=abbr)
    # An unrelated series row before the one under test, as in the real sheet.
    ws.cell(row=6, column=1, value="NGMPPUS")
    ws.cell(row=6, column=2, value="U.S. total marketed natural gas production")
    for i in range(12):
        ws.cell(row=6, column=3 + i, value=90.0 + i)
    ws.cell(row=7, column=1, value=series_id)
    ws.cell(row=7, column=2, value=description)
    for i, value in enumerate(values):
        ws.cell(row=7, column=3 + i, value=value)
    return wb


def test_current_release_name_follows_the_archive_convention():
    assert fetch.current_release(date(2026, 11, 13)) == "nov26"


def test_parses_a_cached_archive_workbook_to_bcfd(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "_CACHE_DIR", tmp_path)
    # Jan..Dec 2025, with June set to a plausible Permian marketed-gas value.
    values = [15.98, 13.07, 16.33, 17.23, 17.17, 27.33,
              17.69, 17.94, 18.05, 18.12, 18.20, 18.30]
    wb = _build_workbook("5atab", fetch.MARKETED_GAS, "Permian region", 2025, values)
    wb.save(tmp_path / "jul25_base.xlsx")

    s = fetch.steo_series(fetch.MARKETED_GAS, release="jul25")

    assert s.index.freqstr == "M"
    assert 20 < s.loc["2025-06"] < 40


def test_missing_series_raises_rather_than_returning_empty():
    workbook_without_5atab = Workbook()  # default single "Sheet", no 5atab
    with pytest.raises(ValueError, match="NGMPPM|layout|not found"):
        fetch._extract(workbook_without_5atab, fetch.MARKETED_GAS)


def test_missing_series_row_raises_even_when_sheet_is_present():
    wb = _build_workbook("5atab", "SOME_OTHER_SERIES", "Other", 2025, [1.0] * 12)
    with pytest.raises(ValueError, match="NGMPPM|layout|not found"):
        fetch._extract(wb, fetch.MARKETED_GAS)


@pytest.mark.skipif(
    not _REAL_FIXTURE.exists(),
    reason="real STEO workbook not cached locally; run "
           "fetch._download('jul25') once to populate pricing/supply/.cache/",
)
def test_real_archive_workbook_matches_known_value():
    s = fetch.steo_series(fetch.MARKETED_GAS, release="jul25")
    assert s.index.freqstr == "M"
    assert s.loc["2025-06"] == pytest.approx(27.330825, rel=1e-6)


# --- release_metadata ------------------------------------------------------

def _build_dates_workbook(forecast_month, as_of, beginning_year, beginning_month,
                           last_historical_month, omit=None):
    """A minimal workbook mimicking the real STEO 'Dates' sheet geometry:
    label in column A (with the real trailing dashes/spaces), value in
    column D, on rows 1/2/3/5/7 (rows 4 and 6 blank, as in the real sheet).
    `omit` drops one labelled row entirely, to simulate a changed layout.
    """
    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet("Dates")
    rows = {
        "forecast_month": (1, "Forecast Month -", forecast_month),
        "as_of": (2, "Modeling and analysis completion - ", as_of),
        "table_beginning_year": (3, "Table Beginning Year--- ", beginning_year),
        "table_beginning_month": (5, "Table Beginning Month--- ", beginning_month),
        "last_historical_month": (7, "Last Historical Month--- ", last_historical_month),
    }
    for key, (row, label, value) in rows.items():
        if key == omit:
            continue
        ws.cell(row=row, column=1, value=label)
        ws.cell(row=row, column=4, value=value)
    return wb


def test_release_metadata_reads_the_dates_sheet(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "_CACHE_DIR", tmp_path)
    wb = _build_dates_workbook(
        forecast_month="November 2026",
        as_of=datetime(2026, 11, 5),
        beginning_year=2022,
        beginning_month=202201,
        last_historical_month=202610,
    )
    wb.save(tmp_path / "nov26_base.xlsx")

    meta = fetch.release_metadata("nov26")

    assert meta["release"] == "nov26"
    assert meta["as_of"] == date(2026, 11, 5)
    assert meta["last_historical_month"] == pd.Period("2026-10", freq="M")
    assert meta["forecast_month"] == pd.Period("2026-11", freq="M")


def test_release_metadata_raises_on_missing_label(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "_CACHE_DIR", tmp_path)
    wb = _build_dates_workbook(
        forecast_month="August 2024",
        as_of=datetime(2024, 8, 6),
        beginning_year=2020,
        beginning_month=202001,
        last_historical_month=202407,
        omit="last_historical_month",
    )
    wb.save(tmp_path / "aug24_base.xlsx")

    with pytest.raises(ValueError, match="(?i)last historical month"):
        fetch.release_metadata("aug24")


def test_release_metadata_raises_when_dates_sheet_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "_CACHE_DIR", tmp_path)
    wb = Workbook()  # default single "Sheet", no "Dates" sheet at all
    wb.save(tmp_path / "sep24_base.xlsx")

    with pytest.raises(ValueError, match="(?i)dates"):
        fetch.release_metadata("sep24")


# --- permian_vintages --------------------------------------------------

def test_permian_vintages_starts_and_ends_correctly():
    vintages = fetch.permian_vintages(date(2026, 11, 13))
    assert vintages[0] == fetch.FIRST_PERMIAN_RELEASE == "jun24"
    assert vintages[-1] == fetch.current_release(date(2026, 11, 13)) == "nov26"


def test_permian_vintages_is_strictly_chronological_with_no_gaps():
    today = date(2026, 11, 13)
    vintages = fetch.permian_vintages(today)

    def month_index(release: str) -> int:
        abbr = release[:3].title()
        yy = int(release[3:])
        return (2000 + yy) * 12 + _MONTH_ABBR.index(abbr)

    indices = [month_index(r) for r in vintages]
    # Strictly increasing by exactly one month, i.e. no gaps and no repeats.
    assert indices == list(range(indices[0], indices[0] + len(indices)))
    assert len(set(vintages)) == len(vintages)


def test_permian_vintages_never_emits_a_release_before_the_first_permian_one():
    assert fetch.permian_vintages(date(2019, 1, 1)) == []
    assert fetch.permian_vintages(date(2024, 3, 1)) == []
    assert fetch.permian_vintages(date(2024, 6, 15)) == ["jun24"]
