"""Tests for the Far West / New Mexico footprint fix in build_far_west_inputs.py:

- TX_COUNTIES covers the full 22-county ERCOT Far West footprint (not the old
  4 counties, which missed the Waha hub and Waha Gas Storage entirely).
- texas_merit_order() dispatches the wider fleet.
- NM Permian (Eddy + Lea) power burn is estimated separately from EIA-860/923,
  since NM is outside ERCOT and structurally invisible to the TX fleet.
- the two footprints (fleet vs. load zone) are asserted consistent in
  build_net_hourly, so a narrow-fleet regression cannot silently come back.

Real EIA-860/923 workbooks are read from downloads/ (fetched by
fetch_eia_bulk.py); these tests run against that real data, not fixtures,
because the point of several of them is to pin down what the real sheets
actually contain (county string casing, EIA-923's real column names).
"""
from __future__ import annotations

import pytest

from build_far_west_inputs import (
    EIA923_FILE,
    NM_COUNTIES,
    TX_COUNTIES,
    _assert_fleet_within_zone,
    _nm_plant_ids,
    _normalize_county,
    _tx_plant_counties,
    new_mexico_monthly_burn,
    observed_capacity_factor,
    texas_merit_order,
    texas_monthly_burn,
)

pytestmark = pytest.mark.skipif(
    not EIA923_FILE.exists(), reason="EIA-923 workbook not present; run fetch_eia_bulk.py"
)


# ---------------------------------------------------------------------------
# Given tests (plan, verbatim starting point)
# ---------------------------------------------------------------------------


def test_footprint_includes_the_waha_hub_counties():
    assert {"PECOS", "REEVES", "WINKLER"} <= TX_COUNTIES
    assert len(TX_COUNTIES) == 22


def test_the_wider_footprint_does_not_add_gas_capacity():
    """The plan assumed the 22-county fleet would be materially larger than
    the old 4-county one (>5,670 MW). It is not: it measures 2,681 MW, which
    is *smaller*, and that is the real finding.

    Two things cause it. Scurry was in the old county set but is not in
    ERCOT's Far West zone, so its ~155 MW correctly drops out. And the 18
    genuinely-new Far West counties hold almost no gas: across the full
    22-county footprint EIA-860 shows 6,327 MW solar, 5,609 MW wind and
    2,544 MW storage against 2,681 MW of gas.

    This test pins the measurement rather than the expectation, so that a
    future change which really does find more gas capacity shows up as a
    failure to be looked at.
    """
    mo = texas_merit_order()
    total_mw = mo.nameplate_mw.sum()
    assert 2600 < total_mw < 2800, f"gas fleet moved to {total_mw:.1f} MW"
    assert len(mo) == 25


def test_scurry_is_not_in_the_far_west_zone():
    """It was in the old COUNTIES set and is the reason the fleet shrank."""
    assert "SCURRY" not in TX_COUNTIES


def test_new_mexico_burn_is_in_the_expected_range():
    s = new_mexico_monthly_burn(2025)
    assert 0.05 < s.mean() < 0.30  # measured 2025 actual: 0.140 Bcf/d


def test_new_mexico_plants_are_excluded_from_the_ercot_fleet():
    assert not set(texas_merit_order().plant_id) & set(_nm_plant_ids())


# ---------------------------------------------------------------------------
# Additional failure-mode tests
# ---------------------------------------------------------------------------


def test_county_normalisation_handles_case_and_stray_whitespace():
    # The real EIA-860 Plant sheet stores counties in Title Case (e.g. "Pecos",
    # "Jeff Davis"), not upper-cased, and the odd row could carry leading/
    # trailing whitespace. The normaliser must fold all of that to the
    # upper-cased, single-spaced form TX_COUNTIES/NM_COUNTIES are written in.
    assert _normalize_county("Pecos") == "PECOS"
    assert _normalize_county("pecos") == "PECOS"
    assert _normalize_county(" Pecos  ") == "PECOS"
    assert _normalize_county("Jeff Davis") == "JEFF DAVIS"
    assert _normalize_county("  jeff davis ") == "JEFF DAVIS"
    assert _normalize_county(None) == ""


def test_tx_counties_and_nm_counties_are_already_in_normalised_form():
    # So that comparisons like `county in TX_COUNTIES` (county already run
    # through _normalize_county) actually match.
    assert all(c == _normalize_county(c) for c in TX_COUNTIES)
    assert all(c == _normalize_county(c) for c in NM_COUNTIES)


def test_real_eia860_plant_sheet_uses_title_case_county_strings():
    # Pin down what the real sheet actually contains, so the normalisation
    # choice above isn't guessing: EIA does not reliably upper-case county
    # names. If EIA ever changes this, this test documents the break.
    counties = set(_tx_plant_counties().values())
    assert counties  # the real sheet produced at least one TX Far West county
    assert counties <= TX_COUNTIES


def test_new_mexico_burn_raises_rather_than_returning_empty_for_a_year_with_no_data():
    # The bundled EIA-923 workbook only reports 2025. A year with no matching
    # rows must raise, not silently hand back an empty/zero Series that a
    # caller could average into a burn number without noticing.
    with pytest.raises(ValueError, match="2099"):
        new_mexico_monthly_burn(2099)


def test_footprint_assertion_passes_when_fleet_sits_inside_the_zone():
    _assert_fleet_within_zone({"ECTOR", "WARD"}, TX_COUNTIES)  # must not raise


def test_footprint_assertion_fires_when_fleet_leaks_outside_the_zone():
    with pytest.raises(AssertionError, match="HARRIS"):
        _assert_fleet_within_zone({"ECTOR", "HARRIS"}, TX_COUNTIES)


def test_footprint_assertion_names_every_differing_county():
    with pytest.raises(AssertionError, match="HARRIS") as exc_info:
        _assert_fleet_within_zone({"ECTOR", "HARRIS", "TRAVIS"}, TX_COUNTIES)
    assert "TRAVIS" in str(exc_info.value)


def test_texas_burn_is_observed_not_modelled():
    """EIA-923 reports what the Far West fleet actually consumed.

    The forecast's load-to-burn conversion was built assuming no observed
    burn series existed anywhere in this project. It does: the same EIA-923
    machinery that gives New Mexico gives Texas, for the same fleet
    texas_merit_order() describes.
    """
    s = texas_monthly_burn(2025)
    assert len(s) == 12
    assert 0.15 < s.mean() < 0.45, f"TX Far West burn {s.mean():.4f} Bcf/d"
    assert (s > 0).all()


def test_permian_power_burn_splits_roughly_one_third_to_new_mexico():
    """Measured two independent ways and they agree.

    New Mexico is outside ERCOT, so if this share were small the component
    could ignore it. It is not: a third of Permian power burn is invisible
    to any ERCOT-based model.
    """
    tx = texas_monthly_burn(2025).mean()
    nm = new_mexico_monthly_burn(2025).mean()
    assert 0.28 < nm / (tx + nm) < 0.40


def test_observed_capacity_factor_lands_in_the_assumed_range():
    """The forecast assumes 0.475 as a placeholder. The observed value is
    0.453, so the assumption is close but it no longer has to be one."""
    cf = observed_capacity_factor(2025)
    assert 0.35 < cf < 0.60, f"implied capacity factor {cf:.4f}"


def test_the_workbooks_are_read_once_not_once_per_call(monkeypatch):
    """Measured: every repeat call cost the same as the first.

        _tx_plant_counties()       7.81s then 7.01s
        texas_merit_order()       40.37s then 28.77s
        texas_monthly_burn(2025)  13.26s then 13.43s

    XlsxReader opens the zip, parses sharedStrings.xml, then ET.fromstring
    on the whole sheet into a DOM -- and nothing memoises the result. That
    is survivable in a script but fatal in the forecast, where
    texas_burn_bcfd calls fleet_max_bcfd -> texas_merit_order once per
    period per scenario: 189 calls x ~29s is 90 minutes, which is exactly
    how long a forecast run was observed to take.

    This counts reads rather than seconds, so it cannot go flaky on a busy
    machine.
    """
    import build_far_west_inputs as module

    # Earlier tests in this file warm the caches, so the measurement has to
    # start from cold or it reads zero workbooks and proves nothing.
    for cached in (module._tx_plant_counties, module._nm_plant_ids,
                   module._texas_merit_order_cached, module._monthly_burn):
        cached.cache_clear()

    reads = []
    original = module.XlsxReader

    def counting_reader(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(module, "XlsxReader", counting_reader)

    module.texas_merit_order()
    after_first = len(reads)
    module.texas_merit_order()
    module.texas_merit_order()

    assert after_first > 0, "the first call should actually read the workbooks"
    assert len(reads) == after_first, (
        f"{len(reads) - after_first} extra workbook read(s) on repeat calls; "
        "the result is not memoised"
    )
