"""
=====================================================================
step01_helpers.py
PLAN SECTION: 6. Shared helpers
WHAT THIS DOES: Shares date checks, auditable formulas, and local-file writing.
READS:  Local CSVs only, when explicitly requested.
WRITES: Labeled CSV/text outputs; never sends an order or calls the internet.
KEY FORMULA: Only information available by the decision can be used.
=====================================================================
"""

from pathlib import Path
import math

import numpy as np
import pandas as pd

from src import step00_settings as S


# ---- Step 1: Treat dates and release times explicitly ----
def end_of_day(value: str | pd.Timestamp) -> pd.Timestamp:
    """Return 23:59:59 UTC, represented without a timezone, for a date.
    Date-only releases are not assumed available at the start of that day.
    """
    date_value = pd.Timestamp(value)
    if date_value.tzinfo is not None:
        date_value = date_value.tz_convert("UTC").tz_localize(None)
    return date_value.normalize() + pd.Timedelta(hours=23, minutes=59, seconds=59)


def decision_timestamp(value: str | pd.Timestamp) -> pd.Timestamp:
    """Interpret a date as end-of-day, but preserve an explicit intraday time.
    All internal timestamps are naive UTC; local times must be converted on input.
    """
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_convert("UTC").tz_localize(None)
    if timestamp == timestamp.normalize():
        return end_of_day(timestamp)
    return timestamp


def parse_publication_times(values: pd.Series) -> pd.Series:
    """Parse release/announcement values; date-only strings become end-of-day.
    Explicit timestamp strings keep their time, preventing same-day information leaks.
    """
    parsed_values = []
    for value in values:
        if pd.isna(value) or str(value).strip() == "":
            parsed_values.append(pd.NaT)
            continue
        timestamp = pd.Timestamp(value)
        if timestamp.tzinfo is not None:
            timestamp = timestamp.tz_convert("UTC").tz_localize(None)
        if isinstance(value, str) and len(value.strip()) <= 10:
            timestamp = end_of_day(timestamp)
        parsed_values.append(timestamp)
    return pd.Series(parsed_values, index=values.index, dtype="datetime64[ns]")


def as_of(table: pd.DataFrame, decision_date: pd.Timestamp) -> pd.DataFrame:
    """Return the latest released row per variable/target period at a decision.
    Values keep their supplied units; later revisions never replace past knowledge.
    """
    if table.empty:
        return table.copy()
    work = table.copy()
    work["release_date"] = parse_publication_times(work["release_date"])
    # NO-LOOKAHEAD: filter publication timestamps before choosing the latest vintage.
    known = work.loc[work["release_date"] <= decision_timestamp(decision_date)].copy()
    sort_columns = ["variable", "target_period", "release_date"]
    if "release_version" in known.columns:
        known["release_version"] = known["release_version"].astype(str)
        sort_columns.append("release_version")
    # Before: many vintages per observation. After: one known vintage per observation.
    known = known.sort_values(sort_columns)
    return known.drop_duplicates(["variable", "target_period"], keep="last").copy()


def planned_target_date(calendar: pd.DataFrame, from_date: pd.Timestamp, n: int) -> pd.Timestamp:
    """Return the nth future session from a supplied, already-known calendar.
    No future price observations are inspected to plan a forecast horizon.
    """
    if n < 0:
        raise ValueError("The number of sessions cannot be negative.")
    start_date = pd.Timestamp(from_date).normalize()
    if n == 0:
        return start_date
    sessions = pd.to_datetime(calendar["session_date"]).drop_duplicates().sort_values()
    later_sessions = sessions.loc[sessions > start_date]
    if len(later_sessions) < n:
        return pd.NaT
    return pd.Timestamp(later_sessions.iloc[n - 1]).normalize()


def trading_days_ahead(contract_id: str, from_date: pd.Timestamp, n: int,
                       market_prices: pd.DataFrame | None = None) -> pd.Timestamp:
    """Return the date of a contract's nth later actual observation for LABELS only.
    Never use this future-row lookup to plan a live prediction or to fill a price gap.
    """
    if market_prices is None:
        market_prices = read_csv(S.input_dir() / "market_prices.csv")
    if n <= 0:
        return pd.Timestamp(from_date).normalize()
    same_contract = market_prices.loc[market_prices["contract_id"] == contract_id].copy()
    valid_prices = pd.to_numeric(same_contract["settle_usd_per_mmbtu"], errors="coerce").notna()
    if "quality_flag" in same_contract:
        valid_prices = valid_prices & same_contract["quality_flag"].eq("ok")
    dates = pd.to_datetime(same_contract.loc[valid_prices, "price_date"])
    dates = dates.loc[dates > pd.Timestamp(from_date).normalize()].drop_duplicates().sort_values()
    if len(dates) < n:
        return pd.NaT
    return pd.Timestamp(dates.iloc[n - 1]).normalize()


def exact_price(prices: pd.DataFrame, contract_id: str, on_date: pd.Timestamp) -> pd.Series | None:
    """Return the contract's valid settlement on the exact date, in USD/MMBtu.
    A missing row stays missing; this function never carries yesterday's price forward.
    """
    dates = pd.to_datetime(prices["price_date"]).dt.normalize()
    match = prices.loc[(prices["contract_id"] == contract_id) & (dates == pd.Timestamp(on_date).normalize())]
    if len(match) != 1:
        return None
    row = match.iloc[0]
    price_usd_per_mmbtu = pd.to_numeric(row["settle_usd_per_mmbtu"], errors="coerce")
    if not np.isfinite(price_usd_per_mmbtu) or row.get("quality_flag", "ok") != "ok":
        return None
    if "available_at" in row and row["available_at"] > decision_timestamp(on_date):
        return None
    return row


# ---- Step 2: Keep the model's arithmetic visible ----
# DELETED: fit_ols, predict_ols and eligible_training_rows. They existed only to
# fit step03's own OLS price model, which duplicated the forecast pricing/
# publishes and was deleted on the partner's instruction. An unread regression
# helper is a forecast somebody re-enables by accident, so it is gone rather than
# left beside the bridge for a reader to pick.
def spread_values(near_price_usd_per_mmbtu: float, far_price_usd_per_mmbtu: float,
                  near_forecast_usd_per_mmbtu: float, far_forecast_usd_per_mmbtu: float,
                  spread_rmse_usd_per_mmbtu: float, cost_usd_per_mmbtu: float) -> dict:
    """Calculate one earlier-minus-later spread and its directional forecast.
    All price inputs are USD/MMBtu; costs reduce both long and short opportunities.
    """
    spread_usd_per_mmbtu = near_price_usd_per_mmbtu - far_price_usd_per_mmbtu
    forecast_spread_usd_per_mmbtu = near_forecast_usd_per_mmbtu - far_forecast_usd_per_mmbtu
    projected_change_usd_per_mmbtu = forecast_spread_usd_per_mmbtu - spread_usd_per_mmbtu
    signal_score = np.nan
    if np.isfinite(spread_rmse_usd_per_mmbtu) and spread_rmse_usd_per_mmbtu > 0:
        signal_score = projected_change_usd_per_mmbtu / spread_rmse_usd_per_mmbtu
    return {
        "spread_usd_per_mmbtu": spread_usd_per_mmbtu,
        "forecast_spread_usd_per_mmbtu": forecast_spread_usd_per_mmbtu,
        "projected_change_usd_per_mmbtu": projected_change_usd_per_mmbtu,
        "signal_score": signal_score,
        "net_benefit_usd_per_mmbtu": abs(projected_change_usd_per_mmbtu) - cost_usd_per_mmbtu,
        "direction": int(np.sign(projected_change_usd_per_mmbtu)),
    }


def net_exposures(legs: pd.DataFrame) -> pd.Series:
    """Sum signed contract counts by actual contract ID, retaining zero offsets.
    Netting by product or delivery season would hide different-contract exposures.
    """
    if legs.empty:
        return pd.Series(dtype=float, name="signed_contracts")
    # Before: one row per trade leg. After: one net signed count per exact contract.
    return legs.groupby("contract_id", sort=True)["signed_contracts"].sum()


def stress_loss_per_unit_usd(direction: int, near_shock_usd_per_mmbtu: float,
                              far_shock_usd_per_mmbtu: float, cost_usd_per_mmbtu: float,
                              multiplier_mmbtu: float = 2500.0) -> float:
    """Return nonnegative stress loss in USD for one spread unit, including costs.
    A parallel price shock cancels the price component but not liquidation costs.
    """
    # Scenario P&L = direction * MMBtu * (earlier shock - later shock) - costs.
    price_pnl_usd = direction * multiplier_mmbtu * (near_shock_usd_per_mmbtu - far_shock_usd_per_mmbtu)
    scenario_pnl_usd = price_pnl_usd - multiplier_mmbtu * cost_usd_per_mmbtu
    return max(0.0, -scenario_pnl_usd)


def maximum_units(loss_budget_usd: float, loss_per_unit_usd: float) -> int:
    """Return whole spread units allowed by a positive finite USD loss estimate.
    A zero or missing risk denominator blocks sizing instead of implying infinite size.
    """
    if not np.isfinite(loss_per_unit_usd) or loss_per_unit_usd <= 0:
        return 0
    if not np.isfinite(loss_budget_usd) or loss_budget_usd <= 0:
        return 0
    return int(math.floor(loss_budget_usd / loss_per_unit_usd))


def desk_target_units(multiplier_mmbtu: float) -> int:
    """Return whole spread units at the desk's stated target leg size.
    TARGET_LEG_MMBTU is MMBtu PER LEG, so the contract's own MMBtu/contract divides it.

    Dividing by the wrong multiplier is a sizing error of the contract size, so the
    multiplier is passed in from contract metadata rather than assumed. An unusable
    multiplier returns zero units: an unknown contract size blocks sizing instead of
    implying an unlimited one.
    """
    multiplier = float(multiplier_mmbtu)
    if not np.isfinite(multiplier) or multiplier <= 0:
        return 0
    if not np.isfinite(S.TARGET_LEG_MMBTU) or S.TARGET_LEG_MMBTU <= 0:
        return 0
    return int(math.floor(S.TARGET_LEG_MMBTU / multiplier))


def position_loss_stop_usd(units: float, multiplier_mmbtu: float) -> float:
    """Return one position's open-loss stop in USD, scaled to its actual size.

    WHY THIS IS NOT A FLAT NUMBER ANY MORE. The per-position stop used to be a flat
    `PER_TRADE_LOSS_BUDGET_USD` whatever the position's size, and that budget moved
    from $2,000 to $100,000 with the book. A single spread unit's worst MEASURED
    stress loss is about $7,600, so a flat $100,000 stop could not be reached below
    roughly 13 units -- which is every position this book has actually held. A stop
    that cannot fire is not a stop.

    WHY IT IS NO LONGER THE LOSS BUDGET EITHER. The per-trade loss budget is a
    stated share of capital that sits ABOVE a full-size position's own worst stress
    loss. A stop set to that number could not fire before the budget was exhausted,
    which is the same inertness in a new disguise, so the stop has its own constant --
    `POSITION_STOP_BUDGET_USD` -- at the rate it already had: the stop budget spread
    over the desk's target size, which is $2,500 per spread unit and exactly
    `POSITION_STOP_BUDGET_USD` at full size, identical to the flat stop it replaced.

    WHAT IS STILL UNSET. Nothing here chooses a policy level: how tight the desk's
    stop should be is a decision the desk still owes. This function decides only the
    proportionality, and the separation from the loss budget. The stop budget remains
    an absolute ceiling, as it was before, so a position larger than the desk's
    target cannot raise its own stop above it.

    An unusable contract size returns zero, blocking rather than implying an
    unlimited stop, for the same reason `desk_target_units` does.
    """
    target_units = desk_target_units(multiplier_mmbtu)
    position_units = float(units)
    if target_units <= 0 or not np.isfinite(position_units) or position_units <= 0:
        return 0.0
    per_unit_stop_usd = S.POSITION_STOP_BUDGET_USD / target_units
    return float(min(position_units * per_unit_stop_usd, S.POSITION_STOP_BUDGET_USD))


def pair_pnl_usd(direction: int, units: int, entry_near_usd_per_mmbtu: float,
                 entry_far_usd_per_mmbtu: float, exit_near_usd_per_mmbtu: float,
                 exit_far_usd_per_mmbtu: float, cost_usd_per_mmbtu: float,
                 multiplier_mmbtu: float = 2500.0) -> float:
    """Return signed spread P&L in USD less one complete round-trip cost.
    For actual bid/ask fills, pass only separate fees here, not the spread cost again.
    """
    entry_spread_usd_per_mmbtu = entry_near_usd_per_mmbtu - entry_far_usd_per_mmbtu
    exit_spread_usd_per_mmbtu = exit_near_usd_per_mmbtu - exit_far_usd_per_mmbtu
    # Net P&L = signed units * MMBtu * spread change - units * MMBtu * cost.
    gross_pnl_usd = direction * units * multiplier_mmbtu * (exit_spread_usd_per_mmbtu - entry_spread_usd_per_mmbtu)
    return gross_pnl_usd - units * multiplier_mmbtu * cost_usd_per_mmbtu


# ---- Step 3: Write provenance and visible practice banners ----
def read_csv(path: Path) -> pd.DataFrame:
    """Read a local UTF-8 CSV, ignoring our leading comment/banner line.
    Literal NA-like identifiers are not silently converted unless a cell is empty.
    """
    return pd.read_csv(path, comment="#", encoding="utf-8-sig", keep_default_na=False, na_values=[""])


def ensure_output_mode(mode: str) -> None:
    """Record the output mode and refuse to mix a real run with old practice files.
    Archive the output folder yourself before switching modes; inputs remain untouched.
    """
    S.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    marker = S.OUTPUT_DIR / "RUN_MODE.txt"
    if marker.exists():
        previous_lines = marker.read_text(encoding="utf-8").splitlines()
        previous_mode = previous_lines[-1].strip()
        if previous_mode != mode:
            raise ValueError("Output folder belongs to another data mode. Archive it before switching modes.")
    prefix = S.SYNTHETIC_BANNER + "\n" if mode == "synthetic" else "REAL INPUT DATA\n"
    marker.write_text(prefix + mode + "\n", encoding="utf-8")


def save_csv(table: pd.DataFrame, path: Path, mode: str) -> None:
    """Write a CSV with a source on every row and an honest banner for the file.
    A source the caller already set is NEVER overwritten; only blanks are filled.

    WHY THIS CHANGED. This function used to do `work["source"] = "SYNTHETIC"`
    unconditionally in synthetic mode. Four artefacts the pricing bridge produces
    therefore carried a correct provenance in memory and a false one on disk, and
    one of them, pricing_nowcast.csv, holds REAL Henry Hub settlement prices. A
    teammate opening it read real market data labelled fabricated. Nothing our
    model produced, and nothing real that it read, may be labelled SYNTHETIC.

    The banner follows the same rule. It still warns that the run's market inputs
    are practice data -- that warning must not be lost -- but it only claims the
    WHOLE FILE is fabricated when every row actually says so.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    work = table.copy()
    default_source = "SYNTHETIC" if mode == "synthetic" else "DERIVED_FROM_REAL_INPUTS"
    if "source" not in work.columns:
        work["source"] = default_source
    else:
        # A blank or missing entry declares nothing, so it takes the run's default.
        declared = work["source"].astype("object")
        blank = declared.isna() | (declared.astype(str).str.strip() == "")
        work["source"] = declared.mask(blank, default_source)
    all_rows_synthetic = bool(len(work) == 0 or (work["source"].astype(str) == "SYNTHETIC").all())
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        if mode == "synthetic":
            banner = S.SYNTHETIC_BANNER if all_rows_synthetic else S.MIXED_PROVENANCE_BANNER
            handle.write("# " + banner + "\n")
        work.to_csv(handle, index=False)


def provenance_violations(folder: Path) -> list[str]:
    """Return one message per CSV under `folder` whose provenance is not honest.

    THE RULE, MADE CHECKABLE RATHER THAN ASSERTED. `save_csv` is written to obey
    two halves of one requirement, and this walks the result to prove it did:

      * nothing this repository's models produced, and nothing real they read, may
        be labelled SYNTHETIC -- so a file may carry the plain `SYNTHETIC_BANNER`,
        which claims the WHOLE file is fabricated, only when every row's `source`
        really is SYNTHETIC;
      * a file with no `source` column at all violates the requirement by
        omission: it declares nothing, so a reader has no per-row authority to
        fall back on and the banner is all there is.

    The failure this prevents: a teammate greps SYNTHETIC to find what has to be
    regenerated for a real run, and throws away the pricing model's measured error
    along with the fabricated prices.
    """
    folder = Path(folder)
    violations = []
    for path in sorted(folder.rglob("*.csv")):
        text = path.read_text(encoding="utf-8-sig")
        first_line = text.splitlines()[0] if text else ""
        table = read_csv(path)
        if "source" not in table.columns:
            violations.append(
                f"{path.relative_to(folder)} has no `source` column, so no row states "
                "its own provenance and the file's banner is the only claim on it.")
            continue
        if S.SYNTHETIC_BANNER not in first_line:
            continue
        declared = table["source"].astype(str)
        other = sorted(set(declared[declared != "SYNTHETIC"]))
        if other:
            violations.append(
                f"{path.relative_to(folder)} carries the plain SYNTHETIC_BANNER, which "
                f"says the whole file is fabricated, while {len(declared) - int((declared == 'SYNTHETIC').sum())} "
                f"of its {len(declared)} rows declare {other[:2]}.")
    return violations


def save_text(contents: str, path: Path, mode: str) -> None:
    """Write Markdown/plain text with a synthetic banner when applicable.
    The banner is prepended even when an output has no trades or no estimates.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    prefix = S.SYNTHETIC_BANNER + "\n\n" if mode == "synthetic" else ""
    if contents.startswith(S.SYNTHETIC_BANNER):
        prefix = ""
    path.write_text(prefix + contents, encoding="utf-8")


def check_equal(actual: object, expected: object, label: str) -> None:
    """Print PASS for a matching result, otherwise print FAIL and raise.
    Numeric comparisons allow tiny floating-point rounding, not material differences.
    """
    if isinstance(actual, (int, float, np.number)) and isinstance(expected, (int, float, np.number)):
        passed = bool(np.isclose(actual, expected, rtol=1e-10, atol=1e-10))
    else:
        passed = bool(actual == expected)
    if not passed:
        print(f"FAIL: {label}: got {actual!r}, expected {expected!r}")
        raise AssertionError(label)
    print(f"PASS: {label}")
