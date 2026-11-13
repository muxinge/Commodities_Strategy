#!/usr/bin/env python3
import argparse
import csv
import math
from html import escape
from pathlib import Path


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Plot hourly allocated demand series to SVG.")
    p.add_argument("--input", default="output/august_hourly_allocated.csv")
    p.add_argument("--output", default="output/august_hourly_allocation_plot.svg")
    p.add_argument("--x-col", default="hour")
    p.add_argument(
        "--series",
        nargs="+",
        default=[
            "actual_demand_units_hourly_allocated_1_24",
            "predicted_demand_units_hourly_allocated_1_24",
            "actual_demand_units_hourly_minus_14000_minus_5000",
            "predicted_demand_units_hourly_minus_14000_minus_5000",
        ],
    )
    return p.parse_args()


def write_multi_line_svg(out: Path, xs: list[float], ys: list[list[float]], labels: list[str], title: str) -> None:
    colors = ["#1d4ed8", "#dc2626", "#059669", "#7c3aed", "#d97706", "#0ea5e9"]
    width, height = 1280, 680
    left, right, top, bottom = 90, 30, 70, 110
    plot_w = width - left - right
    plot_h = height - top - bottom

    y_min = min(min(v) for v in ys)
    y_max = max(max(v) for v in ys)
    if math.isclose(y_min, y_max):
        y_min -= 1
        y_max += 1
    pad = 0.05 * (y_max - y_min)
    y_min -= pad
    y_max += pad

    x_min, x_max = min(xs), max(xs)
    if math.isclose(x_min, x_max):
        x_min -= 1
        x_max += 1

    def x_px(x: float) -> float:
        return left + ((x - x_min) / (x_max - x_min)) * plot_w

    def y_px(y: float) -> float:
        return top + (1 - (y - y_min) / (y_max - y_min)) * plot_h

    y_ticks = 6
    y_grid = []
    y_labels = []
    for j in range(y_ticks + 1):
        v = y_min + (j / y_ticks) * (y_max - y_min)
        py = y_px(v)
        y_grid.append(f'<line x1="{left}" y1="{py:.2f}" x2="{left+plot_w}" y2="{py:.2f}" stroke="#d7dde5" stroke-width="1"/>')
        y_labels.append(f'<text x="{left-10}" y="{py+4:.2f}" text-anchor="end" font-size="12" fill="#2f3a4a">{v:,.0f}</text>')

    x_ticks = 12
    x_marks = []
    for j in range(x_ticks + 1):
        xv = x_min + (j / x_ticks) * (x_max - x_min)
        px = x_px(xv)
        x_marks.append(f'<line x1="{px:.2f}" y1="{top+plot_h}" x2="{px:.2f}" y2="{top+plot_h+6}" stroke="#4a5568" stroke-width="1"/>')
        x_marks.append(f'<text x="{px:.2f}" y="{top+plot_h+24}" text-anchor="middle" font-size="11" fill="#2f3a4a">{int(round(xv))}</text>')

    lines = []
    legend = []
    ly = top + 14
    lx = left + plot_w - 320
    for i, (vals, label) in enumerate(zip(ys, labels)):
        pts = " ".join(f"{x_px(x):.2f},{y_px(y):.2f}" for x, y in zip(xs, vals))
        c = colors[i % len(colors)]
        lines.append(f'<polyline fill="none" stroke="{c}" stroke-width="2" points="{pts}"/>')
        legend.append(f'<line x1="{lx}" y1="{ly}" x2="{lx+24}" y2="{ly}" stroke="{c}" stroke-width="3"/>')
        legend.append(f'<text x="{lx+30}" y="{ly+4}" font-size="12" fill="#1f2937">{escape(label)}</text>')
        ly += 18

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
<rect x="0" y="0" width="{width}" height="{height}" fill="#f8fafc"/>
<text x="{width/2:.0f}" y="34" text-anchor="middle" font-size="20" fill="#1f2937" font-family="Helvetica, Arial, sans-serif">{escape(title)}</text>
<line x1="{left}" y1="{top}" x2="{left}" y2="{top+plot_h}" stroke="#4a5568" stroke-width="1.5"/>
<line x1="{left}" y1="{top+plot_h}" x2="{left+plot_w}" y2="{top+plot_h}" stroke="#4a5568" stroke-width="1.5"/>
{''.join(y_grid)}
{''.join(y_labels)}
{''.join(x_marks)}
{''.join(lines)}
{''.join(legend)}
<text x="{left+plot_w/2:.2f}" y="{height-18}" text-anchor="middle" font-size="13" fill="#2f3a4a">Hour Index Across August (1..720)</text>
<g transform="translate(20,{top+plot_h/2:.2f}) rotate(-90)"><text text-anchor="middle" font-size="13" fill="#2f3a4a">Demand Units</text></g>
</svg>'''
    out.write_text(svg, encoding="utf-8")


def main() -> None:
    args = parse_args()
    in_path = Path(args.input)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    xs = []
    series_vals = [[] for _ in args.series]

    with in_path.open("r", encoding="utf-8", newline="") as f:
        r = csv.DictReader(f)
        for idx, row in enumerate(r, start=1):
            xs.append(float(idx))
            for i, col in enumerate(args.series):
                series_vals[i].append(float(row[col]))

    write_multi_line_svg(out_path, xs, series_vals, args.series, "August Hourly Allocation: Actual vs Predicted")
    print(f"Input: {in_path}")
    print(f"Rows plotted: {len(xs)}")
    print(f"Output: {out_path}")


if __name__ == "__main__":
    main()
