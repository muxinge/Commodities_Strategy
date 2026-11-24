"""
=====================================================================
step07_paper_ledger.py
PLAN SECTION: 7e. Paper ledger and human decisions
WHAT THIS DOES: Replays approved paper positions in date order. Each
                entry uses a later observation and repeats risk checks.
READS:  signals, human_decisions, contracts, calendar, and market prices
WRITES: output/ledger/*.csv; refreshed decision-time risk audit tables
KEY FORMULA: net P&L = signed MMBtu * price changes - costs once
=====================================================================
"""

from pathlib import Path
import sys

import numpy as np
import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import step00_settings as S
from src import step01_helpers as H
from src import step04_trading_signals as T
from src import step05_risk_model as R


# ---- Step 1: Read exact observations and prepare a dated replay ----.

def prepare_price_lookup(state: dict) -> None:
    """Index actual price rows by contract and session, without filling gaps.
    Inputs are shared tables; this stores small lookup dictionaries in state.
    A missing dictionary entry remains missing rather than becoming a stale fill.
    """
    if "_ledger_price_lookup" in state:
        return
    lookup = {}
    for row in state["market_prices"].to_dict("records"):
        key = (str(row["contract_id"]), pd.Timestamp(row["price_date"]).normalize())
        lookup[key] = row
    state["_ledger_price_lookup"] = lookup
    state["_ledger_contract_lookup"] = {}
    for row in state["contracts"].to_dict("records"):
        state["_ledger_contract_lookup"][str(row["contract_id"])] = row


def pair_rows(signal: dict, state: dict, session_date: pd.Timestamp) -> tuple:
    """Return the two actual price rows for this exact session.
    Prices are USD/MMBtu; None means this pair cannot be marked or filled.
    Looking up the exact date prevents silently carrying yesterday's price.
    """
    prepare_price_lookup(state)
    near_key = (str(signal["near_contract_id"]), session_date.normalize())
    far_key = (str(signal["far_contract_id"]), session_date.normalize())
    near_row = state["_ledger_price_lookup"].get(near_key)
    far_row = state["_ledger_price_lookup"].get(far_key)
    for row in (near_row, far_row):
        if row is None or str(row.get("quality_flag", "")) != "ok":
            return None, None
        if not np.isfinite(float(row.get("settle_usd_per_mmbtu", np.nan))):
            return None, None
    return near_row, far_row


def usable_quote(row: dict, session_date: pd.Timestamp) -> bool:
    """Check one bid/ask pair in USD/MMBtu at the current session.
    Returns a boolean and guards against crossed, future, or stale quotes.
    An absent quote can still support a separately labeled settlement simulation.
    """
    bid_usd_per_mmbtu = float(row.get("bid_usd_per_mmbtu", np.nan))
    ask_usd_per_mmbtu = float(row.get("ask_usd_per_mmbtu", np.nan))
    quote_time = pd.to_datetime(row.get("quote_time"), errors="coerce")
    if not np.isfinite(bid_usd_per_mmbtu + ask_usd_per_mmbtu):
        return False
    if pd.isna(quote_time) or bid_usd_per_mmbtu > ask_usd_per_mmbtu:
        return False
    # NO-LOOKAHEAD: today's settlement/risk cannot justify an earlier intraday fill.
    available_at = pd.Timestamp(row.get("available_at", H.end_of_day(row["price_date"])))
    if quote_time.normalize() != session_date.normalize() or quote_time < available_at:
        return False
    # NO-LOOKAHEAD: even a populated quote must already exist at this date.
    quote_age = H.end_of_day(session_date) - quote_time
    return pd.Timedelta(0) <= quote_age <= pd.Timedelta(days=S.MAX_PRICE_STALENESS_DAYS)


def observation_time(row: dict, price_mode: str) -> pd.Timestamp:
    """Return when the chosen observation was available, as a UTC timestamp.
    Settlement-only rows become available at the conservative end-of-day cutoff.
    This prevents entering at a price observed before the human decision.
    """
    if price_mode == "bid_ask":
        return pd.Timestamp(row["quote_time"])
    return pd.Timestamp(row.get("available_at", H.end_of_day(row["price_date"])))


def execution_price(row: dict, signed_direction: int, price_mode: str,
                    cost_multiplier: float) -> float:
    """Return one executable or explicitly simulated leg price in USD/MMBtu.
    Positive direction buys at ask; negative direction sells at bid.
    Sensitivity runs widen the quoted half-spread, rather than charging it twice.
    """
    if price_mode == "settlement":
        return float(row["settle_usd_per_mmbtu"])
    bid_usd_per_mmbtu = float(row["bid_usd_per_mmbtu"])
    ask_usd_per_mmbtu = float(row["ask_usd_per_mmbtu"])
    midpoint_usd_per_mmbtu = (bid_usd_per_mmbtu + ask_usd_per_mmbtu) / 2
    half_spread_usd_per_mmbtu = (ask_usd_per_mmbtu - bid_usd_per_mmbtu) / 2
    return midpoint_usd_per_mmbtu + signed_direction * half_spread_usd_per_mmbtu * cost_multiplier


def policy_candidate(signal: dict, score_threshold: float,
                     cost_multiplier: float) -> bool:
    """Apply the declared score and cost policy to an unfiltered signal.
    Costs are USD/MMBtu and score is unitless; returns whether it is eligible.
    Keeping non-score filters prevents validation from reviving invalid contracts.
    """
    if not bool(signal.get("base_filters_pass", signal.get("candidate", False))):
        return False
    score = float(signal.get("signal_score", np.nan))
    change_usd_per_mmbtu = float(signal.get("projected_change_usd_per_mmbtu", np.nan))
    cost_usd_per_mmbtu = float(signal.get("round_trip_cost_usd_per_mmbtu", np.nan))
    if not np.isfinite(score + change_usd_per_mmbtu + cost_usd_per_mmbtu):
        return False
    net_benefit_usd_per_mmbtu = abs(change_usd_per_mmbtu) - cost_multiplier * cost_usd_per_mmbtu
    return abs(score) >= score_threshold and net_benefit_usd_per_mmbtu > 0


def replay_sessions(state: dict, start_date: object, end_date: object) -> pd.Series:
    """Return supplied exchange sessions inside the available market-data window.
    Bounds are dates; output includes missing-price days so gaps remain visible.
    Future calendar rows are for planning, not invented future market observations.
    """
    price_dates = pd.to_datetime(state["market_prices"]["price_date"])
    if price_dates.empty:
        return pd.Series(dtype="datetime64[ns]")
    first_date = price_dates.min() if start_date is None else pd.Timestamp(start_date)
    last_date = price_dates.max() if end_date is None else min(pd.Timestamp(end_date), price_dates.max())
    sessions = pd.to_datetime(state["trading_calendar"]["session_date"])
    selected = sessions[(sessions >= first_date.normalize()) & (sessions <= last_date.normalize())]
    return selected.drop_duplicates().sort_values().reset_index(drop=True)


def empty_result() -> dict:
    """Create readable empty output tables when no trade can be authorized.
    Returns DataFrames with key headers, avoiding a misleading invented position.
    """
    return {
        "positions": pd.DataFrame(columns=["trade_id", "recommendation_id", "status", "pnl_usd"]),
        "daily_marks": pd.DataFrame(columns=["date", "row_type", "trade_id", "equity_usd"]),
        "decision_log": pd.DataFrame(columns=["recommendation_id", "status", "reason"]),
        "risk_checks": pd.DataFrame(columns=["recommendation_id", "date", "phase", "limit_name", "passed"]),
        "risk_summary": pd.DataFrame(columns=["recommendation_id", "max_units", "risk_context"]),
        "scenario_results": pd.DataFrame(columns=["recommendation_id", "date", "phase", "scenario_name"]),
    }


# ---- Step 2: Record risk decisions before any approval can open a trade ----.

def risk_audit_rows(risk_result: dict, phase: str, recommendation_id: str,
                    session_date: pd.Timestamp, result_lists: dict) -> None:
    """Append dated limit and scenario results to the audit trail.
    Dollar fields keep the risk module's units; phase separates entry rechecks.
    Later entry facts never overwrite the earlier recommendation's risk assessment.
    """
    for row in risk_result.get("checks", []):
        record = dict(row)
        record.update(phase=phase, recommendation_id=recommendation_id, date=session_date)
        result_lists["risk_checks"].append(record)
    for row in risk_result.get("scenario_results", []):
        record = dict(row)
        record.update(phase=phase, recommendation_id=recommendation_id, date=session_date)
        result_lists["scenario_results"].append(record)


def open_book(all_positions: list[dict]) -> list[dict]:
    """Return positions currently open, retaining each original trade identity.
    Inputs are position records; risk separately nets their signed contracts.
    """
    return [position for position in all_positions if position["status"] == "open"]


def register_recommendation(signal: dict, state: dict, session_date: pd.Timestamp,
                            book: list[dict], cost_multiplier: float,
                            registry: dict, result_lists: dict) -> dict:
    """Assess a candidate against the actual book at its original decision time.
    Returns the risk result and stores its integer maximum spread-unit quantity.
    This replaces provisional empty-book sizing with point-in-time portfolio risk.
    """
    risk_result = R.assess_candidate(signal, book, state, session_date, cost_multiplier)
    recommendation_id = str(signal["recommendation_id"])
    registry[recommendation_id] = {"signal": dict(signal), "risk": risk_result}
    risk_audit_rows(risk_result, "decision", recommendation_id, session_date, result_lists)
    summary = {}
    for name, value in risk_result.items():
        if name not in ("checks", "scenario_results"):
            summary[name] = value
    summary.update(recommendation_id=recommendation_id, decision_date=session_date,
                   risk_context="decision-time open book")
    result_lists["risk_summary"].append(summary)
    return risk_result


def decision_record(decision: dict, status: str, system_reason: str,
                     session_date: pd.Timestamp) -> dict:
    """Preserve the supplied review and explain what the ledger actually did.
    Inputs include approved spread units; output is one audit event.
    Rejects remain visible instead of disappearing from the trade dataset.
    """
    record = dict(decision)
    record["status"] = status
    record["system_reason"] = system_reason
    record["processed_at"] = H.end_of_day(session_date)
    return record


def approval_problem(decision: dict, registered: dict | None) -> str:
    """Validate an approval without interpreting missing consent as permission.
    Approved units are whole spread pairs; returns an explanation or empty text.
    A human request above risk's original maximum is refused, never silently resized.
    """
    if registered is None:
        return "No eligible recommendation existed for this identifier."
    decision_time = pd.Timestamp(decision["decision_time"])
    if decision_time < pd.Timestamp(registered["signal"]["decision_time"]):
        return "The review predates the recommendation."
    approved_units = float(decision.get("approved_units", np.nan))
    if not np.isfinite(approved_units) or approved_units <= 0 or approved_units != int(approved_units):
        return "Approved units must be a positive whole number of spread pairs."
    if approved_units > registered["risk"]["max_units"]:
        return "Approved units exceed original risk maximum; send the trade back through risk."
    reason = str(decision.get("reason", "")).strip()
    if not reason or reason.lower() == "nan" or "TO BE WRITTEN" in reason.upper():
        return "Supply an analyst thesis/reason before opening a trade."
    if not str(decision.get("reviewer", "")).strip():
        return "A reviewer is required."
    return ""


def schedule_decision(decision: dict, registry: dict, pending: list[dict],
                      result_lists: dict, session_date: pd.Timestamp,
                      handled_ids: set) -> None:
    """Record one human or separately labeled shadow decision and queue approval.
    Returns no position yet: a later eligible price is still required.
    Duplicate approvals cannot open the same recommendation twice.
    """
    recommendation_id = str(decision["recommendation_id"])
    action = str(decision.get("decision", "")).lower()
    if recommendation_id in handled_ids:
        problem = "Duplicate review: this recommendation was already processed."
    elif action == "reject":
        handled_ids.add(recommendation_id)
        result_lists["decision_log"].append(decision_record(decision, "human_rejected", "No position opened.", session_date))
        return
    elif action not in ("approve", "reduce"):
        problem = "Only approve or reduce can open a paper position."
    else:
        problem = approval_problem(decision, registry.get(recommendation_id))
    handled_ids.add(recommendation_id)
    if problem:
        result_lists["decision_log"].append(decision_record(decision, "refused", problem, session_date))
        return
    pending.append({"decision": dict(decision), "registered": registry[recommendation_id]})
    result_lists["decision_log"].append(decision_record(decision, "awaiting_later_price", "Approval recorded; no same-observation fill.", session_date))


def shadow_decision(signal: dict, risk_result: dict) -> dict:
    """Create a research-rule decision ONLY for an explicitly automatic replay.
    Quantity is the integer risk maximum; this is not a fabricated human approval.
    Human-ledger execution never calls this function.
    """
    return {
        "recommendation_id": signal["recommendation_id"], "decision": "approve",
        "approved_units": int(risk_result["max_units"]),
        "reviewer": "SYSTEMATIC_SHADOW_RULE", "decision_time": signal["decision_time"],
        "reason": "Systematic shadow research rule; no human approval is represented.",
        "decision_scope": "SYSTEMATIC SHADOW SIMULATION", "source": signal.get("source", "DERIVED"),
    }


# ---- Step 3: Recheck the approved idea at the next available observation ----.

def expiry_exit_date(signal: dict, state: dict) -> pd.Timestamp:
    """Find the pre-expiry session using the supplied trading calendar.
    Returns a date rather than subtracting calendar days across a weekend.
    """
    contract_lookup = state["_ledger_contract_lookup"]
    near_expiry = pd.Timestamp(contract_lookup[str(signal["near_contract_id"] )]["last_trade_date"])
    far_expiry = pd.Timestamp(contract_lookup[str(signal["far_contract_id"] )]["last_trade_date"])
    sessions = pd.to_datetime(state["trading_calendar"]["session_date"])
    available = sessions[sessions <= min(near_expiry, far_expiry)].sort_values()
    required_rows = S.EXIT_DAYS_BEFORE_EXPIRY + 1
    if len(available) < required_rows:
        return pd.NaT
    return pd.Timestamp(available.iloc[-required_rows])


def make_position(signal: dict, decision: dict, state: dict,
                  session_date: pd.Timestamp, near_row: dict, far_row: dict,
                  price_mode: str, cost_multiplier: float) -> dict:
    """Create a position only after approval, later prices, and risk all pass.
    Leg prices are USD/MMBtu; quantity is whole spread units with MMBtu metadata.
    The original forecast target is retained rather than silently extended.
    """
    direction = int(signal["direction"])
    units = int(decision["approved_units"])
    metadata = state["_ledger_contract_lookup"][str(signal["near_contract_id"])]
    position = dict(signal)
    position.update(trade_id="TRADE_" + str(signal["recommendation_id"]), status="open", units=units)
    position.update(entry_date=session_date, entry_time=max(observation_time(near_row, price_mode), observation_time(far_row, price_mode)))
    position["entry_near_price_usd_per_mmbtu"] = execution_price(near_row, direction, price_mode, cost_multiplier)
    position["entry_far_price_usd_per_mmbtu"] = execution_price(far_row, -direction, price_mode, cost_multiplier)
    position.update(multiplier_mmbtu=float(metadata["multiplier_mmbtu"]), price_mode=price_mode,
                    cost_multiplier=cost_multiplier, reviewer=decision["reviewer"], thesis=decision["reason"])
    position["size_mmbtu_per_leg"] = units * position["multiplier_mmbtu"]
    position["expiry_exit_date"] = expiry_exit_date(signal, state)
    position["thesis_invalidated_at"] = pd.to_datetime(decision.get("thesis_invalidated_at"), errors="coerce")
    position["invalidation_reason"] = decision.get("invalidation_reason", "")
    position["simulation_label"] = "quote-based paper simulation" if price_mode == "bid_ask" else "settlement-marked simulation with assumed costs"
    position.update(exit_date=pd.NaT, exit_reason="", pnl_usd=np.nan, last_mark_pnl_usd=np.nan)
    return position


def entry_precheck(pending_item: dict, state: dict,
                   session_date: pd.Timestamp) -> tuple:
    """Check timing and identify later observations, returning wait/stop/ready.
    Both exact-date leg rows are required; missing observations never cause a fill.
    """
    decision = pending_item["decision"]
    signal = pending_item["registered"]["signal"]
    if session_date >= pd.Timestamp(signal["target_date"]).normalize():
        return "stop", "Original forecast target was reached before entry.", None, None, ""
    invalidated_at = pd.to_datetime(decision.get("thesis_invalidated_at"), errors="coerce")
    if pd.notna(invalidated_at) and invalidated_at <= H.end_of_day(session_date):
        return "stop", "The thesis was invalidated before entry.", None, None, ""
    near_row, far_row = pair_rows(signal, state, session_date)
    if near_row is None:
        return "wait", "Both current prices are required.", None, None, ""
    quoted = usable_quote(near_row, session_date) and usable_quote(far_row, session_date)
    price_mode = "bid_ask" if quoted else "settlement"
    decision_time = pd.Timestamp(decision["decision_time"])
    # NO-LOOKAHEAD: BOTH observation times must follow the actual human review.
    if min(observation_time(near_row, price_mode), observation_time(far_row, price_mode)) <= decision_time:
        return "wait", "Waiting for an observation after the decision.", None, None, ""
    return "ready", "", near_row, far_row, price_mode


def attempt_entry(pending_item: dict, state: dict, session_date: pd.Timestamp,
                  all_positions: list[dict], cost_multiplier: float,
                  score_threshold: float, result_lists: dict) -> bool:
    """Try one pending approval, returning True when it is finished or refused.
    Returns False only while genuinely waiting for a later eligible observation.
    A changed signal or smaller risk maximum causes refusal, not an invented resize.
    """
    status, reason, near_row, far_row, price_mode = entry_precheck(pending_item, state, session_date)
    if status == "wait":
        return False
    decision = pending_item["decision"]
    original_signal = pending_item["registered"]["signal"]
    if status == "ready":
        refreshed = T.refresh_signal_at_entry(original_signal, state, session_date, cost_multiplier, score_threshold)
        reason = entry_risk_problem(refreshed, decision, state, session_date, all_positions, cost_multiplier, result_lists)
        if not reason:
            position = make_position(refreshed, decision, state, session_date, near_row, far_row, price_mode, cost_multiplier)
            all_positions.append(position)
            result_lists["decision_log"].append(decision_record(decision, "opened", "Later price and refreshed risk passed.", session_date))
            return True
    result_lists["decision_log"].append(decision_record(decision, "entry_refused", reason, session_date))
    return True


def entry_risk_problem(signal: dict, decision: dict, state: dict,
                       session_date: pd.Timestamp, all_positions: list[dict],
                       cost_multiplier: float, result_lists: dict) -> str:
    """Recheck portfolio limits for the still-authorized number of spread units.
    Cost input remains unscaled because risk applies the sensitivity multiplier.
    A later price never authorizes a larger trade than the reviewer requested.
    """
    if not bool(signal.get("candidate", False)):
        return "Entry signal no longer passes: " + str(signal.get("filter_reasons", "filter failed"))
    current_book = open_book(all_positions)
    for position in current_book:
        if position.get("pending_exit_reason", ""):
            return "Existing position has a pending mandatory exit; cancel this entry and resubmit after exit review."
        near_row, far_row = pair_rows(position, state, session_date)
        if near_row is None:
            return "Existing book has a missing current leg price; cancel this entry and resubmit after complete marks return."
    risk_result = R.assess_candidate(signal, current_book, state, session_date, cost_multiplier)
    risk_audit_rows(risk_result, "entry_recheck", str(signal["recommendation_id"]), session_date, result_lists)
    if int(decision["approved_units"]) > int(risk_result["max_units"]):
        return "Approved units exceed refreshed risk maximum; send the trade back through risk."
    return ""


# ---- Step 4: Mark both legs and seek exits without manufacturing fills ----.

def position_cost_usd(position: dict) -> float:
    """Return the one-time round-trip cash cost for this position in USD.
    Bid/ask crossing is already in fill prices, so only commission is added there.
    Settlement simulations instead reserve their explicit assumed all-in cost.
    """
    units = int(position["units"])
    cost_multiplier = float(position["cost_multiplier"])
    if position["price_mode"] == "bid_ask":
        commission_usd = float(getattr(S, "COMMISSION_PER_CONTRACT_SIDE_USD", 0.0))
        return 4 * units * commission_usd * cost_multiplier
    cost_usd_per_mmbtu = float(position["round_trip_cost_usd_per_mmbtu"])
    return units * float(position["multiplier_mmbtu"]) * cost_usd_per_mmbtu * cost_multiplier


def position_pnl_usd(position: dict, near_price_usd_per_mmbtu: float,
                     far_price_usd_per_mmbtu: float) -> float:
    """Calculate marked or realized P&L with the production pair-P&L helper.
    Inputs are two current leg prices in USD/MMBtu; output is net USD.
    Cash costs are subtracted once, independently from bid/ask embedded in fills.
    """
    gross_pnl_usd = H.pair_pnl_usd(
        int(position["direction"]), int(position["units"]),
        float(position["entry_near_price_usd_per_mmbtu"]),
        float(position["entry_far_price_usd_per_mmbtu"]),
        near_price_usd_per_mmbtu, far_price_usd_per_mmbtu,
        0.0, float(position["multiplier_mmbtu"]),
    )
    return gross_pnl_usd - position_cost_usd(position)


def mark_prices(position: dict, state: dict, session_date: pd.Timestamp) -> dict:
    """Return this session's mark and whether that mark can support an exit.
    Values are USD/MMBtu and USD; missing market prices produce NaN, not zero.
    A settlement mark for a quoted trade is explicitly non-executable if quotes vanish.
    """
    near_row, far_row = pair_rows(position, state, session_date)
    if near_row is None:
        return {"mark_pnl_usd": np.nan, "can_exit": False, "mark_quality": "missing current leg price"}
    quote_mode = position["price_mode"] == "bid_ask"
    quoted = usable_quote(near_row, session_date) and usable_quote(far_row, session_date)
    use_mode = "bid_ask" if quote_mode and quoted else "settlement"
    direction = int(position["direction"])
    near_price_usd_per_mmbtu = execution_price(near_row, -direction, use_mode, position["cost_multiplier"])
    far_price_usd_per_mmbtu = execution_price(far_row, direction, use_mode, position["cost_multiplier"])
    mark_pnl_usd = position_pnl_usd(position, near_price_usd_per_mmbtu, far_price_usd_per_mmbtu)
    quality = "current executable quotes" if use_mode == "bid_ask" else "current settlement with assumed costs"
    if quote_mode and not quoted:
        quality = "indicative settlement mark; executable exit quote unavailable"
    return {"mark_pnl_usd": mark_pnl_usd, "can_exit": not quote_mode or quoted,
            "mark_quality": quality, "near_price_usd_per_mmbtu": near_price_usd_per_mmbtu,
            "far_price_usd_per_mmbtu": far_price_usd_per_mmbtu}


def exit_reason(position: dict, mark: dict, session_date: pd.Timestamp) -> str:
    """Apply predeclared thesis, expiry, horizon, loss, and target exits.
    Loss is measured in USD for the whole position; the target is USD/MMBtu.
    A trigger requests an exit but does not guarantee that an exit quote exists.
    """
    invalidated_at = position.get("thesis_invalidated_at", pd.NaT)
    if pd.notna(invalidated_at) and invalidated_at <= H.end_of_day(session_date):
        return "thesis invalidated: " + str(position.get("invalidation_reason", "manual flag"))
    if session_date >= pd.Timestamp(position["expiry_exit_date"]):
        return "pre-expiry exit"
    if session_date >= pd.Timestamp(position["target_date"]).normalize():
        return "original forecast horizon reached"
    if not np.isfinite(mark["mark_pnl_usd"]):
        return ""
    # THE POSITION'S OWN STOP, not a flat budget. The stop used to be a flat
    # PER_TRADE_LOSS_BUDGET_USD and was unreachable for every position this book has
    # held: one spread unit's worst measured stress loss is about $7,600, so a 1-11
    # unit position could not lose $100,000. It is now POSITION_STOP_BUDGET_USD
    # spread over the desk's target size -- $2,500 per spread unit -- so it scales
    # with the size actually held and is reachable at any size, and at the desk's
    # full target size it is the same $100,000 as before. It is deliberately NOT the
    # per-trade loss budget any more: that budget is the desk's stated risk appetite
    # and sits above a full-size position's worst stress loss, so a stop set to it
    # could not fire before the budget was exhausted.
    stop_usd = H.position_loss_stop_usd(position["units"], position["multiplier_mmbtu"])
    if stop_usd > 0 and mark["mark_pnl_usd"] < -stop_usd:
        return "per-trade open-loss budget exceeded"
    spread_usd_per_mmbtu = mark["near_price_usd_per_mmbtu"] - mark["far_price_usd_per_mmbtu"]
    distance_usd_per_mmbtu = spread_usd_per_mmbtu - float(position["forecast_spread_usd_per_mmbtu"])
    if int(position["direction"]) * distance_usd_per_mmbtu >= 0:
        return "forecast spread target reached"
    return ""


def close_or_flag(position: dict, mark: dict, reason: str,
                   session_date: pd.Timestamp) -> None:
    """Close at available prices or record that an exit is still pending.
    Net P&L is USD and comes from the same mark/fill arithmetic used elsewhere.
    Stops and expiry rules never manufacture a missing executable quote.
    """
    if not reason:
        return
    if not mark["can_exit"]:
        position["pending_exit_reason"] = reason
        return
    position.update(status="closed", exit_date=session_date, exit_reason=reason,
                    pnl_usd=mark["mark_pnl_usd"], costs_usd=position_cost_usd(position))
    position["exit_near_price_usd_per_mmbtu"] = mark["near_price_usd_per_mmbtu"]
    position["exit_far_price_usd_per_mmbtu"] = mark["far_price_usd_per_mmbtu"]
    position["gross_pnl_usd"] = position["pnl_usd"] + position["costs_usd"]
    position["pending_exit_reason"] = ""


def mark_and_seek_exits(all_positions: list[dict], state: dict,
                        session_date: pd.Timestamp) -> None:
    """Review existing positions before considering new entries at this session.
    Marks use current observations, so a missing price makes risk visible.
    Entries opened today are first eligible for these daily exits tomorrow.
    """
    for position in open_book(all_positions):
        mark = mark_prices(position, state, session_date)
        position["last_mark_date"] = session_date
        position["last_mark_pnl_usd"] = mark["mark_pnl_usd"]
        position["last_mark_quality"] = mark["mark_quality"]
        reason = position.get("pending_exit_reason", "") or exit_reason(position, mark, session_date)
        close_or_flag(position, mark, reason, session_date)


def record_daily_marks(all_positions: list[dict], state: dict,
                        session_date: pd.Timestamp, cost_multiplier: float,
                        result_lists: dict) -> None:
    """Record each open trade and an aggregate equity row, all in USD.
    Equity includes realized P&L plus marked open P&L; missing marks make it unknown.
    This avoids reporting a smooth equity curve by silently carrying stale marks.
    """
    marked_open_pnl_usd = 0.0
    all_marks_known = True
    book = open_book(all_positions)
    for position in book:
        mark = mark_prices(position, state, session_date)
        position.update(last_mark_date=session_date, last_mark_pnl_usd=mark["mark_pnl_usd"], last_mark_quality=mark["mark_quality"])
        all_marks_known = all_marks_known and np.isfinite(mark["mark_pnl_usd"])
        marked_open_pnl_usd += mark["mark_pnl_usd"]
        result_lists["daily_marks"].append({"date": session_date, "row_type": "position",
            "trade_id": position["trade_id"], "mark_pnl_usd": mark["mark_pnl_usd"],
            "mark_quality": mark["mark_quality"], "units": position["units"]})
    realized_pnl_usd = sum(float(position["pnl_usd"]) for position in all_positions if position["status"] == "closed")
    book_risk = R.evaluate_book(book, state, session_date, cost_multiplier)
    aggregate = {"date": session_date, "row_type": "portfolio", "trade_id": "PORTFOLIO",
                 "realized_pnl_usd": realized_pnl_usd, "unrealized_pnl_usd": marked_open_pnl_usd,
                 "equity_usd": realized_pnl_usd + marked_open_pnl_usd if all_marks_known else np.nan,
                 "mark_quality": "complete current marks" if all_marks_known else "missing current mark"}
    for name, value in book_risk.items():
        if name != "scenario_results":
            aggregate[name] = value
    result_lists["daily_marks"].append(aggregate)


# ---- Step 5: Replay dated reviews and maintain a separate shadow mode ----.

def dated_signals(state: dict, score_threshold: float, cost_multiplier: float) -> dict:
    """Group eligible signals by original forecast session without changing dates.
    Retesting all rows permits a validation threshold without using test outcomes.
    """
    result = {}
    for signal in state["signals"].to_dict("records"):
        if policy_candidate(signal, score_threshold, cost_multiplier):
            session_date = pd.Timestamp(signal["forecast_date"]).normalize()
            result.setdefault(session_date, []).append(signal)
    return result


def receive_reviews(decision_rows: list[dict], review_index: int,
                    session_date: pd.Timestamp, registry: dict, pending: list[dict],
                    result_lists: dict, handled_ids: set) -> int:
    """Read reviews only when their recorded decision timestamp has arrived.
    Returns the next unread row number; future reviews cannot affect earlier sizing.
    """
    while review_index < len(decision_rows):
        decision = decision_rows[review_index]
        # NO-LOOKAHEAD: future human reviews remain unread for today's ledger.
        if pd.Timestamp(decision["decision_time"]) > H.end_of_day(session_date):
            break
        schedule_decision(decision, registry, pending, result_lists, session_date, handled_ids)
        review_index += 1
    return review_index


def register_daily_candidates(signals: list[dict], state: dict,
                               session_date: pd.Timestamp, all_positions: list[dict],
                               cost_multiplier: float, registry: dict,
                               result_lists: dict, pending: list[dict],
                               handled_ids: set, automatic: bool) -> None:
    """Assess today's candidates against positions actually open today.
    Only explicit shadow mode creates mechanical research decisions.
    Human mode waits for a matching row in the supplied decision journal.
    """
    for signal in signals:
        risk_result = register_recommendation(signal, state, session_date, open_book(all_positions),
                                             cost_multiplier, registry, result_lists)
        if automatic and risk_result["max_units"] > 0:
            decision = shadow_decision(signal, risk_result)
            schedule_decision(decision, registry, pending, result_lists, session_date, handled_ids)


def process_pending_entries(pending: list[dict], state: dict,
                             session_date: pd.Timestamp, all_positions: list[dict],
                             cost_multiplier: float, score_threshold: float,
                             result_lists: dict) -> list[dict]:
    """Try queued approvals in their original order, updating the book each time.
    Returns only decisions still waiting for later prices.
    Sequential checks prevent several simultaneous approvals sharing the same budget.
    """
    waiting = []
    for pending_item in pending:
        finished = attempt_entry(pending_item, state, session_date, all_positions,
                                 cost_multiplier, score_threshold, result_lists)
        if not finished:
            waiting.append(pending_item)
    return waiting


def finalize_result(result_lists: dict, all_positions: list[dict], pending: list[dict],
                    remaining_reviews: list[dict], last_date: pd.Timestamp,
                    automatic: bool) -> dict:
    """Convert replay records to DataFrames without forcing end-of-data exits.
    Open positions retain marked USD P&L and an explicitly open status.
    Reviews beyond the data window remain unexecuted and visible.
    """
    for item in pending:
        result_lists["decision_log"].append(decision_record(item["decision"], "pending_at_end_of_data",
            "No later eligible observation was available; no fill invented.", last_date))
    for review in remaining_reviews:
        result_lists["decision_log"].append(decision_record(review, "review_after_data_window",
            "Review is recorded but the market data do not yet reach its timestamp.", last_date))
    result_lists["positions"] = all_positions
    result = empty_result()
    for name, rows in result_lists.items():
        if rows:
            result[name] = pd.DataFrame(rows)
        result[name]["ledger_scope"] = "SYSTEMATIC SHADOW SIMULATION" if automatic else "HUMAN DECISION LEDGER"
    return result


def simulate_ledger(state: dict, decisions: pd.DataFrame | None = None,
                    cost_multiplier: float = 1.0, automatic: bool = False,
                    start_date: object = None, end_date: object = None,
                    score_threshold: float | None = None) -> dict:
    """Replay a human journal or a separate systematic shadow portfolio.
    Costs are multiplied once; outputs are dated records with USD P&L and risk.
    Automatic shadow mode never changes or creates real human approval records.
    """
    prepare_price_lookup(state)
    threshold = S.SIGNAL_SCORE_THRESHOLD if score_threshold is None else score_threshold
    sessions = replay_sessions(state, start_date, end_date)
    if sessions.empty:
        return empty_result()
    result_lists = {name: [] for name in empty_result()}
    reviews = state["human_decisions"] if decisions is None else decisions
    decision_rows = [] if automatic else reviews.sort_values("decision_time").to_dict("records")
    signals_by_date = dated_signals(state, threshold, cost_multiplier)
    all_positions, pending, registry, handled_ids, review_index = [], [], {}, set(), 0
    for session_date in sessions:
        mark_and_seek_exits(all_positions, state, session_date)
        register_daily_candidates(signals_by_date.get(session_date, []), state, session_date,
            all_positions, cost_multiplier, registry, result_lists, pending, handled_ids, automatic)
        review_index = receive_reviews(decision_rows, review_index, session_date, registry,
                                      pending, result_lists, handled_ids)
        pending = process_pending_entries(pending, state, session_date, all_positions,
                                          cost_multiplier, threshold, result_lists)
        record_daily_marks(all_positions, state, session_date, cost_multiplier, result_lists)
    return finalize_result(result_lists, all_positions, pending, decision_rows[review_index:],
                           sessions.iloc[-1], automatic)


def save_ledger_outputs(result: dict, mode: str) -> None:
    """Save readable ledger tables and decision-time risk without mixing modes.
    All synthetic files use the common provenance and banner helper.
    """
    for name in ("positions", "daily_marks", "decision_log"):
        H.save_csv(result[name], S.OUTPUT_DIR / "ledger" / (name + ".csv"), mode)
    for name in ("risk_checks", "risk_summary", "scenario_results"):
        H.save_csv(result[name], S.OUTPUT_DIR / "risk" / (name + ".csv"), mode)


def main(state: dict | None = None) -> dict:
    """Run the human ledger and return its DataFrames to validation.
    Standalone execution rebuilds prerequisites; it never enables shadow approvals.
    """
    if state is None:
        from src import step06_recommendations
        state = step06_recommendations.main()
    result = simulate_ledger(state)
    state.update(result)
    state["human_ledger"] = result
    save_ledger_outputs(result, state["mode"])
    closed_count = 0
    if not result["positions"].empty:
        closed_count = int((result["positions"]["status"] == "closed").sum())
    print(f"Ledger: {len(result['positions'])} approved positions; {closed_count} closed.")
    print("Every entry follows a supplied review and a later market observation.")
    print("Original targets and refreshed portfolio limits are enforced at entry.")
    print("Missing prices leave an explicit gap; open positions are not force-filled.")
    return state


if __name__ == "__main__":
    main()
