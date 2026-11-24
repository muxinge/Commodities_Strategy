"""
=====================================================================
step03_pricing_model.py
PLAN SECTION: 7a. Pricing model
WHAT THIS DOES: Forecasts the change in each actual WAH contract over
               20 scheduled trading sessions, using dated information.
READS:  contracts, market_prices, fundamentals, events, trading_calendar
WRITES: output/forecasts/forecasts.csv, features.csv, feature_audit.csv
KEY FORMULA: forecast_price = current_price + predicted_change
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


# ---- Step 1: Make one dated snapshot of the available fundamentals ----
def _source_name(state: dict) -> str:
    """Return an honest label for a calculated row's input source.
    Synthetic calculations stay synthetic; they never become market observations.
    """
    if state["mode"] == "synthetic":
        return "SYNTHETIC"
    return "DERIVED FROM REAL INPUTS"


def _decision_dates(state: dict) -> list[pd.Timestamp]:
    """Return observed weekly decision dates, without requiring future prices.
    Calendar dates identify sessions; the selected weekday is a policy choice.
    """
    dates = state["market_prices"]["price_date"].drop_duplicates().sort_values()
    chosen_dates = dates[dates.dt.day_name() == S.DECISION_WEEKDAY]
    return list(chosen_dates)


def _latest_time(values: list) -> pd.Timestamp:
    """Return the latest supplied publication time, or NaT when none exist.
    The value is an audit timestamp, never an explanatory price predictor.
    """
    present_times = [pd.Timestamp(value) for value in values if pd.notna(value)]
    if not present_times:
        return pd.NaT
    return max(present_times)


def _production_values(state: dict, snapshot: pd.DataFrame,
                       delivery_month: str) -> tuple:
    """Read current/prior production vintages in Bcf/day for one delivery month.
    A missing earlier release produces an unknown revision, not a made-up zero.
    """
    relevant = snapshot[snapshot["variable"] == "permian_marketed_prod"]
    relevant = relevant[relevant["target_period"].astype(str).str[:7] == delivery_month]
    if relevant.empty:
        return np.nan, np.nan, []
    current = relevant.sort_values("release_date").iloc[-1]
    history = state["fundamentals"]
    history = history[history["variable"] == "permian_marketed_prod"]
    history = history[history["target_period"].astype(str).str[:7] == delivery_month]
    # NO-LOOKAHEAD: The earlier vintage must precede the already-known current one.
    history = history[history["release_date"] < current["release_date"]]
    if history.empty:
        return float(current["value"]), np.nan, [current]
    previous = history.sort_values("release_date").iloc[-1]
    # Production revision = current vintage - previous vintage, in Bcf/day.
    revision_bcfd = float(current["value"]) - float(previous["value"])
    return float(current["value"]), revision_bcfd, [current, previous]


def _storage_values(snapshot: pd.DataFrame, decision_date: pd.Timestamp) -> tuple:
    """Calculate storage minus a complete five-year same-week mean, in Bcf.
    Every observation comes from the released snapshot; a short history stays NA.
    """
    storage = snapshot[snapshot["variable"] == "sc_storage_total_bcf"].copy()
    if storage.empty:
        return np.nan, []
    forecast_flags = storage["is_forecast"].astype(str).str.lower().isin(["true", "1", "yes"])
    storage = storage[~forecast_flags]
    storage["stock_date"] = pd.to_datetime(storage["target_period"], errors="coerce")
    storage = storage[storage["stock_date"] <= decision_date]
    if storage.empty:
        return np.nan, []
    current = storage.sort_values("stock_date").iloc[-1]
    stock_year = current["stock_date"].year
    stock_week = current["stock_date"].isocalendar().week
    storage["stock_year"] = storage["stock_date"].dt.year
    storage["stock_week"] = storage["stock_date"].dt.isocalendar().week.astype(int)
    previous = storage[storage["stock_week"] == stock_week]
    previous = previous[previous["stock_year"].between(stock_year - S.STORAGE_BASELINE_YEARS, stock_year - 1)]
    # Before: weekly rows. After: one mean per historical calendar year.
    annual_means_bcf = previous.groupby("stock_year")["value"].mean()
    if len(annual_means_bcf) != S.STORAGE_BASELINE_YEARS:
        return np.nan, [current]
    storage_gap_bcf = float(current["value"]) - float(annual_means_bcf.mean())
    used_rows = [current] + [row for _, row in previous.iterrows()]
    return storage_gap_bcf, used_rows


def _congestion_values(state: dict, decision_date: pd.Timestamp,
                       delivery_month: str) -> tuple:
    """Count distinct announced events for a month; do not add physical capacities.
    The count is a simple event indicator, not an estimate of trapped gas volume.
    """
    events = state["pipeline_events"]
    # NO-LOOKAHEAD: An event enters the feature only after its announcement.
    known = events[events["announced_at"] <= H.end_of_day(decision_date)]
    known = known[known["delivery_month_affected"].astype(str) == delivery_month]
    if known.empty:
        return 0.0, pd.NaT
    return float(known["event_id"].nunique()), known["announced_at"].max()


def _audit_rows(used_rows: list, decision_date: pd.Timestamp,
                contract_id: str, source: str) -> list[dict]:
    """Record which dated fundamental rows supported a contract's feature values.
    Audit values retain original units and publication dates to expose leakage.
    """
    output = []
    for row in used_rows:
        output.append({"forecast_date": decision_date, "contract_id": contract_id,
                       "decision_time": H.end_of_day(decision_date),
                       "variable": row["variable"], "target_period": row["target_period"],
                       "release_date": row["release_date"], "value": row["value"],
                       "units": row["units"], "source": source})
    return output


# ---- Step 2: Assemble features separately from future training labels ----
def _label_values(state: dict, contract_id: str, decision_date: pd.Timestamp,
                  target_date: pd.Timestamp, current_price_usd_per_mmbtu: float) -> tuple:
    """Return a future label only for an uninterrupted, matching contract horizon.
    Labels are used later for matured training/evaluation, never as input features.
    """
    actual_date = H.trading_days_ahead(contract_id, decision_date,
                                     S.HORIZON_TRADING_DAYS, state["market_prices"])
    if pd.isna(actual_date) or actual_date != target_date:
        return pd.NaT, np.nan
    target_row = H.exact_price(state["market_prices"], contract_id, target_date)
    if target_row is None:
        return pd.NaT, np.nan
    # Realized price change = target settlement - decision-date settlement.
    realized_change_usd_per_mmbtu = float(target_row["settle_usd_per_mmbtu"])
    realized_change_usd_per_mmbtu -= current_price_usd_per_mmbtu
    return target_date, realized_change_usd_per_mmbtu


def _contract_feature(state: dict, snapshot: pd.DataFrame, contract: pd.Series,
                      decision_date: pd.Timestamp, storage_gap_bcf: float,
                      storage_rows: list) -> tuple:
    """Build one contract/date feature row and its publication audit records.
    The planned target uses known sessions, not the existence of future quotes.
    """
    contract_id = str(contract["contract_id"])
    current_row = H.exact_price(state["market_prices"], contract_id, decision_date)
    target_date = H.planned_target_date(state["trading_calendar"], decision_date,
                                       S.HORIZON_TRADING_DAYS)
    if current_row is None or pd.isna(target_date) or target_date > contract["last_trade_date"]:
        return None, []
    delivery_month = str(contract["delivery_month"])
    prod_bcfd, revision_bcfd, prod_rows = _production_values(state, snapshot, delivery_month)
    congestion, event_time = _congestion_values(state, decision_date, delivery_month)
    calendar = state["trading_calendar"]["session_date"]
    days_to_expiry = int(((calendar > decision_date) & (calendar <= contract["last_trade_date"])).sum())
    current_price_usd_per_mmbtu = float(current_row["settle_usd_per_mmbtu"])
    outcome_date, realized_change_usd_per_mmbtu = _label_values(
        state, contract_id, decision_date, target_date, current_price_usd_per_mmbtu)
    used_rows = prod_rows + storage_rows
    row = {"forecast_date": decision_date, "decision_time": H.end_of_day(decision_date),
           "contract_id": contract_id, "delivery_month": delivery_month,
           "target_date": target_date, "current_price_usd_per_mmbtu": current_price_usd_per_mmbtu,
           "days_to_expiry": days_to_expiry, "winter_flag": int(int(delivery_month[-2:]) in (11, 12, 1, 2, 3)),
           "prod_forecast_bcfd": prod_bcfd, "production_revision_bcfd": revision_bcfd,
           "storage_gap_bcf": storage_gap_bcf, "congestion_indicator": congestion,
           "outcome_date": outcome_date, "realized_change_usd_per_mmbtu": realized_change_usd_per_mmbtu,
           "feature_max_release_date": _latest_time([item["release_date"] for item in used_rows] + [event_time]),
           "source": _source_name(state)}
    return row, _audit_rows(used_rows, decision_date, contract_id, row["source"])


def build_features(state: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build weekly contract features plus a table of their publication evidence.
    Future realized changes live in clearly named label columns only.
    """
    rows = []
    audit = []
    contracts = state["contracts"][state["contracts"]["product"] == S.TRADED_PRODUCT]
    for decision_date in _decision_dates(state):
        # NO-LOOKAHEAD: All shared fundamental values are selected at this time.
        snapshot = H.as_of(state["fundamentals"], H.end_of_day(decision_date))
        storage_gap_bcf, storage_rows = _storage_values(snapshot, decision_date)
        for _, contract in contracts.iterrows():
            if contract["last_trade_date"] < decision_date:
                continue
            row, used = _contract_feature(state, snapshot, contract, decision_date,
                                         storage_gap_bcf, storage_rows)
            if row is not None:
                rows.append(row)
                audit.extend(used)
    return pd.DataFrame(rows), pd.DataFrame(audit)


# ---- Step 3: Fit a small regression using matured outcomes only ----
def _fit_at_date(features: pd.DataFrame, decision_date: pd.Timestamp) -> tuple:
    """Fit pooled contract changes in USD/MMBtu using only completed old horizons.
    Counts include the intercept; row count alone does not prove statistical power.
    """
    # NO-LOOKAHEAD: An outcome must already have happened before this fit.
    training = H.eligible_training_rows(features, decision_date)
    training = training.dropna(subset=S.PRICING_FEATURES + ["realized_change_usd_per_mmbtu"])
    minimum_rows = S.MIN_TRAINING_ROWS_PER_PREDICTOR * (len(S.PRICING_FEATURES) + 1)
    latest_outcome = training["outcome_date"].max() if not training.empty else pd.NaT
    if len(training) < minimum_rows:
        return None, len(training), latest_outcome, "Baseline: insufficient matured training rows"
    explanatory_values = training[S.PRICING_FEATURES].to_numpy(dtype=float)
    changes_usd_per_mmbtu = training["realized_change_usd_per_mmbtu"].to_numpy(dtype=float)
    try:
        fitted = H.fit_ols(explanatory_values, changes_usd_per_mmbtu)
    except (ValueError, np.linalg.LinAlgError):
        return None, len(training), latest_outcome, "Baseline: regression could not be fitted"
    return fitted, len(training), latest_outcome, "Linear model has sufficient matured rows"


def _forecast_pair(feature: pd.Series, fitted: tuple | None,
                   training_rows: int, latest_outcome: pd.Timestamp,
                   fit_reason: str) -> list[dict]:
    """Return baseline and regression forecasts for one dated contract in USD/MMBtu.
    A failed regression remains explicitly unavailable; the baseline is selected.
    """
    values = feature[S.PRICING_FEATURES].to_numpy(dtype=float)
    model_available = fitted is not None and np.isfinite(values).all()
    predicted_change_usd_per_mmbtu = np.nan
    if model_available:
        predicted_change_usd_per_mmbtu = float(H.predict_ols(values.reshape(1, -1), fitted)[0])
        model_available = bool(np.isfinite(predicted_change_usd_per_mmbtu))
    reason = fit_reason if np.isfinite(values).all() else "Baseline: a required predictor is unavailable"
    common = feature[["forecast_date", "decision_time", "contract_id", "delivery_month",
                      "target_date", "current_price_usd_per_mmbtu", "feature_max_release_date", "source"]].to_dict()
    common.update({"target_definition": f"same-contract settlement after {S.HORIZON_TRADING_DAYS} scheduled sessions",
                   "model_version": S.MODEL_VERSION, "n_training_rows": training_rows,
                   "training_max_outcome_date": latest_outcome, "selection_reason": reason})
    output = []
    for model_name, change_usd_per_mmbtu in (("baseline_no_change", 0.0), ("linear_ols", predicted_change_usd_per_mmbtu)):
        row = common.copy()
        row["model_name"] = model_name
        row["predicted_change_usd_per_mmbtu"] = change_usd_per_mmbtu
        # Forecast price = today's settlement + predicted horizon change.
        row["forecast_price_usd_per_mmbtu"] = float(feature["current_price_usd_per_mmbtu"]) + change_usd_per_mmbtu
        row["selected_model"] = model_available if model_name == "linear_ols" else not model_available
        output.append(row)
    return output


def build_forecasts(features: pd.DataFrame) -> pd.DataFrame:
    """Walk through decision dates and refit the same declared model recipe.
    Predictions are saved before their outcomes are used in later fits.
    """
    rows = []
    if features.empty:
        return pd.DataFrame()
    for decision_date in sorted(features["forecast_date"].unique()):
        fitted, count, latest, reason = _fit_at_date(features, pd.Timestamp(decision_date))
        today = features[features["forecast_date"] == decision_date]
        for _, feature in today.iterrows():
            rows.extend(_forecast_pair(feature, fitted, count, latest, reason))
    return pd.DataFrame(rows)


# ---- Step 4: Save transparent handoffs for the trading stage ----
def main(state: dict | None = None) -> dict:
    """Run pricing and return the same state with forecasts and audit DataFrames.
    Standalone execution loads checked local inputs; it never downloads data.
    """
    if state is None:
        from src.step02_load_and_check_data import main as load_data
        state = load_data()
    features, audit = build_features(state)
    forecasts = build_forecasts(features)
    state["features"] = features
    state["feature_audit"] = audit
    state["forecasts"] = forecasts
    folder = S.OUTPUT_DIR / "forecasts"
    H.save_csv(features, folder / "features.csv", state["mode"])
    H.save_csv(audit, folder / "feature_audit.csv", state["mode"])
    H.save_csv(forecasts, folder / "forecasts.csv", state["mode"])
    selected_count = int(forecasts["selected_model"].sum()) if not forecasts.empty else 0
    print(f"Pricing: {selected_count} dated contract forecasts; both baseline and regression retained.")
    print("Every regression uses outcomes already known at its forecast date. Missing predictors select the baseline.")
    print("The trading stage now combines two forecasts with the same target date into a calendar-spread signal.")
    return state


if __name__ == "__main__":
    main()
