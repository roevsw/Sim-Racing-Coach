"""Automatic corner names for **any** track: game name -> OSM relation -> anchored table.

`analysis/names.py` answers "what is this corner called" from a JSON table in
`analysis/data/`.  This module builds that table.  It is the generalisation of the one-off
Nordschleife pipeline in `docs/reference/tools/corners/` (the corner-numbering work), and it keeps that
pipeline's two load-bearing ideas:

1. **The names come from the track, not from the lap.**  OpenStreetMap tags the circuit's member
   ways with the section names drivers use, and its `role=start` node is the timing line, so a
   relation is enough to say *which* name sits at *which* arc length.

2. **The conversion to the game's `lap_dist_m` is measured, never assumed.**  An OSM ring is an
   arbitrary origin in an arbitrary 2-D frame; the game's lap distance starts at its own timing
   line.  The anchor is one scale and one shift found by matching the recorded x/z line to the ring
   (`anchor_from_lap`), and the residual it leaves is shipped with the table.  When no recording of
   the track exists, the anchor is *provisional* (start node + lap length), is written with
   `residual_m: null`, and `analysis.names` refuses to name corners from it unless the caller asks
   for provisional names explicitly.  A name from an unmeasured anchor is exactly the
   plausible-looking invention CONTRACT §7 forbids.

3. **A relation is not always one clean ring.**  Imola's relation carries a simplified way across
   Variante Bassa *and* the three named ways that draw the chicane; the ring uses the simplified
   one and the named ways are left over (`gaps=3`).  They are not a second circuit — both ends are
   ring nodes — so `detached_ways` places them *across* the ring stretch they span, and the ring the
   anchor was measured against is left exactly as it was.  Splicing them in would move every stored
   distance on the lap.

Pipeline (`python3 -m analysis.gazetteer ...`, see `main`):

    resolve   game/track/layout -> relation id      (catalogue + name-normalisation rule)
    fetch     relation id -> analysis/data/osm/...  (once; the dump is the offline cache)
    build     relation + lap length -> name table   (sections, corners, unnamed regions, detours)
    anchor    recording + relation -> anchor + residual, written into the table
    status    what this build can name, and why not
    add       **one command**: session folder -> searched, length-checked, fetched, anchored and
              built, then the table and the catalogue entry are written.  It refuses an ambiguous
              match, a ring of the wrong length and a lap that is not the ring, and writes nothing
              when it refuses.

Network use is bounded to three public OSM services, each asked once per track with the answer
cached on disk: `api.openstreetmap.org` (the relation dump), `overpass-api.de` (the search) and
`nominatim.openstreetmap.org` (the place lookup).  A second run is offline, and the tests are.
Nothing else in this module touches the network and the rest of the program never does.

**`add` says what it is doing, and never waits in silence.**  Every network stage prints one line
before it starts (`osm: searching OSM for 'ImolaAMS2' (relation names on overpass-api.de, one
query, up to 45 s) ...`), and every stage is bounded: one request gets `REQUEST_TIMEOUT_S` (20 s),
one stage `STAGE_BUDGET_S` (45 s) with its retries and backoff inside that, and one `add`
`ADD_NETWORK_BUDGET_S` (120 s) in the network in total.  A stage that runs out stops with what it
tried and how to go on — naming the relation by id with `--relation` — and writes nothing.  Before
this, `add --track TestRing --length 4300` sat for over two minutes with no output at all; a driver
could not tell a busy Overpass instance from a hung program.
"""

from __future__ import annotations

import json
import math
import os
import re
import socket
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

import numpy as np

SCHEMA = "simcoach.osm-tracks/1"
NAMES_SCHEMA = "simcoach.corner-names/1"

#: Next to `analysis/names.py`, so `names.load()` finds the tables this module writes.
DATA_DIR = Path(__file__).resolve().parent / "data"
CATALOGUE_PATH = DATA_DIR / "osm-tracks.json"
OSM_CACHE_DIR = DATA_DIR / "osm"

OSM_API = "https://api.openstreetmap.org/api/0.6/{kind}/{ident}/full.json"
#: OSM's API usage policy asks for a identifying UA; a 1-request-per-relation tool is well inside it.
USER_AGENT = "sim-coach/0.3.4 corner-name gazetteer (Python urllib; one request per track)"

#: The reference detector's radius threshold: a named way tighter than 300 m carries a corner.
CORNER_KAPPA = 1.0 / 300.0
CURVATURE_WINDOW_M = 31.0

#: Overpass (the search) and Nominatim (the place lookup).  Both are asked once per track and the
#: answer is cached beside the relation dumps, so a second run is offline and a second track does
#: not repeat the query.  Overpass is a shared, donated service: the search is one small query.
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
SEARCH_SCHEMA = "simcoach.osm-search/1"

#: A candidate ring has to be the layout the game drove: within this relative length of the game's
#: own track length.  The Nordschleife-only ring (20.8 km) is *rejected* for the 24 h layout
#: (25.4 km) by this test, which is how the search tells two layouts of one circuit apart.
ADD_LENGTH_TOLERANCE = 0.02
#: A ring shorter than the game's lap is accepted as "the layout plus something the ring does not
#: contain" only when it carries at least this share of the lap.  Imola's whole-lap ring is 4912.6 m
#: against 4912.52 m (a whole-lap match); the Nordschleife's is 20.8 of 25.4 km (0.82); the
#: Nürburgring's GP loop is 5.1 of 25.4 km (0.20) and is a different circuit.
ADD_PARTIAL_MIN = 0.5

#: How far a detour's own length may differ from the ring stretch it replaces (Imola: 169.3 m of
#: chicane across 143.9 m of chord = 1.18).  Outside this it is not that stretch, so it is refused.
DETOUR_RATIO = (0.5, 2.0)


# ======================================================================================
# 1. Names: normalisation and resolution
# ======================================================================================

def _strip_accents(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


def _split_camel(text: str) -> str:
    """`Nordschleife24hr` -> `Nordschleife 24hr`, `Nurburgring2020` -> `Nurburgring 2020`."""
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    return re.sub(r"(?<=[A-Za-z])(?=[0-9])", " ", text)


def normalise(name: object, *, rule: Mapping | None = None) -> str:
    """The comparison form of a track / layout / relation name.

    Lowercase, no accents, umlauts transliterated the way the game writes them
    (`Nurburgring_2020` for `Nürburgring`), camel case split, every non-alphanumeric character a
    space, spaces collapsed.  `_norm` in `analysis/names.py` is the same idea without the
    transliteration, because it only has to match the game's own spelling to itself.
    """
    rule = rule or {}
    text = _strip_accents(str(name or ""))
    for src, dst in (rule.get("transliteration") or {}).items():
        text = text.replace(src, dst)
    if rule.get("split_camel_case", True):
        text = _split_camel(text)
    text = re.sub(r"[^a-z0-9]+", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def tokens(name: object, *, rule: Mapping | None = None) -> tuple[str, ...]:
    """Ordered distinct words of `normalise(name)`."""
    seen: list[str] = []
    for word in normalise(name, rule=rule).split():
        if word and word not in seen:
            seen.append(word)
    return tuple(seen)


def _default_rule() -> Mapping:
    """The catalogue's own normalisation rule, so a caller that passes no rule gets the shipped one."""
    return (catalogue().get("normalise") or {})


def distinctive(name: object, *, rule: Mapping | None = None) -> tuple[str, ...]:
    """The words of a name that identify the circuit: no generic words, no years, no `24hr`."""
    rule = rule if rule is not None else _default_rule()
    drop = set(rule.get("drop_tokens") or ())
    pattern = re.compile(rule.get("drop_token_pattern") or r"$^")
    minimum = int(rule.get("min_distinctive_length") or 4)
    out = []
    for word in tokens(name, rule=rule):
        if word in drop or pattern.match(word) or len(word) < minimum:
            continue
        out.append(word)
    return tuple(out)


@dataclass(frozen=True)
class Resolution:
    """Which OSM relation a game session's track resolves to, and on what evidence."""

    osm_type: str
    osm_id: int
    osm_name: str
    game: str
    track: str
    layout: str
    entry: Mapping[str, Any]           # the `game_tracks` entry from the catalogue
    relation: Mapping[str, Any]        # the catalogue's `relations` entry
    matched_by: str                    # "catalogue" | "name-rule"
    shared: tuple[str, ...]            # the distinctive tokens that decided it
    aliases: Mapping[str, str] = field(default_factory=dict)

    @property
    def lap_length_m(self) -> float:
        return float(self.entry.get("lap_length_m") or 0.0)

    @property
    def source_url(self) -> str:
        return str(self.relation.get("source_url") or OSM_API.format(
            kind=self.osm_type, ident=self.osm_id))

    def as_dict(self) -> dict:
        return {"osm_type": self.osm_type, "osm_id": self.osm_id, "osm_name": self.osm_name,
                "game": self.game, "track": self.track, "layout": self.layout,
                "matched_by": self.matched_by, "shared_tokens": list(self.shared),
                "lap_length_m": self.lap_length_m, "source_url": self.source_url,
                "table": self.entry.get("table")}


def catalogue(path: str | Path | None = None) -> dict:
    """The shipped catalogue (`analysis/data/osm-tracks.json`); `{}` if it is not installed."""
    try:
        return json.loads(Path(path or CATALOGUE_PATH).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def _norm_key(value: object) -> str:
    """Key for the catalogue's explicit `track`/`layout` fields (`Monza_2020` == `monza 2020`)."""
    return normalise(value)


def resolve(game: object = None, track: object = None, layout: object = None, *,
            doc: Mapping | None = None) -> Resolution | None:
    """Game track/layout -> OSM relation, or `None` with no guess.

    Two steps, in this order:

    1. **The catalogue.**  A `game_tracks` entry whose `game`/`track`/`layout` normalise equal to
       the session's names.  This is the documented, hand-checked mapping (two entries today:
       Nordschleife 24 h, Monza).  An empty field does not veto a match, as in `analysis/names.py`.
    2. **The name rule.**  If the catalogue has no entry, every relation in it is scored by the
       distinctive tokens it shares with `track + layout`; the best score wins, a tie is refused.
       This is what makes `Monza` / `Monza_2020` find the "Autodromo Nazionale di Monza" relation
       without a row for that exact layout string: `autodromo`, `nazionale` and `di` are generic,
       so the only distinctive token on either side is `monza`.
    """
    doc = doc if doc is not None else catalogue()
    if not doc:
        return None
    rule = doc.get("normalise") or {}
    relations = [r for r in doc.get("relations") or [] if isinstance(r, dict)]
    if not relations:
        return None

    def make(rel: dict, entry: Mapping, by: str, shared: Sequence[str]) -> Resolution:
        return Resolution(osm_type=str(rel.get("osm_type") or "relation"),
                          osm_id=int(rel.get("osm_id") or 0),
                          osm_name=str(rel.get("osm_name") or ""),
                          game=str(entry.get("game") or game or ""),
                          track=str(entry.get("track") or track or ""),
                          layout=str(entry.get("layout") or layout or ""),
                          entry=entry, relation=rel, matched_by=by,
                          shared=tuple(shared),
                          aliases=dict(entry.get("aliases") or {}))

    # -- 1. the catalogue ---------------------------------------------------------------
    want = {k: _norm_key(v) for k, v in (("game", game), ("track", track), ("layout", layout))}
    for rel in relations:
        for entry in rel.get("game_tracks") or []:
            if not isinstance(entry, dict):
                continue
            same = all(not want[k] or not _norm_key(entry.get(k)) or want[k] == _norm_key(entry.get(k))
                       for k in ("game", "track", "layout"))
            if same:
                return make(rel, entry, "catalogue", ())

    # -- 2. the name rule ---------------------------------------------------------------
    session_words = set(distinctive(track, rule=rule)) | set(distinctive(layout, rule=rule))
    if not session_words:
        return None
    scored = []
    for rel in relations:
        rel_words = set(distinctive(rel.get("osm_name"), rule=rule))
        for tag in ("name:en", "official_name"):
            rel_words |= set(distinctive((rel.get("osm_tags") or {}).get(tag), rule=rule))
        shared = session_words & rel_words
        if shared:
            scored.append((len(shared), rel, sorted(shared)))
    if not scored:
        return None
    scored.sort(key=lambda item: -item[0])
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None                        # ambiguous: two relations share as many tokens
    score, rel, shared = scored[0]
    entry = next((e for e in rel.get("game_tracks") or [] if isinstance(e, dict)), {})
    merged = dict(entry)
    merged.setdefault("track", str(track or ""))
    merged.setdefault("layout", str(layout or ""))
    return make(rel, merged, "name-rule", shared)


# ======================================================================================
# 2. The relation: fetch once, cache on disk, assemble into a ring
# ======================================================================================

def relation_dump_path(osm_id: int, *, cache_dir: str | Path | None = None) -> Path:
    return Path(cache_dir or OSM_CACHE_DIR) / f"relation-{int(osm_id)}.json"


def fetch_relation(osm_id: int, *, cache_dir: str | Path | None = None,
                   force: bool = False, timeout: float | None = None, opener: Any = None,
                   budget: "Budget | None" = None, progress: "Progress | None" = None) -> Path:
    """Download `relation/<id>/full.json` once and keep it.  Re-running is offline.

    The dump is the cache: every later build, test and demo reads it, so a track, once fetched,
    works with the network unplugged.  It is the same URL the Nordschleife pipeline used, and the
    data is ODbL 1.0 (attribution is carried in the table's `source_url`/`licence` fields).

    A fetch that is not already cached says so before it starts, gets one stage's budget
    (`STAGE_BUDGET_S`, or what is left of the `add` that called it) and a request timeout
    (`REQUEST_TIMEOUT_S`), and on failure or timeout raises `AddRefused` naming the relation and the
    bound it hit — with the cache directory left exactly as it was, no half-written dump included.
    """
    dest = relation_dump_path(osm_id, cache_dir=cache_dir)
    if dest.is_file() and not force:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    url = OSM_API.format(kind="relation", ident=int(osm_id))
    what = f"the fetch of OSM relation {int(osm_id)}"
    _progress(progress)(f"fetching OSM relation {int(osm_id)} from {_host(url)} "
                        f"(one request, up to {REQUEST_TIMEOUT_S:g} s) ...")
    try:
        payload = _http(url, timeout=timeout, opener=opener, what=what,
                        budget=(Budget.for_add() if budget is None else budget).stage(what))
    except AddRefused as exc:
        raise AddRefused(f"{what} stopped: {exc}\n"
                         f"nothing was written. Try again in a few minutes, or open\n"
                         f"  {url}\n"
                         f"in a browser and check that the relation id is the circuit you drove") from exc
    try:
        json.loads(payload.decode("utf-8"))      # refuse to cache something that is not JSON
    except (UnicodeDecodeError, ValueError) as exc:
        raise AddRefused(f"{what} stopped: {_host(url)} answered something that is not JSON "
                         f"({exc}); nothing was written. Try again in a few minutes") from exc
    tmp = dest.with_suffix(".json.part")
    tmp.write_bytes(payload)
    os.replace(tmp, dest)                        # atomic: a killed fetch leaves no half cache
    _progress(progress)(f"cached {dest.name} ({len(payload)} bytes)")
    return dest


def load_relation(*, osm_id: int | None = None, path: str | Path | None = None,
                  cache_dir: str | Path | None = None) -> dict:
    """The cached relation dump, from `path` or from the cache.  Never touches the network."""
    if path is None:
        if osm_id is None:
            raise ValueError("give osm_id or path")
        path = relation_dump_path(osm_id, cache_dir=cache_dir)
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(
            f"no OSM relation dump at {path}; run `python3 -m analysis.gazetteer fetch "
            f"--relation {osm_id}` once with a network connection")
    return json.loads(path.read_text(encoding="utf-8-sig") or "{}")


def _ecef(lat: float, lon: float, h: float = 0.0) -> tuple[float, float, float]:
    a = 6378137.0
    f = 1 / 298.257223563
    e2 = f * (2 - f)
    la, lo = math.radians(lat), math.radians(lon)
    n = a / math.sqrt(1 - e2 * math.sin(la) ** 2)
    return ((n + h) * math.cos(la) * math.cos(lo),
            (n + h) * math.cos(la) * math.sin(lo),
            (n * (1 - e2) + h) * math.sin(la))


def _enu_maker(lat0: float, lon0: float):
    x0, y0, z0 = _ecef(lat0, lon0)
    la, lo = math.radians(lat0), math.radians(lon0)
    sl, cl, so, co = math.sin(la), math.cos(la), math.sin(lo), math.cos(lo)

    def convert(lat: float, lon: float) -> tuple[float, float]:
        x, y, z = _ecef(lat, lon)
        dx, dy, dz = x - x0, y - y0, z - z0
        return (-so * dx + co * dy, -sl * co * dx - sl * so * dy + cl * dz)
    return convert


@dataclass
class Ring:
    """One closed circuit as a 2-D polyline in local east/north metres, with arc length."""

    node_ids: tuple[int, ...]
    east: np.ndarray                 # metres, length n (node i)
    north: np.ndarray
    s: np.ndarray                    # arc length at each node, s[0] = 0
    length_m: float
    ways: tuple[dict, ...] = ()      # (way_id, i0, i1, tags) spans into `node_ids`
    closed: bool = True
    reversed_ways: int = 0
    gaps: int = 0
    start_s_m: float | None = None   # arc length of the relation's role=start node
    finish_s_m: float | None = None
    pit_on_right: bool | None = None

    def resample(self, step_m: float = 1.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Closed arrays on a uniform `step_m` grid: (east, north, s)."""
        n = max(8, int(round(self.length_m / step_m)))
        grid = np.linspace(0.0, self.length_m, n, endpoint=False)
        nodes_s = np.append(self.s, self.length_m)
        nodes_e = np.append(self.east, self.east[0])
        nodes_n = np.append(self.north, self.north[0])
        return (np.interp(grid, nodes_s, nodes_e), np.interp(grid, nodes_s, nodes_n), grid)

    def point_at(self, s_m: float) -> tuple[float, float]:
        length = self.length_m
        s = float(s_m) % length if length > 0 else float(s_m)
        nodes_s = np.append(self.s, length)
        return (float(np.interp(s, nodes_s, np.append(self.east, self.east[0]))),
                float(np.interp(s, nodes_s, np.append(self.north, self.north[0]))))

    def as_dict(self) -> dict:
        return {"nodes": len(self.node_ids), "length_m": round(self.length_m, 1),
                "ways": len(self.ways), "closed": bool(self.closed),
                "reversed_ways": int(self.reversed_ways), "gaps": int(self.gaps),
                "start_s_m": None if self.start_s_m is None else round(self.start_s_m, 1),
                "pit_on_right": self.pit_on_right}


def assemble(doc: Mapping) -> Ring:
    """Chain the relation's member ways into one closed ring, in the member order.

    The relation lists its ways in driving order; a way is appended forwards when its first node
    is the current tail and backwards when its last node is (a reversal is counted, because a
    relation that needs many of them is not telling us a direction).  Ways whose ends meet nothing
    are reported as gaps rather than silently bridged with a straight line, and a ring that does
    not close is returned with `closed=False` so the caller can refuse it.
    """
    elements = list((doc or {}).get("elements") or [])
    nodes = {e["id"]: (float(e["lat"]), float(e["lon"])) for e in elements if e.get("type") == "node"}
    ways = {e["id"]: list(e.get("nodes") or []) for e in elements if e.get("type") == "way"}
    tags = {e["id"]: dict(e.get("tags") or {}) for e in elements if e.get("type") == "way"}
    relations = [e for e in elements if e.get("type") == "relation"]
    if not relations:
        raise ValueError("the dump has no relation element")
    rel = relations[0]
    members = list(rel.get("members") or [])
    main = [m["ref"] for m in members
            if m.get("type") == "way" and (m.get("role") or "") != "pit_lane" and m["ref"] in ways]
    if not main:
        raise ValueError("the relation has no way members")

    remaining = list(main)
    first = remaining.pop(0)
    chain = list(ways[first])
    spans = [(first, 0, len(chain) - 1)]
    reversed_ways = 0
    gaps = 0
    while remaining:
        tail = chain[-1]
        for wid in remaining:
            w = ways[wid]
            if not w:
                remaining.remove(wid)
                break
            if w[0] == tail:
                i0 = len(chain) - 1
                chain.extend(w[1:])
                spans.append((wid, i0, len(chain) - 1))
                remaining.remove(wid)
                break
            if w[-1] == tail:
                i0 = len(chain) - 1
                chain.extend(w[::-1][1:])
                spans.append((wid, i0, len(chain) - 1))
                remaining.remove(wid)
                reversed_ways += 1
                break
        else:
            gaps += len(remaining)
            break

    lat0 = sum(nodes[n][0] for n in chain) / len(chain)
    lon0 = sum(nodes[n][1] for n in chain) / len(chain)
    convert = _enu_maker(lat0, lon0)
    xy = [convert(*nodes[n]) for n in chain]
    east = np.array([p[0] for p in xy], float)
    north = np.array([p[1] for p in xy], float)
    s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(east), np.diff(north)))])
    closing = float(np.hypot(east[0] - east[-1], north[0] - north[-1])) if len(east) > 1 else 0.0
    closed = chain[0] == chain[-1] or closing < 1.0
    ring = Ring(node_ids=tuple(chain), east=east, north=north, s=s,
                length_m=float(s[-1] + (0.0 if chain[0] == chain[-1] else closing)),
                ways=tuple({"way_id": wid, "i0": i0, "i1": i1, "tags": tags.get(wid, {})}
                           for wid, i0, i1 in spans),
                closed=closed, reversed_ways=reversed_ways, gaps=gaps)

    # the relation's own start/finish line, when it carries one
    index = {n: i for i, n in enumerate(chain)}
    start_index = None
    for m in members:
        if m.get("type") == "node" and m.get("role") in ("start", "finish") and m["ref"] in index:
            at = float(s[index[m["ref"]]])
            if m["role"] == "start":
                ring.start_s_m = at
                start_index = index[m["ref"]]
            else:
                ring.finish_s_m = at
    # travel direction check: on a circuit whose pit lane is on the racing line's right, the
    # relation's member order is the racing direction (Monza: 95 % of the pit lane lies right)
    pit = [m["ref"] for m in members if m.get("type") == "way" and m.get("role") == "pit_lane"]
    if pit and start_index is not None and pit[0] in ways:
        pit_xy = [convert(*nodes[n]) for n in ways[pit[0]] if n in nodes]
        ring.pit_on_right = _pit_on_right(ring, start_index, pit_xy)
    return ring


def _pit_on_right(ring: Ring, start_index: int,
                  pit_xy: Sequence[tuple[float, float]]) -> bool | None:
    """True when the pit lane lies to the right of the direction of travel at the start line.

    A geometric, data-only direction check: it needs no assumption about which way OSM happened to
    digitise the ring, only the fact that a circuit's pit lane is on one side of the racing line.
    """
    """True when the pit lane lies to the right of the direction of travel at the start line.

    A geometric, data-only direction check: it needs no assumption about which way OSM happened to
    digitise the ring, only the fact that a circuit's pit lane is on one side of the racing line.
    """
    chain = list(ring.node_ids)
    lo, hi = max(0, start_index - 2), min(len(chain) - 1, start_index + 2)
    if hi <= lo:
        return None
    dx = float(ring.east[hi] - ring.east[lo])
    dy = float(ring.north[hi] - ring.north[lo])
    norm = math.hypot(dx, dy)
    if norm <= 0:
        return None
    right = (dy / norm, -dx / norm)
    p0 = (float(ring.east[start_index]), float(ring.north[start_index]))
    votes = total = 0
    for px, py in pit_xy:
        vx, vy = float(px) - p0[0], float(py) - p0[1]
        total += 1
        votes += 1 if vx * right[0] + vy * right[1] > 0 else 0
    return None if not total else votes / total > 0.5


# ======================================================================================
# 2b. Ways the ring does not use: a named detour between two ring stations
# ======================================================================================
#
# A relation is not always one clean ring.  Imola's relation 9291096 carries *both* a simplified
# way across Variante Bassa (1021771403, unnamed) *and* the three ways that draw the chicane
# (`Variante Bassa`, 20.5 + 34.2 + 114.6 m).  `assemble` chains greedily in member order, the
# simplified way reaches the tail node first, and the three named ways are left over — that is the
# `gaps=3` on the shipped Imola table, and the reason Variante Bassa was missing from it.
#
# Such a chain is not a second circuit.  Its two ends are nodes of the ring, so it is the detailed
# geometry of the ring stretch between them, and a name on it belongs to that stretch.  Splicing it
# into the ring is *not* what this does: that would change the ring length by 25 m and invalidate
# the anchor every shipped distance rests on (Imola's was measured on the rig, 2.04 m median).
# Instead the chain is placed *across* the stations its ends sit on, and its own arc length is
# mapped onto that stretch proportionally — one caption, and the ring the anchor was measured
# against is untouched.

@dataclass
class Detour:
    """A chain of relation ways that leaves the ring at one node and rejoins it at another."""

    way_ids: tuple[int, ...]
    name: str
    s0_m: float                             # ring arc length where it leaves
    s1_m: float                             # ring arc length where it returns
    east: np.ndarray                        # its own geometry, metres, driving order
    north: np.ndarray
    t: np.ndarray                           # arc length along it, t[0] = 0
    length_m: float
    pieces: tuple[dict, ...] = ()           # one per member way: way_id, tags, t0_m, t1_m, east, north

    @property
    def span_m(self) -> float:
        return self.s1_m - self.s0_m

    def station(self, t_m: float) -> float:
        """The ring arc length standing for a distance `t_m` along the detour.

        Proportional between the two ends, which are exact because they are ring *nodes*: the
        detour starts and stops exactly where the ring does.  `span_m` is positive because a chain
        whose ends straddle the ring origin is refused by `detached_ways`.
        """
        share = 0.0 if self.length_m <= 0 else min(1.0, max(0.0, float(t_m) / self.length_m))
        return self.s0_m + share * self.span_m

    def as_dict(self) -> dict:
        return {"ways": [int(w) for w in self.way_ids], "name": self.name,
                "length_m": round(self.length_m, 1), "ring_from_m": round(self.s0_m, 1),
                "ring_to_m": round(self.s1_m, 1)}


def _drive_start(nodes: Sequence[int], flipped: bool) -> int:
    return int(nodes[-1]) if flipped else int(nodes[0])


def _drive_end(nodes: Sequence[int], flipped: bool) -> int:
    return int(nodes[0]) if flipped else int(nodes[-1])


def _way_chains(way_ids: Sequence[int], ways: Mapping[int, Sequence[int]]) -> list[list[tuple[int, bool]]]:
    """Order a set of ways into chains by shared end nodes: `[[(way_id, reversed), ...], ...]`.

    Grows both ways from a seed way: a way is appended when its *driving start* is the chain's
    current tail, and prepended when its *driving end* is the chain's current head.  A way whose
    nodes are listed the wrong way round is marked reversed, which is the only reason a chain
    carries the flag; the ring's own `assemble` counts the same thing.
    """
    remaining = [wid for wid in way_ids if ways.get(wid)]
    chains: list[list[tuple[int, bool]]] = []
    while remaining:
        chain: list[tuple[int, bool]] = [(remaining.pop(0), False)]
        for grow_at_tail in (True, False):
            moved = True
            while moved:
                moved = False
                if grow_at_tail:
                    anchor = _drive_end(ways[chain[-1][0]], chain[-1][1])
                else:
                    anchor = _drive_start(ways[chain[0][0]], chain[0][1])
                for other in list(remaining):
                    w = ways[other]
                    if grow_at_tail:
                        step = ((other, False) if w[0] == anchor
                                else (other, True) if w[-1] == anchor else None)
                    else:
                        step = ((other, False) if w[-1] == anchor
                                else (other, True) if w[0] == anchor else None)
                    if step is None:
                        continue
                    if grow_at_tail:
                        chain.append(step)
                    else:
                        chain.insert(0, step)
                    remaining.remove(other)
                    moved = True
                    break
        chains.append(chain)
    return chains


def _chain_nodes(chain: Sequence[tuple[int, bool]], ways: Mapping[int, Sequence[int]]) -> list[int]:
    """The node sequence of a chain, in driving order."""
    out: list[int] = []
    for way_id, flipped in chain:
        nodes = list(ways[way_id])[::-1] if flipped else list(ways[way_id])
        out.extend(nodes if not out else nodes[1:])
    return out


def detached_ways(doc: Mapping, ring: Ring) -> tuple[list[Detour], list[dict]]:
    """Relation ways the ring does not use, placed as detours across the stations they join.

    Returns `(detours, refused)`.  A chain is accepted only when *both* of its free ends are ring
    nodes (so it is this ring's stretch, not another layout), its ends do not straddle the ring
    origin (so its station span is one interval), and its own length is within `DETOUR_RATIO` of
    that span.  Everything else is returned in `refused` with the reason, so a build can print why
    a named way was not placed instead of dropping it silently.
    """
    elements = list((doc or {}).get("elements") or [])
    nodes = {e["id"]: (float(e["lat"]), float(e["lon"])) for e in elements if e.get("type") == "node"}
    ways = {e["id"]: list(e.get("nodes") or []) for e in elements if e.get("type") == "way"}
    tags = {e["id"]: dict(e.get("tags") or {}) for e in elements if e.get("type") == "way"}
    rel = next((e for e in elements if e.get("type") == "relation"), None)
    if rel is None:
        return [], []
    used = {w["way_id"] for w in ring.ways}
    leftover = [m["ref"] for m in (rel.get("members") or [])
                if m.get("type") == "way" and (m.get("role") or "") != "pit_lane"
                and m["ref"] in ways and m["ref"] not in used]
    if not leftover:
        return [], []
    index: dict[int, int] = {}
    for i, node in enumerate(ring.node_ids):
        index.setdefault(node, i)
    known = [nodes[n] for n in ring.node_ids if n in nodes]
    convert = _enu_maker(sum(p[0] for p in known) / len(known),
                         sum(p[1] for p in known) / len(known))

    detours: list[Detour] = []
    refused: list[dict] = []
    for chain in _way_chains(leftover, ways):
        order = _chain_nodes(chain, ways)
        names = sorted({str(tags.get(w, {}).get("name") or "").strip() for w, _ in chain} - {""})
        label = "/".join(names) or f"way {chain[0][0]}"
        ids = [w for w, _ in chain]
        if not order or order[0] not in index or order[-1] not in index:
            refused.append({"name": label, "ways": ids,
                            "why": "its ends are not nodes of the assembled ring, so it is not a "
                                   "stretch of this ring (a second layout, a link road, or a "
                                   "member that does not join the ring)"})
            continue
        s_first = float(ring.s[index[order[0]]])
        s_last = float(ring.s[index[order[-1]]])
        if s_last <= s_first:
            refused.append({"name": label, "ways": ids,
                            "why": f"it joins ring {s_first:.0f} m to {s_last:.0f} m, i.e. across "
                                   f"the ring's origin: its stretch is not one interval on the "
                                   f"lap, so no single [from, to] can carry it"})
            continue
        xy = [convert(*nodes[n]) for n in order if n in nodes]
        east = np.array([p[0] for p in xy], float)
        north = np.array([p[1] for p in xy], float)
        t = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(east), np.diff(north)))])
        length = float(t[-1])
        span = s_last - s_first
        ratio = length / span if span > 0 else float("inf")
        if not DETOUR_RATIO[0] <= ratio <= DETOUR_RATIO[1]:
            refused.append({"name": label, "ways": ids,
                            "why": f"its own length is {length:.0f} m across {span:.0f} m of ring "
                                   f"({ratio:.2f}x, outside {DETOUR_RATIO[0]}-{DETOUR_RATIO[1]}x): "
                                   f"it is not the detailed geometry of that stretch"})
            continue
        pieces = []
        cursor = 0
        for way_id, flipped in chain:
            wnodes = list(ways[way_id])
            nodes_driving = wnodes[::-1] if flipped else wnodes
            n = len(nodes_driving)
            t0 = float(t[cursor])
            t1 = float(t[min(cursor + n - 1, len(t) - 1)])
            pieces.append({"way_id": int(way_id), "tags": tags.get(way_id, {}),
                           "t0_m": t0, "t1_m": t1,
                           "east": east[cursor:cursor + n], "north": north[cursor:cursor + n]})
            cursor += n - 1
        detours.append(Detour(way_ids=tuple(ids), name=label, s0_m=s_first, s1_m=s_last,
                              east=east, north=north, t=t, length_m=length,
                              pieces=tuple(pieces)))
    return detours, refused


def _detour_rows(detour: Detour, aliases: Mapping[str, str], step_m: float) -> list[dict]:
    """One row per named way of a detour, in the table's own unit (ring arc length).

    The way's own geometry gives its shape (where it bends, and how hard); the detour gives its
    place, by the fraction of the detour's length, because the ring there is the simplified way and
    the detour is the drawn one.  Both are reported: `s0_m`/`s1_m` are the ring stations, so the
    table's numbers stay in the ring's frame and the shipped anchor still applies.
    """
    out: list[dict] = []
    for piece in detour.pieces:
        name = str((piece["tags"] or {}).get("name") or "").strip()
        if not name:
            continue
        east = np.asarray(piece["east"], float)
        north = np.asarray(piece["north"], float)
        if east.size < 3:
            continue
        along = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(east), np.diff(north)))])
        if along[-1] <= 0:
            continue
        grid = np.arange(0.0, float(along[-1]), step_m)
        if grid.size < 3:
            grid = np.linspace(0.0, float(along[-1]), 4)
        ge = np.interp(grid, along, east)
        gn = np.interp(grid, along, north)
        kappa = _open_curvature(ge, gn, step_m)
        span = int(kappa.size)
        margin = min(int(round(CURVATURE_WINDOW_M / step_m)), max(0, span // 4))
        core = kappa[margin:span - margin] if span > 2 * margin else kappa
        core = core[np.isfinite(core)]
        if not core.size:
            continue
        peak = int(np.argmax(np.abs(core))) + margin
        kpeak = float(core[int(np.argmax(np.abs(core)))])
        sustained = float(np.mean(np.abs(core) >= 0.5 * CORNER_KAPPA))
        has_corner = abs(kpeak) >= CORNER_KAPPA and sustained >= 0.08
        t0 = float(piece["t0_m"])
        t1 = float(piece["t1_m"])
        apex_t = t0 + float(grid[min(peak, grid.size - 1)])
        out.append({
            "way_id": int(piece["way_id"]),
            "osm_name": name,
            "name": _alias(name, aliases),
            "s0_m": round(detour.station(t0), 1),
            "s1_m": round(detour.station(t1), 1),
            "apex_s_m": round(detour.station(min(apex_t, t1)), 1) if has_corner else None,
            "r_min_m": round(1.0 / abs(kpeak), 1) if has_corner and kpeak else None,
            "direction": ("L" if kpeak > 0 else "R") if has_corner else None,
            "names_a_corner": bool(has_corner),
            "wikidata": (piece["tags"] or {}).get("wikidata"),
            "detour": True,
            "detour_ways": [int(w) for w in detour.way_ids],
            "detour_length_m": round(detour.length_m, 1),
        })
    return out


def _open_curvature(east: np.ndarray, north: np.ndarray, step_m: float) -> np.ndarray:
    """Curvature of an *open* polyline (a detour is not a closed ring: no seam to roll)."""
    try:
        from analysis.corners import curvature_from_position     # noqa: PLC0415 - optional, lazily
        return np.asarray(curvature_from_position(np.asarray(east, float),
                                                  np.asarray(north, float),
                                                  step_m=step_m, wrap=False), float)
    except Exception:                                            # pragma: no cover - fallback path
        return _local_curvature(np.asarray(east, float), np.asarray(north, float), step_m)


# ======================================================================================
# 3. Curvature and named sections
# ======================================================================================

def _local_curvature(east: np.ndarray, north: np.ndarray, step_m: float,
                     window_m: float = CURVATURE_WINDOW_M) -> np.ndarray:
    """Signed curvature (1/m) of a polyline sampled at `step_m`: + is a left-hander."""
    de = np.gradient(east)
    dn = np.gradient(north)
    heading = np.unwrap(np.arctan2(dn, de))
    half = max(1, int(round(window_m / step_m / 2)))
    kernel = np.ones(2 * half + 1) / (2 * half + 1)
    padded = np.pad(heading, half, mode="edge")
    smooth = np.convolve(padded, kernel, mode="valid")
    return np.gradient(smooth) / step_m


def curvature(east: np.ndarray, north: np.ndarray, step_m: float = 1.0,
              window_m: float = CURVATURE_WINDOW_M) -> np.ndarray:
    """The repo's curvature estimator when `analysis.corners` is importable, else the local one."""
    try:
        from analysis.corners import curvature_from_position     # noqa: PLC0415 - optional, lazily
        return np.asarray(curvature_from_position(np.asarray(east, float), np.asarray(north, float),
                                                  step_m=step_m, window_m=window_m), float)
    except Exception:                                            # pragma: no cover - fallback path
        return _local_curvature(np.asarray(east, float), np.asarray(north, float), step_m, window_m)


def _alias(name: str, aliases: Mapping[str, str]) -> str:
    if name in aliases:
        return aliases[name]
    want = normalise(name)
    for src, dst in aliases.items():
        if normalise(src) == want:
            return dst
    return name


def sections(ring: Ring, *, aliases: Mapping[str, str] | None = None,
             step_m: float = 1.0, detours: Sequence[Detour] = ()) -> list[dict]:
    """The relation's named ways, in driving order, with a corner when the way bends.

    One row per named OSM way: `name` (driver-facing, aliases applied), `section` (the OSM name),
    `s0_m`/`s1_m` (OSM arc length), `apex_s_m` (max |curvature| in the way), `r_min_m`,
    `direction` (`L`/`R`, from the sign of the curvature: + is left), and `names_a_corner` — False
    for a named straight such as Monza's `Rettifilo di partenza`, whose name is a stretch of
    track, not a corner.

    `detours` are the relation's named ways that the ring does not use (see `detached_ways`); they
    get rows too, marked `detour: True`, with their span given as the ring stations they join.
    """
    aliases = aliases or {}
    e, n, grid = ring.resample(step_m)
    kappa = curvature(e, n, step_m)
    # roll the closed ring so the seam sits in the middle of the array, then roll the result back
    half = len(grid) // 2
    kappa = np.roll(curvature(np.roll(e, half), np.roll(n, half), step_m), -half)
    out = []
    for way in ring.ways:
        tags = way.get("tags") or {}
        name = str(tags.get("name") or "").strip()
        if not name:
            continue
        s0 = float(ring.s[way["i0"]])
        s1 = float(ring.s[way["i1"]])
        if s1 <= s0:
            continue
        i0 = int(round(s0 / step_m)) % len(grid)
        i1 = int(round(s1 / step_m))
        idx = np.arange(i0, i1) % len(grid)
        local = kappa[idx]
        span = int(local.size)
        # the curvature window smears ~window_m across each end of the way, so a straight whose
        # neighbour is a chicane would otherwise report that chicane's apex as its own corner
        margin = min(int(round(CURVATURE_WINDOW_M / step_m)), max(0, span // 4))
        core = local[margin:span - margin] if span > 2 * margin else local
        core = core[np.isfinite(core)]
        local = local[np.isfinite(local)]
        peak = int(np.argmax(np.abs(core))) + margin if core.size else 0
        kpeak = float(core[int(np.argmax(np.abs(core)))]) if core.size else 0.0
        sustained = float(np.mean(np.abs(core) >= 0.5 * CORNER_KAPPA)) if core.size else 0.0
        has_corner = abs(kpeak) >= CORNER_KAPPA and sustained >= 0.08
        out.append({
            "way_id": int(way["way_id"]),
            "osm_name": name,
            "name": _alias(name, aliases),
            "s0_m": round(s0, 1),
            "s1_m": round(s1, 1),
            "apex_s_m": round(s0 + peak * step_m, 1) if has_corner else None,
            "r_min_m": round(1.0 / abs(kpeak), 1) if has_corner and kpeak else None,
            "direction": ("L" if kpeak > 0 else "R") if has_corner else None,
            "names_a_corner": bool(has_corner),
            "wikidata": tags.get("wikidata"),
        })
    for detour in detours:
        out.extend(_detour_rows(detour, aliases, step_m))
    out.sort(key=lambda row: row["s0_m"])
    return out


# ======================================================================================
# 4. The anchor: measured on a recording, or provisional from the start line
# ======================================================================================

def _lap_grid(x: np.ndarray, z: np.ndarray, step_m: float = 1.0,
              lap_dist: Sequence[float] | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """One lap on a uniform 1 m grid: (x, z, d, length).

    `d` is the game's own `lap_dist_m` when the recording has it, and the 2-D distance along the
    driven line otherwise.  The difference matters: the game's distance is 3-D and the OSM ring is
    2-D, so on the Nordschleife the two differ by 0.15 % — 30 m over the lap, a third of a corner,
    which is enough to lose the match if the wrong one is used.
    """
    if lap_dist is not None:
        d = np.asarray(lap_dist, float)
        keep = np.isfinite(d) & np.isfinite(x) & np.isfinite(z)
        d, xs, zs = d[keep], np.asarray(x, float)[keep], np.asarray(z, float)[keep]
        if d.size > 1 and d[0] > d[-1]:
            d, xs, zs = d[::-1], xs[::-1], zs[::-1]
        d = d - d[0]
    else:
        keep = np.isfinite(x) & np.isfinite(z)
        xs, zs = np.asarray(x, float)[keep], np.asarray(z, float)[keep]
        d = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(xs), np.diff(zs)))])
    grid = np.arange(0.0, d[-1], step_m)
    return np.interp(grid, d, xs), np.interp(grid, d, zs), grid, float(d[-1])


def _procrustes_residual(a: np.ndarray, b: np.ndarray, *,
                         trim: bool = True) -> tuple[np.ndarray, complex, float]:
    """Residual |q*a + t - b| of the best rotation+scale+shift taking `a` onto `b` (complex 2-D).

    `trim` refits on the best 70 % of the correspondences, four times.  That is not cosmetic: a lap
    can be longer than the ring (the Nordschleife 24 h lap has a 4.7 km GP loop the ring does not
    contain), and an untrimmed least-squares fit over those points throws the scale off by 20 % and
    the residual to hundreds of metres, even when 82 % of the lap matches to 2 m.
    """
    mask = np.ones(a.shape, bool)
    r = np.zeros(a.shape)
    q = complex(1.0, 0.0)
    # the first cut is the aggressive one: with 18 % of the points on a part of the lap the ring
    # does not contain, a least-squares fit over all of them is already 20 % wrong, so the "good"
    # points have to be found by rank, not by an absolute threshold
    for cut in ((50, 70, 70, 70) if trim else (100,)):
        if mask.sum() < 50:
            break
        ac = a[mask] - a[mask].mean()
        bc = b[mask] - b[mask].mean()
        denom = float(np.sum(np.abs(ac) ** 2))
        q = complex(1.0, 0.0) if denom <= 0 else complex(np.sum(bc * np.conj(ac)) / denom)
        r = np.abs(q * (a - a[mask].mean()) - (b - b[mask].mean()))
        if cut < 100:
            mask = r <= max(float(np.percentile(r, cut)), 1e-9)
    return r, q, float(abs(q))


def _local_icp(a: np.ndarray, predicted: np.ndarray, ring_e: np.ndarray, ring_n: np.ndarray,
               half: int = 40) -> np.ndarray:
    """Index of the ring sample nearest each lap point, within +-`half` samples of `predicted`.

    A bounded nearest-point step, not a global search: the anchor already says where on the ring
    the lap point belongs, and the question is only whether it belongs a few metres earlier or
    later.  It makes the reported residual the same quantity the shipped Nordschleife table reports
    (distance from the recorded line to the ring), not the arc-length error.
    """
    base = np.round(predicted).astype(int)
    best = np.abs(a - (ring_e[base % ring_e.size] + 1j * ring_n[base % ring_e.size]))
    best_j = base.copy()
    for offset in range(-half, half + 1):
        j = (base + offset) % ring_e.size
        dist = np.abs(a - (ring_e[j] + 1j * ring_n[j]))
        better = dist < best
        best = np.where(better, dist, best)
        best_j = np.where(better, j, best_j)
    return best_j


def anchor_from_lap(lap_x: Sequence[float], lap_z: Sequence[float], ring: Ring, *,
                    lap_dist: Sequence[float] | None = None,
                    step_m: float = 1.0, coarse_step_m: float = 50.0,
                    scale_range: tuple[float, float] = (0.99, 1.01),
                    window_m: float = CURVATURE_WINDOW_M,
                    inlier_m: float = 10.0) -> dict:
    """Measure the scale and shift that put `ring` into the game's `lap_dist_m`.

    The method is the one the Nordschleife table was built with, and it is the reason that table's
    anchor is a *measurement*: the recorded line and the OSM ring are matched by a rigid 2-D map
    (rotation, uniform scale, translation — fitted in the complex plane, which is a closed-form
    least-squares fit, not an optimiser), and the arc-length correspondence is a second,
    1-D least-squares fit of `d = shift + scale * s`.  The first is used to *find* the second and
    to report its residual in metres; only the second is stored in the table, because that is what
    `names.load` needs.

    Steps: curvature cross-correlation over shift (rotation- and offset-free) → refinement of
    (shift, scale) → Procrustes residual → report median/p95/max, the fraction of the lap within
    `inlier_m`, and the longest contiguous inlier window (a lap can be longer than the ring: the
    Nordschleife 24 h lap includes a GP loop the ring does not have, and the window says so).
    """
    x = np.asarray(lap_x, float)
    z = np.asarray(lap_z, float)
    good = np.isfinite(x) & np.isfinite(z)
    x, z = x[good], z[good]
    if x.size < 100:
        raise ValueError("a lap needs at least 100 finite x/z points to anchor")
    gx, gz, grid_d, lap_len = _lap_grid(x, z, step_m, lap_dist)
    k_lap = curvature(gx, gz, step_m, window_m)
    ring_e, ring_n, ring_s = ring.resample(step_m)
    half = len(ring_s) // 2
    k_ring = np.roll(curvature(np.roll(ring_e, half), np.roll(ring_n, half), step_m, window_m), -half)
    length = ring.length_m

    sub = np.arange(0, len(gx), 5)                    # every 5 m is plenty for a shift search
    k_lap_sub = k_lap[sub]
    d_sub = grid_d[sub]

    def correlation(shift: float, scale: float) -> tuple[float, float]:
        s_ring = np.mod((d_sub - shift) / scale, length)
        k = np.interp(s_ring, ring_s, k_ring, period=length)
        ok = np.isfinite(k) & np.isfinite(k_lap_sub)
        if ok.sum() < 50:
            return 0.0, 1.0
        a, b = k_lap_sub[ok], k[ok]
        if a.std() == 0 or b.std() == 0:
            return 0.0, 1.0
        c = float(np.corrcoef(a, b)[0, 1])
        return abs(c), (1.0 if c >= 0 else -1.0)

    def residual_at(shift: float, scale: float, sign: float) -> tuple[np.ndarray, complex, float]:
        s_ring = np.mod((d_sub - shift) / scale, length)
        pe = np.interp(s_ring, ring_s, ring_e, period=length)
        pn = np.interp(s_ring, ring_s, ring_n, period=length)
        a = gx[sub] + 1j * gz[sub]
        b = pe + sign * 1j * pn                   # a mirrored z axis is a reflection of the ring
        return _procrustes_residual(a, b)

    def median_residual(shift: float, scale: float, sign: float) -> float:
        return float(np.median(residual_at(shift, scale, sign)[0]))

    # -- coarse: (shift, scale) together, because d and s differ by up to ~1 % (3-D vs 2-D) ------
    scales = np.unique(np.concatenate([np.arange(scale_range[0], scale_range[1] + 1e-9, 0.005),
                                       [1.0]]))
    candidates: list[tuple[float, float, float, float]] = []
    for candidate_scale in scales:
        for shift in np.arange(0.0, length, coarse_step_m):
            score, sign = correlation(float(shift), float(candidate_scale))
            candidates.append((score, float(shift), float(candidate_scale), sign))
    candidates.sort(key=lambda item: -item[0])
    # a wrong (shift, scale) still correlates a little, so several coarse peaks are refined and the
    # winner is the one whose *rigid 2-D residual* is smallest — that is decisive (metres vs hundreds)
    seeds: list[tuple[float, float, float]] = []
    for score, shift, scale, sign in candidates:
        if score <= 0.05:
            break
        if all(abs(shift - s0) > 60.0 or abs(scale - c0) > 0.002 for s0, c0, _ in seeds):
            seeds.append((shift, scale, sign))
        if len(seeds) >= 8:
            break
    if not seeds:
        seeds = [(0.0, 1.0, 1.0)]

    best_seed = (float("inf"), seeds[0][0], seeds[0][1], seeds[0][2], 0.0)
    for shift0, scale0, sign0 in seeds:
        shift, scale, sign = shift0, scale0, sign0
        for rnd, (dshift, step_s) in enumerate(((25.0, 5.0), (5.0, 1.0))):
            base = median_residual(shift, scale, sign)
            for cand_shift in shift + np.arange(-dshift, dshift + 1e-9, step_s):
                for cand_scale in scale * (1 + np.arange(-0.002, 0.0021, 0.0005)):
                    value = median_residual(float(cand_shift), float(cand_scale), sign)
                    if value < base - 1e-6:
                        base, shift, scale = value, float(cand_shift), float(cand_scale)
        value = median_residual(shift, scale, sign)
        if value < best_seed[0]:
            best_seed = (value, shift, scale, sign, correlation(shift, scale)[0])
    _, shift, scale, sign, score = best_seed
    # bounded polish: +-2 m and +-0.05 %, so a wrong seed cannot run away to a nonsense scale
    base = median_residual(shift, scale, sign)
    for cand_shift in shift + np.arange(-2.0, 2.01, 0.5):
        for cand_scale in scale * (1 + np.arange(-0.0005, 0.00051, 0.0001)):
            value = median_residual(float(cand_shift), float(cand_scale), sign)
            if value < base - 1e-6:
                base, shift, scale = value, float(cand_shift), float(cand_scale)
    best = (score, shift, scale, sign)

    # -- the reported residual ------------------------------------------------------------------
    # Transform the lap into the ring's frame with the rigid map implied by the arc-length
    # correspondence, then measure the distance to the *nearest* ring point within a bounded
    # window.  The shipped Nordschleife table reports this quantity (median 1.64 m); the raw
    # arc-length error is larger (median ~2.5 m here) because it also charges the lap for being
    # 0.15 % longer than the 2-D ring.
    s_pred = np.mod((d_sub - shift) / scale, length)
    predicted = s_pred / step_m
    a_pts = gx[sub] + 1j * gz[sub]
    ring_pts = ring_e + 1j * (sign * ring_n)
    b_arc = np.interp(s_pred, ring_s, ring_pts.real, period=length) + \
        1j * np.interp(s_pred, ring_s, ring_pts.imag, period=length)
    r_arc, q0, map_scale = _procrustes_residual(a_pts, b_arc)
    keep = r_arc <= float(np.percentile(r_arc, 70))
    a_t = q0 * (a_pts - a_pts[keep].mean()) + b_arc[keep].mean()
    j = _local_icp(a_t, predicted, ring_pts.real, ring_pts.imag)
    resid = np.abs(a_t - ring_pts[j])
    q = q0
    inliers = resid <= inlier_m
    if float(np.median(resid)) > 25.0 or inliers.mean() < 0.3:
        return {"status": "failed",
                "why": (f"the best match leaves a median residual of {float(np.median(resid)):.1f} m "
                        f"and only {100 * inliers.mean():.0f} % of the lap within {inlier_m:.0f} m: "
                        f"this recording is not the ring, or the ring is the wrong layout"),
                "scale": round(float(scale), 6), "shift_m": round(float(shift) % length, 2),
                "residual_m": {"median": round(float(np.median(resid)), 2)},
                "ring_length_m": round(length, 1), "correlation": round(best[0], 4)}
    window = _longest_run(d_sub[inliers], lap_len)
    return {
        "status": "measured",
        "method": ("curvature cross-correlation for (shift, scale); residual as the distance from "
                   "the recorded x/z line to the OSM ring under the best rigid 2-D map "
                   "(closed-form Procrustes in the complex plane, rotation + uniform scale + "
                   "translation), inliers within %.0f m" % inlier_m),
        "scale": round(float(scale), 6),
        "shift_m": round(float(shift) % length, 2),
        "wrap_m": round(float(scale * length), 1),
        "ring_length_m": round(length, 1),
        "lap_length_m": round(lap_len, 1),
        "rigid_rotation_deg": round(math.degrees(math.atan2(q.imag, q.real)), 3),
        "rigid_scale": round(map_scale, 6),
        "reflected": bool(sign < 0),
        "correlation": round(best[0], 4),
        "residual_m": {"median": round(float(np.median(resid)), 2),
                       # p95/max over the matched part: the rest of a longer lap has no ring
                       "p95": round(float(np.percentile(resid[inliers], 95)), 2) if inliers.any()
                       else None,
                       "max": round(float(np.max(resid[inliers])), 2) if inliers.any() else None},
        "frac_within_inlier_m": round(float(inliers.mean()), 4),
        "window_m": window,
        "matched_points": int(resid.size),
    }


def _longest_run(d_inside: np.ndarray, lap_len: float) -> list[float]:
    """The longest contiguous span of inlier distances, as [from_m, to_m] (wrapping allowed)."""
    d = np.sort(np.asarray(d_inside, float))
    if d.size == 0:
        return [0.0, 0.0]
    if d.size == 1:
        return [float(d[0]), float(d[0])]
    gaps = np.diff(d)
    wrap_gap = (d[0] + lap_len) - d[-1]
    if wrap_gap > gaps.max() if gaps.size else True:
        return [float(d[0]), float(d[-1])]
    i = int(np.argmax(gaps))
    return [float(d[i + 1]), float(d[i] + lap_len)]


def provisional_anchor(ring: Ring, lap_length_m: float, *, why: str = "") -> dict:
    """An anchor that has not been measured on a recording, and says so.

    Two facts are used and nothing else: OSM's `role=start` node is the timing line, and the game's
    lap distance starts at the timing line; the scale is the ratio of the two lap lengths.  The
    residual is *unknown* — the OSM ring is 2-D and the game's lap distance is not — so
    `residual_m` is `null` and `analysis.names` will not name corners from this anchor unless the
    caller passes `provisional=True`.  With one recording of the track, `anchor_from_lap` replaces
    this block and the names become real.
    """
    if ring.start_s_m is None:
        raise ValueError("the relation has no role=start node, so it cannot give a provisional shift")
    if not (ring.length_m and lap_length_m):
        raise ValueError("a provisional anchor needs both lengths")
    return {
        "status": "provisional",
        "method": ("OSM role=start node is the timing line and the game's lap_dist_m runs from the "
                   "timing line, so shift = the start node's arc length; scale = game lap length / "
                   "OSM ring length.  NOT MEASURED: no recording of this track has been matched."),
        "scale": round(float(lap_length_m) / float(ring.length_m), 6),
        "shift_m": round((-float(lap_length_m) / float(ring.length_m) * float(ring.start_s_m))
                         % float(lap_length_m), 2),
        "wrap_m": round(float(lap_length_m), 1),
        "ring_length_m": round(float(ring.length_m), 1),
        "lap_length_m": round(float(lap_length_m), 1),
        "residual_m": None,
        "why": why or ("no recording of this track exists in this checkout, so the anchor cannot be "
                       "measured; names stay T<n> until one lap is passed to anchor_from_lap"),
    }


# ======================================================================================
# 5. The table — the same schema `analysis/names.py` already reads
# ======================================================================================

def _detour_fields(row: Mapping) -> dict:
    """The extra table fields of a detour row — absent on every ordinary row, so nothing moves."""
    if not row.get("detour"):
        return {}
    return {"detour": True, "detour_ways": list(row.get("detour_ways") or []),
            "detour_length_m": row.get("detour_length_m")}


def build_table(*, game: str, track: str, layout: str, ring: Ring, rows: Sequence[dict],
                anchor: Mapping, lap_length_m: float, source_url: str = "",
                licence: str = "ODbL 1.0 (c) OpenStreetMap contributors",
                relation_id: int = 0) -> dict:
    """Turn the named sections and an anchor into a `simcoach.corner-names/1` document.

    Corner distances (`d0_m`, `apex_d_m`, `d1_m`) are the anchor applied to the OSM arc length, so
    they are in the game's own `lap_dist_m` — which is what makes a stored name survive a slower
    lap, a different line and a re-detection.  A provisional anchor still writes them (the report
    wants to show the table) but the runtime gate in `analysis/names.py` refuses to use them.
    """
    scale = float(anchor.get("scale") or 1.0)
    shift = float(anchor.get("shift_m") or 0.0)

    def to_lap(s: float) -> float:
        return (shift + scale * float(s)) % lap_length_m if lap_length_m > 0 else shift + scale * s

    corners = []
    for row in rows:
        if not row.get("names_a_corner"):
            continue
        corners.append({
            "osm_num": len(corners) + 1,
            "name": row["name"],
            "section": row["osm_name"],
            "dir": row["direction"] or "R",
            "d0_m": round(to_lap(row["s0_m"]), 1),
            "d1_m": round(to_lap(row["s1_m"]), 1),
            "apex_d_m": round(to_lap(row["apex_s_m"]), 1),
            "osv_s0_m": row["s0_m"], "osm_s0_m": row["s0_m"],
            "osm_apex_m": row["apex_s_m"], "osm_s1_m": row["s1_m"],
            "r_min_m": row["r_min_m"],
            "at_junction": False,
            **_detour_fields(row),
        })
    corners.sort(key=lambda c: c["apex_d_m"])
    # `osm_num` numbers the corners in *lap* order, which a detour's row is not in when it is
    # built (it is placed at the ring station it joins, not at the lap distance it lands on)
    for position, corner in enumerate(corners, 1):
        corner["osm_num"] = position
    sections_out = [{"name": row["name"], "osm_name": row["osm_name"],
                     "d0_m": round(to_lap(row["s0_m"]), 1),
                     "d1_m": round(to_lap(row["s1_m"]), 1),
                     "names_a_corner": bool(row["names_a_corner"]),
                     "osm_s0_m": row["s0_m"], "osm_s1_m": row["s1_m"],
                     **_detour_fields(row)} for row in rows]
    named_cover = sum(row["s1_m"] - row["s0_m"] for row in rows)
    regions = _unnamed_regions(rows, lap_length_m, scale, shift, relation_id)
    return {
        "schema": NAMES_SCHEMA,
        "game": game, "track": track, "layout": layout,
        "lap_length_m": float(lap_length_m),
        "source_table": f"OpenStreetMap relation {relation_id}",
        "source_length_m": round(float(ring.length_m), 3),
        "source_url": source_url,
        "licence": licence,
        "direction": "forward",
        "anchor": dict(anchor),
        "corners": corners,
        "sections": sections_out,
        "unnamed_regions": regions,
        "summary": {"corners": len(corners), "named_sections": len(sections_out),
                    "unnamed_regions": len(regions),
                    "ring_length_m": round(ring.length_m, 1),
                    "named_arc_fraction": round(named_cover / max(ring.length_m, 1.0), 3)},
    }


def _unnamed_regions(rows: Sequence[dict], lap_length_m: float, scale: float, shift: float,
                     relation_id: int) -> list[dict]:
    """The stretches of the lap no named OSM way covers — stated, not silently dropped.

    The named ways are intervals on the ring; the anchor maps them onto the lap circle, so they are
    merged *there*, with the wrap handled explicitly: a named stretch that crosses the lap's origin
    is one interval, not two, and a gap that crosses it is one region.
    """
    if not rows:
        return [{"from_m": 0.0, "to_m": round(lap_length_m, 1),
                 "why": f"no named way in OSM relation {relation_id}"}]
    lap = float(lap_length_m) if lap_length_m else float(scale) * max(
        float(r["s1_m"]) for r in rows)
    pieces: list[tuple[float, float]] = []
    for row in rows:
        a = (shift + scale * float(row["s0_m"])) % lap
        b = (shift + scale * float(row["s1_m"])) % lap
        pieces.append((a, b) if a <= b else (a, lap))
        if b < a:
            pieces.append((0.0, b))
    pieces.sort()
    merged: list[list[float]] = []
    for a, b in pieces:
        if merged and a <= merged[-1][1] + 1e-6:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    gaps: list[tuple[float, float]] = []
    cursor = 0.0
    for a, b in merged:
        if a > cursor + 1e-6:
            gaps.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < lap - 1e-6:
        gaps.append((cursor, lap))
    if len(gaps) == 2 and gaps[0][0] <= 1e-6 and gaps[1][1] >= lap - 1e-6:
        gaps = [(gaps[1][0], gaps[0][1] + lap)]       # one gap that crosses the origin
    out = []
    for a, b in gaps:
        if b - a < 1.0:
            continue
        out.append({"from_m": round(a, 1), "to_m": round(b % lap if b > lap else b, 1),
                    "why": f"no named way in OSM relation {relation_id} covers this stretch"})
    return out


def write_table(doc: Mapping, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.part")
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


# ======================================================================================
# 6. Status: what this build can name, and why not
# ======================================================================================

def status(game: object = None, track: object = None, layout: object = None, *,
           doc: Mapping | None = None, data_dir: str | Path | None = None) -> dict:
    """One dictionary a report can print: does this session's track have names, and how good?

    `resolved` is the OSM relation (catalogue or name rule), `table` the shipped table's file name,
    `anchor` its status (`measured`, `provisional` or `missing`) and `quality` the shipped residual
    and corner count.  This is the "match quality" the driver asked for, per track, available
    before any corner is detected.
    """
    doc = doc if doc is not None else catalogue()
    where = Path(data_dir or DATA_DIR)
    out: dict[str, Any] = {"game": game, "track": track, "layout": layout,
                           "resolved": None, "table": None, "anchor": "missing",
                           "quality": {}, "why": ""}
    found = resolve(game, track, layout, doc=doc)
    if found is None:
        out["why"] = (f"no OSM relation matches {track!r}/{layout!r}: add it to "
                      f"{CATALOGUE_PATH.name} with `python3 -m analysis.gazetteer resolve`")
        return out
    out["resolved"] = found.as_dict()
    path = where / str(found.entry.get("table") or "")
    if not found.entry.get("table") or not path.is_file():
        out["why"] = (f"OSM relation {found.osm_id} ({found.osm_name}) is known but no table has "
                      f"been built for {track!r}/{layout!r}")
        return out
    out["table"] = path.name
    try:
        table = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        out["why"] = f"{path.name} is unreadable: {exc}"
        return out
    anchor = table.get("anchor") or {}
    residual = anchor.get("residual_m")
    out["anchor"] = "measured" if residual else ("provisional" if anchor.get("scale") else "missing")
    out["quality"] = {"corners_named": len(table.get("corners") or []),
                      "sections_named": len(table.get("sections") or []),
                      "lap_length_m": table.get("lap_length_m"),
                      "ring_length_m": table.get("source_length_m"),
                      "anchor_residual_median_m": (residual or {}).get("median"),
                      "anchor_residual_p95_m": (residual or {}).get("p95")}
    if out["anchor"] != "measured":
        out["why"] = ("the table exists but its anchor is provisional: names stay T<n> until one "
                      "recording of this track measures it (analysis.gazetteer.anchor_from_lap)")
    return out


# ======================================================================================
# 7. Finding a track's relation in OSM, and adding the whole track in one command
# ======================================================================================

class AddRefused(ValueError):
    """The command refused to guess: an ambiguous match, a ring of the wrong length, a bad anchor.

    A refusal is a *result*, not a crash: the driver gets a sentence saying what was tried, what
    was found and what to pass to settle it (`--relation <id>`), and nothing is written.
    """


#: Accent classes for the Overpass name regex: OSM writes `Nürburgring`, the game writes
#: `Nurburgring_2020`, and a plain substring search for the second finds nothing at all.
_ACCENT_CLASSES = {"a": "aàáâä", "e": "eèéêë", "i": "iìíîï", "o": "oòóôö", "u": "uùúûü",
                   "s": "sß", "c": "cç", "n": "nñ"}


def _token_regex(token: str) -> str:
    """A case-insensitive regex fragment for a token, tolerant of the accents OSM may add."""
    return "".join(f"[{_ACCENT_CLASSES[ch]}]" if ch in _ACCENT_CLASSES else re.escape(ch)
                   for ch in token)


def _name_query(words: Sequence[str], *, limit: int = 200) -> str:
    """One Overpass query for the relations OSM might use for this circuit.

    Three shapes, because OSM uses three and a track can be any of them: `type=circuit` (Imola,
    Monza), `highway=raceway` (Monza's member ways' parent) and `route=road` — the Nordschleife
    is relation 38566, `{"type": "route", "route": "road", "name": "Nürburgring Nordschleife"}`,
    and a query that only asked for circuits finds the *Grand Prix* loop instead of the circuit
    the game drove.
    """
    pattern = "|".join(_token_regex(word) for word in words if word)
    return (f"[out:json][timeout:30];\n(\n"
            f'  relation["type"="circuit"]["name"~"{pattern}",i];\n'
            f'  relation["highway"="raceway"]["name"~"{pattern}",i];\n'
            f'  relation["route"="road"]["name"~"{pattern}",i];\n'
            f");\nout tags {limit};\n")


def _around_query(lat: float, lon: float, radius_m: float, *, limit: int = 200) -> str:
    return (f"[out:json][timeout:30];\n(\n"
            f'  relation(around:{int(radius_m)},{lat:.6f},{lon:.6f})["type"="circuit"];\n'
            f'  relation(around:{int(radius_m)},{lat:.6f},{lon:.6f})["highway"="raceway"];\n'
            f");\nout tags {limit};\n")


#: The public Overpass instance answers 429/502/503 when its queue is full, and its own error page
#: asks for exponential backoff.  Two retries, honouring `Retry-After` when the answer carries one:
#: a busy donation-funded server is not a reason to hammer it, and not a reason to fail the driver's
#: command on the first answer either.  The waits below are a *wish*: a retry is only started while
#: `MIN_ATTEMPT_S` of the stage's budget is left, so the waits can never add up past the deadline.
RETRY_STATUS = (429, 502, 503, 504)
RETRY_DELAYS = (10.0, 30.0)

#: One HTTP request — connect, ask, read the answer — gets this long.  Overpass' own server-side
#: limit is 30 s (`[out:json][timeout:30]`) and its answers are small, so a request that has not
#: answered in 20 s is on a queue that is not going to move for this run.
REQUEST_TIMEOUT_S = 20.0
#: One *stage* — the Overpass name query, the Nominatim lookup, the Overpass `around` query, or one
#: relation fetch — gets this long in total, retries, backoff and reading the answer included.
STAGE_BUDGET_S = 45.0
#: The network phase of one `add` gets this long in total, so the command always comes back.  Every
#: stage takes the smaller of `STAGE_BUDGET_S` and what is left of this, so four stages cannot sum
#: to four times the stage bound.  Before this bound existed, three 120 s Overpass attempts plus
#: 40 s of backoff could hold a driver's console for over six minutes with no output at all.
ADD_NETWORK_BUDGET_S = 120.0
#: An attempt, and the backoff before a retry, is only started while at least this much of the
#: stage's budget is left: an attempt granted a fraction of a second is a request thrown away.
MIN_ATTEMPT_S = 5.0


class Budget:
    """A wall-clock allowance for network work: a deadline no stage can spend past.

    One `add` makes one of these (`ADD_NETWORK_BUDGET_S`) and hands it down; `stage()` cuts a child
    for one stage, which is the smaller of `STAGE_BUDGET_S` and what the parent has left.  `_http`
    reads it: each request is given `min(REQUEST_TIMEOUT_S, remaining())`, and no attempt and no
    backoff starts with less than `MIN_ATTEMPT_S` left.

    It is a wall clock, not a CPU clock: the process is waiting on a socket, not working.  What it
    bounds is the requests this program *starts*.  A single request is bounded by its socket
    timeout, which CPython applies per blocking operation — a server that trickles bytes can
    outlast both, and then the next attempt finds nothing left and the stage stops.  Said plainly
    rather than pretending a deadline can interrupt a read that is already blocked.
    """

    def __init__(self, seconds: float, *, label: str = "the network",
                 deadline: float | None = None) -> None:
        self.given_s = max(0.0, float(seconds))
        self.label = label
        self._deadline = time.monotonic() + self.given_s if deadline is None else float(deadline)

    @classmethod
    def for_add(cls) -> "Budget":
        """The one budget `add_track` hands to every stage it causes."""
        return cls(ADD_NETWORK_BUDGET_S, label="the network phase of `add`")

    def remaining(self) -> float:
        """Seconds left before the deadline, never negative."""
        return max(0.0, self._deadline - time.monotonic())

    def spent(self) -> float:
        """Seconds of this budget already spent."""
        return self.given_s - self.remaining()

    def stage(self, label: str, seconds: float | None = None) -> "Budget":
        """A child budget for one stage: `STAGE_BUDGET_S` or less, ending with the parent."""
        allow = STAGE_BUDGET_S if seconds is None else float(seconds)
        give = min(allow, self.remaining())
        return Budget(give, label=label, deadline=time.monotonic() + give)

    def describe(self) -> str:
        return f"{self.given_s:g} s for {self.label}"


#: A progress line printer: `add_track` and every stage take one, so a test reads the lines instead
#: of scraping stderr and a future page could show them.
Progress = Callable[[str], None]


def _say(line: str) -> None:
    """One progress line, flushed, before a network stage starts.  Stderr, not stdout.

    `add` prints its summary as JSON on stdout, so a redirected run (`> report.txt`) must stay a
    document; a console shows both streams anyway.  A *redirected* Windows console writes cp1252,
    so a track name in a script that code page cannot carry is escaped instead of raised: a
    progress line must never be the thing that ends the command.
    """
    try:
        print(f"osm: {line}", file=sys.stderr, flush=True)
    except UnicodeEncodeError:
        print(f"osm: {line.encode('ascii', 'backslashreplace').decode('ascii')}",
              file=sys.stderr, flush=True)


def _progress(progress: Progress | None) -> Progress:
    """The printer a stage uses: the caller's, or `_say` when the caller gave none."""
    return _say if progress is None else progress


def _host(url: str) -> str:
    """`https://overpass-api.de/api/interpreter` -> `overpass-api.de`, for a line a driver reads."""
    return urllib.parse.urlsplit(url).hostname or url


def _urlopen(url: str, data: bytes | None, timeout: float) -> bytes:
    """The real transport: one request with the identifying User-Agent OSM's policy asks for.

    The one place in this module that opens a socket.  `timeout` is a socket timeout, so a server
    that accepts the connection and then says nothing comes back instead of holding the console.
    """
    request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:      # noqa: S310 - fixed host
        return response.read()


def _worth_retrying(exc: BaseException) -> bool:
    """Would waiting and asking again help?  A timeout or a reset, yes.

    A name that does not resolve or a refused connection, no: nothing is listening, and the driver
    would only wait through the backoff to be told the same thing.
    """
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, (socket.gaierror, ConnectionRefusedError)):
        return False
    return isinstance(reason, OSError)


def _retry_after(exc: BaseException) -> float | None:
    """The `Retry-After` seconds an HTTP answer asked for, when it carries one."""
    headers = getattr(exc, "headers", None)
    value = headers.get("Retry-After") if headers else None
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return None


def _http(url: str, *, data: bytes | None = None, timeout: float | None = None,
          opener: Any = None, budget: Budget | None = None, what: str = "") -> bytes:
    """One HTTP request, retried inside a deadline, never silent about what it waited for.

    `timeout` is the per-request bound and `budget` the stage's; the request is given
    `min(timeout or REQUEST_TIMEOUT_S, budget.remaining())`.  `RETRY_DELAYS` (10 s, 30 s) apply to a
    timeout, a connection reset and the 429/502/503/504 answers a busy Overpass gives, and are
    stretched when the answer asks for `Retry-After` — but only while `MIN_ATTEMPT_S` of the stage
    is left, so the waits stay inside the stage deadline.

    `opener` is the transport when a caller (a test) supplies one: it is called
    `opener(url, data, headers, timeout)`, must honour the `timeout` it is given, returns the
    response body as bytes and may raise what `urlopen` raises.  *Every* attempt goes through it,
    so a fake opener exercises the retry and deadline path rather than bypassing it.
    """
    host = _host(url)
    for_stage = f" for {what}" if what else ""
    if budget is None:
        budget = Budget(ADD_NETWORK_BUDGET_S, label=what or host)
    per_request = REQUEST_TIMEOUT_S if timeout is None else float(timeout)
    last: BaseException | None = None
    unreachable = False                 # the address does not resolve or nothing is listening
    attempts = 0
    delay = 0.0
    for attempt in range(1 + len(RETRY_DELAYS)):
        if delay:
            if budget.remaining() < delay + MIN_ATTEMPT_S:
                break
            time.sleep(delay)
        if budget.remaining() < MIN_ATTEMPT_S:
            break
        grant = min(per_request, budget.remaining())
        attempts += 1
        try:
            if opener is None:
                payload = _urlopen(url, data, grant)
            else:
                payload = opener(url, data, {"User-Agent": USER_AGENT}, grant)
        except urllib.error.HTTPError as exc:
            if exc.code not in RETRY_STATUS:
                raise AddRefused(
                    f"{host} answered {exc.code} {getattr(exc, 'reason', '')}{for_stage}, which is "
                    f"not a busy server: asking again would give the same answer") from exc
            last = exc
            delay = RETRY_DELAYS[attempt] if attempt < len(RETRY_DELAYS) else 0.0
            asked = _retry_after(exc)
            if asked is not None:
                delay = max(delay, asked)
        except OSError as exc:                       # timeout, DNS, connection reset
            last = exc
            if not _worth_retrying(exc):
                unreachable = True
                break
            delay = RETRY_DELAYS[attempt] if attempt < len(RETRY_DELAYS) else 0.0
        else:
            return payload
    if unreachable:
        raise AddRefused(f"{host} could not be reached{for_stage}: {last} — and a name that does "
                         f"not resolve or a refused connection is not retried, because waiting "
                         f"does not change it. Check the connection.")
    spent = budget.spent()
    raise AddRefused(f"{host} did not answer{for_stage}: {attempts} attempt(s) of at most "
                     f"{per_request:g} s in {spent:.1f} s of {budget.describe()}"
                     + (f"; last error: {last}" if last is not None else ""))


def _overpass(query: str, *, opener: Any = None, timeout: float | None = None,
              budget: Budget | None = None, what: str = "") -> dict:
    """One Overpass query, as parsed JSON, refusing to pretend an error page is an answer."""
    body = urllib.parse.urlencode({"data": query}).encode("utf-8")
    payload = _http(OVERPASS_URL, data=body, timeout=timeout, opener=opener, budget=budget,
                    what=what or "the Overpass query")
    try:
        return json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise AddRefused(f"{_host(OVERPASS_URL)} answered {what or 'the Overpass query'} with "
                         f"something that is not JSON ({exc}); a busy instance answers with its own "
                         f"error page, so try again in a few minutes") from exc


def _nominatim(place: str, *, opener: Any = None, timeout: float | None = None,
               budget: Budget | None = None, what: str = "") -> dict | None:
    """One Nominatim place lookup: the first match, or `None` when the place is unknown."""
    query = urllib.parse.urlencode({"format": "json", "limit": 1, "q": place})
    payload = _http(f"{NOMINATIM_URL}?{query}", timeout=timeout, opener=opener, budget=budget,
                    what=what or f"the place lookup for {place!r}")
    try:
        found = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise AddRefused(f"{_host(NOMINATIM_URL)} answered {what or 'the place lookup'} with "
                         f"something that is not JSON ({exc}); try again in a few minutes") from exc
    if not found:
        return None
    first = found[0]
    return {"display_name": first.get("display_name"), "lat": float(first["lat"]),
            "lon": float(first["lon"]), "class": first.get("class"), "type": first.get("type")}


def _candidates_from(payload: Mapping, how: str) -> list[dict]:
    out = []
    for element in (payload or {}).get("elements") or []:
        if element.get("type") != "relation":
            continue
        tags = dict(element.get("tags") or {})
        out.append({"osm_type": "relation", "osm_id": int(element["id"]),
                    "osm_name": str(tags.get("name") or ""), "tags": tags, "found_by": how})
    out.sort(key=lambda c: -len(c["tags"]))
    return out


def search_cache_path(track: object, layout: object, *, cache_dir: str | Path | None = None) -> Path:
    """Where one track's search answer is kept: `osm/search-<track>-<layout>.json`."""
    slug = "-".join(p for p in (normalise(track).replace(" ", "-"),
                                normalise(layout).replace(" ", "-")) if p)
    slug = re.sub(r"[^a-z0-9-]+", "", slug) or "track"
    return Path(cache_dir or OSM_CACHE_DIR) / f"search-{slug}.json"


def search_relations(track: object, layout: object = "", *, cache_dir: str | Path | None = None,
                     force: bool = False, opener: Any = None,
                     include_place: bool = False, budget: Budget | None = None,
                     progress: Progress | None = None) -> dict:
    """Find the raceway relations near a track: **one cached search per track, in stages**.

    Stage `name` is one Overpass query for the track's distinctive words (`monza`, `nordschleife`,
    `imola`), accent-tolerant, over the three relation shapes OSM uses for a circuit
    (`type=circuit`, `highway=raceway`, `route=road`).  Stage `place` — asked for only when the
    caller needs it, i.e. when no relation the name stage found has the game's length — is a
    Nominatim lookup of the word as a place and then one Overpass `around` query: Imola's relation
    is called "Autodromo Internazionale Enzo e Dino Ferrari", so no name search can ever find it.

    The answer — candidates, the queries that produced them and which stages ran — is cached on
    disk under one file per track, so a second run, a second layout of the same track and every
    test are offline.  `force=True` throws the cache away and asks again.

    Each stage says what it is doing before it starts and finishes or times out inside its share of
    `budget` (`STAGE_BUDGET_S` per stage, or less when the `add` that called it has less left):
    a stage that runs out raises `AddRefused` saying what was tried and how to go on without the
    search (`--relation <id>`), and the cache file is not written.  A stage that comes from the
    cache prints nothing at all — the second run of a track is silent and offline.
    """
    path = search_cache_path(track, layout, cache_dir=cache_dir)
    doc: dict[str, Any] = {"schema": SEARCH_SCHEMA, "track": str(track or ""),
                           "layout": str(layout or ""), "stages": [], "queries": [],
                           "candidates": [], "places": [], "fetched_utc": _utc_now()}
    if path.is_file() and not force:
        try:
            cached = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            cached = None
        if isinstance(cached, dict) and cached.get("schema") == SEARCH_SCHEMA:
            doc = cached
            doc.setdefault("stages", [])
            doc.setdefault("queries", [])
            doc.setdefault("candidates", [])
            doc.setdefault("places", [])
    wanted = ["name"] + (["place"] if include_place else [])
    if all(stage in doc["stages"] for stage in wanted):
        return doc

    say = _progress(progress)
    budget = Budget.for_add() if budget is None else budget
    words = [w for w in dict.fromkeys(list(distinctive(track)) + list(distinctive(layout)))
             if len(w) >= 4]
    seen = {int(c.get("osm_id") or 0) for c in doc["candidates"]}
    name_of_track = str(track or "")

    # What one failed search tells the driver: every stage of `add`'s network work, which of them
    # ran, which one stopped, and the relation-by-id way on.  Four stages, one line each, because
    # "it timed out" without "at what" is the message this command used to give: none.
    plan = {"name": f"the name query for {words!r} on {_host(OVERPASS_URL)}",
            "place": (f"the place lookup for {words[0]!r} on {_host(NOMINATIM_URL)}"
                      if words else f"the place lookup on {_host(NOMINATIM_URL)}"),
            "around": f"the around query on {_host(OVERPASS_URL)}",
            "fetch": f"the relation fetch on {_host(OSM_API)}"}
    state = {stage: "not reached" for stage in plan}
    for done in ("name", "place"):
        if done in doc["stages"]:
            state[done] = "done earlier, from the cached search answer"
    if "place" in doc["stages"]:          # the place stage is the Nominatim lookup *and* the around
        state["around"] = "done earlier, from the cached search answer"

    def stopped(stage_name: str, exc: BaseException) -> AddRefused:
        state[stage_name] = f"did not finish: {exc}"
        lines = [f"the OSM search for {name_of_track!r}"
                 + (f" / {str(layout)!r}" if layout else "")
                 + f" stopped in its {stage_name} stage", "what was tried:"]
        lines += [f"  {plan[stage]}: {state[stage]}" for stage in plan]
        lines += ["nothing was written.",
                  "to go on without the search, name the relation yourself:",
                  f"  python3 -m analysis.gazetteer add --folder <session folder> "
                  f"--track {name_of_track!r}"
                  + (f" --layout {str(layout)!r}" if layout else "") + " --relation <id>",
                  "  (the id is the number in https://www.openstreetmap.org/relation/<id>)"]
        return AddRefused("\n".join(lines))

    def absorb(payload: Mapping, how: str) -> None:
        for candidate in _candidates_from(payload, how):
            if candidate["osm_id"] not in seen:
                seen.add(candidate["osm_id"])
                doc["candidates"].append(candidate)

    if "name" not in doc["stages"] and words:
        query = _name_query(words)
        doc["queries"].append({"kind": "overpass-name", "query": query})
        what = f"the Overpass name query for {name_of_track!r}"
        say(f"searching OSM for {name_of_track!r} (relation names on {_host(OVERPASS_URL)}, "
            f"one query, up to {STAGE_BUDGET_S:g} s) ...")
        try:
            payload = _overpass(query, opener=opener, budget=budget.stage(what), what=what)
        except AddRefused as exc:
            raise stopped("name", exc) from exc
        absorb(payload, "name")
        doc["stages"].append("name")
        state["name"] = f"done, {len(doc['candidates'])} relation(s) came back"
        say(f"the name query found {len(doc['candidates'])} relation(s)")
    if include_place and "place" not in doc["stages"] and words:
        what = f"the Nominatim place lookup for {words[0]!r}"
        say(f"looking up {words[0]!r} as a place on {_host(NOMINATIM_URL)} "
            f"(one query, up to {STAGE_BUDGET_S:g} s) ...")
        try:
            place = _nominatim(words[0], opener=opener, budget=budget.stage(what), what=what)
        except AddRefused as exc:
            raise stopped("place", exc) from exc
        doc["stages"].append("place")
        state["place"] = "done, no such place" if place is None else \
            f"done, {place.get('display_name')!r}"
        say("nominatim has no such place" if place is None
            else f"nominatim answered {place.get('display_name')!r}")
        if place is not None:
            query = _around_query(place["lat"], place["lon"], 5000.0)
            doc["places"].append(place)
            doc["queries"].append({"kind": "overpass-around", "query": query})
            what = f"the Overpass around query near {place.get('display_name')!r}"
            say(f"asking {_host(OVERPASS_URL)} for circuit relations within 5000 m of "
                f"{place['lat']:.5f},{place['lon']:.5f} (one query, up to "
                f"{STAGE_BUDGET_S:g} s) ...")
            before = len(doc["candidates"])
            try:
                payload = _overpass(query, opener=opener, budget=budget.stage(what), what=what)
            except AddRefused as exc:
                raise stopped("around", exc) from exc
            absorb(payload, "place")
            state["around"] = (f"done, {len(doc['candidates']) - before} more relation(s) "
                               f"came back")
            say(f"the around query found {len(doc['candidates']) - before} more relation(s)")
    doc["fetched_utc"] = _utc_now()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.part")
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return doc


def _utc_now() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def best_valid_lap(folder: str | Path, *, lap: int | None = None) -> tuple[int, float]:
    """(number, recorded time) of the lap to anchor on: the report's own reference rule.

    `analysis.timeloss.best_lap` is the rule the page uses — fastest *complete* timed lap the game
    did not invalidate — so the anchor is measured on the lap the analysis would call the
    reference.  Imported lazily: this module stays usable (and importable) without `timeloss`,
    which needs `core`.
    """
    from analysis import timeloss                       # noqa: PLC0415 - same package, lazy
    _meta, traces = timeloss.load_session(folder)
    if lap is not None:
        chosen = next((trace for trace in traces if trace.number == int(lap)), None)
        if chosen is None:
            raise AddRefused(f"the folder has no lap {lap}; it has "
                             f"{[trace.number for trace in traces]}")
        return chosen.number, float(chosen.recorded_s or 0.0)
    if not traces:
        raise AddRefused(f"{folder} has no lap file, so there is nothing to anchor on")
    chosen = timeloss.best_lap(traces)
    return chosen.number, float(chosen.recorded_s or 0.0)


def session_identity(folder: str | Path) -> dict:
    """game / track / layout / length from a session folder, and the length its laps measured.

    The game's own `track_length_m` is the length to check a ring against.  A recording that never
    got it (the 2026-11-29 11:34 Nordschleife folder has `track_length_m: 0.0`) is measured from
    its own lap files — the furthest `lap_dist_m` any lap covers — which is the same length the
    analysis uses when `session.json` is silent.
    """
    folder = Path(folder)
    try:
        meta = json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise AddRefused(f"{folder} has no readable session.json ({exc})") from exc
    length = float(meta.get("track_length_m") or 0.0)
    laps = folder / "laps"
    from laps.columns import lap_files as _lap_files

    measured = max((_span_of(path) for path in _lap_files(laps)), default=0.0) \
        if laps.is_dir() else 0.0
    return {"game": str(meta.get("game") or ""), "track": str(meta.get("track") or ""),
            "layout": str(meta.get("layout") or ""), "length_m": length,
            "measured_length_m": measured, "folder": str(folder)}


def _span_of(path: Path) -> float:
    """How much `lap_dist_m` one lap covers (max - min), or 0.0 when it has no distance.

    Read the way the app reads a lap, not with `csv` (rig check 2026-12-05 §10): since v0.3.25
    the rig's drives are converted, so a lap is `laps/lap_NNN.colz` — the binary record — and
    `csv.DictReader` on it died with `UnicodeDecodeError: 'utf-8' codec can't decode byte 0x90`,
    which is the driver adding a track from a drive the driver had just converted. `laps.columns.load` is
    the one reader that answers for all three shapes (a record, a store beside a CSV, a text CSV),
    and asking for the one column this needs keeps it to that column.
    """
    from laps.columns import StoreError, load

    try:
        values = load(path, names=["lap_dist_m"]).values("lap_dist_m")
    except (OSError, StoreError):
        return 0.0                                  # a lap this build cannot read covers nothing
    distances = [float(value) for value in values if isinstance(value, (int, float))]
    return (max(distances) - min(distances)) if distances else 0.0


def _choose_ring(candidates: Sequence[Mapping], identity: Mapping, *,
                 cache_dir: str | Path | None, summary: dict, opener: Any = None,
                 budget: Budget | None = None, progress: Progress | None = None
                 ) -> tuple[list, list, list, bool]:
    """Which candidate rings could be the layout, and why the others could not.

    Returns `(matched, partial, rejected, short_ring)`.  `matched` are whole-lap rings (within
    `ADD_LENGTH_TOLERANCE`), or — when there are none — the single *substantial* partial ring,
    because a layout can be longer than its OSM ring: the 24 h Nordschleife is the 20.8 km ring
    plus a GP loop the ring does not contain.  A small ring inside the lap is a different circuit
    (`Nürburgring Grand Prix Strecke`, 5.1 km of 25.4 km) and is rejected.

    This is where `add` fetches a relation it has never seen, so it is where the fourth network
    stage announces itself: `fetch_relation` prints its line and draws its stage from `budget`.
    """
    matched: list[dict] = []
    partial: list[dict] = []
    rejected: list[dict] = []
    lap = float(identity["length_m"])
    for candidate in candidates:
        dump = relation_dump_path(candidate["osm_id"], cache_dir=cache_dir)
        if not dump.is_file():
            summary.setdefault("requests", []).append(f"relation/{candidate['osm_id']}")
            fetch_relation(candidate["osm_id"], cache_dir=cache_dir, force=False, opener=opener,
                           budget=budget, progress=progress)
        try:
            ring = assemble(load_relation(path=dump))
        except (OSError, ValueError) as exc:
            rejected.append({**candidate, "why": f"cannot be assembled into a ring ({exc})"})
            continue
        if not ring.closed:
            rejected.append({**candidate, "why": f"its ways do not close (gaps={ring.gaps})"})
            continue
        error = (ring.length_m - lap) / lap
        record = {**candidate, "ring_length_m": round(ring.length_m, 2),
                  "length_error": round(abs(error), 5)}
        if abs(error) <= ADD_LENGTH_TOLERANCE:
            matched.append(record)
        elif error < 0 and ring.length_m >= ADD_PARTIAL_MIN * lap:
            partial.append(record)
        elif error < 0:
            rejected.append({**record, "why": f"its ring is {ring.length_m:.0f} m, only "
                                              f"{100 * ring.length_m / lap:.0f} % of the game's "
                                              f"{lap:.0f} m lap: a part of the circuit, not the "
                                              f"layout"})
        else:
            rejected.append({**record, "why": f"its ring is {ring.length_m:.0f} m, longer than the "
                                              f"game's {lap:.0f} m lap, so it cannot be a layout "
                                              f"of it"})
    if not matched and len(partial) == 1:
        return partial, partial, rejected, True
    return matched, partial, rejected, False


def add_track(*, folder: str | Path | None = None, game: str | None = None,
              track: str | None = None, layout: str | None = None,
              length_m: float | None = None, relation_id: int = 0, lap: int | None = None,
              apply: bool = True, cache_dir: str | Path | None = None,
              data_dir: str | Path | None = None, out: str | Path | None = None,
              catalogue_path: str | Path | None = None,
              opener: Any = None, force: bool = False,
              progress: Progress | None = None) -> dict:
    """Add a whole new track's corner names, from one session folder.

    The six steps of G1b, in order, each of which can refuse:

    1. **Identity** — from `session.json` (`game`, `track`, `layout`, `track_length_m`) or from
       `--track/--layout/--length`.  A track with no length anywhere is refused: the length check
       is what tells two layouts of one circuit apart.
    2. **Relation** — the catalogue if it already knows the track (no network at all), else
       `search_relations`.
    3. **Length check** — every candidate's ring is assembled and must be within
       `ADD_LENGTH_TOLERANCE` of the game's own length.  None → refuse; more than one → refuse and
       list them, because a guess here is a wrong map for every corner.
    4. **Fetch and cache** — `fetch_relation` (one request, never repeated).
    5. **Anchor** — on the best valid lap (step 3 of the report's own reference rule), measured by
       `anchor_from_lap`.  A failed anchor (not this ring) refuses the whole add.
    6. **Write** — the table, then the catalogue entry that points at it.

    Steps 2, 3 and 4 are the network, and each of them says so: `progress` (default `_say`, one
    line on stderr, flushed) receives one line before every stage starts and one when it answers.
    The whole network phase is one `Budget` (`ADD_NETWORK_BUDGET_S`, 120 s) and no stage can take
    more than `STAGE_BUDGET_S` (45 s) of it, so this function comes back — with a table, a refusal,
    or the message saying what it tried and how to go on with `--relation <id>`.

    Returns a summary dict.  Nothing is written when `apply=False` (the CLI's `--dry-run`).
    """
    data_dir = Path(data_dir or DATA_DIR)
    catalogue_path = Path(catalogue_path or data_dir / "osm-tracks.json")
    network = Budget.for_add()
    summary: dict[str, Any] = {"folder": None if folder is None else str(folder),
                               "requests": [], "wrote": None, "catalogue": str(catalogue_path)}
    identity = {"game": game or "", "track": track or "", "layout": layout or "",
                "length_m": float(length_m or 0.0), "measured_length_m": 0.0}
    if folder is not None:
        identity.update(session_identity(folder))
        summary["folder"] = str(folder)
        # an explicit argument wins over the folder: `--length` is how a driver says "the game's
        # length is this", e.g. when the recording never got `track_length_m`
        if game:
            identity["game"] = game
        if track:
            identity["track"] = track
        if layout:
            identity["layout"] = layout
        if length_m:
            identity["length_m"] = float(length_m)
    if not identity["track"]:
        raise AddRefused("no track name: pass --folder <session folder> or --track")
    identity["game"] = identity["game"] or "AMS2"
    if not identity["length_m"]:
        identity["length_m"] = float(identity.get("measured_length_m") or 0.0)
    if not identity["length_m"]:
        raise AddRefused(f"the game's track length for {identity['track']} is unknown: pass "
                         f"--length (needed to tell two layouts of one circuit apart)")
    summary["identity"] = identity

    found = resolve(identity["game"], identity["track"], identity["layout"],
                    doc=catalogue(catalogue_path))
    search: dict | None = None
    if relation_id:
        candidates = [{"osm_type": "relation", "osm_id": int(relation_id),
                       "osm_name": "", "tags": {}, "found_by": "given"}]
        summary["searched"] = False
    elif found is not None:
        candidates = [{"osm_type": found.osm_type, "osm_id": found.osm_id,
                       "osm_name": found.osm_name, "tags": dict(found.relation.get("osm_tags") or {}),
                       "found_by": found.matched_by}]
        summary["searched"] = False
    else:
        search = search_relations(identity["track"], identity["layout"], cache_dir=cache_dir,
                                  force=force, opener=opener, budget=network,
                                  progress=progress)
        candidates = list(search.get("candidates") or [])
        summary["searched"] = True

    matched, partial, rejected, short = _choose_ring(candidates, identity, cache_dir=cache_dir,
                                                     summary=summary, opener=opener,
                                                     budget=network, progress=progress)
    if not matched and search is not None and "place" not in (search.get("stages") or []):
        # the name stage found only roads whose names happen to contain the word (`Primolano`
        # contains `imola`) or nothing at all: ask the place stage before refusing
        search = search_relations(identity["track"], identity["layout"], cache_dir=cache_dir,
                                  opener=opener, include_place=True, budget=network,
                                  progress=progress)
        matched, partial, rejected, short = _choose_ring(list(search.get("candidates") or []),
                                                         identity, cache_dir=cache_dir,
                                                         summary=summary, opener=opener,
                                                         budget=network, progress=progress)
    summary["search_queries"] = [] if search is None else [q.get("kind")
                                                           for q in search.get("queries") or []]
    summary["search_stages"] = [] if search is None else list(search.get("stages") or [])
    summary["candidates"] = matched
    summary["partial"] = partial
    summary["rejected"] = rejected
    if short:
        summary["short_ring"] = True
    if not matched:
        lines = [f"no raceway relation near {identity['track']!r} has the game's length "
                 f"({identity['length_m']:.0f} m within {100 * ADD_LENGTH_TOLERANCE:.0f} %): "
                 f"nothing was written"]
        lines += [f"  relation {r['osm_id']} {r['osm_name']!r}: {r.get('why')}"
                  for r in (rejected + partial)[:8]]
        lines += ["pass --relation <id> if you know the relation, or --length if the game's "
                  "length is not what the recording measured"]
        raise AddRefused("\n".join(lines))
    if len(matched) > 1:
        lines = [f"{len(matched)} relations near {identity['track']!r} have the game's length "
                 f"({identity['length_m']:.0f} m): refusing to guess. Pass --relation <id>:"]
        lines += [f"  relation {r['osm_id']} {r['osm_name']!r} ring {r['ring_length_m']:.1f} m "
                  f"({100 * r['length_error']:.2f} % off)" for r in matched]
        raise AddRefused("\n".join(lines))
    chosen = matched[0]
    ring = assemble(load_relation(path=relation_dump_path(chosen["osm_id"], cache_dir=cache_dir)))
    summary["relation"] = {"osm_id": chosen["osm_id"], "osm_name": chosen["osm_name"],
                           "ring_length_m": round(ring.length_m, 2),
                           "length_error": chosen["length_error"],
                           "detached_ways": len(detached_ways(
                               load_relation(path=relation_dump_path(chosen["osm_id"],
                                                                     cache_dir=cache_dir)), ring)[0])}
    if folder is None:
        raise AddRefused("an anchor has to be measured on a recording: pass --folder <session "
                         "folder> (the table is not written from a provisional anchor)")
    number, recorded = best_valid_lap(folder, lap=lap)
    x, z, lap_len, distances = _session_lap_line(folder, number)
    anchor = anchor_from_lap(x, z, ring, lap_dist=distances)
    summary["lap"] = {"number": number, "recorded_s": round(recorded, 3), "points": int(len(x))}
    summary["anchor"] = anchor
    if anchor.get("status") != "measured":
        raise AddRefused(f"the lap could not be matched to relation {chosen['osm_id']}: "
                         f"{anchor.get('why')}. Nothing was written.")
    entry = next((e for e in (catalogue(catalogue_path).get("relations") or [])
                  if int(e.get("osm_id") or 0) == chosen["osm_id"]), None)
    aliases = dict((entry or {}).get("game_tracks", [{}])[0].get("aliases") or {})
    source_doc = load_relation(path=relation_dump_path(chosen["osm_id"], cache_dir=cache_dir))
    detours, refused = detached_ways(source_doc, ring)
    rows = sections(ring, aliases=aliases, detours=detours)
    table_name = _table_name(identity["track"], identity["layout"])
    if out is not None:
        table_name = Path(out).name                  # the catalogue must point at what was written
    elif found is not None and found.entry.get("table"):
        table_name = str(found.entry["table"])       # keep the shipped file name for this track
    table = build_table(game=identity["game"], track=identity["track"],
                        layout=identity["layout"], ring=ring, rows=rows, anchor=anchor,
                        lap_length_m=identity["length_m"],
                        source_url=OSM_API.format(kind="relation", ident=chosen["osm_id"]),
                        relation_id=chosen["osm_id"])
    table["ring"] = {**ring.as_dict(),
                     "detached_ways": sum(len(d.way_ids) for d in detours),
                     "detours": [d.as_dict() for d in detours],
                     "detours_refused": refused}
    summary["table"] = str(Path(out) if out is not None else Path(data_dir) / table_name)
    summary["quality"] = {"corners": len(table["corners"]), "sections": len(table["sections"]),
                          "detours": len(detours),
                          "anchor_residual_median_m": (anchor.get("residual_m") or {}).get("median"),
                          "anchor_residual_p95_m": (anchor.get("residual_m") or {}).get("p95")}
    summary["network"] = _network_summary(network)
    if not apply:
        summary["dry_run"] = True
        return summary
    write_table(table, summary["table"])
    doc = catalogue(catalogue_path) or {"schema": SCHEMA, "relations": []}
    doc.setdefault("relations", [])
    record = next((r for r in doc["relations"] if int(r.get("osm_id") or 0) == chosen["osm_id"]), None)
    if record is None:
        record = {"osm_type": "relation", "osm_id": chosen["osm_id"],
                  "osm_name": chosen["osm_name"] or str((chosen.get("tags") or {}).get("name") or ""),
                  "osm_tags": dict(chosen.get("tags") or {}),
                  "source_url": OSM_API.format(kind="relation", ident=chosen["osm_id"]),
                  "fetched_utc": _utc_now(),
                  "local_dump": _repo_relative(relation_dump_path(chosen["osm_id"],
                                                                  cache_dir=cache_dir)),
                  "game_tracks": []}
        doc["relations"].append(record)
    tracks = record.setdefault("game_tracks", [])
    old = next((e for e in tracks if normalise(e.get("track")) == normalise(identity["track"])
                and normalise(e.get("layout")) == normalise(identity["layout"])), None)
    if old is not None:
        tracks.remove(old)
        aliases = dict(old.get("aliases") or aliases)
    declared = float(length_m or 0.0) or float((old or {}).get("lap_length_m") or 0.0) \
        or float(identity["length_m"])
    tracks.append({"game": identity["game"], "track": identity["track"],
                   "layout": identity["layout"], "lap_length_m": round(declared, 2),
                   "ring_direction": "forward", "aliases": aliases, "table": table_name,
                   "note": (f"Added by `python3 -m analysis.gazetteer add` on "
                            f"{_utc_now()}: ring {ring.length_m:.1f} m against the game's "
                            f"{identity['length_m']:.1f} m, anchored on lap {number} "
                            f"({float(recorded):.3f} s), residual median "
                            f"{(anchor.get('residual_m') or {}).get('median')} m.")})
    doc["relations"].sort(key=lambda r: int(r.get("osm_id") or 0))
    write_catalogue(doc, catalogue_path)
    summary["wrote"] = [summary["table"], str(catalogue_path)]
    summary["network"] = _network_summary(network)
    return summary


def _network_summary(budget: Budget) -> dict:
    """What the network cost, and what it was allowed to cost — printed with the summary."""
    return {"spent_s": round(budget.spent(), 2), "budget_s": round(budget.given_s, 2),
            "request_timeout_s": REQUEST_TIMEOUT_S, "stage_budget_s": STAGE_BUDGET_S,
            "note": ("one request gets request_timeout_s, one stage stage_budget_s, one add "
                     "budget_s in total; the sums are caps, not expectations")}


def _repo_relative(path: str | Path) -> str:
    """`analysis/data/osm/relation-38566.json` rather than an absolute path inside the catalogue."""
    try:
        return str(Path(path).resolve().relative_to(DATA_DIR.parent.parent))
    except ValueError:
        return str(path)


def _table_name(track: object, layout: object) -> str:
    """`analysis/data/<track>-<layout>-names.json`, the shipped naming convention.

    The shipped files keep the game's own spelling (`imolaams2-imola-gp-2005-names.json`, not
    `imola-ams-2-…`), so a table that the catalogue already points at keeps its name: rebuilding a
    track must not leave two tables and a catalogue entry pointing at neither.
    """
    return (f"{normalise(track).replace(' ', '-')}-"
            f"{normalise(layout).replace(' ', '-')}-names.json")


def write_catalogue(doc: Mapping, path: str | Path | None = None) -> Path:
    """Write `osm-tracks.json` atomically, keeping the shipped one-key-per-line shape."""
    path = Path(path or CATALOGUE_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.part")
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


# ======================================================================================
# 7. CLI
# ======================================================================================

def _session_lap_line(folder: str | Path, lap: int
                      ) -> tuple[np.ndarray, np.ndarray, float, np.ndarray | None]:
    """x/z of one lap of a session folder, the folder's lap length, and the game's own distances.

    The distances are the *game's* `lap_dist_m`, not the 2-D length of the recorded line: on the
    Nordschleife the two differ by 0.15 % (30 m over the lap), and `anchor_from_lap` wants the one
    the table will be read in.  `None` when the lap file has no distance column at all.
    """
    folder = Path(folder)
    meta = {}
    try:
        meta = json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        pass
    length = float(meta.get("track_length_m") or 0.0)
    from laps import columns as _columns

    store = _columns.load(_columns.lap_file_of(folder / "laps" / f"lap_{int(lap):03d}.csv"))
    xs = store.values("x_m") if "x_m" in store.column_list() else []
    zs = store.values("z_m") if "z_m" in store.column_list() else []
    x = np.array([float(value) for value in xs if value is not None], float)
    z = np.array([float(value) for value in zs if value is not None], float)
    if not length:
        length = float(meta.get("lap_length_m") or 0.0)
    distances = None
    if "lap_dist_m" in store.column_list():
        values = store.values("lap_dist_m")
        if values and all(value is not None for value in values):
            distances = np.array([float(value) for value in values], float)
    return x, z, length, distances


def build_from_relation(*, relation_id: int, game: str, track: str, layout: str,
                        lap_length_m: float, dump: str | Path | None = None,
                        anchor: Mapping | None = None, aliases: Mapping[str, str] | None = None,
                        cache_dir: str | Path | None = None) -> tuple[Ring, dict]:
    """Assemble the relation, read its named ways, and build the table (provisional by default)."""
    ring = assemble(load_relation(osm_id=relation_id, path=dump, cache_dir=cache_dir))
    if not ring.closed:
        raise ValueError(f"OSM relation {relation_id} does not chain into a closed ring "
                         f"(gaps={ring.gaps}); refusing to build a table from it")
    found = resolve(game, track, layout)
    detours, refused = detached_ways(load_relation(osm_id=relation_id, path=dump,
                                                   cache_dir=cache_dir), ring)
    rows = sections(ring, aliases=aliases if aliases is not None else (found.aliases if found else {}),
                    detours=detours)
    chosen = dict(anchor) if anchor is not None else provisional_anchor(ring, lap_length_m)
    table = build_table(game=game, track=track, layout=layout, ring=ring, rows=rows,
                        anchor=chosen, lap_length_m=lap_length_m,
                        source_url=OSM_API.format(kind="relation", ident=int(relation_id)),
                        relation_id=int(relation_id))
    table["ring"] = {**ring.as_dict(),
                     "detached_ways": sum(len(d.way_ids) for d in detours),
                     "detours": [d.as_dict() for d in detours],
                     "detours_refused": refused}
    table["relief"] = {"ring_direction_check": (
        "pit lane on the right of the racing line at the start node" if ring.pit_on_right
        else "no pit-lane member: direction taken from the recording that measures the anchor")}
    return ring, table


def _main(argv: Sequence[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(prog="python3 -m analysis.gazetteer", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_status = sub.add_parser("status", help="what this build can name for a track")
    p_status.add_argument("--game", default="AMS2")
    p_status.add_argument("--track", required=True)
    p_status.add_argument("--layout", default="")

    p_resolve = sub.add_parser("resolve", help="show the resolution of a track name")
    p_resolve.add_argument("--track", required=True)
    p_resolve.add_argument("--layout", default="")
    p_resolve.add_argument("--game", default="AMS2")

    p_fetch = sub.add_parser("fetch", help="download one OSM relation into the cache")
    p_fetch.add_argument("--relation", type=int, required=True)
    p_fetch.add_argument("--force", action="store_true")

    p_build = sub.add_parser("build", help="build a name table from a cached relation")
    p_build.add_argument("--relation", type=int, required=True)
    p_build.add_argument("--track", required=True)
    p_build.add_argument("--layout", required=True)
    p_build.add_argument("--game", default="AMS2")
    p_build.add_argument("--lap-length", type=float, required=True)
    p_build.add_argument("--dump", default="")
    p_build.add_argument("--out", default="")
    p_build.add_argument("--anchor-from", default="",
                         help="copy the anchor block from this table instead of writing a "
                              "provisional one (a rebuild keeps the measured anchor it shipped)")

    p_add = sub.add_parser("add", help="add a whole new track: search OSM, check, anchor, write",
                           description=(
                               f"Every network stage prints one line before it starts and is "
                               f"bounded: {REQUEST_TIMEOUT_S:g} s per request, {STAGE_BUDGET_S:g} s "
                               f"per stage (retries and backoff included), "
                               f"{ADD_NETWORK_BUDGET_S:g} s for the whole command. A stage that "
                               f"runs out says what it tried and how to go on with --relation <id>,"
                               f" and nothing is written."))
    p_add.add_argument("--folder", default="", help="a recorded session folder of that track")
    p_add.add_argument("--track", default="")
    p_add.add_argument("--layout", default="")
    p_add.add_argument("--game", default="AMS2")
    p_add.add_argument("--length", type=float, default=0.0,
                       help="the game's track length in metres (else from the folder)")
    p_add.add_argument("--relation", type=int, default=0,
                       help="settle an ambiguous search by naming the OSM relation")
    p_add.add_argument("--lap", type=int, default=0, help="anchor on this lap instead of the best")
    p_add.add_argument("--out", default="", help="write the table here")
    p_add.add_argument("--cache-dir", default="", help="where search answers and dumps are cached")
    p_add.add_argument("--dry-run", action="store_true", help="do everything, write nothing")

    p_anchor = sub.add_parser("anchor", help="measure an anchor from a session folder and rewrite")
    p_anchor.add_argument("--folder", required=True)
    p_anchor.add_argument("--lap", type=int, default=1)
    p_anchor.add_argument("--table", required=True)
    p_anchor.add_argument("--relation", type=int, required=True)
    p_anchor.add_argument("--dump", default="")

    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.cmd in ("status", "resolve"):
        found = resolve(args.game, args.track, args.layout)
        print(json.dumps(found.as_dict() if found else None, indent=1))
        if args.cmd == "status":
            print(json.dumps(status(args.game, args.track, args.layout), indent=1))
        return 0 if found else 1

    if args.cmd == "fetch":
        path = fetch_relation(args.relation, force=args.force)
        print(f"cached {path} ({path.stat().st_size} bytes)")
        return 0

    if args.cmd == "build":
        anchor = None
        if args.anchor_from:
            old_doc = json.loads(Path(args.anchor_from).read_text(encoding="utf-8-sig"))
            anchor = dict(old_doc.get("anchor") or {})
            if not anchor:
                raise SystemExit(f"{args.anchor_from} has no anchor block to copy")
        ring, table = build_from_relation(relation_id=args.relation, game=args.game,
                                          track=args.track, layout=args.layout,
                                          lap_length_m=args.lap_length, dump=args.dump or None,
                                          anchor=anchor)
        if args.out:
            out = Path(args.out)
        else:
            known = resolve(args.game, args.track, args.layout)
            out = DATA_DIR / str((known.entry.get("table") if known else "")
                                 or _table_name(args.track, args.layout))
        write_table(table, out)
        print(f"{out}: {len(table['corners'])} named corners, {len(table['sections'])} sections, "
              f"anchor {table['anchor'].get('status', 'measured')}, ring {ring.length_m:.1f} m, "
              f"closed={ring.closed}, reversed_ways={ring.reversed_ways}, gaps={ring.gaps}, "
              f"pit_on_right={ring.pit_on_right}")
        for corner in table["corners"]:
            print(f"  {corner['d0_m']:8.0f}..{corner['d1_m']:8.0f} m  {corner['dir']}  "
                  f"{corner['name']:<12} [OSM {corner['osm_s0_m']:.0f}..{corner['osm_s1_m']:.0f}]")
        return 0

    if args.cmd == "add":
        try:
            summary = add_track(folder=args.folder or None, game=args.game,
                                track=args.track or None, layout=args.layout or None,
                                length_m=args.length or None, relation_id=args.relation,
                                lap=args.lap or None, apply=not args.dry_run,
                                cache_dir=args.cache_dir or None,
                                out=args.out or None)
        except AddRefused as exc:
            print(f"refused: {exc}")
            return 1
        print(json.dumps({k: v for k, v in summary.items() if k != "anchor"}, indent=1))
        print(json.dumps(summary.get("anchor") or {}, indent=1))
        if summary.get("dry_run"):
            print("dry run: nothing was written")
        return 0

    if args.cmd == "anchor":
        table_path = Path(args.table)
        old = json.loads(table_path.read_text(encoding="utf-8-sig"))
        x, z, lap_len, _d = _session_lap_line(args.folder, args.lap)
        ring = assemble(load_relation(osm_id=args.relation, path=args.dump or None))
        found = resolve(old.get("game"), old.get("track"), old.get("layout"))
        anchor = anchor_from_lap(x, z, ring)
        print(json.dumps(anchor, indent=1))
        _, table = build_from_relation(relation_id=args.relation, game=old.get("game"),
                                       track=old.get("track"), layout=old.get("layout"),
                                       lap_length_m=lap_len or float(old.get("lap_length_m") or 0),
                                       dump=args.dump or None, anchor=anchor,
                                       aliases=found.aliases if found else None)
        write_table(table, table_path)
        print(f"rewrote {table_path}: anchor measured, residual median "
              f"{anchor['residual_m']['median']} m")
        return 0

    return 2


if __name__ == "__main__":                       # pragma: no cover
    raise SystemExit(_main())
