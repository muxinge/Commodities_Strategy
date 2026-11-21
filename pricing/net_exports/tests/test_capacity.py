"""Tests for the Permian takeaway capacity series.

Capacity is the quantity this component forecasts — net exports itself is a
dispatch output, bounded by it. So the series' *level* has to be measured and
only its *changes* assumed, which is why it is anchored on the NAGF drop and
walked backwards by public in-service dates.
"""
import datetime

import pandas as pd
import pytest

from capacity import (
    ANCHOR_MONTH,
    EBB_OBSERVABLE_LEGS,
    IN_SERVICE,
    OTHER_INTRASTATE_BCF_D,
    daily,
    monthly,
    observable_share,
)

MEASURED_NAMED_LEG_TOTAL = 18.653  # nagf.named_leg_capacity().sum(), 23 days


def _p(s):
    return pd.Period(s, freq="M")


# --- the step function ------------------------------------------------------


def test_the_anchor_month_matches_the_measured_total():
    """Anchored, not invented: the month containing the NAGF drop equals
    measured named-leg capacity plus the intrastate constant. Everything
    else is that level walked backwards by known in-service dates."""
    total = MEASURED_NAMED_LEG_TOTAL + OTHER_INTRASTATE_BCF_D
    assert monthly(ANCHOR_MONTH, ANCHOR_MONTH)[_p(ANCHOR_MONTH)] == pytest.approx(
        total, abs=0.01
    )


def test_capacity_steps_at_matterhorn():
    """Matterhorn Express, ~2.5 Bcf/d, entered service around 2024-10 --
    the single largest addition inside the sample."""
    c = monthly("2024-08", "2024-12")
    assert c[_p("2024-12")] - c[_p("2024-08")] == pytest.approx(2.5, abs=0.1)


def test_capacity_never_decreases_going_forward():
    """Every row of IN_SERVICE is an addition. A decrease would mean a
    pipeline left service, which none of these did."""
    c = monthly("2023-01", "2026-11")
    assert (c.diff().dropna() >= 0).all()


def test_the_series_is_flat_between_in_service_dates():
    """Capacity is a step function, not a trend. Between additions it does
    not move, because nothing about it moves except commissioning."""
    c = monthly("2025-01", "2026-06")
    assert c.nunique() == 1


def test_months_before_every_step_are_lower_by_the_whole_stack():
    """Walking back past Matterhorn, both Permian Highway and Whistler
    expansions removes 2.5 + 0.55 + 0.5."""
    c = monthly("2023-08", "2026-11")
    assert c[_p("2026-11")] - c[_p("2023-08")] == pytest.approx(2.5 + 0.55 + 0.5, abs=0.01)


def test_in_service_rows_each_carry_a_source_note():
    """A capacity series whose steps have no provenance is a series of
    numbers someone remembered."""
    assert len(IN_SERVICE) >= 6
    for row in IN_SERVICE:
        assert row["source"].strip()
        assert row["bcf_d_added"] > 0


# --- the unobservable share -------------------------------------------------


def test_unobserved_capacity_is_constant_by_construction():
    """EBB covers the interstate legs only. The Texas intrastates -- 73% of
    export flow -- post nothing, so their capacity is held at a measured
    constant. Letting it vary would be inventing outages we cannot see."""
    assert OTHER_INTRASTATE_BCF_D == 6.601
    # Strip each month's applicable in-service steps back off. What is left
    # must be the SAME number every month -- that residue is the intrastate
    # constant, and if it moved we would be inventing outages we cannot see.
    anchor = _p(ANCHOR_MONTH)
    series = monthly("2023-01", "2026-11")
    residues = set()
    for period, level in series.items():
        applicable = sum(
            row["bcf_d_added"] for row in IN_SERVICE
            if _p(row["month"]) <= period
        )
        residues.add(round(level - applicable, 6))
    assert len(residues) == 1, f"intrastate base drifted across months: {residues}"


def test_the_observable_share_is_the_interstate_legs_only():
    """What EBB could ever tell us about, as a fraction of total capacity.
    Stated so nobody reads an outage-aware series as fully outage-aware."""
    share = observable_share(MEASURED_NAMED_LEG_TOTAL + OTHER_INTRASTATE_BCF_D)
    assert 0.10 < share < 0.35
    assert all(
        any(name in leg for name in ("El Paso", "Transwestern", "NGPL", "Northern Natural"))
        for leg in EBB_OBSERVABLE_LEGS
    )


# --- outages ----------------------------------------------------------------


def _outages(leg, day, bcf_d):
    """The shape capacity.py owns, per ledger ruling R1: a Series indexed
    by (leg, date) carrying a REDUCTION in Bcf/d."""
    return pd.Series(
        {(leg, pd.Timestamp(day)): bcf_d},
        index=pd.MultiIndex.from_tuples([(leg, pd.Timestamp(day))], names=["leg", "date"]),
    )


def test_an_outage_reduces_capacity_on_that_day_only():
    base = daily("2026-11-01", "2026-11-05")
    out = daily(
        "2026-11-01", "2026-11-05",
        outages=_outages("Transwestern to DSW", "2026-11-03", 0.3),
    )
    assert out[pd.Timestamp("2026-11-03")] == pytest.approx(base[pd.Timestamp("2026-11-03")] - 0.3)
    assert out[pd.Timestamp("2026-11-02")] == pytest.approx(base[pd.Timestamp("2026-11-02")])


def test_outages_only_reduce_legs_the_source_covers():
    """An outage reported on a leg EBB cannot see must not be applied: it
    would mean we had invented an observation. Raise instead."""
    with pytest.raises(ValueError, match="not EBB-observable|Whistler"):
        daily(
            "2026-11-01", "2026-11-05",
            outages=_outages("Whistler to Gulf Coast", "2026-11-03", 0.3),
        )


def test_an_outage_cannot_exceed_the_legs_own_capacity():
    """A leg cannot lose more than it has. A reduction larger than the leg
    is a unit error in the scraper, not a very bad outage."""
    with pytest.raises(ValueError, match="exceeds"):
        daily(
            "2026-11-01", "2026-11-05",
            outages=_outages("Transwestern to DSW", "2026-11-03", 5.0),
        )


def test_no_outages_leaves_the_daily_series_flat_within_a_month():
    d = daily("2026-11-01", "2026-11-10")
    assert d.nunique() == 1


def test_daily_and_monthly_agree_where_nothing_is_out():
    d = daily("2026-11-01", "2026-11-10")
    m = monthly("2026-11", "2026-11")
    assert d.iloc[0] == pytest.approx(m[_p("2026-11")])
