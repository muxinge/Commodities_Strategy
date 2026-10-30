# ERCOT gas power-burn prototype

**[View saved results, charts, and CSV downloads](RESULTS.md)** on GitHub. Includes the October 28, 2026 archived forecast and the 2025 historical runs.

**Next-day forecasts:** [FORECAST.md](FORECAST.md) explains the published ERCOT load/wind/solar forecast pipeline, saved vintages, assumptions, and offline replay. Run `python ercot_forecast.py --download` after preparing the historical inputs. This is a separate mode from the historical backcast described below.

**Power dispatch extension:** see [POWER_COMPONENT.md](POWER_COMPONENT.md) for the EIA-derived ERCOT gas merit order, partial-load dispatch, capacity sensitivities, and hourly fuel input. Run `python ercot_power_model.py` followed by `python ercot_dispatch.py` in this folder. The extension follows the supplied neelsomani/gas-model reference while retaining the existing ERCOT data pipeline.

This Python project estimates the natural gas needed to produce ERCOT's gas-fired electricity in 2025. It uses official hourly load and 15-minute generation data. It produces hourly, daily, and monthly results plus a chart.

The default run is a **historical backcast using actual inputs**. It does not predict tomorrow's weather or electricity demand. Gas consumption is inferred using a heat-rate assumption, so the fuel-volume result has not been validated against measured gas use.

## Run the project

Python 3.12 is recommended. From this extracted folder:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python ercot_power_model.py
```

The standalone package includes input workbooks and completed results. The GitHub repository includes fixed results snapshots under `examples/`; download the historical workbooks using `--download` for a fresh run. The script finds its `data/` folder automatically, even if you run it from a different directory. To fetch the official reports when the data folder is absent:

```bash
python ercot_power_model.py --download
```

When installed in the existing `Commodities_Strategy/power/` directory, run from the repository root:

```bash
.venv/bin/python power/ercot_power_model.py
```

The prepared repository environment is separate from any environment previously created in your home folder. If that environment is missing, create a Python 3.12 virtual environment at the repository root and install `power/requirements.txt`.

## What each step does

1. **Read and check the reports.** `ercot_data.py` maps ERCOT's hour-ending labels to physical UTC hours. It keeps 23 hours on March 9 and 25 on November 2, includes both Gas and Gas-CC, and checks against daily, monthly, and annual source totals. Missing data produces an error rather than silently becoming zero.
2. **Calculate electricity left for gas.** For each hour, subtract non-gas generation and the signed WSL charging adjustment from native load. Coal and nuclear are included, as well as renewables. Other is kept intact.
3. **Fit a small balance adjustment.** On January–September only, calculate the average difference between reported gas generation and the residual from step 2. Keep this one adjustment fixed for October–December. This absorbs differences in reporting and system balance; it is not measured electricity imports.
4. **Convert electricity to gas volume.** Multiply MWh by 7.781 MMBtu/MWh, then divide by 1.036 MMBtu/Mcf and one million Mcf per Bcf. Sum to local calendar days. No extra factor of 24 or 0.25 is needed.
5. **Check the result.** Compare estimated gas generation with ERCOT's reported Gas plus Gas-CC output in the holdout period. The comparison is in electricity units, not measured fuel volumes.

For example, 24,000 MWh at the default assumptions implies approximately 0.18025 Bcf. This is a unit-conversion example, not a data observation.

## Read the results

- `results/RESULTS.md`: findings, assumptions, methodology, and source links.
- `results/ercot_gas_burn.png`: daily implied burn and monthly balance gaps.
- `results/daily_results.csv`: daily gas volumes and heat-rate sensitivity cases.
- `results/monthly_results.csv`: monthly totals, daily averages, and generation errors.
- `results/hourly_results.csv`: original inputs, modeled generation, errors, and training/holdout labels.
- `results/model_summary.json`: model settings and training/holdout error metrics.
- `results/data_checks.json`: source reconciliation and daylight-saving checks.
- `results/source_manifest.json`: source URLs and exact input file hashes.

CSV outputs are calculated snapshots. Change an assumption and rerun Python to update them. `estimated_burn_base_bcf` is a volume for the row's period: an hour, day, or month. The monthly file separately reports `mean_estimated_burn_bcf_per_day`. `storage_mwh` preserves signed WSL charging energy. `timestamp_utc` and `timestamp_local` denote interval starts, whereas the raw load workbook uses interval ends.

## Change assumptions

```bash
python ercot_power_model.py --heat-rate 8.2 --low-heat-rate 7 --high-heat-rate 10 --output-dir results_sensitivity
python ercot_power_model.py --train-end 2025-08-31 --output-dir results_alternate_split
```

`--heat-content` changes MMBtu/Mcf. `--no-chart` skips the plotting dependency. `--help` lists all options. Low and high heat rates are illustrative assumptions, not confidence intervals. Daily totals use Chicago midnight-to-midnight days, not pipeline gas days.

## Tests

```bash
python -m unittest discover -s . -p 'test_*.py' -v
```

Tests check daylight-saving labels, missing and duplicate data, source-zone reconciliation, gas-volume units, training/holdout separation, daily aggregation, and sensitivity behavior. The full run additionally reconciles the actual 2025 reports.

## Limits and the next modeling step

Heat rate and gas heat content are national proxies, not ERCOT plant-specific estimates. The source fuel labels use primary fuel. Plant efficiency changes with operating conditions. A December 2025 ERCOT storage-reporting change may affect comparability, which is why monthly balance and error diagnostics are included.

To build a future forecast, supply forecast load, wind, solar, and other generation rather than actual values, preserve the forecast vintage, and backtest the whole pipeline. Plant-level EIA-860/EIA-923 capacity, generation, and fuel-use data would support better heat rates and a dispatch model. This project covers ERCOT power generation, not all Texas natural-gas demand.

Raw data, routine generated results, virtual environments, and caches are excluded from Git. Fixed published results and the replayable forecast snapshot are versioned under `examples/` and linked from [RESULTS.md](RESULTS.md). No commit or push is required to run the model.
