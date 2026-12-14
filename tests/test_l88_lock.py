"""LOCAL FIX L88 — `start.bat` installs exact versions with checksums (security review, finding 5).

`requirements.txt` keeps its ranges and its `# tests` section (G26, and the tests that read it); the
install itself is `requirements.lock`, written by `tools/lock_requirements.py` from that list and the
environment it was tested in, and installed with pip's `--require-hashes`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

REPO = Path(__file__).resolve().parent.parent
LOCK = REPO / "requirements.lock"
sys.path.insert(0, str(REPO / "tools"))
import lock_requirements  # noqa: E402

ENTRY = re.compile(r"^([A-Za-z0-9_.\-]+)==([^\s\\]+)((?:\s*\\\n\s+--hash=sha256:[0-9a-f]{64})+)", re.M)


def _entries() -> dict[str, tuple[str, list[str]]]:
    text = LOCK.read_text(encoding="utf-8")
    return {canonicalize_name(m.group(1)): (m.group(2), re.findall(r"sha256:([0-9a-f]{64})", m.group(3)))
            for m in ENTRY.finditer(text)}


def test_every_locked_package_is_exact_and_carries_checksums() -> None:
    text = LOCK.read_text(encoding="utf-8")
    entries = _entries()
    named = re.findall(r"^[A-Za-z0-9_.\-]+(?=[=<>!~ ])", text, re.M)
    assert len(entries) == len(named) >= 30, (len(entries), len(named))
    for name, (version, hashes) in entries.items():
        assert hashes, f"{name} has no checksum: --require-hashes would refuse the whole install"
        assert len(set(hashes)) == len(hashes), name


def test_everything_requirements_txt_names_is_locked_inside_its_range() -> None:
    entries = _entries()
    roots = lock_requirements._roots((REPO / "requirements.txt").read_text(encoding="utf-8"))
    assert roots
    for requirement in roots:
        name = canonicalize_name(requirement.name)
        assert name in entries, f"{requirement} is not in requirements.lock"
        assert requirement.specifier.contains(entries[name][0], prereleases=True), (
            f"requirements.lock pins {name}=={entries[name][0]}, outside {requirement}")


def test_the_lock_installs_no_parallel_runner() -> None:
    """The driver's condition (v0.3.34, `test_xdist_requirement.py`): the app's install never takes it."""
    assert not {"pytest-xdist", "execnet"} & set(_entries())


def test_the_lock_matches_the_environment_it_was_tested_in() -> None:
    """A package upgraded without running the tool again is a lock that no longer says what runs."""
    pins = lock_requirements.closure(
        lock_requirements._roots((REPO / "requirements.txt").read_text(encoding="utf-8")))
    locked = {name: version for name, (version, _hashes) in _entries().items()}
    assert locked == pins, {name: (pins.get(name), locked.get(name))
                            for name in set(pins) | set(locked) if pins.get(name) != locked.get(name)}


def test_start_bat_installs_the_lock_with_checksums_and_stops_without_it() -> None:
    text = (REPO / "start.bat").read_text(encoding="ascii")
    install = [line for line in text.splitlines() if "pip install" in line]
    assert len(install) == 1, install
    assert "--require-hashes" in install[0] and "-r requirements.lock" in install[0], install[0]
    assert "requirements.txt" not in install[0], "the loose list is not what an install takes"
    assert 'if not exist "requirements.lock" goto nolock' in text
    assert ":nolock" in text and "nothing was installed" in text


def test_the_release_gate_asks_for_the_lock() -> None:
    from installer.release_check import _required_for

    assert "requirements.lock" in _required_for("sim-coach-v0.3.36.zip")
    assert "requirements.lock" not in _required_for("sim-coach-v0.3.35.zip")
