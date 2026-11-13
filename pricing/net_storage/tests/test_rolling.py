"""Tests for the rolling-intrinsic loop."""
from pathlib import Path

import pandas as pd
import pytest

from curve import load_curve, waha_curve
from rolling import rolling_intrinsic, scenario_table
from simulate import fit_factors
from solve import Asset

DATA = Path(__file__).parent.parent.parent / "data"
pytestmark = pytest.mark.skipif(not DATA.exists(), reason="Bloomberg exports absent")


@pytest.fixture(scope="module")
def setup():
    tidy = load_curve(DATA)
    curve = waha_curve(tidy, tidy.as_of.max()).waha
    factors = fit_factors(tidy, n_factors=3)
    asset = Asset(
        inv_start=55.4, inv_min=25.5, inv_max=66.7, inv_target=46.0,
        peak_inject_bcf_d=0.230, peak_withdraw_bcf_d=0.380,
    )
    return curve, factors, asset


def test_each_path_produces_one_decision_per_month(setup):
    curve, factors, asset = setup
    scenarios, levels = rolling_intrinsic(curve, asset, factors, None, paths=6, seed=3)
    assert scenarios.shape == (6, len(curve))
    assert levels.shape == (6, len(curve))


def test_every_path_respects_the_inventory_bounds(setup):
    curve, factors, asset = setup
    _, levels = rolling_intrinsic(curve, asset, factors, None, paths=6, seed=4)
    assert (levels >= asset.inv_min - 1e-6).all().all()
    assert (levels <= asset.inv_max + 1e-6).all().all()


def test_scenarios_disagree_with_each_other(setup):
    """If every path gave the same schedule the simulation would be pointless."""
    curve, factors, asset = setup
    scenarios, _ = rolling_intrinsic(curve, asset, factors, None, paths=8, seed=5)
    assert scenarios.std().sum() > 0


def test_scenario_table_reports_a_spread(setup):
    curve, factors, asset = setup
    scenarios, _ = rolling_intrinsic(curve, asset, factors, None, paths=8, seed=6)
    table = scenario_table(scenarios)
    assert list(table.columns)[:3] == ["mean", "worst", "best"]
    assert (table.worst <= table["mean"]).all()
    assert (table["mean"] <= table.best).all()


def test_salvage_is_fixed_across_rebalances(setup):
    """Recomputing salvage from the shrinking strip would make the final
    month's decision arbitrary, since its salvage would equal its own price."""
    curve, factors, asset = setup
    seen = []

    def spy(remaining, used_asset, ratchets=None, relax=False):
        seen.append(used_asset.salvage)
        import solve as solve_module

        return solve_module.solve_schedule(remaining, used_asset, ratchets, relax)

    import rolling

    original = rolling.solve_schedule
    rolling.solve_schedule = spy
    try:
        rolling_intrinsic(curve, asset, factors, None, paths=3, seed=9)
    finally:
        rolling.solve_schedule = original
    assert len(set(seen)) == 1
    assert seen[0] is not None
