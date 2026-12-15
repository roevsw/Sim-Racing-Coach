"""The pits and the reference lap: what Sim Coach says, and what it says when it cannot know.

The driver asked for two things on the overlay's Sim Coach side: the pit lane and the pit limiter,
labelled like a corner, and the choice of which completed lap the gap is measured against — this
drive's best valid lap, the previous valid lap, or the all-time best — with a setting to let the
reference be a lap the game called invalid, marked as invalid on the overlay.

These tests pin four properties, in the order the app carries them:

* **the limiter bit is AMS2's own** — `mCarFlags` 6816, bit **3** (`CAR_SPEED_LIMITER`), read out of
  the header. The rig's own capture in `fixtures/shm_dump_ams2_paused_in_pit.bin` is the evidence: 196
  frames parked in the pit box, `mPitMode` and `mPitModes[0]` both 4, `mCarFlags` 0x0a (engine active
  and the limiter).
* **the pits reach the overlay through the service**, as the game's own flags, and an unknown is
  `None` plus a sentence — never a made-up "off".
* **the reference is the driver's choice**, and each kind answers the lap it names: the quickest valid
  lap of this drive, the last valid lap, or `laps.pb`'s all-time best. A change of the choice rebuilds
  the plan once, without a new lap and without a new read per request.
* **a lap the game called invalid is never the reference unless the driver says so**, and when it is,
  the payload says `valid: false`, why, and a sentence — so the overlay can mark it.

Where a test needs the rig's drive it names it through `real_drives.drive` and skips when this
machine has no copy; nothing here invents a lap time.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Sequence

import pytest

from core import overlay_feed as feed_module
from core.contract import SourceStatus
from ingest.ams2 import shm
from ingest.service import RecorderService, pit_state

from real_drives import drive

#: The rig's own native recording of 12 December, the drive the release's numbers come from.
NATIVE = "2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2"

REPO = Path(__file__).resolve().parent.parent


def _drive(name: str) -> Path:
    folder = Path(drive(name))
    if not (folder / "session.json").is_file():
        pytest.skip(f"the {name} recording is in neither sessions/ nor .scratch/ here")
    return folder


def _state(folder: Path, *, lap: int = 6, dist: float | None = 10480.0, clock: float | None = 190.0,
           pit: dict | None = None, recording: bool = True, **extra) -> dict:
    """One reading of the recorder's state, shaped as `core.serve.service_state()` gives it."""
    body = {"recording": recording, "connected": recording, "paused": False, "in_pit": False,
            "session_id": folder.name, "message": "", "error": None,
            "live": {"lap": lap, "lap_dist_m": dist, "lap_time_s": clock, "speed_kmh": 154.5}}
    if pit is not None:
        body["pit"] = pit
    body.update(extra)
    return body


def _settings(kind: str, allow_invalid: bool = False) -> dict:
    return {"reference": kind, "allow_invalid": allow_invalid}


def _feed(folder: Path, state: dict, settings: dict | None = None) -> feed_module.Feed:
    return feed_module.Feed(lambda: state, sessions_dir=lambda: folder.parent,
                            settings=lambda: settings or _settings(feed_module.DRIVE_BEST))


def _copy_drive(source: Path, target: Path, numbers: Sequence[int], *,
                date_utc: str | None = None, live: bool = False) -> Path:
    """A drive folder holding only some laps of `source`, with `session.json` saying the same."""
    (target / "laps").mkdir(parents=True)
    for number in numbers:
        shutil.copy2(source / "laps" / f"lap_{int(number):03d}.colz", target / "laps")
    record = json.loads((source / "session.json").read_text(encoding="utf-8"))
    record["laps"] = [row for row in record["laps"] if int(row["number"]) in set(numbers)]
    if date_utc is not None:
        record["date_utc"] = date_utc
    (target / "session.json").write_text(json.dumps(record), encoding="utf-8")
    if live:
        (target / "session.inprogress").write_text("{}", encoding="utf-8")
    return target


# ------------------------------------------------------------------------------- the header's bits
def test_the_limiter_bit_is_the_headers_own_bit_three() -> None:
    """`mCarFlags` bit 3 is `CAR_SPEED_LIMITER`, and it is the only bit that lights the cue.

    The header read for the pit cues (`SharedMemory.h`, `enum CarFlags`, quoted in
    `docs/reference/ams2-shm.md` §9 S1) lists: headlight 0, engine active 1, engine warning 2,
    **speed limiter 3**, ABS 4, handbrake 5, TCS 6, SCS 7. The plugin's own `PitLimiterOn` is this
    bit: AMS2 has no field called "pit limiter".
    """
    assert (shm.CAR_HEADLIGHT, shm.CAR_ENGINE_ACTIVE, shm.CAR_ENGINE_WARNING,
            shm.CAR_SPEED_LIMITER) == (1, 2, 4, 8)
    assert (shm.CAR_ABS, shm.CAR_HANDBRAKE, shm.CAR_TCS, shm.CAR_SCS) == (16, 32, 64, 128)

    def limiter(flags: int) -> bool | None:
        return shm.parse(bytes(shm.build_blob(car_flags=flags))).pit_limiter

    assert limiter(0) is False
    assert limiter(shm.CAR_ENGINE_WARNING) is False, "bit 2 must not light the limiter"
    assert limiter(shm.CAR_ENGINE_ACTIVE | shm.CAR_ENGINE_WARNING) is False
    assert limiter(shm.CAR_SPEED_LIMITER) is True
    assert limiter(0xFF) is True


def test_the_pit_modes_are_the_headers_own_and_the_lane_is_not_the_box() -> None:
    """Modes 1–3 are the pit lane, 4–5 are the box, 0 is neither — `enum ePitMode`'s own words."""
    for mode in range(6):
        snapshot = shm.parse(bytes(shm.build_blob(pit_mode=mode)))
        assert snapshot.pit_mode == mode, mode
        assert snapshot.car_pit_mode == mode, mode
        assert snapshot.pit_lane is (mode in (1, 2, 3)), mode
        assert snapshot.pit_box is (mode in (4, 5)), mode
        # the recorder's own gate is unchanged: any non-zero pit mode defers the after-work (G56)
        assert snapshot.in_pit is bool(mode), mode
        assert snapshot.pit_mode_word == shm.PIT_MODE_WORDS[mode], mode
    assert set(shm.PIT_MODE_WORDS) == set(range(6))
    assert shm.PIT_MODE_WORDS[2] == "in the pit lane"
    assert shm.PIT_MODE_WORDS[4] == "in the pit box"


def test_a_player_row_that_cannot_be_identified_still_reads_the_players_own_pit_mode() -> None:
    """`mViewedParticipantIndex` UNSET: no per-car entry, so the singular `mPitMode` answers.

    The two answers differ on purpose. The **display** can say the car is on the pit lane because the
    header's own `mPitMode` says so; the **recorder's gate** stays down, because it has always been
    read off the per-car row and a row that cannot be identified is not evidence to defer on.
    """
    import struct

    blob = shm.build_blob(pit_mode=2)
    struct.pack_into("<i", blob, 20, -1)                  # mViewedParticipantIndex = UNSET
    snapshot = shm.parse(bytes(blob))
    assert snapshot.participant_index == -1
    assert snapshot.car_pit_mode is None
    assert snapshot.pit_mode == 2
    assert snapshot.pit_lane is True and snapshot.pit_box is False
    assert snapshot.in_pit is False, "the gate keeps the conservative answer"
    assert snapshot.pit_fields_agree is None


def test_the_rigs_own_paused_in_pit_capture_reads_the_box_and_the_limiter() -> None:
    """The rig's capture: 196 frames parked in the pit box, both pit fields 4, `mCarFlags` 0x0a.

    This is the measurement behind the pit cues — not a fixture drawn for the purpose. Its first
    frame's fields are already pinned by `test_v01.test_the_dump_from_the_rig_decodes`; what is new
    here is what the two pit fields and the flag bits say.
    """
    dump = REPO / "fixtures" / "shm_dump_ams2_paused_in_pit.bin"
    if not dump.is_file():
        pytest.skip("the rig's shared-memory dump is not on this PC")
    raw = dump.read_bytes()
    frames = [shm.parse(raw[i:i + shm.SIZE]) for i in range(0, len(raw) - shm.SIZE + 1, shm.SIZE)]
    assert len(frames) == 196
    for snapshot in frames:
        assert snapshot.game_state == 3, "paused"
        assert snapshot.pit_mode == shm.PIT_MODE_IN_GARAGE == 4
        assert snapshot.car_pit_mode == shm.PIT_MODE_IN_GARAGE
        assert snapshot.pit_lane is False and snapshot.pit_box is True
        assert snapshot.car_flags == 0x0A
        assert snapshot.car_flags & shm.CAR_ENGINE_ACTIVE
        assert snapshot.pit_limiter is True, "bit 3 was lit in the box on the rig's own capture"
        assert snapshot.in_pit is True


# --------------------------------------------------------------------- the pits reach the service
def test_the_service_passes_the_games_pit_flags_through_and_unknown_is_none(tmp_path: Path) -> None:
    """`/api/live/state`'s `pit` block is the adapter's four values, and `None` is not `False`."""

    class _Source:
        source_id = "native_ams2"

        def __init__(self, status: SourceStatus) -> None:
            self._status = status

        def open(self, cfg=None) -> None:            # pragma: no cover - a stub
            return None

        def read(self) -> list:
            return []

        def status(self) -> SourceStatus:
            return self._status

        def channels(self) -> dict:
            return {"speed_kmh": True, "lap_dist_m": True}

        def provenance(self) -> dict:
            return {"distance_source": "game"}

    known = SourceStatus(connected=True, game="AMS2", track="Nurburgring_2020",
                         layout="Nordschleife_2025_24hr", car="Formula HiTech Gen1 Model3",
                         in_pit=True, pit_lane=True, pit_box=False, pit_limiter=True, pit_mode=2)
    service = RecorderService(_Source(known), tmp_path / "known")
    assert service.state()["pit"] == {"lane": True, "box": False, "limiter": True, "mode": 2}

    silent = SourceStatus(connected=True, game="AMS2")
    service = RecorderService(_Source(silent), tmp_path / "silent")
    assert service.state()["pit"] == {"lane": None, "box": None, "limiter": None, "mode": None}


def test_pit_state_reads_a_stub_without_the_attributes_as_cannot_say() -> None:
    """A test adapter built before the pit cues has no pit attributes: that is "cannot say", not a crash."""

    class _Old:
        source_id = "synthetic"

    assert pit_state(_Old()) == {"lane": None, "box": None, "limiter": None, "mode": None}
    assert pit_state(SourceStatus(pit_box=True)) == {"lane": None, "box": True, "limiter": None,
                                                     "mode": None}


# ------------------------------------------------------------------------- the overlay's pit block
def test_the_overlay_draws_pit_lane_and_pit_limiter_and_says_what_it_does_not_know() -> None:
    """The four states an overlay has to draw, and the sentence for the one it cannot."""
    lane_only = feed_module._pit_block({"pit": {"lane": True, "box": False, "limiter": False,
                                                "mode": 1}}, recording=True)
    assert (lane_only["label"], lane_only["limiter_label"], lane_only["note"]) == ("pit lane", "", "")

    both = feed_module._pit_block({"pit": {"lane": True, "box": False, "limiter": True, "mode": 2}},
                                  recording=True)
    assert (both["label"], both["limiter_label"]) == ("pit lane", "pit limiter")

    box = feed_module._pit_block({"pit": {"lane": False, "box": True, "limiter": False, "mode": 4}},
                                 recording=True)
    assert (box["label"], box["limiter_label"]) == ("pit box", "")

    clear = feed_module._pit_block({"pit": {"lane": False, "box": False, "limiter": False,
                                            "mode": 0}}, recording=True)
    assert (clear["label"], clear["limiter_label"], clear["note"]) == ("", "", "")

    unknown = feed_module._pit_block({"in_pit": False}, recording=True)
    assert unknown["lane"] is None and unknown["box"] is None and unknown["limiter"] is None
    assert unknown["label"] == "" and unknown["limiter_label"] == ""
    assert "has not said" in unknown["note"], unknown["note"]

    half = feed_module._pit_block({"pit": {"lane": True, "box": False, "limiter": None,
                                           "mode": 1}}, recording=True)
    assert "pit limiter" in half["note"] and "pit lane" not in half["note"], half["note"]

    closed = feed_module._pit_block({}, recording=False)
    assert closed["note"] == "Sim Coach is not recording"

    assert feed_module.nothing_yet()["pit"]["lane"] is None
    assert feed_module.nothing_yet()["pit"]["label"] == ""


def test_the_payload_carries_the_pits_and_the_reference_choices_words() -> None:
    """A whole answer: the `pit` block beside the reference, and the sentence of the kind asked for."""
    folder = _drive(NATIVE)
    state = _state(folder, pit={"lane": True, "box": False, "limiter": True, "mode": 2})
    feed = _feed(folder, state)
    feed.refresh()
    answer = feed.answer()
    assert answer["pit"] == {"lane": True, "box": False, "limiter": True, "mode": 2,
                             "label": "pit lane", "limiter_label": "pit limiter", "note": ""}
    assert answer["reference"]["kind"] == feed_module.DRIVE_BEST
    assert answer["reference"]["label"] == "your best lap of this drive"
    assert answer["reference"]["valid"] is True
    assert answer["reference"]["invalid_why"] == ""

    text = json.dumps(answer)
    assert len(text.encode("utf-8")) < PAYLOAD_BUDGET, len(text)


# ------------------------------------------------------------------------ the payload's own budget
#: The answer's size, **measured**, not chosen. The rig's own drive answered **2 031 B** on v0.4.1
#: (the rig's check, 2026-12-13), against the `< 2 000` this file used to assert: a limit the answer
#: had already passed, so the test failed on the driver's PC and nowhere else.
#:
#: With every string at its widest the answer is **3 231 B** — the number `_widest_answer` measures here,
#: in the repository, and what the test below re-measures: the longest corner name in `analysis/data`
#: (`Nordschleife-Start (T13)`, 24 characters), the longest reference label (`your best lap ever on
#: this car and track`), the longest pit sentence (81 characters: the one that names the lane and the
#: limiter as unknown), the reference's "the game called it invalid" sentence (117 characters), the
#: longest SimHub map file name this repository has evidence for, and a message and an error on the
#: source block.
#:
#: The pin is the next 1 024-byte step above that measurement, **4 096 B**; the whole answer is held
#: to **5 120 B**, which leaves a kilobyte for the next block the overlay asks for. Both numbers are far
#: below the 64 kB the plugin reads on every request, and the endpoint answers four times a second on
#: loopback.
BASE_PAYLOAD_BUDGET = 4096
PAYLOAD_BUDGET = 5120

#: What the rig's own drive answered, for the sense of the two numbers above: the widest answer must
#: not be *smaller* than a real one, or it is measuring nothing.
RIG_PAYLOAD_BYTES = 2031

#: The longest strings the payload can carry, each from the place the app writes it.
WIDEST_CORNER_NAME = "Nordschleife-Start (T13)"       # measured over analysis/data/*.json: longest
WIDEST_SECTION = "Sabine-Schmitz-Kurve"                 # measured the same way: longest section
WIDEST_MAP_FILE = "Nurburgring_2020-Nordschleife_2025_24hr-25389.482421875.shtl"
WIDEST_MESSAGE = "waiting for Automobilista 2 to share its memory"
WIDEST_ERROR = "UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 0"
WIDEST_PLAN_NOTE = "no completed lap of this drive covers the whole track yet"


class _MapProjection:
    """The projection `core.map_view` would hand back for a track whose map file is the widest one."""

    track = type("Track", (), {"source": WIDEST_MAP_FILE})()

    def at(self, share: float) -> tuple[float, float]:
        return (200.0, 199.4)


def _widest_answer() -> dict:
    """The answer with every string at its widest this app can write, built by the app's own code.

    The blocks come from the same functions the endpoint calls (`build_snapshot`, `_car_block`,
    `map_block`, `_pit_block`), so a field added to any of them is measured here without this test
    having to know about it: what it cannot carry is a string longer than the ones above, and those
    are the longest the code and the shipped corner tables have.
    """
    length = 25389.482421875                     # SimHub's own Nordschleife 24h length
    distances = [min(index * 25.0, length) for index in range(int(length // 25) + 1)]
    times = [index * 0.44 for index in range(len(distances))]
    curve = feed_module.Curve(12, "lap_012.csv", distances, times,
                              {"speed_kmh": [200.0] * len(distances),
                               "gear": [4] * len(distances), "brake": [0.0] * len(distances)})
    plan = feed_module.Plan()
    plan.session_id = "2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2"
    plan.where = {"game": "AMS2", "track": "Nurburgring_2020", "layout": "Nordschleife_2025_24hr",
                  "car": "Formula HiTech Gen1 Model3", "car_class": "Formula HiTech Gen1",
                  "track_length_m": length}
    plan.reference, plan.reference_row = curve, {"number": 12, "time_s": 448.277, "valid": False,
                                                 "reason": "crashed_restart"}
    plan.reference_valid, plan.reference_why = False, "crashed_restart"
    plan.settings = {"reference": feed_module.ALL_TIME_PB,
                     "allow_invalid": False}    # the longest label of the three
    plan.table = feed_module.CornerTable(note="no corner names are stored for this track")
    plan.corners = (feed_module.MeasuredCorner(WIDEST_CORNER_NAME, WIDEST_SECTION, "right",
                                               10200.0, 10300.0, 10450.0),
                    feed_module.MeasuredCorner(WIDEST_SECTION, WIDEST_SECTION, "right",
                                               10700.0, 10800.0, 10900.0))
    plan.corner_source = "measured"
    plan.last, plan.last_row = curve, {"number": 13, "time_s": 450.1}
    plan.laps, plan.timed = 12, 12
    plan.note = WIDEST_PLAN_NOTE
    state = {"recording": True, "connected": True, "paused": False, "in_pit": True,
             "session_id": plan.session_id, "message": WIDEST_MESSAGE, "error": WIDEST_ERROR,
             "live": {"lap": 6, "lap_dist_m": 10380.0, "lap_time_s": 190.0, "speed_kmh": 154.5,
                      "gear": 3, "raw_gear": 3, "neutral": False, "brake": 0.0, "neutral_s": 0.0},
             #: neither flag known: the longest sentence `_pit_block` can write
             "pit": {"lane": None, "box": False, "limiter": None, "mode": 2}}
    live = state["live"]
    answer = feed_module.build_snapshot(state, plan, now_s=1765000000.123)
    answer["car"] = feed_module._car_block(live, answer.get("corner"), live["lap_dist_m"])
    projection = _MapProjection()
    original = feed_module.map_view.projection_for
    feed_module.map_view.projection_for = lambda length_m: projection
    try:
        answer["map"] = feed_module.map_block(plan, live, plan.where)
    finally:
        feed_module.map_view.projection_for = original          # the world this machine really has
    answer["pit"] = feed_module._pit_block(state, recording=True)
    #: the strip's speed trace, in whichever of its two shapes is larger: a full window (574 B) or one
    #: whose every column is empty (698 B, the wider). Both are built by the endpoint's own function,
    #: so a column added to it is measured here without this test knowing how many there are.
    full_trace = feed_module.trace_block(plan, live, feed_module.SpeedHistory())
    empty_plan = feed_module.Plan()
    empty_plan.where = dict(plan.where)
    empty_trace = feed_module.trace_block(empty_plan, live, feed_module.SpeedHistory())
    answer["trace"] = max((full_trace, empty_trace),
                          key=lambda block: len(json.dumps(block).encode("utf-8")))
    answer.update({"age_s": 0.123, "stale": True, "refresh_hz": 2.0,
                   "health": {"refreshes": 999999, "last_ms": 12.34, "last_build_ms": 34.56,
                              "error": "TypeError: expected a string, got NoneType",
                              "building": True,
                              "build_error": "TypeError: expected a string, got NoneType"}})
    #: a plan's own note is a *different* answer from a corner's, so the widest of the two stands in
    answer["note"] = max(answer["note"], plan.note, key=len)
    return answer


#: The top-level blocks this measurement is about. A block added to the answer later is not part of it:
#: it has its own size to answer for, and the kilobyte below is where the next block comes from.
ANSWERED_BLOCKS = frozenset({"schema", "ready", "now_s", "source", "where", "lap", "reference", "last",
                            "pit", "corner", "next", "car", "session", "note", "map", "trace",
                            "age_s", "stale", "refresh_hz", "health"})


def test_the_payload_budget_is_measured_with_the_widest_strings_it_can_carry() -> None:
    """The budget is a measured number and a step above it, not a figure picked by hand.

    The rig's drive measured 2 031 B; this answer, with every string at its widest, measures more than
    that and less than the pin, and the pin plus the next block's allowance is the whole budget.
    """
    answer = _widest_answer()
    measured = {key: value for key, value in answer.items() if key in ANSWERED_BLOCKS}
    text = json.dumps(measured)
    size = len(text.encode("utf-8"))
    assert (answer["corner"] or {}) and answer["next"], "the widest answer carries both corner blocks"
    assert answer["map"] and answer["map"]["source"].endswith(".shtl")
    assert len(answer["pit"]["note"]) >= 80, answer["pit"]["note"]
    assert len(answer["reference"]["note"]) >= 100, answer["reference"]["note"]
    assert size > RIG_PAYLOAD_BYTES, f"the widest answer ({size} B) beats the rig's drive"
    assert size < BASE_PAYLOAD_BUDGET, size
    assert size + 1024 <= PAYLOAD_BUDGET, (size, PAYLOAD_BUDGET)


# ------------------------------------------------------------------------------ the reference kinds
def test_the_three_reference_choices_answer_the_laps_they_name() -> None:
    """On the rig's own drive: the best valid lap, and the last valid lap, are different laps.

    The numbers are the drive's own: lap 2 is the quickest valid lap (448.277 s as `session.json`
    states it) and lap 7 is the last valid lap finished (453.760 s). The last valid lap is also read
    off the drive's own rows, so the test fails on a drive whose laps changed rather than on a number
    this test made up.
    """
    folder = _drive(NATIVE)
    state = _state(folder)
    feed = _feed(folder, state, _settings(feed_module.DRIVE_BEST))
    feed.refresh()
    answer = feed.answer()
    assert answer["reference"]["lap"] == 2
    assert answer["reference"]["time_s"] == pytest.approx(448.277, abs=0.001)
    assert answer["reference"]["label"] == "your best lap of this drive"

    feed = _feed(folder, state, _settings(feed_module.PREVIOUS_VALID))
    feed.refresh()
    answer = feed.answer()
    assert answer["reference"]["kind"] == feed_module.PREVIOUS_VALID
    assert answer["reference"]["label"] == "your previous valid lap"
    assert answer["reference"]["lap"] == 7
    assert answer["reference"]["time_s"] == pytest.approx(453.76, abs=0.01)
    #: the drive's own rows agree: 7 is its last usable lap by number
    rows = [row for row in json.loads((folder / "session.json").read_text(encoding="utf-8"))["laps"]
            if row.get("type") == "timed" and row.get("valid") and row.get("reason") is None
            and isinstance(row.get("time_s"), (int, float))]
    assert max(int(row["number"]) for row in rows) == 7


def test_the_all_time_best_comes_from_an_earlier_drive(tmp_path: Path) -> None:
    """`all_time_pb` reads another drive; `drive_best` reads this one. Two folders prove it.

    The earlier folder holds the rig's lap 2 (448.277 s). Today's folder holds one slower lap, the
    rig's lap 5 (453.760 s), and is the drive being recorded. `drive_best` must answer today's lap and
    `all_time_pb` the earlier one — the app's own PB rule, from `laps.pb`.
    """
    source = _drive(NATIVE)
    earlier = _copy_drive(source, tmp_path / "sessions" / NATIVE, [2],
                          date_utc="2026-12-12T03:35:46Z")
    today = _copy_drive(source, tmp_path / "sessions" / f"{NATIVE}-today", [5],
                        date_utc="2026-12-12T09:00:00Z", live=True)
    state = _state(today)

    feed = _feed(today, state, _settings(feed_module.DRIVE_BEST))
    feed.refresh()
    answer = feed.answer()
    today_row = [row for row in json.loads((today / "session.json").read_text(encoding="utf-8"))["laps"]
                 if int(row["number"]) == 5][0]
    assert answer["reference"]["lap"] == 5, answer["reference"]
    assert answer["reference"]["time_s"] == pytest.approx(float(today_row["time_s"]), abs=0.001)
    assert float(today_row["time_s"]) > 448.277, "today's lap is the slower of the two"

    feed = _feed(today, state, _settings(feed_module.ALL_TIME_PB))
    feed.refresh()
    answer = feed.answer()
    assert answer["reference"]["kind"] == feed_module.ALL_TIME_PB
    assert answer["reference"]["label"] == "your best lap ever on this car and track"
    assert answer["reference"]["lap"] == 2, answer["reference"]
    assert answer["reference"]["time_s"] == pytest.approx(448.277, abs=0.001)
    assert feed._plan.reference_folder == earlier, "the ghost is the earlier drive's lap"


def test_the_all_time_best_takes_one_look_at_the_pool(tmp_path: Path, monkeypatch) -> None:
    """With the all-time best chosen, one plan build lists the drives once (rig 2026-12-14).

    Without one walk, every drive's answer listed the whole pool again and stat'ed every folder: on
    the rig's 144 drives one build took 500 s and 525 s, and the overlay showed nothing meanwhile.
    Here six drives of the same car and track stand in for the pool, and the number of listings is
    counted while the plan is built.
    """
    from core import session as core_session

    source = _drive(NATIVE)
    pool = tmp_path / "sessions"
    earlier = _copy_drive(source, pool / NATIVE, [2], date_utc="2026-12-12T03:35:46Z")
    for index, number in enumerate((3, 4, 6, 7)):
        _copy_drive(source, pool / f"{NATIVE}-{index}", [number],
                    date_utc=f"2026-12-12T0{4 + index}:00:00Z")
    today = _copy_drive(source, pool / f"{NATIVE}-today", [5], date_utc="2026-12-12T09:00:00Z",
                        live=True)
    listings = []
    real = core_session._folders_on_disk

    def counted(base):
        listings.append(str(base))
        return real(base)

    monkeypatch.setattr(core_session, "_folders_on_disk", counted)
    feed = _feed(today, _state(today), _settings(feed_module.ALL_TIME_PB))
    feed.refresh()

    assert feed.answer()["reference"]["time_s"] == pytest.approx(448.277, abs=0.001)
    assert feed._plan.reference_folder == earlier
    assert len(listings) == 1, f"the pool was listed {len(listings)} times for one plan"


def test_a_change_of_the_choice_rebuilds_the_plan_and_needs_no_new_lap() -> None:
    """The driver's pick is read twice a second; a change costs one plan, not one per request."""
    folder = _drive(NATIVE)
    state = _state(folder)
    chosen = {"reference": feed_module.DRIVE_BEST, "allow_invalid": False}
    feed = feed_module.Feed(lambda: state, sessions_dir=lambda: folder.parent,
                            settings=lambda: dict(chosen))
    feed.refresh()
    plan = feed._plan
    assert feed.answer()["reference"]["lap"] == 2
    assert feed._plan is plan, "the same bytes and the same choice: no rebuild"

    chosen["reference"] = feed_module.PREVIOUS_VALID
    feed.refresh()
    assert feed._plan is not plan, "a new choice is a new plan"
    rebuilt = feed._plan
    assert feed.answer()["reference"]["lap"] == 7

    for _ in range(5):
        feed.answer()
    assert feed._plan is rebuilt, "requests answer from the plan the thread built"
    assert feed._plan.settings["reference"] == feed_module.PREVIOUS_VALID


# ---------------------------------------------------------------------------- a lap the game invalid
def test_an_invalid_lap_is_the_reference_only_when_asked_for_and_is_marked(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Off by default: a cut or crashed lap is not the line to learn. On, it is — and it says so.

    The clock is taken from a curve this test builds, so the invalid lap can be the quicker one
    without inventing a recording: the *selection* is what is under test here, and the recording it
    would come from is covered by the drive's own tests above.
    """
    source = _drive(NATIVE)
    # lap 6 is a copy of lap 2's file, so the folder's rows can call it what they like
    folder = _copy_drive(source, tmp_path / "sessions" / NATIVE, [2, 6], live=True)
    record = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    by_number = {int(row["number"]): row for row in record["laps"]}
    by_number[2].update({"time_s": 448.0, "valid": True, "reason": None})
    by_number[6].update({"time_s": 440.0, "valid": False, "reason": "crashed"})
    (folder / "session.json").write_text(json.dumps(record), encoding="utf-8")

    length = float(record["track_length_m"])

    def fake_curve(cls, path, number, *, source="") -> feed_module.Curve:
        return feed_module.Curve(int(number), str(path),
                                 [0.0, length / 2.0, length],
                                 [0.0, (440.0 if int(number) == 6 else 448.0) / 2.0,
                                  (440.0 if int(number) == 6 else 448.0)],
                                 {})

    monkeypatch.setattr(feed_module.Curve, "from_store", classmethod(fake_curve))
    state = _state(folder)
    feed = _feed(folder, state, _settings(feed_module.DRIVE_BEST))
    feed.refresh()
    answer = feed.answer()
    assert answer["reference"]["lap"] == 2, answer["reference"]
    assert answer["reference"]["valid"] is True

    feed = _feed(folder, state, _settings(feed_module.DRIVE_BEST, allow_invalid=True))
    feed.refresh()
    answer = feed.answer()
    assert answer["reference"]["lap"] == 6, answer["reference"]
    assert answer["reference"]["valid"] is False
    assert answer["reference"]["invalid_why"] == "crashed"
    assert "called invalid" in answer["reference"]["note"], answer["reference"]
    assert "crashed" in answer["reference"]["note"]


def test_the_previous_valid_choice_ignores_the_allow_invalid_setting(tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """`previous_valid` is the promise in its name: the setting cannot make it an invalid lap."""
    folder = _copy_drive(_drive(NATIVE), tmp_path / "sessions" / NATIVE, [2, 6], live=True)
    record = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    for row in record["laps"]:
        if int(row["number"]) == 6:
            row.update({"time_s": 440.0, "valid": False, "reason": "off_track"})
    (folder / "session.json").write_text(json.dumps(record), encoding="utf-8")

    def fake_curve(cls, path, number, *, source="") -> feed_module.Curve:
        seconds = 440.0 if int(number) == 6 else 448.0
        return feed_module.Curve(int(number), str(path), [0.0, 1000.0, 25_389.0],
                                 [0.0, seconds / 2.0, seconds], {})

    monkeypatch.setattr(feed_module.Curve, "from_store", classmethod(fake_curve))
    feed = _feed(folder, _state(folder),
                 _settings(feed_module.PREVIOUS_VALID, allow_invalid=True))
    feed.refresh()
    answer = feed.answer()
    assert answer["reference"]["lap"] == 2, answer["reference"]
    assert answer["reference"]["valid"] is True


# ------------------------------------------------------------------------------------ the settings
def test_the_settings_file_round_trips_and_a_kind_this_build_does_not_offer_is_refused(
        tmp_path: Path) -> None:
    """One small file, two values; a name that is not a choice is a sentence, not a silent default."""
    path = tmp_path / "overlay-settings.json"
    assert feed_module.read_settings(path) == {"reference": "drive_best", "allow_invalid": False}

    saved = feed_module.write_settings({"reference": "all_time_pb", "allow_invalid": "1"}, path)
    assert saved == {"reference": "all_time_pb", "allow_invalid": True}
    assert feed_module.read_settings(path) == saved
    assert json.loads(path.read_text(encoding="utf-8")) == saved

    with pytest.raises(ValueError, match="no reference lap called"):
        feed_module.write_settings({"reference": "fastest"}, path)
    assert feed_module.read_settings(path) == saved, "a refused write changes nothing"

    path.write_text("{not json", encoding="utf-8")
    assert feed_module.read_settings(path) == {"reference": "drive_best", "allow_invalid": False}
    assert feed_module.clean_settings({"reference": "nonsense", "allow_invalid": 1}) == {
        "reference": "drive_best", "allow_invalid": True}
    assert feed_module.clean_settings(None) == {"reference": "drive_best", "allow_invalid": False}


def test_the_page_offers_the_choice_and_the_route_saves_it(tmp_path: Path,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """The page's form, the route behind it, and the feed following what was saved.

    The form is the page's own (no script), so what the driver clicks posts to
    `POST /api/overlay/settings`; the route writes the file and sends the browser back to the page.
    """
    from fastapi.testclient import TestClient

    from core import serve

    path = tmp_path / "overlay-settings.json"
    monkeypatch.setattr(feed_module, "settings_path", lambda: path)
    monkeypatch.setattr(feed_module, "_SETTINGS_CACHE", None)
    client = TestClient(serve.app)

    listing = client.get("/api/overlay/settings").json()
    assert listing["reference"] == "drive_best"
    assert [choice["value"] for choice in listing["choices"]] == list(feed_module.REFERENCE_KINDS)

    page = client.get("/").text
    assert "which lap the gap is measured against" in page
    assert 'action="/api/overlay/settings"' in page
    assert 'name="reference"' in page and 'name="allow_invalid"' in page

    response = client.post("/api/overlay/settings",
                           data={"reference": "previous_valid", "allow_invalid": "1"},
                           follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    saved = feed_module.read_settings(path)
    assert saved == {"reference": "previous_valid", "allow_invalid": True}

    again = client.get("/api/overlay/settings").json()
    assert again["reference"] == "previous_valid" and again["allow_invalid"] is True
    assert 'value="previous_valid" selected' in client.get("/").text

    refused = client.post("/api/overlay/settings", json={"reference": "fastest"})
    assert refused.status_code == 400
    assert "no reference lap called" in refused.json()["detail"]

    saved_json = client.post("/api/overlay/settings",
                             json={"reference": "all_time_pb", "allow_invalid": False}).json()
    assert saved_json == {"reference": "all_time_pb", "allow_invalid": False}

    # and the overlay's own thread follows it, without anybody restarting anything
    folder = _drive(NATIVE)
    feed = feed_module.Feed(lambda: _state(folder), sessions_dir=lambda: folder.parent,
                            settings=feed_module.read_settings)
    feed.refresh()
    assert feed.answer()["reference"]["kind"] == feed_module.ALL_TIME_PB
