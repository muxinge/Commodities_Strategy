"""Tests for the Bloomberg forward-curve panel loader."""
from pathlib import Path

import pandas as pd
import pytest

from curve import MONTH_CODES, load_curve, waha_curve

DATA = Path(__file__).parent.parent.parent / "data"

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
