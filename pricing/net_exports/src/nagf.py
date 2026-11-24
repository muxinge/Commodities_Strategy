"""The NAGF drop: Permian gas flows by category, and takeaway capacity.

Bloomberg's NAGF screen reports a regional gas balance — supply, demand,
exports, imports, storage — by named facility, and separately the utilisation
of each export leg as a percentage. Those two together are the only source
that gives Permian takeaway **capacity**, because capacity is not reported
directly: it is `flow / utilisation`.

Two things about this source shape the whole component.

**It is a manual feed.** The export is produced by hand from a terminal,
there is no API, and 73% of Permian export flow runs on Texas intrastate
pipelines that post nothing publicly. So the drop cannot refresh itself, and
a months-old export silently feeding a live price is the failure mode this
module exists to prevent: `load_balance` raises past `MAX_DROP_AGE_DAYS`
rather than returning stale flows.

**It does not balance.** NAGF's own Permian supply exceeds its own uses by
about 8% — a systematic gap, not noise. That is the tolerance any
reconciliation against this source inherits, so `residual` reports it rather
than absorbing it.
"""
from __future__ import annotations

import datetime
from pathlib import Path

import pandas as pd

SHEET = "Data Excel Export"
REGION = "Permian"
MMCF_PER_BCF = 1_000.0

#: Past this, the drop is refused rather than used. The component is
#: hand-fed and cannot tell on its own that the basin has moved on.
MAX_DROP_AGE_DAYS = 45

#: A day whose reported Supply is below this is partial: the real drop's
#: newest day carries Supply 0.000 because nominations are not yet posted.
#: Permian supply runs ~22 Bcf/d, so there is no ambiguity.
COMPLETE_DAY_MIN_SUPPLY_BCF_D = 15.0

#: NAGF's pipeline receipts as a fraction of EIA dry gas: 22.024 / 23.745.
#: This is an artifact of which pipelines report to this vendor, NOT a
#: physical quantity, so it is used ONLY to put our dry-basis balance and
#: NAGF's reporting-universe measurement on the same footing for
#: reconciliation. It must never enter the balance itself — doing so would
#: make "how much gas the Permian produces" change when a pipeline joins a
#: dataset.
NAGF_COVERAGE = 0.927

#: Uses are signed negative by NAGF and positive by the balance identity.
#: Categories whose sign NAGF reports opposite to the balance identity's
#: convention, so they are flipped on load.
_FLIP = ("Demand", "Exports", "Storage")

#: Every flow category the drop is known to carry. `_FLIP` is matched by
#: exact string, so a category NAGF adds later would keep the vendor's sign,
#: then be subtracted by `residual` as a use and INFLATE the gap -- and that
#: gap is the reconciliation gate's own tolerance, so the component would
#: grade itself against a bar its own parser had moved. Hence a declared set
#: and a loud failure on a newcomer, rather than a silent mis-sign.
KNOWN_CATEGORIES = ("Supply", "Imports", "Demand", "Exports", "Storage")

_BALANCE_LABELS = ["Region", "Origin_Dest", "Flow_Category", "Facility"]
_UTILISATION_LABELS = ["Region", "Flow_Category", "Origin_Dest", "Facility"]


def _read_sheet(path: Path) -> tuple[list[str], pd.DataFrame]:
    """A NAGF export's label names and its body, with date columns typed.

    Row 0 is blank, row 1 carries four string labels then one
    ``datetime.datetime`` per day, newest first.
    """
    raw = pd.read_excel(path, sheet_name=SHEET, header=None, engine="openpyxl")
    header = raw.iloc[1].tolist()
    labels = [v for v in header if isinstance(v, str)]
    dates = [v for v in header if isinstance(v, datetime.datetime)]
    if not labels or not dates:
        raise ValueError(f"{path.name}: no label/date header row found on '{SHEET}'")
    body = raw.iloc[2:].copy()
    body.columns = labels + list(header[len(labels):])
    return labels, body.dropna(subset=[labels[0]])


def classify(drop) -> dict[str, Path]:
    """Which file in `drop` is the balance and which is the utilisation.

    Both exports carry the same four label names; only the order separates
    them — the balance has ``Origin_Dest`` second, utilisation has
    ``Flow_Category`` second. Matching on the set of names would pick
    either file at random, so the order is load-bearing.
    """
    found: dict[str, Path] = {}
    skipped: list[str] = []
    for path in sorted(Path(drop).glob("*.xlsx")):
        try:
            labels, _ = _read_sheet(path)
        except Exception as exc:
            skipped.append(f"{path.name} ({type(exc).__name__})")
            continue
        if labels[: len(_BALANCE_LABELS)] == _BALANCE_LABELS:
            found.setdefault("balance", path)
        elif labels[: len(_UTILISATION_LABELS)] == _UTILISATION_LABELS:
            found.setdefault("utilisation", path)
    missing = [k for k in ("balance", "utilisation") if k not in found]
    if missing:
        detail = f" Unreadable: {', '.join(skipped)}." if skipped else ""
        raise ValueError(
            f"{Path(drop)}: no NAGF {' or '.join(missing)} export found. The "
            f"balance's labels are {_BALANCE_LABELS}, the utilisation's are "
            f"{_UTILISATION_LABELS} -- only the order differs.{detail}"
        )
    return found


def _long(path: Path, value_name: str) -> pd.DataFrame:
    labels, body = _read_sheet(path)
    dates = [c for c in body.columns if isinstance(c, datetime.datetime)]
    keep = body[body[labels[0]].astype(str).str.strip() == REGION]
    frame = keep.melt(
        id_vars=labels, value_vars=dates, var_name="as_of", value_name=value_name
    )
    frame = frame.rename(
        columns={
            "Region": "region",
            "Origin_Dest": "destination",
            "Flow_Category": "flow_category",
            "Facility": "facility",
        }
    )
    frame["as_of"] = pd.to_datetime(frame["as_of"])
    frame[value_name] = pd.to_numeric(frame[value_name], errors="coerce")
    return frame.dropna(subset=[value_name]).reset_index(drop=True)


def apply_signs(frame: pd.DataFrame) -> pd.DataFrame:
    """Sign every flow so **positive = a use of basin gas**.

    Supply and imports keep NAGF's positive sign; demand, exports and storage
    are flipped, because the balance identity treats gas leaving the basin
    the same way it treats gas burned in it.

    An unrecognised category **raises**. Letting one through would keep the
    vendor's sign on a use, which `residual` then subtracts — inflating the
    gap that the reconciliation gate uses as its own tolerance.
    """
    unknown = sorted(set(frame.flow_category.unique()) - set(KNOWN_CATEGORIES))
    if unknown:
        raise ValueError(
            f"unknown flow category in the NAGF drop: {', '.join(unknown)}. "
            f"Known categories are {', '.join(KNOWN_CATEGORIES)}. A new one "
            f"would keep NAGF's own sign and then be subtracted as a use, "
            f"inflating the residual that the reconciliation gate uses as its "
            f"tolerance. Decide its sign and add it to KNOWN_CATEGORIES "
            f"(and to _FLIP if it is a use)."
        )
    frame = frame.copy()
    flip = frame.flow_category.isin(_FLIP)
    frame.loc[flip, "bcf_d"] = -frame.loc[flip, "bcf_d"]
    return frame


def _age_check(frame: pd.DataFrame, today) -> None:
    newest = frame.as_of.max().date()
    today = today or datetime.date.today()
    if isinstance(today, str):
        today = datetime.date.fromisoformat(today)
    if isinstance(today, datetime.datetime):
        today = today.date()
    age = (today - newest).days
    if age < 0:
        raise ValueError(
            f"NAGF drop is dated {newest}, in the future as of {today}. A "
            f"negative age passed the staleness check, so a mis-typed as_of "
            f"would have read as perpetually fresh -- the exact failure this "
            f"guard exists to prevent."
        )
    if age > MAX_DROP_AGE_DAYS:
        raise ValueError(
            f"NAGF drop is {age} days old (newest export date {newest}, limit "
            f"{MAX_DROP_AGE_DAYS}). This component is hand-fed: re-export the "
            f"NAGF screen rather than forecasting from a stale basin."
        )


def load_balance(drop, today=None) -> pd.DataFrame:
    """Permian flows in Bcf/d, signed so **positive = a use of basin gas**.

    Columns: ``region, destination, flow_category, facility, as_of, bcf_d``.
    Supply keeps NAGF's positive sign; demand, exports and storage are
    flipped, because the balance identity treats gas leaving the basin the
    same way it treats gas burned in it.
    """
    frame = _long(classify(drop)["balance"], "bcf_d")
    _age_check(frame, today)
    frame["bcf_d"] = frame.bcf_d / MMCF_PER_BCF
    return apply_signs(frame)


def load_utilisation(drop) -> pd.DataFrame:
    """Per-leg utilisation in percent. No age check: this file is only ever
    read alongside the balance, which has already enforced it."""
    return _long(classify(drop)["utilisation"], "utilisation_pct")


def complete_days(frame: pd.DataFrame) -> list[pd.Timestamp]:
    """The days whose nominations are fully posted, oldest first.

    The drop's newest day reports Supply 0.000 — not a shutdown, just an
    export taken before the day's nominations landed. Averaging it in would
    read as the basin stopping producing.
    """
    supply = (
        frame[frame.flow_category == "Supply"].groupby("as_of").bcf_d.sum()
    )
    return sorted(supply[supply >= COMPLETE_DAY_MIN_SUPPLY_BCF_D].index)


def named_leg_capacity(balance: pd.DataFrame, utilisation: pd.DataFrame) -> pd.Series:
    """Capacity in Bcf/d per export leg, from ``flow / utilisation``.

    Only legs that appear in BOTH files get a capacity. A leg with no
    utilisation row is absent from the result rather than assigned one:
    "Other Intrastate Pipelines" carries a third of Permian export flow and
    has no utilisation row at all, and inventing its capacity would
    fabricate a third of the basin's takeaway.
    """
    days = complete_days(balance)
    flow = (
        balance[(balance.flow_category == "Exports") & balance.as_of.isin(days)]
        .groupby("facility")
        .bcf_d.mean()
    )
    pct = (
        utilisation[
            (utilisation.flow_category == "Exports") & utilisation.as_of.isin(days)
        ]
        .groupby("facility")
        .utilisation_pct.mean()
    )
    pct = pct[pct > 0]
    shared = flow.index.intersection(pct.index)
    return (flow[shared] / (pct[shared] / 100.0)).sort_values(ascending=False)


def residual(frame: pd.DataFrame) -> dict:
    """NAGF's own unclosed Permian balance, over its complete days.

    Supply minus every use. On the real drop this is +1.758 Bcf/d with a
    standard deviation of 0.166 — 8.0% of supply, and far too steady to be
    noise. Reported rather than absorbed, because it is the tolerance any
    reconciliation against this source inherits.
    """
    days = complete_days(frame)
    day = frame[frame.as_of.isin(days)]
    by_day = day.pivot_table(
        index="as_of", columns="flow_category", values="bcf_d", aggfunc="sum"
    ).fillna(0.0)
    supply = by_day.get("Supply", pd.Series(0.0, index=by_day.index))
    uses = by_day.drop(columns=[c for c in ("Supply", "Imports") if c in by_day]).sum(axis=1)
    imports = by_day.get("Imports", pd.Series(0.0, index=by_day.index))
    gap = supply + imports - uses
    return {
        "bcf_d": float(gap.mean()),
        "sd": float(gap.std(ddof=1)) if len(gap) > 1 else 0.0,
        "share_of_supply": float(gap.mean() / supply.mean()),
        "days": len(days),
    }
