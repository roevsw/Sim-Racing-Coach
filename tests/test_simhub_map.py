"""The track map: SimHub's own outline, the box it is fitted into, and the two dots on it.

These tests pin the things a map element cannot get wrong:

* **the file is read as it is**, with the sample that is wrong named in words when it is wrong — a map
  that cannot be drawn says why instead of drawing an empty box;
* **the fit keeps the track's shape**: one scale for both axes, `+z` down the screen, the outline
  inside the padded box, and the same pixel for the same fraction of the lap every time;
* **the element is what it claims**: static dots with no formula for the outline, and exactly two dots
  that move, placed by four numbers Sim Coach publishes and hidden when it has none;
* **one dashboard per track**: the generator writes a file for every map file it is given, named after
  the layout, with a name-derived `Id` and the same two moving dots in every one of them — the two dots
  are projected with whatever map answers the *current* track's length, so a shape from another track's
  file would put them over the wrong outline, which is what v0.4.1 shipped;
* **the whole lap for the run page**: `map_view.outline_for` thins the same file to the page's own
  pixels, keeps its corners, and is the outline the page draws from the first metre of the first drive.

The real file from the rig is used when the machine has it (`SIMCOACH_SIMHUB_MAPS`, the evidence
folder, or SimHub's own folder) — the repository has exactly one AMS2 `.shtl`, the rig's — and the three
tests that need it skip and say where they looked when it is not there.
"""

from __future__ import annotations

import gzip
import json
import math
import os
import re
from pathlib import Path

import pytest

from core import map_view
from tools.overlay import led

REPO = Path(__file__).resolve().parent.parent

#: The rig's own map file for the layout it drove, as the repository keeps it.
EVIDENCE = REPO / ".scratch" / "simhub-evidence"
REAL_NAME = "Nurburgring_2020-Nordschleife_2025_24hr-25389.482421875.shtl"
REAL_LENGTH_M = 25389.482421875


def _write_shtl(path: Path, samples, *, gzipped: bool = True, **extra) -> Path:
    """One map file with the samples given as `(p, x, z)`."""
    document = {
        "CarCoordinates": [{"Key": "00:00:00", "Value": [x, 0.0, z], "CurrentSector": 1, "p": p}
                           for p, x, z in samples],
        "Version": 6,
        "SourceRecordsUsedCount": 3,
        "HasRelativeCarCoordinates": False,
    }
    document.update(extra)
    data = json.dumps(document).encode("utf-8")
    path.write_bytes(gzip.compress(data) if gzipped else data)
    return path


#: A square track, a kilometre by half a kilometre, walked clockwise from its corner.
SQUARE = ((0.0, 0.0, 0.0), (0.25, 1000.0, 0.0), (0.5, 1000.0, 500.0), (0.75, 0.0, 500.0),
          (1.0, 0.0, 0.0))


@pytest.fixture()
def square(tmp_path: Path) -> map_view.Track:
    return map_view.read_shtl(_write_shtl(tmp_path / "square-3000.shtl", SQUARE))


@pytest.fixture(autouse=True)
def fresh_map_cache():
    """Start every test with no remembered map file.

    `map_view` remembers which file answered a track length, and a test that points
    `SIMCOACH_SIMHUB_MAPS` at its own folder must not inherit the file another test pointed it at.
    """
    map_view._PROJECTIONS.clear()
    map_view._RESOLVED.clear()
    map_view._OUTLINES.clear()
    map_view.LAST_ERROR = ""
    yield
    map_view._PROJECTIONS.clear()
    map_view._RESOLVED.clear()
    map_view._OUTLINES.clear()
    map_view.LAST_ERROR = ""


# ---------------------------------------------------------------------------------------- the reader
def test_the_reader_takes_the_samples_and_the_fraction_of_the_lap(square):
    assert len(square) == 5
    assert square.bounds == (0.0, 1000.0, 0.0, 500.0)
    assert square.planar_length_m() == pytest.approx(3000.0)
    # a corner is where the file says it is, to the millimetre
    assert square.at(0.25) == pytest.approx((1000.0, 0.0))
    assert square.at(0.5) == pytest.approx((1000.0, 500.0))
    # between two samples the car is on the segment between them
    assert square.at(0.125) == pytest.approx((500.0, 0.0))
    assert square.at(0.375) == pytest.approx((1000.0, 250.0))
    # past either end the answer is the end, because a fraction of a lap cannot be outside the lap
    assert square.at(-0.5) == pytest.approx((0.0, 0.0))
    assert square.at(1.5) == pytest.approx((0.0, 0.0))


def test_a_plain_json_file_is_read_too(tmp_path: Path):
    """SimHub writes a gzip today; an uncompressed copy must not be called a broken file."""
    track = map_view.read_shtl(_write_shtl(tmp_path / "plain-3000.shtl", SQUARE, gzipped=False))
    assert len(track) == 5


@pytest.mark.parametrize("samples, expected", [
    (((0.0, 0.0, 0.0),), "at least two"),
    (((0.0, 0.0, 0.0), (0.5, 1.0, 1.0)), "covers only"),
    (((0.2, 0.0, 0.0), (1.0, 1.0, 1.0)), "covers only"),
    (((0.0, 0.0, 0.0), (0.7, 1.0, 1.0), (0.4, 2.0, 2.0), (1.0, 0.0, 0.0)), "back up the lap"),
])
def test_a_file_that_is_not_a_whole_outline_says_so(tmp_path: Path, samples, expected):
    path = _write_shtl(tmp_path / "broken-3000.shtl", samples)
    with pytest.raises(map_view.MapFileError) as raised:
        map_view.read_shtl(path)
    assert expected in str(raised.value)
    assert "broken-3000.shtl" in str(raised.value)


@pytest.mark.parametrize("content, expected", [
    (b"not a json document", "not JSON"),
    (b"[]", "not a JSON object"),
    (b'{"Samples": []}', "no CarCoordinates list"),
])
def test_a_file_that_is_not_a_map_says_what_it_is(tmp_path: Path, content, expected):
    path = tmp_path / "junk-3000.shtl"
    path.write_bytes(content)
    with pytest.raises(map_view.MapFileError) as raised:
        map_view.read_shtl(path)
    assert expected in str(raised.value)


def test_a_sample_without_a_position_is_named(tmp_path: Path):
    path = tmp_path / "bad-sample-3000.shtl"
    document = {"CarCoordinates": [{"Value": [0.0, 0.0, 0.0], "p": 0.0},
                                   {"Value": [1.0, 0.0], "p": 1.0}]}
    path.write_bytes(gzip.compress(json.dumps(document).encode("utf-8")))
    with pytest.raises(map_view.MapFileError) as raised:
        map_view.read_shtl(path)
    assert "sample 1" in str(raised.value)


def test_a_map_file_that_is_not_there_names_itself(tmp_path: Path):
    with pytest.raises(map_view.MapFileError) as raised:
        map_view.read_shtl(tmp_path / "absent-3000.shtl")
    assert "absent-3000.shtl" in str(raised.value)


# ------------------------------------------------------------------------------------- the fitting
def test_the_fit_keeps_the_shape_and_puts_the_track_in_the_padded_box(square):
    projection = map_view.project(square, map_view.Box(0.0, 0.0, 188.0, 188.0), pad_px=6.0)
    # one scale for both axes: the room is 176 px, the track 1000 m by 500 m, so the width decides
    assert projection.scale == pytest.approx(176.0 / 1000.0)
    # 1000 m wide fills the room; 500 m deep is half of it, so it is centred: 44 px above and below
    assert projection.pixel(0.0, 0.0) == pytest.approx((6.0, 50.0))
    assert projection.pixel(1000.0, 500.0) == pytest.approx((182.0, 138.0))
    xs = [point[0] for point in projection.polyline()]
    ys = [point[1] for point in projection.polyline()]
    assert 6.0 - 1e-9 <= min(xs) and max(xs) <= 188.0 - 6.0 + 1e-9
    assert 6.0 - 1e-9 <= min(ys) and max(ys) <= 188.0 - 6.0 + 1e-9


def test_z_runs_down_the_screen_and_x_runs_right(square):
    """The way round the outline is drawn: a taller z is lower on the screen, a larger x further right."""
    projection = map_view.project(square, map_view.Box(0.0, 0.0, 188.0, 188.0), pad_px=6.0)
    low, high = projection.pixel(0.0, 0.0), projection.pixel(0.0, 500.0)
    left, right = projection.pixel(0.0, 0.0), projection.pixel(1000.0, 0.0)
    assert high[1] > low[1]
    assert right[0] > left[0]
    assert projection.pixel(0.0, 0.0)[1] == pytest.approx(low[1])


def test_the_same_fraction_is_always_the_same_pixel(square):
    projection = map_view.project(square, map_view.Box(0.0, 0.0, 188.0, 188.0))
    assert projection.at(0.5) == projection.at(0.5)
    assert projection.at(0.5) == pytest.approx(projection.pixel(1000.0, 500.0))


def test_the_outline_is_dots_a_fixed_number_of_pixels_apart(square):
    projection = map_view.project(square, map_view.Box(0.0, 0.0, 188.0, 188.0), pad_px=6.0)
    dots = projection.outline_dots(spacing_px=4.0)
    points = projection.polyline()
    assert dots[0] == pytest.approx(points[0])
    length = sum(math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1])
                 for i in range(len(points) - 1))
    assert len(dots) == int(length // 4.0) + 1
    gaps = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(dots, dots[1:])]
    assert max(gaps) == pytest.approx(4.0, abs=1e-6)
    assert min(gaps) == pytest.approx(4.0, abs=1e-6)


# ---------------------------------------------------------------------------------- the files found
def test_the_length_in_the_name_is_the_number_after_the_last_dash(tmp_path: Path):
    assert map_view.name_length_m("Nurburgring_2020-Nordschleife_2025_24hr-25389.482421875.shtl") \
        == pytest.approx(REAL_LENGTH_M)
    assert map_view.name_length_m("no-length.shtl") is None
    assert map_view.name_length_m("track--0.shtl") is None


def test_the_map_is_found_by_the_track_length_and_not_by_its_name(tmp_path: Path):
    """SimHub spells this layout `Nurburgring_2020-Nordschleife_2025_24hr`; `session.json` spells it
    `nurburgring-2020` / `nordschleife`. The length is the one number both state."""
    cloud = tmp_path / "MapRecordsCloud"
    cloud.mkdir()
    _write_shtl(cloud / "Other_Track-2024_24hr-5123.75.shtl", SQUARE)
    _write_shtl(cloud / "Nurburgring_2020-Nordschleife_2025_24hr-25389.482421875.shtl", SQUARE)
    found = map_view.find_for_length(REAL_LENGTH_M, roots=(cloud,))
    assert found is not None and found.name.startswith("Nurburgring_2020")
    # a length the folder has no file for is no file, not the nearest one
    assert map_view.find_for_length(9000.0, roots=(cloud,)) is None
    assert map_view.find_for_length(None, roots=(cloud,)) is None
    assert map_view.find_for_length(REAL_LENGTH_M, roots=(tmp_path / "absent",)) is None


def test_the_newest_of_two_files_for_one_length_wins(tmp_path: Path):
    first = _write_shtl(tmp_path / "A-3000.shtl", SQUARE)
    second = _write_shtl(tmp_path / "B-3000.shtl", SQUARE)
    os.utime(first, (1000.0, 1000.0))
    os.utime(second, (2000.0, 2000.0))
    assert map_view.find_for_length(3000.0, roots=(tmp_path,)).name == "B-3000.shtl"
    os.utime(second, (500.0, 500.0))
    assert map_view.find_for_length(3000.0, roots=(tmp_path,)).name == "A-3000.shtl"


def test_a_projection_is_built_once_per_file_and_rebuilt_when_it_changes(tmp_path: Path, monkeypatch):
    _write_shtl(tmp_path / "square-3000.shtl", SQUARE)
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(tmp_path))
    first = map_view.projection_for(3000.0)
    assert first is not None
    assert map_view.projection_for(3000.0) is first        # the same object: nothing was re-read
    os.utime(tmp_path / "square-3000.shtl", (4000.0, 4000.0))
    again = map_view.projection_for(3000.0)
    assert again is not None and again is not first


def test_a_broken_map_file_leaves_a_sentence_and_no_projection(tmp_path: Path, monkeypatch):
    (tmp_path / "junk-3000.shtl").write_bytes(b"not a json document")
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(tmp_path))
    assert map_view.projection_for(3000.0) is None
    assert "not JSON" in map_view.LAST_ERROR
    # and a length with no file at all has nothing to say, because nothing was wrong
    assert map_view.projection_for(9999.0) is None
    assert map_view.LAST_ERROR == ""


# ------------------------------------------------------------------------------------ the element
def test_the_live_dot_is_drawn_last_so_it_is_not_under_the_ghost(square):
    projection = map_view.project(square, map_view.Box(0.0, 0.0, 188.0, 188.0), pad_px=6.0)
    names = [item["Name"] for item in led.map_items(projection)]
    assert names[-1] == "Live" and names[-2] == "Ghost"


def _real_map_or_none() -> Path | None:
    """The rig's own map file: the evidence folder, `SIMCOACH_SIMHUB_MAPS`, or SimHub's own folder."""
    candidates = [EVIDENCE / REAL_NAME]
    given = os.environ.get("SIMCOACH_SIMHUB_MAPS", "")
    for root in [part for part in given.split(os.pathsep) if part.strip()]:
        candidates.append(Path(root) / REAL_NAME)
    for root in map_view.simhub_roots():
        candidates.append(Path(root) / REAL_NAME)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _real_map() -> Path:
    found = _real_map_or_none()
    if found is None:
        pytest.skip("the rig's map file is not on this PC: set SIMCOACH_SIMHUB_MAPS to its folder")
    return found


def test_the_rigs_own_map_file_reads_and_fits_the_shipped_box():
    """The real 12 696-sample outline for the layout the rig drove, in the box the overlay ships."""
    track = map_view.read_shtl(_real_map())
    assert len(track) == 12696
    assert track.fractions[0] == 0.0 and track.fractions[-1] == 1.0
    projection = map_view.project(track, map_view.MAP_BOX)
    measured = map_view.describe(projection)
    assert measured["planar_length_m"] == pytest.approx(25100.1, abs=0.5)
    assert measured["ground_width_m"] == pytest.approx(6063.5, abs=0.5)
    assert measured["ground_depth_m"] == pytest.approx(6353.2, abs=0.5)
    assert measured["scale_px_per_m"] == pytest.approx(0.027702, abs=1e-6)
    assert measured["dots"] == 174
    # the far side of the lap is not the near side: different samples are different pixels
    assert projection.at(0.0) != pytest.approx(projection.at(0.5))
    # and both dots of a whole lap stay inside the box the overlay gives them
    for step in range(101):
        x, y = projection.at(step / 100.0)
        assert map_view.MAP_BOX.left <= x <= map_view.MAP_BOX.left + map_view.MAP_BOX.width
        assert map_view.MAP_BOX.top <= y <= map_view.MAP_BOX.top + map_view.MAP_BOX.height


# ------------------------------------------------- one dashboard per track SimHub has a map for
#: A second, different track: a triangle half a kilometre across, so its outline cannot be mistaken
#: for the square's.
TRIANGLE = ((0.0, 0.0, 0.0), (0.5, 500.0, 0.0), (1.0, 250.0, 400.0))


def _generator():
    """`tools/overlay/make_map_overlay.py`, by path, since `tools` is not a package the app imports."""
    import importlib.util

    path = REPO / "tools" / "overlay" / "make_map_overlay.py"
    spec = importlib.util.spec_from_file_location("make_map_overlay", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _dashboards(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.djson"))


def _items(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["Screens"][0]["Items"]


def _outline(path: Path) -> list[tuple[float, float]]:
    return [(item["Left"], item["Top"]) for item in _items(path) if item["Name"].startswith("Track")]


def test_a_folder_of_maps_writes_one_dashboard_for_each_track(tmp_path: Path) -> None:
    """The whole point of the per-track maps: every track SimHub has a map for gets a dashboard of its own.

    Two map files of different shapes in one folder, one run of the generator, two dashboards — and
    each one carries its own track's fit, not the first one's.
    """
    maps = tmp_path / "MapRecordsCloud"
    maps.mkdir()
    _write_shtl(maps / "Test_Ring_2024-Grand_Prix-4300.5.shtl", SQUARE)
    _write_shtl(maps / "Other_Track-2024_24hr-5123.75.shtl", TRIANGLE)
    out = tmp_path / "overlay"
    assert _generator().main(["--maps", str(maps), "--out", str(out)]) == 0
    assert [path.name for path in _dashboards(out)] == [
        "Sim Coach map - Other_Track-2024_24hr.djson",
        "Sim Coach map - Test_Ring_2024-Grand_Prix.djson"]
    square = out / "Sim Coach map - Test_Ring_2024-Grand_Prix.djson"
    triangle = out / "Sim Coach map - Other_Track-2024_24hr.djson"
    # each outline is its own track's fit in the shipped box, made by the one fitting code
    for path, samples in ((square, SQUARE), (triangle, TRIANGLE)):
        track = map_view.read_shtl(_write_shtl(tmp_path / "again.shtl", samples))
        assert sorted(_outline(path)) == sorted(
            [(item["Left"], item["Top"]) for item in
             led.map_items(map_view.project(track, map_view.MAP_BOX))
             if item["Name"].startswith("Track")])
    assert _outline(square) != _outline(triangle)


def test_two_tracks_are_two_dashboards_with_the_same_two_moving_dots(tmp_path: Path) -> None:
    """Which dashboard is open decides the *shape*, and nothing else: the two moving dots are one
    pair of expressions, spelled once, so a feed's pixels cannot be right in one file and wrong in
    the next."""
    maps = tmp_path / "maps"
    maps.mkdir()
    _write_shtl(maps / "Test_Ring_2024-Grand_Prix-4300.5.shtl", SQUARE)
    _write_shtl(maps / "Other_Track-2024_24hr-5123.75.shtl", TRIANGLE)
    out = tmp_path / "overlay"
    assert _generator().main(["--maps", str(maps), "--out", str(out)]) == 0
    first, second = [json.loads(path.read_text(encoding="utf-8")) for path in _dashboards(out)]
    # SimHub keys a dashboard by its Id: two files that shared one would be one dashboard to it
    assert first["Id"] != second["Id"]
    assert first["Screens"][0]["ScreenId"] != second["Screens"][0]["ScreenId"]
    #: every item that carries a formula: the 174 LED bodies (their colour), the 174 shift LEDs (when
    #: to show) and the two markers (where). All of them are the same in both files — which dashboard is
    #: open decides the outline's shape and nothing else.
    #: the *expressions*, not the geometry and not the dot count: an outline dot's `Left`/`Top` are
    #: where that track's line is, and a square is thinned to a different number of dots than a
    #: triangle — the one thing that must differ. Every formula a dot carries is the same in both.
    def formulas(document):
        items = document["Screens"][0]["Items"]
        markers = [(item["Name"], {name: binding["Formula"]["Expression"]
                                  for name, binding in item["Bindings"].items()})
                   for item in items if item["Name"] in ("Ghost", "Live")]
        bodies = {item["Bindings"]["FillColor"]["Formula"]["Expression"]
                  for item in items if item["Name"].startswith("Track") and " " not in item["Name"]}
        shifts = {item["Bindings"]["Visible"]["Formula"]["Expression"]
                  for item in items if item["Name"].endswith(" shift")}
        assert len(bodies) == 1 and len(shifts) == 1, (len(bodies), len(shifts))
        return markers, bodies, shifts

    assert formulas(first) == formulas(second)
    assert [name for name, _ in formulas(first)[0]] == ["Ghost", "Live"]


@pytest.mark.parametrize("given, expected", [
    ("Nurburgring_2020-Nordschleife_2025_24hr-25389.482421875.shtl",
     "Nurburgring_2020-Nordschleife_2025_24hr"),
    ("Test_Ring_2024-Grand_Prix-4300.5.shtl", "Test_Ring_2024-Grand_Prix"),
    ("a<b>c|d?-1000.shtl", "a-b-c-d"),
    ("spaces and dots. -1000.shtl", "spaces and dots"),
    ("aLonelyName.shtl", "aLonelyName"),
    (".shtl", "track"),
])
def test_a_map_files_name_becomes_a_folder_name_windows_can_hold(given: str, expected: str) -> None:
    """The dashboard's name is its folder's name in `DashTemplates`, so the layout's own name has to
    survive the trip: nothing invented, nothing Windows refuses, no trailing dot or space."""
    made = _generator()
    assert made.track_label(given) == expected
    assert made.dashboard_name(given) == f"Sim Coach map - {expected}"
    for character in '<>:"/\\|?*':
        assert character not in made.dashboard_name(given)
    assert made.dashboard_name(given) == made.dashboard_name(given).rstrip(" .")


def test_each_dashboards_metadata_names_its_track_and_its_length(tmp_path: Path) -> None:
    """SimHub's list shows the `.metadata` title, and the driver picks a track by it and by the
    length in the description — the one number SimHub's file name and `session.json` agree on."""
    maps = tmp_path / "maps"
    maps.mkdir()
    _write_shtl(maps / "Test_Ring_2024-Grand_Prix-4300.5.shtl", SQUARE)
    out = tmp_path / "overlay"
    assert _generator().main(["--maps", str(maps), "--out", str(out)]) == 0
    path = out / "Sim Coach map - Test_Ring_2024-Grand_Prix.djson"
    beside = json.loads(Path(str(path) + ".metadata").read_text(encoding="utf-8"))
    document = json.loads(path.read_text(encoding="utf-8"))
    assert beside["Title"] == "Sim Coach map - Test_Ring_2024-Grand_Prix"
    assert beside["Category"] == "Sim Coach"
    assert "4 300.5 m" in beside["Description"]
    assert beside["Width"] == map_view.MAP_SIZE[0] and isinstance(beside["Width"], float)
    assert beside["Height"] == map_view.MAP_SIZE[1]
    assert document["Metadata"] == beside, "the two copies of the metadata disagree"
    # the integers SimHub refused in v0.4.1 are still integers
    assert document["BaseWidth"] == 200 and isinstance(document["BaseWidth"], int)
    assert document["BaseHeight"] == 200 and isinstance(document["BaseHeight"], int)


def test_a_map_file_that_cannot_be_read_is_named_and_the_others_are_still_written(
        tmp_path: Path, capsys) -> None:
    """One broken file must not cost the driver the other eighteen, and it must be said in words."""
    maps = tmp_path / "maps"
    maps.mkdir()
    _write_shtl(maps / "Test_Ring_2024-Grand_Prix-4300.5.shtl", SQUARE)
    (maps / "broken-3000.shtl").write_bytes(b"not a json document")
    out = tmp_path / "overlay"
    assert _generator().main(["--maps", str(maps), "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "skipped broken-3000.shtl" in printed and "not JSON" in printed
    assert [path.name for path in _dashboards(out)] == [
        "Sim Coach map - Test_Ring_2024-Grand_Prix.djson"]


def test_nothing_to_draw_is_a_sentence_and_a_failed_run(tmp_path: Path, capsys) -> None:
    empty = tmp_path / "maps"
    empty.mkdir()
    assert _generator().main(["--maps", str(empty), "--out", str(tmp_path / "out")]) == 1
    printed = capsys.readouterr().out
    assert "no map file to draw" in printed and str(empty) in printed
    assert not (tmp_path / "out").exists()


def test_with_no_argument_it_reads_simhubs_own_map_folders(tmp_path: Path, monkeypatch) -> None:
    """What the driver's one command does: no path to type, SimHub's own folder read by itself.

    `simhub_roots()` is the one place that decides which folders those are — `SIMCOACH_SIMHUB_MAPS`
    first, then SimHub's own folders under Program Files — and this test replaces it with the folder
    it made, so a PC with SimHub installed does not add the maps already on that PC to the run.
    """
    maps = tmp_path / "MapRecordsCloud"
    maps.mkdir()
    _write_shtl(maps / "Test_Ring_2024-Grand_Prix-4300.5.shtl", SQUARE)
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(maps))
    monkeypatch.setattr(map_view, "simhub_roots", lambda: (maps,))
    out = tmp_path / "overlay"
    assert _generator().main(["--out", str(out)]) == 0
    assert [path.name for path in _dashboards(out)] == [
        "Sim Coach map - Test_Ring_2024-Grand_Prix.djson"]


def test_the_map_folders_are_the_given_one_first_and_then_simhubs_own(
        tmp_path: Path, monkeypatch) -> None:
    """`SIMCOACH_SIMHUB_MAPS` is searched first; SimHub's own folders come after it."""
    given = tmp_path / "given"
    given.mkdir()
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(given))
    monkeypatch.setenv("ProgramFiles(x86)", r"C:\Program Files (x86)")
    roots = map_view.simhub_roots()
    assert roots[0] == given
    assert any({"SimHub", "PluginsData", "Automobilista2", "MapRecordsCloud"} <= set(root.parts)
               for root in roots[1:]), roots
    assert len(set(roots)) == len(roots), "one folder listed twice is searched twice"


# ------------------------------------------------------------- the dashboard that ships here
def _shipped_map() -> Path:
    return REPO / "simhub" / "overlay" / "Sim Coach map.djson"


def test_the_tree_ships_one_map_overlay_that_follows_the_track() -> None:
    """One `Sim Coach map.djson` with 216 LED slots, in place of one baked file per track.

    v0.4.1's single file baked one track's outline and was the wrong shape on every other track;
    v0.4.2's first build shipped one per map file, which made nineteen dashboards for the driver to
    choose between. The shipped design is one dashboard whose slots Sim Coach places from the current
    track's own map file (`MapDot1X` … `MapDot216Y`), so the plain name is the right one again and
    no `Sim Coach map - <track>` file is shipped.
    """
    overlay = REPO / "simhub" / "overlay"
    assert not list(overlay.glob("Sim Coach map - *.djson")), (
        "a per-track map dashboard is back: the one follow overlay replaced them")
    shipped = _shipped_map()
    assert shipped.is_file(), "no map dashboard is shipped"
    document = json.loads(shipped.read_text(encoding="utf-8"))
    assert document["Metadata"]["Title"] == "Sim Coach map"
    assert document["Metadata"]["Category"] == "Sim Coach"
    assert document["BaseWidth"] == map_view.MAP_SIZE[0]
    assert document["BaseHeight"] == map_view.MAP_SIZE[1]
    assert isinstance(document["BaseWidth"], int) and isinstance(document["BaseHeight"], int)
    items = _items(shipped)
    assert [item["Name"] for item in items][-2:] == ["Ghost", "Live"]
    #: three items per slot: the LED body, its red shift LED and its gloss (`tools/overlay/led.py`)
    bodies = [item for item in items if re.fullmatch(r"Track\d{3}", item["Name"])]
    assert len(bodies) == led.FOLLOW_SLOTS == 216
    assert len(items) == 3 * 216 + 2
    for item in items:
        assert item["Visible"] in (True, False)
        assert 0.0 <= item["Left"] <= map_view.MAP_SIZE[0]
        assert 0.0 <= item["Top"] <= map_view.MAP_SIZE[1]


def test_the_shipped_map_dashboard_is_the_generators_own_file(tmp_path: Path) -> None:
    """The shipped file is not hand-edited: it is what `write_follow` writes, byte for byte."""
    made = _generator()
    file, beside = made.write_follow(tmp_path)
    shipped = _shipped_map()
    assert shipped.is_file(), f"{file.name} is not shipped"
    assert shipped.read_bytes() == file.read_bytes()
    assert Path(str(shipped) + ".metadata").read_bytes() == beside.read_bytes()


def test_the_shipped_map_dashboard_binds_each_slot_to_its_own_names() -> None:
    """The four moving names and the 216 slot pairs, spelled as `SimCoachOverlay.cs` attaches them."""
    plugin = (REPO / "simhub" / "SimCoachOverlay.cs").read_text(encoding="utf-8")
    for name in ("MapLiveX", "MapLiveY", "MapGhostX", "MapGhostY"):
        assert f'Attach("{name}"' in plugin
    assert "public const int MapDotSlots = 216;" in plugin
    items = _items(_shipped_map())
    markers = [item for item in items if item.get("Name") in ("Ghost", "Live")]
    assert len(markers) == 2
    for item in markers:
        for binding in item["Bindings"].values():
            expression = binding["Formula"]["Expression"]
            for name in ("MapLiveX", "MapLiveY", "MapGhostX", "MapGhostY"):
                if name in expression:
                    assert f"[SimCoachOverlay.{name}]" in expression
    for item in items:
        if item.get("Name") in ("Ghost", "Live"):
            continue
        number = int(item["Name"][5:8])
        for binding in (item.get("Bindings") or {}).values():
            expression = binding["Formula"]["Expression"]
            for name in re.findall(r"\[SimCoachOverlay\.([A-Za-z0-9_]+)\]", expression):
                assert name in (f"MapDot{number}X", f"MapDot{number}Y"), (item["Name"], name)


# --------------------------------------------------- the whole lap, for the little map on the page
def test_the_page_outline_is_a_whole_lap_in_metres_rounded_like_the_drives_own_path(
        tmp_path: Path, monkeypatch) -> None:
    """The run page draws this instead of the metres already driven: a closed lap, its first sample
    first and its last sample last, in the same decimetres `ingest/live.py` publishes."""
    _write_shtl(tmp_path / "square-3000.shtl", SQUARE)
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(tmp_path))
    outline = map_view.outline_for(3000.0)
    assert outline is not None
    assert outline.source == "square-3000.shtl"
    assert outline.length_m == pytest.approx(3000.0)
    assert (outline.x[0], outline.z[0]) == (0.0, 0.0)
    assert (outline.x[-1], outline.z[-1]) == (0.0, 0.0)
    assert len(outline) >= 4
    for x, z in zip(outline.x, outline.z):
        assert round(x, 1) == x and round(z, 1) == z


def test_the_page_outline_keeps_the_corners_of_a_map_with_only_a_few_samples(
        tmp_path: Path, monkeypatch) -> None:
    """A five-sample outline is four straight sides: stepping along it by pixels must not cut the
    corners and draw a diagonal instead."""
    _write_shtl(tmp_path / "square-3000.shtl", SQUARE)
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(tmp_path))
    outline = map_view.outline_for(3000.0)
    assert outline is not None
    for corner in ((1000.0, 0.0), (1000.0, 500.0), (0.0, 500.0)):
        assert corner in set(zip(outline.x, outline.z)), corner


def test_the_page_outline_is_thinned_for_the_page_and_stays_within_a_pixel_of_the_lap(
        tmp_path: Path) -> None:
    """The rig's 12 696-sample outline, at the page's own size: how many points, and how far the
    drawn line can be from the real one — the number that says 2.5 px is enough."""
    real = _real_map_or_none()
    if real is None:
        pytest.skip("the rig's map file is not on this PC: set SIMCOACH_SIMHUB_MAPS")
    track = map_view.read_shtl(real)
    projection = map_view.project(track, map_view.PAGE_BOX, pad_px=map_view.PAGE_PAD_PX)
    outline = map_view.outline_for(REAL_LENGTH_M, roots=(real.parent,))
    assert outline is not None
    assert 60 <= len(outline) <= map_view.PAGE_OUTLINE_MAX_POINTS
    full = [projection.pixel(x, z) for x, z in zip(track.x, track.z)]
    drawn = [projection.pixel(x, z) for x, z in zip(outline.x, outline.z)]
    segments = list(zip(drawn, drawn[1:]))

    def distance(point, start, end) -> float:
        (px, py), (ax, ay), (bx, by) = point, start, end
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        if length == 0.0:
            return math.hypot(px - ax, py - ay)
        share = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length))
        return math.hypot(px - (ax + share * dx), py - (ay + share * dy))

    worst = max(min(distance(point, start, end) for start, end in segments)
                for point in full[::13])
    assert worst < 1.2, f"the page's line is {worst:.2f} px from the lap it draws"


def test_the_page_outline_is_built_once_and_rebuilt_when_the_file_changes(
        tmp_path: Path, monkeypatch) -> None:
    _write_shtl(tmp_path / "square-3000.shtl", SQUARE)
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(tmp_path))
    first = map_view.outline_for(3000.0)
    assert first is not None
    assert map_view.outline_for(3000.0) is first, "the same lap was thinned twice"
    os.utime(tmp_path / "square-3000.shtl", (4000.0, 4000.0))
    again = map_view.outline_for(3000.0)
    assert again is not None and again is not first


def test_a_track_with_no_map_file_has_no_page_outline_and_says_nothing_is_wrong(
        tmp_path: Path, monkeypatch) -> None:
    _write_shtl(tmp_path / "square-3000.shtl", SQUARE)
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(tmp_path))
    assert map_view.outline_for(9000.0) is None
    assert map_view.LAST_ERROR == ""
    assert map_view.outline_for(None) is None
    (tmp_path / "junk-3000.shtl").write_bytes(b"not a json document")
    assert map_view.outline_for(3000.0) is None
    assert "not JSON" in map_view.LAST_ERROR
