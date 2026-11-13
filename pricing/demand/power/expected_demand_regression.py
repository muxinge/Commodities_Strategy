#!/usr/bin/env python3
import argparse
import csv
import datetime as dt
import math
import re
from html import escape
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Train linear regression on selected months and predict other months using x=avg(DBT,DPT), y=daily demand."
        )
    )
    parser.add_argument(
        "--demand-files",
        nargs="+",
        default=["data/ercot_permian_load_2025.csv"],
        help="One or more ERCOT load CSV files (from ercot_client.py).",
    )
    parser.add_argument(
        "--weather-file",
        default="data/midland_weather_2025.csv",
        help="Midland hourly weather CSV (from ercot_client.py).",
    )
    parser.add_argument(
        "--demand-col",
        default="far_west_mw",
        help="Load column to model (far_west_mw, west_mw, ercot_total_mw).",
    )
    parser.add_argument(
        "--feature",
        choices=["lag1", "weather"],
        default="lag1",
        help="Independent variable: previous-day demand (lag1) or avg(DBT,DPT) (weather).",
    )
    parser.add_argument(
        "--demand-agg",
        choices=["sum", "mean"],
        default="sum",
        help="Aggregate hourly MW to daily demand as sum (MWh/day) or mean (MW).",
    )
    parser.add_argument(
        "--output",
        default="output/august_demand_prediction_vs_actual.csv",
        help="Output CSV path for predicted vs actual rows.",
    )
    parser.add_argument(
        "--train-months",
        nargs="+",
        type=int,
        default=[6, 7],
        help="Training months as integers, e.g. 6 7.",
    )
    parser.add_argument(
        "--predict-months",
        nargs="+",
        type=int,
        default=[8],
        help="Prediction/evaluation months as integers, e.g. 8.",
    )
    return parser.parse_args()


def numeric_prefix(token: str) -> float:
    match = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)", token)
    if not match:
        raise ValueError(f"No numeric prefix in token: {token!r}")
    return float(match.group(1))


def load_daily_weather_avg_temp(weather_path: Path) -> dict[dt.date, float]:
    per_day: dict[dt.date, list[float]] = {}

    with weather_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            try:
                key = dt.date.fromisoformat(row["time_local"][:10])
                dbt = float(row["dbt_c"])
                dpt = float(row["dpt_c"])
            except (ValueError, KeyError):
                continue

            x = (dbt + dpt) / 2.0
            per_day.setdefault(key, []).append(x)

    daily_avg: dict[dt.date, float] = {}
    for day, values in per_day.items():
        if values:
            daily_avg[day] = sum(values) / len(values)

    return daily_avg


def load_daily_demand(
    demand_paths: list[Path],
    demand_col: str,
    agg: str,
) -> dict[dt.date, float]:
    day_values: dict[dt.date, list[float]] = {}

    for demand_path in demand_paths:
        with demand_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    day = dt.date.fromisoformat(row["date"])
                    mw = float(row[demand_col])
                except (ValueError, KeyError):
                    continue

                day_values.setdefault(day, []).append(mw)

    daily_demand: dict[dt.date, float] = {}
    for day, values in day_values.items():
        if not values:
            continue
        if agg == "sum":
            daily_demand[day] = sum(values)
        else:
            daily_demand[day] = sum(values) / len(values)

    return daily_demand


def fit_linear_regression(xs: list[float], ys: list[float]) -> tuple[float, float, float]:
    if len(xs) != len(ys) or len(xs) < 2:
        raise ValueError("Need at least 2 matched points for regression.")

    x_mean = sum(xs) / len(xs)
    y_mean = sum(ys) / len(ys)

    var_x = sum((x - x_mean) ** 2 for x in xs)
    if math.isclose(var_x, 0.0):
        raise ValueError("Independent variable has zero variance.")

    cov_xy = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys))
    slope = cov_xy / var_x
    intercept = y_mean - slope * x_mean

    y_pred = [intercept + slope * x for x in xs]
    ss_res = sum((y - p) ** 2 for y, p in zip(ys, y_pred))
    ss_tot = sum((y - y_mean) ** 2 for y in ys)
    r2 = 1.0 - (ss_res / ss_tot if not math.isclose(ss_tot, 0.0) else 0.0)

    return intercept, slope, r2


def regression_r2(xs: list[float], ys: list[float], intercept: float, slope: float) -> float:
    if not xs:
        return float("nan")
    y_mean = sum(ys) / len(ys)
    y_pred = [intercept + slope * x for x in xs]
    ss_res = sum((y - p) ** 2 for y, p in zip(ys, y_pred))
    ss_tot = sum((y - y_mean) ** 2 for y in ys)
    if math.isclose(ss_tot, 0.0):
        return 0.0
    return 1.0 - (ss_res / ss_tot)


def mae(actual: list[float], pred: list[float]) -> float:
    return sum(abs(a - p) for a, p in zip(actual, pred)) / len(actual)


def rmse(actual: list[float], pred: list[float]) -> float:
    return math.sqrt(sum((a - p) ** 2 for a, p in zip(actual, pred)) / len(actual))


def mape(actual: list[float], pred: list[float]) -> float:
    terms = [abs((a - p) / a) for a, p in zip(actual, pred) if not math.isclose(a, 0.0)]
    if not terms:
        return float("nan")
    return 100.0 * (sum(terms) / len(terms))


def write_actual_vs_pred_svg(
    out_path: Path,
    dates: list[dt.date],
    actual: list[float],
    predicted: list[float],
    title: str,
    y_label: str,
) -> None:
    width = 1200
    height = 620
    left = 90
    right = 30
    top = 60
    bottom = 120
    plot_w = width - left - right
    plot_h = height - top - bottom

    y_min = min(min(actual), min(predicted))
    y_max = max(max(actual), max(predicted))
    if math.isclose(y_min, y_max):
        y_min -= 1.0
        y_max += 1.0
    y_pad = 0.05 * (y_max - y_min)
    y_min -= y_pad
    y_max += y_pad

    n = len(dates)
    x_den = max(1, n - 1)

    def x_px(i: int) -> float:
        return left + (i / x_den) * plot_w

    def y_px(y: float) -> float:
        return top + (1.0 - ((y - y_min) / (y_max - y_min))) * plot_h

    def line_points(vals: list[float]) -> str:
        return " ".join(f"{x_px(i):.2f},{y_px(v):.2f}" for i, v in enumerate(vals))

    y_ticks = 6
    y_grid = []
    y_labels = []
    for j in range(y_ticks + 1):
        v = y_min + (j / y_ticks) * (y_max - y_min)
        py = y_px(v)
        y_grid.append(f'<line x1="{left}" y1="{py:.2f}" x2="{left + plot_w}" y2="{py:.2f}" stroke="#d7dde5" stroke-width="1"/>')
        y_labels.append(
            f'<text x="{left - 10}" y="{py + 4:.2f}" text-anchor="end" font-size="12" fill="#2f3a4a">{v:,.0f}</text>'
        )

    x_labels = []
    tick_count = min(8, n)
    if tick_count > 0:
        for j in range(tick_count):
            i = round(j * (n - 1) / max(1, tick_count - 1))
            px = x_px(i)
            lbl = dates[i].isoformat()
            x_labels.append(
                f'<line x1="{px:.2f}" y1="{top + plot_h}" x2="{px:.2f}" y2="{top + plot_h + 6}" stroke="#4a5568" stroke-width="1"/>'
            )
            x_labels.append(
                f'<text x="{px:.2f}" y="{top + plot_h + 24}" text-anchor="middle" font-size="11" fill="#2f3a4a">{lbl}</text>'
            )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
  <rect x="0" y="0" width="{width}" height="{height}" fill="#f8fafc"/>
  <text x="{width/2:.0f}" y="30" text-anchor="middle" font-size="20" fill="#1f2937" font-family="Helvetica, Arial, sans-serif">{escape(title)}</text>
  <line x1="{left}" y1="{top}" x2="{left}" y2="{top + plot_h}" stroke="#4a5568" stroke-width="1.5"/>
  <line x1="{left}" y1="{top + plot_h}" x2="{left + plot_w}" y2="{top + plot_h}" stroke="#4a5568" stroke-width="1.5"/>
  {''.join(y_grid)}
  {''.join(y_labels)}
  {''.join(x_labels)}
  <polyline fill="none" stroke="#1d4ed8" stroke-width="2.5" points="{line_points(actual)}"/>
  <polyline fill="none" stroke="#dc2626" stroke-width="2.5" points="{line_points(predicted)}"/>
  <text x="{left + plot_w/2:.2f}" y="{height - 18}" text-anchor="middle" font-size="13" fill="#2f3a4a">Date</text>
  <g transform="translate(20,{top + plot_h/2:.2f}) rotate(-90)">
    <text text-anchor="middle" font-size="13" fill="#2f3a4a">{escape(y_label)}</text>
  </g>
  <line x1="{left + plot_w - 220}" y1="{top + 12}" x2="{left + plot_w - 190}" y2="{top + 12}" stroke="#1d4ed8" stroke-width="3"/>
  <text x="{left + plot_w - 180}" y="{top + 16}" font-size="12" fill="#1f2937">Actual</text>
  <line x1="{left + plot_w - 120}" y1="{top + 12}" x2="{left + plot_w - 90}" y2="{top + 12}" stroke="#dc2626" stroke-width="3"/>
  <text x="{left + plot_w - 80}" y="{top + 16}" font-size="12" fill="#1f2937">Predicted</text>
</svg>
"""
    out_path.write_text(svg, encoding="utf-8")


def main() -> None:
    args = parse_args()

    demand_paths = [Path(p) for p in args.demand_files]
    weather_path = Path(args.weather_file)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    daily_weather = load_daily_weather_avg_temp(weather_path)
    daily_demand = load_daily_demand(
        demand_paths,
        demand_col=args.demand_col,
        agg=args.demand_agg,
    )

    if args.feature == "lag1":
        # x = previous day's demand (one-day-ahead forecast)
        one_day = dt.timedelta(days=1)
        daily_weather = {d: daily_demand[d - one_day] for d in daily_demand if d - one_day in daily_demand}

    common_days = sorted(set(daily_weather) & set(daily_demand))
    if len(common_days) < 2:
        raise SystemExit(
            "Not enough overlapping days between filtered demand and weather data."
        )

    train_months = set(args.train_months)
    predict_months = set(args.predict_months)

    train_days = [d for d in common_days if d.month in train_months]
    predict_days = [d for d in common_days if d.month in predict_months]

    if len(train_days) < 2:
        raise SystemExit("Need at least 2 training days after month filtering.")
    if len(predict_days) == 0:
        raise SystemExit("No prediction days found after month filtering.")

    x_train = [daily_weather[d] for d in train_days]
    y_train = [daily_demand[d] for d in train_days]

    intercept, slope, train_r2 = fit_linear_regression(x_train, y_train)

    x_test = [daily_weather[d] for d in predict_days]
    y_test = [daily_demand[d] for d in predict_days]
    y_test_pred = [intercept + slope * x for x in x_test]
    test_r2 = regression_r2(x_test, y_test, intercept, slope)
    test_mae = mae(y_test, y_test_pred)
    test_rmse = rmse(y_test, y_test_pred)
    test_mape = mape(y_test, y_test_pred)

    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "date",
                "avg_dbt_dpt_c",
                "actual_demand_units",
                "predicted_demand_units",
                "residual_units",
            ]
        )

        for day, x, y in zip(predict_days, x_test, y_test):
            y_hat = intercept + slope * x
            writer.writerow([day.isoformat(), f"{x:.6f}", f"{y:.6f}", f"{y_hat:.6f}", f"{(y - y_hat):.6f}"])

    y_train_pred = [intercept + slope * x for x in x_train]
    train_plot = Path("output/train_jun_jul_actual_vs_pred.svg")
    test_plot = Path("output/test_aug_actual_vs_pred.svg")
    units = "MWh/day (sum of hourly MW)" if args.demand_agg == "sum" else "MW (mean hourly MW)"
    write_actual_vs_pred_svg(
        train_plot,
        train_days,
        y_train,
        y_train_pred,
        "June/July Train: Actual vs Predicted Demand",
        units,
    )
    write_actual_vs_pred_svg(
        test_plot,
        predict_days,
        y_test,
        y_test_pred,
        "August Test: Actual vs Predicted Demand",
        units,
    )

    print(f"Matched days (all): {len(common_days)}")
    print(f"Train days: {len(train_days)} months={sorted(train_months)}")
    print(f"Predict days: {len(predict_days)} months={sorted(predict_months)}")
    print(f"Regression (trained on train months): expected_demand = {intercept:.6f} + ({slope:.6f} * avg_dbt_dpt)")
    print(f"Train R^2: {train_r2:.6f}")
    print(f"Predict R^2: {test_r2:.6f}")
    print(f"Predict MAE: {test_mae:.6f}")
    print(f"Predict RMSE: {test_rmse:.6f}")
    print(f"Predict MAPE (%): {test_mape:.6f}")
    print(f"Demand units: {units}")
    print(f"Wrote: {output_path}")
    print(f"Wrote plot: {train_plot}")
    print(f"Wrote plot: {test_plot}")


if __name__ == "__main__":
    main()
