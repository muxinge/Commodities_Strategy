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
- Residential and Commercial do not beat a seasonal-naive forecast, but they are about 2% of demand.
- NM EIA Residential / Industrial data lag by up to 11 months; the model forecasts across the gap.
- The backtest scores against the model's own scaled history, so it cannot detect wrong share assumptions.
- **Industrial has no regressor that explains it.** HDD and Permian production (tested below) both leave it essentially unexplained; the model falls back to month-of-year + trend only. Field Use, by contrast, is tied to production by construction (see below).

## Candidate regressor: Permian production (Task 8)

A 36-month sample had shown HDD clearly driving Residential/Commercial but left Industrial unclear (de-seasonalised corr. of monthly change, HDD vs. production, both inside noise at n=36). This re-tests Industrial -- and, for comparison, the other three components -- on the longest Permian production history actually obtainable: EIA STEO's `NGMPPM` (Permian marketed gas), stitched from the `jun24` archive vintage (2020-01, the earliest vintage carrying it) onto the current release's history (through its last historical month, 2026-10 as of this run) -- 82 months, vs. 72 in the current release alone and well short of the 2019 start the original plan hoped for. Production is offered to the model's existing greedy forward-selection procedure (`permian/model.py`, `STEPS`) as one more candidate regressor, alongside AR(1) errors, log scale, billing lag, etc. -- the procedure decides whether to keep it, exactly as it does for every other candidate.

**De-seasonalised correlation of monthly change** (month-over-month change in each series, with each calendar month's own average change over the window removed, correlated with the same transform of HDD / production):

| Sector | n=36 (original) | | n up to 82 (production-bounded) | |
|---|---|---|---|---|
| | vs HDD | vs production | vs HDD | vs production |
| Residential | +0.83 | -0.18 | +0.81 | -0.42 |
| Commercial | +0.67 | -0.13 | +0.79 | -0.31 |
| Industrial | +0.27 | -0.02 | +0.04 | +0.22 |

(This reproduction's n=36 production figures land close to the plan's original measurement, -0.17/-0.13/-0.06 for Res/Comm/Ind; the n=36 HDD figures for Residential and Industrial do not reproduce as closely, most likely because "the sample available at the time" was a different trailing window than today's -- EIA revises history and more months have landed since. Treat the n=36 column here as an approximate check, not a byte-for-byte replay.) **On the longer sample, Industrial's story does not change: both HDD and production stay inside noise (|r| < 0.3), and if anything production's correlation moves the "wrong" way (more positive, not more negative) relative to a demand-destruction story.** Residential and Commercial still clearly favor HDD; production stays negatively correlated with both, more so on the longer sample.

**Forward-selection ablation** -- what the procedure actually did with the new step, run two ways: the exact convention `tests/test_regressors.py` pins (`select_cfg` over all 36 origins, no holdout split) and the convention the live model actually runs (`permian/forecast.py` -> `model.run()`, 36 origins split 24 selection / 12 holdout). Figures are MAE in MMcf/d, selection-window only; "KEPT" requires >5% reduction.

| Component | All-36-origins convention (test) | | 24-selection/12-holdout convention (live `python -m permian forecast`) | |
|---|---|---|---|---|
| | MAE before -> after | decision | MAE before -> after | decision |
| Residential | 2.007 -> 1.973 (-1.7%) | dropped | 1.73 -> 1.62 (-6.4%) | **KEPT** |
| Commercial | 1.233 -> 1.463 (+18.7%) | dropped | 1.05 -> 1.15 (+9.5%) | dropped |
| Industrial | 7.053 -> 7.826 (+10.9%) | dropped | 5.65 -> 6.93 (+22.7%) | dropped |
| Field Use | 22.456 -> 19.325 (-13.9%) | **KEPT** | 15.58 -> 14.60 (-6.3%) | **KEPT** |

**Industrial: production was not selected, under either convention.** The longer sample does not change the original finding -- production does not explain Industrial demand any better than HDD does. No regressor driving Industrial is a real gap this task did not close; it is named here rather than papered over with a regressor that does not earn its place.

**Field Use: production was selected, under both conventions.** This is expected, not a new discovery: Field Use's history is already built directly from measured production x a fuel rate (`permian/history.py`), so an explicit production term picking up real signal here is mechanical, not a fresh economic relationship. Measured, so the size of the problem is visible rather than asserted: over the 80 overlapping months (2020-01 to 2026-08), Field Use and the production regressor correlate **0.992 in levels** and **0.795 in monthly change**. The two are not independent series. The -13.9% MAE improvement is therefore not evidence of predictive skill; it is the procedure rediscovering its own input, and it could understate the live forecast's true uncertainty band. (The correlation is high rather than exactly 1 because the history is built from *measured* RRC/OCD production while the regressor is EIA's STEO estimate of the same thing.)

**Residential is the one genuinely open question.** It flips from "dropped" (all-36-origins) to "KEPT" (the live 24/12 split) for a threshold-sensitive reason: a ~6% MAE reduction on the smaller, 24-origin selection window clears the 5% `tol`, while the same regressor on the full 36-origin window does not. Measured correlation (above) favors HDD strongly and production weakly-negatively for Residential on both sample lengths, which sits uneasily next to the live run keeping it. This reads like forward-selection threshold noise at the margin of a small sample rather than a real driver, but per this task's scope that judgment -- keep it, require a stricter threshold, or require agreement across both origin conventions before keeping a step -- is the human's call, not this task's. As shipped, the step is offered and the procedure's live decision for Residential is KEPT; nothing here overrides that.

Tests: `tests/test_regressors.py`.
