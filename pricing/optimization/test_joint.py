"""Physical, information, economic and contract tests for the joint model."""
import copy
import csv
from pathlib import Path
import tempfile
import unittest

from joint import solve,benchmark
from joint_data import demo,validate,key,DOMAINS
from joint_reference import name,weighted_cvar
from joint_contract import import_demand,CORE


class JointPhysics(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.d=demo();cls.r=solve(cls.d,'reference')

    def test_shared_gas_and_electric_balances(self):
        for row in self.r['allocation']:
            self.assertAlmostEqual(row['gas_balance_residual'],0,places=8)
            k=key(row['period'],row['scenario'])
            expected=sum(self.r['variables'][name('Generation',row['period'],g,row['scenario'])] for g in self.d['G'])
            self.assertAlmostEqual(expected,self.d['residual_gas_load'][k])

    def test_field_use_tracks_gross_production_and_is_counted_once(self):
        for row in self.r['allocation']:
            amount=sum(self.d['field_fraction'][p]*self.r['variables'][name('Production',row['period'],p,row['scenario'])] for p in self.d['P'])
            self.assertAlmostEqual(row['field_use'],amount)

    def test_power_burn_uses_documented_energy_conversion(self):
        for row in self.r['allocation']:
            expected=24*sum(self.d['heat_rate'][g]*self.r['variables'][name('Generation',row['period'],g,row['scenario'])] for g in self.d['G'])/self.d['heat_content']
            self.assertAlmostEqual(row['power_burn'],expected)

    def test_first_day_commitments_do_not_know_the_scenario(self):
        t=self.d['T'][0];base=self.d['S'][0]
        for var,entities in [('Production',self.d['P']),('Inject',self.d['A']),('Withdraw',self.d['A']),('Mode',self.d['A']),('On',self.d['G'])]:
            for entity in entities:
                for s in self.d['S']:
                    self.assertAlmostEqual(self.r['variables'][name(var,t,entity,s)],self.r['variables'][name(var,t,entity,base)])

    def test_storage_losses_inventory_floor_and_no_simultaneous_flows(self):
        x=self.r['variables']
        for a in self.d['A']:
            for s in self.d['S']:
                opening=self.d['stock_initial'][a]
                for t in self.d['T']:
                    inj,out,stock=[x[name(v,t,a,s)] for v in ('Inject','Withdraw','Stock')]
                    self.assertLessEqual(min(inj,out),1e-8)
                    self.assertAlmostEqual(stock,self.d['retention'][a]*opening+self.d['eta_in'][a]*inj-out/self.d['eta_out'][a])
                    for l in self.d['L']:
                        k=key(a,l)
                        self.assertLessEqual(inj,self.d['inj_intercept'][k]+self.d['inj_slope'][k]*opening+1e-8)
                        self.assertLessEqual(out,self.d['out_intercept'][k]+self.d['out_slope'][k]*opening+1e-8)
                    opening=stock
                self.assertGreaterEqual(opening,self.d['stock_floor'][a]-1e-8)

    def test_generator_reserves_transitions_and_initial_ramps(self):
        d=self.d;x=self.r['variables']
        for s in d['S']:
            for i,t in enumerate(d['T']):
                spare=0
                for g in d['G']:
                    gen,on,start,stop=[x[name(v,t,g,s)] for v in ('Generation','On','Start','Stop')]
                    old_gen=x[name('Generation',d['T'][i-1],g,s)] if i else d['gen_initial'][g]
                    old_on=x[name('On',d['T'][i-1],g,s)] if i else d['on_initial'][g]
                    self.assertAlmostEqual(on-old_on,start-stop)
                    self.assertLessEqual(start+stop,1+1e-8)
                    self.assertLessEqual(gen-old_gen,d['ramp_up'][g]*old_on+d['startup_ramp'][g]*start+1e-8)
                    self.assertLessEqual(old_gen-gen,d['ramp_down'][g]*on+d['shutdown_ramp'][g]*stop+1e-8)
                    spare+=d['gen_cap'][g]*d['available'][key(t,g,s)]*on-gen
                self.assertGreaterEqual(spare,d['reserve'][key(t,s)]-1e-8)

    def test_infeasible_gas_cannot_be_hidden_by_unserved_demand(self):
        d=demo()
        d['firm_cap']=dict.fromkeys(d['T'],0)
        d['spot_cap']=dict.fromkeys(d['spot_cap'],0)
        for p in d['P']: d['prod_initial'][p]=0
        d['prod_cap']=dict.fromkeys(d['prod_cap'],0)
        d['withdraw_cap']=dict.fromkeys(d['A'],0)
        with self.assertRaisesRegex(RuntimeError,'status 8'): solve(d,'reference')

    def test_initial_production_state_is_respected(self):
        d=demo();p=d['P'][0];d['prod_ramp'][p]=0
        for s in d['S']:d['prod_cap'][key(d['T'][0],p,s)]=0
        with self.assertRaisesRegex(RuntimeError,'status 8'):solve(d,'reference')

    def test_insufficient_reserve_is_infeasible(self):
        d=demo();d['reserve'][key(d['T'][0],'high')]=1000
        with self.assertRaisesRegex(RuntimeError,'status 8'):solve(d,'reference')

    def test_multiple_storage_assets_keep_separate_inventories(self):
        d=demo();a=d['A'][0];d['A'].append('storage_2')
        for param,domain in DOMAINS.items():
            if domain=='A':d[param]['storage_2']=d[param][a]
            elif domain=='AL':
                for l in d['L']:d[param][key('storage_2',l)]=d[param][key(a,l)]
        r=solve(d,'reference')
        for asset in d['A']:
            for s in d['S']:
                self.assertGreaterEqual(r['variables'][name('Stock',d['T'][-1],asset,s)],d['stock_floor'][asset]-1e-8)

    def test_negative_prices_remain_bounded_and_directional(self):
        d=demo();d['firm_price']=dict.fromkeys(d['T'],-1e6);d['spot_price']=dict.fromkeys(d['spot_price'],-1e6)
        r=solve(d,'reference')
        for t in d['T']:
            for s in d['S']:
                for a in d['A']:
                    self.assertLessEqual(min(r['variables'][name('Inject',t,a,s)],r['variables'][name('Withdraw',t,a,s)]),1e-8)


class RiskAndInputs(unittest.TestCase):
    def test_cvar_fractional_probability_mass(self):
        self.assertAlmostEqual(weighted_cvar({'a':10,'b':100},{'a':.9,'b':.1},.8),55)

    def test_risk_aversion_changes_the_hedging_decision(self):
        d=demo();d['probability']={'base':.95,'low':.025,'high':.025};d['alpha']=.95
        for t in d['T']:
            for s in d['S']:
                d['spot_price'][key(t,s)]={'base':2e6,'low':1.5e6,'high':12e6}[s]
                for p in d['P']:d['prod_cap'][key(t,p,s)]=0
        d['prod_initial']=dict.fromkeys(d['P'],0)
        for a in d['A']:
            d['inject_cap'][a]=d['withdraw_cap'][a]=0;d['retention'][a]=1
            d['stock_floor'][a]=d['stock_initial'][a];d['terminal_credit'][a]=0
        d['risk_weight']=0;neutral=solve(d,'reference')
        d['risk_weight']=2;averse=solve(d,'reference')
        self.assertGreater(averse['expected_cost_usd'],neutral['expected_cost_usd'])
        self.assertLess(averse['worst_case_cost_usd'],neutral['worst_case_cost_usd'])
        self.assertGreater(sum(averse['firm_nominations_bcfd'].values()),sum(neutral['firm_nominations_bcfd'].values()))

    def test_perfect_information_is_a_lower_bound(self):
        d=demo();r=solve(d,'reference')
        self.assertGreaterEqual(r['expected_cost_usd']+1e-7,benchmark(d,'reference'))

    def test_invalid_probability_units_supply_basis_and_unknown_fields(self):
        for mutate in (lambda d:d['probability'].update(high=.9),
                       lambda d:d['units'].update(gas_cost='USD/MMBtu'),
                       lambda d:d.update(supply_basis='marketed'),
                       lambda d:d.update(extra_demand_field_use=.1),
                       lambda d:d['prod_cap'].pop(next(iter(d['prod_cap']))),
                       lambda d:d['spot_price'].update({next(iter(d['spot_price'])):float('nan')})):
            d=demo();mutate(d)
            with self.assertRaises(ValueError):validate(d)

    def test_mixed_or_overlapping_periods_are_rejected(self):
        d=demo();d['T']=['2026-11','2026-11-15','2026-11-16']
        with self.assertRaises(ValueError):validate(d)

    def test_production_provenance_must_cover_inputs_and_be_fresh(self):
        d=demo();d['dataset_kind']='production'
        with self.assertRaises(ValueError):validate(d)
        d['provenance']=[dict(kind=k,source='test-fixture',as_of=d['as_of'],node=d['node']) for k in
                         ('asset_parameters','economics','scenario_probabilities','supply_basis')]
        validate(d)
        d['provenance'][0]['as_of']='2024-01-01'
        with self.assertRaisesRegex(ValueError,'stale'):validate(d)


class ContractImport(unittest.TestCase):
    def fixture(self):
        d=demo();d['S']=['base'];d['node']='permian'
        rows=[]
        for t in d['T']:
            for component,value in [('Residential',.03),('Commercial',.02),('Industrial',.2),('FieldUse',.4),('PowerBurn',99)]:
                rows.append(dict(component=component,period=t,period_type='day',scenario='base',value=value,
                                 node='permian',issued_at=d['as_of'],source_vintage=d['as_of'],method='test-fixture'))
        rows.append(dict(rows[0],period='2026-11',period_type='bom',value=999))
        return d,rows

    def write(self,path,rows):
        with path.open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=sorted(CORE));w.writeheader();w.writerows(rows)

    def test_only_daily_sector_demand_is_consumed(self):
        d,rows=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'contract.csv';self.write(p,rows);out,meta=import_demand(d,[p])
        self.assertEqual(meta['daily_rows_consumed'],9)
        self.assertEqual(out['industrial'][key(d['T'][0],'base')],.2)
        self.assertEqual(meta['field_use_reference_bcfd'][key(d['T'][0],'base')],.4)
        self.assertNotIn('power_burn',out)

    def test_duplicate_stale_wrong_node_and_missing_rows_fail(self):
        for error in ('duplicate','stale','future','node','missing','nan'):
            d,rows=self.fixture()
            if error=='duplicate':rows.append(dict(rows[0]))
            elif error=='stale':rows[0]['source_vintage']='2024-01-01'
            elif error=='future':rows[0]['issued_at']='2027-01-01'
            elif error=='node':rows[0]['node']='other'
            elif error=='missing':rows.pop(0)
            else:rows[0]['value']='NaN'
            with tempfile.TemporaryDirectory() as td:
                p=Path(td)/'contract.csv';self.write(p,rows)
                with self.assertRaises(ValueError):import_demand(d,[p])


class AMPLParity(unittest.TestCase):
    def test_joint_ampl_matches_independent_formulation(self):
        d=demo()
        try: actual=solve(d,'ampl','parity-test')
        except RuntimeError as e:
            if 'license lease' in str(e): self.skipTest(str(e))
            raise
        reference=solve(d,'reference')
        self.assertAlmostEqual(actual['objective_min'],reference['objective_min'],places=4)
        self.assertLessEqual(actual['max_violation'],1e-6)


if __name__=='__main__':unittest.main()
