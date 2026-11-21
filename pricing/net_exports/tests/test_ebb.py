"""Tests for the pipeline Electronic Bulletin Board scrapers.

EBB is an exploratory source: the capacity series must work without it, so
nothing here may raise into `capacity.daily`. Network access is injected, so
these tests never touch a board; the one test that does is marked `network`.
"""
import datetime

import pandas as pd
import pytest

from ebb import (
    COLUMNS,
    PIPELINES,
    UNREACHABLE,
    _parse,
    available_capacity,
    outage_series,
)

# A real Transwestern iPost CSV header, with two WEST TEXAS rows and one
# outside the Permian. Values are invented; the column names are the board's.
HEADER = (
    '"Loc","Loc Zn","Loc Name","Loc Purp Desc","Loc/QTI","Flow Ind","DC",'
    '"OPC","TSQ","OAC","IT","Auth Overrun Ind","Nom Cap Exceed Ind",'
    '"All Qty Avail","Qty Reason"'
)
BODY = [
    '"100001","WEST TEXAS","ENTERPRISE WAHA PECOS","M2","RPQ","R","150000",'
    '"150000","6950","143050","Y","N","N","Y",""',
    # a derate: operating capacity below design
    '"100002","WEST TEXAS","ETC HALLEY","M2","RPQ","R","90000","60000",'
    '"54992","5008","Y","N","N","Y","Maintenance"',
    '"100003","SAN JUAN","BLANCO HUB","MQ","DPQ","D","80000","80000",'
    '"40000","40000","N","N","N","Y",""',
]
CSV = ("\n".join([HEADER] + BODY) + "\n").encode()


def _serving(payload=CSV):
    """A fetcher that returns a fixed payload, ignoring the URL."""
    def fetch(url):
        return payload
    return fetch


def _refusing(exc=OSError("connection reset")):
    def fetch(url):
        raise exc
    return fetch


DAY = datetime.date(2026, 11, 21)


# --- the contract with capacity.py -----------------------------------------


def test_an_unreachable_board_returns_empty_not_an_exception():
    """The capacity series must work without EBB. A scraper that raised
    would turn an exploratory source into a load-bearing one."""
    frame = available_capacity("transwestern", DAY, DAY, fetch=_refusing())
    assert list(frame.columns) == list(COLUMNS)
    assert frame.empty


def test_a_partial_outage_on_one_day_does_not_lose_the_others():
    """One unreachable day must not discard the days that did load."""
    calls = {"n": 0}

    def flaky(url):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("reset")
        return CSV

    frame = available_capacity(
        "transwestern", DAY, DAY + datetime.timedelta(days=2), fetch=flaky
    )
    assert frame.as_of.nunique() == 2


# --- parsing ---------------------------------------------------------------


def test_a_layout_change_is_loud_rather_than_a_short_panel():
    """A partial parse that silently returns a handful of rows instead of a
    full board is the defect that has bitten this repo twice."""
    renamed = CSV.replace(b'"OAC"', b'"AvailableCap"')
    with pytest.raises(ValueError, match="layout"):
        _parse(renamed, "transwestern", DAY)


def test_an_empty_board_response_is_loud_too():
    with pytest.raises(ValueError, match="layout"):
        _parse(b"", "transwestern", DAY)


def test_only_permian_zone_rows_survive():
    """Transwestern runs from the Permian to California. A San Juan or
    Phoenix location is not Permian takeaway."""
    frame = _parse(CSV, "transwestern", DAY)
    assert set(frame.point) == {"ENTERPRISE WAHA PECOS", "ETC HALLEY"}


def test_capacities_are_converted_to_bcf_per_day():
    """The board posts Dth/day; the component speaks Bcf/day throughout."""
    frame = _parse(CSV, "transwestern", DAY)
    waha = frame[frame.point == "ENTERPRISE WAHA PECOS"].iloc[0]
    assert waha.design_bcf_d == pytest.approx(0.150)
    assert waha.available_bcf_d == pytest.approx(0.143050)


# --- the outage signal -----------------------------------------------------


def test_the_outage_signal_is_design_minus_operating_not_unsold_headroom():
    """OAC is capacity left after nominations -- unsold headroom, which is
    a market outcome. A derate is OPC below DC, which is the pipe being
    unable to carry what it was built for. Those are different numbers and
    only the second is an outage."""
    frame = _parse(CSV, "transwestern", DAY)
    out = outage_series(frame, leg="Transwestern to DSW")
    # ETC HALLEY is derated 90 -> 60 MDth/d; WAHA PECOS is not derated
    assert out.loc[("Transwestern to DSW", pd.Timestamp(DAY))] == pytest.approx(0.030)


def test_a_board_with_no_derate_yields_no_outage_rows():
    no_derate = CSV.replace(b'"90000","60000"', b'"90000","90000"')
    frame = _parse(no_derate, "transwestern", DAY)
    assert outage_series(frame, leg="Transwestern to DSW").empty


def test_the_outage_series_is_indexed_the_way_capacity_expects():
    """capacity._validate_outages owns the shape: a Series indexed by
    (leg, date) carrying a reduction in Bcf/d."""
    out = outage_series(_parse(CSV, "transwestern", DAY), leg="Transwestern to DSW")
    assert out.index.names == ["leg", "date"]


def test_the_outage_series_is_accepted_by_the_capacity_series():
    """The two modules were written in opposite order, so this is the seam
    that proves the adapter matches."""
    import capacity

    out = outage_series(_parse(CSV, "transwestern", DAY), leg="Transwestern to DSW")
    reduced = capacity.daily(DAY, DAY, outages=out)
    base = capacity.daily(DAY, DAY)
    assert reduced.iloc[0] == pytest.approx(base.iloc[0] - 0.030)


# --- what the boards actually offer ----------------------------------------


def test_el_paso_is_recorded_as_unreachable_rather_than_silently_empty():
    """EPNG's board is ASP.NET WebForms behind __VIEWSTATE with no CSV and
    no date parameter. Returning empty without saying why would read as
    "no outages", which is the opposite of what we know."""
    assert "el_paso" in UNREACHABLE
    assert "VIEWSTATE" in UNREACHABLE["el_paso"]
    frame = available_capacity("el_paso", DAY, DAY, fetch=_serving())
    assert frame.empty
    assert list(frame.columns) == list(COLUMNS)


def test_an_unknown_pipeline_raises():
    with pytest.raises(ValueError, match="unknown pipeline"):
        available_capacity("whistler", DAY, DAY, fetch=_serving())


def test_transwestern_is_the_only_reachable_board():
    assert set(PIPELINES) == {"transwestern"}


@pytest.mark.network
def test_the_real_transwestern_board_still_serves_a_csv():
    """Pinned so a layout change surfaces here rather than in a forecast."""
    frame = available_capacity("transwestern", DAY, DAY)
    assert not frame.empty
    assert frame.design_bcf_d.sum() > 0.5
