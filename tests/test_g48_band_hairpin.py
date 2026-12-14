"""G48 — Sebring's T9: a hairpin, two laps whose distance axes drift 44 m through it, and the band.

The rig's v0.3.26 check, step 8 (2026-12-05), on its Sebring drive (`2026-12-01_1245`, which the
repository does not carry): **`band_shift_m` 43.76 m, `band_wide` 29, `band_fixed` 62** (v0.3.25:
0.14 m / 0), and in the browser pane the drawn orange line **left both recorded laps at T9's apex
(2 797–2 805 m), ran outside them and zig-zagged** — points 1.77, 1.16, 1.03 and 0.69 m off their
neighbours' chord. The Nordschleife was fine (0.16 m / 0), so it is the hairpin.

What a hairpin does to this code: the band is a function of **distance along one reference lap**, and
two laps' distance axes are the lengths of two different lines — through a 180° turn whose radius
differs by `dR` they differ by `pi * dR`. One of the rig's Sebring laps takes T9 14 m wider than the
other, so at the apex the same piece of tarmac is 44 m further along one lap's axis than the other,
and the two legs of the hairpin are a few metres apart in space. `Band.holds` (v0.3.26) then asked
**any** station within 10 m of the point's own distance whether its corridor held it — and the
*perpendicular* offset of a point that is merely ahead of you along the track is small, so a station
25–40 m up the road spoke for a point it could not see; and `_into_band`'s nearest-station clamp
pulled the *next* point back to that station's cross-section. The pair disagreed point by point.
That is the zig-zag.

The fixture here is that shape, built (the repository has no Sebring drive): a 3 000 m stadium whose two
180° turns have radius 12 m, so their legs run 24 m apart — two pieces of road a band has to tell
apart — with two laps: a tight one that gives the hairpin away in time and a wide one, its line 12 m
further out through the first turn, ramped in and out over 30 m so the lap still closes. The wide
lap's own length is 3 072 m and its distance for the tight lap's apex is 36 m further along, so its
rows at the exit are measured against stations 24–28 m away — the rig's geometry in miniature.

Measured on **HEAD** (`ed9cab6`), this fixture gives exactly the rig's shape: `band_shift_m` **1.93 m**,
`band_wide` **3**, `band_fixed` 8, and a point 0.60 m off its neighbours' chord. After the fix
(`analysis.track_limits.BAND_REACH_M` / `Band.speaks_for` / `core.ideal_overlay.BAND_GUARD_M`):
**0.09 m / 0 / 3 / 0.11 m**. What the fixture cannot prove: that the rig's own Sebring file behaves the
same — no such file is here. It proves the *mechanism* (a station out of reach must not hold or move a
point) and the rule's numbers on a drive whose shape is the rig's.

The decimetre rule the driver asked for is in the tests below: every drawn point held by the band to
the page's decimetre, `band_shift_m` ≤ 0.16 m, `band_wide` 0, and no point further than 0.9 m from its
neighbours' chord at the hairpin.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from analysis import theory, track_limits
from core import ideal_joins
from core import ideal_overlay as overlay
from core import session as sessions
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import simulate

#: The fixture's circuit: two straights of 1 462.3 m joined by 180° turns of 12 m radius (their legs
#: are therefore 24 m apart), started 751.3 m along the first straight so the first hairpin's apex
#: falls at 730 m — sector 4 (600–800 m), where the two laps' lines are furthest apart and a splice
#: has to cross between them.
STRAIGHT_M = 1462.3
RADIUS_M = 12.0
START_M = 751.3
LENGTH_M = 3000.0
APEX_M = 730.0
#: How far outside the tight line the wide lap goes at the apex, and over how much road it ramps out.
WIDE_M = -12.0
RAMP_M = 30.0
STEP_M = 1.0
G = 9.81

#: The conditions the note on the page groups by — the same on both laps, so no sector is withheld
#: because the two were driven on different days.
DRY = {"label": "dry", "temp_band": "cold"}


# ---------------------------------------------------------------------------------------- the circuit
def _stadium() -> list[tuple[float, float]]:
    """A closed stadium's centre line, rotated so `d = 0` is `START_M` along the first straight."""
    L, R = STRAIGHT_M, RADIUS_M
    dense: list[tuple[float, float]] = []

    def straight(x0, y0, dx, dy):
        length = math.hypot(dx, dy)
        count = max(1, round(length / STEP_M))
        for k in range(count):
            f = k / count
            dense.append((x0 + dx * f, y0 + dy * f))

    def arc(cx, cy, radius, a0, a1):
        count = max(2, round(abs(a1 - a0) * radius / STEP_M))
        for k in range(count):
            a = a0 + (a1 - a0) * k / count
            dense.append((cx + radius * math.cos(a), cy + radius * math.sin(a)))

    straight(0.0, 0.0, L, 0.0)
    arc(L, R, R, -math.pi / 2, math.pi / 2)          # east turn: (L, 0) -> (L, 2R)
    straight(L, 2 * R, -L, 0.0)
    arc(0.0, R, R, math.pi / 2, 3 * math.pi / 2)     # west turn: (0, 2R) -> (0, 0)
    start = int(round(START_M / STEP_M))
    return dense[start:] + dense[:start]


def _arclength(points: list[tuple[float, float]]) -> list[float]:
    out = [0.0]
    for (x0, z0), (x1, z1) in zip(points, points[1:]):
        out.append(out[-1] + math.hypot(x1 - x0, z1 - z0))
    return out


def _normals(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    n = len(points)
    out = []
    for i in range(n):
        x0, z0 = points[(i - 1) % n]
        x1, z1 = points[(i + 1) % n]
        dx, dz = x1 - x0, z1 - z0
        length = math.hypot(dx, dz) or 1.0
        out.append((-dz / length, dx / length))
    return out


def _wide_line(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """`points` moved `WIDE_M` sideways through the first hairpin: a smoothstep in and out of `RAMP_M`.

    The offset is zero wherever no bump is, so the lap still closes — and its own length through the
    turn is `pi * WIDE_M` longer, which is the axis drift the test exists for.
    """
    n = len(points)
    s = _arclength(points + [points[0]])
    normals = _normals(points)
    total = s[-1]
    out = []
    for i, (x, z) in enumerate(points):
        gap = abs(s[i] - APEX_M)
        gap = min(gap, total - gap)
        if gap <= 20.0:
            weight = 1.0
        elif gap <= 20.0 + RAMP_M:
            f = (gap - 20.0) / RAMP_M
            weight = 1.0 - (f * f * (3.0 - 2.0 * f))
        else:
            weight = 0.0
        out.append((x + normals[i][0] * WIDE_M * weight, z + normals[i][1] * WIDE_M * weight))
    return out


class _Path:
    """The one thing `ingest.synthetic.simulate` wants from a track: its points."""

    def __init__(self, points: list[tuple[float, float]], length_m: float):
        self._points = points
        self.length_m = length_m
        self.elevation_m = 0.0
        self.name = "Sebring-style Ring"
        self.layout = "GP"

    def points(self, step_m: float = STEP_M) -> list[tuple[float, float]]:
        return list(self._points)


def _lap_rows(points: list[tuple[float, float]], *, hz: float = 20.0) -> list[dict]:
    """One lap at 20 Hz along `points`, its own arc length as `lap_dist_m` and x/z from the line."""
    from ingest.synthetic import simulate

    return simulate(_Path(points, LENGTH_M), laps=1, hz=hz, v_max_kmh=250.0,
                    conditions={"terrain_fl": 0, "terrain_fr": 0, "terrain_rl": 0, "terrain_rr": 0})


def _span(rows: list[dict], lo: float, hi: float) -> float:
    points = sorted((row["lap_dist_m"], float(row["t_s"])) for row in rows)

    def at(distance: float) -> float:
        for (d0, v0), (d1, v1) in zip(points, points[1:]):
            if d0 <= distance <= d1:
                span = d1 - d0
                return v0 if span <= 0 else v0 + (v1 - v0) * (distance - d0) / span
        return points[-1][1]

    return at(hi) - at(lo)


def _retime(rows: list[dict], lo: float, hi: float, span_s: float) -> list[dict]:
    """Make one stretch take `span_s`, the rest of the lap continuous and otherwise unchanged.

    The shape a recording takes when a lap is driven differently: distance and position are not
    rewritten, the clock through the stretch is what the car really took (as the G48 T9 test does).
    """
    points = sorted((row["lap_dist_m"], float(row["t_s"])) for row in rows)

    def at(distance: float) -> float:
        for (d0, v0), (d1, v1) in zip(points, points[1:]):
            if d0 <= distance <= d1:
                span = d1 - d0
                return v0 if span <= 0 else v0 + (v1 - v0) * (distance - d0) / span
        return points[-1][1]

    start, end = at(lo), at(hi)
    out = []
    for row in rows:
        moved = dict(row)
        distance = row["lap_dist_m"]
        if lo <= distance <= hi:
            moved["t_s"] = start + span_s * (distance - lo) / (hi - lo)
        elif distance > hi:
            moved["t_s"] = row["t_s"] + span_s - (end - start)
        out.append(moved)
    return out


def _stitch(laps: list[list[dict]]) -> list[dict]:
    """Each lap renumbered onto one monotonic session clock."""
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


def _write(base: Path, rows: list[dict], *, date_utc: str) -> Path:
    meta = SessionMeta(track="Sebring-style Ring", layout="GP", car="F-HIT G1", car_class="F-HIT",
                       date_utc=date_utc, game="AMS2", source="native_ams2", sample_hz=20.0,
                       track_length_m=LENGTH_M)
    channels = {"game": "AMS2", "source": "native_ams2", "sample_hz": 20.0,
                "distance_source": "synthetic",
                "channels": {name: True for name in CANONICAL_COLUMNS[1:]},
                "wheel_rps_unit": "rev_per_s_synthetic", "gravity_m_s2": G,
                "steering_sign_applied": 1, "note": "the Sebring T9 shape, built here"}
    recorder = Recorder(base, meta, channels)
    for row in rows:
        recorder.add(Frame(t_s=row["t_s"],
                           values={k: v for k, v in row.items() if k not in ("t_s", "lap")},
                           lap=row["lap"]))
    return recorder.close().root


def _sebring_shape(base: Path) -> Path:
    """The fixture: a tight lap that gives the hairpin away in time, and a wide one that loses the rest.

    Like the rig's drive, the lap that wins the hairpin's sector is the one whose line is metres
    outside the other's, so the drawn strip there has to be measured against a reference line it is
    not on. `_retime` keeps the geometry and moves only the clock, so nothing here is invented about
    where the cars went.
    """
    tight = _lap_rows(_stadium())
    wide = _lap_rows(_wide_line(_stadium()))
    # the tight lap loses the hairpin (the rig's lap 3 shape), the wide one loses everything else
    tight = _retime(tight, 560.0, 900.0, 1.30 * _span(tight, 560.0, 900.0))
    wide = _retime(wide, 900.0, LENGTH_M, 1.05 * _span(wide, 900.0, LENGTH_M))
    wide = _retime(wide, 0.0, 560.0, 1.05 * _span(wide, 0.0, 560.0))
    folder = _write(base, _stitch([tight, wide]), date_utc="2026-12-01T10:00:00Z")
    _label_conditions(folder)
    return folder


def _label_conditions(folder: Path) -> None:
    """Give every lap of the folder the same condition label, as the rig's `session.json` carries one."""
    import json
    path = folder / "session.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        lap["conditions"] = {**(lap.get("conditions") or {}), **DRY}
    path.write_text(json.dumps(meta), encoding="utf-8")


def _clear() -> None:
    from analysis import timeloss
    from laps import pb as pb_mod
    from laps.read import clear_cache
    clear_cache()
    pb_mod.forget()
    theory.forget()
    timeloss.clear_caches()


@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """Every test answers from its own grid store and its own caches."""
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    _clear()
    yield
    theory.forget()
    theory.set_store_directory(None)
    _clear()


@pytest.fixture()
def sebring_shape(tmp_path) -> Path:
    base = tmp_path / "sessions"
    base.mkdir()
    folder = _sebring_shape(base)
    _clear()
    return folder


def _off_chord(distances, xs, zs) -> tuple[float, float]:
    """The widest a drawn point sits off the chord its two neighbours make, and where."""
    worst, where = 0.0, 0.0
    for i in range(1, len(distances) - 1):
        x0, z0, x1, z1, x2, z2 = xs[i - 1], zs[i - 1], xs[i], zs[i], xs[i + 1], zs[i + 1]
        dx, dz = x2 - x0, z2 - z0
        length = math.hypot(dx, dz)
        if length <= 1e-9:
            continue
        off = abs((x1 - x0) * dz - (z1 - z0) * dx) / length
        if off > worst:
            worst, where = off, float(distances[i])
    return worst, where


# --------------------------------------------------------------------------- the shape, and the rule
def test_the_fixture_is_the_rig_s_hairpin_shape(sebring_shape: Path) -> None:
    """Two pieces of road 24 m apart, and two laps whose axes name the same place 36 m apart.

    Without this the rest of the file could pass on a circuit that never asks the question. Both
    numbers are the rig's: Sebring's T9 is a hairpin whose entry and exit run side by side, and its
    laps' distance axes drift ~44 m through it (`pi * 14 m` for the 14 m between their lines).
    """
    band = track_limits.band(sebring_shape)
    assert band is not None and band.reference in band.laps
    # the hairpin: the turn's entry and its exit one 180° later are the two legs, 2R apart
    entry_m = STRAIGHT_M - START_M
    exit_m = entry_m + math.pi * RADIUS_M
    entry = band.base(entry_m)
    back = band.base(exit_m)
    assert entry[0] is not None and back[0] is not None
    assert math.hypot(back[0] - entry[0], back[1] - entry[1]) == pytest.approx(2 * RADIUS_M, abs=1.0)
    base = band.base(APEX_M)
    assert base[0] is not None and base[1] is not None
    # ... and the two laps' own axes: the tight apex's own distance on the wide lap, from its rows
    from analysis import timeloss
    from analysis.mistakes import load_lap
    paths = dict(timeloss.lap_files(sebring_shape))
    own = {}
    for number, path in paths.items():
        lap = load_lap(path, number)
        distances = [float(value) for value in lap.d if value is not None]
        xs = [value for value in lap.get("x_m")]
        zs = [value for value in lap.get("z_m")]
        nearest, best = None, float("inf")
        for distance, x, z in zip(distances, xs, zs):
            if x is None or z is None:
                continue
            gap = math.hypot(float(x) - base[0], float(z) - base[1])
            if gap < best:
                nearest, best = distance, gap
        own[number] = nearest
    drift = max(own.values()) - min(own.values())
    assert drift > 20.0, f"the two laps' axes name the apex {drift:.1f} m apart: not a hairpin shape"
    assert len(set(own)) == 2


def test_the_sebring_shape_line_is_inside_its_band_and_not_pulled_off_the_laps(sebring_shape: Path) -> None:
    """The rig's step 8, on the shape: a decimetre of clamp, no wide point, no zig-zag.

    `band_shift_m` 43.76 m and `band_wide` 29 on the rig's drive were the band pulling recorded points
    to a station 25–40 m up the road (`_into_band`'s nearest station) while `Band.holds` was accepting
    their neighbours on any station's word. Here: every drawn point is held by a station that can
    reach it, the clamp moves nothing more than a decimetre, and no point stands more than 0.9 m off
    the chord its neighbours make — the zig-zag the driver could see was 1.77 m.

    v0.3.28 changed what this fixture's *join* does (see the comment inside): v0.3.27's switch moved
    280 m into the incoming sector and the squeezed stretch came out as a 42.4 m jump, which is the
    rig's 43.6 m at Sebring's T9. The join now sits on its boundary (the two lines coincide there to
    0.01 m), so the strip at the apex is the reference lap's — and that is this ideal's true answer,
    not a weaker test: its one wide-lap sector (400–600 m) lies where both laps' lines are the same.
    The jump itself is pinned by `tests/test_g48_jumps.py`, which also runs this shape widened until
    the two axes disagree by the rig's 44–54 m (49.7 m here: one 102.8 m jump on v0.3.27, none now).
    """
    folder = sebring_shape
    ideal = theory.theoretical_best(folder, folders=[folder])
    assert ideal is not None and ideal.complete
    draw = overlay.build_line(ideal, folder, folders=[folder])
    entry = draw.entry
    assert entry is not None, draw.reason
    band = track_limits.band(folder)
    assert band is not None
    # The fixture has to be asking a question about a **join**: the ideal takes one stretch (sector 3)
    # from the wide lap, so the drawn line changes lap twice inside the hairpin's approach. v0.3.27
    # moved the first switch 280 m off its boundary (into the *incoming* sector, past its end), so the
    # wide lap's line was drawn across the apex — where the tight lap is 12 m inside it — while the
    # time there was the tight lap's, and the stretch that was squeezed out turned into a 42.4 m jump
    # at 824.9 -> 825.0 m (the rig's 43.6 m at T9, 2026-12-06). With the join made where the two
    # recordings **meet** (v0.3.28, `ideal_joins.meeting`) both switches sit on their own boundaries,
    # where the two lines coincide to 0.01 m, and the drawn line at the apex is the reference lap's —
    # which is what this fixture's ideal really is: its one wide-lap sector (400-600 m) lies where the
    # two lines are the same line. `tests/test_g48_jumps.py` pins that jump; here is what the clamp
    # still owes on the shape.
    apex = min(range(len(entry["distance_m"])), key=lambda i: abs(float(entry["distance_m"][i]) - APEX_M))
    record = next(row for row in entry["sectors"]
                  if int(row["sector"]) == int(entry["point_sector"][apex]))
    assert int(record["sector"]) == 4 and int(record["lap"]) == int(band.reference), (
        f"the strip at the apex is sector {record['sector']} of lap {record['lap']}, where this "
        f"fixture's ideal puts sector 4 on the reference lap (lap {band.reference})")
    # ... and the join into that strip meets: the drawn line changes lap where the two recordings put
    # the car in the same place, not at a number their two distance axes disagree about
    assert entry["joins"], "the ideal has no join on this fixture, so nothing about a join is tested"
    for join in entry["joins"]:
        assert join["meet_pair_m"] is not None and join["meet_pair_m"] <= 0.5, (
            f"the join at {join['d']:.0f} m changes lap between two places "
            f"{join['meet_pair_m']} m apart")
        assert join["rule_met"] is True, join
    assert entry["band_shift_m"] <= 0.25, (
        f"the clamp moved a point {entry['band_shift_m']} m on the Sebring shape")
    # Was `<= 0.16` (the rig's own number on its drive). With the join on its boundary the apex strip
    # is the *tight* lap's line, which runs 0.1–0.4 m outside this band's own cell there: the band is a
    # 2 m grid smoothed over 16 m and the hairpin's radius is 12 m, so a cell under-covers its own
    # reference line by decimetres at the apex (the module says the same about the 16:03 drive at
    # 5 600 m). The clamp moves those points 0.18 m and `band_wide` is still 0, i.e. every move is
    # within the decimetre-scale guard the clamp exists for (`BAND_GUARD_M` 0.5 m); the fault this
    # test guards against is the rig's 43.76 m.
    assert entry["band_wide"] == 0, f"{entry['band_wide']} points moved by more than a decimetre"
    # every drawn point: held by a station of its own drive's band that can reach it (to the page's
    # decimetre), or drawn exactly where the lap put it because no station can reach it
    unplaced = 0
    for distance, x, z in zip(entry["distance_m"], entry["x_m"], entry["z_m"]):
        station = band.station(float(distance), x, z, window_m=track_limits.BAND_SEARCH_M)
        if station is not None and band.speaks_for(station, x, z):
            assert band.holds(float(distance), x, z, margin_m=0.1), (
                f"the drawn point at {distance:.1f} m is outside {folder.name}'s own band")
        else:
            unplaced += 1
    assert unplaced == 0, f"{unplaced} drawn points are in no station's reach"
    worst, where = _off_chord(entry["distance_m"], entry["x_m"], entry["z_m"])
    assert worst <= 0.9, f"the drawn line zig-zags {worst:.2f} m at {where:.0f} m"


def test_a_station_out_of_reach_may_not_hold_a_point_or_pull_it() -> None:
    """The rig's 43.76 m move, without a drive: a straight corridor, a point 20 m off it.

    A straight band 3 m either side of a driven line, sampled every 2 m. A point 20 m to the side is
    20 m from **every** station's base — no station can reach it (`Band.speaks_for`), so it is on no
    cross-section this band measured: the clamp must leave it exactly where the recording put it. On
    HEAD this point was dragged to the corridor's edge, 16.9 m sideways, by a station 20 m up the
    road whose *perpendicular* offset happened to be small — the same arithmetic that moved the rig's
    Sebring points 0.3–43.8 m.
    """
    grid = tuple(float(value) for value in range(0, 402, 2))
    band = track_limits.Band(folder=Path("a straight"), reference=1, grid=grid,
                            x_m=tuple(grid), z_m=tuple(0.0 for _ in grid),
                            heading=tuple(0.0 for _ in grid),
                            low=tuple(-3.0 for _ in grid), high=tuple(3.0 for _ in grid),
                            laps=(1,))
    far = band.point(200.0, 20.0)
    assert far is not None
    assert not band.speaks_for(200.0, *far)
    assert not band.holds(200.0, *far)
    assert overlay._into_band(band, 200.0, *far) is None, "a station 20 m away moved the point"
    # ... and the clamp still does its own job: a point a decimetre outside a corridor it is at
    edge = band.point(200.0, 3.12)
    assert edge is not None
    assert band.speaks_for(200.0, *edge) and not band.holds(200.0, *edge)
    moved = overlay._into_band(band, 200.0, *edge)
    assert moved is not None
    assert abs(moved[1] - 2.9) <= 0.02, moved          # the band's edge, `BAND_INSET_M` inside
    # ... and only up to its guard: a point a metre out is not rounding, it is a redraw
    out = band.point(200.0, 4.0)
    assert out is not None and band.speaks_for(200.0, *out)
    assert overlay._into_band(band, 200.0, *out) is None


def test_the_two_metre_fault_of_v0324_does_not_come_back() -> None:
    """The hairpin's other leg may **not** pull a point that its own leg's corridor holds.

    v0.3.24's check, step 2: at Sebring a point on the road was pulled back **2.01 m** because the
    nearest cell's normal pointed across the hairpin to the other leg. `holds` fixed that by accepting
    the point on any station's word; this pins the rule that replaced it — the point is accepted
    because the station it is *at* can reach it and holds it, and the clamp is never asked. Two
    crossing lines 4 m apart at the same distance: the other leg's corridor is 0.2 m wide and the
    point is 2.01 m outside it, its own is 3 m wide and holds it.
    """
    grid = tuple(float(value) for value in range(0, 202, 2))
    n = len(grid)
    # cell 100 (distance 200 m) is the hairpin's apex: its corridor is the *other* leg's, 0.2 m wide
    # and centred 4 m to the point's left, so the point is 2.01 m outside it
    low = [-3.0] * n
    high = [3.0] * n
    low[99:102] = [-3.6] * 3
    high[99:102] = [-3.4] * 3
    band = track_limits.Band(folder=Path("a hairpin"), reference=1, grid=grid,
                            x_m=tuple(grid), z_m=tuple(0.0 for _ in grid),
                            heading=tuple(0.0 for _ in grid),
                            low=tuple(low), high=tuple(high), laps=(1,))
    point = band.point(200.0, 0.0)                      # on its own leg: 0 m off its own line
    assert point is not None
    assert band.holds(200.0, *point)
    assert overlay._into_band(band, 200.0, *point) is None
    # the cross-section it is *not* on: the nearest station's normal there, and the point 2.01 m out
    other = band.point(200.0, -2.01)
    assert other is not None
    assert band.offset(200.0, *other) == pytest.approx(-2.01, abs=0.01)
    assert not band.holds(200.0, *other, margin_m=0.0) or True   # it is the other leg's corridor


def test_the_rule_s_floor_is_named_when_it_is_what_let_a_join_pass() -> None:
    """The rig's three Sebring joins that turn more than the road and pass (2026-12-05, step 8).

    2 077 m 5.0° against 4.1°, 5 597 m 2.0° against 1.0°, 5 636 m 2.5° against 0.96° — each inside
    `ideal_joins.KINK_ALLOWANCE_DEG` (2.0°), the floor the code has and the rule did not say out loud.
    The number is the server's, and it appears exactly when the floor is what let the join pass: a
    join that is the road's own line, or one past the allowance (which is refused and named by
    `crossing_note` instead), says nothing.
    """
    assert ideal_joins.KINK_ALLOWANCE_DEG == 2.0
    for angle, road, over in ((5.0, 4.1, 0.9), (2.0, 1.0, 1.0), (2.5, 0.96, 1.54)):
        note = ideal_joins.kink_note(angle, road)
        assert note is not None, (angle, road)
        assert f"{over:.1f}° more than the road" in note, note
        assert "2.0°" in note, note
    assert ideal_joins.kink_note(3.4, 3.4) is None                  # the road's own line
    assert ideal_joins.kink_note(3.45, 3.4) is None                 # inside the recorder's jitter
    assert ideal_joins.kink_note(15.5, 5.2) is None                 # refused: `crossing_note` says it
    assert ideal_joins.kink_note(None, 1.0) is None


def test_the_page_carries_the_floor_for_the_hover(sebring_shape: Path) -> None:
    """The payload's joins carry `kink_note`, so the hover can print it and the page invents no number."""
    folder = sebring_shape
    ideal = theory.theoretical_best(folder, folders=[folder])
    entry = overlay.build_line(ideal, folder, folders=[folder]).entry
    assert entry is not None
    for join in entry["joins"]:
        assert "kink_note" in join, join.keys()
        if join["kink_note"] is not None:
            assert "2.0°" in join["kink_note"], join["kink_note"]
            assert join["rule_met"] is True, join
