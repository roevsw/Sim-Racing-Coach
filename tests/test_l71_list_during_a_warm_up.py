"""LOCAL FIX L71 (rig 2026-12-11): the session list during a warm-up, and what a window keeps of it.

Two things, measured on the 40-drive copy with an empty store and the warm-up running:

* `/api/sessions` worked every drive out on the request (9.29 s, the first one). It now answers the
  way History does: inside `stored_only`, so a drive the warm-up has not reached is answered from its
  own `session.json` and marked `updating` (0.21 s).
* a fold of a SimHub copy's rows onto its native record (`laps.pb.record_answers`) was remembered
  under the folder's key even when it was made from such provisional rows. The key does not change
  when the reader's answer arrives, so a window that had shown the list during a warm-up went on
  showing 13 copies with `no reader in this build` rows, unmarked, until it was restarted.
"""

from __future__ import annotations

import json

from core import serve
from core import session as core_session
from laps import pb


def _folder(tmp_path):
    folder = tmp_path / "sessions" / "2026-01-01_0000_ams2_ring_car"
    (folder / "laps").mkdir(parents=True)
    (folder / "session.json").write_text(json.dumps({"laps": [], "source": "simhub"}), encoding="utf-8")
    (folder / "laps" / "lap_001.colz").write_bytes(b"a lap file: the folder is a drive")
    return folder


def test_a_fold_made_while_answers_are_provisional_is_not_remembered(tmp_path, monkeypatch):
    folder = _folder(tmp_path)
    monkeypatch.setattr(pb, "record_laps", lambda *args, **kwargs: None)
    pb._RECORD_ANSWERS.clear()
    monkeypatch.setattr(core_session, "stored_ok", lambda: True)
    assert pb.record_answers(folder, {"lap_details": []}, folders=[folder]) == {}
    assert not pb._RECORD_ANSWERS, "a fold built on a provisional answer was kept for later asks"
    monkeypatch.setattr(core_session, "stored_ok", lambda: False)
    assert pb.record_answers(folder, {"lap_details": []}, folders=[folder]) == {}
    assert len(pb._RECORD_ANSWERS) == 1, "outside a warm-up the fold is remembered as before"
    pb._RECORD_ANSWERS.clear()


def test_the_session_list_is_asked_the_way_history_is(tmp_path, monkeypatch):
    folder = _folder(tmp_path)
    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    seen: list[bool] = []
    monkeypatch.setattr(serve, "summary",
                        lambda path: seen.append(core_session.stored_only_now()) or {"session_id": path.name})
    assert [row["session_id"] for row in serve.list_sessions()] == [folder.name]
    assert seen == [True], "the list did not ask inside stored_only"
