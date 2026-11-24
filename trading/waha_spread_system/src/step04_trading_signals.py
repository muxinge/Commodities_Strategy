"""
=====================================================================
step04_trading_signals.py
PLAN SECTION: 7b. Trading model
WHAT THIS DOES: Takes the pricing model's published calendar-spread forecast,
               scales it by that model's MEASURED out-of-sample spread error,
               and records every entry filter.
READS:  forecasts plus checked contracts, prices, and trading calendar
WRITES: output/signals/signals.csv, pair_spread_forecasts.csv, data_gaps.csv
KEY FORMULA: projected_change = forecast_spread - current_spread
=====================================================================

WHAT WAS DELETED AND WHY. Four functions built this system's own out-of-sample
spread-error history -- the leg-forecast merge, the realized-spread label, the
error table and the backward-looking error scale -- and used its root mean square
as the signal's uncertainty denominator. The forecast those errors scored is
gone, so the errors are gone with it. The step00 setting that gated the minimum
error count went with them. `trading/INTEGRATION.md` lists every deleted name.

WHAT THIS KEPT. `candidate_pairs`, the base filters, the cost estimate, the
signal score, the cost test and the entry recheck are all unchanged. Only the
forecast and its uncertainty scale moved to the pricing side.

WHERE `spread_rmse_usd_per_mmbtu` COMES FROM. `pricing_bridge.spread_forecast`
supplies it, and for the months this system actually trades it is the pricing
model's MEASURED out-of-sample error on an ADJACENT-MONTH DIFFERENCE: **1.2501
USD/MMBtu over 38 monthly pairs**, 2022-02 to 2025-04, derived at run time from
`pricing/waha_netback/runs/forecast/backtest.csv`. That is the error a
near-minus-far position actually runs, and it is barely smaller than the model's
1.3714 LEVEL RMSE because successive monthly errors correlate only +0.39 -- a
calendar spread cancels very little of this model's error. Every signal row
carries `spread_rmse_basis`, which names the quantity used, beside
`model_backtest_rmse_usd_per_mmbtu` and `uncertainty_caveat`.

A run whose contracts fell inside the pricing model's FORWARD horizon would be
scaled by the published scenario fan instead, and the bridge says in that case,
on the row, that the fan understates the error. No contract in this system's
universe resolves that way, so that path is not what the figures above describe.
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

# trading/ is APPENDED, never inserted. It used to hold a stale duplicate `src`
# package, which prepending would have let a later `from src import ...` resolve to;
# that copy is now archived at trading/_archive/src and trading/ holds no `src` at
# all, so the append is defence in depth rather than a live fix.
TRADING_DIR = Path(__file__).resolve().parents[2]
if str(TRADING_DIR) not in sys.path:
    sys.path.append(str(TRADING_DIR))

import pricing_bridge as bridge  # noqa: E402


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
    """Label derived rows with the run's MARKET-INPUT provenance.
    Synthetic inputs cannot acquire the name of a real price provider.

    This is the provenance of the prices, not of the forecast. The forecast's own
    provenance is `forecast_source`, which names the pricing model and its run: a
    model's output is neither a market observation nor fabricated data, so it must
    not be labelled SYNTHETIC and must not borrow a vendor's name.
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


def pair_spread_forecast(near_delivery_month: str, far_delivery_month: str) -> dict:
    """Return the pricing model's published spread forecast and its uncertainty scale.
    One call is the single source of both, so the two can never disagree on a row.
    """
    return bridge.spread_forecast(str(near_delivery_month), str(far_delivery_month),
                                  S.PRICING_FORECAST_MODEL)


def build_pair_spread_forecasts(state: dict) -> pd.DataFrame:
    """Record the published spread forecast and its uncertainty for every traded pair.
    This replaces the deleted matured-error table; it is where the RMSE comes from.
    """
    rows = []
    contracts = state["contracts"].set_index("contract_id")
    for near_id, far_id in candidate_pairs(state):
        near_month = str(contracts.loc[near_id, "delivery_month"])
        far_month = str(contracts.loc[far_id, "delivery_month"])
        row = {"near_contract_id": near_id, "far_contract_id": far_id}
        try:
            row.update(pair_spread_forecast(near_month, far_month))
        except bridge.PricingCoverageError as error:
            row.update({"near_delivery_month": near_month, "far_delivery_month": far_month,
                        "uncertainty_caveat": f"No published forecast: {error}"})
        # The rows are the PRICING MODEL's output, so they declare that, not the
        # run's market-input provenance, which is recorded separately beside it.
        row["source"] = row.get("forecast_source", _source_name(state))
        row["market_input_source"] = _source_name(state)
        rows.append(row)
    return pd.DataFrame(rows)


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
        # MARKET IMPACT IS NOT IN A QUOTE. A bid/ask width is the price of the size
        # at the top of the book; the desk's target is 40 lots a leg, and moving
        # that size costs more than the quoted width. This branch omitted
        # SLIPPAGE_COST_USD_PER_MMBTU entirely, so for a market quoting the assumed
        # 0.03 width it charged 0.0636 against the assumed path's 0.1036 -- 39%
        # cheaper, which loosens pass_costs and raises permitted size. The binding
        # requirement is that cost be CONSERVATIVE on EVERY branch, not on one.
        cost_usd_per_mmbtu += S.FILLS_PER_ROUND_TRIP * S.SLIPPAGE_COST_USD_PER_MMBTU
        return cost_usd_per_mmbtu, "quoted bid/ask estimate plus assumed impact", "bid_ask"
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
    # THE REASON MUST NAME A MECHANISM THAT STILL EXISTS. This gate used to blame an
    # "insufficient matured error history", which named the backward-looking error
    # machinery this integration deleted -- nothing of it has a live definition, and
    # the observation count on the row is a constant that can never be insufficient.
    # It was the stated cause of rejection on 120 of 166 rows. There are exactly two
    # ways this gate can fail now, and the message names both and prints the
    # threshold the score was actually tested against.
    uncertainty_message = (
        f"|signal_score| below the {score_threshold:g} entry threshold"
        if np.isfinite(score) else
        "no finite signal score: the pricing model published no forecast or no "
        "uncertainty scale for this pair")
    messages = {"pass_product": "contract/product or multiplier mismatch",
                "pass_data_quality": "missing, stale, or invalid market observations",
                "pass_expiry": "target is not after entry and strictly before expiry buffer",
                "pass_liquidity": "liquidity is unknown or below configured floors",
                "pass_costs": "predicted move does not exceed complete round-trip costs",
                "pass_uncertainty": uncertainty_message}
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


def _make_signal(state: dict, near_forecast: pd.Series, far_forecast: pd.Series) -> dict:
    """Construct one recommendation candidate from the published spread forecast.
    The forecast and its uncertainty come from ONE bridge call, so they cannot disagree.
    """
    forecast_date = pd.Timestamp(near_forecast["forecast_date"])
    near_id = str(near_forecast["contract_id"])
    far_id = str(far_forecast["contract_id"])
    published = pair_spread_forecast(near_forecast["delivery_month"], far_forecast["delivery_month"])
    # CONSISTENCY: the pair's spread forecast must be the two leg forecasts step03
    # attached, or two different pricing reads have been mixed in one signal.
    leg_spread_usd_per_mmbtu = float(near_forecast["forecast_price_usd_per_mmbtu"])
    leg_spread_usd_per_mmbtu -= float(far_forecast["forecast_price_usd_per_mmbtu"])
    if not np.isclose(leg_spread_usd_per_mmbtu, published["forecast_spread_usd_per_mmbtu"], atol=1e-9):
        raise ValueError("The pair forecast disagrees with the two leg forecasts step03 attached.")
    signal = {"recommendation_id": f"{forecast_date:%Y%m%d}_{near_id}_{far_id}",
              "forecast_date": forecast_date, "decision_time": H.end_of_day(forecast_date),
              "near_contract_id": near_id, "far_contract_id": far_id,
              "near_delivery_month": near_forecast["delivery_month"], "far_delivery_month": far_forecast["delivery_month"],
              "target_date": near_forecast["target_date"],
              "forecast_spread_usd_per_mmbtu": published["forecast_spread_usd_per_mmbtu"],
              "spread_rmse_usd_per_mmbtu": published["spread_rmse_usd_per_mmbtu"],
              # The column name steps 05-08 read is kept; the COUNT is now the number
              # of observations behind the uncertainty scale, not matured errors.
              "n_spread_error_observations": published["n_scenarios"],
              "spread_rmse_basis": published["spread_rmse_basis"],
              "model_backtest_rmse_usd_per_mmbtu": published["model_backtest_rmse_usd_per_mmbtu"],
              "model_backtest_mae_usd_per_mmbtu": published["model_backtest_mae_usd_per_mmbtu"],
              "n_backtest_months": published["n_backtest_months"],
              "uncertainty_caveat": published["uncertainty_caveat"],
              "near_pricing_period": published["near_pricing_period"],
              "far_pricing_period": published["far_pricing_period"],
              "pricing_model": published["pricing_model"],
              "pricing_kind": published["pricing_kind"],
              "pricing_issued_at": published["pricing_issued_at"],
              "pricing_source_vintage": published["pricing_source_vintage"],
              "forecast_source": published["forecast_source"],
              "forecast_issued_after_decision": bool(near_forecast["forecast_issued_after_decision"]),
              "signal_definition": "projected holding-horizon spread change",
              "near_forecast_model": near_forecast["model_name"], "far_forecast_model": far_forecast["model_name"],
              # The row's forecast, its uncertainty scale (spread_rmse 1.2501 at the
              # time of writing) and the component's backtest error are all the
              # pricing model's output, so the row declares the pricing run, exactly
              # as build_pair_spread_forecasts does. Writing "SYNTHETIC" here told a
              # teammate grepping for what to regenerate that a real model's
              # measured error was fabricated. The prices this is computed against
              # are recorded separately and not lost.
              "source": published["forecast_source"],
              "market_input_source": _source_name(state)}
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
    pair_forecasts = build_pair_spread_forecasts(state)
    rows = []
    gaps = []
    if selected.empty:
        return pd.DataFrame(), pair_forecasts, pd.DataFrame()
    published_periods = ", ".join(bridge.pricing_periods(S.PRICING_FORECAST_MODEL))
    missing_reason = ("No valid same-date pricing forecast for both legs: a missing price, "
                      "calendar or expiry, or a delivery month "
                      f"{S.PRICING_FORECAST_MODEL} does not publish (it publishes "
                      f"{published_periods}; see pricing_coverage.csv)")
    for forecast_date in sorted(selected["forecast_date"].unique()):
        today = selected[selected["forecast_date"] == forecast_date].set_index("contract_id")
        for near_id, far_id in candidate_pairs(state):
            if near_id not in today.index or far_id not in today.index:
                gaps.append({"forecast_date": forecast_date, "near_contract_id": near_id,
                             "far_contract_id": far_id, "reason": missing_reason,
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
            rows.append(_make_signal(state, near, far))
    return pd.DataFrame(rows), pair_forecasts, pd.DataFrame(gaps)


def main(state: dict | None = None) -> dict:
    """Run trading filters and hand all signal rows to the risk and validation stages.
    No ranking score is converted directly into a position size.
    """
    if state is None or "forecasts" not in state:
        from src.step03_pricing_model import main as pricing_main
        state = pricing_main(state)
    signals, pair_forecasts, gaps = build_signals(state)
    state["signals"] = signals
    state["pair_spread_forecasts"] = pair_forecasts
    state["signal_data_gaps"] = gaps
    folder = S.OUTPUT_DIR / "signals"
    H.save_csv(signals, folder / "signals.csv", state["mode"])
    H.save_csv(pair_forecasts, folder / "pair_spread_forecasts.csv", state["mode"])
    # The name "spread_envelope" described the fan, which is no longer the scale.
    (folder / "spread_envelope.csv").unlink(missing_ok=True)
    H.save_csv(gaps, folder / "data_gaps.csv", state["mode"])
    # The deleted matured-error table must not survive as a stale file.
    (folder / "spread_errors.csv").unlink(missing_ok=True)
    candidate_count = int(signals["candidate"].sum()) if not signals.empty else 0
    print(f"Trading: {len(signals)} observed pair signals; {candidate_count} pass mechanical filters.")
    if not signals.empty:
        # The scale differs by kind, so the sentence is read off the row, not assumed:
        # a forward fan gives an envelope that understates the error, a nowcast gives
        # the model's measured spread error, which does not.
        scale_rmse = signals["spread_rmse_usd_per_mmbtu"].max()
        backtest_rmse = signals["model_backtest_rmse_usd_per_mmbtu"].max()
        bases = sorted(signals["spread_rmse_basis"].unique())
        print(f"The error scale is {'; '.join(bases)}, at most {scale_rmse:.4f} USD/MMBtu, "
              f"against {S.PRICING_FORECAST_MODEL}'s own published out-of-sample LEVEL RMSE "
              f"of {backtest_rmse:.4f}.")
        if any("envelope" in basis for basis in bases):
            print("A scenario envelope carries no part of the model's own mean error, so it "
                  "UNDERSTATES the error and those scores are too large in magnitude.")
        print(f"Pricing kinds in play: {', '.join(sorted(signals['pricing_kind'].unique()))}. "
              "A nowcast knows its own month's realised balance. Unknown liquidity blocks "
              "entry by default.")
    print("Risk will now set permissible quantities; every draft still needs an analyst thesis and a human decision.")
    return state


if __name__ == "__main__":
    main()
