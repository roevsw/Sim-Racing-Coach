"""The tools that have to work on the driver's PC, and the two files that failed there.

Every check below is a thing that broke on the rig's Windows and passed on this machine, so each one
is written against the cause and not against the symptom:

* `python -m tools.overlay.make` wrote `\\r\\n` on Windows, and the shipped-file test then failed on a
  file that was right (`b'\\n' != b'\\r'`): the generator now names the newline it writes, and every
  writer under `tools/overlay/` is held to that;
* `python -m tools.overlay.ncalc --check` printed `◄` and died — `UnicodeEncodeError: 'charmap' codec
  can't encode character '\\u25c4'` — on a console that is not UTF-8, which is the driver's console
  unless the driver changed it. The command reconfigures its stdout, and the test runs it in a child process
  whose stdout is cp1252, which is the fault itself;
* `installer/release_check.py --tree` scanned MSBuild's own `simhub\\obj\\Release\\*.g.cs` and reported
  46 "bad escape" problems on any PC that had built the plugin. The gate skips the build's folders,
  and the test proves it still catches a bad escape outside them;
* `core/overlay_feed.py` imported `core.serve` when nobody handed it a state reader or a sessions
  folder. A window started as `__main__` then loaded a second copy of the server. The two fallbacks
  are gone and the test says the module cannot reach the server at all.

Run: `python -m pytest tests/test_windows_tools.py`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
OVERLAY_TOOLS = REPO / "tools" / "overlay"

#: A dashboard whose corner arrow is `◄`: what `--check` prints, and what a cp1252 console cannot.
ARROW_DASHBOARD = REPO / "simhub" / "overlay" / "Sim Coach overlay.djson"

#: A C# line MSBuild's generated page carries and the release gate reads as a bad escape.
GENERATED = 'x = "\\P";\n'


# ------------------------------------------------------------------- (a) the line endings a diff shows
def test_the_overlay_generator_names_the_newline_it_writes(monkeypatch, tmp_path) -> None:
    """`Path.write_text` writes `\\r\\n` on Windows and `\\n` here, so the shipped file stopped matching.

    The rig's failure was `test_the_shipped_overlay_is_the_file_the_generator_writes`, `b'\\n' != b'\\r'`
    on a file the generator had just written correctly for Windows. A file SimHub reads may have
    either ending; what the tree compares is the one the generator states.
    """
    from tools.overlay import dash, design

    seen: list[object] = []
    original = Path.write_text

    def record(self, data, *args, **kwargs):
        seen.append(kwargs.get("newline", "<missing>"))
        return original(self, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", record)
    written = dash.write(design.LAYOUTS[0], tmp_path)
    assert len(written) == 2, written
    assert seen == ["\n", "\n"], f"a writer did not name its newline: {seen}"


def test_every_writer_under_the_overlay_tools_names_its_newline() -> None:
    """A new writer that forgets is the same fault again, on a file nobody looks at until the rig."""
    writers = 0
    for path in sorted(OVERLAY_TOOLS.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        for match in re.finditer(r"write_text\((.*?)\)\s*$", source, re.S | re.M):
            writers += 1
            assert "newline=" in match.group(1), \
                f"{path.name}: write_text without newline=: {match.group(0).strip()[:70]}"
    assert writers >= 5, "the writers were found at all"


# --------------------------------------------------------- (b) the corner arrow on a cp1252 console
def test_the_check_command_runs_on_a_console_that_is_not_utf8() -> None:
    """The rig's console is cp1252; `--check` prints `◄`, and the command died instead of checking.

    Run in a child process whose stdout encoding is cp1252 — the fault, not a description of it — and
    read its output back as UTF-8: the arrow has to be there and the exit code has to be the file's
    own verdict (0, the corner layout is right), not a traceback's.
    """
    completed = subprocess.run(
        [sys.executable, str(OVERLAY_TOOLS / "ncalc.py"), "--check", str(ARROW_DASHBOARD)],
        cwd=str(REPO), capture_output=True, timeout=300,
        env=dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONPATH=str(REPO)))
    said = completed.stdout.decode("utf-8", "replace")
    assert b"UnicodeEncodeError" not in completed.stderr, completed.stderr.decode("utf-8", "replace")
    assert completed.returncode == 0, (completed.returncode, said[-500:])
    assert "◄" in said, said[-500:]


def test_the_arrow_is_in_the_dashboard_the_test_above_runs() -> None:
    """A file with no arrow in it would make the test above pass for the wrong reason.

    The JSON escapes it (`\\u25c4`), and the command prints the character the formula evaluates to.
    """
    body = ARROW_DASHBOARD.read_text(encoding="utf-8-sig")
    assert "\\u25c4" in body.lower() or "◄" in body, "the dashboard has the left arrow in it"
    assert "CornerDirection" in body


# ------------------------------------------------------------------ (c) the release gate and MSBuild
REQUIRED_FILES = ("CONTRACT.md", "CHANGELOG.md", "README.md", "requirements.txt", "requirements.lock",
                  "start.bat", "check.bat", "recover.bat", "dump.bat", "replay.bat", "simcoach.bat")


def _fake_tree(root: Path) -> Path:
    """A tree the gate accepts: every required file, and the batch files ending the way cmd needs."""
    for name in REQUIRED_FILES:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"rem nothing\r\n" if path.suffix in (".bat", ".cmd") else b"")
    return root


def test_the_release_gate_reads_no_file_msbuild_wrote(tmp_path) -> None:
    """`simhub\\obj\\Release\\SettingsPage.g.cs` is MSBuild's half of a page: 46 "bad escape" hits.

    The folder is git-ignored and no release is made of it, but every PC that has built the plugin has
    it, so the gate failed on the driver's machine and passed on a fresh unzip.
    """
    from installer.release_check import check_tree

    root = _fake_tree(tmp_path)
    for folder in ("obj", "bin"):
        generated = root / "simhub" / folder / "Release" / "SettingsPage.g.cs"
        generated.parent.mkdir(parents=True, exist_ok=True)
        generated.write_text(GENERATED, encoding="utf-8")
    assert check_tree(root) == []


def test_the_release_gate_still_catches_a_bad_escape_outside_the_build_folders(tmp_path) -> None:
    """Skipping the build's folders must not skip the check: the same line in a source file fails."""
    from installer.release_check import check_tree

    root = _fake_tree(tmp_path)
    source = root / "simhub" / "OverlayJson.cs"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(GENERATED, encoding="utf-8")
    problems = check_tree(root)
    assert any("bad escape" in problem for problem in problems), problems


# --------------------------------------------------------- (d) the feed cannot load the server twice
def test_the_overlay_feed_cannot_reach_the_server_module() -> None:
    """The two `from core import serve` fallbacks are gone, and they cannot come back unnoticed.

    A window started as `__main__` imported `core.overlay_feed` next to `core.serve`, so the server
    module was loaded twice and the feed read a second copy's constants. The feed now takes its state
    reader and its sessions folder from the app that starts it, and a reader that forgets is an error
    at the call and not a second copy at run time.
    """
    from core import overlay_feed

    source = Path(overlay_feed.__file__).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(?:from core import serve|import core\.serve)\b", source, re.M), \
        "the feed imports the server again"
    with pytest.raises(TypeError):
        overlay_feed.start()                              # no state reader: not this module's job
    feed = overlay_feed.Feed(lambda: {})                  # and no sessions folder is a folder-less feed
    assert feed.sessions_folder() is None
    feed.refresh()
    answer = feed.answer()
    assert answer["ready"] is True and answer["reference"] is None


def test_importing_the_feed_does_not_import_the_server() -> None:
    """The import itself is the fault: a child process that imports the feed must not have the server."""
    script = ("import sys, core.overlay_feed as feed\n"
              "feed.Feed(lambda: {}).sessions_folder()\n"
              "print('core.serve' in sys.modules)\n")
    completed = subprocess.run([sys.executable, "-c", script], cwd=str(REPO), capture_output=True,
                               timeout=300, env=dict(os.environ, PYTHONPATH=str(REPO)))
    assert completed.returncode == 0, completed.stderr.decode("utf-8", "replace")[-800:]
    assert completed.stdout.decode("utf-8").strip() == "False", completed.stdout


def test_a_feed_without_a_sessions_folder_answers_without_a_drive() -> None:
    """A folder-less feed is a state the overlay can draw: every block says it has nothing yet."""
    from core import overlay_feed

    feed = overlay_feed.Feed(lambda: {"recording": True, "session_id": None})
    feed.refresh()
    answer = feed.answer()
    assert answer["lap"]["dist_m"] is None and answer["map"]["live"] is None
    assert json.dumps(answer)                            # plain JSON, every time
