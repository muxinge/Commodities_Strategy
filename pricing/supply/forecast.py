"""Supply forecast for the Permian natural-gas pricing balance.

Builds on `fetch.py` (the run-time EIA STEO archive fetcher) and
`pricing/contract.py` (the shared output contract every component writes
to). Two public functions:

- `revision_error(vintages, actual)`: how wrong, by horizon, has a past
  STEO vintage's Permian marketed-gas projection been against what actually
  happened, expressed as a relative (fractional) error. This is a
  backward-looking accuracy measurement, not a model.
- `forecast(today)`: the current STEO release's Permian marketed-gas
  projection (`base`, Bcf/d), with `p05/p25/p75/p95` (and
  `high_production`/`low_production`) widened around it using
  `revision_error`'s empirical quantiles. `warm`/`cold` repeat `base` --
  Supply has no weather view.

No product decision (e.g. "which vintages to trust") is made here beyond
using every vintage `fetch.permian_vintages` reports as usable; the measured
revision-error table is reported in full rather than hand-picked.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd

# pricing/supply itself (for `import fetch`) and pricing/ (for `import
# contract`, the shared output contract one level up). Self-contained: this
# works whether forecast.py is run as a script, as `python -m forecast`, or
# imported by pytest -- it does not depend on conftest.py's sys.path setup.
_SUPPLY_DIR = Path(__file__).resolve().parent
_PRICING_DIR = _SUPPLY_DIR.parent
for _dir in (str(_SUPPLY_DIR), str(_PRICING_DIR)):
    if _dir not in sys.path:
        sys.path.insert(0, _dir)

import fetch  # noqa: E402
import contract  # noqa: E402

HORIZONS: tuple[int, ...] = (1, 2, 3, 4, 5, 6)


def revision_error(
    vintages: dict[str, pd.Series],
    actual: pd.Series,
    last_historical_months: dict[str, "pd.Period"] | None = None,
) -> pd.DataFrame:
    """How wrong each vintage's Permian projection was, by horizon.

    `vintages` maps a release name to that release's full Permian
    marketed-gas projection (Bcf/d, monthly `PeriodIndex`). For each
    vintage, its `last_historical_month` L is looked up in
    `last_historical_months` if given, else via `fetch.release_metadata`.
    For horizon h in 1..6, the target month is L + h; if both `vintages[release]`
    and `actual` have a (non-NaN, non-zero) value there, the relative error
    `(projected - actual) / actual` is one observation for horizon h.

    Returns a DataFrame indexed by horizon 1..6 with columns p05/p25/p75/p95
    (quantiles of the relative error at that horizon, NaN if there are no
    observations) and `n` (the observation count) -- every horizon's row is
    emitted even when `n` is small or zero.

    Raises ValueError if not a single (vintage, horizon) pair overlapped
    `actual` at all -- an all-NaN table would otherwise look like a valid,
    if uninformative, result.
    """
    errors_by_horizon: dict[int, list[float]] = {h: [] for h in HORIZONS}

    for release, series in vintages.items():
        if last_historical_months is not None and release in last_historical_months:
            last_historical = last_historical_months[release]
        else:
            last_historical = fetch.release_metadata(release)["last_historical_month"]

        for h in HORIZONS:
            target = last_historical + h
            if target not in series.index or target not in actual.index:
                continue
            projected = series.loc[target]
            truth = actual.loc[target]
            if pd.isna(projected) or pd.isna(truth) or truth == 0:
                continue
            errors_by_horizon[h].append((projected - truth) / truth)

    total_observations = sum(len(values) for values in errors_by_horizon.values())
    if total_observations == 0:
        raise ValueError(
            "revision_error: no (vintage, horizon) target month overlapped "
            "`actual` at all -- check that the vintage series and `actual` "
            "share a compatible time axis"
        )

    rows: dict[int, dict[str, float]] = {}
    for h in HORIZONS:
        values = pd.Series(errors_by_horizon[h], dtype=float)
        rows[h] = {
            "p05": values.quantile(0.05) if len(values) else float("nan"),
            "p25": values.quantile(0.25) if len(values) else float("nan"),
            "p75": values.quantile(0.75) if len(values) else float("nan"),
            "p95": values.quantile(0.95) if len(values) else float("nan"),
            "n": float(len(values)),
        }

    frame = pd.DataFrame.from_dict(rows, orient="index")[["p05", "p25", "p75", "p95", "n"]]
    frame.index.name = "horizon"
    frame["n"] = frame["n"].astype(int)
    return frame


def _horizon_for_month(month: "pd.Period", last_historical: "pd.Period") -> int:
    """The natural horizon of `month` relative to `last_historical`, clamped
    to [1, 6] -- `revision_error` only tabulates horizons 1 through 6, so a
    month further out than that reuses horizon 6's (widest) band rather than
    extrapolating past the available data.
    """
    natural = (month.year - last_historical.year) * 12 + (month.month - last_historical.month)
    return max(1, min(natural, HORIZONS[-1]))


def forecast(today: date) -> pd.DataFrame:
    """Supply's forecast as of `today`, conforming to `pricing.contract`.

    `base` is the current STEO release's Permian marketed-gas projection
    (already Bcf/d). `p05/p25/p75/p95` are the implied distribution of the
    ACTUAL: `base / (1 + q)` with the quantiles mirrored, since
    `revision_error` measures `q = (projected - actual) / actual`. The bom
    period and day periods inside the current month use horizon 1; months
    further out use their natural horizon, clamped to 6.

    Because `q` is negative at every horizon -- STEO has persistently
    under-projected the Permian -- this band sits mostly ABOVE `base`, and
    at horizon 5 it sits entirely above it. That is the measurement, not a
    defect. `high_production`/`low_production` are named as bounds on
    `base`, so they clamp to it, and their `method` says so when the clamp
    bites.

    `warm`/`cold` repeat `base` -- Supply has no weather view, so no spread
    is invented for them.
    """
    release = fetch.current_release(today)
    meta = fetch.release_metadata(release)
    as_of = meta["as_of"]
    last_historical = meta["last_historical_month"]

    base_series = fetch.steo_series(fetch.MARKETED_GAS, release=release)
    actual = base_series[base_series.index <= last_historical]

    other_releases = [v for v in fetch.permian_vintages(today) if v != release]
    vintages = {v: fetch.steo_series(fetch.MARKETED_GAS, release=v) for v in other_releases}
    n_vintages = len(vintages)

    error_table = revision_error(vintages, actual)

    issued_at = datetime.now().isoformat()
    method_band = f"steo-{release}+vintage-band(n={n_vintages})"
    method_flat = f"steo-{release}+no-weather-view(supply has no weather sensitivity)"

    rows: list[dict[str, object]] = []
    current_month = pd.Period(f"{today.year:04d}-{today.month:02d}", freq="M")

    for period_row in contract.periods(today).itertuples(index=False):
        period = period_row.period
        period_type = period_row.period_type

        if period_type == "bom":
            month = current_month
        elif period_type == "month":
            month = pd.Period(period, freq="M")
        else:  # "day"
            month = pd.Period(date.fromisoformat(period).strftime("%Y-%m"), freq="M")

        base_value = base_series.get(month)
        if base_value is None or pd.isna(base_value):
            raise ValueError(
                f"Supply forecast: release {release!r} has no Permian "
                f"projection for {month} (period {period!r})"
            )

        if period_type == "day" and month == current_month:
            horizon = 1
        else:
            horizon = _horizon_for_month(month, last_historical)

        quantiles = error_table.loc[horizon]
        band = {}
        for low_q, high_q in (("p05", "p95"), ("p25", "p75")):
            # revision_error measures q = (projected - actual) / actual, so
            # actual = projected / (1 + q). The band is a distribution over
            # the ACTUAL, which means dividing, not multiplying, and the
            # quantiles mirror: a large positive error (STEO ran high) implies
            # a LOW actual. Multiplying by (1 + q) would point the band the
            # wrong way, which matters here because q is negative at every
            # horizon -- STEO has persistently under-projected the Permian.
            for target, source in ((low_q, high_q), (high_q, low_q)):
                relative_error = quantiles[source]
                # No observations at this horizon: no band is more honest
                # than a fabricated one, so fall back to zero spread.
                if pd.isna(relative_error) or (1 + relative_error) <= 0:
                    band[target] = base_value
                else:
                    band[target] = base_value / (1 + relative_error)

        # p05..p95 are the literal empirical quantiles of the actual, left
        # exactly as the data puts them. Because the revision error is
        # negative at every horizon, the whole band can sit ABOVE base: that
        # is the finding (successive STEO vintages have under-projected
        # Permian production), not a defect to be smoothed away.
        #
        # high_production/low_production are different objects: their names
        # assert they bound base, so they clamp. When the clamp bites, the
        # method string says so rather than hiding it.
        high_production = max(base_value, band["p95"])
        low_production = min(base_value, band["p05"])
        clamped = [
            name for name, clamped_value, raw in (
                ("high_production", high_production, band["p95"]),
                ("low_production", low_production, band["p05"]),
            ) if clamped_value != raw
        ]
        method_scenario = method_band + (
            f"; {'/'.join(clamped)} clamped to base (the empirical band lies "
            f"entirely on one side of it at horizon {horizon})" if clamped else ""
        )

        for scenario, value, method in (
            ("base", base_value, method_band),
            ("p05", band["p05"], method_band),
            ("p25", band["p25"], method_band),
            ("p75", band["p75"], method_band),
            ("p95", band["p95"], method_band),
            ("high_production", high_production, method_scenario),
            ("low_production", low_production, method_scenario),
            ("warm", base_value, method_flat),
            ("cold", base_value, method_flat),
        ):
            # Two bases, same band. `Supply` is DRY gas, because the
            # balance is a physical identity and marketed production still
            # carries the NGLs that are extracted before the gas reaches a
            # pipeline. `SupplyMarketed` ships the raw STEO projection
            # alongside it, because that is what the source publishes and a
            # consumer may want it. The revision-error band is a fraction of
            # base, so it scales with the level and needs no rework.
            for component, scaled, basis in (
                ("Supply", value * fetch.DRY_FACTOR,
                 f"; dry gas = marketed x DRY_FACTOR {fetch.DRY_FACTOR}"),
                ("SupplyMarketed", value, "; marketed (wet) gas, as STEO publishes it"),
            ):
                rows.append({
                    "component": component,
                    "period": period,
                    "period_type": period_type,
                    "scenario": scenario,
                    "value": scaled,
                    "node": "permian",
                    "issued_at": issued_at,
                    "source_vintage": as_of,
                    "method": method + basis,
                })

    return pd.DataFrame(rows, columns=list(contract.CORE_COLUMNS))


def _main() -> None:
    parser = argparse.ArgumentParser(description="Write the Supply forecast as a contract CSV.")
    parser.add_argument("--out", required=True, help="Output path for the forecast CSV.")
    parser.add_argument(
        "--today", default=None,
        help="Override today's date (YYYY-MM-DD), mainly for testing.",
    )
    args = parser.parse_args()

    today = date.fromisoformat(args.today) if args.today else date.today()
    frame = forecast(today)
    contract.write_forecast(frame, Path(args.out))
    print(f"Wrote {len(frame)} rows to {args.out}")


if __name__ == "__main__":
    _main()
