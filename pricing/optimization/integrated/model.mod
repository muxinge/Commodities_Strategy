# Joint, single-node, daily gas procurement / production / power / storage.
# Gas rates Bcf/day; inventory Bcf; costs USD; heat content MMBtu/Bcf.
# A two-stage policy: firm purchases for the entire horizon are nominated
# before uncertainty; first-day production, storage actions and generator
# commitments are also common. Spot purchases and dispatch are recourse.
set T ordered;
set S ordered;
set P;
set G;
set A;
set L;
param probability {S} > 0;
param alpha >= 0, < 1;
param risk_weight >= 0;
param heat_content > 0;
param firm_price {T};
param firm_cap {T} >= 0;
param spot_price {T,S};
param spot_cap {T,S} >= 0;
param residential {T,S} >= 0;
param commercial {T,S} >= 0;
param industrial {T,S} >= 0;
# Residual load after non-gas generation and power imports, in MW.
param residual_gas_load {T,S} >= 0;
param reserve {T,S} >= 0;
param prod_cost {T,P,S};
param prod_min {T,P,S} >= 0;
param prod_cap {t in T,p in P,s in S} >= prod_min[t,p,s];
param prod_initial {P} >= 0;
param prod_ramp {P} >= 0;
param field_fraction {P} >= 0, < 1;
param takeaway {T,S} >= 0;
param gen_cap {G} > 0;
param gen_min {G} >= 0;
param heat_rate {G} > 0;
param gen_vom {G} >= 0;
param startup_cost {G} >= 0;
param no_load_cost {G} >= 0;
param gen_initial {G} >= 0;
param on_initial {G} binary;
param ramp_up {G} >= 0;
param ramp_down {G} >= 0;
param startup_ramp {G} >= 0;
param shutdown_ramp {G} >= 0;
param available {T,G,S} >= 0, <= 1;
param stock_min {A} >= 0;
param stock_max {a in A} >= stock_min[a];
param stock_initial {A} >= 0;
param stock_floor {A} >= 0;
param eta_in {A} > 0, <= 1;
param eta_out {A} > 0, <= 1;
param retention {A} > 0, <= 1;
param inject_cap {A} >= 0;
param withdraw_cap {A} >= 0;
param inject_cost {A} >= 0;
param withdraw_cost {A} >= 0;
param terminal_credit {A};
param inj_intercept {A,L};
param inj_slope {A,L};
param out_intercept {A,L};
param out_slope {A,L};
check: abs((sum {s in S} probability[s])-1) <= 1e-10;
check {g in G}: gen_min[g] <= gen_cap[g];
check {g in G}: gen_min[g]*on_initial[g] <= gen_initial[g] and gen_initial[g] <= gen_cap[g]*on_initial[g];
check {a in A}: stock_min[a] <= stock_initial[a] and stock_initial[a] <= stock_max[a];
check {a in A}: stock_min[a] <= stock_floor[a] and stock_floor[a] <= stock_max[a];

var Firm {t in T} >= 0, <= firm_cap[t];
var Spot {t in T,s in S} >= 0, <= spot_cap[t,s];
var Production {t in T,p in P,s in S} >= prod_min[t,p,s], <= prod_cap[t,p,s];
var Generation {T,G,S} >= 0;
var On {T,G,S} binary;
var Start {T,G,S} binary;
var Stop {T,G,S} binary;
var Inject {t in T,a in A,s in S} >= 0, <= inject_cap[a];
var Withdraw {t in T,a in A,s in S} >= 0, <= withdraw_cap[a];
var Stock {t in T,a in A,s in S} >= stock_min[a], <= stock_max[a];
var Mode {T,A,S} binary;
var FieldUse {t in T,s in S} = sum {p in P} field_fraction[p]*Production[t,p,s];
var PowerGas {t in T,s in S} = 24/heat_content * sum {g in G} heat_rate[g]*Generation[t,g,s];
var ScenarioCost {s in S} = sum {t in T} (
    firm_price[t]*Firm[t] + spot_price[t,s]*Spot[t,s]
    + sum {p in P} prod_cost[t,p,s]*Production[t,p,s]
    + sum {g in G} (24*gen_vom[g]*Generation[t,g,s]
        + startup_cost[g]*Start[t,g,s] + 24*no_load_cost[g]*On[t,g,s])
    + sum {a in A} (inject_cost[a]*Inject[t,a,s] + withdraw_cost[a]*Withdraw[t,a,s]))
    - sum {a in A} terminal_credit[a]*Stock[last(T),a,s];
var VaR;
var Excess {S} >= 0;
minimize Objective:
    sum {s in S} probability[s]*ScenarioCost[s]
    + risk_weight*(VaR + sum {s in S} probability[s]*Excess[s]/(1-alpha));
subject to TailLoss {s in S}: Excess[s] >= ScenarioCost[s]-VaR;
subject to GasBalance {t in T,s in S}:
    Firm[t]+Spot[t,s]+sum {p in P} Production[t,p,s]+sum {a in A} Withdraw[t,a,s]
    = residential[t,s]+commercial[t,s]+industrial[t,s]+FieldUse[t,s]+PowerGas[t,s]
      +sum {a in A} Inject[t,a,s];
subject to Takeaway {t in T,s in S}: sum {p in P} (1-field_fraction[p])*Production[t,p,s] <= takeaway[t,s];
subject to ProducerUp {t in T,p in P,s in S}:
    Production[t,p,s]-(if ord(t)=1 then prod_initial[p] else Production[prev(t),p,s]) <= prod_ramp[p];
subject to ProducerDown {t in T,p in P,s in S}:
    (if ord(t)=1 then prod_initial[p] else Production[prev(t),p,s])-Production[t,p,s] <= prod_ramp[p];
subject to ElectricBalance {t in T,s in S}: sum {g in G} Generation[t,g,s] = residual_gas_load[t,s];
subject to GeneratorUpper {t in T,g in G,s in S}: Generation[t,g,s] <= gen_cap[g]*available[t,g,s]*On[t,g,s];
subject to GeneratorLower {t in T,g in G,s in S}: Generation[t,g,s] >= gen_min[g]*On[t,g,s];
subject to CapacityReserve {t in T,s in S}:
    sum {g in G} (gen_cap[g]*available[t,g,s]*On[t,g,s]-Generation[t,g,s]) >= reserve[t,s];
subject to Transition {t in T,g in G,s in S}:
    On[t,g,s]-(if ord(t)=1 then on_initial[g] else On[prev(t),g,s]) = Start[t,g,s]-Stop[t,g,s];
subject to NoStartAndStop {t in T,g in G,s in S}: Start[t,g,s]+Stop[t,g,s] <= 1;
subject to GeneratorUp {t in T,g in G,s in S}:
    Generation[t,g,s]-(if ord(t)=1 then gen_initial[g] else Generation[prev(t),g,s])
    <= ramp_up[g]*(if ord(t)=1 then on_initial[g] else On[prev(t),g,s])+startup_ramp[g]*Start[t,g,s];
subject to GeneratorDown {t in T,g in G,s in S}:
    (if ord(t)=1 then gen_initial[g] else Generation[prev(t),g,s])-Generation[t,g,s]
    <= ramp_down[g]*On[t,g,s]+shutdown_ramp[g]*Stop[t,g,s];
subject to Inventory {t in T,a in A,s in S}:
    Stock[t,a,s] = retention[a]*(if ord(t)=1 then stock_initial[a] else Stock[prev(t),a,s])
      +eta_in[a]*Inject[t,a,s]-Withdraw[t,a,s]/eta_out[a];
subject to InjectionDirection {t in T,a in A,s in S}: Inject[t,a,s] <= inject_cap[a]*Mode[t,a,s];
subject to WithdrawalDirection {t in T,a in A,s in S}: Withdraw[t,a,s] <= withdraw_cap[a]*(1-Mode[t,a,s]);
subject to InjectionRatchet {t in T,a in A,s in S,l in L}:
    Inject[t,a,s] <= inj_intercept[a,l]+inj_slope[a,l]*(if ord(t)=1 then stock_initial[a] else Stock[prev(t),a,s]);
subject to WithdrawalRatchet {t in T,a in A,s in S,l in L}:
    Withdraw[t,a,s] <= out_intercept[a,l]+out_slope[a,l]*(if ord(t)=1 then stock_initial[a] else Stock[prev(t),a,s]);
subject to TerminalFloor {a in A,s in S}: Stock[last(T),a,s] >= stock_floor[a];
# These commitments cannot use knowledge of which scenario will occur.
subject to FirstProduction {p in P,s in S: ord(s)>1}:
    Production[first(T),p,s] = Production[first(T),p,first(S)];
subject to FirstInject {a in A,s in S: ord(s)>1}: Inject[first(T),a,s] = Inject[first(T),a,first(S)];
subject to FirstWithdraw {a in A,s in S: ord(s)>1}: Withdraw[first(T),a,s] = Withdraw[first(T),a,first(S)];
subject to FirstMode {a in A,s in S: ord(s)>1}: Mode[first(T),a,s] = Mode[first(T),a,first(S)];
subject to FirstCommitment {g in G,s in S: ord(s)>1}: On[first(T),g,s] = On[first(T),g,first(S)];
