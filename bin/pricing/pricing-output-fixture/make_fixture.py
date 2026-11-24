"""SYNTHETIC pricing-model output, for building a risk model against.

This emulates what the pricing model emits *after* the optimisation: the
implied price of gas at the Permian node per delivery month, as a
distribution. In a cost-minimising LP that price is the dual of the gas
balance constraint, so the price is derived from the balance rather than
drawn independently.

Nothing here is real. Every level is an invented round number; no market
print, date or contract appears anywhere in this file or its output.

The chain, so a consumer can see why a price moved:

    supply - local demand - net storage        = net exports required
    takeaway capacity - net exports required   = headroom
    basis widens as headroom closes            (congestion pricing)
    waha = henry hub + basis

Seasonality is in local demand, not storage: winter heating keeps gas in
basin so basis tightens, and the spring demand trough pushes more gas at a
fixed takeaway so basis widens. That is the real Permian pattern.

Uncertainty grows with horizon (sqrt of months to delivery) and arrives
through two channels with deliberately different correlation structure:

  * Henry Hub moves on a near-common factor, so its calendar spreads barely
    move.
  * Net storage surprises are month-specific, and storage is what sets
    headroom, so the basis decorrelates across months and its calendar
    spreads move an order of magnitude more.

That asymmetry is the one property calibrated against the real panel, because
it is what a basis-spread risk model lives or dies on.

Run: python make_fixture.py [--paths 2000] [--seed 7]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "fixture"

ISSUED = "2026-11-18"
NODE = "permian"
BOM = "2026-11"
MONTHS = ["2026-12", "2027-01", "2027-02", "2027-03", "2027-04", "2027-05"]

#: INVENTED Henry Hub reference, $/MMBtu, winter-peaking.
HH_0 = np.array([3.00, 3.40, 3.10, 2.60, 2.50, 2.55])

#: INVENTED component levels, Bcf/d. Supply is basin dry gas; local demand is
#: residential + commercial + industrial + field use + power burn, seasonal.
SUPPLY_0 = 29.00
LOCAL_DEMAND_0 = np.array([3.10, 3.35, 3.05, 2.40, 2.25, 2.30])
#: Net storage, Bcf/month, positive = injection. Our component's shape.
S_NET_BCF = np.array([-8.4, -9.1, -4.2, 3.6, 6.1, 6.8])
#: INVENTED takeaway capacity, Bcf/d. High utilisation is the realistic state
#: and is what makes basis volatile.
TAKEAWAY = 28.50

#: Congestion curve: basis = B_LOW + SPAN * sigmoid((headroom - H0) / K).
B_LOW, SPAN, H0, K = -2.80, 2.35, 1.95, 0.32
BASIS_FLOOR, BASIS_CEIL = -4.50, -0.12

#: Uncertainty per sqrt(month to delivery).
HH_COMMON_SD, HH_IDIO_SD = 0.22, 0.05        # HH: mostly a common level shock
SUPPLY_SD = 0.45                              # basin-wide, so common
DEMAND_SD = 0.10                              # common
STORAGE_SD = 0.28                             # MONTH-SPECIFIC
CAPACITY_SD = 0.45                            # MONTH-SPECIFIC: maintenance / outages
BASIS_RESID_SD = 0.06                         # market noise the balance misses

SCENARIOS = ("base", "p05", "p25", "p75", "p95", "warm", "cold",
             "high_production", "low_production")


def _days(period: str) -> int:
    return pd.Period(period, freq="M").days_in_month


def _sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def _basis_from_headroom(headroom):
    raw = B_LOW + SPAN * _sigmoid((headroom - H0) / K)
    return np.clip(raw, BASIS_FLOOR, BASIS_CEIL)


def simulate(rng, paths):
    """Returns per-path arrays shaped (paths, len(MONTHS))."""
    n = len(MONTHS)
    h = np.sqrt(np.arange(1, n + 1))                  # months to delivery

    storage_bcf_d = S_NET_BCF / np.array([_days(m) for m in MONTHS])

    hh = (HH_0
          + rng.standard_normal((paths, 1)) * HH_COMMON_SD * h
          + rng.standard_normal((paths, n)) * HH_IDIO_SD * h)

    supply = SUPPLY_0 + rng.standard_normal((paths, 1)) * SUPPLY_SD * h
    demand = LOCAL_DEMAND_0 + rng.standard_normal((paths, 1)) * DEMAND_SD * h
    storage = storage_bcf_d + rng.standard_normal((paths, n)) * STORAGE_SD * h

    exports = supply - demand - storage
    # Takeaway is not a constant: scheduled maintenance and outages hit
    # individual months, and that is the dominant month-specific driver of
    # Waha basis. It is also what decorrelates basis across the strip while
    # leaving Henry Hub -- a national benchmark -- untouched.
    capacity = TAKEAWAY + rng.standard_normal((paths, n)) * CAPACITY_SD * h
    headroom = capacity - exports
    basis = _basis_from_headroom(headroom) + rng.standard_normal((paths, n)) * BASIS_RESID_SD * h

    return dict(hh=hh, supply=supply + np.zeros((paths, n)),
                demand=demand + np.zeros((paths, n)), storage=storage,
                exports=exports, headroom=headroom, basis=basis,
                capacity=capacity, waha=hh + basis, utilisation=exports / capacity)


def paths_frame(sim, paths):
    rows = []
    for p in range(paths):
        for i, month in enumerate(MONTHS):
            rows.append(dict(
                path_id=p, period=month, period_type="month", node=NODE,
                hh_usd_mmbtu=round(float(sim["hh"][p, i]), 4),
                waha_basis_usd_mmbtu=round(float(sim["basis"][p, i]), 4),
                waha_usd_mmbtu=round(float(sim["waha"][p, i]), 4),
                supply_bcf_d=round(float(sim["supply"][p, i]), 4),
                local_demand_bcf_d=round(float(sim["demand"][p, i]), 4),
                net_storage_bcf_d=round(float(sim["storage"][p, i]), 4),
                net_exports_bcf_d=round(float(sim["exports"][p, i]), 4),
                takeaway_capacity_bcf_d=round(float(sim["capacity"][p, i]), 4),
                takeaway_headroom_bcf_d=round(float(sim["headroom"][p, i]), 4),
                takeaway_utilisation=round(float(sim["utilisation"][p, i]), 4),
                issued_at=ISSUED, source_vintage=ISSUED,
                method="SYNTHETIC FIXTURE -- balance-implied node price, not a model output",
                synthetic=True,
            ))
    return pd.DataFrame(rows)


def scenarios_frame(sim):
    """The same forecast on the nine contract scenarios, so it matches the
    schema the components emit. p05..p95 are path quantiles; warm/cold and
    the production pair are deterministic shifts, as a component with a
    directional view would emit."""
    q = {"p05": 0.05, "p25": 0.25, "base": 0.50, "p75": 0.75, "p95": 0.95}
    rows = []
    for i, month in enumerate(MONTHS):
        hh, basis, waha = sim["hh"][:, i], sim["basis"][:, i], sim["waha"][:, i]
        head = sim["headroom"][:, i]
        vals = {}
        for name, prob in q.items():
            vals[name] = (float(np.quantile(hh, prob)),
                          float(np.quantile(basis, prob)),
                          float(np.quantile(waha, prob)))
        med_h = float(np.median(head))
        # Warm/cold shift local demand, and headroom moves WITH demand: a warm
        # winter burns less gas in basin, so more has to leave against a fixed
        # takeaway, headroom closes and basis WIDENS. (Supply is the opposite
        # sign -- more production fills the pipes -- which is why the loop
        # below subtracts.)
        for name, d_demand in (("warm", -0.35), ("cold", +0.35)):
            b = float(_basis_from_headroom(med_h + d_demand))
            vals[name] = (float(np.median(hh)), b, float(np.median(hh)) + b)
        for name, d_supply in (("high_production", +0.80), ("low_production", -0.80)):
            b = float(_basis_from_headroom(med_h - d_supply))
            vals[name] = (float(np.median(hh)), b, float(np.median(hh)) + b)
        for name, (h_, b_, w_) in vals.items():
            for series, value in (("HenryHub", h_), ("WahaBasis", b_), ("WahaOutright", w_)):
                rows.append(dict(
                    series=series, period=month, period_type="month", scenario=name,
                    value=round(value, 4), unit="USD/MMBtu", node=NODE,
                    issued_at=ISSUED, source_vintage=ISSUED,
                    method="SYNTHETIC FIXTURE -- not a model output", synthetic=True,
                ))
    return pd.DataFrame(rows)


def net_exports_frame(sim):
    """The one component that does not exist yet, in the shared contract
    schema. Bcf/d, positive = gas leaving the basin."""
    q = {"p05": 0.05, "p25": 0.25, "base": 0.50, "p75": 0.75, "p95": 0.95}
    rows = []
    periods = [(BOM, "bom")] + [(m, "month") for m in MONTHS]
    for period, ptype in periods:
        i = 0 if period == BOM else MONTHS.index(period)
        e = sim["exports"][:, i]
        vals = {k: float(np.quantile(e, p)) for k, p in q.items()}
        vals["warm"] = vals["base"] + 0.35
        vals["cold"] = vals["base"] - 0.35
        vals["high_production"] = vals["base"] + 0.80
        vals["low_production"] = vals["base"] - 0.80
        for scenario in SCENARIOS:
            rows.append(dict(
                component="NetExports", period=period, period_type=ptype,
                scenario=scenario, value=round(vals[scenario], 6), node=NODE,
                issued_at=ISSUED, source_vintage=ISSUED,
                method=("SYNTHETIC FIXTURE -- not a model output"
                        + ("; bom filled from the first forward month" if period == BOM else "")),
                synthetic=True,
            ))
    return pd.DataFrame(rows)


def run_meta(sim, paths, seed):
    basis_med = [round(float(np.median(sim["basis"][:, i])), 4) for i in range(len(MONTHS))]
    waha_med = [round(float(np.median(sim["waha"][:, i])), 4) for i in range(len(MONTHS))]
    return dict(
        synthetic=True,
        note="SYNTHETIC. Emulates the pricing model's post-optimisation output.",
        issued_at=ISSUED, node=NODE, paths=paths, seed=seed,
        months=MONTHS,
        price_is="dual of the gas balance constraint (marginal value of gas at the node)",
        takeaway_capacity_bcf_d=dict(mean=TAKEAWAY, month_specific_sd_per_sqrt_month=CAPACITY_SD),
        congestion_curve=dict(form="basis = B_LOW + SPAN * sigmoid((headroom - H0) / K)",
                              B_LOW=B_LOW, SPAN=SPAN, H0=H0, K=K,
                              clipped_to=[BASIS_FLOOR, BASIS_CEIL]),
        median_waha_basis_usd_mmbtu=dict(zip(MONTHS, basis_med)),
        median_waha_usd_mmbtu=dict(zip(MONTHS, waha_med)),
        uncertainty="grows as sqrt(months to delivery)",
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paths", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)
    OUT.mkdir(parents=True, exist_ok=True)

    sim = simulate(rng, args.paths)
    paths_frame(sim, args.paths).to_csv(OUT / "pricing_output_paths.csv", index=False)
    scenarios_frame(sim).to_csv(OUT / "pricing_output_scenarios.csv", index=False)
    net_exports_frame(sim).to_csv(OUT / "net_exports.csv", index=False)
    (OUT / "pricing_run.json").write_text(
        json.dumps(run_meta(sim, args.paths, args.seed), indent=2) + "\n")

    # --- what came out ---
    print(f"paths {args.paths}  seed {args.seed}\n")
    print(f"{'month':<9}{'headroom':>10}{'util':>8}{'basis p05':>11}{'p50':>8}{'p95':>8}"
          f"{'waha p50':>10}")
    for i, m in enumerate(MONTHS):
        b, h, u, w = sim["basis"][:, i], sim["headroom"][:, i], sim["utilisation"][:, i], sim["waha"][:, i]
        print(f"{m:<9}{np.median(h):>10.2f}{np.median(u):>8.1%}"
              f"{np.quantile(b,.05):>11.2f}{np.median(b):>8.2f}{np.quantile(b,.95):>8.2f}"
              f"{np.median(w):>10.2f}")
    d_hh = np.diff(sim["hh"], axis=1)
    d_bs = np.diff(sim["basis"], axis=1)
    sd_hh, sd_bs = d_hh.std(axis=0, ddof=1).mean(), d_bs.std(axis=0, ddof=1).mean()
    print(f"\ncalendar-spread sd at the forecast horizon: hh {sd_hh:.3f}  basis {sd_bs:.3f}"
          f"   ratio {sd_bs/sd_hh:.1f}x")
    print(f"basis share of calendar-spread variance: {sd_bs**2/(sd_hh**2+sd_bs**2):.1%}"
          f"   (measured on the real panel: 98.0%)")
    cm_hh = np.corrcoef(sim["hh"], rowvar=False)
    cm_bs = np.corrcoef(sim["basis"], rowvar=False)
    off = ~np.eye(len(MONTHS), dtype=bool)
    print(f"mean cross-month correlation: hh {cm_hh[off].mean():.2f}  basis {cm_bs[off].mean():.2f}")
    print(f"basis stayed negative on {(sim['basis'] < 0).mean():.1%} of cells")
    for f in sorted(OUT.iterdir()):
        print(f"  {f.name:<32}{f.stat().st_size/1024:>8.1f} KB")


if __name__ == "__main__":
    main()
