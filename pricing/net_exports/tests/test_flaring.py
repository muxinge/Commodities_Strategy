"""Tests for the Texas RRC flaring source.

Flaring is the second-to-last rung of the disposal merit order, so this
module answers "where is the market sitting on the stack?". It is an
exploratory input: the Waha model must run without it, so nothing here may
raise into a forecast. Network access is injected, so these tests never touch
the RRC; the two that do are marked `network`.

The offline fixture is the **real** May 2025 report. `_TABLE_4` and
`_TABLE_5` are the actual text runs extracted from
`rrc.texas.gov/media/4gakxzvg/ms-may.pdf`, with their real coordinates and
font sizes, and `_pdf` re-emits them in the operator form the live PDF uses.
Keeping the real geometry is the point: the live report breaks a row across
two runs at the page edge, so `320,` and `181` arrive as separate strings, and
a parser that joins runs naively reads 320 and 181 as two numbers. That is
the defect the character-column reconstruction exists to prevent, and a
hand-rounded fixture would not exercise it.
"""
import datetime
import zlib

import pandas as pd
import pytest

from flaring import (
    COLUMNS,
    MONTHLY_SUMMARY_INDEX,
    PERMIAN_DISTRICTS,
    SUSPENDED_AFTER,
    UNREACHABLE,
    _index,
    _parse,
    monthly_flaring,
    permian_flaring,
)

# --- the real May 2025 report, as text runs (x, y, font size, text) ---------

_TABLE_4 = [
    (358.92, 527.98, 11.04, 'TABLE  4'),
    (229.99, 514.51, 11.04, 'GAS WELL GAS PRODUCTION AND INITIAL DISPOSITION'),
    (358.92, 501.07, 11.04, 'MAY'),
    (385.56, 501.07, 11.04, '202'),
    (405.24, 501.07, 11.04, '5'),
    (86.42, 480.19, 7.92, '_____________________________________________________________________________________________________________________________'),
    (686.62, 480.19, 7.92, '___'),
    (331.3, 470.35, 7.92, 'FUEL'),
    (211.27, 460.73, 7.92, 'GAS WELL   EXTRACTION   SYSTEM               '),
    (619.39, 460.73, 7.92, 'CARBON     VENTED'),
    (86.42, 450.89, 7.92, 'RRC    FIELDS   WELLS        GAS        LOSS      & LEASE               PRESSURE     TRANSMISSION  PROCESSING  BLACK        O'),
    (686.62, 450.89, 7.92, 'R'),
    (86.42, 441.05, 7.92, 'DIST  PRODUCED PRODUCED   PRODUCED     (LEASE)      USE       GAS LIFT '),
    (427.34, 441.05, 7.92, 'MAINTENANCE      LINES        PLANTS    PLANTS     FLARED'),
    (86.42, 431.21, 7.92, '_____________________________________________________________________________________________________________________________'),
    (686.62, 431.21, 7.92, '___'),
    (86.42, 411.77, 7.92, '01         89    6,619   82,088,014   4,241,554   2,741,710      3,925           0    13,965,207   60,815,437       0    320,'),
    (686.62, 411.77, 7.92, '181'),
    (86.42, 401.9, 7.92, '02        325    3,364   40,760,842   4,768,382   1,283,427     12,115           0     2,018,104   32,638,775       0     40,'),
    (686.62, 401.9, 7.92, '039'),
    (86.42, 392.06, 7.92, '03        300    1,729   11,482,243     658,832     524,573      4,810           0     8,947,129    1,335,987       0     10,'),
    (686.62, 392.06, 7.92, '91'),
    (696.22, 392.06, 7.92, '2'),
    (86.42, 382.46, 7.92, '04        669    9,102   53,941,190     217,806   1,509,079      2,102           0    11,731,555   40,462,981       0     17,'),
    (686.62, 382.46, 7.92, '667'),
    (86.42, 372.62, 7.92, '05        142    5,185   21,634,823       8,756     236,048      5,801           0    20,463,120      652,530       0    268,'),
    (686.62, 372.62, 7.92, '568'),
    (86.42, 362.78, 7.92, '06        362   10,846  117,880,792     324,147   1,278,901    156,651           0    97,358,446   18,761,197       0      1,'),
    (686.62, 362.78, 7.92, '450'),
    (86.42, 352.94, 7.92, '7B        550    2,242      885,764       5,876       6,660          0           0       435,239      435,108       0      '),
    (677.02, 352.94, 7.92, '2,881'),
    (86.42, 343.32, 7.92, '7C        238    5,751    3,516,619      47,518     166,876      2,667           0       836,801    2,455,274       0      7,'),
    (686.62, 343.32, 7.92, '483'),
    (86.42, 333.48, 7.92, '08        247    6,538  169,075,818  17,780,852   2,195,685    227,136           0    42,949,769  105,151,145       0    '),
    (667.42, 333.48, 7.92, '771,231'),
    (86.42, 323.64, 7.92, '8A         13       81      136,247         903       3,567          0           0        34,774       96,862       0        '),
    (686.62, 323.64, 7.92, '141'),
    (86.42, 313.8, 7.92, '09        275   15,315   64,022,885     100,135   1,602,308     20,183           0    55,960,160    6,337,197       0  '),
    (677.02, 313.8, 7.92, '2,902'),
    (86.42, 304.2, 7.92, '10        424    9,813   16,028,322     264,557     478,241          0           0    12,089,081    3,196,443       0        '),
    (696.22, 304.2, 7.92, '0'),
    (86.42, 294.36, 7.92, '_____________________________________________________________________________________________________________________'),
    (648.19, 294.36, 7.92, '___________'),
    (124.85, 284.5, 7.92, '3,634   76,585  581,453,559  28,419,318  12,027,075    435,390           0   266,789,385  272,338,936       0  1,443,455'),
    (86.42, 274.66, 7.92, '_____________________________________________________________________________________________________________________________'),
    (686.62, 274.66, 7.92, '___'),
]

_TABLE_5 = [
    (362.52, 527.98, 11.04, 'TABLE  5'),
    (227.11, 514.51, 11.04, 'CASINGHEAD GAS PRODUCTION AND INITIAL DISPOSITION'),
    (362.52, 501.07, 11.04, 'MAY 2'),
    (395.64, 501.07, 11.04, '02'),
    (408.84, 501.07, 11.04, '5'),
    (129.65, 482.35, 6.96, '_____________________________________________________________________________________________________________________________'),
    (654.67, 482.35, 6.96, '____'),
    (587.47, 473.95, 6.96, 'CARBON    VENTED'),
    (129.65, 465.29, 6.96, 'RRC   WELLS   CASINGHEAD GAS                            FUEL SYSTEM   PRESSURE    TRANSMISSION  PROCESSING   BLACK       OR'),
    (129.65, 456.65, 6.96, 'DIST PRODUCED    PRODUCED       GAS LIFT       TOTAL    & LEASE USE  MAINTENANCE     LINES        PLANTS     PLANTS    FLARED'),
    (129.65, 448.25, 6.96, '______'),
    (154.85, 448.25, 6.96, '___________________________________________________________________________________________________________________________'),
    (129.65, 430.97, 6.96, '01     18,285    21,006,602    11,144,016    32,150,618  2,603,339            0    16,202,069   12,498,662       0    846,548'),
    (129.65, 422.57, 6.96, '02      6,402    21,613,260     2,237,629    23,850,889  2,114,984            0     2,749,951   18,728,243       0    257,711'),
    (129.65, 413.93, 6.96, '03      4,914     2,395,343       158,275     2,553,618    292,130            0     1,911,446      297,544       0     52,498'),
    (129.65, 405.26, 6.96, '04  '),
    (171.65, 405.26, 6.96, '738       100,642         2,102       102,744     12,336            0        52,480       36,922       0      1,006'),
    (129.65, 396.86, 6.96, '05        995       112,689        81,550       194,239     29,776            0        99,567       57,345       0      7,551'),
    (129.65, 388.22, 6.96, '06      '),
    (163.25, 388.22, 6.96, '2,270     3,807,394     1,381,573     5,188,967    157,427            0     4,769,007      181,337       0     81,196'),
    (129.65, 379.58, 6.96, '6E      4,226        94,746             0        94,746          0            0        92,734        2,012       0          0'),
    (129.65, 371.18, 6.96, '7B      6,00'),
    (180.05, 371.18, 6.96, '1       806,400             0       806,400      9,052            0       518,806      260,751       0     17,791'),
    (129.65, 362.54, 6.96, '7C     12,863    91,357,837     2,018,916    93,376,753  2,323,161            0    28,109,836   61,067,855       0  1,875,901'),
    (129.65, 353.9, 6.96, '08     49,877   '),
    (196.87, 353.9, 6.96, '274,812,941    13,282,959   288,095,900  6,700,932            0   110,110,945  166,063,008       0  5,221,015'),
    (129.65, 345.48, 6.96, '8A     17,560    11,410,683             0    11,410,683    136,398            0     9,346,383    1,247,537       0    680,365'),
    (129.65, 336.84, 6.96, '09     12,733     1,'),
    (213.67, 336.84, 6.96, '463,742        20,183     1,483,925     75,277            0       594,686      812,831       0      1,131'),
    (129.65, 328.2, 6.96, '10      7,220     3,478,654     2,094,343     5,572,997    174,991            0     4,608,367      785,015       0      4,624'),
    (129.65, 319.8, 6.96, '________________________'),
    (230.47, 319.8, 6.96, '_________________________________________________________________________________________________________'),
    (129.65, 311.16, 6.96, 'TOTAL 144,084   432,460,933    32,421,546   464,882,479 14,629,803            0   179,166,277  262,039,062       0  9,047,337'),
    (129.65, 302.52, 6.96, '_____________________________________________________________________________________________________________________________'),
    (654.67, 302.52, 6.96, '____'),
]


def _escape(text: str) -> str:
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def _content(runs) -> bytes:
    """One page's content stream, in the live report's operator form."""
    out = []
    for x, y, size, text in runs:
        out.append(
            "q\n0.000011802 0 792 612 re\nW* n\nBT\n"
            f"/F1 {size} Tf\n1 0 0 1 {x} {y} Tm\n0 g\n0 G\n"
            f"[({_escape(text)})] TJ\nET\nQ\n"
        )
    return zlib.compress("".join(out).encode("latin-1"))


def _pdf(*pages) -> bytes:
    """A minimal but valid PDF carrying each page's runs."""
    page_ids = [4 + 2 * i for i in range(len(pages))]
    kids = " ".join(f"{i} 0 R" for i in page_ids)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    for ident, runs in zip(page_ids, pages):
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 792 612] /Resources "
            f"<< /Font << /F1 3 0 R >> >> /Contents {ident + 1} 0 R >>".encode()
        )
        body = _content(runs)
        objects.append(
            f"<< /Length {len(body)} /Filter /FlateDecode >>\nstream\n".encode()
            + body
            + b"\nendstream"
        )
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n"
        f"{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


MAY_2025 = _pdf(_TABLE_4, _TABLE_5)
MAY = datetime.date(2025, 5, 1)

# A trimmed copy of the real index page: the 2025 table, in which July
# onwards are plain cells with no link, and the R-3 migration notice that
# says why.
INDEX_HTML = """
<h1>Monthly Summary of Texas Natural Gas</h1>
<p>The R-3 system, from which much of the data for the reports on this page
is obtained, is being migrated to a new system. Due to this migration,
<em>Monthly Summary of Texas Natural Gas</em> reports past June 2025 will be
unavailable for a period of time until R-3 data is fully migrated.</p>
<table><tbody>
<tr><td>December 2025</td><td>November 2025</td><td>October 2025</td></tr>
<tr><td>September 2025</td><td>August 2025</td><td>July 2025</td></tr>
<tr><td><a href="/media/amhbq2vr/ms-jun.pdf">June 2025</a></td>
    <td><a href="/media/4gakxzvg/ms-may.pdf">May 2025</a></td>
    <td><a href="/media/i3xicay1/ms-apr.pdf">April 2025</a></td></tr>
<tr><td><a href="/media/v5bbbh24/ms-dec.pdf">December 2024</a></td>
    <td><a href="/media/wfvhfxy0/ms-nov.pdf">November 2024</a></td>
    <td><a href="/media/cujbekk0/ms-oct.pdf">October 2024</a></td></tr>
</tbody></table>
""".encode()


def _serving(index=INDEX_HTML, report=MAY_2025):
    """A fetcher that answers the index with HTML and anything else with a
    report, which is how the two-step fetch actually behaves."""
    def fetch(url):
        return index if url == MONTHLY_SUMMARY_INDEX else report
    return fetch


def _report_for(month: datetime.date) -> bytes:
    """The fixture report, relabelled for another month.

    A fetcher standing in for several months has to relabel, because the
    parser checks the month printed inside the PDF rather than trusting the
    index's label -- the RRC's own "June 2025" link being a duplicate of
    June 2024 is why.
    """
    stamp = month.strftime("%B %Y").upper()

    def relabel(runs):
        title_y = 501.07
        x, _, size, _ = min(
            (run for run in runs if run[1] == title_y), key=lambda run: run[0]
        )
        return [(x, title_y, size, stamp)] + [
            run for run in runs if run[1] != title_y
        ]

    return _pdf(relabel(_TABLE_4), relabel(_TABLE_5))


def _serving_each_month():
    """A fetcher that answers every listed month with a report labelled for
    that month, which is what the live index does."""
    by_url = {
        url: _report_for(month)
        for month, url in _index(fetch=_serving()).items()
    }

    def fetch(url):
        return INDEX_HTML if url == MONTHLY_SUMMARY_INDEX else by_url[url]
    return fetch


def _refusing(exc=OSError("connection reset")):
    def fetch(url):
        raise exc
    return fetch


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path, monkeypatch):
    """No test may read or write the real `data_cache/`.

    `test_ebb.py` did, and so whether a test passed depended on whether an
    earlier run had already populated the cache -- a fetch that should have
    been counted was served from disk instead.
    """
    import flaring

    monkeypatch.setattr(flaring, "CACHE", tmp_path / "rrc_cache")


# --- what the RRC actually publishes --------------------------------------


def test_the_permian_is_districts_7c_8_and_8a():
    assert PERMIAN_DISTRICTS == ("7C", "08", "8A")


def test_the_rule_32_exception_query_is_recorded_as_unreachable_not_silently_empty():
    """SWR 32 exceptions are the *ceiling* -- how much gas may legally be
    flared. That is the number the disposal LP wants for its constraint, and
    it is behind a JSF form with no addressable URL. Returning nothing
    without saying so would read as "no permits", which is the opposite of
    what we know."""
    assert "swr32_exceptions" in UNREACHABLE
    reason = UNREACHABLE["swr32_exceptions"]
    assert "ViewState" in reason
    assert "ceiling" in reason or "authorised" in reason


def test_the_pending_lease_dataset_is_recorded_as_unreachable_with_its_reason():
    """The only RRC dataset carrying per-well flare and vent volumes to date
    is behind the same kind of form."""
    assert "pr_pending_lease" in UNREACHABLE
    assert "ViewState" in UNREACHABLE["pr_pending_lease"]


def test_the_suspension_of_the_monthly_summary_is_recorded_with_its_boundary():
    """The RRC says in print that reports past June 2025 are unavailable
    while the R-3 system is migrated. A caller asking for 2026 must be told
    that, not handed an empty frame."""
    assert SUSPENDED_AFTER == datetime.date(2025, 6, 1)


# --- the index -------------------------------------------------------------


def test_the_index_maps_a_month_to_its_media_url():
    """The report URLs are random CMS slugs, so the only way to a month's
    PDF is to read the index and follow the label."""
    index = _index(fetch=_serving())
    assert index[MAY].endswith("/media/4gakxzvg/ms-may.pdf")
    assert index[MAY].startswith("https://")


def test_a_month_listed_without_a_link_is_simply_absent_from_the_index():
    """July to December 2025 are plain table cells. They are listed but not
    published, and an index that invented a URL for them would 404 every
    month instead of saying "not published"."""
    index = _index(fetch=_serving())
    assert datetime.date(2025, 7, 1) not in index
    assert datetime.date(2024, 12, 1) in index


# --- parsing ---------------------------------------------------------------


def test_the_permian_flared_volumes_are_read_from_tables_4_and_5():
    """Table 4 is gas-well gas, Table 5 is casinghead. Casinghead is the
    associated gas that arrives whether anyone wants it, so it is the one
    the disposal stack is about -- but both are flaring and both are read."""
    frame = _parse(MAY_2025, MAY)
    gas_well = frame.set_index(["district", "gas_source"]).flared_mcf
    assert gas_well[("08", "casinghead")] == 5_221_015
    assert gas_well[("08", "gas_well_gas")] == 771_231
    assert gas_well[("7C", "casinghead")] == 1_875_901
    assert gas_well[("8A", "casinghead")] == 680_365


def test_a_number_split_across_two_runs_is_read_as_one_number():
    """The live report breaks district 01's flared volume at the page edge
    into `320,` and `181`. Joining runs with a space reads that as 320 and
    181; joining them with nothing when a neighbouring column is wide reads
    two columns as one. Only rebuilding the character columns gets 320,181."""
    frame = _parse(MAY_2025, MAY)
    row = frame.set_index(["district", "gas_source"]).flared_mcf
    assert row[("01", "gas_well_gas")] == 320_181


def test_a_new_text_object_resets_the_position_so_offsets_do_not_accumulate():
    """`BT` resets the text matrix, and three of the 2024 reports position
    every row with `Td` alone. Carrying x across `BT` ran them past 15,000
    on a 792-point page, which fused every column into one token and lost
    three months of the series."""
    from flaring import _runs

    stream = (
        b"BT\n/F1 10 Tf\n100 500 Td\n(ALPHA) Tj\nET\n"
        b"BT\n/F1 10 Tf\n100 480 Td\n(BETA) Tj\nET\n"
    )
    placed = {text: x for _, x, _, text in _runs(stream)}
    assert placed["ALPHA"] == placed["BETA"] == 100


def test_a_column_separated_only_by_a_displacement_is_not_fused_with_its_neighbour():
    """February 2024 spaces its columns entirely with `TJ` displacements and
    emits no space characters at all, so the carbon-black zero and the
    flared volume arrive as `0186,982` unless the displacement is counted."""
    from flaring import _text

    stream = b"BT\n/F1 10 Tf\n60 500 Td\n[(0)-6000(186,982)] TJ\nET\n"
    assert _text(stream).split() == ["0", "186,982"]


def test_a_title_with_no_space_before_the_year_still_names_its_month():
    """February 2024's Table 5 is titled `FEBRUARY2024`. The month name and
    a four-digit year are still both required; only the gap is optional."""
    def relabel(runs):
        title_y = 501.07
        x, _, size, _ = min(
            (run for run in runs if run[1] == title_y), key=lambda run: run[0]
        )
        return [(x, title_y, size, "MAY2025")] + [
            run for run in runs if run[1] != title_y
        ]

    frame = _parse(_pdf(relabel(_TABLE_4), relabel(_TABLE_5)), MAY)
    assert frame.set_index(["district", "gas_source"]).flared_mcf[
        ("08", "casinghead")
    ] == 5_221_015


def test_the_district_rows_must_sum_to_the_printed_total():
    """Every column in these tables is footed. The flared column is the
    rightmost, so a layout shift moves it silently -- the parse would return
    the carbon-black column, which is identically zero, and read as "nothing
    was flared". Checking the districts against the report's own total is
    what makes that impossible."""
    frame = _parse(MAY_2025, MAY)
    totals = frame.groupby("gas_source").flared_mcf.sum()
    assert totals["gas_well_gas"] == 1_443_455
    assert totals["casinghead"] == 9_047_337


def test_a_total_that_does_not_foot_is_loud_rather_than_a_quiet_wrong_number():
    broken = _pdf(
        [(x, y, s, t.replace("1,443,455", "9,999,999")) for x, y, s, t in _TABLE_4],
        _TABLE_5,
    )
    with pytest.raises(ValueError, match="does not foot"):
        _parse(broken, MAY)


def test_a_missing_vented_or_flared_column_is_loud():
    """A report that stops carrying the column must fail where it is
    obvious, not yield a short panel that reads as a quiet month."""
    renamed = _pdf(
        [(x, y, s, t.replace("FLARED", "BURNED")) for x, y, s, t in _TABLE_4],
        _TABLE_5,
    )
    with pytest.raises(ValueError, match="layout"):
        _parse(renamed, MAY)


def test_an_empty_payload_is_loud_too():
    with pytest.raises(ValueError, match="layout"):
        _parse(b"", MAY)


def test_a_report_for_a_different_month_than_requested_is_refused():
    """The RRC's own index links its "June 2025" cell to a byte-identical
    copy of the June 2024 report. The label is not evidence; the month
    printed inside the PDF is, and a mismatch must not be filed under the
    month that was asked for."""
    with pytest.raises(ValueError, match="month"):
        _parse(MAY_2025, datetime.date(2025, 6, 1))


def test_volumes_are_converted_from_monthly_mcf_to_bcf_per_day():
    """The report totals a calendar month in Mcf; the model speaks Bcf/d,
    and a 28-day February is not a 31-day May."""
    frame = _parse(MAY_2025, MAY).set_index(["district", "gas_source"])
    assert frame.flared_bcf_d[("08", "casinghead")] == pytest.approx(
        5_221_015 / 1e6 / 31
    )


def test_every_district_the_report_prints_is_parsed():
    frame = _parse(MAY_2025, MAY)
    assert set(frame[frame.gas_source == "casinghead"].district) == {
        "01", "02", "03", "04", "05", "06", "6E", "7B", "7C", "08", "8A",
        "09", "10",
    }


# --- the contract with the model ------------------------------------------


def test_the_frame_has_the_declared_columns_even_when_nothing_loads():
    with pytest.warns(UserWarning, match="skipped"):
        frame = monthly_flaring(MAY, MAY, fetch=_refusing())
    assert list(frame.columns) == list(COLUMNS)
    assert frame.empty


def test_an_unreachable_index_returns_empty_rather_than_raising():
    """The Waha model must run without this source. A scraper that raised
    would turn an exploratory input into a load-bearing one."""
    with pytest.warns(UserWarning, match="skipped"):
        frame = monthly_flaring(MAY, MAY, fetch=_refusing())
    assert frame.attrs["skipped"]


def test_one_bad_month_does_not_lose_the_months_that_loaded():
    """One reset connection must not discard the months that did load."""
    serving = _serving_each_month()
    calls = {"n": 0}

    def flaky(url):
        if url == MONTHLY_SUMMARY_INDEX:
            return INDEX_HTML
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("reset")
        return serving(url)

    frame = monthly_flaring(
        datetime.date(2024, 10, 1), datetime.date(2024, 12, 1), fetch=flaky
    )
    assert len(frame.attrs["skipped"]) == 1
    assert frame.month.nunique() == 2


def test_every_month_failing_warns_rather_than_reading_as_no_flaring():
    """An empty frame must never be mistakable for "nothing was flared"."""
    with pytest.warns(UserWarning, match="could not"):
        monthly_flaring(MAY, MAY, fetch=_refusing())


def test_a_successful_fetch_records_no_skips():
    frame = monthly_flaring(MAY, MAY, fetch=_serving())
    assert frame.attrs["skipped"] == []


def test_a_month_the_rrc_has_suspended_is_skipped_with_the_published_reason():
    """Asking for a 2026 month must come back saying the series is suspended
    for the R-3 migration, not merely that a URL was missing."""
    with pytest.warns(UserWarning, match="could not"):
        frame = monthly_flaring(
            datetime.date(2026, 1, 1), datetime.date(2026, 1, 1), fetch=_serving()
        )
    assert frame.empty
    (month, reason), = frame.attrs["skipped"]
    assert month == datetime.date(2026, 1, 1)
    assert "R-3" in reason


def test_only_the_requested_districts_survive():
    frame = monthly_flaring(MAY, MAY, fetch=_serving())
    assert set(frame.district) == set(PERMIAN_DISTRICTS)


def test_the_unreachable_sources_are_carried_on_the_frame():
    """A caller holding the realised series needs to know the ceiling is
    missing, and the frame is the only thing it holds."""
    frame = monthly_flaring(MAY, MAY, fetch=_serving())
    assert set(frame.attrs["unreachable"]) == set(UNREACHABLE)


# --- the series the disposal stack wants ----------------------------------


def test_permian_flaring_sums_both_gas_sources_across_the_three_districts():
    frame = monthly_flaring(MAY, MAY, fetch=_serving())
    series = permian_flaring(frame)
    expected = (
        771_231 + 7_483 + 141 + 5_221_015 + 1_875_901 + 680_365
    ) / 1e6 / 31
    assert series.loc[pd.Timestamp(MAY)] == pytest.approx(expected)


def test_permian_flaring_of_an_empty_frame_is_an_empty_series_not_a_zero():
    """A zero would say the Permian flared nothing. It did not; we could not
    read the report."""
    with pytest.warns(UserWarning):
        frame = monthly_flaring(MAY, MAY, fetch=_refusing())
    assert permian_flaring(frame).empty


# --- the cache ------------------------------------------------------------


def test_the_cache_key_names_the_source_not_only_the_period():
    """Keyed on the month alone, a second RRC source added later would read
    the monthly summary's payloads -- the cross-contamination ebb.py was
    fixed for."""
    from flaring import _cache_path

    a = _cache_path("monthly_summary", MAY)
    b = _cache_path("pr_pending_lease", MAY)
    assert a != b


def test_the_cache_root_is_injectable_so_tests_do_not_share_one(tmp_path):
    import flaring

    calls = {"n": 0}

    def counting(url):
        if url == MONTHLY_SUMMARY_INDEX:
            return INDEX_HTML
        calls["n"] += 1
        return MAY_2025

    for _ in range(2):
        monthly_flaring(MAY, MAY, fetch=counting, cache=tmp_path)
    assert calls["n"] == 1, "the second call should have been served from cache"
    assert flaring.CACHE != tmp_path


# --- the live source ------------------------------------------------------


@pytest.mark.network
def test_the_live_index_still_lists_the_monthly_summary_reports():
    index = _index()
    assert index[MAY].endswith(".pdf")
    assert datetime.date(2024, 12, 1) in index


@pytest.mark.network
def test_the_live_report_still_parses_and_its_districts_still_foot():
    """Pinned so a layout change surfaces here rather than in a forecast."""
    frame = monthly_flaring(MAY, MAY)
    assert frame.attrs["skipped"] == []
    assert permian_flaring(frame).loc[pd.Timestamp(MAY)] > 0.1
