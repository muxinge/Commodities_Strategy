# waha_netback

Prices Waha as the **dual of a gas disposal problem**, and publishes
`WahaPrice` and `WahaBasis` in **$/MMBtu** over the shared contract's 21
periods. This is the live price component, and the one `trading/` consumes.
`waha_price`, the component it replaced, was retired in this cleanup and now
lives at `bin/pricing/waha_price/`.

Permian associated gas arrives because somebody is drilling for oil; it is a
by-product whose production cost is sunk in the oil well, and it keeps
arriving whether or not anyone wants it. So the question is never how much to
produce — it is where to put what arrived, and what the last Mcf earns.

**This is not a merit order and the code says so everywhere.** A merit order
ranks generators by the marginal cost of making the next unit, and the
cheapest generator's cost is a floor under the price. Nothing here is a cost
of production. The routes are ranked by the **economic profit a producer
derives from disposal** — what the gas is worth at each destination after the
tariff to reach it, against what it costs to flare it or to stop producing
the oil. That is why this framing can produce a negative price at all, and
why the power component's genuine merit order is a different object that
shares no vocabulary with this one.

**`validated: false`, and the verdict is "wrong shape, not wrong idea."** The
optimisation contributes nothing: its dual equals
`gulf_coast_price − fitted_spread` in **39 of 39 months**, to machine
precision. MAE **$1.091** against the quoted Waha forward's **$0.805** and
persistence's **$0.830**. Read *Design decisions* before using a number.

**It also has no CLI.** See *Running it* — this is the first thing a reader
hits.

## What this is

| Path | What |
| --- | --- |
| `src/curves.py` | The Bloomberg forward drops: HSC and Katy basis, El Paso San Juan, NYMEX Henry Hub outrights, the Waha basis contract |
| `src/stack.py` | The disposal stack: five routes, their capacities and their netbacks |
| `src/floor.py` | The GOR-derived shut-in floor — oil netback ÷ gas-oil ratio |
| `src/congestion.py` | Utilisation → congestion mapping |
| `src/lp.py` | The disposal LP and `greedy_dual`, the dual that is the price |
| `src/publish.py` | `run(out, today, source_vintage)`: solves every scenario from its own quantities and writes the contract, the scenarios file, the chart and `summary.json`. **No `__main__`, no argparse** |
| `src/compare.py` | Targets, metrics, `netback_history`, `band_backtest` |
| `model/disposal.mod` | The AMPL disposal model |
| `runs/forecast/` | **Committed**, despite the repo's `runs/` ignore rule, because `dashboard/build.py` reads it to rebuild `index.html` |

`floor.py` and `congestion.py` lived in `pricing/waha_price/src/` and were
loaded across the component boundary. **They moved into this `src/` in this
cleanup**, since this component is their only consumer.

### The routes

Capacities are the **2026-11 anchor**, measured off the NAGF `Origin_Dest`
survey over 23 complete days. They are not constants:
`net_exports.capacity.monthly()` is a step series — 21.134 Bcf/d total in 2022
rising to 25.254 by 2026 — and every documented addition is a Gulf Coast leg
(GCX 2019 and 2026, PHP 2021 and 2023, Whistler 2021 and 2023, Matterhorn
2024), so the whole difference from the anchor is allocated there. An earlier
version pinned the anchor for every month and priced 2022 against four Bcf/d
of pipe that had not been built.

| route | Bcf/d (2026-11) | destination | netback basis |
|---|---:|---|---|
| gulf_coast | 9.570 | HSC / Katy | observed price, **inferred** transport |
| desert_southwest | 3.399 | El Paso San Juan | observed price, **measured** FERC tariff |
| residual | 12.285 | none | **fitted** spread to the Gulf Coast |
| flare | 0.323 | none | observed cost range, averaged |
| shut_in | unbounded | none | oil netback at NRI, **at that day's oil price** |

## Running it

**There is no CLI, and that is a real gap.** `src/publish.py` exposes
`run(out, today, source_vintage)` and has no `__main__` block, no argparse and
no console entry point. Its **only caller is its own test**,
`tests/test_publish.py`. Every other component in `pricing/` has a runnable
script; this one does not.

So a run is a library call. Two directories have to be on `PYTHONPATH` — this
component's own `src/`, because its modules import each other by bare name,
and `pricing/`, because the shared layer does the same. That is exactly what
`tests/test_publish.py` does at import time. From the repo root:

```bash
PYTHONPATH="$PWD/pricing/waha_netback/src:$PWD/pricing" .venv/bin/python -c "
import datetime, publish
publish.run(out='pricing/waha_netback/runs/forecast',
            today=datetime.date.today(),
            source_vintage=datetime.date(2026, 11, 20))
"
```

Without both paths the import fails with
`ModuleNotFoundError: No module named 'contract'`, from
`pricing/balance.py`.

`source_vintage` is the Bloomberg drop's own as-of date, **not** the run date,
for the same reason `net_exports` insists on it: `contract.require_fresh`
reads that field.

Mind the output directory. `runs/forecast/` is one of the few generated
directories in this repo that is committed, because the dashboard reads it, so
a run there changes tracked files. Point `out` elsewhere if that is not what
you want, and rebuild the dashboard afterwards if it is:

```bash
.venv/bin/python dashboard/build.py
```

## Testing it

```bash
.venv/bin/python -m pytest pricing/waha_netback/tests -q     # 93 passed
```

**About 3.5 minutes — the slowest suite in the repo.** It solves the LP
repeatedly and reconstructs the 39-month backtest. No network and no
credentials: it runs off the committed Bloomberg drops under repo-root
[`data/`](../../data/) — `ngz`, `fbwam`, `fbhsm`, `fbsjm` and
`bwahm+midland+aguaDulce+soCalBorder`, reached as `curves.DATA / "<name>"`.
They sat in `pricing/market_data/` until 2026-11-24 and moved to the root
because `trading/pricing_bridge.py` reads `ngz` too.

`tests/test_solver.py` is the one artefact proving this environment can return
a dual. If it fails, the HiGHS solver modules are missing — see *Dependencies*.

## Design decisions

### The result, stated before the method

**The model does not work, and the reason is precisely identified.**

**The optimisation contributes exactly nothing.** The dual equals
`gulf_coast_price − fitted_spread` in **39 of 39** months, to machine
precision — not approximately, identically. Egress runs 12.95–18.78 Bcf/d and
never exhausts a route. What the model measures is **Waha ≈ Gulf Coast price −
$0.53**: a basis identity with one fitted constant. The destination price
*alone* — no spread, no LP — correlates **+0.883** over the long window
against the full model's +0.877.

**And the market's own Waha forward beats it on every metric.** The Waha basis
contract publishes a forward for the same delivery month, settling at the same
moment as the input the model reads, available to anyone. Over the 39 months
this component can price on its own, 2022-02 → 2025-04:

| | MAE | corr | R² |
|---|---:|---:|---:|
| **Waha forward (read off a screen)** | **0.805** | **+0.904** | **+0.787** |
| persistence (last month realised) | 0.830 | +0.894 | +0.784 |
| HSC − fitted spread | 1.091 | +0.877 | +0.653 |
| netback model (the LP dual) | 1.091 | +0.877 | +0.653 |
| HSC alone | 1.393 | +0.883 | +0.462 |

Rows three and four are identical because the LP adds nothing. So the model is
not merely unskilful against naive benchmarks — **it is beaten by the quoted
price of the very thing it is predicting**, free and available at the same
time.

**The published band contains the realised monthly mean in 5 of 39 months.**
`compare.band_backtest` measures it.

### Where the backtest chart's apparent skill comes from

`runs/forecast/netback.png` shows the model tracking $6–$8 through 2022 and it
looks like skill. It is not. **There is no temporal look-ahead in the price
inputs** — both legs of the Gulf Coast price, the Inside FERC HSC basis and
the NYMEX Henry Hub contract, take their last print 3 to 6 days *before* the
delivery month begins, and
`test_the_destination_price_is_known_before_the_month_begins` pins that. The
problem is different and worse: Henry Hub was $6–$9 in 2022, so Houston Ship
Channel was, so the model prints it minus the fitted spread.

| month | HSC settle | spread | model | Waha forward | realised |
|---|---:|---:|---:|---:|---:|
| 2022-06 | 8.781 | 0.237 | 8.544 | 8.185 | 7.093 |
| 2022-08 | 8.388 | 0.237 | 8.151 | 7.748 | 7.678 |
| 2022-09 | 8.730 | 0.385 | 8.345 | 7.928 | 5.472 |

**The model carries no view on the level at all. The level is an input it
copies.**

Its long-window R² is also a window effect. Over those 39 months it scores
MAE $1.091 and **R² +0.653**, and that window spans 2022's high prices through
2024's collapse, so anything tracking the level scores well on it. On a
shorter window with far less level variation the same model scored **R²
−0.484**.

#### The one real look-ahead, and why it is inert

The balance inputs — pipeline supply, local demand and net storage for the
month being priced — **are** realised values at the latest vintage, which nobody knows
until after the month ends. That is genuine look-ahead and it is declared here
rather than buried. It changes nothing, for an unflattering reason: the dual
is the residual rung's netback in every month but one, so moving how much gas
has to leave by a whole Bcf/d in either direction leaves the published price
identical. **The only input that could have leaked is the only input that does
not affect the answer.**

### On the choice of target

The settlement index is what the basis *contract* settles against, and an
earlier version of this README headlined it. That was the wrong target for
this question: the index validates a **tradeable signal**, while the monthly
mean asks whether a model is accurate at the thing it estimates, and this
model estimates the mean. `compare.targets` offers the settlement index where
it exists, a bidweek proxy everywhere (the last five business days of the
prior month off the daily series — internally consistent, needs no Henry Hub,
corroborates the index at corr 0.936 with a median difference of $0.34), and
mean-of-daily beside both. Calendar-day weighting, where weekends carry
Friday's print because gas flows at the weekend, moves the target by +$0.034
on average and up to **$0.59** in January months. It is reported as a
sensitivity rather than chosen silently.

**The head-to-head against `waha_price` is gone, not merely stale.**
`compare.head_to_head()` and `compare.baseline_out_of_sample()` were removed
when that component was retired, along with the ten tests that pinned the two
models to identical months and targets, because a head-to-head against a
deleted model measures nothing. Earlier versions of this README presented that
table as live output of `compare.head_to_head()`; **that function no longer
exists.** The comparison that still matters — this model against the Waha
forward a trader can read off a screen — is the table above.

### What is worth keeping

How much gas has to leave the basin correlates **−0.32** with Waha's discount
to the Gulf Coast over the 39-month window — correctly signed and far from
nil, though weaker than the −0.54 measured against the settlement index.

An earlier version of this README also claimed the errors concentrate in the
tight months, where capacity would have had to bind. **That is withdrawn:** on
the headline target the five worst months average 15.82 Bcf/d of egress
against 16.13 overall. The structural finding does not rest on it — the
rung-only comparison and the zero-width fan each show it directly — but the
error pattern does not independently corroborate it.

The five-route step-function LP cannot use the quantity signal, because the
dual is piecewise constant and egress never leaves one step. The same fact
shows up on the forward side as a **fan of exactly zero width**: all nine
published scenarios span 21.0–23.1 Bcf/d, all land inside the residual route's
12.285 Bcf/d step, and all publish the identical price. 2025-04, the tightest
month in the sample at 18.78 Bcf/d, printed −$0.86 where the model says
+$2.87.

So: **wrong shape, not wrong idea.** A disposal framing that could use the
quantity signal needs either finer routes or a distribution over capacity.
Both are modelling decisions nobody has authorised, and neither is in this
component.

### Limits, in the order they matter

1. **The fan has zero width.** See above. Nine identical numbers.
2. **The residual route is 49% of takeaway and its netback is fitted.**
   Mexico settles against Waha itself so carries no independent information,
   and NAGF reports Other Intrastate's destination as `***Unspecified***`. It
   is a *spread* to the Gulf Coast price, not a level: an absolute level
   fitted over 2022–2026 and applied to a 2027 forward would be a
   four-year-old dollar figure in a market whose Henry Hub halved.
3. **The capacity boundary that sets the price is uncertain by more than the
   distance being measured to it.** The nine-scenario band is zero because all
   nine quantities land inside one 12.285 Bcf/d step, and the gap from the
   highest scenario to the next boundary is 0.75–2.17 Bcf/d. But
   `KNOWN_UNMODELLED` carries **4.7 Bcf/d** of documented additions with
   in-service dates inside the forecast window — Blackcomb 2.5 (2026-12), Hugh
   Brinson 1.5 (2026-12) and 0.7 (2027-03) — all excluded for low confidence.
   The uncertainty in *where the boundary is* is more than twice the distance
   to it, so whether a band is reachable cannot be settled from here.

   Relatedly, `capacity._check_survey` refuses the series once a documented
   addition comes due, and this component **does not pin it on the forward
   path**. It will go red from 2026-12 until the anchor is re-measured from a
   fresh NAGF drop. The backtest pins to 2026-11-21 because it is a historical
   reconstruction. That asymmetry is deliberate: on the forward, the boundary
   sets the published price.
4. **Henry Hub's monthly contracts have a 25-month hole**, 2025-05 through
   2027-05. Every destination here is quoted as a basis to Henry Hub, so those
   months cannot be priced from settles at all. EIA's keyless series was
   tested as a substitute and **rejected**: over the 40 overlapping months
   NYMEX settle minus EIA monthly spot is mean +$0.13, sd $0.67, max $1.58,
   because the NYMEX contract settles the month *before* delivery and is a
   forward while EIA's is the realised average. Closing it is one pull:
   `NG{K,M,N,Q,U,V,X,Z}25`, `NG{F..Z}26`, `NG{F..K}27 COMB Comdty`.
5. **Maintenance reaches 19% of takeaway** — 4.9 of 25.254 Bcf/d, from EPNG
   notices and Transwestern's planned-service-outage CSV. The 9.570 Bcf/d Gulf
   Coast swing route publishes nothing: Whistler and Matterhorn post no
   notices, GCX and PHP post empty pages. Maintenance therefore cannot be
   shown to explain the spring gap.
6. **Gulf Coast transport is a declared proxy.** Those are intrastate Texas
   lines whose rates are confidentially negotiated. El Paso's measured
   long-haul usage and fuel stands in as a lower bound. It is nearly
   inconsequential — the Gulf Coast netback only sets the dual below 12.969
   Bcf/d of egress, and no observed month is close — and a guard fires if that
   stops being true.
7. **The flare ceiling is a revealed lower bound**, the largest month ever
   reported to the RRC. Rule 32's legal limit is granted per permit and is not
   published.
8. **`observed_burn_scale` is one scalar fitted on 2025** against EIA-923 and
   applied to every period; `pricing/balance_history.py` names it. R/C/I and
   field use always read the latest EIA vintage.
9. **`DRY_FACTOR = 0.763` is not a measured wet-to-dry shrink**, and this
   component's `must_leave` scales directly with it — through both of its
   supply terms, since field use is deducted from marketed production before
   the shrink. `pricing/supply/fetch.py`
   declares the problem: its numerator is EIA's "shale and tight formations
   within the Permian Basin" while its denominator is the geographic Permian
   region. Checked against the repo's own committed STEO extract, that ratio
   reproduces the shale share — `shale_gas_bcfd / marketed_gas_bcfd` averages
   0.7716 over 45 months — so the constant measures a footprint, not a
   processing loss. A national cross-check says the same: 0.763 implies the
   Permian accounts for 61.6% of the entire US NGL extraction loss while
   producing 23.9% of US marketed gas, an implied intensity 2.57x the national
   average. A defensible factor is nearer 0.82-0.86, which would raise
   `must_leave` by 1.3-2.3 Bcf/d on the observed panel and take the tightest
   observed month's utilisation from 0.874 to between 0.94 and 0.99 — i.e.
   capacity would start binding, changing this model's central claim. On the
   forward months the ceiling is tighter still: 0.855 puts 2026-12 egress
   exactly on the 25.254 Bcf/d of measured takeaway capacity.
   `pricing/runs/supply.csv` itself is dry, and this component no longer
   applies any conversion of its own.

10. **Field use is deducted from supply, not counted as demand.** Lease fuel
    burns at the wellhead and plant fuel inside the processing plant, so
    neither is ever pipeline gas, and `must_leave` is
    `pipeline_supply - local_demand - net_storage` where `pipeline_supply` is
    `(marketed - field use) x DRY_FACTOR`. `local_demand` here is pipeline
    deliveries only: R/C/I plus power burn. That ordering matters — field use
    is measured WET at the wellhead and in the plant, so subtracting it from
    the dry series instead would overstate the deduction by
    `field use x (1 - DRY_FACTOR)`, and leaving it out of the identity
    altogether would understate it by `field use x DRY_FACTOR`. The change
    from the previous construction, which carried wet field use as demand
    against dry supply, raised 2026-12 base `must_leave` from 22.209 to
    22.489 Bcf/d and the observed panel's mean utilisation from 0.750 to
    0.760.

## Dependencies

Everything from the root `requirements.txt`; the per-component requirements
file was removed in this cleanup. What this component imports: `pandas`,
`numpy`, `matplotlib` for the charts, and **`amplpy`** for the disposal LP.
The Bloomberg workbooks under repo-root `data/` are read through
`pandas.read_excel`, so `openpyxl` is needed as an engine without being
imported. No `scipy`, and no network client of any kind.

`amplpy` does **not** pull in a solver. `ampl-module-base` and
`ampl-module-highs` are in the root requirements for that reason — they are
the same thing `python -m amplpy.modules install highs` installs, named so the
install is reproducible from one file, and without them
`tests/test_solver.py` fails. The bundled licence is AMPL's free Demo tier: no
registration, maintenance through 2027-01-31.

No network, no API key, no credentials. The Bloomberg drops are committed.
