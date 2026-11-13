# ERCOT 2025 historical gas power-burn prototype

The model estimates **4.130 Bcf per calendar day** on average
(1507.27 Bcf for the year), conditional on actual load and non-gas generation.
Reported gas generation converted with the same heat-rate proxy implies
**4.128 Bcf/day**.
These are modeled fuel volumes, not observed gas consumption.

## What was tested

- 365 local calendar days and 8,760 physical hours.
- Training (2025-01-01 through 2025-09-30) fits one balance offset of -10.3 MWh/hour.
- Holdout (2025-10-01 through 2025-12-31) holds that offset fixed. Gas-generation MAE: **318.2 MWh/hour**; RMSE: 391.7; WAPE: **1.55%**.
- The uncalibrated residual's holdout MAE is 319.6 MWh/hour; WAPE is 1.56%.
- Holdout inputs include actual load and actual non-gas output. These errors measure historical reconciliation, not future forecast accuracy.
- Data checks, source hashes, monthly errors, and model settings are saved with the results.

## How the calculation works

1. Sum four 15-minute fuel-mix MWh values to each physical hour. Preserve the 23-hour spring day and 25-hour autumn day.
2. Add `Gas` and `Gas-CC` to get reported gas-fired generation for calibration and checking.
3. Subtract coal, nuclear, wind, solar, hydro, biomass, Other, and signed WSL charging energy from native load.
4. Add the training-period average balance gap and floor negative gas-generation estimates at zero.
5. Convert energy to gas: `Bcf = MWh × heat rate / (heat content × 1,000,000)`.
6. Sum hourly volumes into Chicago calendar days. These are not pipeline gas days.

## Assumptions and limits

The base heat rate is 7.781 MMBtu/MWh, using EIA's
2025 national utility and independent-producer natural-gas operating heat-rate
proxy. It excludes CHP and is not fitted to the ERCOT plant fleet. Gas heat content
is 1.036 MMBtu/Mcf, a national delivered-gas proxy.
The 7.0 and 9.0
heat-rate cases illustrate sensitivity only.

The empirical balance gap can include interchange, losses, coverage differences,
and storage accounting. It must not be described as measured imports. WSL is
charging energy and stays signed. Other is retained intact. ERCOT's December 2025
storage-reporting change can affect comparability. Fuel categories are assigned
by primary fuel, which does not prove the exact fuel used at dual-fuel plants.

A future forecast requires forecasts of load and generation inputs, forecast-vintage
backtesting, and better plant-level fuel calibration. This prototype does not
model fuel prices, unit commitment, outages, ramping, or total Texas gas demand.

## Sources

- [ERCOT 2025 Fuel Mix](https://www.ercot.com/files/docs/2025/02/07/IntGenbyFuel2025.xlsx)
- [ERCOT 2025 Native Load archive](https://www.ercot.com/files/docs/2025/02/11/Native_Load_2025.zip)
- [EIA heat rates, Table 8.1](https://www.eia.gov/electricity/annual/html/epa_08_01.html)
- [EIA delivered-gas heat content](https://www.eia.gov/dnav/ng/ng_cons_heat_dcu_nus_a.htm)
- [ERCOT storage reporting notice](https://www.ercot.com/services/comm/mkt_notices/M-C110525-01)

Source selection verified October 27, 2026. See `source_manifest.json` for exact file hashes.
