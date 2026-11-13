"""Tests for inventory-dependent injection and withdrawal limits."""
from pathlib import Path

import pandas as pd
import pytest

from benchmarks import PERMIAN_TX, aggregate_inventory
from eia import parse_state_series
from ratchets import estimate_ratchets, rate_limit

HISTORY = Path(__file__).parent.parent / "runs" / "history" / "facility_history.csv"
NEW_MEXICO = Path(__file__).parent / "fixtures" / "eia-new-mexico.html"

pytestmark = pytest.mark.skipif(not HISTORY.exists(), reason="build history first")


@pytest.fixture(scope="module")
def inventory():
    return aggregate_inventory(
        pd.read_csv(HISTORY), PERMIAN_TX, extra=parse_state_series(NEW_MEXICO.read_text())
    )


@pytest.fixture(scope="module")
def ratchets(inventory):
    return estimate_ratchets(inventory, peak_inject_bcf_d=1.763, peak_withdraw_bcf_d=1.763)


def test_withdrawal_capability_rises_as_the_facility_fills(ratchets):
    """Pressure supports deliverability, so a full field withdraws fastest."""
    withdraw = ratchets.set_index("fill").max_withdraw_bcf_d
    assert withdraw.is_monotonic_increasing


def test_injection_capability_falls_as_the_facility_fills(ratchets):
    injection = ratchets.set_index("fill").max_inject_bcf_d
    assert injection.is_monotonic_decreasing


def test_limits_are_capped_by_the_reported_rate(ratchets):
    assert ratchets.max_inject_bcf_d.max() <= 1.763 + 1e-9
    assert ratchets.max_withdraw_bcf_d.max() <= 1.763 + 1e-9


def test_rate_limit_interpolates_between_breakpoints(ratchets):
    low = rate_limit(ratchets, 0.15, "withdraw")
    high = rate_limit(ratchets, 0.95, "withdraw")
    middle = rate_limit(ratchets, 0.55, "withdraw")
    assert low < middle < high


def test_a_nearly_empty_field_can_barely_withdraw(ratchets):
    """The constraint that stops the optimizer draining an empty cavern."""
    assert rate_limit(ratchets, 0.05, "withdraw") < 0.5 * rate_limit(
        ratchets, 0.95, "withdraw"
    )


def test_no_limit_is_zero(ratchets):
    """Observed history never shows a withdrawal at low fill -- the field is
    refilling then -- but that is an inference gap, not a physical block. A
    zero bound would make the LP unable to draw down a low field at all."""
    assert (ratchets.max_inject_bcf_d > 0).all()
    assert (ratchets.max_withdraw_bcf_d > 0).all()


def test_observed_caps_are_far_below_nameplate(inventory):
    """A month never runs flat out. The seven facilities' nameplate rates sum
    to 1.763 Bcf/d, but the largest monthly move in seven years averaged
    0.38 Bcf/d -- 22% of that. Feeding nameplate to a monthly model licenses
    schedules four times larger than anything ever observed."""
    from ratchets import observed_rate_caps

    caps = observed_rate_caps(inventory)
    assert caps["withdraw"] < 0.5
    assert caps["inject"] < 0.4
    assert caps["withdraw"] / 1.763 < 0.30
