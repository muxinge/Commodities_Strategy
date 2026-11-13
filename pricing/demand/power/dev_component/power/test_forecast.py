import io
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile
import numpy as np
import pandas as pd
from ercot_data import _report_keys
from ercot_forecast import OTHER, REPORTS, digest, forecast, parse_report, published_time, select_report


def report(day, kind, value=100.):
    _, dc, hc, vc = REPORTS[kind]
    frame = pd.DataFrame([{dc: pd.Timestamp(day).strftime("%m/%d/%Y"), hc: f"{k[0]//60}:00" if kind == "load" else k[0]//60,
                           vc: value, "DSTFlag": "Y" if k[1] else "N", "SYSTEM_WIDE_GEN": 999999.}
                          for k in _report_keys(day, 60)])
    return frame


def zip_frame(frame):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as z:
        z.writestr("synthetic_test_only.csv", frame.to_csv(index=False))
    return buffer.getvalue()


class ForecastTests(unittest.TestCase):
    def test_publication_timestamp_ignores_report_id(self):
        self.assertEqual(published_time("cdr.00012312.0000000000000000.20261027.223000522.test_csv.zip"), pd.Timestamp("2026-10-28T03:30:00Z"))
        with self.assertRaises(ValueError):
            published_time("cdr.00012312.0000000000000000.20261101.013000522.test_csv.zip")

    def test_selection_excludes_future_publications(self):
        rows = "".join(f"<tr><td>cdr.00012312.0000000000000000.20261027.{t}.test_csv.zip</td><td><a href='/misdownload/?id={i}'>zip</a></td></tr>" for i, t in enumerate(["220000000", "230000000"]))
        selected = select_report(rows, pd.Timestamp("2026-10-28T03:30:00Z"))
        self.assertIn("220000000", selected[1])

    def test_dst_days_and_forecast_column(self):
        for day, count in [("2026-03-08", 23), ("2026-11-01", 25), ("2026-10-28", 24)]:
            for kind in REPORTS:
                s = parse_report(zip_frame(report(day, kind)), kind, day)
                self.assertEqual(len(s), count)
                self.assertEqual(s.sum(), count * 100)
                self.assertTrue(s.index.is_unique)

    def test_missing_duplicate_and_invalid_values_rejected(self):
        f = report("2026-10-28", "load")
        for bad in [f.iloc[1:], pd.concat([f, f.iloc[:1]]), f.assign(SystemTotal=np.nan), f.assign(SystemTotal=-1), f.assign(DSTFlag="wrong")]:
            with self.assertRaises(ValueError):
                parse_report(zip_frame(bad), "load", "2026-10-28")

    def snapshot(self, folder):
        meta = {"as_of_utc": "2026-10-28T04:00:00Z", "target_date": "2026-10-28", "reports": {}, "other_supply": {"method": "synthetic test fixture"}}
        for kind, value in [("load", 1000.), ("wind", 100.), ("solar", 200.)]:
            data = zip_frame(report(meta["target_date"], kind, value))
            (folder / f"{kind}.zip").write_bytes(data)
            meta["reports"][kind] = {"published_utc": "2026-10-28T03:00:00Z", "retrieved_utc": "2026-10-28T03:30:00Z", "sha256": digest(data)}
        profile = pd.DataFrame(0., index=range(24), columns=OTHER)
        profile["coal_mwh"] = 100
        profile["storage_mwh"] = -50
        profile.index.name = "hour_local"
        profile.to_csv(folder / "other_supply.csv")
        stack = pd.DataFrame({"block_id": ["A"], "fuel": ["NG"], "capacity_mw": [600.], "heat_rate_mmbtu_per_mwh": [7.], "availability": [1.]})
        stack.to_csv(folder / "stack.csv", index=False)
        for name, key in [("other_supply.csv", "other_supply_sha256"), ("stack.csv", "stack_sha256")]:
            meta[key] = digest((folder / name).read_bytes())
        (folder / "manifest.json").write_text(json.dumps(meta))
        return meta

    def test_forecast_balance_shortfall_and_replay(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            self.snapshot(folder)
            result, summary = forecast(folder)
            np.testing.assert_allclose(result.required_gas_mw, 650.)
            np.testing.assert_allclose(result.dispatched_gas_mw, 600.)
            np.testing.assert_allclose(result.unserved_residual_mw, 50.)
            self.assertAlmostEqual(summary["gas_burn_bcf"], 24 * 600 * 7 / 1036000)
            pd.testing.assert_frame_equal(result, forecast(folder)[0])

    def test_renewable_and_import_sensitivities(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            self.snapshot(folder)
            base = forecast(folder)[0]
            less_wind = forecast(folder, wind_factor=.5)[0]
            np.testing.assert_allclose(less_wind.required_gas_mw - base.required_gas_mw, 50.)
            surplus = forecast(folder, net_imports_mw=800.)[0]
            np.testing.assert_allclose(surplus.surplus_non_gas_mw, 150.)
            self.assertEqual(surplus.gas_burn_bcf.sum(), 0.)

    def test_stale_future_and_changed_snapshots_fail(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            meta = self.snapshot(folder)
            for stamp in ["2026-10-28T05:00:00Z", "2026-10-27T00:00:00Z"]:
                meta["reports"]["load"]["published_utc"] = stamp
                (folder / "manifest.json").write_text(json.dumps(meta))
                with self.assertRaises(ValueError):
                    forecast(folder)
            self.snapshot(folder)
            (folder / "stack.csv").write_text("tampered")
            with self.assertRaises(ValueError):
                forecast(folder)

    def test_invalid_assumptions_fail(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            self.snapshot(folder)
            for kwargs in [{"wind_factor": -1}, {"solar_factor": 2}, {"availability": 2}, {"heat_content": 0}, {"net_imports_mw": float("nan")}]:
                with self.assertRaises(ValueError):
                    forecast(folder, **kwargs)


if __name__ == "__main__":
    unittest.main()
