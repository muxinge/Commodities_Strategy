"""Verify exact-contract netting and the difference between price loss and costs."""

from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import step01_helpers as H


def main() -> None:
    """Check shared-month cancellation with real netting and stress helpers.
    A canceled price exposure still may have trading costs, which are shown separately.
    """
    legs = pd.DataFrame({"contract_id": ["Jan", "Feb", "Feb", "Mar"],
                         "signed_contracts": [1, -1, 1, -1]})
    net_contracts = H.net_exposures(legs)
    H.check_equal(net_contracts["Jan"], 1, "Jan exposure is +1 contract")
    H.check_equal(net_contracts["Feb"], 0, "Feb exposures cancel exactly")
    H.check_equal(net_contracts["Mar"], -1, "Mar exposure is -1 contract")
    H.check_equal(H.stress_loss_per_unit_usd(1, -0.5, -0.5, 0.0), 0.0, "parallel shock has zero price loss")
    H.check_equal(H.stress_loss_per_unit_usd(1, -0.5, -0.5, 0.04), 100.0, "parallel shock does not erase costs")
    H.check_equal(H.stress_loss_per_unit_usd(-1, 0.7, 0.1, 0.04), 1600.0, "short spread stress has correct sign")


if __name__ == "__main__":
    main()
