# Permian Basin natural gas demand model

Six-month-ahead forecast of **Residential, Commercial, Industrial and Field Use** gas demand for the Permian Basin
(24 Texas counties + New Mexico Eddy and Lea), in Bcf/d. Power burn is out of scope.

## Quick start

```
pip install -r requirements.txt
python -m permian forecast     # forecast + HTML report            (a few minutes)
python -m permian backtest     # the above + backtest/gap report
python -m pytest tests -q      # fast tests
```

Outputs go to `output/`:

| File | What it is |
|---|---|
| `permian_demand_forecast.csv` | Long-format forecast (base / low / high / warm / cold) for use in a larger model |
| `permian_demand_forecast.xlsx` | Same, by sheet, plus history, model parts, selection steps, assumptions |
| `permian_report.html` | Interactive report (charts, regression diagnostics, backtest) |
| `permian_backtest.html` / `.xlsx` | Backtest scoreboard, error by horizon and season, stress tests, assumption sensitivity, gaps |

## How it works

1. **History** (`permian/history.py`)
   - Residential / Commercial / Industrial: EIA monthly state deliveries (TX, NM) x an assumed Permian share (`config.SHARE`).
   - Field Use: measured gas production x fuel rates. Texas: RRC lease fuel (disposition code 1) + plant fuel. New Mexico: measured OCD Eddy + Lea gas x Texas fuel rates.
2. **Model** (`permian/model.py`): per state and sector, regression on month-of-year, heating degree days (Midland) and trend, with options chosen by a forward-selection backtest (AR(1) errors, log scale, billing lag, nonlinear cold response, robust fit, longer window, wind-chill temperature). Blended with exponential smoothing and a seasonal-naive forecast, weighted by inverse backtest MSE.
3. **Uncertainty**: 80% bands from backtest errors, widened until they cover at least 75% of outcomes on the 12 most recent unseen test dates. Warm/cold scenarios replay past weather years.
4. **Backtest** (`permian/backtest.py`): rolling-origin, 6 months ahead, using only data available at each origin. 12 most recent origins are a holdout never used to choose settings.

## Layout

```
permian/
  config.py        paths + ALL assumptions (shares, fuel rate)  <- start here
  history.py       builds the demand history
  model.py         regression, ensemble, backtest machinery
  forecast.py      live forecast + outputs
  backtest.py      backtest + gap-audit report
  report.py        HTML report
  cli.py           python -m permian ...
  sources/         eia.py (scrape), weather.py (Open-Meteo), rrc.py (Texas RRC files), ocd.py (NM OCD files)
scripts/           one-off builders for the big Texas RRC files (see below)
tests/             pytest
data/              caches and processed inputs (not committed)
output/            generated files (not committed)
```

## Rebuilding the input data

EIA and weather download automatically (weather is cached in `data/` and topped up). Two inputs are built by hand:

**Texas RRC (lease fuel, production).** Download the PDQ dump from the Railroad Commission (production data query, `PDQ_DSV.zip`, several GB), unzip, then:
```
python -I scripts/rrc_county.py     <pdq_dir> data/rrc_processed/permian_prod_monthly.csv
python -I scripts/rrc_lease_scan.py <pdq_dir> data/rrc_processed
```

**New Mexico OCD (Eddy + Lea gas).** In a browser open OCD Permitting > Reporting > Production > *County Production and Injection Summary by Month*, run it for Eddy and for Lea (all years), save each (they are HTML tables with an `.xls` extension), then:
```
python -m permian ingest-ocd <eddy_file> <lea_file>
```
The OCD site blocks scripted access, so this step is manual. Refresh monthly (about 45-day reporting lag).

## Known limits (see the backtest report for numbers)

- Residential / Commercial / Industrial shares are guesses (about +/-1-2% of total demand). Replace `config.SHARE` with measured utility or Census-based figures when available.
- New Mexico fuel rates are borrowed from Texas; the plant-fuel rate is a statewide Texas ratio.
- Industrial and Field Use follow drilling activity, not weather; the model has no rig, price or production driver.
- Residential and Commercial do not beat a seasonal-naive forecast, but they are about 2% of demand.
- NM EIA Residential / Industrial data lag by up to 11 months; the model forecasts across the gap.
- The backtest scores against the model's own scaled history, so it cannot detect wrong share assumptions.
