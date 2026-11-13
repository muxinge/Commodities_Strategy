# Supply

- `rashedul/ercot-power-model/`: supply notebook and its saved monthly Permian STEO production series, with retrieval metadata and dependencies. Open the notebook from within this project's directory so its `ercot-power-model` ancestor lookup works. A fresh pull requires your local EIA_API_KEY. No key is included.
- `mike/`: Mike's original EIA supply fetch script and saved STEO CSV. Run from this directory; consult the script's help and environment requirements before refreshing.

These are alternative source snapshots, not additive supply components. The STEO series includes historical estimates and forecasts. It represents marketed production, not dry gas delivered into the local pricing balance. Reconcile geography, processing losses, dates, and units before combining with demand.
