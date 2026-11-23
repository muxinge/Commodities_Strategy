"""The published chart and summary exist, and their numbers come from the run.

Deliberately small. The point is not to re-test the model -- `model/tests`
does that -- but to catch the two ways this publishing step fails: it writes
nothing, or it writes a number that was true of some older run.
"""
import json
import sys
from pathlib import Path

import pytest

COMPONENT_DIR = Path(__file__).resolve().parents[1]
if str(COMPONENT_DIR) not in sys.path:
    sys.path.insert(0, str(COMPONENT_DIR))

import publish  # noqa: E402


@pytest.fixture(scope="module")
def frames():
    return publish.forward(), publish.observed(36)


def test_the_run_writes_a_chart_and_a_summary(tmp_path, frames):
    fwd, hist = frames
    publish.chart(fwd, hist, tmp_path / "rci_fielduse.png")
    assert (tmp_path / "rci_fielduse.png").stat().st_size > 10_000


def test_the_summary_carries_the_keys_a_reader_needs(frames):
    fwd, hist = frames
    body = publish.summary(fwd, hist)
    for key in ("component", "months", "base_bcf_d", "scenario_spread_bcf_d",
                "method", "validated", "validated_reason", "limits"):
        assert key in body, key
    assert body["validated"] is False
    assert body["limits"] and all(isinstance(x, str) for x in body["limits"])
    assert set(body["base_bcf_d"]) >= {"total", "FieldUse", "Industrial",
                                       "Residential", "Commercial"}


def test_every_published_figure_is_measured_from_the_frame(frames):
    """The guard against a stale number in a published string.

    The band width, the field-use share and the month list are all recomputed
    here from the same frames, and they have to agree with what the summary
    says. A literal pasted into `_limits` or `_validated_reason` fails this
    the moment the contract file moves.
    """
    fwd, hist = frames
    body = publish.summary(fwd, hist)
    band = publish._band(fwd)
    assert body["months"] == [str(p) for p in band["period"]]
    assert body["scenario_spread_bcf_d"]["mean_width"] == pytest.approx(
        float(band["width"].mean()), abs=5e-5
    )
    share = publish._field_use_share(fwd)["base_share"]
    assert f"{share:.1%}" in body["limits"][0]
    assert f"{float(band['width'].mean()):.3f}" in body["validated_reason"]


def test_the_cli_writes_both_files(tmp_path):
    body = publish.run(out=tmp_path)
    assert (tmp_path / "rci_fielduse.png").exists()
    written = json.loads((tmp_path / "summary.json").read_text())
    assert written["validated"] is False
    assert written["months"] == body["months"]
