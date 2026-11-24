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
