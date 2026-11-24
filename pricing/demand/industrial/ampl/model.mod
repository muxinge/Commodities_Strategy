# Bcf/day quantities, days/period, USD/Bcf delivered costs.
set PERIODS ordered;
set SOURCES;
param days {PERIODS} > 0;
param demand {PERIODS} >= 0;
param cost {PERIODS,SOURCES};
param capacity {PERIODS,SOURCES} >= 0;
var Buy {t in PERIODS,s in SOURCES} >= 0, <= capacity[t,s];
minimize Objective: sum {t in PERIODS,s in SOURCES} days[t]*cost[t,s]*Buy[t,s];
subject to MeetDemand {t in PERIODS}: sum {s in SOURCES} Buy[t,s] = demand[t];
