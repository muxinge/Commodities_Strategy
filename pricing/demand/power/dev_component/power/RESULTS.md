# Saved ERCOT power model results

These files are committed snapshots you can view or download directly from GitHub on the **dev** branch. New local runs do not automatically update these snapshots. The forecast below is for **October 28, 2026**, issued October 27 at 11:33 p.m. CDT; it is an archived forecast, not today's forecast.

## Latest: live ERCOT API forecast for October 31, 2026

Issued October 30, 2026 at 3:43 p.m. CDT using the authenticated ERCOT Public API (`--source api`) and the new weather-driven demand model (`--demand-model`).

| | ERCOT published load | Our demand model |
|---|---:|---:|
| Forecast load | 1,234,234 MWh | 1,175,715 MWh |
| Modeled gas generation | ~773,000 MWh | 714,813 MWh |
| Peak gas generation | n/a | 33,792 MW |
| **Implied gas burn** | **5.153 Bcf** | **4.727 Bcf** |

**Bottom line:** the gas burn estimate ranges from 4.7 to 5.2 Bcf depending on whose demand forecast is used. ERCOT's own forecast is the more accurate of the two (see below), so treat **5.15 Bcf** as the better central estimate and 4.73 Bcf as a low case. Gas burn is inferred from a heat-rate assumption, not metered.

### What supplies demand, hour by hour

Gas (orange) fills whatever demand is left after nuclear, coal, wind and solar. Midday solar shrinks the gas need, and it rises again after sunset.

![Supply stack for Oct 31](examples/live_api_2026-10-31/supply_stack.png)

### How good is the demand forecast?

We tested the weather model on data it never saw, against ERCOT's own day-ahead forecast. **ERCOT wins: 1.6% average hourly error versus 2.9% for our model.** Ours is still about half the error of simply repeating last week's load.

![Demand forecast accuracy](examples/live_api_2026-10-31/accuracy.png)

The last week of the test shows where ours misses: it undershoots the overnight low and some afternoons (Oct 24 to 26), while ERCOT tracks actual load closely.

![Last 7 days](examples/live_api_2026-10-31/last_week.png)

| Method | Hourly error | Daily energy error | Daily peak error |
|---|---:|---:|---:|
| ERCOT published day-ahead | 1.55% | 1.03% | 1.88% |
| Our weather model | 2.86% | 2.27% | 2.72% |
| Same hour 2 days ago | 6.0% | 5.2% | 6.5% |
| Same hour last week | 7.3% | 6.5% | 8.3% |

ERCOT and our model are compared on the same 2,827 hours from the last ~120 days. Baselines use the full ~11,500-hour test (July 2025 to October 2026). ERCOT's actual-load history on the API only goes back to December 2023, so the model trains on under three years of data.

Files: [hourly forecast CSV](examples/live_api_2026-10-31/hourly_forecast.csv) (includes both load forecasts), [forecast summary](examples/live_api_2026-10-31/forecast_summary.json), [backtest metrics](examples/live_api_2026-10-31/demand_backtest_metrics.json), [backtest hourly CSV](examples/live_api_2026-10-31/demand_backtest_hourly.csv). Charts are rebuilt by `python make_result_charts.py`. Code: [ercot_api.py](ercot_api.py), [ercot_demand.py](ercot_demand.py).

## Archived forecast: October 28, 2026

| Metric | Saved result |
|---|---:|
| Hours | 24 |
| Forecast load | 1,294,607 MWh |
| Modeled gas-fired generation | 470,006 MWh |
| Peak modeled gas generation | 29,316 MW |
| Model-implied gas burn | 3.007 Bcf |
| Modeled unserved residual | 0 MWh |

- [Hourly forecast CSV](examples/next_day_2026-10-28/saved_forecast/hourly_forecast.csv): all forecast inputs, supply assumptions, dispatch and gas burn.
- [Forecast summary JSON](examples/next_day_2026-10-28/saved_forecast/forecast_summary.json): full precision, issue time, source URLs and assumptions.
- [Original forecast snapshot](examples/next_day_2026-10-28/snapshot): source reports, hashes, seasonal supply and fleet inputs for offline replay.
- [Forecast method and replay commands](FORECAST.md).

This uses ERCOT demand and renewable forecasts, a 2025 seasonal profile for other supply, a fixed 2024 gas fleet at full summer availability, and zero net imports. Renewable curtailment and current outages are not modeled. **Forecast accuracy has not been measured; gas burn is inferred, not metered.** Zero modeled shortfall is not an ERCOT reliability prediction.

### Hourly forecast

Each row covers one physical hour starting at the displayed Chicago time. Power is MW; gas burn is Bcf for that hour. CSV files retain full precision.

| Hour start (CDT) | Load MW | Wind MW | Solar MW | Gas dispatch MW | Gas burn Bcf |
|---|---:|---:|---:|---:|---:|
| 00:00 | 49,396 | 22,281 | 0 | 16,325 | 0.1026 |
| 01:00 | 47,479 | 21,547 | 0 | 15,697 | 0.0983 |
| 02:00 | 46,172 | 20,561 | 0 | 15,721 | 0.0984 |
| 03:00 | 45,443 | 19,671 | 0 | 15,909 | 0.0997 |
| 04:00 | 45,559 | 18,615 | 0 | 16,777 | 0.1057 |
| 05:00 | 47,135 | 17,514 | 0 | 18,686 | 0.1187 |
| 06:00 | 49,661 | 16,565 | 0 | 20,906 | 0.1340 |
| 07:00 | 50,768 | 15,615 | 88 | 22,074 | 0.1422 |
| 08:00 | 50,780 | 14,377 | 4,819 | 21,360 | 0.1372 |
| 09:00 | 52,125 | 13,279 | 15,689 | 16,478 | 0.1036 |
| 10:00 | 53,680 | 12,832 | 20,955 | 13,157 | 0.0811 |
| 11:00 | 55,338 | 12,575 | 23,366 | 11,265 | 0.0683 |
| 12:00 | 56,987 | 11,842 | 24,057 | 11,593 | 0.0705 |
| 13:00 | 58,691 | 11,010 | 23,487 | 13,709 | 0.0848 |
| 14:00 | 60,163 | 10,638 | 22,747 | 15,665 | 0.0981 |
| 15:00 | 61,274 | 10,632 | 20,907 | 18,392 | 0.1167 |
| 16:00 | 61,936 | 10,717 | 18,225 | 21,662 | 0.1393 |
| 17:00 | 61,535 | 10,958 | 10,896 | 27,136 | 0.1779 |
| 18:00 | 60,034 | 11,895 | 1,771 | 29,316 | 0.1934 |
| 19:00 | 59,569 | 13,769 | 0 | 28,764 | 0.1895 |
| 20:00 | 58,621 | 16,068 | 0 | 28,429 | 0.1871 |
| 21:00 | 56,677 | 17,794 | 0 | 26,429 | 0.1729 |
| 22:00 | 54,112 | 18,990 | 0 | 23,538 | 0.1525 |
| 23:00 | 51,473 | 19,343 | 0 | 21,019 | 0.1348 |

## Historical 2025 results

Both historical runs use actual load and non-gas generation across 8,760 hours. They are historical reconstructions, not tests of future forecasting accuracy.

| Model | Average implied gas burn | Interpretation |
|---|---:|---|
| Constant heat-rate backcast | 4.130 Bcf/day | National heat-rate proxy of 7.781 MMBtu/MWh |
| Merit-order dispatch scenario | 3.597 Bcf/day | Fixed 2024 plant/technology stack, full summer availability |

The lower dispatch estimate does not establish improved accuracy. Neither gas-volume estimate has been validated against measured gas consumption. The backcast's 1.55% holdout WAPE measures historical gas-generation reconstruction using actual inputs.

### Backcast files

- [Findings and methodology](examples/historical_2025/backcast/RESULTS.md)
- [Hourly results CSV](examples/historical_2025/backcast/hourly_results.csv)
- [Daily results CSV](examples/historical_2025/backcast/daily_results.csv)
- [Monthly results CSV](examples/historical_2025/backcast/monthly_results.csv)
- [Model settings and metrics](examples/historical_2025/backcast/model_summary.json)
- [Data checks](examples/historical_2025/backcast/data_checks.json) and [source hashes](examples/historical_2025/backcast/source_manifest.json)

![Historical implied gas burn and balance gaps](examples/historical_2025/backcast/ercot_gas_burn.png)

### Dispatch files

- [Hourly dispatch CSV](examples/historical_2025/dispatch/hourly_dispatch.csv)
- [Daily power burn CSV](examples/historical_2025/dispatch/daily_power_burn.csv)
- [Fleet merit order and dispatch CSV](examples/historical_2025/dispatch/merit_order_dispatch.csv)
- [Dispatch summary JSON](examples/historical_2025/dispatch/dispatch_summary.json)
- [Dispatch assumptions and method](POWER_COMPONENT.md)

For large CSVs that GitHub does not preview, use **Raw** or **Download raw file** on the file page. The historical snapshots were generated October 27, 2026. Source workbooks are downloaded separately using the commands in [README.md](README.md).
