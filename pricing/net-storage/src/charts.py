"""Charts for the net storage quantity forecast.

Colours are the validated categorical palette (slots in fixed order, never
cycled). Three light-mode slots sit below 3:1 contrast on the surface, so every
series carries a direct label and the underlying tables ship as CSV alongside.
"""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
MUTED = "#52514e"
GRID = "#e5e4e0"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _style(ax, title=None, ylabel=None):
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=9, length=0)
    ax.grid(True, color=GRID, linewidth=0.8, alpha=0.9)
    ax.set_axisbelow(True)
    if title:
        ax.set_title(title, color=INK, fontsize=11, loc="left", pad=10)
    if ylabel:
        ax.set_ylabel(ylabel, color=MUTED, fontsize=9)
    return ax


def _figure(rows=1, height=4.2, width=10.0):
    figure, axes = plt.subplots(
        rows, 1, figsize=(width, height * rows), facecolor=SURFACE, squeeze=False
    )
    return figure, [axis for row in axes for axis in row]


def inventory_history(facility_inventory, new_mexico, path):
    """Texas Permian facilities stacked, New Mexico on its own panel.

    Two panels rather than two y-axes: New Mexico is roughly four times the
    whole Texas Permian footprint, and a shared axis would flatten it.
    """
    figure, (top, bottom) = _figure(rows=2, height=3.4)
    x = facility_inventory.index.to_timestamp()
    stack = top.stackplot(
        x,
        *[facility_inventory[column].to_numpy() for column in facility_inventory],
        colors=SERIES[: facility_inventory.shape[1]],
        edgecolor=SURFACE,
        linewidth=1.6,
    )
    _style(top, "Texas Permian storage by facility", "Bcf working gas")
    for column, polygon in zip(facility_inventory, stack):
        polygon.set_label(column)
    top.set_ylim(top=float(facility_inventory.sum(axis=1).max()) * 1.30)
    top.legend(
        frameon=False, fontsize=8.5, labelcolor=MUTED, ncol=5,
        loc="upper left", handlelength=1.0, columnspacing=1.1,
    )
    total = facility_inventory.sum(axis=1)
    top.annotate(
        f"{total.iloc[-1]:.1f} Bcf",
        (x[-1], total.iloc[-1]), xytext=(6, 0), textcoords="offset points",
        color=INK, fontsize=9, va="center",
    )

    bottom.plot(
        new_mexico.index.to_timestamp(), new_mexico.to_numpy(),
        color=SERIES[5], linewidth=2.0,
    )
    _style(bottom, "New Mexico statewide storage (EIA)", "Bcf working gas")
    bottom.set_ylim(top=float(new_mexico.max()) * 1.18)
    bottom.annotate(
        f"latest {new_mexico.iloc[-1]:.1f} Bcf",
        (new_mexico.index[-1].to_timestamp(), new_mexico.iloc[-1]),
        xytext=(0, -16), textcoords="offset points",
        color=INK, fontsize=9, ha="right", va="top",
    )
    bottom.set_xlim(top.get_xlim())
    figure.tight_layout()
    figure.savefig(path, dpi=150, facecolor=SURFACE)
    plt.close(figure)


def seasonality(change, path):
    """What the seasonal benchmark exploits: change grouped by calendar month."""
    figure, (axis,) = _figure(height=4.0)
    groups = [change[change.index.month == month].to_numpy() for month in range(1, 13)]
    boxes = axis.boxplot(
        groups, widths=0.55, patch_artist=True, medianprops=dict(color=INK, linewidth=2),
        whiskerprops=dict(color=MUTED, linewidth=1), capprops=dict(color=MUTED, linewidth=1),
        flierprops=dict(markeredgecolor=MUTED, marker="o", markersize=3.5),
    )
    for box in boxes["boxes"]:
        box.set(facecolor=SERIES[0], alpha=0.30, edgecolor=SERIES[0], linewidth=1.4)
    axis.axhline(0, color=MUTED, linewidth=1)
    axis.set_xticklabels(MONTHS)
    _style(
        axis,
        "Monthly change in Permian storage by calendar month "
        f"({change.index.min()}–{change.index.max()})",
        "Bcf  (+ injection / − withdrawal)",
    )
    figure.tight_layout()
    figure.savefig(path, dpi=150, facecolor=SURFACE)
    plt.close(figure)


def error_by_horizon(scored, path, models=("zero", "persistence", "seasonal")):
    """Mean absolute error per forecast horizon, one bar group per horizon."""
    figure, (axis,) = _figure(height=4.2)
    horizons = sorted(scored.horizon.unique())
    width = 0.26
    offsets = np.arange(len(horizons))
    for index, model in enumerate(models):
        errors = [
            float((scored[scored.horizon == h][model] - scored[scored.horizon == h].actual)
                  .abs().mean())
            for h in horizons
        ]
        position = offsets + (index - 1) * width
        axis.bar(
            position, errors, width - 0.04, color=SERIES[index], label=model,
            edgecolor=SURFACE, linewidth=1.2,
        )
        for x, value in zip(position, errors):
            axis.annotate(
                f"{value:.2f}", (x, value), xytext=(0, 3), textcoords="offset points",
                ha="center", color=MUTED, fontsize=7.5,
            )
    axis.set_xticks(offsets)
    axis.set_xticklabels([f"{h} mo" for h in horizons])
    axis.set_ylim(top=axis.get_ylim()[1] * 1.22)  # headroom for the legend
    _style(
        axis,
        f"Forecast error by horizon — {len(scored)} origin-horizon pairs, "
        "point-in-time",
        "Mean absolute error, Bcf",
    )
    axis.legend(frameon=False, fontsize=9, labelcolor=MUTED, loc="upper left",
                handlelength=1.2)
    figure.tight_layout()
    figure.savefig(path, dpi=150, facecolor=SURFACE)
    plt.close(figure)


def trajectory(inventory, projections, path):
    """Realized inventory against the paths the benchmark projected.

    The trajectory check: per-month errors compound into level drift.
    """
    figure, (axis,) = _figure(height=4.2)
    axis.plot(
        inventory.index.to_timestamp(), inventory.to_numpy(),
        color=INK, linewidth=2.0, label="realized", zorder=3,
    )
    for index, projected in enumerate(projections):
        axis.plot(
            projected.index.to_timestamp(), projected.to_numpy(),
            color=SERIES[1], linewidth=1.8, alpha=0.85, marker="o", markersize=4,
            markeredgecolor=SURFACE, markeredgewidth=1.0,
            label="seasonal projection" if index == 0 else None, zorder=2,
        )
    _style(
        axis,
        "Realized storage against six-month seasonal projections from "
        f"{len(projections)} origins",
        "Bcf working gas",
    )
    axis.legend(frameon=False, fontsize=9, labelcolor=MUTED, loc="upper left",
                handlelength=1.4)
    figure.tight_layout()
    figure.savefig(path, dpi=150, facecolor=SURFACE)
    plt.close(figure)


def _aligned(series, months):
    """`series` on the chart's own delivery months, in their order.

    Reindexed rather than taken positionally: the seasonal median and the
    simulated scenarios are built by different code paths, and a chart whose
    whole point is to compare them must not line December up against May
    because one of them arrived sorted differently.
    """
    values = pd.Series(series).reindex(months)
    if values.isna().any():
        missing = [str(m) for m in months[values.isna()]]
        raise ValueError(
            f"seasonal median has no value for {missing}; it cannot be drawn "
            "against the scenarios on those months"
        )
    return values.to_numpy(dtype=float)


def scenario_fan(scenarios, curve, path, seasonal):
    """S_net distribution per delivery month, with the Waha curve beneath.

    `seasonal` is the seasonal median in Bcf per delivery month -- what the
    contract ships as `base`. It is drawn against the rolling-intrinsic
    distribution, which is everything else on the chart, because the two
    come from different models and the distance between them is the single
    most important thing to see here.
    """
    figure, (top, bottom) = _figure(rows=2, height=3.2)
    months = [str(m) for m in scenarios.columns]
    x = np.arange(len(months))
    seasonal_values = _aligned(seasonal, scenarios.columns)
    bands = [(0.05, 0.95, 0.18), (0.25, 0.75, 0.34)]
    for low, high, alpha in bands:
        top.fill_between(
            x, scenarios.quantile(low).to_numpy(), scenarios.quantile(high).to_numpy(),
            color=SERIES[0], alpha=alpha, linewidth=0,
            label=f"p{int(low*100):02d}–p{int(high*100):02d}",
        )
    top.plot(x, scenarios.median().to_numpy(), color=SERIES[0], linewidth=2.0,
             marker="o", markersize=5, markeredgecolor=SURFACE, markeredgewidth=1.0,
             label="rolling intrinsic median", zorder=3)
    top.plot(x, seasonal_values, color=SERIES[1], linewidth=2.4, linestyle="--",
             marker="s", markersize=5, markeredgecolor=SURFACE, markeredgewidth=1.0,
             label="seasonal median — ships as base", zorder=4)
    top.axhline(0, color=MUTED, linewidth=1)
    top.set_xticks(x)
    top.set_xticklabels(months)
    _style(top, "Net storage scenarios from rolling intrinsic, against the "
                "seasonal median that ships as `base`",
           "Bcf  (+ injection / − withdrawal)")
    top.legend(frameon=False, fontsize=8.5, labelcolor=MUTED, loc="lower right",
               handlelength=1.4, ncol=2)

    bottom.plot(x, np.asarray(curve, dtype=float), color=SERIES[1], linewidth=2.0,
                marker="o", markersize=5, markeredgecolor=SURFACE, markeredgewidth=1.0)
    for position, value in zip(x, np.asarray(curve, dtype=float)):
        bottom.annotate(f"{value:.2f}", (position, value), xytext=(0, 7),
                        textcoords="offset points", ha="center", color=MUTED, fontsize=8)
    bottom.set_xticks(x)
    bottom.set_xticklabels(months)
    bottom.set_ylim(top=float(np.max(curve)) * 1.25)
    _style(bottom, "Waha outright curve driving the schedule", "$/MMBtu")
    figure.tight_layout()
    figure.savefig(path, dpi=150, facecolor=SURFACE)
    plt.close(figure)
    return figure


def monte_carlo(simulated, curve, levels, scenarios, path, seasonal, show=160):
    """The simulation itself: curves drawn, inventory paths, decisions taken.

    Individual paths rather than a fan, because the interesting feature is
    that the price paths spread widely while the schedules cluster on a
    handful of constraint boundaries.

    The decisions panel carries the seasonal median -- the contract's `base`
    -- across the simulated decisions, which are the band and every other
    scenario. That is the price-responsive optimiser against what operators
    have historically done, in one picture, and the gap is the reason `base`
    is not the simulation's own median.
    """
    figure, (top, middle, bottom) = _figure(rows=3, height=3.0)
    months = [str(m) for m in scenarios.columns]
    x = np.arange(len(months))
    drawn = min(show, simulated.shape[0])
    seasonal_values = _aligned(seasonal, scenarios.columns)

    # `-2`, not `-1`: `rolling_intrinsic` reads `drawn[path, step, step:]`
    # for `step` in `0 .. months - 1`, so the last rebalance row on the
    # axis is simulated and never read by any solve. (Cosmetically the two
    # are near-identical -- every loading on that last row is zero, so it
    # equals its predecessor up to re-flooring -- but a chart of the
    # simulation the optimizer saw should plot a row the optimizer saw.)
    final = simulated[:drawn, -2, :]
    for row in final:
        top.plot(x, row, color=SERIES[0], linewidth=0.7, alpha=0.10, zorder=1)
    top.plot(x, np.asarray(curve, dtype=float), color=INK, linewidth=2.4,
             marker="o", markersize=5, markeredgecolor=SURFACE, markeredgewidth=1.0,
             label="observed curve", zorder=3)
    top.plot(x, final.mean(axis=0), color=SERIES[1], linewidth=2.0,
             label="simulated mean", zorder=2)
    top.set_xticks(x)
    top.set_xticklabels(months)
    _style(top, f"Simulated Waha curves at the last rebalance the optimizer "
                f"reads ({drawn} of {simulated.shape[0]} paths)", "$/MMBtu")
    top.legend(frameon=False, fontsize=8.5, labelcolor=MUTED, loc="upper right",
               handlelength=1.4)

    for row in levels.to_numpy()[:drawn]:
        middle.plot(x, row, color=SERIES[0], linewidth=0.8, alpha=0.20, zorder=1)
    middle.plot(x, levels.median().to_numpy(), color=INK, linewidth=2.4,
                marker="o", markersize=5, markeredgecolor=SURFACE,
                markeredgewidth=1.0, label="median path", zorder=3)
    middle.set_xticks(x)
    middle.set_xticklabels(months)
    _style(middle, "Inventory trajectory per path", "Bcf working gas")
    middle.legend(frameon=False, fontsize=8.5, labelcolor=MUTED, loc="lower left",
                  handlelength=1.4)

    rng = np.random.default_rng(0)
    for position, month in enumerate(scenarios.columns):
        values = scenarios[month].to_numpy()
        jitter = position + rng.uniform(-0.22, 0.22, len(values))
        bottom.scatter(jitter, values, s=9, color=SERIES[0], alpha=0.25,
                       edgecolors="none", zorder=2,
                       label="simulated decision" if position == 0 else None)
    bottom.plot(x, scenarios.median().to_numpy(), color=INK, linewidth=2.0,
                marker="o", markersize=5, markeredgecolor=SURFACE,
                markeredgewidth=1.0, label="rolling intrinsic median", zorder=3)
    bottom.plot(x, seasonal_values, color=SERIES[1], linewidth=2.4,
                linestyle="--", marker="s", markersize=5,
                markeredgecolor=SURFACE, markeredgewidth=1.0,
                label="seasonal median — ships as base", zorder=4)
    bottom.axhline(0, color=MUTED, linewidth=1)
    bottom.set_xticks(x)
    bottom.set_xticklabels(months)
    _style(bottom, "Decisions taken — clustered on rate limits, not spread "
                   "smoothly — against the seasonal median that ships as "
                   "`base`", "S_net, Bcf")
    # Headroom first, so the legend sits above the decisions rather than on
    # top of the cluster the panel exists to show.
    low, high = bottom.get_ylim()
    bottom.set_ylim(low, high + 0.28 * (high - low))
    bottom.legend(frameon=False, fontsize=8.5, labelcolor=MUTED,
                  loc="upper left", handlelength=1.4, ncol=2)
    figure.tight_layout()
    figure.savefig(path, dpi=150, facecolor=SURFACE)
    plt.close(figure)
    return figure
