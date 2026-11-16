"""Tests for the rolling-intrinsic loop."""
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from curve import load_curve, waha_curve
from rolling import (
    fixed_salvage,
    path_values,
    rebalance_increments,
    rolling_intrinsic,
    scenario_table,
    schedule_value,
)
from simulate import Factors, fit_factors
from solve import Asset, solve_schedule

DATA = Path(__file__).parent.parent / "data"


@pytest.fixture(scope="module")
def setup():
    """The live Waha strip. Gated here rather than on the module so the
    synthetic tests below still run when the Bloomberg exports are absent."""
    if not DATA.exists():
        pytest.skip("Bloomberg exports absent")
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


# --- Valuing a schedule -----------------------------------------------------
#
# `solve_schedule` returns the primal schedule and no value, by a standing
# project decision: the deliverable is how much gas moves. Measuring the
# webinar's claim about rolling intrinsic needs a value, so one is built here
# from the same objective `model/storage.mod` maximizes.

HAND_MONTHS = pd.period_range("2026-01", periods=2, freq="M")

#: A schedule written out by hand -- never solved for -- so the expected
#: cashflow below can be derived without the optimizer.
HAND_SCHEDULE = pd.DataFrame(
    dict(inject=[3.0, 0.0], withdraw=[0.0, 1.0], inventory=[3.0, 2.0]),
    index=HAND_MONTHS,
)
HAND_PRICES = pd.Series([4.0, 5.0], index=HAND_MONTHS)
HAND_ASSET = Asset(
    inv_start=0.0, inv_min=0.0, inv_max=10.0, inv_target=0.0,
    peak_inject_bcf_d=1.0, peak_withdraw_bcf_d=1.0,
    salvage=2.0,
)


def test_schedule_value_matches_a_hand_derived_cashflow():
    """Injecting pays the ask plus the injection cost, withdrawing receives
    the bid less the withdrawal cost, and gas left at the end is credited at
    salvage without a discount factor. A dropped cost, a flipped spread sign
    or a discounted salvage credit each move this number."""
    expected = 1.036e6 * (            # the repo's heat content, MMBtu per Bcf
        -(4.00 + 0.01 + 0.02) * 3.0   # inject 3 Bcf at ask + cost_inject
        + (5.00 - 0.01 - 0.02) * 1.0  # withdraw 1 Bcf at bid - cost_withdraw
        + 2.00 * 2.0                  # 2 Bcf left at the end, salvage $2.00
    )
    assert schedule_value(HAND_SCHEDULE, HAND_PRICES, HAND_ASSET) == pytest.approx(
        expected, rel=1e-12
    )


#: A synthetic six-month strip with a winter premium, so the LP has a spread
#: worth cycling on. Six months because the live calibration covers six
#: promptness levels and `simulate_paths` refuses a width mismatch.
SYNTH_MONTHS = pd.period_range("2026-01", periods=6, freq="M")
SYNTH_CURVE = pd.Series([2.50, 2.80, 3.60, 3.90, 3.20, 2.70], index=SYNTH_MONTHS)
SYNTH_ASSET = Asset(
    inv_start=30.0, inv_min=10.0, inv_max=60.0, inv_target=15.0,
    peak_inject_bcf_d=0.50, peak_withdraw_bcf_d=0.80,
)


@pytest.mark.parametrize(
    "asset",
    [
        SYNTH_ASSET,
        replace(SYNTH_ASSET, annual_discount=0.10),
        replace(SYNTH_ASSET, salvage=0.0),
        replace(SYNTH_ASSET, salvage=4.0),
        # `param salvage >= 0` in the model, so solve_schedule floors a
        # negative credit at zero; the Python side has to floor it too.
        replace(SYNTH_ASSET, salvage=-1.0),
        replace(SYNTH_ASSET, eta_inject=0.98, eta_withdraw=0.97),
    ],
    ids=["default", "discounted", "no-salvage", "rich-salvage", "negative-salvage", "lossy"],
)
def test_schedule_value_reproduces_the_objective_ampl_reports(asset):
    """AMPL evaluates `maximize value` straight from model/storage.mod;
    schedule_value rebuilds the same number in Python from the primal
    schedule. A wrong discount base, a halved spread, a missing cost term or
    a discounted salvage credit makes the two disagree on a solved schedule."""
    schedule = solve_schedule(SYNTH_CURVE, asset)
    assert schedule_value(schedule, SYNTH_CURVE, asset) == pytest.approx(
        schedule.attrs["objective"], rel=1e-9
    )


def _factors(components):
    """`Factors` written out by hand instead of fitted, so a test controls
    exactly how much the curve moves and in what shape."""
    components = np.asarray(components, dtype=float)
    return Factors(
        components=components,
        volatility=np.abs(components).sum(axis=0),
        explained=1.0,
        observations=500,
        months=pd.RangeIndex(1, components.shape[1] + 1, name="promptness"),
    )


#: Two factors in $/MMBtu per trading day over six promptness levels: a level
#: factor decaying with distance to delivery (the Samuelson effect the
#: webinar's term structure shows) and a slope factor that pivots the strip,
#: so a rebalance has shape changes to chase and not only parallel shifts.
MOVING_FACTORS = _factors(
    [
        [0.30, 0.24, 0.19, 0.15, 0.12, 0.10],
        [0.20, 0.05, -0.05, -0.10, -0.12, -0.12],
    ]
)
#: No volatility at all: every path is the observed curve at every rebalance.
STILL_FACTORS = _factors(np.zeros((1, len(SYNTH_MONTHS))))

#: How far below zero a rebalance increment may sit and still be round-off,
#: in dollars. HiGHS is asked for an optimum rather than a bound and these
#: relaxations come out integral, so the binding error is float64 summation
#: over an objective of order 1e8: about 1e-8 dollars, one unit in the last
#: place. A hundredth of a cent leaves four orders of magnitude of headroom
#: over that and is still far below any give-back worth the name -- a real
#: one would be thousands of dollars, since it means a month's gas sold at
#: the wrong end of a spread.
SOLVER_TOLERANCE = 1e-4


def test_a_motionless_curve_earns_exactly_the_intrinsic():
    """With no curve movement every rebalance re-prices the same strip one
    month shorter, so the committed decisions have to chain back into the
    single up-front solve and realise the intrinsic exactly.

    Equality is what pins the salvage guard. Recomputing salvage from the
    shrinking strip gives each subproblem a different terminal credit, the
    chain comes apart, and the realised value drifts off the intrinsic.
    """
    asset = fixed_salvage(SYNTH_CURVE, SYNTH_ASSET)
    intrinsic = schedule_value(solve_schedule(SYNTH_CURVE, asset), SYNTH_CURVE, asset)
    scenarios, levels = rolling_intrinsic(
        SYNTH_CURVE, asset, STILL_FACTORS, None, paths=2, seed=1
    )
    realised = path_values(scenarios, levels, SYNTH_CURVE, asset)
    assert realised.min() == pytest.approx(intrinsic, rel=1e-9)
    assert realised.max() == pytest.approx(intrinsic, rel=1e-9)


def test_every_rebalance_increment_is_non_negative():
    """The sharp form of the webinar's claim, and the reason its aggregate
    form holds.

    At a rebalance the plan already held stays feasible for the remaining
    subproblem -- same opening inventory, same remaining months, same
    terminal floor, same ratchet envelope -- so re-optimising at the new
    prices cannot value the remaining plan below what the carried plan is
    worth at those same prices. A negative increment means the subproblem the
    loop re-solves is not the tail of the one it solved a month earlier:
    salvage recomputed on a shrinking strip, a terminal condition pinned to
    the wrong horizon, or ratchets read against the wrong inventory.
    """
    increments = rebalance_increments(
        SYNTH_CURVE, SYNTH_ASSET, MOVING_FACTORS, None, paths=6, seed=11
    )
    # Five rebalances after the opening solve, on each of six paths.
    assert increments.shape == (6, len(SYNTH_MONTHS) - 1)
    worst = float(increments.to_numpy().min())
    assert worst >= -SOLVER_TOLERANCE, f"a rebalance gave back ${-worst:,.2f}"


def test_a_motionless_curve_captures_no_increment():
    """The other side of the same invariant: with the curve standing still a
    rebalance has nothing to capture, so every increment is zero rather than
    merely non-negative. A loop that re-solved a subtly different problem
    each month would show spurious gains here."""
    increments = rebalance_increments(
        SYNTH_CURVE, SYNTH_ASSET, STILL_FACTORS, None, paths=2, seed=1
    )
    assert float(np.abs(increments.to_numpy()).max()) <= SOLVER_TOLERANCE
