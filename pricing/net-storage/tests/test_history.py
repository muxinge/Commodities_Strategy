"""Tests for assembling the multi-report inventory history."""
from datetime import date
from pathlib import Path

from history import build_history, report_published_at

FIXTURES = Path(__file__).parent / "fixtures"
JAN_2019 = FIXTURES / "g3-2019-01.pdf"
AUG_2026 = FIXTURES / "g3-2026-08.pdf"


def test_publication_date_comes_from_the_pdf_not_an_assumed_lag():
    """Reporting lag drifted from ~3 months to ~6 weeks, so it must be read."""
    assert report_published_at(AUG_2026).date() == date(2026, 10, 13)
    assert report_published_at(JAN_2019).date() == date(2019, 5, 3)


def test_history_tags_every_row_with_its_month_and_publication_date():
    history = build_history({"2019-01": JAN_2019, "2026-08": AUG_2026})
    assert set(history.month.astype(str)) == {"2019-01", "2026-08"}
    keystone = history[
        (history.month.astype(str) == "2026-08")
        & history.field.str.contains("Keystone")
    ].iloc[0]
    assert keystone.working_gas_mmcf == 2_748
    assert keystone.published_at.date() == date(2026, 10, 13)


def test_history_records_the_source_hash_for_each_report():
    history = build_history({"2026-08": AUG_2026})
    assert history.source_sha256.nunique() == 1
    assert len(history.source_sha256.iloc[0]) == 64
