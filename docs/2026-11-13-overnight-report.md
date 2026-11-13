# Overnight development report — component modernisation

**Branch:** `component-modernisation` (off `dev` @ `652e48c`)
**Date:** 2026-11-13
**Plan:** `docs/superpowers/plans/2026-11-13-component-modernisation.md`
**Design:** `docs/superpowers/specs/2026-11-13-component-modernisation-design.md`

Everything below is measured unless it says otherwise. Nothing here changes
a modelling choice you reserved — where a decision came up, every option is
implemented and scored, and the numbers are reported for you to pick from.

---

## 1. Read this part first: decisions waiting on you

| # | Decision | Why it can't be made without you |
|---|---|---|
| 1 | **De-bias STEO, or not?** | Measured over 29 vintages, STEO under-projects the Permian by 5.5–8.8% (p05) at horizons 1–6. The band now reflects that; `base` does not. |
| 2 | **Which ERCOT load series drives Far West gas burn?** | The keyless archive and the credentialed API disagree: corr 0.780 in Far West against 0.997 ERCOT-wide. They are different quantities. |
| 3 | **Do you trust Field Use's production regressor?** | Field Use and the regressor correlate **0.992 in levels**. `history.py` builds Field Use *from* production. The MAE gain is circular. |
| 4 | **Residential: keep production or not?** | It flips with the origin convention — dropped over 36 origins, kept over the live 24. 5%-threshold noise. |
| 5 | **Net storage's band is not a band.** | p05 = base = p95 in the near months. The LP is bang-bang at the rate cap. Do not read it as uncertainty. |
| 6 | **Rotate the ERCOT credentials.** | They are out of the source tree but still in git history. Deleting ≠ rotating. |

I deliberately did **not** dig the credentials out of git history to run an
8-year fetch against your ERCOT account while you were asleep. That turned
out not to matter — see §3.

---

## 2. What the work was for, and whether it worked

The four components were built by four people on four horizons for four
geographies with four output shapes. They could not be summed.

**They can now.** Generated from real runs today, not fixtures:

| Component | Periods | Identical period set to Supply |
|---|---:|---|
| Supply | 21 | — |
| Residential | 21 | yes |
| Commercial | 21 | yes |
| Industrial | 21 | yes |
| FieldUse | 21 | yes |
| NetStorage | 21 | yes |

One balance-of-month + 6 months + 14 days, all in Bcf/d, all nine
scenarios, one validator. `pricing/balance.py` assembles them and names
anything missing rather than letting a dropped component silently inflate
the implied-exports residual.

---

## 3. The three findings that changed what's possible

### ERCOT load is public and keyless, back to 2016

`https://www.ercot.com/gridinfo/load/load_hist` publishes hourly load by
weather zone as a per-year workbook. No key, no account.
`pricing/demand/power/native_load.py` fetches it: **68,663 hours,
2019-01-01 → 2026-10-31**, 9.9 s cold, 8.3 MB cached.

Far West mean load, straight from the archive:

| 2019 | 2021 | 2023 | 2025 | 2026 (to Oct) |
|---:|---:|---:|---:|---:|
| 3,436 MW | 4,042 MW | 5,720 MW | 7,478 MW | 7,640 MW |

Up 122% since 2019 — Permian electrification, visible in one table.

**But it is not interchangeable with the credentialed API series**, which
the agent's first draft claimed. I cross-checked against the committed 2025
API extract:

| Series | corr | API mean | archive mean |
|---|---:|---:|---:|
| `ercot_total_mw` | 0.997 | 56,449 | 55,743 |
| `west_mw` | 0.844 | 1,443 | 1,384 |
| `far_west_mw` | **0.780** | 7,606 | 7,478 |

The Far West hourly difference has sd **299 MW** against the series' own sd
of 419–469 MW — the disagreement is two thirds the size of the variation
being modelled — and it is seasonal (API +200..+300 MW Nov–Apr, −40..−70 MW
Jul–Aug). That pattern fits behind-the-meter oilfield generation, which is
large in the Permian and small ERCOT-wide, but the repo has not confirmed
the mechanism.

**Consequence:** fit and backtest on one series end to end. Splicing puts a
regime break at the join and yields a healthy-looking backtest attached to a
wrong forecast.

### No EIA API key is needed anywhere any more

- STEO comes from the public archive workbooks
  (`steo/archives/{mon}{yy}_base.xlsx`).
- Every state gas series comes from the dnav workbooks
  (`dnav/ng/hist_xls/{SERIES}m.xls`) — `pricing/eia_series.py`.

The project can now run unattended with **zero API keys**, which was the
stated goal.

### STEO has persistently under-projected the Permian

Measured over 29 prior vintages against the current release's own history:

| horizon | q p05 | q p95 | implied actual vs base | n |
|---:|---:|---:|---|---:|
| 1 | −5.52% | +1.14% | ×0.989 .. ×1.059 | 29 |
| 2 | −6.32% | +2.88% | ×0.972 .. ×1.068 | 28 |
| 3 | −6.42% | +2.28% | ×0.978 .. ×1.069 | 27 |
| 4 | −6.65% | +1.50% | ×0.985 .. ×1.071 | 26 |
| 5 | −7.73% | −0.18% | ×1.002 .. ×1.084 | 25 |
| 6 | −8.84% | +0.19% | ×0.998 .. ×1.097 | 24 |

At horizon 5 the entire band sits above `base`. The spread does **not**
widen monotonically with horizon — reported as measured, not forced.

For your trade this points one way: production likely lands 1–10% above
what STEO says, which means more pressure on takeaway and a weaker basis.

---

## 4. Things that were wrong and are now right

**The supply band pointed backwards.** `revision_error` measures
`q = (projected − actual) / actual`, so the actual is `projected / (1 + q)`.
The code multiplied by `(1 + q)` instead of dividing, and did not mirror the
quantiles. Since `q` is negative at every horizon, that inverted the
inference — the band came out *below* base when the evidence says actuals
land *above* it. No test caught it, because `high_production` and
`low_production` clamp to `base` and hid the sign. There is now a test that
pins the direction.

**Neither `to_contract` was ever called.** Both demand and net-storage had a
contract function nobody invoked, so no contract file was ever written. Both
CLIs now write one.

**`contract.validate` held every component to one band.** Validating a
four-component demand frame as `"Residential"` asserted FieldUse's 4 Bcf/d
fits `(0, 1)`. Each row is now checked against its own component's band.

**Demand claimed its inputs were fresh.** `source_vintage` was the run date.
It is now the last observed month of history.

**Eleven power tests were silently skipping.** The EIA workbook paths were
cwd-relative, so running pytest from the repo root reported "workbook not
present" and skipped all of them — which reads as green. Paths are anchored
to the module; the power suite now runs 45 tests from the root.

**Deleting `supply/data/` would have broken the notebook**, whose project
detection required a `data/` directory that git cannot track once empty.

---

## 5. Where expectations turned out wrong

### The 22-county footprint made the fleet *smaller*

The plan assumed widening from 4 counties to 22 would roughly double the gas
fleet. It measures **25 units / 2,681 MW** against the old **30 units /
2,835 MW**.

Scurry was in the old set but is not in ERCOT's Far West zone (−155 MW), and
the 18 genuinely-new counties hold almost no gas: across the footprint
EIA-860 shows 6,327 MW solar, 5,609 MW wind and 2,544 MW storage against
2,681 MW of gas. 97% of the gas is still Ector (2,063 MW) and Ward (447 MW).

I cross-checked the number independently. At the fleet's capacity-weighted
9.556 MMBtu/MWh it burns 0.594 Bcf/d flat out, so a 45–50% capacity factor
gives 0.27–0.30 Bcf/d for Texas — putting New Mexico's measured 0.140 Bcf/d
at **32–34% of Permian power burn, matching the 34% measured earlier by a
completely different route.** The fleet is not missing capacity; the
expectation was wrong.

The agent left the plan's test red rather than hack it. I replaced it with a
test that pins the measurement and recorded the finding in `TODO.md`.

### "18 vintages" was my arithmetic error

I briefed 18; it is **30**. `jun24`…`nov26` is 7 + 12 + 11 months and I had
counted to `nov25`. The agent verified all 30 exist and carry `NGMPPM`, and
wrote its tests against the invariants rather than baking my wrong number in.

### Supply history cannot reach 2019

`NGMPPM` first appears in the **jun24** release; every earlier archive has
only `NGMPPUS`/`NGMPPAK`/`NGMPPGLF`. The earliest Permian history obtainable
from any vintage is **2020-01**. The design doc's "extend STEO history to
2019" is not achievable for this series.

---

## 6. Your question: does power double-count res&comm+industrial?

**No** — measured, not assumed. EIA's sectors are disjoint and exhaustive.
Summing TX `n3010 + n3020 + n3035 + n3045` against EIA's own total `n3060`
over 2024-01…2025-12 leaves a residual of max 0.23 and mean −0.21 Bcf/month
on a ~370 Bcf base (0.05%) — that residual is vehicle fuel.

So `n3035` Industrial already excludes electric power. The demand model
reads only `n3010`/`n3020`/`n3035` and never `n3045`; power is bottom-up
from plant data. No overlap.

---

## 7. Commits

| Commit | What |
|---|---|
| `3777734` | Shared output contract |
| `101434b` | Supply fetches STEO at run time, no key, committed CSVs gone |
| `26f18f6` | Demand + net-storage emit the contract; both CLIs wired |
| `9013d69` | ERCOT client: credentials out of source, any date range, DST-correct |
| `5519d99` | Keyless EIA state series for the power cross-check |
| `c5fdb01` | Shared layer dependencies |
| `50e696a` | Design doc and plan |
| `f42e6f5` | `balance.py` — assembly + independent cross-check |
| `b150a32` | Keyless ERCOT load archive, 2019–2026 |
| `3f284b5` | Production offered as a demand regressor candidate |
| `3691a0f` | Power covers 22 Far West counties plus NM Eddy and Lea |
| `e44d478` | Supply forecast with vintage-derived bands |
| `1d26bc0` | Ignore generated `runs/` |

---

## 8. Still open

- **Power forecast + backtest** (plan tasks 6–7) was the last task running.
- **Wind and solar exist only for 2025**, as committed CSVs, and are not
  available keylessly at weather-zone granularity (the public aggregated
  archives are ERCOT-wide — checked). This confines any net-load model to
  2025 regardless of how far load reaches back.
- **Net exports** is still unbuilt and still roughly 95% of the balance.
- **The Bloomberg strip** in `pricing/net-storage/PULL.md` is still needed
  to validate net storage; its current forecast is explicitly unvalidated.
- **Net storage's bom period** is backfilled from December, because the
  curve has no November contract. The November contract is on the pull list.
