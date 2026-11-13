# Simple Gas Model: Runbook

This README shows exactly how to run the scripts in this folder and generate the output graphs/files.

## 1) Prerequisites

- macOS/Linux shell
- `python3` available on PATH
- Run commands from:
  - `/Users/neelsomani/Desktop/gas_model`

No extra Python packages are required (all scripts use standard library only).

## 2) Input files expected

Put raw/source files in `data/`.

Demand + weather:
- `data/20250601_NP15_DEMAND.csv`
- `data/20250701_NP15_DEMAND.csv`
- `data/20250801_NP15_DEMAND.csv`
- `data/2025_CA_SACRAMENTO-METRO-AP_724839_WEATHER.FIN4`

EIA workbook:
- `data/2026_CA_GENERATOR_HEAT_RATE_EIA_923_860.xlsx`

## 3) Train LR on June/July, predict August, and make train/test plots

Run:

```bash
python3 expected_demand_regression.py
```

This produces:
- `output/august_demand_prediction_vs_actual.csv`
- `output/train_jun_jul_actual_vs_pred.svg`
- `output/test_aug_actual_vs_pred.svg`

Model logic:
- Independent variable `x`: daily average of hourly `(DBT + DPT)/2`
- Dependent variable `y`: daily demand (sum of hourly MW by day)
- Train months: June + July
- Test month: August

## 4) Build hourly August prediction result (your final adjustment)

Your final requested adjustment was:
- take daily predicted demand
- allocate evenly to hours (`1/24` each hour)
- subtract `14000/3`
- then subtract `2000`

Run:

```bash
python3 produce_net_hourly_power_demand.py \
  --input output/august_demand_prediction_vs_actual.csv \
  --value-cols predicted_demand_units \
  --subtract-renewables 4666.666666666667 \
  --subtract-imports 2000 \
  --output output/august_pred_only_hourly_allocated.csv
```

This produces:
- `output/august_pred_only_hourly_allocated.csv`

## 5) Plot the final August prediction-only result

Run:

```bash
python3 plot_hourly_allocation.py \
  --input output/august_pred_only_hourly_allocated.csv \
  --series predicted_demand_units_hourly_minus_4666_minus_2000 \
  --output output/august_prediction_final_result.svg
```

This produces:
- `output/august_prediction_final_result.svg`

## 6) Build natural gas merit order from EIA-923 + EIA-860

Run:

```bash
python3 build_natural_gas_merit_order.py
```

This produces:
- `output/eia923_ng_unit_heat_rates.csv`
- `output/natural_gas_merit_order.csv`

Rules applied:
- Compute gas-unit heat rates from EIA-923 rows where `Reported Fuel Type Code = NG` using:
  - `heat_rate = Elec Fuel Consumption (MMBtu) / Net Generation (MWh)`
- Build merit-order rows from EIA-860 for all units **except** energy source in `{SUN, WAT/WATER, WND/WIND}`
- Attach heat rate by plant + prime mover where available
- If missing in 923, set heat rate to `7`
- Lower-bound (clip floor) all computed/assigned heat rates at `5.5`

## 7) Quick “rerun everything” sequence

```bash
python3 expected_demand_regression.py
python3 produce_net_hourly_power_demand.py \
  --input output/august_demand_prediction_vs_actual.csv \
  --value-cols predicted_demand_units \
  --subtract-renewables 4666.666666666667 \
  --subtract-imports 2000 \
  --output output/august_pred_only_hourly_allocated.csv
python3 plot_hourly_allocation.py \
  --input output/august_pred_only_hourly_allocated.csv \
  --series predicted_demand_units_hourly_minus_4666_minus_2000 \
  --output output/august_prediction_final_result.svg
python3 build_natural_gas_merit_order.py
```

## 8) Outputs to inspect

Main graph outputs:
- `output/train_jun_jul_actual_vs_pred.svg`
- `output/test_aug_actual_vs_pred.svg`
- `output/august_prediction_final_result.svg`

Main table outputs:
- `output/august_demand_prediction_vs_actual.csv`
- `output/august_pred_only_hourly_allocated.csv`
- `output/natural_gas_merit_order.csv`

## 9) Merit cumulative capacity + hourly selected fleet heat input

This computes:
- Cumulative nameplate capacity by merit rank
- For each hourly demand row: select only units where `cumulative_nameplate_capacity_mw <= demand_mw`
- Sum `nameplate_capacity_mw * heat_rate_mmbtu_per_mwh` across selected units

Run:

```bash
python3 compute_hourly_merit_heat_input.py
```

This produces:
- `output/natural_gas_merit_order_with_cumulative.csv`
- `output/power_burn.csv`
- `output/power_burn_by_day.csv` (daily sum across hours of `sum_nameplate_x_heat_rate`)
