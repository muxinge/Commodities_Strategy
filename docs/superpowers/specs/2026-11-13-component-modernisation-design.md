# Design — modernising the four pricing components

Date: 2026-11-13 · Status: awaiting approval

Everything marked **[my call]** is a decision I made, not one Muxin stated.
Overrule any of them.

## Intent

The four existing components (supply, res&comm+industrial, power, net-storage)
were each built by a different person, on a different horizon, for a different
geography, with a different output shape, and with wildly different amounts of
validation. They cannot currently be summed into a balance, and one of them is
a Jupyter notebook.

This work makes them comparable and automatable. The ultimate goal is a project
that runs unattended on AWS or SMU's M3 cluster, pulls its own data, and emits
forecasts a human reads before deciding to trade.

## Goals

1. **One output contract.** Core columns identical across components; extra
   component-specific columns allowed.
2. **One horizon.** Balance-of-month (today → month end) plus six full forward
   months, values always in **Bcf/d**.
3. **One geography.** The Permian: 22 ERCOT Far West counties plus NM Eddy and
   Lea.
4. **One backtest window**, as long as the data supports — target 2019-01
   onward; one to two years is the stated acceptable floor.
5. **Distributions, not points.** Nine named scenarios per component.
6. **No notebook in the run path.** Every component runnable as one command.
7. **Power gets New Mexico, both regressor families, and a backtest.**

## Non-goals

- The pricing LP / shadow-price optimisation. Separate work.
- `net_exports/`. Another member owns it.
- Pipeline orchestration, scheduling, AWS/HPC deployment. Later.
- Replacing anyone's modelling approach wholesale.

## Anti-goals

Things that would make this a failure even if it technically worked:

- **Growing the file count.** Muxin has said three times he wants the model
  small. A change that adds folders or scripts without deleting more than it
  adds is the wrong change.
- **Breaking Mike's working demand model** or net-storage's 83 passing tests.
- **Producing confident numbers from invented inputs** — any assumed parameter
  must be visible in the output, not buried in a config.

## Constraints

| Constraint | Consequence |
|---|---|
| Bloomberg needs a live Terminal; no API from AWS/HPC | The forward curve arrives via a manual drop. Runs fail loudly when it is stale. |
| No producer-level production data | Supply response below zero is an assumed aggregate parameter, not a fitted one. |
| Monthly STEO shows **no** supply cut through Feb–May 2026 (production flat at 28.8–28.9 Bcf/d while Waha hit −5.90) | We cannot observe the chicken game in monthly data. Thresholds are assumptions with a sensitivity band. |
| STEO publishes no forecast interval | Production scenarios derived from STEO's own archived-vintage revision error. |
| NM is outside ERCOT | NM power burn is monthly (EIA-923) while TX is hourly. The daily section's power term varies for Texas only. |
| ERCOT data committed for 2025 only | Power is currently the binding constraint on everyone's backtest window. |
| **Data is fetched at run time, not stored** | Committed input data is removed. Persist only what cannot be re-fetched or is prohibitively slow, and only into a git-ignored cache. |

## Approaches considered

**A — Thin conformance layer.** Leave every component's internals alone; add an
adapter that reshapes existing output into the standard contract.
*Fast and low-risk, but it papers over the real problem: the components would
still forecast different horizons for different areas. Comparable shape,
incomparable numbers.*

**B — Modify each component in place** so it natively emits the contract, on the
common horizon, for the common geography. **← chosen**
*More work than A, but unification is the entire point of the exercise. Keeps
components self-contained and independently runnable, which Muxin has
asked for.*

**C — Rewrite all four into one forecasting package.**
*Smallest file count, and tempting given the "keep it small" goal. Rejected: it
throws away Mike's working model and net-storage's 83 tests, and converts a
contained change into a rewrite with no validation to fall back on.*

## The output contract

Every component writes one long-format CSV. Core columns, identical everywhere:

| Column | Meaning |
|---|---|
| `component` | Supply, Residential, Commercial, Industrial, FieldUse, PowerBurn, NetStorage |
| `period` | `2026-11` for a month, `2026-11-14` for a day |
| `period_type` | `bom` \| `month` \| `day` |
| `scenario` | one of the nine below |
| `value` | always **Bcf/d** |
| `node` | `permian` (reserved for later sub-nodes) |
| `issued_at` | run timestamp |
| `source_vintage` | newest input observation date, per source |
| `method` | short identifier of the model that produced it |

Components may add their own columns after these. A shared validator rejects
any file that does not conform — this is what makes "fail loudly" real.

**Sign convention:** `NetStorage` positive = injection (demand). Everything
else positive = volume of that thing.

### The nine scenarios **[my call]**

`base`, `p05`, `p25`, `p75`, `p95`, `warm`, `cold`, `high_production`,
`low_production`.

Each component maps its native uncertainty onto this grid. Where a component
has no meaningful view (e.g. weather scenarios for storage), it repeats `base`
and says so in `method` rather than inventing spread.

## Per-component changes

### Supply

- Add `fetch.py` + `forecast.py` producing the contract. **Keep the notebook**
  as research record; it is no longer in the run path.
- Extend STEO history to 2019 to widen everyone's backtest window.
- **Production scenarios from STEO's archived vintages**: measure the
  distribution of STEO's own revision error by horizon, apply it as the
  `p05…p95` band. This is the only empirically grounded uncertainty available.
- Reconcile the two env var names (`EIA_KEY` vs `EIA_API_KEY`) to one.
- Flag clearly where STEO history ends and STEO *forecast* begins — currently
  invisible in the file, and it silently contaminated the regressor test.

### Res&comm+industrial

- **Keep the existing regressors.** Measured evidence: de-seasonalised
  correlation of monthly change is HDD +0.69 vs production −0.17 for
  Residential, +0.66 vs −0.13 for Commercial. Switching to production would
  make these worse.
- **Industrial**: neither HDD (+0.21) nor production (−0.06) explains it; ΔR²
  for both is inside noise at n=36. Re-test on the longer STEO history. If it
  is still nothing, say so in the README rather than keeping a regressor that
  does not work. **[my call]**
- **Field Use** stays mechanically tied to production — it already is, by
  construction, and it is 80% of this component.
- Add both regressor families as *candidates* in the existing forward
  selection and let the backtest choose, per Muxin's "both is best".
- Emit the contract; map `warm`/`cold` (already native) plus conformal band to
  quantiles.
- Already automated and tested (6 tests). Requirements now pinned.

### Power

Largest change, and it is the binding constraint on everything else.

- **Extend the footprint** from 4 counties (Ector, Ward, Howard, Scurry) to the
  full 22 ERCOT Far West counties, and fix the existing mismatch where
  zone-wide load is dispatched against a 4-county fleet.
- **Add New Mexico** (Eddy + Lea) from EIA-923 monthly plant data — 0.14 Bcf/d,
  34% of Permian power burn, structurally invisible to ERCOT.
- **Re-fetch ERCOT load/wind/solar for 2019–2026.** Existing script, re-pointed.
  This single change unblocks the common backtest window.
- **Regressors: both temperature and production.** Note for the builder: on the
  deleted dev_component's saved metrics, production alone beat
  production+temperature on the *test* set (409 vs 456 MW) while the combined
  model won on *selection* (265 vs 301 MW) — a sign of selection overfitting.
  Include both, let a holdout decide, and report both.
- **Build a backtest**: rolling-origin, scored against persistence. Expect this
  to be uncomfortable — the deleted model lost to persistence on Far West
  (5.96% vs 2.92% WAPE) and its README omitted that row while its JSON
  contained it.
- Emit the contract.
- Rotate the hardcoded ERCOT credentials and move them to env vars. Deferred
  by decision, but it should happen before anything runs on shared infra.

### Net-storage

Closest to done already (83 tests, automated, backtested).

- Emit the contract; it already produces named quantiles.
- Extend the backtest once the correct Bloomberg strip arrives.
- **Supply-cut / flaring interaction is out of scope here** — it belongs to the
  LP. Recorded below so it is not lost.

## Data handling policy

Decided 2026-11-13. Applies to every component.

1. **Fetch at run time.** No input data committed to the repository.
2. **Cache only when you have to**, and only into a git-ignored directory:
   when the source is slow or rate-limited (the 92 RRC G-3 PDFs), or when the
   content is immutable history that will never change.
3. **Manual drop for Bloomberg only**, because no API reaches it from a server.
   A stale drop fails the run rather than being used.
4. Every emitted row carries `source_vintage`, so the age of each input is
   visible in the output rather than inferred.

Existing committed data (`pricing/demand/power/data/*.csv`,
`pricing/supply/data/processed/*`, the `model/data/` caches) is deleted once
its runtime fetch exists and is tested — not before.

## Supply response below zero — recorded, NOT BUILT

**Decided 2026-11-13: not modelled.** The LP's only free variable is the
allocation of gas across export routes. Supply enters fixed.



Muxin's framing: Waha goes negative, the first producer who cannot bear it
cuts, price recovers, everyone returns. A game of chicken.

The LP-compatible representation would be a step supply curve below zero:
anonymous tranches, each with a shut-in threshold. Producer-level modelling is
ruled out by data availability, and the aggregate version cannot be calibrated
either.

**Why it cannot be calibrated.** Monthly STEO shows production flat at
28.8–28.9 Bcf/d through Feb–May 2026 while Waha printed −1.67, −3.81, −5.90,
−3.30. Either cuts are sub-monthly or STEO smooths them away. Any thresholds
would be assumptions. Finding daily or well-level production data is the
prerequisite, and it is a research task, not an implementation one.

## Backtest

- **Window**: 2019-01 → 2026-08 once ERCOT is re-fetched and STEO extended.
  Falls back to 2023-01 if STEO history proves hard to get, and 2025 only if
  ERCOT cannot be extended.
- **Method**: rolling-origin, strictly point-in-time, horizons 1–6, holdout of
  the most recent origins never used for any tuning choice.
- **Baselines**: every component scored against persistence and seasonal-naive,
  because a component that cannot beat those does not belong in the balance.
- **Cross-component check**: EIA `n3045` (deliveries to electric power) is the
  independent series nothing currently uses — it is the natural check on the
  power component, which is otherwise bottom-up and unverifiable.

## Data to pull

**Manual (Bloomberg, needs the Terminal):** the Tier-1 strip already specified
in `pricing/net-storage/PULL.md` — delivery months Jan 2025 – Nov 2026, Henry
Hub and Waha basis, 46 series — plus `NGTXOASI GNXF Index` with full available
history for price scoring.

**Automatable (no action needed from Muxin):** ERCOT load/wind/solar 2019–2026;
EIA STEO back to 2019 plus its archived vintages; EIA-923 per year for NM
plants; EIA `n3045` for the power cross-check.

## Left to the builder

- Exact module layout inside each component, provided each exposes one
  `forecast()` entry point and one CLI.
- Where the shared validator lives physically — it is the only genuinely
  cross-component artifact in this work.
- How far to refactor Mike's package while adding regressors, subject to not
  changing existing numerical behaviour without a test proving the change.
