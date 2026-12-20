# 19. Appendix: ports, commands, file names

This appendix is for looking things up, not for reading through: the ports Sim Coach uses, every command and option, and every file name a reader may meet. Where a chapter explains a subject in full, the row points to it.

## Ports

Every port below is on your own PC. The pages are on `127.0.0.1`, which is this PC and nothing else. The second screen listens on every address this PC has, on its own port, so a tablet on the home network can reach it.

| Port | What uses it |
| --- | --- |
| 8765 | The app's page, opened in your browser. Default for a normal start. The overlay plugin in SimHub asks it for the overlay's values (chapter 12) |
| 8766 | The page of a replay, when one is running. A replay never takes the live port |
| 8766 | The port the SimHub plugin sends its datagrams to, over UDP |
| 8767 | The page of the SimHub window, when you start it with `--source simhub --port 8767` (chapter 04) |
| 8787 | The second screen that belongs to the page on 8765 |
| 8788 | The second screen that belongs to a replay's page on 8766 |
| 8789 | The second screen that belongs to a page on 8767 |

The rule behind the last three rows: the second screen asks for 8787 plus the page's shift from 8765.

Two options move these numbers, and a busy port moves them too:

- `--port <n>` asks for the app's page on another port. `--simhub-port <n>` moves the SimHub datagrams. Chapter 04 covers when you need them.
- If the port asked for is already in use, Sim Coach takes the next free one, trying up to twenty in a row, and prints the address it really has: `[Sim Coach] open http://127.0.0.1:<port>/  (Ctrl+C to stop)`. Read that line rather than assuming 8765.
- The second screen's port follows the page's port by the same amount, so it moves with it. If that port is taken too, the second screen takes the next free one, also trying up to twenty in a row. Only if none is free does the app run without it and say `[Sim Coach] second screen: not started (<reason>)`.

The page ports are TCP. The SimHub datagrams are UDP on the same number, so a replay on TCP 8766 and the SimHub plugin sending to UDP 8766 do not collide.

## Commands

Sim Coach is started by a batch file, and everything else in this section is typed in a command prompt in the Sim Coach folder, or reached through one of the helper batch files.

### The two launchers

| File | What it does |
| --- | --- |
| `start.bat` | Finds Python, builds `.venv` on the first run, installs `requirements.lock` (and checks it at every start), then runs `python -m core.serve` and passes on every option given to it |
| `simcoach.bat` | The same thing under a second name: it calls `start.bat` and returns its answer |

Double-clicking `start.bat` is the normal way to start. `simcoach.bat` exists for a command prompt that does not recognise `start.bat`. Both accept the options below.

### Every option of Sim Coach

These are the options of `python -m core.serve`, which is what `start.bat` runs. The help text is quoted as Sim Coach prints it.

| Option | Default | Help text, as printed |
| --- | --- | --- |
| `--port PORT` | 8765, or 8766 for a replay | `default 8765, or 8766 for a replay: a replay never takes the live port` |
| `--replay SESSION` | none | `replay a recorded session folder` |
| `--no-browser` | off | *(no help text)* |
| `--speed SPEED` | 1.0 | `replay speed; 0 = as fast as possible` |
| `--source {auto,native,simhub}` | `auto` | `which adapter to record from: auto listens 2 s for the SimHub bridge, otherwise AMS2` |
| `--simhub-port SIMHUB_PORT` | 8766 | `UDP port the SimHub plugin sends to` |
| `--no-second-screen` | off | `do not open the read-only second listener (a test or a measurement)` |
| `--warm-workers N` | automatic | `how many processes share a warm-up rebuild (default: auto, a quarter of the cores, at most 8); one while a game runs` |

A plain start uses `--source auto`. With `auto`, Sim Coach waits up to two seconds for the SimHub plugin's hello and uses the SimHub bridge if it hears one — or if the SimHub port is already taken, for example by a SimHub window that is already running — and AMS2's shared memory otherwise. The line after the version line in the console says which it chose — `[Sim Coach] source: AMS2 shared memory`, `[Sim Coach] source: SimHub bridge on 127.0.0.1:8766`, or `[Sim Coach] source: replay (given on the command line)`.

The three command lines the app's README gives:

```
simcoach.bat
simcoach.bat --source simhub --port 8767 --no-browser
simcoach.bat --replay sessions\<session folder> --speed 4
```

The first is a normal start. The second is the SimHub window: it records through SimHub and does not open a second browser tab. The third replays a recorded drive and re-records it into a new folder. Chapter 04 covers the two windows and chapter 14 covers replaying.

### The four helper files

`replay.bat`, `check.bat` and `recover.bat` each take one drive's folder, either after their name or by dragging the folder onto the file. `dump.bat` takes an optional output file name instead.

| File | What it runs | What it is for |
| --- | --- | --- |
| `replay.bat <folder>` | `python -m core.serve --replay <folder> --speed 4` | Replays the drive at four times speed and opens the browser. It prints `[Sim Coach] replaying <folder> at 4x - the browser opens; Ctrl+C here stops it.` |
| `check.bat <folder>` | `python -m ingest.check <folder>` | Prints a report about one drive's recording in its window |
| `recover.bat <folder>` | `python -m ingest.recover <folder>` | Rebuilds a drive's laps from its recorded rows after a crash. It prints `recovered <n> rows into <m> lap(s)` |
| `dump.bat [out.bin]` | `python -m ingest.dump_shm <out> --seconds 5` | Copies five seconds of AMS2's raw shared memory to `shm_dump_ams2.bin` when no name is given, and prints `wrote <n> snapshots x 20700 bytes to <file>` |

Two tools have no helper file. `.venv\Scripts\python.exe -m core.backup` backs up, checks and restores everything; chapter 13 shows its three commands. `.venv\Scripts\python.exe -m ingest.links` lists the drives recorded on a layout whose finish is not its start before Sim Coach knew such layouts, and `--apply <backup folder>` corrects them. Chapter 17 says when you need it.

All four refuse to start before `.venv` exists: `[Sim Coach] The Python environment is not built yet. Run start.bat once, then try again.` Chapter 14 describes each one in full.

### The two SimHub files

Both are in the app's `simhub\` folder, and both ask before they copy anything into SimHub's folder.

| File | What it does |
| --- | --- |
| `simhub\build.bat` | Builds the two SimHub plugins, `SimCoachBridge.dll` and `SimCoachOverlay.dll`, and offers to copy both into SimHub. Chapter 03 |
| `simhub\install-overlays.bat` | Copies the three overlay dashboards into SimHub's `DashTemplates` folder. Run as administrator, with SimHub closed. Chapter 12 |

### The certificate command

```
python -c "from core import second_screen; print(second_screen.make_certificate())"
```

Run once, in the Sim Coach folder, to make the certificate that lets the second screen serve https and hold a tablet's screen awake. Restart the app afterwards. Chapter 11 covers when you want it.

### Addresses the app answers

The app's own page is at the address the console prints. The addresses below the page are answered too, and are what a chapter refers to by name.

| Address | What it answers |
| --- | --- |
| `/history` | The History page |
| `/session/<drive>` | One drive's page, with its four tabs |
| `/session/<drive>/sheet` | The drive's track sheet, for printing; `?lap=` picks a lap (chapter 07) |
| `/career` | The career page (chapter 06) |
| `/backup` | Back up and restore (chapter 13) |
| `/api/sessions/<drive>/tips` | The drive's tips; `?corner=` for one corner (chapter 08) |
| `/api/live/state` | The recorder's state as a short document, including the sentence that goes with an error code |
| `/api/health` | `ok`, `app_version`, `contract_version`, `format_version`, `uptime_s` |
| `/api/session/end` | The answer to **End session** (POST only) |
| `/api/second-screen/open` | The answer to the footer's **Second screen** button: the live page in a window of its own on this PC (POST only, chapter 11) |
| `/api/storage` | What the drives, the store and the exports take on the disk, and what is free: the last line of History. Read-only |
| `/api/overlay/state` | The overlay's values, read by the overlay plugin in SimHub. Read-only (chapter 12) |
| `/api/overlay/settings` | Which lap the overlay's gap is measured against: read with GET, saved by the page's **Save** with POST |

The second screen answers only these: the pairing page `/` and `/pair`, the live page `/live`, the drive report `/report`, the tips `/tips` and `/api/tips`, `/api/live/state`, `/api/second-screen`, the clip `/wake.mp4`, the home-screen files `/manifest.webmanifest`, `/sw.js` and three icons, and — only when there is a certificate — `/setup.crt`, `/setup.cer` and `/setup.mobileconfig`; and `/forget`, the **forget all devices** button, and `/window`, which opens the live page in a window of its own on this PC — each takes a POST from this PC only. Everything else answers `the second screen has no <path>. It serves the pairing page, /live, /report, /tips, /api/tips, /api/live/state, /api/second-screen, /wake.mp4, the home-screen manifest, its icons and /sw.js, and nothing else.`.

## File names

### In the Sim Coach folder

| Name | What it is |
| --- | --- |
| `start.bat`, `simcoach.bat` | The launchers (above) |
| `replay.bat`, `check.bat`, `recover.bat`, `dump.bat` | The helper files (above) |
| `sessions\` | One folder per drive. Chapter 15 |
| `exports\` | One zip per exported drive, written by **Export** |
| `backups\` | The files **Back up everything** writes. Chapter 13 |
| `.venv\` | The private Python environment the app installed for itself, on top of the Python 3.12 you installed. The first start builds it |
| `.cache\` | The store: the app's own stored answers, rebuilt when needed (except `second_screen\`). Never your drives |
| `.scratch\` | A scratch folder the app uses while an import is checked. Nothing to keep |
| `requirements.lock` | The exact package versions and their checksums, installed by `start.bat`, which looks for it at every start and does not start Sim Coach without it |
| `requirements.txt` | The packages by name, without the checksums. Informational: `start.bat` installs `requirements.lock` |
| `README.md`, `CHANGELOG.md`, `CONTRACT.md`, `SECURITY.md` | The app's own notes about itself |
| `docs\` | The notes behind the app's readers, and the pictures used in them |
| `overlay-settings.json` | The overlay's reference-lap choice, written by its **Save** (chapter 12) |
| `thinning.json` | The automatic clean-up's record: one entry per run (chapter 13) |
| `thinning.lock` | Present only while a window's clean-up runs, so two windows take turns |
| `simhub\` | The two SimHub plugins' source, `build.bat`, `install-overlays.bat`, and the dashboards in `simhub\overlay\` |

### In a drive's folder

The folder's name is the drive's name, and it is what History shows: `<date>_<time>_<game>_<track>_<car>`, for example `2026-12-11_2214_ams2_monza_formula-hitech-gen1-model3`.

| Name | What it is |
| --- | --- |
| `session.json` | The drive's own record: its car, track, layout, source, lap list and recording numbers. Every page and every repair reads it |
| `laps\` | The lap files, one per lap |
| `laps\lap_001.colz` | One lap, in the app's own lap-file format. What a drive recorded by this build holds |
| `laps\lap_001.csv` | One lap as text. A drive recorded by an older build has these; a zip you export from this build carries them too |
| `raw.csv.gz` | Every recorded row as one stream. A drive recorded by this build keeps its rows in its lap files instead |
| `channels.json` | What the source promised about its channels — units, and whether it knows a lap's validity |
| `session.inprogress` | Present only while the drive is being recorded. If it is left behind by a crash, the next start repairs the drive |
| `driver.json` | Whose drive it is, when you gave it a driver's name |
| `session.lock` | The claim a repairing or recording Sim Coach holds on the folder, so two of them never repair one drive at once |
| `session.discard` | A folder that recorded nothing and that Windows would not let the close delete. The next start deletes it, after checking again that it holds no lap and fewer than five rows |

`session.json` also keeps `deleted_laps`, the numbers of laps you deleted, so a later rebuild does not bring them back.

### In `.cache\` (the store)

| Name | What it is |
| --- | --- |
| `.cache\` | The store's root, inside the app's folder |
| `.cache\facts\` | One folder per drive: the stored answers about that drive's laps |
| `.cache\phone-report\` | The phone's drive reports, kept so they open at once |
| `.cache\second_screen\token` | The pairing token, kept so a tablet that has paired survives a restart |
| `.cache\second_screen\tls\cert.pem` and `key.pem` | The certificate that makes the second screen https, and its key |
| `.cache\second_screen\tls\simcoach.cnf` | The configuration file the certificate is made with, written beside it |

Nothing in `.cache\` is a drive. Deleting the stored answers costs time, not data: the app rebuilds what it needs. `second_screen\` is the exception: deleting it unpairs every tablet and removes the certificate (chapter 15). Deleting a drive removes its own stored folder along with it.

### Files that appear only when something happens

| Name | When it appears |
| --- | --- |
| `exports\<drive>.zip` | After **Export**. The zip holds the drive's folder and what it needs to be imported again |
| `shm_dump_ams2.bin` | After `dump.bat` with no file name given |
| `.scratch\incoming\upload-<random>\` | While an import is being checked, so a refused zip never lands in `sessions\` |
| `exports\<drive>.zip.tmp` | While **Export** writes a zip. The finished zip then replaces `exports\<drive>.zip` |
| `..\sim-coach-backups\thinning-first-run-<date>\` | Beside the app folder, after the first automatic clean-up that removed anything: a copy of what it removed (chapter 13) |


## Where the version is written

Four places show the version.

| Place | What it reads |
| --- | --- |
| The page's title line | `Sim Coach v0.4.10` |
| The footer of every page | `contract 1.9 · lap files v1` |
| The console window, at every start | `[Sim Coach] 0.4.10 · contract 1.9` |
| `/api/health` | `app_version`, `contract_version`, `format_version` |

So a screenshot of the page's title line, or the console's version line, always names the version you are running.
