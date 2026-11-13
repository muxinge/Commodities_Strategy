# Supply

Permian marketed gas production from the EIA Short-Term Energy Outlook,
series `NGMPPM`.

| Path | What it is |
|---|---|
| `notebooks/supply.ipynb` | Pulls the STEO series, validates units, converts to Bcf/d, checks for gaps, charts it, writes the export |
| `data/processed/permian_supply_monthly.csv` | Saved monthly series |
| `data/processed/permian_supply_monthly.metadata.json` | Retrieval time and source, no credentials |

## Running it

Needs an EIA API key. Either set `EIA_API_KEY` in the environment, or put
`EIA_API_KEY=your_key` in a `.env` file in this directory — `.env` is
git-ignored and no key is committed.

```bash
pip install -r requirements.txt
jupyter lab notebooks/supply.ipynb
```

The notebook locates this directory by its layout (a folder containing both
`notebooks/` and `data/`), so it works whether Jupyter starts in the repo
root, here, or in `notebooks/`.

## Caveats before using the numbers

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
