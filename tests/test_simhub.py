"""Acceptance for the SimHub bridge receiver (CONTRACT §11, `ingest/simhub.py`).

Every test here uses a real UDP socket on 127.0.0.1 — the same transport the plugin uses — so the
receiver is never tested against a function call it would not make in production. The datagrams are
built by `ingest.simhub.encode_*`, which is the executable form of §11, and by values from
`ingest.ams2.shm.build_blob`, so the fixtures carry what the game actually exposes.
"""

from __future__ import annotations

import json
import math
import socket
import time
from pathlib import Path

import pytest

from core.contract import CANONICAL_COLUMNS, AdapterConfig, Frame
from core.csvio import read_raw
from core.session import read_json
from ingest.ams2 import shm
from ingest.check import main as check_main
from ingest.recorder import Recorder
from ingest.service import RecorderService
from ingest.simhub import (
    CONTRACT_DATAGRAM_BYTES,
    SimHubAdapter,
    encode_bye,
    encode_frame,
    encode_hello,
    six_significant,
)
from ingest.synthetic import SyntheticTrack, write_session
from laps.split import paused_seconds

SENDER = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


# ------------------------------------------------------------------------------- the harness
def _open_adapter() -> SimHubAdapter:
    """An adapter bound to an ephemeral loopback port (`open()` keeps whatever the kernel picked)."""
    adapter = SimHubAdapter(0)
    adapter.open(AdapterConfig())
    assert adapter.status().error is None, adapter.status().message
    return adapter


def _send(adapter: SimHubAdapter, *datagrams: bytes) -> None:
    for datagram in datagrams:
        SENDER.sendto(datagram, ("127.0.0.1", adapter.port()))


def _feed(adapter: SimHubAdapter, datagrams: list[bytes]) -> list[Frame]:
    """Send and drain in small chunks, so neither socket buffer overflows and nothing is dropped.

    Dropped datagrams are legal (§11) but they would make a value comparison meaningless, so the
    harness keeps at most 32 datagrams in flight — 46 kB at the measured 1450 bytes per frame, under
    the 64 kB default receive buffer of a Windows socket.
    """
    frames: list[Frame] = []
    for index in range(0, len(datagrams), 32):
        _send(adapter, *datagrams[index:index + 32])
        frames.extend(adapter.read())
    frames.extend(adapter.read())
    return frames


def _hello(**kwargs: object) -> bytes:
    defaults: dict[str, object] = {
        "game": "AMS2",
        "track": "Nürburgring",
        "layout": "24h",
        "car": "Formula HiTech Gen1 Model3",
        "car_class": "F-Hitech_Gen1",
        "hz": 60.0,
        # the tests feed canonical values, so the hello must promise what the v0.1.29 plugin
        # promises; the raw-plugin path has its own test, with `units=None`
        "units": "canonical",
    }
    defaults.update(kwargs)
    return encode_hello(**defaults)  # type: ignore[arg-type]


def _native_values(**kwargs: object) -> dict[str, object]:
    """The canonical values the AMS2 reader produces for one snapshot — the plugin's input."""
    return dict(shm.parse(bytes(shm.build_blob(**kwargs))).values)  # type: ignore[arg-type]


# ------------------------------------------------------------------------------- the happy path
def test_a_frame_from_the_native_reader_arrives_with_the_same_values() -> None:
    adapter = _open_adapter()
    try:
        native = _native_values(speed_ms=50.0, steering=0.25, gear=4, lap_dist_m=1234.5)
        frames = _feed(adapter, [
            _hello(capabilities={name: True for name in native}),
            encode_frame(1000.0, native),
        ])
        assert len(frames) == 1
        frame = frames[0]
        assert set(frame.values) <= set(native), "the bridge invented a channel"
        for name, value in native.items():
            if value is None:
                # §11 omits a missing channel; either spelling is "empty" on disk, none is a zero
                assert frame.values.get(name) is None, f"{name} became a value"
            elif isinstance(value, int):
                assert frame.values[name] == value, name
            else:
                assert frame.values[name] == pytest.approx(value, rel=5e-6), name
        # §4 A8: the first frame sits at the rebased origin, not at the plugin's 1000 ms
        assert frame.t_s == pytest.approx(0.0, abs=1.0)
        assert adapter.status().connected is True
        assert adapter.status().game == "AMS2"
        assert adapter.status().car == "Formula HiTech Gen1 Model3"
    finally:
        adapter.close()


def test_the_plugin_interval_survives_and_is_not_the_arrival_time() -> None:
    adapter = _open_adapter()
    try:
        _send(adapter, _hello())
        adapter.read()
        stamps = []
        for step, t_ms in enumerate((10_000.0, 10_040.0, 10_080.0)):
            # the values must differ: an exact repeat is dropped on purpose (B6, below)
            _send(adapter, encode_frame(t_ms, {"speed_kmh": 100.0 + step, "lap_dist_m": 10.0}))
            stamps.extend(adapter.read())
        assert len(stamps) == 3
        assert stamps[1].t_s - stamps[0].t_s == pytest.approx(0.040, abs=1e-6)
        assert stamps[2].t_s - stamps[1].t_s == pytest.approx(0.040, abs=1e-6)
    finally:
        adapter.close()


def test_a_reloaded_plugin_clock_never_rewinds_the_session() -> None:
    adapter = _open_adapter()
    try:
        _send(adapter, _hello())
        adapter.read()
        _send(adapter, encode_frame(500_000.0, {"speed_kmh": 100.0}))
        first = adapter.read()
        _send(adapter, encode_frame(0.0, {"speed_kmh": 100.0}))       # Stopwatch restarted at zero
        second = adapter.read()
        assert len(first) == 1 and len(second) == 1
        assert second[0].t_s > first[0].t_s
        assert adapter.counters().get("duplicate", 0) == 0
    finally:
        adapter.close()


# ------------------------------------------------------------------------------- units, gear, pause
def test_raw_simhub_units_are_normalised_by_the_receiver() -> None:
    """B4: the v0.1.28 plugin forwards SimHub's own numbers; they must not be recorded raw.

    The ratios are the rig's: throttle/brake 0–100, both accelerations m/s², `long_g` inverted.
    """
    adapter = _open_adapter()
    try:
        frames = _feed(adapter, [
            _hello(units=None),               # an old build sends no `units` key at all
            encode_frame(1000.0, {"throttle": 100.0, "brake": 25.0, "clutch": 50.0,
                                  "lat_g": 9.81, "long_g": -9.81, "speed_kmh": 100.0}),
        ])
        assert len(frames) == 1
        values = frames[0].values
        assert values["throttle"] == pytest.approx(1.0)
        assert values["brake"] == pytest.approx(0.25)
        assert values["clutch"] == pytest.approx(0.5)
        assert values["lat_g"] == pytest.approx(1.0)
        assert values["long_g"] == pytest.approx(1.0), "m/s² and inverted: ÷ −9.81"
        assert values["speed_kmh"] == pytest.approx(100.0), "speed needs no conversion"
        assert adapter.provenance()["units_normalised_by"] == "receiver"
    finally:
        adapter.close()


def test_a_hello_that_promises_canonical_units_is_not_converted_twice() -> None:
    adapter = _open_adapter()
    try:
        frames = _feed(adapter, [
            _hello(units="canonical"),
            encode_frame(1000.0, {"throttle": 0.5, "brake": 0.1, "lat_g": -0.3, "long_g": 0.2}),
        ])
        assert len(frames) == 1
        values = frames[0].values
        assert (values["throttle"], values["brake"]) == (pytest.approx(0.5), pytest.approx(0.1))
        assert (values["lat_g"], values["long_g"]) == (pytest.approx(-0.3), pytest.approx(0.2))
        assert adapter.provenance()["units_normalised_by"] == "plugin"
    finally:
        adapter.close()


def test_gear_text_neutral_and_reverse_become_numbers() -> None:
    """B5: SimHub's `Gear` is text; `Convert.ToDouble` drops `N` and `R`."""
    def datagram(t_ms: float, gear: object, speed: float) -> bytes:
        # written by hand: §11's encoder carries numbers only, and text is exactly the case that
        # used to be lost, so the test cannot ask the encoder to produce it
        return json.dumps({"v": 1, "t": t_ms, "s": {"gear": gear, "speed_kmh": speed}}).encode()

    adapter = _open_adapter()
    try:
        frames = _feed(adapter, [
            _hello(units=None),
            datagram(1000.0, "N", 0.0),
            datagram(1016.0, "R", -1.0),
            datagram(1032.0, "3", 90.0),
            datagram(1048.0, 4, 120.0),
        ])
        assert [frame.values["gear"] for frame in frames] == [0, -1, 3, 4]
    finally:
        adapter.close()


def test_a_repeated_frame_is_dropped_and_counted() -> None:
    """B6: 14 % of the bridge's datagrams repeat the previous one exactly."""
    adapter = _open_adapter()
    try:
        same = {"speed_kmh": 214.0, "lap_dist_m": 500.0, "rpm": 9000.0}
        frames = _feed(adapter, [
            _hello(),
            encode_frame(1000.0, same),
            encode_frame(1016.0, same),                       # repeat
            encode_frame(1032.0, same),                       # repeat
            encode_frame(1048.0, {**same, "speed_kmh": 215.0}),
        ])
        assert len(frames) == 2, "a repeat became a row"
        assert adapter.counters()["repeat"] == 2
        # the surviving interval spans the dropped datagrams: time still advances
        assert frames[1].t_s - frames[0].t_s == pytest.approx(0.048, abs=1e-6)
    finally:
        adapter.close()


def test_each_returned_frame_carries_one_evidence_entry() -> None:
    """§16 N2: the bridge has no writer counter, so only the pause flag is evidence."""
    adapter = _open_adapter()
    try:
        frames = _feed(adapter, [_hello(), encode_frame(1000.0, {"speed_kmh": 1.0}),
                                 encode_frame(1016.0, {"speed_kmh": 2.0})])
        assert len(frames) == 2
        evidence = adapter.drain_evidence()
        assert len(evidence) == 2, "one entry per frame, or the fold misaligns"
        assert all(item["seq"] is None and item["seq_delta"] is None for item in evidence), \
            "SimHub's send rate is not the game's update rate: a writes-missed count would be fiction"
        assert adapter.drain_evidence() == [], "evidence must not be handed out twice"
    finally:
        adapter.close()


def test_the_measured_rate_is_the_value_change_rate_not_the_datagram_rate() -> None:
    """F4: dropping repeats must leave `sample_hz` at the game's rate, not the plugin's."""
    adapter = _open_adapter()
    try:
        _send(adapter, _hello())
        adapter.read()
        t = 0.0
        for step in range(120):
            values = {"speed_kmh": 100.0 + step, "lap_dist_m": 10.0 + step}
            for _ in range(3):                     # 60 Hz datagrams, 20 Hz of real change
                _send(adapter, encode_frame(t, values))
                t += 1000.0 / 60.0
            adapter.read()
        assert adapter.counters()["repeat"] == 240
        assert adapter.status().sample_hz_measured == pytest.approx(20.0, rel=0.02)
    finally:
        adapter.close()


def test_a_pause_arrives_as_a_flag_and_survives_the_deduplication() -> None:
    """B3: SimHub keeps sending while the game is paused; the frozen frames must be marked."""
    adapter = _open_adapter()
    try:
        frozen = {"speed_kmh": 0.0, "lap_dist_m": 10.0, "rpm": 900.0}
        frames = _feed(adapter, [
            _hello(),
            encode_frame(1000.0, frozen, paused=False),
            encode_frame(1016.0, frozen, paused=True),
            encode_frame(1032.0, frozen, paused=True),        # repeat while paused: still dropped
            encode_frame(1100.0, frozen, paused=False),       # unpaused, car has not moved yet
        ])
        assert len(frames) == 3, "the unpause was swallowed by the repeat filter"
        assert adapter.counters()["repeat"] == 1
        assert adapter.status().paused is False
        assert adapter.provenance()["pause_carried"] is True
    finally:
        adapter.close()


def test_the_hello_says_whether_the_pause_flags_resolved() -> None:
    """B3 evidence: "never paused" and "this SimHub build has no GamePaused" must not look alike."""
    adapter = _open_adapter()
    try:
        _feed(adapter, [_hello(flags={"paused": True, "in_menu": False})])
        assert adapter.provenance()["flag_capability"] == {"paused": True, "in_menu": False}
    finally:
        adapter.close()


def test_in_menu_is_a_frozen_frame_too() -> None:
    adapter = _open_adapter()
    try:
        frames = _feed(adapter, [_hello(), encode_frame(1000.0, {"speed_kmh": 0.0}, in_menu=True)])
        assert len(frames) == 1
        assert adapter.status().paused is True
    finally:
        adapter.close()


def test_the_simhub_game_name_maps_to_the_native_one() -> None:
    """B2: the identity key is (game, track, layout, car); `Automobilista2` split it from `AMS2`."""
    adapter = _open_adapter()
    try:
        frames = _feed(adapter, [_hello(game="Automobilista2"),
                                 encode_frame(1000.0, {"speed_kmh": 100.0, "lap_dist_m": 5.0})])
        assert len(frames) == 1
        assert adapter.status().game == "AMS2"
        assert adapter.provenance()["game_name_reported"] == "Automobilista2"
    finally:
        adapter.close()


def test_a_hello_without_a_game_name_holds_frames_instead_of_opening_an_unknown_session() -> None:
    """The plugin's first hello comes from Init, before SimHub has seen a game."""
    adapter = _open_adapter()
    try:
        _send(adapter, _hello(game=""))
        assert adapter.read() == []
        status = adapter.status()
        assert status.error == "no-game" and status.connected is False
        assert adapter.counters().get("no-identity", 0) == 0
        frames = _feed(adapter, [_hello(game="Automobilista2"),
                                 encode_frame(1100.0, {"speed_kmh": 90.0, "lap_dist_m": 7.0})])
        assert len(frames) == 1 and adapter.status().game == "AMS2"
    finally:
        adapter.close()


# ------------------------------------------------------------------------------- bad datagrams
def test_a_truncated_datagram_is_skipped_and_the_next_frame_still_arrives() -> None:
    adapter = _open_adapter()
    try:
        _send(adapter, _hello())
        adapter.read()
        good = encode_frame(1000.0, {"speed_kmh": 200.0, "lap_dist_m": 500.0})
        _send(adapter, good[: len(good) // 2])                        # a datagram cut in half
        assert adapter.read() == []
        assert adapter.status().error == "bad-datagram"
        assert adapter.counters()["bad-datagram"] == 1
        frames = _feed(adapter, [encode_frame(1016.0, {"speed_kmh": 201.0, "lap_dist_m": 505.0})])
        assert len(frames) == 1, "the receiver stopped reading after one bad datagram"
        assert frames[0].values["speed_kmh"] == pytest.approx(201.0)
    finally:
        adapter.close()


def test_a_wrong_version_datagram_is_refused_with_the_numbers_in_the_message() -> None:
    adapter = _open_adapter()
    try:
        _send(adapter, _hello())
        adapter.read()
        _send(adapter, encode_frame(1000.0, {"speed_kmh": 100.0}, version=2))
        assert adapter.read() == []
        status = adapter.status()
        assert status.error == "wrong-version"
        assert "v2" in (status.message or "") and "v1" in (status.message or "")
        assert adapter.counters()["wrong-version"] == 1
        assert adapter.provenance()["wire_format"] == "simhub-json-v1"
    finally:
        adapter.close()


def test_an_unknown_channel_and_an_infinity_never_reach_a_frame() -> None:
    """A typo in the plugin must not raise inside the recorder thread (§4 A1, §3)."""
    adapter = _open_adapter()
    try:
        _send(adapter, _hello(capabilities={"speed_kmh": True}))
        adapter.read()
        payload = (b'{"v":1,"t":1000.0,"s":{"speed_kmh":Infinity,"lap_dist_m":10.0,'
                   b'"tyre_temp_fl_c":NaN,"speed_mph":42.0}}')
        _send(adapter, payload)
        frames = adapter.read()
        assert len(frames) == 1
        values = frames[0].values
        assert "speed_mph" not in values, "a non-canonical name reached Frame()"
        assert values["speed_kmh"] is None, "an infinity became a cell value"
        assert values["tyre_temp_fl_c"] is None
        assert values["lap_dist_m"] == pytest.approx(10.0)
        assert adapter.counters()["unknown-channel"] == 1
        assert adapter.provenance()["unknown_channel_keys"] == ["speed_mph"]
    finally:
        adapter.close()


def test_frames_before_hello_are_held_and_hello_releases_them() -> None:
    """No identity means no session: a track and a car name are not optional (§4 A9)."""
    adapter = _open_adapter()
    try:
        _send(adapter, encode_frame(1000.0, {"speed_kmh": 100.0, "lap_dist_m": 5.0}))
        assert adapter.read() == []
        assert adapter.status().error == "no-hello"
        assert adapter.status().connected is False
        frames = _feed(adapter, [_hello(), encode_frame(1016.0, {"speed_kmh": 100.0, "lap_dist_m": 9.0})])
        assert len(frames) == 1
        assert adapter.status().connected is True
    finally:
        adapter.close()


def test_bye_closes_the_bridge_until_a_new_hello() -> None:
    adapter = _open_adapter()
    try:
        _feed(adapter, [_hello(), encode_frame(1000.0, {"speed_kmh": 100.0})])
        _send(adapter, encode_bye())
        adapter.read()
        status = adapter.status()
        assert status.connected is False
        assert "bye" in (status.message or "")
        assert adapter.read() == []
        frames = _feed(adapter, [_hello(car="Other Car"),
                                 encode_frame(2000.0, {"speed_kmh": 90.0})])
        assert len(frames) == 1
        assert adapter.status().car == "Other Car"
    finally:
        adapter.close()


def test_a_datagram_from_a_different_game_is_a_new_identity_not_an_error() -> None:
    """§4 A9/A5: the bridge names the game, and a different game is a new session, not a fault."""
    adapter = _open_adapter()
    try:
        first = _feed(adapter, [_hello(game="AMS2", track="Nürburgring", car="F-HIT G1"),
                                encode_frame(1000.0, {"speed_kmh": 100.0, "lap_dist_m": 10.0})])
        assert len(first) == 1 and adapter.status().game == "AMS2"
        second = _feed(adapter, [_hello(game="ACE", track="Imola", layout="GP", car="GT3 Car",
                                        car_class="GT3"),
                                 encode_frame(2000.0, {"speed_kmh": 90.0, "lap_dist_m": 20.0})])
        assert len(second) == 1, "a second game stopped the bridge"
        status = adapter.status()
        assert (status.game, status.track, status.car) == ("ACE", "Imola", "GT3 Car")
        assert adapter.counters().get("bad-datagram", 0) == 0
    finally:
        adapter.close()


def test_silence_is_a_dropout_and_never_a_fabricated_frame() -> None:
    adapter = _open_adapter()
    try:
        _feed(adapter, [_hello(), encode_frame(1000.0, {"speed_kmh": 100.0})])
        assert adapter.status().connected is True
        adapter._last_datagram_at -= 3.0        # three seconds of silence at the socket
        assert adapter.read() == []
        status = adapter.status()
        assert status.connected is False
        assert status.error == "dropout"
        handled = sum(adapter.counters().values())
        assert handled == 0, "silence invented a datagram"
        # A7: the same code path reconnects — the next datagram, with its hello, is all it takes
        frames = _feed(adapter, [_hello(), encode_frame(4000.0, {"speed_kmh": 100.0})])
        assert len(frames) == 1 and adapter.status().connected is True
    finally:
        adapter.close()


def test_a_taken_port_is_reported_and_retried_not_raised() -> None:
    first = _open_adapter()
    try:
        second = SimHubAdapter(first.port())
        second.open(AdapterConfig())
        status = second.status()
        assert status.error == "bind-failed"
        assert str(first.port()) in (status.message or "")
        assert second.read() == []          # A6: a receiver that cannot bind still polls
        assert second.status().error == "bind-failed"
        second.close()
    finally:
        first.close()


# ------------------------------------------------------------------------------- the datagram size
def test_the_wire_format_ceiling_the_contract_states_is_smaller_than_a_full_frame() -> None:
    """The measurement behind the §11 revision proposed in the report.

    §11 says "one JSON object per datagram, <= 1400 bytes". A frame carrying every canonical channel —
    which is what the native reader produces for a car with three-zone tyre temperatures, ABS, TC and
    compounds — does not fit, and neither does the driver's own 2026-11-29 AMS2 recording, measured at
    **1450 bytes** for 64 of the 70 channels (the command is in the report). The receiver must accept
    it and count it, not drop it, so the app keeps working while the contract number is settled.
    """
    full = {name: 1234.5678 for name in CANONICAL_COLUMNS[1:]}
    full["lap_dist_m"] = 20_831.7
    datagram = encode_frame(1000.0, full)
    assert len(datagram) > CONTRACT_DATAGRAM_BYTES, (
        f"a full frame now fits in {len(datagram)} bytes; the contract's 1400 is fine after all"
    )
    assert len(datagram) < 8192

    # the hello has the same problem: a full capability map, sent every second, is 1477 bytes on its
    # own. §11 asks for it every second, so a v1.1 should send the capability list once on connect (or
    # as an array of names, which is 4 bytes a channel shorter than the map).
    hello = _hello(capabilities={name: True for name in full})
    assert len(hello) > CONTRACT_DATAGRAM_BYTES

    adapter = _open_adapter()
    try:
        frames = _feed(adapter, [hello, datagram])
        assert len(frames) == 1
        assert len(frames[0].values) == len(CANONICAL_COLUMNS) - 1
        # both are counted and both are still decoded: the ceiling is a report, not a rejection
        assert adapter.counters()["over-contract-size"] == 2
    finally:
        adapter.close()


def test_six_significant_digits_is_what_the_wire_carries() -> None:
    assert six_significant(1234.5678) == 1234.57
    assert six_significant(0.000123456789) == 0.000123457
    assert six_significant(float("nan")) is None
    assert six_significant(True) == 1
    payload = json.loads(encode_frame(1.23456, {"speed_kmh": 214.3, "x_m": None}))
    assert payload["s"] == {"speed_kmh": 214.3}, "missing channels must be omitted, not null"


# ------------------------------------------------------------------------------- the round trip
def _row_datagrams(rows: list[dict], *, send_lap: bool = False) -> list[bytes]:
    """The recorded rows as the plugin would send them: canonical channels, plus an optional `lap`."""
    channels = CANONICAL_COLUMNS[1:]
    return [
        encode_frame(float(row["t_s"]) * 1000.0,
                     {name: row.get(name) for name in channels if row.get(name) is not None},
                     lap=row.get("lap") if send_lap else None)
        for row in rows
    ]


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A recorded session, exactly as a replay would hand it over."""
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 3, corners=10, corner_radius_m=14.0)
    return write_session(tmp_path_factory.mktemp("src") / "sessions", track, laps=2, hz=30.0)


def _check_verdicts(folder: Path, capsys) -> dict[str, tuple[str, str]]:
    capsys.readouterr()
    assert check_main([str(folder)]) == 0
    out = capsys.readouterr().out
    verdicts = {}
    for line in out.splitlines():
        code = line[:2]
        if code in {f"C{i}" for i in range(1, 9)}:
            verdicts[code] = (line.split()[1], line[4:].strip())
    return verdicts


def test_the_bridge_records_the_same_session_the_replay_path_does(recorded: Path,
                                                                 tmp_path: Path,
                                                                 capsys) -> None:
    """v0.2's acceptance: the same recording through the SimHub path produces the same frames.

    The native adapter cannot run on this machine (Windows shared memory), so the reference is the
    session it already wrote on the rig and the replay adapter reads back. Every row goes over a real
    UDP socket, hello names the car and the track, and the recorded result is compared cell by cell
    and then through `ingest.check` — the same report the driver runs.
    """
    columns, rows = read_raw(recorded / "raw.csv.gz")
    adapter = _open_adapter()
    meta = read_json(recorded / "session.json")
    try:
        # hello first: it is what names the game and carries the channel map, exactly as the service
        # sees it, and `channels.json` is built from the adapter's own provenance (§4 A10)
        assert _feed(adapter, [_hello(track=meta["track"], layout=meta["layout"], car=meta["car"],
                                      car_class=meta["car_class"], hz=30.0,
                                      capabilities={name: True for name in CANONICAL_COLUMNS[1:]},
                                      track_length_m=meta["track_length_m"],
                                      compound_codes={"Slick (Soft)": 1})]) == []
        channels = {"game": "AMS2", "source": "simhub"}
        channels.update(adapter.provenance())
        channels["channels"] = adapter.channels()
        recorder = Recorder(tmp_path / "sessions", _meta_for(meta), channels)
        frames = _feed(adapter, _row_datagrams(rows, send_lap=True))
        for frame in frames:
            recorder.add(frame)
        folder = recorder.close().root
    finally:
        adapter.close()

    assert len(frames) == len(rows), "the bridge lost rows the replay delivered"
    # §6: the same boundaries, the same types, the same times as the path that wrote the fixture
    recorded_laps = read_json(folder / "session.json")["laps"]
    assert [(l["number"], l["type"], l["time_s"], l["valid"]) for l in recorded_laps] == \
           [(l["number"], l["type"], l["time_s"], l["valid"]) for l in meta["laps"]]
    # Appendix C: the compound name reaches channels.json, so `check` C8 can print it
    assert read_json(folder / "channels.json")["compound_codes"] == {"Slick (Soft)": 1}

    _, got = read_raw(folder / "raw.csv.gz")
    assert len(got) == len(rows)
    mismatched = []
    for index, (want, have) in enumerate(zip(rows, got)):
        for name in CANONICAL_COLUMNS[1:]:
            a, b = want.get(name), have.get(name)
            if a is None or b is None:
                if a != b:
                    mismatched.append((index, name, a, b))
            elif isinstance(a, int) and isinstance(b, int):
                if a != b:
                    mismatched.append((index, name, a, b))
            elif not math.isclose(float(a), float(b), rel_tol=1e-5, abs_tol=1e-4):
                mismatched.append((index, name, a, b))
        if len(mismatched) > 5:
            break
    assert not mismatched, f"first mismatches: {mismatched}"

    source_verdicts = _check_verdicts(recorded, capsys)
    bridge_verdicts = _check_verdicts(folder, capsys)
    assert sorted(source_verdicts) == [f"C{i}" for i in range(1, 9)], source_verdicts
    for code, (source_status, source_detail) in source_verdicts.items():
        bridge_status, bridge_detail = bridge_verdicts[code]
        assert bridge_status == source_status, (
            f"{code}: the bridge path says {bridge_status} where the replay path says {source_status}\n"
            f"  replay: {source_detail}\n  bridge: {bridge_detail}"
        )
    assert "best=" in source_verdicts["C1"][1]
    source_best = _best_lap(source_verdicts["C1"][1])
    bridge_best = _best_lap(bridge_verdicts["C1"][1])
    assert bridge_best == pytest.approx(source_best, abs=1e-3)


def _best_lap(detail: str) -> float:
    field = next(part for part in detail.split() if part.startswith("best="))
    value = field.removeprefix("best=")
    assert value != "n/a", detail
    return float(value)


def test_without_a_lap_counter_a_backwards_step_splits_a_lap(tmp_path: Path) -> None:
    """Why §11 needs the game's lap counter (a v1.1 addition; see the report).

    Measured on the driver's 2026-11-29 recording, rows 78-83: `lap_dist_m` sits at 872.07 m with the
    game's counter on **3**, then at t=11.57 s the row reads 297.60 m with the counter on **1** and the
    speed at 0 — the car was put back to the pits. Since F3 (the driver's decision: cut at a restart)
    the counter decrease *is* a boundary, and the counter is what separates the restart from a lap
    crossing that happens to land on a similar distance.
    """
    from laps.split import CrossingRule

    def boundaries(rows: list[dict], *, with_counter: bool) -> int:
        rule, count = CrossingRule(), 0
        for row in rows:
            count += bool(rule.feed(row["lap"] if with_counter else None, row["lap_dist_m"]))
        return count

    rows = [{"t_s": 0.0, "lap": 3, "lap_dist_m": 850.0},
            {"t_s": 1.0, "lap": 3, "lap_dist_m": 872.0},
            {"t_s": 11.5, "lap": 1, "lap_dist_m": 297.6},      # put back to the pits
            {"t_s": 12.0, "lap": 1, "lap_dist_m": 400.0}]
    assert boundaries(rows, with_counter=False) == 1, "the distance rule no longer splits here"
    assert boundaries(rows, with_counter=True) == 1, "F3: the restart is cut, as the driver decided"


def _meta_for(meta: dict):
    from core.session import meta_from_dict

    out = meta_from_dict(meta)
    out.source = "simhub"
    out.date_utc = "2026-03-03T00:00:00Z"
    out.laps = []          # a fresh session: the source's lap list must not be inherited
    return out


# ------------------------------------------------------------------------------- the service
def _wait(predicate, timeout: float = 3.0) -> bool:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return False


def test_the_service_opens_a_session_from_hello_and_splits_when_the_game_changes(tmp_path: Path) -> None:
    adapter = SimHubAdapter(0)
    service = RecorderService(adapter, tmp_path / "sessions")
    service.start()
    try:
        assert _wait(lambda: adapter.port() > 0)
        _send(adapter, _hello(game="AMS2"))
        for step in range(30):
            _send(adapter, encode_frame(1000.0 + step * 33.0,
                                        {"speed_kmh": 100.0 + step, "lap_dist_m": 10.0 + step}))
        assert _wait(lambda: service.state()["recording"]), service.state()

        _send(adapter, _hello(game="ACE", track="Imola", layout="GP", car="GT3 Car",
                              car_class="GT3"))
        for step in range(30):
            _send(adapter, encode_frame(2000.0 + step * 33.0,
                                        {"speed_kmh": 90.0 + step, "lap_dist_m": 20.0 + step}))
        assert _wait(lambda: service.state()["game"] == "ACE")
        time.sleep(0.05)
    finally:
        service.stop()

    folders = sorted(path for path in (tmp_path / "sessions").iterdir() if path.is_dir())
    assert len(folders) == 2, [path.name for path in folders]
    games = sorted(read_json(path / "session.json")["game"] for path in folders)
    assert games == ["ACE", "AMS2"], games      # the two folders sort by name, not by game
    for path in folders:
        meta = read_json(path / "session.json")
        assert meta["source"] == "simhub"
        # v0.3.24 (G55): the recording is the lap record, `laps/lap_NNN.colz`; the duplicate stream is
        # not written any more, and a session that has not finished a lap has no lap file yet.
        assert not (path / "raw.csv.gz").exists(), "the duplicate stream was written again"
        assert all(lap.suffix == ".colz" for lap in (path / "laps").glob("lap_*"))
        assert not (path / ".inprogress").exists()


def test_the_service_writes_no_row_for_a_frame_the_bridge_marks_paused(tmp_path: Path) -> None:
    """B3 end to end: the flag the plugin sends is the gate `_consume` already applies to native."""
    adapter = SimHubAdapter(0)
    service = RecorderService(adapter, tmp_path / "sessions")
    service.start()
    try:
        assert _wait(lambda: adapter.port() > 0)
        _send(adapter, _hello())
        for step in range(20):
            _send(adapter, encode_frame(1000.0 + step * 16.0,
                                        {"speed_kmh": 100.0 + step, "lap_dist_m": 10.0 + step}))
        # every one of the 20 distinct frames becomes a row: wait for the count, never sample it
        # while datagrams are still in the receive buffer (that race is why this line counts)
        assert _wait(lambda: service.state()["frames_written"] == 20), service.state()
        written = service.state()["frames_written"]

        # paused: the values keep changing (a frozen car still reports rpm and fuel), so the
        # repeat filter does not hide them — every one of these must be dropped by the pause gate.
        # The timestamps are continuous with the driving frames, as a real pause's are.
        for step in range(60):
            _send(adapter, encode_frame(1320.0 + step * 16.0,
                                        {"speed_kmh": 0.0, "lap_dist_m": 20.0, "rpm": 900.0 + step},
                                        paused=True))
        assert _wait(lambda: service.state()["paused"]), service.state()
        time.sleep(0.3)
        assert service.state()["frames_written"] == written, "a paused frame became a row"

        for step in range(20):
            _send(adapter, encode_frame(2280.0 + step * 16.0,
                                        {"speed_kmh": 50.0 + step, "lap_dist_m": 30.0 + step},
                                        paused=False))
        assert _wait(lambda: service.state()["frames_written"] > written)
        assert service.state()["paused"] is False
        time.sleep(0.15)
    finally:
        service.stop()

    # v0.3.24 (G55): the frames of the open lap are its record, not a stream beside it
    from laps import columns as lap_columns

    folder = next((tmp_path / "sessions").iterdir())
    lap_file = lap_columns.lap_files(folder)[0]
    rows = lap_columns.load(lap_file).dict_rows()
    assert any(row.get("paused_frames") for row in rows), \
        "the bridge's pause never reached the row evidence (§16 N2)"
    # 1304 ms (last driving frame) to 2280 ms (first after the pause): 0.976 s of standing still,
    # subtracted because the adapter could say what a speed ratio cannot
    assert paused_seconds(rows) == pytest.approx(0.976, abs=0.05)
