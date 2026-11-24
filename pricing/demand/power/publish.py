"""Publish the PowerBurn forecast: one chart, one `summary.json`.

`forecast.py` emits contract rows and nothing a human reads. This module adds
the two artefacts a teammate can open without reading code: the nine-scenario
envelope per delivery month against the reconstructed burn history it should
be read beside, and a short account of what the component says and what it
does not know.

Every number written here is measured on the run that writes it -- the base
path, the spread, the New Mexico share, the calibration scalar, the fit
window, the history coverage. Nothing is typed in. A measurement pasted into a
published string goes stale the moment the load archive or the EIA-923 drop
rolls, and this repo has shipped stale published numbers before.

**The two things a reader must be told.** First, the LEVEL of this forecast is
one scalar: `observed_burn_scale` is fitted on `CALIBRATION_YEAR` alone and
multiplies the capacity factor in every period, so the whole path is in sample
on one year. Second, the "history" drawn beside the forecast is NOT an
independent observation -- `balance_history.power_burn` reconstructs it by
replaying this same model, so the forecast agreeing with it is agreement with
itself. Both are measured here and both are on the figure.

Run it with `calibration="observed"`, which is what `pricing/runs/
power_observed.csv` ships; `raw` is `forecast.py`'s own default and is the
uncalibrated conversion, which runs high against what EIA-923 measured by the
amount `summary.json` reports as `calibration.raw_is_high_by_pct` -- measured
on the run, not written here, because it moves with the EIA-923 drop.
"""
from __future__ import annotations

import argparse
import json
import sys
import textwrap
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

_POWER_DIR = Path(__file__).resolve().parent
_PRICING_DIR = _POWER_DIR.parents[1]
for _path in (_POWER_DIR, _PRICING_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

# `forecast` must be imported under its bare name: `balance_history` reaches
# this same module with a bare `import forecast` once this directory is on
# sys.path, and both should be the one module object.
import forecast as forecast_module  # noqa: E402

import balance_history  # noqa: E402

COMPONENT = "PowerBurn"
NODE = "permian"
HISTORY_COLUMN = "power_burn"
HISTORY_MONTHS = 18
CALIBRATION = "observed"
DEFAULT_OUT = _POWER_DIR / "runs" / "forecast"

SCENARIOS = (
    "base", "p05", "p25", "p75", "p95",
    "high_production", "low_production", "warm", "cold",
)


# --- the data the two artefacts share --------------------------------------

def monthly_view(frame: pd.DataFrame) -> pd.DataFrame:
    """The monthly slice of the contract frame, scenarios across the columns."""
    monthly = frame[
        (frame["component"] == COMPONENT)
        & (frame["period_type"].isin(("bom", "month")))
    ]
    if monthly.empty:
        raise ValueError(
            f"no monthly {COMPONENT!r} rows in the forecast frame; the chart and "
            f"the summary are both per delivery month, so there is nothing to publish"
        )
    wide = monthly.pivot_table(
        index="period", columns="scenario", values="value", aggfunc="first"
    ).sort_index()
    missing = [s for s in SCENARIOS if s not in wide.columns]
    if missing:
        raise ValueError(
            f"{COMPONENT!r} is missing scenarios {missing} -- the envelope is the min "
            f"and max across all nine, and one drawn from fewer is narrower than the "
            f"component's own claim"
        )
    return wide[list(SCENARIOS)]


def envelope(wide: pd.DataFrame) -> pd.DataFrame:
    """Per month: the nine-scenario min/max, the inner p25-p75, and base."""
    return pd.DataFrame(
        {
            "base": wide["base"],
            "low": wide.min(axis=1),
            "high": wide.max(axis=1),
            "p25": wide["p25"],
            "p75": wide["p75"],
            "width": wide.max(axis=1) - wide.min(axis=1),
        }
    )


def history(months: list[str], *, as_of: date) -> pd.DataFrame:
    """Reconstructed Permian power burn over the months before the forecast.

    `monthly_balance` returns NaN past the last month it can reconstruct, so
    the end of the window is found by dropping NaN rather than by a date
    written into this file. The series' provenance is `reconstructed`, and the
    chart and the summary both say so.
    """
    first = pd.Period(months[0], freq="M")
    start = (first - HISTORY_MONTHS).strftime("%Y-%m")
    end = (first - 1).strftime("%Y-%m")
    panel = balance_history.monthly_balance(start, end, as_of=as_of)
    observed = panel[["month", HISTORY_COLUMN]].dropna()
    observed.attrs = dict(panel.attrs)
    return observed


def calibration_facts(today: date, chosen: str) -> dict:
    """Re-derive the scalars that set the LEVEL of the forecast.

    `forecast()` does not put these on the frame, and they are the single most
    important thing about the output: `burn_scale` multiplies the capacity
    factor in every period. They are recomputed here the same way `forecast()`
    computes them -- the mean of the fitted window's load, then
    `observed_burn_scale` against that -- rather than quoted from a past run.
    No refit is involved, so this is cheap.
    """
    frame = forecast_module.history_for("archive", today=today)
    columns = forecast_module.CANDIDATES[chosen]
    clean = frame[["target"] + columns].dropna()
    reference_load_mw = float(clean["target"].mean())
    scale = float(forecast_module.observed_burn_scale(frame, reference_load_mw))
    return {
        "calibration": CALIBRATION,
        "calibration_year": forecast_module.CALIBRATION_YEAR,
        "burn_scale": round(scale, 4),
        "burn_scale_meaning": (
            "one multiplier on the merit-order capacity factor, fitted on "
            f"{forecast_module.CALIBRATION_YEAR} EIA-923 observed burn and applied "
            "unchanged to every period and every scenario"
        ),
        "raw_is_high_by_pct": round((1.0 / scale - 1.0) * 100, 1),
        "capacity_factor_at_reference_load": forecast_module.CAPACITY_FACTOR_AT_REFERENCE_LOAD,
        "reference_load_mw": round(reference_load_mw, 1),
        "fit_rows": int(len(clean)),
        "fit_window": (
            f"{pd.Timestamp(clean.index.min()).date()}..{pd.Timestamp(clean.index.max()).date()}"
        ),
        "fleet_max_bcfd": round(float(forecast_module.fleet_max_bcfd()), 4),
    }


def new_mexico_share(wide: pd.DataFrame) -> dict:
    """How much of each month's base is the fixed New Mexico monthly normal.

    New Mexico enters as a climatological constant per calendar month with no
    scenario spread at all, so this share is the fraction of the published
    number that no scenario can move.
    """
    nm = {
        str(month): float(
            forecast_module.new_mexico_bcfd_for_month(pd.Period(str(month), freq="M").month)
        )
        for month in wide.index
    }
    share = {m: nm[m] / float(wide["base"].loc[m]) * 100 for m in nm}
    return {
        "bcfd_by_month": {m: round(v, 4) for m, v in nm.items()},
        "pct_of_base_by_month": {m: round(v, 1) for m, v in share.items()},
        "mean_pct_of_base": round(float(np.mean(list(share.values()))), 1),
        "note": (
            "A monthly climatological normal, identical in all nine scenarios: this "
            "share of the published burn carries no uncertainty and responds to no "
            "input."
        ),
    }


# --- the chart -------------------------------------------------------------
# Palette and axis treatment follow pricing/waha_price/src/publish.py, so the
# components' figures read as one set.

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
MUTED = "#52514e"
GRID = "#e5e4e0"
SERIES = ["#1baf7a", "#eb6834", "#2a78d6", "#eda100"]


def _style(axis, title=None, ylabel=None):
    axis.set_facecolor(SURFACE)
    for side in ("top", "right"):
        axis.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        axis.spines[side].set_color(GRID)
    axis.tick_params(colors=MUTED, labelsize=9, length=0)
    axis.grid(True, color=GRID, linewidth=0.8, alpha=0.9)
    axis.set_axisbelow(True)
    if title:
        axis.set_title(title, color=INK, fontsize=11.5, loc="left", pad=10)
    if ylabel:
        axis.set_ylabel(ylabel, color=MUTED, fontsize=9)
    return axis


def _stamp(months: list[str]) -> np.ndarray:
    return np.array([pd.Period(m, freq="M").to_timestamp().toordinal() for m in months])


def chart(
    wide: pd.DataFrame,
    observed: pd.DataFrame,
    path: str | Path,
    *,
    nm: dict,
    facts: dict,
) -> Path:
    """The nine-scenario envelope per delivery month, against the replayed history.

    History and forecast are two separate lines on one time axis, so any months
    between the last reconstruction and the first forecast month show as the
    gap they are rather than being bridged by a segment no one measured.

    The New Mexico share gets its own short lower panel rather than a band on
    the main axes. It is the part of every published number that no scenario
    moves, so a reader who cannot see it will read the whole level as
    modelled -- but drawn in Bcf/d from zero it flattens the fan, which is
    only 10% of base wide, into a line. The panel carries it as a percentage
    instead and the main axes stay readable.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    band = envelope(wide)
    months = [str(m) for m in band.index]
    fx = _stamp(months)
    hx = _stamp([str(m) for m in observed["month"]])
    hy = observed[HISTORY_COLUMN].to_numpy(dtype=float)
    nm_share = np.array([nm["pct_of_base_by_month"][m] for m in months])

    figure, (axis, lower) = plt.subplots(
        2, 1, figsize=(12.0, 7.4), facecolor=SURFACE, sharex=True,
        gridspec_kw={"height_ratios": [2.6, 1.0]},
    )

    axis.fill_between(fx, band["low"], band["high"], color=SERIES[0], alpha=0.20,
                      linewidth=0, label="nine-scenario envelope (min-max)")
    axis.fill_between(fx, band["p25"], band["p75"], color=SERIES[0], alpha=0.38,
                      linewidth=0, label="p25-p75")
    axis.plot(fx, band["base"], color=SERIES[0], linewidth=2.4, marker="o",
              markersize=5, markeredgecolor=SURFACE, markeredgewidth=1.0,
              label="base -- ships as the contract's base scenario", zorder=4)
    if len(hx):
        axis.plot(hx, hy, color=INK, linewidth=2.2, marker="s", markersize=4,
                  markeredgecolor=SURFACE, markeredgewidth=1.0,
                  label="replayed burn history -- RECONSTRUCTED by this same model",
                  zorder=5)
        boundary = (hx[-1] + fx[0]) / 2.0
        axis.axvline(boundary, color=MUTED, linewidth=1, linestyle=":")
        lower.axvline(boundary, color=MUTED, linewidth=1, linestyle=":")

    lower.fill_between(fx, 0, nm_share, color=SERIES[1], alpha=0.22, linewidth=0)
    lower.plot(fx, nm_share, color=SERIES[1], linewidth=2.0, marker="o", markersize=4,
               markeredgecolor=SURFACE, markeredgewidth=1.0,
               label="New Mexico monthly normal, as a share of base")
    lower.set_ylim(0, float(nm_share.max()) * 1.5)
    _style(lower, None, "% of base")
    lower.legend(frameon=False, fontsize=8.5, labelcolor=MUTED, loc="upper left",
                 handlelength=1.6)
    lower.annotate(
        "identical in all nine scenarios -- no uncertainty, responds to no input",
        (fx[0], float(nm_share.max()) * 1.38), xytext=(4, 0),
        textcoords="offset points", color=MUTED, fontsize=8, va="center",
    )

    # Headroom above the data for the legend, so the top of the envelope is
    # never cropped by the box that is supposed to explain it.
    low = min(float(band["low"].min()), float(hy.min()) if len(hy) else np.inf)
    high = max(float(band["high"].max()), float(hy.max()) if len(hy) else -np.inf)
    axis.set_ylim(low - 0.06 * (high - low), high + 0.34 * (high - low))

    title = (
        f"Permian power burn, {months[0]} to {months[-1]}: base "
        f"{band['base'].iloc[0]:.3f} to {band['base'].iloc[-1]:.3f} Bcf/d\n"
        f"The level rests on one scalar (x{facts['burn_scale']:.3f}) fitted on "
        f"{facts['calibration_year']} alone, and {nm['mean_pct_of_base']:.0f}% of base is a "
        f"fixed New Mexico normal"
    )
    _style(axis, title, "Bcf/d (gas burned for power)")

    ticks = list(hx) + list(fx)
    labels = [str(m) for m in observed["month"]] + months
    step = 1 if len(ticks) <= 20 else 2
    lower.set_xticks(ticks[::step])
    lower.set_xticklabels(labels[::step], rotation=45, ha="right")
    axis.legend(frameon=False, fontsize=8.5, labelcolor=MUTED, loc="upper left",
                handlelength=1.6, ncol=2)

    note = (
        f"Envelope = min/max across base, p05, p25, p75, p95, high_production, "
        f"low_production, warm, cold. The history line is NOT an independent "
        f"measurement: balance_history reconstructs it by replaying this model, so the "
        f"forecast matching it is the model matching itself. Widest scenario spread "
        f"{float(band['width'].max()):.3f} Bcf/d "
        f"({float((band['width'] / band['base']).max() * 100):.1f}% of base)."
    )
    figure.text(0.012, 0.012, textwrap.fill(note, 128), color=MUTED, fontsize=8,
                va="bottom")
    figure.tight_layout(rect=(0, 0.085, 1, 1))
    figure.savefig(path, dpi=160, facecolor=SURFACE)
    plt.close(figure)
    return path


# --- the summary -----------------------------------------------------------

def write_summary(
    path: str | Path,
    frame: pd.DataFrame,
    observed: pd.DataFrame,
    *,
    today: date,
    facts: dict,
    nm: dict,
) -> Path:
    """Write `summary.json` -- what the component says, and what it cannot see.

    `validated` is FALSE. The reason is built from this run: the level is one
    scalar fitted on one year and applied everywhere, the band is the in-sample
    residual quantiles of the load regression, and the only history available
    to check any of it against is reconstructed by the same model.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    wide = monthly_view(frame)
    band = envelope(wide)
    months = [str(m) for m in band.index]
    rows = frame[frame["component"] == COMPONENT]

    observed_tail = observed.tail(min(12, len(observed)))
    history_block = {
        "source": "pricing/balance_history.py monthly_balance()",
        "column": HISTORY_COLUMN,
        "provenance": observed.attrs.get("provenance", {}).get(HISTORY_COLUMN, "unknown"),
        "provenance_warning": (
            "RECONSTRUCTED, not observed: balance_history replays this component to "
            "build the column, so the history on the chart is this model's own output "
            "and agreement with it is not evidence of anything."
        ),
        "months": f"{observed['month'].iloc[0]}..{observed['month'].iloc[-1]}"
                  if len(observed) else None,
        "observations": int(len(observed)),
        "last_reconstructed": {
            "month": str(observed["month"].iloc[-1]),
            "bcfd": round(float(observed[HISTORY_COLUMN].iloc[-1]), 4),
        } if len(observed) else None,
        "mean_last_12_bcfd": round(float(observed_tail[HISTORY_COLUMN].mean()), 4)
                             if len(observed) else None,
    }

    widths = band["width"]
    spread = {
        "definition": "max minus min across all nine contract scenarios, per month",
        "bcfd_by_month": {m: round(float(widths.loc[m]), 4) for m in months},
        "pct_of_base_by_month": {
            m: round(float(widths.loc[m] / band["base"].loc[m] * 100), 2) for m in months
        },
        "widest_month": str(widths.idxmax()),
        "narrowest_month": str(widths.idxmin()),
        "mean_bcfd": round(float(widths.mean()), 4),
        "mean_pct_of_base": round(float((widths / band["base"]).mean() * 100), 2),
        "drivers": {
            "p05_p95": "in-sample quantiles of the load regression's own residuals",
            "warm_cold": "a +/- 1 sd monthly temperature anomaly, sd measured on the "
                         "fitted window's own degree-day proxy",
            "high_low_production": "a +/- 1 sd month-on-month change in STEO Permian "
                                   "production, fed through the regression's production "
                                   "coefficient",
        },
        "weather_bcfd_by_month": {
            m: round(float(abs(wide["cold"].loc[m] - wide["warm"].loc[m])), 4)
            for m in months
        },
    }

    summary = {
        "component": COMPONENT,
        "node": NODE,
        "issued_at": today.isoformat(),
        "source_vintage": str(rows["source_vintage"].max()),
        "months": months,
        "units": "Bcf/d of natural gas burned for power generation",
        "footprint": "ERCOT Far West zone (Texas Permian) + New Mexico Permian counties",
        "base_bcfd": {m: round(float(band["base"].loc[m]), 4) for m in months},
        "scenario_spread": spread,
        "method": str(rows["method"].iloc[0]),
        "method_expanded": (
            f"Daily Far West zone load is fitted by OLS on the "
            f"{frame.attrs.get('chosen_candidate', 'both')!r} regressor set "
            f"({', '.join(forecast_module.CANDIDATES[frame.attrs.get('chosen_candidate', 'both')])}) "
            f"over {facts['fit_rows']} days ({facts['fit_window']}); forecast load is "
            f"converted to burn by a cheapest-first merit-order dispatch anchored at "
            f"CAPACITY_FACTOR_AT_REFERENCE_LOAD="
            f"{facts['capacity_factor_at_reference_load']} and scaled by "
            f"burn_scale={facts['burn_scale']}; New Mexico is added as a fixed monthly "
            f"climatological normal."
        ),
        "calibration": facts,
        "new_mexico": nm,
        "history": history_block,
        "validated": False,
        "validated_reason": _validated_reason(band, facts, nm, observed),
        "limits": _limits(band, facts, nm, observed, wide),
    }
    path.write_text(json.dumps(summary, indent=1, default=str) + "\n")
    return path


def _validated_reason(band, facts, nm, observed) -> str:
    return (
        "FALSE, and the published path is in sample at the only place that sets its "
        "level. THE LEVEL IS ONE SCALAR. `observed_burn_scale` is fitted against "
        f"{facts['calibration_year']}'s EIA-923 observed burn and nothing else, comes out "
        f"at {facts['burn_scale']:.4f} (the raw merit-order conversion is "
        f"{facts['raw_is_high_by_pct']:.1f}% high), and multiplies the capacity factor in "
        f"EVERY period and EVERY scenario. One year, one number, applied to all "
        f"{len(band)} delivery months -- so there is no period of this forecast whose "
        "level has been tested out of sample, and the single degree of freedom that "
        "matters most is the one with the least evidence behind it. "
        "THE BAND IS IN SAMPLE TOO: p05/p25/p75/p95 are quantiles of the load "
        f"regression's own residuals over the {facts['fit_rows']} fitted days, not "
        "interval scores from replayed origins, so they describe how well the line fits "
        "the days it was fitted on. "
        "AND THERE IS NOTHING INDEPENDENT TO CHECK IT AGAINST HERE. The only monthly "
        "burn history available to this chart is "
        f"{observed.attrs.get('provenance', {}).get(HISTORY_COLUMN, 'unknown')} -- "
        "balance_history builds the column by replaying this same model, so the forecast "
        "tracking the history is the model tracking itself and carries no information "
        f"about skill. On top of that, a mean {nm['mean_pct_of_base']:.1f}% of base is the "
        "New Mexico climatological normal, which is a constant per calendar month and was "
        "never forecast at all. No out-of-sample score, no benchmark comparison and no "
        "coverage test is computed by this component's publish step, and none should be "
        "inferred from the figure."
    )


def _limits(band, facts, nm, observed, wide) -> list[str]:
    # The widest monthly warm-to-cold gap, which is the same quantity
    # `scenario_spread.weather_bcfd_by_month` reports per month. Averaging over
    # the daily rows as well would dilute it and put two different numbers for
    # one thing in one file.
    weather = float((wide["cold"] - wide["warm"]).abs().max())
    limits = [
        f"The level is one scalar fitted on {facts['calibration_year']} and applied to "
        f"every period (burn_scale={facts['burn_scale']:.4f}). Any change in the Permian "
        f"generating fleet's efficiency, dispatch order or composition since that year is "
        f"invisible to this component.",
        f"A mean {nm['mean_pct_of_base']:.1f}% of base is New Mexico, entered as a fixed "
        f"monthly climatological normal with zero spread in all nine scenarios. New "
        f"Mexico load is not modelled, not forecast and cannot respond to weather, "
        f"production or anything else.",
        "No unit outages, maintenance, retirements or new build. The merit order and the "
        "fleet capacity are a static snapshot, so a plant going down or a new combined "
        "cycle coming online does not move the forecast.",
        "No electricity price, no gas price and therefore no coal-to-gas or "
        "gas-to-renewables switching: burn is driven by load through a fixed dispatch, "
        "so economics cannot reallocate it.",
        "No wind or solar forecast. Renewable output is only in the regression implicitly, "
        "through whatever seasonal and temperature structure it shares with load, so a "
        "low-wind week is not something this component can see coming.",
        f"Weather enters only as a +/- 1 sd monthly temperature anomaly on a degree-day "
        f"proxy, and the widest warm-to-cold gap it opens in any month is "
        f"{weather:.4f} Bcf/d. There is no "
        f"extreme-weather tail here: a Uri-class event is outside what the scenarios can "
        f"express.",
        "Monthly means only in this file and on the chart. The contract frame carries "
        "daily rows, but peak-hour burn, ramping and within-month shape are not "
        "published here and the merit order is applied to a monthly average load.",
        "The load series is the ERCOT archive (credential-free), not the live API, and "
        f"it ends at {facts['fit_window'].split('..')[1]}; nothing after that date has "
        "been seen by the fit.",
    ]
    if len(observed):
        gap = [
            str(p) for p in pd.period_range(
                pd.Period(str(observed["month"].iloc[-1]), freq="M") + 1,
                pd.Period(str(band.index[0]), freq="M") - 1,
                freq="M",
            )
        ]
        if gap:
            limits.append(
                f"The replayed history stops at {observed['month'].iloc[-1]} and the "
                f"forecast starts at {band.index[0]}, so {len(gap)} month(s) "
                f"({', '.join(gap)}) are neither reconstructed nor forecast here."
            )
    return limits


# --- the run ---------------------------------------------------------------

def run(today: date, out: str | Path = DEFAULT_OUT,
        *, calibration: str = CALIBRATION) -> dict[str, Path]:
    """Build the forecast once and write both artefacts from it."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)

    frame = forecast_module.forecast(today, calibration=calibration)
    wide = monthly_view(frame)
    chosen = frame.attrs.get("chosen_candidate", forecast_module.DEFAULT_CANDIDATE)
    facts = calibration_facts(today, chosen)
    nm = new_mexico_share(wide)
    observed = history([str(m) for m in wide.index], as_of=today)

    png = chart(wide, observed, out / "scenarios.png", nm=nm, facts=facts)
    summary = write_summary(out / "summary.json", frame, observed,
                            today=today, facts=facts, nm=nm)
    return {"chart": png, "summary": summary}


def _main() -> None:
    parser = argparse.ArgumentParser(
        description="Write the PowerBurn forecast's chart and summary.json."
    )
    parser.add_argument("--out", default=str(DEFAULT_OUT),
                        help=f"Output directory (default: {DEFAULT_OUT}).")
    parser.add_argument("--today", default=None,
                        help="Override today's date (YYYY-MM-DD), mainly for testing.")
    parser.add_argument("--calibration", default=CALIBRATION,
                        choices=list(forecast_module.CALIBRATIONS),
                        help=f"Burn calibration (default: {CALIBRATION}, which is what "
                             f"pricing/runs/power_observed.csv ships).")
    args = parser.parse_args()

    today = date.fromisoformat(args.today) if args.today else date.today()
    written = run(today, args.out, calibration=args.calibration)
    for name, path in written.items():
        print(f"Wrote {name}: {path}")


if __name__ == "__main__":
    _main()
