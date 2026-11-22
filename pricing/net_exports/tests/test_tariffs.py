"""Tests for the interstate pipeline tariff source.

The thing under test is a *marginal* cost. Every test here that looks
pedantic about which column is which exists because the failure mode is
silent: a demand charge in a dispatch objective overstates the cost of
flowing by an order of magnitude, and an empty frame read as a zero tariff
understates it to nothing. Both put a route on the wrong rung of the merit
order and neither raises.

Network access is injected, so these run against committed fixtures of the
real payload shape. The two tests that touch a live tariff are marked
`network`.
"""
import datetime
import zlib

import numpy as np
import pandas as pd
import pytest

import tariffs
from tariffs import (
    COLUMNS,
    OBJECTIVE_COLUMNS,
    OUT_OF_SCOPE,
    PIPELINES,
    SUNK_COLUMNS,
    _cache_path,
    _parse,
    _pdf_text,
    implied_variable_tariff,
    netback,
    variable_tariffs,
)

# --- fixtures: real tariff text, trimmed to the Permian rows ---------------
#
# Extracted from the two live tariff PDFs on 2026-11-22 with the module's own
# `_pdf_text`, then trimmed to the receipt zones that matter here. The
# letter-spacing ("Re s e rvation", "$  0 . 4 5 7 1") is the PDF's, not a
# transcription error: it is exactly what the extractor emits, and it is why
# every parser in the module works on whitespace-squashed text.

EPNG_INDEX = (
    "Index  Section 2.1.1. Version 17.0.0 January 1, 2025 Section 2.1.2. "
    "Version 17.0.0 January 1, 2025 Section 2.1.3. Version 17.0.0 January 1, "
    "2025 Section 2.1.4. Version 17.0.0 January 1, 2025 Section 2.1.5. "
    "Version 17.0.0 January 1, 2025 Section 2.1.6. Version 17.0.0 January 1, "
    "2025 Section 2.1.7. Version 19.0.0 January 1, 2025 Section 2.1.8. "
    "Version 17.0.0 January 1, 2025 Section 2.1.9. Version 18.0.0 January 1, "
    "2025 Section 2.2. Version 5.0.0 May 3, 2018 Section 2.3. Version 22.0.0 "
    "January 1, 2026 Section 2.4. Version 15.0.0 January 1, 2025"
)

EPNG_ZONAL = (
    "STATEMENT OF RATES FO R T RAN SPORTATION O F NATURAL GAS (Rates per dt h) "
    "ZONAL RATES - Daily Usage IT-1 1/ IHSW P AL Parki ng P AL L ending "
    "Production Area Maximum $0.0795 $0.0999 $0.2569 $0.2569 "
    "Minimum $0.0029 $0.0041 $0.0000 $0.0000 "
    "Texas Maximum $0.2293 $0.2866 $0.2569 $0.2569 "
    "Minimum $0.0077 $0.0096 $0.0000 $0.0000 "
    "New Mexico Maximum $0.2322 $0.2903 $0.2569 $0.2569 "
    "Minimum $0.0079 $0.0099 $0.0000 $0.0000 "
    "Arizona Maximum $0.2962 $0.3702 $0.2569 $0.2569 "
    "Minimum $0.0093 $0.0116 $0.0000 $0.0000 "
    "Nevada Maximum $0.3102 $0.3878 $0.2569 $0.2569 "
    "Minimum $0.0094 $0.0118 $0.0000 $0.0000 "
    "Californi a Maximum $0.3241 N/A $0.2569 $0.2569 "
    "Minimum $0.0096 N/A $0.0000 $0.0000 "
    "Daily Authori zed Overrun N/A N /A Max PAL Usage M ax PAL Usage "
    "Mainline  Backhaul 3/ Fuel and L& U See  the Fuel and L&U Stat ement of "
    "Rat es. See the  S t atement of R ates Footnotes."
)

EPNG_FUEL = (
    "STATEMENT OF RATES FOR  T RA NSPORTATION O F NATURAL GAS "
    "FUEL, L&U and EPC CHARGES 1/ Collecti on  Volumetri c Total "
    "Fuel and L& U Period  True-up Ret ention "
    "Mainline  Fuel 2.07%  0.01% 2.08% "
    "Production Area  F ue l:  Anadarko Basin 0.29% -0.06% 0.23% "
    "Permian Basin 0.19% 0.00% 0.19% "
    "San Juan Basin 0.54% 0.02% 0.56% "
    "Permian   -   Anada rko Fuel 0.42% 0.08% 0.50% "
    "Rate Sc h e dule ISS Fuel 2.87% -0.02% 2.85% "
    "Will cox Latera l Increment al Fuel  2/ 1.37% 0.01% 1.38% "
    "L&U  3/ 0.17% 0.05% 0.22% "
    "Collecti on  Elec tric Power Cost  4/ Period   True-up Total "
    "Permian   B as i n $0.0015  $0.0000 $0.0015"
)

EPNG_TEXAS = (
    "STATEMENT OF RATES FO R T RAN SPORTATION O F NATURAL GAS (Rates per dt h) "
    "TEXAS RATES 4/ FT-1 FTH-3 F T H -12 FTH-16 F T H -8 NNTD  NNTH-3  "
    "NNTH-12 NNTH-16 RESERVATION RA T ES "
    "Monthly Reservat ion 5/ $6.7403 $7.4156 $7.8627 $8.4254 $13.4807 $7.5585 "
    "$8.2338 $ 8.6809 $9.2436 "
    "Daily Re s e rvation 1/ Maximum $0.2216 $0.2438 $0.2585 $0.2770 $0.4432 "
    "$0.2485 $0.2707 $0.2854 $0.3039 "
    "Minimum $0.0000 $0.0000 $0.0000 $0.0000 $0.0000 $0.0000 $0.0000 $0.0000 "
    "$0.0000 RESERVATION RA T ES  A RT ICLE 11.2(B) "
    "Monthly Reservat ion 5/ $6.5183 $7.1723 $7.6072 $8.1517 $13.0396 "
    "Daily Re s e rvation 1/ Maximum $0.2143 $0.2358 $0.2501 $0.2680 $0.4287 "
    "Minimum $0.0000 $0.0000 $0.0000 $0.0000 $0.0000 "
    "USAG E  RA T ES  -  D AILY 1/ Maximum $0.0077 $0.0084 $0.0089 $0.0096 "
    "$0.0153 $0.0077 $0.0084 $0.0089 $0.0096 "
    "Minimum $0.0077 $0.0084 $0.0089 $0.0096 $0.0153 $0.0077 $0.0084 $0.0089 "
    "$0.0096"
)

EPNG_CALIFORNIA = (
    "STATEMENT OF RATES FO R T RAN SPORTATION O F NATURAL GAS (Rates per dt h) "
    "CALIFORNIA  RATE S  4/ FT-1 FTH-3 F T H -12 FTH-16 F T H -8 NNTD  NNTH-3  "
    "NNTH-12 N NTH-16 RESERVATION RA T ES "
    "Monthly Reservat ion 5/ $9.5660 N/A N /A N/A N /A $10.3843 N/A N/ A N/A "
    "Daily Re s e rvation 1/ Maximum $0.3145 N/A N/A N /A N/A $0.3414 N/A N/A "
    "N /A Minimum $0.0000 N/A N/A N /A N/A $0.0000 N/A N/A N /A "
    "RESERVATION RA T ES  A RT ICLE 11.2(B) "
    "Monthly Reservat ion 5/ $9.2528 N/A N /A N/A N /A "
    "Daily Re s e rvation 1/ Maximum $0.3042 N/A N/A N /A N/A "
    "Minimum $0.0000 N/A N/A N /A N/A "
    "USAG E  RA T ES  -  D AILY 1/ Maximum $0.0096 N/A N/A N /A N/A $0.0096 "
    "N/A N/A N /A Minimum $0.0096 N/A N/A N /A N/A $0.0096 N/A N/A N /A"
)

#: The whole EPNG document as the extractor hands it over: index first, then
#: the Statement of Rates pages. Only Texas and California of the six zone
#: pages are included, so the module has to say so rather than invent the
#: other four.
EPNG_DOCUMENT = " ".join(
    [EPNG_INDEX, EPNG_ZONAL, EPNG_FUEL, EPNG_TEXAS, EPNG_CALIFORNIA]
)

TW_INDEX = (
    "Part IV  -  Currently Effective Rates  -  3.0.0  -  5/1/2015 "
    "1. FTS-1 and LFT  -  Currently Effective Rates  -  9.0.0  -  8/1/2023 "
    "2. Rate Schedule FTS-2  -  Currently Effective Rates  -  8.0.0  -  8/1/2023 "
    "3. Rate Schedule FTS-5  -  Currently Effective Rates  -  7.0.0  -  8/1/2023 "
    "4. Rate Schedule FTS-3  -  Currently Effective Rates  -  7.0.0  -  8/1/2023 "
    "5. Rate Schedule ITS-1  -  Currently Effective Rates  -  7.0.0  -  8/1/2023 "
    "6. Rate Schedule ITS-2  -  Currently Effective Rates  -  7.0.0  -  8/1/2023"
)

TW_ITS1_PAGE_1 = (
    "Tr an sw est er n  Pip eli n e  C om p an y,  LLC  P art  IV  Cu rren tl y "
    " E ff ect i v e  Rate s  FERC  N GA  Gas  Tariff  5 . Rat e  Sch edu le  "
    "ITS - 1  Fi fth Rev i sed V o lu m e  N o .  1  Versio n  7 .0. 0  "
    "P ag e  1  o f  2  Fi led :  J u ly  3 1 , 2 0 2 3  "
    "Effect i v e :  Au g u st  1 ,  2 0 2 3  CURRENTLY EFFECTIVE RATES  "
    "RATE SCHEDULE ITS - 1  Base  Maximum  Minimum  Maximum  Rate  Rate  Rate "
    " Fuel  Per Dth  Surcharges (1)  Per Dth  Per Dth  Reimbursement (6)  "
    "---------  ---------- - ---  --------  --------  -----------------  "
    "Delivered to West of Thoreau  California  "
    "Received from East of Thoreau  -  Usage Rate (9)  $  0 . 4 5 7 1  -  "
    "$  0 . 4 5 7 1  $  0 . 0 2 4 5  2.53 %  "
    "Delivered to West of Thoreau  East of California (3)  "
    "Received from East of Thoreau  -  Usage Rate (9)  $  0 . 4 5 7 1  -  "
    "$  0 . 4 5 7 1  $  0 . 0 2 4 5  2.38 %  "
    "Delivere d to San Juan  except to North of Blanco  "
    "Received from East of Thoreau  -  Usage Rate (9)  $  0 . 4 5 2 9  -  "
    "$  0 . 4 5 2 9  $  0 . 0 2 3 7  2.18 %  "
    "Delivered to East of  Thoreau (5)  "
    "Received from East of Thoreau ( 2 ) (4)  -  Usage Rate (9)  "
    "$  0 . 2 9 7 1  -  $  0 . 2 9 7 1  $  0 . 0 2 0 6  1.33 %"
)

TW_ITS1_PAGE_2 = (
    "Tr an sw est er n  Pip eli n e  C om p an y,  LLC  P art  IV  Cu rren tl y "
    " E ff ect i v e  Rate s  FERC  N GA  Gas  Tariff  5 . Rat e  Sch edu le  "
    "ITS - 1  Fi fth Rev i sed V o lu m e  N o .  1  Versio n  7 .0. 0  "
    "P ag e  2  o f  2  Fi led :  J u ly  3 1 , 2 0 2 3  "
    "Effect i v e :  Au g u st  1 ,  2 0 2 3  "
    "Delivered to Phoenix  R eceived from East of Thoreau  -  "
    "Usage R ate (9)  $  0 . 9 5 8 6  -  $  0 . 9 5 8 6  $  0 . 0 2 6 0  2.63 %"
)

TW_FTS1_PAGE_1 = (
    "Tr an sw est er n  Pip eli n e  C om p an y,  LLC  P art  IV  Cu rren tl y "
    " E ff ect i v e  Rate s  FERC  N GA  Gas  Tariff  1 . FTS - 1  an d  L FT "
    " Fi fth Rev i sed V o lu m e  N o .  1  Versio n  9 .0. 0  "
    "P ag e  1  o f  3  Fi led :  J u ly  3 1 , 2 0 2 3  "
    "Effect i v e :  Au g u st  1 ,  2 0 2 3  CURRENTLY EFFECTIVE RATES  "
    "RATE SCHEDULES FTS - 1 and LFT  Base  Maximum  Minimum  Maximum  Rate  "
    "Rate  Rate  Fuel  Per Dth  Surcharges (1)  Per Dth  per Dth  "
    "Reimbursement (9)  -------  --------------  -------  -------  "
    "-----------------  "
    "Delivered to West of  T horeau  California  "
    "Received from East of Thoreau  -  Reservation Rate  $  0 . 4 3 2 6  -  "
    "$  0 . 4 3 2 6  $ 0.0000  -  -  Usage Rate (10)  0 . 0 2 4 5  -  "
    "0 . 0 2 4 5  0 . 0 2 4 5  2 .53 %  -  Overrun Rate (2) (10)  "
    "0 . 4 5 7 1  -  0 . 4 5 7 1  0 . 0 2 4 5  2.53  "
    "Delivered to West of  Thoreau  East of California (4)  "
    "Received from East of Thoreau  -  Reservation Rate  $  0 . 4 3 2 6  -  "
    "$  0 . 4 3 2 6  $ 0.0000  -  -  Usage Rate (10)  0 . 0 2 4 5  -  "
    "0 . 0 2 4 5  0 . 0 2 4 5  2.38 %  -  Overrun Rate (2)(10)  "
    "0 . 4 5 7 1  -  0 . 4 5 7 1  0 . 0 2 4 5  2.38  "
    "Delivered to San  Juan  except for North of Blanco  "
    "Received from Ea st of Thoreau  -  Reservation Rate  $  0 . 4 2 9 2  -  "
    "$  0 . 4 2 9 2  $ 0.0000  -  -  Usage Rate  (10)  0 . 0 2 3 7  -  "
    "0 . 0 2 3 7  0 . 0 2 3 7  2.18 %  -  Overrun Rate (2) (10)  "
    "0 . 4 5 2 9  -  0 . 4 5 2 9  0 . 0 2 3 7  2.18"
)

TW_DOCUMENT = " ".join(
    [TW_INDEX, TW_FTS1_PAGE_1, TW_ITS1_PAGE_1, TW_ITS1_PAGE_2]
)

DOCUMENTS = {"el_paso": EPNG_DOCUMENT, "transwestern": TW_DOCUMENT}


def _serving(pipeline):
    """A fetcher that returns one pipeline's fixture, ignoring the URL."""
    def fetch(url):
        return _as_pdf(DOCUMENTS[pipeline])
    return fetch


def _refusing(exc=OSError("connection reset")):
    def fetch(url):
        raise exc
    return fetch


#: The module's real cache root, captured before any test can redirect it.
REAL_CACHE = tariffs.CACHE


@pytest.fixture(autouse=True)
def _isolated_cache(request, tmp_path, monkeypatch):
    """No offline test may reach the real `data_cache/tariffs`.

    `test_ebb.py` records this defect from experience: a test file that wrote
    into the real git-ignored cache made whether a test passed depend on
    whether an earlier run had populated it. Four tests here failed exactly
    that way -- a fetcher that refuses was served from the cache the network
    tests had filled, so nothing warned. Redirecting the module's default
    means a test that forgets to pass `cache=` still cannot reach it, rather
    than every test having to remember.

    The network tests are left pointing at the real cache, and fetch with
    `refresh=True` so that they cannot be satisfied by a stale copy either.
    """
    if "network" in request.keywords:
        return
    monkeypatch.setattr(tariffs, "CACHE", tmp_path / "module-default")


@pytest.fixture(scope="module")
def live():
    """One genuinely live fetch per pipeline per run.

    `refresh=True` because the whole point of a pin test is that the
    published tariff still parses today; a cache hit would prove nothing.
    Memoised because the El Paso tariff is a 46MB download and two tests
    read it.
    """
    fetched: dict[str, pd.DataFrame] = {}

    def get(pipeline):
        if pipeline not in fetched:
            fetched[pipeline] = variable_tariffs(pipeline, refresh=True)
        return fetched[pipeline]

    return get


def _as_pdf(text: str) -> bytes:
    """Wrap text in the smallest PDF the extractor will read.

    The real payload is a Flate-compressed content stream of text operators,
    so the fixture is handed over the same way rather than as a bare string:
    a test that skipped the extractor would not notice it breaking.
    """
    escaped = text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
    body = b"BT /F1 10 Tf (" + escaped.encode("latin-1") + b") Tj ET"
    stream = zlib.compress(body)
    return (
        b"%PDF-1.4\n1 0 obj\n<< /Filter /FlateDecode /Length "
        + str(len(stream)).encode()
        + b" >>\nstream\n"
        + stream
        + b"\nendstream\nendobj\n"
    )


# --- the contract with the model -------------------------------------------


def test_an_unreachable_tariff_source_returns_empty_not_an_exception():
    """A tariff is an input to a dispatch LP. A source that raised would
    stop the model rather than degrade it."""
    with pytest.warns(UserWarning, match="skipped"):
        frame = variable_tariffs("el_paso", fetch=_refusing())
    assert list(frame.columns) == list(COLUMNS)
    assert frame.empty


def test_an_empty_frame_carries_no_rows_so_it_cannot_read_as_a_zero_tariff():
    """Zero is the one wrong answer. A free route sorts to the top of the
    merit order, so the absence of a tariff has to be the absence of a row,
    never a row holding 0.0."""
    with pytest.warns(UserWarning, match="skipped"):
        frame = variable_tariffs("el_paso", fetch=_refusing())
    assert len(frame) == 0
    assert netback(frame, {"Texas": 3.0}).empty


def test_a_source_that_fails_is_recorded_in_skipped_with_a_reason():
    with pytest.warns(UserWarning, match="skipped"):
        frame = variable_tariffs("el_paso", fetch=_refusing())
    assert len(frame.attrs["skipped"]) == 1
    key, reason = frame.attrs["skipped"][0]
    assert key == "el_paso"
    assert "connection reset" in reason


def test_nothing_loading_warns_rather_than_passing_silently():
    with pytest.warns(UserWarning, match="could not read"):
        variable_tariffs("transwestern", fetch=_refusing())


def test_a_successful_fetch_records_no_skips(tmp_path):
    frame = variable_tariffs(
        "transwestern", fetch=_serving("transwestern"), cache=tmp_path
    )
    assert frame.attrs["skipped"] == []
    assert not frame.empty


# --- the demand charge must not reach a marginal-cost objective ------------


def test_the_demand_charge_is_not_among_the_objective_columns():
    """The reservation charge is sunk: it is paid whether or not gas flows,
    so it is not part of the cost of flowing."""
    assert "demand_charge_usd_per_dth_day" in COLUMNS
    assert "demand_charge_usd_per_dth_day" not in OBJECTIVE_COLUMNS
    assert "demand_charge_usd_per_dth_day" in SUNK_COLUMNS
    assert not set(OBJECTIVE_COLUMNS) & set(SUNK_COLUMNS)


def test_the_netback_does_not_move_when_the_demand_charge_doubles(tmp_path):
    """The guard that matters. If a future edit folds the reservation charge
    into the objective, this is what fails."""
    frame = variable_tariffs(
        "transwestern", fetch=_serving("transwestern"), cache=tmp_path
    )
    prices = {"West of Thoreau California": 4.0}
    before = netback(frame, prices)
    doubled = frame.copy()
    doubled["demand_charge_usd_per_dth_day"] *= 2
    pd.testing.assert_series_equal(before, netback(doubled, prices))


def test_the_interruptible_ceiling_equals_the_firm_demand_charge_plus_usage(
    tmp_path,
):
    """This identity is why the interruptible *maximum* is not a marginal
    cost. FERC sets the IT ceiling at the 100% load factor firm rate, so the
    ceiling has the sunk reservation charge inside it: on Transwestern's
    East of Thoreau to California path the ITS-1 maximum of $0.4571 is the
    FTS-1 reservation charge of $0.4326 plus its $0.0245 usage rate, to the
    cent. Putting $0.4571 in a dispatch objective charges the demand charge
    twice over -- once as a sunk cost already paid, once as a marginal one."""
    frame = variable_tariffs(
        "transwestern", fetch=_serving("transwestern"), cache=tmp_path
    )
    route = frame.delivery_zone == "West of Thoreau California"
    firm = frame[route & (frame.rate_schedule == "FTS-1")].iloc[0]
    interruptible = frame[route & (frame.rate_schedule == "ITS-1")].iloc[0]
    assert interruptible.usage_max_usd_per_dth == pytest.approx(
        firm.demand_charge_usd_per_dth_day + firm.usage_usd_per_dth
    )


def test_the_variable_rate_is_the_usage_component_not_the_interruptible_ceiling(
    tmp_path,
):
    """`usage_usd_per_dth` is what goes in the objective, and on an
    interruptible schedule that is the minimum, which equals the firm
    commodity rate -- not the ceiling."""
    frame = variable_tariffs(
        "transwestern", fetch=_serving("transwestern"), cache=tmp_path
    )
    row = frame[
        (frame.rate_schedule == "ITS-1")
        & (frame.delivery_zone == "West of Thoreau California")
    ].iloc[0]
    assert row.usage_usd_per_dth == pytest.approx(0.0245)
    assert row.usage_max_usd_per_dth == pytest.approx(0.4571)


def test_an_interruptible_row_has_no_demand_charge_at_all(tmp_path):
    """Interruptible service carries no reservation charge. That is a fact
    about the service, so the column is missing, not zero."""
    frame = variable_tariffs(
        "el_paso", fetch=_serving("el_paso"), cache=tmp_path
    )
    it_rows = frame[frame.rate_schedule == "IT-1"]
    assert not it_rows.empty
    assert it_rows.demand_charge_usd_per_dth_day.isna().all()


# --- parsing El Paso -------------------------------------------------------


def test_the_el_paso_interruptible_zonal_table_is_read_per_delivery_zone():
    frame = _parse(EPNG_DOCUMENT, "el_paso")
    it_rows = frame[frame.rate_schedule == "IT-1"].set_index("delivery_zone")
    assert it_rows.loc["Texas"].usage_usd_per_dth == pytest.approx(0.0077)
    assert it_rows.loc["Texas"].usage_max_usd_per_dth == pytest.approx(0.2293)
    assert it_rows.loc["California"].usage_max_usd_per_dth == pytest.approx(
        0.3241
    )
    assert it_rows.loc["Production Area"].usage_usd_per_dth == pytest.approx(
        0.0029
    )


def test_the_el_paso_firm_pages_give_a_daily_demand_charge_and_a_usage_rate():
    frame = _parse(EPNG_DOCUMENT, "el_paso")
    ft = frame[frame.rate_schedule == "FT-1"].set_index("delivery_zone")
    assert ft.loc["Texas"].demand_charge_usd_per_dth_day == pytest.approx(
        0.2216
    )
    assert ft.loc["Texas"].usage_usd_per_dth == pytest.approx(0.0077)
    assert ft.loc["California"].demand_charge_usd_per_dth_day == pytest.approx(
        0.3145
    )


def test_a_zone_page_missing_from_the_document_is_recorded_not_invented():
    """The fixture holds only the Texas and California firm pages. The other
    four zones must come back absent, with a reason -- an invented zero
    demand charge would make a route look firm and free."""
    frame = _parse(EPNG_DOCUMENT, "el_paso")
    ft_zones = set(frame[frame.rate_schedule == "FT-1"].delivery_zone)
    assert ft_zones == {"Texas", "California"}
    missing = dict(frame.attrs["skipped"])
    assert "el_paso FT-1 Arizona" in missing
    assert "no zone page" in missing["el_paso FT-1 Arizona"]


def test_the_el_paso_fuel_components_sum_to_the_total_retention():
    """Mainline fuel, Permian production area fuel and L&U are separate
    retentions that stack on a Permian-to-market haul. The total is only
    meaningful if it is the sum of what was read, so this checks it is."""
    frame = _parse(EPNG_DOCUMENT, "el_paso")
    parts = frame.attrs["fuel_components"]
    row = frame[
        (frame.rate_schedule == "IT-1") & (frame.delivery_zone == "Texas")
    ].iloc[0]
    assert row.fuel_retention_pct == pytest.approx(
        parts["mainline"] + parts["permian_production_area"] + parts["lost_and_unaccounted"]
    )
    assert parts["mainline"] == pytest.approx(2.08)
    assert parts["permian_production_area"] == pytest.approx(0.19)
    assert parts["lost_and_unaccounted"] == pytest.approx(0.22)


def test_a_haul_that_never_leaves_the_production_area_pays_no_mainline_fuel():
    frame = _parse(EPNG_DOCUMENT, "el_paso")
    inside = frame[
        (frame.rate_schedule == "IT-1")
        & (frame.delivery_zone == "Production Area")
    ].iloc[0]
    parts = frame.attrs["fuel_components"]
    assert inside.fuel_retention_pct == pytest.approx(
        parts["permian_production_area"] + parts["lost_and_unaccounted"]
    )


def test_the_electric_power_cost_is_a_variable_charge_and_is_carried():
    """EPNG bills a volumetric Electric Power Cost per Dth transported. It
    is variable, so it belongs in the objective alongside the usage rate."""
    frame = _parse(EPNG_DOCUMENT, "el_paso")
    assert frame.epc_usd_per_dth.tolist() == pytest.approx(
        [0.0015] * len(frame)
    )
    assert "epc_usd_per_dth" in OBJECTIVE_COLUMNS


def test_fuel_retention_is_a_percentage_not_a_fraction():
    """2.49 means 2.49%, and the column name says so. Read as a fraction it
    would retain 249% of the gas."""
    frame = _parse(EPNG_DOCUMENT, "el_paso")
    assert frame.fuel_retention_pct.max() > 1.0
    assert frame.fuel_retention_pct.max() < 100.0


# --- parsing Transwestern --------------------------------------------------


def test_the_transwestern_interruptible_page_is_read_for_each_delivery_zone():
    frame = _parse(TW_DOCUMENT, "transwestern")
    its = frame[frame.rate_schedule == "ITS-1"].set_index("delivery_zone")
    assert its.loc["West of Thoreau California"].usage_usd_per_dth == (
        pytest.approx(0.0245)
    )
    assert its.loc["West of Thoreau California"].fuel_retention_pct == (
        pytest.approx(2.53)
    )
    assert its.loc["Phoenix"].usage_usd_per_dth == pytest.approx(0.0260)
    assert its.loc["Phoenix"].fuel_retention_pct == pytest.approx(2.63)


def test_transwestern_rows_cover_only_permian_receipts():
    """Transwestern also moves San Juan and Phoenix gas. Those receipts are
    not Permian takeaway and must not become rungs on a Waha merit order."""
    frame = _parse(TW_DOCUMENT, "transwestern")
    assert set(frame.receipt_zone) == {"East of Thoreau"}


def test_a_delivery_zone_label_survives_the_pdfs_broken_word_spacing():
    """The extractor emits "Delivere d to San Juan", so every parser works
    on squashed text. This is the row that proves it."""
    frame = _parse(TW_DOCUMENT, "transwestern")
    its = frame[frame.rate_schedule == "ITS-1"]
    assert "San Juan except to North of Blanco" in set(its.delivery_zone)


def test_the_effective_date_comes_from_the_tariff_index():
    tw = _parse(TW_DOCUMENT, "transwestern")
    assert (tw.effective_date == pd.Timestamp("2023-08-01")).all()
    epng = _parse(EPNG_DOCUMENT, "el_paso")
    service = epng[epng.rate_schedule == "IT-1"]
    assert (service.effective_date == pd.Timestamp("2025-01-01")).all()


# --- loud failure ----------------------------------------------------------


def test_a_layout_change_is_loud_rather_than_a_short_table():
    """A tariff page that stops saying "Usage Rate" has been restructured.
    Yielding the three routes that still parse would quietly shrink the
    merit order instead of saying the source moved."""
    renamed = EPNG_DOCUMENT.replace("ZONAL RATES", "ZONE RATES")
    with pytest.raises(ValueError, match="layout"):
        _parse(renamed, "el_paso")


def test_an_empty_payload_is_loud_too():
    with pytest.raises(ValueError, match="layout"):
        _parse("", "transwestern")


def test_a_document_with_no_rate_rows_at_all_is_loud():
    with pytest.raises(ValueError, match="layout"):
        _parse(TW_INDEX, "transwestern")


# --- the PDF text extractor ------------------------------------------------


def test_the_pdf_text_extractor_reads_a_flate_compressed_content_stream():
    assert "Hello" in _pdf_text(_as_pdf("Hello world"))


def test_the_pdf_text_extractor_unescapes_parentheses_in_literal_strings():
    """Tariff pages are dense with footnote markers like "(9)", and a PDF
    literal string escapes them. Left escaped they break every label match."""
    assert _pdf_text(_as_pdf("Usage Rate (9)")) == "Usage Rate (9)"


def test_the_pdf_text_extractor_returns_empty_for_a_payload_that_is_not_a_pdf():
    """It returns nothing rather than raising; `_parse` is what complains,
    and it complains about the layout, which is the honest diagnosis."""
    assert _pdf_text(b"not a pdf at all") == ""


# --- what is out of scope, and why ----------------------------------------


def test_the_texas_intrastates_are_recorded_as_out_of_scope_with_the_reason():
    """Whistler, Gulf Coast Express, Matterhorn and Permian Highway carry
    most Permian takeaway and publish no tariff at all: they are intrastate,
    so not FERC-jurisdictional, and their rates are negotiated privately.
    Recording that is the difference between "we have no rate" and "the rate
    is zero"."""
    for key in (
        "whistler",
        "gulf_coast_express",
        "matterhorn",
        "permian_highway",
    ):
        assert key in OUT_OF_SCOPE
        assert "FERC" in OUT_OF_SCOPE[key]


def test_an_out_of_scope_pipeline_returns_an_empty_frame_and_says_why():
    frame = variable_tariffs("whistler", fetch=_serving("el_paso"))
    assert frame.empty
    assert list(frame.columns) == list(COLUMNS)
    assert "FERC" in frame.attrs["out_of_scope"]


def test_an_unknown_pipeline_raises():
    with pytest.raises(ValueError, match="unknown pipeline"):
        variable_tariffs("el_paso_natural_gas", fetch=_serving("el_paso"))


def test_both_ferc_jurisdictional_permian_pipelines_are_in_scope():
    assert set(PIPELINES) == {"el_paso", "transwestern"}


# --- the cache -------------------------------------------------------------


def test_the_cache_key_names_the_pipeline_the_schedule_and_the_date():
    """Keyed on any two of the three, a re-filed rate or a second schedule
    would read the wrong payload back."""
    day = datetime.date(2025, 1, 1)
    paths = {
        _cache_path("el_paso", "IT-1", day),
        _cache_path("el_paso", "FT-1", day),
        _cache_path("transwestern", "IT-1", day),
        _cache_path("el_paso", "IT-1", datetime.date(2026, 1, 1)),
    }
    assert len(paths) == 4


def test_the_cache_lives_under_a_gitignored_path():
    """Tariff PDFs are 46MB. They are re-fetchable, so a committed copy
    would only be a stale one."""
    assert "data_cache" in REAL_CACHE.parts
    assert REAL_CACHE.name == "tariffs"
    ignores = [
        parent / ".gitignore"
        for parent in REAL_CACHE.parents
        if (parent / ".gitignore").exists()
    ]
    assert any("data_cache/" in path.read_text() for path in ignores)


def test_the_cache_root_is_injectable_so_tests_do_not_share_one(tmp_path):
    calls = {"n": 0}

    def counting(url):
        calls["n"] += 1
        return _as_pdf(TW_DOCUMENT)

    for _ in range(2):
        variable_tariffs("transwestern", fetch=counting, cache=tmp_path)
    assert calls["n"] == 1, "the second call should have been served from cache"
    assert REAL_CACHE != tmp_path


def test_a_refresh_goes_back_to_the_source(tmp_path):
    calls = {"n": 0}

    def counting(url):
        calls["n"] += 1
        return _as_pdf(TW_DOCUMENT)

    variable_tariffs("transwestern", fetch=counting, cache=tmp_path)
    variable_tariffs("transwestern", fetch=counting, cache=tmp_path, refresh=True)
    assert calls["n"] == 2


def test_the_cached_rows_round_trip_without_changing_a_rate(tmp_path):
    fresh = variable_tariffs(
        "transwestern", fetch=_serving("transwestern"), cache=tmp_path
    )
    cached = variable_tariffs("transwestern", fetch=_refusing(), cache=tmp_path)
    pd.testing.assert_frame_equal(
        fresh.sort_values(list(COLUMNS[:4])).reset_index(drop=True),
        cached.sort_values(list(COLUMNS[:4])).reset_index(drop=True),
    )


# --- the netback ----------------------------------------------------------


def test_the_netback_is_the_destination_price_less_fuel_and_the_usage_rate(
    tmp_path,
):
    frame = variable_tariffs(
        "transwestern", fetch=_serving("transwestern"), cache=tmp_path
    )
    out = netback(frame, {"West of Thoreau California": 4.0})
    row = frame[
        (frame.rate_schedule == "ITS-1")
        & (frame.delivery_zone == "West of Thoreau California")
    ].iloc[0]
    expected = 4.0 * (1 - 2.53 / 100) - 0.0245 - 0.0
    assert out.loc[("transwestern", "ITS-1", "West of Thoreau California")] == (
        pytest.approx(expected)
    )
    assert row.fuel_retention_pct == pytest.approx(2.53)


def test_a_route_with_no_destination_price_is_dropped_not_priced_at_zero(
    tmp_path,
):
    """A missing destination price is a missing netback. Treated as zero the
    route would look like the cheapest disposal available."""
    frame = variable_tariffs(
        "transwestern", fetch=_serving("transwestern"), cache=tmp_path
    )
    out = netback(frame, {"Phoenix": 3.5})
    assert set(out.index.get_level_values("delivery_zone")) == {"Phoenix"}


# --- the inference fallback ------------------------------------------------
#
# Synthetic input throughout: this repo does not yet hold destination prices
# for any of these zones, so the estimator is tested for its arithmetic and
# its handling of congestion, not against a realised tariff.


def _months(n):
    return pd.date_range("2024-01-01", periods=n, freq="MS")


def test_the_implied_tariff_is_the_spread_during_slack_months():
    """When a route has spare capacity, arbitrage pins the Waha price at the
    destination price less the variable tariff, so the spread *is* the
    tariff. This is the only route to an intrastate rate."""
    idx = _months(6)
    destination = pd.Series(4.0, index=idx)
    waha = pd.Series(4.0 - 0.75, index=idx)
    utilisation = pd.Series(0.6, index=idx)
    out = implied_variable_tariff(waha, destination, utilisation)
    assert out.usd_per_dth == pytest.approx(0.75)


def test_the_implied_tariff_ignores_congested_months():
    """A congested month's spread is the shadow price of the constraint, not
    the tariff. Including it is the whole reason the estimate needs slack."""
    idx = _months(6)
    destination = pd.Series(4.0, index=idx)
    waha = pd.Series([3.25, 3.25, 3.25, 0.5, 0.2, -0.3], index=idx)
    utilisation = pd.Series([0.6, 0.6, 0.6, 0.99, 0.99, 1.0], index=idx)
    out = implied_variable_tariff(waha, destination, utilisation)
    assert out.usd_per_dth == pytest.approx(0.75)
    assert out.n_slack == 3
    assert out.n_total == 6


def test_the_implied_tariff_uses_the_median_so_one_odd_month_does_not_move_it():
    """A monthly index average is a noisy thing and one mislabelled slack
    month should not set a route's rung on the merit order."""
    idx = _months(5)
    destination = pd.Series(4.0, index=idx)
    waha = pd.Series([3.25, 3.25, 3.25, 3.25, -6.0], index=idx)
    utilisation = pd.Series(0.5, index=idx)
    out = implied_variable_tariff(waha, destination, utilisation)
    assert out.usd_per_dth == pytest.approx(0.75)


def test_the_implied_tariff_reports_the_spread_dispersion_it_saw():
    """A wide spread across slack months means the identification failed,
    and a point estimate alone would hide that."""
    idx = _months(4)
    destination = pd.Series(4.0, index=idx)
    waha = pd.Series([3.0, 3.5, 3.0, 3.5], index=idx)
    utilisation = pd.Series(0.5, index=idx)
    out = implied_variable_tariff(waha, destination, utilisation)
    assert out.spread_sd > 0.2


def test_the_implied_tariff_is_nan_rather_than_zero_when_nothing_is_slack():
    """Same rule as an empty frame: no estimate is not a free route."""
    idx = _months(4)
    destination = pd.Series(4.0, index=idx)
    waha = pd.Series(1.0, index=idx)
    utilisation = pd.Series(1.0, index=idx)
    with pytest.warns(UserWarning, match="no slack"):
        out = implied_variable_tariff(waha, destination, utilisation)
    assert np.isnan(out.usd_per_dth)
    assert out.n_slack == 0


def test_the_implied_tariff_only_uses_months_present_in_all_three_inputs():
    """Utilisation comes from a capacity series and prices from a terminal
    pull. Reindexing one onto the other would silently pair a month's price
    with another month's utilisation."""
    destination = pd.Series(4.0, index=_months(6))
    waha = pd.Series(3.25, index=_months(4))
    utilisation = pd.Series(0.5, index=_months(3))
    out = implied_variable_tariff(waha, destination, utilisation)
    assert out.n_total == 3
    assert out.n_slack == 3


def test_an_implausible_slack_threshold_raises():
    """A programming error, not a data problem, so it is loud."""
    idx = _months(3)
    series = pd.Series(1.0, index=idx)
    with pytest.raises(ValueError, match="slack_threshold"):
        implied_variable_tariff(series, series, series, slack_threshold=1.5)


def test_the_implied_tariff_says_it_is_an_inference_not_a_published_rate():
    idx = _months(3)
    destination = pd.Series(4.0, index=idx)
    waha = pd.Series(3.25, index=idx)
    out = implied_variable_tariff(waha, destination, pd.Series(0.5, index=idx))
    assert "inferred" in out.basis


# --- the live tariffs ------------------------------------------------------


@pytest.mark.network
def test_the_real_el_paso_tariff_still_publishes_an_interruptible_zonal_table(live):
    """Pinned so a re-filed tariff or a moved PDF surfaces here rather than
    as a shifted merit order."""
    frame = live("el_paso")
    it_rows = frame[frame.rate_schedule == "IT-1"]
    assert not it_rows.empty
    assert it_rows.usage_usd_per_dth.between(0.0, 1.0).all()
    assert it_rows.fuel_retention_pct.between(0.0, 25.0).all()


@pytest.mark.network
def test_the_real_transwestern_tariff_still_publishes_its_permian_rates(live):
    frame = live("transwestern")
    its = frame[frame.rate_schedule == "ITS-1"]
    assert not its.empty
    assert set(its.receipt_zone) == {"East of Thoreau"}
    assert its.usage_usd_per_dth.between(0.0, 1.0).all()


@pytest.mark.network
@pytest.mark.parametrize(
    "pipeline, firm, interruptible",
    [("el_paso", "FT-1", "IT-1"), ("transwestern", "FTS-1", "ITS-1")],
)
def test_every_live_route_reproduces_the_hundred_percent_load_factor_identity(
    pipeline, firm, interruptible, live
):
    """The strongest check available on a parse this module cannot otherwise
    verify. FERC caps an interruptible rate at the firm rate at 100% load
    factor, so for every delivery zone the interruptible maximum must be the
    firm demand charge plus the firm usage rate -- two numbers read off
    different pages of the tariff, by different regexes. If either parse
    drifts onto the wrong column the identity breaks, and it breaks here
    instead of in a merit order."""
    frame = live(pipeline)
    firm_rows = frame[frame.rate_schedule == firm].set_index("delivery_zone")
    it_rows = frame[frame.rate_schedule == interruptible].set_index(
        "delivery_zone"
    )
    shared = firm_rows.index.intersection(it_rows.index)
    assert len(shared) >= 4, f"only {len(shared)} comparable zones"
    for zone in shared:
        assert it_rows.loc[zone].usage_max_usd_per_dth == pytest.approx(
            firm_rows.loc[zone].demand_charge_usd_per_dth_day
            + firm_rows.loc[zone].usage_usd_per_dth,
            abs=1e-4,
        ), zone
