# Changelog

## 0.4.10 — a satellite picture for every driven track, spoken cues, driver profiles, duels by file, a leaderboard

*Version note: 0.4.10 follows 0.4.9. No stored drive record is rebuilt: on the rig, all 169 stored answers are taken
over as they are. The Career page's snapshot is made once more, a few seconds in the background, because its days
are now the PC's own.*

**A picture under the line, for every track.** The Lines tab has a *Picture* choice, remembered per track: **Aerial** where
a free source exists, **Satellite**, **Your picture** and **None**. Aerial pictures are sharp enough to see the kerbs: the
Rheinland-Pfalz DOP20 for the Nürburgring and Emilia-Romagna's flight of 2022 for Imola, both with pieces at 0.2 m a dot that
are drawn over the whole-lap picture as they come into view, and USGS NAIP Plus for Laguna Seca and Sebring. Satellite is EOX
Sentinel-2 cloudless 2025, about 10 m a dot, as every free satellite picture of the whole world: good for the whole lap, soft in a
corner, and the map says so. For Monza nobody allows a copy of their aerial picture on a PC. Every button says the source,
its licence and the size before it is pressed, and a picture is downloaded once. Once it is there no text stands beside it: the
source is named on the picture, and how it was placed is on the picture page. On the rig the 24 h Nordschleife's 270 pieces took
24 s and 33 MB, Imola 6 MB, Laguna Seca 1.6 MB and Sebring 1.8 MB.

**The line finds its own place on the map.** A layout without a measured place is fitted from the lap's own shape to
the OpenStreetMap line of the track, or refused in a sentence. On the rig's native laps of all nine layouts driven so far
the line lies within 1.0 to 2.0 m of the mapped track at half the places.

**Spoken cues (off by default).** **Turn the voice on** works with one press, and **Hear the voice now** reads a
sentence at once. Windows' own voice says the lap time and its gap to the comparison lap,
whether the lap was under or over the target, and *Out of the pits*. A cue starts only in a quiet moment, is dropped when none
comes within four seconds, and is cut off when the car brakes or turns hard for a second. It is said as a driver would
say it, *seven thirty seven point five, point four slower*, so that it is finished before the first corner. Of two open windows the one that
reads the game speaks. A cue counts as spoken when the voice has read it to the end; what went wrong is on the run
page. Measured on Windows 11: the voice is ready in half a second, and one look at the car takes 0.1 ms, four times a
second.

**Driver profiles on one PC (off by default).** Add a name at **Driver profiles** in the footer, and a bar under the
title switches between people with one click. Each has their own History, Career page, best laps, ideal lap, progress and
clean-up. A drive recorded while a profile is active gets its name when its folder is created; a drive already on disk is
never changed. Give your own name there and drives that carry it count as yours. Drives whose name is in no profile are listed there. If the list of profiles cannot be read, the
clean-up of old laps does not run.

**Duels by file.** One valid timed lap in one file, for another driver: the gap to their own laps of the same car, track
and layout, and where the time differs. No server: a deadline is a date in the file that nobody enforces, and the numbers are the
sender's word. A file somebody else made is read with limits on its size, its entries and its text before anything is
kept, and never joins your drives or your best laps.

**Leaderboard and badges.** One table per car, track and layout with each driver on this PC, and badges from your own counted
laps, each with how it is measured. Both can be switched off.

**The Session tab's list of drives is folded.** *Progress — best lap per session* has one row a drive and filled the screen; a
click on its line opens it. The chart under it is as it was.

**The map names the corner it shows.** A press on another corner moved the map and left the first corner's name and loss
on it. And under *Time lost per corner* every bar stands on the same line; a long name had pushed its bar up.

**The second screen has the game's lap time.** It went on showing the app's own stopwatch, 445.626 s for a lap of 445.253 s
on the rig. About a second after the line it shows the time every page shows, and an invalid lap is no longer the best one there.

**The overlay has a finished lap at once.** It looked for the lap a moment before the recorder had written it down, missed
it, and looked again only when another file changed: 11 seconds after the line on the rig. It waits for the recorder's word
now, and on two replayed drives it had the lap about a second after the line.

**A pause is taken out where it happened.** The first moment after a pause still held the whole pause in the time-gap
curve: a spike of 16 s in a lap that ended 5 s behind. Two windows that open a drive in the same second now get a folder each; the second
one could stop recording. The Lines tab of a drive that SimHub recorded opens the lines of the same drive as the other
window recorded it, and says so: SimHub sends no positions. A page that is open while Sim Coach is started again loads
itself again, so it never shows an older version. When a lap finishes, Sim Coach's own page no longer loads itself again over something you have
changed and not saved.

## 0.4.9 — holes in a lap's positions, and a picture that is downloaded once

*Version note: 0.4.9 follows 0.4.8. No stored drive record is rebuilt. The kept ideal lines are drawn once more in the
background (`IDEAL_RULES_GENERATION` 3), because the road they may use was measured wrongly beside such holes.*

**A missing position is not the map's origin.** Where the reference lap had lost a moment, its missing position was
read as 0, and both the direction of the road beside the hole and the distance to it were wrong. On 46 native drives
of the rig, 34 had edges that changed, and those with an edge of the driven road more than 10 m out went from
12 to 4: one edge was 37.2 m out where it is 0.1 m now, another 33.0 m where it is 3.1 m. A point beyond the end of a
shorter reference lap was measured against that lap's last point, up to 363 m away; there is no number there now. The
offsets of up to four timed laps of each of those drives were hardly touched: 36 of 192,000 changed.

**The aerial picture is downloaded once.** Taking it off the map sets it aside on this PC, and putting it back asks
the map service nothing; a picture of the driver's own in between does not cost it either. A window that still shows the old
picture removes nothing when another window has changed it since. A picture file that another program holds stays where
it is, and what is left of a broken one can be cleared away on the picture page. The browser keeps the
picture as well, so coming back to the page no longer reads 5 MB again, and a zoom moves the picture instead of making
a new one. On the white and the grey page the picture looked washed out, because dimming let the page through: it has
a dark ground of its own now and looks the same in all three modes, with a white edge round each line. Around the
picture the map keeps the colour of the page, on the light grey page too, where every drawing lay on white.

**Smaller.** The lines under the progress chart that say which two recordings are one drive are folded into one. In a
narrow window the **Track sheet** link stands above a drive's tabs instead of past the edge of the page. Links on
the dark pages are a light blue; the browser's own dark blue could hardly be read there. The grip circle's dots and
cross follow the colour mode, and the quickest lap's time in the progress chart no longer lies under the line. A drive's
folder is no longer left locked when the disk was full at the moment it was claimed.

## 0.4.8 — corrections to the new pages after their first check on the rig

*Version note: 0.4.8 follows 0.4.7, and 0.4.6 to 0.4.8 reach the rig together. No stored record is rebuilt and no
version constant moves. On the rig's first drive with it, about 12 minutes, SimHub logged no error from the Sim Coach
overlays; the two logs before it held 52 and 54.*

**Settings survive.** Saving one target lap time wrote the whole file again even when it could not be read, and
every other target was gone; one added byte-order mark was enough. A target or a friend's choice is now saved only
over a file that was read in full, a file held by another program is asked for again, a save that Windows refuses
is a sentence, and **Back up everything** takes both files.

**A driver's name is text inside a page's script as well.** Choosing a friend's lap puts the name of an imported
drive into the Graphs and Lines scripts; a name holding `</script>` could have run as code there.

**The Career page leaves a drive alone.** Opened while driving, it started a build of the whole history and looked
through every drive once a second. It now shows the last numbers and their time, and starts nothing. A build that
was stopped, or could not write its answer, no longer leaves *Preparing* on the page for ever. The saved picture of
the collection drew every lap a thousand units wide, over the others; each stands in its own cell now. The staircase
climbed with every record although the page calls them steps down; it goes down now, and runs on to the last lap.

**The picture under the line.** A download that broke off half-way was kept as a success; its length and its end are
checked now, and it cannot be sent on to another address. The sentence states how well this lap fitted, not the
number measured once for the track, and a lap that does not fit is refused. The button is offered only for a layout
whose fit is measured. A phone's photo stored on its side is measured as it is shown. Removing asks once.

**The gap on the overlay.** No gap is worked out on the first lap of a drive, whose clock does not count from the
line (the second screen had that rule already). The corner block took the reference lap for the driver's own last
lap when both carried the same number in different drives. The card says **VS FRIEND** when that is the reference.

**Smaller.** **Save this report as one file** shows its sentence when the report cannot be saved. The problem report
leaves out the whole of a folder path with spaces in it. With a drive open and AMS2 quiet in a menu, the page says
`paused in a menu · the drive stays open`, and choosing another track there closes the old drive again. The release check
(`python -m installer.release_check --scripts`) opens the pages again: since 0.3.36 they refused the name it used.

## 0.4.7 — the aerial picture under the line, the target lap time, a friend's lap, the offline report and the problem report

*Version note: 0.4.7 follows 0.4.6 and adds no stored-record change: no version constant moves
(`RULES_VERSION`, `DRIVE_RULES`, `DRIVE_VERSION`, `FACTS_VERSION`), nothing is written into a
drive's `session.json`, and installing rebuilds 0 drives.*

**The aerial picture under the line.** The Lines tab can draw a real picture of the track
underneath the driven line. For the Nürburgring, **Download the aerial picture for this track**
makes one WMS request to the Rheinland-Pfalz survey office's DOP20 service (20 cm, licence
dl-de/by-2-0, the source named on the picture), keeps the image and its licence record in
`.cache/satellite` under the state root, and every later view works offline. The line, its colour
and the brake, turn-in, apex and exit marks stay on top in the map's own camera; the picture is
dimmed to 40 % by default with a dim slider and a **Show the picture under the line** switch (both
remembered), and the map is today's plain drawing when it is off. Where no free picture is listed
(Monza, for example), or for any track, the driver loads a picture of their own on the picture
page and marks three places on it and on the line; the picture is fitted from the marks (residual
printed in metres) and kept in the same cache. No Python image library was added: the bytes are
served to the browser and the image size is read from the PNG/JPEG header. The line sits on the
picture by the track's measured fit (median 1.62 m over the Nordschleife part the OpenStreetMap
relation covers) and the Grand Prix loop, which the relation does not cover, is placed by the same
rigid map and named as an extension of the fit.

**The target lap time.** The driver can set one target lap time per car, track and layout —
a plain form at the foot of the run page, kept in `target-times.json` under the state root
(never in a drive), cleared or switched off without losing the numbers; bad input is a sentence.
The second screen shows **target lap** and **gap to target** (signed, ahead in green, behind in
red, projected from the ideal lap; the last lap's own gap underneath), both in **What to show**
and on by default. The overlay feed carries a `target` block (projected gap from the reference
lap, last gap, a sentence whenever nothing can be projected) and the SimHub plugin publishes
`TargetTimeS`, `TargetTimeText`, `TargetGap`, `TargetGapText`, `TargetLastGap`,
`TargetLastGapText`; the corner card grows to 305 × 369 with a `VS TARGET` line and the signed gap.
The plugin source and the dashboard were regenerated; the DLLs still need `simhub\build.bat` on
the Windows PC, as every plugin change does.

**A friend's lap as the reference.** A drive imported with another driver's name can be
chosen — per car, track and layout — as the reference on **Graphs**, **Lines** and the **overlay**:
one control under the lap tick boxes lists every whole valid timed lap (`laps.pb.qualifying`) of
the named drives for that car, track and layout. The graphs' gaps, waterfall and map, the lines'
offsets, gain map and replay, and the overlay's reference lap and corners are then measured against
the friend's lap (drawn and named in its own colour); the choice lives in `friend-reference.json`
under the state root; a missing, unreadable or no-longer-valid lap is a sentence, never a silent
swap. The owner's all-time bests, ideal lap, progress table and clean-up do not change.

**The drive's report as one offline file.** **Save this report as one file** on the Report
tab (and on the phone report) saves one self-contained HTML file for the chosen lap — inline CSS
and SVG, no external URL, no server needed — with the lap table, the best and ideal laps, the
tips, the costliest corners and the best lap's speed/throttle/brake chart, the three colour modes
and the 375 px layout; it opens on any phone or computer from the file alone. The numbers come
from the same builders as the page; a drive still recording is refused with a sentence and a
failed build is a page that says so, never a file.

**A problem report as a file.** A new **Problem report** page (`/diagnostics`, linked in the
footer of every page and on Backup) builds one plain-text report from the app's own state —
versions, Python/OS/packages, pool counts (drives folded, laps recorded and counted, folders that
could not be read), recorder and sweep state, overlay feed health, backups, clean-up log and the
recent error lines the app already keeps — shows the whole text first, and **Save report** writes
it to `problem-reports\sim-coach-problem-report.txt` in the app folder. Tokens, pairing addresses,
certificates, folder and file paths and user names are left out on purpose and re-checked; nothing
is sent anywhere.

**Studies.** `docs/reference/track-edges-study.md`: the driver's own laps give a driven corridor (median 2.18 m,
limit 3.2 m), not the track's edges; the mapped outline stays the better source. Manual chapters 01, 07, 08, 09,
10, 11, 12, 15, 16 and 17 follow the new pages.

## 0.4.6 — the Career page's three pictures, the overlay's units, and the game-is-not-running line

*Version note: 0.4.6 follows 0.4.5 and adds no stored-record change: no version constant moves
(`RULES_VERSION`, `DRIVE_RULES`, `DRIVE_VERSION`, `FACTS_VERSION`), nothing is written into a
drive's `session.json`, and installing rebuilds 0 drives.*

**The Career page draws three pictures from the driver's own counted laps.** *The collection* draws
every counted lap of a track as a small drawing of the line the car drove, in the order driven —
stronger ink is quicker, the accent outline is the best lap, and a click opens that lap (with more
than 160 laps the grid is drawn smaller so they all fit; a lap with no recorded positions keeps
its place and is left empty and counted). *The mountain* draws the best counted lap as a landscape:
the height of the road along the lap, shaded by the speed recorded there, with the track's corner
names where the corner-name table is anchored to the layout; a SimHub recording has no height, so
the native window of the drive is read and a lap with no height is a sentence, never a filled-in
shape. *The staircase* shows every time the driver beat their own record as a step down with the
date and the gain. The page's calendar now draws the driven months in full with a compact
twelve-month strip above them, instead of twelve grids where most are empty. The page is drawn
from a snapshot kept in `.cache/career/` under the state root (keyed on the drives' files and
their driver names), built in a process of its own on the first visit, at the end of the warm
sweep and at the end of a session — no lap file is read while the page is drawn. *Save picture*
writes one drawing as an SVG in the chosen colour mode and *Print* prints the page; the three
colour modes, the motion switch and the 375-pixel width work as everywhere else. The page uses
the existing rules (whole, valid, timed laps only; two windows one drive; another driver's drive
left out and counted).

**The overlay's brake distance, corner distance and corner speed no longer vanish for 30 s.**
SimHub's formula language joins a unit to a number only when the number is turned into text
first: `round(x, 0) + ' m'` went to `Numbers.Add`, whose `Decimal.Parse` threw `Input string was
not in a correct format`, and SimHub stopped that text for 30 s each time. The three formulas now
format the number first (`format(round(x, 0), '0') + ' m'`), the corner card was regenerated and
its preview picture redrawn; the formula model (`tools/overlay/ncalc.py`, `expr.py`) now knows the
real `+` rule and fails on the old shape, so the expression deck catches it. The overlay plugin
itself is unchanged.

**The status line says the game is not running.** With AMS2 closed (or right after a restart, while
the memory block outlives the game) the line read `AMS2 · paused · error: stale`. A released memory
block now keeps no pause or pit state, a first sight of a frozen block is not taken for a live
game, and the page, the live page and the second screen say `the game is not running` in plain
words; a real error code still shows, and a game paused in a menu still says `paused`.

**Tests and references.** A new invariant deck (`tests/test_v046_invariants.py`) pins the frozen
version constants, the `session.json` and stored-record shapes, the single network module, the
absence of external assets, the adapter boundary and that reading a drive writes nothing into it.
The Windows clock-step test is now independent of the machine's tick. Manual
chapters 01, 02, 03, 04, 06, 07, 11, 15 and 17 follow the changed
wording and the Career page.

## 0.4.5 — the phone report beside a big history, one name for a whole drive, and a fuller backup

*Version note: 0.4.5 follows 0.4.4 and corrects what its first check on the rig found. No stored record is
rebuilt and no version constant moves: all 161 drives of the rig give the answer they gave on 0.4.2.*

**The phone report is worked out in seconds, and outside the window that records.** It summed the ideal
lap without the one look at the disk the other pages take: on the rig's 161 drives it was not finished
after 70 s. It takes that look now (`core.session.one_walk`), and the app's own listener has the report
built in a process of its own (`core/phone_report_worker.py`), as the ideal line already is while a game
runs. Measured with every drive in the pool: 2.85 s for the newest drive and 4.41 s for the largest, and
a 16 ms loop beside it was never late by more than 1 ms; built in the window, the same loop had been
held up for 348 ms.

**It follows the history, and it tries again.** A kept phone report knew only its own drive's files, so it
went on showing 7:22.497 as the ideal lap after newer drives had made it 7:13.657. It is worked out again
when any finished drive is added, changed, deleted or named. A report that failed once stayed failed until
Sim Coach was restarted; the page now tries again by itself. Its lap rows no longer run into each other at
375 px.

**A driver's name is the whole drive's.** A PC with SimHub records one drive in two folders. **Save name**
wrote the name on the one you clicked, and the other went on counting as your own best lap. It names every
recording of the drive now, or none when one cannot be written. A friend's drive from the same online
session as yours is told apart by its laps, so the name never lands on your own drive. A name counts at
once in both windows, an ideal line drawn from a drive that turned out to be somebody else's is not shown
any more, and naming a drive reads none again. A name file that cannot be read is said on the page and can
be put right with **Save name**. The career page counts your own drives only, and says how many it left
out; its list of drives recorded through two windows is folded.

**The backup holds the corner names you added**, from `analysis/data`. A restore never replaces a table this
install already has. A drive that was left unfinished no longer stops the whole backup: it is left out, and
the sentence names it. While a drive is being recorded no backup is made, and one that has begun stops. A
restore that cannot finish takes away what it had put in place, and a damaged backup is always answered
with a sentence.

**The tips on the phone are the newest finished drive's**, also while the next one is being recorded.

**The phone report has a link you can see.** It was one word inside the closed second-screen line of the
footer. **Drive report on your phone** stands at the bottom of every page now, and opens a code of its own
to scan. The driver box beside **Import session** is wide enough for its hint.

**A car left in the pits is no longer recorded by the SimHub window.** Going back to the pits puts AMS2 in
a state of its own, "in the menu, clock running", which SimHub reports as neither paused nor in a menu. The
bridge passed that on, so a car parked for 13 hours became one lap of 2,264,288 rows and 708 MB. The bridge
now reads the game's own state as well, with the rule the native window already had: anything but "playing"
is not driving. A pit stop made at the wheel is still recorded. This is in `SimCoachBridge.dll`, so it needs
the new plugin in SimHub. Drives recorded before are not changed.

## 0.4.4 — the phone app on the home screen, tips in plain words, the career page, backup and restore

*Version note: 0.4.4 follows 0.4.3 and adds the phone web app, the tips, the career page and backup
and restore. No stored record is rebuilt and no version constant moves; every existing drive answers
as it did.*

**The phone pages as an installable app (Android and iPhone).** The second-screen listener serves a
web app manifest (`/manifest.webmanifest`), three home-screen icons drawn from the app's own wheel
mark (`/icon-192.png`, `/icon-512.png`, `/apple-touch-icon.png`) and a service worker (`/sw.js`).
Open the https address on the phone and choose **Install app** (Android Chrome) or **Share → Add to
Home Screen** (iPhone/iPad Safari): the page opens standalone from the home screen. With the https
certificate the page shell, manifest, icons and wake clip are kept on the device, so the page opens
when the PC is unreachable; the lap numbers are never cached and always come from the PC. On plain
http the shortcut still works and the offline copy waits for the certificate. Every new route is a
read behind the token and the private-network rule; the pairing page and manual chapter 11 say how,
and chapter 16 adds the cached shell to the second screen's rules.

**Tips in plain words.** The Report tab opens with the drive's top three tips — the main mistake at
a corner in one sentence, what it cost and the laps it rests on — and clicking a corner name in
"every corner on this lap" shows one sentence for that corner. The same tips are on the phone at
`/tips` (read-only, same token) and at `GET /api/sessions/<id>/tips` (`?corner=` optional). Every
tip comes from the findings already stored in the drive's report: medium or high confidence and more
than 0.02 s lost; a drive with nothing that clears the bar gets no tips at all, and the page says
so. The text is a fixed phrase book (`analysis/tips.py`), the order is total and deterministic, and
no stored record changes.

**The career page.** `/career` totals distance, time, laps, days driven, tracks and cars from the
stored answers of every drive, shows a calendar year with each driven day shaded by its share of the
year's busiest day, the top tracks and cars, and links the best lap of each track to its report. Only
whole, valid, timed laps count (out-laps, in-laps, `link` roads and invalid laps are left out), a
lap is measured with the drive's own `lap_length_m`, and one drive recorded through two windows
(native and SimHub) counts once. A drive whose folder cannot say its car, track and layout is named
on the page rather than counted blind; a drive with no recorded length counts its laps and time and
is named under unknown length. The Run and History pages link to it.

**Backup and restore.** `/backup` (and `python -m core.backup backup|verify|restore`) copies the
driver's folder — every drive, the stored answers under `.cache/`, the exports and the overlay
settings — into one archive whose manifest carries each file's exact size, modification time in
nanoseconds and SHA-256, and each folder's time. Restoring writes those exact times back and checks
every drive's stored record against its files, so a restored PC reads the drives again instead of
rebuilding them. The archive leaves out the running process's lock and claim, temporary writes, the
warm sweep's claim and the phone pairing token and certificate (pair the phone again after a
restore), and names them in the manifest; a drive still marked `session.inprogress` is refused
rather than half-copied. Restore refuses to overwrite drives already there unless the command is
given `--replace`, and answers 409 while a background sweep is reading the folder. `backups/` is ignored by
git.

## 0.4.3 — a driver's name, the drive report on the phone, the track sheet, the progress chart

*Version note: 0.4.3 follows 0.4.2. No stored record is rebuilt and no
version constant moves; every existing drive answers as it did.*

**A driver's name on every drive.** A drive somebody shared is no longer part of the owner's pool: the
name lives in a `driver.json` beside the drive (never inside `session.json`, so no stored record is
invalidated), Import asks whose drive it is and keeps a name the archive already carries, and History
has a small *Save name* control to name or correct one afterwards. The all-time best, the ideal lap,
the progress table, the "new best" badge and the clean-up follow the drive's own driver, and a
SimHub window is only paired with a native recording of the same driver. A sidecar that cannot be read
is never silently treated as the owner's. A drive with no name belongs to the owner.

**The finished drive on the phone.** The second-screen listener serves a read-only `GET /report` (same
token, private addresses, no write route reachable): every lap with the best lap ★, the ideal lap
labelled estimated, the five costliest corners of a chosen lap against the best, and the best lap's
speed, throttle and brake as one inline SVG. `?s=` picks a drive, `?lap=` a lap. It is built off the
request path on one background thread and cached under the state root (cold 1.58 s on the 25 km
Nordschleife drive, warm 4 ms, cached request 0.50 ms median); it works with the game closed and has
the app's three colour modes. The pairing page and the app footer link to it.

**A printable track sheet.** `GET /session/<id>/sheet?lap=<n>` (a *Track sheet* link in the session
tabs) prints one A4 page per chosen lap: an inline SVG map (the lap's own x/z line, SimHub's map file
with z turned into the game's frame, or the OpenStreetMap relation anchored by the corner-name table,
with its attribution), every corner's name, brake point, gear and lowest speed — the Report's own
measurements — and the full-throttle stretches with a distance bar. Black on white under `@page`,
the three colour modes on screen. The Nürburgring 24 h layout (57 detected corners) prints on two
pages, 19 + 38 rows; `link` and in-laps are refused by the lap-type rule.

**A progress chart.** The Session tab's Progress table has a chart under it: one dot per drive, best
lap over time, **one line per set of conditions** (weather by colour, temperature band by dash, a
legend with counts), the quickest lap ringed and labelled ★. Every colour is one of the page's theme
variables; a checkbox hides the drawing and remembers the choice and never hides the table. A drive
with no readable date is named under the chart rather than placed at a guessed date.

**Overlay tools and tests.** The pit limiter's word now flashes while the limiter is on
(`BlinkEnabled` from SimHub's `PitLimiterOn`; `LIMITER OFF` holds still). The 18-column `trace` block
no longer drawn by any dashboard is removed from the overlay feed, the plugin's published names and
the tests, and the overlay payload is re-measured at 2 613 B widest. The overlay renderer resolves
SimHub's own Consolas and Segoe UI when the machine has them (`SIMCOACH_FONTS`, `%WINDIR%\Fonts`, …),
falls back to DejaVu and says which face it used. `python -m tools.overlay.make` writes the strip
through `tools/overlay/strip.py`, the overlay test decks match the designs that ship now (one
following map, rev-limit LED steps, the 640×64 strip with `ReferenceSpeedKmh`), and the list pictures
are regenerated.

## 0.4.2 — the map's LEDs, the strip's trace, and what the rig's check found

*Version note: 0.4.2 follows 0.4.1 and carries the three fixes the rig made to it. The recording is
untouched; the only change near it is a freshness question made readable (`tools/sweep_reasons.py`),
which reads and writes nothing on the recording path.*

**The map's dots are LEDs that step with the revs.** Their colour follows the engine speed against the
game's own rev limit (`MaxRpm`, or the car's SimHub red line when the game reports none): white under
80 %, blue from 80 %, yellow from 88 %, a red LED lit steady from 95 %, and **red, flashing** at the
limit and above. On the rig's best Nordschleife lap that is white 30 %, blue 21 %, yellow 25 %, steady
red 20 % and flashing 3.5 % of the lap, so every colour holds long enough to be seen. An upshift drops
the revs and the dots are white again; in the pit lane they alternate blue and yellow; a car with no
known limit keeps them white. Each dot is three 3.2 px items — a borderless body, a red LED over it, and
a white gloss — and the two markers move on top: the car white, the ghost **violet**, because amber
against the LED's yellow measured 1.01 : 1.

**One map that follows the track.** `Sim Coach map.djson` is one dashboard for every track, with 216 LED
slots (650 items). Sim Coach finds SimHub's own map file for the track being driven by its length, fits
the outline into the map and sends the dots; the plugin publishes them as `MapDot1X` … `MapDot216Y`. A
track SimHub has no map file for gets no dots. The per-track map dashboards of the first 0.4.2 build
are gone: delete their `Sim Coach map - <track>` folders from `DashTemplates`.
`python -m tools.overlay.make_map_overlay --follow` writes the dashboard.

**The strip is pedals and speed, as lines.** Its speed and gear numbers are gone. It is 640 × 64 and
eight items: three vertical pedal bars (clutch, brake, throttle) and five SimHub `ChartItem` lines, each
holding its last 150 points — the reference lap's speed at the car's own metre (violet, from the new
`ReferenceSpeedKmh`), the car's speed (white), and the clutch, brake and throttle. A `ChartItem` plots one
live value against time, so the reference line is the reference lap's speed *at the car's metre*, which
puts both speed lines on the same moments. `python -m tools.overlay.strip` writes it. The plugin still
publishes the 18-column speed trace (`TraceLive1`…, `TraceRef1`…) for a dashboard of one's own.

**The corner card lost two words.** `KM/H` and `GEAR` are off it — the numbers stayed where they were —
and the two 7.9 px labels that shared their size (`VS BEST`, `BRAKE`) are now fully opaque because the
rig's own fonts measured them under 4.5 : 1 at 88 %. The pit limiter's word does not flash yet.

**The browser's map draws the track from the first metre**, from SimHub's own map file for the layout,
thinned to 159 points within 0.89 px of the file's line, with the drive's own outline as the fallback
when there is no file. The title says which of the two is on screen. SimHub's map files hold AMS2's `z`
with the opposite sign, so the outline is turned into the game's frame before it is drawn: measured on
the rig, a native drive's path lay 68 m to 3.1 km off the outline as stored, and 3.6–28 m off it turned.

**What the rig's check found is fixed:** the install script's `%%~nD` (the rig's own fix) and a count
instead of the words "two dashboards"; `BaseWidth`/`BaseHeight` written as whole numbers from the
generator, not only in the file the rig corrected; the release gate skipping MSBuild's `obj` and `bin`;
`\n` line endings and Windows typefaces found when the machine has them; the overlay payload's budget
measured from its widest strings (3 231 B → pins at 4 096 and 5 120); the `SimCoachOverlay.csproj` this
time in the release zip; and the `from core import serve` fallbacks gone, so a window running as
`__main__` can never load a second server.

**Why a drive is worked out again can now be read.** `python -m tools.sweep_reasons` prints, for every
drive in the pool, which recording window it is, how many native recordings of its car and track sit
beside it, and the sentence the sweep gives for it — the answer to "why did it redo six old drives when
two new ones arrived", from the code rather than from a guess.

**What the drives take on the disk, at the bottom of History.** One line — `Disk: drives 668.8 MB (144)
· store 67.3 MB · exports 49.9 MB · 264.0 GB free on D:` — counted from the files themselves with the
same function the Delete confirmation uses. The page asks for it after it is drawn (`GET /api/storage`,
read-only, about 0.22 s on the rig), so History never waits for it (the line adds 0.5 µs to its build);
a disk that cannot be read is said in words. The numbers only: no button, nothing deleted from the line.

**Old drives lose their invalid laps by themselves** (`core/thinning.py`, the driver's rule). A drive
older than six months loses every lap History prints as invalid; once the drives together take 5 GB or
more, the limit is drives older than 7 days. It runs once at each start of a window, in a background
thread before the warm-up, so recording and the pages never wait for it, and two windows take turns.
It removes laps with the same delete as "delete single laps", leaves a drive being recorded and a drive
whose laps are all invalid untouched, keeps a copy of what its first removing run takes in
`sim-coach-backups` beside the app folder, and writes every run to `thinning.json`. Measured on the rig's
144 drives: invalid laps are 299 MB of 669 MB (45 %); compressing the lap files instead would save 6 %,
because they are already compressed, so that was not built.

**The overlay no longer goes blank with "your best lap ever" chosen.** With that reference the overlay
reads every earlier drive of the car and track, and each drive's answer listed the whole pool again: on
the rig's 144 drives one build of the overlay's plan took 500 s and 525 s, and the map and the gap showed
nothing meanwhile. The build now takes one look at the disk (`one_walk`, History's cure of v0.3.31):
3.24 s measured, and 0.07 s once the drives' answers are in memory. And the app's overlay builds its next
plan beside the refresh, not inside it (`Feed(background_builds=True)`): a lap change keeps the
drive's current values on screen until the new plan replaces them, where a refresh that waited left the
overlay without values for 8 to 11 s at a lap line on the rig's drive. A new drive never shows the
previous drive's plan, one build runs at a time, and a build that fails keeps the values, says so in the
overlay's note (`… could not work out its overlay values after the last change: …; what is shown is from
before it`) and in the answer's `health` block (`build_error`, beside the new `building`), and is tried
again after 30 s. On the rig's next drive the plan took 4.3 s to build and no stall longer than 5 s was
logged.

**The second screen opens in a window of its own on this PC.** The footer's **Second screen** button, and
on this PC the pairing page's address, its **small live page** link and **Open a kiosk window**, open the
live page as an app window of Chrome (or Edge): no tabs, no address bar, 520 × 1024, apart from the
window the app is in, to be moved to another monitor. The address on the pairing page was a plain link,
so the live page became one more tab. A live window that is already open is brought to the front and no
second one opens, and a window that cannot be opened, or that Windows did not bring forward, is said
beside the control. The pairing page asks through the listener's second route that is not a read,
`POST /window`, with the locks of `/forget`: a POST, from this PC, with the token; the footer asks the
app (`POST /api/second-screen/open`, the app's own page only). Each opens this run's own `127.0.0.1`
live page and nothing a request names. On a tablet or a phone the addresses stay plain links. Two apps
on one PC (the native window and the SimHub one) give their live pages one title, so a click in one
while the other's live window is open brings that window forward.

**The Nordschleife tourist layout counts its laps right.** On that layout the finish is not the start: a timed
lap ends at 19,090 m of 20,817 m, the game's lap counter moves there, and the distance starts again 1.7 km
further on. The recording is cut at both, so every stretch back to the start was listed as an invalid lap of
21 to 25 s, and every real lap read `the rows cover 92 % of the lap, not a whole lap`: a drive there had no
best lap, no ideal lap and nothing for the overlay to compare with. Such a stretch is now a `link` (`not a lap
– from the finish to the start`): not valid, not invalid, not compared and not hidden by **Hide invalid**. It
is recognised from the rows — it begins at least three quarters of the way round with the car driving, no row
of it lies before that place, and the game does not accept it — never from a track's name. Over the 762 laps
of the rig's 155 drives the rule names the 8 links and nothing else, and every other drive's answers are what
they were. How far a timed lap runs is written as `lap_length_m` in that drive's `session.json`, and only
there; whole laps, the ideal lap and the overlay's reference are measured against it, and the Graphs end
there. On the link the overlay and the second screen show no gap. `python -m ingest.links` lists the drives
recorded before this, and `--apply <backup folder>` corrects their `session.json` after copying it.

**A new track closes the old drive sooner, and the page says so.** A new track or car has always started a
new drive, but the old one stayed open until the car moved on the new track. A paused game that names
another track for 3 s now closes it; another car still waits until it is driven. For two minutes the run
page and the second screen say `track changed: a new session started` (or `car changed`).

**The Progress table shows each drive's best lap, on one layout.** The Session tab's table read the raw lap
list of each drive and looked at the track but not at its layout. On the rig's 155 drives it named another
best lap than History for 13, its quickest Nordschleife "lap" was a 196.168 s piece of one, and the 25.4 km
and the 20.8 km layouts stood in one column. It now prints the best lap History prints, for this car, track
and layout, does not count a link as a lap driven, and has a new drive in it at the next visit.

**The overlay's gap is right against a lap with a pause in it.** The reference lap's clock ran on while the
game was paused, and the live lap clock does not: 25 of the rig's 271 comparable laps hold more than a
second of pause (up to 23 s, and once 44 minutes), and against such a lap the gap and the ghost were wrong
by that much from the pause on. The pauses are taken out by the rule the lap times are measured with. Two
SimHub laps that begin with a leftover row of the lap before had a reference of two points; that row is now
left out. Over the 271 laps the reference clock now ends within 0.45 s of the lap time, except on one old
lap whose stored time has its own 16.8 s pause in it.

**An empty folder is deleted even when another program is reading it.** A SimHub frame published while the
track loads opens a folder of one row, and the close deletes it. On the rig on 2026-12-17 another process had
that folder's `session.json` open at that moment; Windows refuses to delete an open file, so the delete
removed the rest and left `session.json`, and the folder stayed in History. The close now tries again for
about 1.75 s. A folder still there after that gets a `session.discard` file, the run page says so, and the
next start deletes it after checking again that it holds no lap and fewer than five rows. The background
work that follows a close now starts only for a folder that stays, so it no longer reads a folder that is
being deleted.

**A lap that stops before the line is written as an in-lap.** On 2026-12-18 the car was returned to the pit
box half way round the Nordschleife 24h layout while it still rolled at 20 km/h. The distance jumped back to
the box, which closed the lap, and the test for a restart asks for a car standing still, so `session.json`
called the half lap a valid timed lap of 3:58. The live lap list called it timed too, and the second screen
takes its last and best lap from that list. The pages had always shown it as an in-lap. A lap whose
distance jumps back from a place short of 95 % of the lap is now written as an in-lap: in `session.json`, in
the live lap list, by the start-up repair of a drive that was cut off, and when an older drive is rebuilt
from its `raw.csv.gz`. The game's own valid flag is kept. A finish that is not the start (Nordschleife
tourist) is not a jump back, so its laps stay timed.

Of the 40 such laps recorded between 2026-11-29 and 2026-12-18, 31 were deleted with the History page's
own lap delete, after a copy of their drives was made. Nine are kept, and the pages show them as in-laps as
before. Eight are in six drives that the tests read, or where the lap after them is read differently
without them: with lap 1 of the Imola drive of 2026-11-30 gone, its lap 2 became the drive's first lap and an
out-lap. The ninth is kept because its drive's old `raw.csv.gz` is damaged and the delete refuses to
rewrite a damaged stream.

## 0.4.1 — the overlay the driver asked for: no plates, the pits, a map and a ghost

*Version note: 0.4.1 follows 0.4.0 and carries the six fixes the rig made to it. The recording is
untouched: nothing on the frame path changed except the pit reads in the shared-memory reader, which
the frame-cost deck covers.*

**No background at all.** Both corner layouts lost their four glass plates: what is left is the words
and two thin marks. The type is three quarters of what it was, the readings are 88 % opaque and the
three warnings are not, and readability over a bright sky rests on a one-pixel dark outline around every
run rather than a box behind it. The outline was chosen by measurement, not taste: the same white text
over the photographed bright frame reads 1.00–2.30 : 1 with a shadow alone and 4.56–13.55 : 1 with the
outline. The whole table — 260 runs, two backdrops, six states of the world — is
`tools/overlay/contrast.md`, and `tests/test_overlay_design.py` fails if any run drops under its ratio.
The cost is items: 146 and 155 per layout instead of 22 and 23, which is inside what the driver's own
dashboard asks SimHub to draw.

**The pits.** A plate says where the car is (`PIT LANE` / `PIT BOX`) and whether the limiter is on
(`LIMITER ON` amber, `LIMITER OFF` red), from SimHub's own `IsInPitLane`, `IsInPit` and `PitLimiterOn`.
Sim Coach's own feed also reports the pits now — `mPitMode`, `mPitModes[]` and bit 3 of `mCarFlags`
(`CAR_SPEED_LIMITER` in the header), read from AMS2's shared memory and verified against the rig's own
196-frame capture in the pit box — and the page says which of the two sources is speaking.

**A map, the car on it, and a ghost.** `Sim Coach map.djson` draws the track outline from SimHub's own
map file for the layout (`PluginsData\Automobilista2\MapRecordsCloud\<track>-<layout>-<length>.shtl`,
12 696 points), so it works from the first metre, before any lap of this drive exists. A white dot is
the car and an amber one is the reference lap at the same lap time — the delta drawn instead of
printed. The plugin page chooses the reference: this drive's best valid lap (the default), the previous
valid lap, or the all-time best for this car and track; and a switch uses the quickest complete lap even
when the game called it invalid, with the overlay saying so.

**The gear flashes, and only where the data supports it.** At the rev limit (`Rpms > MaxRpm`, or
SimHub's own `CarSettings_RPMRedLineReached`), and on a gear that did not take (neutral, clutch out,
rolling) — measured on the one drive the development copy carries twice: 777 and 792 bursts over eight laps at
the limit, and exactly two gears that did not take, both on lap 4. **Not** for grinding: there is no
field for it in SimHub's plugin API or in AMS2's header, and no flash is drawn for one.

**Speed in whole km/h**, so a stopped car stops flickering between decimals.

**The plugin.** SimHub's log now carries a line when the plugin's state changes instead of one per ask
(25 926 lines from one drive became a handful); a request waits up to 1000 ms for its answer instead of
the poll period; the page says *"Sim Coach has no value yet for:"*; both dashboards ship the list
picture SimHub shows; and `simhub\install-overlays.bat` copies the dashboards, their metadata and their
pictures into `DashTemplates\<name>\`, which is the route that works — Dash Studio has no import for a
`.djson` file.

**Everything that draws is generated and tested.** `tools/overlay/` writes both corner layouts
(`python -m tools.overlay.make`), draws them (`python -m tools.overlay.render`), measures their contrast
(`python -m tools.overlay.contrast`) and evaluates every expression in them; a catalogue of the
expression forms and what each means is `docs/reference/overlay-expressions.md`, and a deck of 2 400
tests checks every formula of every shipped file in six states of the world.

## 0.4.0 — a page in SimHub, and an overlay that can say what only Sim Coach knows

*Version note: 0.4.0 follows 0.3.36. The recording, the pages and every stored answer are unchanged;
this version adds a second window onto a drive and a way for that window to be told the truth.*

**A Sim Coach page inside SimHub.** A second plugin, `SimCoachOverlay.dll`, sits beside the recording
bridge and adds an entry to SimHub's left menu. `SimCoachBridge.dll` is untouched: the datagrams on
8766 and everything that reads them behave exactly as they did. The page shows whether Sim Coach is
answering and on which port, what the recording is doing, the settings (the address and how often to
ask), the wheel buttons, and every value the overlay can bind to — with the ones Sim Coach did not
send marked as such rather than hidden. The plugin asks Sim Coach for its values on one background
thread, at four a second, and its `DataUpdate` — the method SimHub calls on the recording's own
cadence — is one counter increment: no request, no parse, no string, no lock.

**The values only Sim Coach has.** `GET /api/overlay/state` answers one snapshot: the recording's
state, the lap and its clock, the delta to the quickest lap of this drive at this very metre, the
corner ahead by name with its distance, what the quickest lap did there (entry, slowest and exit
speed, gear, braking point) and what the last lap lost there. It is worked out by one background
thread twice a second into a plain dict, so a request never reads a lap file and never asks the
theory. The one block worked out per request is the car's: the gear, the neutral finding and the gear
warning, because a warning that waits half a second arrives after the corner; it costs one read of the
recorder's state, about 3 µs, whatever else a request copies. An unknown is `null` and a sentence,
never a zero and never the last value that was true, and a snapshot older than two seconds is handed
over marked stale.

**Two overlays for SimHub's Dash Studio**, built from one definition: a tower for the corner of the
screen (305×335) and a strip along the bottom (1010×136). Speed and gear come from SimHub itself; the
corner, the delta, the braking point and the state line come from Sim Coach. Every element is its own
dashboard item, so the driver places, sizes and switches off each one; an element whose value is not
known is not drawn at all, and when Sim Coach is closed the plates it feeds disappear while the game's
own numbers stay, with one plate saying which of the two is missing.

## 0.3.36 — the local fixes made on the rig (L23–L88)

*Version note: 0.3.36 is 0.3.35 plus the local fixes L23–L88, made and measured on the rig from
2026-12-09 to 2026-12-12 (L39 and L60 were taken out again, L74 was undone by L82). Each row — the files,
the cause, what was measured before and after — is in `rig-reports/FIX-LIST.md`. The version number is
shown on the page, in `/api/health` and in the window at start; no stored key uses it, so this version
reads no drive again.*

**Start-up and the warm-up stop repeating work.** Drives with no facts get their page record (L23); the
sweep looks at the sessions folder once per drive (L24) and does not rewrite unchanged ideal files (L25);
twin counts are out of the drive key (L26); kept ideal answers are keyed on a rule generation (L27); a
finished sweep is remembered (L31); the start-up adoption reads each store folder once (L35); old store
records are measured again only when the drive's own folder does not answer (L64); road bands survive
between drives (L79).

**Faster rebuilds and pages, with identical stored answers.** The warm-up's worker count is chosen at start
(L28) and its helpers keep each drive's Lines piece (L50); lap reads, the Report's detector, the splitter,
validity, the nearest-point search and the row scans work on arrays (L43, L46–L49, L53–L58); comparisons,
ideal answers, file sizes and the Session tab's measurements are kept (L29, L30, L32, L33); History is
built 3 s after a start (L63); the session list answers from the store (L71); lap-file listings remember
what they read (L75); a drive's track and car come from `session.json` (L36).

**Recording.** The game's own lap time is saved (L66) and, within 0.5 s of the app's, is the lap's time
(L67); the one-row SimHub session at every drive is gone (L68); the recorder waits on its stop event as
before L74 (L82); the warm-up worker uses Windows background mode only while a game runs (L40).

**The second screen.** Its ideal lap is built with one look at the sessions folder and kept for the drive (L65); a "no line" answer
is asked again only on a new lap (L83); until the drive has a timed lap of its own, the stored history's
ideal stands in (L85, status `ideal_from`). Confirmed on the drive of 2026-12-12 04:35.

**Safety and faults.** One writer at a time across processes (L51); a gone process is no longer read as
alive (L44); the lock's delete is retried (L45); reading `session.json` waits out the recorder's replacement of it, up to 0.1 s (L72);
Delete also removes the drive's store folder (L69); a page opened while a game runs has its `/ideal` line
built by a separate process (L77 — the Lines page itself still builds in the window, kept open by the
driver) and takes the one look at the sessions folder (L78); a person may accept a named change only
with `--drive` (L42); binary lap records state their own rows (L38); UTF-8 output and escaped help text
(L37, L41); paths outside the app folder are printed whole (L34).

**The ideal line's joins.** Where two laps' lines touch, the line no longer steps sideways: the gap is spread over the shortest run that bends no more than the road, quintic where that passes and cubic where it does not, named on the page (L86). The drawn lines are made again once.

**Security, before the repository goes public (L87).** The app answers only requests addressed to this PC, and accepts an action only from its own page, so another website can no longer delete, end or import anything; every name a drive carries is shown as text, never as markup; Import refuses a zip that would unpack to more than 4 GB or 20,000 files; a drive name cannot point outside the sessions folder. `start.bat` installs exact package versions with checksums (`requirements.lock`, L88), and `SECURITY.md` says what the app does and how to report a problem.

**Pages.** The Graphs hover box stands clear of the chart (L80).

**Tests and measuring aids.** CPU and work limits set to this PC on the driver's word (L59, L61); test
fixes for Windows process timing (L62, L73) and for pools changed by new drives (L84); a thread CPU log
and a wait A/B, both off by default (L76, L81).

## 0.3.35 — the install stops repeating itself, the screen keeps holding, and the tests name a command that runs

*Version note: 0.3.35 follows 0.3.34 — no number skipped.*

**The start-up that redid fourteen drives, and the ten it rewrote (item 1).** Two causes, both stated in
the code now. A record with **0 rows** beside a real `laps/lap_001.colz` was skipped by `recover_records`,
so `session.json` said `laps: []` and `inspect()` answered `repair` **for ever**; the rowless record is
listed as a lap (*"the record holds 0 row(s): nothing was driven in this lap"*), text laps by the same rule,
and `inspect()` never raises. And `rebuilt_moments` embedded the moment the repair read, so the same block
produced a different sentence on every start — **no clock in a stored sentence** (`MOMENT_NOT_KNOWN`), and
`rebuilt_live_at` is recorded once and never re-read (it had been read after the previous repair wrote it:
10:24:12.170Z was restart 3). The ten drives the rig had already rewritten are corrected once by
`tools/repair_moment.py --check|--fix`, read-only by default. A second start writes **not one byte** (size,
mtime and hash of every file), and a second sweep rewrites no verdict in either store.

**The drive's own container is the one store (item 2, your option A).** Verdicts were written only by a
lean read, and the only lean reads were a page with nothing stored and the pool-ideal pass — so the rig had
**1 of 86** and the development copy 43 of 90. The sweep now does one lean read per drive and keeps that drive's
verdicts; on the 90-drive pool, History answers from the containers alone in **0.27 s**, `--verify` says
**90 of 90, 0 differing**. The store is named by the drive's **identity** (folder name + `date_utc`), not by
its path string, so moving `D:\sim-coach` orphans nothing; an install **renames** the old path-hash folder
(record hashes compared before and after) under a lock that waits on the holder's own progress and gives up
only on a stall; the whole pool is adopted **before** the warm-up starts, so an early page cannot rebuild
what is about to be renamed; old folders of one drive are **merged**, with a donor's record taken only when
it is still the lap file's (a stale one is named and the lap measured again) and **the key each record was
stored under kept** — part eight's merge had written its donors' records under key `(0, 0)`, which no
reader matches to a lap. `tools/store_identity.py` reports by default (adopt, verify, and **cleanup**: empty
folders, synthetic test drives' stores, and donors whose every record is in the identity folder — never a
folder whose records are not accounted for, measured at 8 926 folders in 0.53 s).

**The second screen keeps holding, and says what holds it (item 3).** The app's own certificate was refused
by Python on Windows (`X509V3: INVALID_CERTIFICATE`) while `openssl` read it happily; the request is now
made from a **configuration file of the app's own** (`-config`), so a machine's `openssl.cnf` can no longer
add extensions, and the file is judged by **the call the listener makes** (`ssl.load_cert_chain`) — a
certificate nothing can serve is never reported as made, and the platform's own words land in the answer. A
lost wake lock is **asked for again** (on the sentinel's release, on `visibilitychange`, and on the poll's
tick); a clip is **never a hold on iPadOS or iPhoneOS** (the rig's iPad reported `clip` for five minutes
while it slept); the listener answers with the **newest** report per device (a sequence number, because two
reports inside Windows' 15.625 ms tick share a clock reading); and the `screen` row always says one short
line — `screen held — wake lock` / `screen held — video clip`, or what is missing — because a hidden row
cannot be read on the tablet.

**"This drive has no ideal" is an answer, and it is kept (item 4).** An empty answer had no identity to be
kept under (`answer_digest` is `None`), so `/ideal` walked the whole family on **every** ask — the rig's
63.82 s then 2.34 s, empty both times. The empty answer is now kept under the drive, its laps and its
**family**, and read before the theory; `""` is an answer too. `IDEAL_CHUNK_RULES` also names
`core/ideal_reason.py`, which it should have all along.

**The game leaving is said at 12 s, and a frozen section is not a process (item 5).** The native window
answered `True` whenever `$pcars2$` was mapped — and AMS2 leaves that section behind as a frozen snapshot
while our own mapping keeps its name alive, so the gone clock never started and its page said nothing. A
mapped section is evidence only while it has published a frame within `STALE_SECONDS`; after that the
process table answers. `_try_open` no longer clears the sentence it did not write (it wiped *"no new frame
for 2 s"* on every re-open), a window with no game at all keeps *"$pcars2$ is not published … Shared
Memory"*, and the gone clock now **survives the end of the session** — the rig read the sentence at 21–23 s
where the target is 12 because ending the session cleared the clock and started a second one. A **paused**
game keeps its session (`_reap_idle` was closing it after five quiet polls, which is what a menu looks like,
and the page's later end request then truthfully answered `"ended": false`); only the gone rule may end it.
A close with fewer than **five** rows and no finished lap is **not a drive** — the rig's `2026-12-09_1051_…`
had one row and no laps and History listed it. And the folder a paused game opens is answered: the bridge
stops sending in the menu, so no frame comes from it; what the rig saw is a session boundary, and the
one-row rule removes it.

**A Lines revisit calls no theory (item 7).** The ideal's identity and its contributing laps lived only in
the process's memory, so a new process could never find the kept chunk and `/ideal` walked the family every
time. They are now a **record in the drive's container** (`IDEAL`, lap 0, beside the verdicts), written by
the **sweep** and never by a first visit, keyed on this drive's `session.json`, its laps by size and mtime,
the modules that decide the answer, and a re-stat of every lap it was drawn from. Measured on the 16:04
drive: the Lines ideal half **26–28 ms → 4.0–4.1 ms**, first chunk byte-identical; `/ideal` revisit
**0.031–0.045 s with zero theory calls**. `tools/ideal_store.py --verify` names missing/stale/wrong and
`--fill` is the install path (8 of 8 on the converted pool).

**The store tells the truth about what it holds (item 8).** `facts_records.py` counts records whose span no
measurement could have made (a `0–0` span, which `migrate` wrote in v0.3.32–v0.3.34); one **25 km lap costs
55–79 ms** to measure again, so the start-up only **counts** them (printed every start, 0 or not) and the
**sweep** measures them — 93 ms → 5 ms for 90 drives inside one walk. A drive record now **names the twin it
used** and is redone only when a native window of its car/track/layout appears or goes; a record whose twin
count moved is *not fresh*, never *wrong*, and a page still answers with it. `store_identity.py --cleanup`
also takes a killed write's `*.tmp` older than an hour. And v0.3.33's 50 rewritten containers are explained
from the shipped code: v0.3.32 stamped records with its rule files' `[name, size, mtime]` list and v0.3.33
replaced that with `RULES_VERSION`, which its acceptance rule recognises where v0.3.32's list is neither
that nor v0.3.31's shape — every record failed on first read and was rebuilt with the 5-byte stamp, payload
identical (hence the exact 251 bytes). v0.3.34 and this release re-stamp nothing.

**What one new native window costs, measured.** The twin rule is a pool fact, so its price is a pool fact
too: on the 90-drive pool (50 native / 40 SimHub), the Nordschleife group is **40 native windows beside 30
copies**, so **one** new native Nordschleife drive marks **30 records not fresh** (nothing is deleted and no
page goes blank — `drive_state` says *not fresh*, never *wrong*), while a **swap** — one native gone, one
added — keeps the count at 40 and marks **nothing**. The redo is the sweep's: one of those 30 (25 389 m, 7
laps, 28 MB) costs **2.80 s** with its lap facts already stored — the state after any warm-up — so 30 of them
is ≈ **84 s** of background work (arithmetic from the one, not 30 timed end to end); with a **cold** facts
store the same drive is **97.84 s**, which is why the twin count is part of a key and not a rebuild trigger
on the page path. Read `facts_records.py`'s `twin … twins <stored> / <now> STALE` line for it.

**The tests: every covering file ships, one command runs them, and the budgets are numbers (item 6).**
`tools/rig_set.py --changed` used to **drop** 32 of 118 covering files to fit a ten-minute budget — a file
left out is a test that cannot fail; all of them ship now (135 files, 2 500 s of measured test time, **32**
load-marked tests), and one command runs the two arms, names every test that did not pass and needs no
`.git`: `python tools/rig_set.py --changed --from-file tests/changed-v0.3.35.txt --run --jobs N`. The worker
count is a **call-time choice** (`auto` by default): the covering list, the standing set and the smoke set
answer the **same** at `-n 6` and `-n 8` (measured on this list: 1 968 passed/59 skipped/2 xfailed and the
one red test below at both counts; after it, **1 970 passed/59 skipped/2 xfailed at `-n 6` in 8:14** on four
cores, then the 32 load-marked tests alone, **31 passed/1 skipped in 1:09**; smoke 23/23 with 0 differing
answers). The Windows CPU tick is handled by
batching a measurement to four steps of the clock it reads (recorded numbers unchanged here; 15.625 ms on
the rig); the real-drive fixtures are built **once per process** (`tests/shared_drives.py`; 52.18 s →
36.28 s on the six files); the isolation test reads a Windows `differences` line as a `Path`; the copied lap
goes into a `laps/` folder, which is what makes it a lap; and the smoke set's stale line is regenerated.

**A red covering run says where it broke, and the start-up race test names its store.** The one test that
went red twice in full runs named nothing: `run_pytest` captured pytest's whole output and
`run_with_answers` kept its last line, so the log held a test's name and a count. A red arm now prints the
run's own words and keeps its JUnit file. The failure was the adoption test's own store: the parent builds
its drives in `facts.directory()` — a module global a test in the same worker can leave pointed elsewhere —
while the children resolved the store from `SIMCOACH_STATE_ROOT`, so they adopted a different store: four
drives, `moved: 0`, *"nothing under the old name"*. Measured: the same drive moves **0** without the store
named and **1** with it; the child is handed the store now and `test_a_child_adopts_the_store_the_caller_named`
pins it. The same release makes the adoption lock's wait true to its own rule: `_progress` counted folders
carrying a `drive.json`, and a rename turns one such folder into another — same count — so a working holder
looked stalled and a waiter fell back to the 60 s timer. The holder now writes its own count into the lock
(`_AdoptLock.moved`), which is what "a holder that is working is waited for however long it takes" needs.

**Unchanged checks: pass.** The suite's own gates stayed green through the release: an ended session stays
ended, Export → Import, History on a quiet PC (3.5 ms warm on the development copy against the 1.0 s budget), the four
tabs from the stored record, and `tests/test_suite_budget.py`'s ten-minute arithmetic.

## 0.3.34 — the warm-up finishes, the screen is https, and the suite runs four at a time

*Version note: 0.3.34 follows 0.3.33 — no number skipped.*

**The warm-up that never ended, ended.** You saw 62 minutes after an install and about 27 on every start
after, twice. The cause was one constant: `DRIVE_RECORDS = 64` — a drive's page record was deleted oldest-
first once a 65th arrived, and your rig has **93 drives with laps**. So 93 − 64 = **29 drives were never
fresh**: every sweep wrote 29 records and evicted 29 others, and the next start redid exactly those. **And the 50 rewritten `facts.scb` are explained — measured, not guessed.** Your rig's install shrank
**49 of 50** containers, every shrink an exact multiple of **251 bytes** (2 to 28 units). That number is
the answer: v0.3.32 wrote a provenance **stamp of 256 bytes** into every record — the five rule files'
names, sizes and mtimes — and v0.3.33 replaced it with a rule version of **5 bytes** (`[1,1]`). So
*k* × 251 is *k* records **re-stamped**, and no answer was lost: the stamp is not a field of anything a
page prints. Reproduced here by building a store with v0.3.32's code and letting v0.3.33's warm-up touch
it: every FACTS and SCAN record survived, payloads byte-identical. What is *not* yet explained is why
those records were rewritten at all rather than adopted — v0.3.33's adoption rule should have kept them,
and on two drives here it did. That is why this release ships **`tools/facts_records.py`**: it prints every
record's kind, lap, stamp hash and **payload hash**, so the next install can say, per record, whether an
answer was recomputed, merely re-stamped, or dropped. Step 3 of RIG-STEPS uses it instead of sizes.

**A drive's verdicts live in its own container.** History used to build a verdict for every lap of every
drive on the page that asked — 178 M `_num` calls on your pool, the 114 s of v0.3.31 and the 56 s of a cold
page since. The verdicts are now records in the drive's own `facts.scb`, written by whoever first works
them out and by the warm-up, and `/history` reads them: measured on the development copy, first visit 39.19 s with 37
`classify_folder` calls, then **0.06 s with none**, on a 37- and a 111-drive pool. The two tests that held
this back were asserting the old slow behaviour (History reads 17 folders); they now guard that every
drive has a row, that each row's lap count and types are the answers', and that a restart rewrites no
container.

**https is the second screen, and it is what held your screen.** The muted video failed again on both
devices; the https route held for ten minutes on the iPad and on the phone. So the certificate is now one
**iOS accepts** — 825 days (iOS refuses anything longer), `basicConstraints CA:TRUE`, `keyUsage`,
`extendedKeyUsage serverAuth`, SHA-256, and a SAN carrying `simcoach.local`, this PC's address and
`127.0.0.1` — read back and checked rather than trusted, and **your hand-made certificate is read, not
replaced**. The trust step is real: `/setup.mobileconfig` is an Apple profile, so iPadOS offers "Profile
Downloaded" (a PEM never does), and `/setup.cer` is the DER for Android. https is the default wherever a
certificate exists; the clip stays as the fallback. And the page says **what really holds** — a wake lock,
a clip playing **unmuted**, or one line — instead of going quiet on a tap, and that state travels in the
poll so `/api/second-screen` reports it without asking you.

**The repair records the right moment.** `rebuilt_live_at` read 31 s late (22:58:17.866Z live against
22:59:03.968Z recorded) because the moment was taken *after* the restart had already written the file. It
is now read before anything in the new process touches `session.json`, and `rebuilt_moments` names it. The
native window's gone-game message now uses the same rule the SimHub window does — `connected: false` was
right at 10.1 s while the sentence still described moving a car that no longer existed.

**A bare `/ideal` answers before it builds.** On a drive with no ideal to draw it built the whole report
first and then answered empty — 2.36–2.51 s on the 16:04 drive on **every** ask. It asks whether there is
an ideal before building anything.

**The suite runs four at a time, and that is a measured command.** You approved `pytest-xdist` as a
test-only package, on condition that the suite be parallel-safe first. It was not: two tests bound **the
app's own 8787** and were green only because the listener walks twenty ports, so under workers a run
sometimes answered on a replay's port; a claim collision was a **child process outliving its test**; and
the isolation guard read one state root for every process. All three are fixed — ports from the OS,
children owned and reaped with a census that fails a test that leaves one, a state root per worker with
the app's *sources* compared by the controller at the end. Then the condition:
**three consecutive clean runs of the whole suite, 8:57 / 11:16 / 10:13, 2 203 passed**, against the serial
36:26 — and what it costs: **1.0–1.9 GB of resident memory a worker**, about 7.5 GB for four, so the
documented command is `-n 4` and not `auto`. `requirements-dev.txt` holds the runner and `requirements.txt`
is untouched: a fresh install of the app gains no package.

**The isolation guard stays strict, and the suite waits for the app instead.** The first version of this
release's fix excused every change under `.cache/` and `sessions/` while the app was writing — that is the
guard switched off over your real store exactly when a faulty test could damage it, and you were right to
refuse it. The rule is the opposite: the suite **waits** for the start-up warm-up for as long as it is making
progress — **no time limit**, printing `warm-up N of M drives` as it moves, because this build's first
warm-up rewrites every drive's container — **refuses to start** while a session is being recorded, and
refuses only when the warm-up **stops moving**; then it judges every write strictly. RIG-STEPS' test step says the same
before it says how to run anything.

**And the arithmetic you asked for:** the repeated work is **186 s of module-scope fixtures in 77 setups**
(97 s real drives, 71 s synthetic), measured by a tool that stays in the tree (`tests/fixture_costs.py`),
so it can be re-measured instead of re-argued. No shared cache: the measurement says rebuild is cheaper.

**Found by this release's own runs, fixed at their cause.** `test_history_cost.py` compared a cold arm against
a warm one and broke the moment workers changed what was warm — both arms are warm now, which is what the
test always meant. The xdist doc test pinned §9 by number while four new sections were being written into
the same file; it finds its section by title now.

**Not verified here.** Nothing was run on Windows. Your rig owes, in this order: the **second warm-up in
seconds with `of 0`**, and no `facts.scb` rewritten on a restart (step 2 and 3 — this release's first mark);
History's first visit after the install; **https on both devices with your own certificate kept**, the
iPad profile, ten minutes untouched (step 5); the kill test's `rebuilt_live_at` (step 7); the native
window's gone-game sentence (step 8); `-m rig` and then `-n 4` with the wall time and peak memory you
measure (step 10). The full suite here is **2 356 collected, serial green**; the `-n 4` run of the merged
tree and its memory are in this release's record.

## 0.3.33 — the screen holds, the answers are not rebuilt, the verdicts are filed — and what is still owed

*Version note: 0.3.33 follows 0.3.32 — no number skipped.*

**The screen, which was the thing you felt every drive.** v0.3.32 answered *"the page is not registered as a
video"* with a device setting, and you said what that was worth: *"this is a bad design … timeout is stupid
non working waste of time."* The fault was ours and it is in the clip: the 1,619-byte `/wake.mp4` had **no
audio track** (`ffprobe`: one h264 stream, 16×16, 1 fps), played **muted**, started with **no gesture** —
three reasons for a platform not to see playback. NoSleep.js's own source says what it does instead: its
clip carries an **audio track** (`mp4a`/`soun`, `A_VORBIS`), it is **not muted**, and its README requires the
call inside a user gesture. So: the clip now carries a **silent AAC track** (2,292 B), the first touch
anywhere on the page unmutes it (the track is silence), the page **re-plays it** after
`pause`/`ended`/`stalled` and on a watchdog that rides the poll's own tick, and `SLEEP_LINE` is gone — the
only line left is **"tap the page once to keep the screen on"**, shown while the page still needs that touch,
naming no device setting. The https route stays as the second way, and §2.3 of the second-screen reference is
now the whole of it: the one command, the `/setup.crt` download, the device's trust step.

**An install no longer expires every answer.** The rule versions, merged by hand onto this build's store:
`RULES_VERSION` instead of five files' sizes and dates, a checked-in fixture that fails the suite when a rule
changes without a bump, `core.session.stored_only` so a page serves what is stored (this build's, or the
previous rules' marked *updating*) and never computes beside a live sweep, the background redo with
*"updating N of M drives"*, and the hover prefetch. Measured here, on the two states the rig cares about:

| what | before | after |
| --- | --- | --- |
| History, empty store, sweep live (37 drives) | 114.69 s (the rig, v0.3.31) | **0.07 s**, 0 store writes, rows marked *updating* |
| an install over a filled store (8 drives) | 297.5 s of warm-up, every record rewritten | **0.1 s**, `of 0, done 0`, **0 of 16 store files moved** |

**The store and the reader.** The line a lap keeps is now the **integers the store holds**, built into points
only when something draws it (`Facts.line` unchanged for every existing caller, `line_arrays()` for a drawing
one): a full store read of the 37-drive pool went **222.5 ms → 106.8 ms**, with the per-lap digests
**identical** across every drive. And the sweep **converges**: a lap-less folder can never be given a drive
record, so it was `_needs_redo` at the start of every pass for ever — 26 of a 90-drive pool, which is why a
second sweep still cost 350 s. It is skipped now.

**The speed specification, answered rather than deferred.** The McMaster study and the ledger of every suggestion
(`docs/reference/mcmaster.md`) — Sim Coach is already at the browser-technique end of what the driver's model
site does: one document, all CSS inline, no image, no `<script src>`, fixed SVG. The gap is that a click
costs a render. The **Rust verdict** (`docs/reference/rust-verdict.md`, `tools/rust_verdict/`): a real
prototype, both twins built and checked bit-for-bit — one CSV cell costs **90.8 ns** through the app's loop,
24.9 ns through a Rust parser, and **1.4 ns** as the stored int32 column it already has, so a native part
would be slower than not doing the work; `rustc` **is** installed here, which the specification assumed it was not.
The **speed budget as tests** (`tests/test_speed_budget.py`): six budgets on CPU seconds with two `xfail`
targets that flip to `XPASS` when their work lands, and a test that refuses a budget over three times its
measurement.

**Two of your kill-drive findings.** `rebuilt_live_at` was always null — `restore_stats` never passed the
moment it had in hand — so the repair now reads `session.json`'s mtime **before** it overwrites the file and
files it. And a game that is gone now outranks an ended session in the message: `connected: false` arrived in
10.1 s and the sentence still described moving a car that no longer existed.

**Found by this release's own full run, fixed at their cause.** `make_certificate` spawned `openssl` with no
`creationflags` — on Windows that is a console window, and a window that takes the foreground pauses AMS2; it
now carries `CREATE_NO_WINDOW` and a verdict in `SPAWNS`. The standing set named a test the release had renamed
(`--measure --missing` merges and never removes), so 400 names were 399 tests and every run told you to run
`--select`, which is what wrote the name; `--select` prunes ids no test answers now. A sweep test counted
`lap_*.json` and found none after the store change; it asks the container and reads every lap back. And the
app's own pairing page told you *"the how-to has the one command"* while the how-to had none and still called
https "not built".

**What is NOT in this build, said plainly.** The second change — the **verdict stored in the drive's container**
and `/history` reading it instead of computing (first visit 39.19 s, second visit **0.06 s** in a fresh
process, 0 `classify_folder` calls) — is **built and not merged**: merging it breaks two page-accounting
tests in `tests/test_g15_page_speed.py` (History renders with **0 folder reads** where 17 are expected), and
a read-path change is not shipped on a guess. The patch is preserved. The same is true of
**`/api/sessions`**: with an empty store and the sweep live it is 104.7 s against History's 0.30 s, and the
obvious fix (`stored_only` around it) was measured **not** to work — the fix belongs inside `summary()`.
Both are the next release's first two items.

**Not verified here.** Nothing was run on Windows. Your rig owes, in this order: the **screen** on both
devices at their normal settings (§2.3 for the https route, or just the one tap), because that is the finding
your drive produced; the **install over the cache** — `.cache\facts` must not be rewritten when the rules did
not change, and History must be under 2 s at once; the sweep's **convergence** (a second `python -m pytest -m
rig` ~ same time, and `warm.priority.page` no longer redoing 26 drives); `rebuilt_live_at` on the next kill
test; and the gone-game sentence with a session ended from the page. The full suite is **2244 passed, 54
skipped, 0 failed** here; the rig set is **400 tests, 110.8 s of this machine's 600 s**.

## 0.3.32 — one container per drive, one read of a lap, a suite that fits in ten minutes — and what is *not* done

*Version note: 0.3.32 follows 0.3.31 — no number skipped.*

**First, what is not in this release, because you will look for it.** Your item 1 asked for **rule
versions instead of file dates**, so that an install stops expiring every stored answer. That work is
built and measured — and it is **not merged**, because it collides with this release's store change and
with the lap reader in the same two files, and merging nine hundred lines into the answer path at the
last hour of a release is how a wrong number gets shipped. It is preserved, verified, and it is the first
thing the next release:

* the version key is one integer (`RULES_VERSION`) instead of five files' sizes and dates;
* a checked-in fixture of answers fails the suite when a rule changes without the version;
* a page served with an empty store and the sweep live takes **0.10 s** and marks each row *being
  updated* — your mark was "install over the cache, restart, History under 2 s", and on the app's own
  path that is met.

Its conflict is the honest reason it waited: this release rewrote the store (below) and the lap reader,
and those two files are exactly the ones the version key lives in. So read this release as **the disk,
the reader and the suite**; the answer keys come next.

**The derived store: 717 files and 55 MB become 96 and 15 (`laps/factstore.py`).** Nine formats measured
on a 96-drive / 717-lap store, with files, MB, per-drive and all-laps read warm and cold, write per lap,
and the package each would cost:

| | files | MB | drive warm / cold | all 717 warm / cold | write / lap |
| --- | --- | --- | --- | --- | --- |
| v0.3.31: one JSON per lap | 717 | 55.4 | 37.9 / 45.8 ms | 1233 / 1381 ms | 0.87 ms |
| one JSON per drive | 96 | 57.2 | 36.7 / 37.4 | 1192 / 1244 | 9.95 |
| npz | 96 | 45.8 | 21.5 / 25.0 | 761 / 845 | 6.31 |
| npy memmap (padded) | 96 | 166.2 | 20.0 / 21.6 | 965 / 1106 | 1.12 |
| Arrow | 96 | 45.1 | 25.8 / 28.5 | 736 / 839 | 26.1 |
| Parquet | 96 | 17.5 | 27.3 / 28.5 | 890 / 957 | 35.9 |
| HDF5 | 96 | 47.3 | 22.2 / 25.5 | 823 / 934 | 1.40 |
| SQLite (one file) | 3 | 34.7 | 179 / 44.8 | 1324 / 1343 | 1.29 |
| **this release: `facts.scb`** | **96** | **15.5** | **17.9 / 21.4** | **560 / 589** | 1.83 |

Arrow, Parquet, HDF5 and SQLite each read **slower** than the format this app already has *and* cost a
package, which settles your "fewer packages" question: the container needs none. Migration is proved,
not asserted — all 717 records re-encode field for field, an unmigrated drive still reads, a damaged or
foreign-stamped record heals, and the pages were checked directly: the Report, Lines and Session of the rig's
11:34 drive are **byte-identical** before and after.

`decode_line` is **1,025 ms of the 1,233 ms** a full store read still costs (1,430 µs a lap, one Python
step per stored centimetre) and the container still pays 524 ms a lap building 6,044 line tuples. A lazy
`Facts.line` is the next lever and it is an API change, so it was not taken.

**One read of a lap, not three.** `facts.measure` read every lap through `timeloss.read_trace_csv`
(20,545 row dicts), rebuilt `raw` from those same dicts for the drivable check, and had `series` parse
the terrain channels out of the text again — then re-converted **26.9 million** cells although the store
already held them as floats, while `LapTrace.from_store` (v0.3.31) sat unused. One helper
(`timeloss.columns_of_lap`) now reads a lap's columns once: **92 → 58 ms a lap (−36 % CPU)**, a cold
15-drive Report **4.72 → 3.17 s** of CPU, and the answers are identical byte for byte (1.1 MB of facts
JSON compared).

**`/api/sessions` was 4.2 s warm and 186 s cold on 90 drives** — the address nobody had timed. It built
90 summaries outside the one walk, so each of the 90 walked the pool again: v0.3.30's History disease,
still on the API. Inside `one_walk()` it is **0.06 s**.

**The suite: a standing set of 400 tests in ten minutes, enforced.** Every test measured (2,232 tests,
2,594 s in four passes). `pytest -m rig` runs the set — 400 tests, **107 s here**, about 7.6 minutes on
your PC at its own 4.0× per-test ratio — and `tests/test_suite_budget.py` fails **by name** when the set
outgrows its budget, when a selected test has no measured time, or when it no longer equals a fresh
selection. It caught this release's own new test file exactly that way. `--changed REVS` names the tests
covering a release's changed files, so a release runs minutes and not hours; `slow` (54), `load` (17),
`windows-only` (7) and `rig` are registered in `pytest.ini` with `--durations=30`, and which test carries
which lives in `tests/markers.txt`. `pytest-xdist` is **costed, not installed** — your open question,
with the port/session/lock conflicts listed in `tests/RIG-SET.md`.

**The five Windows failures of v0.3.31 are fixed at their causes**, none of which was the app with your
data: `import pytest` missing in one file; a `\`+`/` path key in the isolation guard; `judge_starved`
reading a `waited_s` its run dict never had (the starved arm is now stopped when its own CPU proves it
never ran, and the sentence says it is a lower bound); `_child_cpu_s` for a killed-and-waited child; and
`_proc_state` reading `/proc` on Windows, which now has a Windows branch.

**This release's own full run found two faults in this release, and both are fixed at their cause.** (i) The
one command that mints the https certificate (`second_screen.make_certificate`) ran `openssl` with no
`creationflags`: on Windows a console program started that way gets a console window, and a window that
takes the foreground makes AMS2 pause itself — the rule this whole app is built around. It now passes
`no_window.CONSOLE_HIDDEN` (`CREATE_NO_WINDOW`, `0x08000000`) and carries a verdict in
`core/no_window.SPAWNS` (*by-hand*: nothing in the app calls it), so running it at the wheel cannot cost
you the window either. The flag is **not** the worker's set on purpose — `CREATE_NO_WINDOW` is ignored
beside `DETACHED_PROCESS`, which would have put the right flag in the source and nothing in the process.
(ii) The standing set named `test_the_listener_adds_one_thread_and_no_process`, which this release renamed
to `..._three_threads_...`; `--measure --missing` only merges, so the old id kept its seconds, stayed one
of the cheapest in its file and was selected — 400 names for 399 tests, and every run printed "run
`--select`", the command that wrote the name. `--select` now drops the ids no test answers (four, this
release) before it chooses, and `tests/test_suite_budget.py` proves a phantom is selected without that and
gone with it. Also fixed: the test that counted the sweep's records looked for `lap_*.json` — one file a
lap — and after the store change counted zero; it now asks the container and reads every lap back through
`facts.read`, the page's own read path.

**The second screen stops lying about the screen.** *"kept on — held by a muted looping video — plain
http is enough"* is gone: it was a statement about a video element, and both of your devices went dark
while it said so. The page asks the real Screen Wake Lock where a secure context gives it one, and when
it cannot hold the screen it prints **one line naming the device setting** — and nothing at all when the
hold works, because you were right that the mechanism sentence was taking space and telling you nothing.
The secure context that API needs is now written down end to end: §2.3 of
`docs/reference/second-screen-and-ddu.md` is the one command that mints the certificate, the download that
installs it on a device once, and what changes after that — the app's own pairing page had been telling you
*"the how-to has the one command"* while the how-to still called the certificate *"kept on record as the
longer-term way"*.

**`poll_max_s` 170.99 s was the listener, not the poll.** It read the request, then called `handle()` on
its single event-loop thread — and `handle()` can build the ideal, 85.6 s cold on the 37-drive pool. A
reader thread owns that work now and a poll serves the last snapshot.

**Three counter faults, and one of them was our arithmetic.**
* `waits 1, waited_s 0.0` was a **key mapping**: the claim writes `page_waited_s`, the reader read
  `waited_s`. Pages that wait are counted now.
* `recorder_stats` after a repair **mixed two moments**: `rows` 77,667 from the live writer beside
  `rebuilt_from` 78,670 on disk, and the "unknown" keys present after all. A number the disk can derive
  is now the disk's, the killed writer's value is kept under `rebuilt_live` with the moment it was
  written, `rebuilt_moments` says which is which, and `rebuilt_unknown` lists only keys the block does
  not carry.
* **`updates_missed_largest` 50 and `after_pause` 74 were our own arithmetic.** `_ev_paused` went up by
  **one per returned frame**, and one read after a back-off carries fifty writer updates — so a pause the
  loop asked slowly was reported as fifty lost rows. It now adds the counter's own advance, which is what
  the subtraction assumes. Your 258 on that drive was not 258 missed rows.
* **SimHub let go after 1 min 56 s**: `_game_has_gone()` was only asked while a recorder was open, and
  your window had none — you had ended the session from the page. The clock starts now whether or not a
  session is open, `state()` reads it without advancing it (a page must never end anything), and a game
  that is gone reads `connected: false` with one sentence.

**Where speed stands, measured on the development copy** (a 90-drive pool for the page table, the rig's 37-folder
pool for the rest; CPU seconds, this machine's disk is not the rig's):

| page / job | cold | warm |
| --- | --- | --- |
| Home `/` | 0.009 s | 0.003 s |
| History, empty store, sweep live | **0.10 s** (marked *updating*) | 0.23 s |
| History, no sweep and a stale store | 51 s | 0.03 s |
| Report (15-drive family) | 3.17 s of CPU | 0.50 s |
| Lines / Lines+ideal | 0.59 / 0.46 s | 0.48 / 0.42 s |
| `/api/sessions` | 0.06 s | 0.06 s |
| facts per lap (the work a redo repeats) | 58 ms | — |

**Not verified here.** Nothing in this release was run on Windows. Your rig owes: the install-over-the-cache
History (the rule-version work is *not* in this build yet, so expect the v0.3.31 behaviour there), `pytest
-m rig` under ten minutes with `--measure`, the repaired `recorder_stats` reading `rebuilt_live` and
`rebuilt_moments`, `updates_missed_split` on a drive with a pause, the game-gone window within 12 s with
the session already ended from the page, and the tablet left untouched for ten minutes with the device
timeout at 30 s–2 min.

Two of those are new and both are the rig's alone: **`openssl` on a Windows PC** — Git for Windows ships
one, Windows 11 does not, and nothing here can say which one is on `PATH` (the command's own sentence says
which case you are in), and **whether a device then holds the screen**: §2.3 of the second-screen reference
is the certificate route, the trust step is per device, and a page that is hidden with the lock held is the
only answer that counts. The https listener itself *is* measured here — `pytest tests/test_second_screen.py`
mints a real certificate with the local `openssl` and serves over TLS — but on this machine only.

## 0.3.31 — the pages ask the pool once, the sweep shows its waits, and the tablet stays awake

*Version note: 0.3.31 follows 0.3.30 — no number skipped.*

**History and the pages. Your first item, measured from your own profile.** You found `History` at
**30.3 s every time**, `list_session_folders` called **1,153 times** in one render, `is_drive` 102,617
and **379,147 `stat`** on the HDD — and the page *slower* than v0.3.29.

- **The cause was exactly where your profile pointed.** `laps/pb.py:_window_indexes` asked
  `list_session_folders(parent)` **and** `_native_signature(parent)` — which walks the folder again —
  **before** it compared its own cache, once for every candidate folder. So a page with *n* folders paid
  *n²* walks: `record_answers` re-derived the signature per folder and `_with_record` listed the pool
  per folder.
- **One listing per request now** (`core.session.one_walk`): the page takes one look at the sessions
  folder and every reader inside it — the pairing rule, the fold, the ideal, the pool answers — uses
  that look. Nested calls share the outer snapshot, so a page cannot be drawn from two views of the pool.
- **Measured through `GET /history`, same prepared store on both trees, three warm renders:**

  | folders | before | per folder | after | per folder |
  | --- | --- | --- | --- | --- |
  | 37 | 38,436 `stat`, 0.070 s | 1,038.8 | 8,577 `stat`, 0.031 s | 231.8 |
  | 90 | 456,973 `stat`, **0.657 s** | **5,077.5** | 32,853 `stat`, **0.149 s** | **365.0** |

  The first column is a cost that grows *with* the pool; the last is flat at one `is_drive` and one
  `session.json` per folder — the floor of the design. `os.listdir` fell from **18,928 to 48**, and the
  page's bytes are identical. On your own measured **40 µs per stat**, 32,853 is about **1.3 s** of
  stats where 456,973 was about **18 s** — which is your 25.3 s profile. **The number to paste from the
  rig is History's time on your 89 folders; the passing mark is under 2 s.**
- **Step 7b: the sweep now shows its waits.** `warm.priority` carries `page` —
  `now`/`busy`/`age_s` (the mark the page leaves) and the sweep's own **`waits`**, **`waited_s`**,
  `last`, `at`, `since`. Counted by the sweep, not by the wait itself, so it reports waits it made.
- **What is still open, named rather than hidden:** the per-lap facts path, `_sync_ideal` rebuilding a
  family's facts when a drive appears, the sweep's own `store_pool` reads, and the Report tab's
  `record_answers` outside a page's walk. Each is a candidate for the next release; none is on the page's
  own path any more.

**The test run no longer writes into the app's files.** You found `D:\sim-coach\.cache\warm\page.json`
holding pytest's pid with a real drive's folder in it, and five old drive folders whose change time moved
though no file inside them changed.

- **Two mechanisms, both measured.** Every store the app keeps between runs asked `<file>/../.cache/…`,
  so a page render wrote the mark, each lap's facts, the grids, the ideal, the verdicts and the drawn
  line into the install: 4,578 writes into `.cache/facts` alone across the 31 test modules that use a
  real drive, 603 into `.cache/verdicts`, 450 into `.cache/warm`, 132 into `.cache/ideal`, 12 into
  `.cache/ideal-chunk`. And `laps.columns.load(build=True)` builds `lap_NNN.colz` **beside a text lap**,
  so a test that reads a drive recorded before G55 leaves a store in your own folder — that is why a
  folder's time moved while no file in it changed. That one was confirmed on a pristine copy of the 11:34
  drive: at v0.3.30 reading one lap **creates `lap_001.colz`** beside it and moves `laps/`; with this
  release it creates nothing and moves nothing.
- **One root** (`core/state.py`): the driver gets exactly the paths the app always had; a test run gets a
  temporary root, and the worker child inherits it. A blanket guard snapshots `.cache`, `sessions/` and
  the app's own `*.py` mtimes before collection and **fails the run** if anything outside the root moved,
  so the next leak is a failed suite and not a silent write into your files.

**The second screen, part two.**

- **No more useless QR.** With only a public address on the cable — your `203.0.113.191` — the footer
  used to offer `127.0.0.1` as if a tablet could open it. The addresses are now split into what a tablet
  can use and what it cannot, and with no private address **no QR is drawn**: the footer says in one
  sentence what is wrong and what to do, with a **look again** control that re-reads the network without
  a restart. Joining the Wi-Fi, it draws the QR for `192.168.1.155` as before.
- **"Keep the screen on", on by default** and one of the hideable elements. It is a **muted, looping
  inline video** — the NoSleep technique — because that is the only one of the three that works over
  plain `http` on a LAN: the Screen Wake Lock API needs a secure context and an installed PWA still does
  not wake an iPad. It degrades to a sentence where the clip cannot play, and the how-to now carries the
  device settings to use either way (iPad Auto-Lock; Android screen timeout and "Stay awake while
  charging").
- **A paired device survives a restart.** The token is kept at `.cache/second_screen/token` (mode 0600)
  when the app starts, and **forget all devices** on the pairing page — a `POST`, reachable from this PC
  only — mints a new one. Library calls and every test start with the token in memory, so nothing a test
  does can write that file.
- **The cost is on the record:** `/api/second-screen` carries `polls`, `poll_last_s`, `poll_max_s`,
  `poll_total_s` and `poll_bytes_last` — the listener's own wall clock, with a note saying the socket and
  the radio are not in it.

**A repaired drive keeps its own account of itself.** Your kill test came back with every row and an
empty `recorder_stats`. **It was never written, not lost:** the block's only writers are the lap close,
the after-work's gate and the reaped worker, and a 20 s pit-wall run reaches none. The repair now derives
what the lap files can prove — rows, bytes, the gap and missed counters with their split, the rate — marks
them `rebuilt: true`, and **names the keys it cannot know** (`block_rows`, `lap_write_ms`, `after_work_*`,
`worker_interpreter`…) instead of leaving them blank. Driven end to end here on a 20 s killed recording:
600 rows, 37.7 Hz, ten keys rebuilt, twenty named as underivable.

**`updates_missed` now says which kind it is**: `{after_pause, seam, hole, frame}` plus `largest` and
per-1,000 rows. On the 16:03 drive 6,019 misses are **0 after a pause, 0 at a seam**, 5,784 across a
hole and 235 frame-shaped — and `after_pause` is 0 across 5,377.7 s of pause, so a paused game is already
accounted for and your quiet drive's **209 can only be frame-shaped**: about one skipped write every
8.7 s. `updates_missed_largest` is the number that tells them apart — ≤2 is singles, tens is a stall.

**The SimHub window ends when the game does.** Ten seconds after AMS2's process is gone — sampled every
two, through the same latch that keeps an ended session ended — the window closes instead of recording a
game that is not running, and it holds until the car moves 20 m. It never fires on ignorance: an unknown
game is "cannot say", not "absent", and a paused game is not gone. The cost is stated: a real exit is
noticed up to 12 s late.

**The four Windows test failures.**

- **A spinning child measured 0.00 s of CPU** — and the cause was not the new Win32 types: the test
  starts `sys.executable`, which in a venv is CPython's **redirector**. It runs no Python at all; it
  starts the base interpreter and waits, so the pid the test could name sat in `WaitForSingleObject`
  while its *child* spun. The number is now the CPU of the process **and everything it started**, with
  how many processes it summed (measured here: 0.83 s over 1.2 s for a spinner, 0.0 s for an idle child).
- **The quiet-0 arm that timed out at 120 s**: on a PC with one hog per core the mode does exactly what
  it is for, so the arm cannot finish in any limit a test can wait for. It no longer fails a timeout it
  can explain — the arm's **own CPU** is the evidence (under 5 % of a core *and* under half the loud
  arm's CPU for the same bytes), and the wall time becomes a lower bound on the ratio. A timeout that is
  merely slow still fails.
- **`_process_started` answered for an exited process**: on Windows an exited process keeps answering
  while a handle to it is open. The rule is now **gone, or exited** — and a live stranger whose pid was
  reused is still dropped by creation time.
- **The 4.37 m join was a pool number for the third time.** The widest join is a register with a skip
  that names both numbers; the per-join relation stays a hard failure; and this release's report tabulates
  every other pool-pinned number the sweep found.

**Not verified here.** Nothing in this release was run on Windows. Your rig owes: History and a new drive's
Lines on your 89 folders (the passing mark is 2 s and 5 s), the whole suite with the two new test files,
the kill test reading `rebuilt_keys`, a drive with a pause reading `updates_missed_split`, a session
ended with AMS2 closed and the game then reopened, and the tablet with the screen kept on.

## 0.3.30 — an ended session stays ended, the band counter counts what is drawn, and the second screen

*Version note: 0.3.30 follows 0.3.29 — no number skipped.*

**The band counters disagreed with the line by one point.** On your pool the entry counted **136**
moved points where the drawn line had **135**, and `test_g48_join_shape.py` said the same from the
other side. The counter was a dict keyed by a point's **position** in the line, and a join can remove
that point afterwards — the entry stayed behind, and the next point at that position wrote nothing, so
nothing corrected it. It is now a list kept in lockstep with the drawn points themselves: appended
with them, popped with them, and the join's own correction overwrites the last one. The same bookkeeping
was fixed for the join's blend spans and its run markers, which had the same shape.

- **Reproduced here** with a constructed case, since your 0.29 m at 8 405.4 m is in your bytes and not
  in the development copy: a thirteenth lap outside the band's **twelve-lap evidence** and 3% quicker over only the
  first 200 m, so the join there is a 0.26 m meeting and the point it drops is a clamped one. Base
  **counts 105 where the line has 104**; fixed, 104/104. The development pools read 73 / 0.16 / 0 before and
  after — nothing moved that should not have.
- **The test that failed on your pool for a pool's sake is fixed too.** `test_g48_joins_step.py` pinned
  the ideal's time at 443.313 s, and your new 7:17.330 PB drive legitimately moved it to 441.922. It now
  holds the property instead — the ideal's time **is** the sum of its sectors, the drawn entry carries
  that time, and the sectors the line drew add up to it again — which is true at both numbers and on any
  pool.

**An ended session stays ended.** Three minutes after you ended a session, with AMS2 paused, the SimHub
window opened a new folder and recorded: the service cleared the session identity when it closed, so the
next frame — and the SimHub source publishes through a pause — looked like a new drive. It now remembers
what it ended with (the identity, the lap, the car's own distance and speed) and re-arms only on an
identity change, a lap change, or **20 m travelled at 10 km/h** or more. Distance rather than speed
alone, because a paused game keeps republishing its speed. Both sides were proved here with the real
service on a replay: with the car frozen — your paused game — base opens a `…-2` folder and this release
does not; with the car moving it reopens, which is the rule you set.

**The diagnostics' `unexplained` hole.** It is not a fifth cause. It is the answer for a hole whose row
carries the evidence and whose numbers fit **none** of the four shapes: the app asked once where its
loop would have asked fourteen times *and* the game published five updates where its rate says
fourteen, so both sides stopped for the same third of a second — a machine-wide stall. Your 0.357 s is
that shape. A slow writer cannot open such a hole unless it blocked the producer
(`producer_blocked_s` 0), and the two columns that would separate a descheduled loop from a slow writer
are per-drive maxima rather than stamps on the hole; the sentence now says so and says what to look for.

**The three test faults.** A converted drive's Export can now be imported back on your own machine too:
the import test accepts `already` for a drive the conversion has already done (your 11:34 was converted
on 2026-12-05) and still proves the round trip. A timed-out yield arm now **fails with the arm, the
argv, the pid, which interpreter was started and why, the limit, the real wait, the child's own CPU and
its last output** — the CPU number is what tells a loaded PC from a real regression, and it was your
NVIDIA service's crash loop, not the worker. And a **reused parent pid no longer puts a stranger in the
process tree**: an edge whose child was created more than a second before its parent is dropped (with
its subtree), an edge whose times cannot be read is kept, and the walk reports what it judged — your
`{24300: python.exe, 23612: rundll32.exe}` now answers one process.

**The second screen is built.** `core/second_screen.py` runs a **read-only listener in the app's own
process** — GET and HEAD only (anything else is 405 with a sentence), a token minted at start compared
in constant time, and **private network peers only: a public address is refused before the token is
even looked at**. It serves five routes and nothing else; `POST /api/session/end`,
`/api/sessions/{id}/delete`, `/api/sessions/import` and the lap delete are **not reachable** from it —
they are the app's own window. The address and a **QR code** are in the page footer (and on `/pair`), so
you never type an IP; the QR is drawn by the app itself, no dependency. `core/live_page.py` is the small
screen: one column, big type, no hover, **one 2 s poll of `/api/live/state`** (never the heavy tabs) —
current lap, last, best, delta to the ideal, the sector being driven and a big recording light, with
**ten elements you can each hide**, remembered per machine and pinnable per address with `?hide=`. The
ideal's delta **never** starts a cold build (that is the start-up sweep's job) and backs off to two
minutes when a build is slow. **No new process**: the listener is one thread and +1.1 MB in the running
app (measured here, same pid), and a poll with a live session costs **0.01 ms**. The kiosk window for a
second monitor is one click in the footer, and the SimHub Dash Studio how-to is in the docs beside it.

**The pages while the ideal builds.** After a drive your Lines tab took **9.0 s** and **23.2 s with the
ideal** — **35.9 s** the second time — and after an install the first Nordschleife Lines with the ideal
took **127.4 s**, blank until it finished. The shape of the request was the cause: `?withideal=1` made
the page's **own** answer build the splice, which reads every lap the ideal's sectors were measured on.

- **The page now goes out before its ideal.** It carries the laps, and the ideal's row says
  **"building the ideal…"** in its own number slot — the row keeps its place and its colour, nothing
  moves. The page then asks `GET /session/<id>/ideal` for the second half (the same builder, the same
  bytes) and runs the answer as it arrives: the line appears, and the note is replaced by the row's own
  clock. The fetch is one small script; if the line cannot be drawn after all, the note is cleared and
  the sentence saying why is printed — a page that said "building…" for ever would be worse than no
  note.
- **A page you open comes before the warm-up's own work.** The page's work writes a mark
  (`<project>/.cache/warm/page.json`, one file, the process's own pid in it) and the start-up sweep
  reads it and yields between its items; the mark outlives the request by a second, because your visit
  is a burst — Lines, then its tab, then the ideal — and it is ignored once that process is gone or the
  mark is stale. `SIMCOACH_PAGE_FIRST=0` switches it off for a measurement.
- **Measured here** on the 37-folder pool with a cold store: the page **31.78 s** and the ideal's own
  address **1.94 s**, against **32.16 s** for the old inline page. On that synthetic pool the pool walk
  dominates and the splice is cheap; on your machine the splice was 14 s of the 23.2 s, and that is the
  share you no longer wait for before the map is drawn. The pool walk itself is unchanged and is the
  next thing to look at if the first Lines after an install is still slow.
- `SIMCOACH_IDEAL_DEFERRED=0` builds the line inline again — the path your v0.3.29 numbers came from —
  and both paths are pinned by tests, including that a kept chunk never hands one mode's bytes to the
  other.

**Not verified here.** Nothing in this release was run on Windows. Your rig owes: the joins and the band
counters on your pool (steps 2–3), the process walk and `warm.priority` (step 4), the folder that must
not appear (step 5), the recorder's counters (step 6), the tablet and the QR (step 7), and the whole
suite (step 8).

## 0.3.29 — the ideal stops kinking, the frame loop stops writing a file, and the last two carried items are closed

*Version note: 0.3.29 follows 0.3.28 — no number skipped.*

**G48 — the kinks on straights. Your first item, and it was the fallback.** Four of Sebring's twenty
joins stepped **1.1–3.0 m sideways while moving 0.09–0.26 m along the road**, all on straights, all
`switch_kind: closest`, three exactly on sector boundaries — the right-angle jog in your screenshots.
The same four exist in the development copies of your Nordschleife drives (1.47 / 1.30 / 0.77 /
0.59 m across against ≤ 0.14 m along), so this release could be measured rather than argued.

- **Why.** A join was accepted wherever the two lines came within `MEET_MAX_M`, **3 m** — a tolerance
  that exists for *refusing* a join, used as the distance a *drawing* may step. When they never
  crossed, the switch fell back to "closest", which lands on the boundary with the two lines still
  1–3 m apart, and the pen stepped across.
- **The fix.** A `closest` switch is now made only where the two recordings' positions **touch**:
  within `JOIN_STEP_MAX_M` **0.3 m**, the same number your check measured with. The search runs along
  the road for that place — on your drives it was **55–230 m** from the boundary — so the line changes
  lap where the two lines really meet, at the place the pen can follow. Where no such place exists in
  the two sectors, the join is **refused and named** (`rule_met: false`, with the nearest approach and
  how far the other lap's axis puts the place) and the residual is spread **from the boundary**, never
  from wherever the two laps' lateral offsets happened to agree — on the Sebring-shaped fixture that
  was 1 552 m away, which is a kilometre and a half of the wrong lap's line drawn as if it were the
  ideal's.
- **Measured.** Both Nordschleife windows: kinks **4 → 0** per drive; every remaining join is at most
  **0.29 m** across. **The ideal lap's own time does not move** — 443.313 s on the two windows and
  440.732 s on the whole family, before and after — because a join moves the *line*, never the time a
  sector contributes, so the sum of best sectors stays the measurement it was. Jumps stay **0**,
  `band_shift_m` **0.16** and `band_wide` **0** on both drives.
- **The test you asked for** is `tests/test_g48_joins_step.py`: a drawn step is a kink when its
  sideways part is over **0.3 m** *and* bigger than the part along the road. Both clauses are needed —
  at 18 800 m both drives have a 19.96 m sideways move over 48 m of road, a **chord** across a bend
  where one lap's own rows are sparse (the same two points on v0.3.28, and the jump measure does not
  flag it either). On the base commit it fails naming your four; on this tree it passes.
- **The hover's 92 vs 93 m** was a rounding disagreement, not a distance: the page sends a half
  upwards (`Math.round(92.5)` is 93, the number you read), Python's `round` sends it to the even
  neighbour. The test now asks the page's own rule.

**The ~1 s holes while driving: the frame loop was writing `session.json`.** Your diagnostics called
them "not asked" and they were right — the game published while our loop was inside a file.

- **Why.** `update_from_source` adopts the game's own numbers (the measured rate changes six times a
  minute) and wrote the file **on the calling thread**, which on the app's path is the frame loop. On
  the rig a write is an open, an `fsync` and an `os.replace`, and Windows refuses a replace while any
  handle holds the file — Explorer, Defender, the app's own reader — which is exactly what
  `_replace_with_retry`'s **20 × 20 ms** ladder is for. A 0.987 s hole was that ladder twice, plus an
  `fsync` on a 95 %-full HDD the game streams from.
- **The fix.** The service asks for `Recorder(frame_writes=False)`: the numbers are adopted in memory
  at once and the **writer thread** writes the file. A library caller still gets the write before
  `update_from_source` returns, so the old contract and its test are kept.
- **Measured** on the 16:03-2 drive's own rows at its own 50.92 Hz, with the rig's held replace
  injected: **5 gaps over 100 ms, worst 384.26 ms, `updates_missed` 43** → **1 gap (the 250 ms idle
  poll before the first frame), worst 250.12 ms, `updates_missed` 1**, and the same write cost on the
  writer thread (1 538.6 ms over 14 calls, worst 383.1 ms — the cost is real, it is just no longer the
  loop's). The writer thread's 1.3 s lap close was measured too: loop gap worst **29.2 ms**, so it is
  not this. The drive's own 1.238 s data hole is untouched, as it must be.
- **For your next drive:** `recorder_stats` now carries **`meta_writes`**, **`max_meta_write_ms`** and
  **`meta_deferred`**. If `max_meta_write_ms` is 0.5–1 s, that number *is* the hole you saw, named and
  off the loop; `updates_missed` is the sharpest reading — it went 43 → 1 on the same 120 s here.

**The two carried-over defects, both closed.** A converted drive's **Export can be imported back**:
the importer asked for `raw.csv.gz` alone, and a converted drive has none because the lap record *is*
the recording. It now asks `is_drive`'s question (a stream **or** lap records) and reads a record's
`SCC2` header where it used to need a CSV first line; an empty session is still refused, and a record
from a newer build is refused by name. Proved outside the test as well: the converted 11:34 drive
exported and imported back, and **all four tabs are byte-identical** (report 84 582 B, graphs 354 764,
lines 354 782, session 133 013). And the **Progress row** under a native folder's name reports *that
folder's* lap count instead of `max()` across its windows — it said 14 laps under the 13-lap folder.

**The two Windows faults from your report.** `warm.priority` now carries `executable` and `why` (they
were stored and dropped by `priority_state`), and the Windows process walk is one
`CreateToolhelp32Snapshot` over a declared `PROCESSENTRY32W` instead of a PowerShell `Get-CimInstance`
that took **1–2 s** and answered `{}` after the worker had exited — the reason step 4 failed on a
measurement, not on a window. The walk's cost and any refusal are now printed beside the assertion.

**The band's 0.29 / 1.** Not reproducible in these bytes: a census over every point of every
qualifying lap of both drives (224 411 moves) finds **0.16 m worst, none over 0.2**, and the 37-folder
pool built to your shape answers the same. The mechanism is in the code: a band is measured from a
drive's **twelve fastest** laps, so on your pool — 37 drives and a 16:03-2 with 17 laps — a winning
lap that is not in those twelve is in the band's gap, and its points can sit 0.29 m out. A new test
re-derives the three counters point by point on whatever pool the machine has and fails if the page
prints a number the line cannot support, so your 0.29 / 1 must pass it on your pool.

**Proposals, no change: the page on a tablet, a phone or a DDU.** `docs/reference/second-screen-and-ddu.md`
lays out five options with reasons and measured costs — the app today is one process, 10–11 threads and
213–354 MB; a read-only GET-only listener in the *same* process adds no process; a bare companion
server is ~3.8 MB and one thread. It cites SimHub's own web-access page (ports **8888/8889** by
default, `http` not `https`, same LAN, firewall rule), iRaceDash, SecondMonitor, Sim Dashboard and
DashPanel, and it leaves the network and security questions to your security check. Nothing was built.

**Not verified here.** Nothing in this release was run on Windows. Your rig owes: `step_side_m` on
Sebring's 20 joins (step 5), the recorder's `meta_writes` / `max_meta_write_ms` / `meta_deferred` and
`updates_missed` on a real drive (step 8), `warm.priority`'s `executable`/`why`, the process walk's
seconds and `sizeof(PROCESSENTRY32W) == 568` (step 4), and the 0.29 / 1 under the new band test.

## 0.3.28 — the console window that was pausing the game, and the ideal stitched where the lines meet

*Version note: 0.3.28 follows 0.3.27 — no number skipped.*

**The correction first, because two releases were built on the wrong answer.** In v0.3.25 and v0.3.26 the
2.4–3.3 s stalls mid-lap were put down to **disk contention** — the facts worker compacting a lap on
the 95 %-full HDD AMS2 streams from — and two releases of mitigation were built on that: the after-work
deferred to the pits, then the END-probe priority work. The deferral is still right and stays; the
diagnosis was wrong. Your check on 2026-12-06 settled it: **every stall carries `paused_frames`** —
80–117 frames at ~630 m in v0.3.25, 336 and 111 in the pit lane in v0.3.26 — so **AMS2 had paused
itself**, and a paused game advances its frame counter without writing a row, which is exactly the
shape of the gap. The numbers quoted were real; the cause attached to them was not, and a drive was
spent on a mitigation that could not have worked.

- **What it was: a console window.** `ingest/recorder.py` and `core/warm.py` start workers with
  `sys.executable`, and in a venv that file is not the interpreter — it is CPython's **venv
  redirector** (`PC/launcher.c`), which starts the real `python.exe` with `dwCreationFlags = 0`. The
  `CREATE_NO_WINDOW | DETACHED_PROCESS` we pass stop at the redirector; the real interpreter is a
  console program started with no flags and no console, so Windows gives it a **new console window**,
  that window takes the foreground, and the game pauses. Your `rig-flash-test.py` shows it in forty
  lines: through the redirector, a visible top-level window and the foreground moves; the base
  `python.exe` with the same flags, nothing at all.
- **Your L22, adopted as one helper** (`core/no_window.py`). When `sys.executable` differs from
  `sys._base_executable` and the base exists, the base is started with `__PYVENV_LAUNCHER__` naming the
  venv python — the redirector's own trick, used without the redirector — so the child still runs **in
  the venv** (`sys.prefix` the venv, numpy imports, the module resolves) and no window exists at any
  point. Where the base interpreter is missing the helper **refuses** (`NoSafeInterpreter`) instead of
  falling back to the process that makes the window. Both spawn sites use it, and `warm.priority` and
  `recorder_stats` now name the interpreter they got (`why: venv-launcher`, `executable: …`), so the
  next run reads it out of `/api/live/state` rather than Task Manager.
- **Every process, not just those two.** `core/no_window.SPAWNS` judges each place the app can start
  something — the two workers, the maintainer's `regen_offsets.py` (curl/gcc by hand, not imported by
  the app), and **`core/serve.py`'s `webbrowser.open` at start-up**, which does take the foreground on
  purpose; a test fails if a new `subprocess`, `webbrowser`, `os.startfile`, `asyncio` subprocess or
  `multiprocessing` call appears without a verdict, and pins the browser to one call site inside
  `main()`. Whether the page should stop opening itself is your call, not this release's — see the rig
  steps.
- **The suite took the focus five times** in your last hour, because its own tests spawn plain
  `python`: every one of those files is now tabled with a verdict (`TEST_PYTHON_SPAWNS`) rather than
  changed, so *do not drive during pytest* is still the rule. The two tests that start a worker the way
  the app does now go through the helper.
- **The Windows half is written and skips here**: `tests/test_no_window.py` starts both workers exactly
  as the app does, walks each process tree and lists every visible top-level window in it, compares
  `GetForegroundWindow` before and after, and (second test) proves the child still imports numpy with
  `sys.prefix` the venv. Its skip reason names every claim the rig owes.

**G48 — the ideal is stitched where the two lines meet, not where their distance axes say.** Your
check measured the drawn ideal **jumping 43.6 m in one step** at Sebring's T9 (2 815.1 → 2 815.6 m),
a triangle outside both laps, and `shift_gap_m` 53.8 at the 2 886.3 m join that passed the rule.

- **Why.** A join was accepted where the two laps' **lateral offsets** agreed, and on a hairpin's two
  parallel legs they agree at every station while the cars are 24 m apart. The phantom switch then
  moved 280 m into the incoming sector, the next switch landed past that sector's end, the sector was
  silently skipped — and the line changed lap between two stations that are not the same place. That
  produces exactly what you saw: a 42–103 m step **with no join record beside it**, so no join rule
  could see it and the band numbers stayed fine.
- **What a join is now.** A **pair** of stations (`switch_m` on the outgoing lap, `switch_after_m` on
  the incoming) where the two recorded lines are within `MEET_MAX_M` **3 m** of each other in x/z — the
  rig's own "within a few metres", inside its 5 m step limit. The pair may not move past the two
  sectors it joins (that is what starved a sector), and where nothing meets, the join is **refused by
  name** (`rule_met: false`, and a sentence with both numbers: how close the lines come and how far the
  other lap's axis puts the place) with the spread drawn, rather than a jump drawn as a corner.
- **Measured.** The Sebring shape as a fixture: the shipped hairpin **42.4 m → 0**, and the same shape
  widened until the two axes disagree by **49.7 m** (your 44–54) **102.8 m → 0**, every join meeting
  within 0.05 m. Your measure is a test (`tests/test_g48_jumps.py`): a drawn step is a jump when it is
  over 3 × its distance step and over 5 m. **Nordschleife: jumps 0 on both drives**, `band_shift_m`
  0.16 and `band_wide` 0 — your numbers, unchanged, 64 joins, every `rule_met`. On the hairpin
  `band_shift_m` moves 0.06 → 0.18 m (inside `BAND_GUARD_M` 0.5, `band_wide` 0) because the apex strip
  is now the tight lap's own line, which runs decimetres outside a 2 m band over a 12 m-radius turn.
- **The distance axis is honest, not the pen.** Where the line changes lap the payload's `distance_m`
  steps by the two axes' disagreement (always forward, never back); the pen itself follows the road.
  One consequence to know: at a join the drawn line can have a longer straight segment than the 2 m
  grid it is drawn from (8.6 m at 145 m on the 11:34 drive, across a stretch where the road is nearly
  straight) — it is a coarser chord, not a break, and no page element quotes it.

**The converted drives' last three tests.** Your drives have been converted since v0.3.25 and thirteen
tests still read the files a conversion removes. Ten were fixed before this release; this release closes
the last three: two now **require the stream and skip naming the drive's shape** ("… has 4 lap records
(laps/lap_NNN.colz) and no raw.csv.gz"), and one reads the lap through the app (`lap_file_of`,
`rows_for`) so it runs on both shapes and keeps its byte-for-byte claim. On a pool of your own drives
converted by `ingest.convert`: **the seven files you named, 45 passed, 5 skipped, 0 failed, 0 errors**,
and no test that ran on a text drive stops running (37 passed, 0 skipped on the text pool).

**Two test-side fixes from the same run.** `test_g48_hover.py:333` was the test's fault, not the
page's: when one join's two stretches carry the same lap *number* they are always two drives, and the
page says "the other drive's lap N … from the timed lap's own line" because "lap 1 … lap 1" names
nothing — both sentences are now pinned, with the negative cases. And the yield A/B's
`PermissionError: WinError 32` was a cleanup that replaced the measurement: the hog is now killed and
waited for, our own pipe ends closed, the delete retried 20 times over a second, the bytes truncated
rather than left on a 95 %-full disk, and a file the machine still holds **names itself in a skip that
carries the arm's numbers** instead of turning a green arm red.

**The two diagnostics, so the next drive can answer them.** The SimHub window's **12.6 Hz against a
declared 60** is not a contradiction between two measurements: the plugin returns before sending when
nothing changed (`SimCoachBridge.cs`: `if (signature == _lastSignature) return;`) and "60" is a
literal, so 12.6 Hz is the rate at which *the values changed*. Whether the loop or the values were slow
is still readable from the rows — the tenth-percentile interval is 12.9–13.2 ms against medians of
18–22 ms on the SimHub windows here, and your 29.3 % of gaps over 100 ms is the 28.4 % a 12.6 Hz
value-change rate predicts — so it is a fast tick over stale values, not a slow loop. What the rows
**cannot** show is a datagram lost between the plugin and the receiver; that needs one field (the
plugin's `DataUpdate` call index) which is named and not added. And **`max_row_gap_s` 4.323** is not
time on track: that number times only *written* rows on the producer's clock, so a pause and a missed
ask look the same. The row **after** a hole carries the difference — `paused_frames ≈ seq_delta − 1 ≈
dt × hz` is a pause (the 16:03 drive's 511.857 s hole: 22,425 and 22,426), `paused_frames` ≈ 0 with
`seq_delta ≈ dt × hz` is our own not-asking (1.527 s, 72 updates, 71 lost), `seq_delta` ≤ 1 is the
source going quiet. `python tests/test_g56_diagnostics.py "<session folder>"` prints the largest gap,
what it was, and the rate.

**Not verified here, and it needs your run.** Nothing in this release was run on Windows. The console
window is fixed by construction and proved by your own L22 on your own drive; what the rig must now
show is the A/B in step 2 (no window, no focus change, the interpreter named as the base `python.exe`)
and the two Windows-only tests in step 4. The Sebring drive itself is not in the development copy — T9's step
being gone is step 5 — and the three converted-drive tests' skip sentences and the yield A/B's cleanup
are step 7.

## 0.3.27 — the band at Sebring, the first page's real cost, and the drives the conversion left behind

*Version note: 0.3.27 follows 0.3.26 — no number skipped.*

**G48 — Sebring's band, first.** v0.3.26 fixed the freeze and broke the band: on `2026-12-01_1245…-3`
`band_shift_m` was **43.76 m** and `band_wide` **29** (v0.3.25: 0.14 / 0), and at T9's apex
(2 797–2 805 m) the drawn line left both laps and zig-zagged, points up to 1.77 m off their neighbours.

- **Why.** Logging every clamp call showed the station being asked sitting **23–25 m** from the point in
  x/z: two laps' distance axes drift 21.5 m through a hairpin (44 m on the rig's Sebring), so the
  station the code picked was on the other leg, and the clamp pulled the point to *that* leg's corridor.
  `Band.holds` meanwhile accepted the point's neighbours on any station's word, so some points were
  pulled and some were not — the zig-zag.
- **The fix.** A station may answer for a point only if the point is within that station's own corridor
  reach (`Band.speaks_for`); `holds`, the clamp and the band's own measurement all ask that one
  question, so accept and clamp cannot disagree. The clamp is capped at **half a metre**
  (`BAND_GUARD_M`): the correction it exists for is the decimetre between a 2 m band grid and the
  page's rounding, and anything larger is the band being the wrong piece of road.
- **Measured.** On a hairpin-shaped fixture (two laps, 24 m apart at the apex) `band_shift_m` 1.93 → **0.06**
  and `band_wide` 3 → **0**, the widest point off its neighbours' chord 0.60 → 0.14 m. On the
  development copy's Nordschleife drives 1.05 → **0.16** and 0.16 → 0.16, `band_wide` 2 → 0, with 29 joins and
  none over the rule. **The rig's Sebring file is not here** — its 43.76 m is reproduced as a shape,
  and the next rig check is the proof on that drive.
- **The rule's floor is now named in the hover.** A join may turn up to `KINK_ALLOWANCE_DEG` (2°) more
  than the road over the same 10 m — 0.7 m across a 20 m step, under the band's 2 m cell — and when
  that is what let a join pass, the hover says it: *"that is 0.9° more than the road, inside the 2.0° a
  join may turn past the road's own bend"*. 25 of the 16:03-2 drive's 68 joins carry that sentence.
  The three Sebring joins the rig named (5.0° vs 4.1°, 2.0° vs 1.0°, 2.5° vs 0.96°) are inside it.
- **Not hidden:** 5 of 1 742 points on 11:34 and 2 of 1 713 on 16:03-2 cannot be placed by any station
  (an interpolation across a 26.96 m hole in that lap's own rows). They are drawn where the lap
  recorded them and the test counts them, rather than being dragged onto another leg.

**G54 — the first page's 138.8 s is the pool pass, and it was doing the sweep's work twice.** Stage by
stage on a **converted** rig-shaped pool (37 folders, one 17-lap drive): `page_report` 22.0 s, the pool
pass **91.1 s**, the Lines shell 81.8 s — and a profile shows the pool pass building **every lap's
facts** (260 of them) inside the page's own process while the sweep builds the same 260 in another.
Four cuts:

- **A page walks its family, not the pool.** A PB and an ideal are answers within one car, track and
  layout (`laps.pb.identity`), so every folder of another track was read and could never be used:
  **48.1 s saved** on a 67-folder mixed pool (117.6 s against 165.7 s), 1.6 s a folder. The Lines tab
  now does the same for its own sector lookups.
- **The sweep builds the driver's own drive first.** The newest folder gets its facts, page record and
  kept line before the pool is classified: readable at **19.2 s** instead of 72.8 s on the rig's shape.
- **An install that ships the same bytes no longer expires what it measured.** `analysis.theory`'s
  stored grids and the kept ideal line were keyed on file size and mtime, so every install re-measured
  the pool; both digest the content now, as `core.verdicts` stopped paying in v0.3.26.
- **The kept line is keyed on the laps that drew it**, not on the names of every folder in the pool —
  which is why **one new drive invalidated every chunk** and the rig's first visits were 4–6 s. A drive
  that drew no sector cannot move the key; a contributing lap rewritten in place does.

**The warm-up's priority, answered from the app instead of Task Manager.** The rig saw the working
sweep at Normal and the one that left at Idle. Both are correct: `PROCESS_MODE_BACKGROUND_BEGIN`
lowers CPU **and I/O and memory** priority while `GetPriorityClass` keeps returning a class with no
mode bit (the facts worker reads `priority_class: 32, confirmed: true`), and the worker that left
within a second was seen at the *creation* class the parent asked for. What was missing was a legible
state: the worker now files the mode it achieved, the Win32 error if any, and the END probe's verdict,
for the winner *and* the loser, and `/api/live/state` → `warm.priority` prints it with what the parent
asked for. Nobody has to read Task Manager for a question it cannot answer.

**The recorder: what did and did not cost frames.**
- **The lap write is ruled out by measurement.** A close made to cost the rig's own 1.308 s of
  GIL-bound Python left the queue at 3 of its 20 blocks, the producer never blocked (0.000 s) and no
  row was lost: a block is a second of driving, so a 1.36 s close arrives with two blocks behind it.
- **A session boundary did cost frames, and it is fixed.** `RecorderService` ran `Recorder.close()` —
  the writer join, a `session.json` write and fsync, and a `Popen` — **on the frame thread**: measured
  2.53 s and **107 rows** when the game renamed the car mid-drive. The close happens on its own thread
  now, and `stop()`/`end_session()` wait for it so nothing is left half-closed.
- **Three new counters say where a hole was**: `max_row_gap_s`, `row_gaps_over_100ms`,
  `row_gap_total_s`, written into `recorder_stats`. The rig's 0.89 s gap is not attributed yet; the
  next drive says whether it was the machine or the app.
- **`recorder_stats` when the worker runs** (the kill test lost `after_work_gate` because the block was
  written at lap closes only), **no `shortfall` while nothing is recording** (the paused 4 asks/s was
  answering a question nobody asked), **the lap temp file carries the pid and thread** — the tree's
  last fixed `*.tmp` name, and the Windows `FileNotFoundError` the suite hit — and the start/stop race
  that lost 9–11 rows per stop is closed by draining the last frame.

**The 72 Windows failures the conversion caused are tests, not the app — with two exceptions.**
- **A test that needs a lap's rows now asks the app** (`laps.columns.lap_file_of`/`lap_files`,
  `laps.read.all_rows`), and a test that needs a *shape* — the text store, the v0.3.5 reader, the
  stream — **skips with a sentence naming the drive and what it is made of**: `"…is 4 lap records and no
  raw.csv.gz"`. On a converted copy of the rig's own drives (11:34, 16:03-2, 21:40 Monza) the 17 files
  the rig named went from **51 failures to none**.
- **`facts.fingerprint` resolves the lap file** through `lap_file_of`, so a drive whose laps are records
  gets a fingerprint instead of `null` — a converted drive's facts could not carry their own identity,
  and anything keyed on it re-measured the lap.
- **`gazetteer add` works on a converted drive**: `_span_of` opened a lap with `csv` and met a binary
  record (`UnicodeDecodeError … byte 0x90`) — a driver adding a track from a new drive would have hit
  it.
- **The report-memory comparison** counted a stream that a converted drive no longer has (546 MB against
  75 % of 546 MB); it counts stream reads now and skips, naming the shape, when there is nothing to
  compare.
- **The Windows priority probe was mis-sequenced**: it did BEGIN, END, BEGIN and demanded 402 — after
  END the mode is off, so that is a first BEGIN, and the rig's "a double BEGIN was accepted" was
  correct. The probe now measures BEGIN in the mode and BEGIN after END separately, and the probe
  source itself is run against the fake on Linux so a field drift cannot reach the rig.
- **The stand-in stall test** could not see the mode on an idle 16-core machine; it is now a yield A/B
  (medians, under CPU and fsync hogs, 1.25× otherwise "cannot say") that prints its numbers either way.

**One thing `check.bat` now does, from v0.3.26 and used by this release's A/B:** **C9**, the clock over
the whole lap — every step above half a second with how far the car moved and how fast it was going,
a pause named from `paused_frames`, and the after-work arm on the same line.

## 0.3.26 — the after-work waits for the game to say "pits", the hover says what it promised, and the warm-up is one process

*Version note: 0.3.26 follows 0.3.25 — no number skipped.*

**G56 — the freeze at the lap line: v0.3.25's "deferred" was not deferred.** The rig's A/B said it in
one morning: `SIMCOACH_FACTS_WORKER=off` drove three laps with **no stall** (biggest clock step
0.034–0.064 s), and the default arm stalled **2.4–3.3 s in every lap, at ~630 m, 11–12 s after the
line**. That is exactly when the previous lap's record was compacted. The cause was the rule itself:
"the pit lane" was `laps.classify`'s window — within 5 % of the lap of the line (**1,270 m** on the
Nordschleife) and at or below 80 km/h — and the slow corner at 630 m is taken at 67–72 km/h. A car in
a corner counted as a car in the pits.

- **The inference is deleted, not corrected.** The recorder now asks the game: `vehicle_state(in_pit,
  paused)` from `SourceStatus`, and the after-work runs only when `in_pit` is true, when the game is
  paused, or when the session ends. No distance, no speed, and no "no frame for a second" rule
  survives in that file. A source that cannot report a pit lane (a replay, a synthetic feed, the
  SimHub bridge, every test adapter) is passed `None` — "cannot say" — and its after-work waits for
  the session end, which is stated and tested. A pause is reported on the dropped-frame path too,
  because a paused game publishes frames this service writes no row for.
- **Measured here:** a whole 25,389 m lap at 60–270 km/h through a 67 km/h corner inside the old pit
  window, plus 300 rows of the next lap, with the game saying "on track" every frame → **zero worker
  spawns**; the first spawn comes from the first `in_pit` row. The same on the 16:03 Nordschleife
  lap 3 (20,823 rows). `recorder_stats.after_work_gate` records which of `pit`/`paused`/`end`
  released it, so the next drive's log says *why* rather than being inferred from a freeze.
- **The trade, stated:** a native drive with no pit stop now gets its facts and compaction at the
  session end. A page is at worst one stint stale, never wrong — the record and `session.json` are
  written at the line, and a reader without the facts works them out once.
- **The counts survive a kill.** `recorder_stats` (the arm, `after_work_laps`, `after_work_runs`,
  `after_work_gate`, `after_work_deferred_s`, `lap_write_ms`) is written into `session.json` at every
  lap the writer closes, so a `taskkill` no longer loses the numbers the A/B is measured by. Proved
  with a real kill: a child records a lap, `os._exit(9)`, and `ingest.recover` keeps the block.

**The priority mode, and the `0x20` that was not a failure.** v0.3.25 asked for
`PROCESS_MODE_BACKGROUND_BEGIN` and never read anything back; the rig's child read `0x20` and the test
that checked for `0x00100000` could never pass, because **`GetPriorityClass` documents six classes and
no mode bit**. So the confirmation is now the documented probe: `SetPriorityClass(...,
PROCESS_MODE_BACKGROUND_END)` succeeds only while the mode is on (403 when it is not) — ask to end it,
put it back on. Every Win32 call in `_go_idle` declares `argtypes`/`restype`; the report carries the
call's result, `get_last_error()`, the class afterwards, the thread's own priority and whether the END
probe confirmed; the child prints it with `--priority-report` and leaves it in a temp file the recorder
reads on its writer thread, one sentence into `session.json` when the mode did not take. That settles
"was it ever on" on the next drive instead of guessing.

**The ask rate.** The rig's 56 asks a second is arithmetic: a Windows wait rounds up to the 15.6 ms
tick, plus ~2.2 ms of loop work — and every floor (1, 2 or 4 ms) is the same 15.6 ms, so the back-off
could not help. The service now raises the timer for the life of the process (`winmm.timeBeginPeriod(1)`,
declared, released in a `finally`), measures the quantum it really got, and reports in
`/api/live/state` → `poll`: period, achieved asks/s, the source's rate, the margin, and `shortfall`
when the margin is under 1.5. `session.json` gains `updates_missed` (writer updates between two rows
that became no row), so "were any frames lost" is a number in the record.

**A new check, because the earlier rig step measured the wrong thing.** `check.bat` now prints **C9 — the
clock over the whole lap**: every step in `t_s` above half a second, anywhere, with how far the car
moved and how fast it was going, a pause named from `paused_frames` when the source carries one. The
v0.3.25 step asked only for a lap's first 10 s and found nothing while the freeze sat in every lap at
11–12 s. On the driver's 11:34 drive it reports the 16.53 s gap at 1,489 m (67 km/h, 2.5 m across it)
that nothing has explained. The same line names the arm: `after-work deferred (4 lap(s) owed, 1
run(s), up to 41 s deferred)`.

**G48 — the hover prints the two sentences it promised.** v0.3.25's page data carried
`join_angle_deg` and `shift_gap_m` and `idealName()` read neither — the rig saw the old words only.
- After a moved switch: *"…over those 128 m the drawn line is lap 9's and runs up to 4.1 m from lap
  3's own line"* — the distance the driver asked for (on Sebring 11.9 m at 5597 m, 6.8 m at 2077 m,
  5.0 m at 3212 m).
- At a crossing: *"…it turns 6.2° there, where the road turns 10.7° over the same 10 m"*, and when the
  join bends more than the road the server's own sentence says so, with the angle it exceeded by.
- **Why Sebring's T9 kink passed:** the crossing angle is measured over ±5 m (10 m of road) and was
  compared with the road's turn over **30 m** — three times the run. The two are now the same run, with
  a 2° allowance for the heading jitter of a 25 Hz recording; the search widens for another crossing
  when the first bends more than the road, and refuses with `rule_met: false` and a name when none
  does. On the 16:03 drive: **29 joins, 0 over the rule, widest angle 9.73°** (was 19.18° at 600 m —
  the kink the rig could see), and every moved switch carries a `shift_gap_m`.
- The band's framing is unchanged from v0.3.25 (0.16 m Nordschleife, 0.14 m Sebring, `band_wide` 0).

**G54 — one warm-up, kept answers, and an ideal chunk that is paid once.**
- **One sweep per pool.** The rig found two `core.warm_worker` processes on one pool, 11 minutes and
  ~565 s of CPU each. The sweep now claims its sessions folder (pid + heartbeat, taken over when the
  pid is gone or the heartbeat is 300 s stale) and the second one exits at once saying so. A worker on
  a different folder still runs.
- **It also waits while a drive is on track** — the same hazard as the facts worker, 11 minutes of
  disk and CPU at start-up. It polls, keeps its claim alive, and sweeps when the drive ends; a marker
  left by a killed recorder does not postpone it.
- **The ideal chunk is kept**, on disk (`.cache/ideal-chunk`, ~78 kB a drive) and in memory, keyed on
  everything it is a function of: the folder, its lap files, the ideal's own content digest, the ticked
  laps, the pool's listing, and the rule modules' stamps. Measured: the warm repeat 0.25 s → **0.00 s**
  (page 0.42 s → 0.14 s), the first page in a fresh process after the sweep 2.12 s → **0.80 s**, a
  first visit to another drive 1.9–2.1 s → **0.23 s**. A miss still costs what it did.
- **An install no longer expires every answer.** The stored answers' fingerprint was the size and mtime
  of the four rule files, so an install that ships identical files expired all 62 and the first page
  paid a 55.2 s pool pass (of its 159.8 s). It is the files' **content** now: a copied file is the same
  rule, a changed byte is not.
- **What a first visit still costs:** a drive whose family's ideal record the sweep has not reached is
  rebuilt from its lap files — 39.4 s for 260 laps here, which is the rig's 12–13 s on 62 folders —
  and there is no cheap cut, because the ideal needs every lap of the family. After the sweep, every
  drive is cheap.

**The Windows test failures that were ours.** The six `test_convert_pages` failures were a fixture
writing a `
` payload through a text-mode handle, which doubles the `
` on Windows: reproduced here
as **exactly 367,759 bytes and "differs at byte 956"** — the rig's sentence and the rig's size — and
fixed by writing the fixture through the app's own lap writer. The backup-default test was
POSIX-only and now pins both platform branches; the cached-answer stopwatch counted a disk and now
counts the reads (no lap is parsed a second time, and it passes under a 10× slower disk); the empty
folder that printed "every record is empty; nothing was rebuilt" at every start is silent and
untouched, while the command someone runs by hand still says it.

**The Win32 audit.** `docs/reference/win32-audit.md` judges every Win32 site in the tree (13 files,
46 entry points: handle types, `argtypes`/`restype`, what happens on failure, whether anyone can see
it), pinned by a test that fails when a new call appears unjudged. It found a real one:
`core/warm_worker.py` had its own five-line copy of the priority call with nothing declared — a
truncated handle, `ERROR_INVALID_HANDLE`, swallowed — so the sweep's I/O and memory priority, the half
the rig's HDD needed, was never asked for. That copy is gone; both workers now use one implementation.
`tests/test_win32_fake.py` is the harness: a 15.6 ms tick, a fake `kernel32` that can grant, refuse or
force a class, and the truncation bug reproduced and fixed, so these rules are testable without Windows.

## 0.3.25 — the game does not stop for us, a drive is a drive with or without its stream, and the conversion is proved on what you read

*Version note: 0.3.25 follows 0.3.24 — no number skipped.*

**G56 — the freeze at every lap line.** You drove seven laps and the game stopped for two to three
seconds at the end of each one: at 2.0 s into every lap AMS2 froze, the car lost speed, and every trace
of that drive carries about three seconds lost in its first 150 m. v0.3.24 was the build that started
the after-work (`ingest.facts_worker`) at the line, on the hard disk the game streams the track from, and
`IDLE_PRIORITY_CLASS` only ever lowered its **CPU** share. Three things are different now.

- **The after-work never runs while you are driving.** The recorder keeps a list of the laps whose
  facts and compaction are owed and starts the worker only when the car is off the track: in the pit
  lane (inside the classifier's own pit window, at pit speed), when the game is paused, or when the
  session ends. One lap per worker, so nothing of ours can still be reading when you leave the box. How
  stale a page can be at worst: one stint — the facts of the laps since your last pit stop, pause or
  the end of the session. That is a slower page, never a wrong one: the lap's record and `session.json`
  are written at the line, and a page that needs the facts works them out itself, once, exactly as it
  did before the worker existed.
- **When it does run, it is genuinely in the background.** The child raises itself with
  `PROCESS_MODE_BACKGROUND_BEGIN` — Windows' own switch for CPU **and** disk **and** memory priority —
  and reads its records in 4 MB pieces with a breath between them, so the disk sees a few megabytes at
  a time instead of one burst. A drive with the worker switched off must lose none of its pages' answers;
  a page only gets slower.
- **The switch you asked for, for the A/B.** `SIMCOACH_FACTS_WORKER` = `deferred` (the default, the new
  behaviour), `now` (v0.3.24's arm: at the line) or `off` (no worker at all). Each drive records which
  arm it was in `recorder_stats.after_work`, with `after_work_laps`, `after_work_runs` and
  `after_work_deferred_s`. Two laps with and two without, one environment variable, no code change.
- **A part-filled block no longer waits for a frame.** The kill test lost 31 native and 6 SimHub rows
  that had been recorded **ten minutes** before the kill, just before you paused: a block was written
  when the next frame arrived, and a paused game sends none. The writer now puts the block on the disk
  after one second without a frame and at the pause edge, and flushes the record's own buffer with it.
  Measured here: 23 rows of a part-filled block are 0 rows on disk immediately after the last frame and
  23 rows half a second later, with no further frame.
- **The 20 % of a core is answered, and it was ours.** Your own log separates it: the native window
  used **20.43 %** of a core while recording and driving, and **15.66 %** while recording and *paused* —
  where it writes no row at all, because a paused frame is not time on track. So the cost was the
  **asking**: a 1 ms poll against a game that publishes at 37–60 Hz is about 900 asks a second, 25 of
  them empty for every frame. The loop now asks at 1 ms while frames are coming and backs off to 4 ms
  after three empty asks, returning on the first frame. Here that is 897 → 315 asks a second, 1.99 % →
  **1.01 %** of a core driving and 1.52 % → **0.61 %** paused; the per-frame cost of the recorder itself
  is 49–51 µs, 0.18 % of a core at 37 Hz. What is left on the rig is the platform's price for one ask,
  which is 10× this machine's — the saving there should be larger than here, and the A/B in `RIG-STEPS`
  step 3 measures it.

**G55 / L21 — a drive without a stream is a drive.** Since v0.3.24 a recording is one binary record per
lap and there is no `raw.csv.gz`; the drive list still asked for the stream, so **every new recording and
every converted drive was invisible** to the PB, the ideal, History and the warm sweep — on the rig the
PB pool held 16 of 59 folders and the all-time best fell from 7:21.171 to 7:32.920. A folder is a drive
with `session.json` and its rows: the stream **or** its `laps/`. Start-up repair no longer skips a folder
without a stream either, so a killed v0.3.25 recording is repaired by itself; `ingest.recover` keeps
every lap's `conditions` and `ended_utc`, clears the session marker whichever way it was run, and types
the lap a kill cut short **`in`** instead of `timed, valid`. And the last reader that only knew the
stream is gone too: the Report's corner sections came from `raw.csv.gz`, so a drive recorded by this
build had corners but no `S02`-style section column — the conversion's own page proof found it.

**G55 — the conversion is proved on what you read, and it keeps what the readers took.** v0.3.24 proved
307 lap files byte for byte and still changed **45 of 59 drives' pages**; the proof was of the wrong
thing. Now, for every drive, the command renders the **Report, the Session tab, the Lines tab with the
ideal, and the History row**, converts a **copy**, renders them again, and converts the drive only if all
four read exactly as before. A drive where anything would change is left byte-identical and named, with
the first sentence that would have changed.

- **The record is written from the rows the pages read.** Where an old lap file held fewer rows than the
  stream did (the rig's 15:12 lap 1: 3,225 against 166,778; 16:04 lap 14: 924 against 247), the record
  now holds the stream's, so that page cannot change; the proof for such a lap is the record rendered
  back against those rows, value for value, not the lap file's bytes.
- **The clock is kept, not rewritten.** Each lap's end time is written into `session.json` before the
  file that stated it (its save time) is removed, so the copy-to-native pairing keeps the clock it had:
  03:18-2's "laps 1–8 here are laps 1–8 there" survives the conversion.
- **A lap with a restart inside it keeps the coverage it had.** The 11:34 drive's lap 1 is a dead
  fragment plus the out-lap; read first-to-last it covered 96.6 % of the track, but the stream's
  segments said 98.8 %. A span that contains a restart is now the longest run's, which is what the
  stream said: the same drive, converted, reads 0.988 on History again.
- **Small items:** the backup defaults **outside** the app folder (`%LOCALAPPDATA%\sim-coach-backups`),
  so an install backup no longer copies 1.5 GB of drive backups; the empty folders (a 424-byte stream,
  no laps) read "nothing to convert: empty" instead of "could not be proved"; the command exits **0**
  when nothing failed.
- Measured here on the driver's own 11:34 Nordschleife drive: it **converts**, and its Report, Session,
  Lines and History row are identical before and after — the same drive the rig's conversion changed.

**G48 — the angle at a crossing, and the band.** A crossing took the step out of a join but not the
corner: two lines meet at an angle, and `rule_met` was only ever computed for a spread, so a crossing
counted as within the rule at any angle (the rig measured 6.2° at Nordschleife 2 971 m where the laps
turn 3.4–6.4° over 30 m, and 5.4° at Sebring 3 950 m where they turn 0.1–3.4° — a kink on a straight).

- **Every join now states the angle it turns through** (`join_angle_deg`) and the road's own turn
  (`source_turn_deg`) over the same 30 m, and a crossing is held to the same rule as a spread. Where the
  crossing found first bends more than the road, the search **widens for another meeting** before
  settling: your words were "choose a switch where the lines meet and run in the same direction, or
  another crossing". If none passes, the least-bad crossing is taken and `rule_met` says `false` — a
  number on the record instead of a kink nobody mentions. Here: 28 joins, **0 over the rule**.
- **The band is asked whether *any* station near the point holds it.** Sebring's hairpin puts two pieces
  of road metres apart, and the nearest cell's normal can point the other way — that is how a point that
  is on the road was pulled back **2.01 m** at the rig (`band_shift_m`, 4 points). The clamp now leaves
  a point alone if any station within its own window has it inside the corridor. Here `band_shift_m` is
  0.16 m and `band_wide` 0; expected the same on the rig.
- **The hover says how far the drawn line sits from the line whose time the sector uses** on every moved
  switch, not only on a spread: "… over those 42 m the drawn line is lap 4's, up to 1.7 m from lap 10's
  own line".
- The rig's 840 m failure (16:03-2's ideal) was a band whose own reference lap lost rows: there are
  stretches where it knows no position at all, and the test now says so instead of blaming the line.

**G54 — the warm-up builds what a first visit needs, in its own process.** A first visit to a drive was
1–15 s because the warm sweep built the facts and the ideal but **not the drive's page record**; and the
sweep ran in a thread of the recorder's process, so every second of it was a second a frame could wait
(the interpreter lock — the rig's own diagnosis of the 160 s first page).

- The sweep now builds the pool's answers, every lap's facts, the missing column stores, **the drive's
  page record** and the stored ideal — and it runs in **its own process** (`core.warm_worker`), spawned
  like the facts worker, at background priority. Here, on the five real Nordschleife drives: first visit
  13.34 → **2.07 s** (11:34) and 10.35 → **0.45 s** (16:03-2), with the app's own process spending
  0.002 s of CPU over the whole 27 s sweep.
- **A stored page reads no other folder.** The rig's 12 folder reads for four stored tabs were the
  empty folders beside the drive: their summary is `session.json`'s own claim, which `core.session`
  refuses to keep, so every page walked the pool and re-read them. They are kept now, by their own
  identity. Here: 12 → **0** `classify_folder` calls, and the Session tab 4.85 → 0.04 s.
- **The ideal chunk stopped rebuilding a lap's store on every request.** `laps.columns.load` treated a
  store as stale when it could not answer a channel the lap predates (`paused_frames`, `game_state`),
  so every read of such a lap re-parsed and re-encoded 12 MB of text: 0.30 s a lap, twice per page.
  Here the ideal chunk is 1.01 → **0.44 s**, and the 0.44 s left is the six lap traces the line is
  built from.
- **The memory level is explained, and it was not the caches.** The 1.30–1.55 GB private v0.3.24 held
  was the **report build inside the window's process** — a 17-lap 25 km drive peaks near 800 MB of row
  dicts and traces — and Windows counts committed bytes (pymalloc arenas, numpy buffers) that it may
  have trimmed out of the working set. That build is now the warm-up process's, which exits and gives it
  back. `SIMCOACH_CACHE_MB` stays **256 MB**: the caches hold 12–35 MB after real pages, so the budget is
  a ceiling, not a target.

**Tests.** The three failures of the rig's v0.3.24 run are addressed: the 14:37 base numbers follow the
K-fix (a drive with no best has no gaps — stated as the rule, not as a number), the 840 m join test
accepts a hole in a band's own evidence, and a stored page classifies no other folder. Two Windows-only
tests are new and have never run: the facts worker's background mode, and a stand-in process whose
longest stall is measured across a lap line (it must be measurably worse with `--no-background`, so the
measurement is shown to measure something).

## 0.3.24 — a straight is drawn straight, one file per lap, and the pages answer from what was stored

*Version note: 0.3.24 follows 0.3.23 — no number skipped.*

**G48 — a straight is drawn straight** (your decision of 2026-12-03, on Nordschleife T4: "this has to be
s traight line, because we are joining 200 m sections from different laps"). The line no longer steps
sideways at a join: it changes lap **where the two laps' own lines cross**, and where they do not meet
near the 200 m boundary the search widens until they do. The drawn line is therefore always one lap's
own line, and on a straight it is that straight — no step, no hook, no lane change, no spread. The
hover says where the line changes lap, how far that is from the 200 m edge (the time up to and from the
edge is still that sector's), and how far the drawn line sits from the source lap's own line.

- Nordschleife (29 joins here): **28 at a crossing, 1 at a closest approach of 0.05 m, 0 spreads, 0 over
  the rule**; the widest sideways move of the pen is **0.09 m**.
- Monza (17 joins): every one at a crossing, 0 over the rule, widest sideways 0.07 m — on its long
  straight the switch moves to the corner where the lines meet (up to 941 m away), which is the answer
  to the 3.18 m / 2.73° drift the old drawing had there.
- At your T4 case the drawn line between 1300 and 1500 m changes heading by **0.69° at most between
  samples** — straight, to the decimetre the page rounds to.
- **The band is measured where the point is.** `track_limits` filed each lap's offset at *that lap's own*
  distance in the reference grid's cell — up to 2.37 m wrong on the rig. It now searches ±10 m around
  the cell the distance names for the station the point is nearest to, and a cell with no row within
  6 m is no evidence. Nothing has to be pulled back any more (`band_wide` 0; the 0.16 m left is the
  page's own decimetre).

**Speed — the work is done once, when the drive closes, and never on the page.**

- **A drive's page answer and each lap's scan are stored** beside its facts, keyed on every file they
  came from and on a fingerprint of the rules — never on a folder name. On a 37-folder pool (one drive
  with 17 laps): **back to a drive 7.65 → 0.21 s**, **a first visit 9.88 → 0.38 s**, Lines with the
  ideal 12.62 → **0.87 s**, the first page in a fresh process 10.61 → **0.55 s**. Every page is
  byte-identical to v0.3.23's.
- The Lines page no longer builds the whole Report; no page parses the raw stream; a lap's trace is
  built from its columns, not from dict rows; the scan, the mistakes, the corners and the pauses are
  read from what was stored at the lap's close.
- **Memory is one budget.** The caches that stood outside it are inside it now — the trace cache
  (four sessions of a 17-lap drive was 800 MB), the report cache and the measure cache (unbounded), the
  lean cache (256 folders, growing with the pool), and each module's own limit beside the process's.
  One page is one held ask, so nothing it is using is evicted mid-page. RSS after a warm pass over the
  37-folder pool: **1101 → 467 MB**; the rig's 1.84 GB private was, measured here, a 1.5 GB peak from
  the report build (the raw stream parsed into 144,194 row dicts = 696 MB of them) and allocator heap
  kept afterwards — both gone now.
- **The first page after the install** is no longer the page's job: `core/warm.py` builds the pool's
  facts and ideals at start-up, in the thread that already filled the verdict store — 37 folders, 159
  laps, 36 ideals in **53.6 s**, one folder at a time, never waited for by a page, skipping a folder
  being recorded, `SIMCOACH_WARM=0` to turn it off.

**The recording — one file per lap, and nothing heavy at the lap line** (G55 and your drive's log).

- **A lap is one binary file** (`laps/lap_NNN.colz`), created with the lap's first block and appended
  **once per second of driving**; the trailer at the line says the lap finished. No text is written at
  the line and the duplicate `raw.csv.gz` is gone: **a killed recording loses at most its last
  second** (33 rows measured), and `python -m ingest.recover` rebuilds every complete block. The facts
  are built **after** the line in a separate idle-priority process the recorder never waits for. Export
  renders the CSV from the record — byte-identical to the file the recorder used to write.
- **The steady 20 % of a core is found and gone.** It was not the frame path: the recorder rewrote
  `session.json` (write + fsync + atomic replace) whenever the game's `track_length_m` differed in *any*
  digit — **0.688 writes a frame** with the game's own jitter, 3–8 ms each on a Windows disk. A 0.5 m
  tolerance and at most one write per 5 s fix it; a frame now performs no file I/O at all.
- Numbers on one real 25 km lap: the writer's work at the line **889 ms → 27–122 ms**; the record
  **2.19 MB** for 12.12 MB of text, **every one of the 75 columns identical**, and the CSV rendered
  back from it byte-identical; CPU per frame 116 → **74 µs** (0.24 % of a core at 32 Hz); **7.4 MB per
  driven hour** steady (the rig's 101.8 → about 13 by the same ratio). A paced run records **320 of 320
  frames** in the 10 s either side of the lap line.
- **Old drives are converted too**: `python -m ingest.convert` (one drive at a time, `--dry-run` to
  look first) backs the drive up, renders each new record back to text and compares it with the file
  that was there **byte for byte**, and removes the old files only then; a drive it cannot prove is
  left exactly as it was and named with the lap and the byte that differed. On the drives here:
  **49.8 MB → 6.3 MB** for a 4-lap drive, 0 values differing.

**G45 K6 — a lap is tied by the closest evidence.** 16:04 lap 12 was tied to native lap 15 (2.868 s
away) because the tolerance was `max(0.5 s, 1 % of the lap)` = 4.6 s and the longest chain of loose
pairs beat the exact one; and native lap 15 was already 19:01 lap 5, so one native lap was tied twice.
A time-only "same lap" claim is now capped at **2.0 s** (the largest real one is 1.681 s on a 940 s
lap), pairs are offered nearest first, and the claims of one record lap are resolved across copies —
the strongest kept, every dropped claim answering nothing. 16:04's mapping is `{1:1 … 10:10, 12:11}`,
19:01 unchanged, no native lap tied twice, and the banner reads "…12 here are laps 1–10, 11 there".
`pb.record_copy` now states the record the PB uses (it said "no record" while the PB carried that
record's weather), and "vs best" prints a dash instead of "+0.000" on a drive with no best.

**And a store keyed by a folder's name**: `core.serve`'s report cache kept its answer under
`(folder.name, mtime)`, so a copy of a drive laid out under the same name and mtime was answered with
the driver's own folder's report — the cause of the rig's "14:37 alone still answers from `sessions\`".
It is keyed on the folder itself now. The other stores were checked and key on the path.

**Five test assumptions corrected** (not the app): a Windows path is `Path`'s business, the cache
test's stopwatch is 1 s (its reads were right on the rig: 58 of 58), a 27.98 s in-lap's line is 445
points, a folder with no ideal is agreement and not a failure (24 of 37 on the rig), and a hard link
that cannot cross a drive falls back to a copy.

## 0.3.23 — one unbroken ideal line, and the work done when a lap is saved

*Version note: 0.3.23 follows 0.3.22 — no number skipped.*

**G48 — the ideal line is one continuous line** (your decision of 2026-12-03, on Nordschleife T4:
"the ideal line has to be a continuous line"). The page no longer lifts the pen at a join: the join's
own samples are part of the same path, and there is **no dashed stretch, no ring and no dot** — nothing
is drawn at a join. The hover still names the sector, the stretch, the lap and the drive each part comes
from, and quotes the gap between the two laps at a join.

The band test the rig failed ("a point of the drawn line at 8400 m is outside its own band") has a cause
that is now measured: `track_limits` files each lap's lateral offset at *that lap's own* distance in the
reference grid's cell, so a lap that is the evidence can land outside its own cell — 2.37 m of offset
error at 8400 m on the 1134 drive, a cell 0.85 m wide with its floor on the reference line. Every drawn
point is now pulled inside the band of the drive that recorded it (131 of 1149 points on the 16:03 line,
the widest by 0.31 m) and the entry records `band_fixed`/`band_shift_m`, so the size of the fault is on
the record instead of hidden. The band's own framing is the next release's fix.

**Speed, disk and CPU — the permanent design, built.** Your complaint was right: the cache sizes were
guesses. The work has moved to where it belongs.

- **Each lap's facts are worked out when the lap is saved**, once (`laps/facts.py`): where the car was
  at every distance a sector boundary can name, the off-road excursions, a 2 m line — keyed on the lap
  file's own size and time, in the project's cache, never in the folder you record into. The drivable
  rule reads them: **1.17 s → 0.052 s** for a 13-lap drive, nothing warm.
- **One ideal lap per car + track + layout + conditions is kept on disk** and updated incrementally: a
  new lap compares its 200 m sectors with the stored ideal (one file opened), a deleted lap recomputes
  only the sectors it held (**no** lap file opened). The stored ideal is **exactly** the answer v0.3.22
  gave, on every field, on every drive.
- **Each lap also has a binary column file** beside its CSV (`laps/columns.py`, written at save):
  11.9 MB of text → 2.15 MB, read in **47 ms instead of 359 ms**, and every value is the text's own
  (float32 was tried and rejected: it moved `lat_g` by 1e-4). All eight pages compared are
  byte-identical with and without it.
- **The page is sent first and the ideal line after it**: the frame, the tick boxes, the legend and the
  map arrive at once, the line follows as a second chunk. The first byte with the ideal went
  **1588 → 802 ms** on this machine (62 ms warm over a real socket); the total did not move.
- **Memory is bounded in megabytes**, not in entries: one budget (`SIMCOACH_CACHE_MB`, 256 MB) with
  each entry charged what it costs. The five count constants are gone; RSS after six pages 1051 →
  975 MB, and 61.7 MB of caches inside the budget.

Measured here, end to end: the ideal **after a restart 13 ms** (was 3.7 s of work on this machine and
69–110 s for the rig's first page); a cold Lines page **19.5 → 12.9 s** (what is left is the Report,
not the ideal); a **200-lap** synthetic drive warms in **0.05 s** (was 0.58 s). The ideal laps are
unchanged: Nordschleife **7:11.914**, Sebring **2:04.381**.

**The disk half is not in this release, and here is why.** The column store sits beside the CSVs, so a drive
grows from 115.9 to **133.1 MB per driven hour** — a cache, not a smaller recording. Making the
recordings smaller changes the file format the contract promises, and the three measured options are
yours to choose: gzip the lap text (**3.8× smaller**), make the binary the record (**5.5× smaller**),
and drop the duplicate raw stream (**24 MB/h**). Nothing was thinned, deleted or added as a button.

**G45 — a copy takes only what is about the lap.**
- **K4** 14:37 lap 1 read "invalid – restart" because the native window started inside that lap and its
  reader said so — while the game recorded the lap `out, valid true`. A verdict about one *window's
  rows* (a restart, a jump, a pause) no longer travels to a copy that recorded the whole lap; the
  record's own game claim decides. The lap reads `out, valid, pit exit` again.
- **K3** 14:37 lap 2 said "timed" and "invalid – warm-up / out-lap" at once, because the other window's
  reason came with its validity. The reason now travels only when it is about the lap; the row says
  `invalid – the game invalidated this lap` — one reading.
- **K2** 16:04 lap 12 is native lap 11 (0.061 s apart) but a two-row lap 11 had shifted the numbering,
  so it kept "(conditions unknown)". Laps the same-number rule cannot tie are now matched in order by
  the same evidence, and lap 12 has its weather.
- **Validity "not known", with the safeguard you asked for** (and the check you asked for): an untied
  SimHub lap used to print "valid" only because a SimHub `session.json` writes `valid: true` on every
  lap. It now prints **"validity not known"** — and *valid* itself does not move, so `laps.pb.qualifying`,
  the PB and the ideal still count the lap: a drive recorded **only** through SimHub keeps its best and
  its ideal (measured on 14:37 alone: ★ 461.708, ideal 461.638; a synthetic SimHub-only drive is pinned
  by a test). **SimHub can report lap validity for some games**: `GameReaderCommon` carries
  `IsLapValid` and the bridge already asks for it, but each game's own reader decides whether to fill
  it and SimHub's base class answers `true`. Our own evidence (19:01: SimHub's flag disagreed with the
  native verdict on three of the four laps the rig could pair) is why a SimHub flag may take validity
  away and never grant it. A game confirmed to pass the game's flag through can be added later without
  any other change.
- The 14:37 test that expected a best of 461.708 now states both layouts: with its native recording
  beside it the game recorded the drive's only timed lap invalid, so `None` is the truthful answer.

**The cache test the rig caught** (`test_j4_ideal_cache`): it now asserts what the rule is about — the
**reads** (a warm ask reads no folder and opens no lap file; the one JSON it opens is the stored ideal)
— and keeps a generous stopwatch labelled as one. The 0.2 s the rig measured is the ideal's own splice:
one `state`/`join` per candidate lap per sector boundary, ~91 candidates on the rig's seven drives, and
not a folder being read again.

## 0.3.22 — the pages answer again, and a copy is answered lap by lap

*Version note: 0.3.22 follows 0.3.21 — no number skipped.*

**J4 (G48), the driver's "why the pages are no longer responsive? I can not change to lines, or
report": the Nordschleife ideal lap is cached again.** v0.3.21 kept the drivable rule's evidence for
**six folders** (`analysis.drivable._CACHE_ENTRIES = 6`), and one ideal ask reads the evidence of
**every drive it may add up** — seven on the Nordschleife. A cache below one ask's working set does not
degrade gracefully: the ask walks its sectors in a fixed order, so every ask evicted the folder it had
just measured and the next page read all seven again (30.5 s the first time, **24.9 s the second**).

- the bound is now the memory the answer costs (`CACHE_BYTES`, 192 MB — about 270 Nordschleife laps,
  three times the rig's own pool of seven), and `drivable.hold()` keeps one ask's folders for as long
  as that ask is open, so a corpus that outgrows the cache loses time and never the answer;
- measured here on a pool with as many drives as the rig's: the ideal's 2nd and 3rd asks **7.08 s →
  0.05 s** and **7.19 s → 0.02 s**, the same ideal to the millisecond; a **Report** page 7.64 s → 0.02 s
  the second time and a **Lines** page 9.46 s → 1.91 s (a pool of nine Nordschleife drives);
- `analysis/track_limits`'s own eight-folder cache was measured and left alone: an ideal render asks it
  zero times, and one band costs 0.22 s. It is named here as the same pattern should a ninth native
  drive ever share one track.

**J2 (G45/G53), the 17 failing tests: the record answers a copy's lap only where the two recordings show
it is the same lap.** The Report took a SimHub copy's laps from the native recording **by a fixed
offset**: 19:01 said "lap 1 here is lap 11 there" and took the type, the validity and the weather of its
laps 1–7 from native laps 11–17, though the pairing had matched only native **12–16 ↔ SimHub 2–6**. So
the 19:01 out-lap (311.255 s, its own rows, invalid) read a native flying lap's **"timed … valid"**, its
in-lap read as an out-lap, the 16:04 two-row lap (0.022 s) read "timed … valid", the 16:04 page showed
**17 rows for 14 laps**, and the 14:37 in-lap read "out".

- `laps.pb.record_laps` now says which lap of the copy is which lap of the record, one pair at a time:
  the pairing's own run of laps that ended on one clock when that run decided the pairing, and the same
  number only where the two recordings tie the lap (they end within 6 s, or they time it within 0.5 s or
  1 % of its length) when the two windows started together. A lap outside that is the copy's own, in
  full: the offset is where the numbering starts, never a claim about every lap.
- what the record supplies is **validity and weather** — the two things a SimHub window cannot see. The
  **type stays the copy's own**, because "out", "in" and "timed" are where *that window's* rows began and
  ended (G16a's place rule): 19:01 lap 2 is an out-lap by its own rows while native lap 12 is a flying
  lap, and both are true of their own recording.
- no row is ever invented: a lap the copy did not record is not shown (`17 rows for 14 laps` → 14), and a
  lap's validity and its "what happened" now say one thing (`valid` beside "the lap is not valid" is
  gone).
- the banner no longer claims a whole range: it reads "the laps 2–6 here are laps 12–16 there … every
  other lap keeps this window's own answer".
- three side defects the 17 tests needed: a merged row could add a lap the window lacks; the gain map
  could open on a lap the page does not draw (it now takes the report's own reference lap); and the
  hidden-lap count could count an invalid row the window never recorded.

**J1 (G45), History: one drive is one row, whatever its folders are called.** Monza that evening is three
folders — `…_2121_…` (SimHub, empty), `…_2121_…-2` (SimHub, seven laps) and `…_2122_…` (native, eight) —
and the native window pairs with **both** SimHub windows. `_fold` stopped at the first drive that
accepted a folder, and the empty window sorts first: the native joined it and `…-2` stayed a drive of
its own, which History printed as **"best 1:52.249 · +1.636 s vs the PB then"** against a lap that
window never recorded. A folder is now tested against every drive and the drives it pairs with are
merged, so one drive and its windows are one row in any name order; a drive still never takes a second
native recording (the rig's 21:21 and 21:22 Monza stay two).

**J3 (G48), the join labels: the number is the gap between the two laps.** Two neighbouring stretches
of the ideal lap share a boundary and the payload keeps one point per distance, so v0.3.21 dropped the
outgoing stretch's last point — and the pen's step at the join became the number the page quoted. On a
25 km lap that step is 17 m: the Nordschleife said **"the widest here is 20.23 m"**, 14 of 29 joins over
8 m, where the two laps are at most **1.71 m** apart. Now the outgoing stretch gives way by one
decimetre and is re-read from its own trace there, so the quoted number is the distance between the two
laps at the join — the same quantity the drivable rule bounds at 20 m — and the drawn length stays in
its own field. Measured on the same drive: **widest 1.72 m, joins over 8 m 0, joins over 2 m 0**, every
number within 0.02 m of the laps' positions read independently from the lap files, and **no ring** is
drawn on that drive. The clamp that keeps an invented join sample inside the measured band was also
fixed: it moved samples along the track by up to a metre; it is now a lateral shift, the fade is applied
once, and the sample is inset so rounding cannot print it outside — which is what the rig's failing
`test_g48_join_shape.py:423` was about.

**G53 (B and C), the last of the 21 rig failures — the tests were out of date, not the answers.**
(B) `same_conditions` is **True** for the 16:03-2 and 16:04 PBs, and that is truthful: the 11:34 drive
and the native 16:03 window were both driven `dry/cold`, the SimHub windows state no weather of their
own, and the record states it for them — so the PB was driven in the weather the drive it is offered to
was driven in. The two tests now ask `laps.pb.record_copy` — the question the merge itself asks — and pin
both layouts, so the development copy (no native beside the copy: `unknown`, False) and the rig (record beside
it: `dry/cold`, True) are one rule. (C) the 19:01 page no longer says "No timed lap to compare against
the best yet." because its lap 5 takes the native window's valid lap, which is the fix working; the test
now reads that sentence off the drive's own answer instead of asserting it.

**No sector changed.** No rule here chooses a sector differently — the cache returns the same answer,
the join number is a label, and the record answers a copy's *validity*, never its time — so the ideal
laps stand: Sebring **2:04.381**, Nordschleife **7:11.914**. Measured here: the ideal of the 16:03
Nordschleife drive is **440.732 s, 127 sectors, identical to the millisecond** before and after the
release (the same pool the development copy carries; the rig's own numbers are the rig's to confirm).

## 0.3.21 — one evening is one drive everywhere, and the ideal lap is a lap you could drive

*Version note: 0.3.21 follows 0.3.20 — no number skipped.*

**G45 finished — History and the Report now use the pairing the ideal lap already had.** The 29 Nov
evening is **one native and two SimHub recordings** (the SimHub window was restarted at 19:01), and the
pairing knew it — but `laps.history._fold` compared each folder only with the **first** folder of a
drive, which there is the *empty* SimHub `…_1603_…`: 19:01 was refused as "both SimHub recordings" and
never compared with the native one. History's grouping now tests a folder against **every** copy of a
drive, and never lets a second native in. Two more things the rig asked for:

- **a folder's clock is its longest sequential run.** `…_1603_…-2`'s lap files 1–7 were rewritten
  together at 19:02:45–54 (when the SimHub window restarted), so the whole folder read "not a clock"
  and only the 0.1 s lap-time rule could pair it, refusing laps 13/14 ↔ 3/4. The laps that *are* a
  sequence (8–17) are now the clock, and a rewritten block is ignored rather than fatal.
- **the record answers the copy.** The copy's pages take their validity and weather from the native
  recording of the drive — the SimHub Imola Report now reads **"· dry"** where it said
  "(conditions unknown)", and the 19:01 Report answers as the native window it belongs to (lap 5
  valid, the native's conditions). The copy's own words stay its own where they are about the copy:
  a SimHub lap's sentence still says how *it* saw the lap.

**G48 — the ideal lap is now a lap you could drive, and the drawn ideal line follows the track**
(the driver's decision of 2026-12-03: drivable, following the track's shape, and inside the track
limits).

- **What may be a best.** A sector is filled by a lap only when it can be driven as part of the ideal:
  the lap must not leave the road inside the sector **or in the run-in past it** (a sector that ends in
  a mistake is the run-in to it, and its "best" time is the missing braking — at Sebring T9 the ideal's
  4.253 s was lap 3's 136 km/h approach to a corner it never braked for), and the two sectors at a
  boundary must be **joinable** — their ends no more than **20 m** and **40 km/h** apart, bounds
  measured on the drives here (the widest honest join is 18.3 m and 34.4 km/h; the rig's refused one is
  23 m). A refused sector takes the **next-best drivable** lap, the quickest chain that satisfies every
  boundary, so the sum only ever rises — and the sentence names each sector it had to replace, and each
  sector nothing could drive cleanly. Here: Monza **1:42.013 → 1:42.550** (sector 11 was a lap that left
  the road at 2161 m), Imola **1:53.808 → 1:54.118** (sector 14; sectors 24 and 25 forced — the last
  corner is clipped on every lap), the Nordschleife 7:22.127 → 7:22.166.
- **The track's edge is measured, not assumed.** `analysis/track_limits` takes every point of the
  driver's laps where **all four wheels were on the road** (the game's own `terrain` columns, through
  `analysis.offtrack`'s surface codes) and turns them into the band the car has actually driven within,
  as a signed offset from a reference lap, per 2 m and smoothed over 16 m. It refuses a SimHub window
  and a lap without x/z rather than guessing, and a distance nothing measured is "no evidence", never
  "open". Nothing here comes from OSM (the real track today is not the game's 2023 Sebring) or from the
  game's packed files.
- **How a join is drawn.** A join between two stretches leaves and arrives **along the two laps' own
  directions** — a lane change — and every sampled metre is clamped into the corridor the two
  recordings together prove. A straight join is drawn only where the track itself is straight (its
  heading turns less than 3° across the join). The solid line stops at each join, the join is drawn
  dashed, and the rings stay where the two ends really are apart. Measured on the development copy: every
  drawn point of the line and of its joins is inside the band of the recording it came from (Monza
  1464/1464 solid and 100/100 join points, Nordschleife 1582/1582 and 804/804), the line's time is the
  Report's to the millisecond, and 16 of Monza's 20 joins are straight because the track is.

**G52 — the two tests the rig caught.** The Imola pairing test now matches the laps the two copies
**share by number** (the rig's native copy has 9 and its SimHub copy 7, its first file being lap 3)
instead of assuming equal counts; and the 15:47 test looks for the drive by its own name
(`2026-12-01_1547_…-3`, native) instead of a 29 Nov folder that does not exist.

**Open, found here.** `terrain` code **17 (dirt)** is not among `analysis.offtrack`'s off-road surfaces
(7 grass, 8 gravel, 26, 46, 47, 49): the rig read 17 as dirt from AMS2's shared-memory enum, and the
mapping is not confirmed against the game. It stays out until the driver confirms it on a lap the driver knows
put a wheel on dirt. G48 does not depend on it: Sebring's T9 sector is refused by the grass inside the
run-in and by the 23 m join.

## 0.3.20 — one drive's two windows paired by their laps, the ideal line with its holes and joins drawn, and the two sentences that were false or missing

*Version note: 0.3.20 follows 0.3.19 — no number skipped.*

**G45 — a native and a SimHub recording are paired by their laps, not only by their start time.** On
2026-11-29 the native window kept recording in `…_1603_…-2` all evening while SimHub reopened a folder at
19:01; because the two *started* hours apart, the app treated one afternoon as two drives. Its own
recording says otherwise: the same physical laps end at the same clock time (the rig's four laps 1–2 s
apart) and their times agree to 0.1 s. The rule is now:

- same game, track, layout and car, and **one native window against one SimHub window** — nothing else
  is ever paired;
- the two windows' laps for the same lap **end within 6 s on one clock** (the deciding test), and
  **at least three consecutive lap times agree within 0.5 s** (one lap of a run may differ: the rig's
  lap 14/4 is 1.7 s apart);
- the clock is the new per-lap `ended_utc` the recorder writes (additive on format 1) or, for drives
  recorded before it, the lap files' save times — **believed only when they are a real sequence**. A
  copied folder has one save time for every lap; it is refused, and the refusal says so ("its save
  times advance faster than the laps and are a copy time, not a sequence"). Without a usable clock,
  three laps within 0.1 s are still decisive.

Anything less keeps the folders apart, and `laps.pb.drive_pair` names the reason. Everything that asks
`laps.pb` follows: the all-time best, `one_copy`, History (one row per drive again) and the ideal lap,
which now reads a SimHub-measured sector from **that drive's native recording** — the native clock, up to
±0.03 s per 200 m. **Numbers that move on the rig:** the Nordschleife ideal (7:12.475 with 19:01 counted
as its own drive) now sums the native window's laps, the 19:01 Report's PB line and conditions sentence,
History's rows and gaps for that evening, and the rig's red test `test_the_ideal_line_splices_the_nordschleife_drives`
(G51), which should now pass because the line can be drawn whole.

**G47 — where a sector truly has no x/z, the rest of the line is drawn and the gap is a gap.** After G45 a
sector can still have no native recording at all. The line is now the stretches the recordings really
measured — **23 runs and 23 holes** on the 11:34 Nordschleife ideal here — and never a straight chord
across a hole. The tick box is offered, and the sentence naming the missing sectors and the folder that
has no x/z is on the page **without typing `?withideal=1`**: "19 of the ideal lap's 127 sectors have no
x/z to draw them — sectors 14 (2600–2800 m), 18 (3400–3600 m), 24 (4600–4800 m) and 16 more. They were
measured in <folder>…". The line's time stays the Report's.

**G48 — a join between two laps' sectors is drawn as a join.** Sebring at 2800 m: sector 14 (lap 3) ends
15.5 m outside the line and sector 15 (lap 4) starts 3.5 m inside. The pen now lifts at every measured
stretch, a join is drawn **dashed**, and where the two points are more than 2 m apart **a small ring
marks each of them** — a join is never drawn as a line anybody drove. A sentence beside the legend says
what a dashed stretch means and how wide the widest join is (Monza here: 20 joins, widest 3.4 m).

**G49 — the all-time-best sentence stops claiming a SimHub folder recorded x/z.** On a SimHub drive whose
all-time best is its own lap, the page said the best "has a line in <that same SimHub folder>, which
recorded x/z" — false. It now names the native folder that really has the line, or says it is this
drive's own lap whose rows carry no x/z either, or says no native recording of that drive is on disk.

**G50 — a drive with nothing to sum says why.** The native 15:47 drive's every lap is refused by
`laps.pb.qualifying`, so `theoretical_best` answers `None` and the pages said nothing at all. The Report
and the Lines tab now print the reason in the driver's words, naming the rule that refused the lap and
inventing no number: "your ideal lap — nothing to sum, because no lap of this drive may be compared:
lap 1 is an in-lap, not a timed lap (its rows cover 88 % of the lap). The ideal lap is built only from
laps that are timed, valid, usable, whole and possible for the track's length, and this drive has none."

**The check G46 asked for is untouched:** `laps.pb.qualifying` still admits only timed, valid, usable,
`whole` and `possible` laps, and the ideal lap still uses it. Nothing here loosens it.

## 0.3.19 — the copy of the record's clock, the ideal lap on every Report page, and the ideal lap as a line on Lines

*Version note: 0.3.19 follows 0.3.18 — no number skipped.*

**G42 — on a copy of the all-time best's drive, every lap is priced on that window's own clock.** v0.3.18
fixed the PB's own lap on the other window of the record, but every *other* lap of that copy was still
this window's rows against the **record's** clock, so the rig's SimHub Sebring lap 9 read
**"-0.187 PB"** — a lap that beat the record — while the native copy times it 132.525, +1.032 behind.
The two windows' clocks differ by about 0.6 s on that drive. Now a copy is measured against **this
window's own recording of the PB lap** (130.880 there, which gives lap 9 **+0.426**, the same number as
its "vs best", because on that window the record lap *is* its best); the PB's own lap still reads
**"PB 2:11.493"** (the record's clock, G40 (a)), and every other lap keeps its gap. A gain is printed
only when the **record's own copy** of that lap beats the PB too — the rig's rule — otherwise the cell
says why instead of a bare dash ("— *this window's clock makes the lap quicker than the PB and the
record's does not, so no gain is shown*") and the corner total is withheld with it, so no page can
claim a gain the cell refuses. The record's own Report is unchanged, byte for byte.

**G43 — the ideal lap is shown on every Report page, not only the one with the corner table.** The
ideal lap is a fact about the **drive**, but it was appended only on the page that carries the corner
table, so four earlier exits dropped it: no timed lap to compare (a one-lap drive like the rig's 15:47,
and 19:01 in the development copy), a lap whose file cannot be read, an out-/in-lap's note, and "no corner
analysis". It is now measured once at the head of the section and every one of those pages ends with it,
with the same sentence; the page with the table keeps the paragraph exactly where v0.3.18 printed it
(the 11:34 Report is byte for byte identical, and the three table-less 19:01 pages differ by exactly
that one paragraph).

**G44 — the ideal lap as one more line on Lines** (the driver's decision of 2026-12-02). It is a tick of
its own beside the laps and the PB: **`ideal 1:42.013`**, its own colour (**#ea580c**), **unticked when
the page opens**, counting towards the six places, and the tick travels with `&laps=` so changing lap
never drops it.

- **One line, joined from the sectors' own recordings.** The line is a splice: each 200 m sector from
  the lap that measured it, joined end to end on one distance axis, with a **tick where each sector
  starts**. Hovering the line names the stretch: *"ideal, sector 7 (1200–1400 m), lap 14 of
  2026-11-29_2140_…"*.
- **Native recordings only** (B7). A sector measured in a SimHub window is drawn from **that drive's
  native copy** — `laps.pb`'s own "one drive, two windows" rule — and the hover says "(its native copy)".
- **It is the Report's ideal lap, not a second one**: the same `theoretical_best` call over the same
  folder set in the same conditions, so the legend's time and the Report's sentence are one number
  (Monza: `ideal 1:42.013`, 29 of 29 sectors; the entry's sectors are `theoretical_best`'s own).
- **A drive with no x/z draws no line and says why**, and names the native folder that holds the part
  of the line it can show: *"The ideal lap — 7:34.441 — has 28 of its 127 sectors on a line in
  <folder>, which recorded x/z; open that drive's Lines tab to see it. The other 99 sectors were
  measured in a drive that recorded no x/z (B7), so no single line covers the whole lap."* When no
  sector's drive has x/z at all, the sentence says that instead.
- **An ideal the Report will not quote is not drawn**: the page prints the Report's own reason
  (G35d's "cannot be quoted" sentence) rather than a line nobody can compare.
- A Lines page that does not ask for it draws exactly what it drew before; the line is joined last, in
  its own colour, and the zoom, pan, whole-lap button and hover box are untouched.

**Found and not fixed (not in this release's items).** On a SimHub drive whose all-time best is *its own*
lap (a SimHub-only drive that holds the record), the G35e sentence says the best "has a line in
<that same SimHub folder>, which recorded x/z" — which is false, that folder has no x/z. It needs the
same "name the native folder, or say none has one" treatment G44 now gives the ideal. Not changed here
because it is not what this release asked for; say the word and it is the next release's first line.

## 0.3.18 — the PB follow-ups from the v0.3.17 check: the PB named on its own lap, the copy of the record priced as the record, the Lines map and the corner breakdown against the PB, and five tests that read the whole `sessions\` folder

*Version note: 0.3.18 follows 0.3.17 — no number skipped.*

**L19 adopted (the rig's own fix, G37).** The server wrote `<button disabled>no invalid laps here</button>`
and the page script's `apply()` then rewrote the label to "Hide invalid", and nothing greyed a disabled
button — a normal-looking button that does nothing, which is the confusion G37 was meant to end. The
script now leaves a disabled button alone and `button:disabled` is drawn at half opacity with a default
cursor. The old test only read the server's HTML; the new one **runs the page's block** in `quickjs`
against a disabled button and proves the label survives, and its enabled counterpart still prints the
count.

**G39 — on the drive that holds the PB, the lap says so.** v0.3.17 dropped the duplicate PB tick box on
that drive (right), which left the lap list reading only `4 ★` and nothing on Graphs or Lines saying it
was the record. It now reads **`4 ★ PB`**, one tick box, and the replay's sentences and dot titles say
**"one dot on ★ PB lap 4"**. The label is `_pb_own_drive`'s own answer plus the PB's lap number, so the
box and the name cannot disagree, and a PB that belongs to *another* drive keeps its own box and its
clock (`PB 7:21.171`).

**G40 (a) — the copy of the record is priced as the record.** `pbcompare.pb_gaps` only called a lap the
PB when the report's session id equalled the PB's, so on the SimHub copy of a native record the record
lap was measured against itself: the rig's Sebring lap 8 read **"-0.613 PB"** (native clock 131.493,
SimHub clock 130.880). `_pb_drive` now asks once whether this folder is a copy of the record —
`laps.pb._same_drive` for the pairing and `one_copy`'s direction for which window is the record, so two
native drives a minute apart stay two drives — and the cell names the record's clock instead:
**"PB 2:11.493"**. On the development copy the Imola SimHub copy read `+0.003 (conditions unknown)` and now
reads `PB 1:58.866 (conditions unknown)`; the native copy is unchanged at `+0.000 PB`, and every other
lap keeps its gap. `pb_time_went` asks the same helper, so the corner comparison and the cell agree.

**G40 (b) — the Lines map is measured against the PB when that is what is ticked.** On the rig's 15:47
drive (one invalid lap, the PB ticked) the heading read "Time gained and lost — **lap 3 against lap 3**":
the map had no second lap of that drive and fell back to the lap's own number, so the colours were the
lap against itself. `charts.gain_map` now takes the reference from the PB's folder through the same
loader, and the heading, the sentence and the hover say **"against the PB"**. A drive that keeps a lap
of its own is untouched: its Lines page is identical except for the script's new helper, which returns
the old words when the reference is a lap of this drive.

**G40 (c) — the corner breakdown against the PB when the drive cannot compare by itself.** With the PB
ticked on a drive whose only lap is invalid, Graphs still said "No corner breakdown … the reference lap
has no losses of its own; tick another lap above". Two shapes produced it: a drive with **no reference
lap at all**, and a lap the Report declines to compare (a stall or a jump inside it). The windows can now
be found on the ticked lap itself (`table_from="lap"`), a lap the Report does not compare is measured
**with the Report's own sentence beside the number** (`uncharted=True`), and an empty breakdown prints
the reason the measurement gave. The Report's own path is unchanged — the 11:34 Graphs page is byte for
byte identical before and after.

**G40 (d) — the header states the weather the drive recorded.** The sentence read the drive's weather off
its **usable** laps, so the native 15:47 drive — whose rows all say `dry/cold` — read "(conditions
unknown)" after its only lap was deleted. It now reads the weather from the drive's **recorded rows**:
that drive says `dry/cold` (the PB's own weather, so nothing is added), a SimHub drive still says
"(conditions unknown)", and a drive with no rows at all still says unknown.

**G41 — five tests read the whole `sessions\` folder as if it held only their drive.** On the rig that
folder holds 40 drives, both windows of each, so `sessions.list_session_folders(<drive>.parent)` handed
the foundation a corpus the test never asked about: History's trend gave 12 track rows for one drive,
`drives_considered` was 2, `len(folders)` was 40, the Monza ideal read 101.713 s and the jump cell went
unnamed. `tests/real_drives.py` now answers **`own(drive)`** — the drive and its copies, `laps.pb`'
`_same_drive`'s rule — and **`same_track(drive)`** for the pool an ideal lap may add up (`identity`'s
rule). The five tests use them; the Nordschleife jump assertion still runs here and **skips with a
reason** on a machine whose other Nordschleife drives fill that sector instead. Verified in the rig's
shape: with a `sessions\` folder holding 14 drives the five tests gave 2 failed / 3 passed before this
change and 5 passed after.

**Not in this release.** G30 (manual) and G31 (README) stay on the driver's to-do; G34 (modularity) later.

## 0.3.17 — the PB follow-ups from the rig, the Lines hover box, per-tab invalid counts, and a gear chart that shows a shift as a step

*Version note: 0.3.17 follows 0.3.16 — no number skipped.*

**G35 (a) — one physical lap is one PB, and it is the native copy's.** The native and SimHub windows of
one drive record the same lap a few milliseconds apart, and `laps.pb` still let both compete: the
quicker clock won, so Sebring's PB was the SimHub copy's 2:10.880 while the native copy of that lap is
131.493 s — and the native Report printed its own ★ lap at **+0.613 vs all-time best**. Monza was the
same story (105.956971 through SimHub, 105.957419 native), the one failing rig test. `laps.pb.one_copy`
is now the one rule — one folder per drive, the **native** copy whenever the drive has one — and
`personal_best`, `personal_bests` (the History card) and `analysis.theory` (the ideal lap) all ask it.
A drive recorded through SimHub alone still gives its own PB; nothing else recorded it. The same rule
now answers **History's row for a drive**: it used to be "whichever window timed it quicker", so
Sebring's row showed the drive **beating by 0.613 s the record that is its own lap**. The row, its gap
to the PB and the PB itself are now one lap.

**G35 (b) — the header's conditions sentence is the rows' sentence.** On a SimHub drive (conditions
`unknown`) the header said "lap 8 · dry (**different conditions**)" while every row said "(conditions
unknown)"; the native 15:47 drive with no usable lap left said "different conditions" about a weather
nobody could assert. Both came of reading `same_conditions`, which is False whenever the PB is not *in*
this drive's keys — including when this drive states none. `laps.pb.conditions_sentence` is now the one
decision (nothing / "conditions unknown" / "different conditions"), used by `PersonalBest.conditions_note`
for the header, by `analysis.pbcompare.conditions_sentence` for the Report's per-lap cell; the PB's own
weather is printed only while that sentence is empty.

**G35 (c) — the PB is named "PB", offered once, and measurable against.** In the replay's sentences and
the Graphs hover the all-time best is `PB` (with its time in the label) instead of a lap number of
another drive — on the 15:47 drive "lap 4" was a deleted lap. On the drive that *holds* the PB the PB
tick box is not offered beside the ★ lap it duplicates, and with the PB ticked the corner waterfall
measures this lap **against the all-time best** instead of saying "the reference lap has no losses".

**G35 (d) — the ideal lap no longer adds up cells that are not sectors.** Sebring read 2:01.992 across
"1 drive (5 laps)" against a best of 2:10.880. The sum was taking cells that were not 200 m of this
track: a recording that jumps (lap 4 of the 19:01 Nordschleife drive timed its first 200 m in 0.167 s —
4 300 km/h — and that one cell was 2.69 s of the page's number), a cell from another copy whose sector
bounds sit a metre or two away (a **197 m** cell beating a **203 m** one), and a cell measured over a
stretch the lap did not drive. Now: a cell fills a slot only when the folder puts the same sector on the
same tarmac (`EDGE_M`), only when the lap measured the whole slot, only when its speed is a speed a car
can drive (`MAX_SPEED_KMH`), and only when it is not quicker than half the next-best measurement of that
sector (`OUTLIER_RATIO`, measured: best/second-best ≤ 1.10, median 1.01, over 127 Nordschleife sectors).
When the evidence cannot carry a sum — every sector measured, fewer than half measured on one lap only,
and no more than 20 % under the best lap driven — the page prints **no time**: "your ideal lap cannot be
quoted: …" and says why. On the development copy: Nordschleife 7:18.077 → **7:20.732** (one sector re-measured
because its quickest cell was a recording fault), Monza 1:42.013 and Imola 1:53.808 unchanged.

**G35 (e) and (f).** Lines on a SimHub drive (no x/z) now names the folder that holds the all-time
best's line, and the two ideal-lap tests find their drives the one way this project finds a drive
(`real_drives.drive()`), so they run on the rig instead of skipping.

**G35 (g) — the Report's ideal-lap grid is cached per folder, on disk.** The 25 km Nordschleife page
went from 14–17 s to 29 s because the grid was measured again on every render. It is now measured once
per folder identity (`core.session._folder_key`, the key `laps.pb` uses) and written to
`.cache/theory/<sha>.json` with a fingerprint of the files that decide a grid, so a restart does not
read 25 km of rows again and a rebuilt analysis expires the record. Measured: second load Monza 6.52 →
**5.81 s**, Nordschleife 16.72 → **13.89 s**, the ideal's own share 0.70 s → **0.00 s** and 2.94 s →
**0.00 s**. The PB comparison was measured too (0.63 s cold, once, on the opt-in path) and was already
keyed per folder.

**G36 — the Lines hover readout is a floating box beside the cursor.** It was a line under the map at
y = 982 in an 875 px window, so hovering did nothing the driver could see. It is now a box inside
`.linemapwrap`, `position: absolute`, 88 % opaque with no blur (G12's rule), placed from the pointer and
clamped to the wrap, hidden on `mouseleave`; the line under the map is gone.

**G37 — Hide invalid counts the laps that tab shows.** On the 19:55 drive Graphs and Lines said "Show all
(2 hidden)" about two out-laps those tabs never list. The number is now the invalid laps **that tab can
show**; with none the button is greyed and says **"no invalid laps here"**. Report and Session unchanged
(here: Imola Report 4 / Graphs 3, Monza 17 / 11).

**G38 — a shift is a step, and a real neutral has a name.** AMS2 writes gear 0 for a moment at almost
every shift with the clutch in (19:55 lap 4: 118 of 124 shifts; lap 6: 122 of 130; 54–884 ms, median
~170 ms), and the decimated gear chart drew some of them as 40–50 m drops to zero — or not, depending on
the zoom. `analysis/gears.py` is now the one rule, and both the chart payload and the analysis ask it:

- a gear-0 run at most **0.30 s** is the shift cut, whatever the pedal did;
- up to **1.00 s** it is still the cut when the clutch was pressed during it (AMS2 holds the box at 0
  after the pedal comes up: the 16:03 drive's 2→3 at 437 m presses, releases for 0.6 s, presses again);
- anything longer, or with no press at all, is a **real neutral**: a dashed mark at its distance at
  every zoom and a hover label naming it ("neutral 0.85 s at 879 m"); one the car stood still through
  (`ROLLING_M`) is a standstill, not a neutral.

The drawn channel is the step (a cut is filled with the last gear engaged), the crash detector's "in
neutral through the braking zone" reads the cleaned channel (the Kallenhard 24 s run is still a neutral
by a factor of twenty), and the Report's apex gear no longer says "in neutral" because the apex fell
inside a shift cut. The clutch column costs +1.5 % on a 13-lap read.

**Two parts of this release were finished from work left incomplete.** The ideal lap (G35d, G35g) and
the gear blips (G38) had been started but not finished; their patches, proofs and measurements were read,
checked and merged rather than started again.

## 0.3.16 — the all-time best lap: compare every drive with your best ever, and History's part-lap fix

*Version note: 0.3.16 follows 0.3.15 — no number skipped.*

**L18 adopted — History named a part-lap the drive's best (your rig fix).** On the 15:47 Nordschleife
drive you crashed on the grass at 22.5 km of 25.4 km and AMS2 sent the car to the pits, but the game
still called that lap `timed, valid`, so History printed "best 7:17.578" and a "new best" badge while
the Report gave the lap no ★. The fallback now skips a lap the reader has **measured** as not whole or
impossible; a lap it could not measure keeps the old rule. A test builds that exact folder (one lap cut
to 89 % of the track, the game's claim kept) and proves History says "best —" with no badge — and that
the drive with real laps keeps its own best. **And the stored answers now expire when a rule changes**:
the cache's fingerprint names every file that decides one (`laps/read.py`, `laps/classify.py`,
`laps/authority.py`, **`core/session.py`**), where it used to name only the first two — which is why a
fix in `core/session.py` kept serving old answers on the rig until each folder changed on disk.

**G33 — the all-time best lap (PB) from any drive.** Every drive is now compared with the quickest lap
you have ever driven in that car on that track, not only with its own best.

- **What may be a PB** (a) — only a lap the one authority states as usable, timed, valid, **whole** and
  possible: the L18 lesson applied to the record itself. Same car, track and layout. The native and
  SimHub windows of one afternoon are **one drive**, counted once, with the native copy kept for Lines
  (it alone has x/z). A drive or lap you delete simply hands the record to the next best.
- **Conditions** (b) — same conditions by default. `unknown` — what a SimHub window records — is a
  **wildcard**: it never excludes a lap, and the page says "conditions unknown" rather than claiming a
  difference. Only two known-but-different labels say "different conditions". A switch asks for "all
  conditions" when you want it.
- **Any lap of any drive** (c) can be the reference: the PB is only the default.
- **Report** (d, e, f) — a **"vs all-time best"** column beside "vs best" (a lap that beats the PB, or
  is it, marked `PB`), the three ranked corners measurable against this drive or the all-time best, and
  **your ideal lap** under them: the best 200 m sector of every part of the track, added up, from whole
  and valid laps only, each drive counted once, rounded up so an estimate is never optimistic — and it
  says it is not a lap you drove. On your Monza drive: 1:42.013 against a best of 1:45.957.
- **The PB under the title** — `★★ all-time best 1:45.957`, with **the date a link** that opens that
  lap, and the conditions switch beside it.
- **Graphs and Lines** (g, h) — the PB as one more tickable lap, `PB, 1 Dec`, drawn in its own colour
  with its own traces, its time-gap line and its ghost dot; a SimHub PB is drawn from the native copy
  and the page names which folder it read. It counts towards the six laps.
- **History** (i, j) — **one compact card per track and car** at the top: the time, the date as a link
  to the lap, the conditions. And every drive's own best now carries its gap to the PB **as it stood
  then** — the best of the drives strictly earlier — so a faster lap driven later cannot rewrite what
  last week's drive was up against. No earlier drive, no gap.
- **While driving** (k) — the data is ready (a PB is one call away with its own clock); the live gap and
  the "PB" message go in with the overlay (v0.8).

**Numbers this release is held to.** The two Report columns subtract to the millisecond on the PB's own
drive; the PB compared with itself is 0.000 in every corner; a lap's PB gap is `laps.classify`'s own
rule (an out-lap, a part-lap or a lap with no rows gets `—`, never `0.000`, and a whole invalid lap
keeps its number as "vs best" does). The PB lap's corner comparison reads only that lap's own file, so
no page builds another drive's whole report (12.9 s and 1.1 GB on the 13-lap Nordschleife drive
avoided); the first ask costs 0.98 s and every later one 0.3 ms. The ideal lap measures the Session
tab's own grid: 0.68 s once for Monza, cached.

## 0.3.15 — three tests the rig could not run, and what the memory was doing

*Version note: 0.3.15 follows 0.3.14 — no number skipped.*

**G32 — three of our own tests asked for data the rig does not have.** Nothing in the app failed on the
rig; three tests did, and both faults were ours.

* `test_g28_one_answer` looped over Imola SimHub laps 2, 6 and 7 to prove that an invalid lap keeps its
  words, and the rig's copy of that drive lost laps 1 and 2 when you deleted them on 30 November — so it
  raised `KeyError: 2` while the sentence it was checking was fine. **Lap 4**, the lap the defect is
  about and the one every copy has, stays pinned by number; the invalid laps and the sentence each one
  carries are now read from the Report that copy builds, and each is checked against the tick box and
  the Session strip. A copy that loses even lap 4 skips with a sentence naming the drive's laps and its
  `deleted_laps`; one with no invalid lap says so instead of passing quietly.
* `test_l16_l17_rig_fixes` read `.scratch/rig_monza/sessions`, a folder only the development copy carries, and
  raised `FileNotFoundError` instead of skipping. It now **builds its own drive** — nine laps, positions,
  one spun lap — through `ingest.synthetic`, so `?laps=8,8` is proved on every machine, the rig included.
  With no drives on disk at all the module is 8 passed and 0 skipped; with both L16 guards taken back out,
  4 of its 8 fail, so the defect is still the thing it guards.

**G32 — the memory: measured, and not what it looked like.** The rig's first v0.3.14 run died on a
`MemoryError` and took Windows with it, and could not be reproduced. Measured here: the whole suite peaks
at **2.87 GB**, the same 2.9 GB the rig saw. It is **not** a test holding rows — dropping every app cache
after every test moves the peak only 2.87 → 2.71 GB, and the process still ends at 2.33 GB with all of
them empty. It is eight to ten whole-stream parses of the 16:03 drive's 42 MB `raw.csv.gz`, each about
0.9 GB while it is alive, whose freed memory the allocator does not hand back to Windows — which is why
the rig saw a 2.9 GB peak with 17 GB still free. One test did parse that same 144,194-row stream **twice**
for a single assertion about `rows_read`: `test_restart_cut` now reads the parse the classifier already
made, and a counter fails it if the file is ever read twice (that test alone: 1,177 → 1,057 MB). Its
three re-parses of the 11:34 drive in `test_classify` are noted and left — that drive is a fraction of the
size.

## 0.3.14 — one answer per lap, and the two server errors behind it

*Version note: 0.3.14 follows 0.3.13 — no number skipped.*

**G28 — a valid lap can no longer read "crashed".** On your Sebring drive the ★ best
lap said `8 ★ crashed` on Graphs and `valid` in the Report. The chain: `analysis/crash.py` *infers* an
impact, and `analysis/report.apply_crash_labels` wrote that inference into the lap's `reason` key — the
key that means "the game threw this lap away" — on laps the game had **accepted**, and the Graphs/Lines
chips and the Session strip printed that key as the lap's state. The inference is now an
**explanation, never a verdict**: an accepted lap keeps `valid`, says what kind of lap it is (`in-lap`,
`out-lap (pit exit)`) and says beside it `hit something, lap still valid`; a lap the game threw away
says exactly what it said before (`invalid – crashed, restarted`, `invalid – pit entry`), and the
Report still explains every impact it finds (`crashed: lap 2 — Crashed at 1744 m …`). One reader,
`laps.authority.lap_state`, is what the chips, the legend, the Session strip and the Session table ask,
so the tabs cannot spell a lap differently again. The defect reproduces three times in the development copy
(1604, 1437, 1901); a new test compares **every lap of six drives** across the tabs with the Report.

**G27 — the replay gives a gap only to a full lap.** Your native Sebring sentence read
"lap 6 **-37.450 s**" for a pit in-lap, which says 37 s faster than the best. A number is now given only
to a lap the Report's own "vs best" rule gives one to (a timed lap that is a lap — an invalid whole lap
still keeps its number, as the Report does); an in-lap, an out-lap or a lap the recording jumped inside
is named instead — "lap 6 is an in-lap, no gap" — and keeps its dot, its colour and its place. A replay
of full laps reads word for word as it did in v0.3.13.

**L16 and L17 adopted — the two server errors your rig fixed.** `?laps=8,8` (one lap in the list twice)
answered **500** on Lines, because the replay built two dots on that one lap and no other; the panel now
keeps each lap once, the list is read as a set in order, and the remembered choice is stored clean so a
duplicate cannot travel back. `/` answered **500 right after a lap took the drive's best**: an answer the
start-up sweep stores carries no `session_id`, track or car, so the comparison raised
`KeyError: 'session_id'` (and, before that, compared the lap with every track at once). Those keys are
now filled from the folder name and its small `session.json`, and a drive that cannot be identified is
left out of the comparison rather than guessed at. Both are pinned by tests that fail on v0.3.13, and
`tests/test_page_scripts.py` now renders the same pages alone and in the full run.

**G29 — the timing test the rig could not meet.** The first read of the 16:03 drive is
asserted under a ceiling, and 3.0 s sat **below** what the rig takes for it (3.55 s alone, 3.57 s in the
full run — the same call takes 3.26–3.38 s there under v0.3.11, so it was the machine, not a
regression). The ceiling is 5.0 s with those numbers written into the test, and a second test fails if
anyone lowers it back under the measurement. The real guard is unchanged: the second call must be at
least ten times faster, which is what catches the v0.3.4 cache regression (it made the *second* call
slow too).

**G26's remainder — `quickjs` in the install list.** `quickjs>=1.19.4,<2.0` under `# tests` in
`requirements.txt`, so a fresh install runs the page-script tests instead of skipping them; the
pure-Python gate (`installer/script_check.py`, `tests/script_audit.py`) is untouched and still what runs
where there is no engine.

**And one the release found on the way.** The page-script audit read a regex that follows an arrow —
`(p) => /^\d+$/.test(p)`, ordinary code — as a division, and reported `$` as a name that is never
declared. `=>` is a regex position now, pinned by two cases, and the audit still names both L14 faults.

## 0.3.13 — the other ten animations: an entrance, never the drawing

*Version note: 0.3.13 follows 0.3.12 — no number skipped.*

**G21's remaining ten, and the one rule they all follow.** Every one of them is an **entrance**: the page
is drawn whole by the server, the animation only moves what is already there towards where it already is,
and the last frame is the page you would have had with motion off. That is checked literally — the pages
are rendered from v0.3.12's tree and from this one and compared, and the only differences are the new
scripts and one class on a star. `full` runs them; **calm** keeps only the four that teach (the ghost
replay, the gain map, the linked cursor, the live car dot — of this release only the gain map sweep is one
of them); `off` runs none; `prefers-reduced-motion` never buys more than calm. Nothing runs on a timer,
nothing touches the page before the switch has answered, a hidden page asks for no frame at all, and the
page keeps its single two-second poll.

**(2) the gain map sweeps** round the Lines tab from the start line in the order the lap was driven,
900 ms — the one of this ten that **calm** runs, because it teaches.

**(7) the Graphs traces draw left to right**, 950 ms, then their own dash pattern goes back: a zoom or a
ticked lap redraws whole and is never animated.

**(4) the ★ glints** once — the Report's best lap and the Graphs, Lines and Session legends: one shared
class and one 0.9 s keyframe, full only, gone under reduced motion.

**(5) the time-lost lines and bars grow in, biggest last.** The Report's three ranked corners grow in
smallest first so the biggest lands last. The corner waterfall on Graphs grows its bars up from their
baseline in the same order — the bar drawing the biggest loss lands last, in the bar's own place, without
changing one bar's markup.

**(6) the lap times count up** on the Report: every time in the Laps table runs from `0.000` to the
recording's own string in 620 ms, in tabular figures so no digit moves its row, and the last frame is the
server's own text — not a number formatted again.

**(8) a new-best badge on History**, glowing once. A drive is a new best when it is strictly quicker than
every earlier drive in the same car, on the same track and layout, in the same conditions — the
contract's own comparison key, so a dry lap cannot take a wet one's record. The badge is information
and is always printed; only its glow is the animation.

**(9) the progress table draws in** oldest first, and **(11) the sector grid flashes** its own purple,
green and yellow in a diagonal wave — a cell's colour is never rewritten, only its opacity, so the grid
stays the grid.

**(12) the mark reacts.** While a drive is being recorded the wheel scene turns 2.2× as fast — an
addition, so the three scenes still cycle and the ten-times growth still plays every cycle, on `/`, in
every motion mode (L15). When a lap takes a comparable record the mark bursts once, on `/` on the reload
right after the lap where you actually set it, and on History.

**(14) a colour-mode switch scatters the dots** and gathers them again in 0.9 s; the last frame is the
cycle's own frame, dot for dot, and the mark's only guard is the OS's reduced-motion setting.

**How it is held.** Every entrance is pinned twice: in pure Python — the markup the server printed, the
script the page carries, the name it asks and that it teaches nothing — which is what runs on your rig,
where `quickjs` is absent; and in `quickjs`, which pumps the frames by hand and checks that the first frame
differs from the last and that the last is the drawing. The page-script gates pass on every page.

## 0.3.12 — the click map is back, the star means the best lap, and a check that reads the scripts without quickjs

*Version note: 0.3.12 follows 0.3.11 — no number skipped.*

**L14 adopted — two page scripts the G21 rewrite broke (your rig fix).** Clicking a chart on Graphs threw
`cornerAt is not defined` (the rewrite deleted the helper `drawMiniMap()` still calls), so the pop-up map
with the whole track never opened; and the Lines hover set `nearestPublished = distance` two lines before
`const distance` existed, so the readout under the map died on every hover. Both fixes are taken
verbatim from the file you sent, and a `quickjs` regression now runs **every** served script, clicks a
chart and hovers the Lines map — either fault fails it.

**L15 adopted — the logo animates all the time (your decision).** `switchedOn()` always returns true, so
Full / Calm / Off govern the page's other animations and never the mark; the OS
`prefers-reduced-motion` setting still gives it one still frame, in every mode. The test that pinned the
old rule now pins the new one.

**G26 — a page-script check that runs without `quickjs`.** 48 script tests skip on the
rig because `quickjs` is not in its `.venv`, which is how both L14 faults reached you. `tests/script_audit.py`
is a pure-Python reader (a lexer that knows comments, strings, templates and regexes, and a scope walk)
that reports a **call to a function defined nowhere**, a **`const`/`let` used before its declaration**,
and a **name never declared**, over the main page, History and all four tabs — wired into
`release_check --scripts`, so the gate you already run covers it. Proven the hard way: on the shipped
v0.3.11 tree the gate now **fails**, naming `cornerAt()` and the `distance` line with the browser's own
messages; on this tree it passes.

**G23 — one dot per lap in the ghost replay.** With three laps ticked there are three
dots, four with four (up to the six the page allows), each in its lap's colour with the ★ on the best
lap, and the closing sentence gives **every** lap's gap to the ★ at the line ("finished — lap 4 +2.150 s,
lap 8 +0.719 s, ★ lap 3; the laps' own clocks, pauses taken out"). A lap with no positions is left out
of the replay with its own sentence and Play stays live. Speeds, clocks, progress, Play/Pause and the
"off still runs on Play" rule are unchanged.

**G24 — the logo's wheel grows, every cycle.** After the spokes are drawn the wheel
grows smoothly over 1.5 s to ten times its box (≈220 px), holds for 0.6 s so the blue and red read,
shrinks back over 1.5 s, and the cycle carries on. **Every cycle.** The hub does not move: the growth is
drawn in a second, transparent canvas fixed on the mark's centre that takes no clicks, and the part past
the top of the window (the left on a narrow one) is cut off — the crop you asked for. The cycle went from
10.8 s to 14.4 s. Under reduced motion the layer is never drawn at all.

**G25 — the star means the best lap, and only that.** The ★ and the charts' reference
were one value, and a reference falls back to any complete lap, so a session whose only lap was a pit
out-lap made it the ★. The star now comes from the authority's answer — a lap must be **timed and valid**
to wear it — and stays empty until one exists, while `reference_lap` is untouched so the charts keep
their baseline. Checked on a real folder pruned to its out-lap: no ★ on Report, Graphs, Lines or
Session, and it lands on the first valid timed lap when one arrives. The 1604 test that compares two
copies of one drive now skips when both resolve to the same folder, with the reason said.

## 0.3.11 — the page can be stilled, and four things move

*Version note: 0.3.11 follows 0.3.10 — no number skipped.*

**L13 adopted — the logo's wheel has its spokes in colour (your rig fix).** Taken verbatim from the
`core/serve.py` you sent: spoke 1 blue (43,125,233), spoke 2 red (229,56,59), the third the page's own
colour, a fifth value per dot blended through the morph so the tint fades in and out, still one fill
per dot. A `quickjs` test now runs the wheel frame and reads the fills back: one blue, one red, the
rest the page colour.

**G21 — the motion switch and the driver's control.** One setting for the whole
page, in three states: **full** (everything), **calm** (only the four that teach — the ghost replay, the
gain map, the linked cursor and the live car dot), **off** (nothing moves by itself; the ghost replay
still runs when you press Play, as you asked). It is remembered, applied before the first paint, and
`prefers-reduced-motion: reduce` is respected even in `full`. The control is your design: a slim
column **fixed at the left edge, vertically centred**, faint until you touch it, one icon that opens to
the three choices on hover or click, the page keeping a gutter so it never covers a number, a line or
the track; on a narrow window only the icon. The logo obeys the switch too — one still frame in `calm`
and `off`.

**And four of the fourteen animations, in the order you suggested.** (1) **Ghost replay** on the Lines
tab: two dots drive the ★ lap and the compared lap round the track at real speed, with Play/Pause,
1×/2×/4×, a progress bar and a closing sentence; it never starts itself, one `requestAnimationFrame`
chains the next only while it plays, and a hidden page asks for nothing. (3) **Linked cursor**: one
distance shared by the Graphs, the pop-up map and the Lines map — hover or drag and the same point is
marked on all of them, a click pins it, Escape or a click elsewhere releases it; it is remembered per
session and it stops following under `off` (a click still shows the map). (10) **Live car dot**: while
a native session records, a small map on the run page shows the car, fed by the page's existing
2-second poll (the position and a thinned outline are additive keys on `/api/live/state`); a SimHub
session has no positions, so the panel is absent rather than empty. (13) **Waiting note**: when a
click or a tab takes longer than 600 ms, one "reading your laps…" note appears with the mark, and is
gone on page load, Escape or after 20 s; it is never armed on a hidden page and stands still under
`off`. The other ten (the glint, the growing bars, the counted-up times, the tracing curves, the
new-best glow, the progress draw-in, the sector flashes, the logo reactions, the theme scatter) are
the next release, as you planned.

**G20 — a recording is not a damaged stream.** On the Laguna Seca drive the SimHub
Report said the stream "is truncated … recorder killed mid-write" **while the session was still
recording**. It was right about the bytes and wrong about the meaning: a live gzip member has no
trailer until the writer closes it, so *every* recording read as damaged. A recording is now a state of
its own ("still recording: the last lap is not finished yet") and only a finished stream is judged: the
16:03 drive still reports its damage at 3,942.675 s, and a folder cut short while live no longer
accuses itself.

**G22 — three tests that depended on the machine.** The two-repairers test now gives
its child processes `PYTHONIOENCODING=utf-8` (on Windows they printed the console code page, a dash
being byte 0x97) and decodes defensively, so it passes from a plain `cmd` window. The chart timing test
takes the best of three runs against `max(first/10, 0.25 s)`: a busy machine no longer fails it, and
what it guarantees is stated in the test. The skip on the rig's own 1604 copy now names which copy it
has.

## 0.3.10 — the tests meet your own drives

*Version note: 0.3.10 follows 0.3.9 — no number skipped.*

**G19 — the 27 tests that failed on the rig now read the drive they are given.**
v0.3.9 taught the tests to find your drives in `sessions\`; that took the skips from 78 to 11 and
showed 27 failures, none of them a page fault: every one pinned a number measured on the development copies of the
drives, and your drives have moved on — **you deleted laps 1 and 2 from the Imola SimHub session**, and
your 16:03 drive is **17 laps with a 54,573,451-byte stream** where the copy had 13 and 44,018,056. The rule
now is the one you asked for: a test takes its expected answer from the drive in front of it, or it
skips with the difference named. `tests/real_drives.py` gained `pinned(folder, laps=…, raw_bytes=…,
deleted=…, lap_files=…)`, which says "the drive has 7 laps, this test was written on 9"; the tests that
can derive their answer do — the invalid laps are whatever the drive says are invalid, the hidden count
is its invalid laps, a gap exists only for a lap that is still there — and the 16:03 family stopped
quoting constants altogether: the stream stop is measured against the file's own size, the lap table
against the parser on the same CSV, the reference against the fastest valid lap in that table, the
restart cut against the file it cut. **Proven in your layout**: with your 7-lap Imola drive and your
17-lap 16:03 drive in place, the whole suite is **974 passed, 1 skipped** (the skip needs both copies of
one drive side by side), where it was 27 failed.

**The path check looks for paths.** `test_g8_leftover` counted every `/` on the page,
so your pages' "7 deg/s less yaw" and "invalid – warm-up / out-lap" read as file paths. It now looks for
what a path is — a drive letter, a backslash, a `/` joining name-like segments, a name ending `.csv` or
`.json`, `EmptyLap` — and a table of strings proves both sides: prose passes, `D:\sim-coach\…`,
`laps/lap_001.csv` and `session.json` still fail.

**And one sentence of the page.** The damaged-stream note said "the laps below come from
session.json and the lap files"; it now says **"the recorded lap list"**. Nothing else on the page moved.

**The memory test can measure on Windows.** `test_report_memory` reported "peak 0 MB
is not below 75 % of 0 MB" on the rig, which looked like the report using no less memory than before.
It was the measurement: `GetCurrentProcess()` hands out the pseudo-handle −1, ctypes' default `c_int`
return type cut it to 32 bits, `GetProcessMemoryInfo` refused the handle, and the zeroed structure was
read as a peak of 0. The handle is now declared, the call's `BOOL` is checked, a peak of 0 is treated
as *not measured* — and a run that cannot measure **skips with the reason** instead of failing a ratio
against numbers that do not exist. The Linux measurement and its 0.75 limit are unchanged.

## 0.3.9 — one answer per lap, a track map coloured by time, and tests that find your drives

*Version note: 0.3.9 follows 0.3.8 — no number skipped.*

**G16a — the last eight laps where History and the Report disagreed.** v0.3.8
gave every page one function, but the two *reads* behind it still differed on 8 laps of 5 sessions.
History reads seven columns and could not infer a crash, so any standstill inside the pit window
became a pit stop, while the full read called the same stop a crash — History said `out`, the Report
`timed`. Two faults, both measured here: the lean read now carries the inertia, terrain and damage
columns the inference needs, so both reads decide alike (**0 differences over the eight recordings
in the development copy**, and a test compares them lap by lap); and the pit lane is measured in the same
window the edge rule uses, with a standstill in the box counting as the box. That second one was the
important one: the box on the Nordschleife is **297.6 m past the line**, not within 50 m of it, so
the 1901 drive's lap 2 — the car sitting at 297.6 m at 0.7 km/h for twelve seconds, then a lap to
the line — was typed `timed` by the Report and `out` by History. It is an **out-lap**, and both
pages say so now. 1901 lap 7 and 1437 lap 3 read `in` (the recording ended inside them), 1512 lap 1
`out`. On the six older recordings **nothing moves** — not a time, a delta, a validity, the best lap
or the reference; the only type change anywhere is 1901 lap 2, and the History cells that were wrong.
The Report's lap table also takes its rows from the same authority now, so a lap no trace reaches
(the 1512 case) cannot be retyped by the fragment rule on one page only.

**G2b graph 6 — the track coloured by what the lap gained or lost.** The second track
view the driver asked for: the lap drawn again beside the Lines map, coloured **green where it gained
time on the reference and red where it lost**, each colour standing for a 100 m stretch, with a legend
in seconds ("gained 0.42 s or more", "level, within 0.02 s") and the corner names on it. Zoom, pan,
wheel and the corner buttons move both maps together; a session without positions (SimHub, B7) gets
the straight strip coloured the same way. The gain is per stretch, not cumulative, and the test
recomputes it from the shipped gap series rather than trusting the bands. Report, Graphs and Session
are byte-identical.

**G8 leftover — one sentence per lap, and no file path on the page.** The 1604
folder's laps 11/13/14 read `in`, invalid, with the physical sentence, and then the Report appended
"— unreadable — could not be read — EmptyLap: D:\sim-coach\sessions\…": the reader's exception and an
absolute path, on the one page the driver reads. It now ends "— the file holds no usable rows, so
nothing is compared for it", the page note names laps by number with their row counts, and the
exception and the path stay in the report data for diagnosis. No page carries a drive letter,
a path or `EmptyLap` any more.

**Tests find the drive where it lives.** 37 test modules built their paths by hand
under `.scratch/`, so on the rig — where the same 17 drives sit in `D:\sim-coach\sessions\` — **78
tests skipped against drives that were present**, and the new memory and time tests had never run
against the driver's own recordings. `tests/real_drives.py` now resolves a drive by name: the app's
own `sessions/` first, then the `.scratch` copies, and a folder in neither place is the only skip. A
guard fails the suite if a hand-built path returns. In the rig's layout the modules that skipped now
run (77 passed, 0 skipped), and `tests/SKIPS-ON-THE-RIG.md` lists what still skips and why: seven
`quickjs` tests (each with a text-level twin that runs without it) and the two POSIX-only lock tests
on Windows.

## 0.3.8 — one answer per lap, a fast first page, and the driver's two new buttons

*Version note: 0.3.8 follows 0.3.7 — no number skipped.*

**L12 adopted — the pages stop re-reading every recording (rig fix).** v0.3.7's "one authority for a
lap's type" made `core.session.summary()` read every session's lap files for `/` and `/history`. The
rig has 17 sessions (661 MB), so both pages took **37 s on every load**: `classify_folder`'s cache
holds eight folders and a page load emptied it (a Report's full read did too). The rig's own fix is
adopted verbatim — the lean reads (type and validity only) keep their own 256-folder cache, full
reads keep the eight — so a repeat load is 0.03–0.11 s. The six test modules the rig ran pass here
(81 tests).

**G15 — the first page after start-up is fast as well.** L12 made the *second* load
free but left the first one at 37 s, and `start.bat` opens the browser on exactly that page. Three
things now hold: the run page summarises **only the folders it shows** (a run is one launch of the
app, so the other folders' cost is not on the way to the driver's screen); a finished folder's answer
is stored in `.cache/verdicts/` under its identity (path and the size/mtime of `session.json` and
`raw.csv.gz`) plus a fingerprint of `laps/read.py` and `laps/classify.py`, so a new build never reads
an old answer; and a start-up sweep fills the store in a daemon thread, 0.2 s per folder, skipping a
folder that is still recording. Measured here on 17 folders: `/history` 12.85 s cold, 0.166 s warm,
**0.012 s after a restart with zero folder reads** — the same HTML byte for byte.

**G16a — one answer per lap's type, validity and reason.** History and the Report
were two readers with two rules: on the rig they disagreed in **12 of 15 sessions** (1604 lap 1
History `out` / Report `in`, lap 8 `out` / `timed`; Monza `-2` lap 13 `out` / `timed`; 1438 laps 1–3).
Every page now asks one function, `laps/authority.lap_answers`. On the six recordings in the
development copy the disagreement is reproduced where it exists — the pit-exit lap 1 of the 16:03, Imola
SimHub and Monza native drives, which read `in` on the Report and `out` on History — and is now
**zero**, lap by lap, for type and validity. The old SimHub folder's two-row laps 11/13/14 read `in`,
**invalid**, with the physical sentence ("0.022 s cannot be a lap of 25,389.5 m … at least 228.5 s")
on both pages instead of "unreadable"; the Report's table now states all fourteen recorded laps, not
the five it could open. Best lap, reference and every delta are unchanged.

**G16b — the time column shows the recorded lap time.** The Report printed the
clock of the lap's own rows whenever they covered a whole lap, so a stall read as the lap time: Monza
native lap 7 **2183.4 s** where `session.json` and History say **129.367 s** (the rig's copy 2183.430 / 129.405),
lap 18 397.390 vs 119.466, lap 22 291.955 vs 123.747, 16:03 lap 8 4410.679 vs 511.489. One function,
`laps.classify.shown_lap_time`, now answers History, Report, Graphs, Lines and Session: the time is the
**recorded** lap time, and where the rows say something else the difference is a sentence beside the
number ("the rows run 2054 s longer than the lap time: the recording stood still inside this lap").
Fourteen time cells move on the six recordings and **nothing else does** — not one best lap, reference,
delta, coverage or validity. The comparison deliberately stays on the rows' clock, which is the clock
that can be aligned with distance; the note says so when the two differ.

**G13 — Hide invalid counts one number.** The count came from the browser counting
rows the server had already removed, so on the rig every tab said "Show all (0 hidden)" (Graphs) or
"3" (Lines) or "4" (Report) for one session. `hidden_lap_numbers()` is now the one authority — a lap is
hidden when it is not valid or its file could not be read — the server writes the number into the
button and the note line, and the choice is remembered **per session** (`simcoach.hide_invalid.<id>`)
instead of once for all. Imola native reads 4 on all four tabs; the old 1604 folder's three unreadable
laps are now counted and named instead of disappearing silently. The filter itself is untouched.

**G17 — Import, next to Export.** Export wrote a zip nothing could put back. One
**Import session…** button on `/` and History opens the browser's own file picker; the upload is
streamed to a staging folder, checked whole (every member's CRC, one session folder, `session.json`
parsed and its `format_version` honoured, `raw.csv.gz` and every lap file's header), and only then
renamed into `sessions/`. A name already in History is refused with 409 and the session already there
is never touched; a file that is not a zip, a zip that is not a Sim Coach export, a damaged zip and a
zip that would write outside its folder are each refused with one sentence drawn on the page — never a
native dialog. Export → delete → import reproduces the folder byte for byte (checked here), the real
Imola SimHub drive imports with the same lap types and the same four invalid laps, and nothing is sent
anywhere.

**G18 — a small animated mark before the title.** A quiet cloud of 26 dots cycles
through three scenes made of the same dots, morphing for ever: telemetry samples streaming round a
circuit (bunched in the corners by geometry, not by a trick), a car dot lapping with a fading trail,
a steering wheel turning with a few sparks. About the height of the title, drawn in code on one canvas,
coloured by the page's own text colour so all three colour modes work without a second drawing, one
still frame when Windows asks for reduced motion, a 25 fps cap, and nothing fetched from anywhere. The
rest of the header is pinned unchanged by a test. **The look is the driver's call** — this is the first
version to look at.

**Report memory and build time.** The 28-lap Monza report parsed its 17 MB stream
twice, parsed every lap file although the stream covered them, kept sixteen laps' row dicts alive after
making the numpy channels its detectors read, and decided "is this an integer column" once per cell
(18.7 million times). Measured here on the real 79 MB folder: **1221.6 MB peak → 546.8 MB**, first build
**8.70 s → 5.83 s**, rendered page byte-identical (sha256 and every number). Four of the other reports are
1.35–1.85× faster (the old SimHub folder, which has no stream to parse, is unchanged).

**Tests updated (four base tests, because they pinned the old Report's answer).** `test_g7_imola_lap5`
and `test_g7_lap_cut` expected the Report to call the pit-exit lap 1 `in` — the very disagreement G16a
fixes; `test_g8` and `test_laps_read` gain the same laps' new sentence. Nothing else in those tables
moved.

**And a test that never ran.** `tests/test_simhub_reference.py` has pointed at
`…nurburgring-2020-formula-hitech…` (a hyphen) instead of the folder's `2020_formula` since v0.3.7,
so its "a real restart still reads as a jump" check was skipped on every run — the suite's only
skip here. The path is fixed, the test runs, and it passes: 16:03 lap 7 still reads as a jump and
its reference lap is still 10.

## 0.3.7 — the page the driver asked for, and a lap that is whole again

*Version note: 0.3.7 follows 0.3.6 — no number skipped.*

**G7 — Imola lap 5 is one whole lap again, at its recorded time.** The lap was
shown as **140.622 s** with "the recording jumped inside this lap" although its file is complete. The
measured cause was not a cut but a **subtraction**: 1,070 sub-millimetre backwards samples during a
13.4 s standstill left two pairs of kept rows 8.39 s and 5.00 s apart covering four millimetres, and
the pause rule read those as stalls — 13.396 s of "pauses" that never happened. Two rules now hold:
a forward step the car's own speed accounts for is a **lost frame** (the 0.956 s hole at 1,955.1 m is
45.19 m at 165 km/h, 1.03 of what the speed allows) and nothing is cut for it; and a lap's duration is
its **recorded time**, never a sum over the rows that survived. Imola lap 5 reads **154.018 s, timed,
valid, +35.152 s, coverage 1.0**, 17 corners through to Variante Bassa; lap 4 stays 121.016 s.

**A re-reported position is a note, not a disqualification (found while merging G7).**
The same rule marked **every** lap of the Imola **SimHub** session "the recording jumped": that source
re-reports its lap distance ~1,500 times a lap with `cut_rows = 0` and no forward jump, which took the
session's reference lap and its whole corner analysis away — the page said "no corner analysis" for a
session whose laps are complete. It is now a **note** on the lap (`rereported_rows`); a real change of
place (16:03 lap 7's 9,142-row restart) still reads as a jump.

**G8d — a sub-second lap can no longer be a best lap.** The old SimHub folder
`…_1604_…` has two-row lap files marked `valid: true, timed` with 0.022 s and 0.041 s, so lap 11 was
the ★ best lap, every other lap read `+452.838 s` against it and the analysis said "lap 7 vs lap None".
The rule is **physical, not a fixture constant**: a whole lap of length `L` cannot average more than
400 km/h — the fastest anything in this game goes, measured 297.5 km/h on the Nordschleife drives and
246.2 at Imola — so a lap shorter than `L / 400 km/h` (228.505 s on the 25,389 m layout) is impossible.
Laps 11 and 13 are now invalid with that sentence as the reason, and the folder's best lap is **10 at
452.86 s**.

**History and the Report agree on a lap's type.** History read `session.json` itself
and called the native Imola lap 1 `timed` while the Report called it `out`. `core/session.summary()`
now derives every lap's type, validity and comparability through `laps/classify.py`, and the History
page renders from that — **both read `out`**. (The History page's visible lap list is the delete
expander, not the table the session blocks build; both had to be pointed at the summary.)

**And an invalid lap gets no gap.** A non-comparable lap carries no `delta_s` at all, so the Monza
SimHub line `timed 77.278 s, −28.679 s` against the best cannot be produced.

**L10 — History's Delete works in the driver's browser.** Two faults, both invisible from here: the
script had **real line breaks inside its JavaScript string literals** (`Uncaught SyntaxError`), so the
whole History script was dropped and neither Delete button had a handler; and the driver's browser
pane **silently refuses native `confirm()`/`alert()`**, so even a fixed script would have done
nothing. Adopted from the rig: the warning is drawn on the page (what goes, how much it frees, "cannot
be undone", Yes, delete / Cancel), the page refreshes by itself after a delete and shows the result,
and History keeps each session's laps inside a closed **"delete single laps (N laps)"** expander as the
driver decided. **No page of the app uses `confirm()`, `alert()` or `prompt()` any more**, and a test
that runs without `quickjs` now parses every page's scripts (the rig skips the quickjs ones, which is
how this got through).

**L11 — corner names under the graphs stand vertical**, like the time-lost bar labels: one per text
line of width, cut with `…` when long, full name and distance in the tooltip. Adopted from the rig:
Imola shows all 11 names without overlap, the whole Nordschleife lap 24 (was 3–6).

**The page-script gate, and it runs on Windows.** The reason the History script
shipped dead is that the only syntax check was `quickjs`, which the rig skips. `installer/script_check.py`
is pure Python: it tokenises every `<script>` of every rendered page with quotes, comments and template
literals respected, and reports a string literal opened on one line and closed on the next (the exact
L10 defect), unbalanced `{}`/`[]`/`()`, a comment or template that never closes, and any
`confirm(`/`alert(`/`prompt(` in code. `python3 -m installer.release_check --scripts` runs it in three
seconds with no JavaScript engine, and `--tree` and the zip gate are unchanged. Proven the hard way:
v0.3.6's `_manage_js` body put back into the page makes six of its tests fail with the rig's own
message, and the file is restored byte-identically afterwards.

**`gazetteer add` announces and bounds every network stage.** It used to sit silent
for minutes on a track with no cached answer. Each stage — Overpass name query, Nominatim place
lookup, Overpass around, relation fetch — now prints one line before it starts, carries a 20 s request
timeout inside a 45 s stage budget inside a 120 s budget for the whole add, and a failure refuses with
all four stages, what each did, "nothing was written" and the `--relation <id>` command. Measured:
the note's command returns in **11 s** with a server that was answering 502, the cached path in
0.08 s with no network line. And a defect worth as much as the feature: `fetch_relation` bypassed the
HTTP helper, so a shipped **"offline" test had been fetching relation 1741043 from the network on
every run**.

**G11 — three colour modes (driver's request).** Three small squares at the top right of every page:
outlined = **white** (the default, exactly the page as it was), grey = light grey, black = **dark**.
One click switches, the choice is remembered, and a script in `<head>` applies it before the first
paint so there is no white flash. Every colour the app draws is now a theme variable — page, tables,
tabs, buttons, tooltip, pop-up map, the Lines map, the bar chart, the sector grid, the Delete warning
— and the two scripts that draw in JavaScript read the same variables and redraw when the mode
changes. **The lap colours keep their values in all three modes**; the driver asked to be consulted
before those change, so they were left alone.

**G12 — the hover box no longer hides the curve (driver's decision).** The box that follows the cursor
with every lap's values is placed on the side of the cursor **away from the delta line** (line high on
its chart → the box goes below, low → above), flips to the other side near the right edge, and is
**88 % opaque with no blur** where it still has to overlap. All its information stays.

**G13 — Hide invalid (driver's request).** A button next to **End session** on every page: it reads
"Hide invalid" while everything is shown and **"Show all (N hidden)"** after a click, with a line
saying how many laps are hidden. On a session page the **server** applies the filter, so the charts
and the tables agree — the lap table, the tick boxes, the Session tab's lap strip, sector grid and
one-corner dots. The analysis is untouched: best lap, reference, deltas and repeats are computed from
every lap, so a crash or mistake lap stays one click away. The choice is remembered in the browser and
carried across the tabs; on the main page and History the same switch hides the invalid rows.

**G14 — the corner buttons fold away (driver's request).** On Graphs and Lines, "whole lap" stays as
it was and one more button — **"Corners (51) ▸"** — shows or hides every individual corner button
(the "unnamed …" stretches included). Collapsed by default, the choice remembered, the buttons
themselves unchanged: 45 folded on the Nordschleife, 10 on the Lines tab.

## 0.3.6 — a lap is a lap again, Imola has its corners, and the page obeys the driver

*Version note: 0.3.6 follows 0.3.5 — no number skipped.*

**G7 — a 1.3 m step back no longer deletes a lap.** `monotone_rows` cut at the last
backwards step in `lap_dist_m` larger than 1.0 m, so Imola lap 4's single 1.3 m step at 4,777.9 m —
taken at 70–114 km/h — threw away 97 % of a complete, valid 121.016 s lap; v0.3.5 printed `in, 8.285 s,
"not a full lap"` and lap 5 lost 13 s to the same cut. The cut is now **evidence-based**: under 3 m is
a stale sample (drop that row, keep the lap), 25 m or more is a different place (cut), and in between
only a car that was not driving (≤ 5 km/h) counts. The thresholds sit in a measured empty band: over
all 17 laps of the two real drives there are **four** backwards steps of 3 m or more, every one at
≤ 0.3 km/h (the pit box and the restarts), and **486** under 3 m whose largest is 0.209 m. Forward
holes up to 117.5 m at 289 km/h are normal, so only backwards steps are judged. Every lap of both
drives keeps its type, validity, delta, corners and reference; the Imola shape now keeps 5,117 of
5,118 rows and reads **121.016 s, timed, valid**.

**And a lap is shown with its own time (G7, second half).** The report took the time from the rows
that survived, so a fragment was shown with the fragment's clock. A lap now carries `time_s` (its own
time), `time_source`, `session_time_s`, `driven_s` and `coverage`: a complete lap keeps the driven
time the page has always shown (11:34 lap 2 is still 494.573 s, not the 511.360 s wall clock), and a
fragment takes `session.json`'s recorded time with its coverage beside it. One value moves on the real
data and it is the rule itself: 16:03 lap 1 covers 47.6 % of the lap and now shows **254.711 s** where
it showed the fragment's 248.664 s.

**G8 — three typing faults.** (a) A recording that opens with the car already
leaving the pit box produced no pit event to see, and the Imola box is at 28 m — closer to the line
than the 50 m out-lap rule — so lap 1 stayed `timed`. A first lap (or the lap after a `pit_entry`)
that starts within 50 m of the line **below 80 km/h** is now `out`, with the distance at which the car
first passed the limiter in the evidence; a slow crossing in the middle of a green run is not
retyped. (b) Where the game invalidated a lap and the analysis found the crash, the label now names
the crash and the corner: 16:03 lap 13 reads **"invalid – crashed at Hohenrain 1"** instead of a bare
"the game invalidated this lap", with the game's reason kept in the data. (c) A session is no longer
opened before the bridge's `hello` has given the identity and one real frame exists, so the 435-byte
empty folder that appeared on History cannot be created. No lap of either real drive moves.

**G10 — the Session tab and the Windows release.** The Session tab
parsed the whole session three times for five panels; the grip circle and the tyre table now read
through the whole-session cache the sector grid already fills (the tyre columns through a four-cell
read instead of all sixty columns of every lap). **9.86 s → 3.61 s** first visit on the 13-lap drive
(2.02 → 0.75 on the 4-lap), with the rendered HTML **byte-identical** — checked by sha256 before and
after, and pinned by a v0.3.5 oracle in the tests. A one-entry cache that made the shift table
rebuild on every render is fixed too: the warm visit is **0.01 s**. On Windows the rig measured that
`msvcrt.locking(LK_UNLCK)` on a range that is not locked **raises**; `Lock` now records whether it
actually took the OS range, unlocks only what it locked, is serialised, closes once and cannot raise
in a teardown, and the probe's fourth check expects the measured behaviour instead of the opposite.

**The page, as the driver decided it (G5d, G5e, G5f, G5g, G6, G9).**
- **G5d** — no separate map. Clicking a point on a graph opens a small map beside it: the whole
  circuit, a red dot where that point is, the corner name and the distance. A session without x/z
  shows a straight strip with the corner names instead.
- **G5e** — a hover tooltip with every visible lap's Δs, km/h, brake, throttle, gear and rpm at the
  cursor; legend entries that hide or show a lap; corner rows and bars that zoom; the Session tab
  answers on the grip circle, on every sector cell, and a lap row opens that lap in Graphs.
- **G5f** — one zoom/pan engine on both tabs: wheel around the pointer, shift-drag box, drag and
  middle-button pan **only while the pointer is over the plot** (the browser's autoscroll keeps
  working everywhere else), pinch and two-finger pan, a slider with −/+/reset, double-click or
  double-tap back to the whole lap. The charts keep the look the driver approved.
- **G5g** — the ticked laps travel with every tab link and are remembered per session, so a reload or
  a later visit restores them. A new lap finishing does not reset the selection.
- **G6** — every lap table is newest first; the best lap keeps its ★.
- **G9** — **Delete** next to Export on History: a whole session, or expand it and delete single laps.
  Both ask first and say what goes and how much it frees. Refused while a session is recording, on a
  damaged `raw.csv.gz` (rewriting it from the readable part would throw the tail away), and when it
  would delete every lap. A lap delete removes the lap file, its `session.json` entry and **its rows
  in `raw.csv.gz`** through the F5/F6 temp + replace path; the folder keeps `deleted_laps` so a rebuild
  cannot resurrect them, and every cache is dropped so the analysis rebuilds from what is on disk.
- **G10b/c and the G2b leftovers** — a paused lap prints its pause once, the corner label appears only
  when zoomed, the throttle is dropped above a 5 km window (the caption says so), and corner names sit
  on two staggered rows so a 5.8 km circuit shows its names instead of three.

**G1b — a new track is one command, and Imola's last three corners have names.**
`python3 -m analysis.gazetteer add --folder <session>` searches OSM (cached), checks the ring against
the game's length, fetches, anchors on the best valid lap and writes the table and the catalogue
entry — refusing, with the reason, on an ambiguous match, a wrong length, or a lap that is not the
ring. **Tosa and Variante Alta were not a way-boundary problem**: the shipped Imola anchor wraps
4,879.5 m of ring onto a 4,912.5 m lap, so every stored corner sits **33.0 m early** — hidden inside a
2.04 m lateral residual. `analysis.names` now allows a match within `|lap − scale·ring| + max residual`
(Imola 43.0 m, Monza 31.1 m, **Nordschleife 0.0 m**, where that difference is the GP loop and says
nothing), and a corner matched that way prints the lap's own apex. **Variante Bassa** was missing
because the ring chains the unnamed chord across the chicane first and leaves its three named ways out
(`gaps=3`): they are now placed across the ring stations their ends sit on, so the anchor is untouched.
Imola: **16 named corners**; the Nordschleife and Monza label nothing differently (51 named corners on
the real lap, Karussell present, checked).

**L9 adopted as shipped** — the rig's Imola catalogue entry, table and OSM dump.

**Not verified.** No Windows run anywhere in this release — the page-script gate is written to run
there (that is its point) but has only run here. No browser was opened either: the theme switch, the
hover box's placement, "Hide invalid" and the folded corner buttons are rendered and asserted, not
seen, so the driver's look is the check — in particular the dark mode's contrast, which is the one
thing most likely to need a tweak. `gazetteer add`'s live behaviour was measured against a busy
Overpass (it refused in 11 s with the full account); a socket read already in flight when the deadline
passes is bounded only by its own timeout. The physical lap floor is proved on the folders here and on
a Monza-shaped fixture, not on the driver's own Monza folder. One transient was observed and not
explained: two `build_report` calls failed with a missing `session.json` on a fixture that exists and
reads correctly immediately before and after, while another test run was hammering the same
disk — no fixture was modified (mtimes and hashes unchanged) and nothing failed again. The Imola
numbers are measured on the native recording in the development copy (`.scratch/rig_imola`, shipped
nowhere), so the driver's own copy is the second opinion.

## 0.3.5 — graphs a driver can read, a lock Windows can use, and Monza by name

*Version note: 0.3.5 follows 0.3.4 — no number skipped.*

**L8 — Monza is named, from the rig's own measurement.** The rig anchored the Monza table on the
driver's best lap (`…_2140_…-low-d`, lap 14) and sent the file back: **median 1.28 m**, p95 3.68 m,
max 7.28 m, correlation 0.863. It is adopted unchanged, and `analysis.names.load` now hands it to the
page — Rettifilo 880 m, Roggia 2,092 m, Lesmo 1 2,449–2,589 m, Ascari 3,955 m, Parabolica
5,079–5,753 m. The rule that a table whose anchor was never measured is **refused** (with the reason
printed) is unchanged and still tested; the two tests that pinned Monza as provisional now build an
unmeasured table in a temp directory instead, so the rule is covered without pinning a track.

**F6 — the lock works on Windows too.** The F5 claim was `msvcrt.locking` on byte 0
of `session.lock`, and a Windows byte-range lock is **mandatory for readers as well**: `read_holder()`
got `ERROR_LOCK_VIOLATION` for a live holder, so the skip line said "another Sim Coach holds
session.lock" with no pid, and seven tests failed on the rig. The claim now sits at byte
**1,000,000**, past anything the carrier holds (`LockFile` may lock beyond the end of the file), and
lock and unlock go through one helper so the offsets cannot drift. On the repair side, Windows refuses
`os.replace` onto `raw.csv.gz` while any handle holds it without `FILE_SHARE_DELETE` (WinError 5):
`rewrite_raw` now prints one line and returns `False` instead of raising, closes its temp writer in a
`finally`, and `repair_at_start` skips and names a folder it cannot write instead of ending the walk.
POSIX is untouched — flock, the dev/ino identity check, the dead-holder takeover and the two-repairer
acceptance test all still pass, and both real drives come out of a repair byte-identical with the old
and the new code. **Known limitation, recorded not fixed:** a v0.3.4 instance holds byte 0 and a
v0.3.5 instance holds byte 1,000,000, so during a mixed-version moment both could believe they own a
folder; the rig installs and restarts one at a time, which has no such moment.

**G5a — "whole lap" shows the whole track.** The Lines tab drew every point but kept the camera on the
worst corner's window, so the button appeared to do nothing. The camera is now always computed from
the points it is about to draw; the focus window is only what the tab opens on. A test asserts the
old camera cannot come back.

**G5b — the lap ticks work on every tab, and six is the maximum.** The tick handler lived in the
Graphs script only, so the Lines checkboxes did nothing. It now lives with the form itself. A seventh
tick is undone with a sentence ("6 laps is the maximum: untick one first") instead of being silently
dropped by the server, and the form says "up to 6 laps".

**G5c — Graphs and Lines open in a fraction of a second.** Every visit re-parsed
all of a session's lap files to draw two laps: **5.19 s** for Graphs and **5.49 s** for Lines on the
13-lap drive (the rig saw 5.9 / 5.7 s on 28 Monza laps). Three changes, all in `analysis/`: a lap
trace now reads the **14 columns a trace uses** instead of all ~60 (a full session load drops 4.5 s →
1.8 s as a side effect, which the corner report and the Session tab get for free); the reference lap
is chosen from a three-column scan (`t_s`, `lap_dist_m`, `lap_valid`) that reuses the monotone cut
and the pause rule instead of restating them, and reproduces the parsed lap's own numbers to 1e-6 on
all 17 real laps — including the 16.786 s pause on lap 2 of the 11:34 drive and the stalled lap 8;
and parsed laps are cached per file stamp (LRU 8, behind a lock, because the page is served from a
thread pool). Graphs: **0.71 s cold, 0.03 s warm**; Lines: **0.71 s / 0.02 s**. The payload is
unchanged **byte for byte** — the sha256 of `distance_series` and `lines` for six lap sets on both
drives is identical before and after the patch, and the tests keep the v0.3.4 bodies as an
oracle.

**F2 — the encoding test was testing its own instrument.** The rig's failure was
not the ASCII precondition: under cp1252 the probe's UTF-8 bytes **decode without raising** — `ü` and
`–` are both defined in cp1252 — so `assert unencoded_read == "UnicodeDecodeError"` failed while the
app was fine. The probe now reports the outcome *and* whether the text came back faithful, and forces
a cp1252 read so the Windows branch runs on every platform; the assertion accepts "raised" or
"returned the wrong text" and rejects only "no error and the right text", the one result that would
prove nothing. A separate test pins the codec property itself, so the mojibake branch cannot become
dead code.

**G2b(6) — a corner name means one place on the track.** The waterfall tooltip and
the Report tab printed the *measured window's* entry beside the name, so Kallenhard 1 read
"at 10204 m" there and 10,501.9 m in the names table and the crash sentence. The analysis layer now
carries the name's own place (`at_m`, `name_apex_m`, `name_from_m`, `name_to_m`, `name_source`) next
to the measured window, which keeps its meaning because the zoom and the corner drawing need it; the
page prints `at_m`. Measured on the 11:34 drive: the bar tooltip and the report cell both read
**10502 m** now, against the table's 10,501.9 m. An unnamed `T<n>` has no table place to agree with
and keeps the entry it always printed — a pinned page test caught that side effect before it shipped,
because the driver asked for consistent *naming*, not for the unnamed rows to move. A section-named
corner keeps the table's span and its own measured apex.

**G2b(7) — the progress table counted one drive twice.** One row per *session
folder* meant a native and a SimHub recording of the same drive appeared twice. Rows now fold by a
narrow rule: both must name their source, the sources must differ, neither may be folded twice, and
the two starts must be within 900 s; same-source pairs are never folded and a recording with no date
is never folded. The row reports the native best lap (the source that knows a lap's verdict), keeps
the other source's best lap and both folder names in a note, and every mark carries its `source`. The
two real drives are still two rows with the same numbers.

**G2b — reading the graphs.** Every chart now carries gridlines with the value on the left (km/h, %,
gear, rpm, ±s), so a height is a number. A **legend** names the colour of each drawn lap with its time
and gap, on Graphs and again on Lines. The **corner names run along the distance axis** at their own
distance — named corners only, because 73 `T<n>` labels on one axis are noise; a name that would
collide at the current zoom is dropped, so zooming reveals more, and the km scale ticks every 5 km on
the Nordschleife and every 100 m when zoomed. The brake is drawn as a **filled band** instead of a
line, which is what makes 25 km of braking zones readable at whole-lap scale. On Lines, every lap's
own line now carries its **braking point, turn-in, apex and exit** as marks, including the best lap's
(whose marks are built from another lap's corner list and its own `reference_*` values, because the
reference has no measured differences of its own). **Track edges are not drawn**: nothing in the app
knows where the white lines are, and the track-edge estimate does not exist yet — what is drawn
is the driven lines, and the hover gives each lap's offset in metres.

The axis arithmetic is now tested as JavaScript (tick step, label text, pixel position of a distance),
which caught a real defect in the first cut of this change: a step multiplier that left exactly one
label on a 25 km lap.

**Correction to the v0.3.4 note.** It said the worst corner on lap 2 of the 11:34 drive was "T4 (the
pit-lane excursion, 6.24 s)". The loss is real, but T4 is at **1,256–1,462 m** — the first corner
after the pit exit — and the 298–516 m pit-lane offset is a separate finding. The changelog was
wrong about what T4 is; the page was not.

**G3 — repeated mistakes, by name.** A mistake that happens on most laps is the
lesson, and it was buried: the page could not say "you ran wide at Brünnchen 2 on 7 of 8 laps". Every
finding now carries `corner`, `where`, `what` and a `sentence`, the metres stay in `cause` as the
evidence, and the report summarises the repeats: counted **per lap**, medium/high-confidence findings
only, at least three laps or 20 % of the laps driven. On the 16:03 drive: *"you ran wide at Brünnchen 2
on 7 of 8 laps; you ran wide at Mini-Karussell on 7 of 8 laps; you understeered at Wehrseifen 2 on 4 of
8 laps; and 5 more"* — a note line on the Report tab, and the same sentences in "what happened"
("Ran wide at Brünnchen 2" instead of "high off track at 18,760 m"). Where a corner has no name the
metres stay, because inventing a name is worse than a distance.

**G4 — a lap with a long pause is not a timed lap.** Monza lap 22 read `timed,
valid` with the recording stood still for 171 s. `laps/classify.py` now measures each lap's longest
jump in the recorded clock and, at **120 s** or more — the same number `analysis.report.STALL_S`
uses, so the two can never disagree — gives `invalid – paused (the recording stood still for N s)`,
`valid=False`, `usable=False`, with the gap and the game's own verdict in the evidence. The branch sits
last in the reason chain: a crash, a restart, a pit lane or the game's own invalidation still wins,
but the measurement is always carried. A 16.8 s pause does not retype a lap (pinned on the 11:34
drive's lap 2).

**C2 — a pit lap is `in`/`out`, not `timed`.** `laps/read.py` gained per-folder
`types()` and `validity()`, and the report applies them **before** the reference lap is chosen, so a
pit lap can never become the reference. The rule is one-way: a read may take a lap out of the
comparable set and may never put one in. On the 16:03 drive laps 2/5/6/8 are now `out`/`in`/`out`/
`out`, the reference is still lap 10 at 452.896 s, and the flag count is 358 before and after —
nothing hidden, only labelled.

**Not built this release, because the driver decides the page.** G5d (a small track map beside the
graphs that follows the cursor) and G5e (drag-to-zoom, hover tooltips, legend show/hide, Session-tab
hovers) are questions, not work items, until the driver answers.

**Not verified — the Windows claims this rests on.** The five API facts are shipped as a probe:
**`python installer\f6_windows_probe.py`** on the rig with Sim Coach closed prints PASS/FAIL for
`LockFile` past EOF, a read of the pid text while the claim is held, a read inside a locked range
failing, the unlock offset mattering, and `os.replace` being refused while a plain handle holds the
target. Each check names the API it exercises; nothing in `sessions\` is touched. If any check fails,
the output says which documented behaviour does not hold on that machine, and that is worth knowing
before it is blamed on the app.

**Not verified — the rest.** F2's cp1252 branch is proved by a forced read and a codec test, not yet
by the rig's Python; the rig re-runs `pytest` and that settles it, since the change is in a test.
No browser was opened here —
every tab is rendered and every script parsed by a JS engine in the suite, but the driver's look is
the check. The Monza anchor is the **rig's** measurement, adopted as-is; there is no Monza session in
the development copy, so the names are proved against the table and the page, not re-anchored here. The
progress fold that merges a native and a SimHub recording of one drive is proved on a synthetic pair
of the driver's shape — their own 14:37/14:38 folders are not in the development copy. G5c's timings are
Linux; nothing in that change is platform-specific. `analysis/series.py::_lap_times` still reads a
lap's type and validity from `session.json` for folders written by an older build (the page's own lap
strip does not use it, so nothing on screen is wrong), and a paused lap prints its reason in both the
validity and the why column — both left as known, cosmetic.


## 0.3.4 — four tabs of comparison graphs, and corner names for any track

*Version note: 0.3.4 follows 0.3.3 — no number skipped.*

**G2 — the comparison graphs, in the layout the driver agreed (2026-11-29).** The session page has
four tabs and nothing else moved: **Report** (unchanged) / **Graphs** / **Lines** / **Session**.

*Graphs.* Six charts share one continuous distance axis over the whole lap — long tracks are not cut
at 5 km: the time gap to the best lap (zero on the axis, so faster is up), speed, brake and throttle
(brake solid, throttle dashed, a tick at every brake onset), gear as a step line (a missed downshift
is the gap it is), rpm, and steering symmetric about zero so countersteer is visible. The default
laps are the best and the most recent valid timed lap; any other timed lap is one tick away
(`?laps=2,3`, at most six). One cursor crosses all six charts and reads out the distance and every
lap's delta and speed **at that distance**. The zoom bar is the track's own sections — 43 named ones
on the Nordschleife plus the two stretches the OSM table cannot name — so the driver zooms to
Hatzenbach, not to `S03`.

*The waterfall (graph 7) adds up.* Bars are in lap order, one per corner, each the corner plus the
run after it, and the caption prints the three sums against the lap: on lap 2 of the 11:34 drive
**+18.998 s** lost in 41 corners, **−6.674 s** gained in 32, **+12.324 s** together, against a lap
that is 12.373 s slower than the best — the 0.049 s between them is time lost outside every corner
window, and it is printed rather than hidden. Clicking a bar zooms the charts to that corner.

*Lines (graph 15).* x/z of every ticked lap, each its own colour, and the view **opens on the corner
that lost most** on that lap: 258 × 367 m around T4 (the pit-lane excursion, 6.24 s) on the 11:34
drive, "Hohe Acht 4" on the 16:03 drive, with buttons for the other costly corners and the whole
lap. Hovering the map answers in metres: each lap's signed distance from the best lap's line at the
nearest point (positive = outside), the same sign as the coaching. Measured max **7.98 m** on lap 2.

*Session.* Lap times over the session with the reason on every greyed row; **the sector grid** every
200 m (purple fastest, green faster than the best, yellow slower) — on the 11:34 drive the best
lap's 127 sectors sum to **482.1993 s** against its measured **482.1996 s**; **progress** — the best
lap of every session of this track and car; the grip circle; **the rpm actually shifted at** per
gear (141 upshifts on the 11:34 drive, 37 of them at full throttle; the gear reached **12,568–12,905
rpm**, and **12,949–13,032** at full throttle, against a declared `max_rpm` of 12,600 — the recorded
13,051 is reported, not clamped. AMS2 reports gear 0 through every upshift, so this comes from
`analysis.series.shift`, which finds 141 where a "gear higher than the last gear" counter finds 46;
the acceleration peak beside it is labelled an estimate, because in a high-downforce car it is biased
low); and tyre
temperatures per lap (48.2 / 46.6 / 55.2 / 54.9 °C on lap 1; the mid channels are empty in every
recorded row and are named missing, never drawn as 0 °C).

**The data layer under it.** `analysis/series.py` (new) builds all fifteen
series as plain JSON from one distance-indexed pass, with a documented 10 m step, `available=False`
plus the channel's name when a recording lacks it, and no zero-filling. `analysis/charts.py` and
`core/serve_tabs.py` draw from it and from the report. The measurements are memoised on the session
folder, so the 13-lap drive pays 4.3 s (traces) + 9 s (tyres) + 4.2 s (sectors) once and re-renders
from memory.

**G1 — corner names for any track, from OpenStreetMap.** `analysis/gazetteer.py`
resolves a game track/layout to an OSM relation through a documented name rule (`Monza_2020` and
`Autodromo Nazionale di Monza` both reach relation 284565), fetches it once and caches it, chains the
ways into one closed ring, and **measures the anchor on a recorded lap** instead of trusting a guess.
Re-derived from the OSM dump and lap 3 of the 11:34 drive: shift 2117.5 m (shipped 2121.24), scale
1.001588 (shipped 1.001507), median residual **1.45 m** (shipped 1.64), and lap 2 — which the fit
never saw — lands at 1.43 m, so it is a track anchor and not a fit to one lap. A table whose anchor
has **not** been measured is refused by `analysis.names.load` with the reason printed: Monza's names
are built and ship (Rettifilo, Roggia, Lesmo 1, Ascari, Parabolica…), but they stay `T<n>` until one
Monza recording anchors them — the alternative would be to invent 5,793 m of geometry.
`Namer.apply` now also reports the match quality (named of detected, anchor residual, provisional).

**F5 — one repairer per folder, and a repair that cannot corrupt.** The rig's
NUL-run stream needed two defects, and both were present. `repair_at_start` walked `sessions/` and
rebuilt whatever looked interrupted with no claim on the folder, so two instances 6 s apart both ran
it; and `recover` rewrote `raw.csv.gz` **in place**, which is safe once — under a live writer the
file is shortened beneath its handle and the next append lands past the new end, which is exactly the
`zero_gap_then_fragment` fingerprint `core/csvio` already had a name for. Now `ingest/lock.py` claims
a folder (carrier `session.lock` from `O_CREAT|O_EXCL` + `flock`/`LockFile` on it, so the kernel
drops it when the holder dies), `repair_at_start` holds that claim across inspect-and-repair and
prints `skipped <folder>: Sim Coach pid N holds session.lock` instead of touching it, `recover`
writes a temp file in the same folder, fsyncs and `os.replace`s it, and the recorder opens the
recording with write sharing denied (`CreateFileW` + `FILE_SHARE_READ`, so a second process gets
`ERROR_SHARING_VIOLATION` rather than a chance to write). The negative control reproduces the rig's
exact damage with the old body and cannot with the new one; three repairers started at one instant on
one interrupted folder now produce **one** repair and a byte-identical stream, and a live holder's
folder is untouched.

**F4 — a valid lap is not called invalid.** The SimHub source labelled a lap
`invalid – game_invalid` because the classifier asked "is `lap_valid` 0 at any sample" over every row
**including the first**, and a lap's first row is the start/finish crossing row, sampled while the
game still held the previous lap's verdict. A second path came from the same row: any `lap_valid`
flip was read as a pit signal, so the game's 0 → 1 at the line produced `type=out, reason=pit_exit`
on a valid lap. `laps/classify.py` now has one rule (`lap_validity`): a 0 inside the lap or on its
last row invalidates, a 0 on the crossing row does not, a lap with no `lap_valid` at all is
`unknown`, and only a flip **to 0** is an invalidation. `laps/split.py`, `analysis/timeloss.py` and
`analysis/mistakes.py` ask the same function instead of keeping their own copies (timeloss had the
same off-by-one when choosing the reference lap; mistakes had it with the opposite sign). Both real
drives keep every verdict, lap for lap. CONTRACT §6 records the measurement that settles it.

**Not verified.** No browser was opened on this box: every `<script>` the four tabs emit is parsed by
a JavaScript engine in the test suite, and every chart's numbers are asserted, but no pixels were
seen — the driver's own look is the check. **Nothing Windows-specific in F5 was executed** here:
`CreateFileW`/`FILE_SHARE_READ`, `msvcrt.locking(LK_NBLCK)` and `MoveFileEx` are tested as a flag and
argument contract, not run. F4 was proven on constructed rows and on two native drives — a
**SimHub** drive is what the defect needs and there is none in the development copy. Monza's anchor (needs
the Monza session folders), and any Windows run. Graph 6 (the track map coloured by time gained/lost)
and the turn-in/apex/exit marks on the lines have their data in `analysis/series.py` and no drawing
yet, and clicking a corner in the Report tab does not yet jump to the zoomed Graphs tab; the
waterfall bars and the corner buttons do.


## 0.3.3 — a restart is cut, a damaged stream says so, and every crash is explained

*Version note: 0.3.3 follows 0.3.2 — no number skipped.*

**F3 — the restart cut (driver's decision).** A restart now ends a lap, everywhere: the splitter the
live recorder uses, `recover`, and the reader. The time before a restart never counts in the lap that
follows, and the lap after it is the warm-up out-lap even though it starts in the pit box at 298 m.
Measured on the 11:34 drive: **2.64 s fragment (`restart`) / 493.23 s out-lap (`warm-up`) / 494.57 /
482.20 / 25.33 in** — five laps, where it was four and the out-lap read 490.249 s. No lap under a
second is invented (`MIN_LAP_S`), and `recover` drops the lap files a renumbering left behind.

**F1 — a damaged stream is named, not silently half-read.** `raw.csv.gz` of the 16:03 drive stops at
byte **21,878,293 of 44,018,056** after 144,194 rows; the rest is a NUL run and a headerless deflate
fragment, because a viewer repaired the session while it was still being recorded and the recorder kept
appending at its own offset. `read_raw` now walks every gzip member and reports where decoding stops:
`check.bat` prints `F1 SUSPECT the stream is damaged after 3942.675 s: 144,194 rows read, 22,139,763
bytes unreadable — a deflate stream cannot be resynchronised`, and the page says the laps come from
`session.json` and the lap files, not from the stream.

**D2 — every crash, including the slow ones.** `analysis/crash.py` measured a 0.4 s average against a
3.0 g floor, which cannot fire from 35 km/h at all and read a quarter of a 0.1 s impact. It now measures
the speed **step** at 0.05 / 0.10 / 0.20 s, compares each with the braking capacity measured over the
same scale, and uses the accelerometer only as corroboration. The 16:03 drive's four impacts are all
found: Breidscheid (lap 1), **Kallenhard 1** (lap 7), **Karussell** (lap 12, 4.39 g at 35 km/h) and
**Hohenrain** (lap 13, 8.38 g at 93 km/h) — the last two invisible to v0.3.2 — and the 11:34 drive
stays silent. A compression reading −17 g with the car still rolling is not an impact.

**C7 — off-track moments the game tolerated** (`analysis/offtrack.py`, contract 1.9 adds `off_track`).
An excursion is its own finding: where, how long, how many wheels, which surface and what it cost. Lap
13: four wheels on grass 24,904–24,955 m for 2.13 s at 128 km/h (+0.41 s), the paved run-off
25,068–25,091 m (+1.97 s), grass 25,190–25,212 m (+2.10 s). Lap 7: the Kallenhard grass, +4.46 s. The
11:34 drive has seven small ones and nothing at racing speed. Kerbs, rumble strips, drains and the pit
lane are excluded by name.

**F2** — the encoding gate accepts any non-UTF-8 default (cp1252 on the driver's box), which is what it
was always trying to prove.

**Not verified.** A Windows run of the new `check.bat` line; the live recorder under F3 (the splitter is
proven on both recorded drives and on synthetic streams); merging rows out of a gzip member found after
the damage (the offset is reported, not read); and a real browser. Two known wrinkles: an old folder's
lap table still comes from its lap files (the 1134 shows 4 rows while the reader says 5, since only new
recordings write the fragment), and one excursion can appear twice in a ranked list (as `line_offset`
and as `off_track`) — deduplication is the next release's job.

453 tests.
## 0.3.2 — the crash explained, and a folder that explains its own laps

*Version note: 0.3.2 follows 0.3.1 — no number skipped.*

The rig ran v0.3.1 on a real crash drive and found that the page could not read the session's **best
lap**, could not say why any lap was invalid, and did not notice a crash. All three are fixed, and
the crash explanation the driver wrote by hand is now produced by the app.

**E1 — the best lap was thrown away.** Lap 10 of the 16:03 drive (452.920 s, game 452.919) ended
0.209 m behind its previous sample, and the monotone cut kept one row of its 20,823. A sub-metre step
back is now treated as noise: the cut moves only on a real jump (> 1 m). The reference is lap 10 at
452.896 s and every delta is against it. The 1134 out-lap's cut consequently lands on the real jump,
so it reads 493.226 s (was 490.249 s, a cut at a wobble).

**E7 / C1 — the crash, explained by the app.** `analysis/crash.py` finds an impact from
`speed_kmh` (not one `long_g` row: lap 13 carries −18.6 g and keeps rolling at 93 km/h), against the
braking capacity the reference lap itself shows under the pedal (1.4 g here, no car constant), with
the surface and a damage step as corroboration, and compares the approach with the reference **in
time slices** because lap 7 is a merged lap where 10,480 m occurs twice. On the driver's drive it
prints, by itself:

> Crashed at **Kallenhard 1** (10501.9 m, apex); lost 90 km/h in 0.8 s (140 → 49 km/h), 5.5 g
> sustained against 1.4 g of measured braking capacity (−13.5 g on the accelerometer); in neutral
> through the braking zone, where the reference was in 3rd; turned in 26 m late; braked at 100 %
> there while the reference trail-brakes at 32 %; all four wheels on grass from 10486 m. Damage:
> right-side suspension destroyed, aero 0.76. Returned to the pit 9.4 s later (10517 m → 298 m).

and **Breidscheid** on lap 1 (the crash that led to the restart). It stays quiet on laps 10/11 and
on all four laps of the 11:34 drive. The corner names come from `analysis/names.py`, so the sentence
says where.

**E2 / C6 / E3 — every lap says why, from the folder itself.** `laps/read.py` classifies a finished
folder from its `raw.csv.gz` and its lap files, and the page uses it: the 16:03 drive now reads
lap 1 `invalid – crashed, restarted` · 2 `invalid – warm-up / out-lap` · 3, 4 clean · 5
`invalid – pit entry` · 6 `invalid – pit exit` · 7 `invalid – crashed, restarted` · 12 `restart` ·
13 `invalid – the game invalidated this lap`. The root cause of the bare `invalid` was that the
stream is **shorter than the session** (144,194 rows, stops 847 rows into lap 8), so the old
close-time check saw 8 boundaries for 13 laps and gave up; the reader now falls back to the lap files
per lap and says which source it used. Nothing is written into the recording.

**E4 — "what happened" is ranked by cost.** The findings were listed in distance order with the
costly ones last (lap 13: the 25,164 m off-circuit excursion, +20.2 s, was the 33rd item). The three
that cost the most now lead; a `line_offset` is shown only when it costs time. A lap the recording
stalled or jumped inside keeps track order and says the costs are not meaningful.

**E5 — no more 0.02 s phantom laps.** The phantom was made in `CrossingRule`, the one place both the
live recorder and the replay split laps: its furthest-distance test was session-wide, so it was
trivially true after the first crossing, and the counter branch had no test — a counter landing a
row after the wrap, a flap 2→1→2, or a repeated stale frame each produced a 1–2 row lap (the rig's
0.022 s and 0.041 s, after which SimHub's lap numbers drift from native's). Fixed: the furthest
point resets per lap, a counter crossing needs a lap that has been driven, and a stale forward jump
is refused. The 1134 drive splits identically; the crash drive now splits at the second restart too
(lap 7 becomes 204.91 s + 482.23 s).

**E6 — Windows encodings, and the class shut.** Every text read names its encoding, and — the part
that mattered more — three readers of a file the driver may edit in Notepad now accept a BOM:
`analysis.timeloss.load_session`, `analysis.names._payloads` (it used to lose all 50 names silently)
and `core.csvio.read_csv`/`read_raw` (a BOM made the first column `"\ufefflap"`). A gate test scans
the tree by AST, runs the readers in a child process forced to an ASCII default, and refuses a
console `print` that cp1252 cannot encode.

**Also:** a lap the recording stood still inside (lap 8: a 3,889 s gap) or jumped inside (6, 7, 12)
is shown with that reason instead of a +3,957 s delta; and the incidents of a chosen lap render even
when its corners cannot be compared.

**Not verified.** The SimHub half of E5 (no SimHub here — the fix is proven on synthetic duplicated
crossings and on both native drives); the crash detector on a second car or track; the page in a
browser. A live page re-reads the folder when a lap lands, which costs seconds on a 13-lap drive.

393 tests.
## 0.3.1 — the analysis survives a real session, and every lap says why

*Version note: 0.3.1 follows 0.3.0 — no number skipped.*

The rig ran v0.3.0 on a real crash-and-restart drive. The page's numbers were right on a clean drive
and useless on a messy one, so this release is that drive: one bad lap, an invalid lap chosen as the
reference, an empty brake column, and a lap list that could not say why anything was wrong.

**Every lap now carries a reason** (`laps/classify.py`, wired into `recover` and into `close`). The
vocabulary is the driver's: `crashed`, `restart`, `warm_up`, `pit_entry`, `pit_exit`, `track_limits`,
`game_invalid`. It is read from the channels and quoted with its evidence — AMS2 does not say why it
invalidated a lap, so the row where `lap_valid` flips, the per-wheel terrain there, a stop, a
backwards jump to the pit box and a crash inference (weighted, with a confidence) are what decide it.
Two measured consequences:

- **The 11:34 drive contains the 16:03 restart too.** Rows 82→83: 8.9 s stopped, `lap_dist_m` 872.078 →
  297.601, counter 3 → 1. The splitter's counter-decrease rule keeps those 11.6 s of another session
  inside lap 1 (504.795 s instead of 493.226 s), and the lap now says `out … restart`.
- **Pit laps are typed from the same evidence** (a stop inside the last 5 % of the lap is `in`, a lap
  containing the box is `out`), so a refuel lap can no longer count as a timed lap.

**The page** (rig items 1–5):

- **One unreadable lap no longer hides the others**: every lap file is read on its own, the readable
  ones are analysed, and the unreadable one appears as a row in the lap table with its size and the
  error.
- **The lap to inspect is the slowest valid timed lap**, every lap number is a `?lap=N` link, and
  clicking an invalid lap says `invalid – track_limits` and "do not chase these numbers" instead of
  presenting it as pace.
- **The brake column shows metres**: it was printing `1.39e+03 m` (27 of 73 cells) because the cell
  formatter used `:.3g` for a distance; it also reads the corner's braking point now, not the zone's.
- **The three worst corners and the incidents lead**; the full table is folded behind
  "every corner on this lap (N)". A failed analysis serves the lap table instead of a 500.

**Corner names** (`analysis/names.py`). The OSM Nordschleife table (50 corners, 43 sections) is
anchored to the driver's 24 h lap by one scale and one shift: `s(d) = ((d − 2121.24)/1.001507) mod
20785.7`, measured on the recorded line — 20,701 m within 10 m of the ring, residual **median 1.64 m**,
and the same anchor holds on the other two laps. The Karussell lands at 16,370 m where the recorded
line is a 27 m left-hander. **51 of 73 corners on lap 2 now carry their names** (Hatzenbach, Flugplatz,
Fuchsröhre, Karussell, Bergwerk, Brünnchen, Schwalbenschwanz…); the GP loop is not in the table and
stays `T<n>`, and 12 famous sections with no stored corner (Schwedenkreuz, Kesselchen, Döttinger Höhe…)
are named through the section they sit in.

**A cross-version corner-count bug, fixed.** `test_a_stadium_circuit_has_exactly_two_corners` returned
2 corners here and 1 on the rig. The cause was not numpy: `_prune_peaks` read "same sign of curvature"
as "same corner", so it could delete the shallower of two bends that a straight separates — and on a
perfectly symmetric circuit "the shallower" is decided by the last digit of a `pinv`. The deterministic
form of the same defect: a 50/200 m oval always lost its 200 m corner. Pruning is now confined to one
bend, plateau apexes are collapsed at 5 %, the lap is re-cut at its quietest point so a bend through
the start line is measured whole, and a corner with no braking in its window starts at turn-in instead
of at the previous corner's exit (76 of 91 corners used to start there). The real drive: 91 → 98
corners, 7 → 13 sections, apexes within 25 m.

**Smaller, each measured:**

- **L7** — a live pid is a recording, whatever the file's mtime. A second viewer instance repaired two
  sessions that were still being recorded and deleted their markers; `inspect()` no longer looks at
  staleness.
- **C4** — a session that wrote no rows and no laps is deleted on close, so a SimHub instance that
  opened before the identity was known leaves no empty folder in History.
- **C3** — the plugin asks SimHub for `IsLapValid`/`LapValid`; `hello.capabilities` reports whether it
  resolved, and `channels.json` says `lap_validity: game` only if it did.
- **`check.bat`** lists every lap with its reason and no longer calls a 25 s fragment the session's
  best (482.200 s on the 1134 folder, with the fragment named).

**Not verified.** The 16:03 drive is not in the development copy, so every 16:03 number here is the
FIX-LIST's, reproduced on injected rows; the restart logic was re-measured on the 11:34 drive, which
contains one. The classifier's crash inference is calibrated on one crash. Corner names rest on one
drive of one layout (a same-length re-cut would go unnoticed). The page is checked as HTML, not in a
browser. The splitter still suppresses a wrap at a counter decrease — cutting there changes the
out-lap time the driver has already seen, so that change waits for their word.

304 tests.
## 0.3.0 — the first analysis: which corners cost the time, and what went wrong

*Version note: 0.3.0 follows 0.1.29 — 0.2 was skipped, not a typo. The SimHub bridge work shipped
as v0.1.29; the v0.2 acceptance drive is folded into this release's test steps.*

The driver's priority (specification §16) is analysis, not more recorder polish, so this release delivers the
v0.3/v0.4 goal early: a corner-by-corner report against the best lap, the measured difference in each
zone, and an explanation of every mistake with the evidence from the channels. The v0.2 bridge test is
folded into the same drive (build the plugin, record the same laps through both sources).

**Rig fix L6, adopted first.** The main page is *this run*: the drive being recorded on top, marked
**recording now**, its laps newest first and the page reloading when a lap lands; every older session is
on `/history`. A "run" is what the recorder process has opened — the service now reports
`run_sessions` — not a guess from folder timestamps. `B1` corrected: the `start.bat` failure was the
rig shell's `NoDefaultCurrentDirectoryInExePath=1`, not cmd's `START`, and the README now says so.

**The report** (`analysis/`, `GET /session/<id>`, `GET /api/sessions/<id>/analysis`):

- **Corners and their losses.** `analysis/timeloss.py` aligns two laps by distance, subtracts the
  measured pause, and partitions the lap into each corner's braking/apex/exit zones plus the stretches
  between them, so the per-corner losses **must** add up to the lap delta — measured 0.0 s residual on
  the driver's 1134 drive, 3.215 s inside corners + 9.142 s between them = 12.357 s.
- **What was done differently**, per corner, from the channels only: braking point, apex speed and
  gear, throttle pick-up, exit speed. On lap 2 corner 4 it reads *"in neutral at the apex, apex 28 km/h
  slower, exit 95 km/h slower, never got back on the throttle"* — the 20 s coast in gear 0 at 70 km/h
  that cost more than any corner on the lap.
- **Mistakes explained, never hidden** (`analysis/mistakes.py`, specification §16 hard rule): rear-axle
  lock-up, wheelspin, oversteer/understeer by body slip, late braking, a line off the reference — each
  with distance, channel evidence, a plain-English cause and a confidence. The clean lap 3 has **no
  high-confidence flag**; lap 2 has its rear lock at 571 m high; the out-lap's cold-tyre wheelspin at
  396 m is high and costed at +0.399 s.
- **`analysis/corners.py`** (geometric detector: driven-line curvature, yaw fallback, kinks rejected,
  7 sections) is in the tree for the track map and cross-session numbering; the report's corner rows
  use the behaviour-anchored table because it attributes the coast after corner 4 to *that corner's*
  exit rather than to the next one.
- **Pages.** `/session/<id>` shows the laps with delta to the best and what happened on each, the top
  three corners by loss, and every corner's three zones. `/api/sessions/<id>/analysis` returns the same
  as JSON (CONTRACT §7 shapes).

**Two defects in the data path, found by using the real recording.** `/api/sessions` reported the
1134 folder's 25 s in-lap as its **best** (the file types it `timed/valid`), so every page that trusted
it lied about pace — `summary()` now ignores a "timed" lap under half the longest. And `check.bat`'s
pause line subtracted the pause **twice** (it printed `494.573 = 477.787 + 16.786`; the truth is
`511.360 = 494.573 + 16.786`).

**Wheel rate measured, contract 1.7.** `wheel_rps_*` is **rad/s**, not the rev/s the AMS2 header
suggests: `speed / wheel_rps` has a median of 0.316 m over 19,615 samples (rev/s would imply 5 cm).
CONTRACT and the reference now say so, and every detector measures the rolling radius per wheel instead
of assuming one.

**CONTRACT 1.8** allows `core/serve.py` to import `analysis.report` lazily, so the page shows one corner
table rather than a second detector's numbers.

**Not verified.** No browser ran the page (the HTML and the reload trigger are asserted as text); the
analysis has seen one track, one car and one session; the `lost_and_recovered` label is exercised only
by injection; and the cost of a `line_offset` that overlaps the pause is not meaningful yet. The v0.2
bridge comparison (B2–B6 on the rig) still needs the new plugin DLL and a drive through both sources.

240 tests.
## 0.1.29 — the bridge's units, gear, pause and repeats (B1–B6), and an honest §11

The rig's 2026-11-29 comparison recorded the same lap through native shared memory and through the
SimHub bridge. This release fixes everything that comparison found, on both sides of the wire, so an
old plugin with a new app still records correct columns.

**Adopted from the rig first (L4, L5).** `simhub/SimCoachBridge.cs` and `.csproj` are the rig's own
files, committed as they built there: the four MSBuild errors (L4) and the real SimHub property names
(L5 — `SteeringInput`, `TrackPositionMeters`, `CarModel`, `GameName` on `GameData`, and `_resolved`
actually filled in). 139 tests passed with them before anything else changed.

- **B4 — units.** SimHub sends throttle/brake 0–100 %, `lat_g` in m/s² and `long_g` in m/s² *inverted*.
  Both sides now convert: the plugin converts at source and its `hello` says `"units":"canonical"`; a
  plugin that says nothing (the v0.1.28 build, or older) is raw and the receiver converts. Exactly one
  of them does it, and `channels.json` records which (`units_normalised_by`).
- **B5 — gear.** SimHub's `Gear` is text, so `N` and `R` reached the CSV as empty. The plugin maps
  `N`→0, `R`→−1, and the receiver accepts either a number or the text.
- **B6 — repeats.** 14 % of the datagrams repeated the previous one exactly (game at ~45 Hz, SimHub at
  60). Both sides drop an unchanged frame, and the pause flags are part of "unchanged", so an unpause
  is never swallowed.
- **B3 — pause.** `GameData.GamePaused`/`GameInMenu` now ride on every frame; the receiver copies them
  to `status().paused`, which is the gate `_consume` already applies to native. Measured cost of not
  carrying it: a 79.4 s out-lap against native's 2.0 s.
- **B2 — game name.** `Automobilista2` → `AMS2`, so the identity key and the folder name match the
  native reader's. The raw spelling stays in `channels.json` (`game_name_reported`).
- **A hello with no game name is not an identity.** The plugin's first `hello` came from `Init`, before
  SimHub had a game; the receiver accepted `game=""` and would open a session called `unknown`. The
  plugin now sends its first `hello` from the first frame that has a game name, and immediately on a
  change of game; the receiver holds frames (`error="no-game"`) until one arrives.
- **The plugin's frame clock is a `Stopwatch`**, not `DateTime.UtcNow` — an NTP correction would have
  been recorded as time on track — and it is written with sub-millisecond resolution, because
  `ElapsedMilliseconds` gives two updates in the same millisecond the same `t` and the receiver drops
  the second as a duplicate.
- **`hello` is resent when any identity field changes**, not only the game. The receiver keys a
  session on `(game, track, layout, car)`; with the game-only trigger, up to a second of a new
  track's frames were appended to the previous session's CSV.
- **`hello.flags` reports whether `GamePaused`/`GameInMenu` resolved.** Reflection turns a wrong
  property name into a silent `false`, which is exactly the failure B3 exists to fix; the receiver
  keeps the answer in `channels.json` (`flag_capability`), so the next rig report says whether the
  pause can work at all on this SimHub build.
- **Channel values are six *significant* digits (`G6`), not six decimals.** `0.######` turned a
  `lat_g` of 0.0713558 into 0.071356 and lost two digits on every small acceleration — which also
  made the old-build and new-build frames differ at the wire's own precision.
- **A failed `Send` is counted and logged** (once every 5 s) instead of being swallowed by
  `DataUpdate`'s catch: on Windows a dead port surfaces as `WSAECONNRESET`, and a plugin that looks
  healthy while sending nothing is the worst failure mode this design has.
- **B1 — the prompt launcher.** `simcoach.bat` (CRLF) is what to type at a prompt; cmd reads the bare
  word `start` as its built-in `START`, which is why `start.bat --replay …` failed on the rig.
  `start.bat` stays for double-clicking, and the README now says both.

**CONTRACT 1.6.** §11 now states what the wire actually is. The v0.1.28 changelog claimed 8 KiB, the
lap counter and `track_length_m`/`compound_codes` in §11, but the section still said 1400 bytes and
carried none of them — documentation drift of exactly the kind that misleads the next release. §11 also
now carries `units`, `paused` and `in_menu`, and the rule that a `hello` with no game name is not an
identity.

**Lap time and the pause flag — from an audit.** Two real defects, neither introduced by this
release but both in the path the bridge now uses:

- `laps/split.py` defined **`paused_seconds` twice**; the second silently replaced the first, so the
  `game_state == "3"` branch was dead code. One definition now, and the order is: the recorder's own
  `paused_frames` evidence (§16 N2) first, then a row that carries the game's paused state, then the
  distance/speed ratio. The ratio cannot see a pause taken at 0 km/h — the grid, the pit box — which
  is why the flag has to win when it is there.
- `classify` called `paused_seconds(rows)` without the lap length, so a gap straddling the
  start/finish line was read as reversing and never counted. It now passes `track_length_m`, and a
  dead `elif False` branch is gone.
- `SimHubAdapter.drain_evidence()` gives the recorder one entry per frame (§16 N2): no writer counter
  through SimHub, so only the pause flag is evidence, and a missing `seq` stays empty rather than 0.
  Measured end to end in `tests/test_simhub.py`: 0.976 s of standing-still pause inside a recorded
  session is subtracted from the lap (`paused_seconds(rows) == 0.976`), where the speed ratio would
  have returned 0.

**From the receiver audit.** Four defects, in code this release wrote or left alone:

- **A `hello` reset the repeat signature.** The plugin re-sends its last frame after every hello, so
  once a second a duplicate was published — and for a **v0.1.28 plugin**, which has no pause flag,
  that meant one frozen row per second for a whole pause: the 79.4 s out-lap this release exists to fix,
  still broken on the old-build path. The signature now survives a hello and is cleared only when
  `hello.units` actually changes (a reload that swaps builds); that is counted (`units-changed`) and
  the declared value is kept in `channels.json` (`units_declared`), which is the only after-the-fact
  proof of which plugin build was loaded.
- **`bye` left `status.paused` true**, so the page said "paused" with no plugin loaded and the live
  clock kept banking pause time. `bye` and a dropout both clear it.
- **A paused bridge had 1.5 s of patience.** While paused the only datagram may be the 1 s hello, and
  a pause menu can stop even that; `_reap_idle` then closed the folder, so one session became one
  folder per pause. `PAUSE_DROPOUT_S` is 120 s while the flag says paused; a game closed while paused
  still ends its session, late.
- **The repeat signature came from the dict as it arrived**, so a channel sent as `NaN` and the same
  channel omitted — the same empty cell on disk — counted as a change. It is taken over the canonical
  channel list now.
- The eight tests these came from are `tests/test_simhub_audit.py`, adopted as written: they failed
  before the fixes and pass now.

**FIX-LIST reconciliation** (verified in the tree, not re-fixed): **A2b** done — `ingest/recover.py:64`
infers `sample_hz` from the rows and warns `sample_hz_inferred`; **A17** done — `core/session.py:100`
reads `utf-8-sig`; **A3** was partial, and the three gaps are closed here — `fixtures/README.md` told
the driver to type `python -m ingest.check` (the command README forbids), `ingest/check.py` answered a
wrong folder with a `FileNotFoundError` traceback (it now names `session.json` and exits 1), and the
release gate required five files while the README names six launchers. A7 (24 h corner table) stays
open for v0.3.

**Not verified here.** No SimHub plugin has been compiled or run in this environment. The `.cs` is
checked for bracket/escape integrity by the release gate now (`installer/release_check.py`,
`check_csharp`) and must still be built on the rig. The conversions are the rig's measurements;
`clutch` at 0–100 % is SimHub's documented convention and is the one column this release infers rather
than measures. With the v0.1.29 plugin the receiver's `repeat` counter will read ~0 on the rig (the
sender already dropped them); the receiver path is what an older plugin exercises.

**Known and not fixed.** A lap is up to one game period short (≤ 22 ms) because its end is the last
row kept; a pause the *game* does not flag — a long stop with the engine running — is driving time, as
it is for the game's own clock; and `status.paused` is a per-batch value when the service consumes a
batch frame by frame, so at pause onset it can also drop the batch's earlier live frames (bounded by
one poll, and no frozen frame can be written by mistake). None is worth a contract change before v0.2.

168 tests.

## 0.1.28 — the SimHub bridge plugin and its build (A8)

Missing in v0.1.27, delivered here, and the changelog then did not say so — this one does.

- **`simhub/SimCoachBridge.cs`** — `IPlugin, IDataPlugin`; one CONTRACT §11 datagram per SimHub data
  update, a `hello` every second and a `bye` on unload. Channels are read by **reflection** off a
  short list of candidate property names, and `hello.capabilities` reports which ones resolved: this
  machine cannot compile against SimHub's DLLs, so a hard reference would be a guess with no way to
  check it, while reflection turns a wrong guess into an empty channel and a rig-readable list.
  Numbers are formatted with `InvariantCulture` — a German locale would otherwise write `214,37`.
- **`simhub/SimCoachBridge.csproj`** — .NET Framework 4.8, references `$(SIMHUB_INSTALL_PATH)`, and
  **no post-build copy** on purpose.
- **`simhub/build.bat`** (CRLF) — stops with the exact message and the `winget` line if the 4.8
  reference assemblies are absent (the MSB3644 the rig hit), finds MSBuild at the documented path or
  via `vswhere`, builds with `/p:PostBuildEvent=` so SimHub's own sample's XCOPY cannot fire, and
  **asks before copying** the DLL into `Program Files (x86)`, warning that SimHub must be closed and
  that it may need administrator rights.
- **CONTRACT 1.5** — §11 corrected with the three things the receiver measured: the datagram limit is
  **8 KiB, not 1400** (a real frame is 1408 bytes median), the frame carries the **lap counter**, and
  `hello` carries `track_length_m` and `compound_codes`.

**Not compiled here.** No C# toolchain touched these files; the rig builds them. The wire format is
pinned by a test that decodes a golden datagram, byte-for-byte what the plugin emits, through the
Python receiver.

139 tests.

## 0.1.27 — the SimHub receiver (v0.2, Python side) and the four small items

Two pieces of work were left unfinished; this is what happened to each.

**Salvaged verbatim: the SimHub Python receiver.** `ingest/simhub.py` (619 lines) and
`tests/test_simhub.py` (16 tests, all passing here) implement the CONTRACT §11 bridge as a
`SourceAdapter`: UDP on 8766, `hello` carries game/car/track/layout and the compound table, `bye`
closes, silence is a dropout that fabricates nothing, and a truncated or wrong-version datagram is
rejected without raising inside the recorder thread. The driver's own 60,807-row
recording, fed through a real socket, gave **0 cell mismatches** and the same four laps as the replay
path. Three measured gaps in §11 came with it, all additive and all adopted: a real frame is **1408
bytes median, not the 1400 the contract allows** (a full 70-channel frame is 1820), the wire format
has **no lap counter** (without one the same recording gains a 2.638 s phantom out-lap at the pit
reset), and `hello` must carry `compound_codes` for the name.

**Not applied: the four small items as code.** That work was based on v0.1.23, so its
`service.py` and `recorder.py` would have reverted four releases of merged work. The items are
implemented directly instead, which is what its own notes described: A5 (replay defaults to 8766 and
takes the first free port), A6 (`/api/live/state` carries rain, air and track temperature, the
compound name and the dry/damp/wet label), A2c (already done in v0.1.19), A11b
(`recorder_stats.lap_write_ms` per lap — `[0.8, 0.7]` on a two-lap synthetic session).

134 tests.

## 0.1.26 — the length a crossing measures, and lap time split into wall and driven

A second, independent check reached the same pause conclusion and found something the first had not:

- **"Did the last lap complete?" was measured against the furthest distance seen so far**, not against
  a length the recording had actually established. A folder killed at 40 % of its first lap therefore
  looked like a *completed* lap, in the recorder and in `recover` alike. `CrossingRule` now carries
  `observed_length_m` — the distance a start/finish crossing actually measured — and a lap with no
  crossing behind it is `in`, not `timed`. Verified: 400 frames covering 10,000 m of an unknown-length
  lap now yield `in`.
- **C1 now prints both numbers**: lap 2 is `494.573 s of wall clock = 477.787 s driven + 16.786 s
  paused`. The driver's own screen said ~494.6, so the lap time matches the game while the paused
  share is visible instead of invisible — which is exactly what §15 C1 asks the driver to confirm.

118 tests, 12 of them new for this file, none of the existing ones changed.

## 0.1.25 — every gap classified, and a pause no longer lengthens a lap (R3)

All **209 gaps over 0.1 s** in the driver's 1134 recording were classified from the rows alone,
with a control (lap 3 has no frozen gap, and its span of 482.1996 s sits 26 ms from the game's
482.226 s):

| Class | Count | Evidence |
| --- | --- | --- |
| reader — the sim ran, the app has no rows | **204** (70.64 s) | distance covered = 0.71–1.24 × what the speed over the gap implies, median 0.98 |
| pause — the car froze while wall time ran | 2 | 16.5 + 0.3 s at t 543.116 |
| game — session restart | 1 | t 2.638, 8.93 s, lap counter 3 → 1, distance back 574.5 m |
| undetermined (standstill) | 2 | — |

Two consequences, both acted on:

- **A pause inside a lap lengthened it.** Lap 2 read 511.360 s where the driver's screen said ~494.6.
  `classify` now subtracts paused time, detected from the rows (distance travelled under 15 % of what
  the speed implies), with the game's own `game_state` preferred when the row carries it. Lap 2 is now
  **494.834 s**; lap 3 stays 482.200 s against the game's 482.226.
- **The evidence now travels with every recording.** `seq`, `seq_delta`, `paused_frames` and
  `game_state` are appended to the raw and lap files (CONTRACT 1.5), so the next drive distinguishes a
  reader that samples at ~22 ms from AMS2 writing at 30 fps — the file alone cannot, because both give
  the same 16.67/33.33 ms pattern.

Integration note: this patch was written against a tree that predates A16 and deleted
`end_session` and the detach-before-close guard. Both were restored from the committed tree before
merging; the two changes are now in one piece.

106 tests.

## 0.1.24 — end a session and export it, without stopping the app (A16)

The driver could not zip a session while Sim Coach was running, because Windows holds `raw.csv.gz`
open. There is now an **End session** button and `POST /api/session/end`, plus **Export** and
`POST /api/sessions/{id}/export`.

- `end_session()` runs the one close path — laps, `recorder_stats`, marker removed last, handles
  released — and the next frame on track opens a new folder. It **detaches the recorder before
  `close()`**: a raising close used to leave a dead recorder attached, so every later `add()` raised
  and the frame loop died with it. That was a latent bug in the lifecycle code, not in the new
  endpoint.
- `ingest/export.py` writes `exports/<session>.zip`: one top-level folder, `/` separators, fixed
  timestamps, the gzip member stored rather than recompressed, the marker excluded, written
  atomically. It refuses with 409 while a session is still in progress.
- Verified here end to end: a replay recording was ended over HTTP → complete folder, no marker, one
  lap, `recorder_stats` present; export → 210 KB zip; `ingest.intake` reads that zip back with all
  2,697 rows.
- Also fixed, found in the same review: a session that was opened and ended with nothing recorded read
  as `repair` on every start, and repair then printed "could not repair" over an empty stream.

**Not verified on Windows**: the file release, `os.replace` under Explorer, and clicking the button in
a real browser. That is in the driver's steps, not in a claim.

100 tests.

## 0.1.23 — adopted rig fixes L2, L3 (step 0 of the release)

Both from `rig-reports/FIX-LIST.md` section A, adopted before any other work so the release cannot
silently revert them.

- **L2 — `pid_is_running` must not call `os.kill(pid, 0)` on Windows.** There signal 0 is
  `CTRL_C_EVENT`, so the probe sends Ctrl+C to that process group: on the rig it killed the console
  running `pytest`, and in use it would have stopped a second Sim Coach that was recording. It now
  asks the kernel — `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` + `GetExitCodeProcess` ==
  `STILL_ACTIVE`, with error 87 meaning "no such process" and error 5 "exists, not mine".
- **L3 — the stale rule is gone from the no-marker branch of `inspect`.** Every cleanly closed session
  older than 180 s was rebuilt on every start: 26 s for the driver's three sessions, growing with
  history. Without a marker, "the laps agree with the lap files" is the whole test; age says nothing.
  Startup repair is 0.02 s for the same three folders.
- The repair message is flushed, so it appears in the black window instead of a buffer.

92 tests.

## 0.1.22 — a session survives the window being closed (A10)

`Recorder.close()` is the only writer of `laps/` and of the final `session.json`, and closing the
console on Windows sends `CTRL_CLOSE_EVENT`, which CPython never turns into a signal. So the folder was
left as the writer thread last saw it and the driver ran `recover.bat` by hand — three releases running.

- **A marker, not a guess.** `session.inprogress` is written when the session opens and removed as the
  last act of `close()`, so its presence means exactly "close() did not run". No timestamps, no
  heuristics about how long is too long.
- **Repair at start.** `ingest.lifecycle.repair_at_start()` walks `sessions/` before the recorder
  starts: marker with a dead pid → repair now; marker with a live pid → another instance is recording,
  hands off; no marker but no laps, a lap/file disagreement, or 180 s of silence → repair (the path for
  folders written by an older build). It rebuilds with the same `ingest.recover` the driver would have
  run, and prints what it did.
- Verified end to end: a session killed mid-recording (1 lap, truncated gzip, marker present) is
  repaired at the next start to 8,347 rows and 2 laps, the raw stream readable again, the marker gone,
  and the folder then scans `ok`.

Not done: the Win32 console handler itself. The marker makes it unnecessary for correctness — the next
start repairs — and a handler that calls back into Python from `CTRL_CLOSE_EVENT` is a risk not
worth taking without a rig to test it on.

89 tests.

## 0.1.21 — the queue sized from arithmetic, and an honest crash bound

The queue was derived from measurements instead of intuition: at 37.6 Hz a live frame needs 62
rows of buffering, 4× replay needs 250, 10× needs 625 — which reproduces the rig's 620-frame block
exactly. **600 stays**, with 2.4× margin at 4× replay, for 367 kB.

What changed is the part that was wrong:

- **`BATCH_MAX` 256 → 64.** The batch adds no throughput — high-water equals the queue depth in every
  paced trial — but it *is* kill-loss window. Reducing it costs nothing and buys back 192 rows.
- **The crash bound in the docstring was wrong.** It said 856 rows; a SIGKILL trial lost 1,065,
  because `FLUSH_EVERY_ROWS` is a third term nobody had counted. The honest bound is
  `600 + 64 + 600 = 1 264 rows ≈ 33.6 s`, and a test now recomputes it from the constants and fails if
  the docstring drifts from them.
- **The stall on the rig is CPU, not antivirus.** 89 % of a lap write is the Python formatting loop and
  1.1 % is the disk. That matters for what comes next: if the queue ever blocks on the rig, the lever
  is batching the format, not buying a faster disk or growing the buffer.

Their caveat is stated correctly: the numbers come from the 2026-11-28 capture and the 24h fixture,
since the 2026-11-29 session is not in this tree.

86 tests.

## 0.1.20 — every gap attributed, and the recorder now reports on itself

All 31 mid-lap gaps over 0.5 s in the driver's first recording were classified from the rows
alone: **26 of 31 start on a row where the old recorder flushed** (`rows_total % 600 == 0` or the 10 s
timer fired — 0.10 expected by chance), 2 sit at lap crossings, 3 are unattributed, and **none** is a
pause (a pause was injected into a copy of the rows as a control and caught exactly). Verdict: the
reader, not the game — and that reader behaviour is exactly what v0.1.17 removed by moving the flush
and the lap write off the frame thread. The driver's next drive shows 19/26/18 ms at the crossings.

- `session.json` now carries `recorder_stats` — `rows`, `pending_high_water`,
  `producer_blocks` and `producer_blocked_s` — the queue's own measurement of whether the writer kept
  up. Nobody has to write a new tool to answer that question about a session; the numbers travel with
  the folder. A deliberately unpaced synthetic run already shows it working: 74 blocks, 0.47 s.
- The only wait left on the frame path is `_Pending.put`, which blocks when 600 rows are queued: about
  a 4× margin against the worst lap-write stall measured on the rig.

85 tests.

## 0.1.19 — the track length the adapter never told anyone

R1 and R2 from the 3-lap drive were one bug. `ingest/ams2/native.py` decoded `mTrackLength` into the
snapshot and **never copied it into `SourceStatus`**, so `update_from_source` received `None` on every
frame and a live session stored `track_length_m: 0.0` for its whole life. Two consequences, both seen
on the rig: C5 was skipped, and the final-lap rule — which needs a length — classified the 25 s
fragment after the last crossing as a completed timed lap, so C1 reported a best lap of 25.329 s.

- The adapter publishes the length now, and the recorder adopts it as soon as the game reports it.
- Before a length exists, the furthest distance in the session stands in for it, so a final fragment is
  `in` even in the first seconds of a recording.
- `recover` and the adapter both measure the sample rate over **driving time only**. The real session
  now reads 38.26 Hz instead of 14.49, because a pause was being counted as if it were a sample
  interval.
- C7 reports a refuel as a note instead of a failure — a pit stop is not a fault.

Verified on the driver's own folder: length 0.0 → 25,389.48 m, sample rate 3.76 → 38.26 Hz, laps
out 462.4 · timed **459.2** · timed 461.4 · **in 19.9**, C1 best 459.203 s, C5 and C7 CONFIRM.

84 tests.

## 0.1.18 — the server must bind before it records

Every documented command was run verbatim against the shipped zip. Two findings changed code.

- **A replay that died on a busy port still wrote a session folder** — 4,001 frames and one lap
  measured on v0.1.16, because `main()` started the recorder before `uvicorn.run` bound the socket. The
  service now starts from the app's lifespan, after the bind; the same reproduction writes **0**
  folders.
- **The release gate was vacuous inside the artefact it gated.** A fresh unzip has no `sim-coach-*.zip`
  in it, so `installer.release_check` printed "no zip to check" and exited 0, and the test skipped. It
  now has `--tree`, which checks the batch files and required files of the project itself, and the test
  runs that instead of skipping. Verified by breaking `check.bat` to LF and watching it fail.
- `recover.bat` added, because the README told the driver to run `python -m ingest.recover` — and plain
  `python` is the Microsoft Store placeholder this project spends a whole script avoiding.
- Instruction drift corrected: the command count, the location of the lap CSVs, and the fixture library
  (eight sessions, ~31,300 rows per 25 km lap, ~148 MB).

82 tests.

## 0.1.17 — the writer thread (A11)

The frame thread no longer writes files. `ingest/recorder.py` now formats one immutable line, queues it,
and decides lap boundaries; a writer thread owns `raw.csv.gz`, `laps/`, `session.json` and
`channels.json`. The public API is unchanged, so nothing else in the tree moved.

Measured here, not taken on trust:

| | before | after |
| --- | --- | --- |
| worst single `add()` at a lap boundary (13k rows) | **134.7 ms** | **0.186 ms** |
| same, paced at 1 kHz (26× the real frame rate) | — | 0.712 ms max, 0.080 ms p99 |

Byte-identical output: `raw` text, `session.json`, `channels.json` and both lap CSVs hash the same as
the pre-merge recorder on 13,094 frames.

Two supporting fixes the queue exposed, both real: `write_json_atomic` shared **one `.tmp` filename
between two threads**, and `GzipTextWriter.flush` pushed data into Python's buffers without ever
reaching the OS — so a crash lost more than the code claimed. Both fixed; a flush now leaves
decompressible rows on disk.

Death with a full queue is bounded rather than unbounded: at most `MAX_PENDING + BATCH` rows (856) are
lost, and `recover` rebuilds because the writer flushes the raw stream before writing any lap file.

82 tests.

## 0.1.16 — the signs, settled by a wheel test

The driver held the wheel full left, centre, full right with the car stationary while the app captured
7,847 snapshots. That single recording closed every sign question, and it was re-decoded here rather than
taking the numbers on trust: `mUnfilteredSteering` **−0.985 … +0.990** (full left negative), `mSteering`
−0.717 … +0.720.

- **Steering needed no conversion and has none** — the raw field is already left-negative/right-positive.
- **`yaw_rate_dps` is correct**: positive in a left turn, which the wheel test now anchors.
- **`lat_g` was inverted.** C6 on the real drive read **−0.931** against a magnitude identity of 0.99 —
  the channels agreed on size and disagreed on sign. With `lat_g = +mLocalAcceleration[0]` the same
  recording reads **+0.931** and C6 confirms. This is the first defect in the project that synthetic
  data could never have found: the generator derived steering, yaw and lateral g from one curvature
  convention, so they agreed with each other by construction.

Also from the rig report: `session.json` is read with `utf-8-sig` (Notepad and PowerShell 5 write a
BOM, and both `recover` and `check` used to crash on one), and `recover` infers `sample_hz` from the
rows instead of leaving the paused rate of 3.76.

82 tests.

## 0.1.15 — recovery rebuilds what the folder is missing

A patch, adopted from an unfinished review: `ingest.recover` now rebuilds the two
header facts that were frozen at the moment the session opened while the game was paused —
`track_length_m` (inferred from the furthest distance in the rows, and flagged
`track_length_inferred`) and the channel map (from the columns that actually hold values). On the
driver's own folder that turns `0.0 m` and 2 of 70 channels into **25,389.48 m and 64 of 70**, and the
check stops skipping C5 and C6.

Also: C6 reports SKIP, not SUSPECT, when a recording has no variation to test a sign against (a car
idling in the pit is not a failure).

**C6 is negative on the real drive** — correlation −0.931 between `lat_g` and `speed × yaw_rate`, while
the magnitude identity is 0.99. So the two channels agree on size and disagree on sign: one of them is
inverted, and C2 is built on the same `yaw_rate_dps`, so both sign verdicts are suspect until a
geometric anchor settles it. That is the next task, not a patch.

79 tests.

## 0.1.14 — the session file was rewritten on every frame

Instrumenting the recorder showed that `update_from_source` marked the metadata dirty
whenever the game reported a sample rate — and a measured rate jitters every frame. Result: **402
fsync-and-replace writes of `session.json` for 400 frames**, measured again here before the fix. On the
rig that is 511 µs per frame and a file lock every frame for Defender or Explorer to collide with.

Fixed: the rate is only adopted when it moves meaningfully (0.5 Hz or 5 %), so the file is written on
the intended schedule. A test asserts fewer than 12 writes for 400 jittering frames.

The same audit measured the blocking lap write — 82/308/612 ms for 4k/15k/30k rows, i.e. 2.6 to 19.8
frames lost at every boundary — and produced a writer-thread recorder that is byte-identical to this
one on 14,715 frames, with a simulation showing loss dropping from 5 frames per leg to the 1-frame
floor. That prototype is **kept but not integrated in this build**: it is a 333-line change to the
path that writes every file the project depends on, and it deserves a reviewed release rather than a
patch at the end of one. The audit's own measurement is also the reason not to oversell it: at 32.3 Hz the
4.00 s gap is 129 frames, so the lap write explains about 20 of them.

78 tests.

## 0.1.13 — the boundary without a length

0.1.12 fixed the out-lap rule but gated it on `track_length_m > 0`, and the driver's recording stored
**0.0** because the session opened while the game was paused. So the folder on disk still split as one
921.6 s lap, and `recover` re-read the same zero and kept it that way. Fixed properly:

- **`CrossingRule`** decides a crossing from the signals alone: the lap counter rising, or the distance
  more than halving from at least 200 m **and** from at least 98 % of the furthest distance seen. No
  track length, so an old or partial folder re-splits correctly. A counter decrease is a restart and
  suppresses the wrap; a wrap within three rows of a counter boundary is the same crossing, not a
  second one.
- **One rule for both paths.** The recorder feeds the same object, so `recover` reproduces the live
  split exactly instead of approximating it with a second copy of the logic.
- When the stored length is 0.0, the furthest distance in the recording stands in for it, so a final
  fragment is still typed `in`.

The driver's session now re-splits from its own files as: out 462.375 s, timed **459.203 s**
(game best 459.257), timed **461.406 s** (game last 461.425), in 19.906 s.

Also: `provenance` no longer claims a steering negation that is not applied, and C6 stopped being gated
on a track length it never used — it was skipping on the real drive, and it does not read `steering`
at all, so the gate now tests `lat_g`.

77 tests.

## 0.1.12 — the first real drive

Built from the driver's own 23-minute recording (52,800 frames, Nordschleife 24h). The lap times in the
app now match the game's.

- **The out-lap is no longer glued to the first timed lap.** AMS2 does not move `mCurrentLap` at the
  first crossing after the pit; it only restarts `mCurrentTime`. The distance wrap now decides the
  boundary and the counter is the fallback — CONTRACT 1.4, written from that measurement. Re-splitting
  the driver's session gives out 462.375 s, timed **459.203 s** (game best 459.257), timed **461.406 s**
  (game last 461.425), in 19.906 s. Before the fix lap 1 was 921.609 s.
- **`t_s` was quantised to the Windows timer tick.** `time.monotonic()` is `GetTickCount64` on Windows:
  all 52,800 timestamps sat on a 15.625 ms lattice, 140 consecutive pairs had dt = 0, and the derived
  rate read 32.3 Hz for a recording that actually ran at **37.6 Hz**. The adapter uses `perf_counter`
  now, `sample_hz` is the mean rate, and the sampling-shortfall rule counts skipped writer updates
  instead of the unsatisfiable admitted/polled ratio.
- **Metadata is adopted from the game** once it reports real values: `track_length_m` was stuck at
  0.0 m and `sample_hz` at 3.76 because the session opened while the game was paused. With a length,
  C5 and C6 stop being skipped.
- **The channel map is written while the session is open**, so `check` no longer calls channels absent
  while the rows hold data (it said 2 of 70 present on a recording where 65 carried values).
- **The live page** shows the recording session before its first lap file: lap, distance, speed, lap
  clock, time recording and every crossing. The lap clock counts lost frames as time on track and
  excludes only pauses.
- **`ingest.intake`** takes a session zip (including Windows' backslash entry names) and reports rows,
  rate, gaps, channel coverage and the full check in one command.

77 tests.

## 0.1.11 — the two audits that were never finished

Two audits were not finished, so they were done by hand.

- **Condition labelling was wrong for any source missing one channel.** `summarise` paired two
  independently collected columns with `zip`, so rain-without-snow, snow-without-rain, or a source
  with no condition channels at all all produced the label **"mixed"** — the worst possible answer,
  because it looks deliberate. It now walks the rows: `unknown` when nothing is reported, `wet`/`damp`/
  `dry`/`snow` from whichever channel exists, `mixed` only when the weather really changes inside a
  lap. Six cases are now parametrised tests.
- **`best_by_condition` was computed and then not shown.** The page printed one best lap even when a
  session held dry and wet laps; it now lists the best per condition.
- **The 24h fixture was a 10:16 lap** — slower than the 7–9 minutes the specification asks for. Retuned to
  **8:42**, 31,310 rows, 175 km/h average, which is what the rig will look like.
- **The 24h sweep found nothing to fix in code** — no track length, name or corner count is hard-coded
  anywhere outside fixtures and docs, and identity always comes from `mTrackLocation` /
  `mTrackVariation` / `mCarName`. The gap is data: the corner table in `docs/reference/` covers the
  20.8 km layout only and is now labelled as such; the driver's 25,389 m layout needs its own table in
  v0.3.

69 tests.

## 0.1.10 — the wrappers, and a gate on the artefact

A review attacked the batch wrappers and the release process. Four findings, all fixed.

- **The wrappers swallowed failures.** `check.bat` and `dump.bat` printed the error and then exited
  0, so a failed check looked like a clean run to anything watching the exit code. They now propagate
  it, and they say "run start.bat once" instead of cmd's bare "cannot find the path specified" when
  the environment is missing.
- **`replay.bat` needed the network.** It went through `start.bat`, which runs `pip install`. It now
  runs the environment directly, so replaying a session works offline.
- **The line-ending test was too weak.** It checked only the project root and only LF counts, so a
  `simhub/build.bat` added in v0.2, a missing final newline, a BOM or a non-ASCII byte would all have
  passed while `CHANGELOG.md` claimed otherwise. The test now walks the whole tree and checks all four.
- **Nothing gated the artefact.** `installer/release_check.py` validates a zip itself — required files
  present, every batch file inside CRLF with a final newline, ASCII, no BOM, no `.git` or other hidden folder —
  and a test runs it against any `sim-coach-*.zip` in the root. The v0.1.6 artefact that shipped with
  LF `start.bat` would now be refused.

62 tests.

## 0.1.9 — frozen frames, and reading a wider file

Two reviews: one decoded the rig dump independently, one attacked the 71-column lap file. Six defects,
all fixed.

- **A paused game kept writing rows.** AMS2 bumps `mSequenceNumber` while paused and the data does not
  change — of the 196 snapshots in the rig capture, only the two bytes of the counter differ. The
  service gated only the *opening* of a session on `paused`, so pausing mid-session wrote frozen frames
  and produced a bogus `in` lap of 3.25 s at the pit wall. Rows are now dropped while paused; the
  session stays open, which is what "pause is not a new session" means.
- **Recovery blanked the conditions.** `write_laps_from_rows` built its `LapSummary` without them, so a
  recovered session lost every label and temperature band. It summarises them now.
- **The check crashed on a lap with a label but no temperature.** C8 called `min()` on an empty list
  and returned rc=1 with no report. Fixed, and it now prints "not provided".
- **One unknown trailing column aborted replay.** §2 allows columns to be added at the end, so a
  reader must ignore what it does not know; the replay path filtered nothing and `Frame` refused the
  key. It filters now.
- **The ABS/TC guard was 36 bytes early** — a section between 20,632 and 20,668 bytes raised.
- The reference script in `docs/reference/tools/` hard-coded 42 columns and "last cell is lap_valid";
  it now reads the header.

61 tests. The independent decode confirmed 57/57 offsets and all 74 values across 196 frames, and
confirmed the writer steps its counter by exactly two per update.

## 0.1.8 — the Windows data path

A review attacked the files the app writes on Windows (the batch files were the previous release's
subject). Three defects, all real, all fixed.

- **One locked `session.json` split the session in two.** `os.replace` raises `PermissionError` while
  any handle holds the target — Explorer's preview pane, Defender, or our own `/api/sessions` reader —
  and the file is rewritten at every lap and every 600 rows. The service treated the error as fatal,
  closed the recorder and opened a second folder, orphaning the frames in between. The replace is now
  bounded-retried with an fsync before the rename, and falls back to an in-place write rather than
  losing the session.
- **Recovery changed the file's bytes.** `recover` wrote its own line endings while the recorder uses
  `csv.writer`, so a recovered Nordschleife folder turned 73,865 CRLF rows into bare LF and no longer
  matched the recording. It now writes through the same writer; a test asserts the recovered
  `raw.csv.gz` is byte-identical to the original.
- **`session.json` depended on the platform.** `write_text` without `newline=` follows `os.linesep`,
  so the same session produced different bytes on Windows and here. Pinned to `\n`, with a trailing
  newline so it is a well-formed text file.

57 tests, including one that injects a transient `PermissionError` and proves the write survives it.

## 0.1.7 — conditions, the 24-hour layout, and real data

The driver's second rig report, plus a new hard rule: the app follows every change live.

- **`start.bat` had LF line endings.** Real `cmd.exe` could not find its labels (`The system cannot
  find the batch label specified - which`), so the `py`/`python` search was skipped silently — the
  rig only installed because Python happened to be in `%LOCALAPPDATA%`. All batch files are CRLF now,
  `.gitattributes` keeps them that way, and a test fails on a bare LF.
- **Conditions are recorded, and never split a session** (driver's specification §16). 29 new columns at the
  end of the lap file: air and track temperature, rain, snow, wind, cloud, terrain per wheel, tyre
  compound as a code with the table in `channels.json`, brake bias, ABS/TC, and damage. Every lap
  carries a `conditions` object in `session.json` — label (dry/damp/wet/snow/mixed), temperature band,
  medians, peak rain, compound — and `check` prints them as **C8**. Bests are kept per
  car+track+layout+condition: `/api/sessions` returns `best_by_condition`.
- **Real data at last.** The rig captured 196 snapshots of the live game. The decoder reads them
  correctly on the first attempt: version 14, `Nurburgring_2020` / `Nordschleife_2025_24hr`, 25,389 m,
  `Formula HiTech Gen1 Model3`, and a writer counter stepping by exactly **two** per update — which
  confirms the read-copy-read protocol and the parity rule from real bytes rather than from the
  header. The capture is a fixture and a test.
- **The 24-hour layout.** Fixtures now include the driver's actual 25,389 m layout under the game's own
  names, beside the 20.8 km one, plus a wet session. Nothing in the code assumes a track length.
- **`check.bat`, `dump.bat`, `replay.bat`** so the driver never types `python -m …`, and the README's
  rig test is now **3 laps** of the 24h layout, not 10.

54 tests.

## 0.1.6 — what the unfinished audits had already built

Five of the eight first-pass audits were not finished. Their partial tools were
still on disk, so rather than redo the work they were run against the final build:

- **Replay determinism and crash recovery** (their harness, self-validated against their own reference
  recorder): record twice → identical bytes; record → replay at 1x, 4x and max → identical; a 2.5 s
  pause in the recording survives; recovery from a torn recording; recovery of a finished recording
  twice. **All cases pass.**
- **An independent C1–C7 implementation** (21/21 self-tests, 22 defect variants): **7/7 CONFIRM** on
  the shipped fixtures, including its own extra checks — implied wheel radius 0.330 m, speed
  integral 1.000× track length, `r(lat_g, speed×yaw_rate) = +1.000`.
- **A 43-rule format conformance validator**: **ALL CHECKS PASSED** on a 20.8 km fixture.

Only one piece is still genuinely missing: an independent synthetic generator with machine-readable
ground truth. It is not on v0.1's critical path — the fixtures feed tests, the driver's data comes from
the game — so it is recorded as a known gap rather than redone.

Also closed here: no fixture exercised an `out` lap, the one lap type the contract defines that nothing
tested. A sixth fixture now starts mid-track and is typed `out`; all three types appear across the set.

## 0.1.5 — the README flow, run on a clean machine

The release zip was unzipped into an empty directory and every documented command executed. Eight
defects; all fixed. The worst was found while reproducing one of them.

- **The service opened a new recorder for every frame.** From 0.1.4's provenance change: the loop
  `for key, value in provenance.items()` shadowed the session-identity `key`, so `self._key` became
  the last provenance *name* and every frame looked like a car change. It wrote 1,783 folders in 1.5 s
  during a replay. Renamed; a test now asserts one replay produces exactly one folder.
- **`recover` produced a folder that nothing else could read.** It read the truncated `raw.csv.gz`
  tolerantly but left it truncated, so `ingest.check` and `--replay` then raised `EOFError`. It now
  rewrites the file with a valid trailer, and refuses politely instead of raising when the writer was
  killed before its first flush. The check also reads tolerantly and says so.
- **A recording stopped mid-lap was reported as a completed timed lap.** A 6-second recording became
  `timed, valid, 5.817 s` because the first-lap rule was tested before the final-lap rule. A final lap
  that stops short of the line is now `in`, and the check excludes it from the best lap.
- **`fixtures/README.md` named folders that do not exist**, claimed an in-lap the data did not have,
  and got the size wrong by 11 MB. Fixtures now carry distinct dates so their names are stable, the
  pit fixture really ends on the pit entry as an `in` lap, and the README lists the real names.
- **The README never said to use `.venv` for `pytest` or the server**, and never said the commands
  run from the project folder; `--speed 0` and `--no-browser` were documented nowhere while replay
  silently re-records a new session. All four are now in the README.
- **CONTRACT §6 named a module that does not exist** (`laps.rebuild`) and §10 listed twelve endpoints
  of which seven return 404. Both sections now say what exists today.

47 tests.

## 0.1.4 — the adapter boundary, audited with a foreign adapter

A review drove the recorder and the lap splitter with a second, deliberately different source
(imperial units, eight of forty-two channels, no position, no invalidation flag) and reported six
defects. Five were real; all are fixed.

- **`Thread._stop` was shadowed** by the service's stop event, so `stop()`/`is_alive()` raised
  `TypeError` — the Ctrl+C path in `core/serve.py` would have tracebacked. The event is renamed.
- **`channels.json` claimed all 42 channels present** whatever the adapter said, because the map
  defaulted to `True`. It now defaults to absent and is corrected from what was actually written as
  the session closes, so the map and the data agree by construction (§3).
- **`distance_source`, `wheel_rps_unit`, `gravity_m_s2`, `steering_sign_applied` were hardcoded in the
  service**, which is exactly the game-specific knowledge §4 A3 keeps in the adapter. Adapters now
  declare it through a new `provenance()` method (CONTRACT A10) and the service copies it.
- **`split_laps` returned nothing when the track length was unknown**, even with a perfectly good lap
  counter — recovery then reported zero laps. The counter alone now suffices.
- **The check called a channel the game never provides `SUSPECT`.** It reports `SKIP` and says which
  channels were not provided, so an absent-by-design channel is not a failure.
- R5's `lap_validity` field is now written.

44 tests, including one that drives the service with a foreign adapter.

## 0.1.3 — start.bat, executed not asserted

A review built a cmd-subset interpreter and twelve machine trees (Store alias, `py` launcher, real
3.12, spaces, `D:\`, broken and stale `.venv`, 32-bit, offline pip) and ran the shipped
`start.bat` through them. Three real defects, all fixed; the twelve-row matrix is the regression test.

- **A `.venv` that exists but cannot run was never rebuilt** — pip failed and the script blamed the
  internet. It is now removed and rebuilt.
- **The `.venv` fast path only checked `import sys`**, so a 3.11 environment ran the app on the wrong
  interpreter while every system interpreter was checked for 3.12. Same test in both places now.
- **No bitness check**: a 32-bit 3.12 passed and then had no numpy wheel. The probe now requires
  `sys.maxsize > 2**31` and the message says to install the 64-bit build.
- A failed `core.serve` no longer exits 0.
- The script carries one quoted command prefix instead of re-quoting `"%PYEXE%"`, removing a latent
  doubling-quote bug the emulator could not model.

All twelve rows now behave as intended, and `store=0` on every row confirms the Microsoft Store
placeholder is never executed.

## 0.1.2 — the lap files were not lap-relative

Found by replaying two independent checking tools against a shipped fixture. Both
flagged the same defect independently, and both now pass clean:

- **`t_s` in a lap CSV ran from the session start instead of from the lap start.** CONTRACT §2 says
  "time since the lap started" and R1 says `t_s_lap = t_s_raw − t_s_raw[first row of the lap]`; the
  recorder wrote the raw value straight into the lap file, so `lap_002.csv` began at 109.1 s. Every
  lap now starts at 0 and ends at its own lap time.
- Rebasing exposed a second-order bug: the in-memory `t_s` was unrounded, so a lap rebased in a
  second pass differed from the first in the last digit and the replay round trip stopped being
  byte-identical. `t_s` is now rounded to 6 dp at the source.
- Verification: `docs/reference/tools`-style two independent validators (28 and 43
  rules) both report PASS on a shipped session folder, and the shipped check reports 7/7.

40 tests.

## 0.1.1 — the review's defects

Four independent reviews ran against the 0.1.0 build; three were not finished but
left their findings. Every confirmed defect is fixed here, each with a regression test.

- **Recovery could not read the file it exists for.** `read_raw` used `gzip.open`, which raises on a
  stream a killed recorder never closed (the trailer is written at close). It now inflates
  incrementally with zlib, drops the torn final line, and `ingest.recover` uses the tolerant path.
- **A lap-counter *decrease* split a lap.** A restart or menu visit renumbered the session; only an
  increase is a boundary now, and the distance fallback is used only when the game gives no counter.
- **An in-lap was forced invalid.** §6 names one cause of invalidity — `lap_valid == 0` — and a clean
  in-lap is now valid.
- **Synthetic lap time restarted at zero every lap**, violating R1, and a spin lap rescaled the clock
  without changing the distance. Speed, distance and time are now integrated from one profile, so
  they cannot disagree, and `t_s` is monotonic across a session.
- **`inf` reached a CSV cell.** `format_value` now returns empty for ±inf as well as NaN.
- **`session.json` accepted any `format_version`.** A newer format now refuses politely.
- **C6 was blind to a unit error.** Correlation is scale-invariant, so a rad/s value in a deg/s
  column would have passed. C6 now also checks the magnitude identity `|lat_g|·9.81 / (v·|yaw|) ≈ 1`.

39 tests, no game required.

## 0.1.0 — recorder, replayer, lap files

The first version that does something on the rig: it records.

- **AMS2 native adapter** (`ingest/ams2/`): reads `$pcars2$` with `OpenFileMappingW` (never
  `mmap` — on Windows `mmap.mmap(-1, n, tagname=...)` *creates* the section, which would have made
  our process own the game's name), read-only so it works against an elevated game, with the
  read-copy-read `mSequenceNumber` guard, frame de-duplication, and a version gate for 13/14.
  Decoding is a pure function over 20,700 bytes, so it is tested with no game present.
- **Recorder** (`ingest/recorder.py`): streams `raw.csv.gz` as frames arrive, writes each lap CSV the
  moment the lap ends, and writes the lap verdict into every row of that lap at close because the
  game's invalid flag latches late.
- **Replayer** (`ingest/replay.py`): the same interface as the game, at 1x, 4x or max speed. The test
  is that recording `record → replay → record` produces identical lap files.
- **Synthetic fixtures** (`ingest/synthetic.py`): a closed circuit from a jittered polygon, a speed
  profile from curvature with lateral/braking/traction limits, sampled at 60 Hz. Five fixtures with
  known ground truth; the Nordschleife one is 20,832 m and ~30,000 rows per lap.
- **Recovery** (`ingest/recover.py`): rebuilds `laps/` and `session.json` from `raw.csv.gz`.
- **The check report** (`ingest/check.py`): C1-C7 from CONTRACT §15, computed from the files, with
  the C6 sign test (`lat_g` against `speed × yaw_rate`) that catches an inverted axis on lap one.
- **Server + page** (`core/serve.py`): session list, per-lap times, live state, and the recorder
  running in the background. `start.bat` finds a real Python 3.12 and never accepts the Microsoft
  Store placeholder.
- **Contract 1.2**: §4 A9, the zero-setup rule — car, class, track and layout come from the game,
  and changing any of them starts a new session.
- 32 tests, no game required: `pytest` from the root.

Known gaps: no analysis, no track map, no corners, no SimHub bridge. The page is plain HTML; the
React screens arrive with the analysis in v0.5. Wheel-speed unit is recorded raw and flagged
unverified until the rig test settles rev/s versus rad/s.

## 0.0.2 — reference set, contract 1.1 (unreleased)

Verified findings from eight independent research studies, folded in. Each document in
`docs/reference/` was checked against its sources before acceptance; the index
records which claims were re-derived and where two studies disagreed.

- `CONTRACT.md` **1.1**: new §16, eight binding rules for the AMS2 native source (frame identity via
  `mSequenceNumber`, one row per writer frame, version/length gate, `t_s` from a monotonic clock,
  `lap_valid` as a lap verdict, player-participant resolution, unset-is-not-zero, and "a header
  comment is not a unit"). Additive: no column, unit or message changed.
- `docs/reference/`: AMS2 struct (158 fields, regenerable), SimHub as a source (support matrix,
  rates, per-column provenance), the timing layer, the lap-file stress test, UDP as a cross-check,
  SecondMonitor's connector behaviour, and a 14-test rig checklist.
- `docs/reference/tools/`: the offset regenerator, the stress-test write path, and the connector
  reproduction script.
- Resolved conflicts recorded in `docs/reference/README.md`: struct version 13 vs 14 (accept both,
  gate on length), and the wheel-speed unit (header says rev/s, a real frame implies rad/s → treated
  as unverified, settled by one straight-line test).

## 0.0.1 — contract and layout (not a driving version)

- `CONTRACT.md` v1.0: lap-file format v1 copied unchanged; frame and channel model; source-adapter
  interface; recorder/replayer rules; lap and track model; analysis, coach and ideal-line result
  types; local HTTP/WebSocket API; the reserved SimHub bridge wire format; missing-data rules;
  versioning policy; the first-recording checks C0–C7.
- `core/contract.py`: the executable form of the contract (stdlib only, importable before install).
- Project layout created; `requirements.txt`, `README.md`, `start.bat`.
- `docs/task-cards/v0.1.md`: five task cards for v0.1.
- `docs/open-questions.md`: what the driver still has to answer.
- `tests/test_contract_v1.py`: 16 tests locking the column set, ordering, slug rules and tip ranking.
- `docs/reference/ams2-shm.md`: the AMS2 `$pcars2$` struct (Reiza header v14, 20,700 bytes, 158
  fields, every canonical channel mapped), independently verified — headers re-fetched by hash,
  the offset table regenerated from the header with `gcc offsetof` and matched row for row, and the
  v9→v14 "append-only" claim re-derived. `ingest/tools/regen_offsets.py` regenerates the table from
  any copy of the header, including the one in the AMS2 install folder.

Known gaps: no recorder, no adapters, no analysis, no UI yet. `start.bat` currently serves only
`/api/health`.
