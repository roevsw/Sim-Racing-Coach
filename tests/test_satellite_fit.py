"""The blind fit between a driven line and an OpenStreetMap track ring, and the new OSM dumps.

What is asserted here:

* the refusal thresholds are the same numbers `core.satellite` uses for a downloaded picture;
* a synthetic ring and line round-trip through `core.satellite_fit.fit_line` for a shift, a
  rotation, a stretch and a reversed ring, and a partial lap matches the part of the ring it
  covers;
* a lap that carries a loop the ring does not contain keeps that loop as outliers and reports the
  matched window;
* a bad fit — the wrong shape, too little on the ring, more than 2 % stretch, a ring that is not
  closed, too few positions — is refused with a sentence;
* the three Nordschleife layouts, Sebring, Laguna Seca and the Grand Prix circuit are in the
  catalogue and their dumps are closed rings whose lengths agree with the known tracks (Sebring's
  OSM ring is 2.6 % shorter than the real 6.019 km circuit and is reported as such);
* the real drives on this machine fit blind: the 12 Dec Nordschleife 24 h native drive, the
  28-lap Monza native drive and the native Imola drive.  Their stored-anchor medians are 1.64 m,
  1.28 m and 2.04 m; the blind fits are checked against those numbers and the mapped ring.

What cannot be proved here: there are no recordings of `Nordschleife_2020`, `Nordschleife_2025`,
`Nordschleife_2025_tourist`, Sebring or Laguna Seca on this machine, so their fits run on the
driver's own lap at download time and the measured residuals are the ones from the three real
drives above.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest
from real_drives import drive, needs

from analysis import gazetteer, timeloss
from core import satellite, satellite_fit

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "analysis/data"
OSM = DATA / "osm"

NOS_24H = drive("2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
IMOLA = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")


# ======================================================================================
# Synthetic ring and line
# ======================================================================================
def _ring(nodes: int = 600) -> gazetteer.Ring:
    """An asymmetric closed circuit in local east/north metres (about 5.3 km)."""
    t = np.linspace(0.0, 2.0 * np.pi, nodes, endpoint=False)
    east = (900.0 * np.cos(t) + 180.0 * np.cos(2 * t + 0.7) + 95.0 * np.sin(3 * t - 0.4)
            + 40.0 * np.cos(5 * t + 1.1))
    north = (650.0 * np.sin(t) + 150.0 * np.sin(2 * t - 0.2) + 80.0 * np.cos(3 * t + 0.5)
             + 30.0 * np.sin(4 * t + 0.9))
    arc = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(east), np.diff(north)))])
    length = float(arc[-1] + np.hypot(east[0] - east[-1], north[0] - north[-1]))
    return gazetteer.Ring(node_ids=tuple(range(nodes)), east=east, north=north, s=arc,
                          length_m=length, closed=True)


def _reverse_ring(ring: gazetteer.Ring, nodes: int = 600) -> gazetteer.Ring:
    """The same circuit listed backwards: point at `s` is the original point at `-s mod L`."""
    grid = np.linspace(0.0, ring.length_m, nodes, endpoint=False)
    nodes_s = np.append(ring.s, ring.length_m)
    east = np.interp((-grid) % ring.length_m, nodes_s, np.append(ring.east, ring.east[0]))
    north = np.interp((-grid) % ring.length_m, nodes_s, np.append(ring.north, ring.north[0]))
    return gazetteer.Ring(node_ids=tuple(range(nodes)), east=east, north=north, s=grid,
                          length_m=ring.length_m, closed=True)


def _line(ring: gazetteer.Ring, *, shift_m: float, scale_m: float, q: complex, t: complex,
          fraction: float = 1.0, points: int = 2500,
          ring_only: bool = True) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A driven line `a = (b - t) / q` at distances `d`, for `scale_m` metres of ring per metre."""
    span = fraction * abs(scale_m) * ring.length_m
    d = np.linspace(0.0, span, points)
    s = np.mod((d - shift_m) / scale_m, ring.length_m)
    nodes_s = np.append(ring.s, ring.length_m)
    east = np.interp(s, nodes_s, np.append(ring.east, ring.east[0]))
    north = np.interp(s, nodes_s, np.append(ring.north, ring.north[0]))
    b = east + 1j * north
    if not ring_only:
        raise ValueError("ring_only is the only synthetic shape")
    a = (b - t) / q
    return a.real.copy(), a.imag.copy(), d


# ======================================================================================
# 1. Thresholds and the module surface
# ======================================================================================
def test_the_refusal_thresholds_are_the_picture_module_s() -> None:
    assert satellite_fit.MAP_FIT_MAX_MEDIAN_M == satellite.MAP_FIT_MAX_MEDIAN_M
    assert satellite_fit.MAP_FIT_MAX_STRETCH == satellite.MAP_FIT_MAX_STRETCH
    assert satellite_fit.FIT_MIN_INLIER_SHARE == satellite.FIT_MIN_INLIER_SHARE


# ======================================================================================
# 2. Synthetic round trips
# ======================================================================================
@pytest.mark.parametrize("shift_m,scale_m,angle_deg,size", [
    (1234.0, 1.0, 37.0, 1.0),
    (4321.0, 1.015, -18.0, 1.015),
    (8000.0, 0.98, 145.0, 0.98),
    (0.0, 1.0, 0.0, 1.0),
])
def test_a_shifted_rotated_scaled_line_round_trips(shift_m: float, scale_m: float,
                                                   angle_deg: float, size: float) -> None:
    ring = _ring()
    q = size * complex(math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg)))
    t = 4200.0 - 1800.0j
    xs, zs, ds = _line(ring, shift_m=shift_m, scale_m=scale_m, q=q, t=t)
    fit = satellite_fit.fit_line(xs, zs, ds, ring)
    assert fit["direction"] == "forward"
    assert fit["ring_reversed"] is False
    assert fit["scale_m"] == pytest.approx(scale_m, abs=2e-4)
    wrap = abs(scale_m) * ring.length_m
    assert abs(((fit["shift_m"] - shift_m + wrap / 2.0) % wrap) - wrap / 2.0) < 2.0
    assert abs(fit["q"] - q) < 2e-4
    assert abs(fit["t"] - t) < 2.0
    assert fit["median"] < 0.6
    assert fit["inlier_share"] == 1.0
    assert fit["points"] == int(fit["inliers"])
    assert fit["sentence"].startswith("Placed by fitting")
    assert fit["residual_m"]["median"] <= fit["residual_m"]["p95"] <= fit["residual_m"]["max"]
    assert "worst 30 %" in fit["method"]


def test_a_reversed_ring_is_found_and_the_signed_scale_says_so() -> None:
    ring = _ring()
    q = 1.01 * complex(math.cos(math.radians(23.0)), math.sin(math.radians(23.0)))
    t = -900.0 + 2500.0j
    xs, zs, ds = _line(ring, shift_m=1500.0, scale_m=1.02, q=q, t=t)
    forward = satellite_fit.fit_line(xs, zs, ds, ring)
    reversed_fit = satellite_fit.fit_line(xs, zs, ds, _reverse_ring(ring))
    assert reversed_fit["direction"] == "reversed"
    assert reversed_fit["ring_reversed"] is True
    assert reversed_fit["scale_m"] == pytest.approx(-1.02, abs=2e-4)
    assert reversed_fit["shift_m"] == pytest.approx(1500.0, abs=2.0)
    # the same physical map: the ring's coordinates are the same point set, only ordered backwards
    assert abs(reversed_fit["q"] - forward["q"]) < 5e-4
    assert abs(reversed_fit["t"] - forward["t"]) < 3.0
    assert reversed_fit["median"] < 0.6
    assert reversed_fit["inlier_share"] == 1.0


@pytest.mark.parametrize("fraction", [0.30, 0.60, 0.90])
def test_a_partial_lap_matches_the_part_of_the_ring_it_covers(fraction: float) -> None:
    ring = _ring()
    q = 1.0 * complex(math.cos(math.radians(-12.0)), math.sin(math.radians(-12.0)))
    t = 1000.0 + 700.0j
    xs, zs, ds = _line(ring, shift_m=2600.0, scale_m=1.0, q=q, t=t, fraction=fraction)
    fit = satellite_fit.fit_line(xs, zs, ds, ring)
    assert fit["direction"] == "forward"
    assert fit["scale_m"] == pytest.approx(1.0, abs=1e-3)
    assert fit["shift_m"] == pytest.approx(2600.0, abs=3.0)
    assert fit["inlier_share"] > 0.99
    assert fit["median"] < 0.6
    assert fit["overlap_m"] == pytest.approx(fraction * ring.length_m, rel=0.01)


def test_a_lap_longer_than_the_ring_leaves_the_extra_loop_as_outliers() -> None:
    """The shape of the 24 h Nordschleife: a ring plus a loop the relation does not contain."""
    ring = _ring()
    q = complex(1.0, 0.0)
    t = 0.0j
    scale_m = 1.0
    shift_m = 500.0
    ring_span = scale_m * ring.length_m
    extra = 0.25 * ring_span
    d = np.linspace(0.0, ring_span + 2 * extra, 3000)
    s = np.mod((d - shift_m) / scale_m, ring.length_m)
    nodes_s = np.append(ring.s, ring.length_m)
    east = np.interp(s, nodes_s, np.append(ring.east, ring.east[0]))
    north = np.interp(s, nodes_s, np.append(ring.north, ring.north[0]))
    inside = (d >= extra) & (d <= extra + ring_span)
    # outside the mapped window the car drives a straight road 2 km to the east, joined to the
    # ring at the two window ends by two sharp jumps (the same shape as the GP loop's joins)
    east = np.where(inside, east, 3000.0 + 0.2 * (d - extra))
    north = np.where(inside, north, 2000.0 + 0.1 * (d - extra))
    xs, zs = east.copy(), north.copy()
    fit = satellite_fit.fit_line(xs, zs, d, ring)
    assert fit["inlier_share"] == pytest.approx(ring_span / (ring_span + 2 * extra), abs=0.03)
    assert fit["overlap_m"] == pytest.approx(ring_span, abs=60.0)
    assert fit["scale_m"] == pytest.approx(1.0, abs=5e-4)
    assert fit["median"] < 1.0
    # the matched window is the ring part, in the lap's own distance
    assert abs(fit["window_m"][0] - extra) < 60.0
    assert abs(fit["window_m"][1] - (extra + ring_span)) < 60.0


def test_leading_missing_samples_and_a_distance_offset_do_not_move_the_fit() -> None:
    ring = _ring()
    q = complex(0.999, -0.02)
    t = 500.0 - 300.0j
    xs, zs, ds = _line(ring, shift_m=900.0, scale_m=1.0, q=q, t=t, points=2000)
    xs = np.concatenate([[np.nan, np.nan], xs])
    zs = np.concatenate([[np.nan, np.nan], zs])
    ds = np.concatenate([[np.nan, np.nan], ds + 137.5])
    fit = satellite_fit.fit_line(xs, zs, ds, ring)
    assert fit["direction"] == "forward"
    assert fit["shift_m"] == pytest.approx(900.0, abs=3.0)
    assert fit["scale_m"] == pytest.approx(1.0, abs=2e-4)
    assert fit["median"] < 0.7


# ======================================================================================
# 3. Refusals are sentences
# ======================================================================================
def _refused(xs, zs, ds, ring, *, needle: str = "does not fit the mapped track") -> str:
    with pytest.raises(satellite_fit.FitError) as caught:
        satellite_fit.fit_line(xs, zs, ds, ring)
    text = str(caught.value)
    assert needle in text
    assert text[0].isupper() and text.endswith(".")
    return text


def test_a_wrong_ring_is_refused_in_a_sentence() -> None:
    ring = _ring()
    # the same curve stretched 1.5x east: not this track's line at any scale within the rule
    east = ring.east * 1.5
    arc = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(east), np.diff(ring.north)))])
    length = float(arc[-1] + np.hypot(east[0] - east[-1], ring.north[0] - ring.north[-1]))
    other = gazetteer.Ring(node_ids=ring.node_ids, east=east, north=ring.north, s=arc,
                           length_m=length, closed=True)
    q = complex(1.0, 0.0)
    xs, zs, ds = _line(ring, shift_m=0.0, scale_m=1.0, q=q, t=0.0j, points=1500)
    text = _refused(xs, zs, ds, other)
    assert "only" in text and "mapped track" in text


def test_a_lap_stretched_more_than_two_percent_is_refused() -> None:
    ring = _ring()
    q = 1.03 * complex(1.0, 0.0)
    xs, zs, ds = _line(ring, shift_m=1000.0, scale_m=1.03, q=q, t=0.0j, points=1500)
    text = _refused(xs, zs, ds, ring)
    assert "stretch the lap by" in text


def test_a_ring_that_is_not_closed_is_refused() -> None:
    ring = _ring()
    ring.closed = False
    xs, zs, ds = _line(ring, shift_m=0.0, scale_m=1.0, q=complex(1.0, 0.0), t=0.0j, points=1200)
    _refused(xs, zs, ds, ring, needle="not closed")


def test_too_few_positions_or_too_short_a_line_is_refused() -> None:
    ring = _ring()
    xs, zs, ds = _line(ring, shift_m=0.0, scale_m=1.0, q=complex(1.0, 0.0), t=0.0j,
                       points=2000)
    _refused(xs[:40], zs[:40], ds[:40], ring, needle="only 40 positions")
    xs, zs, ds = _line(ring, shift_m=0.0, scale_m=1.0, q=complex(1.0, 0.0), t=0.0j,
                       fraction=0.03, points=150)
    _refused(xs, zs, ds, ring, needle="less than the 200 m")


# ======================================================================================
# 4. The catalogue and the new OSM dumps
# ======================================================================================
def test_the_three_nordschleife_layouts_resolve_to_the_full_ring() -> None:
    for layout in ("Nordschleife_2020", "Nordschleife_2025", "Nordschleife_2025_tourist"):
        found = gazetteer.resolve("AMS2", "Nurburgring_2020", layout)
        assert found is not None, layout
        assert found.osm_id == 38566 and found.matched_by == "catalogue"
        assert "Nordschleife" in found.osm_name
    # the 24 h row and the name rule still resolve as before
    assert gazetteer.resolve("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr").entry["table"] \
        == "nordschleife-2025-24hr-names.json"
    assert gazetteer.resolve("AMS2", "Nurburgring", "Nordschleife").osm_id == 38566


def test_sebring_and_laguna_seca_resolve_by_the_name_rule() -> None:
    sebring = gazetteer.resolve("AMS2", "Sebring", "2020")
    assert sebring is not None and sebring.osm_id == 7003292
    assert sebring.matched_by == "name-rule" and "sebring" in sebring.shared
    laguna = gazetteer.resolve("AMS2", "Laguna_Seca", "2020")
    assert laguna is not None and laguna.osm_id == 21195763
    assert laguna.matched_by == "name-rule"
    assert set(laguna.shared) == {"laguna", "seca"}
    # the old resolutions are unchanged
    assert gazetteer.resolve("AMS2", "Monza", "Monza_2020").osm_id == 284565
    assert gazetteer.resolve("AMS2", "ImolaAMS2", "Imola_GP_2005").osm_id == 9291096
    assert gazetteer.resolve("AMS2", "Spa", "Spa_2020") is None


def test_the_shipped_relation_dumps_assemble_to_closed_rings_of_known_length() -> None:
    expected = {
        38566: (20785.7, 20817.0, 0.01),      # game ring wrap 20,817.06 m (3D vs 2D)
        7003292: (5865.1, 6019.0, 0.03),      # OSM ring is 2.6 % shorter than the real circuit
        21195763: (3599.2, 3602.0, 0.01),     # real Laguna Seca 3,602 m
        38567: (5124.2, 5148.0, 0.02),        # Grand Prix circuit, a different circuit
    }
    for osm_id, (ring_length, known_length, tolerance) in expected.items():
        path = OSM / f"relation-{osm_id}.json"
        assert path.is_file(), path
        doc = json.loads(path.read_text(encoding="utf-8"))
        ring = gazetteer.assemble(doc)
        assert ring.closed and ring.gaps == 0, osm_id
        assert ring.length_m == pytest.approx(ring_length, abs=1.0), osm_id
        assert abs(ring.length_m - known_length) / known_length <= tolerance, osm_id
    # the relation each catalogue row points at is the dump that was read
    catalogue = json.loads((DATA / "osm-tracks.json").read_text(encoding="utf-8"))
    for relation in catalogue["relations"]:
        local = str(relation["local_dump"])
        assert any((REPO / base / local).is_file() for base in ("", "docs/reference")), \
            relation["osm_id"]


# ======================================================================================
# 5. The real drives, when this machine has them
# ======================================================================================
def _native_lap(folder: Path, number: int | None = None
                ) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))
    valid = [int(lap["number"]) for lap in meta.get("laps") or []
             if lap.get("type") == "timed" and lap.get("valid")]
    assert valid, f"no valid timed lap in {folder.name}"
    wanted = number if number is not None else valid[0]
    chart = timeloss.load_chart_laps(folder, [wanted])
    trace = next(t for t in chart.traces if int(t.number) == wanted)
    xs = np.asarray([np.nan if v is None else float(v) for v in trace.channels["x_m"]])
    zs = np.asarray([np.nan if v is None else float(v) for v in trace.channels["z_m"]])
    ds = np.asarray(trace.s, float)
    return xs, zs, ds, meta


@needs(NOS_24H, "the 12 Dec Nordschleife 24 h native drive")
def test_the_nordschleife_24h_drive_fits_blind() -> None:
    """Stored anchor median 1.64 m; the blind fit is measured against the mapped ring."""
    ring = gazetteer.assemble(gazetteer.load_relation(path=OSM / "relation-38566.json"))
    xs, zs, ds, meta = _native_lap(NOS_24H, 2)
    fit = satellite_fit.fit_line(xs, zs, ds, ring,
                                 lap_length_m=float(meta.get("track_length_m") or 0.0) or None)
    assert fit["direction"] == "forward"
    assert 0.75 <= fit["inlier_share"] <= 0.90
    assert fit["median"] < 2.5
    assert fit["scale_m"] == pytest.approx(1.0015, abs=0.002)
    assert fit["shift_m"] == pytest.approx(2121.0, abs=30.0)
    assert fit["rotation_deg"] == pytest.approx(-0.8, abs=0.5)
    # the GP loop is the two ends of the lap: the matched window is the Nordschleife part
    lo, hi = fit["window_m"]
    assert abs(lo - 4351.0) < 100.0 and abs(hi - 25052.0) < 100.0
    assert fit["overlap_m"] > 19000.0


@needs(NOS_24H, "the 12 Dec Nordschleife 24 h native drive")
def test_the_nordschleife_ring_alone_fits_as_a_full_lap() -> None:
    """The part of the 24 h lap that is the Nordschleife fits the ring at 100 % inliers."""
    ring = gazetteer.assemble(gazetteer.load_relation(path=OSM / "relation-38566.json"))
    xs, zs, ds, _meta = _native_lap(NOS_24H)
    keep = (ds >= 4351.0) & (ds <= 25052.0)
    fit = satellite_fit.fit_line(xs[keep], zs[keep], ds[keep], ring, lap_length_m=20817.0)
    assert fit["direction"] == "forward"
    assert fit["inlier_share"] > 0.99
    assert fit["median"] < 2.0
    assert fit["scale_m"] == pytest.approx(1.0015, abs=0.003)
    assert fit["overlap_m"] > 20000.0
    assert fit["window_m"][0] < 30.0 and fit["window_m"][1] > 20600.0


@needs(NOS_24H, "the 12 Dec Nordschleife 24 h native drive")
def test_a_tourist_length_partial_lap_fits_the_nordschleife_ring() -> None:
    """A timed lap cut at the tourist layout's 19,090 m still fits the ring it covers."""
    ring = gazetteer.assemble(gazetteer.load_relation(path=OSM / "relation-38566.json"))
    xs, zs, ds, _meta = _native_lap(NOS_24H)
    keep = ds <= 19090.0
    fit = satellite_fit.fit_line(xs[keep], zs[keep], ds[keep], ring, lap_length_m=20817.0)
    assert fit["direction"] == "forward"
    assert fit["inlier_share"] > 0.70
    assert fit["median"] < 2.5
    assert fit["scale_m"] == pytest.approx(1.0015, abs=0.003)
    assert fit["window_m"][1] == pytest.approx(19090.0, abs=60.0)


@needs(MONZA, "the 28-lap Monza native drive")
def test_the_monza_drive_fits_blind_including_a_lap_with_a_position_gap() -> None:
    """Stored anchor median 1.28 m.  Lap 5 holds a 21 m stale-position gap and still fits."""
    ring = gazetteer.assemble(gazetteer.load_relation(
        path=REPO / "docs/reference/tools/corners/rel284565-monza.json"))
    meta = json.loads((MONZA / "session.json").read_text(encoding="utf-8-sig"))
    valid = [int(lap["number"]) for lap in meta.get("laps") or []
             if lap.get("type") == "timed" and lap.get("valid")]
    numbers = [n for n in (3, 4, 5) if n in valid] or valid[:3]
    for number in numbers:
        xs, zs, ds, _ = _native_lap(MONZA, number)
        fit = satellite_fit.fit_line(xs, zs, ds, ring,
                                     lap_length_m=float(meta.get("track_length_m") or 0.0) or None)
        assert fit["direction"] == "forward"
        assert fit["inlier_share"] > 0.90
        assert fit["median"] < 2.5
        assert fit["scale_m"] == pytest.approx(1.0, abs=0.01)
        assert fit["shift_m"] == pytest.approx(4168.0, abs=25.0)
        assert abs(abs(fit["q"]) - 1.0) <= satellite_fit.MAP_FIT_MAX_STRETCH


@needs(IMOLA, "the native Imola drive")
def test_the_imola_drive_fits_blind() -> None:
    """Stored anchor median 2.04 m; the OSM ring is 4,912.6 m."""
    ring = gazetteer.assemble(gazetteer.load_relation(path=OSM / "relation-9291096.json"))
    xs, zs, ds, meta = _native_lap(IMOLA)
    fit = satellite_fit.fit_line(xs, zs, ds, ring,
                                 lap_length_m=float(meta.get("track_length_m") or 0.0) or None)
    assert fit["direction"] == "forward"
    assert fit["inlier_share"] > 0.85
    assert fit["median"] < 3.0
    assert fit["scale_m"] == pytest.approx(1.0, abs=0.01)
    assert fit["shift_m"] == pytest.approx(4535.0, abs=30.0)
    assert abs(abs(fit["q"]) - 1.0) <= satellite_fit.MAP_FIT_MAX_STRETCH


@needs(MONZA, "the 28-lap Monza native drive")
def test_a_reversed_real_ring_finds_the_same_map() -> None:
    ring = gazetteer.assemble(gazetteer.load_relation(
        path=REPO / "docs/reference/tools/corners/rel284565-monza.json"))
    reversed_ring = _reverse_ring(ring, nodes=800)
    xs, zs, ds, _ = _native_lap(MONZA, 5)
    forward = satellite_fit.fit_line(xs, zs, ds, ring)
    backward = satellite_fit.fit_line(xs, zs, ds, reversed_ring)
    assert backward["direction"] == "reversed"
    assert backward["scale_m"] == pytest.approx(-abs(forward["scale_m"]), abs=0.002)
    assert backward["shift_m"] == pytest.approx(forward["shift_m"], abs=20.0)
    assert abs(backward["q"] - forward["q"]) < 0.002
    assert backward["median"] < 2.0
