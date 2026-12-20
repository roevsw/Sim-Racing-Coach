# 17. Troubleshooting and FAQ

This chapter is for the moment something does not work: Sim Coach will not start, the game is running but nothing is recorded, a tablet will not show the second screen, a drive will not open. Every message below is quoted exactly as Sim Coach writes it, and every entry ends with what to do next. Where a subject is described in full somewhere else, this chapter points there rather than repeating it.

## Where Sim Coach says things

Sim Coach speaks in four places. Knowing which one to look at is half of every fix. Where a message contains a name, a port or a count, the part that varies is written here in angle brackets, as in `<name>`; everything else is the app's own text.

| Place | What it looks like | What it is for |
| --- | --- | --- |
| The console window | A text window, lines beginning `[Sim Coach]` | The start of the app, the address of the page, and anything that went wrong before the page could open |
| The live line on the page | Under the title, beside a small dot: `checking…`, then the state of the recorder | Whether frames from the game are arriving now |
| A line under a button | Under **Export**, under the import box, under a delete confirmation: `failed: …`, `not imported: …`, `not deleted: …` | The reason an action did not happen |
| The second screen | The row **connected, paused, error** on the tablet (off until you tick it under **What to show**), and the smaller line under it | What the recorder is doing, in one short line and one long sentence |

The lines in the console window carry the app's own words in full. When you ask for help, copy them: the app itself tells you to, in the last line it prints before it stops — `[Sim Coach] The app stopped with an error. Copy the text above when reporting it.`.

Nothing in this chapter asks you to edit a file, and there is no setting to repair. Every fix is a button, an address, a folder, or a command typed once.

## Sim Coach will not start

`start.bat` checks the machine before it starts anything, and it has five ways to stop. Each one prints its own paragraph in the console window.

![A start that stops: here requirements.lock is missing.](../images/04-console-failed-start.png)

*A start that stops: here requirements.lock is missing.*

### It cannot find Python

```
  Sim Coach needs a 64-bit Python 3.12 and could not find one.

  If a Microsoft Store window opened, that was the "python" placeholder,
  which is not Python. Install 3.12 from
    https://www.python.org/downloads/windows/
  choose the 64-bit installer, tick "Add python.exe to PATH", then run start.bat again.
```

Do exactly that. Two details matter. The Microsoft Store's `python` is a placeholder that opens the Store instead of running anything, and `start.bat` skips it on purpose when it looks for a real Python. And the tick box **Add python.exe to PATH** puts the new Python in one of the places `start.bat` looks; it also looks for the `py` launcher and in the usual install folders.

### It cannot make the `.venv` folder

`[Sim Coach] Could not create the .venv folder. Is the project folder writable?` 

`.venv` is the private Python folder Sim Coach builds inside its own folder on the first start. The message does not say why the folder could not be made. Move the whole Sim Coach folder to an ordinary folder you can write to — for example `D:\sim-coach` — and run `start.bat` again.

### It cannot find `requirements.lock`

```
[Sim Coach] requirements.lock is missing from this folder, so nothing was installed.
             It lists the exact package versions and their checksums; get it with the app.
```

`requirements.lock` is the list of the exact packages Sim Coach installs, each with a checksum. If it is missing, the folder you have is not the complete one: unzip the Sim Coach zip again into a fresh folder and run `start.bat` from that folder. Do not copy a `requirements.lock` from somewhere else; the checksums are what make the install safe.

### Installing the packages failed

```
[Sim Coach] Installing the requirements failed.
             Check the internet connection and run start.bat again.
             If pip said THESE PACKAGES DO NOT MATCH THE HASHES, a downloaded file was not the
             one the app was tested with, and pip refused it: nothing was installed.
             If you installed Python yourself, make sure it is the 64-bit build:
             numpy has no 32-bit Windows wheel.
```

Read the lines above this paragraph before you do anything. If they say `THESE PACKAGES DO NOT MATCH THE HASHES`, a downloaded package was not the file the app expects, and nothing was installed: run `start.bat` again on a different connection, or wait and try later. Otherwise the usual cause is the internet connection, and running `start.bat` again is the fix.

### The app started and then stopped with an error

`[Sim Coach] The app stopped with an error. Copy the text above when reporting it.` 

The paragraph above that line is the reason, in the app's own words. Copy all of it.

### Not a failure: the first start is slow, and a rebuild is automatic

On the first start the console prints `[Sim Coach] First run: creating the Python environment. This takes a few minutes.`. It is not stuck; leave it alone.

If the `.venv` folder exists but cannot be used — the wrong Python version, a 32-bit build, or Python moved after the folder was built — `start.bat` prints

```
[Sim Coach] The .venv folder cannot be used - wrong Python version, a 32-bit build,
             or Python has been moved. Rebuilding it.
```

and then deletes the folder and builds it again. The only cost is the few minutes the rebuild takes.

### The helper files say the environment is not built yet

`check.bat`, `recover.bat`, `replay.bat` and `dump.bat` all print the same line when there is no `.venv` yet:

`[Sim Coach] The Python environment is not built yet. Run start.bat once, then try again.` 

Run `start.bat` once, close it, and run the helper again. When a helper stops for another reason it says so: `[Sim Coach] The check could not run. The text above says why.`, `[Sim Coach] Recovery could not finish. The text above says why.`, `[Sim Coach] The replay stopped with an error. The text above says why.`, `[Sim Coach] The capture failed. The text above says why.`. The text above is the reason each time. Chapter 14 describes what each helper is for.

## The page does not open, or opens on an unexpected address

The console window prints one line you can always trust:

```
[Sim Coach] open http://127.0.0.1:8765/  (Ctrl+C to stop)
```

The number in that address is the port the page is on. Normally it is 8765. If another program already holds 8765, Sim Coach takes the next free port instead of failing — it tries up to twenty in a row — and the line in the console shows the one it took. So when the page does not open at 8765, read the address in the console and open that one. `Ctrl+C` in the console window stops the app.

Sim Coach opens your browser for you, unless it was started with `--no-browser`. If no browser appeared, the app is still running: open the console's address by hand.

The second screen has its own port, and it follows the page: 8787 when the page is on 8765, and it moves by the same amount if the page had to move. Its address is printed in the console in full, token and all. If the second screen's port is already taken, it takes the next free one, again trying up to twenty in a row, and the console prints the address it really has. Only when none of them is free does Sim Coach say so, in one line, and everything else keeps working: `[Sim Coach] second screen: not started (<reason>)`.

## The game is running but nothing is recorded

![The page right after a start, with AMS2 closed and no drive recorded yet.](../images/02-first-page-empty.png)

*The page right after a start, with AMS2 closed and no drive recorded yet.*

First look at the live line on the page. In a native window with AMS2 closed it says `the game is not running`; in a SimHub window with nothing heard yet it says `listening on 127.0.0.1:8766 for the SimHub bridge (nothing heard yet)`. Once frames arrive it reads `recording`, then the lap, the speed, the lap time and the game, car and track. Where a source has a problem, the line ends with `error: ` and the source's own short code. The full sentence that goes with the code is written by the source and shown on the second screen, on the small line under the **connected, paused, error** row; that row is off until you tick it under **What to show** on the tablet.

### The native window: AMS2's shared memory

When AMS2's shared memory is not published, the line on the page says in plain words that the game is not running, or that AMS2's shared memory is switched off, and names the setting:

`the game is not running, or AMS2's shared memory is switched off: $pcars2$ is not published (winerror <code>). Start AMS2 and set Options -> System -> Shared Memory to 'Project CARS 2'.`

Do what the sentence says: start AMS2, and in its options set **Shared Memory** to **Project CARS 2**. Sim Coach keeps looking for the memory once a second, so the game is picked up without restarting the app.

The memory can stay behind as a frozen copy after the game closes (another program such as SimHub can keep it) or while the game sits in a menu. After two seconds with no new frame the app lets go of it and says `no new frame from AMS2 for 2 s: the game is paused in a menu, or it is not running`; when the game's process is also gone, the line the recorder state carries is `the game is not running`. Bring the game back to the track, or start it.

### The SimHub window: the bridge

The SimHub window reads datagrams from the SimHub plugin on `127.0.0.1:8766`. Four sentences cover almost every problem, and each names its own cause:

| Sentence | What it means |
| --- | --- |
| `listening on 127.0.0.1:8766 for the SimHub bridge (nothing heard yet)` | The receiver is up and SimHub has sent nothing. SimHub is not running, or the plugin is not enabled |
| `no datagram from the bridge for <n> s; is SimHub running and the plugin loaded? (gaps in a recording are normal; this is silence at the socket)` | It was working and stopped. Look at SimHub |
| `the bridge is up and has not named a game yet; frames are held until a hello names one (start the game, or wait one second)` | The plugin is loaded and SimHub has not seen a game yet |
| `cannot listen on 127.0.0.1:8766 (<reason>). Another Sim Coach is probably running; the bridge keeps sending, this receiver retries every second.` | Two SimHub windows on one PC. Close the other one |

The order in which you start the SimHub window, SimHub and the game is not critical: the plugin sends its hello every second, so a receiver that starts later hears it within about a second. Chapter 03 gives the recommended order and covers the plugin itself.

A game that is paused or in a menu is not a fault: `the game is paused or in a menu; no new datagram until it resumes (<n> s)`.

A folder that was opened and closed again with fewer than five rows and no finished lap is not a drive, so an accidental start-and-stop leaves nothing in History.

## Nothing is recorded after End session

**End session** closes the drive being recorded and leaves the app running. After it, the recorder holds new frames back until the car has actually driven away from where it stopped: `the session was ended from the page at <time> (lap <n>, <m> m): nothing is recorded until the car moves 20 m from there or the session changes (<n> frame(s) held so far)`.

That is the whole rule: drive 20 metres, or change car, track, layout or game. A source that carries no lap distance cannot see the car move at all, and its sentence says so instead — `… nothing is recorded until the session changes (a new track, layout, car or game) — this source carries no lap distance, so the car moving again cannot be seen (<n> frame(s) held so far)`. In that case a new drive starts when the game changes something about the car or the track.

## You changed track or car while the app was recording

You do not have to end the session first. One drive holds one car on one layout, so Sim Coach closes the
old drive and starts a new one by itself:

* **another track or layout**: the old drive is closed once the paused game has named the new track for
  3 seconds. Until you drive, the second screen's live page says `the track changed: the last session is
  closed, and a new one starts when the car drives`;
* **another car**: the old drive is closed when the new car moves, so looking at a car in a menu ends
  nothing.

For two minutes after the new drive began, the run page's live line and the second screen say `track
changed: a new session started`, or `car changed: …`, or `track and car changed: …`.

## The second screen does not pair

The second screen is read-only, and it answers only a device that holds the token, on your own home network. Three sentences cover the three ways a tablet can be turned away.

![The pairing page with a certificate in place.](../images/11-pairing-page.png)

*The pairing page with a certificate in place.*

**The address has no token, or an old one.** The tablet shows:

`this address needs the token the app printed and showed as a QR code (the address ends in ?t=…). Open the app's own page, and open "second screen" in its footer: the code is there.` 

Open Sim Coach's own page and, in its footer, open the fold-out beside the **Second screen** button — it names the second screen and this PC's address — and scan the QR code inside it, or follow its **look again · what it exposes** link to the pairing page and scan or open the address there. (The **Second screen** button itself opens the live page in a window on this PC; it does not show the code.) The full address carries the token; an address typed without it will never work.


If a tablet that was paired before now shows this, the token was replaced — someone pressed **forget all devices** on the pairing page, and this PC then shows `All devices forgotten: the token is new, so every tablet and phone must scan again. The address that opened this page is the old one — the links and the code below are the new one.`. Scan the current code again.

**The device is not on your private network.** The tablet shows:

`the second screen answers private-network addresses only (this machine, 10/8, 172.16/12, 192.168/16, link-local), and <address> is not one of them` 

The app refuses anything but a private address on purpose. Join the tablet and the PC to the same home Wi-Fi.

**This PC has no address a tablet can use.** The pairing page and the page footer say, in one sentence:

`This PC has no private-network address<extra>, so a tablet or phone cannot reach the second screen — join the Wi-Fi the tablet uses on this PC, then press "look again" (no restart is needed).` 

When the PC is on a cable that gives it a public address instead of a home one, `<extra>` names it: ` (203.0.113.191 is not one)`. Press **look again** on the pairing page after joining the Wi-Fi; that page re-reads the PC's address on every load and every ten seconds, so no restart is needed.

Two smaller messages a tablet may show: `not allowed: this address's token is not the app's any more — pair again from the footer`, and, for anything that is not a read, `the second screen is read-only: POST is not a method it answers. Nothing here deletes, imports or ends a session.`.

![The page footer: the versions and the Second screen button.](../images/16-footer.png)

*The page footer: the versions and the Second screen button.*

## The tablet's screen still goes to sleep

The live page carries one line about the screen, in the row **the screen** (on unless you untick it under **What to show**), and its words are the diagnosis:

| The line | What it means |
| --- | --- |
| `tap the page once to keep the screen on` | Nothing has been touched yet |
| `screen held — wake lock` | The browser is holding the screen awake |
| `screen held — video clip` | The fallback hold: the page is playing a silent clip. It is never reported on an iPad or iPhone |
| `not held — open the https address (the pairing page has the certificate)` | The page is on plain http, where a browser does not allow the wake lock |
| `not held — this browser refused the wake lock` | The address is https and the browser said no |

`screen held — wake lock` is the state to aim for, and it needs https. The https address exists once the app has a certificate; see the next section.

## The certificate warning on a tablet

With a certificate in place, every second-screen address the app prints is https. Until a device trusts the certificate, its browser warns about the https address, in the browser's own words. That is expected: the certificate is one this PC made for itself, and each device has to trust it once — in the app's words, `A device that has never seen this certificate trusts it once`.

The pairing page carries the link for each kind of device, and the steps are written there too:

- **iPad or iPhone:** tap **the profile**, allow the download, then **Settings → General → VPN & Device Management → Sim Coach → Install**, then **Settings → General → About → Certificate Trust Settings → Sim Coach → full trust**.
- **Android:** tap **the .cer**, then **Settings → Security → Encryption & credentials → Install a certificate → CA certificate**, and pick the downloaded file.
- Then open the **https** address again, or re-scan the code. The warning does not come back on that device.

If the app has no certificate yet, every second-screen address is http, and the console prints the one command that makes one:

```
python -c "from core import second_screen; print(second_screen.make_certificate())"
```

Run it once in the Sim Coach folder, then start the app again. It writes `.cache\second_screen\tls\cert.pem` and `key.pem`, valid for 825 days, and prints what it did. It needs `openssl` on `PATH`. Without it, what it prints says so: `openssl was not found on this machine, so no certificate was made. The second screen stays on http, where the live page keeps its one line while nothing holds the screen — and the clip it plays is the fallback. Git for Windows ships an openssl; Windows 11 itself does not.`

If `cert.pem` and `key.pem` are there but cannot be loaded, the second screen still starts, on http, and the console prints the certificate command again. Run it again to make a new pair, then start the app again.

## The overlay shows nothing, or only part of it

Start with the **Sim Coach** page in SimHub's left-hand menu (chapter 12): its first line says in one
sentence whether Sim Coach is answering, and the lines under it say what is missing.

- **There is no Sim Coach entry in SimHub's left-hand menu.** The overlay plugin is not loaded. Check
  that `SimCoachOverlay.dll` is in SimHub's folder (`build.bat` copies it when you answer **y**) and that
  **Sim Coach overlay** is switched on in **Add/remove features** (chapter 03).
- **The three dashboards are not in Dash Studio.** Run `simhub\install-overlays.bat` as administrator
  with SimHub closed, then start SimHub (chapter 12).
- `Sim Coach is not running, or nothing is listening at that address. Start Sim Coach, then SimHub, then the game.`
  — start Sim Coach. If it is running, check the address on the page: it must name the window that
  records this game, `http://127.0.0.1:8765/api/overlay/state` for the native window or
  `http://127.0.0.1:8767/api/overlay/state` for the SimHub window.
- `Sim Coach is answering, but it is not recording: the game is off or it has not seen it yet.` — the
  overlay shows SimHub's own numbers and `NOT RECORDING`. Drive out on track; recording starts by itself.
- `That address cannot be used: …` after Save — the address must start with `http://`, be on this PC
  (`127.0.0.1` or `localhost`) and name the overlay values, usually ending in `/api/overlay/state`. The
  sentence says which of these failed, and the previous address stays in use.
- **The gap, the braking point, the violet line and the ghost are empty**, and the page lists them under
  `Sim Coach has no value yet for:`. There is no reference lap yet: on the first lap of a drive, or with
  `my previous valid lap` chosen before a valid lap is finished. They appear once a lap that can be the
  reference is complete.
- **The map shows nothing.** The map's outline comes from SimHub's own map file for the layout, and SimHub
  keeps those for AMS2. On a track it has no map file for, or in another game, there are no dots. The small
  map on Sim Coach's own page then reads `this drive's outline` instead of `SimHub's track`.
- **The shift-light dots stay white.** Neither the game's rev limit nor a red line for the car is known to
  SimHub, so there is nothing to measure the revs against.
- `Sim Coach has not answered for … s` — no answer within the stale limit on the page (2000 ms unless
  you change it). Every Sim Coach value goes empty until a fresh answer arrives; nothing old is shown as
  if it were new.

## The pictures under the line

**Satellite** (chapter 10) is EOX Sentinel-2 cloudless 2025 at about 10 m of ground a dot: the whole lap is clear and a single corner is soft. When you zoom in further than that, the map says so in a sentence and the picture fades — that is not a fault, and **Aerial** (where a free source is listed, such as the Nürburgring, Imola, Laguna Seca or Sebring) or a picture of your own is sharper. A download answers with a sentence instead of a picture when the service cannot be reached, the licence permits no picture for this track, the lap does not fit the real map, or your PC is offline; the map stays the plain drawing and nothing is saved. A picture is kept in `.cache\satellite` in the app folder; **Take it off the map** on the picture page sets it aside in `.cache\satellite\kept`, and putting it back shows it again without a download. To free the disk space (about 30 MB for the sharp Nürburgring aerial, about 0.1 MB for the satellite picture), or to fetch a fresh copy, delete that track's folder with Sim Coach closed. For a track with no free picture, or with no mapped line to fit to, load a picture of your own on `/session/<drive>/map-picture` and mark at least three places on it and on the line.

## A duel file, a profile or a leaderboard that will not do what you expect

- **A duel file is refused**: the sentence says which check failed — it is not a duel zip, its manifest is damaged, a car/track/lap is missing, its trace does not match its checksum or its own clock disagrees with the lap time. Nothing was kept; ask the sender for the file again.
- **A profile shows no drives**: a named profile holds exactly the drives whose `driver.json` carries that name. Drives recorded before profiles were turned on, or while the owner was active, belong to the owner; name a drive on its History block to move it to a profile, or switch back to the owner.
- **The leaderboard says it is preparing**: the snapshot is built in a background process on first use (a few seconds on a large pool) and refreshed at the end of the next start-up sweep; the page shows itself as ready when it is done. While a drive is being recorded the last snapshot is shown and says so.

## A drive will not open

A folder inside `sessions\` is a drive only when it holds `session.json` **and** either `raw.csv.gz` or at least one lap file. History lists nothing else, and a folder that cannot be read is skipped rather than shown. So a drive that is missing from History is either not a drive by that rule, or its folder is not inside `sessions\`.

- If you copied a folder in by hand, check that `session.json` came with it, and put the folder directly inside `sessions\`, not inside another folder.
- If the drive stopped early because Sim Coach or the PC was closed, the next start repairs it and says so: `[Sim Coach] repaired an interrupted session: <name> (<n> rows, <m> lap(s))`. Wait for that line before you conclude the drive is lost, then open the drive again.
- If a second Sim Coach was already using the folder, this one says `[Sim Coach] skipped <name>: <reason> — another Sim Coach is using it` and moves on.
- A page asked for a drive that is not in `sessions\` answers `no such session`.

If History lists a drive but its page shows an error instead of opening, run `check.bat` on the drive's folder (chapter 14) and keep what it prints with the console's text.

## When there is no ideal lap

The ideal lap is added up from the fastest of each 200 m sector over the laps that may be compared. When it cannot be added up at all, the Report and the Lines tab print one sentence that begins `your ideal lap — nothing to sum` (on the Lines tab with a capital Y), and the rest of the sentence names the reason:

| The sentence continues | What it means |
| --- | --- |
| `this drive's recording could not be read, so there is no lap to measure a sector on` | The folder is damaged. See the section above |
| `the drive does not say which car, track and layout it is, and an ideal lap is added up only within one car, track and layout` | `session.json` does not carry the drive's identity |
| `this drive's recording lists no laps to add up` | The drive has no laps at all |
| `because no lap of this drive may be compared: lap <n> is an out-lap, not a timed lap; …` | Every lap was refused, and the sentence names up to three of them with the rule each one failed. The rules are `timed, valid, usable, whole and possible for the track's length` |
| `no 200 m sector of this drive could be measured (its lap files carry no distance axis, or there are no rows to cut into sectors)` | The lap files have no distance, so no sector can be cut |
| `every sector this drive and the drives it may be compared with could measure was a recording fault rather than a stretch of tarmac` | The sectors exist and none of them is usable |

The fix follows from the reason. A drive with only out-laps and in-laps needs a timed lap before it can have an ideal lap. A drive whose lap files carry no distance cannot have one, and the sentence says so instead of inventing a number.

A drive on **Nordschleife tourist** recorded before Sim Coach knew that layout's finish lists the road back to the start as invalid laps of 20 to 30 seconds and refuses every real lap, because `the rows cover 92 % of the lap, not a whole lap`. Such a drive can be corrected. In a Command Prompt in the app folder, `.venv\Scripts\python.exe -m ingest.links` lists the drives it would correct and writes nothing; with `--apply <a backup folder>` after it, each of those drives' `session.json` is copied to that folder and then corrected. No lap is changed or deleted.

Related, and printed in the same place: `No timed lap to compare against the best yet.`. The drive has no valid timed lap apart from the reference lap, so there is nothing to compare.

## Export, import and delete refused

Each of the three draws its refusal on the page: `failed: …` under **Export**, `not imported: …` under the import box, `not deleted: …` under a delete confirmation. The sentences behind them are the app's own.

- Exporting a drive that is still being recorded: `<name> is still being recorded; end the session first (End session on the page)`. Press **End session**, then export.
- Deleting a drive that is being recorded: while the drive is live the **Delete session** button is disabled and its title reads `recording now`. If the request arrives anyway, the answer is `not deleted: <name>: this session is being recorded right now (its in-progress marker is present)` or `not deleted: <name>: Sim Coach pid <n> is using this folder`. End the session first.
- Deleting every lap of a drive one at a time: `that would delete every lap; use Delete session instead`. Use **Delete session**.
- Deleting single laps with nothing ticked: `tick the laps to delete first`. Tick the laps first.
- Importing a zip that is refused: every sentence begins with the file's name. The common ones are `<file>.zip: that file is not a zip (<reason>); nothing was imported`, `<file>.zip: a session called <name> is already in the sessions folder; nothing was imported and the session already there was not changed`, and `<file>.zip: the zip holds 21,000 files, more than any session (at most 20,000); nothing was imported`. A zip exported by Sim Coach from another PC is fine; a zip that is something else is not. Chapter 13 has the full list.

## A problem report you can read before you send it

Every page of Sim Coach on this PC has a **Problem report** link in its footer (the Backup page has one too). It opens the Problem report page, which builds one plain-text report from what Sim Coach already knows about this PC:

- the versions: Sim Coach, contract, lap files, stored answers, Python, the operating system and the four packages;
- the size of the pool: drives, drive folders, recorded and counted laps, folders that could not be read, and how many drives belong to another driver;
- the recorder's state line, its message and its last error;
- the start-up sweep: whether it is running, at what priority, how far a redo has got, and recent page timings;
- the overlay feed's chosen reference and its health;
- the newest backup in the backups folder and the last automatic clean-up run;
- whether the second screen listener is running, on which port and scheme;
- the recent error lines those parts of the app already keep. The app does not save its console window to a file, and the report says so instead of pretending to have a log.

The page shows the whole report first. **The report holds no tokens or pairing addresses, no certificates or keys, no folder or file paths, and no user names.** Its own first lines say what it holds and why, and what is left out. If a stored error sentence did contain a path, a file name, a token or a name, the report leaves it out (shown as `[left out]`) and its last line says how many items were left out.

Nothing is sent anywhere. Press **Save report** and Sim Coach writes one file, `sim-coach-problem-report.txt`, into the `problem-reports` folder inside the Sim Coach folder; the line beside the button says when it is saved. Press it again and the same one file is replaced. Send that file to whoever is helping, or do not — that choice is yours. If the page's scripts are switched off, the preview still shows the whole report: select its text and copy it. Reading the page writes no file at all, and no drive folder is changed.

## Two limits you may meet

**The SimHub window has no track map.** World position is not sent for AMS2 through SimHub — `CarCoordinates` is empty for that game — so a drive recorded through the SimHub window has no line to draw and the Lines tab has nothing to show. Record the same game through the native window to get the map.

**The SimHub window may not know whether a lap is valid.** Lap validity arrives only if SimHub itself exposes it. When it does not, the drive's `channels.json` keeps `lap_validity: unknown` rather than claiming a verdict, and the lap file's own verdict is `lap_valid is empty in every row: the game's verdict is unknown (R5)`.

Two smaller limits are worth knowing because you meet them on a page rather than in a message. The zoom on the Graphs tab stops at one five-hundredth of the lap: on a 5 km track the tightest window is about 10 m, however far you turn the wheel. The Lines tab stops at one five-hundredth of the map's width and height. And clicking a corner row on the Report does not open the Graphs tab zoomed on that corner; the waterfall bars and the section buttons do zoom.

## FAQ

**Does Sim Coach need the internet?**
Only to install its packages — on the first start, or when `.venv` is rebuilt — and when you run the optional corner-name tool (`python -m analysis.gazetteer add`), which asks OpenStreetMap for a new track's corner names. While it runs it sends nothing anywhere; every drive stays in its own folder on your PC.

**Where are my drives?**
Inside `sessions\` in the folder Sim Coach was unzipped into. Chapter 15 has the whole layout.

**Can I use it with the game closed?**
Yes. Every page works from what was recorded, so you can open a drive with AMS2 closed.

**Which version do I have?**
The page's title line reads `Sim Coach v0.4.10`, the console prints `[Sim Coach] 0.4.10 · contract 1.9` at every start (followed by the `source:` line), and the footer of every page reads `contract 1.9 · lap files v1`.

**Why does the time on the page differ from the time the game showed?**
The game's own time is kept with every lap. It becomes the lap's time — the one every page shows — only when it agrees with the app's own measurement to within 0.5 s. When it does not, the app's measurement is used and the game's number is kept beside it. Chapter 05 explains when that happens.

**Why is a lap marked invalid?**
The reason is written on the row, in the app's words: `invalid – track limits`, `invalid – crashed (inferred)`, `invalid – pit entry` and so on. Chapter 05 lists every reason.

**Does the overlay slow down the recording?**
It is kept apart from it: the overlay plugin does nothing on SimHub's data update except count it, and
asks Sim Coach on a thread of its own; Sim Coach works the overlay's values out on its own thread, twice
a second. How much processor time it costs while you drive has not been measured yet. Chapter 12 says
more.

**How do I stop Sim Coach?**
Press **End session** to close the drive and leave the app running, then `Ctrl+C` in the console window — or close that window — to stop the app. End the session first: a drive left open when the window closes is repaired at the next start, and a repair is a repair, not a recording.

**Nothing in this chapter matches what I see.**
Open **Problem report** in the footer, read the preview, press **Save report**, and keep the one file it writes in the `problem-reports` folder inside the Sim Coach folder. Beside it, copy the exact line the page or the second screen shows, and the name of the drive (at the end of the grey line under the track name on its History row, for example `2026-12-11_2214_ams2_monza_formula-hitech-gen1-model3`). Those are what any answer needs. For a drive whose recording looks wrong, `check.bat` prints a report about it in its window — see chapter 14.

For a security problem, use the private route in `SECURITY.md` rather than a public post: **Report a vulnerability** on the repository's Security tab, or the email address given there.
