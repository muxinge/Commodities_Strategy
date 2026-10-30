#!/usr/bin/env python3
import csv
import re
from collections import defaultdict
from pathlib import Path
from zipfile import ZipFile
import xml.etree.ElementTree as ET

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"m": NS_MAIN, "r": NS_REL}
MIN_HEAT_RATE = 5.5


def col_idx(ref: str) -> int:
    col = re.match(r"[A-Z]+", ref).group(0)
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def as_float(value: str) -> float | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s or s == ".":
        return None
    try:
        return float(s)
    except ValueError:
        return None


class XlsxReader:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.z = ZipFile(path)
        self.shared_strings = self._load_shared_strings()
        self.sheet_targets = self._load_sheet_targets()

    def close(self) -> None:
        self.z.close()

    def _load_shared_strings(self) -> list[str]:
        if "xl/sharedStrings.xml" not in self.z.namelist():
            return []
        root = ET.fromstring(self.z.read("xl/sharedStrings.xml"))
        out = []
        for si in root.findall("m:si", NS):
            out.append("".join((t.text or "") for t in si.findall(".//m:t", NS)))
        return out

    def _load_sheet_targets(self) -> dict[str, str]:
        wb = ET.fromstring(self.z.read("xl/workbook.xml"))
        rels = ET.fromstring(self.z.read("xl/_rels/workbook.xml.rels"))
        rel_map = {r.attrib["Id"]: r.attrib["Target"] for r in rels}

        targets = {}
        for s in wb.findall("m:sheets/m:sheet", NS):
            name = s.attrib["name"]
            rid = s.attrib[f"{{{NS_REL}}}id"]
            targets[name] = "xl/" + rel_map[rid]
        return targets

    def iter_sheet_rows(self, sheet_name: str):
        root = ET.fromstring(self.z.read(self.sheet_targets[sheet_name]))
        for r in root.findall("m:sheetData/m:row", NS):
            row = {}
            for c in r.findall("m:c", NS):
                idx = col_idx(c.attrib["r"])
                t = c.attrib.get("t")
                v = c.find("m:v", NS)
                if v is None:
                    value = ""
                elif t == "s":
                    value = self.shared_strings[int(v.text)] if v.text else ""
                else:
                    value = v.text or ""
                row[idx] = value
            yield row


def weighted_rate(sum_mmbtu: float, sum_mwh: float) -> float | None:
    if sum_mwh <= 0 or sum_mmbtu <= 0:
        return None
    return max(sum_mmbtu / sum_mwh, MIN_HEAT_RATE)


def main() -> None:
    workbook = Path("data/2026_CA_GENERATOR_HEAT_RATE_EIA_923_860.xlsx")
    out_923 = Path("output/eia923_ng_unit_heat_rates.csv")
    out_merit = Path("output/natural_gas_merit_order.csv")
    out_923.parent.mkdir(parents=True, exist_ok=True)

    xr = XlsxReader(workbook)
    try:
        # EIA-923 indices
        # 0 Plant Id, 2 Nuclear Unit Id, 3 Plant Name, 13 Prime Mover,
        # 14 Reported Fuel Type Code, 94 Elec Fuel Consumption MMBtu, 95 Net Generation MWh
        gas_unit_sums = defaultdict(lambda: [0.0, 0.0])
        gas_pm_sums = defaultdict(lambda: [0.0, 0.0])
        gas_plant_sums = defaultdict(lambda: [0.0, 0.0])

        rows_923 = list(xr.iter_sheet_rows("EIA-923"))
        # Header is row 6 (1-based), data starts at row 7.
        for r in rows_923[6:]:
            plant_id = str(r.get(0, "")).strip()
            plant_name = str(r.get(3, "")).strip()
            nuclear_unit = str(r.get(2, "")).strip()
            prime_mover = str(r.get(13, "")).strip()
            fuel = str(r.get(14, "")).strip().upper()

            if fuel != "NG":
                continue

            elec_mmbtu = as_float(r.get(94, ""))
            netgen_mwh = as_float(r.get(95, ""))
            if elec_mmbtu is None or netgen_mwh is None or elec_mmbtu <= 0 or netgen_mwh <= 0:
                continue

            unit_id = nuclear_unit if nuclear_unit and nuclear_unit != "." else f"PM:{prime_mover or 'UNK'}"
            unit_key = (plant_id, unit_id, prime_mover, plant_name)
            gas_unit_sums[unit_key][0] += elec_mmbtu
            gas_unit_sums[unit_key][1] += netgen_mwh

            pm_key = (plant_id, prime_mover)
            gas_pm_sums[pm_key][0] += elec_mmbtu
            gas_pm_sums[pm_key][1] += netgen_mwh

            gas_plant_sums[plant_id][0] += elec_mmbtu
            gas_plant_sums[plant_id][1] += netgen_mwh

        with out_923.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(
                [
                    "plant_id",
                    "plant_name",
                    "unit_identifier",
                    "prime_mover",
                    "ng_elec_mmbtu",
                    "ng_net_generation_mwh",
                    "estimated_heat_rate_mmbtu_per_mwh",
                ]
            )
            for (plant_id, unit_id, prime_mover, plant_name), (sum_mmbtu, sum_mwh) in sorted(gas_unit_sums.items()):
                hr = weighted_rate(sum_mmbtu, sum_mwh)
                if hr is None:
                    continue
                w.writerow(
                    [
                        plant_id,
                        plant_name,
                        unit_id,
                        prime_mover,
                        f"{sum_mmbtu:.6f}",
                        f"{sum_mwh:.6f}",
                        f"{hr:.6f}",
                    ]
                )

        pm_rate = {}
        for k, (sum_mmbtu, sum_mwh) in gas_pm_sums.items():
            hr = weighted_rate(sum_mmbtu, sum_mwh)
            if hr is not None:
                pm_rate[k] = hr

        plant_rate = {}
        for k, (sum_mmbtu, sum_mwh) in gas_plant_sums.items():
            hr = weighted_rate(sum_mmbtu, sum_mwh)
            if hr is not None:
                plant_rate[k] = hr

        # EIA-860 indices
        # 2 Plant ID, 3 Plant Name, 10 Generator ID, 11 Unit Code,
        # 12 Nameplate Capacity (MW), 16 Energy Source Code, 17 Prime Mover Code
        excluded_energy = {"SUN", "WAT", "WATER", "WND", "WIND"}
        rows_860 = list(xr.iter_sheet_rows("EIA-860"))

        merit_rows = []
        for r in rows_860[1:]:
            energy = str(r.get(16, "")).strip().upper()
            if energy in excluded_energy:
                continue

            plant_id = str(r.get(2, "")).strip()
            plant_name = str(r.get(3, "")).strip()
            generator_id = str(r.get(10, "")).strip()
            unit_code = str(r.get(11, "")).strip()
            prime_mover = str(r.get(17, "")).strip()
            nameplate = as_float(r.get(12, ""))

            rate = None
            source = "default_7"

            if (plant_id, prime_mover) in pm_rate:
                rate = pm_rate[(plant_id, prime_mover)]
                source = "eia923_ng_plant_prime_mover"
            elif plant_id in plant_rate:
                rate = plant_rate[plant_id]
                source = "eia923_ng_plant"
            else:
                rate = 7.0

            merit_rows.append(
                {
                    "plant_id": plant_id,
                    "plant_name": plant_name,
                    "generator_id": generator_id,
                    "unit_code": unit_code,
                    "prime_mover_code": prime_mover,
                    "energy_source_code": energy,
                    "nameplate_capacity_mw": nameplate if nameplate is not None else "",
                    "heat_rate_mmbtu_per_mwh": rate,
                    "heat_rate_source": source,
                }
            )

        merit_rows.sort(key=lambda x: (float(x["heat_rate_mmbtu_per_mwh"]), -float(x["nameplate_capacity_mw"] or 0), x["plant_name"], x["generator_id"]))

        with out_merit.open("w", newline="", encoding="utf-8") as f:
            cols = [
                "plant_id",
                "plant_name",
                "generator_id",
                "unit_code",
                "prime_mover_code",
                "energy_source_code",
                "nameplate_capacity_mw",
                "heat_rate_mmbtu_per_mwh",
                "heat_rate_source",
            ]
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for row in merit_rows:
                row = dict(row)
                if isinstance(row["nameplate_capacity_mw"], float):
                    row["nameplate_capacity_mw"] = f"{row['nameplate_capacity_mw']:.6f}"
                row["heat_rate_mmbtu_per_mwh"] = f"{float(row['heat_rate_mmbtu_per_mwh']):.6f}"
                w.writerow(row)

        print(f"Wrote: {out_923}")
        print(f"Wrote: {out_merit}")
        print(f"NG unit estimates: {len(gas_unit_sums)}")
        print(f"Merit-order units: {len(merit_rows)}")
    finally:
        xr.close()


if __name__ == "__main__":
    main()
