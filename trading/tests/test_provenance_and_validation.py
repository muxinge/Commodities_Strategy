"""Provenance on disk, and the trading-policy half of validation that survives.

Round-2 findings 1 and 5, plus the deletion of the pricing-validation overlap.
These tests bind the LIVE package, trading/waha_spread_system/src; the stale copies
that used to sit at trading/src and trading/src_manual_backup are archived under
trading/_archive/.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = REPO_ROOT / "trading" / "waha_spread_system"
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))
if str(REPO_ROOT / "trading") not in sys.path:
    sys.path.append(str(REPO_ROOT / "trading"))

import pricing_bridge as bridge  # noqa: E402

from src import step00_settings as S  # noqa: E402
from src import step01_helpers as H  # noqa: E402
from src import step08_validation as step08  # noqa: E402


def test_the_tests_read_the_live_package():
    for module in (S, H, step08):
        assert Path(module.__file__).resolve().parent == PACKAGE_ROOT / "src"


@pytest.fixture(scope="module")
def risk_run(tmp_path_factory):
    """Run steps 02-05 once against the checked synthetic inputs and return the
    frames the seven named artefacts are written from.

    The output folder is redirected, so this never touches the committed run. It
    does NOT depend on output/ already existing: the artefacts under
    trading/waha_spread_system/output/ are generated and untracked, so a test that
    only read them would have nothing to read on a fresh clone.
    """
    from src import step02_load_and_check_data as step02
    from src import step04_trading_signals as step04
    from src import step05_risk_model as step05
    folder = tmp_path_factory.mktemp("provenance_run")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(S, "OUTPUT_DIR", folder)
        state = step05.main(step04.main(step02.main()))
    return {name: state[name] for name in
            ("forecasts", "pricing_coverage", "signals", "pair_spread_forecasts",
             "risk_summary", "risk_checks", "scenario_results")}


# ---- Finding A: the rule is enforced on every output CSV, not asserted ----
def test_the_provenance_audit_catches_a_banner_that_contradicts_its_rows(tmp_path):
    """The rule, made checkable. A file may carry the plain SYNTHETIC_BANNER only
    when every row's `source` really is SYNTHETIC, and a file with no `source`
    column violates the rule by omission -- it declares nothing at all."""
    good = tmp_path / "all_fabricated.csv"
    H.save_csv(pd.DataFrame({"value": [1.0]}), good, "synthetic")
    assert H.provenance_violations(tmp_path) == []

    # A model's output under the whole-file fabrication banner: the exact lie.
    bad = tmp_path / "lying.csv"
    bad.write_text("# " + S.SYNTHETIC_BANNER + "\nvalue,source\n1.0,PRICING MODEL OUTPUT\n",
                   encoding="utf-8-sig")
    violations = H.provenance_violations(tmp_path)
    assert len(violations) == 1 and "lying.csv" in violations[0]
    assert "SYNTHETIC" in violations[0]
    bad.unlink()

    # No `source` column at all.
    silent = tmp_path / "silent.csv"
    silent.write_text("value\n1.0\n", encoding="utf-8-sig")
    violations = H.provenance_violations(tmp_path)
    assert len(violations) == 1 and "silent.csv" in violations[0]
    assert "source" in violations[0]


def test_every_csv_this_run_writes_declares_honest_per_row_provenance(risk_run, tmp_path):
    """END TO END on the real frames. Seven artefacts carried the unqualified
    SYNTHETIC_BANNER and source=SYNTHETIC while holding the pricing model's
    output -- spread_rmse 1.2501, backtest 1.3714/1.0914, 7,592.61 per unit. A
    teammate greps SYNTHETIC to find what must be regenerated for a real run and
    would have discarded the model's measured error."""
    for name, frame in risk_run.items():
        H.save_csv(frame, tmp_path / f"{name}.csv", "synthetic")
    assert H.provenance_violations(tmp_path) == []


def test_the_committed_output_folder_passes_the_same_audit():
    """The same rule, walked over every CSV of the last real run. The folder is
    generated and untracked, so this reports rather than invents a pass when the
    pipeline has not been run in this working tree."""
    folder = PACKAGE_ROOT / "output"
    if not folder.is_dir():
        pytest.skip(f"{folder} does not exist; run `python -m src.step08_validation` "
                    "from trading/waha_spread_system to produce it. The rule itself is "
                    "bound by the two tests above, which generate their own artefacts.")
    assert H.provenance_violations(folder) == []


@pytest.mark.parametrize("name", ["pricing_coverage", "signals",
                                  "risk_summary", "risk_checks", "scenario_results"])
def test_the_model_derived_frames_name_the_pricing_run_not_fabrication(risk_run, name):
    """Every row of these five is a number this repository computed from the
    pricing model's published output. None of them may say SYNTHETIC, and each
    frame must still record the run's market-input provenance separately rather
    than losing it."""
    frame = risk_run[name]
    assert not frame.empty, name
    assert "source" in frame.columns and "market_input_source" in frame.columns, name
    sources = frame["source"].astype(str)
    assert not sources.str.fullmatch("SYNTHETIC").any(), name
    assert sources.str.contains("waha_netback").all(), name
    assert set(frame["market_input_source"].astype(str)) == {"SYNTHETIC"}, name


def test_a_baseline_forecast_row_still_says_it_is_this_runs_own_price(risk_run):
    """Per ROW, not per file, in both directions. The no-change baseline row IS
    the run's synthetic settlement carried forward, so it must keep saying
    SYNTHETIC; only the selected pricing rows may claim the pricing run."""
    forecasts = risk_run["forecasts"]
    assert "market_input_source" in forecasts.columns
    baseline = forecasts.loc[forecasts["model_name"] == S.BASELINE_MODEL_NAME, "source"].astype(str)
    selected = forecasts.loc[forecasts["model_name"] == S.PRICING_MODEL_NAME, "source"].astype(str)
    assert len(baseline) == len(selected) > 0
    assert baseline.str.fullmatch("SYNTHETIC").all(), "the baseline row is this run's own price"
    assert selected.str.contains("PRICING MODEL OUTPUT").all()
    assert not selected.str.contains("SYNTHETIC").any()


# ---- Finding 1: save_csv must not stamp SYNTHETIC over a declared provenance ----
def test_save_csv_keeps_a_source_the_caller_already_set(tmp_path):
    """CRITICAL. save_csv did `work["source"] = "SYNTHETIC"` unconditionally, so
    four artefacts the pricing bridge produces carried a correct provenance in
    memory and a false one on disk. pricing_nowcast.csv holds real Henry Hub
    settles; labelling them fabricated is the lie this prevents."""
    frame = pd.DataFrame({"value": [1.0, 2.0], "source": ["MEASURED", "MEASURED"]})
    path = tmp_path / "measured.csv"
    H.save_csv(frame, path, "synthetic")
    written = H.read_csv(path)
    assert list(written["source"]) == ["MEASURED", "MEASURED"]
    text = path.read_text(encoding="utf-8-sig")
    assert S.SYNTHETIC_BANNER not in text, "the banner claims the whole file is fabricated"
    # The run is still a practice run and the reader must be told so.
    assert "SYNTHETIC" in text.upper()
    assert "source" in text


def test_save_csv_still_labels_a_frame_that_declares_nothing(tmp_path):
    """The old behaviour has to survive for every table that sets no source."""
    path = tmp_path / "plain.csv"
    H.save_csv(pd.DataFrame({"value": [1.0]}), path, "synthetic")
    written = H.read_csv(path)
    assert list(written["source"]) == ["SYNTHETIC"]
    assert S.SYNTHETIC_BANNER in path.read_text(encoding="utf-8-sig")


def test_save_csv_fills_only_the_rows_that_declare_nothing(tmp_path):
    """A half-filled source column must not be overwritten wholesale either."""
    frame = pd.DataFrame({"value": [1.0, 2.0], "source": ["MEASURED", None]})
    path = tmp_path / "mixed.csv"
    H.save_csv(frame, path, "synthetic")
    written = H.read_csv(path)
    assert list(written["source"]) == ["MEASURED", "SYNTHETIC"]
    assert S.SYNTHETIC_BANNER not in path.read_text(encoding="utf-8-sig")


def test_a_real_mode_run_does_not_relabel_a_declared_source(tmp_path):
    frame = pd.DataFrame({"value": [1.0], "source": ["MEASURED"]})
    path = tmp_path / "real.csv"
    H.save_csv(frame, path, "real")
    assert list(H.read_csv(path)["source"]) == ["MEASURED"]


def test_the_bridges_own_artefacts_keep_their_provenance_on_disk(tmp_path, monkeypatch):
    """End to end on the four named artefacts: whatever the bridge put in the
    `source` column is what a teammate reads off the disk."""
    sys.path.append(str(REPO_ROOT / "trading"))
    import pricing_bridge as bridge

    artefacts = {
        "pricing_forecast": bridge.load_pricing_forecast("waha_netback"),
        "pricing_nowcast": bridge.load_pricing_nowcast("waha_netback"),
        "pricing_measured_error": pd.DataFrame([bridge.measured_error_stats("waha_netback")]),
        "stress_scenarios_measured": bridge.stress_scenarios_from_measured_error("waha_netback"),
    }
    for name, frame in artefacts.items():
        assert "source" in frame.columns, f"{name} declares no provenance of its own"
        path = tmp_path / f"{name}.csv"
        H.save_csv(frame, path, "synthetic")
        written = H.read_csv(path)
        assert written["source"].str.contains("PRICING MODEL OUTPUT").all(), name
        assert written["source"].str.contains("waha_netback").all(), name
        assert not written["source"].str.upper().str.contains("SYNTHETIC").any(), name
        assert S.SYNTHETIC_BANNER not in path.read_text(encoding="utf-8-sig"), name


# ---- CORRECTION: the forecast-scoring half of step08 is deleted ----
# THE RULE FOR THIS WHOLE INTEGRATION: where the risk model duplicates the pricing
# model, the risk model's copy is deleted. It was applied to forecasting and not to
# validation, which was the mistake. The pricing component already scores its own
# forecast over 39 months and publishes the result in
# pricing/waha_netback/runs/forecast/{backtest.csv,metrics.json}; step08 scored the
# same forecast a second time, and that half is the overlap.
#
# The TRADING-POLICY half is kept, because the pricing model does not evaluate a
# trading policy: the human decision ledger, the paper/shadow books,
# portfolio_metrics, the cost-sensitivity sweep and the threshold machinery.
RETIRED_VALIDATION_ARTEFACTS = ("pricing_comparison", "pricing_evaluation",
                                "pricing_by_season", "signal_buckets")
RETIRED_FORECAST_SCORERS = (
    "pricing_evaluation_rows", "pricing_comparison", "pricing_subgroups",
    "signal_bucket_rows", "root_mean_square", "split_row_count",
    "split_distinct_count", "evidence_phrase", "forecast_construction_lines",
    "pricing_comparison_lines", "split_coverage_lines",
    "model_versus_baseline_lines", "out_of_sample_lines")
KEPT_TRADING_EVALUATION = ("trading_evaluation", "threshold_validation",
                           "test_cost_sensitivity", "human_portfolio_metrics",
                           "worst_five_human_trades", "worst_five_test_shadow_trades",
                           "test_shadow_positions", "test_shadow_daily_marks")


@pytest.fixture(scope="module")
def validation_run(tmp_path_factory):
    """Run the whole pipeline through step08 once into a temporary output folder.

    The folder is redirected, so this never reads or writes the committed run.
    """
    folder = tmp_path_factory.mktemp("validation_run")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(S, "OUTPUT_DIR", folder)
        state = step08.main()
    return {"folder": folder / "validation", "state": state}


def test_the_forecast_scoring_functions_are_absent_not_merely_unused():
    """A scorer left defined is a scorer somebody calls again. Absent, including
    the RMSE helper that existed only to score forecast error."""
    for name in RETIRED_FORECAST_SCORERS:
        assert not hasattr(step08, name), name
    source = Path(step08.__file__).read_text(encoding="utf-8")
    # No forecast error is computed here any more. The only RMSE this file can print
    # is one READ from the pricing component through the bridge, so the tokens that
    # must be absent are the ones that mean "scored in this file".
    for retired in ("forecast_error_usd_per_mmbtu", "n_distinct_forecasts",
                    "BASELINE_MODEL_NAME", "np.sqrt", "selected_model"):
        assert retired not in source, retired


def test_step08_no_longer_writes_the_four_retired_artefacts(validation_run):
    """On disk, from a real run: the four overlapping tables are not produced, and
    every trading-policy table still is."""
    written = sorted(path.name for path in validation_run["folder"].glob("*.csv"))
    tables = validation_run["state"]["validation_tables"]
    for name in RETIRED_VALIDATION_ARTEFACTS:
        assert f"{name}.csv" not in written, name
        assert name not in tables, name
    for name in KEPT_TRADING_EVALUATION:
        assert f"{name}.csv" in written, name
        assert name in tables, name


def test_the_summary_no_longer_sets_a_forecast_rmse_against_a_baseline(validation_run):
    """Every line that compared a forecast RMSE to the no-change baseline is gone,
    together with the row/distinct-value reporting that qualified it."""
    text = (validation_run["folder"] / "summary.txt").read_text(encoding="utf-8-sig")
    for retired in ("lower RMSE is", S.BASELINE_MODEL_NAME, "distinct forecast values",
                    "forecast rows", "0 forecasts", "signal_buckets"):
        assert retired not in text, retired


def test_the_summary_says_which_component_owns_forecast_validation(validation_run):
    """Where the forecast's accuracy is referenced at all it is READ from the
    pricing component's own published figures. Every number is recomputed here from
    the bridge rather than typed, so a drifting figure fails."""
    text = (validation_run["folder"] / "summary.txt").read_text(encoding="utf-8-sig")
    stats = bridge.measured_error_stats(S.PRICING_FORECAST_MODEL)
    for key in ("level_rmse_usd_per_mmbtu", "level_mae_usd_per_mmbtu",
                "level_max_abs_usd_per_mmbtu", "spread_rmse_usd_per_mmbtu"):
        assert f"{stats[key]:,.5f}" in text, key
    assert f"{stats['n_months']} months" in text
    assert f"{stats['n_adjacent_pairs']} adjacent" in text
    assert stats["evidence"] in text, stats["evidence"]
    assert "does not score" in text.lower() or "not scored here" in text.lower()


def test_the_trading_policy_evaluation_still_runs(validation_run):
    """The surgical removal must leave the kept half working: a human ledger metric
    block, a threshold sweep and a cost-sensitivity run."""
    state = validation_run["state"]
    tables = state["validation_tables"]
    assert len(tables["human_portfolio_metrics"]) == 1
    assert set(tables["threshold_validation"]["score_threshold"]) == set(
        float(value) for value in S.VALIDATION_SCORE_THRESHOLDS)
    assert set(tables["test_cost_sensitivity"]["cost_multiplier"]) == set(
        float(value) for value in S.COST_MULTIPLIERS)
    assert state["selected_validation_threshold"] in S.VALIDATION_SCORE_THRESHOLDS


# ---- The trading-policy half of the summary, kept ----
def _splits() -> dict:
    return {"training": (pd.Timestamp("2023-01-02"), pd.Timestamp("2024-10-17")),
            "validation": (pd.Timestamp("2024-10-18"), pd.Timestamp("2025-05-26")),
            "test": (pd.Timestamp("2025-05-27"), pd.Timestamp("2025-12-31"))}


def test_a_threshold_chosen_from_zero_trades_says_it_had_no_evidence():
    """threshold_validation.csv showed 0 trades and $0.00 at every threshold in the
    sweep, so the 'validation-selected' threshold is a tie among nothing. It was
    printed as though it were a choice made on evidence."""
    tuning = pd.DataFrame({"score_threshold": [0.5, 1.0, 1.5],
                           "number_of_trades": [0, 0, 0],
                           "net_pnl_usd": [0.0, 0.0, 0.0]})
    text = "\n".join(step08.threshold_lines(1.0, _splits(), tuning))
    assert "NO EVIDENCE" in text.upper()
    assert "0 trades" in text
    traded = tuning.assign(number_of_trades=[4, 6, 2], net_pnl_usd=[10.0, 20.0, 5.0])
    text = "\n".join(step08.threshold_lines(1.0, _splits(), traded))
    assert "NO EVIDENCE" not in text.upper()
    assert "6 trades" in text


def test_the_threshold_line_reports_the_test_window_in_trades_not_forecasts():
    """The frozen threshold used to be printed beside a count of evaluated FORECASTS,
    which is the pricing model's business. What tests a trading policy is whether it
    placed a trade, so the untested case is now named in trades."""
    tuning = pd.DataFrame({"score_threshold": [1.0], "number_of_trades": [3],
                           "net_pnl_usd": [10.0]})
    untested = pd.DataFrame({"cost_multiplier": [0.5, 1.0, 2.0], "number_of_trades": [0, 0, 0]})
    text = "\n".join(step08.threshold_lines(1.0, _splits(), tuning, untested))
    assert "NEVER TESTED" in text.upper()
    assert "0 trades" in text
    assert "forecast" not in text.lower()
    tested = untested.assign(number_of_trades=[5, 5, 4])
    text = "\n".join(step08.threshold_lines(1.0, _splits(), tuning, tested))
    assert "NEVER TESTED" not in text.upper()
    assert "5 trades" in text


def test_a_zero_trade_portfolio_block_is_marked_not_evaluated():
    """test_cost_sensitivity.csv showed 0 trades at 0.5x, 1x and 2x and
    test_shadow_positions.csv is header-only. A block of zeros reads as a result."""
    empty = {"scope": "test systematic shadow", "net_pnl_usd": 0.0, "max_drawdown_usd": 0.0,
             "number_of_trades": 0, "closed_trades": 0, "open_trades": 0,
             "non_overlapping_completed_trades": 0, "stress_limit_breach_days": 0,
             "missing_mark_days": 0, "turnover_contract_sides": 0, "turnover_mmbtu": 0.0,
             "distinct_events_while_held": 0}
    text = "\n".join(step08.metric_summary_lines(empty))
    assert "NOT EVALUATED" in text
    assert "0 trades" in text
    traded = dict(empty, number_of_trades=3, closed_trades=3)
    assert "NOT EVALUATED" not in "\n".join(step08.metric_summary_lines(traded))


def test_the_limitations_no_longer_claim_a_forecast_evaluation():
    """limitation_lines used to carry the out-of-sample forecast-row counts. The
    forecast is not scored here any more, so the caveats are about the policy and
    the data, and they must not reintroduce a row count as evidence."""
    text = "\n".join(step08.limitation_lines({"mode": "synthetic"}))
    assert "out of sample" not in text.lower()
    assert "324" not in text and "forecast rows" not in text
    assert "Synthetic results test program plumbing only" in text
    real = "\n".join(step08.limitation_lines({"mode": "real"}))
    assert "Synthetic results test program plumbing only" not in real
