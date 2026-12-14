"""A SimHub session must keep its reference lap — the position jitter is not a jump.

Found while integrating G7 (v0.3.7). The SimHub source reports `lap_dist_m` with metre-ish jitter, so
`LapTrace` drops ~1,500 samples per lap as "stale while driving" with **no cut and no forward jump**
(`cut_rows = 0`, `jump_forward = None`). `_not_lap_reason` used to call any lap with many such drops
"the recording jumped inside this lap", which disqualified **every** lap of the Imola SimHub session:
`best_lap` then raised, the report fell back to the `session.json` table, and the page said "no corner
analysis" for a session whose laps are perfectly usable. The rule now needs a change of place
(`cut_rows`) or a step the car could not drive (`jump_forward`), which is the evidence G7 defined.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from real_drives import drive, needs

from analysis.report import build_report

REPO = Path(__file__).resolve().parents[1]
SIMHUB_IMOLA = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")
CRASHY = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")

needs_simhub = needs(SIMHUB_IMOLA, "the Imola SimHub recording")
needs_crashy = needs(CRASHY, "the 2026-11-29 16:03 recording")


@needs_simhub
def test_a_simhub_session_keeps_its_reference_lap() -> None:
    report = build_report(SIMHUB_IMOLA)
    assert report["reference_lap"] is not None, "a SimHub session lost its reference lap"
    assert report["reference_lap"] == 3              # 118.869 s, the fastest valid lap
    assert not [note for note in report.get("notes") or [] if "no complete lap" in str(note)]
    # the analysis runs: a non-reference lap carries corners
    with_corners = [entry for entry in report["per_lap"] if entry.get("corners")]
    assert with_corners, "no corner analysis on a SimHub session"
    assert len(with_corners[0]["corners"]) > 5


@needs_simhub
def test_the_reported_time_of_a_simhub_lap_is_its_own() -> None:
    report = build_report(SIMHUB_IMOLA)
    lap = next(entry for entry in report["laps"] if entry["number"] == 5)
    # the game's own 154.018 s (native) / 154.012 s (SimHub); the source reads 153.994 s off the rows.
    # What matters is that it is the whole lap and not a fragment: the v0.3.5 cut showed 140.622 s.
    assert lap["time_s"] == pytest.approx(154.0, abs=0.05)
    assert lap["coverage"] == pytest.approx(1.0, abs=0.01)
    assert lap["valid"] is True


@needs_crashy
def test_a_real_restart_still_reads_as_a_jump() -> None:
    """The rule must not be weakened into silence: the 16:03 lap 7 lost 9,142 rows to a restart."""
    report = build_report(CRASHY)
    lap = next(entry for entry in report["laps"] if entry["number"] == 7)
    assert "jumped" in (lap.get("not_a_lap") or ""), lap.get("not_a_lap")
    assert report["reference_lap"] == 10
