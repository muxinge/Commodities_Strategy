"""
=====================================================================
step03_pricing_model.py
PLAN SECTION: 7a. Pricing model
WHAT THIS DOES: Reads the pricing components' published nine-scenario Waha
               forecast through trading/pricing_bridge.py and attaches it to
               each actual WAH contract. It no longer fits a model of its own.
READS:  contracts, market_prices, trading_calendar, and the pricing contract CSVs
WRITES: output/forecasts/forecasts.csv, pricing_forecast.csv, pricing_coverage.csv
KEY FORMULA: forecast_price = the pricing model's published basis for the month
=====================================================================

WHAT WAS DELETED AND WHY. This module used to build three fundamentals
predictors per contract/date and fit a pooled least-squares regression on
matured outcomes. That duplicated the forecast `pricing/` already publishes, and
the partner's instruction was explicit: *"For any overlapping parts, like
forecasting and signal in risk model, delete risk model's part."* The feature
builder, the per-date refit, the storage/production/congestion pipeline and the
feature audit are all gone, together with the regression helpers in step01 and
the three predictor settings in step00 that only this module read. The module
name, the `main(state)` CLI and the `forecasts` table's shape are kept, because
steps 04-08 import them. `trading/INTEGRATION.md` lists every deleted name.

TWO CONFLICTS, BOTH RESOLVED IN FAVOUR OF PRICING, BOTH RECORDED.

1. DELIVERY MONTHS DO NOT LINE UP. The pricing components' forward fan covers
   the six months ahead of their own run; this system's contracts are earlier,
   and the intersection with the fan is EMPTY. A month is therefore resolved
   only to ITSELF, in the fan or in the component's nowcast history, and never
   to the same calendar month of a different year -- that would be a label
   collision, not a forecast. A month in neither place gets no forecast at all,
   and `pricing_coverage.csv` records the decision for every contract so a
   missing one is visible rather than silently absent.

2. THE HISTORICAL PRICES ARE NOWCASTS. A nowcast is priced from its own month's
   REALISED quantities and REALISED Gulf Coast settle, so it knows things a
   forecaster at the decision date could not have known. It is optimistic by
   construction and `pricing_kind` on every row says which kind it is.

3. THE PRICING RUN IS ISSUED AFTER THE DECISION DATES. This is a LOOKAHEAD and
   it is not hidden: every forecast row carries
   `forecast_issued_after_decision`, and `main` prints how many rows are
   affected. The old module was walk-forward and refit at each date; a single
   published pricing run cannot be, so the forecast evaluation in step08 is
   optimistic. Fixing it needs a pricing run per decision date, which the
   pricing side does not currently produce.

THE STRESS SET IS NOT THE SCENARIO FAN. The fan answers "how wide is my
forecast"; a stress set answers "what if something I did not forecast happens".
They are different objects, and the pricing components do not publish the second
one, so it is NOT an overlapping part to delete. `stress_scenarios` below builds
an adverse two-sided set from the component's own MEASURED out-of-sample error,
and keeps a liquidation-cost stress the pricing side says nothing about.
=====================================================================
"""

from pathlib import Path
import sys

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


# ---- Step 1: Decide when a forecast is made, exactly as before ----
def _source_name(state: dict) -> str:
    """Return an honest label for the run's own market inputs.
    Synthetic inputs stay synthetic; they never become market observations.

    THIS IS THE PROVENANCE OF THE PRICES, NOT OF THE FORECAST. It is written into
    `market_input_source` on every row this module emits, and into `source` only on
    a row whose own content really is the run's fabricated price -- the no-change
    baseline forecast, which IS today's settlement carried forward. A row holding
    the pricing model's published level gets the pricing run's label instead,
    because a model's output computed in this repository is neither a market
    observation nor fabricated data.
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


# ---- Step 2: Ask the pricing model which contracts it can price at all ----
def pricing_coverage(state: dict) -> pd.DataFrame:
    """Record, per traded contract, whether the pricing model publishes its month.
    A contract with no published month gets no forecast and says so in writing.
    """
    model = S.PRICING_FORECAST_MODEL
    forward = bridge.pricing_periods(model)
    nowcast = bridge.nowcast_periods(model)
    rows = []
    contracts = state["contracts"][state["contracts"]["product"] == S.TRADED_PRODUCT]
    for _, contract_row in contracts.iterrows():
        delivery_month = str(contract_row["delivery_month"])
        period, match, kind = "", "", "none"
        covered = True
        try:
            period, match, kind = bridge.resolve_delivery_month(delivery_month, model)
        except bridge.PricingCoverageError as error:
            covered = False
            match = str(error)
        # Every substantive field on this row -- covered, period, kind, the fan's
        # months, the nowcast span -- is the pricing component's own answer, so the
        # row declares the pricing run. A refusal is still the model's answer. The
        # contract side of the join is recorded separately and not lost.
        rows.append({"contract_id": str(contract_row["contract_id"]),
                     "delivery_month": delivery_month, "pricing_model": model,
                     "pricing_covered": covered, "pricing_period": period,
                     "pricing_kind": kind, "pricing_period_match": match,
                     "pricing_forward_fan_periods": ", ".join(forward),
                     "pricing_nowcast_span": (f"{nowcast[0]}..{nowcast[-1]}" if nowcast else ""),
                     "source": bridge.forecast_source_label(
                         model, kind if covered else "month not priced"),
                     "market_input_source": _source_name(state)})
    return pd.DataFrame(rows)


# ---- Step 3: Attach the published forecast to each dated contract ----
def cross_series_caveat(state: dict, contract_row: pd.Series) -> str:
    """Say, on the row, that the forecast and the traded price are different series.

    THE SIGNAL IS AN OFFSET BETWEEN TWO SERIES. `forecast_price_usd_per_mmbtu` is
    the pricing component's basis for a REAL delivery month. The price it is
    compared against -- `current_price_usd_per_mmbtu`, and the settlement step08
    scores it on -- is this run's own contract, whose ticker and provenance are
    read off the contract table below. In synthetic mode that is a fabricated price
    for a fictional contract that shares nothing with the model's series except a
    month label. Nothing in the code or the outputs said so, and that offset is the
    entire signal: every candidate in this book is short at the same forecast
    spread. The arithmetic is unchanged; what changes is that it is now stated.
    """
    ticker = str(contract_row.get("provider_ticker", "unnamed"))
    price_source = str(contract_row.get("source", _source_name(state)))
    return (f"CROSS-SERIES: the forecast level is {S.PRICING_FORECAST_MODEL}'s published "
            f"basis for {contract_row['delivery_month']}; the price it is differenced "
            f"against is contract {contract_row['contract_id']} (provider_ticker "
            f"{ticker}, source {price_source}), a different series that shares only a "
            f"month label with it. A forecast-versus-settlement error therefore measures "
            f"the offset between the two series, not this model's forecast skill.")


def _contract_forecast_rows(state: dict, contract_row: pd.Series,
                            decision_date: pd.Timestamp) -> list[dict]:
    """Return the baseline and the pricing-model forecast for one contract/date.
    Both rows share one target date, so step04 can only pair matching horizons.
    """
    contract_id = str(contract_row["contract_id"])
    current_row = H.exact_price(state["market_prices"], contract_id, decision_date)
    target_date = H.planned_target_date(state["trading_calendar"], decision_date,
                                        S.HORIZON_TRADING_DAYS)
    if current_row is None or pd.isna(target_date) or target_date > contract_row["last_trade_date"]:
        return []
    delivery_month = str(contract_row["delivery_month"])
    try:
        forecast_usd_per_mmbtu, match, kind = bridge.basis_level(delivery_month,
                                                                S.PRICING_FORECAST_MODEL)
    except bridge.PricingCoverageError:
        # The pricing model does not price this delivery month. No forecast is
        # invented for it; pricing_coverage.csv carries the reason.
        return []
    period = delivery_month
    current_price_usd_per_mmbtu = float(current_row["settle_usd_per_mmbtu"])
    stamp, vintage = bridge.run_stamp(S.PRICING_FORECAST_MODEL)
    issued_at = pd.Timestamp(stamp.split(",")[0])
    decision_time = H.end_of_day(decision_date)
    common = {
        "forecast_date": decision_date, "decision_time": decision_time,
        "contract_id": contract_id, "delivery_month": delivery_month,
        "target_date": target_date,
        "current_price_usd_per_mmbtu": current_price_usd_per_mmbtu,
        "target_definition": (f"the pricing model's published {delivery_month} basis level "
                              f"({kind}), held to the session {S.HORIZON_TRADING_DAYS} "
                              "sessions ahead"),
        "model_version": S.MODEL_VERSION,
        "pricing_model": S.PRICING_FORECAST_MODEL, "pricing_period": period,
        "pricing_kind": kind, "pricing_period_match": match,
        "pricing_issued_at": issued_at, "pricing_source_vintage": vintage,
        # NO-LOOKAHEAD, FAILING OPENLY: a published pricing run has one issue date,
        # so a decision before it is using information that did not exist yet. A
        # nowcast is worse still: it also knows its own month's realised balance.
        "forecast_issued_after_decision": bool(issued_at > decision_time),
        # The provenance of the run's PRICES. Each row's own `source` and
        # `forecast_source` are set per model below, because the two rows of a pair
        # do not come from the same place.
        "market_input_source": _source_name(state),
        "cross_series_caveat": cross_series_caveat(state, contract_row),
    }
    pricing_label = bridge.forecast_source_label(S.PRICING_FORECAST_MODEL, kind)
    baseline_label = _source_name(state)
    rows = []
    for model_name, forecast_price_usd_per_mmbtu, reason, row_source in (
        (S.BASELINE_MODEL_NAME, current_price_usd_per_mmbtu,
         "Baseline: today's settlement carried unchanged to the target date",
         baseline_label),
        (S.PRICING_MODEL_NAME, forecast_usd_per_mmbtu,
         f"Selected: {S.PRICING_FORECAST_MODEL}'s published base-scenario basis for {period}",
         pricing_label),
    ):
        row = common.copy()
        row["model_name"] = model_name
        # PER ROW, BOTH WAYS. The baseline row's forecast IS this run's own
        # settlement, so it keeps the market inputs' label and a reader who greps
        # SYNTHETIC still finds it. The pricing row's forecast is a model's output
        # computed in this repository and must not be called fabricated.
        row["source"] = row_source
        row["forecast_source"] = row_source
        row["forecast_price_usd_per_mmbtu"] = forecast_price_usd_per_mmbtu
        # Predicted change = the forecast level - today's settlement, USD/MMBtu.
        row["predicted_change_usd_per_mmbtu"] = forecast_price_usd_per_mmbtu - current_price_usd_per_mmbtu
        row["selected_model"] = model_name == S.PRICING_MODEL_NAME
        row["selection_reason"] = reason
        rows.append(row)
    return rows


def build_forecasts(state: dict) -> pd.DataFrame:
    """Attach the published pricing forecast to every dated, priced contract.
    Nothing is fitted here; the same published level is read for every decision date.
    """
    rows = []
    contracts = state["contracts"][state["contracts"]["product"] == S.TRADED_PRODUCT]
    for decision_date in _decision_dates(state):
        for _, contract_row in contracts.iterrows():
            if contract_row["last_trade_date"] < decision_date:
                continue
            rows.extend(_contract_forecast_rows(state, contract_row, decision_date))
    return pd.DataFrame(rows)


# ---- Step 4: Replace the risk model's own stress shocks with the published ones ----
def stress_scenarios(state: dict) -> pd.DataFrame:
    """Return the book's stress table, built from the pricing model's MEASURED error.
    Adverse and two-sided, with a liquidation-cost stress the fan cannot supply.

    WHY NOT THE SCENARIO FAN. The forecast fan was tried here and it is the wrong
    object: 5 of its 9 scenarios are exactly zero in every published month and the
    other 4 are one-sided negative, so a short calendar spread gained in all of them
    and the worst stress loss per unit fell from 7,592.61 USD to 259.00 -- the round
    trip and nothing else -- taking the size the dollar limits alone permit from 40
    units to 1,172. Both
    figures are recomputed in trading/tests/test_integration_note.py rather than
    typed here. A scenario fan says how wide a forecast is; a stress set says what happens if
    something unforecast occurs. The pricing components do not publish the second, so
    stress scenarios were never an overlapping part to delete.

    CONFLICT, recorded. The synthetic table held seven free-text shocks, every row
    labelled "assumption: fictional exercise; not calibrated market shocks". Those
    are replaced, but by MEASURED error statistics rather than by the fan. One
    dimension stays an assumption and says so on its own row: the liquidation-cost
    multiple, because no component publishes a liquidation cost.
    """
    return bridge.stress_scenarios_from_measured_error(S.PRICING_FORECAST_MODEL)


# ---- Step 5: Save transparent handoffs for the trading stage ----
def main(state: dict | None = None) -> dict:
    """Run the pricing bridge and return the state with forecasts and coverage.
    Standalone execution loads checked local inputs; it never downloads data.
    """
    if state is None:
        from src.step02_load_and_check_data import main as load_data
        state = load_data()
    model = S.PRICING_FORECAST_MODEL
    published = bridge.load_pricing_forecast(model)
    coverage = pricing_coverage(state)
    forecasts = build_forecasts(state)
    state["pricing_forecast"] = published
    state["pricing_nowcast"] = bridge.load_pricing_nowcast(model)
    state["pricing_measured_error"] = pd.DataFrame([bridge.measured_error_stats(model)])
    state["pricing_coverage"] = coverage
    state["forecasts"] = forecasts
    # The risk model's fictional shocks are replaced by the published scenarios.
    state["stress_scenarios_as_supplied"] = state["stress_scenarios"]
    state["stress_scenarios"] = stress_scenarios(state)
    folder = S.OUTPUT_DIR / "forecasts"
    H.save_csv(published, folder / "pricing_forecast.csv", state["mode"])
    H.save_csv(state["pricing_nowcast"], folder / "pricing_nowcast.csv", state["mode"])
    H.save_csv(state["pricing_measured_error"], folder / "pricing_measured_error.csv", state["mode"])
    H.save_csv(coverage, folder / "pricing_coverage.csv", state["mode"])
    H.save_csv(forecasts, folder / "forecasts.csv", state["mode"])
    H.save_csv(state["stress_scenarios"], folder / "stress_scenarios_measured.csv", state["mode"])
    # The fan-as-stress-set experiment left a file claiming to be the stress table.
    (folder / "stress_scenarios_from_pricing.csv").unlink(missing_ok=True)
    # The deleted feature pipeline's outputs must not survive as a stale file that
    # a reader mistakes for this run's working.
    for retired in ("features.csv", "feature_audit.csv"):
        (folder / retired).unlink(missing_ok=True)
    selected_count = int(forecasts["selected_model"].sum()) if not forecasts.empty else 0
    uncovered = coverage.loc[~coverage["pricing_covered"], "delivery_month"].tolist()
    covered = coverage.loc[coverage["pricing_covered"]]
    print(f"Pricing: {selected_count} dated contract forecasts read from {model}; "
          f"nothing is fitted here.")
    print(f"Priced contracts: {len(covered)} of {len(coverage)} "
          f"({', '.join(covered['delivery_month']) or 'none'}), all as "
          f"{', '.join(sorted(covered['pricing_kind'].unique())) or 'none'}. "
          f"No forecast for {', '.join(uncovered) or 'none'}; no other year's "
          "number is substituted for them.")
    stale = int(forecasts["forecast_issued_after_decision"].sum()) if not forecasts.empty else 0
    print(f"LOOKAHEAD: {stale} of {len(forecasts)} forecast rows were issued AFTER their own "
          "decision date, and a nowcast also knows its own month's realised balance.")
    if not forecasts.empty:
        # THE SIGNAL IS A CROSS-SERIES OFFSET, and until now nothing said so. The
        # magnitudes are computed from this run's own rows, never typed.
        selected = forecasts[forecasts["selected_model"] == True]
        offsets = (selected["forecast_price_usd_per_mmbtu"]
                   - selected["current_price_usd_per_mmbtu"]).abs()
        all_contracts = state["contracts"]
        traded = all_contracts.loc[all_contracts["delivery_month"].isin(selected["delivery_month"])]
        tickers = ", ".join(sorted(traded["provider_ticker"].astype(str).unique()))
        print(f"CROSS-SERIES: the forecast level is {model}'s published basis for a real "
              f"delivery month; the price it is differenced against is this run's own "
              f"contract settlement ({tickers}; source "
              f"{', '.join(sorted(traded['source'].astype(str).unique()))}, seed "
              f"{S.SYNTHETIC_SEED}). The two share only a month label, so the gap between "
              f"them IS the signal: |forecast - traded price| averages {offsets.mean():.4f} "
              f"and reaches {offsets.max():.4f} USD/MMBtu over {len(offsets)} rows. A "
              "forecast-versus-settlement error measures that offset, not forecast skill.")
    stress = state["stress_scenarios"]
    spread_shocks = (stress["near_month_shock_usd_per_mmbtu"]
                     - stress["far_month_shock_usd_per_mmbtu"])
    error = bridge.measured_error_stats(model)
    print(f"Stress: {len(stress)} scenarios built from {model}'s MEASURED error over "
          f"{error['n_months']} months, replacing "
          f"{len(state['stress_scenarios_as_supplied'])} fictional rows. Spread shocks "
          f"{spread_shocks.min():+.4f} to {spread_shocks.max():+.4f} USD/MMBtu, exit-cost "
          f"multiple up to {stress['exit_cost_multiplier'].max():g}x. The forecast fan is "
          "NOT used as a stress set: it is one-sided and mostly zero.")
    return state


if __name__ == "__main__":
    main()
