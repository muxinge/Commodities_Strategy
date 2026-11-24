"""Exercise the user-supplied worked example using production helper functions."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import step01_helpers as H


def main() -> None:
    """Check the specified prices, score, stress sizes, and USD net P&L.
    All numbers are hypothetical test inputs, not market data or fitted performance.
    """
    result = H.spread_values(-1.50, -0.75, -1.10, -0.65, 0.12, 0.04)
    H.check_equal(result["spread_usd_per_mmbtu"], -0.75, "current spread is -0.75 USD/MMBtu")
    H.check_equal(result["forecast_spread_usd_per_mmbtu"], -0.45, "forecast spread is -0.45 USD/MMBtu")
    H.check_equal(result["projected_change_usd_per_mmbtu"], 0.30, "projected change is +0.30 USD/MMBtu")
    H.check_equal(result["direction"], 1, "buy earlier and sell later")
    H.check_equal(result["signal_score"], 2.5, "scaled forecast score is 2.5")
    H.check_equal(result["net_benefit_usd_per_mmbtu"], 0.26, "net opportunity is 0.26 USD/MMBtu")
    price_loss_usd = H.stress_loss_per_unit_usd(1, -0.70, -0.10, 0.0)
    full_loss_usd = H.stress_loss_per_unit_usd(1, -0.70, -0.10, 0.04)
    H.check_equal(price_loss_usd, 1500.0, "stress price loss is 1,500 USD per unit")
    H.check_equal(full_loss_usd, 1600.0, "stress loss including costs is 1,600 USD per unit")
    H.check_equal(H.maximum_units(1000.0, full_loss_usd), 0, "1,000 USD budget rejects")
    H.check_equal(H.maximum_units(2000.0, full_loss_usd), 1, "2,000 USD budget permits one unit")
    H.check_equal(H.pair_pnl_usd(1, 1, -1.50, -0.75, -1.30, -0.75, 0.0), 500.0, "gross P&L is 500 USD")
    H.check_equal(H.pair_pnl_usd(1, 1, -1.50, -0.75, -1.30, -0.75, 0.04), 400.0, "net P&L is 400 USD")
    short_result = H.spread_values(-1.50, -0.75, -1.90, -0.75, 0.12, 0.04)
    H.check_equal(short_result["net_benefit_usd_per_mmbtu"], 0.36, "costs also reduce a short opportunity")
    H.check_equal(H.maximum_units(2000.0, 0.0), 0, "zero estimated stress never gives unlimited size")


if __name__ == "__main__":
    main()
