"""The analysis pipeline on a synthetic session, so the suite runs on the driver's machine too.

`tests/test_timeloss.py` checks the arithmetic against the real Nordschleife recording (42 MB, not
shipped); this file checks that the same path works from a folder the test suite builds itself, that
the report is additive, and that a session with no corners still answers instead of raising.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analysis.report import build_report
from ingest.synthetic import SyntheticTrack, write_session


def _session(tmp_path: Path, **kwargs) -> Path:
    track = SyntheticTrack("Analysis Ring", "GP", 4_300.0, 4, corners=10, corner_radius_m=14.0, **kwargs)
    return write_session(tmp_path / "sessions", track, laps=3, hz=30.0)


def test_the_report_names_a_reference_lap_and_every_lap_carries_its_delta(tmp_path: Path) -> None:
    folder = _session(tmp_path)
    report = build_report(folder)
    # a synthetic circuit has no corner-name table, which the report says; that is not degradation
    assert all(note.startswith("corner names") for note in report["notes"]), report["notes"]
    assert report["reference_lap"] is not None
    reference = next(lap for lap in report["laps"] if lap["reference"])
    assert reference["type"] == "timed" and reference["delta_s"] == 0.0
    for lap in report["laps"]:
        if lap["type"] == "timed":
            assert lap["delta_s"] is not None
        else:
            assert lap["delta_s"] is None, "an out/in lap is not a lap time to compare"


def test_the_corner_losses_add_up_to_the_lap_delta(tmp_path: Path) -> None:
    """CONTRACT §7: a corner table that does not explain the time is not allowed on the page."""
    report = build_report(_session(tmp_path))
    assert report["corners"], "no corners detected on a track built with ten of them"
    compared = [entry for entry in report["per_lap"] if entry.get("summary")]
    assert compared, "no lap was compared against the reference"
    for entry in compared:
        summary = entry["summary"]
        assert summary["corners_s"] + summary["between_s"] == pytest.approx(summary["total_s"], abs=0.002)
        assert summary["residual_s"] == pytest.approx(0.0, abs=1e-6)
        assert all(corner["differences"] or corner["time_lost_s"] is not None for corner in entry["corners"])
        braked = [corner for corner in entry["corners"] if corner.get("brake_point_m") is not None]
        assert braked, "no corner on this track has a braking point: the page would show '—' everywhere"
        for corner in entry["corners"]:
            zone = corner["zones"]["brake"]
            if corner.get("brake_point_m") is not None:
                assert zone["brake_point_m"] == corner["brake_point_m"], \
                    "the brake column must show the corner's braking point (rig D3)"
            assert "apex" in corner["zones"] and "exit" in corner["zones"]


def test_a_report_without_corner_analysis_still_answers(tmp_path: Path, monkeypatch) -> None:
    """The page must degrade, not break, when the analysis module is not in the build."""
    import analysis.report as report_module

    monkeypatch.setattr(report_module, "_optional", lambda name: None)
    folder = _session(tmp_path)
    report = build_report(folder)
    assert report["laps"], "the laps must still be there"
    assert report["corners"] == []
    assert any("not installed" in note for note in report["notes"])


def test_the_report_of_a_folder_without_laps_says_so(tmp_path: Path) -> None:
    folder = tmp_path / "sessions" / "2026-01-01_0000_ams2_empty"
    folder.mkdir(parents=True)
    (folder / "session.json").write_text('{"track": "X", "laps": []}', encoding="utf-8")
    report = build_report(folder)
    assert report["laps"] == []
    assert report["notes"]


def test_a_fragment_lap_is_not_the_sessions_best(tmp_path: Path) -> None:
    """`/api/sessions` called the 1134 folder's 25 s in-lap its best because the file types it timed."""
    from core.session import summary

    folder = tmp_path / "sessions" / "2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3"
    folder.mkdir(parents=True)
    (folder / "session.json").write_text(json.dumps({
        "game": "AMS2", "track": "Nurburgring_2020", "layout": "Nordschleife_2025_24hr",
        "car": "Formula HiTech Gen1 Model3", "car_class": "F-Hitech_Gen1",
        "date_utc": "2026-11-29T11:34:43Z", "source": "native_ams2", "sample_hz": 43.68,
        "track_length_m": 0.0, "format_version": 1,
        "laps": [
            {"number": 1, "type": "out", "time_s": 504.795, "valid": False, "sector_times_s": []},
            {"number": 2, "type": "timed", "time_s": 494.573, "valid": True, "sector_times_s": []},
            {"number": 3, "type": "timed", "time_s": 482.200, "valid": True, "sector_times_s": []},
            {"number": 4, "type": "timed", "time_s": 25.329, "valid": True, "sector_times_s": []},
        ],
    }), encoding="utf-8")
    assert summary(folder)["best_lap_s"] == 482.2


def test_one_unreadable_lap_does_not_hide_the_others(tmp_path: Path) -> None:
    """Rig D1: on the crash-and-restart drive one 10,841-row lap file made the whole page an error."""
    folder = _session(tmp_path)
    (folder / "laps" / "lap_002.csv").write_text("t_s,lap_dist_m\n0,0\n", encoding="utf-8")
    report = build_report(folder)
    assert [lap["number"] for lap in report["laps"]] == [1, 3], "the readable laps must survive"
    # G8 leftover: the bad lap is named by its number — a page sentence never carries a file name
    # or a path, and the file's own failure stays in `unreadable`
    assert any("lap 2" in note for note in report["notes"]), "the bad lap must be named"
    assert all("lap_002.csv" not in note for note in report["notes"])
    assert report["reference_lap"] is not None
    assert any(entry.get("summary") for entry in report["per_lap"]), "the good laps must be compared"


def test_a_lap_reason_reaches_the_report_and_the_page(tmp_path: Path) -> None:
    """C1: `invalid – pit entry` on the page, not a bare `invalid`."""
    from core.serve import _report_body

    folder = _session(tmp_path)
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    meta["laps"][1]["valid"] = False
    meta["laps"][1]["reason"] = "pit_entry"
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")

    report = build_report(folder)
    lap = next(item for item in report["laps"] if item["number"] == 2)
    assert lap["valid"] is False and lap["reason"] == "pit_entry"
    assert "invalid – pit entry" in _report_body(report, None)


def test_a_sub_metre_step_back_does_not_discard_the_lap(tmp_path: Path) -> None:
    """E1: the 16:03 drive's best lap ended 0.209 m behind and was thrown away as unreadable."""
    from analysis import timeloss

    rows = []
    for index in range(200):
        rows.append({"t_s": index * 0.02, "lap_dist_m": 1.0 + index * 10.0,
                     "speed_kmh": 100.0})
    rows[-1]["lap_dist_m"] = rows[-2]["lap_dist_m"] - 0.21      # the noise that killed 20,822 rows
    trace = timeloss.LapTrace.from_rows(rows, number=10, track_length_m=2_000.0)
    assert trace.span_m > 1_900, "a 0.21 m step back cost the lap"
    # the noisy sample is dropped, so the clock spans 198 intervals, not 199
    assert trace.driven_s == pytest.approx(198 * 0.02, abs=1e-6)

    # a real jump is still a cut: a restart leaves the prefix behind
    for index in range(100, 200):
        rows[index]["lap_dist_m"] = 40.0 + (index - 100) * 10.0
    cut = timeloss.LapTrace.from_rows(rows, number=1, track_length_m=2_000.0)
    assert cut.span_m < 1_100, "a real backwards jump must still cut the lap"
