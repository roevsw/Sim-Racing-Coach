"""G8 — the pit-start lap, the crash the game hid, and the empty session folder.

FIX-LIST 13 item G8, from the Imola rig report (2026-11-30, §2.2–2.3). Three separate defects,
each with the evidence the rig measured:

(a) **The pit-start lap 1 is an out-lap.** Native types it `timed, crashed`, SimHub types the same
    lap `out, pit_exit`; it began in the pit box 28 m after the line and its rows end 1,562 m
    later, at the 86.033 s `session.json` records. Two older pit-lane tests both need an event
    *inside* the lap (a `lap_valid` flip at the line, or a standstill of 10 s or more), and a
    recording that opens with the car rolling out of the box has neither, so the lap fell through
    to `timed`. The rule added here reads the speed at the line instead — a crossing is a car at
    racing speed, a pit exit is a car at pit-lane speed — and it is proved against the four
    measured first rows of both Nordschleife drives, so no lap of either drive moves.

(b) **A lap the game invalidated and the analysis crashed must name the crash.** Imola laps 2/6/7
    read `game_invalid` natively and `crashed` through SimHub. The cause the app knows is in
    `analysis/crash.py`; the validity column now says `invalid – crashed at <corner>` while the
    game's own verdict stays in the evidence (`reason_detail`).

(c) **No session before its identity is known.** A 435-byte SimHub folder with no laps was opened
    just before the real one, 4 s apart, and shows on History. The open gate now requires the four
    identity fields and a frame that carries a distance.

**The Imola recording is not in the repository.** Everything the Imola rows say here is built from
the numbers the rig report quotes (28 m → 1,562 m, 86.033 s, 4,912.52 m, the crash reason), and every
such fixture says so; what *is* real in this file is the two 2026-11-29 Nordschleife drives (11:34
clean, 16:03 crash/restart/pit), which is where "no lap moves" and the `game_invalid` + crash case
are measured rather than constructed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from real_drives import drive, needs

HERE = Path(__file__).resolve().parents[1]
REPO = HERE
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from analysis.report import apply_crash_labels, build_report      # noqa: E402
from core.contract import Frame, SourceStatus                      # noqa: E402
from core.session import read_json                                 # noqa: E402
from ingest.service import RecorderService, identity_missing       # noqa: E402
from laps import classify                                          # noqa: E402
from laps.split import paused_seconds                              # noqa: E402

CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
CRASH = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
NORD_LENGTH_M = 25_389.482421875

needs_clean = needs(CLEAN, "the 2026-11-29 11:34 recording")
needs_crash = needs(CRASH, "the 2026-11-29 16:03 recording")

#: The Imola drive's own numbers (rig report §1 and §2.2). `ImolaAMS2` / `Imola_GP_2005`.
IMOLA_LENGTH_M = 4_912.52
IMOLA_BOX_M = 28.0          # where lap 1's rows begin: the pit box, 28 m after the line
IMOLA_END_M = 1_562.0       # ... and where they end
IMOLA_LAP_S = 86.033        # session.json's own time for that lap


# ----------------------------------------------------------------------------------------------
# rows, built from the rig report's numbers
# ----------------------------------------------------------------------------------------------
def row(t: float, d: float, v: float, *, valid: int | None = 1, **extra) -> dict:
    """One lap row: every channel the classifier reads, on road and undamaged unless told."""
    out = {
        "t_s": round(t, 6), "lap_dist_m": round(d, 3), "speed_kmh": v, "lap_valid": valid,
        "long_g": 0.0, "lat_g": 0.0, "yaw_rate_dps": 0.0,
        "terrain_fl": 0, "terrain_fr": 0, "terrain_rl": 0, "terrain_rr": 0,
        "aero_damage": 0.0, "engine_damage": 0.0,
        "suspension_damage_fl": 0.0, "suspension_damage_fr": 0.0,
        "suspension_damage_rl": 0.0, "suspension_damage_rr": 0.0,
        "throttle": 1.0, "brake": 0.0, "gear": 3, "lap": 1,
    }
    out.update(extra)
    return out


def _profile(segments: list[tuple[float, float, float]], *, start_m: float, dt: float = 0.05,
             valid: int | None = 1, crash_at_m: float | None = None) -> list[dict]:
    """Rows from `(duration_s, v_from_kmh, v_to_kmh)` segments, distance integrated from `start_m`.

    The speed of a row is the segment's current speed, so a row says exactly what the source would
    have said; `crash_at_m` replaces that straight with the measured shape of an impact (a hard
    deceleration, a spin's lateral g and yaw, and a damage step) once the car is past it.
    """
    out: list[dict] = []
    t, d = 0.0, float(start_m)
    crashed = False
    for duration, v_from, v_to in segments:
        steps = max(int(round(duration / dt)), 1)
        for step in range(steps):
            share = step / steps
            v = v_from + (v_to - v_from) * share
            extra: dict = {}
            if crash_at_m is not None and not crashed and d >= crash_at_m:
                crashed = True
                v = 25.0                     # 110 -> 25 km/h inside one sample
                extra = {"lat_g": 3.2, "yaw_rate_dps": 120.0, "long_g": -8.0, "aero_damage": 0.4}
            out.append(row(t, d, v, valid=valid, **extra))
            t += dt
            d += v / 3.6 * dt
    return out


def imola_out_lap(*, crash: bool = True, stationary_s: float = 6.0,
                  first_speed_kmh: float = 0.0) -> list[dict]:
    """Lap 1 of the Imola native drive, row by row, from the numbers the rig report quotes.

    The recording opens with the car in the pit box at 28 m (`IMOLA_BOX_M`); it goes out at
    pit-lane speed, up to 110 km/h on the straight, and the fragment ends 1,562 m
    (`IMOLA_END_M`) after 86.033 s (`IMOLA_LAP_S`) — `session.json`'s own time for the lap. The lap
    is invalid on every row (`lap_valid` 0), which is what the native source wrote for it, and with
    `crash=True` it ends in an impact, which is why its recorded reason is `crashed`.

    `stationary_s` is how long the recording saw the car standing in the box before it moved: the
    rig's lap was mis-typed `timed`, which is what a standstill **shorter** than
    `Thresholds.stop_min_s` (10 s) does — no stop, so no pit, and the lap fell through to `timed`.
    `first_speed_kmh` makes the car already rolling when the recording opens (the driver had
    already set off), the other way the same lap can have no stop in it.
    """
    segments: list[tuple[float, float, float]] = []
    if stationary_s > 0:
        segments.append((stationary_s, first_speed_kmh, first_speed_kmh))
    segments += [
        (6.94, first_speed_kmh if stationary_s > 0 else first_speed_kmh, 60.0),   # out of the box
        (44.0, 60.0, 60.0),                                                     # pit lane
        (5.56, 60.0, 110.0),                                                    # onto the straight
        (30.0, 110.0, 110.0),
    ]
    rows = _profile(segments, start_m=IMOLA_BOX_M, valid=0,
                    crash_at_m=1_500.0 if crash else None)
    rows = [item for item in rows if item["lap_dist_m"] <= IMOLA_END_M]
    # the clock is the lap's own 86.033 s: rescale the sampling, never the distances or the speeds
    scale = IMOLA_LAP_S / rows[-1]["t_s"]
    for item in rows:
        item["t_s"] = round(item["t_s"] * scale, 6)
    return rows


def _crossing_lap(start_m: float = 1.7, speed_kmh: float = 240.0, rows: int = 60) -> list[dict]:
    """A lap that begins at the line at racing speed — the 11:34 drive's laps 2..4, row by row."""
    out: list[dict] = []
    t, d = 0.0, start_m
    for _ in range(rows):
        out.append(row(t, d, speed_kmh))
        t += 0.05
        d += speed_kmh / 3.6 * 0.05
    return out


# ----------------------------------------------------------------------------------------------
# (a) the lap that began in the pit lane
# ----------------------------------------------------------------------------------------------
def test_the_imola_fixture_is_the_lap_the_rig_described() -> None:
    """The fixture must be the described rows before it proves anything about them."""
    rows = imola_out_lap()
    assert rows[0]["lap_dist_m"] == pytest.approx(IMOLA_BOX_M, abs=0.01)
    assert rows[0]["speed_kmh"] == 0.0
    # a 0.05 s sample at 110 km/h is 1.53 m apart: the last row is within one sample of it
    assert rows[-1]["lap_dist_m"] == pytest.approx(IMOLA_END_M, abs=1.6)
    assert rows[-1]["t_s"] == pytest.approx(IMOLA_LAP_S, abs=0.001)
    assert all(item["lap_valid"] == 0 for item in rows), "the game invalidated this lap, every row"
    assert max(item["speed_kmh"] for item in rows) <= 110.0
    assert paused_seconds(rows, track_length_m=IMOLA_LENGTH_M) == 0.0, "no pause hides in it"
    # ... and no standstill long enough to be a pit stop: the box is 6 s, the rule needs 10 s
    assert classify.find_stops(rows) == []
    assert classify.find_restart(rows) is None


def test_a_lap_that_begins_in_the_pit_box_is_an_out_lap() -> None:
    """G8a. The rig's defect: native said `timed, crashed` for a lap that began in the pits."""
    verdict = classify.classify_lap(imola_out_lap(), number=1, track_length_m=IMOLA_LENGTH_M,
                                    is_first=True, is_final=False)
    assert verdict.type == "out", verdict.evidence
    # the crash the recording knows is still the reason (the rig's own `crashed`), and the lap is
    # invalid because the game threw it away — this lap is shown, never compared
    assert verdict.valid is False
    assert verdict.reason == "crashed"
    assert verdict.usable is False
    start = verdict.evidence["pit_start"]
    assert start["starts_at_m"] == pytest.approx(IMOLA_BOX_M, abs=0.01)
    assert start["speed_kmh"] == 0.0
    assert start["because"] == "the first lap of the recording began there"
    assert "pit" not in verdict.evidence, "no flip and no stop: the speed at the line is the proof"


def test_the_same_lap_without_the_crash_says_out_and_warm_up() -> None:
    verdict = classify.classify_lap(imola_out_lap(crash=False), number=1,
                                    track_length_m=IMOLA_LENGTH_M, is_first=True)
    assert (verdict.type, verdict.reason) == ("out", "warm_up")
    assert verdict.label == "invalid – warm-up / out-lap"


@pytest.mark.parametrize("stationary_s, first_speed", [(0.0, 45.0), (6.0, 0.0), (9.0, 0.0)])
def test_both_ways_a_box_start_can_have_no_stop_in_it(stationary_s: float,
                                                      first_speed: float) -> None:
    """The recording opened with the car already rolling, or only a few seconds before it left."""
    rows = imola_out_lap(stationary_s=stationary_s, first_speed_kmh=first_speed)
    verdict = classify.classify_lap(rows, number=1, track_length_m=IMOLA_LENGTH_M, is_first=True)
    assert verdict.type == "out", verdict.evidence
    assert verdict.evidence["pit_start"]["speed_kmh"] <= classify.DEFAULT.pit_speed_kmh


def test_a_lap_that_begins_at_the_line_at_racing_speed_stays_timed() -> None:
    """The discriminator: 1.7 m past the line at 240 km/h is a crossing, not a pit box.

    This is the measured first row of the 11:34 drive's lap 2 (and laps 3 and 4 the same), and the
    rule must not touch it — that is the whole reason it reads the speed.
    """
    verdict = classify.classify_lap(_crossing_lap(), number=2, track_length_m=NORD_LENGTH_M,
                                    is_first=True)
    assert (verdict.type, verdict.reason) == ("timed", None)
    assert "pit_start" not in verdict.evidence


def test_a_slow_crossing_mid_session_is_not_a_pit_exit() -> None:
    """A car crossing at 60 km/h in traffic is at the same place at the same speed as a pit exit.

    What separates them is what came before: a pit exit follows a lap that entered the pit lane.
    Without that, the lap stays a flying lap (this is the F4 fixture's shape — 60 km/h from 1.7 m —
    and its verdict must not change).
    """
    verdict = classify.classify_lap(_crossing_lap(speed_kmh=60.0), number=2,
                                    track_length_m=NORD_LENGTH_M, is_first=False,
                                    previous_reason=None)
    assert (verdict.type, verdict.reason) == ("timed", None)


def test_the_lap_after_a_pit_entry_is_an_out_lap_even_without_a_stop() -> None:
    """A drive-through: the car entered the pits on the lap before, and did not stop in the box."""
    rows = imola_out_lap(crash=False, stationary_s=0.0, first_speed_kmh=45.0)
    verdict = classify.classify_lap(rows, number=2, track_length_m=IMOLA_LENGTH_M,
                                    is_first=False, previous_reason="pit_entry")
    assert verdict.type == "out"
    assert verdict.evidence["pit_start"]["because"] == "the lap before it entered the pit lane"


@needs_clean
def test_no_lap_of_the_11_34_drive_moves(clean_verdicts) -> None:
    """G8a's acceptance: the clean drive's five segments keep every verdict they had.

    Measured on the shipped recording (`raw.csv.gz` cut at its two restarts: 2.638 s + 493.226 s,
    then the three timed laps). Nothing here may change; the day one of these moves, the pit-start
    rule has started reading a crossing as a pit box.
    """
    table = {(verdict.number, verdict.type, verdict.valid, verdict.reason)
             for verdict in clean_verdicts.verdicts}
    assert table == {(1, "out", False, "restart"),
                     (2, "out", False, "warm_up"),
                     (3, "timed", True, None),
                     (4, "timed", True, None),
                     (5, "in", True, None)}, clean_verdicts.notes
    assert not [verdict.number for verdict in clean_verdicts.verdicts
                if "pit_start" in verdict.evidence]


@needs_crash
def test_no_lap_of_the_16_03_drive_moves(crash_verdicts) -> None:
    """The crash/restart/pit drive: the reader's answer on every lap is the recording's own.

    v0.4.0 (G19): the table that stood here pinned 14 verdicts of the repository's 13-lap copy of the
    drive. The rig's copy is the same recording with four laps more — 17 laps, its lap 14 the
    940.568 s stop in the box and laps 15/16 both valid flying laps — and it reads as 18 segments,
    so the table would fail on a drive the driver simply kept driving. A copy the driver deletes a lap from
    is different again. What does not move, and is what this test now asserts, is the relation
    between the reader and the recording:

    * the drive is the segments it starts plus the one the Kallenhard crash splits: one recorded lap
      reads as two, so 14 reported for 13 recorded, 18 for 17;
    * every reported segment names a lap of the drive, each recorded lap is reported at least once,
      and only the crash lap is reported twice;
    * the reader's `valid` is the game's own `valid` for the lap it names — the reader may retype a
      lap (a pit exit is not a flying lap) but it may not overrule the game's verdict;
    * the drive keeps every reason the analysis found on it (a crash/restart, a warm-up, a pit entry
      and a pit exit, a restart, a lap the game invalidated) and invents no pit start.
    """
    recorded = {int(lap["number"]): lap for lap in read_json(CRASH / "session.json")["laps"]}
    verdicts = crash_verdicts.verdicts
    assert len(verdicts) == len(recorded) + 1, [v.number for v in verdicts]
    assert sorted(crash_verdicts.recorded) == list(range(1, len(verdicts) + 1))
    assert set(crash_verdicts.recorded.values()) == set(recorded), "every recorded lap is reported"
    twice = sorted(number for number in set(crash_verdicts.recorded.values())
                   if list(crash_verdicts.recorded.values()).count(number) > 1)
    assert len(twice) == 1, twice
    assert [verdict.reason for verdict in verdicts
            if crash_verdicts.recorded[verdict.number] == twice[0]] == ["crashed_restart", "warm_up"]
    for verdict in verdicts:
        lap = recorded[crash_verdicts.recorded[verdict.number]]
        assert verdict.valid == bool(lap.get("valid")), (verdict.number, verdict.reason)
    assert {verdict.type for verdict in verdicts} <= {"out", "in", "timed"}
    assert {"crashed_restart", "warm_up", "pit_entry", "pit_exit", "restart", "game_invalid"} \
        <= {verdict.reason for verdict in verdicts}, crash_verdicts.notes
    assert not [verdict.number for verdict in verdicts
                if "pit_start" in verdict.evidence]


# ----------------------------------------------------------------------------------------------
# (b) a lap the game invalidated, where the analysis knows the cause
# ----------------------------------------------------------------------------------------------
def test_the_crash_is_named_in_the_validity_sentence_and_the_game_keeps_its_verdict() -> None:
    """G8b on the rig's Imola numbers: `valid` at 1,421.3 m inside Villeneuve (apex 1,375.4 m)."""
    report = {
        "laps": [{"number": 2, "type": "timed", "valid": False, "reason": "game_invalid",
                  "reason_label": "invalid – the game invalidated this lap", "delta_s": None}],
        "per_lap": [{"number": 2, "crashed": True,
                     "why": "Crashed at Villeneuve (1375.4 m, apex; hit at 1421.3 m); lost 38 km/h",
                     "crashes": [{"corner": "Villeneuve", "corner_apex_m": 1375.4,
                                  "impact_m": 1421.3}]}],
    }
    apply_crash_labels(report)
    lap = report["laps"][0]
    assert lap["reason_label"] == "invalid – crashed at Villeneuve"
    assert lap["reason"] == "game_invalid", "the classifier's key is what the rest of the app reads"
    assert lap["reason_source"] == "analysis/crash.py"
    assert lap["reason_detail"]["game_invalid"] == "invalid – the game invalidated this lap"
    assert lap["reason_detail"]["crash"]["impact_m"] == pytest.approx(1421.3)
    assert "Villeneuve (1375.4 m, apex" in lap["reason_detail"]["why"]


def test_a_lap_with_a_reason_that_says_more_is_left_alone() -> None:
    """A pit entry or a restart explains the lap better than "it hit something" — never replaced."""
    report = {
        "laps": [{"number": 6, "type": "out", "valid": False, "reason": "pit_exit",
                  "reason_label": "invalid – pit exit"}],
        "per_lap": [{"number": 6, "crashed": True, "why": "Crashed at Tosa",
                     "crashes": [{"corner": "Tosa", "impact_m": 1748.0}]}],
    }
    apply_crash_labels(report)
    assert report["laps"][0]["reason_label"] == "invalid – pit exit"
    assert "reason_detail" not in report["laps"][0]


def test_a_lap_with_no_reason_at_all_gets_the_crash_and_its_place() -> None:
    """The E3 case (a folder written before the classifier existed) keeps working, with a place."""
    report = {
        "laps": [{"number": 3, "type": "timed", "valid": False, "reason": None,
                  "reason_label": None}],
        "per_lap": [{"number": 3, "crashed": True, "why": "Crashed at Kallenhard 1",
                     "crashes": [{"corner": "Kallenhard 1", "impact_m": 10501.9}]}],
    }
    apply_crash_labels(report)
    assert report["laps"][0]["reason"] == "crashed"
    assert report["laps"][0]["reason_label"] == "invalid – crashed at Kallenhard 1"


@needs_crash
def test_the_16_03_drive_names_the_crash_on_the_lap_the_game_invalidated(crash_report) -> None:
    """The real case: lap 13 is `game_invalid` and the analysis has an impact. Hohenrain 1."""
    lap = next(item for item in crash_report["laps"] if item["number"] == 13)
    assert lap["reason"] == "game_invalid"
    assert lap["reason_label"] == "invalid – crashed at Hohenrain 1"
    assert lap["reason_detail"]["game_invalid"].startswith("invalid – the game invalidated")
    # G16a: the validity column prints the **one answer every page prints** — the recording's key,
    # because History's lean read cannot infer the crash and the two pages may not say two things
    # about one lap. The crash's own place is not lost: it stays in `reason_label`, in
    # `reason_detail`, and in the "what happened" column, which is where the page names it now.
    from core.serve import _validity_cell
    assert lap["validity_text"] == "invalid – the game invalidated this lap"
    assert _validity_cell(lap) == "invalid – the game invalidated this lap"
    # every other lap of the drive keeps the sentence it had
    labels = {item["number"]: item["reason_label"] for item in crash_report["laps"]}
    assert labels[1] == "invalid – crashed, restarted"
    assert labels[5] == "invalid – pit entry"
    assert labels[8] == "invalid – pit exit"
    assert labels[12] == "restart"


# ----------------------------------------------------------------------------------------------
# (c) no session before its identity is known
# ----------------------------------------------------------------------------------------------
class _QueuedAdapter:
    """The smallest source that behaves like one: a status the test edits, and queued frames."""

    source_id = "fake"

    def __init__(self, **identity) -> None:
        self.status_obj = SourceStatus(connected=True, game="AMS2", track="ImolaAMS2",
                                       layout="Imola_GP_2005", car="Formula HiTech Gen1 Model3",
                                       car_class="F-Hitech_Gen1", sample_hz_measured=60.0,
                                       track_length_m=IMOLA_LENGTH_M)
        for name, value in identity.items():
            setattr(self.status_obj, name, value)

    def open(self, cfg=None) -> None:
        return None

    def read(self):
        return []

    def status(self) -> SourceStatus:
        return self.status_obj

    def channels(self) -> dict:
        return {"speed_kmh": True, "lap_dist_m": True, "lap_valid": True}

    def provenance(self) -> dict:
        return {"distance_source": "game", "lap_validity": "game"}

    def drain_evidence(self):
        return []

    def close(self) -> None:
        return None


def _frame(t_s: float, distance: float = 30.0, speed: float = 40.0) -> Frame:
    return Frame(t_s=t_s, values={"lap_dist_m": distance, "speed_kmh": speed, "lap_valid": 1},
                 lap=1)


def _folders(tmp_path: Path) -> list[Path]:
    base = tmp_path / "sessions"
    return sorted(path for path in base.iterdir() if path.is_dir()) if base.is_dir() else []


def test_no_session_is_opened_before_the_hello_named_the_layout(tmp_path: Path) -> None:
    """G8c, the rig's own shape: the bridge's `TrackConfig` had not arrived yet.

    The Imola folder on the rig was opened with the identity it would keep 4 s later (the layout is
    not part of the folder's name, which is why it reads as the real session's twin), and it holds
    435 bytes and no laps. Held instead: not one byte on disk, and the page says what is missing.
    """
    adapter = _QueuedAdapter(layout=None)
    service = RecorderService(adapter, tmp_path / "sessions")
    for step in range(20):
        service._consume(_frame(1000.0 + step * 0.016), None)
    assert _folders(tmp_path) == []
    state = service.state()
    assert state["recording"] is False
    assert state["identity_missing"] == ["layout"]
    assert "layout" in (state["message"] or "")
    assert "no session is opened" in (state["message"] or "")

    adapter.status_obj.layout = "Imola_GP_2005"
    for step in range(20, 40):
        service._consume(_frame(1000.0 + step * 0.016), None)
    service._close_current()
    folders = _folders(tmp_path)
    assert len(folders) == 1, "one drive, one folder — the empty twin is never created"
    meta = read_json(folders[0] / "session.json")
    assert (meta["game"], meta["track"], meta["layout"]) == ("AMS2", "ImolaAMS2", "Imola_GP_2005")
    assert service.state()["identity_missing"] == []


def test_identity_missing_names_empty_text_as_missing_too(tmp_path: Path) -> None:
    """`""` is a missing value exactly as `None` is (§3): neither may become `unknown-track`."""
    status = SourceStatus(connected=True, game="AMS2", track="", layout="  ", car="GT3")
    assert identity_missing(status) == ["track", "layout"]
    status = SourceStatus(connected=True)
    assert identity_missing(status) == ["game", "track", "layout", "car"]


def test_a_frame_before_any_hello_opens_no_session(tmp_path: Path) -> None:
    """The source has not heard from the bridge: `game` is None and it is not connected."""
    adapter = _QueuedAdapter(connected=False, game=None, track=None, layout=None, car=None)
    service = RecorderService(adapter, tmp_path / "sessions")
    for step in range(10):
        service._consume(_frame(2000.0 + step * 0.016), None)
    assert _folders(tmp_path) == []
    assert service.state()["identity_missing"] == ["game", "track", "layout", "car"]


def test_a_frame_without_a_distance_opens_no_session(tmp_path: Path) -> None:
    """At least one *real* frame: a frame that cannot say where the car is, is not one."""
    adapter = _QueuedAdapter()
    service = RecorderService(adapter, tmp_path / "sessions")
    for step in range(10):
        bare = Frame(t_s=3000.0 + step * 0.016, values={"speed_kmh": 0.0, "lap_valid": 1}, lap=None)
        service._consume(bare, None)
    assert _folders(tmp_path) == []
    service._consume(_frame(3001.0, distance=33.0), None)
    # LOCAL FIX L68: fewer than `MIN_DRIVE_ROWS` rows is not a drive and leaves no folder, so the
    # session this test opens is given a drive's worth of rows
    for step in range(1, 6):
        service._consume(_frame(3001.0 + step * 0.016, distance=33.0 + step * 0.2), None)
    service._close_current()
    folders = _folders(tmp_path)
    assert len(folders) == 1
    assert read_json(folders[0] / "session.json")["track_length_m"] == pytest.approx(IMOLA_LENGTH_M)


def test_a_paused_frame_opens_no_session(tmp_path: Path) -> None:
    """An in-menu frame is not a drive, however complete the identity is."""
    adapter = _QueuedAdapter()
    adapter.status_obj.paused = True
    service = RecorderService(adapter, tmp_path / "sessions")
    for step in range(10):
        service._consume(_frame(4000.0 + step * 0.016), None)
    assert _folders(tmp_path) == []
    adapter.status_obj.paused = False
    service._consume(_frame(4001.0, distance=34.0), None)
    # LOCAL FIX L68: fewer than `MIN_DRIVE_ROWS` rows is not a drive and leaves no folder, so the
    # session this test opens is given a drive's worth of rows
    for step in range(1, 6):
        service._consume(_frame(4001.0 + step * 0.016, distance=34.0 + step * 0.2), None)
    service._close_current()
    assert len(_folders(tmp_path)) == 1


def test_the_whole_identity_keeps_one_folder_for_the_whole_drive(tmp_path: Path) -> None:
    """Same identity, twenty frames: one folder, twenty rows, and nothing held back."""
    adapter = _QueuedAdapter()
    service = RecorderService(adapter, tmp_path / "sessions")
    for step in range(20):
        service._consume(_frame(5000.0 + step * 0.016, distance=40.0 + step * 0.2), None)
    assert service.state()["recording"] is True
    service._close_current()
    folders = _folders(tmp_path)
    assert len(folders) == 1
    meta = read_json(folders[0] / "session.json")
    assert meta["source"] == "fake"
    assert json.dumps(meta["laps"]) is not None        # a session file, complete and readable


# ----------------------------------------------------------------------------------------------
# fixtures shared by the real-drive tests
# ----------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def clean_verdicts(shared_verdicts):
    """The 11:34 drive's lap verdicts, from the session's pool — `test_lap_typing.py` asks too."""
    if not (CLEAN / "raw.csv.gz").is_file():
        pytest.skip("the 2026-11-29 11:34 recording is not in this checkout")
    return shared_verdicts(CLEAN)


@pytest.fixture(scope="module")
def crash_verdicts(shared_verdicts):
    """The 16:03 drive's lap verdicts, from the session's pool — `test_lap_typing.py` asks too."""
    if not (CRASH / "raw.csv.gz").is_file():
        pytest.skip("the 2026-11-29 16:03 recording is not in this checkout")
    return shared_verdicts(CRASH)


@pytest.fixture(scope="module")
def crash_report(shared_report):
    """The 16:03 drive's report, from the session's pool: one build however many modules ask."""
    if not (CRASH / "raw.csv.gz").is_file():
        pytest.skip("the 2026-11-29 16:03 recording is not in this checkout")
    return shared_report(CRASH)


# ----------------------------------------------------------------------------------------------
# (a) end to end: the folder the native source wrote, through the reader the page uses
# ----------------------------------------------------------------------------------------------
def _imola_folder(tmp_path: Path) -> Path:
    """A real session folder for the Imola-shaped drive: the recorder writes it, frame by frame.

    Two laps, because the rig's lap 1 was not the last lap of its session: the recording opened in
    the box at 28 m, the car went out, and the next lap starts from the box again (28 m) — the
    distance wrap that the splitter sees as a crossing. Lap 1 is therefore typed by the *record
    time* rule the native source used on the rig (`timed`), and the second lap covers the whole
    track so that lap 1 is the short one.
    """
    from core.contract import SessionMeta
    from ingest.recorder import Recorder

    meta = SessionMeta(track="ImolaAMS2", layout="Imola_GP_2005", car="Formula HiTech Gen1 Model3",
                       car_class="F-Hitech_Gen1", date_utc="2026-11-30T00:14:00Z", game="AMS2",
                       source="native_ams2", sample_hz=60.0, track_length_m=IMOLA_LENGTH_M)
    recorder = Recorder(tmp_path / "sessions", meta, {"channels": {}})
    for item in imola_out_lap():
        recorder.add(Frame(t_s=item["t_s"], lap=1,
                           values={key: value for key, value in item.items()
                                   if key not in ("t_s", "lap")}))
    out_lap = imola_out_lap(crash=False, stationary_s=0.0, first_speed_kmh=60.0)
    start_t = out_lap[-1]["t_s"] + 0.05
    for item in _crossing_lap(start_m=IMOLA_BOX_M, speed_kmh=120.0, rows=2_950):
        recorder.add(Frame(t_s=start_t + item["t_s"], lap=2,
                           values={key: value for key, value in item.items()
                                   if key not in ("t_s", "lap")}))
    return recorder.close().root


def test_a_new_recording_writes_the_pit_start_lap_as_an_out_lap(tmp_path: Path) -> None:
    """The recorder adopts the classifier's verdict, so the fix reaches `session.json` too.

    `ingest/recorder._write_lap_inner` writes `verdict.type` — which is why the Imola folder on the
    rig says `timed` (it was written by v0.3.5) and why the next one will not.
    """
    folder = _imola_folder(tmp_path)
    recorded = read_json(folder / "session.json")
    assert recorded["track_length_m"] == pytest.approx(IMOLA_LENGTH_M)
    lap = recorded["laps"][0]
    assert (lap["type"], lap["valid"]) == ("out", False)
    assert lap["time_s"] == pytest.approx(IMOLA_LAP_S, abs=0.05), "the recorded lap time"
    assert lap["reason"] == "crashed"


def test_the_rigs_folder_written_before_the_fix_still_reads_as_an_out_lap(tmp_path: Path) -> None:
    """G8a end to end on the rig's shape: `session.json` says `timed`, the page says `out`.

    The v0.3.5 folder on the rig stores `"type": "timed"` for this lap (that is what the report
    quotes), so the file is put back into that state here and the page is built from it. The type
    the page shows is the reader's; the coverage stays in the last column as "not a full lap".
    """
    folder = _imola_folder(tmp_path)
    payload = read_json(folder / "session.json")
    payload["laps"][0]["type"] = "timed"          # what v0.3.5 wrote, and what the rig has
    payload["laps"][0].pop("reason", None)
    (folder / "session.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")

    report = build_report(folder)
    lap = next(item for item in report["laps"] if item["number"] == 1)
    assert lap["type"] == "out", lap
    assert lap["not_a_lap"] == "not a full lap"
    assert lap["delta_s"] is None and lap["reference"] is False
    assert lap["time_s"] == pytest.approx(IMOLA_LAP_S, abs=0.05), "the recorded lap time"
    assert lap["reason"] == "crashed", "the lap's own crash evidence is the reason"
    assert str(lap["reason_label"] or "").startswith("invalid – crashed")

    # ... and the Session tab's lap graph says the same thing (its type comes from the reader for
    # a lap the reader proved began in the pit lane), with the coverage beside it, not instead
    from analysis import series
    marks = {mark["lap"]: mark for mark in
             {entry["id"]: entry for entry in series.build_all(folder)}["lap_times"]["marks"]}
    assert marks[1]["lap_type"] == "out"
    assert marks[1]["coverage"] == pytest.approx(0.312, abs=0.01)
    assert marks[2]["lap_type"] == "timed"     # untouched: the whole-track lap after it
