"""
=====================================================================
make_templates.py
PLAN SECTION: 5. Exact input formats
WHAT THIS DOES: Makes empty standardized CSVs for local manual data entry.
READS:  No downloads or network resources.
WRITES: data/templates/*.csv; never overwrites filled data/input files.
KEY FORMULA: One market row = one exact contract on one observation date.
=====================================================================
"""

import pandas as pd

from src import step00_settings as S

# Source is added to every table so mixed practice/real inputs can be rejected.
CSV_HEADERS = {
    "contracts": ["contract_id", "product", "provider_ticker", "delivery_month",
                  "multiplier_mmbtu", "price_units", "last_trade_date", "settlement_benchmark", "source"],
    "market_prices": ["price_date", "contract_id", "settle_usd_per_mmbtu", "bid_usd_per_mmbtu",
                      "ask_usd_per_mmbtu", "quote_time", "volume", "open_interest", "source", "quality_flag"],
    "fundamentals": ["variable", "release_date", "target_period", "value", "units",
                     "release_version", "is_forecast", "source"],
    "pipeline_events": ["event_id", "announced_at", "pipeline", "effective_start", "effective_end",
                        "restriction_value", "source_units", "delivery_month_affected", "scenario", "source"],
    "stress_scenarios": ["scenario_name", "near_month_shock_usd_per_mmbtu", "far_month_shock_usd_per_mmbtu",
                         "exit_cost_multiplier", "basis_for_numbers", "source"],
    "human_decisions": ["recommendation_id", "decision", "approved_units", "reviewer", "decision_time",
                        "reason", "thesis_invalidated_at", "invalidation_reason", "source"],
    "trading_calendar": ["session_date", "source"],
}


def main() -> None:
    """Write headers for each input and create the real-input destination.
    The calendar is explicit so gaps in market prices cannot change forecast horizons.
    """
    template_dir = S.DATA_DIR / "templates"
    template_dir.mkdir(parents=True, exist_ok=True)
    (S.DATA_DIR / "input").mkdir(parents=True, exist_ok=True)
    for table_name, columns in CSV_HEADERS.items():
        pd.DataFrame(columns=columns).to_csv(template_dir / f"{table_name}.csv", index=False)
    print(f"Templates: {len(CSV_HEADERS)} empty CSV files in data/templates/.")


if __name__ == "__main__":
    main()
