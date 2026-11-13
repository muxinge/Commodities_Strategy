"""Next-day ERCOT forecast using published load/wind/solar forecast vintages.

Other supply is an explicit seasonal proxy. Forecast snapshots are retained
for later evaluation; no historical reconstruction error is forecast accuracy.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import html
import io
import json
from pathlib import Path
import re
from urllib.request import urlopen
from zipfile import ZipFile

import numpy as np
import pandas as pd
from ercot_data import _day_starts, _report_keys
from ercot_dispatch import dispatch

ROOT = Path(__file__).resolve().parent
TZ = "America/Chicago"
REPORTS = {"load": (12312, "DeliveryDate", "HourEnding", "SystemTotal"),
           "wind": (14787, "DELIVERY_DATE", "HOUR_ENDING", "STWPF_SYSTEM_WIDE"),
           "solar": (21809, "DELIVERY_DATE", "HOUR_ENDING", "STPPF_SYSTEM_WIDE")}
OTHER = ["coal_mwh", "nuclear_mwh", "hydro_mwh", "biomass_mwh", "other_mwh", "storage_mwh"]


def utcnow():
    return pd.Timestamp(datetime.now(timezone.utc))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def published_time(name):
    match = re.search(r"\.(20\d{6})\.(\d{6})\d*\.", name)
    if not match:
        raise ValueError(f"Missing publication timestamp: {name}")
    # Ambiguous fall-back publication times fail rather than silently guess.
    stamp = pd.to_datetime(match[1] + match[2], format="%Y%m%d%H%M%S").tz_localize(TZ, ambiguous="NaT", nonexistent="NaT")
    if pd.isna(stamp):
        raise ValueError("Ambiguous/nonexistent local publication time")
    return stamp.tz_convert("UTC")


def select_report(listing, as_of):
    candidates = []
    for row in re.findall(r"<tr>.*?</tr>", listing, flags=re.S):
        name = re.search(r"cdr[^<]+_csv\.zip", row)
        link = re.search(r"href=['\"](/misdownload/[^'\"]+)", row)
        if name and link:
            try:
                stamp = published_time(name[0])
            except ValueError:
                continue
            if stamp <= as_of:
                candidates.append((stamp, name[0], "https://www.ercot.com" + html.unescape(link[1])))
    if not candidates:
        raise ValueError("No eligible public CSV forecast found in report listing")
    return max(candidates)


def parse_report(data, kind, target_date):
    _, date_col, hour_col, value_col = REPORTS[kind]
    with ZipFile(io.BytesIO(data)) as archive:
        names = [n for n in archive.namelist() if n.lower().endswith(".csv")]
        if len(names) != 1:
            raise ValueError("Expected one CSV per forecast archive")
        frame = pd.read_csv(archive.open(names[0]))
    required = {date_col, hour_col, value_col, "DSTFlag"}
    if not required.issubset(frame):
        raise ValueError(f"Missing {kind} columns: {required - set(frame)}")
    dates = pd.to_datetime(frame[date_col], format="%m/%d/%Y", errors="raise")
    day = pd.Timestamp(target_date).normalize()
    frame = frame.loc[dates.eq(day)].copy()
    if frame.empty:
        raise ValueError(f"{kind} forecast does not cover {target_date}")
    lookup = dict(zip(_report_keys(day, 60), _day_starts(day, 60).tz_convert("UTC")))
    values = {}
    for _, row in frame.iterrows():
        hour = str(row[hour_col]).split(":")[0]
        if not re.fullmatch(r"\d{1,2}", hour) or row.DSTFlag not in {"N", "Y"}:
            raise ValueError("Invalid hour or repeated-hour flag")
        key = (int(hour) * 60, row.DSTFlag == "Y")
        if key not in lookup or lookup[key] in values:
            raise ValueError(f"Duplicate/nonexistent {kind} hour: {key}")
        value = float(row[value_col])
        if not np.isfinite(value) or value < 0:
            raise ValueError(f"Missing/negative {kind} forecast value at {key}")
        values[lookup[key]] = value
    if set(values) != set(lookup.values()):
        raise ValueError(f"Incomplete {kind} day; expected {len(lookup)} physical hours")
    return pd.Series(values, name=kind + "_mw").sort_index()


def historical_supply(history_path, target_date, as_of):
    """Use last available year's target-month hourly profile for other supply."""
    data = Path(history_path).read_bytes()
    history = pd.read_csv(io.BytesIO(data))
    index = pd.DatetimeIndex(pd.to_datetime(history.timestamp_utc, utc=True))
    if index.has_duplicates or (index >= as_of).any():
        raise ValueError("Historical supply contains duplicates or observations at/after as-of")
    local = index.tz_convert(TZ)
    month = pd.Timestamp(target_date).month
    chosen = local.month == month
    if not chosen.any():
        raise ValueError("No historical observations for target month")
    year = int(local[chosen].year.max())
    chosen &= local.year == year
    values = history.loc[chosen, OTHER].copy()
    if not np.isfinite(values.to_numpy(dtype=float)).all():
        raise ValueError("Missing historical supply inputs")
    profile = values.groupby(local[chosen].hour).mean()
    if list(profile.index) != list(range(24)):
        raise ValueError("Incomplete historical hour-of-day profile")
    profile.index.name = "hour_local"
    meta = {"source_sha256": digest(data), "source_year": year, "source_month": month,
            "method": "Mean by Chicago hour of day in latest available historical target month; not a current outage or dispatch forecast",
            "storage": "Signed historical WSL retained; Other remains intact, so no additional storage discharge is subtracted"}
    return profile, meta


def make_snapshot(parent, history, stack_path, target_date=None, source="mis"):
    folder = Path(parent) / utcnow().strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(parents=True, exist_ok=False)
    records = {}
    target_date = target_date or str((utcnow().tz_convert(TZ).date() + pd.Timedelta(days=1)))
    api = None
    if source == "api":
        import ercot_api
        api = ercot_api.ErcotApi()
    for kind, (report_id, *_) in REPORTS.items():
        if api:
            raw, published = ercot_api.forecast_zip(api, kind, target_date, utcnow())
            (folder / f"{kind}.zip").write_bytes(raw)
            path = ercot_api.ENDPOINTS[kind][0]
            records[kind] = {"published_utc": published.isoformat(), "retrieved_utc": utcnow().isoformat(),
                             "source_name": path, "url": f"{ercot_api.BASE_URL}/{path}", "listing_url": None,
                             "file": f"{kind}.zip", "sha256": digest(raw), "forecast_column": REPORTS[kind][3]}
            continue
        listing_url = f"https://www.ercot.com/misapp/GetReports.do?reportTypeId={report_id}"
        listing = urlopen(listing_url, timeout=45).read().decode()
        published, name, url = select_report(listing, utcnow())
        raw = urlopen(url, timeout=45).read()
        with ZipFile(io.BytesIO(raw)) as archive:
            if archive.testzip() is not None:
                raise ValueError("Corrupt downloaded forecast")
        (folder / f"{kind}.zip").write_bytes(raw)
        records[kind] = {"published_utc": published.isoformat(), "retrieved_utc": utcnow().isoformat(),
                         "source_name": name, "url": url, "listing_url": listing_url,
                         "file": f"{kind}.zip", "sha256": digest(raw), "forecast_column": REPORTS[kind][3]}
    profile, meta = historical_supply(history, target_date, utcnow())
    profile.to_csv(folder / "other_supply.csv")
    stack_bytes = Path(stack_path).read_bytes()
    (folder / "stack.csv").write_bytes(stack_bytes)
    manifest = {"as_of_utc": utcnow().isoformat(), "target_date": target_date, "reports": records,
                "other_supply": meta, "other_supply_sha256": digest((folder / "other_supply.csv").read_bytes()),
                "stack_sha256": digest(stack_bytes), "fleet_vintage": 2024}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return folder


def forecast(snapshot, availability=1., wind_factor=1., solar_factor=1., net_imports_mw=0., heat_content=1.036, demand=None):
    snapshot = Path(snapshot)
    meta = json.loads((snapshot / "manifest.json").read_text())
    as_of = pd.Timestamp(meta["as_of_utc"])
    if as_of.tzinfo is None:
        raise ValueError("Snapshot as-of must be timezone-aware")
    target = pd.Timestamp(meta["target_date"])
    expected = _day_starts(target, 60).tz_convert("UTC")
    if expected[0] <= as_of:
        raise ValueError("Target day must start after the saved forecast as-of time")
    if target.date() != as_of.tz_convert(TZ).date() + pd.Timedelta(days=1):
        raise ValueError("This command requires the next Chicago calendar day")
    for factor in [wind_factor, solar_factor]:
        if not np.isfinite(factor) or not 0 <= factor <= 1:
            raise ValueError("Renewable realization factors must be between zero and one")
    if not np.isfinite(net_imports_mw) or not np.isfinite(heat_content) or heat_content <= 0:
        raise ValueError("Invalid imports or gas heat content")
    series = []
    for kind in REPORTS:
        record = meta["reports"][kind]
        published, retrieved = pd.Timestamp(record["published_utc"]), pd.Timestamp(record["retrieved_utc"])
        if published.tzinfo is None or retrieved.tzinfo is None or not published <= retrieved <= as_of:
            raise ValueError("Invalid forecast publication/retrieval ordering")
        if as_of - published > pd.Timedelta(hours=6):
            raise ValueError(f"{kind} forecast more than six hours old at issue time")
        raw = (snapshot / f"{kind}.zip").read_bytes()
        if digest(raw) != record["sha256"]:
            raise ValueError(f"{kind} source hash mismatch")
        series.append(parse_report(raw, kind, target))
    for name, key in [("other_supply.csv", "other_supply_sha256"), ("stack.csv", "stack_sha256")]:
        if digest((snapshot / name).read_bytes()) != meta[key]:
            raise ValueError(f"Snapshot input changed: {name}")
    inputs = pd.concat(series, axis=1)
    if not inputs.index.equals(expected) or inputs.isna().any().any():
        raise ValueError("Forecast inputs do not align")
    if demand is not None:
        # Weather-driven model replaces ERCOT's published load; published value kept for comparison.
        if not demand.index.equals(expected) or not np.isfinite(demand.to_numpy()).all():
            raise ValueError("Demand model forecast does not align with target day")
        inputs["ercot_published_load_mw"] = inputs.load_mw
        inputs["load_mw"] = demand.to_numpy()
    profile = pd.read_csv(snapshot / "other_supply.csv", index_col="hour_local")
    if list(profile.index) != list(range(24)) or not np.isfinite(profile[OTHER].to_numpy()).all():
        raise ValueError("Invalid saved other-supply profile")
    for col in OTHER:
        inputs[col.replace("_mwh", "_assumed_mw")] = profile.loc[expected.tz_convert(TZ).hour, col].to_numpy()
    inputs["wind_used_mw"] = inputs.wind_mw * wind_factor
    inputs["solar_used_mw"] = inputs.solar_mw * solar_factor
    inputs["other_net_supply_mw"] = inputs[[c.replace("_mwh", "_assumed_mw") for c in OTHER]].sum(axis=1)
    inputs["net_imports_assumed_mw"] = net_imports_mw
    residual = inputs.load_mw - inputs.wind_used_mw - inputs.solar_used_mw - inputs.other_net_supply_mw - net_imports_mw
    inputs["surplus_non_gas_mw"] = (-residual).clip(lower=0)
    result, _, _ = dispatch(residual.clip(lower=0), pd.read_csv(snapshot / "stack.csv"), availability)
    result.index = expected
    combined = inputs.join(result)
    combined.index.name = "timestamp_utc"
    combined.insert(0, "timestamp_local", expected.tz_convert(TZ).astype(str))
    combined["gas_burn_bcf"] = combined.heat_input_mmbtu_per_hour / (heat_content * 1_000_000)
    balance = combined.wind_used_mw + combined.solar_used_mw + combined.other_net_supply_mw + net_imports_mw + combined.dispatched_gas_mw + combined.unserved_residual_mw - combined.surplus_non_gas_mw
    if not np.allclose(combined.load_mw, balance, atol=1e-7, rtol=0):
        raise ValueError("Forecast power balance failed")
    summary = {"target_date": str(target.date()), "as_of_utc": as_of.isoformat(), "hours": len(combined),
               "load_mwh": float(combined.load_mw.sum()), "gas_generation_mwh": float(combined.dispatched_gas_mw.sum()),
               "peak_gas_mw": float(combined.dispatched_gas_mw.max()), "gas_burn_bcf": float(combined.gas_burn_bcf.sum()),
               "unserved_residual_mwh": float(combined.unserved_residual_mw.sum()),
               "availability_scenario": availability, "wind_realization_factor": wind_factor, "solar_realization_factor": solar_factor,
               "net_imports_assumed_mw": net_imports_mw, "heat_content_mmbtu_per_mcf": heat_content,
               "other_supply": meta["other_supply"], "reports": meta["reports"],
               "limitations": ["Uses ERCOT published load/renewable forecasts, not a newly trained weather model.",
                               "Wind and solar forecasts represent uncurtailed potential; default realization is 100%.",
                               "Other supply uses a 2025 seasonal profile; storage accounting may have changed since then.",
                               "Fixed 2024 gas fleet and assumed availability; no current outage, ramp, start-cost or transmission model.",
                               "No measured accuracy yet. Later actuals are needed; gas burn remains model-implied."]}
    return combined, summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--download", action="store_true")
    mode.add_argument("--snapshot", type=Path, help="Replay an archived snapshot without network access")
    p.add_argument("--source", choices=["mis", "api"], default="mis",
                   help="Download from public MIS pages (no key) or the authenticated ERCOT Public API")
    p.add_argument("--history", type=Path, default=ROOT / "results/hourly_results.csv")
    p.add_argument("--stack", type=Path, default=ROOT / "data/ercot_gas_stack_2024.csv")
    p.add_argument("--snapshot-dir", type=Path, default=ROOT / "data/forecast_snapshots")
    p.add_argument("--output-dir", type=Path)
    p.add_argument("--demand-model", action="store_true",
                   help="Use ercot_demand.py's weather-driven load forecast instead of ERCOT's published load")
    p.add_argument("--availability", type=float, default=1.)
    p.add_argument("--wind-factor", type=float, default=1.)
    p.add_argument("--solar-factor", type=float, default=1.)
    p.add_argument("--net-imports-mw", type=float, default=0.)
    args = p.parse_args()
    folder = make_snapshot(args.snapshot_dir, args.history, args.stack, source=args.source) if args.download else args.snapshot
    demand = None
    if args.demand_model:
        import ercot_demand
        demand = ercot_demand.forecast_next_day()
    result, summary = forecast(folder, args.availability, args.wind_factor, args.solar_factor, args.net_imports_mw, demand=demand)
    summary["load_source"] = "ercot_demand.py weather model" if demand is not None else "ERCOT published forecast"
    out = args.output_dir or ROOT / "results_forecast" / utcnow().strftime("%Y%m%dT%H%M%S%fZ")
    out.mkdir(parents=True, exist_ok=False)
    result.to_csv(out / "hourly_forecast.csv")
    (out / "forecast_summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False))
    (out / "snapshot_path.txt").write_text(str(folder.resolve()) + "\n")
    print(f"Snapshot: {folder.resolve()}")
    print(f"Forecast for {summary['target_date']}: {summary['hours']} hours, {summary['gas_generation_mwh']:,.0f} MWh gas generation, {summary['gas_burn_bcf']:.3f} Bcf implied gas burn.")
    print(f"Results: {out.resolve()}")
    print("First forecast, not validated accuracy. Read assumptions in forecast_summary.json.")


if __name__ == "__main__":
    main()
