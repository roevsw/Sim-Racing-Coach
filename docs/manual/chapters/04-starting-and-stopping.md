# 04. Starting and stopping

Sim Coach is started by one file in its folder, `start.bat`, and it is stopped from the console
window it opens; its page can close the drive being recorded. This chapter says what the window prints, which
address the page is on, when a second window is worth opening, what every start option does,
and why a window that is recording must not be closed. Installing and the first start are in
chapter 02.

## What a normal start does

Open the Sim Coach folder and double-click **`start.bat`**. A console window appears with the
title **Sim Coach**. That window *is* the app: the page you read is only a view
of what the window is doing, and closing the window stops the app.

A few seconds later the app opens your browser at

```
http://127.0.0.1:8765/
```

Leave the window open while you drive. You can close the browser tab whenever you like and
open the address again later; closing the tab does not stop anything. The app opens the browser
just before it starts serving, so if the browser
is quicker than the app and shows a connection error, reload the address once.

`simcoach.bat` does the same thing. Use whichever of the two names you
prefer; both pass every option you give them to the app. A plain double-click gives the app no
option at all, so it starts with `--source auto` and chooses its source as described under *One
window or two*.

If the page says

> No drive yet in this run. Start AMS2 and drive — recording begins on its own.
> Older sessions are in History.

then the app is up and nothing has been recorded in this window yet.
That sentence is normal before the first drive. "Older sessions are in History" is a link.

## What the console window prints at start

The window prints one short line for each thing it did, every line starting with `[Sim Coach]`.

![The console window after a normal start.](../images/01-console-first-start.png)

*The console window after a normal start.*

A start with three earlier drives looks like this:

```
[Sim Coach] 0.4.10 · contract 1.9
[Sim Coach] source: AMS2 shared memory
[Sim Coach] second screen: http://192.168.1.20:8787/live?t=<token>
[Sim Coach]   read-only; on the private network only, and the token above is the key. The page's footer shows the same address as a QR code, and the token is kept on disk so a paired tablet survives a restart.
[Sim Coach]   to hold the screen (https): python -c "from core import second_screen; print(second_screen.make_certificate())" — then start the app again and trust it once per device.
[Sim Coach] open http://127.0.0.1:8765/  (Ctrl+C to stop)
[Sim Coach] store: 0 adopted, 0 merged, 0 left, of 3 drive(s) in 0.04 s; 0 record(s) with a 0–0 span
```

The `store:` line comes last because it is printed as the page starts to be served, a moment
after the `open` line.

The address on the second-screen line is your own PC's address on your home network, not
`192.168.1.20`, and `<token>` stands for the pairing **token**, a long code of its own; the counts
and the timings are yours too. If this PC has no address a tablet could use, that line is a
sentence saying so instead of an address, followed by a line giving the address this PC itself
can open; chapter 11 explains what to do about it.

Under the second screen's address come two indented lines. The first is the `read-only; …` line.
The second is one of two. The block above has the one for a second screen with no certificate,
`to hold the screen (https) …`; with a certificate the app prints
`https: a device trusts this PC's certificate once …` instead.

Reading the lines in order:

* **`0.4.10 · contract 1.9`** — the version of Sim Coach, and the version of the data format it
  writes. Every page shows the version beside its title (`v0.4.10`) and the data format in its
  footer (`contract 1.9 · lap files v1`).
* **`source:`** — which source this window records: `AMS2 shared memory` for the game itself,
  `SimHub bridge on 127.0.0.1:8766` for the SimHub bridge, or `replay (given on the command
  line)`.
* **`second screen:`** — the address a tablet or phone can open, and after it the rules that
  matter: it is read-only, and its **token** is the key. Chapter 11 covers the second screen;
  this chapter only needs its port.
* **`open … (Ctrl+C to stop)`** — the address of this window's pages, and how to stop it.
* **`store:`** — how many drives' stored answers were brought up to date in `.cache\`. "Adopted"
  means a drive whose stored answers were moved to the name they now carry; "merged" means two
  old folders of one drive folded into one; "left" means a drive whose stored answers could not be
  moved — the first five are named on indented lines under this one, and their answers are read
  as they stand. This line is printed every start, even when every count is `0`, so that `0` can be read
  as zero rather than as a missing line.

Two more lines can appear, and both are normal:

```
[Sim Coach] History prepared ahead in 0.4 s
```

printed about three seconds after the start, when the app has built the History page once for
itself. The other is

```
[Sim Coach] store: the other window is adopting it; this one waited 1.2 s and serves as it stands
```

which takes the place of the usual `store:` line when a second window is starting and the first
one is already looking after `.cache\`. It is not an error and nothing has to be done.

A moment after the `store:` line, every start prints one line about the automatic clean-up of old
drives (chapter 13):

```
[Sim Coach] clean-up: nothing to remove (drives take 668.8 MB, under 5 GB: drives older than 6 months)
```

When it does remove something, the line says how many invalid laps went from how many drives and how
much space that freed.

Lines that start `[Sim Coach] repaired`, `[Sim Coach] rebuilt`, `[Sim Coach] could not repair`
or `[Sim Coach] skipped` belong to a drive that was interrupted; they are explained under
*Stopping*, below.

## The address and the port

The page is served on `127.0.0.1`, which is a name for **this PC only**. No other machine can
open the page — your tablet cannot, and nothing else can reach it. The
second screen is the one exception, and it is read-only (chapter 11).

The number after the colon is the **port**. Sim Coach asks for `8765`, and if some other program on your PC is already using it, Sim Coach
takes the first free port after it, trying up to twenty ports (if all twenty are taken, the start
fails). It does not print a warning about this, so **read the `open` line**:
the address it prints is the address you must use. A second window started without `--port` in
this situation takes `8766` if that one is free too, and its `open` line says which port it got.

The same rule moves the second screen's port with it: `8787` for a window on `8765`, `8788` for
a window on `8766`, `8789` for one on `8767`.
In general the second screen is the window's own port plus 22.

## One window or two

**One window is the normal case.** It records AMS2 straight from AMS2's shared memory, with
every channel AMS2 publishes.

A second window is worth opening only when you also want the drive recorded through
**SimHub** — for a game AMS2's memory does not cover, or to keep a second copy of the same
drive, recorded through the bridge. Each window is its own console and its own port, and both
write their drives into the same `sessions\` folder, so History shows both copies and you can
compare them. The command is:

```
simcoach.bat --source simhub --port 8767 --no-browser
```

The three numbers:

| Port | What it is |
|---|---|
| `8765` | the first window's pages |
| `8767` | the SimHub window's pages — a number you choose, so the two windows do not fight over one port |
| `8766` | the **UDP** port the SimHub plugin sends its frames to |

`8766` is UDP and the other two are not, so a SimHub window on `8767` and the plugin sending to
`8766` do not collide. `8766` is also the port a replay uses for its pages when you do not say
otherwise.

The in-game overlay (chapter 12) asks one window for its values: the first window, on `8765`, unless
you point it at the SimHub window on `8767`, which is what a game other than AMS2 needs.

One warning about the order. A plain `start.bat` asks for `--source auto`, and `auto` means:
*listen for a SimHub bridge for two seconds; if it answers, record through SimHub; if it does
not, record AMS2's shared memory*. If some program already holds UDP port `8766` — a SimHub
window of Sim Coach that is already running, for example — `auto` counts that as an answer too.
So a window started while the SimHub bridge is already sending, or after the SimHub window, becomes
a SimHub window, even if you meant it to record AMS2. If you want the AMS2 copy, either start it
**first**, before SimHub and before the SimHub window (chapter 03 gives the order), or say so
outright:

```
simcoach.bat --source native
```

## Every start option

The app's own list is printed by

```
simcoach.bat --help
```

and this is what it says, word for word (the long lines wrap to the width of your window, so
the line breaks can differ from the ones below):

```
usage: core.serve [-h] [--port PORT] [--replay SESSION] [--no-browser] [--speed SPEED] [--source {auto,native,simhub}]
                  [--simhub-port SIMHUB_PORT] [--no-second-screen] [--warm-workers N]

Run the Sim Coach local server.

options:
  -h, --help            show this help message and exit
  --port PORT           default 8765, or 8766 for a replay: a replay never takes the live port
  --replay SESSION      replay a recorded session folder
  --no-browser
  --speed SPEED         replay speed; 0 = as fast as possible
  --source {auto,native,simhub}
                        which adapter to record from: auto listens 2 s for the SimHub bridge, otherwise AMS2
  --simhub-port SIMHUB_PORT
                        UDP port the SimHub plugin sends to
  --no-second-screen    do not open the read-only second listener (a test or a measurement)
  --warm-workers N      how many processes share a warm-up rebuild (default: auto, a quarter of the cores, at most 8);
                        one while a game runs
```

What each one does, in plain words:

* **`--port`** — the port of this window's pages. Leave it out unless you are opening a second
  window, and then give the second window a different number (`--port 8767`). A number that is
  taken is skipped for the next free one, and the `open` line says which you got.
* **`--replay SESSION`** — plays a recorded drive back through the app instead of reading a
  game, so a drive can be looked at with no game running. `SESSION` is the drive's folder, for example
  `simcoach.bat --replay sessions\2026-11-29_2121_ams2_monza_formula-hitech-gen1`. A replay records as it
  plays, so it writes a **new** drive into `sessions\` (chapter 14 covers the
  helper files that do this for you, and which drives can be replayed). It takes port `8766`
  unless you say otherwise.
* **`--no-browser`** — start without opening the browser. The app's help text gives no
  description for this one: the browser is opened unless this flag is given. It is what you want
  in a second window, and on a PC that
  starts Sim Coach by itself.
* **`--speed`** — how fast a replay plays: `1` is real time, `4` is four times, and `0` means
  as fast as the machine can.
* **`--source`** — `auto` (the default) chooses as described above; `native` records AMS2's
  shared memory; `simhub` records the SimHub bridge.
* **`--simhub-port`** — the UDP port the plugin sends to, `8766` unless you change it. Change it only if something else on your PC already uses `8766`, and
  then set the same number in the plugin.
* **`--no-second-screen`** — do not open the second screen at all, not even its listener. The
  app's help text calls this a test or a measurement switch, and that is what it is for; a
  normal start leaves it out.
* **`--warm-workers`** — how many processes may share the **warm-up**, the background work
  after a start that rebuilds stored answers. Left out, the app uses a quarter of your cores
  and never more than 8, and only one while a game is running.

To use one, put it after the file name, as in every example above — in a Command Prompt window
in the Sim Coach folder, or in the *Target* of a shortcut to `simcoach.bat`.

## The second screen's port

The second screen is a second, read-only page on `8787` for a normal start (the offset rule is
above). If that port is taken, the second screen takes the next free one, trying twenty ports in
all, and the console's `second screen:` line shows the address it got. Only if none of them is
free does the app print

```
[Sim Coach] second screen: not started (<the reason Windows gives>)
```

and runs without it. Every page of the app still works; only
the tablet page is missing, and its button is absent from the footer. Closing whichever program
holds `8787` and starting Sim Coach again gives you the tablet page back. Chapter 11 has the
rest.

## Stopping

There are three ways to stop, and they are not equivalent.

### End session — the button

Every page of the app has a button labelled **End session** beside the live line.

Press it when you have finished driving and want the drive closed now — before you shut the
game down, for example.

The page answers at once:

* ` closing…` while it works;
* ` ended 2026-12-12_1432_ams2_monza_formula-hitech-gen1 (12 laps)` when a drive was closed;
* ` nothing was recording` when no drive was open;
* ` not ended: <the reason>` when it could not close — the reason is the app's own, for example
  `recorder-busy: the frame thread has not yielded; close the app and run recover.bat on the
  folder`.

The drive's folder is complete when the answer appears: its laps are written, its
`session.json` is final, its last row is on disk. The page then
reloads by itself.

**End session also stops recording for a while, on purpose.** After it, no new drive is opened
until the car has driven 20 m from where it stood (at 10 km/h or more), or the game's lap counter
moves, or the car, track, layout or game changes. That is so a
paused game cannot open an empty drive the moment you press the button. The rule is stated on
the second screen's status line (when its **connected, paused, error** item is switched on,
chapter 11), in the app's own words: *the session was ended from the page
at 2026-12-12T14:40:02Z (lap 12, 3114 m): nothing is recorded until the car moves 20 m from
there or the session changes (0 frame(s) held so far)*.

### Ctrl+C in the console window

The console's `open` line tells you how to stop: **`open http://127.0.0.1:8765/  (Ctrl+C to
stop)`**. Ctrl+C in that window is the app's own stop: the app shuts down, and on its way out it
closes the drive it was recording, in the same way End session does. Once the app has stopped,
`start.bat` ends as well, and the window can be closed.

### Closing the console window — do not do this while recording

Closing the window with its **X** is not the same thing. On Windows, closing a console window
does not run the app's close: Sim Coach is ended where it stands, and the drive's folder is
left as the last written block left it. Nothing is lost except what
had not reached the disk yet — **at most about one second of driving**, because the recorder
writes a block every second or every 64 rows, whichever comes first. But the folder is then
incomplete, and its `session.inprogress` marker file says so.

Do not do it because you do not have to: **End session**, or Ctrl+C, closes the drive properly.
Closing the window is the way to stop the app **after** End session, or
when you were not recording.

### If the window was closed by accident

Start Sim Coach again. Every start begins by repairing the folders a killed drive left behind, and says so on the console:

```
[Sim Coach] repaired an interrupted session: 2026-12-12_1432_ams2_monza_formula-hitech-gen1 (20481 rows, 12 lap(s))
[Sim Coach] rebuilt 6 recording number(s) for 2026-12-12_1432_ams2_monza_formula-hitech-gen1 from its lap files: rows, blocks, bytes, holes, updates_missed, row_gap_high_s
```

 The first line means the laps and the
drive's own file were rebuilt from the rows on disk; the second means numbers the drive could
no longer know were derived from its lap files. The drive then appears on History like any
other. The repair runs at every start over every folder, so a drive interrupted weeks ago is
repaired the next time you start the app.

Two lines mean the repair did not happen, and both say why:

```
[Sim Coach] skipped 2026-12-12_1432_ams2_monza_formula-hitech-gen1: <who holds it> — another Sim Coach is using it
[Sim Coach] could not repair 2026-12-12_1432_ams2_monza_formula-hitech-gen1: <the reason>
```

 The first is normal when a second window
is running and recording that drive; the second usually means a file is locked by another
program. Close the other window or the program, and start again — the next start tries again,
because the marker is still there. `recover.bat` does the same repair by hand for one folder
(chapter 14), and chapter 17 lists these lines with what to do about each.

## What a healthy start looks like

The picture below is the page as it looks while a drive is being recorded.

![The page while a drive is being recorded.](../images/05-page-while-recording.png)

*The page while a drive is being recorded.*

Five things, in this order:

1. The console window titled **Sim Coach** is open and has printed its `open` line.
2. The browser shows the Sim Coach page with `v0.4.10` beside the title, and the footer
   `contract 1.9 · lap files v1`.
3. Under the title the live line does not say `checking…` for ever. Until the game is running it
   says `the game is not running` in a native window, or the source's own sentence in a SimHub
   window (for example `listening on 127.0.0.1:8766 for the SimHub bridge (nothing heard yet)`;
   chapter 02),
   and then something like
   `recording · lap 3 · 1.24 km · 118 km/h · lap time 0:41.5 · recording 2 min · last crossing timed 41.467 s · AMS2 · Monza · Formula HiTech Gen1`. The parts of that line are: whether a drive is being recorded, the
   lap and how far into it the car is, the speed, the time on the lap clock, how long the drive
   has been recording, the last lap the app saw completed with its type and time, and then the
   game, track and car.
4. Pressing a drive's name, or a link on History, opens that drive's page.
5. If you have a tablet, the second screen's address from the console's line opens it after
   pairing (chapter 11).

If the console prints

```
[Sim Coach] The app stopped with an error. Copy the text above when reporting it.
```

then the app ended badly and the text above it says why. The window stays
open so you can copy it. `start.bat`'s other messages — the missing Python, an unusable
`.venv`, a missing `requirements.lock`, a failed install — belong to the first start and are
listed in chapter 02, with what to do about each in chapter 17.

## Stopping in the right order

For a normal evening:

1. Finish the lap you are on. If you press End session in the middle of a lap, that lap is
   closed where the car is and becomes an **in-lap** (type `in`): the recording stopped inside
   it, so there is no lap time to compare.
2. Press **End session**. Wait for ` ended …`.
3. Leave the game.
4. Press Ctrl+C in the console window, or close it once the app has stopped.

If you forget step 2, nothing is lost: when the game stops delivering frames the app closes the
drive by itself, after five readings that brought nothing, and a
window closed too early is repaired at the next start. The
order above exists so that you know the drive is complete before the console goes away.
