#!/usr/bin/env python3
"""Regenerate the $pcars2$ struct offset table for the AMS2 (v14) shared memory header.

Usage:
    python3 regen_offsets.py https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/SharedMemory.h

It downloads the header, extracts the `typedef struct { ... } SharedMemory;` body, emits a C
program containing the header plus one offsetof/sizeof line per field, compiles it with gcc and
prints a markdown table. No offset is ever written by hand; if the header changes, this changes.

Requires: python3, gcc, curl (or pass a local file path instead of a URL).
"""
import os
import re
import subprocess
import sys
import tempfile

TYPE_RE = re.compile(
    r"^\s*(?:volatile\s+)?(unsigned\s+int|int|float|bool|char|ParticipantInfo)\s+"
    r"([A-Za-z_]\w*)\s*((?:\[[^\]]*\])+)?\s*;"
)


def main(source):
    if source.startswith(("http://", "https://")):
        tmpdir = tempfile.mkdtemp()
        header = os.path.join(tmpdir, "SharedMemory.h")
        subprocess.run(["curl", "-sSL", "-o", header, source], check=True)
    else:
        header = source
    text = open(header, encoding="utf-8-sig").read().replace("\r\n", "\n")

    start = text.index("typedef struct", text.index("*** Shared Memory ***"))
    end = text.index("} SharedMemory;")
    fields = []
    for line in text[start:end].split("\n"):
        m = TYPE_RE.match(line)
        if m:
            fields.append((m.group(2), m.group(1), re.sub(r"\s+", "", m.group(3) or "")))
    if not fields:
        sys.exit("no fields parsed - did the header format change?")

    prog = ["#include <stdbool.h>", "#include <stddef.h>", "#include <stdio.h>", text, "int main(void){",
            '  printf("%zu\\n", sizeof(SharedMemory));']
    for name, _, _ in fields:
        prog.append(f'  printf("{name} %zu %zu\\n", offsetof(SharedMemory,{name}),'
                    f' sizeof(((SharedMemory*)0)->{name}));')
    prog.append("  return 0;}")

    tmpdir = tempfile.mkdtemp()
    csrc = os.path.join(tmpdir, "probe.c")
    exe = os.path.join(tmpdir, "probe")
    open(csrc, "w", encoding="utf-8").write("\n".join(prog))
    subprocess.run(["gcc", "-O0", "-o", exe, csrc], check=True)
    out = subprocess.run([exe], check=True, capture_output=True, text=True,
                   encoding="utf-8").stdout.split()

    total = int(out[0])
    rest = out[1:]
    sizes = {rest[i]: (int(rest[i + 1]), int(rest[i + 2])) for i in range(0, len(rest), 3)}

    print("| # | field | C type | dims | byte offset | bytes | end (excl.) |")
    print("|---:|---|---|---|---:|---:|---:|")
    for k, (name, typ, dims) in enumerate(fields, 1):
        off, size = sizes[name]
        print(f"| {k} | `{name}` | {typ} | {dims or '-'} | {off} | {size} | {off + size} |")
    last = fields[-1][0]
    off, size = sizes[last]
    assert off + size == total, (off + size, total)
    print(f"\nsizeof(SharedMemory) = {total}; {len(fields)} fields; last field ends at {off + size}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1
         else "https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/SharedMemory.h")
