"""Publish the Supply forecast: one chart, one `summary.json`.

`forecast.py` emits contract rows and nothing a human reads. This module
adds the two artefacts a teammate can open without reading code: the
nine-scenario envelope per delivery month against the realised dry-gas
history it should be read beside, and a short account of what the component
says and what it does not know.

Every number written here is measured on the run that writes it. Nothing is
typed in: the base path, the spread, the history window, the vintage count,
the marketed-to-dry gap and the published-contract check are all read off
`forecast.forecast()`, `fetch` and `balance_history.monthly_balance()` at
call time. A measurement pasted into a string goes stale the next time the
STEO release rolls, and this repo has shipped stale published numbers before.

**The one hazard a reader must be told about.** `pricing/runs/supply.csv`
publishes MARKETED gas under the contract's `Supply` name. `forecast.py` is
now right -- `Supply` is marketed x `DRY_FACTOR` and `SupplyMarketed` carries
the raw STEO projection -- but the committed CSV predates that fix, so a
consumer joining to it is high on the supply side of the balance by the amount
`summary.json` reports in `published_contract_check`.
`published_contract_check` re-measures that gap on every run against the file
as it stands, rather than restating a number from when the defect was found,
and `summary.json` carries the result whether it is still broken or not.
"""
from __future__ import annotations

import argparse
import importlib.util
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

_SUPPLY_DIR = Path(__file__).resolve().parent
_PRICING_DIR = _SUPPLY_DIR.parent
for _path in (_SUPPLY_DIR, _PRICING_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import balance_history  # noqa: E402
import fetch  # noqa: E402


def _load_by_path(name: str, path: Path):
    """Load a module by file path, under a private name.

    `pricing/supply/forecast.py` and `pricing/demand/power/forecast.py` are
    both called `forecast`, and `balance_history` reaches the power one with a
    bare `import forecast` after putting its directory on `sys.path`. A bare
    `import forecast` here would win that race and hand `balance_history`
    Supply's module instead, which fails with a missing `history_for`. Loading
    under a private name leaves the bare name free for whoever wants it.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


forecast_module = _load_by_path("supply_forecast", _SUPPLY_DIR / "forecast.py")

COMPONENT = "Supply"
NODE = "permian"
HISTORY_COLUMN = "supply_dry"
HISTORY_MONTHS = 18
DEFAULT_OUT = _SUPPLY_DIR / "runs" / "forecast"
PUBLISHED_CONTRACT = _PRICING_DIR / "runs" / "supply.csv"

# The nine the contract asks every component for. Read off the frame rather
# than trusted, so a scenario that silently stopped being emitted shows up as
# a missing key instead of a quietly narrower envelope.
SCENARIOS = (
    "base", "p05", "p25", "p75", "p95",
    "high_production", "low_production", "warm", "cold",
)


# --- the data the two artefacts share --------------------------------------

def monthly_view(frame: pd.DataFrame, component: str = COMPONENT) -> pd.DataFrame:
    """The monthly slice of a contract frame, scenarios across the columns.

    Day rows are dropped: this is a monthly balance component and the daily
    rows exist for a consumer that needs them, not for a reader looking at a
    seven-month path. `bom` is kept and sits at its own calendar month, which
    is what it is -- the balance of the month the run was made in.
    """
    monthly = frame[
        (frame["component"] == component)
        & (frame["period_type"].isin(("bom", "month")))
    ]
    if monthly.empty:
        raise ValueError(
            f"no monthly {component!r} rows in the forecast frame; the chart "
            f"and the summary are both per delivery month, so there is "
            f"nothing to publish"
        )
    wide = monthly.pivot_table(
        index="period", columns="scenario", values="value", aggfunc="first"
    ).sort_index()
    missing = [s for s in SCENARIOS if s not in wide.columns]
    if missing:
        raise ValueError(
            f"{component!r} is missing scenarios {missing} -- the envelope is "
            f"the min and max across all nine, and one drawn from fewer is "
            f"narrower than the component's own claim"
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
    """Realised dry gas over the months before the forecast starts.

    The window is derived from the forecast's own first month and the panel's
    own coverage -- `monthly_balance` returns NaN past the last observation
    rather than refusing, so the end of history is found by dropping NaN, not
    by a date written into this file.
    """
    first = pd.Period(months[0], freq="M")
    start = (first - HISTORY_MONTHS).strftime("%Y-%m")
    end = (first - 1).strftime("%Y-%m")
    panel = balance_history.monthly_balance(start, end, as_of=as_of)
    observed = panel[["month", HISTORY_COLUMN]].dropna()
    observed.attrs = dict(panel.attrs)
    return observed


# --- the chart -------------------------------------------------------------
# Palette and axis treatment follow pricing/waha_price/src/publish.py, so the
# components' figures read as one set.

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
MUTED = "#52514e"
GRID = "#e5e4e0"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]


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
    marketed: pd.DataFrame | None = None,
    published_check: dict | None = None,
) -> Path:
    """The nine-scenario envelope per delivery month, against realised history.

    History and forecast are drawn as two separate lines on one time axis, so
    the months between the last observation and the first forecast month show
    as the gap they are rather than being bridged by a segment no one measured.

    The envelope is the min and max across all nine scenarios, not a
    confidence interval. For this component it is asymmetric and sits mostly
    ABOVE base, because it is built from the empirical revision error of past
    STEO vintages and STEO has under-projected the Permian at every horizon.
    The chart says so rather than letting a reader read it as a symmetric
    uncertainty band.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    band = envelope(wide)
    months = [str(m) for m in band.index]
    fx = _stamp(months)
    hx = _stamp([str(m) for m in observed["month"]])
    hy = observed[HISTORY_COLUMN].to_numpy(dtype=float)

    figure, axis = plt.subplots(figsize=(12.0, 6.6), facecolor=SURFACE)

    axis.fill_between(fx, band["low"], band["high"], color=SERIES[0], alpha=0.18,
                      linewidth=0, label="nine-scenario envelope (min-max)")
    axis.fill_between(fx, band["p25"], band["p75"], color=SERIES[0], alpha=0.34,
                      linewidth=0, label="p25-p75")
    axis.plot(fx, band["base"], color=SERIES[0], linewidth=2.4, marker="o",
              markersize=5, markeredgecolor=SURFACE, markeredgewidth=1.0,
              label="base -- ships as the contract's base scenario", zorder=4)
    if marketed is not None and len(marketed):
        axis.plot(_stamp([str(m) for m in marketed.index]), marketed["base"],
                  color=SERIES[1], linewidth=1.6, linestyle="--",
                  label="SupplyMarketed base -- wet gas, as STEO publishes it",
                  zorder=3)
    if len(hx):
        axis.plot(hx, hy, color=INK, linewidth=2.2, marker="s", markersize=4,
                  markeredgecolor=SURFACE, markeredgewidth=1.0,
                  label="realised dry gas (observed)", zorder=5)
        boundary = (hx[-1] + fx[0]) / 2.0
        axis.axvline(boundary, color=MUTED, linewidth=1, linestyle=":")
        axis.annotate("last observation | forecast", (boundary, axis.get_ylim()[0]),
                      xytext=(4, 6), textcoords="offset points", color=MUTED,
                      fontsize=8, rotation=90, va="bottom")

    above = int((band["high"] > band["base"]).sum())
    title = (
        f"Permian DRY gas supply, {months[0]} to {months[-1]}: base "
        f"{band['base'].iloc[0]:.2f} to {band['base'].iloc[-1]:.2f} Bcf/d\n"
        f"The envelope is STEO's own revision error, not a symmetric band: it reaches "
        f"ABOVE base in {above} of {len(months)} months"
    )
    _style(axis, title, "Bcf/d (dry gas)")

    ticks = list(hx) + list(fx)
    labels = [str(m) for m in observed["month"]] + months
    step = 1 if len(ticks) <= 20 else 2
    axis.set_xticks(ticks[::step])
    axis.set_xticklabels(labels[::step], rotation=45, ha="right")
    axis.legend(frameon=False, fontsize=8.5, labelcolor=MUTED, loc="upper left",
                handlelength=1.6, ncol=2)

    note = (
        "Envelope = min/max across base, p05, p25, p75, p95, high_production, "
        "low_production, warm, cold. warm/cold repeat base: this component has "
        "no weather view. The envelope sits above base because the empirical revision "
        "error of past STEO vintages is negative at every horizon -- STEO has "
        "under-projected the Permian."
    )
    if published_check and published_check.get("publishes_marketed_as_supply"):
        relative = Path(published_check["file"]).relative_to(_PRICING_DIR.parent)
        note += (
            f" WARNING: {relative} still publishes MARKETED gas under the name "
            f"`Supply` -- {published_check['published_bcfd']:.3f} Bcf/d for "
            f"{published_check['period']} where dry is {published_check['dry_bcfd']:.3f}. "
            f"This chart is dry; that file is not."
        )
    figure.text(0.012, 0.012, textwrap.fill(note, 128), color=MUTED, fontsize=8,
                va="bottom")
    figure.tight_layout(rect=(0, 0.085, 1, 1))
    figure.savefig(path, dpi=160, facecolor=SURFACE)
    plt.close(figure)
    return path


# --- the summary -----------------------------------------------------------

def published_contract_check(dry: pd.DataFrame,
                             contract_path: str | Path = PUBLISHED_CONTRACT) -> dict:
    """Re-measure the known `runs/supply.csv` defect against the live file.

    The committed contract CSV carries MARKETED gas under the `Supply` name.
    That is recorded elsewhere as a defect; the point of measuring it here is
    that `summary.json` must not repeat the published number as dry, and must
    not assert the defect from memory either. The check compares the file's
    own `Supply` base against this run's dry base on a month they share and
    reports the ratio it finds, so the finding survives the file being fixed.
    """
    contract_path = Path(contract_path)
    if not contract_path.exists():
        return {"file": str(contract_path), "status": "absent"}

    published = pd.read_csv(contract_path)
    rows = published[
        (published["component"] == COMPONENT)
        & (published["scenario"] == "base")
        & (published["period_type"] == "month")
    ].set_index("period")
    shared = [p for p in dry.index.astype(str) if p in rows.index]
    if not shared:
        return {"file": str(contract_path), "status": "no shared month"}

    period = shared[0]
    published_value = float(rows.loc[period, "value"])
    dry_value = float(dry.loc[period, "base"])
    ratio = published_value / dry_value
    # The published figure is marketed if it sits at the dry figure divided by
    # DRY_FACTOR. 1% either side allows for the release having rolled between
    # the two runs without letting a genuine dry number read as marketed.
    marketed_ratio = 1.0 / fetch.DRY_FACTOR
    return {
        "file": str(contract_path),
        "status": "read",
        "period": period,
        "published_bcfd": round(published_value, 4),
        "dry_bcfd": round(dry_value, 4),
        "ratio_published_over_dry": round(ratio, 4),
        "dry_factor": fetch.DRY_FACTOR,
        "marketed_over_dry_ratio": round(marketed_ratio, 4),
        "publishes_marketed_as_supply": abs(ratio - marketed_ratio) < 0.01 * marketed_ratio,
        "note": (
            "The ratio is measured on this run, not quoted. If "
            "`publishes_marketed_as_supply` is true the file's `Supply` column is "
            "wet gas and a consumer joining to it is high on supply by "
            f"{(marketed_ratio - 1) * 100:.1f}%; forecast.py itself is correct and "
            "emits dry under `Supply` and marketed under `SupplyMarketed`."
        ),
    }


def write_summary(
    path: str | Path,
    frame: pd.DataFrame,
    observed: pd.DataFrame,
    *,
    today: date,
    published_check: dict | None = None,
) -> Path:
    """Write `summary.json` -- what the component says, and what it cannot see.

    `validated` is FALSE and the reason is built from the run. This component
    has no out-of-sample score of its own because it does not forecast: `base`
    is the current STEO release's projection taken unchanged, so the only
    thing that could be validated is EIA's model, not this one. What IS
    measured here is the band, and the band is in sample -- the empirical
    quantiles of past vintages' revision errors against the current release's
    own (already revised) history.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    dry = monthly_view(frame, COMPONENT)
    band = envelope(dry)
    months = [str(m) for m in band.index]
    release = fetch.current_release(today)
    meta = fetch.release_metadata(release)
    vintages = fetch.permian_vintages(today)
    band_vintages = [v for v in vintages if v != release]

    observed_tail = observed.tail(min(12, len(observed)))
    history_block = {
        "source": "pricing/balance_history.py monthly_balance()",
        "column": HISTORY_COLUMN,
        "provenance": observed.attrs.get("provenance", {}).get(HISTORY_COLUMN, "unknown"),
        "months": f"{observed['month'].iloc[0]}..{observed['month'].iloc[-1]}"
                  if len(observed) else None,
        "observations": int(len(observed)),
        "last_observed": {
            "month": str(observed["month"].iloc[-1]),
            "bcfd": round(float(observed[HISTORY_COLUMN].iloc[-1]), 4),
        } if len(observed) else None,
        "mean_last_12_bcfd": round(float(observed_tail[HISTORY_COLUMN].mean()), 4)
                             if len(observed) else None,
        "gap_months_between_history_and_forecast": [
            str(p) for p in pd.period_range(
                pd.Period(str(observed["month"].iloc[-1]), freq="M") + 1,
                pd.Period(months[0], freq="M") - 1,
                freq="M",
            )
        ] if len(observed) else None,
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
        "asymmetry": {
            "note": "The band is the revision error of past STEO vintages, which "
                    "ran LOW at every horizon, so it is not centred on base.",
            "months_with_envelope_top_above_base": int((band["high"] > band["base"]).sum()),
            "months_with_envelope_floor_above_base": int((band["low"] > band["base"]).sum()),
            "mean_bcfd_above_base": round(float((band["high"] - band["base"]).mean()), 4),
            "mean_bcfd_below_base": round(float((band["base"] - band["low"]).mean()), 4),
        },
    }

    marketed = monthly_view(frame, "SupplyMarketed")
    summary = {
        "component": COMPONENT,
        "components": sorted(frame["component"].unique().tolist()),
        "node": NODE,
        "issued_at": today.isoformat(),
        "source_vintage": meta["as_of"].isoformat(),
        "steo_release": release,
        "months": months,
        "units": "Bcf/d of dry gas",
        "base_bcfd": {m: round(float(band["base"].loc[m]), 4) for m in months},
        "scenario_spread": spread,
        "method": (
            f"base = EIA STEO {release} Permian marketed-gas projection (series "
            f"{fetch.MARKETED_GAS}) x DRY_FACTOR {fetch.DRY_FACTOR}; the p05/p25/p75/p95 "
            f"band is the empirical by-horizon quantiles of the relative revision error "
            f"(projected - actual)/actual measured across {len(band_vintages)} prior "
            f"Permian vintages ({band_vintages[0]}..{band_vintages[-1]}) against this "
            f"release's own history, inverted to a band on the ACTUAL; "
            f"high_production/low_production clamp to base; warm/cold repeat base."
        ),
        "inputs": {
            "vintages_available": len(vintages),
            "vintages_in_band": len(band_vintages),
            "first_permian_release": fetch.FIRST_PERMIAN_RELEASE,
            "last_historical_month": str(meta["last_historical_month"]),
            "dry_factor": fetch.DRY_FACTOR,
            "marketed_base_bcfd": {
                m: round(float(marketed["base"].loc[m]), 4) for m in months
            },
        },
        "history": history_block,
        "published_contract_check": published_check or published_contract_check(dry),
        "validated": False,
        "validated_reason": _validated_reason(band, meta, band_vintages, observed),
        "limits": _limits(dry, band, observed),
    }
    path.write_text(json.dumps(summary, indent=1, default=str) + "\n")
    return path


def _validated_reason(band, meta, band_vintages, observed) -> str:
    last_historical = pd.Period(str(meta["last_historical_month"]), freq="M")
    first_forecast = pd.Period(str(band.index[0]), freq="M")
    horizon = (first_forecast.year - last_historical.year) * 12 + (
        first_forecast.month - last_historical.month
    )
    return (
        "FALSE, and the component does not have a forecast to validate. `base` is the "
        f"EIA STEO {meta['as_of'].isoformat()} release's own Permian projection taken "
        f"UNCHANGED and multiplied by a fixed scalar, so there is no model here whose "
        f"skill could be scored -- scoring it would be scoring EIA's model, and nothing "
        f"in this component would change on the result. "
        "WHAT IS MEASURED IS THE BAND, AND THE MEASUREMENT IS IN SAMPLE. The spread "
        f"comes from {len(band_vintages)} prior STEO vintages scored against the CURRENT "
        "release's history, which is itself a revised series those vintages have already "
        "been partly reconciled to; no origin was held out and no forecast was replayed "
        "against the data its own origin could read, so the quantiles are an in-sample "
        "description of past revisions rather than a tested interval. "
        "THE BAND IS ALSO DIRECTIONAL RATHER THAN SYMMETRIC: the measured revision error "
        "is negative at every horizon (STEO under-projected the Permian), so the envelope "
        f"reaches a mean {float((band['high'] - band['base']).mean()):.3f} Bcf/d above base "
        f"against {float((band['base'] - band['low']).mean()):.3f} Bcf/d below it, and "
        f"anyone reading it as a +/- interval is reading it wrong. "
        f"The nearest delivery month is {horizon} month(s) past the release's last "
        f"historical month ({last_historical}), and the realised panel on this chart ends "
        f"at {observed['month'].iloc[-1] if len(observed) else 'nothing'}, so no month on "
        "the forecast side has been scored against anything."
    )


def _limits(wide, band, observed) -> list[str]:
    """What the component does NOT know. Figures measured, not quoted."""
    weather_spread = float((wide["warm"] - wide["cold"]).abs().max())
    limits = [
        "No skill measurement of any kind. `base` is EIA's projection passed through, "
        "so there is no out-of-sample score, no benchmark comparison and no backtest in "
        "this component -- not a poor score, an absent one.",
        f"DRY_FACTOR {fetch.DRY_FACTOR} is one fixed marketed-to-dry scalar applied to "
        f"every month and every scenario. Permian NGL extraction and shrinkage move with "
        f"processing capacity and liquids economics; this component has no view on either "
        f"and would not notice the factor drifting.",
        f"No weather sensitivity. The widest warm-to-cold gap across all months is "
        f"{weather_spread:.3f} Bcf/d, because those two scenarios repeat base, so a "
        f"freeze-off is outside what this component can express -- and freeze-offs are "
        f"the largest short-horizon moves in Permian dry gas.",
        "No well-level, rig or completion information: no DUC inventory, no decline "
        "curves, no gas-oil ratio, no takeaway or processing constraint. If a pipeline "
        "or a cryo train goes down the forecast does not move.",
        f"The band is fitted on {fetch.FIRST_PERMIAN_RELEASE} onward because that is the "
        f"first release with a Permian breakout, so it has never seen a Permian supply "
        f"shock older than that -- no 2021 Uri, no 2020 shut-ins.",
        "The revision-error band assumes past STEO revisions describe future ones. A "
        "change in EIA's own methodology would invalidate the band without changing a "
        "single input this component reads.",
        "Monthly resolution only on the chart and in this file. The contract frame does "
        "carry daily rows, but they are the monthly path repeated -- there is no "
        "within-month shape here.",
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
                f"Realised dry gas on the chart stops at {observed['month'].iloc[-1]} and "
                f"the forecast starts at {band.index[0]}, so {len(gap)} month(s) "
                f"({', '.join(gap)}) are neither observed nor forecast here."
            )
    return limits


# --- the run ---------------------------------------------------------------

def run(today: date, out: str | Path = DEFAULT_OUT) -> dict[str, Path]:
    """Build the forecast once and write both artefacts from it."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)

    frame = forecast_module.forecast(today)
    dry = monthly_view(frame, COMPONENT)
    marketed = monthly_view(frame, "SupplyMarketed")
    observed = history([str(m) for m in dry.index], as_of=today)
    check = published_contract_check(dry)

    png = chart(dry, observed, out / "scenarios.png",
                marketed=marketed, published_check=check)
    summary = write_summary(out / "summary.json", frame, observed,
                            today=today, published_check=check)
    return {"chart": png, "summary": summary}


def _main() -> None:
    parser = argparse.ArgumentParser(
        description="Write the Supply forecast's chart and summary.json."
    )
    parser.add_argument("--out", default=str(DEFAULT_OUT),
                        help=f"Output directory (default: {DEFAULT_OUT}).")
    parser.add_argument("--today", default=None,
                        help="Override today's date (YYYY-MM-DD), mainly for testing.")
    args = parser.parse_args()

    today = date.fromisoformat(args.today) if args.today else date.today()
    written = run(today, args.out)
    for name, path in written.items():
        print(f"Wrote {name}: {path}")


if __name__ == "__main__":
    _main()
