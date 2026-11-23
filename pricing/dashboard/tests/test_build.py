"""The dashboard is one generated HTML file, so the tests check the artefact."""
import json
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import build  # noqa: E402


@pytest.fixture(scope="module")
def html():
    path = build.build()
    assert path.exists()
    return path.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def payload(html):
    blob = re.search(
        r'<script type="application/json" id="payload">(.*?)</script>', html, re.S
    )
    assert blob, "the JSON payload is missing"
    return json.loads(blob.group(1).replace("<\\/", "</"))


def test_build_writes_a_non_empty_self_contained_file(html):
    assert len(html) > 10_000
    assert html.lstrip().startswith("<!DOCTYPE html>")
    # No server, no build step, no network: nothing may be fetched at open time.
    assert "http://" not in html
    assert "https://" not in html
    assert "<script src=" not in html
    assert "fetch(" not in html


def test_the_months_and_both_components_are_there(payload, html):
    assert payload["months"] == [
        "2026-12",
        "2027-01",
        "2027-02",
        "2027-03",
        "2027-04",
        "2027-05",
    ]
    for month in payload["months"]:
        assert month in html
        assert month in payload["netback_basis"]
        assert month in payload["netback_outright"]  # WahaNetback, the outright
        assert month in payload["price_basis"]
        assert month in payload["market_basis"]
    assert len(payload["scenarios"]) == 9
    for month, by_scenario in payload["netback_basis"].items():
        assert set(by_scenario) == set(payload["scenarios"]), month


def test_the_spread_arithmetic_is_right_for_one_worked_pair(payload):
    front, back = "2026-12", "2027-01"
    nb = payload["netback_basis"]
    model = nb[front]["base"] - nb[back]["base"]
    market = (
        payload["market_basis"][front]["last"] - payload["market_basis"][back]["last"]
    )
    # The published basis legs, so the worked pair is pinned to real numbers.
    assert nb[front]["base"] == pytest.approx(-1.355, abs=5e-4)
    assert nb[back]["base"] == pytest.approx(-1.229, abs=5e-4)
    assert model == pytest.approx(-0.126, abs=1e-3)
    assert market == pytest.approx(-1.31 - -1.05, abs=1e-9)
    edge = model - market
    assert edge == pytest.approx(0.134, abs=1e-3)
    # P&L per $1 of spread at the default notional: front-month days.
    assert payload["days"][front] == 31
    assert 10_000 * payload["days"][front] == 310_000


def test_the_honesty_panel_strings_are_on_the_page(html, payload):
    assert "NEITHER MODEL IS VALIDATED" in html
    assert payload["honesty"]["netback"]["validated"] is False
    assert payload["honesty"]["price"]["validated"] is False
    bt = payload["honesty"]["netback"]["backtest_metrics"]
    assert bt["n"] == 39
    assert bt["mae"] == pytest.approx(1.09, abs=0.02)
    assert bt["correlation"] == pytest.approx(0.875, abs=0.01)
    assert bt["r2"] == pytest.approx(0.64, abs=0.02)
    stated = payload["honesty"]["stated"]
    assert stated["forward_benchmark"]["market_mae"] == 0.805
    # Not a literal. The typed forward-benchmark figures must agree with
    # the generated backtest_metrics, because they describe the same model
    # on the same months. They disagreed once -- 1.105 against 1.091 --
    # and the page showed both on one screen.
    assert stated["forward_benchmark"]["model_mae"] == pytest.approx(
        payload["honesty"]["netback"]["backtest_metrics"]["mae"], abs=0.01
    )
    assert stated["forward_benchmark"]["model_correlation"] == pytest.approx(
        payload["honesty"]["netback"]["backtest_metrics"]["correlation"], abs=0.01
    )
    assert stated["forward_benchmark"]["market_correlation"] == 0.904
    assert stated["band_coverage"]["inside"] == 4
    assert stated["band_coverage"]["n"] == 39
    assert stated["band_coverage"]["share"] == pytest.approx(0.1026, abs=1e-3)
    assert stated["band_coverage"]["width_for_80pc"] == pytest.approx(3.12)
    # Every typed number names the file that states it.
    for key in ("forward_benchmark", "band_coverage", "nowcast"):
        assert stated[key]["source"] in html
    assert "NOWCAST" in html
    cap = payload["honesty"]["capacity_anchor"]
    assert cap["additions"]["bcf_d"] == pytest.approx(4.7)
    assert cap["anchor_survey_date"] == "2026-11-21"
    assert "stale from 2026-12" in html
    # The published limits go on the page verbatim, not behind a toggle.
    assert len(payload["honesty"]["netback"]["limits"]) >= 8
    assert "THE BAND IS A CAPACITY BAND" in html
