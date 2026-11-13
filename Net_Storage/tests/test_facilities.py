"""Tests for deriving facility physical parameters from reported history."""
from pathlib import Path

import pandas as pd
import pytest

from benchmarks import PERMIAN_TX
from facilities import derive_parameters

HISTORY = Path(__file__).parent.parent / "runs" / "history" / "facility_history.csv"

pytestmark = pytest.mark.skipif(HISTORY.exists() is False, reason="build history first")


@pytest.fixture(scope="module")
def parameters():
    return derive_parameters(pd.read_csv(HISTORY), PERMIAN_TX)


def test_withdrawal_rate_is_the_reported_figure_not_an_estimate(parameters):
    assert parameters["Keystone Gas Storage"]["max_withdrawal_mmcf_d"] == 400
    assert parameters["WAHA (Gas Storage)"]["max_withdrawal_mmcf_d"] == 293
    assert parameters["Salado (Loop Yates)"]["max_withdrawal_mmcf_d"] == 500


def test_capacity_bounds_contain_every_observation(parameters):
    for facility, values in parameters.items():
        assert values["working_capacity_mmcf"] >= values["latest_working_gas_mmcf"]
        assert values["min_observed_mmcf"] <= values["latest_working_gas_mmcf"]


def test_injection_and_withdrawal_rates_are_observed_to_be_symmetric(parameters):
    """This is what justifies assuming injection capacity equals the reported
    withdrawal rate, instead of guessing a ratio."""
    for facility, values in parameters.items():
        ratio = values["observed_inject_mmcf_d"] / values["observed_withdraw_mmcf_d"]
        assert 0.85 < ratio < 1.15, (facility, ratio)


def test_every_parameter_states_whether_it_is_reported_or_assumed(parameters):
    for values in parameters.values():
        assert set(values["provenance"]) == set(
            key for key in values if key != "provenance"
        )
        assert set(values["provenance"].values()) <= {"reported", "observed", "assumed"}
