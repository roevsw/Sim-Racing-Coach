"""Checks on the SimHub overlay plugin that need neither SimHub nor a C# compiler.

The plugin is C# with a WPF page, and this machine cannot compile or run either one. What can be
checked here is that the source, the page and the build description say the same thing: that every
file the overlay's project compiles is there, that the page is compiled rather than read at run time,
that the names the plugin publishes are the names its page prints, that the names it reads from Sim
Coach are the names its README documents, that the data update — which shares a thread with the
recorder — holds nothing but a counter, and that the plugin opens no port and asks nobody but this PC.

**Exactly which files are judged**: the ones `SimCoachOverlay.csproj` compiles, read out of that
project. The recorder's bridge lives in the same folder and is a different plugin with its own
project; its UDP socket and its older comments are its job and are not this plugin's to change, so it
is never in the list below.

What these checks cannot tell you is whether the opened page draws as intended or whether SimHub
accepts the calls; that is what the numbered steps in RIG-STEPS.md are for.

Run: `python -m pytest tests/test_overlay_plugin.py`.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parent.parent / "simhub"
PROJECT = PLUGIN / "SimCoachOverlay.csproj"
#: The readme the release carries. The project root's `README.md` is never shipped: the driver keeps
#: it as committed, so anything a driver reads about the plugin has to be in this one.
SHIPPED_README = PLUGIN / "README.md"


def install_body() -> str:
    """`install-overlays.bat` as cmd reads it: ASCII text with its CRLF endings still on the lines."""
    return (PLUGIN / "install-overlays.bat").read_bytes().decode("ascii")


def project() -> str:
    return PROJECT.read_text(encoding="utf-8")


def overlay_sources() -> list[Path]:
    """The overlay's own files: the project's `<Compile Include=...>` list, and nothing else."""
    names = re.findall(r'<Compile Include="([^"]+)"', project())
    assert names, "the overlay's project compiles something"
    return [PLUGIN / name for name in names]


def overlay_pages() -> list[Path]:
    return [PLUGIN / name for name in re.findall(r'<Page Include="([^"]+)"', project())]


SOURCES = overlay_sources()


def text(name: str) -> str:
    return (PLUGIN / name).read_text(encoding="utf-8")


def method_body(source: str, signature: str) -> str:
    """The text of one method, from its opening brace to its closing brace."""
    start = source.index(signature)
    opened = source.index("{", start)
    depth = 0
    for index in range(opened, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[opened:index + 1]
    raise AssertionError("the method is not closed: " + signature)


def test_the_plugin_is_here_at_all() -> None:
    assert SOURCES, "the project names its sources"
    assert overlay_pages(), "the project names its page"
    for path in SOURCES + overlay_pages():
        assert path.is_file(), path.name


def test_the_overlay_builds_its_own_files_and_leaves_the_bridge_alone() -> None:
    """Two plugins, two projects: the bridge must not ride into the overlay's build, and every file
    the overlay does build must exist on disk."""
    text_of_project = project()
    assert "SimCoachBridge.cs" not in text_of_project
    assert "SimCoachBridge.csproj" not in text_of_project
    for path in SOURCES + overlay_pages():
        assert path.is_file(), path.name


def test_the_page_is_compiled_not_read_at_run_time() -> None:
    """Compiled XAML fails the build, loudly. XAML read at run time fails in front of the driver."""
    text_of_project = project()
    assert '<Page Include="SettingsPage.xaml">' in text_of_project
    assert '<Compile Include="SettingsPage.xaml.cs">' in text_of_project
    #: **One import of the WPF targets, and it is not this file's.** The project imported
    #: `Microsoft.WinFX.targets` itself while `Microsoft.CSharp.targets` already brings it in, and the
    #: rig's build said so on every build: `SimCoachOverlay.csproj(79,3): warning MSB4011`. The import
    #: went in v0.4.1 but the file was never in the release, so the warning was still there. This is
    #: the check that a real element cannot come back: a comment mentioning the name is not an Import.
    imports = re.findall(r"<Import\b[^>]*>", text_of_project)
    assert not [line for line in imports if "WinFX" in line], "the WPF targets are imported twice"
    assert "MSB4011" in text_of_project, "the reason the import is gone is written where it went"
    xaml = text("SettingsPage.xaml")
    assert 'x:Class="SimCoach.SettingsPage"' in xaml
    code = text("SettingsPage.xaml.cs")
    assert "namespace SimCoach" in code
    assert "partial class SettingsPage" in code
    assert "InitializeComponent()" in code, "the compiled page connects its fields here"


def test_the_page_asks_for_handlers_and_fields_that_exist() -> None:
    """A Click attribute with no method behind it, or a field no name in the page declares, is a
    page that throws when the driver opens it — and this is the only place that can be seen here."""
    xaml = text("SettingsPage.xaml")
    code = text("SettingsPage.xaml.cs")
    clicks = set(re.findall(r'Click="([A-Za-z0-9_]+)"', xaml))
    handlers = set(re.findall(r"private void ([A-Za-z0-9_]+)\(object sender, RoutedEventArgs e\)", code))
    assert clicks, "the page has buttons"
    assert clicks <= handlers, sorted(clicks - handlers)
    named = set(re.findall(r'x:Name="([A-Za-z0-9_]+)"', xaml))
    used = set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\.(?:Text|IsChecked)\b", code))
    assert used <= named, sorted(used - named)


def test_the_names_the_plugin_publishes_are_the_names_it_attaches() -> None:
    """The page prints one string of names; the overlay binds to the attached ones. They agree."""
    source = text("SimCoachOverlay.cs")
    attached = re.findall(r'Attach\("([A-Za-z0-9_]+)"', source)
    assert len(attached) == len(set(attached)), "a name is attached twice"
    listed_part = source[source.index("public const string PublishedList ="):
                         source.index(";", source.index("public const string PublishedList ="))]
    printed = [part.strip() for part in "".join(re.findall(r'"([^"]*)"', listed_part)).split(",")]
    # the map's outline slots are attached in a loop of `MapDotSlots`, and printed as one range
    slots = int(re.search(r"public const int MapDotSlots = (\d+);", source).group(1))
    assert f"MapDot1X-MapDot{slots}Y" in printed, "the map's slots are not on the page"
    assert 'Attach(name + "X"' in source and 'Attach(name + "Y"' in source, "the slots are not attached"
    printed = [name for name in printed if name != f"MapDot1X-MapDot{slots}Y"]
    assert printed == attached, (printed, attached)


def test_every_published_name_is_documented() -> None:
    source = text("SimCoachOverlay.cs")
    listed_part = source[source.index("public const string PublishedList ="):
                         source.index(";", source.index("public const string PublishedList ="))]
    printed = [part.strip() for part in "".join(re.findall(r'"([^"]*)"', listed_part)).split(",")]
    readme = text("README.md")
    documented = set(re.findall(r"`([A-Za-z0-9_]+)`", readme))
    printed = [name for name in printed if not re.fullmatch(r"MapDot1X-MapDot\d+Y", name)]
    assert {"MapDot1X", "MapDot216Y"} <= documented, "the map's slots are not documented"
    assert set(printed) <= documented, sorted(set(printed) - documented)


def test_the_names_read_from_sim_coach_are_the_documented_names() -> None:
    """Sim Coach's reply is the only outside thing this plugin parses, so its names are pinned."""
    source = text("CoachValues.cs")
    read = set(re.findall(r'\b[a-z_][A-Za-z0-9_]*\.(?:Number|Whole|Flag|Text)\("([a-z0-9_]+)"', source))
    assert read, "the plugin reads something from Sim Coach"
    documented = set(re.findall(r"`([a-z0-9_]+)`", text("README.md")))
    assert read <= documented, sorted(read - documented)


def test_a_value_that_is_present_but_null_is_not_called_missing() -> None:
    """The page's list of absent names sends the driver looking. A name Sim Coach sends as null is
    working — only a name that is not there at all may be reported."""
    source = text("CoachValues.cs")
    assert "if (_table.TryGetValue(name, out raw)) return raw;" in source, \
        "a name that is present is returned whatever its value"
    assert "// present, even when its value is null" in source
    assert source.count("_missing.Add") == 3, \
        "a whole table absent, or one name absent: nothing else is called missing"
    assert 'if (OverlayJson.Has(top, null, "track_length_m"))' in source, \
        "a null top-level track length is an answer, not a reason to look elsewhere"


def test_the_data_update_holds_one_counter_and_nothing_else() -> None:
    """This method shares a thread with the recorder. One statement is the whole promise."""
    body = method_body(text("SimCoachOverlay.cs"), "public void DataUpdate(")
    statements = [line.strip() for line in body.splitlines()
                  if line.strip() and not line.strip().startswith("//")]
    assert statements == ["{", "Interlocked.Increment(ref _updates);", "}"], statements


def test_the_request_path_is_bounded() -> None:
    """The rate, the wait and the reply size are the three limits that keep the cost small."""
    settings = text("OverlaySettings.cs")
    assert "public const int MinPeriodMs = 200;" in settings
    assert "public const int MaxPeriodMs = 5000;" in settings
    assert "public const int AnswerTimeoutMs = 1000;" in settings, "the wait is a second of its own"
    assert "public int PeriodMs = 250;" in settings, "the default is four a second"
    poller = text("OverlayPoller.cs")
    assert "int period = settings == null ? 250 : settings.EffectivePeriodMs;" in poller, \
        "with no settings yet the poll is still four a second, not two"
    assert "public const int MaxReplyChars = 64 * 1024;" in poller
    assert "IsBackground = true" in poller
    assert "ThreadPriority.BelowNormal" in poller


def test_the_wait_for_an_answer_is_not_the_gap_between_polls() -> None:
    """A deadline and a rate are two numbers.

    The first build made the wait the shorter of the period and 1000 ms, so at the default period a
    request had 250 ms to answer. The rig's log on 2026-12-13 has four asks timing out at exactly that
    figure (`no answer within 250 ms`) while Sim Coach was answering, and answers that did arrive took
    2.2-4.0 ms - there was nothing in between, which is what a deadline set by the poll rate looks
    like. The wait is now its own constant, longer than any period the page allows and shorter than
    the 2000 ms after which values are called stale.
    """
    settings = text("OverlaySettings.cs")
    assert "period < 1000 ? period : 1000" not in settings, "the wait must not be computed from the rate"
    wait = settings[settings.index("public int RequestTimeoutMs"):]
    wait = wait[:wait.index("}") + 1]
    assert "AnswerTimeoutMs" in wait and "EffectivePeriodMs" not in wait, wait
    assert "public const int AnswerTimeoutMs = 1000;" in settings
    assert settings.index("public const int AnswerTimeoutMs") < settings.index("public int RequestTimeoutMs")
    poller = text("OverlayPoller.cs")
    assert "request.Timeout = timeoutMs;" in poller
    assert "request.ReadWriteTimeout = timeoutMs;" in poller
    assert "KeepAlive = false" in poller, \
        "a connection the other end has closed is answered by nothing, so each ask opens its own"


def test_the_log_records_changes_of_state_and_not_every_ask() -> None:
    """One drive wrote 25 926 lines, because the line carried the time the answer took.

    The line is now keyed on the state and its sentence - and on the first words of a failure's reason,
    so two kinds of failure stay two lines - and the time of the answer is written into the line without
    deciding whether there is one. A slow answer keeps a line of its own, rate-limited, because a
    machine that has gone slow is the one thing an overlay shows and the state does not.
    """
    body = method_body(text("OverlayPoller.cs"), "private void LogChange(")
    key = re.search(r"string key = ([^;]+);", body)
    assert key, body
    assert "PollMs" not in key.group(1), "the time of the answer must not decide whether to log"
    assert "snapshot.Transport" in key.group(1) and "snapshot.Said" in key.group(1), key.group(1)
    assert "KindOf(snapshot.Reason)" in key.group(1), "a change of failure is a change of state"
    assert body.index("if (key != _lastLogged)") < body.index("Write("), \
        "the line is written only once it is known to be a change"
    assert "SlowAnswerMs" in body and "SlowAnswerEveryMs" in body, \
        "a slow answer keeps a line of its own, at most one every ten seconds"
    poller = text("OverlayPoller.cs")
    assert "private const int SlowAnswerMs = 500;" in poller
    assert "private const int SlowAnswerEveryMs = 10000;" in poller


def test_the_page_says_sim_coach_has_no_value_yet() -> None:
    """A block Sim Coach sends as null is not a name it left out.

    `CoachValues` tells the two apart for a scalar and not for a whole block - a `corner` of null is
    reported by its block name - so one sentence has to be true of both, and "did not send" was not
    true of the first. The rig's step 13 now asks for that line word for word.
    """
    page = text("SettingsPage.xaml.cs")
    assert '"Sim Coach has no value yet for: "' in page
    assert "did not send" not in page, "a value sent as null is not a missing name"
    readme = text("README.md")
    assert "did not send" not in readme
    assert "has no value for yet" in readme
    assert "// present, even when its value is null" in text("CoachValues.cs"), \
        "the test above is about the reading, not just the wording"


def test_the_page_says_how_long_a_request_may_wait() -> None:
    """The driver should be able to read the deadline off the page, not out of the source."""
    page = text("SettingsPage.xaml.cs")
    assert 'ms, waiting up to " + settings.RequestTimeoutMs' in page
    assert '" ms for each answer, and calling the values stale after "' in page


def test_the_plugin_asks_this_pc_and_opens_nothing() -> None:
    """No listener, no other host: the overlay is a client of one local address and nothing else."""
    for path in SOURCES:
        source = path.read_text(encoding="utf-8")
        for forbidden in ("TcpListener", "HttpListener", "UdpClient", "new Socket", "BeginListen"):
            assert forbidden not in source, (path.name, forbidden)
        assert "0.0.0.0" not in source, path.name
    hosts = set()
    for path in SOURCES:
        hosts.update(re.findall(r'"http://([^/"]+)', path.read_text(encoding="utf-8")))
    assert hosts, "the plugin names one address"
    for host in hosts:
        assert host.split(":")[0] in ("127.0.0.1", "localhost"), host


def test_only_this_pc_is_accepted() -> None:
    """A typed address pointing at another machine is refused before any request is made."""
    source = text("SimCoachAddress.cs")
    assert 'folded == "127.0.0.1"' in source
    assert 'folded == "localhost"' in source
    assert 'folded == "::1"' in source
    assert 'parsed.Scheme != "http"' in source


def test_the_build_script_builds_and_installs_both_plugins() -> None:
    """The bridge's build must keep working exactly as it did, and the page must be built too."""
    bat = text("build.bat")
    assert "for %%P in (SimCoachBridge.csproj SimCoachOverlay.csproj) do (" in bat, \
        "one loop builds both, so the bridge cannot drift out of the build"
    assert "if errorlevel 1 goto buildfail" in bat
    assert bat.count('copy /y "%~dp0bin\\Release\\') == 2, "both DLLs are offered for install"
    assert "SimCoachOverlay.dll" in bat
    assert b"\r\n" in (PLUGIN / "build.bat").read_bytes(), \
        "a batch file keeps Windows line endings"


def test_nothing_a_driver_reads_mentions_how_the_work_was_done() -> None:
    """Plain words only, in what this plugin shows and says.

    Only this plugin's own files: `README.md` also carries the recorder's documentation and
    `SimCoachBridge.cs` is not this project's file, and neither is ours to rewrite. The match is case
    sensitive, so `Math.Round` and `PenLineCap.Round` — names in the code, not prose — do not count.
    """
    banned = re.compile(r"\b(CONTRACT|TODO|FIXME|XXX|hack)\b|\bround\b")
    for path in SOURCES + overlay_pages() + [PLUGIN / "build.bat", PLUGIN / "SimCoachOverlay.csproj"]:
        found = banned.findall(path.read_text(encoding="utf-8"))
        assert not found, (path.name, found)

# ------------------------------------------------------------------- the overlays, as shipped files
def test_the_shipped_overlays_fire_the_gear_cue_on_the_hint_and_nothing_else() -> None:
    """The amber cue must bind `GearHint`, or a downshift flashes it.

    `GearHint` exists only while Sim Coach's rule calls the box neutral **and** the car is in a braking
    zone; `CornerGear` exists for every corner and is the reference lap's gear, not a warning. A file
    that binds the cue to `CornerGear` looks identical in a mock-up and fires on every downshift on the
    road — which is exactly what the first version of these files did, so this test exists.
    """
    import json

    overlays = sorted(PLUGIN.glob("overlay/*.djson"))
    assert overlays, "no overlay files are shipped"
    cues_seen = 0
    #: the two corner overlays, by name: the map overlay draws an outline and two dots and has no cue to
    #: bind wrongly, but the files that do draw one must not lose it.
    #: (2026-12-14) the strip, `Sim Coach overlay-2`, is live inputs and speed lines only, at the driver's
    #: word, so the corner overlay is the one that draws the cue
    corner_overlays = {"Sim Coach overlay.djson"}
    seen_corner = set()
    for path in overlays:
        dashboard = json.loads(path.read_text(encoding="utf-8-sig"))
        items = dashboard["Screens"][0]["Items"]
        cues = [item for item in items if item.get("Name") == "gear cue"]
        if not cues:
            assert path.name not in corner_overlays, f"{path.name} has no gear cue"
            continue
        if path.name in corner_overlays:
            seen_corner.add(path.name)
        cues_seen += len(cues)
        for cue in cues:
            bindings = cue.get("Bindings") or {}
            text = bindings.get("Text", {}).get("Formula", {}).get("Expression", "")
            visible = bindings.get("Visible", {}).get("Formula", {}).get("Expression", "")
            assert "GearHint" in text, (path.name, text)
            assert "GearHint" in visible, (path.name, visible)
            assert "CornerGear" not in text and "CornerGear" not in visible, (
                f"{path.name}: the cue is bound to the reference's gear, not to the hint")
        whole = json.dumps(dashboard)
        assert "CornerGear" not in whole, (
            f"{path.name}: the reference's gear is bound somewhere; the cue must fire on the hint alone")


# ------------------------------------------------------------------ the pictures and the install route
def test_every_shipped_dashboard_has_a_picture_beside_it() -> None:
    """SimHub's list shows `<name>.djson.png`, and a dashboard without one is an empty space there.

    The rule is SimHub's own: its *SimHub - Live map* dashboard ships `SimHub - Live map.djson.png`
    and `SimHub - Live map.djson.00.png`, both 300 x 310 - that dashboard's `BaseWidth` x
    `BaseHeight` - and both the same bytes. So: two names, the dashboard's own size, the same bytes,
    and a picture that is a drawing of the dashboard as it stands now. The drawing is the one
    renderer the tree has, `tools/overlay/render.py`, which is what writes them; a dashboard that
    changed without its picture is caught here.
    """
    import json

    pytest.importorskip("PIL.Image")
    import sys

    sys.path.insert(0, str(PLUGIN.parent))
    from PIL import Image  # noqa: E402

    from tools.overlay import render  # noqa: E402

    shipped = sorted(PLUGIN.glob("overlay/*.djson"))
    assert shipped, "no dashboards are shipped"
    for path in shipped:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
        size = (int(document["BaseWidth"]), int(document["BaseHeight"]))
        one = path.with_name(path.name + ".png")
        two = path.with_name(path.name + ".00.png")
        for target in (one, two):
            assert target.is_file(), f"{path.name}: nothing at {target.name}"
            with Image.open(target) as picture:
                assert picture.format == "PNG", target.name
                assert picture.size == size, (target.name, picture.size, size)
        assert one.read_bytes() == two.read_bytes(), f"{path.name}: the two names are not the same picture"
        tags = render.picture_tags(one)
        assert tags["dashboard"] == render.dashboard_digest(path), (
            f"{path.name} has changed and its picture has not: run `python -m tools.overlay.render`")
        if tags["faces"] == render.faces_tag():
            #: the same faces that drew the picture are on this machine: the pixels must be the
            #: renderer's own too. On a PC whose Consolas and Segoe UI drew nothing here, the glyphs
            #: differ from a picture drawn with DejaVu, and the digest above is the check that holds.
            fresh = render.draw(document)
            assert fresh.size == size
            with Image.open(one) as picture:
                assert picture.convert("RGBA").tobytes() == fresh.tobytes(), (
                    f"{path.name} has changed and its picture has not: "
                    f"run `python -m tools.overlay.render`")


def test_the_preview_tool_draws_the_dashboards_own_wording() -> None:
    """What the picture carries is what the file says, evaluated - not a guess from a name.

    The `Text` bindings are formulas: a rounded number formatted to words with `'m'` appended, an
    arrow chosen by a comparison, a sentence chosen by two tests. `tools/overlay/expr.py` is the
    renderer's own evaluator, and it is run over one lap of sample values (`render.DRIVING`), so a
    picture of the corner says `95 m` and `146 km/h` and the arrow the direction asks for, and an
    element whose value is empty is not in the picture at all. Every formula in every shipped file is
    evaluated here, so a formula the renderer cannot draw fails the deck instead of drawing a blank.
    """
    import json

    pytest.importorskip("PIL.Image")
    import sys

    sys.path.insert(0, str(PLUGIN.parent))
    from tools.overlay import expr, render  # noqa: E402

    assert expr.value("isnull([SimCoachOverlay.GearHint])", render.DRIVING) is False
    assert expr.value("isnull([SimCoachOverlay.GearHint])", {}) is True
    assert expr.value("format([DataCorePlugin.GameData.NewData.SpeedKmh], '0')",
                      render.DRIVING) == "252"
    assert expr.value("if([SimCoachOverlay.CornerDirection] = 'left', 'A', 'B')",
                      render.DRIVING) == "A"
    assert expr.value("format(round([SimCoachOverlay.CornerToEntryM], 0), '0') + ' m'",
                      render.DRIVING) == "95 m"
    with pytest.raises(expr.FormulaError, match="correct format"):
        expr.value("round([SimCoachOverlay.CornerToEntryM], 0) + ' m'", render.DRIVING)

    for path in sorted(PLUGIN.glob("overlay/*.djson")):
        document = json.loads(path.read_text(encoding="utf-8-sig"))
        for item in document["Screens"][0]["Items"]:
            for binding, entry in (item.get("Bindings") or {}).items():
                formula = ((entry or {}).get("Formula") or {}).get("Expression", "")
                if not formula:
                    continue
                try:
                    expr.value(formula, render.DRIVING)
                    if binding == "Visible":
                        #: an element whose value is absent is not drawn: its Visible formula has to
                        #: answer for a world where nothing is known, not only for a lap
                        expr.value(formula, {})
                except expr.FormulaError as error:  # pragma: no cover - reported
                    raise AssertionError(f"{path.name}: {item.get('Name')}/{binding}: {error}") from error


def test_the_install_script_puts_each_dashboard_where_simhub_reads_it() -> None:
    """Dash Studio showed no import; what works is the folder SimHub reads.

    The rig copied each file into `.../SimHub/DashTemplates/<name>/<name>.djson` plus its
    `.metadata` and the list then named them "Sim Coach overlay" and "Sim Coach overlay (strip)". The
    script does what the rig did by hand, for every shipped dashboard, without a list that can go
    stale - and it does it with SimHub closed, because that folder is read at start.
    """
    script = PLUGIN / "install-overlays.bat"
    assert script.is_file(), "there is no install script for the dashboards"
    raw = script.read_bytes()
    assert b"\r\n" in raw, "a batch file keeps Windows line endings"
    body = raw.decode("utf-8")
    assert "DashTemplates" in body
    assert "%SIMHUB_INSTALL_PATH%" in body, "the same variable build.bat already uses"
    assert "SimHubWPF.exe" in body, "the folder is the one with SimHub in it, not a guess"
    assert "~dp0overlay\\*.djson" in body, "every shipped dashboard, not a list that can go stale"
    for copied in ('"%SOURCE%"', '"%SOURCE%.metadata"', '"%SOURCE%.png"', '"%SOURCE%.00.png"'):
        assert copied in body, copied
    assert "administrator rights" in body, "Program Files needs them, and the message says so"


def test_the_install_script_says_how_many_dashboards_it_copied() -> None:
    """The title and the last message said "two dashboards" while the folder held three.

    A number written into prose goes stale the moment a dashboard is added, and this one did. The
    script counts what it copied and says that number, and the title names no count at all.
    """
    body = install_body()
    assert "title Sim Coach - install the dashboards" in body
    lowered = body.lower()
    assert "two dashboard" not in lowered and "two entries" not in lowered, \
        "the count in the prose is the count that went stale"
    assert 'set "COUNT=0"' in body and "set /a COUNT+=1" in body, "the count is the loop's own"
    assert body.index("set /a COUNT+=1") > body.index('call :one "%%~dpnxD"'), \
        "counted inside the loop that copies"
    assert "Copied %COUNT% dashboard(s)" in body, "the last message says what was copied"


def test_the_install_script_uses_the_loop_variable_cmd_requires() -> None:
    """In a batch file a `for` variable needs two percent signs; one stops cmd at once.

    The rig double-clicked a copy with `echo     %~nD`: `The following usage of the path operator in
    batch-parameter substitution is invalid: %~nD`, the window closed, nothing was copied, and the
    driver ran it twice. Every `~...D` in the file is therefore `%%~...D`, and `%~1`/`%~n1` (the
    subroutine's own argument) are not touched by that rule.
    """
    body = install_body()
    assert 'for %%D in ("%~dp0overlay\\*.djson")' in body
    for reference in ("~nD", "~dpnxD", "~dD", "~dpD", "~xD", "~fD", "~zD"):
        for match in re.finditer(re.escape(reference), body):
            assert body[max(0, match.start() - 2):match.start()] == "%%", \
                f"{reference} in a batch file needs %%%% in front: {body[match.start() - 20:][:40]!r}"
    assert 'call :one "%%~dpnxD"' in body, "the loop's file goes to the subroutine by its own name"


def test_the_install_script_ends_every_path_with_a_command_exit_code() -> None:
    """`exit /b` is what `build.bat` reads and what a double-click window closes with.

    Each path out of the script has its own code, and the copy that fails does not report success: a
    release whose installer says 0 after a refused copy is a release that lies to the bat that
    started it.
    """
    body = install_body()
    blocks, current = {}, None
    for line in body.splitlines():
        if re.fullmatch(r":[A-Za-z0-9_]+", line):
            current, blocks[line[1:]] = line[1:], []
        elif current is not None:
            blocks[current].append(line)
    codes = {name: [int(code) for code in re.findall(r"(?:^|\s)exit /b (\d+)$",
                                                     "\n".join(lines).strip(), re.M)]
             for name, lines in blocks.items()}
    for name in ("nosimhub", "noexe", "notemplates", "copyfail"):
        assert codes.get(name) == [1], (name, codes.get(name))
    for name in ("cancelled", "done"):
        assert codes.get(name) == [0], (name, codes.get(name))
    assert codes.get("one") == [1, 1, 1, 1, 1, 0], "a failed copy fails the subroutine"
    called = set(re.findall(r"\bgoto ([A-Za-z0-9_]+)", body)) | set(re.findall(r"\bcall :([A-Za-z0-9_]+)",
                                                                           body))
    assert called <= set(blocks), sorted(called - set(blocks))


@pytest.mark.skipif(os.name != "nt", reason="cmd.exe is on the rig's PC, not on this machine")
def test_the_install_script_copies_every_dashboard_when_cmd_runs_it(tmp_path) -> None:
    """The test above is a reading of the script. This one is cmd running it, on the rig.

    A fake SimHub folder with `SimHubWPF.exe` and `DashTemplates`, `y` on the prompt, and then every
    dashboard that is shipped must be in its own folder with its metadata and its two pictures — the
    thing no reading of the text can say. The count in the last message is the number of files copied.
    """
    simhub = tmp_path / "SimHub"
    (simhub / "DashTemplates").mkdir(parents=True)
    (simhub / "SimHubWPF.exe").write_bytes(b"")
    shipped = sorted(path.name for path in (PLUGIN / "overlay").glob("*.djson"))
    assert shipped, "there is a dashboard to install"
    completed = subprocess.run(["cmd", "/c", str(PLUGIN / "install-overlays.bat")], cwd=str(PLUGIN),
                               env=dict(os.environ, SIMHUB_INSTALL_PATH=str(simhub)),
                               input=b"y\r\n\r\n", capture_output=True, timeout=180)
    said = completed.stdout.decode("cp1252", "replace")
    assert completed.returncode == 0, (completed.returncode, said, completed.stderr)
    for name in shipped:
        folder = simhub / "DashTemplates" / name[:-len(".djson")]
        for copied in (name, name + ".metadata", name + ".png", name + ".00.png"):
            assert (folder / copied).is_file(), f"{name}: {copied} was not copied"
    assert f"Copied {len(shipped)} dashboard(s)" in said, said[-400:]


def test_the_readme_says_where_a_dashboard_goes_and_which_files_it_needs() -> None:
    """The readme that ships is `simhub/README.md`; the project root's `README.md` is not shipped.

    The driver keeps the root `README.md` as committed and no release of the app writes it, so the
    sentence about where a dashboard goes has to be in the plugin folder's own readme. This test read
    `PLUGIN / "README.md"` all along — the constant below is what makes that visible instead of
    implied by the helper, and the two assertions after it fail if it is ever pointed at the root's.
    """
    readme = SHIPPED_README.read_text(encoding="utf-8")
    assert SHIPPED_README == PLUGIN / "README.md", "the readme that ships is the plugin folder's"
    assert SHIPPED_README.parent.name == "simhub"
    assert "DashTemplates" in readme
    assert "install-overlays.bat" in readme
    assert "No import" in readme or "no import" in readme
    assert "tools.overlay.render" in readme, "the renderer that draws the list pictures, by its command"
    assert ".djson.png" in readme
    assert "two entries" not in readme and "two dashboards" not in readme, \
        "the install sentence counted two while the folder held three"
