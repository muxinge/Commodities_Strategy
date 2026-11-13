# Next-day ERCOT power forecast

**[View the saved forecast results and hourly table](RESULTS.md#next-day-forecast-october-28-2026).**

This command combines published ERCOT demand, wind, and solar forecasts with explicit other-supply assumptions, then runs the existing gas merit-order dispatch. It forecasts the next Chicago calendar day, including 23/25-hour daylight-saving days.

## Run from the repository root

```bash
.venv/bin/python power/ercot_power_model.py --download
.venv/bin/python power/ercot_forecast.py --download
```

The first command only needs to be run when the historical input results are absent or need refreshing. It supplies a seasonal profile for other generation. The second command retrieves new official forecasts and saves a new snapshot and results directory. The console prints both locations. A standalone download uses the same commands without the `power/` prefix.

**ERCOT Public API (optional):** `python ercot_forecast.py --download --source api` pulls the same three forecasts from `api.ercot.com` via `ercot_api.py` (NP3-565-CD, NP4-732-CD, NP4-737-CD) instead of scraping MIS. Register at [apiexplorer.ercot.com](https://apiexplorer.ercot.com), then set `ERCOT_API_USERNAME`, `ERCOT_API_PASSWORD` and `ERCOT_API_SUBSCRIPTION_KEY` in your environment. The API data is written into the same snapshot format, so replay and validation are unchanged.

No ERCOT API key is required for the default public MIS reports. A report outage, changed schema, missing hour, invalid value, stale publication, or misaligned timestamp stops the forecast instead of substituting actual data or zeros.

## Inputs and assumptions

| Input | Source or default |
|---|---|
| Load | [ERCOT NP3-561-CD](https://www.ercot.com/mp/data-products/data-product-details?id=NP3-561-CD), report 12312, SystemTotal |
| Wind | [ERCOT NP4-742-CD](https://www.ercot.com/mp/data-products/data-product-details?id=NP4-742-CD), report 14787, STWPF_SYSTEM_WIDE |
| Solar | [ERCOT NP4-745-CD](https://www.ercot.com/mp/data-products/data-product-details?id=NP4-745-CD), report 21809, STPPF_SYSTEM_WIDE |
| Coal, nuclear, hydro, biomass, Other, WSL | Mean hourly profile for the target month in the latest available historical year (2025 in this delivery) |
| Net imports | Explicit default 0 MW; positive values reduce gas requirement |
| Gas fleet | Existing 2024 EIA-derived stack; 100% of reported summer capacity available by default |
| Wind/solar realization | 100% of forecast potential by default; does not predict curtailment |
| Gas heat content | Existing 1.036 MMBtu/Mcf assumption |

ERCOT renewable forecasts represent uncurtailed production potential. The model uses the forecast columns, never the actual-generation columns that appear in the same reports. Signed WSL and Other stay intact; an extra battery-discharge estimate would risk double counting. The seasonal storage convention may differ from current reporting.

The model's as-of time is when all snapshot inputs have been collected. Each forecast publication and retrieval must be at or before it. Source publication timestamps come from ERCOT report filenames. Forecasts older than six hours at issue time are rejected. Target hours must all be after as-of. This is an operational next-day forecast issued at the time you run it, not necessarily a forecast submitted before the day-ahead market gate closes.

## Saved files and replay

`power/data/forecast_snapshots/<timestamp>/` holds the three original ZIP reports, their source URLs/times/hashes, the seasonal supply profile, and the exact fleet snapshot. `power/results_forecast/<timestamp>/` holds hourly forecasts and a JSON summary with all assumptions. These changing files are ignored by Git. The example included under `power/examples/next_day_2026-10-28/` is a fixed, real forecast snapshot for demonstration and replay, not a current forecast after that date.

```bash
.venv/bin/python power/ercot_forecast.py --snapshot power/examples/next_day_2026-10-28/snapshot
```

Replay verifies source hashes and uses the saved as-of time. It does not fetch revised data. Results are saved in a new directory; explicitly supplied output directories must not already exist. Preserve snapshots so later actuals cannot overwrite the information originally available.

## Scenario runs

```bash
.venv/bin/python power/ercot_forecast.py --snapshot power/examples/next_day_2026-10-28/snapshot --availability 0.85 --wind-factor 0.9 --solar-factor 0.95 --net-imports-mw 100
```

These options are scenarios, not estimated probabilities. Hourly results expose every component, gas dispatch, surplus non-gas supply, and any residual beyond available gas capacity. No fuel is assigned to unserved energy. Shortfalls are against this simplified modeled fleet, not an ERCOT reliability forecast.

## First saved forecast

Using the October 27 evening publications, the forecast for October 28, 2026 has 24 hours, about 470,006 MWh of gas-fired generation and 3.007 Bcf of model-implied gas consumption. The included result files retain full precision and the exact as-of timestamp.

This replaces future actual load and renewables with published forecasts. It does not add an independently trained Texas weather-to-load regression. Other supply is a seasonal proxy rather than current outage-informed scheduling; the fixed fleet omits changes since 2024. Ramps, minimum loads, starts and transmission constraints remain outside scope.

**No forecast-accuracy percentage is claimed yet.** Once actual generation is available, compare the archived hourly forecast with matching actual hours, report MAE and daily energy bias, and compare with same-hour-yesterday/week benchmarks. The old 1.55% historical reconstruction error is not the accuracy of this forecast. Gas consumption also needs separate validation.
