"""The fan that ships: scenario rows, the paths file, and the chart.

This module ends the pricing model. Everything below it -- the shut-in floor,
the congestion curve, the overdispersed share draw, the basis fit -- exists to
produce one object: a Monte Carlo distribution of the Waha price per delivery
month. Here that distribution becomes the two things a consumer actually
reads, the contract CSV and `monte_carlo.png`, plus the per-path file the risk
model takes as its input and the `summary.json` that says what the whole
thing may and may not be used for. Risk metrics are deliberately absent: CVaR
and position sizing are a different model's job, and this one's job is to hand
that model a calibrated distribution rather than a verdict.

`write_summary` is at the bottom of this file and `validated` in it is
hard-coded FALSE. It is deliberately not wired to `coverage["passes"]`, which
is True: the gate scores 18/25 for this model, 18/25 for the independent-day
fan it was rebuilt to replace, and 21/25 for the seasonless `q` that is known
wrong, so it ranks a rejected model above the shipped one and certifies
nothing. Both the pass and the refusal to count it are written to the file.

That gate is also IN SAMPLE, so the file carries the holdout beside it:
`out_of_sample` refits at each origin, drives each forecast with the STEO
release that origin could actually read, and scores 1 to 6 months ahead --
51 pairs over 11 delivery months, coverage 0.69 against the gate's 0.72.

**AND THE HOLDOUT'S VERDICT IS THAT THERE IS NO FORECASTING SKILL HERE.**
Correlation between predicted and realised +0.06 pooled, negative at four of
six horizons; R2 -0.41; RMSE $3.24 against the realised series' own sd of
$2.76; sd(predicted) $1.25 against $2.76. Its pooled MAE of $2.34 does come
in under $3.23 for last month's print repeated, $2.78 for the same calendar
month a year earlier and $2.51 for the expanding mean -- and that is what a
near-constant forecast does to those benchmarks on a mean-reverting seasonal
series, not an edge: a flat line at the model's own average scores $2.26 and
beats it. `VALIDATED_REASON` states the correlation before the MAE for that
reason, and the CLI prints both coverage shares -- a run that announced only
the passing one would be reporting calibration as prediction.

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
distribution, and the p05-p95 width is $3.822488 at 87%, 90%, 94% and 100%
alike. `price.py` explains the mechanism (two thirds of the draws land on 25
residual atoms, and both edges of the band sit inside one). It is accepted:
the fix is a larger `Q_MAX` or more residuals, and this 25-month panel
supports neither. What is NOT accepted is it being a surprise, so the rows it
affects say so in `method` -- the band rows carry the frozen width, and a
named scenario that has collapsed onto base says that it has.

**Both of those notes are triggered on a MEASURED quantity, never on
`q >= Q_MAX`**, and both had to learn it separately. The cap is not the
effect: at 89.8% base's `q` is capped while the low-production path's is not
and the two still price $0.20 apart, so a collapse note on the cap would have
been false; and between 87.0% and 88.5% `q` moves through 0.959-0.977 while
the band width does not move at all, so a frozen-band note on the cap fires
in the INVERSE of the regime it exists for. The live run showed the cost of
the second: five of seven published months shipped a p05-p95 of exactly
$3.822488 with no note, and only the one month at the cap carried it. The
frozen note now compares each month's measured width against the measured
width of a fully bound month and quotes the number it found.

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

import argparse
import datetime
import json
import math
import sys
from collections.abc import Mapping
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

# Run as a script (`python src/publish.py`) this file has to find both its
# own siblings and the shared pricing layer two levels up. Under pytest
# `conftest.py` already does it; doing it here too means the CLI does not
# depend on the test setup. Follows `net_exports/src/forecast.py`.
for _dir in (Path(__file__).resolve().parent, Path(__file__).resolve().parents[2]):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))

import contract  # noqa: E402

from backtest import (  # noqa: E402
    COVERAGE_BAND, COVERAGE_THRESHOLD, out_of_sample, sign_accuracy,
)
from backtest import coverage as coverage_gate  # noqa: E402
from congestion import (  # noqa: E402
    BALANCE_END, BALANCE_START, CAPACITY_SURVEY_DATE, MIN_PRINTS_PER_MONTH,
    Q_MAX, SHARE_CLIP, STEO_RELEASE, SUMMER_MONTHS, WAHA_SPOT_XLSX, QFit,
    capacity, _load_sibling_component, fit, monthly_panel, panel_inputs,
    supply_fetch,
)
from dispersion import DAYS_REF, OVERDISPERSION  # noqa: E402
from floor import (  # noqa: E402
    MMBTU_PER_MCF, OIL_NETBACK_USD_BBL, TRAILING_MONTHS, gor, shut_in_floor,
)
from price import PATHS, BasisFit, fit_basis, simulate  # noqa: E402

#: `pricing/balance.py`, which assembles the component contract files into
#: one frame per (period, scenario). Loaded by path for the same reason every
#: other sibling here is: `balance` is a common enough module name that a
#: bare import is a hostage to whatever else is on sys.path.
balance = _load_sibling_component(
    "waha_price_balance",
    Path(__file__).resolve().parents[2] / "balance.py",
)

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

#: How close two scenarios must price, or two band widths must agree, before
#: one is declared indistinguishable from the other, $/MMBtu. Half a cent is
#: below any resolution the market quotes, so the claim is literally true at
#: this tolerance; with common random numbers the capped case actually lands
#: on exactly $0.00. Both notes are triggered on this MEASURED gap rather
#: than on `q >= Q_MAX`, because the cap is not the same question as the
#: effect: at 89.8% utilisation base's q is capped while the low-production
#: path's is not and the scenarios still price $0.20 apart, while at 87-88.5%
#: q moves through 0.959-0.977 and the band width does not move at all. Both
#: errors put a false sentence in the one channel a reader reaches for when a
#: number already looks wrong.
COLLAPSE_TOL_USD = 0.005


def _saturated_util(qfit: QFit, summer: bool) -> float:
    """A utilisation at which `q` has reached `Q_MAX`, this season.

    Solved from the logit rather than guessed, because the answer is a
    different number in each season -- about 88.8% off-summer and about 103%
    in summer -- and a single hard-coded utilisation would build the
    reference fan at an unsaturated `q` for one of the two.

    Nudged up by a millionth: the solve is exact in real arithmetic and the
    logistic is monotone, so a float landing one ulp below the crossing would
    return a `q` a hair under the cap and make this a *nearly* saturated fan
    rather than the saturated one the comparison is against.
    """
    z = math.log(Q_MAX / (1.0 - Q_MAX))
    util = (z - qfit.intercept - qfit.summer_coef * float(summer)) / qfit.slope
    return util + 1e-6


def _band_width(draws: np.ndarray) -> float:
    """The measured p05-p95 width of a fan, in $/MMBtu."""
    low, high = np.percentile(np.round(draws, PRECISION), [5.0, 95.0])
    return float(high - low)


def _frozen_band_note(summer: bool, width: float, q: float) -> str:
    """Carried on the band rows wherever the MEASURED band has stopped moving.

    The band rows are the ones a reader reads as uncertainty, so they are the
    ones that have to say the uncertainty stopped moving. See the module
    docstring and `price.py` for why this is granularity rather than a bug.

    Triggered on the measured width against the measured width of a fully
    bound month, NOT on `q >= Q_MAX`, and the difference is the whole point.
    Above about 88.8% utilisation `q` returns exactly `Q_MAX`, so equality up
    there is input identity and says nothing; the regime worth warning about
    is 87.0-88.5%, where `q` still moves (0.959 -> 0.977) and the band does
    not. Triggering on the cap therefore fired in the INVERSE of the regime
    the caveat exists for: in the live run five of seven published months
    shipped a p05-p95 of exactly $3.822488 with no note, and only the single
    month at the cap carried it. `_collapsed_note` had already learned this
    lesson one field over.

    The width is quoted from the measurement rather than written into the
    string. $3.82 is a property of this residual pool -- the gap between its
    largest atom and its second-smallest -- so a literal would go stale the
    moment the panel grows a month, in the one channel a reader reaches for
    when a number already looks wrong. The season is a parameter for the same
    reason: summer `q` reaches the cap too, `q(1.05, summer) = 0.98`.
    """
    season = "summer" if summer else "off-summer"
    because = (
        f"q is ON its {Q_MAX} cap, so this much of the identity is input "
        f"identity"
        if q >= Q_MAX else
        f"q is {q:.3f}, still BELOW its {Q_MAX} cap -- this is granularity "
        f"rather than the cap"
    )
    return (
        f"; the p05-p95 width is FROZEN at ${width:.4f} here, which is the "
        f"measured width of a FULLY BOUND {season} month: {because}. BOTH "
        f"EDGES of the band land on one of the 25 residual atoms, to the "
        f"published six decimals, and stay there as q moves -- 46% of draws "
        f"sit on an atom at 87% utilisation and 67% at the cap -- so the "
        f"central band has stopped reading utilisation"
    )


def _collapsed_note(gap: float, util: float, base_util: float, capped: bool) -> str:
    """Carried on a named scenario that priced where base priced anyway.

    It dispatched at its own utilisation; this says why that made no
    difference. The gap is quoted rather than asserted away, so a reader can
    see that "indistinguishable" is a measurement and not a figure of speech.
    """
    because = (
        f", because q is capped at {Q_MAX} at both" if capped
        else ", because both medians land on the same one of the 25 "
             "residual atoms"
    )
    return (
        f"; prices within ${gap:.4f} of base despite {util:.1%} against "
        f"{base_util:.1%} utilisation{because} -- numerically "
        f"indistinguishable from base, and carrying no view base does not"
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


def _draw_by_month(
    util_by_month: Mapping[str, float],
    hh_forward_by_month: Mapping[str, float],
    qfit: QFit,
    basisfit: BasisFit,
    *,
    paths: int = PATHS,
    rng: np.random.Generator,
    days_by_month: Mapping[str, int] | None = None,
) -> list[dict]:
    """The draws themselves, one entry per delivery month, in month order.

    The primitive under both `paths_frame` and `scenario_frame`. It exists so
    that `scenario_frame` -- which reads nothing but the prices -- does not
    have to be handed the two dates `paths_frame` needs for the file it
    writes, and so that both consume the generator identically: a freshly
    seeded generator gives `paths_frame` and `scenario_frame`'s base pass the
    same draws, which is what makes the charted fan and the published band
    the same fan rather than two fans that agree to Monte Carlo error.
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

    drawn = []
    for month in months:
        util = float(util_by_month[month])
        summer = _is_summer(month)
        hh = float(hh_forward_by_month[month])
        drawn.append(
            {
                "month": month,
                "util": util,
                "summer": summer,
                "hh": hh,
                "price": np.round(
                    simulate(
                        util,
                        summer,
                        hh,
                        qfit,
                        basisfit,
                        paths=paths,
                        rng=rng,
                        days=(
                            None if days_by_month is None
                            else int(days_by_month[month])
                        ),
                        label=month,
                    ),
                    PRECISION,
                ),
            }
        )
    return drawn


def paths_frame(
    util_by_month: Mapping[str, float],
    hh_forward_by_month: Mapping[str, float],
    qfit: QFit,
    basisfit: BasisFit,
    *,
    paths: int = PATHS,
    rng: np.random.Generator,
    days_by_month: Mapping[str, int] | None = None,
    issued_at: datetime.date,
    source_vintage: datetime.date,
) -> pd.DataFrame:
    """One row per simulated path per delivery month -- the risk model's input.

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

    `issued_at` AND `source_vintage` ARE REQUIRED, AND THAT IS THE FIX
    ------------------------------------------------------------------
    This file shipped without either, so the one artefact the risk model
    actually loads carried no vintage at all -- in a component whose docs
    argue at length that `source_vintage` is the field that matters, and
    beside a contract CSV and a `summary.json` that both carry it. A consumer
    had no way to tell a fresh fan from a six-month-old one. Neither date
    defaults, for the reason stated everywhere else here: `source_vintage` is
    the date the INPUTS were observed and `contract.require_fresh` reads that
    field and nothing else, so a run date landing in it makes stale input
    report as same-day fresh. A vintage after `issued_at` is refused, because
    the realistic failure is the two arguments arriving the wrong way round.

    `synthetic` is False: the consumer fixture carries True, and a consumer
    filtering the synthetic stand-in out must not filter a model output out
    with it. The fixture's `method` column is deliberately NOT reproduced --
    it would repeat one sentence on every one of 120,000 rows, and the
    contract CSV and `summary.json` are where the method belongs.
    """
    if source_vintage > issued_at:
        raise ValueError(
            f"source_vintage {source_vintage.isoformat()} is after the issue "
            f"date {issued_at.isoformat()}: an input cannot have been observed "
            f"after the run that read it, so these two arguments are the wrong "
            f"way round. The cost of leaving it is that "
            f"`contract.require_fresh` reads source_vintage, so the run date "
            f"landing there makes every stale input report as fresh."
        )

    blocks = []
    for block in _draw_by_month(
        util_by_month, hh_forward_by_month, qfit, basisfit,
        paths=paths, rng=rng, days_by_month=days_by_month,
    ):
        price, hh = block["price"], block["hh"]
        blocks.append(
            pd.DataFrame(
                {
                    "path_id": np.arange(paths),
                    "period": block["month"],
                    "period_type": "month",
                    "node": NODE,
                    "takeaway_utilisation": round(block["util"], 6),
                    "binding_frequency_q": round(
                        qfit.q(block["util"], block["summer"]), 6
                    ),
                    "summer": block["summer"],
                    "hh_usd_mmbtu": hh,
                    # Basis is the outright less the forward, so it carries
                    # no Henry Hub view -- which is what makes the trade
                    # signal reduce to a pure Waha one.
                    "waha_basis_usd_mmbtu": np.round(price - hh, PRECISION),
                    "waha_usd_mmbtu": price,
                    "issued_at": issued_at.isoformat(),
                    "source_vintage": source_vintage.isoformat(),
                    "synthetic": False,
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

    COMMON RANDOM NUMBERS. Every scenario's fan starts from the same
    generator state, so two scenarios differ by their utilisation and by
    nothing else. This is not a tidiness point. Advancing one generator
    sequentially through base and then each named fan made the scenarios
    differ by stream position as well, and at a capped `q` -- where the five
    distributions are *identical* -- that printed a 14-cent gap between
    `cold` and `base` while `method` said the two were indistinguishable. A
    consumer trusting the numbers over the prose read a weather view that
    did not exist. With shared draws the collapse prints as exactly $0.00
    and the sentence is true; more generally, every published difference
    between two scenarios is now signal rather than part signal and part
    sampling error.

    The base fan is drawn FIRST and through the same `_draw_by_month` that
    `paths_frame` uses, so the same generator seed reproduces it there
    exactly -- the chart and the published band are then the same numbers,
    not two samples of the same distribution. The caller's generator is left
    advanced exactly as if only the base fan had been drawn, so `rng` carries
    no trace of how many scenarios ran, nor of the fully-bound reference fans
    the frozen-band note is measured against.

    Columns: `period, scenario, value, basis, util, q, summer, hh_forward,
    paths, method`. `value` is the outright price in $/MMBtu and `basis` is
    that price less the Henry Hub forward; `method` records the utilisation,
    the `q` it implied and the path count, because a reader cannot reproduce
    a price without them.
    """
    _check_scenarios(util_by_scenario)
    months = sorted(hh_forward_by_month, key=_month_key)
    fan = _fan_note(basisfit)

    # The state every scenario's fan starts from. Captured and restored
    # through the bit generator's own documented `state` property rather
    # than by spawning children, because spawning would give the base fan a
    # different stream from a bare `paths_frame` call at the same seed, and
    # that equivalence is what keeps the chart and the published band
    # identical.
    common = rng.bit_generator.state

    base_draws = {
        block["month"]: block["price"]
        for block in _draw_by_month(
            util_by_scenario["base"], hh_forward_by_month, qfit, basisfit,
            paths=paths, rng=rng, days_by_month=days_by_month,
        )
    }
    after_base = rng.bit_generator.state

    named_draws = {}
    for name in NAMED_SCENARIOS:
        rng.bit_generator.state = common
        named_draws[name] = {
            block["month"]: block["price"]
            for block in _draw_by_month(
                util_by_scenario[name], hh_forward_by_month, qfit, basisfit,
                paths=paths, rng=rng, days_by_month=days_by_month,
            )
        }

    # The fully bound reference fan, month by month and from the same common
    # state: the narrowest the p05-p95 band can get, measured rather than
    # asserted. A month whose own band already equals it has a band that has
    # stopped reading utilisation, whether or not `q` has reached its cap --
    # which is what `_frozen_band_note` is about and what triggering on the
    # cap got backwards. Drawn per month rather than once because a low
    # enough forward puts the shut-in clip inside the fan, and a clipped
    # reference is genuinely narrower.
    rng.bit_generator.state = common
    frozen_widths = {
        month: _band_width(
            simulate(
                _saturated_util(qfit, _is_summer(month)),
                _is_summer(month),
                float(hh_forward_by_month[month]),
                qfit,
                basisfit,
                paths=paths,
                rng=rng,
                days=None if days_by_month is None else int(days_by_month[month]),
                label=month,
            )
        )
        for month in months
    }
    rng.bit_generator.state = after_base

    rows = []
    for month in months:
        hh = float(hh_forward_by_month[month])
        summer = _is_summer(month)
        season = _season(month)
        base_util = float(util_by_scenario["base"][month])
        base_q = qfit.q(base_util, summer)
        drawn = base_draws[month]
        # Triggered on the MEASURED width against the measured fully-bound
        # width, not on `base_q >= Q_MAX`: the cap fires in the inverse of
        # the regime the caveat exists for. See `_frozen_band_note`.
        width = _band_width(drawn)
        frozen = (
            _frozen_band_note(summer, width, base_q)
            if abs(width - frozen_widths[month]) <= COLLAPSE_TOL_USD else ""
        )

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
            # Triggered on the MEASURED gap, not on the cap: at 89.8%
            # utilisation base's q is capped while low_production's is not,
            # and the two still price $0.20 apart.
            gap = abs(values[name] - values["base"])
            collapsed = (
                _collapsed_note(gap, util, base_util, q >= Q_MAX and base_q >= Q_MAX)
                if gap <= COLLAPSE_TOL_USD else ""
            )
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


# --- summary.json ----------------------------------------------------------
# The component's own account of itself. A consumer reads the FILE, so every
# finding that would embarrass the model has to survive to disk: a negative
# result published beside a summary that is silent about it reads as a model
# that works.

#: Why `validated` is false, and why it is not tied to the coverage gate.
#:
#: The gate passes. It is still not validation, and the reason is measured
#: rather than cautious: the same statistic scores 18/25 for an
#: independent-day fan -- the exact error this model was rebuilt to fix,
#: which once scored 16% -- and 21/25 for the seasonless `q`, which is known
#: wrong because it predicted -$2.41 where +$1.97 realised. A gate that ranks
#: a rejected model above the shipped one cannot certify the shipped one.
#:
#: And the 18/25 is IN SAMPLE, which this string has to say outright, because
#: it is the number a consumer quotes.
#:
#: THE OUT-OF-SAMPLE HEADLINE WAS ITSELF AN OVERSTATEMENT, and correcting it
#: is what this field is now mostly for. It published "the model beats ALL
#: THREE naive rules pooled, $2.34 against $3.23, $2.78 and $2.51" as the
#: prediction result. Arithmetically true; materially misleading. The
#: predictions correlate with the outcomes at +0.061 pooled and NEGATIVELY at
#: four of the six horizons, R2 is -0.408, and the RMSE $3.24 is above the
#: realised series' own sd of $2.76. The MAE wins are what a near-constant
#: forecast does to persistence and a seasonal naive at long horizons on a
#: mean-reverting series -- measured, a single flat line at the model's own
#: average scores $2.26 and beats the model -- and on RMSE the model loses to
#: a running mean. So the correlation is stated BEFORE the MAE comparison
#: here and in the README, and the MAE comparison is never stated without it.
#:
#: It also has to say that the EARLIER holdout figure was measured on a
#: look-ahead input, because 6/11 = 0.55 and "$2.30 against $1.76" were
#: published in this field and in the README and are now withdrawn.
VALIDATED_REASON = (
    "FALSE. THE COMPONENT HAS NO DEMONSTRATED FORECASTING SKILL, and the "
    "point-in-time holdout is the strongest evidence for that call rather "
    "than against it. Over 51 origin-horizon pairs the correlation between "
    "predicted and realised is +0.06 -- indistinguishable from zero, and "
    "NEGATIVE at four of the six horizons (+0.35, +0.10, -0.11, -0.26, "
    "-0.18, -0.04), including both horizons where the error table looks "
    "best. R2 is -0.41, which is worse than a flat line at the realised "
    "mean. RMSE is $3.24 against a realised sd of $2.76, and an RMSE above "
    "the sd of the series being forecast is negative explanatory power by "
    "construction. THE MECHANISM IS THAT THE MODEL EMITS A NEAR-CONSTANT "
    "LEVEL: sd(predicted) is $1.25 against sd(realised) $2.76, and $0.22 at "
    "six months ahead, where the six forecasts span +$1.43 to +$1.94. "
    "WHAT THE MAE TABLE SAYS, AND WHAT IT IS. Pooled MAE $2.34 against $3.23 "
    "for last month's print repeated, $2.78 for the same calendar month a "
    "year earlier and $2.51 for the expanding mean of the training months, "
    "so on that one statistic the model is beneath all three. An ARTEFACT "
    "of the near-constant level, not an edge: a single flat line at the "
    "model's own mean prediction of +$0.93 -- no inputs, no fit, no "
    "correlation with anything -- scores $2.26 on the same pairs, beating "
    "the model and all three benchmarks, because Waha's monthly basis "
    "mean-reverts (lag-1 autocorrelation +0.69, -0.10 at lag 5) so "
    "persistence decays from $1.76 at one month to $4.46 at five while a "
    "flat line does not decay at all. On RMSE, which does not forgive the "
    "large errors, the model LOSES to the expanding mean -- $3.24 against "
    "$3.05, at five of the six horizons (skill -2%, -9%, -13%, -12%, -5%). "
    "Per horizon the MAE itself loses to persistence at h=1 ($2.08 against "
    "$1.76), to the expanding mean at h=3 and h=4, and to the seasonal naive "
    "at h=4. "
    "IT IS ALSO BIASED, AND DEBIASING IS NOT A REPAIR. The model prices "
    "these months at +$0.93 where they averaged -$0.45, a mean error of "
    "$1.38, which is the direction all 16 coverage misses point in. A debias "
    "is a LOCATION SHIFT and therefore cannot change the correlation at all: "
    "removing the pooled bias with hindsight leaves +0.06 untouched and "
    "takes R2 only to -0.15, still negative. It gives $2.44 MAE and $2.93 "
    "RMSE -- which does beat the expanding mean, and is not a forecast, "
    "since the correction is the mean of the errors being corrected. The two "
    "debiases a forecaster could have run are worse than just running the "
    "expanding mean: $2.62 over the errors generated so far and $3.41 over "
    "the errors whose delivery month had printed by the origin. "
    "THE CONSTRUCTION, AND A WITHDRAWAL. 51 pairs over 11 DELIVERY MONTHS "
    "(2025-12..2026-10), horizons 1-6, no fit refusals, each origin refitting "
    "both fits on the months realised through it and driving the forecast "
    "with the STEO release published by then. Coverage is 35/51 = 0.69, "
    "failing the same 0.70 bar the in-sample gate clears. The holdout figure "
    "this field published until now -- 6/11 = 0.55 coverage and MAE $2.30 "
    "against $1.76 -- WAS MEASURED ON A LOOK-AHEAD INPUT and is withdrawn: "
    "it fitted the coefficients point-in-time and then predicted each month "
    "from the nov26 STEO release's utilisation FOR THAT MONTH, near-final "
    "data nobody had at the origin, at one horizon only. "
    "THREE BOUNDS ON THE HOLDOUT ITSELF, in both directions. The effective "
    "sample is 11 delivery months and not 51 pairs: they overlap, 2026-04 is "
    "scored by five origins and missed by all five. The realised sd over the "
    "window is $2.76, so an idealised unconditional forecast would score "
    "about 0.8*sd = $2.20 in MAE and the realised mean absolute deviation is "
    "$2.31. And the TRAINING utilisation is still the nov26 view of the "
    "months before each origin: an estimate of history rather than a "
    "forecast, a far smaller leak than the one removed, and a leak. "
    "THE IN-SAMPLE GATE IS CALIBRATION, NOT PREDICTION. It passes -- 18/25 = "
    "0.72 against a 0.70 threshold on a 90% band -- and that pass is worth "
    "nothing as validation, because the same statistic was measured at 18/25 "
    "for an INDEPENDENT-DAY fan (the error this model was rebuilt to fix, "
    "which once scored 4/25 = 16%) and at 21/25 for the SEASONLESS q, which "
    "is known wrong: it predicted -$2.41 where +$1.97 realised. Coverage "
    "rewards vagueness, and a gate that ranks a rejected model ABOVE the "
    "shipped one cannot validate the shipped one. What it does establish is "
    "a floor against a catastrophically narrow fan: the first attempt's "
    "$1.30-wide band does fail it, at 8/25 = 0.32. Sign accuracy is 15/23 "
    "against persistence's 12/23, three months on 23 paired observations and "
    "about one standard error -- ahead, not a demonstration. Both of those "
    "are measured in sample, on the 25 months the curve and the basis line "
    "were fitted on, with each month's own residual one of the 25 atoms its "
    "fan resamples, so each month is partly being asked to contain itself. "
    "WHAT IS STILL WORTH HAVING HERE, stated without inflation. A MEASURED "
    "CAPACITY AND SHUT-IN FLOOR: takeaway capacity from the survey, a GOR of "
    "4.4872 Mcf/bbl observed from STEO's own Permian crude and marketed gas, "
    "and the floor those imply at -$12.8944/MMBtu, which is an economic "
    "bound on any extrapolation past the 82.2% observed utilisation top "
    "rather than a fitted number. AN UNCERTAINTY BAND OF ROUGHLY THE RIGHT "
    "WIDTH: 0.69 of months inside a nominally 0.90 band out of sample, so "
    "too narrow at its nominal level and nowhere near the 4/25 = 16% "
    "catastrophe it replaced -- usable as a spread of outcomes, not as a "
    "90% interval. AND AN HONEST GATE: a backtest that reports the "
    "statistics that make its own headline unreadable as skill, which is the "
    "only reason the overstatement above was catchable at all. "
    "WHAT IT IS NOT GOOD FOR is a directional or level view on Waha at any "
    "horizon from one to six months. Validation would need out-of-sample "
    "months in which the predictions move with the outcomes at all, "
    "point-in-time training vintages and the monthly index the basis "
    "actually settles against; we have none of the three."
)


def _fitted_parameters(qfit: QFit, basisfit: BasisFit) -> list[dict]:
    """Every number this component estimated from the 25-month panel.

    Seven on 25 observations, and the budget is the point: three for the
    congestion curve, one for the overdispersion, two for the basis line, and
    the residual pool counted as one. That last count is a CONVENTION and is
    recorded as one -- the pool is 25 numbers, and calling it a single
    parameter is the most generous reading available, not a measurement.
    """
    return [
        {
            "name": "q.intercept",
            "value": round(qfit.intercept, 4),
            "scale": "log-odds of a binding day",
            "fitted_on": f"{qfit.n} months, day-weighted logit",
        },
        {
            "name": "q.slope",
            "value": round(qfit.slope, 4),
            "scale": "log-odds per unit of utilisation",
            "fitted_on": f"{qfit.n} months, day-weighted logit",
            "note": (
                "about 0.41 log-odds per utilisation POINT, which is the "
                "steepness that makes the threshold a threshold. It is "
                "identified over 72.7-82.2% non-summer utilisation and the "
                "forecast rides it to 94%."
            ),
        },
        {
            "name": "q.summer_coef",
            "value": round(qfit.summer_coef, 4),
            "scale": "log-odds shift, July-October",
            "fitted_on": f"{qfit.n} months, day-weighted logit",
            "note": (
                "summer averages 17.4% negative days (31/178 day-weighted, "
                "20.0% as a month-mean) against 46.6% (150/322) otherwise. "
                "Dropping this term is the single most expensive mistake "
                "available here: -$2.41 predicted where +$1.97 realised."
            ),
        },
        {
            "name": "dispersion.overdispersion",
            "value": OVERDISPERSION,
            "scale": f"multiple of the binomial width at {DAYS_REF} prints",
            "fitted_on": "500 daily prints over 25 months",
            "note": (
                "realised monthly-share sd 0.379 against 0.108 if days were "
                "independent. The aggregate shadow of lag-1 autocorrelation "
                "+0.844 and binding runs averaging 10.1 days."
            ),
        },
        {
            "name": "basis.intercept",
            "value": round(basisfit.intercept, 4),
            "scale": "$/MMBtu at share 0",
            "fitted_on": f"{basisfit.n} months, least squares",
        },
        {
            "name": "basis.slope",
            "value": round(basisfit.slope, 4),
            "scale": "$/MMBtu per unit of binding share",
            "fitted_on": f"{basisfit.n} months, least squares",
            "note": (
                f"R2 {round(basisfit.r2, 4)} on the share. The same panel "
                "gives R2 0.047 regressing price on utilisation directly, "
                "0.172 with a summer control -- which is the whole reason "
                "this model has three stages instead of one."
            ),
        },
        {
            "name": "basis.residuals",
            "value": basisfit.n,
            "scale": "atoms in the empirical residual pool",
            "fitted_on": f"{basisfit.n} months",
            "note": (
                "resampled rather than summarised by a Gaussian, because the "
                f"worst residual is -$2.94 and the sd is "
                f"${round(basisfit.residual_sd, 2)}. Counted as ONE parameter "
                "by convention; it is 25 numbers, and it is the reason no "
                "simulated path can print worse than the worst month ever "
                "observed."
            ),
        },
    ]


def _chosen_not_fitted() -> list[dict]:
    """The constants, so the parameter budget cannot be met by relabelling.

    A number hard-coded in a module is still a number somebody chose, and
    several of these move the output more than the fitted parameters do --
    `Q_MAX` is why the fan stops widening, and the oil netback sets the floor
    the whole extrapolation leans on.
    """
    return [
        {
            "name": "congestion.Q_MAX",
            "value": Q_MAX,
            "why": (
                "a cap, not an estimate: an uncapped curve reaches q = 0.998 "
                "by 95% utilisation, a claim of certainty the panel "
                "contradicts where it can be checked. It is also the direct "
                "cause of the frozen fan above 87% utilisation."
            ),
        },
        {
            "name": "dispersion.DAYS_REF",
            "value": DAYS_REF,
            "why": (
                "the panel's mean prints per month. It sets what '3.5x wider' "
                "is wider THAN, so changing it rescales the variance."
            ),
        },
        {
            "name": "floor.OIL_NETBACK_USD_BBL",
            "value": OIL_NETBACK_USD_BBL,
            "why": "a stated assumption, never measured. $40 moves the floor "
                   "to -$8.60 and $80 to -$17.19.",
        },
        {
            "name": "floor.MMBTU_PER_MCF",
            "value": MMBTU_PER_MCF,
            "why": "unit conversion, not an estimate.",
        },
        {
            "name": "supply_fetch.DRY_FACTOR",
            "value": supply_fetch.DRY_FACTOR,
            "why": (
                "the marketed-to-dry conversion, a fixed scalar rather than "
                "a per-month measurement. It is applied here because "
                "runs/supply.csv publishes STEO MARKETED gas under the "
                "contract's `Supply` name -- 31.201 Bcf/d for 2026-12 where "
                "dry is 23.806 -- and takeaway capacity moves dry gas. "
                "Without the conversion every scenario prints above 100% "
                "utilisation. Local demand is no longer on this list: it is "
                "read per scenario from the demand and power components."
            ),
        },
        {
            "name": "congestion.MIN_PRINTS_PER_MONTH",
            "value": MIN_PRINTS_PER_MONTH,
            "why": "the month-inclusion rule. 56 months clear it out of 71.",
        },
        {
            "name": "congestion.SHARE_CLIP",
            "value": SHARE_CLIP,
            "why": (
                "13 of the 25 months sit exactly at a share of 0 or 1, where "
                "the logit is undefined, so they are clipped to +-6.9 "
                "log-odds. That clip SETS THE SLOPE and is invisible in every "
                "diagnostic the fit reports: measured on this panel the "
                "utilisation slope is 29.4 at 1e-2, the shipped 40.9 at 1e-3, "
                "52.4 at 1e-4 and 75.4 at 1e-6, while the half-binding point "
                "stays at 79.3% throughout. A number that moves the extrapo"
                "lation to 94% by a factor of two and leaves no trace in the "
                "reported fit is the clearest case in this list for why the "
                "list exists."
            ),
        },
        {
            "name": "congestion.SUMMER_MONTHS",
            "value": list(SUMMER_MONTHS),
            "why": (
                "which months carry the season term at all, and therefore "
                "which months the most expensive term in the model applies "
                "to. July-October: the two Octobers in the panel are the "
                "shoulder rather than the peak, and three of the gate's seven "
                "misses are September and October months the curve says "
                "essentially cannot bind. Dropping October takes the "
                "utilisation slope from 40.9 to 46.3, the summer shift from "
                "-5.91 to -7.13 and the half-binding point from 79.3% to "
                "79.9%. A calendar convention, not an estimate."
            ),
        },
        {
            "name": "publish.LOOSE_FLOOR / publish.BINDING_CEILING",
            "value": [LOOSE_FLOOR, BINDING_CEILING],
            "why": (
                "midpoints between the measured non-summer regime means "
                "(+$1.57, +$0.65, -$3.15). Derived from measurements, not "
                "fitted to them -- no classifier was estimated."
            ),
        },
        {
            "name": "backtest.COVERAGE_THRESHOLD",
            "value": COVERAGE_THRESHOLD,
            "why": (
                "the bar the gate is scored against. See `validated_reason`: "
                "clearing it is not evidence, and `validated` stays false."
            ),
        },
        {
            "name": "backtest.COVERAGE_BAND",
            "value": COVERAGE_BAND,
            "why": (
                "the interval the gate scores containment on, and it moves "
                "the only number this component reports as evidence more than "
                "the threshold beside it does. Measured on this panel at seed "
                "7: 13/25 on a 50% band, 18/25 on 80% and on the shipped 90%, "
                "24/25 = 0.96 on 95%. So the headline can be taken from a "
                "fail to a near-perfect pass by editing a constant, which is "
                "the second reason -- after `validated_reason` -- that the "
                "share is not a certificate. 90 rather than 95 because the "
                "p02 and p98 of a 25-atom bootstrap are the two worst "
                "measured numbers the fan produces."
            ),
        },
        {
            "name": "publish.COMPONENT_FILES",
            "value": list(COMPONENT_FILES),
            "why": (
                "which published scenarios each price is computed from. This "
                "entry replaced PRODUCTION_SCENARIO_BCF_D = 0.80 and "
                "WEATHER_SCENARIO_BCF_D = 0.35, two shifts lifted from "
                "pricing-output-fixture because the risk model had been "
                "built against those magnitudes: four of the nine scenarios "
                "used to be exactly as wide as two numbers nobody had "
                "estimated. They are now as wide as the components say, "
                "which is WIDER on production (2.14 Bcf/d between high and "
                "low, against 1.60) and far NARROWER on weather (0.042, "
                "against 0.70). power_observed.csv rather than power.csv, "
                "so the forecast's numerator is the same quantity the panel "
                "was fitted on."
            ),
        },
    ]


def tail_bound(basisfit: BasisFit) -> float:
    """The worst BASIS any path can print, $/MMBtu.

    `intercept + slope + min(residual)`: a share of 1.00, and the worst of
    the residual atoms. Henry Hub does not appear, which is the whole point --
    the bound a risk model should hold is on the basis, and the outright
    bound is this plus the forward. The component published the outright one
    unconditionally for two commits ("the tail cannot print worse than
    -$5.90, to the cent") and the shipped run falsified it at -$6.429 in
    2027-04, where the forward is $2.466 rather than the $3.00 reference the
    panel's basis was taken against.

    The shut-in clip can only make this shallower, and only below a -$4.00
    forward, so it is not part of the bound at any forward anyone quotes.
    """
    return float(
        basisfit.intercept + basisfit.slope + basisfit.residuals.min()
    )


def _known_limits(
    floor_usd: float, gor_mcf_bbl: float, basis_bound: float
) -> list[str]:
    """Ten limits, each measured. A consumer who reads only this list should
    still know what the fan cannot do -- which is why the tenth is here: a
    reader who stopped at nine would not know that the coverage figure beside
    them is in-sample, nor that the holdout's MAE is no better than a forecast
    that knew only the window's own mean."""
    return [
        "THE FAN STOPS WIDENING ABOVE 87% UTILISATION. p05-p95 is $3.8225 at "
        "87%, 88%, 90%, 94% and 100% alike. Mechanism: q is capped at "
        f"{Q_MAX}, and at q = {Q_MAX} the Beta returns a share of exactly 1.0 "
        "on 61.86% of draws, so p05 becomes a pure order statistic over the "
        "25 residual atoms. Precisely: above 88.8% utilisation q returns "
        "exactly Q_MAX, so equality up there is input identity rather than a "
        "finding; the genuine granularity freeze is 87.0-88.5%, where q still "
        "moves (0.959 to 0.977) and the band does not. The real fix is "
        "propagating regression-coefficient uncertainty into the draw, which "
        "is out of scope for this panel.",
        "THE NAMED SCENARIOS COLLAPSE IN THE LIVE REGIME. Measured spread "
        "between warm, cold, high_production and low_production at 20,000 "
        "paths, seed 7: $0.52 at 86.9% utilisation, $0.20 at 89.8%, and "
        "exactly $0.0000 at 94% -- up there all five utilisation paths return "
        "the identical q, so the five fans are one distribution and the five "
        "published numbers are one number. That zero is exact because every "
        "scenario's fan is drawn from the same generator state (common random "
        "numbers), so two scenarios differ by their utilisation and by "
        "nothing else; before that, the capped case printed a $0.14 spread "
        "that was 100% sampling noise. The slip-versus-land distinction "
        "survives only because the LAND case sits at 73-80%, below the cap.",
        "THE TAIL BOUND IS ON THE BASIS, AND THE OUTRIGHT ONE MOVES WITH "
        f"HENRY HUB. No path's BASIS can print worse than "
        f"-${abs(basis_bound):.4f} "
        "= intercept + slope at a share of 1.00 + the worst of the 25 "
        "residuals, because 25 atoms cannot produce a 26th. That is the "
        "forward-independent invariant and it is what a tail metric should be "
        "provisioned against. The OUTRIGHT bound is that number PLUS whatever "
        "Henry Hub is quoted at, so the -$5.90 this component used to publish "
        "unconditionally is only its value at a $3.00 reference: the shipped "
        "run prints -$6.429 in 2027-04, where the forward is $2.466. "
        "`tail_bound_usd_mmbtu` carries the outright bound per month of this "
        "run. The shut-in clip is not what holds any of this up -- it could "
        f"only bite below a -${abs(floor_usd - basis_bound):.2f} forward.",
        "THE SETTLEMENT REFERENCE IS WRONG AND WE KNOW IT. Anchors use the "
        "arithmetic mean of daily spot prints; `BWAHM ... AMRX Index` settles "
        "against a monthly index (Inside FERC first-of-month). The "
        "realised-minus-forward gap correlates -0.905 with the share of days "
        "below zero, so the apparent forward bias is this mismatch and not "
        "mispricing. Every forward comparison inherits it.",
        "NO DEMONSTRATED EDGE OVER THE FORWARD. Per-horizon t-statistics on "
        "non-overlapping samples with a summer control: +0.56, -0.33, -1.17, "
        "-1.99, -1.36, -1.10. None significant, and the sign is wrong at "
        "h = 1. The pooled -2.06 that looked significant came from treating "
        "108 overlapping origin-horizon pairs as independent when there were "
        "18 delivery months.",
        "EVERY FORECAST EXTRAPOLATES. The highest utilisation ever observed "
        "in a non-summer month is 82.2% (86.6% in a summer month that printed "
        "almost no negative days). The live forecast runs 86.9% now and "
        "87-94% through 2027 if the next capacity lump slips.",
        "HENRY HUB IS NEVER MODELLED -- it is taken from the forward, so no "
        "HH forecast error enters. A year-on-year rule would have been the "
        "worst of four naive rules: MAE $1.516 against $0.490 for a "
        "one-month lag, measured on 346 months of EIA spot.",
        "THERE IS NO OPTIMISATION, AND THAT IS DELIBERATE. The LP whose dual "
        "we want -- max flow s.t. flow <= capacity -- has a dual of 0 when "
        "slack and unbounded when binding, because supply is inelastic and "
        "there is no demand curve. The correct formulation is a stochastic "
        "daily dispatch whose EXPECTED dual is smooth, and it needs daily "
        "available capacity that 76.5% of the basin does not publish. q plus "
        "the Beta draw is an empirical stand-in for that expectation.",
        f"THE GOR FLOOR MOVES. The trailing-{TRAILING_MONTHS} GOR window "
        f"({round(gor_mcf_bbl, 2)} Mcf/bbl) falls inside STEO's FORECAST "
        f"months, so ${round(floor_usd, 2)} is not a constant of nature: it "
        "shifts with each EIA revision and with the oil netback assumption "
        f"(${OIL_NETBACK_USD_BBL:.0f}/bbl, a stated assumption). Rising GOR "
        "raises the floor toward zero -- curtailment arrives sooner rather "
        "than ever-deeper negative prices.",
        "THERE IS NO DEMONSTRATED FORECASTING SKILL, AND THE COVERAGE GATE "
        "IS IN SAMPLE. The point-in-time holdout -- the `out_of_sample` "
        "block -- scores 51 pairs over 11 DELIVERY MONTHS, 2025-12..2026-10, "
        "and the predictions carry no information about the outcomes: "
        "correlation with realised +0.06 pooled and NEGATIVE at four of six "
        "horizons (+0.35, +0.10, -0.11, -0.26, -0.18, -0.04), R2 -0.41, and "
        "RMSE $3.24 above the realised series' own sd of $2.76. The model "
        "emits a near-constant level: sd(predicted) $1.25 against "
        "sd(realised) $2.76, and $0.22 at six months out. Pooled MAE $2.34 "
        "does come in under all three naive rules ($3.23 persistence, $2.78 "
        "same month last year, $2.51 expanding mean) AND THAT IS AN ARTEFACT "
        "OF THE NEAR-CONSTANT LEVEL -- a single flat line at the model's own "
        "average of +$0.93 scores $2.26 on the same pairs and beats both the "
        "model and all three benchmarks, because the series mean-reverts and "
        "persistence decays from $1.76 at one month to $4.46 at five. On "
        "RMSE the model LOSES to the expanding mean, $3.24 against $3.05, at "
        "five of six horizons; per horizon the MAE loses to persistence at "
        "h=1, to the expanding mean at h=3 and h=4 and to the seasonal naive "
        "at h=4. It is biased $1.38 (pricing +$0.93 where reality averaged "
        "-$0.45) and debiasing cannot help, since a location shift leaves "
        "the correlation at +0.06 and R2 negative. Coverage is 0.69, failing "
        "the same 0.70 bar the in-sample 18/25 = 0.72 clears -- and that "
        "18/25 is measured on the same 25 months the curve and the basis "
        "line were fitted on, so it is calibration, not prediction. "
        "Realised sd over the window is $2.76, so even an idealised "
        "unconditional forecast scores about $2.20 and the realised mean "
        "absolute deviation is $2.31. The curve is also not one model across "
        "the origins -- the utilisation slope swings 4.7x, 19.55 to 92.12 -- "
        "so the fitted parameters above are one draw from a spread this "
        "panel does not pin down. TWO EARLIER VERSIONS OF THIS ENTRY ARE "
        "WITHDRAWN BY NUMBER: 6/11 = 0.55 and $2.30 against $1.76, from a "
        "backtest whose forecast input was the nov26 release's utilisation "
        "for the month being forecast, i.e. look-ahead, at one horizon; and "
        "the claim that the corrected $2.34 'beats all three naive rules', "
        "which is arithmetically true and was published with no correlation "
        "beside it. What remains optimistic here: the TRAINING utilisation "
        "is still the nov26 view of the months before each origin, and the "
        "magnitude comparison carries a flat $3.00 Henry Hub where the two "
        "price-based baselines inherit the realised one, which cannot be "
        "netted out without a monthly Henry Hub history this repo does not "
        "have.",
    ]


def write_summary(
    path: str | Path,
    panel: pd.DataFrame,
    qfit: QFit,
    basisfit: BasisFit,
    util_by_scenario: Mapping[str, Mapping[str, float]],
    *,
    rng: np.random.Generator,
    today: datetime.date,
    source_vintage: datetime.date,
    paths: int = PATHS,
    hh_reference: float | np.ndarray | None = None,
) -> Path:
    """Write `summary.json` -- the component's own account of itself.

    Four things have to survive to disk, because a consumer reads the file
    and not the source.

    **The parameter count.** Seven estimates on 25 observations, named one by
    one, beside the constants that were chosen rather than fitted. Without
    the second list the budget is satisfied by moving a parameter into a
    module constant, and two of those constants -- `Q_MAX` and the oil
    netback -- move the published fan more than the fitted parameters do.

    **That `validated` is false, and why.** It is hard-coded, NOT tied to
    `coverage["passes"]`, and the two are deliberately both in the file so a
    reader can see the gate passing and the component declining to count it.
    The gate scores 18/25 for the shipped model, 18/25 for the independent-day
    fan it was rebuilt to replace, and 21/25 for the seasonless `q` that is
    known wrong -- so it ranks a rejected model above this one and cannot
    validate anything. See `VALIDATED_REASON`.

    **That the gate is IN SAMPLE, and what happens when it is not.** The
    `coverage` block and the `out_of_sample` block ship side by side because
    the comparison is the finding and neither number means much alone: 18/25
    = 0.72 fitting on all 25 months and scoring all 25, against 0.69
    refitting at each origin, driving each forecast with the STEO release
    that origin could read, and scoring 1 to 6 months ahead -- which fails
    the same 0.70 bar.

    **And that the holdout shows NO FORECASTING SKILL, which is the strongest
    evidence in the file for the line above.** It carries the magnitude the
    gate refuses to report in sample, and it carries the diagnostics that
    make that magnitude readable: correlation with realised +0.06 and
    negative at four of six horizons, R2 -0.41, RMSE $3.24 above the realised
    sd of $2.76, sd(predicted) $1.25. Its MAE of $2.34 against $3.23, $2.78
    and $2.51 is reported BENEATH the correlation and never without it,
    because a flat line at the model's own average scores $2.26 and beats it
    -- the MAE table is what a near-constant forecast does to those
    benchmarks, and MAE alone is what let it be published as a result for
    three commits.

    **That every forecast month is an extrapolation.** The congestion slope is
    identified over 72.7-82.2% non-summer utilisation and the forecast rides
    it to 94%, so `max_observed_utilisation` and the scenario range are
    recorded side by side rather than left to a reader to notice.

    The gate is RUN here rather than accepted as an argument. Taking a
    coverage dict from the caller would let a summary publish a result
    measured on months the model was never scored against, which is the
    failure a summary file exists to prevent.

    `source_vintage` is the input observation date, as everywhere else in this
    component: `contract.require_fresh` reads that field and nothing else.
    `hh_reference` is passed straight through to the gate, which otherwise
    recovers it from the fit's own residuals -- a stated series beats an
    inferred one, and a genuine per-month reference cannot be told apart from
    a corrupted recovery.
    """
    if source_vintage > today:
        raise ValueError(
            f"source_vintage {source_vintage.isoformat()} is after the run "
            f"date {today.isoformat()}: an input cannot have been observed "
            f"after the run that read it, so these two arguments are the "
            f"wrong way round."
        )
    if not util_by_scenario:
        raise ValueError(
            "no utilisation paths given, so there is no forecast range to "
            "record. The extrapolation beyond 82.2% observed utilisation is "
            "the caveat this file exists to carry, and a summary that omits "
            "it reads as a model operating inside its support."
        )

    gate = coverage_gate(
        panel, qfit, basisfit, rng=rng, paths=paths, hh_reference=hh_reference
    )
    direction = sign_accuracy(panel, qfit, basisfit, hh_reference=hh_reference)
    # A FRESH generator at the same seed, following `run` below: the
    # out-of-sample share is quoted in `validated_reason` and in the README,
    # so it has to be reproducible from the house seed on its own rather than
    # depending on how many draws the gate happened to take first.
    # Rebuilding from the caller's own SeedSequence is what makes it the same
    # seed rather than merely a different one.
    holdout = out_of_sample(
        panel,
        rng=np.random.default_rng(rng.bit_generator.seed_seq),
        # `paths` is NOT forwarded, and that is deliberate: the holdout's own
        # default is 8,000 because it draws 51 fans rather than one month's,
        # and the figures it produces are quoted in `validated_reason`, in
        # `known_limits` and in the README. They have to be reproducible from
        # the house seed alone rather than moving with whatever path count a
        # caller asked the published fan for.
        # The scalar the gate scored on, recovered from the fit's own
        # residuals when it was not stated. Taking it from the gate rather
        # than defaulting means the two measurements cannot end up on
        # different Henry Hub levels; a per-month reference arrives here as a
        # list and `out_of_sample` refuses it, which is correct until one is
        # actually wired in.
        hh_forward=gate["hh_reference"],
    )

    util = panel["util"].to_numpy(float)
    summer = panel["summer"].to_numpy(bool)
    # The non-summer top, because that is the range the slope every winter
    # forecast month rides is identified over. The summer months reach 86.6%
    # but carry the seasonal term and printed 17.4% negative days, so they
    # say nothing about where a winter month at 86.6% would price.
    observed_max = float(util[~summer].max())

    forecast = [
        float(value)
        for by_month in util_by_scenario.values()
        for value in by_month.values()
    ]
    months_above = sorted(
        month
        for month in {m for by_month in util_by_scenario.values() for m in by_month}
        if max(
            float(by_month[month])
            for by_month in util_by_scenario.values()
            if month in by_month
        )
        > observed_max
    )

    floor_usd = shut_in_floor()
    gor_mcf_bbl = gor()
    basis_bound = tail_bound(basisfit)

    body = {
        "component": "WahaPrice",
        "components": ["WahaPrice", "WahaBasis"],
        "node": NODE,
        "issued_at": today.isoformat(),
        "source_vintage": source_vintage.isoformat(),
        "validated": False,
        "validated_reason": VALIDATED_REASON,
        "observations": int(len(panel)),
        "parameter_budget": 7,
        "fitted_parameters": _fitted_parameters(qfit, basisfit),
        "chosen_not_fitted": _chosen_not_fitted(),
        "max_observed_utilisation": round(observed_max, 6),
        "max_observed_utilisation_any_season": round(float(util.max()), 6),
        "observed_utilisation_range": [
            round(float(util.min()), 6), round(float(util.max()), 6)
        ],
        "forecast_utilisation_range": [
            round(min(forecast), 6), round(max(forecast), 6)
        ],
        "months_above_observed_utilisation": months_above,
        "extrapolation_note": (
            f"the congestion slope is identified over "
            f"{util[~summer].min():.1%}-{observed_max:.1%} non-summer "
            f"utilisation; {len(months_above)} of "
            f"{len({m for b in util_by_scenario.values() for m in b})} "
            f"forecast months sit above that top in at least one scenario. "
            f"Every one of them is an extrapolation, and the only thing "
            f"bounding it is the economic floor, not the price history."
        ),
        "shut_in_floor_usd_mmbtu": round(floor_usd, 4),
        "gor_mcf_per_bbl": round(gor_mcf_bbl, 4),
        "henry_hub": (
            "taken from the forward curve and never modelled, so no Henry Hub "
            "forecast error enters. The modelled quantity is the basis; "
            "WahaPrice = HH_forward + basis."
        ),
        "paths_per_month": paths,
        "coverage": gate,
        # Beside the gate, never instead of it, and the comparison is the
        # finding: the gate is in sample and passes, the holdout is out of
        # sample and fails. A file carrying only the first would publish
        # calibration as though it were prediction.
        "out_of_sample": holdout,
        "sign_accuracy": direction,
        # The bound a tail metric should hold, and the one the component got
        # wrong: it is on the BASIS and is forward-independent. The outright
        # bound is this plus the month's own forward -- see `tail_bound`.
        "tail_bound_basis_usd_mmbtu": round(basis_bound, 4),
        "known_limits": _known_limits(floor_usd, gor_mcf_bbl, basis_bound),
    }

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, indent=2) + "\n")
    return path


# --- the run ---------------------------------------------------------------
# One command that produces the deliverable: the contract CSV, the per-path
# file, `monte_carlo.png` and `summary.json`, from inputs this component
# resolves itself. Until this existed the component was a library nothing
# drove, and the Monte Carlo chart the whole model is for did not get built.
#
# The two forecast inputs come from outside the model and neither has a
# single right source, which is why they are resolved HERE rather than
# anywhere a test or a fit could reach:
#
#   * utilisation is rebuilt from STEO marketed gas and the net_exports
#     capacity survey -- the same two series `congestion.monthly_panel`
#     divides for the panel's own denominator, so the forecast's utilisation
#     and the regression's cannot drift apart;
#   * Henry Hub is the Bloomberg forward drop net storage already keeps. It
#     is never modelled (see the module docstring), so it enters as quoted.

#: The Bloomberg forward drop, kept by net storage and read in place rather
#: than copied: a second copy is a copy that can go stale against the one the
#: storage schedule is solved on.
HH_CURVE_DIR = Path(__file__).resolve().parents[2] / "net-storage" / "data"

#: The house seed. The p05 and p95 move about three cents across seeds at
#: 20,000 paths, and those two numbers are what the forecast is read off, so
#: a run nobody can reproduce is not a forecast.
SEED = 7

#: The component contract files each scenario's quantities are read from.
#: `power_observed.csv` rather than `power.csv`: the observed calibration is
#: the one anchored on EIA-923's measured burn through `observed_burn_scale`,
#: and it is what `pricing/history.py` replays for the panel. Mixing the raw
#: calibration into the forward path while the panel used the observed one
#: would make the regression's numerator and the forecast's numerator two
#: different quantities -- the exact drift this component's docstrings keep
#: warning about.
COMPONENT_DIR = Path(__file__).resolve().parents[2] / "runs"
COMPONENT_FILES: tuple[str, ...] = (
    "supply.csv",
    "demand.csv",
    "power_observed.csv",
    "net_storage.csv",
)


def _assembled_components(component_dir: str | Path = COMPONENT_DIR):
    """The four components' published scenarios, as one balance frame."""
    component_dir = Path(component_dir)
    paths = [component_dir / name for name in COMPONENT_FILES]
    absent = [str(path) for path in paths if not path.exists()]
    if absent:
        raise SystemExit(
            f"missing component contract file(s): {', '.join(absent)}. Every "
            f"scenario's price is computed from that scenario's own published "
            f"quantities, so a missing component is not something to fill in "
            f"with a shift -- filling it in with a shift is what this "
            f"component used to do."
        )
    return balance.assemble(paths)


def component_months(component_dir: str | Path = COMPONENT_DIR) -> list[str]:
    """The monthly delivery periods every component publishes, sorted."""
    frame = _assembled_components(component_dir).reset_index()
    monthly = frame[frame["period_type"].isin(("bom", "month"))]
    return sorted(set(monthly["period"]), key=_month_key)


def utilisation_paths(
    months: list[str],
    component_dir: str | Path = COMPONENT_DIR,
    survey_date: datetime.date = CAPACITY_SURVEY_DATE,
) -> dict[str, dict[str, float]]:
    """Base and the four named scenarios, each from its OWN quantities.

    `(dry production - local demand - net storage) / takeaway capacity`, the
    balance identity's own arithmetic, taken separately for every scenario
    the components publish. `high_production` is the supply component's
    high_production path; `warm` is the demand component's warm path. Neither
    is base plus a number chosen here.

    What that replaced: `+/-0.80` Bcf/d on production and `+/-0.35` on local
    demand, both lifted from `pricing/pricing-output-fixture` because the risk
    model had been built against those magnitudes. Four of the nine published
    scenarios were exactly as wide as two numbers nobody had estimated.

    **The published spreads are not the same size as the deleted constants,
    and the weather one is far narrower.** The demand component's own warm
    and cold paths differ by about 0.042 Bcf/d against the constant's 0.70,
    so the warm/cold price band narrows by roughly that ratio. That is the
    components speaking instead of a fixture, and it is the honest width.
    Production goes the other way: 2.14 Bcf/d between high and low against
    the constant's 1.60.

    The percentile scenarios are deliberately absent. `p05` through `p95`
    are read off the base fan, because this model's band is its own
    simulated price uncertainty at a given quantity -- a different thing
    from the components' quantity uncertainty, and not addable to it.
    `_check_scenarios` refuses them for that reason.

    `survey_date` is pinned to `CAPACITY_SURVEY_DATE` for the reason stated
    there: `capacity.monthly` refuses a stale survey, and the earliest
    documented-but-unmodelled addition comes due 2026-12, so a date resolved
    from the calendar would turn this run red for a reason that has nothing
    to do with the price model.
    """
    frame = _assembled_components(component_dir).reset_index()
    frame = frame[frame["period_type"].isin(("bom", "month"))]

    wanted = list(months)
    published = set(frame["period"])
    blind = [month for month in wanted if month not in published]
    if blind:
        raise SystemExit(
            f"the components do not publish {blind}. Utilisation is the only "
            f"thing in this model that moves the basis, so a month without it "
            f"cannot be priced -- and carrying a neighbour's level forward "
            f"would publish an invented congestion level under a real "
            f"month's label."
        )

    index = pd.PeriodIndex([pd.Period(month, freq="M") for month in wanted])
    takeaway = capacity.monthly(
        index.min(), index.max(), today=survey_date
    ).reindex(index)

    paths: dict[str, dict[str, float]] = {}
    for scenario in ("base", *NAMED_SCENARIOS):
        rows = frame[frame["scenario"] == scenario].set_index("period")
        if rows.empty:
            raise SystemExit(
                f"no component rows for scenario {scenario!r}. A scenario "
                f"that silently repeated base would read downstream as a "
                f"view of nil rather than as no view at all."
            )
        by_month: dict[str, float] = {}
        for month, period in zip(wanted, index):
            # runs/supply.csv publishes MARKETED gas under the contract's
            # `Supply` name; capacity moves dry gas. See the DRY_FACTOR entry
            # in `_chosen_not_fitted` and the strict-xfail guard in
            # pricing/tests/test_history.py.
            dry = float(rows.at[month, "Supply"]) * supply_fetch.DRY_FACTOR
            egress = (
                dry
                - float(rows.at[month, "local_demand"])
                - float(rows.at[month, "NetStorage"])
            )
            by_month[month] = egress / float(takeaway[period])
        paths[scenario] = by_month
    return paths


def hh_forward_strip(
    origin: datetime.date, curve_dir: str | Path = HH_CURVE_DIR, months: int = 6
) -> tuple[dict[str, float], datetime.date]:
    """The Henry Hub forward strip knowable at `origin`, and its quote date.

    Returns `{"YYYY-MM": $/MMBtu}` for the nearest `months` delivery months
    strictly after `origin`'s month, each taken from the most recent print
    dated on or before `origin`, plus the latest of those print dates -- the
    real observation date of this input, which belongs in `source_vintage`.

    Net storage's `curve.load_curve` and `strip_as_of` are deliberately NOT
    reused, and the reason is worth stating rather than discovering: both
    reach the Henry Hub leg through `frame.last`, which resolves to the
    column on pandas 3 (net storage's pin) and to the deprecated DataFrame
    method on the 2.3.3 this component pins. `strip_as_of` also requires a
    Waha basis quote for every month it returns, which this component does
    not need and must not depend on -- the basis is the thing being
    forecast. The per-file reader is shared; the strip arithmetic is four
    lines and is done here.
    """
    curve = _load_sibling_component(
        "waha_price_curve",
        Path(__file__).resolve().parents[2] / "net-storage" / "src" / "curve.py",
    )
    files = sorted(Path(curve_dir).glob("*.xlsx"))
    # The Henry Hub leg only, and filtered per file rather than after the
    # concat. The drop includes a Waha spot export whose `delivery_month` is
    # empty by construction -- it is a spot series, not a contract -- and
    # concatenating an all-NA column makes pandas warn about a dtype rule
    # about to change. Dropping the legs this function does not read is both
    # the fix and what the function meant in the first place.
    wanted = ["as_of", "delivery_month", "leg", "last"]
    frames = [curve._read(path)[wanted] for path in files]
    frames = [f[f.leg == "hh"] for f in frames]
    frames = [f for f in frames if not f.empty]
    if not frames:
        raise SystemExit(
            f"no Henry Hub contract exports in {curve_dir} -- only basis or "
            f"spot. Henry Hub is never modelled here, so the forward leg has "
            f"to come from the drop."
        )
    tidy = pd.concat(frames, ignore_index=True)

    stamp = pd.Timestamp(origin)
    quotes = tidy[
        tidy["last"].notna()
        & (tidy.as_of <= stamp)
        & (tidy.delivery_month > stamp.to_period("M"))
    ]
    if quotes.empty:
        raise SystemExit(
            f"no Henry Hub forward quote in {curve_dir} is dated on or before "
            f"{origin.isoformat()} for a month after it. Henry Hub enters "
            f"every path additively and is never modelled here, so without "
            f"the strip there is no price to publish."
        )
    latest = quotes.loc[quotes.groupby("delivery_month")["as_of"].idxmax()]
    latest = latest.sort_values("delivery_month").head(months)
    strip = {
        str(row.delivery_month): float(row.last) for row in latest.itertuples()
    }
    return strip, latest["as_of"].max().date()


def run(
    out: str | Path,
    today: datetime.date,
    source_vintage: datetime.date,
    *,
    paths: int = PATHS,
    seed: int = SEED,
    curve_dir: str | Path = HH_CURVE_DIR,
    release: str = STEO_RELEASE,
    hh_reference: float = 3.00,
) -> dict:
    """Everything from the raw inputs to the four files, and the summary dict.

    Writes `waha_price.csv` (the contract, validated on the way out by
    `contract.write_forecast`), `waha_price_paths.csv` (one row per path per
    month, in the column names the risk model's fixture uses),
    `monte_carlo.png` and `summary.json`.

    `source_vintage` is the date the INPUTS were observed and is required
    here exactly as it is in `to_contract`: `contract.require_fresh` reads
    that field and nothing else, so a run date in it makes a stale strip
    report as fresh. The Henry Hub quote date this run actually read is
    reported beside it rather than substituted for it, because the spot
    history and the STEO release have observation dates of their own and the
    vintage has to be the oldest claim, not the newest.

    `hh_reference` is the Henry Hub level the 25-month panel's basis is taken
    against. A scalar, because no monthly Henry Hub history is wired into
    this repo; `price.py` explains what that costs -- Henry Hub's own
    movement over the panel stays in the residuals and is bootstrapped back
    into the fan, making it a little wider than a true basis fan.
    """
    out = Path(out)
    curve_dir = Path(curve_dir)

    absent = [
        str(source) for source in (Path(WAHA_SPOT_XLSX), curve_dir)
        if not source.exists()
    ]
    if absent:
        raise SystemExit(
            f"missing input(s): {', '.join(absent)}. This component reads the "
            f"Waha spot history and the Bloomberg forward drop in place from "
            f"their owning components rather than keeping copies, so a moved "
            f"or unmounted path stops the run instead of silently shortening "
            f"the panel or the strip."
        )
    if not sorted(curve_dir.glob("*.xlsx")):
        raise SystemExit(
            f"no Bloomberg .xlsx exports in {curve_dir}. Henry Hub is never "
            f"modelled here -- it is read from the forward -- so an empty "
            f"drop leaves nothing to add the basis to."
        )

    panel = monthly_panel(release=release, **panel_inputs(BALANCE_START, BALANCE_END))
    qfit = fit(panel)
    basisfit = fit_basis(panel, hh_reference=hh_reference)

    hh_forward, quote_date = hh_forward_strip(today, curve_dir)
    util_by_scenario = utilisation_paths(sorted(hh_forward, key=_month_key))

    frame = scenario_frame(
        util_by_scenario, hh_forward, qfit, basisfit,
        paths=paths, rng=np.random.default_rng(seed),
    )
    rows = to_contract(frame, today, source_vintage)
    # A fresh generator at the same seed: `scenario_frame` draws its base fan
    # first and from the entry state, so this reproduces that fan exactly and
    # the chart shows the draws the contract band was read off.
    drawn = paths_frame(
        util_by_scenario["base"], hh_forward, qfit, basisfit,
        paths=paths, rng=np.random.default_rng(seed),
        issued_at=today, source_vintage=source_vintage,
    )

    out.mkdir(parents=True, exist_ok=True)
    contract.write_forecast(rows, out / "waha_price.csv")
    drawn.to_csv(out / "waha_price_paths.csv", index=False)
    chart(drawn, out / "monte_carlo.png", history=panel)
    summary_path = write_summary(
        out / "summary.json", panel, qfit, basisfit, util_by_scenario,
        rng=np.random.default_rng(seed), today=today,
        source_vintage=source_vintage, paths=paths, hh_reference=hh_reference,
    )

    body = json.loads(summary_path.read_text())
    body["months"] = sorted(hh_forward)
    body["contract_rows"] = int(len(rows))
    body["seed"] = seed
    body["steo_release"] = release
    body["hh_reference_usd_mmbtu"] = hh_reference
    body["hh_forward_usd_mmbtu"] = hh_forward
    # The OUTRIGHT tail bound per delivery month: the basis bound plus that
    # month's own forward. Published per month because it is not one number
    # -- the component spent two commits telling a risk model it was -$5.90
    # everywhere, and this run's 2027-04 reaches -$6.429 on a $2.466 forward.
    body["tail_bound_usd_mmbtu"] = {
        month: round(tail_bound(basisfit) + value, 6)
        for month, value in sorted(hh_forward.items())
    }
    # Reported BESIDE source_vintage, never instead of it: the vintage has to
    # be the oldest input's observation date, and the strip is the newest.
    body["hh_quote_date"] = quote_date.isoformat()
    body["outputs"] = [
        "waha_price.csv", "waha_price_paths.csv", "monte_carlo.png",
        "summary.json",
    ]
    summary_path.write_text(json.dumps(body, indent=2) + "\n")
    return body


def _main() -> None:
    parser = argparse.ArgumentParser(
        description="Simulate the Waha price fan and write the contract rows, "
                    "the per-path file, the Monte Carlo chart and summary.json."
    )
    parser.add_argument("--out", required=True, help="output directory")
    parser.add_argument(
        "--source-vintage", required=True,
        help="the date the INPUTS were observed -- the oldest of the Waha "
             "spot history, the STEO release and the Bloomberg strip. NOT "
             "the run date: contract.require_fresh reads this field and "
             "nothing else, so a run date here makes a months-old input "
             "report as same-day fresh.",
    )
    parser.add_argument(
        "--today", default=None,
        help="run date, ISO. Defaults to the calendar; pin it to reproduce a "
             "past horizon.",
    )
    parser.add_argument("--paths", type=int, default=PATHS,
                        help=f"simulated paths per month (default {PATHS})")
    parser.add_argument("--seed", type=int, default=SEED,
                        help=f"generator seed (default {SEED}, the house one)")
    parser.add_argument("--curve", default=str(HH_CURVE_DIR),
                        help="directory of Bloomberg forward exports")
    args = parser.parse_args()

    today = (
        datetime.date.fromisoformat(args.today) if args.today
        else datetime.date.today()
    )
    body = run(
        out=Path(args.out),
        today=today,
        source_vintage=datetime.date.fromisoformat(args.source_vintage),
        paths=args.paths,
        seed=args.seed,
        curve_dir=Path(args.curve),
    )
    gate = body["coverage"]
    holdout = body["out_of_sample"]
    pooled = holdout["pooled"]
    print(
        f"waha price: {body['contract_rows']} contract rows over "
        f"{len(body['months'])} delivery months at "
        f"{body['paths_per_month']:,} paths; utilisation "
        f"{body['forecast_utilisation_range'][0]:.1%}-"
        f"{body['forecast_utilisation_range'][1]:.1%} against "
        f"{body['max_observed_utilisation']:.1%} ever observed; coverage gate "
        f"{'PASSES' if gate['passes'] else 'FAILS'} at {gate['inside']}/"
        f"{gate['months']} = {gate['share']:.2f} on a {gate['threshold']:.2f} "
        f"bar IN SAMPLE, and point-in-time out of sample "
        f"{'PASSES' if pooled['passes'] else 'FAILS'} at "
        f"{pooled['inside']}/{pooled['pairs']} = {pooled['coverage']:.2f} "
        f"over {pooled['delivery_months']} delivery months at horizons "
        f"{holdout['horizons'][0]}-{holdout['horizons'][-1]}; NO "
        f"DEMONSTRATED FORECASTING SKILL -- corr(predicted, realised) "
        f"{pooled['correlation']:+.2f}, R2 {pooled['r2']:+.2f}, RMSE "
        f"${pooled['rmse']:.2f} against a ${pooled['sd_realised']:.2f} "
        f"realised sd, sd(predicted) ${pooled['sd_predicted']:.2f}; MAE "
        f"${pooled['mae']:.2f} against ${pooled['persistence_mae']:.2f} "
        f"persistence / ${pooled['seasonal_naive_mae']:.2f} seasonal naive / "
        f"${pooled['expanding_mean_mae']:.2f} expanding mean, which a flat "
        f"line at +${pooled['flat_line_level']:.2f} beats at "
        f"${pooled['flat_line_mae']:.2f}; loses to the expanding mean on "
        f"RMSE (${pooled['expanding_mean_rmse']:.2f}); "
        f"validated={body['validated']} (neither gate is validation -- see "
        f"summary.json)"
    )


if __name__ == "__main__":
    _main()
