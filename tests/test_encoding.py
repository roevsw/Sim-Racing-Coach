"""The default-encoding envelope: no text I/O in this project may depend on the platform.

E6 was `tests/test_names.py` reading a UTF-8 JSON with `read_text()` and no encoding: on Windows
that reads through cp1252, and the same line raises `UnicodeDecodeError` anywhere the locale is
not UTF-8.  One line is one bug; the class is "every text read and write names its encoding".
This module is the gate against the class, in two independent halves:

* **static** — an AST scan of `analysis/ core/ ingest/ laps/ installer/ tests/` that fails on any
  text-mode `open` / `read_text` / `write_text` / `gzip.open(..., "rt")` / `io.TextIOWrapper` /
  `subprocess(..., text=True)` that does not pass `encoding=`.  It has to pass on the tree as it
  stands, so the audit that came with it fixed every site it found instead of allowlisting them.
* **runtime** — a child process forced into an ASCII default encoding exercises the app's own
  readers and writers on non-ASCII data, and shows that the same child *does* fail on an
  unencoded read.  The second half is what makes the first half more than a lint.

Run from the repo root (how it is integrated), or from anywhere with `SIM_COACH_REPO` set:

    python3 -m pytest tests/test_encoding.py -q
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO = Path(os.environ.get("SIM_COACH_REPO") or Path(__file__).resolve().parents[1]).resolve()

#: Folders the gate covers.  `tests` is in it on purpose: E6 was in `tests`.
SCAN_DIRS = ("analysis", "core", "ingest", "laps", "installer", "tests")
#: Every one of these must exist and be scanned, or a mis-rooted run would pass silently.
REQUIRED_DIRS = ("analysis", "core", "ingest", "laps", "installer")

TEXT_OPENERS = {"open", "gzip.open", "bz2.open", "lzma.open", "Path.open"}
SUBPROCESS = {"run", "call", "check_call", "check_output", "Popen"}


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    call: str
    why: str

    def __str__(self) -> str:  # the message a failing run shows
        return f"{self.path}:{self.line}: {self.call}(): {self.why}"


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    if isinstance(node, ast.Call):
        return _dotted(node.func) + "()"
    return ""


def _string_constants(tree: ast.AST, *, module_scope_only: bool = False) -> dict[str, str]:
    """Names bound once, in this file, to a string literal — `MODE = "rt"` / `mode = "wb"`."""
    seen: dict[str, list[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            if module_scope_only and not isinstance(node.parent, ast.Module):  # type: ignore[attr-defined]
                continue
            for target in node.targets:
                if isinstance(target, ast.Name) and isinstance(node.value, ast.Constant) \
                        and isinstance(node.value.value, str):
                    seen.setdefault(target.id, []).append(node.value.value)
    return {name: values[0] for name, values in seen.items() if len(values) == 1}


def _mode_of(args: list[ast.AST], index: int, consts: dict[str, str]) -> str | None:
    """The literal mode string at `args[index]`, following one same-file constant."""
    if len(args) <= index:
        return ""
    arg = args[index]
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value
    if isinstance(arg, ast.Name) and arg.id in consts:
        return consts[arg.id]
    return None


def _is_text_mode(mode: str | None, *, default_is_text: bool) -> bool:
    if mode is None:
        # A mode this file cannot resolve.  Conservative: it is a text open unless proven binary.
        return True
    if mode == "":
        return default_is_text
    return "b" not in mode


def _kwargs(call: ast.Call) -> dict[str, ast.AST]:
    return {kw.arg: kw.value for kw in call.keywords if kw.arg}


def scan_source(source: str, path: str) -> list[Violation]:
    """Every text-I/O call in `source` that does not name its encoding."""
    tree = ast.parse(source, filename=path)
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            child.parent = node  # type: ignore[attr-defined]
    consts = _string_constants(tree)
    out: list[Violation] = []

    def need(reason: str) -> str:
        return f"{reason} (add encoding=\"utf-8\", or \"utf-8-sig\" for a file a person edits)"

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _dotted(node.func)
        kwargs = _kwargs(node)
        if "encoding" in kwargs:
            continue

        if isinstance(node.func, ast.Name) and name == "open":
            mode = _mode_of(list(node.args), 1, consts)
            if _is_text_mode(mode, default_is_text=True):
                out.append(Violation(path, node.lineno, name, need(f"open({mode or ''!r}) is text")))
            continue

        if isinstance(node.func, ast.Attribute) and node.func.attr == "open":
            base = _dotted(node.func.value)
            if base in ("gzip", "bz2", "lzma"):
                # gzip.open(path, mode="rb") — the mode is the *second* argument
                if _is_text_mode(_mode_of(list(node.args), 1, consts), default_is_text=False):
                    out.append(Violation(path, node.lineno, name, need(f"{name}() is text")))
                continue
            mode = _mode_of(list(node.args), 0, consts)
            if mode is None or not _is_text_mode(mode, default_is_text=True):
                continue                                  # a method of some non-file object
            out.append(Violation(path, node.lineno, name, need(f"{name}() is text")))
            continue

        if isinstance(node.func, ast.Attribute) and node.func.attr in ("read_text", "write_text"):
            out.append(Violation(path, node.lineno, name,
                                 need(f"{node.func.attr}() decodes with the locale")))
            continue

        if isinstance(node.func, ast.Attribute) and node.func.attr == "TextIOWrapper":
            out.append(Violation(path, node.lineno, name, need("TextIOWrapper() without encoding")))
            continue

        if isinstance(node.func, ast.Attribute) and node.func.attr in SUBPROCESS:
            flag = kwargs.get("text") or kwargs.get("universal_newlines")
            if isinstance(flag, ast.Constant) and flag.value is True:
                out.append(Violation(path, node.lineno, name,
                                     need("subprocess decodes its pipes with the locale")))
        if isinstance(node.func, ast.Name) and name in SUBPROCESS:
            flag = kwargs.get("text") or kwargs.get("universal_newlines")
            if isinstance(flag, ast.Constant) and flag.value is True:
                out.append(Violation(path, node.lineno, name,
                                     need("subprocess decodes its pipes with the locale")))
    return out


def scan_tree(root: Path = REPO, dirs: tuple[str, ...] = SCAN_DIRS) -> list[Violation]:
    out: list[Violation] = []
    for folder in dirs:
        for path in sorted((root / folder).rglob("*.py")):
            out.extend(scan_source(path.read_text(encoding="utf-8"), str(path.relative_to(root))))
    return out


# --------------------------------------------------------------------------------- the static gate

def test_no_text_io_depends_on_the_platform_encoding():
    violations = scan_tree()
    assert violations == [], "\n".join(str(v) for v in violations)


def test_the_scan_reaches_every_required_folder():
    for folder in REQUIRED_DIRS:
        assert list((REPO / folder).rglob("*.py")), f"{folder} is missing from {REPO}"
    scanned = {Path(v.path).parts[0] for v in scan_tree()} if scan_tree() else set()
    # a clean run reports nothing, so count the files the scanner actually opened instead
    files = [p for folder in SCAN_DIRS for p in (REPO / folder).rglob("*.py")]
    assert len(files) >= 40, f"only {len(files)} modules scanned under {REPO} — wrong root?"
    assert scanned <= set(SCAN_DIRS)


BAD = [
    ('open("raw.csv.gz")', "builtin open with no mode"),
    ('open(p, "r")', "an explicit text mode still needs encoding"),
    ('path.read_text()', "read_text defaults to the locale"),
    ('path.write_text(text)', "write_text defaults to the locale"),
    ('gzip.open(p, "rt")', "gzip text mode defaults to the locale"),
    ('p.open()', "Path.open with no mode is text"),
    ('p.open("w")', "Path.open text mode"),
    ('MODE = "rt"\ngzip.open(p, MODE)', "a mode held in a same-file constant"),
    ('import io\nio.TextIOWrapper(buf)', "TextIOWrapper without encoding"),
    ('subprocess.run(cmd, capture_output=True, text=True)', "pipes decoded with the locale"),
    ('subprocess.run(cmd, universal_newlines=True)', "the old spelling of the same bug"),
]


@pytest.mark.parametrize("source,why", BAD, ids=[why for _, why in BAD])
def test_the_scan_flags_the_patterns_that_broke_windows(source, why):
    """Every shape of the E6 class, including the exact line E6 was: `json.loads(X.read_text())`."""
    assert scan_source(source + "\n", "sample.py"), f"missed: {why}"
    assert scan_source('json.loads(REPO.joinpath("t.json").read_text())\n', "sample.py"), why


GOOD = [
    ('open(p, "rb")', "binary needs no encoding"),
    ('p.open("wb")', "binary Path.open"),
    ('open(p, encoding="utf-8")', "explicit"),
    ('p.open("w", encoding="utf-8", newline="")', "explicit"),
    ('path.read_text(encoding="utf-8-sig")', "the BOM-tolerant read"),
    ('gzip.open(p, "rb")', "gzip binary"),
    ('gzip.open(p, "rt", encoding="utf-8")', "gzip text with encoding"),
    ('zipped.open(info)', "a ZipFile member opens as bytes, not text"),
    ('webbrowser.open(url)', "not a file"),
    ('adapter.open(AdapterConfig())', "an object's own method, not a path"),
    ('self.adapter.open(self.cfg)', "a method taking a config"),
    ('subprocess.run(cmd, check=True)', "no pipe decoding"),
    ('io.TextIOWrapper(buf, encoding="utf-8")', "explicit"),
]


@pytest.mark.parametrize("source,why", GOOD, ids=[why for _, why in GOOD])
def test_the_scan_leaves_binary_and_method_opens_alone(source, why):
    assert scan_source(source + "\n", "sample.py") == [], f"false positive: {why}"


# ------------------------------------------------------------- the same bug one layer further out
# E6's sibling, and the rig found it (2026-12-05, the Windows pytest): naming the encoding is not
# enough when the **payload** names a line ending. `write_text(data, encoding="utf-8")` opens with
# `newline=None`, and on Windows that turns every `\n` into `\r\n` — so a payload built with
# `"\r\n".join(...)` gains a second `\r` on every line. A lap file is `\r\n` (`core.csvio.write_csv`
# opens with `newline=""` and lets `csv.writer` end each line, so nothing above it may translate the
# text again), and `tests/test_convert_pages.py` wrote its synthetic lap files through `write_text`
# anyway: the conversion then refused all six, "lap_001.csv: differs at byte 956 of 367,759" — 630
# lines, 630 extra bytes, one `\r` each. The fixture is written by the app's own writer now, and this
# rule is what stops the next one.
#
# The limit is stated rather than hidden: this reads the argument of `write_text`, so a `\r\n` payload
# that reaches a `with p.open("w", encoding=...) as h:` handle through `h.write(...)` is not followed
# (no site in this tree does it: the two things that write a lap file are `csvio.write_csv`, which
# passes `newline=""`, and `laps.columns.csv_text`, whose caller writes bytes).


def _mentions_crlf(node: ast.AST) -> bool:
    """Does this expression's own source mention a carriage return in a string it builds?"""
    return any(isinstance(literal, ast.Constant) and isinstance(literal.value, str)
               and "\r" in literal.value for literal in ast.walk(node))


def scan_newline_translation(source: str, path: str) -> list[Violation]:
    """Every `write_text` of a `\\r\\n` payload that does not say `newline=""`."""
    tree = ast.parse(source, filename=path)
    out: list[Violation] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _dotted(node.func)
        if name.split(".")[-1] != "write_text":
            continue
        kwargs = _kwargs(node)
        if "newline" in kwargs:
            continue
        data = node.args[0] if node.args else kwargs.get("data")
        if data is None or not _mentions_crlf(data):
            continue
        out.append(Violation(
            path, node.lineno, name,
            'writes a "\\r\\n" payload with newline=None, which turns every "\\n" into "\\r\\n" on '
            'Windows (add newline="", encoding="utf-8")'))
    return out


def scan_tree_newlines(root: Path = REPO, dirs: tuple[str, ...] = SCAN_DIRS) -> list[Violation]:
    out: list[Violation] = []
    for folder in dirs:
        for path in sorted((root / folder).rglob("*.py")):
            out.extend(scan_newline_translation(path.read_text(encoding="utf-8"),
                                                str(path.relative_to(root))))
    return out


def test_no_text_write_depends_on_the_platform_line_ending():
    """The gate for the class the Windows pytest found: 6 failures, one `\\r` per line."""
    violations = scan_tree_newlines()
    assert violations == [], "\n".join(str(v) for v in violations)


NEWLINE_BAD = [
    ('path.write_text("\\r\\n".join(lines) + "\\r\\n", encoding="utf-8")',
     "the rig's own fixture, byte for byte"),
    ('path.write_text(text.replace("\\n", "\\r\\n"), encoding="utf-8")',
     "a payload that becomes CRLF on the way out"),
]


@pytest.mark.parametrize("source,why", NEWLINE_BAD, ids=[why for _, why in NEWLINE_BAD])
def test_the_newline_scan_flags_a_crlf_payload(source, why):
    found = scan_newline_translation(source + "\n", "sample.py")
    assert found and "newline" in found[0].why, f"missed: {why}"


NEWLINE_GOOD = [
    ('path.write_bytes("\\r\\n".join(lines).encode("utf-8"))', "bytes cannot be translated"),
    ('path.write_text("\\r\\n".join(lines) + "\\r\\n", encoding="utf-8", newline="")',
     "the writer says what it means"),
    ('path.write_text(json.dumps(meta, indent=1), encoding="utf-8")', "no carriage return in it"),
    ('write_csv(path, COLUMNS, rows)', "the app's own writer, which passes newline=\"\""),
]


@pytest.mark.parametrize("source,why", NEWLINE_GOOD, ids=[why for _, why in NEWLINE_GOOD])
def test_the_newline_scan_leaves_a_plain_write_alone(source, why):
    assert scan_newline_translation(source + "\n", "sample.py") == [], f"false positive: {why}"


# ------------------------------------------------------------------------ console output, likewise

CONSOLE_CALLS = {"print"}
CONSOLE_METHODS = {"write", "writelines", "error"}


def _console_strings(source: str, path: str) -> list[tuple[int, str]]:
    """String literals that a console call puts on stdout/stderr."""
    tree = ast.parse(source, filename=path)
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _dotted(node.func)
        if name == "print":
            targets = node.args + [kw.value for kw in node.keywords]
        elif name in ("sys.stderr.write", "sys.stdout.write", "sys.exit", "sys.stderr.writelines"):
            targets = list(node.args)
        else:
            continue
        for target in targets:
            for literal in ast.walk(target):
                if isinstance(literal, ast.Constant) and isinstance(literal.value, str):
                    out.append((literal.lineno, literal.value))
    return out


def test_console_output_stays_encodable_in_cp1252():
    """A Windows console is UTF-8 (PEP 528), but a *redirected* stdout uses the ANSI code page.

    `check.bat > report.txt` on a German Windows writes through cp1252, so a message with `→` or
    `≥` in it would raise UnicodeEncodeError inside a `print` and end the run.  Measured on this
    tree: the only non-ASCII characters that reach a console call are `—` and `–`, both in cp1252.
    """
    bad: list[str] = []
    for folder in REQUIRED_DIRS:
        for path in sorted((REPO / folder).rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            for line, text in _console_strings(source, str(path.relative_to(REPO))):
                try:
                    text.encode("cp1252")
                except UnicodeEncodeError as exc:
                    bad.append(f"{path.relative_to(REPO)}:{line}: {text.strip()[:60]!r} — {exc}")
    assert bad == [], "\n".join(bad)


# -------------------------------------------------------------- the runtime half of the same claim

PROBE = r'''
import json, sys, pathlib
import locale
TEXT = "Nürburgring – Kurve\n"
report = {"default": locale.getpreferredencoding(False)}
p = pathlib.Path(sys.argv[1])
p.write_bytes(TEXT.encode("utf-8"))
# 1. the unencoded read is broken here, which is what makes this probe worth running.  Two ways to
# be broken, and which one happens depends on the platform: a Unix `C` locale raises, the Windows
# ANSI code page decodes the same bytes without an error into mojibake (F2 on the rig).
try:
    decoded = p.read_text()
    report["unencoded_read"] = "no error"
    report["unencoded_faithful"] = decoded == TEXT
except UnicodeDecodeError as exc:
    report["unencoded_read"] = type(exc).__name__
    report["unencoded_faithful"] = None
# 1b. the branch a cp1252 Windows takes, forced here so that it is exercised on every platform and
# not only where the default happens to be cp1252
try:
    forced = p.read_text(encoding="cp1252")
    report["cp1252_read"] = {"outcome": "no error", "faithful": forced == TEXT}
except UnicodeDecodeError as exc:
    report["cp1252_read"] = {"outcome": type(exc).__name__, "faithful": None}
# 2. the project's own writers and readers are not affected
from core.csvio import read_csv, write_csv
from core.session import read_json, write_json_atomic
payload = {"Nürburgring_2020": "Nordschleife – 24h", "corner": "Nürburgring – Kurve"}
write_json_atomic(p.parent / "session.json", payload)
report["json"] = read_json(p.parent / "session.json") == payload
report["json_bytes_ascii"] = all(byte < 128 for byte in (p.parent / "session.json").read_bytes())
# a lap CSV is numeric, but its header is whatever column names are asked for
column = "nürburgring – 24h"
write_csv(p.parent / "lap.csv", [column, "speed_kmh"], [{column: 1.5, "speed_kmh": 255.0}])
columns, rows = read_csv(p.parent / "lap.csv")
report["csv"] = (columns, rows) == ([column, "speed_kmh"], [{column: 1.5, "speed_kmh": 255.0}])
report["csv_bytes_utf8"] = (p.parent / "lap.csv").read_bytes().decode("utf-8").splitlines()[0]
print(json.dumps(report, ensure_ascii=True))
'''


def locale_read_is_broken(outcome: str, faithful: bool | None) -> bool:
    """Whether an unencoded read of UTF-8 bytes is proof that the read depends on the locale.

    There are two ways to be broken and the platform decides which one the probe sees:

    * a Unix `C` locale (and any ASCII default encoding) **raises** `UnicodeDecodeError`;
    * a Windows ANSI code page — cp1252 on the driver's box — **decodes the same bytes without an
      error** into mojibake, because every byte of `ü` and `–` is defined in cp1252.

    F2 on the rig (2026-11-30): the old assertion demanded `UnicodeDecodeError`, so the Windows run
    failed on `unencoded_read: no error` — the test's precondition, not the app, was wrong.  The
    claim this module exists to prove is that the app's own readers and writers do not go through
    the locale at all, and a read that silently returns the wrong text proves it just as well as one
    that raises.  "No error and the right text" would prove nothing, and is the only case rejected.
    """
    if outcome == "UnicodeDecodeError":
        return True
    return outcome == "no error" and faithful is False


@pytest.mark.parametrize("outcome,faithful,broken,why", [
    ("UnicodeDecodeError", None, True, "a Unix C locale refuses the bytes"),
    ("no error", False, True, "the Windows ANSI code page decodes them into mojibake"),
    ("no error", True, False, "a UTF-8 default would prove nothing"),
    ("LookupError", None, False, "an unknown failure is not evidence about the locale"),
], ids=["ascii-raises", "cp1252-mojibake", "utf8-faithful", "other-error"])
def test_only_a_locale_dependent_read_counts_as_proof(outcome, faithful, broken, why):
    assert locale_read_is_broken(outcome, faithful) is broken, why


def test_cp1252_really_does_decode_the_utf8_bytes_without_an_error():
    """The branch the rig takes, pinned here: not a hypothetical, a measured codec property.

    If this ever stopped holding, the mojibake branch above would be dead code and the F2 fix would
    be pretending to cover Windows.
    """
    text = "Nürburgring – Kurve"
    data = text.encode("utf-8")
    with pytest.raises(UnicodeDecodeError):
        data.decode("ascii")
    decoded = data.decode("cp1252")                  # no error ...
    assert decoded != text                           # ... and the wrong text
    assert "Nürburgring" not in decoded              # `ü` became two printable characters


def test_the_app_round_trips_non_ascii_under_a_non_utf8_default_encoding(tmp_path):
    """A child process whose default encoding is ASCII, so any locale-dependent I/O would show."""
    env = {**os.environ, "LC_ALL": "C", "LANG": "C", "LC_CTYPE": "C",
           "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0", "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONPATH": str(REPO)}
    script = tmp_path / "probe.py"
    script.write_text(PROBE, encoding="utf-8")
    proc = subprocess.run([sys.executable, str(script), str(tmp_path / "probe.txt")],
                          capture_output=True, text=True, encoding="utf-8", cwd=str(REPO), env=env)
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    # F2 (rig 2026-11-29): on Windows `LC_ALL` is ignored and the child's default is the ANSI code
    # page (cp1252 on the driver's box). Any non-UTF-8 default proves what this test exists to prove —
    # that an unencoded read does not return the file's text — so the precondition is "not UTF-8",
    # not "ASCII".
    default = report["default"].lower()
    assert not default.startswith("utf"), \
        f"the probe is running in a UTF-8 default encoding ({report['default']}), which proves nothing"
    # F2 (rig 2026-11-30): the Windows run reached this line and failed, because a cp1252 read does
    # not raise — it returns mojibake. Both outcomes are the bug this probe guards; see
    # `locale_read_is_broken`.
    assert locale_read_is_broken(report["unencoded_read"], report.get("unencoded_faithful")), \
        (f"an unencoded read under {report['default']} returned the file's own text, so this probe "
         f"cannot detect the class it guards")
    # the cp1252 branch is forced in the probe, so it is covered on every platform and not only on
    # the one whose default encoding happens to be cp1252
    assert locale_read_is_broken(report["cp1252_read"]["outcome"],
                                report["cp1252_read"]["faithful"]), \
        "the forced cp1252 read returned the file's own text — the Windows branch is not covered"
    assert report["json"] is True
    assert report["csv"] is True
    assert "–" in report["csv_bytes_utf8"]
    # session.json is ASCII-escaped on purpose, so only the *reads* of it could ever break
    assert report["json_bytes_ascii"] is True
