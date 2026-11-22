"""The gate this component can actually pass, and the check it probably fails.

There is no backtest here and there never will be. Every other component in
this repo was scored against a measured target with a naive baseline to beat;
net exports has **23 days** of measured truth and no prospect of more, because
73% of Permian export flow runs on Texas intrastate pipelines that post
nothing publicly. So `validated` is permanently false, and inventing a bar
this component could clear would be worse than admitting that.

What it can do instead is **reconcile**: our balance is built from STEO,
EIA and RRC data, and NAGF measures the same quantity independently. The gap
between them is the only thing that can catch a component being wrong — it is
how the 30% marketed-versus-dry supply error surfaced.

The tolerance is NAGF's own unclosed residual, +1.758 Bcf/d or 8.0% of its
own supply. Holding our balance to a tighter standard than the reference data
meets would manufacture failures.

And `binding_hit_rate` is a directional sanity check, **not** a backtest. It
carries the bar it has to beat: a plain spring dummy explains R² 0.388 of
detrended basis, while the headroom regression this component's mechanism
rests on managed R² 0.029 at p 0.33 over 35 months. An indicator that does
not beat the dummy has not earned the data it cost.

**It still does not beat it, and that verdict is about the BINARY
indicator.** A later measurement on 25 months of realised Waha *spot* found
the premium is a convex ramp in utilisation -- correctly signed, monotonic
across non-summer tertiles (+1.57 / +0.65 / -3.15 $/MMBtu), and significant
at t = -2.17 once summer is controlled for. `binding` fires only above
nameplate and utilisation never passes 85%, so it carries none of that, which
is why the sidecar now emits `utilisation` as a continuous feature. None of
it changes `validated`: n = 25, utilisation is 94% collinear with time, and
the specification was reached by search. See README, "What was measured, and
what failed".
"""
from __future__ import annotations

import pandas as pd

import capacity
# Imported as constants, not as the module: `summary`'s own parameter is
# named `nagf`, so a module reference inside it resolves to the argument.
from nagf import MAX_DROP_AGE_DAYS, NAGF_COVERAGE

#: Measured on the real drop: NAGF's Permian supply exceeds its own uses by
#: +1.758 Bcf/d, sd 0.166, over 23 complete days. Systematic, not noise.
NAGF_RESIDUAL_SHARE = 0.080

#: The window both R² figures below were measured on. It travels with them in
#: every result, because they are LITERALS: measured once, on these 35 months,
#: and returned verbatim beside a `months` count that *is* computed from the
#: caller's input. Without the window stated, calling this on a different
#: sample would read as that sample's result.
REGRESSION_WINDOW = "2023-10..2026-08"

#: What a monthly headroom regression achieved over those 35 months:
#: R² 0.029 at p 0.33 -- nothing. Carried so the comparison is never lost.
HEADROOM_REGRESSION_R2 = 0.029

#: What a plain spring (Feb-May) dummy explains of detrended basis over the
#: same months: R² 0.388. This is the bar, and it costs no data at all.
SEASONAL_DUMMY_R2 = 0.388

#: How many of the worst basis months a binding indicator must flag before it
#: can be said to explain the collapse.
WORST_MONTHS = 2

#: Why `validated` is false, and will stay false. Named so a run without a
#: NAGF drop can state it without inventing a gate result to quote it from.
VALIDATED_REASON = (
    "permanently false. There is no measured target series to score "
    "against -- 23 days of NAGF truth cannot validate a six-month "
    "forecast, and 73% of export flow has no public source at all. "
    "The reconciliation gate below stands in its place; it is not a "
    "backtest and must not be read as one."
)


def reconcile(dispatch: pd.DataFrame, nagf: dict) -> dict:
    """Does our dry-basis balance agree with NAGF's measurement?

    NAGF measures its own reporting universe, so its export total is divided
    by `NAGF_COVERAGE` to reach a dry-gas basis first. Skipping that step is
    what made the original comparison look like a 50% discrepancy when it was
    a 4% one.
    """
    ours = float(dispatch.net_exports.mean())
    measured = float(nagf["exports_bcf_d"])
    dry_equivalent = measured / NAGF_COVERAGE
    gap = ours - dry_equivalent
    tolerance = float(nagf.get("residual_share", NAGF_RESIDUAL_SHARE))
    share = abs(gap) / dry_equivalent
    return {
        "ours_bcf_d": round(ours, 4),
        "nagf_measured_bcf_d": round(measured, 4),
        "nagf_dry_equivalent_bcf_d": round(dry_equivalent, 4),
        "gap_bcf_d": round(gap, 4),
        "gap_share": round(share, 4),
        "tolerance": round(tolerance, 4),
        "passes": bool(share < tolerance),
        "tolerance_note": (
            "the tolerance is NAGF's OWN unclosed residual: its Permian supply "
            "exceeds its own uses by 8.0%. A tighter bar than the reference "
            "data meets would manufacture failures."
        ),
    }


def binding_hit_rate(dispatch: pd.DataFrame, basis: pd.Series) -> dict:
    """Does the binding indicator fire where basis actually collapsed?

    A sanity check, not a backtest: no holdout, and the sample is 35 monthly
    observations. Its value is that it can **falsify** the capacity series —
    an indicator that never fires cannot explain a basis that reached −5.74.
    """
    shared = dispatch.index.intersection(basis.index)
    binding = dispatch.loc[shared, "binding"].astype(bool)
    span = (
        f"{min(shared)}..{max(shared)}" if len(shared) else ""
    )
    worst = basis.loc[shared].nsmallest(min(WORST_MONTHS, len(shared)))
    flagged = int(binding.reindex(worst.index).fillna(False).sum())
    return {
        "months": int(len(shared)),
        "holdout": False,
        "binding_months": int(binding.sum()),
        "worst_basis_months": [str(p) for p in worst.index],
        "worst_basis_values": [round(float(v), 2) for v in worst],
        "worst_basis_months_flagged": flagged,
        "explains_the_collapse": bool(flagged > 0),
        "headroom_regression_r2": HEADROOM_REGRESSION_R2,
        "seasonal_dummy_r2": SEASONAL_DUMMY_R2,
        "regression_window": REGRESSION_WINDOW,
        "sample_matches_regression_window": bool(span == REGRESSION_WINDOW),
        # 0.029 against 0.388 makes this determinate. `null` would read as
        # "not computed" where the honest answer is "no".
        "beats_the_seasonal_dummy": bool(
            HEADROOM_REGRESSION_R2 > SEASONAL_DUMMY_R2
        ),
        "note": (
            "directional sanity check, not a backtest: no holdout, 35 monthly "
            "observations. A monthly headroom regression over the same window "
            f"reached R2 {HEADROOM_REGRESSION_R2} at p 0.33, while a plain "
            f"spring dummy reached R2 {SEASONAL_DUMMY_R2} on detrended basis. "
            "If the indicator does not beat the dummy, the seasonal model is "
            "the better one and that is the result."
        ),
    }


def summary(dispatch: pd.DataFrame, nagf: dict, indicator: pd.DataFrame,
            basis: pd.Series) -> dict:
    """The component's own account of itself, for `summary.json`."""
    gate = reconcile(dispatch, nagf)
    check = binding_hit_rate(indicator, basis)
    return {
        "component": "NetExports",
        "validated": False,
        "validated_reason": VALIDATED_REASON,
        "reconciliation": gate,
        "directional_check": check,
        "capacity_observable_share": round(capacity.observable_share(), 4),
        "capacity_constant_share": round(1 - capacity.observable_share(), 4),
        "nagf_residual_share": NAGF_RESIDUAL_SHARE,
        "known_limits": [
            "Manual feed: the NAGF drop is hand-exported and raises past "
            f"{MAX_DROP_AGE_DAYS} days rather than "
            "forecasting from a stale basin.",
            f"{round(100 * (1 - capacity.observable_share()))}% of capacity is "
            "held constant because no public source reports it -- the Texas "
            "intrastates were built outside FERC jurisdiction and post nothing.",
            "NAGF's own Permian balance does not close, by 8.0% of supply.",
            "'Other Intrastate Pipelines' is 34% of measured exports and moves "
            "1.0% across 23 days, so it is very likely the vendor's balancing "
            "plug -- which makes the 'measured' export total partly a residual "
            "too, and this gate softer than it looks.",
            "DRY_FACTOR 0.763 comes from EIA figures on mismatched footprints "
            "(dry for shale/tight formations, marketed for the geographic "
            "region), so it may understate dry gas.",
            "Storage is taken as given. When takeaway binds, real operators "
            "inject more than our storage component predicts.",
        ],
    }
