"""D2 — time lost per corner against the best lap, on the real 2026-11-29 Nordschleife recording.

Tests for `analysis/timeloss.py`. Everything below is
measured on the driver's own laps, not on synthetic data: laps 1 (out), 2 (contains the 16.79 s pause)
and 3 (best, 482.200 s) of `2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3`.

That recording is 42 MB and is not shipped in the release zip, so the module **skips** without it; the
synthetic `tests/test_analysis.py` is what always runs.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from real_drives import drive, needs

REPO = Path(__file__).resolve().parents[1]
SESSION = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
LAP1 = SESSION / "laps/lap_001.csv"
LAP2 = SESSION / "laps/lap_002.csv"
LAP3 = SESSION / "laps/lap_003.csv"


def _load():
    from analysis import timeloss
    return timeloss


tl = _load()

pytestmark = needs(SESSION, "the 2026-11-29 11:34 recording")


# --------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def traces() -> dict:
    meta, loaded = tl.load_session(SESSION)
    return {trace.number: trace for trace in loaded}


@pytest.fixture(scope="module")
def lap2_vs_3(traces) -> object:
    return tl.compare(traces[3], traces[2])


@pytest.fixture(scope="module")
def lap1_vs_3(traces) -> object:
    # the out-lap's log opens in the pit box (d = 297.57 m); the car sits there, then drives the pit
    # lane to the 872 m mark. From 872 m it is on the circuit, so that is where the comparison starts.
    return tl.compare(traces[3], traces[1], start_m=872.0)


# -- the distance alignment and the clock ------------------------------------------------------------


def test_import_is_clean_and_contract_is_project_internal():
    for name in ("compare", "find_corners", "delta_curve", "load_session", "best_lap",
                 "pause_intervals", "monotone_rows", "LapComparison", "LapTrace"):
        assert hasattr(tl, name), name
    assert tl.GRID_M > 0 and tl.PROM_MIN_KMH > 0
    # §12: analysis may import core and laps, nothing above it
    source = (REPO / "analysis" / "timeloss.py").read_text(encoding="utf-8")
    for forbidden in ("import ui", "from ui", "import coach", "from coach", "import ideal"):
        assert forbidden not in source


def test_out_lap_pit_box_jump_is_cut_not_interpolated(traces):
    lap1 = traces[1]
    assert lap1.dropped_rows > 0                       # the pit-box rows are gone...
    assert all(b > a for a, b in zip(lap1.s, lap1.s[1:]))  # ...and what is left is a function of s
    assert lap1.s0 == pytest.approx(297.60, abs=0.01)  # the pit box, after the real jump
    assert lap1.s1 > 25_300


def test_pause_intervals_agree_with_split(traces):
    from laps.split import paused_seconds
    from core.csvio import read_csv

    columns, rows = read_csv(LAP2)
    pauses = tl.pause_intervals(rows, track_length_m=25_389.48)
    assert sum(pause.seconds for pause in pauses) == pytest.approx(
        paused_seconds(rows, track_length_m=25_389.48), abs=1e-6)
    assert sum(pause.seconds for pause in pauses) == pytest.approx(traces[2].pause_s, abs=1e-6)
    assert traces[2].pause_s == pytest.approx(16.786, abs=0.01)  # the driver's measured pause


def test_driven_times_match_the_measured_laps(traces):
    assert traces[3].driven_s == pytest.approx(482.200, abs=0.01)      # the best lap
    assert traces[2].driven_s == pytest.approx(494.573, abs=0.01)      # 511.360 - 16.786
    assert traces[2].recorded_s == pytest.approx(511.360, abs=0.01)
    assert traces[1].driven_s == pytest.approx(493.226, abs=0.01)      # out lap, cut at the real jump


def test_delta_curve_matches_the_raw_rows(traces, lap2_vs_3):
    """The curve is an interpolation, so it has to agree with the rows it came from."""
    from core.csvio import read_csv

    def clock_at(path: Path, distance: float) -> float:
        _, rows = read_csv(path)
        best = min((row for row in rows if row["lap_dist_m"] is not None and row["t_s"] is not None),
                   key=lambda row: abs(row["lap_dist_m"] - distance))
        return float(best["t_s"])

    # the pause is subtracted from lap 2's clock for every distance *after* it, and only there
    curve = lap2_vs_3.delta
    from core.csvio import read_csv as _read
    _, rows2 = _read(LAP2)
    pauses = tl.pause_intervals(rows2, track_length_m=25_389.48)
    assert pauses, "lap 2 has the 16.79 s pause"
    for distance in (500.0, 1_450.0, 5_000.0, 10_000.0, 20_000.0, 24_000.0):
        paused = sum(pause.seconds for pause in pauses if pause.to_m < distance)
        expected = clock_at(LAP2, distance) - paused - clock_at(LAP3, distance)
        assert curve.at(distance) == pytest.approx(expected, abs=0.06), distance


def test_a_lap_against_itself_is_flat(traces):
    same = tl.LapTrace.from_csv(LAP3, number=99)
    flat = tl.compare(traces[3], same)
    assert max(abs(value) for value in flat.delta.delta_s) < 1e-9
    assert abs(flat.total_delta_s) < 1e-9
    assert all(abs(zone.time_lost_s) < 1e-9 for corner in flat.corners for zone in corner.zones.values())


# -- the identity the specification demands ---------------------------------------------------------------


def test_corner_losses_add_up_to_the_total_lap_delta(lap2_vs_3):
    identity = lap2_vs_3.additivity()
    # the partition telescopes exactly: float rounding only
    assert abs(identity["residual_zones_vs_corners_s"]) < 1e-9
    assert abs(identity["residual_partition_s"]) < 1e-9
    assert abs(identity["residual_tiled_s"]) < 1e-9
    # ...and against the clock the recording measured: the curve cannot contain the 1.9 m of lap 2
    # outside lap 3's recorded distance, plus the chord error of a 2 m grid on a 45 Hz trace
    assert identity["recorded_delta_s"] == pytest.approx(12.374, abs=0.002)
    assert abs(identity["uncovered_s"]) < 0.05
    assert identity["sum_tiled_s"] + identity["head_s"] == pytest.approx(
        identity["total_delta_s"], abs=1e-9)


def test_out_lap_losses_add_up_too(lap1_vs_3):
    identity = lap1_vs_3.additivity()
    assert abs(identity["residual_partition_s"]) < 1e-9
    assert abs(identity["residual_tiled_s"]) < 1e-9
    # the out lap's pit lane is outside the domain, so no lap-time difference can be quoted
    assert identity["recorded_delta_s"] == 0.0
    assert any(item.startswith("recorded_delta:undefined") for item in lap1_vs_3.unsupported)


def test_any_corner_table_adds_up(traces):
    """The identity is a property of the partition, not of the detector: hand it three coarse corners
    with hand-made zone boundaries and the losses still close on the total."""
    from core.contract import Corner

    table = [
        Corner(corner_id="t:1", number=1, name="A", section="S1", direction="left",
               start_m=1_000.0, apex_m=1_500.0, end_m=2_600.0,
               zones={"braking": (1_000.0, 1_500.0), "apex": (1_500.0, 2_100.0), "exit": (2_100.0, 2_600.0)}),
        Corner(corner_id="t:2", number=2, name="B", section="S2", direction="right",
               start_m=9_000.0, apex_m=9_400.0, end_m=9_900.0,
               zones={"braking": (9_000.0, 9_400.0), "apex": (9_400.0, 9_700.0), "exit": (9_700.0, 9_900.0)}),
        Corner(corner_id="t:3", number=3, name="C", section="S3", direction="left",
               start_m=20_000.0, apex_m=20_500.0, end_m=21_200.0,
               zones={"braking": (20_000.0, 20_500.0), "apex": (20_500.0, 20_900.0),
                      "exit": (20_900.0, 21_200.0)}),
    ]
    comparison = tl.compare(traces[3], traces[2], corners=table)
    identity = comparison.additivity()
    assert identity["corners"] == 3
    assert all(corner.window.corner_id.startswith("t:") for corner in comparison.corners)
    assert abs(identity["residual_partition_s"]) < 1e-9
    assert abs(identity["residual_tiled_s"]) < 1e-9
    assert identity["sum_tiled_s"] + identity["head_s"] == pytest.approx(identity["total_delta_s"], abs=1e-9)


def test_zones_tile_every_corner(lap2_vs_3):
    for corner in lap2_vs_3.corners:
        zones = corner.zones
        assert zones["braking"].end_m == zones["apex"].start_m
        assert zones["apex"].end_m == zones["exit"].start_m
        assert zones["exit"].end_m == corner.window.end_m
        assert sum(zone.time_lost_s for zone in zones.values()) == pytest.approx(
            corner.time_lost_s, abs=1e-9)
        assert corner.window.start_m < corner.window.apex_m < corner.window.end_m


def test_corners_do_not_overlap_and_are_ordered(traces):
    corners = tl.find_corners(traces[3])
    assert len(corners) == 73  # measured on lap 3 of this recording; pins the window rule
    for before, after in zip(corners, corners[1:]):
        assert before.end_m <= after.start_m
        assert before.start_m < before.apex_m < before.end_m
    assert [corner.number for corner in corners] == list(range(1, len(corners) + 1))
    assert all(corner.prominence_kmh >= tl.PROM_MIN_KMH for corner in corners)


def test_flat_out_kinks_are_not_corners(traces):
    """Every corner must be one the driver *did something about*: a brake application or a real lift.

    Measured on lap 3: 73 windows, 34 with a brake application and 39 lift corners, and in every one of
    them the throttle drops below 0.95 somewhere between the entry and the apex. A kink taken at full
    throttle is not a corner: the loss in it (if any) is attributed to the stretch between corners,
    which is why it can be dropped without breaking the sum.
    """
    lap3 = traces[3]
    corners = tl.find_corners(lap3)
    for corner in corners:
        low, _ = lap3.value_range("speed_kmh", corner.start_m, corner.end_m)
        high = lap3.value_max("speed_kmh", corner.start_m, corner.end_m)
        assert high - low >= tl.PROM_MIN_KMH - 1e-6, corner.number
        approached = [value for value in
                      (lap3.at("throttle", corner.start_m + index * 2.0)
                       for index in range(int((corner.apex_m - corner.start_m) / 2.0) + 1))
                      if value is not None]
        braked = corner.brake_point_m is not None
        assert braked or (approached and min(approached) < tl.THR_PICKUP), corner.number
    # the flat-out stretch: the throttle sits at 1.0 from 22 373.7 m for 1 981 m to 24 354.3 m, and no
    # corner *apex* is anywhere inside it (corner 70's apex is at 22 373.7, the lift that ends its
    # entry, and its exit runs 82 m into the gas — that is the exit of the corner before the straight)
    inside = [corner for corner in corners
              if 22_376.0 < corner.apex_m < 24_354.0]
    assert inside == []


def test_numbers_are_the_same_corner_on_every_lap(lap1_vs_3, lap2_vs_3):
    """Corner #k is the same stretch of track in every report of the session: the windows come from
    the reference lap's table, never from the lap being explained."""
    by_number_1 = {corner.number: (corner.window.start_m, corner.window.apex_m)
                   for corner in lap1_vs_3.corners}
    by_number_2 = {corner.number: (corner.window.start_m, corner.window.apex_m)
                   for corner in lap2_vs_3.corners}
    shared = set(by_number_1) & set(by_number_2)
    assert len(shared) > 60
    for number in shared:
        assert by_number_1[number] == by_number_2[number]


# -- what the numbers say ------------------------------------------------------------------------


def test_lap2_headline_numbers(lap2_vs_3):
    lap2_vs_3.additivity()
    assert lap2_vs_3.total_delta_s == pytest.approx(12.357, abs=0.01)
    top = lap2_vs_3.top(1)[0]
    assert top.number == 4                       # the Arena, entry 1256 m / apex 1366 m
    assert top.time_lost_s == pytest.approx(1.784, abs=0.01)
    assert top.min_speed_kmh - top.reference_min_speed_kmh == pytest.approx(-28.3, abs=0.5)
    assert top.gear_at_apex == 0                 # neutral
    tiled = lap2_vs_3.top(1, tiled=True)[0]
    assert tiled.number == 4 and tiled.tiled_time_lost_s == pytest.approx(6.239, abs=0.02)


def test_lap1_the_pit_lane_is_outside_the_domain(lap1_vs_3):
    assert lap1_vs_3.delta.distance_m[0] == pytest.approx(872.0)
    assert lap1_vs_3.total_delta_s == pytest.approx(3.668, abs=0.01)
    assert lap1_vs_3.top(1)[0].number == 28


def test_best_lap_is_not_the_25_second_fragment(traces):
    best = tl.best_lap(list(traces.values()))
    assert best.number == 3
    # session.json calls lap 4 "timed"/"valid"; its own distance says 836.9 m of 25 389 m
    assert traces[4].span_m < 1_000
    assert traces[4] not in tl.complete_laps(list(traces.values()))


# -- degrading (§13 D1, D2) -----------------------------------------------------------------------


def _strip(trace, channel: str):
    channels = {name: list(values) for name, values in trace.channels.items()}
    channels[channel] = [None] * len(channels[channel])
    return tl.LapTrace(number=trace.number, path=trace.path + f"!-{channel}", s=list(trace.s),
                       t=list(trace.t), t_recorded=list(trace.t_recorded), channels=channels,
                       recorded_s=trace.recorded_s, pause_s=trace.pause_s, lap_type=trace.lap_type,
                       valid=trace.valid, track_length_m=trace.track_length_m, rows=trace.rows)


def test_missing_throttle_degrades_to_no_pickup(traces):
    other = _strip(traces[2], "throttle")
    reference = _strip(traces[3], "throttle")
    comparison = tl.compare(reference, other)
    assert any("throttle:absent" in item for item in comparison.unsupported)
    assert all(corner.throttle_pickup_m is None for corner in comparison.corners)
    # the seconds are still right: the curve does not use the throttle channel
    assert abs(comparison.additivity()["residual_partition_s"]) < 1e-9
    assert comparison.total_delta_s == pytest.approx(12.357, abs=0.01)


def test_missing_geometry_degrades_to_no_line_offset(traces):
    reference = _strip(_strip(traces[3], "x_m"), "z_m")
    other = _strip(_strip(traces[2], "x_m"), "z_m")
    comparison = tl.compare(reference, other)
    assert comparison.delta.line_offset_m == []
    assert any("line_offset:absent" in item for item in comparison.unsupported)
    assert all(corner.line_offset_m is None for corner in comparison.corners)


def test_contract_shapes_for_the_page(traces):
    from core.contract import CornerReport, DeltaCurve, LapAnalysis

    comparison = tl.compare(traces[3], traces[2])
    analysis = comparison.to_contract()
    assert isinstance(analysis, LapAnalysis)
    assert isinstance(analysis.delta, DeltaCurve)
    assert len(analysis.delta.distance_m) == len(analysis.delta.delta_s) == len(comparison.delta.delta_s)
    assert len(analysis.delta.line_offset_m) == len(analysis.delta.distance_m)
    assert len(analysis.corners) == 73
    corner = analysis.corners[0]
    assert isinstance(corner, CornerReport)
    assert set(corner.zones) == {"braking", "apex", "exit"}
    assert isinstance(analysis.unsupported, list)
    zone = corner.zones["apex"]
    assert zone.time_lost_s is not None and "ref_min_speed_kmh" in zone.metrics
