"""Model invariants independent of the downloaded ERCOT workbooks.

Run from this folder with: python -m unittest test_model -v
"""
import argparse
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from ercot_power_model import (
    NON_GAS,
    TIMEZONE,
    aggregate_results,
    energy_to_bcf,
    fit_backcast,
    generation_metrics,
    percent_label,
    positive,
    write_summary,
)


def example_year():
    index = pd.date_range("2025-01-01", "2026-01-01", inclusive="left",
                          freq="h", tz=TIMEZONE).tz_convert("UTC")
    frame = pd.DataFrame(0.0, index=index,
                         columns=["load_mwh", "gas_mwh", "gas_cc_mwh", *NON_GAS])
    frame["load_mwh"] = 1000.0
    frame["coal_mwh"] = 200.0
    frame["nuclear_mwh"] = 100.0
    frame["wind_mwh"] = 100.0
    frame["storage_mwh"] = -20.0
    frame["other_mwh"] = 20.0
    frame["gas_mwh"] = 50.0
    frame["gas_cc_mwh"] = 600.0
    return frame


class GasModelTests(unittest.TestCase):
    def test_physical_energy_volume_conversion(self):
        # 1 million MWh at 8 MMBtu/MWh and 1 MMBtu/Mcf = 8 Bcf.
        self.assertAlmostEqual(energy_to_bcf(1_000_000, 8.0, 1.0), 8.0)
        # 100 MW operating for 24 h produces 2,400 MWh, not 100 MWh.
        self.assertAlmostEqual(energy_to_bcf(100 * 24, 8.0, 1.0), 0.0192)
        np.testing.assert_allclose(energy_to_bcf(np.array([0.0, 1_000_000.0]), 8, 1), [0, 8])

    def test_known_offset_and_signed_charging(self):
        result, fitted = fit_backcast(example_year())
        self.assertEqual(fitted["balance_offset_mwh_per_hour"], 50)
        self.assertTrue((result["non_gas_net_mwh"] == 400).all())
        self.assertTrue((result["raw_residual_gas_mwh"] == 600).all())
        self.assertTrue((result["estimated_gas_mwh"] == 650).all())
        self.assertEqual(fitted["metrics"]["holdout"]["calibrated"]["mae_mwh_per_hour"], 0)

    def test_holdout_target_does_not_enter_prediction(self):
        frame = example_year()
        first, first_fit = fit_backcast(frame)
        holdout = first["split"] == "holdout"
        frame.loc[holdout, "gas_mwh"] += np.arange(holdout.sum()) + 10_000
        second, second_fit = fit_backcast(frame)
        pd.testing.assert_series_equal(first["estimated_gas_mwh"], second["estimated_gas_mwh"])
        pd.testing.assert_series_equal(first["estimated_burn_base_bcf"], second["estimated_burn_base_bcf"])
        self.assertEqual(first_fit["balance_offset_mwh_per_hour"], second_fit["balance_offset_mwh_per_hour"])
        self.assertGreater(second_fit["metrics"]["holdout"]["calibrated"]["mae_mwh_per_hour"], 10_000)

    def test_local_cutoff_and_dst_energy_conservation(self):
        result, fitted = fit_backcast(example_year())
        local = result.index.tz_convert(TIMEZONE)
        self.assertTrue((result.loc[local < pd.Timestamp("2025-10-01", tz=TIMEZONE), "split"] == "train").all())
        self.assertTrue((result.loc[local >= pd.Timestamp("2025-10-01", tz=TIMEZONE), "split"] == "holdout").all())
        self.assertEqual(fitted["metrics"]["train"]["calibrated"]["hours"], 6551)
        self.assertEqual(fitted["metrics"]["holdout"]["calibrated"]["hours"], 2209)
        daily, monthly = aggregate_results(result)
        self.assertEqual(len(daily), 365)
        self.assertEqual(len(monthly), 12)
        self.assertEqual(daily.loc["2025-03-09", "hours"], 23)
        self.assertEqual(daily.loc["2025-11-02", "hours"], 25)
        self.assertEqual(daily.loc["2025-03-09", "estimated_gas_mwh"], 650 * 23)
        self.assertEqual(daily.loc["2025-11-02", "estimated_gas_mwh"], 650 * 25)
        for column in ["estimated_gas_mwh", "estimated_burn_base_bcf", "reported_generation_implied_burn_bcf"]:
            self.assertAlmostEqual(result[column].sum(), daily[column].sum(), places=8)
            self.assertAlmostEqual(result[column].sum(), monthly[column].sum(), places=8)

    def test_negative_prediction_is_clipped_without_inventing_gas(self):
        frame = example_year()
        frame.loc[frame.index[-1], "load_mwh"] = 0
        result, fitted = fit_backcast(frame)
        self.assertEqual(result.iloc[-1]["residual_gas_unclipped_mwh"], -400)
        self.assertEqual(result.iloc[-1]["estimated_gas_mwh"], 0)
        self.assertEqual(result.iloc[-1]["estimated_burn_base_bcf"], 0)
        self.assertEqual(fitted["calibrated_clipped_hours"], 1)

    def test_error_metrics_on_known_values(self):
        metrics = generation_metrics([10, 20], [12, 16])
        self.assertEqual(metrics["mae_mwh_per_hour"], 3)
        self.assertAlmostEqual(metrics["rmse_mwh_per_hour"], np.sqrt(10))
        self.assertEqual(metrics["bias_mwh_per_hour"], -1)
        self.assertEqual(metrics["wape_pct"], 20)

    def test_zero_generation_wape_is_json_safe_and_labeled(self):
        metrics = generation_metrics([0, 0], [0, 10])
        self.assertIsNone(metrics["wape_pct"])
        self.assertEqual(metrics["mae_mwh_per_hour"], 5)
        json.dumps(metrics, allow_nan=False)
        self.assertEqual(percent_label(metrics["wape_pct"]), "n/a (zero reported generation)")
        frame = example_year()
        frame[["gas_mwh", "gas_cc_mwh"]] = 0.0
        _, fitted = fit_backcast(frame)
        json.dumps(fitted, allow_nan=False)
        self.assertIsNone(fitted["metrics"]["holdout"]["calibrated"]["wape_pct"])

    def test_custom_cutoff_report_uses_actual_periods(self):
        hourly, fitted = fit_backcast(example_year(), train_end="2025-06-30")
        self.assertEqual(fitted["train_end_local_inclusive"], "2025-06-30")
        self.assertEqual(fitted["holdout_start_local"], "2025-07-01")
        self.assertEqual(fitted["holdout_end_local"], "2025-12-31")
        daily, monthly = aggregate_results(hourly)
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp)
            write_summary(daily, monthly, fitted, {}, destination)
            report = (destination / "RESULTS.md").read_text()
        self.assertIn("Training (2025-01-01 through 2025-06-30)", report)
        self.assertIn("Holdout (2025-07-01 through 2025-12-31)", report)
        self.assertNotIn("January–September", report)
        self.assertNotIn("October–December", report)

    def test_invalid_model_inputs_fail_explicitly(self):
        frame = example_year()
        bad = frame.copy()
        bad.iloc[0, 0] = np.nan
        with self.assertRaises(ValueError):
            fit_backcast(bad)
        with self.assertRaises(ValueError):
            fit_backcast(frame.drop(columns="wind_mwh"))
        with self.assertRaises(ValueError):
            fit_backcast(frame.drop(frame.index[5]))
        bad = frame.copy()
        bad.index = bad.index.tz_localize(None)
        with self.assertRaises(ValueError):
            fit_backcast(bad)
        with self.assertRaises(ValueError):
            fit_backcast(frame, train_end="2025-12-31")
        with self.assertRaises(ValueError):
            fit_backcast(frame, low_heat_rate=9, high_heat_rate=7)
        for malformed in ["2025-9-30", "2025-09-30T12:00:00", "2025-02-30"]:
            with self.subTest(cutoff=malformed), self.assertRaises(ValueError):
                fit_backcast(frame, train_end=malformed)

    def test_invalid_physical_assumptions_fail(self):
        for invalid in [0, -1, np.nan, np.inf]:
            with self.subTest(value=invalid):
                with self.assertRaises(ValueError):
                    energy_to_bcf(1, heat_rate=invalid)
                with self.assertRaises(ValueError):
                    energy_to_bcf(1, heat_content=invalid)
                with self.assertRaises(argparse.ArgumentTypeError):
                    positive(str(invalid))


if __name__ == "__main__":
    unittest.main()
