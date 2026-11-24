# SYNTHETIC pricing-model output

**Everything here is fabricated.** Levels are invented round numbers; no market
print, date or contract appears in any file. Do not cite any number as a
forecast or an observation.

Regenerate: `python ../make_fixture.py --paths 2000 --seed 7`

## What this emulates

The pricing model's output **after the optimisation**: the implied price of gas
at the Permian node, per delivery month, as a distribution. In a cost-minimising
LP that price is the dual of the gas balance constraint — the marginal value of
gas at the node — so here the price is *derived from the balance* rather than
drawn on its own.

| file | what it is |
|---|---|
| `pricing_output_paths.csv` | **the deliverable.** 2,000 paths × 6 delivery months of Henry Hub, Waha basis and Waha outright, in $/MMBtu, with the balance quantities that produced each one |
| `pricing_output_scenarios.csv` | the same forecast on the nine contract scenarios, matching the schema the components emit |
| `net_exports.csv` | the one component that does not exist yet, in the shared contract schema, Bcf/d |
| `pricing_run.json` | run metadata: the congestion curve's parameters, median prices, seed, path count |

A 95% quantile cannot be read off nine scenarios, and four of the nine
(`warm`, `cold`, `high_production`, `low_production`) are directional stress
labels rather than draws. That is why the paths file exists; the scenarios file
is there because it is the shape the rest of the pricing model speaks.

## The chain, so a price move can be explained

```
supply − local demand − net storage       = net exports required
takeaway capacity − net exports required  = headroom
basis widens as headroom closes           (congestion pricing)
waha = henry hub + basis
```

Every one of those intermediate quantities is a column in
`pricing_output_paths.csv`. A risk model can therefore attribute a price move to
a supply surprise, a demand surprise, a storage surprise or a maintenance
outage, instead of treating the price as a black-box random variable.

Basis is a smooth function of headroom —
`basis = −2.80 + 2.35 · sigmoid((headroom − 1.95) / 0.32)`, clipped to
[−4.50, −0.12] — so it stays negative on every path, which is what our own
curve loader requires of real data.

**Seasonality is in local demand, not storage.** Winter heating keeps gas in
basin, so basis *tightens*; the spring demand trough pushes more gas at a fixed
takeaway, so basis *widens*. That is the real Permian pattern, and it is why the
median basis runs −0.78 in January against −1.69 in April.

## What is calibrated against the real panel

Uncertainty grows as the square root of months to delivery, and arrives through
two channels with deliberately different correlation structure:

- **Henry Hub** moves on a near-common factor — it is a national benchmark — so
  its calendar spreads barely move.
- **Storage surprises and pipeline maintenance are month-specific**, and those
  set headroom, so basis decorrelates across the strip and its calendar spreads
  move an order of magnitude more.

| property | generated | measured |
|---|---:|---:|
| basis share of calendar-spread variance | **98.0%** | **98.0%** |
| Waha basis cross-month correlation | 0.36 | ~0.35 |
| Henry Hub cross-month correlation | 0.95 | ~0.97 |
| basis / Henry Hub spread sd ratio | 7.0× | ~9.5× |

That first row is the property a basis-spread risk model lives or dies on. Both
legs have comparable *outright* volatility; the asymmetry is correlation, not
volatility. A fixture that got this wrong would train a model to hedge the wrong
leg.

## Deliberate properties

- Takeaway utilisation runs 91–93%. High utilisation is the realistic state and
  is what makes basis volatile — at low utilisation the congestion curve is flat
  and basis would barely move.
- Takeaway capacity is **not** constant: it carries a month-specific maintenance
  shock, which is the dominant month-specific driver of Waha basis and the thing
  that decorrelates the strip.
- The `bom` row in `net_exports.csv` is filled from the first forward month and
  says so in `method`. The real components have the same limitation.
