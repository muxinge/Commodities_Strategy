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

#: How far below zero a rebalance increment may sit and still be noise, in
#: dollars.
#:
#: What sets this bound is the solver's optimality gap, not float64 summation.
#: Branch and bound returns an optimum only to within whatever gap it is
#: given, and an increment is the difference of two such answers, so a gap of
#: `g` permits a legitimately negative increment of about `g x |objective|` --
#: at HiGHS's default `mip_rel_gap` of 1e-4 that is some $11,000 on this book,
#: eight orders of magnitude outside this constant. `solve.py` therefore pins
#: both gaps to zero, which `test_each_subproblem_is_solved_to_optimality`
#: holds in place; round-off is then all that is left, and it is measured at
#: around 1e-7 dollars on an objective of order 1e8.
#:
#: A hundredth of a cent sits well above that round-off and some seven orders
#: of magnitude below any give-back worth the name -- a real one would be
#: thousands of dollars, since it means a month's gas committed at the wrong
#: end of a spread.
SOLVER_TOLERANCE = 1e-4


def test_a_motionless_curve_earns_exactly_the_intrinsic():
    """With no curve movement every rebalance re-prices the same strip one
    month shorter, so the committed decisions have to chain back into the
    single up-front solve and realise the intrinsic exactly.

    Equality, not merely closeness, is the point: it says the chain of
    subproblems composes. Committing the second schedule row instead of the
    front month breaks it.

    This test does *not* guard the salvage pinning, though an earlier version
    of this docstring claimed it did. It calls `fixed_salvage` itself below,
    so deleting the pinning inside the loop changes nothing here. That guard
    is `test_a_motionless_curve_captures_no_increment`.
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
    worth at those same prices.

    What a negative increment here indicates is narrower than it looks, and
    worth stating so nobody reads more assurance into this test than it
    gives. `rebalance_increments` values the new plan and the carried plan at
    the *same* prices and the *same* asset, so a defect that moves the solve
    and the valuation together cancels out and stays invisible: deleting the
    salvage pinning or putting the terminal floor on a rolling window both
    leave this test green. Non-negativity then follows from LP optimality
    alone. The structural guard for those two is
    `test_a_motionless_curve_captures_no_increment`.

    What this test does cover is the chain between consecutive subproblems:
    that the carried plan is sliced to the months the new one actually spans,
    and that the inventory rolled forward is the one the committed decision
    left behind. Rolling the wrong schedule row forward drives it red by
    $164M. It also covers the premise underneath all of it, that each
    subproblem is solved to optimality rather than to a gap.

    Assumes `annual_discount == 0`. The model discounts from the front of
    whatever strip it is handed, so a non-zero rate re-bases the discount
    factors at every rebalance; the carried plan is still feasible and the
    invariant still holds, but the two sides have to be put on a common base
    before they can be subtracted, which this does not do.
    """
    increments = rebalance_increments(
        SYNTH_CURVE, SYNTH_ASSET, MOVING_FACTORS, None, paths=6, seed=11
    )
    # Five rebalances after the opening solve, on each of six paths.
    assert increments.shape == (6, len(SYNTH_MONTHS) - 1)
    worst = float(increments.to_numpy().min())
    assert worst >= -SOLVER_TOLERANCE, f"a rebalance gave back ${-worst:,.2f}"


def test_a_motionless_curve_captures_no_increment():
    """The structural gate. With the curve standing still a rebalance has
    nothing to capture, so every increment is *exactly* zero rather than
    merely non-negative, and any drift in what the loop re-solves from one
    month to the next shows up as a gain conjured out of a motionless curve.

    This is the sole guard for two of the properties `rolling.py` claims in
    its comments, because both survive the non-negativity gate above:

    * salvage pinned once from the full strip -- recomputing it per rebalance
      conjures $2,408,700 here;
    * the terminal floor and salvage credit staying on the original final
      month -- truncating to a rolling three-month window conjures
      $19,500,628.

    Note the companion test, `test_a_motionless_curve_earns_exactly_the
    _intrinsic`, does *not* catch the salvage mutation: it pins salvage
    itself before calling in, so the mutation is inert there. If this test is
    ever weakened, those two guards go untested.
    """
    increments = rebalance_increments(
        SYNTH_CURVE, SYNTH_ASSET, STILL_FACTORS, None, paths=2, seed=1
    )
    assert float(np.abs(increments.to_numpy()).max()) <= SOLVER_TOLERANCE


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        # Efficiencies low enough that the binary injection flags bind, which
        # is where a branch-and-bound gap can leave value on the table.
        dict(eta_inject=0.90, eta_withdraw=0.85),
        dict(annual_discount=0.10),
    ],
    ids=["default", "lossy", "discounted"],
)
def test_each_subproblem_is_solved_to_optimality(overrides):
    """The increments above are non-negative only because every subproblem is
    solved to *optimality* -- the carried plan is feasible, so an optimum
    cannot fall below it, but a merely good-enough answer can.

    Relaxing the integrality gives an upper bound on a maximization, and on
    this model the relaxation comes out integral, so the bound is the optimum
    and reaching it certifies optimality. Left at HiGHS's default
    `mip_rel_gap` of 1e-4 the lossy case stops about 6e-5 relative under its
    own bound -- thousands of dollars on this book, eight orders of magnitude
    outside `SOLVER_TOLERANCE`, which would make the gate above a coin flip
    on the asset it was handed.
    """
    configured = replace(SYNTH_ASSET, **overrides)
    milp = solve_schedule(SYNTH_CURVE, configured).attrs["objective"]
    bound = solve_schedule(SYNTH_CURVE, configured, relax=True).attrs["objective"]
    assert milp == pytest.approx(bound, rel=1e-12)


def _still_run():
    """A motionless two-path run, plus the struck prices it struck: the
    observed curve on every path, since nothing moved."""
    asset = fixed_salvage(SYNTH_CURVE, SYNTH_ASSET)
    scenarios, levels = rolling_intrinsic(
        SYNTH_CURVE, asset, STILL_FACTORS, None, paths=2, seed=1
    )
    struck = pd.DataFrame(
        np.tile(SYNTH_CURVE.to_numpy(), (len(scenarios), 1)), columns=scenarios.columns
    )
    return asset, scenarios, levels, struck


def test_path_values_refuses_an_unpinned_salvage():
    """`salvage=None` means "take the median of this strip", which is right
    for a curve and wrong for a row of struck prices: it would credit
    terminal gas at the median of whatever prices that path happened to
    strike instead of the credit the solves were actually given. On the live
    book that silently moves a path's value by up to 63% of the intrinsic,
    which is larger than the effect being measured, so it fails loudly.

    The guard is unconditional rather than limited to the frame case. A
    guard that fired only on the dangerous argument would pass every time a
    caller tested with a Series and fire only in the run that mattered.
    """
    _, scenarios, levels, struck = _still_run()
    assert SYNTH_ASSET.salvage is None
    with pytest.raises(ValueError, match="fixed_salvage"):
        path_values(scenarios, levels, struck, SYNTH_ASSET)
    with pytest.raises(ValueError, match="fixed_salvage"):
        path_values(scenarios, levels, SYNTH_CURVE, SYNTH_ASSET)


def test_path_values_takes_struck_prices_per_path():
    """The frame branch, which is how a path's realised physical value is
    measured. Two things have to hold, and the second is the one with teeth.

    First, struck prices that happen to equal the observed curve on every
    path have to value exactly as passing the curve itself does.

    Second -- and this is what the test's own title is about -- **row `i`
    of the frame has to be the prices path `i` is valued at.** The first
    check alone cannot see that: `_still_run` hands every path identical
    struck prices, so an implementation that read `struck[0]` for every
    path would pass it unchanged (mutation-verified). So each path is given
    its own prices here, and each path's value is compared against valuing
    that path *alone* on its own row.
    """
    asset, scenarios, levels, struck = _still_run()
    per_path = path_values(scenarios, levels, struck, asset)
    one_curve = path_values(scenarios, levels, SYNTH_CURVE, asset)
    pd.testing.assert_series_equal(per_path, one_curve)

    varied = struck + np.arange(len(struck)).reshape(-1, 1)
    mixed = path_values(scenarios, levels, varied, asset)
    for path in scenarios.index:
        alone = path_values(
            scenarios.loc[[path]], levels.loc[[path]], varied.loc[path], asset
        )
        assert mixed.loc[path] == pytest.approx(float(alone.loc[path]))
    # and the rows really do disagree, so the loop above is not comparing
    # a number with itself
    assert mixed.iloc[0] != pytest.approx(mixed.iloc[1])
