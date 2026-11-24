"""Check release vintages, matured labels, missing prices, and independent planning."""

from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import step01_helpers as H


def check_releases_and_labels() -> None:
    """Test random decision dates against release and outcome timestamps.
    Later revisions and unfinished training outcomes must remain unavailable.
    """
    releases = pd.date_range("2024-01-03", periods=20, freq="7D") + pd.Timedelta(hours=15)
    table = pd.DataFrame({"variable": ["production"] * 20, "target_period": ["2024-07"] * 20,
                          "release_date": releases, "release_version": range(20), "value": range(20)})
    labels = pd.DataFrame({"outcome_date": releases.normalize(), "realized_change_usd_per_mmbtu": range(20)})
    rng = np.random.default_rng(42)
    for number, offset in enumerate(rng.integers(0, 140, size=12)):
        decision_time = pd.Timestamp("2024-01-01 12:00:00") + pd.Timedelta(days=int(offset))
        known = H.as_of(table, decision_time)
        eligible = H.eligible_training_rows(labels, decision_time)
        H.check_equal(bool((known["release_date"] <= decision_time).all()), True, f"random date {number + 1}: no future release")
        outcome_times = pd.to_datetime(eligible["outcome_date"]) + pd.Timedelta(hours=23, minutes=59, seconds=59)
        H.check_equal(bool((outcome_times <= decision_time).all()), True, f"random date {number + 1}: no unfinished label")
    before_revision = H.as_of(table, pd.Timestamp("2024-01-09 18:00:00"))
    H.check_equal(before_revision.iloc[0]["value"], 0, "future production revision remains unavailable")
    date_only = table.iloc[[0]].copy()
    date_only["release_date"] = ["2024-01-03"]
    H.check_equal(len(H.as_of(date_only, pd.Timestamp("2024-01-03 12:00:00"))), 0, "date-only release is unavailable at noon")


def check_calendar_and_missing_price() -> None:
    """Ensure forecast dates come from a calendar rather than future data availability.
    A missing market observation is missing, even when a nearby price exists.
    """
    dates = pd.bdate_range("2024-01-02", periods=30)
    calendar = pd.DataFrame({"session_date": dates})
    prices = pd.DataFrame({"contract_id": ["WAH_TEST"] * 2, "price_date": [dates[0], dates[2]],
                           "settle_usd_per_mmbtu": [-1.0, -0.8], "quality_flag": ["ok", "ok"]})
    H.check_equal(H.planned_target_date(calendar, dates[0], 20), dates[20], "planned date uses 20 known sessions")
    H.check_equal(H.exact_price(prices, "WAH_TEST", dates[1]) is None, True, "a missing price is never carried forward")
    H.check_equal(H.trading_days_ahead("WAH_TEST", dates[0], 1, prices), dates[2], "label lookup uses actual observed rows")


def main() -> None:
    """Run timing checks with the production functions, stopping immediately on failure.
    These are mechanics tests, not evidence about a trading model's real-world accuracy.
    """
    check_releases_and_labels()
    check_calendar_and_missing_price()


if __name__ == "__main__":
    main()
