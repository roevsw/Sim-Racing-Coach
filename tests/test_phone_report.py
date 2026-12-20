"""The drive report on a phone or tablet, served read-only by the second screen.

What these tests execute, rather than assert in prose:

* **The report's content.** One finished synthetic drive (three timed laps, one of them a slow
  pit lap): every lap is listed, the best lap wears the star, the ideal lap is quoted and labelled
  estimated, the corners that cost most are the slow lap's worst corners against the best lap, and
  the speed, throttle and brake of the best lap are an inline SVG whose numbers come from that
  lap's own trace.
* **What is left out.** A `link` and an in-lap are not laps and are left out of the list and named
  in the sentence that says what was skipped.
* **The listener.** `/report` is a GET route of `core.second_screen` behind the token and the
  private-peer rule; a POST is the listener's 405 `read-only` sentence; an unknown drive is a 404;
  no drive is a 200 sentence that says so; a miss is answered at once by a page that refreshes
  itself while one background thread builds the payload, and the next request is served from
  memory without building again. The cache is keyed on the drive's own files and kept under the
  state root, never inside the drive.
* **The page.** One column that stays inside 375 px (fluid widths, viewport meta, no fixed pixel
  width in the stylesheet), the app's three colour modes (`theme-white`, `theme-grey`,
  `theme-dark`), no path in the visible text, no script the script gate refuses, and every value
  escaped.
* **The game closed.** The report route never asks the recorder for anything: a state function
  that raises still serves the finished drive from disk.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

import ports
import pytest

from ingest.synthetic import SyntheticTrack, write_session
from installer import script_check
from page_paths import assert_no_paths, visible_text

from core import phone_report, second_screen

DRIVER = "192.168.1.5"
TOKEN = "t" * second_screen.TOKEN_CHARS


@pytest.fixture(scope="module")
def drive_folder(tmp_path_factory) -> Path:
    """A finished three-lap drive: laps 1 and 3 clean and equal, lap 2 a slow pit lap."""
    base = tmp_path_factory.mktemp("phone-report")
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=8, corner_radius_m=30.0)
    return write_session(base, track, laps=3, pit_lap=2, hz=20.0)


def a_payload(folder: Path, **overrides) -> dict:
    payload = phone_report.build(folder, sessions_dir=folder.parent)
    payload.update(overrides)
    return payload


def a_phone_screen(sessions_dir, *, cache: phone_report.PhoneReportCache | None = None,
                   state=None) -> second_screen.SecondScreen:
    return second_screen.SecondScreen(
        port=0, token=TOKEN, state=state or (lambda: {"recording": False, "connected": False}),
        sessions_dir=sessions_dir, report_cache=cache)


# ------------------------------------------------------------------------------------- the build
def test_every_lap_with_the_best_lap_marked(drive_folder):
    payload = phone_report.build(drive_folder, sessions_dir=drive_folder.parent)
    assert payload["session_id"] == drive_folder.name
    assert [row["number"] for row in payload["laps"]] == [1, 2, 3]
    best = [row for row in payload["laps"] if row["best"]]
    assert len(best) == 1 and best[0]["number"] == 1
    assert payload["best_lap"] == 1
    assert payload["best"] == {"number": 1, "time_s": pytest.approx(85.65, abs=0.01)}
    slow = next(row for row in payload["laps"] if row["number"] == 2)
    assert slow["delta_s"] == pytest.approx(33.3, abs=0.05)
    assert slow["type"] == "timed" and slow["valid"] is True


def test_the_ideal_lap_is_the_report_s_own_number_and_says_estimated(drive_folder):
    from analysis import theory

    payload = phone_report.build(drive_folder, sessions_dir=drive_folder.parent)
    ideal = payload["ideal"]
    assert ideal["present"] is True
    assert "estimated" in ideal["label"].lower()
    expected = theory.theoretical_best(drive_folder, folders=[drive_folder])
    assert expected is not None and ideal["time_s"] == pytest.approx(expected.time_s, abs=0.001)
    assert ideal["trusted"] is True


def test_the_corners_that_cost_most_are_the_slow_lap_s_worst_against_the_best(drive_folder):
    payload = phone_report.build(drive_folder, sessions_dir=drive_folder.parent)
    corners = payload["corners"]
    assert corners["lap"] == 2 and corners["reference"] == 1
    rows = corners["rows"]
    assert rows, "the slow lap must have corner losses against the best lap"
    totals = [row["total_s"] for row in rows]
    assert totals == sorted(totals, reverse=True), "ranked by time lost, worst first"
    assert len(rows) <= phone_report.TOP_CORNERS
    assert all(row["label"] for row in rows)
    assert any(row["time_lost_s"] for row in rows)
    assert rows[0]["total_s"] == pytest.approx((rows[0]["time_lost_s"] or 0.0)
                                               + (rows[0]["carry_lost_s"] or 0.0), abs=0.002)
    assert any(row["differences"] for row in rows), "the measured differences travel with the row"


def test_another_lap_can_be_picked_and_the_best_lap_says_it_has_no_corner_table(drive_folder):
    picked = phone_report.build(drive_folder, sessions_dir=drive_folder.parent, lap=3)
    assert picked["corners"]["lap"] == 3
    reference = phone_report.build(drive_folder, sessions_dir=drive_folder.parent, lap=1)
    assert reference["corners"]["lap"] == 1
    assert reference["corners"]["rows"] == []
    assert "best lap" in reference["corners"]["note"]


def test_the_chart_is_the_best_lap_s_own_speed_throttle_and_brake(drive_folder):
    from analysis import timeloss

    payload = phone_report.build(drive_folder, sessions_dir=drive_folder.parent)
    chart = payload["chart"]
    assert chart is not None and chart["lap"] == 1
    assert len(chart["d"]) == phone_report.CHART_BINS
    assert chart["d"] == sorted(chart["d"])
    assert chart["missing"] == []
    for key in ("speed", "throttle", "brake"):
        values = chart[key]
        assert isinstance(values, list) and len(values) == phone_report.CHART_BINS
        assert any(value is not None for value in values), key
    trace = timeloss.load_chart_laps(drive_folder, [1]).reference
    assert trace is not None and trace.number == 1
    speed_rows = [float(value) for value in trace.channels["speed_kmh"] if value is not None]
    # the chart's top is the best lap's own fastest sample, rounded up to a 50 km/h step
    assert chart["top_kmh"] == pytest.approx(max(speed_rows), abs=0.11)
    assert chart["v_max"] == pytest.approx(300.0)
    brake_rows = [float(value) for value in trace.channels["brake"] if value is not None]
    assert max(chart["brake"]) == pytest.approx(max(brake_rows), abs=0.002)
    assert max(chart["throttle"]) == pytest.approx(1.0, abs=0.002)
    assert chart["start_m"] == pytest.approx(trace.s[0], abs=0.2)
    assert chart["end_m"] == pytest.approx(trace.s[-1], abs=0.2)


def test_a_channel_the_lap_does_not_carry_is_named_and_never_drawn_as_zero(drive_folder):
    """The renderer draws only the channels present and says which are missing (never zero-fill)."""
    payload = a_payload(drive_folder)
    payload["chart"]["throttle"] = None
    payload["chart"]["missing"] = ["throttle"]
    page = phone_report.render(payload, token="tok")
    assert 'data-chart="speed"' in page and 'data-chart="brake"' in page
    assert 'data-chart="throttle"' not in page
    assert "does not carry: throttle" in visible_text(page)


def test_a_link_and_an_in_lap_are_left_out_and_counted():
    report = {
        "best_lap": 2,
        "reference_lap": 2,
        "laps": [
            {"number": 1, "type": "out", "valid": False, "time_s": 50.0, "delta_s": None,
             "state_text": "invalid – out-lap"},
            {"number": 2, "type": "timed", "valid": True, "time_s": 40.0, "delta_s": 0.0},
            {"number": 3, "type": "in", "valid": True, "time_s": 12.0, "delta_s": None},
            {"number": 4, "type": "link", "valid": False, "time_s": 20.0, "delta_s": None},
            {"number": 5, "type": "timed", "valid": True, "time_s": 41.0, "delta_s": 1.0},
        ],
        "missing": [],
        "per_lap": [],
        "corners": [],
    }
    rows, left_out = phone_report._lap_rows(report)
    assert [row["number"] for row in rows] == [1, 2, 5]
    assert left_out == [3, 4]
    assert [row["number"] for row in rows if row["best"]] == [2]


def test_a_drive_with_only_an_out_lap_still_renders_and_says_what_is_missing(drive_folder):
    payload = a_payload(drive_folder, best_lap=None, best=None, chart=None,
                        chart_note="no valid timed lap to draw")
    payload["laps"] = [{"number": 1, "type": "out", "valid": False, "time_s": 50.0,
                        "delta_s": None, "best": False, "note": "an out-lap: it includes the pit lane"}]
    page = phone_report.render(payload, token="tok")
    text = visible_text(page)
    assert "no valid timed lap yet" in text
    assert "no valid timed lap to draw" in text
    assert "★" not in text


# ------------------------------------------------------------------------------------- the page
def test_the_page_carries_the_app_s_three_colour_modes(drive_folder):
    page = phone_report.render(a_payload(drive_folder), token="tok")
    assert 'class="theme-white"' in page
    assert "html.theme-grey" in page and "html.theme-dark" in page
    for mode in ("white", "grey", "dark"):
        assert f'data-theme="{mode}"' in page
    assert "document.documentElement.className = 'theme-' + mode" in page
    assert "localStorage.setItem('simcoach.theme', name)" in page
    # the app's own variables, so the three modes are the app's colours and not a second palette
    for token in ("--bg:", "--fg:", "--muted:", "--panel:", "--speed:", "--throttle:", "--brake:"):
        assert page.count(token) == 3, token


def test_the_page_is_one_column_that_fits_375_px(drive_folder):
    page = phone_report.render(a_payload(drive_folder), token="tok")
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in page
    css = page.split("<style>", 1)[1].split("</style>", 1)[0]
    # no fixed pixel width in the stylesheet: every box is fluid or in rem/percent
    assert re.findall(r"(?<!max-)(?<!min-)width:\s*\d+px", css) == []
    assert "svg.chart { width: 100%; height: auto;" in css
    assert "grid-template-columns: 3rem 1fr auto" in css
    assert "max-width: 42rem" in css
    # the chart scales with its viewBox instead of asking for a pixel width
    assert 'viewBox="0 0 360 236"' in page
    assert 'width="360"' not in page and 'width="360px"' not in page


def test_the_page_lists_every_lap_marks_the_best_and_shows_the_corners_and_chart(drive_folder):
    payload = a_payload(drive_folder)
    page = phone_report.render(payload, token="tok")
    text = visible_text(page)
    assert "Drive report" in text
    for number in (1, 2, 3):
        assert f"{number}" in text
    assert "★" in text
    assert "1:25.650" in text and "1:58.950" in text
    assert "estimated" in text
    assert "Corners that cost most" in text and "lap 2 against lap 1" in text
    assert "T1" in text  # a corner name or its T-number
    assert "<svg" in page and 'data-chart="speed"' in page
    assert 'data-chart="throttle"' in page and 'data-chart="brake"' in page


def test_the_page_s_script_passes_the_gate_and_no_path_is_on_the_page(drive_folder):
    payload = a_payload(drive_folder)
    page = phone_report.render(payload, token="tok", recent=phone_report.recent_drives(drive_folder.parent))
    assert script_check.check_page(page, "phone report") == []
    assert_no_paths(visible_text(page), "the phone drive report")


def test_a_track_name_with_markup_is_escaped(drive_folder):
    payload = a_payload(drive_folder, track="<script>alert(1)</script>",
                        car='"><img src=x onerror=alert(1)>')
    page = phone_report.render(payload, token="tok")
    assert "<script>alert(1)</script>" not in page
    assert "onerror=alert(1)>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_the_lap_links_carry_the_token_and_the_drive(drive_folder):
    payload = a_payload(drive_folder)
    page = phone_report.render(payload, token="tok", recent=phone_report.recent_drives(drive_folder.parent))
    assert f"/report?t=tok&amp;s={drive_folder.name}&amp;lap=2" in page
    assert "other drives" in page


# ----------------------------------------------------------------------------------- the listener
def test_report_is_a_get_route_of_the_read_only_listener():
    assert second_screen.ROUTES.get("/report") == "report"
    assert "/report" not in second_screen.WRITE_ROUTES
    screen = a_phone_screen(Path("/nonexistent-sessions-dir"))
    answered = screen.handle("POST", f"/report?t={TOKEN}", DRIVER)
    assert answered.status == 405
    assert "read-only" in answered.body.decode("utf-8")
    assert screen.handle("GET", "/report", DRIVER).status == 401
    assert screen.handle("GET", "/report?t=wrong", DRIVER).status == 401
    assert screen.handle("GET", f"/report?t={TOKEN}", "8.8.8.8").status == 403
    assert screen.handle("HEAD", f"/report?t={TOKEN}", DRIVER).status == 200


def test_no_drive_yet_is_a_200_sentence_not_an_error(tmp_path):
    screen = a_phone_screen(tmp_path)
    answer = screen.handle("GET", f"/report?t={TOKEN}", DRIVER)
    assert answer.status == 200
    assert "no finished drive yet" in visible_text(answer.body.decode("utf-8"))


def test_the_build_is_off_the_request_path_and_the_second_request_is_cached(tmp_path, drive_folder):
    started = threading.Event()
    release = threading.Event()

    def slow_build(folder, *, sessions_dir=None, lap=None):
        started.set()
        assert release.wait(10), "the test never released the builder"
        return phone_report.build(folder, sessions_dir=sessions_dir, lap=lap)

    cache = phone_report.PhoneReportCache(sessions_dir=drive_folder.parent,
                                          directory=tmp_path / "cache", build=slow_build)
    screen = a_phone_screen(drive_folder.parent, cache=cache)
    try:
        before = time.perf_counter()
        first = screen.handle("GET", f"/report?t={TOKEN}", DRIVER)
        elapsed = time.perf_counter() - before
        assert elapsed < 0.5, f"the request waited {elapsed:.2f} s for the build"
        assert first.status == 200
        assert "being prepared" in first.body.decode("utf-8")
        assert 'http-equiv="refresh"' in first.body.decode("utf-8")
        assert started.wait(5), "the background builder never started"
        # while the builder is held, another request is still answered at once and builds nothing
        assert "being prepared" in screen.handle("GET", f"/report?t={TOKEN}", DRIVER).body.decode("utf-8")
        release.set()
        payload = cache.wait(drive_folder, timeout=20)
        assert payload is not None
        assert cache.builds == 1
        second = screen.handle("GET", f"/report?t={TOKEN}", DRIVER)
        assert second.status == 200
        assert "Corners that cost most" in second.body.decode("utf-8")
        third = screen.handle("GET", f"/report?t={TOKEN}", DRIVER)
        assert third.status == 200
        assert cache.builds == 1, "a cached report was built a second time"
    finally:
        release.set()
        screen.stop()


def test_a_picked_drive_and_a_picked_lap_are_served_and_an_unknown_drive_is_404(tmp_path):
    base = tmp_path / "sessions"
    base.mkdir()
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=8, corner_radius_m=30.0)
    folder = write_session(base, track, laps=3, pit_lap=2, hz=20.0)
    cache = phone_report.PhoneReportCache(sessions_dir=base)
    screen = a_phone_screen(base, cache=cache)
    try:
        cache.build_now(folder, lap=2)
        answer = screen.handle("GET", f"/report?t={TOKEN}&s={folder.name}&lap=2", DRIVER)
        assert answer.status == 200
        assert "lap 2 against lap 1" in answer.body.decode("utf-8")
        missing = screen.handle("GET", f"/report?t={TOKEN}&s=nope", DRIVER)
        assert missing.status == 404
        assert "no drive by that name" in visible_text(missing.body.decode("utf-8"))
    finally:
        screen.stop()


def test_a_drive_still_being_recorded_says_so_and_refreshes(tmp_path, drive_folder):
    base = tmp_path / "sessions"
    base.mkdir()
    import shutil

    live = base / (drive_folder.name + "-live")
    shutil.copytree(drive_folder, live)
    (live / "session.inprogress").write_text("", encoding="utf-8")
    assert phone_report.latest_finished(base) is None
    screen = a_phone_screen(base)
    try:
        # the newest folder is still being recorded, so `/report` has no finished drive yet
        assert "no finished drive yet" in screen.handle("GET", f"/report?t={TOKEN}", DRIVER).body.decode("utf-8")
        named = screen.handle("GET", f"/report?t={TOKEN}&s={live.name}", DRIVER)
        text = named.body.decode("utf-8")
        assert named.status == 200 and "still being recorded" in text
        assert 'http-equiv="refresh"' in text
    finally:
        screen.stop()


def test_the_report_works_with_the_game_closed(tmp_path, drive_folder):
    base = tmp_path / "sessions"
    base.mkdir()
    import shutil

    folder = base / drive_folder.name
    shutil.copytree(drive_folder, folder)

    def no_game():
        raise RuntimeError("the game is not running")

    cache = phone_report.PhoneReportCache(sessions_dir=base)
    screen = a_phone_screen(base, cache=cache, state=no_game)
    try:
        cache.build_now(folder)
        answer = screen.handle("GET", f"/report?t={TOKEN}", DRIVER)
        assert answer.status == 200
        text = visible_text(answer.body.decode("utf-8"))
        assert "Drive report" in text and "Corners that cost most" in text
    finally:
        screen.stop()


def test_a_build_that_fails_is_said_not_hidden(tmp_path, drive_folder):
    def broken(folder, *, sessions_dir=None, lap=None):
        raise RuntimeError("the lap files could not be read")

    cache = phone_report.PhoneReportCache(sessions_dir=drive_folder.parent,
                                          directory=tmp_path / "cache", build=broken)
    screen = a_phone_screen(drive_folder.parent, cache=cache)
    try:
        first = screen.handle("GET", f"/report?t={TOKEN}", DRIVER)
        assert "being prepared" in first.body.decode("utf-8")
        deadline = time.monotonic() + 10
        while cache.failure(drive_folder) is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert "RuntimeError" in (cache.failure(drive_folder) or "")
        failed = screen.handle("GET", f"/report?t={TOKEN}", DRIVER)
        assert failed.status == 200
        assert "could not be built" in failed.body.decode("utf-8")
        assert cache.builds == 0
    finally:
        screen.stop()


# -------------------------------------------------------------------------------------- the cache
def test_the_cache_is_keyed_on_the_drive_s_own_files_and_lives_outside_the_drive(tmp_path, drive_folder):
    import shutil

    base = tmp_path / "sessions"
    base.mkdir()
    folder = base / drive_folder.name
    shutil.copytree(drive_folder, folder)
    directory = tmp_path / "cache"
    cache = phone_report.PhoneReportCache(sessions_dir=base, directory=directory)
    try:
        before = sorted(str(path.relative_to(folder)) for path in folder.rglob("*"))
        key = cache.key(folder)
        payload = cache.build_now(folder)
        assert payload["session_id"] == folder.name
        assert cache.builds == 1
        assert cache.key(folder) == key
        # nothing was written into the drive folder; the payload is in the cache folder
        assert sorted(str(path.relative_to(folder)) for path in folder.rglob("*")) == before
        files = list(directory.glob("*.json"))
        assert len(files) == 1 and json.loads(files[0].read_text(encoding="utf-8"))["session_id"] == folder.name
        # a second cache reads the same file without building
        other = phone_report.PhoneReportCache(sessions_dir=base, directory=directory)
        assert other.builds == 0
        assert other.lookup(folder)["session_id"] == folder.name
        # touching a lap file moves the fingerprint, so the cached answer is not this drive's any more
        lap = next((folder / "laps").iterdir())
        stat = lap.stat()
        os.utime(lap, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
        assert cache.key(folder) != key
        assert cache.lookup(folder) is None
    finally:
        cache.stop()


def test_the_recent_list_skips_a_drive_being_recorded(tmp_path, drive_folder):
    import shutil

    base = tmp_path / "sessions"
    base.mkdir()
    finished = base / drive_folder.name
    shutil.copytree(drive_folder, finished)
    live = base / (drive_folder.name + "-z")
    shutil.copytree(drive_folder, live)
    (live / "session.inprogress").write_text("", encoding="utf-8")
    names = [item["session_id"] for item in phone_report.recent_drives(base)]
    assert names == [finished.name]


def test_a_listener_that_is_never_asked_for_a_report_starts_no_report_thread(tmp_path):
    cache = phone_report.PhoneReportCache(sessions_dir=tmp_path, directory=tmp_path / "cache")
    before = threading.active_count()
    with ports.running(ports.a_listener(sessions_dir=tmp_path, report_cache=cache)):
        names = [thread.name for thread in threading.enumerate()]
        assert "simcoach-screen-report" not in names
        assert threading.active_count() == before + 3
    assert threading.active_count() == before


def test_the_listener_urls_and_the_pairing_page_offer_the_report(monkeypatch):
    screen = a_phone_screen(Path("/nonexistent-sessions-dir"))
    assert screen.urls("192.168.1.5")["report"] == (
        f"http://192.168.1.5:{screen.port}/report?t={TOKEN}")
    monkeypatch.setattr(second_screen, "address_report",
                        lambda **kwargs: {"private": ["192.168.1.5"], "other": []})
    monkeypatch.setattr(second_screen, "_current", screen)
    assert "drive report" in second_screen.chrome()
    page = screen.pairing_html(fresh=True, peer="127.0.0.1")
    assert f"/report?t={TOKEN}" in page and "the drive report" in page
    assert script_check.check_page(page, "pair") == []


def test_the_report_answers_over_a_real_socket(tmp_path, drive_folder):
    import shutil
    import urllib.error
    import urllib.request

    base = tmp_path / "sessions"
    base.mkdir()
    folder = base / drive_folder.name
    shutil.copytree(drive_folder, folder)
    cache = phone_report.PhoneReportCache(sessions_dir=base, directory=tmp_path / "cache")
    cache.build_now(folder)
    with ports.running(ports.a_listener(sessions_dir=base, report_cache=cache)) as screen:
        url = f"http://127.0.0.1:{screen.port}/report?t={screen.token}"
        body = ports.answer(url).decode("utf-8")
        assert "Corners that cost most" in body and "<svg" in body
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(f"http://127.0.0.1:{screen.port}/report?t=wrong", timeout=5)
        assert refused.value.code == 401
        assert cache.builds == 1
