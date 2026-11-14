"""Load only the non-overlapping daily demand slice of the existing forecast contract.

Supply forecasts are NOT operating capacities. PowerBurn is not added to the
endogenous dispatch burn, and forecast FieldUse is only a comparison series.
"""
import copy
import csv
from datetime import date
import hashlib
import math
from pathlib import Path

from joint_data import key

CORE={'component','period','period_type','scenario','value','node','issued_at','source_vintage','method'}
ALLOWED={'base','p05','p25','p75','p95','warm','cold','high_production','low_production'}
COMPONENTS={'Residential':'residential','Commercial':'commercial','Industrial':'industrial'}


def import_demand(d,paths):
    if not set(d['S'])<=ALLOWED:
        raise ValueError('Contract scenarios must use the existing nine scenario names; weights must be explicitly supplied')
    out=copy.deepcopy(d);seen=set();field={};ignored=0;consumed=0
    as_of=date.fromisoformat(d['as_of']);sources=[]
    values={v:{} for v in COMPONENTS.values()}
    for path in map(Path,paths):
        raw=path.read_bytes();vintages=[];issues=[]
        with path.open(encoding='utf-8-sig',newline='') as f:
            reader=csv.DictReader(f)
            if not CORE<=set(reader.fieldnames or []): raise ValueError('Missing demand contract columns')
            for r in reader:
                if r['period_type']!='day' or r['period'] not in d['T'] or r['scenario'] not in d['S'] or r['component'] not in (*COMPONENTS,'FieldUse'):
                    ignored+=1;continue
                ident=(r['component'],r['period'],r['scenario'])
                if ident in seen: raise ValueError(f'Duplicate contract row {ident}')
                seen.add(ident)
                if r['node']!=d['node']: raise ValueError('Demand contract node differs from asset node')
                if r.get('unit','Bcf/d') not in ('Bcf/d','Bcf/day'): raise ValueError('Demand contract units must be Bcf/day')
                value=float(r['value'])
                if not math.isfinite(value) or value<0: raise ValueError('Non-finite or negative demand')
                issued=date.fromisoformat(r['issued_at'][:10]);vintage=date.fromisoformat(r['source_vintage'][:10])
                if issued>as_of or vintage>as_of or (as_of-vintage).days>d['max_input_age_days']:
                    raise ValueError('Future-dated or stale demand contract')
                if not r['method'].strip(): raise ValueError('Demand contract method is missing')
                vintages.append(vintage);issues.append(issued)
                k=key(r['period'],r['scenario'])
                if r['component']=='FieldUse': field[k]=value
                else: values[COMPONENTS[r['component']]][k]=value;consumed+=1
        if vintages:
            sources.append({'kind':'demand_contract','source':str(path),'sha256':hashlib.sha256(raw).hexdigest(),
                            'as_of':min(vintages).isoformat(),'latest_issue':max(issues).isoformat(),'node':d['node']})
    expected={key(t,s) for t in d['T'] for s in d['S']}
    for component,rows in values.items():
        if set(rows)!=expected: raise ValueError(f'Incomplete daily contract for {component}')
        out[component]=rows
    out['provenance'].extend(sources)
    return out,{'daily_rows_consumed':consumed,'rows_not_consumed':ignored,'sources':sources,
                'field_use_reference_bcfd':field,
                'note':'FieldUse is a diagnostic, not extra demand. Power burn is determined by dispatch. Supply forecasts are not capacities.'}
