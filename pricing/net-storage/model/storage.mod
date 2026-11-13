# Permian storage scheduling LP/MILP.
#
# Volumes are Bcf, prices $/MMBtu, converted with mmbtu_per_bcf. The ratchets
# arrive as a family of linear upper bounds (the concave envelope of the
# estimated piecewise curve), which keeps the rate limits inventory-dependent
# while the problem stays linear.

set MONTHS ordered;
set LINES;

param days{MONTHS} > 0;
param ask{MONTHS};                  # Waha price paid to inject
param bid{MONTHS};                  # Waha price received to withdraw
param discount{MONTHS} > 0;
param mmbtu_per_bcf > 0;
param cost_inject >= 0;             # $/MMBtu
param cost_withdraw >= 0;
param eta_inject > 0, <= 1;
param eta_withdraw > 0, <= 1;
param inv_min >= 0;
param inv_max > 0;
param inv_start >= 0;
param inv_target >= 0;          # a floor on the ending level, not a target
param salvage >= 0;             # $/MMBtu credited to gas left at the end
param inject_intercept{LINES};
param inject_slope{LINES};
param withdraw_intercept{LINES};
param withdraw_slope{LINES};
param big_m > 0;

var inject{MONTHS} >= 0;
var withdraw{MONTHS} >= 0;
var inventory{MONTHS} >= 0;
var injecting{MONTHS} binary;

# Opening inventory of a month: the previous close, or the starting level.
var opening{m in MONTHS} = if ord(m) = 1 then inv_start else inventory[prev(m)];

# Gas left in the ground at the end is worth something. Without that credit
# the optimizer empties the field; with a hard terminal equality instead, the
# total S_net over the window is pinned to inv_target - inv_start and the
# scenarios collapse to pure timing. The salvage credit leaves the ending
# level -- and so the total -- endogenous.
maximize value:
    sum {m in MONTHS} discount[m] * mmbtu_per_bcf *
        ((bid[m] - cost_withdraw) * withdraw[m]
         - (ask[m] + cost_inject) * inject[m])
    + salvage * mmbtu_per_bcf * inventory[last(MONTHS)];

subject to balance {m in MONTHS}:
    inventory[m] = opening[m] + eta_inject * inject[m] - withdraw[m] / eta_withdraw;

subject to not_below_minimum {m in MONTHS}: inventory[m] >= inv_min;
subject to not_above_capacity {m in MONTHS}: inventory[m] <= inv_max;

subject to inject_ratchet {m in MONTHS, l in LINES}:
    inject[m] <= days[m] * (inject_intercept[l] + inject_slope[l] * opening[m]);

subject to withdraw_ratchet {m in MONTHS, l in LINES}:
    withdraw[m] <= days[m] * (withdraw_intercept[l] + withdraw_slope[l] * opening[m]);

# One direction per month. Without this, a negative Waha print makes
# simultaneous injection and withdrawal look profitable.
subject to inject_mode {m in MONTHS}: inject[m] <= big_m * injecting[m];
subject to withdraw_mode {m in MONTHS}: withdraw[m] <= big_m * (1 - injecting[m]);

subject to terminal_floor: inventory[last(MONTHS)] >= inv_target;
