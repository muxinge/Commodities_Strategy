"""
=====================================================================
step06_recommendations.py
PLAN SECTION: 7d. Human recommendation
WHAT THIS DOES: Writes a readable, dated draft for each trading candidate.
READS:  Signals, risk summaries, exact contract metadata, and market rows.
WRITES: output/recommendations/rec_<date>_<pair>.md and recommendation_index.csv
KEY FORMULA: Maximum leg MMBtu = approved spread units * MMBtu per contract.
=====================================================================
"""

from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import step00_settings as S
from src import step01_helpers as H


# ---- Step 1: Format values without hiding missing information ----
def number(value: object, decimals: int = 4) -> str:
    """Format a number for a recommendation, retaining an explicit unavailable label.
    Missing dollar risk must never be printed as a reassuring zero.
    """
    if value is None:
        return "unavailable"
    try:
        numeric_value = float(value)
    except (TypeError, ValueError):
        return "unavailable"
    if not np.isfinite(numeric_value):
        return "unavailable"
    return f"{numeric_value:,.{decimals}f}"


def timestamp(value: object) -> str:
    """Return a timestamp string or an explicit unavailable label.
    Internal timestamps are UTC; dates are not silently presented as live quotes.
    """
    if value is None or pd.isna(value):
        return "unavailable"
    return str(pd.Timestamp(value)) + " UTC"


def dated_risk_summary(signal: dict, state: dict) -> dict:
    """Select only the original decision-time assessment for this recommendation.
    Later entry rechecks cannot rewrite an earlier card with future information.
    """
    summaries = state.get("risk_summary", pd.DataFrame())
    if summaries.empty or "recommendation_id" not in summaries:
        return {"max_units": 0, "risk_reason": "Risk assessment unavailable; do not approve.", "risk_context": "unavailable"}
    match = summaries.loc[summaries["recommendation_id"] == signal["recommendation_id"]].copy()
    if "phase" in match:
        match = match.loc[match["phase"].ne("entry_recheck")]
    if "decision_date" in match:
        # NO-LOOKAHEAD: the card can use risk information only through its original decision.
        dates = pd.to_datetime(match["decision_date"])
        match = match.loc[dates <= H.decision_timestamp(signal["decision_time"])]
    if match.empty:
        return {"max_units": 0, "risk_reason": "No original decision-time risk assessment.", "risk_context": "unavailable"}
    return match.iloc[-1].to_dict()


def exact_market_rows(signal: dict, state: dict) -> list[tuple[str, pd.Series | None]]:
    """Find both original decision-date price rows with their source timestamps.
    No later price or carried-forward price is substituted into an old recommendation.
    """
    rows = []
    for key in ("near_contract_id", "far_contract_id"):
        contract_id = signal[key]
        row = H.exact_price(state["market_prices"], contract_id, pd.Timestamp(signal["decision_time"]))
        rows.append((contract_id, row))
    return rows


# ---- Step 2: Build the recommendation in the requested field order ----
def trade_and_market_sections(signal: dict, state: dict) -> list[str]:
    """Describe the exact trade, explicit buy/sell legs, and observed USD/MMBtu prices.
    Source and timestamps distinguish settlement observations from executable quotes.
    """
    near_action = "BUY" if int(signal["direction"]) == 1 else "SELL"
    far_action = "SELL" if int(signal["direction"]) == 1 else "BUY"
    lines = [f"# Waha basis calendar draft — {signal['recommendation_id']}", "",
             f"**Decision time:** {timestamp(signal['decision_time'])}", "",
             "## 1. Trade and legs", "",
             f"**Product:** WAH basis. Earlier month: {signal['near_delivery_month']}; later month: {signal['far_delivery_month']}.", "",
             f"**Legs per spread unit:** {near_action} 1 {signal['near_contract_id']}; {far_action} 1 {signal['far_contract_id']}.", "",
             "## 2. Market observation", "",
             "| Contract | Settlement, USD/MMBtu | Bid / ask, USD/MMBtu | Quote timestamp | Source |",
             "|---|---:|---:|---|---|"]
    for contract_id, row in exact_market_rows(signal, state):
        if row is None:
            lines.append(f"| {contract_id} | unavailable | unavailable | unavailable | missing valid observation |")
            continue
        bid_ask = number(row.get("bid_usd_per_mmbtu")) + " / " + number(row.get("ask_usd_per_mmbtu"))
        lines.append(f"| {contract_id} | {number(row['settle_usd_per_mmbtu'])} | {bid_ask} | {timestamp(row.get('quote_time'))} | {row['source']} |")
    lines.extend(["", f"**Current earlier-minus-later spread:** {number(signal['spread_usd_per_mmbtu'])} USD/MMBtu.", ""])
    return lines


def forecast_and_cost_sections(signal: dict) -> list[str]:
    """Explain projected spread change, uncertainty, and costs in their own units.
    The scaled forecast is not a probability, and a forecast change is not a valuation gap.
    """
    return ["## 3. Forecast and signal", "",
            f"**Fixed target date:** {pd.Timestamp(signal['target_date']).date()}.", "",
            f"**Forecast spread:** {number(signal['forecast_spread_usd_per_mmbtu'])} USD/MMBtu; "
            f"**projected spread change:** {number(signal['projected_change_usd_per_mmbtu'])} USD/MMBtu.", "",
            f"**Signal score:** {number(signal['signal_score'], 2)}. This is a scaled projected price change, not a probability or a valuation gap.", "",
            "## 4. Uncertainty and data quality", "",
            f"**Spread uncertainty used:** {number(signal.get('spread_rmse_usd_per_mmbtu'))} "
            f"USD/MMBtu, from {signal.get('spread_rmse_basis', 'see signals.csv')}. This is "
            "the denominator of the signal score above.", "",
            f"**{signal.get('pricing_model', 'The pricing model')}'s own published "
            f"out-of-sample LEVEL error:** RMSE "
            f"{number(signal.get('model_backtest_rmse_usd_per_mmbtu'))} / MAE "
            f"{number(signal.get('model_backtest_mae_usd_per_mmbtu'))} USD/MMBtu over "
            f"{number(signal.get('n_backtest_months'), 0)} months.", "",
            f"**Read this before trusting the score.** {signal.get('uncertainty_caveat', '')}", "",
            f"**Forecast provenance:** {signal.get('forecast_source', 'See signals.csv')}. "
            f"Kind: {signal.get('pricing_kind', 'see signals.csv')}.", "",
            f"**Data/filter notes:** {signal.get('filter_reasons', 'See signals.csv')}. "
            f"**Liquidity:** {signal.get('liquidity_status', 'See individual filter fields')}.", "",
            "## 5. Costs", "",
            f"**Estimated complete round-trip cost:** {number(signal['round_trip_cost_usd_per_mmbtu'])} USD/MMBtu. "
            f"Method: {signal.get('cost_method', 'Unspecified; verify before approval')}.", "",
            f"**Directional net opportunity:** {number(signal['net_benefit_usd_per_mmbtu'])} USD/MMBtu. "
            "Bid/ask costs included in actual simulated fills are not deducted a second time.", ""]


def risk_sections(signal: dict, risk: dict, state: dict) -> list[str]:
    """Describe the whole-unit cap, dollar scenarios, and impact on existing positions.
    MMBtu per leg and gross MMBtu are identified separately to avoid a false zero-risk claim.
    """
    metadata = state["contracts"].set_index("contract_id")
    multiplier_mmbtu = float(metadata.loc[signal["near_contract_id"], "multiplier_mmbtu"])
    max_units = int(risk.get("max_units", 0))
    # MMBtu per leg = spread units * MMBtu per contract; gross MMBtu counts both legs.
    leg_size_mmbtu = max_units * multiplier_mmbtu
    gross_size_mmbtu = 2 * leg_size_mmbtu
    return ["## 6. Risk-approved maximum and portfolio impact", "",
            f"**Maximum size:** {max_units} spread units; {number(leg_size_mmbtu, 0)} MMBtu per leg; "
            f"{number(gross_size_mmbtu, 0)} gross MMBtu across both legs.", "",
            f"**Assessment context:** {risk.get('risk_context', 'unavailable')}. "
            f"**Decision:** {risk.get('risk_reason', 'unavailable')}", "",
            f"**Worst scenario loss per unit:** USD {number(risk.get('worst_stress_loss_per_unit_usd'), 2)}. "
            f"**Whole-book worst loss after proposed size:** USD {number(risk.get('portfolio_stress_loss_usd'), 2)}. "
            f"**Change in whole-book worst loss:** USD {number(risk.get('added_stress_loss_usd'), 2)}.", "",
            f"**Month concentration:** {risk.get('net_contracts_by_month', 'unavailable')} net contracts; "
            f"reported for information only, since this book is limited in dollars rather than contract counts. "
            f"**Assumed margin:** USD {number(risk.get('margin_usd'), 2)}; this is a governance assumption, not an exchange margin quote.", "",
            f"**One-day market volatility:** USD {number(risk.get('portfolio_volatility_usd'), 2)} "
            f"from {number(risk.get('covariance_observations'), 0)} complete changes. This differs from forecast RMSE.", "",
            "Joint scenarios assign one shock per exact contract. Gross-spread liquidation costs remain conservative.", ""]


def review_and_exit_sections(signal: dict, risk: dict | None = None,
                             state: dict | None = None) -> list[str]:
    """Print the thesis, executable exit conditions, and blank human decision fields.
    A draft never supplies a real human approval or implies guaranteed stop execution.

    THE STOP IS THIS POSITION'S, NOT THE WHOLE BUDGET. The card used to print
    "exit if the open net loss exceeds USD 100,000.00" beside a section 9 that
    invites "reduce". At the sizes this book actually trades that number could
    never be reached, and reducing the size did not move it. Both the per-unit
    rate and the figure for the recommended size are printed, so a reviewer who
    approves fewer units can read their own stop off the card.
    """
    latest_exit = signal.get("latest_exit_date", pd.NaT)
    expiry_text = str(pd.Timestamp(latest_exit).date()) if pd.notna(latest_exit) else "verify calendar buffer"
    # The contract's OWN MMBtu/contract, read from metadata rather than assumed:
    # dividing the desk's target leg size by the wrong multiplier is a sizing error
    # of the whole contract size.
    multiplier_mmbtu = float(S.CONTRACT_MULTIPLIER_MMBTU)
    if state is not None:
        metadata = state["contracts"].set_index("contract_id")
        multiplier_mmbtu = float(metadata.loc[signal["near_contract_id"], "multiplier_mmbtu"])
    units = int((risk or {}).get("max_units", 0) or 0)
    target_units = H.desk_target_units(multiplier_mmbtu)
    per_unit_stop_usd = H.position_loss_stop_usd(1, multiplier_mmbtu)
    stop_usd = H.position_loss_stop_usd(units, multiplier_mmbtu)
    stop_text = (f"USD {stop_usd:,.2f} at the {units} spread unit(s) risk permits here"
                 if units > 0 else "unavailable: risk permits no size here")
    return ["## 7. Analyst thesis", "",
            "TO BE WRITTEN BY ANALYST: ______________________________", "",
            "Thesis invalidation: ____________________________________", "",
            "## 8. Exit rules", "",
            f"- Time: close by the original forecast target, {pd.Timestamp(signal['target_date']).date()}; delayed entry does not extend that target.",
            f"- Expiry: close no later than {expiry_text}, with the {S.EXIT_DAYS_BEFORE_EXPIRY}-session buffer.",
            f"- Loss: seek an exit if the open net loss exceeds {stop_text}. The stop is "
            f"USD {per_unit_stop_usd:,.2f} PER SPREAD UNIT — the stop budget of USD "
            f"{S.POSITION_STOP_BUDGET_USD:,.2f} ({S.POSITION_STOP_BUDGET_FRACTION:.1%} of "
            f"USD {S.CAPITAL_USD:,.0f} allocated capital) spread over the desk's target of "
            f"{target_units} units — so a reduced approval scales this stop down with it. "
            f"It is NOT the per-trade loss budget, which is USD "
            f"{S.PER_TRADE_LOSS_BUDGET_USD:,.2f} ({S.PER_TRADE_LOSS_BUDGET_FRACTION:.1%} of "
            f"capital): that budget is the desk's risk appetite and sits above a full-size "
            f"position's worst stress loss of USD {S.TARGET_POSITION_STRESS_LOSS_USD:,.2f}, "
            f"while a stop has to sit below the loss it guards. "
            f"How tight the stop should be is a policy level the desk has not set; only the "
            f"proportionality is decided here. An exact stop price is not guaranteed.",
            "- Target: exit when the observed spread reaches the forecast in the trade's direction.",
            "- Thesis: a dated manual invalidation triggers the next eligible exit.", "",
            "Entry requires the next eligible observation after approval, renewed signal/risk checks, and a written thesis. Missing prices cannot be used as fills.", "",
            "## 9. Human decision — complete in human_decisions.csv", "",
            "Decision (approve / reduce / reject): _____________________", "",
            "Approved spread units: __________  Reviewer: ______________", "",
            "Decision time in UTC: ___________  Reason/thesis: __________", "",
            "An approval above either the original or refreshed risk cap is refused and must return through risk.", ""]


def write_recommendation(signal: dict, state: dict) -> dict:
    """Write one complete dated Markdown card and return its index row.
    Filename sanitization keeps provider IDs from becoming unintended file paths.
    """
    risk = dated_risk_summary(signal, state)
    lines = trade_and_market_sections(signal, state)
    lines.extend(forecast_and_cost_sections(signal))
    lines.extend(risk_sections(signal, risk, state))
    lines.extend(review_and_exit_sections(signal, risk, state))
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", signal["recommendation_id"])
    path = S.OUTPUT_DIR / "recommendations" / f"rec_{safe_id}.md"
    H.save_text("\n".join(lines), path, state["mode"])
    return {"recommendation_id": signal["recommendation_id"], "forecast_date": signal["forecast_date"],
            "target_date": signal["target_date"], "max_units": risk.get("max_units", 0),
            "risk_context": risk.get("risk_context", "unavailable"), "file": path.name}


# ---- Step 3: Make draft cards; no code approves a real trade ----
def main(state: dict | None = None) -> dict:
    """Save candidate cards and return their index in the shared state.
    Re-running after the ledger refreshes original decision-time portfolio risk only.
    """
    if state is None or "risk_summary" not in state:
        from src.step05_risk_model import main as risk_main
        state = risk_main(state)
    # Clear the previous run's cards first. A card is a dated draft a human reads and
    # signs; one left behind from an earlier run states that run's forecast, its
    # uncertainty and its risk as if they were current, for a pair that may no longer
    # be a candidate at all. The index below is the list of cards that exist.
    folder = S.OUTPUT_DIR / "recommendations"
    folder.mkdir(parents=True, exist_ok=True)
    stale_cards = sorted(folder.glob("rec_*.md"))
    for card in stale_cards:
        card.unlink()
    rows = []
    for signal in state["signals"].to_dict("records"):
        if bool(signal.get("candidate", False)):
            rows.append(write_recommendation(signal, state))
    state["recommendation_index"] = pd.DataFrame(rows)
    H.save_csv(state["recommendation_index"], folder / "recommendation_index.csv", state["mode"])
    print(f"Recommendations: {len(rows)} dated drafts written; human approval is still required. "
          f"{len(stale_cards)} card(s) from an earlier run were removed first, so every card "
          "in the folder states this run's forecast, uncertainty and risk.")
    return state


if __name__ == "__main__":
    main()
