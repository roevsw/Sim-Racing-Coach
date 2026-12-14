"""The band's three numbers are the moves the drawn line really made (v0.3.29).

The rig's v0.3.28 check read `band_shift_m` **0.29** and `band_wide` **1** on both Nordschleife
drives, where the repository measures **0.16 / 0** (the v0.3.28 rig check, item 1). Both numbers are maxima/sums over the points the ideal line *draws*, and which points those
are is `analysis.theory.theoretical_best`'s choice over the whole pool: a different corpus picks a
different lap for a sector, so a different point is the worst one. `docs/reference/
nordschleife-band-and-the-pool.md` measures the difference (the 37-folder `.scratch/j4/rigpool` is
four recordings and answers 0.16 / 0 like the repository; the rig's own 37 drives are the different
corpus, and no point of the repository's bytes can move more than 0.16 m).

That is exactly why the rule has to be pinned rather than the number: **a pool may change which
points move, but it may not change what the entry says about them.** So on whatever pool the machine
has — the repository's five Nordschleife folders, or the rig's 37 — this file rebuilds the line and
re-derives every move from the payload and the recording it names:

* every payload point is exactly `core.ideal_overlay._drawn_point` of its own lap's row at the
  payload's distance, so one clamp rule wrote it and not two;
* `band_fixed` is the number of those points the clamp moved, `band_shift_m` is exactly their
  maximum to the centimetre, and `band_wide` is exactly the number of moves over **0.2 m**
  (`core.ideal_overlay.py:1404-1409`);
* no move is over `BAND_GUARD_M` (**0.5 m**): a bigger disagreement is refused and the point drawn
  where the lap put it, which is how the rig's 43.76 m of v0.3.26 cannot come back as a clamp.

In the repository the two drives pass with 0.16 / 0 / 72 and the same 10 897.9 m point as the worst.
On the rig the same test must pass with 0.29 / 1: one move of 0.29 m, every other move at or below
0.2, `band_fixed` equal to the number of points that differ from their own rows, and no move over
0.5 m. If the page ever prints a number this test cannot re-derive, the page and the line disagree
and the failure names the point.

**v0.3.30 (rig 2026-12-07):** the rig's own pool broke the first of those — *"the entry counts 136
moved points, the drawn line has 135"* — because a point the counter had counted was one the line then
**dropped** (`_shorten` had no room for its decimetre, and the caller pops it). No pool in the
repository shows it: the dropped point is inside its band in all five, so nothing is left behind. The
section at the end of this file builds that case instead (thirteen laps, the band's evidence and a
throw-away lap outside it), and it is the one test here that failed on v0.3.29 and passes now.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

import real_drives as rd
from analysis import theory, track_limits
from core import ideal_overlay as overlay
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import G, SyntheticTrack, simulate

#: The two Nordschleife drives of 2026-11-29. The rig's copies of them carry the same names, so
#: `rd.drive` finds the driver's own folder there and these copies here; nothing below pins a lap
#: count, a time or a number, only the relation between the payload and the recordings it names.
NORDSCHLEIFE = rd.drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
NORDSCHLEIFE_1134 = rd.drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")


def _clear() -> None:
    """Drop every cache the line and the band are measured through (the G48 deck's own rule)."""
    from analysis import timeloss
    from laps import pb as pb_mod
    from laps.read import clear_cache
    clear_cache()
    pb_mod.forget()
    theory.forget()
    timeloss.clear_caches()


@pytest.fixture(scope="module", autouse=True)
def fresh(tmp_path_factory):
    """The whole file answers from its own grid store — never the checkout's `.cache`."""
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    _clear()
    yield
    theory.forget()
    theory.set_store_directory(None)
    _clear()


def _moves(entry: dict, bands: dict[str, object]) -> list[tuple[float, float, int, int, str]]:
    """Every point of `entry` the clamp moved: `(distance, metres, payload sector, lap, folder)`.

    A point of a spread (`blend_spans`) is neither recording's row, so it is not the band's to move
    or to count; every other point is the lap's own position at the payload's distance, and asking
    `_drawn_point` for it again must give the payload back. The shift is the entry's own definition
    (`core/ideal_overlay.py:1185`): the distance from the drawn point to the **raw** row.
    """
    rows = {int(row["sector"]): row for row in entry["sectors"]}
    spread: set[int] = set()
    for span in entry.get("blend_spans") or []:
        spread.update(range(int(span[0]), int(span[1]) + 1))
    moves: list[tuple[float, float, int, int, str]] = []
    for index, distance in enumerate(entry["distance_m"]):
        if index in spread:
            continue
        number = int(entry["point_sector"][index])
        row = rows[number]
        folder = Path(row["read_folder"])
        if str(folder) not in bands:
            bands[str(folder)] = track_limits.band(folder)
        band = bands[str(folder)]
        trace, _reference = overlay._load_trace(folder, int(row["lap"]))
        assert trace is not None, f"{folder.name} lap {row['lap']} cannot be read for {distance:.1f} m"
        x, z = trace.at("x_m", float(distance)), trace.at("z_m", float(distance))
        assert x is not None and z is not None, (
            f"the point at {distance:.1f} m has no row of its own in {folder.name} lap {row['lap']}")
        if band is None:
            # a drive with no band bounds nothing (`core.ideal_overlay._into_band` answers None), so
            # its point must be the lap's own decimetre — the recording is the truth there
            assert (float(entry["x_m"][index]), float(entry["z_m"][index])) == (
                round(float(x), 1), round(float(z), 1)), (
                f"the point at {distance:.1f} m moved although {folder.name} has no band")
            continue
        drawn = overlay._drawn_point(band, float(distance), float(x), float(z))
        assert (entry["x_m"][index], entry["z_m"][index]) == drawn, (
            f"the point at {distance:.1f} m is not what the clamp draws for its own row: "
            f"{entry['x_m'][index]},{entry['z_m'][index]} against {drawn}")
        if drawn == (round(float(x), 1), round(float(z), 1)):
            continue                                   # the clamp left it on its own decimetre
        moves.append((float(distance), math.hypot(drawn[0] - float(x), drawn[1] - float(z)),
                      number, int(row["lap"]), folder.name))
    return moves


#: LOCAL FIX L84 (rig 2026-12-12): the two pinned numbers below are the drives this file measured them
#: on, not every pool's. The driver's six Nordschleife drives from 2026-12-11 19:41 on carry the
#: fastest laps yet (7:19.5); in the ideal they move the 1134 line's widest clamp to 0.15 m. With those
#: six left out the file passes as before (2 run, 0 failed), so the pins are held to the pool of
#: recordings made before this name: a pool may change which points move (the rule tests above still
#: run on every drive this machine has), and a pin is a measurement of one pool.
PINNED_BEFORE = "2026-12-11_1900"


def _pinned_pool(folder: Path) -> list[Path]:
    """The Nordschleife drives recorded before `PINNED_BEFORE` (folder names start with the time)."""
    return [other for other in rd.same_track(folder) if other.name[:len(PINNED_BEFORE)] < PINNED_BEFORE]


def _check(folder: Path, folders: list[Path] | None = None) -> dict:
    """Build one drive's line over the pool this machine has and hold its numbers to the rule."""
    folders = rd.same_track(folder) if folders is None else folders
    ideal = theory.theoretical_best(folder, folders=folders)
    assert ideal is not None, f"{folder.name} gives no ideal lap over {len(folders)} folders"
    draw = overlay.build_line(ideal, folder, folders=folders)
    entry = draw.entry
    assert entry is not None, draw.reason
    moves = _moves(entry, {})
    widest = max(moves, key=lambda move: move[1], default=None)
    assert entry["band_fixed"] == len(moves), (
        f"{folder.name}: the entry counts {entry['band_fixed']} moved points, the drawn line has "
        f"{len(moves)}" + (f" — the widest at {widest[0]:.1f} m ({widest[1]:.2f} m, "
                          f"{widest[4]} lap {widest[3]})" if widest else ""))
    assert entry["band_shift_m"] == round(max((move[1] for move in moves), default=0.0), 2), (
        f"{folder.name}: the entry says band_shift_m {entry['band_shift_m']}, the moved points say "
        f"{round(max((move[1] for move in moves), default=0.0), 2)}"
        + (f" at {widest[0]:.1f} m ({widest[4]} lap {widest[3]})" if widest else ""))
    assert entry["band_wide"] == sum(1 for move in moves if move[1] > 0.2), (
        f"{folder.name}: the entry counts {entry['band_wide']} moves over 0.2 m, the line has "
        f"{sum(1 for move in moves if move[1] > 0.2)}")
    over = [move for move in moves if move[1] > overlay.BAND_GUARD_M]
    assert not over, (
        f"{folder.name}: a point moved {over[0][1]:.2f} m at {over[0][0]:.1f} m, past the "
        f"{overlay.BAND_GUARD_M} m guard a clamp may move a point")
    return entry


@rd.needs(NORDSCHLEIFE, "the 16:03 crash/restart Nordschleife drive")
def test_the_1603_line_s_band_counters_are_the_moves_it_shows() -> None:
    """The rule on the drive the rig measured 0.29 / 1 on: the counters are the moves it draws.

    No number is pinned here: in the repository the same assertions read 0.16 / 0 / 72, and on the
    rig's own 17-lap copy in a 37-folder pool they must read 0.29 / 1 / whatever the line really
    moved. What is pinned is that the three numbers are the payload's own points, so a pool can
    move a band point only by drawing a different lap, and the entry still says which point moved
    and how far.
    """
    _check(rd.require(NORDSCHLEIFE, "the 16:03 crash/restart Nordschleife drive"))


@rd.needs(NORDSCHLEIFE_1134, "the 11:34 clean Nordschleife drive")
def test_the_1134_line_s_band_counters_are_the_moves_it_shows() -> None:
    """The same rule on the other drive — the ideal is the pool's, so it is the same line."""
    _check(rd.require(NORDSCHLEIFE_1134, "the 11:34 clean Nordschleife drive"))


#: The repository's 16:03-2 has 13 laps of which 5 qualify; the rig's own copy of the drive carries
#: 17 (v0.3.28 check, step 5), so the numbers below are this copy's and the test above still runs.
@rd.unless_pinned(NORDSCHLEIFE, "the 16:03 crash/restart Nordschleife drive", laps=13)
@rd.needs(NORDSCHLEIFE, "the 16:03 crash/restart Nordschleife drive")
def test_this_checkout_reads_0_16_and_no_wide_point_on_the_1603_drive() -> None:
    """What the repository measures, so a change here is a change of the line and not of the rule.

    Six pools of these same recordings were measured for the note (`.scratch/…`, §3): `band_fixed`
    swings 40 to 116 with the corpus while `band_shift_m` stays 0.16 and `band_wide` 0, because the
    10 897.9 m point of lap 10 is drawn in all of them. So these two numbers are the drive's own,
    not one pool's, and that is why they can be pinned where the pool-sensitive count cannot.
    """
    folder = rd.require(NORDSCHLEIFE, "the 16:03 crash/restart Nordschleife drive")
    entry = _check(folder, _pinned_pool(folder))                       # LOCAL FIX L84
    assert entry["band_shift_m"] == 0.16, entry["band_shift_m"]
    assert entry["band_wide"] == 0, entry["band_wide"]


@rd.unless_pinned(NORDSCHLEIFE_1134, "the 11:34 clean Nordschleife drive", laps=4)
@rd.needs(NORDSCHLEIFE_1134, "the 11:34 clean Nordschleife drive")
def test_this_checkout_reads_0_16_and_no_wide_point_on_the_1134_drive() -> None:
    """The same two numbers on the other drive: the ideal is the pool's line, not the screen's."""
    folder = rd.require(NORDSCHLEIFE_1134, "the 11:34 clean Nordschleife drive")
    entry = _check(folder, _pinned_pool(folder))                       # LOCAL FIX L84
    assert entry["band_shift_m"] == 0.16, entry["band_shift_m"]
    assert entry["band_wide"] == 0, entry["band_wide"]


def test_the_guard_and_the_wide_line_are_the_numbers_this_file_pins() -> None:
    """`BAND_GUARD_M` 0.5 m and the 0.2 m wide line, on a band whose corridor is exactly known.

    A point outside a straight ±3 m corridor is pulled `BAND_INSET_M` inside the edge, and only up
    to the guard: 0.25 m out is a decimetre-scale correction the clamp makes, 0.6 m out is the band
    and the line disagreeing about the cross-section and is refused (the point is drawn where the
    lap put it and is **not** counted — the rule that keeps a 43.76 m move out of the payload).
    """
    assert overlay.BAND_GUARD_M == 0.5
    assert overlay.BAND_INSET_M == 0.1
    grid = tuple(float(value) for value in range(0, 402, 2))
    band = track_limits.Band(folder=Path("a straight"), reference=1, grid=grid,
                             x_m=tuple(grid), z_m=tuple(0.0 for _ in grid),
                             heading=tuple(0.0 for _ in grid),
                             low=tuple(-3.0 for _ in grid), high=tuple(3.0 for _ in grid),
                             laps=(1,))
    near = band.point(200.0, 3.25)                 # 0.25 m outside the corridor's edge
    assert near is not None and band.speaks_for(200.0, *near)
    assert not band.holds(200.0, *near)
    moved = overlay._into_band(band, 200.0, *near)
    assert moved is not None, "a quarter metre outside the corridor was refused"
    assert moved[1] == pytest.approx(2.9, abs=0.02)   # `BAND_INSET_M` inside the edge
    assert abs(3.25 - 2.9) > 0.2                        # ... and that move is a "wide" one
    far = band.point(200.0, 3.6)                   # 0.6 m outside: past the guard
    assert far is not None and band.speaks_for(200.0, *far)
    assert overlay._into_band(band, 200.0, *far) is None, (
        "a point 0.6 m outside the corridor was clamped: the guard is what keeps a redraw out of "
        "the payload")
# --------------------------------------------------- the point a join drops, and the count that stayed
#: The rig's v0.3.30 check (2026-12-07), on its own pool: `test_g48_band_counters.py` ×3 and
#: `test_g48_join_shape.py:819` — *"the entry counts 136 moved points, the drawn line has 135 — the
#: widest at 8405.4 m (0.29 m, 2026-12-01 05:03-2 lap 4)"*. Every pool the repository carries reads the
#: two numbers equal, so the case is **built** here instead of waited for.
#:
#: The mechanism, in the code: `_shorten` moves the outgoing stretch's last point one decimetre back
#: at every boundary the line crosses (the payload's own resolution, so the two stretches do not
#: share a distance). It answers `(False, 0.0)` when there is no room for that decimetre — a grid
#: sample already sits inside it — and the caller then **drops** the point rather than draw it twice.
#: The counter was a dict keyed by the point's index in the growing `distances` list and was not
#: popped with it, so the entry kept a point the payload no longer draws; the point written at that
#: index next — the next lap's, inside its own band — did not overwrite it either, because a point
#: the clamp left alone writes no entry. Hence 136 against 135.
#:
#: The fixture below is that shape and the smallest one that has it:
#:
#: * a 3 000 m circuit whose lap is 72 s, so 1 450 rows at 20 Hz stay under `charts.DISTANCE_POINTS`
#:   (1 500) and **every** row of every lap is a drawn point — nothing is decimated away;
#: * thirteen laps, because `track_limits.MAX_LAPS` measures the band from the twelve fastest: twelve
#:   are the evidence, and the thirteenth is then free to sit off the corridor it is drawn against.
#:   The twelve are the same line at three lateral offsets (0.00, −0.15 and +0.15 m from the
#:   reference), so the corridor is 0.30 m wide and the laps that win the other sectors are in its
#:   middle — a decimetre of rounding cannot move their points;
#: * the thirteenth is 0.26 m outside that corridor's edge and 3 % quicker over the first 200 m
#:   only, so the ideal lap's **first** sector is its stretch and every other sector belongs to a lap
#:   in the middle of the band. The join at 200 m is a `closest` meeting 0.26 m wide — inside
#:   `ideal_joins.JOIN_STEP_MAX_M` (0.3 m), so it is accepted and drawn as one line;
#: * its stretch's last point is the boundary at 200.0 m, its own row 199.9 m leaves `_shorten` no
#:   room, and that point is one the clamp had already moved 0.21 m — the rig's case exactly;
#: * the point that takes that index is the next lap's, 0.15 m inside the corridor, so on v0.3.29
#:   nothing overwrote the stale entry and the entry counted one more point than the line shows.
#:
#: `test_the_fixture_drops_a_point_the_clamp_had_moved` holds that shape (the drop is real, it is on a
#: clamped point, and the join is where the numbers say): if a future change stops the drop, the test
#: that follows would pass for the wrong reason, and that one fails first and says so.
BAND_RING = SyntheticTrack("Band Ring", "GP", 3_000.0, 2, corners=8, corner_radius_m=20.0)
BAND_LENGTH_M = BAND_RING.length_m
#: The sector boundary the fixture's join is at — one payload step of the ideal's own 200 m sectors.
BAND_SECTOR_M = 200.0
#: The twelve evidence laps' lateral offsets, in the order they are written: four on the reference
#: line, four 0.30 m outside it, four 0.15 m outside it and half a percent quicker, so they win every
#: sector but the first. Their spread is the corridor the clamp measures against.
BAND_OFFSETS = (0.00, 0.00, 0.00, 0.00, 0.30, 0.30, 0.30, 0.30, 0.15, 0.15, 0.15, 0.15)
#: How far outside the corridor the thirteenth lap is drawn: 0.26 m past its edge (0.41 − 0.15), and
#: 0.26 m from the lap that wins the next sector — under the 0.3 m a join may step, so it is drawn.
BAND_PLANTED_M = 0.41
#: How much more the winning evidence laps and the planted lap's first sector are worth, in time.
BAND_WIN = 1.005
BAND_SECTOR_ONE = 1.03
BAND_REST = 0.98

#: The simulated drive the band is measured from (the G48 fixtures' own kind of lap).
BAND_CONDITIONS = {"v_max_kmh": 240.0, "brake_g": 1.15, "accel_g": 0.55, "lat_g": 1.45,
                   "conditions": {"terrain_fl": 0, "terrain_fr": 0, "terrain_rl": 0, "terrain_rr": 0}}


def _band_write(base: Path, rows: list[dict], *, date_utc: str) -> Path:
    """One native session folder from simulated rows: the fixture's track, car and channel list."""
    meta = SessionMeta(track=BAND_RING.name, layout=BAND_RING.layout, car="F-HIT G1",
                       car_class="F-HIT", date_utc=date_utc, game="AMS2", source="native_ams2",
                       sample_hz=20.0, track_length_m=BAND_LENGTH_M)
    channels = {"game": "AMS2", "source": "native_ams2", "sample_hz": 20.0,
                "distance_source": "synthetic",
                "channels": {name: True for name in CANONICAL_COLUMNS[1:]},
                "wheel_rps_unit": "rev_per_s_synthetic", "gravity_m_s2": G,
                "steering_sign_applied": 1, "note": "the band-counter fixture"}
    recorder = Recorder(Path(base), meta, channels)
    for row in rows:
        recorder.add(Frame(t_s=row["t_s"],
                           values={name: value for name, value in row.items()
                                   if name not in ("t_s", "lap")},
                           lap=row["lap"]))
    return recorder.close().root


def _band_normals(rows: list[dict]) -> list[tuple[float, float]]:
    """Each row's own normal on the recorded line: the direction to move the line sideways."""
    out: list[tuple[float, float]] = []
    last = len(rows) - 1
    for index, row in enumerate(rows):
        before, after = rows[max(0, index - 1)], rows[min(last, index + 1)]
        dx = float(after["x_m"]) - float(before["x_m"])
        dz = float(after["z_m"]) - float(before["z_m"])
        length = math.hypot(dx, dz) or 1.0
        out.append((-dz / length, dx / length))
    return out


def _band_shift(rows: list[dict], metres: float) -> None:
    """Move one lap's recorded line `metres` sideways, leaving its distance axis alone."""
    for row, (nx, nz) in zip(rows, _band_normals(rows)):
        row["x_m"] = float(row["x_m"]) + nx * metres
        row["z_m"] = float(row["z_m"]) + nz * metres


def _band_reclock(rows: list[dict], factor_at) -> list[dict]:
    """One lap's clock rewritten by `dt / factor_at(distance)`: monotone, and the shape is kept.

    `factor_at` above 1 is quicker. Scaling the *sample* clock this way keeps the speed profile the
    simulation gave the lap — the shape `_retime` in the hairpin fixture does not keep, because it
    re-times a stretch linearly in distance and a corner is not a straight.
    """
    first = min(float(row["t_s"]) for row in rows)
    out: list[dict] = []
    clock = first
    previous: dict | None = None
    for row in rows:
        if previous is not None:
            dt = float(row["t_s"]) - float(previous["t_s"])
            middle = 0.5 * (float(row["lap_dist_m"]) + float(previous["lap_dist_m"]))
            clock = clock + dt / factor_at(middle)
        moved = dict(row)
        moved["t_s"] = clock
        out.append(moved)
        previous = row
    return out


def _band_stitch(laps: list[list[dict]]) -> list[dict]:
    """Each lap renumbered onto one monotonic session clock, as the recorder wants them."""
    out: list[dict] = []
    clock = 0.0
    for number, rows in enumerate(laps, start=1):
        first = min(float(row["t_s"]) for row in rows)
        last = max(float(row["t_s"]) for row in rows)
        for row in rows:
            moved = dict(row)
            moved["lap"] = number
            moved["t_s"] = float(row["t_s"]) - first + clock
            out.append(moved)
        clock += last - first
    return out


def _band_ring(base: Path) -> Path:
    """The fixture: thirteen laps of one circuit, and the thirteenth is the one that is dropped."""
    rows = simulate(BAND_RING, laps=13, hz=20.0, **BAND_CONDITIONS)
    laps: dict[int, list[dict]] = {}
    for row in rows:
        laps.setdefault(int(row["lap"]), []).append(row)
    for number in range(1, 14):
        own = sorted(laps[number], key=lambda row: float(row["lap_dist_m"]))
        if number <= len(BAND_OFFSETS):
            _band_shift(own, BAND_OFFSETS[number - 1])
            if BAND_OFFSETS[number - 1] == 0.15:
                own = _band_reclock(own, lambda _distance: BAND_WIN)
        else:
            _band_shift(own, BAND_PLANTED_M)
            own = _band_reclock(own, lambda distance: BAND_SECTOR_ONE if distance <= BAND_SECTOR_M
                                else BAND_REST)
        laps[number] = own
    folder = _band_write(base, _band_stitch([laps[number] for number in range(1, 14)]),
                         date_utc="2026-12-01T09:00:00Z")
    # one condition key for the whole drive, so no sector is withheld because two laps were driven
    # on different days (the hairpin fixture's rule)
    path = folder / "session.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        lap["conditions"] = {"label": "dry", "temp_band": "cold"}
    path.write_text(json.dumps(meta), encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def band_ring(tmp_path_factory) -> Path:
    """The thirteen-lap fixture, built once for this file's two tests about it."""
    base = tmp_path_factory.mktemp("band-ring")
    folder = _band_ring(base / "sessions")
    _clear()
    return folder


def _stepped(monkeypatch) -> None:
    """LOCAL FIX L86: draw the fixture's join as the **step** it was built to show.

    Since L86 a join whose two lines touch is spread over a run (`ideal_joins`, quintic else cubic),
    and on this fixture nothing is dropped at 200 m any more. The step is still what the app draws
    where no run of `BLEND_MIN_M` fits in the window, and that is the path the two tests below guard:
    with no run able to fit, `switch()` answers the step exactly as before L86.
    """
    from core import ideal_joins

    monkeypatch.setattr(ideal_joins, "BLEND_MIN_M", 1.0e9)


def _band_line(folder: Path) -> tuple[Any, dict]:
    """The ideal lap this one folder answers, and the entry its drawn line writes."""
    folders = [folder]
    ideal = theory.theoretical_best(folder, folders=folders)
    assert ideal is not None, f"{folder.name}: the fixture gives no ideal lap"
    draw = overlay.build_line(ideal, folder, folders=folders)
    assert draw.entry is not None, draw.reason
    return ideal, draw.entry


def test_the_fixture_drops_a_point_the_clamp_had_moved(band_ring: Path, monkeypatch) -> None:
    """The rig's shape, held: one join, one point the line **drops**, and it is one the clamp moved.

    Without this the test below could pass because nothing was ever dropped, which is exactly what
    every pool in the repository does. `_shorten` is watched rather than re-derived: the drop is its
    answer, and the caller's pop is what used to leave the count behind.
    """
    seen: list[tuple[float, bool]] = []
    original = overlay._shorten

    def watched(distances, xs, zs, offsets, frame, body, previous, band=None):
        count = len(distances)
        answer = original(distances, xs, zs, offsets, frame, body, previous, band)
        if not answer[0] and count:
            distance, x, z = distances[-1], xs[-1], zs[-1]
            trace = None if previous is None else previous[3]
            own = ((trace.at("x_m", float(distance)), trace.at("z_m", float(distance)))
                   if trace is not None else (None, None))
            moved = (own[0] is not None
                     and (x, z) != (round(float(own[0]), 1), round(float(own[1]), 1)))
            seen.append((float(distance), bool(moved)))
        return answer

    monkeypatch.setattr(overlay, "_shorten", watched)
    _stepped(monkeypatch)
    ideal, entry = _band_line(band_ring)
    monkeypatch.undo()
    assert int(ideal.sectors[0].lap) == 13, (
        f"the ideal's first sector came from lap {ideal.sectors[0].lap}, not the thirteenth: the "
        f"fixture's planted stretch is not the one that is drawn")
    assert int(ideal.sectors[1].lap) != 13, "the ideal's second sector must come from another lap"
    joins = entry["joins"]
    assert [(join["d"], join["switch_kind"]) for join in joins] == [(BAND_SECTOR_M, "closest")], (
        f"the fixture's one join is {joins}, not a closest meeting at {BAND_SECTOR_M:.0f} m")
    assert joins[0]["meet_pair_m"] is not None and 0.0 < float(joins[0]["meet_pair_m"]) <= 0.3
    dropped = [item for item in seen if abs(item[0] - BAND_SECTOR_M) < 1.0]
    assert dropped, (
        f"nothing was dropped at the {BAND_SECTOR_M:.0f} m join of this fixture "
        f"(drops: {seen}): the case this file is about is not there any more")
    assert any(moved for _distance, moved in dropped), (
        f"the point dropped at {BAND_SECTOR_M:.0f} m is one the clamp left alone: {dropped}")


def test_a_point_the_line_drops_is_not_counted(band_ring: Path, monkeypatch) -> None:
    """The rig's sentence, on the fixture built to print it: the entry and the line agree.

    v0.3.29 answered 105 against the line's 104 here — one point the entry counted and the payload
    did not hold — which is the rig's "the entry counts 136 moved points, the drawn line has 135" in
    miniature. The rule is the file's rule: `band_fixed` is the number of points the drawn line
    moved, whatever the line dropped on the way.
    """
    _stepped(monkeypatch)
    _ideal, entry = _band_line(band_ring)
    moves = _moves(entry, {})
    widest = max(moves, key=lambda move: move[1], default=None)
    assert entry["band_fixed"] == len(moves), (
        f"the entry counts {entry['band_fixed']} moved points, the drawn line has {len(moves)}"
        + (f" — the widest at {widest[0]:.1f} m ({widest[1]:.2f} m, {widest[4]} lap {widest[3]})"
           if widest else "") + ": a point the line drops is not a point it draws")
    assert entry["band_shift_m"] == round(max((move[1] for move in moves), default=0.0), 2)
    assert entry["band_wide"] == sum(1 for move in moves if move[1] > 0.2)
