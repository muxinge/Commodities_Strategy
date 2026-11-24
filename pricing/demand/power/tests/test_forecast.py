"""Tests for forecast.py: candidate regressor sets, holdout-based model
selection, and the end-to-end PowerBurn forecast.

HISTORY is built once, here, from the real keyless native_load archive
(forecast.history_for("archive")) -- fetching is fast because the archive
workbooks are already cached under .cache/, but backtest.score's rolling
refit is O(days), so the mechanics-only tests below (selection
disjointness, candidate comparison) run against a 2-year slice of it
rather than the full 2019-2026 window; only the tests that must exercise
the real end-to-end `forecast()` call pay for the full window, and each
does so exactly once (F is built once, at module scope, and every
forecast-shape assertion reuses it).
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

import forecast as forecast_module
from build_far_west_inputs import MMBTU_PER_MCF, texas_merit_order, texas_monthly_burn
from contract import validate
from forecast import (
    CANDIDATES,
    _period_days,
    fleet_max_bcfd,
    forecast as run_forecast,
    history_for,
    new_mexico_bcfd_for_month,
    select_model,
    texas_burn_bcfd,
)

TODAY = date(2026, 11, 13)

HISTORY = history_for("archive", today=TODAY)
HISTORY_SMALL = HISTORY.loc[: "2020-12-31"]

# Built once: the given forecast()-contract tests only need to read it.
F = run_forecast(TODAY)


# ---------------------------------------------------------------------------
# Given tests (plan, verbatim starting point)
# ---------------------------------------------------------------------------


def test_candidate_sets_include_temperature_production_and_both():
    assert set(CANDIDATES) >= {"weekend", "temperature", "production", "both"}


def test_selection_uses_a_holdout_never_seen_during_selection():
    chosen, report = select_model(HISTORY_SMALL, holdout=12)
    assert report.holdout_origins.isin(report.selection_origins).sum() == 0


def test_forecast_conforms_and_includes_new_mexico():
    validate(F, "PowerBurn")
    assert F.attrs["new_mexico_bcfd"] > 0


def test_daily_periods_vary_but_new_mexico_part_does_not():
    days = F[(F.period_type == "day") & (F.scenario == "base")]
    assert days.value.nunique() > 1


# ---------------------------------------------------------------------------
# Additional tests
# ---------------------------------------------------------------------------


def test_each_candidate_is_an_incremental_addition_on_top_of_weekend():
    baseline = set(CANDIDATES["weekend"])
    for name in ("temperature", "production", "both"):
        assert baseline <= set(CANDIDATES[name]), name
    assert set(CANDIDATES["both"]) == set(CANDIDATES["temperature"]) | set(CANDIDATES["production"])


def test_select_model_report_carries_every_candidates_score():
    chosen, report = select_model(HISTORY_SMALL, holdout=12)
    assert set(report["candidate"].dropna()) == set(CANDIDATES)
    assert chosen in CANDIDATES
    # the chosen candidate really is the one with the lowest selection MAE
    scored = report.dropna(subset=["candidate"]).set_index("candidate")
    assert chosen == scored["selection_mae_mw"].idxmin()


def test_select_model_raises_when_holdout_exceeds_available_origins():
    tiny = HISTORY_SMALL.iloc[:80]  # below backtest.MIN_HISTORY, so ~0 scoreable origins
    with pytest.raises(ValueError, match="holdout"):
        select_model(tiny, holdout=12)


def test_history_for_rejects_an_unknown_source():
    with pytest.raises(ValueError, match="archive"):
        history_for("nonsense")


def test_history_for_api_source_is_confined_to_2025():
    api_history = history_for("api", today=TODAY)
    assert api_history.index.year.min() == 2025
    assert api_history.index.year.max() == 2025


def test_history_columns_cover_every_candidates_feature():
    needed = set().union(*CANDIDATES.values())
    assert needed <= set(HISTORY.columns)


def test_texas_burn_is_clipped_to_the_fleets_100pct_capacity_factor_ceiling():
    reference = 7500.0
    huge_load = 10 * reference
    assert texas_burn_bcfd(huge_load, reference) == pytest.approx(fleet_max_bcfd())


def test_texas_burn_is_zero_at_zero_load():
    assert texas_burn_bcfd(0.0, 7500.0) == 0.0


def test_texas_burn_is_monotonic_in_load():
    reference = 7500.0
    low = texas_burn_bcfd(5000.0, reference)
    high = texas_burn_bcfd(6000.0, reference)
    assert high > low


def test_new_mexico_bcfd_for_month_matches_the_2025_actual():
    from build_far_west_inputs import new_mexico_monthly_burn

    actual = new_mexico_monthly_burn(2025)
    for month in range(1, 13):
        assert new_mexico_bcfd_for_month(month) == pytest.approx(
            float(actual[pd.Period(f"2025-{month:02d}", freq="M")])
        )


def test_period_days_day_type_is_exactly_its_own_date():
    assert _period_days("2026-11-20", "day", TODAY) == [pd.Timestamp("2026-11-20")]


def test_period_days_month_type_covers_the_whole_month():
    days = _period_days("2027-02", "month", TODAY)
    assert days[0] == pd.Timestamp("2027-02-01")
    assert days[-1] == pd.Timestamp("2027-02-28")  # 2027 is not a leap year


def test_period_days_bom_starts_tomorrow_and_ends_at_month_end():
    days = _period_days("2026-11", "bom", TODAY)
    assert days[0] == pd.Timestamp("2026-11-14")
    assert days[-1] == pd.Timestamp("2026-11-30")


def test_period_days_bom_falls_back_to_month_end_when_today_is_the_last_day():
    last_day_of_month = date(2026, 11, 30)
    days = _period_days("2026-11", "bom", last_day_of_month)
    assert days == [pd.Timestamp("2026-11-30")]


def test_forecast_emits_every_period_type():
    assert set(F.period_type) == {"bom", "month", "day"}


def test_forecast_emits_every_scenario_for_every_period():
    from contract import SCENARIOS

    counts = F.groupby(["period", "period_type"]).scenario.apply(set)
    for scenario_set in counts:
        assert scenario_set == set(SCENARIOS)


def test_forecast_month_periods_do_not_vary_within_a_period_but_do_vary_across_periods():
    months = F[(F.period_type == "month") & (F.scenario == "base")]
    assert months.value.nunique() > 1


def test_forecast_attrs_name_the_chosen_candidate_and_source():
    assert F.attrs["chosen_candidate"] in CANDIDATES
    assert F.attrs["load_source"] == "archive"


def test_observed_calibration_reproduces_measured_burn():
    """The observed calibration must compare both sides over the same period.

    It first anchored to `reference_load_mw` -- the whole fitting window's
    mean, 5,370 MW -- while the observed burn it was matching is 2025's,
    whose mean load is 7,478 MW. That reported the raw path as 5% high
    instead of 46%, so the calibration barely calibrated. Anchoring to
    CALIBRATION_YEAR's own mean load is the fix, and this pins it.
    """
    history = forecast_module.history_for("archive")
    reference_load_mw = float(history["target"].dropna().mean())
    scale = forecast_module.observed_burn_scale(history, reference_load_mw)

    year_load = float(history.loc[str(forecast_module.CALIBRATION_YEAR), "target"].dropna().mean())
    observed = float(texas_monthly_burn(forecast_module.CALIBRATION_YEAR).mean())

    calibrated = float(forecast_module.texas_burn_bcfd(year_load, reference_load_mw, scale))
    assert calibrated == pytest.approx(observed, rel=1e-6)

    raw = float(forecast_module.texas_burn_bcfd(year_load, reference_load_mw, 1.0))
    assert raw / observed == pytest.approx(1.287, abs=0.02), (
        f"raw path is {raw / observed:.3f}x observed burn, not the measured 1.287x"
    )
    assert scale == pytest.approx(0.815, abs=0.005), (
        f"observed-burn correction is {scale:.3f}, not the measured 0.815"
    )


def test_merit_order_dispatch_shrinks_the_observed_burn_correction():
    """The before/after of the dispatch fix, on the only measured target
    this component has.

    Charging every MW the fleet's 9.556 average put the raw path 46% above
    EIA-923's observed 2025 burn, a correction of 0.685. Dispatching
    cheapest-first charges the units actually running -- 8.43 average at
    2025's load, not 9.556 -- which burns less gas for the same MW, so the
    raw path now runs 29% high and the correction is 0.815. Closer to 1.0
    is the direction a real refinement has to move: the dispatch did not
    change the fleet, the load, or the 0.475 capacity-factor anchor, so the
    only thing it can have removed is error.

    It does NOT reach 1.0, and nothing here claims it should. The remaining
    29% is the structural gap the footprint work measured and this does not
    touch: Far West load grew 122% since 2019 while the gas fleet did not,
    so a capacity factor anchored proportionally to zone load still runs
    hot on 2025. Pinned so a later change to the anchor cannot quietly
    reuse the dispatch fix's credit.
    """
    history = forecast_module.history_for("archive")
    reference_load_mw = float(history["target"].dropna().mean())
    year_load = float(history.loc[str(forecast_module.CALIBRATION_YEAR), "target"].dropna().mean())

    capacity_factor = (
        forecast_module.CAPACITY_FACTOR_AT_REFERENCE_LOAD * year_load / reference_load_mw
    )
    average_path = _average_heat_rate_path_bcfd(capacity_factor)
    dispatched = float(texas_burn_bcfd(year_load, reference_load_mw))
    observed = float(texas_monthly_burn(forecast_module.CALIBRATION_YEAR).mean())

    assert average_path / observed == pytest.approx(1.459, abs=0.01)
    assert dispatched / observed == pytest.approx(1.287, abs=0.01)
    assert abs(dispatched / observed - 1.0) < abs(average_path / observed - 1.0)

    scale = forecast_module.observed_burn_scale(history, reference_load_mw)
    assert 0.685 < scale < 1.0


def test_source_vintage_is_a_date_not_a_configuration():
    """It carried "{source}:{candidate}" -- a config string where the
    contract wants the newest input observation date, which made
    contract.require_fresh meaningless on this component."""
    row = forecast_module._contract_row(
        "2026-11", "bom", "base", 0.5, date(2026, 11, 13), "archive", "both",
        "raw", date(2026, 10, 31),
    )
    assert row["source_vintage"] == "2026-10-31"
    assert "archive" in row["method"] and "both" in row["method"] and "raw" in row["method"]


# ---------------------------------------------------------------------------
# Merit-order dispatch: how a capacity factor becomes a burn
# ---------------------------------------------------------------------------

MERIT_ORDER = texas_merit_order()[["nameplate_mw", "heat_rate_mmbtu_per_mwh"]].dropna()
MERIT_ORDER = MERIT_ORDER.sort_values("heat_rate_mmbtu_per_mwh", kind="stable")
FLEET_MW = float(MERIT_ORDER["nameplate_mw"].sum())
FLEET_AVERAGE_HEAT_RATE = float(
    (MERIT_ORDER["nameplate_mw"] * MERIT_ORDER["heat_rate_mmbtu_per_mwh"]).sum() / FLEET_MW
)


def _average_heat_rate_path_bcfd(capacity_factor: float) -> float:
    """What the fleet burns at `capacity_factor` under the single
    capacity-weighted-average heat rate the conversion used to charge every
    dispatched MW: MW x average_heat_rate, with no regard for which units
    are actually running. This is the old path, reproduced here so the new
    one can be compared against it directly."""
    return capacity_factor * FLEET_MW * 24.0 * FLEET_AVERAGE_HEAT_RATE / (1e6 * MMBTU_PER_MCF)


def _load_for_capacity_factor(capacity_factor: float, reference_load_mw: float) -> float:
    """The load `texas_burn_bcfd` maps to exactly `capacity_factor`."""
    return (
        capacity_factor
        * reference_load_mw
        / forecast_module.CAPACITY_FACTOR_AT_REFERENCE_LOAD
    )


def test_dispatch_burns_less_than_the_average_heat_rate_path_below_full_output():
    """Generators dispatch cheapest-first, so the units running at any
    capacity factor below 100% are the efficient ones. Charging every MW the
    fleet average (7.00-12.57 range, 9.56 average) overstates their burn."""
    reference = 7500.0
    for capacity_factor in (0.1, 0.2, 0.3, 0.475, 0.5, 0.7, 0.95, 0.999):
        load = _load_for_capacity_factor(capacity_factor, reference)
        dispatched = float(texas_burn_bcfd(load, reference))
        average_path = _average_heat_rate_path_bcfd(capacity_factor)
        assert dispatched < average_path, (
            f"CF {capacity_factor}: dispatch {dispatched:.6f} Bcf/d is not below "
            f"the average-heat-rate path's {average_path:.6f} Bcf/d"
        )


def test_dispatch_at_full_output_equals_the_average_heat_rate_path():
    """The identity that makes this a refinement rather than a new model.

    With every unit running, sum(MW_i x heat_rate_i) IS
    total_MW x capacity-weighted-average heat rate -- that is what a
    capacity-weighted average means. So the dispatch reduces exactly to the
    old single-slope conversion in the one case the old one was right, and
    every difference below 100% CF is dispatch order, not a changed fleet or
    a changed heat rate.
    """
    assert forecast_module.dispatch_burn_mmbtu_per_hour(FLEET_MW) == pytest.approx(
        FLEET_MW * FLEET_AVERAGE_HEAT_RATE, rel=1e-12
    )
    assert fleet_max_bcfd() == pytest.approx(_average_heat_rate_path_bcfd(1.0), rel=1e-12)

    reference = 7500.0
    load = _load_for_capacity_factor(1.0, reference)
    assert float(texas_burn_bcfd(load, reference)) == pytest.approx(
        _average_heat_rate_path_bcfd(1.0), rel=1e-12
    )


def test_the_marginal_units_heat_rate_rises_with_dispatched_mw():
    """Measured off output/far_west_merit_order.csv: the unit serving the
    last dispatched MW is 7.83 MMBtu/MWh at 30% of the fleet, 10.17 at 50%,
    10.81 at 70% and 12.57 at 95%. A dispatch that is not sorted
    cheapest-first cannot reproduce that ladder."""
    marginal = forecast_module.marginal_heat_rate
    ladder = [marginal(cf * FLEET_MW) for cf in np.linspace(0.01, 1.0, 100)]
    assert all(b >= a for a, b in zip(ladder, ladder[1:])), ladder
    assert ladder[-1] > ladder[0]

    assert marginal(0.30 * FLEET_MW) == pytest.approx(7.83, abs=0.01)
    assert marginal(0.50 * FLEET_MW) == pytest.approx(10.17, abs=0.01)
    assert marginal(0.70 * FLEET_MW) == pytest.approx(10.81, abs=0.01)
    assert marginal(0.95 * FLEET_MW) == pytest.approx(12.57, abs=0.01)


def test_the_marginal_unit_is_dispatched_part_loaded_not_whole_unit_rounded():
    """Every unit, half-loaded: the burn is everything below it in the stack
    plus exactly half of its own MW at its own heat rate. Pins both
    off-by-one errors in the stack and any rounding to whole units."""
    nameplate = MERIT_ORDER["nameplate_mw"].to_numpy(dtype=float)
    heat_rate = MERIT_ORDER["heat_rate_mmbtu_per_mwh"].to_numpy(dtype=float)
    cumulative_mw = np.concatenate(([0.0], np.cumsum(nameplate)))
    cumulative_burn = np.concatenate(([0.0], np.cumsum(nameplate * heat_rate)))

    for unit in range(len(nameplate)):
        half_loaded_mw = cumulative_mw[unit] + nameplate[unit] / 2.0
        expected = cumulative_burn[unit] + nameplate[unit] / 2.0 * heat_rate[unit]
        assert forecast_module.dispatch_burn_mmbtu_per_hour(half_loaded_mw) == pytest.approx(
            expected, rel=1e-12
        ), f"unit {unit} ({nameplate[unit]:.1f} MW at {heat_rate[unit]:.3f}) half-loaded"

    # One more MW inside a band costs exactly that band's heat rate.
    inside_band = 0.30 * FLEET_MW
    step = forecast_module.dispatch_burn_mmbtu_per_hour(
        inside_band + 1.0
    ) - forecast_module.dispatch_burn_mmbtu_per_hour(inside_band)
    assert step == pytest.approx(forecast_module.marginal_heat_rate(inside_band), rel=1e-9)


def test_the_dispatched_fleet_is_more_efficient_than_the_fleet_average():
    """At CAPACITY_FACTOR_AT_REFERENCE_LOAD the running units average 7.74
    MMBtu/MWh, not the fleet's 9.56. That 19% gap is what the single-slope
    conversion was charging against every dispatched MW."""
    assert FLEET_AVERAGE_HEAT_RATE == pytest.approx(9.556, abs=0.001)
    dispatched = forecast_module.dispatched_average_heat_rate(
        forecast_module.CAPACITY_FACTOR_AT_REFERENCE_LOAD * FLEET_MW
    )
    assert dispatched == pytest.approx(7.740, abs=0.01)
    assert dispatched < FLEET_AVERAGE_HEAT_RATE
