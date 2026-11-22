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

**`validated: false`, and the component has no demonstrated forecasting
skill.** Out of sample the predictions correlate with the outcomes at
**+0.06**, R² is **−0.41**, and the RMSE **$3.24** is above the realised
series' own standard deviation of $2.76. The coverage gate passes and the
pass is not worth anything, for a reason that was measured rather than
suspected — and the gate is in-sample. Read *The gate is in-sample* before
using any number here, and *What this component is still good for* before
discarding it.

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
different object and it has now been run, point-in-time and out to six
months. **It is the lower number on coverage: 0.69 against 0.72 — and it also
shows the predictions carry no information about the outcomes, at a
correlation of +0.06 and an R² of −0.41.** The next section is that
measurement, and it should be read before either figure above is quoted.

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

## The gate is in-sample. Out of sample there is no forecasting skill

The 18/25 above is **calibration, not prediction**. `congestion.fit` and
`price.fit_basis` are estimated on all 25 panel months, and then every one of
those same 25 months is simulated and scored. Nothing was held back, so
nothing was predicted.

`backtest.out_of_sample` is the prediction. At each origin both fits are
re-estimated on the months realised **through** that origin, and each of the
next six months is simulated from that fit alone and scored against a print
the model had not seen. $3.00 Henry Hub, 8,000 paths, seed 7, common random
numbers, each month drawn at its own print count.

**The result is that the predictions carry no information about the
outcomes.** Pooled over 51 origin-horizon pairs:

| | |
|---|---:|
| corr(predicted, realised) | **+0.06** |
| R² | **−0.41** |
| RMSE | **$3.24** |
| sd of the realised prints | $2.76 |
| sd of the predictions | **$1.25** |

A correlation of +0.06 is indistinguishable from zero, and it is *negative*
at four of the six horizons. An R² below zero is worse than a flat line at
the realised mean. An RMSE above the standard deviation of the series being
forecast is negative explanatory power by construction, and this one is above
it at **every one of the six horizons**.

**This section previously led with a different sentence — "pooled, the model
beats all three naive benchmarks: $2.34 against $3.23, $2.78 and $2.51".**
That is arithmetically true, it is still true below, and it was materially
misleading as a headline, because MAE is the one error measure a
near-constant forecast wins on a series like this. *What it measures* below
is that number in full; *The MAE win is a flat line* is what it actually is.

### The correction: the previous version's input was look-ahead

The first version of this backtest fitted the coefficients point-in-time and
then predicted month *k*+1 using `monthly_panel()`'s utilisation for month
*k*+1 — which is built from the **nov26 STEO release**, i.e. near-final data
that did not exist at the origin. Forecasting December from September needs
**September's forecast of December supply**, from the release actually
published by then. It also measured **horizon 1 only**, and the traded
instrument is a calendar spread, so the horizons that matter are 2–6.

Both are fixed. Each origin now reads `sfetch.current_release(origin_date)` —
`nov25` at the 2025-11 origin through `sep26` at the 2026-09 one — and
rebuilds utilisation from that release's marketed-gas forecast with
`monthly_panel`'s own arithmetic.

It is not a cosmetic difference. Across the 51 pairs the point-in-time input
differs from the final vintage by **0.0313 on average and 0.0862 at worst**,
and the worst case is not a third-decimal rounding: 2026-09 seen from the
`mar26` release is 78.0% against the final 86.6%, which moves the fitted `q`
from **0.025 to 0.919** — from a month that essentially cannot bind to one
that essentially must.

**The figures this README published from the old construction — 6/11 = 0.55
coverage, MAE $2.30 against $1.76 — are withdrawn.** They were measured on an
input the model could not have had.

### What it measures

51 origin-horizon pairs, 11 origins, **11 distinct delivery months**
(2025-12 to 2026-10), and no fit refusals — every window the horizons
forecast from is 14 months or longer.

The table is transposed from how it used to be printed, and the correlation
row sits **directly beneath the MAE row** so the two cannot be read apart.
That adjacency is the fix: the MAE row alone stood as the result for three
commits.

| | h=1 | h=2 | h=3 | h=4 | h=5 | h=6 | **pooled** |
|---|---:|---:|---:|---:|---:|---:|---:|
| pairs | 11 | 10 | 9 | 8 | 7 | 6 | **51** |
| **model MAE** | $2.08 | $2.26 | $2.84 | $2.99 | $2.40 | $1.23 | **$2.34** |
| **corr(predicted, realised)** | +0.35 | +0.10 | **−0.11** | **−0.26** | **−0.18** | **−0.04** | **+0.06** |
| R² | −0.11 | −0.31 | −0.67 | −0.73 | −0.52 | −0.29 | **−0.41** |
| RMSE | $2.77 | $3.15 | $3.60 | $3.86 | $3.55 | $2.13 | **$3.24** |
| sd(predicted) | $1.68 | $1.12 | $1.19 | $1.39 | $1.11 | **$0.22** | **$1.25** |
| sd(realised) | $2.76 | $2.90 | $2.95 | $3.14 | $3.11 | $2.05 | $2.76 |
| bias, predicted − realised | +$1.08 | +$1.35 | +$1.80 | +$1.61 | +$1.48 | +$0.97 | **+$1.38** |
| RMSE skill vs expanding mean | +4% | **−2%** | **−9%** | **−13%** | **−12%** | **−5%** | **−6%** |
| persistence MAE | **$1.76** | $2.62 | $3.54 | $4.40 | $4.46 | $3.52 | $3.23 |
| seasonal naive MAE | $2.87 | $2.84 | $3.01 | **$2.89** | $2.75 | $2.05 | $2.78 |
| expanding mean MAE | $2.44 | $2.56 | **$2.78** | **$2.83** | $2.51 | $1.68 | $2.51 |
| coverage, 90% band | 0.73 | 0.70 | 0.56 | 0.62 | 0.71 | 0.83 | **0.69** |
| direction | 0.45 | 0.60 | 0.56 | 0.62 | 0.71 | 0.83 | 0.61 |

(Horizon 2's seasonal naive is $2.8350 — a half-cent tie that prints as
$2.84 from the unrounded mean and $2.83 through Python's `round()`. The
four-decimal figure is what `summary.json` carries and what the tests pin.)

Four benchmarks, all free: **persistence** (the last print the origin could
see, repeated), the **seasonal naive** (the same calendar month a year
earlier), the **expanding mean** of the training months, and the model. All
four are scored on exactly the same pairs.

Read the two bold rows together. **The correlation is negative at four of the
six horizons, including both horizons where the MAE margin is widest** — h=5
and h=6, where the model is $2.06 and $2.29 ahead of persistence on exactly
the two sets of 7 and 6 pairs whose predictions move *against* their
outcomes. Every horizon's R² is negative, and every horizon's RMSE is above
its own sd(realised), so the pooled figures are not one bad horizon dragging
five good ones down.

On MAE the model comes in under all three naive benchmarks pooled — $2.34
against $3.23, $2.78 and $2.51 — and per horizon it loses to persistence at
h=1 ($2.08 against $1.76), to the expanding mean at h=3 and h=4, and to the
seasonal naive at h=4. **On RMSE it loses to the expanding mean at five of
the six horizons and pooled**, $3.24 against $3.05. The same rows, the same
baseline, opposite verdicts — because MAE forgives the large errors RMSE does
not, and this model's errors are concentrated in the three deep months it
priced $4–5 above what printed.

### The MAE win is a flat line, and that is measurable

Replace the model with a **single constant** equal to its own mean prediction
of **+$0.93** — no inputs, no fit, no correlation with anything — and score
that constant on the same 51 pairs:

| forecast | pooled MAE |
|---|---:|
| **a flat line at +$0.93** | **$2.26** |
| the model | $2.34 |
| expanding mean of the training months | $2.51 |
| same calendar month a year earlier | $2.78 |
| last print the origin could see, repeated | $3.23 |

**The constant wins.** It beats the model and all three benchmarks, and
`summary.json` carries it as `pooled.flat_line_mae` rather than leaving it in
prose.

That is the whole of the apparent edge. The model's predictions have an sd of
**$1.25** against the realised $2.76, and **$0.22** at six months out, where
the six forecasts span +$1.43 to +$1.94 — it is emitting a level, not a
forecast. Waha's monthly basis mean-reverts (lag-1 autocorrelation **+0.69**
over the panel, **−0.10** at lag 5, **−0.02** at lag 6), so persistence
decays from $1.76 at one month to $4.46 at five while a flat line does not
decay at all. **Beating persistence and a seasonal naive at 5–6 months on a
mean-reverting seasonal series is a property of those benchmarks.** It is the
part of the old write-up that was called "the apparent edge … where a
calendar spread trades", and it is an artefact.

### Debiasing does not rescue it either

The model is biased **+$1.38**: it prices these months at **+$0.93** where
they averaged **−$0.45**, at every horizon, which is also the direction all
16 coverage misses point in. So subtract it.

| debias | n | MAE | RMSE | R² | corr |
|---|---:|---:|---:|---:|---:|
| none (the model) | 51 | $2.34 | $3.24 | −0.41 | +0.06 |
| pooled bias, **with hindsight** | 51 | $2.44 | $2.93 | −0.15 | +0.06 |
| expanding over errors generated so far | 46 | $2.62 | $3.02 | −0.27 | +0.45 |
| **point-in-time**: errors resolved by the origin | 45 | $3.41 | $3.90 | −1.13 | −0.11 |

**The reason none of them is a repair is structural rather than a close
scoreboard: a debias is a location shift, so it cannot change the correlation
at all.** The hindsight row carries exactly the model's +0.06 and exactly its
$1.25 sd(predicted). R² improves, because the bias was a pure level error,
and **stays negative in all three variants**.

Two corrections to the brief that asked for this section, both measured. The
hindsight debias ($2.44 / $2.93) **does** beat the expanding mean ($2.51 /
$3.05) on both measures — stated rather than rounded into the argument. What
disqualifies it is that it is not a forecast: the correction is the mean of
the errors being corrected. And the expanding variant is worse on MAE but a
hair *better* on RMSE, not worse on both. What does hold is that the two
debiases a forecaster could actually have run are worse than simply running
the expanding mean on MAE — $2.62 and $3.41 against $2.51 — and **the more
honest the debias, the worse it scores**, which is the direction a correction
with real information in it would not go.

(The expanding row's +0.45 correlation is the one figure here that could be
mistaken for a finding. It is not the model's: the correction varies by pair,
so that is the correlation of a model-plus-error-history composite on a
different sample of 46, still at R² −0.27 and still losing to the expanding
mean on MAE.)

### The ceiling on all of it

Realised Waha over the 11 scored months has a standard deviation of
**$2.76**. A forecast that knew the window's own mean and nothing else would
therefore score about **0.8 × sd ≈ $2.2** in MAE — and the realised mean
absolute deviation about that mean is **$2.31** on these months.

**The model's $2.34 is roughly at that level, not beneath it** — which is the
same fact the flat-line control states more sharply, since a constant *is* a
forecast that knows only a level. So what the measurement shows is that the
model comes in under three naive rules a trader could have run, on 11
delivery months, while carrying no information about the outcomes and not
reaching an idealised unconditional forecast of the same window.

### Eleven delivery months, heavily overlapping

The 51 pairs are **11 delivery months**, not 51 observations. A month is
scored once per horizon that reaches it: 2026-05 by six different origins,
2026-04 by five. The per-horizon rows are non-overlapping within themselves,
which is why they are reported first and with their own `n`; the pooled row
states its effective sample size as 11.

This project has the scar already. 108 origin-horizon pairs were once treated
as 108 independent observations when they were 18 delivery months at 6
overlapping horizons, and that inflated a t-statistic to −2.06 while no
single horizon reached significance on its own. The same mistake here would
turn 11 months into 51.

Concretely: **the five largest absolute errors in the whole set are the
single month 2026-04 seen from five different origins**, not five independent
failures.

### Where it misses

All **16** misses have the model pricing a month *above* what printed, and
all 16 come from the five earliest origins. Fourteen are 2026-03, 2026-04 and
2026-05 — the three deepest months in the panel, −$3.81, −$5.90 and −$3.30.

**2026-04 is missed by every one of the five origins that forecast it, at
every horizon from 1 to 5.** Even one month out, on 18 months of training,
the model's whole 90% band sat above −$2.86 against a realised −$5.90. The
origins from 2026-04 onward miss nothing at all, because what they forecast
is the positive summer that followed.

So the long-horizon MAE margin and the short-horizon loss are partly the same
fact seen twice: persistence at h = 5–6 is anchored on the deep spring prints
(−$5.90, −$3.81) while the model, refitted, prices the summer recovery — and
persistence at h = 1 is anchored on the month next door, which is the best
forecast of a month available. A flat line at +$0.93 does the first of those
too, which is why that margin is not evidence of anything.

### Where it does fit, it is still not one model

| training months | trained through | release | slope | `summer_coef` | half-binding |
|---:|---|---|---:|---:|---:|
| 14 | 2025-11 | `nov25` | +19.55 | **+0.04** | 94.1% |
| 18 | 2026-03 | `mar26` | +70.83 | −2.55 | 79.6% |
| 20 | 2026-05 | `may26` | **+92.12** | −3.52 | 78.5% |
| 24 | 2026-09 | `sep26` | +44.93 | −5.67 | 79.2% |

The utilisation slope swings **4.7×** across the eleven origins, and the
summer coefficient is **positive** at the first one — summer making binding
*more* likely, the reverse of the mechanism the term exists for. The first
origin forecasts from a curve that says the pipes essentially never bind, and
five of the 16 misses are its own. Every number in `summary.json`'s
`fitted_parameters` should be read with that range beside it.

The four training sizes the old write-up reported as refused — 10, 11, 12 and
13 months, where the fitted slope comes out negative and `congestion.fit`'s
sign guard raises — are **below** `MIN_TRAIN` and now produce no origin at
all, so the shipped run refuses nothing. The behaviour is still there and
still tested: `min_train=10` records all four refusals with the guard's own
message and returns the identical 51 pairs, because a refused window is
refused before a path is drawn.

### What this measurement is not

**It is not seed-noise-free, and the previous version over-claimed that.**
Every coverage count and every direction count is identical at seeds 1, 2, 3,
7, 11 and 42, at 8,000 and at 40,000 paths. The MAEs are *not* stable to the
cent: the pooled figure runs **$2.3372 to $2.3473** over those seeds — $2.34
at five of the six and $2.35 at seed 42 — and h = 1 runs $2.08 to $2.10. That
residual is a consequence of the common random numbers, which remove the
noise *between* pairs (what makes the per-horizon comparison clean) and leave
a common component in the level. No ranking here rests on a margin of a cent.

**The training utilisation is still the current vintage.** The *input* to
every forecast is now point-in-time, but `congestion.fit` and
`price.fit_basis` still see `monthly_panel()`'s utilisation for the months
*before* the origin — the nov26 release's estimate of that history rather
than what was on the screen at the time. An estimate of the past leaks far
less than a forecast taken from the future, and it is still a leak. Removing
it needs each origin's own release read for its own training months: eleven
releases × up to 24 months of vintaged history this component does not
assemble.

**The magnitude comparison is not a clean test of the basis model.** Every
pair simulates against a flat $3.00 Henry Hub while persistence and the
seasonal naive inherit whatever Henry Hub actually did, so part of the $2.34
is Henry Hub's own movement over 2025-12 to 2026-10 rather than this
component's error. Netting that out needs the monthly Henry Hub history
`price.py` says this repo does not have. It is not netted out, and $2.34 is
reported as it stands.

`validated` stays **false**. Nothing here changes that call — the holdout is
now the strongest evidence for it the component has. Both blocks ship in
`summary.json`, side by side, because the comparison is the finding; the CLI
prints both for the same reason.

## What this component is still good for

Three things, none of them a forecast of the Waha basis, and none of them
inflated past what was measured.

**1. A measured capacity and shut-in floor.** Takeaway capacity comes from
the survey, not from a fit. GOR is **4.4872 Mcf/bbl** observed from STEO's
own Permian crude and marketed gas series, and at the stated $60/bbl wellhead
netback that puts the shut-in floor at **−$12.8944/MMBtu**. That is an
*economic* bound on how far a logit extrapolated past its 82.2% observed
support may be believed, which price history cannot supply past its own
range. It is also an **unexercised** guard: nothing in the shipped run is
clipped by it, and the deepest reading of a slope fitted on the observed
range reaches −$11.79 at 100% utilisation, so the floor is not holding an
impossible number up. The arithmetic is checkable and the inputs are
published; the number is not a model output.

**2. An uncertainty band of roughly the right width.** 0.69 of months fall
inside a **nominally 0.90** band out of sample, 0.72 in sample. So the band
is too narrow at its nominal level and it is nowhere near the **4/25 = 16%**
catastrophe the independent-day fan scored, which is the failure this
component was rebuilt to fix. Use it as a spread of plausible outcomes, not
as a 90% interval, and read the width caveats in *Known limits* 1 and 2 —
it stops widening above 87% utilisation. The tail bound is real and is
published per month: **−$8.8952** on the basis, forward-independent.

**3. An honest gate.** The backtest reports the statistics that make its own
headline unreadable as skill — the correlation beside every MAE, the RMSE
skill against all three baselines, the flat-line control, the debias table —
and it reports the in-sample and out-of-sample figures side by side in one
file. That is the only reason the overstatement corrected above was catchable
at all, and it is the part of this component most worth copying.

**What it is not good for** is a directional or level view on Waha at any
horizon from one to six months. The predictions do not move with the
outcomes.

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

**10. There is no demonstrated forecasting skill, and the coverage gate is
in-sample.** Out of sample, over 51 pairs and **11 delivery months**:
corr(predicted, realised) **+0.06** and negative at four of six horizons, R²
**−0.41**, RMSE **$3.24** against a realised sd of **$2.76**, sd(predicted)
**$1.25**. The pooled MAE of **$2.34** does come in under all three naive
rules ($3.23 persistence, $2.78 same month last year, $2.51 expanding mean),
**and that is an artefact of a near-constant level**: a flat line at +$0.93
scores $2.26 and beats it. On RMSE the model loses to the expanding mean at
five of six horizons. Coverage is **0.69**, failing the same 0.70 bar that
18/25 = 0.72 clears in sample — and the in-sample figure is calibration, not
prediction. The slope swings 4.7× across the eleven origins. **Two earlier
versions of this entry are withdrawn by number:** 6/11 = 0.55 and "$2.30
against $1.76", measured on a look-ahead input at one horizon; and the claim
that $2.34 "beats all three naive rules", which was published with no
correlation beside it. See *The gate is in-sample* above and the
`out_of_sample` block in `summary.json`.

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
point-in-time out-of-sample — beside `validated=False`.
`--paths` and `--seed` default to 20,000 and 7. `--paths` is **not** passed
to the holdout, which keeps its own 8,000: its figures are quoted in
`validated_reason`, in `known_limits` and in this README, so they have to be
reproducible from the house seed alone rather than moving with whatever path
count a caller asked the published fan for.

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
