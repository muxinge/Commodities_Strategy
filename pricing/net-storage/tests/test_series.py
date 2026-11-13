"""Integration test over the whole cached report series.

The parser's job is to survive seven years of layout drift, so the only test
that really proves it is all of them. Skipped when the cache is absent.
"""
import re
from pathlib import Path

import pytest

from asset import REQUIRED, parse_report

CACHE = Path(__file__).parent.parent / "data_cache" / "reports"
REPORTS = sorted(CACHE.glob("g3-*.pdf")) if CACHE.exists() else []

pytestmark = pytest.mark.skipif(
    len(REPORTS) < 80, reason="run `python -m src.refresh` to cache the reports"
)


@pytest.fixture(scope="module")
def parsed():
    out = {}
    for path in REPORTS:
        month = re.search(r"g3-(\d{4}-\d{2})", path.name).group(1)
        out[month] = parse_report(path)
    return out


def test_every_report_in_the_series_parses(parsed):
    assert len(parsed) == len(REPORTS)


def test_required_columns_reconcile_in_every_report(parsed):
    off = {
        month: facilities.attrs["reconciliation"][column]
        for month, facilities in parsed.items()
        for column in REQUIRED
        if facilities.attrs["reconciliation"][column]["difference"] != 0
    }
    assert off == {}


def test_secondary_discrepancies_are_rare_and_attributable(parsed):
    """Only July 2024 should disagree, and only on the preliminary column."""
    off = {
        (month, column)
        for month, facilities in parsed.items()
        for column, record in facilities.attrs["reconciliation"].items()
        if record["difference"] != 0
    }
    assert off == {("2024-07", "preliminary_mmcf")}
