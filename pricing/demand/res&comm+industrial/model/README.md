# Permian Basin natural gas demand model

Six-month-ahead forecast of **Residential, Commercial, Industrial and Field
Use** gas volumes for the Permian Basin (24 Texas counties + New Mexico Eddy
and Lea), in Bcf/d. Power burn is out of scope.

The first three are demand. Field Use is not: lease fuel burns at the wellhead
and plant fuel inside the processing plant, so neither is ever pipeline gas,
and `pricing/balance.py` deducts it from marketed production rather than
counting it as demand. This model forecasts it either way.

This is the model behind
[`../README.md`](../README.md), which publishes its output to the shared
contract. **`validated: false`** — see *Design decisions*.

## What this is

```
permian/
  config.py        paths + ALL assumptions (shares, fuel rate)  <- start here
  history.py       builds the demand history
  model.py         regression, ensemble, backtest machinery
  forecast.py      live forecast + outputs
  backtest.py      backtest + gap-audit report
  report.py        HTML report
  cli.py           python -m permian ...
  sources/         eia.py (scrape), weather.py (Open-Meteo), rrc.py, ocd.py
scripts/           one-off builders for the big Texas RRC files
tests/             pytest
data/              caches and processed inputs (committed)
output/            generated files (committed)
```

Outputs go to `output/`:

| File | What it is |
| --- | --- |
| `permian_demand_contract.csv` | The shared-contract rows. **Nothing copies this to `pricing/runs/demand.csv`** — that step is manual |
| `permian_demand_forecast.csv` | Long-format forecast (base / low / high / warm / cold) |
| `permian_demand_forecast.xlsx` | Same, by sheet, plus history, model parts, selection steps, assumptions |
| `permian_report.html` | Interactive report: charts, regression diagnostics, backtest |
| `permian_backtest.html` / `.xlsx` | Backtest scoreboard, error by horizon and season, stress tests, assumption sensitivity, gaps |

### How it works

1. **History** (`permian/history.py`). Residential / Commercial / Industrial:
   EIA monthly state deliveries (TX, NM) × an assumed Permian share
   (`config.SHARE`). Field Use: measured gas production × fuel rates — Texas
   RRC lease fuel (disposition code 1) + plant fuel; New Mexico measured OCD
   Eddy + Lea gas × Texas fuel rates.
2. **Model** (`permian/model.py`). Per state and sector, regression on
   month-of-year, heating degree days (Midland) and trend, with options
   chosen by a forward-selection backtest (AR(1) errors, log scale, billing
   lag, nonlinear cold response, robust fit, longer window, wind-chill
   temperature). Blended with exponential smoothing and a seasonal-naive
   forecast, weighted by inverse backtest MSE.
3. **Uncertainty.** 80% bands from backtest errors, widened until they cover
   at least 75% of outcomes on the 12 most recent unseen test dates.
   Warm/cold scenarios replay past weather years.
4. **Backtest** (`permian/backtest.py`). Rolling-origin, 6 months ahead,
   using only data available at each origin. The 12 most recent origins are a
   holdout never used to choose settings.

## Running it

From the repo root, after the root install (see
[`../../../README.md`](../../../README.md)). **Every command runs from this
directory with `PYTHONPATH=.`**, because the `permian` package is imported by
name:

```bash
cd "pricing/demand/res&comm+industrial/model"

# forecast + HTML report (a few minutes)
PYTHONPATH=. ../../../../.venv/bin/python -m permian forecast

# the above plus the backtest / gap-audit report
PYTHONPATH=. ../../../../.venv/bin/python -m permian backtest

# rebuild data/nm_ocd_eddy_lea_monthly.csv from two saved OCD county reports
PYTHONPATH=. ../../../../.venv/bin/python -m permian ingest-ocd <eddy_file> <lea_file>
```

`forecast` and `backtest` rewrite `output/`, which is committed. EIA and
weather download automatically; weather is cached in `data/` and topped up.

### Rebuilding the two manual inputs

Both are already committed, so a fresh clone does not need either. They are
here for when the data has to be refreshed.

**Texas RRC (lease fuel, production).** Download the PDQ dump from the
Railroad Commission (production data query, `PDQ_DSV.zip`, several GB), unzip,
then:

```bash
../../../../.venv/bin/python -I scripts/rrc_county.py     <pdq_dir> data/rrc_processed/permian_prod_monthly.csv
../../../../.venv/bin/python -I scripts/rrc_lease_scan.py <pdq_dir> data/rrc_processed
```

**New Mexico OCD (Eddy + Lea gas).** In a browser open OCD Permitting →
Reporting → Production → *County Production and Injection Summary by Month*,
run it for Eddy and for Lea (all years), save each (they are HTML tables with
an `.xls` extension), then run `ingest-ocd` above. The OCD site blocks
scripted access, so this step is manual. Refresh monthly; about a 45-day
reporting lag.

## Testing it

```bash
cd "pricing/demand/res&comm+industrial/model"
PYTHONPATH=. ../../../../.venv/bin/python -m pytest tests -q     # 29 passed
```

About 20 seconds. These 29 tests reported **3 collection errors rather than
failures** until `statsmodels`, `plotly` and `lxml` were added to the root
`requirements.txt` in this cleanup, so the suite read as absent rather than
broken. They pass once those are installed.

## Design decisions

### Known limits

- **Residential / Commercial / Industrial shares are guesses**, about ±1–2%
  of total demand. Replace `config.SHARE` with measured utility or
  Census-based figures when available.
- **The backtest scores against the model's own scaled history**, so it
  cannot detect a wrong share assumption.
- New Mexico fuel rates are borrowed from Texas; the plant-fuel rate is a
  statewide Texas ratio.
- Residential and Commercial do not beat a seasonal-naive forecast, though
  they are about 2% of demand.
- NM EIA Residential / Industrial data lag by up to 11 months; the model
  forecasts across the gap.
- **Industrial has no regressor that explains it.** HDD and Permian
  production both leave it essentially unexplained, so the model falls back
  to month-of-year + trend. Field Use, by contrast, is tied to production by
  construction.

### Permian production as a candidate regressor

A 36-month sample had shown HDD clearly driving Residential/Commercial but
left Industrial unclear. This re-tests Industrial — and the other three for
comparison — on the longest Permian production history actually obtainable:
EIA STEO's `NGMPPM`, stitched from the `jun24` archive vintage (2020-01, the
earliest carrying it) onto the current release's history. **82 months**,
against 72 in the current release alone and well short of the 2019 start the
plan hoped for. Production is offered to the existing greedy forward-selection
procedure (`permian/model.py`, `STEPS`) as one more candidate, alongside AR(1)
errors, log scale, billing lag and the rest; the procedure decides whether to
keep it.

**De-seasonalised correlation of monthly change** (month-over-month change
with each calendar month's own average change removed):

| Sector | n=36 vs HDD | n=36 vs production | n≤82 vs HDD | n≤82 vs production |
|---|---:|---:|---:|---:|
| Residential | +0.83 | −0.18 | +0.81 | −0.42 |
| Commercial | +0.67 | −0.13 | +0.79 | −0.31 |
| Industrial | +0.27 | −0.02 | +0.04 | +0.22 |

**On the longer sample Industrial's story does not change:** both HDD and
production stay inside noise (|r| < 0.3), and production's correlation moves
the "wrong" way relative to a demand-destruction story. Residential and
Commercial still clearly favour HDD. (The n=36 column is an approximate
check, not a byte-for-byte replay: EIA revises history, and "the sample
available at the time" was a different trailing window.)

**Forward-selection ablation** — what the procedure actually did with the new
step, run two ways: the convention `tests/test_regressors.py` pins
(`select_cfg` over all 36 origins, no holdout split) and the convention the
live model runs (`permian/forecast.py` → `model.run()`, 36 origins split 24
selection / 12 holdout). MAE in MMcf/d, selection window only; KEPT requires
>5% reduction.

| Component | all-36 convention | | live 24/12 convention | |
|---|---|---|---|---|
| | MAE before → after | decision | MAE before → after | decision |
| Residential | 2.007 → 1.973 (−1.7%) | dropped | 1.73 → 1.62 (−6.4%) | **KEPT** |
| Commercial | 1.233 → 1.463 (+18.7%) | dropped | 1.05 → 1.15 (+9.5%) | dropped |
| Industrial | 7.053 → 7.826 (+10.9%) | dropped | 5.65 → 6.93 (+22.7%) | dropped |
| Field Use | 22.456 → 19.325 (−13.9%) | **KEPT** | 15.58 → 14.60 (−6.3%) | **KEPT** |

**Industrial: production was not selected under either convention.** No
regressor driving Industrial is a real gap this work did not close; it is
named here rather than papered over with a regressor that does not earn its
place.

**Field Use: production was selected under both, and that is mechanical, not
a discovery.** Field Use's history is already built from measured production ×
a fuel rate, so an explicit production term picking up signal is the procedure
rediscovering its own input. Over the 80 overlapping months 2020-01 to
2026-08 the two correlate **0.992 in levels** and 0.795 in monthly change.
The −13.9% MAE improvement is therefore not evidence of predictive skill, and
it could understate the live forecast's true uncertainty band. (The
correlation is high rather than exactly 1 because the history uses *measured*
RRC/OCD production while the regressor is EIA's STEO estimate of the same
thing.)

**Residential is the one genuinely open question.** It flips from dropped to
KEPT between the two conventions for a threshold-sensitive reason: a ~6% MAE
reduction on the smaller 24-origin selection window clears the 5% `tol`, while
the same regressor on the full 36-origin window does not. Measured correlation
favours HDD strongly and production weakly-negatively on both sample lengths,
which sits uneasily next to a run that keeps it. This reads like
forward-selection threshold noise at the margin of a small sample rather than
a real driver — but keeping it, requiring a stricter threshold, or requiring
agreement across both origin conventions is a human's call.

**That call was made, and as shipped the step is NOT offered to Residential.**
`permian/model.py` sets `PRODUCTION_COMPONENTS = frozenset({"Field Use"})`, so
`select_cfg` never evaluates the production step for Residential, Commercial or
Industrial: it records
`"excluded by decision: offered to Field Use only"` in the ablation table's
`decision` column and logs `EXCLUDED (offered to Field Use only)`. Field Use is
the only component the step reaches, and it keeps it knowingly — the regressor
correlates 0.992 with the target in levels, which is an identity rather than a
discovery. **The table above is the historical measurement that informed the
decision, not a description of what ships.**

Tests: `tests/test_regressors.py`.

## Dependencies

Everything from the root `requirements.txt`; the per-component requirements
file was removed in this cleanup. What this model imports: `pandas`, `numpy`,
**`statsmodels`** (`permian/model.py` and `report.py`), **`plotly`**
(`permian/report.py` and `backtest_page.py`), **`scipy`**
(`permian/report.py`) and `openpyxl` for the XLSX outputs. **`lxml`** is not
imported by name but is required: `permian/sources/ocd.py` calls
`pandas.read_html`, which needs it. EIA and Open-Meteo are fetched with stdlib
`urllib`, not `requests`.

`statsmodels`, `plotly` and `lxml` were absent from every installed list
before this cleanup, which is why the 29 tests above could not be collected.
