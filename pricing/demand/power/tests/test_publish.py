"""Tests for pricing/demand/power/publish.py.

`publish.run()` fits the real load regression and builds the real balance
panel, so it runs ONCE for the whole module and all four tests read the same
output directory. A per-test run would pay that cost four times to check four
properties of one artefact.
"""
import json
from datetime import date
from pathlib import Path

import pytest

import publish

TODAY = date(2026, 11, 23)


@pytest.fixture(scope="module")
def published(tmp_path_factory):
    out = tmp_path_factory.mktemp("power_forecast")
    written = publish.run(TODAY, out)
    return {
        "dir": out,
        "chart": written["chart"],
        "summary": json.loads(Path(written["summary"]).read_text()),
    }


def test_chart_file_is_produced(published):
    chart = published["chart"]
    assert chart.exists(), f"{chart} was not written"
    assert chart.suffix == ".png"
    # A matplotlib figure that drew nothing still writes a header; 20 kB is
    # comfortably above an empty canvas and below anything this chart produces.
    assert chart.stat().st_size > 20_000


def test_summary_carries_the_required_keys(published):
    summary = published["summary"]
    for key in ("component", "months", "base_bcfd", "scenario_spread", "method",
                "validated", "validated_reason", "limits"):
        assert key in summary, f"summary.json is missing {key!r}"
    assert summary["component"] == "PowerBurn"
    assert summary["months"], "no delivery months in the summary"
    assert set(summary["base_bcfd"]) == set(summary["months"])
    assert set(summary["scenario_spread"]["bcfd_by_month"]) == set(summary["months"])
    assert all(width > 0 for width in summary["scenario_spread"]["bcfd_by_month"].values())


def test_validated_is_present_and_explained(published):
    summary = published["summary"]
    assert isinstance(summary["validated"], bool)
    assert summary["validated"] is False
    assert len(summary["validated_reason"]) > 200, (
        "`validated: false` without a reason long enough to say why is the "
        "failure this file exists to prevent"
    )
    assert isinstance(summary["limits"], list) and len(summary["limits"]) >= 3
    assert all(isinstance(limit, str) and limit for limit in summary["limits"])


def test_the_two_contaminations_are_named(published):
    """The one scalar and the replayed history, both stated and both measured.

    These are the component's known contaminations. The test asserts the
    summary carries them as numbers derived from the run, not as prose: a
    `limits` list that stopped naming them would still read fine.
    """
    summary = published["summary"]
    calibration = summary["calibration"]
    assert calibration["calibration_year"] == 2025
    assert 0.0 < calibration["burn_scale"] < 2.0
    assert summary["history"]["provenance"] == "reconstructed"
    assert "RECONSTRUCTED" in summary["history"]["provenance_warning"]
    # New Mexico is a constant per calendar month, so it must be a real share
    # of base and identical in every scenario -- which is why the spread can
    # never reach it.
    assert 0 < summary["new_mexico"]["mean_pct_of_base"] < 100
    for month, base in summary["base_bcfd"].items():
        assert summary["new_mexico"]["bcfd_by_month"][month] < base
