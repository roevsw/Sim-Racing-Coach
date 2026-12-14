"""G1b — adding a track is one command, and Imola's two unnamed corners get their names.

What is asserted here, and on what evidence:

* **Variante Bassa was missing because the ring never used its ways.**  Relation 9291096 carries a
  simplified unnamed way (1021771403) across the chicane *and* the three ways that draw it
  (`Variante Bassa`, 20.5 + 34.2 + 114.6 m).  `assemble` chains greedily in member order, the
  simplified way reaches the tail node first, so the three named ways are left over — the
  `gaps=3` on the shipped table.  They are not a second circuit: both ends are ring nodes
  (arc 250.5 m and 394.4 m), so they are the drawn geometry of that 143.9 m stretch, and they are
  placed across it.  The ring the anchor was measured against is **not** changed.
* **Tosa and Variante Alta were unnamed because of the anchor, not the OSM way.**  The rig's
  detected apexes (1,748 m and 3,389 m, from `2026-11-30_imola-first-drive.md` §3) map *inside* their
  ways through the shipped anchor; the 26 m and 40 m by which they miss the stored span are the
  anchor's own along-track slack — `lap_length - scale*ring_length` = 33.0 m on Imola — so the
  matcher allows `slack + max residual` = 43.0 m and nothing more.  On the Nordschleife that
  quantity is 0.0 (its ring is 20.8 km of a 25.4 km lap, so the difference is the GP loop, not
  slack) and the strict rule stands, proved against the real 2026-11-29 11:34 drive.
* **`python3 -m analysis.gazetteer add` is one command**, tested end to end **offline** on the real
  Nordschleife drive from a cached search answer and a cached relation dump, and tested for each
  of its refusals: two relations of the game's length, a ring longer than the lap, and a lap that
  is not the ring.  The search itself is one cached answer per track; the fake opener in
  `test_the_search_is_one_cached_answer_per_track` fails the test if anything goes to the network.

**What cannot be proved here:** there is no Imola recording in the development checkout, so `add --folder` is
not run for Imola.  Its search, its length check, its relation fetch and its table build are all
exercised (the search answer and the dump are the real ones, cached), and the add stops exactly
where it must: at the anchor, which needs a lap.  The Imola apexes used above are the rig report's
recorded numbers, not a recording of ours, and the two names are shown to reach the page through
`analysis.report`'s own `_place_fields`.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import math
import sys
from functools import lru_cache
from pathlib import Path

import pytest
from real_drives import drive, needs, require

HERE = Path(__file__).resolve().parents[1]              # the repository root (tests/ is one below)
REPO = HERE
DATA = REPO / "analysis/data"
IMOLA_TABLE = DATA / "imolaams2-imola-gp-2005-names.json"
IMOLA_DUMP = DATA / "osm/relation-9291096.json"
IMOLA_SEARCH = DATA / "osm/search-imola-ams-2-imola-gp-2005.json"
NOS_SEARCH = DATA / "osm/search-nurburgring-2020-nordschleife-2025-24hr.json"
NOS_DUMP = REPO / "docs/reference/tools/corners/rel38566.json"
MONZA_DUMP = REPO / "docs/reference/tools/corners/rel284565-monza.json"
CATALOGUE = DATA / "osm-tracks.json"
RIG = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
IMOLA = {"game": "AMS2", "track": "ImolaAMS2", "layout": "Imola_GP_2005"}
NOS = {"game": "AMS2", "track": "Nurburgring_2020", "layout": "Nordschleife_2025_24hr"}

# The rig's own lap-3 corner apexes, from `2026-11-30_imola-first-drive.md` §3 (no Imola recording
# exists in the development checkout: these are the recorded numbers, quoted, not re-measured).
RIG_APEX = {"Tamburello": 714.0, "Villeneuve": 1375.4, "Tosa": 1748.0, "Piratella": 2276.0,
            "Acque Minerali": 2865.0, "Variante Alta": 3389.0, "Rivazza": 4131.0,
            "Variante Bassa": 4825.0}

needs_rig = needs(RIG, "the 2026-11-29 11:34 recording")


def _load(name: str, path: Path):
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def gazetteer():
    return _load("gazetteer_g1b", REPO / "analysis/gazetteer.py")


@lru_cache(maxsize=1)
def names():
    return _load("names_g1b", REPO / "analysis/names.py")


def _no_network(url, data=None, headers=None, timeout=None):
    raise AssertionError(f"this test must run offline, but something requested {url}")


class Stub:
    """The corner surface `analysis.names` names: a number and an apex distance."""

    def __init__(self, number: int, apex_m: float):
        self.number = number
        self.apex_m = apex_m
        self.name = None
        self.section = None


# ======================================================================================
# 1. Variante Bassa: why it was missing, and where it goes
# ======================================================================================

def test_the_imola_ring_really_does_leave_the_chicane_out():
    """The diagnosis, from the cached relation: 32 ways chained, 3 named ways left over."""
    g = gazetteer()
    doc = g.load_relation(path=IMOLA_DUMP)
    ring = g.assemble(doc)
    assert ring.closed and ring.gaps == 3 and len(ring.ways) == 32
    chained = {w["way_id"] for w in ring.ways}
    assert 1021771403 in chained                      # the unnamed way across the chicane
    assert {1025616647, 1025616646, 176764793}.isdisjoint(chained)
    detours, refused = g.detached_ways(doc, ring)
    assert not refused and len(detours) == 1
    bassa = detours[0]
    assert bassa.name == "Variante Bassa"
    assert bassa.way_ids == (1025616647, 1025616646, 176764793)
    # it leaves the ring and rejoins it at nodes the ring itself has, i.e. it is that stretch
    assert (round(bassa.s0_m, 1), round(bassa.s1_m, 1)) == (250.5, 394.4)
    assert round(bassa.length_m, 1) == 169.2
    assert 1.1 < bassa.length_m / bassa.span_m < 1.25


def test_rebuilding_the_shipped_imola_table_keeps_every_number_and_adds_variante_bassa():
    """The anchor stays as shipped (2.04 m); every shipped row comes back byte-identical."""
    g = gazetteer()
    shipped = json.loads(IMOLA_TABLE.read_text(encoding="utf-8"))
    _ring, table = g.build_from_relation(
        relation_id=9291096, game="AMS2", track="ImolaAMS2", layout="Imola_GP_2005",
        lap_length_m=shipped["lap_length_m"], anchor=shipped["anchor"], dump=IMOLA_DUMP,
        aliases={"Variante Tamburello": "Tamburello", "Variante Villeneuve": "Villeneuve",
                 "Gresini": "Variante Alta"})
    assert table["anchor"] == shipped["anchor"]
    original = [corner for corner in shipped["corners"] if not corner.get("detour")]
    kept = [corner for corner in table["corners"] if not corner.get("detour")]
    assert len(original) == 15
    assert kept == original                            # all 15 shipped corners, apexes and all
    sections = [row for row in shipped["sections"] if not row.get("detour")]
    assert [s for s in table["sections"] if not s.get("detour")] == sections
    bassa = [corner for corner in table["corners"] if corner.get("detour")]
    assert [corner["name"] for corner in bassa] == ["Variante Bassa"]
    assert round(bassa[0]["apex_d_m"], 1) == 4795.9
    assert round(bassa[0]["d1_m"], 1) == 4813.0
    # the shipped table in the repository is that rebuild: it is not a hand-edited copy
    assert IMOLA_TABLE.is_file()
    on_disk = json.loads(IMOLA_TABLE.read_text(encoding="utf-8"))
    assert on_disk["anchor"] == shipped["anchor"]
    assert [c["name"] for c in on_disk["corners"]] == [c["name"] for c in table["corners"]]


def test_the_ring_the_anchor_was_measured_against_is_unchanged():
    """Splicing the chicane in would add 25 m of ring and invalidate the 2.04 m anchor."""
    g = gazetteer()
    ring = g.assemble(g.load_relation(path=IMOLA_DUMP))
    table = json.loads(IMOLA_TABLE.read_text(encoding="utf-8"))
    assert round(ring.length_m, 1) == 4912.6
    assert table["source_length_m"] == pytest.approx(ring.length_m, abs=0.01)
    assert table["anchor"]["scale"] * ring.length_m < table["lap_length_m"]
    assert table["ring"]["detached_ways"] == 3 and len(table["ring"]["detours"]) == 1


# ======================================================================================
# 2. Tosa and Variante Alta: the anchor's slack, and nothing more
# ======================================================================================

def test_the_tolerance_is_the_anchors_own_slack_and_is_zero_off_a_whole_lap_ring():
    table = names().load(**IMOLA)
    lap, scale, ring = table.lap_length_m, table.scale_m, table.ring_length_m
    slack = abs(lap - scale * ring)
    assert 32.0 < slack < 34.0, slack                       # 33.0 m on the shipped Imola anchor
    assert table.match_slack_m() == pytest.approx(slack + 10.0, abs=0.01)   # + the max residual
    monza = names().load("AMS2", "Monza", "Monza_2020")
    assert monza.match_slack_m() == pytest.approx(31.14, abs=0.01)
    nordschleife = names().load(**NOS)
    assert nordschleife.match_slack_m() == 0.0              # the ring is 20.8 of 25.4 km


def test_tosa_and_variante_alta_are_named_at_the_driven_apexes():
    table = names().load(**IMOLA)
    namer = names().Namer(table)
    # the strict rule is what failed: 1748 m and 3389 m are outside the stored spans
    assert table.at(RIG_APEX["Tosa"]) is None
    assert table.at(RIG_APEX["Variante Alta"]) is None
    assert namer.resolve(RIG_APEX["Tosa"]) == ("Tosa", "Tosa", "nearest")
    assert namer.resolve(RIG_APEX["Variante Alta"]) == ("Variante Alta", "Gresini", "nearest")
    assert namer.resolve(RIG_APEX["Variante Bassa"]) == ("Variante Bassa", "Variante Bassa",
                                                         "nearest")
    for named, apex in RIG_APEX.items():
        assert namer.resolve(apex)[0] == named, (named, apex)
    # what the page would print for the two corners the rig saw as T7 and T11
    corner = Stub(7, RIG_APEX["Tosa"])
    names().Namer(table).apply([corner])
    assert corner.name == "Tosa" and names().Namer.label(corner) == "Tosa"
    # a corner in the stretch the table cannot name gets no name, tolerance or not
    assert namer.resolve(3000.0) == (None, None, None)
    # and a name is not borrowed from far away: 100 m past any stored corner there is none
    assert namer.resolve(table.corners[-1].end_m + 100.0)[0] is None


def test_a_tolerance_match_prints_the_laps_own_apex_not_the_stored_one():
    """G2b(6) one name one place: a corner matched across the slack must not print 100 m off."""
    from analysis import report
    table = names().load(**IMOLA)
    place = names().Namer(table).place(RIG_APEX["Tosa"])
    assert place["source"] == "nearest" and place["apex_m"] is None
    assert place["beyond_m"] == pytest.approx(26.0, abs=0.1)
    fields = report._place_fields(place, RIG_APEX["Tosa"])
    assert fields["at_m"] == RIG_APEX["Tosa"] and fields["name_source"] == "nearest"
    assert fields["name_to_m"] == 1722.0                    # the stored span is still reported


@needs_rig
def test_the_nordschleife_names_do_not_move():
    """A real drive, both rules: the tolerance is inert on a table whose ring is not the lap."""
    sys.path.insert(0, str(REPO))
    from analysis import timeloss
    table = names().load(**NOS)
    assert table.match_slack_m() == 0.0
    _meta, traces = timeloss.load_session(RIG)
    reference = timeloss.best_lap(traces)
    corners = timeloss.find_corners(reference)
    namer = names().Namer(table)

    def strict(apex: float) -> str | None:
        """The pre-G1b rule: inside a stored corner, else inside a named section, else nothing."""
        corner = table.at(apex)
        if corner is not None:
            return corner.name
        section = table.section_at(apex)
        return section.name if section is not None and not section.names_a_corner else None

    labels = [strict(float(c.apex_m)) for c in corners]
    assert [namer.resolve(float(c.apex_m))[0] for c in corners] == labels
    assert sum(name is not None for name in labels) == 51
    assert "Karussell" in labels


# ======================================================================================
# 3. One command: add a track
# ======================================================================================

def _catalogue_without(*osm_ids: int, path: Path) -> Path:
    doc = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    doc["relations"] = [r for r in doc["relations"] if int(r["osm_id"]) not in osm_ids]
    path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    return path


def _cache_with(tmp_path: Path, *dumps: tuple[int, Path], search: Path | None = None,
                searched: Path | None = None) -> Path:
    cache = tmp_path / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    for osm_id, source in dumps:
        (cache / f"relation-{osm_id}.json").write_bytes(source.read_bytes())
    if search is not None:
        (cache / search.name).write_bytes(search.read_bytes())
    if searched is not None:
        (cache / searched.name).write_bytes(searched.read_bytes())
    return cache


@needs_rig
def test_one_command_adds_a_track_end_to_end_offline(tmp_path):
    """`add --folder` on the real 11:34 drive, from a cached search and a cached ring, no network."""
    g = gazetteer()
    data = tmp_path / "data"
    data.mkdir()
    catalogue = _catalogue_without(38566, path=data / "osm-tracks.json")
    cache = _cache_with(tmp_path, (38566, NOS_DUMP), searched=_one_candidate(NOS_SEARCH, tmp_path,
                                                                             38566))
    summary = g.add_track(folder=str(RIG), cache_dir=cache, data_dir=data,
                          catalogue_path=catalogue, opener=_no_network)
    assert summary["identity"]["track"] == "Nurburgring_2020"
    assert summary["searched"] is True and "place" not in summary["search_stages"]
    assert summary["relation"]["osm_id"] == 38566
    assert summary["requests"] == []                      # the ring was already cached
    # the ring is 18 % short of the game's 24 h lap, and the anchor says what it does cover
    assert summary["short_ring"] is True
    anchor = summary["anchor"]
    assert anchor["status"] == "measured"
    assert anchor["residual_m"]["median"] < 4.0
    assert abs(anchor["shift_m"] - 2121.24) < 15.0        # the shipped table's own shift
    lo, hi = anchor["window_m"]
    assert abs(lo - 4351.0) < 60.0 and abs(hi - 25052.0) < 60.0
    # the table and the catalogue entry are written, and the entry resolves without a search
    table_path = Path(summary["wrote"][0])
    assert table_path.is_file() and table_path.parent == data
    entry = json.loads(catalogue.read_text(encoding="utf-8"))
    game_tracks = [e for r in entry["relations"] for e in r["game_tracks"]]
    added = [e for e in game_tracks if e["track"] == "Nurburgring_2020"]
    assert len(added) == 1 and added[0]["table"] == table_path.name
    assert added[0]["lap_length_m"] == 25389.48 or added[0]["lap_length_m"] > 25000
    found = g.resolve("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr", doc=entry)
    assert found is not None and found.osm_id == 38566 and found.entry["table"] == table_path.name
    table = json.loads(table_path.read_text(encoding="utf-8"))
    assert len(table["corners"]) >= 40 and table["anchor"]["status"] == "measured"
    # a second run makes no request at all and does not duplicate the catalogue entry
    again = g.add_track(folder=str(RIG), cache_dir=cache, data_dir=data,
                        catalogue_path=catalogue, opener=_no_network)
    assert again["requests"] == [] and again["relation"]["osm_id"] == 38566
    entry2 = json.loads(catalogue.read_text(encoding="utf-8"))
    assert len([e for r in entry2["relations"] for e in r["game_tracks"]
                if e["track"] == "Nurburgring_2020"]) == 1


def _one_candidate(search: Path, tmp_path: Path, osm_id: int) -> Path:
    """The real cached answer, trimmed to one candidate so the run needs only its dump.

    The live answer for the Nordschleife also lists relation 38567, "Nürburgring Grand Prix
    Strecke": measuring it would cost a second fetch, and `test_a_small_ring_inside_the_lap_is_
    rejected` covers what happens to it.
    """
    doc = json.loads(search.read_text(encoding="utf-8"))
    doc["candidates"] = [c for c in doc["candidates"] if c["osm_id"] == osm_id]
    path = tmp_path / search.name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_a_small_ring_inside_the_lap_is_rejected(tmp_path):
    """A ring that is only part of the lap is a different circuit, not the layout (38567 in OSM).

    Synthetic pairing, stated: the candidate carries Monza's 5,797.9 m ring against the
    Nordschleife's 25,389 m lap, which is the shape of the real 38567 case (5.1 km of 25.4 km)
    without needing a second fetched relation to sit here.
    """
    g = gazetteer()
    data = tmp_path / "data"
    data.mkdir()
    catalogue = _catalogue_without(284565, path=data / "osm-tracks.json")
    cache = _cache_with(tmp_path, (284565, MONZA_DUMP))
    search = {"schema": "simcoach.osm-search/1", "track": "Assen", "layout": "",
              "stages": ["name", "place"], "queries": [], "places": [],
              "candidates": [{"osm_type": "relation", "osm_id": 284565,
                              "osm_name": "a loop inside the lap", "tags": {},
                              "found_by": "name"}]}
    (cache / "search-assen.json").write_text(json.dumps(search), encoding="utf-8")
    with pytest.raises(g.AddRefused) as refused:
        g.add_track(track="Assen", layout="", length_m=25389.48,
                    cache_dir=cache, data_dir=data, catalogue_path=catalogue,
                    opener=_no_network)
    assert "a part of the circuit, not the layout" in str(refused.value)


def test_the_search_is_one_cached_answer_per_track(tmp_path):
    """Two requests the first time (name, then place), none the second time, one file per track."""
    g = gazetteer()
    answers = {
        "overpass-name": {"elements": []},
        "nominatim": [{"display_name": "Imola, Italia", "lat": "44.3535", "lon": "11.7141",
                       "class": "boundary", "type": "administrative"}],
        "overpass-around": {"elements": [{"type": "relation", "id": 9291096,
                                          "tags": {"name": "Autodromo Enzo e Dino Ferrari",
                                                   "type": "circuit"}}]},
    }
    calls: list[str] = []

    def opener(url, data=None, headers=None, timeout=None):
        assert headers and "sim-coach" in headers["User-Agent"]     # an identifying UA
        body = data or b""
        kind = ("nominatim" if "nominatim" in url else
                "overpass-around" if b"around" in body else "overpass-name")
        calls.append(kind)
        return json.dumps(answers[kind]).encode()

    cache = tmp_path / "cache"
    first = g.search_relations("ImolaAMS2", "Imola_GP_2005", cache_dir=cache, opener=opener,
                               include_place=True)
    assert calls == ["overpass-name", "nominatim", "overpass-around"]
    assert first["stages"] == ["name", "place"]
    assert [c["osm_id"] for c in first["candidates"]] == [9291096]
    assert len(list(cache.glob("search-*.json"))) == 1
    second = g.search_relations("ImolaAMS2", "Imola_GP_2005", cache_dir=cache,
                                opener=_no_network, include_place=True)
    assert second["candidates"] == first["candidates"]


def test_add_refuses_two_relations_of_the_same_length(tmp_path):
    """Ambiguity is refused, not guessed: the existing `resolve` rule, kept."""
    g = gazetteer()
    data = tmp_path / "data"
    data.mkdir()
    catalogue = _catalogue_without(9291096, path=data / "osm-tracks.json")
    cache = _cache_with(tmp_path, (9291096, IMOLA_DUMP), (424242, IMOLA_DUMP))
    search = {"schema": "simcoach.osm-search/1", "track": "ImolaAMS2",
              "layout": "Imola_GP_2005", "stages": ["name", "place"],
              "queries": [], "places": [],
              "candidates": [{"osm_type": "relation", "osm_id": 9291096,
                              "osm_name": "Autodromo Enzo e Dino Ferrari", "tags": {},
                              "found_by": "place"},
                             {"osm_type": "relation", "osm_id": 424242,
                              "osm_name": "A duplicate of the same circuit", "tags": {},
                              "found_by": "place"}]}
    (cache / "search-imola-ams-2-imola-gp-2005.json").write_text(json.dumps(search), encoding="utf-8")
    with pytest.raises(g.AddRefused) as refused:
        g.add_track(track="ImolaAMS2", layout="Imola_GP_2005", length_m=4912.52,
                    cache_dir=cache, data_dir=data, catalogue_path=catalogue,
                    opener=_no_network)
    message = str(refused.value)
    assert "refusing to guess" in message and "9291096" in message and "424242" in message
    assert not list(data.glob("*-names.json"))            # nothing was written


def test_add_refuses_a_ring_longer_than_the_lap(tmp_path):
    g = gazetteer()
    data = tmp_path / "data"
    data.mkdir()
    catalogue = _catalogue_without(284565, path=data / "osm-tracks.json")
    cache = _cache_with(tmp_path, (284565, MONZA_DUMP))
    search = {"schema": "simcoach.osm-search/1", "track": "Monza", "layout": "Monza_2020",
              "stages": ["name", "place"], "queries": [], "places": [],
              "candidates": [{"osm_type": "relation", "osm_id": 284565,
                              "osm_name": "Autodromo Nazionale di Monza", "tags": {},
                              "found_by": "name"}]}
    (cache / "search-monza-monza-2020.json").write_text(json.dumps(search), encoding="utf-8")
    with pytest.raises(g.AddRefused) as refused:
        g.add_track(track="Monza", layout="Monza_2020", length_m=4912.52, cache_dir=cache,
                    data_dir=data, catalogue_path=catalogue, opener=_no_network)
    assert "longer than the game" in str(refused.value)
    assert not list(data.glob("*-names.json"))


def test_add_refuses_a_lap_that_is_not_the_ring(tmp_path):
    """The length check is not the proof; the anchor is.  A Nordschleife lap is not Imola."""
    require(RIG, "the 2026-11-29 11:34 recording")
    g = gazetteer()
    data = tmp_path / "data"
    data.mkdir()
    catalogue = _catalogue_without(9291096, path=data / "osm-tracks.json")
    cache = _cache_with(tmp_path, (9291096, IMOLA_DUMP))
    search = {"schema": "simcoach.osm-search/1", "track": "ImolaAMS2",
              "layout": "Imola_GP_2005", "stages": ["name", "place"], "queries": [], "places": [],
              "candidates": [{"osm_type": "relation", "osm_id": 9291096,
                              "osm_name": "Autodromo Enzo e Dino Ferrari", "tags": {},
                              "found_by": "place"}]}
    (cache / "search-imola-ams-2-imola-gp-2005.json").write_text(json.dumps(search), encoding="utf-8")
    with pytest.raises(g.AddRefused) as refused:
        g.add_track(folder=str(RIG), track="ImolaAMS2", layout="Imola_GP_2005",
                    length_m=4912.52, cache_dir=cache, data_dir=data,
                    catalogue_path=catalogue, opener=_no_network)
    assert "could not be matched" in str(refused.value)
    assert not list(data.glob("*-names.json"))


def test_add_stops_at_the_anchor_when_no_recording_exists(tmp_path):
    """Imola has no recording in the development checkout: the command must refuse at the anchor, not invent one.

    The cached answer carries four relations (the name stage found three roads whose names contain
    "Primolano"), and only the circuit's dump is cached here, so the answer is trimmed to it with the
    same helper the Nordschleife test uses.  That trim is not cosmetic: `fetch_relation` used to
    ignore the caller's `opener` and go straight to `urlopen`, so this test was quietly fetching
    relation 1741043 from api.openstreetmap.org on every run while claiming to be offline.
    """
    g = gazetteer()
    data = tmp_path / "data"
    data.mkdir()
    cache = _cache_with(tmp_path, (9291096, IMOLA_DUMP),
                        search=_one_candidate(IMOLA_SEARCH, tmp_path, 9291096))
    with pytest.raises(g.AddRefused) as refused:
        g.add_track(track="ImolaAMS2", layout="Imola_GP_2005", length_m=4912.52,
                    cache_dir=cache, data_dir=data, opener=_no_network)
    assert "anchor has to be measured on a recording" in str(refused.value)
    # everything before the anchor did run, offline, off the cached real answer
    assert not list(data.glob("*-names.json"))


def test_the_cached_imola_search_answer_is_the_real_one():
    """The shipped cache is an Overpass/Nominatim answer, not a fixture written by hand."""
    doc = json.loads(IMOLA_SEARCH.read_text(encoding="utf-8"))
    assert doc["schema"] == "simcoach.osm-search/1"
    assert doc["stages"] == ["name", "place"]
    assert doc["places"] and doc["places"][0]["display_name"].startswith("Imola")
    assert [c["osm_id"] for c in doc["candidates"] if c["found_by"] == "place"] == [9291096]
    assert all("overpass" in q["kind"] for q in doc["queries"]) and len(doc["queries"]) == 2
    nos = json.loads(NOS_SEARCH.read_text(encoding="utf-8"))
    assert [c["osm_id"] for c in nos["candidates"]] == [38566, 38567]


# ======================================================================================
# 4. The tolerance can only add a name next to a stored corner, never move one
# ======================================================================================

def test_a_name_reaches_across_the_lap_origin():
    """A corner 2 m before the line and one 2 m after it are 4 m apart, not 4,910 m."""
    module = names()
    doc = {"schema": module.NAMES_SCHEMA, "game": "T", "track": "T", "layout": "L",
           "lap_length_m": 1000.0, "source_length_m": 1000.0,
           "anchor": {"scale": 1.0, "shift_m": 0.0,
                      "residual_m": {"median": 1.0, "p95": 2.0, "max": 9.0}},
           "corners": [{"name": "Last", "dir": "L", "d0_m": 990.0, "d1_m": 998.0,
                        "apex_d_m": 994.0},
                       {"name": "First", "dir": "L", "d0_m": 2.0, "d1_m": 10.0,
                        "apex_d_m": 6.0}],
           "sections": [], "unnamed_regions": []}
    table = module._build(doc)
    assert table.match_slack_m() == pytest.approx(9.0, abs=0.01)    # 0 slack + max residual
    # an apex 2 m before the first corner's span, i.e. just across the line, is that corner
    assert module.Namer(table).resolve(0.5)[0] == "First"
    # and one just past the last corner's end is the last corner, not the first
    assert module.Namer(table).resolve(998.5)[0] == "Last"
    assert table.nearest(0.5).name == "First" and table.nearest(998.5).name == "Last"

@pytest.mark.parametrize("key", [IMOLA, NOS, {"game": "AMS2", "track": "Monza", "layout": "Monza_2020"}])
def test_the_tolerance_never_gives_a_place_another_corners_name(key):
    """Every metre of all three shipped tables: a label may appear next to a corner, never change.

    The tolerance is a bound on how far a name reaches, not a licence: a distance that had a name
    keeps exactly that name, and a distance that gains one is within `match_slack_m()` of the stored
    span it gained it from.  Swept every metre, because a recording is not available for every
    track (there is no Monza session in the development checkout) and the rule has to hold everywhere.
    """
    table = names().load(**key)
    namer = names().Namer(table)
    tolerance = table.match_slack_m()

    def strict(distance: float) -> str | None:
        corner = table.at(distance)
        if corner is not None:
            return corner.name
        section = table.section_at(distance)
        return section.name if section is not None and not section.names_a_corner else None

    def gap(distance: float) -> float:
        return min(0.0 if c.start_m <= distance <= c.end_m
                   else min(abs(distance - c.start_m), abs(distance - c.end_m))
                   for c in table.corners)

    gained = 0
    for metre in range(int(table.lap_length_m)):
        before, after = strict(float(metre)), namer.resolve(float(metre))[0]
        assert after == before or before is None, (key, metre, before, after)
        if after is not None and before is None:
            gained += 1
            assert gap(float(metre)) <= tolerance + 1e-6, (key, metre, gap(float(metre)))
    if tolerance == 0.0:
        assert gained == 0


def test_a_dry_run_writes_nothing(tmp_path):
    require(RIG, "the 2026-11-29 11:34 recording")
    g = gazetteer()
    data = tmp_path / "data"
    data.mkdir()
    catalogue = _catalogue_without(38566, path=data / "osm-tracks.json")
    before = catalogue.read_bytes()
    cache = _cache_with(tmp_path, (38566, NOS_DUMP),
                        searched=_one_candidate(NOS_SEARCH, tmp_path, 38566))
    summary = g.add_track(folder=str(RIG), cache_dir=cache, data_dir=data,
                          catalogue_path=catalogue, opener=_no_network, apply=False)
    assert summary["dry_run"] is True and summary["anchor"]["status"] == "measured"
    assert not list(data.glob("*-names.json")) and catalogue.read_bytes() == before


def test_the_build_command_rebuilds_from_a_shipped_anchor(tmp_path):
    """The documented one-liner that rebuilt the Imola table, end to end through argparse."""
    g = gazetteer()
    out = tmp_path / "imola-names.json"
    code = g._main(["build", "--relation", "9291096", "--track", "ImolaAMS2",
                    "--layout", "Imola_GP_2005", "--lap-length", "4912.52",
                    "--dump", str(IMOLA_DUMP), "--anchor-from", str(IMOLA_TABLE),
                    "--out", str(out)])
    assert code == 0 and out.is_file()
    built = json.loads(out.read_text(encoding="utf-8"))
    shipped = json.loads(IMOLA_TABLE.read_text(encoding="utf-8"))
    assert built["anchor"] == shipped["anchor"]          # the rig's 2.04 m anchor, untouched
    assert [c["name"] for c in built["corners"]] == [c["name"] for c in shipped["corners"]]


# ======================================================================================
# 5. The page: the Report tab says Tosa, Variante Alta, Variante Bassa
# ======================================================================================
#
# There is no Imola recording in the development checkout, so the session here is **synthetic and said to be**:
# laps whose speed dips at the apexes the rig report quotes (`2026-11-30_imola-first-drive.md` §3 —
# Tamburello 97 km/h at 714 m, Tosa 71 at 1,748, Acque Minerali 78 at 2,865, Variante Alta 65 at
# 3,389, Rivazza 77 at 4,131, Variante Bassa 66 at 4,825) on a 4,912.52 m lap.  What it proves is
# the *plumbing*: a corner the detector finds at those distances is labelled with the name on the
# Report tab, not `T<n>`.  What it does not prove is anything about the rig's own line — that needs
# the recording.

RIG_MINIMA = (("Tamburello", 714.0, 97.0), ("Villeneuve", 1375.4, 95.0), ("Tosa", 1748.0, 71.0),
              ("Piratella", 2276.0, 90.0), ("Acque Minerali", 2865.0, 78.0),
              ("Variante Alta", 3389.0, 65.0), ("Rivazza", 4131.0, 77.0),
              ("Variante Bassa", 4825.0, 66.0))
IMOLA_LAP_M = 4912.52


def _imola_shaped_lap(*, vmax: float, squeeze: float) -> tuple[list[dict], float]:
    """One Imola-shaped lap: 1 m spacing, a speed dip at each of the rig's apexes."""
    def speed(distance: float) -> float:
        value = vmax
        for _name, apex, minimum in RIG_MINIMA:
            for centre in (apex, apex + IMOLA_LAP_M, apex - IMOLA_LAP_M):
                value = min(value, vmax - (vmax - minimum * squeeze)
                            * math.exp(-((distance - centre) / 45.0) ** 2))
        return value

    rows, clock, distance = [], 0.0, 0.0
    while distance < IMOLA_LAP_M:
        value = speed(distance)
        rows.append({"t_s": f"{clock:.6f}", "lap_dist_m": f"{distance:.6f}",
                     "speed_kmh": f"{value:.6f}",
                     "throttle": "0.0" if value < vmax - 6 else "1.0",
                     "brake": "1.0" if speed(distance + 6.0) < value - 0.2 else "0.0",
                     "steering": "0.0", "gear": "6", "rpm": "9000.0", "lap_valid": "1"})
        clock += 1.0 / max(value / 3.6, 1.0)
        distance += 1.0
    return rows, clock


def _write_imola_shaped_session(folder: Path) -> Path:
    """Two laps — a reference and a slower one to compare against — under one session.json."""
    (folder / "laps").mkdir(parents=True, exist_ok=True)
    meta = []
    for number, (vmax, squeeze) in ((1, (205.0, 1.0)), (2, (200.0, 0.98))):
        rows, clock = _imola_shaped_lap(vmax=vmax, squeeze=squeeze)
        with (folder / f"laps/lap_{number:03d}.csv").open("w", encoding="utf-8",
                                                          newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        meta.append({"number": number, "time_s": round(clock, 3), "type": "timed", "valid": True})
    (folder / "session.json").write_text(json.dumps({
        "format_version": 1, "game": "AMS2", "track": "ImolaAMS2", "layout": "Imola_GP_2005",
        "track_length_m": IMOLA_LAP_M, "source": "native_ams2", "channels_source": "measured",
        "laps": meta}, indent=1), encoding="utf-8")
    return folder


def test_the_report_tab_names_the_three_corners_the_page_showed_as_t(tmp_path):
    """End to end: the shipped table -> analysis.report -> the Report tab's own HTML."""
    sys.path.insert(0, str(REPO))
    from analysis.report import build_report
    from core.serve import _report_body

    folder = _write_imola_shaped_session(tmp_path / "2026-11-30_0014_ams2_imolaams2_a")
    report = build_report(folder)
    labels = {corner["label"] for entry in report.get("per_lap") or []
              for corner in entry.get("corners") or []}
    for expected in ("Tosa", "Variante Alta", "Variante Bassa"):
        assert expected in labels, labels
    # the reference lap's own corner list, as the report builds it
    reference = [corner["label"] for corner in report.get("corners") or []]
    assert [label for label in reference if label in ("Tosa", "Variante Alta",
                                                      "Variante Bassa")] == \
        ["Tosa", "Variante Alta", "Variante Bassa"]
    # and the HTML the Report tab renders for the compared lap says the names, not T<n>
    html = _report_body(report, 2)
    for expected in ("Tosa", "Variante Alta", "Variante Bassa"):
        assert expected in html, expected
    assert report["corner_names"]["anchor_residual_m"] == 2.04


def test_add_measures_a_converted_lap_not_only_the_text_it_came_from(tmp_path):
    """`add`'s length check reads a lap the way the app reads it: `laps.columns`, not `csv`.

    Rig check 2026-12-05 §10: `gazetteer add` on a drive the driver had just converted died with
    `UnicodeDecodeError: 'utf-8' codec can't decode byte 0x90 in position 3859` — `_span_of` opened
    `laps/lap_001.colz` with `csv.DictReader`, and `0x90` is a byte of the record's own compressed
    block. Since v0.3.25 that is what the rig's 33 converted drives look like: no `lap_NNN.csv` at
    all, so this is the shape a drive is in when the driver adds a track from a new recording.

    The number is the point of the read: `_span_of` measures the furthest `lap_dist_m` a lap covers
    and `add` compares a candidate OSM ring against it, so the same folder must measure the same
    length **before and after** `ingest.convert.convert_files`. A conversion that lost the
    measurement would make `add` refuse a ring it had just accepted.
    """
    sys.path.insert(0, str(REPO))
    from analysis import gazetteer
    from core.csvio import parse_value, write_csv
    from ingest.convert import convert_files

    folder = tmp_path / "2026-11-30_0014_ams2_imolaams2_converted"
    (folder / "laps").mkdir(parents=True, exist_ok=True)
    meta = []
    for number, (vmax, squeeze) in ((1, (205.0, 1.0)), (2, (200.0, 0.98))):
        text_rows, clock = _imola_shaped_lap(vmax=vmax, squeeze=squeeze)
        names = list(text_rows[0])
        # written by the app's own writer, not by `csv`: `convert_files` proves a record by rendering
        # it back to the file's bytes, and those bytes are `format_value`'s (six decimals, `\r\n`)
        write_csv(folder / f"laps/lap_{number:03d}.csv", names,
                  [{name: parse_value(name, row[name]) for name in names} for row in text_rows])
        meta.append({"number": number, "time_s": round(clock, 3), "type": "timed", "valid": True})
    (folder / "session.json").write_text(json.dumps({
        "format_version": 1, "game": "AMS2", "track": "ImolaAMS2", "layout": "Imola_GP_2005",
        "track_length_m": IMOLA_LAP_M, "source": "native_ams2", "channels_source": "measured",
        "laps": meta}, indent=1), encoding="utf-8")

    text = gazetteer.session_identity(folder)
    assert text["measured_length_m"] == pytest.approx(IMOLA_LAP_M, abs=2.0), text
    answer = convert_files(folder)
    assert not answer["failures"], answer["failures"]
    assert not list((folder / "laps").glob("*.csv")), "the conversion left a text lap behind"
    assert len(list((folder / "laps").glob("*.colz"))) == 2
    converted = gazetteer.session_identity(folder)
    assert converted["measured_length_m"] == pytest.approx(text["measured_length_m"], abs=1e-6)
    # and the single-lap read, which is the one that met the record and raised
    assert gazetteer._span_of(folder / "laps" / "lap_001.colz") == \
        pytest.approx(text["measured_length_m"], abs=1e-6)
