"""Validated daily input schema for the joint model; no invented production inputs."""
from datetime import date, timedelta
from itertools import product
import math
import re

SETS = ('T','S','P','G','A','L')
SCALARS = ('alpha','risk_weight','heat_content')
DOMAINS = {
    'probability':'S', 'firm_price':'T','firm_cap':'T',
    **{x:'TS' for x in ('spot_price','spot_cap','residential','commercial','industrial','residual_gas_load','reserve','takeaway')},
    **{x:'TPS' for x in ('prod_cost','prod_min','prod_cap')},
    **{x:'P' for x in ('prod_initial','prod_ramp','field_fraction')},
    **{x:'G' for x in ('gen_cap','gen_min','heat_rate','gen_vom','startup_cost','no_load_cost',
                      'gen_initial','on_initial','ramp_up','ramp_down','startup_ramp','shutdown_ramp')},
    'available':'TGS',
    **{x:'A' for x in ('stock_min','stock_max','stock_initial','stock_floor','eta_in','eta_out','retention',
                      'inject_cap','withdraw_cap','inject_cost','withdraw_cost','terminal_credit')},
    **{x:'AL' for x in ('inj_intercept','inj_slope','out_intercept','out_slope')},
}
UNITS = {'gas_rate':'Bcf/day','inventory':'Bcf','gas_cost':'USD/Bcf',
         'power':'MW','heat_rate':'MMBtu/MWh','heat_content':'MMBtu/Bcf',
         'generator_vom':'USD/MWh','startup_cost':'USD/start','no_load_cost':'USD/hour'}
SIGNED = {'firm_price','spot_price','prod_cost','terminal_credit','inj_intercept','inj_slope','out_intercept','out_slope'}
METADATA = {'dataset_kind','node','supply_basis','boundary','units','provenance','assumptions','as_of','max_input_age_days'}


def key(*args):
    return '|'.join(args)


def validate(d):
    if not isinstance(d,dict): raise ValueError('Joint input must be a JSON object')
    required=set(SETS)|set(SCALARS)|set(DOMAINS)|METADATA
    if set(d)!=required:
        raise ValueError(f'Input fields: missing={sorted(required-set(d))}, unexpected={sorted(set(d)-required)}')
    for name in SETS:
        values=d[name]
        if not isinstance(values,list) or not values or any(not isinstance(v,str) or
                not re.fullmatch(r'[A-Za-z0-9_.:-]+',v) for v in values) or len(set(values))!=len(values):
            raise ValueError(f'{name} must contain unique, nonempty safe identifiers')
    dates=[date.fromisoformat(t) for t in d['T']]
    if not isinstance(d['as_of'],str): raise ValueError('Set as_of to an explicit YYYY-MM-DD date')
    as_of=date.fromisoformat(d['as_of'])
    if dates[0]<=as_of: raise ValueError('Delivery periods must be after the explicit as-of date')
    if any(b-a!=timedelta(days=1) for a,b in zip(dates,dates[1:])):
        raise ValueError('Only consecutive daily periods are supported; never mix BOM/month/day horizons')
    if d['units']!=UNITS: raise ValueError('Unexpected units; explicit conversion required')
    if d['supply_basis']!='gross_before_field_use':
        raise ValueError('Supply must be gross before field use; marketed STEO cannot be used as this capacity')
    if d['boundary']!='single_node_local_service_no_exports':
        raise ValueError('This is a reduced local-service problem, not a whole-basin balance')
    if d['dataset_kind'] not in ('demo','production'): raise ValueError('Invalid dataset_kind')
    if not isinstance(d['node'],str) or not d['node'].strip(): raise ValueError('A common gas node is required')
    if not isinstance(d['assumptions'],list) or not isinstance(d['provenance'],list):
        raise ValueError('Assumptions and provenance must be lists')
    if d['dataset_kind']=='production' and not d['provenance']:
        raise ValueError('Production data requires verified source provenance')
    if isinstance(d['max_input_age_days'],bool) or not isinstance(d['max_input_age_days'],int) or d['max_input_age_days']<0:
        raise ValueError('An explicit nonnegative maximum input age in days is required')
    if d['dataset_kind']=='production':
        kinds=set()
        for record in d['provenance']:
            if not isinstance(record,dict) or not all(record.get(x) for x in ('kind','source','as_of','node')):
                raise ValueError('Production provenance needs kind, source, as_of and node')
            if record['node']!=d['node']: raise ValueError('Provenance gas-node mismatch')
            age=(as_of-date.fromisoformat(record['as_of'])).days
            if age<0 or age>d['max_input_age_days']: raise ValueError('Future-dated or stale production input')
            kinds.add(record['kind'])
        if not {'asset_parameters','economics','scenario_probabilities','supply_basis'}<=kinds:
            raise ValueError('Production inputs need asset, economic, scenario-probability and gross-supply-basis sources')
    def number(v,name):
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v):
            raise ValueError(f'{name} must be a finite number, not a placeholder')
    for name in SCALARS: number(d[name],name)
    for name,domain in DOMAINS.items():
        expected={key(*indices) for indices in product(*(d[x] for x in domain))}
        if not isinstance(d[name],dict) or set(d[name])!=expected:
            raise ValueError(f'Incomplete or unexpected indices for {name}')
        for k,v in d[name].items():
            number(v,f'{name}[{k}]')
            if name not in SIGNED and v<0: raise ValueError(f'Negative {name}[{k}]')
    if not 0<=d['alpha']<1 or d['risk_weight']<0 or d['heat_content']<=0:
        raise ValueError('Invalid risk settings or heat content')
    if any(v<=0 for v in d['probability'].values()) or not math.isclose(sum(d['probability'].values()),1,rel_tol=0,abs_tol=1e-10):
        raise ValueError('Scenario probabilities must be positive and sum to one')
    if any(v>=1 for v in d['field_fraction'].values()): raise ValueError('Field-use fraction must be below 1')
    if any(v>1 for v in d['available'].values()): raise ValueError('Availability exceeds one')
    for k,v in d['prod_min'].items():
        if v>d['prod_cap'][k]: raise ValueError('Production minimum exceeds capacity')
    for g in d['G']:
        if d['on_initial'][g] not in (0,1) or d['heat_rate'][g]<=0 or d['gen_cap'][g]<=0:
            raise ValueError('Invalid initial generator state, capacity or heat rate')
        if d['gen_min'][g]>d['gen_cap'][g] or not d['gen_min'][g]*d['on_initial'][g]<=d['gen_initial'][g]<=d['gen_cap'][g]*d['on_initial'][g]:
            raise ValueError('Initial generation is inconsistent with on/off and capacity limits')
    for a in d['A']:
        low,high=d['stock_min'][a],d['stock_max'][a]
        if low>high or not low<=d['stock_initial'][a]<=high or not low<=d['stock_floor'][a]<=high:
            raise ValueError('Storage initial/floor inventory is outside capacity bounds')
        if any(not 0<d[x][a]<=1 for x in ('eta_in','eta_out','retention')):
            raise ValueError('Efficiencies and daily retention must be in (0,1]')
        for l in d['L']:
            for intercept,slope in (('inj_intercept','inj_slope'),('out_intercept','out_slope')):
                if min(d[intercept][key(a,l)]+d[slope][key(a,l)]*v for v in (low,high)) < -1e-10:
                    raise ValueError('Ratchet line permits a negative rate inside the inventory range')


def demo():
    """All operating/economic values here are synthetic and explicitly marked."""
    d=dict(T=['2026-11-14','2026-11-15','2026-11-16'],S=['base','low','high'],
           P=['producer_1','producer_2'],G=['efficient','peaker'],A=['storage_1'],L=['line_1'],
           alpha=.8,risk_weight=.25,heat_content=1.036e6,
           dataset_kind='demo',node='synthetic_local_node',supply_basis='gross_before_field_use',
           as_of='2026-11-13',max_input_age_days=365,
           boundary='single_node_local_service_no_exports',units=dict(UNITS),provenance=[],
           assumptions=['Entire input is synthetic; date labels do not make this a forecast.',
                        'Two-stage uncertainty: full trajectory is revealed after day one.',
                        'Daily generator blocks omit minimum-up/down-time and network power flows.',
                        'Local-service system excludes net exports and allows controllable production.'])
    for name,domain in DOMAINS.items():
        d[name]={key(*v):0.0 for v in product(*(d[x] for x in domain))}
    d['probability']={'base':.5,'low':.25,'high':.25}
    for i,t in enumerate(d['T']):
        d['firm_price'][t]=[2.5e6,3.1e6,2.8e6][i]; d['firm_cap'][t]=.2
        for s in d['S']:
            scale={'base':1,'low':.8,'high':1.2}[s]; k=key(t,s)
            d['spot_price'][k]={'base':4e6,'low':2e6,'high':8e6}[s]
            d['spot_cap'][k]=.25
            for name,value in [('residential',.03),('commercial',.02),('industrial',.2)]: d[name][k]=value*scale
            d['residual_gas_load'][k]=[100,140,120][i]*scale; d['reserve'][k]=10
            d['takeaway'][k]=.35
            for p in d['P']:
                d['prod_cap'][key(t,p,s)]=.2 if p=='producer_1' else .15
                d['prod_cost'][key(t,p,s)]=1e6 if p=='producer_1' else 3.2e6
            for g in d['G']: d['available'][key(t,g,s)]=1
    d['prod_initial']={'producer_1':.15,'producer_2':.05}
    d['prod_ramp']=dict.fromkeys(d['P'],.1)
    d['field_fraction']={'producer_1':.05,'producer_2':.1}
    for g,cap,minimum,hr,initial in [('efficient',120,20,6.8,80),('peaker',100,10,10.5,0)]:
        for name,value in [('gen_cap',cap),('gen_min',minimum),('heat_rate',hr),('gen_vom',3),
                           ('startup_cost',5000),('no_load_cost',2),('gen_initial',initial),
                           ('on_initial',int(initial>0)),('ramp_up',cap),('ramp_down',cap),
                           ('startup_ramp',cap),('shutdown_ramp',cap)]: d[name][g]=value
    a='storage_1'
    for name,value in [('stock_min',0),('stock_max',.2),('stock_initial',.1),('stock_floor',.05),
                       ('eta_in',.98),('eta_out',.98),('retention',.999),('inject_cap',.08),('withdraw_cap',.08),
                       ('inject_cost',20000),('withdraw_cost',20000),('terminal_credit',1.5e6)]: d[name][a]=value
    for name,value in [('inj_intercept',.1),('inj_slope',-.25),('out_intercept',.01),('out_slope',.6)]:
        d[name][key(a,'line_1')]=value
    validate(d)
    return d


def production_template():
    d=demo();d['dataset_kind']='production';d['node']='REPLACE_WITH_VERIFIED_NODE'
    d['as_of']=None;d['max_input_age_days']=None
    for k in SCALARS: d[k]=None
    for k in DOMAINS: d[k]=dict.fromkeys(d[k],None)
    d['provenance']=[{'kind':kind,'source':None,'as_of':None,'node':d['node']} for kind in
                     ('asset_parameters','economics','scenario_probabilities','supply_basis')]
    d['assumptions']=['Every numeric value, date, example asset identifier and scenario definition must be replaced/verified.',
                      'Contract imports require scenario names from the existing nine-scenario contract.',
                      'This excludes net exports; do not interpret it as the full Permian market.']
    return d
