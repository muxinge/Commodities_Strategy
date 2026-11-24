# SUPERSEDED STANDALONE COPY. NOT IMPORTED BY ANYTHING, AND NOT THE LIVE SETTINGS.
#
# This file is a single-file concatenation of the whole waha_spread_system pipeline
# as it stood BEFORE the risk/pricing integration (see trading/INTEGRATION.md). It
# still defines the pre-integration toy book and both of the limits that integration
# removed -- `PER_TRADE_LOSS_BUDGET_USD = 2000.0`,
# `PORTFOLIO_STRESS_BUDGET_USD = 5000.0`, `ROUND_TRIP_COST_USD_PER_MMBTU = 0.04`,
# `MAX_CONTRACTS_PER_DELIVERY_MONTH = 4` and `MAX_CONCURRENT_POSITIONS = 3` -- so any
# number computed from it is a number from a $2,000 toy book, not from the desk's
# $10,000,000 one.
#
# THE LIVE SETTINGS ARE `trading/waha_spread_system/src/step00_settings.py`.
# Nothing in this repository imports this file: it is kept as a record of the
# teammate's original work, and whether to delete it is the owner's call, not this
# integration's.
#
# IT NO LONGER RUNS STANDALONE. Its top-level `from src import step00_settings as S`
# used to resolve to the stale duplicate package at `trading/src`, which has been
# archived to `trading/_archive/src` to stop it shadowing the live package on
# `sys.path`. Running this file now raises `ModuleNotFoundError: No module named
# 'src'` at that import. That is the intended trade: a stale `src` on the import path
# silently returned the toy constants above to anyone who added `trading/` to
# `sys.path` in order to import `pricing_bridge`.
"""
=====================================================================
step00_settings.py
PLAN SECTION: 4. Settings
WHAT THIS DOES: Keeps the project's adjustable choices in one place.
READS:  Nothing. There are no network or broker connections.
WRITES: Nothing directly.
KEY FORMULA: A spread unit is one contract in each of two delivery months.
=====================================================================
"""

from pathlib import Path

# ---- Step 1: Choose the data and folders ----
PROJECT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_DIR / "data"
OUTPUT_DIR = PROJECT_DIR / "output"
# GOVERNANCE CHOICE: Start in practice mode; never mix it with real data.
DATA_MODE = "synthetic"
MODEL_VERSION = "v1.0-educational"
TRADED_PRODUCT = "WAH"
SYNTHETIC_BANNER = "*** SYNTHETIC PRACTICE DATA – NOT REAL MARKET PRICES ***"

# ---- Step 2: Define the forecast and the allowed pairs ----
# Published WAH/FQW contract size, MMBtu/contract; not an optimized policy.
# Each calculation must still verify and read the contract's own metadata.
CONTRACT_MULTIPLIER_MMBTU = 2500
# GOVERNANCE CHOICE: Horizon in known exchange sessions; placeholder, not optimized.
HORIZON_TRADING_DAYS = 20
# GOVERNANCE CHOICE: Weekly decision weekday; placeholder, not optimized.
DECISION_WEEKDAY = "Monday"
# GOVERNANCE CHOICE: Predeclared delivery month pairs, not optimized.
CANDIDATE_PAIRS = ((6, 7), (12, 1))
# GOVERNANCE CHOICE: Closing buffer in exchange sessions, not optimized.
EXIT_DAYS_BEFORE_EXPIRY = 3

# ---- Step 3: Keep the statistical model deliberately small ----
# GOVERNANCE CHOICE: Three predictors; freeze before the untouched test period.
PRICING_FEATURES = ["prod_forecast_bcfd", "production_revision_bcfd", "winter_flag"]
# GOVERNANCE CHOICE: Rows per predictor before fitting; a floor, not proof of adequacy.
MIN_TRAINING_ROWS_PER_PREDICTOR = 10
# GOVERNANCE CHOICE: Minimum matured spread errors; placeholder, not optimized.
MIN_SPREAD_ERROR_OBSERVATIONS = 5
# GOVERNANCE CHOICE: Prior years in the seasonal storage benchmark, not optimized.
STORAGE_BASELINE_YEARS = 5
# GOVERNANCE CHOICE: Scaled forecast threshold, dimensionless, not optimized.
SIGNAL_SCORE_THRESHOLD = 1.0
# GOVERNANCE CHOICE: Small predeclared tuning grid; validation data only.
VALIDATION_SCORE_THRESHOLDS = (0.5, 1.0, 1.5)
# GOVERNANCE CHOICE: Chronological split proportions; not optimized.
TRAIN_FRACTION = 0.60
VALIDATION_FRACTION = 0.20
# GOVERNANCE CHOICE: Cost sensitivity multipliers, dimensionless, not optimized.
COST_MULTIPLIERS = (0.5, 1.0, 2.0)

# ---- Step 4: Costs and data-quality requirements ----
# GOVERNANCE CHOICE: Assumed all-in round-trip spread cost, USD/MMBtu.
ROUND_TRIP_COST_USD_PER_MMBTU = 0.04
# GOVERNANCE CHOICE: Fee per contract per side, USD; zero is an UNVERIFIED placeholder.
# Replace this for real quotes. It does not mean a broker charges no commissions.
COMMISSION_PER_CONTRACT_SIDE_USD = 0.0
# GOVERNANCE CHOICE: Maximum quote age in calendar days; never fill missing settlements.
MAX_PRICE_STALENESS_DAYS = 1
# GOVERNANCE CHOICE: Minimum daily traded contracts; not a calibrated liquidity rule.
MIN_DAILY_VOLUME = 1
MIN_VOLUME = MIN_DAILY_VOLUME
# GOVERNANCE CHOICE: Minimum outstanding contracts; not a calibrated liquidity rule.
MIN_OPEN_INTEREST = 1
# GOVERNANCE CHOICE: Unknown liquidity blocks new entries by default.
ALLOW_UNKNOWN_LIQUIDITY = False

# ---- Step 5: Explicit dollar and contract-count limits ----
# GOVERNANCE CHOICE: Per-trade stress-loss limit in USD, not optimized.
PER_TRADE_LOSS_BUDGET_USD = 2000.0
# GOVERNANCE CHOICE: Whole-book scenario-loss limit in USD, not optimized.
PORTFOLIO_STRESS_BUDGET_USD = 5000.0
# GOVERNANCE CHOICE: Absolute NET contracts per delivery month, not optimized.
MAX_CONTRACTS_PER_DELIVERY_MONTH = 4
# GOVERNANCE CHOICE: Maximum simultaneously open spread positions, not optimized.
MAX_CONCURRENT_POSITIONS = 3
# GOVERNANCE CHOICE: Assumed margin in USD per spread unit, NOT an exchange quotation.
MARGIN_PER_SPREAD_USD = 1500.0
# GOVERNANCE CHOICE: Total assumed margin budget in USD, not optimized.
MARGIN_BUDGET_USD = 6000.0
# GOVERNANCE CHOICE: Calendar sessions for daily-change covariance, not optimized.
COVARIANCE_LOOKBACK_DAYS = 60
# GOVERNANCE CHOICE: Minimum complete daily changes for covariance, not optimized.
MIN_COVARIANCE_OBSERVATIONS = 20
# GOVERNANCE CHOICE: Warn below this count for a 99% historical VaR; not a guarantee above it.
MIN_OBSERVATIONS_FOR_99_VAR = 500

# ---- Step 6: Reproducible fictional data, never market estimates ----
SYNTHETIC_SEED = 42
SYNTHETIC_START_DATE = "2023-01-02"
SYNTHETIC_END_DATE = "2025-12-31"
SYNTHETIC_DELIVERY_MONTHS = (
    "2024-06", "2024-07", "2024-12", "2025-01",
    "2025-06", "2025-07", "2025-12", "2026-01",
)
# TODO: Version 2 options require real premiums, contract specifications, and exit quotes.


def input_dir(mode: str | None = None) -> Path:
    """Return the selected local input folder for a mode.
    There is no automatic fallback from missing real data to synthetic data.
    """
    chosen_mode = DATA_MODE if mode is None else mode
    if chosen_mode not in ("synthetic", "real"):
        raise ValueError("DATA_MODE must be 'synthetic' or 'real'.")
    folder_name = "synthetic" if chosen_mode == "synthetic" else "input"
    return DATA_DIR / folder_name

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
"""
=====================================================================
step02_load_and_check_data.py
PLAN SECTION: 5. Input formats and checks
WHAT THIS DOES: Loads local standardized CSVs and refuses unsafe combinations.
READS:  data/<mode>/*.csv, including an explicit exchange-session calendar.
WRITES: output/data_quality.txt
KEY FORMULA: Publication time <= decision time; observation date is separate.
=====================================================================
"""

from pathlib import Path
import sys

import numpy as np
import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from make_templates import CSV_HEADERS
from src import step00_settings as S
from src import step01_helpers as H

OPTIONAL_TABLES = ("pipeline_events", "human_decisions")
EXPECTED_UNITS = {"permian_marketed_prod": "Bcf/day", "sc_storage_total_bcf": "Bcf",
                  "tx_gas_to_power_mmcf": "MMcf", "hdd_observed": "degree_days",
                  "cdd_observed": "degree_days", "temp_outlook_prob_above": "probability"}


# ---- Step 1: Read only standardized, local inputs ----
def read_table(name: str, mode: str) -> pd.DataFrame:
    """Read one declared local table and check its column names.
    Missing optional tables become empty; missing market data never get manufactured.
    """
    path = S.input_dir(mode) / f"{name}.csv"
    if not path.exists():
        if name in OPTIONAL_TABLES:
            return pd.DataFrame(columns=CSV_HEADERS[name])
        raise FileNotFoundError(f"Missing {path}. Fill the template; do not substitute model prices.")
    table = H.read_csv(path)
    optional_columns = {"thesis_invalidated_at", "invalidation_reason"}
    missing = set(CSV_HEADERS[name]) - set(table.columns) - optional_columns
    if missing:
        raise ValueError(f"{name}: missing columns {sorted(missing)}")
    if name == "human_decisions":
        for column in optional_columns:
            if column not in table:
                table[column] = ""
    return table


def check_provenance(table: pd.DataFrame, name: str, mode: str) -> None:
    """Require a source on every input row and keep synthetic/real modes separate.
    This check occurs before derived outputs can overwrite source labels.
    """
    if table.empty:
        return
    sources = table["source"].fillna("").astype(str).str.strip()
    if sources.eq("").any():
        raise ValueError(f"{name}: every row needs a source.")
    synthetic_rows = sources.str.upper().eq("SYNTHETIC")
    if mode == "synthetic" and not synthetic_rows.all():
        raise ValueError(f"{name}: mixed real/synthetic input is forbidden.")
    if mode == "real" and sources.str.upper().str.contains("SYNTHETIC", regex=False).any():
        raise ValueError(f"{name}: synthetic rows are forbidden in real mode.")


def require_unique(table: pd.DataFrame, columns: list[str], name: str) -> None:
    """Reject duplicate business keys before any merge or regression.
    Duplicate market rows would falsely increase both training data and exposure.
    """
    if table.duplicated(columns).any():
        raise ValueError(f"{name}: duplicate rows for {columns}.")


def parse_dates(table: pd.DataFrame, columns: list[str], name: str) -> None:
    """Parse required date-only columns in place and reject missing dates.
    Publication timestamps are handled separately so they do not lose their time.
    """
    for column in columns:
        table[column] = pd.to_datetime(table[column], errors="raise").dt.normalize()
        if table[column].isna().any():
            raise ValueError(f"{name}: {column} cannot be blank.")


# ---- Step 2: Confirm instruments and genuine observations ----
def check_contracts(contracts: pd.DataFrame) -> None:
    """Check instrument metadata, with MMBtu multipliers and USD/MMBtu prices.
    HH metadata may be stored, but only WAH is traded by version 1.
    """
    if contracts.empty:
        raise ValueError("contracts.csv must contain actual contract definitions.")
    require_unique(contracts, ["contract_id"], "contracts")
    require_unique(contracts, ["product", "delivery_month"], "contracts")
    if not contracts["product"].isin(["WAH", "FQW", "HH"]).all():
        raise ValueError("Supported metadata products are WAH, FQW, and HH; v1 trades WAH only.")
    contracts["delivery_month"] = pd.to_datetime(contracts["delivery_month"], format="%Y-%m").dt.strftime("%Y-%m")
    parse_dates(contracts, ["last_trade_date"], "contracts")
    contracts["multiplier_mmbtu"] = pd.to_numeric(contracts["multiplier_mmbtu"], errors="raise")
    if not np.isfinite(contracts["multiplier_mmbtu"]).all() or (contracts["multiplier_mmbtu"] <= 0).any():
        raise ValueError("Contract multipliers must be finite positive MMBtu values.")
    if not contracts["price_units"].eq("USD/MMBtu").all():
        raise ValueError("Convert and label contract prices as USD/MMBtu before loading.")
    waha = contracts["product"].isin(["WAH", "FQW"])
    if not contracts.loc[waha, "multiplier_mmbtu"].eq(S.CONTRACT_MULTIPLIER_MMBTU).all():
        raise ValueError("WAH/FQW multipliers differ from the specified 2,500 MMBtu; verify the product.")
    for column in ["contract_id", "provider_ticker", "settlement_benchmark"]:
        if contracts[column].fillna("").astype(str).str.strip().eq("").any():
            raise ValueError(f"contracts: {column} cannot be blank.")


def check_price_numbers(prices: pd.DataFrame) -> None:
    """Validate numeric prices/activity while permitting negative gas prices.
    Missing settlements are flagged and skipped downstream, never filled or set to zero.
    """
    columns = ["settle_usd_per_mmbtu", "bid_usd_per_mmbtu", "ask_usd_per_mmbtu", "volume", "open_interest"]
    for column in columns:
        prices[column] = pd.to_numeric(prices[column], errors="raise")
        if np.isinf(prices[column].dropna()).any():
            raise ValueError(f"market_prices: {column} cannot contain infinity.")
    for column in ["volume", "open_interest"]:
        valid = prices[column].dropna()
        if (valid < 0).any() or not np.equal(valid, np.floor(valid)).all():
            raise ValueError(f"market_prices: {column} must be a nonnegative whole contract count.")
    prices.loc[prices["settle_usd_per_mmbtu"].isna(), "quality_flag"] = "missing_settlement"
    crossed = prices["bid_usd_per_mmbtu"] > prices["ask_usd_per_mmbtu"]
    if crossed.any():
        raise ValueError("market_prices: crossed bid/ask quotes must be corrected or removed.")


def check_prices(prices: pd.DataFrame, contracts: pd.DataFrame, calendar: pd.DataFrame) -> None:
    """Check exact-contract price keys, observation dates, and expiry coverage.
    An input quote timestamp never changes when a settlement becomes available.
    """
    if prices.empty:
        raise ValueError("market_prices.csv is empty; no forecast can replace it.")
    parse_dates(prices, ["price_date"], "market_prices")
    require_unique(prices, ["price_date", "contract_id"], "market_prices")
    if not prices["contract_id"].isin(contracts["contract_id"]).all():
        raise ValueError("market_prices contains an unknown contract_id.")
    if not prices["price_date"].isin(calendar["session_date"]).all():
        raise ValueError("Every price date must be a session in trading_calendar.csv.")
    expiry_map = contracts.set_index("contract_id")["last_trade_date"]
    if (prices["price_date"] > prices["contract_id"].map(expiry_map)).any():
        raise ValueError("A price observation occurs after that contract's last trading date.")
    check_price_numbers(prices)
    prices["quote_time"] = H.parse_publication_times(prices["quote_time"])
    prices["available_at"] = prices["price_date"] + pd.Timedelta(hours=23, minutes=59, seconds=59)
    if (prices["quote_time"].notna() & (prices["quote_time"] > prices["available_at"])).any():
        raise ValueError("A quote cannot come from after its price date's end-of-day decision.")
    if prices["quality_flag"].fillna("").astype(str).str.strip().eq("").any():
        raise ValueError("Every price row must have 'ok' or an explanatory quality_flag.")


# ---- Step 3: Preserve publication timing, units, and manual instructions ----
def check_fundamentals(fundamentals: pd.DataFrame) -> None:
    """Validate long-form releases, retaining every vintage and its units.
    A target period describes the observation; release_date determines when it is usable.
    """
    fundamentals["release_date"] = H.parse_publication_times(fundamentals["release_date"])
    if fundamentals["release_date"].isna().any():
        raise ValueError("Every fundamental needs a publication timestamp or date.")
    fundamentals["target_period"] = fundamentals["target_period"].astype(str)
    pd.to_datetime(fundamentals["target_period"], format="mixed", errors="raise")
    require_unique(fundamentals, ["variable", "target_period", "release_date", "release_version"], "fundamentals")
    fundamentals["value"] = pd.to_numeric(fundamentals["value"], errors="raise")
    if not np.isfinite(fundamentals["value"]).all():
        raise ValueError("Fundamental values must be finite; omit an unavailable observation instead.")
    if not fundamentals["variable"].isin(EXPECTED_UNITS).all():
        raise ValueError("Unknown fundamental variable; add its unit definition deliberately before using it.")
    expected = fundamentals["variable"].map(EXPECTED_UNITS)
    if not fundamentals["units"].eq(expected).all():
        raise ValueError("A fundamental has incorrect units; consult the template mapping in README.")
    probabilities = fundamentals.loc[fundamentals["units"] == "probability", "value"]
    if not probabilities.between(0, 1).all():
        raise ValueError("Forecast probabilities must be between 0 and 1, not percentages or temperatures.")
    boolean_values = fundamentals["is_forecast"].astype(str).str.lower()
    if not boolean_values.isin(["true", "false", "1", "0"]).all():
        raise ValueError("is_forecast must be True/False or 1/0.")
    fundamentals["is_forecast"] = boolean_values.isin(["true", "1"])


def check_events(events: pd.DataFrame) -> None:
    """Validate manual event dates without converting physical units into a balance.
    Multiple affected months are separate rows, with a common event ID when appropriate.
    """
    if events.empty:
        return
    events["announced_at"] = H.parse_publication_times(events["announced_at"])
    if events["announced_at"].isna().any():
        raise ValueError("Pipeline events need announcement dates.")
    parse_dates(events, ["effective_start", "effective_end"], "pipeline_events")
    if (events["effective_end"] < events["effective_start"]).any():
        raise ValueError("A pipeline event ends before it starts.")
    pd.to_datetime(events["delivery_month_affected"], format="%Y-%m", errors="raise")
    if not events["scenario"].isin(["on_time", "delayed", "partial_ramp"]).all():
        raise ValueError("Pipeline scenario must be on_time, delayed, or partial_ramp.")
    events["restriction_value"] = pd.to_numeric(events["restriction_value"], errors="raise")
    require_unique(events, ["event_id", "announced_at", "delivery_month_affected", "scenario"], "pipeline_events")


def check_stresses(stresses: pd.DataFrame) -> None:
    """Require nonempty documented stress assumptions in USD/MMBtu.
    These inputs are scenarios, not a statistically guaranteed maximum possible loss.
    """
    if stresses.empty:
        raise ValueError("At least one stress scenario is required.")
    require_unique(stresses, ["scenario_name"], "stress_scenarios")
    for column in ["near_month_shock_usd_per_mmbtu", "far_month_shock_usd_per_mmbtu", "exit_cost_multiplier"]:
        stresses[column] = pd.to_numeric(stresses[column], errors="raise")
        if not np.isfinite(stresses[column]).all():
            raise ValueError(f"stress_scenarios: {column} must be finite.")
    if (stresses["exit_cost_multiplier"] <= 0).any():
        raise ValueError("Stress exit-cost multipliers must be positive.")
    if stresses["basis_for_numbers"].fillna("").astype(str).str.strip().eq("").any():
        raise ValueError("Each stress needs its historical source or explicit assumption note.")


def check_decisions(decisions: pd.DataFrame) -> None:
    """Validate instructions without granting permission or approving any trade.
    Oversize requests remain inputs so the risk/ledger stage can explicitly refuse them.
    """
    if decisions.empty:
        return
    require_unique(decisions, ["recommendation_id"], "human_decisions")
    if not decisions["decision"].isin(["approve", "reduce", "reject"]).all():
        raise ValueError("Human decisions must be approve, reduce, or reject.")
    decisions["approved_units"] = pd.to_numeric(decisions["approved_units"], errors="raise")
    units = decisions["approved_units"]
    if not np.isfinite(units).all() or (units < 0).any() or not np.equal(units, np.floor(units)).all():
        raise ValueError("approved_units must be nonnegative whole spread units.")
    decisions["approved_units"] = units.astype(int)
    decisions["decision_time"] = H.parse_publication_times(decisions["decision_time"])
    decisions["thesis_invalidated_at"] = H.parse_publication_times(decisions["thesis_invalidated_at"])
    if decisions["decision_time"].isna().any():
        raise ValueError("Every human decision needs its actual review time.")
    for column in ["reviewer", "reason"]:
        if decisions[column].fillna("").astype(str).str.strip().eq("").any():
            raise ValueError(f"Every human decision needs {column}.")


# ---- Step 4: Return shared DataFrames and a readable report ----
def build_quality_report(state: dict) -> str:
    """Describe counts and important limitations without calling fake data market data.
    Missing rows remain missing; the report never repairs them invisibly.
    """
    prices = state["market_prices"]
    report = [f"DATA MODE: {state['mode']}", "Required headers, provenance, keys, dates, and units: PASS"]
    for name in CSV_HEADERS:
        report.append(f"{name}: {len(state[name]):,} rows")
    report.append(f"Flagged price observations skipped by models: {(prices['quality_flag'] != 'ok').sum()}")
    report.append("No missing market price is filled or replaced with a forecast.")
    report.append("Date-only releases are usable after 23:59:59 UTC on their release date.")
    report.append("Calendar accuracy and vendor entitlements must be verified externally for real mode.")
    report.append("WAH basis calendars only. FQW/HH metadata do not enable trading those products.")
    return "\n".join(report) + "\n"


def main(state: dict | None = None) -> dict:
    """Load and validate inputs, then hand the same DataFrames to every model.
    No raw-file parser, broker, internet request, or automatic real-data fallback exists.
    """
    mode = S.DATA_MODE if state is None else state.get("mode", S.DATA_MODE)
    if S.TRADED_PRODUCT != "WAH":
        raise ValueError("This v1 build implements WAH basis calendars. Review the model and specification before changing products.")
    state = {"mode": mode}
    # TODO: raw-file parser. Keep future vendor parsers separate from standardized inputs.
    for name in CSV_HEADERS:
        state[name] = read_table(name, mode)
        check_provenance(state[name], name, mode)
    parse_dates(state["trading_calendar"], ["session_date"], "trading_calendar")
    require_unique(state["trading_calendar"], ["session_date"], "trading_calendar")
    state["trading_calendar"] = state["trading_calendar"].sort_values("session_date").reset_index(drop=True)
    check_contracts(state["contracts"])
    check_prices(state["market_prices"], state["contracts"], state["trading_calendar"])
    check_fundamentals(state["fundamentals"])
    check_events(state["pipeline_events"])
    check_stresses(state["stress_scenarios"])
    check_decisions(state["human_decisions"])
    H.ensure_output_mode(mode)
    report = build_quality_report(state)
    H.save_text(report, S.OUTPUT_DIR / "data_quality.txt", mode)
    print(S.SYNTHETIC_BANNER if mode == "synthetic" else "REAL INPUT DATA")
    print(report)
    return state


if __name__ == "__main__":
    main()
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
"""
=====================================================================
step04_trading_signals.py
PLAN SECTION: 7b. Trading model
WHAT THIS DOES: Combines two dated forecasts, estimates uncertainty from
               matured old errors, and records every entry filter.
READS:  forecasts plus checked contracts, prices, and trading calendar
WRITES: output/signals/signals.csv, spread_errors.csv, data_gaps.csv
KEY FORMULA: projected_change = forecast_spread - current_spread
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


# ---- Step 1: Identify actual, predeclared delivery-month pairs ----
def candidate_pairs(state: dict) -> list[tuple[str, str]]:
    """Return named contract pairs permitted by the predeclared month policy.
    December/January advances the year; no generic front-month ticker is used.
    """
    contracts = state["contracts"][state["contracts"]["product"] == S.TRADED_PRODUCT]
    month_to_id = {}
    for _, contract in contracts.iterrows():
        month_to_id[str(contract["delivery_month"])] = str(contract["contract_id"])
    pairs = []
    for delivery_month, contract_id in month_to_id.items():
        year = int(delivery_month[:4])
        month = int(delivery_month[-2:])
        for near_month, far_month in S.CANDIDATE_PAIRS:
            if month != near_month:
                continue
            far_year = year + int(far_month <= near_month)
            far_delivery_month = f"{far_year:04d}-{far_month:02d}"
            if far_delivery_month in month_to_id:
                pairs.append((contract_id, month_to_id[far_delivery_month]))
    return sorted(pairs)


def _source_name(state: dict) -> str:
    """Label derived rows with the run's provenance.
    Synthetic forecasts cannot acquire the name of a real price provider.
    """
    if state["mode"] == "synthetic":
        return "SYNTHETIC"
    return "DERIVED FROM REAL INPUTS"


def _selected_forecasts(state: dict) -> pd.DataFrame:
    """Select the declared usable forecast for each contract/date.
    Baseline rows are used when a regression could not be fitted honestly.
    """
    forecasts = state["forecasts"]
    if forecasts.empty:
        return forecasts.copy()
    return forecasts[forecasts["selected_model"] == True].copy()


def _pair_forecast_history(selected: pd.DataFrame, near_id: str,
                            far_id: str) -> pd.DataFrame:
    """Match two contract forecasts only when both their origin and target match.
    The merge turns contract rows into spread rows; mismatched horizons are omitted.
    """
    near = selected[selected["contract_id"] == near_id]
    far = selected[selected["contract_id"] == far_id]
    # Before: one row per leg. After: one row per common origin AND target date.
    return near.merge(far, on=["forecast_date", "target_date"], suffixes=("_near", "_far"))


def _realized_spread(state: dict, near_id: str, far_id: str,
                     forecast_date: pd.Timestamp, target_date: pd.Timestamp) -> float:
    """Read a label spread in USD/MMBtu after the same complete observation horizon.
    This value belongs to error evaluation; it never determines today's forecast.
    """
    prices = state["market_prices"]
    near_date = H.trading_days_ahead(near_id, forecast_date, S.HORIZON_TRADING_DAYS, prices)
    far_date = H.trading_days_ahead(far_id, forecast_date, S.HORIZON_TRADING_DAYS, prices)
    if near_date != target_date or far_date != target_date:
        return np.nan
    near = H.exact_price(prices, near_id, target_date)
    far = H.exact_price(prices, far_id, target_date)
    if near is None or far is None:
        return np.nan
    return float(near["settle_usd_per_mmbtu"]) - float(far["settle_usd_per_mmbtu"])


def build_spread_errors(state: dict, selected: pd.DataFrame) -> pd.DataFrame:
    """Save historical out-of-sample spread errors with their outcome dates.
    A later lookup must still exclude errors whose outcomes were not yet known.
    """
    rows = []
    if selected.empty:
        return pd.DataFrame()
    for near_id, far_id in candidate_pairs(state):
        matched = _pair_forecast_history(selected, near_id, far_id)
        for _, row in matched.iterrows():
            realized_usd_per_mmbtu = _realized_spread(state, near_id, far_id,
                                                     row["forecast_date"], row["target_date"])
            forecast_usd_per_mmbtu = float(row["forecast_price_usd_per_mmbtu_near"])
            forecast_usd_per_mmbtu -= float(row["forecast_price_usd_per_mmbtu_far"])
            rows.append({"near_contract_id": near_id, "far_contract_id": far_id,
                         "forecast_date": row["forecast_date"], "outcome_date": row["target_date"],
                         "forecast_spread_usd_per_mmbtu": forecast_usd_per_mmbtu,
                         "realized_spread_usd_per_mmbtu": realized_usd_per_mmbtu,
                         "spread_error_usd_per_mmbtu": realized_usd_per_mmbtu - forecast_usd_per_mmbtu,
                         "source": _source_name(state)})
    return pd.DataFrame(rows)


def _past_rmse(errors: pd.DataFrame, near_id: str, far_id: str,
                decision_date: pd.Timestamp) -> tuple[float, int, pd.Timestamp]:
    """Estimate spread RMSE in USD/MMBtu from errors already observable today.
    The result is forecast uncertainty, not market volatility or a win probability.
    """
    if errors.empty:
        return np.nan, 0, pd.NaT
    same_pair = errors[(errors["near_contract_id"] == near_id) & (errors["far_contract_id"] == far_id)]
    # NO-LOOKAHEAD: Both an earlier forecast and its completed outcome are required.
    known = same_pair[same_pair["forecast_date"] < decision_date]
    known = known[known["outcome_date"] <= decision_date]
    known = known.dropna(subset=["spread_error_usd_per_mmbtu"])
    latest_outcome = known["outcome_date"].max() if not known.empty else pd.NaT
    if len(known) < S.MIN_SPREAD_ERROR_OBSERVATIONS:
        return np.nan, len(known), latest_outcome
    # RMSE = square root of the mean squared OUT-OF-SAMPLE spread error.
    spread_rmse_usd_per_mmbtu = float(np.sqrt(np.mean(known["spread_error_usd_per_mmbtu"] ** 2)))
    return spread_rmse_usd_per_mmbtu, len(known), latest_outcome


# ---- Step 2: Keep costs and quote quality separate from forecast strength ----
def usable_quotes(row: pd.Series | None, on_date: pd.Timestamp) -> bool:
    """Require valid bid/ask USD/MMBtu observations synchronized with this EOD snapshot.
    Earlier intraday quotes cannot be executed using later end-of-day information.
    """
    if row is None:
        return False
    bid_usd_per_mmbtu = pd.to_numeric(row.get("bid_usd_per_mmbtu"), errors="coerce")
    ask_usd_per_mmbtu = pd.to_numeric(row.get("ask_usd_per_mmbtu"), errors="coerce")
    quote_time = pd.to_datetime(row.get("quote_time"), errors="coerce")
    if not np.isfinite(bid_usd_per_mmbtu) or not np.isfinite(ask_usd_per_mmbtu) or pd.isna(quote_time):
        return False
    if ask_usd_per_mmbtu < bid_usd_per_mmbtu:
        return False
    if quote_time.normalize() != pd.Timestamp(on_date).normalize():
        return False
    settlement_available_at = pd.to_datetime(row.get("available_at", H.end_of_day(on_date)))
    # NO-LOOKAHEAD: This daily engine cannot fill earlier quotes using EOD risk data.
    return bool(settlement_available_at <= quote_time <= H.end_of_day(on_date))


def estimate_round_trip_cost(near: pd.Series, far: pd.Series,
                             on_date: pd.Timestamp, multiplier_mmbtu: float) -> tuple:
    """Estimate complete two-leg round-trip costs in USD/MMBtu.
    Quote widths and commissions count once; absent quotes use the stated assumption.
    """
    if usable_quotes(near, on_date) and usable_quotes(far, on_date):
        near_width_usd_per_mmbtu = float(near["ask_usd_per_mmbtu"] - near["bid_usd_per_mmbtu"])
        far_width_usd_per_mmbtu = float(far["ask_usd_per_mmbtu"] - far["bid_usd_per_mmbtu"])
        # Round trip crosses each leg's full width and pays four contract-side fees.
        cost_usd_per_mmbtu = near_width_usd_per_mmbtu + far_width_usd_per_mmbtu
        cost_usd_per_mmbtu += 4 * S.COMMISSION_PER_CONTRACT_SIDE_USD / multiplier_mmbtu
        return cost_usd_per_mmbtu, "quoted bid/ask estimate", "bid_ask"
    return S.ROUND_TRIP_COST_USD_PER_MMBTU, "assumed round-trip cost", "settlement"


def _liquidity_status(near: pd.Series, far: pd.Series) -> tuple[bool, str]:
    """Check observed volume/open-interest counts against transparent policy floors.
    Blank counts mean unknown liquidity, never zero transaction cost or ample depth.
    """
    unknown_liquidity = False
    for row in (near, far):
        volume_contracts = pd.to_numeric(row.get("volume"), errors="coerce")
        open_interest_contracts = pd.to_numeric(row.get("open_interest"), errors="coerce")
        if pd.notna(volume_contracts) and volume_contracts < S.MIN_DAILY_VOLUME:
            return False, "below configured volume/open-interest floor"
        if pd.notna(open_interest_contracts) and open_interest_contracts < S.MIN_OPEN_INTEREST:
            return False, "below configured volume/open-interest floor"
        if pd.isna(volume_contracts) or pd.isna(open_interest_contracts):
            unknown_liquidity = True
    if unknown_liquidity:
        return bool(S.ALLOW_UNKNOWN_LIQUIDITY), "unknown"
    return True, "observed counts pass policy floors; depth remains unverified"


def _latest_exit_date(state: dict, near_id: str, far_id: str) -> pd.Timestamp:
    """Locate the expiry-buffer cutoff using the supplied session calendar.
    Calendar-day subtraction would produce the wrong buffer around closures.
    """
    contracts = state["contracts"].set_index("contract_id")
    first_expiry = min(contracts.loc[near_id, "last_trade_date"], contracts.loc[far_id, "last_trade_date"])
    sessions = state["trading_calendar"]["session_date"]
    sessions = sessions[sessions <= first_expiry].sort_values()
    count_back = S.EXIT_DAYS_BEFORE_EXPIRY + 1
    if len(sessions) < count_back:
        return pd.NaT
    return pd.Timestamp(sessions.iloc[-count_back])


def _observed_prices(near: pd.Series, far: pd.Series, on_date: pd.Timestamp,
                      use_quote_midpoints: bool) -> tuple[float, float]:
    """Return contemporary marks in USD/MMBtu for signal or delayed-entry screening.
    Quote midpoints can screen an entry; the ledger must still fill at bid or ask.
    """
    if use_quote_midpoints and usable_quotes(near, on_date) and usable_quotes(far, on_date):
        near_price_usd_per_mmbtu = float(near["bid_usd_per_mmbtu"] + near["ask_usd_per_mmbtu"]) / 2
        far_price_usd_per_mmbtu = float(far["bid_usd_per_mmbtu"] + far["ask_usd_per_mmbtu"]) / 2
        return near_price_usd_per_mmbtu, far_price_usd_per_mmbtu
    return float(near["settle_usd_per_mmbtu"]), float(far["settle_usd_per_mmbtu"])


# ---- Step 3: Record each filter instead of silently dropping bad candidates ----
def _base_checks(state: dict, signal: dict, near: pd.Series,
                  far: pd.Series, on_date: pd.Timestamp) -> dict:
    """Evaluate identity, observation, expiry, and liquidity gates for one pair.
    These gates are independent of score/cost tuning in the later validation stage.
    """
    contracts = state["contracts"].set_index("contract_id")
    near_contract = contracts.loc[signal["near_contract_id"]]
    far_contract = contracts.loc[signal["far_contract_id"]]
    product_ok = near_contract["product"] == S.TRADED_PRODUCT and far_contract["product"] == S.TRADED_PRODUCT
    product_ok = product_ok and near_contract["multiplier_mmbtu"] == far_contract["multiplier_mmbtu"]
    product_ok = product_ok and near_contract["settlement_benchmark"] == far_contract["settlement_benchmark"]
    product_ok = product_ok and str(near["contract_id"]) == signal["near_contract_id"]
    product_ok = product_ok and str(far["contract_id"]) == signal["far_contract_id"]
    price_age_days = max((on_date - near["price_date"]).days, (on_date - far["price_date"]).days)
    data_ok = near["quality_flag"] == "ok" and far["quality_flag"] == "ok"
    data_ok = data_ok and 0 <= price_age_days <= S.MAX_PRICE_STALENESS_DAYS
    cutoff_date = _latest_exit_date(state, signal["near_contract_id"], signal["far_contract_id"])
    target_date = pd.Timestamp(signal["target_date"])
    expiry_ok = pd.notna(cutoff_date) and on_date < target_date < cutoff_date
    liquidity_ok, liquidity_text = _liquidity_status(near, far)
    return {"pass_product": bool(product_ok), "pass_data_quality": bool(data_ok),
            "pass_expiry": bool(expiry_ok), "pass_liquidity": liquidity_ok,
            "latest_exit_date": cutoff_date, "liquidity_status": liquidity_text,
            "base_filters_pass": bool(product_ok and data_ok and expiry_ok and liquidity_ok)}


def _finish_filters(signal: dict, score_threshold: float) -> dict:
    """Apply cost/uncertainty gates and write readable explanations for all failures.
    An unwritten thesis allows a draft only; human-ledger entry requires a reason.
    """
    signal["pass_costs"] = bool(signal["net_benefit_usd_per_mmbtu"] > 0)
    score = signal["signal_score"]
    signal["pass_uncertainty"] = bool(np.isfinite(score) and abs(score) >= score_threshold)
    signal["pass_thesis"] = False
    failures = []
    messages = {"pass_product": "contract/product or multiplier mismatch",
                "pass_data_quality": "missing, stale, or invalid market observations",
                "pass_expiry": "target is not after entry and strictly before expiry buffer",
                "pass_liquidity": "liquidity is unknown or below configured floors",
                "pass_costs": "predicted move does not exceed complete round-trip costs",
                "pass_uncertainty": "insufficient matured error history or score below threshold"}
    for field, message in messages.items():
        if not signal[field]:
            failures.append(message)
    if not signal.get("pass_direction", True):
        failures.append("direction changed after the original recommendation")
    signal["candidate"] = not failures
    signal["filter_reasons"] = "; ".join(failures) if failures else "All mechanical filters pass; analyst thesis still required"
    signal["thesis"] = "TO BE WRITTEN BY ANALYST"
    return signal


def _update_market_fields(signal: dict, state: dict, on_date: pd.Timestamp,
                           cost_multiplier: float, use_quote_midpoints: bool) -> dict:
    """Refresh a signal from this session's actual leg observations and base costs.
    Original forecast/target are preserved; sensitivity multipliers do not alter stored base costs.
    """
    near = H.exact_price(state["market_prices"], signal["near_contract_id"], on_date)
    far = H.exact_price(state["market_prices"], signal["far_contract_id"], on_date)
    if near is None or far is None:
        signal.update({"candidate": False, "pass_data_quality": False,
                       "base_filters_pass": False, "filter_reasons": "Missing exact-date valid price; no carry-forward"})
        return signal
    contracts = state["contracts"].set_index("contract_id")
    multiplier_mmbtu = float(contracts.loc[signal["near_contract_id"], "multiplier_mmbtu"])
    cost_usd_per_mmbtu, method, quote_mode = estimate_round_trip_cost(near, far, on_date, multiplier_mmbtu)
    near_price_usd_per_mmbtu, far_price_usd_per_mmbtu = _observed_prices(near, far, on_date, use_quote_midpoints)
    # Forecast spread can be represented as forecast-near minus a zero reference.
    values = H.spread_values(near_price_usd_per_mmbtu, far_price_usd_per_mmbtu, signal["forecast_spread_usd_per_mmbtu"],
                             0.0, signal["spread_rmse_usd_per_mmbtu"], cost_usd_per_mmbtu * cost_multiplier)
    signal.update(values)
    signal.update({"near_price_usd_per_mmbtu": near_price_usd_per_mmbtu, "far_price_usd_per_mmbtu": far_price_usd_per_mmbtu,
                   "round_trip_cost_usd_per_mmbtu": cost_usd_per_mmbtu,
                   "applied_round_trip_cost_usd_per_mmbtu": cost_usd_per_mmbtu * cost_multiplier,
                   "cost_method": method, "quote_mode": quote_mode,
                   "near_quote_time": near.get("quote_time", pd.NaT), "far_quote_time": far.get("quote_time", pd.NaT),
                   "observation_date": on_date, "near_price_source": near["source"], "far_price_source": far["source"]})
    signal.update(_base_checks(state, signal, near, far, on_date))
    return signal


def _make_signal(state: dict, near_forecast: pd.Series, far_forecast: pd.Series,
                  errors: pd.DataFrame) -> dict:
    """Construct one recommendation candidate from two matching-horizon forecasts.
    Forecast spread errors are joint errors, never a sum of leg RMSEs.
    """
    forecast_date = pd.Timestamp(near_forecast["forecast_date"])
    near_id = str(near_forecast["contract_id"])
    far_id = str(far_forecast["contract_id"])
    rmse_usd_per_mmbtu, count, last_outcome = _past_rmse(errors, near_id, far_id, forecast_date)
    forecast_spread_usd_per_mmbtu = float(near_forecast["forecast_price_usd_per_mmbtu"])
    forecast_spread_usd_per_mmbtu -= float(far_forecast["forecast_price_usd_per_mmbtu"])
    signal = {"recommendation_id": f"{forecast_date:%Y%m%d}_{near_id}_{far_id}",
              "forecast_date": forecast_date, "decision_time": H.end_of_day(forecast_date),
              "near_contract_id": near_id, "far_contract_id": far_id,
              "near_delivery_month": near_forecast["delivery_month"], "far_delivery_month": far_forecast["delivery_month"],
              "target_date": near_forecast["target_date"], "forecast_spread_usd_per_mmbtu": forecast_spread_usd_per_mmbtu,
              "spread_rmse_usd_per_mmbtu": rmse_usd_per_mmbtu, "n_spread_error_observations": count,
              "rmse_max_outcome_date": last_outcome, "signal_definition": "projected holding-horizon spread change",
              "near_forecast_model": near_forecast["model_name"], "far_forecast_model": far_forecast["model_name"],
              "source": _source_name(state)}
    signal = _update_market_fields(signal, state, forecast_date, 1.0, False)
    if "pass_expiry" not in signal:
        return signal
    return _finish_filters(signal, S.SIGNAL_SCORE_THRESHOLD)


def refresh_signal_at_entry(signal: dict, state: dict, on_date: pd.Timestamp,
                              cost_multiplier: float = 1.0,
                              score_threshold: float | None = None) -> dict:
    """Recheck the original recommendation against a later session's actual prices.
    Its original target and direction stay binding; stale forecasts are not extended.
    """
    refreshed = dict(signal)
    original_direction = int(signal["direction"])
    on_date = pd.Timestamp(on_date).normalize()
    refreshed = _update_market_fields(refreshed, state, on_date, cost_multiplier, True)
    if not refreshed.get("pass_data_quality", False):
        refreshed["candidate"] = False
        return refreshed
    refreshed["pass_direction"] = refreshed["direction"] == original_direction
    threshold = S.SIGNAL_SCORE_THRESHOLD if score_threshold is None else score_threshold
    return _finish_filters(refreshed, threshold)


# ---- Step 4: Retain rejected signals for honest validation ----
def build_signals(state: dict) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Create all observed pair signals, their error history, and missing-pair notes.
    Rejected rows remain visible so later validation does not select only successes.
    """
    selected = _selected_forecasts(state)
    errors = build_spread_errors(state, selected)
    rows = []
    gaps = []
    if selected.empty:
        return pd.DataFrame(), errors, pd.DataFrame()
    for forecast_date in sorted(selected["forecast_date"].unique()):
        today = selected[selected["forecast_date"] == forecast_date].set_index("contract_id")
        for near_id, far_id in candidate_pairs(state):
            if near_id not in today.index or far_id not in today.index:
                gaps.append({"forecast_date": forecast_date, "near_contract_id": near_id,
                             "far_contract_id": far_id, "reason": "No valid same-date forecast for both legs (missing price, calendar, or expiry)",
                             "source": _source_name(state)})
                continue
            near = today.loc[near_id].copy()
            far = today.loc[far_id].copy()
            near["contract_id"] = near_id
            far["contract_id"] = far_id
            if near["target_date"] != far["target_date"]:
                gaps.append({"forecast_date": forecast_date, "near_contract_id": near_id,
                             "far_contract_id": far_id, "reason": "Leg target dates differ", "source": _source_name(state)})
                continue
            rows.append(_make_signal(state, near, far, errors))
    return pd.DataFrame(rows), errors, pd.DataFrame(gaps)


def main(state: dict | None = None) -> dict:
    """Run trading filters and hand all signal rows to the risk and validation stages.
    No ranking score is converted directly into a position size.
    """
    if state is None or "forecasts" not in state:
        from src.step03_pricing_model import main as pricing_main
        state = pricing_main(state)
    signals, errors, gaps = build_signals(state)
    state["signals"] = signals
    state["spread_errors"] = errors
    state["signal_data_gaps"] = gaps
    folder = S.OUTPUT_DIR / "signals"
    H.save_csv(signals, folder / "signals.csv", state["mode"])
    H.save_csv(errors, folder / "spread_errors.csv", state["mode"])
    H.save_csv(gaps, folder / "data_gaps.csv", state["mode"])
    candidate_count = int(signals["candidate"].sum()) if not signals.empty else 0
    print(f"Trading: {len(signals)} observed pair signals; {candidate_count} pass mechanical filters.")
    print("The error scale uses only completed earlier spread forecasts; unknown liquidity blocks entry by default.")
    print("Risk will now set permissible quantities; every draft still needs an analyst thesis and a human decision.")
    return state


if __name__ == "__main__":
    main()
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
    """Return whether all whole-book stress, margin, and concentration limits pass.
    An unknown stress loss fails closed; a covariance diagnostic is not a sizing limit.
    """
    loss_usd = metrics["portfolio_stress_loss_usd"]
    return bool(np.isfinite(loss_usd) and loss_usd <= S.PORTFOLIO_STRESS_BUDGET_USD
                and metrics["max_month_contracts"] <= S.MAX_CONTRACTS_PER_DELIVERY_MONTH
                and metrics["open_positions_count"] <= S.MAX_CONCURRENT_POSITIONS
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
    specifications = [
        ("per_trade_stress_loss", spread_units * loss_per_unit_usd, S.PER_TRADE_LOSS_BUDGET_USD, "USD"),
        ("portfolio_stress_loss", metrics["portfolio_stress_loss_usd"], S.PORTFOLIO_STRESS_BUDGET_USD, "USD"),
        ("delivery_month_concentration", metrics["max_month_contracts"], S.MAX_CONTRACTS_PER_DELIVERY_MONTH, "net contracts"),
        ("concurrent_positions", metrics["open_positions_count"], S.MAX_CONCURRENT_POSITIONS, "positions"),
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


def invalid_assessment(signal: dict, decision_date: pd.Timestamp, reason: str) -> dict:
    """Return an explicit zero-size rejection when risk cannot be computed safely.
    A missing estimate stays unavailable instead of appearing to pass a dollar limit.
    """
    check = {"recommendation_id": signal.get("recommendation_id", ""), "date": H.decision_timestamp(decision_date),
             "limit_name": "valid_risk_inputs", "actual_value": 0, "limit_value": 1, "passed": False,
             "units": "boolean", "proposed_spread_units": 0, "check_type": "binding policy", "reason": reason}
    return {"recommendation_id": signal.get("recommendation_id", ""), "decision_date": H.decision_timestamp(decision_date),
            "max_units": 0, "worst_stress_loss_per_unit_usd": np.nan, "portfolio_stress_loss_usd": np.nan,
            "portfolio_volatility_usd": np.nan, "added_stress_loss_usd": np.nan, "margin_usd": np.nan,
            "max_month_contracts": np.nan, "covariance_observations": 0, "risk_reason": reason,
            "risk_context": "decision-time open book", "checks": [check], "scenario_results": []}


def size_search(signal: dict, open_positions: list[dict], state: dict, decision_date: pd.Timestamp,
                loss_per_unit_usd: float, variants: list[dict], cost_multiplier: float) -> tuple[int, list[dict]]:
    """Reduce whole spread units until all dollar and concentration limits pass.
    Failed larger attempts remain in the audit table, preventing hidden limit overrides.
    """
    maximum_units = H.maximum_units(S.PER_TRADE_LOSS_BUDGET_USD, loss_per_unit_usd)
    existing_book = net_book(open_positions, state)
    existing_near_contracts = 0.0
    if signal["near_contract_id"] in existing_book.index:
        existing_near_contracts = abs(float(existing_book.loc[signal["near_contract_id"], "signed_contracts"]))
    # Even an offsetting new trade cannot exceed the old exposure plus the month cap.
    possible_units = int(existing_near_contracts + S.MAX_CONTRACTS_PER_DELIVERY_MONTH)
    tested_units = max(1, min(maximum_units, possible_units))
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
    error = validate_candidate(signal, state) or validate_scenarios(state, cost_multiplier)
    if error:
        return invalid_assessment(signal, decision_date, error)
    loss_per_unit_usd = standalone_loss_per_unit_usd(signal, state, cost_multiplier)
    if not np.isfinite(loss_per_unit_usd) or loss_per_unit_usd <= 0:
        return invalid_assessment(signal, decision_date, "No positive finite scenario-loss estimate; sizing is blocked.")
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
    reason = "Approved within all binding limits; human review and entry rechecks still required."
    if max_units == 0:
        reason = "Rejected by risk: " + ", ".join(failed_limits)
    metrics.update({"recommendation_id": signal.get("recommendation_id", ""), "decision_date": H.decision_timestamp(decision_date),
                    "max_units": max_units, "worst_stress_loss_per_unit_usd": loss_per_unit_usd,
                    "added_stress_loss_usd": metrics["portfolio_stress_loss_usd"] - previous["portfolio_stress_loss_usd"],
                    "risk_reason": reason, "risk_context": "decision-time open book", "checks": checks})
    return metrics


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
            f"**Past out-of-sample spread RMSE:** {number(signal.get('spread_rmse_usd_per_mmbtu'))} USD/MMBtu "
            f"from {number(signal.get('n_spread_error_observations'), 0)} matured errors.", "",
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
            f"**Month concentration:** {risk.get('net_contracts_by_month', 'unavailable')} net contracts. "
            f"**Assumed margin:** USD {number(risk.get('margin_usd'), 2)}; this is a governance assumption, not an exchange margin quote.", "",
            f"**One-day market volatility:** USD {number(risk.get('portfolio_volatility_usd'), 2)} "
            f"from {number(risk.get('covariance_observations'), 0)} complete changes. This differs from forecast RMSE.", "",
            "Joint scenarios assign one shock per exact contract. Gross-spread liquidation costs remain conservative.", ""]


def review_and_exit_sections(signal: dict) -> list[str]:
    """Print the thesis, executable exit conditions, and blank human decision fields.
    A draft never supplies a real human approval or implies guaranteed stop execution.
    """
    latest_exit = signal.get("latest_exit_date", pd.NaT)
    expiry_text = str(pd.Timestamp(latest_exit).date()) if pd.notna(latest_exit) else "verify calendar buffer"
    return ["## 7. Analyst thesis", "",
            "TO BE WRITTEN BY ANALYST: ______________________________", "",
            "Thesis invalidation: ____________________________________", "",
            "## 8. Exit rules", "",
            f"- Time: close by the original forecast target, {pd.Timestamp(signal['target_date']).date()}; delayed entry does not extend that target.",
            f"- Expiry: close no later than {expiry_text}, with the {S.EXIT_DAYS_BEFORE_EXPIRY}-session buffer.",
            f"- Loss: seek an exit if the open net loss exceeds USD {S.PER_TRADE_LOSS_BUDGET_USD:,.2f}; an exact stop price is not guaranteed.",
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
    lines.extend(review_and_exit_sections(signal))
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
    rows = []
    for signal in state["signals"].to_dict("records"):
        if bool(signal.get("candidate", False)):
            rows.append(write_recommendation(signal, state))
    state["recommendation_index"] = pd.DataFrame(rows)
    H.save_csv(state["recommendation_index"], S.OUTPUT_DIR / "recommendations" / "recommendation_index.csv", state["mode"])
    print(f"Recommendations: {len(rows)} dated drafts written; human approval is still required.")
    return state


if __name__ == "__main__":
    main()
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
    if mark["mark_pnl_usd"] < -S.PER_TRADE_LOSS_BUDGET_USD:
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
from src.make_synthetic_data import main as make_synthetic_data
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
