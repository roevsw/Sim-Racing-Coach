"""Corner names for a known layout, from a stored and *measured* anchor (CONTRACT.md §6, §7).

The corner detector in `analysis.corners` answers *where the driven line turns*, and numbers the
corners T1..Tn in lap order.  That number is stable, but it is not a name: on the 2026-11-29
Nordschleife drive the page labels the corners `T4 S01` … `T73`, and the driver does not know which
of them is the Karussell.  This module supplies the names, and it is careful about the two ways that
can go wrong:

1. **A name is a property of the track, not of the lap.**  Corner names therefore come from a stored
   table keyed by `game + track + layout`, never from an inference on the driven line (§6: numbering
   is detected once and stored; a later lap maps onto it by distance band).  The table here is
   `docs/reference/nordschleife-corner-table.json` — 50 corners and 44 official section names from
   OpenStreetMap relation 38566 — with its arc length converted into this game's `lap_dist_m`.

2. **The conversion is measured, and the measurement is shipped with the table.**  The OSM ring is
   the 20,785.7 m Nordschleife alone; the driver's layout is the 25,389.48 m 24 h circuit, whose lap
   runs start line -> GP loop -> Nordschleife -> finish.  The anchor is a scale and a shift,
   `s(d) = ((d - shift) / scale) mod L_osm`, measured on the real 2026-11-29 11:34 drive by matching
   the recorded line to the ring under a rigid 2-D map: **20,701 m of the lap lie within 10 m of the
   ring, residual median 1.64 m, p95 4.36 m** (see the `anchor` block of the data file and the
   report).  The same anchor puts the two other readable laps of that drive within 10 m too
   (median 1.44 m and 1.67 m), which is what makes it a *track* anchor and not a lap fit.

3. **Unknown is answered as unknown.**  A corner outside the measured Nordschleife window belongs to
   the GP loop, which is not in the OSM table, so it gets no name and the caller shows `T<n>`.  A
   different layout, a different track, or a lap whose length contradicts the table degrades the
   whole table to unnamed; it never borrows the Nordschleife's names.  §7's rule is that the analysis
   must not invent a plausible-looking value, and a wrong corner name is exactly that.

4. **Names are unique on the page.**  44 sections carry 50 corners (Hatzenbach is four corners,
   Brünnchen two), so a section name alone would print twice; the stored table numbers them in lap
   order (`Hatzenbach 1` … `Hatzenbach 4`) and `apply()` further disambiguates the rare case of two
   detected corners falling inside one stored corner.  The `section` field keeps the bare name, so
   grouping by section still works.

5. **Any track, not just the Nordschleife.**  A table is keyed by `game + track + layout` like this
   one, and `analysis/gazetteer.py` builds one for any circuit OpenStreetMap knows (resolve the game
   name to a relation, read its named ways, measure the anchor on a recording).  A table whose anchor
   has **not** been measured — Monza's, until a Monza lap exists — is refused by `load()`: it returns
   `available=False`, says why, and every label is `T<n>`.  `load(..., provisional=True)` opts in to
   the provisional names and the audit then carries `provisional: True`, so nothing can present an
   unmeasured anchor as a measured one.

6. **The match quality is part of the answer.**  `Namer.apply` returns `quality`: corners named out
   of corners detected, how many were named through a section, and the anchor's shipped residual, so
   a report can say "8 of 9 corners named, anchor residual not measured" instead of implying that
   every label is equally certain.

The module is stdlib-only and reads shipped JSON files, so it cannot be taken down by a missing
dependency or a numpy version: if the file is absent, every name is `None` and every label is
`T<n>`, which is exactly the page's current behaviour.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping, Sequence

__all__ = [
    "NAMES_SCHEMA",
    "NamedCorner",
    "UnnamedRegion",
    "CornerNames",
    "Namer",
    "load",
    "namer",
    "apply",
    "label",
    "labels",
    "available_tables",
]

NAMES_SCHEMA = "simcoach.corner-names/1"

#: Where the shipped tables live, next to this module.
DATA_DIR = Path(__file__).resolve().parent / "data"

#: A lap whose length differs from the table's by more than this is a different layout.
LAYOUT_TOLERANCE_M = 200.0

#: A shipped anchor whose wrap (`scale * ring_length`) is within this fraction of the declared lap
#: length is an anchor of the *whole* lap; the two should be equal, and the difference is the
#: anchor's own along-track slack — how far it can put a stored corner from where the car is.
MAX_SLACK_FRACTION = 0.02


# --------------------------------------------------------------------------------------
# Data types
# --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class NamedCorner:
    """One corner of the stored table, in this game's `lap_dist_m`."""

    name: str
    section: str
    direction: str                 # "left" or "right", from the source table's handedness
    start_m: float
    apex_m: float
    end_m: float
    radius_min_m: float | None = None
    source_num: int | None = None

    def contains(self, distance_m: float) -> bool:
        return self.start_m <= distance_m <= self.end_m

    def as_dict(self) -> dict:
        return {"name": self.name, "section": self.section, "direction": self.direction,
                "start_m": self.start_m, "apex_m": self.apex_m, "end_m": self.end_m,
                "radius_min_m": self.radius_min_m}


@dataclass(frozen=True)
class NamedSection:
    """A named stretch of the source table, whether or not it contains a stored corner.

    Twelve sections of the Nordschleife table have no stored corner in them at all — the source
    detector's 150 m radius threshold rejects Schwedenkreuz, Fuchsröhre, Kesselchen and friends as
    "not corners".  They are still places with names every driver knows, so a detected corner that
    falls inside such a section is named after it.  A section that *does* contain a stored corner is
    skipped by this rule, because the corner already carries the name and the label must stay unique.
    """

    name: str
    start_m: float
    end_m: float
    names_a_corner: bool = False


@dataclass(frozen=True)
class UnnamedRegion:
    """A stretch of the lap the stored table cannot name, and why."""

    start_m: float
    end_m: float
    why: str


@dataclass
class CornerNames:
    """A corner-name table anchored to one game / track / layout."""

    game: str
    track: str
    layout: str
    lap_length_m: float
    ring_length_m: float
    shift_m: float
    scale_m: float
    window: tuple[float, float]
    corners: list[NamedCorner] = field(default_factory=list)
    sections: list[NamedSection] = field(default_factory=list)
    unnamed_regions: list[UnnamedRegion] = field(default_factory=list)
    anchor: dict = field(default_factory=dict)
    available: bool = True
    reason: str | None = None
    source: str = ""                 # where the table came from (an OSM relation, a URL)
    provisional: bool = False        # the anchor was not measured on a recording

    # -- layout ---------------------------------------------------------------------
    @property
    def wrap_m(self) -> float:
        """How much game distance one full turn of the source ring occupies."""
        return self.scale_m * self.ring_length_m

    def anchor_status(self) -> str:
        """`measured` when the shipped residual exists, else `provisional`."""
        return "measured" if (self.anchor.get("residual_m") or {}).get("median") is not None \
            else "provisional"

    def match_slack_m(self) -> float:
        """How far outside a stored corner's span a detected apex may sit and still be that corner.

        This is a property of the *anchor*, not a tuning knob.  An anchor that maps the whole lap
        should satisfy `scale * ring_length == lap_length`; when it does not, the difference is how
        far along the lap the stored distances can slide.  Imola's shipped anchor (measured on the
        rig, residual median 2.04 m) wraps 4879.5 m of ring onto a 4912.52 m lap — a **33.0 m**
        slack — so a corner the car reaches at 1,748 m is stored at 1,715 m, and a strict
        "the apex must be inside the OSM way" test misses Tosa and Variante Alta by 26 m and 40 m
        with nothing wrong with either the way or the recording.

        The slack plus the anchor's own **max** residual is the bound, and it is used only when the
        ring is a whole lap: on the Nordschleife the ring is the 20.8 km Nordschleife alone and the
        layout is the 25.4 km 24 h circuit, so `lap_length - scale*ring_length` is the GP loop and
        says nothing about the anchor — there this returns 0.0 and the strict rule stands.
        """
        if (not self.available or self.lap_length_m <= 0 or self.scale_m <= 0
                or self.ring_length_m <= 0):
            return 0.0
        wrap = self.scale_m * self.ring_length_m
        slack = abs(self.lap_length_m - wrap)
        if slack > MAX_SLACK_FRACTION * self.lap_length_m:
            return 0.0                                   # the ring is not the whole lap
        residual = self.anchor.get("residual_m") or {}
        worst = residual.get("max")
        if worst is None:
            worst = residual.get("p95")
        return float(slack + (worst or 0.0))

    def in_layout(self, distance_m: float) -> bool:
        """True when `distance_m` is on the part of the lap the source table covers."""
        if not self.available:
            return False
        d = distance_m % self.lap_length_m if self.lap_length_m > 0 else distance_m
        lo, hi = self.window
        return lo <= d <= hi

    # -- queries --------------------------------------------------------------------
    def at(self, distance_m: float) -> NamedCorner | None:
        """The stored corner whose interval contains `distance_m`, or None.

        The shortcut this must not take: several corners of the source ring are close to the
        ring's own origin, and one may straddle it, so membership is decided on the circle
        (`start <= d <= end`, or `d >= start` / `d <= end` when the interval wraps).
        """
        if not self.available:
            return None
        d = distance_m % self.lap_length_m if self.lap_length_m > 0 else distance_m
        for corner in self.corners:
            if corner.start_m <= corner.end_m:
                if corner.start_m <= d <= corner.end_m:
                    return corner
            elif d >= corner.start_m or d <= corner.end_m:
                return corner
        return None

    def section_at(self, distance_m: float) -> NamedSection | None:
        """The named section a distance falls in (a stretch of track, not necessarily a corner)."""
        if not self.available:
            return None
        d = distance_m % self.lap_length_m if self.lap_length_m > 0 else distance_m
        # the sections tile the ring and share their endpoints, so membership is half-open:
        # a point exactly on a boundary belongs to the section that starts there
        for section in self.sections:
            if section.start_m <= d < section.end_m:
                return section
        for section in self.sections:
            if section.end_m == d:
                return section
        return None

    def name_at(self, distance_m: float) -> str | None:
        """The name at `distance_m`: the stored corner's name, else the section's.

        The section is only used when it names no stored corner of its own, which is what keeps the
        label unique (see `NamedSection`).
        """
        corner = self.at(distance_m)
        if corner is not None:
            return corner.name
        section = self.section_at(distance_m)
        if section is not None and not section.names_a_corner:
            return section.name
        return None

    def name_source_at(self, distance_m: float) -> str | None:
        """`"corner"`, `"section"` or None — so a report can say where a name came from."""
        if self.at(distance_m) is not None:
            return "corner"
        section = self.section_at(distance_m)
        if section is not None and not section.names_a_corner:
            return "section"
        return None

    def nearest(self, distance_m: float, *, within_m: float = 100.0) -> NamedCorner | None:
        """The closest stored corner to `distance_m`, if it is within `within_m`.

        Used for a *reported* apex that landed a few metres outside a stored interval (the two
        tables are built from different lines, so an apex can move by ~10 m); it is deliberately
        bounded, because a name borrowed from 500 m away is a wrong name.
        """
        if not self.available or not self.corners:
            return None
        lap = self.lap_length_m
        d = distance_m % lap if lap > 0 else distance_m

        def ring_gap(a: float, b: float) -> float:
            """Distance along the lap between two distances, the short way round."""
            if lap <= 0:
                return abs(a - b)
            direct = abs(a - b) % lap
            return min(direct, lap - direct)

        def gap(corner: NamedCorner) -> float:
            if corner.start_m <= corner.end_m:
                if corner.start_m <= d <= corner.end_m:
                    return 0.0
            elif d >= corner.start_m or d <= corner.end_m:
                return 0.0
            return min(ring_gap(d, corner.start_m), ring_gap(d, corner.end_m))

        best = min(self.corners, key=gap)
        return best if gap(best) <= within_m else None

    def label(self, distance_m: float, number: object) -> str:
        """The page's label at a distance: the stored name, or `T<number>` when there is none.

        This is the single call a reporter needs — `corner_mod.label(apex_m, corner.number)` — and
        it keeps the current text (`T4`) for everything the table does not name.
        """
        name = self.name_at(distance_m)
        return name if name else f"T{number}"

    def region_at(self, distance_m: float) -> UnnamedRegion | None:
        for region in self.unnamed_regions:
            if region.start_m <= distance_m <= region.end_m:
                return region
        return None

    def summary(self) -> dict:
        return {
            "game": self.game, "track": self.track, "layout": self.layout,
            "available": self.available, "reason": self.reason,
            "lap_length_m": self.lap_length_m, "named_corners": len(self.corners),
            "named_sections": len(self.sections),
            "sections_without_a_corner": [s.name for s in self.sections if not s.names_a_corner],
            "window_m": list(self.window),
            "source": self.source, "provisional": self.provisional,
            "anchor_status": self.anchor_status(),
            "anchor_residual_m": (self.anchor.get("residual_m") or {}).get("median"),
            "unnamed_regions": [{"from_m": r.start_m, "to_m": r.end_m, "why": r.why}
                                for r in self.unnamed_regions],
            "anchor": self.anchor,
        }


# --------------------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------------------

_MISSING = object()


def _norm(value: object) -> str:
    """Case-, space- and punctuation-insensitive key for game / track / layout names."""
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")


def _same(want: object, have: object) -> bool:
    a, b = _norm(want), _norm(have)
    if not a or not b:
        return True                      # an unknown field does not veto a match
    return a == b


def _unavailable(game: object, track: object, layout: object, reason: str) -> CornerNames:
    return CornerNames(game=str(game or ""), track=str(track or ""), layout=str(layout or ""),
                       lap_length_m=0.0, ring_length_m=0.0, shift_m=0.0, scale_m=1.0,
                       window=(0.0, 0.0), available=False, reason=reason)


def _table_files() -> list[Path]:
    if not DATA_DIR.is_dir():
        return []
    return sorted(p for p in DATA_DIR.glob("*.json"))


def _payloads(path: Path) -> Iterable[dict]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return
    if isinstance(doc, dict) and doc.get("schema") == NAMES_SCHEMA:
        yield doc
    elif isinstance(doc, dict) and isinstance(doc.get("tables"), list):
        for entry in doc["tables"]:
            if isinstance(entry, dict):
                yield entry
    elif isinstance(doc, list):
        for entry in doc:
            if isinstance(entry, dict):
                yield entry


def _build(doc: dict, *, provisional: bool = False) -> CornerNames:
    anchor = dict(doc.get("anchor") or {})
    window = doc.get("window_m") or anchor.get("nordschleife_window_m") or [0.0, 0.0]
    corners = []
    for entry in doc.get("corners") or []:
        corners.append(NamedCorner(
            name=str(entry["name"]),
            section=str(entry.get("section") or entry["name"]),
            direction=_direction(entry.get("dir") or entry.get("direction")),
            start_m=float(entry["d0_m"]),
            apex_m=float(entry["apex_d_m"]),
            end_m=float(entry["d1_m"]),
            radius_min_m=None if entry.get("r_min_m") is None else float(entry["r_min_m"]),
            source_num=entry.get("osm_num"),
        ))
    sections = [NamedSection(name=str(entry["name"]), start_m=float(entry["d0_m"]),
                             end_m=float(entry["d1_m"]),
                             names_a_corner=bool(entry.get("names_a_corner")))
                for entry in doc.get("sections") or []]
    regions = [UnnamedRegion(float(r["from_m"]), float(r["to_m"]), str(r.get("why") or ""))
               for r in doc.get("unnamed_regions") or []]
    measured = (anchor.get("residual_m") or {}).get("median") is not None
    table = CornerNames(
        game=str(doc.get("game") or ""),
        track=str(doc.get("track") or ""),
        layout=str(doc.get("layout") or ""),
        lap_length_m=float(doc.get("lap_length_m") or 0.0),
        ring_length_m=float(doc.get("source_length_m") or doc.get("ring_length_m") or 0.0),
        shift_m=float(anchor.get("shift_m", 0.0)),
        scale_m=float(anchor.get("scale", 1.0)),
        window=(float(window[0]), float(window[1])),
        corners=corners, sections=sections, unnamed_regions=regions, anchor=anchor,
        source=str(doc.get("source_table") or "") +
               (f" ({doc['source_url']})" if doc.get("source_url") else ""),
        provisional=not measured)
    if not measured and not provisional:
        return _unavailable(table.game, table.track, table.layout,
                            "the corner-name table for this track exists, but its anchor has not "
                            "been measured on a recording: names stay T<n> (pass "
                            "provisional=True to see the unmeasured names, or build the anchor "
                            "with analysis.gazetteer.anchor_from_lap)")
    return table


def _direction(value: object) -> str:
    text = str(value or "").strip().lower()
    if text in {"l", "left"}:
        return "left"
    if text in {"r", "right"}:
        return "right"
    return text


def available_tables() -> list[tuple[str, str, str]]:
    """The (game, track, layout) triples this build can name."""
    out = []
    for path in _table_files():
        for doc in _payloads(path):
            out.append((str(doc.get("game") or ""), str(doc.get("track") or ""),
                        str(doc.get("layout") or "")))
    return out


def load(game: object = None, track: object = None, layout: object = None, *,
         length_hint_m: float | None = None, provisional: bool = False) -> CornerNames:
    """The corner-name table for this session, or an unavailable one with the reason.

    Always returns an object (never None and never raises), so a caller in the report path has no
    branch to get wrong: an unknown layout simply names nothing.

    `length_hint_m` is the session's own lap length when the recorder knows it.  A table measured on
    the 25,389 m 24 h circuit must not be applied to the 20,832 m Nordschleife-only layout — the
    corners would be shifted by the length of the GP loop — so a length that contradicts the table
    by more than `LAYOUT_TOLERANCE_M` disables it, and says so.
    """
    if layout is None and track is None and game is None:
        raise ValueError("name at least one of game / track / layout")
    for path in _table_files():
        for doc in _payloads(path):
            if not (_same(game, doc.get("game")) and _same(track, doc.get("track"))
                    and _same(layout, doc.get("layout"))):
                continue
            table = _build(doc, provisional=provisional)
            declared = table.lap_length_m
            if length_hint_m and declared > 0 and abs(length_hint_m - declared) > LAYOUT_TOLERANCE_M:
                return _unavailable(game, track, layout,
                                    f"lap length {length_hint_m:.0f} m does not match the "
                                    f"{declared:.0f} m layout this table was anchored on")
            return table
    wanted = "/".join(str(v) for v in (game, track, layout) if v)
    if not _table_files():
        return _unavailable(game, track, layout,
                            f"no corner-name table is installed in {DATA_DIR}")
    return _unavailable(game, track, layout,
                        f"no corner-name table is anchored on {wanted}; "
                        f"known: {available_tables()}")


def namer(game: object = None, track: object = None, layout: object = None, *,
          length_hint_m: float | None = None, provisional: bool = False) -> "Namer":
    """Convenience: a `Namer` bound to `load(...)` (unavailable tables name nothing)."""
    return Namer(load(game, track, layout, length_hint_m=length_hint_m, provisional=provisional))


# --------------------------------------------------------------------------------------
# Applying names to detected corners
# --------------------------------------------------------------------------------------

class Namer:
    """Fills `Corner.name` / `Corner.section` for the corners a detector produced.

    The detector's corner objects are the repo's `core.contract.Corner`, which already carries
    `name: str | None` and `section: str | None` — both `None` today.  This writes them, so nothing
    in the stored format changes and a page that shows `corner.name or f"T{corner.number}"` starts
    showing names.  Anything the table cannot name stays `None` and prints as `T<n>`.
    """

    def __init__(self, table: CornerNames, *, snap_m: float = 0.0):
        self.table = table
        self.snap_m = snap_m

    # -- naming ---------------------------------------------------------------------
    def _match(self, apex_m: float) -> tuple[NamedCorner | None, str | None]:
        """The stored corner for an apex, and how it was matched: `in` or `nearest`."""
        corner = self.table.at(apex_m)
        if corner is not None:
            return corner, "corner"
        within = self.snap_m if self.snap_m > 0 else self.table.match_slack_m()
        if within > 0:
            corner = self.table.nearest(apex_m, within_m=within)
            if corner is not None:
                return corner, "nearest"
        return None, None

    def resolve(self, apex_m: float) -> tuple[str | None, str | None, str | None]:
        """(name, section, source) for one apex: stored corner, else a section with no corner.

        `source` is `"corner"` when the apex is inside the stored span, `"nearest"` when it was
        matched across the anchor's slack (`CornerNames.match_slack_m`) — the corner the car drove
        is a few tens of metres outside the OSM way in that case — and `"section"` for a named
        stretch that carries no stored corner of its own.
        """
        corner, how = self._match(float(apex_m))
        if corner is not None:
            return corner.name, corner.section, how
        section = self.table.section_at(apex_m)
        if section is not None and not section.names_a_corner:
            return section.name, section.name, "section"
        return None, None, None

    def place(self, apex_m: float) -> dict | None:
        """*Where the name is*, from the stored table — the one place a name stands for.

        `resolve` answers "what is this corner called"; this answers "where is that name", and the
        two must be asked together or a page prints one name against two distances.  On the rig the
        waterfall said `Kallenhard 1 at 10204 m` while the names table and the crash sentence put
        Kallenhard 1's apex at 10,501.9 m (G2b(6)): 10,204 m is the detector's window *entry* for
        that corner, 10,501.9 m is the table's apex, and only the second is a property of the name.

        Returns `{"name", "section", "source", "from_m", "apex_m", "to_m"}`, or None for a distance
        the table cannot name.  `source` is `"corner"` (the table's own corner, with its apex) or
        `"section"` (a named stretch with no stored corner in it: the span is the table's, but the
        apex is the driven line's, so `apex_m` is None and the caller keeps its own).
        """
        corner, how = self._match(float(apex_m))
        if corner is not None:
            return {"name": corner.name, "section": corner.section, "source": how,
                    "from_m": corner.start_m,
                    # a corner matched across the anchor's slack has no apex of its own on *this*
                    # lap: the caller's measured apex is the honest distance to print
                    "apex_m": corner.apex_m if how == "corner" else None,
                    "to_m": corner.end_m,
                    "beyond_m": (0.0 if corner.start_m <= apex_m <= corner.end_m else
                                 round(float(apex_m) - corner.end_m, 1) if apex_m > corner.end_m
                                 else round(float(apex_m) - corner.start_m, 1))}
        section = self.table.section_at(apex_m)
        if section is not None and not section.names_a_corner:
            return {"name": section.name, "section": section.name, "source": "section",
                    "from_m": section.start_m, "apex_m": None, "to_m": section.end_m}
        return None

    def place_of(self, corner) -> dict | None:
        """`place()` for one detected corner object, reading its `apex_m`."""
        apex = getattr(corner, "apex_m", None)
        return None if apex is None else self.place(float(apex))

    def name_corner(self, corner, *, number: int | None = None) -> str | None:
        """The stored name for one detected corner, or None.  Reads `corner.apex_m`."""
        apex = getattr(corner, "apex_m", None)
        return None if apex is None else self.resolve(float(apex))[0]

    def section_of(self, corner) -> str | None:
        apex = getattr(corner, "apex_m", None)
        return None if apex is None else self.resolve(float(apex))[1]

    # -- the page's label -----------------------------------------------------------
    @staticmethod
    def label(corner) -> str:
        """What to print: the name when there is one, `T<n>` otherwise (the page's current text)."""
        name = getattr(corner, "name", None)
        if name:
            return str(name)
        return f"T{getattr(corner, 'number', '?')}"

    def apply(self, corners: Sequence, *, uniquify: bool = True) -> dict:
        """Write names onto `corners`; return an audit dict of what happened.

        Corners are matched by `apex_m`, which is a distance and therefore survives a slower lap,
        a different line and a re-detection (§6).  `uniquify` handles the case the stored table
        cannot: a couple of detected corners inside one stored corner (the detector splits a long
        bend in two) — the second gets `b`, `c`, … so no two rows of the page carry the same name.
        `unmatched_stored` lists the names of the stored table that no detected corner landed in,
        which is how the report says plainly which corners of the track this lap did not separate.
        The audit also carries `names`, aligned with `corners`, so a caller holding immutable corner
        objects (`analysis.timeloss`'s are frozen) gets the labels even when `setattr` is refused.
        """
        named = 0
        shells = 0
        by_section = 0
        seen: dict[str, int] = {}
        used: set[str] = set()
        assigned: list[str | None] = []
        for corner in corners:
            apex = getattr(corner, "apex_m", None)
            name, section, source = (None, None, None) if apex is None else self.resolve(float(apex))
            if name is None:
                _set(corner, "name", None)
                _set(corner, "section", None)
                assigned.append(None)
                shells += 1
                continue
            used.add(name)
            if source == "section":
                by_section += 1
            if uniquify:
                count = seen.get(name, 0)
                seen[name] = count + 1
                if count:
                    name = f"{name} {_letters(count - 1)}"
            _set(corner, "name", name)
            _set(corner, "section", section)
            assigned.append(name)
            named += 1
        regions = [{"from_m": r.start_m, "to_m": r.end_m, "why": r.why}
                   for r in self.table.unnamed_regions]
        return {
            "layout": self.table.layout,
            "available": self.table.available,
            "reason": self.table.reason,
            "names": assigned,
            "named": named,
            "named_by_section": by_section,
            "unnamed": shells,
            "total": len(corners),
            "unmatched_stored": [c.name for c in self.table.corners if c.name not in used],
            "unnamed_regions": regions,
            "window_m": list(self.table.window),
            # what the driver asked for: how much of this lap the table could name, and how well
            # the table itself is anchored.  `anchor_residual_m` is None when it was not measured.
            "quality": {
                "detected": len(corners),
                "named": named,
                "named_fraction": round(named / len(corners), 3) if len(corners) else 0.0,
                "named_by_section": by_section,
                "stored_corners": len(self.table.corners),
                "anchor_status": self.table.anchor_status(),
                "anchor_residual_median_m": (self.table.anchor.get("residual_m") or {}).get("median"),
                "anchor_residual_p95_m": (self.table.anchor.get("residual_m") or {}).get("p95"),
                "provisional": bool(self.table.provisional),
                "source": self.table.source,
            },
        }

    def __call__(self, corners: Sequence) -> dict:
        return self.apply(corners)


def _letters(index: int) -> str:
    """0 -> b, 1 -> c, … (the first occurrence keeps the plain name)."""
    return chr(ord("b") + index) if index < 24 else f"_{index + 2}"


def _set(corner, attr: str, value) -> None:
    try:
        setattr(corner, attr, value)
    except AttributeError:                      # frozen dataclass: leave it alone
        pass


def apply(corners: Sequence, *, game: object = None, track: object = None, layout: object = None,
          length_hint_m: float | None = None, uniquify: bool = True,
          provisional: bool = False) -> dict:
    """Name `corners` in place from the table for this session; return the audit dict."""
    return namer(game, track, layout, length_hint_m=length_hint_m,
                 provisional=provisional).apply(corners, uniquify=uniquify)


# --------------------------------------------------------------------------------------
# Labels — the one function a page needs
# --------------------------------------------------------------------------------------

def label(corner) -> str:
    """`corner.name if set else f"T{number}"` — the page's label for one corner."""
    return Namer.label(corner)


def labels(corners: Sequence) -> list[str]:
    return [Namer.label(c) for c in corners]


# --------------------------------------------------------------------------------------
# CLI: print what this build knows (evidence for the report, and a smoke test)
# --------------------------------------------------------------------------------------

def _main(argv: Sequence[str] | None = None) -> int:
    import sys

    args = list(sys.argv[1:] if argv is None else argv)
    tables = available_tables()
    if not tables:
        print("no corner-name tables installed")
        return 1
    print("installed tables:")
    for game, track, layout in tables:
        print(f"  {game} / {track} / {layout}")
    game, track, layout = tables[0]
    table = load(game, track, layout)
    print(f"\n{table.layout}: {len(table.corners)} named corners, window "
          f"{table.window[0]:.0f}..{table.window[1]:.0f} m of a {table.lap_length_m:.1f} m lap")
    print(f"  anchor: s(d) = ((d - {table.shift_m:.2f}) / {table.scale_m:.6f}) mod "
          f"{table.ring_length_m:.1f}")
    print(f"  residual: {table.anchor.get('residual_m')}")
    for corner in table.corners:
        if args and args[0] not in corner.name:
            continue
        print(f"  {corner.apex_m:8.0f} m  {'L' if corner.direction == 'left' else 'R'}  "
              f"{corner.name}  [{corner.start_m:.0f}..{corner.end_m:.0f}]")
    for region in table.unnamed_regions:
        print(f"  unnamed {region.start_m:.0f}..{region.end_m:.0f} m: {region.why}")
    return 0


if __name__ == "__main__":                       # pragma: no cover
    raise SystemExit(_main())
