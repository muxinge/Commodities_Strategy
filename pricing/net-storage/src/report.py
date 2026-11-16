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
from curve import load_curve
from eia import parse_state_series
from facilities import derive_parameters
from simulate import N_FACTORS, fit_factors

FIXTURE_NM = Path(__file__).parent.parent / "tests" / "fixtures" / "eia-new-mexico.html"
CURVE_DATA = Path(__file__).parent.parent / "data"


def curve_fit(directory=CURVE_DATA):
    """(tidy panel, Factors) for the live curve drop, or (None, None).

    The factor fit is the one parametric thing this component does, so a
    file titled "what was fitted" has to report it. It is optional only
    because the report should still write when the licensed drop is absent.
    """
    try:
        tidy = load_curve(directory)
    except (ValueError, FileNotFoundError):
        return None, None
    return tidy, fit_factors(tidy)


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
    tidy, factors = curve_fit()
    fitting.write_text(
        _fitting_report(cards, scores, history, new_mexico, tidy, factors)
    )
    print(f"\ncharts + {fitting}")


def _curve_rows(tidy, factors):
    """The two Inputs rows the table was missing: the curve panel the
    factors are fitted on, and the fit itself. Without them the file
    titled "what was fitted, on what, over what period" named neither the
    data nor the parameters of the only parametric model in the component.
    """
    if tidy is None or factors is None:
        return [
            "| Waha forward curve | Bloomberg exports | **absent** | "
            "the licensed drop is not present; the factor fit is not reported |",
        ]
    forwards = tidy[tidy.leg != "waha_spot"]
    delivery = sorted(forwards.delivery_month.dropna().unique())
    n_params = (
        factors.components.shape[0] * len(factors.months)   # loadings
        + len(factors.months)                               # volatilities
        + len(factors.months) * (len(factors.months) - 1) // 2
    )
    return [
        f"| Waha forward curve | Bloomberg exports (this component's own "
        f"`data/`) | quotes {tidy.as_of.min():%Y-%m-%d} – "
        f"{tidy.as_of.max():%Y-%m-%d}, delivery {delivery[0]} – "
        f"{delivery[-1]} ({len(delivery)} months) | "
        f"{tidy.as_of.nunique()} trading days |",
        f"| **Curve factors** (`simulate.fit_factors`) | the panel above, in "
        f"promptness space | **fitted, no holdout** | {N_FACTORS}-factor PCA "
        f"+ {len(factors.months)} volatilities + a "
        f"{len(factors.months)}×{len(factors.months)} correlation "
        f"≈ {n_params} numbers, on {factors.observations} joint observations; "
        f"{factors.explained:.1%} of variance explained |",
        "",
        "The curve panel is **not** the panel the backtested verdict was",
        "measured on: `backtest.load_backtest_curve` reads the repo-root",
        "drop, whose delivery months do not overlap these at all. See",
        "`README.md`, *The verdict was measured on a different curve panel*.",
    ]


def _fitting_report(cards, scores, history, new_mexico, tidy=None, factors=None):
    months = pd.PeriodIndex(history.month.unique(), freq="M")
    permian = scores["permian_basin"]
    lines = [
        "# What was fitted, on what, over what period",
        "",
        "**Three things are fitted, and the headline this file used to open",
        "with — \"nothing parametric has been fitted yet\" — was false.**",
        "`simulate.fit_factors` fits, on the Waha curve panel:",
        "",
        "- a **3-factor PCA** of daily curve moves in promptness space",
        "  (`simulate.N_FACTORS`),",
        "- **six daily volatilities**, one per promptness level, and",
        "- a **6×6 correlation matrix**, from the joint window.",
        "",
        "All three are fitted on the **whole visible panel with no holdout**.",
        "On the live path that is this component's own `data/` drop; in the",
        "backtest it is refitted per origin on `tidy[as_of <= cutoff]`, which",
        "is the only reason the scored figures are point-in-time at all. The",
        "nowcast fits **one** further parameter (beta on the Mountain",
        "residual, 67 overlapping months).",
        "",
        "What is **not** fitted is the scoreboard below. The benchmarks are",
        "the bar the rolling-intrinsic schedule has to clear: no coefficients,",
        "no training split, no hyperparameters. The seasonal benchmark is a",
        "non-parametric rule — the median of all prior same-calendar-month",
        "changes that had been published by the forecast origin — so it has",
        "nothing to overfit and needs no training set. The optimizer itself",
        "has no fitted parameters either: it is an LP on observed rate caps",
        "and estimated ratchets.",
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
    ]
    lines += _curve_rows(tidy, factors)
    lines += [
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
        "  four counts measured spanned 0.38 Bcf and the shipped 300 scored",
        "  worst of them — but that ladder is a single draw at seed 0, and the",
        "  seed alone moves the scored MAE by 0.12 Bcf, so \"worst of the four\"",
        "  is not a property of the count. At the seed actually published the",
        "  shipped 300 scores 4.87, which is *better* than three of those four",
        "  rows. Neither direction is evidence; the count was settled on where",
        "  the statistic stops moving. At 18 origins there is no",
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
