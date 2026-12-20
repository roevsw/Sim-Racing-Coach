# 06. The History page

History lists the drives that are on your PC. One block stands for one drive, and a drive is one recorded folder: one car, one track, one layout, from the first frame to the end. History is where you find an older drive and open it, see your best lap on each track, free space on the disk, send a drive to somebody, and bring a drive back.

This chapter goes through the page from the top down. What Export, Import and Delete do to your files is chapter 13.

## Opening History

The page Sim Coach opens with shows the drives recorded since this window started. Under them stands the line `History — 7 session(s) on disk`: the number counts every drive folder Sim Coach found on your PC, and a click opens History.

If this window has recorded no drive yet, that page carries a sentence instead:

> No drive yet in this run. Start AMS2 and drive — recording begins on its own. Older sessions are in History.

Click the end of it, `Older sessions are in History.`, and you are on the same page.

History carries the opposite way back: `← back to this run`. It returns you to the page with the drives of this window.

![The History page: the All-time bests table and one drive.](../../media/history.png)

*The History page: the All-time bests table and one drive.*

The picture shows the middle of the page: the All-time bests table and, under it, the block of one drive. On your own page the `Import session…` button stands above the table, and one block follows another for every drive; the parts named below are the same on both.

## A drive you have just recorded is not here

A drive appears in History only after Sim Coach has been started again. Those drives stay on the page that opened with the app, and History leaves them out on purpose: that page grows while you are on track, and History is the shelf of finished drives.

So if you record a drive and go straight to History, its block is not there. That is not a loss. Close Sim Coach, start it again, and the drive is in History with all the others.

When History has nothing to list, it says so in one sentence:

> Nothing here yet: every session on disk belongs to this run.

You see that sentence on a fresh installation, and you see it when every drive on the disk was recorded since this window started. In the app's sentence, "this run" means this window: the copy of Sim Coach you are looking at.

## What every page of Sim Coach carries

The top of History is the same as the top of every other page: the name with the version beside it, `Sim Coach v0.4.10`; the line that says what the recorder is doing, which starts as `checking…` and then says what the source sees (chapter 04); the `End session` button and the `Hide invalid` button; the three colour squares at the right; and the motion switch. Chapter 07 describes all of them once, and chapter 04 explains `End session`.

The body of History starts with the `Import session…` button, which the front page carries as well. What `Hide invalid` does on this page, and what `Import session…` does, are described below.

## All-time bests

The first table on the page is headed `All-time bests`, and one line under the heading says what the table is:

> the quickest whole lap you have driven on each track, in the car you drove it — the date opens the lap

A row of this table is one car on one track in one layout, and it holds the quickest lap you have driven in that car on that track, in the conditions named in the row. The columns are `track`, `car`, `PB`, `driven`, `conditions`, and a last column with no heading that holds the lap number, `lap 2`. `PB` is the page's short word for that quickest lap, and the caption above explains it in full.

The table keeps one row per car, track and layout, the quickest first. A layout shares the track's cell and stands beside it in grey. The `driven` column carries the date and time of the drive the lap came from, and `conditions` the weather the lap was driven in, for example `dry`, or `—` when the drive does not state it.

Both the time and the date are links. Either one opens that very lap, on the Report tab of the drive it came from. Use it to see how the best lap was driven, not only that it was.

## One block per drive

Every drive gets its own block. The heading of the block is the track, with the layout beside it in grey; the heading is itself a link that opens the drive's page, which chapters 07 to 10 describe. When the drive's `session.json` does not name the track, the heading reads `unknown track`.

Under the heading stands one grey line with the drive's facts, in this order: the car, the car class, the game, the date and time, the drive's best lap, and the name of the drive's folder. One drive's line reads:

> F-HIT G1 · F-HIT · AMS2 ·
> 2026-02-03T10:00:00Z · best 1:41.517 · -7.583 s vs the PB then · 2026-02-03_1000_ams2_test-ring_f-hit-g1

Read it in pieces.

- `F-HIT G1` is the car, `F-HIT` its class, `AMS2` the game. A drive that does not state a class shows `class unknown` instead.
- `2026-02-03T10:00:00Z` is when the drive started, in UTC — the `Z` at the end means UTC, so add or subtract your own offset to get the clock on your wall.
- `best 1:41.517` is the quickest lap of that drive that can be counted: a whole lap, a timed lap, and a valid one. A drive with no such lap shows `best —` instead.
- `-7.583 s vs the PB then` is how far that best was from the best lap that existed when the drive was made. A minus sign means the drive beat it. `then` is the point: the app compares a drive with the drives that were already on disk, so a faster lap driven tomorrow does not change what this drive was measured against. A drive with nothing earlier to compare against shows no gap at all rather than a zero.
- The last item is the drive's folder name, the name you also see in `sessions\` and in the address of the drive's page. Chapter 15 explains the folder.

When a drive's laps were driven in more than one set of conditions, the line spells out a best for each of them, separated by `·`.

## The badge beside a heading

A heading can carry one small badge.

`new best` means the drive's best is quicker than the best of every earlier drive in the same car, on the same track, in the same layout, and in the same conditions. Rest the mouse on it and the page says what it beat: `quickest yet in this car on this track and layout: dry/cool`. The first drive on a track is never a `new best`, because there was nothing to beat. A quicker lap in different conditions does not take the badge from the other conditions, because the two cannot be compared.

The other badge is `updating`, described below.

## The order of the blocks

The newest drive is at the top, and the oldest at the bottom. The order comes from the name of each drive's folder, which begins with the date and time of the drive, so a page reloaded tomorrow lists the same drives in the same order.

## Export

Every block has a button marked `Export`. Click it, and the page says `exporting…` beside the button while it works, then `exported 1253 kB to ` and the path of the file it wrote. The file is one zip holding the drive's folder, and it lands in a folder called `exports` inside the Sim Coach folder.

Export needs a finished drive, and chapter 13 gives the whole rule, the contents of the zip and the sentence the page prints when the drive is still being recorded.

## Delete session, and the space it frees

Beside `Export` stands `Delete session`, and beside that button the space the drive takes on the disk, for example `frees 12.6 MB`. The number is the size of every file under the drive's folder, measured when the folder last changed.

`Delete session` never deletes on the first click. It draws a box on the page itself, with the folder's name and what will go:

> Delete the whole session 2026-02-01_1000_ams2_test-ring_f-hit-g1?
> This removes the folder: 3 lap(s), 12.6 MB freed. It cannot be undone.

The box has two buttons, `Yes, delete` and `Cancel`. `Cancel` closes the box and nothing happens. `Yes, delete` turns into `deleting…` and the drive goes. The block of the drive is then replaced by one line saying what went, for example `deleted 2026-02-01_1000_ams2_test-ring_f-hit-g1: 3 lap(s), 12.6 MB freed`. In the confirmation the space is always in MB, however small the drive is, while the line beside the button uses kB for a small folder and MB or GB for a large one.

While a drive is being recorded its `Delete session` button is greyed, and resting the mouse on it says `recording now`. If a delete is asked for anyway, the app refuses it with a line that starts `not deleted: ` and names the reason, and the drive stays.

Deleting a drive cannot be undone, and it takes the drive's stored answers with it. Chapter 13 says exactly which files at which moment.

## The space Sim Coach takes

The last line of History, just above `← back to this run`, says how much of the disk Sim Coach's files take, and how much is still free:

> Disk: drives 668.8 MB (144) · store 67.3 MB · exports 49.9 MB · 264.0 GB free on D:

* **drives** — every drive folder in `sessions\`, with the number of drives in brackets;
* **store** — the `.cache\` folder of answers the app has already worked out (chapter 15);
* **exports** — the zips written by `Export`;
* **free** — what is left on the disk that holds `sessions\`.

Every number is counted from the files themselves, the same way as the space beside `Delete session`. The line fills in a moment after the page appears: adding the files up takes a fraction of a second, and the page does not wait for it. If the disk cannot be read, the line says `Disk use could not be read:` and the reason. The line only shows the numbers; nothing is deleted from it.

The `drives` number is the one the automatic clean-up watches: once it reaches 5 GB, the invalid laps of drives older than 7 days are removed at the next start, instead of only those of drives older than six months. Chapter 13 explains the clean-up.

## delete single laps

Under the two buttons every block carries a closed line, `delete single laps (3 laps)` (or `(1 lap)` for a one-lap drive). Click it to open the lap list of that drive. The list stays closed until you open it, so a page with many drives stays short.

The list has one row per lap, with a tick box at the left of each row (the box is read aloud as `lap 2`). The columns are `lap`, `type`, `time`, `validity` and `size`. `type` is the lap's kind: `timed`, `out` for the lap that starts in the pits, or `in` for the lap that ends in them. `time` is the lap's time, `validity` says whether the lap counts, and `size` is what the lap's files take on the disk, for example `799.4 kB`.

Tick the laps you want to remove, then press `Delete selected laps` under the list. With nothing ticked, the page answers `tick the laps to delete first` and waits. With laps ticked, it asks first:

> Delete lap(s) 1, 2 from 2026-02-01_1000_ams2_test-ring_f-hit-g1?
> Their lap files and their rows in raw.csv.gz go, and the analysis is rebuilt without them. It cannot be undone.

After `Yes, delete` the page reloads, scrolls to that drive, opens its lap list and prints one line saying what went, for example `deleted lap(s) 1, 2: 8.0 MB of lap files freed, 1 lap(s) left`.

Three refusals are worth knowing here, because each one prints its reason on the page, under the list, after the words `not deleted: `:

- A drive that is being recorded now: `this session is being recorded right now (its in-progress marker is present)`.
- Every lap of the drive ticked: `that would delete every lap; use Delete session instead`.
- A drive whose `raw.csv.gz` is damaged: `raw.csv.gz is damaged, so a lap cannot be removed from it safely: ` and the reader's own sentence about the damage. The reason is simple: rewriting the readable part of a damaged stream would throw the unreadable end away.

Chapter 13 explains what a lap delete removes from the disk and why the numbers of deleted laps stay in `session.json`.

## The words in the validity column

The validity column uses the app's own short sentences, and the same ones appear on the Report. A lap that counts reads `valid`. A lap that does not usually starts with `invalid – ` and names the reason; a lap that has no reason on file reads just `invalid`. The reasons you will meet:

- `invalid – track limits` 
- `invalid – the game invalidated this lap` 
- `invalid – pit entry`, `invalid – pit exit` 
- `invalid – warm-up / out-lap` 
- `invalid – crashed (inferred)`, and `invalid – crashed, restarted` when the session was restarted inside the same lap 
- `invalid – restart` when the session started again inside the lap 
- `invalid – paused (the recording stood still for 2054 s)`, with the app's own count of the seconds, or `invalid – paused (the recording stood still)` when there is no count 

A SimHub lap whose validity nothing states reads `validity not known` rather than `valid`. It is not a mistake in the drive; it means the window that recorded the lap had no verdict to report.

## While the warm-up is rebuilding a drive

Sim Coach keeps its answers about each drive in a store on the disk, and after a start a background warm-up rebuilds them for drives that changed or that came from an older installation. While that runs, History still lists every drive, and it says what is going on.

A drive whose answers are being rebuilt carries the badge `updating` beside its heading, and resting the mouse on the badge says `the background pass is redoing this drive’s answers`. Above the list, one line reports the warm-up as a whole, in one of three forms:

- `updating 12 of 96 drives` while the warm-up is working through the drives and owes answers;
- `preparing 3 drives` while the warm-up has not reached the drives this page found;
- `3 drives show answers from an earlier version; they are redone when the app next starts` when no warm-up is running at all.

When none of the three lines is on the page, nothing on it is waiting to be rebuilt. You do not have to wait or reload: the numbers are right when the warm-up has finished, and the next visit shows them.

## Hide invalid on this page

`Hide invalid` hides the invalid laps of the lists on this page without changing any analysis: the laps stay in the drive, and one click brings them back. On History the laps it can hide are the rows of the `delete single laps` lists, so a page with no invalid lap shows a greyed button reading `no invalid laps here`. With invalid laps present, the button reads `Hide invalid`; after the click it reads `Show all (2 hidden)`, and the top line adds `— 2 invalid lap(s) hidden, one click away`. The choice is remembered in the browser for the lists.

## Import session…

The first control in the body of the page, above the All-time bests table, is `Import session…`. It takes a zip that Export wrote — your own, or one somebody sent you — and adds the drive to `sessions\`, where it then appears in History like any other drive. Rest the mouse on the button and it says what it accepts: `add a session zip made by Export, or one somebody shared with you`.

Clicking it opens the file picker of your browser, which shows zip files. While the app checks the file the page says ` importing <the file's name>…`, and when the check has passed it prints one sentence, for example `imported 2026-02-01_1000_ams2_test-ring_f-hit-g1 — 3 lap(s), 9 file(s), 12.6 MB; it is in History`, and then opens History. A file that fails the check is refused with a sentence that says why, and nothing is added.

The whole list of what Import accepts and refuses is in chapter 13.

### Whose drive it is

The `driver` field beside the button is for a drive somebody else drove. Type their name before you import, and their laps stay out of your all-time bests, your ideal lap, your progress table and your career. Leave it empty for a drive of your own; a drive that was shared with a name on it keeps that name.

Every drive's block has the same field with a **Save name** button, so you can name a drive later, or empty the field to make it your own again. When one drive was recorded twice, natively and through SimHub, the name goes on both recordings, and the page says so. The name is kept in a small file beside the drive, `driver.json`; the recording itself is not touched.

## Career

The `Career` link at the foot of the front page and of History opens a page about all your driving: the distance, time, laps and days, three pictures drawn from your own counted laps, a calendar of the year, and your top tracks and cars with the best lap on each. It counts whole, valid, timed laps only, and a drive recorded twice counts once. Drives with another driver's name are left out, and the page says how many.

**The collection** draws every counted lap of the chosen track as a small drawing of the line the car drove, in the order driven. The stronger the ink, the quicker the lap; the one accent-coloured outline is your best. Click a drawing to open that lap. With more than 160 laps of one track the grid is drawn smaller so they all fit; each one is still a drawing of that lap and a link to it. A lap whose recording has no positions (a SimHub window with no native recording beside it) keeps its place and is left empty, and the page says how many.

**The mountain** draws your best counted lap as a landscape: the height of the road along the lap, shaded by the speed recorded there, with the track's corner names where the corner-name table is anchored to the layout. The height comes from the native recording; when the best lap has no height the picture is a sentence, not a made-up shape.

**The staircase** shows every time you beat your own record over your counted laps of the track as a step down, with the date of the drive and how much quicker that lap was.

The year strip marks every driven day of the year; the driven months are drawn below it in full, so a year with driving in two months does not leave ten empty grids on the page. Choose a track with the links above the collection when you have counted laps on more than one.

**Preparing, saving and printing.** The page is drawn from a small snapshot kept in `.cache\career\` under the state root (chapter 15), keyed on the drives on disk and their names: nothing is read from a lap file while the page is drawn. The first visit after a change says the page is being prepared and the snapshot is built in a background process (a few seconds on a large pool); every visit after that reads the one file. While a drive is being recorded nothing is worked out: the page shows the last snapshot and says when it was made, and newer drives are added when the drive has ended. **Save picture** writes one drawing as an SVG file in the colour mode you are using; **Print** prints the page on paper. The three colour modes, the motion switch and the 375-pixel phone width work as on every other page.

## Duels by file, Leaderboard and badges, and Driver profiles

At the foot of History, beside Career and Back up and restore, **Duels by file** opens the duel page:
open a duel file another driver sent you, and see the duel files already on this PC (chapter 13).
**Leaderboard and badges** opens one table per car, track and layout — your best counted lap and each
named driver's best as their own rows, with the gap to the quickest row — and the badges your own
counted laps have earned: the first counted lap, 10, 100 and 1,000 laps, each track's first clean
lap, PBs beaten and a streak of days driven. Each driver's laps are compared only with their own, so
a friend's quicker lap is never your best; both parts can be switched off on that page.

If you write your own name on your drives, say so once at **Driver profiles** in the footer, under **Your own name**: a
drive with that name then counts as yours, like a drive without one.

**Driver profiles** (off until you turn them on at **Driver profiles** in the footer) put a one-click
switch bar under the title of every page. The owner — drives with no name — is always one profile;
each name you add is another, and its History, Career page, best laps, ideal lap, progress and
automatic clean-up count only that profile's drives. A drive recorded while a named profile is active
gets the name beside it when its folder is created; switching or editing profiles never changes an
existing drive, and turning profiles off gives back the pages exactly as they were. History says how many drives
of other drivers it does not show, and the **Driver profiles** page lists the names that are in no profile, with a button to add
them.

## When the page takes a while

On a PC with many drives, History can take a moment. If a click on a link has not produced the page after about 0.6 seconds, a small note with a wheel and the words `reading your laps…` appears at the bottom of the window while the browser waits. It never blocks the mouse, and it goes as soon as the page arrives, when you press Escape, or after 20 seconds at most. A page that arrives quickly never shows it.

## A drive that is not on the page

Two kinds of folder never reach the list, and both are worth knowing before you go looking for a missing drive.

The first is a folder that is not a drive: it has no `session.json`, or it has one but no lap file and no `raw.csv.gz` either. Such a folder is what an empty session leaves behind — opened and ended before a lap landed — and the app does not count it as a drive.

The second is a drive whose `session.json` cannot be read at the moment the page is drawn. That block is skipped and the rest of the page is drawn normally, so one unreadable drive never takes the whole page down. If a drive you know exists is missing, start Sim Coach again and look once more; if it is still missing, chapter 17 has the steps.
