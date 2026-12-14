"""Replaying a recorded session through the same interface as a live game (CONTRACT.md §5)."""

from __future__ import annotations

import time
from pathlib import Path

from core.contract import CHANNELS, AdapterConfig, ChannelMap, Frame, SessionMeta, SourceStatus
from core.csvio import read_raw_stream
from core.session import CHANNELS_JSON, RAW_CSV, SESSION_JSON, read_json, meta_from_dict

MAX_ROWS_PER_POLL = 4000


class ReplayAdapter:
    """Source adapter over a session folder. `replay_speed` 0 means as fast as possible."""

    source_id = "replay"

    def __init__(self) -> None:
        self._rows: list[dict] = []
        self._index = 0
        self._speed = 1.0
        self._t0 = 0.0
        self._status = SourceStatus(game=None)
        self._meta: SessionMeta | None = None
        self._channels: ChannelMap = {}
        self._provenance: dict = {}

    def open(self, cfg: AdapterConfig | None = None) -> None:
        cfg = cfg or AdapterConfig()
        if not cfg.session_path:
            self._status.error = "no-session"
            self._status.message = "replay needs a session folder"
            return
        folder = Path(cfg.session_path)
        meta_path = folder / SESSION_JSON
        raw_path = folder / RAW_CSV
        if not meta_path.is_file() or not raw_path.is_file():
            self._status.error = "bad-session"
            # LOCAL FIX L89: a drive recorded since 0.3.24 is a session; it has no stream to replay
            self._status.message = (f"{folder} is not a session folder" if not meta_path.is_file()
                                    else f"{folder} has no raw.csv.gz to replay: a drive recorded "
                                         "since version 0.3.24 keeps its laps as records")
            return
        self._meta = meta_from_dict(read_json(meta_path))
        # strict=False: a damaged stream replays the part of the drive it can decode, and says so
        # (rig F1 — the old strict read raised and the driver got nothing at all)
        stream = read_raw_stream(raw_path, strict=False)
        self._rows = stream.rows
        self.stream = stream          # kept, not just printed: the caller may want the offset
        if stream.damaged:
            print(f"[replay] {stream.sentence()} — {stream.detail()}")
        channels_path = folder / CHANNELS_JSON
        if channels_path.is_file():
            payload = read_json(channels_path)
            self._channels = dict(payload.get("channels", {}))
            self._provenance = {k: v for k, v in payload.items() if k not in ("channels",)}
        else:
            self._channels, self._provenance = {}, {}
        self._speed = float(cfg.replay_speed or 0.0)
        self._index = 0
        self._t0 = time.monotonic()
        status = self._status
        status.connected = True
        status.game = self._meta.game
        status.track = self._meta.track
        status.layout = self._meta.layout
        status.car = self._meta.car
        status.car_class = self._meta.car_class
        status.session_type = "replay"
        status.track_length_m = self._meta.track_length_m
        status.sample_hz_measured = self._meta.sample_hz
        status.message = f"replaying {folder.name} at {self._speed or 'max'}x"

    def close(self) -> None:
        self._status.connected = False

    def read(self) -> list[Frame]:
        if not self._rows or self._index >= len(self._rows):
            if self._rows and self._index >= len(self._rows):
                self._status.connected = False
                self._status.message = "replay finished"
            return []
        if self._speed > 0:
            cutoff = (time.monotonic() - self._t0) * self._speed
        else:
            cutoff = float("inf")
        out: list[Frame] = []
        while self._index < len(self._rows) and len(out) < MAX_ROWS_PER_POLL:
            row = self._rows[self._index]
            t_s = row.get("t_s")
            if t_s is None or (self._speed > 0 and float(t_s) > cutoff):
                break
            values = {k: v for k, v in row.items() if k in CHANNELS}  # ignore added columns (§2)
            out.append(Frame(t_s=float(t_s), values=values, lap=int(row["lap"]) if row.get("lap") is not None else None))
            self._index += 1
            self._status.frames_total = self._index
        return out

    def status(self) -> SourceStatus:
        return self._status

    def provenance(self) -> dict:
        return dict(self._provenance)

    def channels(self) -> ChannelMap:
        return dict(self._channels)
