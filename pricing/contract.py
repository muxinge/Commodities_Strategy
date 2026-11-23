"""Shared output contract for the Permian natural-gas pricing components.

Every component (Supply, Demand sub-components, Net Storage, ...) writes its
forecast as a DataFrame conforming to this contract, so the four components'
outputs can be summed into one balance. See docs/superpowers/plans/
2026-11-13-component-modernisation.md for the design this module implements.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd


class ContractError(Exception):
    """Raised when a forecast DataFrame violates the shared output contract."""


class StaleInputError(Exception):
    """Raised when an input source is older than its allowed freshness window."""


# The nine scenarios every component may emit, exactly.
SCENARIOS: tuple[str, ...] = (
    "base",
    "p05",
    "p25",
    "p75",
    "p95",
    "warm",
    "cold",
    "high_production",
    "low_production",
)

# Core columns, in this order. Components may append extra columns after these.
CORE_COLUMNS: tuple[str, ...] = (
    "component",
    "period",
    "period_type",
    "scenario",
    "value",
    "node",
    "issued_at",
    "source_vintage",
    "method",
)

# Plausible magnitude bands (Bcf/d) per component, applied to "base" rows only
# so wide scenario bands (p05/p95/warm/cold/...) cannot trip the check. These
# catch a component that mistakenly emits Bcf/month instead of Bcf/d.
MAGNITUDE: dict[str, tuple[float, float]] = {
    "Supply": (10.0, 60.0),
    # The wet series shipped beside dry Supply. `validate` looks the band up
    # by row component name first, and "Supply, SupplyMarketed" -- what
    # write_forecast passes as `component` -- is not a key, so without this
    # entry every SupplyMarketed row was skipped and a Bcf/month error in
    # the wet series assembled silently.
    "SupplyMarketed": (10.0, 60.0),
    "Residential": (0.0, 1.0),
    "Commercial": (0.0, 1.0),
    "Industrial": (0.0, 2.0),
    "FieldUse": (0.0, 5.0),
    "PowerBurn": (0.0, 3.0),
    "NetStorage": (-3.0, 3.0),
    # Net exports is ~92% of the balance, so its band is wide -- but a band
    # at all is the point: `validate` SKIPS a component it has no entry for,
    # so before this a NetExports file 100x too large assembled with no
    # error at all.
    "NetExports": (0.0, 35.0),
    # The two layer-2 price series, in $/MMBtu rather than Bcf/d -- the first
    # entries here that are not a quantity. The same argument applies: with
    # no band `validate` skips the rows, and a basis emitted in cents, or an
    # outright emitted where a basis was meant, assembles in silence.
    # WahaPrice is the outright, bounded below by the -$12.89 shut-in floor
    # at a $60/bbl netback and above by any Henry Hub the forward has ever
    # carried; WahaBasis is the outright less Henry Hub, which is negative
    # in every month this component was fitted on, so its ceiling is tight
    # on purpose -- a basis above +$5 is a sign error, not a strong Waha.
    "WahaPrice": (-20.0, 20.0),
    "WahaBasis": (-20.0, 5.0),
    # The competing netback model, same units and the same reasoning. Its
    # floor is tighter in kind though not in number: that model prices the
    # dual of a disposal problem whose last route is shutting the well in,
    # so -$20 is far below anything its own stack can produce. The band is
    # here because `validate` SKIPS a component it has no entry for, and a
    # silently skipped component is how a NetExports file a hundred times
    # too large once assembled without an error.
    "WahaNetback": (-20.0, 20.0),
    "WahaNetbackBasis": (-20.0, 5.0),
}

# Unit per component, for the out-of-band message. Every entry not listed
# here is Bcf/d; the price components are in $/MMBtu, so a message that
# hard-coded "Bcf/d" told a price-series consumer to go check a gas-volume
# unit.
#
# This list has to be extended whenever MAGNITUDE is. It was not when the
# netback component's bands were added, so an out-of-band WahaNetback row
# reported "(-20.0, 20.0) Bcf/d (are these Bcf/month instead of Bcf/d?)" --
# exactly the defect `test_out_of_band_message_does_not_claim_bcf_per_day_
# for_a_price_component` exists to prevent, reintroduced two lines below
# the entries that falsified the comment above it.
UNITS: dict[str, str] = {
    "WahaPrice": "$/MMBtu",
    "WahaBasis": "$/MMBtu",
    "WahaNetback": "$/MMBtu",
    "WahaNetbackBasis": "$/MMBtu",
}
_DEFAULT_UNIT = "Bcf/d"


def _add_months(start: date, months: int) -> date:
    """Return the first of the month `months` after `start`'s month."""
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, 1)


def periods(today: date) -> pd.DataFrame:
    """The forecast horizon as of `today`: balance-of-month, 6 forward months,
    and 14 daily periods starting tomorrow.

    Returns a DataFrame with columns `period` (str) and `period_type` (str,
    one of "bom", "month", "day"). Months are formatted "YYYY-MM", days are
    formatted "YYYY-MM-DD".
    """
    rows: list[dict[str, str]] = [
        {"period": f"{today.year:04d}-{today.month:02d}", "period_type": "bom"}
    ]

    for i in range(1, 7):
        month_start = _add_months(today, i)
        rows.append({
            "period": f"{month_start.year:04d}-{month_start.month:02d}",
            "period_type": "month",
        })

    day = today + timedelta(days=1)
    for _ in range(14):
        rows.append({"period": day.isoformat(), "period_type": "day"})
        day += timedelta(days=1)

    return pd.DataFrame(rows, columns=["period", "period_type"])


def validate(frame: pd.DataFrame, component: str) -> None:
    """Validate that `frame` conforms to the shared output contract.

    Raises ContractError when a required column is missing, a scenario is
    not one of the nine known scenarios, or a "base"-scenario value falls
    outside its own component's plausible magnitude band.

    A frame may carry several components (the demand model emits four at
    once). Each row is checked against the band for the component named in
    its own `component` column, so validating a multi-component frame does
    not hold every component to the band of the one named in `component`.
    That argument supplies the band for any component absent from
    MAGNITUDE, and names the frame in error messages.
    """
    missing = [column for column in CORE_COLUMNS if column not in frame.columns]
    if missing:
        raise ContractError(
            f"{component}: forecast frame is missing required column(s): "
            f"{', '.join(missing)}"
        )

    missing_values = frame[frame["value"].isna()]
    if not missing_values.empty:
        where = missing_values.iloc[0]
        raise ContractError(
            f"{component}: value is NaN for {where['component']} "
            f"{where['period']} {where['scenario']}. NaN compares False against "
            "every bound, so it would pass the magnitude band and reach the "
            "balance unnoticed."
        )

    keys = ["component", "period", "scenario"]
    duplicated = frame[frame.duplicated(subset=keys, keep=False)]
    if not duplicated.empty:
        first = duplicated.iloc[0]
        raise ContractError(
            f"{component}: duplicate row for {first['component']} "
            f"{first['period']} {first['scenario']}. One row per component, "
            "period and scenario -- the balance sums its pivot, so a "
            "duplicate double-counts that component."
        )

    unknown_scenarios = sorted(set(frame["scenario"]) - set(SCENARIOS))
    if unknown_scenarios:
        raise ContractError(
            f"{component}: forecast frame contains unknown scenario(s) "
            f"{unknown_scenarios}; scenario must be one of {SCENARIOS}"
        )

    base_rows = frame[frame["scenario"] == "base"]
    for name, rows in base_rows.groupby("component", sort=True):
        band = MAGNITUDE.get(name, MAGNITUDE.get(component))
        if band is None:
            continue
        low, high = band
        out_of_band = rows[(rows["value"] < low) | (rows["value"] > high)]
        if not out_of_band.empty:
            unit = UNITS.get(name, _DEFAULT_UNIT)
            hint = (
                " (are these Bcf/month instead of Bcf/d?)"
                if unit == _DEFAULT_UNIT
                else ""
            )
            raise ContractError(
                f"{name}: base scenario value(s) {list(out_of_band['value'])} "
                f"fall outside the plausible magnitude band {band} {unit}"
                f"{hint}"
            )


def write_forecast(frame: pd.DataFrame, path: Path) -> None:
    """Validate, then write the forecast frame to `path` as CSV.

    Validation happens here as well as at the call site because writing is the
    last gate before another component consumes the file; an unvalidated frame
    must never reach disk.
    """
    if frame.empty:
        raise ContractError(
            "refusing to write an empty forecast: it passes every other check "
            "and lands as a header-only file that reads downstream as a "
            "component with nothing to say"
        )

    validate(frame, ", ".join(sorted(frame["component"].unique())))

    for name, rows in frame.groupby("component", sort=True):
        absent = sorted(set(SCENARIOS) - set(rows["scenario"]))
        if absent:
            raise ContractError(
                f"{name}: forecast is missing scenario(s) {absent}. A component "
                "with no view repeats `base` and says so in `method` rather "
                "than dropping the scenario, so an absent one means something "
                "went wrong upstream."
            )

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)


def require_fresh(name: str, vintage: date, max_age_days: int, today: date) -> None:
    """Raise StaleInputError if `vintage` is older than `max_age_days` as of `today`.

    The error message names both the source and its age in days.
    """
    age_days = (today - vintage).days
    if age_days > max_age_days:
        raise StaleInputError(
            f"{name} is stale: last published {vintage.isoformat()} "
            f"({age_days} days old) as of {today.isoformat()}, exceeding the "
            f"{max_age_days}-day freshness window"
        )
