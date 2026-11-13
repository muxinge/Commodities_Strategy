# Supply

Permian marketed gas production from the EIA Short-Term Energy Outlook,
series `NGMPPM`, fetched at run time — no data is committed to this repo.

| Path | What it is |
|---|---|
| `fetch.py` | Run-time fetcher: downloads the EIA STEO archive workbook for a release, caches it under `.cache/` (git-ignored), and extracts a series to a monthly Bcf/d (or native-unit) `pd.Series`. Also reads each release's `Dates` sheet (`release_metadata`) for its as-of date and history/forecast boundary, and lists the usable Permian-breakout vintages (`permian_vintages`). No API key needed. |
| `forecast.py` | Supply's forecast, conforming to `pricing/contract.py`: `base` is the current STEO release's Permian projection (Bcf/d); `p05/p25/p75/p95`/`high_production`/`low_production` widen it using `revision_error`'s empirical, by-horizon accuracy of past vintages; `warm`/`cold` repeat `base` since supply has no weather view. Run as `python -m forecast --out <path>` from this directory. |
| `tests/test_fetch.py` | Tests for `fetch.py`, run with `python -m pytest pricing/supply/tests/test_fetch.py -v` |
| `tests/test_forecast.py` | Tests for `forecast.py`, run with `python -m pytest pricing/supply/tests/test_forecast.py -v`. Tests that call `forecast()` are marked `slow` (they need every usable STEO vintage, downloaded once and cached); run `-m "not slow"` to skip them. |
| `notebooks/supply.ipynb` | Older exploratory pull via the EIA v2 API (needs `EIA_API_KEY`); kept as a research record, not part of the run path |

## Running it

```python
from fetch import steo_series, MARKETED_GAS

series = steo_series(MARKETED_GAS)          # current STEO release, Bcf/d
series = steo_series(MARKETED_GAS, release="jul25")   # a specific past vintage
```

`steo_release(mon_yy)` returns every known series from one release's
workbook as series x month. No API key or committed data file is needed;
the archive workbook is downloaded from EIA's public archive and cached
under `.cache/`.

### The notebook (research record only)

`notebooks/supply.ipynb` predates `fetch.py` and pulls the same series via
EIA's v2 API, which does need an API key. Either set `EIA_API_KEY` in the
environment, or put `EIA_API_KEY=your_key` in a `.env` file in this
directory — `.env` is git-ignored and no key is committed.

```bash
pip install -r requirements.txt
jupyter lab notebooks/supply.ipynb
```

The notebook locates this directory by its layout (a folder containing both
`notebooks/` and `fetch.py`), so it works whether Jupyter starts in the repo
root, here, or in `notebooks/`. It writes its CSV into a `data/processed/`
directory it creates itself — that directory is no longer committed. The
notebook is not read by `fetch.py` or anything else in the run path.

## Caveats before using the numbers

- **The Permian series does not go back to 2019.** `NGMPPM` (and `COPRPM`)
  first appear in the **jun24** release; every earlier archive workbook has
  only `NGMPPUS`, `NGMPPAK` and `NGMPPGLF`. Verified by scanning the
  archives: feb24/mar24/apr24/may24 → absent, jun24 → present at `5atab`
  row 14. So there are **30 usable vintages (jun24 … nov26)**, and the
  earliest Permian history obtainable from any vintage is **2020-01** (the
  jun24 workbook's first month). Each release spans 72 months; the current
  release alone starts at 2022-01.

- **STEO has persistently under-projected the Permian.** Measured across
  all 29 prior vintages against the current release's own history, the
  relative error `(projected - actual) / actual` is negative at every
  horizon: p05 runs from -5.5% at horizon 1 to -8.8% at horizon 6, and even
  p95 is barely positive (+1.1% at h1, *negative* at h5). Production has
  outgrown successive forecasts. `forecast.py` therefore puts its band
  **above** base: p95 sits 5.9%-9.7% above the current projection.
  Whether to shift `base` itself to remove that bias is a modelling choice
  this component does not make - the bias is reported, not applied.

- **`base` is not the middle of the band, and it is not meant to be.**
  `base` is STEO's own point projection; `p05`..`p95` is the implied
  distribution of the *actual*, `base / (1 + q)`. Because `q` is negative,
  the band sits above `base`, and at some horizons even `p25` does. At
  horizon 5 the whole band is above `base`, so `low_production` clamps to
  `base` and its `method` string says so. Do not read `base` as the median.

- The STEO series mixes historical estimates with EIA's own **forecast**
  months. It is an ingestion layer, not a model of ours — there is no
  backtest or accuracy figure attached to it.
- It is **marketed** production, not dry gas delivered into the local pricing
  balance. Reconcile geography, processing losses, dates and units before
  combining with demand.
- Geography is EIA's Permian region definition, which spans Texas and New
  Mexico — wider than any ERCOT-based power model in `../demand/power/`.

## What was removed

A second snapshot, `mike/`, held only two files and both were byte-identical
to copies already inside `../demand/power/` (`fetch_eia_permian.py` and
`data/eia_permian_steo.csv`). It was deleted as a pure duplicate. That script
pulls four STEO series rather than one, so if the extra series are wanted
later, take it from the power folder rather than re-adding a copy here.
