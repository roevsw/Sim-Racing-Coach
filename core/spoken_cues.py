"""Spoken cues while driving: a few short sentences, read by a voice Windows already has.

The driver asked for a voice that reads the lap time after a lap, without looking away from the
road, and with three rules: **off by default**, **offline** (Windows' own `System.Speech` voice,
nothing downloaded and nothing sent anywhere), and **never during heavy braking or turning**.

What is said, and why these three
---------------------------------
* **lap done** — the lap's own recorded time and the gap to the comparison lap the overlay already
  uses (this drive's best valid lap by default, `core.overlay_feed`'s reference), or "new best" /
  "first timed lap" when that is what happened. It is the one number a driver looks for after the
  line; hands and eyes stay where they are.
* **target** — when a target lap time is set for this car, track and layout
  (`core.target_time`), whether that lap was under or over it. One clause on the same sentence, no
  second utterance.
* **out of the pits** — one note when the game says the car is back on the track after the pit
  lane or the pit box. It is the moment an out-lap begins, and it is said only once the car is out
  of the pits, because the engine is silent in the pits.

The numbers are never worked out again here. The engine reads the recorder's live state
(`RecorderService.state()`, the same lock-light read an overlay makes) for the gate and for the
finished lap, whose time the recorder has some milliseconds after the line, and the overlay feed's
snapshot (`core.overlay_feed.answer()`) for the lap it is compared with and the target — so a spoken lap time is the number the app's own pages print, and the engine adds
no read of a lap file. It runs on its own daemon thread (`CueService`), started next to the overlay
feed at the app's start-up and never inside the window that records a frame.

When it is silent
-----------------
A cue **starts only in a quiet moment**: not while the car is braking hard, turning hard, paused, in
the pits or not recording. A sentence is about 3.5 s of speech. When the car brakes or turns hard
(`LOUD_BRAKE` and its neighbours) for `LOUD_FOR_S` before it is finished, or the game is paused, the voice
is **cut off** there. The gate is the recorder's own live values (`ingest.live.LiveTracker`):

* `brake` below `QUIET_BRAKE` (15 % of the pedal),
* `steering` below `QUIET_STEERING` (25 % of lock),
* a `LAT_G_WINDOW_S` (0.5 s) rolling mean of `lat_g` below `QUIET_LAT_G` (0.8 g). The recorded
  lateral channel is noisy sample to sample (measured on the real drives: at 277 km/h on Monza's
  straight, steering 0.008, `lat_g` read -0.15, -0.98, -0.09, -1.01, +0.63), and the signed
  rolling mean is what separates a straight from a corner: its correlation with `v * yaw_rate` in g
  is 0.97 against 0.90 for the raw sample (Monza lap 5). The rolling mean is kept here, from the
  ticks the engine already makes, so the recording path pays nothing for it.

If the moment is not quiet when a lap finishes, the cue waits; each tick checks again and speaks
as soon as the gate is open. If no quiet moment comes within `MAX_WAIT_S` (4 s), or the recorded
lap arrives more than `LATE_AFTER_S` (3 s) after the line, **the cue is dropped, not queued** —
spoken over the next braking zone it would be worse than not spoken. A second cue that arrives
while one is waiting replaces it; a cue that arrives while the voice is still speaking is dropped.
Every drop is kept with its sentence in `status()`, and the page prints the last of them, so a
missing cue is never a silent one. A finished lap that brought no lap time (not valid, or not a whole
timed lap) is noted the same way.

One voice, two windows
----------------------
The driver's two windows record the same drive. The window that reads the game itself knows the pits
and speaks; it holds a claim for as long as it is connected (`VoiceClaim`, a lock the system drops when
the window closes). The other window speaks only when nobody holds that claim.

The voice
---------
On Windows the speaker is one `powershell.exe` helper (`POWERSHELL_SCRIPT`, started through
`core.no_window.launch_program` so it has no console window and cannot take the focus from the
game), which loads `System.Speech.Synthesis.SpeechSynthesizer` and reads one line per cue from its
standard input. It is started when the driver switches cues on, stays alive while they are on, and
is closed when they are switched off or the app stops. A sentence is `rate<TAB>volume<TAB>text`, and
the single word `stop` cuts it off; the helper answers `ready`, `ok`, `cut`, `note <sentence>` or
`error <sentence>` on its standard output. A cue counts as spoken when the helper says `ok`. On any other
computer — and in tests — the speaker is `RecordingSpeaker`, which records what would have been
said and whose `note` says plainly that there is no Windows voice here: a cue is never drawn as
spoken when it was not. Measured on Windows 11 (2026-12-20): the helper is ready in 0.4 to 0.5 s,
takes 78 to 109 MB, and no measurable processor time while it waits.

Nothing here reaches the network: no socket, no address, no download. The settings are one small
file in the app's state root (`spoken-cues.json`, beside `overlay-settings.json`), never inside a
drive, and the feature is off until the driver ticks the box on the run page.
"""

from __future__ import annotations

import base64
import contextlib
import json
import math
import ntpath
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping, NamedTuple, Sequence

from core import target_time

#: Where the driver's choices live: `<the app's own state root>/spoken-cues.json`.
SETTINGS_FILE = "spoken-cues.json"

#: **Off by default**, deliberately: a voice that starts talking on its own is the thing a driver
#: cannot forgive. The three cue switches say which sentences may be spoken; rate and volume are
#: Windows' own `SpeechSynthesizer` values (rate -10..10, volume 0..100).
DEFAULT_SETTINGS: dict[str, object] = {
    "enabled": False,
    "lap": True,
    "target": True,
    "pit": True,
    "rate": 0,
    "volume": 100,
}

#: The cues the page offers: `(key, short label, what it says)`. The keys are the settings' flags.
CUES: tuple[tuple[str, str, str], ...] = (
    ("lap", "lap done", "the lap time and the gap to the comparison lap"),
    ("target", "target", "under or over the target lap time, when one is set"),
    ("pit", "out of the pits", "a note when the car is back on track after the pits"),
)

RATE_MIN, RATE_MAX = -10, 10
VOLUME_MIN, VOLUME_MAX = 0, 100

#: The quiet-moment gate. Measured on the real native drives (Monza 28 laps, Nordschleife 1603
#: 7 timed laps, 12 Dec native): these three leave 58 % of a Monza lap and 44 % of a Nordschleife
#: lap quiet, and every timed lap has a quiet tick within a second of the line.
QUIET_BRAKE = 0.15
QUIET_STEERING = 0.25
QUIET_LAT_G = 0.80
LAT_G_WINDOW_S = 0.5

#: Heavy braking or turning: a sentence that is being read is cut off there. Above the gate it started
#: through, so a touch of the pedal does not chop it.
LOUD_BRAKE = 0.30
LOUD_STEERING = 0.40
LOUD_LAT_G = 1.20

#: What is nearly said is finished: the voice is cut off when the braking or turning has lasted this long.
LOUD_FOR_S = 1.0

#: No sentence lasts this long (the longest measured 25 s at the slowest rate): a helper that is still
#: at it has hung, and is started afresh.
STUCK_AFTER_S = 45.0

#: A cue waits this long for a quiet moment, and a recorded lap older than this is not spoken at
#: all: both are "late is dropped, never queued".
MAX_WAIT_S = 4.0
LATE_AFTER_S = 3.0

#: How often the engine looks at the recorder's state, in seconds (four times a second: a brake
#: pedal that goes down between two ticks is seen within 250 ms). One enabled tick measured 101 µs
#: median / 163 µs p95 on Windows 11, so four ticks a second are about 0.04 % of one core.
TICK_S = 0.25

#: The sentence a page shows when the settings file exists but could not be used.
UNREADABLE = "the spoken cue settings file could not be read; the defaults are used (spoken cues are off)"

#: The one sentence the no-voice speaker prints: a cue that was not spoken is said so, not hidden.
NO_VOICE = ("this computer has no Windows voice (System.Speech), so a cue is worked out and "
            "recorded here but not spoken")

#: The PowerShell helper: Windows' own speech, offline, one sentence per input line. The line is
#: `rate<TAB>volume<TAB>text`, or `stop`; the module's text names the answers. The lines are read beside
#: the speaking, so `stop` and the end of the pipe (the app is gone) both silence it at once. No file,
#: no network, no account — `System.Speech.Synthesis.SpeechSynthesizer` is part of Windows.
POWERSHELL_SCRIPT = """$ErrorActionPreference = 'Stop'
function Say-Back($text) { [Console]::Out.WriteLine($text); [Console]::Out.Flush() }
try {
    Add-Type -AssemblyName System.Speech
    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
    if ($synth.Voice.Culture.TwoLetterISOLanguageName -ne 'en') {
        $english = $synth.GetInstalledVoices() | Where-Object {
            $_.Enabled -and $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq 'en' } |
            Select-Object -First 1
        if ($english) { $synth.SelectVoice($english.VoiceInfo.Name) }
        else { Say-Back 'note no English voice is installed in Windows, so another one reads the English sentences' }
    }
    $reader = New-Object System.IO.StreamReader([Console]::OpenStandardInput())
} catch {
    Say-Back ('error ' + ($_.Exception.Message -replace '\\s+', ' '))
    exit 1
}
Say-Back 'ready'
$prompt = $null
$cut = $false
$read = $reader.ReadLineAsync()
while ($true) {
    if ($null -eq $prompt) { $null = $read.Wait() } else { $null = $read.Wait(40) }
    if ($read.IsCompleted) {
        $line = $read.Result
        if ($null -eq $line) { $synth.SpeakAsyncCancelAll(); break }
        if ($line -eq 'stop') {
            if ($null -ne $prompt) { $cut = $true; $synth.SpeakAsyncCancelAll() }
        } elseif ($line.Length -gt 0) {
            $parts = $line -split "`t", 3
            try {
                if ($parts.Length -lt 3) { throw 'bad line' }
                $synth.Rate = [int]$parts[0]
                $synth.Volume = [int]$parts[1]
                $cut = $false
                $prompt = $synth.SpeakAsync($parts[2])
            } catch {
                Say-Back ('error ' + ($_.Exception.Message -replace '\\s+', ' '))
            }
        }
        $read = $reader.ReadLineAsync()
    }
    if ($null -ne $prompt -and $prompt.IsCompleted) {
        $prompt = $null
        if ($cut) { Say-Back 'cut' } else { Say-Back 'ok' }
    }
}
$synth.Dispose()
"""

#: How long the helper waits before a failed start is tried again.
RETRY_VOICE_S = 60.0

#: How many finished utterances and drops `status()` keeps for the page and a report.
KEEP_EVENTS = 20


# --------------------------------------------------------------------------------- the driver's choice
def _as_flag(value: Any, default: bool) -> bool:
    """A checkbox, a query string or a JSON value as a flag. Absent takes `default`."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _whole(value: Any, low: int, high: int, what: str) -> int:
    """A whole number in `low..high`, or `ValueError` with a sentence naming the range."""
    if isinstance(value, bool):
        raise ValueError(f"the {what} must be a whole number from {low} to {high}")
    if isinstance(value, str):
        text = value.strip()
        try:
            number = int(text)
        except ValueError:
            raise ValueError(f"the {what} must be a whole number from {low} to {high}") from None
    elif isinstance(value, float) and math.isfinite(value) and value == int(value):
        number = int(value)
    elif isinstance(value, int):
        number = value
    else:
        raise ValueError(f"the {what} must be a whole number from {low} to {high}")
    if number < low or number > high:
        raise ValueError(f"the {what} must be a whole number from {low} to {high}")
    return number


def clean_settings(payload: object) -> tuple[dict[str, object], list[str]]:
    """`(settings, problems)`: what a stored or posted table may state, and what was left out.

    Defaults fill anything absent; a value this build cannot use is named in `problems` and the
    default stands for it, so one bad hand edit cannot stop a page or the cue thread.
    """
    if not isinstance(payload, Mapping):
        return dict(DEFAULT_SETTINGS), ["the spoken cue settings must be a table of values"]
    problems: list[str] = []
    clean: dict[str, object] = {}
    for key in ("enabled", "lap", "target", "pit"):
        clean[key] = _as_flag(payload.get(key, DEFAULT_SETTINGS[key]), bool(DEFAULT_SETTINGS[key]))
    for key, low, high, what in (("rate", RATE_MIN, RATE_MAX, "voice rate"),
                                 ("volume", VOLUME_MIN, VOLUME_MAX, "volume")):
        raw = payload.get(key, DEFAULT_SETTINGS[key])
        try:
            clean[key] = _whole(raw, low, high, what)
        except ValueError as exc:
            problems.append(str(exc))
            clean[key] = DEFAULT_SETTINGS[key]
    return clean, problems


def settings_path() -> Path:
    """Where the driver's choices live: `<the app's own state root>/spoken-cues.json`."""
    from core import state

    return Path(state.state_root()) / SETTINGS_FILE


#: The last file read and what it said — a tick four times a second is one `stat`, not one parse.
_SETTINGS_CACHE: tuple[tuple, dict[str, object], str] | None = None
_SETTINGS_LOCK = threading.Lock()


def read_with_problem(path: str | Path | None = None) -> tuple[dict[str, object], str]:
    """`(settings, problem)`: the driver's choices and a sentence when the file could not be used.

    Never raises: the cue thread calls this four times a second, and a settings file is not a
    reason to stop deciding cues. A missing file is the defaults (cues off) and no problem. A file
    that exists and cannot be parsed, or holds a value this build cannot use, is reported in
    `problem` so the page can say so instead of pretending the driver never ticked anything.
    """
    global _SETTINGS_CACHE
    target = Path(path) if path is not None else settings_path()
    try:
        stat = target.stat()
        stamp = (str(target), int(stat.st_size), int(stat.st_mtime_ns), int(getattr(stat, "st_ino", 0)))
    except FileNotFoundError:
        return dict(DEFAULT_SETTINGS), ""
    except OSError:
        return dict(DEFAULT_SETTINGS), UNREADABLE
    with _SETTINGS_LOCK:
        cached = _SETTINGS_CACHE
    if cached is not None and cached[0] == stamp:
        return dict(cached[1]), cached[2]
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        problem = UNREADABLE
        clean = dict(DEFAULT_SETTINGS)
    else:
        clean, problems = clean_settings(payload)
        if not isinstance(payload, Mapping):
            problem = UNREADABLE
        elif problems:
            problem = "the spoken cue settings file has a value this build cannot use: " + \
                      "; ".join(problems)
        else:
            problem = ""
    with _SETTINGS_LOCK:
        _SETTINGS_CACHE = (stamp, clean, problem)
    return dict(clean), problem


def read_settings(path: str | Path | None = None) -> dict[str, object]:
    """The driver's choices, or the defaults when there is no file or it cannot be used."""
    return read_with_problem(path)[0]


def write_settings(payload: object, path: str | Path | None = None) -> dict[str, object]:
    """Save the driver's choices and answer what was saved. Raises `ValueError` on a bad value.

    A value this build cannot use is refused with a sentence, never quietly replaced: the file on
    disk is the driver's answer and must not disagree with what the page showed. Written beside
    itself and renamed onto the name, so a read that lands mid-write sees the old or the new file.
    """
    if not isinstance(payload, Mapping):
        raise ValueError("the spoken cue settings must be a table of values")
    clean: dict[str, object] = {}
    for key in ("enabled", "lap", "target", "pit"):
        clean[key] = _as_flag(payload.get(key, DEFAULT_SETTINGS[key]), bool(DEFAULT_SETTINGS[key]))
    clean["rate"] = _whole(payload.get("rate", DEFAULT_SETTINGS["rate"]), RATE_MIN, RATE_MAX,
                           "voice rate")
    clean["volume"] = _whole(payload.get("volume", DEFAULT_SETTINGS["volume"]),
                             VOLUME_MIN, VOLUME_MAX, "volume")
    target = Path(path) if path is not None else settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    from core.session import _replace_with_retry

    temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}.tmp")   # two windows may save
    try:
        temporary.write_text(json.dumps(clean, indent=1) + "\n", encoding="utf-8")
        _replace_with_retry(temporary, target, in_place=False)
    finally:
        temporary.unlink(missing_ok=True)
    return clean


# ----------------------------------------------------------------------------------- the sentences
_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
         "fifteen sixteen seventeen eighteen nineteen").split()
_TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()


def _words(number: int) -> str:
    """0 to 99 in words, as a person says them; a bigger number is left to the voice."""
    if number < 20:
        return _ONES[number]
    if number > 99:
        return str(number)
    return _TENS[number // 10] + (f" {_ONES[number % 10]}" if number % 10 else "")


def spoken_time(seconds: float) -> str:
    """A lap time as a driver says it: `seven thirty seven point five`. To the tenth: there is no time.

    From the line to the first hard braking there are about five and a half seconds on the Nordschleife's
    24 h layout, and the voice starts nearly two after the line.
    """
    tenths = round(max(0.0, float(seconds)) * 10.0)
    minutes, rest = divmod(tenths, 600)
    whole, tenth = divmod(rest, 10)
    if not minutes:
        return f"{_words(whole)} point {_words(tenth)}"
    if not whole:
        return f"{_words(minutes)} minute{'s' if minutes != 1 else ''} point {_words(tenth)}"
    return f"{_words(minutes)} {'oh ' if whole < 10 else ''}{_words(whole)} point {_words(tenth)}"


def spoken_gap(seconds: float) -> str:
    """A gap in as few words: `point four`, `five point zero`; "" when it rounds to nothing."""
    tenths = round(abs(float(seconds)) * 10.0)
    if not tenths:
        return ""
    if tenths >= 600:
        return spoken_time(tenths / 10.0)
    whole, tenth = divmod(tenths, 10)
    return f"{_words(whole)} point {_words(tenth)}" if whole else f"point {_words(tenth)}"


def _comparison_clause(last: Mapping[str, Any], reference: Mapping[str, Any], *,
                       timed: int, before: float | None) -> tuple[str, bool]:
    """`(the gap, is it a new best?)` for the finished lap, against the lap the overlay compares with.

    `before` is the reference's time from before this lap was finished. Afterwards the reference can
    be this very lap (a new best, or "the previous valid lap"), and the gap to itself says nothing.
    """
    kind = str(reference.get("kind") or "")
    if kind not in ("drive_best", "previous_valid", "all_time_pb", "friend_lap"):
        return "", False
    itself = last.get("lap") == reference.get("lap")
    if itself and timed == 1 and kind in ("drive_best", "previous_valid"):
        return "first timed lap", True
    if itself and before is None:
        # nobody knows any more what the comparison was before this lap
        return ("new best", True) if kind == "drive_best" else ("", False)
    try:
        delta = (float(last["time_s"]) - float(before) if before is not None
                 else float(last["delta_s"]))
    except (KeyError, TypeError, ValueError):
        return "", False
    gap = spoken_gap(delta)
    if kind in ("drive_best", "all_time_pb") and delta < 0:
        best = "new best" if kind == "drive_best" else "best ever"
        return (f"{best} by {gap}" if gap else best), True
    if not gap:
        return "the same time", False
    return f"{gap} {'quicker' if delta < 0 else 'slower'}", False


def _target_clause(target: Mapping[str, Any]) -> str:
    """Whether the finished lap was under or over the target, when a target is set."""
    gap = target.get("last_gap_s")
    if gap is None:
        return ""
    try:
        gap = float(gap)
    except (TypeError, ValueError):
        return ""
    words = spoken_gap(gap)
    if abs(gap) < target_time.ON_TARGET_S or not words:
        return "on target"
    return f"{words} {'under' if gap < 0 else 'over'} target"


def lap_sentence(last: Mapping[str, Any], reference: Mapping[str, Any],
                 target: Mapping[str, Any], *, timed: int = 0, before: float | None = None,
                 want_lap: bool = True, want_target: bool = True) -> str:
    """The one sentence a finished lap speaks, from the overlay's own numbers.

    The time and one thing about it: that it is a new best, or else how it stands to the target the
    driver set, or else the gap. Two gaps in a row would not be finished before the first corner.
    """
    parts: list[str] = []
    aim = _target_clause(target) if want_target else ""
    try:
        time_s = float(last["time_s"]) if want_lap and last.get("lap") is not None else None
    except (KeyError, TypeError, ValueError):
        time_s = None
    if time_s is not None:
        parts.append(spoken_time(time_s))
        gap, best = _comparison_clause(last, reference, timed=timed, before=before)
        if best or not aim:
            parts.append(gap)
            aim = ""
    parts.append(aim)
    return ", ".join(part for part in parts if part)


#: The one pit note: said when the game says the car is back on the track after the pits.
PIT_TEXT = "out of the pits"


# ---------------------------------------------------------------------------------------- speakers
class Spoken(NamedTuple):
    """One sentence handed to a voice: the text and the two voice settings it was given."""

    text: str
    rate: int
    volume: int


class RecordingSpeaker:
    """A speaker with no voice: records what would have been said, and says so in `note`.

    Used on every computer without Windows' own voice (a test, another system) so the engine,
    the page and the tests can see the exact sentence without a sound card or a process.
    """

    def __init__(self, limit: int = KEEP_EVENTS) -> None:
        self.said: list[Spoken] = []
        self.limit = int(limit)
        self.last_error = ""

    @property
    def note(self) -> str:
        return NO_VOICE

    @property
    def ready(self) -> bool:
        return False

    def warm(self) -> bool:
        return False

    def say(self, text: str, *, rate: int = 0, volume: int = 100) -> bool:
        self.said.append(Spoken(str(text), int(rate), int(volume)))
        if len(self.said) > self.limit:
            del self.said[:-self.limit]
        return True

    def close(self) -> None:
        return None


def powershell_command() -> list[str]:
    """The `powershell.exe` command line that runs `POWERSHELL_SCRIPT`, encoded as UTF-16LE.

    Named by its full path, so nothing else of that name on the PC is ever started.
    `-EncodedCommand` is not a script file: no execution policy applies to it and no file is
    written on the driver's PC. `-NoProfile -NonInteractive` keeps a profile from running and
    keeps the helper from waiting on a prompt it could never show.
    """
    encoded = base64.b64encode(POWERSHELL_SCRIPT.encode("utf-16-le")).decode("ascii")
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    program = ntpath.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return [program, "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def _ascii(text: str) -> str:
    """One line of printable ASCII: what the helper's pipe and Windows' console codepage share."""
    cleaned = "".join(char if 32 <= ord(char) < 127 else " " for char in str(text))
    return " ".join(cleaned.split())


class WindowsSpeaker:
    """Windows' own voice (`System.Speech`), in one hidden `powershell.exe` helper process.

    The helper is started on `warm()` (the page calls nothing; the engine warms it when the driver
    switches cues on, before the game is driving) and reads one sentence per line from its
    standard input. **One utterance at a time**: while the helper has not answered `ok` for the
    previous sentence, `say` refuses the next one and records why — a cue that would be late is
    dropped, never queued in the pipe. A helper that cannot start or dies is a sentence in `note`
    and `last_error`, never a silent success.
    """

    def __init__(self, *, popen: Callable[..., Any] | None = None,
                 command: Sequence[str] | None = None, clock: Callable[[], float] = time.monotonic
                 ) -> None:
        self._popen = popen if popen is not None else subprocess.Popen
        self._command = list(command) if command is not None else None
        self._clock = clock
        self._child: Any = None
        self._reader: threading.Thread | None = None
        self._lock = threading.Lock()
        self._busy = False
        self._busy_since = 0.0
        self._ready = False
        self._problem = ""
        self._remark = ""
        self._result: tuple[str, str] | None = None
        self._failed_at: float | None = None
        self._closing = False
        self.last_error = ""
        self.spawns = 0
        self.said: list[Spoken] = []

    @property
    def note(self) -> str:
        return self._problem or self._remark

    @property
    def ready(self) -> bool:
        return bool(self._ready and not self._busy)

    @property
    def busy(self) -> bool:
        return bool(self._busy)

    def take_result(self) -> tuple[str, str] | None:
        """How the last sentence ended, once: `("ok" | "cut" | "error", why)`; None while it is read."""
        with self._lock:
            if self._busy and self._clock() - self._busy_since > STUCK_AFTER_S:
                why = (f"the Windows voice did not finish within {STUCK_AFTER_S:.0f} s; it is started "
                       "afresh for the next cue")
                self._close_locked()
                self._problem = self.last_error = why
                self._result = ("error", why)
            result, self._result = self._result, None
            return result

    def stop(self) -> None:
        """Cut off the sentence that is being read. The helper answers `cut`."""
        with self._lock:
            if self._busy and self._child is not None:
                with contextlib.suppress(Exception):     # it is gone: the reader says so
                    self._child.stdin.write("stop\n")
                    self._child.stdin.flush()

    def _alive(self) -> bool:
        if self._child is None:
            return False
        try:
            return self._child.poll() is None
        except Exception:
            return False

    def warm(self) -> bool:
        """Start the helper now, so the first cue does not wait for PowerShell to load."""
        with self._lock:
            return self._ensure_locked()

    def _ensure_locked(self) -> bool:
        if self._alive():
            return True
        if self._failed_at is not None and self._clock() - self._failed_at < RETRY_VOICE_S:
            return False
        if self._failed_at is not None:
            # a failed start is tried again only after RETRY_VOICE_S; clear it for this attempt
            self._failed_at = None
        self._child = None
        self._busy = False
        self._ready = False
        self._closing = False
        command = self._command or powershell_command()
        try:
            from core import no_window

            plan = no_window.launch_program(command)
            child = self._popen(
                plan["argv"], env=plan["env"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                bufsize=1, creationflags=plan["creationflags"])
        except Exception as exc:                   # a helper that cannot start is a sentence
            self._problem = f"the Windows voice helper could not start ({type(exc).__name__}: {exc})"
            self.last_error = self._problem
            self._failed_at = self._clock()
            return False
        self._child = child
        self.spawns += 1
        self._problem = ""
        self._reader = threading.Thread(target=self._read, args=(child,),
                                        name="simcoach-voice-reader", daemon=True)
        self._reader.start()
        return True

    def _read(self, child: Any) -> None:
        """Read the helper's answers until its pipe ends; an ending nobody asked for is a problem."""
        trouble = ""
        try:
            stream = getattr(child, "stdout", None)
            for raw in stream if stream is not None else ():
                line = str(raw).strip()
                if child is not self._child:
                    continue                     # an old helper's last words
                if line == "ready":
                    self._ready = True
                    self._problem = self.last_error = ""
                elif line in ("ok", "cut"):
                    self._ready = True
                    self._problem = self.last_error = ""
                    self._end(line, "")
                elif line.startswith("note "):
                    self._remark = line[5:]
                elif line.startswith("error "):
                    trouble = "the Windows voice helper reported: " + line[6:]
                    self._problem = self.last_error = trouble
                    self._end("error", trouble)
        except Exception as exc:                   # a closed pipe is an ending, not a crash
            trouble = f"the Windows voice helper's output could not be read ({type(exc).__name__})"
        if child is not self._child or self._closing:
            return
        self._ready = False
        self._problem = trouble or "the Windows voice helper stopped before it was closed"
        self.last_error = self._problem
        self._failed_at = self._clock()
        self._end("error", self._problem)

    def _end(self, how: str, why: str) -> None:
        if self._busy:
            self._result = (how, why)
        self._busy = False

    def say(self, text: str, *, rate: int = 0, volume: int = 100) -> bool:
        line = _ascii(text)
        if not line:
            self.last_error = "there was nothing to say"
            return False
        with self._lock:
            if not self._ensure_locked():
                return False
            if self._busy:
                self.last_error = "the voice was still speaking"
                return False
            payload = f"{int(rate)}\t{int(volume)}\t{line}\n"
            self._busy, self._busy_since, self._result = True, self._clock(), None
            try:
                stdin = self._child.stdin
                stdin.write(payload)
                stdin.flush()
            except Exception as exc:               # a helper that died is a sentence, and restarted
                self._problem = f"the Windows voice helper stopped ({type(exc).__name__})"
                self.last_error = self._problem
                self._failed_at = self._clock()
                self._close_locked()
                return False
            self.said.append(Spoken(line, int(rate), int(volume)))
            if len(self.said) > KEEP_EVENTS:
                del self.said[:-KEEP_EVENTS]
            return True

    def _close_locked(self) -> None:
        child, self._child = self._child, None
        self._closing = True
        self._busy = False
        self._ready = False
        if child is None:
            return
        try:
            if getattr(child, "stdin", None) is not None:
                child.stdin.close()
        except Exception:
            pass
        try:
            if child.poll() is None:
                child.terminate()
        except Exception:
            pass
        try:
            child.wait(timeout=2.0)
        except Exception:
            try:
                child.kill()
            except Exception:
                pass

    def close(self) -> None:
        with self._lock:
            self._close_locked()


#: What the last press of "Hear the voice now" came to, and when: shown on the page for a short while.
_TRIED: tuple[float, str] | None = None
TRIED_SHOWN_S = 120.0
TRY_TEXT = "seven twenty eight point three, new best by point five"


def try_voice(speaker: Any = None, *, wait_s: float = 40.0) -> str:
    """Say one sentence now with a voice of its own, and answer with what happened, in words."""
    global _TRIED
    settings = read_settings()
    voice = speaker if speaker is not None else default_speaker()
    try:
        if not voice.say(TRY_TEXT, rate=int(settings["rate"]), volume=int(settings["volume"])):
            how, why = "error", str(voice.last_error or voice.note or "it did not start")
        elif not hasattr(voice, "take_result"):
            how, why = "error", str(voice.note)
        else:
            until, result = time.monotonic() + wait_s, None
            while result is None and time.monotonic() < until:
                time.sleep(0.05)
                result = voice.take_result()
            how, why = result or ("error", "it did not finish")
    finally:
        voice.close()
    if how != "ok":
        said = f"The voice did not work: {why}"
    elif int(settings["volume"]) == 0:
        said = "The voice read a sentence, but its volume is set to 0."
    else:
        said = ("The voice has just read a sentence. If you heard nothing, Windows plays its sound somewhere "
                "else: check the sound output in the Windows settings.")
    _TRIED = (time.monotonic(), said)
    return said


def say_on_page(sentence: str) -> str:
    """Keep a sentence for the page, like the outcome of a try."""
    global _TRIED
    _TRIED = (time.monotonic(), sentence)
    return sentence


def last_try() -> str:
    """What the last try came to, while it is fresh; "" otherwise."""
    tried = _TRIED
    return tried[1] if tried is not None and time.monotonic() - tried[0] < TRIED_SHOWN_S else ""


def default_speaker() -> Any:
    """Windows' own voice on Windows; a speaker that records what it would say everywhere else."""
    if sys.platform == "win32" or os.name == "nt":
        return WindowsSpeaker()
    return RecordingSpeaker()


class VoiceClaim:
    """Which of the driver's windows speaks: a lock in `<state root>/.cache/voice`.

    The window that reads the game itself (`first`) holds it while it is connected. The other one only
    looks whether somebody does. A window that closes or crashes lets go: the system holds the lock.
    """

    def __init__(self, first: Callable[[], bool] | None = None) -> None:
        self._first = first or (lambda: True)
        self._held: Any = None

    def _try(self) -> Any:
        from core import state
        from ingest import lock as folder_lock

        folder = state.cache_directory("voice")
        folder.mkdir(parents=True, exist_ok=True)
        return folder_lock.try_acquire(folder, attempts=1)

    def update(self, connected: bool) -> None:
        """Called every tick: take the claim while connected, let it go when not."""
        if not connected:
            self.release()
        elif self._held is None and self._first():
            with contextlib.suppress(OSError):
                held = self._try()
                self._held = held if held.held else None

    def may_speak(self) -> bool:
        """May this window say something now? A claim that cannot be looked at never silences it."""
        if self._held is not None:
            return True
        try:
            held = self._try()
        except OSError:
            return True
        if not held.held and held.holder is None:
            from ingest import lock as folder_lock

            held = folder_lock.wait_acquire(held.folder, 0.2, refusal_s=0.1)
        if not held.held:
            return held.holder is None           # nobody in there: the folder could not be locked
        if self._first():
            self._held = held
        else:
            held.release()
        return True

    def release(self) -> None:
        held, self._held = self._held, None
        if held is not None:
            held.release()


# ------------------------------------------------------------------------------------------- engine
class Pending(NamedTuple):
    """A cue that is ready but has not found a quiet moment yet."""

    text: str
    ready_at: float
    kind: str


class CueEngine:
    """Decides the cues from the recorder's live state and the overlay feed's snapshot.

    `tick()` is one look: it reads the settings, then (only when they are on) the recorder's state
    and the overlay snapshot, works out whether a cue became ready, and speaks it the moment the
    quiet gate is open. Every input is a callable so a test can drive it with plain dicts and a
    fake clock, and no method here sleeps or starts a thread.
    """

    def __init__(self, read_state: Callable[[], Mapping[str, Any]],
                 read_snapshot: Callable[[], Mapping[str, Any]], *,
                 speaker: Any = None, claim: VoiceClaim | None = None,
                 settings_reader: Callable[[], tuple[dict[str, object], str]] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._read_state = read_state
        self._read_snapshot = read_snapshot
        self._speaker = speaker if speaker is not None else default_speaker()
        self._read_settings = settings_reader or read_with_problem
        self._clock = clock
        self._claim = claim
        self._talking: Pending | None = None       # handed to the voice, not finished yet
        self._cut_why = ""
        self._loud_since: float | None = None
        self.other_window = False
        self.spoken: list[dict[str, Any]] = []
        self.dropped: list[dict[str, Any]] = []
        self.spoken_count = 0
        self.dropped_count = 0
        self.last_text = ""
        self.last_reason = ""
        self.last_error = ""
        self.last_quiet = ""
        self.problem = ""
        self.channels: set[str] = set()
        self._session: str | None = None
        self._baseline = False
        self._seen_last_lap: int | None = None
        self._pits_in_lap = False                  # the lap being driven has been in the pits
        self._pending: Pending | None = None
        self._was_in_pits = False
        self._lat_samples: list[tuple[float, float]] = []
        #: the comparison lap's kind and time, from before the lap being driven is finished
        self._before: tuple[str, float] | None = None
        self._enabled_before = False
        self._warm_tried_at: float | None = None

    # -- small helpers -------------------------------------------------------------------------
    def _settings(self) -> tuple[dict[str, object], str]:
        try:
            settings, problem = self._read_settings()
        except Exception as exc:
            return dict(DEFAULT_SETTINGS), f"the spoken cue settings could not be read ({type(exc).__name__})"
        if not isinstance(settings, Mapping):
            return dict(DEFAULT_SETTINGS), "the spoken cue settings could not be read"
        clean, _ = clean_settings(settings)
        return clean, str(problem or "")

    def _keep(self, events: list[dict[str, Any]], event: dict[str, Any]) -> None:
        events.append(event)
        if len(events) > KEEP_EVENTS:
            del events[:-KEEP_EVENTS]

    def _drop(self, now: float, why: str) -> None:
        pending, self._pending = self._pending, None
        if pending is None:
            return
        self.dropped_count += 1
        self.last_reason = why
        self._keep(self.dropped, {"what": pending.text, "why": why, "at": round(float(now), 3),
                                  "kind": pending.kind})

    def _reset_session(self) -> None:
        self._session = None
        self._baseline = False
        self._seen_last_lap = None
        self._was_in_pits = False
        self._lat_samples.clear()
        self._before = None
        self._pits_in_lap = False
        self._pending = None

    @staticmethod
    def _in_pits(state: Mapping[str, Any]) -> bool:
        """The game's own word on the pits (`in_pit` or the pit block), never a guess."""
        if bool(state.get("in_pit")):
            return True
        pit = state.get("pit")
        if isinstance(pit, Mapping):
            return bool(pit.get("lane")) or bool(pit.get("box"))
        return False

    @staticmethod
    def _number(value: Any) -> float | None:
        if value is None or isinstance(value, bool):
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if math.isfinite(number) else None

    def _note_channels(self, live: Mapping[str, Any]) -> None:
        for name in ("brake", "steering", "lat_g"):
            if self._number(live.get(name)) is not None:
                self.channels.add(name)

    def _note_lat_g(self, live: Mapping[str, Any], now: float) -> None:
        value = self._number(live.get("lat_g"))
        if value is not None:
            self._lat_samples.append((now, value))
        cutoff = now - LAT_G_WINDOW_S
        while self._lat_samples and self._lat_samples[0][0] < cutoff:
            self._lat_samples.pop(0)
        if len(self._lat_samples) > 64:            # a clock that jumped backwards cannot grow it
            del self._lat_samples[:-64]

    def _smoothed_lat_g(self) -> float | None:
        if not self._lat_samples:
            return None
        return sum(value for _at, value in self._lat_samples) / len(self._lat_samples)

    def _quiet_reason(self, live: Mapping[str, Any], most_brake: float = QUIET_BRAKE,
                      most_steering: float = QUIET_STEERING, most_lat_g: float = QUIET_LAT_G) -> str:
        """`""` when it is a quiet moment, else `braking` or `turning` — the gate."""
        brake = self._number(live.get("brake"))
        if brake is not None and brake >= most_brake:
            return "braking"
        steering = self._number(live.get("steering"))
        if steering is not None and abs(steering) >= most_steering:
            return "turning"
        lat = self._smoothed_lat_g()
        if lat is not None and abs(lat) >= most_lat_g:
            return "turning"
        return ""

    def _schedule(self, texts: list[str], now: float, kind: str) -> None:
        """Put the tick's new cue(s) in the one pending slot; an older pending cue is dropped."""
        joined = " ".join(text for text in texts if text).strip()
        if not joined:
            return
        if self._pending is not None:
            self._drop(now, "a newer cue arrived first")
        self._pending = Pending(joined, float(now), kind)

    def _speak(self, now: float, settings: Mapping[str, Any]) -> str:
        pending = self._pending
        if pending is None:
            return ""
        self.other_window = self._claim is not None and not self._claim.may_speak()
        if self.other_window:
            self._drop(now, "the other Sim Coach window speaks the cues")
            return ""
        try:
            ok = bool(self._speaker.say(pending.text, rate=int(settings.get("rate", 0)),
                                        volume=int(settings.get("volume", 100))))
        except Exception as exc:                   # a voice that raises is a sentence, never a crash
            self.last_error = f"the voice failed ({type(exc).__name__}: {exc})"
            ok = False
        if not ok:
            self._drop(now, str(getattr(self._speaker, "last_error", "") or
                                getattr(self._speaker, "note", "") or "the voice could not speak"))
            return ""
        self._pending = None
        if hasattr(self._speaker, "take_result"):
            self._talking = pending                # it counts once the voice says it has read it
        else:
            self._was_spoken(pending, now)
        return pending.text

    def _was_spoken(self, cue: Pending, now: float) -> None:
        self.spoken_count += 1
        self.last_text = cue.text
        self._keep(self.spoken, {"text": cue.text, "at": round(float(now), 3), "kind": cue.kind})

    def _follow_the_voice(self, now: float, live: Mapping[str, Any], why_not: str) -> None:
        """A sentence that is being read: note how it ended, or cut it off when the moment is over."""
        if self._talking is None:
            return
        result = self._speaker.take_result()
        if result is None:
            loud = why_not or self._quiet_reason(live, LOUD_BRAKE, LOUD_STEERING, LOUD_LAT_G)
            self._loud_since = (self._loud_since if self._loud_since is not None else now) if loud else None
            if loud and not self._cut_why and (why_not or now - self._loud_since >= LOUD_FOR_S):
                self._cut_why = loud
                self._speaker.stop()
            return
        how, why = result
        cue, self._talking = self._talking, None
        cut, self._cut_why = self._cut_why, ""
        self._loud_since = None
        if how == "ok":
            self._was_spoken(cue, now)
        else:
            self._record_drop(now, cue.text, f"cut off: {cut}" if how == "cut" else why, cue.kind)

    # -- one look ------------------------------------------------------------------------------
    def tick(self, now: float | None = None) -> list[str]:
        """One step: returns the sentences spoken on this tick (empty most of the time)."""
        moment = self._clock() if now is None else float(now)
        settings, problem = self._settings()
        self.problem = problem
        if not bool(settings.get("enabled")):
            if self._enabled_before:
                self._drop(moment, "cues were switched off")
                self._talking, self._cut_why = None, ""
                self._close_speaker()
                if self._claim is not None:
                    self._claim.release()
            self._enabled_before = False
            self._reset_session()
            return []
        self._enabled_before = True
        try:
            state = self._read_state() or {}
        except Exception as exc:
            self._error(f"the recorder's state could not be read ({type(exc).__name__}: {exc})")
            return []
        if not isinstance(state, Mapping):
            state = {}
        try:
            snapshot = self._read_snapshot() or {}
        except Exception as exc:
            self._error(f"the overlay snapshot could not be read ({type(exc).__name__}: {exc})")
            return []
        self.last_error = ""                       # both could be read: an older failure is over
        if not isinstance(snapshot, Mapping):
            snapshot = {}
        live = state.get("live")
        if not isinstance(live, Mapping):
            live = {}
        self._note_channels(live)
        self._note_lat_g(live, moment)

        recording = bool(state.get("recording"))
        connected = bool(state.get("connected"))
        paused = bool(state.get("paused"))
        in_pit = self._in_pits(state)
        if self._claim is not None:
            self._claim.update(recording or connected)
        self._follow_the_voice(moment, live, "paused" if paused else
                               ("" if recording and connected else "not recording"))
        if recording or connected:
            # start the voice now, while the driver is still in the menus or the pits, so the
            # first lap does not wait for a helper process to load; a second window with no
            # source attached (not connected, not recording) starts nothing
            self._warm_if_needed(moment)
        session = state.get("session_id")
        session_key = str(session) if session else None
        if session_key != self._session:
            self._drop(moment, "the drive changed")
            self._reset_session()
            self._session = session_key

        source = snapshot.get("source") if isinstance(snapshot.get("source"), Mapping) else {}
        if snapshot.get("ready") is False:
            snap_recording = recording
        else:
            snap_recording = bool(source.get("recording", recording))
        finished = state.get("finished") if isinstance(state.get("finished"), Mapping) else {}
        reference = snapshot.get("reference") if isinstance(snapshot.get("reference"), Mapping) else {}
        target = snapshot.get("target") if isinstance(snapshot.get("target"), Mapping) else {}
        last_lap = self._whole(finished.get("n"))
        #: the snapshot is made twice a second: just after a change it is still the old drive's
        theirs = source.get("session_id")
        of_this_drive = not theirs or not session_key or str(theirs) == session_key

        if not recording:
            self._drop(moment, "not recording")
            self._baseline = False
            self._was_in_pits = in_pit
            return []

        new_texts: list[str] = []
        if not self._baseline:
            # the first look at a drive only says where things stand: an old lap is not announced
            self._was_in_pits = self._pits_in_lap = in_pit
            self._baseline = True
            self._seen_last_lap = last_lap
            if of_this_drive:
                self._remember_before(reference)
        else:
            self._pits_in_lap = self._pits_in_lap or in_pit
            if last_lap is not None and last_lap != self._seen_last_lap:
                text = self._finished_lap(moment, finished, reference if of_this_drive else {}, target,
                                          settings, live, newer=last_lap > (self._seen_last_lap or 0),
                                          why=self._not_now_reason(
                                              recording=recording, connected=connected, paused=paused,
                                              in_pit=in_pit, snap_recording=True))
                if text is not None:             # None: the recorder is still judging this lap
                    self._seen_last_lap = last_lap
                    self._pits_in_lap = in_pit
                    if text:
                        new_texts.append(text)
            if (self._was_in_pits and not in_pit and recording and connected and not paused
                    and bool(settings.get("pit")) and snap_recording):
                new_texts.append(PIT_TEXT)
            self._was_in_pits = in_pit
            if of_this_drive and last_lap == self._seen_last_lap:      # else the reference may be the new lap
                self._remember_before(reference)

        if new_texts:
            kind = "pit" if new_texts == [PIT_TEXT] else ("lap" if len(new_texts) == 1 else "mixed")
            self._schedule(new_texts, moment, kind)

        spoken_now: list[str] = []
        if self._pending is not None:
            why = self._not_now_reason(recording=recording, connected=connected, paused=paused,
                                       in_pit=in_pit, snap_recording=snap_recording)
            if why:
                self._drop(moment, why)
            else:
                quiet = self._quiet_reason(live)
                self.last_quiet = quiet
                if not quiet:
                    said = self._speak(moment, settings)
                    if said:
                        spoken_now.append(said)
                elif moment - self._pending.ready_at > MAX_WAIT_S:
                    self._drop(moment, f"no quiet moment within {MAX_WAIT_S:g} s ({quiet})")
        return spoken_now

    # -- helpers for tick ----------------------------------------------------------------------
    @staticmethod
    def _whole(value: Any) -> int | None:
        if isinstance(value, bool) or value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _not_now_reason(*, recording: bool, connected: bool, paused: bool, in_pit: bool,
                        snap_recording: bool) -> str:
        if not recording or not snap_recording:
            return "not recording"
        if not connected:
            return "the game is not connected"
        if paused:
            return "paused"
        if in_pit:
            return "in the pits"
        return ""

    def _record_drop(self, now: float, what: str, why: str, kind: str) -> None:
        self.dropped_count += 1
        self.last_reason = why
        self._keep(self.dropped, {"what": what, "why": why, "at": round(float(now), 3),
                                  "kind": kind})

    def _finished_lap(self, now: float, finished: Mapping[str, Any], reference: Mapping[str, Any],
                      target: Mapping[str, Any], settings: Mapping[str, Any], live: Mapping[str, Any], *,
                      newer: bool, why: str) -> str | None:
        """The sentence for the lap that was just finished; "" for none, None to look again.

        The recorder says the time at once and judges the whole lap a little later. A lap that the game
        calls valid and that never saw the pits is not waited for; any other one is.
        """
        if not newer:
            return ""
        counts = finished.get("type") == "timed" and bool(finished.get("valid"))
        if not finished.get("settled") and (not counts or self._pits_in_lap):
            return None
        number, time_s = self._whole(finished.get("n")), self._number(finished.get("time_s"))
        if not counts or time_s is None:
            if bool(settings.get("lap")):
                reason = str(finished.get("reason") or "").replace("_", " ")
                self._record_drop(now, f"lap {number}", f"lap {number} has no time to say: it was not valid, "
                                  f"or not a whole timed lap{f' ({reason})' if reason else ''}", "lap")
            return ""
        lap_clock = self._number(live.get("lap_time_s"))
        # on the road from the finish back to the start there is all the time in the world
        if not why and not live.get("link") and lap_clock is not None and lap_clock > LATE_AFTER_S:
            why = f"the lap result arrived {lap_clock:.1f} s after the line (late)"
        if why:
            self._record_drop(now, f"lap {number}", why, "lap")
            return ""
        kind = str(reference.get("kind") or (self._before[0] if self._before else "") or "drive_best")
        if kind == "drive_best":
            before = self._number(finished.get("best_s"))
        elif kind == "previous_valid":
            before = self._number(finished.get("previous_s"))
        else:
            before = self._before[1] if self._before and self._before[0] == kind else None
        aim = self._number(target.get("time_s"))
        return lap_sentence(
            {"lap": number, "time_s": time_s}, {"kind": kind, "lap": number if before is None else None},
            {} if aim is None else {"last_gap_s": time_s - aim},
            timed=1 if self._number(finished.get("best_s")) is None else 2, before=before,
            want_lap=bool(settings.get("lap")), want_target=bool(settings.get("target")))

    def _remember_before(self, reference: Mapping[str, Any]) -> None:
        """The comparison lap's time as it stands now, for the lap that is finished next."""
        kind, time_s = str(reference.get("kind") or ""), self._number(reference.get("time_s"))
        if kind and time_s is not None:
            self._before = (kind, time_s)

    def _warm_if_needed(self, moment: float) -> None:
        if self._warm_tried_at is not None and moment - self._warm_tried_at < RETRY_VOICE_S:
            return
        self._warm_tried_at = moment
        try:
            self._speaker.warm()
        except Exception as exc:
            self.last_error = f"the voice could not start ({type(exc).__name__}: {exc})"

    def _close_speaker(self) -> None:
        try:
            self._speaker.close()
        except Exception:
            pass
        self._warm_tried_at = None

    def _error(self, sentence: str) -> None:
        self.last_error = sentence

    # -- what the page and a report read -------------------------------------------------------
    def status(self) -> dict[str, Any]:
        """What the engine is doing in plain values: the voice, the last cue, and every drop."""
        try:
            note = str(getattr(self._speaker, "note", "") or "")
        except Exception:
            note = ""
        return {
            "voice": note,
            "voice_ready": bool(getattr(self._speaker, "ready", False)),
            "spoken": self.spoken_count,
            "dropped": self.dropped_count,
            "last_text": self.last_text,
            "last_reason": self.last_reason,
            "last_error": self.last_error or str(getattr(self._speaker, "last_error", "") or ""),
            "problem": self.problem,
            "other_window": self.other_window,
            "quiet": self.last_quiet,
            "channels": sorted(self.channels),
            "pending": None if self._pending is None else self._pending.text,
            "recent_spoken": list(self.spoken),
            "recent_dropped": list(self.dropped),
        }

    def close(self) -> None:
        """Let the voice go: called when the service stops."""
        self._pending = None
        self._close_speaker()
        if self._claim is not None:
            self._claim.release()


# ------------------------------------------------------------------------------------ the thread
class CueService:
    """The one background thread that ticks `CueEngine`; it never runs in the recording window."""

    def __init__(self, read_state: Callable[[], Mapping[str, Any]],
                 read_snapshot: Callable[[], Mapping[str, Any]], *,
                 speaker: Any = None, tick_s: float = TICK_S, claim: VoiceClaim | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.engine = CueEngine(read_state, read_snapshot, speaker=speaker, clock=clock, claim=claim)
        self.tick_s = float(tick_s)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.ticks = 0
        self.last_tick_ms: float | None = None
        self.last_exception = ""

    def run_once(self) -> list[str]:
        started = time.perf_counter()
        try:
            spoken = self.engine.tick()
            self.last_exception = ""
        except Exception as exc:                   # a thread that dies is a sentence, not silence
            self.last_exception = f"{type(exc).__name__}: {exc}"
            spoken = []
        finally:
            self.ticks += 1
            self.last_tick_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return spoken

    def _loop(self) -> None:
        while not self._stop.is_set():
            started = time.perf_counter()
            self.run_once()
            spent = time.perf_counter() - started
            self._stop.wait(max(0.0, self.tick_s - spent))

    def start(self) -> "CueService":
        if self._thread is not None and self._thread.is_alive():
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="simcoach-cues", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        try:
            self.engine.close()
        except Exception:
            pass


_SERVICE: CueService | None = None
_SERVICE_LOCK = threading.Lock()


def current() -> CueService | None:
    return _SERVICE


def start(read_state: Callable[[], Mapping[str, Any]],
          read_snapshot: Callable[[], Mapping[str, Any]], *,
          speaker: Any = None, tick_s: float = TICK_S,
          first: Callable[[], bool] | None = None) -> CueService:
    """Start the one cue thread (called once, from the app's own start-up).

    `first` says whether this window reads the game itself; of two windows that one speaks.
    """
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is not None:
            return _SERVICE
        _SERVICE = CueService(read_state, read_snapshot, speaker=speaker, tick_s=tick_s,
                              claim=VoiceClaim(first)).start()
        return _SERVICE


def stop() -> None:
    global _SERVICE
    with _SERVICE_LOCK:
        service, _SERVICE = _SERVICE, None
    if service is not None:
        service.stop()


def status() -> dict[str, Any]:
    """The engine's status, or what this computer can say before the engine has started."""
    service = _SERVICE
    if service is not None:
        answer = service.engine.status()
        answer["ticks"] = service.ticks
        answer["last_tick_ms"] = service.last_tick_ms
        answer["last_exception"] = service.last_exception
        return answer
    speaker = default_speaker()
    return {"voice": str(getattr(speaker, "note", "") or ""), "voice_ready": False,
            "spoken": 0, "dropped": 0, "last_text": "", "last_reason": "", "last_error": "",
            "problem": "", "other_window": False, "quiet": "", "channels": [], "pending": None,
            "recent_spoken": [], "recent_dropped": [], "ticks": 0, "last_tick_ms": None,
            "last_exception": ""}
