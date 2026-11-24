"""Tests for the economic shut-in floor.

The floor is the one bound this price model has on utilisation the price
history has never seen, and it is an UNEXERCISED one. A price-on-utilisation
line read at 94.5% gives -$1.48 unweighted and -$8.64 on the non-summer
months, against a floor of -$12.89, so nothing in the extrapolation is
impossible and nothing is currently being clipped;
`test_price.py::test_the_utilisation_extrapolation_does_not_reach_the_floor`
measures all four readings. The -$18.01 this component used to publish does
not reproduce on this panel. What the floor is for is that a logit
extrapolated to 94% needs *a* bound, and economics is the only thing that can
supply one -- avoiding a marginal Mcf costs only the oil revenue it carries.

So these tests are mostly about the floor being a *measurement* and not a
plug. The sharpest of them is the units test: read `crude_mbd` as thousands
and the floor collapses to -$0.01, which still looks like a floor, still
runs, and silently removes the only bound on the model. Right beside it is
the aggregation test, because this module's whole subject is a units-and-
aggregation trap and its docstring still managed to call the worst DAILY
print (-$9.52) a monthly one (-$5.895).
"""
import pandas as pd
import pytest

from congestion import WAHA_SPOT_CSV
from floor import MMBTU_PER_MCF, OIL_NETBACK_USD_BBL, gor, shut_in_floor


def test_gor_is_measured_in_mcf_per_barrel_not_thousands():
    """crude_mbd holds MILLIONS of bbl/d despite its name -- its own unit
    string says so. Reading it as thousands gives GOR 4487 and a floor of
    -$0.01, which would silently remove the only bound on extrapolation."""
    assert 3.5 < gor() < 5.0


def test_the_floor_matches_the_measured_shut_in_point():
    assert shut_in_floor(oil_netback=60.0) == pytest.approx(-12.89, abs=0.15)


def test_the_floor_scales_with_oil():
    assert shut_in_floor(oil_netback=40.0) == pytest.approx(-8.60, abs=0.15)
    assert shut_in_floor(oil_netback=80.0) == pytest.approx(-17.19, abs=0.20)


def test_the_floor_explains_why_minus_nine_fifty_two_printed_without_shut_in():
    """-$9.52 is the worst DAILY print in the 500-print spot history; the
    worst monthly mean is -$5.895, in 2026-04. Both sit ABOVE the floor, so
    no producer had reason to curtail -- which is the whole mechanism. The
    daily/monthly distinction is pinned here because this is the one module
    whose entire purpose is an aggregation-and-units trap, and the docstring
    called -$9.52 a monthly print for two commits."""
    spot = pd.read_csv(WAHA_SPOT_CSV)
    worst_day = float(spot["waha_usd_mmbtu"].min())
    worst_month = float(
        spot.assign(month=spot["date"].str.slice(0, 7))
        .groupby("month")["waha_usd_mmbtu"]
        .mean()
        .min()
    )
    assert worst_day == pytest.approx(-9.52, abs=0.005)
    assert worst_month == pytest.approx(-5.895, abs=0.005)
    assert worst_day < worst_month
    assert shut_in_floor(oil_netback=60.0) < worst_day


def test_a_rising_gor_raises_the_floor_toward_zero():
    assert shut_in_floor(gor_value=4.49) > shut_in_floor(gor_value=3.84)


def test_the_netback_assumption_is_the_default_and_is_stated():
    """$60/bbl is an assumption, not a measurement, so it has to be a named
    constant someone can find and change -- not a literal buried in a
    formula. The default call and the explicit call must agree."""
    assert OIL_NETBACK_USD_BBL == 60.0
    assert shut_in_floor() == shut_in_floor(oil_netback=OIL_NETBACK_USD_BBL)


def test_a_release_whose_crude_unit_is_not_millions_is_refused(tmp_path):
    """The trap is that `crude_mbd` is named thousands and holds millions,
    and the only thing that says so is the file's own `unit` column. So that
    column is checked rather than trusted: a vintage that really did publish
    thousands has to stop the model, because the resulting floor (-$0.01)
    binds nothing and nothing downstream would notice."""
    release = tmp_path / "steo_thousands.csv"
    release.write_text(
        "period,series,value,unit\n"
        + "".join(
            f"2027-{month:02d},marketed_gas_bcfd,30.0,billion cubic feet per day\n"
            f"2027-{month:02d},crude_mbd,6900.0,thousand barrels per day\n"
            for month in range(1, 13)
        )
    )
    with pytest.raises(ValueError, match="million barrels per day"):
        gor(release=release)


def test_the_floor_is_per_mmbtu_not_per_mcf():
    """Waha settles in $/MMBtu and the GOR is per Mcf, so the conversion is
    load-bearing: skipping it overstates the floor's depth by 3.7%."""
    assert MMBTU_PER_MCF == 1.037
    assert shut_in_floor(gor_value=4.49) == pytest.approx(
        -(60.0 / 4.49) / 1.037, abs=1e-9
    )
