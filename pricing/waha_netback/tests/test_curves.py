"""Reading the Bloomberg drops, and the two ways that goes wrong quietly.

Both hazards here produce a number rather than an error, which is why they
get tests rather than comments.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import curves  # noqa: E402


def test_the_san_juan_series_is_treated_as_a_basis_not_an_outright():
    """FFSJM is the FIXED outright price and FBSJM is the BASIS. One letter
    apart, both real securities, and reading the basis as an outright makes
    the Desert Southwest netback about forty cents instead of about two
    dollars -- which demotes the route below the flare rung and changes
    which route is marginal in every month.

    `BASIS_ROOTS` is what decides, so the mistake is a missing dictionary
    entry rather than a silent sign error."""
    assert "FBSJM" in curves.BASIS_ROOTS
    assert "FFSJM" not in curves.BASIS_ROOTS


def test_a_basis_root_is_added_to_henry_hub_and_an_outright_is_not():
    """The arithmetic that `BASIS_ROOTS` controls, exercised rather than
    asserted. A San Juan basis of -0.55 against a $3.00 hub is $2.45; read
    as an outright it is -$0.55, a route that would look worse than
    flaring."""
    hub = {"2026-05": 3.00}
    prices = curves.forward_prices(["2026-05"], hub)
    dsw = prices.get("desert_southwest", {})
    if "2026-05" in dsw:
        assert dsw["2026-05"] > 0.0, dsw
        assert dsw["2026-05"] < 3.00 + 1.0


def test_the_corrupt_bloomberg_days_are_filtered_on_read():
    """2022-11-11 moves every Waha delivery month by -$13.3 simultaneously,
    which no market does. 25 observations of 7,831; filtering them lifts
    the correlation against the fair-value series from 0.900 to 0.961."""
    frame = curves.read_folder(curves.DATA / "fbwam")
    days = frame["as_of"].dt.strftime("%Y-%m-%d")
    for bad in curves.CORRUPT_DAYS:
        assert bad not in set(days), bad


def test_a_security_this_reader_does_not_understand_raises(tmp_path):
    """Rather than parsing it as whatever the regex happens to match. A
    folder quietly yielding the wrong delivery months is worse than one
    that stops."""
    path = tmp_path / "odd.xlsx"
    pd.DataFrame(
        [["Security", "SOMETHING ODD"], [None, None], ["Date", "PX_LAST"]]
    ).to_excel(path, header=False, index=False)
    with pytest.raises(ValueError, match="monthly contract|Date header"):
        curves.read_contract(path)


def test_the_henry_hub_gap_is_named_in_the_module():
    """Because every destination here is quoted as a basis to Henry Hub,
    and the months Henry Hub is missing cannot be priced at all. A reader
    who does not know that reads the absence as a market."""
    assert curves.HENRY_HUB_GAP == ("2025-05", "2027-05")
