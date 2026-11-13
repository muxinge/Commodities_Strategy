# Power burn

ERCOT gas-fired generation converted to gas demand, for the local-demand term
of the Waha balance.

**Mike's model is the chosen component, now flattened into this folder.** Three
other variants were removed in the cleanup and remain recoverable from git
history at `9745169`:

| Removed | Why |
|---|---|
| `dev_component/` | byte-identical to `raahul/` |
| `raahul/` | byte-identical to `dev_component/` |
| `rashedul/` | predicted ERCOT system load in MW, not gas burn |

## Known gaps — see `mike/TODO.md`

Two things need fixing before these numbers feed the balance:

1. **The footprint excludes the Waha hub.** The gas fleet is restricted to
   Ector, Ward, Howard and Scurry, which leaves out Pecos and Reeves — the
   counties Waha hub and Waha Gas Storage sit in. The model also takes
   zone-wide Far West load and dispatches only that 4-county fleet against it.
2. **No validation is committed.** `output/` is git-ignored, so there are no
   backtest numbers in the repo for this component.

New Mexico is out of scope for any ERCOT-based model — Eddy and Lea are
outside the interconnect, so Permian power burn there needs a separate source.

## Source data

The EIA-860 and EIA-923 workbooks are no longer committed. Fetch them:

```bash
python fetch_eia_bulk.py
```

That downloads the two archives and extracts only the three sheets the model
reads, into the paths it already expects. `downloads/` is git-ignored.

## Load data: two sources, different tradeoffs

`ercot_client.py` and `native_load.py` share an interface -- same function
names (`hourly_load`, `daily_mwh`), same index name (`local_time`), same
output columns (`far_west_mw`, `west_mw`, `ercot_total_mw`) -- but they are
**not** interchangeable, because they do not publish the same quantity.

### They disagree, and they disagree most in the zone this model is about

Measured over calendar 2025, archive against the committed API extract:

| Series | corr(API, archive) | API mean MW | archive mean MW |
|---|---:|---:|---:|
| `ercot_total_mw` | **0.997** | 56,449 | 55,743 |
| `west_mw` | 0.844 | 1,443 | 1,384 |
| `far_west_mw` | **0.780** | 7,606 | 7,478 |

The ERCOT-wide totals agree almost exactly. Far West does not. The hourly
difference in Far West has a standard deviation of **299 MW** against the
series' own standard deviation of 419-469 MW -- the disagreement is about
two thirds the size of the variation being modelled. It is seasonal too:
the API runs 200-300 MW above the archive from November through April and
40-70 MW *below* it in July and August.

Far West load is dominated by oil-and-gas industrial load with a large
behind-the-meter gas-fired component, which is exactly the kind of load the
two definitions treat differently; that is consistent with the pattern
above but is not something this repo has confirmed.

**What follows from this.** Fitting on one series and backtesting on the
other puts a regime break at the join, which produces a healthy-looking
backtest and a wrong forecast. Pick one and use it end to end. Which one
actually drives Far West gas burn is an open question, not settled here.

| | `ercot_client.py` | `native_load.py` |
|---|---|---|
| Credentials | needs `ERCOT_USERNAME` / `ERCOT_PASSWORD` / `ERCOT_SUBSCRIPTION_KEY` | none -- fetches from a public, unauthenticated listing page |
| Coverage | 2019-01-01 through today | 2019-01-01 through the end of *last* month |
| Load (Far West, West, ERCOT-wide) | yes | yes |
| Wind / solar by weather zone | yes (`download_renewable`) | **no** |

**`native_load.py` removes the credential dependency for load only.** Nobody
has ERCOT credentials set in this environment, so until now the whole
project's backtest window was stuck at the single committed year, 2025.
`native_load.py` scrapes ERCOT's public "Native Load" archive
(`https://www.ercot.com/gridinfo/load/load_hist`, plain HTML, no key needed)
for the same two weather zones the power-burn model uses, back to 2019. The
tradeoff: ERCOT overwrites each year's workbook in place rather than
publishing daily, so the keyless archive always lags about a month behind
today -- it cannot replace `ercot_client.py` for up-to-the-day runs, only
extend the backtest window further into the past without needing a key.

**Wind and solar are not available keylessly at weather-zone granularity.**
The public "Hourly Aggregated Wind and Solar Output" archives (MIS report
13424, covering 2023-2025 only) report ERCOT-wide totals with no regional
breakdown. Getting wind/solar split by weather zone (Far West vs. West)
still requires the authenticated public-reports API that `ercot_client.py`
already uses (`download_renewable`). This module does not unlock regional
renewables -- only regional load, further back in time, without a key.
