"""Tests for the Bloomberg forward-curve panel loader."""
import datetime
from pathlib import Path

import pandas as pd
import pytest

from curve import (
    BLOOMBERG_DROP,
    MONTH_CODES,
    POSITIVE_BASIS_LIMIT,
    _parse_as_of,
    _read,
    load_curve,
    strip_as_of,
    waha_curve,
)

DATA = Path(__file__).parent.parent / "data"

pytestmark = pytest.mark.skipif(not DATA.exists(), reason="Bloomberg exports absent")


@pytest.fixture(scope="module")
def tidy():
    return load_curve(DATA)


def test_delivery_month_comes_from_the_security_not_the_filename(tidy):
    """'WAHA HUB JAN27 BASIS.xlsx' holds BWAHM F27; the filenames are
    inconsistent, the security codes are not."""
    january = tidy[(tidy.leg == "waha_basis") & (tidy.delivery_month.astype(str) == "2027-01")]
    assert not january.empty
    assert january.security.unique().tolist() == ["BWAHM F27 AMRX Index"]


def test_all_three_legs_are_classified(tidy):
    assert set(tidy.leg.unique()) == {"hh", "waha_basis", "waha_spot"}
    assert tidy[tidy.leg == "waha_spot"].delivery_month.isna().all()


def test_every_delivery_month_has_both_legs(tidy):
    forwards = tidy[tidy.leg != "waha_spot"]
    by_leg = forwards.groupby("leg").delivery_month.unique()
    assert set(by_leg["hh"]) == set(by_leg["waha_basis"])
    assert len(set(by_leg["hh"])) == 6


def test_month_codes_cover_the_year():
    assert len(MONTH_CODES) == 12
    assert MONTH_CODES["F"] == 1 and MONTH_CODES["Z"] == 12


def test_stale_quotes_are_flagged_not_silently_kept(tidy):
    """Deferred basis months repeat the previous print for days at a time,
    which biases volatility downward if counted as real moves."""
    basis = tidy[tidy.leg == "waha_basis"]
    hh = tidy[tidy.leg == "hh"]
    assert basis.stale.mean() > 2 * hh.stale.mean()
    assert 0.02 < basis.stale.mean() < 0.30


def test_waha_curve_raises_clearly_when_a_leg_is_all_nan_on_the_requested_date():
    """forecast.py calls waha_curve directly on the live path. A leg whose
    *only* print on this date is a NaN `last` (bid-only, no trade) makes
    pivot_table drop that column outright -- without a guard, the next
    line (`curve.hh + curve.basis`) hits a leg that doesn't exist at all
    and raises an opaque AttributeError instead of a clear, named error."""
    as_of = pd.Timestamp("2025-05-19")
    frame = pd.DataFrame([
        _rows(as_of, "2025-07", "hh", float("nan")),
        _rows(as_of, "2025-07", "waha_basis", -0.40),
    ])
    with pytest.raises(ValueError, match="2025-05-19") as excinfo:
        waha_curve(frame, as_of)
    assert "hh" in str(excinfo.value)


def test_waha_curve_reconstructs_outright_from_the_two_legs(tidy):
    """Outright = Henry Hub + basis, on every delivery month of the drop.

    Deliberately asserted as a relation rather than against literal prices.
    This test used to pin two real Waha outrights for named contracts at a
    named quote date, which is a licensed Bloomberg price with its contract
    and its date, in a committed file. The arithmetic it was really testing
    is pinned exactly -- to the cent, on a fixture -- by
    `test_waha_curve_reconstructs_outright_exactly_on_a_fixture` below; the
    real panel is used here only for the shape and sign properties no
    fixture can vouch for.
    """
    curve = waha_curve(tidy, as_of=tidy.as_of.max())
    assert list(curve.index.astype(str)) == [
        "2026-12", "2027-01", "2027-02", "2027-03", "2027-04", "2027-05"
    ]
    assert (curve.waha == curve.hh + curve.basis).all()
    assert curve.waha.notna().all()
    # Waha trades at a discount to Henry Hub -- `load_curve` refuses a
    # positive basis outright -- so the reconstruction must move every
    # month strictly down from its hub leg, and the two legs are genuinely
    # distinct series rather than one column read twice.
    assert (curve.basis < 0).all()
    assert (curve.waha < curve.hh).all()
    assert curve.basis.nunique() > 1


def test_waha_curve_reconstructs_outright_exactly_on_a_fixture():
    """The arithmetic, pinned to the cent on invented prices."""
    as_of = pd.Timestamp("2025-05-19")
    frame = pd.DataFrame([
        _rows(as_of, "2025-07", "hh", 3.10),
        _rows(as_of, "2025-07", "waha_basis", -0.40),
        _rows(as_of, "2025-08", "hh", 3.25),
        _rows(as_of, "2025-08", "waha_basis", -1.05),
    ])
    curve = waha_curve(frame, as_of)
    assert curve.loc["2025-07", "waha"] == pytest.approx(2.70)
    assert curve.loc["2025-08", "waha"] == pytest.approx(2.20)


# --- Fixtures for the two Bloomberg drop defects --------------------------
#
# The real exports arrive in one of two Date shapes, both read back by
# pandas as dtype "object" (the metadata rows above force that): either
# Excel serial-day integers (e.g. 45687 == 2025-01-30) or real datetimes.
# These helpers build minimal workbooks in each shape, matching the six
# metadata rows + "Date | PX_ASK | PX_BID | PX_LAST" header the real files
# use, so _read's dynamic header lookup is exercised the same way.


def _excel_serial(date):
    """Bloomberg's day-count serial for a date (Excel's 1900 date system,
    with the epoch at 1899-12-30 to reproduce Excel's leap-year-1900 bug)."""
    return (pd.Timestamp(date) - pd.Timestamp("1899-12-30")).days


def _write_workbook(path, security, rows):
    """A minimal Bloomberg-shaped export. `rows` is a list of
    (date_value, last) pairs, newest first, mirroring the real exports'
    descending order."""
    block = [
        ["", security, "", ""],
        ["", "Start Date", "", ""],
        ["", "End Date", "", ""],
        ["", "Period", "", ""],
        ["", "Currency", "", ""],
        ["", "", "", ""],
        ["Date", "PX_ASK", "PX_BID", "PX_LAST"],
    ]
    block.extend([date_value, last, last, last] for date_value, last in rows)
    pd.DataFrame(block).to_excel(path, header=False, index=False)
    return path


def _workbook_with_serial_dates(tmp_path, security="NGF25 COMB Comdty"):
    dates = pd.date_range("2025-01-28", periods=5, freq="D")[::-1]
    rows = [(_excel_serial(d), 3.50 + i * 0.01) for i, d in enumerate(dates)]
    return _write_workbook(tmp_path / "serial.xlsx", security, rows)


def _workbook_with_datetime_dates(tmp_path, security="NGF25 COMB Comdty"):
    dates = pd.date_range("2025-01-28", periods=5, freq="D")[::-1]
    rows = [(d.to_pydatetime(), 3.50 + i * 0.01) for i, d in enumerate(dates)]
    return _write_workbook(tmp_path / "datetime.xlsx", security, rows)


def _directory_with_a_positive_basis_print(tmp_path, security="BWAHM J26 AMRX Index"):
    """BWAHM J26's real defect: the two most recent prints flip sign with
    the magnitude preserved, after a run of correctly-signed negative
    basis. Dates are serial, matching the real file."""
    dates = pd.date_range("2026-03-01", periods=4, freq="D")[::-1]
    values = [6.3200, 6.3200, -6.3214, -6.1646]  # newest first
    rows = list(zip((_excel_serial(d) for d in dates), values))
    _write_workbook(tmp_path / "BWAHM_J26.xlsx", security, rows)
    return tmp_path


def test_an_excel_serial_date_is_not_parsed_as_1970(tmp_path):
    # 45687 is 2025-01-30, not the Unix epoch
    series = _read(_workbook_with_serial_dates(tmp_path))
    assert series.as_of.min().year > 2000


def test_both_date_formats_give_the_same_dates(tmp_path):
    serial = _read(_workbook_with_serial_dates(tmp_path))
    timestamped = _read(_workbook_with_datetime_dates(tmp_path))
    assert list(serial.as_of) == list(timestamped.as_of)


def test_parse_as_of_handles_a_column_mixing_serial_and_datetime_values():
    """A column is not guaranteed to be internally homogeneous. Deciding
    the whole column's parsing strategy from one notna().all() check is
    all-or-nothing: a single non-numeric value used to flip the *entire*
    column onto the bare pd.to_datetime path, silently misreading every
    serial entry in it as a 1970 nanosecond offset. Each value must be
    parsed on its own."""
    mixed = pd.Series(
        [45687, datetime.datetime(2025, 1, 30), 45688, datetime.datetime(2025, 1, 31)],
        dtype=object,
    )
    parsed = _parse_as_of(mixed)
    assert list(parsed) == [
        pd.Timestamp("2025-01-30"),
        pd.Timestamp("2025-01-30"),
        pd.Timestamp("2025-01-31"),
        pd.Timestamp("2025-01-31"),
    ]


def _workbook_with_mixed_date_shapes(tmp_path, security="NGF25 COMB Comdty"):
    """A column mixing real datetimes and Excel-serial ints row by row,
    within the same file -- not seen in today's drop, but not ruled out by
    the format either, and the defect this guards would misparse it
    silently."""
    dates = pd.date_range("2025-01-28", periods=4, freq="D")[::-1]
    date_values = [
        dates[0].to_pydatetime(),
        _excel_serial(dates[1]),
        dates[2].to_pydatetime(),
        _excel_serial(dates[3]),
    ]
    rows = list(zip(date_values, [3.50, 3.51, 3.52, 3.53]))
    return _write_workbook(tmp_path / "mixed.xlsx", security, rows)


def test_a_workbook_mixing_serial_and_datetime_dates_in_one_file_still_parses(tmp_path):
    series = _read(_workbook_with_mixed_date_shapes(tmp_path))
    assert series.as_of.min().year > 2000
    assert list(series.as_of) == sorted(pd.date_range("2025-01-28", periods=4, freq="D"))


def _directory_with_a_winter_basis_premium(tmp_path, premium=0.3625,
                                           security="BWAHM G24 AMRX Index"):
    """The 2024 pull's real shape: Waha *above* Henry Hub for Feb-2024
    delivery, quoted in late 2023. Permian cold spikes local heating and
    power demand, gas stays in basin, and the basis goes positive."""
    dates = pd.date_range("2023-11-24", periods=4, freq="D")[::-1]
    values = [premium, premium - 0.08, -0.15, -0.31]  # newest first
    rows = list(zip((_excel_serial(d) for d in dates), values))
    _write_workbook(tmp_path / "BWAHM_G24.xlsx", security, rows)
    return tmp_path


def test_a_winter_basis_premium_loads(tmp_path):
    """Waha traded above Henry Hub for Jan/Feb-2024 delivery: 59 near-dated
    prints in the 2024 pull are positive, max +0.36. The old rule called
    every one of them a defect and refused the whole panel."""
    tidy = load_curve(_directory_with_a_winter_basis_premium(tmp_path))
    assert (tidy.last > 0).sum() == 2


def test_a_basis_premium_beyond_the_limit_is_still_rejected(tmp_path):
    """POSITIVE_BASIS_LIMIT is what separates a winter premium from a
    flipped sign. Just past it is still a defect."""
    directory = _directory_with_a_winter_basis_premium(
        tmp_path, premium=POSITIVE_BASIS_LIMIT + 0.01
    )
    with pytest.raises(ValueError, match="implausible Waha basis"):
        load_curve(directory)


def test_an_implausibly_positive_waha_basis_is_rejected(tmp_path):
    # BWAHM J26's last two prints flip sign with the magnitude preserved
    with pytest.raises(ValueError, match="implausible Waha basis above"):
        load_curve(_directory_with_a_positive_basis_print(tmp_path))


def test_implausible_basis_rejection_names_security_and_dates(tmp_path):
    security = "BWAHM J26 AMRX Index"
    directory = _directory_with_a_positive_basis_print(tmp_path, security=security)
    with pytest.raises(ValueError) as excinfo:
        load_curve(directory)
    message = str(excinfo.value)
    assert security in message
    # the two offending (newest) dates, not just the security name
    assert "2026-03-04" in message
    assert "2026-03-03" in message


def test_a_negative_waha_basis_is_not_rejected(tmp_path):
    """Regression guard: the sign check must not reject legitimate
    (negative) basis prints."""
    dates = pd.date_range("2026-01-01", periods=3, freq="D")[::-1]
    rows = list(zip((_excel_serial(d) for d in dates), [-6.1, -6.2, -6.3]))
    _write_workbook(tmp_path / "BWAHM_F26.xlsx", "BWAHM F26 AMRX Index", rows)
    tidy = load_curve(tmp_path)
    assert (tidy.last <= 0).all()


def test_a_string_date_column_still_parses(tmp_path):
    """Belt-and-braces: anything that is neither a real datetime nor
    numeric still falls through to a plain pd.to_datetime parse."""
    dates = pd.date_range("2025-01-28", periods=5, freq="D")[::-1]
    rows = [(d.strftime("%Y-%m-%d"), 3.5) for d in dates]
    path = _write_workbook(tmp_path / "string_dates.xlsx", "NGF25 COMB Comdty", rows)
    series = _read(path)
    # _read sorts ascending; `dates` was built newest-first like the real files
    assert list(series.as_of) == sorted(dates)


def test_bloomberg_drop_points_at_the_repo_root_data_directory():
    """The drop lives at repo-root data/, not the component's own
    pricing/net-storage/data/ (which holds the 13 older exports). Checked
    structurally -- NOT by recomputing the same parents[3] formula curve.py
    uses, which would let a shared off-by-one in both places pass
    silently."""
    assert BLOOMBERG_DROP.name == "data"
    assert BLOOMBERG_DROP != DATA  # not the component's own pricing/net-storage/data
    repo_root = BLOOMBERG_DROP.parent
    assert (repo_root / "pricing").is_dir()
    assert (repo_root / "pricing" / "net-storage").is_dir()


# --- Fixtures for strip_as_of ----------------------------------------------
#
# Synthetic and hermetic (no dependency on the Bloomberg drop), built
# directly rather than via load_curve/_read: load_curve raises on the real
# drop's BWAHM J26 defect, and a synthetic frame is faster and lets each
# test control exactly which (leg, delivery_month, as_of) combinations
# exist. The shape mirrors the two real facts that matter for this
# function: Henry Hub's history runs from a fixed early anchor (here
# 2021-01-01, the real drop's HH start), while each month's Waha basis
# only starts trading roughly a year before its own delivery -- the real
# drop's binding constraint. So an origin near the HH anchor has HH data
# but essentially no basis, which is exactly the thin-strip case below.

_HH_START = pd.Timestamp("2021-01-01")


def _synthetic_tidy(delivery_months=("2025-01", "2025-12")):
    """One row per (leg, delivery_month, as_of), monthly cadence (freq is
    irrelevant to correctness here, only coverage -- `strip_as_of` filters
    on `as_of <= origin`, which works identically at any resolution)."""
    rows = []
    for month in pd.period_range(delivery_months[0], delivery_months[1], freq="M"):
        delivery_start = month.start_time
        hh_dates = pd.date_range(_HH_START, delivery_start - pd.Timedelta(days=1), freq="MS")
        basis_start = (month - 12).start_time
        basis_dates = pd.date_range(basis_start, delivery_start - pd.Timedelta(days=1), freq="MS")
        for i, d in enumerate(hh_dates):
            rows.append(dict(
                as_of=d, delivery_month=month, leg="hh",
                security=f"NG {month} COMB Comdty", last=3.000 + 0.001 * i,
                bid=pd.NA, stale=False,
            ))
        for i, d in enumerate(basis_dates):
            rows.append(dict(
                as_of=d, delivery_month=month, leg="waha_basis",
                security=f"BWAHM {month} AMRX Index", last=-0.500 - 0.001 * i,
                bid=pd.NA, stale=False,
            ))
    return pd.DataFrame(rows)


TIDY = _synthetic_tidy()
ORIGIN = pd.Timestamp("2025-06-02")  # origin_month 2025-06; Jul..Dec 2025 qualify (6 months)


def _rows(as_of, delivery_month, leg, last, security=None):
    return dict(
        as_of=pd.Timestamp(as_of),
        delivery_month=pd.Period(delivery_month, freq="M"),
        leg=leg,
        security=security or leg,
        last=last,
        bid=pd.NA,
        stale=False,
    )


def test_strip_uses_no_quote_dated_after_the_origin():
    strip = strip_as_of(TIDY, pd.Timestamp("2025-03-14"))
    assert strip.quote_date.max() <= pd.Timestamp("2025-03-14")


def test_strip_excludes_delivery_months_already_past():
    strip = strip_as_of(TIDY, pd.Timestamp("2025-03-14"))
    assert strip.delivery_month.min() > pd.Period("2025-03", freq="M")


def test_a_thin_strip_raises_rather_than_returning_one_month():
    with pytest.raises(ValueError, match="delivery month"):
        strip_as_of(TIDY, pd.Timestamp("2021-01-05"))


def test_truncating_later_quotes_does_not_change_an_earlier_strip():
    full = strip_as_of(TIDY, ORIGIN)
    part = strip_as_of(TIDY[TIDY.as_of <= ORIGIN], ORIGIN)
    pd.testing.assert_frame_equal(full, part)


def test_strip_raises_when_origin_predates_all_data():
    """No quote at all exists on or before this origin -- a different
    code path from the thin-strip case (which has data, just not enough
    delivery months with both legs)."""
    with pytest.raises(ValueError, match="delivery month"):
        strip_as_of(TIDY, pd.Timestamp("2019-01-01"))


def test_strip_caps_at_the_requested_number_of_months():
    strip = strip_as_of(TIDY, pd.Timestamp("2025-03-14"), months=3)
    assert len(strip) == 3
    assert list(strip.delivery_month.astype(str)) == ["2025-04", "2025-05", "2025-06"]


def test_strip_returns_the_full_default_strip_in_order():
    strip = strip_as_of(TIDY, ORIGIN)
    assert list(strip.delivery_month.astype(str)) == [
        "2025-07", "2025-08", "2025-09", "2025-10", "2025-11", "2025-12",
    ]


def test_strip_has_the_minimum_required_columns_and_waha_equals_hh_plus_basis():
    strip = strip_as_of(TIDY, ORIGIN)
    assert {"delivery_month", "hh", "basis", "waha", "quote_date"} <= set(strip.columns)
    assert (strip.waha == strip.hh + strip.basis).all()


def test_strip_keeps_a_month_whose_two_legs_last_quoted_on_different_dates():
    """Legs go stale on different days (resolution #1): a month must not
    be dropped just because its basis quote is a week older than its
    Henry Hub quote on the same origin. `quote_date` carries the later of
    the two, so it still reflects real information lag."""
    origin = pd.Timestamp("2025-05-20")
    frame = pd.DataFrame([
        _rows("2025-05-19", "2025-07", "hh", 3.10),
        _rows("2025-05-12", "2025-07", "waha_basis", -0.40),  # stale vs. hh
        _rows("2025-05-18", "2025-08", "hh", 3.20),
        _rows("2025-05-18", "2025-08", "waha_basis", -0.45),
    ])
    strip = strip_as_of(frame, origin)
    assert set(strip.delivery_month.astype(str)) == {"2025-07", "2025-08"}
    july = strip[strip.delivery_month.astype(str) == "2025-07"].iloc[0]
    assert july.quote_date == pd.Timestamp("2025-05-19")  # max(hh, basis) for that month
    assert july.hh == pytest.approx(3.10)
    assert july.basis == pytest.approx(-0.40)
    assert july.waha == pytest.approx(3.10 - 0.40)


def test_strip_excludes_a_month_missing_one_leg_even_if_the_other_quoted():
    """A month with only Henry Hub (no basis yet) is not a Waha strip
    entry -- waha_curve's missing-leg semantics, preserved here."""
    origin = pd.Timestamp("2025-05-20")
    frame = pd.DataFrame([
        _rows("2025-05-19", "2025-07", "hh", 3.10),
        _rows("2025-05-19", "2025-07", "waha_basis", -0.40),
        _rows("2025-05-19", "2025-08", "hh", 3.20),  # no basis leg at all for 2025-08
        _rows("2025-05-19", "2025-09", "hh", 3.30),
        _rows("2025-05-19", "2025-09", "waha_basis", -0.42),
    ])
    strip = strip_as_of(frame, origin)
    assert set(strip.delivery_month.astype(str)) == {"2025-07", "2025-09"}


def test_strip_ignores_the_spot_leg():
    """waha_spot has no delivery_month and must never leak into the
    forward strip or crash the delivery-month filter."""
    origin = pd.Timestamp("2025-05-20")
    frame = pd.DataFrame([
        _rows("2025-05-19", "2025-07", "hh", 3.10),
        _rows("2025-05-19", "2025-07", "waha_basis", -0.40),
        _rows("2025-05-19", "2025-08", "hh", 3.20),
        _rows("2025-05-19", "2025-08", "waha_basis", -0.45),
        dict(as_of=pd.Timestamp("2025-05-19"), delivery_month=None, leg="waha_spot",
             security="NGTXOASI GNXF Index", last=2.70, bid=pd.NA, stale=False),
    ])
    strip = strip_as_of(frame, origin)
    assert set(strip.delivery_month.astype(str)) == {"2025-07", "2025-08"}


def test_exactly_two_qualifying_months_does_not_raise():
    origin = pd.Timestamp("2025-05-20")
    frame = pd.DataFrame([
        _rows("2025-05-19", "2025-07", "hh", 3.10),
        _rows("2025-05-19", "2025-07", "waha_basis", -0.40),
        _rows("2025-05-19", "2025-08", "hh", 3.20),
        _rows("2025-05-19", "2025-08", "waha_basis", -0.45),
    ])
    strip = strip_as_of(frame, origin)
    assert len(strip) == 2


def test_exactly_one_qualifying_month_raises():
    origin = pd.Timestamp("2025-05-20")
    frame = pd.DataFrame([
        _rows("2025-05-19", "2025-07", "hh", 3.10),
        _rows("2025-05-19", "2025-07", "waha_basis", -0.40),
        _rows("2025-05-19", "2025-08", "hh", 3.20),  # 2025-08 missing its basis leg
    ])
    with pytest.raises(ValueError, match="delivery month"):
        strip_as_of(frame, origin)


def test_a_quote_with_no_last_price_is_not_treated_as_a_quote():
    """Real Bloomberg prints occasionally carry no PX_LAST (e.g. a
    bid-only day), landing as a NaN `last`. That is not a quote -- the
    most recent *real* print before it must be used instead, not NaN
    (which would otherwise make pivot_table silently drop the whole leg
    column and crash the Henry-Hub-plus-basis sum)."""
    origin = pd.Timestamp("2025-05-20")
    frame = pd.DataFrame([
        _rows("2025-05-10", "2025-07", "hh", 3.05),   # last real HH print
        _rows("2025-05-19", "2025-07", "hh", float("nan")),  # no print that day
        _rows("2025-05-19", "2025-07", "waha_basis", -0.40),
        _rows("2025-05-19", "2025-08", "hh", 3.20),
        _rows("2025-05-19", "2025-08", "waha_basis", -0.45),
    ])
    strip = strip_as_of(frame, origin)
    july = strip[strip.delivery_month.astype(str) == "2025-07"].iloc[0]
    assert july.hh == pytest.approx(3.05)
    # quote_date is the later of the two legs' real quote dates: the
    # basis's 2025-05-19 (hh's real print was on 2025-05-10, since its
    # 2025-05-19 print was the NaN non-quote skipped above).
    assert july.quote_date == pd.Timestamp("2025-05-19")


def test_a_month_with_only_nan_quotes_for_one_leg_is_excluded():
    """If every print for a leg is NaN (no real quote exists at all), the
    month must be dropped like any other missing-leg month, not raise an
    unrelated crash."""
    origin = pd.Timestamp("2025-05-20")
    frame = pd.DataFrame([
        _rows("2025-05-19", "2025-07", "hh", float("nan")),
        _rows("2025-05-19", "2025-07", "waha_basis", -0.40),
        _rows("2025-05-19", "2025-08", "hh", 3.20),
        _rows("2025-05-19", "2025-08", "waha_basis", -0.45),
        _rows("2025-05-19", "2025-09", "hh", 3.30),
        _rows("2025-05-19", "2025-09", "waha_basis", -0.42),
    ])
    strip = strip_as_of(frame, origin)
    assert set(strip.delivery_month.astype(str)) == {"2025-08", "2025-09"}


def test_a_delivery_month_equal_to_the_origin_month_is_excluded():
    """Mid-delivery, not a forecast -- resolution #2."""
    origin = pd.Timestamp("2025-07-15")
    frame = pd.DataFrame([
        _rows("2025-07-14", "2025-07", "hh", 3.10),  # origin's own month
        _rows("2025-07-14", "2025-07", "waha_basis", -0.40),
        _rows("2025-07-14", "2025-08", "hh", 3.20),
        _rows("2025-07-14", "2025-08", "waha_basis", -0.45),
        _rows("2025-07-14", "2025-09", "hh", 3.30),
        _rows("2025-07-14", "2025-09", "waha_basis", -0.42),
    ])
    strip = strip_as_of(frame, origin)
    assert "2025-07" not in set(strip.delivery_month.astype(str))
