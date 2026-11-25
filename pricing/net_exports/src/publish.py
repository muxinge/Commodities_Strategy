"""The chart and the summary a reader can check without reading the dispatch.

`forecast.run` already writes the contract rows, the sidecar and a summary of
the reconciliation gate. What it does not write is a picture, and for this
component the picture is the whole argument: net exports is
`min(capacity, supply - local demand - net storage)`, so the only thing worth
looking at is **what wants to leave the basin against what can**. This module
writes `runs/forecast/net_exports.png` and extends `summary.json` with the
band, the method and the limits.

THE BAND ON `NetExports` IS ZERO WIDE, AND THAT IS THE FINDING
--------------------------------------------------------------
Nine scenarios of supply, demand and storage go in; on the current inputs all
nine want more out of the basin than the pipelines can take, so all nine are
clipped to the same number and the published spread is exactly 0.000 Bcf/d.
A reader who sees a flat line and assumes the component has no view has it
backwards: the view is that the constraint binds in every scenario, and the
scenario spread has moved out of `net_exports` and into
`constrained_volume`. So the chart draws BOTH -- the envelope on what wants
to leave, and the flat published export at capacity -- and the summary
reports the two spreads side by side. Suppressing either one is what makes
the flat line look like an absence of information.

The collapse is MEASURED here, never assumed: `_band` computes the spread of
both series and `_validated_reason` quotes the numbers it found. If supply
falls back under the cap the band reopens and this file says so without being
edited.

WHY `today` IS PINNED BY THE CALLER
-----------------------------------
`capacity.monthly` raises once a documented addition has come due -- Blackcomb
is +2.5 Bcf/d in 2026-12 -- because a survey anchored in 2026-11 cannot
describe a basin that has commissioned a pipeline since. The CLI therefore
takes `--today` and passes it down, exactly as `waha_price/src/congestion.py`
does, and the pin is recorded in the summary rather than hidden: the forward
capacity strip is flat because the additions are EXCLUDED, not because the
basin is not building anything.

THE `forecast` MODULE-NAME COLLISION
------------------------------------
`pricing/balance_history.py` reaches the power component with a bare
`import forecast`, and this component has its own `src/forecast.py` earlier on
`sys.path`, so the shared history layer picks up the wrong module and dies on
`history_for`. `_observed_balance` puts the power directory first for the
duration of the call and restores `sys.modules` afterwards. The fix belongs in
the shared layer; this component may not edit it, so it works around it in one
place and says so.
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
import pandas as pd  # noqa: E402

COMPONENT_DIR = Path(__file__).resolve().parents[1]
PRICING_DIR = COMPONENT_DIR.parent

for _dir in (Path(__file__).resolve().parent, PRICING_DIR):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))

import capacity  # noqa: E402
import forecast  # noqa: E402
import maintenance  # noqa: E402
import reconcile  # noqa: E402

#: The component contract files this component dispatches. One file may carry
#: several components; `balance.assemble` refuses a component that arrives
#: twice.
DEFAULT_INPUTS = PRICING_DIR / "runs"
DEFAULT_INPUT_FILES: tuple[str, ...] = (
    "supply.csv", "demand.csv", "power.csv", "net_storage.csv",
)

#: Months of realised balance drawn behind the forward. The capacity series
#: steps over this span, which is most of why it is worth showing.
HISTORY_START = "2022-01"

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


# --- the frames ------------------------------------------------------------


def _observed_balance(start: str, end: str, as_of=None) -> pd.DataFrame:
    """The realised monthly balance, around the shared layer's bare import.

    See the module docstring. `balance_history._power_forecast` does
    `import forecast`, which resolves to THIS component's `forecast.py`
    whenever `src/` is ahead of `pricing/demand/power` on `sys.path` -- which
    it always is here, because `conftest.py` and this module both put it
    there. The power directory goes first for the duration of the call, and
    `sys.modules["forecast"]` is put back the way it was found.
    """
    import balance_history  # noqa: PLC0415

    power_dir = str(PRICING_DIR / "demand" / "power")
    saved = sys.modules.pop("forecast", None)
    sys.path.insert(0, power_dir)
    try:
        return balance_history.monthly_balance(start, end, as_of=as_of)
    finally:
        if power_dir in sys.path:
            sys.path.remove(power_dir)
        if saved is None:
            sys.modules.pop("forecast", None)
        else:
            sys.modules["forecast"] = saved


def history(start: str = HISTORY_START, end: str | None = None,
            today=None) -> pd.DataFrame:
    """Realised egress against realised capacity, Bcf/d, month-start index.

    `wants_to_leave` is the same identity the dispatch uses, built from the
    observed balance: `pipeline_supply - local_demand - net_storage`. It is
    what the basin had to move, which is the only history the forward is
    comparable to -- there is no measured monthly export series to plot
    beside it, and 73% of export flow publishes nothing.

    `pipeline_supply` and not `supply_dry`: the lease and plant fuel burned
    before the gas reaches a pipeline is already off it, which is what makes
    this history comparable to the forward rather than a Bcf/d too high.
    """
    frame = _observed_balance(start, end or str(pd.Period.now("M") - 1))
    frame = frame.dropna(
        subset=["pipeline_supply", "local_demand", "net_storage"]
    )
    index = pd.to_datetime(frame["month"].astype(str) + "-01")
    out = pd.DataFrame(index=index)
    out["wants_to_leave"] = (
        frame["pipeline_supply"] - frame["local_demand"] - frame["net_storage"]
    ).to_numpy()
    out["capacity"] = capacity.monthly(
        str(frame["month"].iloc[0]), str(frame["month"].iloc[-1]), today=today
    ).to_numpy()
    out["headroom"] = out["capacity"] - out["wants_to_leave"]
    out["utilisation"] = out["wants_to_leave"].clip(upper=out["capacity"]) / out["capacity"]
    return out


def _band(frame: pd.DataFrame, column: str) -> pd.DataFrame:
    """Per month: base, and min/max across the nine dispatched scenarios."""
    wide = frame[column].unstack("scenario")
    band = pd.DataFrame({
        "base": wide["base"],
        "low": wide.min(axis=1),
        "high": wide.max(axis=1),
    })
    band["width"] = band["high"] - band["low"]
    band.index = pd.to_datetime([str(p) + "-01" for p in band.index])
    return band


# --- the chart -------------------------------------------------------------


def chart(frame: pd.DataFrame, hist: pd.DataFrame, path: str | Path) -> Path:
    """Egress against capacity, forward and realised, on one date axis.

    `frame` is `forecast.build`'s `(period, scenario)` dispatch; `hist` is
    `history()`. The shaded wedge between what wants to leave and the
    capacity line is `constrained_volume` -- the quantity this component
    exists to produce, and the one the price model reads.
    """
    path = Path(path)
    wants = _band(frame, "wants_to_leave")
    exports = _band(frame, "net_exports")
    cap = _band(frame, "capacity")["base"]
    short = _shortfall(frame)

    figure, (top, bottom) = plt.subplots(
        2, 1, figsize=(11.2, 7.8), facecolor=SURFACE, sharex=True,
        gridspec_kw={"height_ratios": [1.35, 1.0]},
    )

    full_cap = pd.concat([hist["capacity"], cap])
    top.step(full_cap.index, full_cap.to_numpy(), where="post", color=INK,
             linewidth=2.0, label="takeaway capacity", zorder=5)
    top.plot(hist.index, hist["wants_to_leave"], color=MUTED, linewidth=1.8,
             label="realised egress", zorder=4)
    top.fill_between(wants.index, wants["low"], wants["high"], color=SERIES[1],
                     alpha=0.22, linewidth=0, label="wants to leave: 9 scenarios")
    top.plot(wants.index, wants["base"], color=SERIES[1], linewidth=2.0,
             linestyle="--", marker="o", markersize=4.5,
             markeredgecolor=SURFACE, markeredgewidth=1.0,
             label="wants to leave: base", zorder=6)
    top.fill_between(wants.index, cap.to_numpy(), wants["base"].to_numpy(),
                     where=(wants["base"].to_numpy() > cap.to_numpy()),
                     color=SERIES[1], alpha=0.45, linewidth=0,
                     label="constrained volume")
    top.plot(exports.index, exports["base"], color=SERIES[0], linewidth=2.6,
             marker="o", markersize=5, markeredgecolor=SURFACE,
             markeredgewidth=1.0, zorder=7,
             label=f"published NetExports (spread "
                   f"{exports['width'].max():.3f})")
    top.axvline(hist.index.max(), color=MUTED, linewidth=1, linestyle=":")
    _style(
        top,
        f"ALL {short['binding_months']} PUBLISHED MONTHS BIND: "
        f"{short['min']:.2f}-{short['max']:.2f} Bcf/d more wants to leave the "
        f"Permian than can\nNetExports is therefore capacity in all nine "
        f"scenarios -- the egress view lives in the gap, not in the line",
        "Bcf/d",
    )
    top.legend(frameon=False, fontsize=8.0, labelcolor=MUTED, loc="upper left",
               handlelength=1.5, ncol=3)

    head_fwd = pd.DataFrame({
        "base": cap - wants["base"],
        "low": cap - wants["high"],
        "high": cap - wants["low"],
    })
    bottom.fill_between(head_fwd.index, head_fwd["low"], head_fwd["high"],
                        color=SERIES[1], alpha=0.22, linewidth=0,
                        label="forward: 9 scenarios")
    bottom.plot(head_fwd.index, head_fwd["base"], color=SERIES[1],
                linewidth=2.0, marker="o", markersize=4.5,
                markeredgecolor=SURFACE, markeredgewidth=1.0,
                label="forward: base")
    bottom.plot(hist.index, hist["headroom"], color=MUTED, linewidth=1.8,
                label="realised")
    bottom.axhline(0, color=INK, linewidth=1.2)
    unmodelled = _unmodelled(frame)
    bottom.axhline(-unmodelled["bcf_d"], color=SERIES[2], linewidth=1.4,
                   linestyle="--")
    bottom.annotate(
        f"-{unmodelled['bcf_d']:.1f} Bcf/d: documented additions excluded "
        f"from the capacity series\n({len(unmodelled['legs'])} legs due "
        "inside this window, all low confidence). Above this line the\n"
        "shortfall is inside what the basin is already building.",
        (hist.index.min(), -unmodelled["bcf_d"]), xytext=(4, -8),
        textcoords="offset points", va="top", color=SERIES[2], fontsize=8,
    )
    bottom.axvline(hist.index.max(), color=MUTED, linewidth=1, linestyle=":")
    bottom.annotate("last observed month", (hist.index.max(), 0),
                    xytext=(-5, 8), textcoords="offset points", ha="right",
                    color=MUTED, fontsize=8)
    _style(bottom, "Headroom = capacity - what wants to leave. Negative is "
                   "the constrained volume that drives the Waha basis",
           "Bcf/d")
    bottom.legend(frameon=False, fontsize=8.5, labelcolor=MUTED,
                  loc="upper right", handlelength=1.4, ncol=3)

    figure.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=150, facecolor=SURFACE)
    plt.close(figure)
    return path


# --- the measurements ------------------------------------------------------


def _shortfall(frame: pd.DataFrame) -> dict:
    """Base constrained volume across the published months, Bcf/d."""
    base = frame.xs("base", level="scenario")
    excess = (base["wants_to_leave"] - base["capacity"]).clip(lower=0.0)
    return {
        "min": float(excess.min()), "max": float(excess.max()),
        "mean": float(excess.mean()),
        "binding_months": int(base["binding"].sum()),
        "months": int(len(base)),
    }


def _unmodelled(frame: pd.DataFrame) -> dict:
    """Documented capacity excluded from the series, inside this horizon."""
    last = frame.index.get_level_values("period").max()
    legs = [
        f"{row['leg']} +{row['bcf_d_added']} Bcf/d {row['month']}"
        for row in capacity.KNOWN_UNMODELLED
        if pd.Period(row["month"], freq="M") <= last
    ]
    return {"bcf_d": float(capacity.unmodelled_additions(last)), "legs": legs}


def _maintenance_visibility() -> dict:
    """What share of capacity an outage could ever be applied to."""
    anchor = capacity.anchor_total()
    visible = maintenance.EPNG_BCF_D + maintenance.TRANSWESTERN_BCF_D
    return {
        "anchor_capacity_bcf_d": round(anchor, 4),
        "maintenance_visible_bcf_d": round(visible, 4),
        "maintenance_visible_share": round(visible / anchor, 4),
        "gulf_coast_swing_bcf_d": maintenance.GULF_COAST_SWING_BCF_D,
        "gulf_coast_swing_share": round(
            maintenance.GULF_COAST_SWING_BCF_D / anchor, 4
        ),
        "ebb_observable_share": round(capacity.observable_share(), 4),
    }


def _validated_reason(frame: pd.DataFrame) -> str:
    """Reconcile's standing reason, plus what THIS run measured."""
    wants, exports = _band(frame, "wants_to_leave"), _band(frame, "net_exports")
    short = _shortfall(frame)
    collapsed = float(exports["width"].max()) < 1e-6
    return (
        f"False -- {reconcile.VALIDATED_REASON} WHAT THIS RUN MEASURED: the "
        f"constraint binds in {short['binding_months']} of "
        f"{short['months']} published months, by "
        f"{short['min']:.3f}-{short['max']:.3f} Bcf/d on the base case. "
        + (
            "THE PUBLISHED BAND IS THEREFORE DEGENERATE: the nine scenarios "
            f"differ by at most {float(exports['width'].max()):.3f} Bcf/d in "
            "NetExports, because every one of them is clipped to the same "
            "capacity. The scenario spread has not disappeared -- it is "
            f"{float(wants['width'].mean()):.3f} Bcf/d on average in what "
            "wants to leave, and it lands in constrained_volume instead. A "
            "consumer reading NetExports alone cannot see it, which is why "
            "the sidecar carries utilisation and the chart draws both."
            if collapsed else
            f"The published band is {float(exports['width'].mean()):.3f} "
            f"Bcf/d wide on average against {float(wants['width'].mean()):.3f}"
            " Bcf/d in what wants to leave."
        )
    )


def _input_step(frame: pd.DataFrame, hist: pd.DataFrame) -> dict:
    """The jump between the last observed month and the first published one.

    Measured because on the current inputs it is large, and because it is
    the reason every month binds. The dispatch is an identity -- it cannot
    produce a step of its own -- so a discontinuity here is a statement
    about the upstream components, and a reader who takes the binding
    verdict without it will attribute the congestion to the pipelines.
    """
    last_month, first_month = hist.index.max(), frame.index.get_level_values(
        "period").min().to_timestamp()
    last = float(hist["wants_to_leave"].iloc[-1])
    first = float(frame.xs("base", level="scenario")["wants_to_leave"].iloc[0])
    yoy = hist["wants_to_leave"].diff(12).dropna()
    return {
        "last_observed_month": f"{last_month:%Y-%m}",
        "last_observed_bcf_d": round(last, 4),
        "first_published_month": f"{first_month:%Y-%m}",
        "first_published_bcf_d": round(first, 4),
        "step_bcf_d": round(first - last, 4),
        "gap_months": int(
            (first_month.year - last_month.year) * 12
            + first_month.month - last_month.month
        ),
        "realised_12m_change_bcf_d": round(float(yoy.iloc[-1]), 4),
        "largest_realised_12m_change_bcf_d": round(float(yoy.abs().max()), 4),
    }


def _limits(frame: pd.DataFrame, hist: pd.DataFrame | None = None) -> list[str]:
    """What this component does NOT know. Every figure measured at run time."""
    visibility = _maintenance_visibility()
    unmodelled = _unmodelled(frame)
    exports = _band(frame, "net_exports")
    step: list[str] = []
    if hist is not None and len(hist) > 12:
        measured = _input_step(frame, hist)
        step = [
            "THE FORWARD IS DISCONTINUOUS WITH THE REALISED HISTORY, and this "
            "component did not produce the step. "
            f"{measured['last_observed_month']} observed "
            f"{measured['last_observed_bcf_d']:.2f} Bcf/d wanting to leave; "
            f"{measured['first_published_month']}, "
            f"{measured['gap_months']} months later, is published at "
            f"{measured['first_published_bcf_d']:.2f} -- a step of "
            f"{measured['step_bcf_d']:+.2f} Bcf/d against a largest realised "
            "12-month change of "
            f"{measured['largest_realised_12m_change_bcf_d']:.2f} Bcf/d. The "
            "dispatch is an identity and cannot invent a step, so this comes "
            "from the Supply, demand or storage contract files it reads. It "
            "is also the whole reason every published month binds: at the "
            "last observed level the basin had headroom."
        ]
    return step + [
        "Maintenance visibility covers "
        f"{visibility['maintenance_visible_bcf_d']:.1f} of "
        f"{visibility['anchor_capacity_bcf_d']:.3f} Bcf/d "
        f"({visibility['maintenance_visible_share']:.1%}): El Paso Natural "
        f"Gas ({maintenance.EPNG_BCF_D} Bcf/d) and Transwestern "
        f"({maintenance.TRANSWESTERN_BCF_D} Bcf/d) are the only takeaway "
        "routes with a parseable outage history. An outage anywhere else is "
        "invisible to this model.",
        f"The {visibility['gulf_coast_swing_bcf_d']:.3f} Bcf/d Gulf Coast swing "
        f"route -- Permian Highway, Matterhorn, Whistler and Gulf Coast "
        f"Express, {visibility['gulf_coast_swing_share']:.0%} of takeaway -- "
        "PUBLISHES NOTHING AT ALL: two have no informational-postings site "
        "and two serve pages that render empty. These are the lines that "
        "decide whether Waha clears, so the quarter of capacity that is "
        "observable is not the quarter that swings.",
        f"KNOWN_UNMODELLED holds {unmodelled['bcf_d']:.1f} Bcf/d of "
        f"documented additions due INSIDE this forecast window "
        f"({'; '.join(unmodelled['legs'])}), every one of them low "
        "confidence and none applied to the series. The forward capacity "
        "strip is flat because those rows are excluded, not because the "
        "basin has stopped building -- so the constrained volume above is an "
        "upper bound by roughly that much.",
        f"{1 - visibility['ebb_observable_share']:.0%} of capacity is held "
        "constant because no public source reports it: the Texas intrastates "
        "were built outside FERC jurisdiction and post no operationally "
        "available capacity.",
        "Capacity does not vary by scenario, by design -- a pipeline's rating "
        "is exogenous -- so the nine scenarios differ only through supply, "
        "local demand and storage. On this run that makes the published "
        f"NetExports band {float(exports['width'].max()):.3f} Bcf/d wide at "
        "its widest.",
        "There is no measured monthly export series to score against. The "
        "NAGF drop is a hand-exported snapshot of a few weeks and covers "
        "only its own reporting universe, so the reconciliation gate is a "
        "level check, not a backtest, and `validated` can never become true "
        "on the strength of it.",
        "Curtailment is a stated assumption, not a measurement: nothing "
        "shuts in until the excess passes "
        f"{forecast.CURTAILMENT_THRESHOLD_BCF_D} Bcf/d. There is no shut-in "
        "cost curve behind that number, and the 2024 and 2026 Waha episodes "
        "show price reaching -$9 without production visibly stopping.",
    ]


def summary(frame: pd.DataFrame, today, source_vintage,
            hist: pd.DataFrame | None = None,
            path: str | Path | None = None) -> dict:
    """The component's own account of itself, as the dict that gets written."""
    wants = _band(frame, "wants_to_leave")
    exports = _band(frame, "net_exports")
    cap = _band(frame, "capacity")["base"]
    months = [str(p) for p in frame.index.get_level_values("period").unique()]
    body = {
        "component": "NetExports",
        "node": "permian",
        "issued_at": str(today),
        "source_vintage": str(source_vintage),
        "capacity_pinned_to": str(today),
        "months": months,
        "base_bcf_d": {
            m: round(float(v), 4) for m, v in zip(months, exports["base"])
        },
        "capacity_bcf_d": {
            m: round(float(v), 4) for m, v in zip(months, cap)
        },
        "wants_to_leave_base_bcf_d": {
            m: round(float(v), 4) for m, v in zip(months, wants["base"])
        },
        "scenario_spread_bcf_d": {
            "net_exports": {
                "per_period": {
                    m: round(float(w), 6) for m, w in zip(months, exports["width"])
                },
                "mean_width": round(float(exports["width"].mean()), 6),
                "degenerate": bool(float(exports["width"].max()) < 1e-6),
            },
            "wants_to_leave": {
                "per_period": {
                    m: round(float(w), 4) for m, w in zip(months, wants["width"])
                },
                "mean_width": round(float(wants["width"].mean()), 4),
            },
        },
        "constrained_volume_bcf_d": {
            m: round(float(v), 4)
            for m, v in zip(months,
                            frame.xs("base", level="scenario")["constrained_volume"])
        },
        "shortfall_bcf_d": {k: round(v, 4) if isinstance(v, float) else v
                            for k, v in _shortfall(frame).items()},
        "capacity_visibility": _maintenance_visibility(),
        "unmodelled_additions": _unmodelled(frame),
        "method": (
            "net_exports = min(capacity, pipeline_supply - local_demand - "
            "net_storage), dispatched separately in each of the nine "
            "contract scenarios -- not dispatched once and repeated, which "
            "would export a supply surprise a bound pipeline cannot move. "
            "Capacity is the measured NAGF anchor for "
            f"{capacity.ANCHOR_MONTH} ({capacity.anchor_total():.3f} Bcf/d) "
            "walked outward by in-service dates, held exogenous across "
            "scenarios, and pinned to the run date so the survey's staleness "
            "guard applies to the path the forecast actually takes. Excess "
            "beyond capacity becomes constrained_volume; curtailment starts "
            f"only past {forecast.CURTAILMENT_THRESHOLD_BCF_D} Bcf/d of it."
        ),
        "validated": False,
        "validated_reason": _validated_reason(frame),
        "limits": _limits(frame, hist),
    }
    if hist is not None and len(hist) > 12:
        body["input_step"] = _input_step(frame, hist)
    if path is not None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body, indent=2) + "\n")
    return body


def run(paths, out, today, source_vintage, history_start: str = HISTORY_START,
        history_end: str | None = None) -> dict:
    """Dispatch, then write the contract, the sidecar, the PNG and the summary.

    `out=None` builds everything and writes nothing. `today` pins the
    capacity survey; see the module docstring on why it has to.
    """
    paths = [Path(p) for p in paths]
    frame = forecast.build(paths, today=today)
    hist = history(history_start, history_end, today=today)
    body = summary(frame, today=today, source_vintage=source_vintage, hist=hist)
    if out is not None:
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        # forecast.run writes net_exports.csv, the sidecar and its own
        # reconciliation summary; the enriched summary replaces the latter.
        gate = forecast.run(paths, out=out, today=today,
                            source_vintage=source_vintage)
        body["contract_rows"] = gate["contract_rows"]
        body["reconciliation"] = gate.get("reconciliation")
        body["reconciliation_note"] = gate.get("reconciliation_note")
        chart(frame, hist, out / "net_exports.png")
        (out / "summary.json").write_text(json.dumps(body, indent=2) + "\n")
        body["chart"] = str(out / "net_exports.png")
    return body


def _main() -> None:
    parser = argparse.ArgumentParser(
        description="Chart and summarise the net-exports dispatch. Writes "
                    "the contract CSV, the sidecar, net_exports.png and "
                    "summary.json."
    )
    parser.add_argument("--out", default=str(COMPONENT_DIR / "runs" / "forecast"),
                        help="output directory for the PNG and summary.json")
    parser.add_argument("--inputs", default=str(DEFAULT_INPUTS),
                        help="directory of the other components' contract CSVs")
    parser.add_argument(
        "--today", required=True,
        help="run date. REQUIRED, not defaulted: capacity.monthly raises once "
             "a documented addition has come due, so the date that pins the "
             "survey has to be a decision rather than the clock.",
    )
    parser.add_argument(
        "--source-vintage", required=True,
        help="newest input observation date. NOT the run date: "
             "contract.require_fresh reads this field.",
    )
    parser.add_argument("--history-start", default=HISTORY_START)
    args = parser.parse_args()

    inputs = Path(args.inputs)
    paths = [inputs / name for name in DEFAULT_INPUT_FILES]
    missing = [p.name for p in paths if not p.exists()]
    if missing:
        raise SystemExit(
            f"missing component file(s) in {inputs}: {', '.join(missing)}. "
            "Net exports dispatches the other components' output and has no "
            "view of its own."
        )
    body = run(
        paths,
        out=Path(args.out),
        today=datetime.date.fromisoformat(args.today),
        source_vintage=datetime.date.fromisoformat(args.source_vintage),
        history_start=args.history_start,
    )
    spread = body["scenario_spread_bcf_d"]["net_exports"]["mean_width"]
    short = body["shortfall_bcf_d"]
    print(
        f"net exports: {len(body['months'])} months, base "
        f"{body['base_bcf_d'][body['months'][0]]:.3f} Bcf/d, binding in "
        f"{short['binding_months']}/{short['months']} by "
        f"{short['min']:.3f}-{short['max']:.3f} Bcf/d, published band "
        f"{spread:.3f} Bcf/d, validated={body['validated']} -> {args.out}"
    )


if __name__ == "__main__":
    _main()
