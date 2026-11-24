#!/usr/bin/env python3
"""Build Far West (Permian, ERCOT) inputs for the burn model:
  - output/far_west_merit_order.csv  : gas units in Far West counties with EIA-923 heat rates
  - output/far_west_net_hourly.csv   : hourly Far West load minus West wind minus Far West solar

Footprint: TX_COUNTIES is the full 22-county ERCOT Far West footprint (the
load zone's own geography), not just the 4 counties with the biggest gas
plants -- that narrower set excluded Pecos and Reeves, where the Waha hub and
Waha Gas Storage physically sit. New Mexico's Eddy and Lea counties are
Permian but outside ERCOT entirely, so NM_COUNTIES / new_mexico_monthly_burn
estimate that burn separately, straight from EIA-860/923.
"""
import calendar
import csv
import functools
from collections import defaultdict
from pathlib import Path

import pandas as pd

from build_natural_gas_merit_order import MIN_HEAT_RATE, XlsxReader, as_float, weighted_rate

# These read EIA workbooks, and XlsxReader parses a whole sheet into an XML
# DOM every time it is constructed. Measured, uncached: _tx_plant_counties
# 7.0s on its SECOND call, texas_merit_order 28.8s, texas_monthly_burn
# 13.4s. The forecast calls fleet_max_bcfd -> texas_merit_order once per
# period per scenario, 189 times, which is how a single run came to take
# over an hour. The workbooks do not change while the process runs, so the
# results are memoised. Public functions hand back copies, because a cached
# mutable that a caller edits corrupts every later caller.

# The full ERCOT Far West footprint (22 counties), carried over from TODO.md /
# the removed dev_component. Includes Pecos and Reeves (Waha hub, Waha Gas
# Storage) and Winkler (Keystone storage), none of which the old 4-county
# COUNTIES constant covered.
TX_COUNTIES: frozenset[str] = frozenset(
    {
        "ANDREWS",
        "BORDEN",
        "BREWSTER",
        "CRANE",
        "CROCKETT",
        "CULBERSON",
        "DAWSON",
        "ECTOR",
        "GLASSCOCK",
        "HOWARD",
        "JEFF DAVIS",
        "LOVING",
        "MARTIN",
        "MIDLAND",
        "PECOS",
        "PRESIDIO",
        "REAGAN",
        "REEVES",
        "TERRELL",
        "UPTON",
        "WARD",
        "WINKLER",
    }
)

# New Mexico's Permian counties. Outside ERCOT entirely, so structurally
# invisible to the TX fleet above -- estimated separately below.
NM_COUNTIES: frozenset[str] = frozenset({"EDDY", "LEA"})

# EIA-923's "Elec Fuel Consumption (MMBtu)" heat content convention.
MMBTU_PER_MCF = 1.036

CC_STEAM_HEAT_RATE = 7.0

# Anchored to this file, not the working directory: a cwd-relative path made
# the footprint tests skip themselves (reason: "workbook not present") when
# pytest ran from the repo root, which reads as green. It also has to work
# when the component runs unattended from an arbitrary directory.
COMPONENT_DIR = Path(__file__).resolve().parent
EIA860_DIR = COMPONENT_DIR / "downloads/x860"
EIA860_PLANT_FILE = EIA860_DIR / "2___Plant_Y2025.xlsx"
EIA860_GENERATOR_FILE = EIA860_DIR / "3_1_Generator_Y2025.xlsx"
EIA923_FILE = COMPONENT_DIR / "downloads/x923/EIA923_Schedules_2_3_4_5_M_12_2025_Final.xlsx"

# EIA-923 "Page 1 Generation and Fuel Data" column indices for the monthly
# "Elec_MMBtu" (Quantity Consumed For Electricity, MMBtu) block, Jan..Dec.
EIA923_MONTHLY_ELEC_MMBTU_COLS = tuple(range(67, 79))


def _normalize_county(value: object) -> str:
    """Fold an EIA county string to the upper-cased, single-spaced form
    TX_COUNTIES / NM_COUNTIES are written in.

    EIA county strings are not reliably upper-cased -- the real EIA-860
    Plant sheet stores them in Title Case ("Pecos", "Jeff Davis"), not
    "PECOS" / "JEFF DAVIS" -- and the odd row can carry stray whitespace.
    """
    return str(value or "").strip().upper()


@functools.lru_cache(maxsize=1)
def _tx_plant_counties() -> dict[str, str]:
    """plant_id -> normalized county, for ERCOT (BA=ERCO) TX plants whose
    county is in TX_COUNTIES."""
    xp = XlsxReader(EIA860_PLANT_FILE)
    try:
        out: dict[str, str] = {}
        for r in list(xp.iter_sheet_rows("Plant"))[2:]:
            county = _normalize_county(r.get(8, ""))
            if r.get(6) == "TX" and r.get(12) == "ERCO" and county in TX_COUNTIES:
                out[str(r[2]).strip()] = county
        return out
    finally:
        xp.close()


@functools.lru_cache(maxsize=1)
def _nm_plant_ids() -> set[int]:
    """EIA-860 plant IDs sited in New Mexico's Eddy or Lea counties."""
    xp = XlsxReader(EIA860_PLANT_FILE)
    try:
        out: set[int] = set()
        for r in list(xp.iter_sheet_rows("Plant"))[2:]:
            county = _normalize_county(r.get(8, ""))
            if r.get(6) == "NM" and county in NM_COUNTIES:
                out.add(int(str(r[2]).strip()))
        return out
    finally:
        xp.close()


def _assert_fleet_within_zone(fleet_counties: set[str], zone_counties: frozenset[str]) -> None:
    """Guard against the dispatched fleet covering a different footprint than
    the load zone it is netted against. (The bug this replaces: a 4-county
    fleet dispatched against zone-wide, 22-county load.)

    Not every zone county need have a plant -- that direction is fine. What
    must never happen is a fleet plant from a county the zone doesn't cover.
    """
    extra = fleet_counties - zone_counties
    assert not extra, (
        "dispatched fleet includes counties outside the load zone's footprint: "
        f"{sorted(extra)} (zone footprint: {sorted(zone_counties)})"
    )


@functools.lru_cache(maxsize=1)
def _texas_merit_order_cached() -> pd.DataFrame:
    """Gas units in the Far West (ERCOT, TX_COUNTIES) footprint, with
    EIA-923-derived heat rates. One row per generator."""
    plant_counties = _tx_plant_counties()
    plants = set(plant_counties)

    # EIA-923 gas heat rates, by plant+prime mover and by plant (annual totals)
    xr = XlsxReader(EIA923_FILE)
    pm_sums = defaultdict(lambda: [0.0, 0.0])
    plant_sums = defaultdict(lambda: [0.0, 0.0])
    # idx 0 Plant Id, 13 Prime Mover, 14 Fuel Type, 94 Elec MMBtu (YTD), 95 Net Gen MWh (YTD)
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
    xg = XlsxReader(EIA860_GENERATOR_FILE)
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
                "plant_id": int(plant_id),
                "plant_name": str(r.get(3, "")).strip(),
                "generator_id": str(r.get(6, "")).strip(),
                "unit_code": str(r.get(9, "")).strip(),
                "prime_mover_code": pm,
                "energy_source_code": "NG",
                "nameplate_mw": cap,
                "heat_rate_mmbtu_per_mwh": max(hr, MIN_HEAT_RATE),
                "heat_rate_source": source,
            }
        )
    xg.close()

    columns = [
        "plant_id",
        "plant_name",
        "generator_id",
        "unit_code",
        "prime_mover_code",
        "energy_source_code",
        "nameplate_mw",
        "heat_rate_mmbtu_per_mwh",
        "heat_rate_source",
    ]
    df = pd.DataFrame(rows, columns=columns)
    df = df.sort_values(
        by=["heat_rate_mmbtu_per_mwh", "nameplate_mw", "plant_name"],
        ascending=[True, False, True],
        na_position="last",
    ).reset_index(drop=True)
    return df


@functools.lru_cache(maxsize=8)
def _monthly_burn(plant_ids: frozenset[int], year: int, label: str, name: str) -> pd.Series:
    """Natural-gas power burn for a set of EIA plant IDs, Bcf/d by month.

    EIA-923's monthly "Elec_MMBtu" columns (Quantity Consumed For
    Electricity, MMBtu -- the real column name in the extracted sheet, which
    is NOT literally "Elec Fuel Consumption (MMBtu)"; that one is the annual
    year-to-date column) give fuel-type-NG consumption by month. MMBtu ->
    Mcf at 1.036 MMBtu/Mcf, then Mcf -> Bcf (/1e6), then /days-in-month.

    Raises ValueError naming `label` and the year if no row matched, rather
    than returning a Series of zeros that would read as a real collapse.
    """
    monthly_mmbtu = [0.0] * 12
    matched_year = False

    xr = XlsxReader(EIA923_FILE)
    try:
        for r in list(xr.iter_sheet_rows("Page 1 Generation and Fuel Data"))[6:]:
            try:
                plant_id = int(str(r.get(0, "")).strip())
            except ValueError:
                continue
            if plant_id not in plant_ids:
                continue
            if str(r.get(14, "")).strip().upper() != "NG":
                continue
            row_year = as_float(r.get(96, ""))
            if row_year is None or int(row_year) != year:
                continue
            matched_year = True
            for month_idx, col in enumerate(EIA923_MONTHLY_ELEC_MMBTU_COLS):
                v = as_float(r.get(col, ""))
                if v:
                    monthly_mmbtu[month_idx] += v
    finally:
        xr.close()

    if not matched_year:
        raise ValueError(
            f"No EIA-923 {label} natural-gas data for {year} in "
            f"{EIA923_FILE}; EIA-923 workbooks are fetched per-year by "
            f"fetch_eia_bulk.py, so check that year's workbook is present."
        )

    bcfd = []
    for month, mmbtu in enumerate(monthly_mmbtu, start=1):
        mcf = mmbtu / MMBTU_PER_MCF
        bcf = mcf / 1e6
        days = calendar.monthrange(year, month)[1]
        bcfd.append(bcf / days)

    index = pd.PeriodIndex(
        [f"{year}-{month:02d}" for month in range(1, 13)], freq="M", name="month"
    )
    return pd.Series(bcfd, index=index, name=name)


def new_mexico_monthly_burn(year: int) -> pd.Series:
    """NM Permian (Eddy + Lea) natural-gas power burn, Bcf/d by month.

    New Mexico is outside ERCOT, so this is the only way its Permian power
    burn enters the model at all.
    """
    return _monthly_burn(
        frozenset(_nm_plant_ids()), year, "NM Permian (Eddy/Lea)",
        "nm_permian_gas_burn_bcfd",
    ).copy()


def texas_monthly_burn(year: int) -> pd.Series:
    """TX Far West (the 22 TX_COUNTIES) natural-gas power burn, Bcf/d by month.

    This is the **observed** burn for the same fleet `texas_merit_order()`
    describes -- the series a bottom-up load-to-burn model should be
    calibrated and validated against. It is measured, not modelled: EIA-923
    reports what these plants actually consumed.
    """
    return _monthly_burn(
        frozenset(int(plant_id) for plant_id in _tx_plant_counties()),
        year,
        "TX Far West",
        "tx_far_west_gas_burn_bcfd",
    ).copy()


def texas_merit_order() -> pd.DataFrame:
    """The Far West gas fleet, one row per generator.

    A copy of the memoised frame, so a caller that edits it cannot corrupt
    the cache every later caller reads.
    """
    return _texas_merit_order_cached().copy()


def observed_capacity_factor(year: int) -> float:
    """The TX Far West fleet's implied capacity factor in `year`.

    Observed burn (EIA-923) divided by what the fleet would burn running
    flat out at its capacity-weighted heat rate. This is the number a
    load-to-burn conversion should use instead of an assumed one.
    """
    burn_bcfd = float(texas_monthly_burn(year).mean())
    fleet = texas_merit_order()
    capacity_mw = float(fleet.nameplate_mw.sum())
    heat_rate = float((fleet.nameplate_mw * fleet.heat_rate_mmbtu_per_mwh).sum() / capacity_mw)
    flat_out_bcfd = capacity_mw * 24 * heat_rate / MMBTU_PER_MCF / 1e6
    return burn_bcfd / flat_out_bcfd


def build_merit_order(out_path: Path) -> None:
    df = texas_merit_order()
    out = df.rename(columns={"nameplate_mw": "nameplate_capacity_mw"})
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(list(out.columns))
        for row in out.itertuples(index=False):
            row = list(row)
            cap, hr = row[6], row[7]
            row[6] = f"{cap:.6f}" if pd.notna(cap) else ""
            row[7] = f"{hr:.6f}"
            w.writerow(row)
    mw = float(df["nameplate_mw"].fillna(0).sum())
    print(f"Wrote {len(df)} units, {mw:.0f} MW: {out_path}")


def hourly_series(path: Path, col: str) -> dict[tuple[str, int], float]:
    out = {}
    with path.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            hr = int(r["hour_ending"].split(":")[0])
            out[(r["date"], hr)] = float(r[col])
    return out


def build_net_hourly(out_path: Path) -> None:
    # Guard against the bug this component was built to fix: a fleet dispatched
    # against a narrower footprint than the zone-wide load/wind/solar it is
    # netted against below. far_west_mw/wind_west_mw/solar_far_west_mw are all
    # zone-wide series for the official ERCOT Far West footprint, i.e. TX_COUNTIES.
    _assert_fleet_within_zone(set(_tx_plant_counties().values()), TX_COUNTIES)

    load = hourly_series(COMPONENT_DIR / "data/ercot_permian_load_2025.csv", "far_west_mw")
    wind = hourly_series(COMPONENT_DIR / "data/ercot_wind_west_2025.csv", "wind_west_mw")
    solar = hourly_series(COMPONENT_DIR / "data/ercot_solar_far_west_2025.csv", "solar_far_west_mw")

    keys = sorted(set(load) & set(wind) & set(solar))
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "hour", "far_west_load_mw", "wind_west_mw", "solar_far_west_mw", "net_load_mw"])
        for d, hr in keys:
            net = load[(d, hr)] - wind[(d, hr)] - solar[(d, hr)]
            w.writerow([d, hr, load[(d, hr)], wind[(d, hr)], solar[(d, hr)], f"{net:.2f}"])
    print(f"Wrote {len(keys)} hours: {out_path}")


if __name__ == "__main__":
    build_merit_order(COMPONENT_DIR / "output/far_west_merit_order.csv")
    build_net_hourly(COMPONENT_DIR / "output/far_west_net_hourly.csv")
