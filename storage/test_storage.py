import json
import tempfile
import unittest
from pathlib import Path
import numpy as np
import pandas as pd
from model import daily, monthly

ROOT=Path(__file__).resolve().parent

class StorageTests(unittest.TestCase):
    def test_public_replay(self):
        hist, checks, result=monthly(ROOT/"example")
        published=json.loads((ROOT/"example/published/forecast.json").read_text())
        self.assertAlmostEqual(result["net_storage_bcf"],published["net_storage_bcf"])
        self.assertAlmostEqual(hist.loc["2026-08","stock_change_bcf"],(2748+1449-2821-2073)/1000)
        self.assertTrue(pd.isna(hist.loc["2022-02","total_stock_bcf"]))
        self.assertAlmostEqual(result["mae_bcf"]["seasonal_bcf"],(checks.seasonal_bcf-checks.actual_bcf).abs().mean())

    def test_physical_flow_and_equivalent_end_stocks(self):
        dates=pd.date_range("2025-01-01",periods=29)
        issue="2025-01-30"
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"export.csv"
            flow=pd.DataFrame(dict(gas_day=dates,keystone_injection_mmcf=20,keystone_withdrawal_mmcf=5,
                                   waha_injection_mmcf=1,waha_withdrawal_mmcf=26))
            flow.to_csv(path,index=False)
            _,f,s=daily(path,issue,"reported")
            self.assertAlmostEqual(s["net_storage_bcf"],-.07)
            inventory=pd.DataFrame(dict(gas_day=dates,keystone_end_stock_mmcf=300+np.arange(29)*15,
                                        waha_end_stock_mmcf=1000-np.arange(29)*25))
            inventory.to_csv(path,index=False)
            self.assertAlmostEqual(daily(path,issue,"reported")[2]["net_storage_bcf"],s["net_storage_bcf"])
            for bad in [flow.drop(index=8),pd.concat([flow,flow.tail(1)]),flow.assign(waha_injection_mmcf=np.nan),
                        flow.assign(keystone_withdrawal_mmcf=-1)]:
                bad.to_csv(path,index=False)
                with self.assertRaises(ValueError):
                    daily(path,issue,"reported")

if __name__=="__main__":
    unittest.main()
