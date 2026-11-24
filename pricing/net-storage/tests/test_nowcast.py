"""Tests for nowcasting the unobserved months from EIA weekly regional data."""
from pathlib import Path

import pandas as pd
import pytest

from benchmarks import PERMIAN_TX, aggregate_inventory
from eia import parse_state_series
from nowcast import fit_nowcast, parse_weekly_regional, regional_monthly_change

FIXTURES = Path(__file__).parent / "fixtures"
WEEKLY = FIXTURES / "eia-weekly-regional.xls"
HISTORY = Path(__file__).parent.parent / "runs" / "history" / "facility_history.csv"

pytestmark = pytest.mark.skipif(
    not (WEEKLY.exists() and HISTORY.exists()), reason="cached inputs absent"
)


@pytest.fixture(scope="module")
def pieces():
    history = pd.read_csv(HISTORY)
    new_mexico = parse_state_series((FIXTURES / "eia-new-mexico.html").read_text())
    inventory = aggregate_inventory(history, PERMIAN_TX, extra=new_mexico)
    weekly = parse_weekly_regional(WEEKLY)
    return inventory, weekly


def test_weekly_data_is_fresher_than_the_facility_reports(pieces):
    inventory, weekly = pieces
    assert weekly.index.max() > pd.Timestamp("2026-10-01")
    assert weekly.index.max().to_period("M") > inventory.index.max() + 1


def test_mountain_adds_information_beyond_seasonality(pieces):
    """South Central correlates through shared seasonality and little else;
    Mountain carries real signal, because New Mexico is a large part of both
    it and our footprint."""
    inventory, weekly = pieces
    fit = fit_nowcast(inventory, regional_monthly_change(weekly, "mountain"))
    assert fit.residual_correlation > 0.45
    weak = fit_nowcast(inventory, regional_monthly_change(weekly, "south_central"))
    assert weak.residual_correlation < fit.residual_correlation


def test_the_fit_uses_only_information_available_at_the_origin(pieces):
    """Refitting on a truncated history must not change earlier estimates."""
    inventory, weekly = pieces
    regional = regional_monthly_change(weekly, "mountain")
    cutoff = pd.Period("2025-01", freq="M")
    full = fit_nowcast(inventory[inventory.index <= cutoff], regional)
    truncated = fit_nowcast(
        inventory[inventory.index <= cutoff], regional[regional.index <= cutoff]
    )
    assert full.beta == pytest.approx(truncated.beta)


def test_nowcast_estimates_the_unobserved_months(pieces):
    inventory, weekly = pieces
    regional = regional_monthly_change(weekly, "mountain")
    fit = fit_nowcast(inventory, regional)
    estimates = fit.estimate(
        last_observed=inventory.index.max(), through=pd.Period("2026-10", freq="M")
    )
    assert list(estimates.index) == [
        pd.Period("2026-09", freq="M"), pd.Period("2026-10", freq="M")
    ]
    assert estimates.notna().all()
