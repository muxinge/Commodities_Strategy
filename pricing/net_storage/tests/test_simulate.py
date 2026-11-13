"""Tests for forward-curve simulation."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from curve import load_curve, waha_curve
from simulate import fit_factors, simulate_paths

DATA = Path(__file__).parent.parent.parent / "data"
pytestmark = pytest.mark.skipif(not DATA.exists(), reason="Bloomberg exports absent")


@pytest.fixture(scope="module")
def tidy():
    return load_curve(DATA)


@pytest.fixture(scope="module")
def factors(tidy):
    return fit_factors(tidy, n_factors=3)


def test_factors_are_fitted_only_on_the_joint_window(factors, tidy):
    """All six basis contracts quote together on far fewer days than Henry
    Hub does; the covariance can only use the overlap."""
    assert factors.observations < 160
    assert factors.observations > 100


def test_three_factors_explain_most_of_the_curve_variance(factors):
    assert 0.80 < factors.explained < 1.0
    assert factors.components.shape[0] == 3


def test_stale_prints_are_excluded_from_the_covariance(tidy, factors):
    """Including repeated prints as zero moves biases volatility downward."""
    naive = fit_factors(tidy, n_factors=3, drop_stale=False)
    assert factors.volatility.mean() > naive.volatility.mean()


def test_simulated_paths_start_at_the_observed_curve(tidy, factors):
    curve = waha_curve(tidy, tidy.as_of.max())
    paths = simulate_paths(curve.waha, factors, months=6, paths=50, seed=1)
    assert paths.shape == (50, 7, 6)  # paths x rebalances x delivery months
    assert np.allclose(paths[:, 0, :], curve.waha.to_numpy())


def test_simulated_spread_widens_with_horizon(tidy, factors):
    curve = waha_curve(tidy, tidy.as_of.max())
    paths = simulate_paths(curve.waha, factors, months=6, paths=400, seed=2)
    early = paths[:, 1, :].std(axis=0).mean()
    late = paths[:, -1, :].std(axis=0).mean()
    assert late > early


def test_simulated_curves_stay_centred_on_the_observed_curve(tidy, factors):
    """A forward curve is a martingale: today's forward is the expectation of
    tomorrow's. Flooring prices at zero breaks that, pushing the mean up most
    on the cheapest months, so the floor's drift is removed."""
    curve = waha_curve(tidy, tidy.as_of.max())
    paths = simulate_paths(curve.waha, factors, months=6, paths=800, seed=11)
    observed = curve.waha.to_numpy()
    for step in range(1, paths.shape[1]):
        drift = paths[:, step, :].mean(axis=0) - observed
        assert np.abs(drift).max() < 0.05, (step, drift)
