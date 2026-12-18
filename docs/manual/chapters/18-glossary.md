# 18. Glossary

Every term this manual uses, in the sense it uses it. Where a term also names something on a page, the
page's own spelling is given in quotes.

**all-time best** — your quickest valid lap in one car, on one track and layout, across every drive you have
recorded there; by default only laps driven in the same conditions count. History lists it per track and car,
and the Report marks it "★★". The pages abbreviate it "PB".

**apex** — the slowest point of a corner. The Report gives each corner's apex speed.

**app's time** — Sim Coach's own measurement of a lap, taken from the recorded frames. It is the lap's time
when the game gave no time or the two disagree by more than half a second; where the game's time agreed and
became the lap's time, the app's measurement is kept beside it. Also called the *app's measurement*.

**braking point** — the place where a lap's last brake application before a corner's apex began, given as a
distance in metres from the start line.

**bridge** — the SimHub plugin that carries telemetry from SimHub to Sim Coach. See **SimHub source**.

**car class** — the class the game puts the car in, shown on the drive's card ("class unknown" when the game
does not report one). Laps are compared within the same car, track and layout; the class plays no part.

**conditions** — the weather a lap was driven in (dry, damp, wet, snow, mixed or unknown) and its
track-temperature band (cold, cool, mild or hot); the tyre compound is recorded too. The all-time best and
the ideal lap use only laps of the same weather and band unless you choose "compare all conditions", and a
lap whose conditions are unknown is never left out. Inside one drive every lap is measured against the
reference, whatever its weather.

**copy** — one window's folder of a drive that the native window and the SimHub window recorded at the same
time: the *native copy* and the *SimHub copy*. For the all-time best, Sim Coach counts the two as one drive
and uses the native copy's lap.

**corner** — a bend of the track, numbered `T1`, `T2`, … in the order the lap meets it, or called by its real
name (Hatzenbach, Parabolica, …) where a name table exists for that track. A corner has a braking point, an
apex and an exit; the Report shows all three.

**dashboard** — SimHub's word for a screen layout drawn by SimHub, such as the three Sim Coach overlays.
SimHub edits and places them in **Dash Studio**.

**delta** — the difference between two lap times, or between your lap and the ideal lap, at the same point of
the track. On the Report it is the gap to the reference lap; on the second screen it is the gap to the ideal
lap; on the overlay ("VS BEST") it is the gap to the overlay's reference lap.

**drive** — one recorded folder under `sessions\`: one car, one track, one layout, from the first frame to the
end of the recording. Each drive is one row on the History page.

**End session** — the button that closes the drive being recorded, leaving the app running. A new drive
starts when the car moves on again or the game starts a new session. A window must not be closed while a drive is recording; end the session first.

**export** — writing one drive out as a zip file, to copy it to another PC or to keep it. Export is on the
History page. See **import**.

**flying lap** — a timed lap driven at speed, as opposed to one that starts or ends in the pits. This manual says **timed lap**; the app's own sentence about an out-lap uses the words "flying lap", so you will meet both.

**frame** — one reading of the game's telemetry: the values at one moment. Sim Coach records several dozen
frames a second, and every page is built from them.

**game's time** — the lap time the game itself reports, saved with each lap. Where it agrees with the app's
time within 0.5 s, the game's time is the lap's time on every page.

**ghost** — on the overlay's map, the violet dot that shows where the overlay's reference lap was at the
same lap time as you.

**grip circle** — the Session tab's plot of the reference lap's sideways acceleration against its forward and backward
acceleration, drawn against the car's own envelope rather than a fixed 1.0 g circle. Also called the
*friction circle* in some books; this manual says grip circle.

**Hide invalid** — the switch that hides invalid laps from the pages without changing any analysis. One click
brings them back.

**History** — the page that lists every drive you have recorded, newest first, with your all-time bests per
track and car. It also holds export, import and delete.

**ideal lap** — the fastest of each 200 m sector, taken from the laps that may be compared with each other,
added up. It is not a lap you drove: it is a sum of the best pieces. The Report quotes it as a lap time; the
Lines tab draws its line.

**import** — reading a drive back from a zip written by **export**, on this PC or another one. Import is on
the History page and refuses a zip that is not a drive, or that would unpack to more than 4 GB or 20,000
files.

**in-lap** — the lap that ends in the pits, and also a lap the recording stopped inside before it reached the
line (End session part-way round, the game closed, the app stopped, the car put back in the pits from the
menu) or a piece of a lap too short to be a whole one. Also called the *in lap*; the pages mark it "in".

**invalid lap** — a lap that does not count, with the reason kept: the car left the track
("invalid – track limits"), crashed, entered or left the pits, or the session restarted. Usually a timed lap,
but an out-lap or an in-lap can be invalid too (for example "invalid – pit entry" on an in-lap). Invalid laps
are shown greyed out unless **Hide invalid** is on.

**join** — the place where the ideal lap's line changes from one lap's piece to another's. On the Lines map
the change is made where the two lines meet, and the remaining gap is spread over a short curve. The hover
names which curve was used.

**lap** — one crossing of the start and finish line. A lap has a type (out, timed or in), a time and a
validity. It is also the unit the Session tab and the Report list.

**lap type** — "out" for an out-lap, "timed" for a lap that counts, "in" for an in-lap, "link" for a link.

**layout** — the version of a track (Nordschleife against the 24h layout, for example). The game reports it,
and Sim Coach keeps drives of different layouts apart.

**link** — the road from the finish to the start on a layout where they are two places, such as Nordschleife
tourist. It has a row and a number in the lap list, and it is not a lap: it is neither valid nor invalid and is
never compared. Chapter 05.

**line** — the path a lap took round the track, drawn from the car's recorded positions. The Lines tab draws
one line per ticked lap.

**native source** — reading Automobilista 2's shared memory directly. It needs no add-on, and it is the only
source that carries the car's position on the track.

**out-lap** — the lap that begins in the pits, after you leave the garage. The pages also call a lap "out"
when it is the first lap of a recording that began away from the start line, or the lap after a restart. It
has a lap time, but it is not a timed lap and is not compared: the pages mark it "out".

**overlay** — the in-game overlay: three SimHub dashboards drawn over the game while you drive, fed with Sim
Coach's values by the **overlay plugin** (chapter 12).

**overlay plugin** — the second SimHub plugin, "Sim Coach overlay". It asks Sim Coach for its values and
hands them to SimHub's dashboards, and adds the **Sim Coach** page to SimHub's left-hand menu. It records
nothing; recording is the **bridge**'s job.

**PB** — the pages' short name for the **all-time best**: "PB 1:45.957", "+0.000 PB", "7 ★ PB". It is not the
"★", which marks this drive's best valid timed lap.

**recorder** — the part of Sim Coach that writes frames to a drive's folder while you drive.

**reference lap** — the lap of a drive every other lap is measured against: its quickest valid timed lap, or,
when it has none, its quickest complete lap. The Report names it on its details line ("reference lap 7"); some
page texts call it "the best lap" ("vs best", "the first dot is the best lap"). The **overlay** has a reference
lap of its own, chosen on Sim Coach's page: this drive's best valid lap (the default), your previous valid
lap, or your all-time best.

**shift lights** — the lights on a race car's wheel that climb with the revs. The overlay's map draws its
track dots the same way: white, then blue, yellow and red as the revs near the limit, flashing red at it.

**replay** — playing a recorded drive back through the app with no game running, at normal speed or faster.
A replay records a new drive; the original is untouched.

**Report** — the tab that shows every lap, the corners that cost you time, and every corner's numbers.

**sector** — one 200 m piece of the track. The ideal lap is built sector by sector, and the Session tab's
grid shows every sector of every lap.

**second screen** — the read-only page for a tablet, phone or second monitor. It shows the lap you are on,
the last lap, your best, the gap to the ideal lap, the sector and whether the recorder is writing; the speed
and a few more items can be switched on.

**session** — the same thing as a drive, as the Session tab and the app's files name it. There is also a
**Session** tab, which shows one drive's timing: lap times, the sector grid, the grip circle, shift points and
tyre temperatures.

**session folder** — another name for a drive's folder under `sessions\`; this manual says "drive's folder"
(see **drive**). Its name is the date and time of the drive, the game, the track and the car.

**SimHub** — a free companion app that reads many racing games. Sim Coach can record through it, so games
other than Automobilista 2 can be recorded, and SimHub draws Sim Coach's in-game **overlay**.

**SimHub source** — reading telemetry that SimHub forwards through the Sim Coach bridge plugin. It works for
any game SimHub supports; for Automobilista 2 it does not carry the car's position, so the Lines tab's map
needs the native source.

**source** — where frames come from: **native**, **SimHub**, or a replayed drive. Each window records from one
source.

**store** — `.cache\`, the folder where Sim Coach keeps answers it has already worked out, so a page can open
without recalculating them. It is rebuilt when it is missing or out of date; nothing in it is a recording.
One part is not rebuilt: `.cache\second_screen\` holds the second screen's token and certificate, so clearing
`.cache\` means every paired device must pair again, and the second screen uses http until a certificate is
made again.

**timed lap** — a lap that counts for time: not an out-lap and not an in-lap. It is still invalid if the car
left the track or crashed.

**token** — the pairing code a tablet needs before the second screen will answer it. It is part of the second
screen's address, and the QR code on the app's page carries that whole address. It is saved in `.cache\second_screen\token`, so a paired tablet stays paired after a restart.

**track limits** — the edge of the track as the game judges it. A lap the game invalidated while two or more
wheels were off the road reads "invalid – track limits" in the validity column.

**warm-up** — the background work Sim Coach does after a start, rebuilding stored answers so that pages open
quickly. It yields to a page you open, and History shows its progress.

**window** — one running copy of Sim Coach. The **native window** records AMS2's shared memory directly (pages
on port 8765) — a plain start does this unless a SimHub bridge is found;
the **SimHub window** records through SimHub (pages on port 8767).
