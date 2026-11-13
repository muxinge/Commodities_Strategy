# Commodities Strategy

**[Pricing data and models](pricing/README.md)**: consolidated supply, demand by sector, power models, and net exports status with source provenance.

**[Far West weekly power model and results](pricing/demand/power/dev_component/far_west/README.md)** · November 8–14, 2026: **2.177 Bcf** forecast power burn.

## ERCOT power and gas model

**[View saved results, charts, and downloadable CSVs](pricing/demand/power/dev_component/RESULTS.md)** — available on the `dev` branch.

| Saved run | Main result |
|---|---|
| October 28, 2026 next-day forecast | 470,006 MWh gas-fired generation; 3.007 Bcf implied gas burn |
| 2025 historical constant heat-rate backcast | 4.130 Bcf/day implied gas burn |
| 2025 historical merit-order dispatch scenario | 3.597 Bcf/day implied gas burn |

The October 28 forecast is an archived snapshot, not a current forecast. Historical runs use actual inputs and do not establish future forecast accuracy. Gas consumption is model-implied, not measured.

- [Setup and historical model](pricing/demand/power/dev_component/README.md)
- [Next-day forecast and offline replay](pricing/demand/power/dev_component/FORECAST.md)
- [Power dispatch methodology](pricing/demand/power/dev_component/POWER_COMPONENT.md)

## Net storage

[Net storage model and data](pricing/net-storage/README.md)
