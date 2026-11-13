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
    body["as_of"] = pd.to_datetime(body["Date"])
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
    return tidy.sort_values(["leg", "delivery_month", "as_of"]).reset_index(drop=True)


def waha_curve(tidy, as_of):
    """The Waha outright strip on one date: Henry Hub + basis, by month."""
    day = tidy[(tidy.as_of == as_of) & (tidy.leg != "waha_spot")]
    wide = day.pivot_table(index="delivery_month", columns="leg", values="last")
    missing = wide[wide.isna().any(axis=1)]
    if not missing.empty:
        raise ValueError(f"{as_of:%Y-%m-%d}: incomplete legs for {list(missing.index)}")
    curve = wide.rename(columns={"waha_basis": "basis"})
    curve["waha"] = curve.hh + curve.basis
    return curve.sort_index()
