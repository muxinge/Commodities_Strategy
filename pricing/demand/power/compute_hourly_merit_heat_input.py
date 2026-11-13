#!/usr/bin/env python3
import argparse
import csv
from pathlib import Path


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=(
            "Compute cumulative merit order capacity and hourly sum(nameplate_capacity * heat_rate) "
            "for units with cumulative capacity <= hourly demand."
        )
    )
    p.add_argument(
        "--merit-order",
        default="output/natural_gas_merit_order.csv",
        help="Merit-order CSV with nameplate_capacity_mw and heat_rate_mmbtu_per_mwh columns.",
    )
    p.add_argument(
        "--hourly-demand",
        default="output/august_pred_only_hourly_allocated.csv",
        help="Hourly demand CSV.",
    )
    p.add_argument(
        "--demand-col",
        default="predicted_demand_units_hourly_minus_4666_minus_2000",
        help="Column in hourly-demand file to use as demand (MW).",
    )
    p.add_argument(
        "--output-merit",
        default="output/natural_gas_merit_order_with_cumulative.csv",
        help="Output CSV with cumulative nameplate capacity by merit rank.",
    )
    p.add_argument(
        "--output-hourly",
        default="output/power_burn.csv",
        help="Output CSV with hourly selected units and sum(nameplate*heat_rate).",
    )
    p.add_argument(
        "--output-daily",
        default="output/power_burn_by_day.csv",
        help="Output CSV with daily sum of hourly sum(nameplate*heat_rate).",
    )
    return p.parse_args()


def as_float(s: str) -> float | None:
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def main() -> None:
    args = parse_args()
    merit_path = Path(args.merit_order)
    hourly_path = Path(args.hourly_demand)
    out_merit = Path(args.output_merit)
    out_hourly = Path(args.output_hourly)
    out_daily = Path(args.output_daily)
    out_merit.parent.mkdir(parents=True, exist_ok=True)
    out_hourly.parent.mkdir(parents=True, exist_ok=True)
    out_daily.parent.mkdir(parents=True, exist_ok=True)

    units = []
    with merit_path.open("r", encoding="utf-8", newline="") as f:
        r = csv.DictReader(f)
        for row in r:
            cap = as_float(row.get("nameplate_capacity_mw", ""))
            hr = as_float(row.get("heat_rate_mmbtu_per_mwh", ""))
            if cap is None or hr is None:
                continue
            row["_cap"] = cap
            row["_hr"] = hr
            units.append(row)

    units.sort(
        key=lambda x: (
            x["_hr"],
            -x["_cap"],
            x.get("plant_name", ""),
            x.get("generator_id", ""),
        )
    )

    cumulative = 0.0
    merit_rows = []
    for i, u in enumerate(units, start=1):
        cumulative += u["_cap"]
        out = {k: v for k, v in u.items() if not k.startswith("_")}
        out["merit_rank"] = str(i)
        out["cumulative_nameplate_capacity_mw"] = f"{cumulative:.6f}"
        merit_rows.append(out)

    with out_merit.open("w", encoding="utf-8", newline="") as f:
        if merit_rows:
            cols = list(merit_rows[0].keys())
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(merit_rows)

    # Precompute prefix sums for faster hourly evaluation.
    prefix_caps = []
    prefix_cap_x_hr = []
    cum_cap = 0.0
    cum_cap_x_hr = 0.0
    for u in units:
        cum_cap += u["_cap"]
        cum_cap_x_hr += u["_cap"] * u["_hr"]
        prefix_caps.append(cum_cap)
        prefix_cap_x_hr.append(cum_cap_x_hr)

    def rightmost_index_leq(target: float) -> int:
        lo, hi = 0, len(prefix_caps) - 1
        ans = -1
        while lo <= hi:
            mid = (lo + hi) // 2
            if prefix_caps[mid] <= target:
                ans = mid
                lo = mid + 1
            else:
                hi = mid - 1
        return ans

    hourly_rows = []
    with hourly_path.open("r", encoding="utf-8", newline="") as f:
        r = csv.DictReader(f)
        if args.demand_col not in (r.fieldnames or []):
            raise SystemExit(f"Missing demand column: {args.demand_col}")

        for idx, row in enumerate(r, start=1):
            d_raw = as_float(row.get(args.demand_col, ""))
            demand = max(0.0, d_raw if d_raw is not None else 0.0)

            j = rightmost_index_leq(demand)
            selected_units = j + 1
            selected_capacity = prefix_caps[j] if j >= 0 else 0.0
            cap_x_hr = prefix_cap_x_hr[j] if j >= 0 else 0.0
            weighted_hr = (cap_x_hr / selected_capacity) if selected_capacity > 0 else 0.0

            out = {
                "row_index": idx,
                "date": row.get("date", ""),
                "hour": row.get("hour", ""),
                "demand_mw": f"{demand:.6f}",
                "selected_units": str(selected_units),
                "selected_nameplate_capacity_mw": f"{selected_capacity:.6f}",
                "sum_nameplate_x_heat_rate": f"{cap_x_hr:.6f}",
                "selected_weighted_avg_heat_rate": f"{weighted_hr:.6f}",
            }
            hourly_rows.append(out)

    with out_hourly.open("w", encoding="utf-8", newline="") as f:
        cols = [
            "row_index",
            "date",
            "hour",
            "demand_mw",
            "selected_units",
            "selected_nameplate_capacity_mw",
            "sum_nameplate_x_heat_rate",
            "selected_weighted_avg_heat_rate",
        ]
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(hourly_rows)

    daily = {}
    for row in hourly_rows:
        day = row["date"]
        if day not in daily:
            daily[day] = {
                "date": day,
                "hour_count": 0,
                "daily_power_burn_sum_nameplate_x_heat_rate": 0.0,
            }
        daily[day]["hour_count"] += 1
        daily[day]["daily_power_burn_sum_nameplate_x_heat_rate"] += float(row["sum_nameplate_x_heat_rate"])

    with out_daily.open("w", encoding="utf-8", newline="") as f:
        cols = [
            "date",
            "hour_count",
            "daily_power_burn_sum_nameplate_x_heat_rate",
        ]
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for day in sorted(daily):
            v = daily[day]
            w.writerow(
                {
                    "date": day,
                    "hour_count": v["hour_count"],
                    "daily_power_burn_sum_nameplate_x_heat_rate": f"{v['daily_power_burn_sum_nameplate_x_heat_rate']:.6f}",
                }
            )

    print(f"Wrote: {out_merit}")
    print(f"Wrote: {out_hourly}")
    print(f"Wrote: {out_daily}")
    print(f"Merit units used: {len(units)}")
    print(f"Hourly rows processed: {len(hourly_rows)}")


if __name__ == "__main__":
    main()
