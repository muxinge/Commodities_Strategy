# Rolling Intrinsic — Calibration and Scoring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Score the rolling-intrinsic forecast — the model that actually ships — against realized Permian storage, by fixing the one thing that blocks it: curve calibration on a staggered panel.

**Architecture:** `rolling.py` already implements the webinar's mechanic faithfully — per simulated path, step forward, re-solve the LP on the remaining strip with the updated inventory, keep the first month's decision. `simulate.py`'s `simulate_paths` already re-centres each step on the observed curve to preserve the martingale property. The single blocker is `fit_factors`, which builds its correlation matrix from a *joint window across specific calendar delivery months* — a window that does not exist and never will, because contracts quote at staggered times. The fix is to calibrate in **promptness space** (time to maturity), as the reference webinar does, where every trading day is a complete observation.

**Tech Stack:** Python 3.12 in `pricing/net-storage/.venv`; pandas, numpy, amplpy + HiGHS.

**Spec:** The MathWorks webinar at https://www.youtube.com/watch?v=Uu2JHzgeDUU, whose model Muxin has said re-making is sufficient. Transcript facts quoted verbatim in the task briefs. Secondary: `pricing/net-storage/README.md`.

## Global Constraints

- **Promptness, not calendar month.** The webinar is explicit: *"this is again looking at it by maturity … or time to maturity … there's a lot of structure in that correlation Matrix as well … typically the front month contract is a little bit less correlated than some of the later contracts."* Calibrate vol and correlation by time to maturity; map back to calendar months only when simulating.
- **The deliverable is the schedule, not the value.** The webinar values storage in dollars; this component outputs `s_net` in **Bcf per month, positive = injection**, per a standing project decision. Keep the rolling mechanic, take the primal.
- **The webinar's invariant is a testable gate:** rolling intrinsic *"always produces values that are greater than or equal to the intrinsic value."* Any path whose value falls below the intrinsic is a bug.
- **Strictly point-in-time.** Calibration at an origin may use only quotes dated `<= origin`. The storage backtest's existing guarantees (`quote_date`, `report_published_at`, `anchor_observed_on` all `<= origin`) must continue to hold on every row.
- **No implied vols.** The webinar prefers them — *"the implied volatilities contain structure"* historical vol lacks — but Waha options are unentitled and Henry Hub implieds were not pulled. Historical vol in promptness space is what we have; say so where it matters.
- Bloomberg data is licensed, git-ignored, at repo-root `data/`. Never commit it; never paste a data row into a report.
- **152 tests pass today. That number may rise, never fall.**

## What is already measured, and bounds this work

| Fact | Value |
|---|---|
| Deterministic intrinsic, change MAE, TX+NM | **5.448 Bcf** over 18 origins / 102 pairs |
| Same, baselines on the same origins | zero **3.140**, persistence **4.989**, seasonal **2.896** |
| Scoreable origins | 18, spanning 2024-12 → 2026-05 |
| Direction agreement, deterministic | 78% at h1, 63% across horizons |
| Magnitude | mean \|LP\| **6.13** Bcf vs mean \|actual\| **3.14** Bcf |
| LP pinned near a rate-cap corner | **69%** of rows (actual: 19%) |
| `fit_factors` origins that can calibrate today | **0 of 18**, and 0 on the full panel |

The deterministic solve loses to zero-change and the seasonal median at every horizon. Its failure is magnitude, not direction. **That is the specific reason this plan is worth running:** averaging many corner solutions across simulated paths produces interior values, which is precisely the defect measured. Rolling intrinsic may fix it. It may not. The point is to find out with the same rigour.

## Review Focus

1. **Promptness alignment off by one.** If prompt-month returns are paired with prompt+1 volatility, every simulated path is wrong in a way no test on shapes would catch. Pin the mapping with a hand-computed case.
2. **Look-ahead through calibration.** The current backtest's guarantees cover the curve and the inventory. Calibration is a *third* channel: fitting vol or correlation on the full panel at every origin leaks the future into the paths. This is the same class of defect that invalidated the power backtest and the first draft of this one.
3. **A martingale broken by the promptness remap.** `simulate_paths` re-centres on the observed curve; if the remap reintroduces drift, simulated prices are biased and every schedule tilts.
4. **Rolling value below intrinsic.** The webinar's invariant. A path that scores worse than the single up-front solve means the rebalance logic is losing money it already had.
5. **A degenerate distribution.** If all 300 paths produce the same corner, the scenario band collapses to a point and the exercise has bought nothing — this already happens in the near months on the live path. Measure it rather than assume it improved.

---

### Task 1: Calibrate in promptness space

**Files:**
- Modify: `pricing/net-storage/src/simulate.py` (`_waha_panel`, `fit_factors`)
- Test: `pricing/net-storage/tests/test_simulate.py`

**Interfaces:**
- Produces: `promptness_panel(tidy) -> pd.DataFrame` — rows are trading days, columns are `1..N` months-to-delivery, values Waha outright. `fit_factors(tidy, n_factors=3, drop_stale=True)` keeps its signature and return shape but calibrates on that panel, so it no longer raises on a staggered panel.
- `Factors.months` currently carries a calendar `PeriodIndex` from `_waha_panel`. It becomes an integer promptness index `1..N`. `Factors.components` is `(n_factors, N)` in promptness order, with volatility already folded in — `fit_factors` eigen-decomposes `correlation * outer(vol, vol)` and scales by `sqrt(eigenvalue)`, so the loadings carry the vol scale and `simulate_paths` must not re-apply it.

- [ ] **Step 1: Write the failing tests**

```python
def test_fit_factors_works_on_a_staggered_panel():
    """Six specific delivery months never all quote on one day; a prompt
    month, a prompt+1 and so on always do."""
    factors = fit_factors(STAGGERED_TIDY, n_factors=3)
    assert factors.observations > 100

def test_promptness_one_is_the_nearest_delivery_month_not_the_first_column():
    panel = promptness_panel(TIDY)
    day = panel.loc[pd.Timestamp("2025-06-16")]
    assert day.name  # prompt for that date is 2025-07, not 2025-01

def test_volatility_rises_into_expiry():
    # the webinar's term structure: nearer contracts move more
    factors = fit_factors(TIDY, n_factors=3)
    assert factors.volatility[0] > factors.volatility[-1]
```

- [ ] **Step 2: Run to verify they fail**

Expected: the first with `ValueError: only 0 joint observations; cannot fit`.

- [ ] **Step 3: Implement `promptness_panel` and re-point `fit_factors` at it**

For each trading day, rank the quoted delivery months by distance from that day and label them `1..N`. Correlation comes from the promptness panel's complete rows. Keep the existing per-contract volatility treatment that uses non-stale moves — the reason for it (basis prints repeat 9.5% of days) has not changed.

- [ ] **Step 4: Run to verify they pass, then the whole suite**
- [ ] **Step 5: Report the calibration on the real panel**

Observations, variance explained per factor, and the volatility term structure by promptness. State plainly whether volatility rises into expiry as the webinar's does.

- [ ] **Step 6: Commit**

---

### Task 2: Map promptness factors back onto a calendar strip

**Files:**
- Modify: `pricing/net-storage/src/simulate.py` (`simulate_paths`)
- Test: `pricing/net-storage/tests/test_simulate.py`

**Interfaces:**
- Produces: `simulate_paths(curve, factors, months, paths, seed)` unchanged in signature, now consuming promptness-space factors and applying each delivery month the volatility and loadings for *its own* distance from the as-of date.

- [ ] **Step 1: Write the failing tests**

```python
def test_each_delivery_month_gets_its_own_promptness_volatility():
    """A strip's first month must not be simulated with the sixth's vol."""
    drawn = simulate_paths(CURVE, FACTORS, months=6, paths=500, seed=0)
    sd = drawn[:, 0, :].std(axis=0)
    assert sd[0] > sd[-1]

def test_the_martingale_property_survives_the_remap():
    drawn = simulate_paths(CURVE, FACTORS, months=6, paths=2000, seed=0)
    assert np.allclose(drawn[:, 0, :].mean(axis=0), CURVE.to_numpy(), atol=0.05)

def test_promptness_shifts_as_the_path_steps_forward():
    """At step 1 the old second month is the new prompt."""
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement the remap**

Today `simulate_paths` computes `shocks @ factors.components` with `components` fixed across steps, so a delivery month keeps the same loadings however near it gets — and the whole thing only runs when the panel's width happens to equal the strip's. Both change. At rebalance step `s`, column `j` of the strip has promptness `j - s + 1`; apply the loadings for that promptness, sliced from the `1..N` matrix. Raise a named error when the strip is wider than `N` rather than letting NumPy broadcast decide.
- [ ] **Step 4: Run to verify they pass, then the whole suite**
- [ ] **Step 5: Commit**

---

### Task 3: The theory gate — rolling intrinsic never below intrinsic

**Files:**
- Test: `pricing/net-storage/tests/test_rolling.py`
- Modify: `pricing/net-storage/src/rolling.py` only if the gate fails

**Interfaces:**
- Produces: `path_values(scenarios, curve, asset) -> pd.Series` — the revenue each path realises, for comparison against the single up-front solve.

- [ ] **Step 1: Write the failing test**

```python
def test_no_path_values_below_the_intrinsic():
    """The webinar's invariant: rolling intrinsic "always produces values
    that are greater than or equal to the intrinsic value", because every
    rebalance is optional. A path below intrinsic means the rebalance is
    giving back value it had already locked in."""
    intrinsic = _value(solve_schedule(CURVE, ASSET), CURVE, ASSET)
    values = path_values(*rolling_intrinsic(CURVE, ASSET, FACTORS, None, paths=200))
    assert values.min() >= intrinsic - 1e-6, f"worst path {values.min()} < {intrinsic}"
```

- [ ] **Step 2: Run it. If it fails, that is a finding about `rolling.py`, not the test**

Do not loosen the tolerance to make it pass. If paths fall below intrinsic, find why — the likely causes are the salvage term being recomputed on a shrinking strip, or the terminal condition being applied to the wrong horizon. Both are called out in `rolling.py`'s own comments as things it already guards; verify the guards work.

- [ ] **Step 3: Report the distribution**

Min, median, max path value against the intrinsic, and the uplift the webinar expects.

- [ ] **Step 4: Run the whole suite, then commit**

---

### Task 4: Score the rolling intrinsic point-in-time

**Files:**
- Modify: `pricing/net-storage/src/backtest.py`
- Test: `pricing/net-storage/tests/test_backtest.py`

**Interfaces:**
- Produces: `score(history, tidy, ..., method="deterministic"|"rolling", paths=200, seed=0)`. With `method="rolling"`, `model_bcf` is the **p50 across paths** of `s_net` for the target month — the same statistic `forecast.py` ships as `base` via `scenario_table`. Adds `model_p05_bcf` and `model_p95_bcf` columns.

- [ ] **Step 1: Write the failing tests**

```python
def test_rolling_calibration_uses_no_quote_after_the_origin():
    """Calibration is a THIRD leak channel, after the curve and the
    inventory. Fitting factors on the full panel at every origin would
    leak the future into the paths while every existing guarantee still
    held."""
    s = score(HISTORY, TIDY, method="rolling", paths=20)
    assert (s.factor_fit_through <= s.origin).all()

def test_the_shipped_statistic_is_the_median_not_the_mean():
    """forecast.py ships scenario_table's p50 as `base`; the backtest must
    score that same statistic or it scores a model nobody runs."""

def test_deterministic_and_rolling_agree_when_volatility_is_zero():
    """With no curve movement there is nothing to rebalance into, so the
    rolling result must collapse onto the single solve."""
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement the `method` switch**

Fit factors per origin on `tidy[tidy.as_of <= cutoff]` — never the full panel. Carry `factor_fit_through` as a column so the look-ahead test can assert on it, matching how `quote_date` and `report_published_at` already work. Skip and count an origin whose calibration raises.

- [ ] **Step 4: Run to verify they pass, then the whole suite**
- [ ] **Step 5: Commit**

---

### Task 5: The verdict, and what it means for the component

**Files:**
- Modify: `pricing/net-storage/README.md`, `pricing/net-storage/src/forecast.py` (`summary.json`)

- [ ] **Step 1: Score both methods on the same origins and publish side by side**

Change MAE and 6-month level RMSE, per horizon, model and all three baselines, both footprints. The deterministic column is already measured — 5.448 / 3.140 / 4.989 / 2.896 on TX+NM — so the table is a like-for-like comparison of the two methods against identical baselines.

- [ ] **Step 2: Report how much the distribution actually spreads**

Fraction of target months where `p05 == p50 == p95`, and the mean `p95 - p05` in Bcf. If the band is still degenerate, the Monte Carlo has bought nothing and that is the finding.

- [ ] **Step 3: Report whether the magnitude defect is fixed**

Mean `|model|` against mean `|actual|`, and the share of rows pinned near a rate-cap corner, for both methods. The deterministic solve sits at 6.13 vs 3.14 and 69% pinned. This is the mechanism the plan is betting on; measure it directly rather than inferring it from the MAE.

- [ ] **Step 4: Write the verdict, including if it still loses**

Publish the losing row. If rolling intrinsic still loses to the seasonal median, say so plainly and record the hybrid regression as the V2 decision — the deterministic schedule is already 63-78% directionally right, which is what makes a feature-based approach plausible. Do not implement it.

- [ ] **Step 5: `validated` flips only on winning**

Not on having been measured, and not on beating only persistence.

- [ ] **Step 6: Commit**

---

## Self-review notes

- **Spec coverage:** the webinar's three methods are intrinsic (shipped and now scored), basket-of-spread-options (not built — needs implied vols we do not have) and rolling intrinsic (Tasks 1-4). Its calibration section is Task 1, its simulation section Task 2, its stated monotonicity invariant Task 3, its distribution output Task 5 Step 2.
- **Not covered, deliberately:** spot optimisation, which the webinar itself skips; the basket-of-spread-options method, which needs option implieds that are unentitled; and dollar valuation, since this component outputs a schedule by standing decision.
- **The honest risk:** 18 origins over one and a half storage cycles will not settle this question with authority whichever way it falls. The plan's value is that it scores the model that ships rather than a cousin of it, with the leak channels closed. Task 5 states the sample size next to every number.
