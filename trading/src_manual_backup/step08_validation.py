"""
step08_validation.py
PLAN SECTION: 7f. Validate pricing, trading, and portfolio results
WHAT THIS DOES: Separates chronological training, validation, and test
                windows. Human decisions remain separate from rules.
READS:  forecasts, signals, current input tables, and human ledger
WRITES: output/validation/*.csv and summary.txt
KEY FORMULA: RMSE = sqrt(mean((realized price - forecast price)^2))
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
from src import step07_paper_ledger as L


# ---- Step 1: Declare date windows before selecting the threshold ----.

def chronological_splits(state: dict) -> dict:
    """Return consecutive 60/20/20-style windows from observed market dates.
    Fractions come from settings; windows contain dates rather than shuffled rows.
    Different contracts on the same date cannot leak across the split boundary.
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


def root_mean_square(values: pd.Series) -> float:
    """Calculate RMSE in the same USD/MMBtu units as forecast errors.
    Returns NaN for no observations instead of presenting zero error as success.
    """
    finite_values = pd.to_numeric(values, errors="coerce").dropna()
    if finite_values.empty:
        return np.nan
    # RMSE = square root of mean squared forecast error.
    return float(np.sqrt(np.mean(np.square(finite_values.to_numpy(dtype=float)))))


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


# ---- Step 2: Compare pricing models on identical contracts and outcomes ----.

def pricing_evaluation_rows(state: dict, splits: dict) -> pd.DataFrame:
    """Attach actual same-contract outcomes solely for forecast evaluation.
    Forecast prices and errors are USD/MMBtu; these labels never enter a model fit.
    Target dates beyond the split cutoff are excluded from that split's report.
    """
    L.prepare_price_lookup(state)
    rows = []
    for forecast in state["forecasts"].to_dict("records"):
        forecast_date = pd.Timestamp(forecast["forecast_date"]).normalize()
        name = split_name(forecast_date, splits)
        target_date = pd.to_datetime(forecast.get("target_date"), errors="coerce")
        if name == "outside" or pd.isna(target_date) or target_date > splits[name][1]:
            continue
        if not complete_horizon(state, [str(forecast["contract_id"])], forecast_date, target_date):
            continue
        actual = state["_ledger_price_lookup"].get((str(forecast["contract_id"]), target_date.normalize()))
        predicted_price_usd_per_mmbtu = float(forecast.get("forecast_price_usd_per_mmbtu", np.nan))
        if actual is None or actual.get("quality_flag") != "ok" or not np.isfinite(predicted_price_usd_per_mmbtu):
            continue
        actual_price_usd_per_mmbtu = float(actual["settle_usd_per_mmbtu"])
        record = dict(forecast)
        record.update(split=name, actual_price_usd_per_mmbtu=actual_price_usd_per_mmbtu,
                      forecast_error_usd_per_mmbtu=actual_price_usd_per_mmbtu-predicted_price_usd_per_mmbtu)
        rows.append(record)
    return pd.DataFrame(rows)


def pricing_comparison(evaluation: pd.DataFrame) -> pd.DataFrame:
    """Compare fitted and no-change forecasts on the exact same observations.
    Returns RMSE and average error in USD/MMBtu, with sample counts.
    Unavailable fitted forecasts cannot improve results by quietly changing sample.
    """
    rows = []
    if evaluation.empty:
        return pd.DataFrame(columns=["split", "model_name", "n_forecasts", "rmse_usd_per_mmbtu"])
    keys = ["forecast_date", "contract_id", "target_date"]
    fitted = evaluation[evaluation["model_name"] == "linear_ols"]
    fitted_keys = fitted[keys].drop_duplicates()
    # Before: all evaluated forecasts. After: only dates/contracts with a valid OLS forecast.
    paired = evaluation.merge(fitted_keys, on=keys, how="inner", validate="many_to_one")
    for (name, model_name), group in paired.groupby(["split", "model_name"], sort=True):
        rows.append({"split": name, "model_name": model_name, "sample": "identical valid OLS/baseline observations",
            "n_forecasts": len(group), "rmse_usd_per_mmbtu": root_mean_square(group["forecast_error_usd_per_mmbtu"]),
            "mean_error_usd_per_mmbtu": float(group["forecast_error_usd_per_mmbtu"].mean())})
    return pd.DataFrame(rows)


def pricing_subgroups(evaluation: pd.DataFrame) -> pd.DataFrame:
    """Show selected-model errors by delivery season within each split.
    Values are USD/MMBtu; small subgroup counts remain visible.
    """
    if evaluation.empty:
        return pd.DataFrame(columns=["split", "season", "n_forecasts", "rmse_usd_per_mmbtu"])
    selected = evaluation[evaluation["selected_model"] == True].copy()
    month_numbers = pd.to_datetime(selected["delivery_month"]).dt.month
    selected["season"] = np.where(month_numbers.isin([11, 12, 1, 2, 3]), "winter", "other")
    rows = []
    for (name, season), group in selected.groupby(["split", "season"], sort=True):
        rows.append({"split": name, "season": season, "n_forecasts": len(group),
                     "rmse_usd_per_mmbtu": root_mean_square(group["forecast_error_usd_per_mmbtu"])})
    return pd.DataFrame(rows)


# ---- Step 3: Test the same dated spread and report signal-strength buckets ----.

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


def signal_bucket_rows(evaluation: pd.DataFrame) -> pd.DataFrame:
    """Summarize realized spread changes by declared absolute-score bands.
    No bucket boundary is fitted to profitable test results.
    Signed realized change measures whether the predicted direction helped.
    """
    if evaluation.empty:
        return pd.DataFrame(columns=["split", "score_bucket", "n_signals"])
    usable = evaluation[np.isfinite(evaluation["signal_score"])].copy()
    usable["score_bucket"] = pd.cut(usable["signal_score"].abs(),
        bins=[0.0, 1.0, 2.0, np.inf], labels=["below 1", "1 to below 2", "2 or above"], right=False)
    usable["directional_change_usd_per_mmbtu"] = usable["direction"] * usable["realized_change_usd_per_mmbtu"]
    rows = []
    for (name, bucket), group in usable.groupby(["split", "score_bucket"], observed=True, sort=True):
        correlation = np.nan
        if len(group) > 1 and group["projected_change_usd_per_mmbtu"].std() > 0 and group["realized_change_usd_per_mmbtu"].std() > 0:
            correlation = group["projected_change_usd_per_mmbtu"].corr(group["realized_change_usd_per_mmbtu"])
        rows.append({"split": name, "score_bucket": str(bucket), "n_signals": len(group),
            "mean_directional_change_usd_per_mmbtu": group["directional_change_usd_per_mmbtu"].mean(),
            "direction_hit_fraction": (group["directional_change_usd_per_mmbtu"] > 0).mean(),
            "forecast_realized_correlation": correlation,
            "spread_rmse_usd_per_mmbtu": root_mean_square(group["error_usd_per_mmbtu"])})
    return pd.DataFrame(rows)


# ---- Step 4: Measure whole portfolios including open positions and costs ----.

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


# ---- Step 5: Tune only on validation; freeze before evaluating test ----.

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


def summary_text(state: dict, splits: dict, threshold: float,
                  pricing: pd.DataFrame, human_metrics: dict,
                  sensitivity: pd.DataFrame) -> str:
    """Explain evaluation methods and limitations without claiming synthetic alpha.
    The resulting plain text distinguishes fitted model error, signals, and P&L.
    """
    lines = ["WAHA BASIS CALENDAR SPREAD VALIDATION", "", "Chronological windows:"]
    for name, (first_date, last_date) in splits.items():
        lines.append(f"  {name}: {first_date.date()} through {last_date.date()}")
    lines.extend(["", f"Validation-selected threshold: {threshold:g} (frozen before test).",
        f"Active human-ledger settings threshold remains {S.SIGNAL_SCORE_THRESHOLD:g}; validation never rewrites it.",
        "Validation tuning excludes signals whose target falls after the validation cutoff.",
        "Expanding model fits may use newly matured observations, including during test; policy tuning may not.",
        "", "Pricing comparisons use identical valid fitted-model/baseline observations:"])
    for row in pricing.to_dict("records"):
        lines.append(f"  {row['split']} / {row['model_name']}: n={row['n_forecasts']}, RMSE={format_number(row['rmse_usd_per_mmbtu'], 5)} USD/MMBtu")
    lines.extend(["", "Trading buckets are in signal_buckets.csv. Scaled scores are not win probabilities.", ""])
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
    lines = ["", "Interpretation and safeguards:",
        "- Synthetic results test program plumbing only; they provide no evidence of real Waha profitability.",
        "- The explicit practice calendar uses weekdays, not a verified historical exchange-holiday calendar.",
        "- Same-month forecast errors and 20-session outcomes overlap; row counts are not independent seasons.",
        "- Non-overlapping trade intervals are a descriptive count, not a statistical independence claim.",
        "- Human results and automatic systematic shadow results are separate; no real orders are sent.",
        "- Stops seek an exit at the next observable price. They do not cap losses during gaps.",
        "- Open positions remain marked at the data endpoint; no final exit is invented.",
        "- If mark gaps occur, drawdown is only the maximum visible in complete observations and may understate risk.",
        "- Market-data entitlements, commissions, margin, scenarios, and liquidity rules must be verified for real mode.",
        "- No 99% VaR is estimated here. Scenario budgets are the main risk limits.",
        "- Test outcomes must not be used to revise the threshold and then relabel the same dates as untouched test."]
    if state["mode"] == "real":
        lines[2] = "- Real-data research depends on correct contract mapping, prices, data vintages, and an independently verified session calendar."
        lines[3] = "- Exchange sessions were supplied locally; verify them against the applicable exchange calendar."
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


def main(state: dict | None = None) -> dict:
    """Run separate pricing, signal, human-ledger, and shadow-portfolio validation.
    Standalone execution rebuilds prerequisites; outputs preserve the data mode.
    """
    if state is None:
        state = L.main()
    if state["market_prices"]["price_date"].nunique() < 10:
        return insufficient_history(state)
    splits = chronological_splits(state)
    pricing_rows = pricing_evaluation_rows(state, splits)
    comparison = pricing_comparison(pricing_rows)
    trading_rows = trading_evaluation_rows(state, splits)
    threshold, tuning = choose_validation_threshold(state, splits)
    sensitivity, test_ledger = test_cost_sensitivity(state, splits, threshold)
    human_ledger = state.get("human_ledger", state)
    human_metrics = portfolio_metrics(human_ledger, state, "human decision ledger (whole supplied history)")
    tables = {"pricing_evaluation": pricing_rows, "pricing_comparison": comparison,
        "pricing_by_season": pricing_subgroups(pricing_rows), "trading_evaluation": trading_rows,
        "signal_buckets": signal_bucket_rows(trading_rows), "threshold_validation": tuning,
        "test_cost_sensitivity": sensitivity, "human_portfolio_metrics": pd.DataFrame([human_metrics]),
        "worst_five_human_trades": worst_trades(human_ledger, "human decision ledger"),
        "worst_five_test_shadow_trades": worst_trades(test_ledger, "test systematic shadow"),
        "test_shadow_positions": test_ledger["positions"], "test_shadow_daily_marks": test_ledger["daily_marks"]}
    save_validation_tables(tables, state["mode"])
    text = summary_text(state, splits, threshold, comparison, human_metrics, sensitivity)
    H.save_text(text, S.OUTPUT_DIR / "validation" / "summary.txt", state["mode"])
    state.update(validation_tables=tables, selected_validation_threshold=threshold, validation_summary=text)
    print(f"Validation: threshold {threshold:g} selected on the validation window only.")
    print("Pricing errors, signal buckets, and portfolio results are reported separately.")
    print("Human decisions are separate from the systematic shadow cost-sensitivity runs.")
    print("Synthetic results check the implementation and cannot establish a market edge.")
    return state


if __name__ == "__main__":
    main()
"""
=====================================================================
run_all.py
PLAN SECTION: 11. Build and run every stage in order
WHAT THIS DOES: Runs the local educational pipeline and its required checks.
READS:  Settings and local standardized input CSVs only.
WRITES: Labeled stage outputs and a run report; never opens a broker connection.
KEY FORMULA: Data -> forecast -> signal -> risk -> review -> ledger -> validation.
=====================================================================
"""

import contextlib
import io
import runpy

from make_templates import CSV_HEADERS, main as make_templates
from make_synthetic_data import main as make_synthetic_data
from src import step00_settings as S
from src import step01_helpers as H
from src import step02_load_and_check_data as data_stage
from src import step03_pricing_model as pricing_stage
from src import step04_trading_signals as trading_stage
from src import step05_risk_model as risk_stage
from src import step06_recommendations as recommendation_stage
from src import step07_paper_ledger as ledger_stage
from src import step08_validation as validation_stage


def prepare_inputs() -> None:
    """Create empty templates and generate practice inputs only if none exist.
    Existing review decisions are never silently overwritten by a normal pipeline run.
    """
    make_templates()
    if S.DATA_MODE != "synthetic":
        return
    present = [(S.input_dir() / (name + ".csv")).exists() for name in CSV_HEADERS]
    if not any(present):
        make_synthetic_data()
    elif not all(present):
        raise ValueError("Practice inputs are incomplete. Restore missing files or explicitly run make_synthetic_data.py.")


def run_required_tests() -> tuple[int, str]:
    """Run the three specified tests and return their PASS count and full text.
    Any raised failure stops the pipeline; success output is kept readable.
    """
    capture = io.StringIO()
    filenames = ["test_worked_example.py", "test_no_lookahead.py", "test_netting_and_stress.py"]
    try:
        with contextlib.redirect_stdout(capture):
            for filename in filenames:
                runpy.run_path(str(S.PROJECT_DIR / "tests" / filename), run_name="__main__")
    except Exception:
        print(capture.getvalue(), end="")
        raise
    test_text = capture.getvalue()
    count = sum(line.startswith("PASS:") for line in test_text.splitlines())
    return count, test_text


def run_integration_tests(state: dict) -> str:
    """Run additional checks against the actual completed pipeline and ledger.
    These cover approval, timestamps, provenance, quote timing, and cost reconciliation.
    """
    capture = io.StringIO()
    namespace = runpy.run_path(str(S.PROJECT_DIR / "tests" / "test_system_safety.py"))
    try:
        with contextlib.redirect_stdout(capture):
            namespace["main"](state)
    except Exception:
        print(capture.getvalue(), end="")
        raise
    return capture.getvalue()


def write_run_report(state: dict, required_text: str, integration_text: str) -> None:
    """Save test evidence and output counts with the selected data-mode banner.
    Reported practice success is software verification, never a profitability claim.
    """
    lines = ["RUN COMPLETED", f"Data mode: {state['mode']}", f"Model version: {S.MODEL_VERSION}",
             "Version 1 instrument: WAH basis calendars (the attached specification).", ""]
    for key in ["forecasts", "signals", "risk_checks", "positions", "daily_marks", "decision_log"]:
        lines.append(f"{key}: {len(state.get(key, [])):,} rows")
    lines.extend(["", "Required test files:", required_text, "Additional integration checks:", integration_text])
    H.save_text("\n".join(lines), S.OUTPUT_DIR / "run_report.txt", state["mode"])


def main() -> dict:
    """Run every stage sequentially, then refresh recommendations with actual-book risk.
    Existing inputs are preserved; derived outputs are reproducible from those inputs.
    """
    prepare_inputs()
    state = None
    required_text = ""
    stages = [data_stage, pricing_stage, trading_stage, risk_stage,
              recommendation_stage, ledger_stage, validation_stage]
    for stage in stages:
        state = stage.main(state)
        count, required_text = run_required_tests()
        print(f"Stage check: all {count} required assertions PASS.", flush=True)
        if stage is ledger_stage:
            # Decision-time portfolio limits replace preliminary empty-book drafts.
            state = recommendation_stage.main(state)
    integration_text = run_integration_tests(state)
    print(integration_text, end="")
    write_run_report(state, required_text, integration_text)
    print("Complete. Open output/validation/summary.txt and output/run_report.txt.", flush=True)
    return state


if __name__ == "__main__":
    main()
"""Exercise the user-supplied worked example using production helper functions."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import step01_helpers as H


def main() -> None:
    """Check the specified prices, score, stress sizes, and USD net P&L.
    All numbers are hypothetical test inputs, not market data or fitted performance.
    """
    result = H.spread_values(-1.50, -0.75, -1.10, -0.65, 0.12, 0.04)
    H.check_equal(result["spread_usd_per_mmbtu"], -0.75, "current spread is -0.75 USD/MMBtu")
    H.check_equal(result["forecast_spread_usd_per_mmbtu"], -0.45, "forecast spread is -0.45 USD/MMBtu")
    H.check_equal(result["projected_change_usd_per_mmbtu"], 0.30, "projected change is +0.30 USD/MMBtu")
    H.check_equal(result["direction"], 1, "buy earlier and sell later")
    H.check_equal(result["signal_score"], 2.5, "scaled forecast score is 2.5")
    H.check_equal(result["net_benefit_usd_per_mmbtu"], 0.26, "net opportunity is 0.26 USD/MMBtu")
    price_loss_usd = H.stress_loss_per_unit_usd(1, -0.70, -0.10, 0.0)
    full_loss_usd = H.stress_loss_per_unit_usd(1, -0.70, -0.10, 0.04)
    H.check_equal(price_loss_usd, 1500.0, "stress price loss is 1,500 USD per unit")
    H.check_equal(full_loss_usd, 1600.0, "stress loss including costs is 1,600 USD per unit")
    H.check_equal(H.maximum_units(1000.0, full_loss_usd), 0, "1,000 USD budget rejects")
    H.check_equal(H.maximum_units(2000.0, full_loss_usd), 1, "2,000 USD budget permits one unit")
    H.check_equal(H.pair_pnl_usd(1, 1, -1.50, -0.75, -1.30, -0.75, 0.0), 500.0, "gross P&L is 500 USD")
    H.check_equal(H.pair_pnl_usd(1, 1, -1.50, -0.75, -1.30, -0.75, 0.04), 400.0, "net P&L is 400 USD")
    short_result = H.spread_values(-1.50, -0.75, -1.90, -0.75, 0.12, 0.04)
    H.check_equal(short_result["net_benefit_usd_per_mmbtu"], 0.36, "costs also reduce a short opportunity")
    H.check_equal(H.maximum_units(2000.0, 0.0), 0, "zero estimated stress never gives unlimited size")


if __name__ == "__main__":
    main()
"""Integration checks for actual audit tables, consent, quote timing, and cash costs."""

from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import step00_settings as S
from src import step01_helpers as H
from src import step02_load_and_check_data as D
from src import step07_paper_ledger as L


def check_quote_timing_and_costs() -> None:
    """Check actual ledger functions against a cash reconciliation and bad timestamps.
    Today's closing information may not justify a fill at an earlier quote.
    """
    session = pd.Timestamp("2025-01-06")
    row = {"price_date": session, "available_at": H.end_of_day(session),
           "bid_usd_per_mmbtu": -1.51, "ask_usd_per_mmbtu": -1.49,
           "settle_usd_per_mmbtu": -1.50, "quote_time": H.end_of_day(session)}
    H.check_equal(L.usable_quote(row, session), True, "synchronized closing quote is eligible")
    row["quote_time"] = session + pd.Timedelta(hours=12)
    H.check_equal(L.usable_quote(row, session), False, "intraday quote cannot be filled using later closing information")
    row["quote_time"] = H.end_of_day(session - pd.Timedelta(days=1))
    H.check_equal(L.usable_quote(row, session), False, "yesterday's quote is never a current fill")
    position = {"units": 1, "direction": 1, "multiplier_mmbtu": 2500,
                "cost_multiplier": 1.0, "round_trip_cost_usd_per_mmbtu": 0.04,
                "price_mode": "settlement", "entry_near_price_usd_per_mmbtu": -1.50,
                "entry_far_price_usd_per_mmbtu": -0.75}
    H.check_equal(L.position_pnl_usd(position, -1.30, -0.75), 400.0, "ledger settlement cost charged once")
    position.update(price_mode="bid_ask", entry_near_price_usd_per_mmbtu=-1.49,
                    entry_far_price_usd_per_mmbtu=-0.76)
    expected_usd = 400.0 - 4 * S.COMMISSION_PER_CONTRACT_SIDE_USD
    H.check_equal(L.position_pnl_usd(position, -1.31, -0.74), expected_usd, "ledger bid/ask crossing is not charged twice")


def check_consent_and_modes() -> None:
    """Verify above-limit approval and practice-data guards through production functions.
    A valid-looking review cannot enlarge the risk-approved quantity.
    """
    registered = {"signal": {"decision_time": pd.Timestamp("2025-01-06 23:59:59")},
                  "risk": {"max_units": 1}}
    decision = {"decision_time": pd.Timestamp("2025-01-06 23:59:59"), "approved_units": 2,
                "reviewer": "FICTIONAL TEST REVIEWER", "reason": "Fictional test thesis."}
    H.check_equal("risk maximum" in L.approval_problem(decision, registered), True, "above-limit human approval is refused")
    decision["approved_units"] = 1
    decision["reason"] = "TO BE WRITTEN BY ANALYST"
    H.check_equal("thesis" in L.approval_problem(decision, registered), True, "placeholder thesis cannot open a position")
    rejected = False
    try:
        D.check_provenance(pd.DataFrame({"source": ["SYNTHETIC"]}), "test", "real")
    except ValueError:
        rejected = True
    H.check_equal(rejected, True, "real mode rejects synthetic input")
    mixed_rejected = False
    try:
        D.check_provenance(pd.DataFrame({"source": ["SYNTHETIC", "REAL_VENDOR"]}), "test", "synthetic")
    except ValueError:
        mixed_rejected = True
    H.check_equal(mixed_rejected, True, "practice mode rejects mixed sources")


def check_saved_audits(state: dict) -> None:
    """Check the pipeline's actual feature, training, RMSE, and fill timestamps.
    These tests inspect model outputs rather than repeating the formulas under test.
    """
    audit = state.get("feature_audit", pd.DataFrame())
    if not audit.empty:
        available = pd.to_datetime(audit["release_date"]) <= pd.to_datetime(audit["decision_time"])
        H.check_equal(bool(available.all()), True, "every used fundamental was released by its actual decision")
    forecasts = state.get("forecasts", pd.DataFrame())
    if not forecasts.empty:
        outcomes = pd.to_datetime(forecasts["training_max_outcome_date"])
        valid = outcomes.isna() | (outcomes <= pd.to_datetime(forecasts["forecast_date"]))
        H.check_equal(bool(valid.all()), True, "every actual fit uses completed outcomes")
        counts = forecasts.groupby(["forecast_date", "contract_id"])["selected_model"].sum()
        H.check_equal(bool(counts.eq(1).all()), True, "exactly one selected forecast per contract and decision")
    signals = state.get("signals", pd.DataFrame())
    if not signals.empty:
        outcomes = pd.to_datetime(signals["rmse_max_outcome_date"])
        valid = outcomes.isna() | (outcomes <= pd.to_datetime(signals["forecast_date"]))
        H.check_equal(bool(valid.all()), True, "spread error calibration uses only matured past forecasts")
    check_actual_entries(state)


def check_actual_entries(state: dict) -> None:
    """Check genuine pipeline entries against supplied reviews and original targets.
    Quantity and P&L tests remain meaningful for both quote and settlement simulations.
    """
    positions = state.get("positions", pd.DataFrame())
    if positions.empty:
        H.check_equal(len(positions), 0, "no human-ledger entries were invented")
        return
    reviews = state["human_decisions"].set_index("recommendation_id")
    review_times = positions["recommendation_id"].map(reviews["decision_time"])
    H.check_equal(bool((pd.to_datetime(positions["entry_time"]) > pd.to_datetime(review_times)).all()), True,
                  "all human entries follow their supplied review timestamps")
    original_targets = state["signals"].set_index("recommendation_id")["target_date"]
    expected_targets = positions["recommendation_id"].map(original_targets)
    H.check_equal(bool((pd.to_datetime(positions["target_date"]) == pd.to_datetime(expected_targets)).all()), True,
                  "delayed entry does not shift the old forecast target")
    closed = positions.loc[positions["status"] == "closed"]
    reconciliation = closed["gross_pnl_usd"] - closed["costs_usd"]
    H.check_equal(bool(np.allclose(reconciliation, closed["pnl_usd"])), True, "closed-trade cash reconciliation balances")


def load_saved_tables() -> dict:
    """Read previously generated audit outputs for a standalone safety check.
    Run run_all.py first; this check does not generate or change market observations.
    """
    paths = {"feature_audit": "forecasts/feature_audit.csv", "forecasts": "forecasts/forecasts.csv",
             "signals": "signals/signals.csv", "positions": "ledger/positions.csv"}
    state = {name: H.read_csv(S.OUTPUT_DIR / path) for name, path in paths.items()}
    state["human_decisions"] = H.read_csv(S.input_dir() / "human_decisions.csv")
    return state


def main(state: dict | None = None) -> None:
    """Run integration safety checks; every success prints PASS, any failure stops.
    Saved outputs are required only when a pipeline state is not supplied.
    """
    check_quote_timing_and_costs()
    check_consent_and_modes()
    if state is None:
        state = load_saved_tables()
    check_saved_audits(state)


if __name__ == "__main__":
    main()
"""Check release vintages, matured labels, missing prices, and independent planning."""

from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import step01_helpers as H


def check_releases_and_labels() -> None:
    """Test random decision dates against release and outcome timestamps.
    Later revisions and unfinished training outcomes must remain unavailable.
    """
    releases = pd.date_range("2024-01-03", periods=20, freq="7D") + pd.Timedelta(hours=15)
    table = pd.DataFrame({"variable": ["production"] * 20, "target_period": ["2024-07"] * 20,
                          "release_date": releases, "release_version": range(20), "value": range(20)})
    labels = pd.DataFrame({"outcome_date": releases.normalize(), "realized_change_usd_per_mmbtu": range(20)})
    rng = np.random.default_rng(42)
    for number, offset in enumerate(rng.integers(0, 140, size=12)):
        decision_time = pd.Timestamp("2024-01-01 12:00:00") + pd.Timedelta(days=int(offset))
        known = H.as_of(table, decision_time)
        eligible = H.eligible_training_rows(labels, decision_time)
        H.check_equal(bool((known["release_date"] <= decision_time).all()), True, f"random date {number + 1}: no future release")
        outcome_times = pd.to_datetime(eligible["outcome_date"]) + pd.Timedelta(hours=23, minutes=59, seconds=59)
        H.check_equal(bool((outcome_times <= decision_time).all()), True, f"random date {number + 1}: no unfinished label")
    before_revision = H.as_of(table, pd.Timestamp("2024-01-09 18:00:00"))
    H.check_equal(before_revision.iloc[0]["value"], 0, "future production revision remains unavailable")
    date_only = table.iloc[[0]].copy()
    date_only["release_date"] = ["2024-01-03"]
    H.check_equal(len(H.as_of(date_only, pd.Timestamp("2024-01-03 12:00:00"))), 0, "date-only release is unavailable at noon")


def check_calendar_and_missing_price() -> None:
    """Ensure forecast dates come from a calendar rather than future data availability.
    A missing market observation is missing, even when a nearby price exists.
    """
    dates = pd.bdate_range("2024-01-02", periods=30)
    calendar = pd.DataFrame({"session_date": dates})
    prices = pd.DataFrame({"contract_id": ["WAH_TEST"] * 2, "price_date": [dates[0], dates[2]],
                           "settle_usd_per_mmbtu": [-1.0, -0.8], "quality_flag": ["ok", "ok"]})
    H.check_equal(H.planned_target_date(calendar, dates[0], 20), dates[20], "planned date uses 20 known sessions")
    H.check_equal(H.exact_price(prices, "WAH_TEST", dates[1]) is None, True, "a missing price is never carried forward")
    H.check_equal(H.trading_days_ahead("WAH_TEST", dates[0], 1, prices), dates[2], "label lookup uses actual observed rows")


def main() -> None:
    """Run timing checks with the production functions, stopping immediately on failure.
    These are mechanics tests, not evidence about a trading model's real-world accuracy.
    """
    check_releases_and_labels()
    check_calendar_and_missing_price()


if __name__ == "__main__":
    main()
"""Verify exact-contract netting and the difference between price loss and costs."""

from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import step01_helpers as H


def main() -> None:
    """Check shared-month cancellation with real netting and stress helpers.
    A canceled price exposure still may have trading costs, which are shown separately.
    """
    legs = pd.DataFrame({"contract_id": ["Jan", "Feb", "Feb", "Mar"],
                         "signed_contracts": [1, -1, 1, -1]})
    net_contracts = H.net_exposures(legs)
    H.check_equal(net_contracts["Jan"], 1, "Jan exposure is +1 contract")
    H.check_equal(net_contracts["Feb"], 0, "Feb exposures cancel exactly")
    H.check_equal(net_contracts["Mar"], -1, "Mar exposure is -1 contract")
    H.check_equal(H.stress_loss_per_unit_usd(1, -0.5, -0.5, 0.0), 0.0, "parallel shock has zero price loss")
    H.check_equal(H.stress_loss_per_unit_usd(1, -0.5, -0.5, 0.04), 100.0, "parallel shock does not erase costs")
    H.check_equal(H.stress_loss_per_unit_usd(-1, 0.7, 0.1, 0.04), 1600.0, "short spread stress has correct sign")


if __name__ == "__main__":
    main()
