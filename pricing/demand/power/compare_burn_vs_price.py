#!/usr/bin/env python3
"""Compare daily Far West power burn with a Bloomberg daily price export (.xlsx)."""
import argparse
import csv
import datetime as dt
import math
from collections import defaultdict
from pathlib import Path

from build_natural_gas_merit_order import XlsxReader, as_float


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--price-xlsx", help="Bloomberg export: header row 'Date', 'PX_LAST', ...")
    p.add_argument("--price-csv", help="CSV with columns date (YYYY-MM-DD) and price in the second column.")
    p.add_argument("--name", required=True, help="Short label used in the output file name.")
    p.add_argument("--burn", default="output/far_west_power_burn_by_day.csv")
    p.add_argument("--burn-col", default="daily_power_burn_sum_nameplate_x_heat_rate")
    return p.parse_args()


def read_bloomberg_prices(path: Path) -> dict[dt.date, float]:
    xr = XlsxReader(path)
    try:
        rows = list(xr.iter_sheet_rows(list(xr.sheet_targets)[0]))
    finally:
        xr.close()

    header = next(i for i, r in enumerate(rows) if str(r.get(0, "")).strip() == "Date")
    prices = {}
    for r in rows[header + 1 :]:
        serial = as_float(r.get(0, ""))
        px = as_float(r.get(1, ""))  # PX_LAST; '#N/A N/A' rows are skipped
        if serial is None or px is None:
            continue
        prices[dt.date(1899, 12, 30) + dt.timedelta(days=int(serial))] = px
    return prices


def pearson(xs: list[float], ys: list[float]) -> float:
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    return sxy / math.sqrt(sxx * syy) if sxx and syy else float("nan")


def main() -> None:
    args = parse_args()
    if args.price_csv:
        with Path(args.price_csv).open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))[1:]
        prices = {dt.date.fromisoformat(r[0]): float(r[1]) for r in rows if len(r) > 1 and r[1] != ""}
    elif args.price_xlsx:
        prices = read_bloomberg_prices(Path(args.price_xlsx))
    else:
        raise SystemExit("Give --price-xlsx or --price-csv.")

    burn = {}
    with Path(args.burn).open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            burn[dt.date.fromisoformat(r["date"])] = float(r[args.burn_col])

    days = sorted(set(burn) & set(prices))
    if len(days) < 3:
        raise SystemExit("Fewer than 3 overlapping days between burn and prices.")

    out = Path(f"output/burn_vs_{args.name}.csv")
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "burn_mmbtu_per_day", f"{args.name}_price"])
        for d in days:
            w.writerow([d.isoformat(), f"{burn[d]:.2f}", prices[d]])

    xs = [prices[d] for d in days]
    ys = [burn[d] for d in days]
    # also: does today's price relate to tomorrow's burn?
    lag_days = [d for d in days if d + dt.timedelta(days=1) in burn]
    r_lead = pearson([prices[d] for d in lag_days], [burn[d + dt.timedelta(days=1)] for d in lag_days])

    print(f"Price series: {args.name}; overlapping days: {len(days)} ({days[0]} to {days[-1]})")
    print(f"Correlation, price vs same-day burn: {pearson(xs, ys):.3f}")
    print(f"Correlation, price vs next-day burn: {r_lead:.3f}")

    monthly = defaultdict(lambda: [[], []])
    for d in days:
        monthly[d.strftime("%Y-%m")][0].append(prices[d])
        monthly[d.strftime("%Y-%m")][1].append(burn[d])
    print("month     avg_price  avg_burn_mmbtu_d")
    for m, (pv, bv) in sorted(monthly.items()):
        print(f"{m}   {sum(pv)/len(pv):8.2f}  {sum(bv)/len(bv):12.0f}")
    print(f"Wrote: {out}")


if __name__ == "__main__":
    main()
