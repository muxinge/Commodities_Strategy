"""Assemble the realized storage inventory history from many G-3 reports.

This is the backtest target variable: what the facilities actually held, and
crucially *when that became knowable*. The reporting lag is not constant --
the January 2019 report was published that May, the August 2026 report six
weeks after month-end -- so the publication date is read from each file rather
than assumed, otherwise a backtest silently gains hindsight.
"""
import hashlib
import re

import pandas as pd
from pypdf import PdfReader

from asset import parse_report

PDF_DATE = re.compile(r"D:(\d{14})([+-]\d{2})'?(\d{2})'?")


def report_published_at(path):
    """When the report file was produced, as a timezone-aware timestamp."""
    raw = (PdfReader(path).metadata or {}).get("/CreationDate")
    if not raw:
        raise ValueError(f"{path}: no creation date in PDF metadata")
    match = PDF_DATE.match(str(raw))
    if not match:
        raise ValueError(f"{path}: unparseable creation date {raw!r}")
    stamp, hours, minutes = match.groups()
    return pd.Timestamp(stamp).tz_localize(f"{hours}:{minutes}")


def _sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def build_history(reports):
    """{month: path} -> one row per facility per month, with provenance."""
    frames = []
    for month, path in sorted(reports.items()):
        facilities = parse_report(path)
        facilities["month"] = pd.Period(month, freq="M")
        facilities["published_at"] = report_published_at(path)
        facilities["source_sha256"] = _sha256(path)
        frames.append(facilities)
    history = pd.concat(frames, ignore_index=True)
    history["facility"] = (
        history.field.str.strip() + " (" + history.county.str.strip() + ")"
    )
    return history
