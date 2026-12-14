"""Two of the rig's page findings from 2026-12-02: G36 (the Lines hover readout) and G35e (no PB on a
SimHub Lines tab), plus G35f's rule that a test finds its drive the way the rig does.

* **G36, the driver's decision:** the Lines readout was a line **under** the map. On the rig it sat
  at y = 982 in an 875 px window, below the window, and the wheel zooms the map, so the driver could
  not read it: "when i hover it does nothing". It is now a **floating box beside the cursor**, the
  same look as the Graphs hover box (about 88 % opaque, no blur — G12's rule), and the line under the
  map is gone. `tests/test_l14_page_scripts.py` still executes the hover and fails on any throw.
* **G35e:** a SimHub drive records no x/z, so its Lines tab has no line to draw (B7). The page now
  says **where the all-time best's line is** (the folder that recorded positions) instead of leaving
  the driver with a missing PB and no reason.
"""

from __future__ import annotations

import pathlib
import re

import pytest

from core import serve
from real_drives import drive, require

#: The drives, found the one way this project finds a drive (rig `sessions/` or the app folder's
#: `.scratch/`) — the rule G35f asks for, applied here from the start.
NATIVE = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")


def _client(folder, monkeypatch):
    from fastapi.testclient import TestClient

    require(folder, "the drive this test reads")
    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    client = TestClient(serve.app)
    session_id = folder.name
    yield client, session_id
    serve._REPORT_CACHE.clear()


@pytest.fixture()
def native(monkeypatch):
    yield from _client(NATIVE, monkeypatch)


@pytest.fixture()
def simhub(monkeypatch):
    yield from _client(SIMHUB, monkeypatch)


def test_the_lines_readout_is_a_floating_box_beside_the_cursor(native) -> None:
    """G36: a positioned box inside the map's own wrapper, shown and placed by the hover."""
    client, session_id = native
    page = client.get(f"/session/{session_id}?tab=lines").text
    assert "<div class='linemapwrap'>" in page, "the map has no wrapper for the box to sit in"
    assert "<div id='lineinfo' class='linehover'>" in page
    assert ".linehover { position: absolute;" in page, "the box is not positioned beside the cursor"
    assert "opacity: .88" in page, "the box does not follow G12's 88 % rule"
    # ...and the hover fills it and places it, instead of writing a line under the map
    assert "info.style.display = 'block'" in page
    assert "info.style.left = Math.max(4" in page
    assert "map.addEventListener('mouseleave'" in page, "the box never goes away"
    # the line under the map is gone: the element is the box, and it starts hidden
    assert "<div id='lineinfo' class='muted'>&nbsp;</div>" not in page


def test_a_simhub_lines_tab_says_where_the_pbs_line_is(simhub) -> None:
    """G35e: no x/z here, so no line — and the page names the folder that has one."""
    client, session_id = simhub
    page = client.get(f"/session/{session_id}?tab=lines").text
    assert "No x/z positions in this session" in page
    assert re.search(r"The all-time best — PB [0-9:.]+.*has a line in", page), \
        "the page does not say where the all-time best's line is"
    assert "recorded x/z" in page
