# Net exports — capacity-constrained dispatch

The last term of the Permian gas balance:

```
supply = local demand + net exports + net storage
```

**`validated: false`, permanently.** Read the last section before using any
number here.

## What this component is, and why it is not a residual

Net exports is neither forecast nor a residual. It is a **dispatch output
bounded by a forecast constraint**:

```
net_exports = min(capacity, supply_dry − local_demand − net_storage)
```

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

## When the constraint binds: a game of chicken, not a curtailment

Permian gas is **associated** — it comes out with the oil whether anyone wants
it or not, because oil revenue carries the economics. So when takeaway binds,
producers pay to have gas taken rather than curtail oil or breach flaring
permits. That is why Waha reaches **−$3.70 monthly and −$9.52 intraday**
instead of stopping at zero: inelastic supply that cannot back down, the same
mechanism by which must-run renewables drive power prices negative.

Shut-in is therefore the **last** resort, and the price collapse is what
avoids it. `curtailed_supply` stays zero until the excess passes
`CURTAILMENT_THRESHOLD_BCF_D = 2.0`, a **stated assumption, not a
measurement** — we have no shut-in cost curve. The component's real output is
the **constrained volume**; turning that into a $/MMBtu basis needs oil
economics and belongs to the pricing model.

## Dry gas, and the two factors

| factor | value | where it lives | used by |
|---|---:|---|---|
| `fetch.DRY_FACTOR` | 0.763 | `pricing/supply` | the balance |
| `nagf.NAGF_COVERAGE` | 0.927 | here | reconciliation only |

The balance closes on **dry** gas, because it is a physical identity and
marketed production still carries the NGLs extracted before the gas reaches a
pipeline. EIA, December 2025: Permian dry 22.2 Bcf/d against marketed 29.1.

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

## The capacity series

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

### Two guards the series needs, because a step function has no opinion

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

## The feed is manual, and goes stale loudly

The NAGF drop is hand-exported from a terminal. There is no API, and no free
alternative for 73% of export flow. So `nagf.load_balance` **raises** past
`MAX_DROP_AGE_DAYS = 45` rather than forecasting from a stale basin — the
failure mode this guard exists for is a months-old export quietly feeding a
live price.

## What the reference data itself cannot do

**NAGF's own Permian balance does not close**, by **+1.758 Bcf/d — 8.0% of its
own supply, sd 0.166**. Systematic, not noise. That is the tolerance our
reconciliation inherits; holding ourselves to a tighter standard than the
reference meets would manufacture failures.

And **"Other Intrastate Pipelines" — 34% of measured exports — moves 1.0%
across 23 days** (6.534 to 6.601, sd 0.0202). Real pipeline flow does not do
that. It is very likely the vendor's own balancing plug, which makes the
"measured" export total partly a residual as well, and this gate softer than
it looks.

## What was measured, and what failed

**The reconciliation gate passes.** Our dry-basis 21.836 Bcf/d against NAGF's
19.471 measured — 21.00 on a dry-equivalent basis — is a gap of **4.0%**,
inside the 8.0% tolerance. Before the dry-gas correction the same comparison
was **50%** out.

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

**The congestion mechanism is not detectable, and the seasonal model is
better.** Over a 35-month reconstruction, 2023-10 → 2026-08 (dry supply from
EIA's Permian STEO history, local demand held at 1.8 Bcf/d, storage at zero):

| | |
|---|---:|
| utilisation | 69.6% – 84.7%, mean **77.8%** |
| binding months | **0 of 35** |
| max constrained volume | **0.000 Bcf/d** |
| worst basis months flagged (2026-04 at −5.74, 2026-05 at −5.51) | **0** |
| headroom still free in those two months | **4.45 / 4.47 Bcf/d** |
| headroom → basis regression | R² **0.029**, p 0.33 |
| plain spring dummy on detrended basis | R² **0.388** |

**This was re-measured after the capacity series was corrected, not merely
re-worded.** The Gulf Coast Express expansion (+0.57 Bcf/d, 2026-06) was
missing from `IN_SERVICE`, and because the series walks *backwards* from a
measured anchor, omitting a step does not lower today — it raises every month
before it. That inflated the whole scored window in exactly the direction that
suppresses binding. Adding it lifts utilisation by about 1.7 points (mean
76.2% → 77.8%) and narrows the headroom at the two collapse months from
5.02/5.04 to 4.45/4.47 Bcf/d. Binding still never fires: it would take
roughly **4.5 Bcf/d** more supply, not 0.57.

And the sign is wrong, not merely weak. The **highest**-utilisation months
(2026-07 at 84.7%, 2026-08 at 83.7%) carry the **tightest** basis (−1.47,
−1.14), while the worst basis (2026-04, −5.74) sits at *lower* utilisation,
82.0%. In spring, outages cut capacity so flow falls *and* basis collapses
together — flow is co-determined with basis by capacity, not a cause of it. A
step-function capacity series has no outages, so it cannot see this.

**Nor can the EBB data fix it.** Transwestern's board is scrapable, keyless,
and reaches back to at least 2023-04, and derates are real — 9 of 12 sampled
days carry one. But they are **mean 0.033 Bcf/d, max 0.200**, measured on the
*summed-across-points* series, which is the generous case: a derate posted at
ten points on one path was counted ten times (`outage_series` now defaults to
the largest single-point derate, because a constraint binds at its tightest
point, and keeps the sum available as an upper bound). Against headroom of
4.45–8.34 Bcf/d, Transwestern is **3.9%** of basin capacity (0.987 of 25.254);
even a scrapable El Paso four times larger would top out near 0.8 Bcf/d, an
order of magnitude short of flipping a binding condition.

## Why `validated` is false and will stay false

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

## Layout

| file | what it does |
|---|---|
| `src/nagf.py` | parse the drop; capacity from flow ÷ utilisation; the vendor's own residual; staleness guard |
| `src/capacity.py` | the step series: measured anchor, published in-service dates, constant unobservable share |
| `src/ebb.py` | Transwestern's board; El Paso recorded as unreachable; never raises into capacity |
| `src/forecast.py` | the dispatch, the per-scenario contract output, the sidecar, the CLI |
| `src/reconcile.py` | the gate, the directional check, `summary.json` |
| `reference_capacity_balance/` | **preserved source references only — not a model.** Holds the takeaway-additions survey `capacity.IN_SERVICE` and `KNOWN_UNMODELLED` are reconciled against, the Permian STEO history the 35-month reconstruction uses, and an earlier standalone balance script kept for provenance. |

```bash
.venv/bin/python -m pytest tests/ -q -m "not network"   # drop the filter to hit the live board
.venv/bin/python src/forecast.py --inputs ../runs --out ../runs \
    --source-vintage 2026-11-20 --nagf-exports 19.471
```

`--source-vintage` is the drop's own `as_of`, **not** the run date:
`contract.require_fresh` reads that field, so a run date there would report a
months-old manual export as zero days old. Omit `--nagf-exports` and the
reconciliation gate does not run and says so in `summary.json`, rather than
claiming a pass it could not compute.
