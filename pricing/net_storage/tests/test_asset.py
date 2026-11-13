"""Tests for the RRC Form G-3 gas storage report parser."""
from pathlib import Path

import pandas as pd
import pytest

from asset import parse_report, published_totals

FIXTURES = Path(__file__).parent / "fixtures"
AUG_2026 = FIXTURES / "g3-2026-08.pdf"


@pytest.fixture(scope="module")
def aug_2026():
    return parse_report(AUG_2026)


def test_parses_all_five_reported_columns_for_keystone(aug_2026):
    """The August 2026 report's Keystone row, verified by eye against the PDF."""
    row = aug_2026[aug_2026.field.str.contains("Keystone", case=False)].iloc[0]
    assert row.county == "Winkler"
    assert row.max_withdrawal_mmcf_d == 400
    assert row.working_gas_mmcf == 2748
    assert row.prior_year_mmcf == 5186
    assert row.yoy_change_mmcf == -2438
    assert row.preliminary_mmcf == 3664


def test_working_gas_reconciles_with_the_reports_own_total(aug_2026):
    """The report publishes its own subtotals; a dropped row shows up here."""
    assert aug_2026.working_gas_mmcf.sum() == 447_503


def test_max_withdrawal_reconciles_with_the_reports_own_total(aug_2026):
    assert aug_2026.max_withdrawal_mmcf_d.sum() == 18_579


def test_figure_carrying_a_footnote_marker_is_still_parsed(aug_2026):
    """Pierce Junction's preliminary figure is printed as '1,570*'."""
    row = aug_2026[aug_2026.field == "Pierce Junction"].iloc[0]
    assert row.working_gas_mmcf == 1_382
    assert row.preliminary_mmcf == 1_570


def test_blank_operator_cell_inherits_the_operator_above(aug_2026):
    """The Clemens row leaves the operator cell empty, meaning 'same as above'."""
    row = aug_2026[aug_2026.field == "Clemens"].iloc[0]
    assert row.operator == "Moss Bluff Hub Partners LP"
    assert row.county == "Brazoria"
    assert row.max_withdrawal_mmcf_d == 75


def test_dash_stays_missing_rather_than_becoming_zero(aug_2026):
    row = aug_2026[aug_2026.field == "Stratton Ridge #34"].iloc[0]
    assert pd.isna(row.working_gas_mmcf)


JAN_2019 = FIXTURES / "g3-2019-01.pdf"


def test_published_totals_are_read_from_the_report():
    totals = published_totals(AUG_2026)
    assert totals["max_withdrawal_mmcf_d"] == 18_579
    assert totals["working_gas_mmcf"] == 447_503


@pytest.mark.parametrize("fixture", [JAN_2019, AUG_2026])
def test_parse_reconciles_across_report_formats(fixture):
    """The layout changed over seven years; reconciliation must hold in both."""
    parsed = parse_report(fixture)
    totals = published_totals(fixture)
    assert parsed.working_gas_mmcf.sum() == totals["working_gas_mmcf"]
    assert parsed.max_withdrawal_mmcf_d.sum() == totals["max_withdrawal_mmcf_d"]


def test_parser_refuses_a_parse_that_silently_loses_a_row(monkeypatch):
    """Dropping one real facility must raise, not return a short DataFrame."""
    import asset

    real = asset._facility
    dropped = {"done": False}

    def drop_first_reporting_facility(line, previous, columns):
        record, operator = real(line, previous, columns)
        if (
            record is not None
            and not dropped["done"]
            and record["working_gas_mmcf"]
        ):
            dropped["done"] = True
            return None, operator
        return record, operator

    monkeypatch.setattr(asset, "_facility", drop_first_reporting_facility)
    with pytest.raises(ValueError, match="reconcile"):
        asset.parse_report(AUG_2026)


def test_footnoted_figure_keeps_its_value_and_records_the_marker(aug_2026):
    """Pierce Junction's '1,570*' is a real figure the published total omits."""
    row = aug_2026[aug_2026.field == "Pierce Junction"].iloc[0]
    assert row.preliminary_mmcf == 1_570
    assert "preliminary_mmcf" in row.footnotes


NOV_2022 = FIXTURES / "g3-2022-11.pdf"


def test_a_blank_cell_does_not_shift_the_remaining_columns():
    """Facilities too new to have a prior year leave the change cell empty.

    Whitespace-splitting collapses that gap, which slid the preliminary
    figure two columns left and silently dropped the row.
    """
    bethel = parse_report(NOV_2022).set_index("field").loc["Bethel Salt Dome 1b"]
    assert bethel.max_withdrawal_mmcf_d == 750
    assert bethel.working_gas_mmcf == 1_845
    assert pd.isna(bethel.prior_year_mmcf)  # printed as a dash
    assert pd.isna(bethel.yoy_change_mmcf)  # cell left entirely blank
    assert bethel.preliminary_mmcf == 2_916


def test_blank_cell_row_still_reconciles():
    parsed = parse_report(NOV_2022)
    assert parsed.max_withdrawal_mmcf_d.sum() == 18_579


MAY_2023 = FIXTURES / "g3-2023-05.pdf"


def test_parses_a_report_whose_rows_disagree_on_character_columns():
    """In mid-2023 the PDF pads each row independently, so the reconstructed
    character columns drift ~25 chars between rows. A complete row needs no
    column positions at all: five figures fill five columns in order.
    """
    keystone = parse_report(MAY_2023).set_index("field").loc["Keystone Gas Storage"]
    assert keystone.max_withdrawal_mmcf_d == 400
    assert keystone.working_gas_mmcf == 6_506
    assert keystone.prior_year_mmcf == 5_733
    assert keystone.yoy_change_mmcf == 773
    assert keystone.preliminary_mmcf == 5_833


def test_year_on_year_change_is_the_difference_it_claims_to_be(aug_2026):
    """The identity that lets an incomplete row be resolved arithmetically."""
    complete = aug_2026.dropna(
        subset=["working_gas_mmcf", "prior_year_mmcf", "yoy_change_mmcf"]
    )
    assert len(complete) > 20
    difference = complete.working_gas_mmcf - complete.prior_year_mmcf
    assert (difference == complete.yoy_change_mmcf).all()


def test_two_columns_collided_into_one_cell_are_separated():
    """Tight layouts can render adjacent figures with no space between them.

    In May 2023 Bethel Salt Dome prints '3,337(281)'. Their order in the cell
    does not match column order, so only the arithmetic identity resolves it:
    3,238 - 3,519 = -281.
    """
    bethel = parse_report(MAY_2023).set_index("field").loc["Bethel Salt Dome"]
    assert bethel.max_withdrawal_mmcf_d == 600
    assert bethel.working_gas_mmcf == 3_238
    assert bethel.prior_year_mmcf == 3_519
    assert bethel.yoy_change_mmcf == -281
    assert bethel.preliminary_mmcf == 3_337


JUN_2023 = FIXTURES / "g3-2023-06.pdf"
DEC_2024 = FIXTURES / "g3-2024-12.pdf"


def test_collided_digits_split_on_thousands_grouping():
    """June 2023 prints '3,8124' for two columns: 3,812 and 4.

    Greedy digit matching reads that as 38,124. Only '3,812' + '4' keeps both
    pieces properly comma-grouped, and 3,616 - 3,612 = 4 confirms it.
    """
    bethel = parse_report(JUN_2023).set_index("field").loc["Bethel Salt Dome"]
    assert bethel.working_gas_mmcf == 3_616
    assert bethel.prior_year_mmcf == 3_612
    assert bethel.yoy_change_mmcf == 4
    assert bethel.preliminary_mmcf == 3_812


def test_a_dash_prior_year_counts_as_zero_in_the_change_identity():
    """A facility in its first year has no prior figure, and the report shows
    the whole balance as the change: 5,100 - 0 = 5,100."""
    west = parse_report(DEC_2024).set_index("field").loc["Bethel Dome, West"]
    assert west.working_gas_mmcf == 5_100
    assert pd.isna(west.prior_year_mmcf)
    assert west.yoy_change_mmcf == 5_100


JUL_2024 = FIXTURES / "g3-2024-07.pdf"


def test_a_report_with_its_own_subtotal_error_still_parses():
    """July 2024 added Trinity Gas Storage, and the RRC's preliminary subtotal
    omits its 5,766 MMcf while the other four columns include it -- their SUM
    range was never extended. The parse is right, so the discrepancy is
    recorded rather than treated as our bug.
    """
    facilities = parse_report(JUL_2024)
    trinity = facilities.set_index("field").loc["Trinity Gas Storage Unit"]
    assert trinity.working_gas_mmcf == 5_125
    assert trinity.preliminary_mmcf == 5_766
    preliminary = facilities.attrs["reconciliation"]["preliminary_mmcf"]
    assert preliminary["parsed"] - preliminary["published"] == 5_766


def test_the_columns_the_model_depends_on_reconcile_exactly(aug_2026):
    report = aug_2026.attrs["reconciliation"]
    for column in ("max_withdrawal_mmcf_d", "working_gas_mmcf"):
        assert report[column]["parsed"] == report[column]["published"]
