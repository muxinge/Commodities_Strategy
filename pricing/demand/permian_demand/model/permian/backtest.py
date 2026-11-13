"""Backtest report + gap audit. Replays the model on past dates using only data available then.
Outputs: output/permian_backtest.html and output/permian_backtest.xlsx, plus a console summary.
"""
import numpy as np, pandas as pd
from . import config as C, forecast, model


def run(res=None):
    """res: result dict from forecast.run() (reused to avoid refitting); computed here if None."""
    res = res or forecast.run()
    hist, idx, F, bt, chosen, meta = res["hist"], res["idx"], res["F"], res["bt"], res["chosen"], res["meta"]
    bt = bt.copy(); bt["scope"] = np.where(bt.holdout, "Holdout (unseen)", "Selection (in-sample)")
    M = lambda x: x * 1000  # Bcf/d -> MMcf/d

    def stats(d, col):
        e = d[col] - d.actual
        return pd.Series({"MAE": M(e.abs().mean()), "MAPE %": (e.abs() / d.actual).mean() * 100, "Bias": M(e.mean()), "Bias %": e.mean() / d.actual.mean() * 100})

    # 1. headline: holdout, by component, all methods
    rows = []
    for c in C.COMPONENTS:
        h = bt[(bt.component == c) & bt.holdout]
        lvl = M(h.actual.mean())
        r = {"Component": c, "Avg demand MMcf/d": lvl}
        for m, lab in [("naive", "Benchmark (repeat recent years)"), ("v1", "Simple regression"), ("reg", "Tuned regression"), ("ets", "Exp. smoothing"), ("ens", "ENSEMBLE (live)")]:
            r[f"{lab} MAPE %"] = stats(h, m)["MAPE %"]
        r["Ensemble MAE MMcf/d"] = stats(h, "ens")["MAE"]; r["Ensemble bias %"] = stats(h, "ens")["Bias %"]
        r["Skill vs naive %"] = (1 - stats(h, "ens")["MAE"] / stats(h, "naive")["MAE"]) * 100
        r["80% band coverage % (before widening)"] = meta[c]["cov_hold_raw"] * 100; r["80% band coverage %"] = meta[c]["cov_hold"] * 100; r["Band widened x"] = meta[c]["widen"]
        rows.append(r)
    head = pd.DataFrame(rows).set_index("Component")

    # 2. by horizon (ensemble), all backtest origins and holdout
    hz = pd.concat({c: bt[bt.component == c].groupby("horizon").apply(lambda d: pd.Series({
        "MAPE % (all)": (np.abs(d.ens_all - d.actual) / d.actual).mean() * 100,
        "MAPE % (holdout)": (np.abs(d.ens - d.actual) / d.actual)[d.holdout].mean() * 100,
        "Naive MAPE %": (np.abs(d.naive - d.actual) / d.actual).mean() * 100}), include_groups=False) for c in C.COMPONENTS}, names=["Component"])

    # 3. by season (winter drives the weather risk)
    bt["season"] = bt.origin.add(pd.to_timedelta(bt.horizon * 31, "D")).dt.month.map(lambda m: "Winter (Dec-Feb)" if m in (12, 1, 2) else "Shoulder (Mar-May, Oct-Nov)" if m in (3, 4, 5, 10, 11) else "Summer (Jun-Sep)")
    sea = bt.groupby(["component", "season"]).apply(lambda d: pd.Series({"MAPE %": (np.abs(d.ens_all - d.actual) / d.actual).mean() * 100,
                                                                          "Bias %": ((d.ens_all - d.actual) / d.actual).mean() * 100, "n": len(d)}), include_groups=False)

    # 4. every origin, holdout (for transparency)
    hold = bt[bt.holdout].groupby(["component", "origin"]).apply(lambda d: pd.Series({"MAPE % (6-mo avg)": (np.abs(d.ens - d.actual) / d.actual).mean() * 100,
                                                                                      "Bias %": ((d.ens - d.actual) / d.actual).mean() * 100}), include_groups=False)

    # 5. gap audit
    gaps = []
    for (c, s), y in hist.items():
        gaps.append(dict(Series=f"{c} - {s}", Last_obs=y.index.max().strftime("%b-%Y"), Months_stale=(pd.Timestamp.today().year - y.index.max().year) * 12 + pd.Timestamp.today().month - y.index.max().month, History_months=len(y)))
    gaps = pd.DataFrame(gaps)
    cov = bt.groupby("component").apply(lambda d: pd.Series({"Overall 80% band coverage %": ((d.actual >= d.ens_all * (1 + meta[d.name]["ql"])) & (d.actual <= d.ens_all * (1 + meta[d.name]["qh"]))).mean() * 100}), include_groups=False)


    # 6. stale-input stress test: hide 8 more months of New Mexico data (EIA NM lags 5-11 months) and re-score the holdout
    stress = []
    for c in ["Residential", "Commercial", "Industrial"]:
        h0 = []; h1 = []
        for o in sorted(bt[(bt.component == c) & bt.holdout].origin.unique()):
            o = pd.Timestamp(o); h2 = dict(hist); y = hist[(c, "New Mexico")]; h2[(c, "New Mexico")] = y[y.index <= o - pd.DateOffset(months=8)]
            r0 = model.comp_forecast(hist, c, chosen[c], o, K=12); r1 = model.comp_forecast(h2, c, chosen[c], o, K=12); a = model.actuals(hist, c, r0["idx"])
            h0.append(np.abs(r0["reg"] - a) / a); h1.append(np.abs(r1["reg"] - a) / a)
        stress.append({"Component": c, "Regression MAPE % (normal data)": np.nanmean(np.concatenate(h0)) * 100, "Regression MAPE % (NM 8 months staler)": np.nanmean(np.concatenate(h1)) * 100})
    stress = pd.DataFrame(stress).set_index("Component")

    # 7. sensitivity of the live forecast to the biggest unmeasured assumptions
    tot = {c: F[c]["base"].mean() for c in C.COMPONENTS}
    nm_fu = float(hist[("Field Use", "New Mexico")].iloc[-12:].mean()); base_total = sum(tot.values())
    sens = []
    for sh in (0.5, 1.5):
        d = nm_fu * (sh - 1); sens.append({"Scenario": f"NM fuel rates x{sh} (borrowed from Texas)", "Field Use Bcf/d": tot["Field Use"] + d, "Total Bcf/d": base_total + d, "vs current %": d / base_total * 100})
    for f_ in (0.5, 1.5):
        d = (tot["Residential"] + tot["Commercial"]) * (f_ - 1); sens.append({"Scenario": f"Res+Com Permian share x{f_}", "Field Use Bcf/d": tot["Field Use"], "Total Bcf/d": base_total + d, "vs current %": d / base_total * 100})
    ind_nm = float(hist[("Industrial", "New Mexico")].iloc[-12:].mean())
    for f_ in (0.5, 1.5):
        d = ind_nm * (f_ - 1); sens.append({"Scenario": f"Industrial NM share x{f_}", "Field Use Bcf/d": tot["Field Use"], "Total Bcf/d": base_total + d, "vs current %": d / base_total * 100})
    sens = pd.DataFrame(sens).set_index("Scenario")

    out = C.OUTPUT; out.mkdir(exist_ok=True)
    with pd.ExcelWriter(out / "permian_backtest.xlsx") as w:
        head.round(2).to_excel(w, sheet_name="Headline_holdout"); hz.round(2).to_excel(w, sheet_name="By_horizon"); sea.round(2).to_excel(w, sheet_name="By_season")
        hold.round(2).to_excel(w, sheet_name="Holdout_by_origin"); gaps.to_excel(w, sheet_name="Data_staleness", index=False); stress.round(2).to_excel(w, sheet_name="Stale_NM_stress"); sens.round(3).to_excel(w, sheet_name="Assumption_sensitivity"); bt.round(5).to_excel(w, sheet_name="Raw_backtest", index=False)

    # ---- console ----
    pd.set_option("display.width", 220); pd.set_option("display.max_columns", 30)
    print("\n=== HOLDOUT BACKTEST (12 unseen forecast dates x 6 months) ==="); print(head.round(1).T)
    print("\n=== ENSEMBLE ERROR BY HORIZON (MAPE %) ==="); print(hz["MAPE % (all)"].unstack().round(1))
    print("\n=== BY SEASON (MAPE % / Bias %) ==="); print(sea.round(1))
    print("\n=== DATA STALENESS ==="); print(gaps)
    print("\n=== OVERALL BAND COVERAGE (target 80%) ==="); print(cov.round(0))

    # ---- Monte Carlo backtest + visual page ----
    from . import montecarlo as mc
    from .backtest_page import build_page
    print("\nRunning Monte Carlo backtest (this takes a few minutes)...")
    sim = mc.simulate(hist, chosen, bt); scales = mc.calibrate(sim); rel = mc.reliability(sim, scales); skill = mc.bootstrap_skill(bt)
    print("Spread scale per component:", {k: round(v, 1) for k, v in scales.items()})
    print(rel.pivot(index="component", columns="level", values=["raw", "calibrated"]).round(2))
    print("P(model beats benchmark):", {k: round(float((v > 0).mean()), 2) for k, v in skill.items()})
    html = build_page(head=head, hz=hz, sea=sea, bt=bt, meta=meta, stress=stress, sens=sens, gaps=gaps, sim=sim, scales=scales, rel=rel, skill=skill)
    (out / "permian_backtest.html").write_text(html, encoding="utf-8")
    print("\nSaved:", out / "permian_backtest.html", "|", out / "permian_backtest.xlsx")
