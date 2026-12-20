# 05. Recording a drive

Recording starts by itself and needs no settings. This chapter says what the app does while you
are on track: how it decides that a lap has begun and ended, what kind of lap it was, why it
calls one lap invalid and another valid, what it does about a pause, a crash or a restart, why a
lap time can be the game's number rather than the app's own, what reaches the disk and when, and
what is still there after the app is killed. How the drives are listed and opened is in chapters
06 and 07.

## Nothing to set up

Start Sim Coach, then the game, and drive. The app reads the game through its **source** (chapter
03), and the first frame that names the game, the track, the layout and the car and carries the
car's distance round the lap opens a **drive**: a folder in `sessions\` named after the time
(in UTC), the game, the track and the car.

You do not tell Sim Coach which car or which track you are on. It reads them from the game, and
when one of them changes — a different car, track, layout or game — it closes the drive it was
writing and opens a new one on the same frame.
Nothing is lost in the change: the old folder is finished in the background while the new one
starts.

The app records a row for each update it reads from the game — dozens of rows a second while
you drive. On the page, the line under the title says what is happening:

```
recording · lap 3 · 1.24 km · 118 km/h · lap time 0:41.5 · recording 2 min · last crossing timed 41.467 s · AMS2 · Monza · Formula HiTech Gen1
```

 That is: a drive is being recorded; the lap you are on and how
far into it the car is; the speed; the time on the lap clock; how long the drive has been
recording; the last lap the app saw completed, with its type and its time; and the game, track
and car. When a lap finishes the page reloads itself after a moment, so the lap appears without
you doing anything.

## How a lap is cut

The **start/finish line** is not something you mark. The app knows the car's distance round the
lap from the game, and it counts a lap in two ways:

* **the game's own lap counter**, which is the primary signal: when it goes up, the lap that
  has just been driven is over;
* **the distance going back to near zero**, which is the fallback, for a game that does not
  count laps for the app.

Neither signal is believed on its own, because a source can repeat an old frame at exactly the
wrong moment. A crossing is accepted only when the lap it closes has actually been driven: the
car must have covered at least 200 m in it, and at least half of the lap length the drive has
measured so far. A "lap" shorter than one second is never cut out. Together these rules stop a repeated frame at the line from inventing a
0.04 s lap, and they are why the number of laps on the page is one you can trust.

A **restart** is cut in the same place: when the game's lap counter goes back *and* the distance
jumps back by more than 400 m, the car has been put back in the pit box, so the lap ends there.

The length of the track is used for one thing only: to decide whether the **last** lap of a
drive was complete. A lap that ends because the recording stopped, rather than because the car
crossed the line, is not a lap that was driven. A drive that began while the game was paused may
carry no track length at all, and then the app uses the length its own crossings measured.

### When the finish is not the start

On most layouts the finish line is the start line. On **Nordschleife tourist** it is not: a timed lap
ends 19,090 m after the start, and the road back to the start is another 1.7 km. The game closes the lap
at the finish, and the distance begins again at the start, so the app cuts the drive at both. The piece
between them is a **link**. It is listed with its own number, so the next lap's number is two higher,
and it is not a lap: its validity column says `not a lap – from the finish to the start`.

The app sees this from the drive itself: a stretch that begins late round the track with the car already
driving, and that the game does not accept as a lap. It then knows how far a timed lap runs on this
layout, and a lap that reaches the finish counts as a whole lap.

## What kind of lap it was: out, timed, in, link

Every stretch gets one of four types:

| Type | What it means | When the app says so |
|---|---|---|
| **out** | an out-lap: the lap that starts in the pits | the drive began more than 50 m from the line, or the lap contains the pit exit, or the lap follows a restart |
| **timed** | a lap the app times and counts | every lap that is neither an out-lap nor an in-lap |
| **in** | an in-lap: the lap that ends in the pits | the lap contains the pit entry, or the recording stopped before the line, or the car was put back in the pits before the line |
| **link** | not a lap: the road from the finish to the start | the layout's finish is not its start, and the car drove from one to the other |

The type is printed in the lap's own row, in the **type** column, as `out`, `timed`, `in` or `link`. A type is not a verdict: an out-lap the game accepted is still a
**valid** lap, and the page says why it is not a timed lap in a sentence of its own — `an
out-lap: it includes the pit lane`, or for an in-lap `an in-lap or a lap the recording stopped
inside`.

A lap you leave by going back to the pits from the menu, part-way round, is an in-lap as soon as
it is written, even when the car was still rolling and the game still called the lap valid: it never
reached the line, so it is not timed. The second screen never shows it as your last or best lap, and
the run page's "last crossing" names it `in`.

## Whether the lap counts: validity and reasons

A lap is **valid** when the game says it is. That is the game's own flag, read from the car's
shared memory or from the SimHub bridge; Sim Coach does not decide on its own that a lap you
drove was bad.

The app adds a reason, and there is one word for each reason. These are the app's own
sentences, and they are what the validity column prints when a lap is not valid:

| The page says | What happened |
|---|---|
| `invalid – crashed (inferred)` | the car stopped hard inside the lap and the app believes it hit something |
| `invalid – crashed, restarted` | the same, and the game then reset the car to the pit box inside that lap |
| `invalid – restart` | the game reset the car to the pit box inside the lap |
| `invalid – warm-up / out-lap` | the lap is the warm-up out-lap, or the drive began away from the line |
| `invalid – pit entry` | the lap ends in the pit lane |
| `invalid – pit exit` | the lap leaves the pit lane |
| `invalid – track limits` | the game invalidated the lap where two or more wheels were off the road |
| `invalid – the game invalidated this lap` | the game invalidated it and nothing recorded explains why |
| `invalid – paused (the recording stood still for 171 s)` | the recorded clock jumped inside the lap: the game sat in a menu or a stall. The number is that lap's own |

Three things about that table are worth knowing.

* **"(inferred)" is honest.** The app has no crash flag to read, so it works the crash out from
  the car's own numbers — the car coming to rest, a sudden loss of speed, a hard sideways jolt or
  a spin (a yaw rate above 60° a second), or a damage channel stepping. The word
  tells you the app's opinion is not the game's verdict.
* **A crash the game accepted does not invalidate the lap.** When the game says the lap was
  valid and the app believes the car hit something, the lap stays valid and the sentence beside
  it reads `hit something, lap still valid`. The app does not overrule
  the game about your own lap.
* **Two things the app does decide.** A lap that a restart happened inside is not a lap at all,
  and a lap during which the recording stood still for two minutes or more is not a lap time —
  both are marked invalid by Sim Coach itself.

If the app has no reason to give — an invalid lap with nothing recorded that explains it — it
says exactly that, `invalid`, rather than inventing one.

A drive recorded only through SimHub can honestly say less: SimHub passes on the game's flag
where the game has one, and leaves it at its default where it does not. A lap nothing states a
verdict about is not called valid and not called invalid; its validity column says `validity
not known`.

Every lap is listed, whatever its verdict. Only a whole, valid **timed lap** is used as a best
lap or in a comparison, and as the reference lap whenever the drive has one; the others keep their place in the list and
their reason, and are shown greyed where the page is about pace: the Session tab's own note says
`grey rows are not pace — invalid, out, in or cut`.

## Pauses are cut out of the lap time

While the game is paused, the app writes no rows at all. Going back to the pits from the menu counts as
a pause too, for as long as you stay there; a pit stop you drive yourself is recorded. A pause is
therefore a jump in the recorded clock with nothing in it, and the app has to decide which
jumps were pauses and which were real driving it did not see. It does that from the rows on
either side:

* a jump shorter than 0.25 s is not a pause;
* if the source counted paused frames in that jump, the whole jump is a pause;
* if the game's own state in the next row says paused, the whole jump is a pause;
* otherwise, the distance the car covered in the jump is compared with the distance its own
  speed says it should have covered; less than 35 % of that is a pause;
* a car standing still at one end of the jump proves nothing, and a jump that goes backwards is
  not a pause.

The pause's seconds are subtracted from the lap time, so a lap time is time spent driving, not
time spent sitting in a menu. A pause of a few seconds is ordinary: its seconds are cut out and
the lap time is not affected. A standstill of two minutes or more is different: the lap is then an invalid lap, and the page
says how long it stood still — `invalid – paused (the recording stood still for 171 s)`.

## A crash, and a restart

A crash does not stop anything, and there is nothing to do. The lap you crashed on stays
in the list with its reason, and the next lap is recorded as usual. If you go back to the pit
box and the game resets your car there, that reset is a **restart**: the lap in which it happened
is closed where it happened, and the lap after it is recorded as the warm-up out-lap.

The restart is recognised by three measurements together, which is what keeps a pause or a slow
corner from being taken for one: a gap in the recorded clock of at least
2 s; the car standing still (under 2 km/h) at both ends of that gap; and the car's distance
jumping *backwards* by more than half the lap seen so far — which a car crossing the line does
not do, because it drives forwards through it. The game's own lap counter is not needed for
this: it can stay where it was across a real restart, so it only confirms what the other three
say. A crash that ends in a restart is named as both, because both are true and both matter:
`invalid – crashed, restarted`.

## The game's own lap time, and the app's

Two numbers can exist for a lap you finish:

* **the game's time** — the lap time the game itself reports;
* **the app's time** — Sim Coach's own measurement, from the clock at the two crossings minus
  the pauses.

The app records the game's time beside the lap it belongs to. A change in the game's number
counts for a lap only when it arrives within 3 s of the app cutting that lap's end. Then:

* if the game's time and the app's own agree to within **0.5 s**, the **game's time is the lap's
  time** on every page, and the app's own measurement is kept beside it as `app_time_s`;
* if they differ by more than 0.5 s, the app's own measurement stays the lap's time and the lap
  is named in the drive's own `session.json`, under `recorder_stats` → `game_lap_times`, in a
  list called `kept_apart`.

The Report says which laps are which, in one line near the top of the page, under the drive's
title, so the two kinds of number are never mixed unseen. The line is there only when at least
one lap of the drive has the game's time:

```
Lap times — lap 2: the game’s own time; lap 3: the app’s measurement (the game said lap 3 41.500 s); lap 4: the app’s measurement (the game gave none).
```

The two numbers are usually a few hundredths of a second apart. The 0.5 s limit exists for the
cases where they are not:
a wrong tie, or a pause the game and the app counted differently. If a lap time you see differs
from the one on the game's own screen by more than that, the page's line names that lap and
gives the game's number beside it.

## What is written, and when

Everything is inside the drive's own folder in `sessions\`. The app writes it in this order:

| When | What |
|---|---|
| the first frame of the drive | the folder, `session.json`, `channels.json`, and the marker file `session.inprogress` |
| every second of driving, or every 64 rows | one block of rows appended to the current lap's file, `laps\lap_NNN.colz` |
| at every start/finish crossing | that lap's file closed and completed, the lap classified, `session.json` rewritten |
| every 15 s of driving | the drive's counters refreshed in `session.json` |
| the close (End session, Ctrl+C, the game going away) | the last, partial lap; the final `session.json`; `session.inprogress` removed |

`session.json` is the drive's own file: the game, track, car and layout, the date, the laps with
their type, time, validity and reason, and the recorder's own counters. `channels.json` records which channels the source really published, so
a missing channel is written as missing rather than as a zero.

Two consequences a reader can notice:

* **A drive is listed as soon as it starts.** The folder exists before the first row does, so
  History can show a drive that is still being recorded (chapter 06).
* **A killed window costs about one second.** The app never waits for the disk per row; a block
  is handed to Windows once a second, so at most the block being filled is lost, and everything
  before it can be repaired. A power cut can cost more: the blocks are not forced onto the disk
  one by one, so Windows may not have written the last of them yet.

## A drive that recorded nothing

Not every folder that opens is a drive. At the close, a folder whose own row count is under
**five**, and whose lap files on disk hold fewer than five rows, is deleted rather than listed. Five rows is about a tenth of a second of a
live source, so a folder that short is not a drive.

This is what keeps a stray frame out of History: a bridge can publish a single frame while the
track is loading, before the car is anywhere, and that frame is not something you drove. You
will not see such a folder on the History page, and there is nothing to delete.

Windows cannot delete a file another program is reading at that moment. The app then tries again
for about two seconds. If the folder is still there, the run page says so, the folder gets a
`session.discard` file, and the next start deletes it — after checking again that it holds no lap
and fewer than five rows. Until that start it can show on History as a drive with no laps.

## If the app is killed while recording

A kill costs about a second and never the drive. What survives a kill:

* every row that had reached a written block — everything up to about one second before the
  kill;
* every lap that had already been closed at the line, with its time, type and reason;
* the drive's folder, with its `session.json` and `channels.json` as they last stood.

What does not survive: the block being filled, and the final `session.json` — so the folder is
left marked with `session.inprogress`, which means "the app's close never ran".

You do not have to repair it by hand. The next time Sim Coach starts, it finds the marker,
rebuilds the drive from the rows, and says so on the console:

```
[Sim Coach] repaired an interrupted session: 2026-12-12_1432_ams2_monza_formula-hitech-gen1 (20481 rows, 12 lap(s))
```

After that the drive opens and reads like any other. Chapter 04 has the console lines for a
repair that could not run, chapter 14 the `recover.bat` helper that repairs one folder by hand,
and chapter 17 the list of what each line means.

## What you should see after a drive

After a normal drive, in this order:

1. The drive appears on the page and on History, newest first (chapter 06). When you leave the
   game, the app closes the drive by itself after a few readings that bring nothing.
2. The drive's own page lists its laps with their type, time and validity, and says which lap is
   the best (chapter 07).
3. The Report compares every lap with one lap of the drive — the page heads it `reference lap 2`
   — and quotes the **ideal lap** built from the best 200 m **sector** of the laps it may compare
   (chapter 08).
4. The Session tab shows the lap times over the drive, the sector grid, and the other session
   numbers (chapter 07).

What the drive looks like once it is written is chapter 07's subject: the Session tab there
shows the same laps with their times, the reason on every greyed row, and the sector grid every
200 m.

If a lap you drove is missing, the usual cause is that it was never a lap: a restart in the pit
box closes a lap where it happened, and a drive that began in the pits has an out-lap before its
first timed lap. If a lap is there but greyed out, its reason is written on its row — that is
the app telling you which of the reasons above it was.
