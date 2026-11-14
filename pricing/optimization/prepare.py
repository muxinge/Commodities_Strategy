"""Prepare explicit demos and input templates; never infer missing business inputs."""
import calendar
import copy
import csv
import hashlib
import io
import subprocess
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPONENTS = {
    'residential_and_commercial': ('demand/residential_and_commercial', 'demand'),
    'industrial': ('demand/industrial', 'demand'),
    'field_use': ('demand/field_use', 'demand'),
    'power': ('demand/power', 'power'),
    'supply': ('supply', 'supply'),
    'net_storage': ('net-storage', 'storage'),
}
CASES = ('base', 'low', 'high')

DEMAND_MODEL = '''# Bcf/day quantities, days/period, USD/Bcf delivered costs.
set PERIODS ordered;
set SOURCES;
param days {PERIODS} > 0;
param demand {PERIODS} >= 0;
param cost {PERIODS,SOURCES};
param capacity {PERIODS,SOURCES} >= 0;
var Buy {t in PERIODS,s in SOURCES} >= 0, <= capacity[t,s];
minimize Objective: sum {t in PERIODS,s in SOURCES} days[t]*cost[t,s]*Buy[t,s];
subject to MeetDemand {t in PERIODS}: sum {s in SOURCES} Buy[t,s] = demand[t];
'''
POWER_MODEL = '''# MW, hours and MMBtu/MWh. Minimize fuel, not an assumed dollar cost.
# load is residual gas-generation demand AFTER non-gas supply and imports.
set PERIODS ordered;
set GENERATORS;
param hours {PERIODS} > 0;
param load {PERIODS} >= 0;
param capacity {GENERATORS} >= 0;
param availability {GENERATORS} >= 0, <= 1;
param heat_rate {GENERATORS} > 0;
var Generation {t in PERIODS,g in GENERATORS} >= 0, <= capacity[g]*availability[g];
minimize Objective: sum {t in PERIODS,g in GENERATORS} hours[t]*heat_rate[g]*Generation[t,g];
subject to MeetLoad {t in PERIODS}: sum {g in GENERATORS} Generation[t,g] = load[t];
'''
SUPPLY_MODEL = '''# Bcf/day, days/period, USD/Bcf. Objective is NEGATIVE contribution margin.
# Forecast production is not automatically a controllable production capacity.
set PERIODS ordered;
set PRODUCERS;
param days {PERIODS} > 0;
param price {PERIODS};
param cost {PERIODS,PRODUCERS};
param minimum {PERIODS,PRODUCERS} >= 0;
param capacity {t in PERIODS,p in PRODUCERS} >= minimum[t,p];
param ramp {PRODUCERS} >= 0;
param takeaway {PERIODS} >= 0;
var Production {t in PERIODS,p in PRODUCERS} >= minimum[t,p], <= capacity[t,p];
minimize Objective: sum {t in PERIODS,p in PRODUCERS} days[t]*(cost[t,p]-price[t])*Production[t,p];
subject to Takeaway {t in PERIODS}: sum {p in PRODUCERS} Production[t,p] <= takeaway[t];
subject to RampUp {t in PERIODS,p in PRODUCERS: ord(t)>1}:
    Production[t,p]-Production[prev(t),p] <= ramp[p];
subject to RampDown {t in PERIODS,p in PRODUCERS: ord(t)>1}:
    Production[prev(t),p]-Production[t,p] <= ramp[p];
'''
STORAGE_MODEL = '''# Inventory Bcf; flows Bcf/day; prices and variable costs USD/Bcf.
# This is a new simple template, not a replacement for the lead's unseen model.
set PERIODS ordered;
param days {PERIODS} > 0;
param price {PERIODS};
param injection_cost {PERIODS} >= 0;
param withdrawal_cost {PERIODS} >= 0;
param injection_limit {PERIODS} >= 0;
param withdrawal_limit {PERIODS} >= 0;
param inventory_min {PERIODS} >= 0;
param inventory_max {t in PERIODS} >= inventory_min[t];
param initial_inventory >= 0;
param terminal_inventory >= 0;
param efficiency > 0, <= 1;
var Inject {t in PERIODS} >= 0, <= injection_limit[t];
var Withdraw {t in PERIODS} >= 0, <= withdrawal_limit[t];
var Inventory {t in PERIODS} >= inventory_min[t], <= inventory_max[t];
var InjectMode {PERIODS} binary;
minimize Objective: sum {t in PERIODS} days[t]*(
    (price[t]+injection_cost[t])*Inject[t]+(withdrawal_cost[t]-price[t])*Withdraw[t]);
subject to Balance {t in PERIODS}: Inventory[t] =
    (if ord(t)=1 then initial_inventory else Inventory[prev(t)])
    + days[t]*(efficiency*Inject[t]-Withdraw[t]);
subject to InjectionMode {t in PERIODS}: Inject[t] <= injection_limit[t]*InjectMode[t];
subject to WithdrawalMode {t in PERIODS}: Withdraw[t] <= withdrawal_limit[t]*(1-InjectMode[t]);
subject to Terminal: Inventory[last(PERIODS)] = terminal_inventory;
'''
MODELS = {'demand': DEMAND_MODEL, 'power': POWER_MODEL, 'supply': SUPPLY_MODEL, 'storage': STORAGE_MODEL}


def read_csv(path):
    with path.open(newline='', encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def provenance(paths):
    return [{'path': str(p.relative_to(ROOT)), 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
            for p in paths]


def demand_input(component, case):
    label = {'residential_and_commercial': {'Residential','Commercial'},
             'industrial': {'Industrial'}, 'field_use': {'Field Use'}}[component]
    source = 'residential_and_commercial' if component == 'residential_and_commercial' else 'industrial'
    path = ROOT/'pricing/demand'/source/'output/sector_forecast.csv'
    if not path.exists():
        filename = 'residential_and_commercial.csv' if source=='residential_and_commercial' else 'industrial_and_field_use.csv'
        path = ROOT/'pricing/demand/res&comm+industrial/output'/filename
    rows = [r for r in read_csv(path) if r['component'] in label]
    periods = sorted({r['month'] for r in rows})
    if len(rows) != len(periods)*len(label) or any(r['unit'] != 'Bcf/d' for r in rows):
        raise ValueError('Incomplete, duplicate or unexpected demand input units')
    demand = {t:sum(float(r[case]) for r in rows if r['month']==t) for t in periods}
    base = {t:sum(float(r['base']) for r in rows if r['month']==t) for t in periods}
    return dict(periods=periods, sources=['primary','alternative'],
                days={t:calendar.monthrange(int(t[:4]),int(t[5:7]))[1] for t in periods},
                demand=demand,
                cost={f'{t}|{s}': (3000000 if s=='primary' else 4000000) for t in periods for s in ['primary','alternative']},
                capacity={f'{t}|{s}': (0.7*base[t] if s=='primary' else 2*base[t]) for t in periods for s in ['primary','alternative']},
                provenance=provenance([path]),
                assumptions=['Historical saved demand scenarios; not refreshed.',
                             'Procurement sources, costs and capacities are hypothetical demo values.'])


def power_input(archived=False, case='base'):
    if not archived:
        return dict(periods=['hour_1','hour_2'],generators=['efficient','peaker'],
                    hours={'hour_1':1,'hour_2':1},
                    load=dict.fromkeys(['hour_1','hour_2'], {'low':50,'base':80,'high':100}[case]),
                    capacity={'efficient':60,'peaker':60},availability={'efficient':1,'peaker':1},
                    heat_rate={'efficient':7,'peaker':11}, provenance=[],
                    assumptions=['Fully synthetic dispatch cases, not forecast uncertainty bounds.'])
    source = ROOT/'pricing/demand/power'
    # Current GitHub layout first; stale local checkout is an explicitly recorded fallback.
    folders = [source/'dev_component',source/'raahul/power']
    folder = next((p for p in folders if (p/'data/ercot_gas_stack_2024.csv').exists()), None)
    if folder is None:
        commit = '9745169b82d6f246adcf01cc8a595294d5e1d687'
        paths = ['pricing/demand/power/dev_component/data/ercot_gas_stack_2024.csv',
                 'pricing/demand/power/dev_component/examples/next_day_2026-10-28/saved_forecast/hourly_forecast.csv']
        raw = [subprocess.check_output(['git','show',commit+':'+p],cwd=ROOT) for p in paths]
        generators,hours = [list(csv.DictReader(io.StringIO(b.decode('utf-8-sig')))) for b in raw]
        source_info = [{'path':p,'commit':commit,'sha256':hashlib.sha256(b).hexdigest()} for p,b in zip(paths,raw)]
    else:
        generators = hours = source_info = None
    if folder is not None:
        stack = folder/'data/ercot_gas_stack_2024.csv'
        forecast = folder/'examples/next_day_2026-10-28/saved_forecast/hourly_forecast.csv'
        generators, hours = read_csv(stack), read_csv(forecast)
        source_info = provenance([stack,forecast])
    ids = [r['block_id'] for r in generators]
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate generator identifiers')
    return dict(periods=[r['timestamp_utc'] for r in hours],generators=ids,
                hours={r['timestamp_utc']:1 for r in hours},
                load={r['timestamp_utc']:float(r['required_gas_mw']) for r in hours},
                capacity={r['block_id']:float(r['capacity_mw']) for r in generators},
                availability={r['block_id']:float(r['availability']) for r in generators},
                heat_rate={r['block_id']:float(r['heat_rate_mmbtu_per_mwh']) for r in generators},
                provenance=source_info,
                assumptions=['Archived October 28, 2026 ERCOT snapshot, not a current or full-Permian forecast.',
                             'One hour per UTC timestamp; no ramping, start-up or minimum-run constraints.',
                             'Objective is MMBtu, not USD; no invented gas price.'])


def simple_input(kind, case):
    periods = ['day_1','day_2','day_3']
    d = dict(periods=periods,days=dict.fromkeys(periods,1),provenance=[],
             assumptions=['Fully synthetic economic and operating data; not a trading recommendation.'])
    if kind == 'supply':
        d.update(producers=['producer_1','producer_2'],
                 price=dict.fromkeys(periods,{'low':1500000,'base':3000000,'high':5000000}[case]),
                 cost={f'{t}|{p}': (2000000 if p=='producer_1' else 4000000) for t in periods for p in ['producer_1','producer_2']},
                 minimum={f'{t}|{p}':0 for t in periods for p in ['producer_1','producer_2']},
                 capacity={f'{t}|{p}':1 for t in periods for p in ['producer_1','producer_2']},
                 ramp={'producer_1':0.5,'producer_2':0.5},takeaway=dict.fromkeys(periods,1.5))
    else:
        factor = {'low':0.75,'base':1,'high':1.25}[case]
        d.update(price={t:v*factor*1000000 for t,v in zip(periods,[1,4,2])},
                 injection_cost=dict.fromkeys(periods,50000),withdrawal_cost=dict.fromkeys(periods,50000),
                 injection_limit=dict.fromkeys(periods,1),withdrawal_limit=dict.fromkeys(periods,1),
                 inventory_min=dict.fromkeys(periods,0),inventory_max=dict.fromkeys(periods,2),
                 initial_inventory=1,terminal_inventory=1,efficiency=1)
    return d


def ampl_data(d):
    # JSON strings are valid AMPL quoted strings for these validated identifiers.
    q = json.dumps
    sets = {'periods':'PERIODS','sources':'SOURCES','generators':'GENERATORS','producers':'PRODUCERS'}
    lines = ['# '+d['dataset'].upper()+' INPUT. Read README before interpreting results.']
    for name,value in d.items():
        if name in ('provenance','assumptions','dataset','case','component','kind'):
            continue
        if name in sets:
            lines.append('set '+sets[name]+' := '+' '.join(q(x) for x in value)+';')
        elif isinstance(value,dict):
            lines.append('param '+name+' :=')
            for key,v in value.items():
                parts = key.split('|')
                index = q(parts[0]) if len(parts)==1 else '['+','.join(q(x) for x in parts)+']'
                lines.append(f'  {index} {v:.15g}')
            lines.append(';')
        else:
            lines.append(f'param {name} := {value:.15g};')
    return '\n'.join(lines)+'\n'


def prepare():
    for component,(relative,kind) in COMPONENTS.items():
        folder = ROOT/'pricing'/relative/'ampl'
        (folder/'inputs').mkdir(parents=True,exist_ok=True)
        (folder/'model.mod').write_text(MODELS[kind])
        for case in CASES:
            d = demand_input(component,case) if kind=='demand' else power_input(case=case) if kind=='power' else simple_input(kind,case)
            d.update(component=component,kind=kind,case=case,dataset='demo')
            save(folder,d)
            template = copy.deepcopy(d)
            template['dataset'] = 'production'
            template['provenance'] = []
            template['assumptions'] = ['REQUIRES verified scope, units, input sources, costs and operating limits.']
            for key,value in list(template.items()):
                if key in ('cost','capacity','price','minimum','ramp','takeaway','injection_cost','withdrawal_cost',
                           'injection_limit','withdrawal_limit','inventory_min','inventory_max','initial_inventory',
                           'terminal_inventory','efficiency','availability','heat_rate','load'):
                    template[key] = dict.fromkeys(value,None) if isinstance(value,dict) else None
            if kind!='demand':
                template['assumptions'].append('Period and entity identifiers are placeholders; replace with verified assets and delivery periods.')
            (folder/'inputs'/f'production_{case}.template.json').write_text(json.dumps(template,indent=2)+'\n')
        if kind=='power':
            d=power_input(archived=True)
            d.update(component=component,kind=kind,case='base',dataset='archived')
            save(folder,d)
        (folder/'run_all_demo.run').write_text('\n'.join(f'include run_demo_{case}.run;' for case in CASES)+'\n')


def save(folder,d):
    stem=d['dataset']+'_'+d['case']
    (folder/'inputs'/f'{stem}.json').write_text(json.dumps(d,indent=2)+'\n')
    (folder/'inputs'/f'{stem}.dat').write_text(ampl_data(d))
    var_loops={
        'demand': [('t in PERIODS,s in SOURCES','Buy','%s,%s','t,s','t,s')],
        'power': [('t in PERIODS,g in GENERATORS','Generation','%s,%s','t,g','t,g')],
        'supply': [('t in PERIODS,p in PRODUCERS','Production','%s,%s','t,p','t,p')],
        'storage': [('t in PERIODS',v,'%s','t','t') for v in ('Inject','Withdraw','Inventory','InjectMode')],
    }
    decision_output=''.join('for {'+loop+'} printf "AMPL_VAR\\t'+var+'['+fmt+']\\t%.15g\\n", '+
                            args+', '+var+'['+index+'];\n'
                            for loop,var,fmt,args,index in var_loops[d['kind']])
    (folder/f'run_{stem}.run').write_text(
        'reset;\nmodel model.mod;\ndata inputs/'+stem+'.dat;\noption solver highs;\nsolve;\n'
        'if solve_result_num >= 100 then { printf "FAILED: %s\\n", solve_result; exit 1; }\n'
        'printf "AMPL_RESULT,%s,%.15g\\n", solve_result, Objective;\n'+decision_output)


if __name__=='__main__':
    prepare()
