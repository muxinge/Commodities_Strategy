"""
CLI. From the risk/ directory:

    python -m risk_measurement                       # sample data, writes output/
    python -m risk_measurement --prices P.csv --positions POS.csv --signals S.csv \
        --as-of 2024-06-28 --lookback 120 --horizon 1 --out my_run

Writes CSVs plus summary.txt into --out (default risk_measurement/output).
"""
import argparse
from pathlib import Path

import pandas as pd

from .core import forward_pnl_from_signals, price_matrix, rolling_volatility, run_risk

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def _first_existing(*candidates: Path) -> Path:
    """Sample files live in different places on different branches; take the first that exists."""
    return next((c for c in candidates if c.exists()), candidates[0])


SAMPLE_PRICES = _first_existing(REPO / "trading" / "market_prices.csv",
                                REPO / "trading" / "waha_spread_system" / "data" / "synthetic" / "market_prices.csv")
SAMPLE_SIGNALS = _first_existing(REPO / "trading" / "signals.csv",
                                 REPO / "trading" / "waha_spread_system" / "output" / "signals" / "signals.csv")
SAMPLE_POSITIONS = HERE / "sample_positions.csv"


def read_csv(path) -> pd.DataFrame:
    """Read a CSV, skipping the repo's leading '# *** SYNTHETIC ...' banner line if present."""
    with open(path, encoding="utf-8-sig") as f:
        first = f.readline()
    return pd.read_csv(path, encoding="utf-8-sig", skiprows=1 if first.startswith("#") else 0)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prices", default=SAMPLE_PRICES)
    ap.add_argument("--positions", default=SAMPLE_POSITIONS)
    ap.add_argument("--signals", default=SAMPLE_SIGNALS,
                    help="signal history (signal_score, direction, near/far ids, forecast/target dates); "
                         "'none' to skip the bucket table")
    ap.add_argument("--trades", help="pre-computed backtest trades with signal_score and "
                                     "forward_pnl_after_costs_usd (overrides --signals)")
    ap.add_argument("--as-of", default=None, help="default: last session on which every position leg has a price")
    ap.add_argument("--lookback", type=int, default=120)
    ap.add_argument("--horizon", type=int, default=1)
    ap.add_argument("--units", type=float, default=40, help="spread units per backtested trade")
    ap.add_argument("--min-bucket-trades", type=int, default=5)
    ap.add_argument("--out", default=HERE / "output")
    a = ap.parse_args(argv)

    prices = read_csv(a.prices)
    positions = read_csv(a.positions)
    wide = price_matrix(prices)

    as_of = a.as_of
    if as_of is None:  # last session on which every leg in the book still has a price
        legs = pd.unique(positions.filter(regex="contract_id$").to_numpy().ravel())
        as_of = wide[list(legs)].dropna().index.max()

    trades = None
    if a.trades:
        trades = read_csv(a.trades)
    elif str(a.signals).lower() != "none" and Path(a.signals).exists():
        trades = forward_pnl_from_signals(read_csv(a.signals), wide, units=a.units)

    rep = run_risk(wide, positions, as_of=as_of, lookback=a.lookback, horizon_days=a.horizon,
                   backtest_trades=trades, min_bucket_trades=a.min_bucket_trades)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rep.units.to_csv(out / "position_units.csv", index=False)
    rep.volatility.to_csv(out / "volatility_latest.csv", index=False)
    rolling_volatility(wide[sorted(rep.units.contract_id.unique())]).to_csv(
        out / "volatility_rolling.csv", index=False)
    rep.covariance.to_csv(out / "covariance.csv")
    rep.correlation.to_csv(out / "correlation.csv")
    rep.contributions_by_contract.to_csv(out / "risk_contribution_by_contract.csv", index=False)
    rep.contributions_by_position.to_csv(out / "risk_contribution_by_position.csv", index=False)
    rep.var_es.to_csv(out / "var_es.csv", index=False)
    if rep.signal_buckets is not None:
        rep.signal_buckets.table.to_csv(out / "signal_buckets.csv", index=False)
        trades.to_csv(out / "backtest_trades.csv", index=False)
    text = rep.summary()
    banner = ""
    if Path(a.prices).resolve() == SAMPLE_PRICES.resolve():
        banner = "*** SYNTHETIC PRACTICE PRICES - NOT REAL MARKET DATA ***\n"
    (out / "summary.txt").write_text(banner + text + "\n", encoding="utf-8")
    print(banner + text)
    print(f"\nWrote outputs to {out}")


if __name__ == "__main__":
    main()
