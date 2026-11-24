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

# The worst stress loss ONE spread unit takes is a MEASUREMENT of the pricing
# component's error, and this module reports it beside the loss budgets, so this
# module has to be able to read that error. The budgets themselves are shares of
# CAPITAL_USD and are not measured -- see THE LOSS BUDGETS ARE A RISK APPETITE
# below. The bridge is imported, never copied: a typed per-unit figure here would
# be stale the moment the pricing run changed. trading/ is APPENDED, never inserted, for the same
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
# series. There is no competing model any more: waha_price was retired in the
# 2026-11-24 cleanup, and MODELS in pricing_bridge.py now holds one entry. The
# registry shape is kept because the refusal path -- an unknown name raises rather
# than silently falling back to a fixture -- is what the bridge's tests pin.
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

# THE LOSS BUDGETS ARE A RISK APPETITE. THEY MUST BE ABLE TO REFUSE A TRADE.
#
# TWO WRONG VERSIONS PRECEDED THIS ONE, and both are worth stating so neither
# comes back.
#
# (1) A capital fraction too small for the book. 1% per trade and 3% for the book
# sized min(100,000 / 7,592.61, 40) = min(13, 40) = 13 units, i.e. 32,500 MMBtu per
# leg -- five figures against the desk's six-figure instruction, with the budget
# binding at 98.7% of itself. The fraction was wrong; making it a fraction was not.
#
# (2) A budget DERIVED from the traded size: PER_TRADE_LOSS_BUDGET_USD =
# TARGET_SPREAD_UNITS * WORST_STRESS_LOSS_PER_UNIT_USD, with the book budget three
# times it. That fixed the size but destroyed the limit. The check is
# `position_stress_loss <= budget`, so for a full-size position it read `X <= X`,
# and because BOTH sides scaled with the size, no target was ever refused -- at
# 999,999 MMBtu per leg just as much as at 100,000. A limit that cannot bind is a
# descriptive label, and only MARGIN_BUDGET_USD was left able to refuse anything.
#
# WHAT IT IS NOW. Both budgets are a stated share of CAPITAL_USD again, which is
# what a risk appetite is: a number the desk owns, that does NOT move when the
# position moves. The default fraction is chosen so the desk's current target is
# permitted with modest headroom -- it is not chosen to make the target fit
# exactly, because an exact fit is version (2) again.
# trading/tests/test_settings.py::test_moving_the_desks_target_cannot_move_the_loss_budgets
# runs this file at both ends of the desk's range and fails if either budget moves.
#
# RISK APPETITE. THE DESK'S TO SET, and the only dial that decides how much of the
# desk's stated 99,999-999,999 MMBtu/leg range is reachable. It is the share of
# CAPITAL_USD this desk will put at stress on ONE position. Nothing in this model
# can choose it: it is a statement about how much money the desk is prepared to
# lose, not a measurement of anything.
#
# WHERE THE DEFAULT COMES FROM, and it is still a choice. A full-size position at
# the current TARGET_LEG_MMBTU puts 3.04% of capital at stress (measured; see
# TARGET_POSITION_STRESS_SHARE_OF_CAPITAL below, which is computed, not typed).
# 0.035 is that rounded up to the next half-percent of capital, so the target is
# permitted with room for roughly six more spread units and anything materially
# larger is refused. trading/INTEGRATION.md tabulates what other settings cost.
PER_TRADE_LOSS_BUDGET_FRACTION = 0.035
# Per-trade stress-loss limit, USD. DERIVED from capital and the appetite above.
PER_TRADE_LOSS_BUDGET_USD = PER_TRADE_LOSS_BUDGET_FRACTION * CAPITAL_USD
# ASSUMPTION, and the one the desk can change: how many full-size positions may be
# stressed at once. This is NOT a limit on the number of open tickets -- the removed
# MAX_CONCURRENT_POSITIONS was that, and it stays removed. Nothing counts positions;
# this scales the per-trade appetite into the whole-book appetite.
CONCURRENT_FULL_SIZE_POSITIONS = 3
# Whole-book share of capital at stress. DERIVED from the per-trade appetite, so
# one dial moves both, and it is a capital fraction for the same reason: a book
# budget that scaled with the book could not refuse a book either.
PORTFOLIO_STRESS_BUDGET_FRACTION = (
    CONCURRENT_FULL_SIZE_POSITIONS * PER_TRADE_LOSS_BUDGET_FRACTION)
# Whole-book scenario-loss limit, USD. DERIVED from capital and that fraction.
PORTFOLIO_STRESS_BUDGET_USD = PORTFOLIO_STRESS_BUDGET_FRACTION * CAPITAL_USD
# Worst stress loss on ONE spread unit, USD. MEASURED, read from the pricing
# component's published out-of-sample error through trading/pricing_bridge.py, never
# typed. It is the same number the risk model charges a candidate per unit; see
# test_the_per_unit_stress_loss_in_settings_is_the_one_risk_measures. It is what
# makes this module do file I/O at import.
WORST_STRESS_LOSS_PER_UNIT_USD = _bridge.worst_stress_loss_per_unit_usd(
    CONTRACT_MULTIPLIER_MMBTU, ROUND_TRIP_COST_USD_PER_MMBTU, PRICING_FORECAST_MODEL)
# What the desk's target size costs at stress. MEASURED CONSEQUENCE, reported and
# never a limit: it is what the per-trade budget is CHECKED AGAINST at full size,
# not what the budget is. INTEGRATION.md prints both and the gap between them.
TARGET_POSITION_STRESS_LOSS_USD = TARGET_SPREAD_UNITS * WORST_STRESS_LOSS_PER_UNIT_USD
TARGET_POSITION_STRESS_SHARE_OF_CAPITAL = TARGET_POSITION_STRESS_LOSS_USD / CAPITAL_USD
# GOVERNANCE CHOICE, and still an UNSET POLICY LEVEL: the per-position open-loss
# stop at the desk's target size, as a share of capital. This used to BE the
# per-trade loss budget, and it cannot be any more: a stop has to sit below the
# stress loss it guards, and PER_TRADE_LOSS_BUDGET_USD now sits above it. The rate
# is unchanged at POSITION_STOP_BUDGET_USD / TARGET_SPREAD_UNITS = 2,500 USD per
# spread unit. How tight the stop should be is a decision the desk still owes; only
# the proportionality and this separation are decided here.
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
