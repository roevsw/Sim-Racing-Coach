"""LOCAL FIX L69 (rig 2026-12-11): deleting a drive removes the drive's own store folder too.

The app's Delete removed the session folder and left `.cache/facts/<identity>` behind. On the rig,
deleting two sessions left two such folders, and the 23 leftover store folders moved out on
2026-12-11 were the same thing. The folder goes with the drive; another drive's store is not
touched; and the answer says what happened to it.
"""

from __future__ import annotations

from laps import facts
from tests.test_g17_import import _client, _small_session


def test_delete_removes_the_drives_store_folder_and_no_other(monkeypatch, tmp_path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    src = _small_session(tmp_path)
    assert client.get(f"/session/{src.name}").status_code == 200     # the page stores its records
    store = facts.directory() / facts.drive_identity(src)
    assert store.is_dir() and any(store.iterdir()), "the fixture stored nothing: the test proves nothing"
    other = facts.directory() / "2020-01-01_0000_ams2_other_car-0123456789"
    other.mkdir(parents=True)
    (other / "facts.scb").write_bytes(b"another drive's records")

    answer = client.post(f"/api/sessions/{src.name}/delete")
    assert answer.status_code == 200, answer.text
    assert answer.json()["store_removed"] == store.name
    assert not src.exists() and not store.exists(), "the deleted drive's store folder stayed behind"
    assert (other / "facts.scb").read_bytes() == b"another drive's records"


def test_a_folder_that_is_not_this_drives_store_is_left_and_said(tmp_path) -> None:
    from core import serve

    stranger = tmp_path / "somewhere" / "not-the-store"
    stranger.mkdir(parents=True)
    answer = serve._drop_drive_store(stranger, "2026-01-01_0000_ams2_ring_car")
    assert "store_left" in answer and stranger.is_dir()
    assert "store_left" in serve._drop_drive_store(None, "x")
