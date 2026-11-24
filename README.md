# Commodities Strategy

Waha hub natural gas — fundamental pricing model for a Waha–Henry basis
calendar spread.

The balance the pricing model solves:

```
supply = demand + net exports + net storage
```

## Components

| Folder | Status |
|---|---|
| [`pricing/supply/`](pricing/supply/README.md) | EIA STEO ingestion, two alternative snapshots |
| [`pricing/demand/res&comm+industrial/`](pricing/demand/res&comm+industrial/README.md) | Residential, Commercial, Industrial, Field Use |
| [`pricing/demand/power/`](pricing/demand/power/README.md) | ERCOT power burn |
| [`pricing/net-storage/`](pricing/net-storage/README.md) | Net storage quantity forecast, 83 tests |
| [`pricing/net_exports/`](pricing/net_exports/README.md) | **Not done** — the largest term in the balance |

Net exports is roughly 95% of the balance at Waha and has no model yet. The
plan is not to forecast it directly: in a netback allocation LP, exports are
the decision variable and the optimizer determines them from takeaway
capacity and downstream netbacks.

## Reading the numbers

These components were built independently and have not been reconciled into a
calibrated joint price forecast. Before combining them:

- Supply vintages and the power models overlap — reconcile before summing.
- Do not add the joint `Total` row from the demand model to its sector rows.
- Field Use is ~80% of non-power demand and is mechanically a fraction of
  supply, not an independent demand driver.
- `pricing/VALIDATION.md` records what was verified during consolidation, and
  `pricing/SOURCE_MANIFEST.json` records the provenance of every copied file.
