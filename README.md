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

**Two laps through one corner, on the aerial picture, at real speed.** The best lap (blue) against a lap
7.571 s slower (red) through Steilstrecke on the Nordschleife: one dot per lap, each on its own clock.

<p align="center"><img src="docs/media/lines-replay.webp" width="760" alt="Two dots, one per lap, driving through a Nordschleife corner on an aerial picture with both racing lines drawn on it"></p>

**The whole lap.** The same two laps round the Nordschleife 24h layout. The replay runs at 1×, 2× or 4×; this
clip is sped up to 16×, so the seven-minute lap fits in half a minute.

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

<p align="center"><img src="docs/media/report.png" width="760" alt="Report tab: three tips, the lap table and where the time went"></p>

**Graphs** — any laps against each other along one distance axis: the time gap, speed, brake, throttle,
gear, rpm and steering, with the corner names along the axis. A zoom bar with a button for every named
part of the track, corner bars that add up to the lap, and a hover that reads every lap at the cursor.

<p align="center"><img src="docs/media/graphs.png" width="760" alt="Graphs tab: time gap, speed, brake, gear, rpm and steering of two laps, and the time lost per corner"></p>

**Lines** — the racing line of each ticked lap from the recorded positions, each in its own colour, with
small marks where that lap braked, turned in, hit the apex and got back on the power. It opens on the
corner that lost the most time. Hover to read how far each line is from your best lap's line, in
metres. The **ideal line** is drawn too: where it changes from one lap's sector to another's, the change
is made where the two lines meet, and since v0.3.36 the remaining gap is spread over a smooth curve
(quintic, or cubic where the quintic would turn more than the road does there) instead of a step.
Below the map, the same track is coloured by where one lap gained or lost time against the other, and
the **replay** shown above plays the two laps round it.

<p align="center"><img src="docs/media/lines.webp" width="760" alt="Lines tab: two racing lines on a sharp aerial picture of the Nordschleife, with the corner and the time lost there"></p>

**A real picture under the line.** Choose it above the map, for each track:

| Picture | Where | How sharp |
| --- | --- | --- |
| **Aerial** | where a free aerial service allows a copy: today the Nürburgring, Imola, Laguna Seca and Sebring | you can see the kerbs: 0.2 m a dot at the Nürburgring and Imola |
| **Satellite** | every track in the world that OpenStreetMap has mapped: Sim Coach finds its place from your lap | about 10 m a dot: good for the whole lap, soft in a corner |
| **Your picture** | any track | your own picture, with three places marked on it |
| **None** | | the plain map |

Aerial pictures are made by each country or region, and not all of them allow a copy (for Monza nobody does), so the list grows
track by track. The line finds its own place on the picture. A picture is downloaded once, when you press its button, and works
offline from then on. The **dim** slider fades it as far as you like, so the lines stay easy to read:

<p align="center"><img src="docs/media/lines-dim.webp" width="760" alt="The dim slider fading the aerial picture under the racing lines at Imola from bright to dark and back"></p>

<p align="center"><sub>Aerial pictures in these images: Nürburgring ©GeoBasis-DE / LVermGeoRP (2026), <a href="https://www.govdata.de/dl-de/by-2-0">dl-de/by-2-0</a>,
<a href="http://www.lvermgeo.rlp.de">www.lvermgeo.rlp.de</a> [data changed] · Imola: Ortofoto RER 2022 © Regione Emilia-Romagna, <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>, dimmed and with lines drawn on it.</sub></p>

**A friend's lap as the reference** — on Graphs, Lines and the overlay you can measure yourself against a lap
of a drive somebody shared with their name on it. Your own best laps and ideal lap do not change.

**Session** — everything about one drive that is not a single corner. The lap times, with the reason on every
greyed row, and a **sector grid**: one cell every 200 m of every lap, purple fastest, green faster than your best
lap, yellow slower.

<p align="center"><img src="docs/media/session-sectors.png" width="760" alt="Sector grid: one row of coloured cells for each lap"></p>

**Your progress** on this track and car: a chart of your best lap in every drive, with dry and wet kept apart. The
list of those drives is folded and opens with a click.

<p align="center"><img src="docs/media/session-list.webp" width="760" alt="The folded list of drives opens with a click and closes again; the progress chart is below it"></p>

Under it, the **grip circle** (how much of the car you use in braking, turning and both at once), the rpm you
actually shifted at in each gear, and the tyre temperatures per lap.

<p align="center"><img src="docs/media/session-grip.png" width="760" alt="Grip circle of the best lap and the table of shift points"></p>

**Track sheet** — a page to print and put beside the wheel, from any drive: the map with its corners numbered,
every corner's braking point, gear and lowest speed, and the full-throttle stretches. Most tracks fit one A4 page;
the Nordschleife takes two.

<p align="center"><img src="docs/media/track-sheet.png" width="760" alt="The two printed pages of the Nordschleife track sheet: map, full-throttle stretches and corner table"></p>

**History** — every drive, newest first, with its all-time best per track and car; export a drive as a
zip, import one back, delete a drive or single laps (it asks on the page, says how much space is freed,
and refuses while a drive is recording). Its last line says what the drives, the stored answers and the
exports take on the disk, and how much is free. Old drives lose their invalid laps by themselves: those
older than six months, or older than 7 days once the drives take 5 GB. Put a **driver's name** on a drive
somebody shared and it stays out of your best laps, ideal lap and progress.

<p align="center"><img src="docs/media/history.png" width="760" alt="History page: the all-time best lap on every track and car"></p>

### Career

Distance, time, laps and days driven, a calendar of the year, your top tracks and cars — and three pictures made
from your own laps. Each can be saved as a picture, and the page can be printed.

**The collection** is every lap you drove on a track, the quicker the stronger, with your best in blue. **The
mountain** is your best lap as a landscape: the height of the road, shaded by your speed.

<p align="center"><img src="docs/media/career.png" width="760" alt="Career page: 97 small drawings of the Nordschleife, one for each lap, and the best lap as a mountain of height and speed"></p>

**The staircase** goes one step down each time you beat your own record:

<p align="center"><img src="docs/media/career-records.png" width="760" alt="The staircase: from 7:39.203 on 29 November to 7:15.037 on 7 December"></p>

### More than one driver

**Driver profiles** — several people on one PC, each with their own History, Career, best laps and ideal lap. One
click at the top of the page switches. Off until you turn it on at **Driver profiles** in the footer.

<p align="center"><img src="docs/media/profiles.webp" width="760" alt="Switching from the owner to Alex, to Sam and back: the Career page changes with the driver"></p>

**Leaderboard and badges** — one table per car, track and layout with each driver on this PC, and badges for what
your own laps have earned.

<p align="center"><img src="docs/media/leaderboard.png" width="760" alt="Leaderboard for the Nordschleife: three drivers with their best lap and the gap"></p>

<p align="center"><img src="docs/media/badges.png" width="760" alt="Badges: first counted lap, 10 counted laps, first clean lap on a track, PB beaten"></p>

**Duels by file** — send one lap as one file; the other driver's Sim Coach shows the gap to their own laps and
where the time differs. No server and no account.

<p align="center"><sub>The names Alex and Sam in these pictures are made up.</sub></p>

### Voice while driving

Windows' own voice tells you your lap time and its gap right after the line, so you need not look away from the road:

> *“seven twenty point seven, five point six slower”*<br>
> *“one fifty point nine, first timed lap”*<br>
> *“out of the pits”*

It compares with the lap you chose for the overlay, or with your target lap time when you have set one. It waits for a
quiet moment, stops when you brake or turn hard, and works offline. It is off until you press **Turn the voice on**;
**Hear the voice now** lets you set the volume before you drive.

<p align="center"><img src="docs/media/voice.png" width="760" alt="The voice settings: turn on, volume, speed, hear it now, and what it says"></p>

### Share, keep, set up

**One file to share or to ask for help with** — **Save this report as one file** writes a drive's report as a
page that opens anywhere, offline. **Problem report** writes a text file about the app's state that you read
before you decide to send it.

**Back up and restore** — one file with everything Sim Coach keeps, checked after it is written. It keeps
each file's exact time, so a restore on a new PC has nothing to work out again.

**On every page** — three colour modes (white, light grey, dark), **Hide invalid** (the analysis never
changes; one click brings the laps back), and a motion switch for the page animations (full, calm or
off). Wheel zoom, drag-box zoom, pan, pinch and double-tap on a tablet.

### On your phone or tablet

Scan the QR code on the app's page with a phone or a tablet on your own Wi-Fi.

<p align="center"><img src="docs/media/phone.webp" width="760" alt="Three phones: the drive report, its corners and best-lap chart, and the live page counting during a lap at Monza"></p>

**The report of a finished drive** — best lap and ideal lap, the tips, every lap, the corners that cost most, and speed,
throttle and brake of the best lap. It works with the game closed. The **tips** have a page of their own.

**Live while you drive** — lap, last, best, the delta to your ideal lap, your **target lap time** and the gap to it,
the sector, speed, and whether the recorder is writing. You choose which of them it shows. From your first timed lap
the delta is measured against the ideal lap of your stored history for that car and track.

Both are read-only, answer only devices on your own home network that hold the pairing token, over https
once the device trusts this PC's certificate, and the live page asks the tablet to keep its screen on. On Android and iPhone they can be put on the home screen like an app.

### In-game overlay

Through SimHub, three overlays drawn over the game while you drive: a corner card with the corner ahead
and its name, the gap to a reference lap, the metres to that lap's braking point, the gear to select
and the pit lane; a strip with your pedals and your speed against the reference lap's; and a map of
the track whose dots light up like a wheel's shift lights, with your car and a ghost of the reference
lap. You choose the reference — this drive's best valid lap, your previous valid lap, your all-time best or a
friend's lap — and a target lap time on the app's page, and you place and size each overlay in SimHub yourself.

---

## How it fits together

<p align="center"><img src="docs/media/architecture.svg" width="700" alt="Sources feed the recorder; drives are kept on disk; analysis and the ideal lap feed the pages, the second screen, the in-game overlay and the voice"></p>

The app never talks to a game directly: each source is turned into one frame format, and everything
after the recorder works only on that format. A drive's raw stream can be replayed at real speed with no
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

Replay a drive that has its raw stream, the file `raw.csv.gz`, with no game running (a replay re-records into a new
folder). Drives recorded since version 0.3.24 keep their laps in a smaller form and have no such file:

```
simcoach.bat --replay sessions\<session folder> --speed 4
```

The other batch files, run from the project folder:

```
check.bat <folder>       # the first-recording report (drag a session folder onto it)
recover.bat <folder>     # rebuild laps after a crash
replay.bat <folder>      # replay a drive that has a raw.csv.gz, at 4x
dump.bat [out.bin]       # capture 5 s of raw AMS2 shared memory
```

**Tests** — no game needed; about 14,200 tests:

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
picture of a track you ask for and two optional helper tools are the exceptions, listed in `SECURITY.md`), its server answers only your own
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
