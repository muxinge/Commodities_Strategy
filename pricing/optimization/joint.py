"""Joint gas/power/storage optimization. Production inputs never default to a demo."""
import argparse
import copy
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
from datetime import datetime,timezone

from joint_data import demo,validate,production_template,SETS,SCALARS,DOMAINS
from joint_reference import formulate,summarize,name
from joint_contract import import_demand

HERE=Path(__file__).resolve().parent/'integrated'


def export_ampl(d,folder):
    validate(d);folder.mkdir(parents=True,exist_ok=True)
    lines=['# Generated '+d['dataset_kind']+' data. Gas Bcf/day, stock Bcf, economic objective USD.']
    for s in SETS: lines.append('set '+s+' := '+' '.join(json.dumps(x) for x in d[s])+';')
    for k in SCALARS: lines.append(f'param {k} := {d[k]:.17g};')
    for k,domain in DOMAINS.items():
        lines.append('param '+k+' :=')
        for index,value in d[k].items():
            parts=index.split('|')
            label=json.dumps(parts[0]) if len(domain)==1 else '['+','.join(map(json.dumps,parts))+']'
            lines.append(f'{label} {value:.17g}')
        lines.append(';')
    (folder/'input.dat').write_text('\n'.join(lines)+'\n')
    loops={'Firm':('t in T','t'), 'Spot':('t in T,s in S','t,s'),
           'Production':('t in T,p in P,s in S','t,p,s'),
           **{v:('t in T,g in G,s in S','t,g,s') for v in ('Generation','On','Start','Stop')},
           **{v:('t in T,a in A,s in S','t,a,s') for v in ('Inject','Withdraw','Stock','Mode')},
           **{v:('t in T,s in S','t,s') for v in ('FieldUse','PowerGas')},
           'ScenarioCost':('s in S','s'),'Excess':('s in S','s')}
    run=['reset;','model ../../model.mod;','data input.dat;',
         'option solver highs;',"option highs_options 'mip:gap=1e-9 lim:time=30';",'solve;',
         'if solve_result_num >= 100 then { printf "FAILED: %s\\n", solve_result; exit 1; }',
         'printf "JOINT_RESULT,%s,%.17g\\n", solve_result, Objective;',
         'printf "JOINT_VAR\\tVaR\\t%.17g\\n", VaR;']
    for var,(loop,args) in loops.items():
        fmt=','.join('%s' for _ in args.split(','))
        run.append('for {'+loop+'} printf "JOINT_VAR\\t'+var+'['+fmt+']\\t%.17g\\n", '+args+', '+var+'['+args+'];')
    (folder/'solve.run').write_text('\n'.join(run)+'\n')


def solve(d,engine='ampl',label='run'):
    if engine not in ('ampl','reference'): raise ValueError('Engine must be ampl or reference')
    validate(d);model=formulate(d)
    if engine=='reference': result=model.solve()
    else:
        # Export each run to its own directory, so no concurrent caller rewrites another's input.
        import tempfile
        parent=HERE/'generated';parent.mkdir(parents=True,exist_ok=True)
        folder=Path(tempfile.mkdtemp(prefix=label+'-',dir=parent))
        export_ampl(d,folder)
        binary=os.environ.get('AMPL_BINARY') or shutil.which('ampl') or '/Applications/AMPL/ampl'
        env=dict(os.environ);env['PATH']=str(Path(binary).parent)+os.pathsep+env.get('PATH','')
        p=subprocess.run([binary],input='include solve.run;\nquit;\n',cwd=folder,
                         env=env,capture_output=True,text=True,timeout=45)
        output=p.stdout+'\n'+p.stderr
        if 'Short term lease expired' in output:
            raise RuntimeError('AMPL license lease could not renew; no AMPL solution produced')
        marker=[line for line in output.splitlines() if line.startswith('JOINT_RESULT,')]
        if p.returncode or not marker:
            errors=[line[:200] for line in output.splitlines() if any(
                v in line.lower() for v in ('syntax error','failed:','infeasible','invalid option','cannot find','error at'))]
            raise RuntimeError('AMPL did not return an optimal joint solution. '+'; '.join(errors))
        _,status,objective=marker[-1].split(',')
        if status!='solved': raise RuntimeError(f'Unaccepted AMPL solve status: {status}')
        values={}
        for line in output.splitlines():
            if line.startswith('JOINT_VAR\t'):
                _,label,value=line.split('\t')
                if label in values: raise RuntimeError('Duplicate AMPL decision output')
                values[label]=float(value)
        if set(values)!=set(model.names): raise RuntimeError('Incomplete AMPL decisions')
        result={'engine':'AMPL + HiGHS','status':'optimal',
                **model.check_solution([values[k] for k in model.names],float(objective))}
    result.update(summarize(d,result))
    result.update(dataset_kind=d['dataset_kind'],node=d['node'],units=d['units'],
                  probability=d['probability'],risk_weight=d['risk_weight'],alpha=d['alpha'],
                  variables_count=len(model.names),constraints_count=len(model.rows),
                  input_sha256=hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest(),
                  assumptions=d['assumptions'],provenance=d['provenance'])
    return result


def benchmark(d,engine):
    # A perfect-information lower bound, never a deployable policy.
    expected=0
    for s in d['S']:
        one=copy.deepcopy(d);one['S']=[s];one['probability']={s:1};one['risk_weight']=0
        for k,domain in DOMAINS.items():
            if k=='probability': continue
            if 'S' in domain:
                pos=domain.index('S')
                one[k]={key:v for key,v in d[k].items() if key.split('|')[pos]==s}
        expected+=d['probability'][s]*solve(one,engine,'perfect-information')['expected_cost_usd']
    return expected


def main():
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--demo',action='store_true');group.add_argument('--input',type=Path)
    group.add_argument('--write-template',type=Path)
    p.add_argument('--engine',choices=('ampl','reference'),default='ampl')
    p.add_argument('--benchmark',action='store_true')
    p.add_argument('--validate-only',action='store_true')
    p.add_argument('--demand-contract',type=Path,nargs='+',help='Existing daily forecast contract CSVs; requires --input')
    p.add_argument('--output',type=Path,default=HERE/'results/run.json')
    args=p.parse_args()
    try:
        if args.write_template:
            args.write_template.parent.mkdir(parents=True,exist_ok=True)
            args.write_template.write_text(json.dumps(production_template(),indent=2)+'\n')
            print('Wrote unfilled template; it cannot be solved:',args.write_template)
            return 0
        d=demo() if args.demo else json.loads(args.input.read_text())
        if not isinstance(d,dict): raise ValueError('Joint input must be a JSON object')
        imported=None
        if args.demand_contract:
            if args.demo: raise ValueError('Contract imports require explicitly verified production asset/economic inputs')
            if not isinstance(d.get('as_of'),str): raise ValueError('Set as_of before importing contract rows')
            d,imported=import_demand(d,args.demand_contract)
        if args.input and d.get('dataset_kind')!='production':
            raise ValueError('External input must explicitly identify production data; --demo is separate')
        validate(d)
        if args.validate_only:
            print('Validated joint input schema, indexing, units, horizon, provenance and physical bounds.')
            return 0
        result=solve(d,args.engine)
        result['completed_at_utc']=datetime.now(timezone.utc).isoformat()
        if imported:
            result['contract_import']=imported
            for row in result['allocation']:
                k=row['period']+'|'+row['scenario']
                if k in imported['field_use_reference_bcfd']:
                    row['field_use_forecast_reference']=imported['field_use_reference_bcfd'][k]
                    row['field_use_difference']=row['field_use']-row['field_use_forecast_reference']
        if args.benchmark:
            lower=benchmark(d,args.engine)
            if result['expected_cost_usd']<lower-1e-5: raise RuntimeError('Policy cost beats perfect-information bound')
            result.update(perfect_information_expected_cost_usd=lower,
                          information_and_risk_premium_usd=result['expected_cost_usd']-lower)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        # Atomic replace prevents a failed solve from leaving a partial report.
        import tempfile
        with tempfile.NamedTemporaryFile('w',dir=args.output.parent,delete=False) as f:
            json.dump(result,f,indent=2);f.write('\n');temp=Path(f.name)
        temp.replace(args.output)
        csv_path=args.output.with_suffix('.csv')
        with csv_path.open('w',newline='') as f:
            columns=list(dict.fromkeys(k for row in result['allocation'] for k in row))
            w=csv.DictWriter(f,fieldnames=columns);w.writeheader();w.writerows(result['allocation'])
        print(json.dumps({k:result[k] for k in ('engine','dataset_kind','expected_cost_usd','cvar_cost_usd',
                                               'objective_min','max_violation','variables_count','constraints_count')},indent=2))
        print('Saved',args.output)
        return 0
    except (ValueError,RuntimeError,OSError,KeyError,subprocess.TimeoutExpired) as e:
        print('BLOCKED:',e,file=sys.stderr)
        return 1


if __name__=='__main__': sys.exit(main())
