"""Tests for pricing/supply/forecast.py.

`test_revision_error_widens_with_horizon` is fully synthetic and needs no
network: `SYNTHETIC_VINTAGES` is keyed by real, already-cached STEO release
names (so the fallback to `fetch.release_metadata` for each vintage's
`last_historical_month` is a cache hit, not a download) but the *values*
attached to those keys are fabricated numbers engineered to produce a clean,
known widening-with-horizon pattern -- not real STEO data.

The other three plan tests call `forecast()`, which needs the current
release (already cached here) plus every other usable Permian vintage to
build its revision-error band; whichever of those aren't already cached get
downloaded once and cached for next time. They are marked `slow` per the
task's own allowance for network-touching tests.
"""
import pathlib
from datetime import date

import pandas as pd
import pytest

import fetch
import forecast as forecast_module
from contract import SCENARIOS, validate
from fetch import DRY_FACTOR, dry_series
from forecast import forecast, revision_error

# --- synthetic fixtures for test_revision_error_widens_with_horizon --------
#
# Five already-cached releases, chosen so their 6-month-ahead target windows
# (last_historical_month + 1 .. +6) never overlap on the calendar, so a
# single constant "actual" value per target month cannot create any
# cross-vintage conflict:
#   apr24  L=2024-03  targets 2024-04..09
#   jan25  L=2024-12  targets 2025-01..06
#   jul25  L=2025-06  targets 2025-07..12
#   jan26  L=2025-12  targets 2026-01..06
#   nov26  L=2026-10  targets 2026-11..2027-04
#
# Each vintage i (0-indexed in that order) is given a relative error at
# horizon h of (i - 2) * 0.005 * h, i.e. per horizon the five errors are
# {-0.01h, -0.005h, 0, +0.005h, +0.01h} -- a symmetric spread that scales
# linearly with h, so p95-p05 strictly widens as h grows from 1 to 6.
_SYNTHETIC_RELEASES = ["apr24", "jan25", "jul25", "jan26", "nov26"]
_SYNTHETIC_LAST_HISTORICAL = {
    "apr24": pd.Period("2024-03", freq="M"),
    "jan25": pd.Period("2024-12", freq="M"),
    "jul25": pd.Period("2025-06", freq="M"),
    "jan26": pd.Period("2025-12", freq="M"),
    "nov26": pd.Period("2026-10", freq="M"),
}
_SYNTHETIC_ACTUAL_VALUE = 20.0


def _build_synthetic_fixtures():
    vintages = {}
    actual_data = {}
    for i, release in enumerate(_SYNTHETIC_RELEASES):
        coefficient = i - 2  # -2, -1, 0, 1, 2
        last_historical = _SYNTHETIC_LAST_HISTORICAL[release]
        periods = [last_historical + h for h in range(1, 7)]
        values = []
        for h, period in zip(range(1, 7), periods):
            error = coefficient * 0.005 * h
            values.append(_SYNTHETIC_ACTUAL_VALUE * (1 + error))
            actual_data[period] = _SYNTHETIC_ACTUAL_VALUE
        vintages[release] = pd.Series(values, index=pd.PeriodIndex(periods, freq="M"))

    actual = pd.Series(actual_data).sort_index()
    actual.index = pd.PeriodIndex(actual.index, freq="M")
    return vintages, actual


SYNTHETIC_VINTAGES, SYNTHETIC_ACTUAL = _build_synthetic_fixtures()


def test_revision_error_widens_with_horizon():
    e = revision_error(SYNTHETIC_VINTAGES, SYNTHETIC_ACTUAL)
    assert (e.p95 - e.p05).is_monotonic_increasing


@pytest.mark.slow
def test_forecast_conforms_to_the_contract():
    f = forecast(date(2026, 11, 13))
    validate(f, "Supply")
    assert set(f.scenario) == set(SCENARIOS)
    assert set(f.period_type) == {"bom", "month", "day"}


@pytest.mark.slow
def test_high_and_low_production_bracket_base():
    f = forecast(date(2026, 11, 13)).pivot_table(
        index="period", columns="scenario", values="value")
    assert (f.low_production <= f.base).all()
    assert (f.base <= f.high_production).all()


@pytest.mark.slow
def test_daily_periods_repeat_the_month_average():
    f = forecast(date(2026, 11, 13))
    days = f[(f.period_type == "day") & (f.scenario == "base")]
    assert days.value.nunique() <= 2


# --- additional failure-mode tests -----------------------------------------

def test_revision_error_raises_when_nothing_overlaps():
    vintages = {
        "dummy": pd.Series([10.0], index=pd.PeriodIndex(["2000-01"], freq="M")),
    }
    actual = pd.Series([20.0], index=pd.PeriodIndex(["2020-01"], freq="M"))

    with pytest.raises(ValueError, match="(?i)overlap"):
        revision_error(
            vintages, actual,
            last_historical_months={"dummy": pd.Period("1999-12", freq="M")},
        )


def test_revision_error_records_count_when_observations_are_sparse():
    # Only one vintage, contributing a single observation at horizon 1 and
    # none at horizons 2-6 -- every horizon must still appear in the result.
    vintages = {
        "only_one": pd.Series(
            [21.0], index=pd.PeriodIndex(["2020-02"], freq="M")
        ),
    }
    actual = pd.Series([20.0], index=pd.PeriodIndex(["2020-02"], freq="M"))

    e = revision_error(
        vintages, actual,
        last_historical_months={"only_one": pd.Period("2020-01", freq="M")},
    )

    assert list(e.index) == [1, 2, 3, 4, 5, 6]
    assert e.loc[1, "n"] == 1
    assert e.loc[2, "n"] == 0
    assert e.loc[1, "p05"] == pytest.approx(0.05)  # (21-20)/20


def test_an_under_projecting_history_puts_the_band_above_base(monkeypatch):
    """The direction of the band, which nothing else pins.

    revision_error measures q = (projected - actual) / actual, so the actual
    is base / (1 + q), not base * (1 + q). When every past vintage ran LOW
    (q < 0, which is what the real Permian data shows), the actual came in
    HIGHER than the projection, so the band must sit ABOVE base. Multiplying
    instead of dividing points it the wrong way and still satisfies every
    other test here, because high_production/low_production clamp to base.
    """
    error_table = pd.DataFrame(
        {
            "p05": [-0.10] * 6,
            "p25": [-0.08] * 6,
            "p75": [-0.04] * 6,
            "p95": [-0.02] * 6,
            "n": [20] * 6,
        },
        index=pd.Index(forecast_module.HORIZONS, name="horizon"),
    )
    monkeypatch.setattr(forecast_module, "revision_error",
                        lambda *args, **kwargs: error_table)

    f = forecast(date(2026, 11, 13))
    wide = f.pivot_table(index="period", columns="scenario", values="value")

    # q = -0.02 at p95 -> actual = base / 0.98 = 1.0204 * base
    assert (wide.p95 > wide.base).all()
    # q = -0.10 at p05 -> actual = base / 0.90 = 1.1111 * base
    assert (wide.p05 > wide.base).all()
    assert (wide.p95 > wide.p05).all(), "the mirror maps q_p05 onto value p95"


# --- dry vs wet gas ------------------------------------------------------


def test_dry_is_the_published_eia_ratio_of_marketed():
    """EIA Dec-2025: Permian dry 22.2 Bcf/d against marketed 29.1. The
    balance closes on dry gas because that is the physical quantity; STEO
    publishes only marketed, and only at the US level does it publish dry."""
    assert DRY_FACTOR == 0.763
    marketed = fetch.steo_series(fetch.MARKETED_GAS, release="nov26")
    dry = dry_series(release="nov26")
    key = pd.Period("2026-11", freq="M")
    assert dry[key] == pytest.approx(DRY_FACTOR * marketed[key], rel=1e-12)
    assert dry.index.equals(marketed.index)


@pytest.mark.slow
def test_the_contract_carries_both_bases_and_names_which_is_which():
    """Supply is dry. The wet series ships too, labelled, because STEO is
    the wet source and a consumer may want the raw projection."""
    frame = forecast(date(2026, 11, 21))
    assert set(frame.component) == {"Supply", "SupplyMarketed"}
    dry = frame[(frame.component == "Supply") & (frame.scenario == "base")]
    wet = frame[(frame.component == "SupplyMarketed") & (frame.scenario == "base")]
    merged = dry.merge(wet, on="period", suffixes=("_dry", "_wet"))
    assert len(merged) == len(dry)
    assert (merged.value_dry < merged.value_wet).all()
    assert merged.value_dry.div(merged.value_wet).round(10).eq(DRY_FACTOR).all()
    assert all("dry" in m for m in dry.method)


def test_the_coverage_factor_is_absent_from_supply():
    """NAGF_COVERAGE = 0.927 belongs to net exports' reconciliation. Baking
    a vendor's pipeline sample into how much gas the basin produces would
    make Supply move when a pipeline joins a dataset."""
    assert not hasattr(fetch, "NAGF_COVERAGE")
    source = pathlib.Path(fetch.__file__).read_text()
    assert "0.927" not in source
