# Permian demand — Residential, Commercial, Industrial, Field Use

One model produces all four of these series, so it lives in one folder. Power
burn is **not** here — see [`../power/`](../power/README.md).

**Three of the four are demand; Field Use is not.** Residential, Commercial
and Industrial are pipeline deliveries. Field Use is lease fuel burned at the
wellhead and plant fuel burned inside the processing plant, so it never
reaches a pipeline: `pricing/balance.py` deducts it from marketed production
before the marketed-to-dry shrink rather than subtracting it as demand. This
component still publishes all four — the balance uses them on opposite sides
of the identity.

**`validated: false`.** Residential and Commercial do not beat a
seasonal-naive forecast; Industrial has no regressor that explains it; and
Field Use, which is ~80% of what this component publishes, is mechanically a
fraction of supply rather than an independent demand driver. Read *Design
decisions* before using a number.

## What this is

A thin publishing wrapper around the model in
[`model/`](model/README.md), which does the fitting and owns its own README.

| Path | What |
| --- | --- |
| [`model/`](model/README.md) | The forecast model: history, regression, ensemble, backtest, HTML report, and the `python -m permian` CLI |
| `publish.py` | Charts and summarises the already-published contract rows, into `runs/forecast/rci_fielduse.png` and `runs/forecast/summary.json`. Every number in those is measured at run time from the contract file and the model's own history — none is written down |
| `output/industrial_and_field_use.csv` | Industrial + Field Use, extracted from the model's saved joint forecast |
| `output/residential_and_commercial.csv` | Residential + Commercial, same extraction |
| `tests/` | 4 tests on this wrapper; the model's own 29 live in `model/tests/` |

The two `output/` files are extracted from the model's own saved joint
forecast; no new fit was run when they were split out. Together they are the
four sectors, in Bcf/d, with `base` / `low` / `high` / `warm` / `cold`
columns.

**Do not add the joint `Total` row** from
`model/output/permian_demand_forecast.csv` to these sector rows — that double
counts.

## Running it

From the repo root, after the root install (see
[`../../README.md`](../../README.md)):

```bash
# the model: fit, backtest and forecast all four sectors
cd "pricing/demand/res&comm+industrial/model"
PYTHONPATH=. ../../../../.venv/bin/python -m permian forecast

# the chart and summary.json
cd "pricing/demand/res&comm+industrial"
../../../.venv/bin/python publish.py --out runs/forecast --contract ../../runs/demand.csv
```

`PYTHONPATH=.` is required: the `permian` package is imported by name from
inside `model/`. `permian forecast` takes a few minutes and rewrites
`model/output/`, which is committed. Re-extract the two sector files
afterwards.

**Nothing copies the model's contract CSV to `pricing/runs/demand.csv`.**
That step is manual and no command exists for it. The model writes
`model/output/permian_demand_contract.csv`; `publish.py` defaults to reading
`pricing/runs/demand.csv`, which somebody put there by hand. That is a real
gap, named here rather than hidden.

## Testing it

```bash
# this wrapper
.venv/bin/python -m pytest "pricing/demand/res&comm+industrial/tests" -q     # 4 passed

# the model
cd "pricing/demand/res&comm+industrial/model"
PYTHONPATH=. ../../../../.venv/bin/python -m pytest tests -q                 # 29 passed
```

The model's suite must be run from `model/` with `PYTHONPATH=.`, for the same
import reason as the CLI.

Those 29 tests reported **collection errors rather than failures** until
`statsmodels`, `plotly` and `lxml` were added to the root `requirements.txt`
in this cleanup — so the suite read as absent rather than broken. See
*Dependencies*.

## Design decisions

### Field Use dominates and is not weather-driven

| Component | Bcf/d | Share |
| --- | ---: | ---: |
| Field Use | 1.18 | 80% |
| Industrial | 0.26 | 18% |
| Residential | 0.02 | 1% |
| Commercial | 0.02 | 1% |

A live `publish.py` run reports field use at **79.7%** of what this component
publishes. Those shares are of the component, not of basin demand: the
balance counts only the other three as demand, and the demand side of the
identity is dominated by power burn, not by anything here.

Field Use is measured RRC lease fuel plus `PLANT_FUEL_RATE × production` — it
is mechanically a fraction of supply. Over the 80 overlapping months 2020-01
to 2026-08 the two correlate **0.992 in levels** and 0.795 in monthly change.

This README used to recommend deriving it from the supply forecast rather
than carrying it as exogenous demand. **That has been acted on, from the
other end:** the balance no longer treats it as demand at all. It is a
deduction from marketed production, taken before the marketed-to-dry shrink
because every input here is a WET wellhead or plant measurement while the
supply component is already dry:

```
pipeline_supply = (marketed − Field Use) × DRY_FACTOR
```

It is still forecast here rather than derived from supply, so the 0.992
correlation remains the thing to watch — but it can no longer drift
inconsistent with supply by sitting on the wrong side of the identity.

### The shares are assumptions, and they are labelled as such

The Residential/Commercial/Industrial series are EIA **state** deliveries
scaled by an assumed Permian share, in `model/permian/config.py` and marked
`ASSUMPTION`: TX R&C 1.8%, NM 6.5%, Industrial TX 4%, NM 50%. The model's
backtest scores against its own scaled history, **so it cannot detect a wrong
share assumption** — a limit the model README states too.

### What the model is candid about

Residential and Commercial do not beat a seasonal-naive forecast, though they
are about 2% of demand. Industrial and Field Use follow drilling activity
rather than weather, and Industrial has **no regressor that explains it**:
tested against both HDD and Permian production on the longest sample
obtainable, both stay inside noise. The model falls back to month-of-year +
trend only. See [`model/README.md`](model/README.md) for the measurements.

### One model, one folder

This component was previously duplicated byte-for-byte into `industrial/` and
`residential_and_commercial/`; those two copies were merged here. The

## Dependencies

Everything from the root `requirements.txt`; the per-component requirements
files were removed in this cleanup. This component is the **only** place in
`pricing/` that needs **`statsmodels`** (the regressions and AR(1) errors),
**`plotly`** (the HTML reports), **`scipy`** (`permian/report.py`) and
**`lxml`** (the `pandas.read_html` engine for the NM OCD tables). Beyond those:
`pandas`, `numpy`, `openpyxl` for the XLSX outputs, and `matplotlib` for
`publish.py`'s chart. EIA and Open-Meteo are fetched with stdlib `urllib`, not
`requests`.

`statsmodels`, `plotly` and `lxml` were missing from every installed list
before this cleanup, which is why the model's 29 tests could not be collected.
They are in the root file now, with a note saying why.
