"""Tests for ercot_client.py:

- credentials come from the environment, never from source (Task 4,
  Global Constraint: no committed credentials).
- hourly-to-daily aggregation sums each local day's *actual* hour count
  (23 on the US/Central spring-forward day, 25 on the fall-back day)
  instead of assuming every day has 24 (Review Focus 4).
- an unexpected ERCOT row layout raises instead of silently parsing to
  zero/garbage rows (Review Focus 2).
- fetched years are cached under .cache/: a historical year is cached
  forever (immutable), the current year re-fetches once its cache is
  more than a day old.

No live ERCOT credentials are available in this environment, so every test
below exercises the code against fixtures / a monkeypatched fetch function,
never a real network call.
"""
from __future__ import annotations

import os
import time
from datetime import date
from pathlib import Path

import pandas as pd
import re

import pytest

import ercot_client
from ercot_client import (
    MissingKeyError,
    _rows_to_frame,
    credentials,
    daily_mwh,
)

SRC_PATH = Path(__file__).resolve().parent.parent / "ercot_client.py"


# ---------------------------------------------------------------------------
# Credentials come from the environment, not from source.
# ---------------------------------------------------------------------------


def test_source_contains_no_hardcoded_credentials():
    src = SRC_PATH.read_text()

    # The point is that no credential is assigned in the source. Asserting on
    # the literal values would have put the password and subscription key
    # back into the repository, which is what this test exists to prevent --
    # so it asserts on the SHAPE of an assignment instead.
    for name in ("USERNAME", "PASSWORD", "SUB_KEY", "SUBSCRIPTION_KEY"):
        assert not re.search(rf'^{name}\s*=\s*[\'"]', src, re.M), (
            f"{name} looks assigned a literal in ercot_client.py"
        )
    # An env-var read is what should be there instead.
    assert "os.environ" in src


def test_credentials_raises_naming_first_missing_var_on_empty_environment(monkeypatch):
    for name in ("ERCOT_USERNAME", "ERCOT_PASSWORD", "ERCOT_SUBSCRIPTION_KEY"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(MissingKeyError, match="ERCOT_USERNAME"):
        credentials()


def test_credentials_names_password_when_only_password_missing(monkeypatch):
    monkeypatch.setenv("ERCOT_USERNAME", "u")
    monkeypatch.delenv("ERCOT_PASSWORD", raising=False)
    monkeypatch.setenv("ERCOT_SUBSCRIPTION_KEY", "k")
    with pytest.raises(MissingKeyError, match="ERCOT_PASSWORD"):
        credentials()


def test_credentials_names_subscription_key_when_only_it_missing(monkeypatch):
    monkeypatch.setenv("ERCOT_USERNAME", "u")
    monkeypatch.setenv("ERCOT_PASSWORD", "p")
    monkeypatch.delenv("ERCOT_SUBSCRIPTION_KEY", raising=False)
    with pytest.raises(MissingKeyError, match="ERCOT_SUBSCRIPTION_KEY"):
        credentials()


def test_credentials_returns_the_three_values_in_order(monkeypatch):
    monkeypatch.setenv("ERCOT_USERNAME", "u")
    monkeypatch.setenv("ERCOT_PASSWORD", "p")
    monkeypatch.setenv("ERCOT_SUBSCRIPTION_KEY", "k")
    assert credentials() == ("u", "p", "k")


# ---------------------------------------------------------------------------
# DST-correct daily aggregation.
# ---------------------------------------------------------------------------


def _local_naive_hours(start: str, end: str) -> pd.DatetimeIndex:
    """Hourly local wall-clock timestamps for [start, end), America/Chicago,
    stripped to naive (no tzinfo) -- 23 entries on the spring-forward day,
    25 on the fall-back day, exactly like ERCOT's own hour-ending reporting.
    """
    aware = pd.date_range(start, end, freq="h", tz="America/Chicago", inclusive="left")
    return pd.DatetimeIndex(aware).tz_localize(None)


HOURLY_FIXTURE_MAR_2025 = pd.Series(
    1000.0, index=_local_naive_hours("2025-03-08", "2025-03-10")
)
HOURLY_FIXTURE_NOV_2025 = pd.Series(
    1000.0, index=_local_naive_hours("2025-11-01", "2025-11-03")
)


def test_spring_forward_day_has_23_hours():
    assert len(HOURLY_FIXTURE_MAR_2025.loc["2025-03-09"]) == 23
    d = daily_mwh(HOURLY_FIXTURE_MAR_2025)
    assert d.loc[date(2025, 3, 9)] == pytest.approx(23 * 1000.0)


def test_fall_back_day_has_25_hours():
    assert len(HOURLY_FIXTURE_NOV_2025.loc["2025-11-02"]) == 25
    d = daily_mwh(HOURLY_FIXTURE_NOV_2025)
    assert d.loc[date(2025, 11, 2)] == pytest.approx(25 * 1000.0)


def test_ordinary_day_still_has_24_hours():
    d = daily_mwh(HOURLY_FIXTURE_MAR_2025)
    assert d.loc[date(2025, 3, 8)] == pytest.approx(24 * 1000.0)


# ---------------------------------------------------------------------------
# Upstream layout changes raise, not silently parse to empty.
# ---------------------------------------------------------------------------


def test_unexpected_column_layout_raises():
    with pytest.raises(ValueError, match="layout|columns"):
        _rows_to_frame([["2025-01-01", "1"]])


def test_well_formed_row_parses_to_the_three_load_columns():
    # [operatingDay, hourEnding, coast, east, farWest, north, northC,
    #  southern, southC, west, systemTotal, DSTFlag]
    row = ["2025-01-01", "01:00", 0, 0, 111.1, 0, 0, 0, 0, 222.2, 333.3, "N"]
    frame = _rows_to_frame([row])
    assert len(frame) == 1
    assert frame.iloc[0]["far_west_mw"] == pytest.approx(111.1)
    assert frame.iloc[0]["west_mw"] == pytest.approx(222.2)
    assert frame.iloc[0]["ercot_total_mw"] == pytest.approx(333.3)


# ---------------------------------------------------------------------------
# Caching: a historical year is cached forever; the current year re-fetches
# once its cache is more than a day old.
# ---------------------------------------------------------------------------


def _fake_year_frame(year: int) -> pd.DataFrame:
    idx = pd.date_range(f"{year}-01-01", periods=3, freq="h")
    return pd.DataFrame(
        {
            "far_west_mw": [1.0, 2.0, 3.0],
            "west_mw": [10.0, 20.0, 30.0],
            "ercot_total_mw": [100.0, 200.0, 300.0],
        },
        index=pd.DatetimeIndex(idx, name="local_time"),
    )


def _patch_fetch(monkeypatch, tmp_path):
    monkeypatch.setattr(ercot_client, "CACHE_DIR", tmp_path)
    calls: list[int] = []
    monkeypatch.setattr(
        ercot_client,
        "_fetch_year_from_api",
        lambda year: (calls.append(year), _fake_year_frame(year))[1],
    )
    return calls


def test_year_frame_fetches_and_caches_when_no_cache_exists(tmp_path, monkeypatch):
    calls = _patch_fetch(monkeypatch, tmp_path)
    frame = ercot_client._year_frame(2020, today=date.today())
    assert calls == [2020]
    assert (tmp_path / "ercot_load_2020.csv").exists()
    assert len(frame) == 3


def test_year_frame_reuses_historical_cache_regardless_of_age(tmp_path, monkeypatch):
    calls = _patch_fetch(monkeypatch, tmp_path)
    today = date.today()
    ercot_client._year_frame(2020, today=today)  # populate cache

    cache_file = tmp_path / "ercot_load_2020.csv"
    old = time.time() - 10 * 24 * 3600
    os.utime(cache_file, (old, old))

    ercot_client._year_frame(2020, today=today)  # 2020 is historical: reuse, don't refetch
    assert calls == [2020]


def test_year_frame_refetches_current_year_when_cache_older_than_a_day(tmp_path, monkeypatch):
    calls = _patch_fetch(monkeypatch, tmp_path)
    today = date.today()
    year = today.year  # the current year, whenever this runs
    ercot_client._year_frame(year, today=today)  # populate cache

    cache_file = tmp_path / f"ercot_load_{year}.csv"
    old = time.time() - 2 * 24 * 3600
    os.utime(cache_file, (old, old))

    ercot_client._year_frame(year, today=today)  # stale current-year cache -> refetch
    assert calls == [year, year]


def test_year_frame_uses_fresh_cache_for_current_year(tmp_path, monkeypatch):
    calls = _patch_fetch(monkeypatch, tmp_path)
    today = date.today()
    year = today.year
    ercot_client._year_frame(year, today=today)
    ercot_client._year_frame(year, today=today)  # cache < 1 day old -> no second fetch
    assert calls == [year]


# ---------------------------------------------------------------------------
# hourly_load orchestrates per-year fetch/cache and filters to [start, end].
# ---------------------------------------------------------------------------


def test_hourly_load_spans_years_and_filters_to_requested_range(tmp_path, monkeypatch):
    _patch_fetch(monkeypatch, tmp_path)
    frame = ercot_client.hourly_load(
        date(2020, 1, 1), date(2021, 1, 1), today=date.today()
    )
    assert list(frame.columns) == ["far_west_mw", "west_mw", "ercot_total_mw"]
    assert frame.index.tz is None
    assert frame.index.min().date() >= date(2020, 1, 1)
    assert frame.index.max().date() <= date(2021, 1, 1)


def test_hourly_load_only_fetches_years_it_needs(tmp_path, monkeypatch):
    calls = _patch_fetch(monkeypatch, tmp_path)
    ercot_client.hourly_load(date(2020, 3, 1), date(2020, 6, 1), today=date.today())
    assert calls == [2020]


# ---------------------------------------------------------------------------
# CLI entry point: prints first/last observation per series.
# ---------------------------------------------------------------------------


def test_main_prints_first_and_last_observation_per_series(tmp_path, monkeypatch, capsys):
    _patch_fetch(monkeypatch, tmp_path)
    ercot_client.main(["--start", "2020-01-01", "--end", "2020-01-01"])
    out = capsys.readouterr().out
    assert "far_west_mw" in out
    assert "west_mw" in out
    assert "ercot_total_mw" in out
