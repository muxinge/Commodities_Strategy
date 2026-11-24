# Permian net storage — quantity forecast

Produces **`S_net`: net storage in Bcf per month** for the Permian gas
balance, signed so `+` is net injection (storage acts as demand) and `−` is
net withdrawal. A **quantity forecast only** — no trading signal, no hedge
ratios, no dollar valuation in anything it hands downstream.

**`validated: false`, and the hypothesis was tested and rejected.** The
component's premise was that storage operators respond to forward spreads, so
the schedule implied by the forward curve should predict realized injections
and withdrawals better than a seasonal average. Over 18 point-in-time origins
the rolling-intrinsic median scores **4.87 Bcf change-MAE against the seasonal
median's 2.90 and zero-change's 3.14**. It loses to the seasonal median at
every horizon on both footprints. **`base` therefore ships as the seasonal
median**; the band, the Monte Carlo and every other scenario stay rolling
intrinsic.

Publishing that loss is the result. `validated` flips on winning, not on
having been measured.

## What this is

**Method.** Rolling intrinsic storage optimization (after the MathWorks
*Natural Gas Storage Valuation* webinar), with `linprog`/`intlinprog` replaced
by AMPL, used as a **forecaster rather than a valuer**: what is kept is the
optimizer's schedule, `x_m − y_m`.

| Path | What |
| --- | --- |
| `src/fetch.py`, `src/refresh.py` | Download and cache the Texas RRC G-3 report series; build the facility inventory history |
| `src/history.py`, `src/facilities.py`, `src/asset.py` | Parse the G-3s, resolve facilities, assemble physical parameters |
| `src/eia.py` | New Mexico's statewide EIA storage series, 440 months, 1990–2026 |
| `src/nowcast.py` | Fill the 2–4 unobserved months between the last published report and the origin |
| `src/ratchets.py` | Inventory-dependent rate envelopes, estimated from history |
| `src/curve.py` | The Bloomberg forward-curve panel loader |
| `src/simulate.py` | 3-factor PCA curve simulation |
| `src/solve.py` | `solve_schedule`, one deterministic LP on the point curve. Kept as the regression oracle |
| `src/rolling.py` | `rolling_intrinsic`: re-solve at every monthly rebalance, commit the front month, over `PATHS = 300` paths at `SEED = 7` |
| `src/benchmarks.py` | `zero` / `persistence` / `seasonal median`, point-in-time. `seasonal_forecast` is the function that now produces `base` |
| `src/backtest.py` | `score` / `scorecard` / `level_rmse` over the backtest curve panel |
| `src/forecast.py` | End-to-end: history → nowcast → parameters → curve → factors → rolling intrinsic → scenarios → the contract CSV |
| `src/report.py`, `src/charts.py` | `runs/report/`: configs, scorecard, charts, `FITTING.md` |
| `model/storage.mod` | The AMPL storage LP |
| `ampl/` | One of the six AMPL demonstrations, separate from the above — see [`../optimization/AMPL.md`](../optimization/AMPL.md) |
| `PULL.md` | The Bloomberg pull spec. Tier 1 is pulled; Tiers 2 and 3 are not, and are not needed for this measurement |

`src/rolling.py` does contain a valuation — `schedule_value`, `path_values`,
`rebalance_increments`, the LP's own objective recomputed in Python. It exists
so the one falsifiable claim the webinar makes about this heuristic can be
tested, **it is consumed only by tests**, and it keeps no hedge ledger.

### Scope: seven facilities, one basin

The whole Permian storage footprint, Texas and New Mexico, scored as a single
set. **73.4 Bcf of working capacity, of which New Mexico is 81%.**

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
cached in `config/permian_storage_facilities.json`. Texas deliverability in
the model comes from the RRC instead, which is current where HIFLD is a
Dec-2023 snapshot; the two disagree for four of the five Texas facilities, and
observed Keystone inventory has exceeded HIFLD's stated capacity.

**New Mexico needs no basin split.** It has exactly two storage fields and
both are Permian. Their working capacity sums to **59,738 MMcf, exactly the
EIA statewide capacity figure**, which is what proves the statewide series
covers these two and nothing else. So the EIA statewide series *is* the
Permian New Mexico series. Two differences from Texas: all NM storage is in
depleted fields, so it cycles seasonally rather than fast; and EIA publishes
no vintage dates, so its availability lag is **assumed** (2 months) rather
than read from the file as the RRC's is.

## Running it

From the repo root, after the root install (see [`../README.md`](../README.md)).
**Do not create a venv here** — there is one at the repo root, and it already
carries `amplpy` plus the HiGHS solver modules.

```bash
cd pricing/net-storage

# cache the G-3 series and build the inventory history
../../.venv/bin/python src/refresh.py data_cache/reports runs/history

# configs, scorecard, charts, fitting report
../../.venv/bin/python src/report.py runs/history/facility_history.csv

# the forecast itself
../../.venv/bin/python src/forecast.py runs/history/facility_history.csv runs/forecast
```

`--offline` on `refresh.py` reuses the 92 cached reports without touching the
network. The RRC's WAF rejects descriptive user agents, so requests go out as
plain `Mozilla/5.0` with low concurrency. `forecast.py` takes `--paths` and
`--seed`, defaulting to the shipped 300 / 7, and runs several minutes.

Measured on a fresh run: `refresh.py` reports *92 reports → 3828
facility-months*; `report.py` reports *permian_basin 7 facilities n=369
zero=2.836 persistence=4.113 seasonal=2.467*; `forecast.py` writes
`net_storage_contract.csv`, `s_net.csv`, `s_net_wide.csv`, `s_net_paths.csv`,
`intrinsic_schedule.csv`, `summary.json` and two PNGs.

## Testing it

```bash
.venv/bin/python -m pytest pricing/net-storage/tests -q     # 233 passed
```

About 80 seconds. No network, no credentials: the suite runs off the committed
cache.

To reproduce the measurement below directly — the source of every figure in
it:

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

`method="rolling"` costs about ten minutes per footprint on one core;
`"deterministic"` is seconds. **`runs/report/backtest_scorecard.json` exists
on disk but nothing in this repo writes it** — it was assembled by hand from
one run, it is gitignored, and `src/report.py` does not touch it. Treat it as
a transcript, not output.

## Design decisions

### Measurement: the model that ships, against its own bar

Two models are scored, and the distinction is the point. **rolling p50** is
the median across 300 simulated curve paths of `rolling.rolling_intrinsic`,
read off `rolling.scenario_table` itself so the scored statistic cannot drift
from the shipped one. **deterministic** is one solve on the point curve — what
the backtest used to score while the forecast shipped the rolling median, so
the previously published verdict was about a cousin of the model, not the
model.

**18 origins / 102 origin-horizon pairs, 2024-12 to 2026-05 — one and a half
storage cycles, 300 paths, one seed.** 70 month-end origins were considered;
37 were skipped for a thin strip (fewer than two Waha basis contracts quote
that far back), 8 for a short strip, 7 for a non-contiguous one, and **zero**
for a failed calibration. `zero` / `persistence` / `seasonal` are recomputed
on these same 18 origins, never the 64-origin figures below.

**Change MAE in Bcf, Texas + New Mexico (the shipped footprint):**

| horizon | pairs | **rolling p50** | deterministic | zero | persistence | seasonal |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 18 | 5.28 | 5.28 | 3.61 | 5.73 | **3.01** |
| 2 | 18 | 4.52 | 4.79 | 3.09 | 5.39 | **2.80** |
| 3 | 18 | 3.79 | 4.13 | 3.01 | 4.42 | **2.84** |
| 4 | 17 | 4.86 | 5.28 | 2.96 | 4.26 | **2.85** |
| 5 | 16 | 5.70 | 5.94 | 3.09 | 5.19 | **2.88** |
| 6 | 15 | 5.23 | 7.69 | 3.06 | 4.93 | **3.02** |
| **overall** | **102** | **4.87** | 5.45 | 3.14 | 4.99 | **2.90** |
| **excl. horizon 1** | **84** | **4.78** | 5.48 | 3.04 | 4.83 | **2.87** |

Texas only (19% of the asset) overall: rolling **2.33**, deterministic 2.64,
zero 1.92, persistence 2.67, seasonal **1.81**.

**What the table says, in order of how much it matters:**

1. **Rolling loses to the seasonal median at every horizon on both
   footprints, and to zero change at every horizon but one.** On the shipped
   footprint it is 55% worse than zero and 68% worse than seasonal, with no
   exceptions. The one exception anywhere is Texas-only horizon 3, where
   rolling's 1.75 edges zero's 1.82 by **0.07 Bcf** — a margin smaller than
   the 0.12 Bcf the seed alone moves the headline, on 19% of the asset, at
   one horizon, and it still loses to seasonal's 1.72 in the same cell. That
   is not a win and it is not claimed as one.
2. **Rolling is a materially better forecast than the deterministic LP**:
   4.87 against 5.45 overall, and better at every horizon where the two are
   free to differ, the largest gain being horizon 6 at **7.69 → 5.23**. The
   mechanism the plan bet on — averaging many corner solutions produces an
   interior forecast — **is real. It is simply not worth 2 Bcf.**
3. **The deterministic LP's error grows with horizon (5.28 → 7.69); the
   rolling median's does not** (5.28 → 5.23). Same mechanism from the side:
   the further out a month, the more the paths disagree, and disagreement is
   the only thing producing an interior answer.
4. **Persistence is the only baseline either method beats, and on the shipped
   footprint rolling ties rather than beats it.** 4.87 against 4.99 is
   **0.117 Bcf, smaller than the 0.121 Bcf the seed alone moves the rolling
   column**, and rolling loses to persistence outright at horizons 4, 5 and
   6. At seed 0 the sign flips (4.9926 against 4.98864) while all three
   baselines are bit-identical, because only the rolling column is a Monte
   Carlo statistic. Persistence repeats one large change every month, so it
   is a genuinely weak baseline here; beating it is not a claim worth making.

**Horizon 1 cannot differ between the two methods, structurally.** The first
rebalance is taken on the observed curve from the same opening inventory,
ratchet envelope and pinned salvage credit, so every path's opening solve is
the identical LP and the median of identical numbers is the deterministic
answer exactly — measured max absolute difference **0.0 across all 18
origins**, at any path count. Two consequences: the overall row understates
the improvement (a sixth of it is rolling scored against itself, which is why
the *excl. horizon 1* row is the honest comparison of the two methods), and
horizon 1's band is degenerate **by definition**, not by measurement.
`test_the_two_methods_cannot_disagree_at_horizon_one` pins this.

**Nothing here should be read to a tenth of a Bcf.** At 300 paths the seed
alone moves the headline by 0.12 Bcf (4.99 at seed 0, 4.87 at seed 7) — as
much as the entire 100→300 path-count spread, so the path-count ladder
conflates the two effects and cannot separate them.

**One scope limit on all of it:** these figures score the method on the
backtest's own curve panel, which shares **no delivery month** with the panel
the published forecast is calibrated on and is about 2.3× as volatile.

### The magnitude defect, measured directly

Shipped footprint, 18 origins / 102 pairs. "Monthly rate cap" is that origin's
own observed peak rate in the direction taken × days in the target month.

| statistic | deterministic | **rolling p50** | realized |
|---|---:|---:|---:|
| mean \|value\|, Bcf | 6.13 | **5.11** | **3.14** |
| share \|value\| > 6 Bcf | 0.686 | 0.578 | 0.186 |
| share \|value\| ≥ 0.9 × monthly rate cap | 0.402 | 0.294 | 0.069 |
| direction right | 0.627 | 0.569 | — |

**Partly right, and not right enough.** Averaging pulls the forecast off the
corners — mean |value| falls 6.13 → 5.11 against a realized 3.14, closing a
third of the excess — but the p50 is still **1.6× too large**, because the
paths do not produce interior schedules. Applying the rate-cap definition to
each of the **32,400 individual path-month decisions**, 34.8% sit within 10%
of a cap, barely above the 29.4% of the medians they produce. The paths are
the same bang-bang schedules at different corners, and the median of a
near-binary variable is usually itself a corner.

On the shipped footprint direction is the one thing the schedule gets more
right than wrong — 56.9% for rolling while the magnitude is 1.6–2.0× too
large. A signal that is directionally informative and badly scaled wants a
**fitted weight**, not a physical constraint. **That claim is
footprint-specific and the Texas-only numbers cut against it:** 46.1% for
rolling, a coin flip or slightly worse. New Mexico is 81% of the asset and is
where the directional signal lives — consistent with the slow seasonal
depleted-field cycle a forward curve can say something about, but it means any
such case rests on the footprint with the *assumed* publication lag.

### `base` is the seasonal median now

**What it is.** The median of the *published* same-calendar-month changes,
requiring at least two of them — `benchmarks._forecast`'s own rule, reachable
forward through `benchmarks.seasonal_forecast`, so the number that ships and
the number the backtest scores come from one function. Strictly
point-in-time: a month enters only once the RRC had published it, and New
Mexico only once `assumed_publication` says the EIA had. At the 2026-11-11
as-of that is 91 known monthly changes, the last of them 2026-08, and 7–8
observations per calendar month.

**Everything else is unchanged.** p05/p25/p75/p95, warm/cold,
high_production/low_production, the Monte Carlo and `s_net_paths.csv` are all
still rolling intrinsic. The LP is not deleted or down-weighted; it is no
longer the thing in the middle.

The distance between the two is not small. `S_net` in Bcf per month, from a
run on the 2026-11-11 curve at 300 paths (the contract CSV carries the same
numbers as Bcf/**d**; `s_net.csv` and `s_net_wide.csv` are the monthly Bcf
form):

| | Dec 26 | Jan 27 | Feb 27 | Mar 27 | Apr 27 | May 27 |
|---|---:|---:|---:|---:|---:|---:|
| **seasonal median — ships as `base`** | **−0.8** | **−4.9** | **−4.1** | **+1.7** | **+2.7** | **+3.7** |
| rolling intrinsic p50 (band centre, *not* `base`) | −10.5 | −7.9 | −5.4 | +7.1 | +6.8 | +6.9 |

The optimizer is far more aggressive than seasonality: sell into the winter
strength and refill into the spring collapse. That is the row the backtest
rejected, which is why it is no longer `base`. Both are drawn on
`monte_carlo.png` and `s_net_scenarios.png`, the seasonal median as a dashed
series across the simulated decisions, so the gap is visible without opening a
second file.

A median does not add up: the six monthly rolling medians sum to −3.1 Bcf
while the median of the summed paths is **−8.3 Bcf**, so a total is reported
as a quantile of the path sums rather than a row sum. The seasonal row's
−1.6 Bcf net *is* a plain sum of six per-month medians and carries the same
warning.

**`validated` stays false.** Publishing the benchmark as `base` is a retreat
to the better measured estimator, not a model that beat its nulls — there is
now no model in `base` at all. The seasonal median's own margin is thin and
in-sample besides: 2.90 against zero-change's 3.14 on these 18 origins
(2.467 against 2.836 on the 64-origin bar), measured on months that have
already happened and never on the six it is now used to forecast.

**The band had to be clamped to contain it.** Base and band now come from two
different models, and on the live forecast the rolling band did not contain
the seasonal base — 2026-12 base −0.76 against a band of [−10.49, −10.49].
Shipping that puts `p05` above `base`, inverting what the scenario means. So
the band is clamped: `p05 = min(rolling_p05, base)`,
`p95 = max(rolling_p95, base)`, same for p25/p75, the clamp recorded in that
row's `method`, and `p05 <= p25 <= base <= p75 <= p95` asserted on every
emitted row. **The clamp only ever widens, and the extra width is not new
information about the future** — it is the distance between two models' point
estimates.

**The band is not a 90% interval.** Measured coverage is **0.702** against a
nominal 90% (excluding horizon 1, where it is 0 by construction; blended in,
0.578), and it was measured on the *unclamped* band and on a different curve
panel, so it describes the shipped band even less well. Mean width reaches
14.7 Bcf/month by horizon 6 against a mean realized absolute monthly change
of 3.14 Bcf.

**`band_status`, because a warning in prose is not machine-readable.** An
integration review found 17 of the 21 contract periods carried a completely
degenerate band — all 14 `day` rows, the `bom` row, and the first two months —
so a consumer reading only `day` rows got no spread at all and a CVaR term
over it collapsed to the expectation. The same review found that caveats
written into `method` are invisible to that consumer, which checks the column
is non-empty and discards the content. `contract.py` allows extra columns, so
the file now carries `band_status`: `degenerate`, `clamped_to_base` or
`rolling_intrinsic`. On the current run that is **19 `clamped_to_base`, 2
`rolling_intrinsic`, 0 `degenerate`**. Read that as the ordering being
repaired, not as risk being discovered: on 17 of the 21 periods the whole
rolling band sat *below* the seasonal base, so the clamped band is
**one-sided** — a downside spread, with `p75 == p95 == base` and no upside.

### The bar, and the seasonal cycle

Rolling-origin CV, strictly point-in-time, over a longer window than the
optimizer's own: **369 (origin, horizon) pairs over 64 origins, 2021-04 to
2026-07**, horizons 1–6. Change MAE in Bcf: zero **2.836**, persistence
**4.113**, seasonal median **2.467**. The seasonal median beats forecasting
zero by 13%, and the margin holds at every horizon. Per-horizon detail is in
`runs/report/scorecard.json`; every scored forecast is in
`scores_permian_basin.csv`.

**This is not the sample the optimizer is scored on**, because the Waha basis
leg it needs has deep history for only about a year per contract. Comparing
against 2.836 / 4.113 / 2.467 directly would compare two different samples.

Median monthly change across the footprint, in Bcf:

| Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| −4.9 | −4.1 | +1.7 | +2.7 | +3.7 | +1.1 | +0.7 | −0.5 | +1.5 | +1.3 | +0.8 | −0.8 |

Over a Dec–May window the median path is a **9 Bcf drawdown through January
and February, then an 8 Bcf rebuild through May**, netting −1.6 Bcf. The shape
matters far more than the net.

**Storage is running far below its seasonal norm**, and the gap has widened
every month since May 2026: projected 65.8 / 67.1 / 67.9 / 67.6 Bcf for
May–Aug against realized 63.4 / 56.2 / 53.8 / 51.7 — a gap of **−15.9 Bcf, a
24% shortfall**, sustained and widening rather than a one-month blip.
Keystone specifically is at its lowest in all 7.7 years of data.

### Seven things the build turned up, each of which changed the model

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
3. **A hard terminal condition pins the answer.** With
   `inventory_end = target`, total `S_net` is forced to `target − start` and
   every scenario collapses to pure timing. Replaced with a salvage credit on
   ending inventory, which leaves the total endogenous.
4. **Salvage has to be fixed from the full strip.** Recomputed at each
   rebalance it eventually equals the final month's own price, making that
   month's decision exactly break-even and arbitrary — May came out 0.00 on
   every path until this was fixed.
5. **The schedule is bang-bang, so the Monte Carlo spreads prices but not
   decisions.** After one month of simulated drift, January prices span
   0.54×–1.50× their own starting forward, and the 300 paths still produce
   only **42 distinct schedules**, 39% of them identical. The curve's own
   high-to-low spread is 3.6× one month of volatility, so the optimizer slams
   to the same rate bound almost regardless of price. That is real LP
   behaviour, not a simulation failure, and it is why `monte_carlo.png` shows
   paths rather than a fan — a fan hides it. (Quoted as ratios deliberately:
   the underlying curve is licensed data.) **December's degeneracy is not
   bang-bang at all**, though: the first calendar column is never shocked at
   any rebalance, so it is identical on all 300 paths by construction, exactly
   as horizon 1 is in the backtest. January is the genuine bang-bang case.
6. **The zero floor broke the martingale property.** Flooring simulated
   prices at zero is one-sided, so it lifted the mean most on the cheap
   months, which is exactly where this curve sits. Each simulation step is now
   re-centred after flooring, and a test enforces `E[F_t] = F_0`.
7. **The nowcast works, and I predicted it would not.** I expected EIA weekly
   regional storage to be swamped by scale. The Mountain region's correlation
   with the footprint's de-seasonalised monthly change is **+0.62, essentially
   unchanged after removing seasonality**, because New Mexico is 81% of our
   footprint and a large share of that region. South Central behaves as
   predicted (+0.66 raw, +0.26 residual). Mountain is published within a week,
   against two-to-four-month-old facility data.

### Reporting lag is read, never assumed

The RRC publishes each month's figures one to four months later, and the lag
drifted over the series (mean 2.1 months in 2019, 1.25 in 2024, 2.0 in 2026).
Each report's publication date comes from its PDF creation timestamp, so at
any origin the model sees only what had actually been published. In practice
the last observed inventory is **2–4 months behind the origin (median 3)**, so
a six-month forecast projects three to eight months past the last
observation. Two tests guard this, both mutation-checked by deliberately
removing the lag filter: `test_every_origin_forecasts_from_stale_data` and
`test_truncating_future_reports_does_not_change_past_forecasts`.

### What is fitted

`simulate.fit_factors` fits a 3-factor PCA, six per-promptness daily
volatilities and a 6×6 correlation — on the whole visible panel, with no
holdout — and the nowcast fits one more parameter (a beta on the Mountain
residual, point-in-time on 67 overlapping months). `FITTING.md` names all of
them and the curve panel they are fitted on.

What has **no** fitted parameters is the scoreboard: the seasonal benchmark is
a non-parametric rule, so there is no training split and nothing to overfit,
and the optimizer is an LP on observed rate caps and estimated ratchets. One
tuning choice was made with a scored MAE in view — the Monte Carlo path count
— and it was chosen on where the scored statistics stop moving rather than on
which count scored best. At 18 origins there is no room to carve a holdout, so
the audit is the statement, not a split.

### Parsing the G-3 reports

The G-3 covers 44 facilities **statewide**. All 44 are parsed but only the
five Permian ones feed the model; the other 39 exist so every row can be
summed against the report's own published TOTALS, which is what catches a
dropped row. Seven years of layout drift, and five conventions that each
silently drop or corrupt a facility, so figures are assigned by
**arithmetic**, not geometry:

| Convention | Effect if mishandled |
|---|---|
| Blank operator cell means "same as above" | row dropped (`Clemens`) |
| Trailing asterisk footnotes a figure, and the published totals exclude it | row dropped (`Pierce Junction`, 1,382 MMcf) |
| A cell left empty rather than dashed | every later figure slides one column left |
| Character columns drift up to 25 chars between rows | position alone cannot identify a column |
| Two figures collide into one cell, in either order | `'3,337(281)'`, `'5,100-'`, `'3,8124'` |

`max_withdrawal_mmcf_d` and `working_gas_mmcf` are what the model consumes, so
a mismatch there raises. The RRC's own preliminary subtotal omits Trinity Gas
Storage in July 2024, the month it was added, by exactly its 5,766 MMcf —
their arithmetic, not ours, and the only discrepancy in the whole series. All
92 reports reconcile.

### Assumptions

Everything the G-3 does not publish is declared in the config files with a
`provenance` entry marking each value `reported`, `observed` or `assumed`.

- **Injection capacity equals the reported withdrawal rate.** Grounded, not
  guessed: observed maximum monthly injection and withdrawal rates are
  symmetric within 9% at all five Texas facilities (ratios 0.91–1.04), pinned
  by `test_injection_and_withdrawal_rates_are_observed_to_be_symmetric`.
- **Working capacity is the observed peak**, a lower bound on certificated
  capacity.
- **New Mexico's EIA lag is assumed at 2 months.** Texas lags are read per
  report.
- **Rate caps are the observed extremes**, so the model cannot schedule more
  movement than has ever been seen. If the future is more volatile than the
  past, `S_net` is understated.
- Fuel retention, fees, bid/ask spread and ratchets are not public; they are
  model inputs to be sensitivity-tested, not data.
- Monthly periods, a simplification.

## Dependencies

Everything from the root `requirements.txt`; the per-component requirements
file and the component venv were both removed in this cleanup. What this
component imports: `pandas`, `numpy`, **`pypdf`** for the G-3 PDFs — this is
the only component that needs it — `matplotlib` for the charts, and
**`amplpy`** for the storage LP. The Bloomberg and EIA workbooks are read
through `pandas.read_excel`, so `openpyxl` and `xlrd` are needed as engines
without being imported. The RRC and EIA fetches use stdlib `urllib`, **not
`requests`**.

`amplpy` does **not** pull in a solver. `ampl-module-base` and
`ampl-module-highs` are in the root requirements for that reason, so a fresh
`pip install -r requirements.txt` gives working bindings *and* a solver. They
are the same thing `python -m amplpy.modules install highs` installs, named so
the install is reproducible from one file. The bundled licence is AMPL's free
Demo tier — no registration, maintenance through 2027-01-31 — and it is
sufficient for this model.
