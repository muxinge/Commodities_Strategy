# Power burn

ERCOT gas-fired generation converted to gas demand, for the local-demand term
of the Waha balance. Emits **`PowerBurn`** in Bcf/d over the shared contract's
21 periods.

**`validated: false`.** The component is backtested with an honest
rolling-origin scorecard and it **loses to persistence on the archive load
source at every horizon, daily and monthly**. Its level is set by one scalar
fitted on one year. Read *Design decisions* before using a number.

## What this is

| Path | What |
| --- | --- |
| `native_load.py` | ERCOT Native Load archive, 2019 → end of last month. Keyless |
| `ercot_client.py` | ERCOT's credentialed public-reports API. Same interface, **not** interchangeable — see below. Needs `ERCOT_USERNAME` / `ERCOT_PASSWORD` / `ERCOT_SUBSCRIPTION_KEY`, which nobody has set here; its committed 2025 extract is read as a plain CSV instead |
| `weather.py` | Daily Midland mean temperature from Open-Meteo's archive API, keyless, for `cdd`/`hdd` base 65°F |
| `fetch_eia_bulk.py` | Downloads the EIA-860/923 archives and extracts only the three sheets the model reads. The `.zip`s are committed; `downloads/x860/` and `downloads/x923/` are the gitignored extractions |
| `build_far_west_inputs.py` | The 22-county ERCOT Far West footprint (`TX_COUNTIES`, including Pecos and Reeves, where the Waha hub and Waha Gas Storage sit), the gas fleet, `new_mexico_monthly_burn`, and the observed-burn target `texas_monthly_burn` / `observed_capacity_factor` |
| `build_natural_gas_merit_order.py` | The fleet's heat-rate ladder |
| `forecast.py` | The model. **Prints** the contract frame; it writes nothing |
| `publish.py` | The chart and `summary.json` under `runs/forecast/` |
| `backtest.py` | Rolling-origin, strictly point-in-time scoring against two naive baselines |
| `RUNBOOK.md`, `TODO.md` | Operational notes. **`RUNBOOK.md` prescribes `/opt/anaconda3/bin/python3` throughout, which is wrong now** — there is one venv, at the repo root. Substitute `../../../.venv/bin/python` for every interpreter it names |

Three other model variants were removed in the original cleanup and remain
recoverable from git history at `9745169`: `rashedul/`, which predicted ERCOT
system load in MW rather than gas burn, and two further snapshots. An earlier
version of this file listed `dev_component/` and `raahul/` as byte-identical
survivors; **neither directory exists.**

## Running it

From the repo root, after the root install (see
[`../../README.md`](../../README.md)):

```bash
cd pricing/demand/power

# once: the EIA-860/923 workbooks
../../../.venv/bin/python fetch_eia_bulk.py

# the forecast -- this PRINTS the contract frame and writes no file
../../../.venv/bin/python forecast.py

# the chart and summary.json
../../../.venv/bin/python publish.py --out runs/forecast
```

**No CLI in this component writes `pricing/runs/power*.csv`.** The copies
there were produced by hand. If you need the frame on disk, call the library:

```python
from datetime import date
import forecast
f = forecast.forecast(date.today())                   # keyless archive load
f_api = forecast.forecast(date.today(), source="api") # committed 2025 API extract
f.to_csv("../../runs/power_observed.csv", index=False)
```

`forecast.py` takes a couple of minutes: model selection reruns the
rolling-origin backtest across all four candidates. `publish.py` accepts
`--today` and `--calibration {raw,observed}`; `observed` is the default and is
what `pricing/runs/power_observed.csv` ships.

## Testing it

```bash
.venv/bin/python -m pytest pricing/demand/power/tests -q     # 103 passed
```

About two minutes on a warm cache. `test_footprint.py` needs the EIA
workbooks and skips itself without them. `test_forecast.py` and
`test_backtest.py`'s history-building tests fetch real data over the network —
ERCOT's keyless Native Load archive, Open-Meteo, EIA's STEO archive — all
keyless, cached under `.cache/` after the first run.

To reproduce the scorecard below:

```bash
cd pricing/demand/power && ../../../.venv/bin/python -c "
import backtest, forecast
history = forecast.history_for('archive')
scored = backtest.score(history[['target'] + forecast.CANDIDATES['both']], range(1, 7))
print(backtest.scorecard(scored)['overall'])
"
```

## Design decisions

### Two load sources, and they must not be mixed

`ercot_client.py` and `native_load.py` share an interface — same function
names (`hourly_load`, `daily_mwh`), same index name (`local_time`), same
columns (`far_west_mw`, `west_mw`, `ercot_total_mw`) — but they do not publish
the same quantity.

| | `ercot_client.py` | `native_load.py` |
|---|---|---|
| Credentials | three env vars, unset here | none |
| Coverage | 2019-01-01 → today | 2019-01-01 → end of *last* month |
| Wind / solar by weather zone | yes (`download_renewable`) | **no** |

Measured over calendar 2025, archive against the committed API extract:

| Series | corr | API mean MW | archive mean MW |
|---|---:|---:|---:|
| `ercot_total_mw` | **0.997** | 56,449 | 55,743 |
| `west_mw` | 0.844 | 1,443 | 1,384 |
| `far_west_mw` | **0.780** | 7,606 | 7,478 |

The ERCOT-wide totals agree almost exactly. **Far West does not**, and that is
the zone this model is about. The hourly difference there has a standard
deviation of **299 MW** against the series' own 419–469 MW — about two thirds
the size of the variation being modelled — and it is seasonal: the API runs
200–300 MW above the archive from November through April and 40–70 MW *below*
it in July and August.

Fitting on one series and backtesting on the other puts a regime break at the
join, which produces a healthy-looking backtest and a wrong forecast. **Pick
one and use it end to end.** Which one actually drives Far West gas burn is an
open question, not settled here.

Wind and solar are not available keylessly at weather-zone granularity: the
public aggregated wind/solar archives report ERCOT-wide totals only. The
committed 2025 files (`data/ercot_wind_west_2025.csv`,
`data/ercot_solar_far_west_2025.csv`) are the single reason any
net-of-renewables treatment is confined to that one year.

### The model

Regress daily Far West zone load on a candidate set, turn predicted load into
a gas-fleet capacity factor, dispatch the merit order cheapest-first to that
capacity factor for an implied Texas burn, then add New Mexico as a flat
monthly additive term.

```python
CANDIDATES = {
    "weekend":     ["is_weekend", "annual_sin", "annual_cos"],
    "temperature": ["is_weekend", "annual_sin", "annual_cos", "cdd", "hdd"],
    "production":  ["is_weekend", "annual_sin", "annual_cos", "permian_production_bcfd"],
    "both":        ["is_weekend", "annual_sin", "annual_cos", "cdd", "hdd", "permian_production_bcfd"],
}
```

`permian_production_bcfd` is `pricing.supply.fetch.steo_series(MARKETED_GAS)`,
stitching the `jun24` vintage onto the current release, current wins on
overlap. Training data is truncated to STEO's last actually-historical month;
forecasting forward uses STEO's own forward curve, since that is EIA's
forecast and not ours. `select_model(history, holdout)` picks a candidate by
holdout error without touching the last `holdout` rolling origins.

**Load → capacity factor is an assumption.** The *registered* gas fleet is
2,681.3 MW against a ~7,500 MW zone load; most Far West load is served by
behind-the-meter generation and imports EIA-860 cannot see, and there is no
daily series of actual Far West gas burn to fit against. So
`CAPACITY_FACTOR_AT_REFERENCE_LOAD = 0.475` anchors the fleet at the fitting
history's own mean load and scales linearly from there. Dispatching the merit
order against zone load directly was tried and rejected: either gross or net
of renewables it exceeds 2,681 MW in essentially every hour of 2025 and would
pin the fleet at 100% always.

**Capacity factor → burn is the merit order.** `texas_burn_bcfd` dispatches
the required MW in ascending heat rate and sums each running unit's own MW ×
its own heat rate, part-loading the marginal unit. Heat rates run
**7.00–12.57 MMBtu/MWh**, so the marginal unit is 7.83 at 30% of the fleet and
12.57 at 95%; at 0.475 the units actually running average **7.74, not the
fleet's capacity-weighted 9.556**. The old single-average path overstated
their burn by 19%. The two agree exactly at 100%, where
`Σ(MW_i × rate_i) ≡ total_MW × weighted-average rate`, and
`test_dispatch_at_full_output_equals_the_average_heat_rate_path` pins that
identity. `fleet_max_bcfd()` = **0.5936 Bcf/d** is the clip.

New Mexico (Eddy + Lea) is `new_mexico_monthly_burn`, which only has 2025.
Its monthly values (mean **0.140 Bcf/d**, range 0.109–0.189) are a standing
calendar-month normal, a flat additive term with no scenario spread.

**Scenarios.** `p05`/`p25`/`p75`/`p95` shift predicted load by the chosen
model's own in-sample residual quantiles, in load space before the burn
conversion. `warm`/`cold` shift the temperature input by ±1 pooled sd of the
historical temperature anomaly from its calendar-month normal.
`high_production`/`low_production` scale the production input by ±1 sd of
STEO's own historical month-on-month percent change. **None of these are
calibrated prediction intervals.**

### The scorecard, including where it loses

`backtest.score` is rolling-origin and strictly point-in-time, mirroring
`pricing/net-storage/src/benchmarks.py`'s shape so the two components'
scorecards read the same way. At every origin it refits a plain OLS on
`history.loc[:origin]` only, then compares against **`persistence`** (today's
actual, held flat) and **`seasonal_naive`** (the actual 7 days before the
target, or 12 months at the monthly step).

The two load sources' windows are not comparable and are stated next to every
score.

**Daily, horizons 1–6 pooled:**

| source (window) | candidate | model MAE (MW) | model WAPE | persistence | seasonal_naive | beats persistence? |
|---|---|---:|---:|---:|---:|---|
| archive (2019-01..2026-10, n=16,611) | weekend | 1,305.0 | 23.97% | 2.43% | 2.70% | **no** |
| archive (2019-01..2026-10, n=16,611) | temperature | 1,289.0 | 23.68% | 2.43% | 2.70% | **no** |
| archive (2020-01..2026-10, n=14,421) | production | 235.7 | 4.12% | 2.41% | 2.68% | **no** |
| archive (2020-01..2026-10, n=14,421) | both | 222.7 | 3.89% | 2.41% | 2.68% | **no** |
| api (2025 only, n=1,623) | both | 165.2 | **2.15%** | 2.68% | 2.85% | yes |

**Monthly, horizons 1–6 pooled** (`step="MS"`, seasonal-naive at 12 months,
24 months minimum training):

| candidate | window | n | model WAPE | persistence | seasonal-naive |
|---|---|---:|---:|---:|---:|
| weekend | 2019-01..2026-10 | 405 | 30.04% | 4.61% | 11.78% |
| temperature | 2019-01..2026-10 | 405 | 29.30% | 4.61% | 11.78% |
| production | 2020-01..2026-10 | 333 | 4.40% | 4.16% | 11.59% |
| **both** | 2020-01..2026-10 | 333 | **5.88%** | 4.16% | 11.59% |

**The model columns above move with every STEO release, and these were
re-measured on 2026-11-24.** The `production` and `both` candidates regress on
`fetch.steo_series(MARKETED_GAS)` at the CURRENT release, so a new vintage
changes the fit and therefore the score. Reproduced with this file's own
RUNBOOK command: daily `both` is MAE 222.7 / WAPE 3.89% where an earlier
measurement recorded 212.1 / 3.70%, and monthly `both` is 5.88% where an
earlier measurement recorded 3.90%. **The baselines reproduce bit-exactly in
both cases** -- persistence 2.41% and seasonal-naive 2.68% daily, 4.16% and
11.59% monthly -- which is what identifies the model column as the thing that
drifted, not the harness.

That correction matters for one reading in particular: at 3.90% the monthly
table had `both` BEATING persistence's 4.16%, which contradicted this file's
own prose below. At the re-measured 5.88% it loses by 41%, and the prose is
right. If a number from this table is quoted anywhere, re-run the RUNBOOK
command first.

**Read the monthly table with its correction.** An earlier version showed
`both` beating persistence from horizon 3 on. That was wrong: the backtest was
predicting each target from that date's **realized** `cdd`, `hdd` and
production — observed weather and a figure published months later. Training
was point-in-time; prediction was not, and the baselines got no equivalent
help. A test that hands the model a feature identical to the target scored
**1.6e-16 WAPE**, which is how the leak was found. With the prediction built
from what the origin actually knew, **no candidate beats persistence at any
horizon**, daily or monthly. `both` is still the best of the four and still
beats seasonal-naive everywhere by a wide margin, and the gap to persistence
narrows with horizon (2.1× at h1, 1.25× at h6) — but it does not close.

`weekend` and `temperature` collapse to ~30% monthly because neither carries a
trend term and Far West load grew 122% over the window; a single annual
Fourier harmonic repeats every year against a target that does not.
`production` works partly because it is also a trend proxy. That is worth
knowing before reading it as an economic relationship.

**Selection vs. holdout**, `select_model(history_for(source), holdout=60)`:
on the archive source selection and holdout agree (`both` wins both). On the
api source they do not — `temperature` has the lowest selection MAE (150.4 MW
vs. `both`'s 154.5) and the worse holdout MAE (234.9 vs. 205.6). Both numbers
are reported because that gap is a property of the data, not a leak:
`select_model` only ever uses the selection column to choose, pinned by
`test_selection_uses_a_holdout_never_seen_during_selection`.

### The level is one scalar, which is why `validated` is false

An observed burn series does exist, from the same EIA-923 machinery that
produces New Mexico's, for exactly the fleet `texas_merit_order()` describes.
2025, measured:

| | Bcf/d |
|---|---:|
| TX Far West (22 counties), `texas_monthly_burn(2025)` | 0.269 |
| NM Permian (Eddy + Lea) | 0.140 |
| **Permian total** | **0.409** |
| NM share | **34.3%** |

`observed_capacity_factor(2025)` = **0.4533**, against the 0.475 placeholder.
Close — and the 34.3% NM share agrees with the figure measured by a completely
independent route, which is the cross-check the design asked for.

`observed_burn_scale` is the correction that follows: **one scalar, fitted on
2025's EIA-923 burn and nothing else**, which multiplies the capacity factor
in every period and every scenario. Measured on the archive history it is
**0.815** (the shipped run's `runs/forecast/summary.json` carries 0.858,
re-measured at that run's own reference load). Either way the raw merit-order
conversion is high by a fifth or more, and **no period of this forecast has
had its level tested out of sample.** The band is in sample too: p05…p95 are
quantiles of the load regression's own residuals.

Two further problems the calibration makes visible:

1. **The seasonal shape is wrong.** The conversion is nearly flat
   (0.320–0.372 Bcf/d over 2025) while observed burn swings 0.163–0.351. It
   misses the spring trough entirely. Dispatch order cannot fix this; the
   shape comes from the load regression and the linear capacity-factor
   assumption.
2. **Far West load grew 122% since 2019 and the gas fleet did not** — the new
   load is served by the wind, solar and storage build-out. Any conversion
   that scales capacity factor proportionally with zone load will
   systematically over-forecast gas demand, which for a Waha basis trade
   overstates local demand and biases the basis forecast in one direction.

`CAPACITY_FACTOR_AT_REFERENCE_LOAD` is deliberately left at 0.475. How to
recalibrate the level is a modelling choice reserved for a human, against the
target that does exist.

### Open product decisions

Implemented, measured, and left for a human to choose — none of it hardcoded
as "the" answer:

- **Which load source** drives a live forecast. `forecast()` defaults to
  `source="archive"` for operational robustness, not because the measurement
  shows it more accurate. It measurably is not, on this backtest's terms.
- **Which point in the 45–50% capacity-factor range**, and whether a linear
  load→burn scaling is right at all.
- **Which candidate to ship.** `both` is the best performer; what is no
  longer supported is the claim that it beats a free baseline.
- **The exact "calendar effects only" feature set** for the `weekend`
  baseline. Day-of-week dummies, holiday flags or a richer seasonal basis are
  all defensible and untried.
- **No short-range weather or production forecast feed.** Future `cdd`/`hdd`
  use a calendar-month climatological normal and future production uses
  STEO's forward curve; a real forecast API for either would change the day
  periods' accuracy, untested here.
- **`holdout=60` and horizons 1–6** are this report's defaults, not validated
  as optimal in themselves.

## Dependencies

Everything from the root `requirements.txt`; there is no component-level
requirements file any more. What this component imports: `pandas`, `numpy`,
`openpyxl` (the EIA-860/923 workbooks, through `pandas.read_excel`),
`matplotlib` (for `publish.py`), and **`requests`** — this is the only
component in `pricing/` that uses it, in `native_load.py`, `weather.py` and
`ercot_client.py`; everything else in the repo fetches with stdlib `urllib`.
`pytest` for the suite. No solver, no `scipy`, and no `lxml`: the Native Load
listing page is parsed with `re`.

**No credentials for anything on the run path** — `ercot_client.py` is the
only thing here that wants them and nothing above calls its live fetch.
