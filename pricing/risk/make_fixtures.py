"""Generate SYNTHETIC risk-model fixtures for the Waha-Henry basis book.

Nothing here is real. Price levels are invented round numbers; no Bloomberg
print, date or contract appears anywhere in this file or its output. What IS
taken from measurement is the *shape* of the risk, because a fixture with the
wrong shape trains a risk model on the wrong risk:

* Waha basis carries ~98% of calendar-spread variance and Henry Hub ~6%
  (measured over 22 adjacent-month pairs on the real panel). That is not
  because basis is more volatile outright -- the two legs have comparable
  daily vol -- but because Henry Hub months move almost in parallel
  (correlation ~0.97, so spreads barely move) while basis months are only
  loosely tied (~0.35). This generator reproduces that mechanism rather than
  hardcoding the variance shares.
* Storage withdraws Dec-Feb and injects Mar-May.
* The realized daily series carries volatility clustering, so a constant-vol
  VaR shows *clustered* exceptions -- which is what a coverage test is for.

Run: python make_fixtures.py [--paths 2000] [--seed 11]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "fixtures"

#: Delivery months of the book. Matches the live strip the real components emit.
MONTHS = ["2026-12", "2027-01", "2027-02", "2027-03", "2027-04", "2027-05"]
BOM = "2026-11"

#: INVENTED levels, $/MMBtu. Round numbers, chosen for a plausible winter-peak
#: shape only. Henry Hub peaks in January; Waha basis is least negative in
#: winter when local demand competes with takeaway.
HH_0 = np.array([3.00, 3.40, 3.10, 2.60, 2.50, 2.55])
BASIS_0 = np.array([-1.20, -1.00, -0.95, -1.40, -1.55, -1.50])

#: Daily outright vol, $/MMBtu, decaying with promptness (Samuelson).
HH_VOL = np.array([0.081, 0.077, 0.072, 0.068, 0.064, 0.061])
BASIS_VOL = np.array([0.172, 0.162, 0.152, 0.143, 0.135, 0.128])

#: The mechanism. Henry Hub shifts nearly in parallel; basis does not.
HH_CORR = 0.97
BASIS_CORR = 0.35

TRADING_DAYS = 21          # one month of risk horizon
MMBTU_PER_BCF = 1.036e6

#: The book, MMBtu, positive = long the basis (long Waha, short Henry Hub).
#: Short winter basis against long spring basis -- the storage-economics
#: calendar spread -- netting to zero outright basis exposure.
POSITIONS = {
    "2026-12": -200_000,
    "2027-01": -300_000,
    "2027-02": -200_000,
    "2027-03": +200_000,
    "2027-04": +250_000,
    "2027-05": +250_000,
}

#: Synthetic net storage schedule, Bcf/month, positive = injection. This is an
#: INPUT to the trading view (it is what the storage component forecasts), not a
#: position the fund holds -- the basin's 8 Bcf monthly swing would dwarf any
#: paper book. It appears in the balance contract, never in book_positions.
S_NET = {
    "2026-12": -8.4, "2027-01": -9.1, "2027-02": -4.2,
    "2027-03": +3.6, "2027-04": +6.1, "2027-05": +6.8,
}


def _equicorr(n: int, rho: float) -> np.ndarray:
    m = np.full((n, n), rho)
    np.fill_diagonal(m, 1.0)
    return m


def _draw(rng, vol, corr, paths, days=TRADING_DAYS):
    """Correlated one-month moves: vol * sqrt(days) * cholesky(corr) @ z."""
    n = len(vol)
    chol = np.linalg.cholesky(_equicorr(n, corr))
    z = rng.standard_normal((paths, n))
    return (z @ chol.T) * vol * np.sqrt(days)


def curve_paths(rng, paths):
    hh = HH_0 + _draw(rng, HH_VOL, HH_CORR, paths)
    basis = BASIS_0 + _draw(rng, BASIS_VOL, BASIS_CORR, paths)
    rows = []
    for p in range(paths):
        for i, month in enumerate(MONTHS):
            rows.append(dict(
                path_id=p, period=month,
                hh_usd_mmbtu=round(float(hh[p, i]), 4),
                waha_basis_usd_mmbtu=round(float(basis[p, i]), 4),
                waha_outright_usd_mmbtu=round(float(hh[p, i] + basis[p, i]), 4),
                synthetic=True,
            ))
    return pd.DataFrame(rows), hh, basis


def book():
    rows = []
    for i, month in enumerate(MONTHS):
        pos = POSITIONS[month]
        # A basis position is its two underlying legs, so risk decomposes.
        rows.append(dict(period=month, leg="waha_outright", side="long" if pos > 0 else "short",
                         position_mmbtu=pos, entry_price_usd_mmbtu=round(float(HH_0[i] + BASIS_0[i]), 4),
                         instrument="waha_basis_calendar_spread", synthetic=True))
        rows.append(dict(period=month, leg="henry_hub", side="short" if pos > 0 else "long",
                         position_mmbtu=-pos, entry_price_usd_mmbtu=round(float(HH_0[i]), 4),
                         instrument="waha_basis_calendar_spread", synthetic=True))
    return pd.DataFrame(rows)


def pnl_paths(hh, basis, paths):
    rows = []
    for p in range(paths):
        for i, month in enumerate(MONTHS):
            pos = POSITIONS[month]
            d_waha = float(hh[p, i] + basis[p, i]) - float(HH_0[i] + BASIS_0[i])
            d_hh = float(hh[p, i]) - float(HH_0[i])
            rows.append(dict(path_id=p, period=month, leg="waha_outright",
                             pnl_usd=round(pos * d_waha, 2), synthetic=True))
            rows.append(dict(path_id=p, period=month, leg="henry_hub",
                             pnl_usd=round(-pos * d_hh, 2), synthetic=True))
    return pd.DataFrame(rows)


def realized_daily(rng, days=500):
    """Realized daily P&L with volatility clustering, plus the VaR that a
    constant-vol model would have forecast each day. Exceptions therefore
    arrive in clusters, which is what a Christoffersen test detects."""
    # AR(1) log-variance: persistent regimes, not iid noise.
    logv = np.zeros(days)
    logv[0] = np.log(0.0060)   # calm start: the naive VaR is fitted here
    for t in range(1, days):
        logv[t] = 0.978 * logv[t - 1] + 0.022 * np.log(0.016) + 0.12 * rng.standard_normal()
    vol = np.exp(logv)
    notional = 1_400_000.0
    pnl = notional * vol * rng.standard_normal(days)
    # A naive constant-vol 95% VaR, fitted once on the first 120 days.
    sigma0 = float(np.std(pnl[:120], ddof=1))
    var95 = 1.645 * sigma0
    dates = pd.bdate_range("2024-12-02", periods=days)
    return pd.DataFrame(dict(
        date=dates.strftime("%Y-%m-%d"),
        pnl_usd=np.round(pnl, 2),
        var95_forecast_usd=round(var95, 2),
        exception=(pnl < -var95),
        realized_vol_usd=np.round(notional * vol, 2),
        synthetic=True,
    ))


def risk_factors():
    """Three PCA factors in promptness space, shaped like the real Factors."""
    out = {}
    for name, vol, corr in (("waha_basis", BASIS_VOL, BASIS_CORR), ("henry_hub", HH_VOL, HH_CORR)):
        cov = _equicorr(len(vol), corr) * np.outer(vol, vol)
        vals, vecs = np.linalg.eigh(cov)
        order = np.argsort(vals)[::-1]
        vals, vecs = vals[order], vecs[:, order]
        kept = np.clip(vals[:3], 0, None)
        comps = (vecs[:, :3] * np.sqrt(kept)).T
        out[name] = dict(
            promptness=list(range(1, len(vol) + 1)),
            daily_vol_usd_mmbtu=[round(float(v), 4) for v in vol],
            cross_month_correlation=corr,
            components=[[round(float(x), 5) for x in row] for row in comps],
            variance_explained=round(float(kept.sum() / np.clip(vals, 0, None).sum()), 4),
            note="components have volatility folded in; apply shocks @ components",
        )
    return out


def balance_contract(rng):
    """All components in the shared nine-scenario schema, including a
    synthetic NetExports so the identity closes. Bcf/d."""
    scenarios = ("base", "p05", "p25", "p75", "p95", "warm", "cold",
                 "high_production", "low_production")
    # Bcf/d, Permian-scale, invented.
    comps = {
        "Supply": 29.0, "Residential": 0.21, "Commercial": 0.14,
        "Industrial": 0.52, "FieldUse": 1.21, "PowerBurn": 0.27,
    }
    spread = {"base": 0.0, "p05": -0.08, "p25": -0.03, "p75": 0.03, "p95": 0.08,
              "warm": -0.05, "cold": 0.05, "high_production": 0.06, "low_production": -0.06}
    periods = [(BOM, "bom")] + [(m, "month") for m in MONTHS]
    rows = []
    for period, ptype in periods:
        days = pd.Period(period, freq="M").days_in_month
        storage = (S_NET.get(period, S_NET[MONTHS[0]])) / days
        local = sum(comps[c] for c in comps if c != "Supply")
        exports = comps["Supply"] - local - storage
        for name, level in list(comps.items()) + [("NetStorage", storage), ("NetExports", exports)]:
            for s in scenarios:
                mult = 1.0 + spread[s] * (0.0 if name in ("NetStorage",) else 1.0)
                value = level * mult + (spread[s] * 1.5 if name == "NetStorage" else 0.0)
                rows.append(dict(
                    component=name, period=period, period_type=ptype, scenario=s,
                    value=round(float(value), 6), node="permian",
                    issued_at="2026-11-18", source_vintage="2026-11-18",
                    method="SYNTHETIC FIXTURE -- not a model output", synthetic=True,
                ))
    return pd.DataFrame(rows)


def optimiser_solution(pnl_total):
    alpha = 0.95
    losses = -np.sort(pnl_total)[::-1]
    var = float(np.quantile(losses, alpha))
    cvar = float(losses[losses >= var].mean())
    return dict(
        synthetic=True,
        note="SYNTHETIC. Mirrors the shape of the joint optimiser's output.",
        objective="min E[cost] + risk_weight * CVaR_alpha(cost)",
        alpha=alpha, risk_weight=0.35,
        expected_cost_usd=round(-float(pnl_total.mean()), 2),
        var_cost_usd=round(var, 2),
        cvar_cost_usd=round(cvar, 2),
        worst_case_cost_usd=round(float(losses.max()), 2),
        firm_nominations_bcf_d={m: round(abs(POSITIONS[m]) / 30 / 1e6 * 1.036, 4) for m in MONTHS},
        scenario_probabilities={"equally weighted across paths": True},
        paths=int(len(pnl_total)),
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paths", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=11)
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)
    OUT.mkdir(parents=True, exist_ok=True)

    curves, hh, basis = curve_paths(rng, args.paths)
    curves.to_csv(OUT / "curve_paths.csv", index=False)
    book().to_csv(OUT / "book_positions.csv", index=False)
    pnl = pnl_paths(hh, basis, args.paths)
    pnl.to_csv(OUT / "pnl_paths.csv", index=False)
    realized_daily(rng).to_csv(OUT / "realized_pnl_daily.csv", index=False)
    (OUT / "risk_factors.json").write_text(json.dumps(risk_factors(), indent=2) + "\n")
    balance_contract(rng).to_csv(OUT / "balance_contract.csv", index=False)

    total = pnl.groupby("path_id").pnl_usd.sum()
    (OUT / "optimiser_solution.json").write_text(
        json.dumps(optimiser_solution(total.to_numpy()), indent=2) + "\n")

    # --- what the generator actually produced, for the record ---
    d_hh = np.diff(hh, axis=1) - np.diff(HH_0)
    d_bs = np.diff(basis, axis=1) - np.diff(BASIS_0)
    sd_hh = d_hh.std(axis=0, ddof=1).mean() / np.sqrt(TRADING_DAYS)
    sd_bs = d_bs.std(axis=0, ddof=1).mean() / np.sqrt(TRADING_DAYS)
    share_bs = sd_bs**2 / (sd_hh**2 + sd_bs**2)
    print(f"paths {args.paths}  seed {args.seed}")
    print(f"daily calendar-spread sd: henry hub {sd_hh:.4f}  basis {sd_bs:.4f}"
          f"   (measured on real panel: 0.0177 / 0.1677)")
    print(f"basis share of spread variance: {share_bs:.1%}   (measured: 98.0%)")
    q = np.quantile(total, [0.01, 0.05, 0.5, 0.95, 0.99])
    print(f"book P&L  p01 {q[0]:>12,.0f}  p05 {q[1]:>12,.0f}  p50 {q[2]:>12,.0f}"
          f"  p95 {q[3]:>12,.0f}  p99 {q[4]:>12,.0f}")
    print(f"95% VaR {-q[1]:,.0f}   99% VaR {-q[0]:,.0f}")
    r = pd.read_csv(OUT / "realized_pnl_daily.csv")
    print(f"realized series: {len(r)} days, {int(r.exception.sum())} exceptions "
          f"({r.exception.mean():.1%}; a well-calibrated 95% VaR expects 5.0%)")
    for f in sorted(OUT.iterdir()):
        print(f"  {f.name:<28} {f.stat().st_size/1024:>8.1f} KB")


if __name__ == "__main__":
    main()
