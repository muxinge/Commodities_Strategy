"""Texas RRC flaring — how much Permian gas is actually burned, and why the
ceiling is not knowable from public data.

The Waha model treats Permian associated gas as a **disposal problem**: the
gas arrives whether anyone wants it, and the producer puts it wherever it
loses least money. The options sort by netback — pipeline routes, local burn,
storage, **flare**, shut the oil well in — and the dual on the balance
constraint is the Waha price. Flaring is the second-to-last rung, so two
numbers matter, and they are not equally available.

**Realised flaring: reachable.** The *Monthly Summary of Texas Natural Gas*
prints gas disposition by RRC district. Table 4 foots gas-well gas and
Table 5 casinghead gas, each with a ``VENTED OR FLARED`` column in Mcf for
the calendar month. Districts ``7C``, ``08`` and ``8A`` are the Permian.
This is the series worth having: it is realised disposal, so it reveals
where the market actually sat on the stack, and it is the only free
district-level flaring series the RRC publishes.

It is awkward in three ways, each handled here rather than assumed away:

1. The reports are PDFs behind random CMS slugs (``/media/4gakxzvg/ms-may.pdf``),
   so a month is reachable only by reading the index page and following its
   label. There is no constructible URL.
2. **The label is not evidence.** The index's "June 2025" cell links to a
   byte-identical copy of the *June 2024* report — verified 2026-11-22 by
   fetching both slugs. So the month printed inside the PDF is checked
   against the month requested, and a mismatch is refused rather than filed
   under the wrong month.
3. The PDFs are fixed-width text dumps whose rows are broken into separate
   text runs at the page edge, so district 01's ``320,181`` arrives as
   ``320,`` and ``181``. `_text` rebuilds the character columns instead of
   joining runs, which is the only way those two are one number.

**The series is suspended.** The index says in print: *"The R-3 system ...
is being migrated to a new system. Due to this migration, Monthly Summary of
Texas Natural Gas reports past June 2025 will be unavailable for a period of
time until R-3 data is fully migrated."* So the last publishable month is
June 2025 — and since June 2025's slug is the mislabelled duplicate, the
last *usable* month is **May 2025**. A caller asking for a 2026 month is
told that, in `frame.attrs["skipped"]`, rather than handed an empty frame.

**The legal ceiling: not reachable.** How much gas *may* be flared is set by
Statewide Rule 32 exceptions, and those are in a query that cannot be
addressed by URL (see `UNREACHABLE`). So this module supplies the realised
volume and **not** the constraint ceiling the LP would want. That is a real
gap, recorded loudly, not papered over: an empty frame here would otherwise
read as "nothing was flared", which is the opposite of what we know.

**Nothing here may raise into a forecast.** An unreachable index, a bad
month, a changed layout on one report: all skip or return, never propagate.
A scraper that raised would turn an exploratory source into a load-bearing
one.
"""
from __future__ import annotations

import calendar
import datetime
import html
import re
import time
import urllib.request
import warnings
import zlib
from pathlib import Path

import pandas as pd

COLUMNS = ("district", "month", "gas_source", "flared_mcf", "flared_bcf_d")

#: The index page. Every report URL is a random CMS slug, so this page is the
#: only route to a month's PDF; there is nothing to construct.
MONTHLY_SUMMARY_INDEX = (
    "https://www.rrc.texas.gov/oil-and-gas/research-and-statistics/"
    "production-data/monthly-summary-of-texas-natural-gas/"
)

HOST = "https://www.rrc.texas.gov"

#: The Permian Basin's Texas side. 7C is the eastern shelf and Midland's
#: south, 08 is the Delaware and most of the Midland, 8A the northern shelf.
#: The New Mexico half of the basin is not RRC-regulated and is not here.
PERMIAN_DISTRICTS = ("7C", "08", "8A")

#: Every district label the reports print, in their own order. Used to find
#: data rows and to check them against the report's own footing.
DISTRICTS = (
    "01", "02", "03", "04", "05", "06", "6E", "7B", "7C", "08", "8A",
    "09", "10",
)

#: The two tables that break disposition out by district. Casinghead gas is
#: the associated gas the disposal stack is actually about — it comes up with
#: the oil — but gas-well gas is flared too and both are read.
TABLES = {"gas_well_gas": 4, "casinghead": 5}

#: Last month the RRC can publish before the R-3 migration gap, quoted from
#: the index page itself (probed 2026-11-22). June 2025's own slug serves a
#: duplicate of June 2024, so May 2025 is the last *usable* month.
SUSPENDED_AFTER = datetime.date(2025, 6, 1)

SUSPENSION_REASON = (
    "the RRC has suspended the Monthly Summary of Texas Natural Gas past "
    "June 2025: 'The R-3 system, from which much of the data for the reports "
    "on this page is obtained, is being migrated to a new system. Due to "
    "this migration ... reports past June 2025 will be unavailable for a "
    "period of time until R-3 data is fully migrated to the new system.' "
    "Quoted from the index page, probed 2026-11-22."
)

#: Sources that exist and would be better than what we have, but cannot be
#: read. Recorded so an empty result is never mistaken for "no flaring" —
#: and so the gap in the LP's constraint ceiling stays visible.
UNREACHABLE: dict[str, str] = {
    "swr32_exceptions": (
        "Flare/Vent Exceptions (Statewide Rule 32) query at "
        "webapps.rrc.state.tx.us/swr32/publicquery.xhtml is JSF/PrimeFaces "
        "behind javax.faces.ViewState and a jsessionid baked into the form "
        "action. It offers no CSV or Excel export, query parameters on the "
        "URL are ignored (?district=08 returns the unfiltered page), and a "
        "POST carrying a harvested ViewState returns zero result rows "
        "because PrimeFaces also requires the partial-submit source id. "
        "Probed 2026-11-22; scraping it would mean replaying form state. "
        "This is the one that hurts: authorised exception volumes are the "
        "ceiling on how much gas may legally be flared, which is exactly "
        "the constraint bound the disposal LP wants, and only the realised "
        "volume is reachable without it."
    ),
    "pr_pending_lease": (
        "The Production Report for Pending Leases dataset is the only RRC "
        "download carrying per-well gas disposition code 10 (flare) and 11 "
        "(vent) volumes. Its file listing is public and current — "
        "pr_pending_lease_20261113.txt.gz was visible on 2026-11-22, so it "
        "is far fresher than the suspended Monthly Summary — but it is "
        "served by GoAnywhere MFT at mft.rrc.texas.gov, where downloading a "
        "row means a PrimeFaces POST (fileTable:N:j_id_2f) carrying a "
        "javax.faces.ViewState and a session cookie. No file is addressable "
        "by URL. It is also the wrong population: pending leases are those "
        "whose production has not yet been posted to the district ledgers, "
        "not the basin."
    ),
}

#: The reports total a calendar month in Mcf; this component speaks Bcf/day.
MCF_PER_BCF = 1_000_000.0

AGENT = {"User-Agent": "Mozilla/5.0"}
ATTEMPTS = 3
TIMEOUT = 60
CACHE = Path(__file__).resolve().parent.parent / "data_cache" / "rrc"

#: Courier's advance width is 0.6 em, but the reports' generator nudges it,
#: and the error accumulates across a 130-column page until the rightmost
#: column — the one we want — lands a character off. So the width is fitted
#: per page over this range rather than assumed.
WIDTH_RANGE = (0.500, 0.700)
WIDTH_STEPS = 201

_LITERAL = re.compile(rb"\((?:\\.|[^\\()])*\)", re.S)

#: The text operators that matter: the start of a text object, a font size,
#: an absolute or relative position, and a shown string. Everything else in
#: the stream is ignored.
#:
#: `BT` is in here because it **resets** the text and line matrices to the
#: identity. Carrying a position across it lets chained `Td` offsets
#: accumulate without bound: three of the 2024 reports position every row
#: with `Td` alone, and their x ran past 15,000 on a 792-point page, which
#: fused every column into one token.
_TOKEN = re.compile(
    rb"(BT)\b"
    rb"|/(\w+)\s+([\d.]+)\s+Tf"
    rb"|([\d.+-]+)\s+([\d.+-]+)\s+([\d.+-]+)\s+([\d.+-]+)\s+([\d.+-]+)\s+"
    rb"([\d.+-]+)\s+Tm"
    rb"|([\d.+-]+)\s+([\d.+-]+)\s+(?:Td|TD)"
    rb"|(\[(?:[^\[\]]|\\.)*\])\s*TJ"
    rb"|(\((?:\\.|[^\\()])*\))\s*Tj",
    re.S,
)

_MONTHS = {
    name.upper(): number
    for number, name in enumerate(calendar.month_name)
    if name
}

#: The month a report says it is for. The separator is optional because the
#: generator sometimes emits no space at all -- February 2024's Table 5 is
#: titled `FEBRUARY2024`. The month name and the four-digit year are still
#: both required, so this tolerates the spacing without loosening the check.
_MONTH_IN_REPORT = re.compile(
    r"\b(" + "|".join(_MONTHS) + r")\s*(\d{4})\b"
)

#: One element of a `TJ` array: a string to show, or a number that displaces
#: the next one by `-n/1000` em.
_PIECE = re.compile(rb"\((?:\\.|[^\\()])*\)|-?[\d.]+")

_ANCHOR = re.compile(rb"<a\b[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", re.S | re.I)

_LABEL = re.compile(
    r"^(" + "|".join(name.title() for name in _MONTHS) + r")\s+(\d{4})$"
)


def _get(url: str) -> bytes:
    """Fetch with retry. Catches OSError, which covers HTTPError, URLError,
    TimeoutError and ConnectionResetError."""
    for attempt in range(ATTEMPTS):
        try:
            request = urllib.request.Request(url, headers=AGENT)
            return urllib.request.urlopen(request, timeout=TIMEOUT).read()
        except OSError:
            if attempt == ATTEMPTS - 1:
                raise
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def _cache_path(source: str, month: datetime.date, cache=None) -> Path:
    """Where one month's payload lives, keyed on `(source, month)`.

    The source belongs in the key. Keyed on the month alone, a second RRC
    source added to this module would read the monthly summary's payloads —
    the silent cross-contamination `ebb.py` was fixed for.
    """
    return (cache or CACHE) / source / f"{month:%Y-%m}.payload"


def _cached(url: str, source: str, month: datetime.date, fetch, cache=None) -> bytes:
    """One month's payload, cached on disk under `(source, month)`.

    A published month does not change, so the cache needs no expiry; the
    current month might still be restated, so it is not cached.
    """
    path = _cache_path(source, month, cache)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path.read_bytes()
    payload = fetch(url)
    if month < datetime.date.today().replace(day=1):
        path.write_bytes(payload)
    return payload


def _unescape(literal: bytes) -> str:
    """One PDF string literal's bytes as text."""
    out = bytearray()
    index, end = 1, len(literal) - 1
    while index < end:
        char = literal[index]
        if char != 0x5C:
            out.append(char)
            index += 1
            continue
        index += 1
        nxt = literal[index]
        if 0x30 <= nxt <= 0x37:
            out.append(int(literal[index:index + 3], 8) & 0xFF)
            index += 3
            continue
        out.append({0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}.get(nxt, nxt))
        index += 1
    return out.decode("latin-1")


def _runs(stream: bytes, widths=None) -> list[tuple[float, float, float, str]]:
    """Every shown string in one content stream as `(y, x, size, text)`.

    With `widths`, each element of a `TJ` array becomes its own run at its
    own position: a string advances the cursor by its width, and a number
    displaces the cursor by `-n/1000` em. Without them, a whole array is one
    run starting where the array does.

    Both modes are needed, in that order. Three of the 2024 reports separate
    their columns *entirely* with these displacements, emitting no spaces at
    all, so `0186,982` is the carbon-black column and the flared column run
    together. But the advance needs the character width, and the width is
    fitted from run starts — so the first pass fits and the second expands.
    """
    x = y = 0.0
    size = 10.0
    out = []
    for match in _TOKEN.finditer(stream):
        if match.group(1) is not None:
            x = y = 0.0
        elif match.group(3) is not None:
            size = float(match.group(3))
        elif match.group(8) is not None:
            x, y = float(match.group(8)), float(match.group(9))
        elif match.group(10) is not None:
            x += float(match.group(10))
            y += float(match.group(11))
        elif widths is None:
            text = "".join(
                _unescape(piece)
                for piece in _LITERAL.findall(match.group(12) or match.group(13))
            )
            if text.strip():
                out.append((round(y, 1), x, size, text))
        else:
            advance = widths.get(size, 0.6) * size
            cursor = x
            for piece in _PIECE.finditer(match.group(12) or match.group(13)):
                token = piece.group(0)
                if token.startswith(b"("):
                    text = _unescape(token)
                    if text.strip():
                        out.append((round(y, 1), cursor, size, text))
                    cursor += len(text) * advance
                else:
                    try:
                        cursor -= float(token) / 1000.0 * size
                    except ValueError:
                        pass
    return out


def _fit_width(runs) -> float:
    """The character advance, as a fraction of font size, that puts the most
    run starts on whole character columns.

    Fitting beats assuming. Courier is nominally 0.6 em, and at 0.6 the last
    column of the widest table comes out as ``320, 181`` — two numbers where
    the report prints one.
    """
    starts = [(x, size) for _, x, size, _ in runs if x > 1 and size > 0]
    if not starts:
        return 0.6
    low, high = WIDTH_RANGE
    best_width, best_error = 0.6, None
    for step in range(WIDTH_STEPS):
        width = low + (high - low) * step / (WIDTH_STEPS - 1)
        error = sum(
            abs(x / (width * size) - round(x / (width * size)))
            for x, size in starts
        )
        if best_error is None or error < best_error:
            best_width, best_error = width, error
    return best_width


def _text(stream: bytes) -> str:
    """One content stream as the fixed-width page the RRC laid out.

    Runs are placed at absolute character columns rather than joined. The
    reports break a row at the page edge into two runs, so joining with a
    space splits a number and joining with nothing fuses two columns; only
    the column arithmetic reproduces the page.
    """
    anchors = _runs(stream)
    if not anchors:
        return ""
    # One width per font size. The column is `x / (width * size)`, which
    # presumes a single width across sizes; these pages set titles at 11.04
    # and the tables at 6.96 or 7.92, and a width fitted across both lands
    # the title a character out, so `FEBRUARY 2025` came back as
    # `FEBRUAR Y 2025` and the month could not be read.
    widths = {
        size: _fit_width([run for run in anchors if run[2] == size])
        for size in {run[2] for run in anchors}
    }
    runs = _runs(stream, widths)
    lines: dict[float, list[tuple[float, float, str]]] = {}
    for y, x, size, text in runs:
        lines.setdefault(y, []).append((x, size, text))
    out = []
    for y in sorted(lines, reverse=True):
        buffer: list[str] = []
        for x, size, text in sorted(lines[y]):
            column = int(round(x / (widths[size] * size)))
            column = max(column, len(buffer))
            buffer.extend(" " * (column - len(buffer)))
            buffer.extend(text)
        # Some runs carry an embedded carriage return, which would otherwise
        # survive into the middle of a reconstructed line.
        out.append("".join(buffer).replace("\r", " ").rstrip())
    return "\n".join(out)


def _pages(payload: bytes) -> list[str]:
    """Each of a PDF's content streams as text.

    Scans for deflate streams rather than walking the page tree: these
    reports put their objects in compressed object streams, and the pages
    are found by the table heading they carry anyway.

    `BT` is required as well as a show operator, because these PDFs embed
    font programs whose compressed bytes can contain `TJ` by chance, and a
    font program read as a page yields nonsense runs.
    """
    out = []
    for match in re.finditer(rb"stream\r?\n", payload):
        start = match.end()
        end = payload.find(b"endstream", start)
        try:
            # decompressobj, not decompress: trailing bytes after the deflate
            # data must not discard the page.
            raw = zlib.decompressobj().decompress(payload[start:end])
        except zlib.error:
            continue
        if b"BT" not in raw or (b"TJ" not in raw and b"Tj" not in raw):
            continue
        text = _text(raw)
        if text.strip():
            out.append(text)
    return out


def _number(token: str) -> int:
    return int(token.replace(",", ""))


def _is_number(token: str) -> bool:
    return bool(re.fullmatch(r"-?[\d,]+", token)) and any(c.isdigit() for c in token)


def _table(pages, table: int, month: datetime.date) -> dict[str, int]:
    """One table's flared volume per district, in Mcf for the month.

    Raises on anything unexpected. A report that stops carrying the column,
    moves it, or turns out to be a different month must fail here, where it
    is obvious, rather than yield a short panel that reads as a quiet month.
    """
    # The title line, alone on its line -- not a cross-reference. Tables 2
    # and 3 both end with "SEE TABLE 4 FOR ANALYSIS BY COMMISSION
    # DISTRICTS.", so matching "TABLE 4" anywhere picks the wrong page.
    title = re.compile(rf"^\s*TABLE\s+{table}\s*$", re.M)
    text = next((page for page in pages if title.search(page)), None)
    if text is None:
        raise ValueError(
            f"report layout changed -- no page carries a 'TABLE {table}' "
            f"heading of its own"
        )

    found = _MONTH_IN_REPORT.search(text)
    if found is None:
        raise ValueError(
            f"report layout changed -- table {table} names no month"
        )
    printed = datetime.date(int(found.group(2)), _MONTHS[found.group(1)], 1)
    if printed != month:
        raise ValueError(
            f"wrong month: table {table} of this report is for "
            f"{printed:%B %Y}, not the requested {month:%B %Y}. The RRC's "
            f"index links its 'June 2025' cell to a duplicate of the June "
            f"2024 report, so a label is not evidence."
        )

    header = next(
        (line for line in text.split("\n") if line.split()[-1:] == ["FLARED"]),
        None,
    )
    if header is None:
        raise ValueError(
            f"report layout changed -- table {table} has no column ending in "
            f"'FLARED'; the flared volume is the rightmost column and its "
            f"header is the only thing that pins it there"
        )

    rows: dict[str, int] = {}
    total = None
    for line in text.split("\n"):
        tokens = line.split()
        if not tokens:
            continue
        if tokens[0] in DISTRICTS and len(tokens) > 2 and all(
            _is_number(token) for token in tokens[1:]
        ):
            rows[tokens[0]] = _number(tokens[-1])
        elif rows and total is None:
            body = tokens[1:] if tokens[0] == "TOTAL" else tokens
            if body and all(_is_number(token) for token in body):
                total = _number(body[-1])

    if not rows:
        raise ValueError(
            f"report layout changed -- table {table} has no district rows"
        )
    if total is None:
        raise ValueError(
            f"report layout changed -- table {table} prints no total row, so "
            f"the flared column cannot be checked against the report's own "
            f"footing"
        )
    if sum(rows.values()) != total:
        raise ValueError(
            f"table {table} does not foot: the district rows sum to "
            f"{sum(rows.values()):,} Mcf but the report totals {total:,}. "
            f"The flared column is the rightmost, so a layout shift moves it "
            f"silently onto the carbon-black column, which is identically "
            f"zero and would read as 'nothing was flared'."
        )
    return rows


def _parse(payload: bytes, month: datetime.date) -> pd.DataFrame:
    """One month's report as flared volume per district per gas source."""
    pages = _pages(payload)
    days = calendar.monthrange(month.year, month.month)[1]
    records = []
    for source, table in TABLES.items():
        for district, mcf in _table(pages, table, month).items():
            records.append({
                "district": district,
                "month": pd.Timestamp(month),
                "gas_source": source,
                "flared_mcf": mcf,
                "flared_bcf_d": mcf / MCF_PER_BCF / days,
            })
    return pd.DataFrame.from_records(records, columns=list(COLUMNS))


def _index(fetch=None) -> dict[datetime.date, str]:
    """Each published month mapped to its report URL.

    The index is not cached: it gains a row whenever the RRC publishes, so a
    cached copy would hide exactly the month a caller came for. A month
    listed without a link — July to December 2025 are plain cells — is
    absent rather than given an invented URL.
    """
    payload = (fetch or _get)(MONTHLY_SUMMARY_INDEX)
    out: dict[datetime.date, str] = {}
    for match in _ANCHOR.finditer(payload):
        href = match.group(1).decode("latin-1", "replace")
        if not href.lower().endswith(".pdf"):
            continue
        label = html.unescape(
            re.sub(r"<[^>]+>", "", match.group(2).decode("latin-1", "replace"))
        ).strip()
        named = _LABEL.match(" ".join(label.split()))
        if named is None:
            continue
        month = datetime.date(int(named.group(2)), _MONTHS[named.group(1).upper()], 1)
        # First wins: the page is newest-first, and it carries a stale
        # duplicate label ("March 2016" twice, the second being 2015).
        out.setdefault(month, href if href.startswith("http") else HOST + href)
    if not out:
        raise ValueError(
            "index layout changed -- no month-labelled PDF links found on "
            f"{MONTHLY_SUMMARY_INDEX}"
        )
    return out


def _empty() -> pd.DataFrame:
    return pd.DataFrame({column: pd.Series(dtype="object") for column in COLUMNS})


def monthly_flaring(start, end, districts=PERMIAN_DISTRICTS, fetch=None,
                    cache=None) -> pd.DataFrame:
    """Flared and vented gas per district per month, in Mcf and Bcf/d.

    Returns an empty frame with `COLUMNS` when the RRC is unreachable —
    never raises — because the Waha model has to work without it. A month
    that fails is skipped, not fatal: one reset connection must not discard
    the months that did load.

    **Every skipped month is recorded in `frame.attrs["skipped"]`** as
    `(month, reason)`, the known-unreachable sources in
    `frame.attrs["unreachable"]`, and a scrape where *nothing* loaded warns.
    `_table` raises on a layout change precisely so it is loud; swallowing
    that here would make a changed report indistinguishable from a basin
    that flared nothing — the silent-empty failure this module exists to
    avoid.

    `districts` defaults to the Permian. Pass `DISTRICTS` for the whole
    state; the footing check runs on all districts either way, before the
    filter, so narrowing the result never weakens the guard.
    """
    fetch = fetch or _get
    try:
        index = _index(fetch=fetch)
        index_error = None
    except Exception as exc:  # noqa: BLE001 -- must never raise into a model
        index, index_error = {}, f"{type(exc).__name__}: {exc}"

    frames, skipped = [], []
    for stamp in pd.date_range(start=start, end=end, freq="MS"):
        month = stamp.date()
        try:
            if index_error is not None:
                raise LookupError(f"the report index is unreadable: {index_error}")
            if month > SUSPENDED_AFTER:
                raise LookupError(SUSPENSION_REASON)
            if month not in index:
                raise LookupError(
                    f"the index lists no report for {month:%B %Y}; the RRC "
                    f"publishes months as cells that gain a link only once "
                    f"the report exists"
                )
            payload = _cached(index[month], "monthly_summary", month, fetch, cache)
            frames.append(_parse(payload, month))
        except Exception as exc:  # noqa: BLE001 -- must never raise into a model
            skipped.append((month, f"{type(exc).__name__}: {exc}"))

    if skipped and not frames:
        warnings.warn(
            f"rrc flaring: every one of {len(skipped)} month(s) was skipped, "
            f"so this empty frame means 'we could not read the RRC', NOT "
            f"'nothing was flared'. First reason: {skipped[0][1]}",
            UserWarning,
            stacklevel=2,
        )

    frame = pd.concat(frames, ignore_index=True) if frames else _empty()
    if not frame.empty and districts is not None:
        frame = frame[frame.district.isin(districts)].reset_index(drop=True)
    frame.attrs["skipped"] = skipped
    frame.attrs["unreachable"] = dict(UNREACHABLE)
    return frame


def permian_flaring(frame: pd.DataFrame) -> pd.Series:
    """Permian flaring as Bcf/d, indexed by month.

    Both gas sources are summed: a flare does not care whether the gas came
    up a gas well or alongside oil, and the disposal stack is about the
    total that had nowhere better to go.

    An empty frame gives an empty series, never a zero. A zero would assert
    that the Permian flared nothing; the honest statement is that we could
    not read the report.
    """
    if frame.empty:
        return pd.Series(
            dtype="float64",
            index=pd.DatetimeIndex([], name="month"),
            name="flared_bcf_d",
        )
    keep = frame[frame.district.isin(PERMIAN_DISTRICTS)]
    return keep.groupby("month").flared_bcf_d.sum().rename("flared_bcf_d")
