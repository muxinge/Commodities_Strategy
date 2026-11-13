# Far West net storage (Bcf)

For the gas balance `supply = demand + net exports + net storage`, use a **positive** volume for net injections and a **negative** volume for net withdrawals. Use one storage estimate per period. Scope covers Keystone Gas Storage in Winkler County and Waha Gas Storage in Reeves County, Texas. This footprint can be combined with a Far West balance. A full Permian balance needs a facility coverage reconciliation, including New Mexico.

## Published public-data run

| Quantity | Period | Bcf |
|---|---|---:|
| Reported combined working inventory | August 31, 2026 | 4.197 |
| Estimated movement from inventory change | August 2026 | −0.697 |
| Seasonal forecast of net storage | December 2026 | +0.843 |

Issued November 7. Stock is gas in the facilities at a point in time. Only movement enters NS. The December estimate is the median of the three previous complete December changes. Positive implies net injection. On 17 historical forecast months with a four-month data lag, its mean absolute error was **1.280 Bcf** versus **1.901 Bcf** for repeating the latest change and **1.261 Bcf** for zero change. The seasonal baseline has yet to demonstrate an advantage over zero. The validation uses downloaded report vintages and an assumed reporting lag. Stock adjustments can reflect revisions or reclassification in addition to physical flows.

[Forecast](example/published/forecast.json) · [Historical stocks and changes](example/published/history.csv) · [Validation by month](example/published/monthly_validation.csv) · [Original report links and hashes](example/rrc_monthly.csv)

Local month-end values come from the Texas Railroad Commission G-3 table. Use the current month-end column. Dashes are missing and remain missing. The EIA Texas working gas series is downloaded directly as a statewide cross-check and kept in its own file. For example, EIA reports 416.856 Bcf for August 2026. The statewide total overlaps the local fields and must never be added to them. [Texas RRC](https://www.rrc.texas.gov/gas-services/publications-statistics/gas-storage-statistics/) · [EIA](https://www.eia.gov/dnav/ng/hist/n5020tx2m.htm)

## Use MarketView with Excel

The published example above uses public records. A licensed Enverus series must be verified in the subscriber's MarketView catalog. The mobile app and the ExcelTools ribbon are separate products. Enverus documents its classic ExcelTools installation for Windows. On a Mac, use an entitled export from MarketView if available or a Windows Excel session with MarketView ExcelTools. The existing MarketView username/password belongs in MarketView's sign-in screen. [Official downloads](https://www.enverus.com/download-products/) · [Platform requirements](https://www.marketview.com/wp-content/uploads/2020/09/MarketView_Technical_Specifications.pdf)

1. In supported Excel, open **MarketView → History**. Use the history wizard's symbol search. Search separately for **Keystone Gas Storage / Winkler** and **Waha Gas Storage / Reeves**. Verify operator, field description, units and frequency. Waha Hub prices in $/MMBtu, pipeline-wide flows and Keystone pipeline throughput measure different things. Symbol IDs depend on the licensed feed. [MarketView ExcelTools guide, History dialog](https://www.marketview.com/pdfs/TR-QRG-MarketView-ExcelTools.pdf)
2. Choose **Daily**, a date range of at least 90 completed gas days and dates down rows. Prefer total actual injections and withdrawals for each facility. If only scheduled volumes are available, label them scheduled. If only working inventory is available, use daily closing stocks for both facilities. Confirm a consistent gas-day boundary across all symbols. Never sum facility totals with their underlying meters.
3. Export values or copy the history and **Paste Special → Values** into one of the blank Excel-compatible templates. Use [flow columns](templates/daily_flows.csv) or [closing inventory columns](templates/daily_inventory.csv). Use ISO dates and MMcf volumes. For Mcf divide by 1,000; for Bcf multiply by 1,000. For MMcf/day verify the provider's averaging period and convert to the delivered daily volume. Energy units require a documented heat-content conversion. Explicit reported zeros are valid; leave unreported dates missing for investigation.
4. Save the result as CSV, or as an XLSX with a **Daily** sheet and the same first-row headers. Place it under `storage/private/`. Keep source symbols, field descriptions, basis, units and export timestamp with the private snapshot. The Git ignore rules cover private inputs and routine outputs.

## Run from the repository root

Install `storage/requirements.txt` in the project environment. Refresh also requires the system curl executable.

```bash
python storage/model.py public storage/example storage/runs/replay
python storage/public_data.py storage/raw/new-snapshot
python storage/model.py public storage/raw/new-snapshot storage/runs/new-month
python storage/model.py marketview storage/private/history.csv storage/runs/week --as-of 2026-11-07 --basis reported
python -m unittest discover -s storage -p 'test_*.py'
```

Use fresh output directories. Set as-of to the local forecast issue date. `--basis scheduled` identifies nomination-based flow scenarios. The weekly mode requires at least 28 complete daily movements, a latest completed gas day within seven days before issue, and consecutive, unique history. For inventories, include one additional starting observation. It computes each day's net injections minus withdrawals or the change in combined closing stock, in Bcf. It then forecasts each of the next seven gas days using the median of its previous four matching weekdays. The JSON gives the weekly sum; the CSV gives the daily terms. Monthly public observations are too coarse to validate this daily model. A real weekly result and its forecast error require the licensed history.
