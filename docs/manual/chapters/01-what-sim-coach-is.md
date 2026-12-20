# 01. What Sim Coach is

Sim Coach records what you drive in Automobilista 2 — or in any racing game SimHub can read — and shows you
where the time went. Not in one number: corner by corner, lap by lap, against your own best laps on the same
car and the same track.

It runs on your own Windows PC. It is a small local app with a web page as its face: you start it, leave its
window open, drive, and open the page it prints. Nothing is uploaded, no account is needed, and there is no
cloud service behind it.

## What it records

While the car is on track, Sim Coach reads the game's telemetry several dozen times a second and writes it to
a **drive** — a folder under `sessions\` in the app's own folder. A drive holds:

* **the frames**: speed, throttle, brake, clutch, steering, gear, rpm, the car's position on the track, the
  lap distance, tyre temperatures and wear, fuel, the session's conditions;
* **every lap**: its time, its type (out-lap, timed lap, in-lap or link), whether it is valid and if not why, and
  the conditions it was driven in;
* **the game's own lap time** beside Sim Coach's own measurement, where AMS2 reports one.

Nothing needs configuring before a drive. Sim Coach asks the game for the car, the class, the track and the
layout, and starts a new drive by itself when you change car or track.

### Which games

* **Automobilista 2, directly.** Sim Coach reads AMS2's shared memory, the same table of values the game
  publishes for dashboards. This is the **native** source, and it is the one that carries the car's position
  on the track — which is what the Lines tab draws.
* **Any game SimHub supports, through a small plugin.** SimHub is a free companion app that reads many racing
  games. The Sim Coach bridge plugin turns each of SimHub's updates into one message for Sim Coach. This is
  the **SimHub** source.
* **A recorded drive, replayed.** A drive can be played back at real speed, or faster, with no game running.
  A replay goes through the same path as a live recording and writes a new drive.

AMS2 can be recorded through both sources at once: the native window reads the game directly and the
SimHub window reads it through SimHub. The two copies are recognised as the same drive, and the native copy
is the record: the SimHub copy takes its lap types, its validity and its weather from it.
[Chapter 04](04-starting-and-stopping.md) explains the two windows; [chapter 03](03-simhub.md) explains the
plugin.

## What it shows you

Every drive is a row on the **History** page. Open one and you get four tabs, all of them worked out from the
recorded frames — the game does not have to be running:

* **Report** — every lap with its time and the gap to your best, one line of "what happened", the corners
  that cost you the most time, then every corner with its braking point, apex speed and exit speed. The
  losses of the corners add up to the lap.
* **Graphs** — any laps against each other along one distance axis: the time gap, speed, brake, throttle,
  gear, rpm and steering, with the corner names along the bottom.
* **Lines** — the path each lap took round the track, drawn on a map of it, with a mark where that lap
  braked, turned in, hit the apex and got back on the power. The **ideal lap**'s line is drawn on the same
  map, and a real picture of the track can sit under the line: **Aerial** where a free source exists,
  **Satellite**, **your own picture**, or **None** (dimmed or switched off).
* **Session** — lap times over the session with the reason on every greyed row, a sector grid every 200 m,
  the grip circle, the rpm you actually shifted at in each gear, and tyre temperatures per lap.

From any drive you can also print a **track sheet** (chapter 07). The **Career** page adds up all your driving
and draws three pictures from your counted laps — the collection of every lap, your best lap as a mountain
of height and speed, and your records as a staircase (chapter 06) — and the **drive report** opens on your phone (chapter 11).

There is also a **second screen**: a read-only page for a tablet, a phone or a second monitor standing next
to your rig. It shows the lap you are on, the last lap, your best, the gap to your ideal lap, the sector
and whether the recorder is writing; the speed and a few other items can be switched on. [Chapter 11](11-the-second-screen.md) covers it.

And there is an **in-game overlay**, drawn over the game by SimHub while you drive: the corner ahead
and its name, the gap to a reference lap, the distance to that lap's braking point, the pit lane, your
pedals and speed against the reference lap's, and a map of the track whose dots light up like a
wheel's shift lights. [Chapter 12](12-the-in-game-overlay.md) covers it.

**Spoken cues** (off by default) let Windows' own voice read the lap time and its gap, whether the lap
was under or over your target, and a note when you leave the pits — it starts in a quiet moment and is cut off
when you brake or turn hard (chapter 11). **Driver profiles** keep several people's histories apart on one PC, one click to switch
(chapters 06 and 16). **Duels by file** send one lap as one file and compare it with your own laps on
the other PC (chapter 13). The **Leaderboard and badges** page shows your best counted lap and each
named driver's best per car, track and layout, and badges from your own counted laps (chapter 06).

## What it does not do

Stated plainly, because a manual that oversells is worse than a short one:

* **It does not send your drives anywhere.** No upload, no telemetry of its own, no account, no cloud.
  While it runs it sends nothing to the internet; the only things that go further are the package
  download when it installs (the first start, and after an update) and one optional corner-name tool you
  start yourself (chapter 16). The app's
  pages answer only your own computer. The second screen is the one thing that listens on your home
  network, and it is read-only and needs a pairing token (chapter 11 and chapter 16).
* **It does not change the game.** Sim Coach only *reads* AMS2's shared memory: it opens the game's section
  for reading and never writes to it, and it never creates that section (a game that starts after Sim Coach
  finds the name free). It sends no inputs and installs nothing into the game.
* **It is not a coach beside you.** After a drive the Report gives up to three short tips — what to do
  differently, at which corner, and what it cost (chapter 08). They come from fixed rules over your own laps.
  No tip is spoken while you drive (the spoken cues only read times), and none is given where the recording does
  not show a clear mistake.
* **It does not draw over the game by itself.** The in-game overlay is drawn by SimHub, through a
  second plugin and three dashboards that come with the app (chapter 12); without SimHub there is no
  overlay, and the pages are a browser away, on the PC or on the second screen.
* **It does not read other games directly.** Automobilista 2 has a native reader; any other game needs
  SimHub and the plugin.

## What you need

* **A 64-bit Windows PC.** Sim Coach is tested on Windows 11.
* **Python 3.12**, 64-bit, from python.org. Sim Coach builds its own environment on the first start; you do
  not install any package by hand. The Microsoft Store's `python` is a placeholder and is refused — chapter 02
  shows the exact message.
* **Automobilista 2**, with the **Shared Memory** option set to **Project CARS 2** (chapter 02). Without that
  setting the game publishes nothing and Sim Coach sees nothing.
* **SimHub** (free) and the Sim Coach plugins, only if you want to record other games, a second copy of
  an AMS2 drive, or the in-game overlay. Chapter 03 covers the plugins, chapter 12 the overlay.

About 1 GB of disk is comfortable to start with. A drive takes anything from a few kilobytes to around a
hundred megabytes, depending on its length and how many laps it holds; chapter 15 says what is where and what
is safe to delete.

## Everything stays on the PC

The app's folder holds Sim Coach itself, its Python environment (`.venv\`), your drives (`sessions\`) and the
**store** (`.cache\`), its folder of answers it has already worked out. All of it is files on your disk. Copy the whole folder
to another PC and your drives go with it; the store rebuilds itself if it is missing.

There is one exception to "nothing listens on the network", and it is on purpose: the **second screen**
listens on your home network so a tablet can reach it — over plain http at first, and over https once you
have made a certificate for it (chapter 11). It refuses any address outside private networks, is read-only,
and needs the pairing token shown as a QR code on the app's page. `SECURITY.md` in the app's folder states the
same rules, and chapter 16 explains them in full.

## How this manual is organised

Chapters 02 to 05 get you installed and recording: Python, AMS2's shared memory, the first start, SimHub,
the two windows, and what happens while you drive.

Chapters 06 to 13 are the pages, one chapter per page or per group of actions: History, a drive's page, the
Report, Graphs, Lines, the second screen, the in-game overlay, and import, export and delete.

Chapters 14 to 19 are the reference you will come back to: the helper tools, where files live, privacy and
security, troubleshooting, the glossary, and an appendix of ports, commands and file names.

Terms are used the same way everywhere: a **drive** is one recorded folder, a **lap** is one crossing of the
line, a **sector** is a 200 m piece of the track, and the **ideal lap** is the fastest of each sector added
up. The glossary in chapter 18 defines all of them.

If you only read one chapter before your first drive, read chapter 04. If something does not work, chapter 17
lists the messages you are most likely to meet and what to do about each.
