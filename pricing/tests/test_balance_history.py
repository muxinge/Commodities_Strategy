"""The observed monthly balance panel.

One module assembles the months that actually happened, from the
components that publish them, and says for each column whether it was
observed or reconstructed -- a panel that does not say which invites the
reader to trust all of it equally.

The guard against hard-coding those same quantities is a source-text
question, not a data question, so it lives in
test_hardcoded_quantities.py and does not wait on four fetches.
"""

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from balance_history import contaminated_inputs, monthly_balance

REPO = Path(__file__).resolve().parents[2]


def test_the_balance_covers_the_price_panel():
    b = monthly_balance("2022-01", "2026-08")
    assert len(b) == 56


def test_every_column_declares_its_provenance():
    """PowerBurn is reconstructed from one calibration year; the other
    three are observed. A panel that does not say which is which invites
    the reader to trust all four equally."""
    b = monthly_balance("2022-01", "2026-08")
    assert b.attrs["provenance"]["power_burn"] == "reconstructed"
    assert b.attrs["provenance"]["supply_dry"] == "observed"
    assert b.attrs["provenance"]["net_storage"] == "observed"


def test_the_one_contaminated_scalar_is_named():
    """observed_burn_scale is fitted on CALIBRATION_YEAR=2025 and applied
    to every period. One declared scalar, not a hidden refit."""
    assert "observed_burn_scale" in " ".join(contaminated_inputs())


def test_point_in_time_uses_the_vintage_available_then():
    """Supply and NetStorage support it; a 2024 as_of must not see a 2026
    STEO revision."""
    early = monthly_balance("2024-01", "2024-06", as_of=date(2024, 7, 1))
    late = monthly_balance("2024-01", "2024-06")
    assert not early.supply_dry.equals(late.supply_dry)


def test_every_quantity_sits_inside_its_contract_band():
    """The failure mode worth a test of its own is not a missing number,
    it is a number present and in the wrong unit. Net storage is a Bcf
    month-end level upstream and a Bcf/d flow here; field use arrives in
    Mcf. Each would assemble in silence and be wrong by three orders of
    magnitude, so each is checked against the band the contract already
    declares."""
    from contract import MAGNITUDE

    b = monthly_balance("2022-01", "2026-08")
    for column, component in (
        ("supply_dry", "Supply"),
        ("power_burn", "PowerBurn"),
        ("net_storage", "NetStorage"),
    ):
        low, high = MAGNITUDE[component]
        assert b[column].min() >= low, (column, b[column].min())
        assert b[column].max() <= high, (column, b[column].max())


def test_local_demand_carries_the_seasonal_swing_the_constant_flattened():
    """`LOCAL_DEMAND_BCF_D = 1.8` was not merely the wrong level -- it had
    no within-year shape at all, in a basin where winter heating and
    summer power burn pull in different months. The swing is modest, about
    a tenth of a Bcf/d, which is precisely why a constant looked
    defensible and was not."""
    b = monthly_balance("2022-01", "2026-08")
    periods = pd.PeriodIndex(b.month, freq="M")
    swings = b.groupby(periods.year).local_demand.agg(lambda s: s.max() - s.min())
    # 2026 is a part year; every complete year must show a real swing.
    assert (swings[swings.index < 2026] > 0.05).all(), swings.to_dict()


def test_the_power_replay_matches_what_the_power_component_publishes():
    """This module reconstructs power burn rather than reading it, which
    means it could quietly invent a different conversion from the one the
    component ships. Pinned against the component's own calibrated output
    so a drift in either is a failing test and not a surprise."""
    published = pd.read_csv(REPO / "pricing" / "runs" / "power_observed.csv")
    base = published[published.scenario == "base"].set_index("period").value

    b = monthly_balance("2026-01", "2026-08")
    mine = b.set_index("month").power_burn
    # No overlap in period -- the component publishes forward months and
    # this panel is history -- so the comparison is of level, not of month.
    assert mine.max() <= base.max() * 1.25
    assert mine.min() >= base.min() * 0.75


def test_the_published_supply_component_is_dry_gas():
    """`Supply` and `SupplyMarketed` are separate contract components and
    the bands are documented as dry beside wet. A consumer summing the
    balance identity off `Supply` is entitled to dry gas."""
    published = pd.read_csv(REPO / "pricing" / "runs" / "supply.csv")
    base = published[
        (published.scenario == "base") & (published.period_type == "month")
    ].set_index("period").value

    b = monthly_balance("2022-01", "2026-08")
    observed = b.set_index("month").supply_dry
    # Dry runs 23-24 Bcf/d; marketed runs 30-32. A published Supply above
    # the observed dry maximum by more than a Bcf/d is the wet series.
    assert base.min() < observed.max() + 1.0, (base.min(), observed.max())


def test_the_power_calibration_does_not_read_load_from_the_future():
    """`history_for(today=)` does NOT truncate -- it returns rows through
    2026-10 whatever date it is given. `_power_replay` truncated the load
    series it averaged but passed the UNTRUNCATED frame into
    `observed_burn_scale`, which reads `history.loc["2025"]`. So a 2024-07
    origin calibrated its burn conversion on load eleven months in its own
    future.

    The leak was bounded and declared -- `contaminated_inputs()` names the
    scalar -- but a point-in-time path that silently reads the future in
    one of its two consumers is not point-in-time, and the plan asserted
    the truncation as a measured fact."""
    from balance_history import _power_replay

    early = _power_replay(date(2024, 7, 1))
    assert early.attrs["calibration"] in ("raw", "observed")
    assert early.attrs["calibration_year_available"] is False
    assert "2025" not in str(early.attrs["calibrated_on"])

    late = _power_replay(date(2026, 11, 1))
    assert late.attrs["calibration_year_available"] is True


def test_an_origin_before_the_calibration_year_says_so_rather_than_guessing():
    """With no calibration year to read, the conversion falls back to the
    raw anchoring and records it. Silently reusing a scalar fitted on the
    future would be the leak; silently dropping to raw without saying so
    would be a different number under the same name."""
    from balance_history import _power_replay, contaminated_inputs

    early = _power_replay(date(2024, 7, 1))
    assert early.attrs["calibration"] == "raw"
    declared = " ".join(contaminated_inputs()).lower()
    assert "raw anchoring" in declared
    assert "calibration_year" in declared


# --------------------------------------------------------------------------
# Field use: a deduction from supply, on the basis it was measured on
# --------------------------------------------------------------------------


def test_the_observed_panel_deducts_field_use_from_supply_before_the_shrink():
    """`balance_history` reimplements `balance.py`'s arithmetic on the
    observed months, so it is a second place the deduction could go wrong.

    Field use is measured WET -- RRC disposition-code-1 lease fuel, RRC
    county gas times `PLANT_FUEL_RATE`, OCD Eddy+Lea produced gas -- while
    `supply_dry` is already `marketed x DRY_FACTOR`. So the deduction is the
    SHRUNK volume:

        pipeline_supply = (marketed - field_use) x DRY_FACTOR
                        = supply_dry - field_use x DRY_FACTOR
    """
    from balance_history import _supply_fetch, monthly_balance

    factor = _supply_fetch().DRY_FACTOR
    b = monthly_balance("2022-01", "2026-08")

    assert (
        (b.field_use_dry - b.field_use * factor).abs() < 1e-12
    ).all()
    assert (
        (b.pipeline_supply - (b.supply_dry - b.field_use_dry)).abs() < 1e-12
    ).all()
    # The WET volume is never what comes off: that would overstate the
    # deduction by field_use x (1 - DRY_FACTOR).
    assert (b.pipeline_supply - (b.supply_dry - b.field_use)).abs().min() > 0.1


def test_the_observed_panel_s_local_demand_is_pipeline_deliveries_only():
    """R/C/I plus power burn. Field use is published beside them and is NOT
    summed in: lease and plant fuel never reaches a pipeline, so counting it
    as demand and subtracting a wet volume from a dry supply mixes bases.
    Dropping it from demand without shrinking supply is the other error, and
    `pipeline_supply` is what stops it."""
    b = monthly_balance("2022-01", "2026-08")

    assert ((b.local_demand - (b.rci + b.power_burn)).abs() < 1e-12).all()
    # Field use is the larger term, so a panel that had quietly summed it in
    # would be obvious -- and this says so rather than trusting the columns.
    assert (b.field_use > b.local_demand).all()
    assert b.attrs["provenance"]["field_use"] == "observed"
    assert b.attrs["provenance"]["rci"] == "observed"
