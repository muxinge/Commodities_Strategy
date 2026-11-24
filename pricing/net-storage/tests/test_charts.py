"""Tests for the scenario charts.

The desk's instruction was explicit: output the Monte Carlo for rolling
intrinsic, and mark the seasonal median on that chart as well. `base` is now
the seasonal median while the simulation behind these pictures is rolling
intrinsic, so the gap between what a price-responsive optimiser would do and
what operators historically do has to be visible in one picture rather than
inferred from two files.
"""
import numpy as np
import pandas as pd

import charts

MONTHS = pd.period_range("2026-12", "2027-05", freq="M")
SEASONAL = pd.Series([-0.76, -4.86, -4.05, 1.71, 2.67, 3.70], index=MONTHS)


def _inputs(paths=5):
    rng = np.random.default_rng(0)
    curve = pd.Series([3.4, 3.6, 3.2, 2.9, 2.8, 3.0], index=MONTHS)
    scenarios = pd.DataFrame(
        rng.normal(-2.0, 4.0, (paths, len(MONTHS))), columns=MONTHS
    )
    levels = pd.DataFrame(
        rng.normal(50.0, 2.0, (paths, len(MONTHS))), columns=MONTHS
    )
    simulated = rng.normal(3.0, 0.4, (paths, len(MONTHS) + 1, len(MONTHS)))
    return simulated, curve, levels, scenarios


def _seasonal_line(axis):
    lines = [
        line for line in axis.get_lines()
        if "seasonal" in str(line.get_label()).lower()
    ]
    assert len(lines) == 1, [str(line.get_label()) for line in axis.get_lines()]
    return lines[0]


def test_monte_carlo_marks_the_seasonal_median_on_the_decisions_panel(tmp_path):
    simulated, curve, levels, scenarios = _inputs()
    figure = charts.monte_carlo(
        simulated, curve, levels, scenarios, tmp_path / "mc.png", SEASONAL
    )
    assert (tmp_path / "mc.png").exists()
    line = _seasonal_line(figure.axes[-1])  # the S_net decisions panel
    assert np.allclose(line.get_ydata(), SEASONAL.to_numpy())
    assert np.allclose(line.get_xdata(), np.arange(len(MONTHS)))


def test_the_scenario_fan_marks_the_seasonal_median_beside_the_rolling_median(tmp_path):
    simulated, curve, levels, scenarios = _inputs()
    figure = charts.scenario_fan(scenarios, curve, tmp_path / "fan.png", SEASONAL)
    assert (tmp_path / "fan.png").exists()
    top = figure.axes[0]
    seasonal = _seasonal_line(top)
    assert np.allclose(seasonal.get_ydata(), SEASONAL.to_numpy())
    # the rolling median is still there, and the two are not the same series
    rolling = [
        line for line in top.get_lines()
        if "median" in str(line.get_label()).lower()
        and "seasonal" not in str(line.get_label()).lower()
    ]
    assert len(rolling) == 1
    assert not np.allclose(rolling[0].get_ydata(), SEASONAL.to_numpy())


def test_the_seasonal_series_is_aligned_by_delivery_month_not_by_position(tmp_path):
    """A seasonal series handed over in another order must still land on the
    right months -- silently plotting December's median above May would make
    the one picture that compares the two models a lie."""
    simulated, curve, levels, scenarios = _inputs()
    figure = charts.monte_carlo(
        simulated, curve, levels, scenarios, tmp_path / "mc.png",
        SEASONAL.iloc[::-1],
    )
    line = _seasonal_line(figure.axes[-1])
    assert np.allclose(line.get_ydata(), SEASONAL.to_numpy())
