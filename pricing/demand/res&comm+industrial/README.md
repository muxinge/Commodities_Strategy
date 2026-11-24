# Permian demand — Residential, Commercial, Industrial, Field Use

One model produces all four non-power demand sectors, so it lives in one
folder. It was previously duplicated byte-for-byte into `industrial/` and
`residential_and_commercial/`; those two copies have been merged here.

Power burn is **not** in this model — see `../power/`.

## Outputs

| File | Components |
|---|---|
| `output/industrial_and_field_use.csv` | Industrial, Field Use |
| `output/residential_and_commercial.csv` | Residential, Commercial |

Both are extracted from the model's own saved joint forecast; no new fit was
run when they were split out. Together they are the four sectors, in Bcf/d,
with `base` / `low` / `high` / `warm` / `cold` scenario columns.

**Do not add the joint `Total` row** from `model/output/permian_demand_forecast.csv`
to these sector rows — that double counts.

## Composition — read this before using the numbers

Field Use dominates and is not weather-driven:

| Component | Bcf/d | Share |
|---|---:|---:|
| Field Use | 1.18 | 80% |
| Industrial | 0.26 | 18% |
| Residential | 0.02 | 1% |
| Commercial | 0.02 | 1% |

Field Use is measured RRC lease fuel plus `PLANT_FUEL_RATE × production` — it
is mechanically a fraction of supply, not an independent demand driver. In the
balance `supply = demand + net exports + net storage`, consider deriving it
from the supply forecast rather than carrying it as exogenous demand, or supply
and Field Use can drift inconsistent with each other.

The model's own README is candid about the rest: Residential and Commercial do
not beat a seasonal-naive forecast, and Industrial and Field Use follow
drilling activity rather than weather, with no rig, price or production driver
in the regression.

The Residential/Commercial/Industrial series are EIA **state** deliveries
scaled by an assumed Permian share (`model/permian/config.py`, marked
ASSUMPTION: TX R&C 1.8%, NM 6.5%, Industrial TX 4%, NM 50%).

## Running it

```bash
cd model
pip install -r requirements.txt
python -m permian forecast
```

That regenerates the full joint forecast for all four sectors; re-extract the
two sector files afterwards.
