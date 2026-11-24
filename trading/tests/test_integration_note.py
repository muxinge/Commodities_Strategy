"""The written record of the risk/pricing integration: trading/INTEGRATION.md.

Nothing here binds the live package -- this is a document check, not a
behavioural one. It asserts the note exists and names the three required
sections and the six constants a reader most needs to find.
"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_the_integration_note_lists_every_change():
    text = (REPO_ROOT / "trading" / "INTEGRATION.md").read_text()
    for required in ("DELETED", "CONFLICT", "ASSUMPTION CHANGED"):
        assert required in text
    for constant in ("PER_TRADE_LOSS_BUDGET_USD", "PORTFOLIO_STRESS_BUDGET_USD",
                     "MAX_CONCURRENT_POSITIONS", "MAX_CONTRACTS_PER_DELIVERY_MONTH",
                     "ROUND_TRIP_COST_USD_PER_MMBTU", "COMMISSION_PER_CONTRACT_SIDE_USD"):
        assert constant in text
