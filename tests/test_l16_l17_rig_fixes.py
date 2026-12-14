"""Rig fixes L16 and L17 (2026-12-01) — the two server errors the driver hit after v0.3.13.

L16: the Lines tab answered **500** for `?laps=8,8`. The list held one lap twice, the replay built
two dots on that lap and no other, and `_replay_panel` indexed `others[0]` on an empty list. The rig
keeps each lap once in the panel; this tree also reads the list as a set in order, one step earlier
(`_chosen_laps`), and stores a clean list in the browser, so a duplicate cannot travel from the tab
links or the remembered choice back into a page.

L17: the main page answered **500 right after a lap took the drive's best**, which is the moment the
driver reloads it. `new_best_ids` reads `session_id`, `track`, `layout` and `car` from every summary
it is given, and a *stored* answer (`core.verdicts`, what the start-up sweep keeps for folders a page
does not read) carries none of them: the comparison raised `KeyError: 'session_id'`, and before that
it had compared the lap with every track at once, because all four keys were empty. `_answered` now
fills them from the folder name and the folder's small `session.json`, and leaves a drive out of the
comparison when its track or car stays unknown.

Both are pinned here on the real pages. The last test makes `tests/test_page_scripts.py`'s fixtures
deterministic: the stored answers are process-global, so rendering one drive used to depend on which
tests had warmed the store before it (the rig saw the L17 crash when it ran that module on its own).

The L16 half needs a drive with nine laps and x/z; it used to read `.scratch/rig_monza/sessions`, a
copy only the development checkout carries, so on the rig it raised `FileNotFoundError` instead of
testing anything (rig report 2026-12-01, this release's two other failures). It builds that drive with
`ingest.synthetic` instead — no machine needs a real recording to run it — and
`test_the_built_drive_is_the_one_l16_asks_for` pins the ground truth it was built to.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analysis import charts
from core import serve
from ingest.synthetic import SyntheticTrack, write_session


LAPS = 9           # the URLs this module sends tick laps 8 and 9, so the drive must have them
SPIN_LAP = 7       # one lap the game threw away, beside laps it accepted
RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10, corner_radius_m=25.0)


@pytest.fixture(scope="module")
def drive(tmp_path_factory) -> Path:
    """The drive L16 needs, built here: nine laps on a cornered track, with positions and x/z.

    The replay drives one dot per ticked lap along the line `charts.lines` draws, so the drive needs
    `x_m`/`z_m` on its rows (`SyntheticTrack` has them) and real corners for the lines to differ
    between laps. Nine laps because the URLs this module sends are `?laps=8,8` and `?laps=8,9,9`: a
    drive with three laps would answer the same 200 for a reason that has nothing to do with L16.
    """
    base = tmp_path_factory.mktemp("l16_drive") / "sessions"
    base.mkdir()
    write_session(base, RING, laps=LAPS, spin_lap=SPIN_LAP, hz=20.0)
    return base


@pytest.fixture()
def client(drive, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(serve, "SESSIONS_DIR", drive)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    yield TestClient(serve.app)
    serve._REPORT_CACHE.clear()


def _session_id(drive: Path) -> str:
    return sorted(folder.name for folder in drive.iterdir()
                  if (folder / "session.json").is_file())[0]


# ------------------------------------------------------------------------------- L16: one lap twice
def test_the_built_drive_is_the_one_l16_asks_for(client, drive) -> None:
    """The fixture is not just *a* drive: nine laps, `spin_lap` thrown away, 8 and 9 accepted, x/z.

    If `write_session` or the lap splitter ever changes under this module, this says so here instead
    of letting the two L16 tests below pass on a drive that no longer has a lap 8 to tick. The
    `client` fixture is here for its `SESSIONS_DIR` patch, which `serve.analysis_report` reads.
    """
    session = _session_id(drive)
    meta = json.loads((drive / session / "session.json").read_text(encoding="utf-8"))
    assert meta["source"] == "synthetic", "the drive is built here, not read out of a checkout"
    assert [lap["number"] for lap in meta["laps"]] == list(range(1, LAPS + 1))
    assert [lap["number"] for lap in meta["laps"] if not lap["valid"]] == [SPIN_LAP], \
        "the drive has no lap the game threw away, or more than the one it was built with"
    report = serve.analysis_report(session)
    assert [entry["number"] for entry in report["laps"]] == list(range(1, LAPS + 1))
    by_number = {entry["number"]: entry for entry in report["laps"]}
    for number in (8, 9):
        assert by_number[number]["valid"] is True, number
    for entry in charts.lines(drive / session, [8, 9])["laps"]:
        assert any(value is not None for value in entry["x_m"]), entry["number"]


def test_the_same_lap_twice_is_the_same_lap_on_every_tab(client, drive) -> None:
    """`?laps=8,8` — the URL the driver's tab carried — is one lap, on all four tabs, and no 500."""
    session = _session_id(drive)
    for tab in ("report", "graphs", "lines", "session"):
        for laps in ("8,8", "8,8,8", "8,9,9"):
            response = client.get(f"/session/{session}?laps={laps}&tab={tab}")
            assert response.status_code == 200, (tab, laps, response.status_code)


def test_the_lines_tab_with_one_lap_says_to_tick_a_second(client, drive) -> None:
    """The panel keeps one dot for one lap and says why Play is off, instead of raising IndexError."""
    session = _session_id(drive)
    page = client.get(f"/session/{session}?laps=8,8&tab=lines").text
    assert "tick a second lap" in page
    payload = json.loads(page.split("const REPLAY = ", 1)[1].split(";</script>", 1)[0])
    assert payload["ready"] is False
    assert payload["laps"] == []


def test_the_dots_are_one_per_lap_the_driver_ticked(client, drive) -> None:
    """`?laps=8,9,9` is two laps: one dot each, numbered once — the dedupe reaches the page."""
    session = _session_id(drive)
    page = client.get(f"/session/{session}?laps=8,9,9&tab=lines").text
    payload = json.loads(page.split("const REPLAY = ", 1)[1].split(";</script>", 1)[0])
    assert payload["ready"] is True
    assert [lap["number"] for lap in payload["laps"]] == [8, 9]


def test_a_duplicate_in_the_list_is_dropped_where_the_list_is_read() -> None:
    """`_chosen_laps` is a set in order: the first appearance wins, the rest are dropped."""
    report = {"laps": [{"number": number, "type": "timed", "valid": True}
                       for number in range(1, 10)], "reference_lap": 3}
    assert serve._chosen_laps(report, "8,8", None) == [8]
    assert serve._chosen_laps(report, "8,9,8,9,10", None) == [8, 9, 10]
    assert serve._chosen_laps(report, "8, 8, ,9", None) == [8, 9]
    assert serve._chosen_laps(report, None, 5) == [3, 5]


# ------------------------------------------------------------------- L17: a stored answer's identity
def _summaries(base: Path) -> dict[str, dict]:
    out = {}
    for folder in sorted(base.iterdir()):
        if (folder / "session.json").is_file():
            out[folder.name] = serve.summary(folder)
    return out


def _bare(summary: dict) -> dict:
    """A stored answer exactly as `core.verdicts` keeps it: no `session_id`, `track`, `layout`, `car`.

    Measured from the real store (`.cache/verdicts/*.json`): the answer carries `best_by_condition`,
    `best_lap`, `best_lap_s`, `best_source`, `lap_details` and `lap_source` and nothing else.
    """
    return {key: summary[key] for key in
            ("best_by_condition", "best_lap", "best_lap_s", "best_source", "lap_details", "lap_source")
            if key in summary}


def _run_page(monkeypatch, base: Path, summaries: dict[str, dict], *, run: list[str], live: str,
              store: dict) -> str:
    from fastapi.testclient import TestClient

    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "summary", lambda folder: summaries[Path(folder).name])
    monkeypatch.setattr(serve, "stored_answer", lambda folder: store.get(Path(folder).name))

    class _Service:
        def state(self) -> dict:
            return {"recording": True, "session_id": live, "run_sessions": list(run)}

        def end_session(self) -> dict:
            return {"ok": True, "ended": False, "session_id": live}

    monkeypatch.setattr(serve, "_service", _Service())
    serve._REPORT_CACHE.clear()
    try:
        return TestClient(serve.app).get("/").text
    finally:
        serve._REPORT_CACHE.clear()


@pytest.fixture()
def two_drives(tmp_path) -> tuple[Path, Path, Path]:
    """An earlier drive (slower) and the live one (its newest lap took its own best), same car/track."""
    base = tmp_path / "sessions"
    base.mkdir()
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10, corner_radius_m=25.0)
    first = write_session(base, track, laps=2, hz=20.0)
    live = write_session(base, track, laps=3, hz=20.0)
    return base, first, live


def _tuned(summary: dict, times: list[tuple[int, float]]) -> dict:
    entry = dict(summary)
    laps = [dict(lap) for lap in entry["lap_details"]]
    while len(laps) < len(times):
        laps.append(dict(laps[-1]))
    laps = laps[:len(times)]
    for lap, (number, time_s) in zip(laps, times):
        lap.update({"number": number, "type": "timed", "valid": True, "time_s": time_s})
    entry["lap_details"] = laps
    entry["best_lap_s"] = min(time_s for _number, time_s in times)
    entry["best_by_condition"] = {"dry/cool": entry["best_lap_s"]}
    return entry


def test_the_main_page_survives_a_stored_answer_that_carries_no_identity(
        two_drives, monkeypatch) -> None:
    """L17: the 500 after a best lap. A bare stored answer is filled from its own `session.json`."""
    base, first, live = two_drives
    summaries = _summaries(base)
    earlier = _tuned(summaries[first.name], [(1, 101.5), (2, 100.0)])
    record = _tuned(summaries[live.name], [(1, 102.0), (2, 101.0), (3, 99.5)])
    page = _run_page(monkeypatch, base, {first.name: earlier, live.name: record},
                     run=[live.name], live=live.name, store={first.name: _bare(earlier)})
    assert page.count('data-newbest="1"') == 1, \
        "the older drive's stored answer was not compared after its identity was filled in"


def _unknown_drive(base: Path, track: SyntheticTrack, name: str) -> Path:
    """A drive the app can list, whose `session.json` says nothing about its track or car."""
    folder = write_session(base, track, laps=2, hz=20.0)
    renamed = folder.rename(base / name)
    meta = json.loads((renamed / "session.json").read_text(encoding="utf-8"))
    for key in ("track", "layout", "car", "car_class"):
        meta.pop(key, None)
    (renamed / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return renamed


def test_stored_answers_with_no_identity_are_left_out_and_never_compared(
        two_drives, monkeypatch) -> None:
    """L17's second half: two bare answers used to be compared with each other on the empty key.

    Every stored answer has the same empty car/track/layout, so the *second* one met a "previous"
    time on that key and `new_best_ids` read `entry["session_id"]` — the `KeyError` that answered
    500 on `/` right after a lap took the drive's best. Neither drive may be compared at all: the
    page answers 200, carries no badge, and the live drive is judged against nothing.
    """
    base, first, live = two_drives
    summaries = _summaries(base)
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10, corner_radius_m=25.0)
    record = _tuned(summaries[live.name], [(1, 102.0), (2, 101.0), (3, 99.5)])
    slower = _tuned(summaries[first.name], [(1, 98.0), (2, 97.0)])
    quicker = _tuned(summaries[first.name], [(1, 96.0), (2, 95.0)])
    one = _unknown_drive(base, track, "2026-11-01_0900_ams2_unknown-a")
    two = _unknown_drive(base, track, "2026-11-02_0900_ams2_unknown-b")
    # `list_session_folders` answers newest first, so `two` is compared before `one`; the quicker
    # answer is the second one, which is the one that read `entry["session_id"]` on the rig.
    order = [folder.name for folder in serve.list_session_folders(base)]
    assert order.index(two.name) < order.index(one.name), "the fixture assumes newest first"
    page = _run_page(monkeypatch, base, {live.name: record}, run=[live.name], live=live.name,
                     store={two.name: _bare(slower), one.name: _bare(quicker)})
    assert page.count('data-newbest="1"') == 0, \
        "a drive with no track or car was compared anyway"


def test_the_answered_helper_fills_the_four_keys_and_skips_what_it_cannot(
        two_drives, monkeypatch) -> None:
    """The rule itself, without a page: the identity comes from the folder name and its session.json."""
    base, first, live = two_drives
    summaries = _summaries(base)
    bare = _bare(summaries[first.name])
    unknown = base / "2026-11-01_0900_ams2_unknown"
    unknown.mkdir()
    (unknown / "session.json").write_text(json.dumps({"format_version": 1, "laps": []}),
                                          encoding="utf-8")
    monkeypatch.setattr(serve, "stored_answer",
                        lambda folder: bare if Path(folder).name in (first.name, unknown.name) else None)
    got = {entry["session_id"]: entry for entry in serve._answered([first, unknown], set())}
    assert set(got) == {first.name}, "a drive with no track or car was answered anyway"
    filled = got[first.name]
    for key in ("track", "layout", "car"):
        assert filled[key] == summaries[first.name][key], key
    assert filled["best_by_condition"] == bare["best_by_condition"], "the answer itself was changed"
