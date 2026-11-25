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


def test_the_months_and_the_model_and_the_market_are_there(payload, html):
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
        assert month in payload["market_basis"]
    assert len(payload["scenarios"]) == 9
    # `pricing/waha_price/` was retired, so the page carries ONE pricing model.
    # No superseded series may come back as a second curve, a second column or a
    # model selector with nothing to select.
    assert "price_basis" not in payload
    assert "price_outright" not in payload
    assert 'id="model"' not in html
    # Nothing is read from the retired component, and nothing is read from the
    # recycle bin it was moved to -- the owner may empty that at any time.
    # Naming it in prose is fine and useful; depending on it is not.
    source = (HERE.parent / "build.py").read_text(encoding="utf-8")
    assert not hasattr(build, "PRICE")
    assert "waha_price.csv" not in source
    assert '"waha_price"' not in source
    assert '"bin"' not in source
    # The name does still reach the page, but only inside text quoted verbatim
    # from the surviving run's summary.json, and section 9 says what it refers to.
    # One JS string literal, or the `+` would hide the sentence from this check.
    assert (
        "Where that text names waha_price it means the superseded pricing "
        "component this page no longer shows." in html
    )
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
    assert "THIS MODEL IS NOT VALIDATED" in html
    assert payload["honesty"]["netback"]["validated"] is False
    assert "price" not in payload["honesty"]
    bt = payload["honesty"]["netback"]["backtest_metrics"]
    assert bt["n"] == 39
    assert bt["mae"] == pytest.approx(1.09, abs=0.02)
    assert bt["correlation"] == pytest.approx(0.877, abs=0.01)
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
    # Re-measured 2026-11-24: putting the shut-in floor on a dry basis moved one
    # month's capacity-draw band across a boundary, so coverage went 4 -> 5 and
    # zero-width months 35 -> 34. The point forecasts did not move; metrics.json
    # still reproduces exactly. These pins are the measured values from
    # compare.band_backtest(), which is deterministic at seed 42 over 400 draws.
    assert stated["band_coverage"]["inside"] == 5
    assert stated["band_coverage"]["n"] == 39
    assert stated["band_coverage"]["share"] == pytest.approx(5 / 39, abs=1e-3)
    assert stated["band_coverage"]["zero_width_months"] == 34
    assert stated["band_coverage"]["width_for_80pc"] == pytest.approx(3.08, abs=0.01)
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


# ---------------------------------------------------------------------------
# The risk panel. Section 2 shows what `trading/waha_spread_system` publishes
# per position for the spread the user just built. Nothing about it is typed:
# every figure is read from a generated artefact at build time, so when the
# loss budgets move the next build moves with them.
# ---------------------------------------------------------------------------
# `parents[1]`, not `parents[2]`: the dashboard moved from pricing/dashboard/
# to the repo root, so tests/ is now two levels below the root, not three.
TRADING = HERE.parents[1] / "trading" / "waha_spread_system"


def _generated(name: str):
    import pandas as pd

    return pd.read_csv(
        TRADING / "output" / name,
        comment="#",
        encoding="utf-8-sig",
        keep_default_na=False,
        na_values=[""],
    )


def test_the_risk_model_computes_no_var_so_the_page_may_not_show_one():
    """The headline ask was "VaR and stuff". There is no VaR to show.

    `step05_risk_model.py` computes stress losses and a covariance dollar
    standard deviation. It never takes a quantile, never applies a
    confidence multiplier, and step08 writes the denial out loud. If
    somebody adds a real VaR this test fails, which is the signal to put it
    on the page rather than keep the denial.
    """
    risk = (TRADING / "src" / "step05_risk_model.py").read_text(encoding="utf-8")
    validation = (TRADING / "src" / "step08_validation.py").read_text(encoding="utf-8")
    stated = build.STATED_CONSTANTS["risk_no_var"]
    assert stated["statement"] in validation, "step08 no longer states the denial"
    # No distributional machinery anywhere in the risk model.
    for forbidden in ("quantile", "percentile", "ppf", "1.645", "2.326", "z_score"):
        assert forbidden not in risk, forbidden
    # And no variable is named as a value at risk.
    assert "value_at_risk" not in risk
    assert "var_usd" not in risk


def test_the_page_says_plainly_that_the_risk_measures_are_stress_based(html):
    """The page is generated, so these phrases are asserted against the file.

    Each one therefore has to sit inside a single JS string literal: a
    sentence split across a `+` concatenation would read correctly in the
    browser and be invisible to this test.
    """
    assert "<b>It does NOT compute a VaR.</b>" in html
    assert "stress-based loss measures rather than a distributional VaR" in html
    assert build.STATED_CONSTANTS["risk_no_var"]["source"] in html
    # No 99% VaR, no 95% VaR, and the model's own denial, all on the page.
    assert "is no 99% VaR, no 95% VaR and no one-day VaR to show you" in html
    assert build.STATED_CONSTANTS["risk_no_var"]["statement"] in html


def test_every_risk_figure_on_the_page_is_generated_not_typed(payload):
    """The loss budgets are being rewritten in `trading/` as this is built.

    They are read out of `risk_checks.csv`, which is the limit the run
    actually applied, so a changed budget arrives on the next build with no
    edit here. This test asserts the limits match the artefact AND that
    their values appear nowhere in this file's own source.
    """
    source = (HERE.parent / "build.py").read_text(encoding="utf-8")
    risk = payload["risk"]
    assert risk["available"] is True, risk.get("unavailable")

    checks = _generated("risk/risk_checks.csv")
    expected = (
        checks.drop_duplicates(subset=["limit_name"])
        .set_index("limit_name")["limit_value"]
        .astype(float)
        .to_dict()
    )
    assert set(limit["name"] for limit in risk["limits"]) == set(expected)
    for limit in risk["limits"]:
        assert limit["limit_usd"] == pytest.approx(expected[limit["name"]])
        # Not typed anywhere in build.py, in any obvious spelling.
        whole = int(round(limit["limit_usd"]))
        for spelling in (str(whole), f"{whole:,}", f"{whole:_}"):
            assert spelling not in source, (limit["name"], spelling)

    # The unit, the cost and the margin are generated too.
    summary = _generated("risk/risk_summary.csv")
    positions = _generated("ledger/positions.csv")
    assert risk["unit"]["multiplier_mmbtu"] == pytest.approx(
        float(positions["multiplier_mmbtu"].iloc[0])
    )
    assert risk["per_unit"]["margin_usd"] == pytest.approx(
        float(summary["margin_usd"].iloc[0] / summary["gross_spread_units"].iloc[0])
    )
    signals = _generated("signals/signals.csv")
    assert risk["cost"]["round_trip_usd_per_mmbtu"] == pytest.approx(
        float(signals["round_trip_cost_usd_per_mmbtu"].max())
    )


def test_a_checkout_without_a_risk_run_still_builds_and_says_which_file_is_missing(
    monkeypatch, html
):
    """`trading/.../output/` is not tracked, so a clone has no risk run.

    The rest of the page must still build. The panel then names the missing
    artefact instead of showing a zero, and the page carries the branch that
    draws that message.
    """
    monkeypatch.setitem(
        build.RISK_FILES, "summary", build.RISK_OUT / "risk" / "nope.csv"
    )
    risk = build.load_risk()
    assert risk["available"] is False
    assert "nope.csv" in risk["unavailable"]
    assert "steps 00-08" in risk["unavailable"]
    assert "NO RISK MODEL OUTPUT" in html


def test_the_per_unit_stress_loss_reproduces_the_risk_model_s_own_figure(payload):
    """Build's mirror of `step01_helpers.stress_loss_per_unit_usd` must land
    on the number `risk_summary.csv` published, for both spread directions,
    and the permitted size must come back out of the generated budget."""
    import math

    risk = payload["risk"]
    summary = _generated("risk/risk_summary.csv")
    published = float(summary["worst_stress_loss_per_unit_usd"].iloc[0])
    multiplier = risk["unit"]["multiplier_mmbtu"]
    cost = risk["cost"]["round_trip_usd_per_mmbtu"]
    cost_multiplier = risk["cost"]["cost_multiplier"]

    for dir_near, dir_far, key in ((1, -1, "long"), (-1, 1, "short")):
        worst = max(
            build.stress_loss_usd_per_mmbtu(
                dir_near, dir_far, s["near"], s["far"], cost, cost_multiplier, s["exit"]
            )
            for s in risk["scenarios"]
        )
        assert worst * multiplier == pytest.approx(published, abs=1e-6), key
        assert risk["per_unit"]["worst_" + key + "_spread"] == pytest.approx(
            published, abs=1e-6
        )

    # The published per-trade budget divides the published per-unit loss into
    # the published permitted size. Nothing here is typed.
    budget = next(
        limit["limit_usd"]
        for limit in risk["limits"]
        if limit["name"] == "per_trade_stress_loss"
    )
    assert math.floor(budget / published) == int(
        summary["risk_permitted_units"].iloc[0]
    )
    assert risk["sizing"]["risk_permitted_units"] == int(
        summary["risk_permitted_units"].iloc[0]
    )
    assert risk["sizing"]["desk_target_units"] == int(
        summary["desk_target_units"].iloc[0]
    )

    # Same-direction legs are an outright, and the parallel rows are what
    # hurt them -- a different, larger number, not the spread one.
    both_long = max(
        build.stress_loss_usd_per_mmbtu(
            1, 1, s["near"], s["far"], cost, cost_multiplier, s["exit"]
        )
        for s in risk["scenarios"]
    )
    assert both_long * multiplier > published


def test_a_rewritten_loss_budget_flows_through_with_no_edit_to_this_page(
    monkeypatch, tmp_path, payload
):
    """The point of reading `risk_checks.csv` instead of typing a number.

    This happened for real while the panel was being written.
    `PER_TRADE_LOSS_BUDGET_USD` moved off a fixed fraction of capital and
    onto the stress loss of the desk's target size -- $100,000 to
    $303,704.28, permitted size 13 units to 40 -- and the page followed on
    the next build with nothing edited here.

    So the test does not aim at either of those values, which would just
    pin today's artefact. It moves the budget by a factor and asserts the
    permitted size moves with it, which stays true whatever the budget is.
    """
    import shutil

    import pandas as pd

    risk = payload["risk"]
    published = risk["per_unit"]["published"]
    before = next(
        limit["limit_usd"]
        for limit in risk["limits"]
        if limit["name"] == "per_trade_stress_loss"
    )
    # Halved, so the floored size genuinely changes rather than rounding
    # back to where it started.
    new_budget = before / 2
    assert int(new_budget // published) != int(before // published)

    for key, path in build.RISK_FILES.items():
        copy = tmp_path / path.name
        shutil.copy(path, copy)
        monkeypatch.setitem(build.RISK_FILES, key, copy)

    checks_path = build.RISK_FILES["checks"]
    banner = checks_path.read_text(encoding="utf-8-sig").splitlines()[0]
    checks = pd.read_csv(
        checks_path, comment="#", encoding="utf-8-sig", keep_default_na=False,
        na_values=[""],
    )
    rewritten = checks["limit_name"] == "per_trade_stress_loss"
    checks.loc[rewritten, "limit_value"] = new_budget
    checks_path.write_text(
        banner + "\n" + checks.to_csv(index=False), encoding="utf-8"
    )

    moved = build.load_risk()
    assert moved["available"] is True
    budget = next(
        limit["limit_usd"]
        for limit in moved["limits"]
        if limit["name"] == "per_trade_stress_loss"
    )
    assert budget == pytest.approx(new_budget)
    # The permitted size the page derives follows the budget, floored, the
    # way `step01_helpers.maximum_units` floors it.
    assert moved["sizing"]["derived_units"] == int(new_budget // published)
    assert moved["sizing"]["derived_units"] < risk["sizing"]["risk_permitted_units"]
    # And the panel knows the run it is reading is now behind the budget,
    # because only the budget was rewritten and not the sizing. Today's real
    # artefacts agree, because the risk model was rerun after the change.
    assert moved["sizing"]["derivation_agrees"] is False
    assert payload["risk"]["sizing"]["derivation_agrees"] is True


def test_the_risk_panel_carries_per_unit_figures_and_scales_in_the_browser(
    payload, html
):
    """Same contract as the payoff slider: per-unit in the payload, multiplied
    client-side, so the notional box and the direction toggles move it."""
    risk = payload["risk"]
    # Per unit, per MMBtu, and per-unit sigma. No position-sized dollar total.
    assert set(risk["per_unit"]) >= {
        "worst_long_spread",
        "worst_short_spread",
        "margin_usd",
        "one_day_sigma_usd",
    }
    # The page carries the mirror of build.stress_loss_usd_per_mmbtu and
    # multiplies it by the leg's MMBtu.
    assert "Math.max(0, -(dNear*sc.near + dFar*sc.far) +" in html
    assert "const legMMBtu = notional * D.days[am]" in html
    assert "legMMBtu / RK.unit.multiplier_mmbtu" in html
    # Direction is read off the EARLIER delivery month, not off the A/B label.
    assert "const earlier = am <= bm ? am : bm" in html
    assert 'id="risk"' in html


def test_the_risk_panel_names_the_synthetic_market_input_without_mislabelling_output(
    payload, html
):
    """A stress number computed on fabricated prices must not read as measured,
    and the risk model's own output must not be stamped SYNTHETIC."""
    risk = payload["risk"]
    assert risk["run"]["market_input_source"] == "SYNTHETIC"
    assert risk["run"]["source"].startswith("RISK MODEL OUTPUT")
    assert "SYNTHETIC" not in risk["run"]["source"].split("applied to")[0]
    assert risk["scenario_source"].startswith("PRICING MODEL OUTPUT")
    # Both labels reach the page verbatim, and the page says which prices are
    # fabricated and which numbers are model output.
    assert esc_in(risk["run"]["source"], html)
    assert esc_in(risk["scenario_source"], html)
    assert "market prices it ran on are SYNTHETIC" in html
    # The covariance sigma is the one figure that depends on those prices, and
    # the page has to say so where it appears.
    sigma = risk["per_unit"]["one_day_sigma_usd"]
    assert sigma["n"] == len(_generated("risk/risk_summary.csv"))
    assert sigma["observations_min"] >= 1
    assert sigma["note"]
    assert "computed on the SYNTHETIC price series" in html


def esc_in(text: str, html: str) -> bool:
    """The page escapes `&` and `<` before printing a provenance label."""
    return text.replace("&", "&amp;").replace("<", "&lt;") in html


def test_the_risk_panel_does_not_imply_more_confidence_than_section_9_allows(html):
    """The shocks ARE this model's measured error, so the panel has to repeat
    that the model loses to the forward rather than stand on its own.

    Apostrophe-free phrases on purpose: the page's JS escapes `'` as `\\'`,
    so a quoted phrase would never match the generated file.
    """
    assert "measured out-of-sample error of a model that is not validated" in html
    assert "the same bad forecast, read as a shock" in html
    # And the figures it compares itself against are the generated ones.
    assert "section 9" in html


def test_the_default_notional_is_the_size_the_risk_run_approved(payload, html):
    """The default used to be 10,000 MMBtu/d on each leg, which over leg A's
    delivery days is about 124 spread units -- roughly 310% of the per-trade
    stress budget and 103% of the whole book's. The panel reported that breach
    correctly, and a default that is over-limit is still wrong.

    IT IS `max_units`, NOT `risk_permitted_units`. The first version of this
    default used the permitted size, which is 46 units here while the desk's
    target is 40. The risk model treats that target as a ceiling and approves
    `min(risk-permitted, desk target)`, so the page opened on a size the run
    would have refused, and the panel's own table read "YOUR position 45.99"
    above "Risk model approved 40" at 99.8% of the per-trade budget -- which
    reads as a near-breach, the exact misreading trading/INTEGRATION.md warns
    against. The approved size is the only one that is inside every dollar limit
    AND inside the desk's instruction.

    Derived from the same generated artefacts the panel reads, so a rebuild after
    a budget change moves the default with it.
    """
    risk = payload["risk"]
    assert risk["available"] is True, risk.get("unavailable")
    match = re.search(r'id="notional"[^>]*value="(\d+)"', html)
    assert match, "the notional input no longer carries a default value"
    default = int(match.group(1))
    assert default == payload["default_notional_mmbtu_per_day"]

    # Leg A defaults to the first published month, so that is the day count the
    # page converts with.
    month = payload["months"][0]
    assert f'new Option(m, m, i===0, i===0)' in html
    days = payload["days"][month]
    multiplier = risk["unit"]["multiplier_mmbtu"]
    units = default * days / multiplier
    approved = risk["sizing"]["approved_units"]

    # It IS the approved size, floored into whole MMBtu/d: inside it, and within
    # one spread unit of it, so it is not merely some small safe number.
    assert units <= approved
    assert units > approved - 1
    # The approved size is what the model would sign, so it is at or below BOTH
    # ceilings the run published.
    assert approved == min(risk["sizing"]["risk_permitted_units"],
                           risk["sizing"]["desk_target_units"])
    assert units <= risk["sizing"]["risk_permitted_units"]
    assert units <= risk["sizing"]["desk_target_units"]

    # And every dollar limit the run recorded passes at that default, with room.
    limits = {limit["name"]: limit["limit_usd"] for limit in risk["limits"]}
    worst = units * risk["per_unit"]["published"]
    assert worst <= limits["per_trade_stress_loss"]
    assert worst <= limits["portfolio_stress_loss"]
    assert units * risk["per_unit"]["margin_usd"] <= limits["assumed_margin"]
    # Not opening at what looks like a near-breach: the permitted size would.
    assert worst / limits["per_trade_stress_loss"] < 0.95

    # The old default really was over the per-trade limit, which is why it moved.
    assert 10_000 * days / multiplier > risk["sizing"]["risk_permitted_units"]


def test_the_default_notional_is_not_typed_and_follows_the_artefacts(
    monkeypatch, tmp_path, payload
):
    """Halve the approved size in the artefact and the default halves with it.

    Aimed at the ratio rather than at today's value, so it stays true whatever
    the budget and the desk's target happen to be.
    """
    import shutil

    import pandas as pd

    for key, path in build.RISK_FILES.items():
        copy = tmp_path / path.name
        shutil.copy(path, copy)
        monkeypatch.setitem(build.RISK_FILES, key, copy)

    summary_path = build.RISK_FILES["summary"]
    banner = summary_path.read_text(encoding="utf-8-sig").splitlines()[0]
    summary = pd.read_csv(
        summary_path, comment="#", encoding="utf-8-sig", keep_default_na=False,
        na_values=[""],
    )
    halved = int(payload["risk"]["sizing"]["approved_units"] // 2)
    summary["max_units"] = halved
    summary_path.write_text(
        banner + "\n" + summary.to_csv(index=False), encoding="utf-8"
    )

    moved = build.load_risk()
    assert moved["sizing"]["approved_units"] == halved
    before = build.default_notional_mmbtu_per_day(payload["risk"], payload["days"],
                                                  payload["months"])
    after = build.default_notional_mmbtu_per_day(moved, payload["days"],
                                                 payload["months"])
    assert after < before
    assert after == pytest.approx(before // 2, abs=1)
    # Moving the PERMITTED size alone must not move the default, because the
    # desk's target is the lower ceiling and the default follows the approval.
    permitted_only = dict(payload["risk"],
                          sizing=dict(payload["risk"]["sizing"],
                                      risk_permitted_units=10_000))
    assert build.default_notional_mmbtu_per_day(
        permitted_only, payload["days"], payload["months"]) == before
    # No approved size at all means no suggested position size.
    assert build.default_notional_mmbtu_per_day(
        {"available": False}, payload["days"], payload["months"]
    ) == build.UNRISKED_FALLBACK_NOTIONAL_MMBTU_PER_DAY


def test_the_dashboard_never_imports_the_risk_components_settings(payload):
    """The panel reads only GENERATED artefacts, never `step00_settings`.

    That is what lets the loss budgets be rewritten in `trading/` and picked up
    by the next build of this page with no edit on this side -- and it keeps a
    pricing page from depending on a trading module's import-time file I/O. The
    default notional is derived the same way, from `risk_summary.csv`, not by
    importing TARGET_LEG_MMBTU.
    """
    source = (HERE.parent / "build.py").read_text(encoding="utf-8")
    # Naming the module in a comment is fine and useful; importing it is not.
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith(("import ", "from ")):
            for forbidden in ("step00_settings", "waha_spread_system", "src",
                              "pricing_bridge"):
                assert forbidden not in stripped, stripped
    # Nor may it reach the risk component's constants by any other route. It does
    # put its OWN pricing source folders on sys.path; none of them is in trading/.
    for forbidden in ("TARGET_LEG_MMBTU", "PER_TRADE_LOSS_BUDGET_FRACTION"):
        assert forbidden not in source, forbidden
    for line in source.splitlines():
        if "sys.path" in line:
            assert "TRADING" not in line and "trading" not in line, line
    assert not [name for name in sys.modules if "step00_settings" in name]
    # Only the generated artefacts are named as inputs.
    for path in build.RISK_FILES.values():
        assert "output" in path.parts, path
