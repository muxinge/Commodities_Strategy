"""Live 6-month forecast: Residential / Commercial / Industrial / Field Use for the Permian Basin (Bcf/d).

Outputs (output/): permian_demand_forecast.csv (long format), permian_demand_forecast.xlsx, permian_report.html.
"""
import sys
from pathlib import Path

import numpy as np, pandas as pd
from . import config as C, model, report
from .history import history
from .sources import weather

# `contract.py` lives in pricing/, four levels up from this file (permian ->
# model -> res&comm+industrial -> demand -> pricing). Mirrors the bootstrap
# in pricing/tests/conftest.py.
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from contract import CORE_COLUMNS, periods as contract_periods, write_forecast  # noqa: E402

# Native component names (config.COMPONENTS uses "Field Use") to the
# contract's names.
_CONTRACT_COMPONENT = {
    "Residential": "Residential",
    "Commercial": "Commercial",
    "Industrial": "Industrial",
    "Field Use": "FieldUse",
}


def _month_key(period: str) -> int:
    """Sortable key for a "YYYY-MM"[-DD] period string: months since year 0."""
    year, month = int(period[:4]), int(period[5:7])
    return year * 12 + month


def to_contract(native: pd.DataFrame, today, source_vintage=None) -> pd.DataFrame:
    """Reshape the native wide forecast (one row per component per month,
    columns base/low/high/warm/cold) onto the shared nine-scenario contract,
    for the balance-of-month + 6-month + 14-day horizon as of `today`.

    The native forecast's monthly index need not line up with the contract's
    horizon: where a required period has no native value, the nearest
    available native month is used instead and that fill is recorded in
    `method`. Nothing is invented silently.

    `source_vintage` is the newest input observation date -- the last month
    of observed history behind the fit. It defaults to `today`, which is
    only correct when the inputs really are current; callers that know the
    history end should pass it, so the output shows the age of the data
    rather than the age of the run.
    """
    native = native.copy()
    native["component"] = native["component"].map(lambda c: _CONTRACT_COMPONENT.get(c, c))
    native["period"] = native["month"].apply(lambda m: pd.Period(m, freq="M").strftime("%Y-%m"))

    horizon = contract_periods(today)
    month_rows = horizon[horizon.period_type.isin(("bom", "month"))]
    day_rows = horizon[horizon.period_type == "day"]

    issued_at = today.isoformat()
    source_vintage = (source_vintage or today).isoformat()

    rows = []
    for component in _CONTRACT_COMPONENT.values():
        comp_native = native[native.component == component].set_index("period")
        available = sorted(comp_native.index, key=_month_key)
        if not available:
            raise ValueError(f"to_contract: no native forecast rows for component {component!r}")

        monthly_scenarios = {}
        for _, hrow in month_rows.iterrows():
            period = hrow.period
            if period in comp_native.index:
                src = comp_native.loc[period]
                fill_note = ""
            else:
                nearest = min(available, key=lambda p: abs(_month_key(p) - _month_key(period)))
                src = comp_native.loc[nearest]
                fill_note = (
                    f"; filled from nearest available native month {nearest} "
                    f"(no native forecast for {period})"
                )

            base, p05, p95 = float(src["base"]), float(src["low"]), float(src["high"])
            warm, cold = float(src["warm"]), float(src["cold"])
            p25 = base + 0.5 * (p05 - base)
            p75 = base + 0.5 * (p95 - base)

            scenarios = {
                "base": (base, "native base" + fill_note),
                "p05": (p05, "native low tail" + fill_note),
                "p25": (p25, "interpolated midpoint between base and p05" + fill_note),
                "p75": (p75, "interpolated midpoint between base and p95" + fill_note),
                "p95": (p95, "native high tail" + fill_note),
                "warm": (warm, "native warm scenario" + fill_note),
                "cold": (cold, "native cold scenario" + fill_note),
                "high_production": (base, "demand has no production scenario; repeats base" + fill_note),
                "low_production": (base, "demand has no production scenario; repeats base" + fill_note),
            }
            monthly_scenarios[period] = scenarios
            for scenario, (value, method) in scenarios.items():
                rows.append(dict(
                    component=component, period=period, period_type=hrow.period_type,
                    scenario=scenario, value=round(value, 6), node="permian",
                    issued_at=issued_at, source_vintage=source_vintage, method=method,
                ))

        for _, hrow in day_rows.iterrows():
            owning_month = hrow.period[:7]
            for scenario, (value, method) in monthly_scenarios[owning_month].items():
                rows.append(dict(
                    component=component, period=hrow.period, period_type="day",
                    scenario=scenario, value=round(value, 6), node="permian",
                    issued_at=issued_at, source_vintage=source_vintage,
                    method=method + f"; repeats owning month {owning_month} (no daily resolution)",
                ))

    return pd.DataFrame(rows, columns=list(CORE_COLUMNS))


def run():
    """Fit, backtest, forecast, write outputs. Returns a dict (hist, idx, F, bt, abl, chosen, meta, long) reusable by backtest.run()."""
    hist = history()
    m_hdd = weather.monthly_hdd_per_day()
    today = pd.Timestamp.today().normalize()
    idx = pd.date_range(pd.Timestamp(today.year, today.month, 1), periods=C.HORIZON_MONTHS, freq="MS")
    F, bt, abl, chosen, meta = model.run(hist, idx, log=print)

    # total band: conformal on the summed backtest error (origins/horizons common to all components)
    piv = lambda col: bt.pivot_table(index=["origin", "horizon"], columns="component", values=col).dropna()
    a, e = piv("actual"), piv("ens_all"); common = a.index.intersection(e.index)
    ql, qh = model.rel_quantiles(pd.DataFrame({"actual": a.loc[common].sum(axis=1)}), e.loc[common].sum(axis=1))
    kw = max(meta[c]["widen"] for c in C.COMPONENTS); ql, qh = kw * ql, kw * qh   # same out-of-sample widening as the components
    base = sum(F[c]["base"] for c in C.COMPONENTS)
    tot = pd.DataFrame({"base": base, "low": base * (1 + ql), "high": base * (1 + qh),
                        "warm": sum(F[c]["warm"] for c in C.COMPONENTS), "cold": sum(F[c]["cold"] for c in C.COMPONENTS)})
    meta["Total"] = dict(ql=ql, qh=qh)

    long = pd.concat({**{c: F[c][["base", "low", "high", "warm", "cold"]] for c in C.COMPONENTS}, "Total": tot}, names=["component", "month"]).reset_index().round(4)
    long["unit"] = "Bcf/d"
    out = C.OUTPUT; out.mkdir(exist_ok=True)
    long.to_csv(out / "permian_demand_forecast.csv", index=False)
    wide = long.pivot(index="month", columns="component", values="base")[C.COMPONENTS + ["Total"]]; wide.index = wide.index.strftime("%b-%Y")
    print("\nBase case, Bcf/d (Permian only):"); print(wide.round(3))

    # holdout scoreboard
    h = bt[bt.holdout]
    score = pd.DataFrame({c: {m: float(np.abs(h[h.component == c][m] - h[h.component == c].actual).mean() * 1000) for m in ("naive", "v1", "reg", "ets", "ens")} for c in C.COMPONENTS}).T
    score["improve_vs_v1_pct"] = (1 - score["ens"] / score["v1"]) * 100
    score["coverage_80_holdout"] = [meta[c]["cov_hold"] * 100 for c in C.COMPONENTS]
    print("\nHoldout MAE (MMcf/d), 12 unseen origins:"); print(score.round(1))

    with pd.ExcelWriter(out / "permian_demand_forecast.xlsx") as w:
        for k in ("base", "low", "high", "warm", "cold"):
            p = long.pivot(index="month", columns="component", values=k)[C.COMPONENTS + ["Total"]]; p.index = p.index.strftime("%b-%Y"); p.to_excel(w, sheet_name=k.title())
        pd.concat({c: F[c][["reg", "ets", "naive"]] for c in C.COMPONENTS}, axis=1).round(4).to_excel(w, sheet_name="Model_parts")
        hh = pd.DataFrame({f"{c} {s}": hist[(c, s)] for c, s in hist}).sort_index(); hh.index = hh.index.strftime("%b-%Y"); hh.round(4).to_excel(w, sheet_name="History_BcfD")
        score.round(2).to_excel(w, sheet_name="Holdout_MAE_MMcfd")
        pd.concat(abl, names=["component"]).round(5).to_excel(w, sheet_name="Selection_steps")
        pd.DataFrame({"assumption": ["Permian share of state sector demand", "plant fuel rate", "NM Permian gas production", "field use source"],
                      "value": [str(C.SHARE), f"{C.PLANT_FUEL_RATE:.4f}", "measured: OCD Eddy + Lea county reports", "TX: RRC lease fuel (measured) + plant rate x production; NM: measured gas x TX fuel rates (assumed)"]}).to_excel(w, sheet_name="Assumptions", index=False)

    # The shared contract file the balance consumes. source_vintage is the
    # last observed month across the history series, not the run date.
    history_end = max(series.index.max() for series in hist.values()).date()
    contract_frame = to_contract(long, today.date(), source_vintage=history_end)
    write_forecast(contract_frame, out / "permian_demand_contract.csv")
    print(f"Contract: {out / 'permian_demand_contract.csv'} "
          f"({len(contract_frame)} rows, source_vintage {history_end})")

    path, regs = report.build(hist, m_hdd, idx, F, long, bt, abl, chosen, meta, score)
    print(f"\nReport: {path}")
    return dict(hist=hist, idx=idx, F=F, bt=bt, abl=abl, chosen=chosen, meta=meta, long=long)
