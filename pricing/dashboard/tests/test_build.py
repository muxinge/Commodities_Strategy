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


# ---------------------------------------------------------------------------
# The charts and the free leg direction, added with the v2 interaction model.
# ---------------------------------------------------------------------------
def test_the_egress_grid_is_present_and_monotone_non_increasing(payload):
    """More gas needing to leave can never raise the price.

    The dual is the marginal route's netback and the routes are walked
    best-first, so basis against egress must be a non-increasing step
    function. If it ever rises the stack has been mis-sorted and every
    number on chart 3 is wrong.
    """
    egress = payload["egress"]
    assert egress["lo"] == 16.0 and egress["hi"] == 30.0
    assert egress["step"] == 0.1
    assert len(egress["axis"]) == 141
    assert egress["axis"][0] == 16.0 and egress["axis"][-1] == 30.0
    for month in payload["months"]:
        values = egress["basis"][month]
        assert len(values) == len(egress["axis"]), month
        for i in range(len(values) - 1):
            assert values[i + 1] <= values[i] + 1e-9, (month, egress["axis"][i])
        # A step function, not a slope: most neighbouring pairs are identical.
        flat = sum(1 for i in range(len(values) - 1) if values[i + 1] == values[i])
        assert flat > 0.8 * (len(values) - 1), (month, flat)
        # And the cliff is real: the full range spans more than a dollar.
        assert max(values) - min(values) > 1.0, month


def test_the_egress_grid_reproduces_the_published_basis_at_the_published_egress(
    payload,
):
    """The slider's default must land exactly on the published number.

    `must_leave` is the egress the published run solved at, so reading the
    grid there has to give back `WahaNetbackBasis` for that month. This ties
    the precomputed curve to the artefact rather than to a re-derivation.
    """
    egress = payload["egress"]
    for month in payload["months"]:
        published_egress = payload["must_leave"][month]["base"]
        index = round((published_egress - egress["lo"]) / egress["step"])
        assert egress["basis"][month][index] == pytest.approx(
            payload["netback_basis"][month]["base"], abs=5e-4
        ), month
        # And the route named on the grid is the route the run published.
        assert egress["marginal"][month][index] == payload["marginal_route"][month]


def test_flipping_a_leg_flips_the_sign_of_the_pnl(html):
    """Direction is the user's choice, and the arithmetic respects it.

    `build.pnl` is the Python mirror of the page's `pnl()`; the slope
    expression is asserted present in the page so the two cannot silently
    diverge.
    """
    # `level` is deliberately NOT the entry midpoint (-1.18): at the midpoint
    # the net-long P&L is identically zero and the long/long checks below
    # would pass on a coincidence rather than on the arithmetic.
    kwargs = dict(
        spread=-0.40, level=-0.80, entry_a=-1.31, entry_b=-1.05,
        notional=10_000, days=31,
    )
    long_short = build.pnl(dir_a=1, dir_b=-1, **kwargs)
    short_long = build.pnl(dir_a=-1, dir_b=1, **kwargs)
    # Worked by hand: 10,000 MMBtu/d x 31 days x (spread - entry spread).
    assert long_short == pytest.approx(310_000 * (-0.40 - (-1.31 - -1.05)))
    assert short_long == pytest.approx(-long_short)
    assert long_short != 0.0

    # Flipping ONE leg of a spread flips the sign too, and the level does
    # not enter a true spread at all.
    at_another_level = build.pnl(dir_a=1, dir_b=-1, **{**kwargs, "level": 4.0})
    assert at_another_level == pytest.approx(long_short)

    # long/long and short/short do not crash: they are an outright position,
    # the spread has no slope, and the two are each other's negative.
    long_long = build.pnl(dir_a=1, dir_b=1, **kwargs)
    short_short = build.pnl(dir_a=-1, dir_b=-1, **kwargs)
    assert short_short == pytest.approx(-long_long)
    assert build.pnl(dir_a=1, dir_b=1, **{**kwargs, "spread": 99.0}) == pytest.approx(
        long_long
    ), "the spread cannot move a net-long position"

    # The page carries the same slope rule, and says so when it is flat.
    assert "per * (st.dirA - st.dirB) / 2" in html
    assert "const bA = level + spread/2, bB = level - spread/2;" in html
    assert "The legs are the same direction (net " in html


def test_both_charts_emit_svg_path_and_polyline_elements(html, payload):
    """The charts are hand-rolled inline SVG built by the page's own script,
    so the test checks each drawing routine really emits the marks."""
    for container in ("chart1", "chart2", "chart3"):
        assert 'id="' + container + '"' in html
    # The SVG kit: an area is a <path>, a line is a <polyline>, and neither
    # may carry an xmlns (inline SVG does not need one, and a namespace URL
    # would break the "nothing is fetched" check above).
    assert "<polyline points=" in html
    assert "'<path d=\"M'" in html
    assert "xmlns" not in html

    for routine, needs in (
        ("function drawCurve()", ("poly(", "area(", "vline(", "dot(")),
        ("function drawPayoff()", ("poly(", "vline(", "dot(", "breakEven(")),
        ("function drawEgress()", ("poly(", "vline(", "dot(", "egBasis(")),
    ):
        start = html.index(routine)
        end = min(
            html.index(nxt)
            for nxt in ("function drawCurve()", "function drawPayoff()",
                        "function drawEgress()", "function spreads(")
            if html.index(nxt) > start
        )
        body = html[start:end]
        for need in needs:
            assert need in body, (routine, need)


def test_the_realised_history_sits_to_the_left_of_the_forward(payload):
    """Chart 1 needs history, and it must not overlap the forward strip."""
    history = payload["history"]["basis"]
    assert len(history) >= 20
    assert max(history) < min(payload["months"])
    # Contiguous up to the forward: the last expired month is the one before.
    assert max(history) == "2026-11"
    # The documented BWAHM J26 sign flip (+6.32) is dropped, not loaded.
    assert payload["history"]["rejected"] == 2
    for month, print_ in history.items():
        assert print_["last"] <= 1.0, month
        assert print_["as_of"] < month + "-32"
    # The nowcast backtest is carried in outright dollars, and only the
    # months with a realised Henry Hub in the archive convert to basis.
    rows = payload["backtest"]["rows"]
    assert len(rows) == 39
    assert payload["backtest"]["converted"] == 4
    assert all(
        (r["realised_basis"] is None) == (r["month"] not in payload["history"]["hh"])
        for r in rows
    )
