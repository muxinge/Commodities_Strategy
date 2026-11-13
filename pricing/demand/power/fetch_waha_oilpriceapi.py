#!/usr/bin/env python3
"""Download daily Waha spot prices from OilPriceAPI to data/waha_oilpriceapi_2024_2026.csv.

Needs the API key in the OILPRICEAPI_KEY environment variable.
"""
import csv
import os
from pathlib import Path

import requests

START, END = "2024-01-01", "2026-10-26"
OUT = Path("data/waha_oilpriceapi_2024_2026.csv")


def main() -> None:
    key = os.environ.get("OILPRICEAPI_KEY")
    if not key:
        raise SystemExit("Set OILPRICEAPI_KEY first.")

    r = requests.get(
        "https://api.oilpriceapi.com/v1/prices/historical",
        headers={"Authorization": f"Token {key}"},
        params={"by_code": "NATURAL_GAS_WAHA", "start_date": START, "end_date": END},
    )
    r.raise_for_status()
    prices = r.json()["data"]["prices"]

    by_day = {}
    for p in prices:
        by_day[p["created_at"][:10]] = p["price"]

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "waha_usd_mmbtu"])
        for d in sorted(by_day):
            w.writerow([d, by_day[d]])
    days = sorted(by_day)
    print(f"Wrote {len(days)} days ({days[0]} to {days[-1]}): {OUT}")


if __name__ == "__main__":
    main()
