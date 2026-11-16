# Permian net storage — quantity forecast

Produces **`S_net,m`: net storage in Bcf per month**, for the Permian gas
balance used by the Waha pricing model:

```
supply = demand + net exports + net storage
```

Signed so `+` is net injection (storage acts as demand) and `−` is net
withdrawal (storage acts as supply). This component produces a **quantity
forecast only** — no trading signal, no hedge ratios, and no dollar
valuation in anything it hands downstream. Those belong to the pricing
optimization.

`src/rolling.py` does now contain a valuation — `schedule_value`,
`path_values`, `rebalance_increments`, the LP's own objective recomputed in
Python. It exists so the one falsifiable claim the webinar makes about this
heuristic can be tested, **it is consumed only by tests**, and it keeps no
hedge ledger. See *What the webinar's own claim does hold* below for what it
measured and what it cannot say.

**Method.** Rolling intrinsic storage optimization (after the MathWorks
*Natural Gas Storage Valuation* webinar), with `linprog`/`intlinprog` replaced
by AMPL, used as a **forecaster rather than a valuer**: what is kept is the
optimizer's schedule, `x_m − y_m`.

**The hypothesis, stated so it can fail.** Storage operators respond to
forward spreads, so the schedule implied by the forward curve should predict
realized injections and withdrawals better than a seasonal average. **The
backtest rejects it.**

Change MAE in Bcf on the shipped Texas + New Mexico footprint, over **18
origins / 102 origin-horizon pairs (2024-12 – 2026-05, one and a half
storage cycles, one seed)**:

| | **rolling p50 (band centre)** | deterministic LP | zero | persistence | seasonal |
|---|---:|---:|---:|---:|---:|
| overall | **4.87** | 5.45 | 3.14 | 4.99 | **2.90** |
| excluding horizon 1 | **4.78** | 5.48 | 3.04 | 4.83 | **2.87** |

The rolling median — the statistic this component published as `base`, which
until now had never been scored — **beats the deterministic LP that was being
scored in its place**, and still **loses to forecasting zero change and to
the seasonal median at every horizon, on both footprints** (one 0.07 Bcf
exception against zero, at one Texas-only horizon; see *Measurement*).
Horizon 1 is
excluded in the second row because the two methods cannot differ there by
construction, which dilutes the first row toward the deterministic figure.
`validated` stays `false`: it flips on winning, not on having been measured.
See *Measurement*.

**One scope limit on all of it:** these figures score the method on the
backtest's own curve panel, which shares **no delivery month** with the
panel the published forecast is calibrated on and is about 2.3× as
volatile. See *The verdict was measured on a different curve panel*.

## Scope: seven facilities, one basin

The whole Permian storage footprint, Texas and New Mexico, scored as a single
set. **73.4 Bcf of working capacity**, of which New Mexico is 81%.

| State | County | Field | Operator | Working cap | Max deliverability |
|---|---|---|---|---:|---:|
| NM | Eddy | Washington Ranch | El Paso Natural Gas | 44.0 Bcf | 250 MMcf/d |
| NM | Lea | Grama Ridge | Enstor | 15.7 Bcf | 200 MMcf/d |
| TX | Winkler | Keystone | Kinder Morgan | 6.4 Bcf | 400 MMcf/d |
| TX | Gaines | Felmac (Yates) | Oneok | 3.0 Bcf | 100 MMcf/d |
| TX | Reeves | WAHA | WWM Operating | 2.2 Bcf | 497 MMcf/d |
| TX | Gaines | Salado (Loop Yates) | Oneok | 2.1 Bcf | 200 MMcf/d |
| TX | Gaines | Loop (Yates) | Oneok | — | — |

Capacities from HIFLD's underground storage dataset (derived from EIA-191),
cached in `config/permian_storage_facilities.json`. Texas deliverability in the
model comes from the RRC instead, which is current where HIFLD is a Dec-2023
snapshot; the two disagree for four of the five Texas facilities, and observed
Keystone inventory has exceeded HIFLD's stated capacity.

### New Mexico needs no basin split

New Mexico has exactly **two** storage fields and **both are Permian** —
Washington Ranch in Eddy and Grama Ridge in Lea. There is no San Juan Basin
storage, so the concern that a statewide series would mix in gas serving the
Four Corners does not arise. The two fields' working capacity sums to
**59,738 MMcf, exactly the EIA statewide capacity figure**, which is what
proves the statewide series covers these two and nothing else.

Texas RRC has no jurisdiction in New Mexico, and no agency publishes NM
field-level *monthly volumes* — EIA-191 respondent data is not public, and NM
OCD covers wells and production rather than storage inventory. That is fine
here: since both fields are Permian, the EIA statewide series *is* the Permian
New Mexico series.

Two differences from Texas: all New Mexico storage is in **depleted fields**
(no salt caverns), so it cycles seasonally rather than fast; and EIA publishes
no vintage dates, so its availability lag is **assumed** (2 months) rather than
read from the file as the RRC's is.

## Status

| Step | State |
|---|---|
| AMPL + HiGHS solving | done, free tier is sufficient |
| G-3 report parser, 2019-01 → 2026-08 | done, 92/92 reports reconcile |
| Facility inventory history (backtest target) | done, 3,828 facility-months |
| New Mexico storage (EIA state series) | done, 440 months, 1990–2026 |
| Facility physical parameters | done, `config/` |
| Point-in-time benchmarks (the bar) | done, see below |
| Charts + fitting report | done, `runs/report/` |
| Forward curve panel loader | done, `src/curve.py` |
| Ratchets estimated from history | done, `src/ratchets.py` |
| Nowcast of the unobserved months | done, `src/nowcast.py` |
| AMPL storage LP | done, `model/storage.mod` |
| Curve simulation + rolling intrinsic | done, 300 paths (`rolling.PATHS`) |
| **Forward S_net forecast** | done, `runs/forecast/s_net.csv` |
| Backtest of the deterministic LP | done — **it loses.** See *Measurement*. |
| Backtest of the rolling median that actually ships | done — **it beats the LP and still loses.** See *Measurement*. |
| Acting on it: `base` is the seasonal median | done — the band, the Monte Carlo and every other scenario stay rolling intrinsic. See *`base` is the seasonal median now*. |

### The Bloomberg pull that unblocked this (done)

The six delivery months previously in `../data/` were Dec 2026 – May 2027, all
in the future, while realized inventory ends Aug 2026 — the backtest *target*
was in hand but the *input*, the forward strip as it stood at each past
origin, was not. `PULL.md`'s Tier 1 (Jan 2025 – Nov 2026, both legs, full
daily history) has since been pulled and lives in the Bloomberg drop
`backtest.load_backtest_curve()` reads. It does not reach back as far as
hoped: the Waha basis leg only has deep history for about a year per
contract, which is why the backtest below runs 18 origins, not the ~23 Tier 1
was sized for. Tiers 2 and 3 (a longer forward strip, deeper history for the
simulation) remain unpulled and are not needed for this measurement.

## The bar the optimizer has to clear

Rolling-origin time-series CV, strictly point-in-time: 369 (origin, horizon)
pairs over 64 origins, 2021-04 to 2026-07, horizons 1–6 months. Mean absolute
error on the monthly change, in Bcf:

| Scope | Inventory | zero change | persistence | **seasonal median** |
|---|---|---:|---:|---:|
| 7 facilities, TX + NM | 25.5–66.7 Bcf | 2.836 | 4.113 | **2.467** |

The seasonal median beats forecasting zero by **13%**, and the margin holds at
every horizon. Per-horizon detail is in `runs/report/scorecard.json`; every
scored forecast is in `scores_permian_basin.csv`.

**This bar is not what the optimizer is scored against below.** It was
measured over 64 origins, 2021-04 to 2026-07. The Waha basis leg the
optimizer needs only has deep history for about a year per contract, so its
own backtest runs 18 origins, 2024-12 to 2026-05 — about one and a half
storage cycles. Comparing its MAE against 2.836 / 4.113 / 2.467 directly
would be comparing two different samples; see *Measurement* below, where
`zero`/`persistence`/`seasonal` are recomputed on the optimizer's own 18
origins instead.

### The seasonal cycle, and the Dec–May window

Median monthly change across the footprint:

| Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| −4.9 | −4.1 | +1.7 | +2.7 | +3.7 | +1.1 | +0.7 | −0.5 | +1.5 | +1.3 | +0.8 | −0.8 |

Over the Dec–May window being traded the median path is a **9 Bcf drawdown
through January and February, then an 8 Bcf rebuild through May**, netting
−1.6 Bcf. The shape matters far more than the net.

### Storage is running far below its seasonal norm

The gap against the seasonal projection has widened every month since May:

| | May 26 | Jun 26 | Jul 26 | Aug 26 |
|---|---:|---:|---:|---:|
| projected | 65.8 | 67.1 | 67.9 | 67.6 |
| realized | 63.4 | 56.2 | 53.8 | 51.7 |
| **gap** | −2.4 | −10.9 | −14.1 | **−15.9** |

A 24% shortfall, sustained and widening rather than a one-month blip; Keystone
specifically is at its lowest in all 7.7 years of data. Carry this into the
Dec–May view: there is materially less gas in Permian storage going into this
winter than seasonality implies.

## Measurement: the model that ships, against its own bar

**The model that ships loses.** It beats the deterministic LP this component
used to measure in its place — the mechanism that was supposed to fix the LP
is real — and it still loses to forecasting zero change and to the seasonal
median: to seasonal at every horizon on both footprints, and to zero change
at every horizon but one (Texas-only horizon 3, by 0.07 Bcf; see below).

Two different models are scored below, and the distinction is the whole
reason this section was rewritten:

- **rolling p50** — the median across
  300 simulated curve paths of `rolling.rolling_intrinsic`, which re-solves
  at every monthly rebalance and commits the front month. `backtest.score`
  reads it off `rolling.scenario_table` itself, so the scored statistic
  cannot drift from the shipped one. It published as `base` until this
  measurement was acted on; it now ships as the centre of the band and of
  the Monte Carlo, and **`base` is the seasonal median** — see *`base` is
  the seasonal median now* below.
- **deterministic** — `solve.solve_schedule`, one solve on the point curve.
  This is what the backtest used to score while the forecast shipped the
  rolling median, so **the published verdict was about a cousin of the
  model, not the model.** It is kept as the regression oracle.

`backtest.score` + `backtest.scorecard` / `backtest.level_rmse`, over **18
origins / 102 origin-horizon pairs, 2024-12 to 2026-05 — one and a half
storage cycles** (70 month-end origins were considered; 37 were skipped for a
thin strip — fewer than two Waha basis contracts quote that far back — 8 for
a short strip, 7 for a non-contiguous one; **zero** were skipped for a failed
calibration). `zero`, `persistence` and `seasonal` are recomputed on these
same 18 origins by `benchmarks.score_benchmarks`, never the published
2.836 / 4.113 / 2.467 from 64 different origins above. Reported on both
footprints, per `eia.py`'s standing promise and because New Mexico is 81% of
the asset: `inv_start_bcf` runs **9.4–18.7 Bcf** Texas-only against
**43.3–67.2 Bcf** for the full footprint.

**The configuration scored is the configuration shipped**, which it previously
was not: `backtest` used to carry its own `PATHS = 200, SEED = 0` against the
live path's 300/7. Both now read `rolling.PATHS` and `rolling.SEED`, one
home, and a test fails if either module grows a local copy again. Everything
below is **300 paths at seed 7, one seed**, which is why the figures are
quoted to two decimals: at 300 paths the seed alone moves the headline by
0.12 Bcf (4.99 at seed 0, 4.87 at seed 7) — as much as the entire 100→300
path-count spread, so the path-count ladder conflates the two and nothing
here should be read to a tenth of a Bcf.

**The source of every number here is the snippet below, not a generated
artifact.** `runs/report/backtest_scorecard.json` exists on the machine
these figures were measured on, but **nothing in this repo writes it** — it
was assembled by hand from one run, it is git-ignored, and `src/report.py`
does not touch it. Treat it as a transcript, not as output: it is not
regenerated when anything changes, so it can silently disagree with this
page. Reproduce the numbers directly instead:

```python
import sys; sys.path.insert(0, "src")
import backtest, pandas as pd
tidy = backtest.load_backtest_curve()
hist = pd.read_csv("runs/history/facility_history.csv")
for extra, label in ((backtest.DEFAULT_EXTRA, "TX+NM"), (None, "TX only")):
    for method in ("deterministic", "rolling"):   # `rolling` is what ships
        scored = backtest.score(hist, tidy, extra=extra, method=method)
        print(label, method, backtest.scorecard(scored))
```

`method="rolling"` defaults to `rolling.PATHS` paths at `rolling.SEED` — the
same constants `forecast.py` ships, which is the point — and costs about ten
minutes per footprint on one core. `method="deterministic"` is seconds.

### Change MAE per horizon, in Bcf — the primary metric, and the losing one

**Read this table before the overall row, not after it.** One sixth of every
overall figure — horizon 1 — compares the rolling method with itself, for
the structural reason given below, and drags the rolling column toward the
deterministic one.

**Texas + New Mexico (the shipped footprint, 73.4 Bcf), 18 origins:**

| horizon | pairs | **rolling p50 (band centre)** | deterministic | zero | persistence | seasonal |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 18 | 5.28 | 5.28 | 3.61 | 5.73 | **3.01** |
| 2 | 18 | 4.52 | 4.79 | 3.09 | 5.39 | **2.80** |
| 3 | 18 | 3.79 | 4.13 | 3.01 | 4.42 | **2.84** |
| 4 | 17 | 4.86 | 5.28 | 2.96 | 4.26 | **2.85** |
| 5 | 16 | 5.70 | 5.94 | 3.09 | 5.19 | **2.88** |
| 6 | 15 | 5.23 | 7.69 | 3.06 | 4.93 | **3.02** |
| **overall** | **102** | **4.87** | 5.45 | 3.14 | 4.99 | **2.90** |
| **excl. horizon 1** | **84** | **4.78** | 5.48 | 3.04 | 4.83 | **2.87** |

**Texas only (19% of the asset; the explicit opt-out), 18 origins:**

| horizon | pairs | **rolling p50 (band centre)** | deterministic | zero | persistence | seasonal |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 18 | 2.53 | 2.53 | 2.16 | 2.74 | **1.85** |
| 2 | 18 | 2.08 | 2.19 | 1.90 | 2.91 | **1.73** |
| 3 | 18 | 1.75 | 2.13 | 1.82 | 2.27 | **1.72** |
| 4 | 17 | 2.33 | 2.58 | 1.84 | 2.59 | **1.78** |
| 5 | 16 | 2.83 | 3.05 | 1.91 | 2.89 | **1.88** |
| 6 | 15 | 2.55 | 3.59 | 1.86 | 2.61 | **1.95** |
| **overall** | **102** | **2.33** | 2.64 | 1.92 | 2.67 | **1.81** |
| **excl. horizon 1** | **84** | **2.29** | 2.67 | 1.86 | 2.65 | **1.81** |

**What the table says, in order of how much it matters:**

1. **Rolling still loses to the seasonal median at every horizon on both
   footprints, and to forecasting zero change at every horizon but one.** On
   the shipped footprint it is 1.7 Bcf worse than zero and 2.0 Bcf worse than
   seasonal overall — 55% and 68% worse — with no exceptions at all. The one
   exception anywhere is Texas-only horizon 3, where rolling's 1.75 edges
   zero's 1.82 by **0.07 Bcf**: a margin smaller than the 0.12 Bcf the seed
   alone moves the headline, on 19% of the asset, at one horizon, and it
   still loses to seasonal's 1.72 in the same cell. That is not a win and it
   is not claimed as one. **Publishing this loss is the result**, not a
   failure to find one.
2. **Rolling is a materially better forecast than the deterministic LP**:
   4.87 against 5.45 overall, 4.78 against 5.48 once horizon 1 (where they
   cannot differ) is removed, and better at every horizon where the two are
   free to differ. The largest gain is horizon 6, **7.69 → 5.23 Bcf**. The
   mechanism the plan bet on — averaging many corner solutions produces an
   interior forecast — **is real.** It is simply not worth 2 Bcf.
3. **The deterministic LP's error grew with horizon (5.28 → 7.69); the
   rolling median's does not** (5.28 → 5.23, peaking at 5.70). That is the
   same mechanism seen from the side: the further out a month is, the more
   the paths disagree about it, and disagreement is the only thing producing
   an interior answer.
4. **Persistence is the only baseline either method beats — and on the
   shipped footprint the rolling method does not beat it, it ties it.** The
   overall margin there is 4.87 against 4.99: **0.117 Bcf, smaller than the
   0.121 Bcf the seed alone moves the rolling column** (the two round to the
   same 0.12, which is the point), and rolling loses to persistence at
   horizons 4, 5 and 6 outright. At seed 0 the sign flips —
   rolling 4.9926 against persistence 4.98864 — while all three baselines
   are bit-identical across the two runs, because only the rolling column
   is a Monte Carlo statistic. So the honest statement on the shipped
   footprint is that **rolling beats the deterministic LP and is
   indistinguishable from persistence at the seed resolution available.**
   Point 1 above applies exactly this caveat to the one cell that favours
   the model against zero change; it has to be applied here too, where it
   cuts the other way. On Texas-only rolling does beat
   persistence at every horizon. Persistence repeats one large change every month, so it is
   a genuinely weak baseline here — beating it is not a claim worth making,
   and **`validated` does not flip on it.** It flips on winning: not on
   having been measured, not on beating only persistence, and not on beating
   only the deterministic cousin. It stays `false`.

The hypothesis this README opens with — "the schedule implied by the forward
curve should predict realized injections and withdrawals better than a
seasonal average" — **is rejected by this measurement, for the model that
actually ships, at the configuration it actually ships at.**

### Horizon 1 cannot differ between the two methods — structurally

The first rebalance is taken on the **observed** curve (`simulate_paths` puts
it at index 0 of the rebalance axis, so every path starts from today), from
the same opening inventory, the same ratchet envelope and the same pinned
salvage credit — `rolling.fixed_salvage` pins exactly the value
`solve_schedule` computes internally, so it is the same model instance and
not merely a similar one. Every path's opening solve is therefore the
identical LP, and the median of identical numbers is the deterministic answer
**exactly**: measured max absolute difference **0.0 across all 18 origins**,
at any path count.

Two consequences a reader of the scorecard has to know:

- **The overall row understates the improvement.** A sixth of it is the
  rolling method scored against itself. The honest comparison of the two
  methods is the *excl. horizon 1* row — 4.78 against 5.48, a 0.70 Bcf gap
  rather than the 0.58 the overall row shows.
- **Horizon 1's band is degenerate by construction**, not because the
  schedule happens to be bang-bang there. A p05 = p50 = p95 at horizon 1 is
  a definition, not a measurement, which is why the coverage figures below
  are led by the excl.-horizon-1 number.

`test_the_two_methods_cannot_disagree_at_horizon_one` pins this, because a
reader who does not know it will misread the horizon-1 row as two models
agreeing.

### The magnitude defect, measured directly rather than inferred

This is the mechanism the plan bet on, so it is measured rather than read off
the MAE. Shipped footprint, 18 origins / 102 pairs, 300 paths, one seed.
"Monthly rate cap" is that origin's own observed peak rate in the direction
taken × days in the target month.

| statistic | deterministic | **rolling p50** | realized |
|---|---:|---:|---:|
| mean \|value\|, Bcf | 6.13 | **5.11** | **3.14** |
| share \|value\| > 6 Bcf | 0.686 | 0.578 | 0.186 |
| share \|value\| ≥ 0.9 × monthly rate cap | 0.402 | 0.294 | 0.069 |
| direction right | 0.627 | 0.569 | — |

**Definitions matter here and the previously published diagnosis did not
state one.** It quoted "69% of rows cornered against 19% in reality"; the
`|value| > 6 Bcf` row above reproduces that pair at 0.686 / 0.186, so that is
the definition it was using, and it is kept so the comparison is
like-for-like. The rate-cap row is the sharper definition and tells the same
story one notch lower.

**Partly right, and not right enough.** Averaging does pull the forecast off
the corners — mean |value| falls 6.13 → 5.11 against a realized 3.14, closing
a third of the excess, and the share within 10% of a rate cap falls from 40%
to 29%. But the p50 is still **1.6× too large**, and the reason is that the
paths do not produce interior schedules. Applying the same rate-cap
definition to each of the **32,400 individual path-month decisions**, 34.8%
of them sit within 10% of a cap — barely above the 29.4% of the medians they
produce. The paths are the same bang-bang schedules at different corners, and
the median of a near-binary variable is usually itself a corner. What
interior value exists comes from disagreement *between* paths, and there is
not enough of it.

Texas-only, for completeness: mean |value| 2.54 → 2.07 against a realized
1.92, and the cap-corner share 0.373 → 0.226 against 0.137. Same direction,
smaller asset.

**On the shipped footprint, direction is the one thing the schedule gets more
right than wrong**: 62.7% (deterministic) and 56.9% (rolling) of non-zero
months point the right way while the magnitude is 1.6–2.0× too large. A
signal that is directionally informative and badly scaled is a signal that
wants a **fitted weight**, not a physical constraint — which is the case for
the V2 hybrid below.

**That claim is footprint-specific, and the Texas-only numbers cut against
it:** 49.0% (deterministic) and 46.1% (rolling) — a coin flip or slightly
worse. New Mexico is 81% of the asset and is where the directional signal
lives, which is consistent with it being the slow seasonal depleted-field
cycle the forward curve can actually say something about; but it means the
V2 case rests on the footprint with the *assumed* publication lag, not on the
one with read-per-report vintages. Worth knowing before fitting anything.

### The band is not a 90% interval, and it already crosses into the contract

`forecast.py` ships `p05` and `p95` as first-class scenarios on the shared
output contract. Here is what they are worth, on the shipped footprint at the
shipped configuration:

| horizon | p05 = p50 = p95 | mean p95 − p05, Bcf | coverage of the nominal 90% band |
|---:|---:|---:|---:|
| 1 | **1.000** | 0.00 | 0.000 |
| 2 | 0.444 | 5.56 | 0.389 |
| 3 | 0.167 | 9.71 | 0.611 |
| 4 | 0.059 | 11.96 | 0.647 |
| 5 | 0.000 | 13.23 | 0.938 |
| 6 | 0.000 | 14.70 | 1.000 |
| overall | 0.294 | 8.92 | 0.578 |
| **excl. horizon 1** | **0.143** | **10.84** | **0.702** |

**The number that indicts the band is 70.2%, not 57.8%.** The 0% at horizon 1
is a *definitional* consequence of a degenerate single-point interval — an
interval of width zero cannot contain anything — so the blended 57.8% mixes a
structural zero into an empirical statistic. Excluding horizon 1, **a
nominally 90% band covers 70.2% of outcomes** (84 pairs, one seed). And it
misses in opposite directions at the two ends of the strip: at the front it
is a point forecast, at the back it swallows 94% of outcomes at horizon 5 and
**every single one** at horizon 6, because at **14.7 Bcf wide it would contain
almost any outcome** — against a mean
realized absolute monthly change of **3.14 Bcf**. That is not a calibrated
distribution. It is a point forecast at the front and an uninformative
interval at the back.

**Texas-only is worse, not better**: 56.0% coverage excluding horizon 1
(46.1% blended), 19.0% of months degenerate, mean width 4.37 Bcf against a
mean realized absolute change of 1.92 Bcf. Scaling the footprint down does
not scale the band down with it.

**And p25/p75 ship too, and were never scored at all.**
`forecast.to_contract` emits `p25` and `p75` as first-class contract
scenarios alongside p05/p95, but `backtest.score` records only
`model_p05_bcf` and `model_p95_bcf` — so the nominal **50%** inner interval
has **no measured coverage in either direction**, not a bad one. A reader
told that p05/p95 are not a 90% interval would reasonably assume the inner
pair had been checked. It has not, and the per-row warning on the contract
file now says so on the p25/p75 rows themselves.

**Where this crosses a boundary, and what is deliberately not being done
about it.** `forecast.to_contract` writes p05/p95 straight onto the shared
contract's `p05` and `p95` scenario rows; `pricing/contract.py` lists them
among the nine scenarios every component may emit; and the balance in
`pricing/tests/test_balance.py` is built across `base`/`p05`/`p95`. The only
magnitude guard the contract has is applied to **`base` rows only, explicitly
so that wide scenario bands cannot trip it** — and in Bcf/d a 14.7 Bcf/month
band is about ±0.24 Bcf/d, comfortably inside even the `base` band it is
exempt from, so **nothing downstream would flag it either way.**

Nothing here changes `pricing/contract.py` and nothing here stops emitting
the band: that is a decision about what the pricing model consumes, and it
belongs to whoever owns that interface, not to this component's README. What
this section is for is to make the decision possible in full knowledge:

> **p05/p95 from this component must not be described as a 90% interval.**
> Measured coverage is 70% against a nominal 90% on 84 point-in-time pairs,
> 0% at horizon 1 by construction, and 94–100% at horizons 5–6 for lack of
> sharpness. **p25/p75 have never been scored at all.** And 70% is itself
> optimistic for the live band, which was simulated on a different, less
> volatile curve panel and comes out narrower — see *The verdict was
> measured on a different curve panel*.
>
> This warning is carried in three places, because a consumer reads one of
> them: `summary.json`'s `scenario_band` block, this README, and — since
> this fix wave — the `method` column of `net_storage_contract.csv` itself,
> on the p05/p25/p75/p95 rows, which is the only file the pricing model
> actually opens.
>
> All three are prose, and a consumer that checks `method` is non-empty and
> then discards it reads none of them. The `band_status` column on the same
> file is the machine-readable part: `degenerate`, `clamped_to_base` or
> `rolling_intrinsic`, one value per period. It says whether there is a band
> at all; it does not say the band is a 90% interval, because it is not.

### Level RMSE over the six-month path, in Bcf — compounding tells a gentler but still losing story

Change MAE scores one month at a time; it cannot see whether a model's errors
cancel over a path or compound along it. `backtest.level_rmse` compounds each
model's own monthly change forecasts from the origin's `inv_start_bcf`, in
horizon order, and compares the resulting level against the actual inventory
at the target month.

**Texas + New Mexico** (same 18 origins / 102 pairs as above; pairs per
horizon fall off the same way, 18/18/18/17/16/15):

| horizon | pairs | **rolling p50** | deterministic | zero | persistence | seasonal |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 18 | **8.01** | **8.01** | 9.75 | 8.95 | 8.98 |
| 2 | 18 | 10.11 | 10.36 | **9.52** | 10.94 | 9.74 |
| 3 | 18 | 12.05 | 11.91 | **9.04** | 12.97 | 11.22 |
| 4 | 17 | 12.36 | 12.36 | **9.47** | 16.13 | 13.19 |
| 5 | 16 | 12.43 | 12.39 | **10.29** | 20.71 | 14.66 |
| 6 | 15 | 13.01 | 12.98 | **10.83** | 26.13 | 14.98 |
| **overall** | **102** | 11.38 | 11.38 | **9.80** | 16.61 | 12.20 |

Compounded, the picture is unchanged and the two methods are indistinguishable
— 11.38 both, because an improvement in the monthly change does not
necessarily survive cumulation. Both are genuinely competitive at horizon 1,
both clearly beat persistence everywhere (its flat-repeat assumption compounds
worst of all, 26.1 Bcf by horizon 6), and both come out slightly ahead of the
seasonal median overall. **Both still lose to the plainest possible baseline,
zero change, at every horizon beyond the first.** Level RMSE softens the
headline; it does not reverse it.

Texas-only, overall: rolling 4.80, deterministic 4.86, zero 3.50, persistence
10.31, seasonal 4.09 — **and that is not the same ordering, in the one
direction that matters.** On the shipped footprint both methods come out
ahead of the seasonal median on this metric (11.38 against 12.20); on
Texas-only **seasonal beats both** (4.09 against 4.80 and 4.86). So the
single metric on which this writeup has the optimizer finishing ahead of
seasonality is a **combined-footprint artefact**, not a property of the
method. What survives on both footprints is the rest of the ordering: zero
change wins, persistence compounds worst, and the two methods are
indistinguishable from each other.

**Read this metric with its caveat**: `level_rmse` cumulates `model_bcf`,
which for the rolling method is a *per-month p50*, and cumulating six medians
is not the median of the cumulated paths. It is the level implied by the
published point forecast, which is what the consumer would compound — but it
is not a quantile of the path distribution, and the docstring says so. A
correct level-distribution score would have to go back to
`attrs["inputs"].scenarios`.

### The third look-ahead channel: the calibration

Scoring the rolling method adds a look-ahead channel the deterministic one
does not have, and it is the one that would have invalidated everything else.
The curve factors that drive the simulated paths are fitted **per origin, on
`tidy[tidy.as_of <= cutoff]` and nothing wider**. One fit outside the loop
would be both faster and wrong: the window grows from **147 joint
observations at the first origin to 488 on the whole panel**, and the prompt
level's estimated daily volatility roughly **triples** across that span, so a
single full-panel fit would leak a later regime into every early origin's
paths while `quote_date`, `report_published_at` and `anchor_observed_on` all
stayed `<= origin` — a self-consistent leak that no row-level assertion
catches.

Every row therefore carries `factor_fit_through`, the latest quote the fit
could have read, and **two tests compare the recorded `Factors` against a
refit on the visible slice** — one synthetic, one on the real panel.

The real-panel one was only aggregates until this task closed it, and the
hole was demonstrated rather than assumed: a calibration fitted on a
**one-month-wider** slice, with the column still reporting the honest cutoff,
**passed** the old test — 147 observations at the first origin become 168,
which is still monotone and still under the 200 the test checked. Only the
synthetic test caught it, and the real panel is where both previous
incarnations of this defect class shipped in this project. The replacement
asserts per-origin equality of the fit itself and fails on that mutation at
the first origin (`168 == 147`).

**Zero origins were skipped for a failed calibration** (`no_factors` 0,
`factor_width` 0); both skip paths are implemented and tested on synthetic
panels built to produce exactly those failures.

### Caveats on this measurement

- **The anchor is uniformly 3 months stale, at every one of the 18
  origins**, and the backtest does not bridge that gap with a nowcast the way
  the live forecast path does — the backtest's starting inventory is simply the
  last published figure.
- **`EIA_ASSUMED_LAG_MONTHS = 2` (`benchmarks.py`) sets the New Mexico anchor
  at every one of the 18 origins.** New Mexico is 81% of the footprint, so
  the entire point-in-time claim for the combined-footprint numbers above
  rests on that one constant. The *mechanism* is tested — New Mexico is held
  back by it, and it is the binding source
  (`test_new_mexico_is_held_back_by_its_assumed_publication_lag`) — but the
  **constant itself cannot be validated**, because EIA publishes no vintage
  dates to check it against. If the true lag is longer, every
  combined-footprint number above is flattered.
- **The New Mexico fixture carries no vintages.** Once a month is
  assumed-published, its *value* is today's fully revised figure, not what
  EIA actually showed on that day — timing-safe, revision-unsafe. This is
  inherited from the pre-existing benchmark code, not introduced here, but it
  flatters every New Mexico-containing number above slightly: a revision-safe
  measurement would likely look somewhat worse, not better.
- **One seed.** The rolling column is a Monte Carlo statistic and only
  `rolling.SEED` has ever been run, with common random numbers across
  origins. The path-count ladder therefore conflates Monte Carlo noise with
  the path-count effect; a second seed would separate them. That is why the
  figures above are quoted to two decimals.
- **18 origins is one and a half storage cycles.** Stated next to every
  number above, and worth stating once more plainly: **this sample will not
  settle the question whichever way it falls.** What it does settle is that
  the model which ships has now been measured, point-in-time, against
  baselines recomputed on its own origins — which was not true before.

### The verdict was measured on a different curve panel from the one that ships

Everything above says "the model that ships", and for the *model* that is
now true. For the **curve panel the model is calibrated on — the one input
this whole plan was built around — it is not**, and nothing said so until
this paragraph.

| | shipped forecast (`forecast.build`) | scored verdict (`backtest.score`) |
|---|---|---|
| curve drop read | `pricing/net-storage/data/` | repo-root `data/` |
| delivery months | **6**, 2026-12 … 2027-05 | **23**, 2025-01 … 2026-11 |
| joint observations | 132 | 488 at the last scored origin |
| variance explained | 89.3% | 83.8% |
| prompt daily vol | 0.107 | 0.324 — **3.03×** |
| mean vol, six levels | 0.093 | 0.215 — **2.32×** |
| term structure peaks at | level **2** | level **1** |

**The two panels share zero delivery months.** Not a subset, not an overlap
— disjoint. The live drop is the six *newest* contracts, the backtest drop
is the 23 that have already delivered or are delivering now, and does not
contain the live six at all. So the scored figures
are a statement about the *method*, measured on a curve panel roughly 2.3×
more volatile than the one the published forecast was actually simulated
on, with a term structure of a different shape. (Volatilities are daily
$/MMBtu moves by promptness level; the ratios are quoted rather than a
second price table because the panel is licensed data.)

**The direction is optimistic, which is why this is stated rather than
filed.** The 70.2% measured band coverage is handed forward to a live band
that is, like for like, *narrower*: mean p95 − p05 past the first delivery
month is **10.38 Bcf** live against the backtest's **10.84**. A narrower
band over a similar error distribution covers less, not more. And a larger
share of the live band is degenerate past the first month — 1 of 5 months
here, against the 14.3% measured. So **70.2% is an upper bound on what the
band beside the forecast would score**, not an estimate of it. The live
band cannot be scored at all: its delivery months have not happened.

None of this changes a published number. It changes what they are evidence
*for*: the method, on a different and more volatile panel. `summary.json`
now carries the same statement in `factors.panel_note`, four lines above
the coverage figure it qualifies.

### Two limits on the calibration every number above rests on

Neither of these is a footnote. They are properties of the data, they bound
how far any figure on this page can be believed, and they are why a second
regime would be worth more than a second model. Both are properties of the
**backtest** panel — the one the figures were measured on, not the one the
forecast is calibrated on; see the section immediately above.

**1. The volatility term structure is a regime mixture, not a curve
property.** The simulation shocks the strip with one unconditional
covariance, fitted in promptness space. Fitted separately by year, that
structure does not merely wobble — it disagrees about its own *sign* (daily
$/MMBtu by promptness, 1 = prompt):

| fitted on | 1 | 2 | 3 | 4 | 5 | 6 | shape |
|---|---:|---:|---:|---:|---:|---:|---|
| 2021–23 | — | — | — | — | — | — | **zero** usable returns |
| 2024 | 0.107 | 0.090 | 0.097 | 0.082 | 0.212 | 0.080 | no term structure |
| 2025 | 0.196 | 0.157 | 0.150 | 0.162 | 0.160 | 0.329 | **inverted** |
| 2026 | 0.492 | 0.428 | 0.159 | 0.148 | 0.176 | 0.191 | strongly Samuelson |

2021 and 2022 have no Waha basis leg quoting at all, and 2023 yields **zero**
joint observations, so those rows are not thin — they are empty. The pooled
prompt volatility is therefore 2026-driven and the pooled deferred wing
2025-driven. No promptness return in this panel predates **2024-01-02**, and
the six-level joint window the correlation is estimated from — days on which
all six levels moved, and the day before too — begins **2024-06-03** and
contains **488 days**. So **the effective sample is under two years of moves
across three calendar-year regimes**, not the six years the panel's delivery
months span. The webinar
conditions its covariance on the front month and keeps twelve matrices. One
unconditional matrix is *not* a thin approximation to that here — it
averages three regimes that disagree about whether volatility rises or falls
into delivery. Any extrinsic uplift inherits that, and so does every band
width quoted above.

**2. No implied vols, so no basket-of-spread-options method.** The webinar
prefers implied volatilities and builds a basket of spread options on them.
Waha options are unentitled here and Henry Hub implieds were never pulled,
so this component calibrates from realized daily moves and implements two of
the webinar's three methods: intrinsic, and rolling intrinsic. **That is a
deliberate departure, not a reproduction** — the method the webinar itself
treats as preferred is the one that is missing, and nothing here should be
read as "the webinar, reproduced".

### What the webinar's own claim does hold

Two results that came out well, both on the live book at 300 paths and one
seed. Neither rescues the forecast above; both say the heuristic behaves as
advertised on the quantity it is advertised about.

**The monotonicity claim holds, in its sharp form.** What is non-negative is
the *increment at each rebalance*, not the aggregate: the plan already held
stays feasible for the remaining subproblem, so re-optimising at the new
prices cannot value the remaining plan below the carried one. Over **1,500
per-rebalance increments** (300 paths × 5 rebalances) the worst is
**−2.98e-8 dollars** — one ULP of float64 on an objective of order 1e8 —
nothing is below −1e-4, and 69% are exactly zero. Against the intrinsic, the
distribution of rolling-intrinsic value is one-sided as claimed: its minimum
and p05 are *exactly* the intrinsic, p50 is +3.83%, p95 +17.43%, the maximum
+24.81%, and **0 of 300 paths value below intrinsic**. Mean uplift **$6.02M
(+5.32%)**.

**The realised *physical* value does fall below intrinsic, and the cause is
price risk, not rebalancing.** Valuing each path's committed schedule at the
prices it was actually struck at, 80 of 300 paths land below intrinsic (worst
−14.70%). The decomposition attributes it: unhedged price risk has mean
−$139k with a standard deviation of **$12.0M** and is negative on 47% of
paths, against rebalancing's **+$5.4M** physical gain; on the 80 shortfall
paths specifically, −$11.9M of price risk against +$7.1M of rebalancing gain.
So rebalancing is **never the sole cause** of a shortfall — though it is not
unconditionally benign either: one of those 80 paths also carries a small
negative physical gain (−$27,813).

**There is no hedge ledger, by decision.** The loop re-optimises the physical
schedule and commits the front month; it does not hedge the intrinsic forward
at t0 or hedge each increment as it is captured, which is what the webinar's
aggregate claim assumes. That is why "realised physical value" and "rolling
intrinsic value" are two different columns above. **If dollar P&L with hedges
is ever wanted, the hedge ledger is the first thing to build** — not a
better optimizer.

### V2 decision, made on evidence, not implemented here

The design that produced this component names a fallback for exactly this
outcome: if the schedule loses to the seasonal median, use the **LP schedule
as one feature alongside seasonality and inventory level in a simple
regression**, rather than the optimizer's raw output on its own.

**This measurement is the evidence that fallback is warranted, and it now
says *why* it is the right shape of fix.** The signature in the numbers above
is a signal that is directionally informative and badly scaled: on the
shipped footprint, direction is right on **62.7%** (deterministic) and
**56.9%** (rolling) of non-zero months while mean |value| is 1.6–2.0× the
realized magnitude. (On Texas alone it is a coin flip — 49.0% / 46.1% — so
the hybrid's case rests on the combined footprint; see above.) A physical
constraint
cannot fix that — the optimizer is already solving its own problem correctly,
and making it *more* correct (the rolling method) moved the magnitude a third
of the way and the MAE by 0.6 Bcf against a 2.0 Bcf gap. What a
directionally-informative, badly-scaled regressor wants is a **fitted
weight**, which is exactly what a regression gives it and what a schedule
cannot.

Note what the rolling result does *not* license: "the sign is right, so just
scale it down". Losing to zero change as well as to seasonal rules that out —
a shrunk schedule converges on zero, and zero is already 1.7 Bcf better.

**This is a V2 decision, recorded here and not implemented, prototyped, or
scheduled by this task.**

## `base` is the seasonal median now

The measurement above was acted on. **The contract's `base` is the seasonal
median; every other scenario is still rolling intrinsic.**

The reason is only that it is the better estimate: over the same 18
point-in-time origins, the rolling p50 scores **4.87 Bcf change MAE** and the
seasonal median **2.90**, and the seasonal median wins at every horizon on
both footprints. A component whose headline number is the worse of two
estimators it has already measured is publishing a preference, not a
forecast.

- **What the seasonal median is.** The median of the *published*
  same-calendar-month changes, requiring at least two of them —
  `benchmarks._forecast`'s own rule, now also reachable forward through
  `benchmarks.seasonal_forecast`, so the number that ships and the number
  the backtest scores come from one function. Strictly point-in-time: a
  month enters only once the RRC had published it, and New Mexico only once
  `assumed_publication` says the EIA had. At the 2026-11-11 as-of that is 91
  known monthly changes, the last of them 2026-08, and 7–8 observations per
  calendar month.
- **Everything else is unchanged.** p05/p25/p75/p95, warm/cold/
  high_production/low_production, the Monte Carlo and `s_net_paths.csv` are
  all still rolling intrinsic. The LP is not deleted or down-weighted; it is
  no longer the thing in the middle.
- **`validated` stays `false`.** That flag tracks this component's
  hypothesis — that a forward-curve-implied schedule predicts realized flows
  better than a seasonal average — and the hypothesis lost. Publishing the
  benchmark as `base` is a retreat to the better measured estimator, not a
  model that beat its nulls; there is now no model in `base` at all. The
  seasonal median's own margin is thin and in-sample besides: 2.90 Bcf
  against forecasting zero change's 3.14 on these 18 origins (2.467 against
  2.836 on the 64-origin bar above), measured on months that have already
  happened and never on the six it is now being used to forecast.

### The band had to be clamped to contain it

Base and band now come from two different models, and nothing made the
rolling band contain the seasonal base. On the live forecast it did not:

```
2026-12  base -0.76  rolling band [-10.49, -10.49]   base OUTSIDE
2027-01  base -4.86  rolling band [ -7.94,  -7.94]   base OUTSIDE
```

Shipping that puts **`p05` above `base`**, which inverts what the scenario
means for anything that reads the lower tail as a downside. So the outer
band is clamped to contain the base — `p05 = min(rolling_p05, base)`,
`p95 = max(rolling_p95, base)`, and the same for `p25`/`p75` — the clamp is
recorded in that row's `method`, and `p05 <= p25 <= base <= p75 <= p95` is
asserted on every emitted row.

The clamp only ever *widens*. The extra width is not new information about
the future: it is the distance between two models' point estimates, so the
0.702 measured coverage — which was measured on the unclamped band, on a
different curve panel — describes the shipped band even less well than it
did before. `summary.json` now carries both widths, labelled.

### `band_status`, because a warning in prose is not readable by a consumer

An integration review found that **17 of the 21 contract periods carried a
completely degenerate band** (`p05 == p25 == base == p75 == p95`): all 14
`day` rows, the `bom` row, and 2026-12 and 2027-01. A consumer that reads
only `period_type == 'day'` rows therefore got a band with no spread at all,
and a CVaR term over it collapses to the expectation. The same review found
that the caveats this component writes into `method` are invisible to that
consumer: it checks the column is non-empty and discards the content.

`contract.py` allows extra columns after the core ones, so the file now
carries a **`band_status`** column that can be branched on without parsing
English:

| value | meaning |
|---|---|
| `degenerate` | `p05 == p95` after clamping — no spread at all |
| `clamped_to_base` | the clamp widened this period's band |
| `rolling_intrinsic` | an unmodified rolling band |

On the current run that is **19 `clamped_to_base`, 2 `rolling_intrinsic`,
0 `degenerate`** out of 21 periods — the 17 degenerate periods are gone,
because seasonal and rolling disagree on every month. Read that as the
ordering being repaired, not as risk being discovered: on **17 of the 21
periods** — the `bom` row, all 14 `day` rows, 2026-12 and 2027-01 — the whole
rolling band sat *below* the seasonal base, so the clamped band is
**one-sided**: a downside spread, and `p75 == p95 == base` with no upside at
all. `band_status` says `clamped_to_base`; it does not say the band is
two-sided, and nothing here has made the front of the curve less degenerate
than it really is.

## The forecast, and seven things the build turned up

`python src/forecast.py runs/history/facility_history.csv runs/forecast` runs
the whole chain: history → nowcast the unobserved months → asset parameters →
Bloomberg curve → PCA factors → rolling intrinsic → scenarios.

Current output (curve of 2026-11-11, 300 paths), `S_net` in Bcf:

| | Dec 26 | Jan 27 | Feb 27 | Mar 27 | Apr 27 | May 27 | total |
|---|---:|---:|---:|---:|---:|---:|---:|
| **seasonal median — ships as `base`** | **−0.8** | **−4.9** | **−4.1** | **+1.7** | **+2.7** | **+3.7** | −1.6 |
| rolling intrinsic median (band centre, *not* `base`) | −10.5 | −7.9 | −5.4 | +7.1 | +6.8 | +6.9 | † |
| mean | −10.5 | −7.9 | −3.5 | +3.8 | +4.5 | +3.5 | **−10.0** |
| rolling p05 … p95, as simulated | — | — | −5.4…+6.4 | −4.6…+7.1 | −6.2…+6.9 | −8.1…+7.1 | −27.9 … +8.1 |
| **shipped p05 … p95, after the clamp** | −10.5…−0.8 | −7.9…−4.9 | −5.4…+6.4 | −4.6…+7.1 | −6.2…+6.9 | −8.1…+7.1 | |
| `band_status` | clamped | clamped | clamped | rolling | clamped | rolling | |

† deliberately blank: the six monthly rolling medians sum to −3.1 Bcf while
the median of the summed paths is **−8.3 Bcf**. A median does not add up,
which is the same caveat the level-RMSE metric carries above, and the reason
the total is reported as a quantile of the path sums rather than a row sum.
The seasonal row's −1.6 Bcf *is* a plain sum of six per-month medians and
carries the same warning: it is not the median of any distribution of totals.

The two medians are the same picture `monte_carlo.png` and
`s_net_scenarios.png` now carry: the seasonal median is drawn on both, as a
dashed series across the simulated decisions, so the distance between what a
price-responsive optimiser would do and what operators have historically done
is visible without opening a second file.

The December and January bands above are the clamp doing its job and nothing
more: their rolling bands are single points, so the shipped band runs from
that point to the seasonal base and has no upside at all.

The optimizer is far more aggressive than seasonality: sell into the winter
strength and refill into the spring collapse. **This has now been measured —
as the rolling median in the table above, not as a deterministic cousin of
it — and it loses, which is why that row is no longer `base`.** See *Measurement*: the rolling p50's change forecasts are worse than
the seasonal median at every horizon on both footprints, and worse than
forecasting zero change at every horizon but one — Texas-only horizon 3, by
0.07 Bcf, which is smaller than the seed's own effect on the headline
(18 origins / 102 pairs, one seed). The aggressive schedule above
is not one the backtest supports, and the band beside it is not a 90%
interval.

Seven things worth knowing, each of which changed the model:

1. **Nameplate rates are unusable in a monthly model.** The seven facilities'
   deliverability sums to 1.763 Bcf/d, but the largest monthly move in seven
   years averaged 0.38 Bcf/d — 22%. Fed nameplate, the LP cycled the entire
   basin in a single month (41 Bcf). Rate caps are now calibrated to observed
   monthly throughput, which is conservative the other way: the future may
   exceed the past.
2. **Discounting a forward curve creates phantom trades.** Forward prices are
   already prices for future delivery, so discounting them makes the model
   sell early and buy back late purely to earn the discount — visible as
   cycling against a perfectly flat curve. Off by default for scheduling.
3. **A hard terminal condition pins the answer.** With `inventory_end =
   target`, total `S_net` is forced to `target − start` and every scenario
   collapses to pure timing. Replaced with a salvage credit on ending
   inventory, which leaves the total endogenous.
4. **Salvage has to be fixed from the full strip.** Recomputed at each
   rebalance it eventually equals the final month's own price, making that
   month's decision exactly break-even and arbitrary — May came out 0.00 on
   every path until this was fixed.
5. **The schedule is bang-bang, so the Monte Carlo spreads prices but not
   decisions.** After one month of simulated drift, January prices span
   **0.54× to 1.50×** their own starting forward — and the 300 paths still
   produce only **42 distinct schedules**, with **39% of them identical** and
   December the same on all 300. One month of prompt volatility is about 31%
   of the average forward level, while the curve's own high-to-low spread is
   **3.6× one month of volatility** (its dearest month is 3.0× its
   cheapest), so the optimizer slams to the same rate bound almost
   regardless of price; only from February does enough drift accumulate to
   flip the ranking. That is real LP behaviour, not a simulation failure, and
   it is why `monte_carlo.png` shows paths rather than a fan — a fan hides
   it. Quoted as ratios deliberately: the underlying curve is licensed data.
   **Walking the loadings in by promptness loosened this** — the identical
   schedule share was 59% when every delivery month was shocked with the same
   prompt loadings, and the front two months are still degenerate.
   **December's degeneracy is not bang-bang at all, though, and calling it
   that overstates the LP's part in this.** The first calendar column is
   **never shocked at any rebalance**: `_step_loadings` hands strip position
   `j` the loadings of promptness `j − step + 1`, which is `0` or less for
   `j = 0` at every step, so column 0 carries zero loadings throughout and
   its cross-path standard deviation is zero to float precision on every
   rebalance row. Its decision is then taken at step 0 on the **observed**
   curve, before any shock is drawn. December is identical on all 300 paths
   by construction, exactly as horizon 1 is in the backtest. January is the
   genuine bang-bang case: its column *is* shocked at the rebalance that
   commits it (cross-path sd 0.47 $/MMBtu) and the committed decision comes
   out the same anyway.
6. **The zero floor broke the martingale property.** Flooring simulated
   prices at zero is one-sided, so it lifted the mean most on the cheap
   months, which is exactly where this curve sits. A forward curve should
   satisfy `E[F_t] = F_0`; each simulation step is now re-centred after
   flooring, and a test enforces it.
7. **The nowcast works, and I predicted it would not.** I expected EIA weekly
   regional storage to be swamped by scale. The Mountain region's correlation
   with the footprint's de-seasonalised monthly change is **+0.62, essentially
   unchanged after removing seasonality**, because New Mexico is 81% of our
   footprint and a large share of that region. South Central behaves as
   predicted (+0.66 raw, +0.26 residual). Mountain is published within a week,
   against two-to-four-month-old facility data.

## Reporting lag is read, never assumed

The RRC publishes each month's figures one to four months later, and the lag
drifted over the series (mean 2.1 months in 2019, 1.25 in 2024, 2.0 in 2026).
Each report's publication date comes from its PDF creation timestamp, so at any
origin the model sees only what had actually been published. In practice the
last observed inventory is **2–4 months behind the origin (median 3)**, so a
six-month forecast projects three to eight months past the last observation.

Two tests guard this, both mutation-checked by deliberately removing the lag
filter: `test_every_origin_forecasts_from_stale_data` and
`test_truncating_future_reports_does_not_change_past_forecasts`.

## Charts and fitting report

`python src/report.py runs/history/facility_history.csv` writes `runs/report/`:

| File | Shows |
|---|---|
| `FITTING.md` | what was fitted, on what data, over what period |
| `inventory_history.png` | Texas facilities stacked; New Mexico on its own panel |
| `seasonality.png` | monthly change by calendar month |
| `error_by_horizon.png` | error per horizon for all three null models |
| `trajectory.png` | realized inventory against six-month projections |
| `forecast/monte_carlo.png` | simulated curves, inventory paths, decisions taken |
| `forecast/s_net_scenarios.png` | S_net fan with the driving curve beneath |
| `scores_permian_basin.csv`, `scorecard.json` | every scored forecast, and the summary |

**Three things are fitted, and this section used to say none were.**
`simulate.fit_factors` fits a 3-factor PCA, six per-promptness daily
volatilities and a 6×6 correlation — on the whole visible panel, with no
holdout — and the nowcast fits one more parameter. `FITTING.md` now names
all of them, and names the curve panel they are fitted on, which its Inputs
table did not list at all.

What has **no** fitted parameters is the scoreboard: the seasonal benchmark
is a non-parametric rule (median of prior same-calendar-month changes
published by the origin), so there is no training split and nothing to
overfit, and the optimizer itself is an LP on observed rate caps and
estimated ratchets.

One tuning choice *was* made with a scored MAE in view: **the Monte Carlo
path count (`rolling.PATHS`)**. It was chosen on where the scored statistics
stop moving rather than on which count scored best. The ladder that sized it
is a single draw at seed 0, and the seed alone moves the scored MAE by 0.12
Bcf, so neither "the shipped 300 is the least flattering of the four" (true
at seed 0) nor "4.87 beats three of the four" (true at the published seed)
is evidence about the count — the ladder cannot separate the two effects.
At 18 origins there is no room to carve a holdout either, so the audit is
the statement, not a split.

The trajectory chart earned its place immediately: it exposed a bug where the
projected path was anchored to the last *published* inventory and then jumped
straight to origin+1, silently skipping the two to four unobserved months in
between and biasing every path upward. Level errors compound, so the path is
now projected across the gap as well.

## Parsing the G-3 reports

The G-3 covers 44 facilities **statewide** — Bammell, Katy, Clear Lake, North
Lansing and the rest. All 44 are parsed, but only the five Permian ones feed
the model; the other 39 exist so that every row can be summed against the
report's own published TOTALS, which is what catches a dropped row.

Seven years of layout drift, and five conventions that each silently drop or
corrupt a facility. Figures are therefore assigned by **arithmetic**, not
geometry — the change column is working gas minus prior year, with a dashed
prior year counting as zero.

| Convention | Effect if mishandled |
|---|---|
| Blank operator cell means "same as above" | row dropped (`Clemens`) |
| Trailing asterisk footnotes a figure, and the published totals exclude it | row dropped (`Pierce Junction`, 1,382 MMcf) |
| A cell left empty rather than dashed | every later figure slides one column left |
| Character columns drift up to 25 chars between rows | position alone cannot identify a column |
| Two figures collide into one cell, in either order | `'3,337(281)'`, `'5,100-'`, `'3,8124'` |

`max_withdrawal_mmcf_d` and `working_gas_mmcf` are what the model consumes, so
a mismatch there raises. The secondary columns are recorded instead: the RRC's
own preliminary subtotal omits Trinity Gas Storage in July 2024, the month it
was added, by exactly its 5,766 MMcf. That is their arithmetic, not ours, and
it is the only discrepancy in the whole series.

## Run it

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m amplpy.modules install highs

# cache the G-3 series and build the inventory history
.venv/bin/python src/refresh.py data_cache/reports runs/history

# configs, scorecard, charts, fitting report
.venv/bin/python src/report.py runs/history/facility_history.csv

# the forecast itself
.venv/bin/python src/forecast.py runs/history/facility_history.csv runs/forecast

.venv/bin/python -m pytest tests/ -q
```

`--offline` on `refresh.py` reuses the cache without touching the network. The
RRC's WAF rejects descriptive user agents, so requests go out as plain
`Mozilla/5.0` with low concurrency.

## Assumptions

Everything the G-3 does not publish is declared in the config files with a
`provenance` entry marking each value `reported`, `observed` or `assumed`.

- **Injection capacity equals the reported withdrawal rate.** Grounded, not
  guessed: observed maximum monthly injection and withdrawal rates are
  symmetric within 9% at all five Texas facilities (ratios 0.91–1.04), pinned
  by `test_injection_and_withdrawal_rates_are_observed_to_be_symmetric`.
- **Working capacity is the observed peak**, a lower bound on certificated
  capacity.
- **New Mexico's EIA lag is assumed at 2 months**, since EIA publishes no
  vintage dates. Texas lags are read per report.
- Fuel retention, fees, bid/ask spread and ratchets are not public; they are
  model inputs to be sensitivity-tested, not data.
- Monthly periods, a simplification. Note the direction reversed once rates
  were calibrated: fed nameplate the model *over*-predicts wildly, so the
  caps now bind hard and the Dec–Feb schedule sits on them.
- **Rate caps are the observed extremes**, so the model cannot schedule more
  movement than has ever been seen. If the future is more volatile than the
  past, `S_net` is understated.
- **The nowcast is one parameter** (beta on the Mountain residual), fitted
  point-in-time on 67 overlapping months.
