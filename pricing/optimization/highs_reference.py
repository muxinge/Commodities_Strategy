"""Independent LP/MIP checks using the installed, open-source HiGHS C API.

This checks the mathematical formulations. It does not parse or validate AMPL.
"""
import ctypes as C
import math
import os


class Model:
    def __init__(self):
        self.names, self.cost, self.lb, self.ub, self.integer, self.rows = [], [], [], [], [], []

    def var(self, name, cost=0, lb=0, ub=math.inf, integer=False):
        i = len(self.names)
        self.names.append(name)
        self.cost.append(cost)
        self.lb.append(lb)
        self.ub.append(ub)
        self.integer.append(integer)
        return i

    def row(self, name, coefficients, lb=-math.inf, ub=math.inf):
        self.rows.append((name, coefficients, lb, ub))

    def check_solution(self, values, reported):
        if len(values)!=len(self.names) or not all(math.isfinite(v) for v in values):
            raise RuntimeError('Incomplete or non-finite solution')
        residual=0.0
        for i,v in enumerate(values):
            residual=max(residual,self.lb[i]-v,v-self.ub[i])
            if self.integer[i]: residual=max(residual,abs(v-round(v)))
        for _,coefficients,lb,ub in self.rows:
            value=sum(values[i]*a for i,a in coefficients.items())
            residual=max(residual,lb-value,value-ub)
        if residual>1e-6: raise RuntimeError(f'Constraint violation {residual}')
        objective=sum(a*b for a,b in zip(self.cost,values))
        if abs(objective-reported)>1e-8*max(1,abs(objective)):
            raise RuntimeError('Objective reconstruction failed')
        return {'objective_min':objective,'max_violation':residual,
                'variables':dict(zip(self.names,values))}

    def solve(self):
        path = os.environ.get('HIGHS_LIBRARY', '/Applications/AMPL/libhighs-ampl.1.dylib')
        lib = C.CDLL(path)
        lib.Highs_getSizeofHighsInt.restype = C.c_int
        I = C.c_int64 if lib.Highs_getSizeofHighsInt() == 8 else C.c_int32
        D, P = C.c_double, C.c_void_p
        IP, DP = C.POINTER(I), C.POINTER(D)
        signatures = {
            'Highs_create': (P, []), 'Highs_destroy': (None, [P]),
            'Highs_setBoolOptionValue': (I, [P, C.c_char_p, I]),
            'Highs_setDoubleOptionValue': (I, [P, C.c_char_p, D]),
            'Highs_addCol': (I, [P, D, D, D, I, IP, DP]),
            'Highs_addRow': (I, [P, D, D, I, IP, DP]),
            'Highs_changeColIntegrality': (I, [P, I, I]),
            'Highs_run': (I, [P]), 'Highs_getModelStatus': (I, [P]),
            'Highs_getObjectiveValue': (D, [P]),
            'Highs_getSolution': (I, [P, DP, DP, DP, DP]),
        }
        for name, (ret, args) in signatures.items():
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = ret, args
        h = lib.Highs_create()
        if not h:
            raise RuntimeError('HiGHS could not create a model')
        def check(status):
            if status < 0:
                raise RuntimeError('HiGHS rejected a model operation')
        try:
            check(lib.Highs_setBoolOptionValue(h, b'output_flag', 0))
            check(lib.Highs_setDoubleOptionValue(h, b'time_limit', 30.0))
            check(lib.Highs_setDoubleOptionValue(h, b'mip_rel_gap', 1e-9))
            for i in range(len(self.names)):
                check(lib.Highs_addCol(h, self.cost[i], self.lb[i], self.ub[i], 0, None, None))
                if self.integer[i]:
                    check(lib.Highs_changeColIntegrality(h, i, 1))
            for _, coefficients, lb, ub in self.rows:
                indices, values = list(coefficients), list(coefficients.values())
                check(lib.Highs_addRow(h, lb, ub, len(indices),
                                      (I * len(indices))(*indices), (D * len(values))(*values)))
            check(lib.Highs_run(h))
            status = lib.Highs_getModelStatus(h)
            if status != 7:
                raise RuntimeError(f'HiGHS model status {status}; optimal solution required')
            n, m = len(self.names), len(self.rows)
            x, dual, activity, rowdual = (D*n)(), (D*n)(), (D*m)(), (D*m)()
            check(lib.Highs_getSolution(h, x, dual, activity, rowdual))
            values = list(x)
            reported = lib.Highs_getObjectiveValue(h)
            return {'engine': 'HiGHS C API reference (not AMPL)', 'status': 'optimal',
                    **self.check_solution(values,reported)}
        finally:
            lib.Highs_destroy(h)


def formulate(kind, d):
    m = Model()
    if kind == 'demand':
        for t in d['periods']:
            row = {}
            for s in d['sources']:
                k = f'{t}|{s}'
                v = m.var(f'Buy[{t},{s}]', d['days'][t]*d['cost'][k], ub=d['capacity'][k])
                row[v] = 1
            m.row(f'Demand[{t}]', row, d['demand'][t], d['demand'][t])
    elif kind == 'power':
        for t in d['periods']:
            row = {}
            for g in d['generators']:
                v = m.var(f'Generation[{t},{g}]', d['hours'][t]*d['heat_rate'][g],
                          ub=d['capacity'][g]*d['availability'][g])
                row[v] = 1
            m.row(f'Load[{t}]', row, d['load'][t], d['load'][t])
    elif kind == 'supply':
        previous = {}
        for t in d['periods']:
            row = {}
            for p in d['producers']:
                k = f'{t}|{p}'
                v = m.var(f'Production[{t},{p}]', d['days'][t]*(d['cost'][k]-d['price'][t]),
                          d['minimum'][k], d['capacity'][k])
                row[v] = 1
                if p in previous:
                    m.row(f'Ramp[{t},{p}]', {v:1, previous[p]:-1},
                          -d['ramp'][p], d['ramp'][p])
                previous[p] = v
            m.row(f'Takeaway[{t}]', row, ub=d['takeaway'][t])
    elif kind == 'storage':
        previous = None
        for t in d['periods']:
            days = d['days'][t]
            inj = m.var(f'Inject[{t}]', days*(d['price'][t]+d['injection_cost'][t]),
                        ub=d['injection_limit'][t])
            out = m.var(f'Withdraw[{t}]', days*(d['withdrawal_cost'][t]-d['price'][t]),
                        ub=d['withdrawal_limit'][t])
            stock = m.var(f'Inventory[{t}]', 0, d['inventory_min'][t], d['inventory_max'][t])
            mode = m.var(f'InjectMode[{t}]', 0, 0, 1, True)
            m.row(f'InjectionMode[{t}]', {inj:1,mode:-d['injection_limit'][t]}, ub=0)
            m.row(f'WithdrawalMode[{t}]', {out:1,mode:d['withdrawal_limit'][t]},
                  ub=d['withdrawal_limit'][t])
            row = {stock:1, inj:-days*d['efficiency'], out:days}
            rhs = d['initial_inventory'] if previous is None else 0
            if previous is not None:
                row[previous] = -1
            m.row(f'InventoryBalance[{t}]', row, rhs, rhs)
            previous = stock
        m.row('TerminalInventory', {previous:1}, d['terminal_inventory'], d['terminal_inventory'])
    else:
        raise ValueError(kind)
    return m
