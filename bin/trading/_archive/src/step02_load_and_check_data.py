"""
=====================================================================
step02_load_and_check_data.py
PLAN SECTION: 5. Input formats and checks
WHAT THIS DOES: Loads local standardized CSVs and refuses unsafe combinations.
READS:  data/<mode>/*.csv, including an explicit exchange-session calendar.
WRITES: output/data_quality.txt
KEY FORMULA: Publication time <= decision time; observation date is separate.
=====================================================================
"""

from pathlib import Path
import sys

import numpy as np
import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from make_templates import CSV_HEADERS
from src import step00_settings as S
from src import step01_helpers as H

OPTIONAL_TABLES = ("pipeline_events", "human_decisions")
EXPECTED_UNITS = {"permian_marketed_prod": "Bcf/day", "sc_storage_total_bcf": "Bcf",
                  "tx_gas_to_power_mmcf": "MMcf", "hdd_observed": "degree_days",
                  "cdd_observed": "degree_days", "temp_outlook_prob_above": "probability"}


# ---- Step 1: Read only standardized, local inputs ----
def read_table(name: str, mode: str) -> pd.DataFrame:
    """Read one declared local table and check its column names.
    Missing optional tables become empty; missing market data never get manufactured.
    """
    path = S.input_dir(mode) / f"{name}.csv"
    if not path.exists():
        if name in OPTIONAL_TABLES:
            return pd.DataFrame(columns=CSV_HEADERS[name])
        raise FileNotFoundError(f"Missing {path}. Fill the template; do not substitute model prices.")
    table = H.read_csv(path)
    optional_columns = {"thesis_invalidated_at", "invalidation_reason"}
    missing = set(CSV_HEADERS[name]) - set(table.columns) - optional_columns
    if missing:
        raise ValueError(f"{name}: missing columns {sorted(missing)}")
    if name == "human_decisions":
        for column in optional_columns:
            if column not in table:
                table[column] = ""
    return table


def check_provenance(table: pd.DataFrame, name: str, mode: str) -> None:
    """Require a source on every input row and keep synthetic/real modes separate.
    This check occurs before derived outputs can overwrite source labels.
    """
    if table.empty:
        return
    sources = table["source"].fillna("").astype(str).str.strip()
    if sources.eq("").any():
        raise ValueError(f"{name}: every row needs a source.")
    synthetic_rows = sources.str.upper().eq("SYNTHETIC")
    if mode == "synthetic" and not synthetic_rows.all():
        raise ValueError(f"{name}: mixed real/synthetic input is forbidden.")
    if mode == "real" and sources.str.upper().str.contains("SYNTHETIC", regex=False).any():
        raise ValueError(f"{name}: synthetic rows are forbidden in real mode.")


def require_unique(table: pd.DataFrame, columns: list[str], name: str) -> None:
    """Reject duplicate business keys before any merge or regression.
    Duplicate market rows would falsely increase both training data and exposure.
    """
    if table.duplicated(columns).any():
        raise ValueError(f"{name}: duplicate rows for {columns}.")


def parse_dates(table: pd.DataFrame, columns: list[str], name: str) -> None:
    """Parse required date-only columns in place and reject missing dates.
    Publication timestamps are handled separately so they do not lose their time.
    """
    for column in columns:
        table[column] = pd.to_datetime(table[column], errors="raise").dt.normalize()
        if table[column].isna().any():
            raise ValueError(f"{name}: {column} cannot be blank.")


# ---- Step 2: Confirm instruments and genuine observations ----
def check_contracts(contracts: pd.DataFrame) -> None:
    """Check instrument metadata, with MMBtu multipliers and USD/MMBtu prices.
    HH metadata may be stored, but only WAH is traded by version 1.
    """
    if contracts.empty:
        raise ValueError("contracts.csv must contain actual contract definitions.")
    require_unique(contracts, ["contract_id"], "contracts")
    require_unique(contracts, ["product", "delivery_month"], "contracts")
    if not contracts["product"].isin(["WAH", "FQW", "HH"]).all():
        raise ValueError("Supported metadata products are WAH, FQW, and HH; v1 trades WAH only.")
    contracts["delivery_month"] = pd.to_datetime(contracts["delivery_month"], format="%Y-%m").dt.strftime("%Y-%m")
    parse_dates(contracts, ["last_trade_date"], "contracts")
    contracts["multiplier_mmbtu"] = pd.to_numeric(contracts["multiplier_mmbtu"], errors="raise")
    if not np.isfinite(contracts["multiplier_mmbtu"]).all() or (contracts["multiplier_mmbtu"] <= 0).any():
        raise ValueError("Contract multipliers must be finite positive MMBtu values.")
    if not contracts["price_units"].eq("USD/MMBtu").all():
        raise ValueError("Convert and label contract prices as USD/MMBtu before loading.")
    waha = contracts["product"].isin(["WAH", "FQW"])
    if not contracts.loc[waha, "multiplier_mmbtu"].eq(S.CONTRACT_MULTIPLIER_MMBTU).all():
        raise ValueError("WAH/FQW multipliers differ from the specified 2,500 MMBtu; verify the product.")
    for column in ["contract_id", "provider_ticker", "settlement_benchmark"]:
        if contracts[column].fillna("").astype(str).str.strip().eq("").any():
            raise ValueError(f"contracts: {column} cannot be blank.")


def check_price_numbers(prices: pd.DataFrame) -> None:
    """Validate numeric prices/activity while permitting negative gas prices.
    Missing settlements are flagged and skipped downstream, never filled or set to zero.
    """
    columns = ["settle_usd_per_mmbtu", "bid_usd_per_mmbtu", "ask_usd_per_mmbtu", "volume", "open_interest"]
    for column in columns:
        prices[column] = pd.to_numeric(prices[column], errors="raise")
        if np.isinf(prices[column].dropna()).any():
            raise ValueError(f"market_prices: {column} cannot contain infinity.")
    for column in ["volume", "open_interest"]:
        valid = prices[column].dropna()
        if (valid < 0).any() or not np.equal(valid, np.floor(valid)).all():
            raise ValueError(f"market_prices: {column} must be a nonnegative whole contract count.")
    prices.loc[prices["settle_usd_per_mmbtu"].isna(), "quality_flag"] = "missing_settlement"
    crossed = prices["bid_usd_per_mmbtu"] > prices["ask_usd_per_mmbtu"]
    if crossed.any():
        raise ValueError("market_prices: crossed bid/ask quotes must be corrected or removed.")


def check_prices(prices: pd.DataFrame, contracts: pd.DataFrame, calendar: pd.DataFrame) -> None:
    """Check exact-contract price keys, observation dates, and expiry coverage.
    An input quote timestamp never changes when a settlement becomes available.
    """
    if prices.empty:
        raise ValueError("market_prices.csv is empty; no forecast can replace it.")
    parse_dates(prices, ["price_date"], "market_prices")
    require_unique(prices, ["price_date", "contract_id"], "market_prices")
    if not prices["contract_id"].isin(contracts["contract_id"]).all():
        raise ValueError("market_prices contains an unknown contract_id.")
    if not prices["price_date"].isin(calendar["session_date"]).all():
        raise ValueError("Every price date must be a session in trading_calendar.csv.")
    expiry_map = contracts.set_index("contract_id")["last_trade_date"]
    if (prices["price_date"] > prices["contract_id"].map(expiry_map)).any():
        raise ValueError("A price observation occurs after that contract's last trading date.")
    check_price_numbers(prices)
    prices["quote_time"] = H.parse_publication_times(prices["quote_time"])
    prices["available_at"] = prices["price_date"] + pd.Timedelta(hours=23, minutes=59, seconds=59)
    if (prices["quote_time"].notna() & (prices["quote_time"] > prices["available_at"])).any():
        raise ValueError("A quote cannot come from after its price date's end-of-day decision.")
    if prices["quality_flag"].fillna("").astype(str).str.strip().eq("").any():
        raise ValueError("Every price row must have 'ok' or an explanatory quality_flag.")


# ---- Step 3: Preserve publication timing, units, and manual instructions ----
def check_fundamentals(fundamentals: pd.DataFrame) -> None:
    """Validate long-form releases, retaining every vintage and its units.
    A target period describes the observation; release_date determines when it is usable.
    """
    fundamentals["release_date"] = H.parse_publication_times(fundamentals["release_date"])
    if fundamentals["release_date"].isna().any():
        raise ValueError("Every fundamental needs a publication timestamp or date.")
    fundamentals["target_period"] = fundamentals["target_period"].astype(str)
    pd.to_datetime(fundamentals["target_period"], format="mixed", errors="raise")
    require_unique(fundamentals, ["variable", "target_period", "release_date", "release_version"], "fundamentals")
    fundamentals["value"] = pd.to_numeric(fundamentals["value"], errors="raise")
    if not np.isfinite(fundamentals["value"]).all():
        raise ValueError("Fundamental values must be finite; omit an unavailable observation instead.")
    if not fundamentals["variable"].isin(EXPECTED_UNITS).all():
        raise ValueError("Unknown fundamental variable; add its unit definition deliberately before using it.")
    expected = fundamentals["variable"].map(EXPECTED_UNITS)
    if not fundamentals["units"].eq(expected).all():
        raise ValueError("A fundamental has incorrect units; consult the template mapping in README.")
    probabilities = fundamentals.loc[fundamentals["units"] == "probability", "value"]
    if not probabilities.between(0, 1).all():
        raise ValueError("Forecast probabilities must be between 0 and 1, not percentages or temperatures.")
    boolean_values = fundamentals["is_forecast"].astype(str).str.lower()
    if not boolean_values.isin(["true", "false", "1", "0"]).all():
        raise ValueError("is_forecast must be True/False or 1/0.")
    fundamentals["is_forecast"] = boolean_values.isin(["true", "1"])


def check_events(events: pd.DataFrame) -> None:
    """Validate manual event dates without converting physical units into a balance.
    Multiple affected months are separate rows, with a common event ID when appropriate.
    """
    if events.empty:
        return
    events["announced_at"] = H.parse_publication_times(events["announced_at"])
    if events["announced_at"].isna().any():
        raise ValueError("Pipeline events need announcement dates.")
    parse_dates(events, ["effective_start", "effective_end"], "pipeline_events")
    if (events["effective_end"] < events["effective_start"]).any():
        raise ValueError("A pipeline event ends before it starts.")
    pd.to_datetime(events["delivery_month_affected"], format="%Y-%m", errors="raise")
    if not events["scenario"].isin(["on_time", "delayed", "partial_ramp"]).all():
        raise ValueError("Pipeline scenario must be on_time, delayed, or partial_ramp.")
    events["restriction_value"] = pd.to_numeric(events["restriction_value"], errors="raise")
    require_unique(events, ["event_id", "announced_at", "delivery_month_affected", "scenario"], "pipeline_events")


def check_stresses(stresses: pd.DataFrame) -> None:
    """Require nonempty documented stress assumptions in USD/MMBtu.
    These inputs are scenarios, not a statistically guaranteed maximum possible loss.
    """
    if stresses.empty:
        raise ValueError("At least one stress scenario is required.")
    require_unique(stresses, ["scenario_name"], "stress_scenarios")
    for column in ["near_month_shock_usd_per_mmbtu", "far_month_shock_usd_per_mmbtu", "exit_cost_multiplier"]:
        stresses[column] = pd.to_numeric(stresses[column], errors="raise")
        if not np.isfinite(stresses[column]).all():
            raise ValueError(f"stress_scenarios: {column} must be finite.")
    if (stresses["exit_cost_multiplier"] <= 0).any():
        raise ValueError("Stress exit-cost multipliers must be positive.")
    if stresses["basis_for_numbers"].fillna("").astype(str).str.strip().eq("").any():
        raise ValueError("Each stress needs its historical source or explicit assumption note.")


def check_decisions(decisions: pd.DataFrame) -> None:
    """Validate instructions without granting permission or approving any trade.
    Oversize requests remain inputs so the risk/ledger stage can explicitly refuse them.
    """
    if decisions.empty:
        return
    require_unique(decisions, ["recommendation_id"], "human_decisions")
    if not decisions["decision"].isin(["approve", "reduce", "reject"]).all():
        raise ValueError("Human decisions must be approve, reduce, or reject.")
    decisions["approved_units"] = pd.to_numeric(decisions["approved_units"], errors="raise")
    units = decisions["approved_units"]
    if not np.isfinite(units).all() or (units < 0).any() or not np.equal(units, np.floor(units)).all():
        raise ValueError("approved_units must be nonnegative whole spread units.")
    decisions["approved_units"] = units.astype(int)
    decisions["decision_time"] = H.parse_publication_times(decisions["decision_time"])
    decisions["thesis_invalidated_at"] = H.parse_publication_times(decisions["thesis_invalidated_at"])
    if decisions["decision_time"].isna().any():
        raise ValueError("Every human decision needs its actual review time.")
    for column in ["reviewer", "reason"]:
        if decisions[column].fillna("").astype(str).str.strip().eq("").any():
            raise ValueError(f"Every human decision needs {column}.")


# ---- Step 4: Return shared DataFrames and a readable report ----
def build_quality_report(state: dict) -> str:
    """Describe counts and important limitations without calling fake data market data.
    Missing rows remain missing; the report never repairs them invisibly.
    """
    prices = state["market_prices"]
    report = [f"DATA MODE: {state['mode']}", "Required headers, provenance, keys, dates, and units: PASS"]
    for name in CSV_HEADERS:
        report.append(f"{name}: {len(state[name]):,} rows")
    report.append(f"Flagged price observations skipped by models: {(prices['quality_flag'] != 'ok').sum()}")
    report.append("No missing market price is filled or replaced with a forecast.")
    report.append("Date-only releases are usable after 23:59:59 UTC on their release date.")
    report.append("Calendar accuracy and vendor entitlements must be verified externally for real mode.")
    report.append("WAH basis calendars only. FQW/HH metadata do not enable trading those products.")
    return "\n".join(report) + "\n"


def main(state: dict | None = None) -> dict:
    """Load and validate inputs, then hand the same DataFrames to every model.
    No raw-file parser, broker, internet request, or automatic real-data fallback exists.
    """
    mode = S.DATA_MODE if state is None else state.get("mode", S.DATA_MODE)
    if S.TRADED_PRODUCT != "WAH":
        raise ValueError("This v1 build implements WAH basis calendars. Review the model and specification before changing products.")
    state = {"mode": mode}
    # TODO: raw-file parser. Keep future vendor parsers separate from standardized inputs.
    for name in CSV_HEADERS:
        state[name] = read_table(name, mode)
        check_provenance(state[name], name, mode)
    parse_dates(state["trading_calendar"], ["session_date"], "trading_calendar")
    require_unique(state["trading_calendar"], ["session_date"], "trading_calendar")
    state["trading_calendar"] = state["trading_calendar"].sort_values("session_date").reset_index(drop=True)
    check_contracts(state["contracts"])
    check_prices(state["market_prices"], state["contracts"], state["trading_calendar"])
    check_fundamentals(state["fundamentals"])
    check_events(state["pipeline_events"])
    check_stresses(state["stress_scenarios"])
    check_decisions(state["human_decisions"])
    H.ensure_output_mode(mode)
    report = build_quality_report(state)
    H.save_text(report, S.OUTPUT_DIR / "data_quality.txt", mode)
    print(S.SYNTHETIC_BANNER if mode == "synthetic" else "REAL INPUT DATA")
    print(report)
    return state


if __name__ == "__main__":
    main()
