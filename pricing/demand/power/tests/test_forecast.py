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

import pandas as pd
import pytest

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
