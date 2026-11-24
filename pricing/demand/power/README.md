# Power burn

ERCOT gas-fired generation converted to gas demand, for the local-demand term
of the Waha balance.

**Mike's model is the chosen component, now flattened into this folder.** Three
other variants were removed in the cleanup and remain recoverable from git
history at `9745169`:

| Removed | Why |
|---|---|
| `dev_component/` | byte-identical to `raahul/` |
| `raahul/` | byte-identical to `dev_component/` |
| `rashedul/` | predicted ERCOT system load in MW, not gas burn |

## Status — see `TODO.md`

Both gaps the original cleanup flagged here are closed:

1. **Footprint.** `build_far_west_inputs.py` dispatches the full 22-county
   ERCOT Far West footprint (`TX_COUNTIES`), including Pecos and Reeves —
   the counties the Waha hub and Waha Gas Storage sit in — and asserts the
   dispatched fleet's counties are a subset of the load zone's own
   footprint. New Mexico's Eddy and Lea counties are outside ERCOT
   entirely and are covered separately, as a flat monthly additive term
   (`new_mexico_monthly_burn`), not folded into the TX fleet.
2. **Validation.** `backtest.py` (Task 7) runs a rolling-origin,
   strictly point-in-time backtest of `forecast.py`'s regression (Task 6)
   against two naive baselines, for every candidate regressor set and
   both load sources. The numbers are below, in "Measurement" — including
   where the model loses to persistence, because it does, on one of the
   two sources.

## Source data

The EIA-860 and EIA-923 workbooks are no longer committed. Fetch them:

```bash
python fetch_eia_bulk.py
```

That downloads the two archives and extracts only the three sheets the model
reads, into the paths it already expects. `downloads/` is git-ignored.

## Load data: two sources, different tradeoffs

`ercot_client.py` and `native_load.py` share an interface -- same function
names (`hourly_load`, `daily_mwh`), same index name (`local_time`), same
output columns (`far_west_mw`, `west_mw`, `ercot_total_mw`) -- but they are
**not** interchangeable, because they do not publish the same quantity.

### They disagree, and they disagree most in the zone this model is about

Measured over calendar 2025, archive against the committed API extract:

| Series | corr(API, archive) | API mean MW | archive mean MW |
|---|---:|---:|---:|
| `ercot_total_mw` | **0.997** | 56,449 | 55,743 |
| `west_mw` | 0.844 | 1,443 | 1,384 |
| `far_west_mw` | **0.780** | 7,606 | 7,478 |

The ERCOT-wide totals agree almost exactly. Far West does not. The hourly
difference in Far West has a standard deviation of **299 MW** against the
series' own standard deviation of 419-469 MW -- the disagreement is about
two thirds the size of the variation being modelled. It is seasonal too:
the API runs 200-300 MW above the archive from November through April and
40-70 MW *below* it in July and August.

Far West load is dominated by oil-and-gas industrial load with a large
behind-the-meter gas-fired component, which is exactly the kind of load the
two definitions treat differently; that is consistent with the pattern
above but is not something this repo has confirmed.

**What follows from this.** Fitting on one series and backtesting on the
other puts a regime break at the join, which produces a healthy-looking
backtest and a wrong forecast. Pick one and use it end to end. Which one
actually drives Far West gas burn is an open question, not settled here.

| | `ercot_client.py` | `native_load.py` |
|---|---|---|
| Credentials | needs `ERCOT_USERNAME` / `ERCOT_PASSWORD` / `ERCOT_SUBSCRIPTION_KEY` | none -- fetches from a public, unauthenticated listing page |
| Coverage | 2019-01-01 through today | 2019-01-01 through the end of *last* month |
| Load (Far West, West, ERCOT-wide) | yes | yes |
| Wind / solar by weather zone | yes (`download_renewable`) | **no** |

**`native_load.py` removes the credential dependency for load only.** Nobody
has ERCOT credentials set in this environment, so until now the whole
project's backtest window was stuck at the single committed year, 2025.
`native_load.py` scrapes ERCOT's public "Native Load" archive
(`https://www.ercot.com/gridinfo/load/load_hist`, plain HTML, no key needed)
for the same two weather zones the power-burn model uses, back to 2019. The
tradeoff: ERCOT overwrites each year's workbook in place rather than
publishing daily, so the keyless archive always lags about a month behind
today -- it cannot replace `ercot_client.py` for up-to-the-day runs, only
extend the backtest window further into the past without needing a key.

**Wind and solar are not available keylessly at weather-zone granularity.**
The public "Hourly Aggregated Wind and Solar Output" archives (MIS report
13424, covering 2023-2025 only) report ERCOT-wide totals with no regional
breakdown. Getting wind/solar split by weather zone (Far West vs. West)
still requires the authenticated public-reports API that `ercot_client.py`
already uses (`download_renewable`). This module does not unlock regional
renewables -- only regional load, further back in time, without a key.
They exist, committed, for 2025 only (`data/ercot_wind_west_2025.csv`,
`data/ercot_solar_far_west_2025.csv`) -- the single reason any
net-of-renewables treatment of this market is confined to that one year,
regardless of which load source backs it.

## The demand model (`forecast.py`, Task 6)

**Recipe:** regress daily Far West zone load (MW) on a candidate set of
regressors, turn the predicted load into a gas-fleet capacity factor,
dispatch the merit order cheapest-heat-rate-first to that capacity factor
for an implied Texas gas-fired burn, then add New Mexico's monthly Bcf/d
as a flat additive term.

```python
CANDIDATES = {
    "weekend":     ["is_weekend", "annual_sin", "annual_cos"],                               # calendar only
    "temperature": ["is_weekend", "annual_sin", "annual_cos", "cdd", "hdd"],                  # + Midland weather
    "production":  ["is_weekend", "annual_sin", "annual_cos", "permian_production_bcfd"],     # + STEO production
    "both":        ["is_weekend", "annual_sin", "annual_cos", "cdd", "hdd", "permian_production_bcfd"],
}
```

`cdd`/`hdd` are cooling/heating degree-days (base 65°F) off a daily
Midland mean temperature fetched keylessly from Open-Meteo's archive API
(`weather.py` -- written locally rather than importing the sibling
res&comm+industrial model's own weather fetcher, per this component's
independence requirement). `permian_production_bcfd` is
`pricing.supply.fetch.steo_series(MARKETED_GAS)`, combining the `jun24`
vintage (covers 2020-01 on) with the current release (revises recent
months, extends into EIA's own forward STEO forecast) -- the current
release wins on overlap. Training/backtest data is truncated to STEO's
last actually-historical month (the month before "today"); forecasting
forward legitimately uses STEO's own forward curve as the production
input, since that is EIA's forecast, not ours.

`select_model(history, holdout)` picks a candidate by holdout error, never
touching the last `holdout` rolling-origins while choosing (see
"Measurement" below for what that holdout actually catches). `forecast`
calls it rather than hardcoding a candidate.

### Converting predicted load to Texas gas burn

The conversion is two steps, and only the first is an assumption.

**Step 1, load → capacity factor, is assumed.** The *registered* gas fleet
is 2,681.3 MW against a ~7,500 MW zone load; most Far West load is served
by behind-the-meter generation and imports EIA-860 cannot see
(`build_far_west_inputs.py`'s `TODO.md`), and there is no daily series of
actual Far West gas burn to fit against. So
`CAPACITY_FACTOR_AT_REFERENCE_LOAD = 0.475` (the midpoint of the 45-50%
range TODO.md's independent cross-check implies) anchors the fleet's
capacity factor at the fitting history's own mean load and scales linearly
from there. **Which point in 45-50% is right, and whether capacity factor
really moves linearly with zone load, is a product decision this code
flags and does not resolve.**

Note what this is *not*: dispatching the merit order against Far West zone
load directly, gross or net of wind/solar, was tried and rejected, because
either one exceeds 2,681 MW in essentially every hour of 2025 and would
pin the fleet at 100% CF always -- a constant, not a function of load,
flatly contradicting that same 45-50% cross-check. The capacity factor
still comes from the anchor, not from zone load exceeding fleet capacity.

**Step 2, capacity factor → burn, is the merit order.**
`texas_burn_bcfd` dispatches the required MW in ascending heat rate and
sums each running unit's own MW × its own heat rate, part-loading the
marginal unit; `fleet_max_bcfd()` (0.5936 Bcf/d) is still the clip, now
meaning every unit flat out at its own rate. This replaced charging every
MW the fleet's single capacity-weighted **9.556 MMBtu/MWh**, which threw
the merit order away: heat rates run **7.00-12.57**, and generators
dispatch cheapest-first, so the marginal unit is 7.83 at 30% of the fleet,
10.17 at 50%, 10.81 at 70% and 12.57 at 95%. At `0.475` the units actually
running average **7.74 MMBtu/MWh, not 9.556** — the old path overstated
their burn by 19%. The two agree exactly at 100% CF, where
`Σ(MW_i × heat_rate_i) ≡ total_MW × weighted-average heat rate`; that
identity is pinned by
`tests/test_forecast.py::test_dispatch_at_full_output_equals_the_average_heat_rate_path`,
and it is what makes the dispatch a refinement of the old conversion
rather than a different model.

New Mexico (Eddy + Lea) is `build_far_west_inputs.new_mexico_monthly_burn`,
which only has 2025 (EIA-860/923's bundled workbook year). 2025's monthly
values (mean 0.140 Bcf/d, range 0.109-0.189) are used as a standing
calendar-month "normal" for forecasting any other month -- there is
nothing else to use. It is a flat additive term with no scenario spread:
all nine `SCENARIOS` carry the same New Mexico number for a given month.

### Scenarios

`base` is the point forecast. `p05`/`p25`/`p75`/`p95` shift the predicted
load by the chosen model's own in-sample residual quantiles (computed in
load space, before the burn conversion). `warm`/`cold` shift the
temperature input by ±1 pooled standard deviation of the historical
temperature anomaly from its own calendar-month normal. `high_production`/
`low_production` scale the production input by ±1 standard deviation of
STEO's own historical month-on-month percent change. None of these are
calibrated prediction intervals -- they are documented, simple spreads
around the point forecast, open to revision.

## Backtest (`backtest.py`, Task 7)

`score(history, horizons)` is a rolling-origin, strictly point-in-time
backtest, mirroring `pricing/net-storage/src/benchmarks.py`'s shape
(`origin`/`horizon`/`target`/`actual` columns; `scorecard`'s
`observations`/`origins`/`overall`/`by_horizon` dict) so the two
components' scorecards read the same way. At every origin it refits a
plain OLS (intercept + whatever columns `history` carries besides
`target`) on `history.loc[:origin]` only, then compares its forecast
against:

- **`persistence`** -- today's actual value, held flat across every
  horizon (the standard day-ahead load-forecasting null).
- **`seasonal_naive`** -- the actual value exactly 7 days before the
  target (same weekday, the prior week), always itself knowable as of the
  origin for a 1-6 day horizon.

`backtest.py` knows nothing about `forecast.py`'s `CANDIDATES`: scoring
one candidate means building a `history` frame with just that candidate's
columns (plus `target`) first.

## Measurement

Every `CANDIDATES` entry x both load sources, scored by horizon 1-6
(`holdout`/`select_model` figures use `holdout=60` rolling-origins).
**The two load sources' windows are not comparable and are stated next to
every score** -- the archive gives 2019-2026 for load; the committed API
extract gives 2025 only; `production`/`both` are further confined to
2020-01 on even within the archive (STEO's Permian breakout starts at the
`jun24` vintage).

### Overall (all horizons 1-6 pooled)

| source (window) | candidate | model MAE (MW) | model WAPE | persistence WAPE | seasonal_naive WAPE | beats persistence? |
|---|---|---:|---:|---:|---:|---|
| archive (2019-01-01..2026-10-31, n=16,611) | weekend | 1,305.0 | 23.97% | 2.43% | 2.70% | **no** |
| archive (2019-01-01..2026-10-31, n=16,611) | temperature | 1,289.0 | 23.68% | 2.43% | 2.70% | **no** |
| archive (2020-01-01..2026-10-31, n=14,421) | production | 235.7 | 4.12% | 2.41% | 2.68% | **no** |
| archive (2020-01-01..2026-10-31, n=14,421) | both | 212.1 | 3.70% | 2.41% | 2.68% | **no** |
| api (2025-01-01..2025-12-31, n=1,623) | weekend | 176.1 | 2.29% | 2.68% | 2.85% | yes |
| api (2025-01-01..2025-12-31, n=1,623) | temperature | 168.1 | 2.18% | 2.68% | 2.85% | yes |
| api (2025-01-01..2025-12-31, n=1,623) | production | 173.4 | 2.25% | 2.68% | 2.85% | yes |
| api (2025-01-01..2025-12-31, n=1,623) | both | 165.2 | **2.15%** | 2.68% | 2.85% | yes |

**On the archive source (7+ years), every candidate loses to persistence**
-- badly for the two calendar/weather-only candidates (24% WAPE vs.
persistence's 2.4%), and still clearly for `production`/`both` (3.7-4.1%
vs. 2.4%). **On the committed one-year API source, all four candidates
beat both naive baselines**, `both` best at 2.15% WAPE against
persistence's 2.68%. This is not a contradiction -- it is one real
finding with one real explanation, and it directly echoes the previous
power model's own fate (lost to persistence on Far West, 5.96% vs. 2.92%
WAPE, a comparison its README once omitted even though its own JSON had
it -- not repeated here):

Far West load grew substantially over 2019-2026 as Permian activity
expanded (the archive's own full-period mean, ~5,370 MW, sits well below
the single-year 2025 mean the task's own measurement quotes, ~7,478-7,606
MW). `weekend`/`temperature` have no term that can track a multi-year
growth trend -- a single annual Fourier harmonic repeats identically every
year -- so across 7+ years they are left fitting a moving target with a
fixed-amplitude cycle, and the error is enormous. `production` happens to
also grow over this period, so it acts as a trend proxy and closes most
of that gap (23.97% -> 4.12%), but not all of it. Confined to a single
year (api, or any one archive year), there is no multi-year trend left to
miss, and the same regressors are good enough to beat both naive
baselines outright.

**By horizon, persistence itself is the moving target.** At horizon 1
(tomorrow), persistence is extremely hard to beat (archive: 90.5 MW MAE;
api: 156.5 MW) because consecutive days' load is highly autocorrelated.
Persistence's own error grows steadily with horizon (archive: 90.5 -> 147.5
MW h1->h6; api: 156.5 -> 227.5 MW) while the regression's error is close
to flat across horizons (it never uses yesterday's load at all). On the
api source this crossover actually happens: `both` is a dead heat with
persistence at h=1 (156.6 vs. 156.5 MW) and clearly ahead by h=6 (172.0
vs. 227.5 MW). On the archive source the regression never catches up
within horizon 6 even for `both` (215.3 MW vs. persistence's 154.3 MW).

| source | candidate | h=1 model/persistence (MW) | h=6 model/persistence (MW) |
|---|---|---:|---:|
| archive | both | 208.4 / 94.4 | 215.3 / 154.3 |
| api | both | 156.6 / 156.5 | 172.0 / 227.5 |

### Selection vs. holdout (selection-overfitting check)

`select_model(history_for(source), holdout=60)`:

| source | candidate | selection MAE (MW) | holdout MAE (MW) | chosen by selection | best on holdout |
|---|---|---:|---:|---|---|
| archive | weekend | 1,288.4 | 2,088.4 | | |
| archive | temperature | 1,272.9 | 2,047.8 | | |
| archive | production | 224.7 | 684.4 | | |
| archive | **both** | **201.2** | **654.0** | **yes** | **yes** |
| api | weekend | 158.9 | 241.0 | | |
| api | **temperature** | **150.4** | 234.9 | **yes** | |
| api | production | 162.6 | 214.4 | | |
| api | both | 154.5 | **205.6** | | **yes** |

For the archive source, selection and holdout agree (`both` wins both).
**For the api source they do not: `temperature` has the lowest
selection-window MAE (150.4 vs. `both`'s 154.5) but the worse
holdout-window MAE (234.9 vs. `both`'s 205.6).** This is the same
selection-overfitting signature a deleted earlier model's saved metrics
showed (`production` beat `production+temperature` on its test set, 409
vs. 456 MW, while losing on selection, 301 vs. 265 MW) -- smaller here,
but the same shape: the candidate that looks best without touching the
holdout is not always the candidate that is actually best on it.
`select_model` only ever uses the selection column to choose, by
construction (see `backtest.py`'s docstring and
`test_selection_uses_a_holdout_never_seen_during_selection`), so this gap
is a property of the data, not a leak in the selection code -- and it is
exactly why both numbers are reported here instead of just the winner.

## Open product decisions

Everything below is implemented, measured, and left for a human to
choose -- none of it is hardcoded as "the" answer:

- **Which load source** drives a live forecast. `forecast()` defaults to
  `source="archive"` for operational robustness (no credentials, a
  longer window) -- not because the measurement above shows it more
  accurate. It measurably is not, on this backtest's own terms.
- **Which point in the 45-50% capacity-factor range** (and whether a
  linear load->burn scaling is right at all) converts predicted load to
  Texas gas burn -- there is no observed burn series to fit against, so
  this cannot become a measured choice without a new data source.
- **The exact "calendar effects only" feature set** for the `weekend`
  baseline (here: weekend flag + one annual Fourier harmonic). Day-of-week
  dummies, holiday flags, or a richer seasonal basis are all defensible
  alternatives not tried here.
- **No short-range weather or production forecast feed.** Future
  `cdd`/`hdd` use a calendar-month climatological normal, and future
  production uses STEO's own forward curve; a real forecast API for
  either would change the "day" periods' accuracy, untested here.
- **The scenario-band construction** (empirical residual quantiles for
  p05/p25/p75/p95; ±1 sd for warm/cold and high/low production) is a
  simple, documented spread, not a calibrated prediction interval.
- **`holdout=60` rolling-origins and horizons 1-6** are this report's
  defaults for `select_model`/the measurement above, not validated as
  optimal choices in themselves.

## The backtest at monthly horizons — read this before the daily table

The daily scorecard above says every candidate loses to persistence. That
is true, and it is the wrong horizon to judge this component on.

The contract this component feeds is **one balance-of-month + six forward
months** plus 14 days. A Waha–Henry basis *calendar* spread is a view on
the shape of those months. At 1–6 **days** ahead, daily load is so
autocorrelated that persistence is near-unbeatable by anything structural;
at 1–6 **months** ahead it is a much weaker baseline.

Same `score()`, same candidates, same archive source, `step="MS"`,
seasonal-naive at a 12-month lag, 24 months minimum training:

**WAPE %, by monthly horizon**

| horizon | both | production | temperature | weekend | persistence | seasonal-naive |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 3.88 | 4.23 | 28.24 | 28.01 | **1.84** | 11.76 |
| 2 | 4.90 | 5.00 | 29.47 | 29.11 | **2.97** | 11.77 |
| 3 | 5.50 | 5.72 | 30.24 | 30.08 | **3.87** | 11.62 |
| 4 | 6.23 | 6.62 | 30.88 | 31.04 | **4.57** | 11.51 |
| 5 | 7.20 | 7.57 | 30.72 | 31.06 | **5.50** | 11.46 |
| 6 | 7.99 | 8.33 | 30.76 | 31.01 | **6.37** | 11.38 |

Overall, horizons 1–6 pooled:

| candidate | window | n | model | persistence | seasonal-naive |
|---|---|---:|---:|---:|---:|
| weekend | 2019-01 .. 2026-10 | 405 | 30.04 | 4.61 | 11.78 |
| temperature | 2019-01 .. 2026-10 | 405 | 29.30 | 4.61 | 11.78 |
| production | 2020-01 .. 2026-10 | 333 | 4.40 | 4.16 | 11.59 |
| **both** | 2020-01 .. 2026-10 | 333 | **3.90** | 4.16 | 11.59 |

**What this says — corrected 2026-11-13.** An earlier version of this table
showed `both` beating persistence from horizon 3 on. That was wrong. The
backtest was predicting each target date from that date's **realized**
`cdd`, `hdd` and `permian_production_bcfd` — the observed weather and a
production figure published months later. Training was point-in-time;
prediction was not, and the two baselines got no equivalent help. A test
that hands the model a feature identical to the target scored
**1.6e-16 WAPE**, which is how the leak was found.

With the prediction built from what the origin actually knew
(calendar-month weather normals, last observed production), **no candidate
beats persistence at any horizon**. `both` is the best of the four and
still beats seasonal-naive everywhere by a wide margin, and the gap to
persistence narrows with horizon (2.1x at h1, 1.25x at h6) — but it does
not close within six months.

Treat "which regressor family to ship" as open again. `both` remains the
best-performing candidate; what is no longer supported is the claim that
it beats a free baseline.

`weekend` and `temperature` collapse to ~30% because neither carries a
trend term and Far West load grew 122% over the window — a single annual
Fourier harmonic repeats every year against a target that does not.
`production` works partly because it is also a trend proxy. That is worth
knowing before reading it as an economic relationship.

Windows differ and are stated: any candidate using production is confined
to 2020-01 onward, because that is as far back as STEO's Permian series
reaches.

**Which candidate to ship is still Muxin's call.** Nothing here is
hardcoded as the winner.

## Observed burn: the calibration target that does exist

The forecast's load-to-burn conversion was built on the assumption that no
observed burn series existed anywhere in this project. One does. The same
EIA-923 machinery that produces New Mexico's burn produces Texas's, for
exactly the fleet `texas_merit_order()` describes:

`build_far_west_inputs.texas_monthly_burn(year)` → TX Far West, Bcf/d.

2025, measured:

| | Bcf/d |
|---|---:|
| TX Far West (22 counties) | 0.269 |
| NM Permian (Eddy + Lea) | 0.140 |
| **Permian total** | **0.409** |
| NM share | **34.3%** |

`observed_capacity_factor(2025)` = **0.4533**, against the
`CAPACITY_FACTOR_AT_REFERENCE_LOAD = 0.475` placeholder in `forecast.py`.
The placeholder is close, but it no longer has to be a placeholder — and
the 34.3% NM share now agrees with the figure measured by a completely
independent route, which is the cross-check the design asked for.

One caveat that the merit-order dispatch makes visible: 0.4533 divides the
observed burn by the fleet running flat out *at its average heat rate*. Read
through the dispatch order instead — efficient units first, so fewer MMBtu
per MW — the same 0.269 Bcf/d implies **1,446 MW running, a capacity factor
of 0.539**, above the 45–50% band rather than inside it. Both numbers are
arithmetic on the same measurement; they differ only in which heat rate the
running MW are charged, and the dispatch-order one is the consistent
companion to `texas_burn_bcfd`. `CAPACITY_FACTOR_AT_REFERENCE_LOAD` is
deliberately left at 0.475 anyway — see below.

### The conversion is miscalibrated, and now that can be measured

Running `texas_burn_bcfd` on **actual** 2025 load — no forecast error
involved, just the load-to-burn step — against what EIA-923 says those
plants actually burned:

| 2025 | old: MW × 9.556 avg | now: merit-order dispatch | observed (EIA-923) | ratio now |
|---|---:|---:|---:|---:|
| Jan | 0.3823 | 0.3351 | 0.2463 | 1.36 |
| Feb | 0.3696 | 0.3217 | 0.2439 | 1.32 |
| Mar | 0.3681 | 0.3200 | 0.2023 | 1.58 |
| Apr | 0.3781 | 0.3307 | 0.1630 | **2.03** |
| May | 0.3883 | 0.3416 | 0.2742 | 1.25 |
| Jun | 0.3959 | 0.3496 | 0.2649 | 1.32 |
| Jul | 0.4060 | 0.3609 | 0.2884 | 1.25 |
| Aug | 0.4156 | 0.3717 | 0.3421 | 1.09 |
| Sep | 0.4103 | 0.3658 | 0.3514 | **1.04** |
| Oct | 0.3987 | 0.3527 | 0.2982 | 1.18 |
| Nov | 0.3994 | 0.3535 | 0.2866 | 1.23 |
| Dec | 0.3975 | 0.3514 | 0.2672 | 1.32 |
| **mean** | **0.3925** | **0.3462** | **0.2690** | **1.287** |

Two problems, both visible here:

1. **The level is 29% too high — it was 46%.** Dispatching the merit order
   cheapest-first instead of charging every MW the fleet average removed
   roughly a third of the overstatement (1.46× → 1.287×), because at 2025's
   load the running units average 8.43 MMBtu/MWh, not 9.556. The rest is
   the capacity-factor anchor, which the dispatch does not touch:
   `texas_burn_bcfd` anchors capacity factor to the *whole-window* mean load
   (2019–2026, ~5,370 MW) while 2025 load averages ~7,478 MW, so the ratio
   still scales burn up accordingly. `observed_burn_scale` moved from
   **0.685 to 0.815** on the same measurement.
2. **The seasonal shape is still wrong.** The conversion is nearly flat
   (0.320–0.372) while observed burn swings 0.163–0.351 — it misses the
   spring trough entirely. Dispatch order cannot fix this; the shape comes
   from the load regression and the linear capacity-factor assumption.

The cause of what remains in (1) is the structural fact the footprint work
turned up: **Far West load grew 122% since 2019 but the gas fleet did not** —
the new load is served by the wind, solar and storage build-out. Any
conversion that scales capacity factor proportionally with zone load will
systematically over-forecast gas demand, which for a Waha basis trade
overstates local demand and biases the basis forecast in one direction.

**The anchor is still not fixed here**, because how to recalibrate the level
is a modelling choice reserved for Muxin, and 0.475 is left exactly where
TODO.md's cross-check put it. What the dispatch fix settles is only the
MW → burn mapping; what is still open is the load → capacity factor one,
against the target that does exist: `texas_monthly_burn(year)` and
`observed_capacity_factor(year)`.
