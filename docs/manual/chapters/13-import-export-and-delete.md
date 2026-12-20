# 13. Import, export and delete

A drive lives in one folder on your disk, and four controls on the History page decide what happens to that folder. `Export` turns it into one zip file you can send. `Import session…` turns such a zip back into a drive. `Delete session` removes the drive, and `delete single laps` removes single laps from it.

This chapter says exactly what each of them does to your files, what each one refuses, and which of them cannot be undone. The page they sit on is chapter 06's subject; how the folders are laid out on the disk is chapter 15's.

## Export: a drive in one file

Every drive's block on History has a button marked `Export`. Click it.

The page says `exporting…` beside the button while the app writes the file, and then one of two sentences:

> exported 1253 kB to `D:\sim-coach\exports\2026-02-01_1000_ams2_test-ring_f-hit-g1.zip`

or, if it could not be done,

> failed: *the app's reason*

The size in the sentence is always in kB, whatever the size of the drive. The path is where the file is on your own PC, so read the one on your page: the folder is always the one called `exports`, inside the folder Sim Coach was installed in.

The folder is called `exports`, it sits inside the Sim Coach folder beside `sessions`, and the app makes it the first time it needs it. The file is named after the drive's folder with `.zip` after it, so two exports are told apart by their names.

Nothing in Sim Coach ever removes an export, so that folder grows as you export; when you no longer need a zip, remove it yourself with Windows. Pressing `Export` on the same drive again writes the same file name again and replaces the zip you made before. The drive itself is not touched by either.

### What the zip holds

The zip holds one folder, named exactly like the drive's folder, and inside it the drive's own files:

- `session.json`, the drive's own record of itself: car, track, layout, the list of laps;
- `channels.json`, the record of which channels the drive carried;
- `driver.json`, the driver's name, when the drive was given one. The name travels with the zip;
- `raw.csv.gz`, the stream of frames, when the drive has one; not every drive does;
- `laps\lap_001.csv`, `laps\lap_002.csv` and so on, one text file per lap, which a spreadsheet can open;
- the app's own lap files beside them, `laps\lap_001.colz` and so on, which are what Sim Coach reads.

Two things are never in the zip: the marker that says a drive is still being recorded, and the lock that says Sim Coach is using the folder. A zip you send therefore cannot claim that a finished drive was interrupted, and it cannot claim a folder.

A drive recorded by this version keeps its laps as the app's own record files and has no text file of its own. The text file of each such lap is written at the moment you press `Export`, so the zip always holds the lap as a readable table as well.

There is nothing to configure and nothing to choose: one click writes one file. Send it the way you send any other file — by mail, on a memory stick, through a cloud folder. The person who receives it imports it as described below, and their Sim Coach then holds the same drive.

### Export refuses a drive that is still being recorded

A drive that is being recorded now is not exported, because the file it is still writing would be copied half-finished. The page says:

> failed: 2026-02-01_1000_ams2_test-ring_f-hit-g1 is still being recorded; end the session first (End session on the page)

Press `End session` on the page (chapter 04), wait for the drive to be closed, and press `Export` again.

## A duel is not a drive

A **duel by file** (History → Duels by file, or *Duel by file* on a drive's page) is a single lap in
one file, not a drive: it never appears in History and never changes your best laps. On a drive's
page, *Duel by file* makes one zip holding the lap's facts and, if you tick the box, the lap's own
trace columns (distance, time, speed, pedals, gear, steering, positions and the lap's validity
flag). The browser saves it to your downloads and nothing is uploaded. On the other PC, *History →
Duels by file* checks the file before keeping it (`duels/` in the app folder, its unpacked trace in
`.cache/duels/`) and shows the gap to your own laps of the same car, track and layout and — when the
file carries the trace — where the time differs. There is no server and no account: a deadline in
the file is a date nobody enforces, the file can be opened and edited by anyone, and the numbers in
it are the sender's word — its checksum shows the trace arrived whole, and a checksum is not a
signature. *Forget this duel file* deletes the imported file and its unpacked trace from this PC;
the sender's copy is untouched.

## Import: a zip becomes a drive again

`Import session…` is the first button on the History page, above the All-time bests table. Rest the mouse on it and it says what it takes: `add a session zip made by Export, or one somebody shared with you`.

A click opens the file picker of your browser, which offers zip files. Pick the zip. While the app checks it the page says ` importing ` and the file's name, then one of two things happens:

- the drive is added, and the page prints one sentence and opens History a moment later:

  > imported 2026-02-01_1000_ams2_test-ring_f-hit-g1 — 3 lap(s), 9 file(s), 12.6 MB; it is in History

- the file is refused, and the page prints ` not imported: ` and the reason, of which the next section lists the ones you are likely to meet.

The new drive appears in History with its own block and opens in all four tabs exactly like a drive recorded on this PC. Its folder name is the name inside the zip, never the name of the file you picked.

The file goes from your browser to Sim Coach on the same PC, and no connection leaves your PC while it imports. It is unpacked into a temporary folder inside the Sim Coach folder, not into `sessions`. Chapter 16 says more about what the app does and does not reach.

### What Import checks before anything is written

Import is careful on purpose: a half-checked zip would put a folder in `sessions` that the pages could not open, or overwrite a drive you already have. All of this happens before the drive lands in `sessions`, in this order:

1. It reads the zip's list of files and refuses one that would write outside the drive's folder, a link, and a zip that breaks one of the limits below.
2. It refuses an archive that holds more than one drive, because `Export` writes one drive per zip.
3. It refuses a name that is already a folder in `sessions`.
4. It reads the whole zip and checks every file inside against its own checksum.
5. It unpacks the drive into a temporary folder and checks the copy.
6. Only when every check has passed does it move the folder into `sessions`.

Nothing appears in `sessions` before the last step, which is why the page can say "nothing was imported" and mean it.

The checks on the copy are these:

- `session.json` is there, and it can be read;
- it carries a `format_version`, so Sim Coach wrote the folder and nothing else did;
- it has a lap list, and every lap in it has a number;
- the format version is one your Sim Coach reads. A drive written by a newer Sim Coach is refused, and the reason inside the sentence is `this session was written with lap-file format 2; this build reads 1. A newer Sim Coach is needed for it.`;
- the drive's frames are in the folder: either `raw.csv.gz` or at least one lap file under `laps\`;
- the first line of `raw.csv.gz` and of every lap file is Sim Coach's own column header.

Three limits protect your disk:

- the zip file itself may be at most 2 GB;
- it may unpack to at most 4 GB;
- it may hold at most 20,000 files.

A zip that breaks one of them is refused before it is unpacked. The app's own words for the two size limits are `larger than any session`, and for the file count `more than any session`.

### The refusals you may meet

Every refusal is one sentence, and almost every one begins with the name of the file you picked; the two that do not are marked below. The ones you are most likely to see:

- `notazip.zip: that file is not a zip (File is not a zip file); nothing was imported` — the file is not a zip archive. Pick the `.zip` file itself, not a folder or a shortcut to it.
- `<file>: this is not a Sim Coach export: no session.json inside it (an export made by the Export button always has one); nothing was imported` — the zip is a zip, but it does not hold a Sim Coach drive.
- `<file>: this zip holds 2 sessions (monza, sebring); Export writes one session per zip, so nothing was imported — unzip it and import them one at a time` — somebody unpacked several drives and zipped them together. Unzip it yourself, then zip each drive's folder on its own, or import them one at a time.
- `<file>: a session called 2026-02-01_1000_ams2_test-ring_f-hit-g1 is already in the sessions folder; nothing was imported and the session already there was not changed` — a folder with that name is already in `sessions` on this PC, including a drive recorded since this window started, which History does not list yet. Import never overwrites, renames or merges. Delete the drive you have first if you really want the zip's version (see below).
- `<file>: the zip is damaged (2026-02-01_1000_ams2_test-ring_f-hit-g1/laps/lap_002.csv fails its checksum); nothing was imported` — the archive is incomplete. Copy or download it again.
- `<file>: the zip would unpack to 5.0 GB, larger than any session (at most 4 GB); nothing was imported` — the archive claims to unpack to more than 4 GB.
- `<file>: the zip holds 21,000 files, more than any session (at most 20,000); nothing was imported` — the archive holds more files than any drive.
- `that file is larger than any session; nothing was imported` (no file name in front) — the zip itself is over 2 GB; the app stops reading it as soon as the count passes the limit and removes what it had written.
- `<file>: no raw.csv.gz and no lap file in laps/, and the app lists only sessions that carry their recording — nothing was imported` — the folder has no frames. A drive opened and ended before a lap landed is like this; there is nothing in it to open.
- `<file>: raw.csv.gz is damaged or not a Sim Coach recording (<the reader's reason>) — nothing was imported` — the stream cannot be read.
- `<file>: the zip tries to write outside the session folder (<name>); nothing was imported` — a member of the zip has a path that would land outside the drive's folder. An export never does this.
- `<file>: the zip carries a link (<name>); a Sim Coach export never does, so nothing was imported` — a zip member is a symbolic link, which an export never writes.
- `no file arrived — pick the session zip again` (no file name in front) — the browser sent no data at all. An empty file gives this sentence too. Pick the file again, and if it is empty, copy it again.

Two more are worth naming because they are not the zip's fault. `<file>: could not move the session into place (<reason>); nothing was imported` means Windows refused the last step of the import, moving the checked folder into `sessions`. One possible cause is another program that has the folder open; close it and try again. `<file>: could not read the zip (<reason>); nothing was imported` means the file could not be read off the disk at all.

### What Import never does

It never overwrites a drive, changes one, or adds the zip's laps to a drive you already have. It never puts the folder in `sessions` before all its checks have passed. It drops two files from the archive if a hand-made zip carries them, `session.inprogress` and `session.lock`, and says so in its sentence with `(session.inprogress, session.lock left out)`. It never sends your files anywhere.

## Delete session: what goes

`Delete session` beside `Export` removes the whole drive. It asks first, with a box drawn on the page that names the drive and what will go:

> Delete the whole session 2026-02-01_1000_ams2_test-ring_f-hit-g1?
> This removes the folder: 3 lap(s), 12.6 MB freed. It cannot be undone.

![History: the confirmation that appears after Delete session is clicked.](../images/09-history-delete-confirm.png)

*History: the confirmation that appears after Delete session is clicked.*

`Cancel` closes the box and nothing happens. `Yes, delete` carries it out. When it is done the drive's block is replaced by one line:

> deleted 2026-02-01_1000_ams2_test-ring_f-hit-g1: 3 lap(s), 12.6 MB freed

Removing the drive removes, in one go:

- the drive's folder and every file under it, which is the drive itself;
- the drive's own folder in the store, `.cache\facts\`, and the stored verdict about the drive, so that no stale answer is left for a folder that is gone.

Sim Coach also drops what it held in memory about the drive. A few small records of the Session tab's panels stay in `.cache\series\`; nothing reads them once the drive is gone, and a restart cannot bring the drive back.
While a drive is being recorded, its `Delete session` button is greyed and resting the mouse on it says `recording now`. If a delete is asked for anyway, the app refuses it and the drive stays. The line under the drive's buttons starts with `not deleted: ` and names the drive, followed by the reason:

> this session is being recorded right now (its in-progress marker is present)

or, when another window of Sim Coach is using the folder (the number is the one Windows gives that running copy),

> Sim Coach pid 12345 is using this folder



Deleting a drive cannot be undone. The only way back is a zip you exported before the delete, imported again.

## delete single laps: what goes

Under the two buttons, the closed line `delete single laps (3 laps)` (`(1 lap)` for a one-lap drive) opens the drive's lap list, with a tick box on every lap. Tick the laps to remove and press `Delete selected laps`. The page asks first:

> Delete lap(s) 1, 2 from 2026-02-01_1000_ams2_test-ring_f-hit-g1?
> Their lap files and their rows in raw.csv.gz go, and the analysis is rebuilt without them. It cannot be undone.

A lap delete removes three things:

- the lap's own files, `laps\lap_001.csv` and `laps\lap_001.colz`;
- the lap's entry in `session.json`;
- the lap's rows in `raw.csv.gz`, when the drive has a stream. The stream is rewritten without them, into a new file that then takes the old one's place, so a half-written stream can never be left behind.

`session.json` also keeps the numbers of the laps you deleted, under `deleted_laps`, so that a later rebuild of the folder cannot bring them back by working them out again from the stream.

Then the page reloads, scrolls to the drive, opens its lap list and prints the result:

> deleted lap(s) 1, 2: 8.0 MB of lap files freed, 1 lap(s) left

The drive itself stays, with its other laps, and its analysis is made again without the deleted ones. A lap delete cannot be undone either.

### What a lap delete refuses

Each refusal is printed under the lap list. All but the first start with `not deleted: `, followed by the sentence below.

- Nothing ticked: `tick the laps to delete first`.
- Every lap of the drive ticked: `that would delete every lap; use Delete session instead`.
- A drive being recorded: `this session is being recorded right now (its in-progress marker is present)`.
- A damaged `raw.csv.gz`: `raw.csv.gz is damaged, so a lap cannot be removed from it safely: ` and the reader's sentence about the damage. Rewriting the readable part of a damaged stream would throw the unreadable end away, so the app refuses rather than guess.
- A `session.json` that cannot be read: `session.json cannot be read (<reason>), so nothing was deleted`.

## The automatic clean-up of old drives

Sim Coach removes the **invalid laps** of old drives by itself, so the drives do not keep growing with
laps you would never compare against: out-laps, in-laps, crashed laps, laps cut by track limits and
every other lap History prints as invalid.

- **Which drives:** a drive **older than six months**. Once all your drives together take **5 GB or
  more**, the limit drops to drives **older than 7 days**. A drive's age is the date and time in its
  folder's name.
- **Which laps:** exactly the laps History prints as invalid. The valid laps, the drive itself and its
  best lap stay.
- **When:** once at every start of a window, in the background, before the warm-up. The window records
  and serves its pages as usual meanwhile. When two windows start together they take turns: the
  second waits for the first to finish before it looks.
- **How:** with the same delete as `delete single laps`, so the drive stays readable, `session.json`
  keeps the numbers under `deleted_laps`, and the drive's analysis is made again without the laps.

It leaves three kinds of drive alone, and says so in its log:

- a drive whose laps are **all** invalid — removing them would mean deleting the drive, which only you
  do, with `Delete session`;
- a drive that is **being recorded**;
- a folder whose name carries **no date**.

**The first time** it removes anything, it first copies what it removes — the laps' files,
`session.json` and the drive's stream if it has one — into a folder named
`thinning-first-run-<date>` inside `sim-coach-backups`, beside the Sim Coach folder (for example
`D:\sim-coach-backups` when the app is in `D:\sim-coach`). Look through it if you like, and delete it
yourself when you are satisfied. Later runs delete directly.

Every start prints one line about it in the console (chapter 04), and every run is written to
`thinning.json` in the Sim Coach folder: when it ran, the rule in force, how many drives and laps it
cleaned, the space freed, and any drive it left with the reason.

## Getting a deleted drive back

A drive you deleted can only come back from a zip of it made before the delete. Export the drives you might want again, and keep the zips somewhere else — another disk, a cloud folder, a memory stick.

To bring one back, press `Import session…` and pick the zip. Import refuses the name of a drive that is still on this PC, so to replace a drive with an older copy, delete it first, then import the zip. The copy you import is measured again from its own files, so its numbers are rebuilt rather than restored from anything stored on this PC.

## Back up everything, and restore it on another PC

The `Back up and restore` link at the foot of the front page and of History opens the page for it.

**Back up everything** writes one file into the `backups` folder inside the Sim Coach folder, named after the moment, for example `sim-coach-backup-2026-12-19_071500.scbackup`. It holds every drive, the stored answers, the exports, your settings and the corner names you added. The file is read back and checked before the page says it is done. Plan for about the size of your drives on the disk. The file is on the same disk as Sim Coach, so copy it to another one: a backup on the disk that fails is lost with it.

- While a drive is being recorded the backup is refused; end the session first.
- A drive that was left unfinished is not in the backup, and the sentence names it. Start Sim Coach once, which repairs it, then back up again.
- **Check** reads a backup again and says whether every file is whole.

**Restore** puts everything back with each file's exact time, so nothing has to be worked out again. It needs an empty `sessions` folder: on a PC that already has drives it refuses and changes nothing. On a new PC, install Sim Coach, copy the file across and paste its full path under **Restore from another file**. Corner names that came with that Sim Coach stay as they are. Pair your phone or tablet again afterwards, because its token is never in a backup.

Do not unpack the file with a zip program. The drives would be there, but their exact times would not, and Sim Coach would work out every answer again.

The same three actions exist as commands, run in the Sim Coach folder:

```
.venv\Scripts\python.exe -m core.backup backup
.venv\Scripts\python.exe -m core.backup verify <file>
.venv\Scripts\python.exe -m core.backup restore <file>
```

## If an import or a delete fails

Both actions report their failure on the page.

- An import that fails prints ` not imported: ` and the reason, and adds no folder to `sessions`.
- A delete that fails prints `not deleted: ` and the reason under the drive's buttons, and the drive's block stays on the page. A delete the app refused leaves the drive exactly as it was.

When the app has no sentence of its own for a failure, the line reads `not deleted: HTTP 500` or `not imported: HTTP 500`. That number means the app met something it could not explain, and it is the only description you will get on the page. After a failed import your files are as they were. After `not deleted: HTTP 500` on a whole drive, part of its folder may already be gone, for example when Windows would not let one file go: reload History to see whether the drive is still listed. Try once more, and if it keeps failing, chapter 17 has the steps.
