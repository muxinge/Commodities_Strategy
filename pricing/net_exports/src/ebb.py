"""Pipeline Electronic Bulletin Boards — the only free view of outages.

FERC-jurisdictional pipelines must post operationally available capacity on
an EBB. That is the one public source for the thing the monthly balance
cannot see: a **derate**, where a pipe temporarily cannot carry what it was
built for. Within-month regime switching in Waha basis comes from outages,
and a step-function capacity series has none, so this is what would make a
daily binding indicator possible at all.

**What the boards actually give, probed 2026-11-21:**

*Transwestern* (Energy Transfer iPost) serves a keyless CSV per gas day at
``/ipost/capacity/operationally-available?asset=TW&gasDay=MM/DD/YYYY&f=csv``,
with design (``DC``), operating (``OPC``), scheduled (``TSQ``) and
operationally available (``OAC``) capacity per location. History reaches back to at
least 2023-04. 34 of its 109 locations are in the ``WEST TEXAS`` zone,
including ``ENTERPRISE WAHA PECOS``. This works.

*El Paso Natural Gas* (Kinder Morgan ``pipeline2``) does not. Its
``Capacity/OpAvailPoint.aspx`` page is ASP.NET WebForms behind
``__VIEWSTATE``, serves no CSV, and exposes no date parameter, so historical
days are not addressable by URL. It is recorded in ``UNREACHABLE`` rather
than quietly returning nothing, because an empty frame with no explanation
reads as "no outages" — the opposite of what we know.

That matters for scope: EPNG is 3.946 Bcf/d of the EBB-observable legs and
Transwestern only 0.987, so this covers the *smaller* of the two. Against
total Permian takeaway of 25.254 Bcf/d, Transwestern alone is about 3.9%.

**Nothing here may raise into the capacity series.** An unreachable board, a
bad day, a changed layout on one date: all return or skip, never propagate.
A scraper that raised would turn an exploratory source into a load-bearing
one, and the whole design rests on the capacity series working without it.
"""
from __future__ import annotations

import datetime
import io
import time
import urllib.error
import urllib.request
import warnings
from pathlib import Path

import pandas as pd

COLUMNS = (
    "pipeline",
    "point",
    "as_of",
    "available_bcf_d",
    "design_bcf_d",
    "operating_bcf_d",
    "scheduled_bcf_d",
)

#: Boards that serve a parseable, date-addressable CSV.
PIPELINES: dict[str, str] = {
    "transwestern": (
        "https://twtransfer.energytransfer.com/ipost/capacity/"
        "operationally-available?asset=TW&gasDay={day:%m/%d/%Y}&f=csv&extension=csv"
    ),
}

#: Boards that exist but cannot be read, with the reason. Recorded so an
#: empty result is never mistaken for a quiet "no outages".
UNREACHABLE: dict[str, str] = {
    "el_paso": (
        "Kinder Morgan pipeline2 Capacity/OpAvailPoint.aspx is ASP.NET "
        "WebForms behind __VIEWSTATE, serves no CSV and exposes no date "
        "parameter, so historical gas days are not addressable by URL. "
        "Probed 2026-11-21. Scraping it would mean replaying form state. "
        "This names the capacity page ONLY: the same portal's notices "
        "module is a plain GET that serves a per-gas-day maintenance "
        "calendar with magnitudes in Dth/d, reachable back years by walking "
        "the notice id, and it is the richest Permian outage source found "
        "anywhere public. It is read by `maintenance.planned_outages`, so an "
        "empty frame from here is not an empty answer about El Paso."
    ),
}

#: The zone that is Permian takeaway. Transwestern also runs to Phoenix and
#: the San Juan, and those locations are not basin egress.
PERMIAN_ZONE = "WEST TEXAS"

#: The board posts Dth/day; this component speaks Bcf/day throughout.
DTH_PER_BCF = 1_000_000.0

AGENT = {"User-Agent": "Mozilla/5.0"}
ATTEMPTS = 3
TIMEOUT = 45
CACHE = Path(__file__).resolve().parent.parent / "data_cache" / "ebb"

#: Columns the board must still be serving. Anything missing is a layout
#: change, which is loud -- a partial parse returning a handful of rows is
#: the failure this repo has shipped twice.
REQUIRED = ("Loc Zn", "Loc Name", "DC", "OPC", "TSQ", "OAC")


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


def _cache_path(pipeline: str, day: datetime.date, cache=None) -> Path:
    """Where one gas day's payload lives, keyed on `(pipeline, day)`.

    The pipeline belongs in the key. Keyed on the date alone, the second
    board added to `PIPELINES` would have read the first's payloads — a
    silent cross-contamination, invisible today only because El Paso is
    unreachable and so there is exactly one board.
    """
    return (cache or CACHE) / pipeline / f"{day:%Y-%m-%d}.csv"


def _cached(url: str, pipeline: str, day: datetime.date, fetch, cache=None) -> bytes:
    """One gas day's payload, cached on disk under `(pipeline, day)`.

    A posted gas day does not change once it is history, so the cache needs
    no expiry; today's may still move, so it is not cached.
    """
    path = _cache_path(pipeline, day, cache)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path.read_bytes()
    payload = fetch(url)
    if day < datetime.date.today():
        path.write_bytes(payload)
    return payload


def _parse(payload: bytes, pipeline: str, day: datetime.date) -> pd.DataFrame:
    """One day's board as Permian rows in Bcf/d.

    Raises on a layout change. A board that stops serving a column we need
    must fail here, where it is obvious, rather than yield a short panel
    that reads as a quiet day.
    """
    try:
        frame = pd.read_csv(io.BytesIO(payload))
    except Exception as exc:
        raise ValueError(
            f"{pipeline} {day:%Y-%m-%d}: board layout changed -- payload is not "
            f"readable as CSV ({type(exc).__name__})"
        ) from exc
    missing = [c for c in REQUIRED if c not in frame.columns]
    if missing:
        raise ValueError(
            f"{pipeline} {day:%Y-%m-%d}: board layout changed -- missing "
            f"column(s) {', '.join(missing)}. Got: {list(frame.columns)}"
        )
    keep = frame[frame["Loc Zn"].astype(str).str.strip() == PERMIAN_ZONE]
    out = pd.DataFrame({
        "pipeline": pipeline,
        "point": keep["Loc Name"].astype(str).str.strip(),
        "as_of": pd.Timestamp(day),
        "available_bcf_d": pd.to_numeric(keep["OAC"], errors="coerce") / DTH_PER_BCF,
        "design_bcf_d": pd.to_numeric(keep["DC"], errors="coerce") / DTH_PER_BCF,
        "operating_bcf_d": pd.to_numeric(keep["OPC"], errors="coerce") / DTH_PER_BCF,
        "scheduled_bcf_d": pd.to_numeric(keep["TSQ"], errors="coerce") / DTH_PER_BCF,
    })
    return out.dropna(subset=["design_bcf_d", "operating_bcf_d"]).reset_index(drop=True)


def _empty() -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="object") for c in COLUMNS})


def available_capacity(pipeline: str, start, end, fetch=None,
                       cache=None) -> pd.DataFrame:
    """Permian-zone capacity per point per gas day, in Bcf/d.

    Returns an empty frame with `COLUMNS` when the board is unreachable or
    unreadable — never raises — because `capacity.daily` has to work without
    it. A day that fails is skipped, not fatal: one reset connection must
    not discard the days that did load.

    **Every skipped day is recorded in `frame.attrs["skipped"]`** as
    `(day, reason)`, and a scrape where *nothing* loaded warns. `_parse`
    raises on a layout change precisely so it is loud; catching that here and
    returning an empty frame would make a board-wide layout change
    indistinguishable from a board reporting no derates at all — which is the
    silent-empty failure this module's own docstring argues against.
    """
    if pipeline in UNREACHABLE:
        frame = _empty()
        frame.attrs["skipped"] = []
        frame.attrs["unreachable"] = UNREACHABLE[pipeline]
        return frame
    if pipeline not in PIPELINES:
        raise ValueError(
            f"unknown pipeline {pipeline!r}; reachable boards are "
            f"{sorted(PIPELINES)}, known-unreachable are {sorted(UNREACHABLE)}"
        )
    fetch = fetch or _get
    template = PIPELINES[pipeline]
    frames, skipped = [], []
    for day in pd.date_range(start=start, end=end, freq="D"):
        day = day.date()
        try:
            payload = _cached(template.format(day=day), pipeline, day, fetch, cache)
            frames.append(_parse(payload, pipeline, day))
        except Exception as exc:  # noqa: BLE001 -- must never raise into capacity
            skipped.append((day, f"{type(exc).__name__}: {exc}"))
    if skipped and not frames:
        warnings.warn(
            f"{pipeline}: every one of {len(skipped)} gas day(s) was skipped, "
            f"so this empty frame means 'we could not read the board', NOT "
            f"'no derates'. First reason: {skipped[0][1]}",
            UserWarning,
            stacklevel=2,
        )
    frame = pd.concat(frames, ignore_index=True) if frames else _empty()
    frame.attrs["skipped"] = skipped
    return frame


def outage_series(frame: pd.DataFrame, leg: str, how: str = "max") -> pd.Series:
    """Derates as a reduction in Bcf/d, indexed `(leg, date)`.

    The outage signal is **design minus operating** capacity. `OAC` is
    capacity left after nominations — unsold headroom, which is a market
    outcome and moves every day whether or not anything is wrong with the
    pipe. A derate is the pipe itself unable to carry its design, and only
    that belongs in a capacity series.

    `how="max"` — the default — takes the largest single-point derate as the
    path's derate, because **a constraint binds at its tightest point.** The
    34 ``WEST TEXAS`` locations' design capacities sum to roughly 3.12 Bcf/d
    against a pipeline that carries 0.987: they are sequential points on one
    path, so summing a derate across them counts one physical restriction as
    many times as it is posted.

    `how="sum"` keeps that over-count available as an upper bound, and it is
    worth knowing that the "derates are too small to matter" finding was
    measured on the *summed* series — the generous case. It holds on either.

    The shape is the one `capacity._validate_outages` requires, so a scrape
    can be handed straight to `capacity.daily(..., outages=...)`.
    """
    if how not in ("max", "sum"):
        raise ValueError(f"how must be 'max' or 'sum', not {how!r}")
    if frame.empty:
        return pd.Series(
            dtype="float64",
            index=pd.MultiIndex.from_arrays([[], []], names=["leg", "date"]),
        )
    derate = (frame.design_bcf_d - frame.operating_bcf_d).clip(lower=0.0)
    by_day = getattr(derate.groupby(frame.as_of), how)()
    by_day = by_day[by_day > 0]
    return pd.Series(
        by_day.to_numpy(),
        index=pd.MultiIndex.from_arrays(
            [[leg] * len(by_day), pd.DatetimeIndex(by_day.index)], names=["leg", "date"]
        ),
        name="outage_bcf_d",
    )
