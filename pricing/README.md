# Pricing model

Component forecasts feeding the Waha balance

    supply = local demand + net exports + net storage

with net storage positive for injection, so storage behaves as demand.

## The shared layer

| File | What |
| --- | --- |
| `contract.py` | The output contract every component writes to: nine scenarios, one horizon, Bcf/d, plus a validator that refuses anything else |
| `eia_series.py` | EIA state gas series (`n3010`/`n3020`/`n3035`/`n3045`) from the public dnav workbooks — **no API key** |
| `balance.py` | Reads the component contract files, refuses to sum mismatched horizons, reports `local_demand` and `implied_exports`, cross-checks PowerBurn against EIA `n3045` |
| [`optimization/integrated/`](optimization/integrated/README.md) | Joint daily allocation exercise: production, field use, procurement, power dispatch and storage, with shared commitments and cost-tail risk; requires verified operating/economic inputs |
| `requirements.txt` | What the shared layer needs. Each component keeps its own. |

### The contract

One long-format CSV per component. Core columns: `component, period,
period_type, scenario, value, node, issued_at, source_vintage, method`.
Components may append their own columns after these.

- **Horizon:** 1 balance-of-month + 6 forward months + 14 days = 21 periods.
- **Units:** always Bcf/d.
- **Scenarios:** `base, p05, p25, p75, p95, warm, cold, high_production,
  low_production`. A component with no view on a scenario repeats `base`
  and says so in `method` rather than inventing spread.
- **Sign:** `NetStorage` positive = injection. Everything else positive =
  volume of that thing.

Verified on real output: all six implemented components emit the identical
21-period set.

## Components

| Folder | Emits | State |
| --- | --- | --- |
| `supply/` | `Supply` | STEO at run time, no key; band from 29 vintages' revision error |
| `demand/res&comm+industrial/` | `Residential`, `Commercial`, `Industrial`, `FieldUse` | Automated, backtested, 29 tests |
| `demand/power/` | `PowerBurn` | 22 Far West counties + NM Eddy/Lea; keyless load 2019–2026 |
| `net-storage/` | `NetStorage` | AMPL rolling-intrinsic, 93 tests, **unvalidated** pending the Bloomberg strip |
| `net_exports/` | — | **Not done**, and roughly 95% of the balance |

## Data policy

1. **Fetch at run time.** No input data committed.
2. **Cache only when you have to**, into a git-ignored `.cache/`: when the
   source is slow or rate-limited, or when the content is immutable history.
3. **Manual drop for Bloomberg only**, because no API reaches it from a
   server. A stale drop fails the run rather than being used.
4. Every row carries `source_vintage`, so the age of each input is visible
   in the output rather than inferred.

**No EIA or ERCOT API key is required anywhere.** STEO comes from the public
archive workbooks, state series from the dnav workbooks, and ERCOT hourly
load by weather zone from the public Native Load archive.

## Before combining components

- **Net exports is not forecast.** `implied_exports` in `balance.py` is the
  residual the identity leaves — a diagnostic to compare against the
  exports member's own number, not an input.
- **Field Use is ~80% of non-power demand and is built from production**, so
  treating it as independent demand risks inconsistency with supply. Its
  production regressor correlates 0.992 with it in levels.
- **Net storage's scenario band is degenerate** in the near months: the LP
  is bang-bang at the rate cap, so p05 = base = p95. Do not read it as
  uncertainty.
- **Supply's `base` is not its band's median.** STEO under-projects the
  Permian, so the band sits above `base` by construction.
- This organization does not establish a calibrated integrated price
  forecast.

`VALIDATION.md` records what was verified during the original
consolidation. `SOURCE_MANIFEST.json` records source commits, paths and
hashes for every copied file. Everything removed in the cleanup is
recoverable from git history at `9745169`.
