"""LOCAL FIX L77 (rig 2026-12-11): while a game runs, a page's ideal line is built in its own process.

A Lines page left open in the browser made the recording window build the line itself (about 12 s of
CPU, 79 -> 679 MB). The same bytes now come from `core.ideal_worker`; with no game nothing changes,
and a build that fails is said on the page instead of being built in the window after all.
"""

from __future__ import annotations

import subprocess

import pytest

from core import serve, warm


@pytest.fixture
def window(monkeypatch, tmp_path):
    """The driver's own window with a game running, over a folder of its own."""
    (tmp_path / "drive").mkdir()
    monkeypatch.setattr(serve, "SESSIONS_DIR", tmp_path)
    monkeypatch.setattr(serve, "_session_folder", lambda name: tmp_path / name)
    monkeypatch.setattr(serve, "_STARTED_BY_MAIN", True)
    monkeypatch.setattr(warm, "game_running", lambda: True)

    def never(*args, **kwargs):
        raise AssertionError("the window built the line itself")

    monkeypatch.setattr(serve, "session_ideal_fragment", never)
    return tmp_path


def test_with_a_game_the_worker_is_asked_for_the_pages_own_line(window, monkeypatch):
    asked = []

    def run(argv, **kwargs):
        asked.append(argv)
        out = next(a for a in argv if a.startswith("--out="))[len("--out="):]
        with open(out, "wb") as handle:
            handle.write("<script>the line – as built</script>".encode("utf-8"))
        return subprocess.CompletedProcess(argv, 0, stderr=b"")

    monkeypatch.setattr(subprocess, "run", run)
    assert serve.session_ideal_route("drive", lap=3, laps="2,3") == "<script>the line – as built</script>"
    argv = asked[0]
    assert "core.ideal_worker" in argv and f"--pool={window}" in argv
    assert "--session=drive" in argv and "--lap=3" in argv and "--laps=2,3" in argv


def test_a_build_that_fails_is_said_on_the_page(window, monkeypatch, capsys):
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(
        argv, 1, stderr=b"Traceback\nMemoryError: no room"))
    answer = serve.session_ideal_route("drive")
    assert "idealwait" in answer and "could not be built" in answer
    assert "MemoryError: no room" in capsys.readouterr().out


def test_a_build_that_never_ends_is_said_on_the_page(window, monkeypatch):
    def run(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", run)
    assert "could not be built" in serve.session_ideal_route("drive")


@pytest.mark.parametrize("main, game", [(True, False), (False, True)])
def test_without_a_game_or_outside_the_app_the_line_is_built_as_before(monkeypatch, main, game):
    monkeypatch.setattr(serve, "_STARTED_BY_MAIN", main)
    monkeypatch.setattr(warm, "game_running", lambda: game)
    monkeypatch.setattr(serve, "session_ideal_fragment", lambda *a, **k: "built here")
    assert serve.session_ideal_route("drive") == "built here"
