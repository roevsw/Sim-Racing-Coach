# 15. Where files live and disk use

Sim Coach itself needs no installation and keeps no hidden database. Everything it records and works
out is in files inside the folder you unpacked it into — only small page choices, such as the colour
mode, are remembered by your browser — and everything it records is a folder you can see, copy and
back up yourself. This chapter says which folders those are, what a drive's folder holds, how much
space a drive takes, and what you can move, copy or delete without losing anything.

## The app folder

Sim Coach runs from the folder you unpacked the download into. Apart from Python 3.12 (chapter 02),
there is nothing to install and nothing to uninstall: the folder is the app.

Every path Sim Coach uses is worked out from where its own files are, so the
folder can sit anywhere you can write to — `C:\`, a second drive, a folder on your desktop, a drive
letter that changes. Two conditions:

* **The folder must be writable.** The recorder writes into it while you drive, and the app keeps its
  own answers there. If `start.bat` cannot create `.venv\` there, it says
  `[Sim Coach] Could not create the .venv folder. Is the project folder writable?`.
* **Do not move it while Sim Coach is running.** Close the app first (chapter 04), then move the folder,
  then start `start.bat` in its new place. `.venv\` (below) is checked at every start and rebuilt if it
  cannot be used.

## What is in the app folder

| Item | What it is |
|---|---|
| `start.bat` | Starts Sim Coach. On the first run it builds `.venv\` and installs the packages; at every start it checks them against `requirements.lock`. |
| `simcoach.bat` | The same start under a second name, for a Command Prompt that does not recognise `start.bat`. |
| `replay.bat`, `check.bat`, `recover.bat`, `dump.bat` | The four helper tools; chapter 14. |
| `sessions\` | Your drives, one folder each. This is the folder to back up. |
| `exports\` | The zip files that Export makes, one per drive, named after the drive's folder. Made the first time you export. |
| `backups\` | The files **Back up everything** writes (chapter 13). Made the first time. Copy them to another disk. |
| `.cache\` | The store: answers the app has already worked out. Safe to delete; see below. |
| `thinning.json` | The record of the automatic clean-up of old drives' invalid laps: one entry per run (chapter 13). Written at every start. |
| `overlay-settings.json` | Which lap the in-game overlay measures its gap against (chapter 12). Written the first time you press Save under **Overlay: which lap the gap is measured against**; without it the overlay uses this drive's best valid lap. |
| `friend-reference.json` | A friend's lap chosen as the reference for one car, track and layout: the drive folder's name, the lap number and the driver's name (chapter 07). Written when you press **Use this lap** on a drive's Graphs or Lines tab; without it the pages use your own best lap of the drive. |
| `target-times.json` | Your target lap times, one per car, track and layout (chapter 11). Written when you save a target. |
| `problem-reports\` | The problem report you saved (chapter 17). Pressing **Save report** again replaces the one file. |
| `profiles.json` | The driver profiles on this PC and which one is active (chapter 06). Written when you turn profiles on or add, remove or switch a profile; without it profiles are off. |
| `owner-name.json` | Your own name, when you gave one (chapter 06). Without it only drives without a name are yours. |
| `spoken-cues.json` | The spoken cue switches: whether cues are spoken, which of the three, voice rate and volume (chapter 11). Written when you turn the voice on or off, or save what it says; without it the voice is off. |
| `leaderboard.json` | The two switches of the Leaderboard and badges page (leaderboard and badges). Written when you press **Save switches**; without it both are shown. |
| `duel-settings.json` | The switch for duels by file (chapter 13). Written when you change it on the duels page; without it duels are on. |
| `duels\` | The duel files you opened, one self-contained zip each (chapter 13). Made when you open a duel file. |
| `.venv\` | Sim Coach's own Python environment: the packages it needs, on top of the Python 3.12 you installed. Leave it alone. |
| `requirements.lock` | The exact package versions, each with its checksum. `start.bat` looks for it at every start and does not start Sim Coach without it: `[Sim Coach] requirements.lock is missing from this folder, so nothing was installed.` |
| `docs\` | The app's own reference notes and pictures. |
| `core\`, `ingest\`, `laps\`, `analysis\`, `ideal\`, `coach\`, `ui\`, `tools\` | Sim Coach itself. |
| `simhub\` | The two SimHub plugins' source with `build.bat` (chapter 03), and `install-overlays.bat` with the three overlay dashboards in `simhub\overlay\` (chapter 12). |

Once `.venv\` is built, the app needs only the Python 3.12 you installed and this folder to run, and
what it writes stays inside the folder. Two exceptions: the drive-conversion tool
(`python -m ingest.convert`), which keeps dated backups in `%LOCALAPPDATA%\sim-coach-backups`, and the
first run of the automatic clean-up that removes anything, which keeps a copy of what it removes in
`sim-coach-backups` beside the app folder (chapter 13). Back up
`sessions\` and you have backed up everything you drove.

## A drive's folder

Every drive is one folder inside `sessions\`. Its name is the drive's identity: it is what History
shows on the row, and it is how the app tells one drive from another.

The name is built from the date and time the drive started, then the game, the track and the car:

```
YYYY-MM-DD_HHMM_<game>_<track>_<car>
```

Capitals become small letters, accents are dropped, every other character that is not a letter, a
digit or a hyphen becomes a hyphen (several in a row become one), and each part is cut to a fixed
length.
So a drive of AMS2 on the track "Manual Ring" in the car "F-HIT G1", started at 00:00 on 1 January
2026, is called:

```
2026-01-01_0000_ams2_manual-ring_f-hit-g1
```

Two things about that name are worth knowing. The time in it is **UTC**, the clock the app records in,
so it can differ from your own clock by your time zone. And if the name is already taken — two drives
started in the same minute on the same track in the same car — the app adds `-2`, then `-3`.

### What is inside it

| File | What it holds |
|---|---|
| `session.json` | The drive's own description: the game, the source, the track, the layout, the car, the track length, the recorder's numbers, and the lap list — each lap's number, type, time, whether it is valid, and its reason if it is not. |
| `channels.json` | Which channels this source actually provided, so a page knows what it can draw. |
| `laps\lap_001.colz`, `laps\lap_002.colz`, … | The rows of each lap, one file per lap, written a block at a time while you drive. |
| `session.inprogress` | Present only while a drive is being recorded. It is removed as the last act of a normal close. |
| `driver.json` | Only in a drive you gave a driver's name: whose drive it is (chapter 06). |
| `session.lock` | Says which Sim Coach process is writing this folder, so a second one keeps out. |
| `session.discard` | Rare. A folder that recorded nothing and could not be deleted at its close; the next start deletes it. |

A drive recorded by version 0.3.23 or earlier looks different, and the app reads it just the same:

| File | What it holds |
|---|---|
| `laps\lap_001.csv`, `laps\lap_002.csv`, … | The same rows, as text files. |
| `raw.csv.gz` | The whole drive's rows in one compressed stream, which those versions also wrote. |
| `laps\lap_001.colz` | The app's fast copy of a text lap, written when a page first reads it. |

Do not edit these files by hand. They are the drive itself; the app reads them and does not read anything
else. If a drive was interrupted, its `session.inprogress` is still there — start Sim Coach once, which
repairs it, or run `recover.bat` on the folder (chapter 14).

You can copy a drive's folder to an external disk as a backup, or back into `sessions\` to bring it
back: History lists every folder directly under `sessions\` that holds a `session.json` and rows. A copy with a different folder name appears as a drive with that name. To
move a drive to another PC as a single file, use Export and Import instead (chapter 13).

## How much space a drive takes

This version records one binary file per lap and no text. A lap of the Nordschleife — 20,545 rows —
takes about 2 MB. The same lap as text, which is what a drive from version 0.3.23 or earlier holds,
takes about 11.9 MB. In round numbers: **a driven hour is about 13 MB** in this shape, against about
100 MB in the old one.

You do not have to estimate. History shows the numbers from the disk, next to the Delete button and in
the lap list:

```
Delete session frees 2.5 MB
```

and one row per lap with its own size, in the same units (`2.5 MB`, `799.4 kB`). So:

* ten laps of a long track like the Nordschleife: about 20 MB;
* a hundred drives of ten such laps: about 2 GB;
* a short track is proportionally smaller, because there are fewer rows in a lap.

The store in `.cache\` is on top of that, and it is the part you can delete (next section).

The last line of History adds it all up — `Disk: drives … · store … · exports … · … free on D:` — from
the files themselves, so you can see at a glance what the drives, the store and the exports take and
how much room is left (chapter 06).

## The store: `.cache\`

`.cache\` is the app's own folder of answers it has already worked out: per lap, per drive, per track
and car. It is what makes a page open at once instead of you waiting while the app measures every lap
it compares. Inside it are one folder per kind of answer — `facts\`, `ideal\`, `theory\`,
`verdicts\`, `warm\`, `ideal-chunk\`, `series\`, `phone-report\`, `career\` (the Career page's
snapshot), `leaderboard\` (the Leaderboard and badges snapshot), `satellite\` (the pictures under
the line: one folder per track and kind, the remembered choice, and the `kept\` copies of
downloaded pictures taken off the map), `duels\` (the unpacked trace of each duel file you
opened) — and `second_screen\`, which holds the second screen's token and certificate.

**The answers are safe to delete.** Every answer in the store can be worked out again, and a page that
needs a missing answer builds it itself; a missing answer costs time, never a wrong number. What you pay
is time: the first page over a drive after a delete measures everything again, and after each start
the app's warm-up rebuilds what is missing in the background. The one folder that is not answers is
`second_screen\` (next section).

The store grows with the number of drives you keep. If you need disk space and do not mind a slower
first page, close Sim Coach and delete everything in `.cache\` except `second_screen\`. Do not delete
it while the app is running: the warm-up writes into it while it works.

## The second screen's token and certificate

Two small things in `.cache\` are not answers and are not rebuilt the same way.

**The token.** The pairing code your tablet needs is kept in `.cache\second_screen\token`, so that a tablet you have paired once keeps working after you
restart Sim Coach. If that file is missing when Sim Coach starts, the app makes a new token — and
every tablet that was paired with the old one must scan the QR code again, exactly as when the pairing
is forgotten on purpose. To unpair everything, press **forget all devices** on the pairing page
(chapter 11); deleting the token file does the same at the next start. Losing it by accident costs
you one scan per device, nothing more. The app treats the token as a secret: do not put it in a
screenshot or a forum post.

**The certificate.** If both `cert.pem` and `key.pem` are in `.cache\second_screen\tls\` and can be
loaded, the second screen is served over https, and https is what lets the page ask the tablet to keep
its screen on. The app does not make a certificate by itself; while the second screen runs without
one, the console prints at every start the command that makes the pair (chapter 19). Run that command
once, start the app again, and trust the certificate once on each device (chapter 11). The two files stay in `.cache\` across
restarts; deleting the folder is what removes them.

## What is safe to move, copy or delete

| What | Move it | Copy it as a backup | Delete it |
|---|---|---|---|
| The whole app folder | Yes, with the app closed | Yes | — you lose everything in it |
| `sessions\` | With the app closed | Yes — this is your data | Yes, but every drive in it goes |
| One drive's folder | Yes, in or out of `sessions\` | Yes | Yes — that drive goes, and it cannot be undone |
| `exports\` | Yes | Yes — a zip is already a copy | Yes, the drive stays |
| `backups\` | Yes | Yes — that is what they are for | Yes, when you have a copy elsewhere or a newer one |
| `.cache\` | No need | No | Yes, it is rebuilt — but deleting `second_screen\` in it unpairs every tablet and removes the certificate |
| `.venv\` | With the app folder | No | Yes, `start.bat` builds it again |
| `overlay-settings.json` | With the app folder | Yes | Yes — the overlay goes back to this drive's best valid lap |
| `friend-reference.json` | With the app folder | Yes | Yes — the graphs, the lines and the overlay go back to your own best lap of the drive |
| `target-times.json` | With the app folder | Yes | Yes — your target lap times are gone |
| `profiles.json` | With the app folder | Yes | Yes — profiles are off again; no drive or name file is changed |
| `spoken-cues.json` | With the app folder | Yes | Yes — spoken cues are off again |
| `leaderboard.json` | With the app folder | Yes | Yes — both parts are shown again |
| `duel-settings.json` | With the app folder | Yes | Yes — duels are on again |
| `duels\` | With the app folder | Yes | Yes — the imported duel files and their unpacked traces are gone |
| `thinning.json` | With the app folder | No need | Yes, but the next clean-up that removes anything then keeps a backup copy again, as its first run did |
| `requirements.lock` | With the app folder | Yes | No — Sim Coach does not start without it |
| Files inside a drive's folder | No | — | No |

Two rules cover everything in that table: back up `sessions\` (or everything at once, chapter 13), and leave files inside a drive's folder
alone. Everything else either belongs to Sim Coach or can be built again.

## When Windows will not let go of a file

Windows refuses to replace a file while another program has it open. The app knows this and tries a
replacement twenty times, twenty milliseconds apart; the programs that hold a file for a moment in
practice are Defender scanning it, Explorer's preview pane, and a zip from an earlier export that is still
open.


If you see `Access is denied` or `[WinError 5]` in a tool's window, or an export or a delete that does
not happen:

* close Explorer's preview pane if it is showing a file of that drive;
* close any helper-tool window that is open on the same drive (chapter 14);
* wait a few seconds and try again — a Defender scan finishes on its own.

A drive cannot be deleted while it is being recorded. The app refuses with
`this session is being recorded right now (its in-progress marker is present)`;
end the session first (chapter 04).

Chapter 14 describes the helper tools that work on these folders, and chapter 17 lists what to do when
a file or a folder does not behave as this chapter says.
