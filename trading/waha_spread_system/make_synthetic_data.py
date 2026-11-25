"""
=====================================================================
make_synthetic_data.py
PLAN SECTION: 8. Synthetic practice data
WHAT THIS DOES: Makes repeatable fictional inputs to test the plumbing.
READS:  Settings only; NO real market data and NO internet.
WRITES: data/synthetic/*.csv, every row marked source = SYNTHETIC.
KEY FORMULA: Fictional prices are simulations, not forecasts of real Waha.
=====================================================================
"""

import numpy as np
import pandas as pd

from make_templates import CSV_HEADERS
from src import step00_settings as S
from src import step01_helpers as H


# ---- Step 1: Create contract metadata and a visibly fictional calendar ----
def make_contracts() -> pd.DataFrame:
    """Build eight fictional WAH identifiers with correctly labeled contract units.
    Tickers are deliberately non-vendor identifiers so they cannot be mistaken for exports.
    """
    rows = []
    for delivery_month in S.SYNTHETIC_DELIVERY_MONTHS:
        first_day = pd.Timestamp(delivery_month + "-01")
        rows.append({
            "contract_id": "WAH_" + delivery_month.replace("-", ""),
            "product": "WAH", "provider_ticker": "FICTIONAL_" + delivery_month,
            "delivery_month": delivery_month, "multiplier_mmbtu": S.CONTRACT_MULTIPLIER_MMBTU,
            "price_units": "USD/MMBtu", "last_trade_date": (first_day - pd.offsets.BDay(1)).date(),
            "settlement_benchmark": "WAH: IFERC Waha monthly index minus matching NYMEX Henry Hub final settlement",
            "source": "SYNTHETIC",
        })
    return pd.DataFrame(rows)


def make_calendar() -> pd.DataFrame:
    """Generate a weekday-only practice calendar, not a verified ICE holiday schedule.
    It extends past the observation sample so forecasts do not need future price rows.
    """
    final_day = pd.Timestamp(max(S.SYNTHETIC_DELIVERY_MONTHS) + "-01") + pd.DateOffset(months=3)
    sessions = pd.bdate_range(S.SYNTHETIC_START_DATE, final_day)
    return pd.DataFrame({"session_date": sessions, "source": "SYNTHETIC"})


# ---- Step 2: Preserve separate monthly release vintages ----
def make_production_releases(rng: np.random.Generator) -> list[dict]:
    """Make monthly, revised, fictional production outlooks in Bcf/day.
    The artificial relationship intentionally exercises the model; it proves no real edge.
    """
    rows = []
    releases = pd.date_range("2022-11-01", S.SYNTHETIC_END_DATE, freq="MS")
    for release_number, month_start in enumerate(releases):
        release_time = month_start + pd.Timedelta(days=7, hours=15)
        for target_period in S.SYNTHETIC_DELIVERY_MONTHS:
            target_month = pd.Timestamp(target_period + "-01")
            months_ahead = (target_month.year - month_start.year) * 12 + target_month.month - month_start.month
            if months_ahead < -1 or months_ahead > 24:
                continue
            phase = 2 * np.pi * release_number / 12 + target_month.month * 0.75
            value_bcfd = 26 + 1.5 * np.sin(phase) + 0.005 * months_ahead + rng.normal(0, 0.025)
            rows.append({"variable": "permian_marketed_prod", "release_date": release_time,
                         "target_period": target_period, "value": value_bcfd, "units": "Bcf/day",
                         "release_version": month_start.strftime("%Y%m"), "is_forecast": True,
                         "source": "SYNTHETIC"})
    return rows


def make_storage_releases(rng: np.random.Generator) -> list[dict]:
    """Make weekly storage in Bcf with a six-day publication lag.
    Extra older fundamentals allow a genuinely prior five-year seasonal comparison.
    """
    rows = []
    for stock_date in pd.date_range("2017-01-06", S.SYNTHETIC_END_DATE, freq="W-FRI"):
        seasonal_bcf = 900 + 240 * np.cos(2 * np.pi * (stock_date.dayofyear - 290) / 365.25)
        value_bcf = seasonal_bcf + 45 * np.sin(stock_date.year) + rng.normal(0, 12)
        rows.append({"variable": "sc_storage_total_bcf",
                     "release_date": stock_date + pd.Timedelta(days=6, hours=15, minutes=30),
                     "target_period": stock_date.strftime("%Y-%m-%d"), "value": value_bcf,
                     "units": "Bcf", "release_version": stock_date.strftime("%Y%m%d"),
                     "is_forecast": False, "source": "SYNTHETIC"})
    return rows


def make_weather_rows(rng: np.random.Generator) -> list[dict]:
    """Make lagged observed degree days and monthly probability outlooks.
    Probabilities stay probabilities; nothing converts them to precise temperatures.
    """
    rows = []
    for observed_date in pd.date_range(S.SYNTHETIC_START_DATE, S.SYNTHETIC_END_DATE):
        seasonal = np.cos(2 * np.pi * (observed_date.dayofyear - 15) / 365.25)
        values = {"hdd_observed": max(0, 25 * seasonal + rng.normal(0, 2)),
                  "cdd_observed": max(0, -20 * seasonal + rng.normal(0, 2))}
        for variable, value in values.items():
            rows.append({"variable": variable, "release_date": observed_date + pd.Timedelta(days=1, hours=12),
                         "target_period": observed_date.strftime("%Y-%m-%d"), "value": value,
                         "units": "degree_days", "release_version": "initial", "is_forecast": False,
                         "source": "SYNTHETIC"})
    for month in pd.date_range(S.SYNTHETIC_START_DATE, S.SYNTHETIC_END_DATE, freq="MS"):
        rows.append({"variable": "temp_outlook_prob_above", "release_date": month + pd.Timedelta(days=14, hours=15),
                     "target_period": (month + pd.DateOffset(months=2)).strftime("%Y-%m"),
                     "value": 0.33 + 0.12 * np.sin(month.month), "units": "probability",
                     "release_version": month.strftime("%Y%m"), "is_forecast": True, "source": "SYNTHETIC"})
    return rows


def make_fundamentals(rng: np.random.Generator) -> pd.DataFrame:
    """Combine release rows without collapsing vintages or release lags.
    Optional Texas demand is deliberately omitted; the loader permits optional variables.
    """
    rows = make_production_releases(rng)
    rows.extend(make_storage_releases(rng))
    rows.extend(make_weather_rows(rng))
    return pd.DataFrame(rows).sort_values(["release_date", "variable", "target_period"])


# ---- Step 3: Simulate local prices with no claim of market calibration ----
def known_production_path(fundamentals: pd.DataFrame, delivery_month: str,
                          dates: pd.DatetimeIndex) -> np.ndarray:
    """Map each fictional price day to an already-released production number.
    The generator's initial 26 Bcf/day fallback is fictional, not a market-data imputation.
    """
    selected = fundamentals.loc[(fundamentals["variable"] == "permian_marketed_prod") &
                                (fundamentals["target_period"] == delivery_month), ["release_date", "value"]]
    left = pd.DataFrame({"decision_time": dates + pd.Timedelta(hours=23, minutes=59, seconds=59)})
    # Before: dated observations and separate releases. After: last-known release on each day.
    merged = pd.merge_asof(left.sort_values("decision_time"), selected.sort_values("release_date"),
                           left_on="decision_time", right_on="release_date", direction="backward")
    return merged["value"].fillna(26.0).to_numpy()


def price_rows_for_contract(contract: pd.Series, fundamentals: pd.DataFrame,
                             all_dates: pd.DatetimeIndex, common_shocks: np.ndarray,
                             rng: np.random.Generator) -> list[dict]:
    """Simulate USD/MMBtu basis levels and fictional activity for one exact contract.
    Negative levels are allowed. The late winter pair exercises actual bid/ask accounting.
    """
    dates = all_dates[all_dates <= pd.Timestamp(contract["last_trade_date"])]
    production_bcfd = known_production_path(fundamentals, contract["delivery_month"], dates)
    winter_flag = int(pd.Timestamp(contract["delivery_month"] + "-01").month in (11, 12, 1, 2, 3))
    changes_usd_per_mmbtu = -0.014 * (production_bcfd - 26) + 0.0003 * winter_flag
    changes_usd_per_mmbtu += rng.normal(0, 0.012, len(dates)) + common_shocks[:len(dates)]
    prices_usd_per_mmbtu = -1.5 + 0.25 * winter_flag + np.cumsum(changes_usd_per_mmbtu)
    rows = []
    quoted_pair = contract["delivery_month"] in ("2025-12", "2026-01")
    for price_date, settle_usd_per_mmbtu in zip(dates, prices_usd_per_mmbtu):
        remaining_days = max(0, (pd.Timestamp(contract["last_trade_date"]) - price_date).days)
        row = {"price_date": price_date, "contract_id": contract["contract_id"],
               "settle_usd_per_mmbtu": round(float(settle_usd_per_mmbtu), 5),
               "bid_usd_per_mmbtu": np.nan, "ask_usd_per_mmbtu": np.nan, "quote_time": "",
               "volume": int(50 + 400 * np.exp(-remaining_days / 300) + rng.integers(0, 80)),
               "open_interest": int(700 + rng.integers(0, 2000)), "source": "SYNTHETIC", "quality_flag": "ok"}
        if quoted_pair:
            row["bid_usd_per_mmbtu"] = round(float(settle_usd_per_mmbtu - 0.01), 5)
            row["ask_usd_per_mmbtu"] = round(float(settle_usd_per_mmbtu + 0.01), 5)
            row["quote_time"] = H.end_of_day(price_date)
        rows.append(row)
    return rows


def make_prices(contracts: pd.DataFrame, fundamentals: pd.DataFrame,
                 rng: np.random.Generator) -> pd.DataFrame:
    """Make about three years of daily observations, ending each contract at expiry.
    Shared random shocks create correlated legs solely for software demonstrations.
    """
    dates = pd.bdate_range(S.SYNTHETIC_START_DATE, S.SYNTHETIC_END_DATE)
    common_shocks = rng.normal(0, 0.008, len(dates))
    rows = []
    for _, contract in contracts.iterrows():
        rows.extend(price_rows_for_contract(contract, fundamentals, dates, common_shocks, rng))
    return pd.DataFrame(rows).sort_values(["price_date", "contract_id"])


# ---- Step 4: Make clearly fictional events, stresses, and reviewer fixtures ----
def make_events() -> pd.DataFrame:
    """Create announced fictional restrictions for specific delivery months.
    Raw physical units remain recorded; no capacity-minus-production surplus is inferred.
    """
    rows = []
    event_specs = [("2023-10-02", "2024-06", "delayed"), ("2024-01-15", "2024-07", "partial_ramp"),
                   ("2025-03-03", "2025-12", "delayed"), ("2025-08-04", "2026-01", "on_time")]
    for number, (announcement, delivery_month, scenario) in enumerate(event_specs):
        start = pd.Timestamp(delivery_month + "-01")
        rows.append({"event_id": f"FICTIONAL_EVENT_{number + 1}", "announced_at": announcement,
                     "pipeline": f"FICTIONAL_PIPELINE_{number + 1}", "effective_start": start,
                     "effective_end": start + pd.offsets.MonthEnd(1), "restriction_value": 100.0,
                     "source_units": "MMcf/day", "delivery_month_affected": delivery_month,
                     "scenario": scenario, "source": "SYNTHETIC"})
    return pd.DataFrame(rows)


def make_stresses() -> pd.DataFrame:
    """Create assumed USD/MMBtu shocks and cost multipliers, not historical estimates.
    Opposite-direction scenarios prevent a one-sided stress set from implying free risk.
    """
    specifications = [
        ("temporary near-term restriction", -0.70, -0.10, 1.0),
        ("deferred project delay", -0.10, -0.65, 1.0),
        ("faster congestion relief", 0.55, 0.05, 1.0),
        ("correlation breakdown", -0.40, 0.20, 1.0),
        ("difficult liquidation", -0.20, 0.20, 3.0),
        ("section 9 worked example", -0.70, -0.10, 1.0),
        ("parallel price shock", -0.50, -0.50, 1.0),
    ]
    rows = []
    for name, near_shock, far_shock, cost_multiplier in specifications:
        rows.append({"scenario_name": name, "near_month_shock_usd_per_mmbtu": near_shock,
                     "far_month_shock_usd_per_mmbtu": far_shock, "exit_cost_multiplier": cost_multiplier,
                     "basis_for_numbers": "assumption: fictional exercise; not calibrated market shocks",
                     "source": "SYNTHETIC"})
    return pd.DataFrame(rows)


def make_review_decisions(contracts: pd.DataFrame) -> pd.DataFrame:
    """Create labeled fictional decisions, including rejections and oversize requests.
    These exercise approval checks and are NEVER real human approvals or real-mode inputs.
    """
    rows = []
    mondays = pd.date_range("2024-01-08", "2025-11-03", freq="2W-MON")
    pairs = [("WAH_202406", "WAH_202407"), ("WAH_202412", "WAH_202501"),
             ("WAH_202506", "WAH_202507"), ("WAH_202512", "WAH_202601")]
    expiry_map = contracts.set_index("contract_id")["last_trade_date"].to_dict()
    for number, decision_date in enumerate(mondays):
        for near_id, far_id in pairs:
            if pd.Timestamp(expiry_map[near_id]) <= decision_date + pd.Timedelta(days=45):
                continue
            decision = "reject" if number % 11 == 0 else "approve"
            approved_units = 0 if decision == "reject" else 1
            if number % 17 == 0 and decision != "reject":
                approved_units = 99
            invalidation = H.end_of_day(decision_date + pd.Timedelta(days=9)) if number % 13 == 0 else ""
            rows.append({"recommendation_id": f"{decision_date:%Y%m%d}_{near_id}_{far_id}",
                         "decision": decision, "approved_units": approved_units,
                         "reviewer": "SYNTHETIC_EXAMPLE_REVIEWER", "decision_time": H.end_of_day(decision_date),
                         "reason": "FICTIONAL PRACTICE THESIS: test the model's predicted relative monthly repricing; no real market view.",
                         "thesis_invalidated_at": invalidation, "invalidation_reason": "Fictional manual thesis review.",
                         "source": "SYNTHETIC"})
    return pd.DataFrame(rows, columns=CSV_HEADERS["human_decisions"])


def main() -> dict[str, pd.DataFrame]:
    """Generate and label every practice input using the fixed random seed.
    This script writes only data/synthetic; it never fills data/input for real mode.
    """
    rng = np.random.default_rng(S.SYNTHETIC_SEED)
    contracts = make_contracts()
    fundamentals = make_fundamentals(rng)
    tables = {"contracts": contracts, "fundamentals": fundamentals,
              "market_prices": make_prices(contracts, fundamentals, rng), "pipeline_events": make_events(),
              "stress_scenarios": make_stresses(), "human_decisions": make_review_decisions(contracts),
              "trading_calendar": make_calendar()}
    print(S.SYNTHETIC_BANNER)
    for name, table in tables.items():
        H.save_csv(table[CSV_HEADERS[name]], S.DATA_DIR / "synthetic" / f"{name}.csv", "synthetic")
        print(f"{name}: {len(table):,} fictional rows")
    return tables


if __name__ == "__main__":
    main()
