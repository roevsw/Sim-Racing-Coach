"""Condition labels: conditions never split a session, but every lap is
labelled, and bests are kept per label (CONTRACT Appendix C)."""

from __future__ import annotations

from typing import Sequence

from core.contract import CONDITION_COLUMNS

WET_RAIN = 0.15
DAMP_RAIN = 0.02
SNOW = 0.05
TEMP_BANDS = ((10.0, "cold"), (20.0, "cool"), (30.0, "mild"), (float("inf"), "hot"))


def _values(rows: Sequence[dict], name: str) -> list[float]:
    return [float(row[name]) for row in rows if row.get(name) is not None]


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else 0.5 * (ordered[mid - 1] + ordered[mid])


def temperature_band(track_temp_c: float | None) -> str | None:
    if track_temp_c is None:
        return None
    for limit, label in TEMP_BANDS:
        if track_temp_c < limit:
            return label
    return None


def weather_label(rain_density: float | None, snow_density: float | None) -> str:
    """One sample's weather. Either channel may be absent on its own."""
    if snow_density is not None and snow_density >= SNOW:
        return "snow"
    if rain_density is None:
        # snow density 0 with no rain channel still means "no precipitation reported"
        return "dry" if snow_density is not None else "unknown"
    if rain_density >= WET_RAIN:
        return "wet"
    if rain_density >= DAMP_RAIN:
        return "damp"
    return "dry"


def summarise(rows: Sequence[dict]) -> dict:
    """The conditions of one lap, taken from its rows. Absent channels stay absent."""
    rain_max = max(_values(rows, "rain_density"), default=None)
    snow_max = max(_values(rows, "snow_density"), default=None)
    track_temp = _median(_values(rows, "track_temp_c"))
    compounds = [row.get("tyre_compound_code_fl") for row in rows
                 if row.get("tyre_compound_code_fl") is not None]
    compound = None
    if compounds:
        compound = max(set(compounds), key=compounds.count)

    # a condition that changes inside a lap is recorded, not smoothed away. Walk the rows: pairing
    # two independently collected columns silently produced "mixed" whenever one of them was absent.
    labels = set()
    for row in rows:
        rain = row.get("rain_density")
        snow = row.get("snow_density")
        if rain is None and snow is None:
            continue
        labels.add(weather_label(rain, snow))
    if not labels:
        label = "unknown"
    elif len(labels) == 1:
        label = next(iter(labels))
    else:
        label = "mixed"

    return {
        "label": label,
        "weather": label,
        "temp_band": temperature_band(track_temp),
        "air_temp_c": _median(_values(rows, "air_temp_c")),
        "track_temp_c": track_temp,
        "rain_max": rain_max,
        "snow_max": snow_max,
        "compound": compound,
    }


def condition_key(session: dict, lap: dict) -> str:
    """The identity a best lap is kept under: car + track + layout + condition."""
    conditions = lap.get("conditions") or {}
    return "|".join(str(part or "unknown") for part in (
        session.get("game"), session.get("track"), session.get("layout"),
        session.get("car"), conditions.get("label"), conditions.get("temp_band"),
    ))
