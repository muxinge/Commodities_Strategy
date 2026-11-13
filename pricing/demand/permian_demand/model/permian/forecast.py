"""Live 6-month forecast: Residential / Commercial / Industrial / Field Use for the Permian Basin (Bcf/d).

Outputs (output/): permian_demand_forecast.csv (long format), permian_demand_forecast.xlsx, permian_report.html.
"""
import numpy as np, pandas as pd
from . import config as C, model, report
from .history import history
from .sources import weather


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

    path, regs = report.build(hist, m_hdd, idx, F, long, bt, abl, chosen, meta, score)
    print(f"\nReport: {path}")
    return dict(hist=hist, idx=idx, F=F, bt=bt, abl=abl, chosen=chosen, meta=meta, long=long)
