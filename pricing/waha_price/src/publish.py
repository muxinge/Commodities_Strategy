"""The fan that ships: scenario rows, the paths file, and the chart.

This module ends the pricing model. Everything below it -- the shut-in floor,
the congestion curve, the overdispersed share draw, the basis fit -- exists to
produce one object: a Monte Carlo distribution of the Waha price per delivery
month. Here that distribution becomes the two things a consumer actually
reads, the contract CSV and `monte_carlo.png`, plus the per-path file the risk
model takes as its input. Risk metrics are deliberately absent: CVaR and
position sizing are a different model's job, and this one's job is to hand
that model a calibrated distribution rather than a verdict.

THE NINE SCENARIOS ARE NOT NINE ASSUMPTIONS
--------------------------------------------
The contract wants nine scenarios and they are not all the same kind of
thing, which is the central decision in this file:

- `base` is the **median of the base-utilisation fan**.
- `p05`, `p25`, `p75`, `p95` are **percentiles of that same fan**. They are
  not four more utilisation assumptions, and nothing about them is fitted
  separately. The band is what the simulation says, read off the simulation.
- `warm`, `cold`, `high_production`, `low_production` each **simulate at
  their own utilisation path** and publish that fan's median.

The last point is a rule rather than a preference, because the alternative
has already been shipped once in this repo: a sibling component emitted the
named scenarios as copies of `base`, which reads downstream as "the model has
a weather view and it is nil" rather than "the model was never asked". So a
missing named path is an error here, not a default -- `scenario_frame` raises
rather than repeating `base`, and a percentile offered as a utilisation path
is refused for the mirror-image reason.

WHAT THAT FAN LOOKS LIKE WHERE THE FORECAST ACTUALLY RUNS
----------------------------------------------------------
Flat, and knowingly so. Off-summer `q` reaches its 0.98 cap at about 88.8%
utilisation and the live forecast runs 87-94%, so up there every scenario --
base, warm, cold, both production cases -- draws from the identical
distribution, and the p05-p95 width is $3.82 to the eighth decimal at 87%,
90%, 94% and 100% alike. `price.py` explains the mechanism (two thirds of the
draws land on 25 residual atoms, and both edges of the band sit inside one).
It is accepted: the fix is a larger `Q_MAX` or more residuals, and this
25-month panel supports neither. What is NOT accepted is it being a surprise,
so the rows it affects say so in `method` -- the band rows carry the frozen
width, and a named scenario that has collapsed onto base says that it has.

THE REGIME IS A BUCKETING OF THIS MODEL'S OWN OUTPUT
-----------------------------------------------------
`regime(price)` takes a price, not a utilisation. That is the whole point:
the alternative is a second classifier with its own boundaries, its own fit
and its own errors sitting beside a price model that already has errors, and
two models disagreeing about the same month is worse than one model being
wrong about it. Classifying on utilisation would also reintroduce exactly the
cliff `congestion` exists to smooth -- `q` saturates above ~82% while the
price keeps falling, so two months at the same utilisation genuinely belong
in different regimes.

The cut points are midway between the measured non-summer regime means
(+$1.57 loose, +$0.65 tight, -$3.15 binding), and they are prices because
those means are prices. A Waha BASIS sits several dollars below its outright,
so bucketing a basis with these cut points would label every basis row
"binding" regardless of what the price did. The basis rows therefore carry
their month's price regime, not `regime(basis)`.

`source_vintage` IS THE INPUT OBSERVATION DATE
-----------------------------------------------
`contract.require_fresh` reads that field and nothing else, so writing the run
date into it makes a six-month-old input report as same-day fresh. It has no
default here and `to_contract` refuses a vintage later than the run date,
because the way this goes wrong is the two dates being passed in the wrong
order rather than anyone choosing to lie.
"""
from __future__ import annotations

import datetime
import sys
from collections.abc import Mapping
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

# `contract.py` lives in pricing/, two levels up (src -> waha_price ->
# pricing). Mirrors the bootstrap in `conftest.py` so this module also runs
# as a script, and the path lookup in `congestion.py`.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import contract  # noqa: E402

from congestion import Q_MAX, SUMMER_MONTHS, QFit  # noqa: E402
from dispersion import OVERDISPERSION  # noqa: E402
from price import PATHS, BasisFit, simulate  # noqa: E402

#: Price at or above which a month reads as LOOSE, $/MMBtu. Midway between
#: the measured non-summer regime means +$1.57 (loose) and +$0.65 (tight).
#: Inclusive: a month printing exactly $1.10 takes the looser label, because
#: the boundary is a midpoint and not a measurement, and the looser call is
#: the one that does not claim congestion the panel did not show.
LOOSE_FLOOR = 1.10

#: Price at or above which a month reads as TIGHT rather than BINDING.
#: Midway between +$0.65 (tight) and -$3.15 (binding).
BINDING_CEILING = -1.25

#: The four scenarios that carry their own utilisation path. They are
#: REQUIRED, not optional: see the module docstring on what repeating `base`
#: reads as downstream.
NAMED_SCENARIOS: tuple[str, ...] = (
    "warm", "cold", "high_production", "low_production",
)

#: The four scenarios that are percentiles of the base fan, and the
#: percentile each one is. Supplying a utilisation path for any of these is
#: refused -- they are an output of the simulation, not an input to it.
PERCENTILE_SCENARIOS: dict[str, float] = {
    "p05": 5.0, "p25": 25.0, "p75": 75.0, "p95": 95.0,
}

#: The trading point these rows price. The quantity components in this
#: contract are basin aggregates and carry `node = "permian"`; this one is a
#: price at a specific hub, and labelling it "permian" would invite a join
#: that treats a hub settle as a basin-wide number.
NODE = "waha"

#: Decimal places on every published price. Six is far below any resolution
#: the market has, and it is applied to the per-path file BEFORE the
#: percentiles are read off it, so the chart and the contract band are the
#: same numbers rather than the same numbers to within rounding.
PRECISION = 6

#: Carried on the band rows wherever off-summer `q` sits on its cap. The
#: band rows are the ones a reader reads as uncertainty, so they are the ones
#: that have to say the uncertainty stopped moving. See the module docstring
#: and `price.py` for why this is granularity rather than a bug.
FROZEN_BAND_NOTE = (
    f"; the p05-p95 width is FROZEN at $3.82 here -- off-summer q sits on its "
    f"{Q_MAX} cap and two thirds of the draws land on the 25 residual atoms, "
    f"so the central band has stopped reading utilisation"
)

#: Carried on a named scenario whose `q` and base's `q` are both at the cap,
#: i.e. where the scenario IS base up to simulation noise. It dispatched at
#: its own utilisation -- the row is honest about why that made no difference.
COLLAPSED_NOTE = (
    f"; q is capped at {Q_MAX} both here and at base, so this scenario is "
    f"numerically indistinguishable from base"
)


def regime(price: float) -> str:
    """Bucket one predicted price into `loose`, `tight` or `binding`.

    Takes a PRICE, and that is the design: the regime is a relabelling of
    this model's own output, so the model has one set of errors instead of a
    price model plus a separately-fitted classifier that can disagree with it
    about the same month. The cut points sit midway between the measured
    non-summer regime means (+$1.57, +$0.65, -$3.15).

    There is deliberately no `util` parameter. Classifying on utilisation
    would reintroduce the cliff `congestion` exists to smooth: `q` saturates
    above roughly 82% while the price keeps falling, so two months at the
    same utilisation can genuinely sit in different regimes.
    """
    value = float(price)
    if value >= LOOSE_FLOOR:
        return "loose"
    if value >= BINDING_CEILING:
        return "tight"
    return "binding"


def _month_key(period: str) -> int:
    """Sortable key for a "YYYY-MM"[-DD] period string: months since year 0."""
    return int(period[:4]) * 12 + int(period[5:7])


def _is_summer(period: str) -> bool:
    """Whether a "YYYY-MM" period is one of the summer months.

    Derived from the calendar rather than taken as an argument, because the
    season is a property of the month and a caller allowed to state it is a
    caller allowed to state it wrongly -- which is the error that cost 74
    points of coverage (see `congestion`).
    """
    return int(period[5:7]) in SUMMER_MONTHS


def _season(period: str) -> str:
    return "summer" if _is_summer(period) else "off-summer"


def _fan_note(basisfit: BasisFit) -> str:
    return (
        f"month-level Beta share draw at {OVERDISPERSION}x the binomial, "
        f"residuals bootstrapped from the {basisfit.n}-month panel"
    )


def paths_frame(
    util_by_month: Mapping[str, float],
    hh_forward_by_month: Mapping[str, float],
    qfit: QFit,
    basisfit: BasisFit,
    *,
    paths: int = PATHS,
    rng: np.random.Generator,
    days_by_month: Mapping[str, int] | None = None,
) -> pd.DataFrame:
    """One row per simulated path per delivery month.

    This is the primitive. `scenario_frame` calls it for the base utilisation
    path before it does anything else, so a caller who hands both functions a
    freshly seeded generator gets the same base draws in both -- which is what
    makes the published band and the charted fan the same fan rather than two
    fans that agree to Monte Carlo error.

    Column names follow `pricing/pricing-output-fixture`, the synthetic
    stand-in the risk model was built against: matching them is the
    difference between dropping this file in and rewriting the consumer.
    There is no `path_id` continuity across months -- each month is drawn
    independently, because the month is this model's unit of variation and
    nothing here claims a month-to-month correlation it has not measured.
    Path 7 in December and path 7 in January are two unrelated draws.

    `days_by_month` is each month's expected print count, which widens the
    share draw for a short month; leaving it `None` prices every month as an
    average 20-print one.
    """
    months = sorted(hh_forward_by_month, key=_month_key)
    missing = [month for month in months if month not in util_by_month]
    if missing:
        raise ValueError(
            f"no utilisation for {missing}, which the Henry Hub strip asks to "
            f"be priced. Utilisation is the only thing in this model that "
            f"moves the basis, so a month without one cannot be simulated at "
            f"all -- and filling it from a neighbour would publish an "
            f"invented congestion level under a real month's label."
        )
    extra = sorted(set(util_by_month) - set(months), key=_month_key)
    if extra:
        raise ValueError(
            f"utilisation given for {extra} with no Henry Hub forward. Henry "
            f"Hub enters every path additively and this component has nothing "
            f"to say about it, so those months cannot be priced."
        )

    blocks = []
    for month in months:
        util = float(util_by_month[month])
        summer = _is_summer(month)
        hh = float(hh_forward_by_month[month])
        drawn = simulate(
            util,
            summer,
            hh,
            qfit,
            basisfit,
            paths=paths,
            rng=rng,
            days=None if days_by_month is None else int(days_by_month[month]),
        )
        price = np.round(drawn, PRECISION)
        blocks.append(
            pd.DataFrame(
                {
                    "path_id": np.arange(paths),
                    "period": month,
                    "period_type": "month",
                    "node": NODE,
                    "takeaway_utilisation": round(util, 6),
                    "binding_frequency_q": round(qfit.q(util, summer), 6),
                    "summer": summer,
                    "hh_usd_mmbtu": hh,
                    # Basis is the outright less the forward, so it carries
                    # no Henry Hub view -- which is what makes the trade
                    # signal reduce to a pure Waha one.
                    "waha_basis_usd_mmbtu": np.round(price - hh, PRECISION),
                    "waha_usd_mmbtu": price,
                }
            )
        )
    return pd.concat(blocks, ignore_index=True)


def _check_scenarios(util_by_scenario: Mapping[str, Mapping[str, float]]) -> None:
    """Refuse a scenario set that misstates what each scenario is.

    Two errors, both of which have shipped somewhere before. A missing named
    path invites repeating `base`, which reads downstream as a nil weather
    view rather than as no view at all. A utilisation path offered for a
    percentile asserts that the band is an assumption, when the entire point
    of this module is that it is the simulation's own quantile.
    """
    offered = set(util_by_scenario)
    percentiles = sorted(offered & set(PERCENTILE_SCENARIOS))
    if percentiles:
        raise ValueError(
            f"a utilisation path was given for {percentiles}, but those are "
            f"percentile scenarios: p05/p25/p75/p95 are read off the "
            f"base-utilisation fan, not simulated from assumptions of their "
            f"own. Pass only 'base' and {list(NAMED_SCENARIOS)}."
        )
    missing = [
        name for name in ("base", *NAMED_SCENARIOS) if name not in util_by_scenario
    ]
    if missing:
        raise ValueError(
            f"no utilisation path for {missing}. Those scenarios are not "
            f"optional and they do not fall back to base: a component that "
            f"repeats base under a weather or production label reads "
            f"downstream as a model with a view of nil rather than a model "
            f"that was never asked, which is the bug net exports shipped."
        )
    unknown = sorted(offered - set(contract.SCENARIOS))
    if unknown:
        raise ValueError(
            f"unknown scenario(s) {unknown}; the contract admits exactly "
            f"{list(contract.SCENARIOS)}."
        )


def scenario_frame(
    util_by_scenario: Mapping[str, Mapping[str, float]],
    hh_forward_by_month: Mapping[str, float],
    qfit: QFit,
    basisfit: BasisFit,
    *,
    paths: int = PATHS,
    rng: np.random.Generator,
    days_by_month: Mapping[str, int] | None = None,
) -> pd.DataFrame:
    """The nine contract scenarios per delivery month, before the horizon.

    `base` and the four percentiles come from one fan drawn at the base
    utilisation path; the four named scenarios each get their own fan at their
    own utilisation. See the module docstring for why that asymmetry is the
    right one and why the named paths are required rather than defaulted.

    The base fan is drawn FIRST and in one call to `paths_frame`, so the same
    generator seed reproduces it there exactly -- the chart and the published
    band are then the same numbers, not two samples of the same distribution.

    Columns: `period, scenario, value, basis, util, q, summer, hh_forward,
    paths, method`. `value` is the outright price in $/MMBtu and `basis` is
    that price less the Henry Hub forward; `method` records the utilisation,
    the `q` it implied and the path count, because a reader cannot reproduce
    a price without them.
    """
    _check_scenarios(util_by_scenario)
    months = sorted(hh_forward_by_month, key=_month_key)
    fan = _fan_note(basisfit)

    base_paths = paths_frame(
        util_by_scenario["base"], hh_forward_by_month, qfit, basisfit,
        paths=paths, rng=rng, days_by_month=days_by_month,
    )
    base_draws = {
        month: block["waha_usd_mmbtu"].to_numpy()
        for month, block in base_paths.groupby("period")
    }

    named_draws = {}
    for name in NAMED_SCENARIOS:
        block = paths_frame(
            util_by_scenario[name], hh_forward_by_month, qfit, basisfit,
            paths=paths, rng=rng, days_by_month=days_by_month,
        )
        named_draws[name] = {
            month: rows["waha_usd_mmbtu"].to_numpy()
            for month, rows in block.groupby("period")
        }

    rows = []
    for month in months:
        hh = float(hh_forward_by_month[month])
        summer = _is_summer(month)
        season = _season(month)
        base_util = float(util_by_scenario["base"][month])
        base_q = qfit.q(base_util, summer)
        drawn = base_draws[month]
        frozen = FROZEN_BAND_NOTE if base_q >= Q_MAX else ""

        values = {"base": float(np.percentile(drawn, 50.0))}
        methods = {
            "base": (
                f"median of {paths:,} paths at {base_util:.1%} utilisation, "
                f"q = {base_q:.3f} ({season}); {fan}"
            )
        }
        for scenario, probability in PERCENTILE_SCENARIOS.items():
            values[scenario] = float(np.percentile(drawn, probability))
            methods[scenario] = (
                f"{scenario} of the same {paths:,}-path base fan at "
                f"{base_util:.1%} utilisation, q = {base_q:.3f} ({season}) -- "
                f"a percentile of the simulation, not a separate assumption; "
                f"{fan}{frozen}"
            )

        for name in NAMED_SCENARIOS:
            util = float(util_by_scenario[name][month])
            q = qfit.q(util, summer)
            values[name] = float(np.percentile(named_draws[name][month], 50.0))
            collapsed = COLLAPSED_NOTE if q >= Q_MAX and base_q >= Q_MAX else ""
            methods[name] = (
                f"median of {paths:,} paths at this scenario's own "
                f"{util:.1%} utilisation, q = {q:.3f} ({season}); "
                f"{fan}{collapsed}"
            )

        for scenario in contract.SCENARIOS:
            util = float(
                util_by_scenario.get(scenario, util_by_scenario["base"])[month]
            )
            rows.append(
                dict(
                    period=month,
                    scenario=scenario,
                    value=round(values[scenario], PRECISION),
                    basis=round(values[scenario] - hh, PRECISION),
                    util=util,
                    q=qfit.q(util, summer),
                    summer=summer,
                    hh_forward=hh,
                    paths=paths,
                    method=methods[scenario],
                )
            )

    return pd.DataFrame(rows)


def to_contract(
    frame: pd.DataFrame,
    today: datetime.date,
    source_vintage: datetime.date,
) -> pd.DataFrame:
    """Put the scenario frame onto the shared nine-scenario contract.

    Two components ship: `WahaPrice`, the outright, and `WahaBasis`, the same
    statement less the Henry Hub forward. Both carry magnitude bands in
    `contract.MAGNITUDE`, which matters because `validate` SKIPS a component
    it has no band for -- a basis emitted where an outright was meant would
    otherwise assemble in silence.

    `source_vintage` is the date the INPUTS were observed, never the run date:
    `contract.require_fresh` reads that field and nothing else, so the run
    date there makes a stale input report as fresh. It has no default, and a
    vintage after `today` is refused, because the realistic way this goes
    wrong is the two dates arriving in the wrong order.

    The horizon is `contract.periods(today)` -- balance-of-month, six forward
    months and fourteen days. A horizon month the frame cannot reach is
    filled from the nearest month it has, and the fill is recorded in
    `method`; a day repeats its owning month and says so, because the month
    is this model's unit of variation and there is no daily resolution to
    offer. Every row carries a `regime` column after the core ones -- which
    the contract permits -- and a basis row carries its month's PRICE regime
    (see the module docstring).
    """
    if source_vintage > today:
        raise ValueError(
            f"source_vintage {source_vintage.isoformat()} is after the run "
            f"date {today.isoformat()}: an input cannot have been observed "
            f"after the run that read it, so these two arguments are the "
            f"wrong way round. The cost of leaving it is that "
            f"`contract.require_fresh` reads source_vintage, so the run date "
            f"landing there makes every stale input report as fresh."
        )

    required = {"period", "scenario", "value", "basis", "method"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(
            f"scenario frame is missing column(s) {sorted(missing)}; it "
            f"should come from `scenario_frame()`."
        )

    per_period: dict[str, dict[str, tuple[float, float, str]]] = {}
    for period, block in frame.groupby("period"):
        per_period[period] = {
            row.scenario: (float(row.value), float(row.basis), str(row.method))
            for row in block.itertuples()
        }
    available = sorted(per_period, key=_month_key)
    if not available:
        raise ValueError("to_contract: the scenario frame has no rows")

    horizon = contract.periods(today)
    issued_at = today.isoformat()
    vintage = source_vintage.isoformat()

    rows: list[dict] = []
    by_month: dict[str, dict[str, tuple[float, float, str]]] = {}

    for row in horizon[horizon.period_type.isin(("bom", "month"))].itertuples():
        if row.period in per_period:
            source, fill = per_period[row.period], ""
        else:
            nearest = min(
                available,
                key=lambda month: abs(_month_key(month) - _month_key(row.period)),
            )
            source = per_period[nearest]
            fill = (
                f"; filled from nearest available month {nearest} (the "
                f"simulation does not reach {row.period})"
            )
        by_month[row.period] = source
        for scenario in contract.SCENARIOS:
            price, basis, method = source[scenario]
            rows.extend(
                _contract_rows(
                    period=row.period,
                    period_type=row.period_type,
                    scenario=scenario,
                    price=price,
                    basis=basis,
                    method=method + fill,
                    issued_at=issued_at,
                    vintage=vintage,
                )
            )

    for row in horizon[horizon.period_type == "day"].itertuples():
        owning = row.period[:7]
        for scenario in contract.SCENARIOS:
            price, basis, method = by_month[owning][scenario]
            rows.extend(
                _contract_rows(
                    period=row.period,
                    period_type="day",
                    scenario=scenario,
                    price=price,
                    basis=basis,
                    method=(
                        f"{method}; repeats owning month {owning} -- the month "
                        f"is this model's unit of variation and it has no "
                        f"daily resolution to offer"
                    ),
                    issued_at=issued_at,
                    vintage=vintage,
                )
            )

    return pd.DataFrame(rows, columns=list(contract.CORE_COLUMNS) + ["regime"])


def _contract_rows(
    *,
    period: str,
    period_type: str,
    scenario: str,
    price: float,
    basis: float,
    method: str,
    issued_at: str,
    vintage: str,
) -> list[dict]:
    """The price row and its basis twin, both carrying the price's regime.

    The regime is a statement about the month, and its cut points were
    measured on outright monthly means. Bucketing a basis with them would
    label every basis row "binding" whatever the price did, which is the
    units error the magnitude bands exist to catch -- so the basis row takes
    its month's price regime rather than `regime(basis)`.
    """
    label = regime(price)
    common = dict(
        period=period,
        period_type=period_type,
        scenario=scenario,
        node=NODE,
        issued_at=issued_at,
        source_vintage=vintage,
        regime=label,
    )
    return [
        dict(component="WahaPrice", value=round(price, PRECISION),
             method=method, **common),
        dict(component="WahaBasis", value=round(basis, PRECISION),
             method=f"{method}; basis = this price less the Henry Hub forward",
             **common),
    ]


# --- the chart -------------------------------------------------------------
# Palette and axis treatment follow `pricing/net-storage/src/charts.py`, so
# the two components' figures read as one set.

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
MUTED = "#52514e"
GRID = "#e5e4e0"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]


def _style(axis, title=None, ylabel=None):
    axis.set_facecolor(SURFACE)
    for side in ("top", "right"):
        axis.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        axis.spines[side].set_color(GRID)
    axis.tick_params(colors=MUTED, labelsize=9, length=0)
    axis.grid(True, color=GRID, linewidth=0.8, alpha=0.9)
    axis.set_axisbelow(True)
    if title:
        axis.set_title(title, color=INK, fontsize=11, loc="left", pad=10)
    if ylabel:
        axis.set_ylabel(ylabel, color=MUTED, fontsize=9)
    return axis


def chart(
    paths: pd.DataFrame,
    path: str | Path,
    history: pd.DataFrame | None = None,
    *,
    show: int = 400,
    history_months: int = 12,
) -> Path:
    """The Monte Carlo fan per delivery month, with the realised history.

    `paths` is a `paths_frame`; `history` is the monthly panel, whose `price`
    column is the realised monthly mean the fan should be read against -- it
    is the only thing on the figure that is a measurement.

    The draws are shown as a **jittered scatter per month, never as lines
    across months**. Connecting path 7's December draw to path 7's January
    draw would draw a trajectory through two independent samples and invite a
    reader to measure month-to-month structure this model does not claim; the
    month is the unit of variation and each month is drawn on its own. The
    net storage chart does plot continuous paths, and is right to -- its
    paths are a correlated factor simulation through time. These are not.

    The regime cut points are drawn as horizontal rules, because the regime
    column downstream is exactly "which band of this chart is the month in".
    The lower panel carries the utilisation and the `q` it implied against
    the top of the panel's own observed range, which is the single most
    important caveat on the figure: every live month is an extrapolation.
    """
    path = Path(path)
    months = sorted(paths["period"].unique(), key=_month_key)

    realised: list[str] = []
    realised_values: list[float] = []
    if history is not None and len(history):
        tail = history.tail(history_months)
        realised = [str(month) for month in tail["month"]]
        realised_values = [float(value) for value in tail["price"]]

    x_hist = np.arange(len(realised))
    x_fore = np.arange(len(realised), len(realised) + len(months))
    labels = realised + months

    figure, (top, bottom) = plt.subplots(
        2, 1, figsize=(11.0, 7.4), facecolor=SURFACE,
        gridspec_kw={"height_ratios": [2.2, 1.0]},
    )

    quantiles = {
        probability: np.array([
            float(np.percentile(
                paths[paths.period == month]["waha_usd_mmbtu"], probability
            ))
            for month in months
        ])
        for probability in (5, 25, 50, 75, 95)
    }

    top.fill_between(x_fore, quantiles[5], quantiles[95], color=SERIES[0],
                     alpha=0.18, linewidth=0, label="p05-p95")
    top.fill_between(x_fore, quantiles[25], quantiles[75], color=SERIES[0],
                     alpha=0.34, linewidth=0, label="p25-p75")

    jitter = np.random.default_rng(0)
    for position, month in zip(x_fore, months):
        drawn = paths[paths.period == month]["waha_usd_mmbtu"].to_numpy()
        sample = drawn if len(drawn) <= show else jitter.choice(drawn, show, replace=False)
        top.scatter(position + jitter.uniform(-0.22, 0.22, len(sample)), sample,
                    s=7, color=SERIES[0], alpha=0.16, edgecolors="none", zorder=2,
                    label="simulated month" if position == x_fore[0] else None)

    top.plot(x_fore, quantiles[50], color=SERIES[0], linewidth=2.2, marker="o",
             markersize=5, markeredgecolor=SURFACE, markeredgewidth=1.0,
             label="median -- ships as base", zorder=4)
    if realised:
        top.plot(x_hist, realised_values, color=INK, linewidth=2.2, marker="s",
                 markersize=4, markeredgecolor=SURFACE, markeredgewidth=1.0,
                 label="realised monthly mean", zorder=5)
        top.axvline(len(realised) - 0.5, color=MUTED, linewidth=1, linestyle=":")

    # Anchored in the gap between the history and the fan, which is the one
    # part of the panel neither of them occupies.
    anchor, align = (len(realised) - 0.7, "right") if realised else (0, "left")
    for level, name, dy in (
        (LOOSE_FLOOR, f"loose at or above ${LOOSE_FLOOR:+.2f}", -11),
        (BINDING_CEILING, f"tight to ${BINDING_CEILING:+.2f}, binding below", 4),
    ):
        top.axhline(level, color=MUTED, linewidth=1, linestyle="--")
        top.annotate(name, (anchor, level), xytext=(0, dy), ha=align,
                     textcoords="offset points", color=MUTED, fontsize=8)
    top.axhline(0, color=MUTED, linewidth=1)
    top.set_xticks(np.arange(len(labels)))
    top.set_xticklabels(labels, rotation=45, ha="right")
    _style(top, "Waha price fan per delivery month, against the realised "
                "monthly means it is calibrated on", "$/MMBtu")
    top.legend(frameon=False, fontsize=8.5, labelcolor=MUTED, loc="upper left",
               handlelength=1.4, ncol=3)

    util = np.array([
        float(paths[paths.period == month]["takeaway_utilisation"].iloc[0])
        for month in months
    ])
    q = np.array([
        float(paths[paths.period == month]["binding_frequency_q"].iloc[0])
        for month in months
    ])
    bottom.plot(x_fore, util, color=SERIES[1], linewidth=2.0, marker="o",
                markersize=5, markeredgecolor=SURFACE, markeredgewidth=1.0,
                label="takeaway utilisation")
    bottom.plot(x_fore, q, color=SERIES[2], linewidth=2.0, marker="s",
                markersize=5, markeredgecolor=SURFACE, markeredgewidth=1.0,
                label="q -- expected binding share of days")
    bottom.axhline(0.822, color=MUTED, linewidth=1, linestyle="--")
    bottom.annotate("82.2% -- top of the panel this curve was fitted on",
                    (0, 0.822), xytext=(2, 4), textcoords="offset points",
                    color=MUTED, fontsize=8)
    bottom.axhline(Q_MAX, color=MUTED, linewidth=1, linestyle=":")
    bottom.annotate(f"q capped at {Q_MAX}", (0, Q_MAX), xytext=(2, -11),
                    textcoords="offset points", color=MUTED, fontsize=8)
    # Always show the 82.2% rule, whatever the forecast utilisation: it is
    # the caveat the panel exists to carry, and a y-axis that cropped it
    # would crop the extrapolation out of the picture.
    bottom.set_ylim(min(0.80, float(min(util.min(), q.min())) - 0.03), 1.02)
    bottom.set_xlim(top.get_xlim())
    bottom.set_xticks(np.arange(len(labels)))
    bottom.set_xticklabels(labels, rotation=45, ha="right")
    _style(bottom, "What drives the fan: every forecast month extrapolates "
                   "past the observed range", "fraction")
    bottom.legend(frameon=False, fontsize=8.5, labelcolor=MUTED,
                  loc="center left", handlelength=1.4)

    figure.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=150, facecolor=SURFACE)
    plt.close(figure)
    return path
