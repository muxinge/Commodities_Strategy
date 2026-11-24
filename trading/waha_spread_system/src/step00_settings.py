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
import sys

# The desk's loss budgets are derived from the size it trades and from the pricing
# component's MEASURED error, so this module has to be able to read that error. The
# bridge is imported, never copied: a typed per-unit figure here would be stale the
# moment the pricing run changed. trading/ is APPENDED, never inserted, for the same
# reason step03 appends it -- a stale duplicate `src` package used to live there.
_TRADING_DIR = Path(__file__).resolve().parents[2]
if str(_TRADING_DIR) not in sys.path:
    sys.path.append(str(_TRADING_DIR))

import pricing_bridge as _bridge  # noqa: E402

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

# ---- Step 5: The book, the size it trades, and the dollar limits that follow ----
# GOVERNANCE CHOICE: Capital allocated to this strategy, USD. The desk's figure.
CAPITAL_USD = 10_000_000.0
# GOVERNANCE CHOICE: The desk's target size for ONE leg of a spread, MMBtu.
# THE DESK TRADES SIX FIGURES PER LEG: roughly 100,000 to 999,999 MMBtu, which at
# CONTRACT_MULTIPLIER_MMBTU is 40 to 400 contracts. 100,000 is the current target
# and 999,999 the top of the range the desk named.
TARGET_LEG_MMBTU = 100_000
MAX_TRADED_LEG_MMBTU = 999_999
# Whole spread units at the target leg size. DERIVED. The risk model divides each
# contract's OWN metadata multiplier instead (H.desk_target_units), so a contract
# published at a different size gets a different unit count; this constant uses the
# published WAH size because the budgets below are a desk-level figure.
TARGET_SPREAD_UNITS = int(TARGET_LEG_MMBTU // CONTRACT_MULTIPLIER_MMBTU)

# THE LOSS BUDGETS FOLLOW THE TRADE SIZE. THEY DO NOT CAP IT.
#
# WHAT WAS WRONG. Both budgets used to be fixed fractions of capital -- 1% per
# trade and 3% for the book -- and the per-trade one then decided the size:
# min(100,000 / 7,592.61, 40) = min(13, 40) = 13 units, i.e. 32,500 MMBtu per leg.
# That is five figures against a six-figure instruction, and the budget was the
# binding constraint at 98.7% of itself, so the desk's stated size was unreachable
# without editing a capital fraction that has nothing to do with size.
#
# WHAT IT IS NOW. The per-trade budget IS the target position's own worst stress
# loss, measured: TARGET_SPREAD_UNITS times the worst loss one spread unit takes
# over the pricing component's measured-error stress set. So a full-size trade fits
# its budget exactly, by construction, and the desk's target is what binds.
#
# WHAT THIS COSTS, STATED. These are measured consequences, not choices, and the
# percentages are computed here rather than typed. INTEGRATION.md reports them.
# Nothing below re-tightens a budget to make the share of capital look smaller.
#
# ASSUMPTION, and the one the desk can change: how many full-size positions may be
# stressed at once. This is NOT a limit on the number of open tickets -- the removed
# MAX_CONCURRENT_POSITIONS was that, and it stays removed. Nothing counts positions;
# this scales one dollar budget into the whole-book dollar budget.
CONCURRENT_FULL_SIZE_POSITIONS = 3
# Worst stress loss on ONE spread unit, USD. MEASURED, read from the pricing
# component's published out-of-sample error through trading/pricing_bridge.py, never
# typed. It is the same number the risk model charges a candidate per unit; see
# test_the_per_unit_stress_loss_in_settings_is_the_one_risk_measures.
WORST_STRESS_LOSS_PER_UNIT_USD = _bridge.worst_stress_loss_per_unit_usd(
    CONTRACT_MULTIPLIER_MMBTU, ROUND_TRIP_COST_USD_PER_MMBTU, PRICING_FORECAST_MODEL)
# Per-trade stress-loss limit, USD. DERIVED from the size traded, never typed.
PER_TRADE_LOSS_BUDGET_USD = TARGET_SPREAD_UNITS * WORST_STRESS_LOSS_PER_UNIT_USD
# Whole-book scenario-loss limit, USD. DERIVED from the same per-trade figure.
PORTFOLIO_STRESS_BUDGET_USD = CONCURRENT_FULL_SIZE_POSITIONS * PER_TRADE_LOSS_BUDGET_USD
# What those budgets are as shares of capital. DERIVED and reported, not inputs.
PER_TRADE_LOSS_BUDGET_SHARE_OF_CAPITAL = PER_TRADE_LOSS_BUDGET_USD / CAPITAL_USD
PORTFOLIO_STRESS_BUDGET_SHARE_OF_CAPITAL = PORTFOLIO_STRESS_BUDGET_USD / CAPITAL_USD
# GOVERNANCE CHOICE, and still an UNSET POLICY LEVEL: the per-position open-loss
# stop at the desk's target size, as a share of capital. This used to BE the
# per-trade loss budget, and it cannot be any more: a stop has to sit below the
# stress loss it guards, while the budget above now equals that stress loss. The
# rate is unchanged at PER_TRADE stop / TARGET_SPREAD_UNITS = 2,500 USD per spread
# unit. How tight the stop should be is a decision the desk still owes; only the
# proportionality and this separation are decided here.
POSITION_STOP_BUDGET_FRACTION = 0.01
POSITION_STOP_BUDGET_USD = POSITION_STOP_BUDGET_FRACTION * CAPITAL_USD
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
# DELETED: MIN_OBSERVATIONS_FOR_CORRELATION. Its only reader was step08's
# signal-strength bucket table, which scored the forecast a second time and went with
# the rest of the pricing-validation overlap. Nothing in this system reports a
# correlation now. Do not reintroduce the setting without reintroducing a statistic
# that needs it, and do not reintroduce that statistic: the pricing component scores
# its own forecast.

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
