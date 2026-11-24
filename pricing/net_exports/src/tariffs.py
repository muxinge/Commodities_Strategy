"""Interstate pipeline tariffs — the variable charge, and only that.

The Waha gas price model is a **disposal LP**. Permian associated gas arrives
whether or not anyone wants it, and the producer picks where to send it to
lose least money. Each route's rung on the merit order is its netback,
``destination price - variable tariff``, and the dual on the balance
constraint is the Waha price. This module supplies the tariff.

**The demand charge is not the tariff.**
A FERC transportation rate has two parts and only one of them is a cost of
flowing gas:

*Reservation (demand) charge* — ``$/Dth of contract quantity``, paid every
month whether or not a molecule moves. For a dispatch decision it is
**sunk**. It belongs in a decision about whether to *hold* capacity, never in
a decision about whether to *use* it.

*Commodity (usage) charge plus fuel retention* — ``$/Dth actually
transported``, plus a percentage of the gas kept in kind to run the
compressors. This, and nothing else, is the marginal cost of moving one more
Dth, and it is what the LP objective takes.

The published rates make the distinction easy to get wrong, because FERC caps
an interruptible rate at the **100% load factor firm rate**: the IT ceiling
is the firm reservation charge plus the firm usage charge, so the ceiling has
the sunk charge baked inside it. On Transwestern's East of Thoreau to
California path the ITS-1 maximum is $0.4571/Dth, which is exactly the FTS-1
reservation charge of $0.4326 plus its $0.0245 usage rate; on El Paso's Texas
zone the IT-1 maximum of $0.2293 is the FT-1 daily reservation maximum of
$0.2216 plus its $0.0077 usage rate. Both identities hold to the cent, and
both are checked in the tests. **Put the ceiling in a marginal-cost objective
and a route is 18x too expensive to use.** So ``usage_usd_per_dth`` — the
column the objective reads — is the *minimum*/commodity component, which is
also the floor a pipeline will discount interruptible service to when it has
spare capacity. ``usage_max_usd_per_dth`` is kept beside it as the congested
ceiling, and the demand charge is kept in a column that
``OBJECTIVE_COLUMNS`` deliberately excludes.

**What is reachable, probed 2026-11-22.**

*El Paso Natural Gas* publishes its entire FERC tariff as a keyless PDF at
``pipeline2.kindermorgan.com/Documents/EPNG/EPNG_EntireTariff.pdf`` (270
pages, 46MB). Kinder Morgan's portal reaches it only through an ASP.NET
``PDFView.aspx`` wrapper, but the underlying file is directly addressable.
Part II of that tariff is the Statement of Rates: Section 1.9 is the zonal
interruptible table, Sections 1.1-1.6 the per-zone firm pages, Section 3 the
fuel, L&U and electric power retentions. Reading it needs no credentials.
This is the pipeline whose *capacity* board ``ebb.py`` records as
unreachable; the tariff is a different document and it works.

*Transwestern* publishes its tariff at
``twtransfer.energytransfer.com/InfoPost/tariff/tw/TWTariff.pdf`` (246 pages,
12MB), linked from the iPost ``tariff/currently-effective-rates`` page that
``ebb.py`` already scrapes for capacity. Part IV is the currently effective
rates, by receipt area and delivery area. ``East of Thoreau`` is the tariff's
own name for the receipt zone that contains Waha, and only those rows are
Permian takeaway.

One modelling judgement is baked into the fuel column and should be visible:
El Paso posts mainline fuel, production-area fuel and L&U as three separate
retentions, and this module **adds them** for a haul that leaves the Permian
production area, on the reading that a Dth pays each retention it passes
through. A delivery inside the production area pays the production-area and
L&U retentions only. The components stay in
``frame.attrs["fuel_components"]`` so the sum can be re-examined without
re-reading the tariff. Transwestern posts a single already-combined
percentage per receipt-delivery pair and needs no such rule.

Neither document needs a PDF library: both are text, and ``_pdf_text``
decompresses the content streams with ``zlib`` from the standard library.
The cost is that the extracted text has the PDF's own broken word spacing
("Re s e rvation", "$  0 . 4 5 7 1"), which is why every parser here works on
whitespace-squashed text.

**What is not reachable, and will not become reachable.**
The pipelines that carry most Permian takeaway — Whistler, Gulf Coast
Express, Matterhorn and Permian Highway — are Texas intrastate lines. They
are not FERC-jurisdictional, so they file no tariff and publish no rate at
all; their rates are confidentially negotiated. ``OUT_OF_SCOPE`` records
that, because "we have no rate for this route" and "this route is free" are
opposite statements and an empty frame says the second one unless something
says otherwise. For those routes the only available estimate is
``implied_variable_tariff``, which reads the rate off the basis itself.

FERC's eTariff system is the system of record and was not used: it is a
filing system keyed on company and filing identifiers rather than on route,
with no documented query interface for "the currently effective commodity
rate from Waha to Ehrenberg". The pipelines' own postings carry the same
numbers in a form that can be parsed.

**Nothing here may raise into the model.** An unreachable tariff returns an
empty frame with the right columns, every skipped fetch and every missing
page lands in ``frame.attrs["skipped"]`` as ``(key, reason)``, and a scrape
where nothing loaded warns. The one thing that is loud is a layout change,
for the same reason as in ``ebb.py``: a short table that quietly drops three
routes looks exactly like a merit order with three fewer rungs.
"""
from __future__ import annotations

import datetime
import re
import time
import urllib.request
import warnings
import zlib
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pandas as pd

COLUMNS = (
    "pipeline",
    "rate_schedule",
    "receipt_zone",
    "delivery_zone",
    "effective_date",
    "usage_usd_per_dth",
    "usage_max_usd_per_dth",
    "epc_usd_per_dth",
    "fuel_retention_pct",
    "demand_charge_usd_per_dth_day",
    "source",
)

#: The columns that are a marginal cost of moving gas, and so the only ones a
#: dispatch objective may read. `netback` is built from exactly these.
OBJECTIVE_COLUMNS = (
    "usage_usd_per_dth",
    "epc_usd_per_dth",
    "fuel_retention_pct",
)

#: Paid whether or not gas flows, so excluded from any marginal cost. Carried
#: anyway: a reader who cannot see the demand charge cannot see that it was
#: left out on purpose, and the next person adds it back.
SUNK_COLUMNS = ("demand_charge_usd_per_dth_day",)

#: Tariffs that can be read without credentials. Each is the pipeline's own
#: FERC gas tariff, served as a PDF.
PIPELINES: dict[str, str] = {
    "el_paso": (
        "https://pipeline2.kindermorgan.com/Documents/EPNG/EPNG_EntireTariff.pdf"
    ),
    "transwestern": (
        "https://twtransfer.energytransfer.com/InfoPost/tariff/tw/TWTariff.pdf"
    ),
}

#: Permian takeaway that publishes no tariff, with the reason. These are not
#: unreachable sources; they are sources that do not exist. Recorded so an
#: empty result is never read as a zero tariff, which would put the route at
#: the top of the merit order.
OUT_OF_SCOPE: dict[str, str] = {
    "whistler": (
        "Texas intrastate, so not FERC-jurisdictional: files no tariff and "
        "publishes no rate. Its transportation rates are confidentially "
        "negotiated with shippers. Use implied_variable_tariff."
    ),
    "gulf_coast_express": (
        "Texas intrastate, so not FERC-jurisdictional: files no tariff and "
        "publishes no rate. Rates are confidentially negotiated. Use "
        "implied_variable_tariff."
    ),
    "matterhorn": (
        "Texas intrastate (Matterhorn Express), so not FERC-jurisdictional: "
        "files no tariff and publishes no rate. Rates are confidentially "
        "negotiated. Use implied_variable_tariff."
    ),
    "permian_highway": (
        "Texas intrastate, so not FERC-jurisdictional: files no tariff and "
        "publishes no rate. Rates are confidentially negotiated. Use "
        "implied_variable_tariff."
    ),
}

#: Transwestern's own name for the receipt area that contains Waha. The other
#: receipt areas on the same tariff pages -- San Juan, Phoenix, West of
#: Thoreau -- are not Permian takeaway and are dropped.
TRANSWESTERN_PERMIAN_RECEIPT = "East of Thoreau"

#: El Paso's zonal rates are indexed by delivery zone; the Permian enters
#: through the production-area fuel retention rather than through the rate.
EL_PASO_PERMIAN_RECEIPT = "Permian Basin"

#: Delivery areas as the Transwestern tariff names them, keyed on the
#: whitespace-squashed label the PDF yields. The extraction cannot restore
#: word boundaries the PDF destroyed ("Delivere d to San Juan"), so the
#: readable name comes from here and an unrecognised area is recorded as
#: skipped rather than guessed at.
#:
#: "except to" and "except for North of Blanco" are the same delivery area:
#: the interruptible pages word it one way and the firm pages the other.
#: Both are kept as the tariff writes them rather than silently merged,
#: because they are a San Juan destination and no Waha netback runs there.
TRANSWESTERN_DELIVERY_ZONES: dict[str, str] = {
    "WestofThoreauCalifornia": "West of Thoreau California",
    "WestofThoreauEastofCalifornia": "West of Thoreau East of California",
    "SanJuanexcepttoNorthofBlanco": "San Juan except to North of Blanco",
    "SanJuanexceptforNorthofBlanco": "San Juan except for North of Blanco",
    "SanJuanNorthofBlanco": "San Juan North of Blanco",
    "EastofThoreau": "East of Thoreau",
    "Phoenix": "Phoenix",
}

#: El Paso's Statement of Rates zone pages, keyed on the squashed page title,
#: with the tariff index section that carries each one's effective date. The
#: index numbers Part II Section 1.N as "2.1.N".
EL_PASO_ZONES: dict[str, tuple[str, str]] = {
    "PRODUCTIONAREA": ("Production Area", "2.1.1."),
    "TEXAS": ("Texas", "2.1.2."),
    "NEWMEXICO": ("New Mexico", "2.1.3."),
    "ARIZONA": ("Arizona", "2.1.4."),
    "NEVADA": ("Nevada", "2.1.5."),
    "CALIFORNIA": ("California", "2.1.6."),
}

#: Part II Section 1.9, "Interruptible and PAL Rates" -- the one page that
#: carries a usage rate for every delivery zone at once.
EL_PASO_INTERRUPTIBLE_SECTION = "2.1.9."

#: Part II Section 3, "Fuel, L&U and EPC Charges".
EL_PASO_FUEL_SECTION = "2.3."

#: The order of the four service columns on El Paso's zonal usage table.
#: The parser takes the first rate in each row, so this order is what makes
#: that the IT-1 rate -- only IT-1 is interruptible transportation, IHSW is
#: hourly swing and the PAL columns are parking and lending, which are not
#: transportation at all. Checked against the page header before any rate is
#: read, because a reordered table would quietly yield the wrong service.
EL_PASO_ZONAL_COLUMNS = ("IT-1", "IHSW", "PAL Parking", "PAL Lending")

AGENT = {"User-Agent": "Mozilla/5.0"}
ATTEMPTS = 3
TIMEOUT = 180
CACHE = Path(__file__).resolve().parent.parent / "data_cache" / "tariffs"

#: A rate line on a Transwestern currently-effective-rates page, after the
#: whitespace is squashed out. The tariff's five columns are base rate,
#: surcharges (nearly always a dash), maximum rate, minimum rate and maximum
#: fuel reimbursement; the dollar signs come and go between rows.
_RATE_LINE = re.compile(
    r"\$?(\d+\.\d{4})"
    r"(?:-|\$?\d+\.\d{4})?"
    r"\$?(\d+\.\d{4})"
    r"\$?(\d+\.\d{4})"
    r"(?:(\d+\.\d{1,2})%)?"
)

#: Three percentages in a row: collection period, volumetric true-up, total
#: retention. The total is the third, and it is the one that is charged.
_FUEL_LINE = r"(-?\d+\.\d{1,2})%(-?\d+\.\d{1,2})%(-?\d+\.\d{1,2})%"


def _get(url: str) -> bytes:
    """Fetch with retry. Catches OSError, which covers HTTPError, URLError,
    TimeoutError and ConnectionResetError. The timeout is generous because
    the El Paso tariff is a 46MB PDF."""
    for attempt in range(ATTEMPTS):
        try:
            request = urllib.request.Request(url, headers=AGENT)
            return urllib.request.urlopen(request, timeout=TIMEOUT).read()
        except OSError:
            if attempt == ATTEMPTS - 1:
                raise
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


# --- reading the PDFs ------------------------------------------------------


def _pdf_text(payload: bytes) -> str:
    """Every text-bearing content stream of a PDF, in file order.

    Both tariffs are text PDFs whose content streams are Flate-compressed, so
    `zlib` and a regex are enough and this module needs no PDF dependency.
    Returns an empty string for a payload that is not a readable PDF rather
    than raising: `_parse` is what complains, and what it says -- that the
    layout is not what we expect -- is the honest diagnosis either way.
    """
    out: list[str] = []
    for match in re.finditer(rb"stream\r?\n", payload):
        start = match.end()
        end = payload.find(b"endstream", start)
        if end < 0:
            continue
        data = payload[start:end]
        try:
            data = zlib.decompress(data)
        except zlib.error:
            try:
                data = zlib.decompressobj().decompress(data)
            except zlib.error:
                continue
        if b"BT" not in data:
            continue
        literals = re.findall(rb"\((?:\\.|[^\\()])*\)", data)
        if not literals:
            continue
        text = b" ".join(piece[1:-1] for piece in literals).decode("latin-1")
        # PDF literal strings escape the parentheses that tariff footnote
        # markers are made of; left escaped, no label matches.
        text = (
            text.replace(r"\(", "(").replace(r"\)", ")").replace("\\\\", "\\")
        )
        if text.strip():
            out.append(text)
    return " ".join(out)


def _squash(text: str) -> str:
    """`text` with every whitespace character removed.

    The PDFs break words wherever the typesetter moved the pen -- "Daily
    Re s e rvation", "$  0 . 4 5 7 1", "Delivere d to San Juan" -- so no
    label and no number can be matched in the extracted text as it stands.
    Squashing is what makes both matchable, and it is why the readable zone
    names come from a lookup rather than from the page.
    """
    return re.sub(r"\s+", "", text)


def _footnotes_stripped(label: str) -> str:
    return re.sub(r"\(\d+\)", "", label)


def _rate_fields(block: str, label: str) -> dict[str, float] | None:
    """One rate line's base, maximum, minimum and fuel columns."""
    match = re.search(label, block)
    if match is None:
        return None
    fields = _RATE_LINE.match(block, match.end())
    if fields is None:
        return None
    fuel = fields.group(4)
    return {
        "base": float(fields.group(1)),
        "maximum": float(fields.group(2)),
        "minimum": float(fields.group(3)),
        "fuel_pct": float(fuel) if fuel is not None else np.nan,
    }


# --- the tariff index, which is where the effective dates live -------------


def _el_paso_effective_date(squashed: str, section: str) -> pd.Timestamp:
    """The effective date of one tariff section, from the document index.

    El Paso's Statement of Rates pages do not carry their own effective
    date; the index at the front of the tariff does, as
    "Section 2.1.9. Version 18.0.0 January 1, 2025".
    """
    pattern = (
        r"Section" + re.escape(section) + r"Version[0-9.]+"
        r"([A-Z][a-z]+)(\d{1,2}),(\d{4})"
    )
    match = re.search(pattern, squashed)
    if match is None:
        raise ValueError(
            f"el_paso: tariff layout changed -- the index has no effective "
            f"date for section {section}"
        )
    month, day, year = match.groups()
    return pd.Timestamp(
        datetime.datetime.strptime(f"{month} {day} {year}", "%B %d %Y")
    )


def _transwestern_effective_date(squashed: str, schedule: str) -> pd.Timestamp:
    """The effective date of one rate schedule, from the document index.

    Transwestern's index reads "5. Rate Schedule ITS-1 - Currently Effective
    Rates - 7.0.0 - 8/1/2023". The pages themselves state it too, but with
    the month spelled out and letter-spaced ("Au g u st  1 ,  2 0 2 3"),
    which is a worse thing to parse than a slashed date.
    """
    label = "FTS-1andLFT" if schedule == "FTS-1" else f"RateSchedule{schedule}"
    pattern = (
        re.escape(label)
        + r"-CurrentlyEffectiveRates-[0-9.]+-(\d{1,2})/(\d{1,2})/(\d{4})"
    )
    match = re.search(pattern, squashed)
    if match is None:
        raise ValueError(
            f"transwestern: tariff layout changed -- the index has no "
            f"effective date for rate schedule {schedule}"
        )
    month, day, year = (int(part) for part in match.groups())
    return pd.Timestamp(year=year, month=month, day=day)


# --- El Paso ---------------------------------------------------------------


def _el_paso_fuel(pages: list[str]) -> dict[str, float]:
    """The retention components of a Permian-to-market haul, in percent.

    El Paso posts these as separate retentions that stack: mainline fuel for
    the haul itself, production area fuel for the gathering end, and L&U
    across the system. The electric power cost is a volumetric dollar charge
    rather than a retention, and it is variable, so it rides along here and
    is added to the objective separately.
    """
    for page in pages:
        if "FUEL,L&UandEPCCHARGES" not in page:
            continue
        mainline = re.search(r"MainlineFuel" + _FUEL_LINE, page)
        permian = re.search(r"PermianBasin" + _FUEL_LINE, page)
        lost = re.search(r"L&U\d*/?" + _FUEL_LINE, page)
        epc = re.search(r"PermianBasin\$(\d+\.\d{4})", page)
        if not (mainline and permian and lost and epc):
            raise ValueError(
                "el_paso: tariff layout changed -- the Fuel, L&U and EPC "
                "statement no longer has a mainline, Permian production area, "
                "L&U and electric power row"
            )
        return {
            "mainline": float(mainline.group(3)),
            "permian_production_area": float(permian.group(3)),
            "lost_and_unaccounted": float(lost.group(3)),
            "epc_usd_per_dth": float(epc.group(1)),
        }
    raise ValueError(
        "el_paso: tariff layout changed -- no Fuel, L&U and EPC statement of "
        "rates page in the document"
    )


def _el_paso_interruptible(pages: list[str]) -> dict[str, tuple[float, float]]:
    """Each delivery zone's IT-1 minimum and maximum daily usage rate.

    One page carries every zone, which is why the interruptible table is the
    cheapest thing in either tariff to keep current.
    """
    header = "".join(EL_PASO_ZONAL_COLUMNS).replace(" ", "")
    for page in pages:
        if "ZONALRATES-DailyUsage" not in page:
            continue
        if re.search(r"IT-1\d*/?" + re.escape(header[4:]), page) is None:
            raise ValueError(
                f"el_paso: tariff layout changed -- the zonal usage table no "
                f"longer runs {', '.join(EL_PASO_ZONAL_COLUMNS)} across, so "
                f"the first rate in each row is no longer the IT-1 rate"
            )
        rates: dict[str, tuple[float, float]] = {}
        for key, (zone, _) in EL_PASO_ZONES.items():
            squashed_zone = zone.replace(" ", "")
            match = re.search(
                re.escape(squashed_zone)
                + r"Maximum(?:\$(\d+\.\d{4})|N/A)"
                r".*?Minimum(?:\$(\d+\.\d{4})|N/A)",
                page,
            )
            if match is None or match.group(1) is None:
                continue
            rates[zone] = (float(match.group(2)), float(match.group(1)))
        if not rates:
            raise ValueError(
                "el_paso: tariff layout changed -- the zonal interruptible "
                "usage table has no recognisable delivery zone rows"
            )
        return rates
    raise ValueError(
        "el_paso: tariff layout changed -- no zonal interruptible usage "
        "table (Part II Section 1.9) in the document"
    )


def _el_paso_firm(pages: list[str]) -> dict[str, tuple[float, float]]:
    """Each delivery zone's FT-1 daily reservation maximum and usage rate.

    The reservation charge is read so that it can be seen to be excluded.
    El Paso posts both a monthly and a daily reservation rate; the daily one
    is taken, because Transwestern posts only a daily one and a merit order
    cannot mix the two units.
    """
    found: dict[str, tuple[float, float]] = {}
    for page in pages:
        header = re.search(r"\)?([A-Z]+)RATES\d+/FT-1", page)
        if header is None or header.group(1) not in EL_PASO_ZONES:
            continue
        zone, _ = EL_PASO_ZONES[header.group(1)]
        reservation = re.search(r"DailyReservation\d+/Maximum\$(\d+\.\d{4})", page)
        usage = re.search(r"USAGERATES-DAILY\d+/Maximum\$(\d+\.\d{4})", page)
        if reservation is None or usage is None:
            raise ValueError(
                f"el_paso: tariff layout changed -- the {zone} rate page has "
                f"no daily reservation maximum or no daily usage maximum"
            )
        found[zone] = (float(usage.group(1)), float(reservation.group(1)))
    return found


def _parse_el_paso(text: str) -> pd.DataFrame:
    squashed = _squash(text)
    pages = re.split(
        r"(?=STATEMENTOFRATESFORTRANSPORTATIONOFNATURALGAS)", squashed
    )
    fuel = _el_paso_fuel(pages)
    interruptible = _el_paso_interruptible(pages)
    firm = _el_paso_firm(pages)

    def retention(zone: str) -> float:
        inside = zone == "Production Area"
        return (
            fuel["permian_production_area"]
            + fuel["lost_and_unaccounted"]
            + (0.0 if inside else fuel["mainline"])
        )

    rows: list[dict] = []
    skipped: list[tuple[str, str]] = []
    it_date = _el_paso_effective_date(squashed, EL_PASO_INTERRUPTIBLE_SECTION)
    for zone, (minimum, maximum) in interruptible.items():
        rows.append({
            "pipeline": "el_paso",
            "rate_schedule": "IT-1",
            "receipt_zone": EL_PASO_PERMIAN_RECEIPT,
            "delivery_zone": zone,
            "effective_date": it_date,
            "usage_usd_per_dth": minimum,
            "usage_max_usd_per_dth": maximum,
            "epc_usd_per_dth": fuel["epc_usd_per_dth"],
            "fuel_retention_pct": retention(zone),
            # Interruptible service reserves nothing, so there is no
            # reservation charge to exclude. Absent, not zero.
            "demand_charge_usd_per_dth_day": np.nan,
            "source": (
                "EPNG FERC tariff Part II Sec. 1.9, Interruptible and PAL "
                "Rates (zonal daily usage), with Sec. 3 fuel and L&U"
            ),
        })
    for key, (zone, section) in EL_PASO_ZONES.items():
        if zone not in firm:
            skipped.append((
                f"el_paso FT-1 {zone}",
                f"no zone page titled {key} RATES in the tariff document, so "
                f"this zone has no firm rate here -- not a zero one",
            ))
            continue
        usage, reservation = firm[zone]
        rows.append({
            "pipeline": "el_paso",
            "rate_schedule": "FT-1",
            "receipt_zone": EL_PASO_PERMIAN_RECEIPT,
            "delivery_zone": zone,
            "effective_date": _el_paso_effective_date(squashed, section),
            "usage_usd_per_dth": usage,
            "usage_max_usd_per_dth": usage,
            "epc_usd_per_dth": fuel["epc_usd_per_dth"],
            "fuel_retention_pct": retention(zone),
            "demand_charge_usd_per_dth_day": reservation,
            "source": (
                f"EPNG FERC tariff Part II Sec. {section[2:]} {zone} Rates, "
                f"with Sec. 3 fuel and L&U"
            ),
        })
    frame = pd.DataFrame(rows, columns=list(COLUMNS))
    frame.attrs["skipped"] = skipped
    frame.attrs["fuel_components"] = fuel
    frame.attrs["fuel_effective_date"] = _el_paso_effective_date(
        squashed, EL_PASO_FUEL_SECTION
    )
    return frame


# --- Transwestern ----------------------------------------------------------


def _transwestern_blocks(squashed: str):
    """Every (delivery zone, rate block) pair on a currently-effective-rates
    page whose receipt area is the Permian one.

    Yields the squashed rate block and the squashed delivery-area label, so
    the caller can look the label up rather than try to unbreak the PDF's
    word spacing.
    """
    for page in re.split(r"(?=TranswesternPipelineCompany,LLCPartIV)", squashed):
        schedule = re.search(r"GasTariff\d+\.(?:RateSchedule)?([A-Z]{2,4}-\d+)", page)
        if schedule is None:
            continue
        marks = [
            (m.start(), m.end(), m.group())
            for m in re.finditer(r"Deliveredto|Receivedfrom", page)
        ]
        delivery: str | None = None
        for position, (start, end, kind) in enumerate(marks):
            stop = marks[position + 1][0] if position + 1 < len(marks) else len(page)
            if kind == "Deliveredto":
                delivery = _footnotes_stripped(page[end:stop])
            elif delivery is not None:
                receipt = _footnotes_stripped(page[end:stop])
                squashed_receipt = TRANSWESTERN_PERMIAN_RECEIPT.replace(" ", "")
                if receipt.startswith(squashed_receipt):
                    yield schedule.group(1), delivery, page[end:stop]


def _parse_transwestern(text: str) -> pd.DataFrame:
    squashed = _squash(text)
    rows: list[dict] = []
    skipped: list[tuple[str, str]] = []
    dates: dict[str, pd.Timestamp] = {}
    for schedule, delivery, block in _transwestern_blocks(squashed):
        zone = TRANSWESTERN_DELIVERY_ZONES.get(delivery)
        if zone is None:
            skipped.append((
                f"transwestern {schedule} {delivery}",
                "delivery area is not in TRANSWESTERN_DELIVERY_ZONES, so its "
                "readable name is unknown and the row is left out rather "
                "than guessed at",
            ))
            continue
        usage = _rate_fields(block, r"UsageRate(?:\(\d+\))*")
        if usage is None:
            continue
        if schedule not in dates:
            dates[schedule] = _transwestern_effective_date(squashed, schedule)
        reservation = _rate_fields(block, r"ReservationRate(?:\(\d+\))*")
        rows.append({
            "pipeline": "transwestern",
            "rate_schedule": schedule,
            "receipt_zone": TRANSWESTERN_PERMIAN_RECEIPT,
            "delivery_zone": zone,
            "effective_date": dates[schedule],
            # On an interruptible schedule the minimum is the floor the
            # pipeline discounts to when it has room, and it equals the firm
            # commodity rate. That is the marginal cost; the maximum is the
            # 100% load factor ceiling and carries the demand charge inside.
            "usage_usd_per_dth": usage["minimum"],
            "usage_max_usd_per_dth": usage["maximum"],
            # Transwestern levies no electric power charge. A real zero.
            "epc_usd_per_dth": 0.0,
            "fuel_retention_pct": usage["fuel_pct"],
            "demand_charge_usd_per_dth_day": (
                reservation["maximum"] if reservation else np.nan
            ),
            "source": (
                f"Transwestern FERC tariff Part IV, Currently Effective "
                f"Rates, Rate Schedule {schedule}, received from "
                f"{TRANSWESTERN_PERMIAN_RECEIPT}"
            ),
        })
    if not rows:
        raise ValueError(
            "transwestern: tariff layout changed -- no currently-effective-"
            "rates page yields a usage rate for a "
            f"{TRANSWESTERN_PERMIAN_RECEIPT} receipt"
        )
    frame = pd.DataFrame(rows, columns=list(COLUMNS))
    frame.attrs["skipped"] = skipped
    return frame


_PARSERS = {"el_paso": _parse_el_paso, "transwestern": _parse_transwestern}


def _parse(text: str, pipeline: str) -> pd.DataFrame:
    """One pipeline's tariff as variable-charge rows per route.

    Raises on a layout change. A tariff page that stops saying "Usage Rate"
    has been restructured, and returning the routes that still parse would
    silently shrink the merit order instead of saying the source moved.
    """
    return _PARSERS[pipeline](text)


# --- the cache -------------------------------------------------------------


def _cache_path(pipeline: str, rate_schedule: str, effective_date,
                cache=None) -> Path:
    """Where one schedule's parsed rows live, keyed on `(pipeline,
    rate_schedule, effective_date)`.

    All three belong in the key. Without the pipeline the two tariffs would
    read each other's rows; without the schedule a firm page would overwrite
    an interruptible one, which is exactly the confusion this module exists
    to prevent; without the date a re-filed rate would be served from a stale
    file forever.
    """
    stamp = pd.Timestamp(effective_date).strftime("%Y-%m-%d")
    slug = re.sub(r"[^A-Za-z0-9-]+", "-", rate_schedule)
    return (cache or CACHE) / pipeline / f"{slug}_{stamp}.csv"


def _read_cache(pipeline: str, cache=None) -> pd.DataFrame | None:
    root = (cache or CACHE) / pipeline
    if not root.is_dir():
        return None
    frames = [
        pd.read_csv(path, parse_dates=["effective_date"])
        for path in sorted(root.glob("*.csv"))
    ]
    if not frames:
        return None
    frame = pd.concat(frames, ignore_index=True)[list(COLUMNS)]
    frame.attrs["skipped"] = []
    frame.attrs["from_cache"] = str(root)
    return frame


def _write_cache(frame: pd.DataFrame, pipeline: str, cache=None) -> None:
    for (schedule, effective), group in frame.groupby(
        ["rate_schedule", "effective_date"], sort=True
    ):
        path = _cache_path(pipeline, schedule, effective, cache)
        path.parent.mkdir(parents=True, exist_ok=True)
        group.to_csv(path, index=False)


def _empty() -> pd.DataFrame:
    return pd.DataFrame({name: pd.Series(dtype="object") for name in COLUMNS})


# --- the public source -----------------------------------------------------


def variable_tariffs(pipeline: str, fetch=None, cache=None,
                     refresh: bool = False) -> pd.DataFrame:
    """The variable charge per route for one pipeline, in $/Dth and percent.

    Returns an empty frame with `COLUMNS` when the tariff cannot be read, and
    never raises, because the price model has to run without it. The empty
    frame has **no rows**, not rows of zero: a zero tariff would make a route
    free and sort it to the top of the merit order, which is the one answer
    that is certainly wrong.

    Every failure lands in `frame.attrs["skipped"]` as `(key, reason)` --
    both a fetch that failed and a zone page that was not in the document --
    and a call where nothing loaded warns. A layout change inside `_parse` is
    caught here and recorded, so it reads as "we could not read the tariff"
    rather than as a short merit order.

    The objective must read only `OBJECTIVE_COLUMNS`; see this module's
    docstring and `netback`.
    """
    if pipeline in OUT_OF_SCOPE:
        frame = _empty()
        frame.attrs["skipped"] = []
        frame.attrs["out_of_scope"] = OUT_OF_SCOPE[pipeline]
        return frame
    if pipeline not in PIPELINES:
        raise ValueError(
            f"unknown pipeline {pipeline!r}; tariffs are published for "
            f"{sorted(PIPELINES)}, and {sorted(OUT_OF_SCOPE)} publish none"
        )
    if not refresh:
        cached = _read_cache(pipeline, cache)
        if cached is not None:
            return cached
    skipped: list[tuple[str, str]] = []
    frame = None
    try:
        payload = (fetch or _get)(PIPELINES[pipeline])
        frame = _parse(_pdf_text(payload), pipeline)
        skipped.extend(frame.attrs.get("skipped", []))
    except Exception as exc:  # noqa: BLE001 -- must never raise into the model
        skipped.append((pipeline, f"{type(exc).__name__}: {exc}"))
    if frame is None or frame.empty:
        warnings.warn(
            f"{pipeline}: the tariff was skipped ({len(skipped)} reason(s)), "
            f"so this empty frame means 'we could not read the tariff', NOT "
            f"'the tariff is zero'. First reason: "
            f"{skipped[0][1] if skipped else 'no rows parsed'}",
            UserWarning,
            stacklevel=2,
        )
        empty = _empty()
        empty.attrs["skipped"] = skipped
        return empty
    _write_cache(frame, pipeline, cache)
    frame.attrs["skipped"] = skipped
    return frame


def netback(frame: pd.DataFrame, destination_prices) -> pd.Series:
    """Each route's netback in $/Dth received, indexed
    `(pipeline, rate_schedule, delivery_zone)`.

    ``destination_price * (1 - fuel) - usage - epc``. Fuel is retained in
    kind on the receipt quantity, so a Dth handed to the pipeline arrives as
    ``1 - fuel`` Dth of saleable gas; the dollar charges are per Dth.

    Built from `OBJECTIVE_COLUMNS` alone, by construction. The demand charge
    cannot enter this number without someone editing that tuple, which is
    the point: a reservation charge is paid whether or not this route is
    dispatched, so it cannot change which route is cheapest to dispatch.

    `destination_prices` is a scalar or a mapping of delivery zone to price.
    A route whose destination has no price is **dropped**, not priced at
    zero -- a zero destination price would make the route look like the most
    expensive disposal available, and a zero netback like the cheapest.
    """
    if frame.empty:
        return pd.Series(
            dtype="float64",
            index=pd.MultiIndex.from_arrays(
                [[], [], []],
                names=["pipeline", "rate_schedule", "delivery_zone"],
            ),
        )
    if isinstance(destination_prices, (int, float, np.floating)):
        price = pd.Series(
            float(destination_prices), index=frame.index, dtype="float64"
        )
    else:
        price = frame.delivery_zone.map(dict(destination_prices)).astype("float64")
    keep = price.notna()
    priced = frame[keep]
    value = (
        price[keep] * (1.0 - priced.fuel_retention_pct.astype(float) / 100.0)
        - priced.usage_usd_per_dth.astype(float)
        - priced.epc_usd_per_dth.astype(float).fillna(0.0)
    )
    return pd.Series(
        value.to_numpy(),
        index=pd.MultiIndex.from_arrays(
            [priced.pipeline, priced.rate_schedule, priced.delivery_zone],
            names=["pipeline", "rate_schedule", "delivery_zone"],
        ),
        name="netback_usd_per_dth",
    )


# --- the inference fallback ------------------------------------------------


class ImpliedTariff(NamedTuple):
    """A variable tariff read off the basis instead of off a tariff sheet."""

    usd_per_dth: float
    n_slack: int
    n_total: int
    spread_sd: float
    basis: str


def implied_variable_tariff(waha_prices, destination_prices, utilisation,
                            slack_threshold: float = 0.95) -> ImpliedTariff:
    """The variable tariff a route's own basis implies, from slack months.

    **This is how the intrastate routes actually get solved.** When a route
    has spare capacity the arbitrage is open, so a shipper will keep moving
    gas until ``P_waha = P_destination - variable_tariff``: in an uncongested
    month the observed spread *is* the variable tariff, and nothing else.
    Whistler, Gulf Coast Express, Matterhorn and Permian Highway publish no
    rate at all -- they are intrastate and negotiate confidentially -- so
    this is the only estimate available for the pipelines that carry most of
    the basin's gas.

    When the route is congested the spread is the shadow price of the
    constraint instead, which is the quantity the LP is meant to *produce*.
    Fitting a tariff to congested months would hand the model its own answer
    back, so months at or above `slack_threshold` utilisation are dropped.

    The estimate is the **median** spread across slack months, not the mean:
    a monthly index average is noisy, utilisation is itself an estimate, and
    one mislabelled month should not move a route's rung on the merit order.
    `spread_sd` is reported beside it because a wide spread across slack
    months means the identification failed, and a point estimate alone would
    hide that.

    Returns `nan` with `n_slack == 0` and a warning when no month is slack.
    Not zero: the same rule as an empty frame.

    **Tested against synthetic input only.** This repo does not yet hold
    destination prices for any of these delivery zones, so what is verified
    here is the arithmetic and the handling of congestion -- not that the
    estimate recovers a tariff anyone has published.
    """
    if not 0.0 < slack_threshold <= 1.0:
        raise ValueError(
            f"slack_threshold must be in (0, 1]; got {slack_threshold!r}. It "
            f"is a utilisation, not a percentage."
        )
    waha = pd.Series(waha_prices).astype(float)
    destination = pd.Series(destination_prices).astype(float)
    used = pd.Series(utilisation).astype(float)
    # Utilisation comes from the capacity series and prices from a terminal
    # pull. Reindexing one onto the other would pair a month's price with
    # another month's utilisation, so only months in all three are used.
    common = waha.index.intersection(destination.index).intersection(used.index)
    waha, destination, used = waha[common], destination[common], used[common]
    spread = (destination - waha).dropna()
    slack = spread[used.reindex(spread.index) < slack_threshold]
    basis = (
        "inferred from the Waha-to-destination spread in months when the "
        f"route ran below {slack_threshold:.0%} utilisation; not a published "
        "rate"
    )
    if slack.empty:
        warnings.warn(
            f"no slack month in {len(common)} observation(s) below "
            f"{slack_threshold:.0%} utilisation, so the implied tariff is nan "
            f"rather than 0.0 -- a zero tariff would make this route free",
            UserWarning,
            stacklevel=2,
        )
        return ImpliedTariff(np.nan, 0, len(common), np.nan, basis)
    return ImpliedTariff(
        float(slack.median()),
        int(slack.size),
        int(len(common)),
        float(slack.std(ddof=1)) if slack.size > 1 else np.nan,
        basis,
    )
