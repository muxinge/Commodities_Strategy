"""Tests for the keyless EIA state natural-gas series fetcher."""
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

import eia_series
from eia_series import (
    ELECTRIC_POWER,
    RESIDENTIAL,
    STATES,
    monthly_bcf,
    monthly_bcf_per_day,
    series_code,
)


def _fixture_workbook(path: Path, header: str, rows: list[tuple]) -> None:
    """A workbook shaped like EIA's dnav export: two junk rows, then a
    'Date' / '<long description> (MMcf)' header on row 3 of 'Data 1'.
    """
    frame = pd.DataFrame(rows, columns=["Date", header])
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame([["Back to Contents"], ["Sourcekey"]]).to_excel(
            writer, sheet_name="Data 1", header=False, index=False
        )
        frame.to_excel(writer, sheet_name="Data 1", startrow=2, index=False)


def test_series_code_builds_the_dnav_name():
    assert series_code(ELECTRIC_POWER, "TX") == "N3045TX2"
    assert series_code(RESIDENTIAL, "NM") == "N3010NM2"


def test_unknown_state_raises_naming_the_known_ones():
    with pytest.raises(ValueError, match="CA|known"):
        series_code(ELECTRIC_POWER, "CA")


def test_monthly_bcf_converts_mmcf_and_indexes_by_month(tmp_path, monkeypatch):
    monkeypatch.setattr(eia_series, "CACHE_DIR", tmp_path)
    _fixture_workbook(
        tmp_path / "N3045TX2.xls",
        "Texas Natural Gas Deliveries to Electric Power Consumers (MMcf)",
        [(pd.Timestamp("2026-01-15"), 200_000.0), (pd.Timestamp("2026-02-15"), 150_000.0)],
    )

    s = monthly_bcf(ELECTRIC_POWER, "TX")

    assert str(s.index.freqstr) == "M"
    assert list(s.index.astype(str)) == ["2026-01", "2026-02"]
    assert s.loc["2026-01"] == pytest.approx(200.0)      # MMcf -> Bcf


def test_blank_trailing_months_are_dropped_not_zeroed(tmp_path, monkeypatch):
    """EIA pads the current year with empty cells. A NaN must not become 0.0:
    a zeroed month would read as a real collapse in consumption."""
    monkeypatch.setattr(eia_series, "CACHE_DIR", tmp_path)
    _fixture_workbook(
        tmp_path / "N3045TX2.xls",
        "Texas Natural Gas Deliveries to Electric Power Consumers (MMcf)",
        [(pd.Timestamp("2026-01-15"), 200_000.0), (pd.Timestamp("2026-02-15"), None)],
    )

    s = monthly_bcf(ELECTRIC_POWER, "TX")

    assert list(s.index.astype(str)) == ["2026-01"]


def test_monthly_bcf_per_day_divides_by_days_in_month(tmp_path, monkeypatch):
    monkeypatch.setattr(eia_series, "CACHE_DIR", tmp_path)
    _fixture_workbook(
        tmp_path / "N3045TX2.xls",
        "Texas Natural Gas Deliveries to Electric Power Consumers (MMcf)",
        [(pd.Timestamp("2026-01-15"), 310_000.0)],
    )

    s = monthly_bcf_per_day(ELECTRIC_POWER, "TX")

    assert s.loc["2026-01"] == pytest.approx(310.0 / 31)


def test_unexpected_layout_raises_rather_than_returning_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(eia_series, "CACHE_DIR", tmp_path)
    frame = pd.DataFrame({"Month": ["2026-01"], "Value": [1.0]})
    frame.to_excel(tmp_path / "N3045TX2.xls", sheet_name="Data 1", index=False)

    with pytest.raises(ValueError, match="layout|Date|column"):
        monthly_bcf(ELECTRIC_POWER, "TX")


def test_cached_file_is_reused_without_network(tmp_path, monkeypatch):
    monkeypatch.setattr(eia_series, "CACHE_DIR", tmp_path)
    _fixture_workbook(
        tmp_path / "N3010NM2.xls",
        "New Mexico Natural Gas Residential Consumption (MMcf)",
        [(pd.Timestamp("2026-01-15"), 1_000.0)],
    )

    def _no_network(*args, **kwargs):
        raise AssertionError("hit the network despite a usable cache")

    monkeypatch.setattr(eia_series.urllib.request, "urlopen", _no_network)
    assert monthly_bcf(RESIDENTIAL, "NM").loc["2026-01"] == pytest.approx(1.0)


def test_states_covers_the_two_permian_states():
    assert set(STATES) == {"TX", "NM"}
