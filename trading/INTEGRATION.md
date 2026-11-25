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

**What replaced them:** `trading/pricing_bridge.py` (907 lines, new). It reads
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
   CHANGED, below), for **$7,592.61** per unit. That per-unit figure is what the
   per-trade loss budget is divided by to get the size risk permits, and what a
   full-size position's own stress loss is measured with: see THE LOSS BUDGETS
   ARE A RISK APPETITE, below.

   **How much the choice of stress set is worth, measured at HEAD.** Swap
   `stress_scenarios_from_measured_error()` for `stress_scenarios_from_pricing()`
   on a pair the fan actually publishes and the worst loss per spread unit falls
   from **$7,592.61** to **$259.00** — a factor of 29 — and the size the dollar
   limits alone would permit goes from **46 units** to **1,351**. The $259.00 is the round-trip cost and nothing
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
| `PER_TRADE_LOSS_BUDGET_FRACTION` | absent (the `2,000.0` was typed) | `0.035` | **RISK APPETITE**, the desk's to set |
| `PER_TRADE_LOSS_BUDGET_USD` | `2,000.0` | `PER_TRADE_LOSS_BUDGET_FRACTION * CAPITAL_USD` = `350,000.00` | DERIVED from capital and that appetite |
| `PORTFOLIO_STRESS_BUDGET_FRACTION` | absent (the `5,000.0` was typed) | `3 * PER_TRADE_LOSS_BUDGET_FRACTION` = `0.105` | 3 concurrent full-size positions, an **ASSUMPTION** |
| `PORTFOLIO_STRESS_BUDGET_USD` | `5,000.0` | `PORTFOLIO_STRESS_BUDGET_FRACTION * CAPITAL_USD` = `1,050,000.00` | DERIVED from capital and that fraction |
| `WORST_STRESS_LOSS_PER_UNIT_USD` | absent | `7,592.61` per spread unit | **MEASURED**, read from the pricing component |
| `TARGET_POSITION_STRESS_LOSS_USD` | absent | `TARGET_SPREAD_UNITS * WORST_STRESS_LOSS_PER_UNIT_USD` = `303,704.28` | MEASURED CONSEQUENCE of the size, **not a limit** |
| `POSITION_STOP_BUDGET_USD` | absent | `0.01 * CAPITAL_USD` = `100,000.0` | the stop, split out of the loss budget |
| `MARGIN_BUDGET_USD` | `6,000.0` | `0.10 * CAPITAL_USD` = `1,000,000.0` | assumed fraction of capital |
| `ROUND_TRIP_COST_USD_PER_MMBTU` | `0.04` | `0.1036`, built up from four assumed components | **ASSUMED** — see below |
| `COMMISSION_PER_CONTRACT_SIDE_USD` | `0.0` | `2.25`, derived from two of those same components | **ASSUMED** |
| `MAX_CONCURRENT_POSITIONS` | `3` | removed entirely | desk instruction |
| `MAX_CONTRACTS_PER_DELIVERY_MONTH` | `4` | removed entirely | desk instruction |

The old `$2,000` per-trade and `$5,000` portfolio budgets were a toy book, and
the two contract-count limits are gone outright: the desk limits this book in
dollars of stress loss and margin, not by counting open tickets. Both loss
budgets are a stated share of `CAPITAL_USD` — a risk appetite that can refuse a
trade — and the share is set so the desk's target size is permitted. See the
next section for what each setting of that share costs.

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

## THE LOSS BUDGETS ARE A RISK APPETITE, and here is what each setting costs

**The traded size is six-figure MMBtu per leg.** The desk's range is roughly
**100,000 to 999,999 MMBtu** on each leg of the spread — 40 to 400 contracts at
2,500 MMBtu/contract. `TARGET_LEG_MMBTU` is the current target at **100,000**
(**40** spread units) and `MAX_TRADED_LEG_MMBTU` records the top of the range at
**999,999** (399 whole units).

**Two wrong versions came before this one, and both belong on the record.**

1. **A capital fraction too small for the book.** 1% per trade and 3% for the
   book sized `min(100,000 / 7,592.61, 40) = min(13, 40)` = **13 units = 32,500
   MMBtu per leg** — five figures against a six-figure instruction, with the
   budget binding at 98.7% of itself. The *fraction* was wrong. Making it a
   fraction was not.
2. **A budget derived from the traded size.** `PER_TRADE_LOSS_BUDGET_USD =
   TARGET_SPREAD_UNITS * WORST_STRESS_LOSS_PER_UNIT_USD`, with the book budget
   three times it. That fixed the size and destroyed the limit. The check is
   `position_stress_loss <= budget`, so at full size it read `X <= X`, and
   because **both sides scaled with the size**, no target was ever refused — at
   999,999 MMBtu per leg exactly as much as at 100,000. Only
   `MARGIN_BUDGET_USD` was left able to refuse anything. A risk limit that
   cannot bind is not a risk limit.

**What it is now.** Both budgets are a stated share of `CAPITAL_USD`, which is
what a risk appetite is: a number the desk owns, that does not move when the
position moves.

- `WORST_STRESS_LOSS_PER_UNIT_USD` = **$7,592.61** per spread unit, **MEASURED**,
  read from the pricing component's published out-of-sample error through
  `pricing_bridge.worst_stress_loss_per_unit_usd()` and never typed. This is the
  one thing in the chain that is a measurement, and it is what makes
  `step00_settings` read a file at import.
- `PER_TRADE_LOSS_BUDGET_FRACTION` = **0.035**, i.e. **3.5% of `CAPITAL_USD`**.
  **RISK APPETITE. The desk's to set.** Nothing in this model can choose it.
- `PER_TRADE_LOSS_BUDGET_USD` = `0.035 * 10,000,000` = **$350,000.00**, which
  permits **46 spread units** = **115,000 MMBtu** per leg.
- `PORTFOLIO_STRESS_BUDGET_FRACTION` = `3 * 0.035` = **0.105**, i.e. **10.5% of
  `CAPITAL_USD`**, and `PORTFOLIO_STRESS_BUDGET_USD` = **$1,050,000.00**, which
  permits **138 spread units** across the whole book. The **3** is an
  **ASSUMPTION the desk can change**: how many full-size positions may be
  stressed at once. It is not a limit on the number of open tickets — nothing
  counts positions, and `MAX_CONCURRENT_POSITIONS` stays removed.
- `TARGET_POSITION_STRESS_LOSS_USD` = `40 * 7,592.61` = **$303,704.28**, which is
  **3.04% of `CAPITAL_USD`**. This is a **measured consequence of the size**, not
  a limit: it is what the per-trade budget is checked *against* at full size. The
  gap between it and the $350,000.00 budget — about **six spread units** — is the
  headroom, and it is why the budget can refuse something.

**Where the 0.035 came from, and it is still a choice.** It is the 3.04% a
full-size position actually puts at stress, rounded up to the next half-percent
of capital. That is a way of writing down "permit today's target, refuse
materially more"; it is not a derivation, and a desk with a different appetite
should type a different number. The table further down says what the other
numbers buy.

**The size the risk model approves is 40 spread units — 100,000 MMBtu per leg,
the desk's target — for all 46 candidates.** `risk_permitted_units` is **46** and
`desk_target_units` is **40** in every row of `risk_summary.csv`, and the
approved size is `min()` of the two, so what governs size *at this target* is
still `TARGET_LEG_MMBTU`. The difference from version (2) is that the budget is
no longer equal to the thing it checks, so it has somewhere to refuse from.

| Limit | Constant | At one full-size trade | Peak over the whole run |
| --- | --- | ---: | ---: |
| Per-trade stress loss | `PER_TRADE_LOSS_BUDGET_USD` $350,000.00 | $303,704.28 — **86.8%** | $303,704.28 — **86.8%** |
| Portfolio stress loss | `PORTFOLIO_STRESS_BUDGET_USD` $1,050,000.00 | $303,704.28 — **28.9%** | $318,889.49 — **30.4%** |
| Assumed margin | `MARGIN_BUDGET_USD` $1,000,000 | $60,000 — **6.0%** | $63,000 — **6.3%** |

**Both loss budgets can refuse a trade, and this is where each one does it.** The
per-trade budget refuses anything above **46** spread units; the whole-book budget
refuses a book above **138**. `trading/tests/test_settings.py::test_each_loss_
budget_can_refuse_a_trade` asserts both edges, and
`::test_moving_the_desks_target_cannot_move_the_loss_budgets` executes this
settings file at both ends of the desk's stated range and fails if either dollar
budget moves — which is the test version (2) could not have passed.

### The dial, and what each setting of it costs

The desk said it trades **99,999 to 999,999 MMBtu per leg**.
`PER_TRADE_LOSS_BUDGET_FRACTION` is the dial that decides how much of that range
is reachable, and every setting has a price. Each row below is the worst stress
loss a full position of that size takes over the measured-error stress set, at
**$7,592.61** per spread unit.

| Leg size, MMBtu | Spread units | Worst stress loss at that size | Share of `CAPITAL_USD` | Smallest fraction that permits it | Rounded up to the next 0.005 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 100,000 | 40 | $303,704.28 | **3.04%** | `0.030370` | **`0.035`** |
| 250,000 | 100 | $759,260.69 | **7.59%** | `0.075926` | **`0.080`** |
| 500,000 | 200 | $1,518,521.38 | **15.19%** | `0.151852` | **`0.155`** |
| 999,999 | 399 | $3,029,450.15 | **30.29%** | `0.302945` | **`0.305`** |

The two fraction columns are the same quantity twice: the smallest fraction that
permits a size is that size's own stress share, because the check is `<=`, and the
last column rounds it up to the next half-percent of capital so it is a number a
desk would actually type. `0.035`, the default, is the first row's rounding.

**Stated plainly: reaching the top of the desk's range — 999,999 MMBtu per leg —
means roughly 30% of capital at stress on a single position**, and three such
positions concurrently would need a whole-book appetite of `3 * 0.302945` =
**90.88% of capital**. That
is a **risk-appetite decision the desk owns**, not something this model should
decide. The numbers above are what the decision costs; the choice is not made
here.

**What does not scale with the appetite.** `MARGIN_BUDGET_USD` is 10% of capital
and the per-spread margin it is compared against does not move with our capital at
all. At the top of the range, 399 units per leg, one position's assumed margin is
`399 * 1,500` = **$598,500** (59.9% of the margin budget) and a **second**
concurrent full-size position would breach it at $1,197,000. The `$1,500`-per-
spread figure is `MARGIN_PER_SPREAD_USD`, an **assumed initial margin** and not a
stress loss — the clearing house's number, not ours, and not yet replaced by a
venue quote — so one of the two brakes at the top of this range rests on an
unverified figure.

**An earlier version of this section said the portfolio budget was "reached first
on every sized trade", and that was wrong.** At 13 units it was a third used;
at 40 units it is under a third used. Doubling it would still move nothing.

**The per-position open-loss stop is proportional to size, its level is still
unset, and it is no longer the loss budget.** The stop is now its own constant,
`POSITION_STOP_BUDGET_USD` = `0.01 * CAPITAL_USD` = `$100,000`, spread over the
desk's target size at the rate it already had: **$2,500 per spread unit**, so a
full 40-unit position stops at exactly `$100,000` as it always did and a 13-unit
position at `$32,500`. It had to be split out of `PER_TRADE_LOSS_BUDGET_USD`: that
budget sits above a full-size position's own stress loss, and a stop set to it
could not fire before the budget was exhausted — the same inertness as the old
flat stop, in a new disguise. At $2,500 per unit the stop sits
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
the realised monthly mean in **5 of 39 months**, and is exactly zero in 34 of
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
dollar budget with a stale per-unit figure**, and **neither of the two figures
that produce the numbers quoted is this run's measured stress loss per unit.**
They are not even the same kind of quantity as each other. (The `100,000` below
is the per-trade budget as it stood then, `0.01 * CAPITAL_USD`. It is not the
per-trade budget now — that is `$350,000.00` — and the `$100,000` that survives
at HEAD is `POSITION_STOP_BUDGET_USD`, a different limit.)

- `maximum_units(100,000, 1,500) = 66`, where `1,500` is `MARGIN_PER_SPREAD_USD`,
  the assumed initial margin per spread unit. That is **not a stress loss of any
  kind** — it is the clearing house's collateral number — so 66 was never a
  risk-sized figure and nothing should quote it as one;
- `maximum_units(100,000, 1,600) = 62`, where `1,600` **is** a stress loss, but
  the one the supplied fictional stress table and the archived `$0.04` round trip
  produce per unit — a fabricated pre-integration figure, not a measurement of
  anything. 62, not 66, is the number that sentence should have had.

`trading/tests/test_settings.py::test_a_smaller_budget_cannot_size_more_units`
recomputes all four of those numbers from the supplied stress table and the
pre-integration round-trip cost. That cost used to be regexed out of the archived
settings so it was never typed; the 2026-11-24 repo cleanup moved the archive to
`bin/`, which is a recycle bin the owner may empty, and a live test must not break
when they do — so `0.04` is now a module constant carrying its provenance.

Both copies were **moved, not deleted** — `git mv` to `trading/_archive/`, and then
to `bin/trading/_archive/` in the cleanup. Nothing is lost, both moves are
reversible, and the name `src` resolves to neither of them.
`trading/tests/test_settings.py::test_no_stale_src_package_sits_beside_the_live_one`
now also asserts the archive is not back beside the live package.
`trading/tests/test_settings.py::test_prepending_trading_to_sys_path_cannot_shadow_the_live_package`
reproduces the dangerous import order in a subprocess and fails if a stale copy
ever becomes importable as `src` again.

**One consequence, since resolved.** `trading/signal_model.py` and
`trading/signal_model_backup.py` were the teammate's single-file copies of the same
pre-integration pipeline — 3,692 lines each, differing on one line, imported by
nothing. Archiving the stale `src` package broke their top-level
`from src import step00_settings as S`, so they stopped running standalone and
raised `ModuleNotFoundError: No module named 'src'`. That was recorded here as a
consequence for the owner to rule on.

They were **deleted** in the 2026-11-24 cleanup, as overlapping trading-model code,
on the owner's instruction. Each still declared the toy `$2,000` and `$5,000`
budgets and both removed position limits, so what was lost is a copy of the model
this integration replaced. Recoverable from git history at `d96dd39`.
