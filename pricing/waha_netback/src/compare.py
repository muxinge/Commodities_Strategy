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


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


congestion = _load(
    "compare_congestion", _PRICING_DIR / "waha_price" / "src" / "congestion.py"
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
    """The mean of the month's daily prints -- the OLD model's target.

    Reported so the two can be compared, not because it is right. Against
    the settlement index it is off by $0.91 on average and $3.50 at worst,
    and it carries a negative-day bias the index does not.
    """
    prints = _daily_prints()
    grouped = prints.groupby("month")["waha_usd_mmbtu"].mean()
    return grouped.reindex(
        pd.PeriodIndex([pd.Period(str(m), freq="M") for m in months])
    ).rename("daily_mean")


def targets(months) -> pd.DataFrame:
    """All three targets side by side, with what was dropped."""
    frame = pd.DataFrame(
        {
            "index_px": settlement_index(months),
            "bidweek": bidweek_proxy(months),
            "daily_mean": daily_mean(months),
        }
    )
    frame.attrs["dropped"] = list(curves.CORRUPT_DAYS)
    frame.attrs["headline"] = (
        "index_px where present; bidweek elsewhere, with its $0.34 median "
        "difference from the identity stated"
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
    must_leave = float(row["supply_dry"] - row["local_demand"] - row["net_storage"])

    prices = {"gulf_coast": gulf[month]}
    if month in dsw:
        prices["desert_southwest"] = dsw[month]
    routes = stack.netbacks(
        month, prices, wti_midland=wti_midland, residual_spread_usd=spread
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


def head_to_head(*, wti_midland: float = 66.0) -> dict:
    """Both models' metric sets, on the months each can actually cover.

    **No verdict, and none was pre-committed.** What this returns is two
    metric blocks and the four facts that stop the first block being read
    as a win: the netback figure is a nowcast, the LP is indistinguishable
    from one of its own rungs, the destination price alone correlates as
    well, and the quantity signal the model exists to use is one the
    structure cannot express.
    """
    months = scoreable_months()
    frame = targets(months)
    scored = netback_history(months).set_index("month")
    scored.index = pd.PeriodIndex(scored.index, freq="M")

    gulf = pd.Series(
        {pd.Period(k, freq="M"): v for k, v in _settled_gulf_prices().items()}
    ).reindex(scored.index)
    rung_only = gulf - scored["residual_spread"]

    blocks = {}
    for name in ("index_px", "bidweek", "daily_mean"):
        blocks[name] = metrics(
            scored["predicted"],
            frame[name],
            previous=frame[name].shift(1),
            seasonal=frame[name].shift(12),
        )

    return {
        "months": [str(m) for m in scored.index],
        "window": f"{months[0]}..{months[-1]}",
        "netback": blocks,
        "netback_is_a_nowcast": True,
        "comparability_note": (
            "The netback figures are a NOWCAST: each month is priced from "
            "its own realised supply, demand, storage and Gulf Coast price. "
            "waha_price's out-of-sample MAE of $2.27 is a one-to-six-month-"
            "ahead FORECAST off the STEO vintage each origin could see. The "
            "two are not comparable and the better number is the easier "
            "question."
        ),
        "lp_adds_nothing": {
            "identical_months": int(
                (scored["predicted"] - rung_only).abs().lt(1e-9).sum()
            ),
            "of": len(scored),
            "dual_mae": metrics(scored["predicted"], frame["index_px"])["mae"],
            "rung_only_mae": metrics(rung_only, frame["index_px"])["mae"],
            "destination_price_alone_corr": metrics(gulf, frame["index_px"])[
                "correlation"
            ],
            "what_it_means": (
                "egress runs 12.95 to 18.78 Bcf/d against 25.25 of capacity, "
                "so no route ever fills and the dual is the residual rung's "
                "netback in every month but one. The model is measuring "
                "Waha = HSC - $0.53, a basis identity with one fitted "
                "constant."
            ),
        },
        "signal_the_structure_cannot_use": {
            "corr_egress_to_waha_discount": float(
                scored["must_leave"].corr(frame["index_px"].reindex(scored.index) - gulf)
            ),
            "what_it_means": (
                "the mechanism is real -- more gas chasing the same pipes "
                "means a wider discount, correctly signed at -0.54. The "
                "five-route step function cannot express it, because egress "
                "never leaves one step. Same fact as the zero-width fan."
            ),
        },
        "verdict_is_precommitted": False,
    }
