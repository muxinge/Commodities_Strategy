# Pricing model

Consolidated model sources and data for the pricing project.

| Folder | Contents |
| --- | --- |
| `supply/` | Permian supply data, model code and notebook |
| `demand/residential_and_commercial/` | Residential and commercial demand data and source model |
| `demand/industrial/` | Industrial demand data and source model, with Field Use separately identified |
| `demand/power/` | Complete power components from dev, Mike and rashedul, including data and saved outputs |
| `net_storage/` | Combined storage and net storage components: lead optimizer, input data, configuration and tests, plus the original storage model in `storage/` |
| `net_exports/` | **Not done** |
| `source_notes/` | Contributor branch notes |

## Storage

The lead Net_Storage component is in `net_storage/`. The original storage component, including its model, public-data loader, examples, templates and tests, is in `net_storage/storage/`. Both components are together under one folder. Their separate model assumptions are preserved.

## Power

All collected power model packages are in `demand/power/`, grouped by source to preserve their code, data and outputs.

## Net exports

**Net exports is not done.** Any capacity-balance files retained in `net_exports/reference_capacity_balance/` are source references, not a completed net exports model.

## Source and usage notes

`SOURCE_MANIFEST.json` records the earlier supply and demand consolidation, including source commits, paths and file hashes. Net storage and the subsequent storage folder move are recorded in Git history. Raahul and Christian had only README files at the inspected branch snapshots.

The joint non-power demand source is preserved in both sector folders. Use the sector forecast CSVs and do not double-count their joint Total rows. Power models and supply vintages overlap and must be reconciled before combining forecasts. Run each original model from its preserved project directory. This organization does not establish a calibrated integrated price forecast.
