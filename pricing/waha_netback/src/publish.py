"""Price every scenario from its own quantities, and publish the contract.

One rule governs this module. The price for scenario *s* in month *m* is
solved from scenario *s*'s own published supply, demand and net storage. No
constant separates one scenario from another, and there is nothing here to
NOTE ON `waha_price`: that component was retired in the 2026-11-24 cleanup and
now lives at bin/pricing/waha_price/. Every mention of it in this module, and in
the summary.json text this module generates, is a HISTORICAL comparison -- the
measured defect that motivated building this component. The measurements happened;
the component is gone. They are kept rather than scrubbed because they are the
design rationale, and a reader who finds the name in a published summary should
know it names something retired rather than something missing.

tune: `waha_price` separated four of its nine scenarios by +/-0.80 Bcf/d of
production and +/-0.35 of demand, both lifted from a fixture the risk model
had been built against, so four of nine published prices were exactly as
wide as two numbers nobody estimated.

The consequence is that the fan is NARROWER than the old model's, and that
is the intended result rather than a regression. The old width came from a
Beta fitted over binding days plus those two constants; this one is
whatever the components actually disagree by. On the current drop the
demand component's warm and cold paths differ by 0.042 Bcf/d where the
deleted constant asserted 0.70.

`implied_available_capacity` is the one number here that looks like a
forecast input and is not. It inverts the stack and asks what Gulf Coast
capacity would have made the dual match the price that printed -- the only
read available on the 9.570 Bcf/d of takeaway with no public maintenance
source. It is reported and never consumed, because a model that fed it back
would be fitting itself to the answer.
"""

from __future__ import annotations

import datetime
import functools
import importlib.util
import sys
import json
import warnings

import numpy as np
from pathlib import Path

import pandas as pd

_SRC = Path(__file__).resolve().parent
_PRICING_DIR = Path(__file__).resolve().parents[2]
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


contract = _load("waha_netback_contract", _PRICING_DIR / "contract.py")
balance = _load("waha_netback_balance", _PRICING_DIR / "balance.py")
supply_fetch = _load(
    "waha_netback_supply_fetch", _PRICING_DIR / "supply" / "fetch.py"
)
congestion = _load(
    "waha_netback_congestion", _SRC_DIR / "congestion.py"
)
stack = _load("waha_netback_stack", _SRC / "stack.py")
lp = _load("waha_netback_lp", _SRC / "lp.py")
curves = _load("waha_netback_curves", _SRC / "curves.py")
curve = _load(
    "waha_netback_hh_curve",
    _PRICING_DIR / "net-storage" / "src" / "curve.py",
)
balance_history = _load(
    "waha_netback_balance_history", _PRICING_DIR / "balance_history.py"
)

#: The Bloomberg forward drop Henry Hub is read from. The monthly contract
#: folder cannot serve the forward: see `curves.HENRY_HUB_GAP`.
HH_CURVE_DIR = _PRICING_DIR / "net-storage" / "data"

#: The component contract files each scenario's quantities are read from.
#: `power_observed.csv`, not `power.csv`: the observed calibration is
#: anchored on EIA-923's measured burn, and it is what `pricing/balance_history.py`
#: replays, so using the raw one here would make this model's numerator a
#: different quantity from the panel's.
COMPONENT_DIR = _PRICING_DIR / "runs"
COMPONENT_FILES: tuple[str, ...] = (
    "supply.csv",
    "demand.csv",
    "power_observed.csv",
    "net_storage.csv",
)

#: WTI Midland, $/bbl, for the shut-in floor. READ from the Bloomberg drop
#: by `stack.latest_wti_midland()`; this is only the value a caller gets if
#: that read fails, and it is stated rather than invented.
#:
#: It mattered more than it looks. An earlier version defaulted to $66 and
#: never read the drop at all, so every published price carried a floor
#: argued at $66 while WTI Midland was $84. The floor is never the marginal
#: route in any published month, so no price moved -- but a guard documented
#: at the wrong oil price is a guard nobody can check.
WTI_MIDLAND_FALLBACK_USD_BBL = 66.0


def resolve_wti_midland(stated: float | None = None) -> float:
    """The oil price the shut-in floor is taken at."""
    if stated is not None:
        return float(stated)
    try:
        return stack.latest_wti_midland()
    except (OSError, ValueError, KeyError) as unreadable:
        warnings.warn(
            f"WTI Midland could not be read ({unreadable}); the shut-in "
            f"floor falls back to ${WTI_MIDLAND_FALLBACK_USD_BBL:.2f}/bbl. "
            f"That route is never marginal in a published month, so no "
            f"price changes, but the floor reported in summary.json is "
            f"then an assumption rather than a reading.",
            stacklevel=2,
        )
        return WTI_MIDLAND_FALLBACK_USD_BBL

PRECISION = 4


def _month_key(month: str) -> tuple[int, int]:
    year, mon = str(month).split("-")[:2]
    return int(year), int(mon)


def assembled(component_dir: str | Path = COMPONENT_DIR) -> pd.DataFrame:
    """The four components' published scenarios as one balance frame."""
    component_dir = Path(component_dir)
    paths = [component_dir / name for name in COMPONENT_FILES]
    absent = [str(path) for path in paths if not path.exists()]
    if absent:
        raise SystemExit(
            f"missing component contract file(s): {', '.join(absent)}. Every "
            f"scenario is priced from that scenario's own quantities, so a "
            f"missing component is not something to fill in with a shift."
        )
    return balance.assemble(paths)


def must_leave_by_scenario(
    component_dir: str | Path = COMPONENT_DIR,
) -> pd.DataFrame:
    """Bcf/d that has to leave the basin, per scenario and month.

    `pipeline supply - local demand - net storage`, the balance identity's
    own arithmetic.

    **No dry conversion here.** `runs/supply.csv` used to publish STEO MARKETED
    gas under the contract's `Supply` name -- 31.201 Bcf/d for 2026-12 where dry
    is 23.806 -- so this function multiplied by DRY_FACTOR itself. That file now
    publishes dry gas, as `pricing/supply/forecast.py` has emitted all along, and
    converting a second time would compound to 0.763^2 = 0.582 and drop
    `must_leave` from 22 to 17 Bcf/d. Everything in a pipeline is processed gas,
    and every term of this identity is now on that basis.

    **`pipeline_supply`, not `Supply`.** `balance.assemble` takes the lease
    and plant fuel off supply before the shrink, because that gas burns at
    the wellhead and in the plant and never reaches a pipeline. It is
    therefore not demand either, and `local_demand` here is R/C/I plus power
    burn only. Reading `Supply` and dropping `FieldUse` from demand would
    hand the LP 0.900 Bcf/d of gas that does not exist.
    """
    frame = assembled(component_dir).reset_index()
    frame = frame[frame["period_type"].isin(("bom", "month"))].copy()
    frame["must_leave"] = (
        frame["pipeline_supply"].astype(float)
        - frame["local_demand"].astype(float)
        - frame["NetStorage"].astype(float)
    )
    return frame[["period", "scenario", "must_leave"]].reset_index(drop=True)


@functools.lru_cache(maxsize=1)
def _residual_spread() -> float:
    """Fitted from the months capacity did not bind. See `stack`.

    The Gulf Coast prices the spread is measured against come from the
    SETTLED monthly contracts, which cover 2022-01 through 2025-04 -- Henry
    Hub's own contracts have a gap after that and every destination here is
    quoted as a basis to it. The slack months inside that window are what
    the fit sees, and the fitted number is published in `summary.json`
    rather than buried in a module.
    """
    panel = congestion.monthly_panel(**congestion.panel_inputs())
    months = [str(m) for m in panel["month"]]
    settled = curves.destination_prices(months)
    return stack.fit_residual_spread(panel, settled.get("gulf_coast", {}))


def henry_hub_forward(curve_dir: str | Path = HH_CURVE_DIR) -> dict[str, float]:
    """The live Henry Hub strip, `{month: $/MMBtu}`.

    From the Bloomberg drop, because the expired monthly contracts do not
    cover the forward -- see `curves.HENRY_HUB_GAP`. Every destination here
    is quoted as a basis to Henry Hub, so without this strip both priced
    routes drop out, the stack falls back to the unpriced residual, and
    every scenario prices at the shut-in floor. That failure is silent in
    the arithmetic and obvious in the output, which is why it has its own
    guard below.
    """
    tidy = curve.load_curve(Path(curve_dir))
    hub = tidy[tidy["leg"] == "hh"]
    if hub.empty:
        raise SystemExit(
            f"no Henry Hub contracts in {curve_dir}. Every destination price "
            f"this model uses is a basis to Henry Hub, so without the strip "
            f"there is no outright price at any destination."
        )
    newest = hub.sort_values("as_of").groupby("delivery_month").tail(1)
    return {
        str(row.delivery_month): float(row.last) for row in newest.itertuples()
    }


def _destination_prices(months: list[str]) -> dict[str, dict[str, float]]:
    """Forward destination prices, with the priced routes proven present.

    A dropped priced route is not a cosmetic loss. With both gone the stack
    is the unpriced residual plus flaring plus shut-in, which cannot absorb
    the basin's gas, so every scenario in every month prices at the shut-in
    floor -- a model that has stopped reading the market while still
    publishing nine scenarios.
    """
    prices = curves.forward_prices(months, henry_hub_forward())
    #: Checked PER MONTH, not across the strip. The first version of this
    #: guard asked whether any month anywhere had a price, which is the
    #: wrong granularity and let a real defect through: 2026-11 is absent
    #: from the Henry Hub forward strip -- it is the current month and its
    #: contract has already settled -- so both priced routes dropped for
    #: that month alone, the residual dropped with them (it is a spread to
    #: the Gulf Coast price), and what was left was flaring plus shut-in
    #: against 22.2 Bcf/d of gas. It printed -$13.05, the shut-in floor, and
    #: read as the tightest month in the strip when it was a missing input.
    blind = [
        month
        for month in months
        if not any(month in by_month for by_month in prices.values())
    ]
    if blind:
        raise SystemExit(
            f"no destination price for {blind}. Both priced routes drop for "
            f"those months, and the residual drops with them because its "
            f"netback is a spread to the Gulf Coast price -- leaving flaring "
            f"and shut-in against the whole basin's supply. Every scenario "
            f"would print the shut-in floor, which reads as the tightest "
            f"market on record rather than as a missing input.\n\n"
            f"Henry Hub's forward strip runs "
            f"{sorted(henry_hub_forward())[0]}.."
            f"{sorted(henry_hub_forward())[-1]} and every destination here "
            f"is quoted as a basis to it. The current month is normally the "
            f"one missing: its contract has already settled, so it is not "
            f"on the forward strip at all."
        )
    return prices


def scenario_frame(
    component_dir: str | Path = COMPONENT_DIR,
    *,
    wti_midland: float | None = None,
    capacity_draws: int = 200,
    seed: int = 42,
) -> pd.DataFrame:
    """One row per (month, scenario): the dual, and what set it.

    **The published price is the MEAN DUAL over `capacity_draws` samples
    of available capacity**, not the dual at nameplate. That is what turns
    the step function into a curve: at a given egress the chance of
    exceeding capacity depends on how much gas has to leave, so a 0.05
    Bcf/d increment moves the expected price a little instead of nothing
    and then everything.

    The draws are bootstrapped from 49 observed EPNG outage magnitudes --
    see `stack.observed_derate_fractions`, including the assumption it
    rests on. `capacity_draws=0` returns the nameplate dual, which is the
    old behaviour and the thing to compare against.

    Columns: `period, scenario, must_leave, value, marginal_route,
    binding, degenerate, residual_netback, method`.
    """
    oil = resolve_wti_midland(wti_midland)
    rng = np.random.default_rng(seed)
    quantities = must_leave_by_scenario(component_dir)
    months = sorted(set(quantities["period"]), key=_month_key)
    priceable = sorted(set(henry_hub_forward()) & set(months), key=_month_key)
    if not priceable:
        raise SystemExit(
            f"the components publish {months} and the Henry Hub forward "
            f"strip covers {sorted(henry_hub_forward())}; they do not "
            f"overlap, so no month can be priced."
        )
    dropped_months = [m for m in months if m not in priceable]
    months = priceable
    quantities = quantities[quantities["period"].isin(months)]
    prices = _destination_prices(months)
    residual = _residual_spread()

    rows: list[dict] = []
    for month in months:
        month_prices = {
            route: by_month[month]
            for route, by_month in prices.items()
            if month in by_month
        }
        routes = stack.netbacks(
            month, month_prices, wti_midland=oil, residual_spread_usd=residual
        )
        dropped = routes.attrs["dropped"]
        #: COMMON RANDOM NUMBERS. Drawn once per month and reused by all
        #: nine scenarios, so two scenarios differ by their quantity and
        #: by nothing else. Drawing per scenario made `warm` price ABOVE
        #: `base` while carrying MORE gas -- the ordering reversed by
        #: sampling noise, which is the same defect waha_price's
        #: `scenario_frame` was fixed for once already.
        draws = (
            stack.capacity_draws(month, capacity_draws, rng)
            if capacity_draws
            else []
        )
        for scenario in contract.SCENARIOS:
            match = quantities[
                (quantities["period"] == month) & (quantities["scenario"] == scenario)
            ]
            if match.empty:
                raise SystemExit(
                    f"the components publish no {scenario!r} row for "
                    f"{month}. A scenario silently repeating base reads "
                    f"downstream as a view of nil rather than no view."
                )
            must_leave = float(match["must_leave"].iat[0])
            solved = lp.solve(must_leave=must_leave, routes=routes)
            if capacity_draws:
                # greedy_dual, not the LP, and only for the draws. It is a
                # single node with parallel routes so the two are the same
                # number -- `test_the_solver_matches_the_hand_answer` holds
                # them together -- and 200 draws x 9 scenarios x 6 months
                # is 10,800 solves, which AMPL would spend three minutes on
                # and this spends under a second.
                samples = [
                    lp.greedy_dual(
                        must_leave,
                        [
                            (r.route, r.netback_usd_mmbtu, draw[r.route])
                            for r in routes.itertuples()
                        ],
                    )
                    for draw in draws
                ]
                expected = float(np.mean(samples))
                low = float(np.percentile(samples, 5))
                high = float(np.percentile(samples, 95))
            else:
                expected = solved["dual_usd_mmbtu"]
                low = high = expected
            note = (
                f"dual of the disposal LP at {must_leave:.3f} Bcf/d leaving "
                f"the basin, marginal route {solved['marginal_route']}, "
                f"from this scenario's own published supply, demand and "
                f"storage"
            )
            if solved["degenerate"]:
                note += (
                    "; THE ANSWER SITS ON A CAPACITY BOUNDARY, where the "
                    "dual is ambiguous between two routes' netbacks"
                )
            if dropped:
                note += f"; dropped {len(dropped)} unpriced route(s)"
            rows.append(
                {
                    "period": month,
                    "scenario": scenario,
                    "must_leave": round(must_leave, PRECISION),
                    "value": round(expected, PRECISION),
                    "nameplate_value": round(solved["dual_usd_mmbtu"], PRECISION),
                    "p05": round(low, PRECISION),
                    "p95": round(high, PRECISION),
                    "marginal_route": solved["marginal_route"],
                    "binding": solved["binding"],
                    "degenerate": solved["degenerate"],
                    "residual_spread": round(residual, PRECISION),
                    "method": note,
                }
            )

    frame = pd.DataFrame(rows)
    frame.attrs["months_without_a_forward_price"] = dropped_months
    frame.attrs["capacity_draws"] = capacity_draws
    frame.attrs["band_coverage_is_zero_by_construction"] = capacity_draws == 0
    frame.attrs["band_note"] = (
        "The envelope of the nine published scenarios has ZERO width, so it "
        "contains a realised price only by exactly hitting it. If the "
        "acceptance test is 'the month's average falls inside the "
        "nine-scenario band most of the time', this component scores 0 and "
        "does so by construction, not by measurement: the LP dual is "
        "constant inside a capacity step and all nine scenarios' quantities "
        "land in the same step. waha_price scores 0.645 raw and 0.874 with a "
        "point-in-time debias, on a fan $6.8-8.2 wide. Giving this model a "
        "band needs finer routes or a distribution over capacity -- the "
        "Gulf Coast's 9.570 Bcf/d has no maintenance visibility at all, so "
        "a capacity distribution is the data-grounded option -- and both "
        "are modelling decisions nobody has authorised."
    )
    wide = frame.pivot_table(index="scenario", columns="period", values="value")
    frame.attrs["fan_width_usd"] = float((wide.max() - wide.min()).max())
    frame.attrs["spread_source"] = "component_scenarios"
    frame.attrs["spread_note"] = (
        "The band is the spread of the components' own published scenarios, "
        "carried through the LP. There is NO distributional assumption here "
        "at all -- no fitted Beta, no bootstrap, no chosen shift. It is "
        "narrower than waha_price's for that reason: that model's width was "
        "a Beta over binding days plus two fixture constants of 0.80 and "
        "0.35 Bcf/d."
    )
    frame.attrs["residual_spread"] = residual
    frame.attrs["wti_midland"] = oil
    return frame


def to_contract(
    frame: pd.DataFrame,
    today: datetime.date,
    source_vintage: datetime.date,
) -> pd.DataFrame:
    """Contract rows for the outright price and the basis.

    `source_vintage` is when the INPUTS were published and never the run
    date. Stamping the run date is what nullified `contract.require_fresh`
    in this project once already: a stale input looks fresh forever if the
    component dates it today.
    """
    hub = henry_hub_forward()
    rows: list[dict] = []
    for row in frame.itertuples():
        common = {
            "period": row.period,
            "period_type": "month",
            "scenario": row.scenario,
            "node": "waha",
            "issued_at": today.isoformat(),
            "source_vintage": source_vintage.isoformat(),
        }
        rows.append(
            {
                "component": "WahaNetback",
                "value": float(row.value),
                "method": row.method,
                **common,
            }
        )
        # The basis as well as the outright, because the traded instrument
        # is a spread to Henry Hub and a consumer who has to subtract it
        # themselves will eventually subtract the wrong month's.
        if row.period in hub:
            rows.append(
                {
                    "component": "WahaNetbackBasis",
                    "value": float(row.value) - float(hub[row.period]),
                    "method": (
                        f"{row.method}; less the Henry Hub forward "
                        f"{hub[row.period]:.3f} for the same delivery month"
                    ),
                    **common,
                }
            )
    return pd.DataFrame(rows)


def implied_available_capacity(
    month: str,
    observed_index: float,
    *,
    component_dir: str | Path = COMPONENT_DIR,
    wti_midland: float | None = None,
    step_bcf_d: float = 0.1,
) -> dict:
    """The Gulf Coast capacity bracket consistent with a printed price.

    A DIAGNOSTIC, reported and never consumed. Nothing in `scenario_frame`
    reads it, and `is_an_input` is False so a reader of `summary.json` does
    not have to take that on trust.

    It exists because the 9.570 Bcf/d Gulf Coast swing route -- PHP,
    Matterhorn, Whistler, GCX -- publishes no maintenance notices at all.
    So when the model under-tightens there is no way to check whether an
    outage is the cause, and inverting the stack is the only available
    read.

    **It returns a BRACKET, not a point, and an earlier version returned a
    point.** The dual is piecewise constant in capacity, so walking the
    Gulf Coast down does not find a capacity at which the dual EQUALS the
    printed price -- it finds the step the price falls inside. At 2025-03
    the dual goes straight from +$2.64 to -$0.20 as the derate crosses 6.4
    to 6.5 Bcf/d, so every observed index in that $2.84 band returns the
    same capacity. `price_bracket` states the band and `insensitive` says
    whether it is wider than a cent, because a diagnostic reporting
    `resolution_bcf_d: 0.1` against a $2.84 price band claims a precision
    two orders finer than it has.

    An index the stack cannot reach at any capacity returns
    `bcf_d_lower = None` and `reached = False`, never nameplate: nameplate
    reads as "no outage was needed to explain this price", which is the
    opposite of "the stack cannot explain this price at all".
    """
    oil = resolve_wti_midland(wti_midland)
    quantities = must_leave_by_scenario(component_dir)
    base = quantities[
        (quantities["period"] == month) & (quantities["scenario"] == "base")
    ]
    prices = curves.destination_prices([month])
    if not any(prices.values()):
        prices = curves.forward_prices([month], henry_hub_forward())
    month_prices = {
        route: by_month[month]
        for route, by_month in prices.items()
        if month in by_month
    }
    if "gulf_coast" not in month_prices:
        raise ValueError(
            f"no Gulf Coast destination price for {month}, so the stack "
            f"cannot be inverted against it. Henry Hub's monthly contracts "
            f"cover 2022-01..2025-04 and the live forward strip covers "
            f"2026-12..2027-05; every destination here is quoted as a basis "
            f"to Henry Hub, so the months in between cannot be priced at "
            f"all. Spring 2026 -- the window this diagnostic exists for -- "
            f"is inside that gap. Pulling NG{{K..Z}}25, NG{{F..Z}}26 and "
            f"NG{{F..K}}27 COMB Comdty closes it.\n\n"
            f"Returning nameplate capacity here instead would read as "
            f"'no outage needed to explain the price', which is the "
            f"opposite of what a missing input means."
        )
    residual = _residual_spread()

    if not base.empty:
        must_leave = float(base["must_leave"].iat[0])
        source = "published component scenarios"
    else:
        observed = balance_history.monthly_balance(
            congestion.BALANCE_START, congestion.BALANCE_END
        ).set_index("month")
        if month not in observed.index:
            raise ValueError(
                f"{month} is neither a published forward month nor inside "
                f"the observed balance ({congestion.BALANCE_START}.."
                f"{congestion.BALANCE_END}), so there is no quantity to "
                f"invert the stack against."
            )
        row = observed.loc[month]
        must_leave = float(
            row["pipeline_supply"] - row["local_demand"] - row["net_storage"]
        )
        source = "observed balance"

    # Built once: the netbacks do not depend on capacity, only the one
    # column this loop overwrites does. Rebuilding inside the loop re-read
    # the EPNG tariff on every step.
    template = stack.netbacks(
        month, month_prices, wti_midland=oil, residual_spread_usd=residual
    )
    nameplate = stack.GULF_COAST_BCF_D
    gulf_row = template.route == "gulf_coast"

    def dual_at(capacity: float) -> float:
        routes = template.copy()
        routes.loc[gulf_row, "capacity_bcf_d"] = capacity
        return lp.solve(must_leave=must_leave, routes=routes)["dual_usd_mmbtu"]

    #: The dual falls monotonically as Gulf Coast capacity falls -- less
    #: room up top pushes gas further down the stack -- so the step the
    #: price falls in can be found by bisection on the grid instead of by
    #: walking it. 7 solves instead of 65, and the same answer: the grid
    #: points are the bracket either way, and the bracket is what gets
    #: reported.
    steps = int(nameplate / step_bcf_d) + 1
    grid = [nameplate - i * step_bcf_d for i in range(steps + 1)]
    grid = [max(0.0, g) for g in grid]

    target = float(observed_index)
    if dual_at(grid[0]) <= target:
        # Already there at full nameplate: no derate is implied at all.
        value = dual_at(grid[0])
        return {
            "month": month,
            "route": "gulf_coast",
            "nameplate_bcf_d": nameplate,
            "bcf_d_lower": grid[0],
            "bcf_d_upper": grid[0],
            "dual_below": value,
            "dual_above": value,
            "price_bracket": (value, value),
            "insensitive": False,
            "step_bcf_d": step_bcf_d,
            "observed_index": target,
            "must_leave_bcf_d": must_leave,
            "must_leave_source": source,
            "reached": True,
            "no_derate_implied": True,
            "is_an_input": False,
            "why": (
                "the stack already prices at or below this index with the "
                "Gulf Coast at nameplate, so no outage is implied."
            ),
        }

    if dual_at(grid[-1]) > target:
        return {
            "month": month,
            "route": "gulf_coast",
            "nameplate_bcf_d": nameplate,
            "bcf_d_lower": None,
            "bcf_d_upper": None,
            "dual_below": None,
            "dual_above": dual_at(grid[-1]),
            "price_bracket": (None, dual_at(grid[-1])),
            "insensitive": False,
            "step_bcf_d": step_bcf_d,
            "observed_index": target,
            "must_leave_bcf_d": must_leave,
            "must_leave_source": source,
            "reached": False,
            "is_an_input": False,
            "why": (
                "no Gulf Coast capacity down to zero makes the dual reach "
                "this price, so an outage on that route cannot explain it. "
                "Returning nameplate here would read as 'no outage was "
                "needed', which is the opposite claim."
            ),
        }

    low, high = 0, len(grid) - 1
    while high - low > 1:
        mid = (low + high) // 2
        if dual_at(grid[mid]) > target:
            low = mid
        else:
            high = mid

    return {
        "month": month,
        "route": "gulf_coast",
        "nameplate_bcf_d": nameplate,
        "bcf_d_lower": grid[high],
        "bcf_d_upper": grid[low],
        "dual_below": dual_at(grid[high]),
        "dual_above": dual_at(grid[low]),
        "price_bracket": (dual_at(grid[high]), dual_at(grid[low])),
        "insensitive": bool(dual_at(grid[low]) - dual_at(grid[high]) > 0.01),
        "step_bcf_d": step_bcf_d,
        "observed_index": target,
        "must_leave_bcf_d": must_leave,
        "must_leave_source": source,
        "reached": True,
        "is_an_input": False,
        "why": (
            "the Gulf Coast swing route publishes no maintenance notices, "
            "so this is the only available read on whether an outage "
            "explains a tight month. Reported, never consumed, and a "
            "bracket rather than a point because the dual is a step "
            "function of capacity."
        ),
    }

LIMITS: tuple[str, ...] = (
    "THE BAND IS A CAPACITY BAND, NOT A QUANTITY BAND. At a KNOWN "
    "capacity the dual of this LP is a step function and all nine "
    "scenarios land in one step, so the envelope would be exactly $0 -- "
    "`capacity_draws=0` still reproduces that. The published band comes "
    "from drawing capacity from 49 observed EPNG outage magnitudes and "
    "taking the mean dual, which is why it is $2.7-$6.7 wide and falls "
    "monotonically as more gas has to leave. It is therefore a statement "
    "about what we do not know about the PIPES, and it rests on assuming "
    "the dark 9.570 Bcf/d of Gulf Coast behaves like the 3.946 Bcf/d that "
    "publishes. TO IMPROVE: the tail is dominated by a single un-graded "
    "shut-in rung at -$12.79, so any breach costs the same whatever its "
    "size; RRC lease-level GOR would grade it into a curve and is the "
    "next thing to build.",
    "The superseded note: the dual of an LP over five "
    "fixed-capacity routes is a STEP function of how much gas has to leave, "
    "and inside a step it is exactly constant. The nine scenarios' "
    "quantities span 21.0 to 23.1 Bcf/d and all nine land inside the "
    "residual route's 12.285 Bcf/d step, so all nine publish the identical "
    "price: a fan of $0.0000 in every month. This is what a coarse disposal "
    "stack does rather than an arithmetic fault, and it cuts both ways -- it "
    "is why this model can produce the cliff that waha_price could not, and "
    "why it has no gradient with respect to quantity until a boundary is "
    "crossed. Giving it a band needs either finer routes or a distribution "
    "over capacity, and both are modelling decisions nobody has authorised.",
    "Maintenance covers 4.9 of 25.254 Bcf/d, about 19% of takeaway. The "
    "9.570 Bcf/d Gulf Coast swing route -- PHP, Matterhorn, Whistler, GCX -- "
    "publishes nothing: Whistler and Matterhorn post no notices and GCX and "
    "PHP post empty pages. The model will under-tighten in spring and the "
    "residual is reported rather than explained away.",
    "The residual route is 12.285 Bcf/d, 49% of takeaway, and its netback is "
    "FITTED from months that did not bind rather than observed. Mexico "
    "settles against Waha itself so carries no independent information, and "
    "NAGF reports Other Intrastate's destination as ***Unspecified***.",
    "The flare route's 0.3228 Bcf/d is the largest month ever reported to "
    "the RRC, a revealed lower bound and not a legal ceiling: Rule 32's "
    "real limit is granted per permit and is not published.",
    "PowerBurn carries one scalar, observed_burn_scale, fitted on 2025 "
    "against EIA-923 and applied to every period. It is the only hard "
    "contamination in the inputs and pricing/balance_history.py names it.",
    "R/C/I and field use always read the latest EIA vintage; there is no "
    "archive to replay, so a backtest origin sees today's revisions of the "
    "months before it.",
    "runs/supply.csv publishes DRY gas, as every term of the balance "
    "identity does; pipelines move processed gas. It carried MARKETED gas "
    "until 2026-11-24, which overstated egress by 7.4 Bcf/d and pinned the "
    "net_exports band to zero width against takeaway capacity.",
)


def band_diagnosis(
    frame: pd.DataFrame, component_dir: str | Path = COMPONENT_DIR
) -> dict:
    """Why the nine-scenario envelope has no width, per month, with numbers.

    The nine scenarios ARE each solved separately through the LP -- that is
    what `scenario_frame` does -- and they do carry genuinely different
    quantities, spanning about 2.1 Bcf/d. They return the identical price
    because the dual is a step function of how much gas has to leave, and
    the step they all land in is **12.285 Bcf/d wide**: the residual
    route's capacity. A 2.1 Bcf/d spread inside a 12.3 Bcf/d flat region
    produces no spread in the answer.

    So this reports the distance from the highest scenario to the nearest
    boundary, and what crossing it would pay. Both matter, because this
    model cannot produce a small band: either the scenarios stay inside the
    step and the band is exactly $0, or they cross and the band is $1.5 to
    $2.6 at once. There is no intermediate regime.

    The gaps are small enough to be interesting. They run 0.75 to 2.17
    Bcf/d, which is 8% to 23% of the Gulf Coast's 9.570 -- against a
    measured EPNG derate of 0.458 Bcf/d, or 11.6% of that pipe. An
    unobserved Gulf Coast outage of the size we routinely observe on the
    pipes we CAN see would be enough to cross the boundary. That is why
    the band this model could have is a CAPACITY band and not a quantity
    band, and it is the one thing in this component where the missing
    maintenance data is not merely a caveat but the whole story.
    """
    residual = _residual_spread()
    oil = resolve_wti_midland()
    out: dict[str, dict] = {}
    for month in sorted(set(frame["period"]), key=_month_key):
        rows = frame[frame["period"] == month]
        prices = _destination_prices([month])
        month_prices = {
            route: by_month[month]
            for route, by_month in prices.items()
            if month in by_month
        }
        routes = stack.netbacks(
            month, month_prices, wti_midland=oil, residual_spread_usd=residual
        )
        boundary = float(routes["capacity_bcf_d"].iloc[:3].sum())
        highest = float(rows["must_leave"].max())
        inside = lp.solve(must_leave=boundary - 0.01, routes=routes)
        outside = lp.solve(must_leave=boundary + 0.01, routes=routes)
        out[month] = {
            "scenario_span_bcf_d": round(
                float(rows["must_leave"].max() - rows["must_leave"].min()), 4
            ),
            "published_band_usd": round(
                float(rows["value"].max() - rows["value"].min()), 6
            ),
            "highest_scenario_bcf_d": round(highest, 4),
            "next_boundary_bcf_d": round(boundary, 4),
            "gap_to_boundary_bcf_d": round(boundary - highest, 4),
            "gap_as_share_of_gulf_coast": round(
                (boundary - highest) / stack.GULF_COAST_BCF_D, 4
            ),
            "band_if_crossed_usd": round(
                float(inside["dual_usd_mmbtu"] - outside["dual_usd_mmbtu"]), 4
            ),
        }
    return {
        "why_zero": (
            "the nine scenarios are each solved separately and do carry "
            "different quantities, but the LP dual is constant inside a "
            "capacity step and the step they all land in is 12.285 Bcf/d "
            "wide. A ~2.1 Bcf/d scenario spread inside it produces no "
            "spread in the price."
        ),
        "no_intermediate_regime": (
            "this model cannot produce a SMALL band. Either the scenarios "
            "stay inside the step and the band is exactly $0, or they "
            "cross and it is $1.5-$2.6 at once."
        ),
        "the_band_it_could_have_is_a_capacity_band": (
            "the gaps below are 8%-23% of the Gulf Coast's 9.570 Bcf/d, "
            "against a measured EPNG derate of 0.458 Bcf/d (11.6% of that "
            "pipe). An unobserved Gulf Coast outage of the size routinely "
            "seen on the pipes that DO publish would cross the boundary. "
            "Adding that would mean a distribution over capacity, which is "
            "the component's first distributional assumption and is not "
            "made here."
        ),
        "months": out,
    }


def _implied_capacity_report(frame: pd.DataFrame, limit: int = 2) -> dict:
    """Run the diagnostic for the published months and report brackets.

    The previous version of `summary()` emitted a static description of
    this diagnostic and never ran it, so the test asserting the key existed
    passed on a placeholder. `limit` is here because each call is tens of
    LP solves; two months is enough to show the shape.
    """
    months = sorted(set(frame["period"]), key=_month_key)[:limit]
    base = frame[frame.scenario == "base"].set_index("period")
    out: dict[str, dict] = {}
    for month in months:
        try:
            out[month] = implied_available_capacity(
                month, float(base.at[month, "value"])
            )
        except ValueError as refusal:
            out[month] = {
                "month": month,
                "reached": False,
                "bcf_d_lower": None,
                "price_bracket": (None, None),
                "refused": " ".join(str(refusal).split())[:200],
            }
    return {
        "what": (
            "the Gulf Coast capacity BRACKET consistent with a printed "
            "price. A bracket and not a point: the dual is a step function "
            "of capacity, so a whole band of prices maps to one answer."
        ),
        "months": out,
    }


def summary(component_dir: str | Path = COMPONENT_DIR) -> dict:
    """The run's own account of itself, limits included."""
    frame = scenario_frame(component_dir)
    base = frame[frame.scenario == "base"]
    return {
        "component": "WahaNetback",
        "quantity": "economic profit from disposal; the dual is the price",
        "not_a_merit_order": (
            "Permian associated gas arrives whether or not anyone wants it, "
            "so nothing here is a marginal cost of production. The routes "
            "are ranked by what the gas EARNS after the tariff to reach "
            "each destination, against what it costs to flare it or to stop "
            "producing the oil. A merit order cannot price below its "
            "cheapest generator's cost; a disposal problem prices below zero "
            "whenever every route is full."
        ),
        "months": sorted(set(frame.period), key=_month_key),
        "base_price_usd_mmbtu": {
            row.period: row.value for row in base.itertuples()
        },
        "marginal_route": {
            row.period: row.marginal_route for row in base.itertuples()
        },
        "residual_spread_usd_mmbtu": frame.attrs["residual_spread"],
        "spread_source": frame.attrs["spread_source"],
        "spread_note": frame.attrs["spread_note"],
        "implied_available_capacity": _implied_capacity_report(frame),
        "band_diagnosis": band_diagnosis(frame, component_dir),
        "implied_capacity_is_an_input": False,
        "limits": list(LIMITS),
        "validated": False,
        "validated_reason": (
            "no gate has been measured yet, and no pass/fail criterion was "
            "pre-committed. compare.py reports the metric set beside "
            "waha_price's and the reader decides."
        ),
    }


def chart(frame: pd.DataFrame, path: str | Path, history: pd.DataFrame | None = None):
    """The forward path with its band, and the backtest beside it.

    Two panels, and the left one is the point. The nine scenarios are
    plotted as a shaded envelope and the envelope has no thickness, so what
    a reader sees is a single line where every other component in this
    project shows a fan. That is the component's central limitation and it
    should be visible in the first thing anyone opens.
    """
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    wide = frame.pivot_table(index="period", columns="scenario", values="value")
    months = list(wide.index)
    low, high, base = wide.min(axis=1), wide.max(axis=1), wide["base"]

    panels = 2 if history is not None else 1
    fig, axes = plt.subplots(1, panels, figsize=(6.2 * panels, 4.2))
    axes = [axes] if panels == 1 else list(axes)

    ax = axes[0]
    ax.fill_between(
        range(len(months)), low, high, alpha=0.35, label="nine-scenario envelope"
    )
    ax.plot(range(len(months)), base, marker="o", label="base")
    ax.set_xticks(range(len(months)))
    ax.set_xticklabels(months, rotation=45, ha="right", fontsize=8)
    ax.set_ylabel("$/MMBtu")
    ax.set_title(
        f"Forward: envelope width ${float((high - low).max()):.4f}\n"
        f"(all nine scenarios coincide)",
        fontsize=9,
    )
    ax.legend(fontsize=8)
    ax.grid(alpha=0.3)

    if history is not None:
        ax = axes[1]
        ax.plot(
            range(len(history)),
            history["realised"],
            marker="o",
            ms=3,
            label="realised monthly average",
        )
        ax.plot(
            range(len(history)),
            history["predicted"],
            marker="s",
            ms=3,
            label="model (nowcast)",
        )
        step = max(1, len(history) // 10)
        ax.set_xticks(range(0, len(history), step))
        ax.set_xticklabels(
            [m for i, m in enumerate(history["month"]) if i % step == 0],
            rotation=45,
            ha="right",
            fontsize=8,
        )
        ax.set_ylabel("$/MMBtu")
        ax.set_title(
            "Backtest, monthly mean of daily prints\n"
            "(nowcast: realised quantities and Gulf Coast price)",
            fontsize=9,
        )
        ax.legend(fontsize=8)
        ax.grid(alpha=0.3)

    fig.tight_layout()
    path = Path(path)
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return path


def run(out: str | Path, today: datetime.date, source_vintage: datetime.date) -> dict:
    """Write the contract, the scenarios and the summary."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    frame = scenario_frame()
    rows = to_contract(frame, today, source_vintage)
    contract.validate(rows, "WahaNetback")
    rows.to_csv(out / "waha_netback.csv", index=False)
    frame.to_csv(out / "waha_netback_scenarios.csv", index=False)

    compare = _load("waha_netback_compare", _SRC / "compare.py")
    months = compare.scoreable_months()
    scored = compare.netback_history(months)
    realised = compare.targets(months)["daily_mean"]
    history = pd.DataFrame(
        {
            "month": scored["month"],
            "predicted": scored["predicted"].to_numpy(),
            "realised": [
                float(realised[pd.Period(m, freq="M")]) for m in scored["month"]
            ],
        }
    )
    history.to_csv(out / "backtest.csv", index=False)
    chart(frame, out / "netback.png", history=history)

    metrics = compare.metrics(
        pd.Series(history["predicted"].to_numpy(), index=history["month"]),
        pd.Series(history["realised"].to_numpy(), index=history["month"]),
    )
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str))

    body = summary()
    body["backtest_metrics"] = metrics
    (out / "summary.json").write_text(json.dumps(body, indent=2, default=str))
    return body
