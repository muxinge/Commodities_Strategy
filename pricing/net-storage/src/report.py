"""Write the data products: facility configs, benchmark scorecard, charts.

    python src/report.py runs/history/facility_history.csv
"""
import argparse
import json
from pathlib import Path

import pandas as pd

import charts
from benchmarks import (EIA_ASSUMED_LAG_MONTHS, PERMIAN_TX,
                        aggregate_inventory, project_inventory,
                        score_benchmarks, scorecard, select_fields)
from eia import parse_state_series
from facilities import derive_parameters

FIXTURE_NM = Path(__file__).parent.parent / "tests" / "fixtures" / "eia-new-mexico.html"


def facility_panel(history, fields):
    """Working gas in Bcf, one column per facility, ordered largest first."""
    frame = select_fields(history, fields)
    panel = (
        frame.pivot_table(index="month", columns="field", values="working_gas_mmcf")
        / 1000
    )
    return panel[panel.mean().sort_values(ascending=False).index].fillna(0.0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("--config-dir", type=Path, default=Path("config"))
    parser.add_argument("--output", type=Path, default=Path("runs/report"))
    args = parser.parse_args()

    history = pd.read_csv(args.history)
    new_mexico = parse_state_series(FIXTURE_NM.read_text())
    args.config_dir.mkdir(parents=True, exist_ok=True)
    args.output.mkdir(parents=True, exist_ok=True)

    # One scope: the whole seven-facility Permian footprint. The five Texas
    # facilities come per-facility from the RRC; the two New Mexico fields --
    # Washington Ranch and Grama Ridge, both Permian -- arrive together as the
    # EIA statewide series, which is exactly those two and nothing else.
    name = "permian_basin"
    parameters = derive_parameters(history, PERMIAN_TX)
    (args.config_dir / f"facilities_{name}.json").write_text(
        json.dumps(
            dict(
                facility_set=name,
                texas_fields=list(PERMIAN_TX),
                new_mexico="EIA statewide series = Washington Ranch (Eddy) "
                           "+ Grama Ridge (Lea); see permian_storage_facilities.json",
                facility_count=len(PERMIAN_TX) + 2,
                source="Texas RRC Form G-3; EIA state series for New Mexico",
                texas_facilities=parameters,
            ),
            indent=2,
        )
        + "\n"
    )
    scored = score_benchmarks(history, PERMIAN_TX, extra=new_mexico)
    scored.to_csv(args.output / f"scores_{name}.csv", index=False)
    inventory = aggregate_inventory(history, PERMIAN_TX, extra=new_mexico)
    card = scorecard(scored)
    card["inventory_bcf"] = dict(
        minimum=float(inventory.min()),
        maximum=float(inventory.max()),
        latest=float(inventory.iloc[-1]),
        latest_month=str(inventory.index[-1]),
        change_sd=float(inventory.diff().std()),
    )
    cards, scores = {name: card}, {name: scored}
    print(f"{name:16s} {len(PERMIAN_TX) + 2} facilities  n={card['observations']:3d}  "
          + "  ".join(f"{k}={v:.3f}" for k, v in card["overall"].items()))

    (args.output / "scorecard.json").write_text(json.dumps(cards, indent=2) + "\n")

    # charts
    panel = facility_panel(history, PERMIAN_TX)
    charts.inventory_history(panel, new_mexico.loc[str(panel.index.min()):],
                             args.output / "inventory_history.png")
    charts.seasonality(inventory.diff().dropna(), args.output / "seasonality.png")
    charts.error_by_horizon(scored, args.output / "error_by_horizon.png")
    origins = sorted(scored.origin.unique())[::12]
    projections = [
        project_inventory(history, PERMIAN_TX, origin, "seasonal", scored,
                          extra=new_mexico)
        for origin in origins
    ]
    charts.trajectory(inventory, projections, args.output / "trajectory.png")

    fitting = args.output / "FITTING.md"
    fitting.write_text(_fitting_report(cards, scores, history, new_mexico))
    print(f"\ncharts + {fitting}")


def _fitting_report(cards, scores, history, new_mexico):
    months = pd.PeriodIndex(history.month.unique(), freq="M")
    permian = scores["permian_basin"]
    lines = [
        "# What was fitted, on what, over what period",
        "",
        "**Nothing parametric has been fitted yet.** What this file reports is",
        "the null-model scoreboard: the bar the rolling-intrinsic schedule has",
        "to clear. No coefficients, no training split, no hyperparameters. The",
        "seasonal benchmark is a non-parametric rule — the median of all prior",
        "same-calendar-month changes that had been published by the forecast",
        "origin — so it has nothing to overfit and needs no training set.",
        "",
        "The optimizer **has** since been scored against this bar, on its own",
        "narrower sample: see `README.md`, *Measurement*. It loses, and the",
        "figures below are not the ones it was compared against — those are",
        "recomputed on the optimizer's own 18 origins.",
        "",
        "## Inputs",
        "",
        "| Input | Source | Coverage | Observations |",
        "|---|---|---|---|",
        f"| Texas facility working gas | RRC Form G-3 PDFs | {months.min()} – {months.max()} | {len(history):,} facility-months |",
        f"| Report publication dates | PDF creation timestamps | same | read per report, 1–4 month lag |",
        f"| New Mexico working gas | EIA state series | {new_mexico.index.min()} – {new_mexico.index.max()} | {len(new_mexico)} months |",
        "",
        "## Evaluation design",
        "",
        "Rolling-origin time-series cross-validation, strictly point-in-time.",
        "",
        f"- Origins: {permian.origin.min()} – {permian.origin.max()} ({permian.origin.nunique()} monthly origins)",
        f"- Horizons: 1–6 months ahead ({len(permian)} origin-horizon pairs)",
        "- An origin requires at least 24 published monthly changes before it counts",
        f"- Last inventory visible at an origin is {permian.stale_months.min()}–{permian.stale_months.max()} months old (median {int(permian.stale_months.median())})",
        f"- New Mexico is held back by an assumed {EIA_ASSUMED_LAG_MONTHS}-month EIA lag, since EIA publishes no vintage dates",
        "- Nothing is fitted to the figures below, so there is no holdout to carve",
        "  out of them. Both halves of what this line used to claim are now false,",
        "  and the correction is the point: the optimizer **has** been scored, and",
        "  **one tuning choice was made with a scored MAE in view** — the Monte",
        "  Carlo path count (`rolling.PATHS`). It was settled on the stability of",
        "  the scored statistics rather than on which count scored best, and the",
        "  shipped 300 is the *least* flattering of the four counts measured, so",
        "  there is no favourable selection to undo. But at 18 origins there is no",
        "  room to carve a holdout, so that choice is audited by stating it, not by",
        "  a split.",
        "",
        "## Results — mean absolute error on the monthly change (Bcf)",
        "",
        "| Scope | Inventory range | Latest | zero | persistence | seasonal | seasonal vs zero |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for name, card in cards.items():
        level = card["inventory_bcf"]
        overall = card["overall"]
        edge = 100 * (1 - overall["seasonal"] / overall["zero"])
        lines.append(
            f"| `{name}` | {level['minimum']:.1f}–{level['maximum']:.1f} Bcf | "
            f"{level['latest']:.1f} | {overall['zero']:.3f} | "
            f"{overall['persistence']:.3f} | **{overall['seasonal']:.3f}** | {edge:+.1f}% |"
        )
    lines += [
        "",
        "The seasonal rule is the bar the rolling-intrinsic schedule has to",
        "clear. Per-horizon detail is in `scorecard.json`; every scored forecast",
        "is in `scores_permian_basin.csv`.",
        "",
        "## Charts",
        "",
        "| File | Shows |",
        "|---|---|",
        "| `inventory_history.png` | Texas Permian facilities stacked; New Mexico on its own panel |",
        "| `seasonality.png` | Monthly change by calendar month — what the seasonal rule exploits |",
        "| `error_by_horizon.png` | Error per horizon for all three null models |",
        "| `trajectory.png` | Realized inventory against six-month projections from several origins |",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
