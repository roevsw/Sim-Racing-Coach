<p align="center">
  <img src="docs/media/logo-banner.gif" width="640" alt="Sim Coach — the mark beside the title, its steering wheel growing behind the words and shrinking back">
</p>

**Sim Coach** is a local Windows app that records your sim-racing telemetry and shows you, corner by
corner, where the time goes — which corner, which input, how much time, against your own best laps.
It reads Automobilista 2 directly and any game SimHub supports through a small SimHub plugin. Every
drive stays on your own PC: no account, no cloud, no network beyond your own machine (and, if you
want one, a tablet on your home Wi-Fi as a second screen).

**Version 0.4.10** (2026-12-20). Developed and measured on one rig: AMS2, the Formula HiTech Gen1, on
the Nordschleife 24h layout, Monza, Imola, Sebring and Laguna Seca.

---

## See it move

**Two laps, driven again side by side.** The Lines tab replays any two laps on the track map at 1×, 2×
or 4×: one dot per lap, each on its own clock, so you watch the slower lap fall behind and see where
it happens. This is the Nordschleife 24h layout: the best lap, 7:15.037 (blue), against a lap 7.571 s
slower (red). The clip is sped up to 16× so the seven-minute lap fits in half a minute:

<p align="center"><img src="docs/media/replay-nordschleife.gif" width="616" alt="Replay of two Nordschleife laps on the track map, two dots moving round the circuit"></p>

---

## What it does

### Recording — zero setup

- **Nothing to configure.** Start the app and drive: it detects the game, car, class, track and layout
  from the game itself, records every lap while the car is on track, and starts a new session when you
  change car or track.
- **Two sources at once.** AMS2's shared memory (about 60 updates a second) and the SimHub bridge
  (any game SimHub reads) each run in their own window, so the same drive is recorded twice and the
  two copies are paired by their laps.
- **The game's own lap time.** Where the game reports a lap time within 0.5 s of the app's own
  measurement, the game's time is the one every page shows; the app's measurement is kept beside it.
- **Every lap says what it was.** Out-laps, in-laps, timed laps; invalid laps keep their reason
  (track limits at 25,256 m, crashed, pit entry, restart …); pauses are cut out of the lap time; a
  restart and a crash are split where they happened; a recording that stops mid-lap can be recovered.
- **Conditions on every lap.** Dry/damp/wet, temperature band and tyre compound, so wet laps are never
  judged against dry ones.
- **Light on the game.** The recorder uses about 6 % of one CPU core while you drive (measured on the
  rig); the heavy work — rebuilding a drive's analysis — runs in a separate worker at idle priority, in
  Windows' background mode while a game is running, and never opens a window that could take the focus
  from the game.

### The session pages

Click a drive to open it. Every page works with the game closed, from what was recorded.

**Report** — every lap with its delta to your best and one line of "what happened"; the corners that
cost the most, then every corner with its braking, apex and exit; each corner's loss adds up to the lap,
nothing is lost in the arithmetic. Corners carry their real names where the track is known
(Hatzenbach, Flugplatz, Karussell, Parabolica …) and `T<n>` where it is not. Above the laps stand up to
three **tips** in plain words — what to do differently, where, what it cost and on which laps — and a
click on a corner's name gives one sentence for that corner. The tips come from fixed rules over the
recorded laps: the same drive always gives the same sentences, and a drive with no clear mistake gets none. The ideal lap — your best
sector of every 200 m, in the same conditions — is quoted on every Report page.

<p align="center"><img src="docs/media/report.png" width="760" alt="Report tab"></p>

**Graphs** — any laps against each other along one distance axis: the time gap, speed, brake, throttle,
gear, rpm and steering, with the corner names along the axis. A zoom bar with a button for every named
part of the track, corner bars that add up to the lap, and a hover that reads every lap at the cursor.

<p align="center"><img src="docs/media/graphs.png" width="760" alt="Graphs tab"></p>

**Lines** — the racing line of each ticked lap from the recorded positions, each in its own colour, with
small marks where that lap braked, turned in, hit the apex and got back on the power. It opens on the
corner that lost the most time. Hover to read how far each line is from your best lap's line, in
metres. The **ideal line** is drawn too: where it changes from one lap's sector to another's, the change
is made where the two lines meet, and since v0.3.36 the remaining gap is spread over a smooth curve
(quintic, or cubic where the quintic would turn more than the road does there) instead of a step.
Below the map, the same track is coloured by where one lap gained or lost time against the other, and
the **replay** shown above plays the two laps round it. A real picture can lie under the line: a **satellite**
picture for any track that OpenStreetMap has mapped and your lap fits, a sharp **aerial** one for the Nürburgring,
Imola, Laguna Seca and Sebring, or a picture of your own with three places marked on it. Each is downloaded once, when you press
its button, and can be dimmed or switched off.

**A friend's lap as the reference** — on Graphs, Lines and the overlay you can measure yourself against a lap
of a drive somebody shared with their name on it. Your own best laps and ideal lap do not change.

<p align="center"><img src="docs/media/lines.png" width="760" alt="Lines tab"></p>

**Session** — lap times over the session with the reason on every greyed row, a sector grid every 200 m
(purple fastest, green faster than your best, yellow slower), the grip circle, the rpm you actually
shifted at in each gear, and tyre temperatures per lap. A table and a chart show your best lap in every
drive on that track and car, with dry and wet kept apart.

<p align="center"><img src="docs/media/session.png" width="760" alt="Session tab"></p>

**Track sheet** — a page to print from any drive: the map, every corner's brake point, gear and lowest
speed, and the full-throttle stretches. Most tracks fit one A4 page; the Nordschleife takes two.

**History** — every drive, newest first, with its all-time best per track and car; export a drive as a
zip, import one back, delete a drive or single laps (it asks on the page, says how much space is freed,
and refuses while a drive is recording). Its last line says what the drives, the stored answers and the
exports take on the disk, and how much is free. Old drives lose their invalid laps by themselves: those
older than six months, or older than 7 days once the drives take 5 GB. Put a **driver's name** on a drive
somebody shared and it stays out of your best laps, ideal lap and progress.

<p align="center"><img src="docs/media/history.png" width="760" alt="History page"></p>

**Career** — distance, time, laps and days driven, a calendar of the year, and your top tracks and cars, with
three pictures from your own laps: every lap as a small drawing of the track, your best lap as a mountain of
height and speed, and your records as a staircase. Each can be saved as a picture, and the page printed.

**Leaderboard and badges** — one table per car, track and layout with each driver on this PC, and badges from
your own laps. **Duels by file** — send one lap as one file; the other driver's Sim Coach shows the gap to their own laps and
where the time differs. **Driver profiles** — several people on one PC, each with their own History, Career and best laps.

**Spoken cues** — off by default: Windows' own voice says your lap time, its gap and your target after each lap, in a
quiet moment, offline.

**One file to share or to ask for help with** — **Save this report as one file** writes a drive's report as a
page that opens anywhere, offline. **Problem report** writes a text file about the app's state that you read
before you decide to send it.

**Back up and restore** — one file with everything Sim Coach keeps, checked after it is written. It keeps
each file's exact time, so a restore on a new PC has nothing to work out again.

**On every page** — three colour modes (white, light grey, dark), **Hide invalid** (the analysis never
changes; one click brings the laps back), and a motion switch for the page animations (full, calm or
off). Wheel zoom, drag-box zoom, pan, pinch and double-tap on a tablet.

### Second screen

A read-only live page for a tablet, a phone or a second monitor on the rig: lap, last, best, the delta
to your ideal lap, your **target lap time** and the gap to it, the sector, speed, and whether the recorder is writing. Pair a tablet by scanning the
QR code on the app's page; it answers only devices on your own home network that hold the pairing
token, over https, and asks the tablet to keep its screen on. From your first timed lap the delta is measured
against the ideal lap of your stored history for that car and track.

On the same address a phone shows the **report of a finished drive** (its laps, the ideal lap, the corners
that cost most, and speed, throttle and brake of the best lap) and its **tips**. On Android and iPhone the
page can be put on the home screen like an app.

### In-game overlay

Through SimHub, three overlays drawn over the game while you drive: a corner card with the corner ahead
and its name, the gap to a reference lap, the metres to that lap's braking point, the gear to select
and the pit lane; a strip with your pedals and your speed against the reference lap's; and a map of
the track whose dots light up like a wheel's shift lights, with your car and a ghost of the reference
lap. You choose the reference — this drive's best valid lap, your previous valid lap, your all-time best or a
friend's lap — and a target lap time on the app's page, and you place and size each overlay in SimHub yourself.

---

## How it fits together

<p align="center"><img src="docs/media/architecture.svg" width="700" alt="Sources feed the recorder; drives are kept on disk; analysis and the ideal lap feed the pages, the second screen and the in-game overlay"></p>

The app never talks to a game directly: each source is turned into one frame format, and everything
after the recorder works only on that format. A recorded drive can be replayed at real speed with no
game running, and it goes through exactly the same path as a live one.

---

## Install and run (64-bit Windows; tested on Windows 11)

- **Python 3.12** from python.org — tick *Add python.exe to PATH*. (The Microsoft Store "python" is a
  placeholder, not Python; `start.bat` refuses it.)
- **AMS2:** Options → System → Shared Memory → **Project CARS 2**.
- **SimHub** (optional, for other games, the second copy and the in-game overlay): build and enable
  the two plugins as [`simhub/README.md`](simhub/README.md) describes (`simhub\build.bat`), and install
  the overlays with `simhub\install-overlays.bat`.

```
simcoach.bat            # creates .venv on first run, then serves http://127.0.0.1:8765
```

Double-clicking **`start.bat`** does the same. Leave the window open and drive; drives appear on the
page and in `sessions\`. To record through SimHub as well, run a second window:

```
simcoach.bat --source simhub --port 8767 --no-browser
```

Replay a recording with no game running (a replay re-records into a new folder):

```
simcoach.bat --replay sessions\<session folder> --speed 4
```

The other batch files, run from the project folder:

```
check.bat <folder>       # the first-recording report (drag a session folder onto it)
recover.bat <folder>     # rebuild laps after a crash
replay.bat <folder>      # replay a session at 4x
dump.bat [out.bin]       # capture 5 s of raw AMS2 shared memory
```

**Tests** — no game needed; about 13,900 tests:

```
.venv\Scripts\python.exe -m pytest -n 6 --dist loadfile -m "not load"
```

---

## Layout

| Folder | What lives there |
| --- | --- |
| `core/` | the local server and its pages, the second screen, sessions and their stores |
| `ingest/` | source adapters (AMS2 native, SimHub receiver, replay, synthetic), the recorder, recovery, checks |
| `laps/` | lap splitting and typing, pause accounting, stored facts, personal bests |
| `analysis/` | corners, time lost per corner, mistakes, track limits, the ideal lap |
| `simhub/` | the two SimHub plugins, the bridge and the overlay (C#, .NET Framework 4.8), and the overlay dashboards |
| `tests/` | the pytest suite |
| `fixtures/` | synthetic sessions and one raw AMS2 capture |
| `docs/reference/` | the research behind the readers: shared-memory layout, units, timing, corner tables, store formats |
| `tools/`, `installer/` | store maintenance tools and the release gate |

## Security

Your drives stay on your PC: the app sends nothing to the internet while it runs (installing, a
picture of the track you ask for and two optional helper tools are the exceptions, listed in `SECURITY.md`), its server answers only your own
computer, and only its own page can delete or import anything. The second screen is
read-only and needs its pairing token. Installs use exact package versions with checksums
(`requirements.lock`). Details, and how to report a problem privately, are in
[`SECURITY.md`](SECURITY.md).

## Where the truth lives

- [`CHANGELOG.md`](CHANGELOG.md) — what changed in each version, and what was measured.
- [`CONTRACT.md`](CONTRACT.md) — the data format and every module boundary.
- [`docs/reference/`](docs/reference/) — evidence, with what was verified and what is still open.

## Still to come

From the plan: Assetto Corsa EVO and Le Mans Ultimate.
