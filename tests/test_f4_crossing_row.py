"""F4 — a valid lap must not be called invalid, and the crossing row is why it was.

The rig's Monza re-test (SimHub source) is the measurement this file is built from, quoted in
`laps/classify.py:lap_validity`:

* both raw streams agree the game made **lap 2 valid at the line** — native row 4,951 / SimHub
  row 6,908, t 129.5 / 129.7 s, 1.7 m past the line, 263 km/h, `lap_valid` 0 → 1;
* it stayed valid into lap 5 (the flip back is at 591.8 s, 987.5 m, 40 km/h);
* the SimHub lap 2 **begins on the crossing row**, which still carries the previous lap's 0.

`classify_lap` read "0 at any sample" (§6 as it was written) over *every* row of the lap, so that
lap came out `valid=False, reason="game_invalid", label="invalid – the game invalidated this lap"`
— and, worse, the 0 → 1 flip one row past the line was read as a pit-lane event: the same lap at
pit-lane speed came out `type="out", reason="pit_exit"`. Both are the defect. The rule now:

    a lap's validity comes from the game's state **inside** the lap or at its end,
    never from the crossing row, which belongs to the previous lap.

The last four tests run the fixed classifier over the two real 2026-11-29 Nordschleife drives and
over the analysis modules that read `lap_valid` themselves, so the fix is a property of the
product and not of one function.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from real_drives import drive, needs, require_stream

HERE = Path(__file__).resolve().parents[1]        # the repository root (tests/ is one below it)
REPO = HERE
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from analysis import mistakes, timeloss                     # noqa: E402
from core.csvio import read_raw                             # noqa: E402
from laps import classify                                   # noqa: E402
from laps.read import classify_folder                       # noqa: E402
from laps.split import split_laps                          # noqa: E402

DRIVE_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
DRIVE_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
needs_real = needs(DRIVE_1134, "the 2026-11-29 11:34 recording")

MONZA_LENGTH_M = 5_793.0
CROSSING_ROW_M = 1.7                 # where the report measured the 0 -> 1 flip: past the line


# ----------------------------------------------------------------------------------------------
# rows
# ----------------------------------------------------------------------------------------------
def row(t: float, d: float, v: float, valid: int | None = 1, **extra) -> dict:
    out = {
        "t_s": round(t, 6), "lap_dist_m": round(d, 3), "speed_kmh": v, "lap_valid": valid,
        "long_g": 0.0, "lat_g": 0.0, "yaw_rate_dps": 0.0,
        "terrain_fl": 0, "terrain_fr": 0, "terrain_rl": 0, "terrain_rr": 0,
        "aero_damage": 0.0, "engine_damage": 0.0,
        "suspension_damage_fl": 0.0, "suspension_damage_fr": 0.0,
        "suspension_damage_rl": 0.0, "suspension_damage_rr": 0.0,
        "throttle": 1.0, "brake": 0.0, "gear": 6, "lap": 1,
    }
    out.update(extra)
    return out


def lap(*, first: int | None = 1, later: int | None = 1, zero_at: tuple[int, ...] = (),
        last: int | None = None, speed_kmh: float = 263.0, start_m: float = CROSSING_ROW_M,
        rows: int = 200, dt: float = 0.05) -> list[dict]:
    """One lap's rows: the crossing row first, then constant-speed samples from just past the line."""
    out: list[dict] = []
    t, d = 0.0, start_m
    for index in range(rows):
        valid = first if index == 0 else later
        if index in zero_at:
            valid = 0
        if last is not None and index == rows - 1:
            valid = last
        out.append(row(t, d, speed_kmh, valid))
        t += dt
        d += speed_kmh / 3.6 * dt
    return out


# ----------------------------------------------------------------------------------------------
# 1. the rule, on the rows the report measured
# ----------------------------------------------------------------------------------------------
def test_a_lap_that_begins_on_the_crossing_row_is_valid() -> None:
    """Lap 2 of the Monza re-test: first row 0 (the previous lap's verdict), every later row 1."""
    verdict = classify.classify_lap(lap(first=0, later=1), number=2, track_length_m=MONZA_LENGTH_M)
    assert verdict.valid is True
    assert verdict.reason is None
    assert verdict.label is None
    assert verdict.usable is True
    assert verdict.type == "timed"


def test_the_crossing_row_is_named_in_the_evidence_not_silently_dropped() -> None:
    verdict = classify.classify_lap(lap(first=0, later=1), number=2, track_length_m=MONZA_LENGTH_M)
    crossing = verdict.evidence["lap_valid_crossing_row"]
    assert crossing["row"] == 0
    assert crossing["value"] == 0
    assert "1.7 m" in crossing["why"]           # the measurement, not a guess
    assert "lap_valid_flip" not in verdict.evidence


def test_a_lap_whose_last_row_is_zero_is_invalid() -> None:
    """The game invalidated it before the line — the last sample belongs to the lap."""
    verdict = classify.classify_lap(lap(first=1, later=1, last=0), number=2,
                                    track_length_m=MONZA_LENGTH_M)
    assert verdict.valid is False
    assert verdict.reason == "game_invalid"
    assert verdict.label == "invalid – the game invalidated this lap"
    assert verdict.usable is False
    assert verdict.evidence["lap_valid_flip"]["row"] > 0


def test_a_zero_inside_the_lap_still_invalidates_it() -> None:
    verdict = classify.classify_lap(lap(first=1, later=1, zero_at=(50,)), number=2,
                                    track_length_m=MONZA_LENGTH_M)
    assert verdict.valid is False
    assert verdict.reason == "game_invalid"
    assert verdict.evidence["lap_valid_flip"]["row"] == 50


def test_a_zero_on_every_row_still_invalidates_the_lap() -> None:
    """AMS2's native whole-lap verdict (16:03 drive: 0 on all 19 841 rows of lap 2)."""
    verdict = classify.classify_lap(lap(first=0, later=0), number=2, track_length_m=MONZA_LENGTH_M)
    assert verdict.valid is False
    assert verdict.evidence["lap_valid_when"].startswith("0 at every row")


def test_the_zero_to_one_flip_at_the_line_is_not_a_pit_exit() -> None:
    """At pit-lane speed the old rule called this valid lap `type="out", reason="pit_exit"`.

    The flip is the game validating the lap one row past the line, not the car entering the pit
    box: a box is found from a stop, never from a flip to 1.
    """
    verdict = classify.classify_lap(lap(first=0, later=1, speed_kmh=60.0), number=2,
                                    track_length_m=MONZA_LENGTH_M)
    assert verdict.type == "timed"
    assert verdict.reason is None
    assert verdict.valid is True


def test_a_lap_with_no_lap_valid_at_all_is_unknown_not_valid() -> None:
    """R5/§13 D1: a missing channel is named, and it is not a verdict either way."""
    verdict = classify.classify_lap(lap(first=None, later=None), number=2,
                                    track_length_m=MONZA_LENGTH_M)
    assert classify.lap_validity([None, None, None]).valid is None
    assert verdict.valid is True                      # unchanged: the flag cannot contradict
    assert any("lap_valid" in item for item in verdict.unsupported)
    assert verdict.evidence["lap_validity"] == "unknown"


# ----------------------------------------------------------------------------------------------
# 2. the same pattern through a session: the splitting and the reader must agree
# ----------------------------------------------------------------------------------------------
def two_lap_stream() -> list[dict]:
    """Lap 1 invalid throughout (as the game left it), lap 2 valid from the row after the line."""
    first = lap(first=0, later=0, start_m=0.0, speed_kmh=200.0, rows=400)
    first = [dict(r, lap=1) for r in first]
    second = lap(first=0, later=1, start_m=CROSSING_ROW_M, speed_kmh=263.0, rows=1600)
    second = [dict(r, lap=2, t_s=round(r["t_s"] + first[-1]["t_s"] + 0.05, 6)) for r in second]
    return first + second


def test_split_laps_and_classify_lap_agree_on_the_crossing_row() -> None:
    rows = two_lap_stream()
    boundaries = split_laps(rows, MONZA_LENGTH_M)
    assert [b.number for b in boundaries] == [1, 2]
    assert [b.valid for b in boundaries] == [False, True]
    verdicts = classify.classify_session([rows[b.start_idx:b.end_idx + 1] for b in boundaries],
                                         track_length_m=MONZA_LENGTH_M, numbers=[1, 2])
    assert [v.valid for v in verdicts] == [False, True]
    assert verdicts[1].reason is None and verdicts[1].label is None


def test_the_reference_lap_may_begin_on_the_crossing_row() -> None:
    """`analysis/timeloss.py` chose the reference by its own "0 at any row" scan: the fastest lap
    of a SimHub session would have been dropped from the candidates."""
    trace = timeloss.LapTrace.from_rows(lap(first=0, later=1), number=2,
                                        track_length_m=MONZA_LENGTH_M)
    assert trace.valid is True


def test_mistakes_reads_the_crossing_row_the_same_way() -> None:
    """`analysis/mistakes.py` used `nanmax(...) > 0`, the same off-by-one with the opposite sign:
    a lap whose crossing row carried a 1 and whose own rows all said 0 was called valid."""
    assert mistakes.lap_from_rows(2, lap(first=0, later=1)).valid is True
    assert mistakes.lap_from_rows(2, lap(first=1, later=0)).valid is False


# ----------------------------------------------------------------------------------------------
# 3. the real drives: the fix must change nothing that the game itself decided
# ----------------------------------------------------------------------------------------------
@needs_real
@pytest.mark.parametrize("folder,expected", [
    (DRIVE_1603, [False, False, True, True, False, False, False, False, False]),
    (DRIVE_1134, [False, False, True, True, True]),
])
def test_the_real_drives_keep_every_verdict(folder: Path, expected: list[bool]) -> None:
    """Measured on the raw stream: AMS2's native source writes the whole lap's verdict into every
    row, so no lap of either drive has its only 0 on the crossing row and none of them changes.

    The measurement is the **stream's** segmentation (`split_laps` over `raw.csv.gz`), so a drive the
    driver converted has nothing for this test: `ingest.convert` keeps a lap as one record
    (`laps/lap_NNN.colz`) and removes an intact stream, and a record latches the verdict per lap —
    the crossing row it came from is no longer there to be read. Rig check 2026-12-06 §10: this
    opened `raw.csv.gz` by hand and failed `FileNotFoundError` on the 11:34 drive once it was
    converted. The skip names the drive and its shape (`require_stream`), the same rule as the rest of
    the converted-drive tail. A conversion keeps a *damaged* stream as evidence, so the 16:03 crash
    drive still answers here and its half of the parametrisation still runs.
    """
    stream = require_stream(folder, "this drive")
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    length = meta.get("track_length_m") or 0.0
    _header, rows = read_raw(stream, strict=False)
    boundaries = split_laps(rows, length)
    segments = [rows[b.start_idx:b.end_idx + 1] for b in boundaries]
    verdicts = classify.classify_session(segments, track_length_m=length,
                                         numbers=[b.number for b in boundaries])
    assert [verdict.valid for verdict in verdicts] == expected
    for verdict, segment in zip(verdicts, segments):
        values = [int(float(r["lap_valid"])) for r in segment
                  if r.get("lap_valid") not in (None, "")]
        if any(value == 0 for value in values[1:]):
            # the game's own 0 inside the lap is never excused by the crossing-row rule
            assert verdict.valid is False
        if verdict.valid:
            assert values.count(0) == 0                 # nothing was excused: no 0 anywhere


@needs_real
def test_the_1603_page_labels_are_unchanged() -> None:
    """The driver-facing path: `laps/read.classify_folder` on the crash/restart drive."""
    verdicts = classify_folder(DRIVE_1603, use_cache=False)
    labels = verdicts.labels()
    assert labels[1] == "invalid – crashed, restarted"
    assert labels[2] == "invalid – warm-up / out-lap"
    assert labels[5] == "invalid – pit entry"
    assert labels[7] == "invalid – crashed, restarted"
    # laps 3, 4 and 7 are the ones the game validated: no label, no reason
    assert 3 not in labels and 4 not in labels
    assert verdicts.by_number()[3].valid is True
    assert verdicts.by_number()[4].valid is True


# ----------------------------------------------------------------------------------------------
# 4. the recording path: what the driver's session.json and lap file end up saying
# ----------------------------------------------------------------------------------------------
def test_a_simhub_shaped_recording_writes_a_valid_lap(tmp_path: Path) -> None:
    """End to end through `ingest/recorder.py`: the lap the game validated is valid on disk.

    Lap 1 is invalid throughout (the game's own verdict, as the rig's SimHub session had it for the
    lap before), lap 2 begins on the crossing row with that 0 and is valid from the row after it —
    the exact pattern of the Monza re-test. The recorder latches the verdict into the lap file
    (§16 N5) and into `session.json`; before F4 both said invalid and the page printed
    `invalid – the game invalidated this lap`.
    """
    from core.contract import CANONICAL_COLUMNS
    from core.session import SessionMeta
    from ingest.recorder import Recorder
    from ingest.service import Frame

    length = 4_300.0                       # a short lap keeps the test fast; the rule is the same
    hz, speed_kmh = 20.0, 200.0
    step_s, step_m = 1.0 / hz, 200.0 / 3.6 / hz
    rows: list[dict] = []
    t, d = 0.0, 0.0
    for lap in (1, 2):
        travelled = 0.0
        while travelled < length:
            valid = 0 if lap == 1 else (0 if travelled == 0.0 else 1)
            rows.append({"t_s": round(t, 4), "lap_dist_m": round(travelled, 3),
                         "speed_kmh": speed_kmh, "lap_valid": valid, "lap": lap,
                         "throttle": 1.0, "brake": 0.0, "gear": 6, "rpm": 9000.0,
                         "steering": 0.0, "long_g": 0.0, "lat_g": 0.0, "yaw_rate_dps": 0.0,
                         "terrain_fl": 0, "terrain_fr": 0, "terrain_rl": 0, "terrain_rr": 0})
            t += step_s
            travelled += step_m
            d = travelled
    meta = SessionMeta(track="Monza", layout="Monza_2020", car="F-HIT G1", car_class="F-HIT",
                       date_utc="2026-11-29T14:38:00Z", game="AMS2", source="test",
                       sample_hz=hz, track_length_m=length)
    channels = {"game": "AMS2", "source": "test", "sample_hz": hz, "distance_source": "game",
                "channels": {name: True for name in CANONICAL_COLUMNS[1:]},
                "wheel_rps_unit": "rev_per_s", "gravity_m_s2": 9.81, "steering_sign_applied": 1}
    recorder = Recorder(tmp_path, meta, channels)
    for row in rows:
        recorder.add(Frame(t_s=row["t_s"], lap=row["lap"],
                           values={k: v for k, v in row.items() if k not in ("t_s", "lap")}))
    folder = recorder.close().root

    payload = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    recorded = {lap["number"]: lap for lap in payload["laps"]}
    assert recorded[1]["valid"] is False
    assert recorded[2]["valid"] is True
    assert recorded[2].get("invalid_reason") is None

    latched = (folder / "laps" / "lap_002.csv").read_text(encoding="utf-8")
    column = latched.splitlines()[0].split(",").index("lap_valid")
    assert {line.split(",")[column] for line in latched.splitlines()[1:]} == {"1"}

    read = classify_folder(folder, use_cache=False)
    assert read.by_number()[2].valid is True
    assert 2 not in read.labels()
