"""Synthetic sessions with known ground truth (CONTRACT.md §5).

A closed loop is built from a radial modulation (guaranteed to close), a speed profile is derived
from curvature with lateral, braking and traction limits, and the result is sampled at 60 Hz. The
corners are therefore *known* — their distance, radius and direction — which is what makes these
fixtures useful for testing corner detection and delta timing later.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from core.contract import CANONICAL_COLUMNS, SessionMeta
from ingest.recorder import Recorder
from core.contract import Frame

G = 9.81
WHEEL_RADIUS_M = 0.33


@dataclass
class SyntheticTrack:
    """A closed circuit: a jittered polygon whose corners are rounded by smoothing.

    `corners` corners of roughly `corner_radius_m` are separated by straights, which makes the
    eight-odd kilometres of a short circuit and the twenty of the Nordschleife produce similar
    average speeds. The shape is deterministic in `seed`.
    """

    name: str
    layout: str
    length_m: float
    seed: int
    corners: int = 60
    corner_radius_m: float = 45.0
    jitter: float = 0.22
    elevation_m: float = 12.0

    def raw_polygon(self) -> list[tuple[float, float]]:
        import random

        rng = random.Random(self.seed)
        n = self.corners
        points = []
        for i in range(n):
            radius = 1.0 + self.jitter * (rng.random() - 0.5)
            if i % 4 == 2:
                radius *= 0.70   # pull a vertex inward: a chicane, which turns both ways
            angle = 2 * math.pi * i / n
            points.append((radius * math.cos(angle), radius * math.sin(angle)))
        return points

    def points(self, step_m: float = 2.0) -> list[tuple[float, float]]:
        poly = self.raw_polygon()
        n = len(poly)
        perimeter = sum(_dist(poly[i], poly[(i + 1) % n]) for i in range(n))
        scale = self.length_m / perimeter
        dense: list[tuple[float, float]] = []
        for i in range(n):
            a, b = poly[i], poly[(i + 1) % n]
            length = _dist(a, b) * scale
            count = max(1, int(length / step_m))
            for k in range(count):
                f = k / count
                dense.append(((a[0] + (b[0] - a[0]) * f) * scale, (a[1] + (b[1] - a[1]) * f) * scale))
        window = max(1, int(self.corner_radius_m / step_m))
        smoothed = _smooth_circular(dense, window)
        # smoothing shortens the loop; rescale so the file's lap length is the requested one
        perimeter = sum(_dist(smoothed[i], smoothed[(i + 1) % len(smoothed)]) for i in range(len(smoothed)))
        if perimeter > 0:
            factor = self.length_m / perimeter
            smoothed = [(x * factor, y * factor) for x, y in smoothed]
        return smoothed


def _smooth_circular(points: list[tuple[float, float]], window: int) -> list[tuple[float, float]]:
    n = len(points)
    if window < 2:
        return points
    out = []
    for i in range(n):
        xs = ys = 0.0
        for j in range(-window, window + 1):
            x, y = points[(i + j) % n]
            xs += x
            ys += y
        span = 2 * window + 1
        out.append((xs / span, ys / span))
    return out


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _curvature(pts: list[tuple[float, float]]) -> list[float]:
    n = len(pts)
    kappa = [0.0] * n
    for i in range(n):
        a, b, c = pts[(i - 1) % n], pts[i], pts[(i + 1) % n]
        ab = _dist(a, b)
        bc = _dist(b, c)
        ca = _dist(c, a)
        area2 = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
        if ab * bc * ca == 0:
            continue
        magnitude = 2 * area2 / (ab * bc * ca)   # 4*area/(a*b*c)
        cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        kappa[i] = magnitude if cross < 0 else -magnitude  # positive = left turn (CCW)
    return kappa


def speed_profile(pts: list[tuple[float, float]], kappa: list[float], *, v_max: float, lat_g: float,
                  accel_g: float, brake_g: float, iterations: int = 3) -> tuple[list[float], list[float]]:
    n = len(pts)
    ds = [_dist(pts[i], pts[(i + 1) % n]) for i in range(n)]
    v = [v_max] * n
    for i, k in enumerate(kappa):
        limit = math.sqrt(lat_g * G / abs(k)) if abs(k) > 1e-9 else v_max
        v[i] = min(v_max, limit)
    for _ in range(iterations):
        for i in range(n - 1, -1, -1):
            nxt = v[(i + 1) % n]
            v[i] = min(v[i], math.sqrt(nxt * nxt + 2 * brake_g * G * ds[i]))
        for i in range(n):
            prev = v[(i - 1) % n]
            v[i] = min(v[i], math.sqrt(prev * prev + 2 * accel_g * G * ds[(i - 1) % n]))
    return v, ds


def simulate(track: SyntheticTrack, *, laps: int = 3, spin_lap: int | None = None,
             pit_lap: int | None = None, v_max_kmh: float = 290.0, lat_g: float = 1.45,
             accel_g: float = 0.55, brake_g: float = 1.15, hz: float = 60.0,
             conditions: dict | None = None) -> list[dict]:
    """Rows for `laps` laps, sampled at `hz`.

    Speed, distance and time are integrated from the same profile, so `lap_dist_m` and `speed_kmh`
    can never disagree: a slow lap or a spin is a *slower speed profile*, not a rescaled clock. `t_s`
    is session-relative and monotonic across laps (CONTRACT R1).
    """
    pts = track.points()
    kappa = _curvature(pts)
    v, ds = speed_profile(pts, kappa, v_max=v_max_kmh / 3.6, lat_g=lat_g, accel_g=accel_g, brake_g=brake_g)
    n = len(pts)
    s_cum = [0.0]
    for i in range(n):
        s_cum.append(s_cum[-1] + ds[i])
    length = s_cum[-1]

    rows: list[dict] = []
    clock = 0.0
    for lap in range(1, laps + 1):
        speed_lap = list(v)
        if pit_lap == lap:
            speed_lap = [x * 0.72 for x in speed_lap]
        if spin_lap == lap:
            for i in range(n):
                if 0.45 * length <= s_cum[i] <= 0.55 * length:
                    speed_lap[i] = min(speed_lap[i], 9.0)

        t_at = [0.0] * (n + 1)
        s_at = [0.0] * (n + 1)
        for i in range(n):
            t_at[i + 1] = t_at[i] + ds[i] / max(speed_lap[i], 1.0)
            s_at[i + 1] = s_at[i] + ds[i]
        lap_time = t_at[n]

        for k in range(int(round(lap_time * hz))):
            local_t = k / hz
            s = _interp_time(t_at, s_at, local_t)
            i = _index_at(s_at, s)
            speed = speed_lap[i]
            k_here = kappa[i]
            accel = (speed_lap[(i + 1) % n] - speed_lap[(i - 1) % n]) / (2 * ds[i] / max(speed_lap[i], 1.0))
            throttle = min(1.0, max(0.0, accel / (accel_g * G))) if accel > 0 else 0.0
            brake = min(1.0, max(0.0, -accel / (brake_g * G)))
            if pit_lap == lap:
                throttle *= 0.6
            # kappa>0 is a left turn and R3 makes positive steering a right turn, so the sign flips
            steering = max(-1.0, min(1.0, -k_here * 2.6 * 4.0))
            gear = _gear(speed)
            rpm = _rpm(speed, gear)
            lat = speed * speed * k_here / G
            longitudinal = accel / G
            tyre_base = 80.0 + 12.0 * abs(lat)
            left_bias = 4.0 * max(0.0, lat)
            right_bias = 4.0 * max(0.0, -lat)
            row = {
                "t_s": clock + local_t,
                "lap": lap,
                "lap_dist_m": s,
                "x_m": pts[i][0],
                "y_m": track.elevation_m * math.sin(2 * math.pi * s / length),
                "z_m": pts[i][1],
                "speed_kmh": speed * 3.6,
                "throttle": throttle,
                "brake": brake,
                "clutch": 0.0 if speed > 3 else 1.0,
                "steering": steering,
                "gear": gear,
                "rpm": rpm,
                "max_rpm": 8200.0,
                "lat_g": lat,
                "long_g": longitudinal,
                "yaw_rate_dps": math.degrees(speed * k_here),
                "wheel_rps_fl": speed / (2 * math.pi * WHEEL_RADIUS_M),
                "wheel_rps_fr": speed / (2 * math.pi * WHEEL_RADIUS_M),
                "wheel_rps_rl": speed / (2 * math.pi * WHEEL_RADIUS_M) * 1.02,
                "wheel_rps_rr": speed / (2 * math.pi * WHEEL_RADIUS_M) * 1.02,
                "fuel_l": max(0.0, 60.0 - 0.045 * (clock + local_t)),
                "lap_valid": 0 if spin_lap == lap else 1,
            }
            row.update(_conditions(conditions))
            for wheel, side in (("fl", 1), ("fr", -1), ("rl", 1), ("rr", -1)):
                bias = left_bias if side > 0 else right_bias
                row[f"tyre_temp_{wheel}_c"] = tyre_base + bias
                row[f"tyre_temp_{wheel}_in_c"] = tyre_base + bias + 6.0
                row[f"tyre_temp_{wheel}_out_c"] = tyre_base + bias - 4.0
                row[f"tyre_temp_{wheel}_mid_c"] = tyre_base + bias + 1.0
                row[f"tyre_wear_{wheel}"] = min(1.0, 0.02 + 0.004 * (lap - 1) + 0.00002 * local_t)
            rows.append(row)
        clock += lap_time
    return rows


CONDITIONS_DRY = {
    "air_temp_c": 12.0, "track_temp_c": 18.0, "rain_density": 0.0, "snow_density": 0.0,
    "wind_speed": 2.0, "wind_dir_x": 1.0, "wind_dir_y": 0.0, "cloud_brightness": 3.0,
    "terrain_fl": 0, "terrain_fr": 0, "terrain_rl": 0, "terrain_rr": 0,
    "tyre_compound_code_fl": 1, "tyre_compound_code_fr": 1,
    "tyre_compound_code_rl": 1, "tyre_compound_code_rr": 1,
    "brake_bias": 0.44, "abs_setting": None, "tc_setting": None,
    "aero_damage": 0.0, "engine_damage": 0.0,
    "brake_damage_fl": 0.0, "brake_damage_fr": 0.0, "brake_damage_rl": 0.0, "brake_damage_rr": 0.0,
    "suspension_damage_fl": 0.0, "suspension_damage_fr": 0.0,
    "suspension_damage_rl": 0.0, "suspension_damage_rr": 0.0,
}


def _conditions(overrides: dict | None) -> dict:
    merged = dict(CONDITIONS_DRY)
    if overrides:
        merged.update(overrides)
    return merged


def _interp_time(t_at: list[float], s_at: list[float], t: float) -> float:
    t = t % t_at[-1]
    lo, hi = 0, len(t_at) - 1
    while lo < hi - 1:
        mid = (lo + hi) // 2
        if t_at[mid] <= t:
            lo = mid
        else:
            hi = mid
    span = t_at[hi] - t_at[lo] or 1.0
    return s_at[lo] + (s_at[hi] - s_at[lo]) * (t - t_at[lo]) / span


def _index_at(s_at: list[float], s: float) -> int:
    lo, hi = 0, len(s_at) - 1
    while lo < hi - 1:
        mid = (lo + hi) // 2
        if s_at[mid] <= s:
            lo = mid
        else:
            hi = mid
    return min(lo, len(s_at) - 2)


def _gear(speed_ms: float) -> int:
    breaks = [0, 12, 20, 29, 38, 48, 60, 74]
    for gear in range(1, len(breaks)):
        if speed_ms < breaks[gear]:
            return gear
    return len(breaks)


def _rpm(speed_ms: float, gear: int) -> float:
    return min(8200.0, 2200.0 + speed_ms * 120.0 / gear)


def write_session(base: Path, track: SyntheticTrack, *, game: str = "AMS2", car: str = "F-HIT G1",
                  car_class: str = "F-HIT", laps: int = 3, spin_lap: int | None = None,
                  pit_lap: int | None = None, hz: float = 60.0,
                  conditions: dict | None = None, stream: bool = True,
                  worker: bool | None = None) -> Path:
    """A whole synthetic session, recorded through the real `Recorder`.

    `stream=True` writes the v0.3.23 shape (text lap file, its store, and `raw.csv.gz`), which is what
    a drive recorded before G55 looks like and what most fixtures want; `stream=False` writes the
    record the app records now (one block-appended binary file per lap, `ingest.facts_worker` for the
    facts), which is what a test of the new shape asks for.
    """
    rows = simulate(track, laps=laps, spin_lap=spin_lap, pit_lap=pit_lap, hz=hz, conditions=conditions)
    meta = SessionMeta(
        track=track.name, layout=track.layout, car=car, car_class=car_class,
        date_utc="2026-01-01T00:00:00Z", game=game, source="synthetic",
        sample_hz=hz, track_length_m=track.length_m,
    )
    channels = {
        "game": game, "source": "synthetic", "sample_hz": hz, "distance_source": "synthetic",
        "channels": {name: True for name in CANONICAL_COLUMNS[1:]},
        "wheel_rps_unit": "rev_per_s_synthetic", "gravity_m_s2": G,
        "steering_sign_applied": 1, "note": "synthetic fixture with known ground truth",
    }
    recorder = Recorder(base, meta, channels, stream=stream, worker=worker)
    for row in rows:
        frame = Frame(t_s=row["t_s"], values={k: v for k, v in row.items() if k not in ("t_s", "lap")}, lap=row["lap"])
        # laps are cut by the distance wrap, which is exactly what a synthetic lap provides
        recorder.add(frame)
    return recorder.close().root


#: The fixtures library: two tracks, a spin, a pit stop, two car classes.
FIXTURES: tuple[dict, ...] = (
    {"name": "nordschleife_24h", "date": "2026-01-01T00:00:00Z",
     "track": SyntheticTrack("Nurburgring_2020", "Nordschleife_2025_24hr", 25_389.48, 7, corners=55, corner_radius_m=100.0),
     "laps": 2, "car": "Formula HiTech Gen1 Model3", "car_class": "F-Hitech_Gen1"},
    {"name": "short_wet", "date": "2026-01-01T00:06:00Z",
     "track": SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=12, corner_radius_m=20.0),
     "laps": 2, "car": "Formula HiTech Gen1 Model3", "car_class": "F-Hitech_Gen1",
     "conditions": {"rain_density": 0.35, "track_temp_c": 8.0, "air_temp_c": 7.0,
                    "tyre_compound_code_fl": 2, "tyre_compound_code_fr": 2,
                    "tyre_compound_code_rl": 2, "tyre_compound_code_rr": 2}},
    {"name": "nordschleife_fast", "date": "2026-01-01T00:00:00Z", "track": SyntheticTrack("Nuerburgring Nordschleife", "Nordschleife", 20_832.0, 7, corners=60, corner_radius_m=70.0), "laps": 2, "car": "F-HIT G1", "car_class": "F-HIT"},
    {"name": "nordschleife_slow", "date": "2026-01-01T00:01:00Z", "track": SyntheticTrack("Nuerburgring Nordschleife", "Nordschleife", 20_832.0, 7, corners=60, corner_radius_m=70.0), "laps": 1, "car": "F-HIT G1", "car_class": "F-HIT", "slow": True},
    {"name": "short_fast", "date": "2026-01-01T00:02:00Z", "track": SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=12, corner_radius_m=20.0), "laps": 3, "car": "F-HIT G1", "car_class": "F-HIT"},
    {"name": "short_spin", "date": "2026-01-01T00:03:00Z", "track": SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=12, corner_radius_m=20.0), "laps": 2, "spin_lap": 2, "car": "GT3 Example", "car_class": "GT3"},
    {"name": "short_out", "date": "2026-01-01T00:05:00Z", "track": SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=12, corner_radius_m=20.0), "laps": 2, "start_mid_lap": True, "car": "F-HIT G1", "car_class": "F-HIT"},
    {"name": "short_pit", "date": "2026-01-01T00:04:00Z", "track": SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=12, corner_radius_m=20.0), "laps": 2, "pit_lap": 2, "end_early": True, "car": "GT3 Example", "car_class": "GT3"},
)


def write_fixtures(base: Path) -> list[Path]:
    written = []
    for spec in FIXTURES:
        track = spec["track"]
        laps = spec["laps"]
        if spec.get("slow"):
            rows = simulate(track, laps=laps, v_max_kmh=200.0, lat_g=1.15, brake_g=0.9)
        else:
            rows = simulate(track, laps=laps, spin_lap=spec.get("spin_lap"), pit_lap=spec.get("pit_lap"),
                            conditions=spec.get("conditions"))
        if spec.get("start_mid_lap"):
            rows = [row for row in rows
                    if not (row["lap"] == 1 and row["lap_dist_m"] < 0.40 * track.length_m)]
        if spec.get("end_early"):
            last = max(row["lap"] for row in rows)
            rows = [row for row in rows
                    if not (row["lap"] == last and row["lap_dist_m"] > 0.90 * track.length_m)]
        meta = SessionMeta(
            track=track.name, layout=track.layout, car=spec["car"], car_class=spec["car_class"],
            date_utc=spec.get("date", "2026-01-01T00:00:00Z"), game="AMS2", source="synthetic",
            sample_hz=60.0, track_length_m=track.length_m,
        )
        channels = {
            "game": "AMS2", "source": "synthetic", "sample_hz": 60.0, "distance_source": "synthetic",
            "channels": {name: True for name in CANONICAL_COLUMNS[1:]},
            "compound_codes": {"Slick D (Soft)": 1, "Wet": 2},
            "wheel_rps_unit": "rev_per_s_synthetic", "gravity_m_s2": G,
            "steering_sign_applied": 1, "fixture": spec["name"],
        }
        recorder = Recorder(Path(base), meta, channels)
        for row in rows:
            recorder.add(Frame(t_s=row["t_s"], values={k: v for k, v in row.items() if k not in ("t_s", "lap")}, lap=row["lap"]))
        written.append(recorder.close().root)
    return written


if __name__ == "__main__":
    import sys

    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("fixtures")
    for path in write_fixtures(target):
        print(path)
