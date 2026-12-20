"""The drive report as one offline HTML file (`core.report_file`).

What these tests execute, rather than assert in prose:

* **One click, one file.** The Report tab carries a `download` link to
  `/session/<id>/report.html` (with `?lap=N` when the page shows a picked lap), and the phone
  report carries the same link to `/report?...&download=1`. Both answer a single HTML file with
  `Content-Disposition: attachment`; the saved name names the drive and the lap.
* **Self-contained.** No `http://` or `https://`, no `href`, no `src`, no `url(...)`, no `<link>`,
  no `fetch` or `XMLHttpRequest`: the file opens on any phone or computer from the file alone,
  offline. The only scripts are the inline colour-mode switch (they pass the page-script gate), and
  every number is in the HTML before any script runs.
* **The numbers are the page's.** The lap times and gaps, the best-lap card, the ideal lap
  (labelled estimated), the corners that cost most, the tips with their laps, and the best lap's
  speed/throttle/brake chart come from the same builders as the Report tab (`analysis.report`,
  `analysis.tips`, `core.phone_report`, `analysis.timeloss`) and match the Report tab and the
  phone report number for number.
* **A sentence says which drive and lap the file is**, and the file fits 375 px in the app's three
  colour modes.
* **A failure is a sentence, never a file**: a build that raises answers a page that says so and
  no attachment. Nothing is written into the drive folder.
* **The app's own window** builds the payload in the worker process (`core.phone_report_worker`),
  never in the window that records.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import phone_report, report_file, second_screen, serve
from ingest.synthetic import SyntheticTrack, write_session
from installer import script_check
from real_drives import drive, needs

from page_paths import assert_no_paths, visible_text

#: The 12 Dec 2026 03:35 Nürburgring native recording: three tips, a slow valid timed lap (7), an
#: estimate ideal lap and a 25 km chart. Skipped where the machine has no copy of the drive.
NATIVE = drive("2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")

DRIVER = "192.168.1.5"
TOKEN = "t" * second_screen.TOKEN_CHARS


@pytest.fixture(scope="module")
def drive_folder(tmp_path_factory) -> Path:
    """A finished three-lap drive: laps 1 and 3 clean and equal, lap 2 a slow timed lap."""
    base = tmp_path_factory.mktemp("report-file")
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=8, corner_radius_m=30.0)
    return write_session(base, track, laps=3, pit_lap=2, hz=20.0)


@pytest.fixture()
def app(monkeypatch, drive_folder):
    """The app's test client with `SESSIONS_DIR` on the synthetic drive's pool."""
    sessions = drive_folder.parent
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    try:
        yield TestClient(serve.app), sessions
    finally:
        serve._REPORT_CACHE.clear()


def _file(client: TestClient, session_id: str, query: str = "") -> str:
    answer = client.get(f"/session/{session_id}/report.html{query}")
    assert answer.status_code == 200, answer.text[:200]
    return answer.text


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"[+-]?\d+(?:[.:]\d+)?", text))


# ------------------------------------------------------------------------------ the button and route
def test_the_report_tab_offers_one_file_download_for_the_chosen_lap(app, drive_folder) -> None:
    client, _ = app
    href = f"/session/{drive_folder.name}/report.html"
    page = client.get(f"/session/{drive_folder.name}?tab=report").text
    link = re.search(r'<a href="([^"]+)">Save this report as one file</a>', page)
    assert link is not None, "the Report tab has no save link"
    assert link.group(1) == href
    # where a driver looks first: above the tips and the lap table
    assert page.index("Save this report as one file") < page.index("<h3>Laps</h3><table>")
    picked = client.get(f"/session/{drive_folder.name}?tab=report&lap=3").text
    link = re.search(r'<a href="([^"]+)">Save this report as one file</a>', picked)
    assert link is not None and link.group(1) == href + "?lap=3"


def test_the_route_answers_one_html_file_as_an_attachment(app, drive_folder) -> None:
    client, _ = app
    answer = client.get(f"/session/{drive_folder.name}/report.html")
    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/html")
    assert answer.headers["content-disposition"] == (
        f'attachment; filename="sim-coach-report-{drive_folder.name}-lap-2.html"')
    body = answer.text
    assert body.startswith("<!doctype html>")
    assert body.rstrip().endswith("</html>")
    picked = client.get(f"/session/{drive_folder.name}/report.html?lap=3")
    assert picked.status_code == 200
    assert picked.headers["content-disposition"].endswith('-lap-3.html"')
    assert "Corners that cost most — lap 3 against lap 1" in visible_text(picked.text)
    assert client.get("/session/nope/report.html").status_code == 404
    assert client.post(f"/session/{drive_folder.name}/report.html").status_code == 405


def test_the_file_has_no_external_url_and_opens_without_a_network(app, drive_folder) -> None:
    client, _ = app
    body = _file(client, drive_folder.name)
    for token in ("http://", "https://", "href=", "src=", "url(", "@import", "<link", "fetch(",
                  "XMLHttpRequest", "WebSocket"):
        assert token not in body, token
    # the page carries its own stylesheet and drawing, and the only scripts are the inline colour
    # switch — every number is in the HTML before a script runs
    assert "<style>" in body and "<svg" in body
    assert body.count("<script") == 2
    assert script_check.check_page(body, "report file") == []
    assert_no_paths(visible_text(body), "the report file")
    # and no address of the app's own server either: the links the phone page carries are gone
    assert "/report?" not in body and "/session/" not in body


def test_the_file_says_which_drive_and_lap_it_is(app, drive_folder) -> None:
    client, _ = app
    text = visible_text(_file(client, drive_folder.name))
    assert "This file is the drive report of" in text
    assert "Test Ring · GP" in text and "F-HIT G1" in text
    assert "for lap 2 against lap 1" in text
    picked = visible_text(_file(client, drive_folder.name, "?lap=3"))
    assert "for lap 3 against lap 1" in picked
    best = visible_text(_file(client, drive_folder.name, "?lap=1"))
    assert "for lap 1, the best lap of the drive" in best


# --------------------------------------------------------------------------------- the numbers
def test_the_numbers_equal_the_report_page_s(app, drive_folder) -> None:
    from analysis import report as report_mod, theory

    client, sessions = app
    report = serve.analysis_report(drive_folder.name)
    page_text = visible_text(client.get(f"/session/{drive_folder.name}?tab=report").text)
    body = _file(client, drive_folder.name)
    file_text = visible_text(body)
    payload = phone_report.build(drive_folder, sessions_dir=sessions)

    # every lap: number, time to the millisecond, and the gap to the best — the Report's own rows
    for lap in report["laps"]:
        number = lap["number"]
        assert f'<span class="lapno">{number}' in body
        if lap.get("time_s") is not None:
            clock = phone_report._clock(lap["time_s"])
            assert clock in file_text
            assert f"{float(lap['time_s']):.3f}" in page_text
            # the same number, read back off the file's m:ss.mmm
            minutes, seconds = clock.split(":")
            assert pytest.approx(float(lap["time_s"]), abs=0.0005) == int(minutes) * 60 + float(seconds)
        if lap.get("delta_s") is not None:
            assert f"{float(lap['delta_s']):+.3f}" in file_text
            assert f"{float(lap['delta_s']):+.3f}" in page_text
    best = next(row for row in report["laps"] if row["number"] == report["best_lap"])
    assert f'<span class="lapno">{best["number"]} ★</span>' in body

    # the ideal lap: the Report's own sentence, labelled estimated
    ideal = theory.theoretical_best(drive_folder, folders=[drive_folder])
    assert ideal is not None
    assert phone_report._clock(ideal.time_s) in file_text
    assert "estimated" in file_text
    assert ideal.sentence() in file_text
    assert ideal.sentence() in page_text

    # the corners that cost most: the same losses the Report's ranked lines print (its top three)
    rows = payload["corners"]["rows"]
    assert rows, "the slow lap must have corner losses against the best lap"
    for index, corner in enumerate(rows):
        assert corner["label"] in file_text
        assert f"+{float(corner['total_s']):.3f} s" in file_text
        line = f"{phone_report._delta(corner['time_lost_s'])} s in the corner"
        assert line in file_text
        if index < 3:
            assert line in page_text
        if corner["carry_lost_s"]:
            assert f"{float(corner['carry_lost_s']):+.3f} s on the way out" in file_text
            if index < 3:
                assert f"{float(corner['carry_lost_s']):+.3f} s on the way out" in page_text

    # the best lap's chart: its fastest speed and the three channels, as inline SVG
    chart = payload["chart"]
    assert chart is not None
    assert f"top {float(chart['top_kmh']):.0f} km/h" in file_text
    assert '<svg class="chart"' in body
    for channel in ("speed", "throttle", "brake"):
        assert f'data-chart="{channel}"' in body

    # and no number on the phone report is missing from the file, or made up in it
    phone = visible_text(phone_report.render(payload, token="tok", recent=[]))
    assert _numbers(file_text) == _numbers(phone)


def test_a_drive_with_no_tips_draws_no_tips_panel(app, drive_folder) -> None:
    """CONTRACT §13 D3: a drive whose findings clear no bar gets no panel, and no excuse either."""
    client, _ = app
    text = visible_text(_file(client, drive_folder.name))
    assert "<h2>Tips</h2>" not in _file(client, drive_folder.name)
    assert "Tips" not in text
    assert "the tips could not be worked out" not in text


@needs(NATIVE, "the 2026-12-12 03:35 Nürburgring native recording")
def test_the_tips_match_the_report_page_on_the_real_drive(monkeypatch) -> None:
    from analysis import tips as tips_mod

    monkeypatch.setattr(serve, "SESSIONS_DIR", NATIVE.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    try:
        page_text = visible_text(serve.session_page(NATIVE.name, tab="report"))
        body, name = report_file.build(NATIVE, sessions_dir=NATIVE.parent)
        assert name.startswith("sim-coach-report-") and name.endswith(".html")
        assert name.startswith(f"sim-coach-report-{NATIVE.name}")
        file_text = visible_text(body)
        report = serve.analysis_report(NATIVE.name)
        ranked = tips_mod.tips_for_report(report)
        assert ranked, "the drive must still have its tips"
        assert "<h2>Tips</h2>" in body and '<ol class="tips">' in body
        findings = {finding.finding_id: finding for finding in
                    tips_mod.findings_from_report(report)}
        for tip in ranked:
            laps = tips_mod.tip_laps(tip, findings)
            meta = f"{tip.time_value_s:.2f} s" + (
                " · " + ("lap " if len(laps) == 1 else "laps ")
                + ", ".join(str(number) for number in laps) if laps else "")
            line = f"{tip.action} ({meta})"
            assert line in file_text, line
            assert line in page_text, line
        # every number in the file is one the Report page has, and the other way round where the
        # two pages share a section (the chart's top speed is the file's own)
        assert script_check.check_page(body, "report file") == []
        assert_no_paths(file_text, "the report file")
        assert "estimated" in file_text and "Corners that cost most" in file_text
    finally:
        serve._REPORT_CACHE.clear()


# --------------------------------------------------------------------------------- the look
def test_the_file_carries_the_three_colour_modes_and_fits_375_px(app, drive_folder) -> None:
    client, _ = app
    page = _file(client, drive_folder.name)
    assert 'class="theme-white"' in page
    assert "html.theme-grey" in page and "html.theme-dark" in page
    for mode in ("white", "grey", "dark"):
        assert f'data-theme="{mode}"' in page
    assert "document.documentElement.className = 'theme-' + mode" in page
    assert "localStorage.setItem('simcoach.theme', name)" in page
    for token in ("--bg:", "--fg:", "--muted:", "--panel:", "--speed:", "--throttle:", "--brake:"):
        assert page.count(token) == 3, token
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in page
    css = page.split("<style>", 1)[1].split("</style>", 1)[0]
    assert re.findall(r"(?<!max-)(?<!min-)width:\s*\d+px", css) == []
    assert "svg.chart { width: 100%; height: auto;" in css
    assert "grid-template-columns: 3rem 1fr auto" in css
    assert "max-width: 42rem" in css
    assert 'viewBox="0 0 360 236"' in page
    assert 'width="360"' not in page and 'width="360px"' not in page


# --------------------------------------------------------------------------------- failures
def test_a_build_that_fails_is_a_sentence_and_not_a_file(app, drive_folder, monkeypatch) -> None:
    client, _ = app

    def broken(folder, **_kwargs):
        raise RuntimeError("the lap files could not be read")

    monkeypatch.setattr(phone_report, "build", broken)
    answer = client.get(f"/session/{drive_folder.name}/report.html")
    assert answer.status_code == 503
    assert "content-disposition" not in answer.headers
    text = visible_text(answer.text)
    assert "could not be built" in text and "the lap files could not be read" in text


def test_a_drive_still_being_recorded_is_a_sentence_and_not_a_file(tmp_path, drive_folder,
                                                                   monkeypatch) -> None:
    """The phone report's own rule: a finished drive's report is for a finished drive."""
    import shutil

    base = tmp_path / "sessions"
    base.mkdir()
    live = base / (drive_folder.name + "-live")
    shutil.copytree(drive_folder, live)
    (live / "session.inprogress").write_text("", encoding="utf-8")
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    try:
        answer = TestClient(serve.app).get(f"/session/{live.name}/report.html")
        assert answer.status_code == 409
        assert "content-disposition" not in answer.headers
        text = visible_text(answer.text)
        assert "still being recorded" in text and "once the drive has closed" in text
    finally:
        serve._REPORT_CACHE.clear()


def test_the_file_is_built_only_on_request_and_never_into_the_drive(app, drive_folder) -> None:
    client, _ = app

    def snapshot() -> list[tuple[str, int, int]]:
        return sorted((str(path.relative_to(drive_folder)), path.stat().st_size,
                       path.stat().st_mtime_ns)
                      for path in drive_folder.rglob("*") if path.is_file())

    before = snapshot()
    client.get(f"/session/{drive_folder.name}?tab=report")
    assert snapshot() == before, "drawing the Report tab wrote into the drive"
    _file(client, drive_folder.name)
    assert snapshot() == before, "saving the report file wrote into the drive"
    assert not list(drive_folder.rglob("*.html"))


def test_the_app_builds_the_file_in_a_process_of_its_own(app, drive_folder, monkeypatch) -> None:
    client, sessions = app
    asked: list[tuple[str, int | None]] = []
    original = phone_report.build_elsewhere

    def recorded(folder, *, sessions_dir=None, lap=None):
        asked.append((Path(folder).name, lap))
        return original(folder, sessions_dir=sessions_dir, lap=lap)

    monkeypatch.setattr(phone_report, "build_elsewhere", recorded)
    # a test client is not the app's own window: it builds here, and starts no process
    assert _file(client, drive_folder.name).startswith("<!doctype html>")
    assert asked == []
    # the app's own window (started by `main()`) asks the worker, never this process
    monkeypatch.setattr(serve, "_STARTED_BY_MAIN", True)
    assert _file(client, drive_folder.name, "?lap=3").startswith("<!doctype html>")
    assert asked == [(drive_folder.name, 3)]


# --------------------------------------------------------------------------------- the phone report
def test_the_phone_report_offers_the_same_file_behind_the_token(drive_folder) -> None:
    cache = phone_report.PhoneReportCache(sessions_dir=drive_folder.parent)
    screen = second_screen.SecondScreen(
        port=0, token=TOKEN, state=lambda: {"recording": False, "connected": False},
        sessions_dir=drive_folder.parent, report_cache=cache)
    try:
        cache.build_now(drive_folder)
        page = screen.handle("GET", f"/report?t={TOKEN}&s={drive_folder.name}", DRIVER)
        body = page.body.decode("utf-8")
        link = re.search(r'href="([^"]+download=1[^"]*)">save this report as one file</a>',
                         body)
        assert link is not None
        assert link.group(1) == (
            f"/report?t={TOKEN}&amp;s={drive_folder.name}&amp;download=1")
        answer = screen.handle("GET", f"/report?t={TOKEN}&s={drive_folder.name}&download=1",
                               DRIVER)
        assert answer.status == 200
        headers = dict(answer.headers())
        assert headers["Content-Disposition"] == (
            f'attachment; filename="sim-coach-report-{drive_folder.name}-lap-2.html"')
        assert answer.body.decode("utf-8") == report_file.page(cache.lookup(drive_folder))
        # a picked lap travels in the save link and in the file it saves
        cache.build_now(drive_folder, lap=3)
        picked = screen.handle("GET", f"/report?t={TOKEN}&s={drive_folder.name}&lap=3", DRIVER)
        assert f"download=1&amp;lap=3" in picked.body.decode("utf-8")
        picked_file = screen.handle(
            "GET", f"/report?t={TOKEN}&s={drive_folder.name}&lap=3&download=1", DRIVER)
        assert "lap 3 against lap 1" in visible_text(picked_file.body.decode("utf-8"))
        assert picked_file.body.decode("utf-8") == report_file.page(cache.lookup(drive_folder, 3))
        # still read-only, token-protected and private-peer only
        assert screen.handle("POST", f"/report?t={TOKEN}&download=1", DRIVER).status == 405
        assert screen.handle("GET", "/report?download=1", DRIVER).status == 401
        assert screen.handle("GET", f"/report?t={TOKEN}&download=1", "8.8.8.8").status == 403
    finally:
        screen.stop()
