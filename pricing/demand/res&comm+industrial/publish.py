"""What this component says, as a chart and a summary a reader can check.

The model already publishes contract rows (`pricing/runs/demand.csv`, four
components x nine scenarios x the bom + 6 month + 14 day horizon) and nothing
else. A consumer who wanted to know whether the forecast was plausible had to
read `model/permian/` to find out. This module writes the two files that
answer that without reading code: `runs/forecast/rci_fielduse.png` and
`runs/forecast/summary.json`.

EVERY NUMBER IN THE SUMMARY AND IN THE CHART TITLES IS MEASURED HERE, AT RUN
TIME, from the contract file and the history the model was fitted on. None is
written down. The repo has been bitten by the opposite -- a published string
that was a transcript of an older run and kept reporting its figures after the
inputs moved -- so `_limits()` and `_validated_reason()` take the frames and
compute, and `pricing/tests/test_hardcoded_quantities.py` scans for the
failure mode.

WHAT THE CHART IS FOR
---------------------
The top panel is the total this component publishes. The bottom panel is the
composition, stacked, because the composition is the thing most likely to be
misread: field use is roughly four fifths of this component and is
**mechanically a fraction of production** (measured RRC lease fuel plus
`PLANT_FUEL_RATE x production`), not an independent weather-driven demand. A
reader who takes the total for "Permian heating and industrial load" will be
wrong by that much, so the measured share goes in the figure title.

AND THE BALANCE DOES NOT CONSUME THE TOTAL AS DEMAND. Only Residential,
Commercial and Industrial are pipeline deliveries. Field use is lease fuel
burned at the wellhead and plant fuel burned inside the processing plant, so
it never reaches a pipeline: `balance.py` deducts it from marketed production
before the marketed-to-dry shrink rather than subtracting it as demand. That
is why the bottom panel matters more than the top one -- the top one is a sum
of two things the balance uses on opposite sides of the identity.

The realised history and the forward are drawn on a real date axis rather than
on evenly spaced positions. There is a gap between the last observed month and
the first forecast period -- EIA state deliveries land with a lag -- and even
spacing would hide it. The gap is also counted into the summary.

WHAT `validated` CAN HONESTLY SAY
--------------------------------
Nothing in this run scores the forecast: its months have not happened. So
`validated` is False, and the reason reports what this run CAN measure --
the width of the published band against the dispersion of realised
month-to-month changes, and the warm/cold spread against the realised
seasonal swing. A band narrower than the series' own month-to-month movement
is not a 90% interval whatever it is labelled, and that comparison is
available without waiting for the delivery months.
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

COMPONENT_DIR = Path(__file__).resolve().parent
MODEL_DIR = COMPONENT_DIR / "model"
PRICING_DIR = COMPONENT_DIR.parents[1]

# `model/permian` is a real package using relative imports, so its PARENT
# goes on sys.path and it is imported by name. Same bootstrap as
# `pricing/balance_history._rci_history`.
for _dir in (MODEL_DIR, PRICING_DIR):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))

#: The contract's name for each native component. `config.COMPONENTS` spells
#: field use with a space; the contract does not.
CONTRACT_NAME: dict[str, str] = {
    "Residential": "Residential",
    "Commercial": "Commercial",
    "Industrial": "Industrial",
    "Field Use": "FieldUse",
}

#: Drawn bottom-to-top in the stack, largest first, so the band a reader's
#: eye lands on is the one that carries the volume.
STACK_ORDER: tuple[str, ...] = ("FieldUse", "Industrial", "Commercial", "Residential")

#: The default forward contract file: the rows this component publishes.
DEFAULT_CONTRACT = PRICING_DIR / "runs" / "demand.csv"

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
MUTED = "#52514e"
GRID = "#e5e4e0"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]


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
        axis.set_title(title, color=INK, fontsize=10.5, loc="left", pad=9)
    if ylabel:
        axis.set_ylabel(ylabel, color=MUTED, fontsize=9)
    return axis


# --- the two frames everything else is measured from -----------------------


def observed(months: int | None = None) -> pd.DataFrame:
    """Realised Bcf/d per contract component, month-start index.

    `permian.history()` returns one series per `(component, state)`. The
    states are summed **skipping missing months**, which is what
    `balance_history.rci` and `balance_history.field_use` do and therefore
    what every fit in the project has been scored against. It is not free: New Mexico's EIA
    deliveries end earlier than Texas's, so the most recent months of
    Residential, Commercial and Industrial are Texas-only and step DOWN for
    that reason rather than for a physical one. `state_coverage` measures it
    and `_limits` publishes it.
    """
    import permian.history as rci  # noqa: PLC0415 -- after the sys.path bootstrap

    raw = rci.history()
    columns = {}
    for native, name in CONTRACT_NAME.items():
        parts = [series for (component, _state), series in raw.items()
                 if component == native]
        if not parts:
            raise ValueError(f"permian.history() has no series for {native!r}")
        columns[name] = pd.concat(parts, axis=1).sum(axis=1, min_count=1)
    frame = pd.DataFrame(columns).sort_index()
    frame = frame.dropna(how="all")
    frame["total"] = frame[list(CONTRACT_NAME.values())].sum(axis=1, min_count=1)
    return frame if months is None else frame.tail(months)


def state_coverage() -> dict[str, dict[str, str]]:
    """Last observed month per `(component, state)`, as a plain dict.

    Published because the ragged right edge of the history is the least
    obvious thing about this component's realised series.
    """
    import permian.history as rci  # noqa: PLC0415

    out: dict[str, dict[str, str]] = {}
    for (native, state), series in rci.history().items():
        clean = series.dropna()
        if not len(clean):
            continue
        out.setdefault(CONTRACT_NAME.get(native, native), {})[state] = (
            f"{clean.index.max():%Y-%m}"
        )
    return out


def forward(path: str | Path = DEFAULT_CONTRACT) -> pd.DataFrame:
    """The published forward, one row per period and scenario, Bcf/d.

    Columns are the four contract components plus `total`; the index is
    `(period, period_type)`. Only the monthly rows are kept -- the 14 daily
    rows repeat their owning month by construction, so charting them would
    draw a step that is an artifact of the contract shape and not a view.
    """
    rows = pd.read_csv(path)
    wanted = set(CONTRACT_NAME.values())
    rows = rows[rows["component"].isin(wanted)]
    if rows.empty:
        raise ValueError(
            f"{path} carries none of {sorted(wanted)} -- this is not the "
            "demand contract file"
        )
    rows = rows[rows["period_type"].isin(("bom", "month"))]
    wide = rows.pivot_table(
        index=["period", "period_type", "scenario"],
        columns="component", values="value", aggfunc="sum",
    )
    missing = sorted(wanted - set(wide.columns))
    if missing:
        raise ValueError(f"{path} is missing component(s) {missing}")
    wide["total"] = wide[sorted(wanted)].sum(axis=1)
    wide = wide.reset_index()
    wide["month"] = pd.to_datetime(wide["period"].str[:7] + "-01")
    wide = wide.sort_values(["month", "scenario"]).reset_index(drop=True)
    # Carried off the file rather than off the clock. `contract.require_fresh`
    # reads `source_vintage`, and it is the newest INPUT observation date --
    # writing the run date into it reports stale inputs as same-day fresh.
    wide.attrs["source_vintage"] = sorted(set(rows["source_vintage"]))[-1]
    wide.attrs["issued_at"] = sorted(set(rows["issued_at"]))[-1]
    return wide


def _band(fwd: pd.DataFrame, column: str = "total") -> pd.DataFrame:
    """Per month: the base, and the min/max across the nine scenarios."""
    grouped = fwd.groupby("month")
    base = fwd[fwd.scenario == "base"].set_index("month")[column]
    band = pd.DataFrame({
        "base": base,
        "low": grouped[column].min(),
        "high": grouped[column].max(),
        "period": fwd.drop_duplicates("month").set_index("month")["period"],
        "period_type": fwd.drop_duplicates("month").set_index("month")["period_type"],
    })
    band["width"] = band["high"] - band["low"]
    return band


# --- the chart -------------------------------------------------------------


def chart(fwd: pd.DataFrame, hist: pd.DataFrame, path: str | Path) -> Path:
    """One figure: the total with its nine-scenario envelope, and the mix.

    `fwd` is `forward()`, `hist` is `observed()`. Both are already in Bcf/d
    on month-start dates, and the x axis is those dates, so the gap between
    the last observed month and the first published period is visible
    instead of being closed by even spacing.
    """
    path = Path(path)
    band = _band(fwd)
    share = _field_use_share(fwd)

    figure, (top, bottom) = plt.subplots(
        2, 1, figsize=(11.0, 7.6), facecolor=SURFACE, sharex=True,
        gridspec_kw={"height_ratios": [1.25, 1.0]},
    )

    top.fill_between(band.index, band["low"], band["high"], color=SERIES[0],
                     alpha=0.22, linewidth=0,
                     label="nine-scenario envelope (min-max)")
    top.plot(band.index, band["base"], color=SERIES[0], linewidth=2.2,
             marker="o", markersize=5, markeredgecolor=SURFACE,
             markeredgewidth=1.0, label="published base", zorder=4)
    top.plot(hist.index, hist["total"], color=INK, linewidth=2.0, marker="s",
             markersize=3, markeredgecolor=SURFACE, markeredgewidth=0.8,
             label="realised (EIA deliveries + measured fuel)", zorder=5)
    # The join between the two is dotted, because the months in it are
    # neither observed nor forecast.
    gap = _reporting_gap(fwd, hist)
    if gap["months"]:
        top.plot(
            [hist.index.max(), band.index.min()],
            [float(hist["total"].iloc[-1]), float(band["base"].iloc[0])],
            color=MUTED, linewidth=1.0, linestyle=":", zorder=3,
        )
        # Bottom right: the one corner of this panel that no series reaches.
        top.annotate(
            f"{gap['months']} month(s) neither observed nor published: "
            f"{', '.join(gap['periods'])} -- the dotted join spans them",
            (0.995, 0.03), xycoords="axes fraction", ha="right", va="bottom",
            color=MUTED, fontsize=8,
        )
    _style(
        top,
        f"Permian R/C/I + field use, Bcf/d -- FIELD USE IS "
        f"{share['base_share']:.0%} OF THE FORWARD BASE and is a fraction of "
        f"production, not weather-driven demand",
        "Bcf/d",
    )
    top.legend(frameon=False, fontsize=8.5, labelcolor=MUTED, loc="upper left",
               handlelength=1.4, ncol=3)

    stack_hist = [hist[name].fillna(0.0).to_numpy() for name in STACK_ORDER]
    base_rows = fwd[fwd.scenario == "base"].set_index("month")
    stack_fore = [base_rows[name].to_numpy() for name in STACK_ORDER]
    colours = [SERIES[2], SERIES[1], SERIES[3], SERIES[4]]
    bottom.stackplot(hist.index, *stack_hist, colors=colours, alpha=0.75,
                     labels=[f"{n} (realised)" for n in STACK_ORDER],
                     edgecolor=SURFACE, linewidth=0.3)
    bottom.stackplot(base_rows.index, *stack_fore, colors=colours, alpha=0.45,
                     edgecolor=SURFACE, linewidth=0.3)
    bottom.axvline(hist.index.max(), color=MUTED, linewidth=1, linestyle=":")
    bottom.annotate("last observed month", (hist.index.max(), 0),
                    xytext=(4, 6), textcoords="offset points", color=MUTED,
                    fontsize=8)
    _style(
        bottom,
        "By component, stacked -- realised solid, forward base paler. "
        f"Residential + Commercial are {share['res_comm_share']:.1%} of base",
        "Bcf/d",
    )
    bottom.legend(frameon=False, fontsize=8.5, labelcolor=MUTED,
                  loc="upper left", handlelength=1.2, ncol=4)

    figure.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=150, facecolor=SURFACE)
    plt.close(figure)
    return path


# --- the measurements the summary is built from ----------------------------


def _field_use_share(fwd: pd.DataFrame) -> dict:
    """Field use, and R+C, as a share of the forward base total."""
    base = fwd[fwd.scenario == "base"]
    total = float(base["total"].sum())
    return {
        "base_share": float(base["FieldUse"].sum()) / total,
        "res_comm_share": float(
            base["Residential"].sum() + base["Commercial"].sum()
        ) / total,
        "industrial_share": float(base["Industrial"].sum()) / total,
    }


def _reporting_gap(fwd: pd.DataFrame, hist: pd.DataFrame) -> dict:
    """Months between the last observed month and the first published one."""
    last = pd.Period(hist.index.max(), freq="M")
    first = pd.Period(fwd["month"].min(), freq="M")
    periods = pd.period_range(last + 1, first - 1, freq="M")
    return {"months": len(periods), "periods": [str(p) for p in periods],
            "last_observed": str(last), "first_published": str(first)}


def _repeats_base(fwd: pd.DataFrame) -> list[str]:
    """Scenarios whose total equals base in every published month.

    Measured rather than asserted. `forecast.to_contract` repeats base for
    the two production cases today, and if that ever changes this stops
    saying so on its own.
    """
    base = fwd[fwd.scenario == "base"].set_index("month")["total"]
    out = []
    for scenario, group in fwd.groupby("scenario"):
        if scenario == "base":
            continue
        values = group.set_index("month")["total"].reindex(base.index)
        if np.allclose(values.to_numpy(), base.to_numpy(), atol=1e-9):
            out.append(scenario)
    return sorted(out)


def _realised_dispersion(hist: pd.DataFrame, months: int = 36) -> dict:
    """How much the realised total actually moves, Bcf/d.

    Two numbers, because the band has to be read against both: the standard
    deviation of month-on-month CHANGES, and the within-year peak-to-trough
    swing. A band narrower than either is not covering the movement it is
    supposed to cover.
    """
    total = hist["total"].dropna().tail(months)
    changes = total.diff().dropna()
    by_year = total.groupby(total.index.year)
    swings = (by_year.max() - by_year.min()).dropna()
    return {
        "months_scored": int(len(total)),
        "sd_of_monthly_change_bcf_d": round(float(changes.std()), 4),
        "mean_abs_monthly_change_bcf_d": round(float(changes.abs().mean()), 4),
        "mean_within_year_swing_bcf_d": round(float(swings.mean()), 4),
    }


def _validated_reason(fwd: pd.DataFrame, hist: pd.DataFrame) -> str:
    """Why `validated` is False, with this run's own numbers in it."""
    band = _band(fwd)
    moved = _realised_dispersion(hist)
    width = float(band["width"].mean())
    swing = moved["mean_within_year_swing_bcf_d"]
    change = moved["sd_of_monthly_change_bcf_d"]
    verdict = (
        "NARROWER than" if width < change else
        "wider than" if width > swing else "between"
    )
    repeats = _repeats_base(fwd)
    return (
        "FALSE. NOTHING IN THIS RUN SCORES THE FORECAST: its periods "
        f"({band['period'].iloc[0]}..{band['period'].iloc[-1]}) have not "
        "happened, and this component keeps no point-in-time archive of its "
        "EIA inputs, so it cannot replay an origin either -- every backtest "
        "origin would see today's revisions. What this run CAN measure is "
        "the published band against the movement of the series it is "
        f"forecasting. The nine-scenario envelope averages {width:.3f} Bcf/d "
        f"wide over {len(band)} published period(s). The realised total over "
        f"the last {moved['months_scored']} observed months has a "
        f"month-on-month change sd of {change:.3f} Bcf/d and a mean "
        f"within-year peak-to-trough swing of {swing:.3f} Bcf/d, so the band "
        f"is {verdict} the movement it has to cover. "
        + (
            f"{len(repeats)} of the nine scenarios are identical to base in "
            f"every published month ({', '.join(repeats)}), so the envelope "
            "is narrower than nine distinct views would make it. "
            if repeats else
            "All nine scenarios differ from base somewhere in the horizon. "
        )
        + "The model's own README is the other half of the answer and is not "
        "rewritten here: Residential and Commercial do not beat a "
        "seasonal-naive forecast, and Industrial and Field Use track "
        "drilling activity with no rig, price or production driver in the "
        "regression."
    )


def _limits(fwd: pd.DataFrame, hist: pd.DataFrame) -> list[str]:
    """What this component does NOT know. Every figure measured above."""
    import permian.config as cfg  # noqa: PLC0415

    share = _field_use_share(fwd)
    gap = _reporting_gap(fwd, hist)
    coverage = state_coverage()
    repeats = _repeats_base(fwd)
    ragged = sorted(
        f"{name} {state} ends {month}"
        for name, states in coverage.items()
        for state, month in states.items()
        if month != max(m for s in coverage.values() for m in s.values())
    )
    return [
        f"Field use is {share['base_share']:.1%} of the forward base total "
        "and is NOT a demand driver: it is measured RRC lease fuel plus "
        f"PLANT_FUEL_RATE ({cfg.PLANT_FUEL_RATE:.5f}) x production, so it is "
        "mechanically a fraction of supply. Carried here as exogenous "
        "demand, it can drift inconsistent with the supply component; "
        "deriving it from the supply forecast is the fix, and has not been "
        "done.",
        "No weather or price feedback on the big piece. The warm/cold "
        "scenarios replay past weather years, which moves Residential and "
        f"Commercial -- together {share['res_comm_share']:.1%} of the base "
        "total. Nothing in the model makes field use or industrial respond "
        "to weather, to the gas price, or to rig count.",
        (
            f"No production view: {', '.join(repeats)} are identical to base "
            "in every published month, so a supply surprise does not move "
            "this component at all."
            if repeats else
            "Every scenario differs from base somewhere in the horizon."
        ),
        "The Permian share of state deliveries is an ASSUMPTION, not a "
        "measurement: Residential/Commercial/Industrial are EIA state "
        f"totals x {cfg.SHARE} (permian/config.py). An error in those "
        "shares scales this component's R/C/I straight through.",
        f"The realised series has a ragged right edge -- {'; '.join(ragged)} "
        "-- so the most recent observed months are missing those "
        "state-sector pairs and step down for a reporting reason, not a "
        "physical one.",
        f"{gap['months']} month(s) are neither observed nor published "
        f"({', '.join(gap['periods']) or 'none'}): the history ends "
        f"{gap['last_observed']} and the contract starts "
        f"{gap['first_published']}.",
        "No daily resolution. The contract's 14 day rows repeat their owning "
        "month, so this component has no view of a cold snap inside a month, "
        "which is where residential gas demand actually happens.",
        "The nine-scenario envelope is summed component by component, so "
        "p05 of the total is the sum of four p05s. That assumes the four "
        "sectors miss in the same direction at once, which widens the tails "
        "against any real diversification between them.",
    ]


def summary(fwd: pd.DataFrame, hist: pd.DataFrame, path: str | Path | None = None,
            issued_at=None) -> dict:
    """The component's own account of itself, as the dict that gets written."""
    band = _band(fwd)
    body = {
        "component": "Residential + Commercial + Industrial + FieldUse",
        "components": list(CONTRACT_NAME.values()),
        "node": "permian",
        "issued_at": str(issued_at or datetime.date.today()),
        "contract_issued_at": fwd.attrs.get("issued_at"),
        "source_vintage": fwd.attrs.get("source_vintage"),
        "months": [str(p) for p in band["period"]],
        "period_types": [str(t) for t in band["period_type"]],
        "last_observed_month": _reporting_gap(fwd, hist)["last_observed"],
        "base_bcf_d": {
            "total": {str(p): round(float(v), 4)
                      for p, v in zip(band["period"], band["base"])},
            **{
                name: {
                    str(row.period): round(float(row[name]), 4)
                    for _, row in fwd[fwd.scenario == "base"].iterrows()
                }
                for name in CONTRACT_NAME.values()
            },
        },
        "scenario_spread_bcf_d": {
            "per_period": {
                str(row.period): {
                    "low": round(float(row.low), 4),
                    "high": round(float(row.high), 4),
                    "width": round(float(row.width), 4),
                }
                for _, row in band.iterrows()
            },
            "mean_width": round(float(band["width"].mean()), 4),
            "widest_period": str(band["width"].idxmax().strftime("%Y-%m")),
            "scenarios_identical_to_base": _repeats_base(fwd),
        },
        "realised_movement_bcf_d": _realised_dispersion(hist),
        "composition_share_of_base": {
            key: round(value, 4) for key, value in _field_use_share(fwd).items()
        },
        "state_history_ends": state_coverage(),
        "method": (
            "Per state and sector: regression on month-of-year, Midland "
            "heating degree days and trend, with options chosen by a "
            "forward-selection backtest, blended with exponential smoothing "
            "and a seasonal naive by inverse backtest MSE. Field use is "
            "measured gas production x fuel rates (RRC lease fuel disposition "
            "code 1 plus plant fuel; New Mexico borrows the Texas rates). "
            "Bands are backtest-error quantiles widened to cover at least 75% "
            "of the 12 most recent unseen origins; warm/cold replay past "
            "weather years; p25/p75 are midpoints between base and the tails "
            "and are NOT separately fitted. The four components are summed "
            "scenario by scenario to the total shown here."
        ),
        "validated": False,
        "validated_reason": _validated_reason(fwd, hist),
        "limits": _limits(fwd, hist),
    }
    if path is not None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body, indent=2) + "\n")
    return body


def run(out, contract_path: str | Path = DEFAULT_CONTRACT,
        history_months: int = 36, issued_at=None) -> dict:
    """Write `rci_fielduse.png` and `summary.json` into `out`.

    `out=None` builds both and writes nothing, which is what a dry run and
    the tests want.
    """
    fwd = forward(contract_path)
    hist = observed(history_months)
    body = summary(fwd, hist, issued_at=issued_at)
    body["contract_file"] = str(contract_path)
    if out is not None:
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        chart(fwd, hist, out / "rci_fielduse.png")
        (out / "summary.json").write_text(json.dumps(body, indent=2) + "\n")
        body["chart"] = str(out / "rci_fielduse.png")
    return body


def _main() -> None:
    parser = argparse.ArgumentParser(
        description="Chart and summarise the published R/C/I + field use "
                    "forecast. Reads the contract rows, measures everything "
                    "it prints, and writes nothing else."
    )
    parser.add_argument("--out", default=str(COMPONENT_DIR / "runs" / "forecast"),
                        help="output directory for the PNG and summary.json")
    parser.add_argument("--contract", default=str(DEFAULT_CONTRACT),
                        help="the published demand contract CSV")
    parser.add_argument("--history-months", type=int, default=36,
                        help="months of realised history to chart")
    parser.add_argument("--issued-at", default=None,
                        help="run date written into summary.json (default today)")
    args = parser.parse_args()
    body = run(
        out=Path(args.out),
        contract_path=args.contract,
        history_months=args.history_months,
        issued_at=(
            datetime.date.fromisoformat(args.issued_at) if args.issued_at else None
        ),
    )
    share = body["composition_share_of_base"]["base_share"]
    print(
        f"R/C/I + field use: {len(body['months'])} periods, base "
        f"{body['base_bcf_d']['total'][body['months'][0]]:.3f}.."
        f"{body['base_bcf_d']['total'][body['months'][-1]]:.3f} Bcf/d, "
        f"band mean {body['scenario_spread_bcf_d']['mean_width']:.3f} Bcf/d, "
        f"field use {share:.1%}, validated={body['validated']} -> {args.out}"
    )


if __name__ == "__main__":
    _main()
