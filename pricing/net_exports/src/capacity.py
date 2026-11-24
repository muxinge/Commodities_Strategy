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
    {"leg": "Gulf Coast Express to Gulf Coast", "month": "2026-06", "bcf_d_added": 0.57,
     "source": "GCX expansion, sources give 0.5-0.57 Bcf/d and May or 23 Jun "
               "2026 (reference_capacity_balance/data/"
               "permian_takeaway_additions.csv, medium confidence)"},
]

#: Additions the reference survey documents but this series deliberately does
#: NOT apply, because every one is flagged "low" confidence: a date given as
#: a year, or sources spanning two quarters.
#:
#: Excluding them is the conservative choice -- a lower capacity makes binding
#: MORE likely, not less -- but a forward strip asserted flat without saying
#: this reads as knowledge we do not have. `unmodelled_additions` quantifies
#: what could be there, and `_check_survey` refuses to run once one of them
#: has had time to commission without the anchor being re-measured.
KNOWN_UNMODELLED: list[dict] = [
    {"leg": "Blackcomb", "month": "2026-12", "bcf_d_added": 2.50,
     "confidence": "low", "source": "sources range Q3 to Q4 2026"},
    {"leg": "Hugh Brinson phase 1", "month": "2026-12", "bcf_d_added": 1.50,
     "confidence": "low", "source": "end-2026 target"},
    {"leg": "Hugh Brinson phase 2", "month": "2027-03", "bcf_d_added": 0.70,
     "confidence": "low", "source": "one source says Q1 2027"},
    {"leg": "Eiger Express", "month": "2028-06", "bcf_d_added": 3.70,
     "confidence": "low", "source": "date given as 2028 only"},
    {"leg": "Desert Southwest expansion", "month": "2029-06", "bcf_d_added": 2.30,
     "confidence": "low", "source": "date given as 2029 only"},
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


def unmodelled_additions(period) -> float:
    """Documented-but-excluded capacity, Bcf/d, that could exist by `period`.

    Every row of `KNOWN_UNMODELLED` is low confidence, so none is applied to
    the series. This reports how much the series could be understating, which
    is the honest way to publish a flat forward strip.
    """
    want = pd.Period(period, freq="M") if not isinstance(period, pd.Period) else period
    return float(sum(
        row["bcf_d_added"] for row in KNOWN_UNMODELLED
        if pd.Period(row["month"], freq="M") <= want
    ))


def _check_survey(today) -> None:
    """Refuse to serve a capacity series whose in-service survey has expired.

    `nagf`'s age check guards the flow drop, but the dispatch's capacity
    bound never calls `load_balance` -- so before this, `monthly("2028-01",
    "2028-06")` returned a 2026-measured anchor with no complaint from
    anywhere, and the staleness guarantee this component leads with protected
    a path the forecast does not take.

    The trigger is not a day count. Capacity is wrong when a pipeline
    commissions, and the reference survey says when the next ones are due, so
    that date is the expiry: once an excluded addition has had time to come
    online, the anchor has to be re-measured against a fresh drop.
    """
    import datetime as _dt

    today = today or _dt.date.today()
    now = pd.Period(f"{today:%Y-%m}", freq="M")
    due = [r for r in KNOWN_UNMODELLED if pd.Period(r["month"], freq="M") <= now]
    if due:
        detail = "; ".join(
            f"{r['leg']} +{r['bcf_d_added']} Bcf/d due {r['month']}" for r in due
        )
        raise ValueError(
            f"the capacity survey is stale as of {today:%Y-%m-%d}: "
            f"{len(due)} documented addition(s) have come due since the "
            f"{ANCHOR_MONTH} anchor was measured -- {detail}. Re-measure the "
            f"anchor from a fresh NAGF drop and move the commissioned rows "
            f"from KNOWN_UNMODELLED into IN_SERVICE. Pass `today=` to pin a "
            f"historical reconstruction to the date the survey was valid."
        )


def observable_share(total: float | None = None, period=None) -> float:
    """The fraction of total capacity an EBB outage could ever reduce.

    Stated so nobody reads an outage-aware series as fully outage-aware: the
    other three quarters is held constant because no public source reports
    it.

    `period` measures the share against that month's capacity rather than the
    anchor's. Without it the share was quoted against the anchor regardless of
    the month asked about, so it was wrong for every month where the series
    steps.
    """
    if total is None:
        total = anchor_total() if period is None else float(
            _level(pd.Period(period, freq="M") if not isinstance(period, pd.Period)
                   else period)
        )
    return sum(OBSERVABLE_LEG_CAPACITY_BCF_D.values()) / total


def _level(period: pd.Period) -> float:
    """One month's capacity: the measured anchor, walked by in-service dates.

    Anchoring on the measurement and walking outward means a wrong in-service
    date distorts history, while a wrong level would distort today -- and the
    level is the part we measured.
    """
    anchor = pd.Period(ANCHOR_MONTH, freq="M")
    steps = [(pd.Period(r["month"], freq="M"), r["bcf_d_added"]) for r in IN_SERVICE]
    if period < anchor:
        # remove every addition commissioned after this month
        return anchor_total() - sum(add for month, add in steps if month > period)
    # add every addition commissioned after the anchor
    return anchor_total() + sum(
        add for month, add in steps if anchor < month <= period
    )


def monthly(start, end, outages=None, today=None) -> pd.Series:
    """Total Permian takeaway capacity in Bcf/d, by month.

    Anchored on `ANCHOR_MONTH`'s measured total and walked outward by
    `IN_SERVICE`: a month before an addition is lower by that addition. The
    result is a step function, flat between commissioning dates, because
    nothing else about nameplate capacity moves.
    """
    _check_survey(today)
    index = pd.period_range(start=start, end=end, freq="M")
    series = pd.Series(
        [_level(period) for period in index], index=index, name="capacity_bcf_d"
    )
    if outages is not None:
        reduction = _monthly_reduction(_validate_outages(outages), index)
        series = series.subtract(reduction, fill_value=0.0).reindex(index)
    return series


def daily(start, end, outages=None, today=None) -> pd.Series:
    """The same series, daily, with observed outages subtracted.

    Within a month capacity is flat, so the daily series inherits the month's
    level; the only thing that moves it day to day is an outage, which is
    exactly the within-month regime switching the monthly balance cannot see.
    """
    index = pd.date_range(start=start, end=end, freq="D")
    by_month = monthly(
        index.min().to_period("M").strftime("%Y-%m"),
        index.max().to_period("M").strftime("%Y-%m"),
        today=today,
    )
    values = pd.Series(
        [by_month[day.to_period("M")] for day in index], index=index, name="capacity_bcf_d"
    )
    if outages is not None:
        out = _validate_outages(outages)
        # positional, as `_monthly_reduction` is: an unnamed MultiIndex
        # passed validation and then died here on `level="date"`.
        reduction = out.groupby(out.index.get_level_values(1)).sum()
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
        if pd.isna(reduction):
            raise ValueError(
                f"outage on {leg} at {date:%Y-%m-%d} is not a number. A "
                f"missing value would be summed to zero and read as 'no "
                f"outage', which is the opposite of 'we do not know'."
            )
        if reduction < 0:
            raise ValueError(
                f"negative outage of {reduction} Bcf/d on {leg} at "
                f"{date:%Y-%m-%d} would ADD capacity. That is the signature "
                f"of an upstream sign error (operating - design, rather than "
                f"design - operating), and inflated capacity suppresses "
                f"binding -- which this component cannot detect downstream."
            )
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
