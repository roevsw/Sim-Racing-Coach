"""Exact closed circuits for the detector tests: positions are analytic, so the lap closes to 1e-13.

Every builder here returns lap-file rows in the CONTRACT.md §2 shape (the channels `corners.py`
reads), and every one of them is *closed by construction*: index 0 follows index n-1 exactly, which
is what a lap is.  The seam (where the start/finish line falls) is a parameter, because the detector
must not care where it falls.
"""
from __future__ import annotations

import math

import numpy as np


def _rows(s: np.ndarray, x: np.ndarray, z: np.ndarray, kappa: np.ndarray,
          *, speed_kmh: float = 100.0, brake=None, throttle=None) -> list[dict]:
    v = speed_kmh / 3.6
    brake = np.zeros_like(s) if brake is None else brake
    throttle = np.ones_like(s) if throttle is None else throttle
    return [
        {
            "t_s": float(d) / v,
            "lap_dist_m": float(d),
            "x_m": float(x[i]),
            "y_m": 0.0,
            "z_m": float(z[i]),
            "speed_kmh": speed_kmh,
            "throttle": float(throttle[i]),
            "brake": float(brake[i]),
            "clutch": 0.0,
            "steering": float(-kappa[i] * 2.7),
            "gear": 4,
            "rpm": 9000.0,
            "max_rpm": 12000.0,
            "lat_g": float(kappa[i] * v * v / 9.81),
            "long_g": 0.0,
            "yaw_rate_dps": float(math.degrees(kappa[i] * v)),
            "lap_valid": 1,
        }
        for i, d in enumerate(s)
    ]


def _rephase(rows: list[dict], start_m: int) -> list[dict]:
    """The same circuit driven from a start/finish line `start_m` metres further on."""
    n = len(rows)
    out = []
    for j in range(n):
        row = dict(rows[(j + start_m) % n])
        row["lap_dist_m"] = float(j)
        row["t_s"] = float(j) / (float(rows[0]["speed_kmh"]) / 3.6)
        out.append(row)
    return out


def _from_curvature(pieces: list[tuple[float, float]], *, speed_kmh: float = 100.0) -> list[dict]:
    """Integrate an exact curvature-by-arc-length profile into a closed line.

    The position is integrated analytically per piece (straight, or circular arc of the given
    radius), so a closed curvature profile produces a line that closes to floating point rather
    than to the O(1/n) error of a cumulative sum of 1 m steps.
    """
    s_values: list[float] = []
    kappa: list[float] = []
    positions: list[tuple[float, float]] = []
    x = z = 0.0
    heading = 0.0
    s = 0.0
    for length, curvature in pieces:
        n = int(round(length))
        for _ in range(n):
            s_values.append(s)
            kappa.append(curvature)
            positions.append((x, z))
            x += math.cos(heading)
            z += math.sin(heading)
            heading += curvature
            s += 1.0
    return _rows(np.array(s_values), np.array([p[0] for p in positions]),
                 np.array([p[1] for p in positions]), np.array(kappa), speed_kmh=speed_kmh)


def circle_rows(radius_m: float, *, start_m: int = 0, speed_kmh: float = 100.0) -> list[dict]:
    """A closed circle: one bend of 360 degrees and no straight at all."""
    length = int(round(2.0 * math.pi * radius_m))
    s = np.arange(length, dtype=float)
    heading = start_m / radius_m + s / radius_m
    x = radius_m * np.cos(heading)
    z = radius_m * np.sin(heading)
    return _rows(s, x, z, np.full(length, 1.0 / radius_m), speed_kmh=speed_kmh)


def stadium_rows(radius_m: float, straight_m: float, *, start_m: int = 0,
                 speed_kmh: float = 100.0) -> list[dict]:
    """Straight, left semicircle, straight, left semicircle — two corners, two straights."""
    half = straight_m / 2.0
    rows = _from_curvature([(half, 0.0), (math.pi * radius_m, 1.0 / radius_m), (straight_m, 0.0),
                            (math.pi * radius_m, 1.0 / radius_m), (half, 0.0)], speed_kmh=speed_kmh)
    return _rephase(rows, start_m) if start_m else rows


def oval_rows(slow_radius_m: float, fast_radius_m: float, straight_m: float = 200.0,
              *, start_m: int = 0) -> list[dict]:
    """A real oval: a tight corner at one end and a fast one at the other."""
    rows = _from_curvature([(straight_m / 2.0, 0.0), (math.pi * slow_radius_m, 1.0 / slow_radius_m),
                            (straight_m, 0.0), (math.pi * fast_radius_m, 1.0 / fast_radius_m),
                            (straight_m / 2.0, 0.0)])
    return _rephase(rows, start_m) if start_m else rows


def figure_eight_rows(radius_m: float = 40.0, *, start_m: int = 0) -> list[dict]:
    """Two tangent circles: a left loop and a right loop that meet at one point of the line.

    The line touches itself at the tangent point, so that point of the map is driven twice at two
    different distances — a circle cannot fake that, and a distance band around 0 m cannot tell the
    two apart.
    """
    length = int(round(2.0 * math.pi * radius_m))
    s: list[float] = []
    x: list[float] = []
    z: list[float] = []
    kappa: list[float] = []
    # loop 1: centre (-r, 0), CCW, starting at the tangent point (0, 0) heading +z
    for i in range(length):
        phi = 2.0 * math.pi * i / length
        s.append(float(i))
        x.append(-radius_m + radius_m * math.cos(phi))
        z.append(radius_m * math.sin(phi))
        kappa.append(1.0 / radius_m)
    # loop 2: centre (+r, 0), CW, from the tangent point back to it
    for i in range(length):
        phi = math.pi - 2.0 * math.pi * i / length
        s.append(float(length + i))
        x.append(radius_m + radius_m * math.cos(phi))
        z.append(radius_m * math.sin(phi))
        kappa.append(-1.0 / radius_m)
    rows = _rows(np.array(s), np.array(x), np.array(z), np.array(kappa))
    return _rephase(rows, start_m) if start_m else rows


def braked_corner_rows(radius_m: float = 50.0, straight_m: float = 400.0,
                       brake_from_m: int | None = None) -> list[dict]:
    """One corner with a real braking episode in front of it (or none at all)."""
    rows = stadium_rows(radius_m, straight_m)
    if brake_from_m is None:
        return rows
    brake = np.zeros(len(rows))
    for row in rows:
        if brake_from_m <= row["lap_dist_m"] < brake_from_m + 120:
            brake[int(row["lap_dist_m"])] = 0.9
    return _rows(np.array([r["lap_dist_m"] for r in rows]),
                 np.array([r["x_m"] for r in rows]), np.array([r["z_m"] for r in rows]),
                 np.array([-r["steering"] / 2.7 for r in rows]), brake=brake)
