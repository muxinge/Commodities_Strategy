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
likely. Total 25.254 Bcf/d in the anchor month, walked backwards by published
in-service dates (three levels over 2023-10 → 2026-10: 22.204, +0.55 at
2023-12, +2.50 at 2024-10).

**23.5% of that capacity is observable; 76.5% is held constant.** EBB posts
operationally available capacity for FERC-jurisdictional pipelines only. The
Texas intrastates carrying most Permian egress — Whistler, Gulf Coast Express,
Matterhorn, Permian Highway — were deliberately built outside FERC
jurisdiction and post nothing. So `capacity.daily(outages=...)` **raises** on
an outage reported for any leg outside `EBB_OBSERVABLE_LEGS`: applying it
would claim an observation no public source makes.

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

**The dispatch is currently inert.** On the live forecast, utilisation runs
84.7–87.5%, and constrained volume, binding days and curtailment are all
**zero in every month**. The discrepancy against the residual is exactly
`0.0`, because where there is slack `min(capacity, residual)` *is* the
residual. The mechanism buys nothing today; what it buys is the ability to
fail visibly when supply growth or an outage finally pushes past capacity.

**The congestion mechanism is not detectable, and the seasonal model is
better.** Over a 35-month reconstruction, 2023-10 → 2026-08:

| | |
|---|---:|
| binding months | **0 of 35** |
| worst basis months flagged (2026-04 at −5.74, 2026-05 at −5.51) | **0** |
| headroom → basis regression | R² **0.029**, p 0.33 |
| plain spring dummy on detrended basis | R² **0.388** |

And the sign is wrong, not merely weak. The **highest**-utilisation month in
the sample (2026-08, 86.6%) has the **tightest** basis (−1.14), while the
worst basis (2026-04, −5.74) sits at *lower* utilisation, 80.1%. In spring,
outages cut capacity so flow falls *and* basis collapses together — flow is
co-determined with basis by capacity, not a cause of it. A step-function
capacity series has no outages, so it cannot see this.

**Nor can the EBB data fix it.** Transwestern's board is scrapable, keyless,
and reaches back to at least 2023-04, and derates are real — 9 of 12 sampled
days carry one. But they are **mean 0.033 Bcf/d, max 0.200**, against headroom
that varies 5.03–8.34 Bcf/d. Transwestern is 12.3% of basin capacity; even a
scrapable El Paso four times larger would top out near 0.8 Bcf/d, an order of
magnitude short of flipping a binding condition.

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
| `src/forecast.py` | the dispatch, the contract output, the sidecar |
| `src/reconcile.py` | the gate, the directional check, `summary.json` |

Run the tests with `../net-storage/.venv/bin/python -m pytest tests/ -q -m "not network"`.
Drop the marker filter to hit the live bulletin board.
