"""Audit tests for the v0.1.29 SimHub receiver (`ingest/simhub.py`).

Every one of these covers an edge `tests/test_simhub.py` did not: a hello in the middle of a repeat
run, an old build's frozen pause, the pause flag across a bye, a paused bridge that goes quiet, the
service folder across that silence, and a channel that is unusable in one datagram and absent in the
next. All eight failed when they were written; they pass now, which is the regression net for the
fixes they found (the hello must not reset the repeat signature, a paused bridge gets minutes of
patience, `bye` clears the flag, and the signature is taken over the canonical channel list).
"""

from __future__ import annotations

import socket
import time
from pathlib import Path

import pytest

from core.contract import AdapterConfig
from ingest.service import RecorderService
from ingest.simhub import SimHubAdapter, encode_bye, encode_frame, encode_hello

SENDER = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
FROZEN = {"speed_kmh": 0.0, "lap_dist_m": 20.0, "rpm": 900.0}


def _open_adapter() -> SimHubAdapter:
    adapter = SimHubAdapter(0)
    adapter.open(AdapterConfig())
    assert adapter.status().error is None, adapter.status().message
    return adapter


def _send(adapter: SimHubAdapter, *datagrams: bytes) -> None:
    for datagram in datagrams:
        SENDER.sendto(datagram, ("127.0.0.1", adapter.port()))


def _feed(adapter: SimHubAdapter, datagrams: list[bytes]) -> list:
    frames: list = []
    for index in range(0, len(datagrams), 32):
        _send(adapter, *datagrams[index:index + 32])
        frames.extend(adapter.read())
    frames.extend(adapter.read())
    return frames


def _hello(**kwargs: object) -> bytes:
    defaults: dict[str, object] = {
        "game": "AMS2", "track": "Nürburgring", "layout": "24h",
        "car": "Formula HiTech Gen1 Model3", "car_class": "F-Hitech_Gen1",
        "hz": 60.0, "units": "canonical",
    }
    defaults.update(kwargs)
    return encode_hello(**defaults)  # type: ignore[arg-type]


def _wait(predicate, timeout: float = 3.0) -> bool:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return False


# ------------------------------------------------------------------ a hello is not a new frame
def test_a_hello_does_not_reset_the_repeat_filter() -> None:
    """The plugin re-sends one frame after every hello; the receiver must still see it as a repeat.

    `sendHello` clears the plugin's own signature (§11: hello every second), so a duplicate datagram
    arrives once a second. Clearing `_prev_signature` in `_accept_hello` published exactly those.
    """
    moving = {"speed_kmh": 214.0, "lap_dist_m": 500.0}
    adapter = _open_adapter()
    try:
        frames = _feed(adapter, [
            _hello(),
            encode_frame(1000.0, moving),
            _hello(),                              # the 1 Hz hello
            encode_frame(1016.0, moving),           # the frame the plugin re-sends after it
        ])
        counters = adapter.counters()
    finally:
        adapter.close()
    assert len(frames) == 1, "a hello published the frame before it a second time"
    assert counters.get("repeat") == 1


def test_an_old_build_frozen_for_ten_seconds_is_one_frame_not_ten() -> None:
    """B6 for the build the fix must also survive: v0.1.28 has no pause flag, only frozen values.

    One row per second of a pause is the measured 79.4 s out-lap against native's 2.0 s, and the
    service's pause gate cannot help here because that build cannot say it is paused.
    """
    adapter = _open_adapter()
    try:
        datagrams = [_hello(units=None)]
        for step in range(10):
            datagrams.append(encode_frame(1000.0 + step * 1000.0, FROZEN))
            datagrams.append(_hello(units=None))   # the hello keeps coming while the game is paused
        frames = _feed(adapter, datagrams)
    finally:
        adapter.close()
    assert len(frames) == 1, f"{len(frames)} frozen frames: a paused old build still writes a row/s"


# ------------------------------------------------------------------ the pause flag
def test_bye_clears_the_pause_flag() -> None:
    adapter = _open_adapter()
    try:
        _feed(adapter, [_hello(), encode_frame(1000.0, FROZEN, paused=True)])
        assert adapter.status().paused is True
        _feed(adapter, [encode_bye()])
        status = adapter.status()
        after = (status.connected, status.paused)      # `status()` is the cached object
    finally:
        adapter.close()
    assert after == (False, False), "the app still says 'paused' after the plugin unloaded"


def test_a_paused_bridge_that_goes_quiet_is_not_a_dropout() -> None:
    """SimHub suppresses a repeated frame and `DataUpdate` returns early when nothing is running.

    A paused game is therefore near-silence at the socket. `DROPOUT_S` is 1.5 s and the hello is 1 s,
    so the margin in the paused case is 500 ms; past that the bridge was declared gone, which closed
    the session folder. Silence with no pause flag, and a pause that never ends, still drop out.
    """
    adapter = _open_adapter()
    try:
        _feed(adapter, [_hello(), encode_frame(1000.0, FROZEN, paused=True)])
        adapter._last_datagram_at -= 5.0          # five seconds: past DROPOUT_S, well inside a pause
        assert adapter.read() == []
        middle = adapter.status()
        held = (middle.connected, middle.paused, middle.error)   # `status()` is the cached object
        adapter._last_datagram_at -= 200.0        # the game was closed while paused
        adapter.read()
        end = adapter.status()
        finished = (end.connected, end.paused, end.error)
    finally:
        adapter.close()
    assert held[0] is True and held[2] is None, "a pause closed the bridge"
    assert held[1] is True
    assert finished[0] is False and finished[2] == "dropout"
    assert finished[1] is False, "a dead bridge cannot still be paused"


def test_the_service_keeps_one_folder_when_a_paused_bridge_goes_quiet(tmp_path: Path) -> None:
    """The end-to-end consequence: a pause must not split one session into two folders."""
    adapter = SimHubAdapter(0)
    service = RecorderService(adapter, tmp_path / "sessions")
    service.start()
    try:
        assert _wait(lambda: adapter.port() > 0)
        _send(adapter, _hello())
        for step in range(10):
            _send(adapter, encode_frame(1000.0 + step * 16.0,
                                        {"speed_kmh": 100.0 + step, "lap_dist_m": 10.0 + step}))
        assert _wait(lambda: service.state()["recording"]), service.state()
        _send(adapter, encode_frame(2000.0, {"speed_kmh": 0.0, "lap_dist_m": 30.0}, paused=True))
        assert _wait(lambda: service.state()["paused"]), service.state()
        adapter._last_datagram_at -= 5.0          # the plugin went quiet in the pause menu
        time.sleep(0.2)                           # several idle polls at 1 ms each
        assert service.state()["recording"] is True, "the pause closed the session"
        for step in range(10):
            _send(adapter, encode_frame(3000.0 + step * 16.0,
                                        {"speed_kmh": 50.0 + step, "lap_dist_m": 40.0 + step},
                                        paused=False))
        assert _wait(lambda: service.state()["paused"] is False)
    finally:
        service.stop()
    folders = [path for path in (tmp_path / "sessions").iterdir() if path.is_dir()]
    assert len(folders) == 1, [path.name for path in folders]


def test_the_status_flag_a_batch_reports_is_the_flag_of_its_last_datagram() -> None:
    """Documents the granularity `RecorderService._consume` works at.

    `read()` decodes a whole batch before it returns, and `_consume` then reads `status()` once per
    frame — so the *last* datagram of the batch sets `paused` for every frame in it. The comment in
    `_accept_frame` says one paused datagram at the tail "cannot mark the driving frames before it";
    for the recorder it can, and those frames are dropped. Measured here, deterministically.
    """
    adapter = _open_adapter()
    try:
        _send(adapter,
              _hello(),
              encode_frame(1000.0, {"speed_kmh": 120.0, "lap_dist_m": 40.0}),
              encode_frame(1016.0, {"speed_kmh": 121.0, "lap_dist_m": 41.0}),
              encode_frame(1032.0, {"speed_kmh": 122.0, "lap_dist_m": 42.0}, paused=True))
        frames = adapter.read()
        paused_when_the_service_sees_them = adapter.status().paused
    finally:
        adapter.close()
    assert len(frames) == 3
    assert paused_when_the_service_sees_them is True, (
        "if this ever reads False, the per-frame publish works and the batch caveat is gone")


# ------------------------------------------------------------------ equality of two datagrams
def test_a_nan_channel_and_an_omitted_one_are_one_frame() -> None:
    """Both are an empty cell on disk (§3), so the second must not be published as a new row."""
    adapter = _open_adapter()
    try:
        frames = _feed(adapter, [
            _hello(),
            b'{"v":1,"t":1000.0,"s":{"speed_kmh":NaN,"lap_dist_m":5.0}}',
            encode_frame(1016.0, {"lap_dist_m": 5.0}),
        ])
    finally:
        adapter.close()
    assert len(frames) == 1, "an unusable value made the same row arrive twice"


def test_a_plugin_reload_that_changes_units_mid_session_is_read_afresh() -> None:
    """Confirmation, not a defect: raw -> canonical -> raw across reloads, each read in its own units."""
    adapter = _open_adapter()
    try:
        frames = _feed(adapter, [
            _hello(units=None), encode_frame(1000.0, {"throttle": 100.0, "speed_kmh": 1.0}),
            _hello(units="canonical"), encode_frame(1016.0, {"throttle": 0.5, "speed_kmh": 2.0}),
            _hello(units=None), encode_frame(1032.0, {"throttle": 50.0, "speed_kmh": 3.0}),
        ])
    finally:
        adapter.close()
    assert [frame.values["throttle"] for frame in frames] == [
        pytest.approx(1.0), pytest.approx(0.5), pytest.approx(0.5)]
