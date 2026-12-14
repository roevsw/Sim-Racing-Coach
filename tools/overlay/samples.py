"""Three states of the world, as an overlay sees them, and what every name means.

**Why this file exists.** A formula is only wrong in the state where its value is not there, and that
state is the one nobody looks at on the rig: the overlay is drawn while the car is on the track, and the
minute between the game closing and Sim Coach noticing is not photographed. `v0.4.0`'s two defects were
both in that state. So the tests evaluate every formula twice at least — once with the value present,
once with it absent — and this file is what "present" and "absent" are, for every name the plugin
publishes.

**What the plugin publishes, and why the kinds matter.** `simhub/SimCoachOverlay.cs` attaches forty-odd
values with `Attach(name, value)`, and `simhub/OverlaySnapshot.cs` decides what an absent value looks
like before it is attached:

* a **number** or a **flag** is `null` when the value is not known (`OverlaySnapshot.Number`, `.Flag`)
  — the overlay tests it with `!isnull([X])`;
* a **word** is never null: `OverlayText.Word` turns an absent one into the string `"unknown"`
  — the overlay tests it with `isnull([X], 'unknown') != 'unknown'`.

That is the whole difference between the two yes/no forms, and getting it the wrong way round is
exactly how an element shows the word "unknown" over the track. `tests/test_overlay_expressions.py`
checks this table against the C# itself, so a name that is added on one side and not the other is a
failure rather than a quiet gap.

**The sample data is made up, and says so.** The corner name, the delta and the distances below are a
plausible Nordschleife lap, not a recorded one: what the tests need from them is their *shape* — a
positive distance, a direction word, a delta with a sign — and a recorded lap would make the tests
slower without making them stricter. Every number is an arbitrary value of the right type.
"""

from __future__ import annotations

from typing import Any

#: Every name `SimCoachOverlay.AttachProperties()` attaches, and what kind of value it is. The test
#: compares this with the C# and with the names the shipped `.djson` files read.
PROPERTY_KINDS: dict[str, str] = {
    "State": "word",
    "IsLive": "flag",
    "IsBehind": "flag",
    "Sentence": "word",
    "AgeSeconds": "number",
    "AgeText": "word",
    "CoachAgeS": "number",
    "CoachAgeText": "word",
    "Schema": "word",
    "KeysMissing": "word",
    "Note": "word",
    "Recording": "flag",
    "TrackLengthM": "number",
    "Lap": "number",
    "DeltaBest": "number",
    "DeltaBestText": "word",
    "ReferenceLabel": "word",
    "ReferenceLap": "number",
    "ReferenceTimeText": "word",
    "HasCorner": "flag",
    "CornerName": "word",
    "CornerDirection": "word",
    "CornerPhase": "word",
    "CornerToEntryM": "number",
    "CornerToExitM": "number",
    "CornerEntryKmh": "number",
    "CornerSlowestKmh": "number",
    "CornerGear": "number",
    "BrakeInM": "number",
    "CornerNote": "word",
    "GearClean": "number",
    "RawGear": "number",
    "Neutral": "flag",
    "NeutralS": "number",
    "BrakeZone": "flag",
    "GearHint": "number",
    "NextCornerName": "word",
    "NextCornerInM": "number",
    "SessionLaps": "number",
    "SessionTimed": "number",
    #: the map's two dots, in the map element's own pixels (core/map_view.py); a pixel is a number and
    #: `ghost_finished` is the only flag among them
    "MapLiveX": "number",
    "MapLiveY": "number",
    "MapGhostX": "number",
    "MapGhostY": "number",
    "MapGhostLap": "number",
    "MapGhostFinished": "flag",
}

#: The strip's speed trace: one pixel row per column per line — `TraceLive1`…`TraceLive18` for the lap
#: being driven and `TraceRef1`…`TraceRef18` for the reference lap. `core/overlay_feed.TRACE_COLUMNS`
#: is the 18; `tests/test_overlay_trace.py` keeps this table, that constant and the dashboard's own
#: eighteen columns in step.
TRACE_COLUMNS = 18
PROPERTY_KINDS.update({f"Trace{word}{index}": "number"
                       for word in ("Live", "Ref") for index in range(1, TRACE_COLUMNS + 1)})

#: The reference lap's speed at the car's metre (the strip's reference line), and the one map overlay's
#: outline slots `MapDot1X`…`MapDot216Y`, which the plugin attaches in a loop of `MapDotSlots`.
MAP_DOT_SLOTS = 216
PROPERTY_KINDS["ReferenceSpeedKmh"] = "number"
PROPERTY_KINDS.update({f"MapDot{index}{axis}": "number"
                       for index in range(1, MAP_DOT_SLOTS + 1) for axis in ("X", "Y")})

#: The values when everything is known: Sim Coach live and recording, the car approaching a left-hand
#: corner with 120.4 m to its entry, 1.234 s ahead of the reference lap.
KNOWN: dict[str, Any] = {
    "State": "live",
    "IsLive": True,
    "IsBehind": False,
    "Sentence": "recording, lap 2",
    "AgeSeconds": 0.1,
    "AgeText": "0.1 s ago",
    "CoachAgeS": 0.05,
    "CoachAgeText": "0.1 s old",
    "Schema": "simcoach.overlay/1",
    "KeysMissing": "",
    "Note": "",
    "Recording": True,
    "TrackLengthM": 25378.0,
    "Lap": 2,
    "DeltaBest": -1.234,
    "DeltaBestText": "-1.23",
    "ReferenceLabel": "best valid lap",
    "ReferenceLap": 1,
    "ReferenceTimeText": "8:12.345",
    "HasCorner": True,
    "CornerName": "Adenauer Forst",
    "CornerDirection": "left",
    "CornerPhase": "approach",
    "CornerToEntryM": 120.4,
    "CornerToExitM": -260.0,
    "CornerEntryKmh": 88.6,
    "CornerSlowestKmh": 71.2,
    "CornerGear": 3,
    "BrakeInM": 45.6,
    "CornerNote": "brake late, turn in",
    "GearClean": 3,
    "RawGear": 3,
    "Neutral": False,
    "NeutralS": 0.0,
    "BrakeZone": True,
    "GearHint": 3,
    "NextCornerName": "Metzgesfeld",
    "NextCornerInM": 311.0,
    "SessionLaps": 3,
    "SessionTimed": 0,
    "MapLiveX": 42.8,
    "MapLiveY": 34.0,
    "MapGhostX": 42.3,
    "MapGhostY": 33.4,
    "MapGhostLap": 1,
    "MapGhostFinished": False,
    #: the strip's trace: a window of 310 m in the strip's own pixels, this lap falling from a
    #: straight into a braking zone and the reference a pixel or two behind it. The last columns
    #: ahead of the car have no value for this lap, which is what Sim Coach sends there.
    "TraceLive1": 5,
    "TraceLive2": 6,
    "TraceLive3": 6,
    "TraceLive4": 7,
    "TraceLive5": 13,
    "TraceLive6": 24,
    "TraceLive7": 28,
    "TraceLive8": 29,
    "TraceLive9": 29,
    "TraceLive10": 26,
    "TraceLive11": 23,
    "TraceLive12": 20,
    "TraceLive13": 18,
    "TraceLive14": 15,
    "TraceLive15": 11,
    "TraceLive16": None,
    "TraceLive17": None,
    "TraceLive18": None,
    "TraceRef1": 4,
    "TraceRef2": 5,
    "TraceRef3": 6,
    "TraceRef4": 7,
    "TraceRef5": 14,
    "TraceRef6": 25,
    "TraceRef7": 28,
    "TraceRef8": 30,
    "TraceRef9": 30,
    "TraceRef10": 27,
    "TraceRef11": 24,
    "TraceRef12": 20,
    "TraceRef13": 18,
    "TraceRef14": 15,
    "TraceRef15": 12,
    "TraceRef16": 10,
    "TraceRef17": 9,
    "TraceRef18": 8,
}

#: The values when Sim Coach is answering and has nothing yet: every number and flag is absent (null),
#: every word is the sentinel the plugin sends instead of a null. `Sentence` is not a value with a
#: sentinel — it is Sim Coach's own sentence, and this is the wording the plugin page uses.

#: The known state on the Nordschleife 24h: 174 of the 216 slots in use, the rest empty.
KNOWN["ReferenceSpeedKmh"] = 241.5
KNOWN.update({f"MapDot{index}X": (round(10 + index * 1.02, 1) if index <= 174 else None)
              for index in range(1, MAP_DOT_SLOTS + 1)})
KNOWN.update({f"MapDot{index}Y": (round(12 + (index % 40) * 4.1, 1) if index <= 174 else None)
              for index in range(1, MAP_DOT_SLOTS + 1)})

UNKNOWN: dict[str, Any] = {
    name: ("unknown" if kind == "word" else None) for name, kind in PROPERTY_KINDS.items()
}
UNKNOWN.update({
    "State": "live",
    "IsLive": True,
    "IsBehind": False,
    "Sentence": "Sim Coach has no value yet for: corner",
    "AgeSeconds": 0.0,
    "AgeText": "0.0 s ago",
    "KeysMissing": "",
    "Note": "",
    "Recording": True,
    "Lap": 2,
})

#: The values when the plugin is not loaded at all: SimHub answers every one of its properties with
#: null, including the flags and the words. This is the state the overlay is in between the game
#: starting and the plugin's first reply.
ABSENT: dict[str, Any] = {name: None for name in PROPERTY_KINDS}

#: SimHub's own game data while the car is on the track. The gear is a string because SimHub shows a
#: word for the gears it does not have a number for — the rig's step 16 is the evidence: with the game
#: closed the overlay shows `0` km/h and `N`, not nothing.
GAME_RUNNING: dict[str, Any] = {
    "DataCorePlugin.GameData.NewData.SpeedKmh": 87.4,
    "DataCorePlugin.GameData.NewData.Gear": "3",
    #: SimHub's own pedals, as percentages: the strip's three bars read these and nothing else
    "DataCorePlugin.GameData.NewData.Throttle": 84.0,
    "DataCorePlugin.GameData.NewData.Brake": 0.0,
    "DataCorePlugin.GameData.NewData.Clutch": 12.0,
    "DataCorePlugin.GameData.NewData.Rpms": 8123.0,
    #: the rev-limit flash reads the ceiling and the clutch pedal; the car is at 8 123 of 12 600 rpm
    "DataCorePlugin.GameData.NewData.MaxRpm": 12600.0,
    "DataCorePlugin.GameData.NewData.Clutch": 0.0,
    #: the plugin library types this one `Double`, not a bool: the flash compares it with `> 0`
    "DataCorePlugin.GameData.NewData.CarSettings_RPMRedLineReached": 0.0,
    "DataCorePlugin.GameData.NewData.CarSettings_RedLineRPM": 8600.0,
    #: the map's LEDs read the car's own shift points; this car's first light is 7 400 rpm and its
    #: second 8 300, so the sample's 8 123 rpm is between them and the dots are turning yellow
    "DataCorePlugin.GameData.NewData.CarSettings_RPMShiftLight1": 7400.0,
    "DataCorePlugin.GameData.NewData.CarSettings_RPMShiftLight2": 8300.0,
    "DataCorePlugin.GameData.NewData.CarSettings_CurrentDisplayedRPMPercent": 64.0,
    "DataCorePlugin.GameData.NewData.PitLimiterOn": False,
    "DataCorePlugin.GameData.NewData.IsInPitLane": False,
    "DataCorePlugin.GameData.NewData.IsInPit": False,
    "DataCorePlugin.GameData.NewData.IsCarInPitLane": False,
    "DataCorePlugin.GameData.NewData.StandingStillInPitLane": False,
}

#: SimHub's own game data with the game closed: the numbers are zero and the gear is the word for
#: neutral, because that is what SimHub reports when nothing is driving. `RIG-STEPS.md` step 16 records
#: it: with the game closed the overlay shows `0` and `N`, not nothing.
GAME_STOPPED: dict[str, Any] = {
    "DataCorePlugin.GameData.NewData.SpeedKmh": 0.0,
    "DataCorePlugin.GameData.NewData.Gear": "N",
    #: a closed game answers every one of its values with zero, the pedals included
    "DataCorePlugin.GameData.NewData.Throttle": 0.0,
    "DataCorePlugin.GameData.NewData.Brake": 0.0,
    "DataCorePlugin.GameData.NewData.Clutch": 0.0,
    "DataCorePlugin.GameData.NewData.Rpms": 0.0,
    "DataCorePlugin.GameData.NewData.MaxRpm": 0.0,
    "DataCorePlugin.GameData.NewData.Clutch": 0.0,
    #: the plugin library types this one `Double`, not a bool: the flash compares it with `> 0`
    "DataCorePlugin.GameData.NewData.CarSettings_RPMRedLineReached": 0.0,
    "DataCorePlugin.GameData.NewData.CarSettings_RedLineRPM": 8600.0,
    "DataCorePlugin.GameData.NewData.CarSettings_RPMShiftLight1": 0.0,
    "DataCorePlugin.GameData.NewData.CarSettings_RPMShiftLight2": 0.0,
    "DataCorePlugin.GameData.NewData.CarSettings_CurrentDisplayedRPMPercent": 0.0,
    "DataCorePlugin.GameData.NewData.PitLimiterOn": False,
    "DataCorePlugin.GameData.NewData.IsInPitLane": False,
    "DataCorePlugin.GameData.NewData.IsInPit": False,
    "DataCorePlugin.GameData.NewData.IsCarInPitLane": False,
    "DataCorePlugin.GameData.NewData.StandingStillInPitLane": False,
}

_PLUGIN_STATES = {"known": KNOWN, "unknown": UNKNOWN, "absent": ABSENT}
_GAME_STATES = {"running": GAME_RUNNING, "stopped": GAME_STOPPED}


def scenario(plugin: str = "known", game: str = "running") -> dict[str, Any]:
    """One state of the world as a formula sees it: `{name inside the brackets: value}`.

    `plugin` is `known`, `unknown` or `absent`; `game` is `running` or `stopped`. Both halves are
    always present and complete, so a formula that reads a name this file does not know is a failure
    (`UnknownProperty`) rather than a null that hides.
    """
    values: dict[str, Any] = {}
    for name, value in _PLUGIN_STATES[plugin].items():
        values[f"SimCoachOverlay.{name}"] = value
    values.update(_GAME_STATES[game])
    return values


#: The three states the command line prints, and the three the test walks by default.
SCENARIOS: dict[str, dict[str, Any]] = {
    "known": scenario("known"),
    "unknown": scenario("unknown"),
    "absent": scenario("absent"),
}
