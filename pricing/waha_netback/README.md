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
cover. Both scored against the settlement index.

| | netback (nowcast) | waha_price (1–6 mo forecast) |
|---|---:|---:|
| MAE | **$1.404** | $1.764 |
| RMSE | $1.754 | $2.165 |
| correlation | +0.634 | +0.361 |
| R² | **−0.659** | **−1.189** |
| sd(predicted) | 0.763 | 0.257 |
| flat line at own mean | 1.657 | 1.768 |

**Both are poor.** Each has a negative R² — each explains less than the
realised mean would — and the forecast model barely separates from a flat
line. The netback model ranks higher on MAE and correlation, but a ranking
between two models that both fail the same basic test is not a result.

Three things make even that ranking generous to the netback model.

**It is a nowcast.** It is handed the month's *realised* supply, demand,
storage and Gulf Coast price. `waha_price` forecasts one to six months ahead
from the STEO vintage each origin could actually see. The easier question
gets the better number.

**Its headline R² was a window effect.** Over the 39 months it can price on
its own (2022-02 → 2025-04) it scores MAE $0.748 and **R² +0.812**. That
window spans 2022's high prices through 2024's collapse, so anything
tracking the level scores well on it. On the ten shared months, which have
far less level variation, the same model scores **R² −0.659**. A headline
measured over a window chosen for data availability is a statement about the
window.

**The optimisation contributes nothing.** The dual equals
`gulf_coast_price − fitted_spread` in **10 of the 10** shared months (38 of
39 over the long window). Egress runs 12.95–18.78 Bcf/d against 25.25 Bcf/d
of capacity, so no route ever fills. What the model measures is
**Waha ≈ Gulf Coast price − $0.53**: a basis identity with one fitted
constant. Over the long window, the destination price *alone* — no spread,
no LP — correlates **+0.936**, marginally higher than the full model.

One note that runs against the grain: the settlement index is the correct
target, and moving `waha_price` onto it costs it about **14 cents** of MAE
with the model held fixed. Its original target, the mean of daily prints,
was not merely wrong but wrong in the flattering direction.

### What is worth keeping

How much gas has to leave the basin correlates **−0.54** with Waha's
discount to the Gulf Coast — correctly signed and far from nil. The
mechanism is real and measurable. The five-route step-function LP cannot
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

| route | Bcf/d | destination | netback basis |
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
3. **Henry Hub's monthly contracts have a 25-month hole**, 2025-05 through
   2027-05. Every destination here is quoted as a basis to Henry Hub, so
   those months cannot be priced from settles at all. EIA's keyless series
   was tested as a substitute and **rejected**: over the 40 overlapping
   months NYMEX settle minus EIA monthly spot is mean +$0.13, sd $0.67, max
   $1.58, because the NYMEX contract settles the month *before* delivery
   and is a forward while EIA's is the realised average. Closing it is one
   pull: `NG{K,M,N,Q,U,V,X,Z}25`, `NG{F..Z}26`, `NG{F..K}27 COMB Comdty`.
4. **Maintenance reaches 19% of takeaway** — 4.9 of 25.254 Bcf/d, from EPNG
   notices and Transwestern's planned-service-outage CSV. The 9.570 Bcf/d
   Gulf Coast swing route publishes nothing: Whistler and Matterhorn post
   no notices, GCX and PHP post empty pages. Maintenance therefore cannot
   be shown to explain the spring gap.
5. **Gulf Coast transport is a declared proxy.** Those are intrastate Texas
   lines whose rates are confidentially negotiated. El Paso's measured
   long-haul usage and fuel stands in as a lower bound. It is nearly
   inconsequential — the Gulf Coast netback only sets the dual below 12.969
   Bcf/d of egress, and no observed month is close — and a guard fires if
   that stops being true.
6. **The flare ceiling is a revealed lower bound**, the largest month ever
   reported to the RRC. Rule 32's legal limit is granted per permit and is
   not published.
7. **`observed_burn_scale` is one scalar fitted on 2025** against EIA-923
   and applied to every period; `pricing/balance_history.py` names it. R/C/I and
   field use always read the latest EIA vintage.
8. **`runs/supply.csv` publishes STEO *marketed* gas** under the contract's
   `Supply` name — 31.201 Bcf/d for 2026-12 where dry is 23.806 — so this
   component applies `DRY_FACTOR` itself. A strict-xfail guard in
   `pricing/tests/test_balance_history.py` turns red the day that is corrected.

## Running it

```bash
.venv/bin/python -m pytest pricing/waha_netback/tests/ -q
```

`validated: false`, and no pass/fail gate was pre-committed. `compare.py`
reports the metric set beside `waha_price`'s and the reader decides.
