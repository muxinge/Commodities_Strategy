# Pricing model

Component forecasts feeding the Waha balance

    supply = local demand + net exports + net storage

with net storage positive for injection, so storage behaves as demand.

## The shared layer

| File | What |
| --- | --- |
| `contract.py` | The output contract every component writes to: nine scenarios, one horizon, Bcf/d, plus a validator that refuses anything else |
| `eia_series.py` | EIA state gas series (`n3010`/`n3020`/`n3035`/`n3045`) from the public dnav workbooks — **no API key** |
| `balance.py` | Reads the component contract files, refuses to sum mismatched horizons, reports `local_demand`, `implied_exports` and — when a NetExports file is present — `net_exports_discrepancy`, cross-checks PowerBurn against EIA `n3045` |
| `balance_history.py` | The observed monthly balance, assembled from the components, with per-column provenance and the contaminated inputs named. Called `balance_history` and not `history` because `net-storage` already has a `history.py` |
| `hardcoded_quantities.py` | Source-text guard: fails on a float constant standing in for a quantity a component publishes, and on a shared module whose name shadows a component's |
| [`optimization/integrated/`](optimization/integrated/README.md) | Joint daily allocation exercise: production, field use, procurement, power dispatch and storage, with shared commitments and cost-tail risk; requires verified operating/economic inputs |
| [`dashboard/`](dashboard/) | One self-contained `index.html` — calendar-spread builder, payoff slider and the egress staircase. No server, no network; open it by double-click |
| `requirements.txt` | What the shared layer needs. Each component keeps its own. |

### The contract

One long-format CSV per component. Core columns: `component, period,
period_type, scenario, value, node, issued_at, source_vintage, method`.
Components may append their own columns after these.

- **Horizon:** 1 balance-of-month + 6 forward months + 14 days = 21 periods.
- **Units:** Bcf/d for every quantity component. The two price components,
  `WahaPrice` and `WahaBasis`, are **$/MMBtu** — which is why they carry
  their own entries in `MAGNITUDE`: `validate` *skips* a component it has no
  band for, so a price emitted where a volume was meant would otherwise
  assemble in silence.
- **Scenarios:** `base, p05, p25, p75, p95, warm, cold, high_production,
  low_production`. A component with no view on a scenario repeats `base`
  and says so in `method` rather than inventing spread.
- **Sign:** `NetStorage` positive = injection. Everything else positive =
  volume of that thing.

Verified on real output: all six quantity components emit the identical
21-period set. The two Waha price components take the same horizon from
`contract.periods`, and now also on a live run — `pricing/waha_price/src/publish.py`
is a CLI (`--out`, `--source-vintage`, `--today`, `--paths`, `--seed`) that
writes `waha_price.csv`, `waha_price_paths.csv`, `monte_carlo.png` and
`summary.json`, and a run has produced 378 contract rows over the same
21 periods (2 components × 21 periods × 9 scenarios).

## Components

| Folder | Emits | State |
| --- | --- | --- |
| `supply/` | `Supply` (dry), `SupplyMarketed` (wet) | STEO at run time, no key; band from 29 vintages' revision error |
| `demand/res&comm+industrial/` | `Residential`, `Commercial`, `Industrial`, `FieldUse` | Automated, backtested, 29 tests |
| `demand/power/` | `PowerBurn` | 22 Far West counties + NM Eddy/Lea; keyless load 2019–2026 |
| `net-storage/` | `NetStorage` | AMPL rolling-intrinsic, 93 tests, **unvalidated** pending the Bloomberg strip |
| `net_exports/` | `NetExports` | Capacity-constrained dispatch, 109 tests, **`validated: false` permanently** — 23 days of measured truth, and the congestion mechanism could not be demonstrated |
| `waha_price/` | `WahaPrice`, `WahaBasis` (**$/MMBtu**) | Layer 2, and the end of the pricing model. Utilisation → congestion frequency → realised binding share → basis; Henry Hub is never modelled, only taken from the forward curve. 162 tests, **`validated: false` — no demonstrated forecasting skill.** Out of sample, point-in-time over 51 origin-horizon pairs: correlation with realised price **+0.06**, **R² −0.41**, RMSE **$3.24** against the series' own sd of **$2.76**. A flat line at the model's own mean scores $2.26 and beats it. The MAE wins over persistence and a seasonal naive are an artefact of emitting a near-constant level (sd $1.25 against realised $2.76) against benchmarks that are poor at long horizons on a seasonal series. What the component does deliver is measurement: a capacity series, a GOR-derived shut-in floor, and an honest gate. |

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

- **`Supply` is DRY gas, not marketed.** It changed basis — a ~24% level
  change, 31.1 → 23.7 Bcf/d — because the balance is a physical identity and
  marketed production still carries the NGLs extracted before the gas reaches
  a pipeline. The wet series ships beside it as `SupplyMarketed`. Any run
  output older than this change carries marketed gas in the `Supply` column.
- **Net exports is now a component, and `implied_exports` is still a
  residual.** `pricing/net_exports/` dispatches `min(capacity, supply_dry −
  local_demand − net_storage)` and emits `NetExports`; `balance.py` reports
  both numbers and their `net_exports_discrepancy`, and prefers neither. The
  residual closes the identity by construction and so can never disagree with
  it — which is why the second, independently sourced number exists, and how
  the marketed-versus-dry supply error above was caught.
- **Net exports is `validated: false`, permanently**, and its reconciliation
  gate is not a backtest. Read `net_exports/README.md` before using it: the
  capacity-congestion mechanism it was built to feed could not be
  demonstrated, and that is published rather than buried.
- **Field Use is ~80% of non-power demand and is built from production**, so
  treating it as independent demand risks inconsistency with supply. Its
  production regressor correlates 0.992 with it in levels.
- **Net storage's scenario band is degenerate** in the near months: the LP
  is bang-bang at the rate cap, so p05 = base = p95. Do not read it as
  uncertainty.
- **Waha price is `validated: false`, and its gate passing is not evidence.**
  Read `waha_price/README.md` first. Coverage scores 18/25 for the shipped
  model, the same 18/25 for the independent-day fan it was rebuilt to
  replace, and **21/25 for the seasonless `q` that is known wrong** — the
  statistic rewards vagueness and ranks a rejected model above this one.
  Three further things a consumer has to know: the p05–p95 band is **frozen
  at $3.82 above 87% utilisation**, where the live forecast runs, so the
  named scenarios collapse onto `base` up there; no path can print worse
  than **−$5.90**, the worst month observed, because the tail is 25
  bootstrapped residuals; and no edge over the forward curve has been
  demonstrated at any horizon.
- **Supply's `base` is not its band's median.** STEO under-projects the
  Permian, so the band sits above `base` by construction.
- This organization does not establish a calibrated integrated price
  forecast.

`VALIDATION.md` records what was verified during the original
consolidation. `SOURCE_MANIFEST.json` records source commits, paths and
hashes for every copied file. Everything removed in the cleanup is
recoverable from git history at `9745169`.
