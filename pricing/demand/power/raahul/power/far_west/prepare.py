"""Prepare auditable daily FWEST load/weather, monthly Permian production and plant fuel inputs."""
import argparse
import calendar
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd
from fetch import CITIES

# ERCOT Independent Review of Oncor Delaware Basin Stages 3 and 4, Fig 2.1.
COUNTIES = set("Andrews Borden Brewster Crane Crockett Culberson Dawson Ector Glasscock Howard Loving Martin Midland Pecos Presidio Reagan Reeves Terrell Upton Ward Winkler".split()) | {"Jeff Davis"}


def workbook(path, token, **kwargs):
    with ZipFile(path) as z:
        names = [n for n in z.namelist() if token.lower() in n.lower() and n.endswith(".xlsx")]
        if len(names) != 1:
            raise ValueError(f"Expected one workbook matching {token} in {path}")
        return pd.read_excel(io.BytesIO(z.read(names[0])), **kwargs)


def load_days(path):
    f = workbook(path, "native_load", usecols=["Hour Ending", "FWEST"]).dropna(how="all")
    f["Hour Ending"] = f["Hour Ending"].map(lambda x: x.strftime("%m/%d/%Y %H:%M") if isinstance(x,datetime) else x)
    parts = f["Hour Ending"].str.extract(r"^(\d\d/\d\d/\d{4}) (\d\d):00( DST)?$")
    dates = pd.to_datetime(parts[0], format="%m/%d/%Y")
    # Generate physical local intervals, including ERCOT's second HE02 at fall-back.
    expected_days = pd.date_range(dates.min(), dates.max() + pd.Timedelta(days=1), tz="America/Chicago")
    hours = pd.date_range(expected_days[0], expected_days[-1], freq="h", inclusive="left")
    labels = hours.strftime("%m/%d/%Y") + " " + (hours.hour + 1).astype(str).str.zfill(2) + ":00"
    labels = labels + np.where(labels.duplicated(), " DST", "")
    if not np.array_equal(labels, f["Hour Ending"]) or not np.isfinite(f.FWEST).all() or (f.FWEST <= 0).any():
        raise ValueError(f"Invalid physical hours or FWEST load in {path}")
    return f.FWEST.groupby(dates).agg(load_mwh="sum", load_mw="mean", hours="count")


def production(path, code):
    frame = pd.read_excel(path, header=None)
    if code not in frame.values or not str(frame.iloc[1,0]).startswith("U.S. Energy Information Administration"):
        raise ValueError(f"Unexpected STEO workbook for {code}")
    header = next(i for i,row in frame.iterrows() if row.iloc[1] == "Eagle Ford" and "Permian" in row.values)
    col = list(frame.iloc[header]).index("Permian")
    data = frame.iloc[header+1:]
    data = data[data[0].map(lambda x: isinstance(x, datetime))]
    values = pd.Series(pd.to_numeric(data[col]).values, index=pd.DatetimeIndex(data[0]).to_period("M"))
    if values.index.has_duplicates or (values.dropna() <= 0).any():
        raise ValueError("Invalid EIA monthly values")
    return values


def weather(folder, kind):
    series = []
    for city in CITIES:
        report = json.loads((folder/f"{kind}_{city}.json").read_text())
        if report["daily_units"]["temperature_2m_mean"] != "°C" or report["timezone"] != "America/Chicago":
            raise ValueError("Weather units/time zone changed")
        d = report["daily"]
        series.append(pd.Series(d["temperature_2m_mean"], index=pd.to_datetime(d["time"]), name=city+"_c"))
    df = pd.concat(series, axis=1)
    if not np.isfinite(df).all().all() or not df.index.equals(pd.date_range(df.index.min(),df.index.max())):
        raise ValueError("Incomplete regional weather days")
    return df


def fuel_records(folder, year):
    suffix = "" if year == 2025 else "_2024"
    plants = workbook(folder/f"plants{suffix}.zip", "Plant_Y", header=1)
    zones = plants.loc[plants.State.eq("TX") & plants.County.isin(COUNTIES), ["Plant Code","County"]]
    fuel = workbook(folder/f"fuel{suffix}.zip","Schedules_2_3_4",sheet_name="Page 1 Generation and Fuel Data",header=5)
    fuel.columns = [" ".join(str(c).split()) for c in fuel]
    fuel = fuel.loc[fuel["Reported Fuel Type Code"].eq("NG") & fuel["Balancing Authority Code"].eq("ERCO")].merge(
        zones, left_on="Plant Id", right_on="Plant Code",validate="many_to_one")
    if fuel.empty or not fuel["Physical Unit Label"].str.lower().eq("mcf").all():
        raise ValueError("Expected EIA ERCOT natural gas records in Mcf")
    months = ["Elec_Quantity " + calendar.month_name[i] for i in range(1,13)]
    vals = fuel[months].apply(pd.to_numeric,errors="coerce")
    if not np.allclose(vals.fillna(0).sum(axis=1), pd.to_numeric(fuel["Electric Fuel Consumption Quantity"])):
        raise ValueError("Monthly fuel records do not reconcile with annual total")
    fuel[months] = vals.fillna(0)
    rows = fuel.groupby(["Plant Id","Plant Name","County"])[months].sum().stack().rename("fuel_mcf").reset_index()
    rows["month"] = rows.pop("level_3").map({c:f"{year}-{i:02}" for i,c in enumerate(months,1)})
    return rows


def prepare(folder, out):
    meta = json.loads((folder/"manifest.json").read_text())
    for name, rec in meta["sources"].items():
        if hashlib.sha256((folder/name).read_bytes()).hexdigest() != rec["sha256"]:
            raise ValueError(f"Source checksum failed for {name}")
    load = pd.concat([load_days(f) for f in sorted(folder.glob("load_*.zip"))])
    history = load.join(weather(folder,"history"),how="inner")
    future = weather(folder,"forecast")
    if not history.index.equals(pd.date_range(load.index.min(), history.index.max())):
        raise ValueError("Historical dates are incomplete")
    if not future.index.equals(pd.date_range(meta["start"], periods=7)):
        raise ValueError("Forecast requires seven complete local dates")
    prod = pd.concat([production(folder/"oil.xlsx","COPRPM").rename("oil_mmbbl_d"),
                      production(folder/"gas.xlsx","NGMPPM").rename("marketed_gas_bcf_d")],axis=1)
    cutoff = pd.Timestamp(meta["start"]).to_period("M") - 3
    prod = prod.loc["2021-01":cutoff].dropna()
    fuels = pd.concat([fuel_records(folder,year) for year in [2024,2025]])
    out.mkdir(parents=True,exist_ok=False)
    for name, frame in [("history",history),("future",future),("production",prod)]:
        frame.to_csv(out/f"{name}.csv",index_label="month" if name=="production" else "date")
    fuels.to_csv(out/"plant_fuel.csv",index=False)
    (out/"sources.json").write_text(json.dumps(meta,indent=2))


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("snapshot",type=Path); p.add_argument("output",type=Path)
    args=p.parse_args(); prepare(args.snapshot,args.output)
