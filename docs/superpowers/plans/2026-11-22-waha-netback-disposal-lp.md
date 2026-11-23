the # Waha Netback (disposal LP) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new `pricing/waha_netback/` component that prices Waha by solving a gas **disposal** LP over the real forecast quantities, and a repaired `pricing/waha_price/` that consumes the same inputs so the two are a fair head-to-head.

**Architecture:** Permian associated gas arrives whether anyone wants it. Each disposal option — pipeline route, local burn, storage, flare, shut-in — is a merit-order rung ranked by **netback** = destination price − variable tariff. Fill rungs cheapest-first against what must leave the basin; **the dual on the balance constraint is the Waha price**. Each of the nine contract scenarios is priced from *its own* supply/demand/storage inputs, so `high_production` price comes from `high_production` quantities rather than a synthetic shift.

**Tech Stack:** Python, numpy, pandas, **amplpy + HiGHS**, matplotlib. One shared project venv.

**Spec:** This document's **Measured Facts** and **Design Decisions**. Settled in the 2026-11-22 grilling session; every number was measured or sourced, none estimated. Secondary reading: `pricing/net_exports/README.md`, `pricing/waha_price/README.md`, `pricing/README.md`.

---

## Global Constraints

- **One shared venv for the whole project**, at the repo root, carrying `amplpy` + HiGHS. This supersedes the self-contained-component rule, which was about *pushable folders*, not about installing a solver five times.
- **Scenario-consistent pricing, both components.** The price for scenario *s* is computed from scenario *s*'s supply, local demand and net storage. No synthetic shifts. `publish.PRODUCTION_SCENARIO_BCF_D` and `WEATHER_SCENARIO_BCF_D` are **deleted**, not re-tuned.
- **No quantity another component publishes may be hard-coded.** `LOCAL_DEMAND_BCF_D = 1.8` is the defect this plan exists to remove; Task 2 adds a test that forbids the whole class.
- **Both components emit the identical nine-scenario contract** so they are drop-in replaceable.
- **`validated: false`** on the new component until its gate is measured. There is **no pre-committed pass/fail criterion** — report the metrics and let the reader decide.
- **The metric set is the old model's, exactly**: ME (bias), MAE, MedAE, MSE, RMSE, max|e|, correlation, R², 90%-band coverage, direction accuracy, and RMSE skill vs persistence / seasonal naive / expanding mean / flat line.
- **Two targets, both reported**: the settlement index (headline) and mean-of-daily beside it.
- Network-touching tests carry a `network` marker, excluded by default.

## Measured Facts

**Settlement identity, verified against the contract spec.** ICE Waha Basis Future and the CFTC filing: Floating Price A = Platts Inside FERC Waha; Floating Price B = NYMEX Henry Hub final settlement. So `waha_index = basis_settle + hh_settle` is an identity. Independently corroborated by a bidweek proxy (last 5 business days of the prior month): **corr 0.936, median diff $0.34**, and — unlike mean-of-daily — it carries no negative-day bias (**+0.072** vs **−0.253**).

**Mean-of-daily, the old model's target, was wrong**: mean |error| **$0.91**, max **$3.50** (2026-02: index +1.94 vs daily-mean −1.55), and it flips sign in 2026-06.

**Destination split of the 25.254 Bcf/d measured capacity** (NAGF `Origin_Dest`, 23 complete days):

| group | legs | Bcf/d | price |
|---|---|---:|---|
| Gulf Coast | PHP, Matterhorn, Whistler, GCX | **9.570** | HSC / Katy |
| Desert Southwest | El Paso ×2, Transwestern | **3.399** | El Paso San Juan |
| Mexico | Roadrunner+Comanche, TransPecos, El Paso | 4.056 | none — Waha-indexed |
| Mid-Continent | NGPL, Northern Natural, El Paso, Transwestern | 1.628 | none |
| Unspecified | "Other Intrastate Pipelines" | 6.601 | none — NAGF says `***Unspecified***` |

**Prices held** (`pricing/waha_price/data/`): `fbwam` Waha, `fbhsm` HSC, `fbktm` Katy, `fbsjm` San Juan — 72 delivery months each, 2012→2026 history; `bhscm` HSC Amerex 72; `ngz` Henry Hub 47, 2009→2026. Cross-validated: Waha fair-value vs Amerex **corr 0.982, mean diff $0.0104**; HSC fair-value vs Amerex **corr 0.997, diff $0.006**; HSC vs Katy settle **−0.455 vs −0.453**.
- **Data defect:** BWAHM is corrupt on **2022-11-11** (−$13.3 across every delivery month simultaneously), plus 2022-11-30 and 2022-12-29. **25 bad observations of 7,831 (0.3%)**; correlation vs fair value recovers 0.900 → 0.961 once filtered.
- **`FFSJM` is the FIXED outright price, `FBSJM` is the basis.** One letter apart. Use `FBSJM`.

**The Waha−HSC spread, the quantity the LP exists to explain** (60 delivery months): slackest **+0.14 / −0.02 / −0.09**, median −1.26, widest **−7.82** (2026-05). Transport cost and scarcity rent, cleanly separated.

**Tariffs, live-fetched and parse-validated.** Transwestern ITS-1 East-of-Thoreau → California **$0.0245/Dth + 2.53% fuel**; EPNG IT-1 Texas 0.0077 / 2.49%, Production Area 0.0029 / 0.41%. FERC caps IT at the 100% load-factor firm rate, so `IT_ceiling = reservation + usage` — all 11 comparable routes reproduce to the cent. **Only the usage component belongs in the objective; the reservation charge is sunk.**

**Flaring.** Permian flared+vented **0.252 Bcf/d mean, 0.323 max** (17 months, RRC Tables 4/5); District 08 is ¾; casinghead is 87%. **≈1% of takeaway** — the cushion between full pipes and shut-in is 1.3% of capacity, which is why the price falls off a cliff rather than drifting. Rule 32 is a **$375 flat fee** (→$0.001–0.042/Mcf) and flared casinghead gas is **severance-exempt** (0% vs 7.5%). Fee acreage costs $0; **University Lands Form 51** prices non-sales volumes at a **$1.50/Mcf floor** → **≥$0.375/Mcf** at 25% royalty. Rule 32's legal ceiling is per-permit and **not public**.

**Shut-in floor.** Operator realised oil is **96–99% of WTI Cushing** (FANG 97.9%, PR 98.0%, CTRA 98.4%, MTDR 99.4%; EIA Texas first-purchase 98.4%). Netback form `(WTI_Midland − 2.00) × (1 − 0.052) − 0.50` → ratio **0.912** at $66. At NRI **0.77** the floor is **−$9.95/MMBtu**; at working interest **−$12.92**. The worst Waha daily print, **−$9.52**, sits ~40¢ above the NRI floor.

**Maintenance sources.** Transwestern planned-service-outage notices: keyless CSV, history confirmed 2022→2026; magnitudes are free text in notice bodies. **EPNG notices are a plain GET** — `pipeline2.kindermorgan.com/Notices/Notices.aspx?type=P&code=EPNG`, list trailing ~90 days, history reachable by `NoticeDetail.aspx?...&notc_nbr=N` ID walk — and the payload is a per-day **Maintenance Calendar** with a literal "Permian Virtual Segment" (May-2024: `KEYST ST` 703→43, `L2000` 608→0). **Schema differs between 2024 and 2026.** KM's portal **silently falls back to Tennessee Gas Pipeline on an invalid code**. Whistler and Matterhorn publish nothing; GCX/PHP pages exist but are empty.
- **EPNG + Transwestern is 4.9 of 25.254 Bcf/d.** The 9.57 Bcf/d Gulf Coast swing capacity has **no public maintenance source**, so maintenance cannot be shown to explain the ~3 Bcf/d spring gap.

**Component history.** Supply (STEO) and NetStorage (RRC G-3) are **observed with genuine point-in-time** (`release_metadata`, `published_at`). R/C/I/FieldUse history is a pure transformation of EIA deliveries — no fit to leak, latest vintage only. PowerBurn's selection is leak-free and `history_for(today=)` truncates, but **`observed_burn_scale ≈ 0.815` is calibrated on `CALIBRATION_YEAR = 2025` and applied to every period** — that one scalar is the only hard contamination.

**The old model, as it stands** (scored against the wrong target): MAE $2.34, RMSE $3.24, bias +$1.38, correlation **+0.06**, R² **−0.41**, coverage 0.69, direction 0.59. A flat line at its own mean scores **$2.26** and beats it.

## Design Decisions

1. **New component, not a rewrite.** `pricing/waha_netback/` is a competitor to `pricing/waha_price/`; both ship, both emit the same contract, the reader picks. Deleting the only baseline on day one loses the comparison.
2. **The merit order is on the DISPOSAL side.** This is what makes the dual well-defined without well-level marginal costs: routes differ by netback, so they sort, and the marginal rung sets the price. The earlier objection that "the dual is 0 or unbounded" was wrong because it looked for a stack on the supply side.
3. **Price each scenario from its own quantities.** The fan's width is then inherited from the components' published disagreement rather than invented. **Expect a narrower band than the old model's $3.82 — that is the point, not a regression.**
4. **Mexico, Mid-Continent and Other Intrastate collapse into one residual rung** whose netback is fitted from slack months. Mexico is Waha-indexed so it carries no independent information; Other Intrastate has no destination even in the vendor's own data and is flagged in our code as probably a balancing plug.
5. **NRI, not working interest.** The operator forgoes their net share when shutting in, and stops paying royalty. `NET_REVENUE_INTEREST` is its own named constant so it cannot silently merge with the netback ratio.
6. **Implied capacity is a reported diagnostic, never an input.** Nothing feeds back into the forecast. It exists to say "to explain May 2026, Gulf Coast capacity must have been X below nameplate" — the only read available on the 76.5% nobody publishes.
7. **Solve with AMPL/HiGHS even though one node sorts.** A greedy sort gives the identical answer today, but the dual must come from the solver so that adding interior nodes later is a model change and not a rewrite.
8. **No pre-committed winning criterion.** Report the metric set; the reader decides.

## Known Limits To Carry Into The README

- Maintenance covers **19%** of capacity. The Gulf Coast swing route is invisible, so the model will under-tighten in spring and the residual is reported rather than explained away.
- The flare ceiling is the **observed max**, a revealed lower bound; Rule 32's legal ceiling is per-permit and not public.
- `observed_burn_scale` is one in-sample 2025 scalar applied to every backtest period.
- R/C/I/FieldUse always read the latest EIA vintage.
- The residual rung's netback is fitted, not observed.

## Review Focus

1. **A scenario priced from the wrong scenario's quantities** — the defect this plan exists to remove. Task 4 tests that `high_production` price derives from `high_production` supply, and that no synthetic shift constant survives anywhere.
2. **A hard-coded quantity that a component publishes** — the `1.8` class. Task 2 adds a repo-wide test that fails on any such constant.
3. **The corrupt BWAHM dates leaking into a fit** — 2022-11-11 is −$13.3 across the curve. Task 3 tests that loading filters it and names what it dropped.
4. **`FFSJM` used where `FBSJM` was meant** — outright vs basis, one letter apart, silently wrong netback. Task 5 tests the San Juan leg is negative-signed basis.
5. **An empty maintenance fetch read as "no outage"** — would overstate capacity and under-predict tightness. Task 6 tests that an unreachable source warns and is recorded, never returning a silent zero, and that a KM fallback to Tennessee Gas Pipeline raises.

---

## File Structure

| file | responsibility |
|---|---|
| `pricing/history.py` | shared: observed monthly balance history, per component, with provenance flags |
| `pricing/waha_price/src/publish.py` | **modify**: read real inputs per scenario; delete the two shift constants |
| `pricing/waha_price/src/congestion.py` | **modify**: delete `LOCAL_DEMAND_BCF_D`, take local demand as an argument |
| `pricing/net_exports/src/ebb.py` | **modify**: narrow the El Paso UNREACHABLE claim |
| `pricing/net_exports/src/maintenance.py` | EPNG maintenance calendars + Transwestern PSO notices |
| `pricing/waha_netback/src/stack.py` | the disposal rungs: routes, netbacks, tariffs, flare, shut-in floor |
| `pricing/waha_netback/src/lp.py` | AMPL model + solve + dual extraction |
| `pricing/waha_netback/src/publish.py` | scenario-consistent pricing, contract rows, paths, chart, summary |
| `pricing/waha_netback/src/compare.py` | the metric set, both targets, head-to-head against `waha_price` |
| `pricing/waha_netback/model/disposal.mod` | the AMPL model text |

---

### Task 1: Shared project venv with AMPL

**Files:**
- Create: `requirements.txt` (repo root), `.venv/` (gitignored)
- Test: `pricing/waha_netback/tests/test_solver.py`

**Interfaces:**
- Produces: a root `.venv` carrying `amplpy`, HiGHS, numpy, pandas, matplotlib, openpyxl, scipy, pytest

- [ ] **Step 1: Write the failing test**

```python
def test_the_solver_is_installed_and_returns_a_dual():
    """A trivial LP whose dual is known by hand: maximise 3x subject to
    x <= 10. The dual on the capacity constraint is 3, and a solver that
    cannot return it is useless to this component."""
    from amplpy import AMPL
    ampl = AMPL(); ampl.option["solver"] = "highs"
    ampl.eval("var x >= 0; maximize obj: 3*x; subject to cap: x <= 10;")
    ampl.solve()
    assert ampl.get_variable("x").value() == pytest.approx(10.0)
    assert ampl.get_constraint("cap").dual() == pytest.approx(3.0)
```

- [ ] **Step 2: Run to verify it fails** — `ModuleNotFoundError: amplpy`
- [ ] **Step 3: Create the root venv and `requirements.txt`**

`python3 -m venv .venv`, install, then `python -m amplpy.modules install highs`. Mirror the package set already in `pricing/net-storage/requirements.txt` for the overlapping entries.

- [ ] **Step 4: Run to verify it passes**
- [ ] **Step 5: Commit**

---

### Task 2: Shared observed balance history

**Files:**
- Create: `pricing/history.py`, `pricing/tests/test_history.py`

**Interfaces:**
- Produces: `monthly_balance(start, end, *, as_of=None) -> pd.DataFrame` with columns `month, supply_dry, local_demand, net_storage, power_burn, rci_fielduse` and a `provenance` dict on `.attrs` naming each column `observed` or `reconstructed`; `contaminated_inputs() -> list[str]`

- [ ] **Step 1: Write the failing tests**

```python
def test_the_balance_covers_the_price_panel():
    b = monthly_balance("2022-01", "2026-08")
    assert len(b) == 56

def test_every_column_declares_its_provenance():
    """PowerBurn is reconstructed from one calibration year; the other
    three are observed. A panel that does not say which is which invites
    the reader to trust all four equally."""
    b = monthly_balance("2022-01", "2026-08")
    assert b.attrs["provenance"]["power_burn"] == "reconstructed"
    assert b.attrs["provenance"]["supply_dry"] == "observed"
    assert b.attrs["provenance"]["net_storage"] == "observed"

def test_the_one_contaminated_scalar_is_named():
    """observed_burn_scale is fitted on CALIBRATION_YEAR=2025 and applied
    to every period. One declared scalar, not a hidden refit."""
    assert "observed_burn_scale" in " ".join(contaminated_inputs())

def test_point_in_time_uses_the_vintage_available_then():
    """Supply and NetStorage support it; a 2024 as_of must not see a 2026
    STEO revision."""
    early = monthly_balance("2024-01", "2024-06", as_of=date(2024, 7, 1))
    late = monthly_balance("2024-01", "2024-06")
    assert not early.supply_dry.equals(late.supply_dry)

def test_no_component_quantity_is_hard_coded_anywhere():
    """THE defect this plan exists to remove: waha_price hard-coded local
    demand at 1.8 while the demand component published it. Scans every
    pricing module for a float constant whose name matches a contract
    component, and fails naming the file and line."""
    offenders = scan_for_hardcoded_component_quantities(Path("pricing"))
    assert offenders == [], offenders
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement `pricing/history.py`**

Supply from `supply.fetch.steo_series` + `release_metadata`; net storage from `net-storage`'s `benchmarks.aggregate_inventory(...).diff()` with `published_by` for point-in-time; R/C/I/FieldUse from `model/permian/history.py::history()`; power burn from `power.forecast.texas_burn_bcfd` replayed on `history_for("archive")`. The hyphen in `net-storage` blocks a plain import — spec-load by path as `congestion.py` already does.

`scan_for_hardcoded_component_quantities` walks the AST for module-level float assignments whose name contains a `contract.MAGNITUDE` key (case-insensitive, underscores stripped) in a module that does not also read a contract CSV.

- [ ] **Step 4: Run to verify they pass.** The hard-coded-quantity test will fail on `waha_price`; that is Task 3's job. Mark it `xfail(strict=True)` with the reason, and Task 3 removes the marker.
- [ ] **Step 5: Commit**

---

### Task 3: Repair `waha_price` into a fair baseline

**Files:**
- Modify: `pricing/waha_price/src/congestion.py` (delete `LOCAL_DEMAND_BCF_D`), `pricing/waha_price/src/publish.py` (delete `PRODUCTION_SCENARIO_BCF_D`, `WEATHER_SCENARIO_BCF_D`)
- Modify: `pricing/tests/test_history.py` (remove the xfail)
- Test: `pricing/waha_price/tests/test_publish.py`, `tests/test_congestion.py`

**Interfaces:**
- Consumes: `history.monthly_balance` (Task 2)
- Produces: `congestion.monthly_panel(..., local_demand: pd.Series)` — no default

- [ ] **Step 1: Write the failing tests**

```python
def test_local_demand_is_an_argument_not_a_constant():
    import congestion
    assert not hasattr(congestion, "LOCAL_DEMAND_BCF_D")
    assert "local_demand" in inspect.signature(congestion.monthly_panel).parameters

def test_the_scenario_shift_constants_are_gone():
    """Scenarios came from fixture magnitudes of 0.80 and 0.35 rather than
    from what the components publish."""
    import publish
    assert not hasattr(publish, "PRODUCTION_SCENARIO_BCF_D")
    assert not hasattr(publish, "WEATHER_SCENARIO_BCF_D")

def test_high_production_price_derives_from_high_production_supply():
    frame = publish.scenario_frame(...)
    assert frame.loc["high_production", "supply_dry"] > frame.loc["base", "supply_dry"]

def test_seasonal_local_demand_moves_utilisation():
    """A flat 1.8 discarded the seasonal swing in exactly the months the
    model failed."""
    p = congestion.monthly_panel(local_demand=history.monthly_balance(...).local_demand)
    assert p.util.std() > 0
    assert p.local_demand.nunique() > 1
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Thread real inputs through both modules**

`monthly_panel` takes `local_demand` and `net_storage` Series. `publish` reads all four components' contract CSVs via `balance.assemble` for the forward path and `history.monthly_balance` for the panel, and builds each scenario from that scenario's own rows.

- [ ] **Step 4: Run every `waha_price` test, then the shared suite**
- [ ] **Step 5: Re-measure and commit**

Re-run the old model's full metric set against **both** targets and record the numbers in `summary.json` under `baseline_rescored`, beside the originals. Expect them to move; the point is a fair baseline, not a flattering one.

---

### Task 4: Narrow the El Paso claim and scrape maintenance

**Files:**
- Modify: `pricing/net_exports/src/ebb.py` (the `UNREACHABLE` entry for `el_paso`)
- Create: `pricing/net_exports/src/maintenance.py`, `tests/test_maintenance.py`

**Interfaces:**
- Produces: `planned_outages(pipeline, start, end, *, fetch=None, cache=None) -> pd.DataFrame` with columns `pipeline, notice_id, posted, effective_start, effective_end, location, base_capacity_mdth, reduced_capacity_mdth, source_url`, plus `frame.attrs["skipped"]`; `derate_bcf_d(frame, month) -> float`

- [ ] **Step 1: Write the failing tests**

```python
def test_the_el_paso_unreachable_claim_names_only_the_capacity_page():
    """ebb.py says El Paso is unreachable. True of Capacity/OpAvailPoint.aspx,
    FALSE of the notices module, which is a plain GET serving per-day
    maintenance calendars -- the richest Permian outage source found."""
    import ebb
    assert "OpAvailPoint" in ebb.UNREACHABLE["el_paso"]
    assert "notice" in ebb.UNREACHABLE["el_paso"].lower()

def test_a_kinder_morgan_fallback_to_the_wrong_pipeline_raises():
    """An invalid code silently serves TENNESSEE GAS PIPELINE. A scraper
    that trusts the code would attribute another system's outages to EPNG."""
    with pytest.raises(ValueError, match="TENNESSEE|unexpected TSP"):
        planned_outages("epng", ..., fetch=lambda u: TGP_FIXTURE)

def test_the_2024_and_2026_calendar_layouts_both_parse():
    """2024 is Location | Base Capacity | <days>; 2026 adds Seg Area,
    Seg Nbr, Flow Dir. A parser that assumes one silently misreads the other."""
    assert len(planned_outages("epng", ..., fetch=lambda u: CAL_2024)) > 0
    assert len(planned_outages("epng", ..., fetch=lambda u: CAL_2026)) > 0

def test_a_known_permian_derate_is_recovered():
    """May-2024 notice 621458: KEYST ST 703 -> 43 MDth/d."""
    f = planned_outages("epng", ..., fetch=lambda u: CAL_2024)
    row = f[f.location.str.contains("KEYST")].iloc[0]
    assert row.base_capacity_mdth == 703 and row.reduced_capacity_mdth == 43

def test_an_unreachable_source_warns_and_never_returns_a_silent_zero():
    with pytest.warns(UserWarning, match="skipped"):
        f = planned_outages("epng", ..., fetch=_refusing())
    assert f.empty and len(f.attrs["skipped"]) > 0
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement**

Transwestern: the keyless CSV at `/ipost/notice/planned-service-outage?asset=TW&EffBeginDt=...&f=csv`. EPNG: list at `Notices.aspx?type=P&code=EPNG`, bodies at `NoticeDetail.aspx?code=EPNG&notc_nbr=N`, parsing the Maintenance Calendar table with a branch per layout. Follow `ebb.py`'s failure discipline exactly — never raise into a model, record every skip, warn when nothing loaded, cache under a gitignored path keyed on `(pipeline, notice_id)`.

- [ ] **Step 4: Run tests, then one live `network`-marked fetch of each pipeline**
- [ ] **Step 5: Commit**

---

### Task 5: The disposal stack

**Files:**
- Create: `pricing/waha_netback/src/stack.py`, `tests/test_stack.py`

**Interfaces:**
- Consumes: `net_exports.capacity`, `net_exports.tariffs`, `net_exports.maintenance` (Task 4), `waha_price.floor`
- Produces: `RUNGS` (ordered route metadata), `netbacks(month, prices, *, available_capacity) -> pd.DataFrame[rung, netback_usd_mmbtu, capacity_bcf_d]`; constants `NET_REVENUE_INTEREST = 0.77`, `OIL_FLAT_DEDUCT_USD_BBL = 2.00`, `SEVERANCE_RATE = 0.052`, `OIL_VARIABLE_DEDUCT_USD_BBL = 0.50`, `FLARE_COST_USD_MCF`, `GULF_COAST_BCF_D = 9.570`, `DSW_BCF_D = 3.399`, `RESIDUAL_BCF_D = 12.285`

- [ ] **Step 1: Write the failing tests**

```python
def test_the_san_juan_leg_uses_basis_not_the_fixed_price():
    """FBSJM is basis (negative); FFSJM is the fixed outright price. One
    letter apart, and the wrong one inverts the DSW netback."""
    n = netbacks("2026-05", prices, available_capacity=cap)
    assert n.loc["dsw", "netback_usd_mmbtu"] < prices["hh"]

def test_the_shut_in_floor_uses_net_revenue_interest():
    """The operator forgoes their NET share and stops paying royalty.
    WI gives -12.92, NRI gives -9.95, and the worst print was -9.52."""
    assert shut_in_netback(wti_midland=66.0) == pytest.approx(-9.95, abs=0.15)

def test_nri_and_the_netback_ratio_are_separate_constants():
    """So they cannot silently merge into one fudge factor."""
    assert stack.NET_REVENUE_INTEREST == 0.77
    assert "NET_REVENUE_INTEREST" not in inspect.getsource(stack.oil_netback)

def test_only_the_usage_component_of_the_tariff_enters_the_netback():
    """The reservation charge is sunk -- it is paid whether or not gas
    flows, so including it would wrongly demote a route."""
    assert netbacks(...).attrs["tariff_basis"] == "usage_plus_fuel"

def test_rungs_sort_descending_by_netback():
    n = netbacks("2026-05", prices, available_capacity=cap)
    assert list(n.netback_usd_mmbtu) == sorted(n.netback_usd_mmbtu, reverse=True)

def test_the_capacities_sum_to_the_measured_total():
    assert GULF_COAST_BCF_D + DSW_BCF_D + RESIDUAL_BCF_D == pytest.approx(25.254, abs=0.01)

def test_maintenance_reduces_available_capacity_only_where_observed():
    """19% of capacity has a maintenance source. A derate may never be
    applied to a leg with no source -- that would invent an observation."""
    with pytest.raises(ValueError, match="no maintenance source"):
        netbacks(..., available_capacity={"gulf": -1.0})
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement**

`oil_netback(wti_midland) = (wti_midland - OIL_FLAT_DEDUCT) * (1 - SEVERANCE_RATE) - OIL_VARIABLE_DEDUCT`; `shut_in_netback = -(oil_netback * NET_REVENUE_INTEREST / GOR) / MMBTU_PER_MCF` reusing `waha_price.floor.gor()`. Flare rung at `-FLARE_COST_USD_MCF` capped at the observed max 0.3228. Residual rung's netback fitted from the slack-month Waha−HSC spread, as a named function with the fit window recorded.

- [ ] **Step 4: Run to verify they pass**
- [ ] **Step 5: Commit**

---

### Task 6: The LP and its dual

**Files:**
- Create: `pricing/waha_netback/model/disposal.mod`, `src/lp.py`, `tests/test_lp.py`

**Interfaces:**
- Consumes: `stack.netbacks` (Task 5)
- Produces: `solve(must_leave, rungs) -> dict` with `dual_usd_mmbtu`, `marginal_rung`, `allocation`, `binding`

- [ ] **Step 1: Write the failing tests**

```python
def test_the_dual_equals_the_marginal_rungs_netback():
    """The whole model in one assertion: the price is what the last Mcf
    earns."""
    r = solve(must_leave=12.0, rungs=[("gulf", 2.0, 9.57), ("dsw", 1.0, 3.4)])
    assert r["marginal_rung"] == "dsw"
    assert r["dual_usd_mmbtu"] == pytest.approx(1.0)

def test_slack_capacity_prices_at_the_cheapest_route():
    r = solve(must_leave=5.0, rungs=[("gulf", 2.0, 9.57), ("dsw", 1.0, 3.4)])
    assert r["marginal_rung"] == "gulf" and not r["binding"]

def test_exhausting_the_pipes_drops_the_price_to_the_flare_rung():
    """The cliff: flaring is 1.3% of capacity, so there is almost nothing
    between full pipes and shut-in."""
    r = solve(must_leave=13.2, rungs=[("gulf", 2.0, 9.57), ("dsw", 1.0, 3.4), ("flare", 0.0, 0.323)])
    assert r["marginal_rung"] == "flare" and r["dual_usd_mmbtu"] == pytest.approx(0.0)

def test_the_dual_never_falls_below_the_shut_in_floor():
    r = solve(must_leave=30.0, rungs=[..., ("shutin", -9.95, 1e6)])
    assert r["dual_usd_mmbtu"] >= -9.95 - 1e-9

def test_the_solver_matches_a_greedy_sort():
    """One node and parallel routes sort by hand. AMPL is here so adding
    interior nodes later is a model change, not a rewrite -- it must agree
    with the hand answer today."""
    assert solve(...)["dual_usd_mmbtu"] == pytest.approx(greedy_dual(...))
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Write `disposal.mod` and the amplpy driver**

`maximize Σ netback[r] * q[r]` subject to `Σ q[r] = must_leave` (the dual) and `q[r] <= capacity[r]`. Follow `pricing/net-storage/src/solve.py` for the amplpy pattern and `OutputHandler` suppression. Solve to optimality, not to a gap.

- [ ] **Step 4: Run to verify they pass**
- [ ] **Step 5: Commit**

---

### Task 7: Scenario-consistent pricing and the contract

**Files:**
- Create: `pricing/waha_netback/src/publish.py`, `tests/test_publish.py`
- Modify: `pricing/contract.py` (`MAGNITUDE` entries for the new component)

**Interfaces:**
- Consumes: `lp.solve` (Task 6), `history.monthly_balance` (Task 2), `balance.assemble`
- Produces: `scenario_frame`, `to_contract(frame, today, source_vintage)`, `paths_frame`, `chart`, `write_summary`, `run`

- [ ] **Step 1: Write the failing tests**

```python
def test_each_scenario_is_priced_from_its_own_quantities():
    """The defect that motivated the rebuild. high_production must enter
    the LP as high_production supply, not base shifted by a constant."""
    f = scenario_frame(...)
    assert f.loc["high_production", "must_leave"] > f.loc["base", "must_leave"]
    assert f.loc["high_production", "price"] != f.loc["base", "price"]

def test_a_warm_winter_sends_more_gas_out_of_the_basin():
    """Warm means less local burn, so MORE must leave against fixed
    takeaway -- the sign that catches people out."""
    f = scenario_frame(...)
    assert f.loc["warm", "must_leave"] > f.loc["cold", "must_leave"]

def test_the_fan_width_is_inherited_not_invented():
    """The old model drew its band from a fitted Beta. This one's spread
    is whatever the components disagree by -- and will be narrower."""
    assert scenario_frame(...).attrs["spread_source"] == "component_scenarios"

def test_the_contract_validates_and_source_vintage_is_the_input_date():
    out = to_contract(frame, date(2026, 11, 22), date(2026, 11, 11))
    contract.validate(out, "WahaNetback")
    assert set(out.source_vintage) == {"2026-11-11"}

def test_the_implied_capacity_diagnostic_never_feeds_the_forecast():
    """A reported measurement, not an input. If it were an input the model
    would fit itself to the answer."""
    body = write_summary(...)
    assert "implied_available_capacity" in body
    assert body["implied_capacity_is_an_input"] is False
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement**

Nine scenarios, each solved independently from its own `balance.assemble` rows. `implied_available_capacity(month, observed_index)` inverts the stack to the capacity that would make the dual match, recorded in `summary.json` only. Add `"WahaNetback": (-20.0, 20.0)` and `"WahaNetbackBasis": (-20.0, 5.0)` to `MAGNITUDE`.

- [ ] **Step 4: Run tests, then the CLI end to end into `runs/forecast`**
- [ ] **Step 5: Commit**

---

### Task 8: The head-to-head

**Files:**
- Create: `pricing/waha_netback/src/compare.py`, `tests/test_compare.py`, `README.md`

**Interfaces:**
- Consumes: everything above, plus `waha_price`'s rescored baseline (Task 3)
- Produces: `settlement_index(months) -> pd.Series`, `targets(months) -> pd.DataFrame`, `metrics(pred, actual, prev) -> dict`, `head_to_head() -> dict`

- [ ] **Step 1: Write the failing tests**

```python
def test_the_settlement_index_is_the_contract_identity_not_a_daily_mean():
    """ICE spec: Floating A = Inside FERC Waha, Floating B = NYMEX HH
    final settle, so index = basis_settle + hh_settle. Pins that the
    target is that sum and NOT the mean of daily prints -- the wrong
    target the old model was scored against."""
    s = settlement_index(["2026-05"])
    assert s["2026-05"] == pytest.approx(-8.186 + 2.559, abs=0.01)
    assert s["2026-05"] != pytest.approx(daily_mean("2026-05"), abs=0.01)

def test_the_bidweek_proxy_corroborates_the_index():
    """Two independent constructions: corr 0.936, median diff $0.34."""
    t = targets(MONTHS)
    assert t.index_px.corr(t.bidweek) == pytest.approx(0.936, abs=0.03)

def test_mean_of_daily_is_reported_but_not_the_headline():
    t = targets(MONTHS)
    assert (t.index_px - t.daily_mean).abs().mean() == pytest.approx(0.91, abs=0.1)

def test_the_corrupt_bwahm_dates_are_filtered_and_named():
    """2022-11-11 is -$13.3 across every delivery month at once."""
    dropped = targets(MONTHS).attrs["dropped"]
    assert any("2022-11-11" in str(d) for d in dropped)

def test_the_metric_set_matches_the_old_models_exactly():
    m = metrics(pred, actual, prev)
    assert {"me","mae","medae","mse","rmse","max_abs","correlation","r2",
            "coverage","direction","skill_vs_persistence","skill_vs_seasonal",
            "skill_vs_expanding_mean","flat_line_mae"} <= set(m)

def test_both_models_are_scored_on_identical_months_and_targets():
    h = head_to_head()
    assert h["months"] == h["baseline"]["months"] == h["netback"]["months"]
    assert h["verdict_is_precommitted"] is False
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement, then write the README**

The README states: the disposal framing and why the merit order is on the disposal side; that the dual is the price; the NRI floor at −$9.95 and that −$9.52 sat 40¢ above it; that maintenance reaches **19%** of capacity and the Gulf Coast swing route is invisible, so spring will under-tighten; the flare rung at 1.3% and why that produces a cliff; the one contaminated scalar; the residual rung's fitted netback; and the head-to-head table with **no verdict declared**. Match the voice of `pricing/net_exports/README.md`.

- [ ] **Step 4: Run every suite in `pricing/`**
- [ ] **Step 5: Commit**

---

## Self-review notes

- **Spec coverage:** all eight Design Decisions map to a task — 1→T7/T8, 2→T5/T6, 3→T3/T7, 4→T5, 5→T5, 6→T7, 7→T6, 8→T8. Every Known Limit has a README line in T8.
- **Review Focus coverage:** (1)→T7 `test_each_scenario_is_priced_from_its_own_quantities`; (2)→T2 `test_no_component_quantity_is_hard_coded_anywhere`; (3)→T8 `test_the_corrupt_bwahm_dates_are_filtered_and_named`; (4)→T5 `test_the_san_juan_leg_uses_basis_not_the_fixed_price`; (5)→T4 `test_an_unreachable_source_warns_and_never_returns_a_silent_zero` and `test_a_kinder_morgan_fallback_to_the_wrong_pipeline_raises`.
- **Deliberately not covered:** intrastate tariffs (confidentially negotiated — inferred, not sourced); the Gulf Coast maintenance blind spot (no public source exists); Rule 32's legal flare ceiling (per-permit, not public); a Mid-Continent index (never marginal, and pullable later).
- **The honest risk:** the forward model will keep under-tightening in spring, because 9.57 Bcf/d of swing capacity has no maintenance source and no amount of modelling conjures one. The implied-capacity diagnostic measures that gap rather than hiding it, and Task 8 reports it without a verdict. If the netback model loses the head-to-head, that is a result — the old model is being repaired first precisely so the comparison can go either way.
