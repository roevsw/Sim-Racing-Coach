"""G45's three leftovers — K2, K3, K4 — and the "not known" validity rule with its safeguards.

THE RIG'S FINDINGS (rig check of v0.3.22, 2026-12-03, §K2–K4). One evening of Nordschleife driving
was recorded by two windows at once: the game's own (`native_ams2`, `…_1603_…-2` and `…_1438_…`) and a
SimHub one (`…_1437_automobi…`, `…_1604_…`, `…_1901_…`). `laps.pb` pairs the two windows of one drive
and lets the **record** — the native copy — answer a copy's lap. Three things it answered wrongly:

* **K4: a verdict about the record's *recording*, not about the lap.** 14:37 lap 1 is a 79.402 s
  out-lap from the pit exit; it ends when native 14:38 lap 1 ends, and native 14:38 lap 1 holds only
  **1.970 s** of rows because that window started inside the lap. The game recorded that lap
  `out, valid true`; the native *reader*, seeing only its own fragment, calls it `invalid – restart`,
  and the copy printed that. A restart or a jump is a statement about one window's rows.
* **K3: one row saying two things.** 14:37 lap 2 read `timed … invalid – warm-up / out-lap`: its own
  type, the game's validity (`timed, valid false`) and the **native reader's** reason from the other
  window's rows. `warm_up` means "the lap after this recording's restart" — not true of the lap the
  SimHub window recorded.
* **K2: a lap whose number shifted by a fragment.** 16:04 lap 11 is a two-row wrap of 0.022 s that the
  native window never wrote, so from there the numbers differ by one: 16:04 lap 12 (457.680 s) is
  native lap 11 (457.741 s), 0.061 s apart, and it kept "(conditions unknown)" because the rule only
  ever compared the same number.

And the driver's decision of 2026-12-03: **an untied SimHub lap must not print "valid"** — that word
came from the R5 default (`ingest.simhub` writes `lap_valid = 1` where the game supplies no
invalidation channel) and from a SimHub `session.json` that writes `valid: true` for every lap. It
prints **`validity not known`** instead — but only with the safeguards this file pins:

* `valid` does **not** move, so `laps.pb.qualifying`, `personal_best`, `one_copy` and
  `analysis.theory.theoretical_best` treat such a lap exactly as before: a drive recorded **only**
  through SimHub still has a best lap and an ideal lap (both built below, on a synthetic drive);
* the record still answers a lap it tied, and then the sentence is the game's again (`valid`, or the
  record's own invalidity);
* an impact the analysis found is still printed (`hit something`), without the claim `lap still valid`,
  which nothing on file makes.

**Can SimHub report lap validity at all?** Yes in mechanism, no in substance for this driver's game —
see `test_what_simhub_can_say_about_lap_validity`, which states the evidence found and the two
references it comes from.
"""

from __future__ import annotations

import csv
import gzip
import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from real_drives import drive, needs

from analysis import theory
from core.csvio import format_value
from laps.columns import lap_file_of, lap_files, rows_for as lap_rows_for
from core import session as sessions
from ingest.synthetic import SyntheticTrack, write_session
from laps import pb
from laps.authority import lap_answers, lap_state
from laps.classify import (IMPACT_TEXT, RECORDING_REASONS, VALIDITY_NOT_KNOWN,
                           validity_stated)

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 3, corners=8, corner_radius_m=20.0)

#: the rig's drives, wherever this machine keeps them
NURB_1437 = drive("2026-11-29_1437_automobi_nurburgring-2020_formula-hitech-gen1-model3")
NURB_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
NURB_1604 = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")
NURB_1901 = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")

reason_missing = "the recording is in neither sessions/ nor .scratch/"


@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """The measured sector grids live in a folder of their own, so no test answers from another's."""
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    yield
    from analysis import timeloss
    from laps.read import clear_cache

    clear_cache()
    timeloss.clear_caches()
    pb.forget()
    theory.forget()


# ------------------------------------------------------------------------------- the K4/K3 fixture
def _rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """One lap's header and rows as the text file would hold them, whatever shape the drive is in.

    Rig check 2026-12-05 §10: this opened `laps/lap_001.csv` with `csv`, and the rig's converted
    14:37 and 19:01 drives keep `lap_001.colz` instead — the two windows this file's fixture is
    built from. `laps.columns` answers the same values for either shape, and `core.csvio.format_value`
    is the function the recorder writes the text with, so the rows handed back here are the strings
    the lap file held before the conversion.
    """
    names, rows = lap_rows_for(lap_file_of(path))
    return names, [{name: format_value(name, row.get(name)) for name in names} for row in rows]


def _write(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in fields})


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _rig_pair(base: Path) -> tuple[Path, Path]:
    """The rig's 14:37 SimHub window and the 14:38 native one, from the rig's own rows and numbers.

    The 14:38 folder is not in the repository, so it is **built out of 14:37's own rows** and the two
    numbers the rig states for it: native lap 1 is the last **1.970 s** of 14:37's 79.402 s pit-box
    standstill (that window started inside the lap, so that is all of it it recorded), and native
    lap 2 is the same flying lap the SimHub window recorded, its clock starting 3 s later — the
    moment the native window did not see. Everything the classifier then says about those two laps
    is computed by the classifier, not written here: lap 1 reads `invalid – restart` and lap 2
    `invalid – warm-up / out-lap`, while the recording's own claims stay `out, valid true` and
    `timed, valid false` — the exact shape of K4 and K3.
    """
    source = Path(NURB_1437)
    sessions_dir = base / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)

    copy = sessions_dir / source.name
    copy.mkdir()
    for name in ("channels.json", "raw.csv.gz"):
        # the stream is copied when the drive still has it: a converted drive (rig 2026-12-05 §10)
        # keeps its laps as records and no stream, and this window's laps are what the fixture asks
        # about — the stream would be a second copy of laps that are already here
        if (source / name).is_file():
            shutil.copy2(source / name, copy / name)
    (copy / "laps").mkdir()
    meta = json.loads((source / "session.json").read_text(encoding="utf-8"))
    start = datetime(2026, 11, 29, 14, 37, 12, tzinfo=timezone.utc)
    elapsed = 0.0
    ends: dict[int, datetime] = {}
    for entry in meta["laps"]:
        elapsed += float(entry["time_s"])
        ends[entry["number"]] = start + timedelta(seconds=elapsed)
        entry["ended_utc"] = _stamp(ends[entry["number"]])
        number = int(entry["number"])
        # the lap as the app reads it: `lap_00N.csv` here, `lap_00N.colz` on a converted drive
        lap_path = lap_file_of(source / "laps" / f"lap_{number:03d}.csv")
        shutil.copy2(lap_path, copy / "laps" / lap_path.name)
    (copy / "session.json").write_text(json.dumps(meta), encoding="utf-8")

    native = sessions_dir / source.name.replace("1437_automobi", "1438_ams2")
    native.mkdir()
    (native / "laps").mkdir()
    shutil.copy2(source / "channels.json", native / "channels.json")
    fields1, rows1 = _rows(source / "laps" / "lap_001.csv")
    fields2, rows2 = _rows(source / "laps" / "lap_002.csv")
    tail = [dict(row) for row in rows1 if float(row["t_s"]) >= float(rows1[-1]["t_s"]) - 1.970]
    first_t = float(tail[0]["t_s"])
    for row in tail:
        row["t_s"] = f"{float(row['t_s']) - first_t:.6f}"
        row["lap_valid"] = "1"
    _write(native / "laps" / "lap_001.csv", fields1, tail)
    start_at = next(index for index, row in enumerate(rows2) if float(row["lap_dist_m"]) > 60.0)
    live = [dict(row) for row in rows2[start_at:]]
    stretch = 460.182 / float(live[-1]["t_s"])            # the rig's native lap 2 time
    for row in live:
        row["t_s"] = f"{float(row['t_s']) * stretch + 5.0:.6f}"
        row["lap_valid"] = "0"
    hold = dict(live[0])                                  # the window's first frame: still in the box
    hold.update({"t_s": "5.000000", "speed_kmh": "0.030000", "lap_dist_m": "60.000000"})
    live.insert(0, hold)
    _write(native / "laps" / "lap_002.csv", fields2, live)
    stream_fields = [name for name in fields2 if name != "lap"] + ["lap"]
    with gzip.open(native / "raw.csv.gz", "wt", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=stream_fields)
        writer.writeheader()
        for row in [dict(item, lap="1") for item in tail] + [dict(item, lap="2") for item in live]:
            writer.writerow({name: row.get(name, "") for name in stream_fields})
    native_meta = json.loads((source / "session.json").read_text(encoding="utf-8"))
    native_meta["source"] = "native_ams2"
    native_meta["date_utc"] = "2026-11-29T14:38:00Z"
    native_meta["laps"] = [
        {"number": 1, "time_s": 1.970, "type": "out", "valid": True, "reason": None,
         "conditions": {}, "ended_utc": _stamp(ends[1])},
        {"number": 2, "time_s": 460.182, "type": "timed", "valid": False, "reason": None,
         "conditions": {}, "ended_utc": _stamp(ends[1] + timedelta(seconds=460.182))},
    ]
    (native / "session.json").write_text(json.dumps(native_meta), encoding="utf-8")
    return copy, native


@pytest.fixture()
def pair(tmp_path) -> dict[str, Path]:
    if not (Path(NURB_1437) / "session.json").is_file():
        pytest.skip(reason_missing)
    copy, native = _rig_pair(tmp_path)
    folders = sessions.list_session_folders(copy.parent)
    return {"copy": copy, "native": native, "folders": folders}


def _detail(folder: Path) -> dict[int, dict]:
    return {int(row["number"]): row for row in sessions.summary(folder)["lap_details"]}


def _drive_record(folder: Path) -> dict:
    """The drive's page record as the store holds it (v0.3.35): its twin, its key, and the answer.

    `laps.facts.drive_path` is the store's own name for it — `<cache>/facts/<drive>-<hash>/_drive.json`
    — and `drive_twins` is the pool count that is part of the key: the native windows of this
    car/track/layout in the folder's sessions directory, which `laps.pb` itself pairs by.
    """
    from laps import facts

    path = facts.drive_path(folder)
    assert path.is_file(), f"the page wrote no drive record for {folder.name}"
    return json.loads(path.read_text(encoding="utf-8"))


def _alone(base: Path, source: Path) -> Path:
    """`source` laid out **alone** in a sessions folder of its own (G45, rig 2026-12-03).

    Two tests below ask what a copy says when its drive has no native recording on disk. On the rig
    `real_drives.drive()` answers with the driver's own `sessions\\…_1437_…`, whose native twin
    (`…_1438_…`) sits in the same folder — so `Path(NURB_1437)` was not "alone" there at all, and
    the rig read the tied answer (lap 2 `invalid – the game invalidated this lap`) and reported a
    defect in the app. Laid out alone for real, both machines answer the same thing.
    """
    target = base / "alone" / "sessions" / source.name
    if not target.is_dir():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target)
    return target


# ---------------------------------------------------------------------------------------------- K4
def test_a_verdict_about_the_records_rows_does_not_reach_a_copy_that_recorded_the_lap(pair) -> None:
    """K4: native 14:38 lap 1 is 1.970 s of a lap, and the copy's 14:37 lap 1 is the whole out-lap.

    The native reader can only say what its own rows show — `invalid – restart`, because its window
    started inside the lap — while the recording's own claim for that lap is `out, valid true`. The
    copy recorded the whole 79.402 s from the pit exit, the game accepted it, and the pairing shows
    the two are one lap (both end on one clock). So the copy says `out`, **valid**, and its own pit
    reason. Before this release it printed the record's `invalid – restart`.
    """
    copy, native, folders = pair["copy"], pair["native"], pair["folders"]
    record = pb.record_laps(copy, folders=folders)
    assert record is not None and record[0] == native, record
    assert record[1].get(1) == 1, "the fixture does not tie lap 1 — the clock, not the number, ties it"
    native_row = _detail(native)[1]
    assert (native_row["type"], native_row["valid"], native_row["reason"]) == ("out", False, "restart"), \
        ("the fixture is not the rig's shape: the native reader must reject its own fragment", native_row)
    claim = json.loads((native / "session.json").read_text(encoding="utf-8"))["laps"][0]
    assert (claim["type"], claim["valid"]) == ("out", True), claim
    lap = _detail(copy)[1]
    assert (lap["type"], lap["valid"], lap["reason"]) == ("out", True, "pit_exit"), lap
    assert lap["validity_text"] == "valid", lap
    assert lap["record_lap"] == 1 and lap["record_session_id"] == native.name, lap


def test_the_copy_states_the_game_flag_not_the_readers_inference(pair) -> None:
    """The rule itself, without a drive: only a verdict about the recording gives way to the claim."""
    from laps.classify import RECORDING_REASONS as about_the_recording

    assert set(about_the_recording) == {"restart", "crashed_restart", "warm_up", "paused"}
    # a reason about the **lap** is not in the set: it travels to the copy unchanged
    for reason in ("crashed", "track_limits", "pit_entry", "pit_exit", "game_invalid"):
        assert reason not in about_the_recording, reason


# ---------------------------------------------------------------------------------------------- K3
def test_one_row_says_one_thing_the_record_reason_belongs_to_its_own_window(pair) -> None:
    """K3: 14:37 lap 2 is `timed` by its own rows; the game's flag is invalid; the *reason* is not.

    The pairing ties it to native 14:38 lap 2, whose *reader* types it `out, warm_up` — from the
    restart the native window saw at the start of its drive. Neither the type nor that reason is true
    of the lap the SimHub window recorded, so the copy keeps its own type and prints the one thing the
    two recordings share: the game's flag. `warm-up / out-lap` on a lap typed `timed` was one row
    saying two things.
    """
    copy, native, folders = pair["copy"], pair["native"], pair["folders"]
    native_row = _detail(native)[2]
    assert (native_row["type"], native_row["valid"], native_row["reason"]) == ("out", False, "warm_up"), \
        ("the fixture is not the rig's shape", native_row)
    lap = _detail(copy)[2]
    assert lap["type"] == "timed" and lap["valid"] is False, lap
    assert lap["reason"] == "game_invalid", lap
    assert lap["validity_text"] == "invalid – the game invalidated this lap", lap
    assert "warm-up" not in lap["validity_text"] and "out-lap" not in lap["validity_text"], lap
    assert lap["record_lap"] == 2


def test_a_reason_about_the_lap_itself_does_travel(pair) -> None:
    """The other half of K3: `track_limits`, `crashed`, `pit_entry` are measurements of the lap."""
    from laps.classify import RECORDING_REASONS as about_the_recording

    for reason in ("track_limits", "crashed", "pit_entry", "pit_exit"):
        assert reason not in about_the_recording, reason
    # the Imola SimHub copy reads the native recording's crash on a lap **both** windows rejected:
    # that sentence is its own, measured by its own rows, and it is not touched by this rule
    if (Path(IMOLA_SIMHUB) / "session.json").is_file():
        folders = sessions.list_session_folders(IMOLA_SIMHUB.parent)
        assert pb.record_copy(IMOLA_SIMHUB, folders=folders) is not None
        rows = _detail(IMOLA_SIMHUB)
        crashed = [row for row in rows.values() if str(row.get("validity_text") or "").startswith(
            "invalid – crashed")]
        assert crashed, ("the Imola copy no longer carries its own crash sentence",
                         {number: row.get("validity_text") for number, row in rows.items()})


# ---------------------------------------------------------------------------------------------- K2
@needs(NURB_1603, "the native 16:03 Nordschleife folder")
@needs(NURB_1604, "the 16:04 SimHub Nordschleife folder")
def test_a_lap_whose_number_shifted_by_a_fragment_still_ties() -> None:
    """K2 on the rig's bytes: 16:04 lap 12 is native lap 11, and it gets the record's weather.

    16:04 lap 11 is a two-row wrap of 0.022 s the native window never wrote, so from there the numbers
    differ by one. Lap 12 is **457.680 s** against native 11's **457.741 s** — 0.061 s apart, the same
    lap — and the rig printed it `timed … valid (conditions unknown)`. It now reads the native
    recording's weather, and the 0.022 s wrap is still nobody's lap.
    """
    folders = sessions.list_session_folders(Path(NURB_1603).parent) + \
        sessions.list_session_folders(Path(NURB_1604).parent)
    found = pb.record_laps(NURB_1604, folders=folders)
    assert found is not None and found[0] == Path(NURB_1603), found
    mapping = found[1]
    assert mapping.get(12) == 11, mapping
    assert 11 not in mapping, f"the 0.022 s wrap was given a partner: {mapping}"
    assert mapping.get(10) == 10 and mapping.get(9) == 9, mapping
    before = json.loads((Path(NURB_1604) / "session.json").read_text(encoding="utf-8"))["laps"]
    native = json.loads((Path(NURB_1603) / "session.json").read_text(encoding="utf-8"))["laps"]
    here = next(lap for lap in before if int(lap["number"]) == 12)
    there = next(lap for lap in native if int(lap["number"]) == 11)
    assert abs(float(here["time_s"]) - float(there["time_s"])) < pb.LAP_AGREE_S, (here, there)
    # ...and the lap now takes the record's weather. `pb.forget()` first: the fold is cached on the
    # **folder's** identity (a page asks with the folder's own `sessions/`), and this test asks over a
    # corpus of two directories — the rig has both folders in one.
    pb.forget()
    rows = pb.record_answers(NURB_1604, folders=folders)
    assert rows and rows[12]["record_lap"] == 11, rows.get(12)
    assert (rows[12]["conditions"] or {}).get("label") == "dry", rows[12]["conditions"]
    assert rows[12]["conditions"] != (json.loads((Path(NURB_1604) / "session.json")
                                               .read_text(encoding="utf-8"))["laps"][11]["conditions"]), \
        "the copy already stated the weather — the test proves nothing"


def test_a_drive_with_no_best_shows_a_dash_not_a_zero(pair) -> None:
    """G45, rig 2026-12-03 (the small item): 14:37 lap 2 read `+0.000` in "vs best" with no best.

    The drive's three laps are an out-lap, one the game invalidated (the flag comes from the native
    14:38 window, K3/K4) and an in-lap, so `best_lap_number` — the ★ rule — names no lap at all. The
    Report still has to *draw* against something and `timeloss.best_lap` falls back to the fastest
    complete lap, which is lap 2; the column then read `+0.000` for that lap, as if the drive had a
    best and it were the one. A reference that is not a **valid timed** lap is not a best: every row
    of the column says "—" (`delta_s is None`) until one exists, exactly as the ★ stays empty.
    """
    from core import serve, serve_tabs
    from analysis.report import best_lap_number, build_report

    copy = pair["copy"]
    report = build_report(copy)
    assert best_lap_number(report) is None, "the fixture has a best lap; it is not the rig's shape"
    assert any(lap["type"] == "timed" for lap in report["laps"]), report["laps"]
    assert all(lap["delta_s"] is None for lap in report["laps"]), (
        {lap["number"]: lap["delta_s"] for lap in report["laps"]})
    body = serve_tabs.session_body(report, str(copy), [])
    # the tab's own lap table: `lap | type | time | vs best | validity | why`
    table = body.split("<h3>Laps</h3>", 1)[1].split("</table>", 1)[0]
    assert "+0.000" not in table, ("a lap is its own gap to a best the drive does not have", table)
    assert table.count("<td>—</td>") >= sum(1 for lap in report["laps"] if lap["type"] == "timed"), table


# ------------------------------------------------------------------- K6: the rig's 17-lap evening
#: The four laps the rig's 16:03-2 folder holds after the thirteen the repository's copy ends at, at
#: the times the rig states for them (`FIX-LIST` K6, and the 17-lap folder's own `session.json`).
RIG_LAPS_AFTER_13 = (("14", 940.568324, "timed", False, "pit_exit"),
                     ("15", 460.547823, "timed", True, None),
                     ("16", 462.666590, "timed", True, None),
                     ("17", 27.983976, "timed", True, "pit_exit"))


def _rig_evening(base: Path) -> tuple[Path, Path, Path]:
    """The rig's evening in the repository's bytes: a **17-lap** native window and its two copies.

    G45 K6, rig 2026-12-03: the rig's `…_1603_…-2` holds **17 laps**, the repository's copy of it 13,
    and that difference hid the defect — a native lap 15 exists there and not here. So the folder is
    built here: its own `session.json`, with the four laps the rig recorded after this copy ends, at
    the rig's times (lap 14 is the 940.568 s lap with the standstill in it, lap 15 is the 460.548 s
    lap the 19:01 window also holds, and lap 17 is the 27.98 s in-lap).

    Everything else is the real evening as the repository has it: the native folder, the 16:04 SimHub
    window that opened two seconds after it (`laps/` 1–14, its lap 11 a 0.022 s wrap) and the 19:01
    window that restarted and recorded laps 12–17 of the drive as its own 2–7. One real lap file is
    copied (native lap 11, 457.741 s) so that the record still holds a lap that may be a best: a
    record that holds none answers by number alone, which is another rule (`_record_mapping`'s own
    boundary) and not the one under test.
    """
    native_source = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
    copy_source = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")
    restarted_source = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")
    sessions_dir = base / "evening" / "sessions"
    sessions_dir.mkdir(parents=True)
    for source in (native_source, copy_source, restarted_source):
        target = sessions_dir / Path(source).name
        (target / "laps").mkdir(parents=True)
        payload = json.loads((Path(source) / "session.json").read_text(encoding="utf-8"))
        (target / "session.json").write_text(json.dumps(payload), encoding="utf-8")
        shutil.copy2(Path(source) / "channels.json", target / "channels.json")
        with gzip.open(target / "raw.csv.gz", "wt", encoding="utf-8") as handle:
            handle.write("t_s,lap_dist_m,speed_kmh\n")
    native = sessions_dir / Path(native_source).name
    payload = json.loads((native / "session.json").read_text(encoding="utf-8"))
    known = {int(entry["number"]) for entry in payload["laps"]}
    template = next(entry for entry in payload["laps"] if int(entry["number"]) == 11)
    for number, time_s, lap_type, valid, reason in RIG_LAPS_AFTER_13:
        if int(number) in known:
            continue
        entry = dict(template, number=int(number), time_s=time_s, type=lap_type, valid=valid,
                     reason=reason)
        payload["laps"].append(entry)
    payload["laps"].sort(key=lambda entry: int(entry["number"]))
    (native / "session.json").write_text(json.dumps(payload), encoding="utf-8")
    lap_file = lap_file_of(Path(native_source) / "laps" / "lap_011.csv")
    if lap_file.is_file():
        shutil.copy2(lap_file, native / "laps" / lap_file.name)
    return native, sessions_dir / Path(copy_source).name, sessions_dir / Path(restarted_source).name


def test_the_same_lap_tolerance_rejects_the_rigs_two_laps_and_keeps_a_lost_moment() -> None:
    """K6's two numbers: 2.868 s apart on a 460 s lap is **two laps**; 1.681 s on 940 s is one.

    The defect's arithmetic, without a drive. `LAP_SAME_SHARE` (1 % of the lap) is what a recording
    that lost a moment needs — 1.681 s on the rig's 940.568 s lap 14/4 — but on a 460 s lap it
    accepts 4.6 s, and that is how native lap 15 (460.548 s) came to be a candidate for the 16:04
    window's lap 12 (457.680 s, 2.868 s away) when native lap 11 (457.741 s) is 0.061 s away.
    `LAP_SAME_MAX_S` is the ceiling between the two measured numbers.
    """
    assert pb._same_lap((457.680, None), (460.548, None)) is False, "the rig's two laps were one"
    assert pb._same_lap((942.249, None), (940.568, None)) is True, "a lost moment is not a lap"
    assert pb._same_lap((457.680, None), (457.741, None)) is True
    assert pb._same_lap((0.022, None), (457.741, None)) is False
    # ...and an **equal number** from two windows that started together is evidence of its own: the
    # 16:04 window times its lap 2 3.165 s longer than the native window times the same lap
    assert pb._same_lap((471.297, None), (468.133, None)) is False
    assert pb._same_numbered_lap((471.297, None), (468.133, None)) is True
    # ...while two ends on one clock decide without looking at the times at all
    end = datetime(2026, 11, 29, 19, 38, tzinfo=timezone.utc)
    assert pb._same_lap((457.680, end), (822.692, end + timedelta(seconds=2))) is True


@needs(NURB_1603, "the native 16:03 Nordschleife folder")
@needs(NURB_1604, "the 16:04 SimHub Nordschleife folder")
@needs(NURB_1901, "the 19:01 SimHub Nordschleife folder")
def test_the_rigs_seventeen_lap_evening_ties_lap_twelve_to_lap_eleven(tmp_path) -> None:
    """K6 on the rig's shape: 16:04 lap 12 is native lap **11**, and native 15 is the 19:01 window's.

    The rig read "laps 1–10, **12** here are laps 1–10, **15** there", and native lap 15 was also
    19:01 lap 5: one native lap tied to two copies, and the 16:04 lap answered with the other lap's
    verdict and weather. Lap 12 is 457.680 s, native lap 11 is 457.741 s (0.061 s apart) and native
    lap 15 is 460.548 s (2.868 s apart): the closest lap is the answer.
    """
    native, copy, restarted = _rig_evening(tmp_path)
    folders = sessions.list_session_folders(copy.parent)
    found = pb.record_laps(copy, folders=folders)
    assert found is not None and found[0] == native, found
    mapping = found[1]
    assert mapping.get(12) == 11, mapping
    assert 11 not in mapping, f"the 0.022 s wrap was given a partner: {mapping}"
    assert mapping.get(9) == 9 and mapping.get(10) == 10, mapping
    assert 15 not in mapping.values(), f"native lap 15 is {restarted.name}'s — {mapping}"
    # ...and the lap takes the record's weather and flag, as `record_answers` merges them
    pb.forget()
    rows = pb.record_answers(copy, folders=folders)
    assert rows and rows[12]["record_lap"] == 11, rows.get(12)
    assert (rows[12]["conditions"] or {}).get("label") == "dry", rows[12]["conditions"]
    assert rows[12]["valid"] is True, rows[12]
    # the offset `record_copy` states is where the numbering starts, not "no record": the rig's
    # `pb.record_copy(16:04)` answered None while the PB taken from the folder carried the native
    # window's `dry/cold` (`test_g33_pbcompare.py:548`)
    assert pb.record_copy(copy, folders=folders) == (native, 0), pb.record_copy(copy, folders=folders)
    # ...and the banner the rig printed — "laps 1–10, 12 here are laps 1–10, **15** there" — says 11
    from analysis.report import build_report

    pb.forget()
    notes = " ".join(build_report(copy).get("notes") or [])
    assert "12 here are laps 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11 there" in notes, notes
    assert ", 15 there" not in notes, notes


@needs(NURB_1603, "the native 16:03 Nordschleife folder")
@needs(NURB_1604, "the 16:04 SimHub Nordschleife folder")
@needs(NURB_1901, "the 19:01 SimHub Nordschleife folder")
def test_one_native_lap_is_never_tied_to_two_copies(tmp_path) -> None:
    """The driver's rule (2026-12-03): a native lap answers **one** lap, on every copy of a drive.

    Two windows of one drive hold the same physical lap, and both may say so — 19:01 lap 6 and 16:04
    lap 13 are not the same lap, but the rule is about the *record's* lap: each of its laps may be
    claimed once, and a copy whose lap the record cannot tell apart from another copy's keeps its
    own answer. The rig's defect was 16:04 lap 12 and 19:01 lap 5 both answering as native lap 15.
    """
    native, copy, restarted = _rig_evening(tmp_path)
    folders = sessions.list_session_folders(copy.parent)
    claims: dict[int, list[int]] = {}
    for folder in (copy, restarted):
        found = pb.record_laps(folder, folders=folders)
        assert found is not None and found[0] == native, found
        for number, record_lap in found[1].items():
            claims.setdefault(record_lap, []).append(number)
    twice = {record_lap: laps for record_lap, laps in claims.items() if len(laps) > 1}
    assert not twice, f"a native lap is tied twice: {twice}"
    assert claims.get(15) == [5], claims.get(15)          # 19:01 lap 5, and nothing else
    assert claims.get(11) == [12], claims.get(11)         # 16:04 lap 12, not lap 15


def test_a_record_lap_claimed_twice_is_kept_by_the_stronger_evidence() -> None:
    """`_resolve_claims`: the clock first, then the closest time, then the folder's name.

    No drive: three claims of one record lap, which is the shape K6 found — the 16:04 window's lap
    12 offered native lap 15 by a 2.868 s time match, and the 19:01 window's lap 5 holding it on the
    clock. The clock keeps it; the other copy's lap is then matched to lap 11, which is the lap it is.
    """
    first, second = Path("/sessions/…_1604_…"), Path("/sessions/…_1901_…")
    claims = [pb._Claim(first, 12, 15, 457.680, False, 2.868),     # the rig's wrong pair
              pb._Claim(second, 5, 15, 460.563, True, 0.014),      # the clock says this is lap 15
              pb._Claim(first, 12, 11, 457.680, False, 0.061)]     # and this is lap 11
    kept = pb._resolve_claims(claims)
    assert kept[first] == {12: 11}, kept
    assert kept[second] == {5: 15}, kept
    # two windows recording **one physical lap** both keep it: that is one lap recorded twice
    both = [pb._Claim(first, 12, 11, 457.680, False, 0.061),
            pb._Claim(second, 4, 11, 457.683, False, 0.058)]
    assert pb._resolve_claims(both) == {first: {12: 11}, second: {4: 11}}
    # ...and a tie is settled by the folder's name, not by the order the claims arrive in
    tie = [pb._Claim(second, 6, 16, 500.000, False, 0.050),
           pb._Claim(first, 13, 16, 462.660, False, 0.050)]
    assert pb._resolve_claims(tie) == {first: {13: 16}}
    assert pb._resolve_claims(list(reversed(tie))) == {first: {13: 16}}


# ----------------------------------------------------------------------------- "not known" validity
def test_a_simhub_window_cannot_grant_a_lap_its_validity() -> None:
    """The rule: only a native recording (or the record of the drive) states the game's verdict."""
    assert validity_stated("native_ams2") is True
    assert validity_stated("native") is True
    assert validity_stated("synthetic") is True        # nothing better exists; its claim is the claim
    assert validity_stated("replay") is True
    assert validity_stated("simhub") is False
    assert validity_stated("SimHub") is False
    assert validity_stated(None) is True


@needs(NURB_1437, "the 14:37 SimHub Nordschleife folder")
def test_an_untied_simhub_lap_says_validity_not_known_and_a_tied_one_does_not(pair, tmp_path) -> None:
    """The driver's sentence, on the drive it was asked about.

    Laid out **alone** — copied into a sessions folder of its own, which is what the repository has
    and what the rig's 14:37 folder is *not* (its native twin sits beside it there) — every lap of
    the drive is a SimHub lap nothing answers: all three say `validity not known`, and none says
    `valid`. Beside its native record, the two laps the pairing ties are answered by the game's flag
    again — lap 1 `valid`, lap 2 invalid — and only lap 3, which the native recording of that
    fragment does not hold, keeps `validity not known`.
    """
    alone = _alone(tmp_path, Path(NURB_1437))
    rows = _detail(alone)
    assert rows, "the 14:37 drive did not read"
    assert all(row["validity_text"] == VALIDITY_NOT_KNOWN for row in rows.values()
               if row["valid"]), {n: r["validity_text"] for n, r in rows.items()}
    assert all(row["validity_known"] is False for row in rows.values()), rows
    # `valid` itself does not move: the drive still has a best lap and an ideal lap of its own
    assert sessions.summary(alone)["best_lap_s"] == pytest.approx(461.708, abs=1e-3)

    copy, native, folders = pair["copy"], pair["native"], pair["folders"]
    tied = _detail(copy)
    assert tied[1]["validity_text"] == "valid" and tied[1]["validity_known"] is True, tied[1]
    assert tied[2]["valid"] is False and tied[2]["validity_known"] is True, tied[2]
    untied = [number for number in tied
              if number not in (pb.record_laps(copy, folders=folders) or (None, {}))[1]]
    assert untied, "the fixture has no untied lap"
    for number in untied:
        assert tied[number]["validity_text"] in (VALIDITY_NOT_KNOWN, "invalid – the game invalidated this lap"), \
            (number, tied[number])


@needs(NURB_1437, "the 14:37 SimHub Nordschleife folder")
def test_history_the_report_and_the_session_tab_print_the_same_not_known_sentence(monkeypatch,
                                                                                tmp_path) -> None:
    """One answer per lap, on every page that prints validity (G16a), for the new third state.

    The folder is laid out alone for real (`_alone`): on the rig it sits beside its native twin, and
    the page then rightly says the game's flag — which is not the state this test is about.
    """
    from fastapi.testclient import TestClient

    from analysis.report import build_report
    from core import serve

    folder = _alone(tmp_path, Path(NURB_1437))
    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    client = TestClient(serve.app)
    history = {int(row["number"]): row for row in sessions.summary(folder)["lap_details"]}
    report = build_report(folder)
    shown = {int(lap["number"]): lap for lap in report["laps"]}
    page = client.get(f"/session/{folder.name}?tab=session").text
    assert page.count(VALIDITY_NOT_KNOWN) >= len(history), \
        "the Session tab does not print the sentence on every lap that has it"
    for number, row in history.items():
        assert row["validity_text"] == shown[number]["validity_text"], number
        if row["valid"]:
            assert row["validity_text"] == VALIDITY_NOT_KNOWN, (number, row["validity_text"])
    # ...and the sentence beside the lap number carries it too, so a page cannot be silent about it
    assert f"out-lap (pit exit)" in page and VALIDITY_NOT_KNOWN in page


@needs(NURB_1437, "the 14:37 SimHub Nordschleife folder")
def test_a_copy_of_a_drive_is_answered_about_itself_not_about_its_name(pair, tmp_path) -> None:
    """Two folders of one **name** are two folders: the Report cache is keyed on the folder, not it.

    G45, rig 2026-12-03 — the small store keyed by a folder's *name*: `core.serve._REPORT_CACHE` kept
    a Report under `(folder.name, session.json mtime)`. A copy of a drive laid out in another
    sessions folder under the same name — the same bytes and the same mtime, which is what a copy or
    an import writes — was answered with the report of the folder `sessions\\` holds, native twin
    and all, so a drive with nothing beside it printed another folder's verdict. Here the tied copy
    is rendered first (that is what fills the cache), then the same folder laid out alone: the second
    page must be about the second folder.
    """
    from core import serve

    beside = pair["copy"]                 # 14:37 beside its native 14:38
    alone = _alone(tmp_path, beside)      # the same bytes and mtimes, nothing beside it
    assert alone.name == beside.name
    assert alone != beside
    assert ((alone / "session.json").stat().st_mtime_ns
            == (beside / "session.json").stat().st_mtime_ns), "the fixture does not collide"

    def page(folder: Path) -> str:
        previous = serve.SESSIONS_DIR
        serve.SESSIONS_DIR = folder.parent
        try:
            return serve.session_page(folder.name, tab="session")
        finally:
            serve.SESSIONS_DIR = previous

    tied = page(beside)                   # fills the cache
    beside_record = _drive_record(beside)  # ...and the store, beside its native twin
    lonely = page(alone)                  # ...and may not be answered from it
    assert lonely.count(VALIDITY_NOT_KNOWN) >= 3, lonely.count(VALIDITY_NOT_KNOWN)
    assert lonely.count(VALIDITY_NOT_KNOWN) > tied.count(VALIDITY_NOT_KNOWN), (
        "the copy laid out alone was answered from the folder beside its native twin")
    # v0.3.35, the person's ruling: **the record names the twin it used**, and the same drive laid out
    # alone is not the record built beside its twin — the key carries the number of native windows of
    # the drive's car/track/layout in the pool (`laps.facts.drive_twins`, `laps.pb.native_windows`), so
    # one layout's answer cannot be served to the other. The two records are one file (the store is
    # named by the drive's identity), so the beside one is read before the alone page overwrites it.
    alone_record = _drive_record(alone)
    assert pair["native"].name == beside_record["twin"], beside_record["twin"]
    # LOCAL FIX L26 (rig 2026-12-10): no twin count in the key; a record with no twin keeps `natives`
    assert "twins" not in beside_record["key"], beside_record["key"]
    assert alone_record["twin"] is None, alone_record["twin"]
    assert alone_record["natives"] == 0, alone_record.get("natives")
    # ...and coming back to the tied layout names the twin again: nothing stale survives either way
    assert page(beside).count(VALIDITY_NOT_KNOWN) == tied.count(VALIDITY_NOT_KNOWN)
    assert _drive_record(beside)["twin"] == pair["native"].name


def test_the_safeguards_a_simhub_only_drive_still_gets_a_best_lap_and_an_ideal_lap(tmp_path) -> None:
    """**The condition the driver set**: "not known" may not cost a SimHub-only drive its answers.

    A drive recorded only through SimHub is built here (source `simhub`, no native twin anywhere on
    the machine). `laps.pb.qualifying` keeps its laps, `personal_best` names the quickest of them,
    `one_copy` keeps the drive (there is no copy to fold it into), and `analysis.theory` adds its
    sectors into an ideal lap — all exactly as before this release — while every one of the drive's laps
    prints `validity not known`, because nothing on file states whether the game accepted them.
    """
    folder = write_session(tmp_path, RING, laps=4, hz=20.0)
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    meta["source"] = "simhub"
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    channels = json.loads((folder / "channels.json").read_text(encoding="utf-8"))
    channels["source"] = "simhub"
    channels.pop("lap_validity", None)                  # the R5 default, as the 14:37 drive has it
    (folder / "channels.json").write_text(json.dumps(channels), encoding="utf-8")
    pb.forget()
    theory.forget()
    from laps.read import clear_cache

    clear_cache()

    folders = [folder]
    answer = sessions.summary(folder)
    rows = {int(row["number"]): row for row in answer["lap_details"]}
    assert rows, "the synthetic drive did not read"
    assert all(row["validity_known"] is False for row in rows.values()), rows
    assert all(row["validity_text"] == VALIDITY_NOT_KNOWN for row in rows.values() if row["valid"]), rows
    # 1. the laps still compete for a best lap
    qualified = pb.qualifying(answer)
    assert qualified, "a SimHub-only drive lost its qualifying laps"
    # 2. the drive still has a personal best
    best = pb.personal_best(folder, folders=folders)
    assert best is not None and best.time_s == min(float(row["time_s"]) for row in qualified), best
    # 3. the drive is still one drive (nothing folds it away)
    assert [item[0] for item in pb.one_copy([(f, sessions.summary(f)) for f in folders])] == folders
    # 4. the ideal lap still adds up
    ideal = theory.theoretical_best(folder, folders=folders)
    assert ideal is not None and ideal.time_s is not None and ideal.time_s > 0, ideal
    assert ideal.time_s <= best.time_s + 1e-6, (ideal.time_s, best.time_s)


# ---------------------------------------------------------- what SimHub can say about lap validity
def test_what_simhub_can_say_about_lap_validity() -> None:
    """**The research the driver asked for**, and this app's own evidence for it.

    What was found (2026-12-03, sources named below):

    * SimHub's `GameReaderCommon.StatusDataBase` **does** carry `IsLapValid`, and this project's bridge
      already asks for it (`simhub/SimCoachBridge.cs`, `lap_valid` → `IsLapValid`, `LapValid`). A
      plugin guide written against SimHub 9.x states the same property with the caveat "not all games
      provide this" (`data.NewData.IsLapValid, // not all games provide this`, mnapoleon/AffinitySimHub.
    * Whether a given game fills it is decided **per game, inside SimHub's own reader**
      (`GD_IsLapValid`), and SimHub's base class answers `true` for a game that does not: "each game's
      `GD_IsLapValid` is in its reader … and the base `GameManagerBase` returns true" (xorob0/OpenDash
      issue #1025, 2026-10-10, quoting decompiled SimHub 9.12.6). SimHub's own forum answers "I don't
      know if there is a reliable way to detect invalid lap in AC" (`simhubdash.com`, Assetto Corsa
      dash thread). So: **yes for some games, no for others — and the receiver cannot tell which.**
    * The app's own probe confirms exactly that. `ingest/simhub.py` records `lap_validity: game` the
      moment the *property* resolves, which it does on every game (the base class has it). The 14:37
      and 16:04 drives were recorded before the reflection fix and say `lap_validity: unknown`; the
      19:01 drive says `game` — and its flag disagrees with the game's own verdict on three of the
      four laps the rig could pair (SimHub laps 3, 4, 5 invalid where native 13, 14, 15 are valid,
      FIX-LIST-14 G45's own table). **That is why a SimHub flag may take validity away and may not
      grant it**, which is the rule `laps.classify.validity_stated` states and this file tests.

    A future game whose reader is *confirmed* to pass the game's flag through can be added to
    `laps.classify.validity_stated`; nothing else has to change.
    """
    bridge = Path(__file__).resolve().parent.parent / "simhub" / "SimCoachBridge.cs"
    if bridge.is_file():
        text = bridge.read_text(encoding="utf-8")
        assert '"lap_valid"' in text and "IsLapValid" in text, \
            "the bridge no longer asks SimHub for IsLapValid/LapValid"
    assert validity_stated("simhub") is False and validity_stated("native_ams2") is True
    # the app's own recorded evidence, where this machine has the drive
    if (Path(NURB_1901) / "session.json").is_file():
        channels = json.loads((Path(NURB_1901) / "channels.json").read_text(encoding="utf-8"))
        assert channels.get("lap_validity") == "game", channels.get("lap_validity")
        flags = {}
        for path in lap_files(Path(NURB_1901)):
            _fields, rows = _rows(path)
            flags[int(path.stem.split("_")[1])] = sorted({row["lap_valid"] for row in rows})
        assert flags, "the 19:01 drive has no lap files"
        assert any(set(values) == {"0"} for values in flags.values()), \
            f"the 19:01 drive no longer carries a rejection from SimHub: {flags}"
