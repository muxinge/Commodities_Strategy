"""
=====================================================================
pricing_bridge.py
PLAN SECTION: Risk / pricing integration, Task 2
WHAT THIS DOES: Reads the pricing components' published nine-scenario Waha
               forecast and hands the trading system a spread forecast, an
               uncertainty envelope and a stress-scenario table.
READS:  pricing/waha_netback/runs/forecast/waha_netback.csv
        pricing/waha_price/runs/forecast/waha_price.csv
        pricing/waha_netback/runs/forecast/metrics.json  (the component's own backtest)
WRITES: Nothing. It is a reader; step03 writes the forecast tables.
KEY FORMULA: spread shock = scenario level - base level, in USD/MMBtu.
=====================================================================

WHY THIS FILE EXISTS. The trading system used to fit its own OLS price model on
three fundamentals predictors. That duplicated what `pricing/` already produces,
so the partner's instruction was to delete the trading side's forecast and read
ours instead: *"For any overlapping parts, like forecasting and signal in risk
model, delete risk model's part."* Where the two halves disagreed on a name, a
unit or a shape, the pricing side wins and the change is recorded in
`trading/INTEGRATION.md`.

WHAT THE BRIDGE IMPORTS, STATED HONESTLY. The forecast it carries is
**not validated**, and it is not better than the market. Over the 39 months it can be
scored on, the netback model's mean absolute error is $1.091/MMBtu against
**$0.805 for the Waha forward read off a screen** -- the model loses to the
price a trader can already see (`pricing/waha_netback/README.md`, the model
comparison table; the same figures are published as machine-readable numbers in
`pricing/waha_netback/runs/forecast/metrics.json`, which is where this module
reads them from rather than typing them).

WHY `spread_rmse_usd_per_mmbtu` MAY **UNDERSTATE** THE TRUE ERROR. The number
this bridge supplies as the signal's uncertainty is the dispersion of the nine
published scenarios around base -- the *envelope*, not a measured forecast
error. Two separate facts make that an optimistic scale:

1. The netback band carries capacity uncertainty and nothing else. It contains
   no part of the model's own mean error, and its published backtest coverage is
   **4 of 39 months**, with the band exactly zero in 35 of those 39
   (`pricing/waha_netback/src/compare.py`, `band_vs_error`). Several of the nine
   scenarios are numerically identical in any given month, so the envelope can
   be narrow for reasons that have nothing to do with how wrong the point
   forecast is.
2. The envelope is a *spread* dispersion, and a spread cancels any shock the two
   delivery months share.

So the signal score built on it is **larger in magnitude than a score built on
the model's measured error would be**, and more candidates pass the score
threshold than deserve to. Every `spread_forecast` therefore carries the
component's own published backtest error beside the envelope
(`model_backtest_rmse_usd_per_mmbtu`, `n_backtest_months`) and an
`uncertainty_caveat` saying which is which, so a reader of signals.csv or of a
recommendation card is never shown the narrow number alone.

PROVENANCE. These rows are neither SYNTHETIC nor a vendor print. They are a real
model's output, computed in this repo, over market inputs that may themselves be
synthetic. `forecast_source_label` is the only label used for them, and it says
exactly that.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
PRICING_DIR = REPO_ROOT / "pricing"
# APPENDED, not inserted: trading/ carries a stale src/ package and prepending the
# repo root must never change which `src` the trading package itself resolves to.
if str(REPO_ROOT) not in sys.path:
    sys.path.append(str(REPO_ROOT))

from pricing import contract  # noqa: E402  (the pricing side is the authority on shape)


class PricingCoverageError(LookupError):
    """Raised when the pricing components publish no forecast for a delivery month."""


# ---- Step 1: Name the live components; refuse anything else ----
# CONFLICT, resolved in favour of pricing: the trading system's WAH contract
# settles on "IFERC Waha monthly index minus matching NYMEX Henry Hub final
# settlement" -- a BASIS. So the basis component is the one a WAH forecast comes
# from, and the outright is carried only for the audit trail.
MODELS: dict[str, dict[str, str]] = {
    "waha_netback": {
        "forecast_csv": "waha_netback/runs/forecast/waha_netback.csv",
        "metrics_json": "waha_netback/runs/forecast/metrics.json",
        "outright_component": "WahaNetback",
        "basis_component": "WahaNetbackBasis",
    },
    "waha_price": {
        "forecast_csv": "waha_price/runs/forecast/waha_price.csv",
        # This component publishes no backtest metrics file of its own.
        "metrics_json": "",
        "outright_component": "WahaPrice",
        "basis_component": "WahaBasis",
    },
}

# The retired fixture's columns. `pricing/pricing-output-fixture/` used `series`
# with HenryHub/WahaBasis/WahaOutright and carried `unit` and `synthetic`; we no
# longer emit any of that, and reading it would silently reintroduce a HenryHub
# series the live contract does not have.
RETIRED_FIXTURE_COLUMNS = ("series", "unit", "synthetic")

_CACHE: dict = {}


def _model_spec(model: str) -> dict[str, str]:
    """Return one live component's file layout, or refuse by name.
    An unknown name is an error, never a silent fall back to a fixture.
    """
    if model not in MODELS:
        raise ValueError(
            f"Unknown pricing model {model!r}. The live components are "
            f"{sorted(MODELS)}; pricing/pricing-output-fixture/ is a retired "
            "schema (series/unit/synthetic plus a HenryHub series) and is not read.")
    return MODELS[model]


def forecast_source_label(model: str = "waha_netback") -> str:
    """Return the one provenance label used for every pricing-derived figure.
    A model's output is not a market observation and it is not synthetic data.
    """
    spec = _model_spec(model)
    frame = _read_forecast_csv(model)
    issued_at = sorted(frame["issued_at"].astype(str).unique())
    vintage = sorted(frame["source_vintage"].astype(str).unique())
    return (f"PRICING MODEL OUTPUT: {model} ({spec['basis_component']}), "
            f"issued {','.join(issued_at)}, input vintage {','.join(vintage)}; "
            "a model forecast computed in this repository, not a market "
            "observation and not fabricated data")


# ---- Step 2: Read the published contract, one row per month and scenario ----
def _read_forecast_csv(model: str) -> pd.DataFrame:
    """Read one component's forecast CSV and refuse the retired fixture schema.
    Only monthly periods are kept; bom/day rows are a different period type.
    """
    key = ("csv", model)
    if key in _CACHE:
        return _CACHE[key]
    spec = _model_spec(model)
    path = PRICING_DIR / spec["forecast_csv"]
    if not path.exists():
        raise FileNotFoundError(f"The pricing component has not been run: {path}")
    frame = pd.read_csv(path, dtype={"period": str})
    present_fixture_columns = [name for name in RETIRED_FIXTURE_COLUMNS if name in frame.columns]
    if present_fixture_columns or "component" not in frame.columns:
        raise ValueError(
            f"{path} does not match the live pricing contract. The contract's core "
            f"columns are {list(contract.CORE_COLUMNS)}; this file carries "
            f"{present_fixture_columns or list(frame.columns)}.")
    monthly = frame.loc[frame["period_type"] == "month"].copy()
    if monthly.empty:
        raise ValueError(f"{path} publishes no monthly periods to forecast a delivery month from.")
    _CACHE[key] = monthly
    return monthly


def load_pricing_forecast(model: str = "waha_netback") -> pd.DataFrame:
    """Return one row per delivery month and scenario, in USD/MMBtu.
    The scenario set is validated against the pricing contract, not assumed.
    """
    key = ("forecast", model)
    if key in _CACHE:
        return _CACHE[key]
    spec = _model_spec(model)
    monthly = _read_forecast_csv(model)
    wanted = (spec["basis_component"], spec["outright_component"])
    rows = monthly.loc[monthly["component"].isin(wanted)]
    missing = set(wanted) - set(rows["component"].unique())
    if missing:
        raise ValueError(f"{model} publishes no {sorted(missing)} rows; the bridge needs both.")
    # Before: one row per component/month/scenario. After: one row per month and
    # scenario with the basis and the outright side by side.
    wide = rows.pivot_table(index=["period", "scenario"], columns="component",
                            values="value", aggfunc="first")
    if wide.isna().to_numpy().any():
        raise ValueError(f"{model} is missing a component value for some month/scenario pair.")
    wide = wide.reset_index().rename(columns={
        "period": "delivery_month",
        spec["basis_component"]: "basis_usd_per_mmbtu",
        spec["outright_component"]: "outright_usd_per_mmbtu"})
    issued_at = sorted(monthly["issued_at"].astype(str).unique())
    vintage = sorted(monthly["source_vintage"].astype(str).unique())
    frame = wide.assign(issued_at=",".join(issued_at), source_vintage=",".join(vintage),
                        model=model)
    frame = frame[["delivery_month", "scenario", "basis_usd_per_mmbtu",
                   "outright_usd_per_mmbtu", "issued_at", "source_vintage", "model"]]
    frame = frame.sort_values(["delivery_month", "scenario"]).reset_index(drop=True)
    published = set(frame["scenario"])
    if published != set(contract.SCENARIOS):
        raise ValueError(
            f"{model} publishes scenarios {sorted(published)}; the pricing contract "
            f"declares {sorted(contract.SCENARIOS)}. Review Focus 4: no scenario may "
            "be dropped or doubled on the way into the risk model.")
    expected_rows = len(contract.SCENARIOS) * frame["delivery_month"].nunique()
    if len(frame) != expected_rows:
        raise ValueError(f"{model} gave {len(frame)} rows for {expected_rows} month/scenario pairs.")
    _CACHE[key] = frame
    return frame


def pricing_periods(model: str = "waha_netback") -> tuple[str, ...]:
    """Return the delivery months the component actually publishes, sorted."""
    return tuple(sorted(load_pricing_forecast(model)["delivery_month"].unique()))


def backtest_metrics(model: str = "waha_netback") -> dict:
    """Return the component's OWN published out-of-sample metrics, read not typed.
    A component that publishes none returns empty; its error stays unknown, not zero.
    """
    spec = _model_spec(model)
    if not spec["metrics_json"]:
        return {}
    path = PRICING_DIR / spec["metrics_json"]
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


# ---- Step 3: Map a traded delivery month onto a published one ----
def resolve_delivery_month(delivery_month: str, model: str = "waha_netback") -> tuple[str, str]:
    """Return the published period standing in for a traded delivery month.
    An exact month is used as itself; otherwise the same calendar month, labelled.

    CONFLICT, recorded. The pricing components publish the six months forward of
    their own run; the trading system's contracts are a different, earlier set.
    Where the exact month is not published this returns the earliest published
    period with the SAME CALENDAR MONTH and says so in the second return value,
    because a basis is strongly seasonal and April cannot stand in for July.
    Where no calendar month matches at all it raises: the bridge does not invent
    a month the pricing model never priced.
    """
    published = pricing_periods(model)
    requested = str(delivery_month)
    if requested in published:
        return requested, "exact published delivery month"
    month_of_year = requested[-2:]
    same_month = [period for period in published if period[-2:] == month_of_year]
    if same_month:
        return same_month[0], (
            f"calendar-month stand-in: {model} does not publish {requested}, so its "
            f"{same_month[0]} forecast is used for the same calendar month")
    raise PricingCoverageError(
        f"{model} publishes no forecast for delivery month {requested} and no other "
        f"month of the year {month_of_year}; published periods are {list(published)}.")


def has_coverage(delivery_month: str, model: str = "waha_netback") -> bool:
    """Return whether a traded delivery month can be forecast at all."""
    try:
        resolve_delivery_month(delivery_month, model)
    except PricingCoverageError:
        return False
    return True


def _scenario_levels(delivery_month: str, model: str) -> pd.Series:
    """Return the basis level in USD/MMBtu for one published month, by scenario."""
    period, _ = resolve_delivery_month(delivery_month, model)
    frame = load_pricing_forecast(model)
    rows = frame.loc[frame["delivery_month"] == period]
    return rows.set_index("scenario")["basis_usd_per_mmbtu"].reindex(list(contract.SCENARIOS))


# ---- Step 4: The spread forecast and its nine-scenario envelope ----
def spread_forecast(front: str, back: str, model: str = "waha_netback") -> dict:
    """Return the published calendar-spread forecast and its envelope, USD/MMBtu.
    The spread is earlier-minus-later, matching the trading system's convention.
    """
    near_levels = _scenario_levels(front, model)
    far_levels = _scenario_levels(back, model)
    if near_levels.isna().any() or far_levels.isna().any():
        raise PricingCoverageError(f"{model} left a scenario blank for {front} or {back}.")
    near_period, near_match = resolve_delivery_month(front, model)
    far_period, far_match = resolve_delivery_month(back, model)
    # Calendar spread by scenario = earlier month's basis - later month's basis.
    spreads = near_levels - far_levels
    base_spread = float(spreads.loc["base"])
    # The envelope is the root mean square DEVIATION FROM BASE across the nine
    # published scenarios. base contributes a zero deviation, by construction.
    deviations = (spreads - base_spread).to_numpy(dtype=float)
    envelope_rmse = float(np.sqrt(np.mean(deviations ** 2)))
    metrics = backtest_metrics(model)
    backtest_rmse = float(metrics.get("rmse", np.nan))
    backtest_mae = float(metrics.get("mae", np.nan))
    backtest_months = int(metrics.get("n", 0))
    caveat = (
        f"spread_rmse_usd_per_mmbtu {envelope_rmse:.4f} is the dispersion of {model}'s "
        f"{len(contract.SCENARIOS)} published scenarios around base, NOT a measured "
        "forecast error. The band carries input uncertainty and no part of the model's "
        "own mean error, so it UNDERSTATES the true error and the signal score built "
        "on it is too large in magnitude.")
    if np.isfinite(backtest_rmse):
        caveat += (f" The component's own published out-of-sample level error over "
                   f"{backtest_months} months is RMSE {backtest_rmse:.4f} / MAE "
                   f"{backtest_mae:.4f} USD/MMBtu (metrics.json).")
    else:
        caveat += f" {model} publishes no backtest metrics, so its true error is unknown."
    return {
        "pricing_model": model,
        "near_delivery_month": str(front), "far_delivery_month": str(back),
        "near_pricing_period": near_period, "far_pricing_period": far_period,
        "near_period_match": near_match, "far_period_match": far_match,
        "near_forecast_usd_per_mmbtu": float(near_levels.loc["base"]),
        "far_forecast_usd_per_mmbtu": float(far_levels.loc["base"]),
        "forecast_spread_usd_per_mmbtu": base_spread,
        "spread_rmse_usd_per_mmbtu": envelope_rmse,
        "spread_rmse_basis": f"{len(contract.SCENARIOS)}-scenario envelope around base",
        "n_scenarios": len(contract.SCENARIOS),
        "model_backtest_rmse_usd_per_mmbtu": backtest_rmse,
        "model_backtest_mae_usd_per_mmbtu": backtest_mae,
        "n_backtest_months": backtest_months,
        "uncertainty_caveat": caveat,
        "pricing_issued_at": str(load_pricing_forecast(model)["issued_at"].iloc[0]),
        "pricing_source_vintage": str(load_pricing_forecast(model)["source_vintage"].iloc[0]),
        "forecast_source": forecast_source_label(model),
    }


# ---- Step 5: The stress table, in the schema the risk model already validates ----
def stress_scenarios_from_pricing(front: str, back: str,
                                  model: str = "waha_netback") -> pd.DataFrame:
    """Return nine stress rows in stress_scenarios.csv's exact schema, USD/MMBtu.
    A shock is the scenario's published level minus base, so base is a zero shock.

    The shocks are per MMBtu, NOT per contract. Multiplying by the 2,500 MMBtu
    contract size here would look plausible and be wrong by the contract size;
    the risk model applies the multiplier itself.

    The pricing components publish no liquidation-cost scenario, so every
    exit_cost_multiplier is 1.0. The replaced fictional table carried a 3.0
    "difficult liquidation" row; that stress now lives only in step08's
    COST_MULTIPLIERS sweep, and INTEGRATION.md records the change.
    """
    near_levels = _scenario_levels(front, model)
    far_levels = _scenario_levels(back, model)
    if near_levels.isna().any() or far_levels.isna().any():
        raise PricingCoverageError(f"{model} left a scenario blank for {front} or {back}.")
    near_period, _ = resolve_delivery_month(front, model)
    far_period, _ = resolve_delivery_month(back, model)
    base_near = float(near_levels.loc["base"])
    base_far = float(far_levels.loc["base"])
    label = forecast_source_label(model)
    rows = []
    for scenario in contract.SCENARIOS:
        rows.append({
            "scenario_name": scenario,
            # Shock = this scenario's published level - the base level, USD/MMBtu.
            "near_month_shock_usd_per_mmbtu": float(near_levels.loc[scenario]) - base_near,
            "far_month_shock_usd_per_mmbtu": float(far_levels.loc[scenario]) - base_far,
            "exit_cost_multiplier": 1.0,
            "basis_for_numbers": (
                f"{model} scenario {scenario} less base, for published periods "
                f"{near_period} and {far_period}; USD/MMBtu"),
            "source": label,
        })
    frame = pd.DataFrame(rows, columns=["scenario_name", "near_month_shock_usd_per_mmbtu",
                                        "far_month_shock_usd_per_mmbtu", "exit_cost_multiplier",
                                        "basis_for_numbers", "source"])
    if len(frame) != len(contract.SCENARIOS) or frame["scenario_name"].duplicated().any():
        raise ValueError("A scenario was dropped or doubled on the way into the stress table.")
    return frame
