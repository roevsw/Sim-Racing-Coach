"""G41 — a real-drive test hands the foundation its own folders, never the folder they sit in.

The rig ran the v0.3.17 suite where the app actually lives (2026-12-02): `sessions/` holds all 40 of
the driver's drives, both windows of each. Five tests there asked the foundation about
`<drive>.parent` — which on the rig is every drive — and each one got an answer about a corpus it
never meant: History's trend came back with twelve track rows where the Monza test asserts one, the
Monza ideal lap read 101.713 s because the rig's 21:21 and 21:22 Monza drives fed the same sum (this
drive's own 28 laps add up to 102.013 s), the Imola test counted 40 folders where it wants the two
windows of one afternoon, and the Nordschleife ideal stopped naming the jumped cell because another
drive's legal lap was quicker over that stretch.

The rule is `tests/real_drives.py`'s, and it is not a new one:

* `own(folder)` — the drive and the copies of it. "One drive" is `laps.pb._same_drive`, the dimension
  the foundation already keeps for one afternoon recorded by two windows;
* `same_track(folder)` — the car/track/layout family an **ideal** lap may add up (`laps.pb.identity`),
  because a sum over one drive's sectors is a best of nothing: with one measurement per sector the
  sum is `thin` everywhere and not quoted at all.

This file proves the three things that make the five tests safe where the driver runs them, and it
does it on folders this machine builds — a `sessions/` shaped like the rig's is four small synthetic
drives here and not a farm of links, because `Path.symlink_to` needs a privilege the rig's account
does not have, and a fixture that fails on Windows would be a new defect of the kind this item is
about:

1. the two helpers on a folder shaped like the rig's — a drive, its copy, a later drive on the same
   track, and a drive on another track — answer with one drive's folders and never the folder;
2. both rig failures reproduce on that folder and disappear through the helpers: the trend over the
   whole folder is more than one row and comes back as one over `own`, and the ideal over the whole
   folder counts two drives where `own` counts this one — while the ideal over `own` alone is a best
   of nothing, which is why an ideal-lap question asks `same_track`;
3. the mechanical half, like `test_no_test_module_builds_a_drive_path_itself`: none of the five
   enumerates a folder any more, and each one asks a helper for its folders.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
import real_drives
from real_drives import drive, needs, own, same_track

from analysis import theory
from core import session as sessions
from ingest.synthetic import SyntheticTrack, write_session
from laps import history, pb

HERE = Path(__file__).resolve().parent

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
OTHER_RING = SyntheticTrack("Other Ring", "GP", 3_800.0, 3, corners=6, corner_radius_m=20.0)
DRY = {"label": "dry", "temp_band": "cold"}

#: The rig's drives, found by name: `sessions/<name>` on the rig and `.scratch/` here.
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
NURB_1901 = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")

#: The five tests the rig named in G41, and the module each one lives in.
THE_FIVE = {
    "test_g33_history.py": ("test_the_real_monza_card_is_the_lap_the_drive_holds",),
    "test_g33_theory.py": ("test_the_real_monza_drive_adds_up_to_a_whole_lap",
                           "test_the_real_imola_native_and_simhub_windows_are_one_drive"),
    "test_g35d_ideal_lap.py": ("test_the_real_monza_ideal_is_unchanged_by_the_new_guards",
                              "test_the_real_nordschleife_ideal_is_not_built_on_the_jump"),
}


# ------------------------------------------------------------------------------------------------
# the fixture: a `sessions/` folder shaped like the rig's, small enough to measure
# ------------------------------------------------------------------------------------------------
def _one_drive(base: Path, name: str, track: SyntheticTrack, *, date_utc: str,
               source: str = "native_ams2", conditions: dict | None = DRY,
               laps: int = 1) -> Path:
    """A synthetic drive that looks like a real one: its own folder name, date, source, conditions."""
    folder = write_session(base, track, laps=laps, hz=20.0)
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    meta["date_utc"] = date_utc
    meta["source"] = source
    for lap in meta["laps"]:
        lap["conditions"] = dict(conditions or {})
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    target = base / name
    assert not target.exists(), target
    folder.rename(target)
    pb.forget()
    return target


@pytest.fixture()
def crowded(tmp_path, monkeypatch) -> dict[str, Path]:
    """`sessions/` in miniature: one drive, its copy, a later drive on this track, another track.

    Four folders where every question is about one of them — the rig's `sessions/` with 40 is the
    same shape with more drives in it. Each drive carries one lap, which is also the smallest corpus
    that shows why an ideal-lap question needs more than one drive.
    """
    root = tmp_path / "sessions"
    root.mkdir()
    folders = {
        "root": root,
        "mine": _one_drive(root, "2026-12-01_1000_ams2_test-ring_gp", RING,
                           date_utc="2026-12-01T10:00:00Z"),
        "twin": _one_drive(root, "2026-12-01_1000_ams2_test-ring_gp-2", RING,
                           date_utc="2026-12-01T10:00:02Z", source="simhub"),
        "later": _one_drive(root, "2026-12-01_1500_ams2_test-ring_gp", RING,
                            date_utc="2026-12-01T15:00:00Z"),
        "elsewhere": _one_drive(root, "2026-12-01_1100_ams2_other-ring_gp", OTHER_RING,
                                date_utc="2026-12-01T11:00:00Z"),
    }
    monkeypatch.setattr(real_drives, "SESSIONS", root)
    monkeypatch.setattr(real_drives, "FROZEN", root / ".frozen-none")   # the rig's copy stays out
    monkeypatch.setattr(real_drives, "ROOTS", ())
    pb.forget()
    theory.forget()
    return folders


def _best(folder: Path) -> float | None:
    """The quickest lap of `folder` that may be a PB, from the one authority."""
    times = [float(row["time_s"]) for row in pb.qualifying(sessions.summary(folder))]
    return min(times) if times else None


# ------------------------------------------------------------------------------------------------
# 1. the helpers on a folder shaped like the rig's
# ------------------------------------------------------------------------------------------------
def test_the_helpers_narrow_a_rig_shaped_folder_to_one_drive(crowded) -> None:
    """Four drives where every question is about one: the drive, its copy, a later one, another track.

    `own` is one drive (the copy of the same afternoon included, `laps.pb`'s `_same_drive`), and
    `same_track` is the car/track/layout family an ideal lap may add up — the second drive on this
    track belongs there and the drive on the other track never does.
    """
    mine, twin, later = crowded["mine"], crowded["twin"], crowded["later"]
    elsewhere, root = crowded["elsewhere"], crowded["root"]
    assert set(sessions.list_session_folders(root)) == {mine, twin, later, elsewhere}, \
        "the fixture is not a folder holding four drives"
    assert own(mine) == [mine, twin], \
        "one drive is not the drive and the copy of the same afternoon"
    assert set(same_track(mine)) == {mine, twin, later}, \
        "the ideal lap's pool is not the car/track/layout family on this machine"
    assert own(elsewhere) == [elsewhere] and same_track(elsewhere) == [elsewhere], \
        "a drive on another track took a folder that is not its own"


# ------------------------------------------------------------------------------------------------
# 2. the rig's failures reproduce here, and the helpers are what fixes them
# ------------------------------------------------------------------------------------------------
def test_the_trend_of_one_drive_is_one_row_in_a_crowded_folder(crowded) -> None:
    """The rig's first failure: the trend over the whole folder, where one drive's own is one row.

    v0.3.17 asked the trend about `list_session_folders(MONZA.parent)`; on the rig that is every
    drive, and the trend came back with twelve track rows where the test asserts one. The same
    question about one drive's own folders is the one row the Monza test asks for, and the card from
    those folders is this drive's own quickest lap.
    """
    mine, root = crowded["mine"], crowded["root"]
    whole = sessions.list_session_folders(root)
    pb.forget()
    assert len(history.pb_history(whole)) > 1, "the folder does not look like the rig's"
    rows = history.pb_history(own(mine))
    assert len(rows) == 1, f"the drive's own folders gave {len(rows)} rows"
    assert rows[0]["session_id"] == sessions.summary(mine)["session_id"]
    assert rows[0]["pb_then_s"] is None, "a drive on its own was measured against something"
    card = history.pb_card(mine, folders=own(mine))
    assert card is not None and Path(card["folder"]) == mine
    assert card["time_s"] == _best(mine), "the card is not this drive's own quickest whole lap"


def test_a_crowded_folder_makes_one_drives_ideal_count_two_drives(crowded) -> None:
    """The rig's second failure: `drives_considered == 2`, from another drive on the same car and track.

    The rig's 21:21 and 21:22 Monza drives are that other drive, so a sum over the whole `sessions/`
    counted them. Here the later drive on this track is the second drive, and the copy of this
    afternoon is not: one drive, two windows, counted once — `laps.pb.one_copy`'s rule inside
    `theoretical_best`.
    """
    mine = crowded["mine"]
    whole = sessions.list_session_folders(crowded["root"])
    theory.forget()
    over_the_folder = theory.theoretical_best(mine, folders=whole)
    assert over_the_folder is not None and over_the_folder.drives_considered == 2, \
        "this fixture does not reproduce the rig's second drive"
    over_the_drive = theory.theoretical_best(mine, folders=own(mine))
    assert over_the_drive is not None and over_the_drive.drives_considered == 1, \
        "the drive and the copy of its own afternoon are not one drive"


def test_one_drives_ideal_needs_the_family_and_not_the_folder(crowded) -> None:
    """Why an ideal-lap question asks `same_track`: one drive's own sectors are a best of nothing.

    Measured on the 19:01 Nordschleife drive too — alone, all 127 of its sectors are measured once,
    `thin` is the whole track and no time is printed. The pool has to be the car/track/layout family,
    and the family is never the folder the drive sits in (the rig's Sebring, Monza and Imola drives).
    """
    mine = crowded["mine"]
    theory.forget()
    living_alone = theory.theoretical_best(mine, folders=own(mine))
    assert living_alone is not None
    assert len(living_alone.thin) == living_alone.sectors_total and not living_alone.trusted, \
        "one drive's own sectors were quoted as an ideal lap"
    family = same_track(mine)
    assert 1 < len(family) < len(sessions.list_session_folders(crowded["root"]))
    pooled = theory.theoretical_best(mine, folders=family)
    assert pooled is not None and pooled.trusted, None if pooled is None else pooled.untrusted_because
    assert 2 <= pooled.drives_considered <= len(family)


# ------------------------------------------------------------------------------------------------
# 3. the mechanical half: the five tests ask for a drive, not for its folder
# ------------------------------------------------------------------------------------------------
def test_the_five_tests_ask_for_a_drive_not_for_its_folder() -> None:
    """None of the five enumerates a folder; each one asks `own` or `same_track` for its folders.

    A test that pastes `list_session_folders(<drive>.parent)` back in passes in the repository and
    fails on the rig — which is exactly what v0.3.17 did — so this reads the five bodies the way
    `test_no_test_module_builds_a_drive_path_itself` reads the modules.
    """
    offences: list[str] = []
    for module, names in THE_FIVE.items():
        tree = ast.parse((HERE / module).read_text(encoding="utf-8"))
        found = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
        offences += [f"{module} lost {name}" for name in names if name not in found]
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef) or node.name not in names:
                continue
            calls = [call.func for call in ast.walk(node) if isinstance(call, ast.Call)]
            called = {func.id for func in calls if isinstance(func, ast.Name)}
            attrs = {func.attr for func in calls if isinstance(func, ast.Attribute)}
            if "list_session_folders" in attrs or "list_session_folders" in called:
                offences.append(f"{module}::{node.name} still enumerates a folder")
            if not called & {"own", "same_track"}:
                offences.append(f"{module}::{node.name} does not ask own/same_track for its folders")
    assert not offences, offences


# ------------------------------------------------------------------------------------------------
# 4. and the same two helpers on this machine's real folders
# ------------------------------------------------------------------------------------------------
@needs(IMOLA_NATIVE, "the native Imola drive of 2026-11-30")
@needs(IMOLA_SIMHUB, "the SimHub Imola drive of 2026-11-30")
@needs(NURB_1901, "the 25 km Nordschleife drive of 2026-11-29 19:01")
def test_the_real_drives_the_five_tests_read_are_one_drive_and_one_track() -> None:
    """The two helpers on the real folders the five tests use — on this machine's corpus.

    For the Imola test this is the assertion that matters on the rig, where `IMOLA_NATIVE.parent` is
    `sessions/` with 40 drives in it and the drive is two of them. Nothing here asserts what a folder
    the repository never had would hold: it asks the same two helpers about the same drives, and every
    claim is about a folder the machine actually has (a drive this machine holds more copies of simply
    answers with more of them).
    """
    imola = own(IMOLA_NATIVE)
    names = {folder.name for folder in imola}
    assert {IMOLA_NATIVE.name, IMOLA_SIMHUB.name} <= names, \
        "the two windows of the Imola afternoon are not one drive"
    assert all(pb.identity(sessions.summary(folder)) == pb.identity(sessions.summary(IMOLA_NATIVE))
               for folder in imola), "a drive from another track is one of this drive's own folders"
    assert set(imola) <= set(same_track(IMOLA_NATIVE)), \
        "a drive's own folders are not inside the family an ideal lap may add up"
    assert NURB_1901 in own(NURB_1901)
    family = same_track(NURB_1901)
    assert len(family) > 1, "the Nordschleife ideal has nothing to pool on this machine"
    assert all(pb.identity(sessions.summary(folder)) == pb.identity(sessions.summary(NURB_1901))
               for folder in family), "a drive from another track entered the family"
    assert MONZA not in family and IMOLA_NATIVE not in family
