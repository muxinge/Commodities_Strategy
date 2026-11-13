#!/usr/bin/env python3
"""Download Permian-area inputs to data/:
  - ERCOT actual load by weather zone (Far West + West)  -> data/ercot_permian_load_2025.csv
  - Midland, TX hourly temperature + dew point (Open-Meteo) -> data/midland_weather_2025.csv
"""
import csv
import datetime as dt
import time
from pathlib import Path

import requests

USERNAME = "mkolupaev7@gmail.com"
PASSWORD = "TradersatSMU!"
SUB_KEY = "21c00205a3ad487d9176986c46f916e7"

TOKEN_URL = "https://ercotb2c.b2clogin.com/ercotb2c.onmicrosoft.com/B2C_1_PUBAPI-ROPC-FLOW/oauth2/v2.0/token"
CLIENT_ID = "fec253ea-0d06-4272-a5e6-b478baeecd70"
LOAD_URL = "https://api.ercot.com/api/public-reports/np6-345-cd/act_sys_load_by_wzn"

START = "2025-01-01"
END = "2025-12-31"
# Midland International Airport
LAT, LON = 31.94, -102.20


def get_token() -> str:
    resp = requests.post(
        TOKEN_URL,
        data={
            "username": USERNAME,
            "password": PASSWORD,
            "grant_type": "password",
            "scope": f"openid {CLIENT_ID} offline_access",
            "client_id": CLIENT_ID,
            "response_type": "id_token",
        },
    )
    resp.raise_for_status()
    return resp.json()["id_token"]


def download_load(out_path: Path) -> None:
    headers = {
        "Authorization": f"Bearer {get_token()}",
        "Ocp-Apim-Subscription-Key": SUB_KEY,
    }
    # data rows: [operatingDay, hourEnding, coast, east, farWest, north, northC,
    #             southern, southC, west, systemTotal, DSTFlag]
    rows = []
    page = 1
    while True:
        r = requests.get(
            LOAD_URL,
            headers=headers,
            params={"operatingDayFrom": START, "operatingDayTo": END, "page": page, "size": 1000},
        )
        r.raise_for_status()
        body = r.json()
        rows.extend(body["data"])
        total_pages = body["_meta"]["totalPages"]
        print(f"load page {page}/{total_pages}")
        if page >= total_pages:
            break
        page += 1
        time.sleep(2)  # stay under ERCOT's rate limit

    rows.sort(key=lambda x: (x[0], x[1]))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "hour_ending", "far_west_mw", "west_mw", "ercot_total_mw"])
        for row in rows:
            w.writerow([row[0], row[1], row[4], row[9], row[10]])
    print(f"Wrote {len(rows)} rows: {out_path}")


def download_renewable(url: str, gen_col: str, out_col: str, out_path: Path) -> None:
    """Hourly actual generation for one region column (e.g. genWest, genFarWest)."""
    # These reports hold ~50 forecast postings per delivery hour, so asking for a
    # whole year is huge. Instead, per delivery day, take only the postings made in
    # the first two hours after the day ends: they carry that day's actuals.
    latest = {}  # (date, hour_ending) -> (posted, value); keep newest posting
    day = dt.date.fromisoformat(START)
    last = dt.date.fromisoformat(END)
    token, token_time = get_token(), time.time()
    while day <= last:
        if time.time() - token_time > 45 * 60:  # tokens last 1 hour
            token, token_time = get_token(), time.time()
        headers = {"Authorization": f"Bearer {token}", "Ocp-Apim-Subscription-Key": SUB_KEY}
        nxt = day + dt.timedelta(days=1)
        params = {
            "deliveryDateFrom": day.isoformat(),
            "deliveryDateTo": day.isoformat(),
            "postedDatetimeFrom": f"{nxt.isoformat()}T00:00:00",
            "postedDatetimeTo": f"{nxt.isoformat()}T01:59:59",
            "size": 1000,
        }
        for attempt in range(5):
            r = requests.get(url, headers=headers, params=params)
            if r.ok:
                break
            time.sleep(5 * (attempt + 1))  # rate limit / timeout: back off and retry
        r.raise_for_status()
        body = r.json()
        names = [f["name"] for f in body["fields"]]
        i_post, i_date, i_hr, i_gen = (names.index(n) for n in ("postedDatetime", "deliveryDate", "hourEnding", gen_col))
        for row in body["data"]:
            if row[i_gen] is None:
                continue
            key = (row[i_date], row[i_hr])
            if key not in latest or row[i_post] > latest[key][0]:
                latest[key] = (row[i_post], row[i_gen])
        print(f"{out_col} {day}")
        day = nxt
        time.sleep(2)  # stay under ERCOT's rate limit

    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "hour_ending", out_col])
        for (d, hr), (_, v) in sorted(latest.items()):
            w.writerow([d, hr, v])
    print(f"Wrote {len(latest)} rows: {out_path}")


def download_weather(out_path: Path) -> None:
    r = requests.get(
        "https://archive-api.open-meteo.com/v1/archive",
        params={
            "latitude": LAT,
            "longitude": LON,
            "start_date": START,
            "end_date": END,
            "hourly": "temperature_2m,dew_point_2m",
            "timezone": "America/Chicago",
        },
    )
    r.raise_for_status()
    h = r.json()["hourly"]
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["time_local", "dbt_c", "dpt_c"])
        for t, dbt, dpt in zip(h["time"], h["temperature_2m"], h["dew_point_2m"]):
            w.writerow([t, dbt, dpt])
    print(f"Wrote {len(h['time'])} rows: {out_path}")


if __name__ == "__main__":
    # load and weather are already in data/; delete those files to re-download
    if not Path("data/ercot_permian_load_2025.csv").exists():
        download_load(Path("data/ercot_permian_load_2025.csv"))
    if not Path("data/midland_weather_2025.csv").exists():
        download_weather(Path("data/midland_weather_2025.csv"))
    download_renewable(
        "https://api.ercot.com/api/public-reports/np4-742-cd/wpp_hrly_actual_fcast_geo",
        "genWest", "wind_west_mw", Path("data/ercot_wind_west_2025.csv"),
    )
    download_renewable(
        "https://api.ercot.com/api/public-reports/np4-745-cd/spp_hrly_actual_fcast_geo",
        "genFarWest", "solar_far_west_mw", Path("data/ercot_solar_far_west_2025.csv"),
    )
