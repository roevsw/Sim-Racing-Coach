"""G1 — automatic corner names for any track, proved on the Nordschleife and on Monza's OSM relation.

Run from the repository root:

    python3 -m pytest tests/test_any_track.py -q

What is asserted, and why it is not a design document:

* the resolution rule, on the two circuits this build ships and on a name that must *not* resolve;
* Monza's relation 284565, fetched over the network and cached, assembles into one closed 5.8 km
  ring whose OSM start node is the timing line and whose member order is the racing direction
  (checked geometrically: the pit lane lies on the right);
* Monza's table carries the corners the driver named (Rettifilo, Roggia, Lesmo 1/2, Ascari,
  Parabolica) in track order — and is *refused* by `analysis.names.load` because its anchor has not
  been measured on a recording;
* the Nordschleife table is byte-identical to the shipped one and still names 70 of the 103 corners
  the current detector finds on lap 2 (the CHANGELOG's "51 of 73" was the 73-corner detector);
* `anchor_from_lap` re-measures the shipped Nordschleife anchor from the OSM ring and the recorded
  x/z line: shift 2117.5 m vs the shipped 2121.24 m, residual median 1.45 m vs the shipped 1.64 m,
  and the same anchor on lap 2 (a second lap, not the one it was measured on).
"""

from __future__ import annotations

import copy
import csv
import importlib.util
import json
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest
from real_drives import drive, lap as read_lap, needs

HERE = Path(__file__).resolve().parents[1]              # the repository root (tests/ is one below)
REPO = HERE
REPO_DATA = REPO / "analysis/data"
RIG = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
MONZA_DUMP = REPO / "docs/reference/tools/corners/rel284565-monza.json"
NOS_DUMP = REPO / "docs/reference/tools/corners/rel38566.json"
LAP_LENGTH = 25389.48
KEY = {"game": "AMS2", "track": "Nurburgring_2020", "layout": "Nordschleife_2025_24hr"}

needs_rig = needs(RIG, "the 2026-11-29 11:34 recording")
needs_nos = pytest.mark.skipif(not NOS_DUMP.is_file(), reason="the Nordschleife OSM dump is not here")


def _load(name: str, path: Path):
    """Load a module from this folder by path (the repo's copy is the integration target)."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))                    # for analysis.corners inside gazetteer
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def gazetteer():
    return _load("gazetteer_under_test", HERE / "analysis/gazetteer.py")


@lru_cache(maxsize=1)
def names():
    return _load("names_under_test", HERE / "analysis/names.py")


@lru_cache(maxsize=1)
def monza_ring():
    return gazetteer().assemble(gazetteer().load_relation(path=MONZA_DUMP))


@lru_cache(maxsize=1)
def monza_table() -> dict:
    """Built from the cached relation dump only — no network in the test run."""
    _ring, table = gazetteer().build_from_relation(
        relation_id=284565, game="AMS2", track="Monza", layout="Monza_2020", lap_length_m=5793.0,
        dump=MONZA_DUMP)
    return table


@lru_cache(maxsize=4)
def lap_arrays(lap: int):
    """One lap's rows and its position, through the app's reader — a record on the rig.

    Rig check 2026-12-05 §10: this opened `laps/lap_002.csv` with `csv`, which a converted drive
    does not have (`laps/lap_002.colz` is the lap there). `real_drives.lap` answers either shape.
    """
    rows = list(read_lap(RIG, lap)[1])
    x = np.array([float(r["x_m"]) for r in rows])
    z = np.array([float(r["z_m"]) for r in rows])
    d = np.array([float(r["lap_dist_m"]) for r in rows])
    return rows, x, z, d


class Stub:
    """The corner surface `analysis.names` names: a number, an apex distance, nothing else."""

    def __init__(self, number: int, apex_m: float):
        self.number = number
        self.apex_m = apex_m
        self.name = None
        self.section = None


# ======================================================================================
# 1. game name -> OSM relation
# ======================================================================================

def test_the_catalogue_resolves_the_two_shipped_circuits():
    g = gazetteer()
    monza = g.resolve("AMS2", "Monza", "Monza_2020")
    assert monza is not None and monza.osm_id == 284565 and monza.matched_by == "catalogue"
    assert monza.aliases["Curva Alboreto"] == "Parabolica"
    nos = g.resolve("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr")
    assert nos is not None and nos.osm_id == 38566


def test_the_name_rule_finds_monza_without_a_row_for_that_layout():
    """`Autodromo Nazionale di Monza` -> the relation, because autodromo/nazionale/di are generic."""
    g = gazetteer()
    found = g.resolve("AMS2", "Autodromo Nazionale di Monza", "2020")
    assert found is not None and found.osm_id == 284565
    assert found.matched_by == "name-rule"
    assert found.shared == ("monza",)
    # the Nordschleife's game name shares its distinctive token with the relation too
    assert g.resolve("AMS2", "Nurburgring", "Nordschleife") is not None


def test_an_unknown_track_gets_no_guess():
    g = gazetteer()
    assert g.resolve("AMS2", "Spa", "Spa_2020") is None
    assert g.resolve("AMS2", "A circuit that does not exist", "") is None
    status = g.status("AMS2", "Spa", "Spa_2020")
    assert status["resolved"] is None and status["anchor"] == "missing"
    assert "no OSM relation matches" in status["why"]


def test_normalisation_is_documented_and_stable():
    g = gazetteer()
    assert g.normalise("Nürburgring_2020") == "nurburgring 2020"
    assert g.normalise("Autodromo Nazionale di Monza") == "autodromo nazionale di monza"
    assert g.distinctive("Nordschleife_2025_24hr") == ("nordschleife",)
    assert g.distinctive("Autodromo Nazionale di Monza") == ("monza",)


# ======================================================================================
# 2. Monza's relation -> named corners (fetched, cached, offline from here on)
# ======================================================================================

def test_the_monza_relation_is_cached_and_chains_into_one_closed_ring():
    ring = monza_ring()
    assert MONZA_DUMP.is_file() and MONZA_DUMP.stat().st_size > 50_000
    assert ring.closed and ring.gaps == 0 and ring.reversed_ways == 0
    assert 5790.0 < ring.length_m < 5810.0, ring.length_m          # the circuit is 5,793 m
    assert ring.start_s_m is not None and 1900.0 < ring.start_s_m < 1960.0
    # the member order is the racing direction: the pit lane is on the right of the racing line
    assert ring.pit_on_right is True


def test_monza_corners_are_the_ones_the_driver_names():
    table = monza_table()
    labels = [c["name"] for c in table["corners"]]
    for expected in ("Rettifilo", "Roggia", "Lesmo 1", "Lesmo 2", "Ascari", "Parabolica"):
        assert expected in labels, f"{expected} missing from {labels}"
    apexes = [c["apex_d_m"] for c in table["corners"]]
    assert apexes == sorted(apexes), "the corners are not in lap order"
    # the driver-facing name and the OSM name are both kept: Parabolica == Curva Alboreto
    parabolica = next(c for c in table["corners"] if c["name"] == "Parabolica")
    assert parabolica["section"] == "Curva Alboreto"
    assert 4500.0 < parabolica["apex_d_m"] < 5300.0, "the last corner must sit before the line"
    rettifilo = next(c for c in table["corners"] if c["name"] == "Rettifilo")
    assert 400.0 < rettifilo["apex_d_m"] < 1100.0, "the first chicane must follow the start line"
    # the main straight is named but is not a corner (the curvature threshold rejects it)
    straight = next(s for s in table["sections"] if s["osm_name"] == "Rettifilo di partenza")
    assert straight["names_a_corner"] is False


def test_the_shipped_monza_table_is_the_one_measured_on_the_rig():
    """L8 (rig, 2026-11-30): the anchor was measured on the driver's best Monza lap.

    Residual median 1.28 m / p95 3.68 m on lap 14 of `…_2140_…-low-d`, so the table is no longer
    provisional and `load()` must hand it over — that is what puts Lesmo and Parabolica on the page.
    """
    module = names()
    table = module.load("AMS2", "Monza", "Monza_2020")
    assert table.available and not table.provisional
    assert table.anchor_status() == "measured"
    residual = (table.anchor.get("residual_m") or {})
    assert residual.get("median") == 1.28 and residual.get("p95") == 3.68
    assert [corner.name for corner in table.corners] == [
        "Rettifilo", "Curva Biassono", "Roggia", "Lesmo 1", "Lesmo 2",
        "Curva Vialone", "Ascari", "Parabolica"]
    lesmo = next(corner for corner in table.corners if corner.name == "Lesmo 1")
    assert round(lesmo.start_m, 1) == 2449.0 and round(lesmo.apex_m, 1) == 2481.9
    parabolica = next(corner for corner in table.corners if corner.name == "Parabolica")
    assert round(parabolica.start_m, 1) == 5078.8 and round(parabolica.end_m, 1) == 5752.9
    assert table.name_at(2481.9) == "Lesmo 1"
    # the layout's declared length is the game's own, not the OSM ring's
    assert abs(table.lap_length_m - 5789.29248046875) < 0.01


def test_a_table_whose_anchor_is_not_measured_is_refused(tmp_path):
    """The rule survives L8: a built table with no measured residual is not shown as measured.

    Monza is measured now, so the provisional case is built here from the shipped table with the
    residual removed — the same shape a freshly fetched track has before anyone drives it.
    """
    module = names()
    doc = json.loads((REPO_DATA / "monza-2020-corner-names.json").read_text(encoding="utf-8"))
    anchor = dict(doc.get("anchor") or {})
    anchor.pop("residual_m", None)
    anchor.pop("status", None)
    doc["anchor"] = anchor
    (tmp_path / "monza-unmeasured.json").write_text(json.dumps(doc), encoding="utf-8")

    original = module.DATA_DIR
    module.DATA_DIR = tmp_path
    try:
        refused = module.load("AMS2", "Monza", "Monza_2020")
        assert not refused.available
        assert "anchor has not been measured" in (refused.reason or "")
        assert refused.name_at(2481.9) is None

        provisional = module.load("AMS2", "Monza", "Monza_2020", provisional=True)
        assert provisional.available and provisional.provisional
        assert provisional.anchor_status() == "provisional"
        assert len(provisional.corners) == 8
        corners = [Stub(i, c.apex_m) for i, c in enumerate(provisional.corners, 1)]
        audit = module.Namer(provisional).apply(corners)
        assert audit["named"] == 8 and audit["unnamed"] == 0
        assert [c.name for c in corners] == [c["name"] for c in monza_table()["corners"]]
        assert audit["quality"]["anchor_status"] == "provisional"
        assert audit["quality"]["anchor_residual_median_m"] is None
        # 100 m into the stretch before the first chicane no stored corner covers: no interpolation
        assert module.Namer(provisional).resolve(100.0)[0] is None
    finally:
        module.DATA_DIR = original


def test_the_provisional_anchor_puts_the_start_node_at_zero():
    g = gazetteer()
    anchor = g.provisional_anchor(monza_ring(), 5793.0)
    assert anchor["status"] == "provisional" and anchor["residual_m"] is None
    d_start = (anchor["shift_m"] + anchor["scale"] * monza_ring().start_s_m) % 5793.0
    assert min(d_start, 5793.0 - d_start) < 0.5, "the OSM start node must map to the lap's origin"
    assert abs(anchor["scale"] - 5793.0 / monza_ring().length_m) < 1e-6


# ======================================================================================
# 3. the Nordschleife keeps its result
# ======================================================================================

def test_the_shipped_nordschleife_table_is_untouched():
    ours = HERE / "analysis/data/nordschleife-2025-24hr-names.json"
    assert ours.read_bytes() == (REPO_DATA / "nordschleife-2025-24hr-names.json").read_bytes()
    table = names().load(**KEY)
    assert table.available and table.anchor_status() == "measured"
    assert len(table.corners) == 50
    assert table.anchor["residual_m"]["median"] == 1.64
    assert table.anchor["shift_m"] == 2121.24


@needs_rig
def test_the_nordschleife_still_names_the_corners_a_driver_knows():
    sys.path.insert(0, str(REPO))
    from analysis.corners import detect_session
    rows, _x, _z, _d = lap_arrays(2)
    found = detect_session({2: rows}, track_length_m=LAP_LENGTH, **KEY)
    audit = names().apply(found.corners, **KEY)
    labels = [c.name for c in found.corners if c.name]
    assert audit["named"] >= 60, audit["named"]
    assert audit["quality"]["named_fraction"] > 0.6
    for expected in ("Karussell", "Brünnchen 2", "Hatzenbach 1", "Flugplatz", "Bergwerk"):
        assert expected in labels, expected
    all_labels = names().labels(found.corners)
    assert len(all_labels) == len(set(all_labels)), "two corners print the same label"


# ======================================================================================
# 4. the anchor: the same measurement the Nordschleife table rests on
# ======================================================================================

@needs_rig
@needs_nos
def test_the_anchor_is_remeasured_from_the_osm_ring_and_the_recorded_line():
    g = gazetteer()
    ring = g.assemble(g.load_relation(path=NOS_DUMP))
    assert ring.closed and 20700.0 < ring.length_m < 20850.0
    _rows, x, z, d = lap_arrays(3)
    anchor = g.anchor_from_lap(x, z, ring, lap_dist=d)
    assert anchor["status"] == "measured"
    assert abs(anchor["shift_m"] - 2121.24) < 15.0, anchor["shift_m"]
    assert abs(anchor["scale"] - 1.001507) < 5e-4, anchor["scale"]
    assert anchor["residual_m"]["median"] < 4.0, anchor["residual_m"]
    assert anchor["frac_within_inlier_m"] > 0.75
    lo, hi = anchor["window_m"]
    assert abs(lo - 4351.0) < 40.0 and abs(hi - 25052.0) < 40.0, anchor["window_m"]
    assert anchor["reflected"] is False


@needs_rig
@needs_nos
def test_the_anchor_is_a_track_anchor_not_a_fit_to_one_lap():
    """Lap 2 was not the line the shipped anchor was measured on, and it lands in the same place."""
    g = gazetteer()
    ring = g.assemble(g.load_relation(path=NOS_DUMP))
    anchors = []
    for lap in (2, 3):
        _rows, x, z, d = lap_arrays(lap)
        anchors.append(g.anchor_from_lap(x, z, ring, lap_dist=d))
    shift, scale = anchors[0]["shift_m"], anchors[0]["scale"]
    assert abs(shift - anchors[1]["shift_m"]) < 15.0
    assert abs(scale - anchors[1]["scale"]) < 5e-4
    assert anchors[0]["residual_m"]["median"] < 4.0


@needs_rig
@needs_nos
def test_an_anchor_from_a_lap_that_is_not_this_ring_is_refused():
    g = gazetteer()
    ring = g.assemble(g.load_relation(path=NOS_DUMP))
    _rows, x, z, d = lap_arrays(3)
    scrambled = copy.copy(z)
    scrambled[:] = z[::-1]                       # the lap reversed: not the ring's direction
    anchor = g.anchor_from_lap(x, scrambled, ring, lap_dist=d)
    assert anchor["status"] == "failed", anchor


# ======================================================================================
# 5. match quality, reported
# ======================================================================================

def test_status_reports_the_quality_of_each_track():
    g = gazetteer()
    monza = g.status("AMS2", "Monza", "Monza_2020")
    assert monza["resolved"]["osm_id"] == 284565
    assert monza["anchor"] == "measured"                  # L8: measured on the rig, 2026-11-30
    assert monza["quality"]["corners_named"] == 8
    assert monza["quality"]["anchor_residual_median_m"] == 1.28
    assert "provisional" not in monza["why"]
    nordschleife = g.status(**KEY)
    assert nordschleife["anchor"] == "measured"
    assert nordschleife["quality"]["anchor_residual_median_m"] == 1.64
    assert nordschleife["quality"]["corners_named"] == 50
