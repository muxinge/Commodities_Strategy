"""Tests for the live forecast path's own curve handling.

`forecast.build` used to take `waha_curve(tidy, tidy.as_of.max())` -- every
delivery month in the drop, in calendar order -- and hand it straight to a
simulation that lines promptness loadings up with strip *positions*. The
licence to do that is `curve.strip_as_of`'s contract: a contiguous,
nearest-first strip with the month under way excluded. The shipped caller
never called it, and the backtest had a guard the live path lacked.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from curve import load_curve, waha_curve
from forecast import live_strip
from simulate import fit_factors, simulate_paths

DATA = Path(__file__).parent.parent / "data"


def _tidy(as_of, delivery_months):
    """A minimal two-leg panel quoting every month in `delivery_months` on
    a short run of days ending at `as_of`."""
    days = pd.date_range(end=pd.Timestamp(as_of), periods=40, freq="B")
    rows = []
    for offset, day in enumerate(days):
        for rank, month in enumerate(delivery_months):
            period = pd.Period(month, freq="M")
            rows.append(dict(
                as_of=day, delivery_month=period, leg="hh",
                security=f"hh {month}", last=3.0 + 0.05 * rank + 0.01 * offset,
                bid=pd.NA, stale=False,
            ))
            rows.append(dict(
                as_of=day, delivery_month=period, leg="waha_basis",
                security=f"basis {month}", last=-0.4 - 0.02 * rank - 0.005 * offset,
                bid=pd.NA, stale=False,
            ))
    return pd.DataFrame(rows)


@pytest.mark.skipif(not DATA.exists(), reason="Bloomberg exports absent")
def test_live_strip_reproduces_todays_shipped_curve_exactly():
    """The fix must not move a published number. Today's drop holds exactly
    six contiguous delivery months starting one month out, so the strip and
    the old whole-drop call agree to the bit -- which is why the forecast
    above is unchanged."""
    tidy = load_curve(DATA)
    old = waha_curve(tidy, tidy.as_of.max()).waha
    new = live_strip(tidy)
    assert list(new.index) == list(old.index)
    assert np.array_equal(new.to_numpy(), old.to_numpy())


def test_a_seventh_contract_no_longer_breaks_the_live_forecast():
    """`PULL.md` Tier 2 plans a seventh contract. The old call handed all
    seven months to `simulate_paths` against a six-level calibration, which
    *raises*; the strip cuts to the nearest six and runs.
    """
    as_of = pd.Timestamp("2026-11-11")
    seven = _tidy(as_of, ["2026-12", "2027-01", "2027-02", "2027-03",
                          "2027-04", "2027-05", "2027-06"])
    factors = fit_factors(seven)

    whole_drop = waha_curve(seven, as_of).waha
    assert len(whole_drop) == 7
    with pytest.raises(ValueError, match="delivery months but the factors"):
        simulate_paths(whole_drop, factors, months=6, paths=2, seed=0)

    strip = live_strip(seven)
    assert [str(m) for m in strip.index] == [
        "2026-12", "2027-01", "2027-02", "2027-03", "2027-04", "2027-05"
    ]
    assert simulate_paths(strip, factors, months=6, paths=2, seed=0).shape == (2, 7, 6)


def test_a_gap_in_the_strip_is_refused_rather_than_mispriced():
    """The silent failure, and the worse of the two. A non-contiguous drop
    has the right *width*, so nothing downstream complains -- every delivery
    month simply carries the loadings of a promptness it does not stand at.
    """
    as_of = pd.Timestamp("2026-11-11")
    gapped = _tidy(as_of, ["2026-12", "2027-01", "2027-03", "2027-04",
                           "2027-05", "2027-06"])
    assert len(waha_curve(gapped, as_of)) == 6  # the old call sails through
    with pytest.raises(ValueError, match="contiguous"):
        live_strip(gapped)


# --- what `summary.json` has to say about the two models -----------------
#
# The component now publishes two different estimators in one file: the
# seasonal median as `base` and the rolling-intrinsic distribution as
# everything else. A reader of `summary.json` must not have to guess which
# series is which, or which MAE belongs to which.


def test_the_summary_publishes_both_series_each_with_its_own_mae():
    from forecast import ROLLING_P50_MAE_BCF, SEASONAL_MAE_BCF, published_series

    months = pd.period_range("2026-12", "2027-05", freq="M")
    seasonal = pd.Series([-0.758, -4.855, -4.053, 1.713, 2.675, 3.701], index=months)
    table = pd.DataFrame({"p50": [-10.49, -7.94, -5.43, 7.07, 6.80, 6.92]}, index=months)

    block = published_series(seasonal, table)

    assert block["base"]["change_mae_bcf"] == SEASONAL_MAE_BCF == 2.90
    assert block["rolling_intrinsic_p50"]["change_mae_bcf"] == ROLLING_P50_MAE_BCF == 4.87
    assert block["base"]["bcf_per_month"]["2026-12"] == pytest.approx(-0.758)
    assert block["rolling_intrinsic_p50"]["bcf_per_month"]["2026-12"] == pytest.approx(-10.49)
    # each series says in words what it ships as, so neither can be mistaken
    assert "`base`" in block["base"]["ships_as"]
    assert block["rolling_intrinsic_p50"]["ships_as"].startswith("nothing on the")
    assert "seasonal median" in block["base"]["label"]
    assert "seasonal" not in block["rolling_intrinsic_p50"]["label"]


def test_the_two_summary_series_cover_the_same_delivery_months():
    """Two series published side by side on different month sets would be
    read as a disagreement that is really a misalignment."""
    from forecast import published_series

    months = pd.period_range("2026-12", "2027-05", freq="M")
    seasonal = pd.Series(range(6), index=months, dtype=float)
    table = pd.DataFrame({"p50": range(6)}, index=months, dtype=float)

    block = published_series(seasonal, table)
    assert set(block["base"]["bcf_per_month"]) == set(
        block["rolling_intrinsic_p50"]["bcf_per_month"]
    )
    with pytest.raises(ValueError, match="2027-05"):
        published_series(seasonal.drop(months[-1]), table)


def test_a_strip_that_does_not_start_at_the_prompt_month_is_refused():
    """Promptness level 1 is the nearest forward month *quoted*, which is
    one month to delivery only when the strip is anchored there. A drop
    starting three months out is six contiguous months and still wrong.
    """
    as_of = pd.Timestamp("2026-11-11")
    deferred = _tidy(as_of, ["2027-02", "2027-03", "2027-04", "2027-05",
                             "2027-06", "2027-07"])
    assert len(waha_curve(deferred, as_of)) == 6
    with pytest.raises(ValueError, match="2026-12"):
        live_strip(deferred)
