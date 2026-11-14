"""Economic and feasibility checks, not just tests of file generation."""
import csv
import math
import unittest
from prepare import demand_input, power_input, simple_input, ROOT
from highs_reference import formulate, Model
from run import validate


class OptimizationChecks(unittest.TestCase):
    def test_procurement_uses_cheaper_capacity_first(self):
        for component in ('residential_and_commercial','industrial','field_use'):
            for case in ('base','low','high'):
                d=demand_input(component,case)
                result=formulate('demand',d).solve()
                for t in d['periods']:
                    expected=min(d['demand'][t],d['capacity'][t+'|primary'])
                    self.assertAlmostEqual(result['variables'][f'Buy[{t},primary]'],expected)

    def test_industrial_does_not_double_count_field_use(self):
        industrial=demand_input('industrial','base')['demand']
        field=demand_input('field_use','base')['demand']
        path=ROOT/demand_input('industrial','base')['provenance'][0]['path']
        with path.open() as f: rows=list(csv.DictReader(f))
        for t in industrial:
            self.assertAlmostEqual(industrial[t]+field[t],sum(float(r['base']) for r in rows if r['month']==t))

    def test_power_merit_order_and_units(self):
        result=formulate('power',power_input()).solve()
        self.assertAlmostEqual(result['objective_min'],2*(60*7+20*11))
        self.assertAlmostEqual(result['variables']['Generation[hour_1,efficient]'],60)

    def test_infeasible_load_is_not_silently_dropped(self):
        d=power_input(); d['load']['hour_1']=121
        with self.assertRaisesRegex(RuntimeError,'status 8'):
            formulate('power',d).solve()

    def test_supply_does_not_produce_at_a_loss(self):
        d=simple_input('supply','low')
        result=formulate('supply',d).solve()
        self.assertAlmostEqual(sum(result['variables'].values()),0)

    def test_supply_prioritizes_margin_and_takeaway(self):
        d=simple_input('supply','high')
        result=formulate('supply',d).solve()
        for t in d['periods']:
            self.assertAlmostEqual(result['variables'][f'Production[{t},producer_1]'],1)
            self.assertAlmostEqual(result['variables'][f'Production[{t},producer_2]'],0.5)

    def test_storage_arbitrage_inventory_and_direction(self):
        d=simple_input('storage','base')
        result=formulate('storage',d).solve()
        self.assertAlmostEqual(result['objective_min'],-2900000)
        self.assertAlmostEqual(result['variables']['Inventory[day_3]'],1)
        for t in d['periods']:
            self.assertLessEqual(min(result['variables'][f'Inject[{t}]'],result['variables'][f'Withdraw[{t}]']),1e-7)

    def test_storage_negative_prices_do_not_allow_simultaneous_flows(self):
        d=simple_input('storage','base'); d['price']=dict.fromkeys(d['periods'],-1000000)
        d['efficiency']=0.9
        result=formulate('storage',d).solve()
        for t in d['periods']:
            self.assertLessEqual(min(result['variables'][f'Inject[{t}]'],result['variables'][f'Withdraw[{t}]']),1e-7)

    def test_missing_production_inputs_are_rejected(self):
        d=demand_input('industrial','base')
        d.update(component='industrial',kind='demand',dataset='production',case='base')
        d['cost']['2026-11-01|primary']=None
        with self.assertRaisesRegex(ValueError,'Missing business input'):
            validate(d,'industrial','base','production')


if __name__=='__main__': unittest.main()
