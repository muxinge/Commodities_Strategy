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
from benchmarks import PERMIAN_TX, aggregate_inventory, seasonal_forecast
from curve import load_curve, strip_as_of
from eia import parse_state_series
from nowcast import fit_nowcast, parse_weekly_regional, regional_monthly_change
from ratchets import estimate_ratchets, observed_rate_caps
from rolling import PATHS, SEED, rolling_intrinsic, scenario_table
from simulate import N_FACTORS, STRIP_MONTHS, fit_factors, simulate_paths
from solve import Asset, solve_schedule

FIXTURES = Path(__file__).parent.parent / "tests" / "fixtures"
DATA = Path(__file__).parent.parent / "data"

#: Carried inline on the contract's own `method` column, because that column
#: is the only caveat channel the file the pricing model reads actually has.
#: The same warning is in `README.md` and in `summary.json`, and a consumer
#: reads neither: it reads `net_storage_contract.csv`.
OUTER_BAND_NOTE = (
    "; NOT a 90% interval -- measured coverage 70% against a nominal 90% "
    "(84 point-in-time origin-horizon pairs, one seed), 0% at the first "
    "month by construction and 94-100% at months 5-6 for lack of sharpness"
)

#: p25/p75 ship as first-class contract scenarios but were never scored at
#: all: `backtest.score` emits only `model_p05_bcf`/`model_p95_bcf`, so the
#: nominal 50% interval has no measured coverage in either direction. A
#: reader told only that p05/p95 are not a 90% interval would reasonably
#: assume the inner pair had been checked. It has not.
INNER_BAND_NOTE = (
    "; the nominal 50% p25-p75 interval has NEVER been scored -- the "
    "backtest measures only p05/p95, so this pair has no measured coverage"
)

#: `base` is the seasonal median, not the rolling-intrinsic p50. Over 18
#: point-in-time origins the rolling p50 scores 4.87 Bcf change MAE against
#: the seasonal median's 2.90, so the seasonal median is simply the better
#: estimate of what the basin will do. The band, the Monte Carlo and every
#: other scenario remain rolling intrinsic, and this note is on the base row
#: because the contract file is the only thing a consumer actually reads.
BASE_METHOD = (
    "seasonal median of the same-calendar-month changes published by the "
    "as-of (>= 2 observations), Bcf/month / days-in-month -- NOT the "
    "rolling-intrinsic p50, which scores 4.87 Bcf change MAE over 18 "
    "point-in-time origins against this estimator's 2.90. Every other "
    "scenario on this period is rolling intrinsic, so the band around this "
    "base comes from a different model than the base does"
)

#: Base and band come from two different models, so nothing makes the rolling
#: band contain the seasonal base -- and on the live forecast it does not:
#: December's and January's rolling bands are single points well below their
#: seasonal bases, which would put `p05` *above* `base` and invert what the
#: scenario means for anything weighting that tail. The band is widened to
#: contain the base, and the widening is recorded on the row it moved.
CLAMP_NOTE = (
    "; CLAMPED to contain base: the rolling {quantile} was {rolling:+.6f} "
    "Bcf/d, on the far side of the seasonal base {base:+.6f}, which would "
    "have put the band on the wrong side of the value it brackets"
)

#: Values of the `band_status` column, which exists because the warnings
#: above are free text: an integration review found the consumer checks
#: `method` is non-empty and discards the content. `contract.py` permits
#: extra columns after the core ones, and this is one that can be branched
#: on without parsing English.
DEGENERATE = "degenerate"            # p05 == p95 after the clamp: no spread
CLAMPED_TO_BASE = "clamped_to_base"  # the clamp widened this period's band
ROLLING_BAND = "rolling_intrinsic"   # an unmodified rolling band

#: Change MAE in Bcf, `backtest.score` over 18 point-in-time origins /
#: 102 origin-horizon pairs (2024-12..2026-05, one seed), on the full Texas
#: + New Mexico footprint. These two numbers are the entire reason `base` is
#: the seasonal median and the band is not.
SEASONAL_MAE_BCF = 2.90
ROLLING_P50_MAE_BCF = 4.87
MAE_PROVENANCE = (
    "Change MAE in Bcf over the same 18 point-in-time origins / 102 "
    "origin-horizon pairs (2024-12..2026-05, one seed), full Texas + New "
    "Mexico footprint, from backtest.score(method='rolling') and the "
    "benchmarks scored beside it. Neither series below has been scored on "
    "its own delivery months, which have not happened. For reference on the "
    "same sample, forecasting zero change scores 3.14 Bcf: the seasonal "
    "median beats that and the rolling p50 does not. `validated` stays "
    "false regardless -- it tracks whether this component's optimizer beat "
    "a seasonal average, and it did not. Publishing the seasonal median as "
    "`base` is a retreat to the better measured estimator, not a validation "
    "of anything, and there is now no model in `base` at all."
)


def live_strip(tidy, months=STRIP_MONTHS):
    """The strip the live forecast solves: `curve.strip_as_of` at the drop's
    latest quote date, with the contiguity guard the backtest already has.

    `simulate._step_loadings` lines a promptness loading up with a *strip
    position*, and its licence to do so is `strip_as_of`'s contract -- a
    contiguous, nearest-first strip with the delivery month under way
    excluded. This path used to take `waha_curve(tidy, tidy.as_of.max())`
    instead: every delivery month in the drop, in calendar order, whatever
    they happen to be. On today's drop the two agree exactly, because it
    holds precisely six contiguous months starting one month out. On a drop
    that does not, the old call failed in two different bad ways -- a drop
    with more or fewer than six delivery months made `simulate_paths`
    *raise* (and `PULL.md` Tier 2 plans a seventh contract), while a
    non-contiguous or non-prompt-anchored drop ran **silently** with every
    month carrying the wrong promptness.

    The guard is the one `backtest.score` applies at every origin
    (`strip_not_contiguous`, which skipped 7 of its 70 candidate origins):
    the strip must be exactly `months` long and run month by month from the
    month after the quote date's own.
    """
    as_of = tidy.as_of.max()
    strip = strip_as_of(tidy, as_of, months=months)
    expected = [pd.Timestamp(as_of).to_period("M") + h for h in range(1, months + 1)]
    if list(strip.delivery_month) != expected:
        raise ValueError(
            f"{pd.Timestamp(as_of):%Y-%m-%d}: the drop does not quote a "
            f"contiguous {months}-month strip starting at {expected[0]} -- got "
            f"{[str(m) for m in strip.delivery_month]}. The simulation hands "
            f"strip position j the loadings of promptness level j + 1, which "
            f"is only that month's own distance to delivery when the strip is "
            f"contiguous and starts at the prompt month."
        )
    return strip.set_index("delivery_month").waha


def build(history, as_of, paths=PATHS, seed=SEED, data_dir=DATA):
    """Everything from raw inputs to the scenario table."""
    new_mexico = parse_state_series((FIXTURES / "eia-new-mexico.html").read_text())
    inventory = aggregate_inventory(history, PERMIAN_TX, extra=new_mexico)

    weekly = parse_weekly_regional(FIXTURES / "eia-weekly-regional.xls")
    nowcast = fit_nowcast(inventory, regional_monthly_change(weekly, "mountain"))

    tidy = load_curve(data_dir)
    curve = live_strip(tidy)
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
    factors = fit_factors(tidy, n_factors=N_FACTORS)
    deterministic = solve_schedule(curve, asset, ratchets=ratchets)
    scenarios, levels = rolling_intrinsic(
        curve, asset, factors, ratchets, paths=paths, seed=seed
    )
    # The contract's `base`, and the only thing on it that is not rolling
    # intrinsic: the seasonal median over the same delivery months, strictly
    # point-in-time at this as-of and on the same Texas + New Mexico
    # footprint as the inventory above.
    seasonal = seasonal_forecast(history, curve.index, as_of, extra=new_mexico)
    return dict(
        inventory=inventory, nowcast=nowcast, gap=gap, curve=curve, asset=asset,
        factors=factors, ratchets=ratchets, caps=caps,
        deterministic=deterministic, scenarios=scenarios, levels=levels,
        seasonal=seasonal, as_of=as_of, tidy=tidy, paths=paths, seed=seed,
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


def _seasonal_bcf(seasonal) -> dict:
    """The seasonal median keyed by "YYYY-MM", in Bcf/month.

    Accepts whatever `benchmarks.seasonal_forecast` returns (a Series on a
    `PeriodIndex`) or a plain mapping, so a caller never has to match an
    index type to publish a base.
    """
    return {
        pd.Period(month, freq="M").strftime("%Y-%m"): float(value)
        for month, value in dict(seasonal).items()
    }


def _band(src: dict, base: float):
    """One period's rolling band, and the same band widened to contain `base`.

    The rolling quantiles are preferred, with `worst`/`best` as a fallback
    when a quantile is absent and `base` itself as the last resort. The
    clamp is `p05 = min(rolling_p05, base)` and `p95 = max(rolling_p95,
    base)`, and likewise for the inner pair: the band may only ever get
    wider, never narrower, so a clamped band still contains everything the
    rolling simulation put in it.
    """
    rolling = {}
    for quantile, fallback in (("p05", "worst"), ("p25", None), ("p75", None), ("p95", "best")):
        if quantile in src:
            rolling[quantile] = src[quantile]
        elif fallback is not None and fallback in src:
            rolling[quantile] = src[fallback]
        else:
            rolling[quantile] = base
    clamped = {
        "p05": min(rolling["p05"], base),
        "p25": min(rolling["p25"], base),
        "p75": max(rolling["p75"], base),
        "p95": max(rolling["p95"], base),
    }
    return rolling, clamped


def _band_status(clamped: dict, widened: set) -> str:
    """What a consumer needs to know about this period's band, in one word."""
    if round(clamped["p05"], 6) == round(clamped["p95"], 6):
        return DEGENERATE
    return CLAMPED_TO_BASE if widened else ROLLING_BAND


def _check_band_ordering(rows: list) -> None:
    """Enforce `p05 <= p25 <= base <= p75 <= p95` on every emitted row.

    The invariant holds by construction once the band is clamped around a
    well-ordered rolling band, so a violation here means the native
    quantiles themselves are out of order -- which must stop the run rather
    than ship a `p05` that is not a downside.
    """
    order = ("p05", "p25", "base", "p75", "p95")
    by_period = {}
    for row in rows:
        by_period.setdefault(row["period"], {})[row["scenario"]] = row["value"]
    for period, values in by_period.items():
        emitted = [values[scenario] for scenario in order]
        if any(low > high for low, high in zip(emitted, emitted[1:])):
            raise ValueError(
                f"to_contract: {period} violates p05 <= p25 <= base <= p75 <= "
                f"p95 -- got {dict(zip(order, emitted))} Bcf/d. A p05 above "
                "base is not a downside scenario, and anything weighting that "
                "tail would read it as one."
            )


def to_contract(native: pd.DataFrame, today, seasonal) -> pd.DataFrame:
    """Reshape the native long-format forecast (one row per month per
    mean/worst/best/p05/p25/p50/p75/p95 scenario, value in Bcf/month) onto
    the shared nine-scenario contract, for the balance-of-month + 6-month +
    14-day horizon as of `today`.

    Bcf/month is converted to Bcf/d by dividing by the days in that delivery
    month. `base` is the **seasonal median** `seasonal` carries, in
    Bcf/month per delivery month -- measured at 2.90 Bcf change MAE against
    the rolling-intrinsic p50's 4.87 over 18 point-in-time origins, which is
    the whole reason it is here. Every other scenario stays rolling
    intrinsic: the real p05/p25/p75/p95 quantiles are preferred, with
    `worst`/`best` used only as a fallback when a quantile is absent.

    Because base and band come from two different models, the band is
    widened where it would not otherwise contain the base (see `_band`), the
    widening is recorded in `method`, and the resulting
    `p05 <= p25 <= base <= p75 <= p95` ordering is asserted on every row.
    Each row also carries a `band_status` column -- `degenerate`,
    `clamped_to_base` or `rolling_intrinsic` -- after the core contract
    columns, for consumers that cannot parse a free-text caveat.

    Net storage has no weather or production scenario, so
    warm/cold/high_production/low_production repeat `base` and say so in
    `method`. Where the native forecast has no row for a required period,
    the nearest available native month is used instead and that fill is
    recorded in `method` -- nothing is invented silently.
    """
    native = native.copy()
    native["period"] = native["month"].apply(lambda m: pd.Period(m, freq="M").strftime("%Y-%m"))
    seasonal_bcf = _seasonal_bcf(seasonal)

    issued_at = str(native["issued"].iloc[0]) if "issued" in native.columns and len(native) else today.isoformat()
    source_vintage = (
        str(native["curve_as_of"].iloc[0]) if "curve_as_of" in native.columns and len(native) else today.isoformat()
    )

    per_period = {}
    for period in sorted(native["period"].unique(), key=_month_key):
        by_scenario = native[native.period == period].set_index("scenario")["value"]
        days = pd.Period(period, freq="M").days_in_month
        median = seasonal_bcf.get(period, float("nan"))
        if not pd.notna(median):
            raise ValueError(
                f"to_contract: no seasonal median for {period!r} (fewer than "
                "two same-calendar-month observations published, or the month "
                "was not asked for). `base` is the seasonal median; falling "
                "back to the rolling p50 would publish the estimator that "
                "lost -- 4.87 Bcf change MAE against 2.90 -- under the "
                "winner's label."
            )
        values = {"base": median / days}
        for quantile in ("p05", "p25", "p75", "p95", "worst", "best"):
            if quantile in by_scenario.index:
                values[quantile] = float(by_scenario[quantile]) / days
        per_period[period] = values

    available = sorted(per_period, key=_month_key)
    if not available:
        raise ValueError("to_contract: native storage forecast has no rows")

    horizon = contract_periods(today)
    month_rows = horizon[horizon.period_type.isin(("bom", "month"))]
    day_rows = horizon[horizon.period_type == "day"]

    rows = []
    monthly_scenarios = {}
    monthly_status = {}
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
        rolling, band = _band(src, base)
        widened = {
            quantile for quantile, value in band.items()
            if round(value, 6) != round(rolling[quantile], 6)
        }
        clamp_note = {
            quantile: CLAMP_NOTE.format(
                quantile=quantile, rolling=rolling[quantile], base=base
            ) if quantile in widened else ""
            for quantile in band
        }
        scenarios = {
            "base": (base, BASE_METHOD + fill_note),
            "p05": (band["p05"], "p05 quantile (or worst-case fallback)" + OUTER_BAND_NOTE + clamp_note["p05"] + fill_note),
            "p25": (band["p25"], "p25 quantile" + INNER_BAND_NOTE + clamp_note["p25"] + fill_note),
            "p75": (band["p75"], "p75 quantile" + INNER_BAND_NOTE + clamp_note["p75"] + fill_note),
            "p95": (band["p95"], "p95 quantile (or best-case fallback)" + OUTER_BAND_NOTE + clamp_note["p95"] + fill_note),
            "warm": (base, "net storage has no weather scenario; repeats base" + fill_note),
            "cold": (base, "net storage has no weather scenario; repeats base" + fill_note),
            "high_production": (base, "net storage has no production scenario; repeats base" + fill_note),
            "low_production": (base, "net storage has no production scenario; repeats base" + fill_note),
        }
        monthly_scenarios[period] = scenarios
        monthly_status[period] = _band_status(band, widened)
        for scenario, (value, method) in scenarios.items():
            rows.append(dict(
                component="NetStorage", period=period, period_type=hrow.period_type,
                scenario=scenario, value=round(float(value), 6), node="permian",
                issued_at=issued_at, source_vintage=source_vintage, method=method,
                band_status=monthly_status[period],
            ))

    for _, hrow in day_rows.iterrows():
        owning_month = hrow.period[:7]
        for scenario, (value, method) in monthly_scenarios[owning_month].items():
            rows.append(dict(
                component="NetStorage", period=hrow.period, period_type="day",
                scenario=scenario, value=round(float(value), 6), node="permian",
                issued_at=issued_at, source_vintage=source_vintage,
                method=method + f"; repeats owning month {owning_month} (no daily resolution)",
                band_status=monthly_status[owning_month],
            ))

    _check_band_ordering(rows)
    return pd.DataFrame(rows, columns=list(CORE_COLUMNS) + ["band_status"])


def band_shape(frame: pd.DataFrame) -> dict:
    """How much band each contract period actually has, counted per period.

    `band_status` says whether the clamp fired; it does not say the result
    is two-sided. Where the whole rolling band sat on one side of the
    seasonal base, the clamped band has a spread on that side and sits
    exactly on the base on the other, and a summary reporting only
    "degenerate: 0" would read as though every period now carried risk in
    both directions.
    """
    per_period = frame.pivot_table(index="period", columns="scenario", values="value")
    return dict(
        periods=len(per_period),
        counts={
            str(status): int(count)
            for status, count in frame.drop_duplicates("period")
            .band_status.value_counts().items()
        },
        no_upside_periods=int(
            ((per_period.p75 == per_period.base) & (per_period.p95 == per_period.base)).sum()
        ),
        no_downside_periods=int(
            ((per_period.p25 == per_period.base) & (per_period.p05 == per_period.base)).sum()
        ),
    )


def published_series(seasonal, table) -> dict:
    """The two series this component publishes, labelled, with their MAEs.

    `summary.json` used to carry one series and one verdict. It now has to
    carry two estimators from two different models -- the seasonal median
    that ships as `base` and the rolling-intrinsic p50 that ships as none of
    the contract's scenarios -- and a reader who has to guess which MAE
    belongs to which has been told nothing.
    """
    months = list(table.index)
    missing = [str(month) for month in months if month not in seasonal.index]
    if missing:
        raise ValueError(
            f"published_series: no seasonal median for {missing}, which the "
            "rolling table does cover. Two series published side by side on "
            "different months read as a disagreement that is really a "
            "misalignment."
        )
    return dict(
        mae_note=MAE_PROVENANCE,
        base=dict(
            label="seasonal median of the same-calendar-month changes "
                  "published by the as-of (>= 2 observations)",
            ships_as="the contract's `base` scenario, and the warm/cold/"
                     "high_production/low_production rows that repeat it",
            change_mae_bcf=SEASONAL_MAE_BCF,
            bcf_per_month={
                str(month): round(float(seasonal[month]), 3) for month in months
            },
        ),
        rolling_intrinsic_p50=dict(
            label="median across the rolling-intrinsic simulated schedules",
            ships_as="nothing on the contract -- it was `base` until this "
                     "change; the p05/p25/p75/p95 band, the Monte Carlo and "
                     "every non-base scenario remain rolling intrinsic",
            change_mae_bcf=ROLLING_P50_MAE_BCF,
            bcf_per_month={
                str(month): round(float(table["p50"][month]), 3) for month in months
            },
        ),
    )


def _parser():
    """Exposed so a test can read the CLI's own defaults. `--paths` and
    `--seed` are a third place the shipped Monte Carlo configuration could
    drift from `rolling.PATHS`/`rolling.SEED`, after the module constants
    and `build`'s signature, and a default nobody can see is a default
    nobody pins."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--paths", type=int, default=PATHS)
    parser.add_argument("--seed", type=int, default=SEED)
    return parser


def main():
    args = _parser().parse_args()

    as_of = pd.Timestamp.now(tz="UTC")
    history = pd.read_csv(args.history)
    built = build(history, as_of, paths=args.paths, seed=args.seed)
    args.output.mkdir(parents=True, exist_ok=True)

    table = scenario_table(built["scenarios"])
    native = _long_format(table, as_of, built["tidy"].as_of.max())
    native.to_csv(args.output / "s_net.csv", index=False)

    # The shared contract file the balance consumes, in Bcf/d. `base` is the
    # seasonal median; the band around it is rolling intrinsic.
    contract_frame = to_contract(native, as_of.date(), built["seasonal"])
    shape = band_shape(contract_frame)
    # The band as shipped, in Bcf/month: the simulated band widened to
    # contain the seasonal base, which is what `to_contract` writes out.
    base_bcf = built["seasonal"].reindex(table.index)
    shipped_width = (
        pd.concat([table["p95"], base_bcf], axis=1).max(axis=1)
        - pd.concat([table["p05"], base_bcf], axis=1).min(axis=1)
    )
    write_forecast(contract_frame, args.output / "net_storage_contract.csv")
    table.to_csv(args.output / "s_net_wide.csv")
    built["scenarios"].to_csv(args.output / "s_net_paths.csv", index=False)
    built["deterministic"].to_csv(args.output / "intrinsic_schedule.csv")

    summary = dict(
        issued=str(as_of.date()),
        curve_as_of=str(pd.Timestamp(built["tidy"].as_of.max()).date()),
        paths=args.paths,
        seed=args.seed,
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
            fitted_on="this component's own data/ drop: 6 delivery months, "
                      "2026-12..2027-05",
            panel_note=(
                "NOT the panel the verdict below was measured on. The "
                "backtest reads the repo-root data/ drop -- 23 delivery "
                "months, 2025-01..2026-11 -- and the two share ZERO "
                "delivery months. At the last scored origin that fit has "
                "488 joint observations against the 132 here, its prompt "
                "daily volatility is 3.0x this one's and its mean across "
                "the six promptness levels 2.3x, and its term structure "
                "peaks at level 1 where this one peaks at level 2. Every "
                "scored figure below is therefore a statement about the "
                "method on a different, more volatile curve panel, not "
                "about the calibration shipped here. See README.md, "
                "'The verdict was measured on a different curve panel'."
            ),
        ),
        s_net_total_bcf=dict(
            mean=round(float(built["scenarios"].sum(axis=1).mean()), 2),
            p05=round(float(built["scenarios"].sum(axis=1).quantile(0.05)), 2),
            p95=round(float(built["scenarios"].sum(axis=1).quantile(0.95)), 2),
        ),
        contract_rows=len(contract_frame),
        published_series=published_series(built["seasonal"], table),
        band_status_periods=dict(
            **shape,
            note=(
                "One entry per contract period (balance-of-month + 6 months + "
                "14 days = 21), counted on the shipped file's own "
                "`band_status` column. `clamped_to_base` means the rolling "
                "band did not contain the seasonal base and was widened to "
                "it; `degenerate` means p05 == p95 even after that, so the "
                "period carries no storage risk at all. Before this change "
                "17 of the 21 periods were fully degenerate -- all 14 day "
                "rows, the bom row and 2026-12/2027-01 -- which matters "
                "because a consumer reading only `period_type == 'day'` got "
                "a band with no spread in it. "
                "`no_upside_periods` / `no_downside_periods` are the ones "
                "the clamp leaves ONE-SIDED: the whole rolling band sat on "
                "one side of the seasonal base, so the clamped band has a "
                "spread on that side and p75 == p95 == base (or p05 == p25 "
                "== base) on the other. Those periods are not `degenerate` "
                "and they are not two-sided either."
            ),
        ),
        validated=False,
        note="Measured -- as the model that actually ships, at this exact "
             "configuration -- and it lost, which is why `base` is no longer "
             "its median. backtest.score(method='rolling') "
             "over 18 origins / 102 origin-horizon pairs (2024-12..2026-05, "
             "one and a half storage cycles, one seed) scores the "
             "rolling-intrinsic p50 -- published under `published_series` "
             "above, and no longer the contract's `base` -- at 4.87 Bcf "
             "change MAE on the full Texas + New "
             "Mexico footprint (4.78 excluding horizon 1, which cannot differ "
             "between the two methods by construction). That beats the "
             "deterministic LP this component used to score, 5.45 / 5.48 -- "
             "the magnitude mechanism is real -- and still loses to "
             "forecasting zero change (3.14) and to the seasonal median "
             "(2.90). It loses to the seasonal median at every horizon on "
             "both footprints, and to zero change at every horizon but "
             "one: Texas-only horizon 3, where rolling's 1.747 edges "
             "zero's 1.820 by 0.07 Bcf -- a margin smaller than the 0.12 "
             "Bcf the seed alone moves the headline, on 19% of the asset, "
             "and still behind seasonal's 1.72 in that same cell. "
             "Baselines are "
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
                "absolute monthly change of 3.14 Bcf. "
                "MEASURED ON A DIFFERENT PANEL, AND OPTIMISTIC FOR THE BAND "
                "BESIDE IT: 0.702 comes from the backtest's own curve drop, "
                "which shares no delivery month with the one calibrated "
                "above (see factors.panel_note). Carried onto the live band "
                "it is an upper bound, in two ways. The live band is "
                "narrower like for like -- 10.38 Bcf mean width past the "
                "first delivery month against the backtest's 10.84 -- and a "
                "narrower band over a similar error distribution covers "
                "less; and a larger share of it is degenerate past the "
                "first month (1 of 5 months here, against 0.143 measured). "
                "The live band has not been scored and cannot be: its "
                "delivery months have not happened."
            ),
            live_mean_p95_minus_p05_bcf=round(
                float((table["p95"] - table["p05"]).mean()), 3
            ),
            live_mean_p95_minus_p05_bcf_note=(
                "A LIVE statistic -- the band this run's simulation produced, "
                "over its six delivery months -- not a backtest one, and "
                "BEFORE the clamp, so it is not the width of the band that "
                "ships (see live_mean_shipped_p95_minus_p05_bcf). Every "
                "other number in this block is measured on the backtest "
                "panel, and the backtest's own overall mean width (8.924 "
                "Bcf) is close enough to this to be mistaken for it."
            ),
            live_mean_shipped_p95_minus_p05_bcf=round(
                float(shipped_width.mean()), 3
            ),
            live_mean_shipped_p95_minus_p05_bcf_note=(
                "The width of the band actually written to "
                "net_storage_contract.csv, after it is widened to contain the "
                "seasonal base. It is wider than the simulated band above, "
                "and that extra width is NOT new information about the "
                "future: it is the distance between two models' point "
                "estimates, which the clamp folds into the band so that p05 "
                "stays below base and p95 above it. Read it as a repair of "
                "the ordering, not as a measured interval -- and note that "
                "the 0.702 coverage above was measured on the unclamped "
                "band, so it does not describe this one either."
            ),
            backtest_mean_p95_minus_p05_bcf=dict(
                overall=8.924, excluding_horizon_1=10.84,
            ),
        ),
    )
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    charts.scenario_fan(
        built["scenarios"], built["curve"], args.output / "s_net_scenarios.png",
        built["seasonal"],
    )
    # The seed `build` actually drew with, not the module default: a
    # non-default `--seed` would otherwise desync the chart from the
    # scenarios plotted beside it, silently.
    simulated = simulate_paths(
        built["curve"], built["factors"], months=len(built["curve"]),
        paths=built["paths"], seed=built["seed"],
    )
    charts.monte_carlo(
        simulated, built["curve"], built["levels"], built["scenarios"],
        args.output / "monte_carlo.png", built["seasonal"],
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
