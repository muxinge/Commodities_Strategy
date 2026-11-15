"""Tests for the Bloomberg forward-curve panel loader."""
import datetime
from pathlib import Path

import pandas as pd
import pytest

from curve import BLOOMBERG_DROP, MONTH_CODES, _parse_as_of, _read, load_curve, waha_curve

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


def test_waha_curve_reconstructs_outright_from_the_two_legs(tidy):
    curve = waha_curve(tidy, as_of=tidy.as_of.max())
    assert list(curve.index.astype(str)) == [
        "2026-12", "2027-01", "2027-02", "2027-03", "2027-04", "2027-05"
    ]
    assert (curve.waha == curve.hh + curve.basis).all()
    assert curve.loc["2027-01", "waha"] == pytest.approx(2.612, abs=1e-3)
    assert curve.loc["2027-04", "waha"] == pytest.approx(0.856, abs=1e-3)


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


def test_a_positive_waha_basis_is_rejected(tmp_path):
    # BWAHM J26's last two prints flip sign with the magnitude preserved
    with pytest.raises(ValueError, match="positive|basis"):
        load_curve(_directory_with_a_positive_basis_print(tmp_path))


def test_positive_basis_rejection_names_security_and_dates(tmp_path):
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
