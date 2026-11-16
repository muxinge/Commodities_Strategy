# Permian net storage — quantity forecast

Produces **`S_net,m`: net storage in Bcf per month**, for the Permian gas
balance used by the Waha pricing model:

```
supply = demand + net exports + net storage
```

Signed so `+` is net injection (storage acts as demand) and `−` is net
withdrawal (storage acts as supply). This component produces a **quantity
forecast only** — no trading signal, no storage valuation, no hedge ratios.
Those belong to the pricing optimization.

**Method.** Rolling intrinsic storage optimization (after the MathWorks
*Natural Gas Storage Valuation* webinar), with `linprog`/`intlinprog` replaced
by AMPL, used as a **forecaster rather than a valuer**: what is kept is the
optimizer's schedule, `x_m − y_m`.

**The hypothesis, stated so it can fail.** Storage operators respond to
forward spreads, so the schedule implied by the forward curve should predict
realized injections and withdrawals better than a seasonal average. **The
backtest rejects it.** Over 18 origins / 102 origin-horizon pairs
(2024-12 – 2026-05), the LP's schedule loses to the seasonal median — and to
forecasting zero change — at every horizon, on both the Texas-only and the
full Texas + New Mexico footprint. See *Measurement*.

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
| Curve simulation + rolling intrinsic | done, 300 paths |
| **Forward S_net forecast** | done, `runs/forecast/s_net.csv` |
| Backtest of the LP schedule vs the bar | **done — the LP loses.** See *Measurement* below. |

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

**This bar is not what the LP is scored against below.** It was measured over
64 origins, 2021-04 to 2026-07. The Waha basis leg the LP needs only has deep
history for about a year per contract, so the LP's own backtest runs 18
origins, 2024-12 to 2026-05 — about one and a half storage cycles. Comparing
the LP's MAE against 2.836 / 4.113 / 2.467 directly would be comparing two
different samples; see *Measurement* below, where `zero`/`persistence`/
`seasonal` are recomputed on the LP's own 18 origins instead.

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

## Measurement: the LP against its own bar

**The LP loses.** `backtest.score` + `backtest.scorecard` /
`backtest.level_rmse`, run over **18 origins / 102 origin-horizon pairs,
2024-12 to 2026-05** (70 month-end origins were considered; 37 were skipped
for a thin strip — fewer than two Waha basis contracts quote that far back —
8 for a short strip, 7 for a non-contiguous one). `zero`, `persistence` and
`seasonal` below are recomputed on these same 18 origins by
`benchmarks.score_benchmarks`, never the published 2.836 / 4.113 / 2.467 from
64 different origins above. Reported both ways, per `eia.py`'s standing
promise and because New Mexico is 81% of the footprint:
`inv_start_bcf` runs **9.4–18.7 Bcf** Texas-only against **43.3–67.2 Bcf** for
the full footprint. The scorecard behind every number here is
`runs/report/backtest_scorecard.json` (git-ignored). Reproduce it with:

```python
import sys; sys.path.insert(0, "src")
import backtest, pandas as pd
tidy = backtest.load_backtest_curve()
hist = pd.read_csv("runs/history/facility_history.csv")
for extra, label in ((backtest.DEFAULT_EXTRA, "TX+NM"), (None, "TX only")):
    scored = backtest.score(hist, tidy, extra=extra)
    print(label, backtest.scorecard(scored), backtest.level_rmse(scored, hist))
```

### Change MAE, in Bcf — the primary metric, and the one that loses clearly

**Texas + New Mexico (the shipped footprint):**

| horizon | pairs | **model** | zero | persistence | seasonal |
|---:|---:|---:|---:|---:|---:|
| 1 | 18 | 5.277 | 3.607 | 5.728 | **3.013** |
| 2 | 18 | 4.786 | 3.087 | 5.389 | **2.799** |
| 3 | 18 | 4.129 | 3.006 | 4.416 | **2.836** |
| 4 | 17 | 5.282 | 2.962 | 4.257 | **2.846** |
| 5 | 16 | 5.938 | 3.088 | 5.188 | **2.876** |
| 6 | 15 | 7.694 | 3.064 | 4.925 | **3.022** |
| **overall** | **102** | **5.448** | 3.140 | 4.989 | **2.896** |

**Texas only:**

| horizon | pairs | **model** | zero | persistence | seasonal |
|---:|---:|---:|---:|---:|---:|
| 1 | 18 | 2.527 | 2.157 | 2.739 | **1.854** |
| 2 | 18 | 2.190 | 1.898 | 2.905 | **1.734** |
| 3 | 18 | 2.131 | 1.820 | 2.268 | **1.720** |
| 4 | 17 | 2.576 | 1.844 | 2.585 | **1.778** |
| 5 | 16 | 3.050 | 1.907 | 2.895 | **1.876** |
| 6 | 15 | 3.594 | 1.856 | 2.613 | **1.955** |
| **overall** | **102** | **2.645** | 1.916 | 2.666 | **1.815** |

The LP **loses to the seasonal median and to forecasting zero change, at
every single horizon, on both footprints** — on the full footprint by
37–151% against zero and 46–155% against seasonal, by horizon. It beats persistence at short
horizons (1–3 on both footprints, 4 on Texas) — persistence is a genuinely
weak baseline here, repeating one large change every month — but loses to it
too from horizon 4 or 5 on, and badly by horizon 6 (7.694 vs 4.925 Bcf on the
full footprint). The error also **grows with horizon** for the LP (5.277 →
7.694 Bcf) while every baseline stays roughly flat (seasonal: 3.013 → 3.022);
a schedule that is wrong gets more wrong the further out it looks, which a
null model that never commits to a direction cannot.

The seasonal hypothesis this component's README opens with —  "the schedule
implied by the forward curve should predict realized injections and
withdrawals better than a seasonal average" — **is rejected by this
measurement.**

### Level RMSE over the six-month path, in Bcf — compounding tells a gentler but still losing story

Change MAE scores one month at a time; it cannot see whether a model's errors
cancel over a path or compound along it. `backtest.level_rmse` compounds each
model's own monthly change forecasts from the origin's `inv_start_bcf`, in
horizon order, and compares the resulting level against the actual inventory
at the target month.

**Texas + New Mexico** (same 18 origins / 102 pairs as above; pairs per
horizon fall off the same way, 18/18/18/17/16/15):

| horizon | pairs | **model** | zero | persistence | seasonal |
|---:|---:|---:|---:|---:|---:|
| 1 | 18 | **8.007** | 9.747 | 8.954 | 8.982 |
| 2 | 18 | 10.358 | **9.519** | 10.939 | 9.744 |
| 3 | 18 | 11.907 | **9.037** | 12.970 | 11.223 |
| 4 | 17 | 12.362 | **9.471** | 16.126 | 13.187 |
| 5 | 16 | 12.389 | **10.286** | 20.711 | 14.662 |
| 6 | 15 | 12.979 | **10.831** | 26.129 | 14.984 |
| **overall** | **102** | **11.384** | **9.796** | 16.613 | 12.204 |

**Texas only** (same 18 origins / 102 pairs, same per-horizon counts):

| horizon | pairs | **model** | zero | persistence | seasonal |
|---:|---:|---:|---:|---:|---:|
| 1 | 18 | **2.529** | 2.973 | 4.220 | 2.670 |
| 2 | 18 | 4.062 | **3.441** | 6.812 | 3.508 |
| 3 | 18 | 4.457 | **3.452** | 8.572 | 3.944 |
| 4 | 17 | 4.850 | **3.244** | 10.521 | 4.346 |
| 5 | 16 | 5.907 | **3.667** | 13.073 | 4.817 |
| 6 | 15 | 6.726 | **4.225** | 15.802 | 5.065 |
| **overall** | **102** | **4.857** | **3.499** | 10.309 | 4.091 |

Compounded, the LP is genuinely competitive at horizon 1 (best of the four on
Texas, third of four on the full footprint) and clearly beats persistence
everywhere — persistence's flat-repeat assumption compounds worst of all,
reaching 26.1 Bcf RMSE by horizon 6 on the full footprint. The LP is also
close to, and on the full footprint slightly ahead of, the seasonal median
overall (11.384 vs 12.204 Bcf). **But it still loses to the plainest possible
baseline, zero change, at every horizon on both footprints** — zero's flat
line through the level drifts less from the truth than the LP's schedule
does, every single month out. Level RMSE softens the headline; it does not
reverse it.

### Caveats on this measurement

- **The anchor is uniformly 3 months stale, at every one of the 18
  origins**, and the backtest does not bridge that gap with a nowcast the way
  the live forecast path does — the LP's starting inventory is simply the
  last published figure.
- **`EIA_ASSUMED_LAG_MONTHS = 2` (`benchmarks.py`) sets the New Mexico anchor
  at every one of the 18 origins.** New Mexico is 81% of the footprint, so
  the entire point-in-time claim for the combined-footprint numbers above
  rests on that one constant being right. It is not tested here — that is
  Task 5.
- **The New Mexico fixture carries no vintages.** Once a month is
  assumed-published, its *value* is today's fully revised figure, not what
  EIA actually showed on that day — timing-safe, revision-unsafe. This is
  inherited from the pre-existing benchmark code, not introduced here, but it
  flatters every New Mexico-containing number above slightly: a revision-safe
  measurement would likely look somewhat worse, not better.
- **The backtest scores a point forecast, not a scenario band.** Each row is
  the deterministic intrinsic schedule on the point curve, and the live
  forecast's own Monte Carlo band is degenerate in the near months anyway
  (p05 = base = p95 — see "five things" item 5 below, the LP sits on a
  rate-cap corner) — so a point forecast is what the near-term live path
  would show regardless.

### V2 decision, made on evidence, not implemented here

The design that produced this component names a fallback for exactly this
outcome: if the LP's schedule loses to the seasonal median, use the **LP
schedule as one feature alongside seasonality and inventory level in a
simple regression**, rather than the LP's raw output on its own. This
measurement is the evidence that fallback is warranted — the LP's change
forecasts lose to seasonal at every horizon on both footprints, and losing to
zero-change too rules out "the LP's sign is right but its scale is off" as a
fix. **This is a V2 decision, recorded here and not implemented, prototyped,
or scheduled by this task.**

## The forecast, and five things the build turned up

`python src/forecast.py runs/history/facility_history.csv runs/forecast` runs
the whole chain: history → nowcast the unobserved months → asset parameters →
Bloomberg curve → PCA factors → rolling intrinsic → scenarios.

Current output (curve of 2026-11-11, 300 paths), `S_net` in Bcf:

| | Dec 26 | Jan 27 | Feb 27 | Mar 27 | Apr 27 | May 27 | total |
|---|---:|---:|---:|---:|---:|---:|---:|
| **median** | −10.6 | −8.1 | −5.5 | +7.1 | +6.8 | +6.9 | |
| mean | −10.6 | −7.7 | −5.3 | +4.2 | +4.6 | +5.4 | **−9.0** |
| p05 … p95 | — | — | — | −4.7…+7.1 | −6.3…+6.9 | −4.9…+7.1 | −29.3 … −0.7 |
| *seasonal benchmark* | *−0.8* | *−4.9* | *−4.1* | *+1.7* | *+2.7* | *+3.7* | *−1.6* |

The optimizer is far more aggressive than seasonality: sell into the winter
strength ($2.61 in January) and refill into the spring collapse ($0.86 in
April). **This has now been validated, and it loses.** See *Measurement*
above: the LP's change forecasts are worse than forecasting zero change or
the seasonal median at every horizon, on both the Texas-only and full
footprints (18 origins / 102 pairs). The aggressive schedule above is not
one the backtest supports.

Five things worth knowing, each of which changed the model:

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
   decisions.** Simulated January prices span $0.98–$4.50 after one month,
   yet **59% of 300 paths produce an identical schedule** and December is
   the same on all 300. The curve's $1.76 Jan–Apr spread dwarfs one month of
   volatility (~$0.42), so the optimizer slams to the same rate bound almost
   regardless of price; only by March has enough drift accumulated to flip
   the ranking. That is real LP behaviour, not a simulation failure, and it
   is why `monte_carlo.png` shows paths rather than a fan — a fan hides it.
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

**Nothing parametric has been fitted yet.** The seasonal benchmark is a
non-parametric rule (median of prior same-calendar-month changes published by
the origin), so there is no training split and nothing to overfit. The
optimizer itself has no fitted parameters either — it is a deterministic LP
on observed rate caps and estimated ratchets — which is why *Measurement*
above needed no holdout: there was nothing to protect from overfitting,
only a result to read.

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
