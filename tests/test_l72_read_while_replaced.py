"""LOCAL FIX L72 (rig 2026-12-11): a JSON read waits out the instant Windows is replacing the file.

The recorder rewrites `session.json` by replacing it, and Windows refuses to open a file while that
replace is in flight. The writer retried; the reader did not, so a read at that instant failed —
measured with one thread replacing and one reading: 321 and 290 refused reads in 325 and 330
replacements, none after the fix. A file that stays refused still raises, and a missing file is not
waited for.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import session


def _refuse(monkeypatch, times: int) -> list[int]:
    real = Path.read_text
    calls = [0]

    def read_text(self, *args, **kwargs):
        calls[0] += 1
        if calls[0] <= times:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(session, "READ_HELD_DELAY_S", 0.0)
    return calls


def test_a_read_refused_for_an_instant_is_asked_again(tmp_path, monkeypatch):
    path = tmp_path / "session.json"
    path.write_text(json.dumps({"laps": [1, 2]}), encoding="utf-8")
    calls = _refuse(monkeypatch, 3)
    assert session.read_json(path) == {"laps": [1, 2]}
    assert calls[0] == 4


def test_a_file_that_stays_refused_still_raises(tmp_path, monkeypatch):
    path = tmp_path / "session.json"
    path.write_text("{}", encoding="utf-8")
    calls = _refuse(monkeypatch, 10_000)
    with pytest.raises(PermissionError):
        session.read_json(path)
    assert calls[0] == session.READ_HELD_ATTEMPTS


def test_a_missing_file_is_not_waited_for(tmp_path):
    with pytest.raises(FileNotFoundError):
        session.read_json(tmp_path / "nothing.json")
