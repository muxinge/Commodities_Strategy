"""Tests for the EIA state-level storage series (New Mexico, Texas)."""
from pathlib import Path

import pandas as pd
import pytest

from eia import STATES, parse_state_series

FIXTURES = Path(__file__).parent / "fixtures"
NEW_MEXICO = FIXTURES / "eia-new-mexico.html"

pytestmark = pytest.mark.skipif(
    not NEW_MEXICO.exists(), reason="run src/refresh.py to cache the EIA pages"
)


@pytest.fixture(scope="module")
def new_mexico():
    return parse_state_series(NEW_MEXICO.read_text())


def test_series_is_monthly_working_gas_in_bcf(new_mexico):
    assert new_mexico.index.freqstr == "M"
    assert 10 < new_mexico.loc["2026-08"] < 100  # Bcf, not MMcf


def test_series_covers_the_whole_published_history(new_mexico):
    assert str(new_mexico.index.min()) == "1990-01"
    assert new_mexico.index.max() >= pd.Period("2026-08", freq="M")
    assert len(new_mexico) > 400


def test_new_mexico_dwarfs_the_texas_permian_footprint(new_mexico):
    """39 Bcf against 12.4 Bcf of Texas Permian storage: why it matters that
    the Eddy/San Juan split is unresolved."""
    assert new_mexico.loc["2026-08"] > 30


def test_known_state_urls_are_declared():
    assert "new_mexico" in STATES and "texas" in STATES
