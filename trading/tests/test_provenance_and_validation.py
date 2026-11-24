"""Provenance on disk, and validation that says when a split was never evaluated.

Round-2 findings 1 and 5. These tests bind the LIVE package,
trading/waha_spread_system/src; the stale copies that used to sit at trading/src
and trading/src_manual_backup are archived under trading/_archive/.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = REPO_ROOT / "trading" / "waha_spread_system"
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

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


# ---- Finding 5: a split with no rows must say so ----
def _splits() -> dict:
    return {"training": (pd.Timestamp("2023-01-02"), pd.Timestamp("2024-10-17")),
            "validation": (pd.Timestamp("2024-10-18"), pd.Timestamp("2025-05-26")),
            "test": (pd.Timestamp("2025-05-27"), pd.Timestamp("2025-12-31"))}


def _comparison_without_a_test_split() -> pd.DataFrame:
    """The measured table: 324 training rows are 4 distinct forecast values and
    9 validation rows are 2, because one constant is published per delivery month."""
    return pd.DataFrame([
        {"split": "training", "model_name": S.BASELINE_MODEL_NAME, "n_forecasts": 324,
         "n_distinct_forecasts": 324, "rmse_usd_per_mmbtu": 0.291303},
        {"split": "training", "model_name": S.PRICING_MODEL_NAME, "n_forecasts": 324,
         "n_distinct_forecasts": 4, "rmse_usd_per_mmbtu": 1.217303},
        {"split": "validation", "model_name": S.BASELINE_MODEL_NAME, "n_forecasts": 9,
         "n_distinct_forecasts": 9, "rmse_usd_per_mmbtu": 0.356605},
        {"split": "validation", "model_name": S.PRICING_MODEL_NAME, "n_forecasts": 9,
         "n_distinct_forecasts": 2, "rmse_usd_per_mmbtu": 0.299363},
    ])


def _forecasts_frame() -> pd.DataFrame:
    """Two decision dates against one published nowcast, issued after both."""
    rows = []
    for decision, current in (("2023-01-02", 1.0), ("2024-10-28", 2.4)):
        for model, price in ((S.BASELINE_MODEL_NAME, current), (S.PRICING_MODEL_NAME, -0.691212)):
            rows.append({"forecast_date": pd.Timestamp(decision),
                         "decision_time": pd.Timestamp(decision) + pd.Timedelta(hours=23),
                         "delivery_month": "2024-12", "pricing_kind": "nowcast",
                         "pricing_issued_at": pd.Timestamp("2026-11-23"),
                         "forecast_issued_after_decision": True, "model_name": model,
                         "current_price_usd_per_mmbtu": current,
                         "forecast_price_usd_per_mmbtu": price,
                         "selected_model": model == S.PRICING_MODEL_NAME})
    return pd.DataFrame(rows)


# ---- Finding I: a row count is not an observation count ----
def test_a_row_count_is_printed_as_a_row_count_beside_the_distinct_values():
    """324 training rows are 324 repetitions of 4 distinct forecast values, and 9
    validation rows are 2. The old per-date OLS refit made a row count a fair
    proxy for independent evidence; one published constant per delivery month does
    not, and a reader must not be able to read 324 rows as 324 observations."""
    pricing = _comparison_without_a_test_split()
    text = "\n".join(step08.split_coverage_lines(_splits(), pricing))
    text += "\n" + "\n".join(step08.model_versus_baseline_lines(pricing))
    text += "\n" + "\n".join(step08.out_of_sample_lines(pricing))
    assert "rows" in text, "the row count must be labelled as a row count"
    for distinct in ("4 distinct", "2 distinct"):
        assert distinct in text, distinct
    # and the counts must not be printed bare as though they were observations
    assert "n=324 forecasts evaluated" not in text


# ---- Finding B: the lookahead and the nowcast, at the comparison ----
def test_the_comparison_states_the_lookahead_and_the_nowcast():
    """682 of 682 forecast rows are issued after their own decision, and every
    priced month is a nowcast of a month that had already settled. A reader who
    sees 'validation (n=9): lower RMSE is pricing_waha_netback' beside a
    small-sample caveat concludes more data might confirm an edge. It could not:
    the comparison is structurally unachievable with this data."""
    lines = step08.model_versus_baseline_lines(_comparison_without_a_test_split(),
                                               _forecasts_frame())
    text = "\n".join(lines)
    assert "LOOKAHEAD" in text.upper()
    assert "4 of 4" in text, "the affected row count is counted, not asserted"
    assert "2026-11-23" in text, "the forecast issue date"
    assert "2023-01-02" in text and "2024-10-28" in text, "the decision dates it precedes"
    assert "NOWCAST" in text.upper()
    assert "2024-12" in text, "the priced months"


def test_the_comparison_says_nothing_extra_when_it_is_given_no_forecasts():
    """The per-split comparison keeps working on the comparison table alone."""
    plain = step08.model_versus_baseline_lines(_comparison_without_a_test_split())
    assert not any("LOOKAHEAD" in line.upper() for line in plain)


# ---- Finding E: the signal is an undisclosed cross-series offset ----
def test_the_summary_says_the_forecast_and_the_traded_price_are_different_series():
    """The forecast is a real nowcast of a real delivery month, differenced
    against a fabricated price for a fictional contract that shares only a month
    label. That offset IS the signal, and the RMSE comparison therefore measures
    the offset between two series rather than forecast skill."""
    text = "\n".join(step08.forecast_construction_lines(_forecasts_frame()))
    assert "different series" in text.lower()
    assert "skill" in text.lower()
    # The measured |delta| figures, computed from the frame rather than typed:
    # |1.0 - -0.691212| and |2.4 - -0.691212| mean 2.3912, max 3.0912.
    assert "2.3912" in text and "3.0912" in text, text


# ---- Finding L: nothing in this pipeline is fitted ----
def test_the_comparison_header_does_not_call_the_pricing_model_fitted():
    """step03's own regression was deleted; the pricing model's level is READ, not
    fitted here. The adjacent `sample` column was fixed from settings in the same
    commit and this header line was missed."""
    text = "\n".join(step08.pricing_comparison_lines(_comparison_without_a_test_split()))
    assert "fitted-model" not in text.lower(), "nothing in this pipeline is fitted"
    assert "nothing here is fitted" in text.lower()
    assert S.PRICING_MODEL_NAME in text and S.BASELINE_MODEL_NAME in text


def test_a_split_with_no_rows_is_named_not_evaluated():
    """Every priced contract expires before the test window opens, so the test
    split evaluates 0 rows. The summary printed a frozen threshold anyway, so a
    reader could not tell 'test passed' from 'test never ran'."""
    lines = step08.split_coverage_lines(_splits(), _comparison_without_a_test_split())
    text = "\n".join(lines)
    assert "NOT EVALUATED" in text
    assert "test" in text
    assert "0 forecasts" in text
    for name, count in (("training", 324), ("validation", 9)):
        assert f"{name}: n={count}" in text


def test_the_threshold_line_admits_it_was_never_tested():
    """A threshold printed as 'frozen before test' beside an untested test split
    reads as a result. It must say the split was not evaluated."""
    lines = step08.threshold_lines(1.0, _splits(), _comparison_without_a_test_split())
    text = "\n".join(lines)
    assert "NEVER TESTED" in text.upper()
    assert "0 forecasts" in text


def test_the_threshold_line_says_tested_when_the_split_has_rows():
    comparison = pd.concat([_comparison_without_a_test_split(), pd.DataFrame([
        {"split": "test", "model_name": S.PRICING_MODEL_NAME,
         "n_forecasts": 7, "rmse_usd_per_mmbtu": 0.5}])], ignore_index=True)
    text = "\n".join(step08.threshold_lines(1.0, _splits(), comparison))
    assert "NEVER TESTED" not in text.upper()
    assert "n=7" in text


def test_a_bucket_too_small_for_a_correlation_reports_it_unavailable():
    """n_signals=2 with forecast_realized_correlation=0.9999999999999999 sat beside
    direction_hit_fraction=0.0 in the committed artefact. Two points always
    correlate to +/-1; it got both directions wrong and reported a correlation of 1."""
    evaluation = pd.DataFrame({
        "split": ["validation"] * 2 + ["training"] * 12,
        "signal_score": [0.5, 0.6] + [0.5] * 12,
        "direction": [-1, -1] + [-1] * 12,
        "projected_change_usd_per_mmbtu": [-0.4, -0.5] + list(range(12)),
        "realized_change_usd_per_mmbtu": [0.4, 0.5] + [value * 0.5 for value in range(12)],
        "error_usd_per_mmbtu": [0.8, 1.0] + [0.1] * 12,
    })
    rows = step08.signal_bucket_rows(evaluation).set_index("split")
    small = rows.loc["validation"]
    assert small["n_signals"] == 2
    assert pd.isna(small["forecast_realized_correlation"]), "a correlation on n=2 is mechanically +/-1"
    assert "sample" in str(small["statistics_note"]).lower()
    large = rows.loc["training"]
    assert large["n_signals"] == 12
    assert pd.notna(large["forecast_realized_correlation"])


def test_a_threshold_chosen_from_zero_trades_says_it_had_no_evidence():
    """threshold_validation.csv showed 0 trades and $0.00 at every threshold in the
    sweep, so the 'validation-selected' threshold is a tie among nothing. It was
    printed as though it were a choice made on evidence."""
    tuning = pd.DataFrame({"score_threshold": [0.5, 1.0, 1.5],
                           "number_of_trades": [0, 0, 0],
                           "net_pnl_usd": [0.0, 0.0, 0.0]})
    text = "\n".join(step08.threshold_lines(1.0, _splits(),
                                            _comparison_without_a_test_split(), tuning))
    assert "NO EVIDENCE" in text.upper()
    assert "0 trades" in text
    traded = tuning.assign(number_of_trades=[4, 6, 2], net_pnl_usd=[10.0, 20.0, 5.0])
    text = "\n".join(step08.threshold_lines(1.0, _splits(),
                                            _comparison_without_a_test_split(), traded))
    assert "NO EVIDENCE" not in text.upper()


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


def test_the_limitations_state_the_model_was_never_evaluated_out_of_sample():
    """The honest statement is neither 'it loses out of sample' nor 'it wins
    validation'. It is that the only non-trivial sample is in-sample training."""
    lines = step08.limitation_lines({"mode": "synthetic"},
                                    _comparison_without_a_test_split())
    text = "\n".join(lines)
    assert "never been evaluated out of sample" in text.lower()
    assert "9" in text and "324" in text


def test_the_model_comparison_is_stated_per_split_and_never_generalised():
    """The model LOSES training (1.2173 vs 0.2913) and WINS validation (0.2994 vs
    0.3566). One sentence covering both would be false either way, so the summary
    states each split separately and names the winner from the numbers."""
    lines = step08.model_versus_baseline_lines(_comparison_without_a_test_split())
    text = "\n".join(lines)
    assert "training" in text and "validation" in text
    training = next(line for line in lines if "training" in line)
    validation = next(line for line in lines if "validation" in line)
    assert S.BASELINE_MODEL_NAME in training, "the baseline wins training"
    assert S.PRICING_MODEL_NAME in validation, "the pricing model wins validation"
    assert "0.2913" in training and "1.2173" in training
    assert "0.2994" in validation and "0.3566" in validation
    # and it must not claim a direction for a split it has no rows for
    assert "test" not in text
