# Component Modernisation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the four Permian pricing components emit one output contract, on one horizon, for one geography, fetching their own data at run time, with power gaining New Mexico coverage and its first backtest.

**Architecture:** Each component keeps its own folder and entry point and is modified in place. One new shared module, `pricing/contract.py`, defines the output schema, the nine scenarios, the period helpers and the validator; every component imports it and writes conforming CSVs. No orchestration layer — that is separate work.

**Tech Stack:** Python 3.12+, pandas, statsmodels, numpy. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-11-13-component-modernisation-design.md`

## Global Constraints

- Values are **always Bcf/d**. Never Bcf/month.
- Core columns, in this order: `component, period, period_type, scenario, value, node, issued_at, source_vintage, method`. Extra columns allowed after these.
- The nine scenarios, exactly: `base, p05, p25, p75, p95, warm, cold, high_production, low_production`.
- `period_type` is one of `bom`, `month`, `day`. `node` is `permian`.
- Horizon: balance-of-month (today → month end) plus **6 full forward months**; plus **14 daily** periods starting tomorrow.
- Geography: 22 ERCOT Far West counties — Andrews, Borden, Brewster, Crane, Crockett, Culberson, Dawson, Ector, Glasscock, Howard, Jeff Davis, Loving, Martin, Midland, Pecos, Presidio, Reagan, Reeves, Terrell, Upton, Ward, Winkler — plus NM **Eddy** and **Lea**.
- **Fetch at run time. No input data committed.** Cache only to git-ignored dirs, only when the source is slow/rate-limited or immutable.
- Bloomberg is manual-drop only; a stale drop fails the run.
- Backtest target window 2019-01 onward; 2023-01 acceptable, 2025-only is failure.
- Do not change existing numerical behaviour of `permian/model.py` or `permian/history.py` without a test proving the change.
- Supply response below zero is **not modelled**. Supply enters fixed.

## Review Focus

1. **Stale input silently used.** A source that has not published yet (RRC mid-month, Bloomberg drop from last week) must abort the run with the source and its age named — not produce a forecast. Tested in Task 1.
2. **Upstream layout change parses to empty.** EIA and RRC are scraped HTML; a changed table must raise, not yield zero rows that flow through as a valid-looking empty forecast. Tested in Tasks 2 and 4.
3. **Month-boundary arithmetic.** Running on the last day of a month (BOM = 1 day) or on the 28th (the 14-day window crosses into the next month, and into the next *year* in December). Tested in Task 1.
4. **DST days in hourly aggregation.** ERCOT local days have 23 and 25 hours twice a year; a naive 24-hour assumption silently misstates those days' MW→MWh. Tested in Task 4.
5. **Unit confusion.** A component emitting Bcf/month instead of Bcf/d passes every structural check. The validator needs a magnitude sanity band per component. Tested in Task 1.

---

### Task 1: The output contract

**Files:**
- Create: `pricing/contract.py`
- Test: `pricing/tests/test_contract.py`

**Interfaces:**
- Produces: `SCENARIOS: tuple[str, ...]`, `CORE_COLUMNS: tuple[str, ...]`, `periods(today: date) -> pd.DataFrame` (columns `period`, `period_type`), `validate(frame: pd.DataFrame, component: str) -> None` (raises `ContractError`), `write_forecast(frame: pd.DataFrame, path: Path) -> None`, `require_fresh(name: str, vintage: date, max_age_days: int, today: date) -> None` (raises `StaleInputError`), `MAGNITUDE: dict[str, tuple[float, float]]` mapping component → plausible (min, max) Bcf/d.

- [ ] **Step 1: Write the failing tests**

```python
def test_periods_cover_bom_plus_six_months_plus_fourteen_days():
    p = periods(date(2026, 11, 13))
    assert list(p[p.period_type == "bom"].period) == ["2026-11"]
    assert list(p[p.period_type == "month"].period) == [
        "2026-12", "2027-01", "2027-02", "2027-03", "2027-04", "2027-05"]
    assert len(p[p.period_type == "day"]) == 14
    assert p[p.period_type == "day"].period.iloc[0] == "2026-11-14"

def test_daily_window_crosses_month_and_year_boundaries():
    p = periods(date(2026, 12, 28))
    days = list(p[p.period_type == "day"].period)
    assert days[0] == "2026-12-29" and days[-1] == "2027-01-11"

def test_bom_on_last_day_of_month_is_still_one_period():
    p = periods(date(2026, 11, 30))
    assert list(p[p.period_type == "bom"].period) == ["2026-11"]

def test_validate_rejects_unknown_scenario():
    with pytest.raises(ContractError, match="scenario"):
        validate(frame_with_scenario("p50"), "Supply")

def test_validate_rejects_missing_core_column():
    with pytest.raises(ContractError, match="node"):
        validate(frame_without("node"), "Supply")

def test_validate_rejects_monthly_magnitude_in_a_daily_field():
    # Supply as Bcf/month (~900) instead of Bcf/d (~30)
    with pytest.raises(ContractError, match="magnitude"):
        validate(frame_with_value(900.0), "Supply")

def test_require_fresh_raises_with_source_and_age():
    with pytest.raises(StaleInputError, match="RRC G-3.*47 days"):
        require_fresh("RRC G-3", date(2026, 9, 27), 30, date(2026, 11, 13))
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest pricing/tests/test_contract.py -v`
Expected: FAIL, `ModuleNotFoundError: No module named 'contract'`

- [ ] **Step 3: Implement `pricing/contract.py`**

`MAGNITUDE` bands (Bcf/d), used by the magnitude check: `Supply (10, 60)`, `Residential (0, 1)`, `Commercial (0, 1)`, `Industrial (0, 2)`, `FieldUse (0, 5)`, `PowerBurn (0, 3)`, `NetStorage (-3, 3)`. Validation applies the band to `base` rows only, so wide scenarios do not trip it.

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest pricing/tests/test_contract.py -v` → PASS

- [ ] **Step 5: Commit**

```bash
git add pricing/contract.py pricing/tests/test_contract.py
git commit -m "feat: shared output contract for pricing components"
```

---

### Task 2: Supply fetches STEO at run time

**Files:**
- Create: `pricing/supply/fetch.py`
- Test: `pricing/supply/tests/test_fetch.py`
- Delete: `pricing/supply/data/processed/permian_supply_monthly.csv`, `pricing/supply/data/processed/permian_supply_monthly.metadata.json`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces: `steo_release(mon_yy: str) -> pd.DataFrame` (one archive workbook parsed to series x month, Bcf/d), `steo_series(series_id: str, release: str | None = None) -> pd.Series` (monthly PeriodIndex), `MARKETED_GAS = "NGMPPM"`, `CRUDE = "COPRPM"`, `current_release(today: date) -> str`.

**No API key.** Source is the published archive workbook
`https://www.eia.gov/outlooks/steo/archives/{mon}{yy}_base.xlsx` (e.g. `nov26_base.xlsx`),
verified to resolve for the current release, every past vintage, and back to `jan19`.
NGMPPM lives in sheet `5atab`, COPRPM in `4atab`. The same function serves Task 3's
vintages, so there is only one fetcher.

- [ ] **Step 1: Write the failing tests**

```python
def test_current_release_name_follows_the_archive_convention():
    assert current_release(date(2026, 11, 13)) == "nov26"

def test_parses_a_cached_archive_workbook_to_bcfd():
    s = steo_series(MARKETED_GAS, release="jul25")   # fixture workbook
    assert s.index.freqstr == "M"
    assert 20 < s.loc["2025-06"] < 40

def test_missing_series_raises_rather_than_returning_empty():
    with pytest.raises(ValueError, match="NGMPPM|layout|not found"):
        _extract(WORKBOOK_WITHOUT_5ATAB, "NGMPPM")
```

- [ ] **Step 2: Run to verify they fail** — `python -m pytest pricing/supply/tests/test_fetch.py -v`

- [ ] **Step 3: Implement `pricing/supply/fetch.py`**

Download the archive workbook and extract the series row from its sheet. `_extract` must raise when the sheet or the series id is absent — an empty frame is the failure mode in Review Focus 2. Cache downloaded workbooks under `pricing/supply/.cache/` (git-ignored): past releases are immutable, so this is a "have to" case under the data policy.

- [ ] **Step 4: Run to verify they pass**

- [ ] **Step 5: Delete the committed data and confirm nothing reads it**

Run: `grep -rn "permian_supply_monthly" pricing/ --include=*.py --include=*.ipynb`
Expected: no hits outside the notebook.

- [ ] **Step 6: Commit**

```bash
git add -A pricing/supply
git commit -m "feat: fetch STEO at run time; drop committed supply data"
```

---

### Task 3: Supply uncertainty from STEO vintages, and contract output

**Files:**
- Create: `pricing/supply/forecast.py`
- Modify: `pricing/supply/fetch.py` (add `steo_vintage`)
- Test: `pricing/supply/tests/test_forecast.py`

**Interfaces:**
- Consumes: `fetch.steo_series`, `contract.periods`, `contract.validate`, `contract.write_forecast`.
- Produces: `revision_error(vintages: dict[str, pd.Series], actual: pd.Series) -> pd.DataFrame` (index horizon 1–6, columns `p05,p25,p75,p95` as *relative* errors), `forecast(today: date) -> pd.DataFrame` (contract-conforming).

- [ ] **Step 1: Write the failing tests**

```python
def test_revision_error_widens_with_horizon():
    e = revision_error(SYNTHETIC_VINTAGES, SYNTHETIC_ACTUAL)
    assert (e.p95 - e.p05).is_monotonic_increasing

def test_forecast_conforms_to_the_contract():
    f = forecast(date(2026, 11, 13))
    validate(f, "Supply")                      # raises if not
    assert set(f.scenario) == set(SCENARIOS)
    assert set(f.period_type) == {"bom", "month", "day"}

def test_high_and_low_production_bracket_base():
    f = forecast(date(2026, 11, 13)).pivot_table(
        index="period", columns="scenario", values="value")
    assert (f.low_production <= f.base).all()
    assert (f.base <= f.high_production).all()

def test_daily_periods_repeat_the_month_average():
    # supply has no daily resolution; days carry their month's Bcf/d
    f = forecast(date(2026, 11, 13))
    days = f[(f.period_type == "day") & (f.scenario == "base")]
    assert days.value.nunique() <= 2        # at most two months spanned
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Confirm Task 2's `steo_series(series_id, release=...)` already serves vintages**

No new fetcher. A vintage is just an earlier `release` argument. Verify by loading two releases and checking they disagree about the same future month.

- [ ] **Step 4: Implement `revision_error` and `forecast` in `pricing/supply/forecast.py`**

`revision_error`: for each past vintage, compare its h-months-ahead projection with the realized value; return relative-error quantiles by horizon. `forecast`: take the current STEO projection as `base`, apply those relative quantiles for `p05/p25/p75/p95`, set `high_production`/`low_production` to `p95`/`p05`, and repeat `base` for `warm`/`cold` with `method` recording that supply has no weather view. Emit all three `period_type`s.

- [ ] **Step 5: Run to verify they pass**

- [ ] **Step 6: Add the CLI and commit**

`python -m pricing.supply.forecast --out runs/supply.csv` writes one conforming file.

```bash
git add -A pricing/supply
git commit -m "feat: supply forecast with vintage-derived uncertainty bands"
```

---

### Task 4: Power fetches ERCOT for 2019-2026 at run time

**Files:**
- Modify: `pricing/demand/power/ercot_client.py`
- Test: `pricing/demand/power/tests/test_ercot_client.py`
- Delete: `pricing/demand/power/data/ercot_permian_load_2025.csv`, `ercot_wind_west_2025.csv`, `ercot_solar_far_west_2025.csv`, `midland_weather_2025.csv`

**Interfaces:**
- Consumes: `contract.require_fresh`.
- Produces: `hourly_load(start: date, end: date) -> pd.DataFrame` (UTC-naive local index, columns `far_west_mw`, `west_mw`, `ercot_total_mw`), `daily_mwh(hourly: pd.Series) -> pd.Series` (local calendar day → MWh), `credentials() -> tuple[str, str, str]` (from `ERCOT_USERNAME`, `ERCOT_PASSWORD`, `ERCOT_SUBSCRIPTION_KEY`).

- [ ] **Step 1: Write the failing tests**

```python
def test_credentials_come_from_the_environment_not_source():
    src = Path("pricing/demand/power/ercot_client.py").read_text()
    # (credential literals removed; the test asserts on assignment shape)
    with pytest.raises(MissingKeyError, match="ERCOT_PASSWORD"):
        credentials()                      # empty environment

def test_spring_forward_day_has_23_hours():
    d = daily_mwh(HOURLY_FIXTURE_MAR_2025)
    assert d.loc[date(2025, 3, 9)] == pytest.approx(23 * 1000.0)

def test_fall_back_day_has_25_hours():
    d = daily_mwh(HOURLY_FIXTURE_NOV_2025)
    assert d.loc[date(2025, 11, 2)] == pytest.approx(25 * 1000.0)

def test_unexpected_column_layout_raises():
    with pytest.raises(ValueError, match="layout|columns"):
        _rows_to_frame([["2025-01-01", "1"]])   # too few columns
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Implement the changes**

Move the three hardcoded credentials to environment variables. Parameterise the date range (currently hardcoded to 2025). `daily_mwh` must sum the hours each local day actually has — Review Focus 4. Cache downloaded years under `pricing/demand/power/.cache/` (git-ignored): historical ERCOT years are immutable and the pull is slow.

- [ ] **Step 4: Run to verify they pass**

- [ ] **Step 5: Fetch 2019-2026 into the cache and record coverage**

Run: `python -m pricing.demand.power.ercot_client --start 2019-01-01 --end 2026-11-13`
Expected: prints first and last observation per series; no year missing.

- [ ] **Step 6: Commit**

```bash
git add -A pricing/demand/power
git commit -m "feat: multi-year ERCOT fetch, credentials from env, DST-correct daily aggregation"
```

---

### Task 5: Power covers 22 Texas counties and New Mexico

**Files:**
- Modify: `pricing/demand/power/build_far_west_inputs.py`
- Test: `pricing/demand/power/tests/test_footprint.py`

**Interfaces:**
- Consumes: `fetch_eia_bulk` (existing, unchanged).
- Produces: `TX_COUNTIES: frozenset[str]` (the 22), `NM_COUNTIES = frozenset({"EDDY", "LEA"})`, `texas_merit_order(...) -> pd.DataFrame` (existing shape, wider footprint), `new_mexico_monthly_burn(year: int) -> pd.Series` (month → Bcf/d, from EIA-923).

- [ ] **Step 1: Write the failing tests**

```python
def test_footprint_includes_the_waha_hub_counties():
    assert {"PECOS", "REEVES", "WINKLER"} <= TX_COUNTIES
    assert len(TX_COUNTIES) == 22

def test_texas_fleet_is_materially_larger_than_the_old_four_counties():
    mo = texas_merit_order()
    assert mo.nameplate_mw.sum() > 2835 * 2      # old 4-county fleet was 2,835 MW

def test_new_mexico_burn_is_in_the_expected_range():
    s = new_mexico_monthly_burn(2025)
    assert 0.05 < s.mean() < 0.30                # measured 2025 actual: 0.140 Bcf/d

def test_new_mexico_plants_are_excluded_from_the_ercot_fleet():
    assert not set(texas_merit_order().plant_id) & set(_nm_plant_ids())
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Replace `COUNTIES` with `TX_COUNTIES` and add `new_mexico_monthly_burn`**

`new_mexico_monthly_burn` reads EIA-860 plant for Eddy/Lea NM plants and EIA-923 `Elec Fuel Consumption (MMBtu)` for fuel type `NG`, converts at 1.036 MMBtu/Mcf, divides by days in month.

- [ ] **Step 4: Fix the zone/fleet mismatch**

The net-load series is zone-wide Far West while the fleet was four counties. With the 22-county fleet the two now describe the same area; add an assertion in `build_net_hourly` that the dispatched fleet's footprint equals the load zone's, so this cannot silently diverge again.

- [ ] **Step 5: Run to verify they pass, and record the new numbers**

Run: `python build_far_west_inputs.py`
Expected: unit count and MW materially above the previous 30 units / 2,835 MW.

- [ ] **Step 6: Commit**

```bash
git add -A pricing/demand/power
git commit -m "feat: power covers 22 Far West counties plus NM Eddy and Lea"
```

---

### Task 6: Power forecast with both regressor families

**Files:**
- Create: `pricing/demand/power/forecast.py`
- Test: `pricing/demand/power/tests/test_power_forecast.py`

**Interfaces:**
- Consumes: `ercot_client.hourly_load`, `ercot_client.daily_mwh`, `build_far_west_inputs.new_mexico_monthly_burn`, `supply.fetch.steo_series`, `contract.*`.
- Produces: `CANDIDATES: dict[str, list[str]]` (named regressor sets), `select_model(history: pd.DataFrame, holdout: int) -> str`, `forecast(today: date) -> pd.DataFrame` (contract-conforming, component `PowerBurn`).

- [ ] **Step 1: Write the failing tests**

```python
def test_candidate_sets_include_temperature_production_and_both():
    assert set(CANDIDATES) >= {"weekend", "temperature", "production", "both"}

def test_selection_uses_a_holdout_never_seen_during_selection():
    chosen, report = select_model(HISTORY, holdout=12)
    assert report.holdout_origins.isin(report.selection_origins).sum() == 0

def test_forecast_conforms_and_includes_new_mexico():
    f = forecast(date(2026, 11, 13))
    validate(f, "PowerBurn")
    assert f.attrs["new_mexico_bcfd"] > 0

def test_daily_periods_vary_but_new_mexico_part_does_not():
    f = forecast(date(2026, 11, 13))
    days = f[(f.period_type == "day") & (f.scenario == "base")]
    assert days.value.nunique() > 1          # Texas part moves day to day
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Implement `forecast.py`**

Daily Far West load regressed on the candidate sets; convert to gas burn via the merit-order heat rates already produced by `build_far_west_inputs`. Add New Mexico's monthly Bcf/d as a flat additive term — it has no daily resolution. Report every candidate's score, not only the winner. **Note for the implementer:** on the previous model's saved metrics, `production` alone beat `production+temperature` on test (409 vs 456 MW) while losing on selection (301 vs 265 MW) — a selection-overfitting signature. Report both so the next person can see it.

- [ ] **Step 4: Run to verify they pass**

- [ ] **Step 5: Commit**

```bash
git add -A pricing/demand/power
git commit -m "feat: power forecast with competing regressor families and NM term"
```

---

### Task 7: Power backtest against persistence

**Files:**
- Create: `pricing/demand/power/backtest.py`
- Test: `pricing/demand/power/tests/test_power_backtest.py`

**Interfaces:**
- Consumes: `forecast.select_model`, `ercot_client.*`.
- Produces: `score(history: pd.DataFrame, horizons: range) -> pd.DataFrame` (columns `origin, horizon, actual, model, persistence, seasonal_naive`), `scorecard(scored: pd.DataFrame) -> dict`.

- [ ] **Step 1: Write the failing tests**

```python
def test_every_origin_uses_only_prior_data():
    s = score(HISTORY, range(1, 7))
    assert (s.origin < s.target).all()

def test_truncating_later_history_leaves_earlier_origins_unchanged():
    full = score(HISTORY, range(1, 7))
    part = score(HISTORY[HISTORY.index < "2025-01"], range(1, 7))
    merged = part.merge(full, on=["origin", "horizon"], suffixes=("_p", "_f"))
    assert (merged.model_p == merged.model_f).all()

def test_scorecard_reports_model_and_both_baselines():
    c = scorecard(score(HISTORY, range(1, 7)))
    assert {"model", "persistence", "seasonal_naive"} <= set(c["overall"])
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Implement `backtest.py`** — rolling-origin, point-in-time, mirroring `pricing/net-storage/src/benchmarks.py` so the two scorecards are comparable.

- [ ] **Step 4: Run the real backtest and write the result into the component README**

Report the honest outcome including whether the model beats persistence. If it does not, say so in the README — that is a finding, not a failure to hide.

- [ ] **Step 5: Run tests, then commit**

```bash
git add -A pricing/demand/power
git commit -m "feat: power backtest against persistence and seasonal naive"
```

---

### Task 8: Demand gains production regressors as candidates

**Files:**
- Modify: `pricing/demand/res&comm+industrial/model/permian/model.py` (the `STEPS` list only)
- Test: `pricing/demand/res&comm+industrial/model/tests/test_regressors.py`

**Interfaces:**
- Consumes: `supply.fetch.steo_series`.
- Produces: no new public names; one new entry in the existing `STEPS` forward-selection list.

- [ ] **Step 1: Write the failing tests**

```python
def test_production_is_offered_as_a_selection_step():
    names = [name for name, _ in STEPS]
    assert any("production" in n.lower() for n in names)

def test_selection_rejects_production_for_residential():
    # measured: de-seasonalised corr HDD +0.69 vs production -0.17
    cfg, table = select_cfg(HIST, "Residential", ORIGINS)
    row = table[table.step.str.contains("production", case=False)]
    assert row.decision.iloc[0] == "dropped"

def test_existing_six_tests_still_pass():
    pass  # placeholder: the gate is the existing suite, run in Step 4
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Add one `STEPS` entry offering Permian production as a regressor**

It joins the existing greedy forward selection, which keeps a step only if it cuts MAE by more than 5%. Do not remove any existing step. Do not touch `_design`'s existing columns beyond appending the optional production column.

- [ ] **Step 4: Run the whole existing suite**

Run: `cd "pricing/demand/res&comm+industrial/model" && python -m pytest tests -q`
Expected: the original 6 tests still pass, plus the new ones.

- [ ] **Step 5: Re-run the Industrial comparison on STEO history back to 2019 and record it**

If production still does not beat HDD for Industrial on the longer sample, write that in the component README — per the spec, a regressor that does not work gets named, not kept quietly.

- [ ] **Step 6: Commit**

```bash
git add -A "pricing/demand/res&comm+industrial"
git commit -m "feat: offer production as a demand regressor candidate"
```

---

### Task 9: Demand and net-storage emit the contract

**Files:**
- Modify: `pricing/demand/res&comm+industrial/model/permian/forecast.py`
- Modify: `pricing/net-storage/src/forecast.py`
- Test: `pricing/demand/res&comm+industrial/model/tests/test_contract_output.py`, `pricing/net-storage/tests/test_contract_output.py`

**Interfaces:**
- Consumes: `contract.periods`, `contract.validate`, `contract.write_forecast`, `contract.SCENARIOS`.
- Produces: `to_contract(native: pd.DataFrame, today: date) -> pd.DataFrame` in each component.

- [ ] **Step 1: Write the failing tests**

```python
# demand
def test_demand_maps_warm_cold_and_band_onto_the_nine_scenarios():
    f = to_contract(NATIVE_DEMAND, date(2026, 11, 13))
    validate(f, "Residential")
    assert set(f.scenario) == set(SCENARIOS)

def test_four_components_are_emitted_separately_without_a_total_row():
    f = to_contract(NATIVE_DEMAND, date(2026, 11, 13))
    assert set(f.component) == {"Residential", "Commercial", "Industrial", "FieldUse"}
    assert "Total" not in set(f.component)

# net-storage
def test_net_storage_sign_convention_is_positive_for_injection():
    f = to_contract(NATIVE_STORAGE, date(2026, 11, 13))
    inject = f[(f.period == "2027-05") & (f.scenario == "base")].value.iloc[0]
    assert inject > 0          # May is an injection month

def test_net_storage_values_are_bcf_per_day_not_bcf_per_month():
    f = to_contract(NATIVE_STORAGE, date(2026, 11, 13))
    validate(f, "NetStorage")  # magnitude band catches Bcf/month
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Implement `to_contract` in both components**

Demand: `base/low/high` → `base/p05/p95`, `warm`/`cold` pass through, quartiles interpolated, production scenarios repeat `base` with `method` saying so. Net-storage: it already produces named quantiles; divide Bcf/month by days in month and map `worst`/`best` to `p05`/`p95`.

- [ ] **Step 4: Run both suites**

Expected: net-storage still 83 passing, plus the new ones.

- [ ] **Step 5: Commit**

```bash
git add -A pricing
git commit -m "feat: demand and net-storage emit the shared contract"
```

---

### Task 10: Balance assembly and the independent cross-check

**Files:**
- Create: `pricing/balance.py`
- Test: `pricing/tests/test_balance.py`

**Interfaces:**
- Consumes: all four components' contract CSVs.
- Produces: `assemble(paths: list[Path]) -> pd.DataFrame` (one row per period per scenario, columns per component plus `local_demand`, `implied_exports`), `cross_check(assembled: pd.DataFrame, n3045: pd.Series) -> pd.DataFrame`.

- [ ] **Step 1: Write the failing tests**

```python
def test_assemble_rejects_components_on_different_horizons():
    with pytest.raises(ContractError, match="period"):
        assemble([SUPPLY_NOV_START, STORAGE_DEC_START])

def test_implied_exports_is_supply_minus_demand_minus_storage():
    a = assemble(ALL_FOUR)
    row = a[(a.period == "2026-12") & (a.scenario == "base")].iloc[0]
    assert row.implied_exports == pytest.approx(
        row.Supply - row.local_demand - row.NetStorage)

def test_cross_check_flags_power_disagreeing_with_eia_n3045():
    out = cross_check(ASSEMBLED, N3045_DOUBLE)   # EIA twice the model
    assert out.loc["PowerBurn", "flag"] == "disagrees"
```

- [ ] **Step 2: Run to verify they fail**

- [ ] **Step 3: Implement `pricing/balance.py`**

`assemble` validates every input against the contract, requires identical period sets, and sums the four demand components into `local_demand`. `implied_exports` is reported for comparison with the exports member's own number — it is a diagnostic, not an input. `cross_check` compares PowerBurn against EIA `n3045` scaled to the footprint and flags disagreement beyond a stated tolerance.

- [ ] **Step 4: Run to verify they pass**

- [ ] **Step 5: Run end to end on real component output and record the residual**

Run each component's CLI, then `python -m pricing.balance runs/*.csv`.
Expected: a table of the four components plus implied exports, per period, per scenario.

- [ ] **Step 6: Commit**

```bash
git add pricing/balance.py pricing/tests/test_balance.py
git commit -m "feat: assemble components into the balance with an independent cross-check"
```

---

## Self-review notes

- **Spec coverage:** contract (T1), supply automation and vintages (T2–3), power footprint/NM/ERCOT/regressors/backtest (T4–7), demand regressors (T8), contract output everywhere (T9), cross-component validation (T10). The data policy is enforced inside T2 and T4 rather than as its own task, since deletion is only safe once the replacement fetch is tested.
- **Not covered, deliberately:** the LP, net_exports, orchestration, deployment — all non-goals in the spec.
- **File count:** six new code modules against the deletion of every committed input dataset. Net file count falls; net *code* file count rises by six, which the anti-goal tolerates only because each replaces committed data with a fetch.
