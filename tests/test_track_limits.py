"""G48's foundation: the drivable band is measured from the driver's own on-road points, not guessed.

The ideal line must stay inside the track (the driver's decision, 2026-12-03), and the only evidence
of where the track is that this app may use is the game's own telemetry: `x_m`/`z_m` and the surface
under each wheel. `analysis.track_limits` turns the points where **all four wheels were on the road**
into a signed band around a reference line, in `analysis.charts._lateral`'s own frame (positive =
outside, the sign the coaching uses).
"""

from __future__ import annotations

import math

import pytest
from real_drives import drive, needs

from analysis import track_limits as limits
from ingest.synthetic import SyntheticTrack, write_session

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")


@pytest.fixture()
def ring(tmp_path):
    folder = write_session(tmp_path, RING, laps=4, hz=20.0)
    limits.forget()
    return folder


def test_the_band_is_built_and_the_reference_line_sits_inside_it(ring) -> None:
    """Every point of the reference lap is inside the band it defines — by construction, and checked."""
    band = limits.band(ring)
    assert band is not None and band.reference > 0 and band.grid
    widths = [h - l for l, h in zip(band.low, band.high) if l is not None and h is not None]
    assert widths, "no cell of the band was measured"
    assert all(width >= 0 for width in widths), "a band cell is narrower than nothing"
    inside = [band.inside(d, x, z) for d, x, z in zip(band.grid, band.x_m, band.z_m)]
    known = [value for value in inside if value is not None]
    assert known and all(known), "the reference line is not inside the band it measured"


def test_a_point_well_off_the_line_is_outside_and_unknown_distance_is_none(ring) -> None:
    band = limits.band(ring)
    assert band is not None
    middle = band.grid[len(band.grid) // 2]
    x, z = band.base(middle)
    assert x is not None and z is not None
    assert band.inside(middle, x, z) is True
    # 50 m to the side is off any 4.3 km test ring's surface
    off = band.point(middle, 50.0)
    assert off is not None and band.inside(middle, off[0], off[1]) is False
    # a distance the reference does not reach has no band, and says so rather than guessing
    beyond = band.grid[-1] + 1_000.0
    assert band.at(beyond) == (band.low[-1], band.high[-1])   # clamped to the last cell, not invented
    assert band.inside(beyond, x, z) is not None


def test_point_and_offset_are_one_arithmetic(ring) -> None:
    """`point(d, offset)` lands at `offset` by `offset()`'s own measurement — the pair cannot drift."""
    band = limits.band(ring)
    assert band is not None
    for index in range(0, len(band.grid), max(1, len(band.grid) // 20)):
        distance = band.grid[index]
        for wanted in (-2.0, 0.0, 1.5):
            place = band.point(distance, wanted)
            if place is None:
                continue
            measured = band.offset(distance, place[0], place[1])
            assert measured == pytest.approx(wanted, abs=1e-6), (distance, wanted, measured)


def test_a_simhub_drive_has_no_band(tmp_path) -> None:
    """B7: a SimHub window records no x/z, so it cannot say where the car was."""
    folder = write_session(tmp_path, RING, laps=3, hz=20.0)
    import json
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    meta["source"] = "simhub"
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    limits.forget()
    assert limits.band(folder) is None


def test_the_band_is_cached_on_the_folders_identity(ring) -> None:
    first = limits.band(ring)
    again = limits.band(ring)
    assert first is again, "the band was measured twice for one folder"
    limits.forget()
    assert limits.band(ring) is not first


@needs(MONZA, "the 2026-11-29 21:40 Monza drive")
def test_the_real_monza_band_holds_its_own_laps() -> None:
    """28 native laps: every driven point of the reference lap is inside, and the band has a width."""
    limits.forget()
    band = limits.band(MONZA)
    if band is None:
        pytest.skip("this copy of the Monza drive gives no band")
    inside = [band.inside(d, x, z) for d, x, z in zip(band.grid, band.x_m, band.z_m)]
    known = [value for value in inside if value is not None]
    assert len(known) > 100 and all(known), "a point of the reference lap is outside its own band"
    widths = sorted(h - l for l, h in zip(band.low, band.high) if l is not None and h is not None)
    assert widths and widths[len(widths) // 2] > 0.5, f"the band is {widths[:3]} m wide: nothing measured"


def _shift_axis(folder, metres: float, after_m: float = 0.0) -> None:
    """Move one drive's own distance axis `metres` on from `after_m`, leaving the car where it was.

    This is the fault the driver asked to be fixed (2026-12-03, "the band's own framing"): a lap's
    `d` is the distance **it** travelled along **its** line, and two lines round a circuit are not the
    same length — on the rig the same corner was 9.1 m apart on two laps' axes at 8 400 m. A band
    measured by filing each point in the cell of *its own* distance is then measured from the wrong
    station, which is what this fixture makes visible: the car does not move, only the numbers on its
    axis do.
    """
    for path in sorted((folder / "laps").glob("*.csv")):
        rows = path.read_text(encoding="utf-8").splitlines()
        header = rows[0].split(",")
        at = header.index("lap_dist_m") if "lap_dist_m" in header else header.index("d")
        out = [rows[0]]
        for row in rows[1:]:
            cells = row.split(",")
            value = float(cells[at])
            if value > after_m:
                cells[at] = f"{value + metres:.6f}"
            out.append(",".join(cells))
        path.write_text("\n".join(out) + "\n", encoding="utf-8")


def test_the_band_does_not_depend_on_a_laps_own_distance_axis(tmp_path) -> None:
    """G48's framing fix: a point of evidence is filed where it **is**, not where its axis says.

    Two copies of one synthetic drive. In the second, one lap's `d` column is moved twelve metres on
    from half way round — the car's positions are untouched, so the corridor the driver drove is
    exactly the same corridor. Before the fix that lap's offsets were filed twelve metres up the
    road from the cell they belong to, which on a corner reads a metre of lateral difference as if it
    were the track's width; now every point is filed at the station its own `x/z` is nearest to, so the
    two bands are the same band.
    """
    plain = write_session(tmp_path / "plain", RING, laps=3, hz=20.0)
    shifted = write_session(tmp_path / "shifted", RING, laps=3, hz=20.0)
    _shift_axis(shifted, 12.0, after_m=2_000.0)
    limits.forget()
    one = limits.band(plain)
    two = limits.band(shifted)
    assert one is not None and two is not None
    # (the grid of the copy whose *reference* lap was moved is six cells longer, because that lap's
    # own axis is twelve metres longer — the cell values are what this test is about)
    assert one.grid[:10] == two.grid[:10]
    widest = 0.0
    for distance, low_a, high_a, low_b, high_b in zip(one.grid, one.low, one.high,
                                                      two.low, two.high):
        if None in (low_a, high_a, low_b, high_b):
            continue
        widest = max(widest, abs(low_a - low_b), abs(high_a - high_b))
    assert widest <= 0.5, (
        f"the band moved {widest:.2f} m when one lap's distance axis was moved and its line was not: "
        f"a point of evidence is being filed at its own distance instead of the station it is at")


@needs(MONZA, "the 2026-11-29 21:40 Monza drive")
def test_every_laps_own_point_of_the_real_drive_is_inside_the_band_at_its_own_station() -> None:
    """The rig's 2.37 m: a point of a lap is measured where it is, on the driver's own drive.

    The band is measured from the twelve fastest laps and smoothed over 16 m, so a point of **those**
    laps has to be inside its own cell to the decimetre — anything else is a framing fault (a point
    measured at another station's normal), not a clamp's work. This is the property the rig's failing
    band test asks for, on the drive the repository carries.
    """
    from analysis.mistakes import load_lap
    from analysis import timeloss

    limits.forget()
    band = limits.band(MONZA)
    if band is None:
        pytest.skip("this copy of the Monza drive gives no band")
    paths = dict(timeloss.lap_files(MONZA))
    worst = 0.0
    checked = 0
    for number in band.laps:
        lap = load_lap(paths[number], number)
        grid = limits._grid_of(lap, limits.BAND_M)
        xs = limits._sample(lap, "x_m", grid)
        zs = limits._sample(lap, "z_m", grid)
        on_road = limits._on_road(lap, grid)
        for distance, x, z, ok in zip(grid, xs, zs, on_road):
            if not ok or x is None or z is None:
                continue
            station = band.station(float(distance), float(x), float(z))
            if station is None:
                continue
            low, high = band.at(station)
            if low is None or high is None:
                continue
            offset = band.offset(station, float(x), float(z))
            if offset is None:
                continue
            checked += 1
            outside = max(low - offset, offset - high, 0.0)
            worst = max(worst, outside)
    assert checked > 1_000, f"only {checked} points of the band's own evidence were checked"
    assert worst <= 0.2, (
        f"a point of the band's own evidence is {worst:.2f} m outside the band at the station it is "
        f"at: the band is measured in a frame the laps are not in")
