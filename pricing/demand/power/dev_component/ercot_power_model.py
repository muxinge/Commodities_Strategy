#!/usr/bin/env python3
"""Historical ERCOT gas power-burn prototype. Run with --help for options.

Uses actual load and non-gas energy to reconstruct gas generation. This is
a conditional historical backcast, not a weather or dispatch forecast.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

import numpy as np
import pandas as pd

from ercot_data import load_ercot_data

HERE = Path(__file__).resolve().parent
TIMEZONE = "America/Chicago"
NON_GAS = ["biomass_mwh", "coal_mwh", "hydro_mwh", "nuclear_mwh",
           "other_mwh", "solar_mwh", "storage_mwh", "wind_mwh"]
SOURCES = {
    "fuel_mix": "https://www.ercot.com/files/docs/2025/02/07/IntGenbyFuel2025.xlsx",
    "native_load": "https://www.ercot.com/files/docs/2025/02/11/Native_Load_2025.zip",
    "heat_rate": "https://www.eia.gov/electricity/annual/html/epa_08_01.html",
    "heat_content": "https://www.eia.gov/dnav/ng/ng_cons_heat_dcu_nus_a.htm",
    "storage_reporting_change": "https://www.ercot.com/services/comm/mkt_notices/M-C110525-01",
}


def positive(value: str) -> float:
    result = float(value)
    if not np.isfinite(result) or result <= 0:
        raise argparse.ArgumentTypeError("Must be a finite positive number.")
    return result


def energy_to_bcf(energy_mwh, heat_rate=7.781, heat_content=1.036):
    """MWh * MMBtu/MWh / (MMBtu/Mcf * 1,000,000 Mcf/Bcf)."""
    if not np.isfinite(heat_rate) or not np.isfinite(heat_content) or min(heat_rate, heat_content) <= 0:
        raise ValueError("Heat rate and heat content must be finite and positive.")
    return energy_mwh * heat_rate / (heat_content * 1_000_000)


def download_data(data_dir: Path) -> None:
    """Download official public archives once, with no account or API key."""
    data_dir.mkdir(parents=True, exist_ok=True)
    for key, filename in [("fuel_mix", "IntGenbyFuel2025.xlsx"),
                          ("native_load", "Native_Load_2025.zip")]:
        destination = data_dir / filename
        if not destination.exists():
            request = Request(SOURCES[key], headers={"User-Agent": "ERCOT-research-prototype/1.0"})
            temporary = destination.with_suffix(destination.suffix + ".part")
            try:
                with urlopen(request, timeout=60) as response:
                    temporary.write_bytes(response.read())
                with ZipFile(temporary) as archive:
                    if archive.testzip() is not None:
                        raise ValueError(f"Corrupt download: {filename}")
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)
    load_path = data_dir / "Native_Load_2025.xlsx"
    if not load_path.exists():
        with ZipFile(data_dir / "Native_Load_2025.zip") as archive:
            # Read one expected member; never extract arbitrary archive paths.
            load_path.write_bytes(archive.read("Native_Load_2025.xlsx"))


def generation_metrics(actual, predicted) -> dict:
    actual, predicted = np.asarray(actual, dtype=float), np.asarray(predicted, dtype=float)
    error = predicted - actual
    return {
        "hours": len(actual),
        "mae_mwh_per_hour": float(np.abs(error).mean()),
        "rmse_mwh_per_hour": float(np.sqrt(np.mean(error ** 2))),
        "bias_mwh_per_hour": float(error.mean()),
        "wape_pct": (float(100 * np.abs(error).sum() / np.abs(actual).sum())
                     if np.abs(actual).sum() > 0 else None),
    }


def percent_label(value):
    return "n/a (zero reported generation)" if value is None else f"{value:.2f}%"


def fit_backcast(frame: pd.DataFrame, train_end="2025-09-30",
                 heat_rate=7.781, heat_content=1.036,
                 low_heat_rate=7.0, high_heat_rate=9.0):
    """Fit one balance offset on training hours and evaluate later hours.

    No reported gas generation from holdout hours enters the predictions.
    Actual non-gas generation and actual load do enter, so holdout results
    do not measure a deployable future forecast's accuracy.
    """
    if not 0 < low_heat_rate <= heat_rate <= high_heat_rate:
        raise ValueError("Heat rates must satisfy 0 < low <= base <= high.")
    required = ["load_mwh", "gas_mwh", "gas_cc_mwh", *NON_GAS]
    missing = sorted(set(required) - set(frame.columns))
    if missing:
        raise ValueError(f"Missing model inputs: {missing}")
    if frame.empty or not np.isfinite(frame[required].to_numpy(dtype=float)).all():
        raise ValueError("Inputs must be nonempty, finite, and complete.")
    if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.tz is None:
        raise ValueError("Hourly input index must be timezone-aware.")
    if frame.index.has_duplicates or not frame.index.is_monotonic_increasing:
        raise ValueError("Hourly inputs must be unique and chronological.")
    if len(frame) > 1 and not (frame.index.to_series().diff().iloc[1:] == pd.Timedelta(hours=1)).all():
        raise ValueError("Hourly input timestamps must be contiguous.")
    if (frame["load_mwh"] < 0).any():
        raise ValueError("Load cannot be negative.")

    local = frame.index.tz_convert(TIMEZONE)
    # Cut at the next local midnight; autumn days need not have 24 hours.
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(train_end)):
        raise ValueError("--train-end must be a plain YYYY-MM-DD calendar date.")
    cutoff = pd.Timestamp(train_end).normalize() + pd.Timedelta(days=1)
    if cutoff.tzinfo is not None:
        raise ValueError("--train-end must be a plain calendar date.")
    cutoff = cutoff.tz_localize(TIMEZONE)
    training = np.asarray(local < cutoff)
    if not training.any() or training.all():
        raise ValueError("Training cutoff must leave both training and holdout hours.")

    result = frame.copy()
    result["reported_gas_mwh"] = result["gas_mwh"] + result["gas_cc_mwh"]
    if (result["reported_gas_mwh"] < 0).any():
        raise ValueError("Combined reported gas generation cannot be negative.")
    # WSL is signed charging energy and stays negative here. Other includes
    # miscellaneous generation; do not add a second storage-discharge estimate.
    result["non_gas_net_mwh"] = result[NON_GAS].sum(axis=1)
    result["residual_gas_unclipped_mwh"] = result["load_mwh"] - result["non_gas_net_mwh"]
    result["raw_residual_gas_mwh"] = result["residual_gas_unclipped_mwh"].clip(lower=0)
    gap = result["reported_gas_mwh"] - result["residual_gas_unclipped_mwh"]
    offset = float(gap.loc[training].mean())
    result["balance_offset_mwh"] = offset
    result["estimated_gas_mwh"] = (result["residual_gas_unclipped_mwh"] + offset).clip(lower=0)
    result["error_mwh"] = result["estimated_gas_mwh"] - result["reported_gas_mwh"]
    result["observed_balance_gap_mwh"] = gap  # diagnostic only, never a same-hour model input
    result["split"] = np.where(training, "train", "holdout")
    for label, hr in [("low", low_heat_rate), ("base", heat_rate), ("high", high_heat_rate)]:
        result[f"estimated_burn_{label}_bcf"] = energy_to_bcf(result["estimated_gas_mwh"], hr, heat_content)
    result["reported_generation_implied_burn_bcf"] = energy_to_bcf(result["reported_gas_mwh"], heat_rate, heat_content)

    metrics = {}
    for label, mask in [("train", training), ("holdout", ~training)]:
        actual = result.loc[mask, "reported_gas_mwh"]
        metrics[label] = {"raw_residual": generation_metrics(actual, result.loc[mask, "raw_residual_gas_mwh"]),
                          "calibrated": generation_metrics(actual, result.loc[mask, "estimated_gas_mwh"])}
    fitted = {
        "model": "Historical conditional residual-load backcast with training-only constant balance offset",
        "train_end_local_inclusive": str(cutoff.date() - pd.Timedelta(days=1)),
        "train_start_local": str(local[training][0].date()),
        "holdout_start_local": str(local[~training][0].date()),
        "holdout_end_local": str(local[~training][-1].date()),
        "balance_offset_mwh_per_hour": offset,
        "heat_rate_mmbtu_per_mwh": heat_rate,
        "heat_content_mmbtu_per_mcf": heat_content,
        "low_heat_rate_mmbtu_per_mwh": low_heat_rate,
        "high_heat_rate_mmbtu_per_mwh": high_heat_rate,
        "negative_raw_residual_hours": int((result["residual_gas_unclipped_mwh"] < 0).sum()),
        "calibrated_clipped_hours": int(((result["residual_gas_unclipped_mwh"] + offset) < 0).sum()),
        "metrics": metrics,
        "limitations": [
            "Realized load and non-gas generation are used; this is not a future forecast backtest.",
            "Gas burn is inferred from generation and a national average heat-rate proxy, not metered ERCOT fuel consumption.",
            "The balance offset combines reporting boundaries, net interchange, losses and other differences; it is not measured imports.",
            "Heat-rate scenarios are illustrative sensitivities, not statistical confidence intervals.",
            "Primary-fuel labels do not identify every fuel burned by multi-fuel plants.",
            "Storage reporting changed in December 2025; inspect monthly error and gap diagnostics.",
        ],
    }
    return result, fitted


def aggregate_results(hourly: pd.DataFrame):
    """Sum physical hourly energy/volume into Chicago calendar days/months."""
    local = hourly.index.tz_convert(TIMEZONE)
    sums = ["load_mwh", "reported_gas_mwh", "raw_residual_gas_mwh", "estimated_gas_mwh", "error_mwh",
            "estimated_burn_low_bcf", "estimated_burn_base_bcf", "estimated_burn_high_bcf",
            "reported_generation_implied_burn_bcf"]
    grouped = hourly.groupby(local.strftime("%Y-%m-%d"))
    daily = grouped[sums].sum()
    daily.index.name = "date_local"
    daily["hours"] = grouped.size()
    daily["split"] = grouped["split"].first()
    daily["mean_balance_gap_mwh_per_hour"] = grouped["observed_balance_gap_mwh"].mean()
    month_group = daily.groupby(daily.index.str[:7])
    monthly = month_group[sums + ["hours"]].sum()
    monthly.index.name = "month_local"
    monthly["days"] = month_group.size()
    monthly["mean_estimated_burn_bcf_per_day"] = monthly["estimated_burn_base_bcf"] / monthly["days"]
    monthly["mean_implied_burn_bcf_per_day"] = monthly["reported_generation_implied_burn_bcf"] / monthly["days"]
    h_month = hourly.groupby(local.strftime("%Y-%m"))
    monthly["mean_balance_gap_mwh_per_hour"] = h_month["observed_balance_gap_mwh"].mean()
    monthly["gas_mae_mwh_per_hour"] = h_month["error_mwh"].apply(lambda x: x.abs().mean())
    return daily, monthly


def make_chart(daily, monthly, fitted, outdir):
    # Keep matplotlib's cache beside the outputs, not in the user's home.
    os.environ.setdefault("MPLCONFIGDIR", str(outdir / ".mplconfig"))
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                         "axes.spines.top": False, "axes.spines.right": False})
    fig, axes = plt.subplots(2, 1, figsize=(12, 8), gridspec_kw={"height_ratios": [2, 1]})
    fig.patch.set_facecolor("#f8fafc")
    date = pd.to_datetime(daily.index)
    axes[0].fill_between(date, daily["estimated_burn_low_bcf"], daily["estimated_burn_high_bcf"],
                         color="#a5b4fc", alpha=0.35, label="Illustrative heat-rate sensitivity")
    axes[0].plot(date, daily["reported_generation_implied_burn_bcf"], color="#111827", lw=1.4,
                 label="Gas volume implied by reported generation")
    axes[0].plot(date, daily["estimated_burn_base_bcf"], color="#2563eb", lw=1.0,
                 label="Gas volume from load-based backcast")
    holdout = pd.Timestamp(fitted["train_end_local_inclusive"]) + pd.Timedelta(days=1)
    axes[0].axvline(holdout, color="#64748b", ls="--", lw=1)
    axes[0].text(holdout, axes[0].get_ylim()[1] * .96, "  Holdout starts", color="#475569", va="top")
    axes[0].set_ylabel("Estimated gas volume (Bcf per calendar day)")
    axes[0].xaxis.set_major_locator(mdates.MonthLocator())
    axes[0].xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    axes[0].legend(loc="upper left", fontsize=8, frameon=False)
    axes[0].grid(axis="y", alpha=.18)
    month_dates = pd.to_datetime(monthly.index + "-01")
    axes[1].bar(month_dates, monthly["mean_balance_gap_mwh_per_hour"], width=20, color="#94a3b8")
    axes[1].axhline(fitted["balance_offset_mwh_per_hour"], color="#2563eb", lw=1.5, label="Training-period fitted balance offset")
    axes[1].set_ylabel("Mean balance gap (MWh/hour)")
    axes[1].xaxis.set_major_locator(mdates.MonthLocator())
    axes[1].xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    axes[1].legend(frameon=False, fontsize=8)
    axes[1].grid(axis="y", alpha=.18)
    fig.suptitle("ERCOT 2025 gas power burn", x=.08, ha="left", fontsize=18, weight="bold")
    fig.text(.08, .925, "Historical prototype using actual inputs and a national heat-rate proxy. Gas volumes are inferred.", color="#475569", fontsize=10)
    fig.text(.08, .025, f"Base heat rate: {fitted['heat_rate_mmbtu_per_mwh']:.3f} MMBtu/MWh. "
             f"Gas heat content: {fitted['heat_content_mmbtu_per_mcf']:.3f} MMBtu/Mcf. "
             "Shading is sensitivity, not a confidence interval.", fontsize=8, color="#475569")
    fig.tight_layout(rect=(.02, .05, .98, .9))
    fig.savefig(outdir / "ercot_gas_burn.png", dpi=170)
    plt.close(fig)


def write_summary(daily, monthly, fitted, checks, outdir):
    test = fitted["metrics"]["holdout"]["calibrated"]
    raw = fitted["metrics"]["holdout"]["raw_residual"]
    total = daily["estimated_burn_base_bcf"].sum()
    text = f"""# ERCOT 2025 historical gas power-burn prototype

The model estimates **{total / len(daily):.3f} Bcf per calendar day** on average
({total:.2f} Bcf for the year), conditional on actual load and non-gas generation.
Reported gas generation converted with the same heat-rate proxy implies
**{daily['reported_generation_implied_burn_bcf'].mean():.3f} Bcf/day**.
These are modeled fuel volumes, not observed gas consumption.

## What was tested

- {len(daily):,} local calendar days and {int(daily['hours'].sum()):,} physical hours.
- Training ({fitted['train_start_local']} through {fitted['train_end_local_inclusive']}) fits one balance offset of {fitted['balance_offset_mwh_per_hour']:,.1f} MWh/hour.
- Holdout ({fitted['holdout_start_local']} through {fitted['holdout_end_local']}) holds that offset fixed. Gas-generation MAE: **{test['mae_mwh_per_hour']:,.1f} MWh/hour**; RMSE: {test['rmse_mwh_per_hour']:,.1f}; WAPE: **{percent_label(test['wape_pct'])}**.
- The uncalibrated residual's holdout MAE is {raw['mae_mwh_per_hour']:,.1f} MWh/hour; WAPE is {percent_label(raw['wape_pct'])}.
- Holdout inputs include actual load and actual non-gas output. These errors measure historical reconciliation, not future forecast accuracy.
- Data checks, source hashes, monthly errors, and model settings are saved with the results.

## How the calculation works

1. Sum four 15-minute fuel-mix MWh values to each physical hour. Preserve the 23-hour spring day and 25-hour autumn day.
2. Add `Gas` and `Gas-CC` to get reported gas-fired generation for calibration and checking.
3. Subtract coal, nuclear, wind, solar, hydro, biomass, Other, and signed WSL charging energy from native load.
4. Add the training-period average balance gap and floor negative gas-generation estimates at zero.
5. Convert energy to gas: `Bcf = MWh × heat rate / (heat content × 1,000,000)`.
6. Sum hourly volumes into Chicago calendar days. These are not pipeline gas days.

## Assumptions and limits

The base heat rate is {fitted['heat_rate_mmbtu_per_mwh']:.3f} MMBtu/MWh, using EIA's
2025 national utility and independent-producer natural-gas operating heat-rate
proxy. It excludes CHP and is not fitted to the ERCOT plant fleet. Gas heat content
is {fitted['heat_content_mmbtu_per_mcf']:.3f} MMBtu/Mcf, a national delivered-gas proxy.
The {fitted['low_heat_rate_mmbtu_per_mwh']:.1f} and {fitted['high_heat_rate_mmbtu_per_mwh']:.1f}
heat-rate cases illustrate sensitivity only.

The empirical balance gap can include interchange, losses, coverage differences,
and storage accounting. It must not be described as measured imports. WSL is
charging energy and stays signed. Other is retained intact. ERCOT's December 2025
storage-reporting change can affect comparability. Fuel categories are assigned
by primary fuel, which does not prove the exact fuel used at dual-fuel plants.

A future forecast requires forecasts of load and generation inputs, forecast-vintage
backtesting, and better plant-level fuel calibration. This prototype does not
model fuel prices, unit commitment, outages, ramping, or total Texas gas demand.

## Sources

- [ERCOT 2025 Fuel Mix]({SOURCES['fuel_mix']})
- [ERCOT 2025 Native Load archive]({SOURCES['native_load']})
- [EIA heat rates, Table 8.1]({SOURCES['heat_rate']})
- [EIA delivered-gas heat content]({SOURCES['heat_content']})
- [ERCOT storage reporting notice]({SOURCES['storage_reporting_change']})

Source selection verified October 27, 2026. See `source_manifest.json` for exact file hashes.
"""
    (outdir / "RESULTS.md").write_text(text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=HERE / "data")
    parser.add_argument("--output-dir", type=Path, default=HERE / "results")
    parser.add_argument("--download", action="store_true", help="Download missing official 2025 archives")
    parser.add_argument("--train-end", default="2025-09-30", help="Last training date, Chicago calendar YYYY-MM-DD")
    parser.add_argument("--heat-rate", type=positive, default=7.781, help="Base MMBtu/MWh (national2025 proxy)")
    parser.add_argument("--heat-content", type=positive, default=1.036, help="MMBtu/Mcf")
    parser.add_argument("--low-heat-rate", type=positive, default=7.0)
    parser.add_argument("--high-heat-rate", type=positive, default=9.0)
    parser.add_argument("--no-chart", action="store_true", help="Skip matplotlib chart")
    args = parser.parse_args(argv)
    if args.download:
        download_data(args.data_dir)
    fuel = args.data_dir / "IntGenbyFuel2025.xlsx"
    load = args.data_dir / "Native_Load_2025.xlsx"
    for path in (fuel, load):
        if not path.exists():
            parser.error(f"Missing {path}. Run again with --download or supply --data-dir.")
    hourly, checks = load_ercot_data(fuel, load, year=2025)
    hourly, fitted = fit_backcast(hourly, args.train_end, args.heat_rate, args.heat_content,
                                  args.low_heat_rate, args.high_heat_rate)
    daily, monthly = aggregate_results(hourly)
    outdir = args.output_dir
    outdir.mkdir(parents=True, exist_ok=True)
    hourly.insert(0, "timestamp_local", hourly.index.tz_convert(TIMEZONE).astype(str))
    hourly.to_csv(outdir / "hourly_results.csv", float_format="%.8f", index_label="timestamp_utc")
    daily.to_csv(outdir / "daily_results.csv", float_format="%.8f")
    monthly.to_csv(outdir / "monthly_results.csv", float_format="%.8f")
    for name, obj in [("model_summary", fitted), ("data_checks", checks)]:
        (outdir / f"{name}.json").write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n")
    manifest = {"source_selection_as_of": "2026-10-27", "sources": SOURCES,
                "files": [{"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "bytes": p.stat().st_size}
                          for p in (fuel, load)]}
    (outdir / "source_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    write_summary(daily, monthly, fitted, checks, outdir)
    if not args.no_chart:
        make_chart(daily, monthly, fitted, outdir)
    metric = fitted["metrics"]["holdout"]["calibrated"]
    print(f"Loaded {len(hourly):,} hours / {len(daily)} days. Data reconciliations passed.")
    print(f"Estimated annual average: {daily['estimated_burn_base_bcf'].mean():.3f} Bcf/day")
    print(f"Holdout gas-generation MAE: {metric['mae_mwh_per_hour']:,.1f} MWh/hour; WAPE: {percent_label(metric['wape_pct'])}")
    print("Historical backcast using actual inputs; gas volumes are inferred, not metered.")
    print(f"Results: {outdir.resolve()}")


if __name__ == "__main__":
    main()
