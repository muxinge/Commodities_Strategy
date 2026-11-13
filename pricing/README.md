# Pricing model

Component models feeding the Waha balance `supply = demand + net exports + net storage`.

| Folder | Contents |
| --- | --- |
| `supply/` | Permian supply — EIA STEO ingestion, two alternative snapshots (`mike/`, `rashedul/`) |
| `demand/permian_demand/` | Residential, Commercial, Industrial and Field Use from one joint model |
| `demand/power/` | ERCOT power burn — `mike/gas-model/` |
| `net-storage/` | Net storage quantity forecast, AMPL rolling-intrinsic optimizer, 83 tests |
| `net_exports/` | **Not done** |

## What changed in the cleanup

- **Net storage**: the duplicate top-level `Net_Storage/` was removed; this is
  the single copy. Its data paths were corrected for the new location.
- **Demand**: the joint Permian demand model had been duplicated byte-for-byte
  into `industrial/` and `residential_and_commercial/`. Merged into
  `demand/permian_demand/`, with both sector forecasts preserved.
- **Power**: four variants reduced to one. `dev_component/` and `raahul/` were
  byte-identical to each other; `rashedul/` predicted load in MW rather than
  gas burn. See `demand/power/README.md`.
- **Source data**: 93 MB of EIA-860/923 workbooks removed from git and replaced
  with `demand/power/mike/gas-model/fetch_eia_bulk.py`, which downloads them
  on demand.
- **Source notes**: removed. Four of the five files were empty
  `# Commodities_Strategy` stubs from branches that never had content; the
  fifth was a stale copy of the old root README.

Everything removed is recoverable from git history at `9745169`.

## Net exports

**Not done**, and it is roughly 95% of the balance. The capacity-balance files
in `net_exports/reference_capacity_balance/` are source references, not a
model.

The intended approach is not to forecast exports directly. In a netback
allocation LP, exports are the decision variable: gas is allocated across
takeaway routes ranked by netback `N = downstream price − tariff − fuel`, each
capped by capacity, with flaring as the backstop that produces negative Waha
prices. What that needs is per-route capacity and downstream prices, not an
exports forecast.

## Before combining components

- Supply vintages and power models overlap — reconcile before summing.
- Do not add the demand model's joint `Total` row to its sector rows.
- Field Use is ~80% of non-power demand and is mechanically a fraction of
  supply; treating it as independent demand risks inconsistency with supply.
- This organization does not establish a calibrated integrated price forecast.

`VALIDATION.md` records what was verified during the original consolidation.
`SOURCE_MANIFEST.json` records source commits, paths and hashes for every
copied file.
