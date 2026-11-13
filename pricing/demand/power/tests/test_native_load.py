"""Tests for native_load.py: the keyless ERCOT Native Load archive client.

Covers, network-free (fixtures built with openpyxl, CACHE_DIR monkeypatched,
exactly like test_fetch.py and test_ercot_client.py already do):

- archive_urls() scrapes {year: url} out of the listing page's HTML, which
  it must do because the href's own date segments are the file's *publish*
  date, not derivable from the data year.
- the hour-ending -> wall-clock-start conversion, matching
  ercot_client._index_by_local_hour's convention exactly: "24:00" maps to
  23:00 of the *same* day, not midnight of the next.
- DST is encoded in the row set itself, not inferred: a spring-forward day
  yields 23 hourly readings, an ordinary day 24, a fall-back day 25 (with
  the repeated hour's second row carrying a " DST" suffix that must be
  stripped, not dropped or de-duplicated).
- both hour-column spellings ("HourEnding", "Hour Ending") parse identically.
- a workbook missing a required column raises ValueError naming what was
  found, instead of silently parsing to an empty/partial frame.
- a requested year absent from the listing page raises ValueError naming
  the year and the years that are available.
- an `end` beyond the archive's actual coverage raises ValueError naming
  the last available timestamp, instead of silently returning a short frame.
- caching: a past year's cache is reused forever; the current year's cache
  is honoured for 7 days and re-fetched once older.

No live ERCOT network call is made by any test in this file.
"""
from __future__ import annotations

import os
import time
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook

import native_load
from native_load import archive_urls, daily_mwh, hourly_load

# ---------------------------------------------------------------------------
# archive_urls(): scrape a saved snippet of the real listing page's HTML.
# ---------------------------------------------------------------------------

LISTING_HTML_FIXTURE = """
<html><body>
<div class="content">
<ul>
<li><a href="https://www.ercot.com/files/docs/2020/01/09/Native_Load_2019.zip">2019</a></li>
<li><a href="https://www.ercot.com/files/docs/2025/02/11/Native_Load_2025.zip">2025</a></li>
<li><a href="https://www.ercot.com/files/docs/2026/02/10/Native_Load_2026.zip">2026</a></li>
<li><a href="https://www.ercot.com/files/docs/2016/01/08/native_Load_2015.xls">2015 (out of scope)</a></li>
</ul>
</div>
</body></html>
"""


def test_archive_urls_parses_listing_page_into_year_to_url_dict(monkeypatch):
    monkeypatch.setattr(native_load, "_fetch_listing_html", lambda: LISTING_HTML_FIXTURE)
    urls = archive_urls()
    assert urls == {
        2019: "https://www.ercot.com/files/docs/2020/01/09/Native_Load_2019.zip",
        2025: "https://www.ercot.com/files/docs/2025/02/11/Native_Load_2025.zip",
        2026: "https://www.ercot.com/files/docs/2026/02/10/Native_Load_2026.zip",
    }


# ---------------------------------------------------------------------------
# Fixture builders: synthetic workbooks mimicking the real column layout
# (hour column, then COAST, EAST, FWEST, NORTH, NCENT, SOUTH, SCENT, WEST,
# ERCOT), saved directly to a CACHE_DIR path so no network/zip is involved.
# ---------------------------------------------------------------------------

FAR_WEST_MW = 1000.0
WEST_MW = 2000.0
ERCOT_MW = 3000.0


def _hour_rows(date_str: str, hour_labels: list[str]) -> list[list]:
    return [
        [label, 0, 0, FAR_WEST_MW, 0, 0, 0, 0, WEST_MW, ERCOT_MW]
        for label in hour_labels
    ]


def _write_workbook(path: Path, hour_col: str, rows: list[list]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.append([hour_col, "COAST", "EAST", "FWEST", "NORTH", "NCENT", "SOUTH", "SCENT", "WEST", "ERCOT"])
    for row in rows:
        ws.append(row)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def _ordinary_day_labels(date_str: str) -> list[str]:
    return [f"{date_str} {h:02d}:00" for h in range(1, 25)]


def _spring_forward_day_labels(date_str: str) -> list[str]:
    # 03/10/2019: hour "03:00" is simply absent -> 23 rows.
    return [f"{date_str} {h:02d}:00" for h in range(1, 25) if h != 3]


def _fall_back_day_labels(date_str: str) -> list[str]:
    # 11/03/2019: hour "02:00" repeats, the second carrying " DST" -> 25 rows.
    labels = [f"{date_str} {h:02d}:00" for h in range(1, 3)]
    labels.append(f"{date_str} 02:00 DST")
    labels.extend(f"{date_str} {h:02d}:00" for h in range(3, 25))
    return labels


def _build_2019_fixture(path: Path, hour_col: str = "HourEnding") -> None:
    rows = (
        _hour_rows("03/10/2019", _spring_forward_day_labels("03/10/2019"))
        + _hour_rows("06/15/2019", _ordinary_day_labels("06/15/2019"))
        + _hour_rows("11/03/2019", _fall_back_day_labels("11/03/2019"))
    )
    _write_workbook(path, hour_col, rows)


# ---------------------------------------------------------------------------
# DST handling and the "24:00" -> same-day 23:00 convention.
# ---------------------------------------------------------------------------


def test_spring_forward_day_yields_23_hourly_readings(tmp_path, monkeypatch):
    monkeypatch.setattr(native_load, "CACHE_DIR", tmp_path)
    _build_2019_fixture(tmp_path / "native_load_2019.xlsx")

    frame = hourly_load(date(2019, 1, 1), date(2019, 11, 3), today=date(2026, 11, 13))
    day = frame.loc["2019-03-10"]
    assert len(day) == 23

    totals = daily_mwh(frame["far_west_mw"])
    assert totals.loc[date(2019, 3, 10)] == pytest.approx(23 * FAR_WEST_MW)


def test_fall_back_day_yields_25_hourly_readings(tmp_path, monkeypatch):
    monkeypatch.setattr(native_load, "CACHE_DIR", tmp_path)
    _build_2019_fixture(tmp_path / "native_load_2019.xlsx")

    frame = hourly_load(date(2019, 1, 1), date(2019, 11, 3), today=date(2026, 11, 13))
    day = frame.loc["2019-11-03"]
    assert len(day) == 25

    totals = daily_mwh(frame["far_west_mw"])
    assert totals.loc[date(2019, 11, 3)] == pytest.approx(25 * FAR_WEST_MW)


def test_ordinary_day_yields_24_hourly_readings(tmp_path, monkeypatch):
    monkeypatch.setattr(native_load, "CACHE_DIR", tmp_path)
    _build_2019_fixture(tmp_path / "native_load_2019.xlsx")

    frame = hourly_load(date(2019, 1, 1), date(2019, 11, 3), today=date(2026, 11, 13))
    day = frame.loc["2019-06-15"]
    assert len(day) == 24

    totals = daily_mwh(frame["far_west_mw"])
    assert totals.loc[date(2019, 6, 15)] == pytest.approx(24 * FAR_WEST_MW)


def test_hour_ending_24_maps_to_23_00_same_day_not_next_day_midnight(tmp_path, monkeypatch):
    monkeypatch.setattr(native_load, "CACHE_DIR", tmp_path)
    rows = _hour_rows("01/01/2019", ["01/01/2019 23:00", "01/01/2019 24:00"])
    _write_workbook(tmp_path / "native_load_2019.xlsx", "HourEnding", rows)

    frame = hourly_load(date(2019, 1, 1), date(2019, 1, 1), today=date(2026, 11, 13))

    assert list(frame.index) == [
        pd.Timestamp("2019-01-01 22:00:00"),
        pd.Timestamp("2019-01-01 23:00:00"),
    ]
    assert pd.Timestamp("2019-01-02 00:00:00") not in frame.index


def test_hour_ending_cell_stored_as_real_datetime_parses_like_its_string_twin(
    tmp_path, monkeypatch
):
    # The real archive is not perfectly uniform: at least one cell (seen in
    # the 2022 workbook) holds a genuine Excel datetime instead of the
    # documented "MM/DD/YYYY HH:MM" text. Both must resolve to the same
    # wall-clock start.
    import datetime as dt

    monkeypatch.setattr(native_load, "CACHE_DIR", tmp_path)
    wb = Workbook()
    ws = wb.active
    ws.append(["HourEnding", "COAST", "EAST", "FWEST", "NORTH", "NCENT", "SOUTH", "SCENT", "WEST", "ERCOT"])
    ws.append([dt.datetime(2019, 12, 1, 1, 0), 0, 0, FAR_WEST_MW, 0, 0, 0, 0, WEST_MW, ERCOT_MW])
    wb.save(tmp_path / "native_load_2019.xlsx")

    frame = hourly_load(date(2019, 12, 1), date(2019, 12, 1), today=date(2026, 11, 13))

    assert list(frame.index) == [pd.Timestamp("2019-12-01 00:00:00")]


# ---------------------------------------------------------------------------
# Both hour-column spellings parse identically.
# ---------------------------------------------------------------------------


def test_hour_ending_with_space_parses_identically_to_hourending(tmp_path, monkeypatch):
    monkeypatch.setattr(native_load, "CACHE_DIR", tmp_path)
    _build_2019_fixture(tmp_path / "native_load_2019.xlsx", hour_col="HourEnding")
    frame_no_space = hourly_load(date(2019, 1, 1), date(2019, 11, 3), today=date(2026, 11, 13))

    monkeypatch.setattr(native_load, "CACHE_DIR", tmp_path / "other")
    _build_2019_fixture((tmp_path / "other") / "native_load_2019.xlsx", hour_col="Hour Ending")
    frame_with_space = hourly_load(date(2019, 1, 1), date(2019, 11, 3), today=date(2026, 11, 13))

    pd.testing.assert_frame_equal(frame_no_space, frame_with_space)


# ---------------------------------------------------------------------------
# A changed upstream layout raises, naming what was found.
# ---------------------------------------------------------------------------


def test_missing_fwest_column_raises_naming_columns_found(tmp_path, monkeypatch):
    monkeypatch.setattr(native_load, "CACHE_DIR", tmp_path)
    wb = Workbook()
    ws = wb.active
    ws.append(["HourEnding", "COAST", "EAST", "NORTH", "NCENT", "SOUTH", "SCENT", "WEST", "ERCOT"])
    ws.append(["01/01/2019 01:00", 0, 0, 0, 0, 0, 0, 2000.0, 3000.0])
    (tmp_path).mkdir(parents=True, exist_ok=True)
    wb.save(tmp_path / "native_load_2019.xlsx")

    with pytest.raises(ValueError, match="FWEST"):
        hourly_load(date(2019, 1, 1), date(2019, 1, 1), today=date(2026, 11, 13))


def test_missing_hour_column_raises_naming_columns_found(tmp_path, monkeypatch):
    monkeypatch.setattr(native_load, "CACHE_DIR", tmp_path)
    wb = Workbook()
    ws = wb.active
    ws.append(["SomeOtherColumn", "COAST", "EAST", "FWEST", "NORTH", "NCENT", "SOUTH", "SCENT", "WEST", "ERCOT"])
    ws.append(["01/01/2019 01:00", 0, 0, 1000.0, 0, 0, 0, 0, 2000.0, 3000.0])
    wb.save(tmp_path / "native_load_2019.xlsx")

    with pytest.raises(ValueError, match="HourEnding|Hour Ending"):
        hourly_load(date(2019, 1, 1), date(2019, 1, 1), today=date(2026, 11, 13))


# ---------------------------------------------------------------------------
# A requested year absent from the listing page raises, naming the years
# that are available.
# ---------------------------------------------------------------------------


def test_requested_year_absent_from_listing_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(native_load, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(native_load, "_fetch_listing_html", lambda: LISTING_HTML_FIXTURE)

    with pytest.raises(ValueError, match="2030"):
        hourly_load(date(2030, 1, 1), date(2030, 1, 2), today=date(2026, 11, 13))


# ---------------------------------------------------------------------------
# A requested end beyond the archive's actual coverage raises, naming the
# last available timestamp -- never silently returns a short frame.
# ---------------------------------------------------------------------------


def test_end_past_archive_coverage_raises_naming_last_available_timestamp(tmp_path, monkeypatch):
    monkeypatch.setattr(native_load, "CACHE_DIR", tmp_path)
    today = date(2026, 11, 13)
    rows = _hour_rows("10/31/2026", _ordinary_day_labels("10/31/2026"))
    _write_workbook(tmp_path / "native_load_2026.xlsx", "Hour Ending", rows)
    # The cache file's mtime is "now" (today, per the system clock), so it
    # is fresh and no network/listing call is needed for this test.

    with pytest.raises(ValueError, match="2026-10-31"):
        hourly_load(date(2026, 10, 1), date(2026, 11, 13), today=today)


# ---------------------------------------------------------------------------
# Caching: past years are immutable (reused regardless of age); the current
# year is re-fetched once its cache is older than the 7-day window.
# ---------------------------------------------------------------------------


def _fake_year_bytes(year: int) -> bytes:
    import io

    wb = Workbook()
    ws = wb.active
    ws.append(["HourEnding", "COAST", "EAST", "FWEST", "NORTH", "NCENT", "SOUTH", "SCENT", "WEST", "ERCOT"])
    ws.append([f"01/01/{year} 01:00", 0, 0, FAR_WEST_MW, 0, 0, 0, 0, WEST_MW, ERCOT_MW])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _patch_download(monkeypatch, tmp_path):
    monkeypatch.setattr(native_load, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(
        native_load,
        "archive_urls",
        lambda: {2019: "https://example/2019.zip", 2026: "https://example/2026.zip"},
    )
    calls: list[int] = []

    def fake_download(url, year):
        calls.append(year)
        return _fake_year_bytes(year)

    monkeypatch.setattr(native_load, "_download_zip_xlsx", fake_download)
    return calls


def test_year_frame_fetches_and_caches_when_no_cache_exists(tmp_path, monkeypatch):
    calls = _patch_download(monkeypatch, tmp_path)
    today = date(2026, 11, 13)
    native_load._ensure_cached_workbook(2019, today)
    assert calls == [2019]
    assert (tmp_path / "native_load_2019.xlsx").exists()


def test_historical_year_cache_reused_regardless_of_age(tmp_path, monkeypatch):
    calls = _patch_download(monkeypatch, tmp_path)
    today = date(2026, 11, 13)
    native_load._ensure_cached_workbook(2019, today)  # populate cache

    cache_file = tmp_path / "native_load_2019.xlsx"
    ten_years_ago = time.time() - 3650 * 24 * 3600
    os.utime(cache_file, (ten_years_ago, ten_years_ago))

    native_load._ensure_cached_workbook(2019, today)  # historical: reuse, no re-fetch
    assert calls == [2019]


def test_current_year_cache_reused_within_7_days(tmp_path, monkeypatch):
    calls = _patch_download(monkeypatch, tmp_path)
    today = date(2026, 11, 13)
    native_load._ensure_cached_workbook(2026, today)

    cache_file = tmp_path / "native_load_2026.xlsx"
    six_days_ago = time.time() - 6 * 24 * 3600
    os.utime(cache_file, (six_days_ago, six_days_ago))

    native_load._ensure_cached_workbook(2026, today)  # < 7 days old -> no re-fetch
    assert calls == [2026]


def test_current_year_cache_refetches_once_older_than_7_days(tmp_path, monkeypatch):
    calls = _patch_download(monkeypatch, tmp_path)
    today = date(2026, 11, 13)
    native_load._ensure_cached_workbook(2026, today)

    cache_file = tmp_path / "native_load_2026.xlsx"
    eight_days_ago = time.time() - 8 * 24 * 3600
    os.utime(cache_file, (eight_days_ago, eight_days_ago))

    native_load._ensure_cached_workbook(2026, today)  # > 7 days old -> re-fetch
    assert calls == [2026, 2026]


# ---------------------------------------------------------------------------
# Network-touching test: real archive, skipped unless explicitly requested.
# ---------------------------------------------------------------------------


@pytest.mark.slow
def test_real_listing_page_contains_known_years():
    urls = archive_urls()
    assert 2019 in urls
    assert 2026 in urls
