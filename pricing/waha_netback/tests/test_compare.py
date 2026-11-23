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
    """The headline target: the monthly mean of the month's daily prints."""
    return compare.targets(months)["daily_mean"]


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
    attrs = compare.targets(months).attrs["dropped"]
    assert any("2022-11-11" in str(d) for d in attrs["index_px"])
    # And the honest half: the filter does NOT apply to the two targets
    # built from the daily spot series, which is a different security with
    # no such fault. An undifferentiated list claimed it did.
    assert attrs["bidweek"] == []
    assert attrs["daily_mean"] == []


def test_the_metric_set_matches_the_old_models(actual, scored):
    m = compare.metrics(scored["predicted"], actual, previous=actual.shift(1))
    assert {
        "n", "me", "mae", "medae", "mse", "rmse", "max_abs", "correlation",
        "r2", "sd_predicted", "sd_realised", "direction", "flat_line_mae",
        "mae_persistence", "mae_expanding_mean",
    } <= set(m)


def test_the_lp_is_indistinguishable_from_the_residual_rung_alone(actual, scored):
    """THE FINDING. The dual equals `gulf_coast_price - fitted_spread` in 38
    of 39 months -- **39 of 39** once capacity is read per month rather
    than pinned at the 2026 anchor -- because egress never exhausts a
    route. The LP output and the rung alone are not merely close: they are
    the same number, to machine precision, in every month.

    The optimisation contributes exactly nothing on this sample.
    What the model is measuring is `Waha ≈ HSC − $0.53`: a basis identity
    with one fitted constant, dressed as a disposal LP. The LP's structure
    only starts doing work in months where a route fills, and no month in
    the observable sample is one."""
    gulf = pd.Series(
        {pd.Period(k, freq="M"): v for k, v in compare._settled_gulf_prices().items()}
    ).reindex(scored.index)
    rung_only = gulf - scored["residual_spread"]
    identical = (scored["predicted"] - rung_only).abs().lt(1e-9).sum()
    # ALL of them, once capacity is read per month rather than pinned: the
    # one month that had sat at the Gulf Coast rung did so only because
    # 2022 was being priced against 2026 capacity.
    assert identical == len(scored)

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
    # -0.32 on the headline target. It was -0.54 against the settlement
    # index, so switching to the quantity the model actually estimates
    # WEAKENS this finding by twenty points. Still correctly signed and
    # still far from nil, but weaker than first reported.
    assert scored["must_leave"].corr(discount) == pytest.approx(-0.32, abs=0.08)
    # And the dual's own sensitivity to it is the thing that is missing.
    assert scored["marginal_route"].value_counts().iloc[0] >= len(scored) - 2


def test_the_errors_are_not_concentrated_in_the_tight_months(actual, scored):
    """A RETRACTION, pinned so it is not re-argued.

    I reported that the errors concentrate where capacity would have had to
    bind -- the five worst months having above-average egress. That was
    measured against the settlement index. Against the monthly mean the
    models actually estimate it is FALSE: the five worst months average
    15.82 Bcf/d of egress against 16.13 overall, marginally BELOW average.

    The structural finding does not depend on it. The LP still cannot use
    the quantity signal, because the dual is constant inside a step and
    egress never leaves one -- that is shown by the rung-only comparison
    and by the zero-width fan, neither of which needs the errors to be
    concentrated anywhere. What is withdrawn is the claim that the error
    pattern independently corroborates it.

    The statistic is also not stable enough to claim the OPPOSITE. Reading
    capacity per month rather than pinning the anchor moved it from 15.82
    against 16.13 to 16.20 against 16.13 -- the sign flipped on a 0.07
    Bcf/d difference across a 16 Bcf/d mean. On 39 months that is noise,
    and the honest assertion is that the errors are not materially sorted
    by egress in either direction."""
    error = (scored["predicted"] - actual.reindex(scored.index)).abs()
    worst = error.sort_values(ascending=False).index[:5]
    gap = scored.loc[worst, "must_leave"].mean() - scored["must_leave"].mean()
    assert abs(gap) < 0.5, gap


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


# --------------------------------------------------------------------------
# The actual head-to-head
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def duel():
    return compare.head_to_head()


def test_both_models_are_scored_on_identical_months(duel):
    """The comparison I first reported differed in THREE ways and
    disclosed one. The horizon difference was stated; the window and the
    target were not.

    The netback model can price 2022-02..2025-04 (bounded by the Henry Hub
    gap); waha_price's holdout runs 2024-07..2026-08 (bounded below by the
    STEO archive). They overlap on ten months, and ten months is what a
    head-to-head may use."""
    assert duel["baseline"]["months"] == duel["netback"]["months"]
    assert duel["months"] == duel["netback"]["months"]
    assert len(duel["months"]) == 10
    assert duel["months"][0] == "2024-07"
    assert duel["months"][-1] == "2025-04"


def test_both_models_are_scored_against_the_same_target(duel):
    """And the second undisclosed difference. waha_price's own backtest
    scores against the mean of daily prints, which this plan's measured
    facts identify as the WRONG target -- off by about $0.80 from the
    settlement index the contract actually settles on. Scoring one model
    against the index and the other against mean-of-daily is not a
    comparison."""
    assert duel["baseline"]["target"] == duel["netback"]["target"]
    assert duel["baseline"]["target"] == "daily_mean"


def test_the_headline_target_is_what_the_models_estimate(duel):
    """Both models output ONE monthly number standing for the month's
    average daily rate: `monthly_panel`'s price column is the mean of the
    month's daily prints and the balance behind both models is in Bcf/d.
    So the target is that mean.

    An earlier version headlined the settlement index, on the argument
    that the index is what the basis contract settles against. True, and a
    different question -- the index validates a TRADEABLE signal, the
    monthly mean asks whether a model is accurate at the thing it
    estimates."""
    assert duel["target"] == "daily_mean"
    assert "average daily rate" in duel["target_why"]


def test_scoring_against_the_index_cost_the_netback_model_its_correlation(duel):
    """The size of the mistake, measured. On the monthly mean the netback
    model correlates about +0.84; on the settlement index, which it does
    not estimate, about +0.63. Twenty points of correlation thrown away by
    scoring against the wrong quantity."""
    on_target = duel["netback"]["metrics"]["correlation"]
    on_index = duel["netback"]["metrics_on_other_targets"]["index_px"]["correlation"]
    assert on_target > 0.80
    assert on_target - on_index > 0.15


def test_the_calendar_day_weighting_is_reported_as_a_sensitivity(duel):
    """Gas flows at the weekend at Friday's index, so a monthly average
    daily RATE arguably wants calendar-day weighting -- 30.4 days against
    20.3 business-day prints. It moves the target by +$0.034 on average
    and up to $0.59, so it is shown rather than chosen silently."""
    alt = duel["netback"]["metrics_on_other_targets"]["calendar_day_mean"]
    headline = duel["netback"]["metrics"]
    assert abs(alt["mae"] - headline["mae"]) < 0.30
    assert alt["correlation"] > 0.80


def test_the_horizon_difference_is_stated_not_implied(duel):
    """One is a nowcast and one is a one-to-six-month forecast. That is a
    real difference in difficulty and it is the first thing the result
    says, because the easier question gets the better number."""
    assert duel["netback"]["horizon"] == "nowcast"
    assert "1-6" in duel["baseline"]["horizon"]
    assert duel["netback_is_a_nowcast"] is True


def test_no_verdict_is_declared(duel):
    assert duel["verdict_is_precommitted"] is False
    assert "verdict" not in duel


def test_the_long_window_r2_is_a_window_effect_not_skill(duel, actual, scored):
    """The number I first reported was +0.812 over 39 months. On the ten
    months the two models actually share it is NEGATIVE.

    Both are true and the difference is the window, not the model. The
    39-month window spans 2022's high prices through 2024's collapse, so a
    model that tracks the level at all scores a high R² on it. The ten
    shared months have far less level variation, and against that the
    netback model explains less than the realised mean does.

    A headline R² measured over a window chosen for data availability is a
    statement about the window. The matched-window figure is the one a
    comparison may use."""
    long_window = compare.metrics(scored["predicted"], actual)["r2"]
    matched = duel["netback"]["metrics"]["r2"]
    assert long_window == pytest.approx(0.65, abs=0.06)
    assert matched < 0.0
    assert duel["netback"]["metrics"]["n"] == 10


def test_both_models_are_poor_on_the_matched_window(duel):
    """The honest summary of the head-to-head. The netback model's MAE is
    lower ($1.40 against $1.76) and its correlation higher (+0.63 against
    +0.36), but BOTH have a negative R² -- each explains less than the
    realised mean would -- and the forecast model barely separates from a
    flat line at its own mean. A lower MAE between two models that both
    fail the same basic test is a ranking, not a result."""
    netback = duel["netback"]["metrics"]
    baseline = duel["baseline"]["metrics"]
    assert netback["mae"] < baseline["mae"]
    assert netback["r2"] < 0.0
    assert baseline["r2"] < 0.0
    assert baseline["mae"] >= baseline["flat_line_mae"] * 0.97


def test_the_old_models_own_target_was_the_right_one(duel):
    """A retraction, pinned so it is not quietly re-argued.

    I previously recorded that moving waha_price onto the settlement index
    cost it fourteen cents of MAE, and concluded its original target "was
    wrong in the flattering direction". That was backwards. Its original
    target -- the monthly mean of daily prints -- is the correct one for
    what it estimates, and the index is the quantity it does NOT estimate.
    It scores better on its own target because its own target is right,
    not because the target was chosen to flatter it."""
    on_target = duel["baseline"]["metrics"]["mae"]
    on_index = duel["baseline"]["metrics_on_other_targets"]["index_px"]["mae"]
    assert on_target < on_index


# --------------------------------------------------------------------------
# Where the apparent skill comes from
# --------------------------------------------------------------------------


def test_the_destination_price_is_known_before_the_month_begins():
    """The timing check, so the leak question is settled on evidence.

    Both legs of the Gulf Coast price -- the Inside FERC HSC basis and the
    NYMEX Henry Hub contract -- take their last print 3 to 6 days BEFORE
    the delivery month starts, median 4. So using them to explain that
    month's average is not look-ahead in the temporal sense. It is
    something else, which the tests below name."""
    import curves

    for folder in ("fbhsm", "ngz"):
        frame = curves.read_folder(curves.DATA / folder)
        last = frame.sort_values("as_of").groupby("delivery_month").tail(1)
        last = last[
            (last.delivery_month >= pd.Period("2022-01", freq="M"))
            & (last.delivery_month <= pd.Period("2025-04", freq="M"))
        ]
        lead = (
            last.delivery_month.apply(lambda p: p.start_time) - last.as_of
        ).dt.days
        assert lead.min() >= 1, folder
        assert lead.median() == pytest.approx(4, abs=2), folder


def test_the_high_prices_are_read_off_the_gulf_coast_not_forecast(scored, actual):
    """WHY THE BACKTEST CHART LOOKS GOOD, and why that is not skill.

    The chart shows the model tracking $6-$8 through 2022. It is not
    forecasting those levels -- Henry Hub was $6-$9 in 2022, so Houston
    Ship Channel was, so the model prints it minus the fitted spread.
    2022-06: HSC settled $8.781, the model says $8.544, realised was
    $7.093.

    The model carries no view on the level at all. The level is an input
    it copies."""
    gulf = pd.Series(
        {pd.Period(k, freq="M"): v for k, v in compare._settled_gulf_prices().items()}
    ).reindex(scored.index)
    implied = gulf - scored["residual_spread"]
    assert (scored["predicted"] - implied).abs().max() < 0.6
    high = scored.index[actual.reindex(scored.index) > 4.0]
    assert len(high) >= 5
    # Every high model print has a high Gulf Coast settle behind it.
    assert (gulf[high] > 4.0).all()


def test_the_market_s_own_waha_forward_beats_the_model_on_every_metric(
    scored, actual
):
    """THE BENCHMARK THAT SETTLES IT.

    The Waha basis contract publishes a forward for the same delivery
    month, settling at the same moment as the Gulf Coast price the model
    reads -- about four days before the month begins. Anyone can read it
    off a screen.

    It scores MAE $0.805, correlation +0.904, R2 +0.787. The model scores
    $1.091, +0.877, +0.653. The forward wins on all three, and plain
    persistence -- last month's realised average -- wins too at $0.830.

    So the model is not merely unskilful against naive benchmarks: it is
    beaten by the quoted price of the very thing it is predicting,
    available at the same time and for nothing."""
    import curves

    forward = (
        curves.settles(curves.DATA / "fbwam") + curves.settles(curves.DATA / "ngz")
    ).reindex(scored.index)
    market = compare.metrics(forward, actual)
    model = compare.metrics(scored["predicted"], actual)
    assert market["mae"] < model["mae"]
    assert market["correlation"] > model["correlation"]
    assert market["r2"] > model["r2"]
    assert market["mae"] < 0.9


def test_the_one_real_look_ahead_is_inert_because_the_quantity_leg_does_nothing(
    scored,
):
    """Named rather than buried, and measured rather than argued.

    The balance inputs -- supply, local demand, net storage for the month
    being priced -- ARE realised values at the latest vintage, which is
    genuine look-ahead: nobody knows them until after the month ends.

    It changes nothing, and for an unflattering reason. The dual is the
    residual rung's netback in every month but one, so perturbing how much
    gas has to leave by a whole Bcf/d in either direction leaves the
    published price identical. The only input that could have leaked is
    the only input that does not affect the answer."""
    import lp
    import stack

    gulf = {k: v for k, v in compare._settled_gulf_prices().items()}
    unchanged = 0
    for month in [str(m) for m in scored.index[:12]]:
        row = scored.loc[pd.Period(month, freq="M")]
        routes = stack.netbacks(
            month,
            {"gulf_coast": gulf[month]},
            wti_midland=84.0,
            residual_spread_usd=float(row["residual_spread"]),
        )
        base = lp.solve(must_leave=float(row["must_leave"]), routes=routes)
        moved = lp.solve(must_leave=float(row["must_leave"]) + 1.0, routes=routes)
        unchanged += base["dual_usd_mmbtu"] == moved["dual_usd_mmbtu"]
    assert unchanged >= 11


def test_the_band_does_not_contain_the_outcome_and_the_reason_is_measured():
    """The acceptance test, run. Coverage is 4 of 39.

    The band carries capacity uncertainty and none of the model's own
    $0.99 error, so a half-dollar interval around a point estimate that
    is off by a dollar cannot contain the outcome. Misses go both ways,
    which rules out a bias a shift would fix. And it is EXACTLY ZERO in
    35 of 39 months -- flat for three years, then a chasm in mid-2024."""
    frame = compare.band_backtest(draws=200)
    assert frame.attrs["coverage"] < 0.25
    assert frame.attrs["zero_width_months"] > 30
    assert frame.attrs["misses_above"] > 5
    assert frame.attrs["misses_below"] > 5
    # And what it would take, so the next person does not have to re-derive it.
    assert frame.attrs["width_for_80pc"] == pytest.approx(3.1, abs=0.6)


def test_the_published_summary_and_the_test_docstrings_agree():
    """The stale-number defect, caught by the dashboard build rather than
    by this suite.

    `summary.json/backtest_metrics` is generated from the run; the
    docstrings above are typed. They disagreed -- 1.091 against 1.105 --
    because the per-month capacity fix moved every month onto the
    residual rung and nobody re-typed the prose. A dashboard reading both
    showed two different truths on one page."""
    import json

    body = json.loads(
        (
            Path(__file__).resolve().parents[1] / "runs" / "forecast" / "summary.json"
        ).read_text()
    )
    published = body["backtest_metrics"]
    measured = compare.metrics(
        compare.netback_history(compare.scoreable_months())
        .set_index("month")["predicted"]
        .set_axis(
            pd.PeriodIndex(
                compare.netback_history(compare.scoreable_months())["month"], freq="M"
            )
        ),
        compare.targets(compare.scoreable_months())["daily_mean"],
    )
    assert published["mae"] == pytest.approx(measured["mae"], abs=0.01)
    assert published["correlation"] == pytest.approx(measured["correlation"], abs=0.01)
