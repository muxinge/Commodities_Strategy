"""Tests for the NAGF drop parser.

Synthetic fixtures carry the drop's *shape*; no row is copied from the
licensed export. The handful of tests that assert measured values are gated
on the real drop being present, and are skipped on a clone.
"""
import datetime

import pandas as pd
import pytest

from nagf import (
    MAX_DROP_AGE_DAYS,
    NAGF_COVERAGE,
    classify,
    complete_days,
    load_balance,
    load_utilisation,
    named_leg_capacity,
    residual,
)

DROP = pytest.importorskip("pathlib").Path(__file__).parent.parent / "data"
REAL = DROP / "Re__waha_pipeline_exports 1"
real_drop = pytest.mark.skipif(not REAL.is_dir(), reason="NAGF drop absent")


# --- synthetic fixtures, in the drop's shape --------------------------------

BALANCE_LABELS = ["Region", "Origin_Dest", "Flow_Category", "Facility"]
UTILISATION_LABELS = ["Region", "Flow_Category", "Origin_Dest", "Facility"]


def _write(path, labels, rows, dates):
    """A NAGF-shaped export: a blank first row, a label row whose tail is
    `datetime.datetime` date headers, then one row per series."""
    block = [[None] * (len(labels) + len(dates))]
    block.append(labels + list(dates))
    block.extend(rows)
    # the real export's sheet is named; a differently-named sheet is one of
    # the shapes `classify` has to report rather than silently skip
    pd.DataFrame(block).to_excel(
        path, sheet_name="Data Excel Export", header=False, index=False
    )
    return path


def _dates(n, end="2026-11-20"):
    """Newest first, as the real export orders them."""
    return [d.to_pydatetime() for d in pd.bdate_range(end=end, periods=n)[::-1]]


def _balance_rows(dates, supply_last_day=0.0):
    """One Permian row per flow category, in MMcf/d with NAGF's own signs:
    supply positive, demand and exports negative. The newest day carries a
    zero supply, as the real drop's partial last day does."""
    n = len(dates)
    sup = [supply_last_day] + [22_000.0] * (n - 1)
    return [
        ["Permian", "***Unspecified***", "Supply", "Texas"] + sup,
        ["Permian", "***Unspecified***", "Demand", "Citygate"] + [-700.0] * n,
        ["Permian", "Gulf Coast", "Exports", "Whistler to Gulf Coast"] + [-2_504.0] * n,
        ["Permian", "Mexico", "Exports", "TransPecos to Mexico"] + [-453.0] * n,
        ["Permian", "***Unspecified***", "Storage", "El Paso - Keystone"] + [-50.0] * n,
        # a second region, to prove the Permian filter
        ["Rockies", "***Unspecified***", "Supply", "Rockies"] + [9_000.0] * n,
    ]


def _utilisation_rows(dates):
    n = len(dates)
    return [
        ["Permian", "Exports", "Gulf Coast", "Whistler to Gulf Coast"] + [101.696] * n,
        ["Permian", "Exports", "Mexico", "TransPecos to Mexico"] + [32.304] * n,
    ]


@pytest.fixture
def drop(tmp_path):
    dates = _dates(24)
    _write(tmp_path / "balance.xlsx", BALANCE_LABELS, _balance_rows(dates), dates)
    _write(tmp_path / "util.xlsx", UTILISATION_LABELS, _utilisation_rows(dates), dates)
    return tmp_path


TODAY = datetime.date(2026, 11, 21)


# --- classification ---------------------------------------------------------


def test_the_two_exports_are_told_apart_by_their_label_order():
    """Both files carry the same four label names. Only the order differs:
    the balance has Origin_Dest second, the utilisation file has
    Flow_Category second. Position is the only thing that separates them."""
    assert BALANCE_LABELS[1] != UTILISATION_LABELS[1]


def test_classify_finds_both_files(drop):
    found = classify(drop)
    assert found["balance"].name == "balance.xlsx"
    assert found["utilisation"].name == "util.xlsx"


def test_a_file_it_could_not_read_is_named_in_the_error(tmp_path):
    """Silently skipping an unreadable export turns a wrong sheet name into
    "no export found", which sends the reader looking in the wrong place."""
    dates = _dates(4)
    bad = tmp_path / "wrong_sheet.xlsx"
    pd.DataFrame([["Region"]]).to_excel(bad, sheet_name="Sheet1", header=False, index=False)
    _write(tmp_path / "balance.xlsx", BALANCE_LABELS, _balance_rows(dates), dates)
    with pytest.raises(ValueError, match="wrong_sheet.xlsx"):
        classify(tmp_path)


def test_a_drop_missing_one_export_says_which(tmp_path):
    dates = _dates(24)
    _write(tmp_path / "only_balance.xlsx", BALANCE_LABELS, _balance_rows(dates), dates)
    with pytest.raises(ValueError, match="utilisation"):
        classify(tmp_path)


# --- loading ----------------------------------------------------------------


def test_only_permian_rows_survive(drop):
    frame = load_balance(drop, today=TODAY)
    assert set(frame.region) == {"Permian"}


def test_exports_are_positive_leaving_the_basin(drop):
    """NAGF signs exports negative. The balance identity wants positive:
    gas leaving the basin is a use, like demand."""
    frame = load_balance(drop, today=TODAY)
    exports = frame[frame.flow_category == "Exports"]
    assert (exports.bcf_d > 0).all()
    assert exports[exports.facility == "Whistler to Gulf Coast"].bcf_d.iloc[0] == pytest.approx(2.504)


def test_supply_keeps_its_sign_and_is_converted_to_bcf(drop):
    frame = load_balance(drop, today=TODAY)
    supply = frame[frame.flow_category == "Supply"]
    assert supply.bcf_d.max() == pytest.approx(22.0)


def test_the_partial_last_day_is_excluded(drop):
    """The drop's newest day reports Supply 0.000 -- nominations not yet
    posted. Including it would read as a basin-wide shutdown."""
    frame = load_balance(drop, today=TODAY)
    days = complete_days(frame)
    assert len(days) == 23
    assert max(d for d in frame.as_of.unique()) not in days


def test_an_over_age_drop_raises_rather_than_forecasting(drop):
    """Manual feed: this component cannot refresh itself, and a months-old
    export silently feeding a live price is the failure mode."""
    stale = TODAY + datetime.timedelta(days=MAX_DROP_AGE_DAYS + 1)
    with pytest.raises(ValueError, match="drop is .* days old"):
        load_balance(drop, today=stale)


def test_a_drop_inside_the_age_limit_loads(drop):
    edge = TODAY + datetime.timedelta(days=MAX_DROP_AGE_DAYS - 2)
    assert len(load_balance(drop, today=edge)) > 0


# --- capacity ---------------------------------------------------------------


def test_capacity_comes_from_flow_over_utilisation(drop):
    """Whistler: 2.504 Bcf/d flowing at 101.696% utilised -> 2.462 of
    capacity. The utilisation file is the only way to see capacity at all."""
    balance = load_balance(drop, today=TODAY)
    util = load_utilisation(drop)
    capacity = named_leg_capacity(balance, util)
    assert capacity["Whistler to Gulf Coast"] == pytest.approx(2.462, abs=0.002)
    assert capacity["TransPecos to Mexico"] == pytest.approx(1.402, abs=0.002)


def test_a_leg_with_no_utilisation_row_is_absent_not_guessed(drop):
    """"Other Intrastate Pipelines" has no utilisation row in the real
    drop. Inventing one would fabricate a third of basin capacity."""
    balance = load_balance(drop, today=TODAY)
    util = load_utilisation(drop)
    util = util[util.facility != "TransPecos to Mexico"]
    capacity = named_leg_capacity(balance, util)
    assert "TransPecos to Mexico" not in capacity.index


def test_zero_utilisation_does_not_divide_by_zero(drop):
    balance = load_balance(drop, today=TODAY)
    util = load_utilisation(drop)
    util.loc[util.facility == "TransPecos to Mexico", "utilisation_pct"] = 0.0
    capacity = named_leg_capacity(balance, util)
    assert "TransPecos to Mexico" not in capacity.index


# --- NAGF's own unclosed balance -------------------------------------------


def test_the_vendors_own_residual_is_reported_not_silently_absorbed(drop):
    """NAGF's Permian balance does not close. Absorbing that into our
    numbers would hide the tolerance our reconciliation actually has."""
    frame = load_balance(drop, today=TODAY)
    r = residual(frame)
    # synthetic: supply 22.0 - demand 0.7 - exports 2.957 - storage 0.05
    assert r["bcf_d"] == pytest.approx(22.0 - 0.7 - 2.957 - 0.05, abs=0.01)
    assert r["share_of_supply"] == pytest.approx(r["bcf_d"] / 22.0, abs=1e-9)
    assert r["days"] == 23


def test_the_coverage_factor_is_a_named_constant_here():
    """It is a property of this vendor's pipeline sample, not of the basin,
    so it lives with the parser and never reaches the balance."""
    assert NAGF_COVERAGE == 0.927


# --- the real drop ----------------------------------------------------------


@real_drop
def test_the_real_drop_has_23_complete_days():
    frame = load_balance(REAL, today=datetime.date(2026, 11, 21))
    assert len(complete_days(frame)) == 23


@real_drop
def test_the_real_residual_is_eight_percent_of_supply():
    """+1.758 Bcf/d, sd 0.166 -- systematic, not noise. This is the
    tolerance our reconciliation gate inherits."""
    r = residual(load_balance(REAL, today=datetime.date(2026, 11, 21)))
    assert r["bcf_d"] == pytest.approx(1.758, abs=0.01)
    assert r["share_of_supply"] == pytest.approx(0.080, abs=0.002)


@real_drop
def test_the_real_named_leg_capacity_totals_18_653():
    balance = load_balance(REAL, today=datetime.date(2026, 11, 21))
    capacity = named_leg_capacity(balance, load_utilisation(REAL))
    assert capacity.sum() == pytest.approx(18.653, abs=0.01)
    assert len(capacity) == 14


@real_drop
def test_other_intrastate_is_suspiciously_flat():
    """6.534..6.601 across 23 days -- a range of 0.067 on a 6.555 mean.
    Real pipeline flow does not do that; this is very likely NAGF's own
    balancing plug, which makes our "measured" exports partly a residual
    too. The reconciliation gate is softer than it looks."""
    frame = load_balance(REAL, today=datetime.date(2026, 11, 21))
    days = complete_days(frame)
    oi = frame[(frame.facility == "Other Intrastate Pipelines") & frame.as_of.isin(days)]
    assert oi.bcf_d.max() - oi.bcf_d.min() < 0.1
    assert oi.bcf_d.mean() == pytest.approx(6.555, abs=0.01)


# --- the sign table's completeness (review minor, re-graded) ----------------


def _signed_frame(category):
    return pd.DataFrame({
        "region": ["Permian"],
        "destination": ["x"],
        "flow_category": [category],
        "facility": ["y"],
        "as_of": [pd.Timestamp("2026-11-20")],
        "bcf_d": [-2.0],  # NAGF's own sign for a use
    })


def test_a_known_use_category_is_flipped_to_positive():
    from nagf import apply_signs

    assert apply_signs(_signed_frame("Exports")).bcf_d.iloc[0] == 2.0


def test_an_unknown_flow_category_is_refused_rather_than_mis_signed():
    """`_FLIP` is exact-string. A category NAGF adds later -- "Lease/Plant
    Fuel", say -- would keep the vendor's negative sign, then be SUBTRACTED
    by `residual` as a use, inflating the gap. And that gap is the
    reconciliation gate's own tolerance, so the component would quietly
    grade itself against a wrong bar."""
    from nagf import apply_signs

    with pytest.raises(ValueError, match="unknown flow category"):
        apply_signs(_signed_frame("Lease/Plant Fuel"))


# --- the age check's open flank ---------------------------------------------


def test_a_future_dated_drop_is_refused():
    """A negative age passed the guard, so a mis-typed as_of in the future
    would have been treated as perpetually fresh -- the one failure the
    staleness guard exists to prevent."""
    from nagf import _age_check

    frame = pd.DataFrame({"as_of": [pd.Timestamp("2027-06-01")]})
    with pytest.raises(ValueError, match="future"):
        _age_check(frame, datetime.date(2026, 11, 21))


def test_the_age_check_accepts_an_iso_string_for_today():
    from nagf import _age_check

    frame = pd.DataFrame({"as_of": [pd.Timestamp("2026-11-20")]})
    _age_check(frame, "2026-11-21")  # must not raise
