"""The track as SimHub's own map file has it, and the two dots that move along it.

SimHub keeps one outline per track and layout in
`C:\\Program Files (x86)\\SimHub\\PluginsData\\Automobilista2\\MapRecordsCloud\\`. Each is a gzip of
JSON whose `CarCoordinates` holds one entry per recorded sample: `Value` is the car's position in the
game's own metres `[x, y, z]` and `p` is the fraction of the lap it was at. The file for the layout on
the rig holds 12 696 samples and says `SourceRecordsUsedCount: 106` — it is an outline averaged over
106 recorded laps, which is why it is smooth and why its own path is 25 100.2 m long for a track the
game states as 25 389.48 m.

That file is the only outline Sim Coach can draw *before* the first lap: its own outline is built from
a drive's positions, and a drive that has not happened has none. So this module reads SimHub's file,
fits it into the box the map element occupies in an overlay, and answers the one question an overlay
asks at speed: **which pixel is the car on** — and the same question for the ghost, which is where the
reference lap was at the same lap time.

What the dots *are* — their size, their colour, the shift-light behaviour the driver asked for — is
not geometry and is not here: it is `tools/overlay/led.py`, which writes the shipped items. The feed
imports this module only, and pays for one projection per track and one bisect per request.

What is measured here
---------------------
* the file for the rig's layout: 12 696 samples, `p` from 0 to 1 and never decreasing, 1.98 m between
  samples on average, ground plane 6 063.5 m by 6 353.2 m, height range 292.95 m. So `x` and `z` are
  the ground plane and `y` is height: the height never spans more than 300 m while the plane spans
  6 km, and the plane's own path length is 25 100 m against the 25 389 m track.
* the projected scale for the shipped box: 0.027702 px per metre, so the outline is 168.0 px wide and
  176.0 px deep in a 176 px drawing area, and it is 695.3 px long: 174 dots at 4 px spacing.
* `<track>` in the file name is the length in metres: the rig's file is `...-25389.482421875.shtl` and
  `session.json` for that drive states `track_length_m` 25389.482421875 for the same layout, so
  `find_for_length` matches on the trailing number rather than on a track name, which the two
  programs spell differently.

What is *not* measured, and is not claimed
------------------------------------------
SimHub's item stores no transform: `GeneratedMapItem`'s own fields are zoom factors (`BaseMapScale`,
`DisplayScale`) and styles, and `RenderImageWidth`/`RenderImageHeight` are the size of the bitmap it
draws (626.1 by 446.1 for a 300 by 310 box). Its own preview of this very file, at its own settings,
runs off the right and the bottom edge of the box. So this module does not try to reproduce SimHub's
pixels; it draws its own outline from the same file, in a box of its own, and the dots it draws are in
the same space as the outline because both come from here.

Which way up
------------
`+z` is drawn *down* the screen and `+x` to the right, which is a right-handed world with `y` up seen
from above. The other way round is a mirror image and cannot be told from the file; the two candidates
were compared with SimHub's own preview of the same file (how much of its drawn track is within 7 px of
this projection: 0.361 with `+z` down against 0.190 with `+z` up) and with its silhouette. That is
evidence, not proof: the rig must look at the map and say whether the long straight runs down the
right-hand side.

Cost
----
Nothing here is on the recording path. A feed builds one `Projection` per track — 12 696 samples read
from a gzip once, measured over eight reads at 14.1 ms at best and 19.1 ms median — and then
`Projection.at` costs a bisect and a lerp: 0.41 µs median, 0.53 µs at p95 over 20 000 calls. The whole
`map` block of an answer is 8.0 µs median and 21.9 µs at p95 over 3 000 calls, because it stats the one
file it remembered rather than searching the folders again.
"""

from __future__ import annotations

import bisect
import gzip
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence


class MapFileError(ValueError):
    """A map file that cannot be used, with the sentence a driver reads."""


# -------------------------------------------------------------------------------------------- geometry
@dataclass(frozen=True)
class Box:
    """A rectangle in an overlay's own pixels: its top-left corner, and its size."""

    left: float
    top: float
    width: float
    height: float

    def scaled(self, factor: float) -> "Box":
        return Box(self.left * factor, self.top * factor,
                   self.width * factor, self.height * factor)


#: The box the map occupies in the shipped map overlay, in that overlay's base pixels, and the
#: overlay's own size. One place, because two things must agree about it and cannot be allowed to
#: drift apart: the generator that writes the `.djson` (the outline and both dots are placed from it)
#: and the feed that answers the two dots' pixel positions at speed.
MAP_SIZE = (200.0, 200.0)
MAP_BOX = Box(left=6.0, top=6.0, width=188.0, height=188.0)

#: Room between the outline and the box's edge, so a dot near the edge is not clipped in half.
PAD_PX = 6.0

#: The little map on the run page, in the SVG pixels `core/serve.py`'s `_live_map_js` draws in: its
#: view box, the room it leaves at the edge, and the box the outline is fitted into. One place,
#: because the thinning below is measured in *that* page's pixels — a point every few pixels is what
#: makes a smooth line at 168 px — and a page that drew a different size would thin for the wrong one.
#: `tests/test_g21_live_map.py` pins these numbers to the ones the script carries.
PAGE_WIDTH = 168.0
PAGE_HEIGHT = 112.0
PAGE_PAD_PX = 7.0
PAGE_BOX = Box(left=0.0, top=0.0, width=PAGE_WIDTH, height=PAGE_HEIGHT)

#: How far apart the page's outline points are, in that page's pixels. Measured on the rig's own map
#: file: 159 points for the whole 25.4 km lap, and no point of that lap is further than 0.89 px from
#: the line those 159 points draw (`REPORT.md`) — the drive's own path is allowed 400 points.
PAGE_OUTLINE_SPACING_PX = 2.5
#: A ceiling for a file coarser than the spacing asks for, so one odd map cannot make a page's answer
#: megabytes: past this the spacing doubles and the walk is done again.
PAGE_OUTLINE_MAX_POINTS = 400
#: A corner sharper than this many degrees is always a point of the outline, whatever its spacing:
#: a five-sample map of a rectangle must reach the page as four corners, not four of its samples.
PAGE_CORNER_DEGREES = 12.0

#: The outline is drawn as a chain of dots this far apart. Their size, colour and behaviour are not
#: geometry and do not live here: `tools/overlay/led.py` draws them, and the feed never needs them.
DOT_SPACING_PX = 4.0


@dataclass(frozen=True)
class Track:
    """One map file's samples: the fraction of the lap, and the car's metres there."""

    fractions: tuple[float, ...]
    x: tuple[float, ...]
    z: tuple[float, ...]
    source: str = ""

    def __len__(self) -> int:
        return len(self.fractions)

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return min(self.x), max(self.x), min(self.z), max(self.z)

    def planar_length_m(self) -> float:
        """How long the averaged outline is: the sum of its segments in the ground plane."""
        return sum(math.hypot(self.x[i + 1] - self.x[i], self.z[i + 1] - self.z[i])
                   for i in range(len(self.x) - 1))

    def at(self, fraction: float) -> tuple[float, float]:
        """The metres `(x, z)` at `fraction` of the lap, clamped to the samples the file has.

        Between two samples the position is interpolated along the segment, which is what the car did
        between them: 1.98 m apart on average, so the error is the sagitta of a 1.98 m chord.
        """
        return self._at(fraction)

    def _at(self, fraction: float) -> tuple[float, float]:
        p = 0.0 if fraction < 0 else (1.0 if fraction > 1 else float(fraction))
        last = len(self.fractions) - 1
        index = bisect.bisect_right(self.fractions, p) - 1
        if index >= last:
            return self.x[last], self.z[last]
        if index < 0:
            return self.x[0], self.z[0]
        here, there = self.fractions[index], self.fractions[index + 1]
        span = there - here
        if span <= 0.0:
            return self.x[index], self.z[index]
        t = (p - here) / span
        return (self.x[index] + (self.x[index + 1] - self.x[index]) * t,
                self.z[index] + (self.z[index + 1] - self.z[index]) * t)


def read_shtl(path: str | Path) -> Track:
    """Read one `MapRecordsCloud` map file: a gzip of JSON, or plain JSON.

    Everything that is not a usable outline raises `MapFileError` with a sentence that names the
    sample and what was wrong with it, because a map that cannot be drawn must be said in words and
    not drawn as an empty box.
    """
    where = Path(path)
    try:
        raw = where.read_bytes()
    except OSError as exc:
        raise MapFileError(f"the map file {where.name} could not be read: {exc.strerror or exc}") from exc
    text: bytes | None = None
    if raw[:2] == b"\x1f\x8b":
        try:
            text = gzip.decompress(raw)
        except OSError as exc:
            raise MapFileError(f"the map file {where.name} is a gzip that will not open: {exc}") from exc
    else:
        text = raw
    try:
        document = json.loads(text)
    except (ValueError, UnicodeDecodeError) as exc:
        raise MapFileError(f"the map file {where.name} is not JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise MapFileError(f"the map file {where.name} is not a JSON object")
    samples = document.get("CarCoordinates")
    if not isinstance(samples, list):
        raise MapFileError(f"the map file {where.name} has no CarCoordinates list")
    if len(samples) < 2:
        raise MapFileError(f"the map file {where.name} holds {len(samples)} sample(s): "
                           f"an outline needs at least two")
    fractions: list[float] = []
    xs: list[float] = []
    zs: list[float] = []
    for index, sample in enumerate(samples):
        if not isinstance(sample, dict):
            raise MapFileError(f"sample {index} of {where.name} is not an object")
        value = sample.get("Value")
        fraction = sample.get("p")
        if (not isinstance(value, (list, tuple)) or len(value) < 3
                or not all(isinstance(number, (int, float)) for number in value[:3])):
            raise MapFileError(f"sample {index} of {where.name} has no [x, y, z] position")
        if not isinstance(fraction, (int, float)) or not 0.0 <= float(fraction) <= 1.0:
            raise MapFileError(f"sample {index} of {where.name} has no lap fraction between 0 and 1")
        if fractions and float(fraction) < fractions[-1]:
            raise MapFileError(f"sample {index} of {where.name} goes back up the lap: "
                               f"p is {fraction} after {fractions[-1]}")
        fractions.append(float(fraction))
        xs.append(float(value[0]))
        zs.append(float(value[2]))
    if fractions[0] > 0.001 or fractions[-1] < 0.999:
        raise MapFileError(
            f"the map file {where.name} covers only {fractions[0]:.3f} to {fractions[-1]:.3f} of the "
            f"lap: a fraction of the lap could not be drawn on it")
    return Track(tuple(fractions), tuple(xs), tuple(zs), source=str(where))


@dataclass(frozen=True)
class Projection:
    """A `Track` fitted into a `Box`: one scale for both axes, and no rotation.

    Uniform scale, because a map that stretched one axis would put the corners in the wrong place, and
    no rotation, because the file is already in the game's own axes.
    """

    track: Track
    box: Box
    scale: float           # pixels per metre
    ox: float              # pixels at world x = 0
    oz: float              # pixels at world z = 0, growing down the screen

    def pixel(self, x: float, z: float) -> tuple[float, float]:
        return self.ox + self.scale * x, self.oz + self.scale * z

    def at(self, fraction: float) -> tuple[float, float]:
        x, z = self.track.at(fraction)
        return self.pixel(x, z)

    def polyline(self) -> list[tuple[float, float]]:
        scale, ox, oz = self.scale, self.ox, self.oz
        return [(ox + scale * x, oz + scale * z) for x, z in zip(self.track.x, self.track.z)]

    def outline_dots(self, spacing_px: float = DOT_SPACING_PX) -> list[tuple[float, float]]:
        """The outline as dots a fixed number of pixels apart, so its look does not depend on scale."""
        points = self.polyline()
        if not points or spacing_px <= 0:
            return points
        dots = [points[0]]
        carried = 0.0
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            length = math.hypot(x1 - x0, y1 - y0)
            if length <= 0.0:
                continue
            walked = 0.0
            while True:
                needed = spacing_px - carried
                if needed > length - walked:
                    carried += length - walked
                    break
                walked += needed
                carried = 0.0
                share = walked / length
                dots.append((x0 + (x1 - x0) * share, y0 + (y1 - y0) * share))
        return dots


def project(track: Track, box: Box = MAP_BOX, *, pad_px: float = PAD_PX) -> Projection:
    """Fit `track` into `box`, keeping its shape, with `+z` down the screen."""
    left, right, near, far = track.bounds
    width = max(right - left, 1e-6)
    depth = max(far - near, 1e-6)
    room_w = max(box.width - 2.0 * pad_px, 1.0)
    room_h = max(box.height - 2.0 * pad_px, 1.0)
    scale = min(room_w / width, room_h / depth)
    ox = box.left + pad_px + (room_w - scale * width) / 2.0 - scale * left
    oz = box.top + pad_px + (room_h - scale * depth) / 2.0 - scale * near
    return Projection(track, box, scale, ox, oz)


# ---------------------------------------------------------------------------------------- the file
#: Where SimHub keeps the outlines, relative to a Program Files folder. Both are read: the cloud copy
#: is the one refreshed from other players' laps, the local one is what this PC recorded itself.
_SIMHUB_SUBFOLDERS = ("MapRecordsCloud", "MapRecords")


def simhub_roots() -> tuple[Path, ...]:
    """The folders an outline may be in: `SIMCOACH_SIMHUB_MAPS` first, then SimHub's own.

    The variable takes a list separated the way this platform separates paths, so a test — or a driver
    whose SimHub is somewhere else — can point at a folder without the app growing a setting for it.
    """
    roots: list[Path] = []
    given = os.environ.get("SIMCOACH_SIMHUB_MAPS", "")
    for part in given.split(os.pathsep) if given else ():
        if part.strip():
            roots.append(Path(part.strip()))
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "PROGRAMFILES(X86)", "PROGRAMFILES"):
        base = os.environ.get(variable)
        if not base:
            continue
        for subfolder in _SIMHUB_SUBFOLDERS:
            folder = Path(base) / "SimHub" / "PluginsData" / "Automobilista2" / subfolder
            if folder not in roots:
                roots.append(folder)
    return tuple(roots)


def name_length_m(path: str | Path) -> float | None:
    """The track length a map file's name states, or None when the name does not end in one.

    `Nurburgring_2020-Nordschleife_2025_24hr-25389.482421875.shtl`: SimHub writes the length after the
    last dash, which is the same number `session.json` states as `track_length_m`.
    """
    stem = Path(path).stem
    tail = stem.rsplit("-", 1)[-1] if "-" in stem else ""
    try:
        value = float(tail)
    except ValueError:
        return None
    return value if value > 0 else None


def find_for_length(length_m: float | None, roots: Iterable[str | Path] | None = None) -> Path | None:
    """The newest map file whose name states `length_m`, or None.

    Matching on the length and not on the track's name is deliberate: SimHub writes
    `Nurburgring_2020-Nordschleife_2025_24hr` and `session.json` for the same layout states
    `nurburgring-2020` / `nordschleife` — the length is the one number both state.
    """
    if not length_m or length_m <= 0:
        return None
    wanted = float(length_m)
    tolerance = max(0.5, wanted * 1e-4)
    best: tuple[float, float, Path] | None = None
    for root in (roots if roots is not None else simhub_roots()):
        folder = Path(root)
        try:
            entries = list(folder.glob("*.shtl"))
        except OSError:
            continue
        for entry in entries:
            stated = name_length_m(entry)
            if stated is None or abs(stated - wanted) > tolerance:
                continue
            try:
                modified = entry.stat().st_mtime
            except OSError:
                continue
            if best is None or modified > best[0]:
                best = (modified, stated, entry)
    return None if best is None else best[2]


#: One `Projection` per map file and box. A dict assignment is atomic, so two threads racing here
#: build the same projection twice at worst, and never see half of one.
_PROJECTIONS: dict[tuple[str, int, int, Box], Projection] = {}
#: Which file answered a track length last time, and the stamp it had then: one `stat` per request
#: instead of a search of SimHub's folders — 32.6 µs against 5 µs, measured over 2 000 calls.
_RESOLVED: dict[tuple, tuple[str, int, int, Box]] = {}
#: The sentence for the last map that could not be used, for a feed to say in words.
LAST_ERROR = ""


def _stamp(path: Path) -> tuple[str, int, int]:
    info = path.stat()
    return str(path), info.st_mtime_ns, info.st_size


def projection_for(length_m: float | None, box: Box = MAP_BOX,
                   roots: Iterable[str | Path] | None = None) -> Projection | None:
    """The projection for the track whose length is `length_m`, or None with `LAST_ERROR` saying why.

    The same length is asked for four times a second while a drive is being recorded, so the file that
    answered it last time is remembered with the modification time it had: a request stats that one
    file and returns the projection it already has, and only a file that changed (or went away) is read
    again. A track whose map file is dropped into the folder mid-drive is picked up on the next request
    that finds the remembered one gone.
    """
    global LAST_ERROR
    if not length_m or float(length_m) <= 0:
        LAST_ERROR = ""
        return None
    searched = None if roots is None else tuple(str(root) for root in roots)
    key = (round(float(length_m), 3), box, searched)
    remembered = _RESOLVED.get(key)
    if remembered is not None:
        path, modified, size, when = remembered
        try:
            now = Path(path).stat()
        except OSError:
            now = None
        if now is not None and now.st_mtime_ns == modified and now.st_size == size:
            projection = _PROJECTIONS.get((path, modified, size, when))
            if projection is not None:
                LAST_ERROR = ""
                return projection
    path = find_for_length(length_m, roots)
    if path is None:
        LAST_ERROR = ""
        return None
    try:
        stamped = _stamp(path)
    except OSError as exc:
        LAST_ERROR = f"the map file {path.name} could not be looked at: {exc.strerror or exc}"
        return None
    name, modified, size = stamped
    cached = _PROJECTIONS.get((name, modified, size, box))
    if cached is not None:
        _RESOLVED[key] = (name, modified, size, box)
        LAST_ERROR = ""
        return cached
    try:
        track = read_shtl(path)
    except MapFileError as exc:
        LAST_ERROR = str(exc)
        return None
    projection = project(track, box)
    _PROJECTIONS[(name, modified, size, box)] = projection
    _RESOLVED[key] = (name, modified, size, box)
    LAST_ERROR = ""
    return projection


# ------------------------------------------------------------------------------------ the whole lap
@dataclass(frozen=True)
class Outline:
    """A whole lap as the run page draws it: the map file's own samples, thinned to that page.

    `x` and `z` are metres on the game's ground plane, in file order, rounded to the decimetre like
    the drive's own path (`ingest/live.py`), because the page fits one and draws both: a car's dot and
    the outline it sits on must not disagree by a rounding step of their own. It is a whole lap — the
    file's own last sample is where it comes back to the line — so the page closes the line it draws.
    """

    source: str
    length_m: float
    x: tuple[float, ...]
    z: tuple[float, ...]

    def __len__(self) -> int:
        return len(self.x)


#: One thinned lap per map file and page size — the same file is asked for by every page that opens
#: while a drive records, and the answer is the same tuple of floats.
_OUTLINES: dict[tuple[str, int, int, float, float, int], Outline] = {}


def _corners(x: Sequence[float], z: Sequence[float]) -> list[bool]:
    """Which samples are corners: the direction there turns by more than `PAGE_CORNER_DEGREES`.

    A five-sample map of a rectangle has four corners and nothing else; stepping along it by pixels
    would reach the page as four of its samples and one long diagonal.
    """
    flags = [False] * len(x)
    if len(x) < 3:
        return flags
    for index in range(1, len(x) - 1):
        ax, az = x[index] - x[index - 1], z[index] - z[index - 1]
        bx, bz = x[index + 1] - x[index], z[index + 1] - z[index]
        if (ax == 0.0 and az == 0.0) or (bx == 0.0 and bz == 0.0):
            continue
        cosine = (ax * bx + az * bz) / (math.hypot(ax, az) * math.hypot(bx, bz))
        angle = math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
        flags[index] = angle > PAGE_CORNER_DEGREES
    return flags


def _thin(track: Track, scale: float, spacing_px: float) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """The samples, one every `spacing_px` of the projected line and one at every corner."""
    if len(track) < 2 or spacing_px <= 0.0:
        return track.x, track.z
    corners = _corners(track.x, track.z)
    xs: list[float] = [track.x[0]]
    zs: list[float] = [track.z[0]]
    carried = 0.0
    for index in range(1, len(track)):
        carried += scale * math.hypot(track.x[index] - track.x[index - 1],
                                      track.z[index] - track.z[index - 1])
        if carried < spacing_px and not corners[index]:
            continue
        xs.append(track.x[index])
        zs.append(track.z[index])
        carried = 0.0
    if (xs[-1], zs[-1]) != (track.x[-1], track.z[-1]):
        xs.append(track.x[-1])
        zs.append(track.z[-1])
    return tuple(round(value, 1) for value in xs), tuple(round(value, 1) for value in zs)


def outline_for(length_m: float | None, *, roots: Iterable[str | Path] | None = None,
                box: Box = PAGE_BOX, spacing_px: float = PAGE_OUTLINE_SPACING_PX,
                max_points: int = PAGE_OUTLINE_MAX_POINTS) -> Outline | None:
    """The whole lap of the track `length_m` metres long, thinned for the run page, or None.

    The page draws the track from the first metre of the first drive with this: the outline is the
    same file the two dots are projected with (`projection_for`), so a page and an overlay cannot
    disagree about which lap is on screen. When the folder holds no file for that length there is
    nothing here and the page draws the metres the car has driven instead — the caller states that in
    words rather than passing off one outline as the other.

    Cheap after the first ask: the file is found, read and thinned once, and a request then stats the
    one file and returns the tuple it already has (measured in `REPORT.md`). A file that changes under
    it is thinned again, because its stamp is part of the key.

    `LAST_ERROR` is `projection_for`'s to write and not this function's: the overlay's own `map` block
    reads it right after its own call, from another thread, and a page asking for the same track must
    not be able to replace the sentence it is about to show.
    """
    projection = projection_for(length_m, box, roots)
    if projection is None:
        return None
    track = projection.track
    try:
        name, modified, size = _stamp(Path(track.source))
    except OSError:
        return None
    key = (name, modified, size, float(spacing_px), float(max_points), round(projection.scale, 9))
    cached = _OUTLINES.get(key)
    if cached is not None:
        return cached
    spacing = float(spacing_px)
    x, z = _thin(track, projection.scale, spacing)
    while len(x) > max_points and spacing > 0.01:
        spacing *= 2.0
        x, z = _thin(track, projection.scale, spacing)
    outline = Outline(source=Path(name).name, length_m=float(length_m or 0.0), x=x, z=z)
    _OUTLINES[key] = outline
    return outline


# ---------------------------------------------------------------------------------------- the items
def _binding(expression: str, target: str) -> dict:
    return {"Formula": {"Expression": expression}, "Mode": 2, "TargetPropertyName": target}


def _visible(expression: str) -> dict:
    return {"Visible": _binding(expression, "Visible")}


def _number(expression: str, target: str) -> dict:
    return {target: _binding(expression, target)}


def describe(projection: Projection) -> dict:
    """What the map measures, for a report or a test: every number this module can state."""
    left, right, near, far = projection.track.bounds
    dots = projection.outline_dots()
    points = projection.polyline()
    outline_px = sum(math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1])
                     for i in range(len(points) - 1))
    return {
        "source": Path(projection.track.source).name,
        "samples": len(projection.track),
        "planar_length_m": round(projection.track.planar_length_m(), 1),
        "ground_width_m": round(right - left, 1),
        "ground_depth_m": round(far - near, 1),
        "drawing_width_px": round(projection.scale * (right - left), 1),
        "drawing_depth_px": round(projection.scale * (far - near), 1),
        "scale_px_per_m": round(projection.scale, 6),
        "outline_px": round(outline_px, 1),
        "dots": len(dots),
        "spacing_px": DOT_SPACING_PX,
    }
