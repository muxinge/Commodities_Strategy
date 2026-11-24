"""
=====================================================================
step08_validation.py
PLAN SECTION: 7f. Validate the TRADING POLICY, not the price forecast
WHAT THIS DOES: Evaluates the human decision ledger, the systematic shadow
                books, the threshold choice, and cost sensitivity. Human
                decisions remain separate from rules.
READS:  signals, current input tables, the human ledger, and the pricing
        component's OWN published forecast error through pricing_bridge
WRITES: output/validation/*.csv and summary.txt
KEY FORMULA: dollar drawdown = previous cumulative equity peak - equity.
=====================================================================

WHAT THIS FILE NO LONGER DOES, AND WHY. It used to score the price forecast as
well: a model-versus-baseline comparison table, a seasonal error breakdown, a
signal-strength bucket table, and four summary blocks of RMSE. The pricing
component already scores the same forecast over its whole published history
(`pricing/waha_netback/runs/forecast/backtest.csv` and `metrics.json`), so that
half was a second copy of the pricing model's own work. The standing rule for
this integration is that where the risk model duplicates the pricing model, the
risk model's copy is deleted; it was applied to the forecast and not to the
validation of it, which was the mistake. The four artefacts
(`pricing_comparison`, `pricing_evaluation`, `pricing_by_season`,
`signal_buckets`) and the thirteen functions behind them are gone.

WHAT SURVIVES IS WHAT THE PRICING MODEL DOES NOT DO: evaluate a trading policy.
The human decision ledger, the paper and shadow books, the portfolio metrics,
the cost-sensitivity sweep and the threshold machinery are all kept.
`published_pricing_accuracy_lines` quotes the component's published error where a
reader needs it, and recomputes nothing.
"""

from pathlib import Path
import sys

import numpy as np
import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import step00_settings as S
from src import step01_helpers as H
from src import step07_paper_ledger as L

# trading/ is APPENDED, never inserted, for the same reason step03 appends it: a
# stale duplicate `src` package used to live there and prepending would let a later
# `from src import ...` resolve to it. That copy is archived at trading/_archive/src.
TRADING_DIR = Path(__file__).resolve().parents[2]
if str(TRADING_DIR) not in sys.path:
    sys.path.append(str(TRADING_DIR))

import pricing_bridge as bridge  # noqa: E402


# ---- Step 1: Declare date windows before selecting the threshold ----.

def chronological_splits(state: dict) -> dict:
    """Return consecutive 60/20/20-style windows from observed market dates.
    Fractions come from settings; windows contain dates rather than shuffled rows.
    Different contracts on the same date cannot leak across the split boundary.

    THESE ARE POLICY WINDOWS, NOT A MODEL FIT. Nothing in this pipeline is fitted:
    the forecast is read from the pricing component. The windows exist so that the
    score threshold is tuned on one period and the frozen policy is replayed on a
    later one. The first window is named `training` because that is the label the
    signals carry; no training happens in it.
    """
    dates = pd.to_datetime(state["market_prices"]["price_date"])
    dates = dates.drop_duplicates().sort_values().reset_index(drop=True)
    if len(dates) < 10:
        raise ValueError("At least ten distinct price dates are required for chronological validation.")
    training_end_index = max(1, int(len(dates) * S.TRAIN_FRACTION))
    validation_end_index = int(len(dates) * (S.TRAIN_FRACTION + S.VALIDATION_FRACTION))
    validation_end_index = min(len(dates) - 1, max(training_end_index + 1, validation_end_index))
    return {
        "training": (dates.iloc[0], dates.iloc[training_end_index - 1]),
        "validation": (dates.iloc[training_end_index], dates.iloc[validation_end_index - 1]),
        "test": (dates.iloc[validation_end_index], dates.iloc[-1]),
    }


def split_name(forecast_date: pd.Timestamp, splits: dict) -> str:
    """Assign one forecast date to its chronological evaluation window.
    Returns a label; missing dates cannot silently enter the test sample.
    """
    for name, (first_date, last_date) in splits.items():
        if first_date <= forecast_date <= last_date:
            return name
    return "outside"


def evaluation_state(state: dict, first_date: pd.Timestamp,
                      last_date: pd.Timestamp, require_matured: bool) -> dict:
    """Copy shared inputs but restrict the signals eligible for this replay.
    Validation tuning requires target dates inside its own window.
    This purges labels that would depend on outcomes from the later test period.
    """
    result = dict(state)
    signals = state["signals"].copy()
    if signals.empty:
        result["signals"] = signals
        return result
    forecast_dates = pd.to_datetime(signals["forecast_date"])
    selected = (forecast_dates >= first_date) & (forecast_dates <= last_date)
    if require_matured:
        # NO-LOOKAHEAD: every tuning trade must mature before the validation cutoff.
        selected = selected & (pd.to_datetime(signals["target_date"]) <= last_date)
    result["signals"] = signals.loc[selected].copy()
    return result


def complete_horizon(state: dict, contract_ids: list[str], forecast_date: pd.Timestamp,
                      target_date: pd.Timestamp) -> bool:
    """Check evaluation labels against the same observed-row horizon as training.
    This uses future rows ONLY to decide whether an outcome is measurable.
    Missing intermediate observations cannot quietly turn a 20-row target into 19.
    """
    for contract_id in contract_ids:
        # NO-LOOKAHEAD: this is a retrospective label check, never a signal feature.
        actual_target = H.trading_days_ahead(contract_id, forecast_date,
                                             S.HORIZON_TRADING_DAYS, state["market_prices"])
        if pd.isna(actual_target) or actual_target != target_date.normalize():
            return False
    return True


# ---- Step 2: Attach the realized outcome of each dated spread signal ----.

def trading_evaluation_rows(state: dict, splits: dict) -> pd.DataFrame:
    """Attach future same-pair changes to signals only for evaluation.
    Changes are USD/MMBtu; no contract rolling or generic front-month substitution.
    Outcome dates must be inside the corresponding split window.
    """
    rows = []
    for signal in state["signals"].to_dict("records"):
        name = split_name(pd.Timestamp(signal["forecast_date"]).normalize(), splits)
        target_date = pd.to_datetime(signal.get("target_date"), errors="coerce")
        if name == "outside" or pd.isna(target_date) or target_date > splits[name][1]:
            continue
        if not complete_horizon(state, [str(signal["near_contract_id"]), str(signal["far_contract_id"])],
                                pd.Timestamp(signal["forecast_date"]), target_date):
            continue
        near_row, far_row = L.pair_rows(signal, state, target_date)
        if near_row is None:
            continue
        actual_spread_usd_per_mmbtu = float(near_row["settle_usd_per_mmbtu"]) - float(far_row["settle_usd_per_mmbtu"])
        realized_change_usd_per_mmbtu = actual_spread_usd_per_mmbtu - float(signal["spread_usd_per_mmbtu"])
        record = dict(signal)
        record.update(split=name, actual_spread_usd_per_mmbtu=actual_spread_usd_per_mmbtu,
            realized_change_usd_per_mmbtu=realized_change_usd_per_mmbtu,
            error_usd_per_mmbtu=actual_spread_usd_per_mmbtu-float(signal["forecast_spread_usd_per_mmbtu"]))
        rows.append(record)
    return pd.DataFrame(rows)


# ---- Step 3: Measure whole portfolios including open positions and costs ----.

def portfolio_rows(ledger: dict) -> pd.DataFrame:
    """Return one aggregate row per marked session from the ledger.
    This avoids summing aggregate equity together with its component trades.
    """
    marks = ledger["daily_marks"]
    if marks.empty:
        return marks
    return marks[marks["row_type"] == "portfolio"].sort_values("date").copy()


def non_overlapping_count(positions: pd.DataFrame) -> int:
    """Count a greedy set of completed trades whose calendar intervals do not overlap.
    This is a descriptive count, not proof that the observations are independent.
    """
    if positions.empty:
        return 0
    completed = positions[positions["status"] == "closed"].sort_values("exit_date")
    last_exit_date = pd.Timestamp.min
    count = 0
    for row in completed.to_dict("records"):
        if pd.Timestamp(row["entry_date"]) > last_exit_date:
            count += 1
            last_exit_date = pd.Timestamp(row["exit_date"])
    return count


def distinct_event_count(positions: pd.DataFrame, state: dict,
                          last_date: pd.Timestamp) -> int:
    """Count named pipeline events announced while an affected position was held.
    Returns actual unique event IDs, without claiming the events caused profits.
    """
    if positions.empty or state["pipeline_events"].empty:
        return 0
    event_ids = set()
    for event in state["pipeline_events"].to_dict("records"):
        announced_at = pd.Timestamp(event["announced_at"])
        for position in positions.to_dict("records"):
            final_date = pd.to_datetime(position.get("exit_date"), errors="coerce")
            if pd.isna(final_date):
                final_date = last_date
            held = H.end_of_day(position["entry_date"]) <= announced_at <= H.end_of_day(final_date)
            affected = str(event["delivery_month_affected"]) in (str(position.get("near_delivery_month")), str(position.get("far_delivery_month")))
            if held and affected:
                event_ids.add(str(event["event_id"]))
    return len(event_ids)


def portfolio_metrics(ledger: dict, state: dict, label: str) -> dict:
    """Compute USD P&L, drawdown, turnover, and actual-book risk breaches.
    Ending open positions are marked, not assigned invented liquidation prices.
    Missing marks leave final P&L unavailable instead of reporting stale equity.
    """
    marks = portfolio_rows(ledger)
    positions = ledger["positions"]
    metrics = {"scope": label, "net_pnl_usd": np.nan, "max_drawdown_usd": np.nan,
        "number_of_trades": len(positions), "closed_trades": 0, "open_trades": 0,
        "non_overlapping_completed_trades": non_overlapping_count(positions),
        "stress_limit_breach_days": 0, "missing_mark_days": 0,
        "turnover_contract_sides": 0, "turnover_mmbtu": 0.0, "distinct_events_while_held": 0}
    if not marks.empty:
        equity_usd = pd.to_numeric(marks["equity_usd"], errors="coerce")
        # Dollar drawdown = previous cumulative peak (including initial zero) - equity.
        peaks_usd = equity_usd.cummax().clip(lower=0.0)
        metrics.update(net_pnl_usd=float(equity_usd.iloc[-1]),
            max_drawdown_usd=float((peaks_usd-equity_usd).max()),
            missing_mark_days=int(equity_usd.isna().sum()),
            stress_limit_breach_days=int(marks.get("stress_limit_breached", pd.Series(False, index=marks.index)).sum()))
        metrics["distinct_events_while_held"] = distinct_event_count(positions, state, pd.Timestamp(marks["date"].iloc[-1]))
    add_trade_metrics(metrics, positions)
    return metrics


def add_trade_metrics(metrics: dict, positions: pd.DataFrame) -> None:
    """Add trade counts and turnover in contract sides and MMBtu to a summary.
    Each entry trades two legs; a completed round trip has four contract sides.
    These units remain meaningful even when a basis price is negative.
    """
    if positions.empty:
        return
    closed = positions["status"] == "closed"
    metrics["closed_trades"] = int(closed.sum())
    metrics["open_trades"] = int((~closed).sum())
    entry_sides = 2 * positions["units"].astype(int)
    exit_sides = 2 * positions["units"].astype(int) * closed.astype(int)
    metrics["turnover_contract_sides"] = int((entry_sides + exit_sides).sum())
    metrics["turnover_mmbtu"] = float(((entry_sides + exit_sides) * positions["multiplier_mmbtu"]).sum())


def worst_trades(ledger: dict, label: str) -> pd.DataFrame:
    """Return up to five worst completed trades by net USD P&L.
    Open positions remain in portfolio equity but are not called realized losses.
    """
    positions = ledger["positions"]
    if positions.empty:
        return pd.DataFrame(columns=["scope", "trade_id", "pnl_usd"])
    closed = positions[positions["status"] == "closed"].copy()
    result = closed.sort_values("pnl_usd").head(5).copy()
    result.insert(0, "scope", label)
    return result


# ---- Step 4: Tune only on validation; freeze before evaluating test ----.

def choose_validation_threshold(state: dict, splits: dict) -> tuple:
    """Choose among a small predeclared grid using validation-window net P&L.
    Returns the frozen threshold and full tuning table, including losing policies.
    No test date, test trade, or test outcome participates in this choice.
    """
    first_date, last_date = splits["validation"]
    validation_state = evaluation_state(state, first_date, last_date, True)
    rows = []
    for threshold in S.VALIDATION_SCORE_THRESHOLDS:
        ledger = L.simulate_ledger(validation_state, automatic=True,
            start_date=first_date, end_date=last_date, score_threshold=float(threshold))
        metrics = portfolio_metrics(ledger, validation_state, "validation systematic shadow")
        metrics.update(score_threshold=float(threshold),
                       distance_from_default=abs(float(threshold)-S.SIGNAL_SCORE_THRESHOLD))
        rows.append(metrics)
    tuning = pd.DataFrame(rows)
    usable = tuning[np.isfinite(tuning["net_pnl_usd"])].copy()
    if usable.empty:
        return float(S.SIGNAL_SCORE_THRESHOLD), tuning
    # Ties favor less turnover and then the declared default; test data are absent.
    usable = usable.sort_values(["net_pnl_usd", "turnover_contract_sides", "distance_from_default"],
                                ascending=[False, True, True])
    return float(usable.iloc[0]["score_threshold"]), tuning


def test_cost_sensitivity(state: dict, splits: dict, threshold: float) -> tuple:
    """Evaluate the frozen policy at predeclared costs, without retuning on test.
    Returns metrics and the base-cost test ledger; quoted costs change via widths.
    Each replay remains a labeled systematic research simulation.
    """
    first_date, last_date = splits["test"]
    test_state = evaluation_state(state, first_date, last_date, False)
    rows = []
    base_ledger = None
    for cost_multiplier in S.COST_MULTIPLIERS:
        ledger = L.simulate_ledger(test_state, automatic=True, cost_multiplier=float(cost_multiplier),
            start_date=first_date, end_date=last_date, score_threshold=threshold)
        metrics = portfolio_metrics(ledger, test_state, "test systematic shadow")
        metrics.update(cost_multiplier=float(cost_multiplier), score_threshold=threshold)
        rows.append(metrics)
        if float(cost_multiplier) == 1.0:
            base_ledger = ledger
    if base_ledger is None:
        raise ValueError("COST_MULTIPLIERS must include 1.0 for the base test portfolio.")
    return pd.DataFrame(rows), base_ledger


def save_validation_tables(tables: dict, mode: str) -> None:
    """Write evaluation tables with the common mode guard and provenance banner.
    CSV outputs stay separate from human-ledger decisions and positions.
    """
    for name, table in tables.items():
        H.save_csv(table, S.OUTPUT_DIR / "validation" / (name + ".csv"), mode)


def format_number(value: object, decimals: int = 2) -> str:
    """Format a numeric metric without hiding an unavailable result.
    This is presentation only; NaN remains an explicit unknown in source CSVs.
    """
    try:
        numeric_value = float(value)
    except (TypeError, ValueError):
        return "unavailable"
    if not np.isfinite(numeric_value):
        return "unavailable"
    return f"{numeric_value:,.{decimals}f}"


def metric_summary_lines(metrics: dict) -> list[str]:
    """Convert a portfolio summary to clear text with its dollar and quantity units.
    Risk breaches refer to the held book, not correctly rejected trade proposals.
    """
    if int(metrics.get("number_of_trades", 0) or 0) == 0:
        # A block of zeros reads as a measured result. It is not one: no trade was
        # ever placed in this window, so the P&L, the drawdown and the turnover below
        # are all vacuously zero.
        return [
            f"Scope: {metrics['scope']}",
            "  NOT EVALUATED: 0 trades were placed in this window, so every figure "
            "below is vacuously zero and none of it measures the strategy.",
            f"  Net P&L including marked open positions: USD {format_number(metrics['net_pnl_usd'])}",
            f"  Maximum observed dollar drawdown: USD {format_number(metrics['max_drawdown_usd'])}",
            f"  Trades: {metrics['number_of_trades']} ({metrics['closed_trades']} closed; {metrics['open_trades']} open)",
            f"  Missing-mark days: {metrics['missing_mark_days']}",
        ]
    return [
        f"Scope: {metrics['scope']}",
        f"  Net P&L including marked open positions: USD {format_number(metrics['net_pnl_usd'])}",
        f"  Maximum observed dollar drawdown: USD {format_number(metrics['max_drawdown_usd'])}",
        f"  Trades: {metrics['number_of_trades']} ({metrics['closed_trades']} closed; {metrics['open_trades']} open)",
        f"  Non-overlapping completed trade intervals: {metrics['non_overlapping_completed_trades']}",
        f"  Stress-limit breach days in held book: {metrics['stress_limit_breach_days']}",
        f"  Missing-mark days: {metrics['missing_mark_days']}",
        f"  Turnover: {metrics['turnover_contract_sides']} contract sides; {format_number(metrics['turnover_mmbtu'], 0)} MMBtu",
        f"  Named pipeline events announced while an affected position was held: {metrics['distinct_events_while_held']}",
    ]


def trade_count(table: pd.DataFrame | None) -> int:
    """Return the largest trade count in a policy-replay table, or zero.
    What tests a trading policy is whether it placed a trade, not a forecast count.
    """
    if table is None or len(table) == 0 or "number_of_trades" not in table.columns:
        return 0
    traded = pd.to_numeric(table["number_of_trades"], errors="coerce").fillna(0)
    return int(traded.max())


def published_pricing_accuracy_lines(model: str = S.PRICING_FORECAST_MODEL) -> list[str]:
    """Quote the pricing component's OWN published forecast error; score nothing.

    WHY THERE IS NO COMPARISON TABLE HERE ANY MORE. This file used to score the
    price forecast itself and set it against a no-change baseline. The component
    already scores the same forecast over its whole published history, so that was
    a second copy of the pricing model's work, and the rule for this integration is
    that the risk model's copy of anything the pricing model owns gets deleted.

    Every figure below is READ through trading/pricing_bridge.py from the
    component's published artefacts and printed. Nothing here is recomputed, and
    nothing here is this system's own measurement.
    """
    stats = bridge.measured_error_stats(model)
    return [
        "",
        f"FORECAST ACCURACY IS NOT SCORED HERE. The forecast is read from the {model} "
        f"pricing component, which scores itself and publishes the result; this file "
        f"evaluates the TRADING POLICY only. The component's published out-of-sample "
        f"error, read from {stats['evidence']} and recomputed nowhere in this system:",
        f"  level RMSE {stats['level_rmse_usd_per_mmbtu']:,.5f}, MAE "
        f"{stats['level_mae_usd_per_mmbtu']:,.5f}, max|e| "
        f"{stats['level_max_abs_usd_per_mmbtu']:,.5f} USD/MMBtu over "
        f"{stats['n_months']} months ({stats['first_month']}..{stats['last_month']}).",
        f"  adjacent-month SPREAD RMSE {stats['spread_rmse_usd_per_mmbtu']:,.5f}, max "
        f"{stats['spread_max_abs_usd_per_mmbtu']:,.5f} USD/MMBtu over "
        f"{stats['n_adjacent_pairs']} adjacent pairs. That is the error a near-minus-far "
        "position actually runs, and it is what the stress table is built from.",
        "  Those months are NOWCASTS priced from their own realised balance, and the "
        "pricing run was issued after every decision date in this system; step03 states "
        "both, per run and per forecast row.",
    ]


def threshold_lines(threshold: float, splits: dict,
                    tuning: pd.DataFrame | None = None,
                    sensitivity: pd.DataFrame | None = None) -> list[str]:
    """State the selected threshold together with what, if anything, tested it.

    A threshold printed beside an untested window reads as a result it is not. The
    test is now counted in TRADES placed by the frozen policy: a count of evaluated
    forecasts measured the pricing model, which this file no longer does.
    """
    lines = [""]
    tested_trades = trade_count(sensitivity)
    if sensitivity is not None and tested_trades == 0:
        lines.append(f"Validation-selected threshold: {threshold:g}. It was frozen before "
                     "the test window and then NEVER TESTED: the frozen policy placed "
                     "0 trades there. Read this as an untested setting, not as a result.")
    elif sensitivity is not None:
        lines.append(f"Validation-selected threshold: {threshold:g}, frozen before the test "
                     f"window, where the policy placed up to {tested_trades} trades.")
    else:
        lines.append(f"Validation-selected threshold: {threshold:g}, chosen on the "
                     "validation window only.")
    if tuning is not None and len(tuning) and "number_of_trades" in tuning.columns:
        tuned_trades = trade_count(tuning)
        if tuned_trades == 0:
            lines.append(f"  The selection itself rests on NO EVIDENCE: every threshold in "
                         f"the predeclared grid produced 0 trades over the validation "
                         f"window, so the figure above is the declared default surviving a "
                         f"tie among {len(tuning)} empty results, not a choice made on "
                         "measured P&L.")
        else:
            lines.append(f"  Selection evidence: the grid produced up to "
                         f"{tuned_trades} trades over the validation window.")
    lines.extend([
        f"Active human-ledger settings threshold remains {S.SIGNAL_SCORE_THRESHOLD:g}; "
        "validation never rewrites it.",
        "Validation tuning excludes signals whose target falls after the validation cutoff.",
        "Policy tuning may not use test-window outcomes. Nothing in this pipeline is "
        "fitted, so there is no model refit to describe."])
    return lines


def summary_text(state: dict, splits: dict, threshold: float, human_metrics: dict,
                  sensitivity: pd.DataFrame) -> str:
    """Explain the policy evaluation and its limits without claiming synthetic alpha.
    The resulting plain text separates the threshold choice, the human book, and P&L.
    Forecast error is quoted from the pricing component, never measured here.
    """
    lines = ["WAHA BASIS CALENDAR SPREAD TRADING-POLICY VALIDATION", "",
             "Chronological windows (policy tuning and replay; nothing is fitted):"]
    for name, (first_date, last_date) in splits.items():
        lines.append(f"  {name}: {first_date.date()} through {last_date.date()}")
    lines.extend(published_pricing_accuracy_lines())
    lines.extend(threshold_lines(threshold, splits, state.get("_threshold_tuning"), sensitivity))
    lines.extend(["", "Per-signal realized spread changes are in trading_evaluation.csv. "
                  "Scaled scores are not win probabilities.", ""])
    lines.extend(metric_summary_lines(human_metrics))
    for row in sensitivity.to_dict("records"):
        lines.extend(["", f"Predeclared cost multiplier: {row['cost_multiplier']:g}x"])
        lines.extend(metric_summary_lines(row))
    lines.extend(limitation_lines(state))
    return "\n".join(lines) + "\n"


def limitation_lines(state: dict) -> list[str]:
    """State practical limits that materially change interpretation of results.
    Synthetic profitability cannot establish a market edge or tradable liquidity.
    """
    lines = ["", "Interpretation and safeguards:"]
    lines += [
        "- Synthetic results test program plumbing only; they provide no evidence of real Waha profitability.",
        "- The explicit practice calendar uses weekdays, not a verified historical exchange-holiday calendar.",
        "- Overlapping 20-session outcomes share the same price history; the trades here are not independent seasons.",
        "- Non-overlapping trade intervals are a descriptive count, not a statistical independence claim.",
        "- Human results and automatic systematic shadow results are separate; no real orders are sent.",
        "- Stops seek an exit at the next observable price. They do not cap losses during gaps.",
        "- Open positions remain marked at the data endpoint; no final exit is invented.",
        "- If mark gaps occur, drawdown is only the maximum visible in complete observations and may understate risk.",
        "- Market-data entitlements, commissions, margin, scenarios, and liquidity rules must be verified for real mode.",
        "- No 99% VaR is estimated here. Scenario budgets are the main risk limits.",
        "- Test outcomes must not be used to revise the threshold and then relabel the same dates as untouched test."]
    if state["mode"] == "real":
        # Matched on content, not on position: a line prepended above this point used
        # to shift the two indexes and rewrite the wrong caveats.
        replacements = {
            "- Synthetic results test program plumbing only; they provide no evidence of real Waha profitability.":
                "- Real-data research depends on correct contract mapping, prices, data vintages, and an independently verified session calendar.",
            "- The explicit practice calendar uses weekdays, not a verified historical exchange-holiday calendar.":
                "- Exchange sessions were supplied locally; verify them against the applicable exchange calendar."}
        lines = [replacements.get(line, line) for line in lines]
    return lines


def insufficient_history(state: dict) -> dict:
    """Write an explicit unavailable result when too few market dates exist.
    No fabricated performance statistics or successful backtest are produced.
    """
    text = ("VALIDATION NOT AVAILABLE\nFewer than ten distinct price dates were supplied.\n"
            "Keep collecting actual observations; no chronological performance claim is made.\n")
    H.save_text(text, S.OUTPUT_DIR / "validation" / "summary.txt", state["mode"])
    state.update(validation_tables={}, selected_validation_threshold=S.SIGNAL_SCORE_THRESHOLD,
                 validation_summary=text)
    print("Validation unavailable: fewer than ten distinct observed price dates.")
    return state


def retire_deleted_artefacts() -> None:
    """Delete the four artefacts of the removed forecast-scoring half, if present.

    They were written by code that no longer exists. Left on disk they would be
    read as this run's working, and `pricing_comparison.csv` in particular carried
    the pricing model's own RMSE under the unqualified synthetic banner. step03 does
    the same for the deleted feature pipeline's two files.
    """
    folder = S.OUTPUT_DIR / "validation"
    for retired in ("pricing_comparison.csv", "pricing_evaluation.csv",
                    "pricing_by_season.csv", "signal_buckets.csv"):
        (folder / retired).unlink(missing_ok=True)


def main(state: dict | None = None) -> dict:
    """Run the signal, human-ledger, and shadow-portfolio policy evaluation.
    Standalone execution rebuilds prerequisites; outputs preserve the data mode.
    The price forecast is NOT scored here; the pricing component scores its own.
    """
    if state is None:
        state = L.main()
    if state["market_prices"]["price_date"].nunique() < 10:
        return insufficient_history(state)
    splits = chronological_splits(state)
    trading_rows = trading_evaluation_rows(state, splits)
    threshold, tuning = choose_validation_threshold(state, splits)
    # The summary reads the tuning table so it can say whether the selection rested on
    # any trades at all; a tie among empty results is not a choice made on evidence.
    state["_threshold_tuning"] = tuning
    sensitivity, test_ledger = test_cost_sensitivity(state, splits, threshold)
    human_ledger = state.get("human_ledger", state)
    human_metrics = portfolio_metrics(human_ledger, state, "human decision ledger (whole supplied history)")
    tables = {"trading_evaluation": trading_rows, "threshold_validation": tuning,
        "test_cost_sensitivity": sensitivity, "human_portfolio_metrics": pd.DataFrame([human_metrics]),
        "worst_five_human_trades": worst_trades(human_ledger, "human decision ledger"),
        "worst_five_test_shadow_trades": worst_trades(test_ledger, "test systematic shadow"),
        "test_shadow_positions": test_ledger["positions"], "test_shadow_daily_marks": test_ledger["daily_marks"]}
    save_validation_tables(tables, state["mode"])
    retire_deleted_artefacts()
    text = summary_text(state, splits, threshold, human_metrics, sensitivity)
    H.save_text(text, S.OUTPUT_DIR / "validation" / "summary.txt", state["mode"])
    state.update(validation_tables=tables, selected_validation_threshold=threshold, validation_summary=text)
    print(f"Validation: threshold {threshold:g} selected on the validation window only.")
    print("Trading-policy results only. The price forecast is scored by the pricing "
          "component, whose published error this summary quotes and does not recompute.")
    print("Human decisions are separate from the systematic shadow cost-sensitivity runs.")
    print("Synthetic results check the implementation and cannot establish a market edge.")
    return state


if __name__ == "__main__":
    main()
