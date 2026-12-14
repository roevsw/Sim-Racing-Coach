"""Tests for `analysis/names.py` — Nordschleife corner names (problem item 4).

Run from the repo root:

    python3 -m pytest tests/test_names.py -q

Two groups:

* the table itself (no recording needed): 50 corners, 50 unique names, intervals inside the measured
  Nordschleife window, the interval lookup, the wrap, and the three ways it must degrade to `T<n>`;
* the real 2026-11-29 11:34 drive (`sessions/` on the rig, `.scratch/rig/` here; skipped when a
  machine has neither — `tests/real_drives.py`): the names a driver
  knows, in the order the track has them, the Karussell as the tightest named left-hander, no
  duplicate labels on the page, and the anchor *re-measured* from the OSM geometry rather than taken
  from the data file's own claim.
"""

from __future__ import annotations

import importlib.util
import json
import math
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest
from real_drives import drive, lap, needs

HERE = Path(__file__).resolve().parents[1]          # the repository root (tests/ is one below it)
REPO = HERE
RIG = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
TABLE_JSON = HERE / "analysis/data/nordschleife-2025-24hr-names.json"
OSM_REL = REPO / "docs/reference/tools/corners/rel38566.json"
LAP_LENGTH = 25389.48
KEY = {"game": "AMS2", "track": "Nurburgring_2020", "layout": "Nordschleife_2025_24hr"}

needs_rig = needs(RIG, "the 2026-11-29 11:34 recording")
needs_osm = pytest.mark.skipif(not OSM_REL.is_file(), reason="the OSM relation dump is not here")


# --------------------------------------------------------------------------------------
# The module under test: the repo's copy once integrated, this folder's copy otherwise
# --------------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def names():
    sys.path.insert(0, str(REPO))
    try:
        from analysis import names as integrated          # the integrated copy, when present
        if Path(integrated.__file__).resolve() == (REPO / "analysis/names.py").resolve():
            return integrated
    except Exception:
        pass
    spec = importlib.util.spec_from_file_location("names_under_test", HERE / "analysis/names.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["names_under_test"] = module                # dataclasses need the entry
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def table():
    return names().load(**KEY)


@lru_cache(maxsize=4)
def lap_rows(number: int) -> tuple[dict, ...]:
    """One lap's rows, through the app's reader — the text lap here, the record on the rig.

    Rig check 2026-12-05 §10: this opened `laps/lap_003.csv` with `csv`, and the rig's converted
    drives have no such file (the lap is `laps/lap_003.colz`). `real_drives.lap` resolves the lap
    the way `laps.columns.lap_file_of` does and answers the same rows from either shape.
    """
    return tuple(dict(row) for row in lap(RIG, number)[1])


@lru_cache(maxsize=4)
def detected(number: int):
    sys.path.insert(0, str(REPO))
    from analysis.corners import detect_session
    return detect_session({number: list(lap_rows(number))}, track_length_m=LAP_LENGTH,
                          game=KEY["game"], track=KEY["track"], layout=KEY["layout"])


def named_corners(number: int):
    corner_set = detected(number)
    names().apply(corner_set.corners, **KEY)
    return corner_set.corners


# --------------------------------------------------------------------------------------
# The table
# --------------------------------------------------------------------------------------

def test_the_table_has_fifty_corners_and_fifty_distinct_names():
    t = table()
    assert t.available, t.reason
    assert len(t.corners) == 50
    labels = [c.name for c in t.corners]
    assert len(set(labels)) == 50, "duplicate corner names"
    # the section keeps the bare name, so grouping by section still works
    assert [c.section for c in t.corners if c.section == "Hatzenbach"] == ["Hatzenbach"] * 4


def test_the_table_is_the_driving_order_of_the_nordschleife():
    t = table()
    apexes = [c.apex_m for c in t.corners]
    assert apexes == sorted(apexes), "corners are not in lap order"
    starts = [c.start_m for c in t.corners]
    ends = [c.end_m for c in t.corners]
    assert all(a <= b for a, b in zip(starts, ends)), "a corner has start > end"
    for previous_end, next_start in zip(ends, starts[1:]):
        assert next_start >= previous_end, "corner intervals overlap"


def test_every_corner_is_inside_the_measured_nordschleife_window():
    t = table()
    lo, hi = t.window
    assert 0.0 < lo < hi < t.lap_length_m
    for c in t.corners:
        assert lo <= c.start_m <= c.end_m <= hi, c.name
    # the two regions the table cannot name are stated, not silently dropped
    covered = [(round(r.start_m, 1), round(r.end_m, 1)) for r in t.unnamed_regions]
    assert any(abs(a) < 0.01 and abs(b - lo) < 0.01 for a, b in covered)
    assert any(abs(a - hi) < 0.01 for a, b in covered)


def test_the_anchor_is_shipped_with_its_residual():
    t = table()
    anchor = t.anchor
    assert 1.0 < anchor["scale"] < 1.01, "the game's lap distance is 3-D, the OSM ring is 2-D"
    assert anchor["residual_m"]["median"] < 5.0
    assert anchor["residual_m"]["p95"] < 10.0
    # a track anchor, not a lap fit: the other readable laps of the same drive agree
    agreeing = [v for v in anchor["other_laps"].values() if v.get("median_m") is not None]
    assert len(agreeing) >= 2
    assert all(v["median_m"] < 5.0 and v["frac_in_ns_within_10m"] > 0.99 for v in agreeing)


def test_the_lookup_names_the_apex_and_nothing_else():
    t = table()
    for c in t.corners:
        assert t.at(c.apex_m) is c
        assert t.name_at(c.apex_m) == c.name
        assert t.at(c.start_m) is c and t.at(c.end_m) is c
    # Döttinger Höhe is a straight with no stored corner: `at` finds none, and the name comes from
    # the section, not from a neighbouring corner 900 m away
    assert t.at(22500.0) is None
    assert t.name_at(22500.0) == "Döttinger Höhe"
    assert t.name_source_at(22500.0) == "section"


def test_a_corner_that_straddles_the_line_is_found_from_both_sides():
    """The shipped table has no corner across the origin; the logic must still be right."""
    module = names()
    straddler = module.NamedCorner(name="Startkurve", section="Startkurve", direction="left",
                                   start_m=20700.0, apex_m=20750.0, end_m=100.0)
    synthetic = module.CornerNames(game="X", track="Y", layout="Z", lap_length_m=21000.0,
                                   ring_length_m=21000.0, shift_m=0.0, scale_m=1.0,
                                   window=(0.0, 21000.0), corners=[straddler])
    assert synthetic.at(20750.0) is straddler
    assert synthetic.at(50.0) is straddler
    assert synthetic.at(150.0) is None
    assert synthetic.at(21000.0 + 50.0) is straddler       # a lap distance past the length wraps


def test_an_unknown_layout_degrades_to_t_numbers_and_says_why():
    module = names()
    unknown = module.load(game="AMS2", track="Spa", layout="something_else")
    assert not unknown.available
    assert unknown.reason and "Spa" in unknown.reason
    assert unknown.name_at(10000.0) is None

    class Stub:
        number = 7
        apex_m = 16370.0
        name = None
        section = None

    corner = Stub()
    audit = module.Namer(unknown).apply([corner])
    assert corner.name is None and corner.section is None
    assert audit["named"] == 0 and audit["unnamed"] == 1
    assert module.label(corner) == "T7"


def test_a_lap_length_that_contradicts_the_table_disables_it():
    module = names()
    # the Nordschleife-only layout is 20.8 km: its corners are 4.6 km away from these
    short = module.load(length_hint_m=20832.0, **KEY)
    assert not short.available
    assert "does not match" in (short.reason or "")
    assert short.name_at(16370.0) is None
    same = module.load(length_hint_m=LAP_LENGTH, **KEY)
    assert same.available


def test_the_module_is_stdlib_only():
    """`analysis/corners.py` broke on a numpy version; a name table must not be able to."""
    code = (
        "import sys; sys.modules['numpy'] = None; sys.modules['pandas'] = None\n"
        "import importlib.util\n"
        f"spec = importlib.util.spec_from_file_location('nm', {str(HERE / 'analysis/names.py')!r})\n"
        "m = importlib.util.module_from_spec(spec); sys.modules['nm'] = m; spec.loader.exec_module(m)\n"
        "t = m.load(game='AMS2', track='Nurburgring_2020', layout='Nordschleife_2025_24hr')\n"
        "print(t.available, len(t.corners))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         encoding="utf-8")
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "True 50"


def test_the_shipped_table_came_from_the_shipped_source_table():
    source = json.loads((REPO / "docs/reference/nordschleife-corner-table.json")
                        .read_text(encoding="utf-8-sig"))
    ours = table()
    assert len(source["corners"]) == len(ours.corners)
    source_sections = [c["section"] for c in source["corners"]]
    assert sorted(source_sections) == sorted(c.section for c in ours.corners)
    # one source corner -> one named corner, in order
    assert [c["num"] for c in source["corners"]] == [c.source_num for c in
                                                     sorted(ours.corners, key=lambda c: c.source_num)]


def test_the_junction_corner_is_flagged_as_the_least_certain():
    doc = json.loads(TABLE_JSON.read_text(encoding="utf-8-sig"))
    junction = doc["junction"]
    assert abs(junction["entry_d_m"] - table().window[0]) < 0.1
    assert abs(junction["exit_d_m"] - table().window[1]) < 0.1
    flagged = [c["name"] for c in doc["corners"] if c.get("at_junction")]
    assert flagged
    assert set(flagged) <= {"Nordschleife-Start (T13)", "Hohenrain 1", "Hohenrain 2"}, flagged


# --------------------------------------------------------------------------------------
# The real recording
# --------------------------------------------------------------------------------------

def test_a_fast_section_with_no_stored_corner_still_gets_its_name():
    """The source table's 150 m radius threshold drops Schwedenkreuz, Fuchsröhre and friends."""
    t = table()
    without = {s.name for s in t.sections if not s.names_a_corner}
    for name in ("Schwedenkreuz", "Fuchsröhre", "Kesselchen", "Klostertal",
                 "Quiddelbacher Höhe", "Döttinger Höhe"):
        assert name in without, f"{name} should be a section with no stored corner"
    schwedenkreuz = next(s for s in t.sections if s.name == "Schwedenkreuz")
    assert t.at(schwedenkreuz.start_m) is None
    assert t.name_at(schwedenkreuz.start_m) == "Schwedenkreuz"
    # a section that DOES name a corner may never be used, or the label would print twice
    hatzenbach = next(s for s in t.sections if s.name == "Hatzenbach")
    assert hatzenbach.names_a_corner
    corner = next(c for c in t.corners if c.section == "Hatzenbach")
    assert t.name_at(corner.apex_m) == corner.name
    # ... and inside that section but outside every stored corner, it still refuses to guess
    assert t.name_at(hatzenbach.start_m) is None


# --------------------------------------------------------------------------------------
# G2b(6) — a name means one place on the track, not just one word
# --------------------------------------------------------------------------------------

def test_place_answers_where_a_name_is_not_only_what_it_is_called():
    """`Namer.place` is the answer to "where is that name", beside `resolve`'s "what is it called".

    The rig compared the two numbers and found they were not the same place: the Graphs waterfall
    printed `Kallenhard 1 at 10204 m`, while the names table and the crash sentence put Kallenhard
    1's apex at 10,501.9 m. 10,204 m is where the *detector's window* opens on that lap; the name
    is the table's, so the distance beside it must be the table's too.
    """
    namer = names().Namer(table())
    # a detected apex 6 m before the stored one is the same corner (the anchor's median is 1.64 m)
    place = namer.place(10495.7)
    assert place is not None
    assert place["name"] == "Kallenhard 1" and place["section"] == "Kallenhard"
    assert place["source"] == "corner"
    assert place["apex_m"] == pytest.approx(10501.9, abs=1e-6)
    assert place["from_m"] == pytest.approx(10439.8, abs=1e-6)
    assert place["to_m"] == pytest.approx(10552.9, abs=1e-6)
    assert place["from_m"] < place["apex_m"] < place["to_m"]
    # the name and the place always come out of the same lookup
    assert namer.resolve(10495.7)[0] == place["name"]
    assert namer.place_of(type("C", (), {"apex_m": 10495.7})()) == place

    # a section that names no stored corner: the span is the table's, and the apex is NOT — a named
    # stretch of track has no apex, so the caller keeps the one it measured instead of inventing one
    schwedenkreuz = next(s for s in table().sections if s.name == "Schwedenkreuz")
    section = namer.place((schwedenkreuz.start_m + schwedenkreuz.end_m) / 2)
    assert section["source"] == "section" and section["name"] == "Schwedenkreuz"
    assert section["apex_m"] is None
    assert (section["from_m"], section["to_m"]) == (schwedenkreuz.start_m, schwedenkreuz.end_m)

    # and a distance the table cannot name stays unnamed — no borrowed name from 500 m away
    assert namer.place(2000.0) is None                     # the GP loop, outside the window


@needs_rig
def test_the_report_puts_a_name_at_one_place_on_every_lap():
    """G2b(6), end to end: every lap of the 11:34 drive names Kallenhard 1 at 10,501.9 m.

    The report row keeps both numbers, each under a name that says which it is: `entry_m`/`apex_m`
    are the measured window on this lap (`Kallenhard 1` opens around 10,204 m there, which is the
    number the waterfall printed), and `at_m`/`name_apex_m` are the place the *name* stands for. A
    page must print the second beside a name.
    """
    sys.path.insert(0, str(REPO))
    from analysis.report import build_report

    report = build_report(RIG)
    t = table()
    apex_by_name = {corner.name: corner.apex_m for corner in t.corners}
    span_by_name = {corner.name: (corner.start_m, corner.end_m) for corner in t.corners}
    rows = [corner for entry in report["per_lap"] for corner in entry.get("corners") or []
            if corner.get("name")]
    assert len(rows) >= 20, "the 11:34 drive should name most of its corners"
    places: dict[str, set[float]] = {}
    for corner in rows:
        name = corner["name"]
        if name not in apex_by_name:               # a uniquified duplicate, e.g. "Hatzenbach 1 b"
            continue
        assert corner["at_m"] == pytest.approx(apex_by_name[name], abs=0.11), name
        assert corner["name_apex_m"] == pytest.approx(apex_by_name[name], abs=0.11), name
        assert corner["name_source"] == "corner", name
        assert corner["name_from_m"] == pytest.approx(span_by_name[name][0], abs=0.11), name
        assert corner["name_to_m"] == pytest.approx(span_by_name[name][1], abs=0.11), name
        places.setdefault(name, set()).add(corner["at_m"])
    # one name, one metre — on every lap that has the corner
    assert places, "no named corner matched the table"
    assert all(len(metres) == 1 for metres in places.values()),         {name: sorted(metres) for name, metres in places.items() if len(metres) > 1}

    # the rig's own row: 10,501.9 m for Kallenhard 1, and 10,204 m is the window entry, not the name
    kallenhard = next(corner for corner in rows if corner["name"] == "Kallenhard 1")
    assert kallenhard["at_m"] == pytest.approx(10501.9, abs=0.11)
    assert abs(kallenhard["entry_m"] - 10203.7) < 4.0
    assert abs(kallenhard["entry_m"] - kallenhard["at_m"]) > 200.0

    # the reference lap's own corner list carries the same place under the same name
    from_list = next(corner for corner in report["corners"] if corner.get("name") == "Kallenhard 1")
    assert from_list["at_m"] == pytest.approx(10501.9, abs=0.11)

    # an unnamed corner keeps the driven apex as its place, and says it has no name
    unnamed = next(corner for corner in report["corners"] if not corner.get("name"))
    assert unnamed["name_source"] is None and unnamed["name_apex_m"] is None
    assert unnamed["at_m"] == pytest.approx(round(unnamed["apex_m"], 1), abs=1e-6)


@needs_rig
def test_the_names_are_the_ones_a_driver_knows():
    labels = {c.name for c in named_corners(3) if c.name}
    for expected in ["Hatzenbach 1", "Hatzenbach 4", "Flugplatz", "Aremberg", "Adenauer Forst 1",
                     "Bergwerk", "Karussell", "Hohe Acht 1", "Brünnchen 1", "Brünnchen 2",
                     "Schwalbenschwanz 1", "Mini-Karussell", "Galgenkopf 1", "Pflanzgarten 1",
                     "Wippermann 1", "Eschbach 1", "Wehrseifen 2", "Kallenhard 1", "Metzgesfeld",
                     "Breidscheid", "Exmühle", "Mutkurve", "Steilstrecke", "Hedwigshöhe",
                     "Eiskurve", "Hocheichen 1", "Spiegelkurve", "Hohenrain 1",
                     "Sabine-Schmitz-Kurve", "Hatzenbogen",
                     "Schwedenkreuz", "Fuchsröhre", "Kesselchen", "Quiddelbacher Höhe"]:
        assert expected in labels, f"{expected} was not named"


@needs_rig
def test_the_named_corners_come_in_track_order_on_every_lap():
    """A name may be missing (the detector merged a bend) but a name is never out of order."""
    t = table()
    merged = ([(c.apex_m, c.name) for c in t.corners]
              + [(s.start_m, s.name) for s in t.sections if not s.names_a_corner])
    canonical = [name for _, name in sorted(merged)]
    assert len(set(canonical)) == len(canonical), "the stored names are not unique"
    for lap in (1, 2, 3):
        got = [c.name for c in named_corners(lap) if c.name]
        stripped = [re.sub(r" [b-z]$", "", name) for name in got]
        # consecutive duplicates are one stored corner the detector split in two: one entry
        collapsed = [name for i, name in enumerate(stripped)
                     if i == 0 or stripped[i - 1] != name]
        position = 0
        for name in collapsed:                             # subsequence of the stored order
            while position < len(canonical) and canonical[position] != name:
                position += 1
            assert position < len(canonical), f"lap {lap}: {name} is out of track order"
            position += 1
        assert len(set(stripped)) >= 45, f"lap {lap} only named {len(set(stripped))} corners"


@needs_rig
def test_the_karussell_is_the_tightest_named_left_hander():
    from analysis.corners import curvature_from_position, lap_grid

    t = table()
    karussell = t.at(16370.0)
    assert karussell is not None and karussell.name == "Karussell"
    assert karussell.direction == "left"
    assert karussell.radius_min_m <= 40.0
    assert abs(karussell.apex_m - 16370.0) < 30.0

    grid = lap_grid(list(lap_rows(3)), number=3, length_m=LAP_LENGTH)
    kappa = curvature_from_position(grid.channel("x_m"), grid.channel("z_m"), window_m=31.0)
    i = int(round(karussell.apex_m))
    assert kappa[i] > 0, "the Karussell must be a left-hander from the recorded line"
    radius = 1.0 / kappa[i]
    assert 20.0 < radius < 40.0
    # ... and it is the tightest corner of the *named* part of the lap
    named = [(c, abs(1.0 / kappa[int(round(c.apex_m))])) for c in t.corners]
    tightest = min(named, key=lambda item: item[1])
    assert tightest[0].name == "Karussell", f"tightest was {tightest[0].name} ({tightest[1]:.1f} m)"


@needs_rig
def test_no_two_rows_of_the_page_can_show_the_same_name():
    corners = named_corners(3)
    labels = [names().label(c) for c in corners]
    assert len(labels) == len(set(labels)), "two corners print the same label"
    named = [lab for lab in labels if not lab.startswith("T")]
    assert len(named) >= 45
    assert "Karussell" in named and "Brünnchen 2" in named
    # the GP loop is not in the table, so those corners must stay T<n> and say so
    for corner in corners:
        if corner.apex_m < table().window[0] or corner.apex_m > table().window[1]:
            assert corner.name is None, f"GP-loop corner {corner.number} was given '{corner.name}'"
            assert names().label(corner).startswith("T")


@needs_rig
def test_the_detector_numbering_cannot_renumber_the_track():
    corners = named_corners(3)
    before = [(c.apex_m, c.name) for c in corners]
    for corner in corners:                                 # pretend the detector numbered them oddly
        corner.number += 100
    assert [(c.apex_m, c.name) for c in corners] == before
    assert all(c.name is None or names().label(c) == c.name for c in corners)


@needs_rig
@needs_osm
def test_the_anchor_is_reproduced_from_the_source_geometry():
    """Re-measure the anchor here: curvature of the recorded line vs curvature of the OSM ring.

    This is the claim the whole module rests on, so it is tested against the two originals (the OSM
    relation and the lap CSV) and not against the numbers the data file happens to contain.
    """
    sys.path.insert(0, str(REPO))
    from analysis.corners import curvature_from_position, lap_grid

    rel = json.loads(OSM_REL.read_text(encoding="utf-8"))
    nodes = {e["id"]: (e["lat"], e["lon"]) for e in rel["elements"] if e["type"] == "node"}
    ways = {e["id"]: list(e["nodes"]) for e in rel["elements"] if e["type"] == "way"}
    rel_members = [e for e in rel["elements"] if e["type"] == "relation"][0]["members"]
    remaining = [m["ref"] for m in rel_members if m["type"] == "way"]
    chain = list(ways[remaining.pop(0)])
    while remaining:
        tail = chain[-1]
        for wid in remaining:
            w = ways[wid]
            if w[0] == tail:
                chain.extend(w[1:])
                remaining.remove(wid)
                break
            if w[-1] == tail:
                chain.extend(w[::-1][1:])
                remaining.remove(wid)
                break
        else:                                              # pragma: no cover - the dump is closed
            raise AssertionError("the OSM relation does not chain into one ring")

    lat0 = sum(nodes[n][0] for n in chain) / len(chain)
    lon0 = sum(nodes[n][1] for n in chain) / len(chain)
    radius = 6378137.0
    e = np.array([math.radians(nodes[n][1] - lon0) * radius * math.cos(math.radians(lat0))
                  for n in chain])
    n_ = np.array([math.radians(nodes[n][0] - lat0) * radius for n in chain])
    ring_s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(np.append(e, e[0])),
                                                       np.diff(np.append(n_, n_[0]))))])
    ring_u = np.arange(0.0, ring_s[-1], 1.0)
    ring_e = np.interp(ring_u, ring_s, np.append(e, e[0]))
    ring_n = np.interp(ring_u, ring_s, np.append(n_, n_[0]))
    kappa_ring = curvature_from_position(ring_e, ring_n, window_m=31.0)

    grid = lap_grid(list(lap_rows(3)), number=3, length_m=LAP_LENGTH)
    kappa_lap = curvature_from_position(grid.channel("x_m"), grid.channel("z_m"), window_m=31.0)

    def correlation(shift: float) -> float:
        idx = (shift + table().scale_m * ring_u).astype(int)
        inside = (idx >= 0) & (idx < kappa_lap.size)
        idx_clip = np.clip(idx, 0, kappa_lap.size - 1)
        good = inside & np.isfinite(kappa_ring) & np.isfinite(kappa_lap[idx_clip])
        return float(np.corrcoef(kappa_ring[good], kappa_lap[idx_clip][good])[0, 1])

    at_anchor = correlation(table().shift_m)
    assert at_anchor > 0.80, f"correlation at the shipped anchor is only {at_anchor:.3f}"
    for wrong in (table().shift_m + 100.0, table().shift_m - 100.0, 0.0):
        assert correlation(wrong) < 0.2, f"a wrong anchor ({wrong:.0f} m) also correlates"
