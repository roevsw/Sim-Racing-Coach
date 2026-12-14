"""E3 — a finished folder explains its own laps, on read, without being touched.

The driver's complaint has three parts and each has a test here:

* a folder written **before** the classifier existed carries `"reason": null` on every lap, and
  the page could therefore say `invalid` and nothing more (16:03 crash drive: 13 laps, no reason);
* the reason must survive a `raw.csv.gz` that is **shorter than `session.json`** — the same drive's
  stream stops 847 rows into lap 8, which is what defeated `ingest.recorder._apply_lap_reasons`
  (`len(boundaries) != len(meta.laps)` → no reason on any lap);
* a lap must be classified **when it closes**, not when the session does.

Everything is built from rows, never from a recording, except where a test says `needs_real`.
"""

from __future__ import annotations

import csv
import gzip
import json
import time
from pathlib import Path

import pytest
from real_drives import drive, needs, require_stream

from core.contract import Frame, SessionMeta
from core.csvio import write_csv
from ingest.recorder import Recorder
from laps import read as laps_read

TRACK_M = 20_000.0        # the crash must sit far from both pit-lane windows

#: what `classify_lap` reads. A real lap file carries 42+ columns; these are the ones the verdict
#: is made of, and a source that does not provide one is skipped and named (§13 D1/D2).
COLUMNS = ["t_s", "lap", "lap_dist_m", "speed_kmh", "throttle", "brake", "gear", "lap_valid",
           "long_g", "lat_g", "yaw_rate_dps",
           "terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr",
           "aero_damage", "suspension_damage_fr"]

REAL = {
    "crash": drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2"),
    "clean": drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3"),
}
needs_real = needs(REAL["crash"], "the 2026-11-29 16:03 recording")


# ------------------------------------------------------------------------------------------------
# rows, and a folder built out of them
# ------------------------------------------------------------------------------------------------
def row(t: float, d: float, v: float, *, lap: int = 1, **extra) -> dict:
    base = {"t_s": round(t, 6), "lap": lap, "lap_dist_m": round(d, 3), "speed_kmh": v,
            "throttle": 0.0, "brake": 0.0, "gear": 3, "lap_valid": 1,
            "long_g": 0.0, "lat_g": 0.0, "yaw_rate_dps": 0.0,
            "terrain_fl": 0, "terrain_fr": 0, "terrain_rl": 0, "terrain_rr": 0,
            "aero_damage": 0.0, "suspension_damage_fr": 0.0}
    base.update(extra)
    return base


def drive(t0: float, d0: float, v_kmh: float, seconds: float, *, dt: float = 0.1,
          **extra) -> list[dict]:
    out, d = [], d0
    for index in range(int(round(seconds / dt)) + 1):
        out.append(row(t0 + index * dt, d, v_kmh, **extra))
        d += v_kmh / 3.6 * dt
    return out


def standing(t0: float, d: float, seconds: float, *, v: float = 0.0, **extra) -> list[dict]:
    return [row(t0 + index * 0.1, d, v, **extra) for index in range(int(round(seconds / 0.1)) + 1)]


def crash(t0: float, d: float, *, speed_in: float = 167.0, **extra) -> list[dict]:
    """One measured impact frame, then the car at rest on the grass — the worked example's shape.

    167 → 59 km/h inside 1 s, `long_g` −13.5, `lat_g` 5.1, all four wheels on grass (terrain 7),
    and the damage step that follows it.
    """
    return [
        row(t0, d, speed_in, brake=1.0, gear=0, long_g=-0.5, **extra),
        row(t0 + 0.1, d + 4.6, 120.0, brake=1.0, gear=0, long_g=-6.0, lat_g=2.0,
            terrain_fl=7, terrain_fr=7, terrain_rl=7, terrain_rr=7, **extra),
        row(t0 + 0.2, d + 6.0, 59.0, brake=1.0, gear=0, long_g=-13.5, lat_g=5.1,
            terrain_fl=7, terrain_fr=7, terrain_rl=7, terrain_rr=7, **extra),
        row(t0 + 0.3, d + 6.4, 12.0, brake=0.4, gear=0, long_g=-4.0, lat_g=1.0,
            terrain_fl=7, terrain_fr=7, terrain_rl=7, terrain_rr=7,
            aero_damage=0.73, suspension_damage_fr=1.0, **extra),
        row(t0 + 0.4, d + 6.5, 0.0, gear=0, terrain_fl=7, terrain_fr=7, terrain_rl=7,
            terrain_rr=7, aero_damage=0.73, suspension_damage_fr=1.0, **extra),
    ]


def folder(root: Path, laps: list[dict], *, recorded: list[dict] | None = None,
           raw_laps: int | None = None, length_m: float = TRACK_M,
           raw_rows: list[dict] | None = None) -> Path:
    """Write a session folder: `session.json`, `laps/lap_NNN.csv`, and (optionally short) raw.

    `laps` is `{number: rows}`; `raw_laps` says how many of them reach `raw.csv.gz` (the 16:03
    drive's stream stops inside lap 8, so a folder where `raw_laps < len(laps)` is the real shape).
    """
    root.mkdir(parents=True, exist_ok=True)
    (root / "laps").mkdir(exist_ok=True)
    entries = recorded or [
        {"number": number, "time_s": round(rows[-1]["t_s"] - rows[0]["t_s"], 6),
         "sector_times_s": [], "valid": all(r["lap_valid"] for r in rows),
         "type": "out" if number == 1 else "timed", "conditions": {"label": "dry"}}
        for number, rows in laps.items()
    ]
    (root / "session.json").write_text(json.dumps({
        "track": "Test Ring", "layout": "GP", "car": "C", "car_class": "K",
        "date_utc": "2026-12-01T00:00:00Z", "game": "AMS2", "source": "native_ams2",
        "sample_hz": 10.0, "track_length_m": length_m, "format_version": 1,
        "laps": entries, "warnings": [],
    }, indent=2), encoding="utf-8")
    for number, rows in laps.items():
        base = rows[0]["t_s"]
        write_csv(root / "laps" / f"lap_{number:03d}.csv", COLUMNS,
                  [{**r, "t_s": round(r["t_s"] - base, 6)} for r in rows])
    if raw_laps:
        stream = raw_rows if raw_rows is not None else [
            r for number in sorted(laps)[:raw_laps] for r in laps[number]]
        with gzip.open(root / "raw.csv.gz", "wt", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(COLUMNS)
            for r in stream:
                writer.writerow(["" if r.get(c) is None else r[c] for c in COLUMNS])
    return root


def crash_then_restart_laps() -> dict[int, dict]:
    """Two laps of the 16:03 drive's shape: a crash, a stop, a reset to the pit box, an out-lap."""
    first = (drive(0.0, 9_990.0, 150.0, 4.0)
             + crash(4.1, 10_156.0)
             + standing(4.5, 10_162.5, 3.0, terrain_fl=7, terrain_fr=7, terrain_rl=7,
                        terrain_rr=7, aero_damage=0.73, suspension_damage_fr=1.0, lap_valid=0))
    # the reset: 6 s of nothing, then the car in the pit box, stationary (the restart signature)
    second = standing(first[-1]["t_s"] + 6.1, 300.0, 1.0, lap_valid=0) + drive(
        first[-1]["t_s"] + 7.2, 300.0, 90.0, 40.0, lap_valid=0)
    for r in first:
        r["lap"] = 1
    for r in second:
        r["lap"] = 2
    return {1: first, 2: second}


# ------------------------------------------------------------------------------------------------
# 1. the words: crashed, restarted
# ------------------------------------------------------------------------------------------------
def test_an_out_lap_that_crashed_and_was_restarted_is_named_by_both_words(tmp_path: Path) -> None:
    root = folder(tmp_path / "s", crash_then_restart_laps(), raw_laps=2)
    verdicts = laps_read.classify_folder(root)
    first, second = verdicts.verdicts
    assert verdicts.source[1] == laps_read.RAW
    assert first.reason == "crashed_restart"
    assert first.label == "invalid – crashed, restarted"
    assert first.valid is False and first.usable is False
    # the crash is before the reset, so its evidence is there and the reset is there too
    assert first.evidence["crash_before_restart"]["min_long_g"] == pytest.approx(-13.5, abs=0.01)
    assert first.evidence["ends_in_restart"]
    # ...and the lap after it is the warm-up out-lap, which nothing inside that lap can say
    assert second.reason == "warm_up"
    assert second.type == "out"
    assert second.evidence["after_restart"]["starts_at_m"] == pytest.approx(300.0, abs=0.5)
    assert second.evidence["after_restart"]["why"] == "the previous lap ended in a session restart"


def test_a_restart_with_nothing_before_it_is_only_a_restart(tmp_path: Path) -> None:
    """The 11:34 drive: the car idles at 872 m, 8.9 s of nothing, then 297.6 m and 0 km/h."""
    rows = standing(0.0, 872.078, 2.6, v=0.5) + [row(11.57, 297.601, 0.0)] \
        + drive(11.67, 297.601, 90.0, 40.0)
    root = folder(tmp_path / "s", {1: rows}, raw_laps=1)
    verdict = laps_read.classify_folder(root).verdicts[0]
    assert verdict.reason == "restart", verdict.evidence
    assert verdict.label == "restart"
    assert "crash_before_restart" not in verdict.evidence


# ------------------------------------------------------------------------------------------------
# 2. the stream can be shorter than the session — the 16:03 folder's actual shape
# ------------------------------------------------------------------------------------------------
def test_a_stream_shorter_than_the_session_falls_back_to_the_lap_files(tmp_path: Path) -> None:
    laps = crash_then_restart_laps()
    third = drive(0.0, 1.0, 140.0, 28.0)
    for r in third:
        r["lap"] = 3
    laps[3] = third
    # the stream stops 4 s into lap 3, exactly as the real one stops inside lap 8
    cut = [r for r in third if r["t_s"] <= 4.0]
    root = folder(tmp_path / "s", laps, raw_laps=2,
                  raw_rows=[r for n in (1, 2) for r in laps[n]] + cut)
    verdicts = laps_read.classify_folder(root)
    assert verdicts.source[1] == laps_read.RAW
    assert verdicts.source[3] == laps_read.LAP_FILE
    assert any("stops 4.000 s into lap 3" in note for note in verdicts.notes), verdicts.notes
    assert verdicts.verdicts[2].reason is None       # a clean timed lap, read from its own file
    assert verdicts.verdicts[2].readable is True


def test_a_folder_with_no_stream_is_read_from_its_lap_files(tmp_path: Path) -> None:
    """Without the stream, the reader still classifies — and says what it could no longer see.

    This is the honest limit, measured on the same fixture: a reset that lands on a lap boundary
    leaves *nothing* behind in either lap file (the reset row belongs to the next lap, and `t_s` is
    rebased per lap), so lap 1 reads as the out-lap it looks like. The reader names its source for
    every lap, and the note says the stream is missing, so the report can be read for what it is.
    """
    root = folder(tmp_path / "s", crash_then_restart_laps(), raw_laps=None)
    verdicts = laps_read.classify_folder(root)
    assert all(source == laps_read.LAP_FILE for source in verdicts.source.values())
    assert any("raw.csv.gz is not in this folder" in note for note in verdicts.notes)
    first, second = verdicts.verdicts
    assert first.readable is True and first.valid is False
    assert first.reason is not None                    # never presented as a clean lap
    assert second.reason is not None


# ------------------------------------------------------------------------------------------------
# 3. additive: a reason the recording already carries is never erased
# ------------------------------------------------------------------------------------------------
def test_a_reason_the_recording_already_carries_is_never_erased(tmp_path: Path) -> None:
    rows = drive(0.0, 1.0, 140.0, 30.0)
    recorded = [{"number": 1, "time_s": 30.0, "sector_times_s": [], "valid": False,
                 "type": "in", "conditions": {}, "reason": "pit_entry"}]
    root = folder(tmp_path / "s", {1: rows}, recorded=recorded, raw_laps=1)
    verdicts = laps_read.classify_folder(root)
    # the reader found nothing wrong with the rows; the read must not answer "no reason"
    assert verdicts.verdicts[0].reason is None
    # and where the reader *does* have a reason, it still may not overrule the recording
    from analysis.report import _read_reasons
    merged, labels = _read_reasons(root, {1: "pit_entry"})
    assert merged == {1: "pit_entry"} and labels == {}


# ------------------------------------------------------------------------------------------------
# 4. it reads, and nothing else
# ------------------------------------------------------------------------------------------------
def snapshot(root: Path) -> dict[str, tuple[int, int]]:
    """Every file under `root` except the lap column stores (design 2026-12-03 §3 A).

    `laps/lap_NNN.colz` is **derived** from the lap file beside it — it is stamped with that file's
    size and mtime and is rebuilt whenever the two disagree, so it can never say anything the record
    does not. A missing one is written on the first read, which is the design's rule for the drives
    already on disk; the *record* (`session.json`, `raw.csv.gz`, `laps/*.csv`) is never touched, and
    that is what this snapshot is here to prove.
    """
    return {str(path.relative_to(root)): (path.stat().st_size, path.stat().st_mtime_ns)
            for path in sorted(root.rglob("*"))
            if path.is_file() and path.suffix != ".colz"}


def test_the_read_does_not_write(tmp_path: Path) -> None:
    root = folder(tmp_path / "s", crash_then_restart_laps(), raw_laps=2)
    before = snapshot(root)
    laps_read.classify_folder(root, use_cache=False)
    assert snapshot(root) == before


def test_a_folder_with_nothing_to_read_is_not_an_exception(tmp_path: Path) -> None:
    root = tmp_path / "empty"
    root.mkdir()
    verdicts = laps_read.classify_folder(root)
    assert verdicts.verdicts == []
    assert any("session.json could not be read" in note for note in verdicts.notes)


def test_the_cache_holds_one_folder_until_the_folder_changes(tmp_path: Path) -> None:
    root = folder(tmp_path / "s", crash_then_restart_laps(), raw_laps=2)
    first = laps_read.classify_folder(root)
    assert laps_read.classify_folder(root) is first
    time.sleep(0.002)
    (root / "session.json").write_text((root / "session.json").read_text(encoding="utf-8"),
                                       encoding="utf-8")
    assert laps_read.classify_folder(root) is not first


def test_the_shapes_the_page_and_session_json_want(tmp_path: Path) -> None:
    root = folder(tmp_path / "s", crash_then_restart_laps(), raw_laps=2)
    assert laps_read.reasons_for(root) == {1: "crashed_restart", 2: "warm_up"}
    assert laps_read.lap_labels(root) == {1: "invalid – crashed, restarted",
                                          2: "invalid – warm-up / out-lap"}
    payload = laps_read.classify_folder(root).to_dict()
    json.dumps(payload)                                    # no NaN, no set, no dataclass


# ------------------------------------------------------------------------------------------------
# 5. the page: a folder whose session.json has no reason still shows one
# ------------------------------------------------------------------------------------------------
def test_the_page_shows_the_reason_for_a_folder_that_has_none(tmp_path: Path) -> None:
    from analysis.report import build_report
    from core.serve import _validity_cell

    root = folder(tmp_path / "s", crash_then_restart_laps(), raw_laps=2)
    payload = json.loads((root / "session.json").read_text(encoding="utf-8"))
    assert all("reason" not in lap or lap["reason"] is None for lap in payload["laps"])
    before = snapshot(root)

    report = build_report(root)
    assert snapshot(root) == before              # the page read the folder, it did not touch it
    cells = {lap["number"]: _validity_cell(lap) for lap in report["laps"]}
    # G16a: the validity column states what **both** readers can prove. The crash that only the
    # full read infers is not it — History's lean read cannot see it, and one lap may not read two
    # ways. The restart is what both see, so that is the cell; the crash keeps its own sentence in
    # `reason_label` (below) and in the findings column, where the page names it.
    assert cells.get(1) == "invalid – restart", report["laps"]
    assert report["laps"][0]["reason_label"] == "invalid – crashed, restarted", report["laps"]
    assert cells.get(2) == "invalid – warm-up / out-lap", report["laps"]


# ------------------------------------------------------------------------------------------------
# 6. the live path: each lap is classified when it closes (E3)
# ------------------------------------------------------------------------------------------------
def _meta() -> SessionMeta:
    return SessionMeta(track="Test Ring", layout="GP", car="C", car_class="K",
                       date_utc="2026-12-01T00:00:00Z", game="AMS2", source="native_ams2",
                       sample_hz=10.0, track_length_m=TRACK_M)


def _frames(rows: list[dict]) -> list[Frame]:
    return [Frame(t_s=r["t_s"],
                  values={k: v for k, v in r.items() if k not in ("t_s", "lap")},
                  lap=r["lap"]) for r in rows]


def test_the_recorder_classifies_a_lap_when_it_closes_not_when_the_session_does(
        tmp_path: Path) -> None:
    laps = crash_then_restart_laps()
    surface = sorted((r["t_s"], r["lap"]) for r in laps[1] + laps[2])
    rows = sorted(laps[1] + laps[2], key=lambda r: r["t_s"])
    for r in rows:
        del r["lap"]
    for r, (_when, number) in zip(rows, surface):
        r["lap"] = number
    recorder = Recorder(tmp_path / "sessions", _meta(), {"channels": {}})
    try:
        for frame in _frames(rows):
            recorder.add(frame)
        # the first lap is on disk before `close()`; poll like a page would
        deadline = time.time() + 10.0
        first = None
        while time.time() < deadline:
            try:
                recorded = json.loads((recorder.folder.root / "session.json").read_text(
                    encoding="utf-8"))["laps"]
            except (OSError, ValueError):
                recorded = []
            if recorded:
                first = recorded[0]
                break
            time.sleep(0.02)
        assert first is not None, "lap 1 never reached session.json"
        assert first["reason"] == "crashed_restart", first
        assert first["type"] == "out"
    finally:
        recorder.close()


@needs_real
def test_the_1603_crash_drive_reads_the_way_the_driver_asked() -> None:
    verdicts = laps_read.classify_folder(REAL["crash"])
    # the reader reports the stream's *segments* (F3 cuts recorded lap 7 at the Kallenhard restart,
    # so there are 14 of them for 13 recorded laps); `reasons()` keys them back onto the recorded
    # lap numbers the driver and the lap files use.
    reasons = verdicts.reasons()
    assert reasons[1] == "crashed_restart"
    assert reasons[2] == "warm_up"
    for clean in (3, 4, 9, 10, 11):
        assert reasons.get(clean) is None, (clean, reasons.get(clean))
    assert reasons[5] == "pit_entry"
    assert reasons[6] == "pit_exit"
    # the Kallenhard crash of 2026-11-29_crash-kallenhard.md is in lap 7 at 10,498.1 m
    assert reasons[7] == "crashed_restart"
    assert verdicts.by_number()[7].evidence["crash_before_restart"]["min_long_g"] == \
        pytest.approx(-204.374, abs=0.01)
    # ...and this folder's stream really is shorter than its session, which is why the note exists
    # the stream ends inside a lap and the splitter now cuts it at the second restart too, so how
    # many laps come from raw.csv.gz depends on that rule; what must hold is that the report says so
    assert any("raw.csv.gz" in note and ("does not line up" in note or "stops" in note)
               for note in verdicts.notes), verdicts.notes


@needs_real
def test_the_1134_clean_drive_reads_a_plain_restart() -> None:
    """Five segments since F3 — the 2.6 s fragment, then the 493.2 s warm-up out-lap — and the
    recorded lap numbers still read restart, clean, clean, incomplete."""
    # the five segments *are* the stream's: without it the folder reads its four lap records
    require_stream(REAL["clean"], "the 2026-11-29 11:34 recording")
    folder = laps_read.classify_folder(REAL["clean"])
    reasons = folder.reasons()
    assert reasons[1] == "restart"
    assert reasons.get(2) is None and reasons.get(3) is None and reasons.get(4) is None
    # the segmentation itself: 5 laps, and the warm-up out-lap is *reported* lap 2, recorded lap 1
    assert [v.number for v in folder.verdicts] == [1, 2, 3, 4, 5]
    assert folder.recorded == {1: 1, 2: 1, 3: 2, 4: 3, 5: 4}
    assert folder.verdicts[1].reason == "warm_up" and folder.verdicts[1].type == "out"
