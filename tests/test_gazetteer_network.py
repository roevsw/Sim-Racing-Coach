"""G1b follow-up (v0.3.7): `gazetteer add` says what it is doing and never waits in silence.

The open note this answers: *"`python3 -m analysis.gazetteer add --track TestRing --length 4300`
(no cached answer) hung for over two minutes with no output before it was killed"*.  Three things
were wrong, and each one is asserted below on the real fixtures:

1. **No line, ever.**  Nothing on the network path printed anything, so a driver could not tell a
   busy Overpass instance from a hung program.  Every stage of `add` now says what it is doing
   *before* it starts — the Overpass name query, the Nominatim place lookup, the Overpass `around`
   query and the relation fetch — and a stage served from the cache says nothing at all.
2. **No bound.**  `_http` made three attempts of up to 120 s plus 40 s of backoff, i.e. up to 400 s
   for one stage, and `fetch_relation` had no retry and no deadline of its own.  Now
   `REQUEST_TIMEOUT_S` (20 s) bounds one request, `STAGE_BUDGET_S` (45 s) one stage with its retries
   and backoff, and `ADD_NETWORK_BUDGET_S` (120 s) the whole `add`; a retry — and the wait before
   it — is only started while `MIN_ATTEMPT_S` of the stage is left.
3. **No way on.**  A failure now names every stage of the plan, which one stopped, and the
   `--relation <id>` command that settles the track without the search — and writes nothing.

The tests are offline.  `opener` is the transport (`opener(url, data, headers, timeout)` returns
bytes), so a transport that never answers, one for a machine with no network and one that answers an
HTML error page are all exercised without a socket.  `fast` scales the policy constants down to
fractions of a second, so the deadline tests take milliseconds; what is asserted is the wall clock,
not a mock count, because "it comes back" is the claim.

The fourth network stage was also untestable, and that is worth writing down because it is why the
suite said "offline" while it was not: `fetch_relation` called `urllib.request.urlopen` directly and
took no opener, so `opener=_no_network` could not see it.  `test_g1b_add_track`'s
`test_add_stops_at_the_anchor_when_no_recording_exists` was downloading relation 1741043 from
api.openstreetmap.org on every run.  `test_every_request_goes_through_the_caller_s_opener` pins the
fix.

What cannot be proved here: nothing is claimed for a Windows console.  A redirected Windows console
writes cp1252, and the escaping of a progress line is tested on a cp1252 stream — the same code path
the rig takes — but it is not a Windows run.
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import time
import urllib.error
import urllib.request
from functools import lru_cache
from pathlib import Path

import pytest
from real_drives import drive, needs

HERE = Path(__file__).resolve().parents[1]              # the repository root (tests/ is one below)
REPO = HERE
DATA = REPO / "analysis/data"
IMOLA_DUMP = DATA / "osm/relation-9291096.json"
IMOLA_SEARCH = DATA / "osm/search-imola-ams-2-imola-gp-2005.json"
NOS_DUMP = REPO / "docs/reference/tools/corners/rel38566.json"
NOS_SEARCH = DATA / "osm/search-nurburgring-2020-nordschleife-2025-24hr.json"
RIG = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
IMOLA = {"game": "AMS2", "track": "ImolaAMS2", "layout": "Imola_GP_2005", "length_m": 4912.52}

needs_rig = needs(RIG, "the 2026-11-29 11:34 recording")


def _load(name: str, path: Path):
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def gazetteer():
    return _load("gazetteer_m4net", REPO / "analysis/gazetteer.py")


@pytest.fixture
def fast(monkeypatch):
    """The shipped policy, scaled to milliseconds.  Nothing about it changes but the numbers.

    The module reads these names at call time (`Budget`, `_http`), so a test can shorten the
    deadline without reaching inside the code under test.
    """
    g = gazetteer()
    monkeypatch.setattr(g, "REQUEST_TIMEOUT_S", 0.05, raising=True)
    monkeypatch.setattr(g, "STAGE_BUDGET_S", 0.5, raising=True)
    monkeypatch.setattr(g, "ADD_NETWORK_BUDGET_S", 0.9, raising=True)
    monkeypatch.setattr(g, "MIN_ATTEMPT_S", 0.02, raising=True)
    monkeypatch.setattr(g, "RETRY_DELAYS", (0.02, 0.02), raising=True)
    return g


# ------------------------------------------------------------------ transports, all offline

def _no_network(url, data=None, headers=None, timeout=None):
    raise AssertionError(f"this test must run offline, but something requested {url}")


class Never:
    """A transport that accepts the request and never answers: it burns the timeout it is given.

    That is what a blocked socket does to the process: the call returns when the timeout it was
    handed expires.  Sleeping the grant rather than ignoring it keeps the deadline honest — a test
    that passed a silly timeout would take that long and say so.
    """

    def __init__(self) -> None:
        self.grants: list[float] = []

    def __call__(self, url, data=None, headers=None, timeout=None):
        self.grants.append(float(timeout))
        time.sleep(min(float(timeout), 1.0))
        raise TimeoutError("timed out")


class Dead:
    """A transport for a machine with no network: no address resolves, nothing is listening."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, url, data=None, headers=None, timeout=None):
        self.calls += 1
        raise urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))


class Server:
    """A canned network: Overpass answers in order, one Nominatim answer, one relation dump.

    `asked` records what was requested, so a test can say "four stages, four requests, one each"
    rather than counting calls to a mock.
    """

    def __init__(self, *, overpass=(), nominatim=None, api=None):
        self.overpass = list(overpass)
        self.nominatim = nominatim
        self.api = api
        self.asked: list[str] = []

    def __call__(self, url, data=None, headers=None, timeout=None):
        assert headers and "sim-coach" in headers["User-Agent"], "OSM asks for an identifying UA"
        assert timeout is not None and timeout > 0
        if "nominatim" in url:
            self.asked.append("nominatim")
            return json.dumps([] if self.nominatim is None else self.nominatim).encode()
        if "api.openstreetmap.org" in url:
            self.asked.append("api")
            assert self.api is not None, "this test did not expect a relation fetch"
            return self.api
        self.asked.append("overpass")
        answer = self.overpass.pop(0) if self.overpass else {"elements": []}
        return json.dumps(answer).encode()


def _place(name: str = "Imola, Emilia-Romagna, Italia", lat: float = 44.3535,
           lon: float = 11.7141) -> list[dict]:
    return [{"display_name": name, "lat": str(lat), "lon": str(lon),
             "class": "boundary", "type": "administrative"}]


def _relation(osm_id: int, name: str, tags: dict | None = None) -> dict:
    return {"elements": [{"type": "relation", "id": osm_id,
                          "tags": {"name": name, **(tags or {})}}]}


# ======================================================================================
# 1. A transport that never answers: back inside the deadline, with the way on
# ======================================================================================

def test_a_request_that_never_answers_comes_back_inside_the_deadline(fast, tmp_path):
    """The note's own command, an opener that never answers, and a wall-clock assertion."""
    never = Never()
    lines: list[str] = []
    started = time.monotonic()
    with pytest.raises(fast.AddRefused) as refused:
        fast.add_track(track="TestRing", length_m=4300.0, cache_dir=tmp_path / "cache",
                       data_dir=tmp_path / "data", progress=lines.append, opener=never)
    elapsed = time.monotonic() - started
    assert elapsed < 1.2, f"took {elapsed:.2f} s against a {fast.ADD_NETWORK_BUDGET_S:g} s budget"
    # the retries happened, and every request was given only the (short) request timeout
    assert len(never.grants) == 3                  # 1 attempt + the two `RETRY_DELAYS` entries
    assert max(never.grants) <= fast.REQUEST_TIMEOUT_S + 1e-9
    message = str(refused.value)
    assert "overpass-api.de" in message and "did not answer" in message
    assert "3 attempt(s)" in message
    assert "what was tried:" in message and "did not finish" in message
    assert "the place lookup" in message and "the around query" in message
    assert "the relation fetch on api.openstreetmap.org: not reached" in message
    assert "--relation <id>" in message and "openstreetmap.org/relation" in message
    assert "nothing was written." in message
    # it said what it was doing before it failed, and named the bound it was working to
    assert lines and "searching OSM for" in lines[0] and "TestRing" in lines[0]
    assert "overpass-api.de" in lines[0] and f"up to {fast.STAGE_BUDGET_S:g} s" in lines[0]
    # and it wrote nothing at all: no search answer, no half cache, no table, no catalogue
    assert not list((tmp_path / "cache").glob("search-*.json"))
    assert not list((tmp_path / "cache").glob("*.part"))
    assert not list((tmp_path / "data").glob("*-names.json"))
    assert not (tmp_path / "data" / "osm-tracks.json").exists()


def test_a_retry_wait_that_does_not_fit_the_stage_is_not_paid(monkeypatch, tmp_path):
    """The old 40 s of backoff cannot come out of a 0.3 s stage: one attempt, then out.

    `RETRY_DELAYS` is left at its shipped (10 s, 30 s) on purpose — the point is that a stage
    deadline makes those waits unreachable, so the test would take ten seconds if one were paid.
    """
    g = gazetteer()
    monkeypatch.setattr(g, "REQUEST_TIMEOUT_S", 0.05, raising=True)
    monkeypatch.setattr(g, "STAGE_BUDGET_S", 0.3, raising=True)
    monkeypatch.setattr(g, "ADD_NETWORK_BUDGET_S", 0.3, raising=True)
    monkeypatch.setattr(g, "MIN_ATTEMPT_S", 0.02, raising=True)
    never = Never()
    started = time.monotonic()
    with pytest.raises(g.AddRefused) as refused:
        g.search_relations("TestRing", "", cache_dir=tmp_path / "cache", opener=never,
                           progress=lambda line: None)
    elapsed = time.monotonic() - started
    assert elapsed < 0.5, f"took {elapsed:.2f} s: a backoff was paid that did not fit"
    assert len(never.grants) == 1
    message = str(refused.value)
    assert "1 attempt(s)" in message and "Overpass name query for 'TestRing'" in message


def test_a_dead_connection_is_not_waited_out(monkeypatch, tmp_path):
    """No address resolves or nothing listens: say so at once instead of retrying through 40 s.

    The shipped `RETRY_DELAYS` would cost 10 s + 30 s here; the assertion is that neither is paid.
    """
    g = gazetteer()
    monkeypatch.setattr(g, "STAGE_BUDGET_S", 30.0, raising=True)
    monkeypatch.setattr(g, "ADD_NETWORK_BUDGET_S", 30.0, raising=True)
    dead = Dead()
    started = time.monotonic()
    with pytest.raises(g.AddRefused) as refused:
        g.search_relations("TestRing", "", cache_dir=tmp_path / "cache", opener=dead,
                           progress=lambda line: None)
    assert time.monotonic() - started < 0.5
    assert dead.calls == 1
    assert "could not be reached" in str(refused.value)
    assert "not retried" in str(refused.value)


def test_an_attempt_is_not_started_with_less_than_the_minimum_left(monkeypatch):
    """A stage with 0.01 s left does not open a socket, and says so: 0 attempts."""
    g = gazetteer()
    monkeypatch.setattr(g, "MIN_ATTEMPT_S", 0.05, raising=True)
    never = Never()
    with pytest.raises(g.AddRefused) as refused:
        g._http(g.OVERPASS_URL, opener=never, budget=g.Budget(0.01), what="a test query")
    assert never.grants == []
    assert "0 attempt(s)" in str(refused.value) and "a test query" in str(refused.value)


def test_a_stage_cannot_outlive_the_add_that_owns_it(monkeypatch):
    """The per-stage bound is the smaller of `STAGE_BUDGET_S` and what the `add` has left."""
    g = gazetteer()
    monkeypatch.setattr(g, "STAGE_BUDGET_S", 10.0, raising=True)
    total = g.Budget(0.3, label="a test")
    assert total.stage("a stage").given_s == pytest.approx(0.3, abs=0.02)
    time.sleep(0.2)
    second = total.stage("a second stage")
    assert 0.0 <= second.given_s <= 0.15
    assert total.remaining() <= 0.12


# ======================================================================================
# 2. Every stage announces itself: four stages, four lines, four requests
# ======================================================================================

def test_every_network_stage_says_what_it_is_doing_before_it_starts(tmp_path):
    """The Imola search from nothing: name query, place lookup, around query, then the fetch.

    The answer is the real one (`analysis/data/osm/...`: the cached OSM search and relation
    9291096), served through the opener, so the whole path — including the length check that
    accepts the ring — runs offline.  It stops at the anchor, which needs a recording: that is
    where this test can still see the four lines.
    """
    g = gazetteer()
    server = Server(
        overpass=[{"elements": []},
                  _relation(9291096, "Autodromo Internazionale Enzo e Dino Ferrari",
                            {"type": "circuit"})],
        nominatim=_place(),
        api=IMOLA_DUMP.read_bytes())
    lines: list[str] = []
    with pytest.raises(g.AddRefused) as refused:
        g.add_track(track="ImolaAMS2", layout="Imola_GP_2005", length_m=IMOLA["length_m"],
                    cache_dir=tmp_path / "cache", data_dir=tmp_path / "data",
                    progress=lines.append, opener=server)
    assert "anchor has to be measured on a recording" in str(refused.value)  # it got past the ring
    assert server.asked == ["overpass", "nominatim", "overpass", "api"]      # one request each
    text = "\n".join(lines)
    assert "searching OSM for 'ImolaAMS2'" in text and "overpass-api.de" in text
    assert "the name query found 0 relation(s)" in text
    assert "looking up 'imola' as a place on nominatim.openstreetmap.org" in text
    assert "nominatim answered 'Imola, Emilia-Romagna, Italia'" in text
    assert "within 5000 m of 44.35350,11.71410" in text
    assert "the around query found 1 more relation(s)" in text
    assert "fetching OSM relation 9291096 from api.openstreetmap.org" in text
    assert "cached relation-9291096.json" in text
    order = [text.index(needle) for needle in (
        "searching OSM for", "looking up", "within 5000 m", "fetching OSM relation", "cached ")]
    assert order == sorted(order), "a stage announced itself after it had already run"
    assert (tmp_path / "cache" / "relation-9291096.json").is_file()
    assert not list((tmp_path / "data").glob("*-names.json"))


def test_a_hanging_place_stage_names_the_place_and_the_way_on(fast, tmp_path):
    """A stage that fails reports earlier stages as done and later ones as not reached."""
    def opener(url, data=None, headers=None, timeout=None):
        if "nominatim" in url:
            raise TimeoutError("timed out")
        return json.dumps({"elements": []}).encode()

    lines: list[str] = []
    with pytest.raises(fast.AddRefused) as refused:
        fast.search_relations("TestRing", "", cache_dir=tmp_path / "cache", opener=opener,
                              include_place=True, progress=lines.append)
    message = str(refused.value)
    assert "stopped in its place stage" in message
    assert "nominatim.openstreetmap.org" in message and "did not finish" in message
    assert "the name query for ['test', 'ring']" in message
    assert "done, 0 relation(s) came back" in message
    assert "the around query on overpass-api.de: not reached" in message
    assert "--relation <id>" in message
    assert not list((tmp_path / "cache").glob("search-*.json"))


def test_an_answer_that_is_not_json_is_a_refusal_not_a_traceback(fast, tmp_path):
    """A busy Overpass answers its own error page with 200: a refusal with advice, not a traceback."""
    def html(url, data=None, headers=None, timeout=None):
        return b"<html><body>Too many requests, please slow down</body></html>"

    with pytest.raises(fast.AddRefused) as refused:
        fast.add_track(track="TestRing", length_m=4300.0, cache_dir=tmp_path / "cache",
                       data_dir=tmp_path / "data", progress=lambda line: None, opener=html)
    message = str(refused.value)
    assert "not JSON" in message and "overpass-api.de" in message
    assert "--relation <id>" in message and "nothing was written." in message
    assert not list((tmp_path / "data").glob("*-names.json"))


# ======================================================================================
# 3. The relation fetch: the fourth stage, announced, bounded, cached once
# ======================================================================================

def test_the_relation_fetch_announces_itself_and_caches_once(tmp_path):
    """`fetch_relation` says what it asks for, writes the dump atomically, and is silent after."""
    g = gazetteer()
    body = NOS_DUMP.read_bytes()
    server = Server(api=body)
    lines: list[str] = []
    path = g.fetch_relation(38566, cache_dir=tmp_path / "cache", opener=server,
                            progress=lines.append)
    assert path.is_file() and path.read_bytes() == body
    assert lines[0].startswith("fetching OSM relation 38566")
    assert "api.openstreetmap.org" in lines[0] and "up to 20 s" in lines[0]
    assert lines[1] == f"cached relation-38566.json ({len(body)} bytes)"
    again = g.fetch_relation(38566, cache_dir=tmp_path / "cache", opener=_no_network,
                             progress=lines.append)
    assert again == path and len(lines) == 2          # a cached fetch says nothing


def test_a_relation_fetch_that_never_answers_writes_nothing(fast, tmp_path):
    """No half cache, no `.part`: a fetch that times out leaves the directory as it found it."""
    never = Never()
    cache = tmp_path / "cache"
    with pytest.raises(fast.AddRefused) as refused:
        fast.fetch_relation(9291096, cache_dir=cache, opener=never, progress=lambda line: None)
    message = str(refused.value)
    assert "the fetch of OSM relation 9291096 stopped" in message
    assert "api.openstreetmap.org" in message and "nothing was written" in message
    assert list(cache.glob("relation-*")) == [] and list(cache.glob("*.part")) == []


def test_every_request_goes_through_the_caller_s_opener(monkeypatch, tmp_path):
    """No request may reach `urlopen` when an opener was given — the bug that made a test fetch.

    The shipped `test_add_stops_at_the_anchor_when_no_recording_exists` was quietly downloading
    relation 1741043 from api.openstreetmap.org because `fetch_relation` bypassed `_http`.  Here
    both real transports are armed to fail and the fetch still succeeds, so the request is the
    opener's.
    """
    g = gazetteer()

    def armed(*args, **kwargs):
        raise AssertionError(f"the real transport was called: {args[:1]} {kwargs}")

    monkeypatch.setattr(g, "_urlopen", armed)
    monkeypatch.setattr(urllib.request, "urlopen", armed)
    body = IMOLA_DUMP.read_bytes()
    path = g.fetch_relation(9291096, cache_dir=tmp_path / "cache", opener=Server(api=body),
                            progress=lambda line: None)
    assert path.read_bytes() == body


# ======================================================================================
# 4. The cached path: silent, and still the same answer
# ======================================================================================

def test_a_cached_search_says_nothing_about_the_network(tmp_path):
    """The shipped Imola search answer: no line, no request, the same two stages."""
    g = gazetteer()
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / IMOLA_SEARCH.name).write_bytes(IMOLA_SEARCH.read_bytes())
    lines: list[str] = []
    doc = g.search_relations(IMOLA["track"], IMOLA["layout"], cache_dir=cache, opener=_no_network,
                             include_place=True, progress=lines.append)
    assert doc["stages"] == ["name", "place"]
    assert [c["osm_id"] for c in doc["candidates"]][-1] == 9291096
    assert lines == []


@needs_rig
def test_a_cached_add_is_silent_and_states_the_bounds_it_was_given(tmp_path):
    """The real 11:34 drive with a cached search and a cached ring: no network line at all."""
    g = gazetteer()
    data = tmp_path / "data"
    data.mkdir()
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "relation-38566.json").write_bytes(NOS_DUMP.read_bytes())
    doc = json.loads(NOS_SEARCH.read_text(encoding="utf-8"))
    doc["candidates"] = [c for c in doc["candidates"] if c["osm_id"] == 38566]
    (cache / NOS_SEARCH.name).write_text(json.dumps(doc), encoding="utf-8")
    lines: list[str] = []
    summary = g.add_track(folder=str(RIG), cache_dir=cache, data_dir=data,
                          progress=lines.append, opener=_no_network)
    assert summary["requests"] == [] and summary["anchor"]["status"] == "measured"
    assert lines == [], lines
    assert summary["network"]["budget_s"] == g.ADD_NETWORK_BUDGET_S
    assert summary["network"]["request_timeout_s"] == g.REQUEST_TIMEOUT_S
    assert summary["network"]["stage_budget_s"] == g.STAGE_BUDGET_S
    assert Path(summary["wrote"][0]).is_file()


# ======================================================================================
# 5. The console: the line a driver sees, on a code page that may not carry it
# ======================================================================================

def test_a_progress_line_is_not_the_thing_that_ends_the_command(monkeypatch):
    """A redirected Windows console writes cp1252; a name it cannot carry is escaped, not raised.

    The code path the rig takes, forced here: `print` to a strict cp1252 stream.  This is not a
    Windows run — it is the encoding rule the rig needs, exercised on every platform.
    """
    g = gazetteer()
    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stderr", stream)
    g._say("searching OSM for 'N\u00fcrburgring \u9234\u9e7f' ...")
    stream.flush()
    written = buffer.getvalue().decode("cp1252")
    assert "searching OSM for" in written and "N\\xfcrburgring" in written
    assert "\\u9234\\u9e7f" in written                       # escaped, not dropped, not raised


# ======================================================================================
# 6. The note's own command, through argparse
# ======================================================================================

def test_the_note_s_command_says_something_and_writes_nothing(monkeypatch, tmp_path, capsys):
    """`add --track TestRing --length 4300` with no cache: a line on the console, a refusal.

    The transport is `Dead`, which is what a machine with no network looks like; the point is the
    shape of the run, not the network: something is printed at once, the command returns with the
    way on, and the shipped catalogue and `analysis/data` are untouched.
    """
    g = gazetteer()
    monkeypatch.setattr(g, "STAGE_BUDGET_S", 0.3, raising=True)
    monkeypatch.setattr(g, "ADD_NETWORK_BUDGET_S", 0.3, raising=True)
    monkeypatch.setattr(g, "REQUEST_TIMEOUT_S", 0.05, raising=True)
    monkeypatch.setattr(g, "MIN_ATTEMPT_S", 0.02, raising=True)
    monkeypatch.setattr(g, "RETRY_DELAYS", (), raising=True)
    dead = Dead()
    monkeypatch.setattr(g, "_urlopen", dead)
    catalogue = REPO / "analysis/data/osm-tracks.json"
    before = catalogue.read_bytes()
    started = time.monotonic()
    code = g._main(["add", "--track", "TestRing", "--length", "4300", "--dry-run",
                    "--cache-dir", str(tmp_path / "cache")])
    assert time.monotonic() - started < 0.5
    out, err = capsys.readouterr()
    assert code == 1
    assert "osm: searching OSM for 'TestRing'" in err and "overpass-api.de" in err
    assert "refused:" in out and "--relation <id>" in out
    assert dead.calls == 1
    assert catalogue.read_bytes() == before
    assert not list((REPO / "analysis/data").glob("test-ring*names.json"))


def test_a_busy_overpass_is_retried_once_and_its_wait_is_capped(monkeypatch, tmp_path):
    """429 with `Retry-After`: retried when the wait fits the stage, and not paid when it does not.

    The answer is the Overpass instance's own "queue is full" signal.  A retry is right (a
    donation-funded server asked once more is not being hammered); paying a requested 30 s wait out
    of a 0.4 s stage is not, so that case stops after one attempt and says it did not answer.
    """
    g = gazetteer()
    monkeypatch.setattr(g, "REQUEST_TIMEOUT_S", 0.05, raising=True)
    monkeypatch.setattr(g, "STAGE_BUDGET_S", 0.4, raising=True)
    monkeypatch.setattr(g, "ADD_NETWORK_BUDGET_S", 0.4, raising=True)
    monkeypatch.setattr(g, "MIN_ATTEMPT_S", 0.02, raising=True)
    monkeypatch.setattr(g, "RETRY_DELAYS", (0.02,), raising=True)
    calls: list[str] = []

    def answer(wait: str):
        def busy(url, data=None, headers=None, timeout=None):
            calls.append(wait)
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {"Retry-After": wait}, None)
        return busy

    with pytest.raises(g.AddRefused) as retried:            # the wait fits: one retry
        g.search_relations("TestRing", "", cache_dir=tmp_path / "a", opener=answer("0.01"),
                           progress=lambda line: None)
    assert len(calls) == 2 and "2 attempt(s)" in str(retried.value)
    assert "could not be reached" not in str(retried.value)  # busy, not dead: don't say "unreachable"

    calls.clear()
    started = time.monotonic()
    with pytest.raises(g.AddRefused) as refused:            # the wait does not fit: not paid
        g.search_relations("TestRing", "", cache_dir=tmp_path / "b", opener=answer("30"),
                           progress=lambda line: None)
    assert time.monotonic() - started < 0.5
    assert len(calls) == 1
    assert "did not answer" in str(refused.value)
    assert "could not be reached" not in str(refused.value)


def test_the_add_help_states_the_bound(capsys):
    """A bound nobody can read is not a promise: `add --help` prints the three numbers."""
    g = gazetteer()
    with pytest.raises(SystemExit) as exited:
        g._main(["add", "--help"])
    assert exited.value.code == 0
    out = " ".join(capsys.readouterr().out.split())        # argparse wraps; compare phrases
    assert "20 s per request" in out and "45 s per stage" in out and "120 s for the whole" in out
    assert "--relation <id>" in out
