# Risk / Pricing Integration Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Make `trading/`'s risk model consume the pricing model's nine-scenario Waha forecast instead of its own, and update its assumptions to the desk's real ones.

**Architecture:** `trading/waha_spread_system/src/` runs step00→step08. Steps 05–08 (risk, recommendation, paper ledger, validation) are the deliverable and stay. Steps 03–04 contain a *competing* OLS price forecast and signal builder; the forecast half is deleted and replaced by a bridge that reads our contract CSVs, and the signal half keeps only the trading logic that we do not duplicate.

**Tech Stack:** Python, pandas, numpy. Shared root venv at `.venv`.

**Spec:** This document. Partner decisions are quoted verbatim in Global Constraints.

## Global Constraints

Partner's instructions, verbatim where they settle a question:

- *"For any overlapping parts, like forecasting and signal in risk model, delete risk model's part."*
- *"For any conflict, note that, and follow pricing model and change risk model to follow pricing model."*
- *"Tell me what you changed though."* — every deletion, every conflict and every changed assumption is recorded in `trading/INTEGRATION.md`.
- Size: **100,000 MMBtu per leg**, which is 40 contracts at 2,500 MMBtu.
- Capital: **$10,000,000**.
- Risk appetite: **1% per trade ($100,000)**, **3% portfolio ($300,000)**. Partner agreed to the 0.5–1% / 2–5% framing; these are the midpoints and each is one constant.
- **Remove** `MAX_CONCURRENT_POSITIONS` and `MAX_CONTRACTS_PER_DELIVERY_MONTH` entirely, including their limit checks.
- Costs must be **conservative so the real cost is at or below the assumption ~99% of the time**, because there is no intraday Waha quote to calibrate against.
- `DATA_MODE` stays `"synthetic"` by default. Nothing in this plan silently points the system at live money.

Non-negotiables inherited from the pricing side:

- Never hard-code a number a component publishes. `pricing/hardcoded_quantities.py` scans for it.
- Any figure written into prose must be derived, not typed. This repo has been bitten four times.
- The pricing contract is the authority on shape: `component, period, period_type, scenario, value, node, issued_at, source_vintage, method`, periods `"YYYY-MM"`, nine scenarios in `contract.SCENARIOS`.

## Measured Facts

**The two halves are not connected today.** `grep` for `pricing_output`, `WahaOutright`, `WahaBasis`, `HenryHub` across `trading/` returns zero hits. The risk model reads seven synthetic tables and builds its own forecast from five fundamentals variables (`cdd_observed`, `hdd_observed`, `permian_marketed_prod`, `sc_storage_total_bcf`, `temp_outlook_prob_above`).

**The fixture the partner handed over does not match what we now emit.** Fixture `pricing_output_scenarios.csv` has `series` ∈ {HenryHub, WahaBasis, WahaOutright} with `unit` and `synthetic` columns. We emit `component` ∈ {WahaNetback, WahaNetbackBasis} and {WahaPrice, WahaBasis}, no `unit`, no `synthetic`, and **no HenryHub series at all**. The fixture's paths file carries supply, local demand, net storage, net exports, capacity, headroom and utilisation per path; `waha_price_paths.csv` carries only utilisation, q, summer and the three prices, and `waha_netback` emits no paths file.

**`stress_scenarios.csv` is the natural join.** Columns `scenario_name, near_month_shock_usd_per_mmbtu, far_month_shock_usd_per_mmbtu, exit_cost_multiplier, basis_for_numbers`, seven rows, every one labelled *"assumption: fictional exercise; not calibrated market shocks"*. Our nine scenarios minus base, per month, are exactly a near-month and far-month shock in $/MMBtu.

**Transaction cost cannot be measured from data we hold.** `NGTXOASI` carries bid/ask but 33% of rows show a spread above $0.25 and the maximum is $2,500 on $2 gas — it is an index assessment, not an order book. Of the 66% plausible rows the median is $0.0050 and p90 is $0.1013. The BWAHM monthly contracts have no populated bid/ask. So the cost is an assumption and must be labelled one.

**Current limits are a toy book**: $2,000 per trade, $5,000 portfolio, $1,500 margin per spread, $6,000 margin budget, 4 contracts per month, 3 concurrent positions. Against $10M and 40 contracts a leg, every one is wrong by two to three orders of magnitude.

## Review Focus

1. **A silent unit error between the two halves.** Pricing publishes `$/MMBtu` on monthly periods; trading works in `$/MMBtu` on contracts of 2,500 MMBtu. A forecast passed through unconverted, or converted twice, changes every P&L.
2. **Deleting a step the risk model still needs.** Steps 05–08 consume `signals.csv`'s 45 columns. Removing the forecast must leave every column that steps 05–08 read actually populated.
3. **A stale assumption surviving in prose.** The limits appear in settings, in recommendation text, and in ledger messages. A changed constant with an unchanged sentence is this repo's most repeated defect.
4. **Scenario-name collision.** Our nine are `base, p05, p25, p75, p95, warm, cold, high_production, low_production`; the risk model's seven stresses are free text. Mapping one onto the other must not silently drop a scenario or double-count one.
5. **`DATA_MODE` drift.** A bridge reading real pricing output into a system whose banner says SYNTHETIC must either flip the provenance labels honestly or refuse.

## File Structure

| file | responsibility |
|---|---|
| `trading/waha_spread_system/src/step00_settings.py` | **modify**: the desk's real assumptions |
| `trading/waha_spread_system/src/step03_pricing_model.py` | **delete the forecast**; becomes a thin bridge |
| `trading/waha_spread_system/src/step04_trading_signals.py` | **modify**: keep filters and scoring, drop the forecast combination |
| `trading/waha_spread_system/src/step05_risk_model.py` | **modify**: remove the two deleted limits |
| `trading/pricing_bridge.py` | new: read the pricing contract CSVs, emit forecasts + stress scenarios |
| `trading/INTEGRATION.md` | new: every deletion, conflict and assumption change |

---

### Task 1: The desk's assumptions

**Files:** modify `trading/waha_spread_system/src/step00_settings.py`, `step05_risk_model.py`; test `trading/tests/test_settings.py`

**Interfaces:**
- Produces: `CAPITAL_USD`, `TARGET_LEG_MMBTU`, `PER_TRADE_LOSS_BUDGET_USD`, `PORTFOLIO_STRESS_BUDGET_USD`, cost constants; **removes** `MAX_CONCURRENT_POSITIONS`, `MAX_CONTRACTS_PER_DELIVERY_MONTH`

- [ ] **Step 1: Write the failing tests**

```python
def test_the_book_is_sized_for_ten_million():
    assert S.CAPITAL_USD == 10_000_000.0
    assert S.TARGET_LEG_MMBTU == 100_000
    assert S.TARGET_LEG_MMBTU / S.CONTRACT_MULTIPLIER_MMBTU == 40

def test_the_loss_budgets_are_a_stated_fraction_of_capital():
    """1% per trade and 3% portfolio. Derived from CAPITAL_USD, not typed,
    so changing the capital moves them together."""
    assert S.PER_TRADE_LOSS_BUDGET_USD == pytest.approx(0.01 * S.CAPITAL_USD)
    assert S.PORTFOLIO_STRESS_BUDGET_USD == pytest.approx(0.03 * S.CAPITAL_USD)

def test_the_two_removed_limits_are_gone_everywhere():
    """Not merely unused -- absent. A limit left defined is a limit
    somebody re-enables by accident."""
    import inspect
    assert not hasattr(S, "MAX_CONCURRENT_POSITIONS")
    assert not hasattr(S, "MAX_CONTRACTS_PER_DELIVERY_MONTH")
    risk = inspect.getsource(step05)
    assert "MAX_CONCURRENT_POSITIONS" not in risk
    assert "MAX_CONTRACTS_PER_DELIVERY_MONTH" not in risk

def test_the_round_trip_cost_is_conservative_and_itemised():
    """No intraday Waha quote exists to calibrate against, so the cost is
    an assumption and must be built from named parts rather than one
    number. Four fills on a two-leg round trip."""
    assert S.ROUND_TRIP_COST_USD_PER_MMBTU >= 0.08
    for part in ("BID_ASK", "SLIPPAGE", "EXCHANGE", "BROKERAGE"):
        assert any(part in name for name in dir(S))

def test_commission_is_no_longer_zero():
    """Zero was flagged UNVERIFIED in the original and is not conservative."""
    assert S.COMMISSION_PER_CONTRACT_SIDE_USD > 0.0
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement**

Cost build-up, each its own constant with a comment saying it is an assumption and what would verify it: bid-ask crossed `0.015`, slippage at 40 lots `0.010`, exchange+clearing `0.0005`, brokerage `0.0004` — per leg per side, ×4 fills ≈ `0.104`. `MARGIN_PER_SPREAD_USD` and `MARGIN_BUDGET_USD` scale to the new book; state that exchange margin is still not quoted. Delete both limits and their rows in `limit_checks`.

- [ ] **Step 4: Run to verify they pass, then the trading suite**
- [ ] **Step 5: Commit**

---

### Task 2: The pricing bridge, replacing the risk model's forecast

**Files:** create `trading/pricing_bridge.py`, `trading/tests/test_pricing_bridge.py`; modify `step03_pricing_model.py`, `step04_trading_signals.py`

**Interfaces:**
- Consumes: `pricing/waha_netback/runs/forecast/waha_netback.csv`, `pricing/waha_price/runs/forecast/waha_price.csv`
- Produces: `load_pricing_forecast(model) -> pd.DataFrame[delivery_month, scenario, basis_usd_per_mmbtu, outright_usd_per_mmbtu]`; `spread_forecast(front, back, model) -> dict`; `stress_scenarios_from_pricing(front, back) -> pd.DataFrame` in `stress_scenarios.csv`'s exact schema

- [ ] **Step 1: Write the failing tests**

```python
def test_the_bridge_reads_the_pricing_contract_not_a_fixture():
    """The fixture used `series` with HenryHub/WahaBasis/WahaOutright and
    carried `unit` and `synthetic` columns. The live contract uses
    `component` with WahaNetback/WahaNetbackBasis and has neither. The
    bridge reads the live contract."""
    frame = load_pricing_forecast("waha_netback")
    assert set(frame.scenario) == set(contract.SCENARIOS)
    assert len(frame) == 9 * frame.delivery_month.nunique()

def test_all_nine_scenarios_survive_the_join():
    """Review Focus 4: nine in, nine out, none dropped or doubled."""
    rows = stress_scenarios_from_pricing("2026-12", "2027-01")
    assert len(rows) == 9
    assert rows.scenario_name.nunique() == 9

def test_a_stress_row_is_the_scenario_minus_base():
    """The shock the risk model wants IS our scenario deviation. base is
    therefore a zero shock, and that row proves the arithmetic."""
    rows = stress_scenarios_from_pricing("2026-12", "2027-01").set_index("scenario_name")
    assert rows.at["base", "near_month_shock_usd_per_mmbtu"] == pytest.approx(0.0, abs=1e-9)
    assert rows.at["base", "far_month_shock_usd_per_mmbtu"] == pytest.approx(0.0, abs=1e-9)

def test_the_shocks_are_in_dollars_per_mmbtu_not_per_contract():
    """Review Focus 1. A shock multiplied by 2,500 would show up as a
    plausible-looking number and be wrong by the contract size."""
    rows = stress_scenarios_from_pricing("2026-12", "2027-01")
    assert rows[["near_month_shock_usd_per_mmbtu",
                 "far_month_shock_usd_per_mmbtu"]].abs().max().max() < 5.0

def test_the_provenance_says_which_model_and_which_run():
    rows = stress_scenarios_from_pricing("2026-12", "2027-01")
    assert rows.basis_for_numbers.str.contains("waha_netback").all()
    assert not rows.basis_for_numbers.str.contains("fictional").any()

def test_the_risk_models_own_forecast_is_gone():
    """The partner's instruction: delete the overlapping part. step03's
    OLS price model is replaced, not left beside ours for someone to pick."""
    source = Path("trading/waha_spread_system/src/step03_pricing_model.py").read_text()
    assert "fit_ols" not in source
    assert "PRICING_FEATURES" not in source

def test_every_column_steps_05_to_08_read_is_still_populated():
    """Review Focus 2. Deleting the forecast must not leave a hole in the
    45-column signals contract that the risk model consumes."""
    signals = build_signals_from_pricing()
    for column in SIGNALS_COLUMNS_REQUIRED_BY_RISK:
        assert column in signals.columns
        assert signals[column].notna().all(), column
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement**

`step03` keeps its module name and CLI so step04–08 imports do not move, but its body becomes a call into the bridge. Delete `fit_ols`, `PRICING_FEATURES` and the feature pipeline. `step04` keeps `candidate_pairs`, the entry filters, the signal score and the cost test; its forecast-combination is replaced by the bridge's spread forecast, and `spread_rmse_usd_per_mmbtu` comes from the nine-scenario envelope rather than matured errors. Where the pricing side and the trading side disagree on a name or a shape, **the pricing side wins** and the change is recorded.

- [ ] **Step 4: Run the tests, then steps 05-08 end to end**
- [ ] **Step 5: Commit**

---

### Task 3: Write down what changed

**Files:** create `trading/INTEGRATION.md`; modify `trading/waha_spread_system/README.md` if one exists

- [ ] **Step 1: Write the failing test**

```python
def test_the_integration_note_lists_every_change():
    text = Path("trading/INTEGRATION.md").read_text()
    for required in ("DELETED", "CONFLICT", "ASSUMPTION CHANGED"):
        assert required in text
    for constant in ("PER_TRADE_LOSS_BUDGET_USD", "PORTFOLIO_STRESS_BUDGET_USD",
                     "MAX_CONCURRENT_POSITIONS", "MAX_CONTRACTS_PER_DELIVERY_MONTH",
                     "ROUND_TRIP_COST_USD_PER_MMBTU", "COMMISSION_PER_CONTRACT_SIDE_USD"):
        assert constant in text
```

- [ ] **Step 2: Run to verify it fails**
- [ ] **Step 3: Write the note**

Three sections. **DELETED** — what was removed from the risk model and what replaced it. **CONFLICT** — each place the two halves disagreed, which side won (always pricing) and what the trading side had to change. **ASSUMPTION CHANGED** — old value, new value, and whether the new one is measured or assumed; the cost build-up is explicitly assumed and says what would verify it.

State plainly that the risk model's limits were a toy book and are now sized to $10M, that the transaction cost is an assumption because no intraday Waha quote exists, and that `DATA_MODE` is still `"synthetic"`.

- [ ] **Step 4: Run the test, then the whole trading suite**
- [ ] **Step 5: Commit**

---

## Self-review notes

- **Spec coverage:** every Global Constraint maps to a task — assumptions and the two removals to T1, the deletion and the join to T2, the record to T3.
- **Review Focus coverage:** (1) unit error → T2 `test_the_shocks_are_in_dollars_per_mmbtu_not_per_contract`; (2) a needed column deleted → T2 `test_every_column_steps_05_to_08_read_is_still_populated`; (3) stale prose → T1 `test_the_two_removed_limits_are_gone_everywhere` plus T3's note test; (4) scenario collision → T2 `test_all_nine_scenarios_survive_the_join`; (5) DATA_MODE drift → T3 states it, and T1 leaves the default alone.
- **Deliberately not done:** wiring live Waha quotes (none available), replacing the synthetic `market_prices` table (the partner has not asked), and a Sharpe/return-on-capital report (worth doing once capital exists, but not asked for).
- **The honest risk:** the bridge makes the risk model depend on a pricing model that is not validated, loses to the market's own forward, and whose band contains the outcome 4 times in 39. Integration improves the plumbing and not the forecast, and `INTEGRATION.md` must say so.
