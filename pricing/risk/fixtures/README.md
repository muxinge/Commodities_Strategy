# SYNTHETIC risk-model fixtures

**Everything in this folder is fabricated.** No Bloomberg print, date or
contract appears in any file. Price *levels* are invented round numbers. Do not
cite any number here as a model output, a forecast, or a market observation.

Regenerate with `python ../make_fixtures.py --paths 2000 --seed 11`.

## Why these files and not the nine-scenario contract

A 95% VaR cannot be taken from nine scenarios, and four of those nine
(`warm`, `cold`, `high_production`, `low_production`) are stress labels rather
than draws from a distribution. So the core fixture is a **2,000-path set**.
`balance_contract.csv` carries the nine-scenario shape alongside it, for the
components' real schema.

| file | what it is | units |
|---|---|---|
| `book_positions.csv` | the paper book: a Waha–Henry basis calendar spread, short winter against long spring, netting to zero outright basis exposure | MMBtu, $/MMBtu |
| `curve_paths.csv` | 2,000 paths × 6 delivery months of Henry Hub, Waha basis, Waha outright at a one-month horizon | $/MMBtu |
| `pnl_paths.csv` | mark-to-market P&L per path, month and leg. Derivable from the two files above — deliberately, so you can check your own marking math | USD |
| `realized_pnl_daily.csv` | 500 trading days of realized daily P&L, with the VaR that was forecast each day and an `exception` flag | USD |
| `risk_factors.json` | three PCA factors per leg: loadings by promptness, daily vols, cross-month correlation, variance explained | $/MMBtu per day |
| `optimiser_solution.json` | expected cost, VaR, CVaR and worst case in the shape the joint optimiser reports | USD |
| `balance_contract.csv` | every component in the shared nine-scenario schema, including a synthetic `NetExports` so the identity closes | Bcf/d |

## What is realistic, and what is invented

Invented: all price levels, the book, the notional, the storage schedule, every
component level.

**Taken from measurement on the real panel**, because a fixture with the wrong
shape trains a risk model on the wrong risk:

| property | generated | measured |
|---|---:|---:|
| Henry Hub calendar-spread daily sd | 0.0176 | 0.0177 |
| Waha basis calendar-spread daily sd | 0.1676 | 0.1677 |
| basis share of spread variance | 98.9% | 98.0% |

That last row is the one that matters. **Basis carries essentially all the
calendar-spread risk, and Henry Hub almost none** — not because basis is more
volatile outright (the two legs have comparable daily vol) but because Henry
Hub months move nearly in parallel (correlation 0.97, so spreads barely move)
while basis months are only loosely tied (0.35). The generator reproduces that
*mechanism* rather than hardcoding the variance shares, so a risk model built
on it will put its risk in the right leg.

## Known, deliberate properties to find

- **The naive VaR in `realized_pnl_daily.csv` is over-confident and fails its
  own backtest.** 41 exceptions in 500 days (8.2%) against 5.0% expected;
  Kupiec LR = 9.11 against a 3.84 critical value, so unconditional coverage
  **rejects**. The forecast is a constant fitted on a calm early window while
  realized vol ranges 5,376 → 53,270 $/day. Exceptions are mildly clustered
  (10.0% chance of an exception the day after one, against 8.1% otherwise).
  This is the intended exercise, not a bug in the fixture.
- **Net storage is an input, not a position.** It appears in
  `balance_contract.csv` because the balance identity needs it, and never in
  `book_positions.csv`. The basin's ~8 Bcf monthly swing would dwarf any paper
  book; the fund holds the spread, not the cavern.
- The book nets to zero outright basis exposure, so its risk is entirely
  calendar structure. A VaR that comes out near zero means the months were
  treated as perfectly correlated.
