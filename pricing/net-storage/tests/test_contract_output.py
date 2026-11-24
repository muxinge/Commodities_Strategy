"""Tests that the net-storage forecast emits the shared output contract.

Run (from pricing/net-storage/): .venv/bin/python -m pytest tests -q
"""
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

# `contract.py` lives in pricing/, two levels up from this test file
# (tests -> net-storage -> pricing). Mirrors the bootstrap in
# pricing/tests/conftest.py. conftest.py in this directory already puts
# src/ on sys.path for `forecast`.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contract import SCENARIOS, CORE_COLUMNS, ContractError, validate  # noqa: E402
from forecast import to_contract  # noqa: E402

TODAY = date(2026, 11, 13)

# Native shape, as produced by `_long_format(scenario_table(...), ...)`:
# component/month/scenario/value(Bcf)/unit/sign_convention/method/issued/
# curve_as_of. Deliberately starts at "2026-11" (today's bom month) so the
# contract horizon (2026-11 bom + 2026-12..2027-05) is fully covered without
# needing a fill, except we drop "2027-05" below to exercise the nearest-
# month backfill required by ambiguity 5.
_MONTHS_BCF = {
    # month: (mean, worst, best, p05, p25, p50, p75, p95), all Bcf/month,
    # sign convention positive = injection. May is an injection month.
    "2026-11": (-40, -70, -10, -65, -50, -40, -30, -15),
    # December is deliberately degenerate, as the live December is: every
    # rolling quantile on one point, so the seasonal base falls outside it.
    "2026-12": (-55, -55, -55, -55, -55, -55, -55, -55),
    "2027-01": (-60, -90, -25, -85, -70, -60, -50, -30),
    "2027-02": (-50, -80, -15, -75, -60, -50, -40, -20),
    "2027-03": (10, -15, 40, -10, 2, 10, 20, 35),
    "2027-04": (45, 15, 75, 20, 35, 45, 55, 70),
    # 2027-05 intentionally omitted from the native frame.
}
_LABELS = ("mean", "worst", "best", "p05", "p25", "p50", "p75", "p95")

# The seasonal median, in Bcf/month -- what now ships as `base`. Chosen to
# differ from every p50 above, so a test that passes could not be reading
# the rolling median by accident, and to put December's base outside its
# rolling band (clamp high) and April's below its p05 (clamp low).
_SEASONAL_BCF = {
    "2026-11": -12.0,
    "2026-12": -20.0,
    "2027-01": -45.0,
    "2027-02": -52.0,
    "2027-03": 3.0,
    "2027-04": 8.0,
}


def _native_storage_rows():
    rows = []
    for month, values in _MONTHS_BCF.items():
        for label, value in zip(_LABELS, values):
            rows.append(dict(
                component="NetStorage", month=month, scenario=label,
                value=float(value), unit="Bcf",
                sign_convention="positive = net injection (storage as demand)",
                method="rolling_intrinsic", issued="2026-11-13",
                curve_as_of="2026-11-10",
            ))
    return pd.DataFrame(rows)


NATIVE_STORAGE = _native_storage_rows()
SEASONAL = pd.Series(
    {pd.Period(month, freq="M"): value for month, value in _SEASONAL_BCF.items()}
)


def _contract(native=NATIVE_STORAGE, seasonal=SEASONAL, today=TODAY):
    return to_contract(native, today, seasonal)


def test_net_storage_sign_convention_is_positive_for_injection():
    f = _contract()
    inject = f[(f.period == "2027-05") & (f.scenario == "base")].value.iloc[0]
    assert inject > 0  # May is an injection month


def test_net_storage_values_are_bcf_per_day_not_bcf_per_month():
    f = _contract()
    validate(f, "NetStorage")  # magnitude band catches Bcf/month


def test_net_storage_emits_only_the_netstorage_component_and_no_total():
    f = _contract()
    assert set(f.component) == {"NetStorage"}


def test_net_storage_core_columns_in_order():
    f = _contract()
    assert list(f.columns[: len(CORE_COLUMNS)]) == list(CORE_COLUMNS)


def test_net_storage_all_nine_scenarios_present():
    f = _contract()
    assert set(f.scenario) == set(SCENARIOS)


def test_net_storage_warm_cold_and_production_scenarios_repeat_base():
    f = _contract()
    row = f[f.period == "2026-12"].set_index("scenario").value
    for scenario in ("warm", "cold", "high_production", "low_production"):
        assert row[scenario] == pytest.approx(row["base"])


def test_net_storage_bcf_per_month_divided_by_days_in_month():
    f = _contract()
    base_dec = f[(f.period == "2026-12") & (f.scenario == "base")].value.iloc[0]
    assert base_dec == pytest.approx(-20 / 31, abs=1e-6)  # December has 31 days


def test_net_storage_missing_month_is_filled_from_nearest_available_and_noted():
    """2027-05 has no native row; it must be backfilled from the nearest
    available native month (2027-04), not invented."""
    f = _contract()
    row = f[(f.period == "2027-05") & (f.scenario == "base")]
    assert len(row) == 1
    assert row.value.iloc[0] == pytest.approx(8 / 30, abs=1e-6)  # April's base
    assert "2027-04" in row.method.iloc[0]


def test_net_storage_daily_periods_repeat_the_owning_months_value():
    f = _contract()
    days = f[(f.period_type == "day") & (f.scenario == "base")]
    assert len(days) == 14
    # today is 2026-11-13; the 14-day window (11-14..11-27) stays in November.
    expected = -12 / 30  # November has 30 days
    assert all(v == pytest.approx(expected, abs=1e-6) for v in days.value)
    assert days.method.str.contains("owning month").all()


def test_the_band_warning_reaches_the_file_the_pricing_model_reads():
    """The p05/p95 warning lived in `README.md` and `summary.json`. A
    consumer reads neither: it reads `net_storage_contract.csv`, whose
    `method` column is the caveat channel the contract provides and which
    already carries other caveats inline. Measured coverage is 70% against
    a nominal 90%, so "90% interval" must not be inferable from the file
    itself."""
    f = _contract()
    for scenario in ("p05", "p95"):
        methods = f[f.scenario == scenario].method
        assert len(methods)
        assert methods.str.contains("NOT a 90% interval").all()
        assert methods.str.contains("70%").all()
    # and it is not pasted onto rows it does not describe
    assert not f[f.scenario == "base"].method.str.contains("90% interval").any()


def test_the_unscored_inner_band_says_so_on_the_contract():
    """p25/p75 ship as first-class contract scenarios and were never
    scored at all -- `backtest.score` emits only p05/p95. A reader told
    that p05/p95 are not a 90% interval would reasonably assume the inner
    pair had been checked."""
    f = _contract()
    for scenario in ("p25", "p75"):
        methods = f[f.scenario == scenario].method
        assert len(methods)
        assert methods.str.contains("NEVER been scored").all()
    assert not f[f.scenario == "p05"].method.str.contains("NEVER been scored").any()


# --- `base` is the seasonal median; everything else stays rolling ---------
#
# Measured over 18 point-in-time origins, the rolling-intrinsic p50 scores
# 4.87 Bcf change MAE against the seasonal median's 2.90. The desk's call is
# that `base` is the better estimate of what storage will actually do, and
# that the band, the Monte Carlo and every other scenario stay rolling.


def test_base_is_the_seasonal_median_not_the_rolling_p50():
    f = _contract()
    base = f[(f.period == "2027-01") & (f.scenario == "base")].value.iloc[0]
    assert base == pytest.approx(-45 / 31, abs=1e-6)        # the seasonal median
    assert base != pytest.approx(-60 / 31, abs=1e-6)        # and not the rolling p50


def test_the_base_row_says_it_is_the_seasonal_median():
    """A consumer reads the contract file, not the README."""
    f = _contract()
    methods = f[f.scenario == "base"].method
    assert methods.str.contains("seasonal median").all()
    assert not f[f.scenario == "p05"].method.str.contains("seasonal median").any()


def test_every_scenario_but_base_is_still_the_rolling_band():
    """February's rolling band already contains its seasonal base, so
    nothing is clamped there and the quantiles must be untouched."""
    f = _contract()
    row = f[f.period == "2027-02"].set_index("scenario").value
    for scenario, bcf in (("p05", -75), ("p25", -60), ("p75", -40), ("p95", -20)):
        assert row[scenario] == pytest.approx(bcf / 28, abs=1e-6)


def test_a_base_outside_the_rolling_band_widens_the_band_to_contain_it():
    """December's rolling band is a single point, so the seasonal base falls
    outside it and `p05` would otherwise sit ABOVE `base` -- which inverts
    what the scenario means for anything weighting that tail."""
    f = _contract()
    row = f[f.period == "2026-12"].set_index("scenario").value
    assert row["base"] == pytest.approx(-20 / 31, abs=1e-6)
    assert row["p05"] == pytest.approx(-55 / 31, abs=1e-6)   # the rolling point, kept
    assert row["p95"] == pytest.approx(-20 / 31, abs=1e-6)   # widened up to base
    assert row["p25"] == pytest.approx(-55 / 31, abs=1e-6)
    assert row["p75"] == pytest.approx(-20 / 31, abs=1e-6)


def test_a_base_below_the_rolling_band_widens_the_low_side():
    """April is the mirror case: the seasonal median is below the whole
    rolling band, so p05 and p25 come down to it."""
    f = _contract()
    row = f[f.period == "2027-04"].set_index("scenario").value
    assert row["base"] == pytest.approx(8 / 30, abs=1e-6)
    assert row["p05"] == pytest.approx(8 / 30, abs=1e-6)
    assert row["p25"] == pytest.approx(8 / 30, abs=1e-6)
    assert row["p75"] == pytest.approx(55 / 30, abs=1e-6)    # untouched above
    assert row["p95"] == pytest.approx(70 / 30, abs=1e-6)


def test_a_clamped_row_says_so_in_its_own_method():
    f = _contract()
    clamped = f[(f.period == "2026-12") & (f.scenario == "p95")].method.iloc[0]
    assert "clamp" in clamped.lower()
    untouched = f[(f.period == "2027-02") & (f.scenario == "p95")].method.iloc[0]
    assert "clamp" not in untouched.lower()


def test_every_emitted_row_keeps_p05_le_p25_le_base_le_p75_le_p95():
    """The ordering invariant, on every period the file carries -- the 14
    day rows included, since a day consumer never sees the months."""
    f = _contract()
    assert set(f.period_type) == {"bom", "month", "day"}
    for period, rows in f.groupby("period"):
        v = rows.set_index("scenario").value
        assert v["p05"] <= v["p25"] <= v["base"] <= v["p75"] <= v["p95"], period


def test_an_inverted_band_is_refused_rather_than_shipped():
    """The invariant is enforced, not merely arranged for: a native frame
    whose quantiles are out of order must raise, not quietly ship."""
    broken = NATIVE_STORAGE.copy()
    mask = (broken.month == "2027-02") & (broken.scenario == "p95")
    broken.loc[mask, "value"] = -90.0      # p95 below p05
    with pytest.raises(ValueError, match="2027-02"):
        _contract(native=broken)


# --- `band_status`, because the warning in `method` is free text ----------
#
# An integration review measured 17 of 21 periods in the shipped contract
# carrying a fully degenerate band, and found that the consumer checks
# `method` is non-empty and discards the content. `contract.py` allows extra
# columns after the core ones; this is one a consumer can branch on.


def test_band_status_is_emitted_after_the_core_columns():
    f = _contract()
    assert list(f.columns[: len(CORE_COLUMNS)]) == list(CORE_COLUMNS)
    assert "band_status" in f.columns[len(CORE_COLUMNS):]
    assert f.band_status.notna().all()


def test_band_status_names_the_clamp_the_untouched_band_and_the_degenerate_one():
    f = _contract()
    status = f.drop_duplicates("period").set_index("period").band_status
    assert status["2026-12"] == "clamped_to_base"
    assert status["2027-04"] == "clamped_to_base"
    assert status["2027-02"] == "rolling_intrinsic"


def test_a_band_still_degenerate_after_the_clamp_is_labelled_degenerate():
    """The clamp cannot help when the seasonal base sits exactly on the
    rolling point: the band is then genuinely empty and says so."""
    native = NATIVE_STORAGE[NATIVE_STORAGE.month != "2027-03"].copy()
    flat = NATIVE_STORAGE[NATIVE_STORAGE.month == "2027-03"].copy()
    flat["value"] = 3.0                   # every quantile on the seasonal base
    f = _contract(native=pd.concat([native, flat], ignore_index=True))
    row = f[f.period == "2027-03"]
    assert set(row.band_status) == {"degenerate"}
    assert row.set_index("scenario").value["p05"] == pytest.approx(3 / 31, abs=1e-6)


def test_every_row_of_a_period_carries_that_periods_band_status():
    """Including the day rows, which are the only rows some consumers read."""
    f = _contract()
    days = f[f.period_type == "day"]
    assert len(days) == 14 * len(SCENARIOS)
    assert set(days.band_status) == {"clamped_to_base"}  # November's own band


def test_band_shape_counts_the_one_sided_bands_the_clamp_leaves_behind():
    """`clamped_to_base` is not the same as "has a band". Where the whole
    rolling band sat on one side of the seasonal base, the clamp gives the
    period a spread on that side and `p75 == p95 == base` on the other, and
    a summary that reported only `degenerate: 0` would read as if the
    period now carried two-sided risk."""
    from forecast import band_shape

    shape = band_shape(_contract())
    assert shape["periods"] == 21
    # only February and March carry a rolling band that already contained
    # its own base; January's base (-45) sits above its rolling p75 (-50),
    # so the clamp fires there too
    assert shape["counts"] == {"clamped_to_base": 19, "rolling_intrinsic": 2}
    # November (bom + its 14 days) and December have no upside left at all
    assert shape["no_upside_periods"] == 16
    # April's base is below its whole rolling band, and May is filled from
    # April, so those two have no downside
    assert shape["no_downside_periods"] == 2


# --- a seasonal median that does not exist is refused ---------------------


def test_a_month_without_a_seasonal_median_is_refused_not_filled_with_p50():
    """Fewer than two same-calendar-month observations means NaN, and NaN
    silently falling back to the rolling p50 would publish the losing
    estimator under the winning one's label."""
    with pytest.raises(ValueError, match="2027-01"):
        _contract(seasonal=SEASONAL.drop(pd.Period("2027-01", freq="M")))
    nan_seasonal = SEASONAL.copy()
    nan_seasonal[pd.Period("2027-01", freq="M")] = float("nan")
    with pytest.raises(ValueError, match="2027-01"):
        _contract(seasonal=nan_seasonal)


def test_validate_rejects_a_frame_missing_a_core_column():
    f = _contract().drop(columns=["node"])
    with pytest.raises(ContractError):
        validate(f, "NetStorage")
