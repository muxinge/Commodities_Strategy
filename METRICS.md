# METRICS.md — what this repo measured, with both sides of every benchmark

One page a reader can pull a number from without opening a component. Each
component README is the *method*; this page is the *scoreboard*.

**Every figure below came from a file read or a command run on 2026-11-24
against commit `c4415cd`.** Where a figure in this document disagrees with a
figure printed elsewhere in the repo, the disagreement is stated here
explicitly, with the stale location named — see
[§6](#6-do-not-put-this-on-a-slide). Nothing on this page is rounded up to
sound better, and no benchmark is omitted because the model loses to it.

**Read this before quoting anything.** Four components can be scored against a
baseline that costs nothing. **Three of the four lose to it** and the fourth is
split by sector. That is the honest result and it is not hidden here:

| What | Measured | Beats its cheap baseline? |
|---|---|---|
| Waha price (`waha_netback`) | corr **+0.8773**, MAE **$1.091** | **No** — the screen forward does $0.805 |
| R&C+I demand (`demand/res&comm+industrial`) | holdout MAPE 2.6%–14.2% by sector | **Mixed** — 2 of 4 sectors yes, 2 no |
| Power burn (`demand/power`) | monthly WAPE 5.88% pooled | **No** — persistence does 4.16% |
| Net storage (`net-storage`) | change-MAE 4.871 Bcf | **No** — seasonal median does 2.896 |
| Net exports (`net_exports`) | reconciles to 5.3% vs an 8.0% bar | **No baseline exists** — by design |
| Supply (`supply`) | EIA's own projection, unmodified | **Nothing of ours to score** |
| Trading (`trading/waha_spread_system`) | 0 trades in the test window | **Never evaluated** |

**Nothing in this repository is `validated: true`.** Six components publish a
`validated` flag and all six publish `false`. One (`net-storage`) had its
hypothesis tested and **rejected**, and ships the rejection in its own output.

---

## 1. Headline: the live price model, `pricing/waha_netback`

This is the component `trading/` consumes and the one the "correlation 0.8"
recollection refers to. **The number is 0.8773.**

### 1.1 The score

Source: `pricing/waha_netback/runs/forecast/metrics.json`, reproduced in this
session from `runs/forecast/backtest.csv`.

- **n = 39 months, 2022-02 … 2025-04** (bounded above by the Henry Hub monthly
  contract gap, below by needing one prior slack month to fit the spread)
- **Target:** the realised monthly mean of daily Waha prints — the quantity the
  model actually estimates, not the settlement index

| metric | value |
|---|---:|
| MAE | **$1.0914** /MMBtu |
| RMSE | $1.3714 |
| ME (bias) | **+$0.7889** — the model prints high |
| MedAE | $0.9177 |
| max abs error | $2.9257 |
| correlation | **+0.8773** |
| R² | **+0.6525** |
| direction hit rate | **57.9%** (22 of 38 month-on-month moves) |
| sd predicted / sd realised | 2.1772 / 2.3569 |

### 1.2 The benchmarks — never show §1.1 without this table

Same 39 months, same target, every series measured in this session.

| | MAE | corr | R² | n |
|---|---:|---:|---:|---:|
| Waha forward, read off a screen | **$0.8048** | +0.9040 | +0.7871 | 39 |
| persistence (last month realised) | $0.8304 | +0.8935 | +0.7841 | 38 |
| bidweek proxy | $0.8708 | +0.8870 | +0.7416 | 39 |
| **netback model (the LP dual)** | **$1.0914** | **+0.8773** | **+0.6525** | 39 |
| Gulf Coast price − fitted spread | $1.0914 | +0.8773 | +0.6525 | 39 |
| Gulf Coast price alone | $1.3931 | +0.8829 | +0.4617 | 39 |
| flat line at the *model's own* mean | $2.0944 | — | — | 39 |
| expanding mean of realised | $2.2036 | — | — | 38 |

**So both halves, together:**

- It beats the two constant-ish nulls by **48%** (vs the flat line) and **50%**
  (vs the expanding mean). Its movement is not noise.
- It **loses to both benchmarks a trader actually has**: **36% worse** than the
  quoted Waha forward and **31% worse** than persistence, on MAE, and lower on
  correlation and R² than either. The forward settles at the same moment as the
  input the model reads, is free, and beats it on all three metrics.

`persistence` is scored on 38 months because the first month has no
predecessor. Everything else is 39.

### 1.3 The optimisation contributes exactly nothing

Measured this session: the LP dual equals `gulf_coast_price − fitted_spread` in
**39 of 39 months**, maximum absolute difference **4.4 × 10⁻¹⁶** — identical to
machine precision, not approximately. Egress over the window runs
**13.13–19.02 Bcf/d** (mean 16.35) against 21–25 Bcf/d of takeaway capacity, so
no route is ever exhausted and every month lands in the same capacity step of
the dual's step function.

What the model measures is therefore **Waha ≈ Gulf Coast price − a fitted
constant**: a basis identity with one free parameter. That constant, the
residual route's spread, averages **$0.522** over the 39 re-estimated months;
the live forward run publishes **$0.532**. Rows 4 and 5 of the table above are
the same series.

The quantity signal that *is* worth keeping: how much gas must leave the basin
correlates **−0.3166** with Waha's discount to the Gulf Coast over these 39
months — correctly signed and far from nil. The LP simply cannot use it,
because the dual is constant inside a step.

### 1.4 The published band

Measured this session with `compare.band_backtest()` (400 capacity draws,
seed 42):

| | measured |
|---|---:|
| months the band contains the realised mean | **5 of 39 (12.8%)** |
| months the band is **exactly zero** wide | **34 of 39** |
| mean width | $1.50 |
| misses above / below | 11 / 23 |
| width needed for 80% coverage | $3.08 |

All 5 covered months are among the 5 months where the band has any width at
all; in the 34 zero-width months coverage is zero by construction. The band
carries **capacity** uncertainty only — no part of the model's own ~$1 error —
so a half-dollar interval around a point estimate off by a dollar cannot
contain the outcome.

> **This was 4 of 39 and 35 zero-width until commit `c4415cd` put the shut-in
> floor on a dry basis.** The point forecasts did not move — §1.1 reproduces
> `metrics.json` exactly — but the capacity-draw band crossed a boundary in one
> month. Every figure in the repo has been brought to the measured 5 of 39,
> including the dashboard's typed `band_coverage` dict and the test that pins
> it, so nothing in the tree still prints 4.

---

## 2. The "8%" — it is a tolerance, not a result. And the "6%" is nothing.

The remembered "error of 8%" belongs to `pricing/net_exports`, and it is the
component's reconciliation **tolerance**, not its error.

**Why 8.0%, and why that is principled.** `pricing/net_exports/src/reconcile.py`
sets `NAGF_RESIDUAL_SHARE = 0.080` because NAGF's own Permian balance does not
close: its supply exceeds its own uses by **+1.758 Bcf/d, sd 0.166, over 23
complete days — 8.0% of its own supply**. The tolerance is the reference data's
own unclosed residual. Holding our balance to a tighter bar than the reference
data meets would manufacture failures.

**The measured gap is 5.3%.** Reproduced this session by running the
component's documented CLI, which printed:

```
net exports: 189 contract rows, gate PASSES at 5.3% against a 8.0% tolerance, validated=False
```

| | Bcf/d |
|---|---:|
| ours (pipeline basis, mean over the 6 forecast months) | **22.1187** |
| NAGF measured | 19.471 |
| NAGF dry-equivalent (÷ `NAGF_COVERAGE` 0.927) | **21.0043** |
| **gap** | **1.1144** |
| **gap as a share** | **5.31%** — passes |

Fed MARKETED gas in the `Supply` column, as `pricing/runs/supply.csv` carried
until 2026-11-24, the same gate **fails at 20.2%**. That is how the
marketed-versus-dry error was caught.

**Do not say 4.0% or 4.5%.** Both were in `net_exports/README.md` earlier
today, both were stale, and both are now corrected to 5.3%.

**The "6%" matches nothing in this repository.** No component publishes a 6%
error, tolerance or gap. It should not be repeated.

---

## 3. Forecast accuracy by horizon

This is the section most likely to be asked for, so here is the honest answer
up front: **three components publish a horizon dimension, the price model does
not, and in none of the three does the error curve look like the smooth decay a
pitch usually wants.**

### 3.1 `pricing/demand/res&comm+industrial/model/` — the real artefact

The best horizon evidence in the repo: a point-in-time rolling-origin backtest
with a naive benchmark, in the **tracked** workbook
`model/output/permian_backtest.xlsx` (sheet `By_horizon`) and rendered in the
tracked `model/output/permian_backtest.html`. Read from the workbook this
session. MAPE %, 12 holdout origins per horizon.

| sector | h1 | h2 | h3 | h4 | h5 | h6 |
|---|---:|---:|---:|---:|---:|---:|
| **Residential** — model | 14.18 | 13.93 | 12.90 | 10.26 | 10.12 | 10.53 |
| Residential — naive | 11.29 | 11.21 | 10.93 | 11.02 | 10.80 | 10.53 |
| **Commercial** — model | 8.95 | 11.22 | 10.56 | 11.98 | 12.68 | 12.31 |
| Commercial — naive | 8.17 | 8.74 | 8.72 | 9.30 | 9.47 | 9.24 |
| **Industrial** — model | 4.16 | 3.97 | 3.69 | 3.84 | 3.64 | 3.67 |
| Industrial — naive | 3.85 | 3.90 | 4.02 | 3.93 | 4.00 | 4.01 |
| **Field Use** — model | 2.60 | 2.78 | 2.27 | 2.74 | 2.63 | 2.46 |
| Field Use — naive | 15.95 | 15.74 | 15.72 | 15.59 | 15.51 | 15.06 |

**State plainly: accuracy does not meaningfully decay with horizon here.**
Residential *improves* from 14.18% at h1 to 10.53% at h6. Industrial and Field
Use are flat. Only Commercial degrades, and it degrades while already losing to
its naive. **Anyone who draws a decay curve from this component has invented
it.**

**One caveat on the naive column above, found this session.** In the published
`By_horizon` sheet the model column is holdout-only while the `Naive MAPE %`
column is computed over *all* origins — so that table is not quite
like-for-like. Recomputed on the holdout rows only, the naive is:

| sector | h1 | h2 | h3 | h4 | h5 | h6 |
|---|---:|---:|---:|---:|---:|---:|
| Residential — holdout-only naive | 14.78 | 14.03 | 13.05 | 11.09 | 9.67 | 9.97 |
| Commercial — holdout-only naive | 8.36 | 9.66 | 9.14 | 10.92 | 11.45 | 10.42 |
| Industrial — holdout-only naive | 6.38 | 6.07 | 6.04 | 6.37 | 6.09 | 6.05 |
| Field Use — holdout-only naive | 16.15 | 16.25 | 15.85 | 15.24 | 14.60 | 13.55 |

On the like-for-like basis the verdict sharpens rather than softens:
**Commercial loses to its naive at every one of the six horizons**; Residential
wins at h1–h4 and loses at h5–h6; Industrial and Field Use win everywhere.

**Overall skill against the naive** (sheet `Headline_holdout`; the published
`Skill vs naive %` column is **MAE**-based, `1 − MAE_model / MAE_naive`, over
72 holdout rows per sector):

| sector | avg demand MMcf/d | model MAPE | naive MAPE | model MAE | naive MAE | **skill vs naive** |
|---|---:|---:|---:|---:|---:|---:|
| Residential | 17.55 | 11.99% | 12.10% | 2.870 | 2.731 | **−5.3%** |
| Commercial | 13.23 | 11.28% | 10.02% | 1.540 | 1.351 | **−13.7%** |
| Industrial | 253.35 | 3.83% | 6.17% | 9.770 | 15.712 | **+37.8%** |
| Field Use | 1,125.61 | 2.58% | 15.27% | 29.230 | 172.161 | **+83.0%** |

MAE in MMcf/d. The model-MAE column is the workbook's own, rounded to 2 dp by
the export; the naive-MAE column was recomputed here, because the workbook
publishes the skill ratio but not the naive MAE. The two agree to within 0.3%
of each other at every sector, so the published skill figures hold.

Residential's two signs differ because the metrics differ, and both are real:
on MAE the model is 5.3% **worse** than the naive, while on MAPE it is 0.9%
better. MAPE weights Residential's near-zero summer months heavily. The repo
publishes the MAE figure; quote that one, and if asked, say why.

**Field Use's +83% is circular and must be labelled as such.** Field Use's
history is constructed as measured production × a fuel rate, and the regressor
the selection procedure chose is production. Over the 80 overlapping months
2020-01 … 2026-08 the two correlate **0.992 in levels** (0.795 in monthly
change). The procedure rediscovered its own input. Field Use is also ~80% of
what this component publishes, so the component's flattering aggregate number
is mostly that identity.

### 3.2 `pricing/net-storage` — change-MAE by horizon, and it loses

Source: `runs/report/backtest_scorecard.json`, 18 point-in-time origins /
**102 origin-horizon pairs**, 2024-12 … 2026-05, full Texas + New Mexico
footprint, `method='rolling'` (the configuration that actually ships). Bcf.

| | h1 | h2 | h3 | h4 | h5 | h6 | overall |
|---|---:|---:|---:|---:|---:|---:|---:|
| **model (rolling-intrinsic p50)** | 5.277 | 4.522 | 3.787 | 4.862 | 5.703 | 5.230 | **4.871** |
| seasonal median | 3.013 | 2.799 | 2.836 | 2.846 | 2.876 | 3.022 | **2.896** |
| zero change | 3.607 | 3.087 | 3.006 | 2.962 | 3.088 | 3.064 | **3.140** |
| persistence | 5.728 | 5.389 | 4.416 | 4.257 | 5.188 | 4.925 | 4.989 |
| n | 18 | 18 | 18 | 17 | 16 | 15 | 102 |

**Essentially flat with horizon (5.277 → 5.230), and it loses to the seasonal
median at every single horizon.** On this footprint it loses to a flat
zero-change forecast at all six horizons as well; the component's own published
note records a single exception, at Texas-only horizon 3. This is the component
whose hypothesis was tested and rejected; `base` now ships as the seasonal
median and there is no optimiser in `base` at all.

**Band coverage, unlike the error, does move with horizon** — against a nominal
90%:

| | h1 | h2 | h3 | h4 | h5 | h6 | overall |
|---|---:|---:|---:|---:|---:|---:|---:|
| coverage | **0%** | 38.9% | 61.1% | 64.7% | 93.8% | **100%** | 57.8% |
| mean width (Bcf) | **0.00** | 5.56 | 9.71 | 11.96 | 13.23 | **14.70** | 8.92 |
| share degenerate | 100% | 44.4% | 16.7% | 5.9% | 0% | 0% | 29.4% |

h1's 0% is degenerate, not bad luck: the band has zero width there in every
origin. Excluding h1 the coverage is 70.2% against a nominal 90% — which is the
figure `pricing/README.md` quotes. The band is not a calibrated interval and
the component says so in its own published output.

### 3.3 `pricing/demand/power` — a real ladder, and persistence wins all six

Measured this session by re-running the component's own harness
(`backtest.score` + `backtest.scorecard`, rolling-origin, strictly
point-in-time, OLS refit at every origin on `history.loc[:origin]` only). The
monthly step is the one that matters, because the contract this component feeds
is mostly 1–6 months ahead.

**Monthly, WAPE %**, archive load source, `both` candidate, 2020-01 … 2026-10,
58 origins / 333 pairs:

| | h1 | h2 | h3 | h4 | h5 | h6 | pooled |
|---|---:|---:|---:|---:|---:|---:|---:|
| **model** | **3.86** | 4.82 | 5.46 | 6.20 | 7.15 | **7.93** | **5.88** |
| persistence | 1.84 | 2.97 | 3.87 | 4.58 | 5.50 | 6.37 | 4.16 |
| seasonal naive (12 mo) | 11.76 | 11.77 | 11.62 | 11.51 | 11.46 | 11.38 | 11.59 |
| model ÷ persistence | 2.10× | 1.62× | 1.41× | 1.36× | 1.30× | 1.24× | 1.41× |
| n | 58 | 57 | 56 | 55 | 54 | 53 | 333 |

**This is the one component whose error roughly doubles with horizon** — but
**it loses to persistence at every horizon.** The gap narrows from 2.10× at h1
to 1.24× at h6 and never closes. It does beat seasonal-naive everywhere, by a
wide margin.

**Daily, horizons 1–6 pooled**, re-measured this session, n = 14,421:

| | MAE (MW) | WAPE |
|---|---:|---:|
| **model** | **222.7** | **3.89%** |
| persistence | 137.9 | 2.41% |
| seasonal naive (7 day) | 153.5 | 2.68% |

The model columns here move with every STEO release, because the `production`
regressor reads the current vintage. The baselines reproduce bit-exactly. If a
figure from this component is quoted, re-run the RUNBOOK command first — an
earlier measurement of the same cells read 212.1 MW / 3.70% daily and 3.90%
monthly, and the monthly one was low enough to make the model look like it beat
persistence, which it does not.

> The monthly ladder is mildly sensitive to how the daily history is collapsed
> to months. Dropping incomplete feature rows before resampling gives
> 3.88 → 7.99 instead of 3.86 → 7.93 and a pooled 5.92% instead of 5.88%. The
> table above uses the variant that reproduces the component README's published
> 5.88%. The shape and the verdict are identical either way.

### 3.4 `pricing/supply` — horizon structure, but it is EIA's error, not ours

`pricing/supply` has a by-horizon table and it must **never** be quoted as this
repo's forecast accuracy, and never as a ± interval. It is the **revision
error of past EIA STEO vintages**, `(projected − actual) / actual`, measured
**in sample** across the 29 prior Permian-breakout vintages (jun24 … oct26)
against the current release's own history. Recomputed this session:

| horizon | p05 | p25 | p75 | p95 | n |
|---|---:|---:|---:|---:|---:|
| 1 | **−5.52%** | −3.71% | −0.48% | +1.14% | 29 |
| 2 | −6.32% | −4.22% | −1.00% | +2.88% | 28 |
| 3 | −6.42% | −4.43% | −1.55% | +2.28% | 27 |
| 4 | −6.65% | −5.06% | −0.90% | +1.50% | 26 |
| 5 | −7.73% | −4.96% | −1.65% | **−0.18%** | 25 |
| 6 | **−8.84%** | −5.07% | −2.36% | +0.19% | 24 |

It is **one-sided**: negative at every horizon, and at h5 even p95 is negative.
STEO has persistently under-projected the Permian, so `forecast.py` puts the
band **above** `base` and `base` is not the median of its own band. The
component carries no forecast of ours to score — `base` is EIA's own projection
× `DRY_FACTOR` 0.763, taken unchanged.

### 3.5 `pricing/waha_netback` has no horizon dimension at all

**By construction, and offering a horizon curve for the price would be
inventing one.** The backtest is one row per delivery month — 39 rows, columns
`month, predicted, realised`, no horizon column — because each month is priced
from **that month's own realised balance and that month's own realised Gulf
Coast settle**. It is a **nowcast**, not a forecast.

The downstream consumer records this on every row: all **682 of 682** forecast
rows in `trading/waha_spread_system/output/forecasts/forecasts.csv` carry
`forecast_issued_after_decision = True` and `pricing_kind = nowcast`, over
decisions dated 2023-01-02 … 2024-12-02.

The look-ahead is declared rather than buried, and it is inert for an
unflattering reason: the dual sits on the residual rung in every month but one,
so moving the quantity by a whole Bcf/d in either direction leaves the
published price unchanged. The only input that could leak is the only input
that does not affect the answer.

---

## 4. One honest line per component

| component | tests | what it is | the honest line |
|---|---:|---|---|
| `pricing/supply` | 25 | EIA STEO `NGMPPM` ingestion, published as `Supply` (dry) and `SupplyMarketed` (wet) | **`validated: false`** — `publish.py` emits the flag with a reason: `base` is EIA's own projection taken unchanged × `DRY_FACTOR` 0.763, so there is no model of ours whose skill could be scored. What is measured is the band, and that measurement is **in sample** and one-sided (§3.4) |
| `pricing/demand/res&comm+industrial` | 4 | thin publishing wrapper over `model/` | **`validated: false`.** R&C do not beat seasonal-naive; Industrial has no selected driver; Field Use is ~80% of the component and is mechanically `PLANT_FUEL_RATE × production` |
| └ `…/model/` | 29 | the fit: history, regression, ensemble, backtest, HTML report | The repo's **only real per-horizon scorecard against a naive** (§3.1). Skill vs naive: Field Use **+83.0%** (circular, r = 0.992), Industrial **+37.8%**, Residential **−5.3%**, Commercial **−13.7%**. As shipped, the production regressor is offered to **Field Use only** — `model.py`'s `PRODUCTION_COMPONENTS = frozenset({"Field Use"})` — and every other sector records `excluded by decision` |
| `pricing/demand/power` | 103 | ERCOT Far West load regression + merit-order capacity factor, plus New Mexico | **`validated: false`.** **Loses to persistence at every horizon**, daily and monthly (§3.3). Its *level* rests on one scalar, `observed_burn_scale`, fitted on 2025's EIA-923 burn alone (0.815 on the archive history, 0.858 in the shipped run), so no period of this forecast has had its level tested out of sample. The band is in sample too |
| `pricing/net-storage` | 233 | Texas + New Mexico working-gas change from 92 RRC G-3 reports | **`validated: false`, and the hypothesis was tested and REJECTED**: 4.871 Bcf change-MAE against the seasonal median's 2.896 and zero-change's 3.140, losing at every horizon. So `base` now ships as **the seasonal median and there is no model in `base` at all**. The component publishes its own rejection |
| `pricing/net_exports` | 234 | dispatch bounded by measured takeaway capacity; publishes `utilisation` as the continuous feature | **`validated: false` permanently, by design** — 23 days of measured truth and **73% of export flow has no public source at all**, so there is no target series to score. A reconciliation gate stands in its place (§2) and is **not** a backtest. The dispatch is currently **inert**: constrained volume, curtailed supply and binding days are all **0.000 in every one of the 6 months**, with utilisation 85.8%–88.6%. The directional check fails its own bar: the headroom regression reaches R² 0.029 (p 0.33, 35 months) against a plain spring dummy's R² 0.388. Only **23.5%** of capacity is observable |
| `pricing/waha_netback` | 92 | Waha as the dual of a disposal LP — the **live price component** | **`validated: false`**, verdict "wrong shape, not wrong idea". corr +0.8773 / MAE $1.091, beaten by the screen forward's $0.805 and by persistence's $0.830. **The LP contributes nothing**: its dual equals `gulf_coast − fitted_spread` in 39 of 39 months to machine precision. Band covers 5 of 39, zero-width in 34. No horizon dimension; it is a nowcast. **No CLI** — `src/publish.py` exposes `run()` and defines no `__main__` |
| `pricing/` shared layer | 68 | `contract.py` (nine scenarios, one horizon, Bcf/d, plus a validator), `balance.py` (the identity), `balance_history.py`, `eia_series.py`, `hardcoded_quantities.py` | The seam every component writes to, not a model. `balance.py` refuses to sum components that describe different horizons, and publishes **both** the `NetExports` component and the `implied_exports` residual plus their discrepancy, preferring neither — which is exactly how the marketed-versus-dry supply error surfaced. **No scenario band anywhere in `pricing/` is a calibrated interval** |
| `trading/waha_spread_system` | 106 | signal → sizing → limits → recommendation card → paper ledger → policy evaluation | **It scores no forecast** — the duplicate forecaster was deleted; it reads `pricing/waha_netback` through `trading/pricing_bridge.py`. `DATA_MODE = "synthetic"`: every price it reads is fabricated practice data, seed 42. **Never evaluated out of sample**: all 166 signals fall in 2023-01-02 … 2024-10-28 while the test window is 2025-05-27 … 2025-12-31, so **the test window holds 0 signals and 0 trades**, and the threshold sweep over (0.5, 1.0, 1.5) returned 0 trades at every setting. `step08` prints `NOT EVALUATED` rather than a block of zeros. **The only non-zero book is the human decision ledger, at −$1,897.53 over 11 trades**, max observed drawdown $5,981.68, 0 limit-breach days — also on synthetic prices. **There is no VaR.** Loss budgets are a stated risk appetite, not a measurement: 3.5% of $10M per trade, 10.5% for the book |

`trading/book/trades.csv` holds **two real desk positions**, decided
2026-11-23, entry levels pending. No code in the repository reads it, by
design, so a fabricated price can never be marked against a real trade.

---

## 5. Which figures exist, and which can go on a slide

### Tracked, current, and safe to screenshot

| path | caption it needs |
|---|---|
| `pricing/waha_netback/runs/forecast/netback.png` | **Must be captioned.** It shows the model tracking $6–8 through 2022 and, in the component README's own words, *"it looks like skill. It is not"* — Henry Hub was $6–9 in 2022, so Houston Ship Channel was, so the model prints HSC minus a fitted constant. The model carries no view on the level; the level is an input it copies |
| `dashboard/index.html` | Self-contained, no server, no network — open by double-click. Its typed Waha figures (MAE 1.091, corr 0.877, R² 0.653, persistence 0.830) all reproduce. **Its band-coverage block does not** — see §6 |
| `pricing/demand/res&comm+industrial/model/output/permian_backtest.html` | The per-horizon scorecard of §3.1, rendered. The best single slide in the repo. Carries the naive-column caveat in §3.1 |
| `pricing/demand/res&comm+industrial/model/output/permian_report.html` | The model's own regression report |
| `pricing/demand/res&comm+industrial/model/output/permian_backtest.xlsx` | The workbook behind both: sheets `Headline_holdout`, `By_horizon`, `By_season`, `Holdout_by_origin`, `Data_staleness`, `Stale_NM_stress`, `Assumption_sensitivity`, `Raw_backtest`. Note `Raw_backtest` is rounded to 5 dp on export, so recomputing from it agrees with the summary sheets to about 0.2 pp |

### Gitignored — regenerate before anyone looks at them

Every path below is matched by `.gitignore`'s `runs/` rule. Whatever is on a
given machine is whatever that machine last ran, with no commit to date it.
**Regenerate first; do not screenshot as found.**

- `pricing/supply/runs/forecast/scenarios.png`
- `pricing/demand/power/runs/forecast/scenarios.png`
- `pricing/demand/res&comm+industrial/runs/forecast/rci_fielduse.png`
- `pricing/net-storage/runs/forecast/monte_carlo.png`
- `pricing/net-storage/runs/forecast/s_net_scenarios.png`
- `pricing/net-storage/runs/report/error_by_horizon.png`
- `pricing/net-storage/runs/report/inventory_history.png`
- `pricing/net-storage/runs/report/seasonality.png`
- `pricing/net-storage/runs/report/trajectory.png`
- `pricing/net_exports/runs/forecast/net_exports.png`

The commands that regenerate each one are in the root
[`README.md`](README.md#run-it-there-is-no-orchestrator-so-here-is-the-order),
in dependency order.

---

## 6. Do not put this on a slide

Four committed artefacts are stale or misleading. Each is listed with what it
says, why it is wrong, and what is true.

**1. `pricing/net_exports/runs/forecast/summary.json` — stale, and the two
things a reader would quote from it are both artefacts.** It is dated
`issued_at` 2026-11-21 against a `source_vintage` of 2026-08-01, and reports:

- `shortfall_bcf_d.binding_months: 6` of `months: 6` — **the constraint binding
  in every month**, with `constrained_volume_bcf_d` of 3.35–4.34 Bcf/d
- `scenario_spread_bcf_d.net_exports.mean_width: 0.0`, `degenerate: true` — a
  **0.000 Bcf/d band**
- `wants_to_leave_base_bcf_d` around **29.5 Bcf/d**

Both come from the pre-fix **wet** supply leg: 29.5 Bcf/d wanting to leave
against 25.254 of capacity is what makes the constraint bind, and the zero-width
band is the same wet level pinning every scenario against the ceiling. A live
run today wants to leave **21.7–22.4 Bcf/d**, binds **zero** days in **zero**
months, and constrains **0.000 Bcf/d**. `reconciliation` in that file is
`null`, so it does not even carry the gate result. **The README is the
authority and it is right**: the dispatch is inert, with zeros everywhere.

**2. `pricing/supply/runs/forecast/summary.json` — its
`published_contract_check` still reports supply as marketed.** It says
`publishes_marketed_as_supply: true`, `published_bcfd: 31.2009` against
`dry_bcfd: 23.8063`, and warns that a consumer joining to the file is "high on
supply by 31.1%". That check is a re-measurement of `pricing/runs/supply.csv`
taken at the time of that run; the live file now carries **dry** gas —
`Supply` 23.806 Bcf/d for 2026-12, `method` reading
`× DRY_FACTOR 0.763 -> dry gas`. The warning is obsolete and will read as a
live defect.

**3. The band-coverage figure moved on 2026-11-24, and every site is now
current.** Putting the shut-in floor on a dry basis (`c4415cd`) shifted one
month's capacity-draw band across a boundary: coverage went **4 of 39 to 5 of
39**, zero-width months **35 to 34**, `width_for_80pc` **$3.12 to $3.08**, and
misses **11 above / 24 below to 11 above / 23 below**. The point forecasts did
not move.

Ten sites carried the old pair and all ten were corrected: the dashboard's
typed `band_coverage` dict and its regenerated `index.html`, the test that pins
it, `compare.py`'s `band_backtest` docstring (which the dashboard cites as its
source), four READMEs, `trading/INTEGRATION.md` and `trading/pricing_bridge.py`.
The pinning test used inequalities (`coverage < 0.25`, `zero_width_months > 30`)
so no suite caught the drift — that is why it needed finding by hand.

**One artefact cannot be brought current:**
`pricing/waha_netback/runs/forecast/band_backtest.png` is committed, shows the
superseded 4-of-39 band, and **nothing in the repo writes it** — a repo-wide
search finds no reference to the filename. Do not screenshot it.


**4. `pricing/waha_netback/runs/forecast/band_backtest.png` is committed but
no code in the repository writes it.** Its file date is 2026-11-23, one day
before the shut-in-floor change, and a repo-wide search finds no writer — only
`compare.band_backtest()`, which returns a DataFrame. It therefore shows the
superseded 4-of-39 band and **cannot be regenerated**. Use the table in §1.4
instead.

Two further items that are not stale but are routinely misread:

- **`pricing/supply`'s revision-error quantiles are not a forecast error and
  not a ± interval** (§3.4). One-sided, in sample, and EIA's error rather than
  ours.
- **`waha_netback`'s long-window R² of +0.653 is partly a window effect.** The
  39 months span 2022's high prices through 2024's collapse, so anything
  tracking the level scores well. On a shorter window with less level variation
  the same model scored **R² −0.484**.

---

## 7. How to reproduce every number on this page

From the repo root, with the root venv (`.venv/bin/python`). Python 3.12.2.

```bash
# 1.1  the price model's metrics, recomputed from the committed backtest
.venv/bin/python - <<'PY'
import pandas as pd, numpy as np
d = pd.read_csv('pricing/waha_netback/runs/forecast/backtest.csv')
e = d.predicted - d.realised
print('n %d  mae %.4f  rmse %.4f  me %+.4f  corr %.4f'
      % (len(d), e.abs().mean(), np.sqrt((e**2).mean()), e.mean(),
         d.predicted.corr(d.realised)))
PY

# 1.2-1.4  the benchmark table, the LP identity and the band
#          (run from the component's src/, which is how it imports)
(cd pricing/waha_netback/src && ../../../.venv/bin/python -c "
import importlib.util, sys, pandas as pd
s = importlib.util.spec_from_file_location('compare','compare.py')
m = importlib.util.module_from_spec(s); sys.modules['compare']=m; s.loader.exec_module(m)
months = m.scoreable_months(); t = m.targets(months); act = t['daily_mean']
h = m.netback_history(months).set_index('month')
h.index = pd.PeriodIndex(h.index, freq='M')
for name, p in [('forward', t['index_px']), ('persistence', act.shift(1)), ('model', h.predicted)]:
    j = pd.DataFrame({'p': p, 'a': act}).dropna(); err = j.p - j.a
    print('%-12s n=%d mae=%.4f corr=%+.4f' % (name, len(j), err.abs().mean(), j.p.corr(j.a)))
b = m.band_backtest(); print('band inside %d of %d, zero-width %d'
      % (b.inside.sum(), len(b), (b.width.abs() < 1e-9).sum()))
")

# 2  the net exports reconciliation gate
(cd pricing/net_exports && ../../.venv/bin/python src/forecast.py \
    --inputs ../runs --out /tmp/ne --source-vintage 2026-11-20 --nagf-exports 19.471)

# 3.1  the per-horizon demand table, from the tracked workbook
.venv/bin/python -c "
import pandas as pd
print(pd.read_excel('pricing/demand/res&comm+industrial/model/output/permian_backtest.xlsx',
                    sheet_name='By_horizon').to_string())"

# 3.2  net storage's horizon scorecard
.venv/bin/python -c "
import json
d = json.load(open('pricing/net-storage/runs/report/backtest_scorecard.json'))
print(json.dumps(d['texas_and_new_mexico']['change_mae_bcf']['rolling'], indent=1))
print(json.dumps(d['texas_and_new_mexico']['scenario_band'], indent=1))"

# 3.3  power's ladder, daily and monthly  (the RUNBOOK command, plus the step)
(cd pricing/demand/power && ../../../.venv/bin/python -c "
import backtest, forecast
h = forecast.history_for('archive'); cols = ['target'] + forecast.CANDIDATES['both']
for label, frame, kw in [('daily', h[cols], {}),
                         ('monthly', h[cols].resample('MS').mean(),
                          dict(step='MS', seasonal_lag=12, min_history=24))]:
    sc = backtest.scorecard(backtest.score(frame, range(1, 7), **kw))
    print(label, 'pooled', {k: round(v['wape'], 4) for k, v in sc['overall'].items()})
    print('  by horizon', {h_: round(v['model']['wape'], 4) for h_, v in sc['by_horizon'].items()})
")

# 3.4  supply's revision error by horizon
(cd pricing/supply && ../../.venv/bin/python -c "
import datetime, fetch, forecast, pandas as pd
rel = fetch.permian_vintages(datetime.date.today()); cur = rel[-1]
v = {r: fetch.steo_series(fetch.MARKETED_GAS, release=r) for r in rel[:-1]}
s = fetch.steo_series(fetch.MARKETED_GAS, release=cur)
a = s.loc[:fetch.release_metadata(cur)['last_historical_month']]
print((forecast.revision_error(v, a)[['p05','p25','p75','p95']] * 100).round(2).to_string())
")
```

The `waha_netback` and `supply` snippets need the component's own working
directory, because both import the shared contract as a bare
`from contract import ...`.

---

## 8. Test suites, run on 2026-11-24

There is no root `pytest` run — collection fails on duplicate test-module
basenames. Suites run one component at a time. Verified this session:

**All ten suites were re-run after the 2026-11-24 data-and-dashboard
restructure**, which moved `pricing/market_data/` into repo-root `data/` and
`pricing/dashboard/` to `dashboard/`. No count is repeated from an earlier
session.

| suite | result |
|---|---|
| `.venv/bin/python -m pytest pricing/tests -q` | **68 passed** (55 s) |
| `.venv/bin/python -m pytest pricing/supply/tests -q` | **25 passed** (76 s) |
| `.venv/bin/python -m pytest "pricing/demand/res&comm+industrial/tests" -q` | **4 passed** (12 s) |
| `cd "pricing/demand/res&comm+industrial/model" && PYTHONPATH=. ../../../../.venv/bin/python -m pytest tests -q` | **29 passed** (17 s) |
| `.venv/bin/python -m pytest pricing/demand/power/tests -q` | **103 passed** (113 s) |
| `.venv/bin/python -m pytest pricing/net-storage/tests -q` | **233 passed** (77 s) |
| `.venv/bin/python -m pytest pricing/net_exports/tests -q -m "not network"` | **234 passed**, 9 deselected (3 s) |
| `.venv/bin/python -m pytest pricing/waha_netback/tests -q` | **93 passed** (225 s) |
| `.venv/bin/python -m pytest dashboard/tests -q` | **21 passed** (51 s) |
| `.venv/bin/python -m pytest trading/tests -q` | **106 passed** (72 s) |

**916 tests, every suite green, no xfail.**

> Two counts that were carried here unverified were wrong, and both are
> corrected above: `pricing/waha_netback/tests` is **93**, not 92, which makes
> the total **916** rather than the 915 the root README used to print. The
> earlier 907 came from `pricing/tests` being listed as 60 when it is 68.
>
> The restructure also broke one test that no path change could have predicted:
> `trading/tests/test_integration_note.py` pins `pricing_bridge.py`'s line
> count against a number typed in `trading/INTEGRATION.md`, and a four-line
> comment added while repointing `HENRY_HUB_CURVE` moved it from 903 to 907.
> The note was corrected rather than the comment removed.
