# The Permian gas disposal problem.
#
# Associated gas arrives because somebody is drilling for oil. It is not
# produced because anyone wanted it and it does not stop arriving because
# nobody does, so the question is never "how much to produce" -- it is
# "where to put what has arrived, and what does the last Mcf earn".
#
# So the objective maximises the producer's economic profit from DISPOSAL,
# and the balance constraint is an EQUALITY. The equality is load-bearing:
# with an inequality the model could leave gas undisposed of, which is
# physically nothing, and a model that can make gas vanish never prices a
# shortage. Every Mcf goes somewhere, even if somewhere is a flare stack or
# a well that stops producing.
#
# `balance`'s dual is the Waha price. That is the entire output. It reads as
# the netback of the marginal route: what one more Mcf needing to leave does
# to total profit.

set ROUTES;

param netback{ROUTES};          # $/MMBtu earned by disposing via this route
param capacity{ROUTES} >= 0;    # Bcf/d available on this route
param must_leave >= 0;          # Bcf/d of gas that has to go somewhere

var q{ROUTES} >= 0;             # Bcf/d sent down each route

maximize value:
    sum{r in ROUTES} netback[r] * q[r];

subject to balance:
    sum{r in ROUTES} q[r] = must_leave;

subject to limit{r in ROUTES}:
    q[r] <= capacity[r];
