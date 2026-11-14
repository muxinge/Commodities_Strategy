# MW, hours and MMBtu/MWh. Minimize fuel, not an assumed dollar cost.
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
