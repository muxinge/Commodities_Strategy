# Waha Price Model (layer 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Convert the balance's monthly utilisation into a fan of Waha price paths across the nine contract scenarios — the end of the pricing model.

**Architecture:** Three stages, because that is where the information is. Utilisation sets the *frequency* of congestion `q(u, summer)`; an overdispersed draw turns that frequency into a month's realised binding **share** `s`; and `s` maps to the basis. Waha price = Henry Hub forward + modelled basis. Henry Hub is never modelled — it is taken from the market, so no HH forecast error enters.

**Tech Stack:** Python, numpy, pandas, matplotlib. No solver. No AMPL.

**Spec:** This document's **Measured Facts** and **Design Decisions** sections. There is no separate spec file; the decisions were settled in the 2026-11-21 design session and every number below was measured in it. Secondary reading: `pricing/net_exports/README.md` (where utilisation comes from) and `pricing/README.md` (the shared contract).

---

## Global Constraints

- **Layer 2 ends the pricing model.** It ships price forecasts and nothing else. CVaR, position sizing, tail metrics and hedge ratios belong to the risk model and must not appear here.
- **Henry Hub is never forecast.** It is read from the forward curve. Measured on 346 months of EIA spot, a YoY rule has MAE **$1.516** against **$0.490** for a one-month lag — YoY is the worst of four naive rules and would inject 25% of the basis range as noise. No HH model, no YoY, no persistence rule.
- **Component directory is self-contained:** `pricing/waha_price/` with its own `.venv`, `requirements.txt` (including `pytest`), `src/`, `tests/`, `README.md`. One pushable folder.
- **`MMBTU_PER_MCF = 1.037`**, `OIL_NETBACK_USD_BBL = 60.0` (a stated assumption, not a measurement), `SUMMER_MONTHS = (7, 8, 9, 10)`.
- **At most 7 fitted parameters on 25 monthly observations**, and `summary.json` must list every one. Anything beyond that is overfitting and must be rejected in review.
- **`validated: false` until the coverage gate in Task 6 passes.** The gate is coverage and sign accuracy, never magnitude MAE.
- Tests run `pytest tests/ -q`; network-touching tests carry a `network` marker and are excluded by default.

## Measured Facts

Every number here was measured on 2026-11-21. Carry them into tests as anchors; do not re-derive them by eye.

**Waha spot** (`pricing/net_exports/reference_capacity_balance/data/waha_oilpriceapi_2024_2026.csv`): 500 daily prints, 2024-10-17 … 2026-10-26, mean +$0.16, max +$14.47, min **−$9.52**, **181 negative**. 25 months with ≥10 prints.
- Daily pools: 319 non-binding (mean **+$1.63**, min +$0.03); 181 binding (mean **−$2.43**, min −$9.52).

**Congestion frequency.** Weighted logit of negative-day share on utilisation, non-summer months only: **50% of days bind at 78.6% utilisation**, pseudo-R² **0.578** on the logit scale, ~26pp of binding days per 1pp of utilisation at the midpoint. Summer months average **17.4%** negative days (31/178, day-weighted; 20.0% as a month-mean) against **46.6%** (150/322) for the rest — so season must be *inside* `q`. *(Corrected during execution: an earlier draft said 13.4%/64.4%, measured on the 108-row origin-horizon panel — 18 delivery months duplicated across 6 horizons — which is the wrong basis for a claim about this 25-month panel.)*

**Persistence.** Binding-day indicator lag-1 autocorrelation **+0.844**, lag-5 **+0.672**; mean consecutive binding run **10.1 days**, max **90**. Under independent draws at q=0.36 the mean run would be 1.6 days. Monthly binding share has observed sd **0.379** against **0.108** if days were independent — **3.5× overdispersed**.

**Price given share.** `price = +1.984 − 4.935·s` with **R² 0.780** and residual sd **$1.01**; worst residual **−$2.94** at s=1.00 (2026-04, realised −$5.90). Compare: price on utilisation *directly* managed R² 0.218. The share is where the signal is.

**The shut-in floor.** Permian gas is associated, so avoiding a marginal Mcf costs `oil_netback / GOR` in forgone oil revenue. STEO publishes both legs: GOR ranges 3.66 … 4.58 Mcf/bbl, trailing-twelve **4.49**, **rising** from 3.84. Floor: **−$8.60** at $40/bbl, **−$12.89** at $60, **−$17.19** at $80. A slope fitted on the observed range extrapolates to **−$18.01** at 94.5% utilisation, which is below the $60 floor and therefore impossible.
- **Trap:** `eia_permian_steo.csv`'s `crude_mbd` column is in **millions** of barrels per day (values ~7.3), as its own `unit` string says and its name does not. Using thousands gives GOR 4487 and a floor of −$0.01.

**Regimes**, measured on non-summer realised spot: loose <75.8% utilisation (+$1.57, 11% negative days); tight 75.8–81.5% (+$0.65, 43%); binding >81.5% (−$3.15, 92%).

**Utilisation today and forward.** Highest ever observed **off-summer** 82.2%; the panel reaches **86.6%** in summer, so "82.2% is the highest ever observed" is true only of the non-summer months the fit is anchored on. The live forecast runs 86.9% now, and 2026-12 → 2027-12 is **87.1% → 94.5%** if the next capacity lump slips, **75.2% → 79.7%** if it lands (`capacity.KNOWN_UNMODELLED`: +4.0 Bcf/d due 2026-12, +4.7 by 2027-03, all low confidence). **Every forecast is an extrapolation beyond observed utilisation.**

**One unexplained outlier:** 2024-11 printed 44.4% negative days at only 73.4% utilisation, where the fitted `q` says **8.4%**. Not understood; must not be smoothed away. *(Corrected during execution: an earlier draft said 0.5%, which is the summer-flagged value — November is not summer.)*

## Design Decisions

1. **Three stages, not one.** `u → q(u, summer) → s → basis`. Fitting price on utilisation directly gives R² **0.047** (0.172 with a summer term); going through the binding share gives 0.780. *(Corrected during execution: an earlier draft said 0.218. The gap is wider than the plan claimed, so the argument for three stages is stronger.)*
2. **Season enters `q`, not the price map.** Summer runs 17.4% negative days against 46.6% otherwise. Applying a non-summer-fitted `q` to summer months predicted −$2.41 where +$1.97 realised, and drove whole-sample coverage to 16%. This is the single most expensive mistake available here.
3. **The month, not the day, is the unit of variation.** Independent daily draws produced a fan 7× too narrow ($1.30 p05–p95 against an $8.92 realised span) and could never reach −$5.90. The share `s` is drawn from a Beta calibrated to the measured 3.5× overdispersion.
4. **Henry Hub from the forward.** The modelled quantity is the basis; `WahaPrice = HH_forward + basis`. This also makes the trade signal `WahaPrice_model − (HH_fwd + Basis_fwd)` reduce to a pure Waha view, with HH cancelling.
5. **No optimisation, and this is deliberate.** The LP whose dual we want — `max flow s.t. flow ≤ capacity` — has a dual that is 0 when slack and unbounded when binding, because supply is inelastic and there is no demand curve. The correct formulation is a stochastic daily dispatch whose *expected* dual is smooth, and it needs daily available capacity that 76.5% of the basin does not publish. `q` and the Beta draw are an empirical stand-in for that expectation. AMPL stays in `net-storage`; a solver here would add nothing.
6. **The floor is economic, not statistical.** Price history cannot bound a forecast into utilisation never observed; `oil_netback / GOR` can.
7. **Emit on the shared contract** with its own magnitude band. The contract is unit-agnostic, `balance.REQUIRED_COMPONENTS` ignores extra components, and it buys nine-scenario and period validation for free.
8. **The gate is coverage and sign, not magnitude.** We cannot validate a price level: 25 months, an extrapolating regressor, and a settlement reference we do not have. We *can* ask whether realised history falls inside the fan, and whether the direction is right.

## Known Limits To Carry Into The README

- **The settlement reference is wrong and we know it.** Anchors use the arithmetic mean of daily spot prints. `BWAHM … AMRX Index` settles against a monthly index (Inside FERC first-of-month). The realised-minus-forward gap correlates **−0.905** with the share of days below zero — i.e. the apparent forward bias is this mismatch, not mispricing. Every forward comparison inherits it.
- **No demonstrated edge over the forward.** Utilisation's t-statistic against the forward, per horizon on non-overlapping samples with a summer control: +0.56, −0.33, −1.17, −1.99, −1.36, −1.10. None significant; wrong sign at h=1. A pooled t of −2.06 came from treating 108 overlapping origin-horizon pairs as 108 independent observations when there are 18 delivery months.
- **Rising GOR compresses the mechanism.** More gas per barrel spreads oil revenue thinner, so willingness-to-pay per Mcf falls and the floor rises toward zero: curtailment arrives sooner than ever-deeper negative prices.

## Review Focus

1. **Summer months at high utilisation.** The exact bug that gave 16% coverage: `q` fitted without season, applied to Jul–Oct. Task 2 tests that 2026-07…10 (85–87% utilisation, summer) predict a *low* binding share, matching the observed 0%.
2. **Independent-day aggregation reappearing** anywhere — a binomial draw, an iid daily loop, a monthly mean of independent samples. Collapses the fan 7×. Task 3 tests that simulated monthly-share sd matches 0.379, not 0.108.
3. **A price below the shut-in floor.** Task 4 tests that no simulated path at any utilisation prints below the floor, including at u=1.00.
4. **Utilisation beyond the observed range.** Every live forecast is an extrapolation (86.9% now against 82.2% ever observed). Task 4 tests that the model is monotone and finite at u = 0.95 and u = 1.00, and Task 7 states the extrapolation in the README.
5. **A horizon-pooled statistic quoted as if independent.** Task 6 tests that the backtest reports per-horizon results on non-overlapping samples and records the effective sample size beside any pooled figure.

---

## File Structure

| file | responsibility |
|---|---|
| `pricing/waha_price/src/floor.py` | GOR from STEO crude+gas; the shut-in floor in $/MMBtu |
| `pricing/waha_price/src/congestion.py` | `q(u, summer)` — the fitted congestion-frequency curve |
| `pricing/waha_price/src/dispersion.py` | the overdispersed month-level share draw |
| `pricing/waha_price/src/price.py` | basis given share; HH forward leg; path simulation |
| `pricing/waha_price/src/publish.py` | contract rows, paths CSV, the Monte Carlo chart, `summary.json` |
| `pricing/waha_price/src/backtest.py` | the coverage and sign-accuracy gate |
| `pricing/contract.py` | add `WahaPrice` and `WahaBasis` magnitude bands |

---

### Task 1: Component scaffold and the shut-in floor

**Files:**
- Create: `pricing/waha_price/requirements.txt`, `pricing/waha_price/conftest.py`, `pricing/waha_price/src/floor.py`
- Test: `pricing/waha_price/tests/test_floor.py`

**Interfaces:**
- Consumes: `pricing/net_exports/reference_capacity_balance/data/eia_permian_steo.csv`
- Produces: `gor(release=None) -> float`; `shut_in_floor(oil_netback=OIL_NETBACK_USD_BBL, gor_value=None) -> float`; constants `MMBTU_PER_MCF = 1.037`, `OIL_NETBACK_USD_BBL = 60.0`

- [ ] **Step 1: Create the venv and `requirements.txt`**

`numpy`, `pandas`, `matplotlib`, `openpyxl`, `pytest`. Create `.venv` and install. `conftest.py` puts `src/` and `pricing/` on `sys.path`, following `pricing/net_exports/conftest.py`.

- [ ] **Step 2: Write the failing tests**

```python
def test_gor_is_measured_in_mcf_per_barrel_not_thousands():
    """crude_mbd holds MILLIONS of bbl/d despite its name -- its own unit
    string says so. Reading it as thousands gives GOR 4487 and a floor of
    -$0.01, which would silently remove the only bound on extrapolation."""
    assert 3.5 < gor() < 5.0

def test_the_floor_matches_the_measured_shut_in_point():
    assert shut_in_floor(oil_netback=60.0) == pytest.approx(-12.89, abs=0.15)

def test_the_floor_scales_with_oil():
    assert shut_in_floor(oil_netback=40.0) == pytest.approx(-8.60, abs=0.15)
    assert shut_in_floor(oil_netback=80.0) == pytest.approx(-17.19, abs=0.20)

def test_the_floor_explains_why_minus_nine_fifty_two_printed_without_shut_in():
    """-$9.52 is the worst print ever. It sits ABOVE the floor, so no
    producer had reason to curtail -- which is the whole mechanism."""
    assert shut_in_floor(oil_netback=60.0) < -9.52

def test_a_rising_gor_raises_the_floor_toward_zero():
    assert shut_in_floor(gor_value=4.49) > shut_in_floor(gor_value=3.84)
```

- [ ] **Step 3: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_floor.py -q`
Expected: FAIL — `ImportError` or `AttributeError` on `gor`

- [ ] **Step 4: Implement `gor` and `shut_in_floor` in `src/floor.py`**

`gor` pivots the STEO csv on `series`, divides `marketed_gas_bcfd` by `crude_mbd` (both scale to 1e6, so the factors cancel) and returns the trailing-12-month mean. `shut_in_floor` returns `-(oil_netback / gor) / MMBTU_PER_MCF`. Both carry a docstring stating the units trap.

- [ ] **Step 5: Run to verify they pass, then commit**

```bash
git add pricing/waha_price
git commit -m "feat: the shut-in floor, measured from the gas-oil ratio"
```

---

### Task 2: `q(u, summer)` — the congestion frequency curve

**Files:**
- Create: `pricing/waha_price/src/congestion.py`
- Test: `pricing/waha_price/tests/test_congestion.py`

**Interfaces:**
- Consumes: the Waha spot csv; `pricing/net_exports/src/capacity.py` and `pricing/supply/fetch.py` for utilisation
- Produces: `monthly_panel() -> pd.DataFrame` with columns `month, util, share, price, days, summer`; `fit(panel) -> QFit` where `QFit` is a dataclass carrying `intercept, slope, summer_coef, pseudo_r2, half_bind_util, n`; `QFit.q(util, summer) -> float`

- [ ] **Step 1: Write the failing tests**

```python
def test_half_the_days_bind_near_the_measured_threshold():
    """Measured on non-summer months: 50% at 78.6% utilisation."""
    assert fit(monthly_panel()).half_bind_util == pytest.approx(0.786, abs=0.02)

def test_summer_is_inside_q_and_lowers_the_binding_share():
    """Summer averages 17.4% negative days against 46.6% otherwise. A q
    without this term predicted -$2.41 where +$1.97 realised."""
    f = fit(monthly_panel())
    assert f.summer_coef < 0
    assert f.q(0.86, summer=True) < 0.5 < f.q(0.86, summer=False)

def test_the_summer_2026_months_are_not_predicted_to_bind():
    """2026-07..10 ran 85-87% utilisation with ZERO negative days. This is
    the regression guard for the error that drove coverage to 16%."""
    f = fit(monthly_panel())
    for u in (0.848, 0.863, 0.866, 0.858):
        assert f.q(u, summer=True) < 0.35

def test_q_is_monotone_increasing_in_utilisation():
    f = fit(monthly_panel())
    qs = [f.q(u, summer=False) for u in (0.70, 0.75, 0.80, 0.85, 0.90)]
    assert qs == sorted(qs)

def test_q_is_bounded_in_the_unit_interval_beyond_the_observed_range():
    f = fit(monthly_panel())
    for u in (0.95, 1.00, 1.20):
        assert 0.0 <= f.q(u, summer=False) <= 1.0

def test_the_panel_carries_the_measured_daily_counts():
    p = monthly_panel()
    assert len(p) == 25
    assert p.days.sum() == 500
    assert int((p.share * p.days).round().sum()) == pytest.approx(181, abs=2)
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Implement `monthly_panel` and `fit` in `src/congestion.py`**

`monthly_panel` groups the spot csv by month (keeping months with ≥10 prints), computes `share` as the fraction of prints below zero, and attaches utilisation as `(steo_marketed * DRY_FACTOR - LOCAL_DEMAND_BCF_D) / capacity.monthly(...)`. Pin `LOCAL_DEMAND_BCF_D = 1.8` as a named constant with a comment that it is held flat because the demand components' history is shorter than this panel.

`fit` runs a day-weighted linear regression of `log(share / (1 - share))` on `[1, util, summer]`, clipping the share to `[1e-3, 1 - 1e-3]` first. `half_bind_util` solves `q = 0.5` at `summer=False`.

- [ ] **Step 4: Run to verify they pass, then commit**

---

### Task 3: The overdispersed month-level share draw

> Named `dispersion.py`, not `regime.py`: `regime` in Task 5 means the
> loose/tight/binding label on a PRICE, and two senses of one word in one
> component is a bug waiting to happen.

**Files:**
- Create: `pricing/waha_price/src/dispersion.py`
- Test: `pricing/waha_price/tests/test_dispersion.py`

**Interfaces:**
- Consumes: `QFit` from Task 2
- Produces: `OVERDISPERSION = 3.5`; `beta_params(q, overdispersion=OVERDISPERSION) -> tuple[float, float]`; `draw_shares(q, size, rng, overdispersion=OVERDISPERSION) -> np.ndarray`

- [ ] **Step 1: Write the failing tests**

```python
def test_the_draw_reproduces_the_measured_overdispersion():
    """Observed monthly-share sd is 0.379. Independent days would give
    0.108 -- a 3.5x understatement, and the reason the first fan was 7x too
    narrow and could never reach -$5.90."""
    rng = np.random.default_rng(7)
    s = draw_shares(0.370, size=200_000, rng=rng)
    assert s.std() == pytest.approx(0.379, abs=0.03)

def test_an_independent_day_draw_would_be_rejected_by_that_test():
    """Proves the test above discriminates: a binomial over ~20 days gives
    sd 0.108, nowhere near 0.379."""
    rng = np.random.default_rng(7)
    binom = rng.binomial(20, 0.370, size=200_000) / 20
    assert binom.std() == pytest.approx(0.108, abs=0.01)

def test_the_draw_is_centred_on_q():
    rng = np.random.default_rng(7)
    for q in (0.1, 0.37, 0.9):
        assert draw_shares(q, 100_000, rng).mean() == pytest.approx(q, abs=0.01)

def test_shares_stay_within_the_unit_interval():
    rng = np.random.default_rng(7)
    s = draw_shares(0.5, 50_000, rng)
    assert s.min() >= 0.0 and s.max() <= 1.0

def test_a_degenerate_q_is_handled_without_nan():
    """q saturates at 1.0 above ~82% utilisation, and the live forecast runs
    87-94%, so this is the normal case, not an edge case."""
    rng = np.random.default_rng(7)
    for q in (0.0, 1.0):
        s = draw_shares(q, 1000, rng)
        assert np.isfinite(s).all()
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Implement `beta_params` and `draw_shares` in `src/dispersion.py`**

Beta with mean `q` and variance `overdispersion² × q(1-q)/days_ref`, using `DAYS_REF = 20` (the panel's mean prints per month). Solve for `α, β` from the mean and variance, clamping the implied concentration to stay positive. `q` at exactly 0 or 1 returns a constant array — document that this is the live case, not an edge case, since utilisation is forecast above the saturation point.

- [ ] **Step 4: Run to verify they pass, then commit**

---

### Task 4: Basis given share, the Henry Hub leg, and path simulation

**Files:**
- Create: `pricing/waha_price/src/price.py`
- Test: `pricing/waha_price/tests/test_price.py`

**Interfaces:**
- Consumes: `QFit` (Task 2), `draw_shares` (Task 3), `shut_in_floor` (Task 1)
- Produces: `fit_basis(panel, hh_reference) -> BasisFit` with fields `intercept, slope, r2, residual_sd, residuals`; `simulate(util, summer, hh_forward, qfit, basisfit, paths, rng, days=None) -> np.ndarray` returning `paths` Waha prices in $/MMBtu

- [ ] **Step 1: Write the failing tests**

```python
def test_the_basis_on_share_relationship_matches_the_measurement():
    """price = +1.984 - 4.935*s, R2 0.780, residual sd $1.01 on outright.
    Fitted on basis the slope is the same; only the intercept shifts by HH."""
    f = fit_basis(monthly_panel(), hh_reference=3.00)
    assert f.slope == pytest.approx(-4.935, abs=0.3)
    assert f.r2 == pytest.approx(0.780, abs=0.05)
    assert f.residual_sd == pytest.approx(1.01, abs=0.25)

def test_the_share_beats_utilisation_as_the_regressor():
    """R2 0.780 on the share against 0.218 on utilisation directly. This is
    why the model has three stages instead of one."""
    assert fit_basis(monthly_panel(), hh_reference=3.00).r2 > 0.50

def test_no_simulated_path_prints_below_the_shut_in_floor():
    """The floor is economic, not statistical. A slope fitted on the
    observed range extrapolates to -$18.01 at 94.5% utilisation; the floor
    at a $60 netback is -$12.89, so -$18.01 is impossible."""
    out = simulate(util=1.00, summer=False, hh_forward=3.00, paths=5000, ...)
    assert out.min() >= shut_in_floor() - 1e-9

def test_higher_utilisation_lowers_the_median_price():
    lo = np.median(simulate(util=0.74, ...))
    hi = np.median(simulate(util=0.90, ...))
    assert hi < lo

def test_the_price_moves_one_for_one_with_the_henry_hub_forward():
    """HH is not modelled. A $1 change in the forward must move the price by
    $1, because only the basis is ours."""
    a = np.median(simulate(util=0.80, hh_forward=3.00, ...))
    b = np.median(simulate(util=0.80, hh_forward=4.00, ...))
    assert b - a == pytest.approx(1.00, abs=0.05)

def test_the_fan_is_wide_enough_to_contain_the_realised_span():
    """The realised monthly span is $8.92. The first attempt produced a
    p05-p95 of $1.30 -- 7x too narrow -- by drawing days independently."""
    out = simulate(util=0.80, summer=False, hh_forward=3.00, paths=20000, ...)
    lo, hi = np.percentile(out, [5, 95])
    assert hi - lo > 3.0

def test_the_simulation_is_finite_beyond_the_observed_range():
    for u in (0.95, 1.00):
        assert np.isfinite(simulate(util=u, ...)).all()
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Implement `fit_basis` and `simulate` in `src/price.py`**

`fit_basis` regresses `panel.price - hh_reference` on `panel.share`, keeping the residuals for bootstrapping. `simulate` draws shares from `draw_shares(qfit.q(util, summer), paths, rng)`, maps each to `intercept + slope * share`, adds a residual drawn from `basisfit.residuals` (bootstrap, not Gaussian — the worst residual is −$2.94 and a Gaussian would understate that tail), adds `hh_forward`, and clips at `shut_in_floor()`.

- [ ] **Step 4: Run to verify they pass, then commit**

---

### Task 5: Scenario fan, contract rows, paths file and chart

**Files:**
- Create: `pricing/waha_price/src/publish.py`
- Modify: `pricing/contract.py` (`MAGNITUDE`)
- Test: `pricing/waha_price/tests/test_publish.py`

**Interfaces:**
- Consumes: `simulate` (Task 4); `pricing/contract.py`
- Produces: `scenario_frame(util_by_scenario, hh_forward_by_month, ...) -> pd.DataFrame`; `to_contract(frame, today, source_vintage) -> pd.DataFrame`; `paths_frame(...) -> pd.DataFrame`; `chart(paths, path) -> Path`; `regime(price) -> str` returning one of `"loose" | "tight" | "binding"`

- [ ] **Step 1: Write the failing tests**

```python
def test_both_price_and_basis_have_magnitude_bands():
    """validate SKIPS a component with no band, so a $/MMBtu series in the
    wrong units would assemble silently."""
    assert contract.MAGNITUDE["WahaPrice"] == (-20.0, 20.0)
    assert contract.MAGNITUDE["WahaBasis"] == (-20.0, 5.0)

def test_the_contract_validates_and_carries_both_series():
    out = to_contract(frame, datetime.date(2026, 11, 21), datetime.date(2026, 11, 20))
    contract.validate(out, "WahaPrice")
    assert set(out.component) == {"WahaPrice", "WahaBasis"}

def test_the_inner_percentiles_come_from_the_simulation_not_an_assumption():
    """p05/p25/p75/p95 are percentiles of the base-utilisation fan."""
    base = frame[frame.scenario == "base"].value.iloc[0]
    assert (frame[frame.scenario == "p05"].value.iloc[0]
            < base < frame[frame.scenario == "p95"].value.iloc[0])

def test_the_named_scenarios_use_their_own_utilisation_path():
    """high_production must dispatch at high_production utilisation, not
    repeat base -- the mistake net exports shipped and had to fix."""
    assert (frame[frame.scenario == "high_production"].value.iloc[0]
            != frame[frame.scenario == "base"].value.iloc[0])

def test_source_vintage_is_the_input_observation_date_not_the_run_date():
    out = to_contract(frame, datetime.date(2027, 3, 1), datetime.date(2026, 11, 20))
    assert set(out.source_vintage) == {"2026-11-20"}

def test_the_paths_file_carries_one_row_per_path_per_month():
    p = paths_frame(...)
    assert len(p) == n_paths * n_months

def test_the_chart_is_written():
    assert chart(paths, tmp_path / "monte_carlo.png").exists()

def test_the_regime_is_classified_FROM_the_predicted_price():
    """The regime is a bucketing of this model's output, not a second model
    with its own fitted boundaries -- so there is one set of errors, not two.
    Cut points are the measured non-summer regime means: loose +$1.57,
    tight +$0.65, binding -$3.15."""
    assert regime(1.60) == "loose"
    assert regime(0.65) == "tight"
    assert regime(-3.15) == "binding"

def test_every_contract_row_carries_its_regime():
    out = to_contract(frame, datetime.date(2026, 11, 21), datetime.date(2026, 11, 20))
    assert set(out.regime) <= {"loose", "tight", "binding"}
    assert (out.regime == [regime(v) for v in out.value]).all()

def test_the_regime_boundaries_are_price_thresholds_not_utilisation():
    """Classifying on utilisation would reintroduce the cliff: utilisation
    saturates q above ~82% while the price keeps falling, so two months at
    the same utilisation can sit in different regimes."""
    import inspect
    import publish
    assert "util" not in inspect.signature(publish.regime).parameters
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Implement `publish.py` and add the two magnitude bands**

Inner percentiles (`p05, p25, p75, p95`) are percentiles of the base-utilisation fan; `base` is its median; `warm, cold, high_production, low_production` each simulate at their own utilisation path. `method` records the utilisation, `q`, and the path count. The chart plots the per-month fan with the realised history appended, following `pricing/net-storage/runs/forecast/monte_carlo.png`.

`regime` buckets on **price**, with cut points midway between the measured regime means (+$1.57, +$0.65, −$3.15): `loose` at or above +$1.10, `tight` down to −$1.25, `binding` below. It appends a `regime` column beyond `contract.CORE_COLUMNS`, which the contract permits.

- [ ] **Step 4: Run to verify they pass, then commit**

---

### Task 6: The gate — coverage and sign accuracy

**Files:**
- Create: `pricing/waha_price/src/backtest.py`
- Test: `pricing/waha_price/tests/test_backtest.py`

**Interfaces:**
- Consumes: everything above
- Produces: `coverage(panel, qfit, basisfit, rng, band=90) -> dict` with keys `months, inside, share, band, per_month`; `sign_accuracy(panel, qfit, basisfit) -> dict` with keys `n, correct, share, persistence_share, beats_persistence`

- [ ] **Step 1: Write the failing tests**

```python
def test_coverage_is_reported_against_the_nominal_band():
    """The first attempt scored 4/25 = 16% on a 90% band, by drawing days
    independently. That failure is what this gate exists to catch."""
    c = coverage(monthly_panel(), qfit, basisfit, rng=np.random.default_rng(7))
    assert c["months"] == 25
    assert c["band"] == 90

def test_the_fan_contains_most_of_realised_history():
    c = coverage(monthly_panel(), qfit, basisfit, rng=np.random.default_rng(7))
    assert c["share"] >= 0.70, c["per_month"]

def test_sign_accuracy_is_scored_against_persistence_not_against_zero():
    """A direction call has to beat 'next month looks like this month'."""
    s = sign_accuracy(monthly_panel(), qfit, basisfit)
    assert "persistence_share" in s
    assert s["beats_persistence"] is (s["share"] > s["persistence_share"])

def test_the_2024_11_outlier_is_reported_not_smoothed():
    """44.4% negative days at 73.4% utilisation, where q says 0.5%. It is
    not understood, and a gate that hides it is worse than one that fails."""
    c = coverage(monthly_panel(), qfit, basisfit, rng=np.random.default_rng(7))
    assert any(r["month"] == "2024-11" for r in c["per_month"])

def test_a_pooled_statistic_records_its_effective_sample_size():
    """108 origin-horizon pairs are 18 delivery months at 6 overlapping
    horizons. Treating them as independent inflated a t-statistic to -2.06
    when no horizon reached significance on its own."""
    s = sign_accuracy(monthly_panel(), qfit, basisfit)
    assert s["n"] <= 25
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Implement `coverage` and `sign_accuracy` in `src/backtest.py`**

`coverage` simulates each panel month from its own utilisation and season and asks whether the realised monthly mean falls inside the central `band`. `sign_accuracy` compares the sign of the model's month-on-month basis change against the realised sign, and against a persistence baseline on the same months. Neither reports a magnitude MAE as a verdict.

- [ ] **Step 4: Run to verify they pass, then commit**

---

### Task 7: README and `summary.json`

**Files:**
- Create: `pricing/waha_price/README.md`
- Modify: `pricing/waha_price/src/publish.py` (add `write_summary`)
- Modify: `pricing/README.md` (component table)
- Test: `pricing/waha_price/tests/test_publish.py`

**Interfaces:**
- Consumes: everything above
- Produces: `write_summary(path, ...) -> Path`

- [ ] **Step 1: Write the failing tests**

```python
def test_the_summary_lists_every_fitted_parameter():
    """At most 7 on 25 observations, and the file must say which."""
    body = json.loads(write_summary(tmp_path / "summary.json", ...).read_text())
    assert len(body["fitted_parameters"]) <= 7
    assert body["observations"] == 25

def test_validated_tracks_the_coverage_gate():
    body = json.loads(write_summary(...).read_text())
    assert body["validated"] == body["coverage"]["passes"]

def test_the_summary_records_the_extrapolation():
    body = json.loads(write_summary(...).read_text())
    assert body["max_observed_utilisation"] == pytest.approx(0.822, abs=0.01)
    assert body["forecast_utilisation_range"][1] > 0.822
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Implement `write_summary` and write the README**

The README states: the three stages and why (R² 0.780 on the share against 0.218 on utilisation); that Henry Hub is taken from the forward and why YoY was rejected with the measured MAEs; the shut-in floor and the `crude_mbd` units trap; that the month is the unit of variation, with the 3.5× overdispersion and the 16% coverage failure that motivated it; that every forecast extrapolates beyond 82.2% observed utilisation; the settlement-reference mismatch at −0.905 and that it contaminates any forward comparison; that no edge over the forward has been demonstrated, with the per-horizon t-statistics; the 2024-11 outlier; and that this is a reduced form standing in for a stochastic dispatch whose dual we cannot compute.

- [ ] **Step 4: Run every suite in `pricing/`, then commit**

Run each component's suite: `waha_price`, `net_exports`, `pricing` root, `supply`, `net-storage`, `demand/power`.

---

## Self-review notes

- **Spec coverage:** all eight design decisions map to a task — 1→T2/T3/T4, 2→T2, 3→T3, 4→T4, 5→T7 (documented, nothing built), 6→T1/T4, 7→T5, 8→T6.
- **Regime classification** (the user's explicit requirement that regime be derived FROM the forecast price) → T5 `regime(price)` and `test_the_regime_boundaries_are_price_thresholds_not_utilisation`.
- **Review Focus coverage:** (1)→T2 `test_the_summer_2026_months_are_not_predicted_to_bind`; (2)→T3 `test_the_draw_reproduces_the_measured_overdispersion` plus its discriminating twin; (3)→T4 `test_no_simulated_path_prints_below_the_shut_in_floor`; (4)→T4 `test_the_simulation_is_finite_beyond_the_observed_range` and T7's summary test; (5)→T6 `test_a_pooled_statistic_records_its_effective_sample_size`.
- **Not covered, deliberately:** the correct settlement reference (we do not have the Inside FERC index, so it is a documented limit, not a task); any HH model (Decision 2 forbids it); CVaR and position sizing (the risk model's); the Blackcomb/Hugh Brinson news monitor (its own project).
- **The honest risk:** this model has no demonstrated edge over the forward curve, and Task 6's gate deliberately does not test for one — it tests calibration and direction. If coverage passes, what ships is a well-calibrated fan that may still carry no information the market lacks. That is worth having as the pricing model's output, and Task 7 is where we say so rather than implying an edge we did not measure.
