# Supply

Permian gas production from the EIA Short-Term Energy Outlook, series
`NGMPPM`, published to the shared contract as two components: **`Supply`**,
dry gas, and **`SupplyMarketed`**, the wet series as STEO publishes it.

This is an **ingestion layer with a revision-error band, not a scored
model.** It publishes **`validated: false`** — `publish.py` emits the flag
with its reason — because there is nothing here to validate: the forecast
months are EIA's own forecast, not ours, so scoring them would be scoring
EIA's model and nothing in this component would change on the result.

## What this is

| Path | What it is |
| --- | --- |
| `fetch.py` | Downloads the EIA STEO archive workbook for a release, caches it under `.cache/` (gitignored), and extracts a series to a monthly Bcf/d `pd.Series`. Reads each release's `Dates` sheet (`release_metadata`) for its as-of date and history/forecast boundary, and lists the usable Permian-breakout vintages (`permian_vintages`). No API key |
| `forecast.py` | The contract CSV. `base` is the current release's Permian projection; `p05/p25/p75/p95`/`high_production`/`low_production` widen it using `revision_error`'s empirical by-horizon accuracy of past vintages; `warm`/`cold` repeat `base`, since supply has no weather view |
| `publish.py` | The chart and `summary.json`. Also re-measures the known `pricing/runs/supply.csv` defect against the live file, so the stale marketed-gas copy cannot go unnoticed |
| `notebooks/supply.ipynb` | An older exploratory pull through EIA's v2 API, which **does** need `EIA_API_KEY`. A research record, not on the run path, and nothing in the run path reads it |

A live run writes 378 rows: 2 components × 21 periods × 9 scenarios.

## Running it

From the repo root, after the root install (see [`../README.md`](../README.md)):

```bash
cd pricing/supply

# the contract CSV
../../.venv/bin/python forecast.py --out ../runs/supply.csv

# the chart and summary.json
../../.venv/bin/python publish.py --out runs/forecast
```

`--out` is required on `forecast.py`. Both take `--today YYYY-MM-DD` to
override the run date, which is what you want if you are assembling
`pricing/runs/` — every component's day periods have to agree or
`balance.py` refuses to sum them.

The first run downloads every usable STEO vintage, which takes a few minutes;
`.cache/` is warm afterwards.

## Testing it

```bash
.venv/bin/python -m pytest pricing/supply/tests -q     # 25 passed
```

Tests that call `forecast()` need every usable STEO vintage, downloaded once
and cached. They are marked `slow`, but `pytest.mark.slow` is not registered
anywhere in this repo, so `-m "not slow"` is unreliable — expect the full
suite to take about 90 seconds on a warm cache.

## Design decisions

- **The archive workbooks, not the API.** `fetch.py` reads the public STEO
  archive workbooks, so the run path needs no key and no committed secret.
  The notebook that predates it still uses the v2 API and still needs a key;
  it was kept as a research record rather than deleted, and it is not read by
  anything.
- **The Permian series does not go back to 2019.** `NGMPPM` (and `COPRPM`)
  first appear in the **jun24** release; every earlier archive workbook has
  only `NGMPPUS`, `NGMPPAK` and `NGMPPGLF`. Verified by scanning the
  archives: feb24/mar24/apr24/may24 absent, jun24 present at `5atab` row 14.
  That gives **30 usable vintages, jun24 … nov26 inclusive**
  (`fetch.permian_vintages`), and the earliest Permian history obtainable
  from any vintage is **2020-01**, the jun24 workbook's first month. The band
  is fitted on the **29 prior** vintages, because the current release is the
  target rather than an observation — which is the `n=29` a live run prints
  in its `method` string. 30 and 29 are the same measurement counted two
  ways; earlier versions of this file quoted both without saying so.
- **The band is put above `base`, deliberately.** Measured across those 29
  vintages against the current release's own history, the relative error
  `(projected − actual) / actual` is negative at every horizon: p05 runs from
  −5.5% at horizon 1 to −8.8% at horizon 6, and even p95 is barely positive
  (+1.1% at h1, *negative* at h5). STEO has persistently under-projected the
  Permian. So `forecast.py` puts p95 **5.9%–9.7% above** the current
  projection. Whether to shift `base` itself to remove that bias is a
  modelling choice this component does not make — the bias is reported, not
  applied.
- **`base` is therefore not the middle of the band, and is not meant to be.**
  `base` is STEO's own point projection; `p05`…`p95` is the implied
  distribution of the *actual*, `base / (1 + q)`. Because `q` is negative the
  band sits above `base`, and at some horizons even `p25` does. At horizon 5
  the whole band is above `base`, so `low_production` clamps to `base` and
  says so in `method`. **Do not read `base` as the median.**
- **Dry and marketed both ship.** The balance closes on dry gas, because it
  is a physical identity and marketed production still carries the NGLs
  extracted before the gas reaches a pipeline, so `Supply` is
  `marketed × DRY_FACTOR 0.763` — 23.806 Bcf/d for 2026-12 against the
  marketed 31.201. `SupplyMarketed` ships beside it so the conversion is
  visible rather than silent.
- **One fetcher.** A second snapshot, `mike/`, held two files byte-identical
  to copies in `../demand/power/`; all of them are gone. To add a series, put
  its sheet in `_SERIES_SHEET` here rather than re-introducing a fetcher.

### Caveats before using the numbers

- The STEO series mixes historical estimates with EIA's own **forecast**
  months. There is no backtest or accuracy figure attached to it, because
  there is nothing of ours to score.
- Geography is EIA's Permian region definition, spanning Texas and New
  Mexico — wider than any ERCOT-based power model in `../demand/power/`.
  Reconcile geography, processing losses, dates and units before combining
  with demand.
- `DRY_FACTOR = 0.763` comes from EIA's December 2025 figures, where "dry" is
  shale and tight formations within the Permian Basin and "marketed" is the
  geographic Permian region. Different footprints, so the ratio may
  understate dry gas. One named constant, one edit to correct.

## Dependencies

Everything comes from the root `requirements.txt`; there is no
component-level requirements file any more. What this component actually
imports: `pandas`, `numpy`, `openpyxl` (directly, in `fetch.py`, for the STEO
workbooks) and `matplotlib` (for `publish.py`'s chart). The archive download
uses stdlib `urllib`, **not `requests`**. `pytest` for the suite. No solver,
and no API key.
