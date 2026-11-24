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
    anchor_total,
    daily,
    monthly,
    observable_share,
)

MEASURED_NAMED_LEG_TOTAL = 18.653  # nagf.named_leg_capacity().sum(), 23 days

#: The date the in-service survey was built, and so the date the capacity
#: series is valid as of. Every call below is pinned to it: `monthly` and
#: `daily` refuse to serve a stale survey, and leaving `today` to resolve from
#: the calendar would turn this whole file red on 2026-12-01 when Blackcomb
#: comes due. The guard's own tests pass `today=` explicitly and so still
#: exercise the raise.
SURVEY_VALID = datetime.date(2026, 11, 21)

_monthly, _daily = monthly, daily


def monthly(*args, **kwargs):
    kwargs.setdefault("today", SURVEY_VALID)
    return _monthly(*args, **kwargs)


def daily(*args, **kwargs):
    kwargs.setdefault("today", SURVEY_VALID)
    return _daily(*args, **kwargs)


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
    not move, because nothing about it moves except commissioning.

    The window stops at 2026-05: the Gulf Coast Express expansion lands in
    2026-06, and the earlier version of this test ran to 2026-06 inclusive,
    which meant it PASSED only while that step was missing and would have
    turned red when it was added correctly."""
    c = monthly("2025-01", "2026-05")
    assert c.nunique() == 1


def test_months_before_every_step_are_lower_by_the_whole_stack():
    """Walking back past the Gulf Coast Express expansion, Matterhorn, and
    both the Permian Highway and Whistler expansions removes
    0.57 + 2.5 + 0.55 + 0.5."""
    c = monthly("2023-08", "2026-11")
    assert c[_p("2026-11")] - c[_p("2023-08")] == pytest.approx(
        0.57 + 2.5 + 0.55 + 0.5, abs=0.01
    )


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


# --- the step the reference file documents and IN_SERVICE omitted (I1) ------


def test_every_medium_or_better_reference_addition_is_in_the_series():
    """`reference_capacity_balance/data/permian_takeaway_additions.csv` sits
    in this component's own directory and lists the Gulf Coast Express
    expansion, +0.57 Bcf/d at 2026-06. Omitting it does not lower today --
    the anchor is measured -- it raises every month BEFORE it, because the
    series walks backwards by subtracting steps. That inflates history in
    the exact direction that suppresses binding, across the whole window the
    directional check is scored on."""
    import csv
    import pathlib

    path = (
        pathlib.Path(__file__).parent.parent
        / "reference_capacity_balance/data/permian_takeaway_additions.csv"
    )
    accepted = {r["month"] for r in IN_SERVICE}
    for row in csv.DictReader(path.open()):
        if row["confidence"] in ("high", "medium"):
            assert row["approx_in_service"][:7] in accepted, (
                f"{row['pipeline']} ({row['confidence']} confidence, "
                f"{row['capacity_added_bcfd']} Bcf/d at "
                f"{row['approx_in_service']}) is absent from IN_SERVICE"
            )


def test_history_before_the_gcx_expansion_is_lower_by_it():
    c = monthly("2026-05", "2026-11")
    assert c[_p("2026-11")] - c[_p("2026-05")] == pytest.approx(0.57, abs=0.001)


def test_the_series_is_flat_between_in_service_dates_only():
    """Between Matterhorn (2024-10) and the GCX expansion (2026-06) nothing
    commissions, so nothing moves."""
    assert monthly("2024-11", "2026-05").nunique() == 1


def test_the_low_confidence_additions_are_excluded_but_quantified():
    """Blackcomb (+2.5, 2026-12), Hugh Brinson ph.1 (+1.5, 2026-12) and ph.2
    (+0.7, 2027-03) are all inside the live forecast horizon and all 'low'
    confidence. Excluding them is conservative -- it makes binding MORE
    likely -- but a flat forward strip asserted without saying so reads as
    knowledge we do not have."""
    from capacity import unmodelled_additions

    assert unmodelled_additions(_p("2026-11")) == pytest.approx(0.0)
    assert unmodelled_additions(_p("2026-12")) == pytest.approx(4.0, abs=0.01)
    assert unmodelled_additions(_p("2027-03")) == pytest.approx(4.7, abs=0.01)


# --- the staleness guard on the capacity path (C2) --------------------------


def test_the_capacity_survey_goes_stale_when_an_addition_comes_due():
    """The drop's own age check guards `nagf.load_balance` -- but the
    dispatch's capacity bound never calls it, so `monthly` happily returned
    a 2026-measured anchor for 2028 with no complaint from anywhere. The
    survey is stale exactly when a documented addition it excluded has had
    time to commission."""
    with pytest.raises(ValueError, match="re-measure|stale"):
        monthly("2027-01", "2027-06", today=datetime.date(2027, 1, 15))


def test_the_guard_passes_while_the_survey_still_holds():
    assert len(monthly("2026-06", "2026-11", today=datetime.date(2026, 11, 21))) == 6


def test_the_daily_series_carries_the_same_guard():
    with pytest.raises(ValueError, match="re-measure|stale"):
        daily("2027-01-01", "2027-01-05", today=datetime.date(2027, 1, 15))


# --- the outage validator's open flank (I2) ---------------------------------


def _outage(value, leg="Transwestern to DSW"):
    return pd.Series(
        [value],
        index=pd.MultiIndex.from_tuples(
            [(leg, pd.Timestamp("2026-11-02"))], names=["leg", "date"]
        ),
    )


def test_a_negative_outage_is_refused_rather_than_adding_capacity():
    """The validator advertises itself as the backstop against "a unit error
    upstream". The most likely such error -- computing operating - design
    instead of design - operating -- arrives as a negative reduction, which
    INFLATES capacity, and inflated capacity suppresses binding: the one
    failure mode this component cannot detect from its own output."""
    with pytest.raises(ValueError, match="negative"):
        daily("2026-11-01", "2026-11-05", outages=_outage(-5.0),
              today=datetime.date(2026, 11, 21))


def test_a_missing_outage_value_is_refused_rather_than_coerced_to_zero():
    """`groupby().sum()` turns NaN into 0.0 silently, so a failed parse read
    as 'no outage' instead of 'we do not know'."""
    with pytest.raises(ValueError, match="not a number|NaN"):
        daily("2026-11-01", "2026-11-05", outages=_outage(float("nan")),
              today=datetime.date(2026, 11, 21))


def test_an_unnamed_outage_index_works_the_same_in_both_series():
    """`daily` indexed its outage levels by NAME and `monthly` by POSITION,
    so an unnamed MultiIndex passed validation and then died only in one of
    them."""
    out = _outage(0.2)
    out.index = pd.MultiIndex.from_tuples(list(out.index))  # names dropped
    d = daily("2026-11-01", "2026-11-05", outages=out,
              today=datetime.date(2026, 11, 21))
    m = monthly("2026-11", "2026-11", outages=out,
                today=datetime.date(2026, 11, 21))
    assert d[pd.Timestamp("2026-11-02")] == pytest.approx(anchor_total() - 0.2)
    assert m[_p("2026-11")] == pytest.approx(anchor_total() - 0.2 / 30)


# --- the observable share, once capacity steps (minor) ----------------------


def test_the_observable_share_is_measured_against_the_period_asked_about():
    """It divided by the anchor total regardless of the period, so the share
    was wrong for every month where capacity differs from the anchor."""
    assert observable_share(period=_p("2026-05")) > observable_share(
        period=_p("2026-11")
    )
