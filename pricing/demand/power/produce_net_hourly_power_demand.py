#!/usr/bin/env python3
import argparse
import csv
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Expand daily MW totals to 24 hourly rows with 1/24 allocation and optional fixed subtractions."
        )
    )
    parser.add_argument(
        "--input",
        default="output/august_demand_prediction_vs_actual.csv",
        help="Input CSV with one row per day.",
    )
    parser.add_argument(
        "--date-col",
        default="date",
        help="Date column name.",
    )
    parser.add_argument(
        "--value-cols",
        nargs="+",
        default=["actual_demand_units", "predicted_demand_units"],
        help="Daily total columns to expand.",
    )
    parser.add_argument(
        "--subtract-renewables",
        "--subtract-a",
        dest="subtract_renewables",
        type=float,
        default=14000.0,
        help="Fixed subtraction value for renewables.",
    )
    parser.add_argument(
        "--subtract-imports",
        "--subtract-b",
        dest="subtract_imports",
        type=float,
        default=5000.0,
        help="Fixed subtraction value for imports.",
    )
    parser.add_argument(
        "--output",
        default="output/august_hourly_allocated.csv",
        help="Output CSV path.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    in_path = Path(args.input)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with in_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise SystemExit("Input CSV has no header.")

        for col in [args.date_col, *args.value_cols]:
            if col not in reader.fieldnames:
                raise SystemExit(f"Missing required column: {col}")

        out_fields = [args.date_col, "hour"]
        for col in args.value_cols:
            out_fields.extend(
                [
                    f"{col}_daily_total",
                    f"{col}_hourly_allocated_1_24",
                    f"{col}_hourly_minus_{int(args.subtract_renewables)}",
                    f"{col}_hourly_minus_{int(args.subtract_imports)}",
                    f"{col}_hourly_minus_{int(args.subtract_renewables)}_minus_{int(args.subtract_imports)}",
                ]
            )

        rows_written = 0
        days = 0
        with out_path.open("w", encoding="utf-8", newline="") as out_f:
            writer = csv.DictWriter(out_f, fieldnames=out_fields)
            writer.writeheader()

            for row in reader:
                day = row[args.date_col]
                days += 1

                totals = {}
                for col in args.value_cols:
                    try:
                        totals[col] = float(row[col])
                    except ValueError:
                        totals[col] = float("nan")

                for hour in range(1, 25):
                    out_row = {args.date_col: day, "hour": hour}
                    for col, daily_total in totals.items():
                        hourly = daily_total / 24.0
                        out_row[f"{col}_daily_total"] = f"{daily_total:.6f}"
                        out_row[f"{col}_hourly_allocated_1_24"] = f"{hourly:.6f}"
                        out_row[f"{col}_hourly_minus_{int(args.subtract_renewables)}"] = f"{(hourly - args.subtract_renewables):.6f}"
                        out_row[f"{col}_hourly_minus_{int(args.subtract_imports)}"] = f"{(hourly - args.subtract_imports):.6f}"
                        out_row[
                            f"{col}_hourly_minus_{int(args.subtract_renewables)}_minus_{int(args.subtract_imports)}"
                        ] = f"{(hourly - args.subtract_renewables - args.subtract_imports):.6f}"

                    writer.writerow(out_row)
                    rows_written += 1

    print(f"Input: {in_path}")
    print(f"Days processed: {days}")
    print(f"Rows written: {rows_written}")
    print(f"Output: {out_path}")


if __name__ == "__main__":
    main()
