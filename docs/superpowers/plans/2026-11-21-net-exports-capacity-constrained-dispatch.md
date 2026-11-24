# Net Exports — Capacity-Constrained Dispatch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the last missing component of the Permian gas balance by modelling net exports as a capacity-constrained dispatch, so the balance can produce the constrained-volume signal that drives Waha basis.

**Architecture:** Net exports is **neither a residual nor a free forecast.** Following the power-market production-cost framework — where demand and transmission *ratings* are forecast exogenously while flows and prices fall out of dispatch — we forecast the capacity rating and let the dispatch determine the flow: `net_exports = min(capacity, supply_dry − local_demand − net_storage)`. The gap between what wants to leave and what can is the **constrained volume**, and that is the component's real output. Defining net exports as a pure residual sets that gap to zero by construction and destroys the price signal.

**Tech Stack:** Python 3.12 in a self-contained `pricing/net_exports/.venv`; pandas, numpy, urllib (keyless scraping). No solver — the dispatch is a clip, not an LP.

**Spec:** The Design Decisions and Measured Facts sections below. There is no separate spec document; every decision here was settled in the 2026-11-21 design interview and every number was measured from the Bloomberg drop at `pricing/net_exports/data/`.

## Global Constraints

- **Net exports is a dispatch output bounded by a forecast constraint.** Never compute it as an unbounded residual.
- **The balance closes on DRY gas.** `DRY_FACTOR = 0.763` (EIA Dec-2025: Permian dry 22.2 ÷ marketed 29.1 Bcf/d).
- **`NAGF_COVERAGE = 0.927` is used ONLY for reconciliation against the Bloomberg drop, never in the balance.** It is an artifact of which pipelines report to a vendor, not a physical quantity.
- **Manual feed, loud staleness.** NAGF is a hand-exported Bloomberg file. The component reads a drop directory, records the export's own date range, and **raises** rather than forecasting when the drop is older than `MAX_DROP_AGE_DAYS = 45`.
- **Unobservable capacity is held constant.** Only the share EBB covers may vary over time.
- **Curtailment is the last resort, not the first response.** `CurtailedSupply` stays ~0 in almost every month; the excess volume is the output.
- **`validated: false`, permanently.** 23 days of measured truth cannot validate a 6-month forecast. The gate is reconciliation, not a backtest.
- Licensed Bloomberg data lives under `data/` paths, is git-ignored, and must never be committed. No price with its date and contract may appear in any committed file.
- Storage stays decoupled: this component takes `NetStorage` as given. Joint optimisation is a later piece of work.

## Measured Facts (all from the drop; do not re-derive)

| quantity | value |
|---|---:|
| NAGF Permian supply (pipeline receipts), 23 complete days | 22.024 Bcf/d |
| NAGF Permian demand | 0.742 |
| NAGF Permian gross exports | 19.471 |
| NAGF Permian storage | −0.051 |
| **NAGF's own unclosed residual** | **+1.758 (8.0% of supply, sd 0.166)** |
| Named-leg capacity, backed out of flow ÷ utilisation | 18.653 |
| Named-leg utilisation | 69.2% |
| "Other Intrastate" flow: mean / peak / min | 6.555 / **6.601** / 6.534 |
| Interstate share of exports (EBB-observable) | 22–27% |
| Near-dated basis sample, with the 2024 pull | 37 months, 2023-10 → 2026-10 |
| Balance overlap (demand and storage end 2026-08) | **35 months** |
| Spring-2026 basis trough (Apr / May) | −5.74 / −5.51 |
| Positive basis prints in the 2024 pull | 106, of which 59 near-dated, max +0.36 |

## Design Decisions (the spec)

1. **Purpose:** independent measurement + dispatch, not a forecast of the flow.
2. **The `k` correction lives in `supply`**, split into two named factors. Supply emits both dry and wet.
3. **Manual feed accepted**, with staleness raising.
4. **EBB scrapers are exploratory** and must not be load-bearing: the capacity series works without them.
5. **The positive-basis rule in `curve.load_curve` is false** and is relaxed here.
6. **Solve the balance monthly, the binding indicator daily.** The residual is slow-moving; within-month regime switching comes from outages, which EBB gives daily.
7. **`NetExports` is the only contract component.** Capacity, constrained volume and binding frequency go to a sidecar.
8. **Pricing owns the price.** This component stops at the constrained volume.
9. **"Other Intrastate" capacity = its peak observed flow, 6.601 Bcf/d, constant.** A hard lower bound, measured, and conservative — it makes binding more likely, not less.
10. **Game-of-chicken clearing:** producers pay to move gas until the marginal producer's shut-in threshold is met. We model the aggregate excess, not individual producers.

## Review Focus

1. **A stale drop feeding a live forecast.** The component cannot refresh itself and 73% of flow has no free alternative. Task 3 tests that an over-age drop raises.
2. **The relaxed basis rule admitting a real sign flip.** The old rule caught two genuinely flipped prints in BWAHM J26. Task 1 tests that those two are still rejected while the 59 near-dated winter positives load.
3. **Constant intrastate capacity under-predicting binding exactly when intrastate maintenance happens** — spring, where basis actually collapses. Task 7's directional check tests that the indicator fires in 2026-04/05.
4. **`DRY_FACTOR` footprint mismatch.** EIA's 22.2 is "shale and tight formations within the Permian"; 29.1 is "the geographic Permian region." Task 2 records the mismatch and tests that the factor is a single named constant one edit away from correction.
5. **Two numbers for one quantity.** `balance.py:114` already computes `implied_exports`; adding a `NetExports` component creates a second. Task 6 tests that the balance reports both plus their discrepancy, and that nothing silently prefers one.

---

### Task 1: Relax the false positive-basis rule

**Files:**
- Modify: `pricing/net-storage/src/curve.py` (`load_curve`'s basis validation)
- Test: `pricing/net-storage/tests/test_curve.py`

**Interfaces:**
- Produces: `load_curve` accepts a genuine winter basis premium and still rejects a sign flip. No signature change.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_winter_basis_premium_loads():
    """Waha traded above Henry Hub for Jan/Feb-2024 delivery, quoted in
    late 2023: Permian cold spikes local demand and gas stays in basin.
    59 near-dated prints in the 2024 pull are positive, max +0.36. The old
    rule called every one of them a defect."""

def test_an_implausible_positive_basis_is_still_rejected():
    """BWAHM J26 carried two sign-flipped prints on 2026-03-30/31. A
    premium beyond POSITIVE_BASIS_LIMIT is still a defect, not weather."""
```

- [ ] **Step 2: Run to verify they fail**

Expected: the first with `ValueError: positive Waha basis print(s)`.

- [ ] **Step 3: Replace the rule with `POSITIVE_BASIS_LIMIT = 1.00` in `pricing/net-storage/src/curve.py`**

Reject only prints above the limit. A premium of a dollar or more is beyond any plausible Permian winter and still indicates a flipped sign. Update the two existing tests that assert the old all-or-nothing behaviour, and say in the docstring that the invariant was falsified by 2024 data rather than deleting the history.

- [ ] **Step 4: Run to verify they pass, then the whole net-storage suite**

Run: `cd pricing/net-storage && .venv/bin/python -m pytest tests/ -q`
Expected: no fewer than the 231 currently passing.

- [ ] **Step 5: Report** how many of the 2024 pull's 3,138 rows now load through `load_curve`, and the near-dated monthly basis series' new coverage.

- [ ] **Step 6: Commit**

---

### Task 2: Supply emits dry and wet

**Files:**
- Modify: `pricing/supply/fetch.py`, `pricing/supply/forecast.py`
- Test: `pricing/supply/tests/test_forecast.py`

**Interfaces:**
- Produces: `fetch.DRY_FACTOR = 0.763`; `fetch.dry_series(release=None) -> pd.Series` in Bcf/d. `forecast` emits component `Supply` on the **dry** basis and a second series `SupplyMarketed` carrying the raw wet figure, both in the contract schema.

- [ ] **Step 1: Write the failing tests**

```python
def test_dry_is_the_published_eia_ratio_of_marketed():
    assert fetch.DRY_FACTOR == 0.763          # EIA Dec-2025: 22.2 / 29.1
    assert dry_series()["2026-11"] == pytest.approx(0.763 * 31.121, rel=1e-6)

def test_the_contract_carries_both_bases_and_names_which_is_which():
    """Supply is dry, because the balance closes on a physical quantity.
    The wet series ships too, labelled, because STEO is the wet source."""

def test_the_coverage_factor_is_absent_from_supply():
    """NAGF_COVERAGE belongs to net exports' reconciliation. Baking a
    vendor's pipeline sample into how much gas the basin produces would
    make Supply change when a pipeline joins a dataset."""
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement `DRY_FACTOR` and `dry_series` in `pricing/supply/fetch.py`, and the two-series emission in `forecast.py`**

Record in the docstring that EIA's 22.2 Bcf/d is "shale and tight formations within the Permian" while 29.1 is "the geographic Permian region" — different footprints, so the ratio may understate dry gas by excluding conventional production. One named constant, one edit to correct.

- [ ] **Step 4: Run to verify they pass, then the supply suite**
- [ ] **Step 5: Report** the dry and wet base values for all six forecast months, and the change in `balance.py`'s `implied_exports` that results.
- [ ] **Step 6: Commit**

---

### Task 3: Parse the NAGF drop

**Files:**
- Create: `pricing/net_exports/src/nagf.py`, `pricing/net_exports/requirements.txt`, `pricing/net_exports/conftest.py`
- Test: `pricing/net_exports/tests/test_nagf.py`

**Interfaces:**
- Produces:
  - `MAX_DROP_AGE_DAYS = 45`
  - `load_balance(drop) -> pd.DataFrame` — Permian rows only, long format `(flow_category, destination, facility, as_of, bcf_d)`, sign flipped so **positive = leaving the basin** for exports
  - `complete_days(frame) -> list[pd.Timestamp]` — days where Supply ≥ 15 Bcf/d; the drop's last day is partial and reports Supply 0.000
  - `named_leg_capacity(balance, utilisation) -> pd.Series` — capacity per leg, `flow ÷ (utilisation/100)`
  - `residual(frame) -> dict` — NAGF's own unclosed balance, for reporting
  - `NAGF_COVERAGE = 0.927` — lives here, not in `supply`, because it is a
    property of this vendor's pipeline sample and is used only by `reconcile`

- [ ] **Step 1: Write the failing tests**

```python
def test_the_partial_last_day_is_excluded():
    """The drop's newest day has Supply 0.000 -- nominations not yet
    posted. Including it would read as a basin-wide shutdown."""
    assert len(complete_days(load_balance(FIXTURE))) == 23

def test_exports_are_positive_leaving_the_basin():
    """NAGF signs exports negative. The balance identity wants positive."""

def test_capacity_comes_from_flow_over_utilisation():
    # Whistler: 2.504 / (101.696/100) -> 2.462
    assert named_leg_capacity(...)["Whistler to Gulf Coast"] == pytest.approx(2.462, abs=0.002)

def test_an_over_age_drop_raises_rather_than_forecasting():
    """Manual feed: this component cannot refresh itself, and a six-month
    old export silently feeding a live price is the failure mode."""
    with pytest.raises(ValueError, match="drop is .* days old"):
        load_balance(STALE_FIXTURE, today=...)

def test_nagfs_own_residual_is_reported_not_silently_absorbed():
    assert residual(FIXTURE)["bcf_d"] == pytest.approx(1.758, abs=0.01)
    assert residual(FIXTURE)["share_of_supply"] == pytest.approx(0.080, abs=0.002)
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement `pricing/net_exports/src/nagf.py`**

The drop's label columns differ between the two NAGF exports — the balance file is `Region, Origin_Dest, Flow_Category, Facility` and the utilisation file is `Region, Flow_Category, Origin_Dest, Facility`. Read label columns by name, not position. Date headers arrive as `datetime.datetime`, not `pd.Timestamp`.

Build the test fixtures as small synthetic frames in the drop's shape — never copy rows from the licensed export.

- [ ] **Step 4: Run to verify they pass**
- [ ] **Step 5: Report** the 15 export legs with flow, utilisation and implied capacity, and flag that **"Other Intrastate" varies by only 0.067 Bcf/d on a 6.555 mean** — too flat for real pipeline flow, so it is likely NAGF's own balancing plug and our "measured" exports is partly a residual itself.
- [ ] **Step 6: Commit**

---

### Task 4: The capacity series

**Files:**
- Create: `pricing/net_exports/src/capacity.py`
- Test: `pricing/net_exports/tests/test_capacity.py`

**Interfaces:**
- Consumes: `nagf.named_leg_capacity`
- Produces:
  - `IN_SERVICE` — a table of `(leg, date, bcf_d_added)` from public in-service dates
  - `OTHER_INTRASTATE_BCF_D = 6.601` — peak observed flow, held constant
  - `monthly(start, end, outages=None) -> pd.Series` — total Permian takeaway capacity in Bcf/d by month, anchored so that the month containing the drop equals the measured total
  - `daily(start, end, outages=None) -> pd.Series` — the same, daily, with observed outages subtracted where `outages` covers them

- [ ] **Step 1: Write the failing tests**

```python
def test_capacity_steps_at_matterhorn():
    """Matterhorn Express, ~2.5 Bcf/d, entered service around 2024-10."""
    c = monthly("2024-08", "2024-12")
    assert c["2024-12"] - c["2024-08"] == pytest.approx(2.5, abs=0.1)

def test_the_drop_month_matches_the_measured_total():
    """The step function is anchored, not invented: the month containing
    the NAGF drop equals named-leg capacity plus the intrastate constant."""
    assert monthly("2026-11", "2026-11")["2026-11"] == pytest.approx(18.653 + 6.601, abs=0.01)

def test_unobserved_capacity_is_constant_by_construction():
    """EBB covers 22-27% of legs. Only that share may vary. If the
    intrastate share moved, we would be inventing outages we cannot see."""

def test_outages_only_reduce_legs_the_source_covers():
    """An outage on a leg absent from `outages` must not silently apply
    to the whole basin."""
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement `pricing/net_exports/src/capacity.py`**

`IN_SERVICE` carries, with a source note per row: Gulf Coast Express 2019-09 (+2.0), Permian Highway 2021-01 (+2.1), Whistler 2021-07 (+2.0), Whistler expansion 2023-09 (+0.5), Permian Highway expansion 2023-12 (+0.55), Matterhorn Express 2024-10 (+2.5). Anchor the series on the drop month and walk backwards by the steps, so the level is measured and only the *changes* are assumed.

- [ ] **Step 4: Run to verify they pass**
- [ ] **Step 5: Report** the monthly capacity series over 2023-10 → 2026-10 and the share of total capacity that is observable via EBB.
- [ ] **Step 6: Commit**

---

### Task 5: EBB scrapers — exploratory, not load-bearing

**Files:**
- Create: `pricing/net_exports/src/ebb.py`
- Test: `pricing/net_exports/tests/test_ebb.py`

**Interfaces:**
- Consumes: nothing from earlier tasks
- Produces: `available_capacity(pipeline, start, end) -> pd.DataFrame` with columns `(pipeline, point, as_of, available_bcf_d, design_bcf_d)`, for `pipeline in {"el_paso", "transwestern"}`. Returns an empty frame with the right columns when a board is unreachable — **it must never raise into the capacity series.**

- [ ] **Step 1: Write the failing tests**

```python
def test_an_unreachable_board_returns_empty_not_an_exception():
    """Capacity must work without EBB. A scraper that raises would make an
    exploratory source load-bearing."""
    assert list(available_capacity("el_paso", ..., session=_refusing()).columns) == [...]

def test_a_layout_change_is_loud_rather_than_a_short_panel():
    """A partial parse that silently returns three months instead of three
    years is the defect that has bitten this repo twice."""
    with pytest.raises(ValueError, match="layout"):
        _parse(TRUNCATED_FIXTURE)
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement `pricing/net_exports/src/ebb.py`**

Keyless `urllib` with timeout and retry, following `pricing/net-storage/src/fetch.py`'s existing pattern. Cache under a git-ignored `data_cache/`, keyed on `(url, date)`.

- [ ] **Step 4: Run to verify they pass**
- [ ] **Step 5: Report what the boards actually give** — history length, points available, whether operationally-available capacity is posted at the Permian receipt points, and the share of the 22–27% interstate flow actually covered. **This is a findings report, not a success claim.** If the boards do not post usable history, say so plainly and stop; Task 6 works without it.
- [ ] **Step 6: Commit**

---

### Task 6: The dispatch, the contract and the sidecar

**Files:**
- Create: `pricing/net_exports/src/forecast.py`
- Modify: `pricing/balance.py` (report both export numbers), `pricing/contract.py` (`MAGNITUDE` band)
- Test: `pricing/net_exports/tests/test_forecast.py`, `pricing/tests/test_balance.py`

**Interfaces:**
- Consumes: `capacity.monthly`, `capacity.daily`, `nagf.load_balance`, `supply.fetch.dry_series`
- Produces:
  - `dispatch(supply_dry, local_demand, net_storage, capacity) -> pd.DataFrame` with columns `(wants_to_leave, capacity, net_exports, constrained_volume, binding)`
  - `to_contract(dispatch, today) -> pd.DataFrame` — component `NetExports`, nine scenarios, the shared schema
  - `sidecar(dispatch, daily_capacity) -> pd.DataFrame` — capacity, constrained volume, binding days per month
  - `pricing/contract.py`: `MAGNITUDE["NetExports"] = (0.0, 30.0)`

- [ ] **Step 1: Write the failing tests**

```python
def test_net_exports_is_clipped_at_capacity_not_a_free_residual():
    """The whole point. An unbounded residual sets constrained_volume to
    zero by construction and destroys the price signal."""
    d = dispatch(supply_dry=28.0, local_demand=1.8, net_storage=0.0, capacity=25.0)
    assert d.net_exports == 25.0 and d.constrained_volume == pytest.approx(1.2)

def test_slack_capacity_leaves_no_constrained_volume():
    d = dispatch(supply_dry=22.0, local_demand=1.8, net_storage=0.0, capacity=25.0)
    assert d.constrained_volume == 0.0 and not d.binding

def test_curtailment_is_a_tail_term_not_the_first_response():
    """Shut-in is the last resort: price collapses first. On the 35-month
    reconstruction, curtailment is zero in every month."""

def test_the_balance_reports_both_export_numbers_and_their_gap():
    """balance.py already computes implied_exports. A NetExports component
    makes a second number for one quantity; neither may win silently."""
    a = assemble([...])
    assert {"implied_exports", "NetExports", "net_exports_discrepancy"} <= set(a.columns)

def test_net_exports_is_not_added_to_required_components():
    """Existing runs without the component must still assemble."""
    assert "NetExports" not in balance.REQUIRED_COMPONENTS

def test_a_magnitude_band_now_exists_so_a_bad_value_cannot_pass():
    """contract.validate skips unknown components entirely -- a 100x error
    assembled with no error before this."""
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement the dispatch, the contract output and the sidecar; add the `MAGNITUDE` band and the balance's dual reporting**

`to_contract` fills the nine scenarios from the dispatch run at each component's own scenario, so a `high_production` supply case produces more constrained volume rather than more exports once capacity binds. Keep `bom` honest: record in `method` that it is filled from the first forward month, as the other components do.

- [ ] **Step 4: Run to verify they pass, then both suites**

Run: `cd pricing/net_exports && .venv/bin/python -m pytest tests/ -q` and `cd pricing && ./net-exports/.venv/bin/python -m pytest tests/ -q`

- [ ] **Step 5: Report** the six forecast months' `net_exports`, `constrained_volume` and `binding`, and the discrepancy against `implied_exports`.
- [ ] **Step 6: Commit**

---

### Task 7: Reconciliation gate, directional check, README

**Files:**
- Create: `pricing/net_exports/README.md`
- Modify: `pricing/net_exports/src/forecast.py` (`summary.json`)
- Test: `pricing/net_exports/tests/test_reconcile.py`

**Interfaces:**
- Consumes: everything above
- Produces: `reconcile(dispatch, nagf_frame) -> dict` with `gap_bcf_d`, `gap_share`, `tolerance`, `passes`; and `binding_hit_rate(dispatch, basis) -> dict`

- [ ] **Step 1: Write the failing tests**

```python
def test_the_reconciliation_tolerance_is_nagfs_own_residual():
    """The reference data does not balance: +1.758 Bcf/d, 8.0% of supply.
    A tighter tolerance than the source supports manufactures failures."""
    assert reconcile(...)["tolerance"] == pytest.approx(0.080, abs=0.001)

def test_the_dry_basis_balance_closes_within_that_tolerance():
    """Dry supply 23.745 - demand 1.79 - storage = 22.03 implied, against
    NAGF 19.471 / 0.927 = 20.99 dry-equivalent. Gap 4.9%."""
    assert reconcile(...)["gap_share"] < 0.080

def test_the_binding_indicator_fires_in_the_spring_2026_collapse():
    """Basis hit -5.74 in 2026-04 and -5.51 in 2026-05. An indicator that
    never fires there means the capacity series is wrong."""
    hits = binding_hit_rate(...)
    assert hits["worst_basis_months_flagged"] >= 1

def test_validated_stays_false():
    """23 days of truth cannot validate a six-month forecast."""
    assert json.loads(...)["validated"] is False
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement `reconcile` and `binding_hit_rate`, and write the README**

The README states: what the component is (dispatch, not residual, and why a residual destroys the signal); the two factors and which one the balance uses; the footprint caveat on `DRY_FACTOR`; that the feed is manual and goes stale loudly; that 73% of capacity is unobservable and held constant; NAGF's own 8% residual and that "Other Intrastate" is suspiciously flat; and that `validated` is false permanently with the reconciliation gate in its place.

- [ ] **Step 4: Run to verify they pass, then every suite in `pricing/`**

- [ ] **Step 5: Report the directional check honestly.** 35 monthly observations, no holdout, and the regression that already failed: headroom → basis R² 0.029 (p 0.33), while a spring dummy alone explains R² 0.388 of detrended basis. If the binding indicator does not beat that dummy, say so — the finding is that the seasonal model is the better one, and that is a result, not a failure.

- [ ] **Step 6: Commit**

---

## Self-review notes

- **Spec coverage:** all ten design decisions map to a task — 1→T3/T6, 2→T2, 3→T3, 4→T5, 5→T1, 6→T4/T6, 7→T6, 8→T6 (stops at constrained volume), 9→T4, 10→T6 (aggregate excess).
- **Not covered, deliberately:** the price mapping from constrained volume to $/MMBtu (pricing model's, per decision 8); joint storage/exports optimisation (decision: decoupled); the intrastate 73% outage blind spot (no free source exists).
- **The honest risk:** the mechanism this component exists to feed — constrained volume driving basis — has never been shown to work. The monthly test failed and the daily test depends on Task 5 finding usable EBB history. If both fail, the component still delivers a measured exports level, a reconciliation gate that would have caught the 30% supply error, and a capacity series. That is worth building regardless, and Task 7 Step 5 is where we say so plainly rather than quietly shipping a mechanism we could not demonstrate.
