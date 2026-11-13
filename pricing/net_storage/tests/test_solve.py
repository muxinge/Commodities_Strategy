"""Tests for the storage scheduling model."""
import pandas as pd
import pytest

from solve import Asset, solve_schedule

MONTHS = pd.period_range("2026-12", "2027-05", freq="M")


def asset(**overrides):
    base = dict(
        inv_start=30.0, inv_min=10.0, inv_max=66.0, inv_target=30.0,
        peak_inject_bcf_d=1.763, peak_withdraw_bcf_d=1.763,
        cost_inject=0.02, cost_withdraw=0.02,
    )
    return Asset(**{**base, **overrides})


def curve(prices):
    return pd.Series(prices, index=MONTHS, dtype=float)


def test_a_flat_curve_produces_no_cycling():
    """With no spread to capture, trading only burns fees."""
    schedule = solve_schedule(curve([3.0] * 6), asset())
    assert schedule.inject.sum() == pytest.approx(0.0, abs=1e-6)
    assert schedule.withdraw.sum() == pytest.approx(0.0, abs=1e-6)


def test_a_single_large_spread_buys_low_and_sells_high():
    schedule = solve_schedule(curve([1.0, 1.0, 1.0, 1.0, 1.0, 9.0]), asset())
    assert schedule.inject.iloc[:5].sum() > 0
    assert schedule.withdraw.iloc[-1] > 0
    assert schedule.inject.iloc[-1] == pytest.approx(0.0, abs=1e-6)


def test_never_injects_and_withdraws_in_the_same_month():
    schedule = solve_schedule(curve([5.0, 1.0, 6.0, 1.0, 7.0, 1.0]), asset())
    assert ((schedule.inject > 1e-6) & (schedule.withdraw > 1e-6)).sum() == 0


def test_inventory_stays_within_its_bounds():
    schedule = solve_schedule(curve([1.0, 9.0, 1.0, 9.0, 1.0, 9.0]), asset())
    assert (schedule.inventory >= 10.0 - 1e-6).all()
    assert (schedule.inventory <= 66.0 + 1e-6).all()


def test_the_terminal_condition_is_respected():
    schedule = solve_schedule(curve([1.0, 1.0, 1.0, 1.0, 1.0, 9.0]), asset(inv_target=25.0))
    assert schedule.inventory.iloc[-1] >= 25.0 - 1e-6


def test_monthly_volume_respects_the_ratchet_at_that_fill():
    """A near-empty field cannot withdraw at the full reported rate."""
    schedule = solve_schedule(
        curve([9.0, 1.0, 1.0, 1.0, 1.0, 1.0]), asset(inv_start=12.0, inv_min=10.0)
    )
    assert schedule.withdraw.iloc[0] < 1.763 * 31


def test_net_storage_is_injection_minus_withdrawal():
    schedule = solve_schedule(curve([1.0, 1.0, 1.0, 1.0, 1.0, 9.0]), asset())
    assert (schedule.s_net == schedule.inject - schedule.withdraw).all()


def test_ending_inventory_is_economic_not_imposed():
    """With a salvage credit the optimizer chooses the ending level, so the
    total of s_net varies with the curve instead of being pinned by a hard
    terminal condition."""
    cheap_end = solve_schedule(curve([3.0, 3.0, 3.0, 3.0, 3.0, 1.0]), asset(inv_target=10.0))
    rich_end = solve_schedule(curve([3.0, 3.0, 3.0, 3.0, 3.0, 9.0]), asset(inv_target=10.0))
    assert cheap_end.inventory.iloc[-1] != pytest.approx(rich_end.inventory.iloc[-1])
    assert cheap_end.s_net.sum() != pytest.approx(rich_end.s_net.sum())
