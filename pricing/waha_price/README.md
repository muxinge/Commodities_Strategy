# Waha price — congestion frequency, a realised share, and a basis

Layer 2, and the end of the pricing model. It turns the balance's monthly
takeaway utilisation into a Monte Carlo fan of Waha prices per delivery
month, on the shared nine-scenario contract:

```
u  ──►  q(u, summer)  ──►  s  ──►  basis  ──►  WahaPrice = HH_forward + basis
```

It ships `WahaPrice` (outright, $/MMBtu) and `WahaBasis` (the same statement
less the Henry Hub forward), plus a per-path file the risk model consumes.
CVaR, position sizing and hedge ratios are deliberately absent: this
component's job is to hand the risk model a distribution, not a verdict.

**`validated: false`.** The coverage gate passes and the pass is not worth
anything, for a reason that was measured rather than suspected — and the gate
is in-sample. Out of sample the model **does not beat persistence**. Read
*Why `validated` is false* and *The gate is in-sample* before using any
number here.

## The three stages, and why there are three

Fitting the price on utilisation directly is the obvious model, and on this
panel it explains almost nothing: **R² 0.047**, or 0.172 with a summer
control. Going through the realised binding share gives **R² 0.780**. That
gap is the entire architecture.

| regressor | R² on 25 monthly means |
|---|---:|
| utilisation | **0.047** |
| utilisation + summer | 0.172 |
| binding share `s` | **0.780** |

The reason utilisation fails is visible without a regression. Seven
non-summer months sit in a ~1-point band at **81.3–82.2% utilisation**, and
their binding shares span **0.476 to 1.000** — essentially the whole
interval. Utilisation sets how *likely* a day is to bind; it does not set how
many days did. So the model estimates a frequency, draws a realised share
around it, and prices the share.

**Stage 1 — `q(u, summer)`** (`src/congestion.py`). A day-weighted logit of
the negative-day share on utilisation, with a season term. Half the days bind
at **79.3% utilisation**; the slope is ~0.41 log-odds per utilisation point,
pseudo-R² 0.28 on the logit scale and 0.52 on the share scale. `q` is capped
at `Q_MAX = 0.98` — uncapped it reaches 0.998 by 95% utilisation, which is a
claim of certainty the panel contradicts where it can be checked.

**Season is inside `q`, not bolted onto the price.** Summer (July–October)
averages **17.4% negative days** — 31 of 178 prints day-weighted, 20.0% as a
month-mean — against **46.6%** (150/322) for the rest of the year. Summer is
also confounded with utilisation: July–October 2026 ran 85–87% utilisation
and printed essentially no negative days at all. A `q` fitted without the
season term and applied to those months predicted **−$2.41 where +$1.97
realised**, and dragged whole-sample coverage to 16%. `QFit.q` therefore has
no default for `summer`: stating the season is one word, and getting it wrong
is the most expensive mistake available in this directory.

**Stage 2 — the month-level share draw** (`src/dispersion.py`). Congestion
persists: the binding-day indicator has lag-1 autocorrelation **+0.844**,
lag-5 **+0.672**, and binding runs average **10.1 days** and reach **90**.
Under independent draws at q = 0.37 the mean run would be 1.6 days. The
aggregate consequence is that the realised monthly share has sd **0.379**
against **0.108** if days were independent — **3.5× overdispersed** — so the
share is drawn from a Beta with that variance rather than aggregated from
days.

**The month, not the day, is the unit of variation**, and the alternative was
built and measured. Drawing days independently produced a p05–p95 of
**$1.30** against a realised monthly span of **$8.92**, could never reach the
−$5.90 that printed in 2026-04, and scored **4/25 = 16%** on a 90% band. A
`path_id` is therefore not continuous across months: path 7 in December and
path 7 in January are two unrelated draws, and the chart plots a jittered
scatter per month rather than lines, so nobody can read a month-to-month
correlation this model does not claim.

One mechanical caveat, found by re-checking a deferral whose premise was
false. `simulate` rescales the spread to the month's own print count,
`3.5·√(20/days)`, so a short month asks for more variance than any
distribution on [0, 1] can have — the ceiling is `√20 = 4.47`. The panel's
**2024-10 has 11 prints** and asks for **4.72**, so the Beta's concentration
is clamped and that month is drawn as a **Bernoulli** rather than the
rescaled Beta `dispersion` documents. It fires inside the shipped coverage
gate. The impact there is near-nil — that month's `q` is 0.0003 and both
distributions put essentially all their mass on a share of zero — but the
substitution was silent, so it now raises a `ConcentrationClamped` warning
naming the month and the print count.

**Stage 3 — the basis line** (`src/price.py`). Least squares of the monthly
basis on the share: `price = +1.984 − 4.935·s` on the outright, R² 0.780,
residual sd **$1.01**, worst residual **−$2.94** (2026-04, realised −$5.90).
The 25 residuals are **bootstrapped, not Gaussian** — a Gaussian understates
exactly the tail this model exists to describe.

## Henry Hub is never modelled

It is read from the forward curve, so no Henry Hub forecast error enters. The
modelled quantity is the basis, which also makes the trade signal
`WahaPrice_model − (HH_fwd + Basis_fwd)` reduce to a pure Waha view with
Henry Hub cancelling.

Measured on **346 months of EIA spot**, a year-on-year rule is the *worst* of
four naive rules: MAE **$1.516** against **$0.490** for a one-month lag. On a
basis range of roughly $6, a YoY Henry Hub model would inject about 25% of
the range as pure noise. There is no HH model here, no YoY and no persistence
rule, and a test pins a $1 move in the forward to a $1 move in the price.

## The shut-in floor, and the units trap that nearly removed it

Price history cannot bound a forecast into utilisation never observed.
Economics can. Permian gas is **associated** — it comes out with the oil
whether or not anyone wants it — so avoiding a marginal Mcf means shutting in
the oil carrying it, forgoing `oil_netback / GOR` of revenue. STEO publishes
both legs, so the GOR is observable: **4.49 Mcf/bbl** on a trailing twelve
months, rising from 3.84.

| oil netback | floor, $/MMBtu |
|---:|---:|
| $40/bbl | −8.60 |
| **$60/bbl** (the stated assumption) | **−12.89** |
| $80/bbl | −17.19 |

Two consequences, and the second is weaker than this component used to claim.

The worst **daily** print ever observed, **−$9.52**, sits *above* the floor —
which is why it happened with no production stopping. (The worst **monthly
mean** is **−$5.895**, 2026-04. The two are different numbers and `floor.py`
is the one module whose entire subject is that kind of trap.)

And the floor is an **unexercised guard** on the extrapolation rather than
the thing that rescues an impossible number. The claim here used to be that
a slope fitted on the observed range reaches **−$18.01** at 94.5%
utilisation, below the floor and therefore impossible. That figure does not
reproduce. Measured four ways on this panel, a price-on-utilisation line read
at 94.5% gives:

| fitted on | at 94.5% | at u = 1.00 |
|---|---:|---:|
| all 25 months | −$1.48 | −$2.08 |
| all 25, day-weighted | −$1.66 | −$2.34 |
| non-summer months | **−$8.64** | −$11.48 |
| non-summer, day-weighted | **−$8.88** | −$11.79 |

The non-summer readings are the steepest honest ones, and the range a winter
forecast actually rides. **None is below −$12.89**, and none reaches it even
at u = 1.00. So nothing in the extrapolation is impossible and nothing is
currently being clipped. −$18.01 is probably a third figure inherited from
the 108-row origin-horizon panel — 18 delivery months duplicated across 6
horizons — after two others were caught the same way.

The floor still does a job: a logit extrapolated to 94% needs *a* bound and
price history cannot supply one past its own support. It is just a bound
nothing has reached. A test checks that no path at any utilisation including
u = 1.00 prints below it, and a second drops the netback to $20 so the clip
has to fire somewhere — because at $60 the assertion is vacuous and a missing
clip would pass. Given the −$8.8952 basis bound below, the clip can only fire
for a Henry Hub forward below **−$4.00**, which is why `src/price.py` says
"at the current netback the clip never fires" and why nothing in the shipped
run is clipped.

**The trap:** `eia_permian_steo.csv`'s `crude_mbd` column holds **millions**
of barrels per day (values ~7.3), as its own `unit` string says and its name
does not. Reading it as thousands gives a GOR of 4487 and a floor of
**−$0.01** — which would silently remove the only bound on the
extrapolation, while looking like a number. `src/floor.py` validates the unit
strings rather than trusting the column name.

## The regime is a bucketing of this model's own output

`regime(price)` takes a price and has no `util` parameter, and the signature
is pinned by a test. The alternative is a second classifier with its own fit
and its own errors sitting beside a price model that already has errors, and
two models disagreeing about the same month is worse than one model being
wrong about it. It would also reintroduce the cliff `congestion` exists to
smooth: `q` saturates above ~82% while the price keeps falling, so two months
at the same utilisation genuinely belong in different regimes.

The cut points are midway between the measured non-summer regime means:

| regime | utilisation | mean Waha spot | days below zero | price cut point |
|---|---:|---:|---:|---:|
| loose | <75.8% | +$1.57 | 11% | at or above **+$1.10** |
| tight | 75.8–81.5% | +$0.65 | 43% | down to **−$1.25** |
| binding | >81.5% | −$3.15 | 92% | below −$1.25 |

A Waha *basis* sits several dollars below its outright, so bucketing a basis
with these cut points would label every basis row "binding" whatever the
price did. The basis rows therefore carry their month's **price** regime.

## Why `validated` is false

Not caution. The gate was measured and found not to discriminate.

The coverage gate scores **18 of 25** months inside the 90% band — 0.72
against a 0.70 threshold, a pass with half a month to spare. Then:

| fan scored | coverage |
|---|---:|
| the shipped model | 18/25 = 0.72 |
| an **independent-day** fan — the error this model was rebuilt to fix | **18/25** |
| the **seasonless `q`** — known wrong, predicted −$2.41 where +$1.97 realised | **21/25** |
| the first attempt's $1.30-wide fan | 8/25 = 0.32 — fails |

A statistic that ranks a rejected model *above* the shipped one cannot
validate the shipped one. **Coverage rewards vagueness**: the seasonless
curve is flat (half-binding at 105% utilisation), which puts every month at a
middling `q` where the U-shaped share draw opens the band at both ends, and a
model that says anything could happen is never caught out. What the gate does
establish is a floor against a catastrophically narrow fan — the $1.30 band
does fail it, at 8/25 — and that is the only thing it should ever be read as.

**And the headline 18/25 is a floating-point tie-break away from 20/25.** Two
of the seven misses do not miss by cents: 2025-01 sits **9e-12** above its
p95 and 2025-08 sits on its p05 to the last representable bit. Both are
structural rather than near — where `q` is essentially zero the fan *is* the
25-residual pool shifted, so a month whose own residual is an extreme order
statistic of that pool has to land on the edge of the band it is scored
against; 2025-01 carries the 24th of the 25 residuals and 2025-08 the 2nd.
Counting an at-the-edge atom as contained gives **20/25 = 0.80**. That slop
is two months wide, which is most of the 18-versus-21 ordering the gate was
being asked to rank two models with — so this makes `validated: false`
*better* evidenced, not worse. It is written into the gate's own `note` in
`summary.json`.

Sign accuracy is the other half, and it is not a demonstration either. The
model calls **15 of 23** month-on-month directions correctly against
persistence-of-direction's **12 of 23** (0.652 against 0.522). Three months
on 23 paired observations is about one standard error. Ahead, not shown. It
is nevertheless the only statistic in the component that prefers the seasoned
curve at all; the season term is justified by the fit in `congestion.py` and
by this, never by coverage.

Both numbers are **in sample**. The 25 months scored are the 25 the curve and
the basis line were fitted on, and each month's own residual is one of the 25
atoms the fan resamples — so each month is partly being asked to contain
itself. For the **five** months where `q` is essentially zero — below 1%:
2024-10, 2025-07, 2025-08, 2025-09, 2025-10 — that is literal: over 91% of
paths draw a numerically zero share, the fan collapses to the residual sample
shifted by the intercept, and containment reduces to whether that month's
residual is an extreme order statistic of the sample it belongs to. (Ten
months printed *no negative day at all*, which is a different count and the
one the `congestion` fit's clip discussion refers to; five is the number of
months the fitted `q` says essentially cannot bind.) A *fixed* holdout is not
worth building on 25 months — a 5-month one scores the band on five draws,
where binomial noise alone is ±20 points — but an expanding window is a
different object and it has now been run. **It is the lower number: 6/11 =
0.55.** The next section is that measurement, and it should be read before
either figure above is quoted.

Every fitted parameter is listed in `summary.json`, with the constants that
were *chosen* beside them so the budget cannot be met by relabelling:

| | count |
|---|---:|
| `q`: intercept, slope, summer term | 3 |
| overdispersion | 1 |
| basis: intercept, slope | 2 |
| the 25-atom residual pool, counted as one by convention | 1 |
| **total, on 25 observations** | **7** |

The chosen list only works if it is complete, and three entries were missing
— each of which moves the published number more than a fitted parameter does:

- **`congestion.SHARE_CLIP`** sets the slope. Thirteen of the 25 months sit
  exactly at a share of 0 or 1 where the logit is undefined, and the clip
  decides how hard they pull: measured, the utilisation slope is **29.4** at
  1e-2, the shipped **40.9** at 1e-3, **52.4** at 1e-4 and **75.4** at 1e-6,
  while the half-binding point stays at 79.3% throughout. A number that
  doubles the extrapolation to 94% and leaves no trace in any reported fit
  statistic is the clearest case in this list for why the list exists.
- **`congestion.SUMMER_MONTHS`** decides which months carry the most
  expensive term in the model. Dropping October takes the slope to **46.3**,
  the summer shift from −5.91 to **−7.13**, and half-binding from 79.3% to
  79.9%.
- **`backtest.COVERAGE_BAND`** is the interval the gate scores on, and it
  moves the gate more than the threshold beside it: **13/25** on a 50% band,
  18/25 on 80% and on the shipped 90%, **24/25 = 0.96** on 95%. The headline
  can be taken from a fail to a near-perfect pass by editing a constant.

## The gate is in-sample. Out of sample it loses to persistence

The 18/25 above is **calibration, not prediction**. `congestion.fit` and
`price.fit_basis` are estimated on all 25 panel months, and then every one of
those same 25 months is simulated and scored. Nothing was held back, so
nothing was predicted.

Twenty-five months of realised Waha spot support a real backtest, and
`backtest.out_of_sample` runs it: an **expanding window**, re-fitting both the
congestion curve and the basis line at each origin on the months strictly
before it, simulating the next month from that fit alone, and scoring the
print the model had not seen. $3.00 Henry Hub, 20,000 paths, seed 7, each
month drawn at its own print count. Eleven origins, **2025-12 to 2026-10**.

| | in sample | out of sample |
|---|---:|---:|
| coverage, 90% band | 18/25 = **0.72** — passes the 0.70 bar | 6/11 = **0.55** — **fails** it |
| MAE | not reported, by design | **$2.30** |
| persistence (last month's print repeated) | — | **$1.76** |
| expanding mean of the training months | — | $2.44 |
| direction against last month | 15/23 = 0.652 | 5/11 = **0.45** |

**The model loses to persistence.** On the one baseline that costs nothing —
repeat last month's average — this component adds nothing. It beats the
expanding mean, which is the weaker of the two free baselines and the one
nobody would use. The direction call is on the wrong side of a coin,
where in sample it was the only statistic in the component that preferred the
seasoned curve.

### The fit refuses 4 of the 20 candidate windows outright

Before any of that can be scored there has to be a curve, and on four
consecutive training sizes there is not. `congestion.fit` **raises**:

| training months | trained through | fitted utilisation slope | |
|---:|---|---:|---|
| 10 | 2025-07 | **−37.617** | refused |
| 11 | 2025-08 | **−45.852** | refused |
| 12 | 2025-09 | **−13.708** | refused |
| 13 | 2025-10 | **−20.532** | refused |

Congestion *falling* as the pipes fill is a sign error or a broken
denominator, so the module's own guard declines to serve it. That guard is
working. It is also a result about the data: **on everything through 2025-10
there is no usable congestion curve here at all**, and adding 2025-11 is what
makes one appear. The four refusals are the four windows that end inside the
2025 summer, which is the stretch the curve is least able to explain. It is
why the window starts at 14 and not at 12 — and asking for origins from 12 months returns the
*identical* measurement, because both extra origins are refused before a path
is drawn. (The sweep's floor of 6 is a choice, and the conservative one: 4
and 5 months refuse for the same reason, so 4-of-20 understates the refusals
rather than inflating them.)

### Where it does fit, it is not one model

| training months | slope | `summer_coef` | half-binding utilisation |
|---:|---:|---:|---:|
| 6 | +137.95 | **+5.44** | 77.2% |
| 9 | +29.17 | **+5.32** | 88.8% |
| 14 | +19.55 | +0.04 | 94.1% |
| 20 | **+92.12** | −3.52 | 78.4% |
| 25 (shipped) | +40.92 | −5.91 | 79.3% |

The utilisation slope swings **4.7×** across the windows the holdout forecasts
from, and 7.1× including the short ones that fit. The season term is worse
than unstable: it comes out **positive** on every window below 15 months —
summer making binding *more* likely, the reverse of the mechanism the term
exists for and the reverse of its shipped sign. Half-binding utilisation
moves from 94.1% (a curve saying the pipes essentially never bind) to 78.4%
(a curve saying they bind below where most of the panel sits).

So the eleven origins are eleven different curves, and the shipped slope of
40.9 is one draw from a spread this panel does not pin down. Every number in
`summary.json`'s `fitted_parameters` should be read with that range beside it.

### Where it misses

Five of the eleven, and they are two different failures rather than one:

| month | `q` at that origin | realised share | predicted | realised | p05 | p95 | error |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2025-12 | 0.09 | 0.714 | +1.66 | −1.10 | −0.96 | +2.99 | $2.76 |
| 2026-03 | 0.50 | 1.000 | +0.06 | −3.81 | −2.10 | +2.25 | $3.87 |
| 2026-04 | 0.86 | 1.000 | −2.00 | −5.90 | −3.35 | +1.23 | $3.90 |
| 2026-06 | 0.94 | 0.476 | **−2.81** | **+0.17** | −4.30 | **−0.37** | $2.98 |
| 2026-07 | 0.89 | **0.000** | **−2.49** | **+1.69** | −4.29 | +0.99 | **$4.18** |

**The largest miss, 2026-07, is this component's documented expensive error
reappearing out of sample.** 84.8% utilisation, a refitted `q` saying 0.89 of
days should bind, and **not one negative print in 22 days.** That is the same
high-utilisation summer month the seasonless curve got wrong by $4.38 in
sample; the season term is in the model now, but at that origin it is only
**−3.29** against the shipped **−5.91**, little more than half the suppression
the full panel ends up with.

**2026-06 is a different and sharper failure.** It is a non-summer month, its
`q` of 0.94 comes from the steepest window in the whole sweep (slope 92.12 at
n=20), and the frequency call was not absurd — **47.6% of its days did print
negative.** The month still averaged **+$0.17** while the model's entire 90%
band sat below zero, p95 **−$0.37**. So the miss there is in the basis level
at a given share, not in the congestion curve: half a month of binding days
did not cost what the fitted line says half a month of binding days costs.

2026-03, 2026-04 and 2025-12 miss the other way, too shallow, with
2026-03 and 2026-04 below a p05 that a bootstrap of 17 and 18 residuals
cannot reach past its own worst draw.

The two statistics also disagree, which is the in-sample warning about
over-wide fans showing up again: **2026-08 is scored inside the band on a
$3.78 error.** A band wide enough to contain a month it missed by nearly four
dollars is not evidence of a working forecast.

### What this measurement is not

**Eleven origins.** Binomial noise alone puts about ±15 points on the 0.55
and the two MAEs are eleven paired absolute errors apiece, so this is a thin
measurement pointed in one direction only: it says the in-sample gate is the
flattering number. It is not a verdict on the model, and it is not the basis
for a claim that the model is worse than persistence in general.

What it is *not* thin in is the Monte Carlo. Unlike the in-sample gate —
which is seed-sensitive at its margin, 18/25 at seeds 7, 2 and 3 and 19/25 at
1 and 11 — the holdout does not move: **6/11 at every one of seeds 7, 1, 2,
3, 11 and 42**, direction 5/11 at all six, and MAE between $2.297 and $2.306.
The 0.55 is what this construction measures, not what one draw of it
happened to give. All eleven origins are also a single horizon — one month
ahead, never pooled across horizons, which is the error that once inflated a
t-statistic to −2.06 elsewhere in this project.

**The magnitude comparison is not a clean test of the basis model.** Every
origin simulates against a flat $3.00 Henry Hub while persistence inherits
whatever Henry Hub actually did, so part of the $2.30 is Henry Hub's own
movement over 2025-12 to 2026-10 rather than this component's error. Netting
that out needs the monthly Henry Hub history `price.py` says this repo does
not have. It is not measured and is not netted out, and the $2.30 is reported
as it stands.

`validated` stays **false**, as it already was. Nothing here changes that
call — it is the strongest evidence for it the component has. Both blocks
ship in `summary.json`, side by side, because the comparison is the finding;
the CLI prints both shares for the same reason.

## Known limits

Each was measured. None is softened.

**1. The fan stops widening above 87% utilisation.** p05–p95 is **$3.8225**
at 87%, 88%, 90%, 94% and 100% alike. The mechanism: `q` is capped at 0.98,
and at q = 0.98 the Beta returns a share of exactly 1.0 on **61.86%** of
draws, so p05 becomes a pure order statistic over the 25 residual atoms and
both edges of the band sit inside one. Precisely: above **88.8%** utilisation
`q` returns exactly `Q_MAX`, so equality up there is input identity rather
than a finding — the genuine granularity freeze is **87.0–88.5%**, where `q`
still moves (0.959 → 0.977) and the band does not. The real fix is
propagating regression-coefficient uncertainty into the draw, which this
25-month panel does not support and which is out of scope.

The caveat on the band rows is therefore triggered on the **measured band
width** against the measured width of a fully bound month, never on
`q >= Q_MAX`. Triggering on the cap fired in the inverse of the regime the
caveat exists for, and the live run showed the cost: 2026-11, 2026-12,
2027-02, 2027-03 and 2027-04 all shipped a p05–p95 of exactly **$3.822488**
with no note (base `q` = 0.961, 0.962, 0.970, 0.976), and only 2027-05 — the
single month at the cap — carried it. Five of seven published months hid the
caveat. The note also quotes the width it measured instead of a hard-coded
"$3.82", because that width is a property of this residual pool (the gap
between its largest atom and its second-smallest) and would go stale the
moment the panel grows a month.

**2. The named scenarios collapse in the live regime.** Measured spread
between `warm`, `cold`, `high_production` and `low_production` at 20,000
paths, seed 7: **$0.5115** at 86.9% utilisation, **$0.1958** at 89.8%, and
**exactly $0.0000** at 94% — up there all five utilisation paths return the
identical `q`, so the five fans are one distribution and the five published
numbers are one number. The slip-versus-land distinction survives only
because the LAND case sits at 73–80%, below the cap. The rows affected say
so in `method` rather than leaving it to be rediscovered.

That zero is exact because every scenario's fan is drawn from the same
generator state — **common random numbers**, so two scenarios differ by
their utilisation and by nothing else. Before that, one generator was
advanced sequentially through base and then each named fan, and the capped
case printed a **$0.1442** spread that was 100% sampling noise: running all
five at the *identical* 0.94 utilisation produced the same $0.1442. The CSV
then said `cold` was 14 cents from `base` while `method` said the two were
indistinguishable, and a consumer trusting numbers over prose read a
weather view that did not exist.

**3. The tail bound is on the BASIS, and the outright one moves with Henry
Hub.** No path's basis can print worse than **−$8.8952** — `intercept +
slope` at a share of 1.00, plus the worst of the 25 residuals — because
twenty-five residual atoms cannot produce a twenty-sixth. That is the
forward-independent invariant, and it is what a tail metric should be
provisioned against.

The **outright** bound is that number plus whatever Henry Hub is quoted at.
So the famous **−$5.90** is only its value at the $3.00 reference the panel's
basis was taken against: the shipped run prints **−$6.429 in 2027-04**, where
the forward is **$2.466**. This component published "the tail cannot print
worse than −$5.90, to the cent" unconditionally, in the README and inside
`summary.json`, while its own `waha_price_paths.csv` falsified it by 53 cents.
`summary.json` now carries `tail_bound_basis_usd_mmbtu` and a
`tail_bound_usd_mmbtu` per delivery month. The shut-in clip holds none of
this up — it could only bite below a −$4.00 forward.

**4. The settlement reference is wrong and we know it.** The anchors here use
the arithmetic mean of daily spot prints; `BWAHM … AMRX Index` settles
against a monthly index (Inside FERC first-of-month). The realised-minus-
forward gap correlates **−0.905** with the share of days below zero — so the
apparent forward bias is this mismatch, not mispricing. Every forward
comparison in this directory inherits it, which is one of the three reasons
there is no magnitude MAE anywhere in the gate.

**5. No demonstrated edge over the forward.** Per-horizon t-statistics on
non-overlapping samples with a summer control: **+0.56, −0.33, −1.17, −1.99,
−1.36, −1.10**. None significant, and the sign is wrong at h = 1. A pooled
**−2.06** that looked significant came from treating 108 overlapping
origin-horizon pairs as independent when there were **18 delivery months** at
6 horizons. What ships is a fan that may be well shaped and still carry no
information the market lacks.

**6. Every forecast extrapolates.** The highest utilisation ever observed in
a non-summer month — the range the slope every winter month rides is
identified over — is **82.2%** (86.6% in a summer month that printed almost
no negative days). The live forecast runs **86.9% now** and **87–94% through
2027** if the next capacity lump slips, 75–80% if it lands. The only thing
bounding the extrapolation is the economic floor, not the price history.

**7. Henry Hub is never modelled** — see above. MAE $1.516 for YoY against
$0.490 for a one-month lag, on 346 months of EIA spot.

**8. There is no optimisation, and that is deliberate.** The LP whose dual we
want — `max flow s.t. flow ≤ capacity` — has a dual that is **0 when slack
and unbounded when binding**, because supply is inelastic and there is no
demand curve. The correct formulation is a *stochastic daily dispatch* whose
**expected** dual is smooth, and it needs daily available capacity that
**76.5% of the basin does not publish** — the Texas intrastates carrying most
Permian egress were built outside FERC jurisdiction and post nothing. `q`
plus the Beta draw is an empirical stand-in for that expectation. AMPL stays
in `net-storage`; a solver here would add nothing.

**9. The GOR floor moves.** The trailing-12 GOR window falls inside STEO's
**forecast** months, so −$12.89 is not a constant of nature: it shifts with
each EIA revision and with the oil netback assumption ($60/bbl, a stated
assumption, never measured). Rising GOR also raises the floor toward zero —
more gas per barrel spreads the oil revenue thinner, so curtailment arrives
sooner rather than ever-deeper negative prices.

**10. The coverage gate is in-sample, and out of sample the model loses to
persistence.** 18/25 = 0.72 is calibration; refitting at each origin gives
**6/11 = 0.55**, which fails the same bar, on an MAE of **$2.30** against
**$1.76** for last month's print repeated. The fit refuses 4 of the 20
candidate windows outright and its slope swings 4.7× across the rest. See
*The gate is in-sample* above, and the `out_of_sample` block in
`summary.json`, for both limits on reading that as a verdict.

## The one month nothing here explains

**2024-11 printed 44.4% negative days at 73.4% utilisation**, where the
fitted curve expects **8.4%** — five times its own expectation. No hypothesis
has been tested and nothing in this model accounts for it. It is *inside* the
coverage band, which is its own comment on the band. `coverage` emits one row
per month carrying the model's `q` beside the realised share precisely so
that this month stays visible rather than being averaged into a headline
share. A gate that hides its worst case is worse than one that fails.

(The plan quotes 0.5% for this month. That figure reproduces for neither
season on this panel — 8.4% off-summer, 0.024% summer — and 0.5% was the
summer-flagged value. November is not summer.)

## Layout

| file | what it does |
|---|---|
| `src/floor.py` | GOR from STEO crude + marketed gas; the shut-in floor in $/MMBtu; the `crude_mbd` units check |
| `src/congestion.py` | the 25-month panel, and `q(u, summer)` — the fitted congestion-frequency curve |
| `src/dispersion.py` | the overdispersed month-level share draw; serves a saturated `q` as the constant it is |
| `src/price.py` | basis given share, the Henry Hub leg, the residual bootstrap, the floor clip, `simulate` |
| `src/publish.py` | the nine scenarios, contract rows, the paths file, `monte_carlo.png`, `regime`, `summary.json` |
| `src/backtest.py` | the gate: in-sample coverage and sign accuracy, the expanding-window holdout, and what none of them can distinguish |

One command produces everything that ships:

```bash
.venv/bin/python src/publish.py --out runs/forecast \
    --source-vintage 2026-11-11 --today 2026-11-21
```

It writes `waha_price.csv` (the contract rows, validated on the way out),
`waha_price_paths.csv` (one row per path per month, in the column names
`pricing/pricing-output-fixture` uses), `monte_carlo.png` and
`summary.json`, and prints both coverage results — in-sample and
out-of-sample — beside `validated=False`.
`--paths` and `--seed` default to 20,000 and 7.

### Two things a consumer of `waha_price_paths.csv` has to know

**`node` is `"waha"`, not `"permian"`.** The quantity components in this
contract are basin aggregates and carry `node = "permian"`; this one is a
price at a specific hub, and labelling it "permian" would invite a join that
treats a hub settle as a basin-wide number. The consequence is blunt: a
consumer filtering `node == "permian"` — which is what
`pricing/pricing-output-fixture/fixture/pricing_output_paths.csv` carries —
gets **zero rows** and no error. `publish.NODE` is the single place it is set.

**Every row carries `issued_at`, `source_vintage` and `synthetic`.** It did
not, for two commits, which left the one artefact the risk model actually
loads with no vintage at all — beside a contract CSV and a `summary.json`
that both carry one, in a component whose docs argue at length that
`source_vintage` is the field that matters. Neither date defaults in
`paths_frame`, and a vintage after the issue date is refused, for the same
reason as everywhere else here: `contract.require_fresh` reads
`source_vintage` and nothing else, so a run date landing in it makes a
six-month-old input report as same-day fresh. `synthetic` is `False` — the
fixture's is `True`, and a consumer filtering the synthetic stand-in out must
not filter a model output out with it. The fixture's `method` column is
deliberately not reproduced: it would repeat one sentence on every one of
120,000 rows, and the method belongs in the contract CSV and `summary.json`.

Both forecast inputs come from outside this component and are resolved by
the run rather than typed in. **Utilisation** is rebuilt from STEO marketed
gas and the net_exports capacity survey — the same two series
`congestion.monthly_panel` divides for the panel's own denominator, so the
forecast's utilisation and the regression's cannot drift apart. **Henry
Hub** is the Bloomberg forward drop net storage already keeps, read in place
and never modelled. A missing input stops the run and names the path. The
four named scenarios are *stated* shifts on the numerator — ±0.80 Bcf/d of
production, ±0.35 Bcf/d of local demand, the magnitudes the shared pricing
fixture uses — and `summary.json` lists them as chosen rather than fitted.

The pieces are also a library, because the caller may have better paths:

```python
from congestion import fit, monthly_panel
from price import fit_basis
from publish import paths_frame, scenario_frame, to_contract, write_summary

panel = monthly_panel()
qfit, basisfit = fit(panel), fit_basis(panel, hh_reference=3.00)
frame = scenario_frame(util_by_scenario, hh_forward, qfit, basisfit,
                       rng=np.random.default_rng(7))
rows = to_contract(frame, today, source_vintage)       # nine scenarios, 21 periods
drawn = paths_frame(util_by_scenario["base"], hh_forward, qfit, basisfit,
                    rng=np.random.default_rng(7),      # same seed, same fan
                    issued_at=today, source_vintage=source_vintage)
write_summary("runs/summary.json", panel, qfit, basisfit, util_by_scenario,
              rng=np.random.default_rng(7), today=today,
              source_vintage=source_vintage)
```

```bash
.venv/bin/python -m pytest tests/ -q
```

`source_vintage` is the date the **inputs** were observed, never the run
date: `contract.require_fresh` reads that field and nothing else, so a run
date there makes a six-month-old input report as same-day fresh.
`to_contract`, `paths_frame` and `write_summary` all refuse a vintage later
than the run date, because the way this goes wrong is the two arguments
arriving in the wrong order — and none of the three defaults it.

`write_summary` runs the gate itself rather than accepting a coverage dict,
so a summary cannot publish a result measured on months the model was never
scored against.
