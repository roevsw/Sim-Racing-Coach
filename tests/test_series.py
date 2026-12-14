"""G2 — the data behind the fifteen comparison graphs, measured on the driver's own rig drives.

`analysis/series.py` is a data layer: every function takes a session folder and returns JSON.
These tests are therefore numeric, and they run on the two real recordings in `.scratch/rig` —
the 11:34 Nordschleife drive (4 laps, clean) and the 16:03 drive (13 laps, crash, restart, pit,
damaged `raw.csv.gz`) — because a series is only worth shipping if the numbers on the driver's own
laps are right.

The two recordings are 42 MB and are not in the release zip, so every test that needs one **skips**
without it, exactly as `tests/test_timeloss.py` does. The last two tests build a small session in a
temporary folder instead, so the missing-channel rule (§13 D1/D2/D4) is tested on a folder that is
always present.
"""

from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

import pytest
from real_drives import drive, needs


def _repo_root() -> Path:
    """The project root, from either place this file lives (the repo, or a working copy's folder)."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "CONTRACT.md").exists():
            return parent
    return Path(__file__).resolve().parents[1]


REPO = _repo_root()
CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
DAMAGED = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
#: The SimHub window of `DAMAGED`'s drive: same track, car and layout, started two seconds later, so
#: the fold makes the two one row. Its lap count is the repository's **14** against the native copy's
#: **13** (`.scratch/old/sessions/`); the test below skips, naming both numbers, if a pool's two
#: copies agree — then the two rules it separates give the same answer.
SIMHUB_1604 = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")

from analysis import series  # noqa: E402  (after REPO, so the import path is the project's)

needs_clean = needs(CLEAN, "the 2026-11-29 11:34 recording")
needs_damaged = needs(DAMAGED, "the 2026-11-29 16:03 recording")

#: The best lap of the 11:34 drive and the lap every default comparison uses (see `Session.pick`).
BEST = 3
SECOND = 2


# ------------------------------------------------------------------------------------------------
# Fixtures: one build per session, shared by the whole module (a build_all of the 13-lap drive is
# ~20 s, and nothing here changes the folder)
# ------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def built() -> list[dict]:
    if not CLEAN.is_dir():
        pytest.skip("the 2026-11-29 11:34 rig recording is not in this checkout")
    return series.build_all(CLEAN)


@pytest.fixture(scope="module")
def graph(built) -> dict:
    return {entry["id"]: entry for entry in built}


@pytest.fixture(scope="module")
def session(built):
    return series.load(CLEAN)


# ------------------------------------------------------------------------------------------------
# The shape of the whole set
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_all_fifteen_graphs_are_present_and_are_json(built):
    """Fifteen series, in the documented order, and every one of them `json.dumps`-able."""
    assert [entry["id"] for entry in built] == list(series.SERIES_IDS)
    assert len(built) == 15
    for entry in built:
        text = json.dumps(entry, allow_nan=False)      # NaN or inf would raise here (§3)
        assert text
        assert entry["available"], f"{entry['id']} is unavailable: {entry['reason']}"
        assert entry["points"] > 0, entry["id"]
        assert entry["title"] and entry["kind"]


@needs_clean
def test_every_series_is_browser_sized(graph):
    """Each series is decimated under `MAX_POINTS` and well under a megabyte of JSON."""
    for series_id, entry in graph.items():
        assert entry["points"] <= series.MAX_POINTS + 2, series_id
        assert len(json.dumps(entry, allow_nan=False)) < 400_000, series_id


@needs_clean
def test_the_decimation_step_is_documented(graph):
    """A distance-indexed series carries its step and the sentence that explains it."""
    for series_id, entry in graph.items():
        meta = entry["meta"]
        if entry["x"] is not None and entry["x"]["unit"] == "m" and "step_m" in meta:
            assert meta["step_m"] >= series.STEP_M, series_id
            assert "m of lap_dist_m" in meta["decimation"], series_id
            assert entry["x"]["values"] == sorted(entry["x"]["values"]), series_id


# ------------------------------------------------------------------------------------------------
# 1 — delta vs distance
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_delta_closes_on_the_recorded_lap_time(graph, session):
    """The delta curve's total is the driven lap-time difference, pause excluded.

    Lap 2 of the 11:34 drive contains a 16.79 s standstill, and `session.json` counts it in the
    511.36 s lap time; the delta curve removes it, so the number to compare with is the *driven*
    time — 494.573 s against the best lap's 482.200 s.
    """
    delta = graph["delta"]
    lap, ref = delta["meta"]["lap"], delta["meta"]["reference"]
    assert (lap, ref) == (SECOND, BEST), "the default comparison is the fastest timed complete lap"
    driven = session.traces[lap].driven_s - session.traces[ref].driven_s
    recorded = session.recorded(lap)["time_s"] - session.recorded(ref)["time_s"]
    assert abs(delta["meta"]["total_delta_s"] - driven) < 0.05
    assert abs(delta["meta"]["total_delta_s"] - recorded) > 15.0      # the pause is not in the curve
    # the curve is a difference of two clocks, so its own end-to-end value is the total
    values = delta["series"][0]["values"]
    assert values[-1] - values[0] == pytest.approx(delta["meta"]["total_delta_s"], abs=1e-3)
    assert abs(values[0]) < 0.1                       # both laps start inside the same metre


@needs_clean
def test_delta_of_the_reference_against_itself_is_zero(session):
    delta = series.delta_series(CLEAN, lap=BEST, reference=BEST)
    assert delta.available
    assert max(abs(value) for value in delta.series[0]["values"]) < 1e-6


# ------------------------------------------------------------------------------------------------
# 2 — speed, all laps
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_speed_series_has_one_line_per_lap_and_ends_where_each_lap_ends(graph, session):
    speed = graph["speed"]
    assert speed["meta"]["laps"] == [1, 2, 3, 4]
    assert len(speed["series"]) == 4
    for entry in speed["series"]:
        present = [value for value in entry["values"] if value is not None]
        assert present and max(present) < 400 and min(present) >= 0
    best = [value for value in speed["series"][2]["values"] if value is not None]
    assert max(best) > 250                                    # the best lap tops 250 km/h
    # lap 4 is 836 m of the lap, logged from 872 m to 1 708 m; nothing is drawn outside those rows
    short = speed["series"][3]["values"]
    drew = [index for index, value in enumerate(short) if value is not None]
    assert drew and short[0] is None and short[-1] is None
    grid = speed["x"]["values"]
    assert grid[drew[-1]] - grid[drew[0]] == pytest.approx(836.1, abs=20.0)
    assert len(drew) < len(short) / 4


# ------------------------------------------------------------------------------------------------
# 3 — pedals with braking points
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_pedal_series_marks_the_measured_braking_points(graph, session):
    pedals = graph["pedals"]
    lap = pedals["meta"]["lap"]
    trace = session.traces[lap]
    measured = series._brake_applications(trace)
    assert len(measured) > 30                        # a Nordschleife lap brakes a lot
    assert pedals["meta"]["brake_points"] == len(pedals["marks"])
    assert [mark["distance_m"] for mark in pedals["marks"]] == measured or \
        len(pedals["marks"]) >= len(measured)
    for mark in pedals["marks"][:25]:
        if mark["lap"] == lap:
            assert trace.at("brake", mark["distance_m"]) >= series.timeloss.BRK_ON
    assert len(pedals["series"]) == 4                 # throttle/brake of the lap and of the reference


# ------------------------------------------------------------------------------------------------
# 4 — gear and rpm
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_gear_rpm_reads_the_rev_ceiling_from_the_file(graph):
    gear_rpm = graph["gear_rpm"]
    gears = gear_rpm["series"][0]["values"]
    assert {int(value) for value in gears if value is not None} <= set(range(0, 8))
    assert all(value == int(value) for value in gears if value is not None)
    assert gear_rpm["meta"]["max_rpm"] == 12600.0
    rpms = [value for value in gear_rpm["series"][1]["values"] if value is not None]
    assert 5_000 < max(rpms) <= 13_500


# ------------------------------------------------------------------------------------------------
# 5 — steering
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_steering_stays_inside_the_contract_range(graph):
    steering = graph["steering"]
    assert -1.0 <= steering["meta"]["min"] <= 0.0 <= steering["meta"]["max"] <= 1.0
    assert any(value not in (None, 0.0) for value in steering["series"][0]["values"])


# ------------------------------------------------------------------------------------------------
# 6 — the line coloured by gain
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_line_gain_carries_positions_and_a_documented_colour_scale(graph):
    line = graph["line_gain"]
    labels = [entry["label"] for entry in line["series"]]
    assert labels[:2] == ["x", "z"]
    assert "gain_s" in labels
    assert len(line["meta"]["quintiles_s"]) == 4
    xs = [value for value in line["series"][0]["values"] if value is not None]
    zs = [value for value in line["series"][1]["values"] if value is not None]
    assert len(xs) == len(zs) > 1000
    gain = [value for value in line["series"][labels.index("gain_s")]["values"]
            if value is not None]
    assert abs(sum(gain)) == pytest.approx(abs(line["series"][labels.index("delta_s")]
                                              ["values"][-1]), abs=0.05)


# ------------------------------------------------------------------------------------------------
# 7 — the waterfall
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_waterfall_starts_at_the_reference_and_ends_at_the_lap_time(graph):
    waterfall = graph["waterfall"]
    bars = waterfall["marks"]
    assert len(bars) > 20
    assert bars[0]["start_s"] == pytest.approx(waterfall["meta"]["reference_time_s"], abs=1e-3)
    assert bars[-1]["end_s"] == pytest.approx(waterfall["meta"]["lap_time_s"], abs=1e-3)
    assert abs(waterfall["meta"]["residual_s"]) <= 0.02
    # the bars are contiguous, so the graph is a waterfall and not a bar chart
    for previous, current in zip(bars, bars[1:]):
        assert current["start_s"] == pytest.approx(previous["end_s"], abs=1e-6)


@needs_clean
def test_waterfall_names_the_corners_it_can(graph):
    """The names come from `analysis.names`; a corner it cannot name stays `T<n>`."""
    named = [bar for bar in graph["waterfall"]["marks"]
             if bar["type"] == "corner" and not bar["label"].startswith("T")]
    assert len(named) >= 15
    assert all(bar["type"] in ("head", "corner", "tail", "unattributed")
               for bar in graph["waterfall"]["marks"])


@needs_clean
def test_the_waterfall_mark_carries_the_place_its_name_stands_for(graph):
    """G2b(6): a bar's label is a track name, so the bar must say where that name is.

    The rig's waterfall read `Kallenhard 1 at 10204 m` — the detector window's *entry* on that lap —
    while the names table (and the crash sentence) put Kallenhard 1's apex at 10,501.9 m.  The mark
    now carries both: `from_m`/`to_m`/`apex_m` are the window that was measured and drawn, and
    `at_m`/`name_apex_m`/`name_from_m`/`name_to_m` are the table's own place for the name.  A page
    prints `at_m` beside the label and zooms with `from_m`/`to_m`.
    """
    marks = [bar for bar in graph["waterfall"]["marks"] if bar["type"] == "corner"]
    assert marks
    named = [bar for bar in marks if bar["name_source"] is not None]
    assert len(named) >= 15
    for bar in named:
        assert bar["at_m"] is not None, bar["label"]
        if bar["name_source"] == "corner":
            assert bar["name_apex_m"] == bar["at_m"]
            assert bar["name_from_m"] < bar["name_apex_m"] < bar["name_to_m"]
            # the two tables come from different lines (analysis/names.py: an apex can move ~10 m),
            # so the name's place is inside the drawn window or a short way outside it
            assert bar["from_m"] - 100.0 <= bar["at_m"] <= bar["to_m"] + 100.0, bar["label"]
        else:
            # a named section has a span but no apex: the driven apex is what the mark reports
            assert bar["name_apex_m"] is None
            assert bar["at_m"] == bar["apex_m"]
    kallenhard = next(bar for bar in marks if bar["label"] == "Kallenhard 1")
    assert kallenhard["at_m"] == pytest.approx(10501.9, abs=0.11)
    assert kallenhard["name_from_m"] == pytest.approx(10439.8, abs=0.11)
    assert kallenhard["name_to_m"] == pytest.approx(10552.9, abs=0.11)
    assert abs(kallenhard["from_m"] - kallenhard["at_m"]) > 100.0     # 10,204 m is not the apex
    # unnamed corners keep T<n> and their own apex (note the table itself has a section named T13,
    # so a `T<n>` label can come from the table and is checked by its name_source, not by its text)
    unnamed = [bar for bar in marks if bar["name_source"] is None]
    assert unnamed and all(bar["label"].startswith("T") for bar in unnamed)
    assert all(bar["at_m"] == bar["apex_m"] and bar["name_apex_m"] is None for bar in unnamed)


# ------------------------------------------------------------------------------------------------
# 8 — one corner across all laps
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_corner_series_puts_a_dot_on_every_lap_that_covers_it(graph):
    corner = graph["corner"]
    laps = corner["x"]["values"]
    assert laps and corner["meta"]["corner"] >= 1
    for entry in corner["series"]:
        assert len(entry["values"]) == len(laps)
    minimums = corner["series"][1]["values"]
    assert all(value is None or 0 < value < 400 for value in minimums)
    assert sum(1 for value in minimums if value is not None) == len(laps)


# ------------------------------------------------------------------------------------------------
# 9 — lap times with reasons
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_lap_times_flags_the_truncated_lap_and_the_out_lap(graph):
    lap_times = graph["lap_times"]
    marks = {mark["lap"]: mark for mark in lap_times["marks"]}
    assert sorted(marks) == [1, 2, 3, 4]
    assert marks[1]["lap_type"] == "out" and not marks[1]["valid"]
    assert marks[BEST]["valid"] and marks[BEST]["time_s"] == pytest.approx(482.1996, abs=1e-3)
    assert lap_times["meta"]["partial"] == [4]
    assert marks[4]["coverage"] < 0.05


@needs_damaged
def test_lap_times_names_every_invalid_lap_on_the_crash_drive() -> None:
    """The 16:03 drive: every lap the game invalidated is flagged, with the reader's own reason.

    v0.4.0 (G19): the invalid laps are the drive's, not this file's — 8 of 13 on the repository's
    copy, 9 of 17 on the rig's (its lap 14, the 940 s stop in the box, is the ninth) — and every lap
    is shown with the time its own `session.json` wrote for it. The reference is the fastest lap the
    game left valid that drove the track: lap 10 at 452.920 s on both copies.
    """
    from core.session import read_json

    recorded = {int(lap["number"]): lap
                for lap in read_json(DAMAGED / "session.json").get("laps") or []}
    built = {entry["id"]: entry for entry in series.build_all(DAMAGED)}
    lap_times = built["lap_times"]
    marks = {mark["lap"]: mark for mark in lap_times["marks"]}

    assert sorted(marks) == sorted(recorded), "one mark per recorded lap"
    invalid = {number for number, mark in marks.items() if not mark["valid"]}
    assert invalid == {number for number, lap in recorded.items() if not lap.get("valid")}
    assert invalid, "this is the crash drive: it has invalid laps"
    assert all(marks[number]["reason"] for number in invalid)
    assert all(marks[number]["text"] for number in invalid)
    assert {"crashed_restart", "game_invalid"} <= {marks[number]["reason"] for number in invalid}
    for number, mark in marks.items():
        assert mark["time_s"] == pytest.approx(float(recorded[number]["time_s"]), abs=0.002), number

    reference = lap_times["meta"]["reference"]
    covered = {number: float(recorded[number]["time_s"]) for number, mark in marks.items()
               if mark["valid"] and (mark["coverage"] or 0.0) >= 0.9}
    assert covered, "no valid lap covered the track"
    assert reference == min(covered, key=covered.get), (reference, covered)
    assert marks[reference]["valid"] and covered[reference] == pytest.approx(452.9204, abs=1e-3)
    assert lap_times["meta"]["laps"] == len(recorded)
    assert lap_times["meta"]["invalid"] == len(invalid)


def _page_best_lap(folder: Path) -> tuple[int, float]:
    """The lap number and time the Progress row for `folder` must show — from the drive itself.

    The page's rule, restated on the drive's own `session.json` so the test needs no number from
    another copy of the drive: a lap shorter than half the longest timed lap is read as a truncated
    one and does not set the drive's best (`analysis.series`, the progress series). It is why the
    16:03 drive's row is **lap 10 at 471.5952 s on the rig's 17-lap copy**: lap 14 is the 940.568 s
    stop in the box, which raises that guard above 470 s and drops the four laps under it, where
    the repository's 13-lap copy has no such lap and reports 452.9204 s. The row is the drive's own
    answer on both, and the test asserts the relation, not the number.
    """
    from core.session import read_json

    laps = read_json(Path(folder) / "session.json").get("laps") or []
    timed = [lap for lap in laps if lap.get("type") == "timed" and lap.get("time_s")]
    assert timed, f"{folder} records no timed lap"
    longest = max(float(lap["time_s"]) for lap in timed)
    kept = [lap for lap in timed
            if lap.get("valid") and float(lap["time_s"]) >= 0.5 * longest]
    assert kept, f"{folder} records no valid timed lap"
    best = min(kept, key=lambda lap: float(lap["time_s"]))
    return int(best["number"]), float(best["time_s"])


@needs_clean
def test_progress_finds_both_rig_sessions_in_date_order(graph) -> None:
    """The 11:34 and 16:03 drives are two rows, oldest first, each with its own best lap.

    Both rows are selected **by name**, not by position: the two drives sat alone in
    `.scratch/rig/` while the repository was the only place they existed, and on the rig they share
    `sessions/` with the driver's other drives of the same track and car — so the number of rows is a
    statement about a folder, and each row's numbers are a statement about its own drive.

    v0.4.0 (G19): the two numbers used to be pinned (482.1996 s and 452.9204 s, measured on the
    repository's copies). The rig's 16:03 copy has four laps more and its row reads 471.5952 s — the
    same drive, a longer one — so each row is now checked against the drive it names: the time is
    the best lap that drive's own recording sets under the page's rule, and the "laps driven" column
    is the number of laps it recorded.
    """
    from core.session import read_json

    progress = graph["progress"]
    sessions = progress["x"]["values"]
    values = dict(zip(sessions, progress["series"][0]["values"]))
    laps_driven = dict(zip(sessions, progress["series"][1]["values"]))
    assert CLEAN.name in values and DAMAGED.name in values, sessions
    for folder in (CLEAN, DAMAGED):
        number, best = _page_best_lap(folder)
        assert number, folder
        assert values[folder.name] == pytest.approx(best, abs=1e-3), (folder.name, number)
        recorded = read_json(Path(folder) / "session.json").get("laps") or []
        assert laps_driven[folder.name] == len(recorded)
    assert sessions.index(CLEAN.name) < sessions.index(DAMAGED.name), "oldest first"
    assert progress["meta"]["sessions"] >= 2


@needs_clean
def test_progress_marks_the_source_of_every_row(graph):
    """G2b(7): each row says which source recorded it, so a native and a SimHub row can be told apart.

    The two Nordschleife drives are read off by name — on the rig the same folder also holds the
    SimHub drives, and their rows must not decide what this test says about these two.
    """
    marks = {mark["session"]: mark for mark in graph["progress"]["marks"]}
    assert [marks[CLEAN.name]["source"], marks[DAMAGED.name]["source"]] == ["native_ams2"] * 2
    assert "native_ams2" in graph["progress"]["meta"]["sources"]
    # a folded row says so **and** names the folder it folded; a row that folded nothing says neither.
    # (On the rig the 16:03 native drive folds with the 1604 SimHub folder one minute later, so this
    # is not "never merged" — that was only true while `.scratch/rig/` held these two drives alone.)
    for name in (CLEAN.name, DAMAGED.name):
        assert marks[name]["merged"] is (len(marks[name]["recordings"]) > 1), marks[name]


@needs_clean
def test_a_native_and_a_simhub_recording_of_one_drive_is_one_row(tmp_path):
    """G2b(7), the rig's case: 14:37 SimHub and 14:38 native of the same drive made two rows.

    The two folders here are synthetic — the driver's own pair is not in the repository — but their
    shape is the driver's: the same track and car, one minute apart, one `source` each.  Neither
    recording may disappear: the folded row names both folders, reports the native best lap (it is
    the source that knows a lap's verdict, rig C3) and keeps the other's best lap in `others`.
    """
    import json

    base_meta = json.loads((CLEAN / "session.json").read_text(encoding="utf-8-sig"))

    def make(name: str, date_utc: str, source: str, best_s: float, laps: int) -> Path:
        folder = tmp_path / name
        folder.mkdir()
        meta = dict(base_meta)
        meta["date_utc"] = date_utc
        meta["source"] = source
        meta["laps"] = [{"number": number, "type": "timed", "valid": True,
                         "time_s": best_s + 2.0 * number} for number in range(1, laps + 1)]
        (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
        return folder

    native = make("2026-11-29_1438_ams2_nurburgring-2020_formula-hitech-gen1-model3",
                  "2026-11-29T14:38:10Z", "native_ams2", 452.0, laps=6)
    simhub = make("2026-11-29_1437_ams2_nurburgring-2020_formula-hitech-gen1-model3-simhub",
                  "2026-11-29T14:37:05Z", "simhub", 452.6, laps=6)
    make("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2",
         "2026-11-29T16:03:59Z", "native_ams2", 460.0, laps=13)

    progress = series.progress_series(native)
    assert progress.available
    assert progress.meta["recordings"] == 3
    assert progress.meta["sessions"] == 2
    assert progress.meta["sources"] == ["native_ams2", "simhub"]
    rows = progress.marks
    assert len(rows) == 2
    folded, alone = rows[0], rows[1]
    assert folded["merged"] is True
    assert sorted(folded["recordings"]) == sorted([native.name, simhub.name])
    assert sorted(folded["sources"]) == ["native_ams2", "simhub"]
    assert folded["source"] == "native_ams2"                   # the trustworthy verdict, rig C3
    assert folded["time_s"] == pytest.approx(454.0, abs=1e-3)  # lap 1 of the native recording
    assert folded["session"] == native.name
    assert alone["merged"] is False and alone["time_s"] == pytest.approx(462.0, abs=1e-3)
    # the one row per drive is what the table plots: two points, not three
    assert progress.series[0]["values"] == pytest.approx([454.0, 462.0], abs=1e-3)
    assert progress.series[1]["values"] == [6, 13]
    # and it says which two folders it folded, so nothing is hidden
    assert simhub.name in " ".join(progress.notes) and native.name in " ".join(progress.notes)
    assert "one drive recorded by two sources" in " ".join(progress.notes)


@needs_clean
@needs(SIMHUB_1604, "the 16:04 SimHub window of the 16:03 drive")
def test_a_folded_row_counts_the_laps_of_the_recording_it_names(tmp_path):
    """One drive's two windows are one row, and the row's lap count is the **folder it names**.

    The rig's pool has the 16:03 native copy and the 16:04 SimHub copy of one drive in one
    `sessions/` (they started two seconds apart, which is the fold's rule).  The row reports the
    native recording — its time, its source — but `analysis/series.py`'s fold took the **most** laps
    any window saw, so on a pool where the native copy is shorter the row said a number under the
    native folder's name that the native folder does not have.  Measured on the repository
    (2026-12-06): native **13** laps, SimHub **14**; `test_progress_finds_both_rig_sessions_in_date_order`
    asks the row for `len(session.json["laps"])` and got 14.  On the rig it passes only because its
    16:03 copy has 17 laps, so 17 was the max as well as its own count.

    This is the control pool the rig's shape makes: both windows of one drive, nothing converted and
    nothing else in it.  The pool is built out of the two drives' own `session.json` files — that is
    all `progress_series` reads of a sibling (the docstring says so: "never their lap files"), and
    copying 240 MB of laps into a temporary folder would only make the question slow.  Skipped, with
    both numbers named, when this machine's two copies happen to record the same number of laps —
    then the two rules agree and the test would prove nothing.
    """
    from core.session import read_json

    root = tmp_path / "sessions"
    for folder in (DAMAGED, SIMHUB_1604):
        (root / folder.name).mkdir(parents=True)
        shutil.copy2(folder / "session.json", root / folder.name / "session.json")
    native_laps = len(read_json(DAMAGED / "session.json").get("laps") or [])
    simhub_laps = len(read_json(SIMHUB_1604 / "session.json").get("laps") or [])
    if native_laps == simhub_laps:
        pytest.skip(f"both windows of this drive record {native_laps} laps here, so the most laps any "
                    f"window saw and the native copy's own count agree and this test proves nothing")

    progress = series.progress_series(root / DAMAGED.name)
    assert progress.meta["sessions"] == 1 and progress.meta["recordings"] == 2, progress.meta
    (row,) = progress.marks
    assert row["merged"] is True and row["session"] == DAMAGED.name
    assert sorted(row["recordings"]) == sorted([DAMAGED.name, SIMHUB_1604.name])
    # the "laps driven" line, and the row's own count: the recording the row names, not the other's
    assert progress.series[1]["values"] == [native_laps], (
        f"the row {row['session']} reports {progress.series[1]['values']} laps, and that folder "
        f"records {native_laps} (the SimHub window records {simhub_laps})")


@needs_clean
def test_two_drives_of_one_source_are_never_folded(tmp_path):
    """The fold is narrow on purpose: same source + minutes apart stays two drives."""
    import json

    base_meta = json.loads((CLEAN / "session.json").read_text(encoding="utf-8-sig"))
    for number, date_utc in ((1, "2026-11-29T14:37:05Z"), (2, "2026-11-29T14:38:10Z")):
        folder = tmp_path / f"2026-11-29_143{6 + number}_ams2_test_drive"
        folder.mkdir()
        meta = dict(base_meta)
        meta["date_utc"] = date_utc
        meta["source"] = "native_ams2"
        meta["laps"] = [{"number": 1, "type": "timed", "valid": True, "time_s": 450.0 + number}]
        (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    progress = series.progress_series(tmp_path / "2026-11-29_1438_ams2_test_drive")
    assert progress.meta["sessions"] == 2 and progress.meta["recordings"] == 2
    assert all(mark["merged"] is False for mark in progress.marks)
    assert progress.notes == [] or "one drive" not in " ".join(progress.notes)


# ------------------------------------------------------------------------------------------------
# 12 — the g-g diagram
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_gg_is_decimated_and_its_envelope_is_measured(graph):
    gg = graph["g_g"]
    xs = gg["x"]["values"]
    assert len(xs) == gg["meta"]["kept"] <= series.MAX_POINTS + 2
    assert gg["meta"]["samples"] > 10_000
    assert all(-6 < value < 6 for value in xs)
    envelope = [bin for bin in gg["meta"]["envelope"] if bin[1] is not None]
    assert len(envelope) >= series.GG_BINS // 2
    assert max(bin[1] for bin in envelope) > 0.5


# ------------------------------------------------------------------------------------------------
# 13 — shift rpm
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_shift_finds_the_upshifts_behind_the_gear_zero_cut(graph):
    """AMS2 writes gear 0 during the shift cut; the detector has to see through it."""
    shift = graph["shift"]
    gears = shift["x"]["values"]
    assert gears == [1, 2, 3, 4, 5]
    assert shift["meta"]["upshifts"] > 100
    assert 0 < shift["meta"]["full_throttle_upshifts"] < shift["meta"]["upshifts"]
    for mark in shift["marks"]:
        assert mark["count"] > 0
        assert mark["best_rpm"] is None or mark["best_rpm"] <= shift["meta"]["max_rpm"]
        assert mark["shift_rpm"] is None or mark["shift_rpm"] >= mark["shift_rpm_min"]
    driver = shift["series"][0]["values"]
    assert all(value is None or 8_000 < value < 13_500 for value in driver)


# ------------------------------------------------------------------------------------------------
# 14 — tyre temperatures
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_tyres_draw_four_corners_and_name_the_mid_channel_as_missing(graph):
    tyres = graph["tyres"]
    assert [entry["label"] for entry in tyres["series"]] == ["tyre FL", "tyre FR", "tyre RL",
                                                             "tyre RR"]
    for entry in tyres["series"]:
        present = [value for value in entry["values"] if value is not None]
        assert present and all(20 < value < 120 for value in present)
    assert "tyre_temp_fl_mid_c" in tyres["meta"]["missing"]
    assert any("empty in every row" in note for note in tyres["notes"])


# ------------------------------------------------------------------------------------------------
# 15 — the 2-D lines
# ------------------------------------------------------------------------------------------------


@needs_clean
def test_lines_mark_the_four_corner_points_and_report_the_offset_in_metres(graph):
    lines = graph["lines"]
    types = {mark["type"] for mark in lines["marks"]}
    assert types == {"brake_point", "turn_in", "apex", "exit"}
    assert len(lines["marks"]) > 100
    for mark in lines["marks"][:50]:
        assert mark["x_m"] is not None and mark["z_m"] is not None
    offset = lines["meta"]["line_offset_m"]
    assert offset["reference"] == BEST and offset["lap"] == SECOND
    assert 0 < offset["mean_abs_m"] < 20
    assert offset["max_abs_m"] >= offset["median_abs_m"] >= 0
    axes = {entry.get("axis") for entry in lines["series"]}
    assert {"x", "z", "offset"} <= axes


# ------------------------------------------------------------------------------------------------
# The missing-channel rule, on a folder that is always there (§13 D1/D2/D4)
# ------------------------------------------------------------------------------------------------


def _write_bare_session(folder: Path) -> Path:
    """Two 3 km laps with speed, pedals, gear and rpm — and no position, g or tyre data at all.

    This is the §13 D4 folder: a lap with no position data still produces delta, braking and apex;
    a graph that needs what the game did not provide must say so instead of drawing zeros.
    """
    from core.csvio import write_csv

    folder.mkdir(parents=True, exist_ok=True)
    columns = ["t_s", "lap_dist_m", "speed_kmh", "throttle", "brake", "steering", "gear", "rpm"]
    laps = []
    for number, seconds in ((1, 60.0), (2, 62.0)):
        rows = []
        count = 600
        for index in range(count + 1):
            fraction = index / count
            distance = 3000.0 * fraction
            speed = 120.0 + 30.0 * math.sin(2 * math.pi * 3 * fraction)
            dropping = math.cos(2 * math.pi * 3 * fraction) < -0.2
            rows.append({
                "t_s": seconds * fraction,
                "lap_dist_m": distance,
                "speed_kmh": speed,
                "throttle": 0.0 if dropping else 1.0,
                "brake": 0.8 if dropping else 0.0,
                "steering": 0.4 * math.sin(2 * math.pi * 3 * fraction),
                "gear": 2 + int(fraction * 3),
                "rpm": 6000 + 6000 * fraction,
            })
        write_csv(folder / "laps" / f"lap_{number:03d}.csv", columns, rows)
        laps.append({"number": number, "time_s": seconds, "sector_times_s": [],
                     "valid": True, "type": "timed"})
    (folder / "session.json").write_text(json.dumps({
        "game": "AMS2", "track": "Synthetic", "layout": "test", "car": "Test Car",
        "car_class": "Test", "date_utc": "2026-01-01T00:00:00Z", "source": "synthetic",
        "sample_hz": 10.0, "track_length_m": 3000.0, "format_version": 1, "laps": laps,
    }), encoding="utf-8")
    return folder


@pytest.fixture()
def bare(tmp_path) -> Path:
    return _write_bare_session(tmp_path / "session")


def test_a_lap_without_position_data_still_gives_delta_pedals_and_corners(bare):
    """§13 D4, on a folder with no `x_m`, no `lat_g` and no tyre columns."""
    folder = bare
    delta = series.delta_series(folder)
    assert delta.available
    assert abs(delta.meta["total_delta_s"] - 2.0) < 0.1        # lap 2 is written 2 s slower
    assert len(delta.series[0]["values"]) > 100
    pedals = series.pedal_series(folder)
    assert pedals.available and pedals.marks                   # braking points, from the pedals
    waterfall = series.waterfall_series(folder)
    assert waterfall.available
    assert waterfall.marks[0]["start_s"] == pytest.approx(
        waterfall.meta["reference_time_s"], abs=1e-6)
    assert waterfall.marks[-1]["end_s"] == pytest.approx(waterfall.meta["lap_time_s"], abs=1e-6)


def test_missing_channels_are_named_and_never_zero_filled(bare):
    """The three graphs that need what this folder has not got are unavailable, with the reason."""
    lines = series.line_series(bare)
    gg = series.gg_series(bare)
    tyres = series.tyre_series(bare)
    for entry, channel in ((lines, "x_m"), (gg, "lat_g"), (tyres, "tyre_temp")):
        assert not entry.available, entry.id
        assert channel in (entry.reason or ""), (entry.id, entry.reason)
        assert entry.to_dict()["series"] == []                 # no invented zero curve
    shift = series.shift_series(bare)
    assert shift.available                                     # gear and rpm are there ...
    assert all(mark["best_rpm"] is None for mark in shift.marks)   # ... but no accelerometer, so
    assert any("best shift point" in note for note in shift.notes)  # no shift point is claimed


def test_an_unknown_series_id_is_refused_by_name(bare):
    with pytest.raises(KeyError):
        series.build(bare, "not_a_graph")
    assert series.build(bare, "delta")["id"] == "delta"


def test_the_data_layer_does_not_import_the_server(bare):
    """CONTRACT §12: `analysis` never imports `core.serve`; the series must not either.

    In a subprocess, because by the time the whole suite has run, `core.serve` is in `sys.modules`
    from the page tests — the question is what *importing this module* pulls in, not what another
    test already imported.
    """
    import subprocess

    code = ("import sys, analysis.series;"
            "print('core.serve' in sys.modules, 'core' in sys.modules)")
    output = subprocess.run([sys.executable, "-c", code], cwd=str(REPO),
                            capture_output=True, text=True, encoding="utf-8",
                            check=True).stdout.split()
    assert output[0] == "False", "importing analysis.series pulled in core.serve"
