"""End-to-end net storage forecast.

    python src/forecast.py runs/history/facility_history.csv runs/forecast

history + New Mexico -> nowcast the unobserved months -> asset parameters
-> Bloomberg curve -> PCA factors -> rolling intrinsic -> S_net scenarios.

Writes the handoff file the pricing model consumes, in the same long format as
the Permian demand component, plus the benchmark for comparison.
"""
import argparse
import json
from pathlib import Path

import pandas as pd

import charts
from benchmarks import PERMIAN_TX, aggregate_inventory, latest_observation
from curve import load_curve, waha_curve
from eia import parse_state_series
from nowcast import fit_nowcast, parse_weekly_regional, regional_monthly_change
from ratchets import estimate_ratchets, observed_rate_caps
from rolling import rolling_intrinsic, scenario_table
from simulate import fit_factors
from solve import Asset, solve_schedule

FIXTURES = Path(__file__).parent.parent / "tests" / "fixtures"
DATA = Path(__file__).parent.parent.parent / "data"
PATHS = 300
SEED = 7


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
    _long_format(table, as_of, built["tidy"].as_of.max()).to_csv(
        args.output / "s_net.csv", index=False
    )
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
        validated=False,
        note="Unvalidated: the backtest needs historical forward curves that "
             "are not yet pulled. Benchmark to beat is 2.467 Bcf MAE.",
    )
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    charts.scenario_fan(
        built["scenarios"], built["curve"], args.output / "s_net_scenarios.png"
    )
    from simulate import simulate_paths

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
