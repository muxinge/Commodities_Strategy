# trading/ — the risk and execution half

Four things live here, and they are governed differently. Read this page for
which is which, then the component README for how to run it.

| path | what it is | rule |
| --- | --- | --- |
| `waha_spread_system/` | the trading system: signal, risk sizing, recommendation cards, paper ledger, validation. [Its own README](waha_spread_system/README.md) | `DATA_MODE = "synthetic"`. Fabricated practice prices. Nothing in it has traded real money |
| `pricing_bridge.py` | the seam to `pricing/`: 903 lines, 20 public functions, reads only | the **only** reader of the pricing components. Imported, never copied |
| `book/trades.csv` | **two real desk trades**, decided 2026-11-23 | real positions, entry levels pending. No code reads it |
| `INTEGRATION.md` | the record of joining the risk model to the pricing model | load-bearing: `tests/test_integration_note.py` recomputes 12 of its numeric claims |
| `tests/` | 106 tests across four files | run from the **repo root**, not from here |

## The two commands

```bash
cd trading/waha_spread_system
../../.venv/bin/python -m src.step08_validation     # whole pipeline; each step chains its prerequisites
```

```bash
.venv/bin/python -m pytest trading/tests -q         # from the repo root: 106 passed, ~90 s
```

The working directory matters in both cases and in opposite directions. The
pipeline only resolves `from src import step00_settings` from inside
`waha_spread_system/`; the tests do their own `sys.path` work and are collected
from the repo root. There is no whole-repo pytest command — suites in this
repository collide on duplicate test-module basenames and are run one component
at a time.

Dependencies are the root venv and nothing else: Python 3.12, `pandas >= 2.2`,
`numpy >= 1.26`, `pytest >= 8`. No network, no broker, no AMPL.

## What the bridge carries, and what it refuses to

`pricing_bridge.py` hands the trading system three things from
`pricing/waha_netback`'s published run — a basis forecast, an uncertainty scale,
and a 13-row stress table built from the component's **measured** out-of-sample
error. It writes nothing and fits nothing.

It exists because the trading system's own price forecaster was deleted: the
pricing model owns forecasting, and where the two overlapped the trading side's
copy went. Two things the bridge deliberately will not do:

- **Substitute a delivery month.** A month resolves to itself, in the forward
  fan or the nowcast history, or it gets no forecast. Matching a 2024 contract
  to the same calendar month of 2026 is a label collision.
- **Use the scenario fan as a stress set.** A fan measures forecast width, a
  stress set measures an unforecast shock. Using the fan understates the worst
  loss per spread unit by a factor of 29 — $259.00 against $7,592.61 — because
  five of its nine scenarios are exactly zero and the rest are one-sided.

What it carries is **not validated and not better than the market**: over the 39
months it can be scored on, the netback model's mean absolute error is
$1.091/MMBtu against $0.805 for the Waha forward read off a screen.

## The real trades are kept apart on purpose

`book/trades.csv` holds two positions at 100,000 MMBtu per leg with
`entry_basis_usd_per_mmbtu` empty and `entry_price_status =
PENDING_DESK_FILL`. The desk filled intraday and this repository holds no
intraday Waha quote, so the entry column stays empty rather than carrying a
settlement mark that would misstate the cost basis. P&L on them cannot be
computed and is not tracked. Nothing under `waha_spread_system/output/` includes
them, and no module imports the file — it is separate so a fabricated price can
never be marked against a real trade.

## Before changing anything here

`INTEGRATION.md` names every function, constant and artefact that was deleted
when the two models were joined, the four points where they disagreed, and what
each dollar limit costs at each setting. Several things in this directory look
like omissions and are decisions: there is no second forecast, no second
forecast score, no position-count limit, and no VaR. The note says why for each.
