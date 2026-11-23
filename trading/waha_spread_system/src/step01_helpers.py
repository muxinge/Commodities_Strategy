"""
=====================================================================
step01_helpers.py
PLAN SECTION: 6. Shared helpers
WHAT THIS DOES: Shares date checks, auditable formulas, and local-file writing.
READS:  Local CSVs only, when explicitly requested.
WRITES: Labeled CSV/text outputs; never sends an order or calls the internet.
KEY FORMULA: Only information available by the decision can be used.
=====================================================================
"""

from pathlib import Path
import math

import numpy as np
import pandas as pd

from src import step00_settings as S


# ---- Step 1: Treat dates and release times explicitly ----
def end_of_day(value: str | pd.Timestamp) -> pd.Timestamp:
    """Return 23:59:59 UTC, represented without a timezone, for a date.
    Date-only releases are not assumed available at the start of that day.
    """
    date_value = pd.Timestamp(value)
    if date_value.tzinfo is not None:
        date_value = date_value.tz_convert("UTC").tz_localize(None)
    return date_value.normalize() + pd.Timedelta(hours=23, minutes=59, seconds=59)


def decision_timestamp(value: str | pd.Timestamp) -> pd.Timestamp:
    """Interpret a date as end-of-day, but preserve an explicit intraday time.
    All internal timestamps are naive UTC; local times must be converted on input.
    """
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_convert("UTC").tz_localize(None)
    if timestamp == timestamp.normalize():
        return end_of_day(timestamp)
    return timestamp


def parse_publication_times(values: pd.Series) -> pd.Series:
    """Parse release/announcement values; date-only strings become end-of-day.
    Explicit timestamp strings keep their time, preventing same-day information leaks.
    """
    parsed_values = []
    for value in values:
        if pd.isna(value) or str(value).strip() == "":
            parsed_values.append(pd.NaT)
            continue
        timestamp = pd.Timestamp(value)
        if timestamp.tzinfo is not None:
            timestamp = timestamp.tz_convert("UTC").tz_localize(None)
        if isinstance(value, str) and len(value.strip()) <= 10:
            timestamp = end_of_day(timestamp)
        parsed_values.append(timestamp)
    return pd.Series(parsed_values, index=values.index, dtype="datetime64[ns]")


def as_of(table: pd.DataFrame, decision_date: pd.Timestamp) -> pd.DataFrame:
    """Return the latest released row per variable/target period at a decision.
    Values keep their supplied units; later revisions never replace past knowledge.
    """
    if table.empty:
        return table.copy()
    work = table.copy()
    work["release_date"] = parse_publication_times(work["release_date"])
    # NO-LOOKAHEAD: filter publication timestamps before choosing the latest vintage.
    known = work.loc[work["release_date"] <= decision_timestamp(decision_date)].copy()
    sort_columns = ["variable", "target_period", "release_date"]
    if "release_version" in known.columns:
        known["release_version"] = known["release_version"].astype(str)
        sort_columns.append("release_version")
    # Before: many vintages per observation. After: one known vintage per observation.
    known = known.sort_values(sort_columns)
    return known.drop_duplicates(["variable", "target_period"], keep="last").copy()


def planned_target_date(calendar: pd.DataFrame, from_date: pd.Timestamp, n: int) -> pd.Timestamp:
    """Return the nth future session from a supplied, already-known calendar.
    No future price observations are inspected to plan a forecast horizon.
    """
    if n < 0:
        raise ValueError("The number of sessions cannot be negative.")
    start_date = pd.Timestamp(from_date).normalize()
    if n == 0:
        return start_date
    sessions = pd.to_datetime(calendar["session_date"]).drop_duplicates().sort_values()
    later_sessions = sessions.loc[sessions > start_date]
    if len(later_sessions) < n:
        return pd.NaT
    return pd.Timestamp(later_sessions.iloc[n - 1]).normalize()


def trading_days_ahead(contract_id: str, from_date: pd.Timestamp, n: int,
                       market_prices: pd.DataFrame | None = None) -> pd.Timestamp:
    """Return the date of a contract's nth later actual observation for LABELS only.
    Never use this future-row lookup to plan a live prediction or to fill a price gap.
    """
    if market_prices is None:
        market_prices = read_csv(S.input_dir() / "market_prices.csv")
    if n <= 0:
        return pd.Timestamp(from_date).normalize()
    same_contract = market_prices.loc[market_prices["contract_id"] == contract_id].copy()
    valid_prices = pd.to_numeric(same_contract["settle_usd_per_mmbtu"], errors="coerce").notna()
    if "quality_flag" in same_contract:
        valid_prices = valid_prices & same_contract["quality_flag"].eq("ok")
    dates = pd.to_datetime(same_contract.loc[valid_prices, "price_date"])
    dates = dates.loc[dates > pd.Timestamp(from_date).normalize()].drop_duplicates().sort_values()
    if len(dates) < n:
        return pd.NaT
    return pd.Timestamp(dates.iloc[n - 1]).normalize()


def exact_price(prices: pd.DataFrame, contract_id: str, on_date: pd.Timestamp) -> pd.Series | None:
    """Return the contract's valid settlement on the exact date, in USD/MMBtu.
    A missing row stays missing; this function never carries yesterday's price forward.
    """
    dates = pd.to_datetime(prices["price_date"]).dt.normalize()
    match = prices.loc[(prices["contract_id"] == contract_id) & (dates == pd.Timestamp(on_date).normalize())]
    if len(match) != 1:
        return None
    row = match.iloc[0]
    price_usd_per_mmbtu = pd.to_numeric(row["settle_usd_per_mmbtu"], errors="coerce")
    if not np.isfinite(price_usd_per_mmbtu) or row.get("quality_flag", "ok") != "ok":
        return None
    if "available_at" in row and row["available_at"] > decision_timestamp(on_date):
        return None
    return row


def eligible_training_rows(features: pd.DataFrame, decision_date: pd.Timestamp) -> pd.DataFrame:
    """Keep only completed, observed training outcomes at the decision time.
    The regression target is a price change in USD/MMBtu, never an unobserved label.
    """
    if features.empty:
        return features.copy()
    outcome_dates = pd.to_datetime(features["outcome_date"])
    outcome_times = outcome_dates.dt.normalize() + pd.Timedelta(hours=23, minutes=59, seconds=59)
    # NO-LOOKAHEAD: a label matures only after its outcome settlement is available.
    known = outcome_times <= decision_timestamp(decision_date)
    observed = pd.to_numeric(features["realized_change_usd_per_mmbtu"], errors="coerce").notna()
    return features.loc[known & observed].copy()


# ---- Step 2: Keep the model's arithmetic visible ----
def fit_ols(features: np.ndarray, target: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fit an intercept and linear slopes using training rows only.
    Return coefficients and training-only scaling; avoid fitting scales on future rows.
    """
    feature_values = np.asarray(features, dtype=float)
    target_values = np.asarray(target, dtype=float)
    if feature_values.ndim == 1:
        feature_values = feature_values.reshape(-1, 1)
    if not np.isfinite(feature_values).all() or not np.isfinite(target_values).all():
        raise ValueError("Regression inputs must be finite; do not invent missing features.")
    # NO-LOOKAHEAD: these means/scales come exclusively from the supplied training sample.
    means = feature_values.mean(axis=0)
    scales = feature_values.std(axis=0)
    scales[scales == 0] = 1.0
    standardized = (feature_values - means) / scales
    design = np.column_stack([np.ones(len(standardized)), standardized])
    # Linear prediction = intercept + standardized features multiplied by slopes.
    coefficients = np.linalg.lstsq(design, target_values, rcond=None)[0]
    return coefficients, means, scales


def predict_ols(features: np.ndarray, fitted: tuple) -> np.ndarray:
    """Predict USD/MMBtu changes using fixed training coefficients and scales.
    New rows cannot change the fitted model's standardization.
    """
    coefficients, means, scales = fitted
    feature_values = np.asarray(features, dtype=float)
    if feature_values.ndim == 1:
        feature_values = feature_values.reshape(1, -1)
    standardized = (feature_values - means) / scales
    design = np.column_stack([np.ones(len(standardized)), standardized])
    return design @ coefficients


def spread_values(near_price_usd_per_mmbtu: float, far_price_usd_per_mmbtu: float,
                  near_forecast_usd_per_mmbtu: float, far_forecast_usd_per_mmbtu: float,
                  spread_rmse_usd_per_mmbtu: float, cost_usd_per_mmbtu: float) -> dict:
    """Calculate one earlier-minus-later spread and its directional forecast.
    All price inputs are USD/MMBtu; costs reduce both long and short opportunities.
    """
    spread_usd_per_mmbtu = near_price_usd_per_mmbtu - far_price_usd_per_mmbtu
    forecast_spread_usd_per_mmbtu = near_forecast_usd_per_mmbtu - far_forecast_usd_per_mmbtu
    projected_change_usd_per_mmbtu = forecast_spread_usd_per_mmbtu - spread_usd_per_mmbtu
    signal_score = np.nan
    if np.isfinite(spread_rmse_usd_per_mmbtu) and spread_rmse_usd_per_mmbtu > 0:
        signal_score = projected_change_usd_per_mmbtu / spread_rmse_usd_per_mmbtu
    return {
        "spread_usd_per_mmbtu": spread_usd_per_mmbtu,
        "forecast_spread_usd_per_mmbtu": forecast_spread_usd_per_mmbtu,
        "projected_change_usd_per_mmbtu": projected_change_usd_per_mmbtu,
        "signal_score": signal_score,
        "net_benefit_usd_per_mmbtu": abs(projected_change_usd_per_mmbtu) - cost_usd_per_mmbtu,
        "direction": int(np.sign(projected_change_usd_per_mmbtu)),
    }


def net_exposures(legs: pd.DataFrame) -> pd.Series:
    """Sum signed contract counts by actual contract ID, retaining zero offsets.
    Netting by product or delivery season would hide different-contract exposures.
    """
    if legs.empty:
        return pd.Series(dtype=float, name="signed_contracts")
    # Before: one row per trade leg. After: one net signed count per exact contract.
    return legs.groupby("contract_id", sort=True)["signed_contracts"].sum()


def stress_loss_per_unit_usd(direction: int, near_shock_usd_per_mmbtu: float,
                              far_shock_usd_per_mmbtu: float, cost_usd_per_mmbtu: float,
                              multiplier_mmbtu: float = 2500.0) -> float:
    """Return nonnegative stress loss in USD for one spread unit, including costs.
    A parallel price shock cancels the price component but not liquidation costs.
    """
    # Scenario P&L = direction * MMBtu * (earlier shock - later shock) - costs.
    price_pnl_usd = direction * multiplier_mmbtu * (near_shock_usd_per_mmbtu - far_shock_usd_per_mmbtu)
    scenario_pnl_usd = price_pnl_usd - multiplier_mmbtu * cost_usd_per_mmbtu
    return max(0.0, -scenario_pnl_usd)


def maximum_units(loss_budget_usd: float, loss_per_unit_usd: float) -> int:
    """Return whole spread units allowed by a positive finite USD loss estimate.
    A zero or missing risk denominator blocks sizing instead of implying infinite size.
    """
    if not np.isfinite(loss_per_unit_usd) or loss_per_unit_usd <= 0:
        return 0
    if not np.isfinite(loss_budget_usd) or loss_budget_usd <= 0:
        return 0
    return int(math.floor(loss_budget_usd / loss_per_unit_usd))


def pair_pnl_usd(direction: int, units: int, entry_near_usd_per_mmbtu: float,
                 entry_far_usd_per_mmbtu: float, exit_near_usd_per_mmbtu: float,
                 exit_far_usd_per_mmbtu: float, cost_usd_per_mmbtu: float,
                 multiplier_mmbtu: float = 2500.0) -> float:
    """Return signed spread P&L in USD less one complete round-trip cost.
    For actual bid/ask fills, pass only separate fees here, not the spread cost again.
    """
    entry_spread_usd_per_mmbtu = entry_near_usd_per_mmbtu - entry_far_usd_per_mmbtu
    exit_spread_usd_per_mmbtu = exit_near_usd_per_mmbtu - exit_far_usd_per_mmbtu
    # Net P&L = signed units * MMBtu * spread change - units * MMBtu * cost.
    gross_pnl_usd = direction * units * multiplier_mmbtu * (exit_spread_usd_per_mmbtu - entry_spread_usd_per_mmbtu)
    return gross_pnl_usd - units * multiplier_mmbtu * cost_usd_per_mmbtu


# ---- Step 3: Write provenance and visible practice banners ----
def read_csv(path: Path) -> pd.DataFrame:
    """Read a local UTF-8 CSV, ignoring our leading comment/banner line.
    Literal NA-like identifiers are not silently converted unless a cell is empty.
    """
    return pd.read_csv(path, comment="#", encoding="utf-8-sig", keep_default_na=False, na_values=[""])


def ensure_output_mode(mode: str) -> None:
    """Record the output mode and refuse to mix a real run with old practice files.
    Archive the output folder yourself before switching modes; inputs remain untouched.
    """
    S.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    marker = S.OUTPUT_DIR / "RUN_MODE.txt"
    if marker.exists():
        previous_lines = marker.read_text(encoding="utf-8").splitlines()
        previous_mode = previous_lines[-1].strip()
        if previous_mode != mode:
            raise ValueError("Output folder belongs to another data mode. Archive it before switching modes.")
    prefix = S.SYNTHETIC_BANNER + "\n" if mode == "synthetic" else "REAL INPUT DATA\n"
    marker.write_text(prefix + mode + "\n", encoding="utf-8")


def save_csv(table: pd.DataFrame, path: Path, mode: str) -> None:
    """Write a CSV with source on every row and a visible synthetic banner.
    Empty outputs still contain the banner and header; no synthetic provenance is hidden.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    work = table.copy()
    if mode == "synthetic":
        work["source"] = "SYNTHETIC"
    elif "source" not in work:
        work["source"] = "DERIVED_FROM_REAL_INPUTS"
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        if mode == "synthetic":
            handle.write("# " + S.SYNTHETIC_BANNER + "\n")
        work.to_csv(handle, index=False)


def save_text(contents: str, path: Path, mode: str) -> None:
    """Write Markdown/plain text with a synthetic banner when applicable.
    The banner is prepended even when an output has no trades or no estimates.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    prefix = S.SYNTHETIC_BANNER + "\n\n" if mode == "synthetic" else ""
    if contents.startswith(S.SYNTHETIC_BANNER):
        prefix = ""
    path.write_text(prefix + contents, encoding="utf-8")


def check_equal(actual: object, expected: object, label: str) -> None:
    """Print PASS for a matching result, otherwise print FAIL and raise.
    Numeric comparisons allow tiny floating-point rounding, not material differences.
    """
    if isinstance(actual, (int, float, np.number)) and isinstance(expected, (int, float, np.number)):
        passed = bool(np.isclose(actual, expected, rtol=1e-10, atol=1e-10))
    else:
        passed = bool(actual == expected)
    if not passed:
        print(f"FAIL: {label}: got {actual!r}, expected {expected!r}")
        raise AssertionError(label)
    print(f"PASS: {label}")
