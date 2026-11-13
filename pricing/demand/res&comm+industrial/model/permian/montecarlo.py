"""Monte Carlo backtest.

1. simulate(): for every backtest forecast date, simulate thousands of possible futures (past weather years replayed
   through the model + random model noise) to get a full probability distribution for each forecast, then check where the
   real outcome fell inside it. A trustworthy forecast puts the real outcome in the middle 50% half the time, in the middle
   80% four times out of five, and so on ("calibration").
2. bootstrap_skill(): re-draw the test dates at random thousands of times to see how sure we can be that the model really
   beats the simple benchmark, rather than getting lucky on 12 dates.
"""
import numpy as np, pandas as pd
from . import config as C, model

Q = np.arange(1, 100)                    # percentiles stored per forecast
LEVELS = (0.5, 0.8, 0.9)                 # central intervals checked


def simulate(hist, chosen, bt, M=300, K=15, seed=7):
    """Returns DataFrame[component, origin, horizon, actual, ens, holdout, rel] where rel = 99 percentiles of the simulated
    relative deviation (draw / mean draw - 1). A forecast distribution is then ens * (1 + s * rel) for a spread scale s."""
    rng = np.random.default_rng(seed); rows = []
    for comp in C.COMPONENTS:
        sub = bt[bt.component == comp]
        for o in sorted(sub.origin.unique()):
            r = model.comp_forecast(hist, comp, chosen[comp], o, K=K, M=M, rng=rng)
            d = r["draws"].reshape(-1, model.H)
            for row in sub[sub.origin == o].itertuples():
                x = d[:, row.horizon - 1]; rel = np.percentile(x / max(x.mean(), 1e-12) - 1, Q)
                rows.append(dict(component=comp, origin=o, horizon=row.horizon, target=o + pd.DateOffset(months=row.horizon),
                                 actual=row.actual, ens=row.ens, holdout=row.holdout, rel=rel))
    return pd.DataFrame(rows)


def band(df, s, level):
    """Lower/upper edge of the central `level` interval for each row at spread scale s."""
    lo, hi = Q[np.argmin(np.abs(Q - (1 - level) / 2 * 100))], Q[np.argmin(np.abs(Q - (1 + level) / 2 * 100))]
    rel = np.vstack(df.rel.to_numpy())
    return df.ens.to_numpy() * (1 + s * rel[:, lo - 1]), df.ens.to_numpy() * (1 + s * rel[:, hi - 1])


def coverage(df, s, level):
    lo, hi = band(df, s, level)
    return float(((df.actual.to_numpy() >= lo) & (df.actual.to_numpy() <= hi)).mean())


def calibrate(sim):
    """Spread scale s per component: the smallest that gives >=80% coverage on the NON-holdout dates (holdout stays unseen)."""
    out = {}
    for c, g in sim.groupby("component"):
        sel = g[~g.holdout]; s = 1.0
        for cand in np.arange(0.5, 8.01, 0.1):
            s = float(cand)
            if coverage(sel, s, 0.8) >= 0.8: break
        out[c] = s
    return out


def pit(df, s):
    """Probability-integral-transform value of each actual (0-1). Flat histogram = well calibrated."""
    rel = np.vstack(df.rel.to_numpy()); ens = df.ens.to_numpy(); act = df.actual.to_numpy(); u = []
    for i in range(len(df)):
        q = ens[i] * (1 + s * rel[i]); u.append(np.interp(act[i], q, Q / 100, left=0.0, right=1.0))
    return np.array(u)


def reliability(sim, scales, holdout_only=True):
    """DataFrame[component, level, raw, calibrated] observed coverage."""
    rows = []
    for c, g in sim.groupby("component"):
        g = g[g.holdout] if holdout_only else g
        for lv in LEVELS:
            rows.append(dict(component=c, level=lv, raw=coverage(g, 1.0, lv), calibrated=coverage(g, scales[c], lv)))
    return pd.DataFrame(rows)


def bootstrap_skill(bt, B=5000, seed=3):
    """Resample the holdout test dates B times. skill = 1 - (model error / benchmark error); >0 means the model wins.
    Returns {name: array of B skill values} for each component and the Total."""
    rng = np.random.default_rng(seed); h = bt[bt.holdout]
    per = {}
    for c in C.COMPONENTS:
        g = h[h.component == c].assign(e=lambda d: (d.ens - d.actual).abs(), n=lambda d: (d.naive - d.actual).abs()).groupby("origin")[["e", "n"]].mean()
        per[c] = g
    tot = h.groupby(["origin", "horizon"])[["actual", "ens", "naive"]].sum()
    tot = tot.assign(e=(tot.ens - tot.actual).abs(), n=(tot.naive - tot.actual).abs()).groupby("origin")[["e", "n"]].mean()
    per["Total"] = tot
    out = {}
    for k, g in per.items():
        e, n = g.e.to_numpy(), g.n.to_numpy(); idx = rng.integers(0, len(g), (B, len(g)))
        out[k] = 1 - e[idx].mean(axis=1) / n[idx].mean(axis=1)
    return out
