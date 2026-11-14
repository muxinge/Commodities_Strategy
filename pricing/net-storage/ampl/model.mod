# Inventory Bcf; flows Bcf/day; prices and variable costs USD/Bcf.
# This is a new simple template, not a replacement for the lead's unseen model.
set PERIODS ordered;
param days {PERIODS} > 0;
param price {PERIODS};
param injection_cost {PERIODS} >= 0;
param withdrawal_cost {PERIODS} >= 0;
param injection_limit {PERIODS} >= 0;
param withdrawal_limit {PERIODS} >= 0;
param inventory_min {PERIODS} >= 0;
param inventory_max {t in PERIODS} >= inventory_min[t];
param initial_inventory >= 0;
param terminal_inventory >= 0;
param efficiency > 0, <= 1;
var Inject {t in PERIODS} >= 0, <= injection_limit[t];
var Withdraw {t in PERIODS} >= 0, <= withdrawal_limit[t];
var Inventory {t in PERIODS} >= inventory_min[t], <= inventory_max[t];
var InjectMode {PERIODS} binary;
minimize Objective: sum {t in PERIODS} days[t]*(
    (price[t]+injection_cost[t])*Inject[t]+(withdrawal_cost[t]-price[t])*Withdraw[t]);
subject to Balance {t in PERIODS}: Inventory[t] =
    (if ord(t)=1 then initial_inventory else Inventory[prev(t)])
    + days[t]*(efficiency*Inject[t]-Withdraw[t]);
subject to InjectionMode {t in PERIODS}: Inject[t] <= injection_limit[t]*InjectMode[t];
subject to WithdrawalMode {t in PERIODS}: Withdraw[t] <= withdrawal_limit[t]*(1-InjectMode[t]);
subject to Terminal: Inventory[last(PERIODS)] = terminal_inventory;
