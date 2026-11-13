# Far West weekly power demand

**November 8–14, 2026 forecast: 2.177 Bcf for electricity generation in ERCOT Far West**, averaging 0.311 Bcf/day. Repeating the latest available load for each weekday gives **2.003 Bcf** under the same fuel assumption. The forecast uses data collected November 7. The last published load observation was October 31.

[Daily forecast and Bcf scenarios](example/published/weekly_power.csv) · [Model fit and scores](example/published/summary.json) · [Daily historical predictions](example/published/load_validation.csv) · [Monthly fuel check](example/published/fuel_validation.csv)

## What enters the balance

Use the daily `power_burn_bcf` column as the Far West power-sector contribution to demand. Sum the seven daily volumes for the weekly value. The output covers ERCOT-connected gas-burning plants in the Far West county footprint. A balance covering the entire Texas–New Mexico Permian needs separate power burn outside that footprint.

The load target is ERCOT's **FWEST weather zone**. Full Permian crude oil production (million barrels/day) and marketed gas production (Bcf/day) enter as explanatory variables for regional electric load. Putting either production column into the power demand total would double count a supply flow. Electric load from oilfield operations is already included in FWEST. The other balance components can consume this power output independently.

## Fit and forecast

1. Aggregate hourly FWEST MW into daily mean MW and daily MWh using each local day's physical hours. Inputs cover January 2022–October 2026. Validate the hour-ending labels, including the repeated autumn hour.
2. Use equal weights for Midland–Odessa and Pecos as two representative temperature points. Compute heating and cooling degrees relative to 18°C at each point, then average them. Historical fits use ERA5 daily temperatures and the live week uses forecast temperatures.
3. Read the **geographic Permian** columns directly from EIA STEO figures 45 and 44 (series COPRPM and NGMPPM). Use production from three calendar months before delivery. For this forecast those values are August 2026 estimates of 6.862 million barrels/day and 30.071 Bcf/day. Production varies monthly. Repeating a monthly value across days does not create new independent production observations.
4. Compare fixed ridge regressions with a weekend control. Train through 2024 to select features on 2025. The temperature-plus-production model ranked first among the regressions (265 MW mean absolute error). Lock the choice, train through 2025, and evaluate January–October 2026. Refit through October 2026 for the issued week. The combined result is the primary regression scenario. All alternatives are available in the forecast CSV.

| Inputs | 2026 daily load MAE | Weighted absolute error |
|---|---:|---:|
| Weekend control alone | 1,526 MW | 19.97% |
| Temperature + weekend | 1,477 MW | 19.34% |
| Permian oil and gas + weekend | 409 MW | 5.35% |
| Temperature + Permian oil and gas + weekend | 456 MW | 5.96% |
| Load seven days earlier | 223 MW | 2.92% |

Production carries information beyond temperature in this sample. Production and load also share long-term growth. The coefficients should not be interpreted as causal effects. The historical evaluation uses realized temperatures and a revised STEO vintage. The seven-day lag benchmark assumes the earlier daily load is known. Annual archive publication lags can make that assumption optimistic. For the issued week, the feasible persistence scenario uses the October 25–31 readings and exposes each source date.

## From electricity to Bcf

Match 2025 EIA-860 plant counties to EIA-923 plant IDs. Filter Texas plants, balancing authority ERCO, reported fuel NG and quantities allocated specifically to electricity. Convert **Mcf to Bcf by dividing by 1,000,000**. The county list follows the yellow Far West outline in figure 2.1 of ERCOT's [regional study](https://www.ercot.com/files/docs/2024/12/02/10-3-2-oncor-delaware-basin-stages-3-and-4-project-revised.pdf). The included [plant records](example/inputs/plant_fuel.csv) make the geographic approximation reviewable.

For each forecast day, multiply predicted FWEST MWh by **same-month 2025 plant Bcf / FWEST MWh**. November's factor is 1.626 Bcf per million MWh. This estimates generator-side burn from historical local operating patterns, including power transfers. Outages, wind, solar and changing dispatch can change the relationship. Monthly surveys support a regional fuel conversion; daily values are estimates.

As a separate check, apply each 2024 monthly factor to actual 2025 zonal load and compare against 2025 EIA-923 electricity fuel totals. Mean absolute monthly error was **0.830 Bcf**, or **9.81% weighted absolute error**. This tests the fuel conversion over 12 months. The issued week's accuracy requires subsequently reported outcomes.

## Run from the repository root

Replay the published forecast without credentials or network access, using the repository's Python environment and existing power requirements:

```bash
.venv/bin/python power/far_west/model.py power/far_west/example/inputs /tmp/far-west-week-replay
```

To prepare a fresh rolling seven-day forecast beginning tomorrow in Chicago, use new output directories for each run:

```bash
.venv/bin/python power/far_west/fetch.py /tmp/fwest-source-run
.venv/bin/python power/far_west/prepare.py /tmp/fwest-source-run /tmp/fwest-input-run
.venv/bin/python power/far_west/model.py /tmp/fwest-input-run /tmp/fwest-result-run
```

The release pins the 2024–25 fuel calibration vintages. Review fuel vintages, zone coverage and validation windows when retraining for a new year. The public ERCOT year-to-date archive can lag recent load. The refresh needs the current year's archive to be published. The source manifest records download times, URLs and checksums. The saved input tables reproduce the published result if upstream workbooks change.

Sources: [ERCOT hourly load](https://www.ercot.com/gridinfo/load/load_hist), [EIA STEO geographic production](https://www.eia.gov/outlooks/steo/data.php), [EIA-923 fuel consumption](https://www.eia.gov/electricity/data/eia923/), [EIA-860 plant inventory](https://www.eia.gov/electricity/data/eia860/), [Open-Meteo forecast](https://open-meteo.com/en/docs) and [ERA5 archive](https://open-meteo.com/en/docs/historical-weather-api). Temperature data by Open-Meteo, CC BY 4.0, aggregated into daily model inputs. The free API is for non-commercial use under the [provider's terms](https://open-meteo.com/en/terms).
