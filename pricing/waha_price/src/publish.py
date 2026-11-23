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
hard-coded FALSE. It is deliberately not wired to `coverage["passes"]`,
which is True: the gate scores 50/56 for this model, 39/56 for the
independent-day fan it was rebuilt to replace and 47/56 for the seasonless
`q` that is known wrong. On the 25-month panel that last ordering ran the
other way -- 21/25 against 18/25 -- and a statistic that ranks the rejected
model first on one panel and the shipped model first on the next certifies
nothing either time. Both the pass and the refusal to count it are written
to the file.

That gate is also IN SAMPLE, so the file carries the holdout beside it:
`out_of_sample` refits at each origin, drives each forecast with the STEO
release that origin could actually read, and scores 1 to 6 months ahead --
141 pairs over 26 delivery months, coverage 0.65 against the gate's 0.89.

**AND THE HOLDOUT'S VERDICT IS THAT THERE IS NO FORECASTING SKILL HERE.**
Correlation between predicted and realised +0.14 pooled, positive at all six
horizons and negligible at every one; R2 -1.07; RMSE $2.91 against the
realised series' own sd of $2.03; sd(predicted) $0.56 against $2.03. Its
pooled MAE of $2.26 comes in ABOVE $1.91 for last month's print repeated,
$1.86 for the same calendar month a year earlier and $2.19 for the expanding
mean -- it loses to all three, where on the 25-month panel it beat all three
-- and a flat line at the model's own average still scores $2.17 and beats
it. `_validated_reason` states the correlation before the MAE for that
reason, and the CLI prints both coverage shares: a run that announced only
the passing one would be reporting calibration as prediction.

**EVERY FIGURE IN THIS PARAGRAPH IS BUILT BY `_validated_reason` AND
`_known_limits` AT RUN TIME**, not written into them. Both fields were
transcripts of a 25-month run, both survived the panel doubling, and both
then published an out-of-sample verdict that flattered the model. A literal
in `summary.json` is a measurement with no date on it.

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
Flatter than the history behind it, and knowingly so. Off-summer `q` reaches
its 0.98 cap at about 93.0% utilisation and the live forecast runs 83-97%, so
at the top of that range every scenario -- base, warm, cold, both production
cases -- draws from the identical distribution and the p05-p95 width is the
same number at 93%, 94% and 100% alike. `price.py` explains the mechanism
(two thirds of the draws land on the panel's residual atoms up there). The
56-month panel improved this and did not fix it: the cap crossing moved up
from 88.8%, the band keeps reading utilisation through the 87.0-88.5% range
that used to be frozen, and what is left of the granularity freeze is a
half-point plateau around 91%. It is accepted; the fix is a larger `Q_MAX`
or more residuals. What is NOT accepted is it being a surprise, so the rows
it affects say so in `method` -- the band rows carry the frozen width, and a
named scenario that has collapsed onto base says that it has.

**Both of those notes are triggered on a MEASURED quantity, never on
`q >= Q_MAX`**, and both had to learn it separately. The cap is not the
effect: there are utilisations at which base's `q` is capped and the
low-production path's is not and the two still price cents apart, so a
collapse note on the cap would be false; and wherever `q` moves while the
band width does not, a frozen-band note keyed to the cap fires in the
INVERSE of the regime it exists for. The live run showed the cost of the
second: five of seven published months shipped an identical p05-p95 with no
note, and only the one month at the cap carried it. The frozen note compares
each month's measured width against the measured width of a fully bound
month, quotes the number it found, and now measures the atom clause around
it as well -- "both edges land on one of the 25 residual atoms" was a
sentence, and on 56 atoms at the cap the lower edge does not.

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
    COVERAGE_BAND, COVERAGE_THRESHOLD, IMPLEMENTABLE, baseline_verdict,
    horizons_lost, months_phrase, out_of_sample, sign_accuracy, usd,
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
#: effect: there are utilisations at which base's q is capped and the
#: low-production path's is not and the scenarios still price cents apart,
#: and there are utilisations at which q moves and the band width does not.
#: Neither regime is where `q >= Q_MAX` fires. Both errors put a false
#: sentence in the one channel a reader reaches for when a number already
#: looks wrong -- which is the same reason `_band_grain` scans for those two
#: regimes on each run instead of naming the utilisations they sat at on the
#: 25-month panel, where both have since moved.
COLLAPSE_TOL_USD = 0.005

#: How close a band edge has to sit to one of the residual atoms to be
#: reported as sitting ON it, $/MMBtu. Five decimals, which is two finer
#: than anything downstream reads and two coarser than the interpolation
#: noise: at a saturated q the p95 lands 2.0e-6 off its atom because the
#: percentile interpolates between an atom draw and a share-0.99999999 one,
#: and calling that "not on an atom" would be reporting float arithmetic
#: rather than the grid the band is pinned to. The p05 at the same
#: utilisation is 0.034 away, which is a real gap and is reported as one.
ATOM_TOL_USD = 1e-5


def _saturated_util(qfit: QFit, summer: bool) -> float:
    """A utilisation at which `q` has reached `Q_MAX`, this season.

    Solved from the logit rather than guessed, because the answer is a
    different number in each season -- about 93.0% off-summer and about
    97.6% in summer on this fit, and 88.8% / 103% on the 25-month one, which
    is the second reason it is solved rather than written: a hard-coded
    utilisation would build the reference fan at an unsaturated `q` for one
    season, and then for both the next time the panel grows.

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


def _frozen_band_note(
    summer: bool,
    width: float,
    q: float,
    draws: np.ndarray,
    basisfit: BasisFit,
    hh_forward: float,
) -> str:
    """Carried on the band rows wherever the MEASURED band has stopped moving.

    The band rows are the ones a reader reads as uncertainty, so they are the
    ones that have to say the uncertainty stopped moving. See the module
    docstring and `price.py` for why this is granularity rather than a bug.

    Triggered on the measured width against the measured width of a fully
    bound month, NOT on `q >= Q_MAX`, and the difference is the whole point.
    Above the cap crossing -- about 93.0% off-summer on this fit -- `q`
    returns exactly `Q_MAX`, so equality up there is input identity and says
    nothing; the regime worth warning about is wherever `q` still moves and
    the band does not, which `_band_grain` locates per run and which on this
    pool is a half-point plateau around 91% rather than the 87.0-88.5% range
    it occupied on the 25-month panel. Triggering on the cap therefore fired
    in the INVERSE of the regime the caveat exists for: in the live run five
    of seven published months shipped an identical p05-p95 with no note, and
    only the single month at the cap carried it. `_collapsed_note` had
    already learned this lesson one field over.

    The width is quoted from the measurement rather than written into the
    string. It is a property of this residual pool -- the gap between two of
    its atoms -- so a literal would go stale the moment the panel grows a
    month, in the one channel a reader reaches for when a number already
    looks wrong. The season is a parameter for the same reason: summer `q`
    reaches the cap too, at a different utilisation.

    THE SENTENCE AROUND THE WIDTH IS NOW MEASURED TOO. It used to assert
    "BOTH EDGES of the band land on one of the 25 residual atoms ... 46% of
    draws sit on an atom at 87% utilisation and 67% at the cap". On the
    56-month pool the atom count is wrong, 87% is 4.5% rather than 46%, and
    at the cap the LOWER edge is no longer on an atom at all -- so the
    clause that explained the frozen width contradicted the fan it was
    attached to. `draws` and `basisfit` are passed in and the clause is read
    off them.
    """
    season = "summer" if summer else "off-summer"
    because = (
        f"q is ON its {Q_MAX} cap, so this much of the identity is input "
        f"identity"
        if q >= Q_MAX else
        f"q is {q:.3f}, still BELOW its {Q_MAX} cap -- this is granularity "
        f"rather than the cap"
    )
    atoms = hh_forward + basisfit.intercept + basisfit.slope + basisfit.residuals
    low, high = (float(x) for x in np.percentile(draws, [5.0, 95.0]))
    on_edge = [
        name for name, edge in (("p05", low), ("p95", high))
        if float(np.abs(edge - atoms).min()) < ATOM_TOL_USD
    ]
    on_atom = float(
        (np.abs(np.asarray(draws)[:, None] - atoms[None, :]).min(axis=1)
         < 1e-12).mean()
    )
    if len(on_edge) == 2:
        edges = (
            f"BOTH EDGES of the band land on one of the {basisfit.n} "
            f"residual atoms, to the published six decimals, and stay there "
            f"as q moves"
        )
    elif on_edge:
        edges = (
            f"THE {on_edge[0].upper()} EDGE of the band lands on one of the "
            f"{basisfit.n} residual atoms and stays there as q moves, and "
            f"the other edge sits between two of them"
        )
    else:
        edges = (
            f"neither edge sits exactly on one of the {basisfit.n} residual "
            f"atoms, so what has stopped moving is the share draw rather "
            f"than the grid"
        )
    return (
        f"; the p05-p95 width is FROZEN at ${width:.4f} here, which is the "
        f"measured width of a FULLY BOUND {season} month: {because}. "
        f"{edges} -- {on_atom:.0%} of this month's draws sit on an atom -- "
        f"so the central band has stopped reading utilisation"
    )


def _collapsed_note(
    gap: float, util: float, base_util: float, capped: bool, atoms: int
) -> str:
    """Carried on a named scenario that priced where base priced anyway.

    It dispatched at its own utilisation; this says why that made no
    difference. The gap is quoted rather than asserted away, so a reader can
    see that "indistinguishable" is a measurement and not a figure of speech
    -- and `atoms` is passed rather than written, because "the same one of
    the 25 residual atoms" survived a panel that now has 56 of them.
    """
    because = (
        f", because q is capped at {Q_MAX} at both" if capped
        else f", because both medians land on the same one of the {atoms} "
             f"residual atoms"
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
            _frozen_band_note(summer, width, base_q, drawn, basisfit, hh)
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
                _collapsed_note(
                    gap, util, base_util,
                    q >= Q_MAX and base_q >= Q_MAX, basisfit.n,
                )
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

# `validated_reason` and `known_limits` are BUILT from the measurement
# rather than written down, and the reason is the history of this file: both
# were transcripts of a 25-month run, both stayed in place when the panel
# grew to 56 months, and both then published a holdout verdict that
# flattered the model. A literal is a measurement with no date on it, and
# the summary a consumer reads is the last place one belongs.
def _autocorrelation(series: np.ndarray, lag: int) -> float:
    """Lag-`lag` autocorrelation of a short series, about its own mean.

    Written out rather than taken from `pandas.Series.autocorr`, which
    recentres each lagged pair on its own two means and therefore reports a
    different number on a sample this short -- +0.51 at lag 5 against the
    +0.38 this returns. The claim being made is about the WHOLE window's
    mean reversion, so the whole window's mean is the right centre, and the
    convention has to be fixed because the figure is published.
    """
    if series.size <= lag:
        return 0.0
    centred = series - series.mean()
    total = float((centred**2).sum())
    if total <= 0.0:
        return 0.0
    return float((centred[:-lag] * centred[lag:]).sum() / total)


def _validated_reason(
    gate: dict,
    direction: dict,
    holdout: dict,
    panel: pd.DataFrame,
    floor_usd: float,
    gor_mcf_bbl: float,
    observed_max: float,
) -> str:
    """Why `validated` is false, assembled from the run's own measurement.

    THIS FIELD WAS A VERBATIM TRANSCRIPT OF A 25-MONTH MEASUREMENT, and when
    the panel grew to 56 months every figure in it went stale at once --
    with the direction of the error flattering the model, which is the class
    of error this component's tests exist to catch. The worst of them: it
    told a consumer that out of sample "the model is beneath all three"
    baselines on pooled MAE. It now loses to all three, on MAE and on RMSE.
    It also published a correlation of +0.06 (now +0.14), an R2 of -0.41
    (now -1.07), 51 pairs over 11 delivery months (now 141 over 26), no fit
    refusals (now 16), a seasonless q that outscored the shipped curve (it
    no longer does), and four of six negative per-horizon correlations (all
    six are now positive).

    So nothing here is typed. Every number is read off `gate`, `direction`,
    `holdout` or the panel at run time, and every CLAIM -- which baselines
    the model is beneath, which way the gate ranks the seasonless curve,
    whether the per-horizon correlations are negative -- is computed and
    worded so that it stays true whichever way the measurement comes out.
    The three statements that are deliberately still literal are historical
    and cannot be re-measured: the withdrawn look-ahead figures, the first
    attempt's 4/25 = 16%, and the seasonless curve's -$2.41 against +$1.97.

    THE ORDER IS LOAD-BEARING and is not a style choice. The correlation
    comes before the MAE table, always: the MAE table alone is what let
    "beats all three naive rules" stand as this component's published result
    for three commits, and a consumer who stops reading after one sentence
    must not come away thinking this forecasts anything.
    """
    pooled = holdout["pooled"]
    per_horizon = holdout["per_horizon"]
    disc = gate["discrimination"]
    debias = pooled["debias"]
    months = gate["months"]

    correlations = [
        row["correlation"] for row in per_horizon
        if row["correlation"] is not None
    ]
    quoted = ", ".join(f"{c:+.2f}" for c in correlations)
    negative = [c for c in correlations if c < 0.0]
    if not negative:
        sign_clause = (
            f"and POSITIVE at every one of the {len(correlations)} horizons "
            f"({quoted}) without being large at any of them -- the best of "
            f"the six, {max(correlations):+.2f}, explains "
            f"{100.0 * max(correlations) ** 2:.0f}% of the variance of the "
            f"month it is forecasting"
        )
    elif len(negative) == len(correlations):
        sign_clause = (
            f"and NEGATIVE at every one of the {len(correlations)} horizons "
            f"({quoted}): the prediction moves against the outcome "
            f"everywhere"
        )
    else:
        sign_clause = (
            f"and NEGATIVE at {len(negative)} of the {len(correlations)} "
            f"horizons ({quoted})"
        )

    longest = per_horizon[-1]
    far_predictions = [
        row["predicted_price"] for row in holdout["per_pair"]
        if row["horizon"] == longest["horizon"]
    ]

    mae_table = ", ".join(
        f"${pooled[f'{name}_mae']:.2f} for {how}"
        for name, how in IMPLEMENTABLE
    )
    flat_level = pooled["flat_line_level"]
    flat_mae = pooled["flat_line_mae"]
    flat_beats = [
        name.replace("_", " ") for name, _ in IMPLEMENTABLE
        if flat_mae < pooled[f"{name}_mae"]
    ]
    if len(flat_beats) == len(IMPLEMENTABLE):
        flat_clause = "beating the model and all three benchmarks"
    elif flat_beats:
        flat_clause = (
            "beating the model and the " + " and the ".join(flat_beats)
        )
    else:
        flat_clause = (
            "beating the model while losing to all three benchmarks itself"
        )

    prices = panel["price"].to_numpy(float)
    lag_one = _autocorrelation(prices, 1)
    lag_five = _autocorrelation(prices, 5)
    persistence_by_horizon = [row["persistence_mae"] for row in per_horizon]
    # MEAN REVERSION IS THE CLAIM, so the autocorrelation decides it and not
    # the shape of the persistence column. A series can still show a larger
    # error at six months than at one while being strongly persistent --
    # which is exactly what this panel does, at lag-5 +0.38 -- and reading
    # the column alone is how the old sentence survived the panel change.
    if lag_five < 0.0:
        series_clause = (
            f"because Waha's monthly basis MEAN-REVERTS over this panel "
            f"(lag-1 autocorrelation {lag_one:+.2f}, {lag_five:+.2f} at lag "
            f"5) so persistence decays from ${persistence_by_horizon[0]:.2f} "
            f"at one month to ${max(persistence_by_horizon):.2f} at its "
            f"worst while a flat line does not decay at all"
        )
    else:
        series_clause = (
            f"and the reason it no longer beats the three benchmarks is in "
            f"the SERIES rather than in the model: Waha's monthly basis is "
            f"strongly PERSISTENT over this panel (lag-1 autocorrelation "
            f"{lag_one:+.2f}, still {lag_five:+.2f} at lag 5), so "
            f"persistence runs ${min(persistence_by_horizon):.2f} to "
            f"${max(persistence_by_horizon):.2f} across the six horizons "
            f"without decaying, and there is no window left at the long "
            f"horizons for a near-constant forecast to win in"
        )

    rmse_skills = ", ".join(
        f"{row['rmse_skill_expanding_mean']:+.1%}" for row in per_horizon
        if row["rmse_skill_expanding_mean"] is not None
    )
    per_horizon_mae = "; ".join(
        f"to {name.replace('_', ' ')} "
        f"{horizons_lost(per_horizon, name, 'mae')}"
        for name, _ in IMPLEMENTABLE
    )

    most_scored, scored_times = pooled["most_scored_month"]
    by_month: dict[str, list[int]] = {}
    for row in holdout["per_pair"]:
        seen, missed = by_month.setdefault(row["month"], [0, 0])
        by_month[row["month"]] = [seen + 1, missed + (0 if row["inside"] else 1)]
    worst_month, (worst_seen, worst_missed) = max(
        by_month.items(), key=lambda item: (item[1][1], item[1][0])
    )
    refusals = holdout["refused_windows"]
    if refusals:
        construction = (
            f"{len(refusals)} origins refused for want of a point-in-time "
            f"STEO vintage ({refusals[0]['trained_through']} through "
            f"{refusals[-1]['trained_through']}, releases predating the "
            f"first one carrying the Permian breakout)"
        )
    else:
        construction = "no fit refusals"

    seasonless = disc["seasonless_inside"]
    independent = disc["independent_day_inside"]
    if seasonless is not None and seasonless > gate["inside"]:
        ranking = (
            f"and at {seasonless}/{months} for the SEASONLESS q, which is "
            f"known wrong: it predicted -$2.41 where +$1.97 realised. "
            f"Coverage rewards vagueness, and a gate that ranks a rejected "
            f"model ABOVE the shipped one cannot validate the shipped one"
        )
    elif seasonless is not None:
        ranking = (
            f"and at {seasonless}/{months} for the SEASONLESS q, which is "
            f"known wrong: it predicted -$2.41 where +$1.97 realised. That "
            f"ordering is the right way round here and it is still not "
            f"validation -- the same statistic ranked that rejected curve "
            f"ABOVE the shipped one on the 25-month panel, and "
            f"{months_phrase(abs(gate['inside'] - seasonless))} on {months} is "
            f"{abs(gate['inside'] - seasonless) / disc['binomial_sd_months']:.1f} "
            f"binomial standard errors of a perfectly calibrated "
            f"{gate['band']}% band. A statistic whose ordering changes sides "
            f"when the sample doubles is measuring neither model"
        )
    else:
        ranking = "and the seasonless control could not be scored on this run"

    return (
        f"FALSE. THE COMPONENT HAS NO DEMONSTRATED FORECASTING SKILL, and "
        f"the point-in-time holdout is the strongest evidence for that call "
        f"rather than against it. Over {pooled['pairs']} origin-horizon "
        f"pairs the correlation between predicted and realised is "
        f"{pooled['correlation']:+.2f} -- indistinguishable from zero, "
        f"{sign_clause}. R2 is {pooled['r2']:+.2f}, which is worse than a "
        f"flat line at the realised mean. RMSE is ${pooled['rmse']:.2f} "
        f"against a realised sd of ${pooled['sd_realised']:.2f}, and an "
        f"RMSE above the sd of the series being forecast is negative "
        f"explanatory power by construction. THE MECHANISM IS THAT THE "
        f"MODEL EMITS A NEAR-CONSTANT LEVEL: sd(predicted) is "
        f"${pooled['sd_predicted']:.2f} against sd(realised) "
        f"${pooled['sd_realised']:.2f}, and "
        f"${longest['sd_predicted']:.2f} at {longest['horizon']} months "
        f"ahead, where the {len(far_predictions)} forecasts span "
        f"{usd(min(far_predictions))} to {usd(max(far_predictions))}. "
        f"WHAT THE MAE TABLE SAYS, AND WHAT IT IS. Pooled MAE "
        f"${pooled['mae']:.2f} against {mae_table}, so on that one "
        f"statistic the model is {baseline_verdict(pooled, 'mae')}. It is "
        f"not a verdict either way, because the level is near-constant: a "
        f"single flat line at the model's own mean prediction of "
        f"{usd(flat_level)} -- no inputs, no fit, no correlation with "
        f"anything -- scores ${flat_mae:.2f} on the same pairs, "
        f"{flat_clause}, {series_clause}. On RMSE, which does not forgive "
        f"the large errors, the model is {baseline_verdict(pooled, 'rmse')}: "
        f"${pooled['rmse']:.2f} against "
        f"${pooled['persistence_rmse']:.2f} for persistence, "
        f"${pooled['seasonal_naive_rmse']:.2f} for the seasonal naive and "
        f"${pooled['expanding_mean_rmse']:.2f} for the expanding mean, "
        f"losing to the expanding mean "
        f"{horizons_lost(per_horizon, 'expanding_mean', 'rmse')}, with "
        f"per-horizon skill {rmse_skills}. Per horizon the MAE loses "
        f"{per_horizon_mae}. "
        f"IT IS ALSO BIASED, AND DEBIASING IS NOT A REPAIR. The model "
        f"prices these months at {usd(pooled['mean_predicted'])} where "
        f"they averaged {usd(pooled['mean_realised'])}, a mean error of "
        f"${pooled['bias_me']:.2f}, which is the direction all "
        f"{len(holdout['misses'])} coverage misses point in. A debias is a "
        f"LOCATION SHIFT and therefore cannot change the correlation at "
        f"all: removing the pooled bias with hindsight leaves "
        f"{debias['in_sample']['correlation']:+.2f} untouched and takes R2 "
        f"only to {debias['in_sample']['r2']:+.4f}, still negative -- which "
        f"is to say that with the level error removed the model is a flat "
        f"line at the realised mean and no better. It gives "
        f"${debias['in_sample']['mae']:.2f} MAE and "
        f"${debias['in_sample']['rmse']:.2f} RMSE, and is not a forecast, "
        f"since the correction is the mean of the errors being corrected. "
        f"The two debiases a forecaster could have run score "
        f"${debias['expanding']['mae']:.2f} over the errors generated so "
        f"far and ${debias['point_in_time']['mae']:.2f} over the errors "
        f"whose delivery month had printed by the origin, against "
        f"${pooled['expanding_mean_mae']:.2f} for the expanding mean "
        f"itself. "
        f"THE CONSTRUCTION, AND A WITHDRAWAL. {pooled['pairs']} pairs over "
        f"{pooled['delivery_months']} DELIVERY MONTHS ({holdout['window']}), "
        f"horizons {holdout['horizons'][0]}-{holdout['horizons'][-1]}, "
        f"{construction}, each origin refitting both fits on the months "
        f"realised through it and driving the forecast with the STEO "
        f"release published by then. Coverage is "
        f"{pooled['inside']}/{pooled['pairs']} = {pooled['coverage']:.2f}, "
        f"{'clearing' if pooled['passes'] else 'failing'} the same "
        f"{COVERAGE_THRESHOLD:.2f} bar the in-sample gate "
        f"{'clears' if gate['passes'] else 'fails'}. The holdout figure "
        f"this field published until 2026-11 -- 6/11 = 0.55 coverage and "
        f"MAE $2.30 against $1.76 -- WAS MEASURED ON A LOOK-AHEAD INPUT and "
        f"is withdrawn: it fitted the coefficients point-in-time and then "
        f"predicted each month from the nov26 STEO release's utilisation "
        f"FOR THAT MONTH, near-final data nobody had at the origin, at one "
        f"horizon only. So is the $2.34-against-$3.23 table that replaced "
        f"it: correctly measured, and measured on 25 months of panel that "
        f"this component no longer has. "
        f"THREE BOUNDS ON THE HOLDOUT ITSELF, in both directions. The "
        f"effective sample is {pooled['delivery_months']} delivery months "
        f"and not {pooled['pairs']} pairs: they overlap, {most_scored} "
        f"alone being scored by {scored_times} different origins, and a "
        f"month that fails fails at every horizon that reaches it -- "
        f"{worst_month} is missed by {worst_missed} of the {worst_seen} "
        f"origins that forecast it. The realised sd over the window is "
        f"${pooled['realised_sd']:.2f}, so an idealised unconditional "
        f"forecast would score about 0.8*sd = "
        f"${pooled['unconditional_mae']:.2f} in MAE and the realised mean "
        f"absolute deviation is ${pooled['mean_abs_deviation']:.2f} -- "
        f"${pooled['mae']:.2f} is "
        f"{pooled['mae'] / pooled['unconditional_mae']:.2f} times that "
        f"ceiling. And the TRAINING utilisation is still the nov26 view of "
        f"the months before each origin: an estimate of history rather than "
        f"a forecast, a far smaller leak than the one removed, and a leak. "
        f"THE IN-SAMPLE GATE IS CALIBRATION, NOT PREDICTION. It "
        f"{'passes' if gate['passes'] else 'fails'} -- {gate['inside']}/"
        f"{months} = {gate['share']:.2f} against a "
        f"{gate['threshold']:.2f} threshold on a {gate['band']}% band -- "
        f"and that {'pass' if gate['passes'] else 'result'} is worth "
        f"nothing as validation, because the same statistic was measured "
        f"this run at {independent}/{months} for an INDEPENDENT-DAY fan "
        f"(the error this model was rebuilt to fix, which on the 25-month "
        f"panel scored 4/25 = 16%) {ranking}. What it does establish is a "
        f"floor against a catastrophically narrow fan: shrinking the "
        f"residual pool to {disc['narrow_fan_factor']:.0%} of its spread "
        f"gives a ${disc['narrow_fan_width']:.2f}-wide band and fails, at "
        f"{disc['narrow_fan_inside']}/{months} = "
        f"{disc['narrow_fan_inside'] / months:.2f}. Sign accuracy is "
        f"{direction['correct']}/{direction['n']} against persistence's "
        f"{direction['persistence_correct']}/{direction['n']}, "
        f"{months_phrase(abs(direction['correct'] - direction['persistence_correct']))} "
        f"on {direction['n']} paired observations and about one "
        f"standard error -- ahead, not a demonstration. Both of those are "
        f"measured in sample, on the {months} months the curve and the "
        f"basis line were fitted on, with each month's own residual one of "
        f"the {months} atoms its fan resamples, so each month is partly "
        f"being asked to contain itself. "
        f"WHAT IS STILL WORTH HAVING HERE, stated without inflation. A "
        f"MEASURED CAPACITY AND SHUT-IN FLOOR: takeaway capacity from the "
        f"survey, a GOR of {gor_mcf_bbl:.4f} Mcf/bbl observed from STEO's "
        f"own Permian crude and marketed gas, and the floor those imply at "
        f"{'-' if floor_usd < 0 else ''}${abs(floor_usd):.4f}/MMBtu, "
        f"which is an economic bound on any "
        f"extrapolation past the {observed_max:.1%} observed utilisation "
        f"top rather than a fitted number. AN UNCERTAINTY BAND OF ROUGHLY "
        f"THE RIGHT WIDTH: {pooled['coverage']:.2f} of months inside a "
        f"nominally 0.90 band out of sample, so too narrow at its nominal "
        f"level and nowhere near the 4/25 = 16% catastrophe it replaced -- "
        f"usable as a spread of outcomes, not as a 90% interval. AND AN "
        f"HONEST GATE: a backtest that reports the statistics that make its "
        f"own headline unreadable as skill, which is the only reason the "
        f"overstatement above was catchable at all. "
        f"WHAT IT IS NOT GOOD FOR is a directional or level view on Waha at "
        f"any horizon from one to six months. Validation would need "
        f"out-of-sample months in which the predictions move with the "
        f"outcomes at all, point-in-time training vintages and the monthly "
        f"index the basis actually settles against; we have none of the "
        f"three."
    )


def _non_summer_span(panel: pd.DataFrame) -> str:
    """The utilisation range the slope is actually identified over."""
    non_summer = panel[~panel["summer"].astype(bool)]
    return f"{non_summer['util'].min():.1%}-{non_summer['util'].max():.1%}"


def _season_split(panel: pd.DataFrame) -> str:
    """Summer against the rest, day-weighted, as measured."""
    out = []
    for label, subset in (
        ("summer", panel[panel["summer"].astype(bool)]),
        ("otherwise", panel[~panel["summer"].astype(bool)]),
    ):
        days = float(subset["days"].sum())
        negative = float((subset["share"] * subset["days"]).sum())
        out.append(f"{negative / days:.1%} ({negative:.0f}/{days:.0f}) {label}")
    return "day-weighted negative days run " + " against ".join(out) + "."


def _saturated_months(panel: pd.DataFrame) -> int:
    share = panel["share"].astype(float)
    return int(((share <= 0.0) | (share >= 1.0)).sum())


def _clip_sweep(panel: pd.DataFrame) -> str:
    """What the slope does as the clip moves, measured rather than recalled."""
    import congestion as _congestion

    original = _congestion.SHARE_CLIP
    pieces = []
    try:
        for clip in (1e-2, 1e-3, 1e-4, 1e-6):
            _congestion.SHARE_CLIP = clip
            slope = _congestion.fit(panel).slope
            tag = " (shipped)" if clip == original else ""
            pieces.append(f"{slope:.1f} at {clip:g}{tag}")
    finally:
        _congestion.SHARE_CLIP = original
    return ", ".join(pieces)


def _price_on_util_r2(panel: pd.DataFrame) -> float:
    """R2 of the monthly price level on utilisation, measured."""
    return float(panel["util"].corr(panel["price"]) ** 2)


def _summer_window_sweep(panel: pd.DataFrame) -> str:
    """What moving the summer window does to the fit, measured each run.

    The sentence here used to quote a slope sweep taken on the 25-month
    panel. It is a statement about how sensitive the fit is to a calendar
    convention, which is exactly the kind of claim that must not be typed
    in once.
    """
    import congestion as _congestion

    original = _congestion.SUMMER_MONTHS
    base = _congestion.fit(panel)
    try:
        _congestion.SUMMER_MONTHS = (6, 7, 8, 9)
        moved_panel = panel.assign(
            summer=pd.PeriodIndex(panel["month"], freq="M").month.isin((6, 7, 8, 9))
        )
        moved = _congestion.fit(moved_panel)
    finally:
        _congestion.SUMMER_MONTHS = original
    return (
        f"takes the utilisation slope from {base.slope:.1f} to "
        f"{moved.slope:.1f}, the summer shift from {base.summer_coef:.2f} to "
        f"{moved.summer_coef:.2f} and the half-binding point from "
        f"{base.half_bind_util:.1%} to {moved.half_bind_util:.1%}"
    )


def _octobers(panel: pd.DataFrame) -> int:
    return int((pd.PeriodIndex(panel["month"], freq="M").month == 10).sum())


def _regime_means(panel: pd.DataFrame) -> str:
    """The non-summer regime means as they stand now."""
    non_summer = panel[~panel["summer"].astype(bool)]
    price = non_summer["price"].astype(float)
    loose = price[price >= LOOSE_FLOOR].mean()
    tight = price[(price < LOOSE_FLOOR) & (price > BINDING_CEILING)].mean()
    binding = price[price <= BINDING_CEILING].mean()
    return f"{loose:+.2f}, {tight:+.2f}, {binding:+.2f}"


def _fitted_parameters(qfit: QFit, basisfit: BasisFit, panel: pd.DataFrame) -> list[dict]:
    """Every number this component estimated from the panel.

    Seven, and the budget against the observation count is the point, and the budget is the point: three for the
    congestion curve, one for the overdispersion, two for the basis line, and
    the residual pool counted as one. That last count is a CONVENTION and is
    recorded as one -- the pool is one number per panel month, and calling it a single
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
                f"identified over {_non_summer_span(panel)} non-summer "
                f"utilisation and the forecast rides it to 94%."
            ),
        },
        {
            "name": "q.summer_coef",
            "value": round(qfit.summer_coef, 4),
            "scale": "log-odds shift, July-October",
            "fitted_on": f"{qfit.n} months, day-weighted logit",
            "note": (
                f"{_season_split(panel)} "
                "Dropping this term is the single most expensive mistake "
                "available here: -$2.41 predicted where +$1.97 realised."
            ),
        },
        {
            "name": "dispersion.overdispersion",
            "value": OVERDISPERSION,
            "scale": f"multiple of the binomial width at {DAYS_REF} prints",
            "fitted_on": (
            f"{int(panel['days'].sum()):,} daily prints over "
            f"{len(panel)} months"
        ),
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
                f"gives R2 {_price_on_util_r2(panel):.3f} regressing price "
                f"on utilisation directly, "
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
                f"by convention; it is {len(panel)} numbers, and it is the "
                f"reason no "
                "simulated path can print worse than the worst month ever "
                "observed."
            ),
        },
    ]


def _chosen_not_fitted(panel: pd.DataFrame) -> list[dict]:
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
                f"{_saturated_months(panel)} of the {len(panel)} months sit "
                f"exactly at a share of 0 or 1, where "
                "the logit is undefined, so they are clipped to +-6.9 "
                "log-odds. That clip SETS THE SLOPE and is invisible in every "
                "diagnostic the fit reports: measured on this panel the "
                f"utilisation slope is {_clip_sweep(panel)}, while the "
                f"half-binding point "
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
                f"to. July-October: the {_octobers(panel)} October(s) in "
                f"the panel are the shoulder rather than the peak. Moving "
                f"the window one month earlier, to June-September, "
                f"{_summer_window_sweep(panel)}. A calendar convention, "
                f"not an estimate."
            ),
        },
        {
            "name": "publish.LOOSE_FLOOR / publish.BINDING_CEILING",
            "value": [LOOSE_FLOOR, BINDING_CEILING],
            "why": (
                "midpoints between the non-summer regime means measured on "
                "the 25-MONTH panel (+$1.57, +$0.65, -$3.15). On the "
                f"{len(panel)}-month panel those means are "
                f"{_regime_means(panel)}, so the cut points are now "
                "INHERITED rather than derived. They are left alone "
                "deliberately: re-centring them would relabel historical "
                "months without any new measurement of what a regime is, "
                "and the labels are read downstream. No classifier was "
                "ever estimated either way."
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
                "the threshold beside it does. The sweep that shows it is "
                "in `coverage(...)['discrimination']`, measured on every "
                "run, rather than quoted here: a quoted sweep goes stale "
                "the next time the panel moves, and this entry is read as "
                "a statement about the CHOICE rather than about one "
                "panel. So the headline can be taken from a "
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


def _band_grain(
    qfit: QFit,
    basisfit: BasisFit,
    hh: float,
    *,
    rng: np.random.Generator,
    paths: int,
) -> dict:
    """Where the off-summer fan stops reading utilisation, SCANNED.

    The published limit used to read "THE FAN STOPS WIDENING ABOVE 87%
    UTILISATION. p05-p95 is $3.8225 at 87%, 88%, 90%, 94% and 100% alike".
    Every clause of that was measured on a 25-atom residual pool and every
    clause of it is false on 56: the band keeps reading utilisation all the
    way through 87-88.5%, the frozen width is a different number, the cap
    crossing moved four points up, and the genuine granularity plateau
    shrank to a half-point window somewhere else entirely. A risk model
    reads this limit to decide whether the fan can be used as a spread, so
    it is scanned on each run rather than remembered.

    Each utilisation is drawn from a FRESH generator at the same seed, so
    the widths differ by the input and not by stream position -- the same
    discipline `scenario_frame` keeps for its scenarios. The grid is a
    quarter-point, which is the resolution the plateau is reported at.
    """
    def fan(util: float) -> np.ndarray:
        return simulate(
            util, False, hh, qfit, basisfit, paths=paths,
            rng=np.random.default_rng(rng.bit_generator.seed_seq),
        )

    cap = _saturated_util(qfit, False)
    atoms = hh + basisfit.intercept + basisfit.slope + basisfit.residuals
    grid = [round(0.85 + 0.0025 * i, 4) for i in range(int(0.15 / 0.0025) + 1)]
    widths = {util: _band_width(fan(util)) for util in grid}

    # The plateau worth warning about: the widest run of SUB-CAP
    # utilisations over which q moves and the width does not. Above the cap
    # `simulate` is fed an identical input and returns a bit-identical
    # array, so equality up there is input identity and says nothing.
    below = [util for util in grid if util < cap]
    plateau: list[float] = []
    run: list[float] = []
    for util in below:
        if run and abs(widths[util] - widths[run[0]]) <= 1e-8:
            run.append(util)
        else:
            run = [util]
        if len(run) > len(plateau):
            plateau = list(run)

    capped = fan(cap)
    on_atom = float(
        (np.abs(capped[:, None] - atoms[None, :]).min(axis=1) < 1e-12).mean()
    )
    low, high = (float(x) for x in np.percentile(capped, [5.0, 95.0]))
    return {
        "cap_util": cap,
        "summer_cap_util": _saturated_util(qfit, True),
        "frozen_width": _band_width(capped),
        "frozen_on_atom": on_atom,
        "frozen_edges_on_atom": [
            name for name, edge in (("p05", low), ("p95", high))
            if float(np.abs(edge - atoms).min()) < ATOM_TOL_USD
        ],
        # The range the old limit named, measured: it is the clause that
        # changed sides, so it is reported whether or not it is still flat.
        "named_range": [(u, widths[u]) for u in (0.87, 0.88, 0.885)],
        "plateau": (
            [plateau[0], plateau[-1], widths[plateau[0]]]
            if len(plateau) > 1 else None
        ),
        "plateau_q": (
            [float(qfit.q(plateau[0], False)), float(qfit.q(plateau[-1], False))]
            if len(plateau) > 1 else None
        ),
        "atoms": int(basisfit.n),
    }


def _scenario_collapse(
    util_by_scenario: Mapping[str, Mapping[str, float]],
    hh_by_month: Mapping[str, float],
    qfit: QFit,
    basisfit: BasisFit,
    grain: dict,
    *,
    rng: np.random.Generator,
    paths: int,
) -> dict:
    """How far apart the named scenarios actually price, month by month.

    The limit this feeds used to publish "$0.52 at 86.9% utilisation, $0.20
    at 89.8%, and exactly $0.0000 at 94%", three readings from a run whose
    utilisations and whose cap crossing have both moved. The spread is
    measured here on THIS run's own months, between the lowest and the
    highest utilisation any of the five paths puts on each month, which
    bounds every published scenario gap in that month.

    The exact zero is demonstrated rather than quoted: two utilisations
    above the cap return a bit-identical fan, because q is the only thing
    that differs between two scenarios and above the cap it does not.
    """
    def median(util: float, month: str) -> float:
        return float(np.median(simulate(
            util, _is_summer(month), float(hh_by_month[month]), qfit,
            basisfit, paths=paths,
            rng=np.random.default_rng(rng.bit_generator.seed_seq),
        )))

    months = sorted(hh_by_month, key=_month_key)
    spreads = []
    for month in months:
        levels = [
            float(by_month[month]) for by_month in util_by_scenario.values()
            if month in by_month
        ]
        if len(levels) < 2:
            continue
        spreads.append({
            "month": month,
            "base_util": float(util_by_scenario["base"][month]),
            "util_range": [min(levels), max(levels)],
            "spread": abs(median(max(levels), month) - median(min(levels), month)),
        })
    if not spreads:
        return {"spreads": [], "widest": None, "narrowest": None,
                "above_cap_spread": 0.0, "cap_util": grain["cap_util"]}

    # Two utilisations that are both saturated, five points apart, drawn
    # from the same state: the collapse the limit is about, shown.
    reference = months[0]
    cap = grain["cap_util"]
    above = abs(median(cap + 0.05, reference) - median(cap + 0.001, reference))
    return {
        "spreads": spreads,
        "widest": max(spreads, key=lambda row: row["spread"]),
        "narrowest": min(spreads, key=lambda row: row["spread"]),
        "above_cap_spread": above,
        "cap_util": cap,
    }


def _known_limits(
    floor_usd: float,
    gor_mcf_bbl: float,
    basis_bound: float,
    *,
    grain: dict,
    collapse: dict,
    gate: dict,
    holdout: dict,
    panel: pd.DataFrame,
    observed_max: float,
    forecast_range: list[float],
    hh_reference: float,
    hh_by_month: Mapping[str, float],
) -> list[str]:
    """Ten limits, each measured ON THIS RUN. A consumer who reads only this
    list should still know what the fan cannot do -- which is why the tenth
    is here: a reader who stopped at nine would not know that the coverage
    figure beside them is in-sample, nor how the holdout's MAE compares with
    a forecast that knew only the window's own mean.

    Four of these were transcripts and are now derived, because all four
    went false together when the panel grew from 25 months to 56: the fan's
    freeze moved up four points of utilisation and changed width, the full
    scenario collapse left the live regime, the tail bound moved 18 cents,
    and the skill entry carried an out-of-sample verdict that had inverted.
    The remaining six rest on measurements this run does not redo -- the
    settlement correlation, the forward t-statistics, the Henry Hub naive
    rules, the LP dual, the daily-capacity coverage -- and are literals for
    that reason rather than by default."""
    pooled = holdout["pooled"]
    per_horizon = holdout["per_horizon"]
    disc = gate["discrimination"]
    months = gate["months"]

    named = ", ".join(
        f"${width:.2f} at {util:.1%}" for util, width in grain["named_range"]
    )
    moves = (
        abs(grain["named_range"][0][1] - grain["named_range"][-1][1])
        > COLLAPSE_TOL_USD
    )
    if grain["plateau"] is not None:
        low, high, width = grain["plateau"]
        q_low, q_high = grain["plateau_q"]
        plateau_clause = (
            f"The genuine granularity freeze -- where q still MOVES and the "
            f"band does not -- is the narrow plateau at {low:.2%}-{high:.2%}, "
            f"where q runs {q_low:.4f} to {q_high:.4f} and the width is "
            f"${width:.8f} throughout, because both edges land inside the "
            f"same residual atom and stay there"
        )
    else:
        plateau_clause = (
            "Below the cap there is no sub-cap plateau on this pool at all: "
            "every quarter-point of utilisation moves the width"
        )
    edges = grain["frozen_edges_on_atom"]
    edge_clause = (
        "both edges of the band sit on one of them" if len(edges) == 2
        else f"the {edges[0]} sits on one of them and the "
             f"{'p95' if edges[0] == 'p05' else 'p05'} does not" if edges
        else "neither edge sits exactly on one of them"
    )

    widest = collapse["widest"]
    narrowest = collapse["narrowest"]
    if widest is None:
        collapse_clause = "no month on this run carries two scenarios to compare"
    elif narrowest["spread"] <= COLLAPSE_TOL_USD:
        collapse_clause = (
            f"it is already gone in {narrowest['month']} at "
            f"{narrowest['base_util']:.1%} base utilisation "
            f"(${narrowest['spread']:.4f} between the lowest and the "
            f"highest of the five paths) and widest in {widest['month']} at "
            f"{widest['base_util']:.1%} (${widest['spread']:.4f})"
        )
    else:
        collapse_clause = (
            f"none of them has collapsed -- the spread between the lowest "
            f"and the highest of the five utilisation paths runs "
            f"${narrowest['spread']:.4f} in {narrowest['month']} at "
            f"{narrowest['base_util']:.1%} base utilisation to "
            f"${widest['spread']:.4f} in {widest['month']} at "
            f"{widest['base_util']:.1%}"
        )
    live_top = forecast_range[1]
    reach = (
        f"and this run's forecast does cross it in at least one scenario, "
        f"topping out at {live_top:.1%}"
        if live_top >= collapse["cap_util"] else
        f"and this run's forecast tops out at {live_top:.1%}, below it"
    )

    worst_month = min(hh_by_month, key=lambda m: float(hh_by_month[m]))
    worst_forward = float(hh_by_month[worst_month])
    if round(worst_forward, 6) < round(hh_reference, 6):
        forward_clause = (
            f"this run's cheapest forward is ${worst_forward:.3f} in "
            f"{worst_month}, where the outright bound is "
            f"-${abs(basis_bound + worst_forward):.3f}"
        )
    else:
        forward_clause = (
            f"no month of this run quotes a forward beneath the "
            f"${hh_reference:.2f} reference, so the outright bound is no "
            f"deeper than that here -- which is a fact about this strip and "
            f"not about the model"
        )
    summer_top = float(panel["util"].max())
    summer_share = float(
        panel.loc[panel["util"].idxmax(), "share"]
    )

    mae_table = ", ".join(
        f"${pooled[f'{name}_mae']:.2f} {name.replace('_', ' ')}"
        for name, _ in IMPLEMENTABLE
    )
    correlations = [
        row["correlation"] for row in per_horizon
        if row["correlation"] is not None
    ]
    negative = [c for c in correlations if c < 0.0]
    if not negative:
        sign_clause = (
            f"and POSITIVE but negligible at all {len(correlations)} "
            f"horizons ("
            + ", ".join(f"{c:+.2f}" for c in correlations) + ")"
        )
    elif len(negative) == len(correlations):
        sign_clause = (
            f"and NEGATIVE at all {len(correlations)} horizons ("
            + ", ".join(f"{c:+.2f}" for c in correlations) + ")"
        )
    else:
        sign_clause = (
            f"and NEGATIVE at {len(negative)} of {len(correlations)} "
            f"horizons (" + ", ".join(f"{c:+.2f}" for c in correlations) + ")"
        )
    slope_low, slope_high = holdout["slope_range"]

    return [
        f"THE FAN STOPS WIDENING ABOVE {grain['cap_util']:.1%} UTILISATION, "
        f"AND NOT BELOW IT. p05-p95 is ${grain['frozen_width']:.4f} at "
        f"{grain['cap_util']:.1%}, 94% and 100% alike. Mechanism: q is "
        f"capped at {Q_MAX}, and above {grain['cap_util']:.1%} off-summer q "
        f"returns exactly {Q_MAX}, so `simulate` is fed an identical input "
        f"and equality up there is input identity rather than a finding -- "
        f"{grain['frozen_on_atom']:.0%} of the draws land on one of the "
        f"{grain['atoms']} residual atoms and {edge_clause}. The clause "
        f"this limit used to carry, that the band is frozen from 87% up, is "
        f"WITHDRAWN: measured on this pool the band still reads utilisation "
        f"through that range ({named}), "
        + (
            "which moves by more than the collapse tolerance. "
            if moves else "which is flat to within the collapse tolerance. "
        ) +
        f"{plateau_clause}. The real fix is propagating "
        f"regression-coefficient uncertainty into the draw, which is out of "
        f"scope for this panel.",
        f"THE NAMED SCENARIOS COLLAPSE ONCE UTILISATION SATURATES, which "
        f"on this fit is above {collapse['cap_util']:.1%}. Up there it is "
        f"exactly $0.0000 -- two utilisations five points apart price "
        f"${collapse['above_cap_spread']:.4f} apart, measured -- because "
        f"all five paths return the identical q, so the five fans are one "
        f"distribution and the five published numbers are one number. That "
        f"zero is exact because every scenario's fan is drawn from the same "
        f"generator state (common random numbers), so two scenarios differ "
        f"by their utilisation and by nothing else; before that, the capped "
        f"case printed a $0.14 spread that was 100% sampling noise. "
        f"Measured across the {len(collapse['spreads'])} delivery months "
        f"this run publishes: {collapse_clause}, {reach}. The "
        f"slip-versus-land distinction survives wherever the LAND case sits "
        f"below the cap.",
        f"THE TAIL BOUND IS ON THE BASIS, AND THE OUTRIGHT ONE MOVES WITH "
        f"HENRY HUB. No path's BASIS can print worse than "
        f"-${abs(basis_bound):.4f} = intercept + slope at a share of 1.00 + "
        f"the worst of the {int(len(panel))} residuals, because "
        f"{int(len(panel))} atoms cannot produce a "
        f"{int(len(panel)) + 1}th. That is the forward-independent "
        f"invariant and it is what a tail metric should be provisioned "
        f"against. The OUTRIGHT bound is that number PLUS whatever Henry "
        f"Hub is quoted at, so the "
        f"-${abs(basis_bound + hh_reference):.2f} it reaches at the "
        f"${hh_reference:.2f} reference is not a constant: {forward_clause}. "
        f"`tail_bound_usd_mmbtu` carries the outright bound per month of "
        f"this run. The shut-in clip is not what holds any of this up -- it "
        f"could only bite below a -${abs(floor_usd - basis_bound):.2f} "
        f"forward.",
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
        f"EVERY FORECAST EXTRAPOLATES. The highest utilisation ever observed "
        f"in a non-summer month is {observed_max:.1%} ({summer_top:.1%} in a "
        f"summer month that printed {summer_share:.1%} negative days). The "
        f"live forecast runs {forecast_range[0]:.1%}-{forecast_range[1]:.1%} "
        f"across the five utilisation paths, so the slope the whole fan "
        f"rests on is read "
        f"{100.0 * (forecast_range[1] - observed_max):.1f} points of "
        f"utilisation beyond anything it was identified on.",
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
        f"shifts with each EIA revision and with the oil netback assumption "
        f"(${OIL_NETBACK_USD_BBL:.0f}/bbl, a stated assumption). Rising GOR "
        "raises the floor toward zero -- curtailment arrives sooner rather "
        "than ever-deeper negative prices.",
        f"THERE IS NO DEMONSTRATED FORECASTING SKILL, AND THE COVERAGE GATE "
        f"IS IN SAMPLE. The point-in-time holdout -- the `out_of_sample` "
        f"block -- scores {pooled['pairs']} pairs over "
        f"{pooled['delivery_months']} DELIVERY MONTHS, {holdout['window']}, "
        f"and the predictions carry no information about the outcomes: "
        f"correlation with realised {pooled['correlation']:+.2f} pooled "
        f"{sign_clause}, R2 {pooled['r2']:+.2f}, and RMSE "
        f"${pooled['rmse']:.2f} above the realised series' own sd of "
        f"${pooled['sd_realised']:.2f}. The model emits a near-constant "
        f"level: sd(predicted) ${pooled['sd_predicted']:.2f} against "
        f"sd(realised) ${pooled['sd_realised']:.2f}, and "
        f"${per_horizon[-1]['sd_predicted']:.2f} at "
        f"{per_horizon[-1]['horizon']} months out. Pooled MAE "
        f"${pooled['mae']:.2f} is {baseline_verdict(pooled, 'mae')} "
        f"({mae_table}) AND THAT TABLE IS A PROPERTY OF THE NEAR-CONSTANT "
        f"LEVEL EITHER WAY -- a single flat line at the model's own average "
        f"of {usd(pooled['flat_line_level'])} scores "
        f"${pooled['flat_line_mae']:.2f} on the same pairs and "
        f"{'beats' if pooled['flat_line_beats_model'] else 'does not beat'} "
        f"the model. On RMSE the model is "
        f"{baseline_verdict(pooled, 'rmse')} "
        f"(${pooled['rmse']:.2f} against "
        f"${pooled['persistence_rmse']:.2f} / "
        f"${pooled['seasonal_naive_rmse']:.2f} / "
        f"${pooled['expanding_mean_rmse']:.2f}), losing to the expanding "
        f"mean {horizons_lost(per_horizon, 'expanding_mean', 'rmse')}; per "
        f"horizon the MAE loses to persistence "
        f"{horizons_lost(per_horizon, 'persistence', 'mae')}, to the "
        f"expanding mean "
        f"{horizons_lost(per_horizon, 'expanding_mean', 'mae')} and to the "
        f"seasonal naive "
        f"{horizons_lost(per_horizon, 'seasonal_naive', 'mae')}. It is "
        f"biased ${pooled['bias_me']:.2f} (pricing "
        f"{usd(pooled['mean_predicted'])} where reality averaged "
        f"{usd(pooled['mean_realised'])}) and debiasing cannot help, since "
        f"a location shift leaves the correlation at "
        f"{pooled['correlation']:+.2f} and R2 negative. Out-of-sample "
        f"coverage is {pooled['coverage']:.2f}, "
        f"{'clearing' if pooled['passes'] else 'failing'} the same "
        f"{COVERAGE_THRESHOLD:.2f} bar the in-sample {gate['inside']}/"
        f"{months} = {gate['share']:.2f} "
        f"{'clears' if gate['passes'] else 'fails'} -- and that "
        f"{gate['inside']}/{months} is measured on the same {months} months "
        f"the curve and the basis line were fitted on, so it is "
        f"calibration, not prediction. Realised sd over the window is "
        f"${pooled['realised_sd']:.2f}, so even an idealised unconditional "
        f"forecast scores about ${pooled['unconditional_mae']:.2f} and the "
        f"realised mean absolute deviation is "
        f"${pooled['mean_abs_deviation']:.2f}. The curve is also not one "
        f"model across the origins -- the utilisation slope swings "
        f"{holdout['slope_swing']}x, {slope_low} to {slope_high} -- so the "
        f"fitted parameters above are one draw from a spread this panel "
        f"does not pin down. TWO EARLIER VERSIONS OF THIS ENTRY ARE "
        f"WITHDRAWN BY NUMBER: 6/11 = 0.55 and $2.30 against $1.76, from a "
        f"backtest whose forecast input was the nov26 release's utilisation "
        f"for the month being forecast, i.e. look-ahead, at one horizon; "
        f"and the claim that the corrected $2.34 'beats all three naive "
        f"rules', which was arithmetically true on a 25-month panel, was "
        f"published with no correlation beside it, and does not survive the "
        f"56-month one. What remains optimistic here: the TRAINING "
        f"utilisation is still the nov26 view of the months before each "
        f"origin, and the magnitude comparison carries a flat "
        f"${hh_reference:.2f} Henry Hub where the two price-based baselines "
        f"inherit the realised one, which cannot be netted out without a "
        f"monthly Henry Hub history this repo does not have.",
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
    hh_forward_by_month: Mapping[str, float] | None = None,
) -> Path:
    """Write `summary.json` -- the component's own account of itself.

    Four things have to survive to disk, because a consumer reads the file
    and not the source.

    **The parameter count.** Seven estimates on the panel's observations,
    named one by one, beside the constants that were chosen rather than
    fitted -- the count is seven whether the panel is 25 months or 56, which
    is the only sense in which the budget is a budget. Without
    the second list the budget is satisfied by moving a parameter into a
    module constant, and two of those constants -- `Q_MAX` and the oil
    netback -- move the published fan more than the fitted parameters do.

    **That `validated` is false, and why.** It is hard-coded, NOT tied to
    `coverage["passes"]`, and the two are deliberately both in the file so a
    reader can see the gate passing and the component declining to count it.
    The gate scores 50/56 for the shipped model, 39/56 for the
    independent-day fan it was rebuilt to replace and 47/56 for the
    seasonless `q` that is known wrong -- and on the 25-month panel that
    last pair ran 18/25 against 21/25, the rejected curve ahead. A statistic
    whose ordering changes sides when the sample doubles cannot validate
    either model. All three counts are measured on every run and ship in
    `coverage.discrimination`; see `_validated_reason`.

    **That the gate is IN SAMPLE, and what happens when it is not.** The
    `coverage` block and the `out_of_sample` block ship side by side because
    the comparison is the finding and neither number means much alone: 50/56
    = 0.89 fitting on all 56 months and scoring all 56, against 0.65
    refitting at each origin, driving each forecast with the STEO release
    that origin could read, and scoring 1 to 6 months ahead -- which fails
    the same 0.70 bar the first clears by eleven months.

    **And that the holdout shows NO FORECASTING SKILL, which is the strongest
    evidence in the file for the line above.** It carries the magnitude the
    gate refuses to report in sample, and it carries the diagnostics that
    make that magnitude readable: correlation with realised +0.14 and
    positive but negligible at all six horizons, R2 -1.07, RMSE $2.91 above
    the realised sd of $2.03, sd(predicted) $0.56. Its MAE of $2.26 against
    $1.91, $1.86 and $2.19 is reported BENEATH the correlation and never
    without it. It now loses to all three where it once beat all three, and
    the diagnostics said the same thing on both panels, which is the whole
    argument for printing them: MAE alone is what let the table be published
    as a result for three commits.

    **That every forecast month is an extrapolation.** The congestion slope
    is identified over the panel's own non-summer utilisation range and the
    forecast rides it well past the top of that, so
    `max_observed_utilisation` and the scenario range are recorded side by
    side rather than left to a reader to notice.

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

    # The scalar the limits are measured at. A per-month reference arrives
    # as a list and nothing here can divide a fan by it, so the gate's own
    # recovered scalar is used and the forwards, if the caller passed them,
    # carry the per-month part.
    reference_level = (
        float(gate["hh_reference"])
        if isinstance(gate["hh_reference"], (int, float))
        else float(np.mean(gate["hh_reference"]))
    )
    forwards = (
        {str(k): float(v) for k, v in hh_forward_by_month.items()}
        if hh_forward_by_month
        else {month: reference_level for month in sorted(
            {m for by_month in util_by_scenario.values() for m in by_month}
        )}
    )
    # Scanned, not remembered: see `_band_grain` and `_scenario_collapse`
    # for why these two limits cannot be literals any more.
    grain = _band_grain(
        qfit, basisfit, reference_level, rng=rng, paths=paths
    )
    collapse = _scenario_collapse(
        util_by_scenario, forwards, qfit, basisfit, grain,
        rng=rng, paths=paths,
    )

    body = {
        "component": "WahaPrice",
        "components": ["WahaPrice", "WahaBasis"],
        "node": NODE,
        "issued_at": today.isoformat(),
        "source_vintage": source_vintage.isoformat(),
        "validated": False,
        "validated_reason": _validated_reason(
            gate, direction, holdout, panel, floor_usd, gor_mcf_bbl,
            observed_max,
        ),
        "observations": int(len(panel)),
        "parameter_budget": 7,
        "fitted_parameters": _fitted_parameters(qfit, basisfit, panel),
        "chosen_not_fitted": _chosen_not_fitted(panel),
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
        "known_limits": _known_limits(
            floor_usd,
            gor_mcf_bbl,
            basis_bound,
            grain=grain,
            collapse=collapse,
            gate=gate,
            holdout=holdout,
            panel=panel,
            observed_max=observed_max,
            forecast_range=[min(forecast), max(forecast)],
            hh_reference=reference_level,
            hh_by_month=forwards,
        ),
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
#: and it is what `pricing/balance_history.py` replays for the panel. Mixing the raw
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
            # pricing/tests/test_balance_history.py.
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

    `hh_reference` is the Henry Hub level the panel's basis is taken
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
        # So the TAIL limit can name the month this run's outright bound is
        # deepest in, instead of quoting one from a run three commits ago.
        hh_forward_by_month=hh_forward,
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
