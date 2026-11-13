#!/usr/bin/env python3
"""Monthly Permian gas balance: EIA production vs takeaway capacity vs Waha price.

capacity(month) = baseline + pipeline additions in service by that month
gap(month)      = production - capacity   (gap > 0: gas has to be curtailed -> Waha negative)

The baseline is not known. It is estimated as the value that best separates months where
Waha averaged below zero from months where it did not. Treat it as an estimate.
"""
import csv
from collections import defaultdict
from pathlib import Path


def read_waha_monthly(path: Path) -> dict[str, float]:
    by_month = defaultdict(list)
    with path.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            by_month[r["date"][:7]].append(float(r["waha_usd_mmbtu"]))
    # skip partial months at the edges of the history
    return {m: sum(v) / len(v) for m, v in by_month.items() if len(v) >= 15}


def read_production(path: Path) -> dict[str, float]:
    out = {}
    with path.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if r["series"] == "marketed_gas_bcfd":
                out[r["period"]] = float(r["value"])
    return out


def read_additions(path: Path) -> list[tuple[str, float]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return [(r["approx_in_service"], float(r["capacity_added_bcfd"])) for r in csv.DictReader(f)]


def capacity(month: str, baseline: float, additions: list[tuple[str, float]]) -> float:
    return baseline + sum(c for date, c in additions if date <= month)


def main() -> None:
    waha = read_waha_monthly(Path("data/waha_oilpriceapi_2024_2026.csv"))
    prod = read_production(Path("data/eia_permian_steo.csv"))
    adds = read_additions(Path("data/permian_takeaway_additions.csv"))
    months = sorted(m for m in waha if m in prod)

    # Grid-search the baseline: predict "negative Waha" when gap > 0
    best = []
    top_acc = -1.0
    for tenth in range(100, 400):
        base = tenth / 10
        hits = sum(((prod[m] - capacity(m, base, adds)) > 0) == (waha[m] < 0) for m in months)
        acc = hits / len(months)
        if acc > top_acc + 1e-9:
            top_acc, best = acc, [base]
        elif abs(acc - top_acc) < 1e-9:
            best.append(base)
    base = best[len(best) // 2]
    print(f"Months used: {len(months)} ({months[0]} to {months[-1]})")
    print(f"Best baseline capacity: {min(best):.1f} to {max(best):.1f} Bcf/d (using {base:.1f}); "
          f"classification accuracy {top_acc:.0%}")

    out = Path("output/waha_balance_monthly.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["month", "waha_avg_usd", "production_bcfd", "capacity_bcfd", "gap_bcfd", "model_says_negative"])
        for m in sorted(prod):
            if m < months[0]:
                continue
            cap = capacity(m, base, adds)
            gap = prod[m] - cap
            w.writerow([m, f"{waha[m]:.2f}" if m in waha else "", f"{prod[m]:.2f}", f"{cap:.2f}", f"{gap:.2f}", gap > 0])
            if m in waha:
                print(f"{m}  waha {waha[m]:6.2f}  prod {prod[m]:5.1f}  cap {cap:5.1f}  gap {gap:5.1f}")
            else:
                print(f"{m}  waha   n/a   prod {prod[m]:5.1f}  cap {cap:5.1f}  gap {gap:5.1f}  (forecast)")
    print(f"Wrote: {out}")


if __name__ == "__main__":
    main()
