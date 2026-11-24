"""The desk's assumptions: book size, loss budgets, removed limits, costs.

These tests bind the LIVE package, trading/waha_spread_system/src. The stale
parallel copies that used to sit at trading/src and trading/src_manual_backup are
archived under trading/_archive/, so the name `src` no longer resolves to one of
them; the path insert below plus test_the_tests_read_the_live_package keep this
file pointed at the live package, and
test_prepending_trading_to_sys_path_cannot_shadow_the_live_package is the guard
that fails if a stale copy ever becomes importable as `src` again.
"""

import inspect
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "waha_spread_system"
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))
if str(REPO_ROOT / "trading") not in sys.path:
    sys.path.append(str(REPO_ROOT / "trading"))

import pricing_bridge as bridge  # noqa: E402

from src import step00_settings as S  # noqa: E402
from src import step01_helpers as H  # noqa: E402
from src import step05_risk_model as step05  # noqa: E402


#: The pre-integration round-trip cost, $/MMBtu -- the toy flat figure the teammate's
#: model carried before the itemised build-up replaced it with 4 fills x (bid/ask 0.015 +
#: slippage 0.010 + exchange 0.0005 + brokerage 0.0004) = $0.1036.
#:
#: This was previously read out of trading/_archive/src/step00_settings.py so that it was
#: never typed here. That archive has moved to bin/, which is a recycle bin the owner may
#: empty, and a live test must not break when they do -- so the value is inlined with its
#: provenance instead. Recoverable from git history at d96dd39.
PRE_INTEGRATION_ROUND_TRIP_COST_USD_PER_MMBTU = 0.04


def pre_integration_loss_per_unit_usd() -> float:
    """Return the worst stress loss per spread unit from the PRE-INTEGRATION inputs.

    That is the supplied fictional stress table together with the toy $0.04
    round-trip cost the archived settings carry -- not this run's measured error.
    Both directions are tried, because a one-sided table is inert for one of them.
    """
    rows = H.read_csv(PACKAGE_ROOT / "data" / "synthetic" / "stress_scenarios.csv")
    cost_usd_per_mmbtu = PRE_INTEGRATION_ROUND_TRIP_COST_USD_PER_MMBTU
    losses = []
    for row in rows.to_dict("records"):
        for direction in (-1, 1):
            losses.append(H.stress_loss_per_unit_usd(
                direction, float(row["near_month_shock_usd_per_mmbtu"]),
                float(row["far_month_shock_usd_per_mmbtu"]),
                cost_usd_per_mmbtu * float(row["exit_cost_multiplier"]),
                S.CONTRACT_MULTIPLIER_MMBTU))
    return max(losses)


def test_a_smaller_budget_cannot_size_more_units():
    """THE ARITHMETIC THE FOOTGUN'S DESCRIPTION GOT BACKWARDS, pinned.

    This test file and trading/INTEGRATION.md both attributed "sizes about 66
    units" to importing the stale $2,000 per-trade budget. That is impossible:
    `maximum_units` divides a budget by a loss per unit, so a SMALLER budget sizes
    FEWER units. Against this run's measured $7,592.61 per unit the stale $2,000
    sizes 0 -- risk refuses the trade outright -- and against the pre-integration
    fictional table's own per-unit loss it sizes 1.

    Where 66 actually comes from is a LIVE dollar budget over a STALE per-unit
    figure: 100,000 / 1,500, and 1,500 is MARGIN_PER_SPREAD_USD, an assumed initial
    margin, NOT a stress loss. The pre-integration stress table's own figure is
    1,600 per unit, which sizes 62. Every number below is recomputed.
    """
    measured = 7592.606884859202
    assert H.maximum_units(2000.0, measured) == 0
    assert H.maximum_units(2000.0, pre_integration_loss_per_unit_usd()) == 1
    # Monotonic in the budget, which is the whole point.
    assert H.maximum_units(100_000.0, measured) < H.maximum_units(1_000_000.0, measured)
    # The two numbers that do produce 66 and 62, neither of them a measured stress loss.
    assert S.MARGIN_PER_SPREAD_USD == 1500.0
    assert H.maximum_units(100_000.0, S.MARGIN_PER_SPREAD_USD) == 66
    assert pre_integration_loss_per_unit_usd() == pytest.approx(1600.0)
    assert H.maximum_units(100_000.0, pre_integration_loss_per_unit_usd()) == 62


def test_prepending_trading_to_sys_path_cannot_shadow_the_live_package():
    """THE FOOTGUN THIS CLOSES. `sys.path.insert(0, "<repo>/trading")` is the entry
    you must add to import pricing_bridge, and trading/ used to hold a stale `src`
    package. That made `from src import step00_settings` resolve to the stale copy
    and return the pre-integration toy constants -- a $2,000 per-trade budget, a
    $0.04 round trip and both removed limits. Two agents on this work computed wrong
    numbers from exactly this import line.

    WHICH WAY THE ERROR RUNS. The stale $2,000 budget cannot over-size anything:
    see test_a_smaller_budget_cannot_size_more_units, which pins the arithmetic
    this docstring used to state backwards.

    The check is run in a subprocess so the import order is the real one rather
    than whatever this test session has already cached in sys.modules.
    """
    script = textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {str(PACKAGE_ROOT)!r})
        # trading/ PREPENDED, which is the dangerous order, on purpose.
        sys.path.insert(0, {str(REPO_ROOT / "trading")!r})
        from src import step00_settings as S
        print(S.__file__)
        print(S.PER_TRADE_LOSS_BUDGET_USD)
        print(hasattr(S, "MAX_CONCURRENT_POSITIONS"))
    """)
    result = subprocess.run([sys.executable, "-c", script], capture_output=True,
                            text=True, cwd=str(REPO_ROOT))
    assert result.returncode == 0, result.stderr
    resolved, budget, has_removed_limit = result.stdout.strip().splitlines()
    assert Path(resolved).resolve() == PACKAGE_ROOT / "src" / "step00_settings.py", (
        "a stale src/ package is importable as `src` again; archive it")
    # The live budget is a stated share of CAPITAL_USD, two orders of magnitude
    # above the stale copy's toy 2000.0, so the two cannot be mistaken.
    assert float(budget) == S.PER_TRADE_LOSS_BUDGET_USD != 2000.0
    assert has_removed_limit == "False", "the stale package's removed limits came back"


def test_no_stale_src_package_sits_beside_the_live_one():
    """The hazard is a stale package being importable as `src`, not where the copies
    sit. They were moved rather than deleted -- first to trading/_archive/, then to
    bin/ in the repo cleanup -- and this asserts only what matters: that no stale
    package shadows the live one. The subprocess check below is the real guard; it
    resolves `from src import step00_settings` and fails if it lands anywhere but the
    live package."""
    assert not (REPO_ROOT / "trading" / "src").exists()
    assert not (REPO_ROOT / "trading" / "src_manual_backup").exists()
    assert not (REPO_ROOT / "trading" / "_archive").exists(), (
        "the archive is back beside the live package; it belongs in bin/")


def test_the_tests_read_the_live_package():
    """A pass against an archived copy of the package would prove nothing."""
    assert Path(S.__file__).resolve() == PACKAGE_ROOT / "src" / "step00_settings.py"
    assert Path(step05.__file__).resolve() == PACKAGE_ROOT / "src" / "step05_risk_model.py"


def test_the_book_is_sized_for_ten_million():
    assert S.CAPITAL_USD == 10_000_000.0
    assert S.TARGET_LEG_MMBTU == 100_000
    assert S.TARGET_LEG_MMBTU / S.CONTRACT_MULTIPLIER_MMBTU == 40


def test_the_traded_size_is_six_figure_mmbtu_per_leg():
    """The desk's instruction: roughly 100,000 to 999,999 MMBtu per leg, i.e. 40 to
    400 contracts at 2,500 MMBtu each, with 100,000 as the current target."""
    assert S.TARGET_SPREAD_UNITS == int(S.TARGET_LEG_MMBTU / S.CONTRACT_MULTIPLIER_MMBTU) == 40
    assert 100_000 <= S.TARGET_SPREAD_UNITS * S.CONTRACT_MULTIPLIER_MMBTU <= 999_999
    assert S.MAX_TRADED_LEG_MMBTU == 999_999


def test_the_loss_budgets_are_a_stated_fraction_of_capital():
    """A RISK LIMIT THAT CANNOT BIND IS NOT A RISK LIMIT.

    Two wrong versions preceded this one. The first was `0.01 * CAPITAL_USD`, which
    sized `min(100,000 / 7,592.61, 40) = min(13, 40) = 13` units = 32,500 MMBtu per
    leg -- five figures against a six-figure instruction. The second DERIVED the
    budget from the traded size, `TARGET_SPREAD_UNITS *
    WORST_STRESS_LOSS_PER_UNIT_USD`, with the portfolio budget three times that.
    Both then scaled with size, so `position_stress_loss <= budget` read `X <= X`
    for a full-size position and neither budget could refuse a full-size trade at
    ANY target. That is the defect this test and
    test_each_loss_budget_can_refuse_a_trade exist to keep out.

    Both budgets are a stated share of CAPITAL_USD -- a risk APPETITE, which the
    desk owns and which does not move when the traded size moves. The target's own
    stress loss is reported beside it, as a measured consequence, not as the budget.
    """
    assert S.PER_TRADE_LOSS_BUDGET_USD == pytest.approx(
        S.PER_TRADE_LOSS_BUDGET_FRACTION * S.CAPITAL_USD)
    assert S.PORTFOLIO_STRESS_BUDGET_USD == pytest.approx(
        S.PORTFOLIO_STRESS_BUDGET_FRACTION * S.CAPITAL_USD)
    # The portfolio fraction is the per-trade appetite times a stated number of
    # concurrent full-size positions, so one dial moves both.
    assert S.CONCURRENT_FULL_SIZE_POSITIONS == 3
    assert S.PORTFOLIO_STRESS_BUDGET_FRACTION == pytest.approx(
        S.CONCURRENT_FULL_SIZE_POSITIONS * S.PER_TRADE_LOSS_BUDGET_FRACTION)
    # Capital is unchanged, and the budget is NOT the position's own stress loss.
    assert S.CAPITAL_USD == 10_000_000.0
    assert S.TARGET_POSITION_STRESS_LOSS_USD == pytest.approx(
        S.TARGET_SPREAD_UNITS * S.WORST_STRESS_LOSS_PER_UNIT_USD)
    assert S.PER_TRADE_LOSS_BUDGET_USD != pytest.approx(
        S.TARGET_POSITION_STRESS_LOSS_USD), (
        "the budget equals the full-size stress loss again, so `X <= X` is back")
    assert S.PORTFOLIO_STRESS_BUDGET_USD != pytest.approx(
        S.CONCURRENT_FULL_SIZE_POSITIONS * S.TARGET_POSITION_STRESS_LOSS_USD)
    # A budget derived from the size would move when the size moved. These do not:
    # editing TARGET_LEG_MMBTU cannot touch either dollar budget.
    source = Path(S.__file__).read_text(encoding="utf-8")
    for line in source.splitlines():
        if line.startswith(("PER_TRADE_LOSS_BUDGET_USD", "PORTFOLIO_STRESS_BUDGET_USD",
                            "PER_TRADE_LOSS_BUDGET_FRACTION")):
            assert "TARGET_SPREAD_UNITS" not in line, line
            assert "WORST_STRESS_LOSS_PER_UNIT_USD" not in line, line


def test_each_loss_budget_can_refuse_a_trade():
    """THE WHOLE POINT OF THE CHANGE, pinned behaviourally.

    When both budgets were derived from the traded size they were descriptive
    labels, not limits: the per-trade check was `X <= X` at full size and the
    portfolio check was a third used whatever the target. Only MARGIN_BUDGET_USD
    could refuse anything. Each budget must have an edge, and the edge has to be
    where the budget puts it.

    Every size below is COMPUTED from the live budget and the measured per-unit
    loss, so this keeps working when the desk moves its appetite.
    """
    per_unit = S.WORST_STRESS_LOSS_PER_UNIT_USD
    quiet_book = {"portfolio_stress_loss_usd": 0.0, "margin_usd": 0.0}

    # ---- the per-trade budget refuses one unit above what it permits ----
    permitted = H.maximum_units(S.PER_TRADE_LOSS_BUDGET_USD, per_unit)
    assert permitted >= S.TARGET_SPREAD_UNITS, "the desk's target must be reachable"
    for units, expected in ((permitted, True), (permitted + 1, False)):
        row = next(check for check in step05.limit_checks(
            {"recommendation_id": "R1"}, quiet_book, units, per_unit,
            pd.Timestamp("2024-06-03"))
            if check["limit_name"] == "per_trade_stress_loss")
        assert row["passed"] is expected, units
        assert row["limit_value"] == pytest.approx(S.PER_TRADE_LOSS_BUDGET_USD)

    # ---- the whole-book budget refuses one unit above what IT permits ----
    book_units = H.maximum_units(S.PORTFOLIO_STRESS_BUDGET_USD, per_unit)
    assert book_units > permitted, "the book budget must hold more than one trade"
    for units, expected in ((book_units, True), (book_units + 1, False)):
        metrics = {"portfolio_stress_loss_usd": units * per_unit, "margin_usd": 0.0}
        assert step05.portfolio_limits_pass(metrics) is expected, units

    # ---- and the refusal bites INSIDE the range the desk named as tradeable ----
    # 999,999 MMBtu per leg is the top of that range; this appetite refuses it, and
    # that is a risk-appetite decision rather than a model one. INTEGRATION.md
    # tabulates what each setting of the fraction permits.
    assert permitted * S.CONTRACT_MULTIPLIER_MMBTU < S.MAX_TRADED_LEG_MMBTU
    top_of_range_units = int(S.MAX_TRADED_LEG_MMBTU // S.CONTRACT_MULTIPLIER_MMBTU)
    row = next(check for check in step05.limit_checks(
        {"recommendation_id": "R1"}, quiet_book, top_of_range_units, per_unit,
        pd.Timestamp("2024-06-03")) if check["limit_name"] == "per_trade_stress_loss")
    assert row["passed"] is False


def _settings_with_target(leg_mmbtu: int) -> dict:
    """Execute the LIVE settings source with exactly one edit: the target leg size.

    The defect this guards against lived at import time -- the budget was computed
    from `TARGET_SPREAD_UNITS` as the module loaded -- so monkeypatching a loaded
    module cannot reproduce it and nor can any runtime call. The source is executed
    in a fresh namespace instead, which is the only way to see what the budget
    would be at a different target.
    """
    path = Path(S.__file__)
    patched, count = re.subn(r"^TARGET_LEG_MMBTU = .*$", f"TARGET_LEG_MMBTU = {leg_mmbtu}",
                             path.read_text(encoding="utf-8"), flags=re.MULTILINE)
    assert count == 1, "TARGET_LEG_MMBTU is no longer one top-level assignment"
    namespace = {"__file__": str(path), "__name__": "patched_step00_settings"}
    exec(compile(patched, str(path), "exec"), namespace)  # noqa: S102
    return namespace


def test_moving_the_desks_target_cannot_move_the_loss_budgets():
    """THE TEST THAT CATCHES THE DEFECT, which the refusal test above cannot.

    With `PER_TRADE_LOSS_BUDGET_USD = TARGET_SPREAD_UNITS *
    WORST_STRESS_LOSS_PER_UNIT_USD` the budget still refused 41 units at a 40-unit
    target, so "it can refuse something" was true and useless: raise the target and
    the budget rose with it, so a full-size trade was permitted at EVERY target and
    the check read `X <= X`. A risk appetite that moves when the position moves is
    not an appetite.

    So this runs the live settings at the bottom and the top of the desk's own
    stated range and requires both dollar budgets to come out identical -- and
    requires that at the top of the range the per-trade budget REFUSES the full
    size, which is what it means for a limit to bind.
    """
    small = _settings_with_target(S.TARGET_LEG_MMBTU)
    big = _settings_with_target(S.MAX_TRADED_LEG_MMBTU)
    assert small["TARGET_SPREAD_UNITS"] < big["TARGET_SPREAD_UNITS"]
    for name in ("PER_TRADE_LOSS_BUDGET_USD", "PORTFOLIO_STRESS_BUDGET_USD"):
        assert small[name] == pytest.approx(big[name]), name
        assert small[name] == pytest.approx(getattr(S, name)), name
    # Ten times the size, the same appetite, and the appetite therefore refuses.
    permitted_at_top = H.maximum_units(big["PER_TRADE_LOSS_BUDGET_USD"],
                                       S.WORST_STRESS_LOSS_PER_UNIT_USD)
    assert permitted_at_top < big["TARGET_SPREAD_UNITS"]
    # The stop budget is a capital fraction too, so it does not move either.
    assert small["POSITION_STOP_BUDGET_USD"] == pytest.approx(
        big["POSITION_STOP_BUDGET_USD"]) == pytest.approx(S.POSITION_STOP_BUDGET_USD)


def test_the_per_unit_stress_loss_in_settings_is_the_one_risk_measures():
    """TWO FORMULAS, ONE NUMBER. The bridge aggregates the worst case over the
    measured stress table so that settings can derive a budget without importing the
    trading package (which would cycle). This pins that aggregate to the production
    formula the risk model actually charges, over the live table and both trade
    directions, so the two cannot drift apart."""
    frame = bridge.stress_scenarios_from_measured_error(S.PRICING_FORECAST_MODEL)
    worst = max(
        H.stress_loss_per_unit_usd(
            direction, float(row["near_month_shock_usd_per_mmbtu"]),
            float(row["far_month_shock_usd_per_mmbtu"]),
            S.ROUND_TRIP_COST_USD_PER_MMBTU * float(row["exit_cost_multiplier"]),
            S.CONTRACT_MULTIPLIER_MMBTU)
        for row in frame.to_dict("records") for direction in (-1, 1))
    assert S.WORST_STRESS_LOSS_PER_UNIT_USD == worst
    assert worst == pytest.approx(7592.61, abs=0.005)


def test_the_budget_permits_the_desks_target_with_headroom():
    """The consequence the desk asked for, WITHOUT making the budget inert.

    The default appetite is set so the current target of 100,000 MMBtu per leg is
    permitted and something materially larger is not. Sizing stays
    min(risk-permitted, desk target), so what governs the approved size at this
    target is still TARGET_LEG_MMBTU -- but the budget is now strictly above the
    target's stress loss rather than equal to it, so it has somewhere to refuse
    from. No figure here is typed."""
    permitted = H.maximum_units(S.PER_TRADE_LOSS_BUDGET_USD, S.WORST_STRESS_LOSS_PER_UNIT_USD)
    assert permitted > S.TARGET_SPREAD_UNITS, "a tie is the `X <= X` defect"
    assert permitted < 2 * S.TARGET_SPREAD_UNITS, "the headroom must stay modest"
    assert min(permitted, H.desk_target_units(S.CONTRACT_MULTIPLIER_MMBTU)) == (
        S.TARGET_SPREAD_UNITS)
    # The appetite is stated as a share of capital and sits above the measured
    # share the target itself puts at stress.
    assert S.TARGET_POSITION_STRESS_SHARE_OF_CAPITAL == pytest.approx(
        S.TARGET_POSITION_STRESS_LOSS_USD / S.CAPITAL_USD)
    assert (S.TARGET_POSITION_STRESS_SHARE_OF_CAPITAL
            < S.PER_TRADE_LOSS_BUDGET_FRACTION)


def test_no_module_still_describes_the_budget_as_following_the_trade_size():
    """PROSE CONTRADICTING CODE is the recurrent defect in this work, so it gets a
    test rather than a proofread.

    While `PER_TRADE_LOSS_BUDGET_USD` was `TARGET_SPREAD_UNITS *
    WORST_STRESS_LOSS_PER_UNIT_USD`, six modules acquired a docstring or comment
    saying the budget IS a full-size position's own stress loss, that it follows
    the traded size, or that `min(risk-permitted, desk target)` is an equality on
    every candidate. None of that is true of a capital fraction, and a reader who
    believes it will not expect the limit to refuse anything -- which is exactly
    how the defect survived review once already.
    """
    files = [Path(S.__file__), Path(H.__file__), Path(step05.__file__),
             PACKAGE_ROOT / "src" / "step06_recommendations.py",
             PACKAGE_ROOT / "src" / "step07_paper_ledger.py",
             REPO_ROOT / "trading" / "pricing_bridge.py"]
    stale = ("follows the trade size",
             "follow the trade size",
             "loss budgets are derived from the size",
             "an equality on every candidate",
             "budget IS the target position",
             "this position's own worst",
             "a full-size position's own stress loss, and a stop")
    for path in files:
        assert path.exists(), path
        text = path.read_text(encoding="utf-8")
        for phrase in stale:
            assert phrase not in text, (path.name, phrase)
    # And the claim that the budget cannot reduce a trade below the target, which
    # was only true because the budget equalled the target's own stress loss.
    assert "can therefore no longer REDUCE a trade" not in Path(step05.__file__).read_text(
        encoding="utf-8")


def test_the_two_removed_limits_are_gone_everywhere():
    """Not merely unused -- absent. A limit left defined is a limit
    somebody re-enables by accident."""
    assert not hasattr(S, "MAX_CONCURRENT_POSITIONS")
    assert not hasattr(S, "MAX_CONTRACTS_PER_DELIVERY_MONTH")
    risk = inspect.getsource(step05)
    assert "MAX_CONCURRENT_POSITIONS" not in risk
    assert "MAX_CONTRACTS_PER_DELIVERY_MONTH" not in risk


def test_the_removed_limits_leave_no_rows_in_limit_checks():
    """limit_checks is the audit table a human reads; a deleted limit must not
    still appear there as a passed check."""
    source = inspect.getsource(step05.limit_checks)
    assert "delivery_month_concentration" not in source
    assert "concurrent_positions" not in source
    assert "per_trade_stress_loss" in source


def test_limit_checks_now_emits_only_dollar_limits():
    """Behavioural companion to the source check above: the audit table a human
    signs off on must contain the three USD limits and nothing counting contracts."""
    metrics = {"portfolio_stress_loss_usd": 1000.0, "margin_usd": 1500.0,
               "max_month_contracts": 999.0, "open_positions_count": 99}
    rows = step05.limit_checks({"recommendation_id": "R1"}, metrics, 2, 100.0,
                               pd.Timestamp("2024-06-03"))
    assert [row["limit_name"] for row in rows] == ["per_trade_stress_loss",
                                                   "portfolio_stress_loss", "assumed_margin"]
    assert {row["units"] for row in rows} == {"USD"}
    assert all(row["passed"] for row in rows)


def test_the_round_trip_cost_is_conservative_and_itemised():
    """No intraday Waha quote exists to calibrate against, so the cost is
    an assumption and must be built from named parts rather than one
    number. Four fills on a two-leg round trip."""
    assert S.ROUND_TRIP_COST_USD_PER_MMBTU >= 0.08
    for part in ("BID_ASK", "SLIPPAGE", "EXCHANGE", "BROKERAGE"):
        assert any(part in name for name in dir(S))


def test_the_round_trip_cost_is_the_sum_of_its_parts_times_four_fills():
    """Derived, never retyped: editing one component must move the total."""
    per_fill = (S.BID_ASK_COST_USD_PER_MMBTU + S.SLIPPAGE_COST_USD_PER_MMBTU
                + S.EXCHANGE_FEE_USD_PER_MMBTU + S.BROKERAGE_FEE_USD_PER_MMBTU)
    assert S.ROUND_TRIP_COST_USD_PER_MMBTU == pytest.approx(S.FILLS_PER_ROUND_TRIP * per_fill)
    assert S.FILLS_PER_ROUND_TRIP == 4


def test_commission_is_no_longer_zero():
    """Zero was flagged UNVERIFIED in the original and is not conservative."""
    assert S.COMMISSION_PER_CONTRACT_SIDE_USD > 0.0


# ---- Finding G: a per-position stop that can never fire ----
def test_the_open_loss_stop_scales_with_the_position_size():
    """The stop was a FLAT PER_TRADE_LOSS_BUDGET_USD whatever the size, and that
    number moved $2,000 -> $100,000. A 1-unit spread's worst measured stress loss
    is $7,592.61, so the flat stop was unreachable below 13 units -- i.e. for all
    11 positions in the ledger. It is now a stop budget spread over the desk's
    target size, so it scales with units and is reachable at any size.

    IT IS NO LONGER THE LOSS BUDGET. The loss budget is the desk's stated risk
    appetite and sits ABOVE a full-size position's own stress loss, which a stop
    must sit BELOW to be a stop. The stop therefore has its own constant at the rate
    it already had: $2,500 per spread unit, which is still exactly
    POSITION_STOP_BUDGET_USD at full size.

    THE LEVEL IS NOT CHOSEN HERE. Only the proportionality and the separation are.
    How tight the stop should be is an unset policy question for the desk."""
    target_units = S.TARGET_SPREAD_UNITS
    full_size = H.position_loss_stop_usd(target_units, S.CONTRACT_MULTIPLIER_MMBTU)
    assert full_size == pytest.approx(S.POSITION_STOP_BUDGET_USD), (
        "full-size behaviour must stay equivalent to the flat stop")
    # Proportional, and strictly monotonic in size.
    one = H.position_loss_stop_usd(1, S.CONTRACT_MULTIPLIER_MMBTU)
    assert one == pytest.approx(S.POSITION_STOP_BUDGET_USD / target_units)
    assert one == pytest.approx(2500.0), "the per-unit rate is unchanged"
    assert H.position_loss_stop_usd(13, S.CONTRACT_MULTIPLIER_MMBTU) == pytest.approx(13 * one)
    assert one < H.position_loss_stop_usd(5, S.CONTRACT_MULTIPLIER_MMBTU) < full_size
    # The stop budget still caps an oversized position, as the flat stop did.
    assert H.position_loss_stop_usd(400, S.CONTRACT_MULTIPLIER_MMBTU) == pytest.approx(
        S.POSITION_STOP_BUDGET_USD)
    # An unusable contract size blocks rather than implying an unlimited stop.
    assert H.position_loss_stop_usd(10, 0) == 0.0


def test_the_stop_sits_below_the_loss_budget_it_used_to_be():
    """A stop at or above the position's own worst stress loss cannot fire before
    the loss budget is exhausted, which is the defect that made the old flat stop
    inert. At every size the stop is strictly below the stress loss it guards."""
    assert S.POSITION_STOP_BUDGET_USD == pytest.approx(0.01 * S.CAPITAL_USD)
    assert S.POSITION_STOP_BUDGET_USD < S.PER_TRADE_LOSS_BUDGET_USD
    for units in (1, 5, 13, S.TARGET_SPREAD_UNITS):
        stop = H.position_loss_stop_usd(units, S.CONTRACT_MULTIPLIER_MMBTU)
        assert 0 < stop < units * S.WORST_STRESS_LOSS_PER_UNIT_USD, units


def test_the_ledger_exits_on_the_positions_own_stop_not_the_flat_budget():
    """Behavioural: a 13-unit position whose open loss passes its own stop must
    exit. Under the flat stop the same loss was 33% of the way to the trigger."""
    import pandas as pd
    from src import step07_paper_ledger as step07

    units = 13
    stop = H.position_loss_stop_usd(units, S.CONTRACT_MULTIPLIER_MMBTU)
    position = {"units": units, "multiplier_mmbtu": S.CONTRACT_MULTIPLIER_MMBTU,
                "direction": -1, "thesis_invalidated_at": pd.NaT,
                "expiry_exit_date": pd.Timestamp("2024-12-20"),
                "target_date": pd.Timestamp("2024-12-10"),
                "forecast_spread_usd_per_mmbtu": -0.133122}
    session = pd.Timestamp("2024-06-03")
    just_past = {"mark_pnl_usd": -(stop + 1.0), "near_price_usd_per_mmbtu": 2.0,
                 "far_price_usd_per_mmbtu": 0.1}
    assert step07.exit_reason(position, just_past, session) == "per-trade open-loss budget exceeded"
    just_inside = dict(just_past, mark_pnl_usd=-(stop - 1.0))
    assert step07.exit_reason(position, just_inside, session) == ""
    # and the same loss was nowhere near the flat stop it replaced
    assert stop < S.POSITION_STOP_BUDGET_USD < S.PER_TRADE_LOSS_BUDGET_USD


def test_the_margin_assumptions_scale_to_the_new_book():
    """A 1,500 USD per-spread assumption against a 6,000 USD budget was a
    four-spread toy book. The budget is now a stated share of capital."""
    assert S.MARGIN_BUDGET_USD == pytest.approx(S.MARGIN_BUDGET_FRACTION_OF_CAPITAL * S.CAPITAL_USD)
    target_spread_units = S.TARGET_LEG_MMBTU / S.CONTRACT_MULTIPLIER_MMBTU
    assert S.MARGIN_BUDGET_USD > target_spread_units * S.MARGIN_PER_SPREAD_USD
