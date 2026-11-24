"""
=====================================================================
step05_risk_model.py
PLAN SECTION: 7c. Risk model
WHAT THIS DOES: Nets exact contracts, applies joint scenarios, and limits
               whole spread units before a human can approve a trade.
READS:  Signals, contract metadata, prices, scenarios, and the open book.
WRITES: output/risk/risk_checks.csv, risk_summary.csv, scenario_results.csv
KEY FORMULA: Dollar volatility = sqrt(exposure_mmbtu' * covariance * exposure_mmbtu).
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


# ---- Step 1: Turn spreads into exact-contract exposures ----
def position_legs(positions: list[dict]) -> pd.DataFrame:
    """Return signed contract counts, with one row per position leg.
    Units are whole spread pairs; this guards against netting different months together.
    """
    rows = []
    for position in positions:
        spread_units = float(position["units"])
        direction = int(position["direction"])
        if not np.isfinite(spread_units) or spread_units < 0 or spread_units != int(spread_units):
            raise ValueError("Risk requires nonnegative whole spread units.")
        if direction not in (-1, 1):
            raise ValueError("A position must have direction +1 or -1.")
        # Earlier contracts = direction * spread units; later contracts = the opposite.
        signed_contracts = direction * int(spread_units)
        rows.append({"contract_id": position["near_contract_id"], "signed_contracts": signed_contracts})
        rows.append({"contract_id": position["far_contract_id"], "signed_contracts": -signed_contracts})
    return pd.DataFrame(rows, columns=["contract_id", "signed_contracts"])


def contract_metadata(state: dict) -> pd.DataFrame:
    """Index contract specifications by exact ID, including MMBtu per contract.
    Duplicate IDs are refused rather than selecting an arbitrary contract definition.
    """
    metadata = state["contracts"].copy()
    if metadata["contract_id"].duplicated().any():
        raise ValueError("Contract IDs must be unique for risk calculations.")
    return metadata.set_index("contract_id", verify_integrity=True)


def net_book(positions: list[dict], state: dict) -> pd.DataFrame:
    """Return signed contracts and MMBtu by actual contract, including zero offsets.
    Metadata are joined after netting, preventing different units from being confused.
    """
    signed_contracts = H.net_exposures(position_legs(positions))
    if signed_contracts.empty:
        return pd.DataFrame(columns=["signed_contracts", "delivery_month", "multiplier_mmbtu", "exposure_mmbtu"])
    metadata = contract_metadata(state)
    if not signed_contracts.index.isin(metadata.index).all():
        raise ValueError("An open position references an unknown contract.")
    # Before: signed counts by ID. After: those counts with each contract's own units.
    book = signed_contracts.to_frame().join(metadata[["delivery_month", "multiplier_mmbtu"]])
    # Exposure in MMBtu = signed contracts * MMBtu per contract.
    book["exposure_mmbtu"] = book["signed_contracts"] * book["multiplier_mmbtu"]
    return book


def month_concentration(book: pd.DataFrame) -> tuple[float, str]:
    """Return maximum absolute net contracts in a delivery month and an audit string.
    Zero-offset contracts remain visible but do not consume directional month capacity.
    """
    if book.empty:
        return 0.0, "none"
    # Before: one row per exact contract. After: signed counts for each delivery month.
    month_contracts = book.groupby("delivery_month")["signed_contracts"].sum()
    maximum_contracts = float(month_contracts.abs().max())
    entries = []
    for delivery_month, signed_contracts in month_contracts.items():
        entries.append(f"{delivery_month}: {signed_contracts:+g}")
    return maximum_contracts, "; ".join(entries)


def base_liquidation_cost_usd(positions: list[dict], state: dict, cost_multiplier: float) -> float:
    """Return conservative gross-spread costs in USD, scaled exactly once.
    Cost fields must be BASE costs; netting offsets do not create assumed fee savings.
    """
    if not np.isfinite(cost_multiplier) or cost_multiplier < 0:
        raise ValueError("A cost multiplier must be finite and nonnegative.")
    metadata = contract_metadata(state)
    liquidation_cost_usd = 0.0
    for position in positions:
        multiplier_mmbtu = float(metadata.loc[position["near_contract_id"], "multiplier_mmbtu"])
        cost_usd_per_mmbtu = float(position["round_trip_cost_usd_per_mmbtu"])
        if not np.isfinite(cost_usd_per_mmbtu) or cost_usd_per_mmbtu < 0:
            raise ValueError("Every position needs a finite nonnegative cost estimate.")
        # USD cost = spread units * MMBtu per unit * base USD/MMBtu cost * sensitivity.
        liquidation_cost_usd += int(position["units"]) * multiplier_mmbtu * cost_usd_per_mmbtu * cost_multiplier
    return liquidation_cost_usd


# ---- Step 2: Assign one coherent shock to each contract ----
def validate_scenarios(state: dict, cost_multiplier: float) -> str:
    """Return a readable input error before scenario arithmetic, otherwise empty text.
    A NaN shock must not be converted into a zero loss by a maximum operation.
    """
    if not np.isfinite(cost_multiplier) or cost_multiplier < 0:
        return "Cost sensitivity must be finite and nonnegative."
    scenarios = state["stress_scenarios"]
    fields = ["near_month_shock_usd_per_mmbtu", "far_month_shock_usd_per_mmbtu", "exit_cost_multiplier"]
    if scenarios.empty or not all(field in scenarios for field in fields):
        return "A complete nonempty scenario table is required."
    values = scenarios[fields].to_numpy(dtype=float)
    if not np.isfinite(values).all():
        return "Scenario shocks and exit-cost multipliers must be finite."
    if (scenarios["exit_cost_multiplier"] < 0).any():
        return "Scenario exit-cost multipliers cannot be negative."
    return ""


def scenario_variants(state: dict, contract_ids: list[str]) -> list[dict]:
    """Build joint scenarios by placing a cut between successive delivery months.
    Each exact contract gets ONE shock, even when it belongs to several spreads.
    """
    if not contract_ids:
        return []
    metadata = contract_metadata(state).loc[contract_ids]
    delivery_months = sorted(metadata["delivery_month"].unique().tolist())
    cut_months = delivery_months[:-1] if len(delivery_months) > 1 else delivery_months
    variants = []
    for scenario in state["stress_scenarios"].to_dict("records"):
        for cut_month in cut_months:
            shocks_usd_per_mmbtu = {}
            for contract_id, contract in metadata.iterrows():
                field = "near_month_shock_usd_per_mmbtu"
                if contract["delivery_month"] > cut_month:
                    field = "far_month_shock_usd_per_mmbtu"
                shocks_usd_per_mmbtu[contract_id] = float(scenario[field])
            variants.append({"scenario_name": scenario["scenario_name"], "cut_month": cut_month,
                             "shocks_usd_per_mmbtu": shocks_usd_per_mmbtu,
                             "exit_cost_multiplier": float(scenario["exit_cost_multiplier"]),
                             "basis_for_numbers": scenario["basis_for_numbers"]})
    return variants


def apply_joint_scenarios(book: pd.DataFrame, variants: list[dict],
                         liquidation_cost_usd: float) -> list[dict]:
    """Return price P&L, costs, and total P&L in USD for each joint scenario.
    Net exposures determine price risk; explicit gross-spread costs stay conservative.
    """
    rows = []
    for variant in variants:
        price_pnl_usd = 0.0
        for contract_id, exposure in book.iterrows():
            # Price P&L = signed MMBtu * shock in USD/MMBtu, summed over contracts.
            price_pnl_usd += float(exposure["exposure_mmbtu"]) * variant["shocks_usd_per_mmbtu"][contract_id]
        scenario_cost_usd = liquidation_cost_usd * variant["exit_cost_multiplier"]
        scenario_pnl_usd = price_pnl_usd - scenario_cost_usd
        rows.append({"scenario_name": variant["scenario_name"], "cut_month": variant["cut_month"],
                     "price_pnl_usd": price_pnl_usd, "liquidation_cost_usd": scenario_cost_usd,
                     "scenario_pnl_usd": scenario_pnl_usd, "scenario_loss_usd": max(0.0, -scenario_pnl_usd),
                     "basis_for_numbers": variant["basis_for_numbers"]})
    return rows


def worst_scenario_loss_usd(scenario_results: list[dict]) -> float:
    """Return the largest nonnegative scenario loss in USD.
    Missing or nonfinite scenarios produce NaN, never an apparent zero-risk budget.
    """
    if not scenario_results:
        return np.nan
    losses_usd = np.array([row["scenario_loss_usd"] for row in scenario_results], dtype=float)
    if not np.isfinite(losses_usd).all():
        return np.nan
    return float(losses_usd.max())


def standalone_loss_per_unit_usd(signal: dict, state: dict, cost_multiplier: float) -> float:
    """Calculate one pair's worst stress loss in USD with the shared production formula.
    Both trade directions and each scenario's separate exit-cost multiplier are respected.
    """
    metadata = contract_metadata(state)
    multiplier_mmbtu = float(metadata.loc[signal["near_contract_id"], "multiplier_mmbtu"])
    losses_usd = []
    for scenario in state["stress_scenarios"].to_dict("records"):
        cost_usd_per_mmbtu = float(signal["round_trip_cost_usd_per_mmbtu"])
        cost_usd_per_mmbtu *= cost_multiplier * float(scenario["exit_cost_multiplier"])
        loss_usd = H.stress_loss_per_unit_usd(int(signal["direction"]),
                    float(scenario["near_month_shock_usd_per_mmbtu"]),
                    float(scenario["far_month_shock_usd_per_mmbtu"]), cost_usd_per_mmbtu, multiplier_mmbtu)
        losses_usd.append(loss_usd)
    if not losses_usd or not np.isfinite(losses_usd).all():
        return np.nan
    return float(max(losses_usd))


# ---- Step 3: Estimate daily market risk with information known at the time ----
def daily_covariance(state: dict, contract_ids: list[str],
                     decision_date: pd.Timestamp) -> tuple[pd.DataFrame, int]:
    """Return covariance of daily USD/MMBtu changes and the complete-row count.
    Reindexing the supplied sessions leaves missing days blank; no stale prices are filled.
    """
    decision_time = H.decision_timestamp(decision_date)
    sessions = state["trading_calendar"]["session_date"]
    sessions = pd.to_datetime(sessions).drop_duplicates().sort_values()
    # NO-LOOKAHEAD: include only sessions completed at this decision.
    sessions = sessions.loc[sessions <= decision_time.normalize()].tail(S.COVARIANCE_LOOKBACK_DAYS + 1)
    prices = state["market_prices"]
    known = prices["contract_id"].isin(contract_ids) & prices["price_date"].isin(sessions)
    if "available_at" in prices:
        # NO-LOOKAHEAD: a same-date settlement cannot be used before it was available.
        known = known & prices["available_at"].le(decision_time)
    known = known & prices["quality_flag"].eq("ok")
    # Before: one row per date/contract. After: dates as rows and exact contracts as columns.
    panel = prices.loc[known].pivot(index="price_date", columns="contract_id", values="settle_usd_per_mmbtu")
    panel = panel.reindex(index=pd.DatetimeIndex(sessions), columns=contract_ids)
    # Daily change = today's settlement - the previous calendar session's settlement.
    changes_usd_per_mmbtu = panel.diff().dropna(how="any")
    observations = len(changes_usd_per_mmbtu)
    if observations < S.MIN_COVARIANCE_OBSERVATIONS:
        return pd.DataFrame(), observations
    return changes_usd_per_mmbtu.cov(), observations


def portfolio_volatility_usd(book: pd.DataFrame, state: dict,
                             decision_date: pd.Timestamp) -> tuple[float, int, str]:
    """Return one-day dollar standard deviation and a covariance coverage note.
    Exact contract labels are aligned before multiplication; forecast RMSE is separate.
    """
    active = book.loc[book["exposure_mmbtu"] != 0].sort_index()
    if active.empty:
        return 0.0, 0, "No net price exposure; transaction costs still matter."
    contract_ids = active.index.tolist()
    cache_key = (id(state["market_prices"]), H.decision_timestamp(decision_date), tuple(contract_ids),
                 S.COVARIANCE_LOOKBACK_DAYS, S.MIN_COVARIANCE_OBSERVATIONS)
    cache = state.setdefault("_risk_covariance_cache", {})
    if cache_key not in cache:
        cache[cache_key] = daily_covariance(state, contract_ids, decision_date)
    covariance, observations = cache[cache_key]
    if covariance.empty:
        return np.nan, observations, "Insufficient complete daily changes; covariance is unavailable, not zero."
    covariance = covariance.reindex(index=contract_ids, columns=contract_ids)
    if covariance.index.tolist() != contract_ids or covariance.columns.tolist() != contract_ids:
        raise ValueError("Covariance labels do not match the exposure labels.")
    exposure_mmbtu = active["exposure_mmbtu"].to_numpy(dtype=float)
    # Dollar variance = signed MMBtu' * covariance of USD/MMBtu changes * signed MMBtu.
    variance_usd_squared = float(exposure_mmbtu @ covariance.to_numpy() @ exposure_mmbtu)
    if not np.isfinite(variance_usd_squared) or variance_usd_squared < -np.finfo(float).eps:
        return np.nan, observations, "Covariance did not produce a valid nonnegative variance."
    return float(np.sqrt(max(0.0, variance_usd_squared))), observations, "Daily absolute changes; complete common sessions only."


# ---- Step 4: Evaluate the full book and bind every stated limit ----
def book_metrics(positions: list[dict], state: dict, decision_date: pd.Timestamp,
                 variants: list[dict], cost_multiplier: float,
                 include_covariance: bool = True) -> dict:
    """Return portfolio dollar stress, margin, and exact-month concentration.
    Gross spread margin is an explicit assumption, not an exchange margin calculation.
    Month concentration and the open-position count are reported for the audit trail
    and the daily marks; neither is a limit, so neither can block a trade.
    """
    book = net_book(positions, state)
    cost_usd = base_liquidation_cost_usd(positions, state, cost_multiplier)
    scenario_results = apply_joint_scenarios(book, variants, cost_usd)
    stress_loss_usd = worst_scenario_loss_usd(scenario_results) if positions else 0.0
    maximum_contracts, month_details = month_concentration(book)
    gross_spread_units = sum(int(position["units"]) for position in positions)
    # Assumed margin in USD = gross spread units * assumed margin per spread unit.
    margin_usd = gross_spread_units * S.MARGIN_PER_SPREAD_USD
    volatility_usd, observations, note = np.nan, 0, "Covariance not requested in this sizing iteration."
    if include_covariance:
        volatility_usd, observations, note = portfolio_volatility_usd(book, state, decision_date)
    return {"portfolio_stress_loss_usd": stress_loss_usd, "portfolio_volatility_usd": volatility_usd,
            "covariance_observations": observations, "covariance_note": note, "margin_usd": margin_usd,
            "max_month_contracts": maximum_contracts, "net_contracts_by_month": month_details,
            "open_positions_count": len(positions), "gross_spread_units": gross_spread_units,
            "scenario_results": scenario_results}


def portfolio_limits_pass(metrics: dict) -> bool:
    """Return whether the whole-book stress and margin limits pass, both in USD.
    An unknown stress loss fails closed; a covariance diagnostic is not a sizing limit.
    Month concentration and open-position counts are reported, never limited: this
    book is constrained in dollars, not by counting contracts or tickets.
    """
    loss_usd = metrics["portfolio_stress_loss_usd"]
    return bool(np.isfinite(loss_usd) and loss_usd <= S.PORTFOLIO_STRESS_BUDGET_USD
                and metrics["margin_usd"] <= S.MARGIN_BUDGET_USD)


def evaluate_book(open_positions: list[dict], state: dict, decision_date: pd.Timestamp,
                  cost_multiplier: float = 1.0) -> dict:
    """Evaluate the actual open book for daily monitoring, in USD and contract counts.
    Rejected trade attempts are not counted as actual-book risk breaches.
    """
    error = validate_scenarios(state, cost_multiplier)
    if error and open_positions:
        raise ValueError(error)
    book = net_book(open_positions, state)
    variants = scenario_variants(state, book.index.tolist())
    metrics = book_metrics(open_positions, state, decision_date, variants, cost_multiplier)
    loss_usd = metrics["portfolio_stress_loss_usd"]
    metrics["stress_limit_breached"] = bool(not np.isfinite(loss_usd) or loss_usd > S.PORTFOLIO_STRESS_BUDGET_USD)
    metrics["portfolio_limits_pass"] = portfolio_limits_pass(metrics)
    return metrics


def candidate_position(signal: dict, spread_units: int) -> dict:
    """Convert a candidate into the same position shape used for existing trades.
    Base costs stay unscaled so sensitivity multipliers are applied exactly once.
    """
    return {"near_contract_id": signal["near_contract_id"], "far_contract_id": signal["far_contract_id"],
            "direction": int(signal["direction"]), "units": int(spread_units),
            "entry_date": signal.get("forecast_date", pd.NaT),
            "round_trip_cost_usd_per_mmbtu": float(signal["round_trip_cost_usd_per_mmbtu"])}


def validate_candidate(signal: dict, state: dict) -> str:
    """Return a plain-English error for an invalid candidate, otherwise an empty string.
    Matching product, metadata, direction, and costs are checked before sizing.
    """
    metadata = contract_metadata(state)
    contract_ids = [signal.get("near_contract_id"), signal.get("far_contract_id")]
    if len(set(contract_ids)) != 2 or not all(contract_id in metadata.index for contract_id in contract_ids):
        return "Candidate needs two distinct known contract IDs."
    pair = metadata.loc[contract_ids]
    if not pair["product"].eq(S.TRADED_PRODUCT).all():
        return "Version 1 accepts WAH basis contracts only."
    multipliers_mmbtu = pair["multiplier_mmbtu"].astype(float)
    if not np.isfinite(multipliers_mmbtu).all() or (multipliers_mmbtu <= 0).any() or multipliers_mmbtu.nunique() != 1:
        return "Spread legs need equal finite positive MMBtu multipliers."
    if pair.iloc[0]["delivery_month"] >= pair.iloc[1]["delivery_month"]:
        return "The earlier contract must precede the later contract."
    if signal.get("direction") not in (-1, 1):
        return "No valid nonzero trading direction."
    cost_usd_per_mmbtu = float(signal.get("round_trip_cost_usd_per_mmbtu", np.nan))
    if not np.isfinite(cost_usd_per_mmbtu) or cost_usd_per_mmbtu < 0:
        return "Missing or invalid round-trip cost estimate."
    return ""


def limit_checks(signal: dict, metrics: dict, spread_units: int,
                 loss_per_unit_usd: float, decision_date: pd.Timestamp) -> list[dict]:
    """Return every binding policy check with its value, limit, units, and result.
    Per-trade loss uses the proposed integer size; portfolio checks include existing trades.
    """
    # Every binding limit is a dollar limit. Month concentration and the open-position
    # count are still reported in book_metrics, but neither caps a trade any more.
    specifications = [
        ("per_trade_stress_loss", spread_units * loss_per_unit_usd, S.PER_TRADE_LOSS_BUDGET_USD, "USD"),
        ("portfolio_stress_loss", metrics["portfolio_stress_loss_usd"], S.PORTFOLIO_STRESS_BUDGET_USD, "USD"),
        ("assumed_margin", metrics["margin_usd"], S.MARGIN_BUDGET_USD, "USD"),
    ]
    rows = []
    for name, actual_value, limit_value, units in specifications:
        rows.append({"recommendation_id": signal.get("recommendation_id", ""),
                     "date": H.decision_timestamp(decision_date), "limit_name": name,
                     "actual_value": actual_value, "limit_value": limit_value, "units": units,
                     "passed": bool(np.isfinite(actual_value) and actual_value <= limit_value),
                     "proposed_spread_units": spread_units, "check_type": "binding policy"})
    return rows


def risk_row_provenance(state: dict) -> dict:
    """Return the `source`/`market_input_source` pair every risk row carries.

    WHY THESE ROWS MAY NOT SAY "SYNTHETIC". risk_summary.csv, risk_checks.csv and
    scenario_results.csv held no `source` of their own, so `save_csv` filled in the
    run's default and three files that carry the pricing model's measured error --
    `worst_stress_loss_per_unit_usd` is built from it -- told a reader every number
    in them was fabricated. They are this risk model's own output over the pricing
    component's published stress magnitudes, applied to the run's market prices.

    The pricing half of the label is READ OFF the stress table the shocks actually
    came from, not retyped here, so a different component or a stale artefact
    cannot leave this sentence describing the wrong run.
    """
    stress = state.get("stress_scenarios")
    if stress is not None and "source" in getattr(stress, "columns", []):
        declared = sorted({str(value) for value in stress["source"].unique()})
    else:
        declared = []
    market_input = "SYNTHETIC" if state["mode"] == "synthetic" else "DERIVED FROM REAL INPUTS"
    basis = "; ".join(declared) if declared else "a stress table that declares no source"
    return {"source": (f"RISK MODEL OUTPUT: netting, stress losses and limit checks computed "
                       f"in this repository from {basis}, applied to {market_input} market "
                       f"prices; not a market observation and not fabricated data"),
            "market_input_source": market_input}


def _stamp_provenance(assessment: dict, provenance: dict) -> dict:
    """Write the risk rows' provenance onto the summary and both nested tables.
    One place, so a limit check and the scenario behind it can never disagree.
    """
    assessment.update(provenance)
    for nested in ("checks", "scenario_results"):
        for row in assessment.get(nested, []):
            row.update(provenance)
    return assessment


def invalid_assessment(signal: dict, decision_date: pd.Timestamp, reason: str) -> dict:
    """Return an explicit zero-size rejection when risk cannot be computed safely.
    A missing estimate stays unavailable instead of appearing to pass a dollar limit.
    """
    check = {"recommendation_id": signal.get("recommendation_id", ""), "date": H.decision_timestamp(decision_date),
             "limit_name": "valid_risk_inputs", "actual_value": 0, "limit_value": 1, "passed": False,
             "units": "boolean", "proposed_spread_units": 0, "check_type": "binding policy", "reason": reason}
    return {"recommendation_id": signal.get("recommendation_id", ""), "decision_date": H.decision_timestamp(decision_date),
            "max_units": 0, "worst_stress_loss_per_unit_usd": np.nan,
            "risk_permitted_units": 0, "desk_target_units": 0, "portfolio_stress_loss_usd": np.nan,
            "portfolio_volatility_usd": np.nan, "added_stress_loss_usd": np.nan, "margin_usd": np.nan,
            "max_month_contracts": np.nan, "covariance_observations": 0, "risk_reason": reason,
            "risk_context": "decision-time open book", "checks": [check], "scenario_results": []}


def desk_target_units(signal: dict, state: dict) -> int:
    """Return the desk's target spread units for this pair, from contract metadata.
    TARGET_LEG_MMBTU is MMBtu per leg, so the contract's own MMBtu/contract divides it.
    """
    metadata = contract_metadata(state)
    multiplier_mmbtu = float(metadata.loc[signal["near_contract_id"], "multiplier_mmbtu"])
    return H.desk_target_units(multiplier_mmbtu)


def size_search(signal: dict, open_positions: list[dict], state: dict, decision_date: pd.Timestamp,
                loss_per_unit_usd: float, variants: list[dict], cost_multiplier: float) -> tuple[int, list[dict]]:
    """Reduce whole spread units until every dollar limit passes, capped at the desk's target.
    Failed larger attempts remain in the audit table, preventing hidden limit overrides.

    THE DESK'S TARGET IS A CEILING, NOT A SUGGESTION. The descent used to start
    from the per-trade loss budget alone, which was a capital fraction unrelated to
    size and could permit well over the size the desk asked for. The approved size
    is min(risk-permitted, desk target). The cap is NOT added to limit_checks: that
    table is the three binding DOLLAR limits a human signs off, and the target is a
    desk instruction in MMBtu, not a risk limit. Both numbers are reported
    separately in risk_summary.csv as `risk_permitted_units` and
    `desk_target_units`, so a reader can always see which one bound.

    WHICH BOUND IS LOOSER IS A RISK-APPETITE SETTING, NOT A FACT.
    PER_TRADE_LOSS_BUDGET_USD is a stated share of CAPITAL_USD, set so the desk's
    current target is permitted with modest headroom, so on this book
    `maximum_units` comes back ABOVE the target and the target is what this min()
    picks. That is a property of today's numbers, not of the arithmetic: raise
    TARGET_LEG_MMBTU and the budget does NOT follow it, so the budget starts
    reducing the trade. It is a real limit and it can refuse.

    An earlier version made the budget the target's own stress loss, which made
    this min() an identity and the per-trade check `X <= X` at every target -- a
    limit that could not bind. trading/INTEGRATION.md records that, states what
    each setting of the appetite permits, and names the shares of capital.
    """
    # Two separate ceilings, each recorded: what risk permits, and what the desk wants.
    risk_permitted_units = H.maximum_units(S.PER_TRADE_LOSS_BUDGET_USD, loss_per_unit_usd)
    target_units = desk_target_units(signal, state)
    maximum_units = min(risk_permitted_units, target_units)
    tested_units = max(1, maximum_units)
    checks = []
    while tested_units >= 1:
        proposed_book = open_positions + [candidate_position(signal, tested_units)]
        metrics = book_metrics(proposed_book, state, decision_date, variants, cost_multiplier, False)
        attempted_checks = limit_checks(signal, metrics, tested_units, loss_per_unit_usd, decision_date)
        checks.extend(attempted_checks)
        if maximum_units >= tested_units and all(check["passed"] for check in attempted_checks):
            return tested_units, checks
        tested_units -= 1
    return 0, checks


def assess_candidate(signal: dict | pd.Series, open_positions: list[dict], state: dict,
                     decision_date: pd.Timestamp, cost_multiplier: float = 1.0) -> dict:
    """Return a risk-approved maximum size, checks, and joint scenario losses.
    Callers gate trading signals separately; a strong score cannot change risk budgets.
    """
    signal = dict(signal)
    provenance = risk_row_provenance(state)
    error = validate_candidate(signal, state) or validate_scenarios(state, cost_multiplier)
    if error:
        return _stamp_provenance(invalid_assessment(signal, decision_date, error), provenance)
    loss_per_unit_usd = standalone_loss_per_unit_usd(signal, state, cost_multiplier)
    if not np.isfinite(loss_per_unit_usd) or loss_per_unit_usd <= 0:
        return _stamp_provenance(invalid_assessment(
            signal, decision_date,
            "No positive finite scenario-loss estimate; sizing is blocked."), provenance)
    # Use the SAME contract universe and scenario variants for before/after comparisons.
    universe_book = net_book(open_positions + [candidate_position(signal, 1)], state)
    variants = scenario_variants(state, universe_book.index.tolist())
    max_units, checks = size_search(signal, open_positions, state, decision_date, loss_per_unit_usd, variants, cost_multiplier)
    final_positions = list(open_positions)
    if max_units > 0:
        final_positions.append(candidate_position(signal, max_units))
    metrics = book_metrics(final_positions, state, decision_date, variants, cost_multiplier)
    previous = book_metrics(open_positions, state, decision_date, variants, cost_multiplier, False)
    failed_limits = sorted({check["limit_name"] for check in checks if not check["passed"]})
    # Both ceilings are reported, so a reader can see which one bound the size.
    risk_permitted_units = H.maximum_units(S.PER_TRADE_LOSS_BUDGET_USD, loss_per_unit_usd)
    target_units = desk_target_units(signal, state)
    reason = "Approved within all binding limits; human review and entry rechecks still required."
    if max_units == 0:
        reason = "Rejected by risk: " + ", ".join(failed_limits)
    elif max_units >= target_units and risk_permitted_units > target_units:
        reason = (f"Approved at the desk target of {target_units} spread units "
                  f"({S.TARGET_LEG_MMBTU:,.0f} MMBtu per leg); the dollar limits alone would "
                  f"have permitted {risk_permitted_units}. Human review and entry rechecks "
                  "still required.")
    metrics.update({"recommendation_id": signal.get("recommendation_id", ""), "decision_date": H.decision_timestamp(decision_date),
                    "max_units": max_units, "worst_stress_loss_per_unit_usd": loss_per_unit_usd,
                    "risk_permitted_units": risk_permitted_units, "desk_target_units": target_units,
                    "added_stress_loss_usd": metrics["portfolio_stress_loss_usd"] - previous["portfolio_stress_loss_usd"],
                    "risk_reason": reason, "risk_context": "decision-time open book", "checks": checks})
    return _stamp_provenance(metrics, provenance)


# ---- Step 5: Save provisional checks; the ledger later supplies the actual book ----
def serializable_summary(assessment: dict) -> dict:
    """Keep scalar assessment fields for a CSV row, removing nested audit tables.
    Detailed checks and scenarios are saved separately instead of opaque list strings.
    """
    result = {}
    for key, value in assessment.items():
        if key not in ("checks", "scenario_results"):
            result[key] = value
    return result


def main(state: dict | None = None) -> dict:
    """Run provisional candidate checks and return DataFrames in the shared state.
    These initial empty-book checks never replace the ledger's chronological risk checks.
    """
    if state is None or "signals" not in state:
        from src.step04_trading_signals import main as signals_main
        state = signals_main(state)
    summaries, checks, scenarios = [], [], []
    for signal in state["signals"].to_dict("records"):
        if not bool(signal.get("candidate", False)):
            continue
        assessment = assess_candidate(signal, [], state, pd.Timestamp(signal["decision_time"]))
        assessment["risk_context"] = "PROVISIONAL empty book; ledger must recheck the actual open book"
        summaries.append(serializable_summary(assessment))
        checks.extend(assessment["checks"])
        for scenario in assessment["scenario_results"]:
            scenario.update({"recommendation_id": signal["recommendation_id"], "date": signal["decision_time"]})
            scenarios.append(scenario)
    state["risk_summary"] = pd.DataFrame(summaries)
    state["risk_checks"] = pd.DataFrame(checks)
    state["scenario_results"] = pd.DataFrame(scenarios)
    for name in ("risk_summary", "risk_checks", "scenario_results"):
        H.save_csv(state[name], S.OUTPUT_DIR / "risk" / f"{name}.csv", state["mode"])
    print(f"Risk: {len(summaries)} candidate assessments. Whole-book limits are rechecked chronologically in the ledger.")
    return state


if __name__ == "__main__":
    main()
