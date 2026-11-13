# Pricing

Consolidated data and model sources from Raahul, Christian, Mike, rashedul, and the existing dev power component. This is a source organization change, not a newly calibrated integrated pricing model.

| Folder | Contents |
| --- | --- |
| `supply/` | Saved Permian production series and supply retrieval model/notebook |
| `demand/residential_and_commercial/` | Joint model source and a Residential/Commercial-only saved forecast CSV |
| `demand/industrial/` | Joint model source and an Industrial/Field Use-only saved forecast CSV |
| `demand/power/` | Contributor-separated power model packages with their own data and outputs |
| `net_exports/` | Explicit missing-model status plus a separately labeled capacity-balance reference |
| `net_storage/` | Lead's Permian net storage optimizer, configuration, source, input workbooks, and tests |
| `source_notes/` | Original branch README files |

The four named branches were inspected. Raahul and Christian have only README.md at the recorded snapshots. Mike provides the joint non-power demand model and gas-model package. rashedul provides power and supply notebooks/data. Existing dev power work is included. Existing dev files outside pricing remain unchanged, including storage.

Net storage was added separately on dev in commit `373bf8e`, copying the lead's complete `Net_Storage/` component into `pricing/net_storage/`. The original component remains at the repository root. The source manifest below covers the earlier supply/demand consolidation; the net storage copy has its own Git commit provenance.

`SOURCE_MANIFEST.json` records the exact branch, commit, original path, destination, size, and SHA-256 for every copied file. Repeated destinations from the same source are intentional: joint demand source packages are retained in both sector folders; selected supply and takeaway references are exposed separately. Generated Python bytecode is omitted and listed in the manifest.

For the non-power balance, use the two sector_forecast.csv files and select a scenario column such as base. Do not also sum the preserved joint-model Total rows. Power models and supply vintages overlap and must be selected/reconciled rather than summed. No net exports flow model was found. No missing model or forecast has been invented.

Original model code and saved outputs are preserved byte-for-byte. Their original limitations and assumptions still apply. Commands in original READMEs should run from the corresponding preserved project directory. Supply and demand geographic boundaries, marketed versus dry gas, frequency, vintages, and units must be aligned before producing an integrated price forecast.
