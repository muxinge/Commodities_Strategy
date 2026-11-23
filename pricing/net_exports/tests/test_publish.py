"""The published chart and summary exist, and their numbers come from the run.

Four tests, deliberately. The dispatch itself is covered by
`test_forecast.py`; what is new here is a publishing step that can fail in
two ways -- by writing nothing, and by writing a number that was true of some
earlier run.

The dispatch frame is built from a synthetic balance rather than from
`pricing/runs`, because those files belong to the other components and move
under this suite.
"""
import datetime
import json

import pandas as pd
import pytest

import capacity
import contract
import forecast
import publish

TODAY = datetime.date(2026, 11, 21)   # pins the capacity survey; see publish.py


def _frame(binding: bool = True):
    """A nine-scenario dispatch over three months, bound or slack to order."""
    months = pd.period_range("2026-12", "2027-02", freq="M")
    cap = capacity.monthly(str(months[0]), str(months[-1]), today=TODAY)
    level = float(cap.iloc[0]) + (4.0 if binding else -4.0)

    def frame_of(base):
        return pd.DataFrame(
            {s: base + 0.1 * i for i, s in enumerate(contract.SCENARIOS)},
            index=months,
        )

    return forecast.dispatch_scenarios(
        frame_of(level + 2.0), frame_of(2.0), frame_of(0.0), cap
    )


def _history():
    months = pd.period_range("2024-09", "2026-08", freq="M")
    cap = capacity.monthly(str(months[0]), str(months[-1]), today=TODAY)
    wants = pd.Series(
        [20.0 + 0.05 * i for i in range(len(months))],
        index=pd.to_datetime([f"{m}-01" for m in months]),
    )
    out = pd.DataFrame({"wants_to_leave": wants})
    out["capacity"] = cap.to_numpy()
    out["headroom"] = out["capacity"] - out["wants_to_leave"]
    return out


def test_the_run_writes_a_chart(tmp_path):
    publish.chart(_frame(), _history(), tmp_path / "net_exports.png")
    assert (tmp_path / "net_exports.png").stat().st_size > 10_000


def test_the_summary_carries_the_keys_a_reader_needs():
    body = publish.summary(_frame(), today=TODAY, source_vintage="2026-08-01",
                           hist=_history())
    for key in ("component", "months", "base_bcf_d", "scenario_spread_bcf_d",
                "method", "validated", "validated_reason", "limits"):
        assert key in body, key
    assert body["component"] == "NetExports"
    assert body["validated"] is False
    assert body["validated_reason"]
    assert body["limits"] and all(isinstance(x, str) for x in body["limits"])


def test_the_limits_name_what_the_component_cannot_see():
    """The three gaps a reader has to be told about, with measured figures.

    Maintenance covers two interstates; the Gulf Coast swing route publishes
    nothing; and documented additions inside the window are excluded from
    the capacity series. Each number is recomputed here from the same
    modules, so a literal pasted into `_limits` fails this.
    """
    frame = _frame()
    body = publish.summary(frame, today=TODAY, source_vintage="2026-08-01",
                           hist=_history())
    joined = " ".join(body["limits"])
    visible = maintenance_visible = (
        publish.maintenance.EPNG_BCF_D + publish.maintenance.TRANSWESTERN_BCF_D
    )
    assert f"{visible:.1f} of {capacity.anchor_total():.3f} Bcf/d" in joined
    assert f"{visible / capacity.anchor_total():.1%}" in joined
    assert f"{publish.maintenance.GULF_COAST_SWING_BCF_D:.3f} Bcf/d Gulf Coast" in joined
    unmodelled = capacity.unmodelled_additions(
        frame.index.get_level_values("period").max()
    )
    assert f"{unmodelled:.1f} Bcf/d of documented additions" in joined
    assert maintenance_visible > 0


def test_a_degenerate_band_is_reported_as_measured_not_assumed():
    """When every scenario binds the published spread is zero, and the
    summary has to say so AND say where the spread went. When nothing binds
    the same code must report a real band instead."""
    bound = publish.summary(_frame(binding=True), today=TODAY,
                            source_vintage="2026-08-01")
    slack = publish.summary(_frame(binding=False), today=TODAY,
                            source_vintage="2026-08-01")
    assert bound["scenario_spread_bcf_d"]["net_exports"]["degenerate"] is True
    assert bound["scenario_spread_bcf_d"]["wants_to_leave"]["mean_width"] > 0
    assert "DEGENERATE" in bound["validated_reason"]
    assert slack["scenario_spread_bcf_d"]["net_exports"]["degenerate"] is False
    assert "DEGENERATE" not in slack["validated_reason"]


def test_the_summary_is_written_to_disk_exactly_as_returned(tmp_path):
    """`run` is not exercised here: it reads the other components' live
    contract files, which move under this suite. What has to hold is that
    the dict a caller sees is the file a reader opens."""
    frame = _frame()
    body = publish.summary(frame, today=TODAY, source_vintage="2026-08-01",
                           hist=_history(), path=tmp_path / "summary.json")
    written = json.loads((tmp_path / "summary.json").read_text())
    assert written == body
    assert written["months"] == [str(p) for p in
                                 frame.index.get_level_values("period").unique()]
