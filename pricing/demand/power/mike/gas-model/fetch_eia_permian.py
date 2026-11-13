#!/usr/bin/env python3
"""Download monthly Permian series from EIA STEO to data/eia_permian_steo.csv.

Needs the API key in the EIA_KEY environment variable.
STEO rows include history and EIA's forecast months.
"""
import csv
import os
from pathlib import Path

import requests

SERIES = {
    "NGMPPM": "marketed_gas_bcfd",
    "SNGPRPM": "shale_gas_bcfd",
    "COPRPM": "crude_mbd",
    "RIGSPM": "rigs",
}
OUT = Path("data/eia_permian_steo.csv")


def main() -> None:
    key = os.environ.get("EIA_KEY")
    if not key:
        raise SystemExit("Set EIA_KEY first.")

    rows = []
    for sid, label in SERIES.items():
        r = requests.get(
            "https://api.eia.gov/v2/steo/data/",
            params={
                "api_key": key,
                "frequency": "monthly",
                "data[0]": "value",
                "facets[seriesId][]": sid,
                "start": "2023-01",
                "sort[0][column]": "period",
                "sort[0][direction]": "asc",
                "length": 5000,
            },
        )
        r.raise_for_status()
        for d in r.json()["response"]["data"]:
            rows.append((d["period"], label, d["value"], d.get("unit", "")))
        print(f"{sid}: {sum(1 for x in rows if x[1] == label)} months")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["period", "series", "value", "unit"])
        w.writerows(rows)
    print(f"Wrote {len(rows)} rows: {OUT}")


if __name__ == "__main__":
    main()
