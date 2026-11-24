"""The pricing bridge: the risk model's forecast now comes from pricing/.

These tests bind the LIVE package, trading/waha_spread_system/src. The stale
parallel copies that used to sit at trading/src and trading/src_manual_backup are
archived under trading/_archive/, so `src` no longer resolves to one of them; the
path order below plus test_the_tests_read_the_live_package keep this file pointed
at the live one instead of silently passing against a backup.
"""

import inspect
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = REPO_ROOT / "trading" / "waha_spread_system"
# trading/ is APPENDED, never inserted. It used to contain a stale src/ package that
# prepending would have let `from src import ...` resolve to; that copy is archived
# under trading/_archive/ now, so this is defence in depth.
for entry in (str(REPO_ROOT), str(REPO_ROOT / "trading")):
    if entry not in sys.path:
        sys.path.append(entry)
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from pricing import contract  # noqa: E402

import pricing_bridge  # noqa: E402
from pricing_bridge import (PricingCoverageError, StaleBacktestError,  # noqa: E402
                            backtest_metrics, basis_level, forecast_source_label,
                            load_pricing_forecast, load_pricing_nowcast,
                            measured_error_stats, nowcast_from_compare,
                            nowcast_periods, pricing_periods,
                            published_nowcast_history, spread_forecast,
                            stress_scenarios_from_measured_error,
                            stress_scenarios_from_pricing,
                            verify_published_nowcast)

from src import step00_settings as S  # noqa: E402
from src import step03_pricing_model as step03  # noqa: E402
from src import step04_trading_signals as step04  # noqa: E402
from src import step05_risk_model as step05  # noqa: E402

# The columns steps 05-08 actually read out of the 45 in signals.csv. Every one of
# these must exist AND be populated, or the risk model breaks on a hole.
SIGNALS_COLUMNS_REQUIRED_BY_RISK = [
    "base_filters_pass", "candidate", "cost_method", "decision_time", "direction",
    "far_contract_id", "far_delivery_month", "filter_reasons", "forecast_date",
    "forecast_spread_usd_per_mmbtu", "latest_exit_date", "liquidity_status",
    "n_spread_error_observations", "near_contract_id", "near_delivery_month",
    "net_benefit_usd_per_mmbtu", "projected_change_usd_per_mmbtu",
    "recommendation_id", "round_trip_cost_usd_per_mmbtu", "signal_score", "source",
    "spread_rmse_usd_per_mmbtu", "spread_usd_per_mmbtu", "target_date",
]

_RUN_CACHE: dict = {}


def _pipeline_state() -> dict:
    """Run step02 -> step05 once and reuse it; a real run, not a stub."""
    if "state" not in _RUN_CACHE:
        from src import step02_load_and_check_data as step02
        state = step02.main()
        state = step03.main(state)
        state = step04.main(state)
        _RUN_CACHE["state"] = step05.main(state)
    return _RUN_CACHE["state"]


def build_signals_from_pricing() -> pd.DataFrame:
    """The signals table steps 05-08 consume, built from the pricing forecast."""
    return _pipeline_state()["signals"]


def test_the_tests_read_the_live_package():
    """A pass against trading/src or src_manual_backup would prove nothing."""
    for module in (S, step03, step04, step05):
        assert Path(module.__file__).resolve().parent == PACKAGE_ROOT / "src"
    assert Path(pricing_bridge.__file__).resolve() == REPO_ROOT / "trading" / "pricing_bridge.py"


def test_the_bridge_reads_the_pricing_contract_not_a_fixture():
    """The fixture used `series` with HenryHub/WahaBasis/WahaOutright and
    carried `unit` and `synthetic` columns. The live contract uses
    `component` with WahaNetback/WahaNetbackBasis and has neither. The
    bridge reads the live contract."""
    frame = load_pricing_forecast("waha_netback")
    assert set(frame.scenario) == set(contract.SCENARIOS)
    assert len(frame) == 9 * frame.delivery_month.nunique()


def test_the_bridge_reads_the_competing_model_through_the_same_door():
    """waha_price is the other live component. Same contract, same shape."""
    frame = load_pricing_forecast("waha_price")
    assert set(frame.scenario) == set(contract.SCENARIOS)
    assert len(frame) == 9 * frame.delivery_month.nunique()
    assert frame["basis_usd_per_mmbtu"].notna().all()
    assert frame["outright_usd_per_mmbtu"].notna().all()


def test_the_bridge_refuses_the_retired_fixture_schema():
    """pricing/pricing-output-fixture/ used `series`, `unit` and `synthetic` and
    carried a HenryHub series we no longer emit. Asking for it must fail loudly
    rather than quietly return the fixture's shape."""
    with pytest.raises(ValueError):
        load_pricing_forecast("pricing-output-fixture")


def test_all_nine_scenarios_survive_the_join():
    """Review Focus 4: nine in, nine out, none dropped or doubled."""
    rows = stress_scenarios_from_pricing("2026-12", "2027-01")
    assert len(rows) == 9
    assert rows.scenario_name.nunique() == 9
    assert set(rows.scenario_name) == set(contract.SCENARIOS)


def test_the_stress_table_keeps_the_schema_the_risk_model_validates():
    """step05.validate_scenarios reads three named fields; scenario_variants reads
    scenario_name and basis_for_numbers. The pricing-derived table is a drop-in."""
    rows = stress_scenarios_from_pricing("2026-12", "2027-01")
    expected = ["scenario_name", "near_month_shock_usd_per_mmbtu",
                "far_month_shock_usd_per_mmbtu", "exit_cost_multiplier",
                "basis_for_numbers", "source"]
    assert list(rows.columns) == expected
    assert step05.validate_scenarios({"stress_scenarios": rows}, 1.0) == ""


def test_a_stress_row_is_the_scenario_minus_base():
    """The shock the risk model wants IS our scenario deviation. base is
    therefore a zero shock, and that row proves the arithmetic."""
    rows = stress_scenarios_from_pricing("2026-12", "2027-01").set_index("scenario_name")
    assert rows.at["base", "near_month_shock_usd_per_mmbtu"] == pytest.approx(0.0, abs=1e-9)
    assert rows.at["base", "far_month_shock_usd_per_mmbtu"] == pytest.approx(0.0, abs=1e-9)


def test_the_shocks_are_the_published_scenario_deviations_not_a_chosen_number():
    """Derived, never typed: recompute one shock straight off the contract CSV."""
    published = load_pricing_forecast("waha_netback").set_index(["delivery_month", "scenario"])
    rows = stress_scenarios_from_pricing("2026-12", "2027-01").set_index("scenario_name")
    for scenario in contract.SCENARIOS:
        near = (published.at[("2026-12", scenario), "basis_usd_per_mmbtu"]
                - published.at[("2026-12", "base"), "basis_usd_per_mmbtu"])
        far = (published.at[("2027-01", scenario), "basis_usd_per_mmbtu"]
               - published.at[("2027-01", "base"), "basis_usd_per_mmbtu"])
        assert rows.at[scenario, "near_month_shock_usd_per_mmbtu"] == pytest.approx(near)
        assert rows.at[scenario, "far_month_shock_usd_per_mmbtu"] == pytest.approx(far)


def test_the_shocks_are_in_dollars_per_mmbtu_not_per_contract():
    """Review Focus 1. A shock multiplied by 2,500 would show up as a
    plausible-looking number and be wrong by the contract size."""
    rows = stress_scenarios_from_pricing("2026-12", "2027-01")
    assert rows[["near_month_shock_usd_per_mmbtu",
                 "far_month_shock_usd_per_mmbtu"]].abs().max().max() < 5.0


def test_the_provenance_says_which_model_and_which_run():
    rows = stress_scenarios_from_pricing("2026-12", "2027-01")
    assert rows.basis_for_numbers.str.contains("waha_netback").all()
    assert not rows.basis_for_numbers.str.contains("fictional").any()


def test_the_provenance_is_neither_synthetic_nor_a_real_vendor():
    """A forecast our model produced over synthetic market prices is neither
    SYNTHETIC nor a vendor print. Reusing either label is the lie this guards."""
    label = forecast_source_label("waha_netback")
    assert "PRICING MODEL" in label
    assert "waha_netback" in label
    assert "SYNTHETIC" not in label.upper()
    for vendor in ("IFERC", "NYMEX", "PLATTS", "ARGUS", "ICE", "CME", "NGTXOASI"):
        assert vendor not in label.upper()
    rows = stress_scenarios_from_pricing("2026-12", "2027-01")
    assert (rows["source"] == label).all()


def test_the_bridge_refuses_a_delivery_month_the_pricing_model_never_published():
    """The forward fan stops at 2027-05 and the nowcast history at 2025-04. A month
    in neither has no forecast and must raise, not silently borrow another month."""
    assert "2027-06" not in pricing_periods("waha_netback")
    assert "2027-06" not in nowcast_periods("waha_netback")
    with pytest.raises(PricingCoverageError):
        spread_forecast("2027-06", "2027-07", "waha_netback")


def test_no_number_is_substituted_across_years():
    """RULING 2. The forward fan and the traded contracts do not intersect at all,
    and an earlier version matched 2024-12 to 2026-12 as a 'calendar-month
    stand-in'. That is a label collision, not a forecast. A month resolves only to
    ITSELF, and 2025-12 -- in neither the fan nor the history -- resolves to nothing."""
    import pricing_bridge as bridge_module
    traded = ["2024-06", "2024-07", "2024-12", "2025-01",
              "2025-06", "2025-07", "2025-12", "2026-01"]
    assert set(traded).isdisjoint(pricing_periods("waha_netback"))
    for month in traded:
        if not bridge_module.has_coverage(month, "waha_netback"):
            continue
        period, _, _ = bridge_module.resolve_delivery_month(month, "waha_netback")
        assert period == month, f"{month} was resolved to {period}"
    assert not bridge_module.has_coverage("2025-12", "waha_netback")
    assert not bridge_module.has_coverage("2026-01", "waha_netback")


def test_four_of_the_eight_traded_contracts_get_a_real_forecast():
    """The nowcast history genuinely overlaps 2024-06, 2024-07, 2024-12 and 2025-01,
    which is both declared candidate pairs. The other four get nothing."""
    import pricing_bridge as bridge_module
    covered = [month for month in ("2024-06", "2024-07", "2024-12", "2025-01",
                                   "2025-06", "2025-07", "2025-12", "2026-01")
               if bridge_module.has_coverage(month, "waha_netback")]
    assert covered == ["2024-06", "2024-07", "2024-12", "2025-01"]


def test_a_historical_month_is_a_nowcast_and_says_so():
    """It is priced from its own month's realised quantities and realised Gulf
    Coast settle, so it is optimistic relative to a real forecast."""
    import pricing_bridge as bridge_module
    level, match, kind = basis_level("2024-12", "waha_netback")
    assert kind == bridge_module.NOWCAST
    assert "realised" in match
    assert np.isfinite(level)
    forecast = spread_forecast("2024-12", "2025-01", "waha_netback")
    assert forecast["pricing_kind"] == bridge_module.NOWCAST
    assert "NOWCAST" in forecast["uncertainty_caveat"].upper()
    assert "nowcast" in forecast["forecast_source"]


def test_the_nowcast_basis_is_the_outright_less_henry_hub():
    """The WAH contract settles on Waha minus Henry Hub, so the nowcast outright has
    to have the same hub subtracted that the pricing side subtracts."""
    frame = load_pricing_nowcast("waha_netback").set_index("delivery_month")
    row = frame.loc["2024-12"]
    assert row["basis_usd_per_mmbtu"] == pytest.approx(
        row["outright_usd_per_mmbtu"] - row["henry_hub_usd_per_mmbtu"])
    assert row["henry_hub_usd_per_mmbtu"] > 0


def test_the_published_nowcast_history_matches_the_live_compare_function():
    """RULING 2 names compare.netback_history(). The bridge reads backtest.csv,
    which is that function's published output, because the live one refits a spread
    and re-solves an LP per month and is far too slow for a pipeline run. If the
    two ever disagree, backtest.csv is stale and this guard is the only thing that
    would notice.

    ROUND-2 FINDING 4: the guard used to check 4 of the 39 months and only the
    `predicted` column, so a stale `realised` value, or a wrong prediction in any
    of the 35 unchecked months, passed. It now compares EVERY month and BOTH
    columns, and refuses a month set that does not match."""
    report = verify_published_nowcast("waha_netback")
    assert report["n_months_compared"] == report["n_months_published"]
    assert report["n_months_published"] >= 39
    assert report["columns_compared"] == ("predicted", "realised")
    assert report["max_predicted_difference"] < 1e-6
    assert report["max_realised_difference"] < 1e-6


@pytest.mark.parametrize("column", ["predicted", "realised"])
def test_the_guard_catches_a_stale_backtest_file(column):
    """Perturb one value in a copy of the published artefact and the guard must
    refuse it. Before the fix a changed `realised` was invisible."""
    published = published_nowcast_history("waha_netback").copy()
    published.loc[published.index[-1], column] += 0.5
    with pytest.raises(StaleBacktestError) as refusal:
        verify_published_nowcast("waha_netback", published=published)
    assert column in str(refusal.value)


def test_the_guard_catches_a_truncated_backtest_file():
    """Comparing only the shared months would let a truncated file pass."""
    published = published_nowcast_history("waha_netback").iloc[:-3].copy()
    with pytest.raises(StaleBacktestError) as refusal:
        verify_published_nowcast("waha_netback", published=published)
    assert "month" in str(refusal.value).lower()


def test_a_forward_month_cannot_be_spread_against_a_nowcast_month():
    """One is a scenario of the future, the other a reconstruction of the past.
    Their difference is not a forecast of anything."""
    with pytest.raises(PricingCoverageError):
        spread_forecast("2026-12", "2025-01", "waha_netback")


def test_the_spread_forecast_is_the_two_published_basis_levels():
    """A calendar spread on a basis contract is the difference of the two
    published basis levels; nothing here is refitted on the trading side."""
    published = load_pricing_forecast("waha_netback").set_index(["delivery_month", "scenario"])
    forecast = spread_forecast("2026-12", "2027-01", "waha_netback")
    expected = (published.at[("2026-12", "base"), "basis_usd_per_mmbtu"]
                - published.at[("2027-01", "base"), "basis_usd_per_mmbtu"])
    assert forecast["forecast_spread_usd_per_mmbtu"] == pytest.approx(expected)
    assert forecast["near_forecast_usd_per_mmbtu"] == pytest.approx(
        published.at[("2026-12", "base"), "basis_usd_per_mmbtu"])


def test_the_measured_error_stats_reproduce_the_components_own_metrics():
    """Derived from the published nowcast history, never typed. The level figures
    must reproduce metrics.json exactly, or the bridge is reading a different file
    from the one the component scored itself on."""
    stats = measured_error_stats("waha_netback")
    published = backtest_metrics("waha_netback")
    assert stats["n_months"] == published["n"]
    assert stats["level_rmse_usd_per_mmbtu"] == pytest.approx(published["rmse"])
    assert stats["level_mae_usd_per_mmbtu"] == pytest.approx(published["mae"])
    assert stats["level_max_abs_usd_per_mmbtu"] == pytest.approx(published["max_abs"])
    # The SPREAD error is the one a calendar spread runs, and it barely cancels:
    # successive monthly errors are only weakly correlated.
    assert stats["n_adjacent_pairs"] == stats["n_months"] - 1
    assert stats["spread_rmse_usd_per_mmbtu"] > 0.5 * stats["level_rmse_usd_per_mmbtu"]


def test_the_stress_set_is_adverse_and_two_sided():
    """RULING 1. The forecast fan made a useless stress set: 5 of its 9 scenarios
    are exactly zero in every month and the other 4 are one-sided negative, so a
    short calendar spread gained in all of them. A stress set must hurt a position
    in EITHER direction."""
    rows = stress_scenarios_from_measured_error("waha_netback")
    spread_shocks = (rows["near_month_shock_usd_per_mmbtu"]
                     - rows["far_month_shock_usd_per_mmbtu"])
    assert spread_shocks.max() > 0, "nothing in the set widens the spread"
    assert spread_shocks.min() < 0, "nothing in the set narrows the spread"
    # legs moving together, which cancels price on a spread and leaves the cost
    together = rows[(rows["near_month_shock_usd_per_mmbtu"] != 0)
                    & (rows["near_month_shock_usd_per_mmbtu"]
                       == rows["far_month_shock_usd_per_mmbtu"])]
    assert not together.empty
    # legs moving oppositely, which is where a calendar spread loses money
    opposite = rows[(rows["near_month_shock_usd_per_mmbtu"]
                     * rows["far_month_shock_usd_per_mmbtu"]) < 0]
    assert not opposite.empty
    # and one leg alone
    alone = rows[(rows["near_month_shock_usd_per_mmbtu"] == 0)
                 ^ (rows["far_month_shock_usd_per_mmbtu"] == 0)]
    assert not alone.empty


def test_the_stress_set_is_not_the_fan():
    """The two must be different objects, or RULING 1 has been undone. Measured on
    the fan: at most 4 of 9 rows carry any shock at all and none widens the spread."""
    measured = stress_scenarios_from_measured_error("waha_netback")
    fan = stress_scenarios_from_pricing("2026-12", "2027-01", "waha_netback")
    fan_spread = (fan["near_month_shock_usd_per_mmbtu"]
                  - fan["far_month_shock_usd_per_mmbtu"])
    assert fan_spread.max() <= 0, "the fan is no longer one-sided; re-read RULING 1"
    assert int((fan[["near_month_shock_usd_per_mmbtu",
                     "far_month_shock_usd_per_mmbtu"]].abs().sum(axis=1) == 0).sum()) >= 5
    measured_spread = (measured["near_month_shock_usd_per_mmbtu"]
                       - measured["far_month_shock_usd_per_mmbtu"])
    assert measured_spread.abs().max() > fan_spread.abs().max()


def test_the_stress_shocks_are_the_measured_error_not_a_chosen_number():
    """Derived: recompute the magnitudes straight off the published history."""
    stats = measured_error_stats("waha_netback")
    rows = stress_scenarios_from_measured_error("waha_netback").set_index("scenario_name")
    assert rows.at["base", "near_month_shock_usd_per_mmbtu"] == pytest.approx(0.0)
    assert rows.at["base", "far_month_shock_usd_per_mmbtu"] == pytest.approx(0.0)
    assert rows.at["near_month_weaker_1rmse", "near_month_shock_usd_per_mmbtu"] == pytest.approx(
        -stats["level_rmse_usd_per_mmbtu"])
    assert rows.at["parallel_weaker_max_error", "far_month_shock_usd_per_mmbtu"] == pytest.approx(
        -stats["level_max_abs_usd_per_mmbtu"])
    widest = (rows.at["spread_widens_max_error", "near_month_shock_usd_per_mmbtu"]
              - rows.at["spread_widens_max_error", "far_month_shock_usd_per_mmbtu"])
    assert widest == pytest.approx(stats["spread_max_abs_usd_per_mmbtu"])
    assert rows["basis_for_numbers"].str.contains("measured").any()
    assert rows["basis_for_numbers"].str.contains("backtest.csv").all()


def test_the_liquidation_cost_stress_survives_and_is_labelled_an_assumption():
    """The pricing model says nothing about liquidation cost, so losing the whole
    dimension was a real loss. It is back, it is adverse, and its rows say they are
    an assumption rather than a measurement."""
    rows = stress_scenarios_from_measured_error("waha_netback").set_index("scenario_name")
    stressed = rows[rows["exit_cost_multiplier"] > 1.0]
    assert not stressed.empty
    assert stressed["exit_cost_multiplier"].eq(3.0).all()
    assert stressed["basis_for_numbers"].str.contains("ASSUMPTION").all()


def _minimal_state(direction: int, stress: pd.DataFrame) -> tuple[dict, dict]:
    """A two-contract book, so the loss formula can be exercised without a full run."""
    contracts = pd.DataFrame([
        {"contract_id": "NEAR", "product": S.TRADED_PRODUCT, "delivery_month": "2024-12",
         "multiplier_mmbtu": S.CONTRACT_MULTIPLIER_MMBTU},
        {"contract_id": "FAR", "product": S.TRADED_PRODUCT, "delivery_month": "2025-01",
         "multiplier_mmbtu": S.CONTRACT_MULTIPLIER_MMBTU}])
    state = {"contracts": contracts, "stress_scenarios": stress}
    signal = {"near_contract_id": "NEAR", "far_contract_id": "FAR", "direction": direction,
              "round_trip_cost_usd_per_mmbtu": S.ROUND_TRIP_COST_USD_PER_MMBTU}
    return state, signal


def _worst_loss_by_scenario(direction: int, stress: pd.DataFrame) -> pd.Series:
    """Loss per spread unit under each stress row, using the production formula."""
    from src import step01_helpers as H
    losses = {}
    for scenario in stress.to_dict("records"):
        losses[scenario["scenario_name"]] = H.stress_loss_per_unit_usd(
            direction, float(scenario["near_month_shock_usd_per_mmbtu"]),
            float(scenario["far_month_shock_usd_per_mmbtu"]),
            S.ROUND_TRIP_COST_USD_PER_MMBTU * float(scenario["exit_cost_multiplier"]),
            float(S.CONTRACT_MULTIPLIER_MMBTU))
    return pd.Series(losses)


@pytest.mark.parametrize("direction", [-1, 1])
def test_the_liquidation_stress_is_not_inert_for_either_direction(direction):
    """ROUND-2 FINDING 2. The single liquidation row was a NARROWING move at 3.0x
    and every candidate in the book is SHORT, so it scored a gain and the only
    3.0x row in the set never produced a loss for any of the 46 candidates. The
    letter of the ruling landed; the intent did not. No direction may now escape
    the 3.0x dimension."""
    stress = stress_scenarios_from_measured_error("waha_netback")
    losses = _worst_loss_by_scenario(direction, stress)
    stressed_names = stress.loc[stress["exit_cost_multiplier"] > 1.0, "scenario_name"]
    assert losses.max() > 0
    assert losses[stressed_names].max() > 0, "the 3.0x rows are inert for this direction"
    # and the multiple must be doing work: the same price move at 1.0x loses less
    at_one = _worst_loss_by_scenario(
        direction, stress.assign(exit_cost_multiplier=1.0))
    assert losses[stressed_names].max() > at_one[stressed_names].max()


def test_the_liquidation_multiple_is_worth_what_the_cost_assumption_says():
    """Derived, so nobody can claim the 3.0x binds sizing when it cannot. The extra
    loss a 3.0x exit adds is exactly (3-1) x contract size x the assumed round-trip
    cost, which is small beside a measured price shock of nearly 3 USD/MMBtu."""
    import pricing_bridge as bridge_module
    stress = stress_scenarios_from_measured_error("waha_netback")
    parallel = stress.set_index("scenario_name").loc["parallel_weaker_max_error"]
    assert parallel["near_month_shock_usd_per_mmbtu"] == parallel["far_month_shock_usd_per_mmbtu"]
    # A parallel move cancels the price component of a spread, so the whole loss is cost.
    losses = _worst_loss_by_scenario(-1, stress)
    extra = (bridge_module.DIFFICULT_LIQUIDATION_EXIT_MULTIPLE - 1.0)
    assert losses["parallel_weaker_max_error"] == pytest.approx(
        S.CONTRACT_MULTIPLIER_MMBTU * S.ROUND_TRIP_COST_USD_PER_MMBTU
        * bridge_module.DIFFICULT_LIQUIDATION_EXIT_MULTIPLE)
    assert extra * S.CONTRACT_MULTIPLIER_MMBTU * S.ROUND_TRIP_COST_USD_PER_MMBTU < losses.max()


def test_the_stress_set_keeps_the_schema_the_risk_model_validates():
    rows = stress_scenarios_from_measured_error("waha_netback")
    import pricing_bridge as bridge_module
    assert list(rows.columns) == list(bridge_module.STRESS_SCHEMA)
    assert step05.validate_scenarios({"stress_scenarios": rows}, 1.0) == ""


def test_the_stress_shocks_are_per_mmbtu_not_per_contract():
    """Review Focus 1, for the set that now actually binds. A shock multiplied by
    2,500 would look plausible and be wrong by the contract size."""
    rows = stress_scenarios_from_measured_error("waha_netback")
    assert rows[["near_month_shock_usd_per_mmbtu",
                 "far_month_shock_usd_per_mmbtu"]].abs().max().max() < 5.0


def test_the_fan_envelope_still_scales_a_forward_spread():
    """spread_rmse_usd_per_mmbtu no longer comes from matured errors. For two
    FORWARD months it is the root-mean-square deviation of the nine published
    scenario spreads from base."""
    published = load_pricing_forecast("waha_netback").set_index(["delivery_month", "scenario"])
    spreads = {s: (published.at[("2026-12", s), "basis_usd_per_mmbtu"]
                   - published.at[("2027-01", s), "basis_usd_per_mmbtu"])
               for s in contract.SCENARIOS}
    deviations = np.array([spreads[s] - spreads["base"] for s in contract.SCENARIOS])
    forecast = spread_forecast("2026-12", "2027-01", "waha_netback")
    assert forecast["spread_rmse_usd_per_mmbtu"] == pytest.approx(
        float(np.sqrt(np.mean(deviations ** 2))))
    assert forecast["n_scenarios"] == len(contract.SCENARIOS)
    assert forecast["spread_rmse_usd_per_mmbtu"] > 0


def test_a_nowcast_spread_is_scaled_by_the_measured_spread_error():
    """A nowcast month has no scenario fan, so the envelope cannot be used and is
    not faked. The measured adjacent-month spread error is used instead, and it is
    far wider than the fan envelope would have been."""
    stats = measured_error_stats("waha_netback")
    forecast = spread_forecast("2024-12", "2025-01", "waha_netback")
    assert forecast["spread_rmse_usd_per_mmbtu"] == pytest.approx(
        stats["spread_rmse_usd_per_mmbtu"])
    assert forecast["n_scenarios"] == stats["n_adjacent_pairs"]
    assert "measured" in forecast["spread_rmse_basis"]
    fan = spread_forecast("2026-12", "2027-01", "waha_netback")
    assert forecast["spread_rmse_usd_per_mmbtu"] > fan["spread_rmse_usd_per_mmbtu"]


def test_the_envelope_is_carried_beside_the_models_own_published_error():
    """The envelope carries capacity uncertainty and none of the model's own mean
    error, so it understates the real thing. The bridge READS the component's
    published backtest instead of typing a number, and carries both."""
    metrics = backtest_metrics("waha_netback")
    assert metrics["n"] > 0 and metrics["rmse"] > 0
    forecast = spread_forecast("2026-12", "2027-01", "waha_netback")
    assert forecast["model_backtest_rmse_usd_per_mmbtu"] == pytest.approx(metrics["rmse"])
    assert forecast["n_backtest_months"] == metrics["n"]
    assert forecast["spread_rmse_usd_per_mmbtu"] < forecast["model_backtest_rmse_usd_per_mmbtu"]
    assert forecast["uncertainty_caveat"]


def test_the_module_docstring_does_not_launder_the_forecast():
    """The bridge imports a model that is not validated and loses to the market's
    own forward. The docstring must say so and cite where the figures live."""
    text = pricing_bridge.__doc__
    assert "not validated" in text.lower()
    assert "pricing/waha_netback/README.md" in text
    assert "metrics.json" in text
    assert "understate" in text.lower()
    # RULING 2: the historical prices are nowcasts and the docstring must say so.
    assert "NOWCAST" in text.upper()
    assert "realised" in text.lower()
    # RULING 1: the fan and the stress set are different objects.
    assert "stress" in text.lower()


def test_the_risk_models_own_forecast_is_gone():
    """The partner's instruction: delete the overlapping part. step03's
    OLS price model is replaced, not left beside ours for someone to pick."""
    source = (REPO_ROOT / "trading/waha_spread_system/src/step03_pricing_model.py").read_text()
    assert "fit_ols" not in source
    assert "PRICING_FEATURES" not in source


def test_the_deleted_forecast_leaves_no_unread_machinery_behind():
    """An unread helper is a forecast somebody re-enables. fit_ols, predict_ols,
    the training-row filter and their settings were read ONLY by step03."""
    from src import step01_helpers as H
    for name in ("fit_ols", "predict_ols", "eligible_training_rows"):
        assert not hasattr(H, name), name
    for name in ("PRICING_FEATURES", "MIN_TRAINING_ROWS_PER_PREDICTOR",
                 "MIN_SPREAD_ERROR_OBSERVATIONS"):
        assert not hasattr(S, name), name


def test_step04_no_longer_estimates_uncertainty_from_matured_errors():
    """The forecast half is the pricing model's; the matured-error RMSE it
    replaced must not survive beside it."""
    source = inspect.getsource(step04)
    assert "_past_rmse" not in source
    assert "MIN_SPREAD_ERROR_OBSERVATIONS" not in source
    assert "spread_forecast" in source


def test_step04s_docstring_describes_the_scale_the_code_actually_uses():
    """ROUND-2 FINDING 3, the fifth instance of prose contradicting its code in
    this task. The docstring claimed the scale is the nine-scenario envelope; the
    code uses the measured adjacent-month spread error. The figure and the sample
    size are named, and asserted against the pricing side here, so a typed number
    cannot drift away from its source."""
    text = step04.__doc__
    stats = measured_error_stats("waha_netback")
    assert f"{stats['spread_rmse_usd_per_mmbtu']:.4f}" in text
    assert str(stats["n_adjacent_pairs"]) in text
    assert "measured" in text.lower()
    for envelope_claim in ("nine-scenario envelope", "nine published scenarios",
                           "nine-scenario"):
        assert envelope_claim not in text.lower(), envelope_claim


def test_no_docstring_added_in_this_task_claims_the_envelope_is_the_scale():
    """The sweep finding 3 asked for, as a test rather than a one-off grep.

    The precise defect is a docstring saying the ENVELOPE is where the signal's
    uncertainty denominator comes from, when the code reads the measured error. A
    docstring may still describe the fan's own job, or name the forward-month case
    where the envelope genuinely is the scale and is said to understate the error.
    """
    from src import step01_helpers as H
    from src import step06_recommendations as step06
    import pricing_bridge as bridge_module
    scale_words = ("spread_rmse", "signal score", "signal's uncertainty", "denominator",
                   "uncertainty scale")
    allowed_qualifiers = ("forward", "understate", "not ", "reject", "would be")
    for module in (step03, step04, step06, H, bridge_module):
        text = module.__doc__ or ""
        for sentence in text.replace("\n", " ").split("."):
            lowered = sentence.lower()
            if "envelope" not in lowered or not any(word in lowered for word in scale_words):
                continue
            assert any(word in lowered for word in allowed_qualifiers), \
                f"{module.__name__} says the envelope is the scale: {sentence.strip()}"


def test_every_column_steps_05_to_08_read_is_still_populated():
    """Review Focus 2. Deleting the forecast must not leave a hole in the
    45-column signals contract that the risk model consumes."""
    signals = build_signals_from_pricing()
    assert not signals.empty
    for column in SIGNALS_COLUMNS_REQUIRED_BY_RISK:
        assert column in signals.columns
        assert signals[column].notna().all(), column


def test_the_signals_carry_the_pricing_runs_provenance():
    """A reader of signals.csv must be able to tell which pricing run produced
    the forecast, and that it is a model output rather than a market print."""
    signals = build_signals_from_pricing()
    assert signals["forecast_source"].notna().all()
    assert signals["forecast_source"].str.contains("PRICING MODEL").all()
    assert signals["pricing_issued_at"].notna().all()
    assert signals["pricing_source_vintage"].notna().all()


def test_the_approved_size_is_the_lesser_of_risk_and_the_desk_target():
    """CARRIED FINDING from Task 1: TARGET_LEG_MMBTU was defined and read by
    nothing, so size_search approved 56-67 contracts against a 40-contract target.
    Approved size is now min(risk-permitted, desk target) on every row, and both
    ceilings are reported so a reader can see which one bound."""
    summary = _pipeline_state()["risk_summary"]
    assert not summary.empty
    target_units = S.TARGET_LEG_MMBTU / S.CONTRACT_MULTIPLIER_MMBTU
    assert summary["desk_target_units"].eq(target_units).all()
    assert summary["max_units"].max() <= target_units
    expected = summary[["risk_permitted_units", "desk_target_units"]].min(axis=1)
    assert summary["max_units"].eq(expected).all()
    capped = summary[(summary["max_units"] == target_units)
                     & (summary["risk_permitted_units"] > target_units)]
    assert capped["risk_reason"].str.contains("desk target").all()


def test_the_cap_binds_when_risk_alone_would_allow_more():
    """Called directly so the branch is exercised whatever the stress set happens to
    permit. With the measured-error stress set the dollar limit binds first, which
    is the correct ordering -- but the cap must still work when it does not."""
    state = _pipeline_state()
    signal = next(row for row in state["signals"].to_dict("records") if row["candidate"])
    decision_date = pd.Timestamp(signal["decision_time"])
    variants = step05.scenario_variants(
        state, [signal["near_contract_id"], signal["far_contract_id"]])
    from src import step01_helpers as H
    target_units = int(S.TARGET_LEG_MMBTU // S.CONTRACT_MULTIPLIER_MMBTU)
    # A tiny per-trade loss: that budget alone would permit ten times the target.
    cheap = S.PER_TRADE_LOSS_BUDGET_USD / (target_units * 10)
    assert H.maximum_units(S.PER_TRADE_LOSS_BUDGET_USD, cheap) == target_units * 10
    units, _ = step05.size_search(signal, [], state, decision_date, cheap, variants, 1.0)
    # The cap bound: ten times the target was permitted and no more than the target
    # came back. The WHOLE-BOOK stress budget can still shave a unit off the target
    # on top of that, which with the measured-error stress set it does.
    assert units <= target_units
    assert units > target_units // 2
    # An expensive one: risk binds below the target and the cap must not raise it.
    dear = S.PER_TRADE_LOSS_BUDGET_USD / 3
    units, _ = step05.size_search(signal, [], state, decision_date, dear, variants, 1.0)
    assert units == 3 < target_units


def test_the_cap_is_read_from_the_contracts_own_multiplier():
    """TARGET_LEG_MMBTU is MMBtu per leg, not contracts. Dividing by the wrong
    multiplier is a size error of 2,500x, so it comes from contract metadata."""
    from src import step01_helpers as H
    assert H.desk_target_units(S.CONTRACT_MULTIPLIER_MMBTU) == int(
        S.TARGET_LEG_MMBTU // S.CONTRACT_MULTIPLIER_MMBTU)
    # half-size contracts mean twice the units for the same MMBtu per leg
    assert H.desk_target_units(S.CONTRACT_MULTIPLIER_MMBTU / 2) == 2 * int(
        S.TARGET_LEG_MMBTU // S.CONTRACT_MULTIPLIER_MMBTU)
    assert H.desk_target_units(0) == 0
    assert H.desk_target_units(float("nan")) == 0


# ---- Finding H: the quoted-cost branch must be conservative too ----
def _quoted_leg(width_usd_per_mmbtu: float, on_date: pd.Timestamp) -> pd.Series:
    """One leg quoting a given bid/ask width, synchronized with this EOD snapshot."""
    mid = 2.0
    return pd.Series({"bid_usd_per_mmbtu": mid - width_usd_per_mmbtu / 2,
                      "ask_usd_per_mmbtu": mid + width_usd_per_mmbtu / 2,
                      "quote_time": on_date + pd.Timedelta(hours=20),
                      "available_at": on_date + pd.Timedelta(hours=19),
                      "settle_usd_per_mmbtu": mid, "volume": 10, "open_interest": 10})


def test_the_quoted_cost_branch_charges_the_slippage_assumption_too():
    """The binding requirement is that costs be CONSERVATIVE -- at or above the
    realised cost roughly 99% of the time. The quoted-bid/ask branch left
    SLIPPAGE_COST_USD_PER_MMBTU out entirely, so for a market quoting the assumed
    0.03 width it charged 0.0636 against the assumed path's 0.1036: 39% cheaper,
    with the 4 x 0.010 impact term simply absent. That loosens pass_costs and
    raises permitted size. Enforcing the requirement on one of two branches does
    not meet it.

    The branch is inert today -- all 166 signal rows are quote_mode=settlement --
    and goes live the moment a quote appears."""
    on_date = pd.Timestamp("2024-06-03")
    assumed_width = 2 * S.BID_ASK_COST_USD_PER_MMBTU
    near = _quoted_leg(assumed_width, on_date)
    far = _quoted_leg(assumed_width, on_date)
    cost, method, quote_mode = step04.estimate_round_trip_cost(
        near, far, on_date, S.CONTRACT_MULTIPLIER_MMBTU)
    assert quote_mode == "bid_ask" and "quoted" in method
    slippage = S.FILLS_PER_ROUND_TRIP * S.SLIPPAGE_COST_USD_PER_MMBTU
    fees = 4 * S.COMMISSION_PER_CONTRACT_SIDE_USD / S.CONTRACT_MULTIPLIER_MMBTU
    assert cost == pytest.approx(2 * assumed_width + fees + slippage)
    # A market quoting exactly the assumed width must not be cheaper than the
    # assumption, which is the whole point of a conservative cost.
    assert cost == pytest.approx(S.ROUND_TRIP_COST_USD_PER_MMBTU)
    # and a tighter market is still charged the impact term
    tight = step04.estimate_round_trip_cost(_quoted_leg(0.001, on_date),
                                            _quoted_leg(0.001, on_date), on_date,
                                            S.CONTRACT_MULTIPLIER_MMBTU)[0]
    assert tight > slippage


def test_the_settlement_branch_is_unchanged():
    """Nothing about the assumed path moves; 166 of 166 rows take it today."""
    on_date = pd.Timestamp("2024-06-03")
    blank = pd.Series({"settle_usd_per_mmbtu": 2.0})
    cost, method, quote_mode = step04.estimate_round_trip_cost(
        blank, blank, on_date, S.CONTRACT_MULTIPLIER_MMBTU)
    assert (cost, quote_mode) == (S.ROUND_TRIP_COST_USD_PER_MMBTU, "settlement")
    assert method == "assumed round-trip cost"


# ---- Finding J: a rejection reason that names a deleted mechanism ----
def test_the_uncertainty_rejection_names_the_real_reason():
    """`pass_uncertainty` failed with "insufficient matured error history or score
    below threshold". The matured-error machinery is gone -- build_spread_errors,
    _past_rmse and MIN_SPREAD_ERROR_OBSERVATIONS all have zero live definitions --
    and n_spread_error_observations is a constant 38 that can never be
    insufficient. That message reached filter_reasons on 120 of 166 rows as the
    stated cause of rejection."""
    signal = {"net_benefit_usd_per_mmbtu": 1.0, "signal_score": 0.4,
              "pass_product": True, "pass_data_quality": True, "pass_expiry": True,
              "pass_liquidity": True}
    finished = step04._finish_filters(dict(signal), 1.0)
    reasons = finished["filter_reasons"]
    assert "matured" not in reasons.lower(), "that mechanism was deleted"
    assert "insufficient" not in reasons.lower()
    assert "1" in reasons, "the threshold it actually failed against"
    assert "score" in reasons.lower()
    # a non-finite score is the other way this gate fails, and must be named
    missing = step04._finish_filters(dict(signal, signal_score=float("nan")), 1.0)
    assert "no" in missing["filter_reasons"].lower()
    assert not missing["pass_uncertainty"]
    # and a passing score still passes
    strong = step04._finish_filters(dict(signal, signal_score=1.5), 1.0)
    assert strong["pass_uncertainty"]
