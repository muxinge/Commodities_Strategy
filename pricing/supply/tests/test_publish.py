"""Tests for pricing/supply/publish.py.

`publish.run()` builds the real forecast -- every usable STEO vintage, cached
after the first run -- plus the realised balance panel, so it is marked `slow`
like the other network-touching tests here. It runs ONCE for the whole module
and all four tests read the same output directory; a per-test run would pay
that cost four times to check four properties of one artefact.
"""
import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fetch
import publish

TODAY = date(2026, 11, 23)


@pytest.fixture(scope="module")
def published(tmp_path_factory):
    out = tmp_path_factory.mktemp("supply_forecast")
    written = publish.run(TODAY, out)
    return {
        "dir": out,
        "chart": written["chart"],
        "summary": json.loads(Path(written["summary"]).read_text()),
    }


@pytest.mark.slow
def test_chart_file_is_produced(published):
    chart = published["chart"]
    assert chart.exists(), f"{chart} was not written"
    assert chart.suffix == ".png"
    # A matplotlib figure that drew nothing still writes a header; 20 kB is
    # comfortably above an empty canvas and below anything this chart produces.
    assert chart.stat().st_size > 20_000


@pytest.mark.slow
def test_summary_carries_the_required_keys(published):
    summary = published["summary"]
    for key in ("component", "months", "base_bcfd", "scenario_spread", "method",
                "validated", "validated_reason", "limits"):
        assert key in summary, f"summary.json is missing {key!r}"
    assert summary["component"] == "Supply"
    assert summary["months"], "no delivery months in the summary"
    assert set(summary["base_bcfd"]) == set(summary["months"])
    assert set(summary["scenario_spread"]["bcfd_by_month"]) == set(summary["months"])
    assert all(width > 0 for width in summary["scenario_spread"]["bcfd_by_month"].values())


@pytest.mark.slow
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


@pytest.mark.slow
def test_published_base_is_dry_not_marketed(published):
    """The defect this component was bitten by, asserted on the publish path.

    `pricing/runs/supply.csv` ships MARKETED gas under the `Supply` name. What
    must never happen again is this summary repeating that number as dry, so
    the test checks the two bases against each other rather than against a
    figure typed in here.
    """
    summary = published["summary"]
    marketed = summary["inputs"]["marketed_base_bcfd"]
    for month, dry in summary["base_bcfd"].items():
        # Both sides are rounded to 4 dp in the file, so compare at that grain.
        assert dry == pytest.approx(marketed[month] * fetch.DRY_FACTOR, abs=1e-4)
        assert dry < marketed[month]
    check = summary["published_contract_check"]
    assert "publishes_marketed_as_supply" in check
    if check.get("status") == "read" and check["publishes_marketed_as_supply"]:
        assert check["dry_bcfd"] < check["published_bcfd"], (
            "the summary reported the published marketed figure as dry"
        )
