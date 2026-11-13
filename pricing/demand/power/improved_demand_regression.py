#!/usr/bin/env python3
"""Walk-forward comparison of Far West daily-load models (standard library only).

For every test day, each model is refit on all earlier days and predicts that day, so
no future data leaks in. Daily load = mean of hourly MW (avoids the 23/25-hour DST days).
"""
import argparse
import csv
import datetime as dt
import math
from collections import defaultdict
from pathlib import Path

BASE_TEMP_C = 18.3  # 65F, the usual heating/cooling balance point


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--load", default="data/ercot_permian_load_2025.csv")
    p.add_argument("--weather", default="data/midland_weather_2025.csv")
    p.add_argument("--demand-col", default="far_west_mw")
    p.add_argument("--test-start", default="2025-07-01", help="First day predicted; earlier days are training only.")
    p.add_argument("--output", default="output/demand_model_comparison.csv")
    return p.parse_args()


def load_daily_mean(path: Path, col: str) -> dict[dt.date, float]:
    vals = defaultdict(list)
    with path.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            vals[dt.date.fromisoformat(r["date"])].append(float(r[col]))
    return {d: sum(v) / len(v) for d, v in vals.items()}


def load_daily_temp(path: Path) -> dict[dt.date, float]:
    vals = defaultdict(list)
    with path.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            try:
                vals[dt.date.fromisoformat(r["time_local"][:10])].append(float(r["dbt_c"]))
            except ValueError:
                continue
    return {d: sum(v) / len(v) for d, v in vals.items()}


def solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[piv] = m[piv], m[c]
        if abs(m[c][c]) < 1e-12:
            m[c][c] = 1e-12
        for r in range(c + 1, n):
            f = m[r][c] / m[c][c]
            for k in range(c, n + 1):
                m[r][k] -= f * m[c][k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][k] * x[k] for k in range(r + 1, n))) / m[r][r]
    return x


def fit_ols(rows: list[list[float]], ys: list[float], ridge: float = 1e-6) -> list[float]:
    """Least squares with an intercept. Features are standardized for a stable solve."""
    k = len(rows[0])
    means = [sum(r[j] for r in rows) / len(rows) for j in range(k)]
    sds = [math.sqrt(sum((r[j] - means[j]) ** 2 for r in rows) / len(rows)) or 1.0 for j in range(k)]
    z = [[1.0] + [(r[j] - means[j]) / sds[j] for j in range(k)] for r in rows]
    xtx = [[sum(row[i] * row[j] for row in z) + (ridge if i == j and i > 0 else 0.0) for j in range(k + 1)] for i in range(k + 1)]
    xty = [sum(row[i] * y for row, y in zip(z, ys)) for i in range(k + 1)]
    beta = solve(xtx, xty)
    # unstandardize back to raw feature units
    coefs = [beta[0] - sum(beta[j + 1] * means[j] / sds[j] for j in range(k))] + [beta[j + 1] / sds[j] for j in range(k)]
    return coefs


def predict(coefs: list[float], feats: list[float]) -> float:
    return coefs[0] + sum(c * f for c, f in zip(coefs[1:], feats))


def main() -> None:
    args = parse_args()
    load = load_daily_mean(Path(args.load), args.demand_col)
    temp = load_daily_temp(Path(args.weather))
    one = dt.timedelta(days=1)

    def feats(d: dt.date, names: list[str]) -> list[float] | None:
        out = []
        for n in names:
            if n == "lag1":
                v = load.get(d - one)
            elif n == "lag7":
                v = load.get(d - 7 * one)
            elif n == "mean7":
                w = [load.get(d - i * one) for i in range(1, 8)]
                v = None if any(x is None for x in w) else sum(w) / 7
            elif n == "weekend":
                v = 1.0 if d.weekday() >= 5 else 0.0
            elif n == "cdd":
                t = temp.get(d)
                v = None if t is None else max(0.0, t - BASE_TEMP_C)
            elif n == "hdd":
                t = temp.get(d)
                v = None if t is None else max(0.0, BASE_TEMP_C - t)
            elif n == "trend":
                v = float((d - dt.date(2025, 1, 1)).days)
            else:
                raise ValueError(n)
            if v is None:
                return None
            out.append(v)
        return out

    models = {
        "naive (yesterday)": None,
        "lag1 (previous best)": ["lag1"],
        "lag1 + weekend": ["lag1", "weekend"],
        "lag1 + mean7": ["lag1", "mean7"],
        "lag1 + lag7 + mean7": ["lag1", "lag7", "mean7"],
        "lag1 + mean7 + cdd + hdd": ["lag1", "mean7", "cdd", "hdd"],
        "lag1 + mean7 + weekend + cdd + hdd": ["lag1", "mean7", "weekend", "cdd", "hdd"],
        "lag1 + mean7 + weekend + cdd + hdd + trend": ["lag1", "mean7", "weekend", "cdd", "hdd", "trend"],
    }

    days = sorted(load)
    test_start = dt.date.fromisoformat(args.test_start)
    test_days = [d for d in days if d >= test_start and (d - one) in load]

    results = {}
    preds_by_model = {}
    for name, names in models.items():
        actual, pred, used = [], [], []
        for d in test_days:
            if names is None:
                actual.append(load[d])
                pred.append(load[d - one])
                used.append(d)
                continue
            train = [t for t in days if t < d]
            rows, ys = [], []
            for t in train:
                f = feats(t, names)
                if f is not None:
                    rows.append(f)
                    ys.append(load[t])
            f_now = feats(d, names)
            if len(rows) < 30 or f_now is None:
                continue
            coefs = fit_ols(rows, ys)
            actual.append(load[d])
            pred.append(predict(coefs, f_now))
            used.append(d)
        err = [a - p for a, p in zip(actual, pred)]
        ymean = sum(actual) / len(actual)
        results[name] = {
            "n": len(actual),
            "mae": sum(abs(e) for e in err) / len(err),
            "rmse": math.sqrt(sum(e * e for e in err) / len(err)),
            "mape": 100 * sum(abs(e) / a for e, a in zip(err, actual)) / len(err),
            "r2": 1 - sum(e * e for e in err) / sum((a - ymean) ** 2 for a in actual),
        }
        preds_by_model[name] = dict(zip(used, pred))

    print(f"Walk-forward test: {test_days[0]} to {test_days[-1]} ({len(test_days)} days); mean MW per day")
    print(f"{'model':46} {'MAE':>7} {'RMSE':>7} {'MAPE%':>6} {'R2':>7}")
    for name, m in results.items():
        print(f"{name:46} {m['mae']:7.0f} {m['rmse']:7.0f} {m['mape']:6.2f} {m['r2']:7.3f}")

    best = min((n for n in results if models[n] is not None), key=lambda n: results[n]["rmse"])
    print(f"\nBest by RMSE: {best}")
    names = models[best]
    final = fit_ols([f for t in days if (f := feats(t, names)) is not None],
                    [load[t] for t in days if feats(t, names) is not None])
    print("Final coefficients (fit on all days): intercept " + f"{final[0]:.1f}, " +
          ", ".join(f"{n}={c:.4f}" for n, c in zip(names, final[1:])))

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "actual_mw", "naive_pred_mw", "best_model_pred_mw"])
        for d in test_days:
            if d in preds_by_model[best]:
                w.writerow([d.isoformat(), f"{load[d]:.1f}", f"{load[d - one]:.1f}", f"{preds_by_model[best][d]:.1f}"])
    print(f"Wrote: {out}")


if __name__ == "__main__":
    main()
