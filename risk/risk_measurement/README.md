# risk_measurement — Risk & Measurement (Mike)

Takes historical daily prices and proposed positions, and outputs portfolio volatility,
correlations, risk contributions, VaR, ES, and a table of backtested performance by
signal strength.

Runs on the repo's **synthetic** sample data (`trading/market_prices.csv` and `trading/signals.csv`) until the pricing model is finished.
Change `--prices` / `--signals` to point at real data later. The code stays the same.

## Run

```bash
cd risk
python -m risk_measurement                                  # sample data -> risk_measurement/output/
python -m risk_measurement --positions my_book.csv --as-of 2024-06-28 --lookback 60 --horizon 1
python -m pytest tests/test_risk_measurement.py -q          # 10 tests
python risk_model.py                                        # same as python -m risk_measurement
```

From Python:

```python
from risk_measurement import run_risk
rep = run_risk(prices_df, positions_df, as_of="2024-06-28", backtest_trades=trades_df)
print(rep.summary()); rep.var_es; rep.correlation; rep.contributions_by_position
```

## Inputs

| input | columns |
| --- | --- |
| prices | long `price_date, contract_id, settle_usd_per_mmbtu`, or wide (dates × contracts) |
| positions (spread form) | `position_id, near_contract_id, far_contract_id, direction, units` (direction +1 = buy near / sell far) |
| positions (leg form) | `position_id, contract_id, contracts` (signed); optional `multiplier_mmbtu` (default 2,500) |
| backtest trades | `signal_score, forward_pnl_after_costs_usd`, or a signal history (`forecast_date, target_date, near/far ids, direction, signal_score`) that `forward_pnl_from_signals` turns into trades |

## What each output is

| file | what it holds |
| --- | --- |
| `position_units.csv` | each leg in contracts, MMBtu, $ exposure (MMBtu × mark), and **P&L per $0.01/MMBtu** (MMBtu × 0.01) |
| `volatility_latest.csv` / `volatility_rolling.csv` | 30/60/120-session std of daily $/MMBtu changes; annualised = × √252; $ vol = × \|net MMBtu\| |
| `covariance.csv`, `correlation.csv` | daily price changes over the last `--lookback` sessions where every contract traded |
| `risk_contribution_by_contract/position.csv` | Euler split `w_i (Σw)_i / σ_p`; the parts add up to portfolio vol exactly, alongside each position's standalone vol |
| `var_es.csv` | 95/99% VaR and ES, historical (replays today's book over past changes) and parametric normal; positive numbers = losses in USD |
| `signal_buckets.csv` | trades grouped by \|signal\| into 0–0.5, 0.5–1, 1–1.5, 1.5–2, >2σ: count, average/median P&L after costs, hit rate, t-stat |
| `summary.txt` | everything above on one page, plus **REVIEW REQUIRED** when stronger signals don't earn more |

The review flag trips if any of these hold: average P&L drops between adjacent buckets
(each with ≥ `--min-bucket-trades` trades, default 5), the strongest bucket fails to beat
the weakest, the rank correlation of \|signal\| with P&L is ≤ 0, or fewer than two buckets
have enough trades to compare.

## Conventions and assumptions

- Price changes are **absolute $/MMBtu differences**, not % returns. Waha basis goes negative, so % returns break.
- A calendar spread nets to ~0 P&L per $0.01 *parallel* move. Its risk sits in the spread, which the covariance matrix captures.
- Parametric VaR/ES assume zero mean and a normal distribution. Gas has fat tails, so compare against the historical figures. Multi-day horizons use √time scaling.
- Backtest P&L: enter at the `forecast_date` settle, exit at the `target_date` settle, minus the round-trip cost per MMBtu (default 0.1036, the repo's assumed cost). It only uses prices known by the exit date.
- **Results on the sample data are fake. Don't read anything into them.**
