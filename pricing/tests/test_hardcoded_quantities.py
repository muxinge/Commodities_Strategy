"""The guard against a constant standing in for a published component.

`waha_price` carried `LOCAL_DEMAND_BCF_D = 1.8` for the whole of its life
while the demand component published that number every month, seasonal
swing and all. The model could not see the swing because the constant had
flattened it, and nothing in the suite objected.

That is a class of defect, not a one-off, so it gets a scan rather than a
single assertion. The scan reads source text and nothing else -- it must
stay runnable when every data fetch in the project is down, or it is a
guard that gets switched off the first time the network blinks.
"""

from pathlib import Path

import pytest

from hardcoded_quantities import scan_for_hardcoded_component_quantities

REPO = Path(__file__).resolve().parents[2]
SAMPLE = REPO / "pricing" / "tests" / "fixtures" / "hardcoded_sample.py"

def test_the_scanner_catches_the_constant_this_guard_exists_for():
    """The guard is only worth having if it fires on the real defect.
    LOCAL_DEMAND_BCF_D = 1.8 stood in for five published demand
    components; a scanner that misses it is decoration."""
    offenders = scan_for_hardcoded_component_quantities(
        SAMPLE
    )
    names = {o.name for o in offenders}
    assert "LOCAL_DEMAND_BCF_D" in names
    assert "PRODUCTION_SCENARIO_BCF_D" in names


def test_the_scanner_leaves_measured_capacity_alone():
    """Capacity in Bcf/d is not a quantity any component publishes -- it
    was measured off the NAGF survey. Flagging it would make the guard
    noise, and a noisy guard gets switched off."""
    offenders = scan_for_hardcoded_component_quantities(
        SAMPLE
    )
    names = {o.name for o in offenders}
    assert "NAMED_LEG_CAPACITY_BCF_D" not in names
    assert "FLARE_COST_USD_MCF" not in names


def test_an_offender_names_the_component_that_publishes_it():
    """A failure that says only "line 126" sends the reader hunting. It
    should say which component already publishes the number."""
    offenders = scan_for_hardcoded_component_quantities(
        SAMPLE
    )
    local = next(o for o in offenders if o.name == "LOCAL_DEMAND_BCF_D")
    assert "PowerBurn" in local.published_by
    assert local.line > 0


@pytest.mark.xfail(
    strict=True,
    reason="waha_price still carries LOCAL_DEMAND_BCF_D, "
    "PRODUCTION_SCENARIO_BCF_D and WEATHER_SCENARIO_BCF_D. Task 3 removes "
    "all three and this marker with them; strict=True means the marker "
    "cannot outlive the defect.",
)
def test_no_component_quantity_is_hard_coded_anywhere():
    """THE defect this plan exists to remove: waha_price hard-coded local
    demand at 1.8 while the demand component published it. Scans every
    pricing module for a float constant standing in for a published
    component, and fails naming the file and line."""
    offenders = scan_for_hardcoded_component_quantities(REPO / "pricing")
    assert offenders == [], "\n".join(str(o) for o in offenders)


def test_the_scanner_leaves_a_data_quality_threshold_alone():
    """"A day reporting under 15 Bcf/d is a partial drop" names Supply but
    asks whether to trust a number, not what the number is. No component
    publishes a trust threshold, so flagging it would be noise."""
    offenders = scan_for_hardcoded_component_quantities(SAMPLE)
    assert "COMPLETE_DAY_MIN_SUPPLY_BCF_D" not in {o.name for o in offenders}
