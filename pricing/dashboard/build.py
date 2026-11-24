"""Build a single self-contained HTML calendar-spread tool for the Waha-Henry basis.

Reads the published model outputs and the Bloomberg forward drops, bakes
everything into one JSON blob and writes `index.html` next to this file. No
server, no build step: double-click the file.

    /Users/andyge/Commodities_Strategy/.venv/bin/python pricing/dashboard/build.py

Every number on the page is pulled from a published artefact where one
exists. The handful that exist only in a docstring or a test are carried in
STATED_CONSTANTS, each with the file that states it, and the page prints that
provenance beside the number.

Three charts, all hand-rolled inline SVG:

1. **The curve.** Realised Waha basis to the left of the forward, then the
   market forward strip, the model's base prediction and the nine-scenario
   envelope, with the two selected legs bracketed.
2. **The payoff.** A futures calendar spread is a straight line in the spread
   at exit, and it is drawn as one, with the break-even crossing and the
   market, model and nine-scenario spreads marked on it.
3. **The physical driver.** The model's basis as a function of egress -- how
   much gas must leave the basin -- precomputed here on a 16.0..30.0 Bcf/d
   grid in 0.1 steps so the browser only has to look up an index. It is a
   STEP function and it is drawn as one: flat over wide ranges, then a cliff.

Leg direction is not forced. Each leg has its own long/short toggle, and
long/long or short/short is a legal (if non-spread) position -- the page
reports the resulting net exposure instead of refusing it.
"""
from __future__ import annotations

import calendar
import json
import sys
import warnings
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
NETBACK = REPO / "pricing" / "waha_netback" / "runs" / "forecast"
PRICE = REPO / "pricing" / "waha_price" / "runs" / "forecast"
NETBACK_SRC = REPO / "pricing" / "waha_netback" / "src"
CURVE_SRC = REPO / "pricing" / "net-storage" / "src"
CURVE_DATA = REPO / "pricing" / "net-storage" / "data"
#: The hand-dropped Bloomberg history, one workbook per expired delivery
#: month. `curve.load_curve` only globs the top level of a directory and
#: these arrived in mail-attachment folders, so they are walked explicitly.
HISTORY_DIRS = (
    REPO / "data" / "waha basis",
    REPO / "data" / "Waha_basis_BDH_files",
    REPO / "data" / "Re__blmbg_waha",
    REPO / "data" / "Re__blmbg_waha 1",
)
ADDITIONS = (
    REPO
    / "pricing"
    / "net_exports"
    / "reference_capacity_balance"
    / "data"
    / "permian_takeaway_additions.csv"
)
#: The risk model. READ ONLY from here: it is a separate component with its
#: own owner. Only its *generated* artefacts are read, never its settings
#: module, so that when the loss budgets are rewritten there the next build
#: of this page picks the new limits up with no edit on this side.
TRADING = REPO / "trading" / "waha_spread_system"
RISK_OUT = TRADING / "output"
#: The files the risk panel needs, and the one thing each is read for.
RISK_FILES = {
    "summary": RISK_OUT / "risk" / "risk_summary.csv",
    "checks": RISK_OUT / "risk" / "risk_checks.csv",
    "stress": RISK_OUT / "forecasts" / "stress_scenarios_measured.csv",
    "positions": RISK_OUT / "ledger" / "positions.csv",
    "signals": RISK_OUT / "signals" / "signals.csv",
}
OUT = HERE / "index.html"

#: The notional the page opens on when there is NO risk run to derive a
#: permitted size from, MMBtu/d on each leg. It is not a risk-checked size and
#: cannot be: with `output/` absent the page knows no budget, no contract size
#: and no per-unit loss, and the risk panel says so in place of a number. It is
#: deliberately an order of magnitude below the old 10,000 default, which was
#: about 124 spread units and over every loss limit, so a pricing-only clone
#: still draws a payoff line without opening on a size nothing has checked.
UNRISKED_FALLBACK_NOTIONAL_MMBTU_PER_DAY = 1_000

#: The egress grid baked into the page, in Bcf/d. Wide enough to straddle
#: every published scenario and both capacity boundaries above them.
EGRESS_LO, EGRESS_HI, EGRESS_STEP = 16.0, 30.0, 0.1

#: Numbers that are NOT in any published JSON. Each one names the file that
#: states it. The page prints the source next to the figure so a reader can
#: tell a pulled number from a typed one.
STATED_CONSTANTS = {
    "forward_benchmark": {
        "source": (
            "pricing/waha_netback/tests/test_compare.py"
            "::test_the_market_s_own_waha_forward_beats_the_model_on_every_metric"
        ),
        "market_mae": 0.805,
        "market_correlation": 0.904,
        "market_r2": 0.787,
        # Kept in step with summary.json/backtest_metrics, which is
        # generated. These two disagreed once -- 1.105 against 1.091 --
        # because the per-month capacity fix moved every month onto the
        # residual rung and the typed figures were not updated. The page
        # showed both on one screen. test_compare.py now asserts the
        # generated and typed figures agree.
        "model_mae": 1.091,
        "model_correlation": 0.877,
        "model_r2": 0.653,
        "persistence_mae": 0.830,
        "note": (
            "The Waha basis contract quotes a forward for the same delivery month, "
            "settling at the same moment as the Gulf Coast price the model reads. "
            "It wins on all three metrics, and so does plain persistence."
        ),
    },
    "band_coverage": {
        "source": "pricing/waha_netback/src/compare.py::band_backtest (docstring)",
        "inside": 4,
        "n": 39,
        "share": 4 / 39,
        "zero_width_months": 35,
        "width_for_80pc": 3.12,
        "misses_above": 11,
        "misses_below": 24,
        "note": (
            "The band carries capacity uncertainty and nothing else -- no part of "
            "the model's own error. It is exactly $0.00 wide in 35 of the 39 months."
        ),
    },
    # The one fact about the risk model that lives only in its source. It is
    # a statement of ABSENCE, so there is no artefact to pull it from; the
    # test greps the named file for the sentence and greps the risk model
    # itself for any distributional machinery. If a real VaR is ever added
    # that test fails, which is the signal to put the VaR on the page and
    # delete this entry.
    "risk_no_var": {
        "source": "trading/waha_spread_system/src/step08_validation.py",
        "statement": (
            "No 99% VaR is estimated here. Scenario budgets are the main "
            "risk limits."
        ),
        "note": (
            "The risk model does NOT compute a VaR. It has no quantile, no "
            "confidence level and no holding-period scaling anywhere in "
            "step05_risk_model.py. What it produces is a stress table, the "
            "worst loss over that table per spread unit, the dollar limits "
            "that loss is checked against, an assumed initial margin, and a "
            "one-day dollar standard deviation from a covariance of daily "
            "price changes -- a volatility, which the model itself calls a "
            "diagnostic and not a sizing limit. Section 2 shows those "
            "measures and no VaR."
        ),
    },
    "nowcast": {
        "source": (
            "pricing/waha_netback/tests/test_compare.py"
            "::test_the_high_prices_are_read_off_the_gulf_coast_not_forecast"
        ),
        "note": (
            "The backtest is a NOWCAST, not a forecast: the model reads the settled "
            "Gulf Coast price for the delivery month and subtracts a fitted spread. "
            "The level is an input it copies, so this is the easy version of the "
            "question and the scores above are the optimistic case."
        ),
    },
}


# --------------------------------------------------------------------------
# P&L arithmetic. This is the MIRROR of `pnl()` in the page's script, and it
# exists so the sign convention is testable in Python rather than only in a
# browser. If one changes, change both; the tests assert the page carries the
# same slope expression.
# --------------------------------------------------------------------------
def pnl(
    spread: float,
    level: float,
    dir_a: int,
    dir_b: int,
    entry_a: float,
    entry_b: float,
    notional: float,
    days: int,
) -> float:
    """Dollars of P&L for an arbitrary pair of signed legs.

    The two exit legs are recovered from the pair (spread, level):
    `basis_a = level + spread/2`, `basis_b = level - spread/2`. That keeps
    one x axis for the payoff chart whatever the directions are, and it is
    exact rather than a spread-only approximation:

    * `dir_a = +1, dir_b = -1` (or the reverse) is a true calendar spread.
      The level cancels and the payoff is a straight line in the spread with
      slope `notional * days`.
    * `dir_a = dir_b` leaves outright basis exposure. The spread then has NO
      slope at all and the payoff is driven by the level, which the page says
      out loud instead of pretending the position is a spread.
    """
    per_dollar = notional * days
    basis_a = level + spread / 2.0
    basis_b = level - spread / 2.0
    return per_dollar * (
        dir_a * (basis_a - entry_a) + dir_b * (basis_b - entry_b)
    )


# --------------------------------------------------------------------------
# Stress-loss arithmetic. The MIRROR of `stressLoss()` in the page's script,
# and itself a mirror of the risk model's two formulas:
#
#   step01_helpers.stress_loss_per_unit_usd
#       price_pnl = direction * MMBtu * (near_shock - far_shock)
#       loss      = max(0, -(price_pnl - MMBtu * cost))
#   step05_risk_model.apply_joint_scenarios
#       price_pnl = sum over legs of signed MMBtu * that leg's shock
#
# The first is the special case `dir_far = -dir_near` of the second, and the
# page allows both legs the same way round, so the general exposure form is
# the one carried here. Working per MMBtu of ONE leg rather than per spread
# unit is deliberate: the contract multiplier cancels out of every figure
# the page actually scales, so a wrong contract size cannot silently move a
# displayed dollar loss.
#
# `round_trip_cost` already counts all four fills of a two-leg round trip
# (step00_settings.FILLS_PER_ROUND_TRIP), so it is per spread unit and not
# per leg -- it is NOT doubled here.
# --------------------------------------------------------------------------
def stress_loss_usd_per_mmbtu(
    dir_near: int,
    dir_far: int,
    near_shock: float,
    far_shock: float,
    round_trip_cost: float,
    cost_multiplier: float,
    exit_cost_multiplier: float,
) -> float:
    """Nonnegative stress loss in USD per MMBtu of one leg, costs included.

    `dir_near` and `dir_far` belong to the EARLIER and LATER delivery month,
    not to the page's leg A and leg B: the risk model assigns the near shock
    by delivery month relative to the scenario's cut, so a user who puts the
    later month in leg A must still get the far shock on it.
    """
    price = dir_near * near_shock + dir_far * far_shock
    cost = round_trip_cost * cost_multiplier * exit_cost_multiplier
    return max(0.0, -(price - cost))


def _risk_csv(path: Path) -> pd.DataFrame:
    """Read a risk-model artefact exactly as the risk model reads its own.

    Same call as `step01_helpers.read_csv`: the banner line is a comment,
    the BOM is stripped, and the string "NA" is a value rather than a hole.
    """
    return pd.read_csv(
        path,
        comment="#",
        encoding="utf-8-sig",
        keep_default_na=False,
        na_values=[""],
    )


def load_risk() -> dict:
    """Per-position risk output for the spread the page builds, PER UNIT.

    Everything here is read from a generated artefact. The three dollar
    limits come out of `risk_checks.csv`, which records the limit the run
    actually applied, so when `PER_TRADE_LOSS_BUDGET_USD` is rewritten in
    `trading/` the next build of this page shows the new budget and the new
    permitted size without a line changing on this side.

    The recomputation is checked against the run's own published figure
    before anything is returned: `worst_stress_loss_per_unit_usd` must come
    back out of this file's mirror of the formula, for both spread
    directions. A mismatch means the two have diverged and is raised rather
    than drawn.

    `output/` is not tracked, so a clone without a risk run must still build
    the rest of the page. A missing artefact disables the panel and the page
    says which file is missing instead of inventing a number.
    """
    missing = sorted(
        key for key, path in RISK_FILES.items() if not path.exists()
    )
    if missing:
        return {
            "available": False,
            "unavailable": (
                "The risk model has not been run in this checkout: "
                + ", ".join(
                    str(RISK_FILES[key].relative_to(REPO)) for key in missing
                )
                + " is missing. Run trading/waha_spread_system steps 00-08."
            ),
        }

    summary = _risk_csv(RISK_FILES["summary"])
    checks = _risk_csv(RISK_FILES["checks"])
    stress = _risk_csv(RISK_FILES["stress"])
    positions = _risk_csv(RISK_FILES["positions"])
    signals = _risk_csv(RISK_FILES["signals"])
    if summary.empty or stress.empty or positions.empty:
        return {
            "available": False,
            "unavailable": (
                "The risk run produced no sized position, so there is no "
                "per-unit figure to scale. Rerun trading/waha_spread_system."
            ),
        }

    # The contract size the ledger actually traded, and the round-trip cost
    # the risk model actually charged. Both generated.
    multiplier = float(positions["multiplier_mmbtu"].astype(float).max())
    cost = float(signals["round_trip_cost_usd_per_mmbtu"].astype(float).max())
    cost_multiplier = float(positions["cost_multiplier"].astype(float).max())

    scenarios = [
        {
            "name": str(row["scenario_name"]),
            "near": float(row["near_month_shock_usd_per_mmbtu"]),
            "far": float(row["far_month_shock_usd_per_mmbtu"]),
            "exit": float(row["exit_cost_multiplier"]),
            "basis": str(row["basis_for_numbers"]),
        }
        for row in stress.to_dict("records")
    ]

    def worst(dir_near: int, dir_far: int) -> tuple[float, str]:
        losses = [
            (
                stress_loss_usd_per_mmbtu(
                    dir_near,
                    dir_far,
                    s["near"],
                    s["far"],
                    cost,
                    cost_multiplier,
                    s["exit"],
                )
                * multiplier,
                s["name"],
            )
            for s in scenarios
        ]
        return max(losses)

    long_worst, long_scenario = worst(1, -1)
    short_worst, short_scenario = worst(-1, 1)

    # AGREEMENT CHECK. The run published this number; the mirror above has
    # to reproduce it or one of the two is wrong.
    published = float(summary["worst_stress_loss_per_unit_usd"].astype(float).max())
    for label, value in (("long", long_worst), ("short", short_worst)):
        if abs(value - published) > 1e-6:
            raise ValueError(
                f"The dashboard's {label}-spread stress loss per unit "
                f"({value:.6f}) disagrees with risk_summary.csv "
                f"({published:.6f}). The formula or the inputs have moved; "
                "fix build.stress_loss_usd_per_mmbtu or rerun the risk model."
            )

    # The permitted size the run published, and the same size re-derived from
    # the budget the run recorded. `maximum_units` floors, so this floors.
    permitted = int(summary["risk_permitted_units"].max())
    per_trade = checks.loc[
        checks["limit_name"] == "per_trade_stress_loss", "limit_value"
    ].astype(float)
    derived = (
        int(float(per_trade.max()) // published)
        if len(per_trade) and published > 0
        else 0
    )

    limits = [
        {
            "name": str(row["limit_name"]),
            "limit_usd": float(row["limit_value"]),
            "units": str(row["units"]),
            "check_type": str(row["check_type"]),
        }
        for row in checks.drop_duplicates(subset=["limit_name"]).to_dict("records")
    ]

    # Every figure below is per ONE spread unit. The run's book held exactly
    # the trade being sized (`open_positions_count` is 1 on every row and
    # `risk_context` says the book is provisionally empty), and both margin
    # and the covariance dollar sigma are exactly linear in units, so
    # dividing by `gross_spread_units` is an identity and not an estimate.
    sized = summary[summary["gross_spread_units"].astype(float) > 0].copy()
    units = sized["gross_spread_units"].astype(float)
    margin_per_unit = (sized["margin_usd"].astype(float) / units).round(10)
    sigma_per_unit = sized["portfolio_volatility_usd"].astype(float) / units
    observations = sized["covariance_observations"].astype(float)

    return {
        "available": True,
        "unavailable": "",
        "run": {
            "decisions": int(len(summary)),
            "first_decision": str(summary["decision_date"].min())[:10],
            "last_decision": str(summary["decision_date"].max())[:10],
            "source": str(summary["source"].iloc[0]),
            "market_input_source": str(summary["market_input_source"].iloc[0]),
            "reason": str(summary["risk_reason"].iloc[0]),
            "context": str(summary["risk_context"].iloc[0]),
        },
        "unit": {
            "multiplier_mmbtu": multiplier,
            "source": "trading/waha_spread_system/output/ledger/positions.csv"
            " (multiplier_mmbtu)",
        },
        "cost": {
            "round_trip_usd_per_mmbtu": cost,
            "cost_multiplier": cost_multiplier,
            "source": "trading/waha_spread_system/output/signals/signals.csv"
            " (round_trip_cost_usd_per_mmbtu); sensitivity multiplier from"
            " output/ledger/positions.csv (cost_multiplier)",
        },
        "scenarios": scenarios,
        "scenario_source": str(stress["source"].iloc[0]),
        "scenario_file": "trading/waha_spread_system/output/forecasts/"
        "stress_scenarios_measured.csv",
        "per_unit": {
            "worst_long_spread": long_worst,
            "worst_long_scenario": long_scenario,
            "worst_short_spread": short_worst,
            "worst_short_scenario": short_scenario,
            "published": published,
            "margin_usd": float(margin_per_unit.max()),
            "margin_source": "trading/waha_spread_system/output/risk/"
            "risk_summary.csv (margin_usd / gross_spread_units)",
            "one_day_sigma_usd": {
                "median": float(sigma_per_unit.median()),
                "min": float(sigma_per_unit.min()),
                "max": float(sigma_per_unit.max()),
                "n": int(len(sigma_per_unit)),
                "observations_min": int(observations.min()),
                "observations_max": int(observations.max()),
                "note": str(sized["covariance_note"].iloc[0]),
                "source": "trading/waha_spread_system/output/risk/"
                "risk_summary.csv (portfolio_volatility_usd / "
                "gross_spread_units)",
            },
        },
        "limits": limits,
        "limits_source": "trading/waha_spread_system/output/risk/"
        "risk_checks.csv (limit_value, as applied by the run)",
        "sizing": {
            "risk_permitted_units": permitted,
            "desk_target_units": int(summary["desk_target_units"].max()),
            "approved_units": int(summary["max_units"].max()),
            # Do the budget in risk_checks.csv and the permitted size in
            # risk_summary.csv still describe the same run? They are written
            # by one pass, so they normally do. If the budget is rewritten
            # and the risk model is not rerun, they will not, and the page
            # has to say which figure is behind rather than show two sizes
            # on one screen and leave the reader to notice.
            "derivation_agrees": derived == permitted,
            "derived_units": derived,
            "source": "trading/waha_spread_system/output/risk/risk_summary.csv",
        },
    }


def default_notional_mmbtu_per_day(
    risk: dict, days: dict[str, int], months: list[str]
) -> int:
    """Return the notional the page opens on, MMBtu/d on EACH leg.

    THE DEFAULT HAS TO BE INSIDE THE LIMITS. It used to be 10,000 MMBtu/d, which
    over leg A's delivery days is about 124 spread units: roughly 310% of the
    per-trade stress budget and 103% of the whole book's. The panel reported that
    breach correctly, and an over-limit default is still wrong -- it is the number
    a reader sees before they have decided anything.

    So it is `max_units`: the size the risk run actually APPROVED, which is
    `min(risk_permitted_units, desk_target_units)`.

    WHY NOT `risk_permitted_units`. That is the looser of the two ceilings -- 46
    units here against a desk target of 40 -- and `step05.size_search` treats the
    desk's target as a ceiling, not a suggestion, so a page opening at 46 would
    open on a size the run refuses to sign. It also lands at 99.8% of the
    per-trade budget, which reads as a near-breach; trading/INTEGRATION.md
    warns against exactly that misreading. The approved size is the only one
    inside every dollar limit AND inside the desk's instruction.

    Everything it needs is read from a GENERATED artefact: the approved size from
    `risk_summary.csv` and the contract size from the ledger's `positions.csv`,
    both already loaded by `load_risk`. This module does not import
    `step00_settings` -- see `tests/test_build.py::test_the_dashboard_never_
    imports_the_risk_components_settings` -- so rewriting a loss budget in
    `trading/` moves this default on the next build with no edit here, exactly as
    it moves the limits on the page.

    Leg A defaults to the first published month, so that month's day count is the
    one the conversion uses: `units = notional * days / MMBtu-per-contract`. The
    division FLOORS, because rounding up would put the default a fraction of a
    unit over the approved size and open the page above an approval.
    """
    if not risk.get("available"):
        return UNRISKED_FALLBACK_NOTIONAL_MMBTU_PER_DAY
    approved = int(risk["sizing"]["approved_units"])
    multiplier = float(risk["unit"]["multiplier_mmbtu"])
    leg_a_days = int(days[months[0]])
    if approved <= 0 or multiplier <= 0 or leg_a_days <= 0:
        return UNRISKED_FALLBACK_NOTIONAL_MMBTU_PER_DAY
    return int(approved * multiplier // leg_a_days)


def _scenario_order(found: list[str]) -> list[str]:
    preferred = [
        "base",
        "p05",
        "p25",
        "p75",
        "p95",
        "warm",
        "cold",
        "high_production",
        "low_production",
    ]
    ordered = [s for s in preferred if s in found]
    return ordered + sorted(s for s in found if s not in ordered)


def _pivot(frame: pd.DataFrame, component: str) -> dict:
    sub = frame[frame["component"] == component]
    out: dict[str, dict[str, float]] = {}
    for (period, scenario), rows in sub.groupby(["period", "scenario"]):
        out.setdefault(str(period), {})[str(scenario)] = round(
            float(rows["value"].iloc[0]), 4
        )
    return out


def load_market_basis() -> dict:
    """Newest `waha_basis` print per delivery month, via net-storage's loader."""
    sys.path.insert(0, str(CURVE_SRC))
    try:
        import curve  # noqa: PLC0415
    finally:
        pass
    tidy = curve.load_curve(CURVE_DATA)
    basis = tidy[tidy["leg"] == "waha_basis"]
    newest = basis.sort_values("as_of").groupby("delivery_month").tail(1)
    out = {}
    for row in newest.itertuples():
        out[str(row.delivery_month)] = {
            "last": round(float(row.last), 4),
            "as_of": pd.Timestamp(row.as_of).strftime("%Y-%m-%d"),
            "stale": bool(row.stale),
            "security": str(row.security),
        }
    return out


def _read_print_history(path: Path) -> pd.DataFrame:
    """One Bloomberg workbook, tolerant of blank PX_LAST rows.

    `curve._read` casts PX_LAST straight to float and the archived history
    folders carry bid-only days, which makes that cast raise. The security
    parsing and the Excel-serial date handling are reused from `curve` so the
    delivery month is still read off the security code and not the filename.
    """
    sys.path.insert(0, str(CURVE_SRC))
    import curve  # noqa: PLC0415

    frame = pd.read_excel(path, header=None)
    security = frame.iloc[0, 1]
    header = frame.index[frame.iloc[:, 0].astype(str).str.strip() == "Date"]
    if not len(header):
        raise ValueError(f"{path}: no Date header row")
    start = header[0]
    columns = [str(c).strip() for c in frame.iloc[start] if pd.notna(c)]
    body = frame.iloc[start + 1 :, : len(columns)].copy()
    body.columns = columns
    body = body.dropna(subset=["Date"])
    leg, delivery = curve._classify(security)
    out = pd.DataFrame(
        {
            "as_of": curve._parse_as_of(body["Date"]),
            "delivery_month": str(delivery) if delivery is not None else None,
            "leg": leg,
            "security": " ".join(str(security).split()),
            "last": pd.to_numeric(body.get("PX_LAST"), errors="coerce"),
        }
    )
    return out.dropna(subset=["last"]).sort_values("as_of")


def load_realised_history(before: str) -> dict:
    """Realised Waha basis per EXPIRED delivery month, left of the forward.

    The last valid print of a BWAHM contract is that delivery month's basis
    fix. It is NOT the realised monthly average of daily spot -- it is where
    the monthly contract went off the board -- and the page says so, because
    the two are different objects and the model's backtest is scored against
    the second one.

    The known sign flip in the archive (BWAHM J26 printing +6.32 on
    2026-03-30/31, documented at `curve.POSITIVE_BASIS_LIMIT`) is dropped
    rather than raised on, and the count of dropped prints is reported.
    """
    sys.path.insert(0, str(CURVE_SRC))
    import curve  # noqa: PLC0415

    frames, files = [], 0
    for directory in HISTORY_DIRS:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.xlsx")):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                frames.append(_read_print_history(path))
            files += 1
    if not frames:
        return {"basis": {}, "hh": {}, "files": 0, "rejected": 0, "source": "none"}

    tidy = pd.concat(frames, ignore_index=True)
    basis = tidy[tidy["leg"] == "waha_basis"]
    rejected = int((basis["last"] > curve.POSITIVE_BASIS_LIMIT).sum())
    basis = basis[basis["last"] <= curve.POSITIVE_BASIS_LIMIT]

    def final(sub: pd.DataFrame) -> dict:
        last = sub.sort_values("as_of").groupby("delivery_month").tail(1)
        out = {}
        for row in last.itertuples():
            month = str(row.delivery_month)
            if month >= before:  # the forward strip is not history
                continue
            out[month] = {
                "last": round(float(row.last), 4),
                "as_of": pd.Timestamp(row.as_of).strftime("%Y-%m-%d"),
                "security": str(row.security),
            }
        return out

    return {
        "basis": final(basis),
        "hh": final(tidy[tidy["leg"] == "hh"]),
        "files": files,
        "rejected": rejected,
        "source": (
            "data/waha basis + data/Waha_basis_BDH_files (BWAHM) and "
            "data/Re__blmbg_waha (NG), last valid print per expired delivery month; "
            "security codes parsed by pricing/net-storage/src/curve.py"
        ),
    }


def load_backtest(history: dict) -> dict:
    """The published nowcast backtest, and its basis form where derivable.

    `backtest.csv` is in OUTRIGHT dollars. Putting it on a basis chart needs
    a realised Henry Hub for the same month, and the Bloomberg archive only
    reaches back to delivery 2025-01, so only the overlap converts. The rest
    is carried as outright and the page does not pretend otherwise.
    """
    frame = pd.read_csv(NETBACK / "backtest.csv")
    hh = history.get("hh", {})
    rows = []
    for row in frame.itertuples():
        month = str(row.month)
        settle = hh.get(month, {}).get("last")
        rows.append(
            {
                "month": month,
                "predicted": round(float(row.predicted), 4),
                "realised": round(float(row.realised), 4),
                "predicted_basis": (
                    None if settle is None else round(float(row.predicted) - settle, 4)
                ),
                "realised_basis": (
                    None if settle is None else round(float(row.realised) - settle, 4)
                ),
            }
        )
    converted = sum(1 for r in rows if r["realised_basis"] is not None)
    return {
        "rows": rows,
        "converted": converted,
        "source": "pricing/waha_netback/runs/forecast/backtest.csv",
        "note": (
            f"{len(rows)} nowcast months, {converted} of them convertible to basis "
            "(a realised Henry Hub for the same delivery month only exists in the "
            "Bloomberg archive from 2025-01). The backtest's `realised` is the "
            "month's AVERAGE daily spot; the history line on chart 1 is the "
            "monthly contract's final print. They are different objects."
        ),
    }


def _greedy_rung(must_leave: float, rows: list[tuple[str, float, float]]):
    """`(netback, route)` for the marginal route, by the same greedy rule as
    `lp.greedy_dual`. Only the route name is extra; `build_egress_grid`
    asserts the netback agrees with `lp.greedy_dual` at every grid point, so
    this cannot drift into being a second, differently-wrong model."""
    ordered = sorted(rows, key=lambda route: -route[1])
    remaining = float(must_leave)
    for name, netback, capacity in ordered:
        if remaining <= capacity:
            return netback, name
        remaining -= capacity
    return None, None


def build_egress_grid(months: list[str]) -> dict:
    """The model's basis for every month across a grid of egress values.

    This is the physical driver made sliderable. For each delivery month the
    route stack is built once, then the LP's dual is read off the greedy
    equivalent at each egress value -- microseconds each, so the whole grid is
    free -- and Henry Hub for that month is subtracted to get a basis.

    The answer is a STEP function of egress: the dual is the marginal route's
    netback, and the marginal route only changes when a capacity boundary is
    crossed. Nothing here smooths it.
    """
    sys.path.insert(0, str(NETBACK_SRC))
    sys.path.insert(0, str(REPO / "pricing"))
    import lp  # noqa: PLC0415
    import publish  # noqa: PLC0415
    import stack  # noqa: PLC0415

    residual = publish._residual_spread()
    oil = publish.resolve_wti_midland()
    hub = publish.henry_hub_forward()
    destinations = publish._destination_prices(months)

    n = int(round((EGRESS_HI - EGRESS_LO) / EGRESS_STEP)) + 1
    axis = [round(EGRESS_LO + i * EGRESS_STEP, 2) for i in range(n)]

    by_month: dict[str, list[float]] = {}
    route_names: dict[str, list[str]] = {}
    stacks: dict[str, list[dict]] = {}
    for month in months:
        prices = {
            route: book[month] for route, book in destinations.items() if month in book
        }
        routes = stack.netbacks(
            month,
            prices,
            wti_midland=oil,
            residual_spread_usd=residual,
        )
        rows = [
            (r.route, float(r.netback_usd_mmbtu), float(r.capacity_bcf_d))
            for r in routes.itertuples()
        ]
        settle = hub[month]
        ordered = sorted(rows, key=lambda route: -route[1])
        cumulative, running = [], 0.0
        for name, netback, capacity in ordered:
            running += capacity
            cumulative.append(
                {
                    "route": name,
                    "netback": round(netback, 4),
                    "basis": round(netback - settle, 4),
                    "capacity": round(capacity, 4),
                    "cumulative": round(running, 4),
                }
            )
        stacks[month] = cumulative

        values, marginal = [], []
        for egress in axis:
            netback, name = _greedy_rung(egress, rows)
            # The greedy walk and the LP dual are the same number; the
            # project keeps a test on that and this keeps it true here too.
            assert netback == lp.greedy_dual(egress, rows), (month, egress)
            values.append(round(netback - settle, 4))
            marginal.append(name)
        by_month[month] = values
        route_names[month] = marginal

    return {
        "axis": axis,
        "lo": EGRESS_LO,
        "hi": EGRESS_HI,
        "step": EGRESS_STEP,
        "basis": by_month,
        "marginal": route_names,
        "stack": stacks,
        "henry_hub": {m: round(float(hub[m]), 4) for m in months},
        "residual_spread_usd": round(float(residual), 4),
        "wti_midland": round(float(oil), 3),
        "note": (
            "Basis = (marginal route's netback at this egress) minus the Henry Hub "
            "forward for the month. A STEP function: the price is flat over wide "
            "ranges of egress and then drops when a capacity boundary is crossed. "
            "The steps are the finding and are drawn unsmoothed."
        ),
        "source": (
            "pricing/waha_netback/src/lp.py::greedy_dual on "
            "stack.netbacks(month, ...), checked equal to the LP dual at every "
            "grid point at build time"
        ),
    }


def unmodelled_additions(months: list[str]) -> dict:
    """Low-confidence takeaway additions dated inside the published strip."""
    adds = pd.read_csv(ADDITIONS)
    first = min(months)
    inside = adds[
        (adds["approx_in_service"] >= first) & (adds["confidence"] == "low")
    ]
    inside = inside[inside["approx_in_service"] <= "2027-12"]
    return {
        "bcf_d": round(float(inside["capacity_added_bcfd"].sum()), 2),
        "pipelines": [
            f"{r.pipeline} {r.capacity_added_bcfd} Bcf/d ({r.approx_in_service})"
            for r in inside.itertuples()
        ],
        "source": "pricing/net_exports/reference_capacity_balance/data/"
        "permian_takeaway_additions.csv (confidence=low, in service inside the strip)",
    }


def collect() -> dict:
    netback = pd.read_csv(NETBACK / "waha_netback.csv")
    scen = pd.read_csv(NETBACK / "waha_netback_scenarios.csv")
    nb_summary = json.loads((NETBACK / "summary.json").read_text())
    price = pd.read_csv(PRICE / "waha_price.csv")
    pr_summary = json.loads((PRICE / "summary.json").read_text())

    months = sorted(str(m) for m in netback["period"].unique())
    scenarios = _scenario_order([str(s) for s in netback["scenario"].unique()])

    price_month = price[
        (price["period_type"] == "month") & (price["period"].isin(months))
    ]

    anchor = "2026-11-21"  # stack.py: capacity.ANCHOR_SURVEY_DATE

    must_leave: dict[str, dict[str, float]] = {}
    for row in scen.itertuples():
        must_leave.setdefault(str(row.period), {})[str(row.scenario)] = round(
            float(row.must_leave), 3
        )

    history = load_realised_history(before=min(months))
    days = {m: calendar.monthrange(int(m[:4]), int(m[5:7]))[1] for m in months}
    risk = load_risk()

    return {
        "generated_at": pd.Timestamp.now("UTC").strftime("%Y-%m-%d %H:%M UTC"),
        "issued_at": str(netback["issued_at"].iloc[0]),
        "source_vintage": str(netback["source_vintage"].iloc[0]),
        "months": months,
        "scenarios": scenarios,
        "days": days,
        # The size the page opens on, derived from the size the risk run itself
        # approved. See default_notional_mmbtu_per_day: an over-limit default is
        # wrong even when the panel reports the breach.
        "default_notional_mmbtu_per_day": default_notional_mmbtu_per_day(
            risk, days, months),
        "netback_basis": _pivot(netback, "WahaNetbackBasis"),
        "netback_outright": _pivot(netback, "WahaNetback"),
        "price_basis": _pivot(price_month, "WahaBasis"),
        "price_outright": _pivot(price_month, "WahaPrice"),
        "must_leave": must_leave,
        "marginal_route": nb_summary.get("marginal_route", {}),
        "band_diagnosis": nb_summary.get("band_diagnosis", {}).get("months", {}),
        "band_notes": {
            k: v
            for k, v in nb_summary.get("band_diagnosis", {}).items()
            if k != "months"
        },
        "market_basis": load_market_basis(),
        "risk": risk,
        "history": history,
        "backtest": load_backtest(history),
        "egress": build_egress_grid(months),
        "honesty": {
            "netback": {
                "validated": nb_summary.get("validated"),
                "validated_reason": nb_summary.get("validated_reason"),
                "backtest_metrics": nb_summary.get("backtest_metrics", {}),
                "limits": nb_summary.get("limits", []),
            },
            "price": {
                "validated": pr_summary.get("validated"),
                "validated_reason": pr_summary.get("validated_reason"),
                "coverage": pr_summary.get("coverage", {}).get("share"),
                "coverage_months": pr_summary.get("coverage", {}).get("months"),
                "coverage_in_sample": pr_summary.get("coverage", {}).get("in_sample"),
            },
            "stated": STATED_CONSTANTS,
            "capacity_anchor": {
                "anchor_survey_date": anchor,
                "source": "pricing/waha_netback/src/stack.py "
                "(capacity.ANCHOR_SURVEY_DATE)",
                "note": "Every published delivery month is after the anchor survey, "
                "so the capacity read is stale from 2026-12 onward.",
                "additions": unmodelled_additions(months),
            },
        },
    }


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Waha-Henry Basis Calendar Spread</title>
<style>
 body{font:13px/1.45 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;
      margin:0;padding:18px 22px 60px;color:#111;background:#fff;max-width:1100px}
 h1{font-size:19px;margin:0 0 2px}
 h2{font-size:14px;margin:26px 0 8px;border-bottom:1px solid #ccc;padding-bottom:3px}
 .sub{color:#666;font-size:11px;margin-bottom:16px}
 table{border-collapse:collapse;font-size:12px;margin:6px 0}
 th,td{border:1px solid #ccc;padding:3px 7px;text-align:right}
 th{background:#f2f2f2;text-align:right;font-weight:600}
 td.l,th.l{text-align:left}
 tr.env td{background:#f7f7f7;font-weight:600}
 .ctl{display:flex;gap:18px;align-items:flex-end;flex-wrap:wrap;
      background:#f7f7f7;border:1px solid #ccc;padding:10px 12px}
 .ctl label{display:block;font-size:11px;color:#555;margin-bottom:3px}
 select,input{font:13px inherit;padding:3px 5px;border:1px solid #999}
 input[type=range]{padding:0;border:0;vertical-align:middle}
 .leg{border:1px solid #999;background:#fff;padding:7px 10px}
 .leg b{font-size:11px;letter-spacing:.4px;color:#333}
 .dir{display:inline-flex;border:1px solid #999}
 .dir button{font:12px inherit;padding:3px 10px;border:0;background:#fff;
      cursor:pointer;color:#444}
 .dir button.on{background:#36609a;color:#fff;font-weight:600}
 .dir button.on.sh{background:#b00}
 .cards{display:flex;gap:10px;flex-wrap:wrap;margin:12px 0}
 .card{border:1px solid #ccc;padding:8px 12px;min-width:150px}
 .card .k{font-size:10px;color:#666;text-transform:uppercase;letter-spacing:.4px}
 .card .v{font-size:20px;font-weight:600;margin-top:2px}
 .card .n{font-size:10px;color:#777;margin-top:2px}
 .warn{border:2px solid #b00;background:#fff4f4;padding:10px 14px;margin:14px 0}
 .warn h3{margin:0 0 6px;font-size:13px;color:#b00}
 .warn ul{margin:0;padding-left:18px}
 .warn li{margin-bottom:6px}
 .src{color:#777;font-size:10px}
 code{font-size:11px;background:#f0f0f0;padding:0 3px}
 .pos{color:#060}.neg{color:#b00}
 details{margin-top:8px;font-size:11px}
 .bars{margin:8px 0}
 .chart{border:1px solid #ccc;margin:8px 0;background:#fff;overflow-x:auto}
 .legend{font-size:11px;color:#444;margin:4px 0 2px}
 .legend span{margin-right:14px;white-space:nowrap}
 .sw{display:inline-block;width:18px;height:3px;vertical-align:2px;margin-right:4px}
 .big{font-size:30px;font-weight:700;letter-spacing:-.5px}
 .sliderow{display:flex;gap:14px;align-items:center;flex-wrap:wrap;margin:6px 0}
 .sliderow .lab{font-size:11px;color:#555;min-width:210px}
 .note{font-size:11px;color:#444;background:#f7f7f7;border-left:3px solid #999;
      padding:6px 9px;margin:6px 0}
</style>
</head>
<body>
<h1>Waha-Henry basis: calendar spread tool</h1>
<div class="sub" id="stamp"></div>

<div class="warn">
<h3>READ THIS FIRST &mdash; NEITHER MODEL IS VALIDATED</h3>
<ul id="honesty"></ul>
</div>

<h2>1. Build the spread &mdash; you pick both sides</h2>
<div class="ctl">
  <div class="leg"><b>LEG A</b><br>
    <select id="mA"></select>
    <span class="dir"><button id="dAl" data-leg="A" data-dir="1">LONG</button>
    <button id="dAs" data-leg="A" data-dir="-1">SHORT</button></span>
  </div>
  <div class="leg"><b>LEG B</b><br>
    <select id="mB"></select>
    <span class="dir"><button id="dBl" data-leg="B" data-dir="1">LONG</button>
    <button id="dBs" data-leg="B" data-dir="-1">SHORT</button></span>
  </div>
  <div><label for="notional">Notional (MMBtu/d, each leg)</label>
       <input id="notional" type="number" value="__DEFAULT_NOTIONAL__"
              step="1000" min="0"></div>
  <div><label for="model">Model</label><select id="model">
       <option value="netback">waha_netback (LP dual)</option>
       <option value="price">waha_price (Monte Carlo)</option>
       </select></div>
</div>
<div class="sub" id="position"></div>

<div class="cards" id="cards"></div>
<div class="sub" id="pnlnote"></div>

<h2>2. The risk model on that spread &mdash; stress losses, limits, margin</h2>
<div id="risk"></div>

<h2>3. The curve &mdash; realised, forward, model, nine-scenario envelope</h2>
<div class="sliderow">
  <span class="lab">Realised months to show left of the forward</span>
  <select id="hwin">
    <option value="0">none</option>
    <option value="6">last 6</option>
    <option value="12" selected>last 12</option>
    <option value="99">all</option>
  </select>
</div>
<div class="legend" id="legend1"></div>
<div class="chart" id="chart1"></div>
<div class="note" id="note1"></div>

<h2>4. The payoff &mdash; P&amp;L against the spread at exit</h2>
<div class="sliderow">
  <span class="lab">If the spread at exit is&hellip;</span>
  <input id="sx" type="range" style="width:420px">
  <span id="sxv" style="font-variant-numeric:tabular-nums"></span>
  <button id="sxreset">reset to market</button>
</div>
<div class="sliderow">
  <span class="lab">Basis LEVEL at exit (midpoint of the two legs)</span>
  <input id="sl" type="range" style="width:420px">
  <span id="slv" style="font-variant-numeric:tabular-nums"></span>
  <span class="src" id="slnote"></span>
</div>
<div class="big" id="payreadout"></div>
<div class="legend" id="legend2"></div>
<div class="chart" id="chart2"></div>
<div class="note" id="note2"></div>

<h2>5. The physical driver &mdash; slide EGRESS and watch both legs re-price</h2>
<div class="sliderow">
  <span class="lab" id="eAlab"></span>
  <input id="eA" type="range"><span id="eAv" style="font-variant-numeric:tabular-nums"></span>
</div>
<div class="sliderow">
  <span class="lab" id="eBlab"></span>
  <input id="eB" type="range"><span id="eBv" style="font-variant-numeric:tabular-nums"></span>
</div>
<div class="sliderow">
  <label><input type="checkbox" id="elink"> move both legs by the same Bcf/d</label>
  <label><input type="checkbox" id="ezoom"> hide the shut-in rung (zoom the top steps)</label>
  <button id="ereset">reset to published egress</button>
</div>
<div class="cards" id="ecards"></div>
<div class="legend" id="legend3"></div>
<div class="chart" id="chart3"></div>
<div class="note" id="note3"></div>

<h2>6. The two legs, both models, and the market</h2>
<table id="legs"></table>

<h2>7. The spread across all nine scenarios</h2>
<table id="scen"></table>
<div class="bars" id="bars"></div>

<h2>8. Month-by-month basis (base scenario)</h2>
<table id="strip"></table>

<h2>9. Everything we know is wrong with this</h2>
<div id="limits"></div>

<script type="application/json" id="payload">__PAYLOAD__</script>
<script>
const D = JSON.parse(document.getElementById('payload').textContent);
const f2 = x => (x===null||x===undefined||isNaN(x)) ? '--' : x.toFixed(2);
const f3 = x => (x===null||x===undefined||isNaN(x)) ? '--' : x.toFixed(3);
const sgn = x => (x===null||x===undefined||isNaN(x)) ? '' : (x>=0?'pos':'neg');
/* Rounding to whole dollars first, so a -1e-11 float does not print "-$0". */
const money = x => (x===null||x===undefined||isNaN(x)) ? '--'
  : (Math.round(x)<0?'-$':'$') +
    Math.abs(Math.round(x)).toLocaleString(undefined,{maximumFractionDigits:0});
const esc = s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;');

document.getElementById('stamp').textContent =
  'Built ' + D.generated_at + ' | model issued_at ' + D.issued_at +
  ' | source vintage ' + D.source_vintage +
  ' | delivery months ' + D.months[0] + '..' + D.months[D.months.length-1] +
  ' | nine scenarios: ' + D.scenarios.join(', ');

/* ---------- honesty panel: nothing here is behind a toggle ---------- */
const H = D.honesty, S = H.stated;
const bt = H.netback.backtest_metrics;
const fb = S.forward_benchmark, bc = S.band_coverage;
const li = [];
li.push('<b>validated: false for BOTH models.</b> waha_netback: <code>validated=' +
  H.netback.validated + '</code>. waha_price: <code>validated=' + H.price.validated +
  '</code>. <span class="src">pulled from each run\\'s summary.json</span>');
li.push('<b>The netback backtest is a NOWCAST, not a forecast.</b> MAE $' +
  f2(bt.mae) + ', correlation ' + (bt.correlation>=0?'+':'') + f3(bt.correlation) +
  ', R2 ' + (bt.r2>=0?'+':'') + f2(bt.r2) + ' over ' + bt.n + ' months (mean error +$' +
  f2(bt.me) + ', direction ' + (100*bt.direction).toFixed(0) + '%). ' + S.nowcast.note +
  ' <span class="src">metrics pulled from summary.json/backtest_metrics; nowcast ' +
  'characterisation stated in ' + S.nowcast.source + '</span>');
li.push('<b>The market\\'s own Waha forward beats the model.</b> Forward MAE $' +
  f2(fb.market_mae) + ' vs model $' + f2(fb.model_mae) + '; correlation +' +
  f3(fb.market_correlation) + ' vs +' + f3(fb.model_correlation) + '; R2 +' +
  f2(fb.market_r2) + ' vs +' + f2(fb.model_r2) + '. Plain persistence also wins at $' +
  f2(fb.persistence_mae) + '. ' + fb.note +
  ' <span class="src">STATED CONSTANTS, source: ' + fb.source + '</span>');
li.push('<b>Band coverage is ' + (100*bc.share).toFixed(0) + '%</b> &mdash; the published band ' +
  'contains the realised monthly average ' + bc.inside + ' times in ' + bc.n + '. ' +
  bc.note + ' Misses go both ways (' + bc.misses_above + ' above, ' + bc.misses_below +
  ' below), so no shift fixes it. An ~$' + f2(bc.width_for_80pc) +
  ' band would be needed for 80% coverage. ' +
  '<span class="src">STATED CONSTANTS, source: ' + bc.source + '</span>');
li.push('<b>The capacity anchor is stale and the boundary is uncertain by ' +
  H.capacity_anchor.additions.bcf_d + ' Bcf/d of unmodelled additions.</b> Anchor survey ' +
  H.capacity_anchor.anchor_survey_date + '; ' + H.capacity_anchor.note +
  ' Low-confidence additions inside the strip: ' +
  H.capacity_anchor.additions.pipelines.join('; ') + '. <span class="src">anchor from ' +
  H.capacity_anchor.source + '; additions summed from ' +
  H.capacity_anchor.additions.source + '</span>');
li.push('<b>The risk model computes no VaR, so section 2 shows none.</b> It ' +
  'produces stress losses against dollar budgets, an assumed margin ' +
  'and a covariance volatility &mdash; no quantile, no confidence level, no ' +
  'holding period. ' + S.risk_no_var.note +
  ' <span class="src">STATED CONSTANTS, source: ' + S.risk_no_var.source +
  '</span>');
li.push('<b>The two models disagree, and section 7 shows by how much.</b> They are ' +
  'different objects: waha_netback is the dual of a disposal LP (a step function of ' +
  'how much gas must leave) and waha_price is a 20,000-path Monte Carlo. waha_price\\'s ' +
  'own verdict on itself: <i>' + (H.price.validated_reason||'').slice(0,320) +
  '...</i> <span class="src">pulled from waha_price summary.json/validated_reason</span>');
document.getElementById('honesty').innerHTML = li.map(x=>'<li>'+x+'</li>').join('');

/* ---------- data accessors ---------- */
const nbB = (m,s) => (D.netback_basis[m]||{})[s];
const prB = (m,s) => (D.price_basis[m]||{})[s];
const mkt = m => (D.market_basis[m]||{}).last;
const hist = m => (D.history.basis[m]||{}).last;
const EG = D.egress;
const egIndex = e => Math.max(0, Math.min(EG.axis.length-1,
  Math.round((e - EG.lo)/EG.step)));
const egBasis = (m,e) => (EG.basis[m]||[])[egIndex(e)];
const egRoute = (m,e) => (EG.marginal[m]||[])[egIndex(e)];
const mustLeave = (m,s) => (D.must_leave[m]||{})[s];

/* ---------- state: nothing about direction is forced ----------
   `ifSpread` and `level` live here rather than in the range inputs because a
   range input silently clamps a value set before its own min/max are known,
   and both axes are rescaled from the data on every render. null means
   "take the default from the market". */
const st = {dirA: 1, dirB: -1, ifSpread: null, level: null};

/* ---------- controls ---------- */
const mA = document.getElementById('mA'), mB = document.getElementById('mB');
D.months.forEach((m,i) => {
  mA.add(new Option(m, m, i===0, i===0));
  mB.add(new Option(m, m, i===1, i===1));
});
document.querySelectorAll('.dir button').forEach(b => b.addEventListener('click', () => {
  st['dir'+b.dataset.leg] = Number(b.dataset.dir);
  render();
}));
['mA','mB','notional','model'].forEach(id =>
  document.getElementById(id).addEventListener('input', () => { resetSliders(); render(); }));

const sx = document.getElementById('sx'), sl = document.getElementById('sl');
const eA = document.getElementById('eA'), eB = document.getElementById('eB');
[eA,eB].forEach(s => { s.min = EG.lo; s.max = EG.hi; s.step = EG.step; });
sx.addEventListener('input', () => { st.ifSpread = Number(sx.value); render(); });
sl.addEventListener('input', () => { st.level = Number(sl.value); render(); });
document.getElementById('ezoom').addEventListener('input', render);
document.getElementById('hwin').addEventListener('input', render);
let linking = false;
function egressMoved(which){
  if (document.getElementById('elink').checked && !linking) {
    linking = true;
    const other = which===eA ? eB : eA;
    const delta = Number(which.value) - Number(which.dataset.prev||which.value);
    other.value = Math.max(EG.lo, Math.min(EG.hi, Number(other.value) + delta));
    linking = false;
  }
  which.dataset.prev = which.value;
  render();
}
eA.addEventListener('input', () => egressMoved(eA));
eB.addEventListener('input', () => egressMoved(eB));
document.getElementById('ereset').addEventListener('click', () => { resetEgress(); render(); });
document.getElementById('sxreset').addEventListener('click', () => { resetSpread(); render(); });
document.getElementById('elink').addEventListener('change', () => {
  eA.dataset.prev = eA.value; eB.dataset.prev = eB.value;
});

function resetEgress(){
  const a = mustLeave(mA.value,'base'), b = mustLeave(mB.value,'base');
  eA.value = a===undefined ? 22 : a;
  eB.value = b===undefined ? 22 : b;
  eA.dataset.prev = eA.value; eB.dataset.prev = eB.value;
}
function resetSpread(){ st.ifSpread = null; st.level = null; }
function resetSliders(){ resetEgress(); resetSpread(); }

/* ---------- entry: the market forward, falling back to the model ---------- */
function entryLegs(){
  const a = mkt(mA.value), b = mkt(mB.value);
  const which = document.getElementById('model').value;
  const get = which==='netback' ? nbB : prB;
  return {
    a: a===undefined ? (get(mA.value,'base')===undefined?null:get(mA.value,'base')) : a,
    b: b===undefined ? (get(mB.value,'base')===undefined?null:get(mB.value,'base')) : b,
    from: (a===undefined||b===undefined) ? 'MODEL (no market print)' : 'market forward'
  };
}

/* ---------- P&L. MIRROR of build.pnl() in build.py. ----------
   The two exit legs come out of (spread, level):
     basis_a = level + spread/2 ; basis_b = level - spread/2
   so one x axis works for any pair of directions. For a true spread
   (dA = -dB) the level cancels and the line has slope per*(dA-dB)/2 =
   per*dA. For dA = dB the spread has NO slope and the level drives it,
   which the page states rather than hides. */
function perDollar(){
  const notional = Math.max(0, Number(document.getElementById('notional').value)||0);
  return notional * D.days[mA.value];
}
function pnl(spread, level){
  const e = entryLegs();
  if (e.a===null || e.b===null) return NaN;
  const per = perDollar();
  const bA = level + spread/2, bB = level - spread/2;
  return per * (st.dirA*(bA - e.a) + st.dirB*(bB - e.b));
}
function payoffSlope(){ const per = perDollar(); return per * (st.dirA - st.dirB) / 2; }
function breakEven(level){
  const e = entryLegs();
  if (e.a===null || e.b===null || st.dirA===st.dirB) return null;
  const num = (st.dirA*e.a + st.dirB*e.b) - (st.dirA+st.dirB)*level;
  return num / ((st.dirA - st.dirB)/2);
}

/* ================= tiny SVG kit: no library, no CDN ================= */
function sc(d0,d1,r0,r1){
  if (d1===d0) d1 = d0 + 1e-9;
  return v => r0 + (v-d0)*(r1-r0)/(d1-d0);
}
function ticks(lo,hi,n){
  const span = hi-lo || 1;
  const raw = span/n;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1,2,2.5,5,10].map(m=>m*mag).find(s=>s>=raw) || 10*mag;
  const out = [];
  for (let v=Math.ceil(lo/step)*step; v<=hi+1e-9; v+=step) out.push(Number(v.toFixed(6)));
  return out;
}
function poly(points, stroke, width, dash){
  if (!points.length) return '';
  return '<polyline points="' + points.map(p=>p[0].toFixed(1)+','+p[1].toFixed(1)).join(' ') +
    '" fill="none" stroke="'+stroke+'" stroke-width="'+(width||1.5)+'"' +
    (dash?' stroke-dasharray="'+dash+'"':'') + ' />';
}
function area(points, fill){
  if (!points.length) return '';
  return '<path d="M' + points.map(p=>p[0].toFixed(1)+','+p[1].toFixed(1)).join('L') +
    'Z" fill="'+fill+'" stroke="none" />';
}
function vline(x,y0,y1,stroke,dash){
  return '<path d="M'+x.toFixed(1)+','+y0.toFixed(1)+'L'+x.toFixed(1)+','+y1.toFixed(1)+
    '" stroke="'+stroke+'" stroke-width="1"'+(dash?' stroke-dasharray="'+dash+'"':'')+' />';
}
function hline(y,x0,x1,stroke,dash){
  return '<path d="M'+x0.toFixed(1)+','+y.toFixed(1)+'L'+x1.toFixed(1)+','+y.toFixed(1)+
    '" stroke="'+stroke+'" stroke-width="1"'+(dash?' stroke-dasharray="'+dash+'"':'')+' />';
}
function dot(x,y,r,fill,stroke){
  return '<circle cx="'+x.toFixed(1)+'" cy="'+y.toFixed(1)+'" r="'+r+'" fill="'+fill+
    '"'+(stroke?' stroke="'+stroke+'" stroke-width="1.5"':'')+' />';
}
function sq(x,y,r,fill){
  return '<rect x="'+(x-r).toFixed(1)+'" y="'+(y-r).toFixed(1)+'" width="'+(2*r)+
    '" height="'+(2*r)+'" fill="'+fill+'" />';
}
function txt(x,y,s,size,anchor,fill,weight){
  return '<text x="'+x.toFixed(1)+'" y="'+y.toFixed(1)+'" font-size="'+(size||10)+
    '" text-anchor="'+(anchor||'start')+'" fill="'+(fill||'#333')+'"' +
    (weight?' font-weight="'+weight+'"':'') + '>' + esc(s) + '</text>';
}
function yAxis(yv, lo, hi, x0, x1, fmt){
  let s = '';
  ticks(lo,hi,5).forEach(t => {
    const y = yv(t);
    s += hline(y, x0, x1, '#eee') + txt(x0-6, y+3.5, (fmt||f2)(t), 10, 'end', '#666');
  });
  return s;
}
const COL = {hist:'#777', mkt:'#111', model:'#36609a', band:'#cfdcee',
             legA:'#0a7', legB:'#c50', pnl:'#36609a', scen:'#8aa6c8', eg:'#36609a'};
function swatch(c, label, dash){
  return '<span><span class="sw" style="background:'+(dash?'none':c)+
    (dash?';border-top:3px dashed '+c:'')+'"></span>'+label+'</span>';
}

/* ================= chart 1: the curve ================= */
function drawCurve(){
  const which = document.getElementById('model').value;
  const get = which==='netback' ? nbB : prB;
  const window = Number(document.getElementById('hwin').value);
  const histAll = Object.keys(D.history.basis).sort();
  const histMonths = window ? histAll.slice(-window) : [];
  const all = histMonths.concat(D.months);
  const W = Math.max(960, 46*all.length + 110), Hh = 348;
  const L = 56, R = 16, T = 26, B = 72;
  const xv = sc(0, all.length-1, L, W-R);

  const vals = [];
  all.forEach(m => {
    [hist(m), mkt(m), get(m,'base')].forEach(v => { if (v!==undefined&&v!==null) vals.push(v); });
    D.scenarios.forEach(s => { const v = get(m,s); if (v!==undefined) vals.push(v); });
  });
  let lo = Math.min(...vals), hi = Math.max(...vals);
  const pad = (hi-lo)*0.12 || 0.5; lo -= pad; hi += pad;
  const yv = sc(lo, hi, Hh-B, T);

  let s = '<svg width="'+W+'" height="'+Hh+'">';
  s += yAxis(yv, lo, hi, L, W-R);
  s += txt(4, 11, 'Waha basis, $/MMBtu', 10, 'start', '#666');

  /* nine-scenario envelope, forward months only */
  const hiPts = [], loPts = [];
  D.months.forEach(m => {
    const v = D.scenarios.map(x=>get(m,x)).filter(x=>x!==undefined);
    if (!v.length) return;
    const i = all.indexOf(m);
    hiPts.push([xv(i), yv(Math.max(...v))]);
    loPts.push([xv(i), yv(Math.min(...v))]);
  });
  if (hiPts.length) s += area(hiPts.concat(loPts.slice().reverse()), COL.band);

  /* realised history, then the market forward, then the model */
  s += poly(histMonths.filter(m=>hist(m)!==undefined)
        .map(m=>[xv(all.indexOf(m)), yv(hist(m))]), COL.hist, 1.5);
  histMonths.forEach(m => { if (hist(m)!==undefined) s += dot(xv(all.indexOf(m)), yv(hist(m)), 2, COL.hist); });

  const mktPts = D.months.filter(m=>mkt(m)!==undefined)
        .map(m=>[xv(all.indexOf(m)), yv(mkt(m))]);
  s += poly(mktPts, COL.mkt, 2);
  mktPts.forEach(p => { s += dot(p[0], p[1], 3, '#fff', COL.mkt); });

  const mdPts = D.months.filter(m=>get(m,'base')!==undefined)
        .map(m=>[xv(all.indexOf(m)), yv(get(m,'base'))]);
  s += poly(mdPts, COL.model, 2, '5,3');
  mdPts.forEach(p => { s += sq(p[0], p[1], 3, COL.model); });

  /* the nowcast backtest, in basis, where a realised Henry Hub exists */
  D.backtest.rows.forEach(r => {
    if (r.realised_basis===null) return;
    const i = all.indexOf(r.month);
    if (i < 0) return;
    s += dot(xv(i), yv(r.realised_basis), 2.5, '#fff', '#060');
    if (r.predicted_basis!==null) s += sq(xv(i), yv(r.predicted_basis), 2.5, '#0a0');
  });

  /* forward boundary, labelled at the foot so it clears the bracket */
  const fx = xv(all.indexOf(D.months[0]) - 0.5);
  s += vline(fx, T, Hh-B, '#b00', '4,3');
  s += txt(fx+4, Hh-B-5, 'forward strip ->', 10, 'start', '#b00', 600);
  if (histMonths.length) s += txt(fx-4, Hh-B-5, '<- realised', 10, 'end', '#b00', 600);

  /* the two selected legs: markers plus a bracket showing the spread */
  const ia = all.indexOf(mA.value), ib = all.indexOf(mB.value);
  const ba = get(mA.value,'base'), bb = get(mB.value,'base');
  if (ba!==undefined && bb!==undefined) {
    const xa = xv(ia), xb = xv(ib), ya = yv(ba), yb = yv(bb);
    s += vline(xa, T, Hh-B, COL.legA, '2,2') + vline(xb, T, Hh-B, COL.legB, '2,2');
    s += dot(xa, ya, 6, 'none', COL.legA) + dot(xb, yb, 6, 'none', COL.legB);
    /* the bracket: a vertical pair at the two legs joined at the top */
    const top = Math.min(ya, yb) - 16;
    s += '<path d="M'+xa.toFixed(1)+','+ya.toFixed(1)+'L'+xa.toFixed(1)+','+top.toFixed(1)+
         'L'+xb.toFixed(1)+','+top.toFixed(1)+'L'+xb.toFixed(1)+','+yb.toFixed(1)+
         '" fill="none" stroke="#333" stroke-width="1.2" />';
    s += txt((xa+xb)/2, top-4, 'spread A' + (st.dirA>0?' long':' short') + ' / B' +
      (st.dirB>0?' long':' short') + '  $' + f3(ba-bb), 11, 'middle', '#111', 600);
    s += txt(xa, Hh-18, (st.dirA>0?'LONG ':'SHORT ')+'A', 10, 'middle', COL.legA, 600);
    s += txt(xb, Hh-6, (st.dirB>0?'LONG ':'SHORT ')+'B', 10, 'middle', COL.legB, 600);
  }

  s += hline(Hh-B, L, W-R, '#333');
  all.forEach((m,i) => {
    const x = xv(i);
    s += vline(x, Hh-B, Hh-B+3, '#333');
    s += '<text transform="translate('+x.toFixed(1)+','+(Hh-B+15)+') rotate(-45)" ' +
         'font-size="9" text-anchor="end" fill="'+
         (D.months.indexOf(m)>=0?'#111':'#777')+'">'+m+'</text>';
  });
  s += '</svg>';
  document.getElementById('chart1').innerHTML = s;

  document.getElementById('legend1').innerHTML =
    swatch(COL.hist,'realised basis (final BWAHM print, showing '+histMonths.length+
      ' of '+histAll.length+' expired months)') +
    swatch(COL.mkt,'market forward basis (newest BWAHM print)') +
    swatch(COL.model,(which==='netback'?'waha_netback':'waha_price')+' base prediction',1) +
    swatch(COL.band,'nine-scenario envelope') +
    swatch('#0a0','nowcast backtest (predicted square / realised circle)') +
    swatch(COL.legA,'leg A') + swatch(COL.legB,'leg B');

  document.getElementById('note1').innerHTML =
    'X axis is delivery month; realised months sit left of the red boundary, the ' +
    'forward strip right of it. The history line is the <b>last valid print of each ' +
    'expired BWAHM monthly contract</b> &mdash; where the contract went off the board, ' +
    'NOT the realised average of daily spot, which is what the backtest is scored ' +
    'against. ' + esc(D.backtest.note) + ' ' + D.history.rejected + ' archived print(s) ' +
    'were dropped as implausible (the documented BWAHM J26 sign flip). ' +
    '<span class="src">history: ' + esc(D.history.source) + '</span>';
}

/* ================= chart 2: the payoff ================= */
function drawPayoff(){
  const which = document.getElementById('model').value;
  const get = which==='netback' ? nbB : prB;
  const e = entryLegs();
  const entry = (e.a===null||e.b===null) ? null : e.a - e.b;

  /* the LEVEL axis: every basis the data knows about, padded */
  const lvls = [];
  D.months.forEach(m => { if (mkt(m)!==undefined) lvls.push(mkt(m));
                          if (get(m,'base')!==undefined) lvls.push(get(m,'base')); });
  const llo = Math.min(...lvls)-1.5, lhi = Math.max(...lvls)+1.5;
  if (st.level===null || st.level<llo || st.level>lhi)
    st.level = (e.a===null||e.b===null) ? (llo+lhi)/2 : (e.a+e.b)/2;
  sl.min = llo.toFixed(2); sl.max = lhi.toFixed(2); sl.step = 0.01;
  sl.value = st.level;
  const level = st.level;

  const base = (get(mA.value,'base')===undefined||get(mB.value,'base')===undefined)
    ? null : get(mA.value,'base')-get(mB.value,'base');
  const scenSpreads = D.scenarios.map(s => {
    const a = get(mA.value,s), b = get(mB.value,s);
    return {s, v:(a===undefined||b===undefined)?null:a-b,
            lvl:(a===undefined||b===undefined)?level:(a+b)/2};
  });
  const egSpread = (egBasis(mA.value, Number(eA.value))===undefined ||
                    egBasis(mB.value, Number(eB.value))===undefined) ? null
    : egBasis(mA.value, Number(eA.value)) - egBasis(mB.value, Number(eB.value));

  const pts = [entry, base, egSpread].concat(scenSpreads.map(x=>x.v))
    .filter(v=>v!==null && !isNaN(v));
  let lo = Math.min(...pts), hi = Math.max(...pts);
  const half = Math.max((hi-lo)*0.9, 0.75);
  lo -= half; hi += half;
  if (st.ifSpread===null || st.ifSpread<lo || st.ifSpread>hi)
    st.ifSpread = (entry===null?0:entry);
  sx.min = lo.toFixed(2); sx.max = hi.toFixed(2); sx.step = 0.01;
  sx.value = st.ifSpread;

  const W = 960, Hh = 320, L = 78, R = 150, T = 16, B = 44;
  const xv = sc(lo, hi, L, W-R);
  const yEnds = [pnl(lo, level), pnl(hi, level)]
    .concat(scenSpreads.filter(x=>x.v!==null).map(x=>pnl(x.v, x.lvl)))
    .filter(v=>!isNaN(v));
  let ylo = Math.min(...yEnds, 0), yhi = Math.max(...yEnds, 0);
  const ypad = (yhi-ylo)*0.12 || 1000; ylo -= ypad; yhi += ypad;
  const yv = sc(ylo, yhi, Hh-B, T);

  let s = '<svg width="'+W+'" height="'+Hh+'">';
  s += yAxis(yv, ylo, yhi, L, W-R, v=>money(v));
  s += hline(yv(0), L, W-R, '#333');
  s += txt(12, T+8, 'P&L, $', 10, 'start', '#666');

  /* the payoff line: a futures spread is straight, so it is drawn straight */
  s += poly([[xv(lo), yv(pnl(lo, level))], [xv(hi), yv(pnl(hi, level))]], COL.pnl, 2.5);

  /* the break-even crossing */
  const be = breakEven(level);
  if (be!==null && be>=lo && be<=hi) {
    s += vline(xv(be), T, Hh-B, '#b00', '4,3');
    s += dot(xv(be), yv(0), 4, '#b00');
    s += txt(xv(be), T+11, 'break-even $'+f3(be), 10, 'middle', '#b00', 600);
  }

  /* nine scenarios at their own spreads (and their own levels) */
  scenSpreads.forEach(x => {
    if (x.v===null) return;
    const y = pnl(x.v, x.lvl);
    s += dot(xv(x.v), yv(y), 3.5, COL.scen, '#36609a');
  });
  if (base!==null) s += sq(xv(base), yv(pnl(base, level)), 5, COL.model);
  if (entry!==null) s += dot(xv(entry), yv(pnl(entry, level)), 5, '#fff', '#111');
  if (egSpread!==null) s += dot(xv(egSpread), yv(pnl(egSpread, level)), 4.5, '#fff', COL.legA);

  /* the slider's "if" point, large */
  const ifs = st.ifSpread, ify = pnl(ifs, level);
  s += vline(xv(ifs), T, Hh-B, '#060', '2,2');
  s += dot(xv(ifs), yv(ify), 7, '#060');
  s += txt(xv(ifs)+9, yv(ify)-8, '$'+f3(ifs)+' -> '+money(ify), 11, 'start', '#060', 700);

  s += hline(Hh-B, L, W-R, '#333');
  ticks(lo,hi,7).forEach(t => {
    s += vline(xv(t), Hh-B, Hh-B+4, '#333');
    s += txt(xv(t), Hh-B+16, '$'+f2(t), 10, 'middle', '#444');
  });
  s += txt((L+W-R)/2, Hh-B+34, 'spread at exit, $/MMBtu (leg A basis minus leg B basis)',
           10, 'middle', '#444');

  /* a small side key of the marked spreads */
  let ky = T+6;
  const key = [['entry (market forward)', entry], ['model base', base],
               ['egress slider', egSpread], ['slider "if"', ifs]];
  key.forEach(k => {
    s += txt(W-R+6, ky, k[0]+': $'+f3(k[1]), 10, 'start', '#444'); ky += 14;
  });
  ky += 4;
  s += txt(W-R+6, ky, 'nine scenarios:', 10, 'start', '#444', 600); ky += 13;
  scenSpreads.forEach(x => { s += txt(W-R+6, ky, x.s+': $'+f3(x.v), 9, 'start', '#666'); ky += 11; });
  s += '</svg>';
  document.getElementById('chart2').innerHTML = s;

  document.getElementById('sxv').textContent = '$'+f3(ifs)+'/MMBtu';
  document.getElementById('slv').textContent = '$'+f2(level)+'/MMBtu';
  const net = st.dirA + st.dirB;
  document.getElementById('slnote').textContent = net===0
    ? 'net flat, so the level cancels and this slider changes nothing'
    : 'net position is NOT flat, so this slider is what drives the P&L';
  document.getElementById('payreadout').innerHTML =
    'If the spread goes to <b>$'+f3(ifs)+'</b> the position makes <b class="'+
    sgn(ify)+'">'+money(ify)+'</b>' +
    (net===0 ? '' : ' <span class="src">(at a basis level of $'+f2(level)+')</span>');

  document.getElementById('legend2').innerHTML =
    swatch(COL.pnl,'payoff (straight line &mdash; it is a futures spread)') +
    swatch('#b00','break-even',1) + swatch('#111','entry = market forward spread') +
    swatch(COL.model,'model base') + swatch(COL.scen,'nine scenarios') +
    swatch(COL.legA,'egress-slider spread') + swatch('#060','your "if" point',1);

  document.getElementById('note2').innerHTML =
    'Slope is <code>notional x days(leg A) x (dirA - dirB) / 2</code> = ' +
    money(payoffSlope()) + ' per $1 of spread. ' +
    (net===0
      ? 'The legs are opposite, so this is a true calendar spread: the basis LEVEL ' +
        'cancels out and the only thing that matters is the spread.'
      : '<b>The legs are the same direction (net ' + (net>0?'LONG':'SHORT') +
        ' two legs), so this is NOT a spread.</b> The payoff line is flat against the ' +
        'spread because the spread cannot move it &mdash; the basis LEVEL can, which is ' +
        'what the second slider does. Nothing forces you to trade a spread; the page ' +
        'just reports the exposure you actually built.') +
    ' Entry comes from the ' + e.from + '. No margin, carry, bid-offer or roll cost.';
}

/* ================= chart 3: egress, the physical driver ================= */
function drawEgress(){
  const ma = mA.value, mb = mB.value;
  const ea = Number(eA.value), eb = Number(eB.value);
  const zoom = document.getElementById('ezoom').checked;

  const series = [[ma, COL.legA], [mb, COL.legB]];
  /* each month has its OWN shut-in rung, so the zoom drops each series'
     own bottom step rather than one shared minimum -- getting that wrong
     left the deeper of the two legs setting the axis and the zoom doing
     nothing at all. */
  const shutIn = {};
  const vals = [];
  series.forEach(([m]) => {
    const ys = EG.basis[m]||[];
    shutIn[m] = Math.min(...ys);
    ys.forEach(v => { if (!zoom || v > shutIn[m] + 1e-9) vals.push(v); });
  });
  let lo = Math.min(...vals), hi = Math.max(...vals);
  const pad = (hi-lo)*0.15 || 0.5; lo -= pad; hi += pad;

  const W = 1010, Hh = 352, L = 62, R = 196, T = 30, B = 72;
  const xv = sc(EG.lo, EG.hi, L, W-R);
  const yv = sc(lo, hi, Hh-B, T);
  const clamp = y => Math.max(T, Math.min(Hh-B, y));

  let s = '<svg width="'+W+'" height="'+Hh+'">';
  s += yAxis(yv, lo, hi, L, W-R);
  s += txt(4, 11, 'Waha basis, $/MMBtu', 10, 'start', '#666');

  /* capacity boundaries: where each rung runs out */
  (EG.stack[ma]||[]).forEach(r => {
    if (r.cumulative < EG.lo || r.cumulative > EG.hi) return;
    s += vline(xv(r.cumulative), T, Hh-B, '#bbb', '1,3');
    s += '<text transform="translate('+(xv(r.cumulative)-3).toFixed(1)+','+(Hh-B-6)+
         ') rotate(-90)" font-size="9" fill="#888">'+esc(r.route)+' full at '+
         r.cumulative.toFixed(2)+'</text>';
  });

  /* the step curves, built as explicit staircases: no smoothing */
  series.forEach(([m, col]) => {
    const ys = EG.basis[m]||[];
    const pts = [];
    for (let i=0; i<EG.axis.length; i++){
      if (i>0 && ys[i]!==ys[i-1]) pts.push([xv(EG.axis[i]), clamp(yv(ys[i-1]))]);
      pts.push([xv(EG.axis[i]), clamp(yv(ys[i]))]);
    }
    s += poly(pts, col, 2);
  });

  /* where the nine published scenarios sit on this axis */
  D.scenarios.forEach(sn => {
    [[ma, COL.legA], [mb, COL.legB]].forEach(([m, col]) => {
      const v = mustLeave(m, sn);
      if (v===undefined || v<EG.lo || v>EG.hi) return;
      const y = clamp(yv(egBasis(m, v)));
      s += dot(xv(v), y, 2.5, col);
      s += vline(xv(v), Hh-B, Hh-B+5, col);
      if (sn==='base') s += txt(xv(v), Hh-B+(m===ma?30:42),
        'published base '+v.toFixed(2), 9, 'middle', col, 600);
    });
  });

  /* the slider handles */
  [[ma, ea, COL.legA, 'A', -12], [mb, eb, COL.legB, 'B', 20]].forEach(
      ([m, e, col, lab, dy]) => {
    const b = egBasis(m, e);
    if (b===undefined) return;
    const y = clamp(yv(b));
    /* labels go left of the handle in the right third so they stay inside */
    const right = xv(e) > (L + (W-R))/2;
    s += vline(xv(e), T, Hh-B, col, '3,2');
    s += dot(xv(e), y, 6.5, col);
    s += txt(xv(e)+(right?-10:10), y+dy,
             'LEG '+lab+'  '+e.toFixed(1)+' Bcf/d -> $'+f3(b)+'  ('+
             esc(egRoute(m,e)||'--')+')',
             11, right?'end':'start', col, 700);
  });

  if (zoom)
    s += txt(W-R-4, Hh-B-4, 'shut-in rung below this axis: A $'+f2(shutIn[ma])+
             ', B $'+f2(shutIn[mb]), 10, 'end', '#b00', 600);

  s += hline(Hh-B, L, W-R, '#333');
  ticks(EG.lo, EG.hi, 8).forEach(t => {
    s += vline(xv(t), Hh-B, Hh-B+4, '#333');
    s += txt(xv(t), Hh-B+16, t.toFixed(1), 10, 'middle', '#444');
  });
  s += txt((L+W-R)/2, Hh-B+62, 'egress: Bcf/d of gas that must leave the basin',
           10, 'middle', '#444');

  let ky = T+6;
  s += txt(W-R+6, ky, 'route stack, '+ma, 10, 'start', '#444', 600); ky += 13;
  (EG.stack[ma]||[]).forEach(r => {
    s += txt(W-R+6, ky, r.route+'  $'+f2(r.basis)+'  '+
             (r.capacity>999?'unlimited':r.capacity.toFixed(2)+' Bcf/d'),
             9, 'start', '#666'); ky += 11;
  });
  ky += 4;
  s += txt(W-R+6, ky, 'basis at each rung, and how much', 9, 'start', '#999'); ky += 10;
  s += txt(W-R+6, ky, 'egress it can absorb before the', 9, 'start', '#999'); ky += 10;
  s += txt(W-R+6, ky, 'next one down sets the price.', 9, 'start', '#999');
  s += '</svg>';
  document.getElementById('chart3').innerHTML = s;

  document.getElementById('eAlab').innerHTML = 'LEG A egress, ' + ma +
    ' <span class="src">(published base ' + f3(mustLeave(ma,'base')) + ')</span>';
  document.getElementById('eBlab').innerHTML = 'LEG B egress, ' + mb +
    ' <span class="src">(published base ' + f3(mustLeave(mb,'base')) + ')</span>';
  const ba = egBasis(ma, ea), bb = egBasis(mb, eb);
  document.getElementById('eAv').textContent = ea.toFixed(1)+' Bcf/d -> $'+f3(ba);
  document.getElementById('eBv').textContent = eb.toFixed(1)+' Bcf/d -> $'+f3(bb);

  const pubA = nbB(ma,'base'), pubB = nbB(mb,'base');
  const egSpread = (ba===undefined||bb===undefined) ? null : ba-bb;
  const pubSpread = (pubA===undefined||pubB===undefined) ? null : pubA-pubB;
  const level = st.level;
  document.getElementById('ecards').innerHTML = [
    ['Leg A re-priced', '$'+f3(ba), ma+', marginal route '+esc(egRoute(ma,ea)||'--')],
    ['Leg B re-priced', '$'+f3(bb), mb+', marginal route '+esc(egRoute(mb,eb)||'--')],
    ['Spread at this egress', '$'+f3(egSpread),
     'published base spread $'+f3(pubSpread)],
    ['P&L vs entry at this egress',
     money(egSpread===null?NaN:pnl(egSpread, level)),
     'the same payoff line, evaluated at the egress-implied spread'],
  ].map(c => '<div class="card"><div class="k">'+c[0]+'</div><div class="v">'+c[1]+
      '</div><div class="n">'+c[2]+'</div></div>').join('');

  /* count the flat runs so the step claim is a measured one, not a slogan */
  const runs = {};
  [ma, mb].forEach(m => {
    const ys = EG.basis[m]||[];
    let n = 1, out = [];
    for (let i=1;i<ys.length;i++){ if (ys[i]===ys[i-1]) n++; else { out.push([ys[i-1],n]); n=1; } }
    out.push([ys[ys.length-1], n]);
    runs[m] = out;
  });
  document.getElementById('note3').innerHTML =
    '<b>This is a STEP function and it is not smoothed.</b> The published price is the ' +
    'dual of the disposal LP, which is the marginal route\\'s netback, so it only moves ' +
    'when egress crosses a capacity boundary. Sliding through a flat region does ' +
    'nothing at all &mdash; that is the finding, not a rendering artefact. ' +
    ma + ' has ' + runs[ma].length + ' rung(s) across 16.0-30.0 Bcf/d, the widest ' +
    'being $' + f2(runs[ma].sort((p,q)=>q[1]-p[1])[0][0]) + ' for ' +
    (runs[ma][0][1]*EG.step).toFixed(1) + ' Bcf/d of egress. The cliff at the bottom is ' +
    'shut-in: once every pipe and the flare allowance are full the marginal barrel is ' +
    'a well being turned off, and the dual collapses to the shut-in netback. ' +
    esc(EG.note) + ' <span class="src">' + esc(EG.source) + '; grid ' + EG.lo + '-' +
    EG.hi + ' Bcf/d in ' + EG.step + ' steps (' + EG.axis.length + ' points per month), ' +
    'Henry Hub forward and WTI Midland $' + EG.wti_midland + ' as published</span>';

  document.getElementById('legend3').innerHTML =
    swatch(COL.legA,'leg A basis vs egress') + swatch(COL.legB,'leg B basis vs egress') +
    swatch('#bbb','capacity boundary (a rung runs out)',1) +
    '<span>dots: where the nine published scenarios sit</span>';
}

/* ================= tables, cards, and the render loop ================= */
function spreads(get, am, bm) {
  const out = {};
  D.scenarios.forEach(s => {
    const a = get(am,s), b = get(bm,s);
    out[s] = (a===undefined||b===undefined) ? null : a-b;
  });
  return out;
}

function render() {
  const am = mA.value, bm = mB.value;
  const notional = Math.max(0, Number(document.getElementById('notional').value)||0);
  const which = document.getElementById('model').value;
  const get = which==='netback' ? nbB : prB;

  document.getElementById('dAl').className = st.dirA>0 ? 'on' : '';
  document.getElementById('dAs').className = st.dirA<0 ? 'on sh' : '';
  document.getElementById('dBl').className = st.dirB>0 ? 'on' : '';
  document.getElementById('dBs').className = st.dirB<0 ? 'on sh' : '';

  const net = st.dirA + st.dirB;
  document.getElementById('position').innerHTML =
    'Position: <b>' + (st.dirA>0?'LONG':'SHORT') + ' ' + am + '</b> and <b>' +
    (st.dirB>0?'LONG':'SHORT') + ' ' + bm + '</b>, ' + notional.toLocaleString() +
    ' MMBtu/d each. Net exposure: <b>' +
    (net===0 ? 'FLAT (a true calendar spread)'
             : (net>0?'LONG ':'SHORT ') + Math.abs(net) + ' legs of outright basis') +
    '</b>' + (am===bm ? ' &mdash; <b>both legs are the same month</b>, so the spread is ' +
      (net===0?'identically zero and the position is nothing at all':'simply double the single month') + '.' : '.');

  const nbS = spreads(nbB, am, bm), prS = spreads(prB, am, bm);
  const chosen = which==='netback' ? nbS : prS;
  const marketSpread = (mkt(am)===undefined||mkt(bm)===undefined) ? null : mkt(am)-mkt(bm);
  const base = chosen['base'];
  const edge = (base===null||marketSpread===null) ? null : base - marketSpread;

  const vals = Object.values(chosen).filter(v=>v!==null);
  const lo = vals.length?Math.min(...vals):null, hi = vals.length?Math.max(...vals):null;

  /* P&L convention: `notional` MMBtu/d on EACH leg across leg A's delivery
     days, so a $1 move in the position's quoted spread is worth
     notional x days(A) x (dirA - dirB)/2. */
  const days = D.days[am];
  const per = notional * days;

  document.getElementById('cards').innerHTML = [
    ['Model spread (' + which + ')', '$'+f3(base), am+' basis minus '+bm+' basis, base scenario'],
    ['Market forward spread', '$'+f3(marketSpread), 'newest BWAHM prints, as of '+((D.market_basis[am]||{}).as_of||'--')],
    ['EDGE (model &minus; market)', '$'+f3(edge), 'the reason to put the trade on'],
    ['Nine-scenario envelope', '$'+f3(lo)+' to $'+f3(hi), 'width $'+f3(hi-lo)+' -- capacity uncertainty only'],
    ['P&L per $1 of spread', money(payoffSlope()), notional.toLocaleString()+' MMBtu/d x '+days+' days x (dirA-dirB)/2'],
    ['P&L at the edge', money(edge===null||net!==0?NaN:edge*per*st.dirA),
     net===0 ? 'if the model is right and the market converges'
             : 'not defined: the net position is not a spread'],
  ].map(c => '<div class="card"><div class="k">'+c[0]+'</div><div class="v '+
      (c[0].indexOf('EDGE')===0?sgn(edge):'')+'">'+c[1]+'</div><div class="n">'+c[2]+
      '</div></div>').join('');

  document.getElementById('pnlnote').innerHTML =
    'P&amp;L convention: ' + (st.dirA>0?'long ':'short ') + am + ' / ' +
    (st.dirB>0?'long ':'short ') + bm + ' on the Waha-Henry basis, ' +
    notional.toLocaleString() + ' MMBtu/d on each leg, leg A days (' + days +
    ') used for the per-$1 figure. No margin, carry, bid-offer or roll cost. ' +
    'A positive edge means the model thinks leg A is cheaper relative to ' +
    'leg B than the forward curve does. Both model legs come from the SAME ' +
    'nine published scenarios, so the envelope is not an error bar on the forecast ' +
    '&mdash; the backtest MAE is $' + f2(bt.mae) + ' per leg, several times this spread.';

  /* legs table */
  document.getElementById('legs').innerHTML =
    '<tr><th class="l">Leg</th><th>netback basis</th><th>netback outright</th>' +
    '<th>waha_price basis</th><th>market basis</th><th>market as_of</th>' +
    '<th class="l">netback marginal route</th><th>must leave (Bcf/d)</th></tr>' +
    [[am,'LEG A '+(st.dirA>0?'(long)':'(short)')],[bm,'LEG B '+(st.dirB>0?'(long)':'(short)')]].map(([m,lab]) =>
      '<tr><td class="l">'+lab+' '+m+'</td><td>'+f3(nbB(m,'base'))+'</td><td>'+
      f3((D.netback_outright[m]||{})['base'])+'</td><td>'+f3(prB(m,'base'))+'</td><td>'+
      f3(mkt(m))+'</td><td>'+(((D.market_basis[m]||{}).as_of)||'--')+
      (((D.market_basis[m]||{}).stale)?' <span class="src">(stale print)</span>':'')+
      '</td><td class="l">'+((D.marginal_route||{})[m]||'--')+'</td><td>'+
      f3(((D.must_leave[m]||{})['base']))+'</td></tr>').join('') +
    '<tr class="env"><td class="l">SPREAD (A &minus; B)</td><td>'+f3(nbS['base'])+
    '</td><td>--</td><td>'+f3(prS['base'])+'</td><td>'+f3(marketSpread)+
    '</td><td colspan="3" class="l">edge vs market: netback $'+
    f3(nbS['base']===null||marketSpread===null?NaN:nbS['base']-marketSpread)+
    ', waha_price $'+
    f3(prS['base']===null||marketSpread===null?NaN:prS['base']-marketSpread)+
    '</td></tr>';

  /* scenario table */
  let rows = '<tr><th class="l">Scenario</th><th>nb '+am+'</th><th>nb '+bm+
    '</th><th>nb SPREAD</th><th>nb edge</th><th>price SPREAD</th><th>price edge</th></tr>';
  D.scenarios.forEach(s => {
    const ns = nbS[s], ps = prS[s];
    rows += '<tr><td class="l">'+s+(s==='base'?' <b>(headline)</b>':'')+'</td><td>'+
      f3(nbB(am,s))+'</td><td>'+f3(nbB(bm,s))+'</td><td>'+f3(ns)+'</td><td class="'+
      sgn(marketSpread===null?NaN:ns-marketSpread)+'">'+
      f3(ns===null||marketSpread===null?NaN:ns-marketSpread)+'</td><td>'+f3(ps)+
      '</td><td>'+f3(ps===null||marketSpread===null?NaN:ps-marketSpread)+'</td></tr>';
  });
  const pv = Object.values(prS).filter(v=>v!==null);
  rows += '<tr class="env"><td class="l">MIN / MAX envelope</td><td colspan="2">--</td>'+
    '<td>'+f3(lo)+' / '+f3(hi)+'</td><td>width $'+f3(hi-lo)+'</td><td>'+
    (pv.length?f3(Math.min(...pv))+' / '+f3(Math.max(...pv)):'--')+'</td><td>width $'+
    (pv.length?f3(Math.max(...pv)-Math.min(...pv)):'--')+'</td></tr>' +
    '<tr><td class="l" colspan="7"><span class="src">The envelope is the nine ' +
    'published scenarios only. It is a CAPACITY band: ' +
    (D.band_notes.the_band_it_could_have_is_a_capacity_band||'').slice(0,200) +
    '...</span></td></tr>';
  document.getElementById('scen').innerHTML = rows;

  /* bars: nb spread per scenario, shared scale with the market spread */
  const all = vals.concat(marketSpread===null?[]:[marketSpread]).concat([0]);
  const amax = Math.max(...all.map(Math.abs), 0.1), W=420, mid=W/2;
  let svg = '<svg width="'+(W+180)+'" height="'+(26*(D.scenarios.length+2)+10)+'">';
  const bar = (label,v,y,fill) => {
    if (v===null||isNaN(v)) return '';
    const w = Math.abs(v)/amax*(mid-10);
    return '<text x="0" y="'+(y+13)+'" font-size="11">'+label+'</text>' +
      '<rect x="'+(180+(v<0?mid-w:mid))+'" y="'+(y+3)+'" width="'+w+'" height="14" fill="'+fill+'"/>' +
      '<text x="'+(180+(v<0?mid-w-4:mid+w+4))+'" y="'+(y+14)+'" font-size="10" '+
      'text-anchor="'+(v<0?'end':'start')+'">'+f3(v)+'</text>';
  };
  D.scenarios.forEach((s,i) => { svg += bar(s, nbS[s], 26*i, '#36609a'); });
  svg += bar('MARKET forward', marketSpread, 26*D.scenarios.length, '#999');
  svg += '<line x1="'+(180+mid)+'" y1="0" x2="'+(180+mid)+'" y2="'+
    (26*(D.scenarios.length+1))+'" stroke="#333"/>';
  svg += '</svg><div class="src">Spread in $/MMBtu, zero at the centre line. ' +
    'Blue: waha_netback by scenario. Grey: the market forward for the same pair.</div>';
  document.getElementById('bars').innerHTML = svg;

  /* strip table */
  let stx = '<tr><th class="l">Delivery month</th><th>netback basis</th>' +
    '<th>netback 9-scenario low</th><th>high</th><th>waha_price basis</th>' +
    '<th>market basis</th><th>netback &minus; market</th><th>days</th>' +
    '<th class="l">marginal route</th></tr>';
  D.months.forEach(m => {
    const v = D.scenarios.map(s=>nbB(m,s)).filter(x=>x!==undefined);
    stx += '<tr><td class="l">'+m+'</td><td>'+f3(nbB(m,'base'))+'</td><td>'+
      f3(Math.min(...v))+'</td><td>'+f3(Math.max(...v))+'</td><td>'+f3(prB(m,'base'))+
      '</td><td>'+f3(mkt(m))+'</td><td class="'+sgn(nbB(m,'base')-mkt(m))+'">'+
      f3(nbB(m,'base')-mkt(m))+'</td><td>'+D.days[m]+'</td><td class="l">'+
      ((D.marginal_route||{})[m]||'--')+'</td></tr>';
  });
  document.getElementById('strip').innerHTML = stx;

  drawRisk(am, bm, notional);

  drawCurve();
  drawPayoff();
  drawEgress();
}

/* ---------- section 2: the risk model on the spread you just built ----------
   `trading/waha_spread_system` publishes its per-position risk output as
   PER SPREAD UNIT figures. A spread unit is one contract in each of the two
   delivery months, RK.unit.multiplier_mmbtu MMBtu per leg, so the notional
   box converts straight into units and every figure below is that per-unit
   number multiplied -- the same contract as the payoff slider.

   `stressLoss` is the MIRROR of build.stress_loss_usd_per_mmbtu, which is
   itself the mirror of step01_helpers.stress_loss_per_unit_usd generalised
   to the page's free leg directions. If one changes, change all three; the
   tests assert the page carries this expression and that it reproduces the
   figure risk_summary.csv published. */
const RK = D.risk;

function stressLoss(dNear, dFar, sc){
  /* USD of stress loss per MMBtu of ONE leg. The contract multiplier is not
     in here on purpose: it cancels out of every dollar figure the page
     scales, so a wrong contract size cannot move a displayed loss. */
  return Math.max(0, -(dNear*sc.near + dFar*sc.far) +
    RK.cost.round_trip_usd_per_mmbtu * RK.cost.cost_multiplier * sc.exit);
}

function drawRisk(am, bm, notional){
  const box = document.getElementById('risk');
  if (!RK.available) {
    box.innerHTML = '<div class="warn"><h3>NO RISK MODEL OUTPUT</h3>' +
      esc(RK.unavailable) + '</div>';
    return;
  }

  /* Direction belongs to the DELIVERY MONTH, not to the leg label: the risk
     model shocks the earlier month with `near` and the later one with `far`,
     so a user who puts the later month in leg A still gets the far shock. */
  const earlier = am <= bm ? am : bm;
  const dNear = (am === earlier) ? st.dirA : st.dirB;
  const dFar  = (am === earlier) ? st.dirB : st.dirA;
  const sameMonth = (am === bm);

  /* Size. `notional` is MMBtu/d on each leg; the position is that across leg
     A's delivery days, and a spread unit is one contract on each leg. */
  const legMMBtu = notional * D.days[am];
  const units = legMMBtu / RK.unit.multiplier_mmbtu;

  const ranked = RK.scenarios
    .map(sc => ({sc: sc, perMMBtu: stressLoss(dNear, dFar, sc)}))
    .sort((a,b) => b.perMMBtu - a.perMMBtu);
  const worst = ranked[0];
  const worstUnit = worst.perMMBtu * RK.unit.multiplier_mmbtu;
  const worstPos  = worst.perMMBtu * legMMBtu;

  const limit = n => (RK.limits.find(l => l.name === n) || {}).limit_usd;
  const perTrade = limit('per_trade_stress_loss');
  const portfolio = limit('portfolio_stress_loss');
  const marginCap = limit('assumed_margin');
  const marginPos = units * RK.per_unit.margin_usd;
  const sig = RK.per_unit.one_day_sigma_usd;

  /* The largest position the per-trade budget allows, in the page's own
     units. The risk model sizes in WHOLE spread units (it floors), so this
     floors too and then converts back to MMBtu/d. */
  const allowedUnits = worstUnit > 0 ? Math.floor(perTrade / worstUnit) : 0;
  const allowedNotional = allowedUnits * RK.unit.multiplier_mmbtu / D.days[am];
  const pct = (a,b) => (!b || isNaN(a)) ? '--' : (100*a/b).toFixed(1) + '%';
  /* Whole spread units print whole: the risk model sizes in integers and a
     trailing ".00" on its own figures reads like false precision. */
  const u2 = x => Number.isInteger(x) ? x.toLocaleString() : x.toFixed(2);
  const over = (a,b) => (b && a > b) ? ' neg' : '';

  const cards = sameMonth ? [] : [
    ['Worst stress loss', money(worstPos),
     'at ' + notional.toLocaleString() + ' MMBtu/d (' + u2(units) +
     ' spread units). Binding scenario: ' + worst.sc.name],
    ['Per-trade budget', money(perTrade),
     'utilisation ' + pct(worstPos, perTrade) + ' &mdash; ' +
     (worstPos > perTrade ? 'OVER the limit' : 'inside the limit')],
    ['Largest size allowed', allowedUnits.toLocaleString() + ' units',
     Math.round(allowedNotional).toLocaleString() + ' MMBtu/d each leg over ' +
     D.days[am] + ' days, at THESE two directions. You have ' + u2(units) +
     ' units on.'],
    ['Whole-book budget', money(portfolio),
     'this trade alone uses ' + pct(worstPos, portfolio) +
     ' of it; the run checked it on a ' + esc(RK.run.context)],
    ['Assumed initial margin', money(marginPos),
     money(RK.per_unit.margin_usd) + '/unit, ' + pct(marginPos, marginCap) +
     ' of the ' + money(marginCap) + ' margin budget'],
    ['One-day dollar sigma', money(units * sig.median),
     'NOT a VaR and NOT a limit. $' + f2(sig.median) + '/unit (range $' +
     f2(sig.min) + '-$' + f2(sig.max) + ' over ' + sig.n + ' decisions)'],
  ];

  let html = '<div class="warn"><h3>THE RISK MODEL DOES NOT PRODUCE A VaR</h3>' +
    '<b>It does NOT compute a VaR.</b> There is no quantile, no confidence ' +
    'level and no holding-period scaling anywhere in its risk step, so there ' +
    'is no 99% VaR, no 95% VaR and no one-day VaR to show you. What it ' +
    'produces is <b>stress-based loss measures rather than a distributional VaR</b>' +
    ', and those are what this section shows. In its own words: <i>&ldquo;' +
    esc(S.risk_no_var.statement) + '&rdquo;</i> ' +
    '<span class="src">stated in ' + S.risk_no_var.source + '</span><br>' +
    'The one distributional number it does compute is a one-day dollar ' +
    'standard deviation from a covariance of daily price changes. The model ' +
    'calls that a diagnostic and not a sizing limit, it is ' +
    '<b>computed on the SYNTHETIC price series</b> of the practice months the ' +
    'run used, and multiplying it by 2.33 would not make it a VaR.</div>';

  html += '<div class="note"><b>Where these numbers come from.</b> The ' +
    'market prices it ran on are SYNTHETIC &mdash; fabricated practice data, ' +
    'not real quotes &mdash; so no figure in this section is a measured ' +
    'market risk. The stress <i>shocks</i> are not synthetic, and that is ' +
    'not reassuring: the whole stress table is the ' +
    '<b>measured out-of-sample error of a model that is not validated</b>' +
    ' and that loses to the Waha forward (MAE $' +
    f2(fb.model_mae) + ' vs $' + f2(fb.market_mae) + ', section 9). A bigger ' +
    'stress loss here is not more conservatism &mdash; it is ' +
    'the same bad forecast, read as a shock.<br>' +
    '<span class="src">risk measures: ' + esc(RK.run.source) + '</span><br>' +
    '<span class="src">market input provenance: ' +
    esc(RK.run.market_input_source) + ' (every price row in the run)</span><br>' +
    '<span class="src">stress shocks: ' + esc(RK.scenario_source) +
    ' &mdash; ' + RK.scenario_file + '</span><br>' +
    '<span class="src">limits as applied: ' + RK.limits_source +
    ' | per-unit margin and sigma: ' + RK.per_unit.margin_source +
    ' | contract size: ' + RK.unit.source + '</span></div>';

  if (sameMonth) {
    html += '<div class="note"><b>Both legs are the same delivery month, so ' +
      'the risk model has nothing to say about this position.</b> Its ' +
      'scenarios place a cut BETWEEN two delivery months and shock the ' +
      'earlier and later sides differently; with one month there is no cut ' +
      'and no spread unit. Pick two different months.</div>';
    box.innerHTML = html;
    return;
  }

  html += '<div class="cards">' + cards.map(c =>
    '<div class="card"><div class="k">'+c[0]+'</div><div class="v'+
    (c[0]==='Worst stress loss'?over(worstPos, perTrade):'')+'">'+c[1]+
    '</div><div class="n">'+c[2]+'</div></div>').join('') + '</div>';

  /* The position, the model's own sizing, and what you have asked for. */
  html += '<table><tr><th class="l">Size</th><th>spread units</th>' +
    '<th>MMBtu/d each leg</th><th>worst stress loss</th>' +
    '<th>share of the ' + money(perTrade) + ' per-trade budget</th>' +
    '<th class="l">what sets it</th></tr>' +
    [['YOUR position', units, null],
     ['Risk-permitted', RK.sizing.risk_permitted_units,
      'the per-trade stress budget divided by the per-unit loss of a SPREAD, ' +
      'floored -- the run published this, so it is a spread figure whatever ' +
      'directions you have picked above'],
     ["Desk's target", RK.sizing.desk_target_units,
      'the desk\\'s stated target leg size, not a risk number'],
     ['Risk model approved', RK.sizing.approved_units,
      'min(risk-permitted, desk target)']].map(r => {
      const u = r[1], loss = u * worstUnit;
      if (r[0]==='Risk-permitted' && !RK.sizing.derivation_agrees)
        r[2] = 'STALE: the budget above re-derives ' +
          RK.sizing.derived_units + ' units, not ' + RK.sizing.risk_permitted_units +
          '. The loss budget has been changed since the risk model last ran; ' +
          'rerun trading/waha_spread_system to resize.';
      return '<tr' + (r[0]==='YOUR position'?' class="env"':
        (r[0]==='Risk-permitted' && !RK.sizing.derivation_agrees)?' class="env"':'') +
        '><td class="l">'+r[0]+'</td><td>'+u2(u)+'</td><td>'+
        Math.round(u*RK.unit.multiplier_mmbtu/D.days[am]).toLocaleString()+
        '</td><td>'+money(loss)+'</td><td class="'+
        (loss>perTrade?'neg':'pos')+'">'+pct(loss, perTrade)+
        '</td><td class="l">'+(r[2]||('your notional over leg A\\'s '+
        D.days[am]+' days'))+'</td></tr>';
    }).join('') + '</table>';

  /* The stress table itself: this is the substitute for the VaR. */
  html += '<table><tr><th class="l">Stress scenario</th>' +
    '<th>' + earlier + ' shock</th><th>other leg shock</th>' +
    '<th>exit cost x</th><th>loss per unit</th>' +
    '<th>loss at your size</th><th class="l">what the shock is</th></tr>' +
    ranked.map(r =>
      '<tr' + (r===worst?' class="env"':'') + '><td class="l">' + r.sc.name +
      (r===worst?' <b>(binds)</b>':'') + '</td><td>$'+f3(r.sc.near)+'</td><td>$'+
      f3(r.sc.far)+'</td><td>'+r.sc.exit.toFixed(1)+'</td><td>'+
      money(r.perMMBtu*RK.unit.multiplier_mmbtu)+'</td><td>'+
      money(r.perMMBtu*legMMBtu)+'</td><td class="l"><span class="src">'+
      esc(r.sc.basis)+'</span></td></tr>').join('') +
    '<tr><td class="l" colspan="7"><span class="src">' +
    RK.scenarios.length + ' scenarios, all of them. Shocks in $/MMBtu on the ' +
    'basis, applied to the EARLIER (' + earlier + ') and later delivery ' +
    'month. Loss = max(0, costs &minus; price P&amp;L) with the position ' +
    (dNear>0?'long ':'short ') + earlier + ' and ' + (dFar>0?'long ':'short ') +
    (am === earlier ? bm : am) + '. Round-trip cost $' +
    RK.cost.round_trip_usd_per_mmbtu.toFixed(4) + '/MMBtu at sensitivity x' +
    RK.cost.cost_multiplier + ', charged once per unit for all four fills.' +
    '</span></td></tr></table>';

  html += '<div class="note"><b>The covariance sigma, and why it is not a VaR.</b> $' +
    f2(sig.median) + ' per spread unit per day is the median across ' +
    sig.n + ' decisions, range $' + f2(sig.min) + ' to $' + f2(sig.max) +
    ', from ' + sig.observations_min + '-' + sig.observations_max +
    ' complete daily changes. The note the model files with it: <i>&ldquo;' +
    esc(sig.note) + '&rdquo;</i> It is ' +
    '<b>computed on the SYNTHETIC price series</b>' +
    ' of the practice delivery months, NOT for ' + am +
    '/' + bm + ', so scaling it to your size tells you what a day would look ' +
    'like if your months behaved like fabricated ones. No distribution is ' +
    'assumed and no confidence level is attached, which is exactly why the ' +
    'model does not call it a VaR. <span class="src">' + sig.source +
    '</span></div>';

  html += '<div class="sub">The run this is read from: ' + RK.run.decisions +
    ' weekly decisions, ' + RK.run.first_decision + ' to ' +
    RK.run.last_decision + '. Its verdict on every one of them: <i>' +
    esc(RK.run.reason) + '</i></div>';

  box.innerHTML = html;
}

/* limits, verbatim from the published summaries */
document.getElementById('limits').innerHTML =
  '<p><b>waha_netback, <code>validated_reason</code>:</b> ' + H.netback.validated_reason +
  '</p><p><b>waha_price, <code>validated_reason</code>:</b> ' +
  H.price.validated_reason + '</p>' +
  '<p><b>waha_price band coverage:</b> ' +
  (H.price.coverage===null||H.price.coverage===undefined?'--':(100*H.price.coverage).toFixed(1)+'%') +
  ' over ' + H.price.coverage_months + ' months, and it is IN SAMPLE (' +
  H.price.coverage_in_sample + ') &mdash; the months the model was fitted on.</p>' +
  '<p><b>waha_netback published limits (verbatim, summary.json/limits):</b></p><ol>' +
  H.netback.limits.map(x=>'<li>'+x+'</li>').join('') + '</ol>' +
  '<p><b>Why the band is what it is (summary.json/band_diagnosis):</b></p><ul>' +
  Object.entries(D.band_notes).map(([k,v])=>'<li><code>'+k+'</code>: '+v+'</li>').join('') +
  '</ul>';

resetEgress();
resetSpread();
render();
</script>
</body>
</html>
"""


def build() -> Path:
    data = collect()
    payload = json.dumps(data, separators=(",", ":"))
    # Nothing may close the host <script> tag early.
    payload = payload.replace("</", "<\\/")
    html = TEMPLATE.replace("__PAYLOAD__", payload)
    # The notional box's own `value` attribute, so the page is inside the risk
    # limits before a single line of script has run.
    html = html.replace(
        "__DEFAULT_NOTIONAL__", str(int(data["default_notional_mmbtu_per_day"]))
    )
    OUT.write_text(html, encoding="utf-8")
    return OUT


if __name__ == "__main__":
    path = build()
    print(f"wrote {path} ({path.stat().st_size:,} bytes)")
