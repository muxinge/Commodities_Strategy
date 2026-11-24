"""
=====================================================================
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
    # The model name is read from settings, not typed: step03's own OLS forecast was
    # deleted and replaced by the pricing model's, and a hard-coded "linear_ols" here
    # silently emptied this comparison table instead of failing.
    fitted = evaluation[evaluation["model_name"] == S.PRICING_MODEL_NAME]
    fitted_keys = fitted[keys].drop_duplicates()
    # Before: all evaluated forecasts. After: only dates/contracts with a valid OLS forecast.
    paired = evaluation.merge(fitted_keys, on=keys, how="inner", validate="many_to_one")
    for (name, model_name), group in paired.groupby(["split", "model_name"], sort=True):
        rows.append({"split": name, "model_name": model_name,
            "sample": f"identical valid {S.PRICING_MODEL_NAME}/{S.BASELINE_MODEL_NAME} observations",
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
        # A correlation needs a sample that does not determine it mechanically. At
        # n=2 it is ALWAYS +/-1: this table once reported 0.9999999999999999 on two
        # signals, sitting beside a direction_hit_fraction of 0.0 -- it had both
        # directions wrong and claimed a perfect correlation. Below the stated floor
        # the statistic is unavailable, not a number.
        correlation = np.nan
        note = ""
        if len(group) < S.MIN_OBSERVATIONS_FOR_CORRELATION:
            note = (f"correlation unavailable: {len(group)} signals is below the stated "
                    f"floor of {S.MIN_OBSERVATIONS_FOR_CORRELATION}; a sample this small "
                    "determines the statistic rather than measuring it. Every other "
                    "figure on this row is a plain count or mean over the same signals.")
        elif group["projected_change_usd_per_mmbtu"].std() > 0 and group["realized_change_usd_per_mmbtu"].std() > 0:
            correlation = group["projected_change_usd_per_mmbtu"].corr(group["realized_change_usd_per_mmbtu"])
        else:
            note = "correlation unavailable: one of the two series does not vary."
        rows.append({"split": name, "score_bucket": str(bucket), "n_signals": len(group),
            "mean_directional_change_usd_per_mmbtu": group["directional_change_usd_per_mmbtu"].mean(),
            "direction_hit_fraction": (group["directional_change_usd_per_mmbtu"] > 0).mean(),
            "forecast_realized_correlation": correlation,
            "statistics_note": note,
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


def split_row_count(split_name_value: str, pricing: pd.DataFrame) -> int:
    """Return how many forecasts a split actually evaluated, zero if it evaluated none.
    A split missing from the comparison table evaluated nothing; that is not a zero result.
    """
    if pricing.empty or "split" not in pricing.columns:
        return 0
    rows = pricing.loc[pricing["split"] == split_name_value, "n_forecasts"]
    return int(rows.max()) if len(rows) else 0


def split_coverage_lines(splits: dict, pricing: pd.DataFrame) -> list[str]:
    """State every split's evaluated row count, and name the empty ones as empty.

    WHY THIS EXISTS. The test split evaluates zero rows, and nothing said so. A
    reader could not distinguish "test passed" from "test never ran". The cause is
    structural and is NOT fixed here: `chronological_splits` cuts on distinct daily
    PRICE DATES, while a forecast row only becomes evaluable once its DELIVERY MONTH
    has matured. The two clocks are offset by the forecast horizon, so the last slice
    of price dates contains only contracts that have not settled. Recutting the
    windows changes every number in the evaluation and is a separate plan item.
    """
    lines = ["", "Split coverage of the pricing-forecast evaluation "
                 "(a window with no matured contracts evaluates NOTHING, which is "
                 "not the same as a zero result):"]
    for name in splits:
        count = split_row_count(name, pricing)
        if count == 0:
            lines.append(f"  {name}: NOT EVALUATED - 0 forecasts, because 0 matured "
                         "observations fall in this window. No statistic below "
                         "describes this split.")
        else:
            lines.append(f"  {name}: n={count} forecasts evaluated")
    lines.append("  Cause of an empty window: splits are cut on daily price dates, but a "
                 "forecast matures only when its delivery month settles; the two clocks "
                 "are offset by the forecast horizon.")
    return lines


def threshold_lines(threshold: float, splits: dict, pricing: pd.DataFrame,
                    tuning: pd.DataFrame | None = None) -> list[str]:
    """State the selected threshold together with what, if anything, tested it.
    A threshold printed beside an unevaluated test split reads as a result it is not.
    """
    test_rows = split_row_count("test", pricing)
    lines = [""]
    if test_rows == 0:
        lines.append(f"Validation-selected threshold: {threshold:g}. It was frozen before "
                     "the test window and then NEVER TESTED: the test split evaluated "
                     "0 forecasts. Read this as an untested setting, not as a result.")
    else:
        lines.append(f"Validation-selected threshold: {threshold:g}, frozen before the test "
                     f"window, which evaluated n={test_rows} forecasts.")
    if tuning is not None and not tuning.empty and "number_of_trades" in tuning.columns:
        traded = pd.to_numeric(tuning["number_of_trades"], errors="coerce").fillna(0)
        if float(traded.max()) == 0.0:
            lines.append(f"  The selection itself rests on NO EVIDENCE: every threshold in "
                         f"the predeclared grid produced 0 trades over the validation "
                         f"window, so the figure above is the declared default surviving a "
                         f"tie among {len(tuning)} empty results, not a choice made on "
                         "measured P&L.")
        else:
            lines.append(f"  Selection evidence: the grid produced up to "
                         f"{int(traded.max())} trades over the validation window.")
    lines.extend([
        f"Active human-ledger settings threshold remains {S.SIGNAL_SCORE_THRESHOLD:g}; "
        "validation never rewrites it.",
        "Validation tuning excludes signals whose target falls after the validation cutoff.",
        "Expanding model fits may use newly matured observations, including during test; "
        "policy tuning may not."])
    return lines


def model_versus_baseline_lines(pricing: pd.DataFrame) -> list[str]:
    """Name the better model in each split SEPARATELY, from the numbers.
    One sentence spanning the splits would be false: the two splits disagree.
    """
    lines = ["", "Pricing model against the no-change baseline, stated per split because "
                 "the splits DISAGREE and no sentence covers both:"]
    if pricing.empty or "split" not in pricing.columns:
        lines.append("  No split evaluated any forecast; there is nothing to compare.")
        return lines
    for name in sorted(pricing["split"].unique()):
        rows = pricing.loc[pricing["split"] == name].set_index("model_name")
        if not {S.PRICING_MODEL_NAME, S.BASELINE_MODEL_NAME}.issubset(rows.index):
            lines.append(f"  {name}: only one model was evaluable; no comparison is made.")
            continue
        model_rmse = float(rows.at[S.PRICING_MODEL_NAME, "rmse_usd_per_mmbtu"])
        baseline_rmse = float(rows.at[S.BASELINE_MODEL_NAME, "rmse_usd_per_mmbtu"])
        count = int(rows["n_forecasts"].max())
        better = S.PRICING_MODEL_NAME if model_rmse < baseline_rmse else S.BASELINE_MODEL_NAME
        lines.append(f"  {name} (n={count}): lower RMSE is {better}. "
                     f"{S.PRICING_MODEL_NAME} {format_number(model_rmse, 4)} vs "
                     f"{S.BASELINE_MODEL_NAME} {format_number(baseline_rmse, 4)} USD/MMBtu.")
    return lines


def summary_text(state: dict, splits: dict, threshold: float,
                  pricing: pd.DataFrame, human_metrics: dict,
                  sensitivity: pd.DataFrame) -> str:
    """Explain evaluation methods and limitations without claiming synthetic alpha.
    The resulting plain text distinguishes fitted model error, signals, and P&L.
    """
    lines = ["WAHA BASIS CALENDAR SPREAD VALIDATION", "", "Chronological windows:"]
    for name, (first_date, last_date) in splits.items():
        lines.append(f"  {name}: {first_date.date()} through {last_date.date()}")
    lines.extend(split_coverage_lines(splits, pricing))
    lines.extend(threshold_lines(threshold, splits, pricing, state.get("_threshold_tuning")))
    lines.extend(["", "Pricing comparisons use identical valid fitted-model/baseline observations:"])
    for row in pricing.to_dict("records"):
        lines.append(f"  {row['split']} / {row['model_name']}: n={row['n_forecasts']}, RMSE={format_number(row['rmse_usd_per_mmbtu'], 5)} USD/MMBtu")
    lines.extend(model_versus_baseline_lines(pricing))
    lines.extend(["", "Trading buckets are in signal_buckets.csv. Scaled scores are not win "
                  "probabilities, and a bucket below the stated sample floor reports its "
                  "correlation as unavailable rather than as a number.", ""])
    lines.extend(metric_summary_lines(human_metrics))
    for row in sensitivity.to_dict("records"):
        lines.extend(["", f"Predeclared cost multiplier: {row['cost_multiplier']:g}x"])
        lines.extend(metric_summary_lines(row))
    lines.extend(limitation_lines(state, pricing))
    return "\n".join(lines) + "\n"


def out_of_sample_lines(pricing: pd.DataFrame) -> list[str]:
    """State plainly how much out-of-sample evidence there is, which is almost none.
    The training split is in sample; a nine-row window is not a validation.
    """
    training = split_row_count("training", pricing)
    validation = split_row_count("validation", pricing)
    test = split_row_count("test", pricing)
    out_of_sample = validation + test
    return [f"- THE SYSTEMATIC MODEL HAS NEVER BEEN EVALUATED OUT OF SAMPLE. The only "
            f"non-trivial sample is the {training} IN-SAMPLE training forecasts. The "
            f"validation window evaluated {validation} and the test window {test}, "
            f"{out_of_sample} out-of-sample forecasts in total. Neither a win nor a loss "
            "on a sample that size is evidence of anything, and no claim here should be "
            "read as one."]


def limitation_lines(state: dict, pricing: pd.DataFrame | None = None) -> list[str]:
    """State practical limits that materially change interpretation of results.
    Synthetic profitability cannot establish a market edge or tradable liquidity.
    """
    lines = ["", "Interpretation and safeguards:"]
    if pricing is not None:
        lines.extend(out_of_sample_lines(pricing))
    lines += [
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
    # The summary reads the tuning table so it can say whether the selection rested on
    # any trades at all; a tie among empty results is not a choice made on evidence.
    state["_threshold_tuning"] = tuning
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
