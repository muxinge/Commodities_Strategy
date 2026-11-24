"""Task 8: offer Permian production (STEO marketed-gas, NGMPPM) as a candidate
regressor to the existing greedy forward-selection procedure, for all four
components -- but let the procedure decide, not a human hunch.

Context (measured, 36-month sample, de-seasonalised corr of monthly change):
    Residential   HDD +0.69   production -0.17
    Commercial    HDD +0.66   production -0.13
    Industrial    HDD +0.21   production -0.06
HDD clearly wins for Residential/Commercial. Industrial is unclear at n=36 --
that is why this task exists. See the component README for the re-test on
the longer (2020-01 onward) production history.

Run: python -m pytest tests -q   (from the `model/` directory, under the
dedicated /tmp venv.)
"""
import numpy as np
import pandas as pd
import pytest

from permian import model as M
from permian.model import STEPS, BASE, select_cfg, _design, ProductionUnavailable
from permian.history import history

# Loaded once for the whole module: real local history + the 36 most recent
# monthly origins per component, exactly as `select_cfg` is meant to be
# called (mirrors permian/model.py's `run()`).
HIST = history()
ORIGINS = M.origins_for(HIST, "Residential", 36)
_QUIET = lambda *a, **k: None  # noqa: E731


def test_production_is_offered_as_a_selection_step():
    names = [name for name, _ in STEPS]
    assert any("production" in n.lower() for n in names)


def test_production_is_not_offered_to_residential():
    """Muxin's ruling, 2026-11-13: production goes to Field Use only.

    Residential's measured evidence runs the other way (de-seasonalised
    correlation of monthly change, HDD +0.81 against production -0.42),
    and the procedure's "keep" was noise at the 5% threshold: -6.4% over
    the live 24 selection origins but only -1.7% over all 36. The step is
    now excluded before it is scored, not scored and dropped.
    """
    cfg, table = select_cfg(HIST, "Residential", ORIGINS, log=_QUIET)
    row = table[table.step.str.contains("production", case=False)]
    assert row.decision.iloc[0].startswith("excluded by decision")
    assert cfg["prod"] is False


def test_production_is_not_offered_to_commercial():
    # Same ruling. The procedure had already dropped it here (+9.5% MAE).
    origins = M.origins_for(HIST, "Commercial", 36)
    cfg, table = select_cfg(HIST, "Commercial", origins, log=_QUIET)
    row = table[table.step.str.contains("production", case=False)]
    assert row.decision.iloc[0].startswith("excluded by decision")
    assert cfg["prod"] is False


def test_existing_steps_are_untouched_by_adding_the_production_step():
    """The new STEPS entry must be additive: every pre-existing step name,
    in its original order, is still present (nothing removed or reordered)."""
    names = [name for name, _ in STEPS]
    pre_existing = [
        "AR(1) errors", "log scale", "estimated base temperature",
        "billing lag in weather", "nonlinear cold response (HDD²)",
        "robust fit + Uri/COVID dummies", "longer window with decay",
        "apparent temperature (wind chill)",
    ]
    assert names[: len(pre_existing)] == pre_existing


def test_production_step_offers_exactly_one_new_entry():
    names = [name for name, _ in STEPS]
    assert len(names) == 9  # 8 pre-existing + exactly 1 new


# ---- _design: the unselected candidate must not change the existing design matrix ------------

def _fake_design_inputs(n=24):
    idx = pd.date_range("2022-01-01", periods=n, freq="MS")
    hdd = np.linspace(0, 20, n)
    hdd2 = hdd ** 2
    mu = pd.DataFrame({"hdd": np.full(12, 5.0), "hdd2": np.full(12, 25.0)}, index=range(1, 13))
    t0 = idx[0]
    return idx, hdd, hdd2, mu, t0


def test_design_matrix_is_unchanged_when_production_is_not_requested():
    idx, hdd, hdd2, mu, t0 = _fake_design_inputs()
    cfg = dict(BASE)
    assert cfg.get("prod") is not True
    X = _design(idx, hdd, hdd2, mu, t0, cfg)
    # 12 month dummies + HDD + trend = 14 columns for the baseline cfg
    assert X.shape == (len(idx), 14)


def test_design_matrix_gains_one_column_only_when_production_is_selected():
    idx, hdd, hdd2, mu, t0 = _fake_design_inputs()
    cfg_off = dict(BASE)
    cfg_on = {**BASE, "prod": True}
    prod = pd.Series(np.linspace(10, 12, len(idx)), index=idx)

    X_off = _design(idx, hdd, hdd2, mu, t0, cfg_off)
    X_on = _design(idx, hdd, hdd2, mu, t0, cfg_on, prod=prod)

    assert X_on.shape[1] == X_off.shape[1] + 1
    np.testing.assert_array_equal(X_on[:, :-1], X_off)
    np.testing.assert_allclose(X_on[:, -1], prod.to_numpy())


def test_design_raises_rather_than_silently_dropping_when_production_missing():
    """Asking for the production column without supplying usable data must
    raise, not silently build a smaller/garbage design matrix."""
    idx, hdd, hdd2, mu, t0 = _fake_design_inputs()
    cfg_on = {**BASE, "prod": True}
    with pytest.raises(ProductionUnavailable):
        _design(idx, hdd, hdd2, mu, t0, cfg_on, prod=None)


def test_design_raises_when_production_has_gaps_in_the_requested_window():
    idx, hdd, hdd2, mu, t0 = _fake_design_inputs()
    cfg_on = {**BASE, "prod": True}
    prod = pd.Series(np.linspace(10, 12, len(idx)), index=idx)
    prod.iloc[3] = np.nan
    with pytest.raises(ProductionUnavailable):
        _design(idx, hdd, hdd2, mu, t0, cfg_on, prod=prod)


# ---- no look-ahead: the fitting series must never reach into EIA's forecast region -------------

def test_production_history_is_truncated_at_the_last_historical_month():
    """`production_history()` is what the historical fit (`_fit_one`) uses.
    It must never extend past the current STEO release's own last historical
    month -- using EIA's in-release forecast months as a regressor on
    historical demand would contaminate the fit with EIA's forecast error."""
    hist_series = M.production_history()
    last_hist = M._last_historical_month()
    assert hist_series.index.max() <= last_hist
    assert len(hist_series) > 0


def test_production_full_may_extend_past_history_for_forecasting_only():
    """`production_full()` (forecast-generation use only) is allowed to carry
    the current release's own forward STEO outlook past `production_history`'s
    cut -- that is legitimate forward information for *generating* a demand
    forecast, not a leak into the historical *fit*."""
    hist_series = M.production_history()
    full_series = M.production_full()
    assert full_series.index.max() >= hist_series.index.max()
    # and the two agree everywhere they overlap (full is history + a tail,
    # not a different vintage of the historical values)
    common = hist_series.index.intersection(full_series.index)
    assert len(common) > 0
    np.testing.assert_allclose(hist_series.loc[common].to_numpy(), full_series.loc[common].to_numpy())


def test_production_earliest_history_is_2020_01_not_2019():
    """Verified limit from the plan: NGMPPM first appears in the jun24 STEO
    archive vintage, whose earliest month is 2020-01. Earlier vintages don't
    carry a Permian-specific marketed-gas row, so 2019 history is not
    obtainable; this pins that limit rather than silently claiming more."""
    hist_series = M.production_history()
    assert hist_series.index.min() == pd.Timestamp("2020-01-01")


# ---- graceful degradation: a missing/short production series must not crash the fit -----------

def test_missing_production_series_is_skipped_with_a_reason_not_a_crash(monkeypatch):
    def _boom():
        raise ProductionUnavailable("stub: STEO archive unreachable in this test")
    monkeypatch.setattr(M, "production_history", _boom)
    monkeypatch.setattr(M, "production_full", _boom)

    origins = M.origins_for(HIST, "Field Use", 12)
    cfg, table = select_cfg(HIST, "Field Use", origins, log=_QUIET)

    row = table[table.step.str.contains("production", case=False)]
    assert len(row) == 1
    assert row.decision.iloc[0].startswith("skipped")
    assert "stub: STEO archive unreachable" in row.decision.iloc[0]
    # the rest of the selection must still have run to completion
    assert len(table) == len(STEPS) + 1
    assert cfg is not None


def test_too_short_a_production_overlap_is_skipped_not_fit(monkeypatch):
    """A production series that technically exists but barely overlaps the
    fitting window (e.g. a near-empty archive) must be treated the same as
    missing data -- skipped, not fit on a handful of points."""
    idx, hdd, hdd2, mu, t0 = _fake_design_inputs(n=24)
    short_prod = pd.Series(np.linspace(10, 12, 3), index=idx[-3:])  # only 3 of 24 months

    def _short_history():
        return short_prod

    monkeypatch.setattr(M, "production_history", _short_history)

    origins = M.origins_for(HIST, "Field Use", 12)
    cfg, table = select_cfg(HIST, "Field Use", origins, log=_QUIET)
    row = table[table.step.str.contains("production", case=False)]
    assert row.decision.iloc[0].startswith("skipped")


def test_baseline_and_other_steps_never_touch_the_network():
    """Evaluating any step other than the production one, or the baseline,
    must not call production_history/production_full at all -- so the 14
    pre-existing tests (and every other component's selection) are
    unaffected by this task, byte-identical to before."""
    import permian.model as model_mod

    calls = []
    orig_hist = model_mod.production_history
    orig_full = model_mod.production_full

    def _tracked_hist():
        calls.append("history")
        return orig_hist()

    def _tracked_full():
        calls.append("full")
        return orig_full()

    cfg = dict(BASE)
    # Score the baseline cfg and one ordinary (non-production) step option
    # directly -- neither should ever reach for production data.
    import permian.model as m
    m.production_history = _tracked_hist
    m.production_full = _tracked_full
    try:
        m.score_cfg(HIST, "Residential", cfg, ORIGINS[:6], K=6)
        m.score_cfg(HIST, "Residential", {**cfg, "log": True}, ORIGINS[:6], K=6)
    finally:
        m.production_history = orig_hist
        m.production_full = orig_full

    assert calls == []
