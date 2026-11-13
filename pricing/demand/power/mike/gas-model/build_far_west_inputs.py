#!/usr/bin/env python3
"""Build Far West (Permian, ERCOT) inputs for the burn model:
  - output/far_west_merit_order.csv  : gas units in Far West counties with EIA-923 heat rates
  - output/far_west_net_hourly.csv   : hourly Far West load minus West wind minus Far West solar
"""
import csv
from collections import defaultdict
from pathlib import Path

from build_natural_gas_merit_order import MIN_HEAT_RATE, XlsxReader, as_float, weighted_rate

COUNTIES = {"ECTOR", "WARD", "HOWARD", "SCURRY"}
CC_STEAM_HEAT_RATE = 7.0
EIA860_DIR = Path("downloads/x860")
EIA923_FILE = Path("downloads/x923/EIA923_Schedules_2_3_4_5_M_12_2025_Final.xlsx")


def build_merit_order(out_path: Path) -> None:
    # Plants in the target counties, ERCOT balancing authority
    xp = XlsxReader(EIA860_DIR / "2___Plant_Y2025.xlsx")
    plants = set()
    for r in list(xp.iter_sheet_rows("Plant"))[2:]:
        if r.get(6) == "TX" and r.get(12) == "ERCO" and str(r.get(8, "")).strip().upper() in COUNTIES:
            plants.add(str(r[2]).strip())
    xp.close()

    # EIA-923 gas heat rates, by plant+prime mover and by plant
    xr = XlsxReader(EIA923_FILE)
    pm_sums = defaultdict(lambda: [0.0, 0.0])
    plant_sums = defaultdict(lambda: [0.0, 0.0])
    # idx 0 Plant Id, 13 Prime Mover, 14 Fuel Type, 94 Elec MMBtu, 95 Net Gen MWh
    for r in list(xr.iter_sheet_rows("Page 1 Generation and Fuel Data"))[6:]:
        plant_id = str(r.get(0, "")).strip()
        if plant_id not in plants or str(r.get(14, "")).strip().upper() != "NG":
            continue
        mmbtu, mwh = as_float(r.get(94, "")), as_float(r.get(95, ""))
        if mmbtu is None or mwh is None or mmbtu <= 0 or mwh <= 0:
            continue
        pm = str(r.get(13, "")).strip()
        for sums, key in ((pm_sums, (plant_id, pm)), (plant_sums, plant_id)):
            sums[key][0] += mmbtu
            sums[key][1] += mwh
    xr.close()

    # EIA-860 operable generators burning gas (Energy Source 1 = NG)
    xg = XlsxReader(EIA860_DIR / "3_1_Generator_Y2025.xlsx")
    rows = []
    # idx 2 Plant Code, 3 Plant Name, 6 Generator ID, 8 Prime Mover, 9 Unit Code,
    # 15 Nameplate MW, 33 Energy Source 1
    for r in list(xg.iter_sheet_rows("Operable"))[2:]:
        plant_id = str(r.get(2, "")).strip()
        if plant_id not in plants or str(r.get(33, "")).strip().upper() != "NG":
            continue
        pm = str(r.get(8, "")).strip()
        cap = as_float(r.get(15, ""))
        hr = weighted_rate(*pm_sums[(plant_id, pm)]) if (plant_id, pm) in pm_sums else None
        source = "eia923_ng_plant_prime_mover"
        if pm == "CA":
            # Combined-cycle steam turbine: EIA-923 books its fuel under the combustion
            # turbines, so its own heat rate comes out near zero. Use a typical CC rate.
            hr, source = CC_STEAM_HEAT_RATE, "ca_steam_default_7"
        elif hr is None and plant_id in plant_sums:
            hr, source = weighted_rate(*plant_sums[plant_id]), "eia923_ng_plant"
        if hr is None:
            hr, source = 7.0, "default_7"
        rows.append(
            {
                "plant_id": plant_id,
                "plant_name": str(r.get(3, "")).strip(),
                "generator_id": str(r.get(6, "")).strip(),
                "unit_code": str(r.get(9, "")).strip(),
                "prime_mover_code": pm,
                "energy_source_code": "NG",
                "nameplate_capacity_mw": f"{cap:.6f}" if cap is not None else "",
                "heat_rate_mmbtu_per_mwh": f"{max(hr, MIN_HEAT_RATE):.6f}",
                "heat_rate_source": source,
            }
        )
    xg.close()

    rows.sort(key=lambda x: (float(x["heat_rate_mmbtu_per_mwh"]), -float(x["nameplate_capacity_mw"] or 0), x["plant_name"]))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    mw = sum(float(r["nameplate_capacity_mw"] or 0) for r in rows)
    print(f"Wrote {len(rows)} units, {mw:.0f} MW: {out_path}")


def hourly_series(path: Path, col: str) -> dict[tuple[str, int], float]:
    out = {}
    with path.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            hr = int(r["hour_ending"].split(":")[0])
            out[(r["date"], hr)] = float(r[col])
    return out


def build_net_hourly(out_path: Path) -> None:
    load = hourly_series(Path("data/ercot_permian_load_2025.csv"), "far_west_mw")
    wind = hourly_series(Path("data/ercot_wind_west_2025.csv"), "wind_west_mw")
    solar = hourly_series(Path("data/ercot_solar_far_west_2025.csv"), "solar_far_west_mw")

    keys = sorted(set(load) & set(wind) & set(solar))
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "hour", "far_west_load_mw", "wind_west_mw", "solar_far_west_mw", "net_load_mw"])
        for d, hr in keys:
            net = load[(d, hr)] - wind[(d, hr)] - solar[(d, hr)]
            w.writerow([d, hr, load[(d, hr)], wind[(d, hr)], solar[(d, hr)], f"{net:.2f}"])
    print(f"Wrote {len(keys)} hours: {out_path}")


if __name__ == "__main__":
    build_merit_order(Path("output/far_west_merit_order.csv"))
    build_net_hourly(Path("output/far_west_net_hourly.csv"))
