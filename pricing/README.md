# Pricing model

Component forecasts feeding the Waha balance

    pipeline supply = local demand + net exports + net storage

with net storage positive for injection, so storage behaves as demand. Every
term is pipeline gas: `pipeline supply` is marketed production less lease and
plant fuel, shrunk to dry, and `local demand` is pipeline deliveries only
(R/C/I plus power burn). Field use burns at the wellhead and in the plant, so
it is a deduction from supply rather than a demand component — see **Design
decisions**.

Every component in this directory is a self-contained folder that can be run
and tested on its own. Each one carries a README with the same five sections
as this one: what it is, running it, testing it, design decisions,
dependencies.

## What this is

### The shared layer

| File | What |
| --- | --- |
| `contract.py` | The output contract every component writes to: nine scenarios, one horizon, Bcf/d, plus a validator that refuses anything else |
| `eia_series.py` | EIA state gas series (`n3010`/`n3020`/`n3035`/`n3045`) from the public dnav workbooks — no API key |
| `balance.py` | Reads the component contract files, refuses to sum mismatched horizons, reports `field_use_dry`, `pipeline_supply`, `local_demand`, `implied_exports` and — when a NetExports file is present — `net_exports_discrepancy`, cross-checks PowerBurn against EIA `n3045` |
| `balance_history.py` | The observed monthly balance, assembled from the components, with per-column provenance and the contaminated inputs named. Called `balance_history` and not `history` because `net-storage` already has a `history.py` |
| `hardcoded_quantities.py` | Source-text guard: fails on a float constant standing in for a quantity a component publishes, and on a shared module whose name shadows a component's |
| `VALIDATION.md`, `SOURCE_MANIFEST.json` | What was verified during the original consolidation, and the source commit, path and hash of every copied file |

Two things that used to be listed here have moved OUT of `pricing/`, because
neither belongs to this half of the project:

| Was | Is now | Why |
| --- | --- | --- |
| `pricing/market_data/` | [`data/`](../data/) at the repo root | `ngz` is read by `waha_netback` **and** by `trading/pricing_bridge.py`; the drops `net-storage` reads were already at repo-root `data/`. Shared data belongs at the level containing its readers, and there is now one market-data location instead of two — see below |
| `pricing/dashboard/` | [`dashboard/`](../dashboard/) at the repo root | The page presents both halves: the pricing model's forward fan and the trading system's risk run. It reaches into `pricing/`; it does not live in it |

### The components

| Folder | Emits | Tests | State |
| --- | --- | ---: | --- |
| [`supply/`](supply/README.md) | `Supply` (dry), `SupplyMarketed` (wet) | 25 | **`validated: false`.** STEO ingestion with a revision-error band from 29 prior vintages. Not a scored model: `base` is EIA's own projection taken unchanged, so the flag's reason is that there is nothing of ours to score |
| [`demand/res&comm+industrial/`](demand/res&comm+industrial/README.md) | `Residential`, `Commercial`, `Industrial`, `FieldUse` | 4 + 29 | **`validated: false`.** R&C do not beat seasonal-naive; Industrial has no selected driver; Field Use is ~80% of the component and is mechanically `PLANT_FUEL_RATE × production`. 4 tests here, 29 in `model/` |
| [`demand/power/`](demand/power/README.md) | `PowerBurn` | 103 | **`validated: false`.** 22 ERCOT Far West counties + NM Eddy/Lea, keyless load 2019–2026, honest rolling-origin scorecard. Loses to persistence on the archive load source |
| [`net-storage/`](net-storage/README.md) | `NetStorage` | 233 | **`validated: false`, and the hypothesis was tested and rejected.** Rolling-intrinsic scores 4.87 Bcf change-MAE against the seasonal median's 2.90 and zero-change's 3.14, so `base` now ships as the seasonal median |
| [`net_exports/`](net_exports/README.md) | `NetExports` | 234 | **`validated: false` permanently, by design.** Capacity-constrained dispatch; 23 days of measured truth and the congestion mechanism could not be demonstrated |
| [`waha_netback/`](waha_netback/README.md) | `WahaPrice`, `WahaBasis` (**$/MMBtu**) | 93 | **`validated: false`, and it has no CLI.** The live price component, and the one `trading/` consumes. The LP contributes nothing: its dual equals `gulf_coast_price − fitted_spread` in 39 of 39 months, MAE $1.091 against the screen forward's $0.805. Its own verdict: "wrong shape, not wrong idea" |

`waha_price` was the previous price component. It was retired in this cleanup
and now lives at `bin/pricing/waha_price/`. Mentions of it that survive in
`waha_netback`'s source and tests are the design rationale for replacing it,
not a live dependency.

### The Bloomberg drops are at repo-root `data/`

They were at `pricing/market_data/` and they are not, any more. Resolving who
reads them means reading `waha_netback/src/curves.py` and `stack.py`, not
grepping: the folders are reached as `curves.DATA / "<name>"`, so the
directory names appear nowhere in the source.

| Directory | What | Read by |
| --- | --- | --- |
| `ngz/` | Henry Hub outrights | `curves.destination_prices`, `compare.py`, **and `trading/pricing_bridge.py`** |
| `fbwam/` | Waha basis, Inside FERC | `compare.py`'s realised basis |
| `fbhsm/` | Houston Ship Channel basis | `curves.DESTINATIONS` → `gulf_coast` |
| `fbsjm/` | El Paso San Juan basis | `curves.DESTINATIONS` → `desert_southwest` |
| `bwahm+midland+aguaDulce+soCalBorder/` | the Waha neighbours, and `WTI_Midland.xlsx` | `stack.py`'s shut-in floor |
| `fbktm/` | Katy basis | nothing today — carried as the documented cross-check on `fbhsm` (they settle within half a cent of each other against Henry Hub) |
| `bhscm/` | HSC, Amerex | nothing today |
| `waha_neighbour_prices/` | nine one-year `grid_*.xlsx` terminal pulls, every one content-unique | nothing today |
| `waha basis/`, `Re__blmbg_waha/`, `Re__blmbg_waha 1/` | the hand-dropped BWAHM and NG history | `net-storage/src/backtest.py`'s `DROP_DIRECTORIES`, and `dashboard/build.py`'s `HISTORY_DIRS` |

The last three unread folders are kept on purpose. They hold real, filled
pulls that exist nowhere else and cannot be re-fetched without a terminal.
What was deleted on 2026-11-24 was the data that held **no rows at all**: 490
blank `_xll.BDH` request templates and the four `.zip` archives beside them
(5.4 MB), plus five corrupt or superseded loose workbooks at `data/` top
level. `data/Bloomberg_full_pull_pack/` now keeps only `0_README.txt` and
`0_Ticker_check.xlsx`, which record which securities were requested and the
FBSJM-versus-FFSJM trap. Nothing globs `data/` itself, only its sub-folders.

### `runs/` is assembled by hand, and that is a gap

`pricing/runs/` is the hand-off directory `net_exports`, `waha_netback` and
`balance.py` all read. **No script populates it.** For `PowerBurn` and the
R/C/Industrial/FieldUse series no command can: nothing copies the demand
model's contract CSV there, and `demand/power/forecast.py` prints its frame
rather than writing one.

Its `Supply` row used to carry MARKETED gas — 31.201 Bcf/d for 2026-12 where
dry is 23.806 — so `implied_exports` read near 29.5 Bcf/d and `net_exports`'
reconciliation gate failed at 20.2%. **Every term is dry now**, and
`waha_netback` had been compensating with a second `DRY_FACTOR` multiplication,
removed in the same change.

Since then field use stopped being a demand component and became a deduction
from supply, so the supply leg of the identity is `pipeline_supply` —
22.907 Bcf/d for 2026-12 base against a `Supply` of 23.806. `implied_exports`
is 22.489 for that month and matches `waha_netback`'s own `must_leave` to
three decimals.

There is still no `net_exports.csv` in it, so `balance.csv` carries
`implied_exports` and no `net_exports_discrepancy`.

**There is no orchestrator script.** Each component is run on its own.

## Running it

One environment for the whole project, installed once at the repo root:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Then each component, in the order the balance needs them. Every command is
run from the repo root unless it says otherwise:

```bash
# Supply: the contract CSV, then the chart and summary
cd pricing/supply && ../../.venv/bin/python forecast.py --out ../runs/supply.csv
cd pricing/supply && ../../.venv/bin/python publish.py --out runs/forecast

# Non-power demand: the model, then the chart and summary
cd "pricing/demand/res&comm+industrial/model" && PYTHONPATH=. ../../../../.venv/bin/python -m permian forecast
cd "pricing/demand/res&comm+industrial" && ../../../.venv/bin/python publish.py --out runs/forecast --contract ../../runs/demand.csv

# Power burn: fetch the EIA workbooks once, then forecast (it PRINTS)
cd pricing/demand/power && ../../../.venv/bin/python fetch_eia_bulk.py
cd pricing/demand/power && ../../../.venv/bin/python forecast.py
cd pricing/demand/power && ../../../.venv/bin/python publish.py --out runs/forecast

# Net storage
cd pricing/net-storage && ../../.venv/bin/python src/refresh.py data_cache/reports runs/history
cd pricing/net-storage && ../../.venv/bin/python src/report.py runs/history/facility_history.csv
cd pricing/net-storage && ../../.venv/bin/python src/forecast.py runs/history/facility_history.csv runs/forecast

# Net exports. --inputs is a directory of contract CSVs; it resolves each
# component by reading the rows' own `component` column, so pricing/runs/'s
# file names work and no per-component filename is needed.
cd pricing/net_exports && ../../.venv/bin/python src/forecast.py \
    --inputs ../runs --out ../runs \
    --source-vintage 2026-11-20 --nagf-exports 19.471

# The balance
cd pricing && ../.venv/bin/python balance.py runs/supply.csv runs/demand.csv \
    runs/power_observed.csv runs/net_storage.csv --out runs/balance.csv

# The dashboard -- at the repo root now, not under pricing/
.venv/bin/python dashboard/build.py   # then double-click dashboard/index.html
```

`waha_netback` has **no CLI** — see its README. `cd pricing` is mandatory for
`balance.py`, which imports `contract` bare; the `cd` in every other line is
for the same reason.

No component needs an environment variable. `net-storage` and `waha_netback`
reach the solver through `amplpy`, which `requirements.txt` installs together
with `ampl-module-base` and `ampl-module-highs`.

## Testing it

**There is no single test command, and `.venv/bin/python -m pytest` from the
repo root does not work.** It gives 14 collection errors, because duplicate
test-module basenames (`test_forecast.py`, `test_publish.py`,
`test_backtest.py`, `test_contract_output.py`) and duplicate top-level module
names collide under pytest's prepend import mode. Even some pairs of
component suites collide. There is no root `conftest.py`, no `pyproject.toml`
and no `pytest.ini`, and `pytest.mark.slow` is used but never registered, so
`-m "not slow"` is unreliable. **Run one component at a time:**

| Suite | Command | Result |
| --- | --- | --- |
| shared layer | `.venv/bin/python -m pytest pricing/tests -q` | 68 passed |
| supply | `.venv/bin/python -m pytest pricing/supply/tests -q` | 25 passed |
| non-power demand | `.venv/bin/python -m pytest "pricing/demand/res&comm+industrial/tests" -q` | 4 passed |
| …its model | `cd "pricing/demand/res&comm+industrial/model" && PYTHONPATH=. ../../../../.venv/bin/python -m pytest tests -q` | 29 passed |
| power | `.venv/bin/python -m pytest pricing/demand/power/tests -q` | 103 passed |
| net storage | `.venv/bin/python -m pytest pricing/net-storage/tests -q` | 233 passed |
| net exports | `.venv/bin/python -m pytest pricing/net_exports/tests -q -m "not network"` | 234 passed, 9 deselected |
| waha netback | `.venv/bin/python -m pytest pricing/waha_netback/tests -q` | 93 passed (~3.5 min, the slowest) |
| dashboard (repo root) | `.venv/bin/python -m pytest dashboard/tests -q` | 21 passed |

Measured 2026-11-24. Every suite is green.

## Design decisions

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
21-period set, and the two price components take the same horizon from
`contract.periods`.

### Data is committed

The old policy was "fetch at run time, no input data committed", enforced by
a bare `data/` rule that matched every data directory at any depth. **That is
reversed.** Input data is committed so that a fresh clone can rerun
everything, which the old policy made impossible — it hid 38 MB of hand-pulled
Bloomberg workbooks that exist nowhere else. `.git` went 219 MB → 304 MB and
that is the price.

Read `.gitignore` for the current rule. What is still ignored is only: local
virtualenvs, `__pycache__`/`.pytest_cache`/editor files, secrets, `runs/` and
other generated output, archive extractions whose `.zip` is committed beside
them, a 175 MB cache of scraped notice bodies that is keyless and
re-fetchable, and the 400 blank Bloomberg request templates. One exception is
force-added: `waha_netback/runs/forecast/` is committed despite the `runs/`
rule, because `dashboard/build.py` reads it to rebuild `index.html`.

Every row still carries `source_vintage`, so the age of each input is visible
in the output rather than inferred. The Bloomberg drops are manual, because no
API reaches the terminal, and a stale drop fails the run rather than being
used.

### No API key is needed on the run path

STEO comes from the public archive workbooks, state series from the public
dnav workbooks, and ERCOT hourly load by weather zone from the public Native
Load archive. **Two things off the run path do want credentials, and neither
is called by any command above:** `supply/notebooks/supply.ipynb` pulls the
same STEO series through EIA's v2 API and needs `EIA_API_KEY`, and
`demand/power/ercot_client.py`'s live fetch needs `ERCOT_USERNAME` /
`ERCOT_PASSWORD` / `ERCOT_SUBSCRIPTION_KEY`. The power model reads that
client's committed 2025 extract as a plain CSV instead.

### Before combining components

- **`Supply` is DRY gas, not marketed.** It changed basis — a ~24% level
  change, 31.2 → 23.8 Bcf/d — because the balance is a physical identity and
  marketed production still carries the NGLs extracted before the gas reaches
  a pipeline. The wet series ships beside it as `SupplyMarketed`. Any run
  output older than this change carries marketed gas in the `Supply` column.
  **`pricing/runs/supply.csv` is dry as of 2026-11-24** — its own `method`
  column reads `× DRY_FACTOR 0.763 -> dry gas` and `Supply` is 23.806 Bcf/d
  for 2026-12. Note that `pricing/supply/runs/forecast/summary.json`'s
  `published_contract_check` block still reports the old defect
  (`publishes_marketed_as_supply: true`, 31.2009 Bcf/d); that check was
  measured against the pre-fix file and is stale, not a live warning.
- **Net exports is a component, and `implied_exports` is still a residual.**
  `balance.py` reports both numbers and their `net_exports_discrepancy`, and
  prefers neither. The residual closes the identity by construction and so
  can never disagree with it — which is why the second, independently sourced
  number exists, and how the marketed-versus-dry supply error was caught.
- **Field Use is not demand at all — it is a deduction from supply.** Lease
  fuel burns at the wellhead and plant fuel inside the processing plant, so
  neither is ever pipeline gas. It is also ~80% of what the
  `res&comm+industrial` component publishes and is mechanically built from
  production (its production regressor correlates 0.992 with it in levels),
  which is the second reason not to carry it as independent demand. Because
  every `FieldUse` input is a WET wellhead measurement while `Supply` is
  already dry, it comes off marketed production *before* the shrink:
  `pipeline_supply = Supply − FieldUse × DRY_FACTOR`. Dropping it from demand
  without shrinking supply is the wrong fix and overstates 2026-12 egress by
  0.900 Bcf/d; done correctly the effect is `FieldUse × (1 − DRY_FACTOR)` =
  +0.279 Bcf/d.
- **No scenario band here is a calibrated interval.** Net storage's measured
  coverage is 70% against a nominal 90%; `waha_netback`'s nine scenarios all
  land inside one LP step and publish the identical price; supply's band sits
  above `base` by construction. Each component README says so for its own.
- **This organization does not establish a calibrated integrated price
  forecast.** No component is `validated: true`, and


## Dependencies

Python **3.12.2**. Nothing in the repo pins it; the source requires >= 3.10,
for pervasive `X | None` unions.

**One `requirements.txt`, at the repo root, and one venv.** The seven
per-component requirements files were removed in this cleanup: they had
drifted into overlapping and partly contradictory lists, and two of them
hard-pinned `numpy==2.3.5` and `pandas==2.2.3` against an environment that
runs on newer versions with every test passing. Stale pins that nothing
enforces are worse than no pins. The three per-component virtualenvs went the
same way, because installing AMPL and HiGHS four times over buys nothing.

Beyond pandas and numpy, audited against what the source actually imports:

| Package | Who needs it |
| --- | --- |
| `openpyxl` | `supply/fetch.py` directly; `net_exports`, `waha_netback` and `dashboard` through `pandas.read_excel` on `.xlsx` |
| `xlrd` | no direct import — it is the pandas engine for the legacy BIFF `.xls` that `eia_series.py` reads from EIA's dnav site |
| `matplotlib` | the six `publish.py` / `charts.py` modules, and nothing else |
| `pypdf` | `net-storage` only, for the RRC G-3 PDFs. `net_exports`' flaring PDFs are parsed with `zlib` and `re` |
| `requests` | **`demand/power` only** — `native_load.py`, `weather.py`, `ercot_client.py`. Everything else fetches with stdlib `urllib` |
| `scipy`, `statsmodels`, `plotly`, `lxml` | the non-power demand model only. `lxml` is the `pandas.read_html` engine for the NM OCD tables |
| `amplpy` | `net-storage/src/solve.py` and `waha_netback/src/lp.py` |
| `ampl-module-base`, `ampl-module-highs` | the solver `amplpy` does not pull in, and the binary `optimization/` shells out to |
| `python-calamine` | **nothing imports it.** It is kept only because pandas warns that its default `.xlsx` engine moves to calamine in a future version, and this repo reads several hundred workbooks |

`optimization/` imports no third-party package at all. `requirements.txt` says
why each line is there; each component README names the subset it uses.
