# Power burn: runbook

This replaces a stale RUNBOOK that documented a California/CAISO model
(`NP15_DEMAND`, `CA_SACRAMENTO` weather, a hardcoded `/Users/neelsomani/Desktop/gas_model`
path) which has nothing to do with this component. What is actually here is
an ERCOT Far West (Permian) power-burn demand forecast. See README.md for
the model itself, its data sources, and the measured scorecard; this file
is just how to run it.

## Prerequisites

- `/opt/anaconda3/bin/python3` (this environment's Python; `pandas`,
  `numpy`, `requests`, `openpyxl` already present).
- No credentials of any kind are required for anything below. ERCOT's
  credentialed API (`ercot_client.py`) is never called at run time by this
  runbook -- it needs `ERCOT_USERNAME` / `ERCOT_PASSWORD` /
  `ERCOT_SUBSCRIPTION_KEY`, which nobody has set in this environment; its
  committed 2025 extract is read as a plain CSV instead.
- Run every command from this directory, `pricing/demand/power/`.

## 1) Fetch the EIA-860/923 workbooks (once; cached after)

```bash
python fetch_eia_bulk.py
```

Downloads the two archives and extracts only the three sheets
`build_far_west_inputs.py` reads, into `downloads/` (git-ignored).

## 2) Run the tests

```bash
/opt/anaconda3/bin/python3 -m pytest tests/ -q
```

`test_footprint.py` needs step 1's workbooks (skips itself if they're
missing). `test_native_load.py`, `test_ercot_client.py`, `test_weather.py`
and `test_backtest.py`'s mechanics tests are network-free. `test_forecast.py`
and `test_backtest.py`'s HISTORY-building tests fetch real data over the
network (ERCOT's keyless Native Load archive, Open-Meteo, EIA's STEO
archive) -- all keyless, cached under `.cache/` (git-ignored) after the
first run. Expect the full suite to take a few minutes the first time
(`test_forecast.py` alone calls the end-to-end `forecast()` once, which
runs a rolling-origin backtest for all four candidates to pick one); it is
much faster once `.cache/` is warm.

## 3) Produce a forecast

```bash
/opt/anaconda3/bin/python3 forecast.py
```

Prints the `pricing.contract`-conforming PowerBurn forecast (every period
x every scenario) for today, plus which load source and candidate
regressor set were used. Takes roughly the same couple of minutes as the
`test_forecast.py` run above, for the same reason (model selection reruns
the backtest across all four candidates).

To use directly:

```python
from datetime import date
import forecast

f = forecast.forecast(date.today())                       # default: keyless archive load source
f_api = forecast.forecast(date.today(), source="api")      # the committed 2025 API extract instead
```

`source="archive"` and `source="api"` are never mixed within one call --
see README.md for why.

## 4) Reproduce the measurement behind README.md's scorecard

```bash
/opt/anaconda3/bin/python3 -c "
import backtest, forecast
history = forecast.history_for('archive')
scored = backtest.score(history[['target'] + forecast.CANDIDATES['both']], range(1, 7))
print(backtest.scorecard(scored)['overall'])
"
```

Swap `'archive'` for `'api'`, or `'both'` for any other key of
`forecast.CANDIDATES`, to reproduce any other cell of README.md's table.

## What this is not

This runbook does not cover New Mexico's Eddy/Lea power burn as a
standalone script -- it is `build_far_west_inputs.new_mexico_monthly_burn`,
already wired into `forecast.py` as a flat monthly additive term, with no
separate CLI of its own. It also does not cover `ercot_client.py`'s
credentialed live fetch (needs credentials nobody has set) or its legacy
`download_renewable`/`download_weather` helpers (kept only to regenerate
`data/ercot_wind_west_2025.csv` / `data/ercot_solar_far_west_2025.csv` /
`data/midland_weather_2025.csv` by hand; not part of any run-time path
above).
