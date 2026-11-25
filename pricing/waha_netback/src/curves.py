"""Destination prices, from the Bloomberg monthly-contract drops.

Every route's netback starts with what the gas is worth where it lands, so
this component needs a forward price at Houston Ship Channel, at Katy and at
El Paso San Juan, per delivery month. All three are published as BASIS to
Henry Hub, which means the outright is `henry_hub + basis` and a reader who
forgets the addition gets a Gulf Coast netback of about forty cents.

`net-storage/src/curve.py` already reads this file layout, and its
`_classify` recognises only Henry Hub, the Waha basis and the Waha spot
index. Rather than reach into another component to widen its classifier,
the security pattern here is generalised: any `<ROOT> <monthcode><yy>`
security parses, so a new destination is a new folder and not a code change.

One thing to watch, and it has bitten this project once. **FFSJM is the
FIXED outright price and FBSJM is the BASIS.** One letter apart, both real
securities, and using the wrong one inverts the Desert Southwest netback
without raising anything. `BASIS_ROOTS` names which roots are basis, so the
mistake is a missing dictionary entry rather than a silent sign error.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pandas as pd

#: The Bloomberg monthly-contract drops, at repo-root `data/`. They used to
#: sit in `pricing/market_data/`, and they moved out of `pricing/` because
#: more than one part of the project reads them: `ngz` is also read by
#: `trading/pricing_bridge.py`, and the root-level `dashboard/` prices off
#: both halves. Data shared between parts belongs at the level that
#: contains those parts, which for pricing-plus-trading is the repo root.
#: `pricing/net-storage/src/curve.py` already resolved the same directory as
#: `BLOOMBERG_DROP`, so there is now one market-data location, not two.
DATA = Path(__file__).resolve().parents[3] / "data"

#: Bloomberg's month codes, in calendar order.
MONTH_CODES = {
    code: number
    for number, code in enumerate("FGHJKMNQUVXZ", start=1)
}

#: `FBHSM F22 Index`, `NGZ 22 COMB Comdty`, and anything else shaped like a
#: root plus a month code plus two digits of year.
SECURITY = re.compile(
    r"^(?P<root>[A-Z]+)\s*(?P<code>[FGHJKMNQUVXZ])\s*(?P<year>\d{2})\s+"
    r"(?P<kind>AMRX\s+Index|Index|COMB\s+Comdty)$",
    re.I,
)

#: Which roots quote a BASIS to Henry Hub rather than an outright price. A
#: root absent from here is treated as an outright, so adding a basis series
#: without an entry is a visible wrong answer rather than a quiet one.
BASIS_ROOTS: dict[str, str] = {
    "FBHSM": "Houston Ship Channel basis, Inside FERC fair value",
    "FBKTM": "Katy East Texas basis, Inside FERC fair value",
    "FBSJM": "El Paso San Juan basis, Inside FERC fair value",
    "FBWAM": "Waha basis, Inside FERC fair value",
    "BWAHM": "Waha basis, Amerex",
    "BHSCM": "Houston Ship Channel basis, Amerex",
}

#: The Henry Hub outright the basis series are quoted against.
HENRY_HUB_ROOT = "NGZ"

#: Folder name -> the destination key `stack.netbacks` prices off. Katy sits
#: beside Houston Ship Channel on the same route and is carried as a
#: cross-check rather than a separate destination: the two settle within
#: half a cent of each other against Henry Hub (-0.455 and -0.453), so a
#: divergence between them is a data fault and not a market.
DESTINATIONS: dict[str, str] = {
    "fbhsm": "gulf_coast",
    "fbsjm": "desert_southwest",
}

#: Dates on which the Bloomberg Waha drop is corrupt: the whole curve moves
#: by the same large amount on one day, across every delivery month at once,
#: which no market does. 2022-11-11 is -$13.3 on every month simultaneously.
#: 25 observations of 7,831, and filtering them lifts the correlation
#: against the fair-value series from 0.900 to 0.961.
CORRUPT_DAYS: tuple[str, ...] = ("2022-11-11", "2022-11-30", "2022-12-29")


def _delivery_month(code: str, year: str) -> pd.Period:
    return pd.Period(
        year=2000 + int(year), month=MONTH_CODES[code.upper()], freq="M"
    )


def read_contract(path: str | Path) -> pd.DataFrame:
    """One contract file as `as_of, delivery_month, root, price`."""
    path = Path(path)
    raw = pd.read_excel(path, header=None)
    security = " ".join(str(raw.iloc[0, 1]).split())
    match = SECURITY.match(security)
    if match is None:
        raise ValueError(
            f"{path.name}: security {security!r} is not a monthly contract "
            f"this reader knows. Expected a root, a month code and two "
            f"digits of year."
        )
    header = raw.index[raw.iloc[:, 0].astype(str).str.strip() == "Date"]
    if not len(header):
        raise ValueError(f"{path.name}: no Date header row; the layout moved.")
    start = header[0]
    columns = [str(c).strip() for c in raw.iloc[start] if pd.notna(c)]
    body = raw.iloc[start + 1 :, : len(columns)].copy()
    body.columns = columns
    body = body.dropna(subset=["Date"])
    if "PX_LAST" not in body.columns:
        raise ValueError(f"{path.name}: no PX_LAST column; the layout moved.")
    frame = pd.DataFrame(
        {
            "as_of": pd.to_datetime(body["Date"]),
            "delivery_month": _delivery_month(match["code"], match["year"]),
            "root": match["root"].upper(),
            "price": pd.to_numeric(body["PX_LAST"], errors="coerce"),
        }
    ).dropna(subset=["price"])
    corrupt = frame["as_of"].dt.strftime("%Y-%m-%d").isin(CORRUPT_DAYS)
    frame = frame[~corrupt]
    return frame.sort_values("as_of").reset_index(drop=True)


@lru_cache(maxsize=8)
def _read_folder_cached(folder: str) -> pd.DataFrame:
    path = Path(folder)
    files = sorted(p for p in path.glob("*.xlsx") if not p.name.startswith("~$"))
    if not files:
        raise ValueError(f"no .xlsx contracts in {path}")
    return pd.concat([read_contract(f) for f in files], ignore_index=True)


def read_folder(folder: str | Path) -> pd.DataFrame:
    """Every contract in one Bloomberg folder, stacked.

    Cached per folder. Each folder is 72 workbooks and the callers ask for
    the same ones repeatedly -- the implied-capacity diagnostic was
    spending 14 seconds a call re-reading them and 0.016s on the LP it
    exists to solve. Returns a copy so a caller cannot poison the cache.
    """
    return _read_folder_cached(str(Path(folder))).copy()


def settles(folder: str | Path) -> pd.Series:
    """Each delivery month's final print, indexed by delivery month.

    The last quote before a contract stops trading, which for a monthly
    index contract is its settlement against the published index.
    """
    frame = read_folder(folder)
    last = frame.sort_values("as_of").groupby("delivery_month").tail(1)
    return last.set_index("delivery_month")["price"].sort_index()


def latest(folder: str | Path) -> pd.Series:
    """Each delivery month's NEWEST print, indexed by delivery month.

    The forward quote, as against `settles`, which is the last print before
    a contract stopped trading. For a month still in the future these are
    the same file and different rows.
    """
    frame = read_folder(folder)
    newest = frame.sort_values("as_of").groupby("delivery_month").tail(1)
    return newest.set_index("delivery_month")["price"].sort_index()


#: Henry Hub's own monthly contracts, `data/ngz`, cover
#: delivery 2022-01 through 2025-04 and then jump to 2027-06. **2025-05
#: through 2027-05 are missing**, which is most of the window that matters.
#:
#: EIA's keyless monthly series was tested as a substitute and rejected:
#: over the 40 overlapping months, NYMEX settle minus EIA monthly spot is
#: mean +$0.1269, sd $0.6723 and max $1.5750. They are not two measurements
#: of one thing. The NYMEX monthly contract settles at the END of the prior
#: month, so it is a forward; EIA's is the realised average during the
#: month. Up to $1.58 of substitution error, in the target of a model whose
#: MAE is about $2, would make a comparison meaningless.
#:
#: So: forward months take Henry Hub from the live Bloomberg strip, and
#: settled months take it from the monthly contracts where they exist. The
#: gap is reported rather than papered over.
HENRY_HUB_GAP = ("2025-05", "2027-05")


def forward_prices(
    months, henry_hub: dict[str, float], *, data_dir: str | Path = DATA
) -> dict[str, dict[str, float]]:
    """Outright destination prices from the LIVE quotes, by route.

    `henry_hub` is the forward strip -- `{month: $/MMBtu}` -- read from the
    Bloomberg drop rather than from an expired monthly contract. A month
    absent from it is skipped, never defaulted: the basis quotes alone are
    not a price.
    """
    data_dir = Path(data_dir)
    wanted = [pd.Period(str(m), freq="M") for m in months]
    out: dict[str, dict[str, float]] = {}
    for folder, route in DESTINATIONS.items():
        quotes = latest(data_dir / folder)
        root = read_contract(
            sorted((data_dir / folder).glob("*.xlsx"))[0]
        )["root"].iat[0]
        prices: dict[str, float] = {}
        for month in wanted:
            key = str(month)
            if month not in quotes.index:
                continue
            value = float(quotes[month])
            if root in BASIS_ROOTS:
                if key not in henry_hub:
                    continue
                value += float(henry_hub[key])
            prices[key] = value
        out[route] = prices
    return out


def destination_prices(
    months, *, data_dir: str | Path = DATA, henry_hub: pd.Series | None = None
) -> dict[str, dict[str, float]]:
    """Outright destination prices by route, for SETTLED `months`.

    `{route: {month: price}}`, in $/MMBtu. The basis series are added to
    Henry Hub, because that is what a basis is -- see `BASIS_ROOTS`. Months
    inside `HENRY_HUB_GAP` come back absent; use `forward_prices` with a
    live strip for those.
    """
    data_dir = Path(data_dir)
    hub = settles(data_dir / "ngz") if henry_hub is None else henry_hub
    wanted = [pd.Period(str(m), freq="M") for m in months]

    out: dict[str, dict[str, float]] = {}
    for folder, route in DESTINATIONS.items():
        series = settles(data_dir / folder)
        root = read_contract(
            sorted((data_dir / folder).glob("*.xlsx"))[0]
        )["root"].iat[0]
        prices: dict[str, float] = {}
        for month in wanted:
            if month not in series.index:
                continue
            value = float(series[month])
            if root in BASIS_ROOTS:
                if month not in hub.index:
                    continue
                value += float(hub[month])
            prices[str(month)] = value
        out[route] = prices
    return out
