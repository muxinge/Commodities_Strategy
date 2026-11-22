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
anything, for a reason that was measured rather than suspected. Read *Why
`validated` is false* before using any number here.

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

Two consequences. The worst print ever observed, **−$9.52**, sits *above* the
floor — which is why it happened with no production stopping. And a basis
slope fitted on the observed range extrapolates to **−$18.01** at 94.5%
utilisation, which is below the floor and therefore impossible; the
simulation clips there, and a test checks that no path at any utilisation
including u = 1.00 prints below it.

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
| the first attempt's $1.30-wide fan | 13/25 — fails |

A statistic that ranks a rejected model *above* the shipped one cannot
validate the shipped one. **Coverage rewards vagueness**: the seasonless
curve is flat (half-binding at 105% utilisation), which puts every month at a
middling `q` where the U-shaped share draw opens the band at both ends, and a
model that says anything could happen is never caught out. What the gate does
establish is a floor against a catastrophically narrow fan — the $1.30 band
does fail it — and that is the only thing it should ever be read as.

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
itself. For the ten months where `q` is essentially zero that is literal: the
fan collapses to the residual sample shifted by the intercept, and
containment reduces to whether that month's residual is an extreme order
statistic of the sample it belongs to. There is no holdout, and on 25 months
there is no honest way to build one: a 5-month holdout scores the band on
five draws, where binomial noise alone is ±20 points.

Every fitted parameter is listed in `summary.json`, with the constants that
were *chosen* beside them so the budget cannot be met by relabelling:

| | count |
|---|---:|
| `q`: intercept, slope, summer term | 3 |
| overdispersion | 1 |
| basis: intercept, slope | 2 |
| the 25-atom residual pool, counted as one by convention | 1 |
| **total, on 25 observations** | **7** |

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

**3. The tail cannot print worse than −$5.90**, the worst month ever
observed, to the cent. Twenty-five residual atoms cannot produce a
twenty-sixth. The risk model consumes this fan for tail metrics, so it is
being told rather than left to find out.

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
| `src/backtest.py` | the gate: coverage and sign accuracy, and what neither can distinguish |

One command produces everything that ships:

```bash
.venv/bin/python src/publish.py --out runs/forecast \
    --source-vintage 2026-11-11 --today 2026-11-21
```

It writes `waha_price.csv` (the contract rows, validated on the way out),
`waha_price_paths.csv` (one row per path per month, in the column names
`pricing/pricing-output-fixture` uses), `monte_carlo.png` and
`summary.json`, and prints the coverage result beside `validated=False`.
`--paths` and `--seed` default to 20,000 and 7.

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
write_summary("runs/summary.json", panel, qfit, basisfit, util_by_scenario,
              rng=np.random.default_rng(7), today=today,
              source_vintage=source_vintage)
```

```bash
.venv/bin/python -m pytest tests/ -q
```

`source_vintage` is the date the **inputs** were observed, never the run
date: `contract.require_fresh` reads that field and nothing else, so a run
date there makes a six-month-old input report as same-day fresh. Both
`to_contract` and `write_summary` refuse a vintage later than the run date,
because the way this goes wrong is the two arguments arriving in the wrong
order.

`write_summary` runs the gate itself rather than accepting a coverage dict,
so a summary cannot publish a result measured on months the model was never
scored against.
