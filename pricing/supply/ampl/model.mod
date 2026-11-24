# Bcf/day, days/period, USD/Bcf. Objective is NEGATIVE contribution margin.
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
