#!/usr/bin/env python3
"""Fetch ERCOT actual hourly load for the Far West and West weather zones,
at run time, for an arbitrary date range (default 2019-01-01 through today).

Credentials come from the environment -- ERCOT_USERNAME, ERCOT_PASSWORD,
ERCOT_SUBSCRIPTION_KEY -- never from source. See credentials().

ERCOT history is immutable and the API is slow/rate-limited, so fetched
years are cached under .cache/ (git-ignored): a past year is cached
forever, the current year is re-fetched once its cache is more than a day
old (see _year_frame, which gates that with contract.require_fresh).

daily_mwh() sums each local calendar day's *actual* number of hourly
readings -- 23 on the US/Central spring-forward day, 25 on the fall-back
day -- instead of assuming every day has 24.

Two legacy helpers, download_renewable() and download_weather(), remain
for manually regenerating the wind/solar/weather CSVs under data/; they are
not wired into the caching path above and are outside this module's
run-time multi-year fetch (see pricing/demand/power's Task 4 report).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import os
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests

# Make pricing/contract.py importable regardless of how this module is
# invoked (as a script, as `python -m pricing.demand.power.ercot_client`, or
# imported from tests) -- resolve the path from our own location rather than
# relying on the caller's cwd or sys.path.
_PRICING_DIR = Path(__file__).resolve().parents[2]
if str(_PRICING_DIR) not in sys.path:
    sys.path.insert(0, str(_PRICING_DIR))

from contract import StaleInputError, require_fresh  # noqa: E402

TOKEN_URL = "https://ercotb2c.b2clogin.com/ercotb2c.onmicrosoft.com/B2C_1_PUBAPI-ROPC-FLOW/oauth2/v2.0/token"
CLIENT_ID = "fec253ea-0d06-4272-a5e6-b478baeecd70"
LOAD_URL = "https://api.ercot.com/api/public-reports/np6-345-cd/act_sys_load_by_wzn"

WIND_URL = "https://api.ercot.com/api/public-reports/np4-742-cd/wpp_hrly_actual_fcast_geo"
SOLAR_URL = "https://api.ercot.com/api/public-reports/np4-745-cd/spp_hrly_actual_fcast_geo"

# Midland International Airport, used for the legacy weather download.
MIDLAND_LAT, MIDLAND_LON = 31.94, -102.20

CACHE_DIR = Path(__file__).resolve().parent / ".cache"

# Raw ERCOT load row layout: [operatingDay, hourEnding, coast, east, farWest,
# north, northC, southern, southC, west, systemTotal, DSTFlag].
_LOAD_ROW_LEN = 12

_CREDENTIAL_ENV_VARS = ("ERCOT_USERNAME", "ERCOT_PASSWORD", "ERCOT_SUBSCRIPTION_KEY")


class MissingKeyError(Exception):
    """Raised when a required ERCOT credential environment variable is unset."""


def credentials() -> tuple[str, str, str]:
    """Return (username, password, subscription_key) from the environment.

    Raises MissingKeyError naming the first missing variable, checked in
    order: ERCOT_USERNAME, ERCOT_PASSWORD, ERCOT_SUBSCRIPTION_KEY.
    """
    values: list[str] = []
    for name in _CREDENTIAL_ENV_VARS:
        value = os.environ.get(name)
        if not value:
            raise MissingKeyError(
                f"missing required environment variable: {name} "
                f"(need all of {', '.join(_CREDENTIAL_ENV_VARS)})"
            )
        values.append(value)
    return (values[0], values[1], values[2])


def _get_token(username: str, password: str) -> str:
    resp = requests.post(
        TOKEN_URL,
        data={
            "username": username,
            "password": password,
            "grant_type": "password",
            "scope": f"openid {CLIENT_ID} offline_access",
            "client_id": CLIENT_ID,
            "response_type": "id_token",
        },
    )
    resp.raise_for_status()
    return resp.json()["id_token"]


def _rows_to_frame(rows: list[list]) -> pd.DataFrame:
    """Convert raw ERCOT load API rows to a DataFrame of date, hour_ending,
    far_west_mw, west_mw, ercot_total_mw.

    Raises ValueError if a row's layout doesn't match what the API is
    documented to return -- an upstream change to the report's columns must
    fail loudly here, not silently parse into zero or misaligned rows that
    flow through as a valid-looking (but wrong) result.
    """
    out = []
    for row in rows:
        if len(row) != _LOAD_ROW_LEN:
            raise ValueError(
                "unexpected ERCOT load row layout: expected "
                f"{_LOAD_ROW_LEN} columns, got {len(row)}: {row!r}"
            )
        out.append(
            {
                "date": row[0],
                "hour_ending": row[1],
                "far_west_mw": float(row[4]),
                "west_mw": float(row[9]),
                "ercot_total_mw": float(row[10]),
            }
        )
    return pd.DataFrame(
        out, columns=["date", "hour_ending", "far_west_mw", "west_mw", "ercot_total_mw"]
    )


def _index_by_local_hour(frame: pd.DataFrame) -> pd.DataFrame:
    """Attach a naive local-wall-clock index built from `date` + `hour_ending`
    ("01:00".."24:00" maps to local hours 00:00-01:00 .. 23:00-24:00).

    No timezone localisation is applied: ERCOT already reports hour_ending
    in prevailing local time, so trusting whatever hour_ending values a
    given day actually has reproduces that day's real 23/24/25-hour length
    (the spring-forward day is simply missing an hour_ending; the fall-back
    day repeats one) without this code having to reason about DST itself.
    """
    local_time = [
        pd.Timestamp(d) + pd.Timedelta(hours=int(str(h).split(":")[0]) - 1)
        for d, h in zip(frame["date"], frame["hour_ending"])
    ]
    out = frame[["far_west_mw", "west_mw", "ercot_total_mw"]].copy()
    out.index = pd.DatetimeIndex(local_time, name="local_time")
    return out.sort_index()


def _fetch_year_from_api(year: int) -> pd.DataFrame:
    """Fetch one calendar year of ERCOT actual hourly load from the public
    API, paginated, and return it indexed by naive local timestamp with
    columns far_west_mw, west_mw, ercot_total_mw.
    """
    username, password, sub_key = credentials()
    token = _get_token(username, password)
    headers = {"Authorization": f"Bearer {token}", "Ocp-Apim-Subscription-Key": sub_key}

    start = date(year, 1, 1).isoformat()
    end = date(year, 12, 31).isoformat()
    rows: list[list] = []
    page = 1
    while True:
        resp = requests.get(
            LOAD_URL,
            headers=headers,
            params={"operatingDayFrom": start, "operatingDayTo": end, "page": page, "size": 1000},
        )
        resp.raise_for_status()
        body = resp.json()
        rows.extend(body["data"])
        total_pages = body["_meta"]["totalPages"]
        print(f"ERCOT load {year}: page {page}/{total_pages}")
        if page >= total_pages:
            break
        page += 1
        time.sleep(2)  # stay under ERCOT's rate limit

    return _index_by_local_hour(_rows_to_frame(rows))


def _cache_path(year: int) -> Path:
    return CACHE_DIR / f"ercot_load_{year}.csv"


def _year_frame(year: int, today: date | None = None) -> pd.DataFrame:
    """One calendar year of hourly load, from cache when the cache is valid,
    else freshly fetched (and cached).

    A historical year (year < today.year) is immutable, so any cache for it
    is reused regardless of age. The current year's cache is gated by
    contract.require_fresh with a 1-day freshness window: once it's more
    than a day old, this re-fetches rather than serving stale-day data.
    """
    today = today or date.today()
    path = _cache_path(year)

    if path.exists():
        use_cache = True
        if year == today.year:
            cached_on = date.fromtimestamp(path.stat().st_mtime)
            try:
                require_fresh(f"ERCOT load cache ({year})", cached_on, 1, today)
            except StaleInputError:
                use_cache = False
        if use_cache:
            return pd.read_csv(path, index_col="local_time", parse_dates=["local_time"])

    frame = _fetch_year_from_api(year)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index_label="local_time")
    return frame


def hourly_load(start: date, end: date, *, today: date | None = None) -> pd.DataFrame:
    """Hourly ERCOT actual load for [start, end], inclusive.

    Returns a DataFrame indexed by naive local timestamp (America/Chicago
    wall-clock time, no tzinfo) with columns far_west_mw, west_mw,
    ercot_total_mw. Years are fetched/cached individually by _year_frame.
    """
    today = today or date.today()
    frames = [_year_frame(year, today) for year in range(start.year, end.year + 1)]
    combined = pd.concat(frames).sort_index()
    mask = (combined.index.date >= start) & (combined.index.date <= end)
    return combined.loc[mask]


def daily_mwh(hourly: pd.Series) -> pd.Series:
    """Sum hourly MW readings (indexed by local naive timestamp, as produced
    by hourly_load) into local-calendar-day MWh totals.

    Grouping by the calendar date naturally sums however many hourly
    readings each local day actually has -- 23 on the US/Central
    spring-forward day, 25 on the fall-back day -- rather than assuming
    every day has 24.
    """
    index = pd.DatetimeIndex(hourly.index)
    return hourly.groupby(index.date).sum()


# ---------------------------------------------------------------------------
# Legacy helpers: wind/solar generation and Midland weather. Not part of the
# run-time multi-year load fetch above, and not covered by its cache; kept
# only so the wind/solar/weather CSVs under data/ can still be regenerated
# manually. See this task's report for why these weren't folded into the
# new architecture.
# ---------------------------------------------------------------------------


def download_renewable(
    url: str, gen_col: str, out_col: str, out_path: Path, start: date, end: date
) -> None:
    """Hourly actual generation for one region column (e.g. genWest, genFarWest)."""
    # These reports hold ~50 forecast postings per delivery hour, so asking for a
    # whole range is huge. Instead, per delivery day, take only the postings made in
    # the first two hours after the day ends: they carry that day's actuals.
    username, password, sub_key = credentials()
    latest: dict[tuple[str, str], tuple[str, float]] = {}
    day = start
    token, token_time = _get_token(username, password), time.time()
    while day <= end:
        if time.time() - token_time > 45 * 60:  # tokens last 1 hour
            token, token_time = _get_token(username, password), time.time()
        headers = {"Authorization": f"Bearer {token}", "Ocp-Apim-Subscription-Key": sub_key}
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
        i_post, i_date, i_hr, i_gen = (
            names.index(n) for n in ("postedDatetime", "deliveryDate", "hourEnding", gen_col)
        )
        for row in body["data"]:
            if row[i_gen] is None:
                continue
            key = (row[i_date], row[i_hr])
            if key not in latest or row[i_post] > latest[key][0]:
                latest[key] = (row[i_post], row[i_gen])
        print(f"{out_col} {day}")
        day = nxt
        time.sleep(2)  # stay under ERCOT's rate limit

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "hour_ending", out_col])
        for (d, hr), (_, v) in sorted(latest.items()):
            w.writerow([d, hr, v])
    print(f"Wrote {len(latest)} rows: {out_path}")


def download_weather(out_path: Path, start: date, end: date) -> None:
    r = requests.get(
        "https://archive-api.open-meteo.com/v1/archive",
        params={
            "latitude": MIDLAND_LAT,
            "longitude": MIDLAND_LON,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "hourly": "temperature_2m,dew_point_2m",
            "timezone": "America/Chicago",
        },
    )
    r.raise_for_status()
    h = r.json()["hourly"]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["time_local", "dbt_c", "dpt_c"])
        for t, dbt, dpt in zip(h["time"], h["temperature_2m"], h["dew_point_2m"]):
            w.writerow([t, dbt, dpt])
    print(f"Wrote {len(h['time'])} rows: {out_path}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Fetch ERCOT actual hourly load and report each series' coverage."
    )
    parser.add_argument(
        "--start", type=date.fromisoformat, default=date(2019, 1, 1),
        help="First day to fetch, YYYY-MM-DD (default 2019-01-01).",
    )
    parser.add_argument(
        "--end", type=date.fromisoformat, default=date.today(),
        help="Last day to fetch, YYYY-MM-DD (default today).",
    )
    args = parser.parse_args(argv)

    frame = hourly_load(args.start, args.end)
    for column in ("far_west_mw", "west_mw", "ercot_total_mw"):
        series = frame[column].dropna()
        if series.empty:
            print(f"{column}: no observations")
            continue
        print(
            f"{column}: first {series.index[0]} = {series.iloc[0]:.1f} MW, "
            f"last {series.index[-1]} = {series.iloc[-1]:.1f} MW, n={len(series)}"
        )


if __name__ == "__main__":
    main()
