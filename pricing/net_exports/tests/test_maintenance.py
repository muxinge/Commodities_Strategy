"""Tests for the planned-maintenance notice scrapers.

Maintenance notices are an exploratory source, like the bulletin boards in
`ebb.py`: the capacity series must work without them, so nothing here may
raise into a model. The one exception is a Kinder Morgan page that turns out
to belong to another pipeline, which must raise — see
`test_a_kinder_morgan_fallback_to_the_wrong_pipeline_raises`.

Every test injects `fetch=`, so none of them touches the network. The two
that do are marked `network` and excluded by the component's default run
(`-m "not network"`; the marker is registered in `net_exports/conftest.py`).

**No test here may depend on today's date.** Three tests in `test_ebb.py`
went red at midnight once a hard-coded gas day moved into the past, so every
window below is passed in explicitly and derived from the *fixture's* month,
never from `datetime.date.today()`.

The fixtures under `fixtures/` are trimmed copies of real pages, fetched
2026-11-22; each file's leading HTML comment records its URL and exactly what
was dropped. Rows were removed, never edited.

- `epng-notice-621458-2024-05.html` — the pre-2026 calendar layout
  (`Location | Base Capacity (MDth) | <one column per gas day>`).
- `epng-notice-621452-2024-05.html` — the notice 621458 supersedes.
- `epng-notice-630329-2026-11.html` — the 2026 layout, which inserts
  `Seg Area | Seg Nbr | Flow Dir` ahead of `Location`.
- `epng-notice-list.html` — the notices module's Infragistics grid.
- `kinder-morgan-wrong-pipeline-fallback.html` — what the portal serves for
  an *invalid* pipeline code: Tennessee Gas Pipeline's notices, HTTP 200.
- `transwestern-planned-service-outages.csv` — the Energy Transfer iPost
  keyless CSV, rows spanning 2022 to 2026.
"""
import datetime
from pathlib import Path

import pandas as pd
import pytest

from maintenance import (
    COLUMNS,
    GULF_COAST_SWING_BCF_D,
    NO_SOURCE,
    SOURCES,
    WrongPipeline,
    _notice_rows,
    _supersede,
    derate_bcf_d,
    planned_outages,
)

FIXTURES = Path(__file__).parent / "fixtures"

CAL_2024 = (FIXTURES / "epng-notice-621458-2024-05.html").read_bytes()
CAL_2024_PRIOR = (FIXTURES / "epng-notice-621452-2024-05.html").read_bytes()
CAL_2026 = (FIXTURES / "epng-notice-630329-2026-11.html").read_bytes()
NOTICE_LIST = (FIXTURES / "epng-notice-list.html").read_bytes()
TGP_FIXTURE = (FIXTURES / "kinder-morgan-wrong-pipeline-fallback.html").read_bytes()
TRANSWESTERN_CSV = (FIXTURES / "transwestern-planned-service-outages.csv").read_bytes()

#: The windows the fixtures describe. Spelled out so that no assertion below
#: moves when the calendar does. `MAY_2024` starts on the 4th, the day notice
#: 621458 was posted, so that the historical id-walk is not triggered: the
#: walk is exercised deliberately in its own test instead.
MAY_2024 = (datetime.date(2024, 5, 4), datetime.date(2024, 5, 31))
NOV_2026 = (datetime.date(2026, 11, 1), datetime.date(2026, 11, 30))


def _serving(payload):
    """A fetcher that returns one fixed payload, whatever the URL."""
    def fetch(url):
        return payload
    return fetch


def _routing(by_fragment):
    """A fetcher that picks a payload by a fragment of the requested URL."""
    def fetch(url):
        for fragment, payload in by_fragment.items():
            if fragment in url:
                return payload
        raise OSError(f"no fixture for {url}")
    return fetch


def _refusing(exc=OSError("connection reset")):
    def fetch(url):
        raise exc
    return fetch


def _mostly_refusing(payload=None, serve_first=1):
    """A fetcher that serves the first `serve_first` requests and then
    fails, so some notices load and most do not -- the case that used to
    produce no warning at all."""
    state = {"n": 0}

    def fetch(url):
        state["n"] += 1
        if state["n"] <= serve_first:
            return CAL_2024 if payload is None else payload
        raise OSError("connection reset")

    return fetch


@pytest.fixture(autouse=True)
def _isolate_cache(tmp_path, monkeypatch):
    """Point every offline test at an empty notice cache of its own.

    `test_ebb.py` learned this the hard way: its tests shared the real
    git-ignored `data_cache/`, so whether a deliberately failing fetcher
    actually failed depended on whether an earlier run had populated the
    directory, and three tests went red on a change to nothing but the date.
    """
    import maintenance

    monkeypatch.setattr(maintenance, "CACHE", tmp_path / "maintenance")


# --- what ebb.py claims about El Paso -------------------------------------


def test_the_el_paso_unreachable_claim_names_only_the_capacity_page():
    """ebb.py says El Paso is unreachable. True of Capacity/OpAvailPoint.aspx,
    FALSE of the notices module, which is a plain GET serving per-day
    maintenance calendars -- the richest Permian outage source found."""
    import ebb

    assert "OpAvailPoint" in ebb.UNREACHABLE["el_paso"]
    assert "notice" in ebb.UNREACHABLE["el_paso"].lower()


# --- the wrong-pipeline guard, the one thing allowed to raise --------------


def test_a_kinder_morgan_fallback_to_the_wrong_pipeline_raises():
    """An invalid code silently serves TENNESSEE GAS PIPELINE. A scraper
    that trusts the code would attribute another system's outages to EPNG."""
    with pytest.raises(ValueError, match="TENNESSEE|unexpected TSP"):
        planned_outages("epng", *MAY_2024, fetch=_serving(TGP_FIXTURE))


def test_the_wrong_pipeline_error_is_not_swallowed_as_a_skip():
    """Everything else in this module is caught and recorded. This one has to
    escape: an empty frame would read as 'EPNG posted no maintenance', and a
    recorded skip would read as 'one page was unreadable', when what actually
    happened is that the portal handed us a different pipeline's outages."""
    assert issubclass(WrongPipeline, ValueError)
    with pytest.raises(WrongPipeline):
        planned_outages("epng", *MAY_2024, fetch=_serving(TGP_FIXTURE))


def test_the_served_notice_id_must_match_the_requested_one():
    """The portal ignoring `notc_nbr` is the same mis-attribution hazard one
    step down: every walked id would be filled with the same notice's
    numbers. The fixture always serves 621458, so asking for anything else
    must be refused rather than relabelled."""
    with pytest.raises(ValueError, match="621458"):
        _notice_rows(CAL_2024, "http://example/notc_nbr=621457", expected_id=621457)


# --- the two calendar layouts ---------------------------------------------


def test_the_2024_and_2026_calendar_layouts_both_parse():
    """2024 is Location | Base Capacity | <days>; 2026 adds Seg Area,
    Seg Nbr, Flow Dir. A parser that assumes one silently misreads the other."""
    assert len(planned_outages("epng", *MAY_2024, fetch=_serving(CAL_2024))) > 0
    assert len(planned_outages("epng", *NOV_2026, fetch=_serving(CAL_2026))) > 0


def test_an_unrecognised_calendar_header_is_loud():
    """A third layout must stop the parse, not half-read it. ebb.py's own
    docstring calls a partial parse the defect this repo has shipped twice."""
    mangled = CAL_2024.replace(b">Location<", b">Point<")
    with pytest.raises(ValueError, match="layout"):
        _notice_rows(mangled, "http://example/notc_nbr=621458", expected_id=621458)


def test_the_2026_layout_parses_without_the_maintenance_detail_table():
    """The 2026 fixture deliberately has no detail table. Its `Seg Area`
    column names the Permian segment itself, so the detail table is only the
    fallback for the older layout -- if the 2026 branch quietly depended on
    it, this would come back empty."""
    frame = planned_outages("epng", *NOV_2026, fetch=_serving(CAL_2026))
    assert not frame.empty
    assert b"Scheduling Location" not in CAL_2026


# --- the magnitudes -------------------------------------------------------


def test_a_known_permian_derate_is_recovered():
    """May-2024 notice 621458: KEYST ST 703 -> 43 MDth/d."""
    f = planned_outages("epng", *MAY_2024, fetch=_serving(CAL_2024))
    row = f[f.location.str.contains("KEYST")].iloc[0]
    assert row.base_capacity_mdth == 703 and row.reduced_capacity_mdth == 43


def test_the_calendar_cell_is_the_reduction_not_the_remaining_capacity():
    """The single most invertible number in this module. The notice's own
    detail table settles it: KEYST ST 05/01-05/31, base 703,052 Dth/d,
    reduction 43,445, net 659,607. So 43 is what was LOST, and reading it as
    what was left would report a 660 MDth/d derate instead of 43 -- fifteen
    times too big, with the sign of the error pointing at a basin that cannot
    move its gas."""
    f = planned_outages("epng", *MAY_2024, fetch=_serving(CAL_2024))
    row = f[f.location.str.contains("KEYST")].iloc[0]
    assert row.base_capacity_mdth - row.reduced_capacity_mdth == 660


def test_a_zero_or_blank_day_is_not_an_outage():
    """L2000 is posted as `0` on every day of May 2024 and the detail table
    gives its reduction as `-`. Both spellings mean 'nothing reduced', so a
    parser that treated `0` as a row would invent a month-long derate of
    zero Bcf/d at a Permian location and put it in front of a reader."""
    f = planned_outages("epng", *MAY_2024, fetch=_serving(CAL_2024))
    assert f[f.location == "L2000"].empty
    assert (f.reduced_capacity_mdth > 0).all()


def test_consecutive_equal_days_collapse_into_one_dated_run():
    """The calendar is per-day; what a balance needs is a dated event. KEYST
    ST holds 43 for all 31 days of May 2024, which the notice's own detail
    table states as a single 05/01-05/31 row."""
    f = planned_outages("epng", *MAY_2024, fetch=_serving(CAL_2024))
    keyst = f[f.location == "KEYST ST"]
    assert len(keyst) == 1
    assert keyst.iloc[0].effective_start == pd.Timestamp("2024-05-01")
    assert keyst.iloc[0].effective_end == pd.Timestamp("2024-05-31")


def test_a_run_breaks_when_the_posted_reduction_changes():
    """MONUMENT is reduced 75 MDth/d on 05/07-05/09 only. Collapsing a whole
    month into one row because one location happened to be constant would
    stretch a three-day outage across May."""
    f = planned_outages("epng", *MAY_2024, fetch=_serving(CAL_2024))
    mon = f[f.location == "MONUMENT"]
    assert len(mon) == 1
    assert mon.iloc[0].effective_start == pd.Timestamp("2024-05-07")
    assert mon.iloc[0].effective_end == pd.Timestamp("2024-05-09")


# --- which locations are Permian ------------------------------------------


def test_only_permian_locations_survive_the_2026_layout():
    """EPNG runs from the Permian to California and the San Juan. The 2026
    calendar classifies every row itself, under `Seg Area`, and PLAIN ST sits
    in `Anadarko` -- Plains Station is in the Texas panhandle, not basin
    egress -- so it must not be counted as Permian takeaway."""
    f = planned_outages("epng", *NOV_2026, fetch=_serving(CAL_2026))
    assert "PLAIN ST" not in set(f.location)
    assert "KEYST ST" in set(f.location)


def test_only_permian_locations_survive_the_2024_layout():
    """The older layout has no Seg Area column, so membership comes from the
    same notice's detail table, where Region `PR` is the Permian region.
    BONDADST is `SJ` (San Juan) and NORTH ML is `NM`."""
    f = planned_outages("epng", *MAY_2024, fetch=_serving(CAL_2024))
    assert {"BONDADST", "NORTH ML"}.isdisjoint(set(f.location))
    assert "KEYST ST" in set(f.location)


def test_the_older_layout_without_its_detail_table_is_a_skip_not_an_empty():
    """Nothing in the pre-2026 page says which locations are Permian except
    the detail table. Guessing from the names would quietly reclassify the
    basin, so the notice has to be refused instead."""
    without = CAL_2024.replace(b"Scheduling Location", b"Sched Loc")
    with pytest.raises(ValueError, match="Permian"):
        _notice_rows(without, "http://example/notc_nbr=621458", expected_id=621458)


# --- superseding ----------------------------------------------------------


def test_a_superseded_notice_does_not_double_count_the_month():
    """EPNG posts a whole month per notice and revises it by posting the
    month again: 621458 carries `Prior Notice: 621452`. Keeping both would
    put two values on the same gas day at the same location, and the derate
    rule takes the largest -- so a stale notice would outvote the current
    one for as long as its number stayed in the frame."""
    both = pd.concat(
        [
            _notice_rows(CAL_2024_PRIOR, "http://example/notc_nbr=621452", 621452),
            _notice_rows(CAL_2024, "http://example/notc_nbr=621458", 621458),
        ],
        ignore_index=True,
    )
    kept, dropped = _supersede(both)
    assert set(kept.notice_id) == {621458}
    assert dropped == [621452]


def test_superseding_is_applied_by_the_public_path():
    frame = planned_outages(
        "epng",
        *MAY_2024,
        fetch=_routing({
            "Notices.aspx": NOTICE_LIST,
            "notc_nbr=621458": CAL_2024,
            "notc_nbr=621452": CAL_2024_PRIOR,
        }),
    )
    assert frame.attrs["superseded"] == []


# --- the historical id-walk -----------------------------------------------


def test_the_id_walk_stops_rather_than_relabelling_a_repeated_page():
    """The notices module lists roughly the trailing 90 days, so history is
    reached by walking `notc_nbr` down. A portal that ignored the parameter
    would hand back one notice under every id, and the walk would fill a year
    with copies of it. The repeat has to end the walk and be recorded."""
    early = (datetime.date(2024, 1, 1), datetime.date(2024, 5, 31))
    frame = planned_outages("epng", *early, fetch=_serving(CAL_2024))
    assert not frame.empty, "the one readable notice must still come back"
    assert any("621458" in reason for _, reason in frame.attrs["skipped"])


# --- failure discipline ---------------------------------------------------


def test_an_unreachable_source_warns_and_never_returns_a_silent_zero():
    with pytest.warns(UserWarning, match="skipped"):
        f = planned_outages("epng", *MAY_2024, fetch=_refusing())
    assert f.empty and len(f.attrs["skipped"]) > 0


def test_an_unreachable_source_still_returns_the_agreed_columns():
    """`derate_bcf_d` and anything downstream must be able to read the frame
    without checking whether the scrape worked."""
    with pytest.warns(UserWarning, match="skipped"):
        f = planned_outages("transwestern", *MAY_2024, fetch=_refusing())
    assert list(f.columns) == list(COLUMNS)


def test_one_unreadable_notice_does_not_discard_the_ones_that_loaded():
    """The list names three notices and only one is served. A scrape that
    threw the other two away along with the readable one would lose the
    month."""
    frame = planned_outages(
        "epng",
        datetime.date(2026, 11, 20),
        datetime.date(2026, 11, 30),
        fetch=_routing({"Notices.aspx": NOTICE_LIST, "notc_nbr=630329": CAL_2026}),
    )
    assert not frame.empty
    assert len(frame.attrs["skipped"]) == 2


def test_a_notice_that_is_not_a_maintenance_calendar_is_not_a_failure():
    """Most of what the notices module carries is not a calendar. Those are
    empty, not broken, so they must not fill `skipped` with noise -- but the
    count is kept, because 'we read 75 notices and none had a calendar' is a
    layout change and 'we read none' is an outage."""
    plain = b"<html><head><title>Informational Postings :: El Paso Natural " \
            b"Gas Company, L.L.C.</title></head><body>Notice ID: 999999" \
            b"</body></html>"
    frame = planned_outages("epng", *MAY_2024, fetch=_serving(plain))
    assert frame.attrs["skipped"] == []
    assert frame.attrs["without_calendar"] > 0


def test_a_successful_scrape_records_no_skips():
    frame = planned_outages("epng", *MAY_2024, fetch=_serving(CAL_2024))
    assert frame.attrs["skipped"] == []


# --- Transwestern ---------------------------------------------------------


def test_the_transwestern_csv_parses_into_dated_notices():
    frame = planned_outages(
        "transwestern",
        datetime.date(2026, 10, 1),
        datetime.date(2026, 11, 30),
        fetch=_serving(TRANSWESTERN_CSV),
    )
    assert not frame.empty
    assert frame.effective_start.min() >= pd.Timestamp("2026-10-01")
    assert frame.notice_id.is_unique


def test_transwestern_notices_are_dated_but_unquantified():
    """iPost's planned-service-outage CSV has no magnitude column at all --
    the Dth/d numbers live in free text inside the notice body. Filling the
    column with a zero would make a real outage read as no outage, so it is
    NaN and `derate_bcf_d` says so out loud."""
    frame = planned_outages(
        "transwestern",
        datetime.date(2026, 10, 1),
        datetime.date(2026, 11, 30),
        fetch=_serving(TRANSWESTERN_CSV),
    )
    assert frame.reduced_capacity_mdth.isna().all()
    with pytest.warns(UserWarning, match="unquantified"):
        assert derate_bcf_d(frame, "2026-11") == 0.0


def test_a_superseded_transwestern_notice_does_not_end_before_it_starts():
    """A quarter of the rows -- 16 of the 49 in this fixture -- carry a
    `Notice End Date/Time` EARLIER than their effective date, because the
    column is when the notice stopped being in force, not when the outage
    ended. Subtracting those gives a negative outage length, which would
    cancel real derates out of a monthly average."""
    frame = planned_outages(
        "transwestern",
        datetime.date(2022, 1, 1),
        datetime.date(2026, 12, 31),
        fetch=_serving(TRANSWESTERN_CSV),
    )
    dated = frame.dropna(subset=["effective_end"])
    assert (dated.effective_end >= dated.effective_start).all()
    assert frame.effective_end.isna().any(), "the fixture contains such rows"


def test_the_window_selects_notices_rather_than_truncating_them():
    """A notice describes an outage; the window chooses which notices you
    see. Clipping the dates instead would turn a five-day outage that starts
    before the window into a one-day one."""
    frame = planned_outages(
        "epng",
        datetime.date(2024, 5, 20),
        datetime.date(2024, 5, 31),
        fetch=_serving(CAL_2024),
    )
    keyst = frame[frame.location == "KEYST ST"].iloc[0]
    assert keyst.effective_start == pd.Timestamp("2024-05-01")


# --- the monthly derate ---------------------------------------------------


def test_the_monthly_derate_averages_over_the_whole_month():
    """MONUMENT loses 75 MDth/d for three days of a 31-day May. A monthly
    balance consumes an average, so the derate is 3/31 of 0.075 Bcf/d, not
    0.075: a three-day outage priced as a month-long one would put a derate
    an order of magnitude too large into the capacity series."""
    only = planned_outages("epng", *MAY_2024, fetch=_serving(CAL_2024))
    only = only[only.location == "MONUMENT"]
    assert derate_bcf_d(only, "2024-05") == pytest.approx(0.075 * 3 / 31)


def test_the_monthly_derate_is_not_summed_across_points_on_one_path():
    """ebb.py settled this for the daily board and it holds here: the
    Permian Virtual Segment's locations are sequential points on one path, so
    adding their reductions counts one physical restriction as many times as
    it is posted. A constraint binds at its tightest point."""
    frame = planned_outages("epng", *NOV_2026, fetch=_serving(CAL_2026))
    posted_days = (frame.effective_end - frame.effective_start).dt.days + 1
    over_counted = float((frame.reduced_capacity_mdth * posted_days).sum()) / 1_000 / 30
    assert len(frame) > 1, "the over-count only exists with overlapping rows"
    assert 0 < derate_bcf_d(frame, "2026-11") < over_counted


def test_a_month_with_no_notices_is_a_zero_derate_not_an_error():
    frame = planned_outages("epng", *MAY_2024, fetch=_serving(CAL_2024))
    assert derate_bcf_d(frame, "2024-07") == 0.0


def test_the_derate_of_a_failed_scrape_is_not_zero():
    """This test used to assert 0.0, which pinned the defect.

    An empty frame from a scrape where every fetch failed means "we could
    not read the notices", not "there were no outages". Returning 0.0
    reports an unmeasured month as a clear one -- and `planned_outages`
    already warns, but this project runs its suites with `-W ignore`, so a
    warning is not a barrier where it matters. NaN propagates instead: a
    capacity series that silently gains 0.458 Bcf/d because a web page
    timed out is the failure this whole module is written against."""
    import math

    with pytest.warns(UserWarning, match="skipped"):
        frame = planned_outages("epng", *MAY_2024, fetch=_refusing())
    with pytest.warns(UserWarning, match="could not be read|unreadable"):
        value = derate_bcf_d(frame, "2024-05")
    assert math.isnan(value)


def test_the_derate_of_a_genuinely_empty_month_is_zero():
    """The case that must stay 0.0: the scrape succeeded and the month
    simply has no outage. Distinguished from the failure above by
    `attrs["skipped"]` being empty."""
    frame = planned_outages("epng", *MAY_2024, fetch=_serving(CAL_2024))
    assert frame.attrs["skipped"] == []
    assert derate_bcf_d(frame, "2024-07") == 0.0


def test_a_partly_failed_scrape_warns_even_though_some_notices_loaded():
    """Nineteen of twenty notices failing while one succeeds produced no
    warning at all, and a derate understated by 95% reads as a quiet
    month."""
    frame = planned_outages("epng", *MAY_2024, fetch=_mostly_refusing())
    assert frame.attrs["skipped"]
    with pytest.warns(UserWarning, match="partial|skipped"):
        derate_bcf_d(frame, "2024-05")


# --- what is and is not covered -------------------------------------------


def test_the_gulf_coast_swing_route_is_recorded_as_having_no_source():
    """PHP, Matterhorn, Whistler and GCX are 9.570 Bcf/d of Permian takeaway
    and publish no maintenance at all. Recording them is the difference
    between 'no outages' and 'no source', and a reader who takes the first
    reading will mis-explain every spring the model gets wrong."""
    assert set(NO_SOURCE) == {"php", "matterhorn", "whistler", "gcx"}
    assert GULF_COAST_SWING_BCF_D == 9.570
    frame = planned_outages("whistler", *MAY_2024, fetch=_serving(CAL_2024))
    assert frame.empty
    assert list(frame.columns) == list(COLUMNS)
    assert frame.attrs["no_source"]


def test_an_unknown_pipeline_raises():
    with pytest.raises(ValueError, match="unknown pipeline"):
        planned_outages("permian_express", *MAY_2024, fetch=_serving(CAL_2024))


def test_only_two_pipelines_have_a_maintenance_source():
    assert set(SOURCES) == {"epng", "transwestern"}


# --- the cache ------------------------------------------------------------


def test_a_notice_body_is_cached_so_the_walk_is_paid_for_once():
    """Notice bodies run to several megabytes and never change once posted --
    a revision gets a new id. Without a cache a year of history is refetched
    on every run, which is what would make the walk unusable."""
    calls = {"n": 0}

    def counting(url):
        calls["n"] += 1
        return CAL_2024

    for _ in range(2):
        planned_outages("epng", *MAY_2024, fetch=counting)
    assert calls["n"] == 3, (
        "the notice list is refetched (its window moves) but the body is not"
    )


def test_the_cache_key_names_the_pipeline_and_the_notice():
    from maintenance import _cache_path

    assert _cache_path("epng", 621458) != _cache_path("epng", 621452)
    assert _cache_path("epng", 621458) != _cache_path("transwestern", 621458)


def test_the_cache_root_is_injectable(tmp_path):
    import maintenance

    calls = {"n": 0}

    def counting(url):
        calls["n"] += 1
        return CAL_2024

    for _ in range(2):
        planned_outages("epng", *MAY_2024, fetch=counting, cache=tmp_path / "c")
    assert calls["n"] == 3
    assert maintenance.CACHE != tmp_path / "c"


# --- live sources ---------------------------------------------------------


@pytest.mark.network
def test_the_real_epng_notices_module_still_serves_a_calendar():
    """Pinned so a layout change surfaces here rather than in a forecast.

    This is the expensive one. The list names roughly 75 notices for its
    90-day window and each body is two to five megabytes, so a cold run moves
    a couple of hundred megabytes and takes minutes — which is why bodies are
    cached and why this is marked `network`.

    If it ever comes back empty, check that `_calendar` still recognises the
    header before concluding EPNG posted no Permian maintenance: KEYST ST
    carried a posted reduction on every single day of both months sampled,
    two and a half years apart, so a genuinely quiet 45 days would be new.
    """
    today = datetime.date.today()
    frame = planned_outages("epng", today - datetime.timedelta(days=45), today)
    assert not frame.empty
    assert (frame.reduced_capacity_mdth > 0).all()
    assert frame.reduced_capacity_mdth.max() < 5_000, (
        "MDth/d, not Dth/d -- EPNG's whole system is 3,946 MDth/d"
    )


@pytest.mark.network
def test_the_real_transwestern_notice_csv_still_parses():
    frame = planned_outages(
        "transwestern", datetime.date(2022, 1, 1), datetime.date.today()
    )
    assert not frame.empty
    assert frame.effective_start.min() < pd.Timestamp("2023-01-01")
