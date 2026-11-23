"""Scoring both models, and the interrogation of the netback model's score.

The netback model's headline numbers against the settlement index look
excellent -- MAE $0.75 where the repaired `waha_price` scores $2.27, R²
+0.81 against -1.09, correlation +0.93 against +0.13. Every test below
exists because that comparison is not what it appears to be, and the
numbers that matter are the ones that say so.

Two things are wrong with reading it as a win.

It is not a forecast. `netback_price` is handed the month's REALISED
supply, demand, storage and Gulf Coast price and asked to explain the Waha
index. The old model's $2.27 is a one-to-six-month-ahead forecast from the
STEO vintage each origin could actually see. A nowcast beating a forecast
is arithmetic, not skill.

And the LP is doing almost nothing. The dual equals `gulf_price - spread`
in 38 of the 39 scored months, because egress never reaches the capacity
where a route runs out. What the number measures is `Waha ≈ HSC − $0.53`,
a basis identity with one fitted constant.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
PRICING = Path(__file__).resolve().parents[3] / "pricing"
if str(PRICING) not in sys.path:
    sys.path.insert(0, str(PRICING))

import compare  # noqa: E402


@pytest.fixture(scope="module")
def months():
    return compare.scoreable_months()


@pytest.fixture(scope="module")
def scored(months):
    frame = compare.netback_history(months).set_index("month")
    frame.index = pd.PeriodIndex(frame.index, freq="M")
    return frame


@pytest.fixture(scope="module")
def actual(months):
    return compare.targets(months)["index_px"]


def test_the_settlement_index_is_the_contract_identity_not_a_daily_mean(months):
    """ICE spec: Floating A is the Platts Inside FERC Waha monthly index,
    Floating B the NYMEX Henry Hub final settlement, so index = basis +
    hub. Pinned as NOT the mean of daily prints, which is the wrong target
    the old model was scored against: on this window mean-of-daily is off
    by $0.80 on average and $2.61 at worst."""
    frame = compare.targets(months)
    gap = (frame["index_px"] - frame["daily_mean"]).abs()
    assert gap.mean() == pytest.approx(0.80, abs=0.08)
    assert gap.max() == pytest.approx(2.61, abs=0.15)


def test_the_bidweek_proxy_corroborates_the_index(months):
    """Two independent constructions of the same thing: the contract
    identity, and the average of the last five business days before the
    month began, which is when the index is traded. They agree at corr
    0.93 with a median difference under ten cents, which is what lets the
    proxy stand in across the Henry Hub gap."""
    frame = compare.targets(months).dropna(subset=["index_px", "bidweek"])
    assert frame["index_px"].corr(frame["bidweek"]) == pytest.approx(0.928, abs=0.02)
    assert (frame["index_px"] - frame["bidweek"]).median() == pytest.approx(
        0.095, abs=0.05
    )


def test_the_corrupt_bloomberg_days_are_filtered_and_named(months):
    """2022-11-11 moves the whole Waha curve by -$13.3 on every delivery
    month at once, which no market does."""
    dropped = compare.targets(months).attrs["dropped"]
    assert any("2022-11-11" in str(d) for d in dropped)


def test_the_metric_set_matches_the_old_models(actual, scored):
    m = compare.metrics(scored["predicted"], actual, previous=actual.shift(1))
    assert {
        "n", "me", "mae", "medae", "mse", "rmse", "max_abs", "correlation",
        "r2", "sd_predicted", "sd_realised", "direction", "flat_line_mae",
        "mae_persistence", "mae_expanding_mean",
    } <= set(m)


def test_the_lp_is_indistinguishable_from_the_residual_rung_alone(actual, scored):
    """THE FINDING. The dual equals `gulf_coast_price - fitted_spread` in 38
    of 39 months, because egress runs 12.95 to 18.78 Bcf/d against 25.25 of
    capacity and no route ever runs out. Scoring the two gives MAE $0.7481
    against $0.7608 and R² +0.8120 against +0.8109.

    So the optimisation contributes about a cent of MAE on this sample.
    What the model is measuring is `Waha ≈ HSC − $0.53`: a basis identity
    with one fitted constant, dressed as a disposal LP. The LP's structure
    only starts doing work in months where a route fills, and no month in
    the observable sample is one."""
    gulf = pd.Series(
        {pd.Period(k, freq="M"): v for k, v in compare._settled_gulf_prices().items()}
    ).reindex(scored.index)
    rung_only = gulf - scored["residual_spread"]
    identical = (scored["predicted"] - rung_only).abs().lt(1e-9).sum()
    assert identical >= len(scored) - 1

    full = compare.metrics(scored["predicted"], actual)
    naive = compare.metrics(rung_only, actual)
    assert abs(full["mae"] - naive["mae"]) < 0.05
    assert abs(full["r2"] - naive["r2"]) < 0.02


def test_the_destination_price_alone_already_correlates_as_well(actual, scored):
    """And the fitted spread is a level shift, not a signal. The Gulf Coast
    price with no spread and no LP correlates +0.936 with the Waha index --
    marginally HIGHER than the full model's +0.934. The spread removes the
    bias, which is what lifts R² from +0.67 to +0.81; it adds no
    co-movement, because it is a constant."""
    gulf = pd.Series(
        {pd.Period(k, freq="M"): v for k, v in compare._settled_gulf_prices().items()}
    ).reindex(scored.index)
    bare = compare.metrics(gulf, actual)
    full = compare.metrics(scored["predicted"], actual)
    assert bare["correlation"] >= full["correlation"] - 0.01
    assert bare["r2"] < full["r2"]


def test_the_quantity_carries_real_signal_the_lp_cannot_express(actual, scored):
    """The part worth keeping, and the reason the structural verdict is
    "wrong shape" rather than "wrong idea".

    How much gas has to leave the basin correlates -0.54 with the Waha
    discount to the Gulf Coast -- correctly signed and far from nil: more
    gas chasing the same pipes means a wider discount. The mechanism is
    real and measurable.

    The five-route step-function LP cannot use it. Egress never leaves the
    residual route's step, so the dual is constant in the one variable that
    carries the information. That is the same fact as the zero-width fan,
    seen from the other side."""
    gulf = pd.Series(
        {pd.Period(k, freq="M"): v for k, v in compare._settled_gulf_prices().items()}
    ).reindex(scored.index)
    discount = actual.reindex(scored.index) - gulf
    assert scored["must_leave"].corr(discount) == pytest.approx(-0.54, abs=0.10)
    # And the dual's own sensitivity to it is the thing that is missing.
    assert scored["marginal_route"].value_counts().iloc[0] >= len(scored) - 2


def test_the_model_misses_precisely_the_tight_months(actual, scored):
    """2025-04 is the highest egress month in the sample at 18.78 Bcf/d and
    printed -$0.86; the model says +$2.87. The errors are not scattered --
    they are concentrated where capacity would have had to bind and the
    stack says it did not."""
    error = (scored["predicted"] - actual.reindex(scored.index)).abs()
    worst = error.sort_values(ascending=False).index[:5]
    assert scored.loc[worst, "must_leave"].mean() > scored["must_leave"].mean()


def test_a_nowcast_is_not_compared_to_a_forecast(scored):
    """The comparison this module must not silently make. `netback_price`
    reads the month's realised balance and realised Gulf Coast price;
    `waha_price`'s $2.27 is a 1-6 month-ahead forecast off the STEO vintage
    each origin could see. Any head-to-head has to say which is which."""
    assert compare.netback_price.__doc__ is not None
    assert "out of sample" in compare.netback_price.__doc__
    assert "strictly before" in compare.netback_price.__doc__.lower()


def test_the_fitted_spread_never_sees_the_month_it_prices(scored):
    """The one fitted number is re-estimated from slack months strictly
    before each scored month, so it moves across the sample. A constant
    spread would mean the fit saw everything."""
    assert scored["residual_spread"].nunique() > 1
