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
**+0.14**, R² is **−1.07**, and the RMSE **$2.91** is above the realised
series' own standard deviation of $2.03. Pooled, the model **loses to all
three naive benchmarks on both error measures**: MAE **$2.26** against
$1.91, $1.86 and $2.19; RMSE **$2.91** against $2.50, $2.44 and $2.88. The
coverage gate passes in sample, and an in-sample pass is calibration rather
than prediction. Read *The gate is in-sample* before using any number here,
and *What this component is still good for* before discarding it.

> **2026-11-22 — the panel grew from 25 months to 56 (2022-01..2026-08), and
> three hard-coded input constants were removed.** Every measurement in this
> file is re-taken on that panel, and the headline moved a long way against
> the model. Four claims **inverted**, three of them in the direction that
> had been flattering it:
>
> - The out-of-sample MAE used to come in *under* all three naive benchmarks
>   — $2.34 against $3.23, $2.78 and $2.51. It now comes in *over* all three
>   — $2.26 against $1.91, $1.86 and $2.19 — and over all three on RMSE too.
>   The README carried the flattering sentence after `summary.json` had
>   stopped carrying it; that is the defect this revision removes.
> - The in-sample coverage gate used to rank the **seasonless `q`** above the
>   shipped fan, 21/25 against 18/25, and that ordering was the stated reason
>   for `validated: false`. On 56 months it runs the other way, 47/56 against
>   50/56. The reason has been rewritten to the one the evidence now
>   supports; the earlier reading was a 25-month artefact.
> - The out-of-sample correlation was negative at four of six horizons. It is
>   now positive at all six — and negligible at all six.
> - Price regressed on utilisation gave R² 0.047, against 0.780 through the
>   binding share, and that gap was quoted here as the justification for
>   having three stages. It is now 0.564 against 0.583, so the justification
>   is gone.
>
> `validated` is still **false**, on stronger evidence than before: the
> holdout is worse on every measure, and it is measured on 141 pairs over 26
> delivery months instead of 51 over 11.

## The three stages, and what still justifies them

On the 25-month panel this was an explanatory-power argument, and a strong
one: price on utilisation gave R² 0.047 against 0.780 through the binding
share, and that gap was quoted here as "the entire architecture". **It does
not survive the 56-month panel.** Measured now:

| regressor | R² on 56 monthly means |
|---|---:|
| utilisation | **0.564** |
| utilisation + summer | **0.629** |
| binding share `s` | 0.583 |

Utilisation alone now explains about as much as the share does, and
utilisation with a summer control explains **more than either**. So the
honest statement is that **the three stages are no longer justified by
fit**, and anyone rebuilding this component should treat a direct
price-on-utilisation regression as a live alternative rather than the
strawman it was on 25 months. The 0.047 was a short-panel artefact: that
window held almost nothing above 80% utilisation, which is the range where
utilisation does the work.

What survives is the dispersion argument, which is about the *shape* of the
distribution rather than the location of its centre. Seven non-summer months
sit in a 1.6-point band at **80.9–82.5% utilisation**, and their binding
shares span **0.524 to 1.000** while their monthly means span **−$5.71 to
+$0.21**. Utilisation sets how *likely* a day is to bind; it does not set how
many days did, and the spread of how many did is the whole width of the fan.
So the model estimates a frequency, draws a realised share around it, and
prices the share — for the fan, not for the point.

**Stage 1 — `q(u, summer)`** (`src/congestion.py`). A day-weighted logit of
the negative-day share on utilisation, with a season term. Half the days bind
at **82.5% utilisation**; the slope is ~0.37 log-odds per utilisation point,
pseudo-R² 0.28 on the logit scale and 0.22 on the share scale. (The share-scale
figure was 0.52 on 25 months. The longer panel contains far more months the
curve gets wrong in both directions, and that is the number moving.) `q` is
capped at `Q_MAX = 0.98` — uncapped it reaches 0.990 by 95% utilisation and
0.998 at 100%, which is a claim of certainty the panel contradicts where it
can be checked. The cap binds from **93.0%** utilisation upward off-summer,
which is where the fan stops responding to its input at all.

**Season is inside `q`, not bolted onto the price**, and the effect it
carries is **less than half what 25 months said it was.** Summer
(July–October) averages **19.7% negative days** — 74 of 375 prints
day-weighted, 19.2% as a month-mean — against **24.7%** (188/760) for the
rest of the year. The 25-month panel read the same split as 17.4% against
46.6%, a near four-to-one gap that the longer history does not contain, and
the fitted shift moves with it: **−1.69 log-odds** where 25 months gave
−5.91.

Summer is still confounded with utilisation, and the panel's two newest
summer months are the sharpest case in it: **2026-07 and 2026-08 ran 84.9%
and 86.4% utilisation — the two highest readings anywhere in the panel — and
printed no negative day at all.** A `q` fitted without the season term prices
those two months at **−$0.62 where +$1.88 realised**; the shipped curve
prices them at +$0.60. `QFit.q` therefore still has no default for `summer`:
stating the season is one word, and getting it wrong is still the most
expensive mistake available in this directory — a smaller one than it was,
and still the largest here. What the seasonless curve no longer does is score
*better* on the coverage gate, which used to be this section's awkward
footnote; see *Why `validated` is false*.

**Stage 2 — the month-level share draw** (`src/dispersion.py`). Congestion
persists: over the panel's **1,135 daily prints** the binding-day indicator
has lag-1 autocorrelation **+0.792**, lag-5 **+0.553**, and the 42 binding
runs average **6.2 days** and reach **90**. Under independent draws at
q = 0.23 the mean run would be 1.3 days. The aggregate consequence is that
the realised monthly share has sd **0.313** against **0.094** if days were
independent — **3.3× overdispersed** — so the share is drawn from a Beta
with that variance rather than aggregated from days. `OVERDISPERSION` stays
at the chosen 3.5, which on this panel is now slightly *above* the measured
ratio rather than exactly on it; it is listed as chosen, not fitted.

**The month, not the day, is the unit of variation**, and the alternative is
not argued, it is re-scored on every run. Drawing days independently gives a
mean p05–p95 of **$6.15** against the shipped fan's **$7.43**, on a realised
monthly span of **$13.39**; its deepest p05 across all 56 months is
**−$2.52**, so it could never reach the −$5.71 that printed in 2026-04; and
it scores **39/56 = 0.70** on a 90% band against the shipped **50/56 =
0.89**. On 25 months that control scored 4/25 = 16% and the gap was far
starker — on 56 months the independent-day fan is merely bad, and the
catastrophe the gate still catches outright is the shrunken fan in *Why
`validated` is false*. A `path_id` is therefore not continuous across months:
path 7 in December and path 7 in January are two unrelated draws, and the
chart plots a jittered scatter per month rather than lines, so nobody can
read a month-to-month correlation this model does not claim.

One mechanical caveat, found by re-checking a deferral whose premise was
false, and **no longer live on this panel**. `simulate` rescales the spread
to the month's own print count, `3.5·√(20/days)`, so a short enough month
asks for more variance than any distribution on [0, 1] can have — the
ceiling is `√20 = 4.47`, which a month of 10 prints or fewer breaches. On the
25-month panel **2024-10 had 11 prints** and asked for **4.72**, so its
Beta's concentration was clamped and the month was drawn as a **Bernoulli**
rather than the rescaled Beta `dispersion` documents. On the 56-month panel
the shortest months carry **17 prints** and ask for **3.80**, so **nothing is
clamped inside the shipped coverage gate** — and 2024-10 itself now has 22
prints. The `ConcentrationClamped` warning and its test stay, because the
condition is a property of the print count rather than of this panel, and
`MIN_PRINTS_PER_MONTH = 10` sits exactly at the edge where it fires again.

**Stage 3 — the basis line** (`src/price.py`). Least squares of the monthly
basis on the share: `basis = −0.057 − 6.277·s`, which at the $3.00 reference
is `price = +2.943 − 6.277·s` on the outright. R² **0.583**, residual sd
**$1.68**, worst residual **−$2.38** (2026-04, realised −$5.711). The line is
steeper and the scatter around it is wider than 25 months said — the slope
went from −4.935 to −6.277 and the residual sd from $1.01 to $1.68. The 56
residuals are **bootstrapped, not Gaussian** — a Gaussian understates exactly
the tail this model exists to describe.

## Henry Hub is never modelled

It is read from the forward curve, so no Henry Hub forecast error enters. The
modelled quantity is the basis, which also makes the trade signal
`WahaPrice_model − (HH_fwd + Basis_fwd)` reduce to a pure Waha view with
Henry Hub cancelling.

Measured on **346 months of EIA spot**, a year-on-year rule is the *worst* of
four naive rules: MAE **$1.516** against **$0.490** for a one-month lag. On
the 56-month panel's realised basis range of **$13.39** (−$8.71 to +$4.68),
a YoY Henry Hub model would inject about **11%** of the range as pure noise —
a smaller fraction than the 25% this README quoted against the shorter
panel's narrower range, and still noise with no signal in it. There is no HH
model here, no YoY and no persistence rule, and a test pins a $1 move in the
forward to a $1 move in the price.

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

The worst **daily** print ever observed, **−$10.03** (2026-04-24), sits
*above* the floor — which is why it happened with no production stopping.
(The worst **monthly mean** is **−$5.711**, 2026-04. The two are different
numbers and `floor.py` is the one module whose entire subject is that kind of
trap.)

And the floor is an **unexercised guard** on the extrapolation rather than
the thing that rescues an impossible number. The claim here used to be that
a slope fitted on the observed range reaches **−$18.01** at 94.5%
utilisation, below the floor and therefore impossible. That figure does not
reproduce. Measured four ways on this panel, a price-on-utilisation line read
at 94.5% gives:

| fitted on | at 94.5% | at u = 1.00 |
|---|---:|---:|
| all 56 months | −$4.84 | −$6.62 |
| all 56, day-weighted | −$4.83 | −$6.62 |
| non-summer months | **−$6.02** | −$8.01 |
| non-summer, day-weighted | **−$6.14** | −$8.16 |

The non-summer readings are the steepest honest ones, and the range a winter
forecast actually rides. **None is below −$12.89**, and none reaches it even
at u = 1.00. So nothing in the extrapolation is impossible and nothing is
currently being clipped. The 56-month panel moves these two ways at once: the
whole-panel readings get much steeper (−$4.84 against the 25-month −$1.48,
because the longer window finally contains months above 80% utilisation),
while the non-summer readings get *shallower* (−$6.02 against −$8.64,
because the handful of deep winter months that drove that line are now a
smaller share of it). The conclusion is the same from either end and it is
not close. −$18.01 is probably a third figure inherited from the 108-row
origin-horizon panel — 18 delivery months duplicated across 6 horizons —
after two others were caught the same way.

The floor still does a job: a logit extrapolated to 94% needs *a* bound and
price history cannot supply one past its own support. It is just a bound
nothing has reached. A test checks that no path at any utilisation including
u = 1.00 prints below it, and a second drops the netback to $20 so the clip
has to fire somewhere — because at $60 the assertion is vacuous and a missing
clip would pass. Given the −$8.7112 basis bound below, the clip can only fire
for a Henry Hub forward below **−$4.18**, which is why `src/price.py` says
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

The cut points **were** midway between the measured non-summer regime means.
On the 56-month panel they are not, and `summary.json` says so in
`chosen_not_fitted`: the non-summer price-bucket means are now **+$2.86,
−$0.00 and −$3.46**, whose midpoints would be +$1.43 and −$1.73 rather than
the shipped +$1.10 and −$1.25. The constants are therefore **inherited, not
derived**, and they are left alone deliberately — re-centring them would
relabel historical months without any new measurement of what a regime *is*,
and the labels are read downstream. No classifier was ever estimated either
way, which is the point of the section.

The 38 non-summer months, by utilisation band:

| regime | utilisation | n | mean Waha spot | days below zero | price cut point |
|---|---:|---:|---:|---:|---:|
| loose | <75.8% | 23 | +$2.58 | 8.9% | at or above **+$1.10** |
| tight | 75.8–81.5% | 9 | +$0.79 | 24.3% | down to **−$1.25** |
| binding | >81.5% | 6 | −$2.41 | 83.9% | below −$1.25 |

A Waha *basis* sits several dollars below its outright, so bucketing a basis
with these cut points would label every basis row "binding" whatever the
price did. The basis rows therefore carry their month's **price** regime.

## Why `validated` is false

Not caution — and **not for the reason this section used to give.** The old
reason was that the gate ranked a rejected model above the shipped one. On
the 56-month panel it does not. The reason now is simpler and worse for the
model: the gate is in sample, and out of sample the component is beaten by
every free benchmark it is scored against.

The coverage gate scores **50 of 56** months inside the 90% band — 0.89
against a 0.70 threshold, a comfortable pass. Then, with every control
re-scored on *this* panel at this seed rather than quoted from the panel it
was first measured on:

| fan scored | coverage |
|---|---:|
| the shipped model | **50/56 = 0.89** |
| an **independent-day** fan — the error this model was rebuilt to fix | 39/56 = 0.70 |
| the **seasonless `q`** — known wrong, prices +$1.88 of realised summer at −$0.62 | 47/56 = 0.84 |
| a fan shrunk to 25% of the residual spread (a $1.91 mean band) | 17/56 = 0.30 — fails |

**The ordering reversed.** On 25 months the seasonless `q` scored 21/25
against the shipped 18/25, and this README concluded from it that "a
statistic that ranks a rejected model above the shipped one cannot validate
it". On 56 months the shipped fan is first, by three months. **The earlier
reading was a 25-month artefact — and so is this one.** Three months on 56
is 1.3 binomial standard errors of a perfectly calibrated 90% band (2.24
months), so the new ordering is inside noise taken on its own terms; and a
statistic that puts the rejected curve first on the shorter panel and the
shipped curve first on the longer one is not measuring either of them. The
conclusion is unchanged and the route to it is not: coverage is not evidence
of skill, now because it cannot separate two models at this sample size
rather than because it separated them the wrong way round.

What the gate does still establish is a floor against a catastrophically
narrow fan — shrink the residual pool to a quarter of its spread and the
mean band falls to **$1.91**, where the gate reports 17/56 and fails it —
and that is the only thing it should ever be read as.

**And the headline 50/56 is a floating-point tie-break away from 49/56.** One
month, **2022-06**, sits exactly on an edge of its own band to the last
representable bit. It is structural rather than near: where `q` is
essentially zero the fan *is* the 56-residual pool shifted by the intercept
and the Henry Hub leg, so a month whose own residual is an extreme order
statistic of that pool has to land on the edge of the band it is being scored
against. Counting the at-the-edge atom the other way gives **49/56 = 0.88**.
That slop is one month wide against the three months separating the shipped
curve from the seasonless one — the gate's own rounding rule is a third of
the margin it is being asked to rank on, which is the sharpest short
statement of why it cannot rank them. It is written into the gate's own
`note` in `summary.json`.

Sign accuracy is the other half, it is not a demonstration either, and it is
**weaker than it was**. The model calls **28 of 54** month-on-month
directions correctly against persistence-of-direction's **26 of 54** (0.519
against 0.481). Two months on 54 paired observations is well inside one
standard error, where 25 months gave 15 of 23 against 12 of 23 and a margin
of three. Ahead, and barely. It is also no longer the only statistic that
prefers the seasoned curve — coverage now does too — but neither margin is
evidence, and the season term is justified by the fit in `congestion.py` and
by the summer months it prices, never by either of these.

Both numbers are **in sample**. The 56 months scored are the 56 the curve and
the basis line were fitted on, and each month's own residual is one of the 56
atoms the fan resamples — so each month is partly being asked to contain
itself. For the **13** months where `q` is essentially zero — below 1%: all
twelve months of 2022, plus 2024-10 — that is literal: almost every path
draws a numerically zero share, the fan collapses to the residual sample
shifted by the intercept and the Henry Hub leg, and containment reduces to
whether that month's residual is an extreme order statistic of the sample it
belongs to. (**28** months printed *no negative day at all*, which is a
different count and the one the `congestion` fit's clip discussion refers to;
13 is the number of months the fitted `q` says essentially cannot bind.) A
*fixed* holdout would now be arguable on 56 months, where it was not on 25 —
a 5-month holdout scores the band on five draws, and binomial noise alone is
±20 points. But an expanding window is a different object and it is the one
that has been run, point-in-time and out to six months. **It is the lower
number on coverage — 0.65 against 0.89, and it fails the same 0.70 bar the
in-sample gate clears — and it also shows the predictions carry almost no
information about the outcomes, at a correlation of +0.14 and an R² of
−1.07.** The next section is that measurement, and it should be read before
either figure above is quoted.

Every fitted parameter is listed in `summary.json`, with the constants that
were *chosen* beside them so the budget cannot be met by relabelling:

| | count |
|---|---:|
| `q`: intercept, slope, summer term | 3 |
| overdispersion | 1 |
| basis: intercept, slope | 2 |
| the 56-atom residual pool, counted as one by convention | 1 |
| **total, on 56 observations** | **7** |

The chosen list only works if it is complete, and three entries were missing
— each of which moves the published number more than a fitted parameter does:

- **`congestion.SHARE_CLIP`** sets the slope. **Thirty-one of the 56 months**
  sit exactly at a share of 0 or 1 where the logit is undefined — 28 at zero
  and 3 at one — and the clip decides how hard they pull: measured, the
  utilisation slope is **25.6** at 1e-2, the shipped **37.1** at 1e-3,
  **48.5** at 1e-4 and **71.2** at 1e-6, while the half-binding point stays
  at 82.5% throughout. A number that nearly triples the extrapolation to 94%
  and leaves no trace in any reported fit statistic is the clearest case in
  this list for why the list exists.
- **`congestion.SUMMER_MONTHS`** decides which months carry the most
  expensive term in the model. Dropping October takes the slope from 37.1 to
  **40.2**, the summer shift from −1.69 to **−3.13**, and half-binding from
  82.5% to **81.3%**.
- **`backtest.COVERAGE_BAND`** is the interval the gate scores on, and it
  moves the gate more than the threshold beside it: **20/56 = 0.36** on a 50%
  band, **39/56 = 0.70** on 80% — exactly on the bar — 50/56 on the shipped
  90%, and **53/56 = 0.95** on 95%. The headline can be taken from a clear
  fail to a near-perfect pass by editing a constant.

## The gate is in-sample. Out of sample there is no forecasting skill

The 50/56 above is **calibration, not prediction**. `congestion.fit` and
`price.fit_basis` are estimated on all 56 panel months, and then every one of
those same 56 months is simulated and scored. Nothing was held back, so
nothing was predicted.

`backtest.out_of_sample` is the prediction. At each origin both fits are
re-estimated on the months realised **through** that origin, and each of the
next six months is simulated from that fit alone and scored against a print
the model had not seen. $3.00 Henry Hub, 8,000 paths, seed 7, common random
numbers, each month drawn at its own print count.

**The result is that the predictions carry almost no information about the
outcomes.** Pooled over 141 origin-horizon pairs:

| | |
|---|---:|
| corr(predicted, realised) | **+0.14** |
| R² | **−1.07** |
| RMSE | **$2.91** |
| sd of the realised prints | $2.03 |
| sd of the predictions | **$0.56** |

A correlation of +0.14 is not distinguishable from zero on 26 effective
observations. It is now *positive* at all six horizons where on 25 months it
was negative at four — an inversion, and not a rescue, because it is
negligible at all six: +0.16, +0.02, +0.19, +0.39, +0.37, +0.11. An R² below
zero is worse than a flat line at the realised mean, and −1.07 means the
squared error is more than twice that flat line's. An RMSE above the standard
deviation of the series being forecast is negative explanatory power by
construction, and this one is above it at **every one of the six horizons**.

**This section previously led with a different sentence — "pooled, the model
beats all three naive benchmarks: $2.34 against $3.23, $2.78 and $2.51".**
On the 56-month panel **that sentence has inverted in every part. The model
loses to all three, on both error measures.** Pooled MAE **$2.26** against
**$1.91** for persistence, **$1.86** for the seasonal naive and **$2.19** for
the expanding mean; pooled RMSE **$2.91** against **$2.50**, **$2.44** and
**$2.88**. It was arithmetically true on 25 months and it was already
misleading there, because MAE is the one error measure a near-constant
forecast wins on a short series like that one. It is now not even
arithmetically true, and it is **withdrawn** — `summary.json`'s
`validated_reason` withdraws it by number. *What it measures* below is the
replacement table in full; *The flat line was the whole of it* is what the
old win actually was.

### The correction: the previous version's input was look-ahead

The first version of this backtest fitted the coefficients point-in-time and
then predicted month *k*+1 using `monthly_panel()`'s utilisation for month
*k*+1 — which is built from the **nov26 STEO release**, i.e. near-final data
that did not exist at the origin. Forecasting December from September needs
**September's forecast of December supply**, from the release actually
published by then. It also measured **horizon 1 only**, and the traded
instrument is a calendar spread, so the horizons that matter are 2–6.

Both are fixed. Each origin now reads `sfetch.current_release(origin_date)` —
`jun24` at the first scored origin through `jul26` at the last — and
rebuilds utilisation from that release's marketed-gas forecast with
`monthly_panel`'s own arithmetic.

It is not a cosmetic difference. Across the 141 pairs the point-in-time input
differs from the final vintage by **0.0227 on average and 0.0745 at worst**,
and the worst case is not a third-decimal rounding: 2026-08 seen from the
`mar26` release at h = 5 is 79.0% against the final 86.4%, which moves that
pair's `q` from **0.103 to 0.652** — from a month that mostly does not bind
to one that mostly does.

**The figures this README published from the old construction — 6/11 = 0.55
coverage, MAE $2.30 against $1.76 — are withdrawn.** They were measured on an
input the model could not have had.

### What it measures

141 origin-horizon pairs, 26 origins, **26 distinct delivery months**
(2024-07 to 2026-08). The binding constraint is no longer the training
window: at `MIN_TRAIN = 14` the 56-month panel offers 42 candidate windows
and `congestion.fit` serves every one of them. It is the **STEO archive**.
**16 origins — 2023-02 through 2024-05 — are refused outright**, because the
release current at each of them predates `jun24`, the first archived release
carrying the Permian breakout, and an origin with no point-in-time supply
forecast has nothing to drive a forecast with. No amount of training data
recovers them: the vintage does not exist. 42 − 16 = the 26 origins scored.

The table is transposed from how it used to be printed, and the correlation
row sits **directly beneath the MAE row** so the two cannot be read apart.
That adjacency is the fix: the MAE row alone stood as the result for three
commits, and the MAE row is the one that has since changed sides.

| | h=1 | h=2 | h=3 | h=4 | h=5 | h=6 | **pooled** |
|---|---:|---:|---:|---:|---:|---:|---:|
| pairs | 26 | 25 | 24 | 23 | 22 | 21 | **141** |
| **model MAE** | $2.28 | $2.35 | $2.25 | $2.26 | $2.21 | $2.18 | **$2.26** |
| **corr(predicted, realised)** | +0.16 | +0.02 | +0.19 | +0.39 | +0.37 | +0.11 | **+0.14** |
| R² | −1.08 | −1.21 | −1.06 | −1.07 | −1.02 | −0.96 | **−1.07** |
| RMSE | $2.79 | $2.94 | $2.86 | $2.93 | $2.95 | $2.98 | **$2.91** |
| sd(predicted) | $0.89 | $0.77 | $0.42 | $0.31 | **$0.17** | $0.23 | **$0.56** |
| sd(realised) | $1.98 | $2.02 | $2.04 | $2.08 | $2.13 | $2.18 | $2.03 |
| bias, predicted − realised | +$1.96 | +$2.05 | +$2.09 | +$2.20 | +$2.15 | +$2.10 | **+$2.09** |
| RMSE skill vs expanding mean | +2% | **−2%** | **−0.4%** | **−2%** | **−2%** | **−2%** | **−1%** |
| persistence MAE | **$1.25** | **$1.74** | **$2.23** | $2.33 | **$2.10** | **$1.92** | **$1.91** |
| seasonal naive MAE | **$1.92** | **$1.90** | **$1.83** | **$1.83** | **$1.82** | **$1.83** | **$1.86** |
| expanding mean MAE | **$2.22** | **$2.23** | **$2.18** | **$2.18** | **$2.17** | **$2.16** | **$2.19** |
| coverage, 90% band | 0.65 | 0.60 | 0.58 | 0.61 | 0.73 | 0.76 | **0.65** |
| direction | 0.42 | 0.56 | 0.46 | 0.48 | 0.45 | 0.57 | 0.49 |

(Every baseline figure in bold is one that **beats the model**. On MAE that
is 17 of the 18 per-horizon cells and all three pooled; the single exception
is persistence at h = 4. The four-decimal figures are what `summary.json`
carries and what the tests pin.)

Four benchmarks, all free: **persistence** (the last print the origin could
see, repeated), the **seasonal naive** (the same calendar month a year
earlier), the **expanding mean** of the training months, and the model. All
four are scored on exactly the same pairs.

Read the two bold rows together. **The correlation is now positive at every
horizon and negligible at every horizon**, and the MAE row no longer supplies
the contrast it used to: the model is above all three baselines pooled and at
essentially every horizon. Every horizon's R² is negative, and every
horizon's RMSE is above its own sd(realised), so the pooled figures are not
one bad horizon dragging five good ones down — they are six horizons that all
say the same thing.

On MAE the model comes in **over** all three naive benchmarks pooled — $2.26
against $1.91, $1.86 and $2.19 — and per horizon it loses to the seasonal
naive and to the expanding mean at **all six**, and to persistence at five of
six (everywhere but h = 4). **On RMSE it loses to all three pooled** — $2.91
against $2.50, $2.44 and $2.88 — and to the expanding mean at five of the six
horizons. The two measures no longer give opposite verdicts, which is the
single largest change in this section: on 25 months MAE flattered the model
and RMSE did not, and the whole subsection below existed to explain the gap.
There is no gap left to explain.

### The flat line was the whole of it, and that is still measurable

Replace the model with a **single constant** equal to its own mean prediction
of **+$2.18** — no inputs, no fit, no correlation with anything — and score
that constant on the same 141 pairs:

| forecast | pooled MAE |
|---|---:|
| same calendar month a year earlier | **$1.86** |
| last print the origin could see, repeated | **$1.91** |
| **a flat line at +$2.18** | **$2.17** |
| expanding mean of the training months | $2.19 |
| the model | **$2.26** |

**The constant still beats the model**, and `summary.json` carries it as
`pooled.flat_line_mae` rather than leaving it in prose. What has changed is
everything above it: on 25 months this table had the model second and the
constant alone ahead of it, and the argument was that the model's apparent
*win* over the benchmarks was a flat line's win. On 56 months the model is
**last**, and the flat line is no longer the thing standing between it and a
clean sweep — two of the three benchmarks beat the flat line too.

So the diagnosis survives and the symptom it was diagnosing is gone. The
model's predictions have an sd of **$0.56** against the realised $2.03, and
**$0.23** at six months out, where the 21 forecasts span +$1.70 to +$2.56 —
it is emitting a level, not a forecast, and it emits it more flatly on this
panel than it did on the last one. What has changed underneath is the series
rather than the model: on 56 months Waha's monthly basis does **not**
mean-revert over the forecast window (lag-1 autocorrelation **+0.87**,
**+0.51** at lag 5, **+0.49** at lag 6, where 25 months read +0.69, −0.10 and
−0.02). Persistence therefore does not decay — it runs $1.25 at one month to
$2.33 at four and back to $1.92 at six, where on the short panel it blew out
to $4.46. **The old MAE margin at 5–6 months was a property of a benchmark
that decayed on a short mean-reverting window, and it disappears on a window
long enough for the series' real persistence to show.** That is exactly what
"an artefact" predicted would happen, and it happened.

### Debiasing does not rescue it either, and on this panel it says more

The model is biased **+$2.09**: it prices these months at **+$2.18** where
they averaged **+$0.10**, at every horizon, which is also the direction
**all 49** coverage misses point in. The bias is half again what 25 months
reported (+$1.38). So subtract it.

| debias | n | MAE | RMSE | R² | corr |
|---|---:|---:|---:|---:|---:|
| none (the model) | 141 | $2.26 | $2.91 | −1.07 | +0.14 |
| pooled bias, **with hindsight** | 141 | $1.58 | $2.02 | **−0.00** | +0.14 |
| expanding over errors generated so far | 136 | $1.58 | $2.07 | −0.02 | +0.18 |
| **point-in-time**: errors resolved by the origin | 135 | $1.78 | $2.32 | −0.27 | −0.14 |

**The reason none of them is a repair is structural rather than a close
scoreboard: a debias is a location shift, so it cannot change the correlation
at all.** The hindsight row carries exactly the model's +0.14 and exactly its
$0.56 sd(predicted). R² improves, because the bias was a pure level error,
and it stays at or below zero in all three variants.

**The hindsight row is the one to read, and it reads differently now.** At
R² = −0.00 it says that with the level error removed, the model *is* a flat
line at the realised mean and nothing more — R² = 0 is the definition of
that object, and the debiased model lands on it to two decimals. That is a
cleaner statement of "no skill" than the raw −1.07, which mixes the level
error in with it.

Two inversions here against the 25-month write-up, both measured. All three
debias variants now **beat** the expanding mean on MAE — $1.58, $1.58 and
$1.78 against $2.19 — where on 25 months the two implementable ones were
worse than it. And "the more honest the debias, the worse it scores" no
longer holds cleanly: the expanding variant is a hair *better* than the
hindsight one on MAE. Neither inversion is a rescue, and the reason is the
same one the R² gives: what the debias removes is a $2.09 **level** error, so
the corrected series is a flat line at roughly the right level, and a flat
line at the right level beats three benchmarks on MAE while carrying no
information whatever. The hindsight correction is also not a forecast — it
is the mean of the errors being corrected.

(The expanding row's +0.18 correlation is the one figure here that could be
mistaken for a finding. It is not the model's: the correction varies by pair,
so that is the correlation of a model-plus-error-history composite on a
different sample of 136, still at R² −0.02.)

### The ceiling on all of it

Realised Waha over the 26 scored months has a standard deviation of
**$1.98**. A forecast that knew the window's own mean and nothing else would
therefore score about **0.8 × sd ≈ $1.58** in MAE — and the realised mean
absolute deviation about that mean is **$1.45** on these months.

**The model's $2.26 is 1.43× that level, not at it and not beneath it.** On
25 months this paragraph could say the model was "roughly at" the
unconditional ceiling; on 56 it is 43% above a forecast that knows only the
window's mean, which is the same fact the flat-line control states more
sharply, since a constant *is* a forecast that knows only a level. So what
the measurement shows is that the model comes in **over** three naive rules a
trader could have run, over a flat line, and over an idealised unconditional
forecast of the same window, on 26 delivery months, while carrying almost no
information about the outcomes.

### Twenty-six delivery months, heavily overlapping

The 141 pairs are **26 delivery months**, not 141 observations. A month is
scored once per horizon that reaches it, and **21 of the 26 are scored by
six different origins**. The per-horizon rows are non-overlapping within
themselves, which is why they are reported first and with their own `n`; the
pooled row states its effective sample size as 26.

This project has the scar already. 108 origin-horizon pairs were once treated
as 108 independent observations when they were 18 delivery months at 6
overlapping horizons, and that inflated a t-statistic to −2.06 while no
single horizon reached significance on its own. The same mistake here would
turn 26 months into 141, and the inflation factor is larger now, not smaller.

Concretely: **the six largest absolute errors in the whole set are the single
month 2026-04 seen from six different origins** — $7.96, $7.90, $7.63, $7.58,
$7.47 and $7.40, every one of them the same −$5.711 print missed from a
different distance. They are one failure, not six.

### Where it misses

All **49** misses have the model pricing a month *above* what printed — 49 of
49, not a majority but the whole set — and across all 141 pairs the model is
above the print at **127**. The misses are no longer confined to the earliest
origins, which is what 25 months suggested; they are spread across the window
and concentrated on months rather than on origins. The most-missed delivery
months are **2025-03, 2026-03 and 2026-04, each missed at all six horizons
that reach them**, then 2024-11 at five of five and 2024-10 at four of four.
Every one of those months is missed by every origin that forecasts it.

**2026-04 is missed by every one of the six origins that forecast it, at
every horizon from 1 to 6.** Even one month out the model's whole 90% band
sat well above the realised **−$5.711**, which it prices at +$1.69. The
deepest months in the panel — 2026-04 at −$5.711, 2026-03 at −$3.304,
2026-05 at −$3.287 — are where the misses live, and they are the months a
risk model would most want this component to have got right.

2025-03 is the instructive addition, because it is not a deep month: it
printed **+$0.078** at 76.0% utilisation, and the model missed it at all six
horizons by pricing it high anyway. The failure is not confined to the
tail. The model prices a level around +$2.18 and misses *high* even on a
month that printed near zero, which is what a near-constant forecast with a
$2.09 bias does to anything below its own level.

### Where it does fit, it is still not one model

| training months | trained through | release | slope | `summer_coef` | half-binding |
|---:|---|---|---:|---:|---:|
| 30 | 2024-06 | `jun24` | +23.85 | −0.59 | 91.3% |
| 36 | 2024-12 | `dec24` | +30.90 | **+0.51** | 86.7% |
| 44 | 2025-08 | `aug25` | **+23.36** | **+0.23** | 92.6% |
| 53 | 2026-05 | `may26` | **+45.29** | −1.02 | 81.0% |
| 55 | 2026-07 | `jul26` | +41.04 | −1.39 | 81.7% |

The utilisation slope swings **1.94×** across the 26 origins, from +23.36 to
+45.29. That is a narrower spread than the 4.7× the 25-month panel showed,
which is the one place where the longer panel makes the component look more
stable rather than less — and the stability is in the slope only.

The **summer coefficient is positive at 18 of the 26 origins** — summer
making binding *more* likely, the reverse of the mechanism the term exists
for. It is negative at the two earliest origins, positive through the
eighteen that follow, and turns reliably negative only from the `feb26`
release onward, once the 2026 summer months enter the training window. On 25
months that sign error was one origin out of eleven and could be written off
as the
shortest window's problem. It is now the **majority of the sample**, and the
honest reading is that the season term's sign is not identified until very
late in this panel. Every number in `summary.json`'s `fitted_parameters`
should be read with that beside it.

The old write-up reported four refusals from training sizes of 10 to 13
months, where the fitted slope came out negative and `congestion.fit`'s sign
guard raised. **On 56 months `congestion.fit` serves all 42 candidate
windows, so the sign guard refuses nothing.** The behaviour is still there
and still tested; what bounds the sample now is the archive rather than the
fit, and the 16 refusals the shipped run does record all carry the STEO
vintage's message instead of the guard's. A refused window is still refused
before a path is drawn.

### What this measurement is not

**It is not seed-noise-free, and it is slightly noisier than the 25-month
version was.** Re-measured across seeds 1, 7 and 42 at 8,000 paths and seed 7
at 40,000, the **direction count is identical at 69 of 141 every time**, and
the coverage count moves by a single month — 91 or 92 of 141, 0.645 or 0.653,
failing the 0.70 bar either way. The pooled MAE runs **$2.2365 to $2.2587**,
the correlation **+0.130 to +0.149** and the R² **−1.046 to −1.071**. That
residual is a consequence of the common random numbers, which remove the
noise *between* pairs (what makes the per-horizon comparison clean) and leave
a common component in the level. **No ranking in this section rests on a
margin that small**: the nearest baseline, the expanding mean at $2.19, is
seven cents clear of the model's noisiest reading and the gap is in the same
direction at every seed.

**The training utilisation is still the current vintage.** The *input* to
every forecast is now point-in-time, but `congestion.fit` and
`price.fit_basis` still see `monthly_panel()`'s utilisation for the months
*before* the origin — the nov26 release's estimate of that history rather
than what was on the screen at the time. An estimate of the past leaks far
less than a forecast taken from the future, and it is still a leak, and it is
a larger one than before simply because there are now 26 origins carrying it.
Removing it needs each origin's own release read for its own training months:
26 releases × up to 55 months of vintaged history this component does not
assemble.

**The magnitude comparison is not a clean test of the basis model.** Every
pair simulates against a flat $3.00 Henry Hub while persistence and the
seasonal naive inherit whatever Henry Hub actually did, so part of the $2.26
is Henry Hub's own movement over 2024-07 to 2026-08 rather than this
component's error. That cuts **against** the model's current standing as well
as for it, and it is worth stating in that direction: some of the margin by
which the benchmarks now beat it may be Henry Hub rather than the basis.
Netting it out needs the monthly Henry Hub history `price.py` says this repo
does not have. It is not netted out, and $2.26 is reported as it stands.

`validated` stays **false**. Nothing here changes that call, and the holdout
is now a far stronger case for it than it was: on 25 months the holdout said
"no correlation but a favourable error table", and on 56 it says "no
correlation and an unfavourable error table against every benchmark". Both
blocks ship in `summary.json`, side by side, because the comparison is the
finding; the CLI prints both for the same reason.

## What this component is still good for

Three things, none of them a forecast of the Waha basis, and none of them
inflated past what was measured.

**1. A measured capacity and shut-in floor.** Takeaway capacity comes from
the survey, not from a fit. GOR is **4.4872 Mcf/bbl** observed from STEO's
own Permian crude and marketed gas series, and at the stated $60/bbl wellhead
netback that puts the shut-in floor at **−$12.8944/MMBtu**. That is an
*economic* bound on how far a logit extrapolated past its **82.5%** observed
non-summer support may be believed, which price history cannot supply past
its own range. It is also an **unexercised** guard: nothing in the shipped
run is clipped by it, and the deepest reading of a slope fitted on the
observed range reaches −$8.16 at 100% utilisation, so the floor is not
holding an impossible number up. The gap between the deepest honest
extrapolation and the floor is now **$4.73**, where the 25-month panel left
only $1.10 of it.
The arithmetic is checkable and the inputs are published; the number is not a
model output.

**2. An uncertainty band of roughly the right width, in sample.** 0.89 of
months fall inside a **nominally 0.90** band in sample — close to nominal,
and that closeness is calibration on the months it was fitted on. Out of
sample it is **0.65**, which **fails** the 0.70 bar. So the band is too
narrow at its nominal level once it has to predict, and the honest summary is
that its in-sample width is about right and its out-of-sample width is not.
It is well clear of the **17/56 = 0.30** a fan shrunk to a quarter of the
residual spread scores, and clear of the independent-day fan's 39/56 — the
failure this component was rebuilt to fix — though by 11 months rather than
the 14-point chasm the 25-month panel reported. Use it as a spread of
plausible outcomes, not as a 90% interval, and read the width caveats in
*Known limits* 1 and 2 — it stops widening above 93.0% utilisation. The tail
bound is real and is published per month: **−$8.7112** on the basis,
forward-independent.

**3. An honest gate.** The backtest reports the statistics that make its own
headline unreadable as skill — the correlation beside every MAE, the RMSE
skill against all three baselines, the flat-line control, the debias table —
and it reports the in-sample and out-of-sample figures side by side in one
file. It also now re-scores its own controls on every run instead of quoting
the panel they were first measured on, which is what caught the seasonless-`q`
reversal rather than letting this README keep asserting it. That is the only
reason the overstatements corrected above were catchable at all, and it is
the part of this component most worth copying.

**What it is not good for** is a directional or level view on Waha at any
horizon from one to six months. The predictions do not move with the
outcomes.

## Known limits

Each was measured. None is softened.

**1. The fan stops widening above 93.0% utilisation, and not below it.**
p05–p95 is **$6.2573** at 93.0%, 94% and 100% alike. The mechanism: `q` is
capped at 0.98, above 93.0% off-summer `q` returns exactly `Q_MAX`, and
`simulate` is therefore fed an identical input — so equality up there is
input identity rather than a finding. About 67% of draws land on one of the
56 residual atoms, the p95 sits on one of them and the p05 does not.

**The clause this limit used to carry — that the band is frozen from 87% up —
is withdrawn.** On the 56-residual pool the band still reads utilisation
through that range: **$7.38 at 87.0%, $6.80 at 88.0%, $6.49 at 88.5%**, which
moves by far more than the collapse tolerance. The genuine granularity freeze,
where `q` still *moves* and the band does not, is now a narrow plateau at
**90.75–91.75%** — `q` runs 0.9551 to 0.9686 and the width is $6.0151
throughout, because both edges land inside the same residual atom and stay
there. That is a much smaller defect than the one this entry described, and
it moved because the residual pool more than doubled.

The caveat on the band rows is triggered on the **measured band width**
against the measured width of a fully bound month, never on `q >= Q_MAX`.
Triggering on the cap fired in the inverse of the regime the caveat exists
for, and the 25-month run showed the cost: five of seven published months
shipped an identical p05–p95 with no note while only the single month at the
cap carried it. The note quotes the width it measured instead of a hard-coded
figure, because that width is a property of the residual pool (the gap
between its largest atom and its second-smallest) and goes stale the moment
the panel grows a month — which, between the 25-month panel and this one, is
exactly what happened to the old "$3.82". The real fix is propagating
regression-coefficient uncertainty into the draw, which is out of scope here.

**2. The named scenarios collapse once utilisation saturates — which on this
fit is above 93.0%, not 87%.** Up there the measured spread between `warm`,
`cold`, `high_production` and `low_production` is **exactly $0.0000**: two
utilisations five points apart price identically, because all five paths
return the same capped `q`, so the five fans are one distribution and the
five published numbers are one number. **On this run none of the six
published months has collapsed** — the spread between the lowest and highest
of the five utilisation paths runs **$0.3760 in 2027-05** at 87.7% base
utilisation to **$2.7741 in 2027-01** at 85.2% — but the forecast does cross
the cap in at least one scenario, topping out at **97.0%**. The
slip-versus-land distinction survives wherever the LAND case sits below the
cap. The rows affected say so in `method` rather than leaving it to be
rediscovered.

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
Hub.** No path's basis can print worse than **−$8.7112** — `intercept +
slope` at a share of 1.00, plus the worst of the 56 residuals — because
fifty-six residual atoms cannot produce a fifty-seventh. That is the
forward-independent invariant, and it is what a tail metric should be
provisioned against. It is **$0.18 shallower** than the 25-month bound of
−$8.8952, which is the direction a bound moves when the residual pool grows
without adding a worse atom.

The **outright** bound is that number plus whatever Henry Hub is quoted at.
So the −$5.71 it reaches at the $3.00 reference the panel's basis was taken
against is not a constant: the shipped run prints **−$6.245 in 2027-04**,
where the forward is **$2.466**. This component once published "the tail
cannot print worse than −$5.90, to the cent" unconditionally, in the README
and inside `summary.json`, while its own `waha_price_paths.csv` falsified it.
`summary.json` now carries `tail_bound_basis_usd_mmbtu` and a
`tail_bound_usd_mmbtu` per delivery month. The shut-in clip holds none of
this up — it could only bite below a −$4.18 forward.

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
identified over — is **82.5%** (86.4% in a summer month that printed **no**
negative day at all). The live forecast runs **87.9% in the base case** and
**83.2–97.0% across the five utilisation paths**, so the slope the whole fan
rests on is read as much as **14.5 points of utilisation beyond anything it
was identified on**, and all six published months sit above the observed top
in at least one scenario. The only thing bounding the extrapolation is the
economic floor, not the price history.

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
in-sample.** Out of sample, over 141 pairs and **26 delivery months**
(2024-07..2026-08): corr(predicted, realised) **+0.14**, positive at all six
horizons and negligible at all six (+0.16, +0.02, +0.19, +0.39, +0.37,
+0.11); R² **−1.07**; RMSE **$2.91** against a realised sd of **$2.03**;
sd(predicted) **$0.56**, and $0.23 at six months out. **The pooled MAE of
$2.26 now comes in OVER all three naive rules** ($1.91 persistence, $1.86
same month last year, $2.19 expanding mean), and over a flat line at +$2.18
that scores $2.17. **On RMSE it loses to all three** — $2.91 against $2.50,
$2.44 and $2.88 — and to the expanding mean at five of six horizons. It is
biased **+$2.09**, pricing these months at +$2.18 where they averaged +$0.10,
and all 49 coverage misses point that way. Coverage is **0.65**, failing the
same 0.70 bar that 50/56 = 0.89 clears in sample — and the in-sample figure
is calibration, not prediction. The slope swings 1.94× across the 26 origins
and the summer coefficient has the wrong sign at 18 of them. **Three earlier
versions of this entry are withdrawn by number:** 6/11 = 0.55 and "$2.30
against $1.76", measured on a look-ahead input at one horizon; the claim that
$2.34 "beats all three naive rules", which was published with no correlation
beside it; and the corrected 25-month figures themselves — $2.34 against
$3.23, $2.78 and $2.51 at corr +0.06 and R² −0.41 — which were honestly
measured on a panel too short to carry them. See *The gate is in-sample*
above and the `out_of_sample` block in `summary.json`.

## The one month nothing here explains

**2024-11 printed 44.4% negative days at 74.2% utilisation**, where the
fitted curve expects **4.3%** — **ten times** its own expectation, where the
25-month fit made it five times. No hypothesis has been tested and nothing in
this model accounts for it.

**It is now one of the six in-sample coverage misses, where on 25 months it
sat inside the band.** That is the band getting the right answer for a
reason that is no comfort: the month did not change, the pool it is scored
against did. Out of sample it is missed by **all five** of the origins that
reach it. `coverage` emits one row per month carrying the model's `q`
beside the realised share precisely so that this month stays visible rather
than being averaged into a headline share. A gate that hides its worst case
is worse than one that fails.

(The plan quotes 0.5% for this month. That figure reproduces for neither
season on this panel — 4.3% off-summer, 0.83% summer — and 0.5% was the
summer-flagged value. November is not summer.)

## Layout

| file | what it does |
|---|---|
| `src/floor.py` | GOR from STEO crude + marketed gas; the shut-in floor in $/MMBtu; the `crude_mbd` units check |
| `src/congestion.py` | the 56-month panel (2022-01..2026-08), and `q(u, summer)` — the fitted congestion-frequency curve |
| `src/dispersion.py` | the overdispersed month-level share draw; serves a saturated `q` as the constant it is |
| `src/price.py` | basis given share, the Henry Hub leg, the residual bootstrap, the floor clip, `simulate` |
| `src/publish.py` | the nine scenarios, contract rows, the paths file, `monte_carlo.png`, `regime`, `summary.json` |
| `src/backtest.py` | the gate: in-sample coverage and sign accuracy, the expanding-window holdout, and the controls that say what each of them can and cannot distinguish |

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
