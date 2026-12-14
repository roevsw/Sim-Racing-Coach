"""Copy the raw `$pcars2$` bytes to a file, so the adapter can be developed without the game.

Run this on the rig while AMS2 is on track:

    python -m ingest.dump_shm shm_dump_ams2.bin --seconds 5

The file is the adapter's test fixture; it contains no personal data.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from ingest.ams2 import shm


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="ingest.dump_shm")
    parser.add_argument("output", type=Path)
    parser.add_argument("--seconds", type=float, default=5.0)
    args = parser.parse_args(argv)
    if os.name != "nt":
        print("this command needs Windows and a running AMS2", file=sys.stderr)
        return 2
    import ctypes
    from ingest.ams2.native import FILE_MAP_READ, SECTION_NAME, _win32

    kernel32 = _win32()
    handle = kernel32.OpenFileMappingW(FILE_MAP_READ, False, SECTION_NAME)
    if not handle:
        print(f"{SECTION_NAME} is not published (winerror {ctypes.get_last_error()})", file=sys.stderr)
        return 1
    pointer = kernel32.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, shm.SIZE)
    if not pointer:
        print("the section could not be mapped; is it smaller than 20,700 bytes?", file=sys.stderr)
        return 1
    deadline = time.monotonic() + args.seconds
    frames = 0
    with args.output.open("wb") as out:
        last = None
        while time.monotonic() < deadline:
            sequence = int(ctypes.c_uint32.from_address(pointer + 7320).value)
            if sequence % 2 or sequence == last:
                time.sleep(0.002)
                continue
            blob = ctypes.string_at(pointer, shm.SIZE)
            if int(ctypes.c_uint32.from_address(pointer + 7320).value) != sequence:
                continue
            out.write(blob)
            last = sequence
            frames += 1
    kernel32.UnmapViewOfFile(pointer)
    kernel32.CloseHandle(handle)
    print(f"wrote {frames} snapshots x {shm.SIZE} bytes to {args.output}")
    return 0 if frames else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
