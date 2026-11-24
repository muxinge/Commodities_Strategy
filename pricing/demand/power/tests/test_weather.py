"""Tests for weather.py: the keyless Midland daily-temperature fetcher.

Network-free: every test monkeypatches `_download` (or pre-seeds the cache)
rather than calling Open-Meteo, mirroring native_load.py's and
ercot_client.py's own test style.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

import weather
from weather import daily_temperature_f


def _series(start: str, end: str, value_fn=lambda i: 60.0) -> pd.Series:
    idx = pd.date_range(start, end, freq="D", name="date")
    return pd.Series([value_fn(i) for i in range(len(idx))], index=idx, name="temp_f")


def test_fetches_and_caches_when_nothing_is_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(weather, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(weather, "CACHE_PATH", tmp_path / "midland_daily_temp_f.csv")

    calls = []

    def fake_download(start, end):
        calls.append((start, end))
        return _series("2025-01-01", "2025-01-10")

    monkeypatch.setattr(weather, "_download", fake_download)

    result = daily_temperature_f(date(2025, 1, 1), date(2025, 1, 10), today=date(2025, 1, 20))
    assert len(calls) == 1
    assert len(result) == 10
    assert weather.CACHE_PATH.exists()


def test_a_fully_cached_range_makes_no_network_call(tmp_path, monkeypatch):
    monkeypatch.setattr(weather, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(weather, "CACHE_PATH", tmp_path / "midland_daily_temp_f.csv")
    weather._write_cache(_series("2025-01-01", "2025-01-31"))

    def fail_if_called(start, end):
        raise AssertionError("must not call the network when the cache already covers the range")

    monkeypatch.setattr(weather, "_download", fail_if_called)

    result = daily_temperature_f(date(2025, 1, 5), date(2025, 1, 10), today=date(2025, 2, 1))
    assert len(result) == 6


def test_a_partially_cached_range_tops_up_rather_than_refetching_everything(tmp_path, monkeypatch):
    monkeypatch.setattr(weather, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(weather, "CACHE_PATH", tmp_path / "midland_daily_temp_f.csv")
    weather._write_cache(_series("2025-01-01", "2025-01-10"))

    calls = []

    def fake_download(start, end):
        calls.append((start, end))
        return _series("2025-01-01", "2025-01-20")

    monkeypatch.setattr(weather, "_download", fake_download)

    result = daily_temperature_f(date(2025, 1, 1), date(2025, 1, 20), today=date(2025, 1, 25))
    assert len(calls) == 1
    assert len(result) == 20


def test_requesting_entirely_beyond_the_archive_lag_raises(monkeypatch):
    with pytest.raises(ValueError, match="archive lag"):
        daily_temperature_f(date(2026, 11, 10), date(2026, 11, 12), today=date(2026, 11, 13))


def test_a_request_right_up_to_the_lag_boundary_is_clipped_not_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(weather, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(weather, "CACHE_PATH", tmp_path / "midland_daily_temp_f.csv")

    def fake_download(start, end):
        return _series("2026-11-01", end.isoformat())

    monkeypatch.setattr(weather, "_download", fake_download)

    today = date(2026, 11, 13)
    result = daily_temperature_f(date(2026, 11, 1), date(2026, 11, 13), today=today)
    assert result.index.max().date() == today - timedelta(days=weather.LAG_DAYS)


def test_download_raises_on_an_empty_response(monkeypatch):
    class _FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"daily": {"time": []}}

    monkeypatch.setattr(weather.requests, "get", lambda *a, **k: _FakeResponse())
    with pytest.raises(weather.WeatherFetchError):
        weather._download(date(2025, 1, 1), date(2025, 1, 2))
