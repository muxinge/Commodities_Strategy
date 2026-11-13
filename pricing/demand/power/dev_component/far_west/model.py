"""Fit daily Far West electric load and estimate regional gas-fired power burn in Bcf."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

OIL_GAS = ["oil_mmbbl_d", "marketed_gas_bcf_d"]
TEMP = ["heating_c", "cooling_c"]
MODELS = {"calendar": [], "temperature": TEMP, "oil_gas": OIL_GAS, "temperature_oil_gas": TEMP + OIL_GAS}
TZ = "America/Chicago"


def features(days, prod):
    # Lag three calendar months to avoid using contemporaneous production forecasts.
    month = days.index.to_period("M") - 3
    p = prod.reindex(month).set_axis(days.index)
    if p.isna().any().any():
        raise ValueError("Missing lagged Permian production")
    t = days[["midland_odessa_c","pecos_c"]]
    return p.assign(heating_c=(18-t).clip(lower=0).mean(axis=1),
                    cooling_c=(t-18).clip(lower=0).mean(axis=1),
                    weekend=(days.index.dayofweek >= 5).astype(float))


def regression(x, y, target, columns):
    cols = ["weekend"] + columns
    mean = x[cols].mean()
    scale = x[cols].std(ddof=0).replace(0,1)
    z = ((x[cols]-mean)/scale).to_numpy()
    # Fixed ridge penalty stabilizes the correlated monthly oil and gas predictors.
    beta = np.linalg.solve(z.T @ z + 10*np.eye(len(cols)),z.T @ (y-y.mean()))
    fitted = y.mean() + ((target[cols]-mean)/scale) @ beta
    if not np.isfinite(fitted).all() or (fitted <= 0).any():
        raise ValueError("Invalid load prediction")
    return fitted, {"columns":cols,"training_mean":mean.to_dict(),"training_sd":scale.to_dict(),
                    "intercept_mw":float(y.mean()),"coefficients_mw":beta.tolist(),"ridge_penalty":10}


def score(y, p):
    d = p-y
    return {"days":len(d),"mae_mw":float(d.abs().mean()),"bias_mw":float(d.mean()),
            "wape_pct":float(100*d.abs().sum()/y.sum())}


def run(inputs, out):
    meta=json.loads((inputs/"sources.json").read_text())
    daily = lambda n: pd.read_csv(inputs/f"{n}.csv",index_col="date",parse_dates=True)
    hist, future = daily("history"), daily("future")
    start=pd.Timestamp(meta["start"])
    issue=pd.Timestamp(meta["issued_at"]).tz_convert(TZ)
    if start.date() != (issue.date()+pd.Timedelta(days=1)) or not future.index.equals(pd.date_range(start,periods=7)):
        raise ValueError("Expected a forecast for seven local days following issue")
    if hist.index[-1] >= start or not hist.index.equals(pd.date_range(hist.index[0],hist.index[-1])):
        raise ValueError("Load/weather history is incomplete or overlaps forecast")
    prod=pd.read_csv(inputs/"production.csv",index_col="month")
    prod.index=pd.PeriodIndex(prod.index,freq="M")
    x, xf = features(hist,prod), features(future,prod)
    y=hist.load_mw
    comparisons={}; evaluation=[]
    for split,year in [("selection",2025),("test",2026)]:
        train = x.index.year < year
        test = x.index.year == year
        truth = y[test]
        if min(train.sum(),test.sum()) < 28:
            raise ValueError("Insufficient chronological evaluation coverage")
        frame=truth.to_frame("actual_mw")
        for name, cols in MODELS.items():
            frame[name],_ = regression(x[train],y[train],x[test],cols)
        frame["prior_week"] = y.shift(7)[test]
        comparisons[split]={k:score(truth,frame[k]) for k in [*MODELS,"prior_week"]}
        frame["split"]=split
        evaluation.append(frame)
    winner=min(MODELS,key=lambda k:comparisons["selection"][k]["mae_mw"])
    result=future.join(xf)
    for name,cols in MODELS.items():
        result[name+"_mw"],fit=regression(x,y,xf,cols)
        if name == winner:
            final_fit=fit
    result["load_mw"]=result[winner+"_mw"]
    # The load archive can trail the issue date. Show a feasible persistence scenario.
    recent = hist.iloc[-7:]
    if recent.index.dayofweek.nunique() != 7:
        raise ValueError("Persistence needs seven consecutive observed days")
    prior = recent.set_index(recent.index.dayofweek)
    result["latest_weekday_mw"] = prior.loc[result.index.dayofweek,"load_mw"].to_numpy()
    result["persistence_source_date"] = [str(recent.index[recent.index.dayofweek == day][0].date())
                                         for day in result.index.dayofweek]
    local_midnights=pd.date_range(start,periods=8,tz=TZ)
    result["hours"]=(local_midnights[1:]-local_midnights[:-1]).total_seconds()/3600
    result["load_mwh"]=result.load_mw*result.hours
    # Each intensity relates local plant electricity-only gas consumption to zone load.
    # It implicitly includes historical local generation and interregional transfers.
    fuel=pd.read_csv(inputs/"plant_fuel.csv")
    fuel_month=fuel.groupby("month").fuel_mcf.sum()/1_000_000
    demand_month=hist.groupby(hist.index.strftime("%Y-%m")).load_mwh.sum()
    conversion=fuel_month.to_frame("reported_bcf").join(demand_month)
    conversion["bcf_per_mwh"]=conversion.reported_bcf/conversion.load_mwh
    if len(conversion)!=24 or not np.isfinite(conversion).all().all() or (conversion<=0).any().any():
        raise ValueError("Missing or invalid fuel conversion inputs")
    def intensity(index,year):
        return conversion.loc[index.strftime(str(year)+"-%m"),"bcf_per_mwh"].to_numpy()
    result["bcf_per_mwh"]=intensity(result.index,2025)
    result["power_burn_bcf"]=result.load_mwh*result.bcf_per_mwh
    result["latest_weekday_bcf"] = result.latest_weekday_mw * result.hours * result.bcf_per_mwh
    # Evaluate the conversion separately with observed load; EIA volumes are monthly.
    check=conversion.loc["2025-01":"2025-12"].copy()
    check["predicted_bcf_using_actual_load"]=check.load_mwh*conversion.loc["2024-01":"2024-12","bcf_per_mwh"].to_numpy()
    errors=check.predicted_bcf_using_actual_load-check.reported_bcf
    summary={"issued_at":meta["issued_at"],"start":str(start.date()),"end":str(result.index[-1].date()),
             "trained_through":str(hist.index[-1].date()),"selected_model":winner,"selection_rule":"Lowest 2025 daily MW MAE among four regressions; 2026 held out from selection.",
             "metrics":comparisons,"fit":final_fit,"input_production_months":list((future.index.to_period("M")-3).unique().astype(str)),
             "weekly_power_burn_bcf":float(result.power_burn_bcf.sum()),"weekly_load_mwh":float(result.load_mwh.sum()),
             "latest_available_weekday_scenario_bcf":float(result.latest_weekday_bcf.sum()),
             "fuel_conversion_2025_monthly_mae_bcf":float(errors.abs().mean()),
             "fuel_conversion_2025_wape_pct":float(100*errors.abs().sum()/check.reported_bcf.sum())}
    out.mkdir(parents=True,exist_ok=False)
    result.to_csv(out/"weekly_power.csv", index_label="date")
    check.to_csv(out/"fuel_validation.csv")
    conversion.to_csv(out/"monthly_fuel_intensity.csv")
    pd.concat(evaluation).to_csv(out/"load_validation.csv",index_label="date")
    (out/"summary.json").write_text(json.dumps(summary,indent=2,allow_nan=False))
    print(f"{start.date()} to {result.index[-1].date()}: {summary['weekly_power_burn_bcf']:.3f} Bcf, {winner} load regression.")
    return summary


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs",type=Path);parser.add_argument("output",type=Path)
    args=parser.parse_args();run(args.inputs,args.output)
