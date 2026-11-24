"""Planned-maintenance notices — the dated half of the outage picture.

`ebb.py` reads what a pipeline *can* carry on a gas day that has already
happened. This module reads what a pipeline has *told the market* it will not
be able to carry, which is the other half: notices are posted days to weeks
ahead, carry a magnitude in Dth/d, and reach back years, where the bulletin
boards reach back months and only for Transwestern.

**What the two sources give, probed 2026-11-22:**

*El Paso Natural Gas* (Kinder Morgan ``pipeline2``) posts a per-gas-day
**Maintenance Calendar** inside the body of each maintenance notice. The
notice list is a plain GET at ``Notices.aspx?type=P&code=EPNG`` and a body is
a plain GET at ``NoticeDetail.aspx?code=EPNG&notc_nbr=<N>``, so unlike the
capacity page there is no form state to replay and history is addressable by
walking the integer notice id. This is the richest Permian outage source
found anywhere public: ``ebb.UNREACHABLE["el_paso"]`` is narrowed to name the
capacity page only.

*Transwestern* (Energy Transfer iPost) serves planned-service-outage notices
as a keyless CSV at ``/ipost/notice/planned-service-outage?asset=TW&
EffBeginDt=...&f=csv``, confirmed back to 2022. It gives dates and a free-text
subject and **no magnitude column at all** — the Dth/d numbers are prose
inside the notice body. Those rows therefore carry a NaN reduction, not a
zero, and `derate_bcf_d` warns rather than quietly treating an unmeasured
outage as no outage.

**The calendar cell is a REDUCTION, not the capacity left.** This is the most
invertible number in the module, so it is worth stating how it was settled.
Three independent confirmations on real pages: the 2026 layout interleaves a
``% Seg Avail`` row, and for PLAIN ST at base 756 with a cell of 218 it reads
71%, which is (756 − 218)/756 and not 218/756; the same notice's maintenance
detail table gives KEYST ST base 781,000 Dth/d with reduction 229,020, which
is the calendar's 229; and the May-2024 notice's detail table gives KEYST ST
base 703,052 with reduction 43,445, which is the calendar's 43. Read the
other way round, a 43 MDth/d derate becomes a 660 MDth/d one — fifteen times
too large, in a basin whose whole story is gas that cannot leave.

**The table layout changed between 2024 and 2026.** 2024 is
``Location | Base Capacity (MDth) | <one column per gas day>``; 2026 inserts
``Seg Area | Seg Nbr | Flow Dir`` ahead of ``Location``. A parser that assumes
one silently misreads the other — under the 2024 offsets a 2026 row yields
``Seg Area`` as its location and ``Flow Dir`` as its base capacity — so
`_calendar` branches on the header row and refuses a third layout.

That new ``Seg Area`` column is also what says which rows are Permian: the
pipeline's own ``Permian Virtual Segment``. The older layout has no such
column, so membership there comes from the same notice's maintenance detail
table, where ``Region`` is ``PR``. Both are EPNG's own classification; a
notice offering neither is refused rather than guessed at, because guessing
from location names would quietly reclassify the basin.

**Kinder Morgan's portal silently serves another pipeline.** Given an invalid
``code``, ``Notices.aspx`` returns HTTP 200 with Tennessee Gas Pipeline's
notice list — 46 real TGP notices with plausible six-digit ids — and only the
page ``<title>`` says so. `WrongPipeline` is therefore the **one** error in
this module allowed to escape into a caller. Everything else is recorded and
skipped, because an exploratory source that raises becomes load-bearing; but
an empty frame would read as "EPNG posted no maintenance" and a recorded skip
as "one page was unreadable", when what happened is that another system's
outages were handed to us under EPNG's name.

**What this covers, and what it cannot.** EPNG is 3.946 Bcf/d of Permian
takeaway and Transwestern 0.987, so together **4.9 of 25.254 Bcf/d, about
19%**. The 9.570 Bcf/d Gulf Coast swing route — Permian Highway, Matterhorn,
Whistler and Gulf Coast Express — has **no public maintenance source at all**:
Whistler and Matterhorn publish nothing, and the GCX and PHP pages exist but
are empty. Those four are recorded in `NO_SOURCE` for the same reason El Paso
was recorded in `ebb.UNREACHABLE`. **A reader who takes this for complete
maintenance coverage will mis-explain the model's spring behaviour**, because
the quarter of takeaway that is observable here is not the quarter that swings
— the Gulf Coast lines are the ones that decide whether Waha clears, and they
are exactly the ones that say nothing.
"""
from __future__ import annotations

import csv
import gzip
import io
import re
import time
import urllib.parse
import urllib.request
import warnings
from html.parser import HTMLParser
from pathlib import Path

import pandas as pd

COLUMNS = (
    "pipeline",
    "notice_id",
    "posted",
    "effective_start",
    "effective_end",
    "location",
    "base_capacity_mdth",
    "reduced_capacity_mdth",
    "source_url",
)

#: The sources that serve a parseable notice history, with the kind of payload
#: each one is. The kind drives the branch in `planned_outages`; EPNG needs two
#: round trips per notice and Transwestern one for the whole window.
SOURCES: dict[str, str] = {
    "epng": "kinder_morgan_notices",
    "transwestern": "ipost_csv",
}

#: Takeaway routes with no public maintenance source whatsoever, with the
#: reason. Recorded for the reason `ebb.UNREACHABLE` exists: an empty frame is
#: otherwise indistinguishable from a pipeline that posted no outages, and
#: these four are 9.570 Bcf/d — the swing capacity that decides whether Waha
#: clears at all.
NO_SOURCE: dict[str, str] = {
    "php": (
        "Permian Highway Pipeline. Kinder Morgan serves PHP from the "
        "pipeportal site rather than pipeline2, and its informational-postings "
        "pages render but carry no notices. Probed 2026-11-22."
    ),
    "matterhorn": (
        "Matterhorn Express. No informational-postings site found at all. "
        "Intrastate-adjacent and not FERC-jurisdictional for posting in the "
        "way the interstates are, so nothing obliges it. Probed 2026-11-22."
    ),
    "whistler": (
        "Whistler Pipeline. Publishes nothing: no notices, no capacity "
        "postings, no CSV. Probed 2026-11-22."
    ),
    "gcx": (
        "Gulf Coast Express. Kinder Morgan pipeportal pages exist and are "
        "empty of notices. Probed 2026-11-22."
    ),
}

EPNG_NOTICE_LIST = (
    "https://pipeline2.kindermorgan.com/Notices/Notices.aspx?type=P&code=EPNG"
)
EPNG_NOTICE_DETAIL = (
    "https://pipeline2.kindermorgan.com/Notices/NoticeDetail.aspx"
    "?code=EPNG&notc_nbr={notice}"
)
TRANSWESTERN_NOTICES = (
    "https://twtransfer.energytransfer.com/ipost/notice/planned-service-outage"
    "?asset=TW&EffBeginDt={start}&f=csv&extension=csv"
)

#: The pipeline name every EPNG page must carry. Checked against the page
#: `<title>` and, on a notice body, against the `TSP/TSP Name` field. This is
#: the whole defence against the portal's silent fallback to Tennessee Gas
#: Pipeline, and the fallback is indistinguishable from success by status
#: code, payload size or row count.
EPNG_PIPELINE = "El Paso Natural Gas"
EPNG_TSP_NAME = "EL PASO NATURAL GAS"

#: EPNG's own name for the Permian takeaway segment in the 2026 layout, and
#: its own region code for the same thing in the maintenance detail table.
#: They disagree on one location -- PLAIN ST is Region `PR` but Seg Area
#: `Anadarko` -- and the segment answer is the better one, because Plains
#: Station is in the Texas panhandle and is not basin egress.
PERMIAN_SEGMENT = "Permian Virtual Segment"
PERMIAN_REGION = "PR"

#: The cell that marks the calendar table, present in both layouts, and the
#: cell that marks the 2026 layout's extra columns.
CALENDAR_MARKER = "Base Capacity (MDth)"
SEG_AREA = "Seg Area"

#: The 2026 layout interleaves a derived availability row under each segment.
#: It is a percentage, not a location, and summing it as a reduction would be
#: nonsense.
PERCENT_ROW = "% Seg Avail"

#: A notice calendar posts thousands of Dth per day; `capacity.py` and
#: `ebb.py` speak Bcf/day throughout. 1 MDth/d = 1,000 Dth/d = 0.001 Bcf/d.
MDTH_PER_BCF = 1_000.0

#: Both calendars spell "nothing reduced here" two ways, and the notices' own
#: detail tables confirm they mean the same thing: L2000 shows `0` on every
#: day of May 2024 while its detail row gives the reduction as `-`.
NO_REDUCTION = ("", "-", "--", "0")

#: A notice body's own id. The label and the value sit in two sibling spans,
#: so the tags between them have to be skipped rather than assumed away.
_NOTICE_ID = r"Notice ID:\s*(?:<[^>]*>\s*)*(\d+)"

#: The gas day starts at 09:00 Central, so iPost's `Notice End Date/Time` of
#: 08:59 on the 16th is the end of the gas day that began on the 15th. Without
#: this a three-day outage is posted as a four-day one.
GAS_DAY_START_HOUR = 9

#: How many notice bodies one call may fetch over the network while walking
#: `notc_nbr` back past the end of the list. Cache hits do not count, so a
#: long history is assembled over repeated runs instead of in one go: a body
#: is two to five megabytes, and a year is roughly three hundred of them.
MAX_WALK = 120

AGENT = {"User-Agent": "Mozilla/5.0"}
ATTEMPTS = 3
TIMEOUT = 60
CACHE = Path(__file__).resolve().parent.parent / "data_cache" / "maintenance"

#: Capacity context for anyone reading a derate out of this module. The first
#: two are what the two sources cover; the third is the Gulf Coast swing route
#: that covers nothing, and is the number that bounds what this module can
#: ever say about a binding month.
EPNG_BCF_D = 3.946
TRANSWESTERN_BCF_D = 0.987
PERMIAN_TAKEAWAY_BCF_D = 25.254
GULF_COAST_SWING_BCF_D = 9.570


class WrongPipeline(ValueError):
    """A Kinder Morgan page that belongs to a different pipeline.

    The only exception in this module that is allowed to reach a caller. See
    the module docstring: attributing Tennessee Gas Pipeline's outages to
    El Paso is worse than having no outages at all, and no other signal
    distinguishes the two.
    """


# --- HTML, with the standard library only ----------------------------------
#
# This component's requirements are numpy, pandas, openpyxl and pytest. lxml,
# bs4 and html5lib are all absent, so `pandas.read_html` cannot be used and
# adding a parser dependency for an exploratory source is not worth it. The
# tables below are plain, deeply nested Word HTML, which `html.parser` handles.


class _TableParser(HTMLParser):
    """Every ``<table>`` on the page as a list of rows of cell text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._open: list[list[list[str]]] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._open.append([])
        elif tag == "tr" and self._open:
            self._open[-1].append([])
        elif tag in ("td", "th") and self._open and self._open[-1]:
            self._cell = []

    def handle_endtag(self, tag):
        if tag == "table" and self._open:
            self.tables.append(self._open.pop())
        elif tag in ("td", "th") and self._cell is not None:
            text = " ".join(" ".join(self._cell).split())
            if self._open and self._open[-1]:
                self._open[-1][-1].append(text)
            self._cell = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _tables(html: str) -> list[list[list[str]]]:
    parser = _TableParser()
    parser.feed(html)
    while parser._open:  # an unclosed <table>, which these pages do contain
        parser.tables.append(parser._open.pop())
    return parser.tables


def _title(html: str) -> str:
    """The *first* ``<title>``.

    A Kinder Morgan notice body carries three — the portal's, then "Notice
    Details" and "Observe el Detalle" from the embedded documents — and only
    the first names the pipeline.
    """
    match = re.search(r"(?is)<title>(.*?)</title>", html)
    return " ".join(match.group(1).split()) if match else ""


def _find_table(tables, *needles):
    """The smallest table whose first rows mention all of `needles`."""
    best = None
    for table in tables:
        head = " ".join(" ".join(row) for row in table[:2])
        if all(needle in head for needle in needles):
            if best is None or len(table) < len(best):
                best = table
    return best


# --- the wrong-pipeline guard ----------------------------------------------


def _guard_pipeline(html: str, url: str) -> None:
    """Refuse a page that is not El Paso Natural Gas's.

    Raises `WrongPipeline` when the page names another pipeline, and a plain
    `ValueError` when it names none — an unverifiable page must not pass,
    because the whole point of the check is that the fallback looks like a
    success in every other respect.
    """
    title = _title(html)
    tsp = ""
    match = re.search(r"TSP/TSP Name:\s*</?span[^>]*>\s*([^<]*)", html)
    if match:
        tsp = match.group(1).strip()
    if title and EPNG_PIPELINE not in title:
        raise WrongPipeline(
            f"{url}: unexpected TSP -- Kinder Morgan served {title!r}, not "
            f"{EPNG_PIPELINE}. An invalid `code` falls back to Tennessee Gas "
            f"Pipeline with HTTP 200, so this page's outages belong to "
            f"another system and must not be recorded as EPNG's."
        )
    if tsp and EPNG_TSP_NAME not in tsp.upper():
        raise WrongPipeline(
            f"{url}: unexpected TSP -- the notice body names {tsp!r}, not "
            f"{EPNG_TSP_NAME}."
        )
    if not title and not tsp:
        raise ValueError(
            f"{url}: page names no pipeline, in neither <title> nor the "
            f"TSP/TSP Name field, so it cannot be confirmed to be EPNG's"
        )


# --- fetching and caching ---------------------------------------------------


def _get(url: str) -> bytes:
    """Fetch with retry. Catches OSError, which covers HTTPError, URLError,
    TimeoutError and ConnectionResetError -- the last of which escapes the
    narrower tuple used elsewhere in this repo."""
    for attempt in range(ATTEMPTS):
        try:
            request = urllib.request.Request(url, headers=AGENT)
            return urllib.request.urlopen(request, timeout=TIMEOUT).read()
        except OSError:
            if attempt == ATTEMPTS - 1:
                raise
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def _cache_path(pipeline: str, notice_id: int, cache=None) -> Path:
    """Where one notice body lives, keyed on `(pipeline, notice_id)`.

    The pipeline belongs in the key even though only EPNG caches today: both
    portals number their notices from their own sequence, and the ids already
    overlap in range, so a date- or id-only key would serve one pipeline's
    notice for the other's.

    Gzipped because these bodies are two to five megabytes of ASP.NET
    ``__VIEWSTATE`` around a few kilobytes of table, and a year of history is
    three hundred of them.
    """
    return (cache or CACHE) / pipeline / f"{notice_id}.html.gz"


def _cached(url: str, pipeline: str, notice_id: int, fetch, cache=None):
    """One notice body, with the disk cache, and whether it was a cache hit.

    A posted notice never changes: EPNG revises a month by posting it again
    under a new id, with the old one recorded as `Prior Notice`. So the cache
    needs no expiry, and the hit flag is what keeps a cached walk from
    spending its network budget.
    """
    path = _cache_path(pipeline, notice_id, cache)
    if path.exists():
        return gzip.decompress(path.read_bytes()), True
    payload = fetch(url)
    return payload, False


def _store(payload: bytes, pipeline: str, notice_id: int, cache=None) -> None:
    """Write a notice body to the cache.

    Called only after the body has been confirmed to be the requested notice
    from the requested pipeline. Caching before that check would persist a
    Tennessee Gas Pipeline page under an EPNG id, where no later run could
    tell.
    """
    path = _cache_path(pipeline, notice_id, cache)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(payload))


# --- parsing one EPNG notice ------------------------------------------------


def _meta(tables) -> dict[str, str]:
    """The notice header's ``Label: value`` pairs."""
    table = _find_table(tables, "TSP/TSP Name")
    if table is None:
        return {}
    out = {}
    for row in table:
        for cell in row:
            label, _, value = cell.partition(":")
            if _:
                out[label.strip()] = value.strip()
    return out


def _calendar_month(tables) -> pd.Period | None:
    """The month the calendar covers, from the banner under its title."""
    for table in tables:
        for row in table:
            for cell in row:
                match = re.fullmatch(r"([A-Z][a-z]+)\s+(20\d\d)", cell.strip())
                if match:
                    try:
                        return pd.Period(cell.strip(), freq="M")
                    except ValueError:
                        continue
    return None


def _calendar(tables, url: str):
    """The calendar table's header and body, with the column offsets.

    Branches on the header row, because the two layouts put `Location` in
    different places and reading one with the other's offsets produces rows
    that parse cleanly and mean nothing.
    """
    table = _find_table(tables, CALENDAR_MARKER)
    if table is None:
        return None
    header = table[0]
    if header[0] == SEG_AREA and CALENDAR_MARKER in header:
        segment, location = 0, header.index("Location")
    elif header[0] == "Location":
        segment, location = None, 0
    else:
        raise ValueError(
            f"{url}: calendar layout changed -- header starts {header[:5]}, "
            f"which is neither the pre-2026 'Location | {CALENDAR_MARKER}' "
            f"nor the 2026 '{SEG_AREA} | Seg Nbr | Flow Dir | Location'"
        )
    base = header.index(CALENDAR_MARKER)
    days = []
    for index in range(base + 1, len(header)):
        match = re.search(r"(\d{1,2})\s*$", header[index])
        if match:
            days.append((index, int(match.group(1))))
    if not days:
        raise ValueError(
            f"{url}: calendar layout changed -- no day columns after "
            f"{CALENDAR_MARKER!r} in {header!r}"
        )
    return table, segment, location, base, days


def _permian_from_detail(tables, url: str) -> set[str]:
    """Locations EPNG itself files under the Permian region.

    The pre-2026 calendar has no segment column, so this is the only thing in
    the notice that says which rows are basin egress. The detail table names a
    numbered point by its bare number where the calendar writes
    ``DHOBBSPP (334841)``, so both spellings are returned.
    """
    table = _find_table(tables, "Scheduling Location", "Region")
    if table is None:
        raise ValueError(
            f"{url}: pre-2026 calendar layout with no maintenance detail "
            f"table, so nothing on the page says which locations are Permian. "
            f"Guessing from location names would reclassify the basin."
        )
    header = table[0]
    region, location = header.index("Region"), header.index("Scheduling Location")
    out: set[str] = set()
    for row in table[1:]:
        if len(row) == len(header) and row[region].strip() == PERMIAN_REGION:
            out.add(row[location].strip())
    return out


def _is_permian(row, segment, location, permian_locations) -> bool:
    name = row[location].strip()
    if segment is not None:
        return row[segment].strip() == PERMIAN_SEGMENT
    if name in permian_locations:
        return True
    bare = re.search(r"\((\d+)\)", name)
    return bool(bare and bare.group(1) in permian_locations)


def _runs(cells, month: pd.Period, days):
    """Consecutive equal reductions as `(first_day, last_day, mdth)` runs.

    The calendar is per gas day; what a balance consumes is a dated event. A
    run breaks when the posted number changes, so MONUMENT's three reduced
    days in May 2024 stay three days instead of being smeared over the month.
    """
    posted: dict[int, float] = {}
    for index, day in days:
        if index >= len(cells):
            continue
        cell = cells[index].strip().replace(",", "")
        if cell in NO_REDUCTION or cell.endswith("%"):
            continue
        try:
            value = float(cell)
        except ValueError:
            continue
        if value > 0 and 1 <= day <= month.days_in_month:
            posted[day] = value
    runs = []
    for day in sorted(posted):
        if runs and runs[-1][1] == day - 1 and runs[-1][2] == posted[day]:
            runs[-1][1] = day
        else:
            runs.append([day, day, posted[day]])
    return [(first, last, value) for first, last, value in runs]


def _empty() -> pd.DataFrame:
    frame = pd.DataFrame({column: pd.Series(dtype="object") for column in COLUMNS})
    for column in ("posted", "effective_start", "effective_end"):
        frame[column] = pd.Series(dtype="datetime64[ns]")
    for column in ("base_capacity_mdth", "reduced_capacity_mdth"):
        frame[column] = pd.Series(dtype="float64")
    return frame


def _dated(frame: pd.DataFrame, posted) -> pd.DataFrame:
    frame.attrs["posted"] = posted
    return frame


def _notice_rows(payload: bytes, url: str, expected_id: int | None = None):
    """One EPNG notice body as Permian derate runs.

    Returns an empty frame for a notice that carries no Maintenance Calendar.
    Most of what the notices module posts is not a calendar, so that is a
    notice about something else rather than a failure, and filling `skipped`
    with one entry per critical notice would bury the entries that matter.

    Raises on a layout change, on a page that cannot be confirmed to be
    EPNG's, and on a body whose own `Notice ID` is not the one requested.

    `frame.attrs["posted"]` carries the notice's post timestamp even when the
    frame is empty, because that timestamp is what tells the historical walk
    whether it has reached back far enough, and a notice with no calendar is
    still dated.
    """
    html = payload.decode("utf-8", errors="replace")
    _guard_pipeline(html, url)
    tables = _tables(html)
    meta = _meta(tables)
    served = re.search(_NOTICE_ID, html)
    notice_id = int(served.group(1)) if served else None
    if expected_id is not None and notice_id != expected_id:
        raise ValueError(
            f"{url}: portal served notice {notice_id or '<none>'} for a request "
            f"for {expected_id}. Recording it under the requested id would "
            f"copy one notice's numbers across every id walked."
        )
    posted = pd.to_datetime(meta.get("Post Date/Time"), errors="coerce")
    found = _calendar(tables, url)
    month = _calendar_month(tables)
    if found is None or month is None:
        return _dated(_empty(), posted)
    table, segment, location, base, days = found
    if len(days) != month.days_in_month:
        raise ValueError(
            f"{url}: calendar for {month} has {len(days)} day column(s), not "
            f"{month.days_in_month}. A short month would drop the days that "
            f"fell off the end."
        )
    permian = set() if segment is not None else _permian_from_detail(tables, url)
    rows = []
    for row in table[1:]:
        if len(row) <= base or not row[location].strip():
            continue
        if row[location].strip() == PERCENT_ROW:
            continue
        if not _is_permian(row, segment, location, permian):
            continue
        capacity = row[base].strip().replace(",", "")
        try:
            base_mdth = float(capacity)
        except ValueError:
            continue
        for first, last, value in _runs(row, month, days):
            rows.append({
                "pipeline": "epng",
                "notice_id": notice_id,
                "posted": posted,
                "effective_start": pd.Timestamp(month.year, month.month, first),
                "effective_end": pd.Timestamp(month.year, month.month, last),
                "location": row[location].strip(),
                "base_capacity_mdth": base_mdth,
                "reduced_capacity_mdth": value,
                "source_url": url,
            })
    if not rows:
        return _dated(_empty(), posted)
    return _dated(pd.DataFrame(rows, columns=list(COLUMNS)), posted)


def _notice_ids(payload: bytes) -> list[int]:
    """The notice ids a Kinder Morgan page advertises, newest first.

    The notices module renders an Infragistics grid whose only
    machine-readable id is the ``data-rowkey`` attribute; there are no
    ``NoticeDetail`` links to follow. A notice *body* advertises exactly one
    id — its own — which is what makes a single body usable in place of the
    list.
    """
    html = payload.decode("utf-8", errors="replace")
    keys = [int(key) for key in re.findall(r'data-rowkey="\[(\d+)\]"', html)]
    if keys:
        return sorted(set(keys), reverse=True)
    own = re.search(_NOTICE_ID, html)
    return [int(own.group(1))] if own else []


def _epng(start, end, fetch, cache):
    """Every Permian derate run EPNG posted for a window.

    The notices module lists roughly the trailing 90 days, so anything older
    is reached by walking `notc_nbr` down from the oldest listed notice. The
    walk stops on four things, and three of them are recorded: the budget in
    `MAX_WALK`, a notice posted before `start`, a fetch or parse that failed,
    and a body whose own id is not the one requested — the last being a portal
    that has stopped honouring the parameter, where continuing would fill the
    history with copies of one notice.
    """
    frames, skipped = [], []
    without_calendar = 0
    try:
        listing = fetch(EPNG_NOTICE_LIST)
    except Exception as exc:  # noqa: BLE001 -- must never raise into a model
        skipped.append(("notice list", f"{type(exc).__name__}: {exc}"))
        return frames, skipped, without_calendar
    _guard_pipeline(listing.decode("utf-8", errors="replace"), EPNG_NOTICE_LIST)
    queue = _notice_ids(listing)
    if not queue:
        skipped.append((
            "notice list",
            "no notice ids on the list page; the grid's data-rowkey "
            "attributes are gone, which is a layout change, not a quiet month",
        ))
        return frames, skipped, without_calendar
    seen: set[int] = set()
    fetched = 0
    walking = False
    while queue:
        notice_id = queue.pop(0)
        if notice_id in seen or notice_id <= 0:
            break
        seen.add(notice_id)
        url = EPNG_NOTICE_DETAIL.format(notice=notice_id)
        try:
            payload, hit = _cached(url, "epng", notice_id, fetch, cache)
            if not hit:
                fetched += 1
            rows = _notice_rows(payload, url, expected_id=notice_id)
            if not hit:
                _store(payload, "epng", notice_id, cache)
        except WrongPipeline:
            raise
        except Exception as exc:  # noqa: BLE001
            skipped.append((notice_id, f"{type(exc).__name__}: {exc}"))
            if walking:
                break
            continue
        if rows.empty:
            without_calendar += 1
        else:
            frames.append(rows)
        posted = rows.attrs.get("posted")
        if not queue:
            if posted is None or pd.isna(posted) or posted.date() <= start \
                    or fetched >= MAX_WALK:
                break
            walking = True
            queue.append(notice_id - 1)
    return frames, skipped, without_calendar


# --- parsing the Transwestern CSV -------------------------------------------


def _gas_day(stamp) -> pd.Timestamp:
    """The gas day a timestamp falls in, 09:00 Central to 09:00 Central."""
    shifted = stamp - pd.Timedelta(hours=GAS_DAY_START_HOUR)
    return pd.Timestamp(shifted.date())


def _transwestern_rows(payload: bytes, url: str) -> pd.DataFrame:
    """iPost's planned-service-outage CSV as dated, unquantified notices.

    `Notice End Date/Time` is when the notice stopped being in force, not when
    the outage ended. For a notice that ran its course the two coincide, but a
    revised one is stamped at the moment it was superseded, which is often
    *before* its own effective date — 16 of the 49 rows in the test fixture.
    An end before a start is left as NaT rather than carried, because a
    negative outage length cancels real derates out of an average.
    """
    text = payload.decode("utf-8-sig", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        raise ValueError(f"{url}: empty response, which is not an empty month")
    header = [cell.strip() for cell in rows[0]]
    required = ("Notice ID", "Posted Date/Time", "Notice Eff Date/Time", "Subject")
    missing = [column for column in required if column not in header]
    if missing:
        raise ValueError(
            f"{url}: notice layout changed -- missing column(s) "
            f"{', '.join(missing)}. Got: {header}"
        )
    index = {column: position for position, column in enumerate(header)}
    end_column = index.get("Notice End Date/Time")
    out = []
    for row in rows[1:]:
        if len(row) < len(header):
            continue
        notice_id = row[index["Notice ID"]].strip()
        posted = pd.to_datetime(row[index["Posted Date/Time"]], errors="coerce")
        started = pd.to_datetime(row[index["Notice Eff Date/Time"]], errors="coerce")
        if pd.isna(started):
            continue
        # The effective timestamp is already stamped at the gas day's own
        # 09:00 start, so its date *is* the gas day. The end timestamp is
        # not: 08:59 on the 16th closes the gas day that opened on the 15th,
        # and taking its date would post a three-day outage as four days.
        start_day = pd.Timestamp(started.date())
        ended = pd.NaT
        if end_column is not None:
            raw = pd.to_datetime(row[end_column], errors="coerce")
            if not pd.isna(raw):
                candidate = _gas_day(raw)
                if candidate >= start_day:
                    ended = candidate
        out.append({
            "pipeline": "transwestern",
            "notice_id": int(notice_id) if notice_id.isdigit() else notice_id,
            "posted": posted,
            "effective_start": start_day,
            "effective_end": ended,
            "location": row[index["Subject"]].strip(),
            "base_capacity_mdth": float("nan"),
            "reduced_capacity_mdth": float("nan"),
            "source_url": url,
        })
    if not out:
        return _empty()
    return pd.DataFrame(out, columns=list(COLUMNS))


def _transwestern(start, end, fetch, cache):
    """Transwestern's notices for a window.

    Not cached. The endpoint always runs from `EffBeginDt` to the present, so
    a stored copy silently ages into a partial answer — the generalisation of
    `ebb._cached` refusing to store today's gas day.
    """
    url = TRANSWESTERN_NOTICES.format(
        start=urllib.parse.quote(f"{start:%m/%d/%Y}", safe="")
    )
    try:
        payload = fetch(url)
        return [_transwestern_rows(payload, url)], [], 0
    except Exception as exc:  # noqa: BLE001 -- must never raise into a model
        return [], [(url, f"{type(exc).__name__}: {exc}")], 0


# --- superseding ------------------------------------------------------------


def _supersede(frame: pd.DataFrame):
    """Keep only the latest notice for each month EPNG posted a calendar for.

    EPNG revises a month by posting the whole month again under a new id, with
    the old one named as `Prior Notice`. Keeping both puts two values on the
    same gas day at the same location, and `derate_bcf_d` takes the largest
    per day, so a stale notice would outvote the current one for as long as it
    stayed in the frame.

    Transwestern is untouched: each of its notices is its own event and its
    revisions are already expressed by the end timestamp, so there is no
    month to collapse.
    """
    if frame.empty:
        return frame, []
    calendars = frame[frame.pipeline == "epng"]
    others = frame[frame.pipeline != "epng"]
    if calendars.empty:
        return frame, []
    # `na_position="first"` so an undated notice loses to a dated one. The
    # default puts NaT last, which would make a page whose `Post Date/Time`
    # failed to parse outrank the month's real latest notice -- a parse
    # failure deciding a magnitude.
    ranked = calendars.assign(
        _month=calendars.effective_start.dt.to_period("M")
    ).sort_values(["posted", "notice_id"], na_position="first")
    winner = ranked.groupby("_month")["notice_id"].last()
    keep = ranked[ranked.notice_id == ranked._month.map(winner)]
    dropped = sorted(set(ranked.notice_id) - set(keep.notice_id))
    kept = pd.concat(
        [keep.drop(columns="_month"), others], ignore_index=True
    )[list(COLUMNS)]
    return kept, dropped


# --- the public surface -----------------------------------------------------


def planned_outages(pipeline: str, start, end, *, fetch=None, cache=None):
    """Posted maintenance derates for one pipeline over a window.

    Returns a frame with `COLUMNS`, where `reduced_capacity_mdth` is the
    capacity the pipeline said it would **lose**, not the capacity left. See
    the module docstring for how that was settled; reading it the other way
    round multiplies a derate fifteenfold.

    The window *selects* notices rather than truncating them: a run that
    starts before `start` comes back with its real dates, because the row
    describes an outage and the window only chooses which outages to show.

    Never raises on an unreachable or unreadable source — `capacity.daily`
    has to work without this — except for `WrongPipeline`, which must. Every
    skip is recorded in `frame.attrs["skipped"]` as `(key, reason)`, notices
    carrying no calendar are counted in `frame.attrs["without_calendar"]`,
    notices dropped as superseded are listed in `frame.attrs["superseded"]`,
    and a scrape where *nothing* loaded warns, because an empty frame with no
    explanation reads as "no outages" — the opposite of what is known.
    """
    start = pd.Timestamp(start).date()
    end = pd.Timestamp(end).date()
    if pipeline in NO_SOURCE:
        frame = _empty()
        frame.attrs["skipped"] = []
        frame.attrs["superseded"] = []
        frame.attrs["without_calendar"] = 0
        frame.attrs["no_source"] = NO_SOURCE[pipeline]
        return frame
    if pipeline not in SOURCES:
        raise ValueError(
            f"unknown pipeline {pipeline!r}; sources are {sorted(SOURCES)}, "
            f"routes known to have none are {sorted(NO_SOURCE)}"
        )
    fetch = fetch or _get
    reader = _epng if pipeline == "epng" else _transwestern
    frames, skipped, without_calendar = reader(start, end, fetch, cache)
    if skipped and not frames:
        warnings.warn(
            f"{pipeline}: every one of {len(skipped)} notice(s) was skipped, "
            f"so this empty frame means 'we could not read the notices', NOT "
            f"'no maintenance'. First reason: {skipped[0][1]}",
            UserWarning,
            stacklevel=2,
        )
    frame = pd.concat(frames, ignore_index=True) if frames else _empty()
    frame, superseded = _supersede(frame)
    if not frame.empty:
        # A notice with no usable end (see `_transwestern_rows`) is at least
        # one gas day long, so its start stands in for its end. Treating an
        # unknown end as "still running" instead would let a 2022 notice into
        # a 2026 window, which is how a quarter of the Transwestern rows --
        # the superseded ones -- would arrive in every month ever asked for.
        ends = frame.effective_end.fillna(frame.effective_start)
        overlaps = (frame.effective_start <= pd.Timestamp(end)) & (
            ends >= pd.Timestamp(start)
        )
        frame = frame[overlaps].reset_index(drop=True)
    # `_notice_rows` hangs one notice's post timestamp off its own frame so
    # the walk can read it; on a concatenation of many notices it would be
    # whichever one pandas happened to carry forward, so it does not belong
    # on the public frame.
    frame.attrs.pop("posted", None)
    frame.attrs["skipped"] = skipped
    frame.attrs["superseded"] = superseded
    frame.attrs["without_calendar"] = without_calendar
    return frame


def derate_bcf_d(frame: pd.DataFrame, month) -> float:
    """The average Bcf/d of capacity a month's notices say was lost.

    Two choices worth stating.

    **Within a pipeline, the derate is the largest single-location reduction
    on each gas day, not their sum.** `ebb.outage_series` settled this for the
    daily boards and it holds harder here: the 17 locations EPNG files under
    `Permian Virtual Segment` are sequential points on one path, several of
    them accounting points for the same physical restriction, so adding their
    reductions counts one outage as many times as it is posted. A constraint
    binds at its tightest point. Across pipelines the daily maxima are summed,
    because EPNG and Transwestern are genuinely separate paths.

    **The month's days are the denominator.** A three-day outage in a 31-day
    May is 3/31 of its magnitude, because what a monthly balance consumes is
    an average and not a peak.

    Transwestern's notices carry no magnitude, so they contribute nothing and
    **this warns when the month contains any such row** — a silent zero would
    report an unmeasured outage as no outage, which is the failure the whole
    module is written against.

    **An unreadable scrape returns NaN, not 0.0.** An empty frame whose
    `attrs["skipped"]` is non-empty means "we could not read the notices",
    and reporting that as no outage is the same failure one layer down.
    """
    period = pd.Period(month, freq="M")
    days = pd.date_range(period.start_time.normalize(), periods=period.days_in_month)

    #: An empty frame means two completely different things and the caller
    #: cannot tell them apart from the frame alone: "the scrape succeeded
    #: and this month has no outage" (0.0) and "we could not read the
    #: notices" (unknown). `planned_outages` already warns on the second,
    #: but this project runs its suites with `-W ignore`, so a warning is
    #: not a barrier where it matters. NaN is, because it propagates: a
    #: capacity series that silently gains half a Bcf/d because a web page
    #: timed out is the failure this module exists to prevent.
    skipped = list(frame.attrs.get("skipped", []))
    if skipped and frame.empty:
        warnings.warn(
            f"{period}: the notices could not be read -- "
            f"{len(skipped)} skipped and nothing loaded -- so this month's "
            f"derate is UNKNOWN, not zero. Returning NaN. First reason: "
            f"{skipped[0][1] if isinstance(skipped[0], tuple) else skipped[0]}",
            UserWarning,
            stacklevel=2,
        )
        return float("nan")
    if skipped:
        warnings.warn(
            f"{period}: {len(skipped)} notice(s) were skipped and the rest "
            f"loaded, so this derate is a partial reading and a LOWER "
            f"bound. A month where most notices failed and one succeeded "
            f"reads as a quiet month otherwise.",
            UserWarning,
            stacklevel=2,
        )
    if frame.empty:
        return 0.0
    ends = frame.effective_end.fillna(frame.effective_start)
    overlapping = frame[
        (frame.effective_start <= days[-1]) & (ends >= days[0])
    ]
    if overlapping.empty:
        return 0.0
    blank = overlapping.reduced_capacity_mdth.isna()
    if blank.any():
        warnings.warn(
            f"{period}: {int(blank.sum())} of {len(overlapping)} notice(s) are "
            f"unquantified -- the source posts no magnitude column, so this "
            f"derate omits them entirely and is a LOWER bound, not the "
            f"month's outage. Affected pipelines: "
            f"{sorted(overlapping[blank].pipeline.unique())}",
            UserWarning,
            stacklevel=2,
        )
    total = 0.0
    for _, rows in overlapping.groupby("pipeline"):
        per_day = pd.Series(0.0, index=days)
        for row in rows.itertuples():
            if pd.isna(row.reduced_capacity_mdth):
                continue
            last = row.effective_end
            if pd.isna(last):
                last = row.effective_start
            span = (days >= row.effective_start) & (days <= last)
            per_day[span] = per_day[span].clip(lower=row.reduced_capacity_mdth)
        total += per_day.sum() / MDTH_PER_BCF / len(days)
    return float(total)
