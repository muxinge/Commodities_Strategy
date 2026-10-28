# ERCOT power component

This extension builds on the existing ERCOT hourly model and follows the power-to-gas sequence in [neelsomani/gas-model](https://github.com/neelsomani/gas-model/tree/e08fb23561dbea2fc3136ebcf348d09227c7df5d): demand, residual power requirement, gas merit order, dispatch, and fuel input. The implementation is new; the California input files are not used.

## Run from Commodities_Strategy

```bash
.venv/bin/python power/ercot_power_model.py
.venv/bin/python power/ercot_dispatch.py
```

The first command prepares hourly residual gas demand from ERCOT load and non-gas generation. The second dispatches the EIA-derived gas stack against that requirement. In the downloaded standalone folder, omit `power/` from the commands.

## What changed from the reference

| Stage | Reference approach | ERCOT implementation |
|---|---|---|
| Demand | California daily weather regression, divided equally into 24 hours | Existing actual ERCOT hourly load, preserving 23/25-hour days |
| Non-gas supply | Fixed renewable and import deductions | Actual hourly wind, solar, coal, nuclear, hydro, biomass, Other, signed WSL; existing training-only balance adjustment |
| Fleet | California workbook; excludes selected renewable fuel codes | EIA plant balancing authority ERCO, primary fuel NG, status OP |
| Capacity | Nameplate | Reported 2024 summer capability; adjustable availability scenario |
| Heat rate | Plant/prime-mover ratio, default 7, minimum 5.5 | Plant/technology electricity fuel divided by generation; flagged technology-average fallback for missing or out-of-screen rates |
| Dispatch | Counts only fully loaded generators | Fully dispatch cheaper blocks and partially dispatch the final block |
| Capacity shortage | Not explicitly covered by selected-unit heat sum | Explicit unserved residual; no fuel assigned to unserved electricity |

Combined-cycle combustion and steam prime movers (CT/CA/CC) are grouped at the plant level. This avoids treating the steam portion as a free-standing zero-fuel unit or applying combustion-only heat rates to the combined output. These are **plant/technology blocks**, not unit-commitment schedules.

The heat-rate quality screen is 5–20 MMBtu/MWh. Ratios outside that range or missing at a plant are replaced by the generation-weighted average of valid ERCOT blocks of the same technology. The source is flagged on every stack row. This is an explicit screening assumption, not evidence that every excluded ratio is wrong.

## Read the new outputs

- `data/ercot_gas_stack_2024.csv`: capacity, heat rate, source, and availability for each block. This is an editable scenario input.
- `data/ercot_gas_stack_2024.json`: original-source URLs, file hashes, mapping rules, and fallback counts.
- `results_dispatch/merit_order_dispatch.csv`: ordered fleet and each block's dispatched MWh and fuel input.
- `results_dispatch/hourly_dispatch.csv`: hourly required generation, dispatch, shortfall, marginal/average heat rate, and implied gas volume.
- `results_dispatch/daily_power_burn.csv`: daily energy and gas-volume totals.
- `results_dispatch/dispatch_summary.json`: run totals and assumptions.

For one physical hour, dispatched MW is numerically equal to MWh. Fuel input is `sum(dispatched MW × block heat rate)`, measured in MMBtu/hour. Gas volume uses the existing 1.036 MMBtu/Mcf assumption. Zero-output heat rates are left blank because no rate is defined.

Example: with 100 MW available at heat rate 7 and 50 MW at heat rate 10, a requirement of 125 MW dispatches 100 + 25 MW and consumes 950 MMBtu in that hour. The reference's fully-loaded-only selection would omit the 25 MW portion.

## Availability sensitivity

```bash
.venv/bin/python power/ercot_dispatch.py --availability 0.85 --output-dir power/results_dispatch_85pct
```

The default multiplier is 1.0, assuming all reported summer capacity is available. It is not an observed outage schedule. Per-block `availability` values in the stack multiply this global setting. Reported shortfalls describe this modeled fleet, not predicted ERCOT load shedding.

## Data and reproducibility

The included stack is derived from official [2024 EIA-860](https://www.eia.gov/electricity/data/eia860/archive/xls/eia8602024.zip) and [2024 EIA-923](https://www.eia.gov/electricity/data/eia923/archive/xls/f923_2024.zip). To rebuild, download and extract these three files into one directory:

- `2___Plant_Y2024.xlsx`
- `3_1_Generator_Y2024.xlsx`
- `EIA923_Schedules_2_3_4_5_M_12_2024_Final.xlsx`

Then run `python ercot_dispatch.py --eia-dir /path/to/extracted/files` from the standalone folder. The supplied CSV allows normal runs without downloading the national workbooks again.

## Interpretation and remaining work

This is a **historical dispatch scenario**, not a forecast or a validated plant schedule. It uses actual 2025 demand/non-gas inputs with a fixed 2024 fleet. The final EIA release vintages were not reconstructed as they were known during 2025. Fleet additions, retirements, outages, minimum operating levels, startup costs, ramp limits, and transmission constraints are not modeled. Heat-rate ordering assumes a common gas price and ignores variable nonfuel costs. EIA net-generation boundaries can differ from ERCOT settlement generation.

The dispatch-implied gas estimate can be lower than the original national-average conversion because the model preferentially fills efficient blocks. A lower estimate alone does not demonstrate improved accuracy. Fuel burn still needs independent validation.

The next demand-side step is a Texas weather-to-load model or timestamped ERCOT load/renewable forecast inputs. The existing historical generation comparison remains useful for checking the input pipeline, but is not a future-forecast accuracy claim.
