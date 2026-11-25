"""What a Permian producer earns by getting rid of a Mcf of associated gas.

**This is not a merit order.** A merit order ranks generators by the
marginal cost of producing the next unit, and lowest cost runs first. There
is no such cost here. Permian associated gas arrives because somebody is
drilling for oil; the gas is a by-product, its production cost is sunk in
the oil well, and it keeps arriving whether or not anyone wants it. What
this module ranks is the **economic profit the producer derives from
disposal** -- what the gas is worth at each destination after the tariff to
reach it, against what it costs to burn it or to stop producing the oil.

That distinction is the whole reason this component exists. A merit order
cannot produce a negative price: the cheapest generator's cost is a floor.
A disposal problem produces one the moment every route is full, because a
producer with nowhere to put gas will pay to have it taken, and will keep
paying right up to the point where shutting the well in and forgoing the
oil is the cheaper of the two bad options. That is what the Waha price is
in a tight month, and it is why it has printed -$9.52.

The routes, descending by what they earn:

    gulf_coast        9.570 Bcf/d   PHP, Matterhorn, Whistler, GCX -> HSC/Katy
    desert_southwest  3.399         El Paso x2, Transwestern -> San Juan
    residual         12.285         Mexico, Mid-Continent, Other Intrastate
    flare             0.323         observed maximum, a revealed lower bound
    shut_in          unbounded      forgo the oil

Three things about that table are weaker claims than the other two, and are
labelled as such in the frame this module returns rather than only here.
The residual route is 49% of takeaway and has no observable destination
price: Mexico settles against Waha itself, so it carries no independent
information, and NAGF reports Other Intrastate's destination as
`***Unspecified***`. Its netback is FITTED. The flare capacity is the
largest month ever reported to the RRC, which is a revealed lower bound on
what is permitted and not a legal ceiling -- Rule 32's real limit is
granted per permit and is not published. And only `desert_southwest` has
any maintenance source at all, so a derate may not be applied to the other
two.
"""

from __future__ import annotations

import importlib.util
import sys
import datetime
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import pandas as pd

_PRICING_DIR = Path(__file__).resolve().parents[2]
#: Repo root. The Bloomberg drops live in `data/` there, not under
#: `pricing/`, because trading and the root-level dashboard read them too.
_REPO_ROOT = Path(__file__).resolve().parents[3]
#: This component's own src/. floor.py and congestion.py used to live in
#: pricing/waha_price/src/ and were loaded across the component boundary; they
#: moved here when that component was retired, since this is their only consumer.
_SRC_DIR = Path(__file__).resolve().parent


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    # Registered BEFORE exec: a module body using @dataclass looks itself up
    # in sys.modules while the decorator resolves annotations, and a
    # spec-loaded module that is absent from there fails with an
    # AttributeError on None rather than anything that names the cause.
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


floor = _load("waha_netback_floor", _SRC_DIR / "floor.py")
congestion = _load(
    "waha_netback_congestion",
    _SRC_DIR / "congestion.py",
)
capacity = _load(
    "waha_netback_capacity", _PRICING_DIR / "net_exports" / "src" / "capacity.py"
)
#: The date the capacity survey was measured and is valid as of. A
#: historical reconstruction pins to it; the forward does not.
if not hasattr(capacity, "ANCHOR_SURVEY_DATE"):
    capacity.ANCHOR_SURVEY_DATE = datetime.date(2026, 11, 21)

#: WTI Midland daily settles, `USCRWTIM`. The shut-in floor scales with the
#: oil price, so the floor argument needs the price that actually applied on
#: each day rather than one illustrative level.
WTI_MIDLAND_XLSX = (
    _REPO_ROOT
    / "data"
    / "bwahm+midland+aguaDulce+soCalBorder"
    / "WTI_Midland.xlsx"
)
tariffs = _load(
    "waha_netback_tariffs", _PRICING_DIR / "net_exports" / "src" / "tariffs.py"
)

#: Transport off the Gulf Coast routes, $/MMBtu, as a DECLARED PROXY.
#:
#: PHP, Matterhorn, Whistler and GCX are intrastate Texas pipelines. Their
#: rates are confidentially negotiated and are not in any public tariff, so
#: unlike El Paso and Transwestern -- whose FERC tariffs this project fetches
#: live -- there is nothing to read. What is used instead is El Paso's own
#: measured long-haul usage and fuel, which is a LOWER BOUND on what a
#: thousand-mile intrastate line charges.
#:
#: It is deliberately almost inconsequential to the published price. The
#: Gulf Coast netback only sets the dual in a month where less than 12.969
#: Bcf/d has to leave the basin, and no month in the panel is remotely close
#: -- egress runs about 21. In every observed month the marginal route is the
#: residual or something below it, so this number changes the ordering of the
#: stack and not the answer. If that ever stops being true the guard in
#: `netbacks` fires.
GULF_COAST_TRANSPORT_USD_MMBTU = 0.0092

# ---------------------------------------------------------------------------
# Capacities, measured off the NAGF Origin_Dest survey over 23 complete days
# ---------------------------------------------------------------------------

#: PHP, Matterhorn, Whistler and GCX, delivering into Houston Ship Channel
#: and Katy, AT THE ANCHOR MONTH. The swing route: it is both the largest
#: and the one with no public maintenance source whatsoever.
#:
#: This is the anchor-month level, not a constant. Capacity is a time
#: series -- `net_exports.capacity.monthly()` publishes 21.134 Bcf/d total
#: for 2022 rising to 25.254 by 2026 -- and every addition in it is a Gulf
#: Coast leg: GCX 2019 and 2026, PHP 2021 and 2023, Whistler 2021 and
#: 2023, Matterhorn 2024. `available_capacity` reads the month's total and
#: puts the whole difference here, because that is where it was built.
GULF_COAST_BCF_D = 9.570

#: El Paso (two legs) and Transwestern, delivering into the El Paso San Juan
#: pricing point.
DESERT_SOUTHWEST_BCF_D = 3.399

#: Mexico (4.056), Mid-Continent (1.628) and Other Intrastate (6.601). One
#: route rather than three because not one of them has a destination price:
#: Mexican volumes are Waha-indexed by contract, Mid-Continent is never the
#: marginal destination, and NAGF's own field for Other Intrastate's
#: destination reads `***Unspecified***` -- our code already flags that leg
#: as probably a balancing plug.
RESIDUAL_BCF_D = 12.285

#: The largest Permian flared-plus-vented month in the RRC Monthly Summary
#: Tables 4 and 5, over Jan 2024 - May 2025. The mean is 0.252.
#:
#: 1.3% of takeaway. That number is the single most important fact about the
#: shape of the Waha price: the cushion between every pipe being full and
#: wells being shut in is one and a third percent of capacity, which is why
#: the price does not drift down as the basin tightens -- it falls off a
#: cliff.
FLARE_CAPACITY_BCF_D = 0.3228

#: Shutting in has no capacity limit, because a producer can always stop.
#: Without this route the LP is infeasible in any month where supply exceeds
#: every other route combined, and an infeasible LP publishes no price.
SHUT_IN_CAPACITY_BCF_D = 1_000.0

# ---------------------------------------------------------------------------
# The oil side, which sets the floor
# ---------------------------------------------------------------------------

#: Flat gathering-and-quality deduct off WTI Midland, $/bbl.
OIL_FLAT_DEDUCT_USD_BBL = 2.00

#: Texas oil severance, as a fraction. 4.6% statutory plus regulatory fees.
SEVERANCE_RATE = 0.052

#: Variable marketing and transport deduct, $/bbl.
OIL_VARIABLE_DEDUCT_USD_BBL = 0.50

#: The operator's net revenue interest. Shutting a well in forgoes the
#: operator's NET share of the oil and stops the royalty being paid on it,
#: so the loss scales by NRI and not by working interest.
#:
#: This is its OWN constant, deliberately not folded into the netback
#: arithmetic, so that it cannot quietly become a fudge factor capable of
#: justifying any floor you like.
#:
#: **The price history does NOT settle NRI against working interest, and an
#: earlier version of this comment claimed it did.** That claim read the
#: worst print as sitting 40 cents above the NRI floor and three dollars
#: above the working-interest one, with both floors evaluated at a fixed $66
#: WTI Midland. The floor is a FUNCTION of the oil price, so a fixed oil
#: price is the wrong instrument: the deepest print on record, -$10.0298 on
#: 2026-04-24, fell on a day when WTI Midland was $100.49 and that day's NRI
#: floor was -$15.37 -- the print cleared it by $5.34, where the fixed
#: reading made it look like a 7-cent breach.
#:
#: Checked against each day's own oil price, 0 of 1,401 prints breach either
#: floor. The closest the market has ever come is 2025-10-02: 30 cents to
#: NRI and $3.04 to working interest, and note that this is a CHEAP OIL day
#: ($61.19) rather than a cheap gas day, because a floor that scales with
#: oil is approached when the barrel is cheap. Nothing has come near enough
#: to the wider floor to rule it out.
#:
#: NRI is kept on the reasoning, which is unaffected: shutting a well in
#: forgoes the operator's NET share of the oil and stops the royalty being
#: paid on it. What is no longer true is that the data decides.
NET_REVENUE_INTEREST = 0.77

#: What flaring costs the producer per Mcf, and the range it was averaged
#: from. Two components, both measured:
#:
#: Royalty. Flared casinghead gas is severance-EXEMPT (0% against 7.5%), and
#: on fee acreage it costs the producer nothing at all. On University Lands
#: acreage, Form 51 values non-sales volumes at a $1.50/Mcf floor, which at
#: a 25% royalty is $0.375/Mcf. The acreage split between the two is not
#: public, so this is the unweighted mean of the two regimes and the range
#: is reported rather than hidden.
#:
#: Administration. Rule 32 charges a $375 FLAT fee per exception, which
#: spread over the volumes a permit covers is $0.001 to $0.042/Mcf.
FLARE_ROYALTY_RANGE_USD_MCF = (0.0, 0.375)
FLARE_FEE_RANGE_USD_MCF = (0.001, 0.042)


def flare_cost_usd_mcf() -> float:
    """The mean of the two flaring cost regimes, $/Mcf."""
    royalty = sum(FLARE_ROYALTY_RANGE_USD_MCF) / 2.0
    fee = sum(FLARE_FEE_RANGE_USD_MCF) / 2.0
    return royalty + fee


def flare_cost_range_usd_mcf() -> tuple[float, float]:
    """The range `flare_cost_usd_mcf` averaged, reported beside it."""
    return (
        FLARE_ROYALTY_RANGE_USD_MCF[0] + FLARE_FEE_RANGE_USD_MCF[0],
        FLARE_ROYALTY_RANGE_USD_MCF[1] + FLARE_FEE_RANGE_USD_MCF[1],
    )


def oil_netback(wti_midland: float) -> float:
    """What a barrel nets the producer before any interest is applied.

    `(WTI_Midland - 2.00) * (1 - 0.052) - 0.50`. At $66 that is $60.17, a
    ratio of 0.912 -- inside the 96-99% of WTI Cushing that FANG, PR, CTRA
    and MTDR report realising, once the Midland differential is allowed for.

    No interest term appears here on purpose: see `NET_REVENUE_INTEREST`.
    """
    return (float(wti_midland) - OIL_FLAT_DEDUCT_USD_BBL) * (
        1.0 - SEVERANCE_RATE
    ) - OIL_VARIABLE_DEDUCT_USD_BBL


def congestion_prints() -> pd.DataFrame:
    """The daily Waha prints the panel is built from, `date` and price."""
    return congestion.read_daily_prints()


@lru_cache(maxsize=1)
def wti_midland_daily() -> pd.DataFrame:
    """WTI Midland daily settles, `date` and `wti_midland` in $/bbl.

    The shut-in floor scales with the oil price, so a floor argued at one
    fixed oil level is not an argument about the market that happened. This
    is `USCRWTIM`, 2021-01 to 2026-11, from the Bloomberg drop.
    """
    raw = pd.read_excel(WTI_MIDLAND_XLSX, header=6)
    frame = raw.rename(columns={"Date": "date", "PX_LAST": "wti_midland"})
    frame = frame[["date", "wti_midland"]].dropna()
    frame["date"] = pd.to_datetime(frame["date"])
    frame["wti_midland"] = pd.to_numeric(frame["wti_midland"], errors="coerce")
    return frame.dropna().sort_values("date").reset_index(drop=True)


def latest_wti_midland() -> float:
    """The newest WTI Midland settle, for a run that is not given one."""
    return float(wti_midland_daily()["wti_midland"].iloc[-1])


def shut_in_netback(
    wti_midland: float,
    gor_value: float | None = None,
    *,
    net_revenue_interest: float | None = None,
) -> float:
    """What the last Mcf earns if the answer is to stop producing, $/MMBtu.

    Negative, because shutting in to dispose of gas means forgoing the oil
    that came with it. The gas-oil ratio converts: at 4.49 Mcf/bbl, every
    Mcf of gas not produced costs 1/4.49 of a barrel of oil.
    """
    gas_oil_ratio = floor.gor() if gor_value is None else float(gor_value)
    interest = (
        NET_REVENUE_INTEREST
        if net_revenue_interest is None
        else float(net_revenue_interest)
    )
    # Divided by the dry shrink as well as the GOR: the LP's decision variable
    # is DRY gas disposed, so shutting in to dispose of one dry Mcf means not
    # producing 1/DRY_FACTOR wet Mcf and forgoing the oil that came with all
    # of it. The shrink comes from floor.dry_shrink(), which reads
    # pricing/supply/fetch.py, so this file holds no copy of the constant.
    per_mcf = (
        oil_netback(wti_midland) * interest
        / (gas_oil_ratio * floor.dry_shrink())
    )
    return -per_mcf / floor.MMBTU_PER_MCF


# ---------------------------------------------------------------------------
# The routes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Route:
    """One way of getting rid of gas, and what is known about it."""

    name: str
    capacity_bcf_d: float
    #: The key in `destination_prices` this route is priced off, or None when
    #: the route has no observable destination.
    destination: str | None
    #: "observed" or "fitted" -- how the netback was arrived at.
    basis: str
    #: Whether anybody publishes outage notices for this route. A derate on a
    #: route with no source would be inventing an observation.
    has_maintenance_source: bool


DISPOSAL_ROUTES: tuple[Route, ...] = (
    Route("gulf_coast", GULF_COAST_BCF_D, "gulf_coast", "observed", False),
    Route(
        "desert_southwest",
        DESERT_SOUTHWEST_BCF_D,
        "desert_southwest",
        "observed",
        True,
    ),
    Route("residual", RESIDUAL_BCF_D, None, "fitted", False),
    Route("flare", FLARE_CAPACITY_BCF_D, None, "observed", False),
    Route("shut_in", SHUT_IN_CAPACITY_BCF_D, None, "observed", False),
)

_BY_NAME = {route.name: route for route in DISPOSAL_ROUTES}


def available_capacity(
    month: str,
    derates: dict[str, float] | None = None,
    *,
    today: datetime.date | None = None,
) -> dict[str, float]:
    """Each route's capacity for `month`, Bcf/d, after observed outages.

    **Read per month, not pinned.** `net_exports.capacity.monthly()` is a
    step series -- 21.134 Bcf/d in 2022, 25.254 by 2026 -- and the whole
    difference from the anchor is put on the Gulf Coast, because every
    documented addition is a Gulf Coast leg. Pinning the anchor instead
    priced 2022 against four Bcf/d of pipe that had not been built, and
    was the same defect class this branch exists to remove.

    It also means the STALENESS GUARD is no longer bypassed.
    `capacity._check_survey` refuses to serve the series once a documented
    addition has come due -- Blackcomb, +2.5 Bcf/d, due 2026-12 -- and
    pinned constants never asked. This component will therefore go red in
    December until the anchor is re-measured from a fresh NAGF drop. That
    is the alarm working. `today=` pins it for a historical
    reconstruction, which is what the backtest passes.

    `derates` is in Bcf/d off nameplate, keyed by route name, and is
    normally built from `net_exports.maintenance`. A derate for a route with
    no maintenance source is REFUSED rather than applied: EPNG and
    Transwestern together are 4.9 of 25.254 Bcf/d, and the 9.570 Bcf/d Gulf
    Coast swing route publishes nothing at all. Accepting a Gulf Coast
    derate would be inventing an observation, in the direction that makes
    the model look better in exactly the spring months it currently misses.
    """
    derates = dict(derates or {})
    period = pd.Period(str(month), freq="M")
    total = float(capacity.monthly(period, period, today=today).iloc[0])
    #: Every addition is a Gulf Coast leg, so the difference from the
    #: anchor goes there rather than being spread across all three.
    #: Spreading it would invent Desert Southwest capacity nobody built.
    gulf = GULF_COAST_BCF_D + (total - capacity.anchor_total())
    nameplate = {
        "gulf_coast": gulf,
        "desert_southwest": DESERT_SOUTHWEST_BCF_D,
        "residual": RESIDUAL_BCF_D,
        "flare": FLARE_CAPACITY_BCF_D,
        "shut_in": SHUT_IN_CAPACITY_BCF_D,
    }
    unknown = sorted(set(derates) - set(_BY_NAME))
    if unknown:
        raise ValueError(
            f"unknown route(s) {unknown}; this stack has "
            f"{sorted(_BY_NAME)}. A derate against a name that does not "
            f"exist would be silently discarded."
        )
    out: dict[str, float] = {}
    for route in DISPOSAL_ROUTES:
        available = nameplate[route.name]
        reduction = float(derates.get(route.name, 0.0))
        if reduction and not route.has_maintenance_source:
            raise ValueError(
                f"no maintenance source for route {route.name!r}, so a "
                f"derate of {reduction} Bcf/d cannot be an observation. "
                f"Only desert_southwest (El Paso, Transwestern) publishes "
                f"outage notices; the Gulf Coast legs publish nothing -- "
                f"Whistler and Matterhorn post no notices and GCX and PHP "
                f"post empty pages."
            )
        if reduction > available:
            raise ValueError(
                f"a derate of {reduction} Bcf/d exceeds {route.name}'s "
                f"{available:.3f} Bcf/d of capacity. Negative "
                f"capacity would make the LP infeasible, which publishes no "
                f"price rather than a wrong one, but the cause belongs here."
            )
        out[route.name] = available - reduction
    return out


def desert_southwest_netback(
    san_juan_price: float, *, pipeline: str = "el_paso"
) -> float:
    """San Juan less the measured FERC tariff, $/MMBtu.

    The only route here whose transport cost is READ rather than inferred.
    `tariffs.netback` builds it from `OBJECTIVE_COLUMNS` alone, so the
    reservation charge cannot enter: it is paid whether or not the route is
    dispatched, and a sunk cost cannot change which route is cheapest to
    dispatch.
    """
    frame = tariffs.variable_tariffs(pipeline)
    interruptible = frame[frame["rate_schedule"].str.startswith("IT")]
    rows = interruptible if not interruptible.empty else frame
    texas = rows[rows["delivery_zone"] == "Texas"]
    chosen = texas if not texas.empty else rows
    values = tariffs.netback(chosen, float(san_juan_price))
    if values.empty:
        raise ValueError(
            f"no priced {pipeline} route to net back against a San Juan "
            f"price of {san_juan_price}."
        )
    return float(values.max())


def netbacks(
    month: str,
    destination_prices: dict[str, float],
    *,
    wti_midland: float,
    residual_spread_usd: float,
    derates: dict[str, float] | None = None,
    today: datetime.date | None = None,
) -> pd.DataFrame:
    """Every disposal route's economic profit for `month`, descending.

    Columns: `route, netback_usd_mmbtu, capacity_bcf_d, basis`. The frame
    is what `lp.solve` consumes, and the dual on the LP's balance
    constraint is the Waha price.

    `residual_spread_usd` has NO DEFAULT. Forty-nine percent of takeaway has
    no observable destination price, and a default here would be the same
    defect this project has just spent a day removing from `waha_price`: a
    number nobody measured, sitting in the middle of the model, invisible
    from outside. `fit_residual_spread` produces it from slack months.

    It is a SPREAD to the Gulf Coast destination price and not an absolute
    netback, which matters more than it looks. An absolute level fitted on
    2022-2026 and applied to a 2027 forward would be a four-year-old dollar
    figure in a market whose Henry Hub halved over that window -- the first
    version of this module did exactly that and priced a 2027 forward off a
    2022 level. A spread travels; a level does not.

    A route whose destination carries no price is DROPPED and named in
    `.attrs["dropped"]`, never priced at zero. A zero destination price
    would make the route look like the most expensive disposal available and
    its netback like the cheapest, which puts a priced route in the wrong
    half of the stack.
    """
    available = available_capacity(month, derates, today=today)
    prices = dict(destination_prices)

    rows: list[dict] = []
    dropped: list[str] = []
    for route in DISPOSAL_ROUTES:
        if route.name == "residual":
            if "gulf_coast" not in prices:
                dropped.append(
                    f"residual: unpriced -- its netback is a spread to the "
                    f"Gulf Coast destination price, which is absent in {month}"
                )
                continue
            value = float(prices["gulf_coast"]) - float(residual_spread_usd)
        elif route.name == "flare":
            value = -flare_cost_usd_mcf() / floor.MMBTU_PER_MCF
        elif route.name == "shut_in":
            value = shut_in_netback(wti_midland)
        else:
            if route.destination not in prices:
                dropped.append(
                    f"{route.name}: unpriced -- no destination price for "
                    f"{route.destination!r} in {month}"
                )
                continue
            if route.name == "gulf_coast":
                value = (
                    float(prices["gulf_coast"]) - GULF_COAST_TRANSPORT_USD_MMBTU
                )
            else:
                value = desert_southwest_netback(prices[route.destination])
        rows.append(
            {
                "route": route.name,
                "netback_usd_mmbtu": value,
                "capacity_bcf_d": available[route.name],
                "basis": route.basis,
            }
        )

    frame = pd.DataFrame(rows).sort_values(
        "netback_usd_mmbtu", ascending=False, ignore_index=True
    )

    if float(residual_spread_usd) <= GULF_COAST_TRANSPORT_USD_MMBTU:
        raise ValueError(
            f"the fitted residual spread {float(residual_spread_usd):.4f} is "
            f"not above the Gulf Coast transport cost "
            f"{GULF_COAST_TRANSPORT_USD_MMBTU:.4f}, so the route nobody can "
            f"price would earn MORE than the route everybody can. That is a "
            f"finding about the fit or the destination prices, not an "
            f"ordering to accept silently."
        )

    frame.attrs["month"] = month
    frame.attrs["quantity"] = "economic profit from disposal, $/MMBtu"
    frame.attrs["tariff_basis"] = (
        "usage + EPC + fuel retention; reservation excluded"
    )
    frame.attrs["dropped"] = dropped
    frame.attrs["flare_cost_range_usd_mcf"] = flare_cost_range_usd_mcf()
    frame.attrs["wti_midland"] = float(wti_midland)
    return frame


# ---------------------------------------------------------------------------
# The residual route's netback, which is the one fitted number here
# ---------------------------------------------------------------------------

#: A month is SLACK when no day in it printed a negative Waha price. That is
#: the observable signature of capacity not binding, and it is observable
#: without needing a capacity number at all -- which matters, because the
#: capacity of the Gulf Coast swing route is the thing nobody publishes.
SLACK_SHARE = 0.0


def fit_residual_spread(
    panel: pd.DataFrame, gulf_coast_price_by_month: dict[str, float]
) -> float:
    """How far below the Gulf Coast the residual route earns, $/MMBtu.

    `panel` needs `month`, `share` and `price` -- which is exactly what
    `waha_price.congestion.monthly_panel` returns, deliberately, so the two
    models are fitted against the same observations.

    A SPREAD, not a level. Fitted as the median of
    `gulf_coast_price - waha_price` over slack months, so it travels across
    a market whose Henry Hub halved over the fitting window. The first
    version of this fitted the level and then priced a 2027 forward off a
    2022 dollar figure.

    The argument, in one step. Gulf Coast and Desert Southwest together are
    12.969 Bcf/d, against roughly 21 Bcf/d of egress. The residual route is
    therefore always partly in use and never full, so in any month where
    capacity does not bind it is the route the last Mcf clears against --
    the marginal route. The Waha price in a slack month is that route's
    netback, measured rather than assumed.

    **This is the weakest claim in this component, and the honest reading of
    it is narrow.** It means the model's normal-month price level is fitted
    to normal-month prices: close to tautological for the level. What the
    model is actually asserting is the SHAPE -- that once the pipes fill,
    the only rungs left are a flare route worth 1.3% of takeaway and a
    shut-in floor nine dollars below zero, so the price does not drift down
    but falls off a cliff. The tight months are where it earns its keep, and
    the head-to-head should be read on them.

    The median rather than the mean: slack months are a small sample and one
    unusually strong month should not set the level for all of them.
    """
    required = {"month", "share", "price"}
    missing = required - set(panel.columns)
    if missing:
        raise ValueError(
            f"panel is missing column(s) {sorted(missing)}; it should come "
            f"from `congestion.monthly_panel()`."
        )
    slack = panel[panel["share"].astype(float) <= SLACK_SHARE]
    if slack.empty:
        raise ValueError(
            "no slack month in this panel -- every month printed at least "
            "one negative day, so the residual route was never observed as "
            "the marginal one. There is no measurement of what it earns, and "
            "returning a number anyway would be inventing the 49% of "
            "takeaway nobody can price."
        )
    spreads = []
    for row in slack.itertuples():
        key = str(row.month)
        if key in gulf_coast_price_by_month:
            spreads.append(float(gulf_coast_price_by_month[key]) - float(row.price))
    if not spreads:
        raise ValueError(
            "no slack month has a Gulf Coast destination price, so the "
            "residual spread cannot be measured. Henry Hub's monthly "
            "contracts have a gap at 2025-05..2027-05 and every destination "
            "here is quoted as a basis to it."
        )
    return float(pd.Series(spreads).median())


# ---------------------------------------------------------------------------
# Capacity uncertainty, which is what turns the step into a curve
# ---------------------------------------------------------------------------

#: The pipe the observed derates were measured on, Bcf/d. EPNG is the only
#: Permian route with a usable outage history: 49 quantified notices over
#: 2024-01 to 2026-11, median 0.209 Bcf/d, p90 0.566, max 0.802.
DERATE_REFERENCE_BCF_D = 3.946


@lru_cache(maxsize=1)
def observed_derate_fractions() -> tuple[float, ...]:
    """Observed MONTH-AVERAGED outage, as a fraction of the pipe's capacity.

    One entry per month, **including the months with no outage at all**,
    which is most of them: 32 of 34. Mean 0.53% of the pipe, max 10.6%.

    The first version of this sampled the 49 notice magnitudes instead --
    median 0.209 Bcf/d, max 0.802 -- and that was wrong twice over, in the
    same direction.
    
    It sampled magnitude CONDITIONAL on an outage existing and then gave
    every draw one, so every month got a severe outage instead of roughly
    one month in seventeen. And a notice's magnitude is not a month's
    derate: median duration is 11 days against a 30-day month, so even
    conditional on an outage the number was about three times too large.
    Together they inflated the expected derate from 0.005 to 0.209 Bcf/d,
    about fortyfold, and blew the published band out to $2.7-$6.7 when the
    physical answer is well under a dollar.

    `maintenance.derate_bcf_d` already does the month-averaging correctly
    -- "a three-day outage in a 31-day May is 3/31 of its magnitude" -- so
    the fix is to ask it per month rather than reading the notices raw.

    **Applied to every route, including the Gulf Coast, which publishes
    nothing.** That is the load-bearing assumption: outages on the 9.570
    Bcf/d nobody reports on are assumed to look like outages on the 3.946
    Bcf/d that does. It is the only evidence available and it is stated
    rather than hidden.
    """
    try:
        import datetime as _dt

        import pandas as _pd

        maintenance = _load(
            "waha_netback_maintenance",
            _PRICING_DIR / "net_exports" / "src" / "maintenance.py",
        )
        frame = maintenance.planned_outages(
            "epng", _dt.date(2024, 1, 1), _dt.date(2026, 11, 1)
        )
        months = _pd.period_range("2024-01", "2026-10", freq="M")
        observed = []
        for month in months:
            value = maintenance.derate_bcf_d(frame, str(month))
            if value == value:  # not NaN -- an unreadable month is not a zero
                observed.append(float(value) / DERATE_REFERENCE_BCF_D)
        if len(observed) >= 12:
            return tuple(observed)
    except Exception:  # noqa: BLE001 -- a scraper must never stop a price run
        pass
    # The measured distribution, for a run with no network: 32 quiet
    # months in 34, and two with outages of 4.6% and 10.6% of the pipe.
    return tuple([0.0] * 32 + [0.046, 0.106])


def capacity_draws(
    month: str,
    draws: int,
    rng,
    *,
    today: datetime.date | None = None,
) -> list[dict[str, float]]:
    """`draws` samples of each route's available capacity for `month`.

    ONE derate fraction per draw, applied to every route -- "how bad an
    outage month is this" -- rather than an independent draw per route.
    Independent draws were the first version and they were wrong twice
    over: they imply five simultaneous unrelated outages, and because any
    breach of total capacity falls straight to the shut-in rung, they
    dragged the expected price to -$10 on the strength of coincidences
    nobody has observed. Outages cluster -- weather, maintenance season,
    a shared compressor -- so a common factor is both more realistic and
    less flattering to the model's own tail.

    The shut-in route is never derated: a producer can always stop
    producing.
    """
    nameplate = available_capacity(month, today=today)
    pool = observed_derate_fractions()
    picks = rng.integers(0, len(pool), size=draws)
    return [
        {
            name: value if name == "shut_in" else value * (1.0 - pool[index])
            for name, value in nameplate.items()
        }
        for index in picks
    ]
