"""Integration checks for actual audit tables, consent, quote timing, and cash costs."""

from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import step00_settings as S
from src import step01_helpers as H
from src import step02_load_and_check_data as D
from src import step07_paper_ledger as L


def check_quote_timing_and_costs() -> None:
    """Check actual ledger functions against a cash reconciliation and bad timestamps.
    Today's closing information may not justify a fill at an earlier quote.
    """
    session = pd.Timestamp("2025-01-06")
    row = {"price_date": session, "available_at": H.end_of_day(session),
           "bid_usd_per_mmbtu": -1.51, "ask_usd_per_mmbtu": -1.49,
           "settle_usd_per_mmbtu": -1.50, "quote_time": H.end_of_day(session)}
    H.check_equal(L.usable_quote(row, session), True, "synchronized closing quote is eligible")
    row["quote_time"] = session + pd.Timedelta(hours=12)
    H.check_equal(L.usable_quote(row, session), False, "intraday quote cannot be filled using later closing information")
    row["quote_time"] = H.end_of_day(session - pd.Timedelta(days=1))
    H.check_equal(L.usable_quote(row, session), False, "yesterday's quote is never a current fill")
    position = {"units": 1, "direction": 1, "multiplier_mmbtu": 2500,
                "cost_multiplier": 1.0, "round_trip_cost_usd_per_mmbtu": 0.04,
                "price_mode": "settlement", "entry_near_price_usd_per_mmbtu": -1.50,
                "entry_far_price_usd_per_mmbtu": -0.75}
    H.check_equal(L.position_pnl_usd(position, -1.30, -0.75), 400.0, "ledger settlement cost charged once")
    position.update(price_mode="bid_ask", entry_near_price_usd_per_mmbtu=-1.49,
                    entry_far_price_usd_per_mmbtu=-0.76)
    expected_usd = 400.0 - 4 * S.COMMISSION_PER_CONTRACT_SIDE_USD
    H.check_equal(L.position_pnl_usd(position, -1.31, -0.74), expected_usd, "ledger bid/ask crossing is not charged twice")


def check_consent_and_modes() -> None:
    """Verify above-limit approval and practice-data guards through production functions.
    A valid-looking review cannot enlarge the risk-approved quantity.
    """
    registered = {"signal": {"decision_time": pd.Timestamp("2025-01-06 23:59:59")},
                  "risk": {"max_units": 1}}
    decision = {"decision_time": pd.Timestamp("2025-01-06 23:59:59"), "approved_units": 2,
                "reviewer": "FICTIONAL TEST REVIEWER", "reason": "Fictional test thesis."}
    H.check_equal("risk maximum" in L.approval_problem(decision, registered), True, "above-limit human approval is refused")
    decision["approved_units"] = 1
    decision["reason"] = "TO BE WRITTEN BY ANALYST"
    H.check_equal("thesis" in L.approval_problem(decision, registered), True, "placeholder thesis cannot open a position")
    rejected = False
    try:
        D.check_provenance(pd.DataFrame({"source": ["SYNTHETIC"]}), "test", "real")
    except ValueError:
        rejected = True
    H.check_equal(rejected, True, "real mode rejects synthetic input")
    mixed_rejected = False
    try:
        D.check_provenance(pd.DataFrame({"source": ["SYNTHETIC", "REAL_VENDOR"]}), "test", "synthetic")
    except ValueError:
        mixed_rejected = True
    H.check_equal(mixed_rejected, True, "practice mode rejects mixed sources")


def check_saved_audits(state: dict) -> None:
    """Check the pipeline's actual feature, training, RMSE, and fill timestamps.
    These tests inspect model outputs rather than repeating the formulas under test.
    """
    audit = state.get("feature_audit", pd.DataFrame())
    if not audit.empty:
        available = pd.to_datetime(audit["release_date"]) <= pd.to_datetime(audit["decision_time"])
        H.check_equal(bool(available.all()), True, "every used fundamental was released by its actual decision")
    forecasts = state.get("forecasts", pd.DataFrame())
    if not forecasts.empty:
        outcomes = pd.to_datetime(forecasts["training_max_outcome_date"])
        valid = outcomes.isna() | (outcomes <= pd.to_datetime(forecasts["forecast_date"]))
        H.check_equal(bool(valid.all()), True, "every actual fit uses completed outcomes")
        counts = forecasts.groupby(["forecast_date", "contract_id"])["selected_model"].sum()
        H.check_equal(bool(counts.eq(1).all()), True, "exactly one selected forecast per contract and decision")
    signals = state.get("signals", pd.DataFrame())
    if not signals.empty:
        outcomes = pd.to_datetime(signals["rmse_max_outcome_date"])
        valid = outcomes.isna() | (outcomes <= pd.to_datetime(signals["forecast_date"]))
        H.check_equal(bool(valid.all()), True, "spread error calibration uses only matured past forecasts")
    check_actual_entries(state)


def check_actual_entries(state: dict) -> None:
    """Check genuine pipeline entries against supplied reviews and original targets.
    Quantity and P&L tests remain meaningful for both quote and settlement simulations.
    """
    positions = state.get("positions", pd.DataFrame())
    if positions.empty:
        H.check_equal(len(positions), 0, "no human-ledger entries were invented")
        return
    reviews = state["human_decisions"].set_index("recommendation_id")
    review_times = positions["recommendation_id"].map(reviews["decision_time"])
    H.check_equal(bool((pd.to_datetime(positions["entry_time"]) > pd.to_datetime(review_times)).all()), True,
                  "all human entries follow their supplied review timestamps")
    original_targets = state["signals"].set_index("recommendation_id")["target_date"]
    expected_targets = positions["recommendation_id"].map(original_targets)
    H.check_equal(bool((pd.to_datetime(positions["target_date"]) == pd.to_datetime(expected_targets)).all()), True,
                  "delayed entry does not shift the old forecast target")
    closed = positions.loc[positions["status"] == "closed"]
    reconciliation = closed["gross_pnl_usd"] - closed["costs_usd"]
    H.check_equal(bool(np.allclose(reconciliation, closed["pnl_usd"])), True, "closed-trade cash reconciliation balances")


def load_saved_tables() -> dict:
    """Read previously generated audit outputs for a standalone safety check.
    Run run_all.py first; this check does not generate or change market observations.
    """
    paths = {"feature_audit": "forecasts/feature_audit.csv", "forecasts": "forecasts/forecasts.csv",
             "signals": "signals/signals.csv", "positions": "ledger/positions.csv"}
    state = {name: H.read_csv(S.OUTPUT_DIR / path) for name, path in paths.items()}
    state["human_decisions"] = H.read_csv(S.input_dir() / "human_decisions.csv")
    return state


def main(state: dict | None = None) -> None:
    """Run integration safety checks; every success prints PASS, any failure stops.
    Saved outputs are required only when a pipeline state is not supplied.
    """
    check_quote_timing_and_costs()
    check_consent_and_modes()
    if state is None:
        state = load_saved_tables()
    check_saved_audits(state)


if __name__ == "__main__":
    main()
