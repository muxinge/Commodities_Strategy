"""The desk's assumptions: book size, loss budgets, removed limits, costs.

These tests bind the LIVE package, trading/waha_spread_system/src. Stale parallel
copies of the same modules exist at trading/src and trading/src_manual_backup; the
path insert below plus test_the_tests_read_the_live_package keep this file pointed
at the live one instead of silently passing against a backup.
"""

import inspect
import sys
from pathlib import Path

import pandas as pd
import pytest

PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "waha_spread_system"
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from src import step00_settings as S  # noqa: E402
from src import step05_risk_model as step05  # noqa: E402


def test_the_tests_read_the_live_package():
    """A pass against trading/src or src_manual_backup would prove nothing."""
    assert Path(S.__file__).resolve() == PACKAGE_ROOT / "src" / "step00_settings.py"
    assert Path(step05.__file__).resolve() == PACKAGE_ROOT / "src" / "step05_risk_model.py"


def test_the_book_is_sized_for_ten_million():
    assert S.CAPITAL_USD == 10_000_000.0
    assert S.TARGET_LEG_MMBTU == 100_000
    assert S.TARGET_LEG_MMBTU / S.CONTRACT_MULTIPLIER_MMBTU == 40


def test_the_loss_budgets_are_a_stated_fraction_of_capital():
    """1% per trade and 3% portfolio. Derived from CAPITAL_USD, not typed,
    so changing the capital moves them together."""
    assert S.PER_TRADE_LOSS_BUDGET_USD == pytest.approx(0.01 * S.CAPITAL_USD)
    assert S.PORTFOLIO_STRESS_BUDGET_USD == pytest.approx(0.03 * S.CAPITAL_USD)


def test_the_two_removed_limits_are_gone_everywhere():
    """Not merely unused -- absent. A limit left defined is a limit
    somebody re-enables by accident."""
    assert not hasattr(S, "MAX_CONCURRENT_POSITIONS")
    assert not hasattr(S, "MAX_CONTRACTS_PER_DELIVERY_MONTH")
    risk = inspect.getsource(step05)
    assert "MAX_CONCURRENT_POSITIONS" not in risk
    assert "MAX_CONTRACTS_PER_DELIVERY_MONTH" not in risk


def test_the_removed_limits_leave_no_rows_in_limit_checks():
    """limit_checks is the audit table a human reads; a deleted limit must not
    still appear there as a passed check."""
    source = inspect.getsource(step05.limit_checks)
    assert "delivery_month_concentration" not in source
    assert "concurrent_positions" not in source
    assert "per_trade_stress_loss" in source


def test_limit_checks_now_emits_only_dollar_limits():
    """Behavioural companion to the source check above: the audit table a human
    signs off on must contain the three USD limits and nothing counting contracts."""
    metrics = {"portfolio_stress_loss_usd": 1000.0, "margin_usd": 1500.0,
               "max_month_contracts": 999.0, "open_positions_count": 99}
    rows = step05.limit_checks({"recommendation_id": "R1"}, metrics, 2, 100.0,
                               pd.Timestamp("2024-06-03"))
    assert [row["limit_name"] for row in rows] == ["per_trade_stress_loss",
                                                   "portfolio_stress_loss", "assumed_margin"]
    assert {row["units"] for row in rows} == {"USD"}
    assert all(row["passed"] for row in rows)


def test_the_round_trip_cost_is_conservative_and_itemised():
    """No intraday Waha quote exists to calibrate against, so the cost is
    an assumption and must be built from named parts rather than one
    number. Four fills on a two-leg round trip."""
    assert S.ROUND_TRIP_COST_USD_PER_MMBTU >= 0.08
    for part in ("BID_ASK", "SLIPPAGE", "EXCHANGE", "BROKERAGE"):
        assert any(part in name for name in dir(S))


def test_the_round_trip_cost_is_the_sum_of_its_parts_times_four_fills():
    """Derived, never retyped: editing one component must move the total."""
    per_fill = (S.BID_ASK_COST_USD_PER_MMBTU + S.SLIPPAGE_COST_USD_PER_MMBTU
                + S.EXCHANGE_FEE_USD_PER_MMBTU + S.BROKERAGE_FEE_USD_PER_MMBTU)
    assert S.ROUND_TRIP_COST_USD_PER_MMBTU == pytest.approx(S.FILLS_PER_ROUND_TRIP * per_fill)
    assert S.FILLS_PER_ROUND_TRIP == 4


def test_commission_is_no_longer_zero():
    """Zero was flagged UNVERIFIED in the original and is not conservative."""
    assert S.COMMISSION_PER_CONTRACT_SIDE_USD > 0.0


def test_the_margin_assumptions_scale_to_the_new_book():
    """A 1,500 USD per-spread assumption against a 6,000 USD budget was a
    four-spread toy book. The budget is now a stated share of capital."""
    assert S.MARGIN_BUDGET_USD == pytest.approx(S.MARGIN_BUDGET_FRACTION_OF_CAPITAL * S.CAPITAL_USD)
    target_spread_units = S.TARGET_LEG_MMBTU / S.CONTRACT_MULTIPLIER_MMBTU
    assert S.MARGIN_BUDGET_USD > target_spread_units * S.MARGIN_PER_SPREAD_USD
