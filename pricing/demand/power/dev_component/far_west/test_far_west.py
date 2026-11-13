import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from model import features, run

EXAMPLE = Path(__file__).parent/'example'


class FarWestTests(unittest.TestCase):
    def test_monthly_inputs_lag_across_year_boundary(self):
        production = pd.DataFrame({'oil_mmbbl_d':[4.,5.],'marketed_gas_bcf_d':[20.,21.]},
                                  index=pd.period_range('2025-09',periods=2,freq='M'))
        days=pd.DataFrame({'midland_odessa_c':[10.,10.],'pecos_c':[26.,26.]},
                          index=pd.to_datetime(['2025-12-31','2026-01-01']))
        x=features(days,production)
        np.testing.assert_equal(x.oil_mmbbl_d.values,[4.,5.])
        np.testing.assert_equal(x.heating_c.values,[4.,4.])
        np.testing.assert_equal(x.cooling_c.values,[4.,4.])

    def test_fixed_snapshot_matches_survey_and_weekly_outputs(self):
        with tempfile.TemporaryDirectory() as temp:
            dest=Path(temp)/'replay'
            summary=run(EXAMPLE/'inputs',dest)
            issued=pd.read_csv(EXAMPLE/'published/weekly_power.csv')
            replay=pd.read_csv(dest/'weekly_power.csv')
            pd.testing.assert_frame_equal(issued,replay)
            self.assertAlmostEqual(summary['weekly_power_burn_bcf'],replay.power_burn_bcf.sum())
            fuel=pd.read_csv(EXAMPLE/'inputs/plant_fuel.csv')
            known=fuel.loc[fuel.month=='2025-11','fuel_mcf'].sum()/1e6
            load=pd.read_csv(EXAMPLE/'inputs/history.csv')
            mwh=load.loc[load.date.str.startswith('2025-11'),'load_mwh'].sum()
            np.testing.assert_allclose(replay.power_burn_bcf,replay.load_mwh*known/mwh)
