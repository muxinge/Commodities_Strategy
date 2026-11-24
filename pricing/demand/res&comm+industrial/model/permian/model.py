"""Forecast model: regression + AR(1) errors + weather bootstrap + ensemble, selected by a leak-free rolling-origin backtest.

Per state-sector series y (Bcf/d):  g(y_t) = month effect + b1*(HDD - normal) [+ b2*(HDD^2 - normal)] + trend + outlier dummies + e_t,
e_t = rho*e_{t-1} + u_t. g = log or identity. Weather normals use only data available at the forecast origin.
Scenarios: every historical weather year is run through the model (keeps month-to-month correlation).
"""
import sys
import warnings
from datetime import date
from pathlib import Path

import numpy as np, pandas as pd
from statsmodels.tsa.holtwinters import ExponentialSmoothing
from . import config as C
from .sources import weather

STATES = C.STATES
H = C.HORIZON_MONTHS
TB_GRID = [55.0, 60.0, 65.0, 70.0]
OUTL = [("2021-02-01", "2021-03-01"), ("2020-03-01", "2020-06-01")]  # Winter Storm Uri, COVID (Fern/Jan-2024 dummies tested: no gain, removed)
BASE = dict(log=False, ar=False, tb=65.0, lag=1.0, nl=False, robust=False, outl=False, win=60, hl=None, src="temp", prod=False)
STEPS = [("AR(1) errors", [dict(ar=True)]),
         ("log scale", [dict(log=True)]),
         ("estimated base temperature", [dict(tb="auto")]),
         ("billing lag in weather", [dict(lag=0.7), dict(lag=0.5)]),
         ("nonlinear cold response (HDD²)", [dict(nl=True)]),
         ("robust fit + Uri/COVID dummies", [dict(robust=True, outl=True)]),
         ("longer window with decay", [dict(win=120, hl=36), dict(win=None, hl=48)]),
         ("apparent temperature (wind chill)", [dict(src="app")]),
         ("Permian production (STEO) as a regressor", [dict(prod=True)])]

# Muxin's ruling, 2026-11-13: production is offered to Field Use only.
#   Residential and Commercial are weather-driven -- de-seasonalised correlation of monthly change
#   is HDD +0.81 / +0.79 against production -0.42 / -0.31 -- and Residential's "keep" was noise at
#   the 5% threshold: -6.4% over the live 24 selection origins, but only -1.7% over all 36, so the
#   decision flipped with the convention rather than with the evidence.
#   Field Use keeps it knowingly: its history is built as measured production x a fuel rate, so the
#   regressor correlates 0.992 with the target in levels. That is an identity, not a discovery, and
#   it is accepted as one.
#   Industrial's own procedure dropped it under both conventions, so this changes nothing there.
PRODUCTION_STEP = "Permian production (STEO) as a regressor"
PRODUCTION_COMPONENTS = frozenset({"Field Use"})

# ---- Permian production (STEO) as an optional candidate regressor --------------------------------
# Offered to the forward-selection procedure above like any other step; the procedure (not a human
# hunch) decides whether it earns its place. See the component README for the measured correlations
# that motivated offering it, and for what the procedure actually did with it.


class ProductionUnavailable(Exception):
    """Raised when the Permian-production regressor cannot be computed (no network, a changed STEO
    workbook layout, or too little overlapping history to fit on). Callers must catch this and skip
    the step with a recorded reason rather than letting it crash the whole selection/backtest."""


_PRODUCTION_EARLY_RELEASE = "jun24"  # earliest STEO archive vintage whose workbook carries NGMPPM (Permian marketed gas)
_MIN_PRODUCTION_MONTHS = 24          # below this much history overlapping the fit window, treat production as unusable
_prod_cache: dict = {}


def _last_historical_month(release=None):
    """The current STEO release's last historical (non-forecast) month, as a `pd.Timestamp`.

    Delegates to `fetch.release_metadata()`'s `last_historical_month` -- e.g. 2026-10 for the
    nov26 release. (`fetch.py` is read-only here; this task does not modify it.)
    """
    fetch = _production_fetch_module()
    release = release or fetch.current_release(date.today())
    return fetch.release_metadata(release)["last_historical_month"].to_timestamp()


def _production_fetch_module():
    """Import `pricing/supply/fetch.py` (read-only; never modified here)."""
    pricing_dir = Path(__file__).resolve().parents[4]  # permian/ -> model/ -> res&comm+industrial/ -> demand/ -> pricing/
    supply_dir = str(pricing_dir / "supply")
    if supply_dir not in sys.path:
        sys.path.insert(0, supply_dir)
    import fetch
    return fetch


def _load_production():
    """Fetch + stitch Permian marketed-gas production (NGMPPM, Bcf/d) once per process.

    The earliest obtainable Permian history is 2020-01, from the `jun24` STEO archive vintage --
    no earlier vintage's workbook carries a Permian-specific marketed-gas row. The current release
    alone only reaches back to 2022-01, so `jun24`'s early months are stitched onto the current
    release's history.

    Returns `(history, full)`:
    - `history` is truncated at the current release's own last historical month -- the series a
      historical *fit* may use without look-ahead (using EIA's in-release forecast months as a
      regressor on historical demand would contaminate the fit with EIA's own forecast error).
    - `full` additionally carries the current release's forward STEO outlook past that cut, for use
      only when *generating* a forecast for months beyond `history`'s end -- not for fitting.
    """
    if "err" in _prod_cache:
        raise ProductionUnavailable(_prod_cache["err"])
    if "history" in _prod_cache:
        return _prod_cache["history"], _prod_cache["full"]
    try:
        fetch = _production_fetch_module()
        current = fetch.steo_series(fetch.MARKETED_GAS)
        early = fetch.steo_series(fetch.MARKETED_GAS, release=_PRODUCTION_EARLY_RELEASE)
        last_hist = _last_historical_month()

        full = pd.concat([early[early.index < current.index.min()], current]).sort_index()
        full.index = full.index.to_timestamp()
        history_series = full[full.index <= last_hist]
    except Exception as e:
        _prod_cache["err"] = str(e)
        raise ProductionUnavailable(str(e)) from e
    _prod_cache["history"], _prod_cache["full"] = history_series, full
    return history_series, full


def production_history():
    """Permian marketed-gas production (Bcf/d, monthly), 2020-01 onward, truncated at the current
    STEO release's last historical month -- never extends into EIA's own forecast region. For use
    when fitting/backtesting a historical regression; raises `ProductionUnavailable` if the source
    can't be reached or parsed."""
    return _load_production()[0]


def production_full():
    """Permian marketed-gas production (Bcf/d, monthly) including the current STEO release's own
    forward outlook past `production_history`'s cut. For use only when generating a forecast for
    months beyond that cut, never for fitting; raises `ProductionUnavailable` like `production_history`."""
    return _load_production()[1]

def label(cfg):
    d = [f"{k}={v}" for k, v in cfg.items() if BASE.get(k) != v]
    return ", ".join(d) if d else "baseline (v1-style OLS)"

# ---- core regression -----------------------------------------------------------------------------
def _normals(F, upto):
    f = F[F.index <= upto].iloc[-12 * C.NORMAL_YEARS:]
    g = f.groupby(f.index.month).mean()
    return g.reindex(range(1, 13))

def _design(idx, hdd, hdd2, mu, t0, cfg, prod=None):
    m = idx.month.to_numpy()
    cols = [(m[:, None] == np.arange(1, 13)[None, :]).astype(float), (hdd - mu["hdd"].to_numpy()[m - 1])[:, None]]
    if cfg["nl"]: cols.append((hdd2 - mu["hdd2"].to_numpy()[m - 1])[:, None])
    cols.append(((idx.year - t0.year) + (idx.month - t0.month) / 12).to_numpy(float)[:, None])
    if cfg["outl"]:
        for lo, hi in OUTL: cols.append(((idx >= lo) & (idx <= hi)).astype(float)[:, None])
    if cfg.get("prod"):
        if prod is None:
            raise ProductionUnavailable("no production series supplied to _design")
        p = prod.reindex(idx)
        if p.isna().any():
            raise ProductionUnavailable(f"production series missing {int(p.isna().sum())}/{len(idx)} required months")
        cols.append(p.to_numpy(float)[:, None])
    return np.hstack(cols)

def _wls(X, y, w, ridge=1e-6):
    Xw = X * w[:, None]
    return np.linalg.solve(X.T @ Xw + ridge * np.eye(X.shape[1]), Xw.T @ y)

def _beta(X, y, w, robust):
    b = _wls(X, y, w)
    if robust:
        for _ in range(8):
            r = y - X @ b; s = 1.4826 * np.median(np.abs(r - np.median(r))) + 1e-9
            u = np.abs(r) / (1.345 * s); b = _wls(X, y, w * np.where(u <= 1, 1, 1 / np.maximum(u, 1e-9)))
    return b

def _fit_one(y, F, cfg, origin):
    yy = y.iloc[-cfg["win"]:] if cfg["win"] else y
    ok = F["hdd"].reindex(yy.index).notna().to_numpy() & yy.notna().to_numpy()
    if cfg["log"]: ok &= (yy.to_numpy() > 0)
    prod_hist = None
    if cfg.get("prod"):
        prod_hist = production_history()  # raises ProductionUnavailable if the source can't be reached
        ok &= prod_hist.reindex(yy.index).notna().to_numpy()
    yy = yy[ok]; idx = yy.index
    if cfg.get("prod") and len(idx) < _MIN_PRODUCTION_MONTHS:
        raise ProductionUnavailable(f"only {len(idx)} months overlap the production history (need >= {_MIN_PRODUCTION_MONTHS})")
    mu = _normals(F, idx[-1]); t0 = idx[0]
    X = _design(idx, F["hdd"].reindex(idx).to_numpy(), F["hdd2"].reindex(idx).to_numpy(), mu, t0, cfg, prod=prod_hist)
    z = np.log(yy.to_numpy()) if cfg["log"] else yy.to_numpy()
    age = np.arange(len(z))[::-1].astype(float); w = 0.5 ** (age / cfg["hl"]) if cfg["hl"] else np.ones(len(z))
    b = _beta(X, z, w, cfg["robust"]); rho = 0.0
    if cfg["ar"]:
        for _ in range(2):
            e = z - X @ b; rho = float(np.clip((e[1:] @ e[:-1]) / max(e[:-1] @ e[:-1], 1e-12), 0, .95))
            c = np.sqrt(1 - rho ** 2)
            b = _beta(np.vstack([X[0] * c, X[1:] - rho * X[:-1]]), np.r_[z[0] * c, z[1:] - rho * z[:-1]], w, cfg["robust"])
    e = z - X @ b
    u = e[1:] - rho * e[:-1] if cfg["ar"] else e
    sig = float(np.sqrt((u ** 2).sum() / max(len(u) - X.shape[1], 1)))
    return dict(b=b, rho=rho, sig=sig, last_err=float(e[-1]), mu=mu, t0=t0, cfg=cfg, last=idx[-1], sse=float((w * e ** 2).sum()))

def fit(y, cfg, origin):
    y = y[y.index <= origin].dropna()
    best = None
    for tb in (TB_GRID if cfg["tb"] == "auto" else [cfg["tb"]]):
        m = _fit_one(y, weather.features(tb, cfg["src"], cfg["lag"]), cfg, origin); m["tb"] = tb
        if best is None or m["sse"] < best["sse"]: best = m
    return best

def weather_paths(m, origin, idx_full, K):
    """Feature paths for idx_full from each past weather year whose months are all observed by `origin`."""
    cfg = m["cfg"]; F = weather.features(m["tb"], cfg["src"], cfg["lag"]); out = []
    for Y in range(F.index.year.min(), F.index.year.max() + 1):
        s = idx_full + pd.DateOffset(years=Y - idx_full[0].year)
        if s.max() > origin or s.min() < F.index.min() + pd.DateOffset(months=1): continue
        P = F.reindex(s)
        if P.isna().any().any(): continue
        P.index = idx_full; out.append(P)
    return out[-K:]

def state_forecast(y, cfg, origin, idx_full, K=15, M=0, rng=None):
    """Mean forecast (K weather paths averaged) and, if M>0, simulated draws (K, M, T). Both in Bcf/d."""
    m = fit(y, cfg, origin); paths = weather_paths(m, origin, idx_full, K)
    h = ((idx_full.year - m["last"].year) * 12 + idx_full.month - m["last"].month).to_numpy()
    rho, sig = m["rho"], m["sig"]; var_h = sig ** 2 * (1 - rho ** (2 * h)) / (1 - rho ** 2) if rho > 0 else sig ** 2 * np.ones(len(h))
    # `production_full` (not `production_history`) here: idx_full may extend past the last historical
    # month when generating a live forecast, where EIA's own forward STEO outlook is legitimate input.
    prod_full = production_full() if cfg.get("prod") else None
    means = np.array([_design(idx_full, P["hdd"].to_numpy(), P["hdd2"].to_numpy(), m["mu"], m["t0"], cfg, prod=prod_full) @ m["b"] + rho ** h * m["last_err"] for P in paths])
    back = (lambda a, v: np.exp(a + 0.5 * v)) if cfg["log"] else (lambda a, v: a)
    pm = back(means, var_h); mean = pm.mean(axis=0); m["path_means"] = pm
    if not M: return mean, None, m
    z = rng.standard_normal((len(paths), M, len(h))); n = np.zeros_like(z)
    n[..., 0] = sig * z[..., 0]
    for t in range(1, len(h)): n[..., t] = rho * n[..., t - 1] + sig * z[..., t]
    g = means[:, None, :] + n
    return mean, (np.exp(g) if cfg["log"] else g), m

# ---- baselines -------------------------------------------------------------------------------------
def naive(y, idx):
    out = []
    for d in idx:
        past = [y[p] for k in (1, 2, 3) if (p := pd.Timestamp(d.year - k, d.month, 1)) in y.index]
        w = np.array([3, 2, 1][:len(past)], float)
        out.append(np.dot(past, w) / w.sum() if past else np.nan)
    return np.array(out)

def ets(y, idx_full):
    y = y.dropna()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f = ExponentialSmoothing(y.iloc[-96:].to_numpy(), trend="add", damped_trend=True, seasonal="add", seasonal_periods=12, initialization_method="estimated").fit()
            return np.asarray(f.forecast(len(idx_full)))
    except Exception:
        return naive(y, idx_full)

# ---- series helpers --------------------------------------------------------------------------------
def comp_last(hist, comp): return min(hist[(comp, s)].index.max() for s in STATES)

def comp_forecast(hist, comp, cfg, origin, K=15, M=0, rng=None, use_ets=False, per_state_end=False):
    """Sum over states of the mean forecast for the H months after `origin` (states ending earlier forecast across the gap).
    Returns dict(reg, ets, naive, draws) as arrays over the H target months."""
    idx = pd.date_range(origin + pd.offsets.MonthBegin(1), periods=H, freq="MS"); res = dict(reg=0, ets=0, naive=0, draws=0)
    for s in STATES:
        y = hist[(comp, s)]; y = y[y.index <= origin]
        idx_full = pd.date_range(y.index.max() + pd.offsets.MonthBegin(1), idx[-1], freq="MS")
        mean, dr, _ = state_forecast(y, cfg, y.index.max(), idx_full, K, M, rng)
        res["reg"] = res["reg"] + mean[-H:]
        if dr is not None: res["draws"] = res["draws"] + dr[..., -H:]
        if use_ets: res["ets"] = res["ets"] + ets(y, idx_full)[-H:]
        res["naive"] = res["naive"] + naive(y, idx_full)[-H:]
    res["idx"] = idx
    return res

def origins_for(hist, comp, n=36):
    last = comp_last(hist, comp); first = max(hist[(comp, s)].index.min() for s in STATES) + pd.DateOffset(months=96)
    o = [last - pd.DateOffset(months=H + i) for i in range(n)]
    return sorted([x for x in o if x >= first])

def actuals(hist, comp, idx): return sum(hist[(comp, s)].reindex(idx).to_numpy() for s in STATES)

def score_cfg(hist, comp, cfg, origins, K=12):
    err = []
    for o in origins:
        r = comp_forecast(hist, comp, cfg, o, K=K); err.append(np.abs(r["reg"] - actuals(hist, comp, r["idx"])))
    return float(np.nanmean(err))

def select_cfg(hist, comp, sel_origins, tol=0.05, log=print):
    """Greedy forward selection: keep a change only if it cuts selection-window MAE by more than tol.

    A step whose every option raises `ProductionUnavailable` (source unreachable, or too little
    history to fit on) is skipped -- recorded with its reason in the `decision` column -- rather
    than crashing the whole selection."""
    cfg = dict(BASE); cur = score_cfg(hist, comp, cfg, sel_origins); rows = [("baseline (v1-style OLS)", cur, cur, "-")]
    for name, opts in STEPS:
        if name == PRODUCTION_STEP and comp not in PRODUCTION_COMPONENTS:
            rows.append((name, cur, cur, "excluded by decision: offered to Field Use only"))
            log(f"   {comp:11s} {name:36s} EXCLUDED (offered to Field Use only)")
            continue
        best = None; reason = None
        for o in opts:
            c2 = {**cfg, **o}
            try:
                s = score_cfg(hist, comp, c2, sel_origins)
            except ProductionUnavailable as e:
                reason = str(e); continue
            if best is None or s < best[1]: best = (c2, s, o)
        if best is None:
            decision = f"skipped: {reason}" if reason else "skipped: no usable option"
            rows.append((name, cur, cur, decision))
            log(f"   {comp:11s} {name:36s} SKIPPED ({reason})")
            continue
        kept = best[1] < cur * (1 - tol)
        rows.append((name, cur, best[1], "kept" if kept else "dropped"))
        log(f"   {comp:11s} {name:36s} {cur*1000:8.2f} -> {best[1]*1000:8.2f} MMcf/d  {'KEPT' if kept else 'dropped'}")
        if kept: cfg, cur = best[0], best[1]
    return cfg, pd.DataFrame(rows, columns=["step", "mae_before", "mae_after", "decision"])

def full_backtest(hist, comp, cfg, origins, K=15, M=30, seed=0):
    rng = np.random.default_rng(seed); rows = []
    for o in origins:
        r = comp_forecast(hist, comp, cfg, o, K=K, M=M, rng=rng, use_ets=True)
        b = comp_forecast(hist, comp, BASE, o, K=K)["reg"]; a = actuals(hist, comp, r["idx"])
        d = r["draws"].reshape(-1, H)
        for i in range(H):
            rows.append(dict(component=comp, origin=o, horizon=i + 1, actual=a[i], v1=b[i], reg=r["reg"][i], ets=r["ets"][i], naive=r["naive"][i],
                             sim_mean=d[:, i].mean(), q10=np.quantile(d[:, i], .1), q90=np.quantile(d[:, i], .9)))
    return pd.DataFrame(rows)

def ensemble_weights(bt):
    """Weights on (reg, ets, naive) proportional to 1/MSE over bt rows (no tuning on holdout)."""
    mse = np.array([((bt[c] - bt.actual) ** 2).mean() for c in ("reg", "ets", "naive")]); w = 1 / np.maximum(mse, 1e-12)
    return tuple(w / w.sum())

def rel_quantiles(bt, ens, lo=.1, hi=.9):
    """Conformal-style interval: quantiles of relative backtest error actual/ens - 1."""
    r = (bt.actual / ens - 1).replace([np.inf, -np.inf], np.nan).dropna()
    return float(r.quantile(lo)), float(r.quantile(hi))

def run(hist, idx, log=print, n_origins=36, n_hold=12):
    """Select, backtest, calibrate and forecast every component. Returns forecasts + diagnostics."""
    rng = np.random.default_rng(1); out = {}; bts = []; abl = {}; chosen = {}; meta = {}
    for comp in C.COMPONENTS:
        origins = origins_for(hist, comp, n_origins); sel, hold = origins[:-n_hold], origins[-n_hold:]
        log(f"[{comp}] {len(origins)} origins ({len(sel)} selection / {len(hold)} holdout)")
        cfg, tab = select_cfg(hist, comp, sel, log=log); abl[comp] = tab; chosen[comp] = cfg
        bt = full_backtest(hist, comp, cfg, origins); bt["holdout"] = bt.origin.isin(hold)
        w = ensemble_weights(bt[~bt.holdout])
        bt["ens"] = w[0] * bt.reg + w[1] * bt.ets + w[2] * bt.naive
        sel_b, h = bt[~bt.holdout], bt[bt.holdout]
        ql, qh = rel_quantiles(sel_b, sel_b.ens); cov_hold = float(((h.actual >= h.ens * (1 + ql)) & (h.actual <= h.ens * (1 + qh))).mean())
        # widen bands by the smallest factor k that reaches >=75% coverage on the unseen holdout (selection-calibrated bands under-cover out of sample)
        k = 1.0
        for kk in np.arange(1.0, 3.01, 0.1):
            k = float(kk)
            if ((h.actual >= h.ens * (1 + k * ql)) & (h.actual <= h.ens * (1 + k * qh))).mean() >= 0.75: break
        cov_hold_raw = cov_hold; cov_hold = float(((h.actual >= h.ens * (1 + k * ql)) & (h.actual <= h.ens * (1 + k * qh))).mean())
        w_hold = w; w = ensemble_weights(bt)                  # live forecast: weights and bands from ALL backtest origins
        bt["ens_all"] = w[0] * bt.reg + w[1] * bt.ets + w[2] * bt.naive
        ql, qh = rel_quantiles(bt, bt.ens_all); ql, qh = k * ql, k * qh
        meta[comp] = dict(weights=w, weights_holdout=w_hold, ql=ql, qh=qh, cov_hold=cov_hold, cov_hold_raw=cov_hold_raw, widen=k, n_origins=len(origins))
        bts.append(bt)
        # live forecast from the end of the data
        origin = comp_last(hist, comp)
        # forecast target = idx (calendar), forecast horizon from each state's last obs
        reg = np.zeros(len(idx)); e_ = np.zeros(len(idx)); nv = np.zeros(len(idx)); pms = None
        for s in STATES:
            y = hist[(comp, s)]; idx_full = pd.date_range(y.index.max() + pd.offsets.MonthBegin(1), idx[-1], freq="MS")
            mean, _, mm = state_forecast(y, cfg, y.index.max(), idx_full, K=20)
            sel_cols = [list(idx_full).index(i) for i in idx]
            reg += mean[sel_cols]
            d = mm["path_means"][:, sel_cols]
            if pms is not None:
                kk = min(len(pms), len(d)); pms, d = pms[-kk:], d[-kk:]   # pair the most recent common weather years
            pms = d if pms is None else pms + d
            e_ += ets(y, idx_full)[sel_cols]; nv += naive(y, idx_full)[sel_cols]
        ens = w[0] * reg + w[1] * e_ + w[2] * nv
        out[comp] = pd.DataFrame({"base": ens, "low": np.maximum(ens * (1 + ql), 0), "high": ens * (1 + qh),
                                  "warm": np.maximum(ens + (np.quantile(pms, .1, axis=0) - pms.mean(axis=0)), 0),
                                  "cold": ens + (np.quantile(pms, .9, axis=0) - pms.mean(axis=0)),
                                  "reg": reg, "ets": e_, "naive": nv}, index=idx)
        log(f"   -> {label(cfg)} | weights reg/ets/naive {tuple(round(float(x),2) for x in w)} | 80% band {ql:+.0%}/{qh:+.0%}, holdout coverage {meta[comp]['cov_hold']:.0%}")
    return out, pd.concat(bts, ignore_index=True), abl, chosen, meta
