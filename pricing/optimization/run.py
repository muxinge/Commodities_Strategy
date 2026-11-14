"""Run one explicit scenario at a time. Default engine is AMPL, never a silent fallback."""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

from prepare import ROOT, COMPONENTS, CASES, save
from highs_reference import formulate


def validate(d, component, case, dataset):
    if (d.get('component'),d.get('case'),d.get('dataset'),d.get('kind')) != (
            component,case,dataset,COMPONENTS[component][1]):
        raise ValueError('Input metadata does not match requested component, scenario and dataset')
    if not d.get('periods') or len(d['periods'])!=len(set(d['periods'])):
        raise ValueError('Periods must be nonempty and unique')
    for key in ('periods','sources','generators','producers'):
        identifiers=d.get(key,[])
        if len(identifiers)!=len(set(identifiers)) or any(
                not isinstance(x,str) or any(c in x for c in '|\t\r\n') for x in identifiers):
            raise ValueError(f'Invalid or duplicate identifiers in {key}')
    if dataset=='production' and not d.get('provenance'):
        raise ValueError('Production inputs need documented source provenance')
    def walk(value,path='input'):
        if value is None:
            raise ValueError(f'Missing business input: {path}; templates cannot be solved')
        if isinstance(value,dict):
            for k,v in value.items(): walk(v,path+'.'+k)
        elif isinstance(value,list):
            for i,v in enumerate(value): walk(v,f'{path}[{i}]')
        elif isinstance(value,(int,float)) and not math.isfinite(value):
            raise ValueError(f'Non-finite input: {path}')
    walk(d)
    positive=('days','hours','heat_rate')
    nonnegative=('demand','capacity','minimum','ramp','takeaway','injection_cost','withdrawal_cost',
                 'injection_limit','withdrawal_limit','inventory_min','inventory_max','initial_inventory',
                 'terminal_inventory','load','availability')
    for key in positive+nonnegative:
        if key not in d: continue
        values=d[key].values() if isinstance(d[key],dict) else [d[key]]
        for x in values:
            if not isinstance(x,(int,float)) or x<0 or (key in positive and x==0):
                raise ValueError(f'Invalid quantity in {key}')
    if any(x>1 for x in d.get('availability',{}).values()):
        raise ValueError('Availability exceeds 1')
    if 'efficiency' in d and not 0<d['efficiency']<=1:
        raise ValueError('Injection efficiency must be in (0,1]')
    for k,lo in d.get('minimum',{}).items():
        if lo>d['capacity'][k]: raise ValueError('Production minimum exceeds capacity')
    for t,lo in d.get('inventory_min',{}).items():
        if lo>d['inventory_max'][t]: raise ValueError('Inventory minimum exceeds maximum')


def run_one(component,case,dataset,engine):
    folder=ROOT/'pricing'/COMPONENTS[component][0]/'ampl'
    input_path=folder/'inputs'/f'{dataset}_{case}.json'
    if not input_path.exists():
        raise ValueError(f'No {dataset} {case} inputs for {component}. '
                         'Use the .template.json to supply verified inputs; do not rename an unfilled template.')
    d=json.loads(input_path.read_text())
    validate(d,component,case,dataset)
    # Constructing the reference formulation also checks index completeness.
    model=formulate(d['kind'],d)
    if engine=='reference':
        result=model.solve()
    else:
        save(folder,d)
        binary=os.environ.get('AMPL_BINARY') or shutil.which('ampl') or '/Applications/AMPL/ampl'
        env=dict(os.environ)
        env['PATH']=str(Path(binary).parent)+os.pathsep+env.get('PATH','')
        p=subprocess.run([binary],input=f'include run_{dataset}_{case}.run;\nquit;\n',
                         cwd=folder,env=env,text=True,capture_output=True,timeout=60)
        output=p.stdout+'\n'+p.stderr
        markers=[line for line in output.splitlines() if line.startswith('AMPL_RESULT,')]
        if p.returncode!=0 or not markers:
            if 'Short term lease expired' in output:
                raise RuntimeError('AMPL license lease could not renew; no AMPL solve completed. '
                                   'Use --engine reference only for independent formulation checks.')
            # Never reproduce license contents or identifiers in diagnostic files.
            errors=[line[:250] for line in output.splitlines()
                    if any(s in line.lower() for s in ('syntax error','failed:','cannot find','no such file','infeasible'))]
            raise RuntimeError('AMPL did not confirm an optimal result. '+ '; '.join(errors))
        _,status,objective=markers[-1].split(',')
        if status!='solved': raise RuntimeError(f'AMPL did not solve: {status}')
        decisions={}
        for line in output.splitlines():
            if line.startswith('AMPL_VAR\t'):
                _,name,value=line.split('\t')
                if name in decisions: raise RuntimeError('Duplicate AMPL decision output')
                decisions[name]=float(value)
        if set(decisions)!=set(model.names): raise RuntimeError('AMPL decision output is incomplete')
        result={'engine':'AMPL + HiGHS','status':status,
                **model.check_solution([decisions[name] for name in model.names],float(objective))}
    result.update(component=component,case=case,dataset=dataset,
                  objective_unit='MMBtu' if d['kind']=='power' else 'USD',
                  objective_meaning='fuel input' if d['kind']=='power' else
                  'procurement cost' if d['kind']=='demand' else 'negative operating contribution margin',
                  assumptions=d['assumptions'],provenance=d['provenance'])
    output_folder=folder/'results'/engine
    output_folder.mkdir(parents=True,exist_ok=True)
    (output_folder/f'{dataset}_{case}.json').write_text(json.dumps(result,indent=2)+'\n')
    print(f"{component:28} {case:4} {dataset:10} {result['status']:8} "
          f"{result['objective_min']:.6f} {result['objective_unit']}")
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--component',choices=['all',*COMPONENTS],default='all')
    p.add_argument('--case',choices=['all',*CASES],default='all')
    p.add_argument('--dataset',choices=['demo','archived','production'],default='production')
    p.add_argument('--engine',choices=['ampl','reference'],default='ampl')
    args=p.parse_args()
    components=COMPONENTS if args.component=='all' else [args.component]
    cases=CASES if args.case=='all' else [args.case]
    if args.engine=='reference': print('Independent HiGHS formulation checks. These are NOT AMPL runs.')
    try:
        for component in components:
            for case in cases:
                run_one(component,case,args.dataset,args.engine)
    except (ValueError,KeyError,RuntimeError,OSError,subprocess.TimeoutExpired) as e:
        print(f'BLOCKED: {e}',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    sys.exit(main())
