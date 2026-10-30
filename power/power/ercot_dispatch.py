"""ERCOT power component: residual demand, gas merit order, partial dispatch.

Inspired by neelsomani/gas-model's pipeline; independent implementation.
The default is a retrospective dispatch scenario, not a forecast backtest.
"""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
REFERENCE = "https://github.com/neelsomani/gas-model/tree/e08fb23561dbea2fc3136ebcf348d09227c7df5d"


def read_table(path, sheet, header):
    table = pd.read_excel(path, sheet_name=sheet, header=header)
    table.columns = [" ".join(str(x).split()) for x in table.columns]
    return table


def build_stack(eia_dir):
    """Aggregate combined-cycle combustion and steam equipment together.

    EIA heat input and generation are reported by plant/prime mover, not
    necessarily generator. Blocks deliberately preserve that resolution.
    """
    eia_dir = Path(eia_dir)
    plants = read_table(eia_dir / "2___Plant_Y2024.xlsx", "Plant", 1)
    generators = read_table(eia_dir / "3_1_Generator_Y2024.xlsx", "Operable", 1)
    fuel = read_table(eia_dir / "EIA923_Schedules_2_3_4_5_M_12_2024_Final.xlsx", "Page 1 Generation and Fuel Data", 5)
    plant_ids = plants.loc[plants["Balancing Authority Code"].eq("ERCO"), "Plant Code"]
    g = generators.loc[generators["Plant Code"].isin(plant_ids) & generators["Energy Source 1"].eq("NG") & generators["Status"].eq("OP")].copy()
    f = fuel.loc[fuel["Plant Id"].isin(plant_ids) & fuel["Reported Fuel Type Code"].eq("NG")].copy()
    def block(pm):
        return "CC" if pm in {"CA", "CT", "CC"} else str(pm)
    g["block"] = g["Prime Mover"].map(block)
    f["block"] = f["Reported Prime Mover"].map(block)
    g["capacity_mw"] = pd.to_numeric(g["Summer Capacity (MW)"], errors="coerce")
    if g["capacity_mw"].isna().any() or (g["capacity_mw"] < 0).any():
        raise ValueError("Missing/negative generator summer capacity; review EIA source.")
    for col in ["Elec Fuel Consumption MMBtu", "Net Generation (Megawatthours)"]:
        f[col] = pd.to_numeric(f[col], errors="coerce")
    f = f.dropna(subset=["Elec Fuel Consumption MMBtu", "Net Generation (Megawatthours)"])
    rates = f.groupby(["Plant Id", "block"])[["Elec Fuel Consumption MMBtu", "Net Generation (Megawatthours)"]].sum()
    rates["heat_rate"] = rates.iloc[:, 0] / rates.iloc[:, 1]
    valid = rates.loc[rates["heat_rate"].between(5, 20) & (rates.iloc[:, 1] > 0)]
    fallback = valid.groupby("block")[["Elec Fuel Consumption MMBtu", "Net Generation (Megawatthours)"]].sum()
    fallback = fallback.iloc[:, 0] / fallback.iloc[:, 1]
    rows = []
    for (plant, kind), group in g.groupby(["Plant Code", "block"]):
        capacity = group["capacity_mw"].sum()
        if capacity == 0:
            continue
        key = (plant, kind)
        direct = key in valid.index
        if not direct and kind not in fallback.index:
            raise ValueError(f"No defensible heat-rate fallback for {key}")
        rate = valid.loc[key, "heat_rate"] if direct else fallback.loc[kind]
        rows.append({"block_id": f"{int(plant)}_{kind}", "plant_id": int(plant),
                     "plant_name": group["Plant Name"].iloc[0], "technology": kind,
                     "fuel": "NG", "balancing_authority": "ERCO", "capacity_mw": capacity,
                     "heat_rate_mmbtu_per_mwh": rate,
                     "heat_rate_source": "EIA923_2024_plant_block" if direct else "EIA923_2024_ERCO_technology_fallback",
                     "generator_count": len(group), "availability": 1.0})
    stack = pd.DataFrame(rows).sort_values(["heat_rate_mmbtu_per_mwh", "block_id"]).reset_index(drop=True)
    if stack.empty:
        raise ValueError("No ERCOT gas fleet found")
    manifest = {"reference": REFERENCE, "fleet_year": 2024,
                "capacity_basis": "EIA860 summer capacity, operating primary-NG generators at ERCO plants",
                "combined_cycle": "CT, CA and CC grouped at plant to combine combustion and steam generation",
                "heat_rate_screen": "5–20 MMBtu/MWh; invalid/missing plant blocks use generation-weighted valid ERCO technology average, flagged per row",
                "fallback_blocks": int(stack.heat_rate_source.str.endswith("fallback").sum()),
                "sources": ["https://www.eia.gov/electricity/data/eia860/archive/xls/eia8602024.zip", "https://www.eia.gov/electricity/data/eia923/archive/xls/f923_2024.zip"],
                "files": [{"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(eia_dir.glob("*.xlsx"))]}
    return stack, manifest


def dispatch(required_mw, stack, availability=1.0):
    """Heat-rate merit order with fractional final block and explicit shortage.

    Assumes uniform fuel price and ignores nonfuel variable costs, start costs,
    ramps, minimum stable output and transmission. Availability is a scenario.
    """
    demand = np.asarray(required_mw, dtype=float)
    if demand.ndim != 1 or not len(demand) or not np.isfinite(demand).all() or (demand < 0).any():
        raise ValueError("Demand must be a finite nonnegative vector")
    if not np.isfinite(availability) or not 0 <= availability <= 1:
        raise ValueError("Availability must be between zero and one")
    if stack.empty or stack.block_id.isna().any() or stack.block_id.duplicated().any() or not stack.fuel.eq("NG").all():
        raise ValueError("Need unique, nonempty, gas-only blocks")
    fields = ["capacity_mw", "heat_rate_mmbtu_per_mwh", "availability"]
    values = stack[fields].to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values[:, :2] <= 0).any() or ((values[:, 2] < 0) | (values[:, 2] > 1)).any():
        raise ValueError("Invalid capacity, heat rate or block availability")
    ordered = stack.sort_values(["heat_rate_mmbtu_per_mwh", "block_id"]).reset_index(drop=True)
    capacity = ordered.capacity_mw.to_numpy() * ordered.availability.to_numpy() * availability
    before = np.cumsum(capacity) - capacity
    allocated = np.minimum(np.maximum(demand[:, None] - before, 0), capacity)
    served = allocated.sum(axis=1)
    heat = allocated @ ordered.heat_rate_mmbtu_per_mwh.to_numpy()
    marginal = np.full(len(demand), np.nan)
    active = allocated > 1e-8
    for i in np.flatnonzero(active.any(axis=1)):
        marginal[i] = ordered.heat_rate_mmbtu_per_mwh.iloc[np.flatnonzero(active[i])[-1]]
    result = pd.DataFrame({"required_gas_mw": demand, "dispatched_gas_mw": served,
                           "unserved_residual_mw": np.maximum(demand - served, 0),
                           "heat_input_mmbtu_per_hour": heat, "marginal_heat_rate": marginal,
                           "weighted_heat_rate": np.divide(heat, served, out=np.full(len(demand), np.nan), where=served > 0),
                           "dispatched_blocks": active.sum(axis=1)})
    return result, ordered, allocated


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--eia-dir", type=Path, help="Build stack from the three original 2024 EIA workbooks")
    p.add_argument("--stack", type=Path, default=ROOT / "data/ercot_gas_stack_2024.csv")
    p.add_argument("--hourly", type=Path, default=ROOT / "results/hourly_results.csv", help="Existing baseline hourly results with estimated_gas_mwh")
    p.add_argument("--availability", type=float, default=1.0, help="Uniform capacity multiplier; scenario only, not observed outages")
    p.add_argument("--output-dir", type=Path, default=ROOT / "results_dispatch")
    args = p.parse_args()
    if args.eia_dir:
        stack, manifest = build_stack(args.eia_dir)
        args.stack.parent.mkdir(parents=True, exist_ok=True)
        stack.to_csv(args.stack, index=False)
        args.stack.with_suffix(".json").write_text(json.dumps(manifest, indent=2))
    else:
        stack = pd.read_csv(args.stack)
    hourly = pd.read_csv(args.hourly)
    stamps = [pd.Timestamp(x) for x in hourly.timestamp_utc]
    if any(x.tzinfo is None for x in stamps):
        raise ValueError("Input timestamps must explicitly include a timezone")
    index = pd.DatetimeIndex(pd.to_datetime(stamps, utc=True))
    if index.has_duplicates or not index.is_monotonic_increasing or (len(index) > 1 and not (np.diff(index.asi8) == 3_600_000_000_000).all()):
        raise ValueError("Inputs must be unique consecutive physical hours")
    result, ordered, allocation = dispatch(hourly.estimated_gas_mwh, stack, args.availability)
    result.index = index
    result.index.name = "timestamp_utc"
    result["gas_burn_bcf"] = result.heat_input_mmbtu_per_hour / (1.036 * 1_000_000)
    if "reported_gas_mwh" in hourly:
        result["reported_gas_mwh"] = hourly.reported_gas_mwh.to_numpy()
        result["generation_error_mwh"] = result.dispatched_gas_mw - result.reported_gas_mwh
    local = index.tz_convert("America/Chicago")
    energy_cols = ["required_gas_mw", "dispatched_gas_mw", "unserved_residual_mw", "heat_input_mmbtu_per_hour", "gas_burn_bcf"]
    daily = result.groupby(local.strftime("%Y-%m-%d"))[energy_cols].sum()
    daily = daily.rename(columns={"required_gas_mw": "required_gas_mwh", "dispatched_gas_mw": "dispatched_gas_mwh", "unserved_residual_mw": "unserved_residual_mwh", "heat_input_mmbtu_per_hour": "heat_input_mmbtu"})
    daily.index.name = "date_local"
    daily["hours"] = result.groupby(local.strftime("%Y-%m-%d")).size()
    block_summary = ordered.copy()
    block_summary["dispatched_mwh"] = allocation.sum(axis=0)
    block_summary["heat_input_mmbtu"] = block_summary.dispatched_mwh * block_summary.heat_rate_mmbtu_per_mwh
    out = args.output_dir
    out.mkdir(parents=True, exist_ok=True)
    result.to_csv(out / "hourly_dispatch.csv")
    daily.to_csv(out / "daily_power_burn.csv")
    block_summary.to_csv(out / "merit_order_dispatch.csv", index=False)
    summary = {"hours": len(result), "gas_blocks": len(stack), "summer_capacity_mw": float(stack.capacity_mw.sum()),
               "availability_scenario": args.availability, "unserved_hours": int((result.unserved_residual_mw > 1e-6).sum()),
               "unserved_mwh": float(result.unserved_residual_mw.sum()), "estimated_burn_bcf_per_day": float(daily.gas_burn_bcf.mean()),
               "weighted_heat_rate": float(result.heat_input_mmbtu_per_hour.sum()/result.dispatched_gas_mw.sum()) if result.dispatched_gas_mw.sum() else None,
               "interpretation": "Historical dispatch scenario using actual load/non-gas generation and fixed 2024 fleet. Not a forecast backtest. 2024 final-data release vintages were not reconstructed.",
               "limitations": "Full summer capacity by default; no unit commitment, ramps, outages, congestion, or 2025 additions/retirements. Shortfall is against this modeled gas fleet, not an ERCOT outage prediction. Burn is model-implied; unserved residual has no assigned fuel burn."}
    (out / "dispatch_summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
