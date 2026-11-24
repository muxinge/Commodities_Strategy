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

1. DELIVERY MONTHS DO NOT LINE UP. The pricing components publish the six
   months forward of their own run; this system's contracts are an earlier,
   different set. `pricing_bridge.resolve_delivery_month` therefore uses the
   same CALENDAR month where the exact month is not published, and refuses
   outright where no month of the year matches. `pricing_coverage.csv` records
   the decision for every contract, so a contract that gets no forecast is
   visible rather than silently missing.

2. THE PRICING RUN IS ISSUED AFTER THE DECISION DATES. This is a LOOKAHEAD and
   it is not hidden: every forecast row carries
   `forecast_issued_after_decision`, and `main` prints how many rows are
   affected. The old module was walk-forward and refit at each date; a single
   published pricing run cannot be, so the forecast evaluation in step08 is
   in-sample with respect to the pricing model's own inputs and its errors are
   therefore optimistic. Fixing it needs a pricing run per decision date, which
   the pricing side does not currently produce.
=====================================================================
"""

from pathlib import Path
import sys

import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import step00_settings as S
from src import step01_helpers as H

# trading/ is APPENDED, never inserted: it holds a stale src/ package, and
# prepending it would let a later `from src import ...` resolve to the stale copy.
TRADING_DIR = Path(__file__).resolve().parents[2]
if str(TRADING_DIR) not in sys.path:
    sys.path.append(str(TRADING_DIR))

import pricing_bridge as bridge  # noqa: E402


# ---- Step 1: Decide when a forecast is made, exactly as before ----
def _source_name(state: dict) -> str:
    """Return an honest label for the run's own market inputs.
    Synthetic inputs stay synthetic; they never become market observations.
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
    published = bridge.pricing_periods(model)
    rows = []
    contracts = state["contracts"][state["contracts"]["product"] == S.TRADED_PRODUCT]
    for _, contract_row in contracts.iterrows():
        delivery_month = str(contract_row["delivery_month"])
        period, match = "", ""
        covered = True
        try:
            period, match = bridge.resolve_delivery_month(delivery_month, model)
        except bridge.PricingCoverageError as error:
            covered = False
            match = str(error)
        rows.append({"contract_id": str(contract_row["contract_id"]),
                     "delivery_month": delivery_month, "pricing_model": model,
                     "pricing_covered": covered, "pricing_period": period,
                     "pricing_period_match": match,
                     "pricing_published_periods": ", ".join(published),
                     "source": _source_name(state)})
    return pd.DataFrame(rows)


def _published_basis(delivery_month: str) -> tuple[float, str, str]:
    """Return the published base-scenario basis for a month, USD/MMBtu, plus provenance.
    An unpublished month raises; this function never substitutes a different month's price.
    """
    model = S.PRICING_FORECAST_MODEL
    period, match = bridge.resolve_delivery_month(delivery_month, model)
    frame = bridge.load_pricing_forecast(model)
    rows = frame[(frame["delivery_month"] == period) & (frame["scenario"] == "base")]
    if len(rows) != 1:
        raise bridge.PricingCoverageError(
            f"{model} published {len(rows)} base rows for {period}; exactly one is required.")
    return float(rows.iloc[0]["basis_usd_per_mmbtu"]), period, match


# ---- Step 3: Attach the published forecast to each dated contract ----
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
        forecast_usd_per_mmbtu, period, match = _published_basis(delivery_month)
    except bridge.PricingCoverageError:
        # The pricing model does not price this delivery month. No forecast is
        # invented for it; pricing_coverage.csv carries the reason.
        return []
    current_price_usd_per_mmbtu = float(current_row["settle_usd_per_mmbtu"])
    issued_at = pd.Timestamp(bridge.load_pricing_forecast(S.PRICING_FORECAST_MODEL)
                             ["issued_at"].iloc[0].split(",")[0])
    decision_time = H.end_of_day(decision_date)
    common = {
        "forecast_date": decision_date, "decision_time": decision_time,
        "contract_id": contract_id, "delivery_month": delivery_month,
        "target_date": target_date,
        "current_price_usd_per_mmbtu": current_price_usd_per_mmbtu,
        "target_definition": (f"the pricing model's published {delivery_month} basis level, "
                              f"held to the session {S.HORIZON_TRADING_DAYS} sessions ahead"),
        "model_version": S.MODEL_VERSION,
        "pricing_model": S.PRICING_FORECAST_MODEL, "pricing_period": period,
        "pricing_period_match": match,
        "pricing_issued_at": issued_at,
        "pricing_source_vintage": str(bridge.load_pricing_forecast(S.PRICING_FORECAST_MODEL)
                                      ["source_vintage"].iloc[0]),
        # NO-LOOKAHEAD, FAILING OPENLY: a published pricing run has one issue date,
        # so a decision before it is using information that did not exist yet.
        "forecast_issued_after_decision": bool(issued_at > decision_time),
        "forecast_source": bridge.forecast_source_label(S.PRICING_FORECAST_MODEL),
        "source": _source_name(state),
    }
    rows = []
    for model_name, forecast_price_usd_per_mmbtu, reason in (
        (S.BASELINE_MODEL_NAME, current_price_usd_per_mmbtu,
         "Baseline: today's settlement carried unchanged to the target date"),
        (S.PRICING_MODEL_NAME, forecast_usd_per_mmbtu,
         f"Selected: {S.PRICING_FORECAST_MODEL}'s published base-scenario basis for {period}"),
    ):
        row = common.copy()
        row["model_name"] = model_name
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
    """Return the nine published scenario deviations as the book's stress table.
    The traded month pair with pricing coverage supplies the shocks; base is zero.

    CONFLICT, resolved in favour of pricing. The synthetic table held seven free-text
    shocks, every row labelled "assumption: fictional exercise; not calibrated market
    shocks". Those overlap our nine published scenarios, so they are deleted. The
    replacement carries exit_cost_multiplier 1.0 on every row because the pricing
    components publish no liquidation-cost scenario; the fictional table's 3.0
    "difficult liquidation" row has no published counterpart and that stress now
    lives only in step08's COST_MULTIPLIERS sweep.
    """
    model = S.PRICING_FORECAST_MODEL
    months = {str(month) for month in state["contracts"]["delivery_month"]}
    for near_month, far_month in S.CANDIDATE_PAIRS:
        for delivery_month in sorted(months):
            if int(delivery_month[-2:]) != near_month:
                continue
            far_year = int(delivery_month[:4]) + int(far_month <= near_month)
            far_delivery_month = f"{far_year:04d}-{far_month:02d}"
            if far_delivery_month not in months:
                continue
            if bridge.has_coverage(delivery_month, model) and bridge.has_coverage(far_delivery_month, model):
                return bridge.stress_scenarios_from_pricing(delivery_month, far_delivery_month, model)
    raise bridge.PricingCoverageError(
        f"{model} covers no declared candidate pair, so no published stress shocks exist. "
        f"Published periods: {list(bridge.pricing_periods(model))}.")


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
    state["pricing_coverage"] = coverage
    state["forecasts"] = forecasts
    # The risk model's fictional shocks are replaced by the published scenarios.
    state["stress_scenarios_as_supplied"] = state["stress_scenarios"]
    state["stress_scenarios"] = stress_scenarios(state)
    folder = S.OUTPUT_DIR / "forecasts"
    H.save_csv(published, folder / "pricing_forecast.csv", state["mode"])
    H.save_csv(coverage, folder / "pricing_coverage.csv", state["mode"])
    H.save_csv(forecasts, folder / "forecasts.csv", state["mode"])
    H.save_csv(state["stress_scenarios"], folder / "stress_scenarios_from_pricing.csv", state["mode"])
    # The deleted feature pipeline's outputs must not survive as a stale file that
    # a reader mistakes for this run's working.
    for retired in ("features.csv", "feature_audit.csv"):
        (folder / retired).unlink(missing_ok=True)
    selected_count = int(forecasts["selected_model"].sum()) if not forecasts.empty else 0
    uncovered = coverage.loc[~coverage["pricing_covered"], "delivery_month"].tolist()
    print(f"Pricing: {selected_count} dated contract forecasts read from {model}; "
          f"nothing is fitted here.")
    print(f"Published delivery months: {', '.join(bridge.pricing_periods(model))}. "
          f"Traded months with no published forecast: {', '.join(uncovered) or 'none'}.")
    stale = int(forecasts["forecast_issued_after_decision"].sum()) if not forecasts.empty else 0
    print(f"LOOKAHEAD: {stale} of {len(forecasts)} forecast rows were issued AFTER their own "
          "decision date, because one published pricing run serves every date.")
    print(f"Stress shocks now come from {model}'s {len(state['stress_scenarios'])} published "
          f"scenarios, replacing {len(state['stress_scenarios_as_supplied'])} fictional rows.")
    return state


if __name__ == "__main__":
    main()
