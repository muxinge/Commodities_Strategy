"""Permian takeaway capacity — the quantity this component actually forecasts.

Net exports is not forecast. Following the power-market production-cost
framework, demand and transmission *ratings* are exogenous while flows and
prices fall out of dispatch; here the rating is takeaway capacity and the flow
is `min(capacity, supply - local demand - storage)`. So capacity is the input
that has to be right.

Its **level** is measured: `nagf.named_leg_capacity` backs 18.653 Bcf/d out of
flow over utilisation for 14 legs, and `OTHER_INTRASTATE_BCF_D` adds the one
leg with no utilisation row. Its **changes** are assumed, from published
in-service dates. That split matters — anchoring on the measurement and
walking backwards means a wrong in-service date distorts history, while a
wrong level would distort today.

What this series cannot do is see an outage it has no source for. EBB posts
operationally available capacity for FERC-jurisdictional pipelines only; the
Texas intrastates that carry 73% of Permian export flow — Whistler, Gulf Coast
Express, Matterhorn, Permian Highway — were deliberately built outside FERC
jurisdiction and post nothing. So `outages` may only reduce legs in
`EBB_OBSERVABLE_LEGS`, and an outage reported anywhere else raises rather than
being applied: silently accepting it would mean claiming an observation we
never made.
"""
from __future__ import annotations

import pandas as pd

#: The month the NAGF drop covers. The series is anchored here, because this
#: is the only month whose capacity is measured rather than inferred.
ANCHOR_MONTH = "2026-11"

#: Measured total for the 14 legs that carry a utilisation row, Bcf/d.
#: `nagf.named_leg_capacity(...).sum()` over the drop's 23 complete days.
NAMED_LEG_CAPACITY_BCF_D = 18.653

#: "Other Intrastate Pipelines" has no utilisation row, so its capacity
#: cannot be backed out. Held at its PEAK observed flow over the drop's 23
#: complete days — a hard lower bound on capacity, measured rather than
#: assumed, and conservative: it makes binding more likely, not less.
#:
#: Worth knowing: that series moves 0.067 Bcf/d across 23 days on a 6.555
#: mean (sd 0.0202), which is far too flat for 6.5 Bcf/d of real pipeline
#: flow. It is very likely the vendor's own balancing plug, which means the
#: "measured" export total is partly a residual too.
OTHER_INTRASTATE_BCF_D = 6.601

#: Capacity additions, Bcf/d, with provenance. A step series whose steps have
#: no source is a series of numbers someone remembered.
IN_SERVICE: list[dict] = [
    {"leg": "Gulf Coast Express to Gulf Coast", "month": "2019-09", "bcf_d_added": 2.00,
     "source": "GCX in service Sept 2019, 1.98 Bcf/d nameplate (Kinder Morgan)"},
    {"leg": "Permian Highway to Gulf Coast", "month": "2021-01", "bcf_d_added": 2.10,
     "source": "PHP in service Jan 2021, ~2.1 Bcf/d (Kinder Morgan)"},
    {"leg": "Whistler to Gulf Coast", "month": "2021-07", "bcf_d_added": 2.00,
     "source": "Whistler in service July 2021, 2.0 Bcf/d (WhiteWater)"},
    {"leg": "Whistler to Gulf Coast", "month": "2023-09", "bcf_d_added": 0.50,
     "source": "Whistler expansion to 2.5 Bcf/d, Sept 2023"},
    {"leg": "Permian Highway to Gulf Coast", "month": "2023-12", "bcf_d_added": 0.55,
     "source": "PHP expansion +0.55 Bcf/d, Dec 2023"},
    {"leg": "Matterhorn to Gulf Coast", "month": "2024-10", "bcf_d_added": 2.50,
     "source": "Matterhorn Express in service Oct 2024, 2.5 Bcf/d (WhiteWater/EnLink)"},
]

#: Legs whose operator is FERC-jurisdictional and therefore posts
#: operationally available capacity on an Electronic Bulletin Board. These
#: are the only legs an outage may ever be applied to. Roughly 22-27% of
#: export flow; the Gulf Coast intrastates are absent by design, not by
#: oversight.
EBB_OBSERVABLE_LEGS: tuple[str, ...] = (
    "El Paso (Cornudas) to DSW",
    "El Paso (Lincoln CS) to DSW",
    "El Paso to Mexico",
    "El Paso to Mid-Continent",
    "Transwestern to DSW",
    "Transwestern to Mid-Continent",
    "NGPL to Mid-Continent",
    "Northern Natural to Mid-Continent",
)

#: Per-leg capacity for the EBB-observable legs, Bcf/d, from the same
#: flow-over-utilisation measurement. Needed to reject an outage larger than
#: the leg it claims to affect.
OBSERVABLE_LEG_CAPACITY_BCF_D: dict[str, float] = {
    "El Paso (Cornudas) to DSW": 2.057,
    "El Paso (Lincoln CS) to DSW": 0.617,
    "El Paso to Mexico": 0.912,
    "El Paso to Mid-Continent": 0.360,
    "Transwestern to DSW": 0.724,
    "Transwestern to Mid-Continent": 0.263,
    "NGPL to Mid-Continent": 0.506,
    "Northern Natural to Mid-Continent": 0.500,
}


def anchor_total() -> float:
    """Total Permian takeaway in the anchor month, Bcf/d."""
    return NAMED_LEG_CAPACITY_BCF_D + OTHER_INTRASTATE_BCF_D


def observable_share(total: float | None = None) -> float:
    """The fraction of total capacity an EBB outage could ever reduce.

    Stated so nobody reads an outage-aware series as fully outage-aware: the
    other three quarters is held constant because no public source reports
    it.
    """
    total = anchor_total() if total is None else total
    return sum(OBSERVABLE_LEG_CAPACITY_BCF_D.values()) / total


def monthly(start, end, outages=None) -> pd.Series:
    """Total Permian takeaway capacity in Bcf/d, by month.

    Anchored on `ANCHOR_MONTH`'s measured total and walked outward by
    `IN_SERVICE`: a month before an addition is lower by that addition. The
    result is a step function, flat between commissioning dates, because
    nothing else about nameplate capacity moves.
    """
    index = pd.period_range(start=start, end=end, freq="M")
    anchor = pd.Period(ANCHOR_MONTH, freq="M")
    steps = [(pd.Period(row["month"], freq="M"), row["bcf_d_added"]) for row in IN_SERVICE]
    total = anchor_total()

    values = []
    for period in index:
        level = total
        if period < anchor:
            # remove every addition commissioned after this month
            level -= sum(add for month, add in steps if month > period)
        else:
            # add every addition commissioned after the anchor
            level += sum(add for month, add in steps if anchor < month <= period)
        values.append(level)
    series = pd.Series(values, index=index, name="capacity_bcf_d")
    if outages is not None:
        reduction = _monthly_reduction(_validate_outages(outages), index)
        series = series.subtract(reduction, fill_value=0.0).reindex(index)
    return series


def daily(start, end, outages=None) -> pd.Series:
    """The same series, daily, with observed outages subtracted.

    Within a month capacity is flat, so the daily series inherits the month's
    level; the only thing that moves it day to day is an outage, which is
    exactly the within-month regime switching the monthly balance cannot see.
    """
    index = pd.date_range(start=start, end=end, freq="D")
    by_month = monthly(
        index.min().to_period("M").strftime("%Y-%m"),
        index.max().to_period("M").strftime("%Y-%m"),
    )
    values = pd.Series(
        [by_month[day.to_period("M")] for day in index], index=index, name="capacity_bcf_d"
    )
    if outages is not None:
        out = _validate_outages(outages)
        reduction = out.groupby(level="date").sum()
        values = values.subtract(reduction, fill_value=0.0).reindex(index)
    return values


def _validate_outages(outages) -> pd.Series:
    """Refuse an outage we could not have observed, or one too large to be real.

    Per the design: `outages` is a Series indexed by `(leg, date)` carrying a
    reduction in Bcf/d. A leg outside `EBB_OBSERVABLE_LEGS` has no public
    source, so an outage reported there is a claim we cannot back — applying
    it would invent an observation. A reduction larger than the leg's own
    capacity is a unit error upstream, not a severe outage.
    """
    if not isinstance(outages, pd.Series) or outages.index.nlevels != 2:
        raise ValueError(
            "outages must be a pd.Series indexed by (leg, date) carrying a "
            "reduction in Bcf/d"
        )
    legs = outages.index.get_level_values(0)
    unknown = sorted(set(legs) - set(EBB_OBSERVABLE_LEGS))
    if unknown:
        raise ValueError(
            f"outage reported on leg(s) that are not EBB-observable: "
            f"{', '.join(unknown)}. Only FERC-jurisdictional legs post "
            f"available capacity; the Texas intrastates post nothing, so an "
            f"outage there cannot have been observed."
        )
    for (leg, date), reduction in outages.items():
        limit = OBSERVABLE_LEG_CAPACITY_BCF_D[leg]
        if reduction > limit:
            raise ValueError(
                f"outage of {reduction} Bcf/d on {leg} at {date:%Y-%m-%d} "
                f"exceeds the leg's own capacity of {limit} Bcf/d -- that is a "
                f"unit error upstream, not an outage."
            )
    return outages


def _monthly_reduction(outages: pd.Series, index) -> pd.Series:
    """Daily outages averaged over each month's days, so a three-day outage
    on a 30-day month reduces that month's capacity by a tenth of itself."""
    dates = pd.DatetimeIndex(outages.index.get_level_values(1))
    frame = pd.DataFrame({"period": dates.to_period("M"), "bcf_d": outages.to_numpy()})
    summed = frame.groupby("period").bcf_d.sum()
    days = pd.Series({p: p.days_in_month for p in summed.index})
    return (summed / days).reindex(index).fillna(0.0)
