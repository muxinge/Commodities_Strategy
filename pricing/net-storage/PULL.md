# Bloomberg pull - exactly what is needed

## Settings that apply to every contract

| Setting | Value |
|---|---|
| Start Date | **2022-01-01** |
| End Date | **today** |
| Period | **D** (daily) |
| Fields | **PX_LAST, PX_BID, PX_ASK** |
| Currency | USD |

One blanket date window works for all of them - Bloomberg returns data only
for the days a contract actually quoted, and every contract below started
quoting after 2022-01-01. No per-contract date thinking needed.

`PX_ASK` is the new field. The current files have `PX_LAST` and `PX_BID` only,
so the bid/ask spread is an assumption rather than a measurement. If ASK comes
back empty on the Waha basis contracts, that is a useful answer too - tell me
and it stays an assumption we sensitivity-test.

Export shape: same as the existing files, one workbook per security. The
loader reads the delivery month from the security code, so filenames do not
matter.

## Summary

| Tier | Delivery months | Contracts | Series | What it unblocks |
|---|---|---:|---:|---|
| 1 | 2025-01 .. 2026-11 | 23 | **46** | the backtest - without it nothing can be validated |
| 2 | 2027-06 .. 2027-12 | 7 | **14** | a full seasonal cycle for the optimizer |
| 3 | 2023-01 .. 2024-12 | 24 | **48** | the stiff Monte Carlo |
| spot | n/a | 1 | **1** | re-pull Waha spot over the longer window |
| | | | **109** | |

Each tier is independently useful. Tier 1 is the one that matters; if you only
do one, do that.


## Tier 1 - backtest inputs

Delivery months that have **already happened**, so the forecast can be scored
against realized storage. The six months currently in `../data/` are all in
the future, which is why the backtest has zero observations today. This gives
~20 independent monthly outcomes to test against the 2.467 Bcf benchmark.

| # | Delivery | Henry Hub | Waha basis |
|---:|---|---|---|
| 1 | 2025-01 | `NGF25 COMB Comdty` | `BWAHM F25 AMRX Index` |
| 2 | 2025-02 | `NGG25 COMB Comdty` | `BWAHM G25 AMRX Index` |
| 3 | 2025-03 | `NGH25 COMB Comdty` | `BWAHM H25 AMRX Index` |
| 4 | 2025-04 | `NGJ25 COMB Comdty` | `BWAHM J25 AMRX Index` |
| 5 | 2025-05 | `NGK25 COMB Comdty` | `BWAHM K25 AMRX Index` |
| 6 | 2025-06 | `NGM25 COMB Comdty` | `BWAHM M25 AMRX Index` |
| 7 | 2025-07 | `NGN25 COMB Comdty` | `BWAHM N25 AMRX Index` |
| 8 | 2025-08 | `NGQ25 COMB Comdty` | `BWAHM Q25 AMRX Index` |
| 9 | 2025-09 | `NGU25 COMB Comdty` | `BWAHM U25 AMRX Index` |
| 10 | 2025-10 | `NGV25 COMB Comdty` | `BWAHM V25 AMRX Index` |
| 11 | 2025-11 | `NGX25 COMB Comdty` | `BWAHM X25 AMRX Index` |
| 12 | 2025-12 | `NGZ25 COMB Comdty` | `BWAHM Z25 AMRX Index` |
| 13 | 2026-01 | `NGF26 COMB Comdty` | `BWAHM F26 AMRX Index` |
| 14 | 2026-02 | `NGG26 COMB Comdty` | `BWAHM G26 AMRX Index` |
| 15 | 2026-03 | `NGH26 COMB Comdty` | `BWAHM H26 AMRX Index` |
| 16 | 2026-04 | `NGJ26 COMB Comdty` | `BWAHM J26 AMRX Index` |
| 17 | 2026-05 | `NGK26 COMB Comdty` | `BWAHM K26 AMRX Index` |
| 18 | 2026-06 | `NGM26 COMB Comdty` | `BWAHM M26 AMRX Index` |
| 19 | 2026-07 | `NGN26 COMB Comdty` | `BWAHM N26 AMRX Index` |
| 20 | 2026-08 | `NGQ26 COMB Comdty` | `BWAHM Q26 AMRX Index` |
| 21 | 2026-09 | `NGU26 COMB Comdty` | `BWAHM U26 AMRX Index` |
| 22 | 2026-10 | `NGV26 COMB Comdty` | `BWAHM V26 AMRX Index` |
| 23 | 2026-11 | `NGX26 COMB Comdty` | `BWAHM X26 AMRX Index` |

## Tier 2 - longer forward strip

The optimizer currently sees only Dec 26 - May 27, which is less than one
inject/withdraw cycle, so the terminal condition and salvage assumption
dominate the schedule. Extending to Dec 2027 lets it see a full seasonal
round trip. You would still **report** six months - this is about what the
optimization sees, not what we publish.

| # | Delivery | Henry Hub | Waha basis |
|---:|---|---|---|
| 1 | 2027-06 | `NGM27 COMB Comdty` | `BWAHM M27 AMRX Index` |
| 2 | 2027-07 | `NGN27 COMB Comdty` | `BWAHM N27 AMRX Index` |
| 3 | 2027-08 | `NGQ27 COMB Comdty` | `BWAHM Q27 AMRX Index` |
| 4 | 2027-09 | `NGU27 COMB Comdty` | `BWAHM U27 AMRX Index` |
| 5 | 2027-10 | `NGV27 COMB Comdty` | `BWAHM V27 AMRX Index` |
| 6 | 2027-11 | `NGX27 COMB Comdty` | `BWAHM X27 AMRX Index` |
| 7 | 2027-12 | `NGZ27 COMB Comdty` | `BWAHM Z27 AMRX Index` |

## Tier 3 - deeper history

Fixes the stiff simulation. 47% of simulated curve variation is currently a
parallel shift, because one covariance estimated on 135 overlapping days
cannot separate seasonal structure. With ~4 years we can model returns in
promptness space and estimate volatility that rises into expiry, as the
MathWorks example does. Lowest priority: skip if the pull is painful.

| # | Delivery | Henry Hub | Waha basis |
|---:|---|---|---|
| 1 | 2023-01 | `NGF23 COMB Comdty` | `BWAHM F23 AMRX Index` |
| 2 | 2023-02 | `NGG23 COMB Comdty` | `BWAHM G23 AMRX Index` |
| 3 | 2023-03 | `NGH23 COMB Comdty` | `BWAHM H23 AMRX Index` |
| 4 | 2023-04 | `NGJ23 COMB Comdty` | `BWAHM J23 AMRX Index` |
| 5 | 2023-05 | `NGK23 COMB Comdty` | `BWAHM K23 AMRX Index` |
| 6 | 2023-06 | `NGM23 COMB Comdty` | `BWAHM M23 AMRX Index` |
| 7 | 2023-07 | `NGN23 COMB Comdty` | `BWAHM N23 AMRX Index` |
| 8 | 2023-08 | `NGQ23 COMB Comdty` | `BWAHM Q23 AMRX Index` |
| 9 | 2023-09 | `NGU23 COMB Comdty` | `BWAHM U23 AMRX Index` |
| 10 | 2023-10 | `NGV23 COMB Comdty` | `BWAHM V23 AMRX Index` |
| 11 | 2023-11 | `NGX23 COMB Comdty` | `BWAHM X23 AMRX Index` |
| 12 | 2023-12 | `NGZ23 COMB Comdty` | `BWAHM Z23 AMRX Index` |
| 13 | 2024-01 | `NGF24 COMB Comdty` | `BWAHM F24 AMRX Index` |
| 14 | 2024-02 | `NGG24 COMB Comdty` | `BWAHM G24 AMRX Index` |
| 15 | 2024-03 | `NGH24 COMB Comdty` | `BWAHM H24 AMRX Index` |
| 16 | 2024-04 | `NGJ24 COMB Comdty` | `BWAHM J24 AMRX Index` |
| 17 | 2024-05 | `NGK24 COMB Comdty` | `BWAHM K24 AMRX Index` |
| 18 | 2024-06 | `NGM24 COMB Comdty` | `BWAHM M24 AMRX Index` |
| 19 | 2024-07 | `NGN24 COMB Comdty` | `BWAHM N24 AMRX Index` |
| 20 | 2024-08 | `NGQ24 COMB Comdty` | `BWAHM Q24 AMRX Index` |
| 21 | 2024-09 | `NGU24 COMB Comdty` | `BWAHM U24 AMRX Index` |
| 22 | 2024-10 | `NGV24 COMB Comdty` | `BWAHM V24 AMRX Index` |
| 23 | 2024-11 | `NGX24 COMB Comdty` | `BWAHM X24 AMRX Index` |
| 24 | 2024-12 | `NGZ24 COMB Comdty` | `BWAHM Z24 AMRX Index` |

## Spot

| Delivery | Ticker | Note |
|---|---|---|
| n/a | `NGTXOASI GNXF Index` | already have it, but only from 2025-11; re-pull from 2022-01-01 |

## Three questions to answer while you are on the terminal

1. **How far back does `BWAHM` quote at all?** If Waha basis history stops
   before 2023, Tier 3 shrinks and we model what exists. Just tell me the
   earliest date you can see.
2. **Are Henry Hub option-implied vols available?** `OVDV <GO>` on `NG`. The
   MathWorks example uses implied vols because they carry a seasonality that
   historical volatility does not. Waha options are likely unentitled, but
   Henry Hub alone would improve that leg.
3. **Does `PX_ASK` return anything on the Waha basis contracts?**

