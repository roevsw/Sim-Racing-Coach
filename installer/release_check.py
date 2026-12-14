"""Release gate: a zip is only shippable if every batch file inside it is cmd-safe.

`python -m installer.release_check sim-coach-v0.1.9.zip` — or `--all` to check every
`sim-coach-*.zip` in the project root. The rig proved that a batch file with bare LF endings
fails in real `cmd.exe` (`The system cannot find the batch label specified - which`), so this runs
on the artefact itself, not only on the source tree.

`--tree` applies the same gate to the tree, and `--scripts` renders every page of the tree and
checks every `<script>` block with `installer/script_check.py`: no quickjs, no browser, so it also
runs here and on the rig, where the quickjs tests are skipped (G9a/L10). `--scripts` runs the name
layer too (`tests/script_audit.py`, G26): a call to a function that is defined nowhere, a `const`
used before its declaration, a name that is never declared — the two L14 faults and a typo.
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

REQUIRED = ("CONTRACT.md", "CHANGELOG.md", "README.md", "requirements.txt", "start.bat",
            "check.bat", "recover.bat", "dump.bat", "replay.bat")

#: Files that arrived after v0.1.0. A zip built before one of them is still a valid historical
#: artefact sitting in the project root, so the gate asks for it only from the version that shipped
#: it. The tree is always checked against the full list.
REQUIRED_SINCE = {"simcoach.bat": (0, 1, 29),
                  # LOCAL FIX L88: start.bat installs from the lock, with --require-hashes
                  "requirements.lock": (0, 3, 36)}


def _required_for(name: str) -> list[str]:
    version = _version(name)
    return list(REQUIRED) + [key for key, since in REQUIRED_SINCE.items() if version >= since]


def _version(name: str) -> tuple[int, ...]:
    """`sim-coach-v0.1.28.zip` → (0, 1, 28); an unrecognised name counts as the newest."""
    import re

    match = re.search(r"v(\d+)\.(\d+)\.(\d+)", name)
    return tuple(int(part) for part in match.groups()) if match else (999, 999, 999)


def check_csharp(text: str, name: str = "file") -> list[str]:
    """Bracket balance of a C# source, with comments and literals removed first.

    Not a compiler — the rig has MSBuild. What it catches is the class of mistake a hand edit makes in
    a file nothing here can build: an unbalanced brace, a string that runs past its line, a bad escape.
    """
    problems: list[str] = []
    code: list[str] = []
    index, line = 0, 1
    while index < len(text):
        char = text[index]
        if char == "\n":
            line += 1
            code.append(char)
            index += 1
        elif text.startswith("//", index):
            while index < len(text) and text[index] != "\n":
                index += 1
        elif text.startswith("/*", index):
            index += 2
            while index + 1 < len(text) and not text.startswith("*/", index):
                if text[index] == "\n":
                    line += 1
                index += 1
            index += 2
        elif char == '"':
            start = line
            index += 1
            while index < len(text):
                char = text[index]
                if char == "\\":
                    if text[index + 1:index + 2] not in ('\\', '"', "'", "0", "a", "b", "f", "n", "r",
                                                         "t", "v", "u", "x"):
                        problems.append(f"{name}: line {line}: bad escape")
                    index += 2
                elif char == '"':
                    index += 1
                    break
                elif char == "\n":
                    problems.append(f"{name}: line {start}: a string literal runs past its line")
                    break
                else:
                    index += 1
            code.append('""')
        elif char == "'":
            start = line
            index += 1
            while index < len(text):
                char = text[index]
                if char == "\\":
                    index += 2
                elif char == "'":
                    index += 1
                    break
                elif char == "\n":
                    problems.append(f"{name}: line {start}: a char literal runs past its line")
                    break
                else:
                    index += 1
            code.append("''")
        else:
            code.append(char)
            index += 1
    closing = {"}": "{", ")": "(", "]": "["}
    stack: list[tuple[str, int]] = []
    line = 1
    for char in code:
        if char == "\n":
            line += 1
        elif char in "{([":
            stack.append((char, line))
        elif char in "})]":
            if not stack or stack[-1][0] != closing[char]:
                problems.append(f"{name}: line {line}: unmatched {char}")
            else:
                stack.pop()
    for char, opened_at in stack:
        problems.append(f"{name}: line {opened_at}: unclosed {char}")
    return problems


def check_zip(path: Path) -> list[str]:
    problems: list[str] = []
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        for required in _required_for(path.name):
            if required not in names:
                problems.append(f"missing {required}")
        for name in names:
            if name.lower().endswith(".cs"):
                problems.extend(check_csharp(archive.read(name).decode("utf-8"), name))
            if not name.lower().endswith((".bat", ".cmd")):
                continue
            data = archive.read(name)
            if data.count(b"\n") != data.count(b"\r\n"):
                problems.append(f"{name}: bare LF endings (cmd cannot find its labels)")
            if not data.endswith(b"\r\n"):
                problems.append(f"{name}: no final CRLF")
            if data.startswith(b"\xef\xbb\xbf"):
                problems.append(f"{name}: UTF-8 BOM")
            try:
                data.decode("ascii")
            except UnicodeDecodeError:
                problems.append(f"{name}: non-ASCII byte")
        #: a hidden folder at the top of the archive (`.git`, or a tool's own working folder) is never
        #: part of a release
        if any("/" in n and n.split("/", 1)[0].startswith(".") for n in names):
            problems.append("archive carries a hidden folder (.git or a tool's own)")
    return problems


def check_tree(root: Path) -> list[str]:
    """The same gate applied to the project tree itself, for a fresh unzip with no zip inside it."""
    problems: list[str] = []
    for name in _required_for("tree"):
        if not (root / name).is_file():
            problems.append(f"missing {name}")
    #: `obj` and `bin` are the build's own folders: `simhub\obj\Release\SettingsPage.g.cs` is MSBuild's
    #: generated half of a page, written in a syntax this scan reads as C# and reports 46 "bad escape"
    #: lines over. The folders are git-ignored and no release ships them; any PC that has built
    #: the plugin has them, so the gate has to skip them (the rig's v0.4.1 check failed on exactly this).
    #: and any hidden folder (`.git`, `.venv`, `.scratch`, a tool's own): none of them is the app
    skip = {"attachments", "__pycache__", "obj", "bin"}

    def skipped(path: Path) -> bool:
        folders = path.relative_to(root).parts[:-1]
        return bool(set(folders) & skip) or any(part.startswith(".") for part in folders)

    for path in root.rglob("*.cs"):
        if not skipped(path):
            problems.extend(check_csharp(path.read_text(encoding="utf-8"), str(path.relative_to(root))))
    for path in root.rglob("*"):
        if path.suffix.lower() not in (".bat", ".cmd"):
            continue
        if skipped(path):
            continue
        data = path.read_bytes()
        name = path.relative_to(root)
        if data.count(b"\n") != data.count(b"\r\n"):
            problems.append(f"{name}: bare LF endings")
        if not data.endswith(b"\r\n"):
            problems.append(f"{name}: no final CRLF")
        try:
            data.decode("ascii")
        except UnicodeDecodeError:
            problems.append(f"{name}: non-ASCII byte")
    return problems


def _script_check():
    """`installer.script_check`, imported whether this file is a module or a script.

    The gate is documented as `python -m installer.release_check`, and `f6_windows_probe.py` is
    documented as `python installer\\f6_windows_probe.py`; both ways of starting it must work.
    """
    try:
        from . import script_check                      # python -m installer.release_check
        return script_check
    except ImportError:                                # python installer/release_check.py
        import sys

        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from installer import script_check
        return script_check


def check_scripts(root: Path) -> list[str]:
    """Render every page of the tree and check its scripts — no quickjs, no browser (G9a/L10)."""
    try:
        problems = _script_check().check_tree_scripts(root)
    except Exception as error:                           # a page that cannot be rendered is a failure
        return [f"the pages could not be rendered: {type(error).__name__}: {error}"]
    return [str(problem) for problem in problems]


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parent.parent
    if "--scripts" in argv:
        problems = check_scripts(root)
        print(f"scripts: {'OK' if not problems else 'FAILED'}")
        for problem in problems:
            print(f"  - {problem}")
        return 1 if problems else 0
    if "--tree" in argv:
        problems = check_tree(root)
        print(f"tree: {'OK' if not problems else 'FAILED'}")
        for problem in problems:
            print(f"  - {problem}")
        return 1 if problems else 0
    targets = [Path(a) for a in argv if not a.startswith("-")]
    if not targets:
        targets = sorted(root.glob("sim-coach-*.zip"))
    if not targets:
        print("no zip to check")
        return 0
    failed = 0
    for path in targets:
        problems = check_zip(path)
        print(f"{path.name}: {'OK' if not problems else 'FAILED'}")
        for problem in problems:
            print(f"  - {problem}")
        failed += bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
