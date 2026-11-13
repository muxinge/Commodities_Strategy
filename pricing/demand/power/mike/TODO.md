# Open items on the power component

Mike's model is the chosen power component. Two things are carried over from
the variants removed in this cleanup (recoverable from git history at `9745169`).

## 1. Geographic footprint does not cover the Waha hub

`gas-model/build_far_west_inputs.py` currently restricts the gas fleet to:

    COUNTIES = {"ECTOR", "WARD", "HOWARD", "SCURRY"}

This excludes **Pecos** and **Reeves** — the counties the Waha hub and Waha Gas
Storage physically sit in — as well as Winkler (Keystone storage), Midland,
Loving, Culberson and Crane.

The removed `dev_component` used the full ERCOT Far West footprint:

    Andrews Borden Brewster Crane Crockett Culberson Dawson Ector Glasscock
    Howard "Jeff Davis" Loving Martin Midland Pecos Presidio Reagan Reeves
    Terrell Upton Ward Winkler

There is also an internal mismatch to fix at the same time: the model takes
**zone-wide** Far West load and subtracts zone-wide wind and solar, then
dispatches only the 4-county fleet against that residual.

Neither footprint covers New Mexico — Eddy and Lea are outside ERCOT entirely,
so Permian power burn there needs a separate source.

## 2. Credentials are hardcoded

`gas-model/ercot_client.py` holds a literal ERCOT username, password and
subscription key. Every sibling fetch script reads them from the environment.
Deferred by decision; rotate at ERCOT and switch to env vars when convenient.
Deleting the file alone does not help — the values are in git history.

## 3. EIA source data is no longer committed

The 93 MB `gas-model/downloads/` tree (EIA-860 and EIA-923 zips plus their
extracted sheets) was removed. `gas-model/fetch_eia_bulk.py` downloads them on
demand into the same paths the model already reads.
