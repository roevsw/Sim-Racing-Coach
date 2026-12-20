# 14. Helper tools

Sim Coach records and shows your drives without any of the tools in this chapter: nothing here is
needed for a normal evening on the sim. They are four small files in the app folder, beside
`start.bat`. Each one does a single job — three of them on a single drive's folder — and then prints
what it found in a console window.

A **drive** is one recorded folder under `sessions\`: one car, one track, one layout, from the first
frame to the end. A drive's folder is the folder that holds its `session.json`. The tools' own
messages call that folder a "session folder"; it is the same thing, and this chapter quotes those
messages as they are.

## What each tool does

| File | Its one job | What it needs |
|---|---|---|
| `replay.bat` | plays a recorded drive again at 4× and records it as a new drive | a drive's folder |
| `check.bat` | prints what a drive's recorded files prove, line by line | a drive's folder |
| `recover.bat` | rebuilds a drive whose recording was interrupted | a drive's folder |
| `dump.bat` | captures five seconds of the game's own memory into a file | AMS2 running on Windows |

A *lap* is one crossing of the start/finish line (a *link*, the road from a finish to a start elsewhere, is
listed beside the laps and is not one). An *invalid lap* is a lap that is not valid, with
the reason kept with it. Both appear in what `check.bat` prints, so they are worth
knowing before you read its output.

## The Python environment has to exist first

Sim Coach does not run on the Python installed on Windows: it builds its own environment from it, in
`.venv\` inside the app folder, and installs its packages there. `start.bat` builds that folder on its
first run.

All four tools look for `.venv\Scripts\python.exe` before they do anything, and if it is not there
they stop and print this line, unchanged in all four:

```
[Sim Coach] The Python environment is not built yet. Run start.bat once, then try again.
```

Do what it says. Run `start.bat` once and wait for the app's page to open. Then close the app's
window (`Ctrl+C` in the console window, see chapter 04) and run the tool again. The same line appears if
you have deleted or moved `.venv\`.

## Running a tool

There are two ways, and they are the same for the three tools that take a drive's folder
(`dump.bat` needs no folder; see its own section).

**Drag the drive's folder onto the file.** Open the app folder, open `sessions`, and drag one drive's
folder onto, say, `check.bat`. Windows passes that folder to the tool as its one argument; that is
what the tool's own usage line means when it says "drag a session folder onto this file".

**Or type the command.** Open a Command Prompt in the app folder and type the tool's name followed by
the drive's folder, for example:

```
check.bat sessions\<the drive's folder>
```

Each of the four first moves into the app folder, so the path you type is always relative to the
app folder, and it does not matter which folder the Command Prompt was
started in.

The window of `check.bat`, `recover.bat` and `dump.bat` stays open when the tool has finished,
waiting for a key press, so that you can read the text. `replay.bat` is different: when the replay
ends normally it does not wait for a key. Nothing is written to a log file: if you want to keep what a tool
printed, select it in the window and copy it before you close the window.

If you give `replay.bat`, `check.bat` or `recover.bat` no folder at all, it prints two lines saying
how to use it and stops. Otherwise the last line of the tool's own text is one of two things: the
answer (a count, a list, or the word `confirmed`), or a sentence beginning `[Sim Coach]` that says
the tool could not do its job. A tool's exit code is `0` when it did its job and `1` when it could
not; the three folder tools answer `2` when you left the folder out. You do not have to read the
code, because the window's own lines say the same.

## replay.bat — replay a drive

`replay.bat` feeds a recorded drive back into the app as if the game were running, so the pages fill
with laps again. The first line it prints names the folder you gave it:

```
[Sim Coach] replaying <your folder> at 4x - the browser opens; Ctrl+C here stops it.
```

Under that line it starts Sim Coach with the replay as its source, at four times
normal speed, so the console prints the same start lines as any other start (chapter 04), among
them:

```
[Sim Coach] 0.4.10 · contract 1.9
[Sim Coach] source: replay (given on the command line)
[Sim Coach] open http://127.0.0.1:8766/  (Ctrl+C to stop)
```

The address it prints is whatever port it could take; a replay's default port is 8766 rather
than 8765. Your browser opens on that address.

**A replay records a new drive.** The replay is a source like any other: its frames go through the
same recorder, and the recorder always makes a new folder in `sessions\` named with the date and time
it started, then the game, the track and the car. The drive you gave it
is read and not written to. A replay of a drive called `2026-11-29_2121_ams2_monza_formula-hitech-gen1`
leaves a second folder beside it, for example `2026-12-13_0232_ams2_monza_formula-hitech-gen1`.
The new drive has laps like any other drive, and you can open it, graph it and delete it in the usual
ways.

Because a replay takes its own port, it can run beside a normal window: Sim Coach on 8765 and a
replay on 8766 do not fight over an address.

### One limitation you should know first

The replay reads a drive's raw stream, the file `raw.csv.gz`. A drive recorded by this version does
not have one: since version 0.3.24 a drive is stored as one record per lap, `laps\lap_001.colz` and so on,
with no stream at all. `replay.bat` therefore works on
a drive recorded by version 0.3.23 or earlier, and on a drive imported from such a version — as
long as it still has its `raw.csv.gz`. An old drive that has been converted to the new format has
lost its stream, and cannot be replayed either.

On one of your own new drives, the page still opens but no drive is recorded: the page says
`No drive yet in this run. Start AMS2 and drive — recording begins on its own.`
and the line under the title shows `error: bad-session`; the reason behind it says the drive has no
`raw.csv.gz` to replay.

That is not a fault in your drive. To watch one of your new
drives again, use the **Lines** tab's replay, which plays the ticked laps on the track map at 1×, 2×
or 4× — chapter 10.

### Stopping, and when it goes wrong

Stop a replay with `Ctrl+C` in the console window, as its first line says, and close the browser tab.
If the replay stops with an error instead, the tool prints:

```
[Sim Coach] The replay stopped with an error. The text above says why.
```

If you forget the folder, the tool prints this and stops:

```
Usage: drag a session folder onto this file to replay it at 4x
       replay.bat sessions\<session folder>
```

## check.bat — the first-recording check

`check.bat` reads a drive's recorded files and prints what they prove. It needs no game and no
network: everything is computed from the files on disk. Use it when you want to
be sure a drive is complete before you rely on it — after the first drive on a new car or track,
or when a lap time on the page does not match the game's own screen.

Drag a drive's folder onto `check.bat`, or type:

```
check.bat sessions\<drive's folder>
```

### What it prints

A heading, then one line per check, then a closing count. This run is from a small synthetic drive
made to show the format, with seven check lines (`C2` to `C8`) left out; your drive's own numbers and
lap list will differ:

```
Sim Coach first-recording check — 2026-01-01_0000_ams2_manual-ring_f-hit-g1
==============================================================================
F1  CONFIRM no raw.csv.gz: this drive is one record per lap (3 lap(s), 3,735 rows read from them)
C1  CONFIRM game=AMS2 source=synthetic track='Manual Ring' layout='GP' car='F-HIT G1' class='F-HIT' length=1400.0 m hz=30.00 laps=3 best=41.467 s
laps          #1 timed 41.467 s · #2 timed 41.467 s · #3 timed 41.467 s
...
C9  CONFIRM no stall in 3 lap(s); worst clock step 0.03 s; after-work deferred (0 lap(s) owed, 0 run(s))
==============================================================================
10/10 confirmed
```

The heading is `Sim Coach first-recording check — ` followed by the drive's folder name. Each check line starts with its code, then one of three words:

* **`CONFIRM`** — the drive's files hold what they should.
* **`SUSPECT`** — something does not add up; the rest of the line says what.
* **`SKIP`** — this source does not provide what the check needs, so nothing was tested.

### What each line is about

| Code | What it checks |
|---|---|
| `F1` | The rows themselves: how many rows could be read, and from where — `raw.csv.gz` on a drive recorded before version 0.3.24, or the lap records on a newer one. `SUSPECT` means part of the file could not be read. |
| `C1` | Who and what: game, source, track, layout, car, class, track length, sample rate, the lap count and the best lap. Together with the `laps` line under it, which lists every lap's time, this is the line to hold against the game's own screen. |
| `laps` | One extra line, not a check: every lap's number, type and time, and for an invalid lap its reason. |
| `C2` | That turning left and turning right have opposite signs in the steering channel. |
| `C3` | Which of the three position channels is height: the two that move most over a lap are the map's flat axes, the third is up. |
| `C4` | That speed is in km/h — not metres per second, not miles per hour. |
| `C5` | That distance runs from zero to the track length once per lap, without jumping backwards. |
| `C6` | The sign test between three channels at once: sideways force against speed × yaw rate, and forward force against the change of speed. A low or negative correlation, or a size ratio outside 0.3 to 3.0, means a sign or a unit is wrong somewhere. |
| `C7` | Fuel and gear: the fuel level at the start and the end, and the range of gears seen. |
| `C8` | The conditions: dry, damp or wet, the track temperature range, the peak rain and the tyre compound. |
| `C9` | The clock, over whole laps: a stall — the car moving, and the recording losing time — and the worst single step between two rows. |
| `gaps` | Up to twelve clock steps longer than half a second, each with its lap, its distance and what happened there; a tail line counts any beyond the twelve. |

`C6` is the one worth reading even when everything says `CONFIRM`: it needs no judgement from you, and
it catches the expensive kind of mistake — a flipped axis or a wrong unit — on the first drive.

### The pause sentence

A lap that holds a pause gets its own sentence inside `C1`, so that you do not have to work out why
the app's time and the game's own screen disagree:

```
lap 2 (timed) 511.360 s of wall clock = 494.573 s driven + 16.786 s paused
```

The first number is how long the lap took on the clock on the wall; the second is the time the app
counts, because a pause — the game standing still — is not time on track; the third is what was
removed.

### The closing line

The last line counts the checks that ran and names the ones that did not pass:

```
10/10 confirmed
```

When something is wrong it reads `8/10 confirmed; look at C4, C6`, and when a check could not run at
all it adds `; skipped (not provided by this source): C2, C7`. A `SUSPECT` line does not make the tool
report a failure: the check itself ran correctly, and its job was to tell you that one of the numbers
is wrong.

### When it refuses to run

If the folder you gave it is not a drive's folder, you get no check at all. The first line is

```
<your folder> is not a session folder: no session.json in it
```

and the second tells you to drag the folder that holds `session.json` and its rows — `laps\`, or
`raw.csv.gz` on a drive recorded before version 0.3.24.

The usual cause is dragging a folder from inside the drive, such as `laps`. Go up one level and drag
the folder that holds `session.json`. If the folder is a drive but nothing was recorded in it, the
tool prints one line instead: `no rows in raw.csv.gz and none in any lap record`.

In each of these cases, and whenever the tool cannot run at all, the window ends with:

```
[Sim Coach] The check could not run. The text above says why.
```

### What it writes

`check.bat` changes nothing in your laps. One thing can appear while it works: on an old drive whose
laps are still text files (`lap_NNN.csv`) and which has no `raw.csv.gz`, a `lap_NNN.colz` file
beside a text lap the first time that lap is read — that file is the app's own fast copy of the lap,
not a change to the lap. On every other drive it writes nothing at all.

## recover.bat — repair a drive whose recording was interrupted

A drive is being written while you drive. If the recording stops without a normal ending — the console
window closed, the app crashed, the PC lost power — the folder is left as the writer last had it. Sim
Coach repairs such a drive by itself at the next start, and says so in the console:

```
[Sim Coach] repaired an interrupted session: <drive> (<rows> rows, <lap> lap(s))
```

`recover.bat` does the same repair on one folder, by hand, without starting the app. It is the way to
repair a drive you want to look at now, and the way to see the numbers a repair produced.

How the app knows a drive needs repair: a drive being recorded holds a marker file,
`session.inprogress`, and the file is removed as the last act of a normal close. Its presence means
exactly that the close did not run.

### What it prints

When it has finished, it prints one line with the two numbers that matter.
This one is from a three-lap drive:

```
recovered 3735 rows into 3 lap(s)
```

On a drive recorded before version 0.3.24, if the rebuild found fewer laps than the folder had
files for, it removes the files that no longer belong to a lap and names each one:

```
removed the stale <lap file name> (this session has <number> laps, not more)
```

On a drive recorded by this version, the last lap is the one a kill cut short: it has no ending, so
it is rebuilt from the pieces that did reach the disk, and the tool says how much could be lost:

```
<drive>: lap(s) [<lap numbers>] were still being written; each was rebuilt from the blocks that reached the disk and lost at most its last second
```

A block is about one second of driving, or 64 rows, whichever comes first.
So the answer to “what did I lose?” is: at most the last second of the lap that was being written, plus
the rows that never reached the disk at all — and the tool prints how many rows it recovered.

### When it refuses

`recover.bat` stops rather than guess, in these cases:

* Another Sim Coach is using the folder — a window recording it, or a second window. It prints the folder, the
  reason and the refusal:
  `<drive>: Sim Coach pid 4812 since 14:32:05 holds session.lock — refusing to repair a folder another process holds`.
  Close the other window, or end the session on the page (chapter 04), and run it again.
* There is no `session.json` in the folder: `<your folder> has no session.json; nothing to rebuild metadata from`.
* The folder has neither a stream nor a lap: `<your folder> has neither raw.csv.gz nor a lap record to recover from`.
* Windows will not let it replace a file: `<file> was not rewritten: <error>; it is left exactly as it is`. The original file is untouched, and the next attempt can succeed.

If the repair cannot finish at all, the window ends with:

```
[Sim Coach] Recovery could not finish. The text above says why.
```

### What it changes

In the drive's folder it rewrites `session.json` and `channels.json`, rewrites the lap records it
rebuilt, and, on a drive recorded before version 0.3.24, removes lap files the rebuild did not
produce. It
clears the in-progress marker when it finishes, whichever way it was run.
It will not shorten a drive's lap list because a file was damaged: a damaged stream is reported, and
the laps it cannot cover are left as they are.

`session.json` and the stream `raw.csv.gz` are never written over in place: the repair writes a
new file, flushes it to the disk and then renames it over the old one, so a repair that is
interrupted leaves those files exactly as they were. A lap that a kill cut short is different: it
is rewritten in place, from the rows that could be read. So if the drive matters, copy its folder
somewhere else before you repair it. A copy is only bytes; a repair is your only chance at the original.

## dump.bat — capture five seconds of the game's memory

`dump.bat` copies what AMS2 publishes in Windows shared memory into a file, for five seconds. It is
the one tool here that needs the game running, and it is only for the case where a problem starts in
the game's own numbers rather than in the app.

Run it while AMS2 is on track, with no argument, and it writes `shm_dump_ams2.bin` in the app folder. Give it a name if you prefer: `dump.bat my-capture.bin`. It records snapshots of
20,700 bytes each and prints how many it wrote:

```
wrote <count> snapshots x 20700 bytes to shm_dump_ams2.bin
```

This is the file to keep with a problem report: it lets the numbers be looked at without your PC.

What it prints when it cannot capture:

* `this command needs Windows and a running AMS2` — the tool was not run on Windows.
* `$pcars2$ is not published (winerror <number>)` — the game is not running, or has not published
  its memory. Check the game's own setting first: **Shared Memory** set to **Project CARS 2** (chapter 02).

* `the section could not be mapped; is it smaller than 20,700 bytes?` — the
  memory the game published is not the shape the app reads.
* `wrote 0 snapshots x 20700 bytes to <file>` — the file was created but nothing was captured, and the
  tool treats that as a failure.

After any of these the window ends with:

```
[Sim Coach] The capture failed. The text above says why.
```

## What each tool changes on disk

| Tool | What it writes | Does it change your drive? |
|---|---|---|
| `replay.bat` | a new drive's folder in `sessions\` | No. The replay reads the folder you gave it. |
| `check.bat` | nothing in your drive | No. An old text lap may gain its `.colz` file. |
| `recover.bat` | `session.json`, `channels.json`, rebuilt lap records; on an old drive, removes stale lap files | Yes — that is its job. Copy the folder first if it matters. |
| `dump.bat` | one `.bin` file, in the app folder unless you name another path | No |

Chapter 15 describes the folders these files live in and what is safe to move or delete. If a tool
prints something you cannot place, chapter 17 lists the failures and what to do about each.
