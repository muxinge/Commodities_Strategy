"""Weather-driven hourly ERCOT demand model.

Data (all cached under data/demand/):
  * ERCOT actual system load by weather zone (Public API NP6-345-CD)
  * Open-Meteo hourly weather for eight Texas load centres: reanalysis for
    training, archived day-ahead model runs for realistic out-of-sample tests,
    and the live forecast for tomorrow
  * US federal holidays

Features are limited to what is known when a day-ahead forecast is issued:
weather for the target hour, smoothed past weather (thermal inertia), calendar
effects, and load lagged by at least 36 hours. The target is load divided by the
trailing 7-day mean load, so the system's multi-year growth does not have to be
extrapolated by the trees.

    python ercot_demand.py fetch      # download/refresh data (needs ERCOT_API_* env vars)
    python ercot_demand.py backtest   # train to --train-end, score the rest vs baselines
    python ercot_demand.py forecast   # next Chicago day with the live weather forecast
"""
import argparse
import json
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar
from sklearn.ensemble import HistGradientBoostingRegressor

from ercot_data import _day_starts, _report_keys

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "data" / "demand"
TZ = "America/Chicago"
START = "2021-01-01"
# name: (lat, lon, approximate share of ERCOT load used for the blended index)
CITIES = {
    "houston": (29.76, -95.37, .27), "dallas": (32.78, -96.80, .25),
    "san_antonio": (29.42, -98.49, .10), "austin": (30.27, -97.74, .10),
    "corpus": (27.80, -97.40, .04), "midland": (32.00, -102.08, .08),
    "tyler": (32.35, -95.30, .04), "abilene": (32.45, -99.73, .04),
}
WEATHER_VARS = ["temperature_2m", "dew_point_2m", "wind_speed_10m", "cloud_cover", "shortwave_radiation"]
LAG_HOURS = 36           # most recent load assumed known at issue time
REF_HOURS = 168


# ---------------------------------------------------------------- data
def fetch_load(api, start=START, end=None):
    """Hourly ERCOT actual system load (MW), indexed by physical UTC hour start."""
    end = end or str(pd.Timestamp.now(TZ).date())
    raw = api.get("np6-345-cd/act_sys_load_by_wzn", operatingDayFrom=start, operatingDayTo=end)
    raw["day"] = pd.to_datetime(raw["operatingDay"])
    lookup = {}
    for day in raw["day"].unique():
        day = pd.Timestamp(day)
        lookup.update({(day, *k): t.tz_convert("UTC")
                       for k, t in zip(_report_keys(day, 60), _day_starts(day, 60))})
    minutes = raw["hourEnding"].str.split(":").str[0].astype(int) * 60
    keys = list(zip(raw["day"], minutes, raw["DSTFlag"].astype(bool)))
    index = [lookup.get(k) for k in keys]
    if any(i is None for i in index):
        raise ValueError("Actual-load row outside the expected calendar")
    series = pd.Series(raw["total"].to_numpy(float), index=pd.DatetimeIndex(index), name="load_mw")
    if series.index.has_duplicates:
        raise ValueError("Duplicate actual-load hours")
    return series.sort_index()


def _get_json(url, tries=6):
    for attempt in range(tries):
        try:
            return json.loads(urlopen(url, timeout=90).read())
        except HTTPError as error:
            if error.code != 429 or attempt == tries - 1:
                raise
            time.sleep(20 * (attempt + 1))   # Open-Meteo free tier limits per minute/hour


def _openmeteo(url, city, start=None, end=None, **extra):
    lat, lon, _ = CITIES[city]
    params = {"latitude": lat, "longitude": lon, "hourly": ",".join(WEATHER_VARS), "timezone": "UTC",
              "wind_speed_unit": "ms", "temperature_unit": "celsius", **extra}
    if start:
        params.update(start_date=start, end_date=end)
    body = _get_json(f"{url}?{urlencode(params)}")
    frame = pd.DataFrame(body["hourly"])
    frame.index = pd.DatetimeIndex(pd.to_datetime(frame.pop("time")), name="timestamp_utc").tz_localize("UTC")
    return frame.add_prefix(f"{city}__")


def fetch_weather(kind, start=None, end=None):
    """kind: archive (reanalysis), dayahead (archived model runs) or live (forecast)."""
    urls = {"archive": "https://archive-api.open-meteo.com/v1/archive",
            "dayahead": "https://historical-forecast-api.open-meteo.com/v1/forecast",
            "live": "https://api.open-meteo.com/v1/forecast"}
    extra = {"past_days": 14, "forecast_days": 3} if kind == "live" else {}
    parts = []
    for city in CITIES:
        parts.append(_openmeteo(urls[kind], city, None if kind == "live" else start,
                                None if kind == "live" else end, **extra))
        time.sleep(2)
    return pd.concat(parts, axis=1)


def fetch_all(api, refresh=False):
    CACHE.mkdir(parents=True, exist_ok=True)
    today = pd.Timestamp.now(TZ).normalize()
    load = fetch_load(api)
    load.to_csv(CACHE / "load.csv")
    archive_end = str((today - pd.Timedelta(days=4)).date())
    for name, kind, start, end in [("weather_archive.csv", "archive", START, archive_end),
                                   ("weather_dayahead.csv", "dayahead", "2025-01-01", str((today - pd.Timedelta(days=1)).date()))]:
        if refresh or not (CACHE / name).exists():
            fetch_weather(kind, start, end).to_csv(CACHE / name)
    return load


def fetch_ercot_dayahead(api, start, end):
    """ERCOT's own load forecast for each delivery day as posted ~11:00 the day before."""
    rows = []
    for day in pd.date_range(start, end, freq="D"):
        prior = day - pd.Timedelta(days=1)
        frame = api.get("np3-565-cd/lf_by_model_weather_zone", inUseFlag="true",
                        deliveryDateFrom=str(day.date()), deliveryDateTo=str(day.date()),
                        postedDatetimeFrom=f"{prior.date()}T10:00:00", postedDatetimeTo=f"{prior.date()}T11:59:59")
        if frame.empty:
            continue
        frame = frame[frame.postedDatetime == frame.postedDatetime.max()]
        rows.append(frame)
        time.sleep(1.5)
    raw = pd.concat(rows)
    series = {}
    for day, group in raw.groupby("deliveryDate"):
        day = pd.Timestamp(day)
        lookup = {(m, r): t.tz_convert("UTC") for (m, r), t in zip(_report_keys(day, 60), _day_starts(day, 60))}
        for _, r in group.iterrows():
            key = (int(str(r.hourEnding).split(":")[0]) * 60, bool(r.DSTFlag))
            if key in lookup:
                series[lookup[key]] = r.systemTotal
    return pd.Series(series, name="ercot_dayahead_mw").sort_index()


def read_cache(name):
    frame = pd.read_csv(CACHE / name, index_col=0)
    frame.index = pd.DatetimeIndex(pd.to_datetime(frame.index, utc=True), name="timestamp_utc")
    return frame


# ---------------------------------------------------------------- features
def _holidays(index):
    local = index.tz_convert(TZ).tz_localize(None).normalize()
    days = pd.DatetimeIndex(sorted(set(local)))
    cal = USFederalHolidayCalendar().holidays(days.min() - pd.Timedelta(days=3), days.max() + pd.Timedelta(days=3))
    holiday = local.isin(cal)
    near = local.isin(cal + pd.Timedelta(days=1)) | local.isin(cal - pd.Timedelta(days=1))
    return holiday.astype(int), near.astype(int)


def weather_features(weather):
    """Per-city and blended weather, plus smoothed history (hourly UTC index)."""
    out = pd.DataFrame(index=weather.index)
    share = {c: v[2] for c, v in CITIES.items()}
    total = sum(share.values())
    for var, name in [("temperature_2m", "temp"), ("dew_point_2m", "dew"), ("cloud_cover", "cloud"),
                      ("shortwave_radiation", "rad"), ("wind_speed_10m", "wind")]:
        out[name] = sum(weather[f"{c}__{var}"] * share[c] for c in CITIES) / total
    for c in CITIES:
        out[f"t_{c}"] = weather[f"{c}__temperature_2m"]
    # Heat index proxy: humid heat raises cooling load beyond dry-bulb alone.
    out["cdd"] = (out.temp - 18.3).clip(lower=0)
    out["hdd"] = (18.3 - out.temp).clip(lower=0)
    out["hot_humid"] = out.cdd * out.dew.clip(lower=0)
    for hours in (3, 24, 72):
        out[f"temp_mean_{hours}h"] = out.temp.rolling(hours, min_periods=1).mean()
    out["temp_max_24h"] = out.temp.rolling(24, min_periods=1).max()
    out["temp_change_24h"] = out.temp - out.temp.shift(24)
    out["cdd_72h"] = out.cdd.rolling(72, min_periods=1).mean()
    out["hdd_72h"] = out.hdd.rolling(72, min_periods=1).mean()
    return out


def build_features(load, weather):
    """Rows for every hour in `weather`; `load` supplies lagged level (may be shorter)."""
    X = weather_features(weather)
    local = X.index.tz_convert(TZ)
    hour = local.hour + local.minute / 60
    X["hour"] = local.hour
    X["dow"] = local.dayofweek
    X["is_weekend"] = (local.dayofweek >= 5).astype(int)
    X["doy_sin"] = np.sin(2 * np.pi * local.dayofyear / 365.25)
    X["doy_cos"] = np.cos(2 * np.pi * local.dayofyear / 365.25)
    X["hour_sin"] = np.sin(2 * np.pi * hour / 24)
    X["hour_cos"] = np.cos(2 * np.pi * hour / 24)
    X["holiday"], X["holiday_adjacent"] = _holidays(X.index)
    X["daylight_saving"] = [int(t.dst().total_seconds() > 0) for t in local]
    # Load known at issue time. Shifts are on the hourly UTC grid (gaps stay NaN).
    grid = load.reindex(pd.date_range(load.index.min(), X.index.max(), freq="h", tz="UTC"))
    ref = grid.rolling(REF_HOURS, min_periods=REF_HOURS // 2).mean().shift(LAG_HOURS)
    X["ref_load"] = ref.reindex(X.index)
    X["lag_168h_ratio"] = (grid.shift(168) / ref).reindex(X.index)
    X["lag_48h_ratio"] = (grid.shift(48) / ref).reindex(X.index)
    return X


FEATURES_DROP = {"ref_load"}


def fit(load, weather, train_end=None, seed=0):
    X = build_features(load, weather)
    y = load.reindex(X.index)
    mask = y.notna() & X.ref_load.notna()
    if train_end:
        mask &= X.index < pd.Timestamp(train_end, tz=TZ).tz_convert("UTC")
    cols = [c for c in X.columns if c not in FEATURES_DROP]
    target = (y / X.ref_load)[mask]
    # Weight recent years more: the load shape (data centres, rooftop solar) drifts.
    age_days = (X.index[mask].max() - X.index[mask]).days
    weights = 0.5 ** (np.asarray(age_days) / 730)
    model = HistGradientBoostingRegressor(
        loss="squared_error", max_iter=600, learning_rate=0.05, max_leaf_nodes=24,
        min_samples_leaf=40, l2_regularization=1.0, early_stopping=False, random_state=seed)
    model.fit(X.loc[mask, cols], target, sample_weight=weights)
    return model, cols


def predict(model, cols, load, weather, index):
    X = build_features(load, weather).reindex(index)
    if X.ref_load.isna().any():
        raise ValueError("Missing recent load needed for the reference level")
    return pd.Series(model.predict(X[cols]) * X.ref_load, index=index, name="demand_forecast_mw")


# ---------------------------------------------------------------- evaluation
def metrics(actual, forecast):
    err = forecast - actual
    daily_a, daily_f = actual.resample("D").sum(), forecast.resample("D").sum()
    peak_a = actual.groupby(actual.index.tz_convert(TZ).date).max()
    peak_f = forecast.groupby(forecast.index.tz_convert(TZ).date).max()
    return {"hours": int(len(err)), "mae_mw": float(err.abs().mean()),
            "mape_pct": float((err.abs() / actual).mean() * 100),
            "bias_mw": float(err.mean()), "rmse_mw": float(np.sqrt((err ** 2).mean())),
            "daily_energy_mape_pct": float(((daily_f - daily_a).abs() / daily_a).mean() * 100),
            "daily_peak_mape_pct": float(((peak_f - peak_a).abs() / peak_a).mean() * 100)}


def backtest(train_end, out_dir):
    load = read_cache("load.csv")["load_mw"]
    archive = read_cache("weather_archive.csv")
    dayahead = read_cache("weather_dayahead.csv")
    model, cols = fit(load, archive, train_end)
    test_start = pd.Timestamp(train_end, tz=TZ).tz_convert("UTC")
    idx = load.index[(load.index >= test_start) & load.index.isin(archive.index)]
    idx_da = idx[idx.isin(dayahead.index)]
    # Day-ahead weather rows are spliced over reanalysis so smoothed history exists.
    spliced = archive.copy()
    spliced.loc[dayahead.index.intersection(spliced.index), dayahead.columns] = dayahead.loc[dayahead.index.intersection(spliced.index)]
    results = {}
    results["model_reanalysis_weather"] = metrics(load[idx], predict(model, cols, load, archive, idx))
    results["model_dayahead_weather"] = metrics(load[idx_da], predict(model, cols, load, spliced, idx_da))
    for name, lag in [("baseline_same_hour_last_week", 168), ("baseline_same_hour_2_days_ago", 48)]:
        base = load.shift(lag, freq="h").reindex(idx_da)
        ok = base.notna()
        results[name] = metrics(load[idx_da][ok], base[ok])
    ercot_path = CACHE / "ercot_dayahead.csv"
    if ercot_path.exists():
        ercot = read_cache("ercot_dayahead.csv")["ercot_dayahead_mw"]
        common = idx_da[idx_da.isin(ercot.index)]
        model_pred = predict(model, cols, load, spliced, common)
        results["same_hours_ercot_published_dayahead"] = metrics(load[common], ercot[common])
        results["same_hours_our_model"] = metrics(load[common], model_pred)
    out_dir.mkdir(parents=True, exist_ok=True)
    comparison = pd.DataFrame({"actual_mw": load[idx_da],
                               "model_mw": predict(model, cols, load, spliced, idx_da)})
    comparison.to_csv(out_dir / "backtest_hourly.csv")
    (out_dir / "backtest_metrics.json").write_text(json.dumps(
        {"train_end": train_end, "test_hours": len(idx_da), **results}, indent=2))
    return results


def forecast_next_day(out_dir=None):
    load = read_cache("load.csv")["load_mw"]
    archive = read_cache("weather_archive.csv")
    live = fetch_weather("live")
    weather = pd.concat([archive.loc[archive.index < live.index.min()], live])
    target = pd.Timestamp.now(TZ).normalize().tz_localize(None) + pd.Timedelta(days=1)
    index = _day_starts(target, 60).tz_convert("UTC")
    model, cols = fit(load, archive)
    series = predict(model, cols, load, weather, index)
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
        series.to_csv(out_dir / "demand_forecast.csv")
    return series


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["fetch", "fetch-benchmark", "backtest", "forecast"])
    p.add_argument("--benchmark-days", type=int, default=120)
    p.add_argument("--train-end", default="2025-07-01")
    p.add_argument("--output-dir", type=Path, default=ROOT / "results_demand")
    args = p.parse_args()
    if args.command == "fetch":
        from ercot_api import ErcotApi
        load = fetch_all(ErcotApi())
        print(f"Cached {len(load):,} load hours through {load.index.max()}")
    elif args.command == "fetch-benchmark":
        from ercot_api import ErcotApi
        end = pd.Timestamp.now(TZ).normalize() - pd.Timedelta(days=1)
        series = fetch_ercot_dayahead(ErcotApi(), end - pd.Timedelta(days=args.benchmark_days), end)
        series.to_csv(CACHE / "ercot_dayahead.csv")
        print(f"Cached {len(series):,} ERCOT day-ahead forecast hours")
    elif args.command == "backtest":
        print(json.dumps(backtest(args.train_end, args.output_dir), indent=2))
    else:
        print(forecast_next_day(args.output_dir).round(0).to_string())


if __name__ == "__main__":
    main()
