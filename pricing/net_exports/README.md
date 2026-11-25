# Net exports — capacity-constrained dispatch

The last term of the Permian gas balance:

```
pipeline supply = local demand + net exports + net storage
```

**`validated: false`, permanently, by design.** There are 23 days of measured
truth and no prospect of more, the capacity-congestion mechanism this
component was built to feed could not be demonstrated on the forward curve,
and that is published rather than buried. Read *Design decisions* before using
any number.

**It also stops working on 2027-01-04**, regardless of committed data.
`src/nagf.py:36 MAX_DROP_AGE_DAYS = 45` runs out against a drop dated
2026-11-20, and `nagf.load_balance` raises rather than forecasting from a
stale basin. A fresh hand-exported NAGF drop is the only fix.

## What this is

| file | what it does |
|---|---|
| `src/nagf.py` | parse the drop; capacity from flow ÷ utilisation; the vendor's own residual; staleness guard |
| `src/capacity.py` | the step series: measured anchor, published in-service dates, constant unobservable share |
| `src/ebb.py` | Transwestern's capacity board; El Paso's CAPACITY page recorded as unreachable; never raises into capacity |
| `src/maintenance.py` | planned-outage NOTICES: EPNG's maintenance calendars and Transwestern's PSO csv; the two together are 19% of takeaway |
| `src/forecast.py` | the dispatch, the per-scenario contract output, the sidecar, and a CLI |
| `src/publish.py` | a **second** CLI: the chart, plus the band, method and limits folded into `summary.json`. It takes different input file names from `forecast.py` — see *Running it* |
| `src/reconcile.py` | the gate, the directional check, `summary.json` |
| `src/tariffs.py`, `src/flaring.py` | the FERC tariff sheets and the RRC flaring summaries, both parsed with the standard library |
| `reference_capacity_balance/` | **preserved source references only — not a model.** Holds the takeaway-additions survey `capacity.IN_SERVICE` and `KNOWN_UNMODELLED` are reconciled against, the Permian STEO history the 35-month reconstruction uses, and an earlier standalone balance script kept for provenance. |

### Why this is not a residual

Net exports is neither forecast nor a residual. It is a **dispatch output
bounded by a forecast constraint**:

```
net_exports = min(capacity, pipeline_supply − local_demand − net_storage)
```

`pipeline_supply` is `balance.py`'s own column: `Supply − FieldUse ×
DRY_FACTOR`. Lease and plant fuel burns at the wellhead and inside the
processing plant, so it never reaches a pipeline and is not demand either;
`local_demand` is pipeline deliveries only (R/C/I plus power burn).

That shape comes from how power markets are modelled. A production-cost model
forecasts demand and transmission *ratings* exogenously, then lets flows and
prices fall out of a cost minimisation; the Lagrange multipliers on the
binding constraints become the locational prices. `Waha = Henry Hub + basis`
is the same decomposition — Henry Hub is the energy reference and basis is
congestion — so the rating to forecast is takeaway capacity, and the dual on
that constraint is the basis.

**Defining net exports as `supply − demand − storage` is what breaks the
model.** The identity then always closes, every supply surprise exports
costlessly, and the gap between what wants to leave and what can is zero by
construction. All of the informational content lives in that gap.

`balance.py` still reports `implied_exports` — that residual — alongside this
component's `NetExports` and their `net_exports_discrepancy`. Neither is
preferred. The residual closes the identity by construction and so can never
disagree with it; an independently sourced second number is the only thing
that can catch a component being wrong, which is exactly how the 30%
marketed-versus-dry supply error surfaced.

## Running it

From the repo root, after the root install (see [`../README.md`](../README.md)):

```bash
cd pricing/net_exports
../../.venv/bin/python src/forecast.py \
    --inputs ../runs --out ../runs \
    --source-vintage 2026-11-20 --nagf-exports 19.471
```

`--inputs`, `--out` and `--source-vintage` are all required.

**`--inputs` is a directory of contract CSVs, resolved by component rather
than by filename.** It used to want one file per contract component name —
`Supply.csv`, `FieldUse.csv` and five more — which are not the names
`pricing/runs/` uses, so the documented command failed on a directory holding
every component it needed. `balance.resolve_components` now reads each row's
own `component` column and asks which file CARRIES a component, so
`pricing/runs/`'s `supply.csv`, `demand.csv` (R/C/I and FieldUse in one
file), `net_storage.csv` and `power*.csv` work as they are. It refuses by
COMPONENT name when nothing supplies one, and refuses rather than guessing
when two files carry the same one — which `pricing/runs/` does for
`PowerBurn`, so this component passes `prefer=("power.csv",)`.

Two further things a run will teach you the hard way:

- **Every input must carry the same period set.** `balance.assemble` refuses
  to sum mismatched horizons, so all the components have to be run at the same
  `--today`, or their `day` periods will not line up.
- **`Supply` must be the DRY series.** Fed MARKETED gas, which
  `pricing/runs/supply.csv` used to carry, the reconciliation gate **fails at
  20.2%** against its 8.0% tolerance. Fed a dry `Supply` from a current
  `pricing/supply/forecast.py` run, the same command passes at **5.3%**. The
  dispatch itself reads `balance.assemble`'s `pipeline_supply`, which takes
  the lease and plant fuel off that dry series.

`--source-vintage` is the drop's own `as_of`, **not** the run date:
`contract.require_fresh` reads that field, so a run date there would report a
months-old manual export as zero days old. Omit `--nagf-exports` and the
reconciliation gate does not run and says so in `summary.json`, rather than
claiming a pass it could not compute.

A successful run prints one line — `net exports: 189 contract rows, gate
PASSES at 5.3% against a 8.0% tolerance, validated=False` — and writes
`net_exports.csv`, `net_exports_sidecar.csv` and `summary.json` to `--out`.

### The chart, from the second CLI

`src/publish.py` writes `net_exports.png` and extends `summary.json`. It is a
separate entry point and **it does not take the same input file names**: it
wants `supply.csv`, `demand.csv`, `power.csv`, `net_storage.csv` — the names
`pricing/runs/` actually uses, which is also its default — where
`forecast.py` wants one file per contract component. Two CLIs in one
component disagreeing about their inputs is a wart, not a design.

```bash
cd pricing/net_exports
../../.venv/bin/python src/publish.py --out runs/forecast \
    --today 2026-11-13 --source-vintage 2026-11-20
```

`--today` is required and not defaulted, deliberately: `capacity.monthly`
raises once a documented addition has come due, so the date that pins the
survey has to be a decision rather than the clock.

**What it prints is a direct demonstration of the dry-versus-marketed
problem.** Against `pricing/runs/` as committed, with its marketed `Supply`:

```
net exports: 6 months, base 25.254 Bcf/d, binding in 6/6 by 3.350-4.336 Bcf/d,
published band 0.000 Bcf/d, validated=False
```

Against the same directory with a dry `Supply` substituted:

```
net exports: 6 months, base 22.209 Bcf/d, binding in 0/6 by 0.000-0.000 Bcf/d,
published band 2.179 Bcf/d, validated=False
```

The marketed series is above takeaway capacity, so the constraint binds in
every month and all nine scenarios clip to the same 25.254 — which is where
`publish.py`'s own docstring claim that "the band on `NetExports` is zero
wide, and that is the finding" comes from. **On a correct dry input the band
is 2.179 Bcf/d wide and nothing binds**, which is what *What was measured*
below describes. Feed it dry gas.

## Testing it

```bash
.venv/bin/python -m pytest pricing/net_exports/tests -q -m "not network"
# 234 passed, 9 deselected -- about 3 seconds
```

Drop the `-m` filter to hit the live tariff, notice and EBB boards; those 9
tests are the only ones that touch the network, and they are also how the
gitignored `data_cache/maintenance/epng/` scrape cache is rebuilt.

## Design decisions

### When the constraint binds: a game of chicken, not a curtailment

Permian gas is **associated** — it comes out with the oil whether anyone wants
it or not, because oil revenue carries the economics. So when takeaway binds,
producers pay to have gas taken rather than curtail oil or breach flaring
permits. That is why Waha reaches **−$3.70 monthly and −$9.52 intraday**
instead of stopping at zero: inelastic supply that cannot back down, the same
mechanism by which must-run renewables drive power prices negative.

Shut-in is therefore the **last** resort, and the price collapse is what
avoids it. `curtailed_supply` stays zero until the excess passes
`CURTAILMENT_THRESHOLD_BCF_D = 2.0`, a **stated assumption, not a
measurement**.

**And the shut-in point is measurable, which matters more than the
threshold.** Permian gas is associated, so to avoid flowing a marginal Mcf a
producer must shut in the oil carrying it, forgoing `oil_netback / GOR` of oil
revenue. STEO publishes both Permian crude and marketed gas, so GOR is
observable: **4.49 Mcf/bbl on a trailing year, and rising from 3.84.** At a
$60/bbl wellhead netback that puts the floor near **−$16.90/MMBtu** (−$11.27 at
$40, −$22.53 at $80), after the dry-gas shrink. Two consequences:

- It explains why **−$9.52 happened without production stopping** — the market
  was still above the floor, so no producer had reason to curtail.
- It bounds any forecast into utilisation levels never observed. A slope
  fitted on the measured range extrapolates to **−$18** at 94.5% utilisation,
  which is below the floor and therefore impossible.

Rising GOR also compresses the mechanism over time: more gas per barrel
spreads the oil revenue thinner, so willingness-to-pay per Mcf falls and the
floor rises toward zero. The gassier the basin gets, the sooner curtailment
becomes rational instead of ever-deeper negative prices.

**What a downstream price map consumes is `utilisation`, not the constrained
volume.** An earlier version of this file named the constrained volume as the
component's real output; that was wrong, because it is zero in every month
ever reconstructed. The signal is in how full the pipes are, not in an
overflow that has never occurred.

### Dry gas, and the two factors

| factor | value | where it lives | used by |
|---|---:|---|---|
| `fetch.DRY_FACTOR` | 0.763 | `pricing/supply` | the balance |
| `nagf.NAGF_COVERAGE` | 0.927 | here | reconciliation only |

The balance closes on **dry** gas, because it is a physical identity and
marketed production still carries the NGLs extracted before the gas reaches a
pipeline. EIA, December 2025: Permian dry 22.2 Bcf/d against marketed 29.1.

It closes on `pipeline_supply` rather than `Supply`, which is the same
argument carried one step further: the lease and plant fuel comes off marketed
production before the shrink, `(marketed − FieldUse) × DRY_FACTOR`, because it
is measured wet at the wellhead and in the plant. 0.900 Bcf/d for 2026-12.

`NAGF_COVERAGE` is NAGF's pipeline receipts as a fraction of dry gas. It is an
artifact of which pipelines report to one vendor, **not a physical quantity**,
so it never enters the balance — doing so would make "how much gas the Permian
produces" change when a pipeline joins a dataset. It exists only to put our
dry-basis balance and NAGF's reporting-universe measurement on the same
footing.

Splitting them is what closed the original discrepancy from 50% to 4%.

**Caveat on `DRY_FACTOR`:** EIA's 22.2 is "shale and tight formations within
the Permian Basin" while 29.1 is "the geographic Permian region" — different
footprints, so the ratio may understate dry gas by excluding conventional
production. One named constant, one edit to correct.

### The capacity series

Its **level** is measured and only its **changes** assumed. `nagf.named_leg_capacity`
backs 18.653 Bcf/d out of flow ÷ utilisation for 14 legs; `OTHER_INTRASTATE_BCF_D
= 6.601` covers the one leg with no utilisation row, held at its peak observed
flow — a hard lower bound, and conservative, since it makes binding *more*
likely. Total **25.254 Bcf/d** in the 2026-11 anchor month, walked backwards by
published in-service dates. Anchoring on the measurement and walking outward
means a wrong in-service date distorts history, while a wrong level would
distort today — and the level is the part we measured.

**23.5% of that capacity is observable; 76.5% is held constant.** EBB posts
operationally available capacity for FERC-jurisdictional pipelines only. The
Texas intrastates carrying most Permian egress — Whistler, Gulf Coast Express,
Matterhorn, Permian Highway — were deliberately built outside FERC
jurisdiction and post nothing. So `capacity.daily(outages=...)` **raises** on
an outage reported for any leg outside `EBB_OBSERVABLE_LEGS`: applying it
would claim an observation no public source makes. (That 76.5% is a share of
*capacity*; the 73% quoted elsewhere for the same pipelines is their share of
measured export *flow*. Two different denominators, close by coincidence.)

#### Two guards the series needs, because a step function has no opinion

`reference_capacity_balance/data/permian_takeaway_additions.csv` — in this
component's own directory — lists additions out to 2029. Five are flagged
**low** confidence (a date given as a year, or sources spanning two quarters)
and are deliberately **not** applied: a lower capacity makes binding *more*
likely, so excluding them is the conservative choice. But a forward strip
asserted flat without saying so reads as knowledge we do not have, so
`capacity.unmodelled_additions(period)` quantifies what could be there —
**+4.0 Bcf/d by 2026-12 and +4.7 by 2027-03**, both inside the live forecast
horizon — and every run records it in `summary.json`.

And `monthly`/`daily` **refuse to serve a stale survey.** The trigger is not a
day count: capacity is wrong when a pipeline commissions, and the survey says
when the next ones are due, so that date is the expiry. Once an excluded
addition has had time to come online, the anchor must be re-measured against a
fresh drop. This matters because `nagf`'s own age check guards
`load_balance` — and the dispatch's capacity bound never calls it, so before
this guard existed `monthly("2028-01", "2028-06")` returned a 2026-measured
anchor with no complaint from anywhere.

### The feed is manual, and goes stale loudly

The NAGF drop is hand-exported from a terminal. There is no API, and no free
alternative for 73% of export flow. So `nagf.load_balance` **raises** past
`MAX_DROP_AGE_DAYS = 45` rather than forecasting from a stale basin — the
failure mode this guard exists for is a months-old export quietly feeding a
live price.

### What the reference data itself cannot do

**NAGF's own Permian balance does not close**, by **+1.758 Bcf/d — 8.0% of its
own supply, sd 0.166**. Systematic, not noise. That is the tolerance our
reconciliation inherits; holding ourselves to a tighter standard than the
reference meets would manufacture failures.

And **"Other Intrastate Pipelines" — 34% of measured exports — moves 1.0%
across 23 days** (6.534 to 6.601, sd 0.0202). Real pipeline flow does not do
that. It is very likely the vendor's own balancing plug, which makes the
"measured" export total partly a residual as well, and this gate softer than
it looks.

### What was measured, and what failed

**The reconciliation gate passes.** Our pipeline-basis 22.119 Bcf/d against
NAGF's 19.471 measured — 21.004 on a dry-equivalent basis — is a gap of
1.114 Bcf/d, or **5.3%**, inside the 8.0% tolerance. Before the dry-gas
correction the same comparison was **20.2%** out.

The 8.0% bar is not a round number chosen to be passed: it is NAGF's own
unclosed residual, the amount by which its Permian supply exceeds its own
uses. A tighter bar than the reference data meets would manufacture
failures.

**The dispatch is currently inert.** On the live forecast, constrained volume,
binding days and curtailment are all **zero in every month**, and the
discrepancy against the residual is exactly `0.0` in the `base` case — because
where there is slack, `min(capacity, residual)` *is* the residual. The
mechanism buys nothing today; what it buys is the ability to fail visibly when
supply growth or an outage finally pushes past capacity.

That is also why each of the nine scenarios is dispatched at **its own** case
of supply, local demand and storage (`forecast.dispatch_scenarios`) rather
than repeating `base`. Capacity is exogenous and does not vary by scenario, so
repeating base would report a `high_production` surprise as extra exports the
pipelines cannot physically move — and would put a fabricated discrepancy of
roughly 2.4 Bcf/d into the one column that exists to catch a component being
wrong.

**The constraint does not behave as a constraint. It behaves as a convex
congestion premium that bites well below nameplate.** This is the component's
central finding, and it replaces an earlier conclusion that said the
mechanism was undetectable. Both statements are true of different
measurements, and the difference is the lesson:

*On the near-dated monthly forward basis* — the original test — there is
nothing. Over 35 reconstructed months, 2023-10 → 2026-08:

| | |
|---|---:|
| utilisation | 69.6% – 84.7%, mean **77.8%** |
| binding months (flow > capacity) | **0 of 35** |
| worst basis months flagged (2026-04 at −5.74, 2026-05 at −5.51) | **0** |
| headroom still free in those two months | **4.45 / 4.47 Bcf/d** |
| headroom → basis regression | R² **0.029**, p 0.33 |
| forward basis → utilisation | R² **0.020**, wrong sign |

*On 25 months of realised Waha **spot*** — 500 daily prints, 2024-10 →
2026-10, 181 of them below zero — the relationship is there, correctly
signed, and visible with no regression at all. Sorting the 16 non-summer
months into utilisation tertiles:

| tertile | months | utilisation | mean Waha spot | days below zero |
|---|---:|---:|---:|---:|
| low | 6 | 74.4% | **+1.57** | 11% |
| mid | 5 | 78.8% | +0.65 | 43% |
| high | 5 | 82.0% | **−3.15** | **92%** |

Monotonic in both columns, and **convex**: 74 → 79% costs $0.92, 79 → 82%
costs $3.80. Fitted with a summer control, utilisation takes a coefficient of
**−24.6 $/MMBtu per unit** at **t = −2.17** (R² 0.218; adding curvature gives
R² 0.294 with a `util²` coefficient of +513).

**Three things went wrong in the original test, and each one is instructive.**

1. **The forward curve cannot price a congestion event it does not yet know
   about.** A price set before the month begins reflects expected conditions;
   congestion is realised and largely driven by unscheduled derates. Spot is
   the correct instrument for a physical constraint.
2. **Summer is an omitted variable, and it is confounded with utilisation**
   (corr +0.387). July–October carries both the highest utilisation *and* the
   highest prices, because West Texas power burn and Gulf Coast demand pull
   gas out of the basin. Regressing on utilisation alone drags the slope
   toward zero and can flip it. 2026-04 printed negative on 21 of 21 days at
   82% utilisation; 2026-08 printed **+1.97 at 84%**. Without the seasonal
   control those two months look like evidence that fuller pipes mean higher
   prices.
3. **A binary `binding` flag cannot represent a ramp.** It fires only above
   100%, utilisation never exceeds 85%, and so it never fires — while the
   price has already collapsed $4.70 between the low and high tertiles. We
   modelled a cliff; the data shows a curve. This is ordinary in power
   markets, where congestion prices rise long before a line reaches its
   nameplate rating, because the binding limit is a security limit rather
   than a thermal one.

So the component now ships **`utilisation` in the sidecar as a continuous
feature**, which is what the pricing model should consume. `binding` and
`constrained_volume` remain, and remain zero.

**How much weight this carries.** Not much yet, and `validated` stays false.
n = 25 months (16 non-summer, 5–6 per tertile); utilisation is **94%
correlated with time** over this sample, so it is nearly indistinguishable
from any trending variable; R² 0.22 leaves 78% unexplained; and this
specification was reached after trying roughly six on the same 25 points,
which inflates the apparent significance by an amount no single p-value
reports. It is a lead worth testing properly on data we do not have, not a
result. What makes it worth more than the earlier null is that the tertile
pattern is monotonic, convex, correctly signed, and matches what congestion
pricing does everywhere else.

**Nor can the outage data fix it, though there is more of it than this
section first said.** El Paso's *capacity* page is unreachable, but the same
portal's *notices* module is a plain GET serving per-gas-day maintenance
calendars with magnitudes in Dth/d, reachable back years by walking the
notice id — `src/maintenance.py` reads it, and it is the richest Permian
outage source found anywhere public. With Transwestern's planned-service-
outage csv it brings coverage to **4.9 of 25.254 Bcf/d, about 19%**.

That still does not fix the binding condition, and the reason is which 19%.
The 9.570 Bcf/d Gulf Coast swing route — PHP, Matterhorn, Whistler, GCX —
publishes **nothing at all**: Whistler and Matterhorn post no notices, GCX
and PHP post empty pages. Maintenance therefore cannot be shown to explain
the spring gap, because the legs that would explain it are the invisible
ones.

**On the capacity boards specifically.** Transwestern's board is scrapable,
keyless,
and reaches back to at least 2023-04, and derates are real — 9 of 12 sampled
days carry one. But they are **mean 0.033 Bcf/d, max 0.200**, measured on the
*summed-across-points* series, which is the generous case: a derate posted at
ten points on one path was counted ten times (`outage_series` now defaults to
the largest single-point derate, because a constraint binds at its tightest
point, and keeps the sum available as an upper bound). Against headroom of
4.45–8.34 Bcf/d, Transwestern is **3.9%** of basin capacity (0.987 of 25.254);
even a scrapable El Paso four times larger would top out near 0.8 Bcf/d, an
order of magnitude short of flipping a binding condition.

### Why `validated` is false and will stay false

Every other component here was scored against a measured target with a naive
baseline to beat. This one has **23 days** of measured truth and no prospect
of more. There is no backtest to pass, and inventing a bar it could clear
would be worse than saying so.

The reconciliation gate stands in its place. **It is not a backtest.** It
asks one question — does our independently built balance agree with an
independent measurement, within that measurement's own error — and it is
worth having because it is how the 30% supply error was caught.

Other standing limits: storage is taken as given, so when takeaway binds real
operators inject more than our storage component predicts; and the
`CURTAILMENT_THRESHOLD_BCF_D` is an assumption with no measurement behind it.

## Dependencies

Everything from the root `requirements.txt`; the per-component requirements
file was removed in this cleanup. **This component has the smallest
dependency set in `pricing/`, and `src/maintenance.py` says so in a comment:
numpy, pandas, openpyxl and pytest.** `openpyxl` is the `pandas.read_excel`
engine for the NAGF drop and the takeaway survey; `matplotlib` is needed for
`src/publish.py`'s chart.

Everything else is the standard library, on purpose. The tariff, notice, EBB
and flaring fetches use `urllib.request`, **not `requests`**. There is no
`lxml`, `bs4` or `html5lib`, so `pandas.read_html` cannot be used and the
notice and board HTML is parsed with `re` instead. The RRC flaring PDFs are
decompressed with `zlib` rather than `pypdf`.

No solver, no API key, no credentials. The one input that cannot be fetched is
the NAGF drop, which is hand-exported from a terminal because no API reaches
it — and which is why `MAX_DROP_AGE_DAYS` exists.
