"""v0.3.30 item 7 (A) — the second screen: read-only, token, private peers, and no new process.

The driver's message of 2026-12-07 approved `docs/reference/second-screen-and-ddu.md` and named the
minimum this release: **a second listener, GET routes only, a token minted at start, private-network
peers only, and nothing that deletes, imports or ends a session reachable through it** — with no new
process. Every one of those is a property this file executes rather than asserts in prose:

* **GET only.** The app's own POST routes are read out of `core.serve.app` and offered to the
  listener, one by one: each must be answered 405 (a method it does not serve) or 404, never with a
  write, and none of them may appear in the listener's own route table.
* **The token.** Minted at start, 24 URL-safe characters, different every run, and every route needs
  it — a request without it is refused before the route is even looked up, so an unauthenticated
  address cannot learn which addresses exist.
* **Private peers only.** RFC1918, loopback, link-local and IPv6 ULA are answered; a public address,
  a multicast one, a host name and an empty peer are refused with a sentence that names the peer and
  the rule. The refusal happens before the token, so a stranger's guess never reaches the compare.
* **No new process.** Starting the listener adds exactly one thread (the one that waits in the
  selector), starting it twice adds none, and stopping it takes the thread away again. There is no
  `subprocess`, no second interpreter, no `uvicorn` here.

The poll's arithmetic is tested with a hand-built ideal line, so the delta is checked against numbers
this file knows: the ideal's edges and times in, the lap clock minus the ideal clock out.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import ports

from core import live_page, second_screen
from installer import script_check

DRIVER = "192.168.1.5"
TOKEN = "t" * second_screen.TOKEN_CHARS


def a_drive(*, lap=3, distance=350.0, lap_time=17.0, crossings=None, recording=True):
    """A state shaped like `core.serve.service_state()` — with the live map filled in on purpose, so a
    test can prove the poll does not carry it."""
    if crossings is None:
        crossings = [{"n": 1, "type": "out", "lap_time_s": 41.5, "lap_dist_m": 4300.0},
                     {"n": 2, "type": "timed", "lap_time_s": 32.25, "lap_dist_m": 4300.0}]
    return {"recording": recording, "connected": True, "paused": False,
            "session_id": "2026-12-07_1200_ams2_test-ring_formula",
            "game": "AMS2", "track": "Test Ring", "layout": "GP", "car": "Formula", "car_class": "F1",
            "message": "", "error": "", "in_pit": False,
            "live": {"lap": lap, "lap_time_s": lap_time, "lap_dist_m": distance,
                     "speed_kmh": 210.0, "crossings": crossings,
                     "path_x": [1.0] * 400, "path_z": [2.0] * 400,
                     "condition_label": "dry"}}


def a_line() -> second_screen.IdealLine:
    """Three 200 m sectors: 10 s, 9 s, 11 s from 0 m. Cumulative: 0, 10, 19, 30 s."""
    return second_screen.IdealLine(time_s=30.0, edges_m=(0.0, 200.0, 400.0, 600.0),
                                   times_s=(0.0, 10.0, 19.0, 30.0), complete=True, trusted=True,
                                   sectors=3)


def a_cache(build, **kwargs) -> second_screen.IdealCache:
    """A cache whose gate is open: these tests are about *what* is built and when, not about whether
    the pool is warm (that is `test_the_ideal_is_not_built_until_the_pool_is_warm`)."""
    return second_screen.IdealCache(build=build, warm_gate=lambda _folder: True, **kwargs)


def a_screen(*, state=None, ideal=None, port=ports.EPHEMERAL):
    """A screen for a test: **the kernel's port**, unless the test is about the number itself.

    It used to default to `second_screen.DEFAULT_PORT` (8787), and two of these tests start what this
    returns — so a suite run bound the app's own second-screen port twice, and under `-n auto` a
    worker that lost it answered on 8788 without saying so (measured; `tests/ports.py` has the log).
    A screen that is never started never binds, so the two tests that assert the *text* of the
    default ask for it by name, and every other test gets whatever the kernel gives it.
    """
    return second_screen.SecondScreen(port=port, token=TOKEN, state=state or (lambda: a_drive()),
                                      ideal=ideal)


# ---------------------------------------------------------------------------------------------- token
def test_the_token_is_minted_at_start_is_url_safe_and_never_repeats():
    tokens = {second_screen.mint_token() for _ in range(200)}
    assert len(tokens) == 200
    for token in tokens:
        assert len(token) == second_screen.TOKEN_CHARS
        assert all(character.isalnum() or character in "-_" for character in token)
    assert a_screen().token == TOKEN


# ------------------------------------------------------------------------------------------- peers
@pytest.mark.parametrize("peer", ["127.0.0.1", "::1", "192.168.1.5", "10.0.0.1", "172.16.9.9",
                                  "169.254.3.4", "fe80::1", "fc00::1", "::ffff:192.168.0.2"])
def test_a_private_peer_is_answered(peer):
    assert second_screen.is_private_peer(peer)


@pytest.mark.parametrize("peer", ["8.8.8.8", "1.1.1.1", "172.32.0.1", "192.0.2.1", "100.64.0.1",
                                  "2001:4860::1", "0.0.0.0", "224.0.0.1",
                                  "192.168.1.5.evil.example", "", "not-an-ip"])
def test_anything_else_is_refused_with_a_sentence_naming_it(peer):
    assert not second_screen.is_private_peer(peer)
    answer = a_screen().handle("GET", f"/live?t={TOKEN}", peer)
    assert answer.status == 403
    body = answer.body.decode("utf-8")
    assert "private-network" in body
    assert (peer or "unknown") in body


def test_the_peer_is_checked_before_the_token():
    """A stranger who guesses the token still gets the refusal: the peer rule is not a second gate."""
    answer = a_screen().handle("GET", f"/live?t={TOKEN}", "8.8.8.8")
    assert answer.status == 403


# -------------------------------------------------------------------------------------- read-only
def _post_paths() -> list[str]:
    from core import serve

    paths = []
    for route in serve.app.routes:
        methods = getattr(route, "methods", set()) or set()
        if "POST" in methods:
            paths.append(str(getattr(route, "path", "")))
    return paths


def test_the_app_has_write_routes_so_this_test_is_about_something():
    paths = _post_paths()
    assert "/api/session/end" in paths
    assert any("delete" in path for path in paths)
    assert any("import" in path for path in paths)


def test_no_write_route_of_the_app_is_reachable_through_the_listener():
    screen = a_screen()
    for path in _post_paths():
        filled = path.replace("{session_id}", "2026-12-07_1200").replace("{lap}", "1")
        assert path not in second_screen.ROUTES
        posted = screen.handle("POST", filled, DRIVER)
        assert posted.status == 405, path
        assert "read-only" in posted.body.decode("utf-8")
        # ...and a GET of the same name is not a read of it either: the table has no such address
        fetched = screen.handle("GET", f"{filled}?t={TOKEN}", DRIVER)
        assert fetched.status == 404, path


def test_a_head_request_gets_the_headers_and_no_body():
    screen = a_screen()
    answer = screen.handle("HEAD", f"/live?t={TOKEN}", DRIVER)
    assert answer.status == 200 and answer.body
    headers = dict(answer.headers())
    assert headers["Content-Length"] == str(len(answer.body))
    assert headers["Content-Type"].startswith("text/html")


def test_every_route_needs_the_token():
    screen = a_screen()
    for path in second_screen.ROUTES:
        if path.startswith("/setup."):
            # the certificate's three forms are 404 without a certificate: there is nothing to install
            # on plain http, and a 404 says so. With one, each is a file like any other route, and the
            # token still comes first — `test_the_certificate_is_offered_as_pem_der_and_an_apple_profile`
            # is where the 200s are.
            assert screen.handle("GET", path, DRIVER).status == 401, path
            assert screen.handle("GET", f"{path}?t={TOKEN}", DRIVER).status == 404, path
            continue
        assert screen.handle("GET", path, DRIVER).status == 401, path
        assert screen.handle("GET", f"{path}?t=wrong", DRIVER).status == 401, path
        assert screen.handle("GET", f"{path}?t={TOKEN}", DRIVER).status == 200, path


def test_the_refusal_does_not_say_which_addresses_exist():
    screen = a_screen()
    body = screen.handle("GET", "/api/sessions/x/delete", DRIVER).body.decode("utf-8")
    assert "token" in body
    assert "delete" not in body


# ------------------------------------------------------------------------------------ the poll
def test_the_poll_carries_the_live_numbers_and_not_the_map():
    payload = a_screen().state_payload()
    assert payload["elements"] == list(live_page.element_keys())
    assert payload["lap"]["n"] == 3 and payload["lap"]["dist_m"] == 350.0
    assert payload["last"] == {"n": 2, "time_s": 32.25}
    assert payload["best"] == {"n": 2, "time_s": 32.25}
    text = json.dumps(payload)
    assert len(text) < 2000, "the small page's poll must stay small"
    assert "path_x" not in text and "path_z" not in text
    assert "warm" not in text


def test_the_delta_is_the_lap_clock_minus_the_ideal_at_the_same_distance(tmp_path, monkeypatch):
    """At 350 m the ideal's clock is 10 + 0.75 * 9 = 16.75 s; a 17.0 s lap is 0.25 s behind."""
    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", tmp_path, raising=False)
    folder = tmp_path / "2026-12-07_1200_ams2_test-ring_formula"
    folder.mkdir()
    (folder / "session.json").write_text("{}", encoding="utf-8")
    screen = a_screen(state=lambda: a_drive(distance=350.0, lap_time=17.0),
                     ideal=a_cache(lambda _folder: _an_ideal()))
    payload = screen.state_payload()
    assert payload["delta_s"] == pytest.approx(0.25, abs=1e-3)
    assert payload["lap"]["sector"] == 2 and payload["lap"]["sectors"] == 3
    assert payload["lap"]["from_m"] == 200.0


def test_the_ideal_line_interpolates_between_its_own_sector_edges():
    line = a_line()
    assert second_screen.delta_at(line, 0.0, 0.0) == pytest.approx(0.0)
    assert second_screen.delta_at(line, 200.0, 10.5) == pytest.approx(0.5)     # behind
    assert second_screen.delta_at(line, 200.0, 9.5) == pytest.approx(-0.5)     # ahead
    assert second_screen.delta_at(line, 350.0, 16.75) == pytest.approx(0.0)
    assert second_screen.sector_at(line, 350.0) == (2, 3, 200.0, 400.0)
    assert second_screen.sector_at(line, -5.0) == (1, 3, 0.0, 200.0)
    assert second_screen.sector_at(line, 9999.0) == (3, 3, 400.0, 600.0)


def test_a_line_that_does_not_cover_the_track_or_is_not_trusted_gives_no_delta():
    broken = second_screen.IdealLine(time_s=30.0, edges_m=(0.0, 200.0, 600.0),
                                     times_s=(0.0, 10.0, 30.0), complete=False, trusted=True,
                                     sectors=2)
    assert second_screen.delta_at(broken, 350.0, 16.0) is None
    untrusted = second_screen.IdealLine(time_s=30.0, edges_m=(0.0, 200.0, 400.0, 600.0),
                                        times_s=(0.0, 10.0, 19.0, 30.0), complete=True,
                                        trusted=False, sectors=3)
    assert second_screen.delta_at(untrusted, 350.0, 16.0) is None


def test_the_first_lap_of_a_drive_gets_no_delta_and_says_why():
    payload = a_screen(state=lambda: a_drive(lap=1)).state_payload()
    assert payload["delta_s"] is None
    assert "out lap" in payload["delta_note"]


def test_a_drive_that_is_not_recording_says_so_instead_of_a_delta():
    payload = a_screen(state=lambda: a_drive(recording=False)).state_payload()
    assert payload["delta_s"] is None and payload["delta_note"] == "not recording"


def _an_ideal():
    """A `TheoreticalBest`-shaped answer, built by hand: three sectors, one whole lap."""

    class Sector:
        def __init__(self, index):
            self.sector = index
            self.from_m = 200.0 * index
            self.to_m = 200.0 * (index + 1)
            self.time_s = (10.0, 9.0, 11.0)[index]

    class Ideal:
        time_s = 30.0
        complete = True
        trusted = True
        sectors = (Sector(0), Sector(1), Sector(2))

    return Ideal()


def test_the_ideal_is_built_once_a_lap_and_never_before_the_second_lap(tmp_path, monkeypatch):
    """Lap 1 asks for nothing, because the delta is not shown on it anyway; lap 2 builds the line, and
    **it is kept for the rest of the drive** (LOCAL FIX L65, the driver's decision 2026-12-11: the
    recording window does not build the ideal again while it records — on the rig that was a core at
    100 % for 2 min 19 s every two minutes). A finished lap joins the ideal after the drive."""
    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", tmp_path, raising=False)
    folder = tmp_path / "2026-12-07_1200_ams2_test-ring_formula"
    folder.mkdir()
    (folder / "session.json").write_text("{}", encoding="utf-8")
    calls = []

    def build(_folder):
        calls.append(time.perf_counter())
        return _an_ideal()

    cache = a_cache(build)
    state = {"lap": 1, "crossings": []}
    screen = a_screen(state=lambda: a_drive(lap=state["lap"], crossings=state["crossings"]),
                      ideal=cache)
    screen.state_payload()                                   # lap 1: no reference is asked for
    assert calls == []
    state["lap"], state["crossings"] = 2, [{"n": 1, "type": "out", "lap_time_s": 41.5}]
    for _ in range(4):                                       # four polls of lap 2
        screen.state_payload()
    assert len(calls) == 1
    state["lap"] = 3
    state["crossings"] = state["crossings"] + [{"n": 2, "type": "timed", "lap_time_s": 32.25}]
    screen.state_payload()
    assert len(calls) == 1, "the line built for this drive is kept: a finished lap does not rebuild it"
    assert cache.line is not None and cache.line.complete and cache.line.sectors == 3
    cache.at -= second_screen.IDEAL_TTL_S + 1.0              # and time passing does not either
    screen.state_payload()
    assert len(calls) == 1, "the two-minute clock is for a line that could not be built, not this one"
    other = tmp_path / "2026-12-07_1300_ams2_test-ring_formula"
    other.mkdir()
    (other / "session.json").write_text("{}", encoding="utf-8")
    cache.for_session(other, laps_done=2)
    assert len(calls) == 2, "another drive is another line"


def test_the_ideal_is_built_inside_one_look_at_the_sessions_folder(tmp_path):
    """LOCAL FIX L65: the build runs inside `core.session.one_walk`, as a page's does.

    Measured on the rig's pool for the drive being recorded: 83.0 s and 1,334,039 file checks outside
    it, 0.93 s and 1,452 inside it, the same ideal. A build that lists the pool once per question is
    the fault this pins.
    """
    from core import session

    folder = tmp_path / "2026-12-07_1200_ams2_test-ring_formula"
    folder.mkdir()
    (folder / "session.json").write_text("{}", encoding="utf-8")
    seen = []

    def build(_folder):
        seen.append(session.current_walk() is not None)
        return _an_ideal()

    assert session.current_walk() is None
    line = a_cache(build).for_session(folder, laps_done=2)
    assert line is not None and seen == [True], seen
    assert session.current_walk() is None, "the look ends with the build"


def test_a_build_over_the_budget_is_paid_once_and_then_put_away(tmp_path, monkeypatch):
    """The load promise, executed: a slow ideal is not rebuilt every poll or every lap."""
    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", tmp_path, raising=False)
    folder = tmp_path / "2026-12-07_1200_ams2_test-ring_formula"
    folder.mkdir()
    (folder / "session.json").write_text("{}", encoding="utf-8")
    calls = []

    def slow(_folder):
        calls.append(1)
        time.sleep(second_screen.IDEAL_BUDGET_S + 0.2)
        return _an_ideal()

    cache = a_cache(slow)
    line = cache.for_session(folder, laps_done=2)
    assert line is not None and len(calls) == 1     # the answer is used, it is just not re-asked
    assert "kept for the rest of this drive" in cache.note     # LOCAL FIX L65: said, not repeated
    assert cache.build_s >= second_screen.IDEAL_BUDGET_S
    assert cache.for_session(folder, laps_done=3) is line      # the answer stands, unasked
    assert len(calls) == 1, "a slow build is not paid again on the next lap"
    cache.at -= second_screen.IDEAL_TTL_S + 1.0          # the two minutes passed
    assert cache.for_session(folder, laps_done=4) is line
    assert len(calls) == 1, ("LOCAL FIX L65 (the driver's decision): a line that was built is kept "
                             "for the drive — the recording window does not pay a slow build again "
                             "every two minutes")


def test_a_build_that_cannot_produce_a_line_says_so_and_does_not_retry_every_poll(tmp_path,
                                                                                 monkeypatch):
    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", tmp_path, raising=False)
    folder = tmp_path / "2026-12-07_1200_ams2_test-ring_formula"
    folder.mkdir()
    (folder / "session.json").write_text("{}", encoding="utf-8")
    calls = []

    def nothing(_folder):
        calls.append(1)
        return None

    cache = a_cache(nothing)
    assert cache.for_session(folder, laps_done=2) is None
    assert "no ideal lap" in cache.note
    assert cache.for_session(folder, laps_done=2) is None
    assert len(calls) == 1
    # LOCAL FIX L83 (rig 2026-12-12): the two-minute clock alone does not rebuild a "no line" answer —
    # it rebuilt it every two minutes in both windows on the lap after the out-lap
    cache.at -= second_screen.IDEAL_TTL_S + 1.0
    assert cache.for_session(folder, laps_done=2) is None
    assert len(calls) == 1, "nothing the answer depends on changed: the same lap count"
    assert cache.for_session(folder, laps_done=3) is None
    assert len(calls) == 2, "a lap was added: the drive may have a lap to compare now"


def test_a_no_line_build_that_was_slow_waits_for_a_lap_and_the_two_minutes(tmp_path, monkeypatch):
    """LOCAL FIX L83: a slow "no line" is asked again only when both a lap was added and two minutes
    passed — the load promise of a slow build, and no rebuild while nothing changed."""
    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", tmp_path, raising=False)
    folder = tmp_path / "2026-12-07_1200_ams2_test-ring_formula"
    folder.mkdir()
    (folder / "session.json").write_text("{}", encoding="utf-8")
    calls = []

    def slow_nothing(_folder):
        calls.append(1)
        time.sleep(second_screen.IDEAL_BUDGET_S + 0.2)
        return None

    cache = a_cache(slow_nothing)
    assert cache.for_session(folder, laps_done=2) is None and len(calls) == 1
    assert "after the next lap" in cache.note
    assert cache.for_session(folder, laps_done=3) is None
    assert len(calls) == 1, "a lap alone does not pay a slow build again within two minutes"
    cache.at -= second_screen.IDEAL_TTL_S + 1.0
    assert cache.for_session(folder, laps_done=3) is None and len(calls) == 2


def _a_folder(tmp_path, name="2026-12-07_1200_ams2_test-ring_formula"):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "session.json").write_text("{}", encoding="utf-8")
    return folder


def test_a_drive_with_no_line_of_its_own_takes_the_stored_history_s(tmp_path):
    """LOCAL FIX L85 (the driver: "just use the one from history, the best one"): on the lap after the
    out-lap the drive's own ideal is "no line", and the earlier drives' ideal stands for it — kept for
    the drive like any line, and named."""
    folder = _a_folder(tmp_path)
    own, asked = [], []
    cache = second_screen.IdealCache(build=lambda _f: own.append(1) and None,
                                     warm_gate=lambda _f: True,
                                     history=lambda f: asked.append(f) or (_an_ideal(),
                                                                         tmp_path / "2026-12-06_earlier"))
    line = cache.for_session(folder, laps_done=1)
    assert line is not None and line.complete and line.sectors == 3
    assert own == [1] and asked == [folder]
    assert cache.source == "2026-12-06_earlier" and cache.note == ""
    assert cache.for_session(folder, laps_done=2) is line and own == [1] and len(asked) == 1, (
        "the history's line is kept for the drive (L65): no build on the next lap")


def test_the_drive_s_own_line_comes_first_and_history_is_not_asked(tmp_path):
    folder = _a_folder(tmp_path)
    asked = []
    cache = second_screen.IdealCache(build=lambda _f: _an_ideal(), warm_gate=lambda _f: True,
                                     history=lambda f: asked.append(f) or (None, None))
    assert cache.for_session(folder, laps_done=2) is not None
    assert asked == [] and cache.source == folder.name


def test_a_history_that_cannot_be_read_is_said_not_hidden(tmp_path):
    folder = _a_folder(tmp_path)

    def broken(_folder):
        raise OSError("the record is held by another program")

    cache = second_screen.IdealCache(build=lambda _f: None, warm_gate=lambda _f: True, history=broken)
    assert cache.for_session(folder, laps_done=1) is None
    assert cache.note == ("the ideal lap of your earlier drives could not be read: "
                          "OSError: the record is held by another program")
    assert cache.source is None


def test_only_the_app_s_own_cache_asks_the_history_by_default():
    assert second_screen.IdealCache()._history is second_screen.history_ideal
    assert second_screen.IdealCache(build=lambda _f: None)._history is None


def test_history_ideal_asks_the_most_recent_earlier_drive_of_the_family(tmp_path, monkeypatch):
    from analysis import theory
    from core import ideal_overlay

    names = ["2026-12-01_1000_a", "2026-12-05_1000_b", "2026-12-05_1001_b-2", "2026-12-12_0040_live",
             "2026-12-13_0900_later"]
    folders = [tmp_path / name for name in names]
    live = folders[3]
    monkeypatch.setattr(ideal_overlay, "report_folders", lambda: folders)
    monkeypatch.setattr(theory, "family", lambda folder, pool: list(pool))
    asked = []
    answers = {"2026-12-05_1001_b-2": None, "2026-12-05_1000_b": "ideal of b"}
    monkeypatch.setattr(ideal_overlay, "ideal_lap",
                        lambda folder: asked.append(folder.name) or answers.get(folder.name))
    assert second_screen.history_ideal(live) == ("ideal of b", folders[1])
    assert asked == ["2026-12-05_1001_b-2", "2026-12-05_1000_b"], "newest earlier first, never later"
    answers.clear()
    asked.clear()
    assert second_screen.history_ideal(live) == (None, None)
    assert asked == ["2026-12-05_1001_b-2", "2026-12-05_1000_b", "2026-12-01_1000_a"]
    assert len(asked) == second_screen.HISTORY_TRIES


def test_the_pool_warm_question_is_still_asked_on_the_clock(tmp_path):
    """LOCAL FIX L83 leaves the cheap question alone: a pool not warm yet is looked at again after
    two minutes on the same lap, and the build runs once it is."""
    folder = tmp_path / "2026-12-07_1200_ams2_test-ring_formula"
    folder.mkdir()
    (folder / "session.json").write_text("{}", encoding="utf-8")
    warm = {"now": False}
    calls = []
    cache = second_screen.IdealCache(build=lambda _f: calls.append(1) or _an_ideal(),
                                     warm_gate=lambda _f: warm["now"])
    assert cache.for_session(folder, laps_done=2) is None and calls == []
    warm["now"] = True
    assert cache.for_session(folder, laps_done=2) is None and calls == [], "within the two minutes"
    cache.at -= second_screen.IDEAL_TTL_S + 1.0
    assert cache.for_session(folder, laps_done=2) is not None and calls == [1]


# ----------------------------------------------------------------------------------------------- QR
def test_the_qr_is_still_the_size_a_decoder_expects_and_has_its_finder_patterns():
    url = f"http://192.168.1.100:8787/live?t={TOKEN}"
    modules = second_screen.qr_matrix(url)
    size = len(modules)
    assert size in (21, 25, 29, 33, 37, 41, 45, 49, 53, 57), size
    assert all(len(row) == size for row in modules)
    for row, col in ((0, 0), (0, size - 7), (size - 7, 0)):
        ring = [modules[row + dr][col + dc] for dr in range(7) for dc in range(7)]
        assert sum(ring) == 33, "a finder pattern is 3 + 3 + 9 + 9 + 9 dark modules"
    assert modules[6][8] == (8 % 2 == 0)                    # the timing pattern
    assert modules[size - 8][8] is True                     # the dark module


def test_the_qr_svg_is_one_svg_with_no_font_and_no_image():
    svg = second_screen.qr_svg("http://192.168.1.100:8787/live?t=" + TOKEN)
    assert svg.startswith("<svg") and svg.endswith("</svg>")
    assert svg.count("<svg") == 1 and "<image" not in svg and "<text" not in svg
    assert "<path" in svg and 'shape-rendering="crispEdges"' in svg


@pytest.mark.parametrize("level", ["L", "M", "Q", "H"])
@pytest.mark.parametrize("version", list(range(1, 11)))
def test_every_version_and_level_decodes_back_to_its_text(level, version):
    """A QR nobody can scan is a picture, not an address. When a real decoder is installed (the
    development machine has `zxing-cpp` in a scratch venv) the 40 symbols are decoded; on a machine without one
    the structural test above is what runs."""
    zxingcpp = pytest.importorskip("zxingcpp")
    Pillow = pytest.importorskip("PIL.Image")
    capacity = second_screen._data_codewords(version, level) - 3
    text = ("http://192.168.1.100:8787/live?t=" + "Ab3xY9mQ" * 4)[:max(4, capacity)]
    modules = second_screen.qr_matrix(text, level=level, version=version)
    size, scale, border = len(modules), 4, 4
    image = Pillow.new("1", ((size + 2 * border) * scale,) * 2, 1)
    for row in range(size):
        for col in range(size):
            if modules[row][col]:
                for dr in range(scale):
                    for dc in range(scale):
                        image.putpixel(((col + border) * scale + dc, (row + border) * scale + dr), 0)
    found = zxingcpp.read_barcode(image)
    assert found is not None, (level, version)
    assert found.text == text


# ------------------------------------------------------------------------------------------- chrome
def test_the_chrome_is_empty_until_a_listener_runs_and_carries_one_click_after(monkeypatch):
    from core import serve

    _a_private_address(monkeypatch, "192.168.1.50")
    assert second_screen.chrome() == ""
    assert second_screen.chrome_script() == ""
    assert 'id="secondscreen"' not in serve._page("<p>x</p>", "var x = 1;")
    screen = second_screen.start_in_process(port=0)
    try:
        assert screen is not None
        fragment = second_screen.chrome()
        assert 'id="secondscreen"' in fragment
        # the address and its QR code are both in the app's window...
        assert f"{screen.primary_address()}:{screen.port}" in fragment
        assert "<svg" in fragment and 'shape-rendering="crispEdges"' in fragment
        # ...behind a <details>, so nothing moves until the driver opens it, and the symbol itself
        # is drawn once per run rather than once per page
        assert "<details" in fragment
        assert fragment.count("<svg") == 1
        assert second_screen.chrome().count("<svg") == 1
        assert "window" not in fragment
        script = second_screen.chrome_script()
        assert second_screen.OPEN_APP_WINDOW_PATH in script
        assert second_screen.start_in_process(port=0) is screen, "one listener per run"
        page = serve._page("<p>x</p>", "var x = 1;")
        assert 'id="secondscreen"' in page and second_screen.OPEN_APP_WINDOW_PATH in page
        assert script_check.check_page(page, "page") == []
    finally:
        second_screen.stop_current()
    assert second_screen.chrome() == ""


# ------------------------------------------------------------------------------------------ process
def test_the_listener_adds_three_threads_and_no_process():
    """One listener thread, and **two readers** since v0.3.32 — and still no process.

    The readers are what moved the expensive half of a poll off the request path: the recorder's state
    (cheap, four times a second, so the lap clock stays fresh) and the ideal line (which may build for a
    minute and a half, so it must not sit in front of the clock). One thread doing both would freeze the
    numbers on screen for the length of a build. Three sleeping threads cost less than the one poll the
    rig measured at **170.99 s**, and the app's own rule — a display must never start a process — is
    unchanged and still asserted here.
    """
    before = threading.active_count()
    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=a_drive)
    try:
        screen.start()
        names = [thread.name for thread in threading.enumerate()]
        assert names.count("simcoach-second-screen") == 1
        assert names.count("simcoach-screen-state") == 1
        assert names.count("simcoach-screen-ideal") == 1
        assert threading.active_count() == before + 3
        screen.start()                                     # a second start is the same listener
        assert threading.active_count() == before + 3
    finally:
        screen.stop()
    assert threading.active_count() == before


def test_it_answers_over_a_real_socket_and_counts_its_polls():
    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: a_drive())
    screen.start()
    base = f"http://127.0.0.1:{screen.port}"
    try:
        live = urllib.request.urlopen(f"{base}/live?t={TOKEN}", timeout=5).read()
        assert b'data-el="delta"' in live and b"api/live/state" in live
        body = urllib.request.urlopen(f"{base}/api/live/state?t={TOKEN}", timeout=5).read()
        payload = json.loads(body)
        assert payload["lap"]["n"] == 3
        assert screen.polls == 1 and screen.poll_bytes == len(body)
        # the poll is the promise: a few more of them, timed, with the imports already paid at start
        for _ in range(3):
            urllib.request.urlopen(f"{base}/api/live/state?t={TOKEN}", timeout=5).read()
        assert screen.polls == 4
        assert screen.poll_cpu_s < 0.05, (screen.poll_cpu_s, screen.poll_cpu_total_s)
        assert screen.poll_cpu_total_s < 0.4, screen.poll_cpu_total_s
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(f"{base}/live?t=wrong", timeout=5)
        assert refused.value.code == 401
        post = urllib.request.Request(f"{base}/api/session/end", method="POST", data=b"")
        with pytest.raises(urllib.error.HTTPError) as refused_post:
            urllib.request.urlopen(post, timeout=5)
        assert refused_post.value.code == 405
        with pytest.raises(urllib.error.HTTPError) as missing:
            urllib.request.urlopen(f"{base}/api/sessions/x/delete?t={TOKEN}", timeout=5)
        assert missing.value.code == 404
        facts = json.loads(urllib.request.urlopen(f"{base}/api/second-screen?t={TOKEN}").read())
        assert facts["port"] == screen.port and facts["poll_ms"] == live_page.POLL_MS
        # v0.3.34: what the page sends with its poll reaches the report over the socket too — the
        # query string is parsed in `handle()` and nothing else in the path may drop it
        assert facts["hold"]["by"] == "", "the polls above carried no hold, and that is a report"
        urllib.request.urlopen(f"{base}/api/live/state?t={TOKEN}&hold=wake%20lock", timeout=5).read()
        facts = json.loads(urllib.request.urlopen(f"{base}/api/second-screen?t={TOKEN}").read())
        assert facts["hold"]["by"] == "wake lock" and facts["hold"]["holds_screen"] is True
        assert facts["hold"]["peer"] == "127.0.0.1"
    finally:
        screen.stop()


# ---------------------------------------------------------------------------- the app as start.bat runs it
def test_the_listener_is_handed_the_running_copy_of_the_module(monkeypatch, tmp_path):
    """`start.bat` runs `python -m core.serve`, so the app's module is `__main__` and `import
    core.serve` is a **second copy** of it whose `_service` is None.

    Measured on the development machine before the fix: `python -m core.serve --replay <drive>` recorded
    normally and the second screen answered `recording: false, message: "no source attached"` — the
    app was fine and the display was blind. The fix is that `main()` hands the listener *its own*
    `service_state` and `SESSIONS_DIR`, and this test builds the two copies the way `-m` does and
    proves the handed-over pair is the one that sees the drive.
    """
    import inspect

    from core import serve

    source = Path(serve.__file__).read_text(encoding="utf-8")
    running = type(serve)("serve_as_the_running_copy")           # a module object, not the copy
    running.__dict__["__name__"] = "serve_as_the_running_copy"
    running.__dict__["__file__"] = serve.__file__
    exec(compile(source, serve.__file__, "exec"), running.__dict__)   # every name, as -m defines them

    class Service:
        def state(self):
            return {"recording": True, "connected": True, "paused": False,
                    "session_id": "2026-12-07_1200_ams2_test-ring_formula", "message": "",
                    "live": {"lap": 2, "lap_time_s": 12.0, "lap_dist_m": 350.0, "speed_kmh": 100.0,
                             "crossings": [{"n": 1, "type": "out", "lap_time_s": 41.5}]}}

    running._service = Service()
    assert "no source attached" in serve.service_state()["message"]   # the other copy: blind
    assert running.service_state()["recording"] is True               # the running one: the drive

    monkeypatch.setattr(running, "SESSIONS_DIR", tmp_path)
    folder = tmp_path / "2026-12-07_1200_ams2_test-ring_formula"
    folder.mkdir()
    (folder / "session.json").write_text("{}", encoding="utf-8")
    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=running.service_state,
                                        sessions_dir=running.SESSIONS_DIR,
                                        ideal=a_cache(lambda _folder: _an_ideal()))
    payload = screen.state_payload()
    assert payload["recording"] is True and payload["lap"]["n"] == 2
    assert payload["delta_s"] == pytest.approx(12.0 - 16.75, abs=1e-3)

    # ...and the pair is what main() actually passes, or the fix above is only in the test
    text = inspect.getsource(serve.main)
    assert "state=service_state" in text and "sessions_dir=SESSIONS_DIR" in text


def test_a_pinned_kiosk_address_carries_its_own_hide_set_through_the_listener():
    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: a_drive())
    screen.start()
    base = f"http://127.0.0.1:{screen.port}"
    try:
        pinned = urllib.request.urlopen(f"{base}/live?t={TOKEN}&hide=speed,where").read()
        assert b"const PINNED = true;" in pinned
        assert b'<input type="checkbox" data-el="speed">' in pinned
        assert b'<input type="checkbox" data-el="last" checked>' in pinned
        plain = urllib.request.urlopen(f"{base}/live?t={TOKEN}").read()
        assert b"const PINNED = false;" in plain
    finally:
        screen.stop()


def test_a_malformed_request_does_not_take_the_listener_down():
    """A browser sending garbage, a port scanner, a half-open connection: each gets an answer or a
    close, and the next real poll is served normally."""
    import socket

    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: a_drive())
    screen.start()
    base = f"http://127.0.0.1:{screen.port}"
    try:
        for payload in (b"\x00\x01\x02 not http\r\n\r\n", b"GET\r\n\r\n", b"", b"BOGUS\r\n\r\n"):
            with socket.create_connection(("127.0.0.1", screen.port), timeout=5) as raw:
                if payload:
                    raw.sendall(payload)
                raw.settimeout(5)
                try:
                    raw.recv(200)
                except OSError:
                    pass
        answer = urllib.request.urlopen(f"{base}/api/live/state?t={TOKEN}", timeout=5)
        assert answer.status == 200
        assert json.loads(answer.read())["lap"]["n"] == 3
        head = urllib.request.urlopen(urllib.request.Request(
            f"{base}/api/live/state?t={TOKEN}", method="HEAD"), timeout=5)
        assert head.status == 200 and head.read() == b""
        assert head.headers["Content-Length"].isdigit()
    finally:
        screen.stop()


def test_the_address_is_looked_up_once_and_reused(monkeypatch):
    """The app's page footer shows the address, so the lookup behind it is not allowed to run on every
    render: the list is kept for `ADDRESS_TTL_S`, and `fresh=True` asks again."""
    first = second_screen.local_addresses(fresh=True)
    assert all(not second_screen.ipaddress.ip_address(a).is_loopback for a in first)
    assert second_screen.local_addresses() == first

    def refuse(*_args, **_kwargs):
        raise OSError("the lookup must not happen again inside the TTL")

    monkeypatch.setattr(second_screen.socket, "socket", refuse)
    monkeypatch.setattr(second_screen.socket, "getaddrinfo", refuse)
    assert second_screen.local_addresses() == first


# ------------------------------------------------------------------- the cold build is not ours to pay
def test_the_ideal_is_not_built_until_the_pool_is_warm(tmp_path):
    """The cold build is 85.6 s on the rig-shaped pool (37 drives here): the start-up sweep pays it in
    another process, and the small screen waits for it rather than making a tablet's poll wait."""
    folder = tmp_path / "2026-12-07_1200_ams2_test-ring_formula"
    folder.mkdir()
    (folder / "session.json").write_text("{}", encoding="utf-8")
    calls = []
    cache = second_screen.IdealCache(build=lambda _folder: calls.append(1) or _an_ideal(),
                                     warm_gate=lambda _folder: False)
    assert cache.for_session(folder, laps_done=2) is None
    assert calls == [], "no build while the pool is cold"
    assert "start-up sweep" in cache.note
    assert cache.for_session(folder, laps_done=3) is None
    assert calls == []


def test_the_pool_is_warm_only_when_a_record_holds_another_drive_of_that_car_track_layout(tmp_path):
    """`pool_is_warm` reads `analysis/theory`'s own record: another drive of the same car+track+layout
    in it means the facts of that track are already built, so a build reads only the live drive."""
    import json

    store = tmp_path / "ideal"
    store.mkdir()
    pool = tmp_path / "sessions"
    here = pool / "2026-12-07_1200_ams2_test-ring_formula"
    other = pool / "2026-12-06_1200_ams2_test-ring_formula"
    for folder in (here, other):
        folder.mkdir(parents=True)
        (folder / "session.json").write_text(json.dumps(
            {"car": "Formula", "track": "Test Ring", "layout": "GP"}), encoding="utf-8")

    assert second_screen.pool_is_warm(here, directory=store) is False, "no record at all"
    record = {"scope": ["Formula", "Test Ring", "GP"], "folders": {str(here): {"laps": {}}}}
    (store / "a.json").write_text(json.dumps(record), encoding="utf-8")
    assert second_screen.pool_is_warm(here, directory=store) is False, "this drive alone is not warm"
    record["folders"][str(other)] = {"laps": {}}
    (store / "a.json").write_text(json.dumps(record), encoding="utf-8")
    assert second_screen.pool_is_warm(here, directory=store) is True
    assert second_screen.pool_is_warm(other, directory=store) is True
    other_identity = dict(record, scope=["Formula", "Another Track", "GP"])
    (store / "a.json").write_text(json.dumps(other_identity), encoding="utf-8")
    assert second_screen.pool_is_warm(here, directory=store) is False, "another track is not this one"
    (store / "a.json").write_text("not json", encoding="utf-8")
    assert second_screen.pool_is_warm(here, directory=store) is False, "a broken record never opens it"


# ------------------------------------------------- the address: the rig's own fault, executed (v0.3.31 2a)
def _no_private_address(monkeypatch, *others: str) -> None:
    """The rig's PC on 2026-12-07: Ethernet was 203.0.113.191, a *public* address, so there was no
    address a tablet could use and the footer said `127.0.0.1:8787` with a QR code and no explanation."""
    monkeypatch.setattr(second_screen, "address_report",
                        lambda **kwargs: {"private": [], "other": list(others)})


def _a_private_address(monkeypatch, address: str = "192.168.1.50") -> str:
    """A LAN address of this test's own, so no test reads the machine it runs on.

    The rig's v0.3.32 run failed two tests for the opposite reason to the one above: the PC's Wi-Fi was
    off after a restart, the listener had no private address, and — correctly (v0.3.31 item 2a) — it
    drew no QR. A test that asserts a QR exists must not depend on the network of the PC it runs on:
    a filtering firewall, a laptop in a hotel or a desktop with one cable all make it fail, and the
    answer it reports is about the machine and not about the code.
    """
    monkeypatch.setattr(second_screen, "address_report",
                        lambda **kwargs: {"private": [address], "other": []})
    return address


def test_the_footer_says_in_one_sentence_that_no_tablet_can_reach_this_pc(monkeypatch):
    _no_private_address(monkeypatch, "203.0.113.191")
    screen = a_screen()
    monkeypatch.setattr(second_screen, "_current", screen)
    fragment = second_screen.chrome()
    assert 'id="secondscreen"' in fragment, "the kiosk window still works on this PC"
    # never a QR for 127.0.0.1: a symbol is an instruction to scan, and on a tablet that address is the
    # tablet itself. The rig's driver scanned exactly that and nothing happened.
    assert "<svg" not in fragment
    # the loopback address survives only as the target of two controls that run *on this PC*: the kiosk
    # button and the "look again" link. It is never offered as the address to open on a tablet.
    assert "second screen 127.0.0.1" not in fragment
    assert f">second screen {screen.primary_address()}:{screen.port}<" not in fragment
    assert "no address a tablet can reach" in fragment
    assert "203.0.113.191 is not one" in fragment, "name the address that is not usable"
    assert "join the Wi-Fi the tablet uses" in fragment and "no restart is needed" in fragment
    assert "look again" in fragment


def test_the_no_address_sentence_is_one_sentence_and_says_nothing_when_there_is_an_address(monkeypatch):
    _no_private_address(monkeypatch)
    sentence = second_screen.no_tablet_address_sentence()
    assert sentence.count(".") == 1, sentence          # one sentence, as the specification asks
    monkeypatch.setattr(second_screen, "address_report",
                        lambda **kwargs: {"private": ["192.168.1.155"], "other": []})
    assert second_screen.no_tablet_address_sentence().count(".") == 1
    # a screen that is **never started** — the number below is the app's default, and it is the
    # footer's text that is under test here (see `a_screen`'s docstring for why the default moved).
    screen = a_screen(port=second_screen.DEFAULT_PORT)
    monkeypatch.setattr(second_screen, "_current", screen)
    assert "192.168.1.155:8787" in second_screen.chrome()
    assert "<svg" in second_screen.chrome()


def test_no_qr_is_ever_drawn_for_a_loopback_address(monkeypatch):
    _no_private_address(monkeypatch, "203.0.113.191")
    screen = a_screen()
    assert screen.qr_markup() == ""
    page = screen.pairing_html(fresh=True, peer="127.0.0.1")
    assert "<svg" not in page, "the pairing page drew a QR for 127.0.0.1 on the rig"
    assert "203.0.113.191 is not one" in page
    assert "look again" in page
    assert 'id="kiosk"' in page, "the kiosk window is this PC's own, and keeps working"


def test_on_this_pc_the_pairing_page_s_live_links_open_a_window_of_their_own(monkeypatch):
    """Rig 2026-12-15: the driver opened the second screen from the pairing page's address link — the
    footer's fold-out, this page, the address — and the address was a plain link, so the live page
    became one more tab of the browser window the app is in. On this PC every way to the live page on
    this page is marked, and the script posts to `/window`; nothing else opens in its place."""
    _a_private_address(monkeypatch, "192.168.1.155")
    screen = a_screen()
    page = screen.pairing_html(fresh=True, peer="127.0.0.1")
    lan, local = screen.urls("192.168.1.155")["live"], screen.urls("127.0.0.1")["live"]
    assert f'<a class="ownwindow" href="{lan}">' in page, "the address the driver clicked"
    assert f'<a class="ownwindow" href="{local}">small live page</a>' in page
    assert "fetch('/window?t=' + encodeURIComponent(token), {method: 'POST'" in page
    assert "querySelectorAll('a.ownwindow')" in page and "event.preventDefault()" in page
    assert "button.addEventListener('click', ownWindow)" in page, "the kiosk button does the same"
    assert "window.open" not in page, "no popup and no tab behind the app's back"
    assert 'id="windowsaid"' in page, "a refusal is said on the page"
    assert script_check.check_page(page, "pair") == []


def test_on_a_tablet_the_pairing_page_s_addresses_stay_plain_links(monkeypatch):
    """A tablet opens the live page in its own browser, which is right there. Its kiosk button keeps
    the popup, opened as `'_blank'`: a named target is reused wherever the browser finds that name, so
    a tab that once carried it took every later click (reproduced in Chrome with a throw-away profile).
    """
    _a_private_address(monkeypatch, "192.168.1.155")
    screen = a_screen()
    page = screen.pairing_html(fresh=True, peer="192.168.1.5")
    assert "ownwindow" not in page and "/window" not in page
    assert f'<a href="{screen.urls("192.168.1.155")["live"]}">' in page
    assert "window.open(url, '_blank', 'popup,width=520,height=1024')" in page
    assert "'simcoach-second-screen'" not in page
    assert script_check.check_page(page, "pair") == []


def test_the_window_route_is_a_post_from_this_pc_with_the_token(monkeypatch):
    """The second of the listener's two writes, with the first one's three locks."""
    screen = a_screen()
    opened = []
    monkeypatch.setattr(screen, "open_window", lambda: opened.append(1) or {"opened": True,
                                                                            "browser": "chrome.exe"})
    good = f"/window?t={screen.token}"
    for method in ("GET", "HEAD", "PUT", "DELETE"):
        answer = screen.handle(method, good, "127.0.0.1")
        assert answer.status == 405 and ("Allow", "POST") in answer.extra, method
    assert screen.handle("POST", good, "192.168.1.5").status == 403, "a tablet cannot open a window here"
    assert screen.handle("POST", "/window?t=wrong", "127.0.0.1").status == 401
    assert screen.handle("POST", "/window", "127.0.0.1").status == 401
    assert opened == [], "none of those opened anything"
    answer = screen.handle("POST", good, "127.0.0.1")
    assert answer.status == 200 and json.loads(answer.body) == {"opened": True, "browser": "chrome.exe"}
    assert opened == [1]


def test_the_window_route_says_why_it_could_not_open(monkeypatch):
    screen = a_screen()

    def refuse():
        raise second_screen.AppWindowRefused("neither Chrome nor Edge is installed")

    monkeypatch.setattr(screen, "open_window", refuse)
    answer = screen.handle("POST", f"/window?t={screen.token}", "127.0.0.1")
    assert answer.status == 409 and answer.body.decode("utf-8") == "neither Chrome nor Edge is installed\n"


def test_the_listener_opens_its_own_live_page_and_not_the_app_s_current_one(monkeypatch):
    """`open_window` is for the listener that was asked, whatever `_current` is."""
    screen, other = a_screen(), a_screen()
    monkeypatch.setattr(second_screen, "_current", other)
    started = []
    monkeypatch.setattr(second_screen, "open_app_window",
                        lambda **kw: started.append(kw) or {"opened": True, "browser": "chrome.exe"})
    screen.open_window()
    assert started == [{"screen": screen}]


def test_the_footer_button_asks_the_app_for_a_window_of_its_own(monkeypatch):
    """Rig 2026-12-15: the driver asked for the second screen as a window apart from the app's, saw an
    app window (`--app=`) and chose it. The button posts to the app; a refusal is said beside it, and
    nothing else opens in its place."""
    monkeypatch.setattr(second_screen, "_current", a_screen())
    script = second_screen.chrome_script()
    assert f"fetch('{second_screen.OPEN_APP_WINDOW_PATH}', {{method: 'POST'" in script
    assert "window.open" not in script, "no popup behind the app's back when the app refuses"
    assert 'id="secondscreensaid"' in second_screen.chrome()
    from core import serve

    assert script_check.check_page(serve._page("<p>x</p>", "var x = 1;"), "page") == []


def test_the_app_window_is_this_run_s_live_page_detached_from_the_console(monkeypatch):
    screen = a_screen()
    monkeypatch.setattr(second_screen, "_current", screen)
    started, sized = [], []
    answer = second_screen.open_app_window(browser=r"C:\Browsers\chrome.exe",
                                           popen=lambda argv, **kw: started.append((argv, kw)),
                                           windows=lambda: [], size_later=sized.append)
    assert answer == {"opened": True, "browser": "chrome.exe"}
    (argv, kw), = started
    assert argv == [r"C:\Browsers\chrome.exe", f"--app={screen.urls('127.0.0.1')['live']}",
                    "--window-size=520,1024"]
    assert kw["stdin"] == kw["stdout"] == kw["stderr"] == subprocess.DEVNULL
    if os.name == "nt":
        assert kw["creationflags"] == 0x00000008 | 0x00000200, "detached, in its own process group"
    assert sized == [set()], "the new window is given its size when it appears"


def test_an_open_live_window_is_brought_forward_and_no_second_one_opens(monkeypatch):
    """Rig 2026-12-15: every start of the browser opened one more live window."""
    monkeypatch.setattr(second_screen, "_current", a_screen())
    shown = []
    answer = second_screen.open_app_window(
        browser="chrome.exe", popen=lambda *a, **k: pytest.fail("a second window was started"),
        windows=lambda: [4242, 77], forward=lambda hwnd: shown.append(hwnd) or True,
        size_later=lambda before: pytest.fail("nothing new to size"))
    assert answer == {"opened": False, "shown": True}
    assert shown == [4242]


def test_a_live_window_that_did_not_come_forward_is_said_and_not_called_shown(monkeypatch):
    """A click that changed nothing on screen is not answered as if it had."""
    monkeypatch.setattr(second_screen, "_current", a_screen())
    with pytest.raises(second_screen.AppWindowRefused, match="did not bring that window to the front"):
        second_screen.open_app_window(
            browser="chrome.exe", popen=lambda *a, **k: pytest.fail("a second window was started"),
            windows=lambda: [4242], forward=lambda hwnd: False)


def test_the_title_the_app_looks_for_is_the_live_page_s_own():
    """The app window's whole title is the page's `<title>`; a tab carries the browser's name after it."""
    source = Path(live_page.__file__).read_text(encoding="utf-8")
    assert f"<title>{second_screen.LIVE_PAGE_TITLE}</title>" in source


def test_the_app_window_says_why_it_cannot_open(monkeypatch):
    monkeypatch.setattr(second_screen, "_current", None)
    with pytest.raises(second_screen.AppWindowRefused, match="not running"):
        second_screen.open_app_window(browser="chrome.exe", popen=lambda *a, **k: None,
                                      windows=lambda: [])
    monkeypatch.setattr(second_screen, "_current", a_screen())
    monkeypatch.setattr(second_screen, "app_window_browser", lambda: None)
    with pytest.raises(second_screen.AppWindowRefused, match="neither Chrome nor Edge"):
        second_screen.open_app_window(popen=lambda *a, **k: pytest.fail("nothing may start"),
                                      windows=lambda: [])


def test_the_app_window_route_answers_the_app_s_own_page_only(monkeypatch):
    from fastapi.testclient import TestClient
    from core import serve

    monkeypatch.setattr(second_screen, "_current", a_screen())
    calls = []
    monkeypatch.setattr(second_screen, "open_app_window",
                        lambda: calls.append(1) or {"opened": True, "browser": "chrome.exe"})
    client = TestClient(serve.app)
    assert client.post("/api/second-screen/open").json() == {"opened": True, "browser": "chrome.exe"}
    refused = client.post("/api/second-screen/open", headers={"Origin": "https://example.com"})
    assert refused.status_code == 403 and calls == [1], "another website cannot open a window"
    assert client.get("/api/second-screen/open").status_code == 405

    def refuse():
        raise second_screen.AppWindowRefused("neither Chrome nor Edge is installed")

    monkeypatch.setattr(second_screen, "open_app_window", refuse)
    answer = client.post("/api/second-screen/open")
    assert answer.status_code == 409 and answer.json()["detail"] == "neither Chrome nor Edge is installed"


def test_the_qr_follows_the_address_it_encodes(monkeypatch):
    """The symbol was drawn once per run, so a machine that changed network kept showing the old host."""
    screen = a_screen()
    monkeypatch.setattr(second_screen, "address_report",
                        lambda **kwargs: {"private": ["192.168.1.50"], "other": []})
    first = screen.qr_markup()
    assert "192.168.1.50" in first, "the symbol says what it encodes (`aria-label`)"
    again = screen.qr_markup()
    assert again == first, "and it is still drawn once per address, not once per render"
    monkeypatch.setattr(second_screen, "address_report",
                        lambda **kwargs: {"private": ["192.168.1.155"], "other": []})
    second = screen.qr_markup()
    assert second != first and "192.168.1.155" in second
    _no_private_address(monkeypatch)
    assert screen.qr_markup() == "", "and it goes away when there is nothing to point at"


def test_the_pairing_page_looks_again_without_a_restart(monkeypatch):
    """Item 2a's second half: the address has to be noticed, not waited for by restarting the app."""
    screen = a_screen()
    page = screen.pairing_html(fresh=True, peer="127.0.0.1")
    assert "/api/second-screen?fresh=1" in page
    assert "setTimeout(again, 10000)" in page
    assert "location.reload()" in page
    assert script_check.check_page(page, "pairing") == []


def test_a_fresh_facts_look_really_probes_again(monkeypatch):
    calls = []

    def report(**kwargs):
        calls.append(bool(kwargs.get("fresh")))
        return {"private": ["192.168.1.50"], "other": []}

    monkeypatch.setattr(second_screen, "address_report", report)
    screen = a_screen()
    assert screen.handle("GET", f"/api/second-screen?t={TOKEN}", DRIVER).status == 200
    assert screen.handle("GET", f"/api/second-screen?t={TOKEN}&fresh=1", DRIVER).status == 200
    assert calls == [False, True]


# ---------------------------------------------------------- the clip that holds the screen (2b)
def test_the_wake_clip_is_served_with_the_token_and_cached():
    screen = a_screen()
    assert "/wake.mp4" in second_screen.ROUTES
    answer = screen.handle("GET", f"/wake.mp4?t={TOKEN}", DRIVER)
    assert answer.status == 200 and answer.content_type == "video/mp4"
    assert answer.body == live_page.wake_video() and len(answer.body) < 4096
    assert dict(answer.headers())["Cache-Control"] == "private, max-age=3600"
    assert screen.handle("GET", "/wake.mp4", DRIVER).status == 401


def test_the_live_page_is_pointed_at_the_clip_by_its_own_address_and_token(monkeypatch):
    """`/live` does not need a second parameter for the clip: the page builds its `src` from the token it
    was opened with, so there is one source of truth for both."""
    with ports.running(a_screen()) as screen:
        page = urllib.request.urlopen(
            f"http://127.0.0.1:{screen.port}/live?t={TOKEN}", timeout=5).read()
        assert b'<video id="wake"' in page and b"const WAKE_SRC = '/wake.mp4';" in page
        clip = urllib.request.urlopen(
            f"http://127.0.0.1:{screen.port}/wake.mp4?t={TOKEN}", timeout=5).read()
        assert clip == live_page.wake_video()


# ------------------------------------------------------------- the token on disk (v0.3.31 2c)
def test_a_paired_device_survives_a_restart_because_the_token_is_on_disk(tmp_path):
    path = tmp_path / "state" / "token"
    first = second_screen.SecondScreen(port=0, token_file=path, state=lambda: a_drive())
    assert path.is_file() and path.read_text(encoding="utf-8").strip() == first.token
    if hasattr(second_screen.os, "stat") and second_screen.os.name != "nt":
        assert (path.stat().st_mode & 0o777) == 0o600, "the token is this user's file"
    # a restart: a new process, the same file, the same token — the tablet does not scan again
    second = second_screen.SecondScreen(port=0, token_file=path, state=lambda: a_drive())
    assert second.token == first.token
    assert second.handle("GET", f"/live?t={first.token}", DRIVER).status == 200
    # a broken file is not a broken app: it mints one instead of refusing to start
    path.write_text("not a token, it has spaces", encoding="utf-8")
    third = second_screen.SecondScreen(port=0, token_file=path, state=lambda: a_drive())
    assert third.token != first.token and path.read_text(encoding="utf-8").strip() == third.token


def test_starting_a_listener_without_persist_token_writes_no_token_at_all(tmp_path, monkeypatch):
    """The rig found pytest's own pid in the real `.cache`: a listener a test starts must not be able to
    write the app folder's state. `persist_token` is False by default and only `main()` passes True."""
    monkeypatch.setattr(second_screen, "TOKEN_DIRECTORY", tmp_path / "never")
    screen = second_screen.start_in_process(port=0)
    try:
        assert screen is not None and screen.token
        assert not (tmp_path / "never").exists(), "a test's listener wrote a token to disk"
        assert (tmp_path / "never" / second_screen.TOKEN_FILE).exists() is False
    finally:
        second_screen.stop_current()


def test_main_is_the_only_caller_that_keeps_the_token_on_disk():
    import inspect

    from core import serve

    text = inspect.getsource(serve.main)
    assert "persist_token=True" in text
    source = Path(second_screen.__file__).read_text(encoding="utf-8")
    assert "persist_token: bool = False" in source, "the default is memory only"
    assert "persist_token=True" not in source, "nothing inside the listener asks for a token on disk"
    for path in Path("core").glob("*.py"):
        count = path.read_text(encoding="utf-8").count("persist_token=True")
        expected = 1 if path.name == "serve.py" else 0
        assert count == expected, f"{path}: {count} callers keep the token on disk"


# ---------------------------------------------------------------- forget all devices (2c)
def test_forget_all_devices_mints_a_new_token_and_writes_it(tmp_path, monkeypatch):
    _a_private_address(monkeypatch, "192.168.1.50")     # the new code must be on the page: no QR without one
    path = tmp_path / "token"
    screen = second_screen.SecondScreen(port=0, token_file=path, state=lambda: a_drive())
    old = screen.token
    answer = screen.handle("POST", f"/forget?t={old}", "127.0.0.1")
    assert answer.status == 200
    assert screen.token != old and screen.forgotten == 1
    assert path.read_text(encoding="utf-8").strip() == screen.token
    # the paired device is out, the driver's own page is in, and the page says so
    assert screen.handle("GET", f"/live?t={old}", "127.0.0.1").status == 401
    assert screen.handle("GET", f"/live?t={screen.token}", "127.0.0.1").status == 200
    body = answer.body.decode("utf-8")
    assert "All devices forgotten" in body and screen.token in body
    assert "<svg" in body, "the new code is on the page that says the old one is gone"


def test_a_tablet_cannot_forget_the_devices_and_a_get_cannot_either(tmp_path):
    path = tmp_path / "token"
    screen = second_screen.SecondScreen(port=0, token_file=path, state=lambda: a_drive())
    old = screen.token
    tablet = screen.handle("POST", f"/forget?t={old}", "192.168.1.5")
    assert tablet.status == 403 and "this computer" in tablet.body.decode("utf-8")
    assert screen.token == old and path.read_text(encoding="utf-8").strip() == old
    for method in ("GET", "HEAD", "PUT", "DELETE"):
        refused = screen.handle(method, f"/forget?t={old}", "127.0.0.1")
        assert refused.status == 405, method
        assert dict(refused.headers())["Allow"] == "POST"
        assert "never a GET" in refused.body.decode("utf-8")
    assert screen.token == old, "a GET that rotates the token would lock the driver out by accident"
    # ...and a POST with the wrong token is the same 401 as everywhere else
    assert screen.handle("POST", "/forget?t=wrong", "127.0.0.1").status == 401
    assert screen.token == old


def test_the_forget_control_is_on_the_pairing_page_of_this_computer_only():
    screen = a_screen()
    here = screen.pairing_html(fresh=True, peer="127.0.0.1")
    assert f"/forget?t={TOKEN}" in here and "forget all devices" in here
    assert script_check.check_page(here, "pairing") == []
    there = screen.pairing_html(fresh=True, peer="192.168.1.5")
    assert "/forget" not in there and "forget all devices" not in there


# ------------------------------------------------------------ the per-poll cost field (2d)
def test_the_poll_reports_its_own_cost_in_api_second_screen():
    """Step 8d asks the rig to read one number per poll. The listener already timed the poll; it now
    says so: the last one, the total, the worst one, and how many there were."""
    with ports.running(a_screen()) as screen:
        base = f"http://127.0.0.1:{screen.port}"
        sizes = []
        for _ in range(3):
            body = urllib.request.urlopen(f"{base}/api/live/state?t={TOKEN}", timeout=5).read()
            sizes.append(len(body))
        facts = json.loads(urllib.request.urlopen(f"{base}/api/second-screen?t={TOKEN}",
                                                  timeout=5).read())
        assert facts["polls"] == 3
        assert facts["poll_last_s"] > 0 and facts["poll_last_s"] < 0.05, facts["poll_last_s"]
        assert facts["poll_total_s"] >= facts["poll_last_s"]
        assert facts["poll_max_s"] >= facts["poll_last_s"]
        # the payload's own length moves by a byte or two (`server_time_s` loses a trailing zero), so the
        # total is compared with the three lengths that were actually served, not with three times one
        assert facts["poll_bytes_last"] == sizes[-1]
        assert facts["poll_bytes_total"] == sum(sizes), (facts["poll_bytes_total"], sizes)
        assert facts["poll_last_s"] == screen.poll_cpu_s, "the v0.3.30 name is the same number"
        assert "wall clock" in facts["poll_note"] and "socket" in facts["poll_note"]
        assert facts["token_on_disk"] is False


def test_the_facts_say_which_address_a_tablet_should_use_and_whether_it_is_kept(monkeypatch, tmp_path):
    monkeypatch.setattr(second_screen, "address_report",
                        lambda **kwargs: {"private": [], "other": ["203.0.113.191"]})
    screen = second_screen.SecondScreen(port=0, token_file=tmp_path / "token", state=lambda: a_drive())
    facts = screen.facts()
    assert facts["addresses"] == [] and facts["tablet_url"] is None
    assert facts["other_addresses"] == ["203.0.113.191"]
    assert facts["token_on_disk"] is True
    monkeypatch.setattr(second_screen, "address_report",
                        lambda **kwargs: {"private": ["192.168.1.155"], "other": []})
    facts = screen.facts()
    assert facts["tablet_url"] == f"http://192.168.1.155:{screen.port}/live?t={screen.token}"
    assert facts["live_urls"] == {"192.168.1.155": facts["tablet_url"]}


def test_the_app_page_footer_is_the_rig_s_page_without_a_qr_for_loopback(monkeypatch):
    """The rig's own symptom, on the page the driver was looking at: `D:\\sim-coach`'s footer said
    `second screen 127.0.0.1:8787` with a scannable QR code and no explanation. Rendered through the
    app's own `_page`, which is where the footer actually lives."""
    from core import serve

    _no_private_address(monkeypatch, "203.0.113.191")
    # never started: this test is about what the footer *says* for the app's own default port, so the
    # screen says 8787 and binds nothing (`a_screen`'s docstring).
    monkeypatch.setattr(second_screen, "_current", a_screen(port=second_screen.DEFAULT_PORT))
    page = serve._page("<p>x</p>", "var x = 1;")
    assert 'id="secondscreen"' in page, "the kiosk button is this PC's own and stays"
    # the page has an <svg> of its own (the wait wheel), so the QR is found by what it says it is:
    # `qr_svg` labels every symbol `QR code: <the address it encodes>`
    assert "QR code:" not in page, "a QR on this page would be an instruction to scan 127.0.0.1"
    assert "no address a tablet can reach" in page
    assert "203.0.113.191 is not one" in page
    assert "look again" in page
    assert script_check.check_page(page, "app page") == []
    monkeypatch.setattr(second_screen, "address_report",
                        lambda **kwargs: {"private": ["192.168.1.155"], "other": []})
    page = serve._page("<p>x</p>", "var x = 1;")
    assert "second screen 192.168.1.155:8787" in page and page.count("QR code:") == 1


# --------------------------------------------------------------------------------- the poll's clock
# v0.3.32. The rig read `polls 651, poll_total_s 568.4, poll_max_s 170.99, poll_last_s 0.0015` and asked
# what a 171 s poll was. The old number started at *accept* and ended after `handle()` — so it was the
# tablet's socket, the listener's queue and any build inside `handle()`, added together. These tests pin
# the two halves apart and pin the build out of the request path.

def test_a_poll_never_waits_for_the_recorder_or_the_ideal():
    """`service.state()` takes the recorder's lock and `IdealCache.for_session` may build for a minute and
    a half. Both used to run inside `handle()`, on the listener's only event-loop thread. A poll must now
    answer from the last snapshot however slow the source is — and say how old the numbers are."""
    release = threading.Event()
    seen = {"calls": 0}

    def slow_state():
        seen["calls"] += 1
        if seen["calls"] > 1:
            release.wait(10.0)                 # the recorder will not answer for ten seconds
        return a_drive()

    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=slow_state)
    try:
        # a snapshot that already exists: `start()` takes one before it binds, so the very first poll of
        # a run has one too
        assert screen.start(timeout=5.0).port > 0
        time.sleep(0.4)                        # the state thread is now inside the slow read
        base = f"http://127.0.0.1:{screen.port}"
        started = time.perf_counter()
        body = urllib.request.urlopen(f"{base}/api/live/state?t={TOKEN}", timeout=5).read()
        took = time.perf_counter() - started
        assert took < 0.5, f"a poll waited {took:.2f} s on a state that had not answered"
        assert json.loads(body)["lap"]["n"] == 3
        assert screen.poll_max_s < 0.5, screen.poll_max_s
        assert screen.poll_slow == 0, screen.poll_slow
        # the snapshot ages while the source is held; the page is told, it is not lied to
        payload = json.loads(urllib.request.urlopen(f"{base}/api/live/state?t={TOKEN}", timeout=5)
                             .read())
        assert payload["state_age_s"] is not None and payload["state_age_s"] >= 0.3, payload
    finally:
        release.set()
        screen.stop()


def test_the_two_halves_of_a_poll_are_measured_apart():
    """The rig's 171 s: part of it was `readuntil` waiting for a request head from a phone whose radio
    had gone to sleep. That is the device's clock and it is now `poll_wait_s`; `poll_max_s` is this
    listener's own work. A request sent 0.3 s after the connection is opened must show exactly that."""
    import socket as socket_module

    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: a_drive())
    try:
        screen.start(timeout=5.0)
        connection = socket_module.create_connection(("127.0.0.1", screen.port), timeout=5)
        try:
            time.sleep(0.3)
            connection.sendall(f"GET /api/live/state?t={TOKEN} HTTP/1.1\r\nHost: x\r\n\r\n"
                               .encode("ascii"))
            body = b""
            while True:
                piece = connection.recv(65536)
                if not piece:
                    break
                body += piece
        finally:
            connection.close()
        assert b"200 OK" in body
        assert screen.poll_wait_s >= 0.25, screen.poll_wait_s
        assert screen.poll_max_wait_s >= screen.poll_wait_s - 1e-6
        assert screen.poll_last_s < 0.05, screen.poll_last_s
        assert screen.poll_max_s < 0.05, screen.poll_max_s
    finally:
        screen.stop()


# ------------------------------------------------------------------------------------- the secure context
def _certificate(directory: Path) -> tuple[Path, Path] | None:
    """A real certificate for `127.0.0.1`, made with `openssl` — or `None` where there is no openssl.

    The test makes it the same way the how-to tells the driver to, through `make_certificate`, so the
    command in `docs/reference/second-screen-and-ddu.md` is executed by the suite instead of described.
    """
    answer = second_screen.make_certificate(["127.0.0.1"], days=1, directory=directory)
    if not answer["ok"]:
        return None
    return Path(answer["certificate"]), Path(answer["key"])


def test_an_https_listener_is_what_a_secure_context_needs(tmp_path):
    """`navigator.wakeLock` — the only hold a page can confirm — exists only in a secure context. The
    listener's half is this: with a certificate it serves **https**, every address it prints carries the
    scheme, `facts()` says `secure_context`, and the certificate itself is downloadable so a device can
    trust it once."""
    import ssl as ssl_module

    pair = _certificate(tmp_path)
    if pair is None:
        pytest.skip("openssl is not installed here: the https listener cannot be measured")
    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: a_drive(),
                                        certificate=pair)
    try:
        screen.start(timeout=5.0)
        assert screen.scheme == "https"
        assert screen.urls("192.168.1.5")["live"].startswith("https://")
        context = ssl_module.create_default_context(cafile=str(pair[0]))
        base = f"https://127.0.0.1:{screen.port}"
        live = urllib.request.urlopen(f"{base}/live?t={TOKEN}", timeout=5, context=context).read()
        assert b'data-el="delta"' in live
        certificate = urllib.request.urlopen(f"{base}/setup.crt?t={TOKEN}", timeout=5,
                                             context=context).read()
        assert certificate == pair[0].read_bytes()
        assert screen.facts()["secure_context"] is True
        assert screen.facts()["scheme"] == "https"
    finally:
        screen.stop()


def test_a_certificate_that_will_not_load_leaves_a_listener_that_works(tmp_path):
    """A second screen that answers is worth more than one that is secure: half a pair, or a file that
    is not a certificate, comes up on http with the reason in `error`."""
    broken = tmp_path / "cert.pem"
    broken.write_text("not a certificate\n", encoding="utf-8")
    key = tmp_path / "key.pem"
    key.write_text("not a key\n", encoding="utf-8")
    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: a_drive(),
                                        certificate=(broken, key))
    try:
        screen.start(timeout=5.0)
        assert screen.scheme == "http", "the failed certificate is dropped, not pretended"
        assert screen.error, "and the reason is kept"
        body = urllib.request.urlopen(f"http://127.0.0.1:{screen.port}/live?t={TOKEN}",
                                      timeout=5).read()
        assert b'data-el="delta"' in body
    finally:
        screen.stop()


def test_the_certificate_is_only_looked_for_by_the_app_s_own_start(tmp_path, monkeypatch):
    """A test, a measurement and a kiosk must never pick up a certificate they did not ask for — the
    same rule `persist_token` has, for the same reason."""
    pair = _certificate(tmp_path)
    if pair is None:
        pytest.skip("openssl is not installed here")
    monkeypatch.setattr(second_screen, "tls_directory", lambda: tmp_path)
    assert second_screen.find_certificate() == (pair[0], pair[1])
    monkeypatch.setattr(second_screen, "_current", None)
    screen = second_screen.start_in_process(port=0, state=lambda: a_drive(), persist_token=False)
    try:
        assert screen is not None and screen.scheme == "http"
    finally:
        second_screen.stop_current()


# ------------------------------------------------------------------- the certificate a device accepts
# v0.3.34. The rig's v0.3.33 check (2026-12-08) has both halves of this in one sentence: *"make_certificate
# makes a certificate iOS refuses (10 years; iOS allows 825 days; no extendedKeyUsage serverAuth, no
# basicConstraints)"*, and *"/setup.crt as PEM does not install a profile on iPadOS"*. These tests read
# the certificate back instead of trusting the command, and offer it in the three forms the devices want.

#: Apple's rules for a TLS server certificate, from "Requirements for trusted certificates in iOS 13 and
#: macOS 10.15" (support.apple.com/103769, read 2026-12-09): 825 days at most for one issued after
#: 2019-07-01, an EKU with id-kp-serverAuth, SHA-2, RSA >= 2048, and the name in the Subject Alternative
#: Name because a CommonName is not trusted. "Connections to TLS servers violating these new requirements
#: will fail" — and a private root is not exempt from the 825 days.
def test_the_certificate_is_one_ios_accepts(tmp_path):
    answer = second_screen.make_certificate(["192.168.1.155"], directory=tmp_path)
    if not answer["ok"] and "openssl was not found" in answer["error"]:
        pytest.skip("openssl is not installed here: no certificate can be made")
    assert answer["ok"], answer["error"]
    report = answer["report"]
    assert report["days"] == second_screen.MAX_TLS_DAYS == 825, report
    assert report["problems"] == []
    assert "DNS:simcoach.local" in report["names"]
    assert "IP:192.168.1.155" in report["names"], "the address the tablet opens"
    assert "IP:127.0.0.1" in report["names"], "the kiosk window on this PC opens 127.0.0.1"
    assert report["signature"].lower().startswith("sha256")
    assert report["ca"] is True
    assert "Certificate Sign" in report["key_usage"]
    assert "Key Encipherment" in report["key_usage"]
    assert "Digital Signature" in report["key_usage"]
    assert report["server_auth"] is True
    #: each extension **once** (v0.3.35): a machine's own openssl.cnf could otherwise put a second
    #: `basicConstraints` beside the app's, and Python refuses a file with one
    assert report["extensions"] == {"basicConstraints": 1, "keyUsage": 1, "extendedKeyUsage": 1,
                                    "subjectAltName": 1}, report["extensions"]
    #: **the listener's own call** (v0.3.35) — `make_certificate` answers it, so a certificate nothing
    #: can serve is never reported as `ok` (the rig's v0.3.34 run: `openssl` read it, `ssl` refused it)
    assert answer["loads"] is True and answer["load_error"] == "", answer
    # and the file itself is a certificate `ssl` loads, which is what the listener does with it
    import ssl as ssl_module
    context = ssl_module.SSLContext(ssl_module.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(answer["certificate"]), str(answer["key"]))
    # the request is the app's own file, not this machine's openssl.cnf
    config = Path(answer["config"])
    assert config.is_file() and "x509_extensions = simcoach_ext" in config.read_text(encoding="utf-8")
    assert "-config" in answer["command"] and "-addext" not in answer["command"]


def test_the_machines_own_openssl_configuration_cannot_change_the_certificate(tmp_path, monkeypatch):
    """v0.3.35, the rig's fault 1: `openssl req` reads a configuration of its own unless it is given one.

    A machine whose `OPENSSL_CONF` (or compiled-in `openssl.cnf`) sets `[req] x509_extensions` gets those
    extensions applied to the request. **Measured here** with the command v0.3.34 used: the hostile
    config below added a critical `nameConstraints` and a Netscape comment to the certificate — and a
    name constraint is not harmless, because an Apple device checks the address it opened against it and
    refuses a certificate that does not permit it. `make_certificate` now hands openssl **its own**
    configuration, so the environment cannot reach the certificate at all.
    """
    import shutil

    if shutil.which("openssl") is None:
        pytest.skip("openssl is not installed here: no certificate can be made")
    hostile = tmp_path / "hostile.cnf"
    hostile.write_text("[req]\ndistinguished_name = dn\nx509_extensions = v3_ca\nprompt = no\n"
                       "[dn]\nCN = hostile\n"
                       "[v3_ca]\nbasicConstraints = critical, CA:FALSE\n"
                       "keyUsage = critical, digitalSignature\n"
                       "nameConstraints = critical, permitted;DNS:.evil.example\n"
                       'nsComment = "added by the machine"\n'
                       "subjectAltName = DNS:evil.example\n", encoding="utf-8")
    monkeypatch.setenv("OPENSSL_CONF", str(hostile))
    answer = second_screen.make_certificate(["192.168.1.155"], directory=tmp_path / "made")
    assert answer["ok"], answer["error"]
    report = answer["report"]
    assert report["ca"] is True, "the hostile CA:FALSE reached the certificate"
    assert "DNS:evil.example" not in report["names"], "the hostile name reached the certificate"
    assert report["other_extensions"] == [], report["other_extensions"]
    assert report["extensions"] == {"basicConstraints": 1, "keyUsage": 1, "extendedKeyUsage": 1,
                                    "subjectAltName": 1}, report["extensions"]
    assert answer["loads"] is True


def test_a_ten_year_certificate_is_clamped_and_the_old_shape_is_reported(tmp_path):
    """v0.3.33 asked for **3650 days** and no extensions, and that is the certificate the iPad refused.
    The clamp is the promise — a certificate this app makes is one iOS accepts — and the report is what
    proves the old shape would have been caught: an `openssl req` command of v0.3.33's own, read back."""
    import shutil
    import subprocess

    answer = second_screen.make_certificate(["127.0.0.1"], days=3650, directory=tmp_path / "clamped")
    if not answer["ok"] and "openssl was not found" in answer["error"]:
        pytest.skip("openssl is not installed here")
    assert answer["ok"], answer["error"]
    assert answer["days"] == 825 and answer["days_asked"] == 3650 and answer["clamped"] is True
    assert answer["report"]["problems"] == []

    old = tmp_path / "old"
    old.mkdir()
    done = subprocess.run([shutil.which("openssl"), "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                           "-days", "3650", "-keyout", str(old / "key.pem"),
                           "-out", str(old / "cert.pem"), "-subj", "/CN=Sim Coach"],
                          capture_output=True, timeout=120,
                          creationflags=second_screen.no_window.hidden_console_flags())
    assert done.returncode == 0, done.stderr
    reading = second_screen.certificate_report(old / "cert.pem")
    assert reading["ok"] is False
    joined = " ".join(reading["problems"])
    assert "3650 days" in joined, joined
    assert "serverAuth" in joined, joined
    assert "subject alternative name" in joined, joined
    # `basicConstraints CA:TRUE` is **not** asserted here: OpenSSL 3's own `req -x509` adds it, so a
    # certificate made by v0.3.33's command on this machine happens to have that one extension. The rig's
    # certificate did not, which is the other OpenSSL build's answer — and `certificate_report` names
    # both shapes as problems when they are missing (see the 825-day test above for a good one).


def test_the_certificate_is_offered_as_pem_der_and_an_apple_profile(tmp_path):
    """Three devices, three forms, one certificate — and **the profile is what iPadOS installs**.

    The rig's finding: `/setup.crt` as PEM *displayed* the certificate on the iPad, so there was no
    "Profile Downloaded" and §2.3's steps had nothing to act on. iPadOS installs a certificate from a
    `.mobileconfig` (or a DER `.cer`) served as a download, which is what `/setup.mobileconfig` and
    `/setup.cer` are; the PEM stays for `openssl` and Android's file picker.
    """
    import plistlib

    pair = _certificate(tmp_path)
    if pair is None:
        pytest.skip("openssl is not installed here: the https listener cannot be measured")
    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: a_drive(),
                                        certificate=pair)
    pem = screen.handle("GET", f"/setup.crt?t={TOKEN}", DRIVER)
    der = screen.handle("GET", f"/setup.cer?t={TOKEN}", DRIVER)
    profile = screen.handle("GET", f"/setup.mobileconfig?t={TOKEN}", DRIVER)
    assert pem.status == der.status == profile.status == 200
    assert pem.body == pair[0].read_bytes()
    assert pem.content_type == der.content_type == "application/x-x509-ca-cert"
    assert der.body[:1] == b"\x30" and len(der.body) > 400, "DER starts with a SEQUENCE"
    assert second_screen.certificate_der(pair[0]) == der.body
    assert 'filename="simcoach.cer"' in dict(der.headers())["Content-Disposition"]
    assert profile.content_type == "application/x-apple-aspen-config"
    assert 'filename="simcoach.mobileconfig"' in dict(profile.headers())["Content-Disposition"]
    loaded = plistlib.loads(profile.body)
    assert loaded["PayloadType"] == "Configuration"
    assert loaded["PayloadIdentifier"].startswith("local.simcoach.second-screen.")
    payload = loaded["PayloadContent"][0]
    assert payload["PayloadType"] == "com.apple.security.root", "the payload type a root goes in"
    assert payload["PayloadContent"] == der.body, "the profile carries the same certificate"
    # the same certificate twice is the same profile (installing it again replaces it)
    assert second_screen.certificate_profile(pair[0]) == profile.body
    # a listener with no certificate has nothing to install, and says so with a 404 like every other
    # route it does not have; the token still comes first
    plain = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: a_drive())
    for path in ("/setup.crt", "/setup.cer", "/setup.mobileconfig"):
        assert plain.handle("GET", f"{path}?t={TOKEN}", DRIVER).status == 404, path
        assert plain.handle("GET", f"{path}?t=nonsense", DRIVER).status == 401, path


def test_the_pairing_page_offers_the_install_that_each_device_has(tmp_path):
    """The page is where the driver sets this up, so the two installs are links on it, and the sentence
    that used to say "set the device's own timeout" is gone — the app's job is to hold the screen."""
    pair = _certificate(tmp_path)
    if pair is None:
        pytest.skip("openssl is not installed here")
    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: a_drive(),
                                        certificate=pair)
    page = screen.handle("GET", f"/pair?t={TOKEN}", "127.0.0.1").body.decode("utf-8")
    assert f"/setup.mobileconfig?t={TOKEN}" in page
    assert f"/setup.cer?t={TOKEN}" in page
    assert "Profile Downloaded" in page and "Certificate Trust Settings" in page
    assert "Install a certificate" in page
    for word in ("Auto-Lock", "Screen timeout", "device timeout"):
        assert word not in page, word
    # and with no certificate the page says how to make one, in the one command the console prints too
    plain = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: a_drive())
    page = plain.handle("GET", f"/pair?t={TOKEN}", "127.0.0.1").body.decode("utf-8")
    assert "make_certificate()" in page
    assert "http" in page and "Auto-Lock" not in page


# ------------------------------------------------------------------- what a device is really holding
# v0.3.34, the second half of the rig's item 2: *"The page must show what really holds the screen …
# and send that state in the poll, so /api/second-screen reads it without asking the driver."* The page
# sends `?hold=` with the poll it already makes; the listener records it per peer and reports it here.
def test_a_page_tells_the_listener_what_holds_its_screen():
    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: a_drive())
    hold = screen.facts()["hold"]
    assert hold["by"] is None and hold["holds_screen"] is False, "no page has said anything yet"
    assert "cannot see a device's screen" in hold["note"]

    screen.handle("GET", f"/api/live/state?t={TOKEN}&hold=wake%20lock", "192.168.1.60")
    hold = screen.facts()["hold"]
    assert hold["by"] == "wake lock" and hold["peer"] == "192.168.1.60"
    assert hold["holds_screen"] is True
    # a second device, holding only the clip: both are named, the freshest hold is the one reported
    screen.handle("GET", f"/api/live/state?t={TOKEN}&hold=clip", "192.168.1.61")
    hold = screen.facts()["hold"]
    assert hold["by"] == "clip" and hold["peer"] == "192.168.1.61"
    assert {row["peer"] for row in hold["devices"]} == {"192.168.1.60", "192.168.1.61"}
    # one device saying "nothing" does not cancel another device's hold: `by` is the freshest report
    # that names a hold, and `devices` is where a rig with both a tablet and a phone reads each one
    screen.handle("GET", f"/api/live/state?t={TOKEN}&hold=", "192.168.1.61")
    hold = screen.facts()["hold"]
    assert hold["by"] == "wake lock" and hold["peer"] == "192.168.1.60"
    assert {row["peer"]: row["by"] for row in hold["devices"]} == {"192.168.1.60": "wake lock",
                                                                  "192.168.1.61": ""}
    # and when nobody holds, the freshest report is the answer — `""`, a report and not silence
    screen.handle("GET", f"/api/live/state?t={TOKEN}&hold=", "192.168.1.60")
    assert screen.facts()["hold"]["by"] == ""
    assert screen.facts()["hold"]["holds_screen"] is False
    # a word this file has never heard of is "nothing", not a hold
    screen.handle("GET", f"/api/live/state?t={TOKEN}&hold=magic", "192.168.1.61")
    assert screen.facts()["hold"]["by"] == ""


def test_the_listener_answers_with_the_newest_report_not_the_smallest_age():
    """The rig's fault 4 (v0.3.35): *"`test_a_page_tells_the_listener_what_holds_its_screen` expects
    `clip` and gets `wake lock`: the listener keeps an older report over a newer one."*

    On Windows `time.monotonic()` advances in the **15.625 ms timer tick**, so two reports inside one
    tick carry the same `at` — and the old rule (the smallest age, ties broken by the sorted peer) then
    answered with the *first* device's report. `seq` is the report's own order, so "newest" is exact.
    """
    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: a_drive())
    screen.note_hold("wake lock", peer="192.168.1.60")
    screen.note_hold("clip", peer="192.168.1.61")
    assert screen.facts()["hold"]["by"] == "clip"
    #: what the Windows clock does to two reports inside one tick
    for seen in screen._holds.values():
        seen["at"] = screen._holds["192.168.1.60"]["at"]
    hold = screen.facts()["hold"]
    assert hold["by"] == "clip" and hold["peer"] == "192.168.1.61", hold
    assert hold["devices"][0]["seq"] != hold["devices"][1]["seq"], "the order is a number, not a clock"


def test_a_page_that_stops_polling_stops_being_believed():
    """The report rides the poll, so it is only as good as the poll's own interval: a page that closed,
    slept or was killed is not holding anything, and the listener says so instead of repeating the last
    thing it was told. Three polls (6 s) is the line."""
    screen = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: a_drive())
    screen.handle("GET", f"/api/live/state?t={TOKEN}&hold=wake%20lock", "192.168.1.60")
    assert screen.facts()["hold"]["holds_screen"] is True
    later = screen.hold_report(now=time.monotonic() + second_screen.HOLD_STALE_S + 1.0)
    assert later["by"] is None and later["holds_screen"] is False
    assert later["devices"][0]["fresh"] is False
    # and a fresh poll brings it back
    screen.handle("GET", f"/api/live/state?t={TOKEN}&hold=clip", "192.168.1.60")
    assert screen.facts()["hold"]["by"] == "clip"
