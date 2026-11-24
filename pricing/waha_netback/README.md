# waha_netback

Prices Waha as the **dual of a gas disposal problem**. Permian associated
gas arrives because somebody is drilling for oil; it is a by-product whose
production cost is sunk in the oil well, and it keeps arriving whether or
not anyone wants it. So the question is never how much to produce — it is
where to put what arrived, and what the last Mcf earns.

**This is not a merit order and the code says so everywhere.** A merit
order ranks generators by the marginal cost of making the next unit, and
the cheapest generator's cost is a floor under the price. Nothing here is
a cost of production. The routes are ranked by the **economic profit a
producer derives from disposal** — what the gas is worth at each
destination after the tariff to reach it, against what it costs to flare
it or to stop producing the oil. That is why this framing can produce a
negative price at all, and why the power component's genuine merit order
is a different object that shares no vocabulary with this one.

## The result, stated before the method

**The model does not work, and the reason is now precisely identified.**

### The head-to-head, on matched months and a matched target

Ten delivery months, 2024-07 to 2025-04 — the only months both models can
cover. Both scored against **the monthly mean of the month's daily prints**,
which is what both models estimate: `monthly_panel`'s `price` column is that
mean, the balance behind both is in Bcf/d, and the published figure is one
monthly number standing for the month's average daily rate. Neither model
forecasts a daily series and neither forecasts a first-of-month index.

| | netback (nowcast) | waha_price (1–6 mo forecast) |
|---|---:|---:|
| MAE | **$1.468** | $1.621 |
| RMSE | $1.790 | $1.993 |
| bias (ME) | +$1.325 | +$1.514 |
| max abs error | $2.562 | $3.971 |
| correlation | **+0.838** | +0.270 |
| R² | **−0.484** | **−1.208** |
| sd(predicted) | 0.763 | 0.257 |
| sd(realised) | 1.463 | 1.356 |
| direction accuracy | 0.778 | **0.159** |
| flat line at own mean | 1.693 | 1.642 |
| **persistence** | **1.165** | — |

**Last month's price repeated beats both of them.** Persistence scores
$1.165 against the nowcast's $1.468 and the forecast's $1.621. Both models
also have a negative R², meaning each explains less than the realised mean
would, and the forecast model does not separate from a flat line at its own
mean ($1.621 against $1.642). Its direction accuracy is **0.159** — it calls
the direction of the monthly change correctly one time in six, which is
worse than a coin and worse than inverting it.

So the ranking between them is real but small, and it sits underneath a
benchmark both lose to.

Three things make even that ranking generous to the netback model.

**It is a nowcast.** It is handed the month's *realised* supply, demand,
storage and Gulf Coast price. `waha_price` forecasts one to six months ahead
from the STEO vintage each origin could actually see. The easier question
gets the better number.

**Its long-window R² is a window effect.** Over the 39 months it can price
on its own (2022-02 → 2025-04) it scores MAE $1.091 and **R² +0.653**. That
window spans 2022's high prices through 2024's collapse, so anything
tracking the level scores well on it. On the ten shared months, which have
far less level variation, the same model scores **R² −0.484**.

**The optimisation contributes exactly nothing.** The dual equals
`gulf_coast_price − fitted_spread` in **39 of 39** months, to machine
precision — not approximately, identically. Egress runs 12.95–18.78 Bcf/d
and never exhausts a route.
What the model measures is **Waha ≈ Gulf Coast price − $0.53**: a basis
identity with one fitted constant. The destination price *alone* — no
spread, no LP — correlates **+0.883** over the long window against the full
model's +0.875.

#### On the choice of target

The settlement index is what the basis *contract* settles against, and an
earlier version of this README headlined it. That was the wrong target for
this question. The index validates a **tradeable signal**; the monthly mean
asks whether a model is accurate at the thing it estimates, and these models
estimate the mean. Scoring against the index cost the netback model twenty
points of correlation (+0.838 on the mean against +0.634 on the index).

`compare.head_to_head()` reports both models against every target so the
size of the choice is visible:

| target | netback MAE | waha_price MAE |
|---|---:|---:|
| monthly mean of daily prints (headline) | 1.468 | 1.621 |
| same, calendar-day weighted | 1.592 | 1.700 |
| settlement index | 1.404 | 1.764 |

Calendar-day weighting is the same average with weekends carrying Friday's
print, since gas flows at the weekend — 30.4 days against 20.3 business-day
prints. It moves the target by +$0.034 on average and up to **$0.59**
(January months, where a three-day holiday weekend carries one spiky print
at triple weight). Reported as a sensitivity rather than chosen silently,
because the headline target is the one both models are fitted on.

### Where the backtest chart's apparent skill comes from

`runs/forecast/netback.png` shows the model tracking $6–$8 through 2022 and
it looks like skill. It is not. **There is no temporal look-ahead in the
price inputs** — both legs of the Gulf Coast price, the Inside FERC HSC
basis and the NYMEX Henry Hub contract, take their last print 3 to 6 days
*before* the delivery month begins. The problem is different and worse.

Henry Hub was $6–$9 in 2022, so Houston Ship Channel was, so the model
prints it minus the fitted spread:

| month | HSC settle | spread | model | Waha forward | realised |
|---|---:|---:|---:|---:|---:|
| 2022-06 | 8.781 | 0.237 | 8.544 | 8.185 | 7.093 |
| 2022-08 | 8.388 | 0.237 | 8.151 | 7.748 | 7.678 |
| 2022-09 | 8.730 | 0.385 | 8.345 | 7.928 | 5.472 |

The model carries no view on the level at all. The level is an input it
copies. Houston Ship Channel *alone*, with no spread and no LP, correlates
**+0.883** with the Waha outcome against the full model's +0.875.

**And the market's own Waha forward beats it on every metric.** The Waha
basis contract publishes a forward for the same delivery month, settling at
the same moment as the input the model reads, available to anyone:

| | MAE | corr | R² |
|---|---:|---:|---:|
| **Waha forward (read off a screen)** | **0.805** | **+0.904** | **+0.787** |
| persistence (last month realised) | 0.830 | +0.894 | +0.784 |
| HSC − fitted spread | 1.091 | +0.877 | +0.653 | *(identical — the LP adds nothing)*
| netback model (the LP dual) | 1.091 | +0.877 | +0.653 |
| HSC alone | 1.393 | +0.883 | +0.462 |

So the model is not merely unskilful against naive benchmarks — it is
beaten by the quoted price of the very thing it is predicting, free and
available at the same time.

#### The one real look-ahead, and why it is inert

The balance inputs — supply, local demand and net storage for the month
being priced — **are** realised values at the latest vintage, which nobody
knows until after the month ends. That is genuine look-ahead and it is
declared here rather than buried.

It changes nothing, for an unflattering reason: the dual is the residual
rung's netback in every month but one, so moving how much gas has to leave
by a whole Bcf/d in either direction leaves the published price identical.
The only input that could have leaked is the only input that does not
affect the answer.

### What is worth keeping

How much gas has to leave the basin correlates **−0.32** with Waha's
discount to the Gulf Coast over the 39-month window — correctly signed and
far from nil, though weaker than the −0.54 measured against the settlement
index. On the ten shared months it is **+0.007**, i.e. nothing at all, on a
sample of ten.

An earlier version of this README also claimed the errors concentrate in the
tight months, where capacity would have had to bind. **That is withdrawn:**
on the headline target the five worst months average 15.82 Bcf/d of egress
against 16.13 overall. The structural finding does not rest on it — the
rung-only comparison and the zero-width fan each show it directly — but the
error pattern does not independently corroborate it. The five-route step-function LP cannot
use it, because the dual is piecewise constant and egress never leaves one
step.

The same fact shows up on the forward side as a **fan of exactly zero
width**: all nine published scenarios span 21.0–23.1 Bcf/d, all land inside
the residual route's 12.285 Bcf/d step, and all publish the identical
price. The errors are concentrated accordingly — the five worst months have
above-average egress, and 2025-04, the tightest month in the sample at
18.78 Bcf/d, printed −$0.86 where the model says +$2.87.

So the verdict is **wrong shape, not wrong idea**. A disposal framing that
could use the quantity signal needs either finer routes or a distribution
over capacity. Both are modelling decisions nobody has authorised, and
neither is in this component.

`compare.head_to_head()` produces the table above and will not let the two
models be scored on different months or different targets; an earlier
version of this README compared a 39-month index score against a 26-month
daily-mean score and disclosed only the horizon difference.

## The routes

Capacities below are the **2026-11 anchor**. They are not constants:
`net_exports.capacity.monthly()` is a step series — 21.134 Bcf/d total in
2022 rising to 25.254 by 2026 — and every documented addition is a Gulf
Coast leg (GCX 2019 and 2026, PHP 2021 and 2023, Whistler 2021 and 2023,
Matterhorn 2024), so the whole difference from the anchor is allocated
there. An earlier version pinned the anchor for every month and priced
2022 against four Bcf/d of pipe that had not been built.

| route | Bcf/d (2026-11) | destination | netback basis |
|---|---:|---|---|
| gulf_coast | 9.570 | HSC / Katy | observed price, **inferred** transport |
| desert_southwest | 3.399 | El Paso San Juan | observed price, **measured** FERC tariff |
| residual | 12.285 | none | **fitted** spread to the Gulf Coast |
| flare | 0.323 | none | observed cost range, averaged |
| shut_in | unbounded | none | oil netback at NRI, **at that day's oil price** |

Capacities are measured off the NAGF `Origin_Dest` survey over 23 complete
days and sum to 25.254 Bcf/d.

## Limits, in the order they matter

1. **The fan has zero width.** See above. Nine identical numbers.
2. **The residual route is 49% of takeaway and its netback is fitted.**
   Mexico settles against Waha itself so carries no independent
   information, and NAGF reports Other Intrastate's destination as
   `***Unspecified***`. It is a *spread* to the Gulf Coast price, not a
   level: an absolute level fitted over 2022–2026 and applied to a 2027
   forward would be a four-year-old dollar figure in a market whose Henry
   Hub halved.
3. **The capacity boundary that sets the price is uncertain by more than
   the distance being measured to it.** The nine-scenario band is zero
   because all nine quantities land inside one 12.285 Bcf/d step; the gap
   from the highest scenario to the next boundary is 0.75–2.17 Bcf/d. But
   `KNOWN_UNMODELLED` carries **4.7 Bcf/d** of documented additions with
   in-service dates inside the forecast window — Blackcomb 2.5 (2026-12),
   Hugh Brinson 1.5 (2026-12) and 0.7 (2027-03) — all excluded for low
   confidence. The uncertainty in *where the boundary is* is more than
   twice the distance to it, so whether a band is reachable cannot be
   settled from here.

   Relatedly, `capacity._check_survey` refuses the series once a
   documented addition comes due, and this component **does not pin it on
   the forward path**. It will go red from 2026-12 until the anchor is
   re-measured from a fresh NAGF drop. The backtest pins to 2026-11-21
   because it is a historical reconstruction. That asymmetry is
   deliberate: on the forward, the boundary sets the published price.

4. **Henry Hub's monthly contracts have a 25-month hole**, 2025-05 through
   2027-05. Every destination here is quoted as a basis to Henry Hub, so
   those months cannot be priced from settles at all. EIA's keyless series
   was tested as a substitute and **rejected**: over the 40 overlapping
   months NYMEX settle minus EIA monthly spot is mean +$0.13, sd $0.67, max
   $1.58, because the NYMEX contract settles the month *before* delivery
   and is a forward while EIA's is the realised average. Closing it is one
   pull: `NG{K,M,N,Q,U,V,X,Z}25`, `NG{F..Z}26`, `NG{F..K}27 COMB Comdty`.
5. **Maintenance reaches 19% of takeaway** — 4.9 of 25.254 Bcf/d, from EPNG
   notices and Transwestern's planned-service-outage CSV. The 9.570 Bcf/d
   Gulf Coast swing route publishes nothing: Whistler and Matterhorn post
   no notices, GCX and PHP post empty pages. Maintenance therefore cannot
   be shown to explain the spring gap.
6. **Gulf Coast transport is a declared proxy.** Those are intrastate Texas
   lines whose rates are confidentially negotiated. El Paso's measured
   long-haul usage and fuel stands in as a lower bound. It is nearly
   inconsequential — the Gulf Coast netback only sets the dual below 12.969
   Bcf/d of egress, and no observed month is close — and a guard fires if
   that stops being true.
7. **The flare ceiling is a revealed lower bound**, the largest month ever
   reported to the RRC. Rule 32's legal limit is granted per permit and is
   not published.
8. **`observed_burn_scale` is one scalar fitted on 2025** against EIA-923
   and applied to every period; `pricing/balance_history.py` names it. R/C/I and
   field use always read the latest EIA vintage.
9. **`runs/supply.csv` publishes STEO *marketed* gas** under the contract's
   `Supply` name — 31.201 Bcf/d for 2026-12 where dry is 23.806 — so this
   component applies `DRY_FACTOR` itself. A strict-xfail guard in
   `pricing/tests/test_balance_history.py` turns red the day that is corrected.

## Running it

```bash
.venv/bin/python -m pytest pricing/waha_netback/tests/ -q
```

`validated: false`, and no pass/fail gate was pre-committed. `compare.py`
reports the metric set beside `waha_price`'s and the reader decides.
