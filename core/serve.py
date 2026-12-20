"""The local server (CONTRACT.md §10). Binds 127.0.0.1 only."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import shutil
import socket
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from contextlib import asynccontextmanager
from contextvars import ContextVar

from urllib.parse import parse_qs, quote, urlencode, urlsplit

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import (HTMLResponse, JSONResponse, RedirectResponse, Response,
                           StreamingResponse)

from core.contract import CONTRACT_VERSION, FORMAT_VERSION
from core import driver as core_driver
from core import (memory, map_view, overlay_feed, profiles as profiles_mod, spoken_cues, state,
                  target_time)
from core import verdicts as verdict_cache
from core.session import (forget_stored_answer, is_invalid_lap, list_session_folders, one_walk,
                          read_json, row_class, stored_answer, stored_only, stored_ok,
                          summary)
from laps import factstore

APP_VERSION = "0.4.10"
DEFAULT_PORT = 8765
REPLAY_PORT = 8766          # A5: a replay is a second instance by nature; it never wants the live port
ROOT = Path(__file__).resolve().parent.parent
SESSIONS_DIR = ROOT / "sessions"
EXPORTS_DIR = ROOT / "exports"   # A16: one zip per session, sent by the driver
IMPORT_STAGING = ROOT / ".scratch" / "incoming"   # G17: an upload is checked here, never in sessions/

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Start recording only once the port is bound.

    `main()` used to start the service before `uvicorn.run`, so a replay that died because the port
    was already taken still wrote a session folder — 4,001 frames measured on v0.1.16.
    """
    if _service is not None:
        _service.start()
    # G15 (2026-12-04), and since v0.3.25 **one sweep in one other process**: the verdict store
    # for every folder on disk, then each folder's facts, its column stores, its page record and the
    # stored ideal — the whole of what a first page over the pool builds (`237 s once` on the rig,
    # "facts built"; a first visit to a single drive 1-15 s). It used to be a daemon thread here,
    # which shares the interpreter lock with the recorder's loop: the rig's own words were *"this
    # must not share the lock with recording"*. `core.warm.spawn_worker` starts `core.warm_worker`
    # detached, at idle priority, with no pipe and no `wait()`, and no page ever waits for it.
    # `SIMCOACH_WARM=0` turns it off; `SIMCOACH_WARM=thread` keeps it in this process (a test).
    # Only `main()` starts it: a test client enters this lifespan too, and a test that counts what a
    # page reads must not have a sweep working on its folder in the background (the sweep is never
    # waited for, so it could also outlive the test that started it).
    if _STARTED_BY_MAIN:
        #: **Every drive's store is renamed to its identity name first — one pass, before a page or the
        #: sweep** (v0.3.35, the driver's point). Doing it as the sweep reaches each drive is not enough:
        #: a page opened early asks for the identity name, finds nothing, and builds the answer again or
        #: writes a second folder. 86 renames with a record-hash check are seconds (the rig hashed its
        #: whole store in 3.2 s), and it is silent unless something was left alone.
        from laps import facts as _facts

        adopted = _facts.adopt_all(SESSIONS_DIR)
        #: **The number the rig pastes** (v0.3.35): how many drives were adopted, how many had several
        #: old folders folded into one, how many were left, and how many records carry a span no
        #: measurement could have made. **Printed every start** — the span count is the one a rig reads
        #: before and after an install, and a count that only appears when it is non-zero cannot be read
        #: as "0" from a log that has no line in it.
        #: **One line every start, and the span count in it either way** (v0.3.35): a record `migrate`
        #: re-encoded without its span (v0.3.32–v0.3.34) is not a wrong number to be argued with — it is
        #: a record no measurement could have made. The count is printed here and the **sweep** measures
        #: them (`core.warm`): one 25 km lap costs 55–79 ms, so a store full of them is a minute the first
        #: page must not wait for.
        if adopted.get("by_another"):
            print(f"[Sim Coach] store: the other window is adopting it; this one waited "
                  f"{adopted['waited_s']} s and serves as it stands", flush=True)
        else:
            print(f"[Sim Coach] store: {adopted['moved']} adopted, {adopted['merged']} merged, "
                  f"{len(adopted['left'])} left, of {adopted['drives']} drive(s) in "
                  f"{adopted['seconds']} s"
                  + (f"; {adopted['stale']} record(s) stale and left out, "
                     f"{adopted['recomputed']} lap(s) measured again"
                     if adopted["stale"] else "")
                  + f"; {adopted['zero_span']} record(s) with a 0–0 span"
                  + (" (the sweep measures them again)" if adopted["zero_span"] else "")
                  + (f" (waited {adopted['waited_s']} s for the other window)"
                     if adopted.get("waited_s") else ""), flush=True)
            for line in adopted["left"][:5]:
                print(f"[Sim Coach]   {line}", flush=True)
        _start_cleanup_then_warm()
        #: The overlay's numbers, worked out by one thread at a fixed rate into a snapshot that
        #: `/api/overlay/state` only copies. It is started here, next to the sweep, because it reads
        #: the recorder's state and there is nothing to read before the port is bound; a test client
        #: never starts it, so a test that counts what a render reads keeps counting only that.
        #: This module's own `service_state` and folder are handed over, never looked up: the window
        #: runs as `python -m core.serve`, so this module is `__main__`, and `import core.serve` from
        #: the feed would load a second copy with no recorder in it ("no source attached").
        overlay_feed.start(read_state=service_state, sessions_dir=lambda: SESSIONS_DIR)
        #: v0.4.10: the spoken cues — one daemon thread (`core.spoken_cues`) that reads the
        #: recorder's state and the overlay snapshot at four ticks a second and speaks a short
        #: sentence at a quiet moment. Started here for the overlay feed's own reason: there is
        #: nothing to read before the port is bound, and a test client starts neither thread.
        #: Off by default: until the driver switches cues on, a tick only stats the settings file.
        spoken_cues.start(read_state=service_state, read_snapshot=overlay_feed.answer,
                          first=lambda: getattr(getattr(_service, "adapter", None), "source_id", "")
                          == "native_ams2")
        _start_preparing_history()
        _start_thread_cpu_log()               # LOCAL FIX L76: only when its setting names a file
    try:
        yield
    finally:
        spoken_cues.stop()
        overlay_feed.stop()
        if _service is not None:
            _service.stop()


def _start_cleanup_then_warm() -> None:
    """The driver's automatic clean-up (`core.thinning`), then the warm-up sweep — in one background
    thread, so a window's recording and its pages never wait for either.

    The clean-up goes first so the sweep works out each thinned drive once, from what is left. It
    usually finds nothing to do (on the rig, 2026-12-14, the sweep started one second after the
    clean-up began). Whatever it does is one line in the console; if it fails, the line says why, and
    the sweep starts all the same.
    """
    import threading

    def work() -> None:
        try:
            from core import thinning

            def forget(name: str) -> None:
                _forget_session(name)
                _forget_twins(name)

            # With profiles on, a window cleans the active profile's drives only; off, every drive on
            # disk. A profile file that cannot be read stops it: nothing is deleted on a guess. The
            # name files beside the drives are never touched.
            result = thinning.run(SESSIONS_DIR, forget=forget,
                                  driver=profiles_mod.clean_up_filter())
            print(f"[Sim Coach] {result['sentence']}", flush=True)
        except Exception as exc:
            print(f"[Sim Coach] clean-up did not run: {type(exc).__name__}: {exc}", flush=True)
        from core import warm
        warm.start_warm()

    threading.Thread(target=work, name="sim-coach-cleanup", daemon=True).start()


app = FastAPI(title="Sim Coach", docs_url=None, redoc_url=None, lifespan=_lifespan)

# LOCAL FIX L87 (security review 2026-12-12, finding 1). The server listens on 127.0.0.1 only, but a
# browser lets any website send requests to it: measured on the same FastAPI, a "delete drive" POST
# from a foreign Origin and one carrying a foreign Host (DNS rebinding) both reached the handler. So
# every request must name this PC as its host, and every request that changes something must come
# from the app's own page (or from no page at all: a script, a test). Nothing the app's own pages do
# is refused — they ask their own origin — and a refusal says why, as a 403.
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
#: Extra host names a test run may add (the test client calls itself `testserver`). Comma-separated;
#: empty for the app. `tests/conftest.py` sets it; nothing the driver runs does.
TEST_HOSTS_SETTING = "SIMCOACH_TEST_HOSTS"
_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _host_name(value: str) -> str:
    """`127.0.0.1:8765` -> `127.0.0.1`, `[::1]:8765` -> `::1`, `localhost` -> `localhost`."""
    text = (value or "").strip().lower()
    if text.startswith("["):
        return text[1:text.find("]")] if "]" in text else text
    return text.rsplit(":", 1)[0] if text.count(":") == 1 else text


def request_refusal(method: str, host: str, origin: str | None, fetch_site: str | None) -> str | None:
    """Why this request may not be answered, or None. A pure function, so the tests are the rule."""
    extra = {name.strip().lower() for name in os.environ.get(TEST_HOSTS_SETTING, "").split(",")
             if name.strip()}
    if _host_name(host) not in LOCAL_HOSTS | extra:
        return (f"Sim Coach answers only on this PC (127.0.0.1 or localhost), and this request was "
                f"addressed to {host or 'no host'}; nothing was done")
    if (method or "").upper() in _CHANGING_METHODS:
        if fetch_site and fetch_site.lower() not in ("same-origin", "none"):
            return ("this action came from another website (Sec-Fetch-Site: "
                    f"{fetch_site}); only Sim Coach's own page can change your drives, so nothing "
                    "was done")
        if origin is not None:
            parts = urlsplit(origin)
            if origin == "null" or parts.scheme not in ("http", "https") \
                    or parts.netloc.lower() != (host or "").strip().lower():
                return (f"this action came from {origin}, not from Sim Coach's own page; only the "
                        f"app's own page can change your drives, so nothing was done")
    return None


#: The page address a request is for, so the profile bar can come back to it after a switch.
_CURRENT_PATH: ContextVar[str] = ContextVar("simcoach_current_path", default="/")


@app.middleware("http")
async def _only_this_pc(request: Request, call_next):
    why = request_refusal(request.method, request.headers.get("host", ""),
                          request.headers.get("origin"), request.headers.get("sec-fetch-site"))
    if why:
        return JSONResponse({"detail": why}, status_code=403)
    query = request.url.query
    # a page drawn in answer to a form has no address to come back to
    here = request.url.path + ("?" + query if query else "") if request.method == "GET" else "/"
    token = _CURRENT_PATH.set(here)
    try:
        return await call_next(request)
    finally:
        _CURRENT_PATH.reset(token)


_started = time.time()
_service = None  # set by main()
#: True from `main()` on: the start-up sweep is for the app the driver runs, not for a test client.
_STARTED_BY_MAIN = False


def service_state() -> dict:
    if _service is None:
        return {"recording": False, "connected": False, "message": "no source attached"}
    return _service.state()


@app.get("/api/health")
def health() -> dict[str, object]:
    return {
        "ok": True,
        "app_version": APP_VERSION,
        "contract_version": CONTRACT_VERSION,
        "format_version": FORMAT_VERSION,
        "uptime_s": round(time.time() - _started, 1),
    }


@app.get("/api/overlay/state")
def overlay_state() -> JSONResponse:
    """What an overlay on another screen needs from Sim Coach, and nothing it can read itself.

    The answer is worked out by one background thread at two refreshes a second
    (`core.overlay_feed`) and this handler copies it: a request reads no lap and opens no file, so no
    amount of polling can make the drive re-read a lap. The **`car` block** is the one part built per
    request, from the recorder's live state, because a gear warning cannot wait for the next build; it
    costs one `RecorderService.state()` — about 3 µs, and that call takes the lock the frame thread
    holds while it consumes a batch, so a request can wait for a frame while the recording itself only
    pays the 3 µs. `age_s` says how old the numbers are and `stale` says the thread has stopped; `note`
    says, in words, why a value is missing.

    Read-only by construction: no body, no query that changes anything, and no cache, so an overlay
    never draws yesterday's number as today's.
    """
    return JSONResponse(content=overlay_feed.answer(), headers={"Cache-Control": "no-store"})


@app.get("/api/overlay/settings")
def overlay_settings() -> dict:
    """Which lap the overlay's gap is measured against, and what the page may offer.

    The choice is the driver's, so it is stored (`overlay_feed.write_settings`) and read back by the
    overlay's thread; this route only reads it. `choices` is the same list the page's control draws,
    so a page and this answer cannot disagree about what exists.
    """
    settings = overlay_feed.read_settings()
    return {"reference": settings["reference"], "allow_invalid": settings["allow_invalid"],
            "default": overlay_feed.DEFAULT_REFERENCE,
            "choices": [{"value": value, "says": says}
                        for value, says in overlay_feed.REFERENCE_CHOICES]}


@app.post("/api/overlay/settings")
async def set_overlay_settings(request: Request):
    """Save the driver's choice: the page's own form (`form`) or a script (`json`).

    The page posts a form so it needs no script of its own, and the answer to that is a redirect back
    to the page; anything else posts JSON and is answered with what was saved. A kind this build does
    not offer is a 400 with a sentence, never a silent fallback — the file on disk is the driver's
    answer, and it should not disagree with what the page showed.
    """
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    from_page = content_type == "application/x-www-form-urlencoded"
    if content_type == "application/json":
        try:
            payload: object = await request.json()
        except Exception:
            return JSONResponse({"detail": "the settings must be a JSON object"}, status_code=400)
    elif from_page:
        #: `request.form()` needs `python-multipart`, which this app does not ship and does not need:
        #: the page's own form is `application/x-www-form-urlencoded`, which is `a=1&b=2` and is read
        #: here with the standard library. Nothing else is accepted.
        fields = parse_qs((await request.body()).decode("utf-8", "replace"))
        payload = {"reference": (fields.get("reference") or [""])[-1],
                   "allow_invalid": (fields.get("allow_invalid") or [""])[-1]}
    else:
        return JSONResponse({"detail": "send the settings as a form or as JSON"}, status_code=415)
    try:
        saved = overlay_feed.write_settings(payload)
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    if from_page:
        return RedirectResponse(url="/", status_code=303)
    return JSONResponse(saved)


@app.get("/api/cues/settings")
def cue_settings() -> dict:
    """The spoken cue switches, what the page may offer, and what the engine is doing.

    Read from `spoken-cues.json` in the app's state root (`core.spoken_cues`), the same file the
    cue thread reads four times a second. `cues` is the same list the page's control draws, so a
    page and this answer cannot disagree about what exists; `voice` is the sentence this computer's
    voice says about itself (on a computer without the Windows voice it says so, and a cue is not
    drawn as spoken), and `problem` is a plain sentence when the file exists but could not be used.
    """
    settings, problem = spoken_cues.read_with_problem()
    engine = spoken_cues.status()
    return {"enabled": settings["enabled"], "lap": settings["lap"], "target": settings["target"],
            "pit": settings["pit"], "rate": settings["rate"], "volume": settings["volume"],
            "default": dict(spoken_cues.DEFAULT_SETTINGS),
            "cues": [{"key": key, "label": label, "says": says}
                     for key, label, says in spoken_cues.CUES],
            "problem": problem,
            "voice": str(engine.get("voice") or ""),
            "voice_ready": bool(engine.get("voice_ready")),
            "last_text": str(engine.get("last_text") or ""),
            "last_reason": str(engine.get("last_reason") or ""),
            "last_error": str(engine.get("last_exception") or engine.get("last_error") or ""),
            "other_window": bool(engine.get("other_window")),
            "spoken": int(engine.get("spoken") or 0),
            "dropped": int(engine.get("dropped") or 0)}


@app.post("/api/cues/settings")
async def set_cue_settings(request: Request):
    """Save the spoken cue switches: the page's own form (`form`) or a script (`json`).

    The page posts a form so it needs no script of its own, and the answer to that is a redirect
    back to the run page; anything else posts JSON and is answered with what was saved. A value
    this build cannot use is a 400 with a sentence, never a silent fallback: the file on disk is
    the driver's answer and must not disagree with what the page showed. Nothing here touches a
    drive folder or reaches the network.
    """
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    from_page = content_type == "application/x-www-form-urlencoded"
    if content_type == "application/json":
        try:
            payload: object = await request.json()
        except Exception:
            return JSONResponse({"detail": "the spoken cue settings must be a JSON object"},
                                status_code=400)
        stored, unreadable = spoken_cues.read_with_problem()
        if isinstance(payload, dict) and not unreadable:
            payload = {**stored, **payload}          # what is not sent stays as it is
    elif from_page:
        #: The same standard-library form reading `/api/overlay/settings` uses: the page's own
        #: form is `application/x-www-form-urlencoded`, and `python-multipart` is not shipped.
        #: The hidden `0` before each checkbox means an unticked box still says "off" instead of
        #: disappearing, so saving with the switch off keeps the driver's cue choices.
        fields = parse_qs((await request.body()).decode("utf-8", "replace"))
        payload = {key: fields[key][-1]
                   for key in ("enabled", "lap", "target", "pit", "rate", "volume") if fields.get(key)}
        stored, unreadable = spoken_cues.read_with_problem()
        if not unreadable:
            payload = {**stored, **payload}          # each form holds its own part
    else:
        return JSONResponse({"detail": "send the spoken cue settings as a form or as JSON"},
                            status_code=415)
    try:
        saved = spoken_cues.write_settings(payload)
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    except OSError:
        return JSONResponse({"detail": "the spoken cue settings could not be saved: another program "
                                       "holds the file, or the disk is full; nothing was changed"},
                            status_code=500)
    if from_page:
        return RedirectResponse(url="/#voice", status_code=303)
    return JSONResponse(saved)


@app.post("/api/cues/try")
async def try_cue_voice(request: Request):
    """Say one sentence now, on or off, at the volume and speed of the form that asks, which are kept."""
    from fastapi.concurrency import run_in_threadpool

    fields = parse_qs((await request.body()).decode("utf-8", "replace"))
    sent = {key: fields[key][-1] for key in ("lap", "target", "pit", "rate", "volume") if fields.get(key)}
    stored, unreadable = spoken_cues.read_with_problem()
    try:
        if sent and not unreadable:
            await run_in_threadpool(spoken_cues.write_settings, {**stored, **sent})
        said = await run_in_threadpool(spoken_cues.try_voice)
    except (ValueError, OSError) as exc:
        said = spoken_cues.say_on_page(f"The voice settings could not be saved: {exc}")
    if "application/json" in (request.headers.get("accept") or ""):
        return JSONResponse({"sentence": said})
    return RedirectResponse(url="/#voice", status_code=303)


@app.get("/api/target/settings")
def target_settings() -> dict:
    """The driver's target lap times: the switch, and one time per car, track and layout.

    Read from `target-times.json` in the app's state root (`core.target_time`), the same file the
    overlay feed and the second screen read. `problem` is a plain sentence when the file exists but
    could not be used, so a page can say so instead of showing "no target set".
    """
    settings, problem = target_time.read_with_problem()
    return {"enabled": settings["enabled"], "targets": settings["targets"], "problem": problem}


@app.post("/api/target/settings")
async def set_target_settings(request: Request):
    """Save or clear the driver's target lap time for one car, track and layout.

    The page's own form (`form`, no script) answers a redirect back to the run page; JSON answers
    what was saved. A time this build cannot read, or an entry without a car, track and layout, is
    a 400 with a plain sentence and the file on disk is left as it was. Nothing here touches a
    drive folder: the target is the driver's setting, never part of a drive's record.
    """
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    from_page = content_type == "application/x-www-form-urlencoded"
    if content_type == "application/json":
        try:
            payload: object = await request.json()
        except Exception:
            return JSONResponse({"detail": "the target lap time settings must be a JSON object"},
                                status_code=400)
        if not isinstance(payload, dict):
            return JSONResponse({"detail": "the target lap time settings must be a JSON object"},
                                status_code=400)
        fields: dict[str, object] = payload
    elif from_page:
        raw = parse_qs((await request.body()).decode("utf-8", "replace"))
        fields = {key: values[-1] for key, values in raw.items() if values}
    else:
        return JSONResponse({"detail": "send the target lap time as a form or as JSON"},
                            status_code=415)
    action = str(fields.get("action") or "save").strip().lower()
    where = {key: fields.get(key) for key in ("car", "track", "layout")}

    def refused(sentence: str) -> Any:
        # the page's own form is sent back to the page with the sentence, open at the control; a
        # script gets the sentence as JSON
        if from_page:
            return RedirectResponse(url="/?target_error=" + quote(sentence, safe=""), status_code=303)
        return JSONResponse({"detail": sentence}, status_code=400)

    not_saved = ("the target could not be saved: another program holds target-times.json, or the "
                 "disk is full; nothing was changed")
    try:
        # a file that cannot be read is never written over: the other targets are in it
        current = target_time.for_change()
    except ValueError as exc:
        return refused(str(exc))
    if action == "clear":
        try:
            saved = target_time.write_settings(target_time.clear_target(current, where))
        except ValueError as exc:
            return refused(str(exc))
        except OSError:
            return refused(not_saved)
    elif action == "save":
        source_time = (fields.get("time_s") if fields.get("time_s") is not None
                       else fields.get("time"))
        if source_time is None:            # an empty box is not sent by a form: ask for the time
            source_time = ""
        try:
            updated = target_time.set_target(current, where, source_time)
        except ValueError as exc:
            return refused(str(exc))
        if "enabled" in fields:
            updated = {"enabled": target_time.as_flag(fields.get("enabled"),
                                                      bool(current.get("enabled", True))),
                       "targets": updated["targets"]}
        try:
            saved = target_time.write_settings(updated)
        except OSError:
            return refused(not_saved)
    else:
        return refused("there is no action called " + repr(action)
                       + "; the actions are save and clear")
    if from_page:
        return RedirectResponse(url="/", status_code=303)
    return JSONResponse(saved)


@app.get("/api/live/state")
def live_state() -> dict:
    """The recorder's state, plus what the start-up sweep is doing and **at what priority**.

    The rig's v0.3.26 check could only see the sweep's priority in Task Manager, and that number
    cannot answer the question the rig asked (2026-12-05, step 1: *"the working one runs at Normal
    priority, not Low"*): Windows' background mode lowers CPU **and** I/O priority and leaves
    `PriorityClass` as it was, so `NORMAL` next to a working sweep is expected, not a fault. The
    proof of the mode is the documented `PROCESS_MODE_BACKGROUND_END` probe
    (`ingest.facts_worker._go_idle`), and since v0.3.27 the worker files that report instead of
    dropping it: `warm.priority` carries `asked` (the creation flags and the mode), `mode`,
    `confirmed`, `priority_class`, the worker's pid, whether it is still running, and every worker
    that reported for this pool — the loser of the claim included.

    **`map` is the whole track, in metres, for the little map on the page** — not the overlay's `map`
    block, which is four pixel positions inside the map overlay's own 200 x 200 box. It is here rather
    than at an address of its own because the page already asks this question every two seconds and
    a second request per poll is the thing the panel was built to avoid; it is a whole lap, so the
    page has a track to draw from the first metre of the first drive instead of only the metres
    already covered. What it costs, measured: an answer that is 2.7 kB larger while a drive records
    on a track SimHub has a map for, and 7.6 us to copy — the file is read once (see `_page_map_length`
    and `map_view.outline_for`). No map file, or a drive whose length is not known yet, gives empty
    lists and `note` saying which of the two it is.
    """
    state = dict(service_state())
    try:
        from core import warm

        state["warm"] = {"priority": warm.priority_state()}
    except Exception:                     # a state we cannot read is a state, never a 500
        state["warm"] = {"priority": {"running": False, "note": "the sweep's state could not be read"}}
    state["map"] = page_map_block(state)
    state["boot"] = f"{_started:.3f}"              # an open page sees by it that the app was started again
    return state


#: The length a page's map is drawn for, remembered per drive: `session.json`'s own `track_length_m`,
#: which cannot change within one drive, so the poll does not read a file for it every two seconds.
#: Only a length that was found is remembered — a drive whose metadata has not reached the disk yet
#: is asked again on the next poll — and the memory is dropped whole past a few drives, so a long
#: evening of driving cannot grow it.
_PAGE_MAP_LENGTH: dict[str, float] = {}
_PAGE_MAP_LENGTH_KEEP = 8


def _page_map_length(session_id: str | None) -> float | None:
    """The track length `session.json` states for the drive being recorded, or None.

    `read_json` is the reader the recorder's own writers are safe with (it waits out the instant in
    which Windows is replacing the file); anything else that goes wrong is a page with no map, never
    a 500 on a poll.
    """
    if not session_id:
        return None
    known = _PAGE_MAP_LENGTH.get(session_id)
    if known is not None:
        return known
    length: float | None = None
    try:
        stated = read_json(_session_folder(session_id) / "session.json").get("track_length_m")
        if isinstance(stated, (int, float)) and not isinstance(stated, bool) and float(stated) > 0:
            length = float(stated)
    except (HTTPException, OSError, ValueError, AttributeError):
        length = None
    if length is not None:
        if len(_PAGE_MAP_LENGTH) >= _PAGE_MAP_LENGTH_KEEP:
            _PAGE_MAP_LENGTH.clear()
        _PAGE_MAP_LENGTH[session_id] = length
    return length


def page_map_block(state: dict) -> dict:
    """The run page's map: SimHub's own outline for this drive's track, in metres, or why not.

    Sim Coach's own outline is built from a drive's positions, so a drive that has just begun has
    three metres of it. SimHub keeps one outline per track already, averaged over the laps other
    players drove (`core/map_view.py`), and the page draws that instead — from the first metre, and
    read-only: the file is opened for reading and nothing about it is written or moved.

    The fallback is stated, not silent: no file for this length gives empty lists and `note`, and the
    page then draws the metres the car has covered, as it did before.
    """
    blank: dict[str, Any] = {"source": None, "length_m": None, "points": 0, "x": [], "z": [],
                             "note": ""}
    if not state.get("recording"):
        return blank
    length = _page_map_length(state.get("session_id"))
    if length is None:
        blank["note"] = "this drive's track length is not on disk yet"
        return blank
    outline = map_view.outline_for(length)
    if outline is None:
        blank["length_m"] = round(length, 1)
        blank["note"] = (map_view.LAST_ERROR
                         or f"no SimHub map file for this track ({length:.0f} m): the outline is the "
                            f"metres this drive has covered")
        return blank
    return {"source": outline.source, "length_m": round(outline.length_m, 1),
            # SimHub's map files hold AMS2's z with the opposite sign: measured on the rig, a native
            # drive's path lies a median 68 m to 3.1 km off the outline as stored, and 3.6-28 m off it
            # with z negated (Monza, Imola, Laguna Seca, Sebring, Nordschleife). The page draws the
            # car from the game's own x/z, so the outline is turned into the game's frame here.
            "points": len(outline), "x": list(outline.x), "z": [-value for value in outline.z],
            "note": ""}


def _session_folder(session_id: str) -> Path:
    """`{id}` is a folder name the driver can read (CONTRACT §10), never a path."""
    # LOCAL FIX L87 (security review 2026-12-12, finding 4): `:` too — on Windows `sessions / "C:x"`
    # is `C:x`, a folder on another drive — and the folder must sit directly inside the sessions folder
    if not session_id or ".." in session_id or "/" in session_id or "\\" in session_id \
            or ":" in session_id:
        raise HTTPException(status_code=404, detail="no such session")
    folder = SESSIONS_DIR / session_id
    if folder.parent != SESSIONS_DIR or folder.name != session_id:
        raise HTTPException(status_code=404, detail="no such session")
    if not (folder / "session.json").is_file():
        raise HTTPException(status_code=404, detail="no such session")
    return folder


@app.post("/api/session/end")
def end_session() -> dict:
    """Close the session now, exactly as the app's own close does (A16).

    The folder ends complete — laps written, `session.inprogress` gone, handles released — and the
    next frame on track opens a new one. `detail` carries the reason when it could not be closed.
    """
    if _service is None:
        raise HTTPException(status_code=409, detail="no source attached")
    result = _service.end_session()
    if not result.get("ok"):
        raise HTTPException(status_code=409,
                            detail=result.get("error") or "could not close the session")
    if _STARTED_BY_MAIN and result.get("ended"):
        # a finished drive changes the Career page's pool: its snapshot is rebuilt in a process of
        # its own, never here and never on the page's own thread (core.career.start_build)
        from core import career

        career.start_build(SESSIONS_DIR)
    return {**result, "state": service_state()}


@app.post("/api/sessions/{session_id}/export")
def export_one(session_id: str) -> dict:
    """Write `exports/<session>.zip`, the archive `ingest.intake` reads (A16)."""
    folder = _session_folder(session_id)
    from ingest.export import SessionStillRecording, export_session   # lazy: /api/health stays cheap

    try:
        return export_session(folder, EXPORTS_DIR)
    except SessionStillRecording as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/sessions/import")
async def import_one(request: Request, filename: str = "", driver: str = "") -> dict:
    """G17: the zip the driver picked in the Import box, added to `sessions/` — or refused.

    The upload is streamed to `IMPORT_STAGING` a chunk at a time, so a 79 MB session costs 79 MB on
    disk and not 79 MB twice in memory, and it is checked there: `ingest.importer` refuses a file
    that is not a zip, a zip that is not a Sim Coach export, a damaged zip, and a name that is
    already in History. **Nothing appears in `sessions/` until every check has passed**, which is what
    lets the page say "nothing was imported" and be telling the truth.

    `filename` is only ever used in the refusal sentence. The folder name comes from the zip's own
    session directory, so a name the browser reports can never choose where the files land.

    `driver` is whose drive the person importing says it is: recorded beside the drive in its
    `driver.json` (`core.driver`), never inside `session.json`. Empty keeps a name the archive
    carries, and an owner's own drive gets no sidecar at all.
    """
    from core import driver as core_driver
    from ingest.importer import EXISTS, Refused, import_session, upload_name

    name_problem = core_driver.problem(driver)
    if name_problem is not None:
        raise HTTPException(status_code=400, detail=f"{name_problem}; nothing was imported")
    IMPORT_STAGING.mkdir(parents=True, exist_ok=True)
    # one folder per upload: the file keeps the driver's own name while it is checked (so a refusal
    # quotes the file the driver picked), and removing the folder removes everything the import wrote
    work = IMPORT_STAGING / f"upload-{os.urandom(6).hex()}"
    work.mkdir(parents=True, exist_ok=True)
    upload = work / upload_name(filename)
    received = 0
    try:
        with upload.open("wb") as out:
            async for chunk in request.stream():
                if not chunk:
                    continue
                received += len(chunk)
                if received > 2 * 1024 ** 3:
                    raise HTTPException(status_code=413,
                                        detail="that file is larger than any session; nothing was "
                                               "imported")
                out.write(chunk)
        if not received:
            raise HTTPException(status_code=400,
                                detail="no file arrived — pick the session zip again")
        try:
            result = import_session(upload, SESSIONS_DIR, staging_dir=work, driver=driver)
        except Refused as exc:
            raise HTTPException(status_code=409 if exc.kind == EXISTS else 400,
                                detail=str(exc)) from exc
    finally:
        shutil.rmtree(work, ignore_errors=True)
    # a folder that appeared under a name a cache already knew (delete, then import the same zip
    # back) must not be answered from the cache: same rule the delete follows (`_forget_session`)
    _forget_session(result["session"])
    _forget_twins(result["session"], appeared=True)      # LOCAL FIX L26
    try:
        from laps.read import clear_cache        # lazy and optional, exactly like core.session.summary
        clear_cache()
    except ImportError:
        pass
    return result


@app.post("/api/sessions/{session_id}/driver")
def name_a_drive(session_id: str, body: dict = Body(...)) -> dict:
    """Give a drive a driver's name, or clear it back to the owner's own drive.

    The name is written beside the drive (`driver.json`, `core.driver`) — never into `session.json`,
    so the drive's stored records keep their key and are not read again. Only the caches that
    compare drives by driver are dropped. The drive's own report record stays, so naming a drive reads
    none again: every recording of the drive gets the name, so its twin is the one it was. A record
    whose twin did not get the name with it is dropped.

    **One drive is two folders on a PC with SimHub** (`laps.pb.windows_of`), so every recording of the
    drive gets the name: with it on one only, the other still counted as the owner's.
    """
    from laps import facts as lap_facts
    from laps import pb as pb_mod

    folder = _session_folder(session_id)
    value = (body or {}).get("driver")
    why = core_driver.problem(value)
    if why is not None:
        raise HTTPException(status_code=400, detail=f"{why}; nothing was changed")
    windows = pb_mod.windows_of(folder)
    before: list[tuple[Path, bytes | None]] = []
    try:
        for window in windows:
            path = window / core_driver.DRIVER_JSON
            held = path.read_bytes() if path.exists() else None       # as it was, readable or not
            written = core_driver.write(window, value)
            before.append((window, held))
    except OSError as exc:
        for window, held in before:        # one drive never stays half named
            try:
                core_driver.put_back(window, held)
            except OSError:
                raise HTTPException(status_code=500,
                                    detail=f"the driver name could not be written ({exc}), and "
                                           f"{window.name} could not be put back as it was") from exc
        raise HTTPException(status_code=500,
                            detail=f"the driver name could not be written ({exc}); nothing was "
                                   f"changed") from exc
    names = {window.name for window in windows}
    for window in windows:
        try:
            held = lap_facts.drive_state(window, allow_stale=True)
            native = str(pb_mod.summary(window).get("source") or "") in pb_mod.NATIVE_SOURCES
            # a copy built without its twin while only one of the two had the name is built again
            stands = held["twin"] in names or (held["twin"] is None and (native or len(names) == 1))
            if held["stored"] and not stands:
                lap_facts.forget_drive(window)
            # and a drive that took this one for its twin, and is not part of it
            for other in lap_facts.forget_twins_of(window, keep=names):
                _forget_session(other)
        except Exception:                  # a cache that cannot be dropped never keeps the name off
            pass
        _forget_session(window.name)
    pb_mod.forget()
    try:
        from analysis import series, theory

        theory.forget(memory_only=True)
        series.clear_cache()
    except Exception:
        pass
    _forget_session(session_id)
    phrase = core_driver.words(folder)
    sentence = (f"{session_id} now says {phrase}" if written
                else f"{session_id} is the owner's own drive again")
    if len(windows) > 1:
        sentence += f", and so is its other recording ({', '.join(w.name for w in windows[1:])})" \
            if not written else f", and so does its other recording ({', '.join(w.name for w in windows[1:])})"
    return {"session": session_id, "driver": written, "phrase": phrase, "sentence": sentence,
            "recordings": [window.name for window in windows]}


@app.post("/api/sessions/{session_id}/delete")
def delete_a_session(session_id: str) -> dict:
    """G9: remove a whole session folder. Refused while it is being recorded."""
    from core import manage

    folder = _session_folder(session_id)
    store = _drive_store_of(folder)                      # LOCAL FIX L69: before the folder goes
    try:
        result = manage.delete_session(folder)
    except manage.Refused as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    _forget_session(session_id)
    _forget_twins(session_id)                            # LOCAL FIX L26
    result.update(_drop_drive_store(store, session_id))  # LOCAL FIX L69
    return result


def _drive_store_of(folder: Path) -> Path | None:
    """Where this drive's stored records live (`.cache/facts/<identity>`), asked while the drive's
    `session.json` can still be read — the identity is made from it. LOCAL FIX L69."""
    try:
        from laps import facts
        return facts.directory() / facts.drive_identity(folder)
    except Exception:
        return None


def _drop_drive_store(store: Path | None, session_id: str) -> dict:
    """Remove a deleted drive's own store folder. LOCAL FIX L69 (rig 2026-12-11).

    Delete removed the drive and left `.cache/facts/<identity>` behind (its lap records and
    `_drive.json`): measured after deleting two one-row sessions, 2 files and 2.9 KB each, and the
    23 leftover folders the driver had moved on 2026-12-11 were the same thing. Nothing reads such a
    folder again — a drive imported back is measured anew — so it goes with the drive.

    Only a folder directly inside the store whose name is this session's identity is touched. A
    folder that cannot be removed is **said** in the answer (`store_left`), not passed over.
    """
    if store is None:
        return {"store_left": "the drive's store folder could not be named"}
    try:
        from laps import facts
        inside = store.parent.resolve() == facts.directory().resolve()
    except Exception as exc:
        return {"store_left": f"{store}: {type(exc).__name__}: {exc}"}
    if not inside or not store.name.startswith(f"{session_id}-"):
        return {"store_left": f"{store}: not this drive's store folder"}
    if not store.is_dir():
        return {"store_removed": None}
    import shutil
    try:
        shutil.rmtree(store)
    except OSError as exc:
        return {"store_left": f"{store}: {type(exc).__name__}: {exc}"}
    return {"store_removed": store.name}


@app.post("/api/sessions/{session_id}/laps/delete")
def delete_some_laps(session_id: str, body: dict = Body(...)) -> dict:
    """G9: remove single laps — files, `session.json` entries and their rows in `raw.csv.gz`."""
    from core import manage

    folder = _session_folder(session_id)
    try:
        numbers = [int(value) for value in (body or {}).get("laps") or []]
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="laps must be numbers") from exc
    try:
        result = manage.delete_laps(folder, numbers)
    except manage.Refused as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    _forget_session(session_id)
    _forget_twins(session_id)                            # LOCAL FIX L26
    return result


def _forget_twins(session_id: str, *, appeared: bool = False) -> None:
    """LOCAL FIX L26: a drive was deleted, lost laps or was imported — the page records of the drives
    that used it as their twin (or, for an import, that could now use it) are dropped and built again.
    Never raises: a record that stays is the answer the page had a moment ago."""
    try:
        from laps import facts as lap_facts

        for name in lap_facts.forget_twins_of(SESSIONS_DIR / str(session_id), appeared=appeared):
            _forget_session(name)
    except Exception:
        pass


def _forget_session(session_id: str) -> None:
    """Drop every cache that knew this session, so the next render rebuilds from the disk."""
    from core import serve_tabs

    _REPORT_CACHE.clear()
    serve_tabs.forget(session_id)
    forget_stored_answer(SESSIONS_DIR / session_id)


@app.get("/api/sessions")
def list_sessions() -> list[dict[str, object]]:
    """Every drive's CONTRACT §10 summary — **one look at the pool for the whole answer**.

    History has rendered inside `one_walk()` since v0.3.31 (the rig's 30.3 s History was 379 147
    `stat` calls on the HDD, one whole-pool listing per folder). This route never did, and it is the
    one a test, the app's own scripts and the second screen ask for every drive on the PC: measured
    on the 90-drive pool with the disk warm, **4.20 s CPU without the walk and 0.06 s with it**
    (2026-12-08), and 186 s on its first call after an install — the v0.3.30 History disease, on the
    route nobody had timed. Nothing about the answer changes: `one_walk` only stops the same folder
    being read twice inside one request.

    **What it still does not do** (measured in v0.3.33): with an empty store and the sweep
    **live**, History answers in **0.30 s** and this route in **104.7 s** — it builds every drive's
    answer on the request, because `summary()` does not consult what is stored and `stored_only`
    around it changes nothing. Wrapping the loop in `stored_only` was tried and measured here: the
    drive's container was written all the same, so the fix is **inside `summary()`** (ask
    `facts.drive_state` / `stored_answer` first, as `_reader_answer` does for History), not around it.
    """
    # LOCAL FIX L71 (rig 2026-12-11): the list answers the way History does. While a warm-up is live
    # for this pool (`core.session.stored_ok`), a drive it has not reached yet is answered from its
    # own `session.json` and **marked** `updating: true` with `lap_source: "session.json"` — the
    # weaker source is named, and the next ask after the warm-up has the reader's answer. With no
    # warm-up running nothing changes: every drive is read as before, because nothing else would.
    # Measured on the 40-drive copy with an empty store and the warm-up running: the first request
    # 9.29 s before (it worked all 40 drives out on the request).
    with one_walk(), stored_only("the session list"):
        return [summary(folder) for folder in list_session_folders(SESSIONS_DIR)]


@app.get("/api/sessions/{session_id}")
def session_detail(session_id: str) -> dict:
    folder = _session_folder(session_id)      # LOCAL FIX L87: the same name check as every other route
    return read_json(folder / "session.json")


@app.get("/api/sessions/{session_id}/analysis")
def session_analysis(session_id: str) -> dict:
    """CONTRACT §7 in JSON: laps, corners, per-corner loss and the flags that explain a mistake."""
    return analysis_report(session_id)


@app.get("/api/sessions/{session_id}/tips")
def session_tips(session_id: str, corner: str | None = None) -> list[dict]:
    """CONTRACT §10: the drive's top three tips (`[Tip]`, CONTRACT §8) from its stored findings.

    `corner` picks one corner (its number, its contract id or its label) and answers the list with
    that corner's one sentence — empty when the evidence there is thin. The tips are a view of the
    drive's report, worked out on the request and never stored: the report is the stored record, so
    a drive already read is not read again and no drive's record changes shape.
    """
    from analysis import tips as tips_mod

    return tips_mod.tips_payload(analysis_report(session_id), corner=corner)



#: One report, keyed on the folder's mtime — and it is a `core.memory` entry now (2026-12-04).
#: It used to be a plain dict that nothing charged against the process budget, which is how a page's
#: working set could hold a report the budget had no idea about. The byte bound evicts it like any
#: other answer when the budget needs the room; a miss rebuilds it from the disk, never a wrong page.
_REPORT_CACHE = memory.ByteCache("serve.report")



def analysis_report(session_id: str) -> dict:
    """`analysis.report.page_report`, cached on the session folder's mtime.

    The heavy part is the report itself — reading every lap of the drive and the raw stream once,
    which `analysis.report.page_report` now does **once per drive ever** (its answer is kept beside
    the drive's facts, keyed on every file the answer came from) and not once per visit. This is the
    second cache, the in-process one: a page that comes back to the drive in the same run reads a
    dict. One entry is enough: the driver looks at one lap at a time and a new session invalidates
    it by name.

    **A page reads the drive's record; it never builds one** (v0.3.32). Inside
    `core.session.stored_only` the answer comes from the stored record — this build's, or the
    previous rules' with `updating` on it — and only when there is no record at all **and** no sweep
    to make one does it fall back to the old behaviour. The rig's 36.27 s Report during the sweep
    (`2026-12-07_v0.3.31_rig-check.md`, step 4) was `build_report` on the page's own path while the
    sweep was doing the same work.

    The key is the folder itself, not its name (G45, rig 2026-12-03). It used to be
    `(folder.name, mtime)`, so a copy of a drive laid out in another folder of the **same name** —
    which is what a test or an import does, `session.json` and all its mtimes copied with it — was
    answered with the report of the folder the driver's `sessions/` holds, native twin and all. A
    name is what the URL carries (CONTRACT §10); it is not an identity. A **stale** answer is not
    cached here: the sweep is about to replace it, and a cached copy would outlive the replacement.
    """
    from analysis.report import page_report

    folder = _session_folder(session_id)
    if stored_ok():
        try:
            from laps import facts

            state = facts.drive_state(folder, allow_stale=True)
        except Exception:
            state = {"report": None, "fresh": False, "stored": False}
        if state.get("report") is not None:
            report = dict(state["report"])
            if not state.get("fresh"):
                report["updating"] = True
            return report
        #: no record of this drive yet and the sweep is on it: the lap table from the recording's
        #: own claims, one line saying so, and the sweep's answer on the next visit.
        report = _bare_report(folder, RuntimeError("the drive's analysis is being prepared"))
        report["updating"] = True
        return report
    meta = folder / "session.json"
    key = (str(folder), meta.stat().st_mtime_ns if meta.is_file() else 0)
    if key not in _REPORT_CACHE:
        _REPORT_CACHE.clear()
        try:
            report = page_report(folder)
        except Exception as exc:   # a page that raises is a page that hides every lap (rig item 1)
            report = _bare_report(folder, exc)
        _REPORT_CACHE[key] = report
        return report
    return _REPORT_CACHE[key]


def _bare_report(folder: Path, exc: Exception) -> dict:
    """The lap table and an honest note when the analysis itself failed.

    `build_report` is tolerant per lap already; this is the last net. A 500 from `/session/<id>`
    shows the driver nothing at all, and "nothing at all" is the failure the rig reported.
    """
    from analysis.report import lap_table

    try:
        meta = read_json(folder / "session.json")
    except (OSError, ValueError):
        meta = {}
    return {
        "session_id": folder.name,
        "game": meta.get("game"), "track": meta.get("track"), "layout": meta.get("layout"),
        "car": meta.get("car"), "car_class": meta.get("car_class"),
        "date_utc": meta.get("date_utc"), "track_length_m": meta.get("track_length_m"),
        "laps": lap_table(list(meta.get("laps") or [])),
        "reference_lap": None, "best_lap": None,
        "corners": [], "sections": [], "per_lap": [], "unreadable": [],
        "notes": [f"the analysis failed ({type(exc).__name__}: {exc}) — the laps are listed from "
                  "session.json and nothing is claimed about their corners"],
    }


def _pb_cards_html(cards: list[dict]) -> str:
    """The History PB cards: one compact row per track and car (driver, 2026-12-02).

    `Track · car · PB 1:45.957 · <linked date> · conditions · lap N`. The date (and the time) open
    the lap itself — the link the driver asked for. A card whose conditions were not this drive's is
    not marked here: the card states the conditions it was driven in, and the per-lap gap says
    "conditions unknown"/"different conditions" where it applies.
    """
    if not cards:
        return ""
    rows = []
    for card in cards:
        href = html.escape(str(card.get("href") or ""), quote=True)
        label = html.escape(str(card.get("label") or "PB"))
        track = html.escape(str(card.get("track") or "unknown track"))
        layout = html.escape(str(card.get("layout") or ""))
        car = html.escape(str(card.get("car") or ""))
        conditions = html.escape(str((card.get("conditions") or {}).get("label") or ""))
        # `label` is "PB 1:45.957, 29 Nov 21:40": the clock is the card's, and the date is the link
        clock = html.escape(str(card.get("clock") or ""))
        date = html.escape(str(card.get("date") or ""))
        rows.append(
            f"<tr><td>{track} <span class='muted'>{layout}</span></td><td>{car}</td>"
            f"<td><a href=\"{href}\"><b>{clock}</b></a></td>"
            f"<td><a href=\"{href}\">{date}</a></td>"
            f"<td class='muted'>{conditions or '—'}</td>"
            f"<td class='muted'>lap {int(card.get('lap') or 0)}</td></tr>")
    return ("<h3>All-time bests</h3><p class='muted'>the quickest whole lap you have driven on each "
            "track, in the car you drove it — the date opens the lap</p>"
            "<div class='pbcards'><table><tr><th>track</th><th>car</th><th>PB</th><th>driven</th>"
            "<th>conditions</th><th></th></tr>" + "".join(rows) + "</table></div>")


def _best_text(entry: dict, gap_s: float | None = None) -> str:
    """A best per condition when the session saw more than one (CONTRACT Appendix C).

    G33 (j), the driver's placement (2026-12-02): the drive's own best carries its gap to the PB
    **as it stood then** — the best of the drives strictly earlier, so a faster lap driven tomorrow
    cannot rewrite what this drive was up against. No earlier drive, no gap: the sentence is left as
    it was rather than printing a zero.
    """
    by_condition = entry.get("best_by_condition") or {}
    if len(by_condition) <= 1:
        text = f"best {_clock(entry['best_lap_s'])}"
    else:
        parts = [f"{key} {_clock(value)}" for key, value in sorted(by_condition.items())]
        text = "best " + " · ".join(parts)
    if gap_s is not None and entry.get("best_lap_s") is not None:
        text += f" · {float(gap_s):+.3f} s vs the PB then"
    return text


def _clock(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    minutes, rest = divmod(float(seconds), 60)
    return f"{int(minutes)}:{rest:06.3f}"


def _entries(folders: list[Path] | None = None) -> list[dict]:
    """Every listable session, skipping one that cannot be summarised (it is being written).

    `folders` narrows the answer to a list the caller already has (§G15: `/` shows the drives of
    this run, and summarising the other folders on disk is what cost it 37 s on the rig).
    """
    out: list[dict] = []
    for folder in (list_session_folders(SESSIONS_DIR) if folders is None else folders):
        try:
            out.append(summary(folder))
        except (OSError, json.JSONDecodeError, KeyError, TypeError):
            continue
    return out


def _redo_line(updating_rows: int) -> str:
    """The one line History prints while answers are being redone — *"updating 12 of 96 drives"*.

    The rig's ask (item 1c) is that a page **says** how far the background redo is. The number is the
    sweep's own (`core.warm.redo_state`, filed in `<pool>.priority.json` by the worker process, so
    this reads it across processes), and the sentence is only printed when there is something to
    say: nothing while every answer is current, which is the normal case.

    Three states, three sentences:
    * a sweep is running and owes answers — `updating {done} of {of} drives`;
    * a sweep is running and owes none, but this page found rows without a current answer —
      `preparing {n} drive(s)` (the sweep has not reached them yet);
    * no sweep is running and answers are from an earlier version — `{n} drive(s) show answers from
      an earlier version; they are redone when the app next starts`. A page never claims progress
      that is not happening (`core.session._redo_live` is the same rule).
    """
    try:
        from core import warm

        state = warm.redo_state()
    except Exception:                       # a build without the sweep says nothing rather than lying
        return ""
    of = int(state.get("of") or 0)
    done = int(state.get("done") or 0)
    live = bool(state.get("live"))
    text = ""
    if live and of > done:
        text = f"updating {done} of {of} drives"
    elif live and updating_rows:
        text = f"preparing {updating_rows} drive{'s' if updating_rows != 1 else ''}"
    elif not live and updating_rows:
        text = (f"{updating_rows} drive{'s show' if updating_rows != 1 else ' shows'} answers from an "
                "earlier version; they are redone when the app next starts")
    if not text:
        return ""
    return (f'\n<p class="muted redo" role="status">{html.escape(text)}</p>')


def warm_verdicts(folders: list[Path] | None = None, *, pause_s: float = 0.0) -> dict[str, int]:
    """Give every folder on disk the answer `core.session.summary()` would give it — off the page.

    G15: a folder nothing has read yet costs a lean read (0.9 s to 10.6 s each on the rig), and the
    first page after start-up used to pay that for all of them. This is the same work, done once,
    after the port is bound and in a daemon thread, so the browser that `start.bat` opens finds the
    answers already stored (`core.verdicts`) and `/history` is a few small JSON reads. It never
    raises: a folder that cannot be summarised is counted and the sweep moves on (§13 D1 — one bad
    folder never costs the page), and a folder that is being recorded is skipped, because its answer
    comes from `session.json` and changes at every lap.

    `pause_s` is the breath between folders: this thread shares the process that is recording, so
    a start-up sweep that hammers one core for ten seconds while the driver is on track is the very
    thing the rig check asked us to stop doing. The answers are spent on the *next* page, so a
    slower sweep costs nothing the driver can see.

    Called by `start_warm_verdicts()` at start-up; called directly by the tests, which is the only
    way to run it without a server.
    """
    order = list(list_session_folders(SESSIONS_DIR) if folders is None else folders)
    done = {"read": 0, "stored": 0, "skipped": 0}
    for folder in order:
        try:
            if stored_answer(folder) is not None:
                done["stored"] += 1
                continue
            if (folder / "session.inprogress").exists():     # being recorded: nothing to keep
                done["skipped"] += 1
                continue
            answer = summary(folder)                         # fills the store, for a reader's answer
            done["read"] += 1
            # A folder the reader could **not** judge (no readable rows: the rig's 12 empty native
            # folders, a 424-byte stream and no `laps/`) is answered from `session.json`, and
            # `core.session` does not keep that answer because a *live* folder's changes with every
            # flush. A finished one's does not, and its identity covers `session.json` and the
            # stream, so it is kept here — under the same key `summary` will ask with. Without this
            # line every page that walks the pool (its PB, its ideal) classified those folders again:
            # the rig's `test_page_store.py:111`, "12 folder reads for four stored tabs".
            if stored_answer(folder) is None and isinstance(answer, dict) \
                    and "lap_details" in answer:
                from core.session import _folder_key

                verdict_cache.put(folder, _folder_key(folder), answer)
                done["stored"] += 1
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            done["skipped"] += 1
        if pause_s > 0:
            time.sleep(pause_s)
    verdict_cache.prune(order)
    return done


_WARM_LOCK = threading.Lock()
_WARM_THREAD: threading.Thread | None = None


#: LOCAL FIX L63 (rig 2026-12-10): **History is built once, shortly after the start, before anyone
#: asks for it.** The first History of a freshly started window took 0.85–1.03 s on the rig and every
#: later one 0.18–0.20 s: the difference is answers this process keeps only in its own memory (each
#: drive's personal-best answers, each drive's sizes), which a restart empties and which the warm-up —
#: another process — cannot fill. So the window renders History for itself once, `PREPARE_AFTER_S`
#: after the port answers, exactly as a visit would (`one_walk`, `stored_only`: nothing is worked out
#: that a visit would not work out), inside `warm.sweeping()` so it is neither counted as a page nor
#: makes the warm-up give way. **Never beside a game or a recording**: the render shares this
#: process's interpreter with the recorder's loop for most of a second, and then the first visit
#: builds it as before. One line says which happened; a failure is printed, not hidden.
#: `SIMCOACH_PREPARE_HISTORY=0` turns it off.
PREPARE_AFTER_S = 3.0
_PREPARED: dict[str, Any] = {}


def _prepare_history() -> None:
    """`_start_preparing_history`'s thread: one render of History for this process's own memory."""
    try:
        time.sleep(PREPARE_AFTER_S)
        from core import warm

        if warm.game_running() or bool(service_state().get("recording")):
            _PREPARED.update(done=False, why="a game or a recording is running")
            print("[Sim Coach] History not prepared ahead: a game or a recording is running; "
                  "the first visit builds it", flush=True)
            return
        began = time.perf_counter()
        with warm.sweeping(), one_walk(), stored_only("History"):
            _history()
        _PREPARED.update(done=True, seconds=round(time.perf_counter() - began, 2))
        print(f"[Sim Coach] History prepared ahead in {_PREPARED['seconds']} s", flush=True)
    except Exception as exc:                 # the page itself is untouched: a visit builds it as before
        _PREPARED.update(done=False, why=f"{type(exc).__name__}: {exc}")
        print(f"[Sim Coach] History could not be prepared ahead ({type(exc).__name__}: {exc}); "
              f"the first visit builds it", flush=True)


THREAD_CPU_LOG_SETTING = "SIMCOACH_THREAD_CPU_LOG"
THREAD_CPU_LOG_EVERY_S = 30.0


def _thread_cpu_seconds() -> dict[tuple[int, str], float]:
    """CPU seconds used so far by each of this process's Python threads (Windows: `GetThreadTimes`)."""
    import ctypes
    from ctypes import wintypes

    # declared, like every Win32 call in the tree (docs/reference/win32-audit.md, row 27)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenThread.restype = wintypes.HANDLE
    kernel32.GetThreadTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel32.GetThreadTimes.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    out: dict[tuple[int, str], float] = {}
    for thread in threading.enumerate():
        native = getattr(thread, "native_id", None)
        if not native:
            continue
        handle = kernel32.OpenThread(0x0040 | 0x0800, False, int(native))
        if not handle:
            continue
        try:
            made, ended, kernel, user = (wintypes.FILETIME() for _ in range(4))
            if kernel32.GetThreadTimes(handle, ctypes.byref(made), ctypes.byref(ended),
                                       ctypes.byref(kernel), ctypes.byref(user)):
                ticks = (((kernel.dwHighDateTime << 32) | kernel.dwLowDateTime)
                         + ((user.dwHighDateTime << 32) | user.dwLowDateTime))
                out[(int(native), thread.name)] = ticks / 1e7
        finally:
            kernel32.CloseHandle(handle)
    return out


#: LOCAL FIX L81 (rig 2026-12-11): with the log on and this set to "1", the recorder's short wait
#: alternates from one log line to the next between the stop event's `Event.wait` (the default again
#: since L82) and `time.sleep` (L74), so one drive measures both under the same game, track and PC.
#: Off otherwise.
WAIT_AB_SETTING = "SIMCOACH_WAIT_AB"
RECORDER_THREAD_NAME = "sim-coach-recorder"


def _thread_cycles(native_id: int) -> int:
    """Exact CPU cycles a thread has used so far (Windows: `QueryThreadCycleTime`). LOCAL FIX L81.

    `GetThreadTimes` is charged at the clock tick; the cycle count is not, so the two side by side
    say whether a thread that wakes a thousand times a second is really as busy as its time says.
    Raises `OSError` with Windows' own reason when the thread cannot be asked.
    """
    import ctypes
    from ctypes import wintypes

    # declared, like every Win32 call in the tree (docs/reference/win32-audit.md, row 27)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenThread.restype = wintypes.HANDLE
    kernel32.QueryThreadCycleTime.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_ulonglong)]
    kernel32.QueryThreadCycleTime.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.OpenThread(0x0800, False, int(native_id))      # QUERY_LIMITED_INFORMATION
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        cycles = ctypes.c_ulonglong()
        if not kernel32.QueryThreadCycleTime(handle, ctypes.byref(cycles)):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(cycles.value)
    finally:
        kernel32.CloseHandle(handle)


def _recorder_counts() -> tuple[int | None, int | None, int | str | None]:
    """(asks so far, the recorder thread's id, its cycles so far — or why they could not be read)."""
    asks = getattr(_service, "asks_total", None) if _service is not None else None
    native = next((th.native_id for th in threading.enumerate() if th.name == RECORDER_THREAD_NAME),
                  None)
    if not native:
        return asks, None, None
    try:
        return asks, int(native), _thread_cycles(int(native))
    except OSError as exc:
        return asks, int(native), f"LOOK FAILED {exc}"


def _thread_cpu_log(path: Path, stop: threading.Event | None = None) -> None:
    """Every `THREAD_CPU_LOG_EVERY_S`, one line: what each thread of this window used, in % of a core.

    LOCAL FIX L76 (rig 2026-12-11), a measuring aid and nothing else. On the drive of 2026-12-11
    15:36 both windows used 11 % of a core while driving against 6 % the night before, and the same
    window run without the game (real recorder, real second-screen threads, a full copy of the
    sessions) used 2.5 %. What differs is only there while the game runs, so the window says itself
    where its CPU goes: thread by thread, with the recorder's state beside it. Read-only; one small
    append every 30 s; off unless `SIMCOACH_THREAD_CPU_LOG` names a file.

    LOCAL FIX L81 (rig 2026-12-11): the L76 look at *where* the recorder thread was, a hundred times
    a second, is gone. It needed the GIL to look, so it could only ever see the thread when the
    thread had let the GIL go — in its wait — and the drive of 19:41 duly read "in the wait 99 %",
    which says nothing about the code between two waits. It also cost 2.2 % of a core. In its place,
    exact counts: the recorder's asks a second, its cycles (`QueryThreadCycleTime`) a second and an
    ask, and which wait the loop used (`wait=`), alternated line by line when `SIMCOACH_WAIT_AB=1`.
    """
    alternate = os.environ.get(WAIT_AB_SETTING, "").strip() == "1"
    pause = stop or threading.Event()
    before = _thread_cpu_seconds()
    at = time.perf_counter()
    cpu_before = time.process_time()
    counts_before = _recorder_counts()
    while not pause.wait(THREAD_CPU_LOG_EVERY_S):
        try:
            now = _thread_cpu_seconds()
            counts = _recorder_counts()
            span = max(1e-6, time.perf_counter() - at)
            whole = time.process_time() - cpu_before
            rows = sorted(((value - before.get(key, 0.0), key[1]) for key, value in now.items()),
                          reverse=True)
            named = sum(used for used, _ in rows)
            parts = [f"{name}={100 * used / span:.2f}" for used, name in rows if used / span >= 0.0005]
            state = service_state() if _service is not None else {}
            live = state.get("live") or {}
            wait = ("none" if _service is None
                    else "event" if getattr(_service, "wait_on_event", False) else "sleep")
            line = (f"{datetime.now().strftime('%H:%M:%S')},process={100 * whole / span:.2f},"
                    f"python_threads={100 * named / span:.2f},recording={state.get('recording')},"
                    f"paused={live.get('paused', state.get('paused'))},lap={live.get('lap')},"
                    f"wait={wait}," + _recorder_part(counts_before, counts, span, before, now)
                    + "," + ";".join(parts))
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            if alternate and _service is not None:     # the next line measures the other wait
                _service.wait_on_event = not getattr(_service, "wait_on_event", False)
            before, at, cpu_before, counts_before = (now, time.perf_counter(), time.process_time(),
                                                     _recorder_counts())
        except Exception as exc:               # a measuring aid may never take the window down
            try:
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(f"{datetime.now().strftime('%H:%M:%S')},error={type(exc).__name__}: {exc}\n")
            except OSError:
                return


def _recorder_part(was: tuple, now: tuple, span: float, seconds_was: dict, seconds_now: dict) -> str:
    """The recorder's exact numbers for one log line (LOCAL FIX L81); every gap says why."""
    asks_was, thread_was, cycles_was = was
    asks, thread, cycles = now
    if thread is None:
        return "recorder=not running"
    if thread != thread_was:
        return "recorder=thread changed in this window"
    if not isinstance(cycles, int) or not isinstance(cycles_was, int):
        return f"recorder_cycles={cycles if isinstance(cycles, str) else cycles_was}"
    done = (asks - asks_was) if isinstance(asks, int) and isinstance(asks_was, int) else None
    used = (cycles - cycles_was)
    key = (thread, RECORDER_THREAD_NAME)
    charged = seconds_now[key] - seconds_was.get(key, 0.0) if key in seconds_now else None
    out = [f"asks_per_s={done / span:.0f}" if done is not None else "asks_per_s=unknown",
           f"recorder_Mcycles_per_s={used / span / 1e6:.1f}"]
    if done:
        out.append(f"recorder_cycles_per_ask={used / done:.0f}")
        if charged is not None:
            out.append(f"recorder_charged_us_per_ask={1e6 * charged / done:.1f}")
    return ";".join(out)


def _start_thread_cpu_log() -> None:
    """Start the per-thread CPU log when `SIMCOACH_THREAD_CPU_LOG` names a file (LOCAL FIX L76)."""
    target = os.environ.get(THREAD_CPU_LOG_SETTING, "").strip()
    if not target or os.name != "nt":
        return
    threading.Thread(target=_thread_cpu_log, args=(Path(target),), name="thread-cpu-log",
                     daemon=True).start()


def _start_preparing_history() -> None:
    """Start `_prepare_history` once, as a daemon thread (it never holds the app open)."""
    if os.environ.get("SIMCOACH_PREPARE_HISTORY", "1").strip() == "0":
        return
    threading.Thread(target=_prepare_history, name="history-ahead", daemon=True).start()


def start_warm_verdicts(folders: list[Path] | None = None) -> threading.Thread:
    """Start the one background sweep of this process (idempotent — a second call returns the first).

    A daemon thread: it must never hold the app open, and the server's own shutdown is not waiting
    for a cache to fill. One sweep per process, so a page that is refreshed while the sweep runs
    cannot start a second one.
    """
    global _WARM_THREAD
    with _WARM_LOCK:
        if _WARM_THREAD is not None and _WARM_THREAD.is_alive():
            return _WARM_THREAD
        thread = threading.Thread(target=warm_verdicts, args=(folders,),
                                  kwargs={"pause_s": 0.2}, name="verdict-warm", daemon=True)
        _WARM_THREAD = thread
        thread.start()
        return thread


def _session_blocks(entries: list[dict], *, live_id: str | None,
                    allow_delete: bool = False,
                    new_best: dict[str, tuple[str, ...]] | None = None,
                    gaps: dict[str, float | None] | None = None) -> tuple[str, int, int]:
    """The lap tables, newest session first. `live_id` gets the "recording now" badge (rig fix L6).

    `new_best` is History's own question (G21 item 8): which of these sessions set a new best, and in
    which conditions (`new_best_ids` answers it). A session it names wears the badge; everything else
    is exactly as it was, and `/` passes nothing, so the run page is byte for byte the page it was.

    Also returns the number of invalid rows these tables carry (G13): that is what the page's
    "Hide invalid" removes, so the button on `/` and `/history` prints a number that matches the rows
    instead of counting them in the browser.

    **And the number of drives whose answer is being updated** (v0.3.32): an entry whose stored
    answer is not this build's says `updating`, wears a small mark and is counted. The rows are shown
    — from the stored answer — rather than the page waiting for the sweep, which is item 1b.
    """
    blocks = []
    invalid_rows = 0
    updating_rows = 0
    for entry in entries:
        try:
            detail = read_json(SESSIONS_DIR / entry["session_id"] / "session.json")
        except (OSError, json.JSONDecodeError):
            continue
        laps = entry.get("lap_details") or detail.get("laps", [])
        invalid_rows += sum(1 for lap in laps if is_invalid_lap(lap))
        rows = []
        # G8d: the list asks `core.session.summary` — the same authority the Report uses — instead
        # of reading `session.json` itself. Two places reading one file two ways is how History came
        # to call a lap `timed` that the Report calls `out`.
        for lap in laps:
            flag = row_class(lap)
            rows.append(
                f"<tr{flag}><td>{lap.get('number')}</td><td>{lap.get('type')}</td>"
                f"<td>{_clock(lap.get('time_s'))}</td>"
                f"<td>{_text(_validity_cell(lap))}</td>"
                f"<td class='muted why'>{_text(_why_cell(lap))}</td></tr>"
            )
        live = entry["session_id"] == live_id
        badge = ' <span class="rec">recording now</span>' if live else ""
        badge += _new_best_badge(new_best, entry["session_id"])
        #: v0.3.32: this drive's answer is not this build's (or there is none yet) and the sweep
        #: is on its way — the rows are shown and the mark says so, never "kept on" about a thing the
        #: page cannot know (`core.session.stored_only`). The link is a hover prefetch target.
        updating = bool(entry.get("updating"))
        if updating:
            updating_rows += 1
            badge += (' <span class="upd" title="the background pass is redoing this '
                      'drive&rsquo;s answers">updating</span>')
        controls = ""
        if allow_delete:
            controls = _delete_controls(entry)
        css = "session updating" if updating else "session"
        # LOCAL FIX L87 (security review 2026-12-12, finding 2): every name here is the drive's own
        # session.json text — an imported zip's included — so it is escaped, never markup
        def esc(value: object) -> str:
            return html.escape(str(value), quote=True)

        sid = esc(entry['session_id'])
        # whose drive this is — nothing for the owner's own drives, so their pages stay as they
        # were; the name (or the sentence that it cannot be read) is the drive's own text, escaped
        whose = core_driver.words(SESSIONS_DIR / str(entry['session_id']))
        whose_bit = f' · <span class="driver">{esc(whose)}</span>' if whose else ""
        blocks.append(
            f"""<section class="{css}" data-session="{sid}">
<h2><a href="/session/{sid}" data-prefetch="drive" style="color:inherit;text-decoration:none">{esc(entry['track'] or 'unknown track')}</a> <span class="muted">{esc(entry['layout'] or '')}</span>{badge}</h2>
<p class="muted">{esc(entry['car'])} · {esc(entry['car_class'] or 'class unknown')} · {esc(entry['game'])} ·{whose_bit}
{esc(entry['date_utc'])} · {esc(_best_text(entry, (gaps or dict()).get(entry['session_id'])))} · {sid}</p>
<p class="muted"><button class="export" data-session="{sid}">Export</button>
<span class="status"></span></p>{controls or f"<table><tr><th>lap</th><th>type</th><th>time</th><th>validity</th><th>why</th></tr>{''.join(rows)}</table>"}
</section>"""
        )
    return "\n".join(blocks), invalid_rows, updating_rows


def new_best_ids(entries: list[dict]) -> dict[str, tuple[str, ...]]:
    """G21 item 8: which of these sessions set a new best, and in which conditions.

    One comparison key, the contract's own (CONTRACT §"Comparisons"): a lap is comparable with another
    only when the **car, track and layout** are the same and so are the **conditions**, which is
    exactly the key `best_by_condition` is built on. So a session is a new best when it has a time for
    a condition key, at least one *earlier* session has one for the same key, and its own is strictly
    quicker than every one of them. "Earlier" is the timestamp its folder name begins with, because
    that is the order the folders are written in and it is what History lists by; a page reloaded
    tomorrow gives the same answer, and a drive is judged against the drives that existed when it was
    recorded, not against ones recorded after it.

    Nothing is compared across cars, tracks, layouts, drivers or conditions; a drive that is the
    first on a track is not a new best (there is nothing to beat); and a session with no usable best
    — nothing timed, a lap nobody could have driven, a folder whose analysis failed — is never one.

    Answers `session_id -> the condition keys it beat, sorted`, and nothing at all for the rest. It
    reads only the summaries the caller already has, so no folder is opened twice for it.
    """
    best: dict[tuple[str, ...], float] = {}
    found: dict[str, list[str]] = {}
    for entry in sorted(entries, key=lambda item: str(item.get("session_id") or "")):
        # the trend is the driver's own: another driver's lap is never the best this drive beat
        raced = (str(entry.get("track") or ""), str(entry.get("layout") or ""),
                 str(entry.get("car") or ""), str(entry.get("driver") or ""))
        for condition, time_s in (entry.get("best_by_condition") or {}).items():
            if time_s is None:
                continue
            key = raced + (str(condition),)
            previous = best.get(key)
            if previous is not None and float(time_s) < previous:
                found.setdefault(str(entry["session_id"]), []).append(str(condition))
            if previous is None or float(time_s) < previous:
                best[key] = float(time_s)
    return {session: tuple(sorted(conditions)) for session, conditions in found.items()}


def _new_best_badge(new_best: dict[str, tuple[str, ...]] | None, session_id: str) -> str:
    """The History badge that says this drive set a new best, and what it beat (G21 item 8).

    The badge is the **drawing**, not the animation: it is in the page whether the motion switch lets
    the glow run or not, because it is information — the quickest lap yet in this car on this track in
    these conditions — and the driver asked that a page with motion off be complete at once. The glow
    is the entrance (`_new_best_glow`), and the script that adds its class is the only moving part.

    The title names the conditions it beat, because a lap is only comparable with another in the same
    ones (CONTRACT §"Comparisons"): "new best" on its own would let a dry lap claim a wet one's record.
    """
    beaten = (new_best or {}).get(session_id)
    if not beaten:
        return ""
    title = "quickest yet in this car on this track and layout: " + ", ".join(beaten)
    return (' <span class="newbest" data-newbest="1" title="' + html.escape(title, quote=True)
            + '">new best</span>')


#: LOCAL FIX L32 (rig 2026-12-10): a finished drive's sizes are kept until the drive changes.
#: History read the size of every lap file of every drive on every visit (590 files, 0.29 s of a
#: 0.37 s page). The key is the folder's own identity (`session.json` and stream by size and time),
#: when its `laps` directory last changed and when the folder itself did; a drive being recorded
#: is always read from the disk.
_SIZES: dict[tuple[Any, ...], dict[str, Any]] = {}


def _drive_sizes(folder: Path, numbers: Sequence[Any]) -> dict[str, Any]:
    """`{"total": bytes under the folder, "laps": {number: bytes}}` for one drive."""
    from core import manage
    from core.session import _folder_key

    def _measure() -> dict[str, Any]:
        laps: dict[int, int] = {}
        for number in numbers:
            try:
                laps[int(number)] = manage.lap_bytes(folder, [int(number)])
            except (TypeError, ValueError):
                continue
        return {"total": manage.folder_bytes(folder), "laps": laps}

    if (folder / "session.inprogress").exists():
        return _measure()

    def _when(path: Path) -> Any:
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return None

    key = (str(folder), _folder_key(folder), _when(folder / "laps"), _when(folder),
           tuple(str(number) for number in numbers))
    held = _SIZES.get(key)
    if held is None:
        held = _measure()
        if len(_SIZES) >= 16384:
            _SIZES.clear()
        _SIZES[key] = held
    return held


def _delete_controls(entry: dict) -> str:
    """G9: Delete next to Export, with the lap list expandable under it.

    The sizes come from the disk at render time, so the confirmation can say what it frees. A
    recording session shows the button disabled — `core.manage` refuses anyway, this only says so
    before the click.
    """
    from core import manage

    folder = SESSIONS_DIR / entry["session_id"]
    try:
        detail = read_json(folder / "session.json")
    except (OSError, json.JSONDecodeError):
        detail = {}
    lap_rows = []
    listed = list(entry.get("lap_details") or detail.get("laps", []))
    sizes = _drive_sizes(folder, [lap.get("number") for lap in listed])       # LOCAL FIX L32
    # G8d: same authority as the Report — the summary's per-lap type and validity, not the raw file
    for lap in listed:
        number = lap.get("number")
        try:
            size = sizes["laps"].get(int(number), 0)
        except (TypeError, ValueError):
            size = 0
        # L10 (rig, driver's decision): on History the lap list lives only inside the
        # "delete single laps" expander, closed by default, one row per lap with its tick box.
        flag = row_class(lap)
        lap_rows.append(
            f"<tr{flag}><td><input type='checkbox' name='lap' value='{number}' "
            f"aria-label='lap {number}'></td><td>{number}</td><td>{lap.get('type') or ''}</td>"
            f"<td>{_clock(lap.get('time_s'))}</td>"
            f"<td>{_text(_validity_cell(lap))}</td>"
            f"<td>{manage.human_bytes(size)}</td></tr>")
    total = sizes["total"]
    recording = (folder / "session.inprogress").exists()
    count = len(detail.get("laps", []))
    # whose drive this is, editable beside Export — a friend's drive named, or a name corrected,
    # without touching `session.json`; an empty field makes it the owner's own drive again
    whose = str(entry.get("driver") or "")
    shown = "" if core_driver.unreadable(whose) else (whose or core_driver.written_name(folder))
    sid = html.escape(str(entry["session_id"]), quote=True)
    return (
        "<div class='manage'><p class='driverbox'>"
        f"<label class='muted'>driver <input type='text' class='drivername' maxlength='60' "
        f"autocomplete='off' value='{html.escape(shown, quote=True)}' "
        "placeholder='empty: your own drive'></label> "
        f"<button type='button' class='setdriver' data-session='{sid}'>Save name</button>"
        "<span class='drivermsg muted'></span></p><p>"
        f"<button class='delete' data-session='{entry['session_id']}' data-bytes='{total}' "
        f"data-laps='{count}'"
        + (" disabled title='recording now'" if recording else "") + ">Delete session</button>"
        f" <span class='muted'>frees {manage.human_bytes(total)}</span></p>"
        + ("<details><summary class='muted'>delete single laps (" + str(count) + (" lap" if count == 1 else " laps") + ")</summary>"
           "<form class='deletelaps' data-session='" + entry["session_id"] + "'>"
           "<table><tr><th></th><th>lap</th><th>type</th><th>time</th><th>validity</th><th>size</th></tr>"
           + "".join(lap_rows)
           + "</table><button type='submit'>Delete selected laps</button></form></details>"
           if lap_rows else "")
        + "<p class='managemsg muted'></p></div>")


def _script(live_session: str, known_laps: int, *, main: bool) -> str:
    """The page's one script: the live line, end-session, export, and the current-run refresh.

    Rig fix L6: while a drive is being recorded its laps must appear as they finish. The writer
    rewrites `session.json` at every lap, so the honest trigger is "this page was rendered with fewer
    laps than are now on disk" — not a blind timer. `known_laps` is what the server just rendered.
    """
    # G21 item 10: the run page's small map is fed by this very poll — no second request, no faster
    # clock. Only the run page carries it, so a session tab has no reference to a script it lacks.
    # (the leading newline, and no trailing one, so a page without the map keeps that line as it was)
    live_map_hook = ("" if not main else
                     "\n    // G21 item 10: the small map's dot, from these same values\n"
                     "    if (window.simcoachLiveMap) window.simcoachLiveMap.update(s);")
    return f"""
const liveSession = {json.dumps(live_session)};
const knownLaps = {int(known_laps)};
const isMain = {"true" if main else "false"};
const BOOT = '{_started:.3f}';
async function poll() {{
  try {{
    const r = await fetch('/api/live/state', {{cache: 'no-store'}});
    const s = await r.json();
    // the app was started again, maybe in a newer version: this page is the old one's
    if (s.boot && s.boot !== BOOT) {{
      if (!unsaved) {{ location.reload(); return; }}
      document.getElementById('livetext').textContent = 'Sim Coach was started again: save, then load this page again';
      return;
    }}
    document.getElementById('dot').className = 'dot' + (s.connected ? ' on' : '');
    const bits = [];
    if (s.recording) bits.push('recording');
    const live = s.live || {{}};
    if (s.connected && live.lap) {{
      const mm = Math.floor((live.lap_time_s || 0) / 60);
      const ss = ((live.lap_time_s || 0) % 60).toFixed(1).padStart(4, '0');
      bits.push('lap ' + live.lap + (live.lap_dist_m != null ? ' · ' + (live.lap_dist_m / 1000).toFixed(2) + ' km' : ''));
      if (live.speed_kmh != null) bits.push(Math.round(live.speed_kmh) + ' km/h');
      bits.push('lap time ' + mm + ':' + ss);
      if (live.recording_s != null) {{
        const rm = Math.floor(live.recording_s / 60);
        bits.push('recording ' + rm + ' min');
      }}
      if (live.crossings && live.crossings.length) {{
        const last = live.crossings[live.crossings.length - 1];
        bits.push('last crossing ' + last.type + ' ' + last.lap_time_s.toFixed(3) + ' s');
      }}
    }}
    let line = null;
    if (s.game_running === false) {{
      // the game's process is gone: plain words, never a pause flag or a source code about a
      // section that stopped updating
      line = 'the game is not running';
    }} else if (s.quiet_menu) {{
      line = 'paused in a menu · the drive stays open';
    }} else if (!s.connected && !s.recording) {{
      line = s.error ? ('error: ' + s.error)
                     : (s.message || 'waiting for the game');
    }}
    if (line === null) {{
      if (s.connected) {{
        if (s.game) bits.push(s.game);
        if (s.track) bits.push(s.track);
        if (s.car) bits.push(s.car);
        if (s.paused) bits.push('paused');
      }}
      if (s.changed) bits.push(s.changed);
      if (s.error) bits.push('error: ' + s.error);
      line = bits.length ? bits.join(' · ') : (s.message || 'waiting for the game');
    }}
    document.getElementById('livetext').textContent = line;{live_map_hook}
    // a lap finished, or a new drive opened: the page is now stale. It loads itself again, but never
    // over something the driver has changed and not saved yet
    if (isMain && s.recording &&
        (s.session_id !== liveSession || (live.crossings || []).length > knownLaps)) {{
      if (unsaved) {{
        document.getElementById('livetext').textContent = line + ' · a lap finished: this page shows it '
          + 'after you save';
      }} else {{
        setTimeout(() => {{ if (!unsaved) location.reload(); }}, 600);
      }}
    }}
  }} catch (e) {{}}
}}
let unsaved = false;
document.getElementById('endsession').addEventListener('click', async () => {{
  const out = document.getElementById('endresult');
  out.textContent = ' closing…';
  try {{
    const r = await fetch('/api/session/end', {{method: 'POST'}});
    const j = await r.json();
    if (!r.ok) {{ out.textContent = ' not ended: ' + (j.detail || r.status); return; }}
    out.textContent = j.ended ? ' ended ' + j.session_id + ' (' + (j.laps || 0) + (j.laps === 1 ? ' lap)' : ' laps)') : ' nothing was recording';
    setTimeout(() => location.reload(), 1500);
  }} catch (e) {{ out.textContent = ' not ended: ' + e; }}
}});
document.addEventListener('input', (event) => {{
  if (event.target && event.target.closest && event.target.closest('form')) unsaved = true;
}});
// the voice's volume, speed and ticks save themselves
(function () {{
  const form = document.getElementById('voiceform');
  const told = document.getElementById('voicesaved');
  if (!form || !told) return;
  form.querySelectorAll('input[type=range]').forEach((slider) => slider.addEventListener('input', () => {{
    const shown = slider.closest('label').nextElementSibling;
    if (shown) shown.textContent = slider.value;
  }}));
  form.addEventListener('change', async () => {{
    told.textContent = 'saving…';
    try {{
      const r = await fetch('/api/cues/settings', {{method: 'POST', headers: {{'content-type': 'application/json'}},
        body: JSON.stringify(Object.fromEntries(new FormData(form)))}});
      const j = await r.json();
      told.textContent = r.ok ? 'Saved: volume ' + j.volume + ', speed ' + j.rate : 'Not saved: ' + (j.detail || r.status);
      if (r.ok) unsaved = false;
    }} catch (error) {{ told.textContent = 'Not saved: ' + error; }}
  }});
}})();
// the boxes a driver has opened stay open when the page loads itself again
document.querySelectorAll('details[class]').forEach((box) => {{
  const name = 'simcoach.open.' + box.className;
  try {{ if (sessionStorage.getItem(name) === '1') box.open = true; }} catch (error) {{}}
  box.addEventListener('toggle', () => {{
    try {{ sessionStorage.setItem(name, box.open ? '1' : '0'); }} catch (error) {{}}
  }});
}});
document.querySelectorAll('button.export').forEach((b) => b.addEventListener('click', async () => {{
  const out = b.nextElementSibling;
  out.textContent = 'exporting…';
  try {{
    const r = await fetch('/api/sessions/' + encodeURIComponent(b.dataset.session) + '/export', {{method: 'POST'}});
    const j = await r.json();
    out.textContent = r.ok ? 'exported ' + Math.round((j.bytes || 0) / 1024) + ' kB to ' + j.path
                           : 'failed: ' + (j.detail || r.status);
  }} catch (e) {{ out.textContent = 'failed: ' + e; }}
}}));
// G17: Import — a session zip made by Export (or shared by someone else) joins History. The bytes
// go to this machine only (127.0.0.1), and the answer is drawn here, never in a native dialog (L10).
(function () {{
  const button = document.getElementById('importsession');
  const input = document.getElementById('importfile');
  const out = document.getElementById('importmsg');
  const driverBox = document.getElementById('importdriver');
  if (!button || !input || !out) return;
  button.addEventListener('click', () => input.click());
  input.addEventListener('change', async () => {{
    const file = (input.files || [])[0];
    if (!file) return;
    out.textContent = ' importing ' + file.name + '…';
    try {{
      const r = await fetch('/api/sessions/import?filename=' + encodeURIComponent(file.name)
                            + '&driver=' + encodeURIComponent((driverBox && driverBox.value || '').trim()),
                            {{method: 'POST', headers: {{'content-type': 'application/zip'}}, body: file}});
      let j = {{}};
      try {{ j = await r.json(); }} catch (error) {{ j = {{}}; }}
      if (!r.ok) {{ out.textContent = ' not imported: ' + (j.detail || ('HTTP ' + r.status)); return; }}
      out.textContent = ' ' + (j.sentence || 'imported');
      setTimeout(() => {{ location.href = '/history'; }}, 1800);
    }} catch (error) {{
      out.textContent = ' not imported: ' + error;
    }} finally {{
      input.value = '';
    }}
  }});
}})();
// G11: three colour modes, remembered, applied before the first paint by a script in the head.
(function () {{
  const key = 'simcoach.theme';
  const buttons = [...document.querySelectorAll('.themes button')];
  function mark(mode) {{
    for (const button of buttons) button.classList.toggle('on', button.dataset.theme === mode);
  }}
  let current = 'white';
  try {{ current = localStorage.getItem(key) || 'white'; }} catch (error) {{}}
  document.documentElement.className = 'theme-' + current;
  mark(current);
  for (const button of buttons) {{
    button.addEventListener('click', () => {{
      current = button.dataset.theme;
      document.documentElement.className = 'theme-' + current;
      try {{ localStorage.setItem(key, current); }} catch (error) {{}}
      mark(current);
      // the charts and the map are drawn in JS: tell them the colours moved
      document.dispatchEvent(new CustomEvent('themechange', {{detail: current}}));
    }});
  }}
}})();
// G13: "Hide invalid" — a view filter. On a session page the server filters (so the charts and the
// tables agree); everywhere else the same class hides the invalid rows. The choice is remembered.
(function () {{
  const button = document.getElementById('hideinvalid');
  const note = document.getElementById('hiddennote');
  if (!button) return;
  // G13: the count is the server's (it has already removed the hidden rows, so counting what is left
  // on the page said "0 hidden" on Graphs and "3" on Lines, where a valid out-lap row is also `bad`).
  // The key is per session, so hiding one session's mistakes never hides another session's.
  const KEY = button.dataset.key || 'simcoach.hide_invalid';
  const TOTAL = parseInt(button.dataset.hidden || '0', 10) || 0;
  const params = new URLSearchParams(location.search);
  const onSession = location.pathname.indexOf('/session/') === 0;
  const asked = params.get('hide');
  let stored = '0';
  try {{ stored = localStorage.getItem(KEY) || '0'; }} catch (error) {{}}
  // a bare visit to a session with the filter remembered ON: ask the server once (keep stops a loop)
  if (onSession && asked === null && stored === '1' && !params.get('keep')) {{
    params.set('hide', '1');
    params.set('keep', '1');
    location.replace(location.pathname + '?' + params.toString());
    return;
  }}
  function apply(hidden) {{
    document.body.classList.toggle('hide-invalid', hidden);
    // LOCAL FIX L19 (rig 2026-12-02, G37): a tab with nothing to hide keeps the server's greyed
    // "no invalid laps here"; this line used to overwrite it with "Hide invalid".
    if (button.disabled) return;
    const n = TOTAL;
    button.textContent = hidden ? 'Show all (' + n + ' hidden)' : 'Hide invalid';
    if (note) note.textContent = hidden && n ? ' — ' + n + ' invalid lap(s) hidden, one click away' : '';
  }}
  apply(onSession ? (asked === '1' || (asked === null && stored === '1')) : stored === '1');
  button.addEventListener('click', () => {{
    const now = document.body.classList.contains('hide-invalid');
    const next = !now;
    try {{ localStorage.setItem(KEY, next ? '1' : '0'); }} catch (error) {{}}
    if (onSession) {{
      const query = new URLSearchParams(location.search);
      query.set('hide', next ? '1' : '0');
      location.href = location.pathname + '?' + query.toString();
      return;
    }}
    apply(next);
  }});
}})();
poll(); setInterval(poll, 2000);
""" + (_live_map_js() if main else "")


def _logo_html() -> str:
    """G18: the mark in front of the title — a canvas, and no image, video or request anywhere.

    Three colour modes (G11) need no second drawing: the mark is painted in the page's own text
    colour, so it is dark on white and grey and light on dark. `aria-hidden` because the title
    beside it already carries the name.

    The `width`/`height` attributes are only the pre-script fallback — the script measures the
    element and sizes the bitmap to the screen's pixel ratio before the first dot is drawn.
    """
    return ('<canvas class="logomark" id="logomark" width="44" height="44" '
            'aria-hidden="true"></canvas>')


#: G21: what the mark's script gained so that the page's motion switch turns *it* off too. It is a
#: constant and one substitution, not a rewrite: the frame's byte-for-byte test on Report and Session
#: puts the legacy line back and proves nothing else in the mark moved.
_LOGO_LEGACY_CALM = "  function calm() { return !!(query && query.matches); }"

_LOGO_MOTION = r"""  // G21: the page's motion switch governs this loop too — "calm" and "off" give the mark one still
  // frame, exactly as the OS setting does, and it comes back when the driver says so. A page without
  // the switch (a test, an older frame) animates as it always did.
  // LOCAL FIX L15 (rig 2026-12-01, driver's decision): the logo animates all the time; only the other
  // animations follow full / calm / off. The OS reduced-motion setting is still respected above.
  function switchedOn() {
    return true;
  }

  function calm() { return !!((query && query.matches) || !switchedOn()); }

  function still() {
    running = false;
    draw(previous > 0 ? previous : 0);
  }

  if (document.addEventListener) {
    document.addEventListener('motionchange', function () {
      if (calm()) { still(); } else { begin(); }
    });
  }

  // ---- G21 items 12 and 14: the mark reacts ------------------------------------------------------
  // The mark is exempt from the page's motion switch (L15, above), so none of this asks `enabled()`:
  // the OS's reduced-motion setting is the only thing that stills it, and under that setting nothing
  // here runs at all — the still frame is the frame it has always been, pixel for pixel.
  //
  // `draw` asks `cloud` for the dots of a moment, and this block is the one place the release's logo
  // work can live (it is the block the pinned-page test takes back out to the one legacy line), so a
  // reaction is a new `cloud`: the same cycle, the same dots, *moved*. Every displacement reaches
  // exactly zero when its reaction is over and then `cloud` hands back the cycle's own array
  // untouched, so the last frame of a reaction is the frame the cycle would have drawn anyway.
  //
  //   (12) a drive being recorded — the page's own "recording now" badge (`.rec`, which only the live
  //        session of this run carries) — makes the wheel scene turn faster: the car is on track, so
  //        the mark's wheel is quicker than it is at rest. It is an addition and not a replacement:
  //        the three-scene cycle is untouched (G18, the driver's decision), every scene still comes
  //        round, and the ten-times growth still plays on every cycle, on this page, in every motion
  //        mode (G24, L15). Only the wheel's own spin rate changes, in the mark and in the growth.
  //   (12) a new best — the badge the run page prints when the newest lap took the record, and the
  //        one History prints — throws the dots out once as the page arrives, and gathers them again.
  //   (14) a colour-mode switch scatters the dots and reassembles them. The theme buttons already
  //        tell every script on the page that the mode moved: `themechange` on `document`.
  //
  // The shot is a move and nothing else: a dot keeps its size, its alpha and its colour, and the
  // mark's own 22 px canvas is already full of dots, so the outermost ones are cut by its edge for a
  // frame or two while they are out — under a second, and then the cycle is back exactly as it was.
  const SCATTER_MS = 900;      // ms from the switch to the first dot being home again
  const SCATTER_BOX = 3.1;     // how far a dot flies, in the mark's own 24 x 24 box
  const BURST_MS = 950;        // ms of the burst a new best earns
  const BURST_BOX = 5.2;       // how far that one throws the dots
  const STAGGER = 7;           // ms between one dot leaving and the next: a scatter, not a pulse
  const SETTLE = N * STAGGER;  // the last dot has this much longer to get home than the first
  const RECORD_SPIN = 2.2;     // how much quicker the wheel turns while a drive is being recorded
  let scatterFrom = -1;        // when the colour moved, on the mark's own clock, or -1 for not at all
  let burstFrom = -1;          // when the new best arrived, or -1
  let burstWaiting = false;    // a new best is on the page and the burst has not started yet

  function reacting() {
    // the OS's setting stills the mark, and it stills all of this with it
    return !calm();
  }

  function labelled(selector) {
    // what the page says about itself, read from the page: nothing is stored here, and a page without
    // these elements (an older frame, a test with one canvas) simply has no reaction.
    try {
      return !!(document.querySelector && document.querySelector(selector));
    } catch (error) {
      return false;
    }
  }

  // read once, here, where the badges above this script have already been parsed: asking the document
  // again on every frame would be a cost the recorder paid for a decoration (at most 25 a second)
  const recording = labelled('.rec');
  burstWaiting = labelled('[data-newbest]');

  // the direction a dot flies in: one of its own, and the same one every time it is asked — no random
  // numbers, so the scatter has the same shape on every switch and nothing has to be remembered
  function bearing(i) {
    const angle = 2 * PI * ((i * 0.6180339887) % 1);
    const reach = 0.55 + 0.45 * ((i * 0.7548776662) % 1);
    return [Math.cos(angle) * reach, Math.sin(angle) * reach];
  }

  // how far a dot is from where the cycle put it, in box units: all the way out when its own share of
  // the reaction starts, exactly nothing once that share is over
  function away(i, ms, from, life, reach) {
    if (from < 0) return 0;
    const at = (ms - from - i * STAGGER) / life;
    if (at >= 1) return 0;
    if (at <= 0) return reach;
    return reach * (1 - smooth(at));
  }

  function over(from, ms, life) { return from >= 0 && ms > from + life + SETTLE; }

  // the wheel turns quicker while the car is on track: the *same* scene (same dots, same rim, same
  // hub, same colours), asked for a moment further into its own turn. Nothing else about the wheel's
  // scene moves, `wheelOn` and `scaleAt` are untouched — so the growth still plays on every cycle —
  // and the cycle still visits all three scenes because the schedule is `cloud`'s, not this.
  const wheelWas = sceneWheel;
  sceneWheel = function (ms) {
    return wheelWas((recording && reacting()) ? ms * RECORD_SPIN : ms);
  };
  SCENES[2] = sceneWheel;

  const cycleWas = cloud;

  cloud = function (ms) {
    // the burst starts with the first frame the loop draws and not with `draw(0)`, so a still page
    // (reduced motion, `calm`) and the frame every page has always drawn are untouched by it
    if (burstWaiting && ms > 0) { burstWaiting = false; burstFrom = ms; }
    if (over(scatterFrom, ms, SCATTER_MS)) scatterFrom = -1;
    if (over(burstFrom, ms, BURST_MS)) burstFrom = -1;
    const dots = cycleWas(ms);
    if (!reacting() || (scatterFrom < 0 && burstFrom < 0)) return dots;
    const out = [];
    for (let i = 0; i < dots.length; i += 1) {
      const dir = bearing(i);
      const fly = away(i, ms, burstFrom, BURST_MS, BURST_BOX)
                + away(i, ms, scatterFrom, SCATTER_MS, SCATTER_BOX);
      const dot = dots[i];
      out.push([dot[0] + dir[0] * fly, dot[1] + dir[1] * fly, dot[2], dot[3], dot[4]]);
    }
    return out;
  };

  // the colour mode moved: the dots scatter from where they are and gather again. The mark's own
  // listener below repaints in the new colour; this one only says when the scatter started, and it is
  // registered first so that repaint is already the first frame of the scatter.
  if (document.addEventListener) {
    document.addEventListener('themechange', function () {
      if (reacting()) scatterFrom = previous > 0 ? previous : 0;
    });
  }
"""


def _logo_js() -> str:
    """G18: the cloud of dots — drawn here, in code, and quiet.

    One canvas, 26 dots, three scenes made of the same dots and morphing into each other for ever:
    (1) telemetry samples streaming round a small circuit, bunched in the corners and spread on the
    straights — the circuit is sampled on a **lap-time** table, so the bunching is the geometry and
    not a per-dot trick; (2) one car dot lapping with a fading trail; (3) a steering wheel turning
    slowly with a few sparks. The palette is the page's (`currentColor`, i.e. `--fg`), so the three
    colour modes need nothing here.

    G24 (driver, 2026-12-01): once the wheel has drawn its spokes it grows to ten times the mark around
    its hub, holds, and shrinks back — every cycle. The mark's canvas is 22 px wide and the big wheel is
    ~220, so the growth is drawn in a second canvas of its own (`#logogrow`, `.logogrow` in the page's
    stylesheet): fixed, transparent, `pointer-events: none`, behind the page's own text, its centre on
    the mark's centre. **The hub never moves**, so the part of the big wheel past the top (and on a
    narrow window the left) edge of the window is cut off, and that crop is the effect the driver wants.

    Cost: the loop asks for at most 25 frames a second and draws 26 circles each; a browser stops
    `requestAnimationFrame` by itself while the tab is hidden. `prefers-reduced-motion: reduce` gets
    **one still frame** and no frame request at all, and the choice is followed if the OS changes it
    while the page is open. The page's motion switch (G21) does the same: the mark is one of the
    things that move, so `calm` and `off` hold it still and `full` lets it run. Nothing is fetched:
    no image, no video, no font, no URL.
    """
    return r"""

(function () {
  const canvas = document.getElementById('logomark');
  if (!canvas || typeof canvas.getContext !== 'function') return;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;

  const BOX = 24;            // the mark is laid out in a 24 x 24 box, scaled to whatever it is drawn at
  const N = 26;              // dots in the cloud: few enough to stay calm at the size of the title
  const HOLD = 2600;         // ms a scene holds
  const MORPH = 1000;        // ms the dots take to travel from one scene to the next
  // G24 (driver, 2026-12-01): once the wheel has drawn its spokes it grows to ten times the box
  // around its hub, holds a moment so the blue and the red spoke read, and shrinks back — on every
  // cycle, not once and not on hover. The hub never moves, so the part of the big wheel past the top
  // (and on a narrow window the left) edge of the window is cut off: that crop is the effect.
  const GROW = 1500;         // ms the wheel takes to grow from 1x to BIGS x
  const BIG_HOLD = 600;      // ms it stays at ten times
  const SHRINK = 1500;       // ms it takes to come back, as smoothly as it went out
  const BIG = GROW + BIG_HOLD + SHRINK;   // the growth: the cycle is these 3.6 s longer
  const BIGS = 10;           // ten times the mark's box — about 220 px at the header size
  const FRAME = 40;          // ~25 frames a second: a logo must never cost the recorder anything
  const DOT = 0.72;          // dot radius, in box units
  const PI = 3.14159265;
  // L13 (driver, 2026-12-01): in the wheel scene two of the three spokes are tinted blue and red;
  // the third stays in the page colour (black in light mode, white in dark). A gentle touch.
  // Wheel dots 15-16 are spoke 1, 17-18 spoke 2, 19-20 spoke 3 (the rim is dots 0-14).
  const SPOKE_RGB = [[43, 125, 233], [229, 56, 59]];
  function spokeOf(i) { return (i >= 15 && i <= 18) ? (i - 15) >> 1 : -1; }

  // The circuit: a closed Catmull-Rom through fourteen control points. This array is the shape.
  const CONTROL = [[3.42, 19.7], [2.76, 12], [3.64, 5.62], [7.6, 2.98], [12.55, 2.76],
                   [17.72, 4.3], [21.02, 8.26], [18.16, 10.46], [14.42, 10.24], [13.54, 13.54],
                   [17.06, 15.96], [20.36, 19.04], [13.1, 20.8], [7.82, 21.24]];

  // ---- the circuit as arc length and as lap time ------------------------------------------------
  // A dot that moves at a constant rate through `time` is slow where the line is tight and quick
  // where it is straight, so the cloud bunches in the corners and spreads on the straights without
  // any per-dot fiddling: that is scene 1, and scene 2 uses the same table.
  const STEP = 20;
  const PX = [];
  const PY = [];
  (function build() {
    const n = CONTROL.length;
    for (let i = 0; i < n; i += 1) {
      const a = CONTROL[(i + n - 1) % n];
      const b = CONTROL[i];
      const c = CONTROL[(i + 1) % n];
      const d = CONTROL[(i + 2) % n];
      for (let s = 0; s < STEP; s += 1) {
        const t = s / STEP;
        const t2 = t * t;
        const t3 = t2 * t;
        PX.push(0.5 * (2 * b[0] + (-a[0] + c[0]) * t + (2 * a[0] - 5 * b[0] + 4 * c[0] - d[0]) * t2
                       + (-a[0] + 3 * b[0] - 3 * c[0] + d[0]) * t3));
        PY.push(0.5 * (2 * b[1] + (-a[1] + c[1]) * t + (2 * a[1] - 5 * b[1] + 4 * c[1] - d[1]) * t2
                       + (-a[1] + 3 * b[1] - 3 * c[1] + d[1]) * t3));
      }
    }
  })();
  const M = PX.length;
  const ARC = [0];
  const TIME = [0];
  const SPEED = [];
  for (let i = 1; i <= M; i += 1) {
    const dx = PX[i % M] - PX[i - 1];
    const dy = PY[i % M] - PY[i - 1];
    ARC.push(ARC[i - 1] + Math.sqrt(dx * dx + dy * dy));
  }
  for (let i = 0; i < M; i += 1) {
    const x0 = PX[(i + M - 1) % M], y0 = PY[(i + M - 1) % M];
    const x1 = PX[i], y1 = PY[i];
    const x2 = PX[(i + 1) % M], y2 = PY[(i + 1) % M];
    const ax = x1 - x0, ay = y1 - y0, bx = x2 - x1, by = y2 - y1;
    const la = Math.sqrt(ax * ax + ay * ay), lb = Math.sqrt(bx * bx + by * by);
    let turn = 0;
    if (la > 1e-9 && lb > 1e-9) {
      const cos = Math.max(-1, Math.min(1, (ax * bx + ay * by) / (la * lb)));
      turn = Math.abs(Math.acos(cos)) / (0.5 * (la + lb));
    }
    SPEED.push(1 / (1 + 6.5 * turn));
  }
  for (let i = 1; i <= M; i += 1) {
    const ds = ARC[i] - ARC[i - 1];
    TIME.push(TIME[i - 1] + ds / (0.45 + 0.55 * SPEED[i % M]));
  }
  const LAP = TIME[M];

  function pointAt(table, total, f) {
    const target = (((f % 1) + 1) % 1) * total;
    let lo = 0;
    let hi = table.length - 1;
    while (lo + 1 < hi) {
      const mid = (lo + hi) >> 1;
      if (table[mid] <= target) { lo = mid; } else { hi = mid; }
    }
    const span = table[hi] - table[lo] || 1e-9;
    const w = (target - table[lo]) / span;
    const i = lo % M;
    const j = hi % M;
    return [PX[i] + (PX[j] - PX[i]) * w, PY[i] + (PY[j] - PY[i]) * w];
  }
  function atTime(f) { return pointAt(TIME, LAP, f); }

  // ---- the three scenes: each one answers with [x, y, alpha, size] for every dot ----------------
  function sceneLine(ms) {
    const t = ms / 1000;
    const out = [];
    for (let i = 0; i < N; i += 1) {
      const u = i / N + t * 0.16;
      const p = atTime(u);
      const glow = 0.5 + 0.5 * Math.sin(2 * PI * (u - t * 0.16));
      out.push([p[0], p[1], 0.3 + 0.6 * glow, 1]);
    }
    return out;
  }

  function sceneCar(ms) {
    const t = ms / 1000;
    const head = t * 0.3;
    const out = [];
    for (let i = 0; i < N; i += 1) {
      const p = atTime(head - i * 0.0165);
      const fade = Math.max(0, 1 - i / (N * 0.92));
      out.push([p[0], p[1], 0.06 + 0.9 * fade * fade, i === 0 ? 1.5 : 1]);
    }
    return out;
  }

  function sceneWheel(ms) {
    const t = ms / 1000;
    const c = BOX / 2;
    const spin = t * 1.15;
    const out = [];
    const rim = 15;
    for (let i = 0; i < rim; i += 1) {
      const a = spin + 2 * PI * i / rim;
      out.push([c + 8.3 * Math.cos(a), c + 8.3 * Math.sin(a), 0.85, 1]);
    }
    for (let spoke = 0; spoke < 3; spoke += 1) {
      const a = spin + 2 * PI * spoke / 3 + PI / 6;
      const tint = spoke < 2 ? 1 : 0;
      out.push([c + 3.2 * Math.cos(a), c + 3.2 * Math.sin(a), 0.7, 1, tint]);
      out.push([c + 5.8 * Math.cos(a), c + 5.8 * Math.sin(a), 0.6, 1, tint]);
    }
    out.push([c, c, 0.9, 1.25]);
    const sparks = N - out.length;
    for (let i = 0; i < sparks; i += 1) {
      const life = (t * 0.55 + i / sparks) % 1;
      const a = spin * 1.6 + 2 * PI * i / sparks + 0.7;
      const r = 8.3 + life * 2.8;
      out.push([c + r * Math.cos(a), c + r * Math.sin(a),
                0.9 * (1 - life) * Math.min(1, life * 6), 0.8]);
    }
    return out;
  }

  const SCENES = [sceneLine, sceneCar, sceneWheel];

  function smooth(w) { return w * w * (3 - 2 * w); }

  // The cycle: line -> car -> wheel -> grow, hold, shrink -> line, for ever. The wheel's scene is
  // longer than the other two by the growth (G24), so its hold is HOLD + BIG and the morph out of it
  // starts after that. The other two scenes and every morph are exactly as they were.
  const SPAN = HOLD + MORPH;            // one scene's hold and the morph out of it
  const WHEEL_AT = 2 * SPAN;            // the wheel's scene starts here
  const WHEEL_HOLD = HOLD + BIG;        // its spokes, then the growth, then the way back
  const CYCLE = 3 * SPAN + BIG;         // 10.8 s before this release, 14.4 s now

  // G24: how far the wheel has grown, from 1 to BIGS, at this moment. Only the wheel grows, and only
  // after its spokes have been drawn: the growth begins where its hold ends and is over before the
  // dots leave for the racing line.
  function scaleAt(ms) {
    const t = (((ms % CYCLE) + CYCLE) % CYCLE);
    const from = WHEEL_AT + HOLD;
    if (t < from || t >= from + BIG) return 1;
    const k = t - from;
    if (k < GROW) return 1 + (BIGS - 1) * smooth(k / GROW);
    if (k < GROW + BIG_HOLD) return BIGS;
    return 1 + (BIGS - 1) * smooth(1 - (k - GROW - BIG_HOLD) / SHRINK);
  }

  function wheelOn(ms) {
    const t = (((ms % CYCLE) + CYCLE) % CYCLE);
    return t >= WHEEL_AT && t < WHEEL_AT + WHEEL_HOLD;
  }

  function cloud(ms) {
    const t = (((ms % CYCLE) + CYCLE) % CYCLE);
    let index, phase, hold;
    if (t < WHEEL_AT) {
      index = Math.floor(t / SPAN);
      phase = t - index * SPAN;
      hold = HOLD;
    } else {
      index = 2;
      phase = t - WHEEL_AT;
      hold = WHEEL_HOLD;
    }
    const here = SCENES[index](ms);
    if (phase <= hold) return here;
    const there = SCENES[(index + 1) % 3](ms);
    const w = smooth((phase - hold) / MORPH);
    const out = [];
    for (let i = 0; i < N; i += 1) {
      const a = here[i];
      const b = there[i];
      const ta = a[4] || 0;
      const tb = b[4] || 0;
      out.push([a[0] + (b[0] - a[0]) * w, a[1] + (b[1] - a[1]) * w,
                a[2] + (b[2] - a[2]) * w, a[3] + (b[3] - a[3]) * w, ta + (tb - ta) * w]);
    }
    return out;
  }

  // ---- drawing -----------------------------------------------------------------------------------
  // The colour is the page's own text colour, so the mark follows the colour mode (G11) with
  // nothing here knowing what the modes are; it is re-read when the mode switch says it moved.
  let colour = '';
  let pageRgb = null;
  function readColour() {
    try {
      const style = window.getComputedStyle ? window.getComputedStyle(canvas) : null;
      colour = (style && style.color) || colour || 'currentColor';
    } catch (error) {
      colour = colour || 'currentColor';
    }
    const m = /rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)/.exec(colour);
    pageRgb = m ? [+m[1], +m[2], +m[3]] : null;
  }

  function dotColour(i, tint) {
    const k = spokeOf(i);
    if (k < 0 || !(tint > 0) || !pageRgb) return colour;
    const t = Math.min(1, tint);
    const to = SPOKE_RGB[k];
    return 'rgb(' + Math.round(pageRgb[0] + (to[0] - pageRgb[0]) * t) + ', '
      + Math.round(pageRgb[1] + (to[1] - pageRgb[1]) * t) + ', '
      + Math.round(pageRgb[2] + (to[2] - pageRgb[2]) * t) + ')';
  }

  function fit() {
    const css = canvas.clientWidth || 22;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    const px = Math.max(8, Math.round(css * ratio));
    if (canvas.width !== px || canvas.height !== px) {
      canvas.width = px;
      canvas.height = px;
    }
    const scale = px / BOX;
    if (typeof ctx.setTransform === 'function') ctx.setTransform(scale, 0, 0, scale, 0, 0);
    else ctx.scale(scale, scale);
  }

  function draw(ms) {
    fit();
    if (!colour) readColour();
    const dots = cloud(ms);
    ctx.clearRect(0, 0, BOX, BOX);
    ctx.fillStyle = colour;
    for (let i = 0; i < dots.length; i += 1) {
      const dot = dots[i];
      ctx.fillStyle = dotColour(i, dot[4]);
      ctx.globalAlpha = Math.max(0, Math.min(1, dot[2]));
      ctx.beginPath();
      ctx.arc(dot[0], dot[1], DOT * dot[3], 0, 2 * PI);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
    // G24: the same wheel in the growth layer. The OS's reduced-motion setting stills the mark into
    // one frame, and then the layer holds nothing; the page's motion switch never stills the logo
    // (L15), so `full`, `calm` and `off` all grow the wheel.
    if (calm()) { forgetGrow(); } else { drawGrow(ms); }
  }

  // ---- G24: the same wheel, ten times the size, in a layer of its own -----------------------------
  // The mark's canvas is 22 px wide, so a wheel ten times bigger does not fit in it. The growth is
  // drawn in a second canvas (`#logogrow`, `.logogrow` in the page's stylesheet): transparent, out of
  // the pointer's way, behind the page's own text, with its centre on the mark's centre. The hub never
  // moves; the part of the big wheel past the top (and on a narrow window the left) edge of the window
  // is cut off, and that crop is the effect the driver asked for. A page that carries no such canvas
  // (an older frame, a test with one canvas) grows nothing and is otherwise unchanged.
  const layer = document.getElementById ? document.getElementById('logogrow') : null;
  const big = (layer && typeof layer.getContext === 'function') ? layer.getContext('2d') : null;
  let hubX = 0;
  let hubY = 0;
  let bigDrawn = false;

  function css(node, name, value) {
    if (node.style && node.style[name] !== value) node.style[name] = value;
  }

  // Where the mark is on the page — its box's centre, which is the hub the wheel turns about. Read it
  // on every drawn frame, so the layer stays on the mark if the window or the page moves.
  function findHub() {
    if (typeof canvas.getBoundingClientRect !== 'function') return false;
    const box = canvas.getBoundingClientRect();
    if (!box) return false;
    hubX = (box.left + box.right) / 2;
    hubY = (box.top + box.bottom) / 2;
    return true;
  }

  function forgetGrow() {
    if (!big || !bigDrawn) return;
    big.setTransform(1, 0, 0, 1, 0, 0);
    big.clearRect(0, 0, layer.width, layer.height);
    bigDrawn = false;
  }

  function drawGrow(ms) {
    if (!big) return;
    if (!wheelOn(ms)) { forgetGrow(); return; }
    const box = canvas.clientWidth || 22;             // the mark's own box, in css pixels
    const size = box * BIGS;                          // ten times it: ~220 px at the header size
    if (!findHub()) { hubX = 0; hubY = 0; }
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    const px = Math.max(8, Math.round(size * ratio));
    if (layer.width !== px || layer.height !== px) { layer.width = px; layer.height = px; }
    css(layer, 'width', size + 'px');
    css(layer, 'height', size + 'px');
    css(layer, 'left', (hubX - size / 2) + 'px');
    css(layer, 'top', (hubY - size / 2) + 'px');
    const zoom = px * scaleAt(ms) / (BOX * BIGS);     // box units -> device pixels, at this growth
    const shift = px / 2 - zoom * (BOX / 2);          // the hub is the layer's centre, always
    if (!colour) readColour();
    big.setTransform(1, 0, 0, 1, 0, 0);
    big.clearRect(0, 0, px, px);
    big.setTransform(zoom, 0, 0, zoom, shift, shift);
    const dots = sceneWheel(ms);
    for (let i = 0; i < dots.length; i += 1) {
      const dot = dots[i];
      big.fillStyle = dotColour(i, dot[4]);
      big.globalAlpha = Math.max(0, Math.min(1, dot[2]));
      big.beginPath();
      big.arc(dot[0], dot[1], DOT * dot[3], 0, 2 * PI);
      big.fill();
    }
    big.globalAlpha = 1;
    bigDrawn = true;
  }

  // ---- when to draw ------------------------------------------------------------------------------
  // Nothing is animated if the OS asks for reduced motion: one still frame, and no frame is ever
  // requested. Otherwise the loop asks for a frame and draws at most 25 a second; a browser stops
  // requestAnimationFrame by itself while the tab is hidden, so a hidden page costs nothing.
  const query = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  let running = false;
  let previous = -1;

  function calm() { return !!(query && query.matches); }

  function tick(now) {
    running = false;
    if (calm()) return;
    if (previous < 0 || now - previous >= FRAME) {
      previous = now;
      draw(now);
    }
    running = true;
    window.requestAnimationFrame(tick);
  }

  function begin() {
    if (running) return;
    readColour();
    draw(0);
    if (calm()) return;
    running = true;
    previous = 0;
    window.requestAnimationFrame(tick);
  }

  // the colour mode moved: the mark is painted in the page's colour, so it is repainted, not re-measured
  if (document.addEventListener) {
    document.addEventListener('themechange', function () {
      readColour();
      draw(previous > 0 ? previous : 0);
    });
  }
  // the OS setting can change while the page is open: follow it both ways
  if (query && query.addEventListener) {
    query.addEventListener('change', function () {
      if (calm()) {
        running = false;
        draw(previous > 0 ? previous : 0);
      } else {
        begin();
      }
    });
  }
  if (document.readyState === 'loading' && document.addEventListener) {
    document.addEventListener('DOMContentLoaded', begin);
  } else {
    begin();
  }
})();
""".replace(_LOGO_LEGACY_CALM, _LOGO_MOTION)


#: G21: the motion switch's vocabulary. `full` is everything, `calm` the four animations that teach
#: (replay, gain map, linked cursor, live car dot), `off` nothing that moves by itself.
MOTION_KEY = "simcoach.motion"
MOTION_MODES = ("full", "calm", "off")

#: G21: the attribute on `<html>`, in the markup so a page whose script never ran still has one.
#: It is a constant of its own so a test can take the switch out of the frame and prove that nothing
#: else in the Report and Session pages moved (v0.3.10 → this release is additive, byte for byte).
_MOTION_ATTR = ' data-motion="full"'

#: G21: the switch's first line — in the head, in the same `<script>` that sets the colour mode, so
#: `<html data-motion>` is right before the first paint. The theme is read there for the same reason:
#: the driver must never see the page in a setting they did not choose. Nothing else is needed to
#: paint the control: the icon and the chosen word come from `html[data-motion=…]` in the stylesheet.
_MOTION_HEAD = """
(function () {
  var mode = 'full';
  try {
    var stored = localStorage.getItem('simcoach.motion');
    if (stored === 'full' || stored === 'calm' || stored === 'off') mode = stored;
  } catch (error) {}
  document.documentElement.setAttribute('data-motion', mode);
})();"""

#: G21: the control's own stylesheet — a slim column at the left edge, faint until it is used. The
#: `body` gutter in the two media queries is what keeps it off the page's content (numbers, graph
#: lines, the track map): on a wide window the page's own margin is already wider than the column, on
#: a narrow one the body makes room for it, and below 46rem the column is the icon alone.
_MOTION_CSS = """
 /* G21 (driver 2026-12-01): the motion switch. One icon for the current setting at the left edge,
    vertically centred, fixed so it does not scroll with the page; it opens to the three choices on
    hover, on focus or on a click, and it is faint until it is used. `top: 50%` plus the transform is
    what re-centres it when the window is resized — no resize listener anywhere. */
 .motionpanel { position: fixed; left: .35rem; top: 50%; transform: translateY(-50%);
                display: flex; flex-direction: column; align-items: stretch; gap: .15rem;
                z-index: 50; opacity: .35; transition: opacity .15s; font-size: .62rem; }
 .motionpanel:hover, .motionpanel:focus-within, .motionpanel.open { opacity: 1; }
 .motionpanel button { display: flex; gap: .2rem; align-items: center; padding: .12rem .3rem;
                       font: inherit; line-height: 1.35; color: var(--fg); background: var(--input);
                       border: 1px solid var(--border); border-radius: 6px; cursor: pointer;
                       white-space: nowrap; }
 .motionpanel button:hover { background: var(--input-hover); }
 .motionpanel .motionglyph { letter-spacing: -.06em; }
 .motionchoices { display: none; flex-direction: column; gap: .15rem; }
 .motionpanel:hover .motionchoices, .motionpanel:focus-within .motionchoices,
 .motionpanel.open .motionchoices { display: flex; }
 /* the icon says what the page is set to, and the open column marks the same choice — in CSS, from
    the attribute the head script has already written, so there is no flash of the wrong setting */
 html[data-motion="full"] #motionicon .motionglyph::after { content: ">>"; }
 html[data-motion="calm"] #motionicon .motionglyph::after { content: ">"; }
 html[data-motion="off"] #motionicon .motionglyph::after { content: "||"; }
 html[data-motion="full"] #motionicon .motionword::after { content: "full"; }
 html[data-motion="calm"] #motionicon .motionword::after { content: "calm"; }
 html[data-motion="off"] #motionicon .motionword::after { content: "off"; }
 html[data-motion="full"] .motionchoices [data-motion="full"],
 html[data-motion="calm"] .motionchoices [data-motion="calm"],
 html[data-motion="off"] .motionchoices [data-motion="off"] { outline: 2px solid var(--sel);
                                                             outline-offset: 1px; }
 @media (max-width: 70rem) { body { padding-left: 3.6rem; padding-right: .6rem; } }
 @media (max-width: 46rem) {
   .motionpanel .motionword { display: none; }
   body { padding-left: 2.4rem; padding-right: .4rem; }
 }
 /* G21 item 1: the ghost replay's bar — Play/Pause, 1x/2x/4x, a progress track and a sentence. */
 .replaybar { gap: .45rem; }
 .replaybar button.on { outline: 2px solid var(--sel); outline-offset: 1px; }
 .replaytrack { display: inline-block; width: 8rem; height: .5rem; border-radius: 3px;
                background: var(--sector-none); overflow: hidden; vertical-align: middle; }
 .replayfill { display: block; width: 0; height: 100%; background: var(--sel); }
 #replaystate { font-size: .78rem; }
 /* G21 item 4: the ★ — the one mark the Report, the Graphs legend and the Session strip share.
    A page adds the class and nothing else — one span around a star it already prints — and this rule
    alone decides whether it runs, and it decides it exactly as
    `window.simcoachMotion.enabled('glint')` does: `full` runs it once, `calm` and `off` run nothing,
    and the OS asking for reduced motion never buys more than calm. The last keyframe is the ★ as it
    is printed without this rule at all, so the glyph ends where the page always had it; it does not
    loop, it asks no script for a frame, and it is over before the driver reads the row. */
 @keyframes glint { 0% { opacity: .1; transform: scale(.45) rotate(-20deg); }
                    62% { opacity: 1; transform: scale(1.18) rotate(7deg); }
                    100% { opacity: 1; transform: none; } }
 .glint { display: inline-block; }
 html[data-motion="full"] .glint { animation: glint .9s ease-out 1; }
 @media (prefers-reduced-motion: reduce) { html[data-motion="full"] .glint { animation: none; } }
 /* G21 items 5 and 6: the Report's own entrance is applied by the script at the foot of that
    body, one property at a time, and every property is taken off again on the last frame — so a page
    the switch held still, or one whose script never ran, is the page exactly as the server printed
    it. `clip-path` and `font-variant-numeric` change no box, so nothing on the page can jump. */
 /* G21 item 5 (the bars): the Graphs waterfall's corner bars grow up from their baseline, smallest
    first, so the biggest loss lands last. The tab's own script queues them (`class="grow"` and the
    index in `--grow`); this rule alone decides whether that means anything, and it decides it the
    same way the switch answers for this animation — `full` grows them once, `calm` and `off` draw
    nothing, and the OS asking for reduced motion never buys more than calm. `transform` and
    `opacity` change no box, so the page cannot jump; the last keyframe is the bar as the page
    printed it, and the fill mode holds it there. */
 html[data-motion="full"] .bars button.bar.grow .bar-body {
   animation: bargrow .34s cubic-bezier(.2, .7, .3, 1) both;
   animation-delay: calc(var(--grow, 0) * 45ms);
   transform-origin: 50% 100%; }
 @keyframes bargrow { from { transform: scaleY(0); opacity: .45; } to { transform: scaleY(1); opacity: 1; } }
 @media (prefers-reduced-motion: reduce) {
   html[data-motion="full"] .bars button.bar.grow .bar-body { animation: none; } }"""


def _motion_choice(mode: str, glyph: str, word: str, title: str) -> str:
    """One of the three choices: a glyph, the word on a wide window, and what it means."""
    return (f'<button data-motion="{mode}" aria-pressed="false" title="{html.escape(title, quote=True)}">'
            f'<span class="motionglyph">{glyph}</span>'
            f'<span class="motionword">{word}</span></button>')


def _motion_control() -> str:
    """G21 (the driver's design): the motion switch — a slim column at the left edge, vertically centred.

    One icon for the current setting, opening to the three choices on hover, on focus or on a click.
    `position: fixed` so it does not scroll with the page, `top: 50%` with a transform so it is
    re-centred when the window is resized (no resize listener), faint until it is used, and clear of
    the page's content: the body keeps a gutter at the left (see `_MOTION_CSS`), and on a narrow
    window the column is the icon alone. The icon and the marked choice are drawn by the stylesheet
    from `<html data-motion>`, which the head script sets before the first paint.
    """
    return ('<div class="motionpanel" id="motionpanel" role="group" aria-label="motion">'
            '<button id="motionicon" aria-expanded="false" aria-label="motion" '
            'title="motion — click for calm or off">'
            '<span class="motionglyph"></span><span class="motionword"></span></button>'
            '<span class="motionchoices" id="motionchoices">'
            + _motion_choice("full", "&gt;&gt;", "full",
                             "full — every animation the pages have")
            + _motion_choice("calm", "&gt;", "calm",
                             "calm — only the four that teach: the ghost replay, the gain map, the "
                             "linked cursor, the live car dot")
            + _motion_choice("off", "||", "off",
                             "off — nothing moves; the ghost replay still runs when Play is pressed")
            + '</span></div>')


def _motion_js() -> str:
    """G21: the motion switch every animation on the page asks, and the driver's control.

    One global, `window.simcoachMotion`, with:

    * `mode()` — the driver's setting: `full`, `calm` or `off` (what `<html data-motion>` carries);
    * `enabled(name)` — may that animation run, right now. `full` says yes to everything; `calm` yes
      only to the four that teach (`replay`, `gainmap`, `cursor`, `cardot`); `off` to nothing. With
      `prefers-reduced-motion: reduce` only those four may run, **even in `full`** — the same rule the
      logo has always followed;
    * `onChange(fn)` — `fn(mode)` on every change; the page also gets a `motionchange` event on
      `document`, so a script that never met this one can still follow it;
    * `set(mode)`, `reduced()`, `effective()` — the control's own way in, and the two questions a
      script asks when it needs the answer rather than the setting.

    `mode()` answers the setting and not the media query, because that is what the control shows and
    what the attribute carries; `effective()` is the two together. Nothing here animates and nothing
    here runs on a timer: it is one read of the browser's storage and one attribute.

    The driver's own exception — "off means nothing moves, except the replay when Play is pressed" —
    lives in `core/serve_tabs._replay_script()`, where the Play button is: a press is the driver
    asking, so it is not `enabled()`'s business.
    """
    return r"""
(function () {
  const KEY = 'simcoach.motion';
  const TEACH = {replay: true, gainmap: true, cursor: true, cardot: true};
  const query = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  const listeners = [];
  function read() {
    try {
      const stored = localStorage.getItem(KEY);
      return stored === 'calm' || stored === 'off' || stored === 'full' ? stored : 'full';
    } catch (error) { return 'full'; }
  }
  function reduced() { return !!(query && query.matches); }
  function apply() {
    const mode = read();
    document.documentElement.setAttribute('data-motion', mode);
    for (let i = 0; i < listeners.length; i += 1) {
      try { listeners[i](mode); } catch (error) {}
    }
    if (typeof CustomEvent === 'function' && document.dispatchEvent) {
      document.dispatchEvent(new CustomEvent('motionchange', {detail: mode}));
    }
  }
  const api = {
    mode: read,
    reduced: reduced,
    effective: function () { const mode = read(); return reduced() && mode === 'full' ? 'calm' : mode; },
    enabled: function (name) {
      const mode = read();
      if (mode === 'off') return false;
      if (mode === 'calm' || reduced()) return !!TEACH[name];
      return true;
    },
    set: function (mode) {
      if (mode !== 'full' && mode !== 'calm' && mode !== 'off') return read();
      try { localStorage.setItem(KEY, mode); } catch (error) {}
      apply();
      return mode;
    },
    onChange: function (fn) {
      if (typeof fn === 'function') listeners.push(fn);
      return function () {
        const at = listeners.indexOf(fn);
        if (at >= 0) listeners.splice(at, 1);
      };
    }
  };
  window.simcoachMotion = api;
  document.documentElement.setAttribute('data-motion', api.mode());
  // the OS's reduced-motion setting can change while the page is open: follow it both ways
  if (query && query.addEventListener) query.addEventListener('change', apply);
  // the driver's control: one icon for the setting, opening to the three choices
  const panel = document.getElementById('motionpanel');
  const icon = document.getElementById('motionicon');
  if (panel && icon) {
    const choices = panel.querySelectorAll('[data-motion]');
    function paint(mode) {
      for (let i = 0; i < choices.length; i += 1) {
        const on = choices[i].getAttribute('data-motion') === mode;
        choices[i].classList.toggle('on', on);
        choices[i].setAttribute('aria-pressed', on ? 'true' : 'false');
      }
      icon.setAttribute('aria-label', 'motion: ' + mode);
      icon.setAttribute('title', 'motion: ' + mode + ' — click for calm or off');
    }
    function shut() {
      panel.classList.remove('open');
      icon.setAttribute('aria-expanded', 'false');
    }
    for (let i = 0; i < choices.length; i += 1) {
      choices[i].addEventListener('click', function (event) {
        api.set(event.currentTarget.getAttribute('data-motion'));
        shut();
      });
    }
    icon.addEventListener('click', function () {
      const open = panel.classList.toggle('open');
      icon.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') shut();
    });
    api.onChange(paint);
    paint(api.mode());
  }
})();
"""


#: The switch's whole `<script>` block: one string, so a page rendered with it taken out carries no
#: empty tag where it was (that is what the byte-for-byte test on Report and Session relies on).
_MOTION_SCRIPT = "<script>" + _motion_js() + "</script>"

def _motion_ask_js() -> str:
    """G21: how any script on any page asks the motion switch what it may do.

    The switch itself is `window.simcoachMotion` (its script sets `data-motion` on `<html>` before the
    first paint, beside the colour mode). This is the *asking* side, in one place, so that the four
    pieces built here — the linked cursor, the live car dot, the waiting note, and the ghost replay's
    neighbours — cannot drift apart on what `calm` and `off` mean.

    It answers the same way when the switch is not on the page (an older page, a test that runs one
    block alone): `data-motion` on `<html>`, and `prefers-reduced-motion: reduce` never buying more
    than `calm`. `off` still allows the one thing the driver asked for — the ghost replay when *the driver*
    presses Play — because that is not the page moving by itself.
    """
    return r"""
window.simcoachMotionOn = window.simcoachMotionOn || function (name, teaches) {
  try {
    if (window.simcoachMotion && typeof window.simcoachMotion.enabled === 'function') {
      return !!window.simcoachMotion.enabled(name);        // the switch on the page has the answer
    }
  } catch (error) { /* a switch that throws is not a reason to animate */ }
  var reduce = false;
  try { reduce = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); }
  catch (error) { reduce = false; }
  var mode = 'full';
  try { mode = document.documentElement.getAttribute('data-motion') || 'full'; } catch (error) {}
  if (mode !== 'calm' && mode !== 'off') mode = 'full';
  if (reduce && mode === 'full') mode = 'calm';           // reduce asks for calm, never for less
  // `teaches` is the caller's own declaration ("calm keeps this one"), so the driver's list of four
  // lives where the four are drawn, not in this frame; the replay is the one `off` still allows,
  // because there the driver has pressed Play themselves.
  if (mode === 'off') return name === 'replay';
  if (mode === 'calm') return !!teaches || name === 'replay';
  return true;
};
"""


def _wait_html() -> str:
    """G21 item 13: the small note that says the server is working, on every page, once.

    It is hidden until a navigation has taken more than ~600 ms (the script arms it on the click, so
    a fast page never shows it) and it never blocks the pointer. The wheel is the logo's own wheel —
    a rim, a hub, and the three spokes of L13 — drawn as SVG so it needs no canvas, no second id and
    no animation frame: under `full` it fades in once, under `calm` and `off` it simply appears.
    """
    return ('<div id="waiting" class="waiting" role="status" aria-live="polite" hidden>'
            '<svg class="waitwheel" viewBox="0 0 44 44" width="18" height="18" aria-hidden="true">'
            '<circle cx="22" cy="22" r="17.5" fill="none" stroke="currentColor" stroke-width="3"/>'
            '<path d="M22 18.6V5" stroke="#2b7de9" stroke-width="3.4" stroke-linecap="round"/>'
            '<path d="M19.1 23.7 7.4 30.5" stroke="#e5383b" stroke-width="3.4" '
            'stroke-linecap="round"/>'
            '<path d="M24.9 23.7 36.6 30.5" stroke="currentColor" stroke-width="3.4" '
            'stroke-linecap="round"/><circle cx="22" cy="22" r="3.4" fill="currentColor"/>'
            '</svg><span>reading your laps\u2026</span></div>')


def _wait_js() -> str:
    """G21 item 13: show the note only when a page the driver asked for is slow to arrive.

    Armed by the driver's own click on a link (or a form submit) and shown 600 ms later — so a page
    that arrives in 80 ms shows nothing at all, and one that takes a second or more shows the note
    while the browser waits. It is disarmed the moment the page starts to go away, on Escape, and by
    a 20 s safety timer for a navigation the browser abandons. No timer is ever armed while the page
    is hidden, and none of this runs at all until the driver asks for something.
    """
    return r"""
(function () {
  const box = document.getElementById('waiting');
  if (!box) return;
  let timer = null, safety = null;
  function hide() {
    if (timer) { clearTimeout(timer); timer = null; }
    if (safety) { clearTimeout(safety); safety = null; }
    box.hidden = true;
    box.classList.remove('in');
  }
  function show() {
    timer = null;
    box.hidden = false;
    let animated = false;
    try { animated = !window.simcoachMotionOn || window.simcoachMotionOn('waiting', false); }
    catch (error) { animated = false; }
    // the fade is decoration, not teaching: `full` only, and CSS drops it for reduced motion too
    box.classList.toggle('in', !!animated);
    safety = setTimeout(hide, 20000);
  }
  function arm() {
    if (timer || !box.hidden) return;
    if (document.hidden) return;              // nothing at all while the page is not on screen
    timer = setTimeout(show, 600);
  }
  document.addEventListener('click', (event) => {
    if (event.defaultPrevented || event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const node = event.target;
    const link = node && node.closest ? node.closest('a[href]') : null;
    if (!link) return;
    if (link.target === '_blank' || link.hasAttribute('download')) return;
    const href = link.getAttribute('href') || '';
    if (!href || href.charAt(0) === '#') return;
    if (href.split('#')[0] === location.pathname + location.search) return;   // this very page
    arm();
  }, true);
  document.addEventListener('submit', (event) => {
    if (!event.defaultPrevented) arm();
  }, true);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') hide();
  });
  window.addEventListener('pagehide', hide);
  window.addEventListener('beforeunload', hide);
  document.addEventListener('visibilitychange', () => { if (document.hidden) hide(); });
})();
"""


def _live_map_js() -> str:
    """G21 item 10: the small map with the car's dot, on the run page, while a session records.

    The panel does not exist on the page until the poll says the source carries a position: a SimHub
    session (B7, no x/z) gets no panel at all rather than an empty box. It is drawn from the existing
    2 s `/api/live/state` poll — the position arrives with the live values (`ingest/live.py`) and the
    track arrives in the same answer's `map` block — so the page asks the server exactly as often as
    it did before, and the drawing is one path and one circle per poll. Under `off` the dot does not
    move, so the panel is not shown: the driver's `off` means nothing moves, and a map whose dot is
    frozen would be a lie about a moving car.

    **The track, not the metres driven.** With SimHub's map file for this drive's layout on the disk,
    the server sends the whole lap in `map` (`core.serve.page_map_block`) and the page draws that
    closed line, so the track is there at the first metre of the first drive instead of appearing a
    pixel at a time behind the car. Without one it draws the line the car itself has drawn, exactly
    as it did before, and the answer's `note` says why in words.
    """
    return r"""
(function () {
  const NS = 'http://www.w3.org/2000/svg';
  let host = null, box = null, trail = null, dot = null, title = null;
  function el(tag, attrs) {
    const node = document.createElementNS(NS, tag);
    for (const [name, value] of Object.entries(attrs || {})) node.setAttribute(name, value);
    return node;
  }
  function css(name, fallback) {
    try {
      const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
      return value || fallback;
    } catch (error) { return fallback; }
  }
  function build() {
    host = document.createElement('div');
    host.id = 'livemap';
    host.className = 'livemap';
    title = document.createElement('div');
    title.className = 'livemap-title';
    box = el('svg', {viewBox: '0 0 168 112', class: 'livemap-svg'});
    trail = el('path', {fill: 'none', stroke: css('--map', '#c8c8cc'), 'stroke-width': 1.6});
    dot = el('circle', {r: 4, fill: css('--sel', '#1d4ed8')});
    box.appendChild(trail);
    box.appendChild(dot);
    host.appendChild(title);
    host.appendChild(box);
    document.body.appendChild(host);
  }
  function draw(state) {
    const live = (state && state.live) || {};
    let allowed = true;
    try { allowed = !window.simcoachMotionOn || window.simcoachMotionOn('cardot', true); }
    catch (error) { allowed = false; }
    if (!state || !state.recording || !live.has_positions || !allowed) {
      if (host) host.hidden = true;                // absent, not an empty box
      return;
    }
    if (!host) build();
    host.hidden = false;
    // SimHub's own outline for this layout, in metres, when Sim Coach found the file: one closed
    // line for the whole lap, so the map does not have to wait for the car to draw it.
    const whole = state.map && state.map.x && state.map.x.length > 1 ? state.map : null;
    const xs = whole ? whole.x : (live.path_x || []);
    const zs = whole ? whole.z : (live.path_z || []);
    let x0 = Infinity, x1 = -Infinity, z0 = Infinity, z1 = -Infinity;
    for (let i = 0; i < xs.length; i++) {
      const x = xs[i], z = zs[i];
      if (x === null || z === null) continue;
      if (x < x0) x0 = x; if (x > x1) x1 = x;
      if (z < z0) z0 = z; if (z > z1) z1 = z;
    }
    if (live.x_m !== null && live.x_m !== undefined) { x1 = Math.max(x1, live.x_m); x0 = Math.min(x0, live.x_m); }
    if (live.z_m !== null && live.z_m !== undefined) { z1 = Math.max(z1, live.z_m); z0 = Math.min(z0, live.z_m); }
    const width = 168, height = 112, pad = 7;
    if (!isFinite(x0)) { trail.setAttribute('d', ''); dot.setAttribute('r', 0); return; }
    const span = Math.max(x1 - x0, z1 - z0, 1);
    const scale = (Math.min(width, height) - 2 * pad) / span;
    const ox = (width - (x1 - x0) * scale) / 2 - x0 * scale;
    const oy = (height - (z1 - z0) * scale) / 2 - z0 * scale;
    let path = '', pen = false;
    for (let i = 0; i < xs.length; i++) {
      const x = xs[i], z = zs[i];
      if (x === null || z === null) { pen = false; continue; }
      path += (pen ? 'L' : 'M') + (ox + x * scale).toFixed(1) + ' ' + (oy + z * scale).toFixed(1) + ' ';
      pen = true;
    }
    if (whole && path) path += 'Z';                // a lap ends where it began
    trail.setAttribute('d', path);
    if (live.x_m === null || live.x_m === undefined || live.z_m === null || live.z_m === undefined) {
      dot.setAttribute('r', 0);
    } else {
      dot.setAttribute('cx', (ox + live.x_m * scale).toFixed(1));
      dot.setAttribute('cy', (oy + live.z_m * scale).toFixed(1));
      dot.setAttribute('r', 4);
    }
    const lap = live.lap !== null && live.lap !== undefined ? 'lap ' + live.lap : 'this lap';
    const at = live.lap_dist_m !== null && live.lap_dist_m !== undefined
      ? ' \u00b7 ' + Math.round(live.lap_dist_m) + ' m' : '';
    // which outline is on screen: SimHub's file for this layout, or the metres this drive has covered.
    // The second is the honest answer when there is no file to draw, so it is said and not implied.
    title.textContent = 'live \u00b7 ' + lap + at
      + (whole ? ' \u00b7 SimHub\'s track' : ' \u00b7 this drive\'s outline');
  }
  window.simcoachLiveMap = {update: draw};
})();
"""

#: G21: the asking side and the waiting note, as named blocks for the same reason.
_ASK_SCRIPT = "<script>" + _motion_ask_js() + "</script>"
_WAIT_SCRIPT = "<script>" + _wait_js() + "</script>"

#: Where `_page_frame` puts the body while it builds the frame. A NUL cannot appear in the HTML this
#: module writes (`html.escape` leaves it alone but nothing here ever makes one), so the split cannot
#: find the wrong place.
_BODY_SLOT = "\x00simcoach-body\x00"


def _page_frame(script: str, *, hidden: int = 0, hide_key: str | None = None,
                hide_on: bool = False) -> tuple[str, str]:
    """`_page`'s own frame, in two halves: everything before the body and everything after it.

    The Lines page is sent in two chunks (design §3 D): the first is this head and the page's cheap
    parts, the second the ideal line. Building them separately is what makes the first chunk go out
    before the second is computed — `_page(body, …)` is the same frame joined around the body, so a
    page served in one chunk is byte for byte the page `_page` always produced.
    """
    text = _page(_BODY_SLOT, script, hidden=hidden, hide_key=hide_key, hide_on=hide_on)
    head, found, foot = text.partition(_BODY_SLOT)
    if not found:                        # the frame lost its slot: serve the page rather than nothing
        return text, ""
    return head, foot


def _profile_bar() -> str:
    """The one-click driver-profile switch under the title, or `""` while profiles are off.

    The bar is drawn from `core.profiles` in the page frame, so every page carries the same
    control; the form's return address is this request's own path and query, kept in a context
    variable by the middleware (a page built without a request falls back to `/`). A failure in
    the bar is a sentence on the page, never a page without its numbers.
    """
    try:
        return profiles_mod.bar(_CURRENT_PATH.get())
    except Exception as exc:                   # one helper never costs a page (§13 D1)
        return ('<p class="profileproblem" role="alert">the driver profile bar could not be '
                f'drawn ({html.escape(type(exc).__name__, quote=True)})</p>')


def _second_screen_chrome() -> str:
    """The second screen's two controls in the page's footer — and nothing when it is not running.

    v0.3.30 item 7 gave the second screen (`core/second_screen.py`) the page's **chrome only**: one
    button that opens the small live page in a popup window on a second monitor (E1), and the address
    with its QR code (a `<details>`, so nothing moves until it is opened) linking on to the pairing
    page that lists what the listener exposes. It reads the module's own `current()`, so a
    test client and an app whose second port was taken render exactly the page they did before —
    there is no button that could not reach anything.
    """
    from core import second_screen

    return second_screen.chrome()


def _second_screen_script() -> str:
    """The one click's handler. Empty when there is no button, so no page carries a dead script."""
    from core import second_screen

    return second_screen.chrome_script()


def _page(body: str, script: str, *, hidden: int = 0, hide_key: str | None = None,
          hide_on: bool = False) -> str:
    """The one page frame.

    G13: `hidden` is **how many laps "Hide invalid" hides on this page**, counted by the server from
    the session (one authority, `hidden_lap_numbers`), never by the script counting the rows that are
    left — on a filtered page the rows are gone, which is why the button read "Show all (0 hidden)"
    on Graphs and the "… hidden" line was empty. `hide_key` is the browser storage key the choice is
    remembered under: one per session on a session page (like the lap selection), one for the lists.
    The button and the note are rendered in their on-state here too, so a page reloaded with `hide=1`
    says how many are hidden before any script runs.
    """
    # G37 (driver, 2026-12-02): the number is the invalid laps **this tab shows**, and a tab with
    # none to hide says so and is greyed — on the 19:55 drive Graphs and Lines read "Show all (2
    # hidden)" while the two invalid laps were out-laps those tabs never list, so the click could not
    # change anything and the button looked broken.
    nothing_to_hide = int(hidden) <= 0
    hide_button = (
        f'<button id="hideinvalid" data-hidden="{int(hidden)}"'
        + (f' data-key="{html.escape(hide_key, quote=True)}"' if hide_key else "")
        + (' disabled title="no invalid laps on this tab to hide"' if nothing_to_hide else
           ' title="show only valid laps; the analysis does not change"') + ">"
        + ("no invalid laps here" if nothing_to_hide else
           (f"Show all ({int(hidden)} hidden)" if hide_on else "Hide invalid")) + "</button>")
    hide_note = (f" — {int(hidden)} invalid lap(s) hidden, one click away"
                 if hide_on and hidden else "")
    return f"""<!doctype html>
<html lang="en"{_MOTION_ATTR}><head><meta charset="utf-8"><title>Sim Coach</title>
<script>try {{ document.documentElement.className = 'theme-' +
  (localStorage.getItem('simcoach.theme') || 'white'); }} catch (error) {{}}{_MOTION_HEAD}</script>
<style>
 /* G11 (driver 2026-11-30): three colour modes, remembered. White is the default and is exactly the
    page as it was; the other two are the same page with its colours swapped through these variables.
    The lap colours are NOT in here: they keep their values in every mode (the driver asked to be
    consulted before those change). */
 :root {{
   --bg: #fff; --fg: #1d1d1f; --muted: #6b6b70; --border: #e6e6ea; --border2: #eee;
   --panel: #fff; --plot: #fff; --input: #fafafa; --input-hover: #f0f0f2; --tab-on: #fff;
   --bad: #b3261e; --good: #1e8e3e; --sel: #1d4ed8; --sel-bg: #eef2ff;
   --grid: #f0f0f3; --zero: #d0d0d6; --axis: #8a8a90; --cursor: #111;
   --map: #c8c8cc; --shadow: rgba(0,0,0,.08); --sector-none: #e6e6ea; --dot-bg: #fff;
   --s-purple: #7c3aed; --s-green: #047857; --s-yellow: #a16207; --s-bad: #b91c1c; --s-good: #047857;
 }}
 html.theme-grey {{
   --bg: #f2f2f4; --fg: #1d1d1f; --muted: #5c5c62; --border: #d8d8de; --border2: #e4e4e8;
   --panel: #fbfbfc; --plot: #f2f2f4; --input: #ececef; --input-hover: #e2e2e6; --tab-on: #fbfbfc;
   --bad: #a51d17; --good: #187a35; --sel: #1d4ed8; --sel-bg: #e6ecfd;
   --grid: #e6e6ea; --zero: #c4c4cc; --axis: #70707a; --cursor: #111;
   --map: #b8b8c0; --shadow: rgba(0,0,0,.10); --sector-none: #dcdce2; --dot-bg: #fbfbfc;
   --s-purple: #6d28d9; --s-green: #057a4d; --s-yellow: #8a5306; --s-bad: #b91c1c; --s-good: #047857;
 }}
 html.theme-dark {{
   --bg: #16171a; --fg: #e8e8ec; --muted: #a0a0aa; --border: #33343a; --border2: #2a2b30;
   --panel: #1f2024; --plot: #1f2024; --input: #26272c; --input-hover: #2f3037; --tab-on: #1f2024;
   --bad: #ff8a80; --good: #6dd58c; --sel: #7aa2ff; --sel-bg: #263149;
   --grid: #2c2d33; --zero: #4a4b53; --axis: #9a9aa4; --cursor: #e8e8ec;
   --map: #4a4b53; --shadow: rgba(0,0,0,.55); --sector-none: #33343a; --dot-bg: #1f2024;
   --s-purple: #a78bfa; --s-green: #34d399; --s-yellow: #fbbf24; --s-bad: #ff8a80; --s-good: #6dd58c;
 }}
 /* a browser's own link blue is nearly black on the dark page; a whole rule inside `:where` weighs
   nothing, so a link with a colour of its own (a tab, a button, a lap) keeps it */
:where(html.theme-dark a) {{ color: var(--sel); }}
:where(html.theme-dark a:visited) {{ color: #b7a4f5; }}
body {{ font: 15px/1.5 system-ui, sans-serif; margin: 2.5rem auto; max-width: 62rem;
         color: var(--fg); background: var(--bg); transition: background .15s; }}
 /* the three squares, top right on every page */
 .themes {{ position: fixed; top: .8rem; right: .9rem; display: flex; gap: .35rem; z-index: 50; }}
 .themes button {{ width: 1.1rem; height: 1.1rem; padding: 0; border-radius: 3px;
                   border: 1px solid var(--muted); cursor: pointer; }}
 .themes button.on {{ outline: 2px solid var(--sel); outline-offset: 1px; }}
 .themes button.t-white {{ background: #fff; }}
 .themes button.t-grey {{ background: #d9d9de; }}
 .themes button.t-dark {{ background: #16171a; }}{_MOTION_CSS}
 h1 {{ font-size: 1.35rem; margin-bottom: .2rem; }}
 /* G18: the mark before the title — one canvas, the height of the title, the page's own text
    colour, so white/grey/dark all work without this rule knowing about them. */
 .logomark {{ width: 1.35rem; height: 1.35rem; vertical-align: -.18rem; margin-right: .45rem;
              color: var(--fg); display: inline-block; }}
 /* G24 (driver, 2026-12-01): the wheel grows to ten times the mark around its hub, so it does not fit
    in the mark's own canvas. This is that second layer: a box of its own, transparent, with its centre
    on the mark's centre, so nothing in the header moves while the wheel grows. It takes no click and
    sits behind the page's own text (z-index: -1, above the page's background), so it covers no
    control; the script sizes and places it from the mark, and the numbers here are only what a page
    whose script never ran would show — an empty, transparent box. */
 .logogrow {{ position: fixed; left: 0; top: 0; width: 216px; height: 216px; display: block;
              pointer-events: none; z-index: -1; color: var(--fg); }}
 h2 {{ font-size: 1.05rem; margin: 0 0 .2rem; }}
 .muted {{ color: var(--muted); font-weight: 400; }}
 .session {{ border: 1px solid var(--border); border-radius: 8px; padding: .9rem 1.1rem;
             margin: 1rem 0; background: var(--panel); }}
 table {{ border-collapse: collapse; width: 100%; margin-top: .5rem; }}
 td, th {{ text-align: left; padding: .3rem .5rem; border-bottom: 1px solid var(--border2); }}
 tr.bad td {{ color: var(--bad); }}
 /* the road from a layout's finish to its start: not a lap, so neither good nor bad */
 tr.link td, .laprow.link {{ color: var(--muted); }}
 #live {{ font-size: .85rem; color: var(--muted); }}
 .rec {{ font-size: .72rem; text-transform: uppercase; letter-spacing: .04em; color: #fff;
        background: var(--good); border-radius: 999px; padding: .1rem .45rem; vertical-align: middle; }}
 button {{ font: inherit; font-size: .85rem; padding: .15rem .6rem; border: 1px solid var(--border);
          border-radius: 6px; background: var(--input); color: var(--fg); cursor: pointer; }}
 button:hover {{ background: var(--input-hover); }}
 /* LOCAL FIX L19 (rig 2026-12-02, G37): the greyed "no invalid laps here" button */
 button:disabled, button:disabled:hover {{ opacity: .5; cursor: default; background: var(--input); }}
 .status {{ color: var(--muted); }}
 /* G17: the Import button sits above the session cards, next to where Export writes the zips */
 .importbar {{ display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; font-size: .85rem;
               margin: .9rem 0 .2rem; }}
 /* a browser's own box is 20 letters wide, and cut the last letters of the hint at every window size */
 #importdriver {{ width: 17em; max-width: 100%; box-sizing: border-box; }}
 .dot {{ display: inline-block; width: .6rem; height: .6rem; border-radius: 50%; background: var(--map); margin-right: .35rem; }}
 /* G13: Hide invalid is a view filter — it only hides rows, the analysis never changes */
 body.hide-invalid tr.bad, body.hide-invalid .laprow.bad, body.hide-invalid .lapbox.bad,
 body.hide-invalid .sectorrow.bad {{ display: none; }}
 .hiddennote {{ display: none; }}
 body.hide-invalid .hiddennote {{ display: inline; }}
 .dot.on {{ background: var(--good); }}
 nav.tabs {{ display: flex; gap: .3rem; margin: 1.2rem 0 .6rem; border-bottom: 1px solid var(--border); }}
 nav.tabs a.tab {{ padding: .35rem .9rem; border: 1px solid var(--border); border-bottom: none;
                  border-radius: 8px 8px 0 0; color: var(--fg); text-decoration: none; background: var(--input); }}
 nav.tabs a.tab.on {{ background: var(--tab-on); font-weight: 600; }}
 nav.tabs a.sheetlink {{ margin-left: auto; padding: .35rem .5rem; white-space: nowrap; }}
 /* a phone: the four tabs fill the row, so the sheet's link stands above them instead of past the edge */
 @media (max-width: 600px) {{ nav.tabs {{ flex-wrap: wrap; }} nav.tabs a.tab {{ padding: .35rem .6rem; }}
   nav.tabs a.sheetlink {{ order: -1; flex: 1 0 100%; text-align: right; padding: 0 .2rem .2rem; }} }}
 .tabbody {{ max-width: 100%; }}
 .bars button.bar {{ background: none; border: none; padding: 0; cursor: pointer; font: inherit;
                     color: inherit; }}
 .lapstrip {{ display: flex; flex-direction: column; gap: .18rem; margin: .4rem 0 1rem;
              font-size: .78rem; }}
 .laprow {{ display: grid; grid-template-columns: 2.6rem 1fr 7rem 5rem 18rem; align-items: center;
            gap: .45rem; color: inherit; text-decoration: none; }}
 .laprow .lapbar {{ height: .7rem; border-radius: 3px; background: var(--sel); }}
 .lapbar-track {{ width: 100%; height: .7rem; }}
 .laprow.bad .lapbar {{ background: var(--map); }}
 .laprow.bad {{ color: var(--muted); }}
 .lapno {{ text-align: right; }}
 .laptime, .lapdelta {{ font-variant-numeric: tabular-nums; }}
 .dotrow .dot {{ width: auto; height: auto; background: var(--dot-bg); white-space: nowrap; }}
 .dotrow .dot.ref {{ background: var(--sel-bg); border-color: var(--sel); }}
 #readout, #lineinfo {{ font-size: .8rem; min-height: 1.2rem; }}
 #bothost {{ position: relative; }}
 .zoombar input[type=range] {{ width: 9rem; vertical-align: middle; }}
 .zoombox {{ position: absolute; border: 1px dashed var(--sel); background: var(--sel-bg);
             pointer-events: none; }}
 .grabbing {{ cursor: grabbing; }}
 /* G12 (driver 2026-11-30): clear of the curve where it can be, ~85 % opaque where it must overlap,
    and never a heavy blur that would hide the line anyway. */
 #tooltip {{ display: none; position: absolute; z-index: 20; background: var(--panel); opacity: .88;
             border: 1px solid var(--border); border-radius: 8px; padding: .3rem .5rem; font-size: .74rem;
             box-shadow: 0 2px 8px var(--shadow); pointer-events: none; max-width: 250px; }}
 #minimap {{ display: none; position: absolute; z-index: 20; background: var(--panel);
             border: 1px solid var(--border); border-radius: 8px; padding: .25rem;
             box-shadow: 0 2px 10px var(--shadow); pointer-events: none; }}
 /* G21 item 3: a pinned map takes the pointer, so moving over it moves the chart cursor; until the
    driver clicks, it stays out of the way exactly as before. */
 #minimap.pinned {{ pointer-events: auto; cursor: crosshair; }}
 svg .cursor-dot {{ pointer-events: none; }}
 .minimap-title {{ font-size: .72rem; color: var(--fg); margin: 0 0 .15rem .2rem; max-width: 190px; }}
 .minimap-svg {{ width: 190px; height: 130px; display: block; }}
 .legenditem.off {{ opacity: .35; text-decoration: line-through; }}
 button.dotzoom {{ font-size: .68rem; border: 1px solid var(--border); background: var(--input);
                    border-radius: 6px; padding: 0 .3rem; cursor: pointer; color: var(--fg); }}
 .legend {{ display: flex; flex-wrap: wrap; gap: .8rem; font-size: .8rem; margin: .3rem 0 .5rem; }}
 .legenditem {{ white-space: nowrap; }}
 .swatch {{ display: inline-block; width: .9rem; height: .5rem; border-radius: 2px;
            vertical-align: middle; margin-right: .25rem; }}
 .lapmax {{ margin-left: auto; }}
 #axisnames {{ position: relative; height: 2.3rem; margin: 0 0 .3rem; font-size: .68rem;
               color: var(--muted); }}
 #axisnames span {{ position: absolute; transform: translateX(-50%); white-space: nowrap; }}
 /* rig L11 (driver 2026-11-30): corner names stand vertical like the bar-chart labels, cut with … */
 #axisnames.vertical {{ height: 6.4rem; }}
 #axisnames span.cn {{ top: 1rem; writing-mode: vertical-rl; transform: translateX(-50%) rotate(180deg);
                       max-height: 5.2rem; overflow: hidden; text-overflow: ellipsis; color: var(--fg);
                       line-height: 1; cursor: default; }}
 .sectorgrid {{ display: flex; flex-direction: column; gap: .12rem; margin: .4rem 0 1rem;
                font-size: .7rem; }}
 .sectorrow {{ display: grid; grid-template-columns: 2.6rem 1fr; align-items: center; gap: .4rem; }}
 .sectors {{ display: grid; gap: 1px; }}
 .sector {{ height: .9rem; border-radius: 1px; }}
 .lapbox-list {{ display: flex; flex-wrap: wrap; gap: .6rem; margin: .4rem 0 .8rem; font-size: .85rem; }}
 .friendref {{ margin: .1rem 0 .7rem; font-size: .85rem; }}
 .friendref select {{ max-width: 100%; }}
 .friendref .friendnote {{ margin: .25rem 0 0; font-size: .8rem; }}
 .zoombar {{ display: flex; gap: .4rem; align-items: center; flex-wrap: wrap; font-size: .8rem; }}
 /* the picture under the line: the download or show/dim controls above the map, and the source's
    attribution drawn on the picture itself */
 .satbar {{ display: flex; gap: .55rem; align-items: center; flex-wrap: wrap; font-size: .8rem;
            margin: .35rem 0 .1rem; }}
 .satbar input[type=range] {{ width: 7rem; vertical-align: middle; }}
 .satbar .satnote {{ flex: 1 1 16rem; min-width: 12rem; font-size: .76rem; }}
 .satbar .satproblem {{ flex: 1 1 100%; color: var(--bad); font-size: .78rem; }}
 .satbar .satchoices {{ display: flex; flex-wrap: wrap; align-items: center; gap: .25rem; margin: 0; }}
 .satbar .satchoice, .satbar .satdownload {{ font: inherit; font-size: .78rem; padding: .15rem .5rem;
         border: 1px solid var(--border); border-radius: 6px; background: var(--input, var(--panel));
         color: var(--fg); cursor: pointer; }}
 .satbar .satchoice[aria-pressed=true] {{ font-weight: 700; outline: 2px solid var(--sel);
         outline-offset: 1px; }}
 .satbar button:focus-visible, .satbar input:focus-visible {{ outline: 2px solid var(--sel);
         outline-offset: 2px; }}
 .satattribution, .satpicture {{ pointer-events: none; }}
 .chart-box {{ margin: .15rem 0 .5rem; }}
 .chart-title {{ font-size: .78rem; color: var(--muted); }}
 svg.chart {{ width: 100%; height: 92px; display: block; }}
 .bars {{ display: flex; align-items: flex-end; gap: .25rem; overflow-x: auto; }}
 .bar {{ display: flex; flex-direction: column; align-items: center; justify-content: flex-end;
         min-width: 2.2rem; font-size: .62rem; color: var(--muted); }}
 .bar-body {{ width: 1.1rem; border-radius: 2px 2px 0 0; }}
 .bar-value {{ white-space: nowrap; }}
 .bar-label {{ writing-mode: vertical-rl; transform: rotate(180deg); height: 4.6rem; text-align: right;
               overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding-top: .1rem; }}
 .dotrow {{ display: flex; gap: .4rem; align-items: center; font-size: .78rem; margin: .1rem 0; }}
 .dotlabel {{ min-width: 9rem; }}
 .dot {{ border: 1px solid var(--border); border-radius: 6px; padding: 0 .35rem; }}
 /* a drawing lies on `--plot`: on the light grey page that is the page's own grey, not the card's white */
 svg.trackmap, svg.grip {{ width: 100%; border: 1px solid var(--border); border-radius: 8px;
                           background: var(--plot); }}
 /* G21 item 13: the note that says the server is working. Small, at the foot of the page, and
    pointer-events: none, so it can never be in the way of anything the driver wants to click. */
 .waiting {{ position: fixed; left: 50%; bottom: 1rem; transform: translateX(-50%); z-index: 60;
             display: flex; align-items: center; gap: .45rem; padding: .3rem .7rem;
             font-size: .8rem; color: var(--fg); background: var(--panel); pointer-events: none;
             border: 1px solid var(--border); border-radius: 999px; box-shadow: 0 2px 10px var(--shadow); }}
 .waiting[hidden] {{ display: none; }}
 .waitwheel {{ display: block; color: var(--fg); }}
 /* the fade is one short run, never a loop, and only under motion=full (the script adds .in) */
 .waiting.in {{ animation: waitnote .18s ease-out 1; }}
 @keyframes waitnote {{ from {{ opacity: 0; }} to {{ opacity: 1; }} }}
 @media (prefers-reduced-motion: reduce) {{ .waiting.in {{ animation: none; }} }}
 /* v0.3.32: the one line and the one mark that say a drive's answers are being rebuilt. Small,
    muted, and gone on the next visit (the sweep has replaced them) — never a claim about anything
    the page cannot know. */
 .upd {{ font-size: .72rem; text-transform: uppercase; letter-spacing: .04em; color: var(--muted);
        border: 1px solid var(--border); border-radius: 999px; padding: .05rem .4rem;
        vertical-align: middle; }}
 .updnote {{ margin: .1rem 0 .5rem; font-size: .82rem; }}
 /* G21 item 10: the live map, bottom right, clear of the left edge (the motion control) and of the
    theme squares (top right). It is absent until a native session has a position, and it never takes
    a click. Narrow windows drop it: the numbers matter more than the picture. */
 .livemap {{ position: fixed; right: .9rem; bottom: .9rem; z-index: 40; width: 176px; padding: .2rem;
             background: var(--panel); border: 1px solid var(--border); border-radius: 8px;
             box-shadow: 0 2px 10px var(--shadow); pointer-events: none; }}
 .livemap[hidden] {{ display: none; }}
 .livemap-title {{ font-size: .68rem; color: var(--muted); margin: 0 0 .1rem .2rem; }}
 .livemap-svg {{ width: 168px; height: 112px; display: block; }}
 @media (max-width: 640px) {{ .livemap {{ display: none; }} }}
 /* v0.4.10 driver profiles: the switch under the title. Plain forms, wraps at 375 px, and the
    current profile says "current" in words as well as its style. */
 .profilebar {{ display: flex; flex-wrap: wrap; align-items: center; gap: .3rem .45rem;
               margin: .35rem 0 .5rem; font-size: .8rem; max-width: 100%; }}
 .profilebar .profileform {{ display: inline; margin: 0; }}
 .profilebar button {{ font-size: .8rem; padding: .05rem .45rem; }}
 .profilecurrent {{ border: 1px solid var(--sel); background: var(--sel-bg); border-radius: 6px;
                    padding: .05rem .45rem; font-weight: 600; }}
 .profileproblem {{ color: var(--bad); font-size: .8rem; margin: .2rem 0; }}
 .profilebar .profileproblem {{ flex: 1 1 100%; margin: 0; }}
 .profilebar a.profilemanage {{ margin-left: auto; }}
 @media (max-width: 600px) {{ .profilebar a.profilemanage {{ margin-left: 0; }} }}
 .profilespage .profileform {{ display: inline; margin: 0 0 0 .3rem; }}
 .profilespage table {{ max-width: 100%; }}
 .profilespage td, .profilespage th {{ vertical-align: middle; }}
 @media (max-width: 600px) {{ .profilespage table {{ display: block; overflow-x: auto; }} }}
</style></head><body>
<canvas class="logogrow" id="logogrow" aria-hidden="true"></canvas>
<div class="themes" role="group" aria-label="colour mode">
<button class="t-white" data-theme="white" title="white — as it has always been"></button>
<button class="t-grey" data-theme="grey" title="light grey"></button>
<button class="t-dark" data-theme="dark" title="dark"></button>
</div>{_motion_control()}
<h1><a href="/" style="color:inherit;text-decoration:none">{_logo_html()}Sim Coach</a> <span class="muted">v{APP_VERSION}</span></h1>
{_profile_bar()}
<p id="live"><span class="dot" id="dot"></span><span id="livetext">checking…</span>
<button id="endsession" title="close this recording; the next one starts when the car moves on or the session changes">End session</button><span id="endresult" class="muted"></span>
{hide_button}<span id="hiddennote" class="muted hiddennote">{hide_note}</span></p>
{body}
<p class="muted" style="margin-top:2rem">contract {CONTRACT_VERSION} · lap files v{FORMAT_VERSION} · <a href="/diagnostics">Problem report</a> · <a href="/profiles">Driver profiles</a>{_second_screen_chrome()}</p>
{_wait_html()}
{_MOTION_SCRIPT}<script>{script}</script>
<script>{_logo_js()}</script>
{_ASK_SCRIPT}
{_WAIT_SCRIPT}
<script>{_prefetch_script()}</script>
<script>{_second_screen_script()}</script>
</body></html>"""


def _prefetch_script() -> str:
    """The hover-prefetch script of every page (v0.3.32) — `core.serve_tabs.prefetch_script`.

    Imported where it is used: the frame renders without `/core.serve_tabs` (a build without the
    tabs), and a page that cannot prefetch is a page exactly as it was.
    """
    try:
        from core import serve_tabs

        return serve_tabs.prefetch_script()
    except Exception:
        return ""


def _target_control(identity: dict[str, Any] | None = None, *, error: str = "") -> str:
    """The target lap time for this car, track and layout: the page's own form, no script.

    The driver sets one lap time per car + track + layout in `target-times.json` (the app's state
    root, never a drive's `session.json`), can clear it and can switch the whole thing off. The
    three name boxes are filled from the drive the page is showing — the live one, or the newest of
    this run — so the usual case is one number and **Save**. A plain form, like the overlay's
    control beside it, so it works with the page's scripts switched off.
    """
    from html import escape

    settings, problem = target_time.read_with_problem()
    where = {key: str((identity or {}).get(key) or "").strip() for key in ("car", "track", "layout")}
    if not all(where.values()) and len(settings["targets"]) == 1:
        # no drive loaded to name the car, track and layout: the one saved target is the one the
        # driver is looking at, so the form opens on it instead of making them type it again
        only = settings["targets"][0]
        where = {key: str(only.get(key) or "") for key in ("car", "track", "layout")}
    complete = all(where.values())
    entry = target_time.find(settings, where) if complete else None
    shown = target_time.format_time(entry["time_s"]) if entry is not None else ""
    enabled = bool(settings.get("enabled", True))
    if error:
        summary = f"Target lap time — {error}"
    elif entry is not None and enabled:
        summary = f"Target lap time: {shown} — shown on the second screen and the overlay"
    elif entry is not None:
        summary = f"Target lap time: {shown} — switched off"
    elif complete:
        summary = (f"Target lap time: none set for {where['car']} · {where['track']} · "
                   f"{where['layout']}")
    else:
        summary = "Target lap time: none set"
    checked = " checked" if enabled else ""
    rows: list[str] = []
    for item in settings["targets"]:
        item_where = {key: str(item.get(key) or "") for key in ("car", "track", "layout")}
        hidden = "".join(f'<input type="hidden" name="{key}" value="{escape(item_where[key])}">'
                         for key in ("car", "track", "layout"))
        rows.append(
            f'<li>{escape(item_where["car"])} · {escape(item_where["track"])} · '
            f'{escape(item_where["layout"])}: {escape(target_time.format_time(item["time_s"]))}'
            f' <form method="post" action="/api/target/settings" style="display:inline">'
            f'{hidden}<input type="hidden" name="action" value="clear">'
            f'<button type="submit" title="remove this target">Clear</button></form></li>')
    saved = ('<p class="muted">Saved targets:</p><ul class="muted">' + "".join(rows) + "</ul>"
             if rows else "")
    trouble = "".join(f'<p class="muted"><b>{escape(sentence)}</b></p>'
                      for sentence in (error, problem) if sentence)
    opened = " open" if error else ""
    return (
        f'<details class="targetchoice"{opened}><summary>{escape(summary)}</summary>{trouble}'
        '<form method="post" action="/api/target/settings">'
        f'<p><label>car <input name="car" value="{escape(where["car"])}" required></label> '
        f'<label>track <input name="track" value="{escape(where["track"])}" required></label> '
        f'<label>layout <input name="layout" value="{escape(where["layout"])}" required></label></p>'
        f'<p><label>target lap time <input name="time" value="{escape(shown)}" '
        'placeholder="7:28.000" inputmode="decimal"></label> '
        '<label><input type="hidden" name="enabled" value="0">'
        f'<input type="checkbox" name="enabled" value="1"{checked}> '
        'show the target and the gap</label></p>'
        '<p><button type="submit" name="action" value="save">Save</button> '
        '<span class="muted">minutes:seconds, for example 7:28.000. The three boxes name the car, '
        'track and layout as the game spells them; they are filled in while a drive is loaded.</span></p>'
        f'</form>{saved}'
        '<p class="muted">The overlay and the second screen show the target and the gap to it. On the '
        'second screen they can be switched off under <b>What to show</b>.</p>'
        '</details>'
    )


def _overlay_control() -> str:
    """The one control on this page for the overlay: which completed lap its gap is measured against.

    The driver asked for the choice, and this is the page they have open: the overlay itself is a
    SimHub dashboard and cannot ask a question. A plain form, no script — it posts to
    `POST /api/overlay/settings`, which saves the answer and sends the browser back here, so the
    control works with the page's scripts switched off entirely.

    `allow_invalid` is a checkbox and **off by default**: a lap the game invalidated was cut, crashed
    or left the track, and its ghost traces a line the driver should not follow. The sentence beside
    the box says what turning it on does, and the overlay marks such a reference as invalid.
    """
    from html import escape

    settings = overlay_feed.read_settings()
    kind = str(settings.get("reference") or overlay_feed.DEFAULT_REFERENCE)
    options = "".join(
        f'<option value="{escape(value)}"{" selected" if value == kind else ""}>'
        f'{escape(says)}</option>'
        for value, says in overlay_feed.REFERENCE_CHOICES)
    checked = " checked" if settings.get("allow_invalid") else ""
    return (
        '<details class="overlaychoice"><summary>Overlay: which lap the gap is measured '
        'against</summary>'
        '<form method="post" action="/api/overlay/settings">'
        f'<p><label>compare with <select name="reference">{options}</select></label></p>'
        '<p><label><input type="checkbox" name="allow_invalid" value="1"'
        f'{checked}> let the reference be the quickest complete lap even when the game called it '
        'invalid</label></p>'
        '<p><button type="submit">Save</button> '
        '<span class="muted">The overlay follows this on its next refresh; a lap the game called '
        'invalid is marked as invalid on the overlay. A friend\'s lap is chosen on a drive\'s '
        'Graphs or Lines tab for that car and track.</span></p>'
        '</form></details>'
    )


def _cue_control() -> str:
    """The voice while driving: one button for on and off, one to hear it, and the details in a box.

    Off by default. Each button is a plain form that works at once, so there is no tick that only counts
    after a second press. Volume, speed and the ticks are one form that saves itself when it is changed; the
    button that lets you hear the voice sends the same form, so what you hear is what is set.
    Everything posts to this PC's own pages and is kept in `spoken-cues.json`; the voice is the one
    Windows already has (`System.Speech`). What is wrong is said beside the button, never only inside
    the box.

    A hidden `0` before each checkbox tells an unticked box from one that is not in the form.
    """
    from html import escape

    settings, problem = spoken_cues.read_with_problem()
    engine = spoken_cues.status()
    enabled = bool(settings.get("enabled"))
    ticked = [label for key, label, _ in spoken_cues.CUES if settings.get(key)]

    def flag(name: str, text: str, checked: bool) -> str:
        return (f'<label><input type="hidden" name="{escape(name)}" value="0">'
                f'<input type="checkbox" name="{escape(name)}" value="1"'
                f'{" checked" if checked else ""}> {escape(text)}</label>')

    lines: list[str] = []
    if problem:
        lines.append(f'<p class="muted"><b>{escape(problem)}</b></p>')
    trouble = str(engine.get("last_exception") or engine.get("last_error") or "") if enabled else ""
    if trouble:
        lines.append(f'<p class="muted"><b>The voice is not working: {escape(trouble)}</b></p>')
    tried = spoken_cues.last_try()
    if tried:
        lines.append(f'<p class="muted" role="status"><b>{escape(tried)}</b></p>')
    if enabled:
        if not ticked:
            lines.append('<p class="muted"><b>Nothing is ticked below, so it will say nothing.</b></p>')
        if engine.get("other_window"):
            lines.append('<p class="muted">The other Sim Coach window speaks.</p>')
        last, reason = str(engine.get("last_text") or ""), str(engine.get("last_reason") or "")
        if last:
            lines.append(f'<p class="muted">Last said: &ldquo;{escape(last)}&rdquo;</p>')
        if reason and int(engine.get("dropped") or 0):
            lines.append(f'<p class="muted">Last one not said: {escape(reason)}</p>')
    note = str(engine.get("voice") or "")
    if note and note != trouble:
        lines.append(f'<p class="muted">{escape(note)}</p>')
    cues = "".join(
        "<p>" + flag(key, f"{label} — {says}", bool(settings.get(key))) + "</p>"
        for key, label, says in spoken_cues.CUES)
    return (
        '<section class="cuevoice" id="voice" aria-label="Voice while driving">'
        f'<p>Voice while driving: <b>{"ON" if enabled else "off"}</b> '
        '<form method="post" action="/api/cues/settings" style="display:inline">'
        f'<input type="hidden" name="enabled" value="{0 if enabled else 1}">'
        f'<button type="submit">{"Turn the voice off" if enabled else "Turn the voice on"}</button></form> '
        '</p><form method="post" action="/api/cues/settings" id="voiceform">'
        '<p><label>volume <input type="range" name="volume" min="0" max="100" step="5" '
        f'value="{int(settings["volume"])}"></label> <output>{int(settings["volume"])}</output> '
        '<label>speed <input type="range" name="rate" min="-10" max="10" step="1" '
        f'value="{int(settings["rate"])}"></label> <output>{int(settings["rate"])}</output> '
        '<button type="submit" formaction="/api/cues/try">Hear the voice now</button></p>'
        '<p class="muted">After each valid lap a voice says your lap time and how far it is from your best, and '
        '&ldquo;Out of the pits&rdquo; when you drive on.</p>' + "".join(lines) +
        '<details class="cuechoice"><summary>What the voice says, and when</summary>'
        + cues +
        '<p><noscript><button type="submit">Save</button> </noscript><span class="muted">The voice starts in a quiet moment: not '
        'while you brake or turn hard, not while the game is paused and not in the pits. When no such moment '
        'comes within 4 seconds it says nothing, and it stops when you brake or turn hard. It is the voice '
        'Windows has, offline, through the sound device Windows uses.</span></p>'
        '</details><p class="muted" id="voicesaved" role="status"></p></form></section>'
    )


def _import_control() -> str:
    """G17: the Import button — pick a session zip made by Export and it joins History.

    One button for the page, not one per session block: an import belongs to no session yet. It is
    the first thing on `/` and on History, immediately above the cards whose Export buttons write the
    zips it reads. The file picker is the browser's own `<input type=file>`, opened by the button and
    hidden — the script never draws a native dialog (L10, G9a).

    Beside it, the driver's name: recorded beside the imported drive (`core.driver`), so a
    friend's quicker lap stays theirs and out of the owner's all-time best. Empty is the owner's own
    drive — or, for a drive shared with the name already on it, the name it carries.
    """
    return (
        '<p class="importbar"><label class="muted" for="importdriver">driver</label> '
        '<input id="importdriver" type="text" maxlength="60" autocomplete="off" '
        'placeholder="leave empty for your own drive" '
        'title="whose drive this is; a name keeps another driver&rsquo;s laps out of your '
        'all-time best"> '
        '<button id="importsession" class="import" '
        'title="add a session zip made by Export, or one somebody shared with you">Import '
        'session…</button><input type="file" id="importfile" accept=".zip,application/zip" hidden>'
        '<span id="importmsg" class="status"></span></p>'
    )


def _live_laps(session_id: str | None) -> int:
    """How many laps the page is about to show for the live session (the refresh trigger's baseline)."""
    if not session_id:
        return 0
    try:
        detail = read_json(SESSIONS_DIR / session_id / "session.json")
    except (OSError, json.JSONDecodeError):
        return 0
    return len(detail.get("laps", []))


def newest_lap_took_the_best(entry: dict) -> bool:
    """Did the last timed lap of this drive take its best? (G21 items 8 and 12)

    The run page reloads 600 ms after every lap, so this is the question that says "the record was
    set *now*": the newest timed lap is quicker than every other timed lap of the same drive, strictly.
    A repeat of the best time is not a new best, a first timed lap has nothing to beat (and is not
    one), and an out-lap or an invalid lap is never compared.
    """
    laps = [lap for lap in (entry.get("lap_details") or [])
            if lap.get("time_s") is not None and lap.get("valid") and lap.get("type") == "timed"]
    if not laps:
        return False
    newest = max(laps, key=lambda lap: int(lap.get("number") or 0))
    others = [float(lap["time_s"]) for lap in laps if lap.get("number") != newest.get("number")]
    return bool(others) and all(float(newest["time_s"]) < other for other in others)


def _answered(folders: list[Path], already: set[str]) -> list[dict]:
    """The summaries this install has already stored, for folders a page is not reading itself.

    `core.session.stored_answer` is a lookup in `core.verdicts`' store — the one small JSON per
    folder that the start-up sweep fills — and never a lean read of a recording. That is what makes
    it usable on `/`: G15's page may not open a folder it does not show (17 folders was 37 s on the
    rig, on the page that reloads after every lap).

    A folder nothing has answered yet is simply absent, and a session that cannot be answered is not
    compared: a badge that arrives one reload late is the failure this page can afford, a badge for a
    lap that did not beat anything is not.
    """
    out: list[dict] = []
    for folder in folders:
        if folder.name in already:
            continue
        try:
            entry = stored_answer(folder)
        except Exception:                  # one unreadable answer never costs the page (rig D1)
            entry = None
        if entry:
            # LOCAL FIX L17 (rig 2026-12-01): a stored answer carries no `session_id`, `track`, `layout`
            # or `car`, so `new_best_ids` raised KeyError 'session_id' (the main page answered 500
            # right after a lap took the drive's best) and, before that, compared the lap with every
            # track at once. Fill them from the folder name and its small session.json; a folder whose
            # track or car stays unknown is not compared.
            entry = dict(entry)
            entry.setdefault("session_id", folder.name)
            if not (entry.get("track") and entry.get("car")):
                try:
                    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
                except Exception:
                    meta = {}
                for key in ("track", "layout", "car"):
                    if not entry.get(key):
                        entry[key] = meta.get(key)
            if entry.get("track") and entry.get("car"):
                out.append(entry)
    return out


@app.get("/", response_class=HTMLResponse)
def index(target_error: str = "") -> str:
    """Rig fix L6: the drive(s) of *this run*, newest first, the live one marked.

    **Stored answers only** (v0.3.32): this is the page `start.bat` opens, in the process that
    records, so it asks `core.session.stored_only` — a drive whose answer the sweep is still building
    is listed from its stored answer or its claims and marked, never built here (`core.serve.history`
    carries the whole reason, and the rig's 37 s run page was this page's own fault).

    A run is one launch of the app. What belongs to it is a fact only the recorder service has, so it
    is asked rather than guessed from a folder's mtime; older sessions are one click away in
    `History` instead of pushing the drive being recorded off the top of the page.

    G15: this page summarises **only the folders it shows**. It used to ask `core.session.summary()`
    for every folder on disk — which is a lean read of every recording until each one has been read
    once — and `start.bat` opens the browser on exactly this page: 37 s on the rig, in the process
    that records, every time the run page reloaded after a lap. The count of sessions on disk comes
    from the directory listing, which costs one `stat` per folder.
    """
    with stored_only("the run page"):
        return _index_page(target_error)


def _index_page(target_error: str = "") -> str:
    """The run page's body — `index` inside `stored_only` (v0.3.32)."""
    state = service_state()
    run = [str(name) for name in (state.get("run_sessions") or [])]
    live_id = state.get("session_id") if state.get("recording") else None
    folders = list_session_folders(SESSIONS_DIR)
    profile_filter = profiles_mod.active_filter()
    profile_key = profile_filter or ""
    by_name = {folder.name: folder for folder in folders}
    wanted = [by_name[name] for name in reversed(run) if name in by_name]   # newest first
    by_id = {entry["session_id"]: entry for entry in _entries(wanted)}
    mine = [by_id[name] for name in reversed(run)
            if name in by_id and (profile_filter is None
                                  or str(by_id[name].get("driver") or "") == profile_filter)]
    # G21 items 8 and 12: the run page says when the drive being recorded has just taken a record.
    # It is the page the driver is on, and the reload after the lap is the moment — the badge is also
    # the mark's cue for its burst. Two conditions, both of them the driver's words: the newest lap
    # took this drive's best, and the drive beats every strictly earlier comparable one (`new_best_ids`,
    # against this run's drives and the answers already stored for older folders — `_answered`).
    just_set: dict[str, tuple[str, ...]] = {}
    live_entry = by_id.get(live_id or "")
    if live_entry is not None and newest_lap_took_the_best(live_entry):
        beaten = new_best_ids(_answered(folders, set(by_id)) + mine)
        if str(live_id) in beaten:
            just_set = {str(live_id): beaten[str(live_id)]}
    # G13: the block builder also says how many invalid rows it drew, for the "Hide invalid" button
    blocks, invalid_rows, _updating = _session_blocks(mine, live_id=live_id, new_best=just_set)
    body = _import_control() + blocks
    if not mine:
        recording = by_id.get(live_id or "")
        if recording is not None:                # only a profile's filter can hide the live drive
            whose = profiles_mod.label(str(recording.get("driver") or ""))
            body += (f'<p class="empty">A drive of {html.escape(whose)} is being recorded. Switch the '
                     'profile above to see it.</p>')
        elif profile_key:
            body += (f'<p class="empty">No drive yet in this run for '
                     f'{html.escape(profile_key)}. Start AMS2 and drive — recording begins on its '
                     f'own and carries this profile. <a href="/history">Older sessions are in '
                     f'History.</a></p>')
        else:
            body += ('<p class="empty">No drive yet in this run. Start AMS2 and drive — recording '
                     'begins on its own. <a href="/history">Older sessions are in History.</a></p>')
    else:
        body += f'\n<p class="muted"><a href="/history">History — {len(folders)} session(s) on disk</a></p>'
    body += '\n<p class="muted"><a href="/career">Career</a> · <a href="/leaderboard">Leaderboard and badges</a> · <a href="/backup">Back up and restore</a></p>'
    identity = {key: state.get(key) for key in ("car", "track", "layout")}
    if not all(identity.values()):
        for entry in mine:
            found = {key: entry.get(key) for key in ("car", "track", "layout")}
            if all(found.values()):
                identity = found
                break
    body += _cue_control()
    body += _target_control(identity, error=target_error)
    body += _overlay_control()
    if just_set:
        body += _new_best_glow()      # the page that carries the badge carries its look and its glow
    return _page(body, _script(live_id or "", _live_laps(live_id), main=True),
                 hidden=invalid_rows)


def _fmt_s(value) -> str:
    return "—" if value is None else f"{float(value):.3f}"


def _fmt_delta(value) -> str:
    if value is None:
        return "—"
    return f"{float(value):+.3f}"


def hidden_lap_numbers(report: dict) -> tuple[int, ...]:
    """G13: **the laps "Hide invalid" hides, one answer for the button, the note and every table.**

    A lap is hidden when it is not valid, or when its file could not be read (the Report prints those
    rows as `unreadable`). Nothing else is: a clean drive's out- and in-laps are valid and stay, so the
    filter is about mistakes, not about incomplete laps — which is why the count is not the number of
    `bad` rows on the page (the Session tab's strip marks an out-lap `bad` too, and on a filtered page
    the rows are already gone).

    Measured on the development recordings: the native Imola session hides 1, 2, 6, 7 (4 laps,
    exactly the number FIX-LIST G13 names), the 28-lap Monza session 17, and the old 1604 SimHub
    folder the three unreadable files 11, 13, 14.

    A recorded lap with **no trace at all** is a row of `report["missing"]`, and it is counted when its
    answer says it is **not valid** (G53, rig 2026-12-03 §2 A). On a copy the record answers, History
    states those laps' validity from the native recording — the 1604 window's laps 1, 2, 5, 6, 7 and 8
    are laps the game threw away — and a button called "Hide invalid" that left them on the page while
    History called them invalid is the same two answers for one lap this release is about. Only validity
    counts here: a valid lap whose file the reader could not open is not an invalid lap, and hiding it
    would take a clean lap off the page.
    """
    numbers: list[int] = []
    for lap in report.get("laps") or []:
        number = lap.get("number")
        if number is None or (not is_invalid_lap(lap) and lap.get("readable", True)):
            continue
        if number not in numbers:
            numbers.append(number)
    for lap in report.get("missing") or []:
        number, valid = lap.get("number"), not is_invalid_lap(lap)
        if number is not None and not valid and number not in numbers:
            numbers.append(number)
    for failure in report.get("unreadable") or []:
        number = failure.get("number")
        if number is not None and number not in numbers:
            numbers.append(number)
    return tuple(numbers)


def _report_file_link(report: dict, lap_number: int | None) -> str:
    """One click to save this Report as one self-contained HTML file (`core.report_file`).

    The link carries the lap the page is showing when the driver picked one (`?lap=N`); without a
    lap the file's own default is the Report's own default (the slowest valid timed lap). It is a
    plain link to `GET /session/{id}/report.html`: the answer says it is a file, so the browser saves
    it, and nothing leaves the PC. The link has no `download` word of its own: with it the browser
    stays on the page and shows nothing when the answer is a sentence (a drive still being recorded).
    """
    session_id = str(report.get("session_id") or "")
    if not session_id:
        return ""
    href = f"/session/{session_id}/report.html"
    if lap_number is not None:
        href += f"?lap={int(lap_number)}"
    return (f'<p class="muted"><a href="{html.escape(href, quote=True)}">Save this report '
            f'as one file</a> — one HTML file that opens on any phone or computer, offline.</p>')


def _report_body(report: dict, lap_number: int | None, hide_invalid: bool = False, *,
                 pb: Any = None, vs: str = "drive", folder: Path | None = None,
                 tips: bool = True, corner: str | None = None, tips_query: str = "") -> str:
    """The session page: the laps, then where the time went on one of them (CONTRACT §7).

    G13: `hide_invalid` filters the **table** only — the analysis (best lap, reference, deltas,
    repeats) is computed from every lap exactly as before, because a crash lap is training material
    and only its row is hidden.

    G21 items 5 and 6: the markup below is the Report as it has always been. The one thing this
    release adds is the entrance script at the foot of the body (`_report_motion`), never a line in the
    frame — the Report is pinned byte for byte, and it stays that page. With the switch on `calm` or
    `off`, or with the OS asking for reduced motion, that script asks and is told no, and what the
    driver has in front of them is the page complete, at once, with the same numbers.
    """
    return _report_html(report, lap_number, hide_invalid, pb=pb, vs=vs, folder=folder,
                        tips=tips, corner=corner, tips_query=tips_query) + _report_motion()


def _report_html(report: dict, lap_number: int | None, hide_invalid: bool = False, *,
                 pb: Any = None, vs: str = "drive", folder: Path | None = None,
                 tips: bool = True, corner: str | None = None, tips_query: str = "") -> str:
    """The Report's own markup, exactly as v0.3.12 printed it — `_report_body` adds only the script."""
    laps = report.get("laps") or []
    # G16a: the laps the analysis could not open are rows too (`missing`, additive), so the table
    # states what every recorded lap is — for the old SimHub folder that is 14 rows, not 5.
    # G13: the count stays the session's own number (`hidden_lap_numbers`), one answer for the
    # button, the note and every table — never a count of the rows that happen to be left.
    missing = report.get("missing") or []
    rows_in = list(laps) + list(missing)
    hide = set(hidden_lap_numbers(report))
    shown = rows_in
    hidden_count = 0
    if hide_invalid:
        shown = [lap for lap in rows_in if lap.get("number") not in hide]
        hidden_count = len(hide)      # G13: the session's own number, not a count of what is left
    reference = report.get("reference_lap")
    # LOCAL FIX L87 (security review 2026-12-12, finding 2): the car, the game and the notes carry the
    # drive's own session.json text (a note can quote the track's name), so they are escaped
    parts = [
        f"<p class=\"muted\">{html.escape(str(report.get('date_utc') or ''))} · "
        f"{html.escape(str(report.get('car') or '?'))} · "
        f"{html.escape(str(report.get('game') or '?'))} · reference lap "
        f"{html.escape(str(reference)) if reference is not None else '—'}"
        f" · <a href='/'>&larr; this run</a></p>"
    ]
    save_link = _report_file_link(report, lap_number)
    if save_link:
        parts.append(save_link)
    stream = report.get("stream") or {}
    notes = list(report.get("notes") or [])
    if stream.get("damaged") and stream.get("sentence"):
        # LOCAL FIX L89: the damaged stream has its own paragraph below; it is not said twice
        notes = [note for note in notes if not str(note).startswith(str(stream["sentence"]))]
    if notes:
        parts.append("<p class=\"muted\">" + "<br>".join(html.escape(str(note)) for note in notes)
                     + "</p>")
    # G20: `damaged` already excludes a stream whose recorder is still writing it
    # (`core.csvio.RawStream.pending`), so a session that is being recorded shows no note here.
    if stream.get("damaged"):
        # rig F1: the page says the recording is damaged, and which count is the truth, instead of
        # quietly analysing the part of the drive that happens to be decodable
        parts.append(
            f"<p class=\"muted\"><b>{stream.get('sentence') or ''}</b> — {stream.get('detail') or ''}. "
            f"The {len(laps)} lap(s) here come from the recorded lap list.</p>")

    # the drive's main mistakes in plain words (CONTRACT §8) — the top three tips from its
    # stored findings, each with the laps it rests on, and one sentence for a corner the driver
    # picked (`?corner=`). The switch is `?tips=0`: the panel is new on the page, so it can be
    # turned off. A drive whose findings clear no bar draws no panel at all (CONTRACT §13 D3).
    toggle = "?tab=report" + (("&" + tips_query) if tips_query else "")
    toggle += "&tips=1" if not tips else "&tips=0"
    tips_html = _tips_section(report, corner=corner, tips=bool(tips), toggle_href=toggle)
    if tips_html:
        parts.append(tips_html)

    # G33 (d): the gap to the all-time best, beside the gap to this drive's own best. `pb` is a
    # `laps.pb.PersonalBest` or None; the numbers are `analysis.pbcompare`'s, on the same clock as
    # "vs best" (the PB's own drive reads the same number in both columns, to the millisecond).
    gaps: dict[int, dict] = {}
    if pb is not None:
        try:
            from analysis.pbcompare import pb_gaps
            gaps = pb_gaps(report, pb, folder=folder)
        except Exception:                  # a page never dies for a second number (§13 D1)
            gaps = {}
    rows = []
    for lap in shown:
        number = lap.get("number")
        readable = lap.get("readable", True)
        # a lap no trace reaches is grey whatever the recording claims: there is nothing to compare
        css = row_class(lap) if readable and not lap.get("missing") else " class=bad"
        # G25: the ★ marks the lap to chase, and only a valid timed lap is one — the reference can
        # be an out-lap of the pits while it is the only lap there is (`best_lap_number`)
        # G21 item 4: the ★ is wrapped so the shared stylesheet can glint it once — the class and
        # nothing else. The glyph, the space before it and its place beside the lap number are the
        # ones that were there before, and under `calm`, `off` or reduced motion no rule touches it.
        star = (' <span class="glint">★</span>'
                if lap.get("number") == report.get("best_lap") else "")
        # the lap number is a link back to this page with `?lap=N`: item 2 asks for the slowest valid
        # timed lap as the default *and* "a link to choose another", and a relative query keeps the
        # session id in the path
        # a lap no trace reaches has no analysis to open, so it is never a link (G16a)
        label = (f"<a href='?lap={number}'>{number}</a>{star}"
                 if readable and not lap.get("missing") else f"{number}{star}")
        # LOCAL FIX L87: the lap's type and its reason are session.json text: escaped, as History does
        rows.append((number, f"<tr{css}><td>{label}</td><td>{_text(lap.get('type'))}</td>"
                            f"<td>{_lap_time_cell(lap)}</td>"
                            f"<td>{_fmt_delta(lap.get('delta_s'))}</td>"
                            f"<td>{_pb_gap_cell(gaps.get(number))}</td>"
                            f"<td>{_text(_validity_cell(lap))}</td>"
                            f"<td>{_happened_cell(report, lap)}</td></tr>"))
    known = {number for number, _row in rows}
    for failure in ([] if hide_invalid else report.get("unreadable") or []):
        # the bad lap gets its own row where the driver expects it, rather than a gap in the table
        # plus a sentence somewhere else (rig item 1: "report the ones that cannot [be read]")
        number = failure.get("number")
        if number in known:
            continue
        # G8 leftover: the driver's sentence, never the reader's exception — `EmptyLap:
        # D:\sim-coach\sessions\…\lap_011.csv` was printed here, path and all. The exception stays in
        # `failure["error"]` for diagnosis; `sentence` is the same fact in their words.
        size = f" ({failure['rows']:,} rows in the file)" if failure.get("rows") else ""
        rows.append((number, f"<tr class=bad><td>{number}</td><td>—</td><td>—</td><td>—</td><td>—</td>"
                             f"<td>unreadable</td><td>could not be read — "
                             f"{failure.get('sentence') or failure.get('error') or 'unknown error'}"
                             f"{size}</td></tr>"))
    rows.sort(key=lambda item: (item[0] is None, -(item[0] or 0)))   # G6: newest first
    if hidden_count:
        parts.append(f"<p class='muted'>{hidden_count} invalid lap(s) hidden — "
                     "<a href='?hide=0'>show all</a></p>")
    parts.append("<h3>Laps</h3><table><tr><th>lap</th><th>type</th><th>time</th><th>vs best</th>"
                 "<th>vs all-time best</th><th>validity</th><th>what happened</th></tr>"
                 + "".join(row for _number, row in rows) + "</table>")

    # rig D2: the lap to inspect is the slowest **valid timed** lap. An invalid 687 s lap was chosen
    # once and the page compared a crash to the best; a lap the game threw away is not the lesson.
    timed = [lap for lap in laps
             if lap.get("type") == "timed" and lap.get("valid") and lap.get("number") != reference]
    chosen = lap_number if lap_number is not None else next(
        (lap.get("number") for lap in sorted(timed, key=lambda l: -(l.get("delta_s") or 0.0))), None)
    # G43 (the driver's decision of 2026-12-02): the ideal lap is what this drive's own best 200 m
    # sectors add up to — a fact about the **drive**, not about the lap under the corner table. So
    # every page of this section carries it: the four that stop before the table end with it
    # (`_with_ideal`), and the page that has a table keeps it under the three ranked corners, where
    # it has sat since G33 (f).
    ideal = _ideal_line(folder)
    if chosen is None:
        parts.append("<p class=\"muted\">No timed lap to compare against the best yet.</p>")
        return _with_ideal(parts, ideal)

    entry = next((item for item in (report.get("per_lap") or [])
                  if item.get("number") == chosen), None)
    corners = (entry or {}).get("turn_corners") or (entry or {}).get("corners") or []
    parts.append(f"<h3>Where the time went — lap {chosen} vs lap {reference}</h3>")
    if lap_number is None:
        parts.append("<p class=\"muted\">the slowest valid timed lap; click a lap number above to "
                     "inspect another.</p>")
    chosen_lap = next((lap for lap in laps if lap.get("number") == chosen), None) or {}
    broken = next((item for item in report.get("unreadable") or []
                   if item.get("number") == chosen), None)
    if chosen_lap.get("readable") is False or broken is not None:
        # G8 leftover: the reader's exception (`EmptyLap: <path>: …`) is not printed — the sentence
        # `analysis.report` puts beside the file is the driver's version of the same fact.
        detail = ((broken or chosen_lap).get("sentence")
                  or (broken or chosen_lap).get("error") or "no lap file on disk")
        parts.append(f"<p class=\"muted\"><b>lap {chosen} could not be read</b> — {detail}. "
                     "Nothing is compared for it; the other laps above are untouched.</p>")
        return _with_ideal(parts, ideal)
    if chosen_lap.get("type") == "link":
        parts.append("<p class=\"muted\">This is the road from the layout&rsquo;s finish to its start. "
                     "It is not a lap, so there is nothing to compare it with.</p>")
        return _with_ideal(parts, ideal)
    if chosen_lap and not chosen_lap.get("valid"):
        # item 2, second half: the lap may still be inspected, but the page says what it is before
        # the corner table, so a lap the game threw away is never presented as pace
        # LOCAL FIX L89: the lap's validity sentence ("invalid – pit entry"), never its key
        parts.append(
            f"<p class=\"muted\"><b>lap {chosen}: {html.escape(_validity_cell(chosen_lap))}</b>"
            + ". Its corners are shown so the lap can be read, but the lap is not pace: do not chase "
              "these numbers.</p>")
    flagged = [flag for flag in _ranked_for(report, chosen)
               if flag.get("confidence") in ("high", "medium")]
    if flagged:
        if (entry or {}).get("costs_meaningful") is False:
            parts.append("<p class=\"muted\">The recording stalled or jumped inside this lap, so the "
                         "time costs are not meaningful; the findings are in track order.</p>")
        parts.append("<p class=\"muted\">What happened on this lap:</p><ul>" + "".join(
            f"<li><b>{_flag_head(flag)}</b> — {flag.get('message') or ''}"
            + (f" <span class=\"muted\">({float(flag['cost_s']):+.2f} s)</span>"
               if flag.get("cost_s") is not None
               and (entry or {}).get("costs_meaningful") is not False else "")
            + "</li>"
            for flag in flagged[:4]) + "</ul>")

    if entry and entry.get("note"):
        parts.append(f"<p class=\"muted\">{entry['note']}</p>")
        return _with_ideal(parts, ideal)
    if not corners:
        parts.append("<p class=\"muted\">No corner analysis for this lap."
                     + (f" {entry.get('error')}" if entry and entry.get("error") else "")
                     + "</p>")
        return _with_ideal(parts, ideal)

    summary = (entry or {}).get("summary") or {}
    if summary:
        parts.append(
            f"<p>Lap {chosen} is <b>{_fmt_delta(summary.get('total_s'))} s</b> against lap {reference}: "
            f"{_fmt_delta(summary.get('corners_s'))} s inside the corners and "
            f"{_fmt_delta(summary.get('between_s'))} s on the straights between them"
            f"<span class=\"muted\"> · the two add up to the lap (residual "
            f"{summary.get('residual_s')} s)</span></p>"
        )
    # G33 (e) and (f), the driver's placement (2026-12-02): the three ranked corners can be measured
    # against the drive's own best or against the all-time best, and the ideal lap sits under them.
    worst = sorted(corners, key=lambda c: -((c.get("time_lost_s") or 0.0) + (c.get("carry_lost_s") or 0.0)))[:3]
    chosen_number = chosen if chosen is not None else report.get("reference_lap")
    want_pb_rows = (pb is not None and str(vs).lower() == "pb" and folder is not None
                    and chosen_number is not None)
    pb_rows = None
    if want_pb_rows:
        try:
            from analysis.pbcompare import pb_time_went
            pb_rows = pb_time_went(report, pb, folder=folder, lap=int(chosen_number))
        except Exception:                  # a second comparison never costs the page (§13 D1)
            pb_rows = None
    switch = ""
    if pb is not None:
        here, there = ("★ this drive", "★★ all-time best")
        current, other = (there, here) if want_pb_rows else (here, there)
        href = "?vs=drive" if want_pb_rows else "?vs=pb"
        switch = (f"<p class='muted'>measured against: <b>{current}</b> · <a href='{href}'>{other}</a>"
                  f" <span class='muted'>({html.escape(pb.label())})</span></p>")
    if switch:
        parts.append(switch)
    if pb_rows is not None and pb_rows.get("rows"):
        parts.append("<ol class=\"top\">" + "".join(
            f"<li>{html.escape(str(row['sentence']))}</li>" for row in pb_rows.get("ranked") or [])
            + "</ol>")
    elif pb_rows is not None and pb_rows.get("note"):
        parts.append(f"<p class='muted'>{html.escape(str(pb_rows['note']))}</p>")
        parts.append("<ol class=\"top\">" + "".join(
            f"<li>{_corner_line(c, report)}</li>" for c in worst) + "</ol>")
    else:
        parts.append("<ol class=\"top\">" + "".join(
            f"<li>{_corner_line(c, report)}</li>" for c in worst) + "</ol>")
    # G43: `ideal` was measured at the head of this section, so this page — the one with the table —
    # appends it in the place it has always had, and its markup is what v0.3.18 printed.
    if ideal:
        parts.append(ideal)
    # rig D5: a 73-row table is not a coaching note. The three corners above are the message; the
    # full table is there for the driver who wants it.
    parts.append("<details><summary>every corner on this lap "
                 f"({len(corners)}), worst first</summary>")
    parts.append("<table><tr><th>corner</th><th>at</th><th>in corner</th><th>after</th><th>brake</th>"
                 "<th>apex</th><th>exit</th><th>what was done differently</th></tr>")
    for corner in sorted(corners, key=lambda c: -((c.get("time_lost_s") or 0.0) + (c.get("carry_lost_s") or 0.0))):
        zones = corner.get("zones") or {}
        # the name is a link back to this page with that corner picked — one sentence from the
        # drive's findings for any corner the driver chooses (`?corner=`).
        name = _corner_name(corner)
        if corner.get("id") is not None:
            name = f"<a href='?lap={chosen}&corner={int(corner['id'])}'>{name}</a>"
        parts.append(
            f"<tr><td>{name}</td>"
            f"<td>{_fmt_m(_corner_place(corner))}</td>"
            f"<td>{_fmt_delta(corner.get('time_lost_s'))}</td>"
            f"<td>{_fmt_delta(corner.get('carry_lost_s'))}</td>"
            f"<td>{_fmt_zone(zones.get('brake'), 'brake_point_m', ' m', '{:.0f}')}</td>"
            f"<td>{_fmt_zone(zones.get('apex'), 'min_speed_kmh', ' km/h')}</td>"
            f"<td>{_fmt_zone(zones.get('exit'), 'exit_speed_kmh', ' km/h')}</td>"
            f"<td>{'; '.join(corner.get('differences') or [])}</td></tr>"
        )
    parts.append("</table>"
                 "<p class=\"muted\">“—” in the brake column: no brake application of this lap inside "
                 "the best lap's braking zone — the corner was taken on a lift, or the pedal was "
                 "already down before the best lap turned in.</p></details>")
    return "\n".join(parts)


def _laps_text(laps: list[int]) -> str:
    """`lap 6` / `laps 5, 6` — the laps a tip rests on, as the Report prints them."""
    if not laps:
        return ""
    return ("lap " if len(laps) == 1 else "laps ") + ", ".join(str(number) for number in laps)


def _tips_section(report: dict, *, corner: str | None = None, tips: bool = True,
                  toggle_href: str | None = None) -> str:
    """The drive's tips in plain words (CONTRACT §8), worked out from its stored findings.

    The top three tips, each with the laps it rests on, and — when the driver picks a corner
    (`?corner=`) — one sentence for that corner. `tips=False` is the driver's switch: the link
    turns the panel off and on again. A drive whose findings clear no bar gets no panel at all
    (CONTRACT §13 D3): the page says nothing rather than a sentence the evidence cannot support.
    """
    try:
        from analysis import tips as tips_mod
    except ImportError:                    # a build without /analysis: no panel, not an error
        return ""
    try:
        findings = {finding.finding_id: finding for finding in tips_mod.findings_from_report(report)}
        ranked = tips_mod.tips_for_report(report)
        picked = tips_mod.tip_for_corner(report, corner) if corner not in (None, "") else None
        asked = tips_mod.resolve_corner(report, corner) if corner not in (None, "") else None
        skipped = tips_mod.unsupported_from_report(report)
    except Exception:                      # never take the Report down for a coaching line
        return "<p class=\"muted\">the tips could not be worked out for this drive.</p>"
    if not ranked and picked is None and asked is None:
        return ""                           # CONTRACT §13 D3: no panel when there is nothing to say
    link = (f"<p class=\"muted\"><a href='{html.escape(toggle_href, quote=True)}'>"
            + ("hide tips" if tips else "show tips") + "</a></p>") if toggle_href else ""
    if not tips:
        return link
    parts: list[str] = ["<h3>Tips</h3>"]
    if ranked:
        rows = []
        for tip in ranked:
            laps = tips_mod.tip_laps(tip, findings)
            meta = f"{tip.time_value_s:.2f} s" + (f" · {_laps_text(laps)}" if laps else "")
            rows.append(f"<li><b>{html.escape(tip.action)}</b> "
                        f"<span class=\"muted\">({html.escape(meta)})</span></li>")
        parts.append("<ol class=\"tips\">" + "".join(rows) + "</ol>")
    if corner not in (None, ""):
        if asked is None:
            parts.append(f"<p id=\"corner-tip\" class=\"muted\">There is no corner "
                         f"{html.escape(str(corner))} in this drive.</p>")
        elif picked is None:
            parts.append(f"<p id=\"corner-tip\" class=\"muted\"><b>{html.escape(asked[1])}</b>: "
                         "nothing clear at this corner in this drive.</p>")
        else:
            laps = tips_mod.tip_laps(picked, findings)
            meta = f"{picked.time_value_s:.2f} s" + (f" · {_laps_text(laps)}" if laps else "")
            parts.append(f"<p id=\"corner-tip\"><b>{html.escape(picked.corner_label)}:</b> "
                         f"{html.escape(picked.action)} "
                         f"<span class=\"muted\">({html.escape(meta)})</span></p>")
    if skipped:
        parts.append("<p class=\"muted\">" + html.escape("; ".join(skipped)) + "</p>")
    if link:
        parts.append(link)
    return "\n".join(parts)


def _report_motion() -> str:
    """G21: the Report's entrance as one `<script>`, at the foot of the body it animates.

    It lives here and not in `_page`'s frame because the Report and the Session pages are pinned byte
    for byte: everything this release adds arrives inside the body, so stripping the frame's own pieces
    leaves the page the driver reads every lap exactly as v0.3.10 printed it.
    """
    return "<script>" + _report_motion_js() + "</script>"


def _report_motion_js() -> str:
    """G21 items 5 and 6: the time-lost lines and the lap times, grown in once, then still.

    The page is already complete when this runs — the three ranked lines under "Where the time went"
    are the server's sentences, and every lap time is the recording's own `482.200` — so nothing here
    draws: each frame moves an element towards the value it already has, and the last frame puts back
    exactly what the server printed (`item.text`, the time's own string, not a number re-formatted).

    What it costs and what it never does:

    * it asks `window.simcoachMotionOn(name, false)` — `bars` for the lines, `headline` for the times.
      Neither name teaches (the four that teach are the replay, the gain map, the linked cursor and
      the live car dot), so `calm` says no to both and `off` says no; `prefers-reduced-motion` never
      buys more than calm. Told no, the script touches nothing at all: the page is the still page,
      complete, now.
    * it asks at `DOMContentLoaded`, because the switch and the asking side are the last blocks of the
      page and this one is the first: asking before they exist would be asking nobody.
    * no `setInterval`, no `setTimeout`, no poll, no re-render: one `requestAnimationFrame` chain that
      ends itself when the last element lands, and a hidden page asks for no frame at all.
    * the lap times are counted in `font-variant-numeric: tabular-nums` for the length of the
      entrance, so a moving digit cannot move the row it sits in; the property is removed with the
      last frame and the row is the row it always was.
    """
    return r"""
(function () {
  // G21 items 5 and 6. Read the comment above `_report_motion_js` first: this is an entrance,
  // not a drawing, and the page it lands on is the page the server printed.
  var GROW_MS = 520;          // one line, left to right
  var GROW_STEP_MS = 170;     // ... and the next one starts this much later: 3 lines end at 860 ms
  var COUNT_MS = 620;         // one lap time
  var ROW_STEP_MS = 40;       // table rows start a beat apart, so 17 laps still land inside 1 s
  var ROW_STEP_MAX = 7;
  var growing = [], counting = [], started = 0;
  function ask(name) {
    // the switch answers; a page without it (an older page, a test running this block alone) is told
    // no, because an entrance nobody asked for is exactly what `off` means
    try {
      return typeof window.simcoachMotionOn === 'function' && !!window.simcoachMotionOn(name, false);
    } catch (error) { return false; }
  }
  function format(seconds) {
    return (Math.round(seconds * 1000) / 1000).toFixed(3);
  }
  function lapTimes() {
    // The laps table, found by the heading the page already prints — the Report is pinned byte for
    // byte, so this reads the table that is there rather than asking the server for an id on it.
    var heads = document.querySelectorAll('h3'), table = null, out = [], rows, i, cell, node;
    for (i = 0; i < heads.length; i += 1) {
      if (heads[i].textContent === 'Laps') { table = heads[i].nextElementSibling; break; }
    }
    rows = table && table.rows ? table.rows : [];
    for (i = 1; i < rows.length; i += 1) {          // row 0 is the header
      cell = rows[i].cells ? rows[i].cells[2] : null;             // lap, type, time ...
      node = cell ? cell.firstChild : null;                       // the number, before any note
      if (!node || node.nodeType !== 3 || !/^\d+(\.\d+)?$/.test(String(node.nodeValue))) continue;
      out.push({cell: cell, node: node, text: String(node.nodeValue),
                value: parseFloat(node.nodeValue), done: false,
                delay: Math.min(out.length, ROW_STEP_MAX) * ROW_STEP_MS});
    }
    return out;
  }
  function frame(now) {
    if (!started) started = now;
    var t = now - started, busy = false, i, item, p, e;
    for (i = 0; i < growing.length; i += 1) {
      item = growing[i];
      if (item.done) continue;
      p = (t - item.delay) / GROW_MS;
      if (p >= 1) {
        item.node.style.clipPath = '';          // the line, whole, and the page's own once more
        item.done = true;
      } else if (p > 0) {
        e = 1 - Math.pow(1 - p, 3);             // quick first, gentle last: it settles on the text
        item.node.style.clipPath = 'inset(0 ' + ((1 - e) * 100).toFixed(2) + '% 0 0)';
        busy = true;
      } else {
        busy = true;                            // not its turn yet: it is still the clipped line
      }
    }
    for (i = 0; i < counting.length; i += 1) {
      item = counting[i];
      if (item.done) continue;
      p = (t - item.delay) / COUNT_MS;
      if (p >= 1) {
        item.node.nodeValue = item.text;         // the recording's number, to the last digit
        item.cell.style.fontVariantNumeric = '';
        item.done = true;
      } else if (p > 0) {
        e = 1 - Math.pow(1 - p, 3);
        item.node.nodeValue = format(item.value * e);
        busy = true;
      } else {
        busy = true;
      }
    }
    if (busy) requestAnimationFrame(frame);
  }
  function begin() {
    if (document.hidden) return;                 // a page that is not on screen asks for no frame
    if (typeof requestAnimationFrame !== 'function') return;
    var i, items, rows;
    if (ask('bars')) {
      items = document.querySelectorAll('ol.top > li');
      // the list is ranked worst first, so the smallest loss grows first and the biggest lands last
      for (i = 0; i < items.length; i += 1) {
        growing.push({node: items[i], delay: (items.length - 1 - i) * GROW_STEP_MS, done: false});
      }
    }
    if (ask('headline')) {
      rows = lapTimes();
      for (i = 0; i < rows.length; i += 1) {
        rows[i].cell.style.fontVariantNumeric = 'tabular-nums';   // a digit that cannot move the row
        rows[i].node.nodeValue = format(0);
        counting.push(rows[i]);
      }
    }
    if (!growing.length && !counting.length) return;   // nothing to grow: the page is already it
    for (i = 0; i < growing.length; i += 1) growing[i].node.style.clipPath = 'inset(0 100% 0 0)';
    requestAnimationFrame(frame);
  }
  // the switch and the asking side are the last two blocks of the page: wait until they are there
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', begin);
  else begin();
})();
"""


def _text(value: object) -> str:
    """Escape for the lap tables: a reason sentence is data, never markup."""
    return (str(value if value is not None else "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _why_cell(lap: dict) -> str:
    """The one sentence explaining why the lap is not a normal flying lap, or `""`.

    G16a: History prints the same sentence the Report's "what happened" column starts with
    (`why_not` from `laps.authority.lap_answers`), so the two pages cannot explain one lap two ways.
    G10b: a paused lap's standstill is already in the validity sentence, with its own number, and is
    not printed twice.
    """
    why = lap.get("why_not")
    if not why or str(lap.get("reason") or "") == "paused":
        return ""
    return str(why)

def _lap_time_cell(lap: dict) -> str:
    """The time column: the recorded lap time, with the stall or pause as a note beside it (G16b).

    The number is the recording's own lap time (`laps.classify.shown_lap_time`, the same function
    History prints). Where the lap's rows say something else — the recording stood still for 2 054 s
    inside the lap, or lost 337 s of it at a restart — the sentence sits under the number, in the
    muted style, instead of being added to it: Monza native 2140 lap 7 read `2183.439` here and is
    `129.367` now, with `the rows run 2054 s longer than the lap time: the recording stood still
    inside this lap` under it.
    """
    from html import escape

    text = _fmt_s(lap.get("time_s"))
    note = lap.get("time_note")
    if not note:
        return text
    return f"{text}<br><span class='muted'>{escape(str(note))}</span>"

def _validity_cell(lap: dict) -> str:
    """`valid`, or `invalid – pit entry` when the recording knows why (rig C1).

    G16a: when the lap carries `validity_text` — every lap of a finished folder does, from
    `laps.authority.lap_answers` — that is the cell, on every page, because History prints the same
    field. `reason_label` is the whole sentence when the reason is more than one word — the
    classifier's own words for a lap that crashed and was restarted (`invalid – crashed,
    restarted`), which a key plus `_`.replace() cannot spell. It stays the fallback for a lap dict
    built by hand (a test, an old cached report): the key is then used exactly as before.
    """
    if lap.get("validity_text"):
        return str(lap["validity_text"])
    if lap.get("valid"):
        return "valid"
    label = lap.get("reason_label")
    if label:
        return str(label)
    reason = lap.get("reason")
    return "invalid – " + str(reason).replace("_", " ") if reason else "invalid"


def _pb_gap_cell(entry: dict | None) -> str:
    """One lap's gap to the all-time best: the number, the PB mark, and the conditions note.

    G33 (d), driver 2026-12-02: beside "vs best", and a lap that **beat** the PB is marked. The
    number is `analysis.pbcompare.pb_gaps`'s — the same rule and the same clock as "vs best", so the
    two columns subtract. No gap is `—` (an out-lap, a part-lap, a lap with no rows), never `0.000`.

    G40 (a), rig 2026-12-02: on the **other window** of the drive that holds the PB (the SimHub copy
    of Sebring) there is no gap to print — the two windows stamped one physical lap a few
    milliseconds apart — so the cell names the all-time best and its own clock, "PB 2:11.493",
    instead of pricing the record lap against itself ("-0.613 PB"). The PB's own drive keeps
    "+0.000 PB", which the rig verified; this changes nothing there.

    G42 (the review's ruling, 2026-12-02): a **withheld** gain says why beside its dash — "this window's
    clock makes the lap quicker than the PB and the record's does not, so no gain is shown" — because
    a bare `—` would read as an unreadable lap or an out-lap (G35b: never say nothing where a
    sentence exists). Every other `—` is left exactly as it was, and only `pbcompare` decides when a
    gain is withheld (`withheld`/`cell_note` on the entry).
    """
    if not entry:
        return "—"
    if entry.get("pb_copy"):
        text = f"<b class='pbmark'>PB</b> {_clock(entry.get('pb_time_s'))}"
    else:
        gap = entry.get("pb_gap_s")
        if gap is None:
            if entry.get("withheld"):
                reason = entry.get("cell_note") or entry.get("why") or ""
                return f"— <span class='muted'>({html.escape(str(reason))})</span>"
            return "—"
        text = f"{float(gap):+.3f}"
        if entry.get("beats_pb") or entry.get("is_pb"):
            # the lap that *is* the all-time best wears the same mark as one that beat it: "PB" beside
            # a +0.000 with no mark would read as an ordinary lap
            text += " <b class='pbmark'>PB</b>"
    note = entry.get("conditions_sentence")
    if note:
        text += f" <span class='muted'>({html.escape(str(note))})</span>"
    return text


def _pretty_date(date_utc: str | None) -> str:
    """`29 Nov 16:03` from an ISO timestamp — portable (no `%-d`, which is glibc only)."""
    text = str(date_utc or "")
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text or "date unknown"
    return f"{moment.day} {moment:%b %H:%M}"


def _lap_time_source_line(folder: Path | str | None) -> str:
    """Which laps show the game's own time and which the app's measurement (LOCAL FIX L67).

    Printed on the Report only for a drive that has at least one lap with the game's time: a drive
    recorded before L67, or by a source with no such field, prints nothing and its page is byte for
    byte what it was. The two kinds of number differ by a few hundredths (measured 6 to 60 ms), so
    the page says which is which instead of mixing them unseen.
    """
    try:
        laps = [lap for lap in (read_json(Path(str(folder)) / "session.json").get("laps") or [])
                if isinstance(lap, dict)]
    except Exception:                      # no line is a page without it, never an error (§13 D1)
        return ""
    game = [lap for lap in laps if isinstance(lap.get("app_time_s"), (int, float))]
    told = [lap for lap in laps if not isinstance(lap.get("app_time_s"), (int, float))
            and isinstance(lap.get("game_lap_time_s"), (int, float))]
    if not game and not told:
        return ""
    def numbers(rows: list) -> str:
        return ", ".join(str(int(lap.get("number") or 0)) for lap in rows)
    rest = [lap for lap in laps if lap not in game and lap not in told]
    parts = []
    if game:
        parts.append(f"lap{'s' if len(game) != 1 else ''} {numbers(game)}: the game&rsquo;s own time")
    if told:
        said = ", ".join(f"lap {int(lap.get('number') or 0)} {float(lap['game_lap_time_s']):.3f} s"
                         for lap in told)
        parts.append(f"lap{'s' if len(told) != 1 else ''} {numbers(told)}: the app&rsquo;s "
                     f"measurement (the game said {said})")
    if rest:
        parts.append(f"lap{'s' if len(rest) != 1 else ''} {numbers(rest)}: the app&rsquo;s "
                     f"measurement (the game gave none)")
    return "<p class='muted lap-time-source'>Lap times &mdash; " + "; ".join(parts) + ".</p>"


def _pb_line(best: Any, conditions: str) -> str:
    """`★★ all-time best 1:45.957, <linked date>` under the title, with the conditions switch.

    G33 (a)-(c) and (b)'s switch, the driver's placement (2026-12-02): the date is a **link** that
    opens that lap, and the switch asks for the quickest lap of any conditions (`conditions="any"`)
    or only the ones this drive was driven in.

    G35 (b), rig 2026-12-03: the sentence beside it is `PersonalBest.conditions_note`'s — the one rule
    `laps.pb.conditions_sentence` and the Report's per-lap cell share. It says nothing when both sides
    state the same weather, `conditions unknown` when either side states none (a SimHub window, or a
    drive with no usable lap left), and `different conditions` only for two known weathers that
    differ. The PB's own label is printed **only** while that sentence is empty: "lap 8 · dry
    (different conditions)" named a weather and denied the comparison in one breath, which is exactly
    what the rig reported.
    """
    if best is None:
        return ""
    other = "same" if conditions == "any" else "any"
    label = "all conditions" if conditions == "any" else "same conditions only"
    switch = (f" · <a href='?pbc={other}' title='"
              f"{'only laps in this drive&rsquo;s conditions' if other == 'same' else 'the quickest lap in any conditions'}"
              f"'>{'same conditions only' if other == 'same' else 'compare all conditions'}</a>")
    note_text = str(best.conditions_note or "")
    note = f" <span class='muted'>({html.escape(note_text)})</span>" if note_text else ""
    weather = "" if note_text else str((best.conditions or {}).get("label") or "")
    conditional = f" · {html.escape(weather)}" if weather else ""
    href = html.escape(f"/session/{best.session_id}?lap={int(best.lap)}&tab=report", quote=True)
    text = (f"<p class='pbline'><b>★★ all-time best</b> {_clock(best.time_s)}, "
            f"<a href=\"{href}\">{html.escape(best.date_utc and _pretty_date(best.date_utc) or 'date unknown')}</a>"
            f" <span class='muted'>lap {int(best.lap)}{conditional}</span>"
            f"{note}{switch}</p>")
    return text


def _ideal_line(folder: Path | None) -> str:
    """`your ideal lap is 1:42.013 — estimated …` under the three ranked corners (G33 (f)).

    The number is `analysis.theory`'s: the best 200 m sector of every part of the track, added up.
    It is an estimate and says so; a drive with nothing to add up gets no number — and, since G50,
    the paragraph says why in the driver's words (`core.ideal_reason`, the same sentence the Lines tab
    prints). v0.3.19 printed nothing at all there: the rig's 15:47 drive showed neither an ideal lap
    nor a reason (v0.3.19 check, F1).
    """
    if folder is None:
        return ""
    try:
        from analysis.theory import theoretical_best
        from core.session import list_session_folders
        folders = list_session_folders(SESSIONS_DIR)
        ideal = theoretical_best(folder, folders=folders)
    except Exception:                      # no grid is a page without the line, never an error
        return ""
    if ideal is None:
        # G50: a `None` has no object to carry `untrusted_because` (that is for a sum it has and will
        # not quote), so the reason is built where the call is made — and it names the rule of
        # `laps.pb.qualifying` that refused every lap, never a second rule and never a number.
        from core import ideal_reason

        reason = ideal_reason.nothing_to_sum(folder, folders=folders)
        return f"<p class='ideal muted'>{html.escape(reason)}</p>" if reason else ""
    return (f"<p class='ideal muted'>{html.escape(ideal.sentence())}</p>"
            if hasattr(ideal, "sentence") else "")


def _with_ideal(parts: list[str], ideal: str) -> str:
    """G43: a section that stops before its corner table still ends with the ideal lap.

    `parts` is the markup built so far and is appended to, never copied; `ideal` is
    `_ideal_line(folder)`'s paragraph — the drive's ideal lap, or since G50 the sentence saying why
    there is none to add up. The page that does carry the corner table appends the same paragraph
    itself, under the three ranked corners, so this helper is only ever the way a page that has no
    table ends — never a second copy of the line.
    """
    if ideal:
        parts.append(ideal)
    return "\n".join(parts)


def _happened_cell(report: dict, lap: dict) -> str:
    """The last column of the lap table: why the lap is not comparable, else what happened on it.

    E4: the findings are ranked by what they cost (`analysis.report.rank_flags`), so this cell shows
    the three that matter rather than the three that happen to come first by distance.
    """
    # G10b: a paused lap's standstill is already in the validity sentence, with its own number
    if str(lap.get("reason") or "") == "paused":
        return _fmt_flags(_ranked_for(report, lap.get("number")))
    if lap.get("type") == "link":
        return ""                          # its validity cell has said what it is
    note = str(lap.get("not_a_lap") or "")
    # G16b: when the *time column's* note is the standstill itself, that is where the fact belongs
    # (one fact, one place on the row). A jump sentence is a different fact and does not hide the
    # standstill, so a lap that both stood still and was cut still explains both.
    if note and lap.get("time_note") and "stood still" in str(lap["time_note"]).lower():
        return ""
    # G16a: the one sentence about *this lap* (from `laps.authority.lap_answers`, the same one
    # History's "why" column prints) comes first; the trace's own note follows it when it says
    # something else. The delta column reads `not_a_lap` alone, so an invalid whole lap keeps its gap.
    why = str(lap.get("why_not") or "")
    if why and why != note:
        note = f"{why} — {note}" if note else why
    return note or _fmt_flags(_ranked_for(report, lap.get("number")))


def _ranked_for(report: dict, number) -> list[dict]:
    """One lap's findings in the order the driver should read them.

    `build_report` ranks them; a report built before that field existed is ranked here instead, so
    an old cached report cannot put `lock_up low at 596 m` in front of the two findings that cost
    20 s.
    """
    entry = next((item for item in (report.get("per_lap") or []) if item.get("number") == number), None)
    if entry is None:
        return []
    if entry.get("costs_meaningful") is False:
        # the recording stalled or jumped inside this lap, so a cost measured across it is not a cost
        # (lap 7 of the 16:03 drive: +160 s for a line offset). Track order, and the page says why.
        return list(entry.get("flags") or [])
    if isinstance(entry.get("what_happened"), list) and entry["what_happened"]:
        return list(entry["what_happened"])
    try:
        from analysis.report import rank_flags
    except ImportError:                    # a build without the analysis package
        return list(entry.get("flags") or [])
    return rank_flags(entry.get("flags") or [])


def _flags_for(report: dict, number) -> list[dict]:
    entry = next((item for item in (report.get("per_lap") or []) if item.get("number") == number), None)
    return (entry or {}).get("flags") or []


def _flag_head(flag: dict) -> str:
    """The bold lead of one flag: its sentence when it has one (G3), else the kind and the metres."""
    from html import escape

    sentence = flag.get("sentence")
    if sentence:
        return escape(str(sentence)[:1].upper() + str(sentence)[1:])
    return (f"{escape(str(flag.get('kind') or '').replace('_', ' ').capitalize())} at "
            f"{float(flag.get('distance_m') or 0):.0f} m")


def _fmt_flags(flags: list[dict]) -> str:
    """Compact for the lap table: `high ran wide at Roggia`. G3: the flag's own sentence.

    `analysis.mistakes` now names the place (`sentence`, `where`, `what`) and keeps the metres in
    `cause` as evidence. The fallback is the pre-G3 shape, so a flag from an older report still
    prints.
    """
    if not flags:
        return ""
    out = []
    for flag in flags[:3]:
        kind = str(flag.get("kind") or "").replace("_", " ")
        sentence = flag.get("sentence")
        where = flag.get("distance_m")
        if sentence:
            out.append(f"{flag.get('confidence') or ''} {sentence}".strip())
        else:
            out.append(f"{flag.get('confidence') or ''} {kind}"
                       + (f" at {where:.0f} m" if where is not None else ""))
    if len(flags) > 3:
        out.append(f"+{len(flags) - 3} more")
    return "; ".join(out)


def _fmt_m(value) -> str:
    return "—" if value is None else f"{float(value):.0f} m"


def _fmt_zone(zone: dict | None, key: str, suffix: str, fmt: str = "{:.3g}") -> str:
    """One number out of a zone. `fmt` because a distance and a speed want different rounding: `:.3g`
    prints the 1899 m braking point of the 1134 best lap as `1.9e+03 m`."""
    if not zone:
        return "—"
    value = zone.get(key)
    return "—" if value is None else f"{fmt.format(float(value))}{suffix}"


def _corner_place(corner: dict):
    """Where to print a corner: the **name's** place when it has one, else the measured entry.

    A name stands at one place on the track (G2b: Kallenhard 1 at 10,501.9 m, not at the 10,204 m
    where its measured window opens), so a named corner prints `at_m`. An unnamed `T<n>` has no
    table place to agree with and keeps the entry it always printed — the driver did not ask for the
    unnamed rows to move.
    """
    if corner.get("name_source"):
        return corner.get("at_m") or corner.get("entry_m")
    return corner.get("entry_m")


def _corner_name(corner: dict) -> str:
    label = corner.get("label") or f"corner {corner.get('id')}"
    section = corner.get("section")
    return f"{label} <span class=\"muted\">{section}</span>" if section else label


def _corner_line(corner: dict, report: dict) -> str:
    label = corner.get("label") or f"corner {corner.get('id')}"
    lost = corner.get("time_lost_s")
    carry = corner.get("carry_lost_s") or 0.0
    parts = [f"<b>{label}</b> ({_fmt_m(_corner_place(corner))}): "
             f"{_fmt_delta(lost)} s in the corner"]
    if carry:
        parts.append(f", {_fmt_delta(carry)} s on the way out")
    if corner.get("differences"):
        parts.append(" — " + "; ".join(corner["differences"]))
    return "".join(parts)


def _chosen_laps(report: dict, laps: str | None, lap: int | None) -> list[int]:
    """The laps the graphs compare: best and most recent valid by default (the driver's choice).

    G27 (rig L16, 2026-12-01): the list is **a set in order**. `?laps=8,8` reached the Lines tab
    (the rig saw one after moving between tabs with Hide invalid on) and the replay built two dots
    on one lap and nothing else; the replay now keeps each lap once, and this is the same rule one
    step earlier, where the list is read: a number is taken the first time it appears. The tab links
    and the remembered choice then carry the clean list, so a duplicate cannot travel again.
    """
    if laps:
        picked: list[int] = []
        for part in str(laps).split(","):
            part = part.strip()
            if part.isdigit() and int(part) not in picked:
                picked.append(int(part))
        if picked:
            return picked[:6]
    if lap is not None:
        reference = report.get("reference_lap")
        return [lap] if lap == reference else [reference, lap]
    timed = [entry for entry in report.get("laps") or []
             if entry.get("type") == "timed" and entry.get("valid") and not entry.get("not_a_lap")]
    reference = report.get("reference_lap")
    recent = next((entry["number"] for entry in reversed(timed) if entry.get("number") != reference), None)
    return [number for number in (reference, recent) if number is not None]


def _worst_corner(report: dict, lap: int | None) -> dict | None:
    """The corner that lost the most on this lap — what the Lines tab opens on."""
    entry = next((item for item in report.get("per_lap") or [] if item.get("number") == lap), None)
    corners = (entry or {}).get("corners") or []
    if not corners:
        return None
    worst = max(corners, key=lambda c: (c.get("time_lost_s") or 0.0) + (c.get("carry_lost_s") or 0.0))
    lost = (worst.get("time_lost_s") or 0.0) + (worst.get("carry_lost_s") or 0.0)
    # the driver reads corner names, not T37: the table's name wins when there is one
    return {"label": worst.get("name") or worst.get("label") or f"corner {worst.get('id')}",
            "entry_m": worst.get("entry_m"), "exit_m": worst.get("exit_m"), "lost": lost}


def _top_corners(report: dict, lap: int | None) -> list[dict]:
    """The corners of one lap, worst first — the Lines tab's jump buttons."""
    entry = next((item for item in report.get("per_lap") or [] if item.get("number") == lap), None)
    corners = [corner for corner in (entry or {}).get("corners") or []
               if corner.get("entry_m") is not None]
    return sorted(corners, key=lambda corner: -((corner.get("time_lost_s") or 0.0)
                                                + (corner.get("carry_lost_s") or 0.0)))


def _named_sections(report: dict) -> list[dict]:
    """The graphs' quick-zoom buttons: the track's own section names (G2: "named sections").

    The detected `sections` are S01, S02 …, which name nothing. When a corner table is anchored for
    this track the driver gets Hatzenbach, Flugplatz, Aremberg …; the stretches the table cannot name
    are still buttons, labelled by their distance, so no part of the lap is unreachable.
    """
    from analysis import names

    table = names.load(report.get("game"), report.get("track"), report.get("layout"),
                       length_hint_m=report.get("track_length_m") or None)
    out = [{"label": section.name, "start_m": section.start_m, "end_m": section.end_m}
           for section in table.sections]
    if out:
        for region in table.unnamed_regions:
            out.append({"label": f"unnamed {region.start_m:.0f}–{region.end_m:.0f} m",
                        "start_m": region.start_m, "end_m": region.end_m})
        return out
    return [{"label": section.get("section"), "start_m": section.get("start_m"),
             "end_m": section.get("end_m")} for section in report.get("sections") or []]


# ------------------------------------------------------------------------------------------------
# the ideal chunk: a Lines page's second half, kept (G54)
# ------------------------------------------------------------------------------------------------
# The rig's number (2026-12-05, step 9): *"the first chunk of a Lines page with the ideal arrives in
# 0.4-0.7 s; the ideal chunk then takes about 2.6 s more, every time"*, and Sebring's shorter lap
# 1.0-1.2 s. The chunk is `core.ideal_overlay.build_line`: the traces of every lap the ideal's
# sectors were measured on (sixteen 25 km laps on the rig's Nordschleife), the splice, the joins and
# the band each point is kept inside. Measured here on the 37-folder rig-shaped pool
# (`.scratch/j4/rigpool`, the 17-lap 25 km drive, warm facts and a warm ideal record): **a cold chunk
# reads 48.7 MB of column records, rebuilds 8 lap traces (81 MB of them) and takes 1.13 s; the same
# chunk with those traces still in the cache takes 0.25 s.** So on the rig those traces are what the
# page loses: its working set is far over the 256 MB budget (`core.memory`), they are evicted
# between two pages, and every visit pays the cold path on a 95 %-full HDD — which is 2.6 s there.
#
# A drive that has finished recording cannot change its line, so the chunk is kept here, keyed on
# everything it is a function of:
#   * the drive's own identity — `core.session._folder_key` (its `session.json` and its stream):
#     a new lap, a delete or a conversion moves it;
#   * the **ideal's content** — `analysis.theory.answer_digest`, i.e. which lap drew each sector,
#     over which metres, at what time. This is the input no key of the drive itself can see: the
#     ideal lap is a property of the whole pool, and a faster sector in another drive changes the
#     line this page draws. `None` (this process has not answered the ideal yet) means **keep
#     nothing**: a digest nobody measured is not an identity;
#   * **the laps the ideal was drawn from** — `analysis.theory.contributors`, one `[drive, lap, size,
#     mtime]` per lap that drew a sector: the positions the drawn line quotes. v0.3.26 keyed this on
#     the *names of every folder in the pool*, and the rig records a new drive every day, so one new
#     folder invalidated every chunk and every first visit paid the cold line again (2026-12-05,
#     step 9: first visits 4–6 s). A drive that drew no sector cannot move this key;
#   * the ticked laps (`chosen`) and the `?withideal=1` switch;
#   * the size and mtime of every module that decides the line (`IDEAL_CHUNK_RULES`), the rule
#     `laps.facts` already uses for its records, so a new build expires every chunk instead of
#     answering with a line this code would not draw.
#
# A miss costs exactly what it cost before (and the answer is then kept); a hit is one dict entry.
# The disk record under `<project root>/.cache/ideal-chunk` is what makes the *first* Lines page of a
# new process a hit — which is why the start-up sweep renders each drive's page (`core.warm`).
IDEAL_CHUNK_VERSION = 1

#: The modules whose behaviour decides the drawn line. A change to any of them expires every chunk.
#: `core/serve_tabs.py` is here because it writes the chunk's **bytes**: the entry the splice made is
#: turned into the page's script by `serve_tabs.ideal_second_half`, and since v0.3.30 that script also
#: carries the legend row's own note and its replacement (`IDEAL_WAITING`). Without this line a chunk
#: kept by v0.3.29 would be answered by v0.3.30 with the old markup — the measured cost of one more
#: file's bytes per process is nothing, and the alternative is a page whose script disagrees with the
#: page around it.
IDEAL_CHUNK_RULES = ("core/ideal_overlay.py", "core/ideal_joins.py", "core/serve_tabs.py",
                     "analysis/timeloss.py", "analysis/track_limits.py", "analysis/drivable.py",
                     "analysis/series.py", "analysis/theory.py", "analysis/charts.py",
                     "laps/facts.py", "core/ideal_reason.py")

#: `SIMCOACH_IDEAL_CHUNK=0` turns the kept chunk off (a rig measuring the cold chunk on purpose).
IDEAL_CHUNK_SETTING = "SIMCOACH_IDEAL_CHUNK"

_IDEAL_CHUNKS = memory.ByteCache("serve.ideal_chunk")
_IDEAL_CHUNK_DIRECTORY: Path | None = None

# LOCAL FIX L27 (rig 2026-12-10, the driver's rule: drives read once are never read again).
# The kept ideal chunks and kept ideal answers were keyed on the *bytes* of eleven source files, so
# any edit to one of them - a comment included - expired every chunk and every kept answer (122
# files rewritten, 4.5 min, measured after one comment-sized fix in analysis/theory.py). They are
# keyed on a **rule generation** now, bumped by hand only when the drawn line or the answer itself
# changes. Generation 1 is frozen as the exact fingerprint the store on disk already carries, so
# this change expires nothing.
#: LOCAL FIX L86 (2026-12-12, the driver's word: "yes, build it"): 2 — a join whose two lines touch is
#: drawn as a smooth spread (quintic, else cubic) instead of a step, so every kept chunk and kept answer
#: is drawn again once. Measured on a copy of the rig's pool: 38 drawn lines, 86 s of drawing.
#: 3 (0.4.9): a hole in the reference lap's positions is no longer read as the map's origin, which had
#: widened the band the line may use by up to 30 m at such holes, so the kept lines are drawn once more.
IDEAL_RULES_GENERATION = 3
_IDEAL_CHUNK_FROZEN: list[Any] = [["core/ideal_overlay.py", 98812, "c84ecc19ffdccab5b0a82b861012b4534067055d"], ["core/ideal_joins.py", 80631, "fe9453ac650d629ed7690b668894919956c7188c"], ["core/serve_tabs.py", 246411, "8a9dc7b49a46c10cc6f6a1079d0916d7978a393d"], ["analysis/timeloss.py", 115768, "e1648a9af5fcc56e1274c7298464e5365715f32d"], ["analysis/track_limits.py", 31844, "2033d59cda6b7bc6600218722009496f196b2abd"], ["analysis/drivable.py", 32009, "d33bceb1dceed284ba21d04d259aba4c08043327"], ["analysis/series.py", 95498, "60ccbf40ac58a3449fcb1549ec6a6d371d299868"], ["analysis/theory.py", 81982, "1b11d9c6b108ec42e0cc7c5f31fe30502b29cc34"], ["analysis/charts.py", 22606, "3210ad2fa7247746d263062eb2e0a5260db718f2"], ["laps/facts.py", 122095, "419d40099f59ee1bc9a09014133d0cc57fc0d5f0"], ["core/ideal_reason.py", 8981, "d7cc304d2db802702773d5d5a2d229899ee72747"]]
_IDEAL_ANSWER_FROZEN: list[Any] = [["core/ideal_overlay.py", 98812, "c84ecc19ffdccab5b0a82b861012b4534067055d"], ["core/ideal_joins.py", 80631, "fe9453ac650d629ed7690b668894919956c7188c"], ["core/serve_tabs.py", 246411, "8a9dc7b49a46c10cc6f6a1079d0916d7978a393d"], ["analysis/timeloss.py", 115768, "e1648a9af5fcc56e1274c7298464e5365715f32d"], ["analysis/track_limits.py", 31844, "2033d59cda6b7bc6600218722009496f196b2abd"], ["analysis/drivable.py", 32009, "d33bceb1dceed284ba21d04d259aba4c08043327"], ["analysis/series.py", 95498, "60ccbf40ac58a3449fcb1549ec6a6d371d299868"], ["analysis/theory.py", 81982, "1b11d9c6b108ec42e0cc7c5f31fe30502b29cc34"], ["analysis/charts.py", 22606, "3210ad2fa7247746d263062eb2e0a5260db718f2"], ["laps/facts.py", 122095, "419d40099f59ee1bc9a09014133d0cc57fc0d5f0"], ["core/ideal_reason.py", 8981, "d7cc304d2db802702773d5d5a2d229899ee72747"], ["laps/pb.py", 91102, "0ce9424f395a3bbae0aafd19d45d2eb225abf1bf"]]

_IDEAL_CHUNK_FINGERPRINT: list[Any] | None = None

#: How many disk records to keep. A chunk is ~180 kB, so this is ~36 MB at the very worst; the
#: driver's pool is 62 drives, and the sweep only ever fills what the pool holds.
IDEAL_CHUNK_FILES = 200


def ideal_chunk_enabled() -> bool:
    """Is the kept chunk on? Anything but a plain "0"/"no"/"off"/"false" is on (a typo must not
    disable it), the rule `core.warm.enabled` follows."""
    return os.environ.get(IDEAL_CHUNK_SETTING, "").strip().lower() not in ("0", "no", "off", "false")


def ideal_chunk_directory() -> Path:
    """Where the chunks live — `<project root>/.cache/ideal-chunk`, never inside a drive's folder.

    The root is `core.state`'s, so the chunk a test's Lines page keeps goes to that test run's own
    folder (measured: 12 chunk writes into the install's `.cache/ideal-chunk` before this).
    """
    if _IDEAL_CHUNK_DIRECTORY is not None:
        return Path(_IDEAL_CHUNK_DIRECTORY)
    return state.cache_directory("ideal-chunk")


def set_ideal_chunk_directory(path: str | Path | None) -> None:
    """Point the chunks somewhere else (a test) and forget what was in memory."""
    global _IDEAL_CHUNK_DIRECTORY
    _IDEAL_CHUNK_DIRECTORY = None if path is None else Path(path)
    _IDEAL_CHUNKS.clear()


def _ideal_chunk_rules() -> list[Any]:
    """What a kept chunk must say it was drawn by: the deciding modules, **by content** (v0.3.27).

    v0.3.26 used their size and mtime, and an install rewrites the app's files with the same bytes
    and a new mtime — so every kept chunk expired at every install, and the first Lines page after
    one paid the cold chunk for each drive. That is the same defect `core.verdicts` stopped paying in
    v0.3.26 (*"an install had rewritten the same four files with the same bytes and a new mtime"*),
    and now `analysis.theory._fingerprint` follows the same rule. A file's bytes are what decide the
    line; its mtime is when it was copied. Measured on `.scratch/j4/rigpool` (converted): touching
    `analysis/theory.py` and three more rule files and opening a fresh process's Lines page rebuilt
    the line (1 `build_line`), where the digest leaves the kept chunk to answer (0).
    """
    global _IDEAL_CHUNK_FINGERPRINT
    if _IDEAL_CHUNK_FINGERPRINT is None:
        # LOCAL FIX L27: the rule generation, not the files' bytes (see `IDEAL_RULES_GENERATION`)
        sources: Any = (_IDEAL_CHUNK_FROZEN if IDEAL_RULES_GENERATION == 1
                        else ["rule generation", IDEAL_RULES_GENERATION])
        _IDEAL_CHUNK_FINGERPRINT = [IDEAL_CHUNK_VERSION, sources]
    return _IDEAL_CHUNK_FINGERPRINT


def _lap_keys(folder: Path) -> list[list[Any]]:
    """This drive's lap files by name, size and mtime — a lap rewritten in place moves the key.

    `core.session._folder_key` is the *folder's* identity (its `session.json` and its stream), and a
    sweep or a conversion can rewrite a lap's bytes without touching either. The chunk quotes a lap's
    positions, so the laps it was drawn from are part of its identity too.
    """
    try:
        from laps import facts as lap_facts

        return [[path.name, *(lap_facts.fingerprint(path) or (None, None))]
                for _number, path in sorted(lap_facts.laps_of(folder).items())]
    except (OSError, TypeError, ValueError):
        return []


def _contributor_keys(folder: Path) -> list[list[Any]] | None:
    """The laps the ideal was drawn from, by fingerprint — or `None` when they are unknown.

    This replaces v0.3.26's `_pool_listing` (the *names of every folder in the pool*). The rig said
    what that cost: it records a new drive every day, one new folder moved every chunk's key, and
    every drive's first visit paid the cold chunk again — *"First visits still 4-6 s (19:55-2 6.1 s,
    20:29-2 5.5 s, 4 Dec -2 4.6 s)"* (2026-12-05, step 9). The pool is where a sector *may* come
    from; `analysis.theory` has already answered where each one *did* come from, and a folder that
    drew no sector cannot change the line. So the key names those laps only — the ones whose
    positions the drawn line quotes — and a drive the ideal does not use cannot move it.

    `None` (never a guess) when `analysis.theory` has not answered this drive's ideal in this
    process, or a contributing lap cannot be identified: the digest and the sources are written in
    the same call, so in practice one is present exactly when the other is.
    """
    from analysis import theory

    return theory.contributors(folder)


def _family_keys(folder: Path) -> list[list[Any]] | None:
    """Every drive of the asked drive's family, by its own key — what an **empty** ideal depends on.

    `analysis.theory.family` is the app's own rule for the drives one ideal question may draw from (the
    same car, track and layout); `core.session._folder_key` is a drive's identity (its `session.json`
    and its stream). A drive added to the family is the way an empty ideal becomes a real one, so it is
    part of the answer's identity; a drive of another track cannot be. `None` when a drive cannot be
    identified — a key nobody measured is not an identity (`analysis.theory.answer_digest`'s rule).
    """
    from analysis import theory
    from core.session import _folder_key, list_session_folders

    try:
        #: **the same list the ideal itself was asked over** (`ideal_overlay.report_folders`'s rule):
        #: `serve.SESSIONS_DIR` is the pool this process serves, and `theory.family` narrows it
        drives = list(theory.family(Path(folder), folders=list_session_folders(SESSIONS_DIR)))
    except (OSError, TypeError, ValueError):
        return None
    out: list[list[Any]] = []
    for drive in sorted(drives, key=lambda path: path.name):
        key = _folder_key(drive)
        if key is None:
            return None
        out.append([drive.name, *key])
    return out


def ideal_chunk_key(folder: Path | str | None, chosen: Sequence[int], *, with_ideal: bool,
                    digest: str | None, slot: str = "page",
                    contributors: Sequence[Any] | None = None) -> str | None:
    """The identity of one ideal chunk, or `None` when it must not be kept.

    **An empty ideal is an answer too** (v0.3.35, the rig's item 4). A drive with no ideal has no
    `answer_digest` either, and the digest was the chunk's identity — so nothing was kept and every ask
    rebuilt the tail (the rig's 16:04 drive: **63.82 s**, then **2.34 s**, empty both times). When there
    is no digest the key names the drive's **family** instead (`_family_keys`): the drives that could
    turn an empty ideal into a real one, each by its own folder key.

    **`contributors` is the laps the ideal was drawn from, when a caller already has them** (the kept
    ideal answer, the rig's item 7). The sweep wrote them from the answer it built, so a reader in a
    new process can build this key without asking `analysis.theory` for a digest and a source list it
    does not have. `None` asks the theory (`_contributor_keys`), which is what every caller that
    computed the answer itself does — and the two must agree, so a key made from the record is the
    same string as the key the sweep made from the live answer (a test pins that).
    """
    if folder is None:
        return None
    from core.session import _folder_key

    path = Path(folder)
    try:
        #: **`slot` is part of the identity** (v0.3.30). Two callers keep bytes here and they are no
        #: longer the same bytes: the page's tail is the fetch script that asks for the line
        #: (`"page"`), and `GET /session/<id>/ideal` answers with the line itself (`"address"`). Under
        #: one key the address handed back the page's script — 882 B where 80 kB of line belonged —
        #: and the page drew no ideal at all.
        named = list(contributors) if contributors is not None else _contributor_keys(path)
        body = [_ideal_chunk_rules(), str(path), _folder_key(path), _lap_keys(path),
                [int(number) for number in chosen], bool(with_ideal), digest,
                named, str(slot)]
        if not digest:
            family = _family_keys(path)
            if family is None:
                return None                 # nothing measured to name the empty answer by
            body.append(["no ideal", family])
        return hashlib.sha1(json.dumps(body, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    except (OSError, TypeError, ValueError):
        return None



def _ideal_chunk_file(key: str) -> Path:
    return ideal_chunk_directory() / f"{key}.json"


def _stored_ideal_chunk(key: str) -> str | None:
    """The chunk kept for `key`, when a record for this identity and this build is on disk."""
    try:
        record = json.loads(_ideal_chunk_file(key).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or record.get("v") != IDEAL_CHUNK_VERSION:
        return None
    if record.get("key") != key or record.get("rules") != _ideal_chunk_rules():
        return None
    chunk = record.get("chunk")
    return chunk if isinstance(chunk, str) else None


def _keep_ideal_chunk(key: str, text: str) -> None:
    """Keep one chunk in memory and on disk — never fatal: a cache that cannot be written is a slow
    page, not a page that fails (`core.verdicts`' own rule)."""
    _IDEAL_CHUNKS.put(key, text)
    directory = ideal_chunk_directory()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        record = {"v": IDEAL_CHUNK_VERSION, "key": key, "rules": _ideal_chunk_rules(),
                  "chunk": text}
        temporary = _ideal_chunk_file(key).with_suffix(".tmp")
        temporary.write_text(json.dumps(record), encoding="utf-8")
        os.replace(temporary, _ideal_chunk_file(key))
    except OSError:
        return
    try:                                        # a bounded store: the oldest records give way
        records = sorted(directory.glob("*.json"), key=lambda path: path.stat().st_mtime)
        for old in records[:max(0, len(records) - IDEAL_CHUNK_FILES)]:
            old.unlink()
    except OSError:
        pass


#: The slot an **empty** ideal answer is kept under — its own, so it can never collide with a page's
#: bytes or the address's line.
NO_IDEAL_SLOT = "no-ideal"


def no_ideal_key(folder: Path | str | None) -> str | None:
    """The identity of **"this drive has no ideal"** — the answer, not the page (v0.3.35).

    The rig's item 4: `/ideal` on the 16:04 drive answered **63.82 s**, then **2.34 s**, empty both
    times, because an empty answer had no identity to be kept under (`answer_digest` is `None` when
    there is no answer). What the emptiness is a function of is the drive, its laps and every drive of
    its **family** — a drive recorded on the same car, track and layout is what turns it into a real
    ideal — and the modules that decide the sentence (`IDEAL_CHUNK_RULES`, which now names
    `core/ideal_reason.py`). `None` when the family cannot be identified: a question nobody measured is
    not an identity.
    """
    if folder is None:
        return None
    return ideal_chunk_key(folder, (), with_ideal=True, digest=None, slot=NO_IDEAL_SLOT)


def stored_no_ideal(folder: Path | str | None) -> str | None:
    """The kept sentence for a drive with no ideal, or `None` when this question has not been answered.

    `""` is an answer too (a drive whose reason has no words): the difference between it and `None` is
    the difference between "asked and empty" and "not asked".
    """
    key = no_ideal_key(folder)
    if key is None:
        return None
    kept = _IDEAL_CHUNKS.get(key)
    if kept is not None:
        return kept
    stored = _stored_ideal_chunk(key)
    if stored is not None:
        _IDEAL_CHUNKS.put(key, stored)
    return stored


def keep_no_ideal(folder: Path | str | None, sentence: str) -> None:
    """Keep "this drive has no ideal" — memory and disk, under the same rules as every kept answer."""
    key = no_ideal_key(folder)
    if key is not None:
        _keep_ideal_chunk(key, sentence)


# ------------------------------------------------------------------------------------------------
# the ideal's own answer, kept beside the drive's verdicts (the rig's item 7)
# ------------------------------------------------------------------------------------------------
# The rig's item 7 is one number: **Lines 0.76 s first visit, 0.98 s second**, on a quiet PC, and the
# walk this section removes was 0.071 s of a 0.165 s warm render here (`ideal_plan` →
# `ideal_overlay.ideal_lap` → `analysis.theory.theoretical_best`, per drive, on every visit). It is the
# same shape of fault as the verdicts' before A2 and the empty ideal's before v0.3.35: an answer that
# is a function of the drive, its laps and the rules was worked out again on every ask because it was
# only kept in this process' memory (`theory.LAST_ANSWER`).
#
# So the answer itself is kept, in the drive's own container (`laps.factstore`, kind `IDEAL`, under
# lap `0` — one record per drive, replaced when its identity moves, so no key ever leaves an empty
# folder behind):
#
#   {"digest": <analysis.theory.answer_digest>, "contributors": <analysis.theory.contributors>,
#    "lean": true}
#
# The stamp it is stored under is the question's identity, and it is `laps.facts`'s rule and not a new
# one: the drive's own `session.json` and stream (`core.session._folder_key`), each of its lap files
# by size and mtime (`_lap_keys`), the modules that decide the answer (`IDEAL_ANSWER_RULES`, which is
# `IDEAL_CHUNK_RULES` plus `laps/pb.py` — the file that decides *which laps may be compared*, and so
# is part of what the digest means), and a version of its own. A lap added or rewritten, a drive
# renamed, a rule file changed: a miss, and the sweep redoes it.
#
# **Read only when the answer is fresh in the fullest sense this build can check**: the stamp must
# match *and* every lap the answer was drawn from must still be the file it was (`_contributors_stand`
# — the same size-and-mtime rule, one `stat` per contributing lap, eight on the rig's Nordschleife).
# That is the half the stamp cannot see: a lap in *another* drive of the family, rewritten in place,
# changes the ideal without touching this drive at all.
#
# **The sweep writes it, a page never does** (the person's ruling: *"made during warm-up, not on the
# first visit"*). `core.warm._build_one` already asks `ideal_overlay.ideal_lap` for every drive it
# reaches — the digest and the sources are in hand at that moment — so it keeps them there
# (`keep_ideal_answer`), and `ideal_chunk` re-keeps them when the sweep itself has just rebuilt a
# chunk. A page reads the record and writes only the chunk it always wrote.
IDEAL_ANSWER_VERSION = 1

#: The lap number the drive-level record sits under. No lap is numbered 0, and `laps.facts` writes
#: its own kinds per lap number, so the two cannot collide (`_replace_many` keeps every other kind's
#: bytes as they stand).
IDEAL_ANSWER_LAP = 0

#: The modules that decide the kept answer: the chunk's own list, plus `laps/pb.py`.
IDEAL_ANSWER_RULES = IDEAL_CHUNK_RULES + ("laps/pb.py",)

_IDEAL_ANSWER_FINGERPRINT: list[Any] | None = None


def _ideal_answer_rules() -> list[Any]:
    """What a kept answer must say it was made by: the deciding modules, **by content** (v0.3.27).

    `_ideal_chunk_rules`' own rule, with `laps/pb.py` added: `IDEAL_CHUNK_RULES` names what draws the
    line, and the digest also depends on `laps.pb.identity`/`qualifying`/`condition_key` — the rule for
    which laps may be compared at all. A file's bytes decide the answer; its mtime is when it was
    copied, so an install that rewrites the same bytes with a new date expires nothing.
    """
    global _IDEAL_ANSWER_FINGERPRINT
    if _IDEAL_ANSWER_FINGERPRINT is None:
        # LOCAL FIX L27: the rule generation, not the files' bytes (see `IDEAL_RULES_GENERATION`)
        sources: Any = (_IDEAL_ANSWER_FROZEN if IDEAL_RULES_GENERATION == 1
                        else ["rule generation", IDEAL_RULES_GENERATION])
        _IDEAL_ANSWER_FINGERPRINT = [IDEAL_ANSWER_VERSION, sources]
    return _IDEAL_ANSWER_FINGERPRINT


def ideal_answer_stamp(folder: Path | str | None) -> str | None:
    """The identity of one drive's kept ideal answer, or `None` when it cannot be named.

    The drive (`core.session._folder_key`: its `session.json` and its stream), its laps by size and
    mtime (`_lap_keys`), the rules that decide the answer, and this store's version. A drive that
    cannot be identified answers `None` — a record nobody measured is not an identity, the rule
    `ideal_chunk_key` follows.
    """
    if folder is None:
        return None
    from core.session import _folder_key

    path = Path(folder)
    try:
        key = _folder_key(path)
        if key is None:
            return None
        body = [_ideal_answer_rules(), str(path), list(key), _lap_keys(path)]
        return hashlib.sha1(json.dumps(body, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    except (OSError, TypeError, ValueError):
        return None


def ideal_answer_container(folder: Path | str | None) -> Path | None:
    """Where one drive's records live: the container `laps.facts` already keeps for it.

    `laps.facts.drive_identity` names the store folder after the drive's identity (v0.3.35), and the
    record is one more kind in that file — so it goes when the drive goes, it is carried by Export
    with the rest of the drive's answers, and it can never leave an empty folder behind when its key
    moves (the rig's item 8, four thousand of them).
    """
    if folder is None:
        return None
    try:
        from laps import facts as lap_facts

        return factstore.container_path(lap_facts.directory() / lap_facts.drive_identity(Path(folder)))
    except (OSError, TypeError, ValueError):
        return None


def _contributors_shape(contributors: Any) -> bool:
    """Is this `[[drive, lap, size, mtime], …]`, as `analysis.theory.contributors` writes it?"""
    if not isinstance(contributors, list) or not contributors:
        return False
    for item in contributors:
        if not isinstance(item, (list, tuple)) or len(item) != 4:
            return False
        try:
            int(item[1]), int(item[2]), int(item[3])
        except (TypeError, ValueError):
            return False
        if not isinstance(item[0], str) or not item[0]:
            return False
    return True


def _contributors_stand(contributors: Sequence[Any], driver_key: str) -> bool:
    """Are every one of the laps the answer was drawn from still the file the record names, and still
    the same driver's (`driver_key`, `core.driver.key` of the drive that is asked about)?

    One `stat` per contributing lap and no lap is read. A folder that cannot be listed, a lap that is
    gone and a lap that was rewritten all answer `False`: the answer a record holds is then not the
    answer the theory would give now, and the sweep redoes it. So does a drive that was given another
    driver's name since: its sectors are not part of this driver's ideal lap any more.
    """
    from core.session import list_session_folders
    from laps import facts as lap_facts

    try:
        by_name = {Path(other).name: Path(other) for other in list_session_folders(SESSIONS_DIR)}
    except (OSError, TypeError, ValueError):
        return False
    for item in contributors:
        folder = by_name.get(str(item[0]))
        if folder is None or core_driver.key(folder) != driver_key:
            return False
        try:
            path = lap_facts.laps_of(folder).get(int(item[1]))
            here = None if path is None else lap_facts.fingerprint(path)
        except (OSError, TypeError, ValueError):
            return False
        if here is None or (int(here[0]), int(here[1])) != (int(item[2]), int(item[3])):
            return False
    return True


#: The slot an **"the ideal cannot be drawn here"** answer is kept under — the rule `NO_IDEAL_SLOT`
#: follows, one step later: a drive with no ideal at all is already free (`stored_no_ideal`), and a
#: drive whose ideal exists but whose line cannot be drawn here cost the theory **and the drive's
#: whole report** on every ask before this. The answer is a function of the ideal (its digest and the
#: laps it was drawn from — the kept answer's own identity) and of the drive, so it is keyed on
#: exactly those and on nothing else: a new ideal, a rewritten lap or a new build expires it.
NO_LINE_SLOT = "no-line"


def no_line_key(folder: Path | str | None, answer: dict[str, Any] | None) -> str | None:
    """The identity of "this drive's ideal has no line here", from a kept ideal answer."""
    if folder is None or not isinstance(answer, dict):
        return None
    digest = answer.get("digest")
    if not isinstance(digest, str) or not digest:
        return None
    return ideal_chunk_key(folder, (), with_ideal=True, digest=digest, slot=NO_LINE_SLOT,
                           contributors=list(answer.get("contributors") or []))


def stored_no_line(folder: Path | str | None, answer: dict[str, Any] | None) -> str | None:
    """The kept sentence for "no line can be drawn here", or `None` when it was never answered."""
    key = no_line_key(folder, answer)
    if key is None:
        return None
    kept = _IDEAL_CHUNKS.get(key)
    if kept is not None:
        return kept
    stored = _stored_ideal_chunk(key)
    if stored is not None:
        _IDEAL_CHUNKS.put(key, stored)
    return stored


def keep_no_line(folder: Path | str | None, answer: dict[str, Any] | None) -> None:
    """Keep "no line can be drawn here" — the same store and the same rules as every kept answer."""
    key = no_line_key(folder, answer)
    if key is not None:
        _keep_ideal_chunk(key, "")


class IdealAnswer:
    """The kept ideal answer, as a **marker**: *"this drive has an ideal, and this is its identity"*.

    `core.serve_tabs.ideal_plan` answers with one of these instead of a `TheoreticalBest` when the
    plan came from the drive's container rather than from `analysis.theory`. It carries the record
    and nothing else — no sectors, no time — so nothing can splice a line from it by accident: the
    one caller that needs the line (`core.serve.session_ideal_fragment`) asks the theory when the
    chunk the record names is not on disk, and that ask is `ideal_plan(..., stored=False)`'s.

    It is a class and not a `dict` because the distinction matters: a `Theory.TheoreticalBest` and a
    record are not interchangeable, and a marker that merely looked like one would fail somewhere
    far from here.
    """

    __slots__ = ("record",)

    def __init__(self, record: dict[str, Any]) -> None:
        self.record = dict(record)

    @property
    def digest(self) -> str | None:
        return self.record.get("digest")

    @property
    def contributors(self) -> list[Any]:
        return list(self.record.get("contributors") or [])

    def __repr__(self) -> str:                     # a page log line has to be readable
        return f"IdealAnswer(digest={self.digest!r})"


def read_ideal_answer(folder: Path | str | None) -> tuple[str, dict[str, Any]] | None:
    """The record **as it is stored**, with its stamp — no question asked about either.

    `stored_ideal_answer` is the *reader*: it answers only a record whose identity this build agrees
    with. This is the *inspector*, for `tools/ideal_store.py --verify` and for anything that has to
    say **why** a record is not being used (its stamp moved, or the answer it names is not the answer
    the theory gives now) rather than just "not this one".
    """
    container = ideal_answer_container(folder)
    if container is None:
        return None
    got = factstore.load(container, kind=factstore.IDEAL, lap=IDEAL_ANSWER_LAP)
    if got is None:
        return None
    stamp, record = got
    return (stamp, record) if isinstance(record, dict) else None


def stored_ideal_answer(folder: Path | str | None, *, check: bool = True) -> dict[str, Any] | None:
    """The kept answer for this drive's ideal, or `None` when this question has not been answered.

    The shape is the record's (`{"digest", "contributors", "lean"}`) and nothing is guessed: a stamp
    that moved, a record that is not `lean`, a digest that is not a string, sources that are not the
    shape `analysis.theory.contributors` writes, or a contributing lap that is no longer the file the
    record names (`check=False` skips that last walk, which a tool comparing digests does not need).
    """
    stamp = ideal_answer_stamp(folder)
    container = ideal_answer_container(folder)
    if stamp is None or container is None:
        return None
    got = factstore.load(container, kind=factstore.IDEAL, lap=IDEAL_ANSWER_LAP)
    if got is None:
        return None
    stored, record = got
    if stored != stamp or not isinstance(record, dict):
        return None
    if record.get("lean") is not True:
        return None
    digest = record.get("digest")
    if not isinstance(digest, str) or not digest:
        return None
    contributors = record.get("contributors")
    if not _contributors_shape(contributors):
        return None
    if check and not _contributors_stand(contributors, core_driver.key(folder)):
        return None
    return record


def may_keep_ideal_answer() -> bool:
    """May this thread write the record? **The sweep may, a page may not** (the person's ruling).

    The sweep's own mark is `core.warm.in_sweep` — the same one that makes `serving_page` a no-op
    inside `_warm_page` — and a page's is `core.session.stored_only`, which every page render and
    every page chunk takes. Both are asked: a record written from a page would be a record written
    on the first visit, which is the thing this store exists not to do.
    """
    from core import warm
    from core.session import stored_only_now

    if stored_only_now():
        return False
    try:
        return warm.in_sweep()
    except Exception:                          # a build without the sweep keeps no answer
        return False


def keep_ideal_answer(folder: Path | str | None, *, record: dict[str, Any] | None = None) -> bool:
    """Put this drive's ideal answer in its container — from the theory's own last answer.

    `record=None` reads the answer this **process** last computed (`analysis.theory.answer_digest`
    and `.contributors`, both written by `theoretical_best` where the numbers are), which is what the
    sweep has in hand after `ideal_overlay.ideal_lap`. Nothing is kept unless both halves are known: a
    digest without the laps it was drawn from cannot be checked against a rewritten lap, and a record
    that cannot be checked is a record a page would trust for ever.
    """
    from analysis import theory

    path = Path(folder)
    if record is None:
        digest = theory.answer_digest(path)
        contributors = theory.contributors(path)
        if not digest or not _contributors_shape(contributors):
            return False
        record = {"digest": str(digest), "contributors": contributors, "lean": True}
    elif not isinstance(record, dict) or record.get("lean") is not True:
        return False
    stamp = ideal_answer_stamp(path)
    container = ideal_answer_container(path)
    if stamp is None or container is None:
        return False
    #: **a record that already says this is not written again** (the rig's item 1: *"a restart must
    #: write nothing"*). `factstore.replace` lays the whole container out afresh and `os.replace`s it,
    #: so writing an unchanged answer would move the file's date on every start and make the drive look
    #: changed to everything that reads dates — the sweep reaches every drive on every pass, so this is
    #: the difference between "an install rewrites no answer" and 86 containers a start.
    existing = stored_ideal_answer(path)
    if existing is not None and (existing.get("digest") == record.get("digest")
                                and list(existing.get("contributors") or [])
                                == list(record.get("contributors") or [])):
        return True
    return factstore.replace(container, factstore.IDEAL, IDEAL_ANSWER_LAP, stamp, record)


def forget_ideal_answer(folder: Path | str | None) -> bool:
    """Drop this drive's kept ideal answer and nothing else of its container."""
    container = ideal_answer_container(folder)
    if container is None or not container.exists():
        return False
    return factstore.forget(container, kind=factstore.IDEAL, lap=IDEAL_ANSWER_LAP) > 0


def ideal_chunk(tail: "Any", folder: Path | str | None, chosen: Sequence[int], *,
                with_ideal: bool, slot: str = "page",
                answer: dict[str, Any] | None = None) -> str:
    """The Lines page's second half — the ideal line — kept under what it is a function of (G54).

    `tail` is the page's own closure (`core.serve_tabs.lines_body_parts`) and is called only on a
    miss, so a miss costs exactly what the page cost before this existed. The answer is never
    *changed*: a hit is the same bytes the same inputs produced, which is why every page test that
    compares bytes still compares the same page.

    **`answer` is the kept ideal answer** (`stored_ideal_answer`, the rig's item 7): the digest and
    the laps the ideal was drawn from, read from the drive's container instead of asked of
    `analysis.theory` in this process. On a hit that is the whole of the work — no theory walk, no
    line — which is the point: a browser that comes back to the page in a new process answered
    without rebuilding the ideal. On a miss `tail` runs, and it is `tail`'s caller that asks the
    theory (`core.serve.session_ideal_fragment`); the chunk is then kept under the key the **live**
    answer names, exactly as before, and the sweep re-keeps the record when it is the sweep.
    """
    if not with_ideal or folder is None or not ideal_chunk_enabled():
        return tail()
    from analysis import theory

    if answer is None:
        #: the caller computed the answer itself in this process: the digest is *its* last answer's
        digest, sources = theory.answer_digest(folder), None
    else:
        digest = str(answer.get("digest") or "") or None
        sources = list(answer.get("contributors") or [])
    key = ideal_chunk_key(folder, chosen, with_ideal=with_ideal, digest=digest,
                          slot=slot, contributors=sources)
    if key is None:
        return tail()                                  # no measured ideal identity: keep nothing
    kept = _IDEAL_CHUNKS.get(key)
    if kept is not None:
        return kept
    stored = _stored_ideal_chunk(key)
    if stored is not None:
        _IDEAL_CHUNKS.put(key, stored)
        return stored
    text = tail()
    #: **the answer may have appeared while the tail was built** (v0.3.35): a page that draws the ideal
    #: computes it inside `tail()`, so a digest this call began without may exist by now. The chunk is
    #: kept under the key that names **that** answer — and when the answer is still empty the two keys
    #: are the same, which is the case the rig's 16:04 drive needed.
    after = ideal_chunk_key(folder, chosen, with_ideal=with_ideal,
                            digest=theory.answer_digest(folder), slot=slot)
    if text:
        #: an empty answer is kept under its own slot (`NO_LINE_SLOT`, `NO_IDEAL_SLOT`), never here:
        #: a page's bytes are the line, and `""` under the address's key would be indistinguishable
        #: from a chunk that was never written
        _keep_ideal_chunk(after or key, text)
    #: and the drive keeps the answer itself, when it is the sweep that has just built it (never a
    #: page: `may_keep_ideal_answer`). The record and the chunk are then both on disk, so the next
    #: process' first visit is a hit and asks the theory nothing.
    if may_keep_ideal_answer():
        try:
            keep_ideal_answer(folder)
        except Exception:                  # a record that cannot be written is a slow page, not a lost one
            pass
    return text


@app.get("/session/{session_id}/ideal", response_class=HTMLResponse)
def session_ideal_route(session_id: str, lap: int | None = None, laps: str | None = None) -> str:
    """The Lines tab's ideal line **on its own address** — the page's second half, and only that.

    v0.3.30. The page already sends the line after the shell (`core.serve.session_page_parts`,
    design §3 D), so the browser never waits for it. What did not exist is a way to ask for the line
    by itself, and three things needed one:

    * **the rig's measurement.** The specification's item 4 is "a page timed cold while the warm-up runs";
      with this address the line's own cost can be timed with the page out of the way, on the drive
      and the pool the rig is looking at (`curl -w '%{time_total}' …/ideal`);
    * **the sweep** (`core.warm._warm_page`): it used to render the whole Lines page and throw
      everything but this half away, on the machine the driver was about to open a page on. It asks
      this now, and the chunk it keeps is the same chunk the page reads;
    * **a page whose second half never arrived** — the server was restarted mid-build, or the
      connection was cut. `GET` it again; the kept chunk answers without rebuilding the line.

    It is a **read**, in the same sense the page is: `GET` only, nothing deleted or written but the
    ideal chunk a page would have written anyway (`serve.ideal_chunk`). The arguments are the page's
    own and only these two — which laps are ticked (`laps`) and which lap is in view (`lap`) — because
    they are what the second half is a function of; so the same URL string asks for the same bytes
    the page's second half carried. (`?withpb=1` is not one of them: the page merges the all-time
    best into the payload *before* its second half, so that page's half carries one more line than
    this address does. The ideal's own entry is the same object either way.)
    """
    if _build_elsewhere():                              # LOCAL FIX L77
        return _ideal_from_worker(session_id, lap=lap, laps=laps)
    return session_ideal_fragment(session_id, lap=lap, laps=laps)


@app.get("/session/{session_id}/sheet", response_class=HTMLResponse)
def session_sheet_route(session_id: str, lap: int | None = None) -> HTMLResponse:
    """The printable A4 track sheet of one drive (`core/track_sheet.py`): one lap, one page."""
    from core import track_sheet
    from core.session import one_walk, stored_only

    folder = _session_folder(session_id)
    try:
        # the same rule as the session tabs: a page answers from the stored record, never while the
        # sweep is building one (one walk over the sessions folder for the render)
        with one_walk(), stored_only("the track sheet"):
            report = analysis_report(session_id)
        return HTMLResponse(track_sheet.sheet_page(folder, report=report, lap=lap))
    except track_sheet.SheetError as exc:
        return HTMLResponse(track_sheet.refusal_page(session_id, str(exc)), status_code=404)


@app.get("/session/{session_id}/report.html")
def session_report_file_route(session_id: str, lap: int | None = None) -> Response:
    """The drive's Report as one self-contained offline HTML file, for the chosen lap.

    The driver clicks **Save this report as one file** on the Report tab; the browser saves the
    bytes under the name in `Content-Disposition`. The payload is the phone report's own
    (`core.phone_report`), so the numbers are the Report tab's; in the app's own window it is
    built by `core.phone_report_worker` — a process of its own — so a cold ideal lap never runs
    inside the window that records. A drive still being recorded is refused with a sentence (409),
    as the phone report refuses it; a build that fails answers a page of its own that says so, and
    is never served as a file.
    """
    from core import phone_report, report_file

    folder = _session_folder(session_id)
    if (folder / "session.inprogress").exists():
        # the phone report's own rule: the report is a finished drive's answer, and a drive being
        # recorded now still changes at every lap
        return HTMLResponse(report_file.refusal_page(
            "this drive is still being recorded: the report file is for a finished drive, and it "
            "can be saved once the drive has closed."), status_code=409)
    try:
        if _STARTED_BY_MAIN:
            payload = phone_report.build_elsewhere(folder, sessions_dir=SESSIONS_DIR, lap=lap)
        else:
            payload = phone_report.build(folder, sessions_dir=SESSIONS_DIR, lap=lap)
    except Exception as exc:            # a failure is said, never an empty or partial file
        sentence = (f"the report file could not be built for this drive: "
                    f"{type(exc).__name__}: {exc}")
        return HTMLResponse(report_file.refusal_page(sentence), status_code=503)
    name = report_file.filename(payload)
    return Response(content=report_file.page(payload),
                    media_type="text/html; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------------------------------------
# The picture under the line (`core/satellite.py`): pictures downloaded once per track when the
# driver asks (satellite, sharp aerial pieces or a single aerial picture), a picture the driver
# loads from the PC, the marks that place it, the remembered choice and the bytes served to the
# browser. The only network calls in this group are inside `satellite.download`, run by a POST
# when the driver presses a button — no page render reaches a map service.
# ---------------------------------------------------------------------------------------------
def _session_track(folder: Path) -> tuple[object, object, object]:
    """The game, track and layout a drive's own record states — the picture's key, nothing more."""
    try:
        meta = read_json(folder / "session.json") or {}
    except Exception:
        meta = {}
    return meta.get("game"), meta.get("track"), meta.get("layout")


def _picture_response(data: bytes, v: str = "") -> Response:
    """Serve picture bytes with the media type the bytes themselves are, never the record's word.

    The browser may keep them when `v` is the bytes' own mark, not the record's: another window may
    have changed the picture in between.
    """
    keep = bool(v) and hashlib.sha256(data).hexdigest()[:16] == v
    media = "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
    return Response(content=data, media_type=media,
                    headers={"Cache-Control": ("private, max-age=31536000, immutable" if keep
                                               else "no-store"),
                             "X-Content-Type-Options": "nosniff"})


def _picture_problem(sentence: str, status_code: int = 404) -> Response:
    return Response(content=sentence.encode("utf-8"), status_code=status_code,
                    media_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-store"})


@app.get("/session/{session_id}/map-picture", response_class=HTMLResponse)
def session_map_picture_route(session_id: str) -> HTMLResponse:
    """The picture page: what exists for the track, its MB, download, own picture, marks."""
    from core import satellite

    folder = _session_folder(session_id)
    try:
        with one_walk(), stored_only("the picture page"):
            report = analysis_report(session_id)
        return HTMLResponse(satellite.mark_page_html(folder, report, session_id=session_id))
    except HTTPException:
        raise
    except Exception:
        return HTMLResponse(satellite.refusal_page(
            session_id, "the picture page could not be built for this drive; open the drive's "
                        "Lines tab and try again"), status_code=500)


@app.get("/session/{session_id}/map-picture/image/{kind}")
def session_map_picture_kind_image(session_id: str, kind: str, v: str = "") -> Response:
    """One kind's picture bytes, from the cache under the state root. Never a made-up image.

    `v` is the picture's own fingerprint: with it the browser may keep the picture, so coming back
    to the page does not read megabytes again. Another picture has another address.
    """
    from core import satellite

    folder = _session_folder(session_id)
    game, track, layout = _session_track(folder)
    info = satellite.picture_meta(game, track, layout, kind)
    meta = info.get("meta") if kind in satellite.KINDS else None
    if not meta:
        sentence = (info.get("problem")
                    or "this track has no picture of that kind; download one or load your own")
        return _picture_problem(sentence)
    path = satellite.picture_path(str(info["key"]), kind, meta)
    try:
        data = path.read_bytes()
    except OSError:
        return _picture_problem("the picture file could not be read; download it again")
    return _picture_response(data, v)


@app.get("/session/{session_id}/map-picture/tile/{kind}/{index}")
def session_map_picture_tile(session_id: str, kind: str, index: int, v: str = "") -> Response:
    """One sharp aerial piece from the cache under the state root; no network, no image library."""
    from core import satellite

    folder = _session_folder(session_id)
    game, track, layout = _session_track(folder)
    if kind != "aerial":
        return _picture_problem("only the aerial picture has sharp pieces")
    info = satellite.picture_meta(game, track, layout, kind, pieces=False)
    meta = info.get("meta")
    if not meta:
        return _picture_problem(info.get("problem")
                                or "this track has no aerial picture; download one first")
    tiles = meta.get("tiles")
    if meta.get("kind") != "tiles" or not isinstance(tiles, list):
        return _picture_problem("this track has the older single aerial picture, not sharp "
                                "pieces; download the sharp aerial close-up to get them")
    if index < 0 or index >= len(tiles):
        return _picture_problem(f"piece {index} is not in this track's aerial picture")
    tile = tiles[index] if isinstance(tiles[index], dict) else {}
    name = str(tile.get("file") or "")
    if not satellite.plain_name(name):
        return _picture_problem("the picture record names no usable piece file; download the "
                                "aerial picture again")
    path = satellite.kind_directory(str(info["key"]), "aerial") / name
    try:
        data = path.read_bytes()
    except OSError:
        return _picture_problem("the sharp piece is missing from the cache; download the aerial "
                                "picture again")
    try:
        recorded = int(tile.get("bytes"))
    except (TypeError, ValueError):
        recorded = -1
    if recorded != len(data):
        return _picture_problem("the sharp piece in the cache does not match its record; download "
                                "the aerial picture again")
    return _picture_response(data, v)


@app.get("/session/{session_id}/map-picture/image")
def session_map_picture_image(session_id: str, v: str = "") -> Response:
    """The v0.4.9 picture address: `v` names the picture by its mark, whichever kind carries it.

    With no mark it serves the remembered choice's picture when there is one, otherwise the first
    picture this track has, never cached. It keeps old caches and links working.
    """
    from core import satellite

    folder = _session_folder(session_id)
    game, track, layout = _session_track(folder)
    state = satellite.pictures_state(game, track, layout)
    key = str(state["key"])
    kinds = state["kinds"]
    if v:
        for kind in satellite.KINDS:
            st = kinds[kind]
            meta = st.get("meta") if st.get("present") else None
            if meta and satellite.fingerprint(meta) == v:
                path = satellite.picture_path(key, kind, meta)
                try:
                    return _picture_response(path.read_bytes(), v)
                except OSError:
                    break
    choice = state.get("choice") or satellite.DEFAULT_CHOICE
    order: list[str] = []
    if choice == "own":
        order.append("driver")
    elif choice in ("satellite", "aerial"):
        order.append(choice)
    order.extend(kind for kind in ("driver", "aerial", "satellite") if kind not in order)
    meta = None
    kind = None
    for candidate in order:
        st = kinds[candidate]
        if st.get("present") and st.get("meta"):
            meta = st["meta"]
            kind = candidate
            break
    if meta is None or kind is None:
        problem = next((str(kinds[k]["problem"]) for k in satellite.KINDS
                        if kinds[k].get("problem")), "")
        return _picture_problem(problem or "this track has no picture; download one or load your own")
    path = satellite.picture_path(key, kind, meta)
    try:
        data = path.read_bytes()
    except OSError:
        return _picture_problem("the picture file could not be read; download it again")
    return _picture_response(data)


@app.post("/session/{session_id}/map-picture/download")
def map_picture_download(session_id: str, kind: str = "satellite",
                         lap: int | None = None) -> JSONResponse:
    """Download this track's picture once — the driver's click is the only caller."""
    from core import satellite

    folder = _session_folder(session_id)
    with one_walk(), stored_only("the map picture"):
        report = analysis_report(session_id)
    try:
        meta = satellite.download(report.get("game"), report.get("track"), report.get("layout"),
                                  folder, kind=kind, lap=lap,
                                  track_length_m=report.get("track_length_m") or None,
                                  sharp=True if kind == "aerial" else None)
    except satellite.PictureError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=409,
                            headers={"Cache-Control": "no-store"})
    except OSError as exc:
        return JSONResponse({"detail": f"the picture could not be kept on this PC: "
                                       f"{exc.strerror or exc}; nothing was saved"},
                            status_code=500, headers={"Cache-Control": "no-store"})
    shown = "is now under the line"
    try:
        satellite.write_choice(report.get("game"), report.get("track"), report.get("layout"), kind)
    except (satellite.PictureError, OSError):
        shown = f"is on this PC; choose {kind} on the Lines tab to see it"
    image = meta.get("image") or {}
    total = int(meta.get("total_bytes") or image.get("bytes") or 0)
    tiles = len(meta.get("tiles") or [])
    if meta.get("was_kept"):
        sentence = ("the picture is back under the line; it was still on this PC, so nothing was "
                    "downloaded")
    elif meta.get("was_present"):
        sentence = "the picture is already under the line; nothing was downloaded"
    else:
        name = "satellite" if kind == "satellite" else "aerial"
        sentence = f"the {name} picture was downloaded and {shown}"
        if tiles:
            sentence += f" ({tiles} sharp pieces, {total / 1048576.0:.1f} MB)"
    return JSONResponse(
        {"ok": True, "kind": kind, "sentence": sentence,
         "attribution": meta.get("attribution"), "bytes": total,
         "width": image.get("width"), "height": image.get("height"), "tiles": tiles,
         "estimate_bytes": meta.get("estimate_bytes"),
         "fit": (meta.get("fit") or {}).get("residual_m")},
        headers={"Cache-Control": "no-store"})


@app.post("/session/{session_id}/map-picture/upload")
async def map_picture_upload(session_id: str, request: Request) -> JSONResponse:
    """Keep a picture the driver loaded from this PC — the raw image bytes, PNG or JPEG."""
    from core import satellite

    folder = _session_folder(session_id)
    game, track, layout = _session_track(folder)
    try:
        limit = int(request.headers.get("content-length") or 0)
    except ValueError:
        limit = 0
    if limit > satellite.MAX_DRIVER_BYTES:
        return JSONResponse({"detail": f"the picture is larger than "
                                       f"{satellite.MAX_DRIVER_BYTES // (1024 * 1024)} MB; nothing "
                                       "was saved"}, status_code=413)
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > satellite.MAX_DRIVER_BYTES:
            return JSONResponse({"detail": f"the picture is larger than "
                                           f"{satellite.MAX_DRIVER_BYTES // (1024 * 1024)} MB; "
                                           "nothing was saved"}, status_code=413)
        chunks.append(bytes(chunk))
    try:
        from fastapi.concurrency import run_in_threadpool

        meta = await run_in_threadpool(satellite.store_upload, game, track, layout, b"".join(chunks))
    except satellite.PictureError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=409,
                            headers={"Cache-Control": "no-store"})
    except OSError as exc:
        return JSONResponse({"detail": f"the picture could not be kept on this PC: "
                                       f"{exc.strerror or exc}; nothing was saved"},
                            status_code=500, headers={"Cache-Control": "no-store"})
    return JSONResponse(
        {"ok": True, "sentence": "your picture is loaded; now mark three places on it",
         "width": meta["image"]["width"], "height": meta["image"]["height"]},
        headers={"Cache-Control": "no-store"})


@app.post("/session/{session_id}/map-picture/fit")
def map_picture_fit(session_id: str, body: dict = Body(...)) -> JSONResponse:
    """Place the driver's picture under the line from the places marked on it and on the line."""
    from core import satellite

    folder = _session_folder(session_id)
    game, track, layout = _session_track(folder)
    pairs = (body or {}).get("pairs")
    if not isinstance(pairs, list):
        return JSONResponse({"detail": "the marks did not arrive as a list of places; nothing was "
                                       "saved"}, status_code=400)
    try:
        meta = satellite.fit_marks(game, track, layout, pairs)
    except satellite.PictureError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=409,
                            headers={"Cache-Control": "no-store"})
    except OSError as exc:
        return JSONResponse({"detail": f"the marks could not be kept on this PC: "
                                       f"{exc.strerror or exc}; nothing was saved"},
                            status_code=500, headers={"Cache-Control": "no-store"})
    return JSONResponse(
        {"ok": True, "sentence": (meta.get("fit") or {}).get("sentence") or "saved",
         "residual_m": (meta.get("fit") or {}).get("residual_m")},
        headers={"Cache-Control": "no-store"})


@app.post("/session/{session_id}/map-picture/remove")
def map_picture_remove(session_id: str, kind: str | None = None,
                       seen: str | None = None) -> JSONResponse:
    """Take one picture kind off the map; a downloaded one stays kept on this PC."""
    from core import satellite

    folder = _session_folder(session_id)
    game, track, layout = _session_track(folder)
    try:
        removed = satellite.remove_picture(game, track, layout, kind=kind, seen=seen or None)
    except satellite.PictureError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=409)
    except OSError as exc:
        return JSONResponse({"detail": f"the picture could not be removed: {exc.strerror or exc}"},
                            status_code=500)
    if not removed:
        return JSONResponse({"detail": "this track has no picture to remove"}, status_code=404)
    if kind in ("satellite", "aerial") and satellite.pictures_state(game, track, layout)["kinds"][kind]["kept"]:
        sentence = (f"the {kind} picture was taken off the map; it is kept on this PC, so putting it back "
                    "downloads nothing")
    else:
        sentence = "the picture was removed"
    return JSONResponse({"ok": True, "sentence": sentence}, headers={"Cache-Control": "no-store"})


@app.post("/session/{session_id}/map-picture/choice")
async def map_picture_choice(session_id: str, request: Request) -> Response:
    """Remember the Lines page's picture choice for this track under the state root.

    A plain form posts `kind` and is sent back to the Lines tab; a script may send JSON and gets
    JSON back. Satellite is the default and first; aerial is refused where none is listed.
    """
    from core import satellite

    folder = _session_folder(session_id)
    game, track, layout = _session_track(folder)
    content_type = (request.headers.get("content-type") or "").lower()
    accept = (request.headers.get("accept") or "").lower()
    wants_json = "application/json" in content_type or "application/json" in accept
    kind = ""
    if "application/json" in content_type:
        try:
            body = await request.json()
        except Exception:
            body = {}
        if isinstance(body, dict):
            kind = str(body.get("kind") or "")
    else:
        raw = (await request.body()).decode("utf-8", "replace")
        parsed = parse_qs(raw, keep_blank_values=True)
        kind = str((parsed.get("kind") or [""])[0])
    try:
        chosen = satellite.write_choice(game, track, layout, kind)
    except satellite.PictureError as exc:
        if wants_json:
            return JSONResponse({"detail": str(exc)}, status_code=409,
                                headers={"Cache-Control": "no-store"})
        return HTMLResponse(satellite.refusal_page(session_id, str(exc),
                                                   title="Picture under the line"), status_code=409)
    except OSError as exc:
        sentence = (f"the picture choice could not be kept on this PC: {exc.strerror or exc}; "
                    "nothing was changed")
        if wants_json:
            return JSONResponse({"detail": sentence}, status_code=500,
                                headers={"Cache-Control": "no-store"})
        return HTMLResponse(satellite.refusal_page(session_id, sentence), status_code=500)
    if wants_json:
        return JSONResponse({"ok": True, "choice": chosen}, headers={"Cache-Control": "no-store"})
    return RedirectResponse(url=f"/session/{session_id}?tab=lines", status_code=303)


#: LOCAL FIX L77: how long a page waits for the line from its own process. A cold line measured
#: 9.3 s on the rig's largest drive with nothing else running; a game takes most of the machine.
IDEAL_WORKER_WAIT_S = 120.0


def _build_elsewhere() -> bool:
    """Is this the driver's own window, with a game running? Then it records and builds no line.

    Only in the app itself (`_STARTED_BY_MAIN`): a test client or a script has nothing to protect.
    """
    if not _STARTED_BY_MAIN:
        return False
    from core import warm

    return warm.game_running()


def _ideal_from_worker(session_id: str, *, lap: int | None, laps: str | None) -> str:
    """The ideal line's bytes, built by `core.ideal_worker` instead of in this process (L77).

    A build that fails is **said on the page**, in the row that waits for the line, and in this
    window; it is not built here after all, because that is the load this exists to keep out.
    """
    import subprocess
    import tempfile

    from core import no_window

    _session_folder(session_id)                         # the same 404 as before, before a process
    args = [f"--pool={SESSIONS_DIR}", f"--session={session_id}"]
    if lap is not None:
        args.append(f"--lap={int(lap)}")
    if laps is not None:
        args.append(f"--laps={laps}")
    why = ""
    with tempfile.TemporaryDirectory(prefix="simcoach-ideal-", ignore_cleanup_errors=True) as place:
        out = Path(place) / "line.html"
        try:
            plan = no_window.launch("core.ideal_worker", *args, f"--out={out}")
            done = subprocess.run(plan["argv"], env=plan["env"], cwd=str(ROOT),
                                  creationflags=plan["creationflags"], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                  timeout=IDEAL_WORKER_WAIT_S)
            if done.returncode == 0:
                return out.read_bytes().decode("utf-8")
            last = done.stderr.decode("utf-8", "replace").strip().splitlines()[-1:]
            why = last[0] if last else f"exit code {done.returncode}"
        except subprocess.TimeoutExpired:
            why = f"not finished after {IDEAL_WORKER_WAIT_S:g} s"
        except OSError as exc:
            why = f"{type(exc).__name__}: {exc}"
    print(f"[Sim Coach] the ideal line of {session_id} was not built: {why}", flush=True)
    said = json.dumps("the ideal line could not be built while the game runs - reload to try again")
    return ("<script>(function () { var row = document.getElementById('idealwait'); "
            f"if (row) row.textContent = {said}; }})();</script>")


def session_ideal_fragment(session_id: str, *, lap: int | None = None,
                           laps: str | None = None) -> str:
    """The bytes of the Lines page's second half, for one drive — built through the kept chunk.

    The shape is the page's own: `analysis_report` + `charts.lines` (the payload the tail measures
    its offsets against), then `core.serve_tabs.ideal_second_half`, then `ideal_chunk` so a drive the
    page or the sweep has already drawn answers from the record. Nothing else on the page is built —
    no shell, no gain map, no replay, no frame — so the sweep fills the cache for less than a page
    nobody looked at used to cost.
    """
    from analysis import charts
    from core import serve_tabs

    # LOCAL FIX L78 (rig 2026-12-11): inside one look at the sessions folder, as every page is. The
    # answer's questions each listed the whole pool again: 87 s for a drive whose ideal had to be
    # measured anew after two new drives (the fault L65 fixed for the tablet's ideal lap).
    with one_walk(), memory.hold():
        folder = _session_folder(session_id)
        #: **The ideal is asked first, before the drive's report is built** (found in v0.3.33).
        #: `ideal_plan` needs the folder and nothing else, and a drive with no ideal to draw — or one
        #: the page would not open it for — has an empty second half whatever the report says. Built
        #: the other way round, a bare `GET …/ideal` on a cold 90-drive pool spent **195 s** and
        #: answered **0 bytes**: the report was made, and then the answer was "". The theory is asked
        #: first because the kept chunk is keyed on the ideal's own answer digest
        #: (`analysis.theory.answer_digest`, written by the answer itself), and a key asked for before
        #: that answer exists is `None` — "keep nothing", the rule G54 is built on.
        plan = serve_tabs.ideal_plan(folder, sentences=False)
        if plan.ideal is None or not plan.open:
            return ""
        report = analysis_report(session_id)
        chosen = _chosen_laps(report, laps, lap)
        #: the kept ideal answer, when `ideal_plan` read one (the rig's item 7). Then this address
        #: knows the digest and the laps the ideal was drawn from without asking the theory, and the
        #: kept chunk answers from them — a new process' first visit costs a container read and a
        #: chunk read, and `theoretical_best` is not called at all.
        answer = plan.answer

        def tail() -> str:
            """The page's own second half, from the same function — built only on a chunk miss.

            `charts.lines` is **inside** this closure on purpose (v0.3.30): it parses every ticked
            lap's trace, and until now both this address and the sweep paid for it before asking the
            chunk, so a kept chunk was answered after the traces had been read for nothing. The
            entry does not depend on when the payload was built — it is a function of the laps and the
            ideal, which is what the chunk's key names — so a hit costs the theory and nothing else.

            **A kept answer that does not have its chunk** asks the theory again, here, and only
            here: the record names an answer, the line for it is not on disk, so it is built — and
            `ideal_plan(stored=False)` is the ask that goes to `analysis.theory` whatever the
            container holds. It is a page, so the record it used is not rewritten by it
            (`ideal_chunk` asks `may_keep_ideal_answer`).
            """
            live = plan
            if answer is not None:
                live = serve_tabs.ideal_plan(folder, sentences=False, stored=False)
                if live.ideal is None or not live.open:
                    #: **an empty answer costs nothing from now on** (the rule the rig's item 4 set
                    #: for `no-ideal`): this drive's ideal has no line here, and that is kept under
                    #: the kept answer's own identity so the next ask answers before the report
                    keep_no_line(folder, answer)
                    return ""
            geometry = charts.lines(folder, chosen)
            return serve_tabs.ideal_second_half(geometry, live.ideal, folder, live.folders)

        try:
            return ideal_chunk(tail, folder, chosen, with_ideal=True, slot="address", answer=answer)
        except Exception:                  # an ideal that cannot be drawn is not drawn (§13 D1)
            return ""


def _friend_page_parts(report: dict, folder: Path, session_id: str, next_url: str
                       ) -> tuple[Any, Any, str]:
    """The friend's-lap reference for a Graphs or Lines tab: lap, trace and the control's HTML.

    The choice is read from the app's state root for this drive's car, track and layout, resolved
    against the sessions folder, and its lap read through `analysis.timeloss`. A choice that no
    longer answers (drive gone, lap deleted or invalidated, file unreadable) is a sentence on the
    page and the charts keep this drive's own reference lap — never a silent swap to another lap.
    """
    from core import friend_reference, serve_tabs

    identity = friend_reference.identity_of(report)
    choice, problem = friend_reference.choice_for(*identity)
    try:
        # every folder in the pool: the family an ideal lap may add up is one driver's, and the
        # friend's drive is by definition another driver's — never this drive's own profile
        own_driver = core_driver.key(folder)
        candidates = [item for item in
                      friend_reference.candidates(list_session_folders(SESSIONS_DIR), identity)
                      if str(item.get("driver") or "") != own_driver]
    except Exception:                          # one unreadable folder never costs the control
        candidates = []
    friend = trace = None
    why = ""
    if choice is not None:
        friend, why = friend_reference.resolve(choice, sessions_dir=SESSIONS_DIR,
                                               identity=identity)
        if friend is not None:
            trace, why = friend_reference.read_trace(friend)
            if trace is None:
                friend = None
    if friend is not None and trace is not None:
        from laps.pb import _clock, _short_date

        when = _short_date(friend.date_utc)
        tail = f", {when}" if when and when != "date unknown" else ""
        note = (f"the reference is {friend.name} ({_clock(friend.time_s)}{tail}); your own best "
                "lap, ideal lap, progress and clean-up do not change.")
    elif choice is not None:
        note = (f"the chosen friend's lap could not be used: {why}. The graphs and the lines are "
                "measured against your own best lap." if why else
                "the chosen friend's lap could not be used. The graphs and the lines are measured "
                "against your own best lap.")
    elif problem:
        note = f"{problem}; the reference is your own best lap of this drive."
    else:
        note = "the reference is your own best lap of this drive."
    control = serve_tabs.friend_reference_control(candidates=candidates, current=choice,
                                                  note=note, session_id=session_id,
                                                  next_url=next_url)
    return friend, trace, control


def _friend_next_url(session_id: str, tab: str, lap: int | None, chosen: list[int], *,
                     hide_invalid: bool, conditions: str, vs: str, withpb: int,
                     withideal: int, tips: int, corner: str | None) -> str:
    """The address the reference form returns to: this same tab with the driver's other choices."""
    query: list[tuple[str, str]] = [("tab", tab)]
    if lap is not None:
        query.append(("lap", str(int(lap))))
    if chosen:
        query.append(("laps", ",".join(str(int(number)) for number in chosen)))
    if hide_invalid:
        query.append(("hide", "1"))
    if conditions == "any":
        query.append(("pbc", "any"))
    if str(vs).lower() == "pb":
        query.append(("vs", "pb"))
    if withpb:
        query.append(("withpb", "1"))
    if withideal:
        query.append(("withideal", "1"))
    if not tips:
        query.append(("tips", "0"))
    if corner:
        query.append(("corner", str(corner)))
    return f"/session/{quote(str(session_id))}?" + urlencode(query)


def _safe_next(next_url: str, session_id: str) -> str:
    """A local address to return to after saving: this session's page, never another host."""
    text = str(next_url or "")
    if (text.startswith("/session/") and not text.startswith("//")
            and "\r" not in text and "\n" not in text):
        return text
    return f"/session/{quote(str(session_id))}?tab=lines"


@app.post("/api/friend-reference")
async def set_friend_reference(request: Request):
    """Save or clear the friend's lap used as the reference for one car, track and layout.

    The page's own form posts `session`, `choice` (`<drive folder>|<lap>`, or empty for the drive's
    own reference) and `next`; a script may post JSON with the same `session` and `choice`. The
    choice is written to `friend-reference.json` in the app's state root, never into a drive. A
    choice that does not name a whole valid timed lap of another driver's drive on this car and
    track is refused with a sentence rather than stored.
    """
    from core import friend_reference

    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    from_page = content_type == "application/x-www-form-urlencoded"
    next_url = ""
    if content_type == "application/json":
        try:
            payload: object = await request.json()
        except Exception:
            return JSONResponse({"detail": "the choice must be a JSON object"}, status_code=400)
        if not isinstance(payload, dict):
            return JSONResponse({"detail": "the choice must be a JSON object"}, status_code=400)
        session_id = str(payload.get("session") or "")
        choice_text = str(payload.get("choice") or "")
    elif from_page:
        fields = parse_qs((await request.body()).decode("utf-8", "replace"))
        session_id = (fields.get("session") or [""])[-1]
        choice_text = (fields.get("choice") or [""])[-1]
        next_url = (fields.get("next") or [""])[-1]
    else:
        return JSONResponse({"detail": "send the choice as a form or as JSON"}, status_code=415)
    if not session_id:
        return JSONResponse({"detail": "no drive was named"}, status_code=400)
    from fastapi.concurrency import run_in_threadpool

    return await run_in_threadpool(_save_friend_reference, session_id, choice_text, next_url,
                                   from_page)


def _save_friend_reference(session_id: str, choice_text: str, next_url: str, from_page: bool) -> Any:
    """The saving itself, on a worker thread: it reads drives, and the recorder shares this server."""
    from core import friend_reference
    from core.session import read_json

    try:
        folder = _session_folder(session_id)
        # car, track and layout are in the drive's own file; no report is built to learn them
        identity = friend_reference.identity_of(read_json(folder / "session.json"))
    except HTTPException as exc:
        return JSONResponse({"detail": str(exc.detail)}, status_code=exc.status_code)
    except (OSError, ValueError):
        return JSONResponse({"detail": "this drive's session.json could not be read"},
                            status_code=400)
    not_saved = ("the choice could not be saved: another program holds friend-reference.json, or "
                 "the disk is full; nothing was changed")
    choice_text = str(choice_text or "").strip()
    if not choice_text:
        try:
            cleared = friend_reference.clear_choice(*identity)
        except ValueError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400)
        except OSError:
            return JSONResponse({"detail": not_saved}, status_code=400)
        if from_page:
            return RedirectResponse(url=_safe_next(next_url, session_id), status_code=303)
        return JSONResponse({"choice": None, "cleared": cleared})
    if "|" not in choice_text:
        return JSONResponse({"detail": "the choice must name a drive and a lap"}, status_code=400)
    name, _, lap_text = choice_text.rpartition("|")
    try:
        lap_number = int(lap_text)
    except ValueError:
        return JSONResponse({"detail": "the lap number must be a whole number"}, status_code=400)
    candidate = friend_reference.Choice(folder=name.strip(), lap=lap_number)
    with one_walk(), stored_only("the friend's lap"):
        friend, why = friend_reference.resolve(candidate, sessions_dir=SESSIONS_DIR,
                                               identity=identity)
    if friend is None:
        if from_page:
            back = _safe_next(next_url, session_id)
            return HTMLResponse(
                f"<p>{html.escape(why, quote=True)}</p>"
                f"<p><a href='{html.escape(back, quote=True)}'>back to the drive</a></p>",
                status_code=400)
        return JSONResponse({"detail": why}, status_code=400)
    try:
        saved = friend_reference.write_choice(*identity, friend.folder.name, friend.lap,
                                              friend.driver)
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    except OSError:
        return JSONResponse({"detail": not_saved}, status_code=400)
    if from_page:
        return RedirectResponse(url=_safe_next(next_url, session_id), status_code=303)
    return JSONResponse({"choice": {"folder": saved.folder, "lap": saved.lap,
                                    "driver": saved.driver, "name": friend.name,
                                    "time_s": friend.time_s}})


@app.get("/session/{session_id}", response_class=HTMLResponse)
def session_page_route(session_id: str, lap: int | None = None, tab: str = "report",
                       laps: str | None = None, hide: int = 0, pbc: str = "same",
                       vs: str = "drive", withpb: int = 0, withideal: int = 0,
                       tips: int = 1, corner: str | None = None,
                       simhub: str | None = None):
    """The session page, sent in **two chunks** (design §3 D, 2026-12-03).

    The rig measured the click the driver complains about: Lines without the ideal line 0.3–0.4 s,
    with it **2.9–3.0 s**, because the line is spliced out of sixteen laps whose traces the cache did
    not hold. The page does not need the line to be drawn — the tick boxes, the legend, the corner
    buttons and the map are all decided before it — so the first chunk is the page and the second is
    the ideal. The browser paints the map and then gets one more script; `StreamingResponse` is what
    puts the first chunk on the wire before the second is computed.

    Everything else about the page is unchanged: the two chunks' bytes are the bytes
    `session_page()` joins, which is what every test and every export reads.

    The Lines tab of a drive that SimHub recorded opens the same drive as the other window recorded it,
    and says so (`simhub` names the recording that was asked for): SimHub sends no positions.
    """
    if tab == "lines":
        found = _native_copy(session_id)
        if found is not None:
            there, offset = found
            query = {"tab": "lines", "simhub": session_id, "hide": hide or None}
            if laps and all(part.strip().isdigit() for part in laps.split(",")):
                query["laps"] = ",".join(str(int(part) + offset) for part in laps.split(","))
            asked = urlencode({key: value for key, value in query.items() if value})
            return RedirectResponse(url=f"/session/{quote(there.name, safe='')}?{asked}", status_code=303)
    return StreamingResponse(session_page_parts(session_id, lap, tab, laps, hide, pbc, vs, withpb,
                                               withideal, tips, corner, simhub or ""),
                             media_type="text/html")


def session_page(session_id: str, lap: int | None = None, tab: str = "report",
                 laps: str | None = None, hide: int = 0, pbc: str = "same",
                 vs: str = "drive", withpb: int = 0, withideal: int = 0,
                 tips: int = 1, corner: str | None = None) -> str:
    """Four tabs on one page: Report (as before), Graphs, Lines, Session (driver's layout, 2026-11-29).

    The whole page in one string — the two parts `session_page_route` sends joined. A test, an export
    or `test_report_memory` asks here and gets exactly what the browser gets.
    """
    return "".join(session_page_parts(session_id, lap, tab, laps, hide, pbc, vs, withpb, withideal,
                                      tips, corner))


def session_page_parts(session_id: str, lap: int | None = None, tab: str = "report",
                       laps: str | None = None, hide: int = 0, pbc: str = "same",
                       vs: str = "drive", withpb: int = 0, withideal: int = 0,
                       tips: int = 1, corner: str | None = None,
                       asked_for: str = ""):
    """The page in two parts: the shell, then the heavy half (`None` when there is none).

    A generator, so the work between the two `yield`s — the ideal lap's line, and nothing else today
    — happens **after** the first chunk is on its way to the browser.

    **One page is one ask** (2026-12-04): the whole render runs inside `memory.hold()`, so the
    caches are not trimmed while the page is being built and one panel cannot evict the answer the
    next panel is about to use. Measured: the Session tab's five panels parsed every lap **twice**
    with the budget applied between them, once with the page pinned — the page's own working set is
    not a cache miss. The trim happens when the page has been sent, in `memory.hold`'s own `finally`,
    so what the process *keeps* is still inside the budget.

    **Each chunk takes one look at the sessions folder** (v0.3.31): the rig's History made 1,153
    walks and 379,147 `stat` calls in one render of 89 folders — 30.3 s every time with the PC idle —
    because `summary(folder)` asked for the pool's listing once per folder it printed. The walk is
    taken **around the building of a chunk, not around the `yield`**: a streaming response is pulled
    by whichever thread the server has free, so a walk held across a `yield` could be left behind in
    another thread's stack; `next()` here is always in the thread that keeps its own walk. Two chunks
    are two cheap walks, one per half — and the second half, which builds the ideal, then sees a lap
    the first half could not.
    """
    with memory.hold():
        body = _session_page_parts(session_id, lap, tab, laps, hide, pbc, vs, withpb, withideal,
                                   tips, corner, asked_for)
        while True:
            #: **this chunk answers from what is stored** (v0.3.32): `stored_only` is taken around
            #: the build of a chunk, so the drive's record, the ideal and the reader's answers are
            #: read, never worked out, while the background sweep builds what is missing — the rig's
            #: 36.27 s Report during the sweep (`core.serve.analysis_report` has the measurement).
            with one_walk(), stored_only(f"the {tab} tab"):
                try:
                    part = next(body)
                except StopIteration:
                    return
            yield part


def _session_page_parts(session_id: str, lap: int | None = None, tab: str = "report",
                        laps: str | None = None, hide: int = 0, pbc: str = "same",
                        vs: str = "drive", withpb: int = 0, withideal: int = 0,
                        tips: int = 1, corner: str | None = None,
                        asked_for: str = ""):
    """`session_page_parts`' body — the page itself, one ask (`memory.hold`)."""
    from core import serve_tabs

    report = analysis_report(session_id)
    folder = _session_folder(session_id)
    chosen = _chosen_laps(report, laps, lap)
    title = f"{report.get('track') or 'session'} {report.get('layout') or ''}".strip()
    hide_invalid = bool(hide)
    hidden = hidden_lap_numbers(report)
    # G37: a count of the invalid laps this tab can show. Report and Session list every recorded lap,
    # so their number is the session's own; Graphs and Lines draw a tick box per **timed** lap only,
    # so an invalid out- or in-lap is not theirs to hide and must not be counted there.
    if tab in ("graphs", "lines"):
        by_type = {entry.get("number"): entry.get("type") for entry in
                   list(report.get("laps") or []) + list(report.get("missing") or [])}
        hidden = tuple(number for number in hidden if by_type.get(number, "timed") == "timed")
    # G33: the all-time best for this car, track and layout. `pbc` is the driver's conditions choice
    # ("same" | "any"), `vs` says which lap the corner losses are measured against ("drive" | "pb"),
    # and `withpb` ticks the PB into the Graphs/Lines lap list. All three are the driver's switches
    # (approved 2026-12-02) and travel with the tab links like `laps=`/`hide=`.
    conditions = "any" if str(pbc).lower() == "any" else "same"
    best = None
    _keep_pool_answers(folder)
    try:
        from analysis import theory
        from laps import pb as pb_mod
        from core.session import list_session_folders
        # the folders this app serves — `laps.pb`'s default is the project's own `sessions/`, which is
        # not the same folder when the app (or a test) points `SESSIONS_DIR` elsewhere — and only the
        # ones that can answer for this drive (v0.3.27): a PB is an answer within one car, track and
        # layout, so a folder of another track was read for nothing (`analysis.theory.family`)
        best = pb_mod.personal_best(folder, conditions=conditions,
                                    folders=theory.family(folder,
                                                          list_session_folders(SESSIONS_DIR)))
    except Exception:                      # no PB is a page without the line, never an error (§13 D1)
        best = None
    extra = {}
    if conditions == "any":
        extra["pbc"] = "any"
    if str(vs).lower() == "pb":
        extra["vs"] = "pb"
    if withpb:
        extra["withpb"] = "1"
    if withideal:
        # G44: the ideal lap's switch travels with the tab links like the PB's, so changing tab
        # never silently drops a line the driver asked for
        extra["withideal"] = "1"
    if not tips:
        # the tips switch travels with the tab links, so turning the panel off is remembered
        # across a tab change like the other choices on this page.
        extra["tips"] = "0"
    # LOCAL FIX L87 (security review 2026-12-12, finding 2): the track and layout come from the
    # drive's own session.json — an imported zip's included — so they are text, never markup
    header = f"<h2>{html.escape(title)}</h2>"
    # whose drive this is, for another driver's drive; nothing for the owner's own drives, so
    # their pages stay byte for byte as they were
    whose = core_driver.words(folder)
    if whose:
        header += f' <p class="muted driver">{html.escape(whose, quote=True)}</p>'
    header += serve_tabs.tabs_bar(tab, session_id, lap, chosen, hide_invalid,
                                                       extra=extra)
    from core import duel as duel_mod
    header += _native_copy_link(session_id, tab, asked_for)
    header += duel_mod.session_link(session_id)
    if report.get("updating"):
        #: v0.3.32: one short line, and only while it is true — the page shows the stored answer
        #: and says so; the sweep's answer is what the next visit prints. Never "kept on" about a
        #: thing this page cannot know (the driver's own words about the second screen's sentence).
        header += serve_tabs.updating_mark()
    if tab == "report":
        header += _pb_line(best, conditions)
        header += _lap_time_source_line(folder)      # LOCAL FIX L67
    tail = None                            # only the Lines tab has a second half today
    if tab == "graphs":
        from analysis import charts
        from core import friend_reference

        friend, friend_trace, friend_control = _friend_page_parts(
            report, folder, session_id,
            _friend_next_url(session_id, "graphs", lap, chosen, hide_invalid=hide_invalid,
                             conditions=conditions, vs=str(vs), withpb=withpb,
                             withideal=withideal, tips=tips, corner=corner))
        series = charts.distance_series(folder, chosen, reference_trace=friend_trace)
        outline = None
        if friend is not None and friend_trace is not None:
            series = friend_reference.apply_series(series, friend, friend_trace)
            outline = charts.lines(friend.folder, [friend.lap])
        elif series.get("reference") is not None:
            outline = charts.lines(folder, [series["reference"]])
        body = header + serve_tabs.graphs_body(report, series, chosen, session_id, lap,
                                               _named_sections(report), outline, hide_invalid,
                                               pb=best, with_pb=bool(withpb), folder=folder,
                                               friend=friend, friend_control=friend_control)
    elif tab == "lines":
        from analysis import charts
        from core import friend_reference

        friend, friend_trace, friend_control = _friend_page_parts(
            report, folder, session_id,
            _friend_next_url(session_id, "lines", lap, chosen, hide_invalid=hide_invalid,
                             conditions=conditions, vs=str(vs), withpb=withpb,
                             withideal=withideal, tips=tips, corner=corner))
        geometry = charts.lines(folder, chosen, reference_trace=friend_trace)
        friend_note = ""
        if friend is not None and friend_trace is not None:
            geometry = friend_reference.apply_lines(geometry, friend, friend_trace)
            if not any(entry.get("friend") for entry in geometry.get("laps") or []):
                friend_note = ("<p class='muted'>the chosen friend's lap was recorded without "
                               "positions, so its line is not drawn and the offsets are not "
                               "measured against it.</p>")
        # G53: the map is measured against the lap the **page** calls the reference — on a copy that
        # is the record's answer (the 19:01 window's lap 5), not `session.json`'s own claim (lap 6)
        gain = charts.gain_map(folder, chosen, reference=report.get("reference_lap"),
                               against=(friend.folder, friend.lap) if friend is not None else None)
        if friend is not None and gain.get("reference_elsewhere"):
            gain["reference_name"] = friend.name
        # G21/G23: every ticked lap's clock, on the very points `lines()` drew — the ghost replay's
        # time axis, one dot per lap
        replay = charts.replay_times(folder, chosen)
        if friend is not None:
            replay = friend_reference.apply_replay(replay, friend)
        newest = chosen[-1] if chosen else None
        # (design §3 D): the page first, the ideal's line after it. `shell` is everything the
        # driver's click asks for; `tail` is `build_line` — the sixteen laps' traces, the splice, the
        # joins and the bands — called only once the shell has been sent.
        shell, tail = serve_tabs.lines_body_parts(report, geometry, chosen, session_id, lap,
                                                  _worst_corner(report, newest),
                                                  _top_corners(report, newest), hide_invalid, gain,
                                                  replay, pb=best, with_pb=bool(withpb),
                                                  folder=folder, with_ideal=bool(withideal),
                                                  friend=friend, friend_control=friend_control,
                                                  friend_note=friend_note)
        body = header + shell
    elif tab == "session":
        body = header + serve_tabs.session_body(report, str(folder), chosen, hide_invalid)
    else:
        # the Report's own query (beside tab=report) so the tips switch keeps the driver's
        # other choices — lap, hide, conditions, vs, the PB and ideal ticks.
        kept = []
        if lap is not None:
            kept.append(f"lap={int(lap)}")
        if hide_invalid:
            kept.append("hide=1")
        if conditions == "any":
            kept.append("pbc=any")
        if str(vs).lower() == "pb":
            kept.append("vs=pb")
        if withpb:
            kept.append("withpb=1")
        if withideal:
            kept.append("withideal=1")
        body = header + _report_body(report, lap, hide_invalid, pb=best, vs=vs, folder=folder,
                                     tips=bool(tips), corner=corner, tips_query="&".join(kept))
    # G5g: remember the ticked laps per session, so a reload or a tab change keeps them
    body += f"<script>{_laps_memory_js(laps)}</script>"
    # G13: the number the button and the note print is the session's, and the choice is remembered
    # under this session's own key — hiding one session's mistakes never hides another session's.
    head, foot = _page_frame(_script("", 0, main=False), hidden=len(hidden),
                             hide_key=f"simcoach.hide_invalid.{session_id}", hide_on=hide_invalid)
    yield head + body
    # everything above is the page; this is the ideal line, and it is computed **here** — between the
    # two yields — so the first chunk is already on its way when `build_line` starts reading laps.
    # A page with no ideal (or no x/z to draw one on) says so in the shell and adds nothing.
    tail_text = ""
    if tab == "lines":
        try:
            # G54: the chunk is kept under what it is a function of (`ideal_chunk`), so the 2.6 s
            # the rig measures "every time" is paid once per drive and ideal, not once per visit.
            # v0.3.30: a **deferred** tail is the fetch script — a kilobyte that never needs keeping,
            # and a slot of its own (`ideal_chunk`'s `slot`) because the address keeps the line itself.
            tail_text = (tail() if serve_tabs.ideal_deferred()
                         else ideal_chunk(tail, folder, chosen, with_ideal=bool(withideal)))
        except Exception:                  # an ideal that cannot be drawn is not drawn (§13 D1)
            tail_text = ""
    yield tail_text + foot


def _keep_pool_answers(asked: Path | None = None) -> None:
    """Keep every finished folder's summary, so a stored page classifies no other folder (G54).

    A page over one drive asks the pool two questions — the all-time best (`laps.pb`) and the
    ideal lap (`analysis.theory`) — and both walk `laps.pb._corpus`, which is
    `core.session.summary` per folder. For a folder the reader could judge, `summary` keeps its own
    answer and this is a handful of small JSON reads. For a folder with **no readable rows** it does
    not, and then every page paid for a lean read of it again; on the rig those twelve folders were
    what `tests/test_page_store.py:111` counted ("12 folder reads for four stored tabs") and part
    of the 1-15 s a drive's first visit took.

    **`asked` narrows it to the folders that can answer for that drive** (v0.3.27): both questions
    are answers within one car, track and layout (`analysis.theory.family`), and the pass was the
    largest single stage of the rig's first page after an install — 91.1 s of 199.9 s on the
    converted `j4/rigpool`, where it also builds every lap's facts (`laps.pb.record_answers` →
    `laps.facts.of_lap`, 260 laps) for drives this page cannot use. A page with no drive in hand
    (`None`, the History-shaped call) keeps the whole pool, exactly as before.

    Cheap by construction: one `stored_answer` (a memory hit, or one small file) per folder, and the
    reading is done only for a folder nothing has answered yet — which is the work the page was
    about to do inside the corpus walk anyway, now kept for the page after it. A folder being
    recorded is skipped (`session.inprogress`): its answer is `session.json`'s own claim and it
    changes at every lap. Never fatal: a folder that cannot be summarised is the page's own business
    (§13 D1), so nothing is raised from here.
    """
    try:
        folders = list_session_folders(SESSIONS_DIR)
        if asked is not None:
            from analysis import theory

            folders = theory.family(Path(asked), folders)
        from core.session import _folder_key

        for folder in folders:
            try:
                if stored_answer(folder) is not None:
                    continue
                if (Path(folder) / "session.inprogress").exists():
                    continue
                answer = summary(folder)
                if isinstance(answer, dict) and "lap_details" in answer:
                    verdict_cache.put(Path(folder), _folder_key(Path(folder)), answer)
            except Exception:              # one folder never costs the page, or the pool walk
                continue
    except Exception:
        return


def _native_copy(session_id: str) -> tuple[Path, int] | None:
    """The same drive as the window that reads the game recorded it, and how its lap numbers differ.

    None for a drive that has its own positions, and for a SimHub recording that is alone on this PC.
    """
    try:
        from laps import pb as pb_mod

        folder = SESSIONS_DIR / session_id
        if folder.parent != SESSIONS_DIR \
                or str(read_json(folder / "session.json").get("source") or "") != "simhub":
            return None
        found = pb_mod.record_copy(folder, folders=list_session_folders(SESSIONS_DIR))
    except Exception:                              # one helper never costs a page
        return None
    return (Path(found[0]), int(found[1])) if found else None


def _native_copy_link(session_id: str, tab: str, asked_for: str = "") -> str:
    """The line that says which of a drive's two recordings this is, and the way to the other one."""
    if tab == "lines" and asked_for and asked_for != session_id:
        return ('<p class="muted nativecopy">SimHub sends no positions, so these are the lines of the same drive '
                f'as Sim Coach\'s other window recorded it. <a href="/session/{quote(asked_for, safe="")}">Back to '
                'the SimHub recording</a></p>')
    if tab not in ("report", "graphs"):
        return ""
    found = _native_copy(session_id)
    if found is None:
        return ""
    return ('<p class="muted nativecopy">This is the SimHub window\'s recording, without positions. '
            f'<a href="/session/{quote(found[0].name, safe="")}?tab={tab}">Open the same drive from the window '
            'that reads the game</a></p>')


def _laps_memory_js(laps: str | None) -> str:
    """Remember this session's lap selection in the browser and restore it on a bare visit.

    The tab links already carry `laps=` (a reload of the same tab keeps them); this covers coming
    back to the session later or opening it from History, where no query is present. `keep=1` is the
    guard that stops the restore from looping if the stored value changes nothing.
    """
    return r"""
(function () {
  const match = location.pathname.match(/^\/session\/([^\/?#]+)/);
  if (!match) return;
  const key = 'simcoach.laps.' + match[1];
  const here = new URLSearchParams(location.search);
  try {
    if (here.get('laps')) {
      // L16 (rig 2026-12-01): a remembered list is a set in order — `?laps=8,8` must not be stored
      // and replayed as two laps on one dot for ever. The server reads it the same way.
      const clean = [...new Set(here.get('laps').split(',')
        .map((part) => part.trim()).filter((part) => /^\d+$/.test(part)))].join(',');
      localStorage.setItem(key, clean); return;
    }
    const stored = localStorage.getItem(key);
    if (!stored || here.get('keep')) return;
    const query = new URLSearchParams(location.search);
    query.set('laps', stored);
    query.set('keep', '1');
    location.replace(location.pathname + '?' + query.toString());
  } catch (error) { /* private mode, no storage: the server default stands */ }
})();
"""



# ---------------------------------------------------------------------------------------------
# Duels by file (`core/duel.py`): one lap in one file the driver chooses to send, compared on the
# other PC with that driver's own laps of the same car, track and layout. There is no server and
# no network here: plain forms and links only, so the pages work with scripts switched off. The
# switch lives in `duel-settings.json` under the state root; while it is off nothing is imported,
# exported or compared and the pages say so.
# ---------------------------------------------------------------------------------------------
def _duel_page(body: str, *, status_code: int = 200) -> HTMLResponse:
    """One duel page in the app's frame: themes, motion control and the footer, no own script."""
    return HTMLResponse(_page(body, _script("", 0, main=False)), status_code=status_code)


def _duel_refusal(session_id: str, sentence: str) -> RedirectResponse:
    """Send the browser back to the export page with the sentence it has to read."""
    url = f"/session/{quote(str(session_id), safe='')}/duel?error=" + quote(sentence, safe="")
    return RedirectResponse(url=url, status_code=303)


@app.get("/duels", response_class=HTMLResponse)
def duels_page(error: str = "", message: str = "") -> str:
    """The duels page: the switch, the import form and the duel files already on this PC."""
    from core import duel as duel_mod

    return _duel_page(duel_mod.duels_body(error=error, message=message))


@app.post("/duels/import")
async def duels_import(request: Request, filename: str = "") -> Response:
    """Open a duel file the driver picked: a multipart form from the page, or the raw bytes.

    The file is checked in memory and kept under the state root only when every check passed
    (`core.duel.import_duel`); a failure is a sentence and nothing is written. The page's own
    form is `multipart/form-data`, which Python's own `email` parser reads — the app ships no
    multipart package and needs none.
    """
    from core import duel as duel_mod

    content_type = request.headers.get("content-type") or ""
    is_form = content_type.split(";")[0].strip().lower() == "multipart/form-data"
    limit = duel_mod.MAX_DUEL_BYTES + 1024 * 1024
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        if not chunk:
            continue
        total += len(chunk)
        if total > limit:
            sentence = (f"the file is larger than {duel_mod.MAX_DUEL_BYTES // (1024 * 1024)} MB, "
                        "larger than any duel file; nothing was imported")
            if is_form:
                return _duel_page(duel_mod.duels_body(error=sentence), status_code=413)
            return JSONResponse({"detail": sentence}, status_code=413)
        chunks.append(bytes(chunk))
    body = b"".join(chunks)
    from fastapi.concurrency import run_in_threadpool

    def open_it() -> dict:
        """Away from the loop that answers every other page, the overlay among them."""
        if not is_form:
            return duel_mod.import_duel(body)
        parsed = duel_mod.multipart_file(content_type, body)
        if parsed is None:
            raise duel_mod.DuelError("no file arrived — pick the duel file again; nothing was imported")
        return duel_mod.import_duel(parsed[1])

    try:
        result = await run_in_threadpool(open_it)
    except duel_mod.DuelError as exc:
        if is_form:
            page = await run_in_threadpool(duel_mod.duels_body, error=str(exc))
            return _duel_page(page, status_code=exc.status)
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)
    if is_form:
        return RedirectResponse(url=f"/duels/{result['id']}", status_code=303)
    return JSONResponse({"ok": True, "id": result["id"], "url": f"/duels/{result['id']}",
                         "sentence": result["sentence"]},
                        headers={"Cache-Control": "no-store"})


@app.post("/api/duels/settings")
async def duel_settings(request: Request) -> Response:
    """Switch duels by file on or off: the page's plain form, or JSON for a script."""
    from core import duel as duel_mod

    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    from_page = content_type == "application/x-www-form-urlencoded"
    if content_type == "application/json":
        try:
            payload = await request.json()
        except Exception:
            return JSONResponse({"detail": "the duel settings must be a JSON object"},
                                status_code=400)
        if not isinstance(payload, dict):
            return JSONResponse({"detail": "the duel settings must be a JSON object"},
                                status_code=400)
        raw: object = payload.get("enabled")
    elif from_page:
        fields = parse_qs((await request.body()).decode("utf-8", "replace"))
        raw = (fields.get("enabled") or [""])[-1]
    else:
        return JSONResponse({"detail": "send the duel settings as a form or as JSON"},
                            status_code=415)
    if isinstance(raw, str):
        wanted = raw.strip().lower() in ("1", "true", "yes", "on")
    elif isinstance(raw, bool):
        wanted = raw
    else:
        return JSONResponse({"detail": "the duel switch must be on or off"}, status_code=400)
    try:
        saved = duel_mod.write_settings(wanted)
    except OSError:
        sentence = ("the duel settings could not be saved: another program holds the settings "
                    "file, or the disk is full; nothing was changed")
        if from_page:
            return RedirectResponse(url="/duels?error=" + quote(sentence, safe=""), status_code=303)
        return JSONResponse({"detail": sentence}, status_code=500)
    if from_page:
        message = ("duels by file are switched on" if saved["enabled"]
                   else "duels by file are switched off")
        return RedirectResponse(url="/duels?message=" + quote(message, safe=""), status_code=303)
    return JSONResponse(saved)


@app.post("/duels/{duel_id}/remove")
def duel_remove(duel_id: str) -> Response:
    """Forget one imported duel file and its unpacked trace; the sender's copy is not touched."""
    from core import duel as duel_mod

    try:
        removed = duel_mod.remove_duel(duel_id)
    except duel_mod.DuelError as exc:
        return _duel_page(duel_mod.duels_body(error=str(exc)), status_code=exc.status)
    sentence = ("the duel file was forgotten; it is no longer on this PC" if removed
                else "there was no duel file with that name on this PC; nothing was removed")
    return RedirectResponse(url=f"/duels?{'message' if removed else 'error'}=" + quote(sentence, safe=""), status_code=303)


@app.get("/duels/{duel_id}", response_class=HTMLResponse)
def duel_page(duel_id: str, against: str = "", error: str = "") -> HTMLResponse:
    """One imported duel compared with this PC's own laps of the same car, track and layout."""
    from core import duel as duel_mod

    if not duel_mod.enabled():
        return _duel_page(duel_mod.duels_body())
    try:
        stored = duel_mod.read_duel(duel_id)
    except duel_mod.DuelError as exc:
        return _duel_page(duel_mod.duels_body(error=str(exc)), status_code=exc.status)
    if not stored.ok:
        return _duel_page(duel_mod.duels_body(error=stored.problem or "this duel file cannot be "
                                                                "read"), status_code=409)
    try:
        with one_walk(), stored_only("the duel page"):
            comparison = duel_mod.compare_duel(stored, SESSIONS_DIR,
                                               against_key=against or None)
    except duel_mod.DuelError as exc:
        return _duel_page(duel_mod.duels_body(error=str(exc)), status_code=exc.status)
    return _duel_page(duel_mod.duel_page_body(stored, comparison,
                                              against_key=against or None, error=error))


@app.get("/session/{session_id}/duel", response_class=HTMLResponse)
def session_duel_page(session_id: str, error: str = "") -> HTMLResponse:
    """The export page of one drive: pick a whole valid timed lap and download its duel file."""
    from core import duel as duel_mod

    folder = _session_folder(session_id)
    with one_walk(), stored_only("the duel page"):
        answer = summary(folder)
    return _duel_page(duel_mod.session_duel_body(folder, session_id, report=answer, error=error))


@app.get("/session/{session_id}/duel/download")
def session_duel_download(session_id: str, lap: int | None = None, name: str = "",
                          trace: int = 0, deadline: str = "") -> Response:
    """Make and send one lap's duel file. Nothing is written on the server or sent anywhere else."""
    from core import duel as duel_mod

    folder = _session_folder(session_id)
    if not duel_mod.enabled():
        return _duel_refusal(session_id, "duels by file are switched off; switch them on at Duels "
                                         "by file first; nothing was made")
    if lap is None:
        return _duel_refusal(session_id, "no lap was chosen, so no duel file was made")
    try:
        with one_walk(), stored_only("the duel page"):
            answer = summary(folder)
            blob, filename, _manifest = duel_mod.build_duel(
                folder, int(lap), name=name, include_trace=bool(trace), deadline=deadline,
                summary=answer)
    except duel_mod.DuelError as exc:
        return _duel_refusal(session_id, str(exc))
    except Exception:
        return _duel_refusal(session_id, "the duel file could not be made for this lap; nothing "
                                         "was made")
    return Response(content=blob, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"',
                             "Cache-Control": "no-store"})


async def _profile_form_fields(request: Request) -> tuple[dict[str, object] | None, int, str]:
    """The `/profiles` forms' fields, from a plain form post or a JSON object.

    No `python-multipart` is shipped, so a form is read from its urlencoded body the same way
    `POST /api/target/settings` reads its own (`parse_qs`); anything else is refused with a
    sentence and the status that says why.
    """
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type == "application/json":
        try:
            payload = await request.json()
        except Exception:
            return None, 400, "the profile form must be a JSON object"
        if not isinstance(payload, dict):
            return None, 400, "the profile form must be a JSON object"
        return payload, 200, ""
    if content_type == "application/x-www-form-urlencoded":
        raw = parse_qs((await request.body()).decode("utf-8", "replace"))
        return {key: values[-1] for key, values in raw.items() if values}, 200, ""
    return None, 415, "send the profile form as a form or as JSON"


@app.get("/profiles", response_class=HTMLResponse)
def profiles_page(error: str = "", message: str = "") -> str:
    """Driver profiles on one PC: the list, which one is active, and the switches.

    Plain forms, one click, no script needed. The counts are one listing of the sessions folder
    under `one_walk` (`core.profiles.drive_counts`); no lap file and no drive record is read.
    Switching here changes only the active profile in the state root: no drive folder is written.
    """
    settings, problem = profiles_mod.read_with_problem()
    with one_walk():
        counts = profiles_mod.drive_counts(sessions_dir=SESSIONS_DIR)
    body = profiles_mod.page_body(settings, problem, counts, error=error, message=message)
    return _page(body, _script("", 0, main=False))


@app.post("/profiles/switch")
async def profiles_switch(request: Request):
    """Make one profile (or the owner) active and come back to the page the driver was on.

    A plain form post answers a 303 to the same-app `next` path (only a path on this app is
    accepted, never another host); a JSON post answers the saved settings. A name not in the list
    is a 400 or a sentence back on `/profiles`, and the active profile is left as it was.
    """
    from fastapi.concurrency import run_in_threadpool

    is_json = (request.headers.get("content-type") or "").split(";")[0].strip().lower() == "application/json"
    fields, status, why = await _profile_form_fields(request)
    if fields is None:
        return JSONResponse({"detail": why}, status_code=status)
    try:
        saved = await run_in_threadpool(profiles_mod.switch, fields.get("name"))
    except ValueError as exc:
        if is_json:
            return JSONResponse({"detail": str(exc)}, status_code=400)
        return RedirectResponse(url="/profiles?error=" + quote(str(exc), safe=""), status_code=303)
    except OSError:
        sentence = ("the profile could not be switched: the driver profiles file could not be "
                    "written; nothing was changed")
        if is_json:
            return JSONResponse({"detail": sentence}, status_code=400)
        return RedirectResponse(url="/profiles?error=" + quote(sentence, safe=""), status_code=303)
    if is_json:
        return JSONResponse(saved)
    return RedirectResponse(url=profiles_mod.safe_next(fields.get("next")), status_code=303)


def _forget_whose() -> None:
    """Drop what this window remembers about whose laps compare with whose. No drive is read again for it."""
    from core import serve_tabs
    from laps import pb as pb_mod

    _REPORT_CACHE.clear()
    with one_walk():
        for folder in list_session_folders(SESSIONS_DIR):
            if core_driver.stamp(folder) is not None:
                serve_tabs.forget(folder.name)
    pb_mod.forget()
    try:
        from analysis import series, theory

        theory.forget(memory_only=True)
        series.clear_cache()
    except Exception:                              # a cache that cannot be dropped answers by its own key
        pass


@app.post("/profiles/settings")
async def profiles_settings(request: Request):
    """Turn profiles on or off, add a profile, or remove one from the list.

    A plain form answers a 303 back to `/profiles` with one sentence; JSON answers the saved
    settings or a 400 with the sentence. Nothing here touches a drive folder: the list and the
    active choice live in the state root, and removing a profile leaves its drives and their name
    files as they are.
    """
    from fastapi.concurrency import run_in_threadpool

    is_json = (request.headers.get("content-type") or "").split(";")[0].strip().lower() == "application/json"
    fields, status, why = await _profile_form_fields(request)
    if fields is None:
        return JSONResponse({"detail": why}, status_code=status)
    action = str(fields.get("action") or "").strip().lower()
    try:
        if action == "add":
            saved = await run_in_threadpool(profiles_mod.add, fields.get("name"))
            note = f"Added profile {core_driver.clean(fields.get('name'))}."
        elif action == "remove":
            removed = core_driver.clean(fields.get("name"))
            saved = await run_in_threadpool(profiles_mod.remove, fields.get("name"))
            note = (f"Removed {removed} from the list; its drives and their name files were left "
                    "as they are.")
        elif action == "enable":
            saved = await run_in_threadpool(profiles_mod.set_enabled, True)
            note = "Profiles are on."
        elif action == "disable":
            saved = await run_in_threadpool(profiles_mod.set_enabled, False)
            note = "Profiles are off: every page shows the owner's drives and new recordings carry no name."
        elif action == "owner":
            mine = await run_in_threadpool(core_driver.set_owner_name, fields.get("name"))
            await run_in_threadpool(_forget_whose)
            saved = profiles_mod.read_settings()
            note = (f"Drives with the name {mine} count as your own now." if mine else
                    "Your own name was taken away: only drives without a name count as yours.")
        elif action == "switch":
            saved = await run_in_threadpool(profiles_mod.switch, fields.get("name"))
            note = "Profile switched."
        else:
            raise ValueError("there is no action called " + repr(action)
                             + "; the actions are add, remove, enable, disable, owner and switch")
    except ValueError as exc:
        if is_json:
            return JSONResponse({"detail": str(exc)}, status_code=400)
        return RedirectResponse(url="/profiles?error=" + quote(str(exc), safe=""), status_code=303)
    except OSError:
        sentence = ("the change could not be saved: the driver profiles file could not be written; "
                    "nothing was changed")
        if is_json:
            return JSONResponse({"detail": sentence}, status_code=400)
        return RedirectResponse(url="/profiles?error=" + quote(sentence, safe=""), status_code=303)
    if is_json:
        return JSONResponse(saved)
    return RedirectResponse(url="/profiles?message=" + quote(note, safe=""), status_code=303)


@app.get("/history", response_class=HTMLResponse)
def history() -> str:
    """Everything from earlier runs (rig fix L6 keeps these off the main page).

    **One look at the pool for the whole render** (v0.3.31): the rig's History was 30.3 s every
    time with the PC idle and its cProfile named the cause — `list_session_folders` 1,153 times,
    `is_drive` 102,617, 379,147 `stat` calls on the HDD, because the answer about one folder asked
    for the whole pool's listing again. `one_walk` takes that listing once for this render.

    **And it answers from what is stored** (v0.3.32): `stored_only` is the whole of item 1b for
    this page. A drive whose answer is missing or from another rule version is *shown* — from its
    stored record, or from `session.json`'s claims when there is none — marked as being updated,
    while the sweep fills it in; the page never builds a folder's answer on its own path. The rig's
    first History after an install was 114.69 s because it did exactly that, beside a sweep doing the
    same work (`2026-12-07_v0.3.31_rig-check.md`, step 2).
    """
    with one_walk(), stored_only("History"):
        return _history()


def _history() -> str:
    """`history`'s body, inside the one walk (`core.session.one_walk`)."""
    state = service_state()
    run = set(str(name) for name in (state.get("run_sessions") or []))
    # Whose History this is (v0.4.10, driver profiles): with profiles off this is exactly the page
    # every release before them drew (every drive listed, a named one marked "driver: …", the PB
    # card the owner's). With profiles on, only one profile's drives are listed and compared: the
    # owner's (`""`) or a named profile's. One walk still answers the whole page — every summary
    # already carries `driver` (`core.driver.key`).
    profile_filter = profiles_mod.active_filter()
    profile_key = profile_filter or ""
    every_all = _entries()
    if profile_filter is not None:
        every = [entry for entry in every_all
                 if str(entry.get("driver") or "") == profile_filter]
    else:
        every = every_all
    entries = [entry for entry in every if entry["session_id"] not in run]
    # G33 (i) and (j), the driver's placement (2026-12-02): one compact PB card per track and car at
    # the top of History, and each drive's own best beside its gap to the PB as it stood then.
    gaps: dict[str, float | None] = {}
    cards = ""
    try:
        from laps.history import pb_cards, pb_history
        # `laps.pb` reads folders, not History's summary dicts: the same sessions, spelled the way
        # the corpus wants them; the card and the trend are this profile's own when profiles are on
        pb_folders = [SESSIONS_DIR / str(entry["session_id"]) for entry in every]
        if profile_filter is not None:
            cards = _pb_cards_html(pb_cards(pb_folders, driver=profile_key))
            gaps = {row["session_id"]: row.get("gap_s")
                    for row in pb_history(pb_folders, driver=profile_key)}
        else:
            cards = _pb_cards_html(pb_cards(pb_folders))
            gaps = {row["session_id"]: row.get("gap_s") for row in pb_history(pb_folders)}
    except Exception:                      # no cards is a History without them, never a 500 (§13 D1)
        cards, gaps = "", {}
    blocks, invalid_rows, updating_rows = _session_blocks(entries, live_id=None, allow_delete=True,
                                                          new_best=new_best_ids(every), gaps=gaps)
    profile_note = (f'<p class="muted profilenote">Showing the drives of '
                    f'{html.escape(profile_key)} only.</p>' if profile_key else "")
    if len(every) < len(every_all):
        hidden = len(every_all) - len(every)
        profile_note += (f'<p class="muted profilenote">{hidden} drive{"s" if hidden != 1 else ""} of other '
                         'drivers not shown: <a href="/profiles">Driver profiles</a> lists them.</p>')
    body = profile_note + _import_control() + cards + _redo_line(updating_rows) + blocks
    if not entries:
        if profile_filter is not None and profile_key:
            body += (f'<p class="empty">No drives yet for {html.escape(profile_key)}. A drive '
                     f'recorded while this profile is active appears here.</p>')
        else:
            body += ('<p class="empty">Nothing here yet: every session on disk belongs to this '
                     'run.</p>')
    body += _storage_line()
    body += '\n<p class="muted"><a href="/">← back to this run</a> · <a href="/career">Career</a> · <a href="/leaderboard">Leaderboard and badges</a> · <a href="/duels">Duels by file</a> · <a href="/backup">Back up and restore</a></p>'
    body += _new_best_glow()
    body += f"<script>{_manage_js()}</script>"
    return _page(body, _script("", 0, main=False), hidden=invalid_rows)


@app.get("/career", response_class=HTMLResponse)
def career_page(year: int | None = None, track: str | None = None) -> str:
    """The Career page — the collection, the mountain, the staircase, the calendar and the tables.

    The numbers and the three pictures are drawn from the snapshot `core.career` keeps under the
    state root (`.cache/career/pool.json` for the owner, one hashed file per named driver profile),
    keyed on the drives on disk and the active profile (`core.profiles.active_key`); the summary is
    the stored
    answers (`stored_only`) and the fold and best-lap rules the other pages already use. No lap
    file is read on this path: when the snapshot is not this pool's, the page says it is being
    prepared and asks `core.career_worker` (a process of its own) to build it.

    While a drive is being recorded nothing is built and the drives are not looked through: the page
    shows the last snapshot and says when it was made, or says it waits for the drive to end.
    """
    from core import career

    profile_key = profiles_mod.active_key()        # whose Career page: the active profile's
    with one_walk():                               # one look at the pool for the whole page
        if career.recording_now(SESSIONS_DIR):
            last = career.last_snapshot(SESSIONS_DIR, driver=profile_key)
            if last is None:
                return _page(career.waiting_body(), career.waiting_script())
            body = career.career_body(SESSIONS_DIR, year=year, track=track, snapshot=last,
                                      note=career.while_recording_note(last))
            return _page(body, career.page_script())
        with stored_only("the career page"):
            key = career.pool_key(SESSIONS_DIR, driver=profile_key)
            snapshot = career.load_snapshot(SESSIONS_DIR, key=key, driver=profile_key)
        if snapshot is None:
            if _STARTED_BY_MAIN and not career.start_build(SESSIONS_DIR, driver=profile_key):
                return _page(career.not_started_body())
            return _page(career.preparing_body(), career.preparing_script(key))
        body = career.career_body(SESSIONS_DIR, year=year, track=track, snapshot=snapshot)
        return _page(body, career.page_script())


@app.get("/api/career/status")
def career_status(key: str | None = None) -> dict:
    """Is the Career page's snapshot ready? Asked by the page while it waits.

    `key` is the pool the page asked to have built. With it the answer is two small file reads;
    without it every drive folder is looked through, which a question asked once a second must not do
    in the window that records.
    """
    from core import career

    with one_walk():
        return career.status(SESSIONS_DIR, key=key, driver=profiles_mod.active_key())


@app.get("/career/picture.svg")
def career_picture(picture: str = "collection", track: str | None = None,
                   theme: str = "white") -> Response:
    """One of the Career page's pictures as a file to keep: the same drawing, one colour mode.

    Built from the kept snapshot (`core.career.picture_svg`), so it carries the numbers the page
    shows and reads no lap; a pool with no snapshot yet is a sentence and a 503, never an empty
    picture.
    """
    from core import career

    profile_key = profiles_mod.active_key()
    with one_walk():
        if career.recording_now(SESSIONS_DIR):
            snapshot = career.last_snapshot(SESSIONS_DIR, driver=profile_key)  # the page's own
        else:
            snapshot = career.load_snapshot(SESSIONS_DIR, driver=profile_key)
    if snapshot is None:
        return HTMLResponse("<p>The Career page is being prepared; try again in a moment.</p>",
                            status_code=503)
    try:
        svg = career.picture_svg(snapshot, picture=picture, track=track, theme=theme)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    name = f"sim-coach-career-{picture}.svg"
    return Response(content=svg, media_type="image/svg+xml",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/leaderboard", response_class=HTMLResponse)
def leaderboard_page(settings_error: str = "") -> str:
    """The local leaderboard and badges page — this PC's counted laps, by driver, and milestones.

    The numbers come from the kept snapshot (`core.leaderboard`, `.cache/leaderboard`), built in a
    process of its own: this request reads one JSON file and the switches (`leaderboard.json` in
    the state root) and no lap file. While a drive is being recorded nothing is built and the page
    shows the last snapshot with the time it was made; when the snapshot is not this pool's the
    page says it is preparing and asks `core.leaderboard_worker` once. Both switches off is a page
    that says so and still offers the control to switch them back on.
    """
    from core import leaderboard

    settings, problem = leaderboard.read_with_problem()
    if not settings["leaderboard"] and not settings["badges"]:
        return _page(leaderboard.page_body(None, settings, problem=problem,
                                           error=settings_error), "")
    if leaderboard.recording_now(SESSIONS_DIR):
        last = leaderboard.last_snapshot(SESSIONS_DIR)
        if last is None:
            return _page(leaderboard.page_body(None, settings, problem=problem,
                                               error=settings_error, waiting=True),
                         leaderboard.waiting_script())
        body = leaderboard.page_body(last, settings, problem=problem, error=settings_error,
                                     note=leaderboard.while_recording_note(last))
        return _page(body, "")
    with one_walk(), stored_only("the leaderboard page"):
        key = leaderboard.pool_key(SESSIONS_DIR)
        snapshot = leaderboard.load_snapshot(SESSIONS_DIR, key=key)
    if snapshot is None:
        if _STARTED_BY_MAIN and not leaderboard.start_build(SESSIONS_DIR):
            return _page(leaderboard.page_body(None, settings, problem=problem,
                                               error=settings_error, start_failed=True), "")
        return _page(leaderboard.page_body(None, settings, problem=problem,
                                           error=settings_error, preparing=True),
                     leaderboard.preparing_script(key))
    return _page(leaderboard.page_body(snapshot, settings, problem=problem, error=settings_error),
                 "")


@app.get("/api/leaderboard/status")
def leaderboard_status(key: str | None = None) -> dict:
    """Is the leaderboard snapshot ready? Asked by the page while it waits (two small file reads)."""
    from core import leaderboard

    with one_walk():
        return leaderboard.status(SESSIONS_DIR, key=key)


@app.post("/leaderboard/settings")
async def set_leaderboard_settings(request: Request):
    """Save the two switches: the page's own form (no script) or JSON. Nothing in a drive changes."""
    from core import leaderboard

    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    from_page = content_type == "application/x-www-form-urlencoded"
    if content_type == "application/json":
        try:
            payload: object = await request.json()
        except Exception:
            return JSONResponse({"detail": "the leaderboard settings must be a JSON object"},
                                status_code=400)
        if not isinstance(payload, dict):
            return JSONResponse({"detail": "the leaderboard settings must be a JSON object"},
                                status_code=400)
        fields: dict[str, object] = payload
    elif from_page:
        #: `request.form()` needs `python-multipart`, which this app does not ship and does not
        #: need: the page's own form is `application/x-www-form-urlencoded`, read here with the
        #: standard library. A checkbox has a hidden `0` before it, so the last value is the answer.
        raw = parse_qs((await request.body()).decode("utf-8", "replace"))
        fields = {key: values[-1] for key, values in raw.items() if values}
    else:
        return JSONResponse({"detail": "send the leaderboard settings as a form or as JSON"},
                            status_code=415)
    try:
        saved = leaderboard.save_settings(fields.get("leaderboard"), fields.get("badges"))
    except ValueError as exc:
        if from_page:
            return RedirectResponse(url="/leaderboard?settings_error=" + quote(str(exc), safe=""),
                                    status_code=303)
        return JSONResponse({"detail": str(exc)}, status_code=400)
    except OSError:
        sentence = ("the switches could not be saved: another program holds the settings file, "
                    "or the disk is full; nothing was changed")
        if from_page:
            return RedirectResponse(url="/leaderboard?settings_error=" + quote(sentence, safe=""),
                                    status_code=303)
        return JSONResponse({"detail": sentence}, status_code=400)
    if from_page:
        return RedirectResponse(url="/leaderboard", status_code=303)
    return JSONResponse(saved)


@app.get("/diagnostics", response_class=HTMLResponse)
def diagnostics_page() -> str:
    """The Problem report page: what the app knows about this PC, previewed first.

    The report is built from the app's own state and shown whole on the page. Reading
    the page writes nothing; only **Save report** asks `POST /api/diagnostics/report` to
    write the previewed text as one file under the state root. Nothing is sent anywhere.
    """
    from core import diagnostics

    text = diagnostics.build_report(app_version=APP_VERSION, sessions_dir=SESSIONS_DIR,
                                    state_root=state.state_root(),
                                    service_state=service_state)
    return _page(diagnostics.page_body(text), _script("", 0, main=False))


@app.post("/api/diagnostics/report")
def diagnostics_save(body: dict = Body(...)) -> JSONResponse:
    """Write the previewed problem report as one file — only from the page's button.

    The page sends the exact text it showed, so the saved file matches the preview.
    Text that is not a report, or that carries a path, token, certificate or user name,
    is refused with a sentence and nothing is written.
    """
    from core import diagnostics

    try:
        result = diagnostics.save_report((body or {}).get("text"), state_root=state.state_root())
    except diagnostics.ReportRefused as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500,
                            detail=f"the report could not be saved ({type(exc).__name__}); "
                                   "nothing was written") from exc
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.get("/backup", response_class=HTMLResponse)
def backup_page() -> str:
    """The Backup page — one button to back up everything, a check, and restore."""
    from core import backup

    body = backup.page_body(SESSIONS_DIR, state.state_root(), EXPORTS_DIR, app_version=APP_VERSION)
    return _page(body, _script("", 0, main=False))


@app.post("/api/backup")
def backup_create() -> JSONResponse:
    """Write one archive of everything into the backups folder and check the copy."""
    from core import backup

    try:
        result = backup.backup_everything(SESSIONS_DIR, state.state_root(),
                                          exports_dir=EXPORTS_DIR, app_version=APP_VERSION,
                                          tracks_dir=backup.tracks_folder())
    except backup.BackupRefused as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except backup.BackupError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"the backup could not be written: {exc}") from exc
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.post("/api/backup/verify")
def backup_check(body: dict = Body(...)) -> JSONResponse:
    """Check that a backup is complete — every file present, sized and hashed as listed."""
    from core import backup

    try:
        path = backup.resolve_backup(body or {}, state.state_root() / backup.BACKUPS_DIR)
        report = backup.verify_backup(path)
    except backup.BackupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"the backup could not be read: {exc}") from exc
    # the check itself answered: `ok` says whether the copy is complete and `problems` says what is
    # missing, so a damaged copy is a 200 with ok=false, never a success
    return JSONResponse(report, headers={"Cache-Control": "no-store"})


@app.post("/api/backup/restore")
def backup_restore(body: dict = Body(...)) -> JSONResponse:
    """Restore a backup into this Sim Coach folder with every file's size and time exact."""
    from core import backup, warm

    payload = body or {}
    try:
        path = backup.resolve_backup(payload, state.state_root() / backup.BACKUPS_DIR)
    except backup.BackupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        claim = warm.live_claim(SESSIONS_DIR)
    except Exception:
        claim = None
    if claim is not None:
        raise HTTPException(status_code=409,
                            detail="the background pass is still reading this folder; try the "
                                   "restore again when it has finished")
    try:
        result = backup.restore_backup(path, SESSIONS_DIR, state.state_root(),
                                       exports_dir=EXPORTS_DIR, tracks_dir=backup.tracks_folder(),
                                       replace=bool(payload.get("replace")))
    except backup.BackupRefused as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except backup.BackupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"the restore failed: {exc}") from exc
    backup.clear_caches()
    _REPORT_CACHE.clear()
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


def storage_answer() -> dict[str, Any]:
    """The disk the app uses — its drives, its store and its exports — and what is still free.

    The driver's choice (2026-12-14): one line at the bottom of History, the numbers only, with no
    button and nothing deleted. Every byte is counted from the files themselves, so the line and the
    Delete confirmation (`manage.folder_bytes`) can never disagree about a drive's size. Adding up the
    store takes about 60 ms on the rig, so the page asks for this after it is drawn, never while it
    builds: History's own time is unchanged.
    """
    from core import manage
    from core.state import state_root

    folders = list_session_folders(SESSIONS_DIR)
    drives = sum(manage.folder_bytes(folder) for folder in folders)
    store_dir = state_root() / ".cache"
    store = manage.folder_bytes(store_dir) if store_dir.is_dir() else 0
    exports = manage.folder_bytes(EXPORTS_DIR) if EXPORTS_DIR.is_dir() else 0
    usage = shutil.disk_usage(SESSIONS_DIR if SESSIONS_DIR.is_dir() else ROOT)
    disk = (SESSIONS_DIR.anchor or str(SESSIONS_DIR)).rstrip("\\/") or str(SESSIONS_DIR)
    human = manage.human_bytes
    sentence = (f"Disk: drives {human(drives)} ({len(folders)}) · store {human(store)} · "
                f"exports {human(exports)} · {human(usage.free)} free on {disk}")
    return {"drives": {"bytes": drives, "count": len(folders)}, "store": store, "exports": exports,
            "free": usage.free, "disk": disk, "sentence": sentence}


@app.get("/api/storage")
def storage() -> JSONResponse:
    """`storage_answer`, read-only. A disk that cannot be read is a 500 with the reason in words."""
    try:
        return JSONResponse(storage_answer(), headers={"Cache-Control": "no-store"})
    except OSError as exc:
        return JSONResponse({"detail": f"disk use could not be read: {exc}"}, status_code=500)


@app.post("/api/second-screen/open")
def open_second_screen_window() -> JSONResponse:
    """The footer's Second screen button: the live page as a window of its own
    (`second_screen.open_app_window`; the button's script names the same path, `OPEN_APP_WINDOW_PATH`).
    A POST, so only the app's own page on this PC can ask (`request_refusal`); it opens this run's own
    live address and nothing the request names. Why it could not is said in words, never replaced by
    something else."""
    from core import second_screen

    try:
        opened = second_screen.open_app_window()
    except second_screen.AppWindowRefused as exc:
        return JSONResponse({"detail": str(exc)}, status_code=409)
    except OSError as exc:
        return JSONResponse({"detail": f"the browser could not be started: {exc}"}, status_code=500)
    return JSONResponse(opened, headers={"Cache-Control": "no-store"})


def _storage_line() -> str:
    """History's last line: what the app's files take on the disk, filled in after the page is drawn.

    Without the page's script the line says so instead of showing a number it does not have.
    """
    script = r"""
(function () {
  const line = document.getElementById('storageline');
  if (!line) return;
  fetch('/api/storage', {cache: 'no-store'})
    .then((answer) => answer.json().then((body) => ({ok: answer.ok, body: body})))
    .then((result) => {
      line.textContent = result.ok ? result.body.sentence
        : 'Disk use could not be read: ' + (result.body.detail || 'no answer');
    })
    .catch((error) => { line.textContent = 'Disk use could not be read: ' + error; });
})();
"""
    return ('\n<p class="muted" id="storageline">Disk: working out what the drives, the store and the '
            'exports take…</p><noscript><p class="muted">Disk use is shown when the page\'s scripts '
            'run.</p></noscript>' + "<script>" + script + "</script>")


#: G21 item 8: the badge's own look and its one glow. It is here, in the History body, and not in
#: `_page`'s stylesheet: History is the only page with this badge, and that stylesheet is shared with
#: the Report and Session pages, which are pinned byte for byte (`_MOTION_CSS` is the motion switch's
#: and belongs with the switch).
#:
#: The glow is one short run of the badge's own green shadow — no new colour (it is `--good`, the
#: colour the pill is already painted in) and no size or shape that outlives it: `from` and `to` are a
#: zero shadow, so the last frame is the badge exactly as the page draws it and nothing is left on the
#: page for a later frame to tidy up. `prefers-reduced-motion` drops it in CSS as well as in the script,
#: because a still page is a promise the stylesheet should keep on its own.
_NEW_BEST_CSS = """
 /* G21 item 8: the History badge that says this drive set a new best. */
 .newbest { display: inline-block; font-size: .72rem; text-transform: uppercase;
            letter-spacing: .04em; color: #fff; background: var(--good); border-radius: 999px;
            padding: .1rem .45rem; vertical-align: middle; }
 .newbest.glow { animation: newbestglow .95s ease-out 1; }
 @keyframes newbestglow {
   from { box-shadow: 0 0 0 0 var(--good); }
   45%  { box-shadow: 0 0 .6rem .14rem var(--good); }
   to   { box-shadow: 0 0 0 0 var(--good); }
 }
 @media (prefers-reduced-motion: reduce) { .newbest.glow { animation: none; } }
"""


def _new_best_glow() -> str:
    """G21 item 8: the badge's stylesheet and the one script that asks the page's switch.

    Both ride at the foot of the History body, inside the page they belong to, so the frame — and the
    two pages the driver reads every lap — are untouched. The script asks
    `window.simcoachMotionOn('newbest', false)`: `teaches` is false, because a glow teaches nothing,
    so **calm** does not run it and **off** does not either, and `prefers-reduced-motion` never buys
    more than calm. It adds one class, once; the browser runs the animation and the script is done.
    No interval, no frame request, and a hidden page is never asked about.
    """
    return ("<style>" + _NEW_BEST_CSS + "</style><script>" + _new_best_js() + "</script>")


def _new_best_js() -> str:
    """The badge's glow, asked of the page's own motion switch — once, on load."""
    return r"""
(function () {
  const badges = document.querySelectorAll ? document.querySelectorAll('[data-newbest]') : [];
  if (!badges.length) return;
  function ask() {
    let allowed = false;
    try { allowed = !!(window.simcoachMotionOn && window.simcoachMotionOn('newbest', false)); }
    catch (error) { allowed = false; }
    for (let i = 0; i < badges.length; i += 1) badges[i].classList.toggle('glow', allowed);
  }
  // `window.simcoachMotionOn` is the frame's asking side and it is a script block *below* this one, so
  // the question is asked when the page has finished parsing rather than here. Nothing is remembered
  // between pages: every load asks once, and a glow that has run is over.
  if (document.readyState === 'loading' && document.addEventListener) {
    document.addEventListener('DOMContentLoaded', ask);
  } else {
    ask();
  }
})();
"""


def _manage_js() -> str:
    """G9: the two Delete buttons, each behind a confirmation that says what goes and what it frees."""
    return r"""
(function () {
  async function post(url, body) {
    const response = await fetch(url, {method: 'POST',
      headers: {'content-type': 'application/json'},
      body: body === undefined ? null : JSON.stringify(body)});
    let data = {};
    try { data = await response.json(); } catch (error) { data = {}; }
    if (!response.ok) throw new Error(data.detail || ('HTTP ' + response.status));
    return data;
  }
  // L10 (rig): the confirmation is drawn on the page, not with confirm()/alert(): some browsers
  // (embedded browser panes among them) refuse native dialogs silently, and the button then did nothing.
  function say(section, text, bad) {
    const line = section.querySelector('.managemsg');
    line.textContent = text;
    line.style.color = bad ? '#b00020' : '';
  }
  function ask(section, anchor, text, onYes) {
    for (const old of document.querySelectorAll('.confirmbox')) old.remove();
    const box = document.createElement('div');
    box.className = 'confirmbox';
    box.style.cssText = 'border:1px solid #b00020;border-radius:6px;padding:8px 10px;margin:6px 0;' +
                        'background:#fff5f5;white-space:pre-line';
    const message = document.createElement('div');
    message.textContent = text;
    const yes = document.createElement('button');
    yes.textContent = 'Yes, delete';
    yes.style.cssText = 'margin:6px 8px 0 0;color:#fff;background:#b00020;border:0;padding:4px 10px;border-radius:4px';
    const no = document.createElement('button');
    no.textContent = 'Cancel';
    no.style.marginTop = '6px';
    no.addEventListener('click', () => box.remove());
    yes.addEventListener('click', async () => {
      yes.disabled = true; no.disabled = true;
      yes.textContent = 'deleting…';
      try { await onYes(); } catch (error) { say(section, 'not deleted: ' + error.message, true); }
      box.remove();
    });
    box.append(message, yes, no);
    anchor.after(box);
  }
  const note = sessionStorage.getItem('simcoach.deleted');
  if (note) {
    sessionStorage.removeItem('simcoach.deleted');
    const [id, text] = JSON.parse(note);
    const section = document.querySelector('section.session[data-session="' + id + '"]');
    if (section) {
      say(section, text, false);
      const details = section.querySelector('details');
      if (details) details.open = true;
      section.scrollIntoView({block: 'start'});
    }
  }
  for (const button of document.querySelectorAll('button.delete')) {
    button.addEventListener('click', () => {
      const section = button.closest('section');
      const megabytes = (Number(button.dataset.bytes) / 1048576).toFixed(1);
      ask(section, button.parentElement,
          'Delete the whole session ' + button.dataset.session + '?\n' +
          'This removes the folder: ' + button.dataset.laps + ' lap(s), ' + megabytes +
          ' MB freed. It cannot be undone.',
          async () => {
            const result = await post('/api/sessions/' + encodeURIComponent(button.dataset.session) + '/delete');
            const gone = document.createElement('p');
            gone.className = 'muted';
            gone.textContent = result.sentence || 'deleted';
            section.replaceWith(gone);
          });
    });
  }
  for (const form of document.querySelectorAll('form.deletelaps')) {
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      const section = form.closest('section');
      const laps = [...form.querySelectorAll('input:checked')].map((node) => Number(node.value));
      if (!laps.length) { say(section, 'tick the laps to delete first', true); return; }
      ask(section, form.querySelector('button[type=submit]'),
          'Delete lap(s) ' + laps.join(', ') + ' from ' + form.dataset.session + '?\n' +
          'Their lap files and their rows in raw.csv.gz go, and the analysis is rebuilt ' +
          'without them. It cannot be undone.',
          async () => {
            const result = await post('/api/sessions/' + encodeURIComponent(form.dataset.session) +
                                      '/laps/delete', {laps: laps});
            sessionStorage.setItem('simcoach.deleted',
                                   JSON.stringify([form.dataset.session, result.sentence || 'deleted']));
            location.reload();
          });
    });
  }
  // the driver's name beside a drive — saved to `driver.json` through the app, then the page
  // reloads so the all-time bests, progress and clean-up read the pool under the new name.
  const named = sessionStorage.getItem('simcoach.named');
  if (named) {
    sessionStorage.removeItem('simcoach.named');
    const [id, text] = JSON.parse(named);
    const saved = document.querySelector('button.setdriver[data-session="' + id + '"]');
    const line = saved ? saved.closest('.driverbox').querySelector('.drivermsg') : null;
    if (line) line.textContent = ' ' + text;
  }
  for (const button of document.querySelectorAll('button.setdriver')) {
    button.addEventListener('click', async () => {
      const box = button.closest('.driverbox');
      const field = box ? box.querySelector('input.drivername') : null;
      const line = box ? box.querySelector('.drivermsg') : null;
      const value = field ? field.value.trim() : '';
      button.disabled = true;
      if (line) { line.textContent = ' saving…'; line.style.color = ''; }
      try {
        const result = await post('/api/sessions/' + encodeURIComponent(button.dataset.session) +
                                  '/driver', {driver: value});
        // kept over the reload, or the sentence would be gone before it is read
        sessionStorage.setItem('simcoach.named',
                               JSON.stringify([button.dataset.session, result.sentence || 'saved']));
        location.reload();
      } catch (error) {
        if (line) { line.textContent = ' not saved: ' + error.message; line.style.color = '#b00020'; }
        button.disabled = false;
      }
    });
  }
})();
"""


# ------------------------------------------------------------------------------------------------
# Source selection (CONTRACT §4 A5): settings, then native AMS2, then the SimHub bridge, then replay.
# ------------------------------------------------------------------------------------------------


def _bridge_heartbeat(port: int, wait_s: float) -> bool:
    """Does a §11 `hello` arrive within `wait_s`? That is A5's test for "SimHub is the source"."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.bind(("127.0.0.1", port))
    except OSError:
        probe.close()
        return True          # something already listens there: treat it as a live bridge
    probe.settimeout(0.1)
    deadline = time.perf_counter() + wait_s
    try:
        while time.perf_counter() < deadline:
            try:
                data, _origin = probe.recvfrom(65_507)
            except OSError:          # a timeout is an OSError on every platform CPython ships for
                continue
            if b'"hello"' in data:
                return True
        return False
    finally:
        # the adapter rebinds immediately; a datagram lost in the gap is harmless, the plugin repeats
        # hello every second (§11)
        probe.close()


def _choose_source(args: argparse.Namespace):
    """Build the adapter and its config, following A5's order and saying which one was chosen."""
    from core.contract import AdapterConfig

    if args.replay:
        from ingest.replay import ReplayAdapter

        return (ReplayAdapter(),
                AdapterConfig(session_path=str(Path(args.replay)), replay_speed=args.speed),
                "replay (given on the command line)")

    source = args.source
    if source == "auto":
        if os.name != "nt":
            # the native reader is Windows shared memory; elsewhere the bridge is the only live source
            # that can work, so there is nothing to probe for
            source = "simhub"
        elif _bridge_heartbeat(args.simhub_port, 2.0):
            source = "simhub"
        else:
            source = "native"
    if source == "simhub":
        from ingest.simhub import SimHubAdapter

        return (SimHubAdapter(args.simhub_port),
                AdapterConfig(source="simhub", settings={"simhub_port": args.simhub_port}),
                f"SimHub bridge on 127.0.0.1:{args.simhub_port}")

    from ingest.ams2.native import AMS2Adapter

    return AMS2Adapter(), AdapterConfig(source="native_ams2"), "AMS2 shared memory"


def _free_port(preferred: int, tries: int = 20) -> int:
    """The first port from `preferred` that can be bound, so two instances do not fight silently."""
    import socket as _socket

    for candidate in range(preferred, preferred + tries):
        probe = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        try:
            probe.bind(("127.0.0.1", candidate))
            return candidate
        except OSError:
            continue
        finally:
            probe.close()
    return preferred


def main() -> None:
    global _service, _STARTED_BY_MAIN
    _STARTED_BY_MAIN = True
    parser = argparse.ArgumentParser(prog="core.serve", description="Run the Sim Coach local server.")
    parser.add_argument("--port", type=int, default=None,
                        help="default 8765, or 8766 for a replay: a replay never takes the live port")
    parser.add_argument("--replay", metavar="SESSION", help="replay a recorded session folder")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--speed", type=float, default=1.0, help="replay speed; 0 = as fast as possible")
    parser.add_argument("--source", choices=("auto", "native", "simhub"), default="auto",
                        help="which adapter to record from: auto listens 2 s for the SimHub bridge, otherwise AMS2")
    parser.add_argument("--simhub-port", type=int, default=8766,
                        help="UDP port the SimHub plugin sends to")
    parser.add_argument("--no-second-screen", action="store_true",
                        help="do not open the read-only second listener (a test or a measurement)")
    # LOCAL FIX L28 (rig 2026-12-10): the driver chooses the warm-up's worker count at start
    parser.add_argument("--warm-workers", default=None, metavar="N",
                        help="how many processes share a warm-up rebuild (default: auto, a quarter "
                             "of the cores, at most 8); one while a game runs")
    args = parser.parse_args()
    if args.warm_workers:
        os.environ["SIMCOACH_WARM_WORKERS"] = str(args.warm_workers)
    if args.port is None:
        args.port = REPLAY_PORT if args.replay else DEFAULT_PORT
    args.port = _free_port(args.port)

    from ingest.service import RecorderService

    adapter, cfg, chosen = _choose_source(args)

    from ingest.lifecycle import remove_discarded, repair_at_start

    remove_discarded(SESSIONS_DIR)     # an empty folder the last close was refused deleting
    repair_at_start(SESSIONS_DIR)      # a session the window-close killed is repaired, not left to the driver
    _service = RecorderService(adapter, SESSIONS_DIR, cfg)   # started by the lifespan, after the bind

    url = f"http://127.0.0.1:{args.port}/"
    print(f"[Sim Coach] {APP_VERSION} · contract {CONTRACT_VERSION}")
    print(f"[Sim Coach] source: {chosen}")
    # v0.3.30 item 7 (A): the read-only second listener, in this process — one socket, one thread that
    # sleeps until a tablet asks, no new process. The address and its token are printed here because
    # this is the window the driver already reads; the same address is a QR code in the page's own
    # footer (and bigger on its pairing page), so the driver never types an IP. `--no-second-screen` is for a
    # test or a measurement run; a port that is taken is said plainly and the app runs without it.
    screen = None
    if not args.no_second_screen:
        from core import second_screen

        # the same offset for every instance: 8765 -> 8787, a replay's 8766 -> 8788. `state` and
        # `sessions_dir` are this module's own: `python -m core.serve` (start.bat) runs it as
        # `__main__`, so `import core.serve` from the listener would be a second copy whose
        # `_service` is None — measured answering "no source attached" during a replay.
        screen = second_screen.start_in_process(
            port=second_screen.DEFAULT_PORT + (args.port - DEFAULT_PORT),
            state=service_state, sessions_dir=SESSIONS_DIR, persist_token=True)
        if screen is not None:
            # v0.3.31 item 2a: the console says what the footer says, and it does not print a 127.0.0.1
            # address as if a tablet could open it — the rig's driver read exactly that, scanned it, and
            # nothing worked. `persist_token` is this call's alone: the token lives in
            # `.cache/second_screen/token` so a paired tablet survives a restart (item 2c).
            tablet = screen.tablet_address()
            if tablet is None:
                print(f"[Sim Coach] second screen: {second_screen.no_tablet_address_sentence()}")
                print(f"[Sim Coach]   this PC can still open it: {screen.urls('127.0.0.1')['live']}")
            else:
                print(f"[Sim Coach] second screen: {screen.urls(tablet)['live']}")
                print("[Sim Coach]   read-only; on the private network only, and the token above is the "
                      "key. The page's footer shows the same address as a QR code, and the token is kept "
                      "on disk so a paired tablet survives a restart.")
            # v0.3.34: **https is the second screen's normal way, and the console says which one this run
            # is.** With a certificate every address above is https and the page can hold the screen with
            # the browser's own wake lock; without one it is http, the clip is the fallback, and the one
            # command that changes it is printed here rather than left in a document the driver has to
            # find. Both lines are two lines: this console is read while the game is starting.
            if screen.scheme == "https":
                print("[Sim Coach]   https: a device trusts this PC's certificate once — on the pairing "
                      "page, tap the profile (iPad/iPhone) or the .cer (Android), then open the same "
                      "address again.")
            else:
                print("[Sim Coach]   to hold the screen (https): python -c \"from core import "
                      "second_screen; print(second_screen.make_certificate())\" — then start the app "
                      "again and trust it once per device.")
    print(f"[Sim Coach] open {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    import uvicorn

    try:
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    finally:
        from core import second_screen as _second_screen

        _second_screen.stop_current()


if __name__ == "__main__":
    main()
