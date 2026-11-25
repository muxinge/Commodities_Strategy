"""
Risk and measurement for the Waha calendar-spread book.

Accepts historical daily settlement prices and a set of proposed positions,
and returns:

  1. position units     contracts, MMBtu, dollar exposure, P&L per $0.01/MMBtu
  2. rolling volatility 30/60/120-session std of daily price changes
  3. cov / corr         from daily price changes on complete common sessions
  4. portfolio vol      sqrt(w' Σ w), w = signed MMBtu exposure per contract
  5. risk contribution  w_i (Σw)_i / σ_p per contract and per position (sums to σ_p)
  6. VaR 95 / 99        historical (replayed P&L) and parametric (normal)
  7. Expected Shortfall mean loss beyond VaR, both methods
  8. signal buckets     average forward P&L after costs by |signal| bucket,
                        with a review flag when stronger signals don't earn more

Price changes are absolute USD/MMBtu differences, not percentage returns:
Waha basis is routinely negative, so a percentage return is meaningless.

Pure numpy / pandas plus the standard library. Nothing here reads a file;
see __main__.py for the CLI that wires in CSVs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import NormalDist

import numpy as np
import pandas as pd

DEFAULT_MULTIPLIER_MMBTU = 2_500          # NYMEX-style 2,500 MMBtu per contract
TICK_USD_PER_MMBTU = 0.01                 # the "$0.01 move" every risk number is quoted in
VOL_WINDOWS = (30, 60, 120)
CONFIDENCE_LEVELS = (0.95, 0.99)
TRADING_DAYS_PER_YEAR = 252
SIGNAL_BUCKET_EDGES = (0.0, 0.5, 1.0, 1.5, 2.0, np.inf)
SIGNAL_BUCKET_LABELS = ("0-0.5sd", "0.5-1sd", "1-1.5sd", "1.5-2sd", ">2sd")


# --------------------------------------------------------------------------
# Inputs
# --------------------------------------------------------------------------
def price_matrix(prices: pd.DataFrame,
                 date_col: str = "price_date",
                 contract_col: str = "contract_id",
                 price_col: str = "settle_usd_per_mmbtu") -> pd.DataFrame:
    """Long price table -> wide (dates x contracts). A wide frame passes through."""
    if {date_col, contract_col, price_col}.issubset(prices.columns):
        if prices.duplicated([date_col, contract_col]).any():
            raise ValueError("Duplicate (date, contract) price rows.")
        wide = prices.pivot(index=date_col, columns=contract_col, values=price_col)
    else:
        wide = prices.copy()
    wide.index = pd.to_datetime(wide.index)
    return wide.sort_index().astype(float)


def position_legs(positions: pd.DataFrame,
                  multipliers: dict[str, float] | None = None) -> pd.DataFrame:
    """Normalise proposed positions to one row per (position_id, contract) leg.

    Two input shapes are accepted:
      * spread form: position_id, near_contract_id, far_contract_id, direction (+1/-1), units
        direction +1 = long near / short far (buy the spread), -1 = the reverse.
        units = spread units, i.e. contracts on each leg.
      * leg form:    position_id, contract_id, contracts (signed)
    """
    multipliers = multipliers or {}
    pos = positions.copy()
    if "position_id" not in pos.columns:
        pos["position_id"] = [f"P{i + 1}" for i in range(len(pos))]

    if {"near_contract_id", "far_contract_id", "direction", "units"}.issubset(pos.columns):
        bad = ~pos["direction"].isin([1, -1])
        if bad.any():
            raise ValueError("direction must be +1 or -1.")
        near = pos.assign(contract_id=pos["near_contract_id"],
                          contracts=pos["direction"] * pos["units"], leg="near")
        far = pos.assign(contract_id=pos["far_contract_id"],
                         contracts=-pos["direction"] * pos["units"], leg="far")
        legs = pd.concat([near, far], ignore_index=True)
    elif {"contract_id", "contracts"}.issubset(pos.columns):
        legs = pos.assign(leg=pos.get("leg", "leg"))
    else:
        raise ValueError("positions need spread columns (near_contract_id, far_contract_id, "
                         "direction, units) or leg columns (contract_id, contracts).")

    if "multiplier_mmbtu" not in legs.columns:
        legs["multiplier_mmbtu"] = np.nan
    legs["multiplier_mmbtu"] = legs["multiplier_mmbtu"].fillna(
        legs["contract_id"].map(multipliers)).fillna(DEFAULT_MULTIPLIER_MMBTU)
    legs["contracts"] = legs["contracts"].astype(float)
    return legs[["position_id", "leg", "contract_id", "contracts", "multiplier_mmbtu"]].reset_index(drop=True)


# --------------------------------------------------------------------------
# 1. One set of units for everything
# --------------------------------------------------------------------------
def position_units(legs: pd.DataFrame, prices_wide: pd.DataFrame,
                   as_of: pd.Timestamp | None = None) -> pd.DataFrame:
    """Contracts, MMBtu, dollar exposure and P&L per $0.01/MMBtu for each leg.

    dollar_exposure_usd = signed MMBtu * latest settle (signed; basis can be < 0)
    pnl_per_tick_usd    = signed MMBtu * $0.01  (what a one-cent rise does to the leg)
    """
    px = prices_wide.loc[:as_of] if as_of is not None else prices_wide
    out = legs.copy()
    out["mmbtu"] = out["contracts"] * out["multiplier_mmbtu"]
    last_px = {c: (px[c].dropna().iloc[-1] if c in px and px[c].notna().any() else np.nan)
               for c in out["contract_id"]}
    out["mark_usd_per_mmbtu"] = out["contract_id"].map(last_px)
    out["dollar_exposure_usd"] = out["mmbtu"] * out["mark_usd_per_mmbtu"]
    out["abs_notional_usd"] = out["dollar_exposure_usd"].abs()
    out["pnl_per_tick_usd"] = out["mmbtu"] * TICK_USD_PER_MMBTU
    return out


def net_exposure(units: pd.DataFrame) -> pd.Series:
    """Signed MMBtu netted by contract — the w vector every risk number uses."""
    return units.groupby("contract_id")["mmbtu"].sum()


# --------------------------------------------------------------------------
# 2. Rolling historical volatility
# --------------------------------------------------------------------------
def daily_changes(prices_wide: pd.DataFrame) -> pd.DataFrame:
    """Day-over-day USD/MMBtu changes, per contract, on that contract's own sessions."""
    return prices_wide.apply(lambda s: s.dropna().diff()).reindex(prices_wide.index)


def rolling_volatility(prices_wide: pd.DataFrame, windows=VOL_WINDOWS,
                       min_fraction: float = 0.8) -> pd.DataFrame:
    """Long table: date, contract, window, daily vol (USD/MMBtu), annualised vol.

    A window needs `min_fraction` of its sessions present or it is left NaN.
    """
    chg = daily_changes(prices_wide)
    frames = []
    for w in windows:
        vol = chg.rolling(w, min_periods=int(np.ceil(w * min_fraction))).std()
        long = vol.stack().rename("daily_vol_usd_per_mmbtu").reset_index()
        long.columns = ["date", "contract_id", "daily_vol_usd_per_mmbtu"]
        long["window"] = w
        frames.append(long)
    out = pd.concat(frames, ignore_index=True)
    out["annual_vol_usd_per_mmbtu"] = out["daily_vol_usd_per_mmbtu"] * np.sqrt(TRADING_DAYS_PER_YEAR)
    return out[["date", "contract_id", "window", "daily_vol_usd_per_mmbtu", "annual_vol_usd_per_mmbtu"]]


def latest_volatility(prices_wide: pd.DataFrame, contracts, as_of=None,
                      windows=VOL_WINDOWS) -> pd.DataFrame:
    """Vol per contract at `as_of` for each window, in USD/MMBtu/day (one row per contract)."""
    chg = daily_changes(prices_wide).loc[:as_of, list(contracts)]
    rows = {}
    for w in windows:
        tail = chg.tail(w)
        rows[f"vol_{w}d_usd_per_mmbtu"] = tail.std()
        rows[f"obs_{w}d"] = tail.notna().sum()
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# 3. Covariance / correlation
# --------------------------------------------------------------------------
def covariance_matrix(prices_wide: pd.DataFrame, contracts, as_of=None,
                      lookback: int = 120, min_obs: int = 20):
    """Covariance and correlation of daily changes over the last `lookback` common sessions.

    Only sessions where every contract has a change are used, so the matrix is
    positive semi-definite by construction. Returns (cov, corr, changes_used).
    """
    contracts = list(contracts)
    missing = [c for c in contracts if c not in prices_wide.columns]
    if missing:
        raise ValueError(f"No price history for: {missing}")
    chg = daily_changes(prices_wide).loc[:as_of, contracts].dropna(how="any").tail(lookback)
    if len(chg) < min_obs:
        raise ValueError(f"Only {len(chg)} common sessions (< {min_obs}) for {contracts}.")
    return chg.cov(), chg.corr(), chg


# --------------------------------------------------------------------------
# 4/5. Portfolio vol and risk contributions
# --------------------------------------------------------------------------
def portfolio_volatility(w: pd.Series, cov: pd.DataFrame) -> float:
    """Daily dollar vol = sqrt(w' Σ w), w in MMBtu, Σ in (USD/MMBtu)^2."""
    w = w.reindex(cov.index).fillna(0.0).to_numpy()
    return float(np.sqrt(max(w @ cov.to_numpy() @ w, 0.0)))


def risk_contributions(units: pd.DataFrame, cov: pd.DataFrame):
    """Euler decomposition of portfolio vol.

    marginal_i  = (Σw)_i / σ_p           USD of vol per extra MMBtu
    component_i = w_i * marginal_i       USD; components sum exactly to σ_p
    Returned per contract (netted) and per position (legs summed).
    """
    w = net_exposure(units).reindex(cov.index).fillna(0.0)
    sigma = portfolio_volatility(w, cov)
    sw = cov.to_numpy() @ w.to_numpy()
    marginal = pd.Series(sw / sigma if sigma > 0 else np.zeros_like(sw), index=cov.index)
    standalone = pd.Series(np.sqrt(np.diag(cov.to_numpy())) * w.abs().to_numpy(), index=cov.index)

    by_contract = pd.DataFrame({
        "net_mmbtu": w,
        "standalone_vol_usd": standalone,
        "marginal_vol_usd_per_mmbtu": marginal,
        "component_vol_usd": w * marginal,
    })
    by_contract["pct_of_portfolio_vol"] = (by_contract["component_vol_usd"] / sigma) if sigma > 0 else 0.0

    # Per position: Σ over its legs of leg_mmbtu * marginal. Still sums to σ_p.
    leg = units.assign(component_vol_usd=units["mmbtu"] * units["contract_id"].map(marginal))
    by_position = leg.groupby("position_id").agg(
        gross_mmbtu=("mmbtu", lambda s: s.abs().sum()),
        component_vol_usd=("component_vol_usd", "sum"))
    by_position["standalone_vol_usd"] = [
        portfolio_volatility(g.groupby("contract_id")["mmbtu"].sum(), cov)
        for _, g in units.groupby("position_id")]
    by_position["pct_of_portfolio_vol"] = (by_position["component_vol_usd"] / sigma) if sigma > 0 else 0.0
    return sigma, by_contract, by_position.reset_index()


# --------------------------------------------------------------------------
# 6/7. VaR and Expected Shortfall
# --------------------------------------------------------------------------
def pnl_history(w: pd.Series, changes: pd.DataFrame) -> pd.Series:
    """Daily P&L the current book would have made on each historical session."""
    return changes[w.index].fillna(0.0) @ w


def var_es(w: pd.Series, cov: pd.DataFrame, changes: pd.DataFrame,
           levels=CONFIDENCE_LEVELS, horizon_days: int = 1) -> pd.DataFrame:
    """VaR and ES as positive loss numbers in USD.

    historical : empirical quantile of replayed P&L; ES = mean of losses at or beyond VaR
    parametric : normal, zero mean; VaR = z σ, ES = σ φ(z)/(1-α)
    Multi-day horizons use sqrt-of-time scaling on both (stated, not hidden).
    """
    w = w.reindex(cov.index).fillna(0.0)
    sigma = portfolio_volatility(w, cov)
    pnl = pnl_history(w, changes)
    losses = -pnl.to_numpy()
    scale = np.sqrt(horizon_days)
    nd = NormalDist()
    rows = []
    for a in levels:
        h_var = float(np.quantile(losses, a))
        tail = losses[losses >= h_var]
        h_es = float(tail.mean()) if tail.size else h_var
        z = nd.inv_cdf(a)
        rows.append({
            "confidence": a, "horizon_days": horizon_days, "observations": len(losses),
            "historical_var_usd": h_var * scale, "historical_es_usd": h_es * scale,
            "parametric_var_usd": z * sigma * scale,
            "parametric_es_usd": sigma * nd.pdf(z) / (1 - a) * scale,
            "tail_observations": int(tail.size),
        })
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# 8. Backtest performance by signal strength
# --------------------------------------------------------------------------
def forward_pnl_from_signals(signals: pd.DataFrame, prices_wide: pd.DataFrame,
                             units: float = 40,
                             multiplier: float = DEFAULT_MULTIPLIER_MMBTU,
                             cost_col: str = "round_trip_cost_usd_per_mmbtu",
                             default_cost: float = 0.1036) -> pd.DataFrame:
    """Turn a signal history into backtested trades with forward P&L after costs.

    Enter at the forecast_date settle, exit at the target_date settle (or the last
    settle on/before it), trade in the signal's direction:
        gross = direction * (spread_exit - spread_entry) * units * multiplier
        net   = gross - round_trip_cost * units * multiplier
    Uses only prices observed on or before each exit date.
    """
    s = signals.copy()
    s["forecast_date"] = pd.to_datetime(s["forecast_date"])
    s["target_date"] = pd.to_datetime(s["target_date"])
    if "direction" not in s.columns:
        s["direction"] = np.sign(s["signal_score"])

    def settle(c, d):
        if c not in prices_wide:
            return np.nan
        col = prices_wide[c].loc[:d].dropna()
        return col.iloc[-1] if len(col) else np.nan

    mm = units * multiplier
    rows = []
    for r in s.itertuples(index=False):
        e = settle(r.near_contract_id, r.forecast_date) - settle(r.far_contract_id, r.forecast_date)
        x = settle(r.near_contract_id, r.target_date) - settle(r.far_contract_id, r.target_date)
        cost = getattr(r, cost_col, default_cost) if cost_col in s.columns else default_cost
        gross = r.direction * (x - e) * mm
        rows.append({"entry_spread": e, "exit_spread": x,
                     "gross_pnl_usd": gross, "cost_usd": cost * mm,
                     "forward_pnl_after_costs_usd": gross - cost * mm})
    return pd.concat([s.reset_index(drop=True), pd.DataFrame(rows)], axis=1).dropna(
        subset=["forward_pnl_after_costs_usd"])


@dataclass
class SignalBucketResult:
    table: pd.DataFrame
    review_required: bool
    reasons: list[str] = field(default_factory=list)
    spearman: float = np.nan


def signal_bucket_table(trades: pd.DataFrame, score_col: str = "signal_score",
                        pnl_col: str = "forward_pnl_after_costs_usd",
                        min_trades: int = 5) -> SignalBucketResult:
    """Group trades by |signal| into 0-0.5, 0.5-1, 1-1.5, 1.5-2, >2σ buckets.

    Review is required when stronger signals do not earn more, i.e. any of:
      * average P&L is not non-decreasing across buckets with >= min_trades
      * the strongest populated bucket does not beat the weakest
      * rank correlation of |signal| with P&L is <= 0
      * fewer than two buckets have enough trades to compare at all
    """
    t = trades[[score_col, pnl_col]].dropna().copy()
    t["abs_signal"] = t[score_col].abs()
    t["bucket"] = pd.cut(t["abs_signal"], SIGNAL_BUCKET_EDGES, labels=SIGNAL_BUCKET_LABELS,
                         right=False)
    g = t.groupby("bucket", observed=False)[pnl_col]
    table = pd.DataFrame({
        "trades": g.size(),
        "avg_pnl_after_costs_usd": g.mean(),
        "median_pnl_usd": g.median(),
        "std_pnl_usd": g.std(),
        "hit_rate": g.apply(lambda s: (s > 0).mean() if len(s) else np.nan),
        "total_pnl_usd": g.sum(),
    })
    table["t_stat"] = table["avg_pnl_after_costs_usd"] / (table["std_pnl_usd"] / np.sqrt(table["trades"]))
    table["enough_trades"] = table["trades"] >= min_trades
    table = table.reset_index().rename(columns={"bucket": "signal_bucket"})
    table["signal_bucket"] = table["signal_bucket"].astype(str)

    reasons = []
    usable = table[table["enough_trades"]]
    rho = float(t["abs_signal"].rank().corr(t[pnl_col].rank())) if len(t) > 2 else np.nan
    if len(usable) < 2:
        reasons.append(f"fewer than two buckets have >= {min_trades} trades; signal strength "
                       "cannot be shown to earn more")
    else:
        avg = usable["avg_pnl_after_costs_usd"].to_numpy()
        breaks = [f"{usable['signal_bucket'].iloc[i]} -> {usable['signal_bucket'].iloc[i + 1]}"
                  for i in range(len(avg) - 1) if avg[i + 1] < avg[i]]
        if breaks:
            reasons.append("average P&L falls as signal strengthens at " + ", ".join(breaks))
        if avg[-1] <= avg[0]:
            reasons.append(f"strongest bucket ({usable['signal_bucket'].iloc[-1]}, ${avg[-1]:,.0f}) "
                           f"does not beat weakest ({usable['signal_bucket'].iloc[0]}, ${avg[0]:,.0f})")
    if not np.isnan(rho) and rho <= 0:
        reasons.append(f"rank correlation of |signal| with P&L is {rho:.2f} (<= 0)")
    skipped = table.loc[~table["enough_trades"] & (table["trades"] > 0), "signal_bucket"].tolist()
    if skipped:
        reasons.append(f"note: buckets {skipped} have < {min_trades} trades and were not compared")
    empty = table.loc[table["trades"] == 0, "signal_bucket"].tolist()
    if empty:
        reasons.append(f"note: buckets {empty} have no trades")
    review = any(not r.startswith("note:") for r in reasons)
    return SignalBucketResult(table, review, reasons, rho)


# --------------------------------------------------------------------------
# One call for the whole report
# --------------------------------------------------------------------------
@dataclass
class RiskReport:
    as_of: pd.Timestamp
    units: pd.DataFrame
    volatility: pd.DataFrame
    covariance: pd.DataFrame
    correlation: pd.DataFrame
    portfolio_vol_usd: float
    contributions_by_contract: pd.DataFrame
    contributions_by_position: pd.DataFrame
    var_es: pd.DataFrame
    covariance_observations: int
    signal_buckets: SignalBucketResult | None = None

    def summary(self) -> str:
        L = [f"RISK REPORT as of {self.as_of.date()}  ({self.covariance_observations} common sessions)",
             f"Gross MMBtu {self.units['mmbtu'].abs().sum():,.0f} | "
             f"net P&L per $0.01 move {self.units['pnl_per_tick_usd'].sum():,.0f} USD",
             f"Portfolio daily vol      ${self.portfolio_vol_usd:,.0f}"
             f"  (annualised ${self.portfolio_vol_usd * np.sqrt(TRADING_DAYS_PER_YEAR):,.0f})"]
        for r in self.var_es.itertuples():
            L.append(f"VaR {r.confidence:.0%} {r.horizon_days}d  hist ${r.historical_var_usd:,.0f}"
                     f"  param ${r.parametric_var_usd:,.0f} | ES hist ${r.historical_es_usd:,.0f}"
                     f"  param ${r.parametric_es_usd:,.0f}")
        L.append("Risk contribution by position:")
        for r in self.contributions_by_position.itertuples():
            L.append(f"  {r.position_id:<28} ${r.component_vol_usd:>10,.0f}  {r.pct_of_portfolio_vol:>6.1%}"
                     f"  (standalone ${r.standalone_vol_usd:,.0f})")
        if self.signal_buckets is not None:
            sb = self.signal_buckets
            L.append("Backtest by signal strength:")
            for r in sb.table.itertuples():
                avg = "n/a" if pd.isna(r.avg_pnl_after_costs_usd) else f"${r.avg_pnl_after_costs_usd:,.0f}"
                L.append(f"  {r.signal_bucket:<8} n={r.trades:<4} avg {avg}")
            if sb.review_required:
                L.append("*** REVIEW REQUIRED: stronger signals do not earn more. Review the "
                         "confidence-weighting and sizing rules before relying on the model. ***")
            else:
                L.append("Signal strength is monotone in P&L on this sample.")
            L += [f"  - {x}" for x in sb.reasons]
        return "\n".join(L)


def run_risk(prices: pd.DataFrame, positions: pd.DataFrame, as_of=None,
             lookback: int = 120, horizon_days: int = 1,
             multipliers: dict[str, float] | None = None,
             backtest_trades: pd.DataFrame | None = None, min_bucket_trades: int = 5) -> RiskReport:
    """Main entry point: prices (long or wide) + proposed positions -> RiskReport."""
    wide = price_matrix(prices)
    as_of = pd.Timestamp(as_of) if as_of is not None else wide.index.max()
    legs = position_legs(positions, multipliers)
    units = position_units(legs, wide, as_of)
    contracts = sorted(units["contract_id"].unique())
    cov, corr, chg = covariance_matrix(wide, contracts, as_of, lookback)
    sigma, by_c, by_p = risk_contributions(units, cov)
    vol = latest_volatility(wide, contracts, as_of)
    vol = vol.join(by_c[["net_mmbtu"]])
    for w in VOL_WINDOWS:
        vol[f"dollar_vol_{w}d_usd"] = vol[f"vol_{w}d_usd_per_mmbtu"] * vol["net_mmbtu"].abs()
    buckets = (signal_bucket_table(backtest_trades, min_trades=min_bucket_trades)
               if backtest_trades is not None else None)
    return RiskReport(as_of, units, vol.reset_index(names="contract_id"), cov, corr, sigma,
                      by_c.reset_index(names="contract_id"), by_p,
                      var_es(net_exposure(units), cov, chg, horizon_days=horizon_days),
                      len(chg), buckets)
