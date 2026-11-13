import unittest
import numpy as np
import pandas as pd
from ercot_dispatch import dispatch


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.stack = pd.DataFrame({"block_id": ["A", "B"], "fuel": ["NG", "NG"],
                                   "capacity_mw": [100., 50.], "heat_rate_mmbtu_per_mwh": [7., 10.],
                                   "availability": [1., 1.]})

    def test_partial_first_and_final_generator(self):
        out, _, allocations = dispatch([25, 125], self.stack)
        np.testing.assert_allclose(allocations, [[25, 0], [100, 25]])
        np.testing.assert_allclose(out.heat_input_mmbtu_per_hour, [175, 950])
        np.testing.assert_allclose(out.dispatched_gas_mw, [25, 125])

    def test_capacity_shortfall_is_explicit(self):
        out, _, _ = dispatch([200], self.stack)
        self.assertEqual(out.dispatched_gas_mw.iloc[0], 150)
        self.assertEqual(out.unserved_residual_mw.iloc[0], 50)
        self.assertEqual(out.heat_input_mmbtu_per_hour.iloc[0], 1200)

    def test_availability_and_zero_demand(self):
        out, _, a = dispatch([0, 100], self.stack, .5)
        np.testing.assert_allclose(a, [[0, 0], [50, 25]])
        self.assertEqual(out.unserved_residual_mw.iloc[1], 25)
        self.assertTrue(np.isnan(out.weighted_heat_rate.iloc[0]))

    def test_merit_order_independent_of_input_order(self):
        out, order, _ = dispatch([50], self.stack.iloc[::-1])
        self.assertEqual(order.block_id.iloc[0], "A")
        self.assertEqual(out.heat_input_mmbtu_per_hour.iloc[0], 350)

    def test_energy_and_fuel_reconcile(self):
        out, order, a = dispatch(np.arange(0, 250), self.stack)
        np.testing.assert_allclose(out.required_gas_mw, out.dispatched_gas_mw + out.unserved_residual_mw)
        np.testing.assert_allclose(out.heat_input_mmbtu_per_hour, a @ order.heat_rate_mmbtu_per_mwh)
        self.assertTrue((a <= order.capacity_mw.to_numpy()).all())

    def test_invalid_inputs_fail(self):
        for demand in [[-1], [float("nan")], []]:
            with self.assertRaises(ValueError):
                dispatch(demand, self.stack)
        for factor in [-.1, 1.1, float("nan")]:
            with self.assertRaises(ValueError):
                dispatch([1], self.stack, factor)
        for column, value in [("fuel", "NUC"), ("capacity_mw", 0), ("heat_rate_mmbtu_per_mwh", float("nan")), ("availability", -1)]:
            bad = self.stack.copy()
            bad.loc[0, column] = value
            with self.assertRaises(ValueError):
                dispatch([1], bad)


if __name__ == "__main__":
    unittest.main()
