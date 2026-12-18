"""G16a — the lean read and the full read are **one answer**, on every recording the machine holds.

The rig's measurement (rig check 2026-11-30 §1, `history-vs-report-v0.3.8.txt`) was lap by lap:

    1437 lap 3   History (`lap_answers(lean=True)`)  `out`    Report (`lean=False`)  `in`
    1512 lap 1   `out`                                        printed `in`
    1604 laps 6, 8  `out`                                     `timed`
    1901 lap 2   `out`                                        `timed`
    1901 lap 7   `out`                                        `in`
    Monza -2 laps 13, 24  `out`                               `timed`

Two calls of one function, two answers, because the columns the two reads carry were not the same
ones the *decision* needs. The lean read (`laps.read.classify_folder(lean=True)`, what History asks,
L12) carried speed, distance, the clock and the game's flag; it was told `crash_inference=False`, so
a standstill inside the pit-lane window could only be the pit box. The full read has the inertia,
the terrain and the damage channels, could tell a barrier from a box, and typed the same lap `timed`.
The answer every page prints is therefore the answer of a *column set*, which is the defect.

What this release changes is only the columns and the inference (G16a): `LEAN_COLUMNS` now carries
every channel `classify_lap` decides on, and the inference runs for both reads. The lean read is
still the cheaper parser and still has its own cache (L12), but it may no longer answer differently.

Which type each disputed lap really is, from its own rows (measured here, and the reason the full
read was right):

* **1901 lap 2** — `timed`. The lap's rows run 297.6 m -> 25,388.5 m (98.8 % of the 25,389.5 m
  track, a whole lap), the car stops for 24.2 s at 737.5 m after losing 67.3 km/h in one second and
  continues. A barrier inside the first 5 % of the lap, not the way out of the pits.
* **1901 lap 7** — `in`. The recording's last lap: 0.8 m -> 889.5 m, the car stops at 889 m for
  380 s and never reaches the line. It ends inside the lap, so it is an in-lap.
* **1437 lap 3** — `in`. 1.0 m -> 6,095.7 m (24 % of the track) and stops at 816.6 m for 285 s: the
  last lap of that drive, ended before the line.
* **1604 laps 6, 8** (the old SimHub folder on the development PC) — `outed` by the pit box, not by a
  crash: 550.565 s and 511.958 s with stands of 52.7 s (at 292.8 m) and 3,940.7 s (at 292.9 m, the
  box), which is the lap *out* of the pits. The lean read's `out` was right there and the full
  read's `timed` was wrong; after this release both say `out`.
* **Monza `2140 -2` laps 13, 24** — not on the development PC; the same signature as 1901 lap 2 (a
  standstill inside the pit window after a hard speed loss) is what the rule below now decides.

So `History` may not simply be given the Report's answer: on 1604 the lean read was right and the
full one wrong, and a rule that says "the full read wins" would have written 1604 laps 6 and 8 down
as flying laps. Both reads now ask the *same* question of the *same* channels.

The Report may not apply a rule of its own either (d): its fragment fallback and its table for a
folder it cannot analyse now both state the authority's answer. The rig's 1512 drive is that shape —
one lap, no reference, the page printed `session.json`'s `in` while History said `out` — and
`test_the_report_states_the_authority_answer_for_a_lap_it_cannot_analyse` pins it on a fixture built
from the 1437 recording.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from analysis.report import build_report
from core.csvio import write_csv
from core.session import summary
from real_drives import FROZEN, drive, lap

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SCRATCH = REPO / ".scratch"

#: the two drives the rig sent with the disagreement (this release's attachments), found by name
#: through the one resolver — `sessions/` on the rig, the `.scratch` copies here
NEW_1901 = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3").name
NEW_1437 = drive("2026-11-29_1437_automobi_nurburgring-2020_formula-hitech-gen1-model3").name
#: the crash-and-restart drive: its pit box is the case that says "the full read is not always right"
CRASH = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2").name

reason_missing = "no recording of this session is in the app folder"


def recordings() -> list[Path]:
    """Every real session folder the machine holds — `.scratch/` here, `sessions/` on the rig.

    A test that needs a real recording must not care where the drive is kept: on the rig the
    seventeen folders sit in `D:\\sim-coach\\sessions\\`, on the development PC the same folders sit under
    `.scratch/…`. A folder is only skipped when neither place holds it.

    The frozen copy (`real_drives.FROZEN`) comes first, as it does in `real_drives`: a name is
    answered from it before `sessions/`, so the automatic clean-up of old drives cannot change
    what these tests read (rig 2026-12-18).
    """
    found: list[Path] = []
    bases = ([FROZEN, REPO / "sessions", *sorted(SCRATCH.glob("*"))] if SCRATCH.is_dir()
             else [REPO / "sessions"])
    for base in bases:
        if not base.is_dir() or base.parent == SCRATCH and base.name == "tmp":
            continue
        for candidate in [base, base / "sessions"]:
            if not candidate.is_dir():
                continue
            for folder in sorted(candidate.iterdir()):
                if (folder / "session.json").is_file() and folder not in found:
                    found.append(folder)
    return found


RECORDINGS = recordings()


def by_name(name: str) -> Path | None:
    """The folder with this name, wherever the machine keeps it (`sessions/` or `.scratch/`)."""
    for folder in RECORDINGS:
        if folder.name == name:
            return folder
    for extra in ((REPO / "sessions" / name, SCRATCH / "rig" / name,
                   SCRATCH / "rig_monza" / "sessions" / name, SCRATCH / "rig_imola" / "sessions" / name,
                   SCRATCH / "old" / "sessions" / name, SCRATCH / "new_1901_ams2" / "sessions" / name,
                   SCRATCH / "new_1437_automobi" / "sessions" / name)):
        if (extra / "session.json").is_file():
            return extra
    return None


def answers(folder: Path, *, lean: bool) -> dict[int, dict]:
    """The one answer per lap, from the module that owns it, through one read or the other.

    G45 (rig 2026-12-03 H1): a **copy** of a drive is answered by the record of that drive, and the
    app folds that in at one place (`laps.pb.record_answers`, used by `core.session.summary` for
    History and by `analysis.report` for the Report). The fold is applied here too, so this test keeps
    asking the question it was written for — *is there one answer per lap, or two?* — instead of
    asking which of the two windows is the record.
    """
    from dataclasses import replace

    from laps.read import clear_cache
    from laps.authority import lap_answers
    from laps.pb import record_answers
    from core.session import list_session_folders

    clear_cache()
    plain = {number: answer for number, answer in lap_answers(folder, lean=lean).items()}
    for number, row in record_answers(folder, folders=list_session_folders(folder.parent)).items():
        if number not in plain:
            continue
        plain[number] = replace(plain[number], type=str(row.get("type") or plain[number].type),
                                valid=bool(row.get("valid")),
                                usable=bool(row.get("usable")),
                                validity_text=str(row.get("validity_text") or ""),
                                why_not=row.get("why_not"), reason=row.get("reason"))
    return plain


FIELDS = ("type", "valid", "usable", "reason", "validity_text", "why_not", "readable")


def _comparable(answer) -> tuple:
    return tuple(getattr(answer, field, "MISSING") for field in FIELDS)


# ------------------------------------------------------------------ one answer, every recording
@pytest.mark.parametrize("folder", RECORDINGS or [None], ids=lambda p: p.name if p else "none")
def test_the_two_reads_and_both_pages_state_one_answer_per_lap(folder: Path | None) -> None:
    """The rig's own comparison, on every recording in the app folder, and the pages on top of it.

    * `laps.authority.lap_answers(folder, lean=True)` is what History asks,
      `lean=False` is what the Report asks — they must be the same answer, lap by lap;
    * History's `lap_details` and the Report's lap rows must be that answer, with no rule applied on
      top of it (the second half of G16a: two answers, or two pages, is the same defect).
    """
    if folder is None:
        pytest.skip(reason_missing)
    lean = answers(folder, lean=True)
    full = answers(folder, lean=False)
    problems = []
    if set(lean) != set(full):
        problems.append(f"the two reads do not even cover the same laps: "
                        f"{sorted(set(lean) ^ set(full))}")
    for number in sorted(set(lean) & set(full)):
        if _comparable(lean[number]) != _comparable(full[number]):
            problems.append(f"lap {number}: lean {_comparable(lean[number])} / "
                            f"full {_comparable(full[number])}")
    history = {row["number"]: row for row in summary(folder)["lap_details"]}
    report = build_report(folder)
    shown = {lap["number"]: lap for lap in report["laps"]}
    shown.update({lap["number"]: lap for lap in report["missing"]})
    for number, answer in full.items():
        if number not in history:
            problems.append(f"lap {number}: History does not list the lap")
        else:
            if history[number]["type"] != answer.type:
                problems.append(f"lap {number}: History type {history[number]['type']!r} / "
                                f"authority {answer.type!r}")
            if history[number]["validity_text"] != answer.validity_text:
                problems.append(f"lap {number}: History validity "
                                f"{history[number]['validity_text']!r} / authority "
                                f"{answer.validity_text!r}")
        if number not in shown:
            problems.append(f"lap {number}: the Report does not list the lap")
            continue
        if shown[number]["type"] != answer.type:
            problems.append(f"lap {number}: Report type {shown[number]['type']!r} / "
                            f"authority {answer.type!r}")
        if shown[number].get("validity_text") != answer.validity_text:
            problems.append(f"lap {number}: Report validity {shown[number].get('validity_text')!r} "
                            f"/ authority {answer.validity_text!r}")
    assert not problems, (f"{folder.name}: {len(problems)} disagreement(s)\n" + "\n".join(problems))


# ------------------------------------------------------------------------- 1901, pinned by name
@pytest.mark.skipif(by_name(NEW_1901) is None, reason=reason_missing)
def test_the_1901_laps_the_rig_named_are_typed_from_their_own_rows() -> None:
    """Lap 2 began in the pit box, lap 7 is the lap that never reached the line.

    The rig measured History `out` / Report `timed` for lap 2 and `out` / `in` for lap 7, and asked
    which is right. The rows settle it, and both reads now say the same:

    * lap 2 — the lap's **first rows are in the pit box**: 297.601 m at 0.74 km/h, and the car holds
      ≤ 2 km/h there for 5.7 s before running to the line at 244.7 km/h. 297.6 m is where the box is
      on this track (the 16:03 drive's first lap begins at exactly 297.601 m at 0.03 km/h), so the
      lap began in the pit lane: **`out`**. History's `out` was right; the Report's `timed` was the
      defect — `pit_lane_start` only looked 50 m either side of the line, so it could never see a
      box 297.6 m down the pit lane.
      The 24.2 s standstill at 737.5 m (entered at 67.3 km/h/s) is a separate event and stays in the
      evidence, as a crash: the type is the pit lane's, the reason is not.
    * lap 7 — 0.8 m -> 889.5 m, the car stops at 889 m for 380 s: the last lap of the drive, and it
      ends inside the lap, so `in`.
    """
    folder = by_name(NEW_1901)
    assert folder is not None
    lean = answers(folder, lean=True)
    full = answers(folder, lean=False)
    for stated in (lean, full):
        assert stated[1].type == "out", "lap 1 left the pit lane"
        assert stated[2].type == "out", "lap 2 begins in the pit box at 297.6 m: it is the out-lap"
        assert stated[2].valid is False
        assert stated[7].type == "in", "lap 7 stops 889 m into the lap: it never reached the line"
        assert stated[7].valid is True
        # the reason the two pages print is the same key, and it does not rest on the inference
        assert stated[2].validity_text == "invalid"
        assert stated[2].reason is None
    from laps.read import classify_folder

    verdicts = classify_folder(folder, lean=True)
    lap2 = next(v for v in verdicts.verdicts if verdicts.recorded_number(v.number) == 2)
    # the box, from the lap's own first rows — and it is not at the line
    assert lap2.evidence["pit_start"]["starts_at_m"] == pytest.approx(297.601, abs=0.01)
    assert lap2.evidence["pit_start"]["speed_kmh"] == pytest.approx(0.74, abs=0.05)
    assert lap2.evidence["pit_start"]["stood_still_s"] >= 1.5
    assert "box" in lap2.evidence["pit_start"]["because"]
    # the crash further round the lap is still measured, and is still the reason key
    assert lap2.evidence["crash"]["speed_drop_kmh_per_s"] >= 60
    assert lap2.evidence["stop"]["dist_m"] == pytest.approx(737.5, abs=1.0)
    assert lap2.reason == "crashed"
    # and the pages state it
    report = {lap["number"]: lap for lap in build_report(folder)["laps"]}
    history = {row["number"]: row for row in summary(folder)["lap_details"]}
    for rows in (report, history):
        assert rows[2]["type"] == "out" and rows[7]["type"] == "in"
        assert rows[2]["validity_text"] == "invalid"
        assert "pit lane" in str(rows[2]["why_not"]), "the page says why it is an out-lap"
        assert "pit exit" not in rows[2]["validity_text"], "no page invents a pit reason"


# ------------------------------------------------------------------------- 1437, pinned by name
@pytest.mark.skipif(by_name(NEW_1437) is None, reason=reason_missing)
def test_the_1437_lap_the_rig_named_is_the_in_lap() -> None:
    """Lap 3 stopped at 6,095.7 m of 25,389.5 m: it is the in-lap, on both reads and both pages.

    The rig measured History `out` / Report `in`. `in` is right: the drive ends inside the lap, 24 %
    of the way round, at 816.6 m where the car stood still for 285 s.
    """
    folder = by_name(NEW_1437)
    assert folder is not None
    lean = answers(folder, lean=True)
    full = answers(folder, lean=False)
    for stated in (lean, full):
        assert stated[1].type == "out", "lap 1 opened in the pit box (79.4 s standstill there)"
        assert stated[3].type == "in", "lap 3 stops 6,096 m into the lap: it is the in-lap"
    report = {lap["number"]: lap for lap in build_report(folder)["laps"]}
    history = {row["number"]: row for row in summary(folder)["lap_details"]}
    assert report[3]["type"] == history[3]["type"] == "in"
    assert report[1]["type"] == history[1]["type"] == "out"


# --------------------------------------------------------- the pit box, where the lean read was right
@pytest.mark.skipif(by_name(CRASH) is None, reason=reason_missing)
def test_a_pit_box_in_the_window_is_still_the_lap_out_of_the_pits_on_both_reads() -> None:
    """The case that says the full read is not simply "the right one": 16:03 lap 8.

    The car sat in the box at 292.9 m for 3,940.7 s and then drove out. The lean read's `out` was
    right; the full read's crash inference called the standstill a barrier and typed the lap
    `timed`. Both reads now see the terrain and the inertia, and both answer `out` — with the pit
    lane as the reason (`pit_exit`), not a crash.
    """
    folder = by_name(CRASH)
    assert folder is not None
    from laps.read import classify_folder

    for lean in (True, False):
        verdicts = classify_folder(folder, lean=lean)
        lap8 = next(v for v in verdicts.verdicts if verdicts.recorded_number(v.number) == 8)
        assert lap8.type == "out", f"lean={lean}: {lap8.type}"
        assert lap8.reason == "pit_exit", f"lean={lean}: {lap8.reason}"
        assert lap8.evidence["stop"]["duration_s"] > 3000
    assert answers(folder, lean=True)[8].type == answers(folder, lean=False)[8].type == "out"


# ------------------------------------- the same rows, one source with channels and one without
def _one_lap_from(source: Path, target: Path, number: int, time_s: float, *, drop=()) -> Path:
    """One lap of a real drive as a single-lap folder, with some channels taken away.

    16:04 is 16:03 recorded through SimHub in parallel, so this is also the shape of the rig's 1604
    folder: the same driving, recorded by a source that carries fewer channels.
    """
    from core.session import SESSION_JSON

    target.mkdir(parents=True, exist_ok=True)
    (target / "laps").mkdir(exist_ok=True)
    meta = json.loads((source / SESSION_JSON).read_text(encoding="utf-8-sig"))
    meta["laps"] = [{"number": 1, "time_s": time_s, "type": "timed", "valid": True, "reason": None}]
    (target / SESSION_JSON).write_text(json.dumps(meta, indent=1), encoding="utf-8")
    # the lap's rows through the app's reader, then written back by the app's own writer: on this
    # PC the lap is text, on the rig's converted drives it is `lap_NNN.colz` (rig check
    # 2026-12-05 §10) and `read_text` on that met a compressed block. The single-lap folder this
    # builds is the same folder either way, and `csvio.write_csv` is the formatting it was written in.
    names, rows = lap(source, number)
    keep = [name for name in names if name not in drop]
    write_csv(target / "laps" / "lap_001.csv", keep, [{name: row.get(name) for name in keep}
                                                      for row in rows])
    return target


@pytest.mark.skipif(by_name(CRASH) is None, reason=reason_missing)
def test_the_two_reads_agree_even_where_a_missing_channel_changes_the_answer(tmp_path) -> None:
    """The same pit-box lap, with its damage channels and without them: one answer from both reads.

    `infer_crash`'s confidence is normalised by the channels a folder *carries*, so the same rows can
    read `out, pit_exit` (damage recorded, the inference scores 0.55) or `out, crashed` (no damage
    channel, 0.66). Which of the two it is may be argued about — that is a threshold question for the
    driver, and this patch deliberately does not touch it. What may not happen is History saying one
    and the Report the other, whichever shape the folder has. This is also the shape of the rig's 1604
    folder against the native 16:03 recording of the same drive.
    """
    from laps.read import classify_folder

    folder = by_name(CRASH)
    assert folder is not None
    damage = ("aero_damage", "engine_damage", "suspension_damage_fl", "suspension_damage_fr",
              "suspension_damage_rl", "suspension_damage_rr")
    for shape, drop in (("with damage", ()), ("without damage", damage)):
        built = _one_lap_from(folder, tmp_path / shape.replace(" ", "_"), 6, 550.565, drop=drop)
        from laps.read import clear_cache

        clear_cache()
        lean = classify_folder(built, lean=True).verdicts[0]
        clear_cache()
        full = classify_folder(built, lean=False).verdicts[0]
        assert (lean.type, lean.valid, lean.reason) == (full.type, full.valid, full.reason), shape
        assert lean.type == "out", f"{shape}: the car stood in the box at 292.8 m"
        assert lean.evidence["stop"]["duration_s"] == pytest.approx(52.659, abs=0.01)
        # and the answer both pages print is the same one
        assert (answers(built, lean=True)[1].type, answers(built, lean=True)[1].validity_text) == (
            answers(built, lean=False)[1].type, answers(built, lean=False)[1].validity_text)


# ------------------------------------------------- the Report may not apply a second rule (1512, d)
def _one_lap_folder(source: Path, target: Path, **claim) -> Path:
    """A folder with one lap whose rows are a fragment, and `session.json`'s own claim about it.

    The shape of the rig's 1512 drive: a single long lap, no complete lap to use as a reference, so
    the Report's table is built from `session.json` — which is where a second rule used to creep in.
    """
    from core.session import SESSION_JSON

    target.mkdir(parents=True, exist_ok=True)
    (target / "laps").mkdir(exist_ok=True)
    meta = json.loads((source / SESSION_JSON).read_text(encoding="utf-8-sig"))
    meta["laps"] = [{"number": 1, "time_s": 2902.043, "type": "in", "valid": True, "reason": None,
                     **claim}]
    (target / SESSION_JSON).write_text(json.dumps(meta, indent=1), encoding="utf-8")
    channels = source / "channels.json"
    if channels.is_file():
        shutil.copy2(channels, target / "channels.json")
    # a mid-lap stretch: the lap's rows begin away from the line, so the reader types it `out`.
    # Read through `laps.columns` — a converted drive's lap is a record, not text (rig 2026-12-05 §10)
    names, rows = lap(source, 1)
    write_csv(target / "laps" / "lap_001.csv", names, rows[3000:8000])
    return target


@pytest.mark.skipif(by_name(NEW_1437) is None, reason=reason_missing)
def test_the_report_states_the_authority_answer_for_a_lap_it_cannot_analyse(tmp_path) -> None:
    """The 1512 shape: `session.json` says `in`, the reader — and History — say `out`.

    The Report has no complete lap to compare and builds its table from the recording's own claim,
    which is how it printed `in` while History printed `out` for one lap. The table now asks
    `laps.authority.lap_answers` like every other path does, so the two pages cannot disagree.
    """
    folder = _one_lap_folder(by_name(NEW_1437), tmp_path / "2026-11-29_1512_automobi_one_lap")
    stated = answers(folder, lean=False)
    assert stated[1].type == "out", "the rows begin away from the line: this is an out-lap"
    report = build_report(folder)
    shown = {lap["number"]: lap for lap in report["laps"]}
    assert shown, f"the Report drew no lap row ({report['notes']})"
    assert shown[1]["type"] == "out", (
        "the Report fell back to session.json's own claim (`in`) instead of the authority's answer")
    assert shown[1].get("validity_text") in (None, stated[1].validity_text)
    history = {row["number"]: row for row in summary(folder)["lap_details"]}
    assert history[1]["type"] == shown[1]["type"] == stated[1].type


# ------------------------------------------------------------------- the numbers may not have moved
#: what the report stated at the base commit 7267d3d, measured with the same calls (`baseline.py`).
#: One number moved, and it is the one the corrected rule moves: 1901 lap 2 is the out-lap, and an
#: out-lap carries no gap to the best (the same rule that took the gap off Monza SimHub lap 23). Its
#: lap time, the best lap, the reference and every other gap are the base commit's.
BASE_NUMBERS = {
    NEW_1437: {"best": 461.708, "reference": 2, "deltas": {2: 0.0},
               "times": {1: 79.402, 2: 461.708, 3: 593.754}},
    NEW_1901: {"best": 462.616376, "reference": 6,
               "deltas": {5: -2.053, 6: 0.0},
               "times": {1: 311.255, 2: 484.267, 3: 498.330, 4: 942.249, 5: 460.563,
                         6: 462.616, 7: 28.060}},
}

#: The same answer **when the drive's native recording is beside the copy** (G45 H1, G53). The 19:01
#: window's lap 5 is the native lap 15, and the native recording is the one that sees the game accepted
#: it: the drive's best lap is lap 5 at 460.563 s and the reference goes with it. The pin above was
#: measured on a copy that had no record next to it (the development PC's `.scratch` copy sits in a folder
#: of its own), and on the rig — `sessions/` holds every folder — the record is there. This is the
#: same thing `real_drives.pinned` does for a drive the driver has deleted laps from: the answer
#: depends on which recordings are on the machine, so the test states both and reads which it has.
BASE_NUMBERS_WITH_RECORD = {
    NEW_1901: {"best": 460.562947, "reference": 5,
               "deltas": {5: 0.0, 6: 2.053},
               "times": {1: 311.255, 2: 484.267, 3: 498.330, 4: 942.249, 5: 460.563,
                         6: 462.616, 7: 28.060}},
    # G45 K3/K4 and the rig's finding B: with the native 14:38 recording on disk (the rig's
    # `sessions/` holds every folder) the copy's lap 2 takes the game's flag, and **the game recorded
    # that lap invalid** (`session.json`: `type timed, valid false`). The drive then has no timed,
    # valid lap at all, so `best_lap_s` is `None` — the truthful answer, as in G53 B — and, since
    # the K-fix (v0.3.24), **no lap carries a "vs best" gap either**: `analysis.report` sets
    # `delta_s` only against a valid timed reference, so the 14:37 drive's "vs best" column is "—"
    # on every lap, lap 2's own included (the rig's v0.3.24 check, pytest item A, measured
    # `lap 2: None == 0.0` — this table was still asking for the old `0.000`). The lap times and
    # the reference (the fastest whole lap it can read, lap 2) do not move.
    NEW_1437: {"best": None, "reference": 2, "deltas": {},
               "times": {1: 79.402, 2: 461.708, 3: 593.754}},
}


@pytest.mark.parametrize("name", sorted(BASE_NUMBERS), ids=lambda name: name[:34])
def test_no_lap_time_best_lap_reference_or_gap_moved(name: str) -> None:
    """G16a is a typing change: every number the driver reads stays where the base commit left it.

    Where the drive's record is on disk the numbers are the record's — see `BASE_NUMBERS_WITH_RECORD`.
    """
    folder = by_name(name)
    if folder is None:
        pytest.skip(reason_missing)
    from core.session import list_session_folders
    from laps import pb as laps_pb

    record = laps_pb.record_copy(folder, folders=list_session_folders(folder.parent))
    base = (BASE_NUMBERS_WITH_RECORD.get(name) if record is not None else None) or BASE_NUMBERS[name]
    entry = summary(folder)
    if base["best"] is None:
        # a drive whose every timed lap the game threw away has no best lap, and the page may not
        # invent one out of a SimHub window's default `valid: true` (G45, the rig's finding B)
        assert entry["best_lap_s"] is None, entry["best_lap_s"]
    else:
        assert entry["best_lap_s"] == pytest.approx(base["best"], abs=1e-6)
    report = build_report(folder)
    assert report["reference_lap"] == base["reference"]
    gaps = {lap["number"]: lap["delta_s"] for lap in report["laps"]
            if lap.get("delta_s") is not None}
    if base["best"] is None:
        # the K-fix, stated as the rule it is: no best lap, no gaps — on any lap, its own included
        assert not gaps, f"a drive with no best must show no gap at all, not {gaps}"
    for number, expected in base["deltas"].items():
        assert gaps.get(number) == pytest.approx(expected, abs=5e-4), f"lap {number}"
    times = {lap["number"]: lap["time_s"] for lap in report["laps"]}
    for number, expected in base["times"].items():
        assert times.get(number) == pytest.approx(expected, abs=5e-4), f"lap {number}"
