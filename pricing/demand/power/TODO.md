# Open items on the power component

Mike's model is the chosen power component. Two things are carried over from
the variants removed in this cleanup (recoverable from git history at `9745169`).

## 1. Geographic footprint does not cover the Waha hub -- DONE

`build_far_west_inputs.py` now dispatches the full 22-county ERCOT Far West
footprint (`TX_COUNTIES`), not the old 4-county `COUNTIES = {"ECTOR", "WARD",
"HOWARD", "SCURRY"}`. `build_net_hourly` asserts the dispatched fleet's
counties are a subset of `TX_COUNTIES` (the load zone's own footprint), so a
narrower-fleet-than-zone regression can't silently come back. New Mexico's
Eddy and Lea counties (outside ERCOT) are covered separately by
`new_mexico_monthly_burn(year)`, straight from EIA-860/923.

**Measured, and left open for a product decision:** the wider footprint's gas
fleet is 25 units / **2,681 MW** across all 22 counties, i.e. *smaller* than
the old 4-county fleet's 30 units / 2,835 MW, not larger. Scurry (outside the
official Far West zone, but in the old `COUNTIES` set) contributed ~155 MW
that the fix correctly drops; the 18 newly-added counties contribute almost
nothing in EIA-860/923 (Pecos: 1 unit, 1.3 MW; the other 17 counties: 0) --
per EIA-860, those counties' installed capacity is overwhelmingly wind, solar
and battery storage, not gas. Nearly the entire fleet (97%) still sits in
Ector (2,063 MW) and Ward (447 MW). This is a real measurement, not a bug. The plan's
assumption that the fleet would roughly double was simply wrong, so the test
that encoded it now pins the measurement instead
(`tests/test_footprint.py::test_the_wider_footprint_does_not_add_gas_capacity`).

**A cross-check says 2,681 MW is about right.** The fleet's
capacity-weighted heat rate is 9.556 MMBtu/MWh, so at 100% capacity factor it
would burn 0.594 Bcf/d. At a 45-50% capacity factor that is 0.27-0.30 Bcf/d,
which against New Mexico's independently measured 0.140 Bcf/d puts the NM
share of Permian power burn at 32-34% -- matching the 34% measured earlier by
a completely different route. The fleet is not obviously missing capacity.

What remains genuinely open: the fleet can serve at most 2,681 MW of a
~7,500 MW zone load, so wind, solar and imports carry the rest, and the model
depends entirely on netting them off correctly. Separately, the keyless
native-load archive and the credentialed API series disagree by ~300 MW sd in
Far West (see README) in a way consistent with behind-the-meter oilfield
generation that EIA-860 does not see. Whether to reach for a non-EIA-860
capacity source is a product call for a human.

NM Permian (Eddy + Lea) burn, via `new_mexico_monthly_burn(2025)`: mean
0.140 Bcf/d (range 0.109-0.189 across months) -- matches the previously
measured ~0.140 Bcf/d / 34% of total Permian power burn.

## 2. Credentials are hardcoded

`ercot_client.py` holds a literal ERCOT username, password and
subscription key. Every sibling fetch script reads them from the environment.
Deferred by decision; rotate at ERCOT and switch to env vars when convenient.
Deleting the file alone does not help — the values are in git history.

## 3. EIA source data is no longer committed

The 93 MB `downloads/` tree (EIA-860 and EIA-923 zips plus their
extracted sheets) was removed. `fetch_eia_bulk.py` downloads them on
demand into the same paths the model already reads.
