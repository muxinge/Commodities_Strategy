"""Build the PNG charts embedded in RESULTS.md from saved forecast/backtest outputs."""
import json
import shutil
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "examples" / "live_api_2026-10-31"
OUT.mkdir(parents=True, exist_ok=True)
GAS, WIND, SOLAR, OTHER, LOAD = "#d9822b", "#2a9d8f", "#e9c46a", "#8d99ae", "#1d3557"
plt.rcParams.update({"font.size": 11, "axes.spines.top": False, "axes.spines.right": False})

run = sorted((ROOT / "results_forecast").glob("*"))[-1]
fc = pd.read_csv(run / "hourly_forecast.csv")
fc["hour"] = pd.to_datetime(fc.timestamp_local.str[:19]).dt.hour
shutil.copy(run / "hourly_forecast.csv", OUT / "hourly_forecast.csv")
shutil.copy(run / "forecast_summary.json", OUT / "forecast_summary.json")
shutil.copy(ROOT / "results_demand" / "backtest_metrics.json", OUT / "demand_backtest_metrics.json")
(OUT / "demand_backtest_hourly.csv").write_bytes((ROOT / "results_demand" / "backtest_hourly.csv").read_bytes())

# 1. Where does the gas burn come from? Stacked supply vs load.
fig, ax = plt.subplots(figsize=(11, 5.2))
other = fc.other_net_supply_mw + fc.net_imports_assumed_mw
ax.stackplot(fc.hour, other / 1000, fc.wind_used_mw / 1000, fc.solar_used_mw / 1000, fc.dispatched_gas_mw / 1000,
             labels=["Nuclear, coal, hydro, other", "Wind", "Solar", "Gas (modeled)"], colors=[OTHER, WIND, SOLAR, GAS])
ax.plot(fc.hour, fc.load_mw / 1000, color=LOAD, lw=2.5, label="Demand (our model)")
ax.plot(fc.hour, fc.ercot_published_load_mw / 1000, color=LOAD, lw=2, ls="--", label="Demand (ERCOT published)")
ax.set_xlim(0, 23); ax.set_xticks(range(0, 24, 3)); ax.set_xlabel("Hour of day (Chicago, start of hour)")
ax.set_ylabel("Gigawatts"); ax.set_title("Oct 31, 2026: what supplies ERCOT demand, hour by hour")
ax.legend(loc="upper center", ncol=3, frameon=False, bbox_to_anchor=(0.5, -0.15))
fig.tight_layout(); fig.savefig(OUT / "supply_stack.png", dpi=150); plt.close(fig)

# 2. Accuracy: our model vs ERCOT vs naive baselines.
m = json.loads((ROOT / "results_demand" / "backtest_metrics.json").read_text())
rows = [("ERCOT published\nday-ahead", m["same_hours_ercot_published_dayahead"]["mape_pct"], LOAD),
        ("Our weather\nmodel", m["same_hours_our_model"]["mape_pct"], GAS),
        ("Same hour\n2 days ago", m["baseline_same_hour_2_days_ago"]["mape_pct"], OTHER),
        ("Same hour\nlast week", m["baseline_same_hour_last_week"]["mape_pct"], OTHER)]
fig, ax = plt.subplots(figsize=(8, 4.6))
bars = ax.bar([r[0] for r in rows], [r[1] for r in rows], color=[r[2] for r in rows])
for b, r in zip(bars, rows):
    ax.text(b.get_x() + b.get_width() / 2, r[1] + .1, f"{r[1]:.1f}%", ha="center", fontweight="bold")
ax.set_ylabel("Average hourly error (lower is better)"); ax.set_title("Demand forecast accuracy")
ax.set_ylim(0, max(r[1] for r in rows) * 1.15)
fig.text(0.01, 0.01, "ERCOT/our model compared on the same 2,827 hours (last ~120 days); baselines on all ~11.5k test hours.",
         fontsize=8, color="#555")
fig.tight_layout(rect=(0, .03, 1, 1)); fig.savefig(OUT / "accuracy.png", dpi=150); plt.close(fig)

# 3. Last 7 days: actual vs model vs ERCOT.
bt = pd.read_csv(ROOT / "results_demand" / "backtest_hourly.csv", index_col=0, parse_dates=True)
ercot = pd.read_csv(ROOT / "data" / "demand" / "ercot_dayahead.csv", index_col=0, parse_dates=True)
week = bt.iloc[-168:]
fig, ax = plt.subplots(figsize=(11, 4.8))
ax.plot(week.index.tz_convert("America/Chicago"), week.actual_mw / 1000, color="black", lw=2, label="Actual load")
ax.plot(week.index.tz_convert("America/Chicago"), week.model_mw / 1000, color=GAS, lw=1.8, label="Our model")
e = ercot.reindex(week.index)
ax.plot(week.index.tz_convert("America/Chicago"), e.ercot_dayahead_mw / 1000, color=LOAD, lw=1.5, ls="--", label="ERCOT day-ahead")
ax.set_ylabel("Gigawatts"); ax.set_title("Last 7 days of the backtest: forecasts vs actual load")
ax.legend(frameon=False, ncol=3, loc="lower center", bbox_to_anchor=(0.5, 1.0)); ax.set_title("")
fig.suptitle("Last 7 days of the backtest: forecasts vs actual load", y=1.0)
fig.autofmt_xdate(); fig.tight_layout(); fig.savefig(OUT / "last_week.png", dpi=150); plt.close(fig)
print(OUT, run.name)
