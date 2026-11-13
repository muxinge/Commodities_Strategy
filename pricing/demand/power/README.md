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
