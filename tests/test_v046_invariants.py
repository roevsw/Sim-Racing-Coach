"""The standing rules that hold across a release, pinned so a change cannot quietly break them.

The release leaves the stored answers of existing drives untouched, adds no network
traffic and no external asset to a page, keeps the adapter boundary, and counts laps through
the shared helpers. Each is a property of the source tree or of a small synthetic drive, so it
runs on the rig without a recording:

1. **frozen versions** — the numbers that key a stored answer (`laps.facts`: facts, verdict,
   drive record; the lap-file format) are the ones 0.4.5 wrote. A bump is a migration and has
   to be a deliberate edit here, with its measured cost;
2. **frozen shapes** — `session.json` and the two stored records of a drive keep their key sets:
   no new field in a drive's own `session.json`, and a record lives beside the drive under the
   state root, never inside it;
3. **the app opens no connection while it runs** — the only network code in the shipped
   packages is the corner-name tool the driver starts (`analysis.gazetteer add`), and the only
   `connect` is the local route lookup (`core.second_screen.address_report`);
4. **no external asset** — a rendered page names no host but the SVG namespace, and no shipped
   module carries an external `src`, `href`, `url()` or `@import`;
5. **the adapter boundary** — nothing below the source adapters decides by the game's name
   (CONTRACT §1);
6. **counted laps** — `laps.pb.qualifying` keeps only whole, valid, timed laps and leaves link,
   in and out laps out; another driver's drive stays out of the owner's pool and is named;
   reading and listing a drive writes nothing into its folder;
7. **no undeclared runtime package** — what the shipped code imports is stdlib plus the
   packages `requirements.txt` names.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from analysis import theory
from core import career, contract, driver, serve
from core import session as session_mod
from core import verdicts, warm
from ingest.synthetic import SyntheticTrack, write_session
from laps import factstore
from laps import facts as lap_facts
from laps import pb as pb_mod

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

#: The packages the app runs from: the adapter-less layers, the adapters and the server.
RUNTIME_PACKAGES = ("core", "laps", "ingest", "analysis", "coach", "ideal")
#: Layers below the source adapter (CONTRACT §1): no game identity is decided here.
BELOW_THE_ADAPTER = ("laps", "analysis", "coach", "ideal")

#: The network-capable modules a shipped package may import, and where they may be imported.
NETWORK_IMPORTS: dict[str, tuple[str, ...]] = {
    "analysis/gazetteer.py": ("urllib.error", "urllib.parse", "urllib.request", "socket"),
    # the aerial picture download (v0.4.7): one WMS request, only when the driver presses the button
    "core/satellite.py": ("http.client", "ssl", "urllib.error", "urllib.parse", "urllib.request"),
    "core/serve.py": ("socket", "urllib.parse", "webbrowser"),
    "core/second_screen.py": ("socket", "ssl", "urllib.parse"),
    "core/serve_tabs.py": ("urllib.parse",),
    "core/phone_app.py": ("urllib.parse",),
    "core/phone_report.py": ("urllib.parse",),
    "core/track_sheet.py": ("urllib.parse",),
    "laps/history.py": ("urllib.parse",),
    "ingest/lock.py": ("socket",),
    "ingest/simhub.py": ("socket",),
}
#: The hosts a shipped string literal may name. The SVG namespace is not fetched; loopback is this
#: PC; the OpenStreetMap hosts belong to the corner-name tool the driver starts.
ALLOWED_HOSTS = {
    "www.w3.org", "127.0.0.1", "localhost",
    "api.openstreetmap.org", "overpass-api.de", "nominatim.openstreetmap.org",
    "www.openstreetmap.org",
    # the aerial picture download (v0.4.7): the Rheinland-Pfalz survey office's service and the
    # licence pages its attribution names
    "geo4.service24.rlp.de", "www.govdata.de", "www.lvermgeo.rlp.de",
    # the world satellite picture (v0.4.10): EOX Sentinel-2 cloudless and its Creative Commons
    # licence page
    "tiles.maps.eox.at", "creativecommons.org",
    # Imola's aerial picture (v0.4.10): Emilia-Romagna's orthophoto of 2022, CC BY 4.0
    "servizigis.regione.emilia-romagna.it",
    # the US aerial picture (v0.4.10): USGS NAIP Plus and the usgs.gov policy page it names
    "imagery.nationalmap.gov", "www.usgs.gov",
}
#: Calls that would open an outbound connection, by name; only the two driver-started download
#: modules (the corner-name tool and the aerial picture) may make them.
OUTBOUND_CALLS = {"urlopen", "urlretrieve", "HTTPConnection", "HTTPSConnection"}
#: The modules the driver starts a download from: the corner-name tool and the aerial picture.
DRIVER_DOWNLOAD_MODULES = {"analysis/gazetteer.py", "core/satellite.py"}
#: The corner-name tool's own entry points: nothing else in the app calls them.
GAZETTEER_NETWORK = {"fetch_relation", "add_track", "_http", "_overpass", "_nominatim", "_urlopen"}
#: The only socket `connect` in the app is the kernel route lookup on a UDP socket (sends no packet).
ROUTE_PROBE_HOST = "192.0.2.1"
EXTERNAL_ASSET = re.compile(
    r'(?:src|href|action|poster|srcset)\s*=\s*["\']\s*(?:https?:)?//'
    r'|url\(\s*["\']?\s*(?:https?:)?//'
    r'|@import\s+["\']?(?:https?:)?//',
    re.I,
)
URL_HOST = re.compile(r'https?://([^/\s"\'<>)]+)')

#: Hosts a rendered page may name as text: the SVG namespace and the licence credits the
#: picture sources require on the picture (attribution text, never a fetched asset).
ALLOWED_HOSTS_IN_PAGES = ("www.w3.org", "www.lvermgeo.rlp.de", "creativecommons.org",
                          "www.usgs.gov", "tiles.maps.eox.at", "imagery.nationalmap.gov",
                          "servizigis.regione.emilia-romagna.it")


# ------------------------------------------------------------------------------------------------
# Isolation: every store in this file's own folder, never the app folder's `.cache`
# ------------------------------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def store(tmp_path):
    previous_sessions = serve.SESSIONS_DIR
    previous_exports = serve.EXPORTS_DIR
    theory.set_store_directory(tmp_path / "theory")
    verdicts.set_directory(tmp_path / "verdicts")
    lame = warm.claim_directory()
    warm.set_claim_directory(tmp_path / "warm")
    serve._REPORT_CACHE.clear()
    try:
        yield tmp_path
    finally:
        theory.set_store_directory(None)
        verdicts.set_directory(None)
        warm.set_claim_directory(lame)
        serve.SESSIONS_DIR = previous_sessions
        serve.EXPORTS_DIR = previous_exports
        serve._REPORT_CACHE.clear()


def _track() -> SyntheticTrack:
    return SyntheticTrack("Test Ring", "GP", 1400.0, 7, corners=8, corner_radius_m=25.0)


def _drive(base: Path, *, laps: int = 1, name: str | None = None) -> Path:
    """A finished synthetic drive with the record shape the app writes now (no text lap file)."""
    folder = write_session(base, _track(), laps=laps, hz=20.0, stream=False, worker=False)
    if name is not None:
        driver.write(folder, name)
    return folder


def _runtime_files(suffix: str = ".py") -> list[Path]:
    out: list[Path] = []
    for package in RUNTIME_PACKAGES:
        for path in sorted((ROOT / package).rglob(f"*{suffix}")):
            if "ingest/tools" in path.as_posix():
                continue                    # a developer script, not imported by the app
            if path.is_file():
                out.append(path)
    return out


def _tree(path: Path) -> dict[str, tuple[int, int]]:
    """Every file of a drive by relative name, with its size and modification time."""
    return {item.relative_to(path).as_posix(): (item.stat().st_size, item.stat().st_mtime_ns)
            for item in path.rglob("*") if item.is_file()}


def _docstrings(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)):
                found.add(id(node.body[0].value))
    return found


# ------------------------------------------------------------------------------------------------
# 1. frozen versions and shapes
# ------------------------------------------------------------------------------------------------
def test_the_stored_answer_versions_are_frozen() -> None:
    """The numbers that key an existing drive's answers must not move: a bump is a rebuild."""
    assert lap_facts.FACTS_VERSION == 1
    assert lap_facts.RULES_VERSION == 1
    assert lap_facts.VERDICT_VERSION == 1
    assert lap_facts.DRIVE_VERSION == 1
    assert lap_facts.DRIVE_RULES == 1
    assert contract.FORMAT_VERSION == 1


def test_session_json_keeps_its_shape(tmp_path: Path) -> None:
    """A drive's `session.json` has the same top-level and per-lap keys as 0.4.5 wrote."""
    folder = _drive(tmp_path / "sessions")
    payload = json.loads((folder / "session.json").read_text(encoding="utf-8"))

    required_top = {"track", "layout", "car", "car_class", "date_utc", "game", "source",
                    "sample_hz", "track_length_m", "format_version", "laps", "warnings",
                    "channels_source", "recorder_stats"}
    allowed_top = required_top | {"lap_length_m", "deleted_laps"}
    assert set(payload) >= required_top
    assert set(payload) <= allowed_top, f"new key(s) in session.json: {sorted(set(payload) - allowed_top)}"
    assert payload["format_version"] == contract.FORMAT_VERSION
    assert "driver" not in payload, "the driver's name is a sidecar (driver.json), never session.json"
    assert isinstance(payload["laps"], list) and payload["laps"]

    required_lap = {"number", "time_s", "sector_times_s", "valid", "type", "conditions"}
    allowed_lap = required_lap | {"reason", "ended_utc", "game_lap_time_s", "app_time_s"}
    for lap in payload["laps"]:
        assert set(lap) >= required_lap
        assert set(lap) <= allowed_lap, f"new key(s) in a lap: {sorted(set(lap) - allowed_lap)}"

    # `lap_length_m` is written only when it is a real length: a drive without links has no key
    meta = session_mod.meta_from_dict(payload)
    meta.lap_length_m = 0.0
    assert "lap_length_m" not in session_mod.meta_to_dict(meta)
    meta.lap_length_m = 1200.0
    assert session_mod.meta_to_dict(meta)["lap_length_m"] == 1200.0


def test_a_stored_lap_and_drive_record_keep_their_keys(tmp_path: Path) -> None:
    """The facts container's record and the drive's `_drive.json` keep their shape and live under
    the state root, beside the drive and never inside it."""
    folder = _drive(tmp_path / "sessions")
    lap = next(iter(lap_facts.laps_of(folder).values()))
    assert lap_facts.write(lap, lap=1) is not None

    got = factstore.load(lap_facts.container_path(lap), kind=factstore.FACTS, lap=1,
                         key=lap_facts.fingerprint(lap))
    assert got is not None, "the lap's facts record was not written to its container"
    stamp, record = got
    assert json.loads(stamp) == [lap_facts.FACTS_VERSION, lap_facts.RULES_VERSION]
    assert sorted(record) == ["declared_m", "end_m", "excursions", "last", "line", "marks",
                              "start_m"]
    entry = lap_facts.read(lap, lap=1)
    assert entry is not None
    assert sorted(entry.as_record()) == ["code", "declared_m", "excursions", "fingerprint",
                                         "folder", "lap", "last", "line", "marks", "span", "v"]

    assert lap_facts.write_drive(folder, {"laps": []}) is True
    drive_file = lap_facts.drive_path(folder)
    assert lap_facts.directory() == tmp_path / "facts"    # what `theory.set_store_directory` set
    assert lap_facts.directory() in drive_file.parents, "the record lives beside the drive"
    assert folder not in drive_file.parents, "the record lives outside the drive folder"
    stored = json.loads(drive_file.read_text(encoding="utf-8"))
    assert sorted(stored) == ["code", "folder", "key", "natives", "report", "twin", "v"]
    assert stored["v"] == lap_facts.DRIVE_VERSION
    assert stored["code"] == lap_facts.DRIVE_RULES


# ------------------------------------------------------------------------------------------------
# 2. no network egress while the app runs
# ------------------------------------------------------------------------------------------------
def test_only_the_driver_started_downloads_hold_network_code() -> None:
    """Outbound network code lives in the two modules the driver starts: corner names, aerial picture."""
    for path in _runtime_files():
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                imported.add(node.module)
        allowed = set(NETWORK_IMPORTS.get(rel, ()))
        #: `urllib.parse` only quotes and splits text (a track name in a link); it opens nothing.
        local_only = {"urllib.parse"}
        suspicious = {name for name in imported
                      if name.split(".")[0] in {"urllib", "http", "requests", "httpx", "aiohttp",
                                                "ftplib", "smtplib", "telnetlib", "xmlrpc",
                                                "urllib3", "websocket", "websockets", "ssl"}
                      and name not in allowed and name not in local_only}
        assert not suspicious, f"{rel} imports network module(s) {sorted(suspicious)}"
        if rel in DRIVER_DOWNLOAD_MODULES:
            assert {"urllib.request", "urllib.error"} <= imported


def test_no_module_but_the_driver_started_downloads_opens_a_connection() -> None:
    """Outbound calls exist only in the two driver-started download modules; the corner-name tool's
    entry points exist in `analysis/gazetteer.py` only."""
    for path in _runtime_files():
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = (node.func.attr if isinstance(node.func, ast.Attribute)
                        else node.func.id if isinstance(node.func, ast.Name) else "")
                if name in OUTBOUND_CALLS:
                    assert rel in DRIVER_DOWNLOAD_MODULES, f"{rel}:{node.lineno} calls {name}"
                if name in GAZETTEER_NETWORK and rel != "analysis/gazetteer.py":
                    # a local name (`add_track` in a test of the tool) is not the module's function
                    owner = node.func.value if isinstance(node.func, ast.Attribute) else None
                    if owner is not None and "gazetteer" in ast.unparse(owner):
                        raise AssertionError(f"{rel}:{node.lineno} calls the corner-name tool")
                if name in {"create_connection", "open_connection"}:
                    raise AssertionError(f"{rel}:{node.lineno} opens a connection")
                if name == "connect":
                    assert rel == "core/second_screen.py", f"{rel}:{node.lineno} calls connect"
                    assert ROUTE_PROBE_HOST in ast.unparse(node), (
                        f"{rel}:{node.lineno} connects somewhere other than the local route probe")
                if name == "open" and isinstance(node.func, ast.Attribute):
                    owner = ast.unparse(node.func.value)
                    if owner.endswith("webbrowser"):
                        assert rel == "core/serve.py", f"{rel}:{node.lineno} opens a browser"
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "webbrowser":
                        assert rel == "core/serve.py", f"{rel} imports the browser opener"


def test_string_literals_name_only_allowed_hosts() -> None:
    """No shipped module carries a URL to a host outside the allowlist (docstrings are not code)."""
    seen: set[str] = set()
    for path in _runtime_files():
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        docs = _docstrings(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                for host in URL_HOST.findall(node.value):
                    host = host.split(":")[0].lower()
                    seen.add(host)
                    assert host in ALLOWED_HOSTS, f"{rel}:{node.lineno} names https://{host}"
    assert "api.openstreetmap.org" in seen, "the allowlist still describes real code"


def test_no_runtime_module_imports_a_developer_tool() -> None:
    """`ingest/tools` and `tools/` are scripts the driver or the developer runs by hand."""
    for path in _runtime_files():
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                assert not (name == "tools" or name.startswith("tools.")
                            or name.startswith("ingest.tools")), (
                    f"{path.relative_to(ROOT)} imports {name}")


# ------------------------------------------------------------------------------------------------
# 3. no external asset on any page
# ------------------------------------------------------------------------------------------------
def test_no_shipped_module_carries_an_external_asset() -> None:
    for suffix in (".py", ".js", ".html", ".css"):
        for path in _runtime_files(suffix):
            text = path.read_text(encoding="utf-8", errors="replace")
            match = EXTERNAL_ASSET.search(text)
            assert match is None, (
                f"{path.relative_to(ROOT)} carries an external asset: {match.group(0)!r}")


def test_rendered_pages_fetch_nothing_from_another_host(monkeypatch, tmp_path: Path) -> None:
    """Every page the app serves is self-contained: inline CSS/SVG/JS, no external URL."""
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    exports = tmp_path / "exports"
    exports.mkdir()
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions)
    monkeypatch.setattr(serve, "EXPORTS_DIR", exports)
    folder = _drive(sessions, laps=2)
    session_mod.summary(folder)                 # the stored answer the pages read
    client = TestClient(serve.app, base_url="http://127.0.0.1:8765")

    from core import live_page

    pages = {
        "/": client.get("/").text,
        "/career": client.get("/career").text,
        "/history": client.get("/history").text,
        f"/session/{folder.name}": client.get(f"/session/{folder.name}").text,
        f"/session/{folder.name}/sheet": client.get(f"/session/{folder.name}/sheet").text,
        "/backup": client.get("/backup").text,
        "live": live_page.render(),
    }
    for name, page in pages.items():
        assert len(page) > 100, f"{name} rendered an empty page"
        assert EXTERNAL_ASSET.search(page) is None, f"{name} carries an external asset"
        for host in URL_HOST.findall(page):
            assert host.split(":")[0].lower() in ALLOWED_HOSTS_IN_PAGES, (
                f"{name} names https://{host}")


# ------------------------------------------------------------------------------------------------
# 4. the adapter boundary (CONTRACT §1)
# ------------------------------------------------------------------------------------------------
def test_game_identity_is_not_decided_below_the_source_adapters() -> None:
    """No module in laps/analysis/coach/ideal branches on the game's name.

    The source id (`native_ams2`) is part of the frame/session contract and may be named; the
    game's name is the corner-name catalogue's own data in `analysis/gazetteer.py` only.
    """
    game_literals = {"ams2", "automobilista", "pcars", "pcars2", "pcars2$"}
    for package in BELOW_THE_ADAPTER:
        for path in sorted((ROOT / package).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
            docs = _docstrings(tree)
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                        and id(node) not in docs and node.value.strip().lower() in game_literals:
                    assert rel == "analysis/gazetteer.py", (
                        f"{rel}:{node.lineno} carries the game name {node.value!r}")
                if isinstance(node, ast.Compare):
                    operands = [node.left, *node.comparators]
                    for operand in operands:
                        if not re.search(r'(^|\.)game$', ast.unparse(operand)):
                            continue
                        for other in operands:
                            if other is operand:
                                continue
                            if isinstance(other, ast.Constant) and isinstance(other.value, str):
                                raise AssertionError(
                                    f"{rel}:{node.lineno} decides by the game's name: "
                                    f"{ast.unparse(node)}")


# ------------------------------------------------------------------------------------------------
# 5. counted laps, other drivers, and drives left unchanged
# ------------------------------------------------------------------------------------------------
def test_qualifying_keeps_only_whole_valid_timed_laps() -> None:
    rows = [
        {"number": 1, "type": "out", "valid": True, "usable": True, "whole": True,
         "possible": True, "time_s": 50.0},
        {"number": 2, "type": "timed", "valid": True, "usable": True, "whole": True,
         "possible": True, "time_s": 40.0},
        {"number": 3, "type": "timed", "valid": True, "usable": True, "whole": False,
         "possible": True, "time_s": 39.0},
        {"number": 4, "type": "timed", "valid": False, "usable": False, "whole": True,
         "possible": True, "time_s": 30.0},
        {"number": 5, "type": "in", "valid": True, "usable": True, "whole": True,
         "possible": True, "time_s": 45.0},
        {"number": 6, "type": "link", "valid": False, "usable": False, "whole": True,
         "possible": True, "time_s": 20.0},
        {"number": 7, "type": "timed", "valid": True, "usable": True, "whole": True,
         "possible": True, "time_s": 41.0},
    ]
    got = [int(row["number"]) for row in pb_mod.qualifying({"lap_details": rows})]
    assert got == [2, 7]


def test_another_drivers_drive_stays_out_and_is_named(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    owner = _drive(sessions, laps=2)
    friend = _drive(sessions, laps=2, name="Alice")
    for folder in (owner, friend):
        session_mod.summary(folder)

    data = career.career_summary(sessions)
    assert data["totals"]["drives"] == 1
    assert data["totals"]["laps"] == 2
    career.refresh(sessions)                   # the page reads the kept snapshot, not the lap files
    page = career.career_body(sessions)
    assert "1 drive with another driver" in page, "the left-out drive is counted on the page"

    bests = list(pb_mod.personal_bests([owner, friend]))
    assert bests and all(best.driver == driver.OWNER for best in bests), (
        "another driver's lap must not become the owner's best")


def test_an_unreadable_driver_name_is_not_read_as_the_owner(tmp_path: Path) -> None:
    """A `driver.json` this build cannot read is a key of its own, never the owner's drive."""
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, laps=2)
    (folder / "driver.json").write_text("{not json", encoding="utf-8")

    assert driver.unreadable(driver.key(folder))
    session_mod.summary(folder)
    data = career.career_summary(sessions)
    assert data["totals"]["drives"] == 0
    assert data["other_drivers"] == [folder.name], "the left-out drive is counted, not dropped"
    assert list(pb_mod.personal_bests([folder])) == []


def test_reading_and_listing_a_drive_writes_nothing_into_it(tmp_path: Path) -> None:
    """The facts, the page record and the Career answers live under the state root; a drive
    folder keeps exactly the files the recorder wrote."""
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, laps=2)
    before = _tree(folder)
    session_mod.summary(folder)
    career.career_summary(sessions)
    list(pb_mod.personal_bests([folder]))
    assert _tree(folder) == before


# ------------------------------------------------------------------------------------------------
# 6. no undeclared runtime package
# ------------------------------------------------------------------------------------------------
def _declared_runtime_packages() -> set[str]:
    names: set[str] = set()
    text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name = re.split(r'[<>=!~\[;]', line, maxsplit=1)[0].strip().lower()
        if name:
            names.add(name.replace("-", "_"))
    # the test-only packages are listed after the runtime block (pytest, httpx, quickjs, ...)
    runtime = {"fastapi", "uvicorn", "pandas", "numpy"}
    return names & runtime


def test_runtime_code_imports_only_stdlib_and_declared_packages() -> None:
    import sys

    stdlib = set(sys.stdlib_module_names)
    local = set(RUNTIME_PACKAGES)
    declared = _declared_runtime_packages()
    assert declared == {"fastapi", "uvicorn", "pandas", "numpy"}
    found: set[str] = set()
    for path in _runtime_files():
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                found.add(node.module.split(".")[0])
    third_party = {name for name in found if name not in stdlib and name not in local}
    assert third_party <= declared, f"undeclared runtime import(s): {sorted(third_party - declared)}"
