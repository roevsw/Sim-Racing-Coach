"""G27 — the replay gives a gap only to a lap that is a full lap.

The driver's report (2026-12-01, their native Sebring `…1245…-3`): with laps 6, 7, 8 and 9 ticked on
Lines, the replay's closing sentence read

    finished — lap 6 -37.450 s, lap 7 +8.235 s, lap 9 +1.032 s, ★ lap 8

Lap 6 is the in-lap — pit entry, invalid, 97.184 s recorded, with 1067 s of standing still inside
it. It reached the line 37 s early only because it turned into the pits, and a negative gap reads
as "37 s faster than the ★". The Report gives that lap no "vs best" gap at all ("—").

The rule this file pins, in the rig check's words: "for a lap that is not a full lap (in, out,
pit entry or exit), say so in the sentence instead of giving a gap. For example: 'lap 6 is an
in-lap, no gap'. Keep giving that lap its dot." The "what kind of lap is this" answer is the
Report's own per-lap row (`report["laps"]` / `report["missing"]`: `type`, `valid`, `validity_text`),
which every page prints — never the clock, which is what went wrong. `_replay_full_lap` is the
Report's "vs best" rule exactly (`analysis/report.py`: a gap for a `timed` lap with no `not_a_lap`
note), so an invalid whole lap keeps its gap — the Report keeps it too (Imola's lap 6, the 16:03
drive's lap 13) — and an in-lap, an out-lap or a lap the recording jumped inside gets a name
instead of a number.

What is pinned here:

* a full-lap replay's sentence is byte for byte v0.3.13's — the same literal with the Report's rows
  passed in as without them;
* the driver's own Sebring sentence, built from the clocks the driver reported, reads "lap 7 +8.235 s,
  lap 9 +1.032 s, ★ lap 8; lap 6 is an in-lap, no gap" where it used to read "lap 6 -37.450 s";
* a half-hour in-lap (their 1067 s standstill) gets no number at all;
* two laps that are not full laps are one clause ("… so neither gets a gap"), not a list with a
  hole in it, and a ★ that is not a full lap gives no gap to anyone;
* on real drives (Imola native 9 laps, the 16:03 Nürburgring 13 laps) every number the sentence
  prints is the Report's own "vs best" number, every lap the Report gives no gap is named, and
  every one of those laps keeps its dot — executed, when `quickjs` is installed, down to its own
  colour and the sentence the page ends on.

Nothing here touches the page's layout, its ticks, its dots or its one `setInterval` rule: only one
sentence, built in Python by `core.serve_tabs._replay_panel`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from real_drives import drive, require_pinned

from core import serve_tabs

IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
NURBURG_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")

#: every closing sentence's tail, as v0.3.13 wrote it — the replay's clock is not the lap time
TAIL = "; the laps' own clocks, pauses taken out"


# ------------------------------------------------------------------------------ the page, and the
def _page_and_report(folder: Path, laps: str) -> tuple[str, dict]:
    """The Lines page of a real drive, and the Report it was built from (one build, not two)."""
    from fastapi.testclient import TestClient

    from core import serve

    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = folder.parent, None
    serve._REPORT_CACHE.clear()
    try:
        page = TestClient(serve.app).get(f"/session/{folder.name}?tab=lines&laps={laps}").text
        report = serve.analysis_report(folder.name)
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()
    return page, report


def _payload(page: str, name: str) -> dict:
    """The JSON a tab embeds for its script: `const REPLAY = {...};` and friends."""
    found = re.search(r"const " + name + r" = (\{.*?\});</script>", page, re.S)
    assert found, f"the page carries no `const {name}`"
    return json.loads(found.group(1))


def _rows(report: dict) -> dict[int, dict]:
    """The Report's own rows, by lap number — the answer `_replay_panel()` is given."""
    return {int(lap["number"]): lap
            for lap in (report.get("laps") or []) + (report.get("missing") or [])}


def _gaps(sentence: str) -> dict[int, float]:
    """Every `lap N ±x.xxx s` the closing sentence prints, by lap number."""
    return {int(number): float(value) for number, value
            in re.findall(r"lap (\d+) ([+-]\d+\.\d{3}) s", sentence)}


# ------------------------------------------------------------------------ one lap's worth of page
def _geometry(numbers: list[int], reference: int | None = None) -> dict:
    """A drawn line per lap, enough for `_replay_panel()`: positions, no markers."""
    return {"reference": reference,
            "laps": [{"number": number, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]}
                     for number in numbers]}


def _clocks(at_line: dict[int, float]) -> dict:
    """One clock per lap, running from 0 to the time it reached the line."""
    return {"laps": [{"number": number, "t_s": [0.0, at_line[number]]}
                     for number in at_line]}


def _answer(kinds: dict[int, str], *, invalid: tuple[int, ...] = (),
            not_a_lap: tuple[int, ...] = ()) -> list[dict]:
    """The Report's rows in miniature: `{number: "timed"|"in"|"out"}`, and why not where it says."""
    return [{"number": number, "type": kind,
             "valid": number not in invalid,
             "validity_text": "valid" if number not in invalid else "invalid",
             "not_a_lap": "not a full lap" if number in not_a_lap else None}
            for number, kind in kinds.items()]


def test_a_full_lap_sentence_is_byte_for_byte_v0313() -> None:
    """The Report's rows change nothing when every ticked lap is a full lap — literally nothing.

    This is the regression guard for the other half of G27: the fix may not restyle the sentence the
    driver already has, so the literal is pinned both with the rows and without them (the call shape
    v0.3.13 used). An invalid `timed` lap is a full lap here: the Report still measures it.
    """
    geometry = _geometry([3, 4])
    clocks = _clocks({3: 10.0, 4: 10.5})
    expected = "finished — lap 4 +0.500 s, ★ lap 3" + TAIL
    _bar, with_rows = serve_tabs._replay_panel(
        geometry, clocks, 3, _answer({3: "timed", 4: "timed"}, invalid=(4,)))
    _bar, without = serve_tabs._replay_panel(geometry, clocks, 3)
    assert with_rows["end_text"] == expected, with_rows["end_text"]
    assert without["end_text"] == expected, "v0.3.13's own sentence moved"


def test_the_drivers_sebring_sentence_names_the_in_lap_and_gives_it_no_gap() -> None:
    """Their sentence, to the letter: the in-lap is named where it used to read `-37.450 s`.

    The Sebring copy is not in the development checkout, so the clocks are theirs: ★ lap 8 reached the line at
    135.400 s, lap 6 at 97.950 s (their in-lap, which the sentence used to print as `-37.450 s`),
    lap 7 at 143.635 s and lap 9 at 136.432 s.
    """
    geometry = _geometry([6, 7, 8, 9])
    clocks = _clocks({6: 97.950, 7: 143.635, 8: 135.400, 9: 136.432})
    answers = _answer({6: "in", 7: "timed", 8: "timed", 9: "timed"}, invalid=(6,))
    _bar, payload = serve_tabs._replay_panel(geometry, clocks, 8, answers)
    assert payload["end_text"] == (
        "finished — lap 7 +8.235 s, lap 9 +1.032 s, ★ lap 8; lap 6 is an in-lap, no gap" + TAIL
    ), payload["end_text"]
    assert "lap 6 -" not in payload["end_text"] and "lap 6 +" not in payload["end_text"], \
        "the in-lap still carries a gap"
    assert [lap["number"] for lap in payload["laps"]] == [6, 7, 8, 9], \
        "the in-lap lost its dot"


def test_a_half_hour_in_lap_gets_no_number() -> None:
    """The 1067 s of standing still inside their in-lap: a dot that takes half an hour gets no gap."""
    geometry = _geometry([3, 6])
    clocks = _clocks({3: 120.0, 6: 1780.0})
    _bar, payload = serve_tabs._replay_panel(
        geometry, clocks, 3, _answer({3: "timed", 6: "in"}, invalid=(6,)))
    assert payload["end_text"] == "finished — ★ lap 3; lap 6 is an in-lap, no gap" + TAIL, \
        payload["end_text"]
    assert "1780" not in payload["end_text"] and "1660" not in payload["end_text"], \
        payload["end_text"]


def test_two_laps_that_are_not_full_laps_are_one_clause_not_a_list_with_a_hole() -> None:
    """One sentence, both laps named: `… and lap 4 is an in-lap, so neither gets a gap`."""
    geometry = _geometry([1, 3, 4])
    clocks = _clocks({1: 142.0, 3: 120.0, 4: 400.0})
    _bar, payload = serve_tabs._replay_panel(
        geometry, clocks, 3, _answer({1: "out", 3: "timed", 4: "in"}))
    assert payload["end_text"] == (
        "finished — ★ lap 3; lap 1 is an out-lap and lap 4 is an in-lap, so neither gets a gap"
        + TAIL), payload["end_text"]
    # three of them: "none of them", still one clause
    geometry = _geometry([1, 3, 4, 7])
    clocks = _clocks({1: 142.0, 3: 120.0, 4: 400.0, 7: 300.0})
    _bar, payload = serve_tabs._replay_panel(
        geometry, clocks, 3,
        _answer({1: "out", 3: "timed", 4: "in", 7: "timed"}, not_a_lap=(7,)))
    assert payload["end_text"] == (
        "finished — ★ lap 3; lap 1 is an out-lap, lap 4 is an in-lap and lap 7 is not a full lap, "
        "so none of them gets a gap" + TAIL), payload["end_text"]


def test_when_no_other_dot_is_a_full_lap_the_sentence_still_says_something_true() -> None:
    """Two dots, neither a full lap but the ★: no number is invented for the other one."""
    geometry = _geometry([1, 6])
    clocks = _clocks({1: 300.0, 6: 90.0})
    _bar, payload = serve_tabs._replay_panel(geometry, clocks, 6, _answer({1: "out", 6: "timed"}))
    assert payload["end_text"] == "finished — ★ lap 6; lap 1 is an out-lap, no gap" + TAIL, \
        payload["end_text"]


def test_a_star_that_is_not_a_full_lap_gives_no_gap_to_anyone() -> None:
    """The yardstick itself is an in-lap, so no gap to it can mean anything — and it says so."""
    geometry = _geometry([6, 7, 8])          # no best lap, no reference: the first drawn lap stars
    clocks = _clocks({6: 95.0, 7: 130.0, 8: 131.0})
    _bar, payload = serve_tabs._replay_panel(
        geometry, clocks, None, _answer({6: "in", 7: "timed", 8: "timed"}, invalid=(6,)))
    assert payload["star"] == 6
    assert payload["end_text"] == (
        "finished — ★ lap 6 is an in-lap, so no gap is given to the others" + TAIL), \
        payload["end_text"]
    assert "lap 7 +" not in payload["end_text"] and "lap 8 +" not in payload["end_text"], \
        payload["end_text"]


def test_the_together_sentence_survives_and_names_only_the_dots_that_tied() -> None:
    """Two identical clocks: v0.3.13's "every dot" — and, with an in-lap on screen, which dots."""
    geometry = _geometry([3, 4])
    clocks = _clocks({3: 120.0, 4: 120.0})
    _bar, payload = serve_tabs._replay_panel(geometry, clocks, 3, _answer({3: "timed", 4: "timed"}))
    assert payload["end_text"] == "finished — every dot reached the line together" + TAIL, \
        payload["end_text"]
    geometry = _geometry([3, 4, 9])
    clocks = _clocks({3: 120.0, 4: 120.0, 9: 20.0})
    _bar, payload = serve_tabs._replay_panel(
        geometry, clocks, 3, _answer({3: "timed", 4: "timed", 9: "in"}, invalid=(9,)))
    assert payload["end_text"] == (
        "finished — every timed lap reached the line together; lap 9 is an in-lap, no gap" + TAIL
    ), payload["end_text"]
    assert "every dot" not in payload["end_text"], \
        "a sentence about every dot when one of them is an in-lap"


# ------------------------------------------------------------------------------- on a real drive
def test_a_real_imola_drive_numbers_the_full_laps_and_names_the_others() -> None:
    """The Report is the authority: every lap it gives a "vs best" gap to gets that number here.

    Imola native, five ticked laps: 1 is the out-lap, 9 the in-lap (both `type` not `timed`, both
    "—" in the Report's column), 3 is the ★ and 4 and 8 are timed whole laps. This is the test that
    fails on v0.3.13: it read `lap 1 +22.595 s, lap 9 -102.385 s`.
    """
    folder = require_pinned(IMOLA_NATIVE, "the 2026-11-30 Imola native recording", laps=9)
    page, report = _page_and_report(folder, "1,3,4,8,9")
    replay = _payload(page, "REPLAY")
    assert replay["ready"] is True, replay.get("reason")
    assert [lap["number"] for lap in replay["laps"]] == [1, 3, 4, 8, 9], \
        "a ticked lap lost its dot"
    answers = _rows(report)
    assert (answers[1]["type"], answers[9]["type"]) == ("out", "in")
    assert answers[1].get("delta_s") is None and answers[9].get("delta_s") is None, \
        "the Report itself gives these two laps a gap"
    star = replay["star"]
    assert star == report.get("best_lap") == 3
    at_line = {lap["number"]: lap["t_s"][-1] for lap in replay["laps"]}
    numbered = ", ".join(f"lap {number} {at_line[number] - at_line[star]:+.3f} s"
                         for number in (4, 8))
    # G39: the ★ is named by its own lap's name — `lap 3`, or `PB lap 3` where this drive holds the
    # all-time best (it does in the development checkout: the Imola native window's lap 3 is the PB)
    names = {lap["number"]: lap["name"] for lap in replay["laps"]}
    assert replay["end_text"] == (
        f"finished — {numbered}, ★ {names[star]}; lap 1 is an out-lap and lap 9 is an in-lap, "
        "so neither gets a gap" + TAIL), replay["end_text"]
    printed = _gaps(replay["end_text"])
    assert sorted(printed) == [4, 8], printed
    for number, gap in printed.items():
        # the Report's "vs best" column, measured on the same rows' clock — to a thousandth
        assert abs(gap - float(answers[number]["delta_s"])) <= 0.002, \
            f"lap {number}: the replay prints {gap:+.3f} s, the Report {answers[number]['delta_s']}"


def test_a_real_drive_the_recording_jumped_inside_gets_no_number_an_invalid_one_does() -> None:
    """Two laps that are not `timed`-and-whole, two that the Report still measures — on one page.

    The 16:03 Nürburgring drive: lap 5 is its in-lap, lap 7 is typed `timed` but the recording
    jumped inside it (`not_a_lap`), lap 13 is a `timed` lap the game invalidated and the Report
    still gives a gap to. The replay has to say the same as the Report on all four.
    """
    folder = require_pinned(NURBURG_1603, "the 2026-11-29 16:03 Nürburgring recording", laps=13)
    page, report = _page_and_report(folder, "3,5,7,9,10,13")
    replay = _payload(page, "REPLAY")
    assert replay["ready"] is True, replay.get("reason")
    assert [lap["number"] for lap in replay["laps"]] == [3, 5, 7, 9, 10, 13], \
        "a ticked lap lost its dot"
    answers = _rows(report)
    assert (answers[5]["type"], bool(answers[7].get("not_a_lap")), answers[13]["valid"]) == \
        ("in", True, False), "the drive is not the one this test was written on"
    at_line = {lap["number"]: lap["t_s"][-1] for lap in replay["laps"]}
    star = replay["star"]
    assert star == report.get("best_lap") == 10
    printed = _gaps(replay["end_text"])
    assert sorted(printed) == [3, 9, 13], f"the sentence numbered the wrong laps: {printed}"
    for number, gap in printed.items():
        assert abs(gap - float(answers[number]["delta_s"])) <= 0.002, \
            f"lap {number}: the replay prints {gap:+.3f} s, the Report {answers[number]['delta_s']}"
    assert replay["end_text"].endswith(
        "; lap 5 is an in-lap and lap 7 is not a full lap, so neither gets a gap" + TAIL), \
        replay["end_text"]
    # G39: the ★ keeps its own lap's name (`lap 10` here and on the rig; `PB lap 10` where this
    # drive holds the all-time best, which the 16:03 drive does in the development checkout)
    names = {lap["number"]: lap["name"] for lap in replay["laps"]}
    assert f"lap {star}" in replay["end_text"] and f"★ {names[star]}" in replay["end_text"]


def test_the_in_lap_of_a_real_drive_keeps_its_dot_its_colour_and_the_page_ends_on_the_sentence(
) -> None:
    """Executed in the stub browser: two dots, the in-lap in its own colour, the new sentence.

    `quickjs` is a development engine, exactly as in `tests/test_g21_motion.py`: without it this
    skips, and the Python half above still pins the sentence. The stub browser is that file's, so
    one DOM stands behind every page-script test.
    """
    pytest.importorskip("quickjs")
    stub = pytest.importorskip("test_g21_motion")      # its REPLAY_STUB and its `_replay()`
    folder = require_pinned(IMOLA_NATIVE, "the 2026-11-30 Imola native recording", laps=9)
    page, _report = _page_and_report(folder, "8,9")
    lines, replay = _payload(page, "LINES"), _payload(page, "REPLAY")
    assert replay["end_text"] == (
        "finished — ★ lap 8; lap 9 is an in-lap, no gap" + TAIL), replay["end_text"]
    context = stub._replay(lines, replay)
    assert context.eval("QUEUE.length") == 0, "the replay started itself"
    context.eval("fire(__byId['replayplay'], 'click');")
    dots = json.loads(str(context.eval("lapDots()")))
    assert [dot[0] for dot in dots] == ["8", "9"], f"the in-lap has no dot: {dots}"
    colours = {lap["number"]: lines["colours"][index % len(lines["colours"])]
               for index, lap in enumerate(lines["laps"])}
    assert [dot[1] for dot in dots] == [colours[8], colours[9]], \
        f"a dot is not in its own lap's colour: {dots}"
    assert dots[0][2] == "★ lap 8"
    context.eval("pump(250, 800)")                    # past the longest lap
    assert context.eval("QUEUE.length") == 0, "the replay keeps asking for frames after the end"
    assert context.eval("__byId['replaystate'].textContent") == replay["end_text"]
