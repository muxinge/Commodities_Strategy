"""Load the Bloomberg forward-curve exports into a tidy point-in-time panel.

Each workbook is one contract's daily history: a header block naming the
security, then Date / PX_LAST / (sometimes) PX_BID. The delivery month is read
from the **security code**, never the filename -- the exports are named by
hand and inconsistently ('WAHA HUB JAN27 BASIS.xlsx' holds BWAHM F27).

    NG{code}{yy} COMB Comdty    Henry Hub futures
    BWAHM {code}{yy} AMRX Index Waha basis
    NGTXOASI GNXF Index         Waha spot (no delivery month)

Waha outright is reconstructed as Henry Hub + basis. Repeated prints are
flagged `stale` rather than dropped: the curve still needs them, but counting
them as real moves biases volatility downward, and the deferred basis months
repeat for days at a time.
"""
import re
from pathlib import Path

import pandas as pd

#: Where the manually-dropped Bloomberg terminal exports land: repo-root
#: `data/`, not this component's own `data/`, which is what the live
#: forecast path reads (`forecast.DATA`). The two panels are disjoint, and
#: neither is a subset of the other: this one holds 23 delivery months,
#: 2025-01..2026-11; the component's own holds 13 export files covering the
#: **six newest** delivery months, 2026-12..2027-05, which is the strip the
#: LP solves. Resolved from this file so it survives moves.
#:
#: Since 2026-11-24 repo-root `data/` is the whole project's one market-data
#: location: `pricing/market_data/` moved in beside these drops because
#: `trading/pricing_bridge.py` and the root-level `dashboard/` read it too.
#: So this is a directory of DIRECTORIES, and `load_curve` globs only a
#: directory's top level -- callers name the sub-folders they want
#: (`backtest.DROP_DIRECTORIES`) instead of pointing `load_curve` here, whose
#: `_classify` knows only NG, BWAHM and NGTXOASI securities and would refuse
#: the FBWAM/FBHSM/FBSJM/FBKTM/BHSCM folders that now share the directory.
BLOOMBERG_DROP = Path(__file__).resolve().parents[3] / "data"

#: A Waha basis print above this is treated as a defect rather than weather,
#: in $/MMBtu. The loader used to reject *any* positive basis on the grounds
#: that gas must pay to leave the basin -- an invariant the 2024 delivery
#: months falsified: 59 near-dated prints are positive, peaking at +0.36,
#: because Permian winter cold spikes local demand and keeps gas in basin.
#: What the old rule was really catching is a flipped sign, and the real
#: instance of that (BWAHM J26, 2026-03-30/31) printed +6.32 -- far outside
#: any plausible premium. A dollar separates the two.
#:
#: **What this limit still admits**, stated because the margin is 2.8x the
#: largest premium ever observed: a shoulder-month basis of -0.80 printed as
#: +0.80 falls in the newly-legal window (+0.36, +1.00] and would load,
#: putting the Waha outright $1.60 too high in the LP. Tightening to 0.50
#: would keep all 59 legitimate prints and halve that window -- but 0.36 is
#: the max of ONE winter's observations, and a colder one would print higher.
#: The limit is deliberately loose rather than fitted to a single sample.
POSITIVE_BASIS_LIMIT = 1.00

MONTH_CODES = {
    "F": 1, "G": 2, "H": 3, "J": 4, "K": 5, "M": 6,
    "N": 7, "Q": 8, "U": 9, "V": 10, "X": 11, "Z": 12,
}
HENRY_HUB = re.compile(r"^NG([FGHJKMNQUVXZ])(\d{2})\s+COMB\s+Comdty$", re.I)
WAHA_BASIS = re.compile(r"^BWAHM\s+([FGHJKMNQUVXZ])(\d{2})\s+AMRX\s+Index$", re.I)
WAHA_SPOT = re.compile(r"^NGTXOASI\s+GNXF\s+Index$", re.I)


def _classify(security):
    """(leg, delivery month) for a Bloomberg security code."""
    security = " ".join(str(security).split())
    for leg, pattern in (("hh", HENRY_HUB), ("waha_basis", WAHA_BASIS)):
        match = pattern.match(security)
        if match:
            code, year = match.groups()
            return leg, pd.Period(f"20{year}-{MONTH_CODES[code.upper()]:02d}", freq="M")
    if WAHA_SPOT.match(security):
        return "waha_spot", None
    raise ValueError(f"unrecognised security: {security!r}")


_EXCEL_EPOCH = pd.Timestamp("1899-12-30")


def _parse_as_of(column):
    """Dates arrive in either shape, and both read back from Excel as
    dtype "object" (the metadata rows above force that, so `column.dtype`
    alone cannot tell them apart):

    - a real datetime (most exports), which passes straight through;
    - an Excel serial day-count (e.g. 45687 == 2025-01-30) -- bare
      `pd.to_datetime` reads that integer as nanoseconds since the Unix
      epoch and lands in 1970, so numeric values are converted explicitly
      from Excel's epoch instead.

    Anything else (e.g. date strings) falls through to a plain
    `pd.to_datetime` parse.

    Each value is classified and converted on its own, not the column as a
    whole: nothing guarantees a column is internally homogeneous, and a
    whole-column decision (e.g. "are all values numeric?") is all-or-
    nothing -- a single non-numeric value would otherwise flip every
    serial-date value in the same column onto the bare `pd.to_datetime`
    path too, silently misreading them as 1970.
    """
    if pd.api.types.is_datetime64_any_dtype(column):
        return pd.to_datetime(column)

    def parse_one(value):
        if pd.api.types.is_number(value):
            return _EXCEL_EPOCH + pd.Timedelta(days=value)
        return pd.Timestamp(value)

    return pd.to_datetime(column.map(parse_one))


def _read(path):
    frame = pd.read_excel(path, header=None)
    security = frame.iloc[0, 1]
    header = frame.index[frame.iloc[:, 0].astype(str).str.strip() == "Date"]
    if not len(header):
        raise ValueError(f"{path}: no Date header row")
    start = header[0]
    columns = [str(c).strip() for c in frame.iloc[start] if pd.notna(c)]
    body = frame.iloc[start + 1:, : len(columns)].copy()
    body.columns = columns
    body = body.dropna(subset=["Date"])
    body["as_of"] = _parse_as_of(body["Date"])
    for column in ("PX_LAST", "PX_BID"):
        body[column] = (
            pd.to_numeric(body.get(column), errors="coerce")
            if column in body
            else pd.NA
        )
    leg, delivery = _classify(security)
    return pd.DataFrame(
        dict(
            as_of=body.as_of,
            delivery_month=delivery,
            leg=leg,
            security=" ".join(str(security).split()),
            last=body.PX_LAST.astype(float),
            bid=pd.to_numeric(body.PX_BID, errors="coerce"),
        )
    ).sort_values("as_of")


def load_curve(directory):
    """Every export in `directory` as one tidy frame, with stale flags."""
    files = sorted(Path(directory).glob("*.xlsx"))
    if not files:
        raise ValueError(f"no .xlsx exports in {directory}")
    frames = []
    for path in files:
        series = _read(path)
        series["stale"] = series.last.diff().fillna(1) == 0
        frames.append(series)
    tidy = pd.concat(frames, ignore_index=True)
    implausible = tidy[
        (tidy.leg == "waha_basis") & (tidy.last > POSITIVE_BASIS_LIMIT)
    ]
    if not implausible.empty:
        by_security = implausible.groupby("security").as_of.apply(
            lambda dates: ", ".join(d.strftime("%Y-%m-%d") for d in sorted(dates))
        )
        detail = "; ".join(
            f"{security} on {dates}" for security, dates in by_security.items()
        )
        raise ValueError(
            f"implausible Waha basis above {POSITIVE_BASIS_LIMIT:+.2f} -- {detail}"
        )
    return tidy.sort_values(["leg", "delivery_month", "as_of"]).reset_index(drop=True)


def waha_curve(tidy, as_of):
    """The Waha outright strip on one date: Henry Hub + basis, by month."""
    day = tidy[(tidy.as_of == as_of) & (tidy.leg != "waha_spot")]
    wide = day.pivot_table(index="delivery_month", columns="leg", values="last")
    # pivot_table drops a column outright when every value in it is NaN
    # (e.g. every print on this date for a leg is bid-only, no trade) --
    # reinsert it as all-NaN so the completeness check below still catches
    # it by name, instead of a caller two lines down hitting an opaque
    # AttributeError on a missing "hh"/"waha_basis" column.
    wide = wide.reindex(columns=["hh", "waha_basis"])
    missing = wide[wide.isna().any(axis=1)]
    if not missing.empty:
        detail = "; ".join(
            f"{month} missing {[leg for leg in ('hh', 'waha_basis') if pd.isna(row[leg])]}"
            for month, row in missing.iterrows()
        )
        raise ValueError(f"{as_of:%Y-%m-%d}: incomplete legs -- {detail}")
    curve = wide.rename(columns={"waha_basis": "basis"})
    curve["waha"] = curve.hh + curve.basis
    return curve.sort_index()


def strip_as_of(tidy, origin, months=6):
    """The Waha outright strip knowable at `origin`: for each delivery
    month strictly after `origin`'s month, the most recent Henry Hub and
    Waha basis quotes dated on or before `origin`. `waha_curve` is reused
    only for its pivot-and-sum arithmetic (Henry Hub + basis), not for its
    guards: by the time it is called below, `nearest`/`complete` has
    already verified every included month has exactly one hh row and one
    waha_basis row, so `waha_curve`'s own missing-leg check and its
    `as_of == as_of` filter cannot fire on this call path. The actual
    completeness safety net for this function is the `nearest`/`complete`
    computation here, not anything inside `waha_curve`.

    The "most recent quote `<= origin`" is resolved independently per
    (leg, delivery month), not as one shared date across the whole strip:
    legs go stale on different days (the basis reprints far more often
    than Henry Hub), so insisting on a single date where every leg quoted
    would throw away most origins. A delivery month is only included once
    *both* legs have a quote dated `<= origin`; the per-month `quote_date`
    column carries the later of the two legs' quote dates, so a caller can
    assert `quote_date <= origin` row by row.

    At most `months` of the nearest qualifying delivery months are
    returned. Raises `ValueError` if fewer than two are available -- a
    one-month "strip" is not a forecast input.

    A row with no `last` price (a real defect in the drop -- some prints
    carry a bid with no trade) is not a quote and is skipped in favour of
    the most recent real print; a month left with no real print for a leg
    is excluded exactly like a month missing that leg entirely.
    """
    origin = pd.Timestamp(origin)
    origin_month = origin.to_period("M")
    forwards = tidy[
        (tidy.leg != "waha_spot")
        & tidy.last.notna()
        & (tidy.as_of <= origin)
        & (tidy.delivery_month > origin_month)
    ]
    if forwards.empty:
        raise ValueError(
            f"{origin:%Y-%m-%d}: no delivery month has a quote on or before this origin"
        )
    latest = forwards.loc[forwards.groupby(["leg", "delivery_month"])["as_of"].idxmax()]
    by_leg = latest.groupby("leg")["delivery_month"].apply(set)
    complete = sorted(by_leg.get("hh", set()) & by_leg.get("waha_basis", set()))
    nearest = complete[:months]
    if len(nearest) < 2:
        raise ValueError(
            f"{origin:%Y-%m-%d}: fewer than two delivery months have both legs "
            f"quoted on or before this origin (got {len(nearest)})"
        )
    selected = latest[latest.delivery_month.isin(nearest)].copy()
    quote_date = selected.groupby("delivery_month")["as_of"].max()
    synthetic = selected.copy()
    synthetic["as_of"] = origin  # reuse waha_curve's hh + basis pivot/sum arithmetic only
    curve = waha_curve(synthetic, origin).loc[nearest]
    strip = curve.reset_index()
    strip["quote_date"] = strip.delivery_month.map(quote_date)
    return strip[["delivery_month", "hh", "basis", "waha", "quote_date"]]
