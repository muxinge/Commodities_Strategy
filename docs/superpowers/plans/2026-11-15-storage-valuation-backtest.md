# Storage Valuation — Completion and Backtest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Score the rolling-intrinsic storage forecast against the realized G-3 inventory history, now that the forward curves it needs have arrived, and decide on evidence whether the component ships.

**Architecture:** The component already has every piece except the scoring loop: `solve.py` solves one LP, `rolling.py` does the Monte Carlo rolling intrinsic, `benchmarks.py` scores the three naive baselines point-in-time, and `curve.py` loads Bloomberg exports. What is missing is a `backtest.py` that steps an as-of date through history, rebuilds the curve as it stood at that date, sets starting inventory from the G-3 report actually *published* by then, solves, and scores the resulting `S_net` against what storage actually did.

**Tech Stack:** Python 3.12 in `pricing/net-storage/.venv`, pandas, amplpy + HiGHS, openpyxl. Run tests with `.venv/bin/python -m pytest tests -q`.

**Spec:** `pricing/net-storage/README.md` is the component's own specification — its "Scope", "Caveats" and benchmark sections are binding. The original design is `/Users/andyge/.claude/plans/inherited-foraging-trinket.md` (the storage framework plan), whose "Backtest design" section defines the method.

## Global Constraints

- **Values in Bcf.** `S_net,m` is net storage in Bcf per month, positive = injection. The contract layer converts to Bcf/d; the backtest scores in Bcf, to stay comparable to the published benchmarks.
- **The bar to beat is 2.467 Bcf MAE** on monthly change (seasonal median). Zero-change scores 2.836, persistence 4.113. Measured over 369 origin-horizon pairs, 64 origins, 2021-04 to 2026-07, horizons 1-6, 7 facilities TX + NM.
- **Strictly point-in-time.** An origin may see only quotes dated `<= origin` and only G-3 reports whose PDF `/CreationDate` is `<= origin`. `benchmarks.published_by` and `benchmarks.latest_observation` already implement the report-lag rule; use them, do not reimplement.
- **Bloomberg data is a manual drop and is git-ignored.** It lives at repo root `data/`, not inside the component. Never commit it. Never print a row of it into a report.
- **No committed input data, no API keys.** Unchanged from the component's existing policy.
- **Do not change existing numerical behaviour** without a test proving the change. 93 tests pass today; that number may rise, never fall.

## The data that just arrived

Verified by direct inspection on 2026-11-15. Treat these as facts.

| Folder (under repo-root `data/`) | Contents |
|---|---|
| `Re__blmbg_waha/` + `Re__blmbg_waha 1/` | 23 Henry Hub contracts, `NGF25`…`NGX26`, 28,417 rows, 2021-01-04 → 2026-10-28 |
| `waha basis/` | 23 Waha basis contracts, `BWAHM_F25`…`BWAHM_Z25`, 6,093 PX_LAST rows, plus `NGTXOASI GNXF.xlsx` |
| `Waha_basis_BDH_files/` | the same 23 basis files, no spot — a duplicate extract |

- Joint window (both legs quoting): **5,735 observations across 23 delivery months**, median 250 days per contract. Previously 136 days across 6 contracts.
- **20 delivery months are already realized**, which is what makes scoring possible.
- Basis files carry **PX_LAST only** — no bid, no ask. The half-spread stays an assumption and is sensitivity-tested, as it already was.
- Henry Hub files DO carry bid/ask: `PX_BID` on 73% of rows, `PX_ASK` on 34%.
- Basis quotes run roughly one year per contract, not from 2021: the joint window is bounded by the basis leg.
- Zero-change ("stale") days on basis: median 9.5%, worst 21.9% (`F25`).

### Two data defects that must be handled, not absorbed

1. **Dates arrive in two formats.** Some files store the `Date` column as a real datetime, others as an int64 Excel serial (e.g. `45687`). `curve._read` currently does `pd.to_datetime(body["Date"])`, which turns a serial into **1970-01-01**. Eight of the 23 basis files and several Henry Hub files are affected. Silently wrong dates would corrupt every point-in-time slice.
2. **`BWAHM_J26` flips sign on its last two observations**: `-6.3214` → `+6.3200` → `+6.3200`, magnitude preserved. It is the only positive basis print in 6,093 rows. Waha basis is a discount to Henry Hub and is negative throughout the sample.

## Review Focus

1. **A serial date silently parsed as 1970** — the defect above. Any origin computed from a 1970 date makes the point-in-time guarantee vacuous while every test still passes.
2. **Look-ahead through the curve.** A backtest origin that can see a quote dated after it, or a G-3 report published after it, produces a good score that means nothing. This is the easiest way to fake success here and gets its own test.
3. **A delivery month in the strip that is already in the past at the origin.** Solving against an expired contract is not a forecast.
4. **An empty or one-contract strip at an early origin** producing a schedule anyway, rather than being skipped as unscoreable.
5. **A positive Waha basis** reaching the optimiser, which would invert the economics of the location spread for that month.

---

### Task 1: Load the new strip, and fail loudly on both data defects

**Files:**
- Modify: `pricing/net-storage/src/curve.py` (`_read`, and a new reject in `load_curve`)
- Test: `pricing/net-storage/tests/test_curve.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `load_curve(directory)` unchanged in signature, now correct on serial dates and rejecting positive basis. `curve.BLOOMBERG_DROP: Path` naming the repo-root `data/` location.

- [ ] **Step 1: Write the failing tests**

```python
def test_an_excel_serial_date_is_not_parsed_as_1970():
    # 45687 is 2025-01-30, not the Unix epoch
    series = _read(_workbook_with_serial_dates(tmp_path))
    assert series.as_of.min().year > 2000

def test_a_positive_waha_basis_is_rejected():
    # BWAHM J26's last two prints flip sign with the magnitude preserved
    with pytest.raises(ValueError, match="positive|basis"):
        load_curve(_directory_with_a_positive_basis_print(tmp_path))

def test_both_date_formats_give_the_same_dates():
    assert list(_read(serial_file).as_of) == list(_read(datetime_file).as_of)
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd pricing/net-storage && .venv/bin/python -m pytest tests/test_curve.py -v`
Expected: FAIL — the serial test gives 1970, the positive-basis test does not raise.

- [ ] **Step 3: Fix `_read`'s date parsing and add the basis sign check**

Branch on dtype: a datetime column passes through, a numeric column converts with `unit="D", origin="1899-12-30"`, anything else goes through `pd.to_datetime`. In `load_curve`, after concatenation, raise `ValueError` naming the security and the dates if any `leg == "waha_basis"` row has `last > 0`.

- [ ] **Step 4: Run to verify they pass, then the whole suite**

Run: `.venv/bin/python -m pytest tests -q`
Expected: all pass, count >= 93.

- [ ] **Step 5: Load the real drop and record what came back**

Point `load_curve` at the three real folders. Report: delivery months loaded per leg, the joint window size, and the rejection message `BWAHM_J26` produces. Do not paste data rows.

- [ ] **Step 6: Commit**

---

### Task 2: The point-in-time curve slice

**Files:**
- Modify: `pricing/net-storage/src/curve.py`
- Test: `pricing/net-storage/tests/test_curve.py`

**Interfaces:**
- Produces: `strip_as_of(tidy, origin, months=6) -> pd.DataFrame` — the Waha outright strip knowable at `origin`: the most recent quote dated `<= origin` for each delivery month, restricted to delivery months strictly after `origin`'s month, at most `months` of them. Raises `ValueError` if fewer than two delivery months are available.

- [ ] **Step 1: Write the failing tests**

```python
def test_strip_uses_no_quote_dated_after_the_origin():
    strip = strip_as_of(TIDY, pd.Timestamp("2025-03-14"))
    assert strip.quote_date.max() <= pd.Timestamp("2025-03-14")

def test_strip_excludes_delivery_months_already_past():
    strip = strip_as_of(TIDY, pd.Timestamp("2025-03-14"))
    assert strip.delivery_month.min() > pd.Period("2025-03", freq="M")

def test_a_thin_strip_raises_rather_than_returning_one_month():
    with pytest.raises(ValueError, match="delivery month"):
        strip_as_of(TIDY, pd.Timestamp("2021-01-05"))

def test_truncating_later_quotes_does_not_change_an_earlier_strip():
    full = strip_as_of(TIDY, ORIGIN)
    part = strip_as_of(TIDY[TIDY.as_of <= ORIGIN], ORIGIN)
    pd.testing.assert_frame_equal(full, part)
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement `strip_as_of`**

Reuse `waha_curve`'s Henry-Hub-plus-basis reconstruction; do not duplicate it. Carry the quote date per month so the look-ahead test can assert on it.

- [ ] **Step 4: Run to verify they pass, then the whole suite**
- [ ] **Step 5: Commit**

---

### Task 3: The rolling-origin backtest

**Files:**
- Create: `pricing/net-storage/src/backtest.py`
- Test: `pricing/net-storage/tests/test_backtest.py`

**Interfaces:**
- Consumes: `curve.load_curve`, `curve.strip_as_of`, `solve.solve_schedule`, `solve.Asset`, `solve.default_ratchets`, `benchmarks.latest_observation`, `benchmarks.published_by`, `benchmarks.score_benchmarks`, `benchmarks.scorecard`, `asset.parse_report`.
- Produces: `score(history, tidy, fields=PERMIAN_TX, horizons=range(1, 7)) -> pd.DataFrame` with columns `origin, horizon, target_month, actual_bcf, model_bcf, zero_bcf, persistence_bcf, seasonal_bcf`; and `scorecard(scored) -> dict` with the same shape `benchmarks.scorecard` returns, so the two read the same way.

- [ ] **Step 1: Write the failing tests**

```python
def test_every_origin_uses_only_reports_published_by_then():
    s = score(HISTORY, TIDY)
    assert (s.origin >= s.report_published_at).all()

def test_every_origin_uses_only_quotes_dated_by_then():
    s = score(HISTORY, TIDY)
    assert (s.quote_date <= s.origin).all()

def test_truncating_later_history_leaves_earlier_origins_unchanged():
    full = score(HISTORY, TIDY)
    part = score(HISTORY[HISTORY.month < "2026-01"], TIDY)
    merged = part.merge(full, on=["origin", "horizon"], suffixes=("_p", "_f"))
    assert (merged.model_bcf_p == merged.model_bcf_f).all()

def test_scorecard_reports_the_model_and_all_three_baselines():
    c = scorecard(score(HISTORY, TIDY))
    assert {"model", "zero", "persistence", "seasonal"} <= set(c["overall"])
```

- [ ] **Step 2: Run to verify they fail**

Expected: `ModuleNotFoundError: No module named 'backtest'`.

- [ ] **Step 3: Implement `score` and `scorecard`**

For each origin (month-end dates spanning the joint window): take `strip_as_of`, skip the origin if it raises; set starting inventory from `latest_observation(history, fields, as_of=origin)`; build the `Asset` the live path builds; solve; take `S_net` for delivery month `origin_month + h`; score against the realized G-3 monthly change. Carry `quote_date` and `report_published_at` on every row so the two look-ahead tests can assert on them. Mirror `benchmarks.scorecard`'s output shape.

- [ ] **Step 4: Run to verify they pass, then the whole suite**
- [ ] **Step 5: Commit**

---

### Task 4: Score it for real, and write the verdict down

**Files:**
- Modify: `pricing/net-storage/README.md`
- Create: `pricing/net-storage/runs/report/backtest_scorecard.json` (git-ignored output)

- [ ] **Step 1: Run the backtest over the whole joint window**

Report MAE in Bcf on monthly change, overall and per horizon, for the model and all three baselines. State the number of origins and origin-horizon pairs scored, and how many origins were skipped for a thin strip.

- [ ] **Step 2: Add the inventory-level RMSE over the 6-month path**

Errors in a storage model compound: a forecast can get monthly deltas roughly right and still drift far off the level. Report level RMSE alongside change MAE.

- [ ] **Step 3: Write the scorecard into the README, including if it loses**

The component's own README already publishes the bar (2.467 Bcf). Publish the result against it either way. If the LP loses to the seasonal median, say so in the README's own words and record the hybrid fallback the design names — LP schedule as one feature alongside seasonality and inventory level — as the V2 decision, not something done now.

- [ ] **Step 4: Flip `validated` in the run summary**

`forecast.py`'s `summary.json` currently carries `validated: false` with the note "Unvalidated: the backtest needs historical forward curves that are not yet pulled." Replace with the measured result. If the model lost, `validated` stays false with the new reason.

- [ ] **Step 5: Commit**

---

### Task 5: Sensitivity on what is assumed rather than measured

**Files:**
- Create: `pricing/net-storage/tests/test_sensitivity.py`
- Modify: `pricing/net-storage/README.md`

**Interfaces:**
- Consumes: `backtest.score`, `solve.Asset`.

- [ ] **Step 1: Write the failing test**

```python
def test_the_sign_of_s_net_survives_the_assumed_half_spread():
    """The basis leg has no bid/ask, so the half-spread is assumed. If the
    forecast's sign flips inside a plausible range, that is the headline
    finding, not a footnote."""
    signs = {s: _net_sign(half_spread=s) for s in (0.0, 0.01, 0.025, 0.05)}
    assert len(set(signs.values())) == 1, f"sign flips with half-spread: {signs}"
```

- [ ] **Step 2: Run it. If it fails, that is a finding, not a bug**

If the sign does flip, do NOT loosen the test. Record the range over which it flips, mark the test `xfail` with that reason, and put the finding at the top of the README's caveats. A storage forecast whose direction depends on an unmeasured parameter must say so.

- [ ] **Step 3: Extend to the other three assumptions**

`I_0` (stale inventory), `R_inj` (injection rate cap), `I_target` (terminal condition). Report a table of `S_net` total under each, and which assumptions the sign survives.

- [ ] **Step 4: Run the whole suite**
- [ ] **Step 5: Commit**

---

## Self-review notes

- **Spec coverage:** the design's "Backtest design" section is Tasks 2-4; its "Verification" section's point-in-time audit is Tasks 2 and 3; its sensitivity table is Task 5. The data defects are Task 1 and are new since the design was written.
- **Not covered, deliberately:** extending to the 37 non-Permian Texas facilities (needs Houston Ship Channel curves, out of scope), the intraday pricing question (not an input to this model), and the `core` vs `permian` facility-set comparison — the component already settled on 7 facilities and its README argues why.
- **Proportion:** five tasks against roughly 400 lines of new code. The plan is longer than the code because the point-in-time rules are the hard part and are worth stating exactly once, here.
