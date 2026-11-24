# The risk/pricing integration

The teammate who built this risk and trading model (`trading/waha_spread_system/`,
steps 00-08) gave it its own price forecaster. The partner's instruction was
explicit: *"For any overlapping parts, like forecasting and signal in risk model,
delete risk model's part."* Four commits did that work, cut from the merge
`41f9eff`:

- `9afdd04` — replaced the toy book's dollar limits with the desk's.
- `6ef82b4` — replaced the risk model's own OLS forecast with the pricing model's,
  through a new `trading/pricing_bridge.py`.
- `fb5491e` — replaced the stress table with the pricing model's measured error,
  and stopped the old month-substitution behaviour.
- `c6aa6c2` — stopped several output files claiming real model output and real
  settlement prices were fabricated.

This note is the record of what changed, what the two halves disagreed about,
and what is still true about the result that a reader needs to know before
trusting it.

## DELETED: the risk model's own forecaster, replaced by a reader of the pricing model's output

The risk model used to build its own fundamentals predictors, fit a pooled
least-squares regression per decision date on matured outcomes, and use its own
backward-looking error as the signal's uncertainty scale. All of that is gone.

**Public functions removed:** `build_features` (built the weekly fundamentals
predictor matrix — production forecast, production revision, storage gap,
congestion indicator — plus its publication-evidence audit table, the input
the regression below was fitted on), `build_spread_errors`,
`eligible_training_rows`, `fit_ols`, `predict_ols`.

**Private functions removed:** `_audit_rows`, `_congestion_values`,
`_contract_feature`, `_fit_at_date`, `_forecast_pair`, `_label_values`,
`_latest_time`, `_pair_forecast_history`, `_past_rmse`, `_production_values`,
`_realized_spread`, `_storage_values`.

**Constants removed:** `PRICING_FEATURES` (was
`["prod_forecast_bcfd", "production_revision_bcfd", "winter_flag"]`),
`MIN_SPREAD_ERROR_OBSERVATIONS` (was `5`), `MIN_TRAINING_ROWS_PER_PREDICTOR`
(was `10`), `STORAGE_BASELINE_YEARS` (was `5`).

**What replaced them:** `trading/pricing_bridge.py` (     909 lines, new). It reads
the pricing components' published netback output — the forward fan, the
nowcast history, and the component's own backtest metrics — and hands the
trading system a forecast, an uncertainty scale, and a stress table built from
measured error. The risk model no longer fits anything itself.

Two names on the original candidate list for this section are **not** on it,
because they survive at HEAD, rewritten rather than deleted — a `git diff`
against the four commits shows every rewritten function once as a removed
line and once as an added line, which makes a kept function look deleted if
you only grep the removals:

- `build_forecasts` (`step03_pricing_model.py`) still exists. It no longer
  fits anything; it now attaches the pricing model's already-published level
  to each contract and decision date.
- `_make_signal` (`step04_trading_signals.py`) still exists. It no longer
  computes its own forecast or error; it now takes both from one
  `pricing_bridge` call, on the logic that a forecast and its uncertainty
  from two different reads could disagree with each other.

**Also renamed:** the signals-stage output `spread_envelope.csv` is now
`pair_spread_forecasts.csv`. The old name described a nine-scenario envelope;
the file it named no longer carries one, so the name stopped describing its
own contents and was changed rather than left stale.

## DELETED: the risk model's second scoring of the same forecast

The rule above was applied to the forecast and **not** to the validation of it,
which was the mistake. `pricing/waha_netback` scores its own forecast over its
whole published history and publishes the result in
`runs/forecast/backtest.csv` and `runs/forecast/metrics.json`;
`step08_validation.py` scored the same forecast a second time. That half is
deleted.

**Artefacts removed** (`output/validation/`): `pricing_comparison.csv`,
`pricing_evaluation.csv`, `pricing_by_season.csv`, `signal_buckets.csv`.
`step08.retire_deleted_artefacts()` unlinks all four on every run, the way
`step03` already unlinks the deleted feature pipeline's two files, so a stale
copy cannot sit in the folder being read as this run's working.

**Functions removed:** `pricing_evaluation_rows`, `pricing_comparison`,
`pricing_subgroups`, `signal_bucket_rows`, `root_mean_square`,
`split_row_count`, `split_distinct_count`, `evidence_phrase`,
`forecast_construction_lines`, `pricing_comparison_lines`,
`split_coverage_lines`, `model_versus_baseline_lines`, `out_of_sample_lines` —
and with them every `summary.txt` line that set a forecast RMSE against the
no-change baseline.

**Constant removed:** `MIN_OBSERVATIONS_FOR_CORRELATION` (was `10`). Its only
reader was the signal-strength bucket table.

**Three open defects die with the deleted code** rather than being fixed in
place: `pricing_comparison.csv` carried the pricing model's own RMSE under the
unqualified `SYNTHETIC_BANNER`; `summary.txt` printed four RMSEs *above* the
block that said "read this before any RMSE below"; and a `summary_text`
docstring said the file "distinguishes fitted model error" while the comparison
it introduced wrote "Nothing here is fitted".

**Kept, because the pricing model does not evaluate a trading policy:** the
human decision ledger, the paper and shadow books, `portfolio_metrics`,
`human_portfolio_metrics.csv`, `worst_five_human_trades.csv`, the
cost-sensitivity sweep, and the threshold machinery. The chronological windows
survive too, because the threshold sweep needs them; nothing is fitted in them
and `chronological_splits` now says so. `threshold_lines` counts what tested the
frozen policy in **trades placed**, not in forecasts evaluated — a forecast count
measured the pricing model.

**Where the forecast's accuracy is still referenced**, `step08.
published_pricing_accuracy_lines()` reads the component's published figures
through `trading/pricing_bridge.py` and prints them. It recomputes nothing, and
`trading/tests/test_provenance_and_validation.py` recomputes every figure it
prints from the bridge, so a drifting number fails.

## CONFLICT: four disagreements between the two models, pricing won every time

1. **Which model forecasts.** The risk model fitted its own OLS on
   production, storage and congestion features. The pricing model publishes a
   netback dual for the same quantity. Pricing won; the OLS is gone (see
   DELETED, above).

2. **What the forecast is scored against.** The risk model scored its old
   forecast against `index_px`. The pricing model's headline target is
   `daily_mean` — the mean of a delivery month's daily settles, not one
   index print. Pricing won, and it changes the number: the maximum absolute
   spread error this system now reports is **$2.9334/MMBtu** against
   `daily_mean`, not the **$3.73/MMBtu** the old target produced.

3. **What happens when a contract's delivery month has no forecast.** The old
   risk model substituted a different month, including across calendar
   years, when the one it wanted was missing. Pricing won: `pricing_bridge.
   resolve_delivery_month()` resolves a month only to itself — in the forward
   fan or in the component's nowcast history — and refuses rather than
   silently re-pointing to a different year's same-named month. A contract
   that resolves to nothing gets no forecast, and `pricing_coverage.csv`
   records the decision for every contract so a missing one is visible.

4. **What the stress table is built from.** The risk model stressed the book
   from its own nine-scenario forecast fan. That fan is not a stress set:
   five of its nine scenarios are exactly zero in every published month, and
   the remaining four are one-sided negative, so a short calendar spread —
   which is every candidate in this book — gained in all of them. Pricing's
   measured error won instead. `stress_scenarios_from_measured_error()` builds
   a **13-row**, two-sided table at run time from
   `pricing/waha_netback/runs/forecast/backtest.csv`: level RMSE
   **$1.37136/MMBtu**, level max|e| **$2.92569/MMBtu**, adjacent-month spread
   RMSE **$1.25014/MMBtu**, spread max **$2.93344/MMBtu**. The worst loss per
   spread unit reconciles as `2.9334427539 * 2,500 MMBtu` (**$7,333.61**) plus
   the round-trip cost `0.1036 * 2,500 MMBtu` (**$259.00** — see ASSUMPTION
   CHANGED, below), for **$7,592.61** per unit. That per-unit figure is now what
   the per-trade loss budget is built from, rather than what a capital fraction is
   divided by: see THE LOSS BUDGETS FOLLOW THE TRADE SIZE, below.

   **How much the choice of stress set is worth, measured at HEAD.** Swap
   `stress_scenarios_from_measured_error()` for `stress_scenarios_from_pricing()`
   on a pair the fan actually publishes and the worst loss per spread unit falls
   from **$7,592.61** to **$259.00** — a factor of 29 — and the size the dollar
   limits alone would permit goes from **40 units** to **1,172**. The $259.00 is the round-trip cost and nothing
   else: with every scenario one-sided against a long, a short spread takes no
   price loss at all, so the only thing left to stress is the exit. Both figures
   are recomputed by `trading/tests/test_integration_note.py`. An earlier version
   of this section printed a different before-and-after pair of point figures for
   this same collapse. Neither of them reproduces from HEAD — they were the
   endpoints of ranges recorded on a superseded tree, printed as if they were
   measurements — so they are deleted rather than repeated here, and the two
   figures above, which a test recomputes, stand in their place.

## ASSUMPTION CHANGED: the book went from a $2,000 toy to the desk's $10,000,000, and every dollar limit under it moved with it

| Constant | Old | New | Basis |
| --- | --- | --- | --- |
| `CAPITAL_USD` | absent | `10,000,000.0` | given by the desk |
| `TARGET_LEG_MMBTU` | absent | `100,000` per leg (40 contracts at 2,500 MMBtu/contract) | given by the desk |
| `MAX_TRADED_LEG_MMBTU` | absent | `999,999` per leg (399 contracts) | top of the desk's range |
| `PER_TRADE_LOSS_BUDGET_USD` | `2,000.0` | `TARGET_SPREAD_UNITS * WORST_STRESS_LOSS_PER_UNIT_USD` = `303,704.28` | DERIVED from the traded size |
| `PORTFOLIO_STRESS_BUDGET_USD` | `5,000.0` | `3 * PER_TRADE_LOSS_BUDGET_USD` = `911,112.83` | 3 concurrent full-size positions, an **ASSUMPTION** |
| `WORST_STRESS_LOSS_PER_UNIT_USD` | absent | `7,592.61` per spread unit | **MEASURED**, read from the pricing component |
| `POSITION_STOP_BUDGET_USD` | absent | `0.01 * CAPITAL_USD` = `100,000.0` | the stop, split out of the loss budget |
| `PER_TRADE_LOSS_BUDGET_FRACTION` | absent | removed | the inverted dependency |
| `PORTFOLIO_STRESS_BUDGET_FRACTION` | absent | removed | the inverted dependency |
| `MARGIN_BUDGET_USD` | `6,000.0` | `0.10 * CAPITAL_USD` = `1,000,000.0` | assumed fraction of capital |
| `ROUND_TRIP_COST_USD_PER_MMBTU` | `0.04` | `0.1036`, built up from four assumed components | **ASSUMED** — see below |
| `COMMISSION_PER_CONTRACT_SIDE_USD` | `0.0` | `2.25`, derived from two of those same components | **ASSUMED** |
| `MAX_CONCURRENT_POSITIONS` | `3` | removed entirely | desk instruction |
| `MAX_CONTRACTS_PER_DELIVERY_MONTH` | `4` | removed entirely | desk instruction |

The old `$2,000` per-trade and `$5,000` portfolio budgets were a toy book, and
the two contract-count limits are gone outright: the desk limits this book in
dollars of stress loss and margin, not by counting open tickets. The budgets
themselves no longer come from `CAPITAL_USD` at all — see the next section.

**The transaction cost is an assumption, stated as one.** `ROUND_TRIP_COST_
USD_PER_MMBTU` is `FILLS_PER_ROUND_TRIP (4) * (BID_ASK_COST_USD_PER_MMBTU
0.015 + SLIPPAGE_COST_USD_PER_MMBTU 0.010 + EXCHANGE_FEE_USD_PER_MMBTU 0.0005 +
BROKERAGE_FEE_USD_PER_MMBTU 0.0004) = 0.1036`. Every term on the right is
assumed, not measured, because **no intraday Waha quote is available to this
repo** — the only market data it holds for this contract is a daily index
assessment, not an order book, so no tradeable bid/ask spread can be measured
from it. The half-spread and slippage terms are chosen to be conservative —
intended to be greater than or equal to the realised cost on roughly 99% of
fills, not a central estimate of it — and nothing in this repo verifies that
intention against an actual fill. `COMMISSION_PER_CONTRACT_SIDE_USD` is
derived from the same two fee assumptions, which replaces an earlier `0.0`
that was worse than a placeholder: zero commission does not state a
conservative floor, it claims trading is free.

**What would verify these:** a tick or intraday quote feed for the Waha basis
contract, so the bid/ask and slippage terms could be measured instead of
assumed; or the desk's own broker fill reports, which would measure the same
quantities directly against what was actually paid.

## THE LOSS BUDGETS FOLLOW THE TRADE SIZE, and here is what that costs

**The traded size is six-figure MMBtu per leg.** The desk's range is roughly
**100,000 to 999,999 MMBtu** on each leg of the spread — 40 to 400 contracts at
2,500 MMBtu/contract. `TARGET_LEG_MMBTU` is the current target at **100,000**
(**40** spread units) and `MAX_TRADED_LEG_MMBTU` records the top of the range at
**999,999** (399 whole units).

**What was wrong.** Both loss budgets were fixed fractions of capital, and the
per-trade one then decided the size: `min(100,000 / 7,592.61, 40) = min(13, 40)`
= **13 units = 32,500 MMBtu per leg**. That is five figures against a six-figure
instruction, and the budget was the binding constraint at 98.7% of itself, so the
desk's own stated size was unreachable without editing a capital fraction that has
nothing to do with size.

**What it is now.** The dependency runs the other way. The per-trade budget IS the
target position's own worst stress loss, and the portfolio budget is a stated
number of concurrent full-size positions:

- `WORST_STRESS_LOSS_PER_UNIT_USD` = **$7,592.61** per spread unit, **MEASURED**,
  read from the pricing component's published out-of-sample error through
  `pricing_bridge.worst_stress_loss_per_unit_usd()` and never typed.
- `PER_TRADE_LOSS_BUDGET_USD` = `40 * 7,592.61` = **$303,704.28**, which is
  **3.04% of `CAPITAL_USD`**.
- `PORTFOLIO_STRESS_BUDGET_USD` = `3 * 303,704.28` = **$911,112.83**, which is
  **9.11% of `CAPITAL_USD`**. The **3** is an **ASSUMPTION the desk can change**:
  how many full-size positions may be stressed at once. It is not a limit on the
  number of open tickets — nothing counts positions, and `MAX_CONCURRENT_POSITIONS`
  stays removed.
- `CAPITAL_USD` is unchanged at `$10,000,000`.

**The size the risk model now permits is 40 spread units — 100,000 MMBtu per leg,
exactly the desk's target — for all 46 candidates.** `risk_permitted_units` and
`desk_target_units` are both 40 in every row of `risk_summary.csv`.

| Limit | Constant | At one full-size trade | Peak over the whole run |
| --- | --- | ---: | ---: |
| Per-trade stress loss | `PER_TRADE_LOSS_BUDGET_USD` $303,704.28 | $303,704.28 — **100.0%** | $303,704.28 — **100.0%** |
| Portfolio stress loss | `PORTFOLIO_STRESS_BUDGET_USD` $911,112.83 | $303,704.28 — **33.3%** | $318,889.49 — **35.0%** |
| Assumed margin | `MARGIN_BUDGET_USD` $1,000,000 | $60,000 — **6.0%** | $63,000 — **6.3%** |

**Say the consequence plainly: the per-trade loss budget can no longer reject a
full-size trade.** It sits at exactly **100.0%** of itself at the target size,
because it IS that position's stress loss, and the check is `<=`. It can still
reject anything LARGER than the target, and it is still the number that appears in
`limit_checks` for a human to sign, but it is a restatement of the size rather
than a constraint on it. **The constraint that now governs size is
`TARGET_LEG_MMBTU` itself.** That is what inverting the dependency means, and a
risk officer must not read the 100% as a near-breach or the 3.04% as a limit
somebody chose.

**And one more consequence, because it is the one that bites at the top of the
desk's range.** Both loss budgets scale with the traded size, so neither can ever
bind on a full-size trade however large the target gets. `MARGIN_BUDGET_USD` does
**not** scale with size — it is 10% of capital — so it is the first limit that
would actually refuse. At the top of the range, 399 units per leg, one position's
assumed margin is `399 * 1,500` = **$598,500** (59.9% of the margin budget) and a
**second** concurrent full-size position would breach it at $1,197,000. The
`$1,500`-per-spread figure it is compared against is still an **assumption** — the
clearing house's number, not ours, not scaled by `CAPITAL_USD`, and not yet
replaced by a venue quote — so the only brake on size at the top of this range
rests on an unverified figure.

**An earlier version of this section said the portfolio budget was "reached first
on every sized trade", and that was wrong.** At 13 units it was a third used;
at 40 units it is a third used. Doubling it would still move nothing.

**The per-position open-loss stop is proportional to size, its level is still
unset, and it is no longer the loss budget.** The stop is now its own constant,
`POSITION_STOP_BUDGET_USD` = `0.01 * CAPITAL_USD` = `$100,000`, spread over the
desk's target size at the rate it already had: **$2,500 per spread unit**, so a
full 40-unit position stops at exactly `$100,000` as it always did and a 13-unit
position at `$32,500`. It had to be split out of `PER_TRADE_LOSS_BUDGET_USD`: that
budget is now a full-size position's own stress loss, and a stop set to the loss it
is supposed to prevent cannot fire before the loss has happened — the same
inertness as the old flat stop, in a new disguise. At $2,500 per unit the stop sits
strictly below the $7,592.61 per unit it guards, at every size. The flat stop it
replaced was unreachable for every position this book has held: the worst open loss
any ledger position actually ran is **$1,415.57**. **None of this chooses a stop
level.** How tight the desk's stop should be is a policy decision the desk still
owes, and the recommendation cards say so where they print it.

## Where this leaves the model, stated plainly

**This integration improved the plumbing, not the forecast.** The risk model
now depends on a pricing model that is `validated: false`. Over the 39 months
it can be scored on, that model's mean absolute error is **$1.091/MMBtu**
against **$0.805/MMBtu for the Waha forward read off a screen** — the model
loses to the price a trader can already see. Its nine-scenario band contains
the realised monthly mean in **4 of 39 months**, and is exactly zero in 35 of
those 39.

**The forecast's whole signal is an offset between two different series.** The
level the pricing model publishes is a real basis for a real delivery month. The
price it is differenced against is this system's own contract settlement, which
in synthetic mode is a fabricated price for a fictional contract
(`provider_ticker = FICTIONAL_<month>`, seed `42`) sharing nothing with the
model's series but a month label. The gap between the two IS the signal:
`|forecast level − traded price|` averages **0.9522** and reaches **2.6155
USD/MMBtu** over the 341 selected rows, and every one of the 46 candidates is
short at the identical `forecast_spread = −0.1331` against market spreads of
**+1.1822 to +2.3098**. The old model predicted a *change* anchored to the traded
price (`|delta|` mean **0.2507**, max **0.4624**); this one substitutes an
absolute level from a different series (`|delta|` mean **0.9522**, max
**2.6155**). Differencing a level from one series against a price from another
measures that offset and **not the pricing model's forecast skill**. `step03`
prints this per run and every forecast row carries a `cross_series_caveat`. The
arithmetic is unchanged; what changed is that it is now said out loud — and that
this system no longer turns it into an RMSE and reports the RMSE as a forecast
score (see DELETED: the risk model's second scoring of the forecast).

**The trading policy has never been tested, and that is a trading-policy
statement, not a forecast one.** The validation threshold sweep (`0.5`, `1.0`,
`1.5`) returned **0 trades at every threshold**, so the active threshold of `1.0`
survived that sweep by default and not by any measured result; the frozen policy
then placed **0 trades** in the test window, because all **166** signals fall
between **2023-01-02** and **2024-10-28**, before that window opens.
`summary.txt` says both in those words. How accurate the forecast is, over how
many months, and against what, is the pricing component's own published result,
which `summary.txt` now quotes rather than recomputing: level RMSE
**$1.37136/MMBtu**, MAE **$1.09144**, max|e| **$2.92569** over **39 months**, and
adjacent-month spread RMSE **$1.25014** over **38 pairs**.

**`DATA_MODE` is still `"synthetic"`.** Nothing in this repository has traded
real money, and the price table every run reads from is fabricated practice
data. The only non-zero book in the current outputs is the human decision
ledger, at **-$1,897.53** over **11 trades** and **110,000 MMBtu** of turnover,
with a **$5,981.68** maximum drawdown.

**Why that ledger flipped sign, which the result alone does not explain.** At the
merge base `41f9eff` the same ledger showed **48 trades / +$38,641.18 / $300
drawdown**. The journal it replays is unchanged. What changed is that only 4 of
the 8 traded delivery months can be priced at all, so **87 of 121** decisions now
record `refused — "No eligible recommendation existed for this identifier"`:
there is no recommendation for the decision to act on. The 11 trades that survive
are what is left, and the sign change is a coverage effect, not a performance
one.

**The systematic shadow books are empty, and not because the threshold is too
high.** An earlier version of this section said *"the systematic model has not
yet produced a trade under its own threshold"*. **That is false.** **46
candidates** of 166 signals clear `SIGNAL_SCORE_THRESHOLD` at `|score|`
**1.0521–1.9541**, and risk approves **40 units** for every one of them. The
shadow books are empty because the shadow runs over the *test* window and that
window contains **0 signals** — all 166 fall between **2023-01-02** and
**2024-10-28**, before the test window opens. Lowering
`SIGNAL_SCORE_THRESHOLD` would change nothing.

**Provenance is now split by row, not by file.** Before `c6aa6c2`, every
output file written in synthetic mode carried the plain `SYNTHETIC_BANNER`,
including files that carry the pricing model's real published output and
files that carry real Henry Hub settlement prices — which told a reader that
real data was invented. The artefacts the bridge writes now carry
`MIXED_PROVENANCE_BANNER` plus a per-row `source` column that is the actual
authority on where that row came from. A file is only stamped with the plain
`SYNTHETIC_BANNER` when every one of its rows is genuinely fabricated.

## FIXED: the stale copies of this package no longer shadow the live one

`trading/src` and `trading/src_manual_backup` were old copies of the modules
that live at `trading/waha_spread_system/src`, and they sat where `sys.path`
would find them first. `sys.path.insert(0, "<repo>/trading")` is the entry you
have to add in order to import `pricing_bridge`, and adding it made
`from src import step00_settings` resolve to `trading/src` — which returns the
pre-integration toy constants: `PER_TRADE_LOSS_BUDGET_USD = 2000.0`,
`ROUND_TRIP_COST_USD_PER_MMBTU = 0.04`, and both removed limits. Two agents on
this integration computed wrong numbers from exactly that import line.

**Which way that error runs, because this note had it backwards.** An earlier
version of this paragraph attributed an over-size of roughly five times, and a
size of about 66 units, to importing the stale $2,000 budget. It cannot do that.
`maximum_units` divides a dollar budget by a loss per unit, so a *smaller* budget
sizes *fewer* units:
`maximum_units(2000, 7,592.61) = 0` against this run's measured per-unit stress
loss — risk refuses the trade outright — and 1 unit against the pre-integration
fictional stress table's own figure. The over-size comes from mixing a **live
dollar budget with a stale per-unit figure**, and the two figures that produce the
numbers quoted are not stress losses at all:

- `maximum_units(100,000, 1,500) = 66`, where `1,500` is `MARGIN_PER_SPREAD_USD`,
  the assumed initial margin per spread unit;
- `maximum_units(100,000, 1,600) = 62`, where `1,600` is what the supplied
  fictional stress table and the archived `$0.04` round trip actually produce per
  unit.

`trading/tests/test_settings.py::test_a_smaller_budget_cannot_size_more_units`
recomputes all four of those numbers, including the `1,600`, from the archived
settings and the supplied stress table.

Both copies are **moved, not deleted** — `git mv` to `trading/_archive/src` and
`trading/_archive/src_manual_backup`. Nothing is lost, the move is reversible,
and the name `src` no longer resolves to either of them because
`trading/_archive` is not on any import path.
`trading/tests/test_settings.py::test_prepending_trading_to_sys_path_cannot_shadow_the_live_package`
reproduces the dangerous import order in a subprocess and fails if a stale copy
ever becomes importable as `src` again.

**One consequence, stated.** `trading/signal_model.py` and
`trading/signal_model_backup.py` are the teammate's single-file copies of the
same pre-integration pipeline. They are not imported by anything and they are
not touched here beyond a header comment, but their top-level
`from src import step00_settings as S` used to resolve to `trading/src`, so they
no longer run standalone from `trading/`: they raise
`ModuleNotFoundError: No module named 'src'`. The header comment on each says so,
names the toy budgets and both removed limits they still define, and points at
the live settings. Whether to delete them is their owner's call.
