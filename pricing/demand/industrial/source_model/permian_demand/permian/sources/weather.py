import datetime as dt, json, urllib.request
import pandas as pd
from .. import config as C

def monthly_hdd_per_day():
    """Average daily HDD for each calendar month (index = month start)."""
    t = daily_weather()["temp_f"]
    h = (C.HDD_BASE_F - t).clip(lower=0)
    return h.resample("MS").mean()

def normals(m_hdd, months):
    """Weather-normal and spread of HDD/day by calendar month, from the last NORMAL_YEARS complete years."""
    h = m_hdd[m_hdd.index < pd.Timestamp(dt.date.today().year, 1, 1)].iloc[-12 * C.NORMAL_YEARS:]
    g = h.groupby(h.index.month)
    return g.mean(), g.std()


# ---- model weather features ------------------------------------------------------------------
WCACHE = C.DATA / "midland_daily_weather.csv"

def daily_weather(start="2008-01-01"):
    """Daily mean temperature and apparent temperature (wind chill / heat index), F, Midland. Cached and topped up."""
    old = pd.read_csv(WCACHE, index_col=0, parse_dates=True) if WCACHE.exists() else None
    end = dt.date.today() - dt.timedelta(days=3)
    s = (old.index.max().date() + dt.timedelta(days=1)).isoformat() if old is not None and len(old) else start
    if s <= end.isoformat():
        u = ("https://archive-api.open-meteo.com/v1/archive?"
             f"latitude={C.LAT}&longitude={C.LON}&start_date={s}&end_date={end}"
             "&daily=temperature_2m_mean,apparent_temperature_mean&temperature_unit=fahrenheit&timezone=America/Chicago")
        d = json.loads(urllib.request.urlopen(u, timeout=90).read())["daily"]
        new = pd.DataFrame({"temp_f": d["temperature_2m_mean"], "app_f": d["apparent_temperature_mean"]}, index=pd.to_datetime(d["time"])).dropna()
        old = new if old is None else pd.concat([old, new]).sort_index()
        WCACHE.parent.mkdir(exist_ok=True); old.to_csv(WCACHE)
    return old

_FEAT = {}
def features(tb=65.0, src="temp", lag=1.0):
    """Monthly weather features: hdd (mean daily HDD), hdd2 (mean squared HDD / 10), blended with the prior month by weight lag."""
    k = (float(tb), src, float(lag))
    if k not in _FEAT:
        d = daily_weather(); t = d["temp_f"] if src == "temp" else d["app_f"]
        h = (tb - t).clip(lower=0)
        f = pd.DataFrame({"hdd": h.resample("MS").mean(), "hdd2": (h ** 2).resample("MS").mean() / 10.0})
        # drop the trailing partial month so features only describe complete months
        last = d.index.max()
        if (last + pd.Timedelta(days=1)).day != 1: f = f.iloc[:-1]
        _FEAT[k] = lag * f + (1 - lag) * f.shift(1) if lag < 1 else f
    return _FEAT[k]
