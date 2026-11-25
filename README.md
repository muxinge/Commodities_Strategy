# A Permian gas balance, a Waha price, and one calendar spread

This repo forecasts the Permian natural-gas balance, prices Waha off that
balance, and sizes a Waha-versus-Henry-Hub basis calendar spread on the view.
Two halves, joined at one file.

**`pricing/` — the fundamental model.** Component forecasts that sum to a
physical identity:

```
pipeline supply = local demand + net exports + net storage   (net storage positive for injection)
```

Every term is pipeline gas. `pipeline supply` is marketed production less
lease and plant fuel, shrunk to dry: the fuel burns at the wellhead and inside
the processing plant, so it never reaches a pipeline and is not demand either.
`local demand` is pipeline deliveries only — residential, commercial,
industrial and power burn.

Every component writes the same nine scenarios over the same horizon —
balance-of-month, six forward months and fourteen days, so 21 periods × 9
scenarios = 189 rows — through the shared contract in `pricing/contract.py`.
`pricing/balance.py` reads those files, refuses to assemble components that
describe different horizons, and lays the identity out one row per period per
scenario. On top sits `pricing/waha_netback/`, which prices Waha as the **dual
of a disposal LP**: Permian gas is associated and arrives whether anyone wants
it or not, so the LP routes what must leave the basin and the shadow price on
the disposal constraint is the basis.

**`trading/` — sizing, limits, and a decision record.** Signal, risk sizing
against dollar loss budgets, a recommendation card a human has to approve, a
paper ledger, and an evaluation of the trading policy. **It does not
forecast.** It reads the pricing model's published output through
`trading/pricing_bridge.py`; the duplicate forecaster it shipped with was
deleted, and `trading/INTEGRATION.md` is the record of what went and why.

**Looking for the numbers? [`METRICS.md`](METRICS.md).** Every component's
measured performance in one place — the price model's correlation and MAE with
the benchmarks that beat it, forecast accuracy by horizon for the three
components that have one, which figures are safe to screenshot and which
committed artefacts are stale. Each figure there was recomputed from a file or
a command rather than copied from prose, and it names the places in this repo
that still print a superseded number.

Next pages: [`METRICS.md`](METRICS.md) for results,
[`pricing/README.md`](pricing/README.md) and
[`trading/README.md`](trading/README.md) for method, then the component README
under each folder.

## Install: one environment, one requirements file

```bash
cd /path/to/Commodities_Strategy
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Python **3.12.2** is what this is run on. Nothing pins it; the source needs at
least 3.10 for its pervasive `X | None` unions. There is one `requirements.txt`
and one `.venv`, both at the root — the package list and what needs each entry
is at the bottom of this page.

**The input data is committed.** There is nothing to fetch, no key to obtain
and no account to open: the install above plus the commands below are all a
reader needs. Repo-root [`data/`](data/) holds 27 MB of hand-pulled Bloomberg
workbooks — Waha basis, Houston Ship Channel, Katy, El Paso San Juan, Henry Hub
outrights, and the dropped BWAHM/NG print history — and the EIA-860/923
archives, Railroad Commission G-3 PDFs and NAGF drops each sit beside the
component that reads them. The `.git` directory is 305 MB as a direct
consequence.

`data/` is at the ROOT, not under `pricing/`, because both halves read it:
`data/ngz` (Henry Hub monthly settles) is read by
`pricing/waha_netback/src/curves.py` and by `trading/pricing_bridge.py`, and
the root-level dashboard prices off both. `pricing/market_data/` was merged
into it on 2026-11-24, so there is one market-data location rather than two.

### AMPL, for the two components that solve something

`pricing/net-storage` solves a storage LP and `pricing/waha_netback` publishes
the **dual** of a disposal LP as its price. Both reach the solver through the
`amplpy` bindings, and `pip install -r requirements.txt` covers it: `amplpy`
does not pull a solver in by itself, so `ampl-module-base` and
`ampl-module-highs` are named in that file and
`pricing/waha_netback/tests/test_solver.py` asserts they stay named. **No
environment variables, no separate AMPL install, no registration.** The bundled
licence is AMPL's free Demo tier, with maintenance through 2027-01-31.

`pricing/optimization/` used to need an AMPL binary and a HiGHS executable on
`PATH`, which was the only such requirement in the repo. It was deleted: it fed
nothing, its own `VALIDATION.json` recorded `production_runs: 0`, and the one
optimisation that reached production is `waha_netback`, where the LP dual is the
published price.

## Run it: there is no orchestrator, so here is the order

No script runs the pipeline end to end. These are the real commands, in
dependency order. Each component's working directory matters — several of them
import the shared contract as a bare `from contract import ...`, which resolves
only from the directory shown — so every step below is wrapped in a subshell
and runs as written from the repo root.

```bash
# 1. Supply -- STEO ingestion, dry gas with marketed published beside it.
#    Read "pricing/runs/ is assembled by hand" below before overwriting supply.csv.
(cd pricing/supply && ../../.venv/bin/python forecast.py --out ../runs/supply.csv)
(cd pricing/supply && ../../.venv/bin/python publish.py)            # optional: chart + summary.json

# 2. Residential, Commercial, Industrial, Field Use
(cd "pricing/demand/res&comm+industrial/model" \
    && PYTHONPATH=. ../../../../.venv/bin/python -m permian forecast)   # writes output/permian_demand_contract.csv
(cd "pricing/demand/res&comm+industrial" && ../../../.venv/bin/python publish.py)

# 3. Power burn -- unpack the committed EIA archives once, then forecast
(cd pricing/demand/power && ../../../.venv/bin/python fetch_eia_bulk.py)  # extracts from the committed zips
(cd pricing/demand/power && ../../../.venv/bin/python forecast.py)        # PRINTS the forecast; writes nothing
(cd pricing/demand/power && ../../../.venv/bin/python publish.py)         # chart + summary.json, calibration="observed"

# 4. Net storage -- G-3 report history, the scorecard, then the LP
(cd pricing/net-storage \
    && ../../.venv/bin/python src/refresh.py data_cache/reports runs/history --offline \
    && ../../.venv/bin/python src/report.py runs/history/facility_history.csv --output runs/report \
    && ../../.venv/bin/python src/forecast.py runs/history/facility_history.csv runs/forecast)

# 5. Net exports -- dispatch against measured takeaway capacity
(cd pricing/net_exports && ../../.venv/bin/python src/forecast.py \
    --inputs ../runs --out ../runs --source-vintage 2026-11-20 --nagf-exports 19.471)

# 6. The balance identity, both ways
(cd pricing && ../.venv/bin/python balance.py runs/supply.csv runs/demand.csv \
    runs/power_observed.csv runs/net_storage.csv --out runs/balance.csv)

# 7. The dashboard -- one self-contained file, no server
.venv/bin/python dashboard/build.py                                 # rewrites dashboard/index.html

# 8. The trading system -- one command runs all nine steps
(cd trading/waha_spread_system && ../../.venv/bin/python -m src.step08_validation)
```

`--offline` on step 4 reads only the 92 G-3 PDFs already committed under
`data_cache/reports` and touches no network; drop it to refresh the series.
`--source-vintage` on step 5 is the NAGF drop's own `as_of`, never the run
date: `contract.require_fresh` reads that field, so a run date there reports a
months-old manual export as fresh.

**`pricing/waha_netback` has no CLI.** `src/publish.py` exposes
`run(out, today, source_vintage)` and defines no `__main__` and no argparse.
The only caller is its own test suite. The published output it would write is
committed at `pricing/waha_netback/runs/forecast/`, which is what the dashboard
and `trading/pricing_bridge.py` read.

### `pricing/runs/` is assembled by hand, and nothing can write all of it

`pricing/runs/` is the hand-off directory that `balance.py`, `net_exports` and
`waha_netback` all read. **No script populates it, it is not committed, and it
does not have one agreed shape.** What is actually true today:

- Only step 1 above writes into it. **Step 2 does not**: the demand model
  writes `model/output/permian_demand_contract.csv`, and copying that to
  `pricing/runs/demand.csv` is a manual `cp`. **Step 4 does not** either: net
  storage writes `net_storage_contract.csv` into its own `runs/forecast`, and
  that copy is manual too. **And for `power_observed.csv` there is no command
  at any path**: power's `forecast.py` prints to stdout and its `publish.py`
  writes a chart and a `summary.json`, so nothing in the repo emits that file.
- `waha_netback` requires exactly `supply.csv`, `demand.csv`,
  `power_observed.csv`, `net_storage.csv`. `net_exports` used to require seven
  files named after components — `Supply.csv`, `FieldUse.csv` and five more —
  which have never existed here, so its documented command failed on a
  directory holding every component it needed. It now calls
  `balance.resolve_components`, which reads each row's own `component` column
  and asks which file CARRIES a component rather than guessing its filename.
- Every component must have been run **on the same day**, or `balance.assemble`
  raises `components disagree about the period set`: the horizon is anchored on
  `date.today()`.
- There is no `net_exports.csv` in it, so `balance.csv` reports
  `implied_exports` and no `net_exports_discrepancy`.
- It used to carry MARKETED gas in the `Supply` row — 31.201 Bcf/d for 2026-12
  where dry is 23.806 — which overstated egress by 7.4 Bcf/d and made
  `net_exports`' gate fail at 20.2%. **Fixed:** every term is now dry, and
  `waha_netback`'s compensating second `DRY_FACTOR` multiplication was removed
  in the same change. A plain assertion,
  `test_the_published_supply_component_is_dry_gas`, now guards it.
- `Supply` is still not the balance's supply leg. `balance.csv` publishes
  `pipeline_supply = Supply − FieldUse × DRY_FACTOR` beside it, and that is
  the column the identity closes on — 22.907 Bcf/d for 2026-12 base against a
  `Supply` of 23.806, leaving `implied_exports` at 22.489 Bcf/d.

## Test it: one suite at a time, because the root collection is broken

`.venv/bin/python -m pytest` at the repo root **does not work**. It stops with
**21 collection errors** (12 if `--ignore=bin`), caused by duplicate test-module
basenames — `test_forecast.py`, `test_publish.py`, `test_backtest.py`,
`test_contract_output.py` — and duplicate top-level module names colliding
under pytest's prepend import mode. There is no root `conftest.py`, no
`pyproject.toml` and no `pytest.ini`. Even some pairs of component suites
collide, so the suites are run one component at a time:

| command (from the repo root unless noted) | result | time |
| --- | --- | --- |
| `.venv/bin/python -m pytest pricing/tests -q` | 68 passed | 48 s |
| `.venv/bin/python -m pytest pricing/supply/tests -q` | 25 passed | 92 s |
| `.venv/bin/python -m pytest "pricing/demand/res&comm+industrial/tests" -q` | 4 passed | 10 s |
| `cd "pricing/demand/res&comm+industrial/model" && PYTHONPATH=. ../../../../.venv/bin/python -m pytest tests -q` | 29 passed | 17 s |
| `.venv/bin/python -m pytest pricing/demand/power/tests -q` | 103 passed | 112 s |
| `.venv/bin/python -m pytest pricing/net-storage/tests -q` | 233 passed | 78 s |
| `.venv/bin/python -m pytest pricing/net_exports/tests -q -m "not network"` | 234 passed, 9 deselected | 3 s |
| `.venv/bin/python -m pytest pricing/waha_netback/tests -q` | 93 passed | 225 s |
| `.venv/bin/python -m pytest dashboard/tests -q` | 21 passed | 51 s |
| `.venv/bin/python -m pytest trading/tests -q` | 106 passed | 78 s |

**916 tests, every suite green, no xfail.** All ten were re-run on 2026-11-24
after the restructure that moved `pricing/market_data/` into `data/` and
`pricing/dashboard/` to `dashboard/`. The table above was wrong by one before
that: `pricing/waha_netback/tests` is 93, not 92, so the total is 916 and not
the 915 printed here earlier (which itself replaced a 907 taken from a stale
`pricing/tests` count of 60).

A fresh clone still runs. The earlier check — clone to a temp directory, build
a new venv, `pip install -r requirements.txt`, then all ten suites plus the
`net_exports` CLI, the trading pipeline and a dashboard rebuild — was repeated
for what the restructure could have broken: cloned again, confirmed the clone
carries `data/` with all eight Bloomberg folders, `dashboard/`, the committed
`pricing/net-storage/runs/history/facility_history.csv` and
`pricing/demand/power/downloads/{x860,x923}/`, then ran `pricing/net_exports`,
`pricing/waha_netback`, `pricing/net-storage`, `trading` and `dashboard` **from
the clone** and rebuilt `dashboard/index.html` there. The clone's page is
byte-identical to this tree's apart from its `generated_at` stamp.
Drop `-m "not network"` on `pricing/net_exports` to hit the live pipeline
boards. `pytest.mark.slow` is used in the power suite but never registered, so
`-m "not slow"` is unreliable.

## What is in here

| path | what it is | state |
| --- | --- | --- |
| [`pricing/supply/`](pricing/supply/README.md) | EIA STEO ingestion with a revision-error band; publishes `Supply` as dry gas and `SupplyMarketed` beside it | `validated: false` — this is ingestion, not a scored model, and `publish.py` emits the flag saying so |
| [`pricing/demand/res&comm+industrial/`](pricing/demand/res&comm+industrial/README.md) | Residential, Commercial, Industrial, Field Use | `validated: false`. R&C do not beat seasonal-naive, Industrial has no selected driver, and Field Use — ~80% of the component — is mechanically `PLANT_FUEL_RATE × production` |
| [`pricing/demand/power/`](pricing/demand/power/README.md) | ERCOT Far West load regression plus a merit-order capacity factor, plus New Mexico | backtested with an honest scorecard; loses to persistence on one of its two load sources, and its level rests on one scalar fitted on one year |
| [`pricing/net-storage/`](pricing/net-storage/README.md) | Texas and New Mexico working-gas change, from 92 Railroad Commission G-3 reports | `validated: false`, and the hypothesis was **tested and rejected** — see below |
| [`pricing/net_exports/`](pricing/net_exports/README.md) | dispatch bounded by measured takeaway capacity; publishes `utilisation` as the continuous feature | `validated: false` **permanently, by design**: 23 days of measured truth and no prospect of more |
| [`pricing/waha_netback/`](pricing/waha_netback/README.md) | Waha as the dual of the disposal LP | `validated: false`. The optimisation contributes nothing — see below |
| [`dashboard/`](dashboard/) | one self-contained `index.html`, rebuilt by `build.py` | at the ROOT, not under `pricing/`: it presents both halves, the pricing forward fan and the trading risk run. No server, no network; open it by double-click |
| `pricing/contract.py`, `pricing/balance.py` | the nine-scenario output contract, and the identity that sums it | the seam every component writes to |
| [`trading/waha_spread_system/`](trading/waha_spread_system/README.md) | signal → sizing → limits → recommendation card → paper ledger → policy evaluation | `DATA_MODE = "synthetic"`; never evaluated out of sample — see below |
| `trading/pricing_bridge.py` | the only reader of the pricing model's published output | reads; writes nothing |
| `trading/book/trades.csv` | **two real desk trades**, decided 2026-11-23, entry levels pending | real positions. No code reads it |
| [`bin/`](bin/README.md) | the 2026-11-24 cleanup's **recycle bin** — not a source directory, and nothing in it is imported by live code or any test | kept so the removals can be audited and cheaply restored |
| [`data/`](data/) | the project's one market-data location: the Bloomberg monthly-contract folders and the hand-dropped print history | read by `pricing/waha_netback`, `pricing/net-storage`, `trading/pricing_bridge.py` and the dashboard |
| [`METRICS.md`](METRICS.md) | every component's measured performance and benchmarks in one page, plus which figures are slide-safe | the scoreboard; the component READMEs are the method |

`pricing/VALIDATION.md` records what was verified during consolidation and
`pricing/SOURCE_MANIFEST.json` the provenance of every copied file.

## Design decisions

**The balance is a physical identity, so `Supply` is dry gas.** Marketed
production still carries the NGLs extracted before the gas reaches a pipeline,
and pipelines move dry gas. Switching the balance leg from marketed to dry
moved the level by about 24% — 31.1 to 23.7 Bcf/d — which is the size of error
that an unreconciled model will carry indefinitely.

**And field use is not demand — it is a deduction from supply.** Lease fuel
burns at the wellhead and plant fuel inside the processing plant, so neither is
ever pipeline gas. EIA's accounting carries field use as a demand component
against dry production, which is self-consistent but describes a different
quantity and mixes bases: every `FieldUse` input is a WET wellhead measurement
and `Supply` is already dry. So the fuel comes off marketed production
*before* the shrink:

```
pipeline_supply = (marketed − FieldUse) × DRY_FACTOR = Supply − FieldUse × DRY_FACTOR
```

The deduction MOVES across the shrink; it does not go away. Deleting `FieldUse`
from the demand side and leaving `Supply` alone is the tempting wrong
implementation — it keeps gas burned before the plant ever sees it and
overstates 2026-12 egress by `FieldUse × DRY_FACTOR` = 0.900 Bcf/d. Done
correctly the whole effect is `FieldUse × (1 − DRY_FACTOR)` = **+0.279 Bcf/d**,
taking 2026-12 base egress from 22.209 to 22.489 and utilisation from 87.9% to
89.1%. `FieldUse` is still published, as a column of `balance.csv` and of the
demand component; it has simply stopped being a demand term.

**Net exports is both a component and a residual, and `balance.py` publishes
both.** The component dispatches `min(capacity, supply − demand − storage)`;
`implied_exports` is the residual the identity leaves. Neither is preferred,
and their `net_exports_discrepancy` is reported as a third column. The point is
that the residual closes the identity by construction and therefore can never
disagree with it — an independently sourced second number is the only thing
that can catch a component being wrong, and it is exactly how the
marketed-versus-dry error above surfaced.

**One environment, one `requirements.txt`, one `.gitignore`.** Per-component
venvs and seven per-component requirements files were right while the
components were separately pushable folders and wrong the moment one of them
needed a solver: installing AMPL and HiGHS four times over buys nothing, and
the three lists had drifted into partly contradictory pins that nothing
enforced. The only other requirements file in the repo sits inside `bin/`.

**Data is committed, so a fresh clone can rerun everything.** This reverses the
old "fetch at run time, no input data committed" policy, which was enforced by
a bare `data/` rule that matched every data directory at any depth and meant
nobody could run a single component from a clone. What is still ignored is
local environments, caches of things that rebuild, and generated run output.
The 490 blank Bloomberg request templates that used to be ignored were deleted
on 2026-11-24 along with the four `.zip` archives beside them (5.4 MB in all);
the ignore rules remain so that re-extracting a pack cannot re-commit them, and
they are now written as `dir/*` plus negations rather than `dir/` plus
negations — git does not descend into an excluded directory, so the old form
silently dropped the two files it meant to keep.
One force-added exception: `pricing/waha_netback/runs/forecast/` is committed
despite the `runs/` rule, because the dashboard build and the trading bridge
read it.

**Honest gates.** Four components publish `validated: false` and say why in
their own `summary.json`. One had its hypothesis tested and rejected and ships
anyway, with the rejection in the published output. That is deliberate: this
repo publishes what it measured, including when the measurement was
unflattering, because a component that reports a pass it could not compute is
worse than one that reports nothing.

## What the measurements actually say

**Net storage: the hypothesis was rejected and the component still ships.**
Over 18 point-in-time origins and 102 origin-horizon pairs, the
rolling-intrinsic p50 scored **4.87 Bcf change-MAE** against the seasonal
median's **2.90** and a flat zero-change forecast's **3.14**. So `base` now
ships as the seasonal median — a retreat to the better measured estimator, not
a validation of anything, and there is no optimiser in `base` at all.

**The netback optimisation contributes nothing.** Its dual equals
`gulf_coast_price − fitted_spread` in **39 of 39** months, to machine
precision: the LP is a step function of capacity and every month lands in the
same step. Scored over those 39 months the model's level MAE is **$1.091**
against a Waha forward read off a screen at **$0.805**; persistence — last
month's realised average — also beats it at **$0.830**. The published band
contains the realised monthly mean in **5 of 39** months. The component's own
verdict is "wrong shape, not wrong idea", and it is published that way rather
than quietly.

**Net exports could not demonstrate its mechanism, and says so in its own
output.** `reconcile.VALIDATED_REASON` is the component's published sentence:
*"permanently false. There is no measured target series to score against — 23
days of NAGF truth cannot validate a six-month forecast, and 73% of export flow
has no public source at all."* A reconciliation gate stands in place of a
backtest, and the component's README is explicit that it is not one. What a
consumer is meant to read off it is `utilisation`, a continuous feature, rather
than the constrained volume, which has never been non-zero.

**The trading system has never been evaluated out of sample.** `DATA_MODE =
"synthetic"`: the price table every run reads is fabricated practice data, and
nothing in `trading/waha_spread_system/` has traded real money. The forecast it
consumes is a **nowcast, not a forecast** — all 682 forecast rows in its output
were issued after their own decision date, over decisions dated 2023-01 to
2024-12. The systematic shadow policy placed **zero trades** in the test
window at every cost multiplier, so its validation output says `NOT EVALUATED`
rather than printing a block of zeros as a result. The only non-zero book is
the human decision ledger, at **−$1,897.53** over 11 trades, and it is marked
synthetic too. Loss budgets are a stated risk appetite: **3.5%** of $10M
capital per trade, **10.5%** for the book.

**Net exports stops working on 2027-01-04** regardless of the committed data.
`src/nagf.py` sets `MAX_DROP_AGE_DAYS = 45` against a drop dated 2026-11-20,
and the loader raises rather than forecasting from a stale basin. The drop is a
manual terminal export; there is no API, and no free alternative for 73% of
Permian export flow.

## The dependency list, and what needs each entry

`requirements.txt` is the whole list and carries its own reasoning inline.
What each entry is in there for:

| package | what in this repo needs it |
| --- | --- |
| `pandas`, `numpy` | everything. The shared contract is a DataFrame and the balance is a pivot over it |
| `scipy` | the non-power demand model's report statistics |
| `openpyxl`, `xlrd`, `python-calamine` | the committed workbooks. `openpyxl` reads the NAGF drop and the STEO pulls, `xlrd` the legacy BIFF `.xls` behind `pricing/eia_series.py`, and `python-calamine` is listed for the EIA weekly regional `.xls` |
| `pypdf` | the Railroad Commission G-3 reports and flaring tables behind net storage |
| `requests` | the ERCOT load and weather fetches in `pricing/demand/power`. The tariff and pipeline-notice fetches in `pricing/net_exports` use `urllib` from the standard library instead |
| `matplotlib` | every component's published chart |
| `statsmodels`, `plotly` | the non-power demand model's regressions and its HTML report, and nothing else |
| `lxml` | `pd.read_html` in that model's OCD ingestion, and the maintenance-notice parser in `pricing/net_exports` |
| `amplpy` | the disposal LP in `pricing/waha_netback/src/lp.py` and the storage LP in `pricing/net-storage/src/solve.py` |
| `ampl-module-base`, `ampl-module-highs` | the solver itself, which `amplpy` does **not** pull in. Without them the install gives Python bindings and no solver, and the one test that proves this environment can return a dual fails |
| `pytest` | every suite above |

**Why the list is worth reading rather than assuming.** `statsmodels`, `plotly`,
`lxml` and `xlrd` were missing from every per-component list this file
replaced. Their absence meant the non-power demand model's 29 tests reported
*collection errors* rather than failures — so that suite read as absent rather
than broken, and nobody noticed for as long as nobody ran it.
