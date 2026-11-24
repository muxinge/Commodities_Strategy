"""The written record of the risk/pricing integration: trading/INTEGRATION.md.

This used to assert only that three section headings and six constant NAMES
appear, so not one numeric claim in the note was tested -- and the note carried
two figures that do not derive (a 12-row stress table that has 13 rows, and a
$258.95 cost split that is $259.00) plus two that no code at HEAD can produce.

Every figure pinned below is RECOMPUTED here from settings, from the pricing
bridge, or from the run's own artefacts, and then looked for in the note. A
typed number that drifts away from its source fails.
"""

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = REPO_ROOT / "trading" / "waha_spread_system"
for entry in (str(REPO_ROOT), str(REPO_ROOT / "trading")):
    if entry not in sys.path:
        sys.path.append(entry)
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

import pricing_bridge as bridge  # noqa: E402

from src import step00_settings as S  # noqa: E402
from src import step01_helpers as H  # noqa: E402

NOTE = REPO_ROOT / "trading" / "INTEGRATION.md"


def _note() -> str:
    return NOTE.read_text(encoding="utf-8")


def _sizing() -> dict:
    """Recompute the sizing chain the note describes, from HEAD."""
    stats = bridge.measured_error_stats(S.PRICING_FORECAST_MODEL)
    price_part = stats["spread_max_abs_usd_per_mmbtu"] * S.CONTRACT_MULTIPLIER_MMBTU
    cost_part = S.ROUND_TRIP_COST_USD_PER_MMBTU * S.CONTRACT_MULTIPLIER_MMBTU
    loss_per_unit = price_part + cost_part
    risk_permitted = H.maximum_units(S.PER_TRADE_LOSS_BUDGET_USD, loss_per_unit)
    units = min(risk_permitted, H.desk_target_units(S.CONTRACT_MULTIPLIER_MMBTU))
    stress_at_size = units * loss_per_unit
    return {"price_part": price_part, "cost_part": cost_part,
            "loss_per_unit": loss_per_unit, "units": units,
            "stress_at_size": stress_at_size,
            "margin_at_size": units * S.MARGIN_PER_SPREAD_USD,
            "stress_rows": len(bridge.stress_scenarios_from_measured_error(
                S.PRICING_FORECAST_MODEL))}


def test_the_integration_note_lists_every_change():
    text = _note()
    for required in ("DELETED", "CONFLICT", "ASSUMPTION CHANGED"):
        assert required in text
    for constant in ("PER_TRADE_LOSS_BUDGET_USD", "PORTFOLIO_STRESS_BUDGET_USD",
                     "MAX_CONCURRENT_POSITIONS", "MAX_CONTRACTS_PER_DELIVERY_MONTH",
                     "ROUND_TRIP_COST_USD_PER_MMBTU", "COMMISSION_PER_CONTRACT_SIDE_USD"):
        assert constant in text


# ---- Finding K: two typed figures that do not derive ----
def test_the_stress_table_row_count_in_the_note_is_the_real_one():
    """The note said 12 rows. The table has 13: the liquidation-cost rows were
    mirrored both ways in fb5491e and the count was not updated with them."""
    sizing = _sizing()
    assert sizing["stress_rows"] == 13
    assert f"{sizing['stress_rows']}-row" in _note()
    assert "12-row" not in _note()


def test_the_cost_split_in_the_note_adds_up():
    """As printed, 7,333.60 + 258.95 = 7,592.55, not the 7,592.61 on the next
    line. 0.1036 * 2,500 is exactly 259.00."""
    sizing = _sizing()
    text = _note()
    assert sizing["cost_part"] == pytest.approx(259.00)
    assert f"{sizing['price_part']:,.2f}" in text, f"{sizing['price_part']:,.2f}"
    assert f"{sizing['cost_part']:,.2f}" in text
    assert f"{sizing['loss_per_unit']:,.2f}" in text
    assert f"{sizing['price_part']:,.2f}" != "7,333.60"
    assert "258.95" not in text
    # and the split must actually reconcile
    assert sizing["price_part"] + sizing["cost_part"] == pytest.approx(sizing["loss_per_unit"])


# ---- Finding D: the note named the wrong binding risk limit ----
def test_the_note_names_the_constraint_that_actually_binds():
    """The note has to print what each dollar limit actually runs at, recomputed.

    The budgets are a stated share of CAPITAL_USD, set so the desk's target is
    permitted with headroom, so `per_trade_stress_loss` runs BELOW its own budget
    on a full-size trade rather than at exactly 100.0% of it. (It sat at 100.0%
    while the budget was derived from the traded size, which is what made it
    unable to refuse anything.) What governs the approved size at this target is
    still TARGET_LEG_MMBTU, because min(risk-permitted, desk target) picks the
    target -- but the budget now has somewhere to refuse from. The portfolio budget
    the note once called "reached first" is at under a third on a sized trade, as
    it was at 13 units. A risk officer who doubled it would still get nothing."""
    sizing = _sizing()
    text = _note()
    per_trade = 100 * sizing["stress_at_size"] / S.PER_TRADE_LOSS_BUDGET_USD
    portfolio = 100 * sizing["stress_at_size"] / S.PORTFOLIO_STRESS_BUDGET_USD
    margin = 100 * sizing["margin_at_size"] / S.MARGIN_BUDGET_USD
    for utilisation in (per_trade, portfolio, margin):
        assert f"{utilisation:.1f}%" in text, f"{utilisation:.1f}%"
    assert "reached first on every sized trade" not in text
    # the constant a reader must change to change size has to be named as such
    binding = text.split("binding")[1] if "binding" in text else ""
    assert "PER_TRADE_LOSS_BUDGET" in text
    assert f"{sizing['units']} units" in text or f"**{sizing['units']}\nunits**" in text
    # The claim that killed the limit must not be in the note any more.
    for inert in ("can no longer reject a full-size trade",
                  "neither can ever bind on a full-size trade",
                  "a restatement of the size rather"):
        assert inert not in text, inert


# ---- The defect this change fixes: a budget that could not refuse anything ----
def test_the_note_shows_the_budget_is_an_appetite_that_can_refuse():
    """The note has to print the budget, its capital share, the size it permits and
    the headroom over the desk's target -- all recomputed here, none typed there.

    While `PER_TRADE_LOSS_BUDGET_USD` was `TARGET_SPREAD_UNITS *
    WORST_STRESS_LOSS_PER_UNIT_USD` the note correctly reported that the budget
    could not refuse a full-size trade at any target. That is no longer true and
    the note must not still say it; the figures below are what replaces it."""
    text = _note()
    per_unit = S.WORST_STRESS_LOSS_PER_UNIT_USD
    permitted = H.maximum_units(S.PER_TRADE_LOSS_BUDGET_USD, per_unit)
    assert permitted > S.TARGET_SPREAD_UNITS
    for figure in (f"{S.PER_TRADE_LOSS_BUDGET_FRACTION:.3f}",
                   f"{S.PER_TRADE_LOSS_BUDGET_USD:,.2f}",
                   f"{S.PORTFOLIO_STRESS_BUDGET_FRACTION:.3f}",
                   f"{S.PORTFOLIO_STRESS_BUDGET_USD:,.2f}",
                   f"{S.TARGET_POSITION_STRESS_LOSS_USD:,.2f}",
                   f"{100 * S.TARGET_POSITION_STRESS_SHARE_OF_CAPITAL:.2f}%",
                   f"{100 * S.PER_TRADE_LOSS_BUDGET_FRACTION:.1f}%",
                   f"{100 * S.PORTFOLIO_STRESS_BUDGET_FRACTION:.1f}%",
                   f"{permitted} spread units",
                   f"{permitted * S.CONTRACT_MULTIPLIER_MMBTU:,} MMBtu",
                   f"{H.maximum_units(S.PORTFOLIO_STRESS_BUDGET_USD, per_unit)} spread units"):
        assert figure in text, figure


def test_the_note_tabulates_what_each_setting_of_the_dial_costs():
    """The desk trades 99,999-999,999 MMBtu per leg and the budget fraction is the
    dial that decides how much of that range is reachable. Every cell of that table
    is recomputed here: spread units, the worst stress loss at that size, that loss
    as a share of CAPITAL_USD, and the smallest fraction that would permit it."""
    import math

    text = _note()
    per_unit = S.WORST_STRESS_LOSS_PER_UNIT_USD
    step = 0.005
    for leg_mmbtu in (100_000, 250_000, 500_000, 999_999):
        units = int(leg_mmbtu // S.CONTRACT_MULTIPLIER_MMBTU)
        loss = units * per_unit
        required = loss / S.CAPITAL_USD
        dial = math.ceil(required / step) * step
        # The rounded-up dial really does permit the size it is quoted against.
        assert H.maximum_units(dial * S.CAPITAL_USD, per_unit) >= units
        for figure in (f"{leg_mmbtu:,}", f"| {units} |", f"{loss:,.2f}",
                       f"{100 * required:.2f}%", f"{required:.6f}", f"{dial:.3f}"):
            assert figure in text, (leg_mmbtu, figure)
    # The top of the range is roughly 30% of capital on ONE position, and the note
    # must say so in words as well as in the table.
    top_units = int(S.MAX_TRADED_LEG_MMBTU // S.CONTRACT_MULTIPLIER_MMBTU)
    top_required = top_units * per_unit / S.CAPITAL_USD
    top_share = round(100 * top_required)
    assert f"{top_share}% of capital" in text, f"{top_share}% of capital"
    # ... and what three of those at once would need of the whole-book appetite.
    whole_book = 100 * S.CONCURRENT_FULL_SIZE_POSITIONS * top_required
    assert f"{whole_book:.2f}% of capital" in text, f"{whole_book:.2f}% of capital"
    assert "risk-appetite decision" in text
    # And the dial itself has to be named as the desk's, not the model's.
    assert "PER_TRADE_LOSS_BUDGET_FRACTION" in text


# ---- "Do not action": two figures no code at HEAD can produce ----
def test_the_note_quotes_only_stress_figures_that_reproduce_at_head():
    """$1,484 -> $109 were range endpoints recorded on a superseded tree and
    printed as point measurements. Swapping the measured-error stress set for the
    forecast fan at HEAD gives 7,592.61 -> 259.00 per unit, and the size the dollar
    limits alone would permit goes from 40 to 1,172 units, which this test
    recomputes."""
    text = _note()
    for unreproducible in ("1,484", "$109", "$1,484"):
        assert unreproducible not in text, unreproducible
    fan = bridge.stress_scenarios_from_pricing("2026-12", "2027-01")
    # The fan is one-sided and mostly zero, so a short calendar spread gains in
    # every scenario and the only surviving loss is the round trip.
    spread_shocks = (fan["near_month_shock_usd_per_mmbtu"]
                     - fan["far_month_shock_usd_per_mmbtu"])
    assert spread_shocks.max() <= 0, "the fan is one-sided for a short spread"
    fan_loss_per_unit = S.ROUND_TRIP_COST_USD_PER_MMBTU * S.CONTRACT_MULTIPLIER_MMBTU
    assert f"{fan_loss_per_unit:,.2f}" in text
    fan_units = H.maximum_units(S.PER_TRADE_LOSS_BUDGET_USD, fan_loss_per_unit)
    assert f"{fan_units:,}" in text, f"{fan_units:,}"


def test_the_note_reports_the_bridges_actual_size():
    """A line count typed once is a line count that goes stale on the next edit."""
    lines = len((REPO_ROOT / "trading" / "pricing_bridge.py").read_text(
        encoding="utf-8").splitlines())
    assert f"{lines} lines" in _note(), f"{lines} lines"


# ---- Finding F: the ledger's sign change, and a false claim ----
def test_the_note_does_not_claim_the_systematic_model_produced_no_trade():
    """FALSE as written: 46 candidates clear the threshold and risk approves 13
    units each. The shadow books are empty because the test window contains 0
    signals. Someone who believed the note would lower SIGNAL_SCORE_THRESHOLD and
    nothing would change."""
    text = _note()
    assert "has not yet produced a trade under its own threshold" not in text
    assert "SIGNAL_SCORE_THRESHOLD" in text
    assert "0 signals" in text or "no signals" in text.lower()


def test_the_notes_ledger_figures_match_the_run():
    """The only non-zero book went from 48 trades / +$38,641.18 at the merge base
    to 11 / -$1,897.53 here, because most decisions now find nothing to act on.
    The note stated the result without the cause."""
    folder = PACKAGE_ROOT / "output"
    if not folder.is_dir():
        pytest.skip(f"{folder} does not exist; run `python -m src.step08_validation` "
                    "from trading/waha_spread_system to produce it.")
    text = _note()
    decisions = H.read_csv(folder / "ledger" / "decision_log.csv")
    positions = H.read_csv(folder / "ledger" / "positions.csv")
    signals = H.read_csv(folder / "signals" / "signals.csv")
    refused = int((decisions["status"] == "refused").sum())
    assert f"{refused} of {len(decisions)}" in text, f"{refused} of {len(decisions)}"
    # The note writes currency as -$1,897.53; compare on the digits.
    assert f"{positions['pnl_usd'].sum():,.2f}" in text.replace("$", "")
    assert f"{len(positions)} trades" in text
    candidates = int(signals["candidate"].sum())
    assert f"{candidates} candidates" in text, f"{candidates} candidates"
    assert f"{len(signals)}" in text


# ---- The stale-package footgun: the note stated its arithmetic backwards ----
def test_the_note_states_the_footguns_arithmetic_correctly():
    """The note said importing the stale $2,000 budget "sizes about 66 units
    instead of 13, a 5x over-size". A smaller budget sizes FEWER units, so that
    cannot happen in either direction: against the measured $7,592.61 per unit the
    stale budget sizes 0 and risk refuses the trade. 66 is a LIVE budget over a
    STALE per-unit figure, and the figure is MARGIN_PER_SPREAD_USD -- an assumed
    initial margin, not a stress loss. Every figure is recomputed here."""
    text = _note()
    measured = _sizing()["loss_per_unit"]
    assert H.maximum_units(2000.0, measured) == 0
    assert f"maximum_units(2000, {measured:,.2f}) = {H.maximum_units(2000.0, measured)}" in text
    for budget, per_unit in ((100_000.0, 1500.0), (100_000.0, 1600.0)):
        claim = (f"maximum_units({budget:,.0f}, {per_unit:,.0f}) = "
                 f"{H.maximum_units(budget, per_unit)}")
        assert claim.replace(",", "") in text.replace(",", ""), claim
    assert "sizes about 66 units instead of 13" not in text
    assert "a 5x over-size" not in text
    assert "MARGIN_PER_SPREAD_USD" in text
    # THE TWO FIGURES ARE NOT THE SAME KIND OF THING, and the note's own bullets
    # say so, so the sentence introducing them must not lump them together. 1,500
    # is an assumed initial margin and no kind of stress loss; 1,600 IS a stress
    # loss, from the supplied fictional table, just not this run's measured one.
    assert "are not stress losses at all" not in text
    margin_claim = text.split("maximum_units(100,000, 1,500)")[1].split("\n-")[0]
    assert "MARGIN_PER_SPREAD_USD" in margin_claim
    assert "not a stress loss" in margin_claim or "margin" in margin_claim
    table_claim = text.split("maximum_units(100,000, 1,600)")[1].split("\n\n")[0]
    assert "fictional stress table" in table_claim


def test_the_note_does_not_claim_this_system_scores_the_forecast():
    """The out-of-sample paragraph quoted 324/9/0 evaluated forecast rows, their
    distinct-value counts and a training RMSE of 1.2173 against 0.2913. All of it
    came from step08's forecast scoring, which is deleted, so none of it can be
    recomputed at HEAD. What replaces it is the component's own published error,
    read from the bridge here."""
    text = _note()
    for gone in ("324", "1.2173", "0.2913", "4.2x", "distinct forecast values",
                 "validation at 9", "lower RMSE"):
        assert gone not in text, gone
    stats = bridge.measured_error_stats(S.PRICING_FORECAST_MODEL)
    for key in ("level_rmse_usd_per_mmbtu", "level_mae_usd_per_mmbtu",
                "level_max_abs_usd_per_mmbtu", "spread_rmse_usd_per_mmbtu"):
        assert f"{stats[key]:,.5f}" in text, key
    assert f"{stats['n_months']} months" in text
    assert f"{stats['n_adjacent_pairs']} pairs" in text
    # and the deletion itself has to be on the record, with its artefacts named
    for retired in ("pricing_comparison.csv", "pricing_evaluation.csv",
                    "pricing_by_season.csv", "signal_buckets.csv",
                    "MIN_OBSERVATIONS_FOR_CORRELATION"):
        assert retired in text, retired
