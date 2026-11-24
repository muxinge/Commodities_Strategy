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


# NOTE: this module's former main() built a merit order from a California
# EIA-923 workbook -- leftovers from a CAISO model this component replaced.
# It and its data file are deleted. What survives is the four utilities
# build_far_west_inputs.py imports: MIN_HEAT_RATE, XlsxReader, as_float and
# weighted_rate.
