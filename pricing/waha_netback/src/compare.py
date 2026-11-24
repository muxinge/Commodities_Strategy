"""Score both Waha models on the same months, against the same targets.

No verdict is declared here and none was pre-committed. The job is to put
the same metric set beside both models and let the reader decide.

**Three targets, because the right one is not fully available.** The Waha
basis contract settles against the Platts Inside FERC Waha monthly index
less the NYMEX Henry Hub final settlement, so `waha_index = basis_settle +
hh_settle` is an identity rather than a model. The obstacle is that Henry
Hub's own monthly contracts in this project's drop cover delivery 2022-01
through 2025-04 and then jump to 2027-06, so the identity cannot be formed
over most of the window.

EIA's keyless monthly Henry Hub series was tested as a substitute and
rejected: over the 40 overlapping months, NYMEX settle minus EIA monthly
spot is mean +$0.1269, sd $0.6723 and max $1.5750. They are not two
measurements of one quantity -- the NYMEX monthly contract settles at the
END of the prior month, so it is a forward, while EIA's is the realised
average during the month. Up to $1.58 of substitution error in the target
of a model whose error is about $2 would make the comparison meaningless.

So: the settlement index where it exists, the bidweek proxy everywhere
(the last five business days of the prior month off the daily series --
internally consistent, needs no Henry Hub, and corroborates the index at
corr 0.936 with a median difference of $0.34), and mean-of-daily beside
both, because mean-of-daily was the old model's target and was wrong by
$0.91 on average and $3.50 at worst.

**The old model's own out-of-sample backtest is the comparison's spine.**
It re-estimates both fits at every origin and reads the STEO release that
origin could actually see. The netback model is scored the same way: its
one fitted number, the residual route's spread, is re-estimated from the
slack months strictly before each scored month, so neither model sees its
own answer.
"""

from __future__ import annotations

import datetime
import functools
import importlib.util
import sys
from pathlib import Path

import numpy as np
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
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


congestion = _load(
    "compare_congestion", _SRC_DIR / "congestion.py"
)
history = _load("compare_history", _PRICING_DIR / "balance_history.py")
stack = _load("compare_stack", _SRC / "stack.py")
lp = _load("compare_lp", _SRC / "lp.py")
curves = _load("compare_curves", _SRC / "curves.py")

#: The 90% band both models quote, for coverage.
BAND = 90.0


# ---------------------------------------------------------------------------
# Targets
# ---------------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def _daily_prints() -> pd.DataFrame:
    frame = congestion.read_daily_prints()
    frame["month"] = frame["date"].dt.to_period("M")
    return frame


def settlement_index(months) -> pd.Series:
    """`basis_settle + hh_settle`, the contract identity.

    Absent for any month where Henry Hub's monthly contract is missing --
    which is 2025-05 through 2027-05. Absent rather than approximated.
    """
    basis = curves.settles(curves.DATA / "fbwam")
    hub = curves.settles(curves.DATA / "ngz")
    wanted = pd.PeriodIndex([pd.Period(str(m), freq="M") for m in months])
    shared = wanted.intersection(basis.index).intersection(hub.index)
    return (basis[shared] + hub[shared]).reindex(wanted).rename("settlement_index")


def bidweek_proxy(months, *, days: int = 5) -> pd.Series:
    """The last `days` business days of the PRIOR month, averaged.

    An independent construction of the first-of-month index: bidweek is
    when the monthly index is traded. It needs no Henry Hub, so it spans
    the gap the contract identity cannot, and it corroborates the identity
    at corr 0.936 with a median difference of $0.34.
    """
    prints = _daily_prints()
    out: dict[pd.Period, float] = {}
    for month in pd.PeriodIndex([pd.Period(str(m), freq="M") for m in months]):
        prior = prints[prints["month"] == month - 1]
        if len(prior) < days:
            continue
        out[month] = float(prior.tail(days)["waha_usd_mmbtu"].mean())
    return pd.Series(out, name="bidweek").reindex(
        pd.PeriodIndex([pd.Period(str(m), freq="M") for m in months])
    )


def daily_mean(months) -> pd.Series:
    """The mean of the month's daily prints. **THE HEADLINE TARGET.**

    Sum the month's daily prices, divide by how many there were. This is
    what both models actually estimate: `congestion.monthly_panel`'s
    `price` column is `by_month.mean()` of the daily prints, the balance
    the models are built on is in Bcf/d, and the published number is one
    monthly figure representing the month's average daily rate. Neither
    model forecasts a daily series and neither forecasts a
    first-of-month index.

    An earlier version of this module demoted this target and headlined
    the settlement index instead, on the argument that the index is what
    the basis contract settles against. That is true and it is a different
    question: the index is the right target for validating a TRADEABLE
    signal, and the monthly mean is the right target for asking whether a
    model is accurate at the thing it estimates. Scoring the model against
    a quantity it does not estimate cost the netback model 20 points of
    correlation (+0.838 here against +0.634 on the index) and made
    waha_price's own correct target look like self-flattery.
    """
    prints = _daily_prints()
    grouped = prints.groupby("month")["waha_usd_mmbtu"].mean()
    return grouped.reindex(
        pd.PeriodIndex([pd.Period(str(m), freq="M") for m in months])
    ).rename("daily_mean")


def calendar_day_mean(months) -> pd.Series:
    """The same average, weighted by CALENDAR days rather than trading days.

    The daily series is business-day: about 20.3 prints in a 30.4-day
    month. Gas flows at the weekend though, at the preceding business day's
    index, so a monthly average daily RATE should carry Saturday and Sunday
    at Friday's price. Forward-filling to every calendar day and averaging
    does that.

    It is reported as a sensitivity rather than used as the headline,
    because the headline target is what the models are fitted on and they
    are fitted on the business-day mean. The two differ by +$0.034 on
    average with an sd of $0.175, and by up to **$0.59** -- the largest
    gaps are January months, where a three-day holiday weekend carries one
    spiky print at triple weight. Against a model error around $1.50 that
    is a tenth of the error at worst, so the choice is visible but not
    decisive.
    """
    prints = _daily_prints().set_index("date")["waha_usd_mmbtu"].sort_index()
    every_day = prints.reindex(
        pd.date_range(prints.index.min(), prints.index.max(), freq="D")
    ).ffill()
    grouped = every_day.groupby(every_day.index.to_period("M")).mean()
    return grouped.reindex(
        pd.PeriodIndex([pd.Period(str(m), freq="M") for m in months])
    ).rename("calendar_day_mean")


def targets(months) -> pd.DataFrame:
    """All three targets side by side, with what was dropped."""
    frame = pd.DataFrame(
        {
            "daily_mean": daily_mean(months),
            "calendar_day_mean": calendar_day_mean(months),
            "index_px": settlement_index(months),
            "bidweek": bidweek_proxy(months),
        }
    )
    #: Per column, because the filter is not applied to all three and an
    #: undifferentiated "dropped" list claimed it was. The corrupt days are
    #: a BWAHM (monthly basis contract) fault -- the whole curve moving by
    #: -$13.3 on one day -- so `settles` filters them and the settlement
    #: index inherits that. The daily spot series is a different security
    #: and carries no such fault, so nothing is dropped from the two
    #: targets built on it.
    frame.attrs["dropped"] = {
        "index_px": list(curves.CORRUPT_DAYS),
        "bidweek": [],
        "daily_mean": [],
        "calendar_day_mean": [],
    }
    frame.attrs["dropped_note"] = (
        "the corrupt-day filter applies to the monthly basis contracts the "
        "settlement index is built from, not to the daily spot series the "
        "bidweek proxy and mean-of-daily are built from -- those are a "
        "different security with no such fault."
    )
    frame.attrs["headline"] = "daily_mean"
    frame.attrs["headline_why"] = (
        "the monthly mean of daily prints, because that is what both models "
        "estimate: the panel's price column is the mean of the month's "
        "prints, the balance is in Bcf/d, and the published figure is one "
        "monthly number standing for the month's average daily rate. "
        "calendar_day_mean is the same average weighted by calendar rather "
        "than trading days (+$0.034 mean, $0.59 max). index_px is the "
        "quantity the basis CONTRACT settles against and is the right "
        "target for validating a tradeable signal, which is a different "
        "question from whether the model is accurate at what it estimates."
    )
    return frame


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def metrics(
    predicted: pd.Series,
    actual: pd.Series,
    *,
    previous: pd.Series | None = None,
    seasonal: pd.Series | None = None,
) -> dict:
    """The old model's metric set, exactly, on whatever is passed.

    Benchmarks are the ones that matter for a near-constant forecast:
    persistence, the seasonal naive, an expanding mean, and a flat line at
    the forecast's OWN mean -- the last because a model whose predictions
    barely move is in effect a constant, and a constant should be scored as
    one.
    """
    joined = pd.DataFrame({"p": predicted, "a": actual}).dropna()
    if joined.empty:
        raise ValueError("no month has both a prediction and a realised value.")
    error = joined["p"] - joined["a"]
    n = len(joined)
    out = {
        "n": n,
        "me": float(error.mean()),
        "mae": float(error.abs().mean()),
        "medae": float(error.abs().median()),
        "mse": float((error**2).mean()),
        "rmse": float(np.sqrt((error**2).mean())),
        "max_abs": float(error.abs().max()),
        "correlation": float(joined["p"].corr(joined["a"])) if n > 2 else float("nan"),
        "sd_predicted": float(joined["p"].std()),
        "sd_realised": float(joined["a"].std()),
    }
    variance = float(((joined["a"] - joined["a"].mean()) ** 2).sum())
    out["r2"] = (
        1.0 - float((error**2).sum()) / variance if variance > 0 else float("nan")
    )
    #: A flat line at the model's own mean. If this beats the model, the
    #: model's movement is noise -- it is the test the old model failed.
    out["flat_line_mae"] = float((joined["p"].mean() - joined["a"]).abs().mean())
    if n > 2:
        direction = np.sign(joined["p"].diff()) == np.sign(joined["a"].diff())
        out["direction"] = float(direction.iloc[1:].mean())
    if previous is not None:
        persistence = previous.reindex(joined.index)
        both = pd.DataFrame({"b": persistence, "a": joined["a"]}).dropna()
        if not both.empty:
            out["mae_persistence"] = float((both["b"] - both["a"]).abs().mean())
    if seasonal is not None:
        both = pd.DataFrame({"b": seasonal.reindex(joined.index), "a": joined["a"]}).dropna()
        if not both.empty:
            out["mae_seasonal_naive"] = float((both["b"] - both["a"]).abs().mean())
    expanding = joined["a"].expanding().mean().shift(1)
    both = pd.DataFrame({"b": expanding, "a": joined["a"]}).dropna()
    if not both.empty:
        out["mae_expanding_mean"] = float((both["b"] - both["a"]).abs().mean())
    return out


# ---------------------------------------------------------------------------
# The netback model, scored month by month, out of sample
# ---------------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def _panel() -> pd.DataFrame:
    return congestion.monthly_panel(**congestion.panel_inputs())


@functools.lru_cache(maxsize=1)
def _observed_balance() -> pd.DataFrame:
    return history.monthly_balance(
        congestion.BALANCE_START, congestion.BALANCE_END
    ).set_index("month")


@functools.lru_cache(maxsize=1)
def _settled_gulf_prices() -> dict[str, float]:
    panel = _panel()
    months = [str(m) for m in panel["month"]]
    return curves.destination_prices(months).get("gulf_coast", {})


@functools.lru_cache(maxsize=1)
def _settled_dsw_prices() -> dict[str, float]:
    panel = _panel()
    months = [str(m) for m in panel["month"]]
    return curves.destination_prices(months).get("desert_southwest", {})


def netback_price(month: str, *, wti_midland: float = 66.0) -> dict:
    """The netback model's price for one realised month, out of sample.

    The residual route's spread -- the model's one fitted number -- is
    re-estimated from the slack months STRICTLY BEFORE `month`, so the
    scored month cannot inform its own prediction. Without that this
    comparison would be in-sample on the only parameter the model has.
    """
    gulf = _settled_gulf_prices()
    dsw = _settled_dsw_prices()
    if month not in gulf:
        raise ValueError(
            f"no settled Gulf Coast price for {month}; Henry Hub's monthly "
            f"contracts cover 2022-01..2025-04 and every destination here is "
            f"a basis to it."
        )
    panel = _panel()
    earlier = panel[panel["month"].astype(str) < month]
    spread = stack.fit_residual_spread(earlier, gulf)

    balance = _observed_balance()
    if month not in balance.index:
        raise ValueError(f"{month} is not in the observed balance.")
    row = balance.loc[month]
    must_leave = float(
        row["pipeline_supply"] - row["local_demand"] - row["net_storage"]
    )

    prices = {"gulf_coast": gulf[month]}
    if month in dsw:
        prices["desert_southwest"] = dsw[month]
    routes = stack.netbacks(
        month,
        prices,
        wti_midland=wti_midland,
        residual_spread_usd=spread,
        # A historical reconstruction, pinned to the date the capacity
        # survey was valid. The FORWARD path deliberately does not pin:
        # there the boundary sets the published price, so an expired
        # survey is an alarm rather than an inconvenience.
        today=stack.capacity.ANCHOR_SURVEY_DATE,
    )
    solved = lp.solve(must_leave=must_leave, routes=routes)
    return {
        "month": month,
        "predicted": solved["dual_usd_mmbtu"],
        "marginal_route": solved["marginal_route"],
        "must_leave": must_leave,
        "residual_spread": spread,
        "degenerate": solved["degenerate"],
    }


def netback_history(months) -> pd.DataFrame:
    """Every month the netback model can price, with why the others failed."""
    rows: list[dict] = []
    skipped: list[str] = []
    for month in [str(m) for m in months]:
        try:
            rows.append(netback_price(month))
        except ValueError as refusal:
            skipped.append(f"{month}: {' '.join(str(refusal).split())[:140]}")
    frame = pd.DataFrame(rows)
    frame.attrs["skipped"] = skipped
    return frame


def scoreable_months() -> list[str]:
    """Months where the netback model can be scored at all.

    Bounded by the Henry Hub gap at the top and by needing at least one
    prior slack month to fit the spread at the bottom.
    """
    panel = _panel()
    gulf = _settled_gulf_prices()
    months = [str(m) for m in panel["month"] if str(m) in gulf]
    return sorted(months)[1:]


@functools.lru_cache(maxsize=1)
# `baseline_out_of_sample()` and `head_to_head()` were removed when
# pricing/waha_price/ was retired. They existed only to score this model against
# that one on the months and target they shared, and a head-to-head against a
# deleted model measures nothing. Their removal also retires
# pricing/waha_price/src/backtest.py (2,690 lines), whose single external caller
# was the first of those two functions. The comparison that still matters -- this
# model against the Waha forward a trader can read off a screen -- is in the
# component README: MAE $1.091 against $0.805.




def band_backtest(draws: int = 400, seed: int = 42) -> pd.DataFrame:
    """Does the published band contain the realised monthly average?

    Columns: `month, predicted, low, high, realised, inside, width`.
    `.attrs` carries `coverage`, `mean_width`, `zero_width_months` and
    `width_for_80pc`.

    **It does not, and the reason is what the band is made of.** Coverage
    is 4 of 39. The band carries capacity uncertainty and nothing else --
    no part of the model's own $0.99 mean error -- so a half-dollar
    interval around a point estimate that is off by a dollar cannot
    contain the outcome. The misses go both ways, 11 above and 24 below,
    so it is not a bias that a shift would fix.

    Worse than the headline: the band is EXACTLY ZERO in 35 of the 39
    months, because historical egress ran 12.95-18.78 Bcf/d against 21-25
    of capacity and a derate of at most 10.6% rarely breaches that much
    slack. Then in mid-2024 it opens to -$13. Flat, then a chasm -- the
    same absent middle that makes the whole stack a step.

    Reaching 80% coverage needs about $3.12, which would mean adding the
    model's residual distribution to the capacity draws. That is what
    `waha_price` does and why its band is $7-8 wide and covers 65-89%.
    """
    months = scoreable_months()
    actual = targets(months)["daily_mean"]
    scored = netback_history(months).set_index("month")
    scored.index = pd.PeriodIndex(scored.index, freq="M")
    gulf = _settled_gulf_prices()
    rng = np.random.default_rng(seed)

    rows = []
    for period in scored.index:
        month = str(period)
        routes = stack.netbacks(
            month,
            {"gulf_coast": gulf[month]},
            wti_midland=84.0,
            residual_spread_usd=float(scored.at[period, "residual_spread"]),
            today=stack.capacity.ANCHOR_SURVEY_DATE,
        )
        samples = stack.capacity_draws(
            month, draws, rng, today=stack.capacity.ANCHOR_SURVEY_DATE
        )
        must_leave = float(scored.at[period, "must_leave"])
        duals = np.array(
            [
                lp.greedy_dual(
                    must_leave,
                    [
                        (r.route, r.netback_usd_mmbtu, draw[r.route])
                        for r in routes.itertuples()
                    ],
                )
                for draw in samples
            ]
        )
        low, high = (float(x) for x in np.percentile(duals, [5, 95]))
        realised = float(actual[period])
        rows.append(
            {
                "month": month,
                "predicted": float(duals.mean()),
                "low": low,
                "high": high,
                "realised": realised,
                "inside": bool(low <= realised <= high),
                "width": high - low,
            }
        )

    frame = pd.DataFrame(rows)
    error = (frame["predicted"] - frame["realised"]).abs()
    frame.attrs["coverage"] = float(frame["inside"].mean())
    frame.attrs["mean_width"] = float(frame["width"].mean())
    frame.attrs["zero_width_months"] = int((frame["width"] <= 1e-6).sum())
    frame.attrs["width_for_80pc"] = float(2 * error.quantile(0.8))
    frame.attrs["misses_above"] = int((frame["realised"] > frame["high"]).sum())
    frame.attrs["misses_below"] = int((frame["realised"] < frame["low"]).sum())
    return frame
