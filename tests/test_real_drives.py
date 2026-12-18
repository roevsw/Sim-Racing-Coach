"""One place decides where a real drive is, and every real-data test asks it (not `.scratch` itself).

The rule under test is `tests/real_drives.py`:

* `sessions/<name>` — the folder the app records into and the rig keeps the driver's 17 drives in —
  is looked at **first**, and is preferred to any copy;
* the copies under `.scratch/` are the fallback, so the development PC still tests the same recordings;
* a folder that is in neither place is a skip, never a failure, and the skip says both folders;
* every drive name that appears in a test module is resolved by `real_drives.drive(...)` — the
  mechanical half of "one place, not one per test" (a test file that hard-codes
  `.scratch/rig/<name>` again fails `test_no_test_module_builds_a_drive_path_itself`).

The rig's own evidence for why this exists: 78 skips of "the … recording is not on this PC"
while the drives sat in `D:\\sim-coach\\sessions\\`.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import real_drives

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

#: what a session folder is called: `sessions/<YYYY-MM-DD_HHMM>_<game>_<track>_<car>/` (CONTRACT §2)
DRIVE_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{4}[A-Za-z0-9_.\-]*$")

#: two real drives, one from each place the app folder keeps them
CLEAN = "2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3"
MONZA = "2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d"


# ------------------------------------------------------------------------------------------------
# the resolver
# ------------------------------------------------------------------------------------------------
def test_sessions_is_the_folder_the_app_itself_uses() -> None:
    """`sessions/` is not a test convention: it is `core.session.sessions_dir()`, History's folder."""
    from core.session import sessions_dir

    assert real_drives.SESSIONS == sessions_dir() == REPO / "sessions"


def test_a_drive_in_sessions_is_used_before_the_scratch_copy(tmp_path, monkeypatch) -> None:
    """On the rig the driver's drive is in `sessions/`; a copy under `.scratch/` must not win."""
    sessions, scratch = tmp_path / "sessions", tmp_path / ".scratch" / "rig"
    for folder in (sessions / CLEAN, scratch / CLEAN):
        (folder / "laps").mkdir(parents=True)
        (folder / "session.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(real_drives, "SESSIONS", sessions)
    monkeypatch.setattr(real_drives, "FROZEN", tmp_path / ".scratch" / "frozen")
    assert real_drives.drive(CLEAN, scratch) == sessions / CLEAN
    assert not real_drives.missing(sessions / CLEAN)


def test_the_scratch_copy_is_used_when_sessions_does_not_have_the_drive(tmp_path, monkeypatch) -> None:
    """The development PC: no `sessions/`, the same drive under `.scratch/`."""
    sessions, scratch = tmp_path / "sessions", tmp_path / ".scratch" / "rig_monza"
    (scratch / MONZA / "laps").mkdir(parents=True)
    (scratch / MONZA / "session.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(real_drives, "SESSIONS", sessions)
    monkeypatch.setattr(real_drives, "FROZEN", tmp_path / ".scratch" / "frozen")
    assert real_drives.drive(MONZA, scratch) == scratch / MONZA


def test_a_drive_in_neither_place_is_a_skip_naming_both_folders(tmp_path, monkeypatch) -> None:
    """Neither `sessions/` nor `.scratch/`: the folder does not exist, and the marker says so."""
    monkeypatch.setattr(real_drives, "SESSIONS", tmp_path / "sessions")
    monkeypatch.setattr(real_drives, "FROZEN", tmp_path / ".scratch" / "frozen")
    folder = real_drives.drive("2026-01-01_0000_ams2_nowhere_nothing", tmp_path / ".scratch" / "rig")
    assert not folder.is_dir()
    assert real_drives.missing(folder)
    marker = real_drives.needs(folder, "the nowhere drive")
    assert marker.args[0] is True, "the marker skips when the drive is missing"
    assert "neither sessions/ nor .scratch/" in marker.kwargs["reason"]
    with pytest.raises(pytest.skip.Exception, match="neither sessions/ nor .scratch/"):
        real_drives.require(folder, "the nowhere drive")


def test_all_drives_lists_one_folder_per_name_sessions_first(tmp_path, monkeypatch) -> None:
    """`every recording here` must not test the same drive twice when both places carry it."""
    sessions, scratch = tmp_path / "sessions", tmp_path / ".scratch" / "rig"
    for name in (CLEAN, MONZA):
        for root in (sessions, scratch):
            if root is sessions and name == MONZA:
                continue                      # Monza only under .scratch, as in the repository
            (root / name / "laps").mkdir(parents=True)
            (root / name / "session.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(real_drives, "SESSIONS", sessions)
    monkeypatch.setattr(real_drives, "FROZEN", tmp_path / ".scratch" / "frozen")
    found = real_drives.all_drives(scratch)
    assert [folder.name for folder in found] == sorted([CLEAN, MONZA])
    assert sessions / CLEAN in found, "the drive in sessions/ must be the one that is tested"
    assert scratch / MONZA in found, "a drive only under .scratch/ must still be found"


def test_the_frozen_copy_wins_over_sessions(tmp_path, monkeypatch) -> None:
    """The rig's fixed copy (2026-12-18): a lap deleted from `sessions/` later never reaches the test."""
    sessions, frozen = tmp_path / "sessions", tmp_path / ".scratch" / "frozen"
    for folder in (sessions / CLEAN, frozen / CLEAN):
        (folder / "laps").mkdir(parents=True)
        (folder / "session.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(real_drives, "SESSIONS", sessions)
    monkeypatch.setattr(real_drives, "FROZEN", frozen)
    assert real_drives.drive(CLEAN) == frozen / CLEAN
    (frozen / CLEAN / "session.json").unlink()
    (frozen / CLEAN / "laps").rmdir()
    (frozen / CLEAN).rmdir()
    assert real_drives.drive(CLEAN) == sessions / CLEAN, "no frozen copy: sessions/ as always"


def test_every_drive_is_listed_once_from_the_frozen_copy_and_new_ones_from_sessions(tmp_path,
                                                                                    monkeypatch) -> None:
    sessions, frozen = tmp_path / "sessions", tmp_path / ".scratch" / "frozen"
    for root, names in ((frozen, (CLEAN,)), (sessions, (CLEAN, MONZA))):
        for name in names:
            (root / name / "laps").mkdir(parents=True)
            (root / name / "session.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(real_drives, "SESSIONS", sessions)
    monkeypatch.setattr(real_drives, "FROZEN", frozen)
    found = real_drives.all_drives(tmp_path / "nothing")
    assert found == [frozen / CLEAN, sessions / MONZA], found


# ------------------------------------------------------------------------------------------------
# the development PC, and the rig
# ------------------------------------------------------------------------------------------------
def test_a_real_drive_is_found_in_each_place_it_is_kept() -> None:
    """Both real folders resolve on the development PC, whatever `.scratch` it was given."""
    for name in (CLEAN, MONZA):
        folder = real_drives.drive(name)
        if real_drives.missing(folder):
            pytest.skip(f"{name} is not on this machine")
        assert real_drives.here(folder), real_drives.where(folder)
        # the drive is what the **app** calls a drive: `session.json` and its rows, whether that is the
        # stream (a text drive) or `laps/` (a drive this build recorded, or one `ingest.convert`
        # converted — every drive on the rig since v0.3.25). Asking for `raw.csv.gz` made this test a
        # claim about one shape rather than about the drive being found.
        from core.session import is_drive

        assert is_drive(folder), f"{real_drives.where(folder)} is {real_drives.shape(folder)}"


# ------------------------------------------------------------------------------------------------
# one place, not one per test — the mechanical half
# ------------------------------------------------------------------------------------------------
#: The eight drives that exist on the rig and in the repository. A test may name them; it may not
#: build their path, because a path built under `.scratch/` does not exist on the rig.
REAL_NAMES = {
    "2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3",
    "2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2",
    "2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3",
    "2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3",
    "2026-11-29_1437_automobi_nurburgring-2020_formula-hitech-gen1-model3",
    "2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d",
    "2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2",
    "2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3",
}


def _under_tmp_path(node: ast.AST, parents: dict[int, ast.AST]) -> bool:
    """Is this literal part of a `tmp_path / ...` expression? Then it names a folder nobody drives.

    `tmp_path / "sessions" / "<name>"` is a fixture a test builds to have a folder shaped like a
    drive; the name is documentation, not a recording, and nothing has to find it on the rig.
    """
    while isinstance(parents.get(id(node)), ast.BinOp) \
            and isinstance(parents[id(node)].op, ast.Div):
        node = parents[id(node)]
    return any(isinstance(item, ast.Name) and item.id in {"tmp_path", "tmpdir"}
               for item in ast.walk(node))


def _parents(tree: ast.AST) -> dict[int, ast.AST]:
    parents: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
    return parents


def _strings(node: ast.AST) -> set[str]:
    """Every string literal in a node (so `REPO / ".scratch" / "rig" / "<name>"` reads as a set)."""
    return {item.value for item in ast.walk(node)
            if isinstance(item, ast.Constant) and isinstance(item.value, str)}


def _drive_calls(tree: ast.AST) -> set[str]:
    """Every literal that is the first argument of a `drive(...)` / `real_drives.drive(...)` call."""
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        called = (isinstance(func, ast.Name) and func.id == "drive") or \
                 (isinstance(func, ast.Attribute) and func.attr == "drive")
        if called and node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str):
            names.add(node.args[0].value)
    return names


def _path_expressions(tree: ast.AST):
    """The node `a / "b" / "c"` for every `/` chain and every `Path(...)` / `REPO.joinpath(...)`."""
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            yield node
        elif isinstance(node, ast.Call):
            func = node.func
            if (isinstance(func, ast.Name) and func.id in {"Path", "PurePath"}) or \
                    (isinstance(func, ast.Attribute) and func.attr in {"joinpath", "Path"}):
                yield node


def test_no_test_module_builds_a_drive_path_itself() -> None:
    """A real drive's path comes from `real_drives.drive("<name>")`, never from `.scratch` by hand.

    Why this test exists: 37 modules used to spell `REPO / ".scratch" / "rig" / "<name>"` out by hand,
    so an app folder without `.scratch/` (the rig) skipped against drives that were in `sessions/`. A new
    test that pastes the old idiom back in fails here rather than quietly skipping on the rig.
    """
    offences = []
    for path in sorted(HERE.glob("test_*.py")):
        if path.name == Path(__file__).name:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = _parents(tree)
        # (1) a real drive's name may be a dict key (a table keyed by folder) — nothing else.
        keys = {key.value for node in ast.walk(tree) if isinstance(node, ast.Dict)
                for key in node.keys
                if isinstance(key, ast.Constant) and isinstance(key.value, str)}
        resolved = _drive_calls(tree) | keys
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value in REAL_NAMES \
                    and node.value not in resolved and not _under_tmp_path(node, parents):
                offences.append(f"{path.name}: {node.value!r} is built by hand, not by drive()")
        # (2) and no `/` chain may put a `.scratch` in front of a drive's folder name.
        for node in _path_expressions(tree):
            literals = _strings(node)
            if any(".scratch" in text for text in literals) and (literals & REAL_NAMES):
                offences.append(f"{path.name}: a drive path built under .scratch: {sorted(literals)}")
    assert not offences, ("these drive paths are built without real_drives.drive(), so they skip on "
                          f"the rig where the drive is in sessions/: {offences}")


# ------------------------------------------------------------------------------------------------
# a pin on one copy of a drive (G19, the rig check of v0.3.9)
# ------------------------------------------------------------------------------------------------
def _a_drive(tmp_path: Path, *, laps: int = 9, deleted: list[int] | None = None,
             raw_bytes: int = 1_681_082, lap_files: int = 9,
             name: str = "2026-01-01_0000_ams2_nowhere_nothing") -> Path:
    """A folder shaped like a drive, with the facts a pin can name."""
    import json

    folder = tmp_path / "sessions" / name
    (folder / "laps").mkdir(parents=True)
    (folder / "session.json").write_text(json.dumps({
        "format_version": 1,
        "laps": [{"number": number, "type": "timed", "valid": True}
                 for number in range(1, laps + 1)],
        **({"deleted_laps": deleted} if deleted is not None else {}),
    }), encoding="utf-8")
    (folder / "raw.csv.gz").write_bytes(b"x" * raw_bytes)
    for number in range(1, lap_files + 1):
        (folder / "laps" / f"lap_{number:03d}.csv").write_text("t_s\n0\n", encoding="utf-8")
    return folder


def test_a_drive_can_be_pinned_by_the_numbers_a_test_measured_on_it(tmp_path) -> None:
    """`pinned(folder, laps=9, deleted=[])` is True on the copy those numbers came from."""
    folder = _a_drive(tmp_path)
    assert real_drives.facts(folder) == {"laps": 9, "deleted": [], "raw_bytes": 1_681_082,
                                         "lap_files": 9}
    assert real_drives.pinned(folder, laps=9, raw_bytes=1_681_082, deleted=[], lap_files=9) \
        == (True, "")


def test_a_deleted_lap_is_named_as_the_difference_not_a_failure(tmp_path) -> None:
    """The rig's own case: the driver deleted laps 1 and 2 — the sentence a skip carries."""
    folder = _a_drive(tmp_path, laps=7, deleted=[1, 2], lap_files=7)
    assert real_drives.pinned(folder, laps=9) == (
        False, "the drive has 7 laps, this test was written on 9")
    ok, why = real_drives.pinned(folder, deleted=[])
    assert not ok and "deleted laps" in why and "[1, 2]" in why, why


def test_a_longer_stream_is_named_as_the_difference_too(tmp_path) -> None:
    """The 16:03 case: the drive grew to 54,573,451 bytes where 44,018,056 were pinned."""
    folder = _a_drive(tmp_path, raw_bytes=54_573_451, laps=17, lap_files=17)
    ok, why = real_drives.pinned(folder, raw_bytes=44_018_056)
    assert not ok
    assert why == ("the drive has 54,573,451 raw.csv.gz bytes, this test was written on "
                   "44,018,056")


def test_a_missing_drive_is_not_the_pinned_copy_either(tmp_path) -> None:
    """No drive at all reads the same way `needs` does: not the copy, and the sentence says where."""
    ok, why = real_drives.pinned(tmp_path / "sessions" / "nowhere", laps=9)
    assert not ok and "neither sessions/ nor .scratch/" in why


def test_the_skip_marker_and_the_in_test_check_carry_the_same_sentence(tmp_path) -> None:
    """`unless_pinned` skips a whole test and `require_pinned` a body, both naming the difference."""
    folder = _a_drive(tmp_path, laps=7, deleted=[1, 2])
    marker = real_drives.unless_pinned(folder, "the Imola SimHub drive", laps=9)
    assert marker.args[0] is True, "the marker must skip on a copy that is not the pinned one"
    assert marker.kwargs["reason"] == (
        "the Imola SimHub drive: the drive has 7 laps, this test was written on 9")
    with pytest.raises(pytest.skip.Exception, match="7 laps, this test was written on 9"):
        real_drives.require_pinned(folder, "the Imola SimHub drive", laps=9)
    # ... and on the pinned copy it neither skips nor raises
    same = _a_drive(tmp_path / "ok")
    assert real_drives.unless_pinned(same, "the drive", laps=9).args[0] is False
    assert real_drives.require_pinned(same, "the drive", laps=9) == same


def test_the_two_imola_copies_on_this_pc_are_told_apart() -> None:
    """The development 9-lap copy and the rig's 7-lap one: `pinned` says which is which."""
    from real_drives import IMOLA, SCRATCH, drive

    resolved = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")
    development = IMOLA / resolved.name
    rig = SCRATCH / "rigimola" / "sessions" / resolved.name
    if real_drives.missing(development) or real_drives.missing(rig):
        pytest.skip("this PC does not carry both copies of the Imola SimHub drive")
    assert real_drives.pinned(development, laps=9, deleted=[]) == (True, "")
    ok, why = real_drives.pinned(rig, laps=9, deleted=[])
    assert not ok and why == "the drive has 7 laps, this test was written on 9", why
    assert real_drives.pinned(rig, laps=7, deleted=[1, 2]) == (True, "")
