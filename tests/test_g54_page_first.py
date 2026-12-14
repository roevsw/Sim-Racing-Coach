"""v0.3.30 — the ideal's wait is said, and the page comes before the sweep's own work.

The rig (2026-12-07, the specification §2), the two things the driver asked for:

* **the laps keep showing while the ideal loads**, with a short *"building the ideal…"* note where
  the ideal's legend row is — no new button, no moved element. The page already arrives in two parts
  (`tests/test_page_first.py` pins that), so what was missing is the sentence: the ideal's row
  appeared complete and its line simply was not there yet, and a build the rig measures at 23-36 s
  while the warm-up runs looked like a page that had failed;
* **a page the driver opens comes before the warm-up's own work.** The rig's numbers for one click:
  Lines **9.0 s**, with the ideal **23.2 s** and then **35.9 s**, and *"the warm-up was still running
  8 minutes later; then the pages were 1.3-1.5 s"*. The sweep is a process at idle priority and
  holds no lock a page wants; what it holds is the machine, and the same work — `build_line`, the
  sixteen laps' traces, the same disk.

What this file pins, in that order:

1. **the note** is in the ideal's legend row, in the row's own number slot, and the second part's
   script fills that slot with the ideal's clock when the line arrives — and clears it when the line
   could not be drawn after all, so it never sticks;
2. **the mark**: a page writes `.cache/warm/page.json` while it builds and clears it in a `finally`;
   a mark whose pid is gone, or one older than `PAGE_STALE_S`, is not a page (a killed server must
   not pause the sweep for ever); a finished page lingers `PAGE_LINGER_S`, because the driver's visit
   is a burst of pages; a mark raised *by the sweep itself* is a no-op, or the sweep would stop on its
   own render;
3. **the sweep yields to it** — `wait_for_page` between its items, counted in its own report
   (`page_waits`, `waited_s`), and switched off by `SIMCOACH_PAGE_FIRST=0` (the rig's A/B);
4. **the ideal has its own address** (`GET /session/<id>/ideal`): the page's second half and nothing
   else, `GET` only, from the same kept chunk;
5. **and the sweep fills the chunk the page reads** — after `warm_laps(pages=True)` the page's own
   render builds no line at all.

Every fixture is a synthetic drive (`ingest.synthetic`), so the file runs on the rig without its 2 GB
of drives.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest
from real_drives import drive, needs

from analysis import theory
from core import ideal_overlay as overlay
from core import memory, serve, serve_tabs, verdicts, warm
from ingest.synthetic import simulate
from test_g44_ideal_line import CORNER, RING, _clear, _client, _conditions, _page, _write

#: The note the shell puts in the ideal's legend row (`core.serve_tabs.IDEAL_WAITING`). Read through
#: `getattr` so this file **runs** on the commit before the note existed and fails on what it says,
#: which is what a test for a page must do — an import error at collection says nothing about a page.
WAITING = getattr(serve_tabs, "IDEAL_WAITING", "building the ideal\u2026")


# ------------------------------------------------------------------------------------------------ fixtures
@pytest.fixture(autouse=True)
def store(tmp_path):
    """Every store in a folder of this test's own — never the app folder's `.cache`."""
    previous_sessions = serve.SESSIONS_DIR
    previous_claims = warm.claim_directory()
    theory.set_store_directory(tmp_path / "theory")       # also points `laps.facts` at tmp_path
    verdicts.set_directory(tmp_path / "verdicts")
    warm.set_claim_directory(tmp_path / "warm")
    serve.set_ideal_chunk_directory(tmp_path / "chunks")
    yield tmp_path
    theory.set_store_directory(None)
    verdicts.set_directory(None)
    warm.set_claim_directory(None)
    serve.set_ideal_chunk_directory(None)
    serve.SESSIONS_DIR = previous_sessions
    del previous_claims
    serve._REPORT_CACHE.clear()
    memory.forget_all()


def _two_drives(tmp_path) -> tuple[Path, Path, Path]:
    """Two native drives of one car and track whose best sectors cross — the G44 fixture, smallest."""
    base = tmp_path / "sessions"
    base.mkdir()
    corner = _write(base, simulate(RING, laps=2, hz=20.0, **CORNER),
                    date_utc="2026-12-01T10:00:00Z")
    straight = _write(base, simulate(RING, laps=2, hz=20.0,
                                     v_max_kmh=300.0, brake_g=0.35, accel_g=0.55, lat_g=1.45),
                      date_utc="2026-12-01T12:00:00Z")
    _conditions(corner, label="dry", temp_band="cold")
    _conditions(straight, label="dry", temp_band="cold")
    _clear()
    return base, corner, straight


def _chunks(client, url: str) -> list[str]:
    """The page as the browser receives it: its chunks, in order."""
    parts: list[str] = []
    with client.stream("GET", url) as response:
        assert response.status_code == 200
        for chunk in response.iter_text():
            parts.append(chunk)
    return parts


def _counted_build(monkeypatch) -> dict:
    """Count `core.ideal_overlay.build_line` — the ideal's expensive half."""
    seen = {"n": 0}
    original = overlay.build_line

    def counted(*args, **kwargs):
        seen["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(overlay, "build_line", counted, raising=True)
    return seen


# ------------------------------------------------------------------ 1. the note, in the row's own slot
def test_the_ideal_row_says_what_the_page_is_waiting_for(tmp_path, monkeypatch):
    """The shell's ideal row carries the note; the second part's script fills the slot with the clock.

    The row keeps its place and its colour (the driver's rule for displays: no moved element), and
    the words that arrive with the line are the same clock the Report prints.
    """
    base, corner, _straight = _two_drives(tmp_path)
    client = _client(monkeypatch, base)
    shell, tail = _chunks(client, f"/session/{corner.name}?tab=lines&withideal=1")

    # the row is the legend's own, and the note is inside it, where its numbers go
    assert "<span class='legenditem ideallegend'" in shell
    row = shell[shell.index("<span class='legenditem ideallegend'"):]
    row = row[:row.index("</span></span>") + len("</span></span>")]
    assert WAITING in row, "the ideal's row does not say what it is waiting for"
    assert "id='idealwait'" in row and "class='muted idealwait'" in row
    # the tick box is the page's control and keeps its own label, clock and all: the note is the
    # legend's, so the driver never loses the number the driver was asking to draw
    ideal = overlay.ideal_lap(corner)
    assert ideal is not None
    assert f"ideal {overlay._clock(ideal.time_s)}" in shell
    # v0.3.30: the page no longer carries the line — it carries the script that asks for it (the
    # rig's item 4: 23-36 s of splice inside the page's own request, and a blank page meanwhile).
    assert "fetch(url" in tail and f"/session/{corner.name}/ideal" in tail, tail[:300]
    assert "LINES.laps.push(" not in "".join((shell, tail)), "the line still arrives with the page"
    # ... and the answer it asks for replaces the note with the ideal's own clock, in the same slot
    fragment = client.get(f"/session/{corner.name}/ideal?tab=lines&withideal=1")
    assert "LINES.laps.push(" in fragment.text, "the address does not answer with the line"
    assert "getElementById('idealwait')" in fragment.text, "nothing fills the note's slot"
    assert overlay._clock(ideal.time_s) in fragment.text
    assert WAITING not in fragment.text


def test_a_line_that_cannot_be_drawn_clears_the_note(tmp_path, monkeypatch):
    """The splice read the laps and one had no x/z after all: the note goes, the sentence stays.

    Without this the driver's page would go on saying "building the ideal…" for ever — the one way a
    note like this can be worse than none.
    """
    base, corner, _straight = _two_drives(tmp_path)
    client = _client(monkeypatch, base)

    def nothing(*args, **kwargs):
        return {"ideal": {"added": False, "reason": "the line needs x/z and one lap has none"},
                "laps": []}

    monkeypatch.setattr(overlay, "with_ideal_line", nothing, raising=True)
    shell, tail = _chunks(client, f"/session/{corner.name}?tab=lines&withideal=1")
    assert WAITING in shell
    # v0.3.30: the page asks for the line, and the answer is where the failure is reported and the
    # note is cleared — a page that said "building the ideal…" for ever is the failure this prevents
    assert "fetch(url" in tail
    fragment = client.get(f"/session/{corner.name}/ideal?tab=lines&withideal=1")
    assert "the line needs x/z and one lap has none" in fragment.text
    assert "LINES.laps.push(" not in fragment.text, "a line was pushed for a drive with no line"
    assert "getElementById('idealwait')" in fragment.text and "textContent = ''" in fragment.text


# ------------------------------------------------------------------------------- 2. the mark itself
def test_a_page_is_marked_while_it_builds_and_clear_when_it_is_sent(tmp_path, monkeypatch):
    """`core.warm.page_state` says "a page is being built" for exactly the length of the build.

    Checked from inside `with_ideal_line`, which is the work the sweep would otherwise be doing in
    another process — the state is a file, so the sweep reads the same answer this reads.
    """
    base, corner, _straight = _two_drives(tmp_path)
    client = _client(monkeypatch, base)
    seen: dict[str, object] = {}
    real = overlay.with_ideal_line

    def watched(*args, **kwargs):
        seen["during"] = warm.page_state()
        return real(*args, **kwargs)

    monkeypatch.setattr(overlay, "with_ideal_line", watched, raising=True)
    # v0.3.30: the mark is about the **splice**, and the splice is the address's work now
    client.get(f"/session/{corner.name}/ideal?tab=lines&withideal=1")
    during = seen.get("during")
    assert isinstance(during, dict), "the page marked nothing while it built the line"
    assert during.get("busy") is True
    assert during.get("pid") == __import__("os").getpid()
    assert "ideal line" in str(during.get("what")), during
    after = warm.page_state()
    assert after is not None and after.get("busy") is False, "the page left its mark busy"


def test_a_mark_whose_process_is_gone_is_not_a_page(tmp_path):
    """The rig's own belt: a number in a file is not a process (`live_claim`'s rule)."""
    warm.page_path().parent.mkdir(parents=True, exist_ok=True)
    warm.page_path().write_text(json.dumps({"v": 1, "pid": 999_999, "at": time.time(),
                                            "busy": True, "what": "a page"}), encoding="utf-8")
    assert warm.page_state() is None and warm.page_busy() is False


def test_a_mark_from_before_the_stale_window_is_not_a_page(tmp_path):
    """A server killed between `page_started` and its `finally`: the mark stays, the sweep runs on."""
    warm.page_path().parent.mkdir(parents=True, exist_ok=True)
    warm.page_path().write_text(json.dumps({"v": 1, "pid": __import__("os").getpid(),
                                            "at": time.time() - warm.PAGE_STALE_S - 60,
                                            "busy": True, "what": "a page"}), encoding="utf-8")
    assert warm.page_state() is None


def test_a_page_that_just_finished_still_holds_the_sweep_for_a_second(tmp_path):
    """The driver's visit is a burst — Lines, then its tab, then the ideal — not one request."""
    with warm.serving_page("a page"):
        assert warm.page_busy() is True
    assert warm.page_state()["busy"] is False
    assert warm.page_busy() is True, "the sweep may start again between two pages of one visit"
    assert warm.page_busy(now=time.time() + warm.PAGE_LINGER_S + 1) is False


def test_nested_marks_are_one_page(tmp_path):
    """`ideal_plan` is called inside the Lines page: the inner mark must not clear the outer one."""
    with warm.serving_page("the page"):
        with warm.serving_page("the ideal"):
            assert warm.page_busy() is True
        assert warm.page_state()["busy"] is True, "the inner page cleared the outer page's mark"
    assert warm.page_state()["busy"] is False


def test_the_sweep_marks_nothing_of_its_own(tmp_path, monkeypatch):
    """A mark raised by the sweep would stop the sweep — inside it a mark is a no-op."""
    base, corner, _straight = _two_drives(tmp_path)
    seen: dict[str, object] = {}
    real = overlay.with_ideal_line

    def watched(*args, **kwargs):
        seen["during"] = warm.page_state()
        return real(*args, **kwargs)

    monkeypatch.setattr(overlay, "with_ideal_line", watched, raising=True)
    serve.SESSIONS_DIR = base
    done = warm.warm_laps([corner], pause_s=0.0, pages=True)
    assert done["pages"] == 1, done
    assert seen.get("during") is None, "the sweep marked itself as a page"
    assert warm.page_state() is None, "the sweep left a page mark behind"
    assert done["page_waits"] == 0


# ------------------------------------------------------------------------ 3. the sweep yields to it
def test_wait_for_page_waits_until_the_mark_is_gone(tmp_path):
    """`wait_for_page` is `wait_for_track`'s shape: it waits, and it gives up when told to."""
    with warm.serving_page("a page"):
        worker = threading.Timer(0.1, warm.page_finished)
        worker.start()
        try:
            started = time.perf_counter()
            assert warm.wait_for_page(poll_s=0.01) is True
            assert time.perf_counter() - started >= 0.05, "it did not wait for the page"
        finally:
            worker.cancel()
    assert warm.page_busy() is True                 # the linger, not the build
    assert warm.wait_for_page(poll_s=0.01, stop=lambda: True) is False


def test_the_sweep_yields_between_its_items_and_says_so(tmp_path):
    """A page held while the sweep runs: the sweep waits, counts it, and builds the folder after."""
    base, corner, _straight = _two_drives(tmp_path)
    serve.SESSIONS_DIR = base
    warm.page_started("a test page")
    worker = threading.Timer(0.4, lambda: warm.page_finished("a test page"))
    worker.start()
    try:
        done = warm.warm_laps([corner], pause_s=0.0, ideals=True, reports=True, pages=True)
    finally:
        worker.cancel()
        warm.page_finished("a test page")
    assert done["page_waits"] >= 1, done
    assert done["waited_s"] >= 0.3, done
    assert done["folders"] == 1, "the sweep never came back to the folder"


def test_the_rig_reads_the_yield_counters_in_warm_priority(tmp_path, monkeypatch):
    """Step 7b, the rig's own words: *"`warm.priority` has no `page` or `yielded` counters, so the rig
    cannot see the sweep giving way to a page"*.

    Two halves, because two processes are involved and the rig reads them from the app's own answer:
    **while** the sweep runs the counters are in its claim (`Claim.describe`, which `/api/live/state`
    reads from the server's process), and **after** it ends they are in `<pool>.priority.json`, which
    `remember_page_counters` writes at the end of `warm_laps` — the claim is deleted on release, and
    the rig asks after the 17 minutes are over.
    """
    base, corner, _straight = _two_drives(tmp_path)
    serve.SESSIONS_DIR = base
    monkeypatch.setattr(warm, "PAGE_POLL_S", 0.02)
    monkeypatch.setattr(warm, "PAGE_LINGER_S", 0.05)     # the linger is for a visit, not for a test
    claim = warm.take_claim(base)
    assert claim is not None, "a sweep must win its own pool"
    warm.page_started("the ideal line of a drive", folder=corner)
    live = warm.priority_state(base)["page"]
    assert live["now"] is not None and live["now"]["what"] == "the ideal line of a drive", live
    worker = threading.Timer(0.2, lambda: warm.page_finished("the ideal line of a drive"))
    worker.start()
    try:
        done = warm.warm_laps([corner], pause_s=0.0, ideals=False, reports=False, pages=False,
                              stores=True, pool=False, claim=claim)
    finally:
        worker.cancel()
        warm.page_finished("the ideal line of a drive")
    assert done["page_waits"] >= 1, done
    assert done["page_last"] == "the ideal line of a drive", done
    while_running = warm.priority_state(base)["page"]
    assert while_running["waits"] == done["page_waits"], while_running
    assert while_running["waited_s"] == done["waited_s"], while_running
    assert while_running["last"] == "the ideal line of a drive", while_running
    assert while_running["live"] is True, "the claim this process holds is a live sweep"
    claim.release()                                       # the sweep ends: the claim goes
    after = warm.priority_state(base)["page"]
    assert after["live"] is False
    assert after["waits"] == done["page_waits"], (
        "the counters must outlive the claim — the rig reads them after the sweep has finished")
    assert after["last"] == "the ideal line of a drive", after
    from fastapi.testclient import TestClient

    state = TestClient(serve.app).get("/api/live/state").json()
    assert state["warm"]["priority"]["page"]["waits"] == done["page_waits"], (
        "the rig reads /api/live/state's warm.priority.page; it must carry the same number")


def test_a_running_sweep_reports_its_waited_seconds_not_a_stale_file(tmp_path, monkeypatch):
    """The rig's step 4, read exactly: `waits 1, waited_s 0.0` **while a sweep was running**.

    v0.3.31 published the live counters in its claim as `page_waits` and `page_waited_s`, and
    `priority_state` copied the *file's* names (`page_waits`, `waited_s`) out of the claim — so `waits`
    came from the claim and `waited_s` from `<pool>.priority.json`, which the sweep writes only when it
    finishes. A reader during the sweep therefore saw half a number, and the half it saw was zero. This
    is that shape, with no sweep running at all: only the claim exists, with `page_waited_s` in it.
    """
    base, _corner, _straight = _two_drives(tmp_path)
    serve.SESSIONS_DIR = base
    claim = warm.take_claim(base)
    assert claim is not None
    try:
        claim.describe(page_waits=1, page_waited_s=8.58, page_last="the ideal's answer",
                       page_at=1796688257.9)
        page = warm.priority_state(base)["page"]
    finally:
        claim.release()
    assert page["waits"] == 1, page
    assert page["waited_s"] == 8.58, f"the seconds the sweep really waited, not 0.0: {page}"
    assert page["last"] == "the ideal's answer", page
    assert page["live"] is True, page


def test_a_page_that_stalls_is_counted_by_the_page_not_by_the_sweep(tmp_path, monkeypatch):
    """The specification §6b: *"Every page that stalls must be counted, and `waited_s` must be the seconds it
    really waited."*

    `waits`/`waited_s` are the **sweep** standing still for a page, and a counter of those can never see
    the rig's 114 s History or its 36.27 s Report: those pages were slow for their own reasons (they
    computed facts nobody had stored) and no sweep waited for them. So the page times itself, in a file
    of its own, and says whether a sweep was alive at both ends of it — which is the fact that decides
    whether the sweep had anything to do with it.
    """
    base, corner, _straight = _two_drives(tmp_path)
    serve.SESSIONS_DIR = base
    monkeypatch.setattr(warm, "PAGE_SLOW_S", 0.05)
    claim = warm.take_claim(base)
    assert claim is not None
    try:
        with warm.serving_page("History", folder=None):
            time.sleep(0.08)
        page = warm.priority_state(base)["page"]
        assert page["pages"] == 1, page
        assert page["stalled"] == 1, page
        assert page["stalled_s"] >= 0.08, page
        assert page["stalled_sweep_s"] >= 0.08, "a sweep was alive at both ends of it"
        assert page["stalled_max_s"] >= 0.08 and page["stalled_max_what"] == "History", page
        assert page["stalled_last"][-1]["what"] == "History", page
        assert page["waits"] == 0, "the sweep never stood still for it, and does not claim to have"
    finally:
        claim.release()
    # ...and with no sweep at all, the same page is still counted, and not credited to a sweep
    with warm.serving_page("Report", folder=corner):
        time.sleep(0.08)
    page = warm.priority_state(base)["page"]
    assert page["pages"] == 2 and page["stalled"] == 2, page
    assert page["stalled_last"][-1]["what"] == "Report" and page["stalled_last"][-1]["sweep_live"] is False
    assert page["stalled_sweep_s"] < page["stalled_s"], page


def test_a_quiet_page_is_not_a_stall(tmp_path):
    """The rig's quiet pages are 0.70-1.38 s (History) and 1.11 s (a new drive's Lines): a threshold
    under those would make every visit a stall and the counter worthless."""
    base, _corner, _straight = _two_drives(tmp_path)
    serve.SESSIONS_DIR = base
    with warm.serving_page("History"):
        pass
    page = warm.priority_state(base)["page"]
    assert page["pages"] == 1, page
    assert page["stalled"] == 0 and page["stalled_s"] == 0.0, page


def test_warm_priority_still_answers_with_no_sweep_at_all(tmp_path):
    """Every key is present on a quiet machine: `page.waits` 0, `page.now` `None`, never a KeyError."""
    base, _corner, _straight = _two_drives(tmp_path)
    page = warm.priority_state(base)["page"]
    assert set(page) >= {"now", "waits", "waited_s", "last", "at", "since", "live"}
    assert page["waits"] == 0 and page["waited_s"] == 0.0 and page["now"] is None


def test_the_rig_can_switch_the_rule_off(tmp_path, monkeypatch):
    """`SIMCOACH_PAGE_FIRST=0` — the A/B the specification asks for, so the number can be measured twice."""
    base, corner, _straight = _two_drives(tmp_path)
    serve.SESSIONS_DIR = base
    monkeypatch.setenv(warm.PAGE_FIRST_SETTING, "0")
    warm.page_started("a test page")
    try:
        assert warm.page_busy() is False, "a switched-off rule still saw a page"
        done = warm.warm_laps([corner], pause_s=0.0, pages=False, ideals=False, reports=False)
    finally:
        warm.page_finished("a test page")
    assert done["page_waits"] == 0 and done["waited_s"] == 0.0, done


# --------------------------------------------------------------------- 4. the ideal's own address
def test_the_ideal_has_an_address_and_it_is_the_page_s_second_half(tmp_path, monkeypatch):
    """`GET /session/<id>/ideal` is the page's second half — one builder, and the page asks for it.

    v0.3.30 changed *where* the second half is delivered, not what it is: the page carries the fetch
    (`core.serve_tabs._ideal_fetch_js`) and the address answers with the splice. So the equality is
    between the address and the **inline** page's tail, which is the same code path
    (`serve_tabs.ideal_second_half`) — and it is still one builder, because the two are never built
    in the same request.
    """
    base, corner, _straight = _two_drives(tmp_path)
    client = _client(monkeypatch, base)
    shell, tail = _chunks(client, f"/session/{corner.name}?tab=lines&withideal=1")
    response = client.get(f"/session/{corner.name}/ideal")
    assert response.status_code == 200, response.status_code
    fragment = response.text
    assert "LINES.laps.push(" in fragment
    assert "fetch(url" in tail, "the page does not ask for the line"
    # the inline page is the same bytes the address answers with: one builder, one entry
    monkeypatch.setenv(serve_tabs.IDEAL_DEFERRED_SETTING, "0")
    _shell, inline_tail = _chunks(client, f"/session/{corner.name}?tab=lines&withideal=1")
    monkeypatch.delenv(serve_tabs.IDEAL_DEFERRED_SETTING)
    # the page's chunk carries the fragment and then the page's own footer (`</body></html>` and the
    # motion switch's script), which the address has no business sending
    assert inline_tail.startswith(fragment), "the ideal's address is not the page's own second half"
    # and it is a read of the same kept chunk: the second ask builds no line
    seen = _counted_build(monkeypatch)
    assert client.get(f"/session/{corner.name}/ideal").text == fragment
    assert seen["n"] == 0, "the ideal's own address built the line again"


def test_the_ideal_is_a_get_only(tmp_path, monkeypatch):
    """Nothing that writes is reachable at the ideal's address."""
    base, corner, _straight = _two_drives(tmp_path)
    client = _client(monkeypatch, base)
    assert client.get(f"/session/{corner.name}/ideal").status_code == 200
    assert client.post(f"/session/{corner.name}/ideal").status_code == 405


# --------------------------------------------------------- 5. the sweep fills the chunk the page reads
def test_the_sweep_keeps_the_chunk_the_page_then_reads(tmp_path, monkeypatch):
    """`pages=True` builds the *ideal's half* (`session_ideal_fragment`), and the page finds it.

    This is the change v0.3.30 makes to the sweep: it used to render the whole Lines page — the
    shell, the gain map, the replay — and throw all of it away except the second half, on the machine
    the driver was about to open a page on. The chunk is the page's own chunk, so the page's render
    builds no line at all (measured by `build_line`, the expensive half).
    """
    base, corner, _straight = _two_drives(tmp_path)
    serve.SESSIONS_DIR = base
    done = warm.warm_laps([corner], pause_s=0.0, pages=True)
    assert done["pages"] == 1, done
    kept = serve.ideal_chunk_directory().glob("*.json")
    assert list(kept), "the sweep kept no ideal chunk"
    client = _client(monkeypatch, base)
    seen = _counted_build(monkeypatch)
    page = _page(client, corner.name, "tab=lines&withideal=1")
    assert "LINES.laps.push(" in page
    assert seen["n"] == 0, f"the page built the line the sweep had already kept ({seen['n']} builds)"


def test_the_sweep_does_not_build_the_line_a_page_is_building(tmp_path):
    """The driver opens the drive the sweep has just reached: the line is built **once**.

    The sweep is told which drive a page is on (`page_started(..., folder=…)`), and skips that
    drive's own chunk — the page is about to keep it (`serve.ideal_chunk`), so building it beside the
    page is the same sixteen-lap splice twice on one machine. A drive the page is *not* on is warmed
    as before, which is what makes this a rule rather than a switch.
    """
    base, corner, straight = _two_drives(tmp_path)
    serve.SESSIONS_DIR = base
    # the race the rule is about: the mark is up at the moment the sweep reaches this drive. The
    # sweep's own waiting is `test_the_sweep_yields_between_its_items_and_says_so`; here the item
    # itself is asked, with the mark held for the length of the call.
    warm.page_started("the ideal line of the drive", folder=corner)
    try:
        assert warm.page_building(corner) is True
        assert warm.page_building(straight) is False
        assert warm._warm_page(corner) is False, "the sweep built the line the page was building"
    finally:
        warm.page_finished("the ideal line of the drive", folder=corner)
    assert warm._warm_page(straight) is True, "a drive no page was on was not warmed"


def test_the_mark_names_the_drive_the_address_is_building(tmp_path, monkeypatch):
    """The build that carries the drive's name, which is what the sweep reads (v0.3.30: the
    address builds the splice, so the address is where the mark has to name the drive)."""
    base, corner, _straight = _two_drives(tmp_path)
    client = _client(monkeypatch, base)
    seen: dict[str, object] = {}
    real = overlay.with_ideal_line

    def watched(*args, **kwargs):
        seen["state"] = warm.page_state()
        return real(*args, **kwargs)

    monkeypatch.setattr(overlay, "with_ideal_line", watched, raising=True)
    client.get(f"/session/{corner.name}/ideal?tab=lines&withideal=1")
    state = seen.get("state") or {}
    assert state.get("folder") == corner.name, state
