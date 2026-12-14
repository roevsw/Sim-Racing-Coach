"""G54 — the Lines page goes out **before** its ideal, and asks for it.

The rig's v0.3.29 check (2026-12-07, item 4): after a drive the new drive's Lines took **9.0 s** and
**23.2 s with the ideal** — **35.9 s** the second time — and after an install the first Nordschleife
Lines with the ideal took **127.4 s**, the page blank until it finished. The cause was the shape of
the request: `?withideal=1` made the page's **own** answer build the splice (`build_line` reads every
lap the ideal's sectors were measured on — sixteen of them on the Nordschleife), so nothing painted
until it was done.

So the page is sent with the laps and the ideal's row saying `building the ideal…`, and the second
half — the same bytes `GET /session/<id>/ideal` answers with — is fetched and pushed by the page's own
script (`core.serve_tabs._ideal_fetch_js`, `_ideal_push_js`). `SIMCOACH_IDEAL_DEFERRED=0` builds it
inline again; both paths are pinned here, and so is the kept chunk that must not hand one mode's bytes
to the other.
"""

from __future__ import annotations

import pytest

from core import serve_tabs

#: The page-first fixture and its two-chunk reader: the page as the browser receives it.
from test_g54_page_first import _chunks  # noqa: E402
from test_g44_ideal_line import _clear, _client, _page  # noqa: E402


@pytest.fixture(autouse=True)
def _default_mode(monkeypatch):
    """Every test starts in the shipped mode; a test that needs the old path sets it itself."""
    monkeypatch.delenv(serve_tabs.IDEAL_DEFERRED_SETTING, raising=False)
    _clear()
    yield
    _clear()


def _corner(tmp_path):
    """The fixture `test_g54_page_first.py` builds: two laps, one ideal that can be spliced from both."""
    from test_g54_page_first import _two_drives

    _base, corner, straight = _two_drives(tmp_path)
    return corner, straight


def test_the_page_is_sent_with_the_note_and_no_line(tmp_path, monkeypatch) -> None:
    """The shell carries the note in the ideal's own row; the tail carries the fetch, not the splice."""
    corner, _straight = _corner(tmp_path)
    _clear()
    client = _client(monkeypatch, corner.parent)
    parts = _chunks(client, f"/session/{corner.name}?tab=lines&withideal=1")
    page = "".join(parts)
    assert serve_tabs.IDEAL_WAITING in page, "the ideal's row does not say what the page is waiting for"
    assert "id='idealwait'" in page or 'id="idealwait"' in page, "the note has no slot to sit in"
    assert "LINES.laps.push(" not in page, "the page still carries the ideal's line inline"
    tail = parts[-1]
    assert "fetch(url" in tail and f"/session/{corner.name}/ideal" in tail, tail[:300]


def test_the_answer_the_page_fetches_is_the_line_it_used_to_carry(tmp_path, monkeypatch) -> None:
    """`GET /session/<id>/ideal` is the splice, with the push the page runs — the same entry."""
    corner, _straight = _corner(tmp_path)
    _clear()
    client = _client(monkeypatch, corner.parent)
    fragment = client.get(f"/session/{corner.name}/ideal")
    assert fragment.status_code == 200
    text = fragment.text
    assert "LINES.laps.push(" in text, "the ideal's address does not answer with the push"
    assert '"ideal": true' in text or '"ideal":true' in text, "the entry is not the ideal's"


def test_the_inline_path_is_still_there_for_a_measurement(tmp_path, monkeypatch) -> None:
    """`SIMCOACH_IDEAL_DEFERRED=0`: the page carries the line again — the path the rig measured."""
    monkeypatch.setenv(serve_tabs.IDEAL_DEFERRED_SETTING, "0")
    corner, _straight = _corner(tmp_path)
    _clear()
    client = _client(monkeypatch, corner.parent)
    parts = _chunks(client, f"/session/{corner.name}?tab=lines&withideal=1")
    page = "".join(parts)
    assert "LINES.laps.push(" in page, "the inline path built nothing"
    assert "fetch(url" not in page, "the inline path also emitted the fetch"
    assert serve_tabs.IDEAL_WAITING in page, "the note is in the shell either way (the tail clears it)"


def test_the_kept_chunk_does_not_hand_one_mode_to_the_other(tmp_path, monkeypatch) -> None:
    """Two requests, the switch flipped between them: each answers with its own bytes.

    The tail is kept under a chunk key (`core.serve.ideal_chunk_key`); before v0.3.30 the mode was not
    part of that key, so turning the setting off returned the deferred script and a measurement read
    the wrong path while looking at the right number.
    """
    corner, _straight = _corner(tmp_path)
    _clear()
    client = _client(monkeypatch, corner.parent)
    deferred = "".join(_chunks(client, f"/session/{corner.name}?tab=lines&withideal=1"))
    monkeypatch.setenv(serve_tabs.IDEAL_DEFERRED_SETTING, "0")
    inline = "".join(_chunks(client, f"/session/{corner.name}?tab=lines&withideal=1"))
    monkeypatch.delenv(serve_tabs.IDEAL_DEFERRED_SETTING)
    again = "".join(_chunks(client, f"/session/{corner.name}?tab=lines&withideal=1"))
    assert "fetch(url" in deferred and "LINES.laps.push(" not in deferred
    assert "LINES.laps.push(" in inline and "fetch(url" not in inline
    assert again == deferred, "the deferred chunk was not kept, or was overwritten by the inline one"


def test_the_fetch_script_names_the_page_s_own_laps(tmp_path, monkeypatch) -> None:
    """The fetched line is spliced from the laps the page was asked for: `location.search` travels."""
    corner, _straight = _corner(tmp_path)
    _clear()
    client = _client(monkeypatch, corner.parent)
    parts = _chunks(client, f"/session/{corner.name}?tab=lines&withideal=1&laps=1")
    tail = parts[-1]
    assert "window.location.search" in tail, (
        "the fetch does not forward the page's query, so the line would be spliced from the default "
        f"laps: {tail[:300]}")
