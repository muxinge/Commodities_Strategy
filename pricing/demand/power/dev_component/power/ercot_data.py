"""Read ERCOT annual fuel mix and native load reports without losing DST hours.

Fuel-mix quarter-hour cells contain MWh, not MW. Four consecutive physical
quarters sum to an hourly MWh value. Native load reports hourly average MW,
which is numerically equal to MWh over each one-hour physical interval.

ERCOT labels intervals by the wall-clock beginning plus their duration. Thus
the spring transition contains HE02 but no HE03; the autumn transition contains
two HE02s. The second is labelled DST in these reports, regardless of the
conventional daylight/standard interpretation. Match that report convention
explicitly instead of directly localizing the hour-ending strings.
"""

from __future__ import annotations

import calendar
import math
import re
from collections import Counter
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd

TIMEZONE = "America/Chicago"
FUELS = {
    "Biomass": "biomass_mwh",
    "Coal": "coal_mwh",
    "Gas": "gas_mwh",
    "Gas-CC": "gas_cc_mwh",
    "Hydro": "hydro_mwh",
    "Nuclear": "nuclear_mwh",
    "Other": "other_mwh",
    "Solar": "solar_mwh",
    # Keep the negative charging sign. WSL is wholesale storage load, not
    # an independently measured series of all storage charging/discharging.
    "WSL": "storage_mwh",
    "Wind": "wind_mwh",
}
MONTHS = list(calendar.month_abbr)[1:]
LOAD_ZONES = ["COAST", "EAST", "FWEST", "NORTH", "NCENT", "SOUTH", "SCENT", "WEST"]


def _finite(value, context: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Missing or nonnumeric value at {context}: {value!r}")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"Nonfinite value at {context}")
    return result


def _day_starts(day, minutes: int) -> pd.DatetimeIndex:
    """Physical interval starts between two consecutive local midnights."""
    day = pd.Timestamp(day).normalize().tz_localize(TIMEZONE)
    next_day = (day.tz_localize(None) + pd.Timedelta(days=1)).tz_localize(TIMEZONE)
    return pd.date_range(day, next_day, freq=f"{minutes}min", inclusive="left")


def _report_keys(day, minutes: int) -> list[tuple[int, bool]]:
    """Return (ending minute, repeated) in physical chronological order."""
    counts: Counter = Counter()
    keys = []
    for start in _day_starts(day, minutes):
        minute = start.hour * 60 + start.minute + minutes
        # Fuel report ends its day at 0:00; load report ends at 24:00.
        if minutes == 15:
            minute %= 1440
        repeated = counts[minute] > 0
        counts[minute] += 1
        keys.append((minute, repeated))
    return keys


def _fuel_header_key(value) -> tuple[int, bool]:
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?:\s*\(DST\))?", str(value).strip())
    if not match:
        raise ValueError(f"Unrecognized fuel interval column: {value!r}")
    hour, minute = int(match[1]), int(match[2])
    if hour > 23 or minute not in {0, 15, 30, 45}:
        raise ValueError(f"Invalid fuel interval column: {value!r}")
    return (hour * 60 + minute, "DST" in str(value))


def _read_fuel(path: Path, year: int) -> tuple[pd.DataFrame, dict]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        missing_sheets = set(MONTHS + ["Summary"]) - set(workbook.sheetnames)
        if missing_sheets:
            raise ValueError(f"Fuel report missing sheets: {sorted(missing_sheets)}")
        series_by_fuel = {fuel: [] for fuel in FUELS}
        seen = set()
        daily_totals = {}
        max_daily_error = 0.0
        settlements = Counter()
        for month_number, sheet_name in enumerate(MONTHS, 1):
            rows = iter(workbook[sheet_name].values)
            header = next(rows)
            if tuple(header[:4]) != ("Date", "Fuel", "Settlement Type", "Total"):
                raise ValueError(f"Unexpected fuel metadata columns in {sheet_name}")
            header_keys = [_fuel_header_key(label) for label in header[4:]]
            if len(set(header_keys)) != len(header_keys):
                raise ValueError(f"Duplicate fuel interval columns in {sheet_name}")
            column_by_key = {key: i + 4 for i, key in enumerate(header_keys)}
            for row_number, row in enumerate(rows, 2):
                if all(value is None for value in row):
                    continue
                if row[0] is None:
                    raise ValueError(f"Fuel row lacks a date: {sheet_name}:{row_number}")
                day = pd.Timestamp(row[0]).normalize()
                fuel = row[1]
                context = f"{sheet_name}:{row_number} ({day.date()}, {fuel})"
                if day.year != year or day.month != month_number:
                    raise ValueError(f"Fuel date outside expected month: {context}")
                if fuel not in FUELS:
                    raise ValueError(f"Unrecognized fuel {fuel!r} at {context}")
                if (day, fuel) in seen:
                    raise ValueError(f"Duplicate fuel/date record: {context}")
                seen.add((day, fuel))
                if not isinstance(row[2], str) or not row[2].strip():
                    raise ValueError(f"Missing settlement type: {context}")
                settlements[row[2]] += 1
                expected_keys = _report_keys(day, 15)
                expected_set = set(expected_keys)
                if not expected_set.issubset(column_by_key):
                    raise ValueError(f"Missing required DST interval columns: {context}")
                for key, column in column_by_key.items():
                    if key not in expected_set and row[column] is not None:
                        raise ValueError(f"Unexpected value in nonexistent interval: {context}, {key}")
                quarters = np.array([
                    _finite(row[column_by_key[key]], f"{context}, interval {key}")
                    for key in expected_keys
                ])
                total = _finite(row[3], f"{context}, Total")
                difference = abs(float(quarters.sum()) - total)
                max_daily_error = max(max_daily_error, difference)
                if difference > 0.001:
                    raise ValueError(f"Fuel daily Total does not reconcile: {context}, difference {difference} MWh")
                daily_totals[(day, fuel)] = total
                values = quarters.reshape(-1, 4).sum(axis=1)
                series_by_fuel[fuel].append(pd.Series(values, index=_day_starts(day, 60).tz_convert("UTC")))
        expected_days = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
        expected_records = {(day, fuel) for day in expected_days for fuel in FUELS}
        if seen != expected_records:
            raise ValueError(f"Fuel date coverage differs from a full year: {len(expected_records - seen)} missing records")
        frame = pd.DataFrame({FUELS[fuel]: pd.concat(parts).sort_index() for fuel, parts in series_by_fuel.items()})

        # The annual Summary is an independent source control in GWh. Compare
        # both monthly fuel subtotals and full-year fuel totals (rounded there).
        summary = {}
        has_gwh_unit = False
        for row in workbook["Summary"].values:
            if row[0] == "Energy, GWh":
                has_gwh_unit = True
            if row[0] in FUELS or row[0] == "Total":
                if row[0] in summary:
                    raise ValueError(f"Duplicate Summary fuel: {row[0]}")
                summary[row[0]] = [_finite(value, f"Summary {row[0]}") for value in row[1:14]]
        if not has_gwh_unit or set(summary) != set(FUELS) | {"Total"}:
            raise ValueError("Fuel Summary units or categories are not the expected Energy, GWh layout")
        max_summary_error = 0.0
        source_gwh = {}
        for fuel in list(FUELS) + ["Total"]:
            for month in range(1, 13):
                computed = sum(value for (day, category), value in daily_totals.items()
                               if day.month == month and (fuel == "Total" or category == fuel))
                difference = abs(computed - summary[fuel][month - 1] * 1000)
                max_summary_error = max(max_summary_error, difference)
                if difference > 0.02:
                    raise ValueError(f"Summary mismatch for {fuel}, month {month}: {difference} MWh")
            computed = sum(value for (_, category), value in daily_totals.items()
                           if fuel == "Total" or category == fuel)
            difference = abs(computed - summary[fuel][-1] * 1000)
            max_summary_error = max(max_summary_error, difference)
            if difference > 0.02:
                raise ValueError(f"Annual Summary mismatch for {fuel}: {difference} MWh")
            source_gwh[fuel] = summary[fuel][-1]
        checks = {
            "fuel_interval_unit": "MWh per 15-minute settlement interval",
            "storage_convention": "storage_mwh preserves signed WSL (wholesale storage load); negative is consumption",
            "fuel_daily_total_max_difference_mwh": max_daily_error,
            "fuel_summary_max_difference_mwh": max_summary_error,
            "fuel_source_annual_gwh": source_gwh,
            "settlement_type_row_counts": dict(settlements),
        }
        return frame, checks
    finally:
        workbook.close()


def _read_load(path: Path, year: int) -> tuple[pd.Series, dict]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if len(workbook.worksheets) != 1:
            raise ValueError("Native-load report must contain exactly one sheet")
        rows = iter(workbook.active.values)
        header = next(rows)
        if list(header) != ["Hour Ending"] + LOAD_ZONES + ["ERCOT"]:
            raise ValueError(f"Unexpected native-load columns: {header}")
        expected_lookup = {}
        for day in pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D"):
            for key, timestamp in zip(_report_keys(day, 60), _day_starts(day, 60)):
                expected_lookup[(day, *key)] = timestamp.tz_convert("UTC")
        values = {}
        max_zone_error = 0.0
        for row_number, row in enumerate(rows, 2):
            if all(value is None for value in row):
                continue
            match = re.fullmatch(r"(\d{2}/\d{2}/\d{4}) (\d{2}):00( DST)?", str(row[0]))
            if not match:
                raise ValueError(f"Unrecognized native-load hour ending at row {row_number}: {row[0]!r}")
            day = pd.to_datetime(match[1], format="%m/%d/%Y")
            key = (day, int(match[2]) * 60, bool(match[3]))
            if key not in expected_lookup:
                raise ValueError(f"Native-load hour outside expected calendar: {row[0]}")
            timestamp = expected_lookup[key]
            if timestamp in values:
                raise ValueError(f"Duplicate native-load hour: {row[0]}")
            numeric = [_finite(value, f"native load row {row_number}") for value in row[1:]]
            if any(value < 0 for value in numeric):
                raise ValueError(f"Negative native load at {row[0]}")
            difference = abs(sum(numeric[:-1]) - numeric[-1])
            max_zone_error = max(max_zone_error, difference)
            if difference > 0.01:
                raise ValueError(f"Native-load zones do not sum to ERCOT total at {row[0]}")
            values[timestamp] = numeric[-1]
        if set(values) != set(expected_lookup.values()):
            raise ValueError(f"Native-load coverage incomplete: expected {len(expected_lookup)} hours, found {len(values)}")
        return pd.Series(values, name="load_mwh").sort_index(), {
            "native_load_unit": "hourly average MW, numerically MWh for a one-hour interval",
            "native_load_zone_sum_max_difference_mwh": max_zone_error,
        }
    finally:
        workbook.close()


def load_ercot_data(fuel_path, load_path, year: int = 2025) -> tuple[pd.DataFrame, dict]:
    """Load and validate one complete ERCOT calendar year.

    Returns an hourly DataFrame indexed by physical UTC interval start and a
    JSON-serializable validation dictionary. Raises ValueError on missing data,
    duplicate records, unknown schema, invalid calendar hours or failed source
    reconciliation. No missing values are replaced with zero.
    """
    fuel, fuel_checks = _read_fuel(Path(fuel_path), year)
    load, load_checks = _read_load(Path(load_path), year)
    expected = pd.date_range(f"{year}-01-01", f"{year + 1}-01-01", freq="h",
                             inclusive="left", tz=TIMEZONE).tz_convert("UTC")
    if not fuel.index.equals(expected) or not load.index.equals(expected):
        raise ValueError("Fuel and load timestamps do not cover the same complete physical year")
    hourly = load.to_frame().join(fuel, validate="one_to_one")
    if hourly.isna().any().any() or not np.isfinite(hourly.to_numpy()).all():
        raise ValueError("Missing or nonfinite values after joining fuel and load")
    hourly.index.name = "timestamp_utc"
    day_lengths = pd.Series(1, index=expected).groupby(expected.tz_convert(TIMEZONE).date).sum()
    checks = {
        "year": int(year),
        "hours": len(hourly),
        "days": len(day_lengths),
        "local_timezone": TIMEZONE,
        "timestamp_convention": "UTC interval start; ERCOT operating dates and hour-ending labels explicitly mapped",
        "day_length_counts": {str(int(k)): int(v) for k, v in day_lengths.value_counts().sort_index().items()},
        "dst_day_hours": {str(day): int(count) for day, count in day_lengths.items() if count != 24},
        "missing_values": 0,
        **fuel_checks,
        **load_checks,
    }
    return hourly, checks
