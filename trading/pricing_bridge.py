"""
=====================================================================
pricing_bridge.py
PLAN SECTION: Risk / pricing integration, Task 2
WHAT THIS DOES: Reads the pricing components' published Waha prices and hands
               the trading system a spread forecast, an uncertainty scale, and a
               stress-scenario table built from the model's measured error.
READS:  pricing/waha_netback/runs/forecast/waha_netback.csv   (the forward fan)
        pricing/waha_netback/runs/forecast/backtest.csv       (the nowcast history)
        pricing/waha_netback/runs/forecast/metrics.json       (its own backtest error)
        pricing/waha_price/runs/forecast/waha_price.csv
        pricing/waha_price/data/ngz                           (Henry Hub monthly settles)
WRITES: Nothing. It is a reader; step03 writes the forecast tables.
KEY FORMULA: a stress shock is a MEASURED forecast error, not a scenario spread.
=====================================================================

TWO OBJECTS, NOT ONE. A scenario fan asks "how wide is my forecast". A stress set
asks "what if something I did NOT forecast happens". They are different objects
and this module keeps them apart:

* the nine published scenarios are the FORECAST and its ENVELOPE, and nothing else;
* the STRESS SET is built from the component's own MEASURED out-of-sample error.

An earlier version of this bridge used the scenario fan as the stress set. That
was wrong and measurably so: 5 of the 9 scenarios are exactly zero in every
month and the other 4 are one-sided negative, so a short calendar spread gained
in every one of them and the only surviving "stress" was the round-trip cost.
Measured at HEAD by swapping one function for the other: the worst stress loss
per spread unit collapses from **$7,592.61** to **$259.00**, which is the round
trip and nothing else, and the size the dollar limits alone would permit runs
from **40 units** to **1,172**.
Both figures are recomputed in `trading/tests/test_integration_note.py` rather
than typed here from an earlier tree. Stress scenarios are NOT an overlapping
part that the pricing side replaces: our pricing model does not produce them.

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

WHICH MONTHS CAN BE PRICED AT ALL. The forward fan covers the six months ahead of
the pricing run; the trading system's contracts are earlier, and the intersection
is **empty**. Matching a 2024 contract to the same calendar month of 2026 is a
label collision, not a forecast, so the bridge does not do it: it refuses to
substitute one year's number for another month. Instead the historical months come
from the component's own nowcast history (`compare.netback_history`, published as
`backtest.csv`), which genuinely overlaps four of the eight traded contracts.

THOSE HISTORICAL PRICES ARE **NOWCASTS**, NOT FORECASTS. Each one is priced from
that month's REALISED egress quantities and its REALISED Gulf Coast settle, with
only the residual spread refitted out of sample from strictly earlier months. So a
nowcast is optimistic relative to anything a forecaster could have had at the
decision date: it knows the month's own balance. The run's `issued_at` is also
after every decision date in this system, so `forecast_issued_after_decision` is
true throughout; `step03` counts and prints it.

WHY A SCENARIO-FAN `spread_rmse_usd_per_mmbtu` WOULD **UNDERSTATE** THE TRUE ERROR.
Where the forward fan supplies the forecast, the uncertainty is the dispersion of
the nine published scenarios around base -- the *envelope*, not a measured forecast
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

So a signal score built on it is **larger in magnitude than a score built on the
model's measured error would be**, and more candidates pass the score threshold
than deserve to. For the nowcast months there is no fan at all, so there the
uncertainty is the component's MEASURED adjacent-month spread error instead, which
is the right scale and is not narrow. Either way every `spread_forecast` carries
the component's own published backtest error beside the number it used
(`model_backtest_rmse_usd_per_mmbtu`, `n_backtest_months`), names which scale it
chose in `spread_rmse_basis`, and carries an `uncertainty_caveat`, so a reader of
signals.csv or of a recommendation card is never shown the narrow number alone.

PROVENANCE. These rows are neither SYNTHETIC nor a vendor print. They are a real
model's output, computed in this repo, over market inputs that may themselves be
synthetic. `forecast_source_label` is the only label used for them, and it says
exactly that.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
PRICING_DIR = REPO_ROOT / "pricing"
# APPENDED, not inserted. The stale duplicate `src` packages that used to sit at
# trading/src and trading/src_manual_backup are archived under trading/_archive/, so
# neither the repo root nor trading/ holds a package named `src` any more and the
# shadowing this guarded against cannot happen today. The append stays because it is
# still the correct order: prepending a directory to sys.path from inside a library
# can only change which module an importer already on the path resolves to, never
# usefully. test_settings.py::test_prepending_trading_to_sys_path_cannot_shadow_the_
# live_package fails if a stale copy becomes importable as `src` again.
if str(REPO_ROOT) not in sys.path:
    sys.path.append(str(REPO_ROOT))

from pricing import contract  # noqa: E402  (the pricing side is the authority on shape)


class PricingCoverageError(LookupError):
    """Raised when the pricing components publish no forecast for a delivery month."""


class StaleBacktestError(ValueError):
    """Raised when a published pricing artefact disagrees with the live component."""


# ---- Step 1: Name the live components; refuse anything else ----
# CONFLICT, resolved in favour of pricing: the trading system's WAH contract
# settles on "IFERC Waha monthly index minus matching NYMEX Henry Hub final
# settlement" -- a BASIS. So the basis component is the one a WAH forecast comes
# from, and the outright is carried only for the audit trail.
MODELS: dict[str, dict[str, str]] = {
    "waha_netback": {
        "forecast_csv": "waha_netback/runs/forecast/waha_netback.csv",
        "metrics_json": "waha_netback/runs/forecast/metrics.json",
        # The published output of compare.netback_history(compare.scoreable_months()):
        # one nowcast OUTRIGHT price and the realised monthly average per month.
        "backtest_csv": "waha_netback/runs/forecast/backtest.csv",
        "compare_module": "waha_netback/src/compare.py",
        "outright_component": "WahaNetback",
        "basis_component": "WahaNetbackBasis",
    },
    "waha_price": {
        "forecast_csv": "waha_price/runs/forecast/waha_price.csv",
        # This component publishes no backtest metrics or nowcast history of its own.
        "metrics_json": "",
        "backtest_csv": "",
        "compare_module": "",
        "outright_component": "WahaPrice",
        "basis_component": "WahaBasis",
    },
}

# Henry Hub monthly settles, so a nowcast OUTRIGHT can be turned into the BASIS the
# WAH contract settles on. `curves` is loaded by path, the same way compare.py loads
# it, so this module never imports a pricing component as a package.
HENRY_HUB_CURVE = "waha_price/data/ngz"
CURVES_MODULE = "waha_netback/src/curves.py"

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


def run_stamp(model: str = "waha_netback") -> tuple[str, str]:
    """Return the pricing run's issue date and input vintage, as published.
    Every artefact of one run shares them, including its nowcast history.
    """
    frame = _read_forecast_csv(model)
    issued_at = ",".join(sorted(frame["issued_at"].astype(str).unique()))
    vintage = ",".join(sorted(frame["source_vintage"].astype(str).unique()))
    return issued_at, vintage


def forecast_source_label(model: str = "waha_netback", kind: str = "") -> str:
    """Return the one provenance label used for every pricing-derived figure.
    A model's output is not a market observation and it is not synthetic data.
    """
    spec = _model_spec(model)
    issued_at, vintage = run_stamp(model)
    qualifier = f" {kind}," if kind else ""
    return (f"PRICING MODEL OUTPUT: {model} ({spec['basis_component']}),{qualifier} "
            f"issued {issued_at}, input vintage {vintage}; "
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
    # The frame declares its OWN provenance, so whatever writes it cannot stamp the
    # run's default over it. These rows are a model's output, not fabricated data.
    frame = wide.assign(issued_at=",".join(issued_at), source_vintage=",".join(vintage),
                        model=model, source=forecast_source_label(model, FORWARD_FAN))
    frame = frame[["delivery_month", "scenario", "basis_usd_per_mmbtu",
                   "outright_usd_per_mmbtu", "issued_at", "source_vintage", "model",
                   "source"]]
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


# ---- Step 2b: The component's nowcast history, and the error measured on it ----
def _load_pricing_module(relative_path: str, name: str):
    """Load one pricing source file by path, the way compare.py loads its own.
    A pricing component is never imported as a package, so nothing here can shadow it.
    """
    path = PRICING_DIR / relative_path
    if not path.exists():
        raise FileNotFoundError(f"The pricing module is missing: {path}")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def henry_hub_settles() -> pd.Series:
    """Return Henry Hub monthly settles in USD/MMBtu, indexed by period.
    The basis identity needs the same hub the pricing component subtracts.
    """
    if "hub" in _CACHE:
        return _CACHE["hub"]
    curves = _load_pricing_module(CURVES_MODULE, "bridge_pricing_curves")
    _CACHE["hub"] = curves.settles(PRICING_DIR / HENRY_HUB_CURVE)
    return _CACHE["hub"]


def _read_backtest_csv(model: str) -> pd.DataFrame:
    """Read the component's published nowcast history: month, predicted, realised."""
    spec = _model_spec(model)
    if not spec["backtest_csv"]:
        raise PricingCoverageError(f"{model} publishes no nowcast history.")
    path = PRICING_DIR / spec["backtest_csv"]
    if not path.exists():
        raise FileNotFoundError(f"The pricing component has not been backtested: {path}")
    frame = pd.read_csv(path, dtype={"month": str})
    for column in ("month", "predicted", "realised"):
        if column not in frame.columns:
            raise ValueError(f"{path} is missing the {column!r} column.")
    return frame


def load_pricing_nowcast(model: str = "waha_netback") -> pd.DataFrame:
    """Return the component's nowcast basis per historical month, USD/MMBtu.

    THESE ARE NOWCASTS, NOT FORECASTS. Each month's outright price is the LP dual
    priced from that month's REALISED egress quantities and its REALISED Gulf Coast
    settle; only the model's one fitted number, the residual route's spread, is
    re-estimated from strictly earlier months. A nowcast therefore knows its own
    month's balance, and is optimistic relative to anything a forecaster could have
    had at the decision date.

    This reads `backtest.csv`, which is the published output of
    `compare.netback_history(compare.scoreable_months())`. The live function is
    available as `nowcast_from_compare` and a test checks the two agree, because the
    live one re-solves 39 LPs and is far too slow to call from a pipeline run.
    """
    key = ("nowcast", model)
    if key in _CACHE:
        return _CACHE[key]
    frame = _read_backtest_csv(model)
    hub = henry_hub_settles()
    periods = pd.PeriodIndex([pd.Period(month, freq="M") for month in frame["month"]])
    hub_values = pd.Series(hub).reindex(periods).to_numpy(dtype=float)
    issued_at, vintage = run_stamp(model)
    # The basis identity: basis = outright - Henry Hub for the same delivery month.
    # The measured error is the same number on either side, because both the nowcast
    # and the realised price have the SAME hub subtracted from them.
    nowcast = frame.assign(
        delivery_month=frame["month"].astype(str),
        outright_usd_per_mmbtu=frame["predicted"].astype(float),
        henry_hub_usd_per_mmbtu=hub_values,
        basis_usd_per_mmbtu=frame["predicted"].astype(float) - hub_values,
        realised_outright_usd_per_mmbtu=frame["realised"].astype(float),
        realised_basis_usd_per_mmbtu=frame["realised"].astype(float) - hub_values,
        issued_at=issued_at, source_vintage=vintage, model=model, kind=NOWCAST,
        # Declares its own provenance: the outright is a real model's nowcast and the
        # Henry Hub column holds REAL settlement prices. Neither is synthetic.
        source=forecast_source_label(model, NOWCAST))
    nowcast = nowcast.drop(columns=["month", "predicted", "realised"])
    nowcast = nowcast.dropna(subset=["henry_hub_usd_per_mmbtu"])
    if nowcast.empty:
        raise PricingCoverageError(
            f"No Henry Hub monthly settle overlaps {model}'s nowcast history, so no "
            "basis can be formed without approximating the hub.")
    nowcast = nowcast.sort_values("delivery_month").reset_index(drop=True)
    _CACHE[key] = nowcast
    return nowcast


def nowcast_from_compare(months, model: str = "waha_netback") -> pd.DataFrame:
    """Call the component's LIVE netback_history for the named months.
    Slow: it refits the residual spread and re-solves an LP for every month.
    """
    spec = _model_spec(model)
    if not spec["compare_module"]:
        raise PricingCoverageError(f"{model} publishes no comparison module.")
    compare = _load_pricing_module(spec["compare_module"], "bridge_pricing_compare")
    return compare.netback_history([str(month) for month in months])


def published_nowcast_history(model: str = "waha_netback") -> pd.DataFrame:
    """Return the published nowcast history exactly as the artefact holds it.
    Columns month, predicted, realised; the raw thing the guard below checks.
    """
    return _read_backtest_csv(model)


def live_nowcast_history(model: str = "waha_netback") -> pd.DataFrame:
    """Recompute the whole nowcast history from the LIVE pricing component.
    Every scoreable month, predicted AND realised, so a stale artefact cannot hide.
    """
    key = ("live_nowcast", model)
    if key in _CACHE:
        return _CACHE[key]
    spec = _model_spec(model)
    if not spec["compare_module"]:
        raise PricingCoverageError(f"{model} publishes no comparison module.")
    compare = _load_pricing_module(spec["compare_module"], "bridge_pricing_compare")
    months = compare.scoreable_months()
    scored = compare.netback_history(months)
    # The realised side is the component's own headline target, read the same way it
    # reads it. Checking only `predicted` let a wrong `realised` value through.
    realised = compare.targets(list(scored["month"]))[compare.targets(
        list(scored["month"])).attrs["headline"]]
    frame = pd.DataFrame({
        "month": [str(month) for month in scored["month"]],
        "predicted": scored["predicted"].astype(float).to_numpy(),
        "realised": pd.Series(realised).to_numpy(dtype=float)})
    _CACHE[key] = frame
    return frame


def verify_published_nowcast(model: str = "waha_netback",
                             published: pd.DataFrame | None = None,
                             tolerance: float = 1e-6) -> dict:
    """Check the published nowcast history against the live component, or refuse.

    The bridge reads `backtest.csv` because recomputing costs a residual-spread refit
    and an LP solve per month. That is only safe if the artefact is known to match,
    so this compares EVERY month the component can score and BOTH columns, and
    refuses a month set that does not match rather than silently checking an overlap.
    A truncated file, a stale `realised` value, or a changed prediction in any month
    all fail here.
    """
    live = live_nowcast_history(model).set_index("month").sort_index()
    if published is None:
        published = published_nowcast_history(model)
    candidate = published.copy()
    candidate["month"] = candidate["month"].astype(str)
    candidate = candidate.set_index("month").sort_index()
    missing = sorted(set(live.index) - set(candidate.index))
    extra = sorted(set(candidate.index) - set(live.index))
    if missing or extra:
        raise StaleBacktestError(
            f"{model}'s published nowcast history does not cover the same months as "
            f"the live component. Missing: {missing}. Unexpected: {extra}. Re-run the "
            "component to refresh its backtest artefact.")
    columns = ("predicted", "realised")
    differences = {}
    for column in columns:
        if column not in candidate.columns:
            raise StaleBacktestError(f"The published history has no {column!r} column.")
        difference = (candidate[column].astype(float) - live[column].astype(float)).abs()
        differences[column] = float(difference.max())
        if differences[column] > tolerance:
            worst = difference.idxmax()
            raise StaleBacktestError(
                f"{model}'s published {column!r} disagrees with the live component by "
                f"{differences[column]:.6g} at {worst} (tolerance {tolerance:g}). The "
                "backtest artefact is stale; re-run the component.")
    return {"model": model, "columns_compared": columns,
            "n_months_published": int(len(candidate)),
            "n_months_compared": int(len(live)),
            "max_predicted_difference": differences["predicted"],
            "max_realised_difference": differences["realised"]}


def measured_error_stats(model: str = "waha_netback") -> dict:
    """Return the component's MEASURED out-of-sample error, level and spread.

    Everything here is derived from the published nowcast history, never typed. The
    level figures reproduce `metrics.json` exactly. The spread figures are the ones a
    calendar spread actually runs: the error on an ADJACENT-MONTH DIFFERENCE, which
    is what a near-minus-far position is exposed to. They are not much smaller than
    the level figures, because successive monthly errors are only weakly correlated,
    so a spread does NOT cancel most of this model's error.
    """
    key = ("error", model)
    if key in _CACHE:
        return _CACHE[key]
    frame = _read_backtest_csv(model)
    periods = pd.PeriodIndex([pd.Period(month, freq="M") for month in frame["month"]])
    errors = pd.Series((frame["predicted"] - frame["realised"]).to_numpy(dtype=float),
                       index=periods).sort_index()
    # Adjacent months only: a gap in the history is not a one-month difference.
    month_numbers = errors.index.astype("int64")
    is_adjacent = pd.Series(month_numbers, index=errors.index).diff() == 1
    differences = (errors - errors.shift(1))[is_adjacent]
    stats = {
        "model": model, "n_months": int(len(errors)),
        "level_mae_usd_per_mmbtu": float(errors.abs().mean()),
        "level_rmse_usd_per_mmbtu": float(np.sqrt((errors ** 2).mean())),
        "level_max_abs_usd_per_mmbtu": float(errors.abs().max()),
        "n_adjacent_pairs": int(len(differences)),
        "spread_rmse_usd_per_mmbtu": float(np.sqrt((differences ** 2).mean())),
        "spread_max_abs_usd_per_mmbtu": float(differences.abs().max()),
        "first_month": str(errors.index[0]), "last_month": str(errors.index[-1]),
        "evidence": f"pricing/{_model_spec(model)['backtest_csv']}",
        # Measured from the component's published history, so it declares itself.
        "source": forecast_source_label(model, "measured out-of-sample error"),
    }
    _CACHE[key] = stats
    return stats


# ---- Step 3: Map a traded delivery month onto a published one ----
FORWARD_FAN = "forward_fan"
NOWCAST = "nowcast"


def nowcast_periods(model: str = "waha_netback") -> tuple[str, ...]:
    """Return the historical months the component nowcasts, sorted."""
    try:
        return tuple(sorted(load_pricing_nowcast(model)["delivery_month"].unique()))
    except (PricingCoverageError, FileNotFoundError):
        return ()


def resolve_delivery_month(delivery_month: str,
                           model: str = "waha_netback") -> tuple[str, str, str]:
    """Return the EXACT published month for a traded delivery month, and its kind.

    NO SUBSTITUTION ACROSS YEARS. An earlier version matched a 2024 contract to the
    same calendar month of 2026 because the forward fan is the only thing published
    ahead. That is a label collision, not a forecast, and it is gone. A month is
    resolved only to ITSELF, in one of two places: the forward fan, or the
    component's nowcast history. A month in neither gets no forecast at all and the
    caller records the gap.
    """
    requested = str(delivery_month)
    forward = pricing_periods(model)
    if requested in forward:
        return requested, f"exact published forward month in {model}'s fan", FORWARD_FAN
    history = nowcast_periods(model)
    if requested in history:
        return requested, (f"exact month in {model}'s nowcast history, priced from that "
                           "month's realised quantities and realised Gulf Coast settle"), NOWCAST
    raise PricingCoverageError(
        f"{model} prices no month {requested}. Its forward fan covers "
        f"{list(forward)} and its nowcast history covers "
        f"{history[0] if history else 'nothing'}..{history[-1] if history else ''}. "
        "No other year's number is substituted for it.")


def has_coverage(delivery_month: str, model: str = "waha_netback") -> bool:
    """Return whether a traded delivery month can be priced at all."""
    try:
        resolve_delivery_month(delivery_month, model)
    except PricingCoverageError:
        return False
    return True


def basis_level(delivery_month: str, model: str = "waha_netback") -> tuple[float, str, str]:
    """Return the published base basis for one month, USD/MMBtu, and its provenance.
    The forward fan's base scenario, or the nowcast for a historical month.
    """
    period, match, kind = resolve_delivery_month(delivery_month, model)
    if kind == FORWARD_FAN:
        frame = load_pricing_forecast(model)
        rows = frame[(frame["delivery_month"] == period) & (frame["scenario"] == "base")]
    else:
        frame = load_pricing_nowcast(model)
        rows = frame[frame["delivery_month"] == period]
    if len(rows) != 1:
        raise PricingCoverageError(
            f"{model} published {len(rows)} rows for {period}; exactly one is required.")
    return float(rows.iloc[0]["basis_usd_per_mmbtu"]), match, kind


def _scenario_levels(delivery_month: str, model: str) -> pd.Series:
    """Return the basis level in USD/MMBtu for one FORWARD month, by scenario.
    A nowcast month has no scenario fan; asking for one raises rather than inventing it.
    """
    period, _, kind = resolve_delivery_month(delivery_month, model)
    if kind != FORWARD_FAN:
        raise PricingCoverageError(
            f"{model} publishes no scenario fan for {period}: it is a nowcast of a "
            "realised month, which has one value and no scenarios.")
    frame = load_pricing_forecast(model)
    rows = frame.loc[frame["delivery_month"] == period]
    return rows.set_index("scenario")["basis_usd_per_mmbtu"].reindex(list(contract.SCENARIOS))


# ---- Step 4: The spread forecast and its nine-scenario envelope ----
def _envelope_rmse(front: str, back: str, model: str) -> tuple[float, str, int]:
    """Return the nine-scenario spread envelope for two FORWARD months, USD/MMBtu.
    base contributes a zero deviation, by construction, so the arithmetic is provable.
    """
    near_levels = _scenario_levels(front, model)
    far_levels = _scenario_levels(back, model)
    if near_levels.isna().any() or far_levels.isna().any():
        raise PricingCoverageError(f"{model} left a scenario blank for {front} or {back}.")
    # Calendar spread by scenario = earlier month's basis - later month's basis.
    spreads = near_levels - far_levels
    deviations = (spreads - float(spreads.loc["base"])).to_numpy(dtype=float)
    return (float(np.sqrt(np.mean(deviations ** 2))),
            f"{len(contract.SCENARIOS)}-scenario envelope around base",
            len(contract.SCENARIOS))


def spread_forecast(front: str, back: str, model: str = "waha_netback") -> dict:
    """Return the published calendar-spread forecast and its uncertainty, USD/MMBtu.
    The spread is earlier-minus-later, matching the trading system's convention.

    The uncertainty scale depends on where the two months came from. Two FORWARD
    months have a published nine-scenario fan, so the envelope is used, and it
    understates the truth. Two NOWCAST months have no fan at all, so the measured
    adjacent-month spread error is used instead, which is the right scale. Mixing a
    forward month with a nowcast month is refused: that is a spread between two
    different kinds of estimate.
    """
    near_level, near_match, near_kind = basis_level(front, model)
    far_level, far_match, far_kind = basis_level(back, model)
    if near_kind != far_kind:
        raise PricingCoverageError(
            f"{model} prices {front} as a {near_kind} and {back} as a {far_kind}. A "
            "spread between a forward scenario and a nowcast of a realised month is "
            "not a forecast of anything.")
    # Calendar spread = earlier month's basis - later month's basis.
    base_spread = near_level - far_level
    measured = measured_error_stats(model) if _model_spec(model)["backtest_csv"] else {}
    if near_kind == FORWARD_FAN:
        spread_rmse, rmse_basis, n_scenarios = _envelope_rmse(front, back, model)
        caveat = (
            f"spread_rmse_usd_per_mmbtu {spread_rmse:.4f} is the dispersion of {model}'s "
            f"{len(contract.SCENARIOS)} published scenarios around base, NOT a measured "
            "forecast error. The band carries input uncertainty and no part of the "
            "model's own mean error, so it UNDERSTATES the true error and the signal "
            "score built on it is too large in magnitude.")
    else:
        if not measured:
            raise PricingCoverageError(f"{model} publishes no measured error for a nowcast.")
        spread_rmse = measured["spread_rmse_usd_per_mmbtu"]
        n_scenarios = measured["n_adjacent_pairs"]
        rmse_basis = (f"measured out-of-sample adjacent-month spread error over "
                      f"{n_scenarios} pairs ({measured['first_month']}..{measured['last_month']})")
        caveat = (
            f"spread_rmse_usd_per_mmbtu {spread_rmse:.4f} is {model}'s MEASURED "
            f"out-of-sample error on an adjacent-month difference over "
            f"{n_scenarios} pairs. These two months are NOWCASTS, priced from their own "
            "realised quantities and realised Gulf Coast settle, so the level is "
            "optimistic relative to anything available at the decision date.")
    backtest_rmse = float(measured.get("level_rmse_usd_per_mmbtu", np.nan))
    backtest_mae = float(measured.get("level_mae_usd_per_mmbtu", np.nan))
    backtest_months = int(measured.get("n_months", 0))
    if np.isfinite(backtest_rmse):
        caveat += (f" The component's own published out-of-sample LEVEL error over "
                   f"{backtest_months} months is RMSE {backtest_rmse:.4f} / MAE "
                   f"{backtest_mae:.4f} USD/MMBtu ({measured['evidence']}).")
    else:
        caveat += f" {model} publishes no backtest, so its true error is unknown."
    issued_at, vintage = run_stamp(model)
    return {
        "pricing_model": model, "pricing_kind": near_kind,
        "near_delivery_month": str(front), "far_delivery_month": str(back),
        "near_pricing_period": str(front), "far_pricing_period": str(back),
        "near_period_match": near_match, "far_period_match": far_match,
        "near_forecast_usd_per_mmbtu": near_level,
        "far_forecast_usd_per_mmbtu": far_level,
        "forecast_spread_usd_per_mmbtu": base_spread,
        "spread_rmse_usd_per_mmbtu": spread_rmse,
        "spread_rmse_basis": rmse_basis,
        "n_scenarios": n_scenarios,
        "model_backtest_rmse_usd_per_mmbtu": backtest_rmse,
        "model_backtest_mae_usd_per_mmbtu": backtest_mae,
        "n_backtest_months": backtest_months,
        "uncertainty_caveat": caveat,
        "pricing_issued_at": issued_at, "pricing_source_vintage": vintage,
        "forecast_source": forecast_source_label(model, near_kind),
    }


# ---- Step 5: The stress table, in the schema the risk model already validates ----
def stress_scenarios_from_pricing(front: str, back: str,
                                  model: str = "waha_netback") -> pd.DataFrame:
    """Return nine stress rows in stress_scenarios.csv's exact schema, USD/MMBtu.
    A shock is the scenario's published level minus base, so base is a zero shock.

    The shocks are per MMBtu, NOT per contract. Multiplying by the 2,500 MMBtu
    contract size here would look plausible and be wrong by the contract size;
    the risk model applies the multiplier itself.

    DO NOT USE THIS AS THE BOOK'S STRESS SET. It is the forecast FAN expressed as
    shocks, which is a different object from a stress set, and it is a bad stress set
    on measurement: 5 of the 9 scenarios are exactly zero in every published month
    and the other 4 are one-sided negative, so a short calendar spread gains in all
    of them. `stress_scenarios_from_measured_error` is what the risk model reads.
    This function stays because it documents the fan and because the join it performs
    -- nine in, nine out, none dropped or doubled -- is worth keeping under test.
    """
    near_levels = _scenario_levels(front, model)
    far_levels = _scenario_levels(back, model)
    if near_levels.isna().any() or far_levels.isna().any():
        raise PricingCoverageError(f"{model} left a scenario blank for {front} or {back}.")
    near_period, _, _ = resolve_delivery_month(front, model)
    far_period, _, _ = resolve_delivery_month(back, model)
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


# ---- Step 6: The stress set the risk model actually reads ----
STRESS_SCHEMA = ("scenario_name", "near_month_shock_usd_per_mmbtu",
                 "far_month_shock_usd_per_mmbtu", "exit_cost_multiplier",
                 "basis_for_numbers", "source")

#: A liquidation that costs three times the assumed round trip. ASSUMPTION, and the
#: only row here that is not measured: the pricing components publish nothing about
#: liquidation cost, so there is no measurement to read. Carried over from the
#: replaced table because losing the dimension entirely was worse than keeping an
#: assumption that is labelled one. Replaced by the desk's own fills in a stressed
#: tape, measured against the arrival mid.
DIFFICULT_LIQUIDATION_EXIT_MULTIPLE = 3.0


def stress_scenarios_from_measured_error(model: str = "waha_netback") -> pd.DataFrame:
    """Return an adverse, two-sided stress set in stress_scenarios.csv's exact schema.

    A stress set asks "what if something I did NOT forecast happens", so it is built
    from how wrong this model has actually BEEN, not from how wide its fan is. Every
    magnitude is derived from the component's published nowcast history at run time;
    none is typed.

    Two statistics, both measured:
      * the LEVEL error, one month at a time -- used for the single-leg rows and for
        the parallel shock, because a leg can move on its own;
      * the ADJACENT-MONTH SPREAD error -- used for the rows that move the legs
        oppositely, because that is the error a near-minus-far position runs. It is
        barely smaller than the level error, since successive monthly errors are only
        weakly correlated, so the spread cancels very little of this model's error.

    The shocks are per MMBtu, NOT per contract. Multiplying by the 2,500 MMBtu
    contract size here would look plausible and be wrong by the contract size; the
    risk model applies the multiplier itself.

    The legs move both together and oppositely on purpose. A parallel shock cancels
    the price component of a spread and leaves the liquidation cost, which is the
    only thing that can still hurt a perfectly hedged pair; opposite moves are where
    a calendar spread actually loses money.
    """
    stats = measured_error_stats(model)
    level_rmse = stats["level_rmse_usd_per_mmbtu"]
    level_max = stats["level_max_abs_usd_per_mmbtu"]
    # Half the spread shock on each leg, so the legs stay at plausible magnitudes and
    # the near-minus-far shock is exactly the measured spread error.
    spread_rmse_half = stats["spread_rmse_usd_per_mmbtu"] / 2
    spread_max_half = stats["spread_max_abs_usd_per_mmbtu"] / 2
    evidence = (f"{stats['evidence']}, {stats['n_months']} months "
                f"{stats['first_month']}..{stats['last_month']}")
    level_note = f"measured out-of-sample LEVEL error ({evidence})"
    spread_note = (f"measured out-of-sample ADJACENT-MONTH SPREAD error over "
                   f"{stats['n_adjacent_pairs']} pairs ({evidence})")
    specifications = [
        ("base", 0.0, 0.0, 1.0,
         f"zero shock; the arithmetic reference and the cost-only loss. Every other "
         f"row in this table is a measured statistic from {evidence}"),
        ("near_month_weaker_1rmse", -level_rmse, 0.0, 1.0,
         f"near leg down 1 RMSE {level_rmse:.4f}, far leg unchanged; {level_note}"),
        ("near_month_stronger_1rmse", +level_rmse, 0.0, 1.0,
         f"near leg up 1 RMSE {level_rmse:.4f}, far leg unchanged; {level_note}"),
        ("far_month_weaker_1rmse", 0.0, -level_rmse, 1.0,
         f"far leg down 1 RMSE {level_rmse:.4f}, near leg unchanged; {level_note}"),
        ("far_month_stronger_1rmse", 0.0, +level_rmse, 1.0,
         f"far leg up 1 RMSE {level_rmse:.4f}, near leg unchanged; {level_note}"),
        # The parallel rows carry the liquidation multiple because they are the pure
        # cost case: a parallel move cancels the price component of a spread exactly,
        # so what is left is the exit, and the exit is the thing being stressed.
        ("parallel_weaker_max_error", -level_max, -level_max,
         DIFFICULT_LIQUIDATION_EXIT_MULTIPLE,
         f"both legs down 1 max error {level_max:.4f} together, exited at "
         f"{DIFFICULT_LIQUIDATION_EXIT_MULTIPLE:g}x the assumed round-trip cost; price "
         f"cancels on a spread so the whole loss is the exit. Price move from "
         f"{level_note}. The multiple is an ASSUMPTION, not measured: the pricing "
         f"components publish nothing about liquidation cost"),
        ("parallel_stronger_max_error", +level_max, +level_max,
         DIFFICULT_LIQUIDATION_EXIT_MULTIPLE,
         f"both legs up 1 max error {level_max:.4f} together, exited at "
         f"{DIFFICULT_LIQUIDATION_EXIT_MULTIPLE:g}x the assumed round-trip cost; "
         f"price move from {level_note}. The multiple is an ASSUMPTION, not measured"),
        ("spread_widens_1rmse", +spread_rmse_half, -spread_rmse_half, 1.0,
         f"legs opposite, near minus far up 1 spread RMSE "
         f"{stats['spread_rmse_usd_per_mmbtu']:.4f}; {spread_note}"),
        ("spread_narrows_1rmse", -spread_rmse_half, +spread_rmse_half, 1.0,
         f"legs opposite, near minus far down 1 spread RMSE "
         f"{stats['spread_rmse_usd_per_mmbtu']:.4f}; {spread_note}"),
        ("spread_widens_max_error", +spread_max_half, -spread_max_half, 1.0,
         f"legs opposite, near minus far up the worst observed spread error "
         f"{stats['spread_max_abs_usd_per_mmbtu']:.4f}; {spread_note}"),
        ("spread_narrows_max_error", -spread_max_half, +spread_max_half, 1.0,
         f"legs opposite, near minus far down the worst observed spread error "
         f"{stats['spread_max_abs_usd_per_mmbtu']:.4f}; {spread_note}"),
        # MIRRORED, both ways. A single narrowing row was INERT: every candidate in
        # this book is short the spread, a narrowing move is a gain on a short, so
        # the only 3.0x row in the set never produced a loss for any of the 46
        # candidates and the stress it was restored to impose did nothing. A stress
        # set may not let a direction escape a dimension.
        ("difficult_liquidation_narrowing", -spread_rmse_half, +spread_rmse_half,
         DIFFICULT_LIQUIDATION_EXIT_MULTIPLE,
         f"near minus far DOWN 1 spread RMSE {stats['spread_rmse_usd_per_mmbtu']:.4f}, "
         f"exited at {DIFFICULT_LIQUIDATION_EXIT_MULTIPLE:g}x the assumed round-trip "
         f"cost; this is the adverse case for a LONG spread. The multiple is an "
         f"ASSUMPTION, not measured: the pricing components publish nothing about "
         f"liquidation cost. Price move from {spread_note}"),
        ("difficult_liquidation_widening", +spread_rmse_half, -spread_rmse_half,
         DIFFICULT_LIQUIDATION_EXIT_MULTIPLE,
         f"near minus far UP 1 spread RMSE {stats['spread_rmse_usd_per_mmbtu']:.4f}, "
         f"exited at {DIFFICULT_LIQUIDATION_EXIT_MULTIPLE:g}x the assumed round-trip "
         f"cost; this is the adverse case for a SHORT spread, which is what every "
         f"candidate in this book is. The multiple is an ASSUMPTION, not measured. "
         f"Price move from {spread_note}"),
    ]
    label = forecast_source_label(model)
    rows = []
    for name, near_shock, far_shock, exit_multiplier, note in specifications:
        rows.append({"scenario_name": name,
                     "near_month_shock_usd_per_mmbtu": float(near_shock),
                     "far_month_shock_usd_per_mmbtu": float(far_shock),
                     "exit_cost_multiplier": float(exit_multiplier),
                     "basis_for_numbers": note, "source": label})
    frame = pd.DataFrame(rows, columns=list(STRESS_SCHEMA))
    if frame["scenario_name"].duplicated().any():
        raise ValueError("A stress scenario name is duplicated.")
    shocks = frame[["near_month_shock_usd_per_mmbtu", "far_month_shock_usd_per_mmbtu"]]
    spread_shocks = shocks.iloc[:, 0] - shocks.iloc[:, 1]
    if spread_shocks.max() <= 0 or spread_shocks.min() >= 0:
        raise ValueError("The stress set is one-sided; a spread must be stressed both ways.")
    if frame["exit_cost_multiplier"].max() <= 1.0:
        raise ValueError("The stress set lost its liquidation-cost dimension.")
    # No direction may escape the liquidation dimension. A single narrowing row at
    # 3.0x was inert for a short book, which is the whole book.
    stressed = frame.loc[frame["exit_cost_multiplier"] > 1.0]
    stressed_spread = (stressed["near_month_shock_usd_per_mmbtu"]
                       - stressed["far_month_shock_usd_per_mmbtu"])
    if stressed_spread.max() <= 0 or stressed_spread.min() >= 0:
        raise ValueError(
            "The liquidation-cost rows are one-sided, so they are inert for one "
            "trade direction. Mirror them.")
    return frame


def worst_stress_loss_per_unit_usd(multiplier_mmbtu: float,
                                   round_trip_cost_usd_per_mmbtu: float,
                                   model: str = "waha_netback") -> float:
    """Return the worst loss ONE spread unit takes over the measured stress set, USD.

    WHY THIS LIVES HERE. This is the number the risk model divides the desk's loss
    budget by to get the size it permits, and the number a full-size position's own
    stress loss is measured with. It is a MEASUREMENT of this pricing component's
    error, so `step00_settings` reads it from the component through this module
    rather than typing a figure that would drift the moment the pricing run
    changes. The loss budgets themselves are NOT measured: they are stated shares
    of `CAPITAL_USD`, because a budget derived from the traded size cannot refuse a
    trade. See THE LOSS BUDGETS ARE A RISK APPETITE in trading/INTEGRATION.md.

    Both trade directions are tried, because a stress row that is adverse for a
    short is a gain for a long and the budget must cover either.

    THE ARITHMETIC IS THE RISK MODEL'S, WRITTEN TWICE ON PURPOSE. It is
    `step01_helpers.stress_loss_per_unit_usd`: the price loss is the contract size
    times the near-minus-far shock, and the exit is charged at that scenario's own
    cost multiple. Importing the trading package here would make a cycle
    (settings -> bridge -> helpers -> settings), so the aggregate is computed from
    the frame instead and
    `trading/tests/test_settings.py::test_the_per_unit_stress_loss_in_settings_is_the_one_risk_measures`
    pins this result to the production formula over the live table, in both
    directions. The two cannot drift apart without that test failing.
    """
    if not np.isfinite(multiplier_mmbtu) or multiplier_mmbtu <= 0:
        raise ValueError("A spread unit needs a positive finite MMBtu multiplier.")
    if not np.isfinite(round_trip_cost_usd_per_mmbtu) or round_trip_cost_usd_per_mmbtu < 0:
        raise ValueError("A round-trip cost must be finite and nonnegative.")
    frame = stress_scenarios_from_measured_error(model)
    # The adverse direction for each row, whichever it is: |near - far|.
    spread_shock = (frame["near_month_shock_usd_per_mmbtu"]
                    - frame["far_month_shock_usd_per_mmbtu"]).abs()
    price_loss_usd = multiplier_mmbtu * spread_shock
    exit_cost_usd = multiplier_mmbtu * (round_trip_cost_usd_per_mmbtu
                                        * frame["exit_cost_multiplier"])
    return float((price_loss_usd + exit_cost_usd).max())
