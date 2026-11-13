"""Regression tests for DST mapping and rejection of incomplete source data."""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ercot_data import LOAD_ZONES, _day_starts, _finite, _read_load, _report_keys


class CalendarTests(unittest.TestCase):
    def test_spring_day_preserves_real_hours_and_report_labels(self):
        starts = _day_starts("2025-03-09", 60)
        self.assertEqual(len(starts), 23)
        self.assertEqual([time.hour for time in starts[:4]], [0, 1, 3, 4])
        self.assertEqual(_report_keys("2025-03-09", 60)[:4],
                         [(60, False), (120, False), (240, False), (300, False)])
        quarter_keys = _report_keys("2025-03-09", 15)
        self.assertEqual(len(quarter_keys), 92)
        self.assertEqual(quarter_keys[7:10], [(120, False), (195, False), (210, False)])

    def test_fall_extra_quarters_belong_after_first_hour_ending_02(self):
        starts = _day_starts("2025-11-02", 60)
        self.assertEqual(len(starts), 25)
        self.assertEqual([time.hour for time in starts[:4]], [0, 1, 1, 2])
        self.assertEqual(starts[1].tz_convert("UTC").hour, 6)
        self.assertEqual(starts[2].tz_convert("UTC").hour, 7)
        self.assertEqual(_report_keys("2025-11-02", 60)[:4],
                         [(60, False), (120, False), (120, True), (180, False)])
        quarter_keys = _report_keys("2025-11-02", 15)
        self.assertEqual(quarter_keys[8:12],
                         [(75, True), (90, True), (105, True), (120, True)])
        self.assertEqual(quarter_keys[12], (135, False))
        self.assertEqual(len(quarter_keys), 100)

    def test_midnight_belongs_to_original_operating_date(self):
        self.assertEqual(_report_keys("2025-12-31", 60)[-1], (1440, False))
        self.assertEqual(_report_keys("2025-12-31", 15)[-1], (0, False))
        self.assertEqual(str(_day_starts("2025-12-31", 60)[-1].tz_convert("UTC")),
                         "2026-01-01 05:00:00+00:00")


class SourceValidationTests(unittest.TestCase):
    @staticmethod
    def fake_workbook(rows):
        sheet = SimpleNamespace(values=iter([["Hour Ending"] + LOAD_ZONES + ["ERCOT"]] + rows))
        return SimpleNamespace(worksheets=[sheet], active=sheet, close=lambda: None)

    def test_missing_numeric_cell_is_not_zero(self):
        for value in (None, "", "0", True, float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                _finite(value, "test source")
        self.assertEqual(_finite(0, "test source"), 0.0)
        self.assertEqual(_finite(-2.5, "signed storage"), -2.5)

    def test_duplicate_load_hour_rejected(self):
        row = ["01/01/2025 01:00"] + [1.0] * 8 + [8.0]
        with patch("ercot_data.openpyxl.load_workbook", return_value=self.fake_workbook([row, row])):
            with self.assertRaisesRegex(ValueError, "Duplicate native-load hour"):
                _read_load(Path("unused.xlsx"), 2025)

    def test_missing_load_hour_rejected(self):
        row = ["01/01/2025 01:00"] + [1.0] * 8 + [8.0]
        with patch("ercot_data.openpyxl.load_workbook", return_value=self.fake_workbook([row])):
            with self.assertRaisesRegex(ValueError, "coverage incomplete"):
                _read_load(Path("unused.xlsx"), 2025)

    def test_nonexistent_spring_hour_rejected(self):
        row = ["03/09/2025 03:00"] + [1.0] * 8 + [8.0]
        with patch("ercot_data.openpyxl.load_workbook", return_value=self.fake_workbook([row])):
            with self.assertRaisesRegex(ValueError, "outside expected calendar"):
                _read_load(Path("unused.xlsx"), 2025)

    def test_load_region_sum_reconciled(self):
        row = ["01/01/2025 01:00"] + [1.0] * 8 + [80.0]
        with patch("ercot_data.openpyxl.load_workbook", return_value=self.fake_workbook([row])):
            with self.assertRaisesRegex(ValueError, "zones do not sum"):
                _read_load(Path("unused.xlsx"), 2025)


if __name__ == "__main__":
    unittest.main()
