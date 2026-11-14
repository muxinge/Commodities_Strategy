"""Independent sparse-matrix formulation of integrated/model.mod."""
import math
from highs_reference import Model
from joint_data import validate, key


def name(v,*indices):
    return v+'['+','.join(indices)+']' if indices else v


def formulate(d):
    validate(d)
    m=Model(); x={}
    def var(v,*indices,cost=0,lb=0,ub=math.inf,binary=False):
        label=name(v,*indices)
        x[label]=m.var(label,cost,lb,1 if binary else ub,binary)
        return x[label]
    def ix(v,*indices): return x[name(v,*indices)]
    def row(label,terms,lb=-math.inf,ub=math.inf):
        # Sum repeated entries rather than dropping coefficients on shared decisions.
        a={}
        for i,value in terms: a[i]=a.get(i,0)+value
        m.row(label,a,lb,ub)
    def eq(label,terms,rhs=0): row(label,terms,rhs,rhs)
    for t in d['T']: var('Firm',t,ub=d['firm_cap'][t])
    for s in d['S']:
        for n,t in enumerate(d['T']):
            ts=key(t,s)
            var('Spot',t,s,ub=d['spot_cap'][ts])
            var('FieldUse',t,s);var('PowerGas',t,s)
            for p in d['P']:
                k=key(t,p,s)
                var('Production',t,p,s,lb=d['prod_min'][k],ub=d['prod_cap'][k])
            for g in d['G']:
                var('Generation',t,g,s)
                for v in ('On','Start','Stop'): var(v,t,g,s,binary=True)
            for a in d['A']:
                var('Inject',t,a,s,ub=d['inject_cap'][a]);var('Withdraw',t,a,s,ub=d['withdraw_cap'][a])
                var('Stock',t,a,s,lb=d['stock_min'][a],ub=d['stock_max'][a]);var('Mode',t,a,s,binary=True)
        var('ScenarioCost',s,lb=-math.inf,cost=d['probability'][s])
    var('VaR',lb=-math.inf,cost=d['risk_weight'])
    for s in d['S']:
        var('Excess',s,cost=d['risk_weight']*d['probability'][s]/(1-d['alpha']))
    for s in d['S']:
        costs=[]
        for n,t in enumerate(d['T']):
            before=d['T'][n-1] if n else None;ts=key(t,s)
            costs.extend([(ix('Firm',t),d['firm_price'][t]),(ix('Spot',t,s),d['spot_price'][ts])])
            field=[(ix('FieldUse',t,s),1)]
            power=[(ix('PowerGas',t,s),1)]
            balance=[(ix('Firm',t),1),(ix('Spot',t,s),1),(ix('FieldUse',t,s),-1),(ix('PowerGas',t,s),-1)]
            takeaway=[];electric=[];reserve=[]
            for p in d['P']:
                prod=ix('Production',t,p,s)
                field.append((prod,-d['field_fraction'][p]));balance.append((prod,1))
                takeaway.append((prod,1-d['field_fraction'][p]))
                costs.append((prod,d['prod_cost'][key(t,p,s)]))
                change=[(prod,1)]
                if before: change.append((ix('Production',before,p,s),-1))
                initial=0 if before else d['prod_initial'][p]
                row(name('ProducerRamp',t,p,s),change,initial-d['prod_ramp'][p],initial+d['prod_ramp'][p])
            for g in d['G']:
                gen,on,start,stop=(ix(v,t,g,s) for v in ('Generation','On','Start','Stop'))
                cap=d['gen_cap'][g]*d['available'][key(t,g,s)]
                row(name('GenUpper',t,g,s),[(gen,1),(on,-cap)],ub=0)
                row(name('GenLower',t,g,s),[(gen,1),(on,-d['gen_min'][g])],lb=0)
                electric.append((gen,1));reserve.extend([(on,cap),(gen,-1)])
                power.append((gen,-24*d['heat_rate'][g]/d['heat_content']))
                costs.extend([(gen,24*d['gen_vom'][g]),(on,24*d['no_load_cost'][g]),(start,d['startup_cost'][g])])
                transition=[(on,1),(start,-1),(stop,1)]
                up=[(gen,1),(start,-d['startup_ramp'][g])]
                down=[(gen,-1),(on,-d['ramp_down'][g]),(stop,-d['shutdown_ramp'][g])]
                if before:
                    transition.append((ix('On',before,g,s),-1))
                    up.extend([(ix('Generation',before,g,s),-1),(ix('On',before,g,s),-d['ramp_up'][g])])
                    down.append((ix('Generation',before,g,s),1))
                eq(name('Transition',t,g,s),transition,0 if before else d['on_initial'][g])
                row(name('NoStartStop',t,g,s),[(start,1),(stop,1)],ub=1)
                row(name('GenUp',t,g,s),up,ub=0 if before else d['gen_initial'][g]+d['ramp_up'][g]*d['on_initial'][g])
                row(name('GenDown',t,g,s),down,ub=0 if before else -d['gen_initial'][g])
            for a in d['A']:
                inj,out,stock,mode=(ix(v,t,a,s) for v in ('Inject','Withdraw','Stock','Mode'))
                balance.extend([(out,1),(inj,-1)])
                costs.extend([(inj,d['inject_cost'][a]),(out,d['withdraw_cost'][a])])
                inv=[(stock,1),(inj,-d['eta_in'][a]),(out,1/d['eta_out'][a])]
                if before: inv.append((ix('Stock',before,a,s),-d['retention'][a]))
                eq(name('Inventory',t,a,s),inv,0 if before else d['retention'][a]*d['stock_initial'][a])
                row(name('InjectMode',t,a,s),[(inj,1),(mode,-d['inject_cap'][a])],ub=0)
                row(name('WithdrawMode',t,a,s),[(out,1),(mode,d['withdraw_cap'][a])],ub=d['withdraw_cap'][a])
                for l in d['L']:
                    for flow,intercept,slope in [(inj,'inj_intercept','inj_slope'),(out,'out_intercept','out_slope')]:
                        k=key(a,l);terms=[(flow,1)];rhs=d[intercept][k]
                        if before: terms.append((ix('Stock',before,a,s),-d[slope][k]))
                        else: rhs+=d[slope][k]*d['stock_initial'][a]
                        row(name(intercept,t,a,s,l),terms,ub=rhs)
                if n==len(d['T'])-1:
                    row(name('Terminal',a,s),[(stock,1)],lb=d['stock_floor'][a])
                    costs.append((stock,-d['terminal_credit'][a]))
            eq(name('FieldDefinition',t,s),field);eq(name('PowerDefinition',t,s),power)
            eq(name('GasBalance',t,s),balance,sum(d[v][ts] for v in ('residential','commercial','industrial')))
            row(name('Takeaway',t,s),takeaway,ub=d['takeaway'][ts])
            eq(name('ElectricBalance',t,s),electric,d['residual_gas_load'][ts])
            row(name('Reserve',t,s),reserve,lb=d['reserve'][ts])
        eq(name('CostDefinition',s),[(ix('ScenarioCost',s),1)]+[(i,-v) for i,v in costs])
        row(name('TailLoss',s),[(ix('Excess',s),1),(ix('ScenarioCost',s),-1),(ix('VaR'),1)],lb=0)
    t=d['T'][0];base=d['S'][0]
    for s in d['S'][1:]:
        for v,entities in [('Production',d['P']),('Inject',d['A']),('Withdraw',d['A']),('Mode',d['A']),('On',d['G'])]:
            for entity in entities: eq(name('Nonanticipativity'+v,entity,s),[(ix(v,t,entity,s),1),(ix(v,t,entity,base),-1)])
    return m


def weighted_cvar(costs,probabilities,alpha):
    # Discrete tail expectation includes fractional mass at the VaR boundary.
    remaining=1-alpha;total=0.0
    for s in sorted(costs,key=costs.get,reverse=True):
        weight=min(remaining,probabilities[s]);total+=weight*costs[s];remaining-=weight
        if remaining<=1e-14: break
    return total/(1-alpha)


def summarize(d,result):
    x=result['variables'];costs={s:x[name('ScenarioCost',s)] for s in d['S']}
    expected=sum(d['probability'][s]*costs[s] for s in d['S'])
    cvar=weighted_cvar(costs,d['probability'],d['alpha'])
    if not math.isclose(result['objective_min'],expected+d['risk_weight']*cvar,rel_tol=1e-7,abs_tol=1e-5):
        raise RuntimeError('Reported risk objective fails independent CVaR reconstruction')
    rows=[]
    for s in d['S']:
        for t in d['T']:
            k=key(t,s)
            production=sum(x[name('Production',t,p,s)] for p in d['P'])
            inj=sum(x[name('Inject',t,a,s)] for a in d['A'])
            out=sum(x[name('Withdraw',t,a,s)] for a in d['A'])
            row=dict(period=t,scenario=s,production=production,field_use=x[name('FieldUse',t,s)],
                     power_burn=x[name('PowerGas',t,s)],net_storage=inj-out,
                     firm_purchase=x[name('Firm',t)],spot_purchase=x[name('Spot',t,s)],
                     residential=d['residential'][k],commercial=d['commercial'][k],industrial=d['industrial'][k])
            row['gas_balance_residual']=production+row['firm_purchase']+row['spot_purchase']-sum(row[v] for v in (
                'residential','commercial','industrial','field_use','power_burn','net_storage'))
            rows.append(row)
    return dict(expected_cost_usd=expected,cvar_cost_usd=cvar,
                worst_case_cost_usd=max(costs.values()),scenario_costs_usd=costs,
                firm_nominations_bcfd={t:x[name('Firm',t)] for t in d['T']},allocation=rows)
