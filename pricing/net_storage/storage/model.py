"""Far West net storage. Positive = gas put into storage, negative = gas taken out."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

FIELDS = ["keystone", "waha"]


def monthly(folder):
    sources = json.loads((folder/"sources.json").read_text())
    issue = pd.Timestamp(sources["collected_at_utc"]).tz_convert("America/Chicago")
    target = issue.tz_localize(None).to_period("M") + 1
    raw = pd.read_csv(folder/"rrc_monthly.csv")
    raw.index = pd.PeriodIndex(raw.month, freq="M")
    if raw.index.has_duplicates or not raw.index.equals(pd.period_range(raw.index.min(),raw.index.max(),freq="M")):
        raise ValueError("Missing/duplicate monthly reports; do not difference across gaps")
    if raw.index.max() >= target-1:
        raise ValueError("Latest monthly stock must precede issue month")
    stocks = raw[[f+"_mmcf" for f in FIELDS]].astype(float)/1000
    if (stocks<0).any().any() or np.isinf(stocks).any().any():
        raise ValueError("Invalid facility inventory")
    history = stocks.set_axis([f+"_stock_bcf" for f in FIELDS],axis=1)
    history["total_stock_bcf"] = stocks.sum(axis=1,min_count=len(FIELDS))
    change = history.total_stock_bcf.diff()
    history["stock_change_bcf"] = change
    eligible = change.dropna()
    latest = eligible.index.max()
    if latest != raw.index.max() or target.ordinal-latest.ordinal > 6:
        raise ValueError("Latest facility data incomplete or stale")
    # Median of up to five same-calendar-month changes available at the issue date.
    # No monthly observations are divided into artificial daily flows.
    def seasonal(p, known):
        samples=known[known.index.month==p.month].tail(5)
        return float(samples.median()) if len(samples)>=2 else None
    predicted = seasonal(target,eligible)
    if predicted is None:
        raise ValueError("Need two complete prior observations for the target calendar month")
    validation=[]
    lag=target.ordinal-latest.ordinal
    for date, actual in eligible.items():
        prior=eligible[eligible.index<=date-lag]
        estimate=seasonal(date,prior)
        if estimate is not None:
            validation.append(dict(month=str(date),actual_bcf=actual,seasonal_bcf=estimate,
                                   persistence_bcf=prior.iloc[-1],zero_bcf=0.))
    scores=pd.DataFrame(validation)
    mae={name:float((scores[name]-scores.actual_bcf).abs().mean()) for name in
         ["seasonal_bcf","persistence_bcf","zero_bcf"]} if validation else {}
    summary=dict(source="Texas RRC G-3 month-end working inventories",issued_at=issue.isoformat(),
       geography="Keystone (Winkler) and Waha (Reeves), Texas",period=str(target),
       last_observed_month=str(latest),last_stock_bcf=float(history.total_stock_bcf.iloc[-1]),
       last_stock_change_bcf=float(eligible.iloc[-1]),net_storage_bcf=predicted,
       measurement="stock change proxy; reclassifications/corrections may differ from physical flows",
       training_months=list(eligible[eligible.index.month==target.month].tail(5).index.astype(str)),
       validation_months=len(scores),test_reporting_lag_months=lag,mae_bcf=mae)
    return history, scores, summary


def daily(path, as_of, basis):
    # Strict wide format: one facility total per gas day, one common physical unit.
    df = pd.read_excel(path,sheet_name="Daily") if path.suffix.lower()==".xlsx" else pd.read_csv(path)
    flows=[f+"_"+v+"_mmcf" for f in FIELDS for v in ["injection","withdrawal"]]
    stocks=[f+"_end_stock_mmcf" for f in FIELDS]
    if set(df.columns)==set(["gas_day"]+flows):
        mode,cols="flows",flows
    elif set(df.columns)==set(["gas_day"]+stocks):
        mode,cols="inventory",stocks
    else:
        raise ValueError("Use exactly the facility daily flow or end-stock template headers")
    df.index=pd.DatetimeIndex(pd.to_datetime(df.pop("gas_day"),errors="raise"))
    df=df.sort_index()
    if df.empty or df.index.tz is not None or not df.index.equals(df.index.normalize()) or not df.index.equals(pd.date_range(df.index.min(),df.index.max())):
        raise ValueError("Need consecutive, unique gas-day dates")
    vals=df[cols].apply(pd.to_numeric,errors="raise")
    if not np.isfinite(vals).all().all() or (vals<0).any().any():
        raise ValueError("Missing/negative source value; use positive injection/withdrawal magnitudes")
    if mode=="inventory" and basis!="reported":
        raise ValueError("Inventory requires reported end-of-day stocks")
    if mode=="flows":
        net=(vals[flows[0]]-vals[flows[1]]+vals[flows[2]]-vals[flows[3]])/1000
    else:
        net=vals.sum(axis=1).diff().dropna()/1000
    issue=pd.Timestamp(as_of)
    if issue.tzinfo is not None or issue != issue.normalize():
        raise ValueError("as-of must be a local calendar date")
    if len(net)<28 or not 1 <= (issue-net.index[-1]).days <=7:
        raise ValueError("Need 28 complete days through 1–7 days before issue; exclude partial days")
    future=pd.date_range(issue+pd.Timedelta(days=1),periods=7)
    recent=net.iloc[-28:]
    predictions=recent.groupby(recent.index.dayofweek).median().loc[future.dayofweek]
    forecast=pd.DataFrame({"net_storage_bcf":predictions.to_numpy()},index=future)
    summary=dict(source="User-supplied MarketView export",basis=basis,mode=mode,
        source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),as_of=str(issue.date()),
        start=str(future[0].date()),end=str(future[-1].date()),last_observation=str(net.index[-1].date()),
        net_storage_bcf=float(forecast.net_storage_bcf.sum()),
        method="Median of last four observations per weekday; sum seven day volumes.",
        geography="Keystone and Waha facility totals")
    return net.rename("net_storage_bcf"),forecast,summary


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="mode",required=True)
    m=sub.add_parser("public");m.add_argument("input",type=Path)
    d=sub.add_parser("marketview");d.add_argument("input",type=Path)
    d.add_argument("--as-of",required=True);d.add_argument("--basis",choices=["reported","scheduled"],required=True)
    for cmd in (m,d): cmd.add_argument("output",type=Path)
    a=p.parse_args()
    if a.mode=="public":
        history,detail,summary=monthly(a.input);detail_file="monthly_validation.csv"
    else:
        history,detail,summary=daily(a.input,a.as_of,a.basis);detail_file="daily_forecast.csv"
    a.output.mkdir(parents=True,exist_ok=False)
    history.to_csv(a.output/"history.csv",index_label="period")
    detail.to_csv(a.output/detail_file,index=a.mode!="public")
    (a.output/"forecast.json").write_text(json.dumps(summary,indent=2,allow_nan=False)+"\n")
    print(json.dumps(summary,indent=2,allow_nan=False))

if __name__=="__main__":
    main()
