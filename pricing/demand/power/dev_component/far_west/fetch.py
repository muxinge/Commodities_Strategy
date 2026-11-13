"""Fetch public inputs for a seven-day Far West power forecast."""
import argparse
import hashlib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.request import urlopen
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

ERCOT = "https://www.ercot.com/gridinfo/load/load_hist"
EIA = "https://www.eia.gov/outlooks/steo/xls/"
CITIES = {"midland_odessa": (31.94, -102.20), "pecos": (31.42, -103.49)}
TZ = ZoneInfo("America/Chicago")


def collect(folder):
    folder.mkdir(parents=True, exist_ok=False)
    today = datetime.now(TZ).date()
    records = {}
    def save(name, url):
        with urlopen(url, timeout=120) as response:
            data = response.read()
        if name.endswith((".xlsx", ".zip")) and not data.startswith(b"PK"):
            raise ValueError(f"Source returned an invalid workbook/archive: {url}")
        (folder / name).write_bytes(data)
        records[name] = {"url": url, "sha256": hashlib.sha256(data).hexdigest(),
                         "retrieved_at": datetime.now(TZ).isoformat()}
        return data
    page = save("ercot_index.html", ERCOT).decode()
    for year in range(2022, today.year + 1):
        match = re.search(r'href="(https://www.ercot.com/[^"]*/Native_Load_' + str(year) + r'.zip)"', page, re.I)
        if not match:
            raise ValueError(f"Missing ERCOT load archive for {year}")
        save(f"load_{year}.zip", match[1])
    save("oil.xlsx", EIA + "Fig45.xlsx")
    save("gas.xlsx", EIA + "Fig44.xlsx")
    # Fixed calibration vintages. 2025 final EIA-923 covers generation and fuel consumption.
    save("fuel.zip", "https://www.eia.gov/electricity/data/eia923/archive/xls/f923_2025.zip")
    save("plants.zip", "https://www.eia.gov/electricity/data/eia860/xls/eia8602025.zip")
    save("fuel_2024.zip", "https://www.eia.gov/electricity/data/eia923/archive/xls/f923_2024.zip")
    save("plants_2024.zip", "https://www.eia.gov/electricity/data/eia860/archive/xls/eia8602024.zip")
    start = today + timedelta(days=1)
    for city, (lat, lon) in CITIES.items():
        for kind, host, first, last in [
            ("history", "archive-api.open-meteo.com/v1/archive", "2022-01-01", today - timedelta(days=7)),
            ("forecast", "api.open-meteo.com/v1/forecast", start, start + timedelta(days=6))]:
            params = dict(latitude=lat, longitude=lon, daily="temperature_2m_mean",
                          timezone="America/Chicago", start_date=first, end_date=last,
                          models="era5" if kind == "history" else "best_match")
            save(f"{kind}_{city}.json", "https://" + host + "?" + urlencode(params))
    if datetime.now(TZ).date() != today:
        raise ValueError("Collection crossed Chicago midnight; collect a fresh snapshot")
    (folder / "manifest.json").write_text(json.dumps({"issued_at":datetime.now(TZ).isoformat(),
        "start":str(start), "sources":records}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    collect(parser.parse_args().snapshot)
