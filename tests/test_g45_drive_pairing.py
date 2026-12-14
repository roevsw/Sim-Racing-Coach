"""G45 — two windows of one drive, recognised by their laps and not only by when they started.

The rig check of v0.3.19 (2026-12-02, F5) found the root cause of the Nordschleife ideal line that no
drive could offer: on 2026-11-29 the **native** window kept recording in `…_1603_…-2` all evening while
the **SimHub** window, restarted at 19:01, opened `…_1901_…`. `laps.pb` paired two folders only when
their windows had *started* within `SAME_DRIVE_S` (`laps.pb._same_drive`), so one afternoon was two
drives: the SimHub folder's lap 6 — the same physical lap as the native folder's lap 16, which has x/z
on all 18 971 of its rows — measured six sectors of the ideal lap in a recording that carried no
positions, and `core.ideal_overlay` therefore refused the whole line (rig F2).

The driver agreed the rule on 2026-12-02, and this file pins each of its five parts:

1. same game, track, layout and car;
2. **one side native, the other SimHub** — nothing else pairs;
3. the two folders' laps for the same physical lap **end at the same clock time**, within `DRIVE_END_S`
   — the deciding test. The clock is the new `ended_utc` field the recorder writes on every lap, or, for
   a drive recorded before it existed, the lap files' **save times** — and those only when they are a
   real sequence (in one folder lap *n* is written at least its own length after lap *n−1*). A copied
   folder has one save time on every lap file, and a rule that believed it would pair every drive on
   the machine with every other;
4. at least `DRIVE_LAPS` consecutive lap times agree within `LAP_AGREE_S` (one lap with a jump inside it
   may differ — the rig's 14/4 is 1.681 s apart while the other three agree to 0.15 s);
5. the speed traces match — a check, not the deciding test.

Everything below runs on folders built to the rig's own table (`EVE_NATIVE`/`EVE_SIMHUB`, from
FIX-LIST-14 G45) and, where this machine has them, on the rig's drives through `tests/real_drives.py`.
The numbers the rule moves — one drive instead of two, the PB, History's rows, the ideal lap's sectors
and its sum — are asserted where they are decided, and measured in the release's report.
"""

from __future__ import annotations

import csv
import gzip
import json
import math
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from real_drives import all_drives, drive, needs

from analysis import theory
from core import session as sessions
from core.contract import LapSummary
from core.session import lap_clock
from ingest.synthetic import SyntheticTrack, write_session
from laps import history, pb

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
OTHER_RING = SyntheticTrack("Other Ring", "GP", 3_800.0, 3, corners=6, corner_radius_m=20.0)

DRY = {"label": "dry", "temp_band": "cold"}
UNKNOWN = {"label": "unknown"}

#: How far the SimHub window's clock bends along the lap, after the rig's own numbers: the two windows
#: never agree *per sector* (sector 18 is 2.858 s natively, 2.830 s through SimHub, on laps 0.015 s
#: apart), so a copy of one drive can win a sector of the ideal lap even when its lap is the slower.
WARP = 0.008

#: The rig's own table (FIX-LIST-14 G45, from the lap files' save times on 2026-11-29):
#: `(lap, time_s, written at, valid)`. The native window never stopped; the SimHub window opened at
#: 19:01, so the same four physical laps are native 13–16 and SimHub 3–6. Lap 14/4 is 1.681 s apart
#: (a jump inside that lap) — the one a run of `DRIVE_LAPS` is allowed to carry.
EVE_NATIVE = ((13, 498.179, "2026-11-29T20:23:27Z", True),
              (14, 940.568, "2026-11-29T20:59:51Z", True),
              (15, 460.548, "2026-11-29T21:07:30Z", True),
              (16, 462.667, "2026-11-29T21:15:13Z", True))
EVE_SIMHUB = ((3, 498.330, "2026-11-29T20:23:25Z", False),
              (4, 942.249, "2026-11-29T20:59:49Z", False),
              (5, 460.563, "2026-11-29T21:07:29Z", False),
              (6, 462.616, "2026-11-29T21:15:12Z", True))

#: The rig's drives, wherever this machine keeps them.
NURB_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
NURB_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
NURB_1901 = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")


def _needs(folder: Path) -> pytest.MarkDecorator:
    return needs(folder, "the drive this test reads")


# ---------------------------------------------------------------------------------------- fixtures
def _clear() -> None:
    """Every cache that could hold a stale answer for the folders a test just built."""
    from analysis import timeloss
    from laps.read import clear_cache

    clear_cache()
    timeloss.clear_caches()
    pb.forget()
    theory.forget()


@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """The measured sector grids live in a folder of their own, so no test answers from another's."""
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    yield
    _clear()


def _restate(folder: Path, laps: tuple[tuple[int, float, str, bool], ...], *,
             source: str, date_utc: str, conditions: dict, renumber: bool = True,
             stamp: str = "ended_utc", no_positions: bool = False, warp: float = 0.0) -> Path:
    """Give a synthetic folder the rig's laps: their times, validity, conditions and end clock.

    A lap is timed from its own rows (`t_s`), so a fixture that only edited `session.json` would state
    one time and measure another: every lap file is rescaled to the time it must state, the raw stream
    is rebuilt from those rows, and `session.json` then says what the two windows really said — the
    source, the date, the conditions, and `ended_utc`.

    `stamp="file"` writes no `ended_utc` at all and puts those moments on the lap files' **save
    times** instead, which is the clock an old drive has (G45: "old drives use the lap files' save
    times"). `stamp="copy"` is the same but with one save time for every lap file — a folder somebody
    copied, which is the case that must never be believed.

    `warp` bends this window's clock along the lap (by that fraction of each step, three waves round
    the track) before the lap is rescaled to the time it must state. Two windows never agree *per sector* even
    when they agree on the lap time — the rig's sector 18 is 2.858 s natively and 2.830 s through
    SimHub while the laps are 460.548 and 460.563 — and without that the SimHub copy of a drive could
    never win a sector of the ideal lap, which is the six sectors F2 is about.
    """
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    lap_dir = folder / "laps"
    rebuilt: list[dict[str, str]] = []
    moments: dict[int, str] = {}
    wanted = {number: (time_s, when, valid) for number, time_s, when, valid in laps}
    # renumbering moves every file, so they go through a name nothing else can collide with first:
    # native laps 1–4 renamed straight onto 3–6 would overwrite two of themselves
    staged: list[tuple[int, Path]] = []
    for position, path in enumerate(sorted(lap_dir.glob("lap_*.csv")), start=1):
        target = lap_dir / f"staged_{position:03d}.csv"
        path.rename(target)
        staged.append((position, target))
    for position, path in staged:
        number = (laps[position - 1][0] if renumber else int(path.stem.split("_")[1]))
        time_s, when, valid = wanted[number]
        with path.open(encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        fields = list(rows[0])
        length = float(rows[-1]["lap_dist_m"] or 0.0) or 1.0
        bends = [1.0 + warp * math.sin(2.0 * math.pi * 3.0 * float(row["lap_dist_m"] or 0.0)
                                           / length + position) for row in rows]
        # the *increments* are bent, not the cumulative clock: multiplying `t_s` itself by a factor
        # that varies along the lap moves every later sector by seconds, which is a different lap and
        # not a clock that runs a little fast
        previous = walked = 0.0
        for row, bend in zip(rows, bends):
            clock = float(row["t_s"] or 0.0)
            walked += (clock - previous) * bend
            previous = clock
            row["t_s"] = walked
        # then rescaled so the lap still states the rig's own time, however the clock bent inside it
        stretch = float(time_s) / walked if walked else 1.0
        for row, bend in zip(rows, bends):
            row["t_s"] = f"{float(row['t_s']) * stretch:.6f}"
            # the same line driven slower: the speed channel has to come down with the clock, or the
            # reader sees a car covering 1.1 m in a quarter of a second at 180 km/h and calls every
            # row a pause (`laps.split.PAUSE_SPEED_RATIO`). Scaling both keeps the ratio the lap had.
            speed = row.get("speed_kmh")
            if speed not in (None, ""):
                row["speed_kmh"] = f"{float(speed) / (stretch * bend):.6f}"
            row["lap_valid"] = "1" if valid else "0"
            if no_positions:
                row["x_m"] = row["y_m"] = row["z_m"] = ""
            rebuilt.append({**row, "lap": str(number)})
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        moments[number] = when
        path.rename(lap_dir / f"lap_{number:03d}.csv")
    raw_fields = list(rebuilt[0])
    with gzip.open(folder / "raw.csv.gz", "wt", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=raw_fields)
        writer.writeheader()
        writer.writerows(rebuilt)
    meta["source"] = source
    meta["date_utc"] = date_utc
    entries = []
    for number, time_s, when, valid in laps:
        entry = {"number": number, "time_s": float(time_s), "sector_times_s": [],
                 "valid": bool(valid), "type": "timed", "conditions": dict(conditions)}
        if stamp == "ended_utc":
            entry["ended_utc"] = when
        entries.append(entry)
    meta["laps"] = entries
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    if stamp in ("file", "copy"):
        order = {number: index for index, (number, _t, _w, _v) in enumerate(laps)}
        for number, when in moments.items():
            path = lap_dir / f"lap_{number:03d}.csv"
            moment = datetime.fromisoformat(when.replace("Z", "+00:00"))
            if stamp == "copy":
                moment = datetime.fromisoformat(laps[0][2].replace("Z", "+00:00"))
            path.touch()
            path.chmod(path.stat().st_mode)
            _set_mtime(path, moment)
        del order
    _clear()
    return folder


def _set_mtime(path: Path, moment: datetime) -> None:
    """Put a lap file's save time where the rig's was — the clock an old drive has (G45)."""
    import os
    stamp = moment.timestamp()
    os.utime(path, (stamp, stamp))


def _window(base: Path, *, laps, source: str, date_utc: str, conditions: dict,
            track: SyntheticTrack = RING, stamp: str = "ended_utc",
            no_positions: bool = False, warp: float = 0.0) -> Path:
    """One folder of a drive: `laps` laps of `track`, recorded by `source` at `date_utc`."""
    folder = write_session(base, track, laps=len(laps), hz=20.0)
    return _restate(folder, tuple(laps), source=source, date_utc=date_utc,
                    conditions=conditions, stamp=stamp, no_positions=no_positions, warp=warp)


@pytest.fixture()
def evening(tmp_path) -> dict[str, Path]:
    """The rig's evening, in miniature: the native window from 16:03 and the SimHub one from 19:01.

    The four physical laps are native 13–16 and SimHub 3–6, timed and written exactly as FIX-LIST-14
    G45 records them. The SimHub folder carries no x/z (B7) and states no weather, as the rig's does.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    native = _window(base, laps=EVE_NATIVE, source="native_ams2",
                     date_utc="2026-11-29T16:03:59Z", conditions=DRY)
    twin = _window(base, laps=EVE_SIMHUB, source="simhub",
                   date_utc="2026-11-29T19:01:39Z", conditions=UNKNOWN, no_positions=True,
                   warp=WARP)
    return {"base": base, "native": native, "twin": twin}


def _pair(base: Path, **kwargs) -> tuple[Path, Path, list[Path]]:
    """The rig's evening, with a knob per window: `native={...}`/`twin={...}` go to `_window`."""
    native = _window(base, laps=EVE_NATIVE, source="native_ams2",
                     date_utc="2026-11-29T16:03:59Z", conditions=DRY,
                     **kwargs.get("native", {}))
    twin = _window(base, laps=EVE_SIMHUB, source="simhub",
                   date_utc="2026-11-29T19:01:39Z", conditions=UNKNOWN, no_positions=True,
                   **{"warp": kwargs.get("warp", WARP), **kwargs.get("twin", {})})
    return native, twin, sessions.list_session_folders(base)


# --------------------------------------------------------- 1. the rig's evening, by `ended_utc`
def test_the_rigs_evening_is_one_drive_by_the_clock_each_lap_ended(evening) -> None:
    """F5, fixed: two windows that started two hours apart recorded four of the same laps."""
    native, twin = evening["native"], evening["twin"]
    assert abs((datetime.fromisoformat("2026-11-29T19:01:39+00:00")
                - datetime.fromisoformat("2026-11-29T16:03:59+00:00")).total_seconds()) > pb.SAME_DRIVE_S, \
        "the fixture is not the rig's shape: the two windows started inside `SAME_DRIVE_S`"
    folders = sessions.list_session_folders(evening["base"])
    answer = pb.drive_pair(native, twin, folders=folders)
    assert answer.paired, answer.reason
    assert answer.how == "the same laps" and answer.clock is True
    assert answer.laps == ((13, 3), (14, 4), (15, 5), (16, 6)), \
        "the pairing did not find the four physical laps the rig's table names"
    assert answer.gap_s is not None and answer.gap_s <= pb.DRIVE_END_S
    # rule 4: lap 14/4 is 1.681 s apart and the other three agree — a run of four carrying one that
    # differs is the case the driver's rule allows
    native_details = sessions.summary(native)["lap_details"]
    twin_details = sessions.summary(twin)["lap_details"]
    apart = [(row["time_s"], other["time_s"]) for row, other in zip(native_details, twin_details)]
    assert [round(abs(a - b), 3) for a, b in apart] == [0.151, 1.681, 0.015, 0.051]
    assert "one drive" in answer.reason, answer.reason


def test_the_same_pairing_comes_from_the_lap_files_save_times(tmp_path) -> None:
    """A drive recorded before `ended_utc` existed is paired by its lap files' save times (G45).

    The rig's own drives are exactly this case: nothing on disk says when those laps ended except the
    moment the recorder wrote each lap file. The four save times here are the ones the rig read.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    native, twin, folders = _pair(base, native={"stamp": "file"}, twin={"stamp": "file"})
    for folder, laps in ((native, EVE_NATIVE), (twin, EVE_SIMHUB)):
        clock = sessions.summary(folder)["lap_clock"]
        assert clock["usable"], clock["why"]
        assert all(row["from"] == "file" for row in clock["laps"]), \
            "the fixture states `ended_utc` where it meant to test the save times"
        assert [row["ended_utc"] for row in clock["laps"]] == [when for _n, _t, when, _v in laps]
    answer = pb.drive_pair(native, twin, folders=folders)
    assert answer.paired and answer.clock is True, answer.reason
    assert answer.laps == ((13, 3), (14, 4), (15, 5), (16, 6))


# ------------------------------------------- 2. a copy is not a clock, and a refusal says which test
def test_a_copied_folders_save_times_are_not_a_clock(tmp_path) -> None:
    """The trap in G45: a copied folder stamps one save time on every lap, and must not be believed.

    With the clock gone the rule falls back to the lap times alone, and those must then be *exact*
    enough to be decisive — the rig's two windows are 0.151 s, 1.681 s, 0.015 s and 0.051 s apart, so
    three consecutive laps inside `LAP_AGREE_TIGHT_S` are not there and the folders stay apart. The
    refusal names the copy for what it is.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    native, twin, folders = _pair(base, native={"stamp": "copy"}, twin={"stamp": "copy"})
    for folder in (native, twin):
        clock = sessions.summary(folder)["lap_clock"]
        assert clock["usable"] is False, "a copied folder's save times were taken for a clock"
        assert "copy time" in clock["why"], clock["why"]
    answer = pb.drive_pair(native, twin, folders=folders)
    assert answer.paired is False and answer.clock is False
    assert "copy time" in answer.reason and "not exact enough" in answer.reason, answer.reason
    # and the drive is still two drives everywhere the rule is used
    assert len(pb.one_copy([(folder, sessions.summary(folder)) for folder in folders])) == 2


def test_two_windows_that_agree_to_milliseconds_pair_without_a_clock(tmp_path) -> None:
    """The fallback G45 asks for: no usable clock, but the lap times alone are exact enough.

    This is the Imola pair on the rig (0.003 s, 0.002 s, 0.006 s, 0.008 s apart over four laps). A
    folder that was copied — so its save times say nothing — still pairs, because three consecutive
    laps inside `LAP_AGREE_TIGHT_S` cannot be two drives on one track.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    times = ((1, 118.868663, "2026-11-30T01:16:20Z", True),
             (2, 121.013437, "2026-11-30T01:18:30Z", True),
             (3, 154.012499, "2026-11-30T01:20:28Z", True),
             (4, 119.576705, "2026-11-30T01:22:30Z", True))
    twin_times = ((1, 118.865951, "2026-11-30T01:16:18Z", True),
                  (2, 121.015635, "2026-11-30T01:18:30Z", True),
                  (3, 154.018143, "2026-11-30T01:20:28Z", True),
                  (4, 119.585178, "2026-11-30T01:22:30Z", True))
    native = _window(base, laps=times, source="native_ams2", date_utc="2026-11-30T00:14:47Z",
                     conditions=DRY, track=OTHER_RING, stamp="copy")
    # six hours after the native window: nothing but the laps themselves can pair these two
    twin = _window(base, laps=twin_times, source="simhub", date_utc="2026-11-30T06:14:32Z",
                   conditions=UNKNOWN, track=OTHER_RING, stamp="copy", no_positions=True)
    answer = pb.drive_pair(native, twin, folders=sessions.list_session_folders(base))
    assert answer.paired and answer.clock is False, answer.reason
    assert answer.how == "the lap times alone" and answer.laps == ((1, 1), (2, 2), (3, 3), (4, 4))
    assert "not a clock" in answer.reason and "lap times alone" in answer.reason


# ----------------------------------------------------- 3. rule 2: only a native and a SimHub pair
def test_two_native_recordings_on_one_clock_are_still_two_drives(tmp_path) -> None:
    """Rule 2: one side native, the other SimHub — nothing else pairs, however well the laps match.

    The rig's 21:21 and 21:22 Monza drives are two native recordings of one track, and two native
    windows never record one drive: the answer says so instead of folding them.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    first = _window(base, laps=EVE_NATIVE, source="native_ams2",
                    date_utc="2026-11-29T16:03:59Z", conditions=DRY)
    second = _window(base, laps=EVE_NATIVE, source="native_ams2",
                     date_utc="2026-11-29T16:04:30Z", conditions=DRY)
    folders = sessions.list_session_folders(base)
    answer = pb.drive_pair(first, second, folders=folders)
    assert answer.paired is False, "two native recordings were folded into one drive"
    assert "both native recordings" in answer.reason, answer.reason
    assert len(pb.one_copy([(folder, sessions.summary(folder)) for folder in folders])) == 2


def test_two_simhub_recordings_are_two_drives(tmp_path) -> None:
    """The other half of rule 2: two SimHub windows are two drives too."""
    base = tmp_path / "sessions"
    base.mkdir()
    first = _window(base, laps=EVE_SIMHUB, source="simhub", date_utc="2026-11-29T19:01:39Z",
                    conditions=UNKNOWN, no_positions=True)
    second = _window(base, laps=EVE_SIMHUB, source="simhub", date_utc="2026-11-29T19:02:00Z",
                     conditions=UNKNOWN, no_positions=True)
    answer = pb.drive_pair(first, second, folders=sessions.list_session_folders(base))
    assert answer.paired is False and "both SimHub recordings" in answer.reason, answer.reason


def test_a_different_car_or_track_never_pairs(tmp_path) -> None:
    """Rule 1, unchanged: the identity is the scope, and a folder on another track is another drive."""
    base = tmp_path / "sessions"
    base.mkdir()
    native = _window(base, laps=EVE_NATIVE, source="native_ams2",
                     date_utc="2026-11-29T16:03:59Z", conditions=DRY)
    twin = _window(base, laps=EVE_SIMHUB, source="simhub", date_utc="2026-11-29T19:01:39Z",
                   conditions=UNKNOWN, track=OTHER_RING, no_positions=True)
    answer = pb.drive_pair(native, twin, folders=sessions.list_session_folders(base))
    assert answer.paired is False and "not one car, track and layout" in answer.reason, answer.reason


# ------------------------------------------------------------ 4. the v0.3.19 rule is still there
def test_windows_that_started_together_still_pair(tmp_path) -> None:
    """The `date_utc` rule is kept, not replaced: it is how a drive pairs when both windows came up.

    Every drive in the repository pairs this way, and G45 says "not **only** by their start time" — so
    the two windows of one afternoon that started two seconds apart are one drive, whatever their lap
    files say.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    native = _window(base, laps=((1, 131.493, "2026-11-29T21:40:00Z", True),
                                 (2, 132.400, "2026-11-29T21:42:12Z", True),
                                 (3, 133.900, "2026-11-29T21:44:25Z", True)),
                     source="native_ams2", date_utc="2026-11-29T21:40:00Z", conditions=DRY)
    twin = _window(base, laps=((1, 130.880, "2026-11-29T21:40:02Z", True),
                               (2, 132.400, "2026-11-29T21:42:14Z", True),
                               (3, 133.900, "2026-11-29T21:44:27Z", True)),
                   source="simhub", date_utc="2026-11-29T21:40:02Z", conditions=UNKNOWN,
                   no_positions=True)
    answer = pb.drive_pair(native, twin, folders=sessions.list_session_folders(base))
    assert answer.paired and answer.how == "started together", answer.reason
    assert "started" in answer.reason and "one drive" in answer.reason


# --------------------------------------------- 5. what must follow: one drive, everywhere the rule is
def test_the_paired_drive_is_one_drive_everywhere_the_rule_is_used(evening) -> None:
    """G45's "what must follow": one_copy, the PB, the History card and the ideal lap's pool."""
    base, native, twin = evening["base"], evening["native"], evening["twin"]
    folders = sessions.list_session_folders(base)
    copies = [(folder, sessions.summary(folder)) for folder in folders]
    kept = [folder for folder, _answer in pb.one_copy(copies)]
    assert kept == [native], "the drive was still counted twice by `one_copy`"

    best = pb.personal_best(twin, folders=folders)
    assert best is not None and Path(best.folder) == native, \
        "the SimHub window answered with a lap of a folder that has no x/z"
    assert best.native_folder == native
    assert best.time_s == pytest.approx(460.548), "the PB is not the drive's own quickest lap"
    assert len(pb.personal_bests(folders)) == 1, "one drive became two PB rows"

    rows = [row for row in history.pb_history(folders)]
    assert len(rows) == 1, f"History lists the drive {len(rows)} times"

    ideal = theory.theoretical_best(twin, folders=folders)
    assert ideal is not None
    assert ideal.drives_considered == 1
    assert {Path(sector.folder) for sector in ideal.sectors} == {native}, \
        "a sector of the ideal lap is still timed by the SimHub recording"


def test_the_ideal_uses_the_native_copys_clock(evening) -> None:
    """G45: "the ideal must use the native copy's clock for those laps".

    The two windows do not agree per 200 m (up to ±0.03 s on the rig's sector 18), so a sector taken
    from the SimHub copy is a recording clock, not driving. After the pairing every sector is the
    native copy's, and the sum is the native laps' own sectors added up.
    """
    base, native, twin = evening["base"], evening["native"], evening["twin"]
    folders = sessions.list_session_folders(base)
    ideal = theory.theoretical_best(twin, folders=folders)
    assert ideal is not None and ideal.sectors
    native_grid = theory._grid_of(native)
    assert native_grid is not None
    for sector in ideal.sectors:
        assert Path(sector.folder) == native, (
            f"sector {sector.sector} is measured in {Path(sector.folder).name}, which is the "
            f"SimHub copy of this drive")
        assert sector.time_s == pytest.approx(
            native_grid.times[sector.lap][sector.sector - 1], abs=1e-6)
    assert ideal.time_s == pytest.approx(sum(sector.time_s for sector in ideal.sectors), abs=0.001)


def test_the_two_windows_before_and_after_the_pairing(tmp_path) -> None:
    """The same evening measured twice: as two drives (v0.3.19) and as one (G45).

    This is the release's before/after table in executable form. "Before" is the fixture with its
    `ended_utc` taken away *and* its save times made a copy time — which is what v0.3.19 saw of the
    rig's two folders — so the pairing has nothing to go on; "after" is the same rows with the clock.
    """
    before_base = tmp_path / "before"
    before_base.mkdir()
    native_before, twin_before, before = _pair(
        before_base, native={"stamp": "copy"}, twin={"stamp": "copy"})
    after_base = tmp_path / "after"
    after_base.mkdir()
    native_after, twin_after, after = _pair(after_base, warp=WARP)

    as_two = theory.theoretical_best(twin_before, folders=before)
    as_one = theory.theoretical_best(twin_after, folders=after)
    assert as_two is not None and as_one is not None
    assert (as_two.drives_considered, as_one.drives_considered) == (2, 1)
    # History's trend is the page that lists *drives*: two rows before, one after
    assert len(history.pb_history(before)) == 2 and len(history.pb_history(after)) == 1
    # and the answer F2 needed: the SimHub window's drive has a native copy to draw the ideal line
    # from only after the pairing, which is what `_native_of` — and so `core.ideal_overlay` — asks
    def native_of(twin, native, folders):
        answers = {str(folder): sessions.summary(folder) for folder in folders}
        return pb._native_of(twin, answers[str(twin)], folders, answers)

    assert native_of(twin_before, native_before, before) is None, \
        "the two drives were folded before the rule that folds them existed"
    assert native_of(twin_after, native_after, after) == native_after
    # the ideal lap's own number moves: before, the SimHub copy's sectors competed; after, only the
    # native copy's do. It is a small number of sectors and a small number of milliseconds — the
    # windows' own clocks differ by ~0.01 per cent — and the report quotes both.
    assert {Path(sector.folder).name for sector in as_two.sectors} == {native_before.name,
                                                                      twin_before.name}
    assert {Path(sector.folder).name for sector in as_one.sectors} == {native_after.name}
    assert as_two.time_s != as_one.time_s or len(as_two.sectors) == len(as_one.sectors)


# --------------------------------------------------------------- 6. the speed traces (rule 5)
def test_the_speed_traces_of_the_paired_laps_match(evening) -> None:
    """Rule 5, the check: the laps the rule paired are one drive's, and their speeds agree.

    The two windows scale one drive's rows by 0.03 per cent here (498.330 against 498.179), which is
    what the rig's two clocks do, so the traces are the same shape within a km/h.
    """
    native, twin = evening["native"], evening["twin"]
    assert pb.speed_traces_agree(native, 13, twin, 3) is True
    assert pb.speed_traces_agree(native, 14, twin, 4) is True
    # a real check, not a rubber stamp: the same ring at a fifth of the pace does not agree
    slow = _window(evening["base"], laps=((1, 5 * 498.179, "2026-11-29T23:00:00Z", True),),
                   source="native_ams2", date_utc="2026-11-29T23:00:00Z", conditions=DRY)
    assert pb.speed_traces_agree(native, 13, slow, 1) is False


def test_the_speed_check_says_nothing_where_it_cannot_read_a_lap(evening) -> None:
    """`None`, not `False`: a lap that is not on disk is not evidence that the traces differ."""
    native, twin = evening["native"], evening["twin"]
    assert pb.speed_traces_agree(native, 99, twin, 3) is None


# ------------------------------------------- 7. every pair on the machine, with the reason it has
@_needs(NURB_1134)
@_needs(NURB_1901)
def test_the_rigs_nordschleife_folders_and_the_reason_they_are_two_drives_here() -> None:
    """The real drives: what this machine can and cannot see of the rig's evening.

    On the rig the 16:03 native folder and the 19:01 SimHub folder are one drive, and the pairing is
    what fixes F2/F5. The copy of the 16:03 folder in the repository stops at lap 13 and carries one
    save time for every lap (it was zipped at 20:33:04, mid-drive), and the 19:01 copy's save times are
    milliseconds apart in the order the zip wrote them — so neither clock is a sequence here, only lap
    13/3 agrees at all, and `pair_verdicts` must say exactly that instead of pairing two drives on the
    strength of one coincidental lap time.
    """
    folders = [folder for folder in all_drives() if folder.name in (NURB_1134.name, NURB_1603.name,
                                                                  NURB_1901.name)]
    if len(folders) < 2:
        pytest.skip("this machine does not have two of the rig's Nordschleife folders")
    for folder in folders:
        clock = sessions.summary(folder)["lap_clock"]
        assert clock["laps"], f"{folder.name} states no lap clock at all"
    verdicts = pb.pair_verdicts(folders)
    assert verdicts, "two Nordschleife folders of one car and track gave no pair to ask about"
    sources = {folder.name: sessions.summary(folder)["source"] for folder in folders}
    refused = []
    for pair in verdicts:
        assert pair.reason, f"{pair.left.name} / {pair.right.name} has no reason"
        if sources[pair.left.name] == sources[pair.right.name]:
            assert pair.paired is False, f"two {sources[pair.left.name]} folders were one drive"
            assert "are both" in pair.reason, pair.reason
        elif not pair.paired:
            refused.append(pair)
    if refused:
        # two native-or-SimHub folders on one clock time are still two drives, and this says why
        assert any("not exact enough" in pair.reason for pair in refused), refused[0].reason
        assert all(pair.laps == () for pair in refused)


@_needs(IMOLA_NATIVE)
@_needs(IMOLA_SIMHUB)
def test_the_real_imola_windows_are_one_drive_and_the_clock_agrees() -> None:
    """The pair the repository *can* show: the two Imola windows started together and their laps agree.

    Both folders' save times are a real sequence here (the zip kept their second granularity), so this
    is also the one place the clock rule can be checked against the rig's own bytes: the same physical
    laps end within a few seconds of each other, in the order the table says.
    """
    folders = sessions.list_session_folders(IMOLA_NATIVE.parent)
    answer = pb.drive_pair(IMOLA_NATIVE, IMOLA_SIMHUB, folders=folders)
    assert answer.paired, answer.reason
    assert answer.how == "started together"
    # the two windows do not hold the same *number* of laps: on the rig the native copy has 9 and the
    # SimHub copy 7 (its first lap file is lap 3), so the laps are matched **by number** — the laps
    # both copies hold — and never by counting them (G52, rig 2026-12-03)
    native_rows = {int(row["number"]): row
                   for row in sessions.summary(IMOLA_NATIVE)["lap_clock"]["laps"]}
    twin_rows = {int(row["number"]): row
                 for row in sessions.summary(IMOLA_SIMHUB)["lap_clock"]["laps"]}
    shared = sorted(set(native_rows) & set(twin_rows))
    assert len(shared) > pb.DRIVE_LAPS, f"the two copies share only {len(shared)} laps: {shared}"
    ends = []
    for number in shared:
        a, b = native_rows[number].get("ended_utc"), twin_rows[number].get("ended_utc")
        if not a or not b:
            continue
        ends.append(abs((datetime.fromisoformat(a.replace("Z", "+00:00"))
                         - datetime.fromisoformat(b.replace("Z", "+00:00"))).total_seconds()))
    assert ends, "neither copy states when its laps ended"
    # the last shared lap is the in-lap, written when the driver stopped: the flying laps are the test
    assert max(ends[:-1] or ends) <= pb.DRIVE_END_S, f"the two windows' laps do not end together: {ends}"


# ------------------------------------------------------------------ 8. the recorder writes the clock
def test_the_recorder_writes_each_laps_end_clock(tmp_path) -> None:
    """`ended_utc` is on every lap a recording writes now, and `format_version` does not move (§14).

    `t_s` restarts at 0 in every lap file and `date_utc` plus the summed lap times drifts by hours, so
    without this field nothing on disk says when a lap ended and G45 has no clock for a new drive.
    """
    from core.session import meta_from_dict, meta_to_dict

    folder = write_session(tmp_path, RING, laps=3, hz=20.0)
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    assert meta["format_version"] == 1, "the new field moved `format_version`, which §14 forbids"
    moments = [entry.get("ended_utc") for entry in meta["laps"]]
    assert len(moments) == 3 and all(moments), f"a lap carries no end clock: {moments}"
    stamps = [datetime.fromisoformat(str(moment).replace("Z", "+00:00")) for moment in moments]
    assert stamps == sorted(stamps), "the recorded clocks do not advance with the laps"
    # a live recording's laps are written within milliseconds of each other by the fixture, so this
    # folder's clock is honestly *not* a sequence — and the rule says so rather than trusting it
    clock = lap_clock(folder, meta["laps"])
    assert clock["usable"] is False and "copy time" in clock["why"], clock["why"]
    # the field survives a round trip through the contract, and a lap without it is unchanged
    payload = meta_to_dict(meta_from_dict(meta))
    assert [entry.get("ended_utc") for entry in payload["laps"]] == moments
    old = dict(meta, laps=[{key: value for key, value in entry.items() if key != "ended_utc"}
                           for entry in meta["laps"]])
    assert all("ended_utc" not in entry
               for entry in meta_to_dict(meta_from_dict(old))["laps"]), \
        "a drive recorded before the field existed gained one out of nowhere"


def test_a_lap_summary_without_the_field_is_the_lap_it_was() -> None:
    """Additive means additive: `LapSummary()` as every older caller builds it still works."""
    lap = LapSummary(number=1, time_s=100.0, sector_times_s=[], valid=True, type="timed")
    assert lap.ended_utc is None
    assert lap.number == 1 and lap.reason is None


def test_a_deleted_lap_file_leaves_the_others_on_their_clock(tmp_path) -> None:
    """A lap whose file the driver deleted has no clock; the rest are still a sequence.

    The driver deletes laps (`real_drives.pinned` exists because of it), and a missing file must not
    turn every remaining lap into "no clock" — nor make the folder look like a copy.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    native, twin, folders = _pair(base, native={"stamp": "file"}, twin={"stamp": "file"})
    (native / "laps" / "lap_014.csv").unlink()
    meta = json.loads((native / "session.json").read_text(encoding="utf-8"))
    meta["laps"] = [entry for entry in meta["laps"] if entry["number"] != 14]
    (native / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    _clear()
    clock = sessions.summary(native)["lap_clock"]
    assert clock["usable"] is True, clock["why"]
    assert [row["number"] for row in clock["laps"]] == [13, 15, 16]
    assert [row["time_s"] for row in clock["laps"]] == pytest.approx([498.179, 460.548, 462.667])
    # and the pairing still happens on the three laps that are left: laps 13/3, 15/5, 16/6 end
    # together and agree, which is `DRIVE_LAPS` of them
    answer = pb.drive_pair(native, twin, folders=folders)
    assert answer.paired, answer.reason
    assert answer.laps == ((13, 3), (15, 5), (16, 6))
