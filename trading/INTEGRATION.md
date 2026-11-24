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

**What replaced them:** `trading/pricing_bridge.py` (861 lines, new). It reads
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
   the remaining four are one-sided negative, so a short calendar spread
   gained in all of them — using it as a stress set collapsed the worst loss
   per spread unit from **$1,484** to **$109**. Pricing's measured error won
   instead. `stress_scenarios_from_measured_error()` builds a 12-row,
   two-sided table at run time from `pricing/waha_netback/runs/forecast/
   backtest.csv`: level RMSE **$1.37136/MMBtu**, level max|e| **$2.92569/
   MMBtu**, adjacent-month spread RMSE **$1.25014/MMBtu**, spread max
   **$2.93344/MMBtu**. The worst loss per spread unit now reconciles as
   `2.9334 * 2,500 MMBtu` (**$7,333.60**) plus the round-trip cost
   `0.1036 * 2,500 MMBtu` (**$258.95** — see ASSUMPTION CHANGED, below), for
   **$7,592.61** per unit, which sizes a trade at `100,000 / 7,592.61` → **13
   units**.

## ASSUMPTION CHANGED: the book went from a $2,000 toy to the desk's $10,000,000, and every dollar limit under it moved with it

| Constant | Old | New | Basis |
| --- | --- | --- | --- |
| `CAPITAL_USD` | absent | `10,000,000.0` | given by the desk |
| `TARGET_LEG_MMBTU` | absent | `100,000` per leg (40 contracts at 2,500 MMBtu/contract) | given by the desk |
| `PER_TRADE_LOSS_BUDGET_USD` | `2,000.0` | `0.01 * CAPITAL_USD` = `100,000.0` | assumed fraction of capital |
| `PORTFOLIO_STRESS_BUDGET_USD` | `5,000.0` | `0.03 * CAPITAL_USD` = `300,000.0` | assumed fraction of capital |
| `MARGIN_BUDGET_USD` | `6,000.0` | `0.10 * CAPITAL_USD` = `1,000,000.0` | assumed fraction of capital |
| `ROUND_TRIP_COST_USD_PER_MMBTU` | `0.04` | `0.1036`, built up from four assumed components | **ASSUMED** — see below |
| `COMMISSION_PER_CONTRACT_SIDE_USD` | `0.0` | `2.25`, derived from two of those same components | **ASSUMED** |
| `MAX_CONCURRENT_POSITIONS` | `3` | removed entirely | desk instruction |
| `MAX_CONTRACTS_PER_DELIVERY_MONTH` | `4` | removed entirely | desk instruction |

The old `$2,000` per-trade and `$5,000` portfolio budgets were a toy book.
They are now sized to the desk's real `$10,000,000`, and the two contract-count
limits are gone outright: the desk limits this book in dollars of stress loss
and margin, not by counting open tickets.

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

**The margin budget never binds and should not be read as if it does.** The
`$300,000` stress budget is reached first on every sized trade in this run, so
the `$1,000,000` margin figure is currently inert. It is a real limit sized
to real capital, but the part of it that is load-bearing today is the stress
budget, not the margin one, and the `$1,500`-per-spread margin figure it is
compared against is itself still an assumption — the clearing house's own
number, not scaled by `CAPITAL_USD`, and not yet replaced by a venue quote.

## Where this leaves the model, stated plainly

**This integration improved the plumbing, not the forecast.** The risk model
now depends on a pricing model that is `validated: false`. Over the 39 months
it can be scored on, that model's mean absolute error is **$1.091/MMBtu**
against **$0.805/MMBtu for the Waha forward read off a screen** — the model
loses to the price a trader can already see. Its nine-scenario band contains
the realised monthly mean in **4 of 39 months**, and is exactly zero in 35 of
those 39.

**The systematic model has never been evaluated out of sample.** A forecast
is only scoreable once its delivery month matures, and step08's chronological
splits are cut on daily price dates, not on maturity. That puts **training at
n=324, validation at n=9, and test at n=0** forecasts evaluated. The
validation threshold sweep (`0.5`, `1.0`, `1.5`) returned **0 trades at every
threshold**; the active threshold of `1.0` survived that sweep by default,
not by any measured result. Recutting the splits so a forecast is evaluated
in the window its delivery month actually falls in is separate work and is
**not done here**.

**`DATA_MODE` is still `"synthetic"`.** Nothing in this repository has traded
real money, and the price table every run reads from is fabricated practice
data. The only non-zero book in the current outputs is the human decision
ledger, at **-$1,897.53** over **11 trades** and **110,000 MMBtu** — every
systematic book nets to zero because the systematic model has not yet
produced a trade under its own threshold.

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
`ROUND_TRIP_COST_USD_PER_MMBTU = 0.04`, and both removed limits. On a $10M book
that sizes about 66 units instead of 13, a 5x over-size, from the most natural
import line in the repo. Two agents on this integration computed wrong numbers
that way.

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
