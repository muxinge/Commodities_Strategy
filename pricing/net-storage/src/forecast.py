"""End-to-end net storage forecast.

    python src/forecast.py runs/history/facility_history.csv runs/forecast

history + New Mexico -> nowcast the unobserved months -> asset parameters
-> Bloomberg curve -> PCA factors -> rolling intrinsic -> S_net scenarios.

Writes the handoff file the pricing model consumes, in the same long format as
the Permian demand component, plus the benchmark for comparison.
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

# `contract.py` lives in pricing/, two levels up from this file (src ->
# net-storage -> pricing). Mirrors the bootstrap in pricing/tests/conftest.py.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from contract import CORE_COLUMNS, periods as contract_periods, write_forecast  # noqa: E402

import charts
from benchmarks import PERMIAN_TX, aggregate_inventory
from curve import load_curve, waha_curve
from eia import parse_state_series
from nowcast import fit_nowcast, parse_weekly_regional, regional_monthly_change
from ratchets import estimate_ratchets, observed_rate_caps
from rolling import PATHS, SEED, rolling_intrinsic, scenario_table
from simulate import fit_factors, simulate_paths
from solve import Asset, solve_schedule

FIXTURES = Path(__file__).parent.parent / "tests" / "fixtures"
DATA = Path(__file__).parent.parent / "data"


def build(history, as_of, paths=PATHS, seed=SEED, data_dir=DATA):
    """Everything from raw inputs to the scenario table."""
    new_mexico = parse_state_series((FIXTURES / "eia-new-mexico.html").read_text())
    inventory = aggregate_inventory(history, PERMIAN_TX, extra=new_mexico)

    weekly = parse_weekly_regional(FIXTURES / "eia-weekly-regional.xls")
    nowcast = fit_nowcast(inventory, regional_monthly_change(weekly, "mountain"))

    tidy = load_curve(data_dir)
    curve = waha_curve(tidy, tidy.as_of.max()).waha
    first_month = curve.index[0]

    # Carry the last observation forward to the month before the strip starts.
    gap = nowcast.estimate(last_observed=inventory.index.max(), through=first_month - 1)
    inv_start = float(inventory.iloc[-1] + gap.sum())

    caps = observed_rate_caps(inventory)
    ratchets = estimate_ratchets(
        inventory,
        peak_inject_bcf_d=caps["inject"],
        peak_withdraw_bcf_d=caps["withdraw"],
    )
    asset = Asset(
        inv_start=inv_start,
        inv_min=float(inventory.min()),
        inv_max=float(inventory.max()),
        inv_target=float(inventory.min()),
        peak_inject_bcf_d=caps["inject"],
        peak_withdraw_bcf_d=caps["withdraw"],
    )
    factors = fit_factors(tidy, n_factors=3)
    deterministic = solve_schedule(curve, asset, ratchets=ratchets)
    scenarios, levels = rolling_intrinsic(
        curve, asset, factors, ratchets, paths=paths, seed=seed
    )
    return dict(
        inventory=inventory, nowcast=nowcast, gap=gap, curve=curve, asset=asset,
        factors=factors, ratchets=ratchets, caps=caps,
        deterministic=deterministic, scenarios=scenarios, levels=levels,
        as_of=as_of, tidy=tidy,
    )


def _long_format(table, as_of, curve_date):
    """One row per month per scenario label, like permian_demand_forecast."""
    rows = []
    for month, record in table.iterrows():
        for label, value in record.items():
            rows.append(
                dict(
                    component="NetStorage",
                    month=str(month),
                    scenario=label,
                    value=round(float(value), 4),
                    unit="Bcf",
                    sign_convention="positive = net injection (storage as demand)",
                    method="rolling_intrinsic",
                    issued=str(as_of.date()),
                    curve_as_of=str(pd.Timestamp(curve_date).date()),
                )
            )
    return pd.DataFrame(rows)


def _month_key(period: str) -> int:
    """Sortable key for a "YYYY-MM"[-DD] period string: months since year 0."""
    year, month = int(period[:4]), int(period[5:7])
    return year * 12 + month


def to_contract(native: pd.DataFrame, today) -> pd.DataFrame:
    """Reshape the native long-format forecast (one row per month per
    mean/worst/best/p05/p25/p50/p75/p95 scenario, value in Bcf/month) onto
    the shared nine-scenario contract, for the balance-of-month + 6-month +
    14-day horizon as of `today`.

    Bcf/month is converted to Bcf/d by dividing by the days in that delivery
    month. p50 maps onto `base`; the real p05/p25/p75/p95 quantiles are
    preferred, with `worst`/`best` used only as a fallback when a quantile
    is absent. Net storage has no weather or production scenario, so
    warm/cold/high_production/low_production repeat `base` and say so in
    `method`. Where the native forecast has no row for a required period,
    the nearest available native month is used instead and that fill is
    recorded in `method` -- nothing is invented silently.
    """
    native = native.copy()
    native["period"] = native["month"].apply(lambda m: pd.Period(m, freq="M").strftime("%Y-%m"))

    issued_at = str(native["issued"].iloc[0]) if "issued" in native.columns and len(native) else today.isoformat()
    source_vintage = (
        str(native["curve_as_of"].iloc[0]) if "curve_as_of" in native.columns and len(native) else today.isoformat()
    )

    per_period = {}
    for period in sorted(native["period"].unique(), key=_month_key):
        by_scenario = native[native.period == period].set_index("scenario")["value"]
        days = pd.Period(period, freq="M").days_in_month
        values = {}
        if "p50" not in by_scenario.index:
            raise ValueError(f"to_contract: native forecast for {period!r} has no p50 scenario")
        values["base"] = float(by_scenario["p50"]) / days
        for quantile, fallback in (("p05", "worst"), ("p25", None), ("p75", None), ("p95", "best")):
            if quantile in by_scenario.index:
                values[quantile] = float(by_scenario[quantile]) / days
            elif fallback is not None and fallback in by_scenario.index:
                values[quantile] = float(by_scenario[fallback]) / days
        per_period[period] = values

    available = sorted(per_period, key=_month_key)
    if not available:
        raise ValueError("to_contract: native storage forecast has no rows")

    horizon = contract_periods(today)
    month_rows = horizon[horizon.period_type.isin(("bom", "month"))]
    day_rows = horizon[horizon.period_type == "day"]

    rows = []
    monthly_scenarios = {}
    for _, hrow in month_rows.iterrows():
        period = hrow.period
        if period in per_period:
            src = per_period[period]
            fill_note = ""
        else:
            nearest = min(available, key=lambda p: abs(_month_key(p) - _month_key(period)))
            src = per_period[nearest]
            fill_note = (
                f"; filled from nearest available native month {nearest} "
                f"(no native forecast for {period})"
            )

        base = src["base"]
        scenarios = {
            "base": (base, "p50 quantile, Bcf/month / days-in-month" + fill_note),
            "p05": (src.get("p05", base), "p05 quantile (or worst-case fallback)" + fill_note),
            "p25": (src.get("p25", base), "p25 quantile" + fill_note),
            "p75": (src.get("p75", base), "p75 quantile" + fill_note),
            "p95": (src.get("p95", base), "p95 quantile (or best-case fallback)" + fill_note),
            "warm": (base, "net storage has no weather scenario; repeats base" + fill_note),
            "cold": (base, "net storage has no weather scenario; repeats base" + fill_note),
            "high_production": (base, "net storage has no production scenario; repeats base" + fill_note),
            "low_production": (base, "net storage has no production scenario; repeats base" + fill_note),
        }
        monthly_scenarios[period] = scenarios
        for scenario, (value, method) in scenarios.items():
            rows.append(dict(
                component="NetStorage", period=period, period_type=hrow.period_type,
                scenario=scenario, value=round(float(value), 6), node="permian",
                issued_at=issued_at, source_vintage=source_vintage, method=method,
            ))

    for _, hrow in day_rows.iterrows():
        owning_month = hrow.period[:7]
        for scenario, (value, method) in monthly_scenarios[owning_month].items():
            rows.append(dict(
                component="NetStorage", period=hrow.period, period_type="day",
                scenario=scenario, value=round(float(value), 6), node="permian",
                issued_at=issued_at, source_vintage=source_vintage,
                method=method + f"; repeats owning month {owning_month} (no daily resolution)",
            ))

    return pd.DataFrame(rows, columns=list(CORE_COLUMNS))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--paths", type=int, default=PATHS)
    args = parser.parse_args()

    as_of = pd.Timestamp.now(tz="UTC")
    history = pd.read_csv(args.history)
    built = build(history, as_of, paths=args.paths)
    args.output.mkdir(parents=True, exist_ok=True)

    table = scenario_table(built["scenarios"])
    native = _long_format(table, as_of, built["tidy"].as_of.max())
    native.to_csv(args.output / "s_net.csv", index=False)

    # The shared contract file the balance consumes, in Bcf/d.
    contract_frame = to_contract(native, as_of.date())
    write_forecast(contract_frame, args.output / "net_storage_contract.csv")
    table.to_csv(args.output / "s_net_wide.csv")
    built["scenarios"].to_csv(args.output / "s_net_paths.csv", index=False)
    built["deterministic"].to_csv(args.output / "intrinsic_schedule.csv")

    summary = dict(
        issued=str(as_of.date()),
        curve_as_of=str(pd.Timestamp(built["tidy"].as_of.max()).date()),
        paths=args.paths,
        inv_start_bcf=round(built["asset"].inv_start, 2),
        last_observed_month=str(built["inventory"].index.max()),
        nowcast=dict(
            beta=round(built["nowcast"].beta, 4),
            residual_correlation=round(built["nowcast"].residual_correlation, 4),
            observations=built["nowcast"].observations,
            gap_months={str(k): round(float(v), 3) for k, v in built["gap"].items()},
        ),
        rate_caps_bcf_d={k: round(v, 4) for k, v in built["caps"].items()},
        factors=dict(
            observations=built["factors"].observations,
            variance_explained=round(built["factors"].explained, 4),
        ),
        s_net_total_bcf=dict(
            mean=round(float(built["scenarios"].sum(axis=1).mean()), 2),
            p05=round(float(built["scenarios"].sum(axis=1).quantile(0.05)), 2),
            p95=round(float(built["scenarios"].sum(axis=1).quantile(0.95)), 2),
        ),
        contract_rows=len(contract_frame),
        validated=False,
        note="Measured -- as the model that actually ships, at this exact "
             "configuration -- and it lost. backtest.score(method='rolling') "
             "over 18 origins / 102 origin-horizon pairs (2024-12..2026-05, "
             "one and a half storage cycles, one seed) scores the p50 "
             "published below at 4.87 Bcf change MAE on the full Texas + New "
             "Mexico footprint (4.78 excluding horizon 1, which cannot differ "
             "between the two methods by construction). That beats the "
             "deterministic LP this component used to score, 5.45 / 5.48 -- "
             "the magnitude mechanism is real -- and still loses to "
             "forecasting zero change (3.14) and to the seasonal median "
             "(2.90) at every horizon, on both footprints. Baselines are "
             "recomputed on these same 18 origins, not the previously "
             "published 2.836/4.113/2.467 Bcf figures, which are 64 origins "
             "/ 369 pairs, 2021-04..2026-07, a different sample. "
             "`validated` flips on winning, not on having been measured. "
             "See README.md, 'Measurement'.",
        scenario_band=dict(
            nominal_coverage=0.90,
            measured_coverage=0.702,
            measured_coverage_note=(
                "Share of backtested target months with p05 <= actual <= p95, "
                "excluding horizon 1 (where the band is a single point by "
                "construction and coverage is therefore 0 by definition; "
                "blended in, the figure is 0.578). 18 origins / 84 pairs, one "
                "seed. p05/p95 are quantiles across simulated paths and must "
                "NOT be described as a 90% interval: measured coverage is "
                "70% against a nominal 90%, and the mean p95-p05 width widens "
                "to 14.7 Bcf/month by horizon 6 against a mean realized "
                "absolute monthly change of 3.14 Bcf."
            ),
            mean_p95_minus_p05_bcf=round(
                float((table["p95"] - table["p05"]).mean()), 3
            ),
        ),
    )
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    charts.scenario_fan(
        built["scenarios"], built["curve"], args.output / "s_net_scenarios.png"
    )
    simulated = simulate_paths(
        built["curve"], built["factors"], months=len(built["curve"]),
        paths=args.paths, seed=SEED,
    )
    charts.monte_carlo(
        simulated, built["curve"], built["levels"], built["scenarios"],
        args.output / "monte_carlo.png",
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
