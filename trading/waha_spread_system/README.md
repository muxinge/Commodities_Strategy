# Waha basis calendar spread — sizing, limits, and a decision record

A trading system around the Waha basis forecast that `pricing/waha_netback`
publishes: signal, risk sizing, a recommendation card a human has to approve, a
paper ledger that replays approved decisions, and a validation pass over the
trading policy.

**`DATA_MODE = "synthetic"`.** The price table every run reads is fabricated
practice data (seed `42`, tickers `FICTIONAL_<month>`). Nothing in this
directory has traded real money. The two real desk trades live in
`trading/book/trades.csv`, outside this system — see the last section.

## What this is, and the one thing it deliberately does not do

**It does not forecast.** This system used to fit its own pooled least-squares
price model on production, storage and congestion predictors, and used to score
that forecast itself. Both halves were deleted, because `pricing/waha_netback`
owns them. What survives is what the pricing model does not do: netting exact
contracts, stress sizing, dollar limit checks, a written decision record, and an
evaluation of a trading *policy* rather than a price.

`trading/pricing_bridge.py` is the seam. `trading/INTEGRATION.md` is the record
of every deleted function, constant and artefact, and of the four points where
the two models disagreed — read it before reintroducing anything.

The traded instrument is a WAH calendar spread: one contract in each of two
delivery months, `2,500 MMBtu` per contract, settling on the IFERC Waha monthly
index minus the matching NYMEX Henry Hub final settlement. So the forecast it
reads is a **basis**, not an outright.

## How to run it

`cd` into this directory first. It is mandatory: every module does
`from src import step00_settings`, which resolves from here and nowhere else.

```bash
cd trading/waha_spread_system
../../.venv/bin/python -m src.step08_validation     # runs the whole pipeline
```

Each step calls its own prerequisites, so `step08` alone runs everything from
data loading onward and rewrites all of `output/`. Steps 02 through 08 each have
a `main()` and a `__main__`, so any one of them can also be run on its own and
will pull in what it needs:

| command | writes |
| --- | --- |
| `-m src.step02_load_and_check_data` | `output/data_quality.txt`, `output/RUN_MODE.txt` |
| `-m src.step03_pricing_model` | `output/forecasts/` — 6 files, including the coverage decision per contract |
| `-m src.step04_trading_signals` | `output/signals/signals.csv`, `pair_spread_forecasts.csv`, `data_gaps.csv` |
| `-m src.step05_risk_model` | `output/risk/risk_checks.csv`, `risk_summary.csv`, `scenario_results.csv` |
| `-m src.step06_recommendations` | `output/recommendations/` — one dated `.md` card per candidate, plus an index |
| `-m src.step07_paper_ledger` | `output/ledger/positions.csv`, `daily_marks.csv`, `decision_log.csv` |
| `-m src.step08_validation` | `output/validation/` — 9 files, including `summary.txt` |

`step00_settings` and `step01_helpers` are not entry points. `step00_settings`
does file I/O at import, because the per-unit stress loss it reports is read
from the pricing component through the bridge rather than typed.

What a full run prints and writes, measured: 341 dated contract forecasts over
682 forecast rows, 4 of 8 contracts priced, 166 pair signals of which 46 pass
every filter, 46 risk assessments, 46 recommendation cards, 11 ledger positions.

### Regenerating the inputs

```bash
cd trading/waha_spread_system
../../.venv/bin/python make_synthetic_data.py    # overwrites data/synthetic/*.csv
../../.venv/bin/python make_templates.py         # empty headers into data/templates/
```

**The seven input tables are committed rather than regenerated**, and the reason
is worth stating. Re-running `make_synthetic_data.py` at HEAD reproduces six of
the seven byte for byte — `contracts`, `market_prices`, `human_decisions`,
`pipeline_events`, `stress_scenarios`, `trading_calendar`. `fundamentals.csv`
comes back with **27 of its 2,890 rows differing in the last bit of a float**
(`10.21190085891781` against `10.211900858917812`, one ULP apart; row order is
unchanged). That is enough to make a byte comparison fail and not enough to move
any downstream figure, so the committed copies are the reference and the
generator is kept for provenance.

`make_synthetic_data.py` was recovered from an archive that held the only
working copy; the tracked file beside it was a two-line stub that raised.

## How to test it

```bash
.venv/bin/python -m pytest trading/tests -q      # 106 passed, ~90 s
```

**From the repo root, not from this directory.** The test files do their own
`sys.path` work, and they cover the bridge and the integration note as well as
this package. There is no single whole-repo pytest command — suites in this repo
collide on duplicate module basenames and must be run one component at a time.

| file | tests | what it holds to account |
| --- | ---: | --- |
| `../tests/test_settings.py` | 22 | that each loss budget can refuse a trade, and that moving the desk's target cannot move either budget |
| `../tests/test_pricing_bridge.py` | 46 | the bridge against the live pricing component, including that the published nowcast history still matches `compare.netback_history` |
| `../tests/test_provenance_and_validation.py` | 20 | the per-row provenance rule, walked over every CSV in `output/` |
| `../tests/test_integration_note.py` | 12 | every numeric claim in `trading/INTEGRATION.md`, recomputed |

The last two are why a wrong number here fails rather than merely reads wrong.

## Dependencies

Python 3.12, `pandas >= 2.2`, `numpy >= 1.26`, `pytest >= 8`, from the one venv
at the repo root (`.venv/bin/python`). No network call, no broker connection, no
AMPL, and no optional extras.

The one external dependency is the pricing component's published run. The bridge
reads `pricing/waha_netback/runs/forecast/waha_netback.csv`, `backtest.csv` and
`metrics.json`, plus `pricing/market_data/ngz` for the Henry Hub settles that
turn a nowcast outright into the basis the WAH contract settles on. All of those
are committed, so a fresh clone runs. They are read by path; this system never
imports a pricing component as a package.

## Design decisions

### The loss budgets are a share of capital, and they can refuse a trade

`PER_TRADE_LOSS_BUDGET_FRACTION = 0.035` of `CAPITAL_USD = $10,000,000`, so
**$350,000** per position, and `3 × 0.035 = 0.105` for the book, so
**$1,050,000**. Against a measured **$7,592.61** of stress loss per spread unit
that permits **46** units per trade and **138** across the book. The desk's
target is **40** units (100,000 MMBtu a leg, 40 contracts a leg), which puts
**$303,704.28 — 3.04% of capital** at stress, so the budget binds at 86.8% of
itself and has somewhere to refuse from.

A previous version derived the budget from the traded size
(`TARGET_SPREAD_UNITS × WORST_STRESS_LOSS_PER_UNIT_USD`). The check is
`position_stress_loss <= budget`, so at full size it read `X <= X`, and because
both sides scaled with the size nothing was ever refused — at 999,999 MMBtu a
leg exactly as much as at 100,000. That was a real defect and it was reversed. A
risk appetite is a number the desk owns that does not move when the position
moves. `trading/tests/test_settings.py` executes this settings file at both ends
of the desk's stated range and fails if either dollar budget shifts.

The `0.035` is a **choice**, not a derivation: it is the 3.04% a full-size
position actually costs, rounded up to the next half-percent of capital.
`INTEGRATION.md` tabulates what the other settings of that dial buy.

### The stress table is the pricing model's measured error, not its scenario fan

`pricing_bridge.stress_scenarios_from_measured_error()` builds a **13-row**,
two-sided table at run time from the component's published backtest: level RMSE
`$1.37136`, level max|e| `$2.92569`, adjacent-month spread RMSE `$1.25014`,
spread max `$2.93344` per MMBtu, over 39 months and 38 adjacent pairs,
2022-02 to 2025-04. It replaces the 7 fabricated rows that ship in
`data/synthetic/stress_scenarios.csv`.

The nine-scenario forecast fan is **not** a stress set, and the difference is
measurable. Five of the nine are exactly zero in every published month and the
other four are one-sided negative, so a short calendar spread — which every
candidate in this book is — gained in all of them, leaving the round-trip cost
as the only surviving "stress". Swapping the fan back in collapses the worst
loss per spread unit from **$7,592.61 to $259.00**, a factor of 29, and the size
the dollar limits alone would permit from 46 units to over a thousand. A
scenario fan answers "how wide is my forecast"; a stress set answers "what if
something I did not forecast happens".

### Provenance is per row, not per file

Fabricated practice data carries the plain `SYNTHETIC_BANNER`. Files that carry
the pricing model's real output, or real Henry Hub settlements, carry
`MIXED_PROVENANCE_BANNER` instead and name the per-row `source` column as the
authority. Stamping a model's output as fabricated told the reader real data was
invented, which is a different lie from the one the banner exists to prevent.
The audit in `../tests/test_provenance_and_validation.py` walks every CSV under
`output/` and fails if a file's banner claims fabrication over model output.

### Nothing counts tickets

`MAX_CONCURRENT_POSITIONS` and `MAX_CONTRACTS_PER_DELIVERY_MONTH` were removed
at the desk's instruction: this book is limited in dollars of stress loss and
margin, not by counting open positions or contracts in a month. Both quantities
are still reported in `risk_summary.csv`; neither is a limit. Do not reintroduce
either without a stated dollar rationale.

### A delivery month resolves only to itself

The pricing model's forward fan covers the six months after its own run; this
system's contracts are earlier, and the intersection is empty. So the historical
months come from the component's nowcast history instead, and a month present in
neither place gets **no forecast at all** rather than being matched to the same
calendar month of a different year. That is a label collision, not a forecast.
`output/forecasts/pricing_coverage.csv` records the decision for all 8
contracts, so a missing one is visible: 4 are priced (2024-06, 2024-07, 2024-12,
2025-01) and 4 are not (2025-06, 2025-07, 2025-12, 2026-01).

### Costs are an assumption, built from four named parts

`ROUND_TRIP_COST_USD_PER_MMBTU = 0.1036` is `4 × (0.015 half-spread + 0.010
slippage + 0.0005 exchange + 0.0004 brokerage)`, and the commission of
`$2.25` per contract per side is derived from the same two fee terms. **Every
term is assumed, none is measured**, because the only Waha series this repo
holds with a bid/ask is a published index assessment rather than an order book —
33% of its rows quote a spread wider than $0.25/MMBtu against roughly $2 gas.
Building the total from four parts means a reader can see which part is weak and
replace that one. What would replace them: intraday quotes from the venue, or
the desk's own fills against the arrival mid.

## What is not true of this yet

**The forecast it consumes is a nowcast, not a forecast.** `682 of 682` forecast
rows were issued after their own decision date, and a nowcast is additionally
priced from its own month's realised balance and realised Gulf Coast settle, so
it knows things a forecaster at the decision date could not. Every row carries
`forecast_issued_after_decision` and `pricing_kind`, and `step03` prints the
count on every run.

**The signal is partly a cross-series offset.** The forecast level is a real
basis for a real delivery month; the price it is differenced against is this
run's own fabricated contract settlement. The two share only a month label, so
the gap between them *is* the signal: `|forecast − traded price|` averages
**0.9522** and reaches **2.6155 USD/MMBtu** over 341 rows, and all 46 candidates
are short at the identical `forecast_spread = −0.1331` against market spreads of
+1.18 to +2.31. Every forecast row carries a `cross_series_caveat`.

**The trading policy has never been tested out of sample.** The chronological
windows are cut on daily price dates — training 2023-01-02 to 2024-10-17,
validation to 2025-05-26, test to 2025-12-31 — while all **166** signals fall
between **2023-01-02 and 2024-10-28**. So the test window holds **0** signals
and the frozen policy placed **0** trades in it. The validation threshold sweep
over `(0.5, 1.0, 1.5)` also returned **0 trades at every threshold**, so the
active threshold of `1.0` survived a tie among three empty results rather than
any measured P&L. Lowering it would change nothing: 46 candidates already clear
it at `|score|` 1.0521 to 1.9541, and risk approves 40 units for each.

**The pricing model underneath is `validated: false` and loses to the screen.**
Over the 39 months it can be scored on, its mean absolute error is
**$1.091/MMBtu** against **$0.805/MMBtu for the Waha forward a trader can read
off a screen**. Its band contains the realised monthly mean in 4 of 39 months
and is exactly zero in 35 of them. This system's plumbing improved; the forecast
did not.

**There is no VaR.** `summary.txt` says so in those words: *"No 99% VaR is
estimated here."* What exists is the 13-row stress table above and a one-day
dollar volatility of roughly **$1,612 to $2,396** computed on 40 to 60 daily
changes, against a `MIN_OBSERVATIONS_FOR_99_VAR` of 500. The risk model's own
comment calls a covariance figure a diagnostic and not a sizing limit, and
nothing sizes on it.

**The only non-zero book is the human decision ledger**, at **−$1,897.53** over
**11 trades**, 44 contract sides and 110,000 MMBtu of turnover, with a
**$5,981.68** maximum drawdown and 0 limit-breach days. The systematic shadow
books are empty for the window reason above, not because the threshold is too
high. `INTEGRATION.md` explains why that ledger's sign flipped: 87 of 121
supplied decisions now record *refused — no eligible recommendation existed*,
because only 4 of 8 traded months can be priced at all, so the sign change is a
coverage effect rather than a performance one.

**The practice calendar is weekdays**, not a verified exchange holiday schedule,
and the stress multiple of up to 3× round-trip cost on a difficult liquidation
is an assumption — the pricing components publish nothing about liquidation
cost. The `$1,500` initial margin per spread unit is likewise assumed, not an
exchange quotation, and at the top of the desk's range it is one of only two
limits still able to bind.

## The two real desk trades

`trading/book/trades.csv` is a hand-kept record of **two real positions**, and
it is deliberately outside this system: nothing in `src/` reads it, and no code
in the repository does. It is kept apart from the synthetic practice book so a
fabricated price can never be marked against a real trade.

Both were decided **2026-11-23** — long Dec 2026 against short Mar 2027 at
11:14, and long Jan 2027 against short May 2027 at 11:15 — at **100,000 MMBtu
per leg**, 40 contracts a leg at the 2,500 MMBtu contract size.

**`entry_basis_usd_per_mmbtu` is empty on all four legs, marked
`PENDING_DESK_FILL`.** The desk filled intraday and this repository holds no
intraday Waha quote. The last real close before the decisions was Friday
2026-11-20 (FBWAM Z26 −1.394, F27 −1.094, H27 −1.455, K27 −1.642); those are
recorded in the file's header as context and are explicitly **not** the fills.
Writing the nearest settlement mark into the entry column would misstate the
cost basis, so the column stays empty until the desk supplies the levels.

**P&L on these two trades cannot be computed and is not tracked.** There is no
entry level to mark against. Nothing in `output/` includes them.

## Layout

| path | what it is |
| --- | --- |
| `src/step00_settings.py` | every adjustable choice, each labelled GOVERNANCE CHOICE, ASSUMPTION, DERIVED or MEASURED |
| `src/step01_helpers.py` | date and release-time handling, auditable formulas, labelled CSV writing |
| `src/step02_load_and_check_data.py` | reads the seven local tables, refuses unsafe combinations, never fills a missing price |
| `src/step03_pricing_model.py` | attaches the pricing model's published basis to each contract and decision date; fits nothing |
| `src/step04_trading_signals.py` | the candidate pairs, the entry filters, the cost test, the signal score and its measured denominator |
| `src/step05_risk_model.py` | contract netting, the 13 joint scenarios, the dollar limits, the permitted unit count |
| `src/step06_recommendations.py` | one dated Markdown card per candidate, with unavailable printed as unavailable |
| `src/step07_paper_ledger.py` | replays approved decisions in date order, rechecking risk at each entry |
| `src/step08_validation.py` | the trading-policy evaluation, the threshold sweep, cost sensitivity, `summary.txt` |
| `make_synthetic_data.py` | regenerates the seven fabricated input tables from seed `42` |
| `make_templates.py` | writes empty standardised headers for manual real-mode entry |
| `data/synthetic/` | the seven committed input tables, every row marked `SYNTHETIC` |
| `output/` | the last full run, committed, and walked by the provenance audit |
| `../pricing_bridge.py` | the only reader of the pricing components; forecast, uncertainty scale and stress table |
| `../INTEGRATION.md` | what was deleted, what the two models disagreed about, and what each limit costs |
| `../book/trades.csv` | the two real desk trades, entry levels pending |
