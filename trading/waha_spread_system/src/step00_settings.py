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
# For a file whose rows are NOT all fabricated. The pricing bridge's artefacts carry
# a real model's output, and pricing_nowcast.csv carries real Henry Hub settlement
# prices, so stamping them with the banner above told a reader that real data was
# invented. The practice-run warning still has to be visible, so it is kept and the
# per-row `source` column is named as the authority.
MIXED_PROVENANCE_BANNER = (
    "*** SYNTHETIC PRACTICE RUN – the market prices driving it are NOT real. "
    "Rows in THIS file are not all synthetic: each row's `source` column states "
    "its own provenance and is the authority. ***")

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

# ---- Step 3: The forecast is read from the pricing model, not fitted here ----
# DELETED: the four settings that configured this system's own least-squares price
# model -- its predictor list, its rows-per-predictor floor, the seasonal storage
# baseline window, and the minimum matured spread-error count behind its
# uncertainty scale. All four duplicated what pricing/ publishes and went with the
# forecast on the partner's instruction. trading/INTEGRATION.md names each one.
# Do not reintroduce them: a second forecast beside the pricing model's is exactly
# the overlap this integration removed.
#
# Which pricing component supplies the forecast. The trading WAH contract settles
# on a Waha-minus-Henry-Hub BASIS, so the bridge reads the component's basis
# series. waha_price is the competing model and is readable through the same door.
PRICING_FORECAST_MODEL = "waha_netback"
# Model labels written into forecasts.csv. DERIVED from the component name, so a
# different component cannot keep the old label.
PRICING_MODEL_NAME = "pricing_" + PRICING_FORECAST_MODEL
BASELINE_MODEL_NAME = "baseline_no_change"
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
# The round-trip cost is built up from four named components rather than typed as
# one number, so that a reader can see which part of it is weak and replace that
# part alone. EVERY component below is an ASSUMPTION, not a measurement.
#
# WHY NOTHING HERE IS MEASURED: the only Waha series carrying bid/ask that we hold
# is the NGTXOASI index, and it cannot calibrate an execution cost. 33% of its rows
# show a quoted spread wider than 0.25 USD/MMBtu, with a maximum of 2,500 USD/MMBtu
# against roughly 2 USD/MMBtu gas. Those are assessment artefacts: NGTXOASI is a
# published index assessment, not an order book. No tradeable spread can be measured
# from the data we hold.
# WHAT WOULD REPLACE THESE: timestamped intraday bid/ask from the venue or the
# clearing broker, or the desk's own fill records against the arrival mid.
#
# ASSUMPTION: half-spread crossed on one leg, one side, USD/MMBtu. Replaced by
# observed intraday quote widths for WAH calendar legs.
BID_ASK_COST_USD_PER_MMBTU = 0.015
# ASSUMPTION: market impact/slippage at the desk's target 40-lot leg, USD/MMBtu.
# Replaced by the desk's own fills measured against the arrival mid at that size.
SLIPPAGE_COST_USD_PER_MMBTU = 0.010
# ASSUMPTION: exchange plus clearing fee, USD/MMBtu. Replaced by the venue's
# published fee schedule for WAH and the clearing member's statement.
EXCHANGE_FEE_USD_PER_MMBTU = 0.0005
# ASSUMPTION: executing brokerage, USD/MMBtu. Replaced by the broker's rate card.
BROKERAGE_FEE_USD_PER_MMBTU = 0.0004
# A two-leg spread round trip pays each component four times: enter the near and
# far legs, then exit both. This count is arithmetic, not an assumption.
FILLS_PER_ROUND_TRIP = 4
# Assumed all-in round-trip spread cost, USD/MMBtu. DERIVED: editing any component
# above moves this total, so no figure quoted downstream can drift away from it.
ROUND_TRIP_COST_USD_PER_MMBTU = FILLS_PER_ROUND_TRIP * (
    BID_ASK_COST_USD_PER_MMBTU + SLIPPAGE_COST_USD_PER_MMBTU
    + EXCHANGE_FEE_USD_PER_MMBTU + BROKERAGE_FEE_USD_PER_MMBTU)
# Fee per contract per side, USD. DERIVED from the two fee components above, so the
# quoted-bid/ask cost path in step04 and the assumed path here charge the same fees.
# This replaces an earlier 0.0 that was flagged UNVERIFIED: zero commission is not a
# conservative placeholder, it is a claim that trading is free.
# ASSUMPTION inherited from its components; replaced by the same fee schedules.
COMMISSION_PER_CONTRACT_SIDE_USD = (
    EXCHANGE_FEE_USD_PER_MMBTU + BROKERAGE_FEE_USD_PER_MMBTU) * CONTRACT_MULTIPLIER_MMBTU
# GOVERNANCE CHOICE: Maximum quote age in calendar days; never fill missing settlements.
MAX_PRICE_STALENESS_DAYS = 1
# GOVERNANCE CHOICE: Minimum daily traded contracts; not a calibrated liquidity rule.
MIN_DAILY_VOLUME = 1
MIN_VOLUME = MIN_DAILY_VOLUME
# GOVERNANCE CHOICE: Minimum outstanding contracts; not a calibrated liquidity rule.
MIN_OPEN_INTEREST = 1
# GOVERNANCE CHOICE: Unknown liquidity blocks new entries by default.
ALLOW_UNKNOWN_LIQUIDITY = False

# ---- Step 5: The book, and the explicit dollar limits on it ----
# GOVERNANCE CHOICE: Capital allocated to this strategy, USD. The desk's figure.
CAPITAL_USD = 10_000_000.0
# GOVERNANCE CHOICE: The desk's target size for ONE leg of a spread, MMBtu.
# At CONTRACT_MULTIPLIER_MMBTU this is 40 contracts per leg; the risk model still
# sizes every trade down to whatever the dollar limits below allow.
TARGET_LEG_MMBTU = 100_000
# GOVERNANCE CHOICE: Loss budgets as a share of capital, dimensionless.
# Stated as fractions so that moving CAPITAL_USD moves both budgets with it.
PER_TRADE_LOSS_BUDGET_FRACTION = 0.01
PORTFOLIO_STRESS_BUDGET_FRACTION = 0.03
# Per-trade stress-loss limit, USD. DERIVED from capital, never typed.
PER_TRADE_LOSS_BUDGET_USD = PER_TRADE_LOSS_BUDGET_FRACTION * CAPITAL_USD
# Whole-book scenario-loss limit, USD. DERIVED from capital, never typed.
PORTFOLIO_STRESS_BUDGET_USD = PORTFOLIO_STRESS_BUDGET_FRACTION * CAPITAL_USD
# ASSUMPTION: initial margin per spread unit (one contract in each of two delivery
# months), USD. STILL NOT AN EXCHANGE QUOTATION. It does not scale with our capital,
# because it is the clearing house's number and not ours. Replaced by the venue's
# published inter-month spread margin for WAH plus the clearing member's add-on.
MARGIN_PER_SPREAD_USD = 1500.0
# GOVERNANCE CHOICE: Share of capital the desk will post as initial margin.
MARGIN_BUDGET_FRACTION_OF_CAPITAL = 0.10
# Total assumed margin budget, USD. DERIVED from capital; the per-spread figure it
# is compared against remains an assumption, so this limit is only as good as that.
MARGIN_BUDGET_USD = MARGIN_BUDGET_FRACTION_OF_CAPITAL * CAPITAL_USD
# REMOVED: MAX_CONTRACTS_PER_DELIVERY_MONTH and MAX_CONCURRENT_POSITIONS. The desk
# limits this book in dollars of stress loss and margin, not by counting contracts
# or open tickets. Do not reintroduce them without a stated dollar rationale.
# GOVERNANCE CHOICE: Calendar sessions for daily-change covariance, not optimized.
COVARIANCE_LOOKBACK_DAYS = 60
# GOVERNANCE CHOICE: Minimum complete daily changes for covariance, not optimized.
MIN_COVARIANCE_OBSERVATIONS = 20
# GOVERNANCE CHOICE: Warn below this count for a 99% historical VaR; not a guarantee above it.
MIN_OBSERVATIONS_FOR_99_VAR = 500
# GOVERNANCE CHOICE: Fewest signals a reported correlation may be computed on; not
# optimized. The reason it exists is arithmetic rather than statistical: at n=2 a
# correlation is ALWAYS +/-1, so the validation bucket once printed
# forecast_realized_correlation = 0.9999999999999999 on two signals whose directions
# were both wrong. Below this floor the statistic is reported as unavailable.
MIN_OBSERVATIONS_FOR_CORRELATION = 10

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
