# 16. Privacy and security

Sim Coach keeps everything on your own PC. It has no account and no cloud, it sends nothing to the
internet while it runs, and the only thing it ever opens to another device is the read-only second
screen on your home network. This chapter says what that means
in practice, which parts you can check for yourself, and how to report a problem if you find one.

## Everything stays on your PC

Your drives, the analysis and the stored answers are files in the app's own folder, and the app
writes them there. The store — the folder `.cache\` — is part
of that folder too, which is why the whole thing can be copied to another disk or backed up as one
piece.

Six details are worth knowing: the only times anything goes over a network, and two new things that stay on
your PC:

* **Installing downloads the app's packages.** `start.bat` downloads the packages listed in
  `requirements.lock` from PyPI when they are not installed yet — on the first start, and after an
  update that changes the list — with a checksum for every file. Otherwise everything is already on
  disk.
* **The second screen answers your home network**, and only private addresses — see below.
* **One helper command asks OpenStreetMap for corner names.** `python -m analysis.gazetteer add` is
  a command you run on purpose to give a new track its corner names; it asks three public
  OpenStreetMap services once per track and keeps the answer. The app never calls it, and it
  never runs on its own.
* **The pictures under the line are downloads you start.** On the Lines tab or the picture page
  (`/session/<drive>/map-picture`) a button fetches one picture of the track, once: **Satellite** is
  EOX Sentinel-2 cloudless 2025 (`https://tiles.maps.eox.at/wms`, about 10 m a dot, licence CC BY-NC-SA 4.0, credit drawn on the
  picture); **Aerial** is the Rheinland-Pfalz survey office's DOP20 service
  (`https://geo4.service24.rlp.de/wms/rp_dop20.fcgi`, dl-de/by-2-0; about 33 MB for the Nürburgring 24 h layout),
  Emilia-Romagna's orthophoto of 2022 for Imola (`https://servizigis.regione.emilia-romagna.it/wms/rer2022_rgb`, CC BY 4.0) and,
  for Laguna Seca and Sebring, USGS NAIP Plus (`https://imagery.nationalmap.gov/.../exportImage`, public domain). The request holds the area of the track and nothing about you,
  your drives or your laps; it carries a fixed name and no cookie, account or identifier, and a
  redirect to another host or to plain http is refused. The bytes are kept in `.cache\satellite`
  inside the app folder with the source and licence, and every later view works offline — switching
  pictures, taking one off the map (it stays kept), loading your own in between, leaving the page or
  restarting asks no map service again. Nothing is requested until you press the button, and no page
  asks for it by itself. Monza has no aerial source: nobody allows a copy there. For any track you can load a picture of your own from the PC and mark three places on it
  and on the line; it stays on this PC.
* **A duel by file is one file you send yourself.** On a drive's page, *Duel by file* makes one zip
  holding the lap's facts and, if you tick the box, the lap's own trace columns. The browser saves it
  to your downloads and nothing is uploaded. On the other PC, *History → Duels by file* checks the
  file before keeping it (`duels\` in the app folder, its unpacked trace in `.cache\duels\`) and
  shows the comparison. There is no server and no account: a deadline in the file is a date nobody
  enforces, the file can be opened and edited by anyone, and the numbers in it are the sender's word
  — its checksum shows the trace arrived whole, and a checksum is not a signature. A duel never joins
  your drives or your best laps.
* **The spoken cues are Windows' own voice, on this PC.** When you switch them on, Sim Coach starts
  one hidden `powershell.exe` helper that uses `System.Speech`; it reads the cues from Sim Coach and
  makes no network request of any kind. Nothing is downloaded and nothing is sent.

**Saving the report as one file** (chapter 08) is your browser saving a file: the app builds the page on this PC, the browser writes it where you choose, and nothing is sent anywhere. The file is yours to keep or share; it holds the drive's numbers and no token, no certificate and no folder path.

**The leaderboard and badges** are worked out on this PC from the drives already in the app's folder, imported drives included, and kept as one small snapshot in `.cache\leaderboard` inside the app folder. They use the same rules as the History card and the Career page: only whole, valid, timed laps count, a drive recorded through two windows counts once, and each driver's rows are compared only with that driver's own drives. Nothing is sent anywhere; the two switches on the page turn either part off, and the setting is kept in `leaderboard.json` beside your drives.

The app itself writes only inside its own folder, with one exception: the first run of the automatic
clean-up of old drives that removes anything keeps a copy of what it removes in `sim-coach-backups`,
beside the app folder (chapter 13). Two helper commands write outside it:
`python -m ingest.convert` keeps a dated backup of each drive it converts in
`%LOCALAPPDATA%\sim-coach-backups`, deliberately outside the app folder so a backup of the app does
not copy the backups; `simhub\build.bat`, after it has built the two SimHub plugins, offers to copy
them into SimHub's own folder, and does so only if you answer yes; and `simhub\install-overlays.bat`
copies the three overlay dashboards into SimHub's `DashTemplates` folder, also only after a yes.

The app also **reads** SimHub's own map files (`PluginsData\Automobilista2\MapRecordsCloud` and
`MapRecords` in SimHub's folder) to draw the track on the overlay and on its own page. It opens them for
reading only and never writes, moves or deletes them.

Eight small settings files sit in the app's own folder: `overlay-settings.json` (which lap the overlay
measures against), `target-times.json` (your target lap times), `friend-reference.json` (a friend's lap chosen as the reference for one car,
track and layout: the drive folder's name, the lap number and the driver's name), `profiles.json`
(the names of the people who drive on this PC and which one is active), `owner-name.json` (your own name, when you gave one), `spoken-cues.json` (whether
the spoken cues are on, which of them, and the voice rate and volume), `leaderboard.json` (the two
switches of the Leaderboard and badges page) and `duel-settings.json` (the switch for duels by
file). They say nothing about a lap's content, are never written into a drive and are never sent
anywhere. A drive recorded while a named profile is active gets that name in `driver.json` beside
the drive, as a shared drive already does; switching profiles writes no drive folder and makes no
network request.

## Only your own computer can open the app's page

The pages you read — the front page, History, a drive's page — are answered by a web server that listens on
`127.0.0.1` and nothing else. That address is the PC
talking to itself: no other machine, on your network or outside it, can reach a page there.

The app also checks the name each request was addressed to, and refuses anything that is not this
PC, in a sentence that says so:

> Sim Coach answers only on this PC (127.0.0.1 or localhost), and this request was addressed to evil.example; nothing was done

The check is there because a web page can point its own name at your PC and try to reach the app
under that name; a request carrying a foreign name is refused before it is answered.

## Only the app's own page can change anything

Viewing is one thing; changing is another. Every request that changes something — closing a drive,
deleting a drive or laps, importing a file, choosing the overlay's reference lap, choosing a
friend's lap as the reference — must come from Sim Coach's own page (or from a program
on this PC that is not a web page). A request that comes from another website is refused, and says
why:

> this action came from another website (Sec-Fetch-Site: cross-site); only Sim Coach's own page can change your drives, so nothing was done

> this action came from https://example.com, not from Sim Coach's own page; only the app's own page can change your drives, so nothing was done

So a website you happen to have open in the same browser cannot delete a drive, end a session or
import anything, even while the app is running. The app's own pages are unaffected: they ask their
own origin, which is the app itself.

## The second screen has its own rules

The second screen is the one part of the app that listens for other devices, so it has rules of its
own:

| rule | what it means for you |
|---|---|
| read-only | every address it answers is a read. There is no address that deletes a lap, imports a zip or ends a session |
| paired | every address needs the token: a 24-character code that is in the address and in the QR code. Without it the answer is a 401 and a sentence saying where the code is |
| private networks only | a request from an address outside the private ranges (10/8, 172.16/12, 192.168/16, link-local) — the internet, a router forwarding the port — is refused with a 403 that names the address and the rule |
| two controls, on this PC | only two things are not a read, and both answer this PC only: **forget all devices** replaces the token, and a click on the pairing page's address or kiosk button opens the live page in a window of its own on this PC. A tablet that sends either is refused |
| https once a certificate is made | with a certificate the second screen is served over https; until then it is plain http on your home network. https is the one to aim for — chapter 11 says how |
| cached shell on the device | on an https address the phone or tablet keeps the live page's shell, manifest, icons and wake clip in its own browser storage (a service worker, `/sw.js`), so the page opens without the PC. The lap numbers are never cached: every number comes from the PC on each poll. **Forget all devices** replaces the token, and the next load clears the old token's entries |

The token is a secret in a small way, and it is treated like one. It is kept in
`.cache\second_screen\token`, written whole or not at all so a power cut cannot leave half of it
behind, with mode 0600 on systems that have file modes; on Windows there is no mode to set, so it is
protected the way every other file in the app's folder is, by your own Windows account.

Two honest limits. The token travels in the address, because a QR code has to carry it, so anyone who
can read the address on your home network has the token. And the pairing page says plainly what the
second screen exposes: the numbers the live page draws and, for finished drives, the report, the tips and
the names of the newest drives.

## What an import is checked for

A drive that arrives as a zip is checked before anything is written, and the checks run in the order
that makes a refusal safe: the whole archive is read, the folder is rebuilt in a staging area, the
rebuilt copy is checked, and only then is it renamed into `sessions\`.
An import that is refused leaves your drives exactly as they were.

The limits are generous for a real drive and small for an attack:

* **2 GB** for the zip file itself, before it is read at all;
* **4 GB** for what it would unpack to, and **20,000** files;
* **no links** inside the zip, and no member that would write outside the drive's folder: a name with
  `..`, a name starting with `/`, or a name with a drive letter is refused;
* the contents must be a Sim Coach export — one folder holding a `session.json`, with the laps beside
  it — and a drive with the same name is not overwritten.

Each refusal is a sentence, after the zip's own file name (for example `drive.zip: `):

> the zip holds 25,000 files, more than any session (at most 20,000); nothing was imported

> the zip would unpack to 6.0 GB, larger than any session (at most 4 GB); nothing was imported

> the zip carries a link (session/laps/lap_001.colz); a Sim Coach export never does, so nothing was imported

> the zip tries to write outside the session folder (..\\evil.txt); nothing was imported

> the zip is damaged (BadZipFile: Bad CRC-32 for file 'session/laps/lap_001.colz'); nothing was imported

## Names are shown as text, never as code

A drive's name, its car, its track and its notes come from the drive's own `session.json` — including
the ones an imported zip brings. Every one of them is shown as text on the page, never as markup, so
a name cannot carry a script into your browser.

A drive's folder name has the same rule from the other side: it must be one plain name inside
`sessions\`. A name with `..`, a slash, a backslash or a colon is refused with `no such session` —
a colon matters on Windows, where `C:x` names a folder on another drive.

## Installs use exact versions with checksums

`start.bat` installs the app's packages from `requirements.lock` with pip's `--require-hashes`. Each line of the lock file is one package at one exact version, and each
`--hash` is the checksum of one of that version's files: pip installs those files and refuses any
other, so a package that is not the one the app was tested with does not get installed. The lock file holds 35 packages, and it is generated, not typed.

## The SimHub plugins

The bridge plugin sends its telemetry to `127.0.0.1` on port 8766 and nowhere else, and the app listens for it on that
same address only. The traffic does not leave your PC, so no firewall rule is
needed for it.

The overlay plugin opens no port at all. It asks one address for the overlay's values —
`http://127.0.0.1:8765/api/overlay/state` unless you change it — and refuses any address that is not
on this PC (`127.0.0.1`, `localhost` or `::1`), with a sentence on its page saying why. That address
only reads: nothing the plugin asks can change a drive. Its traffic does not leave your PC either.

## Windows' firewall

The app's own pages never need a firewall rule, because they answer this PC only. The second screen
does: it listens on all of this PC's addresses so a tablet can reach it, so Windows' firewall has to
let it in on your private network — allow it **on private networks only**. That is the
one setting outside the app that a tablet needs, and it is a thing to check when the tablet cannot
open the page.

## What none of this protects

Be clear about the edges, so you are not surprised by them:

* Anyone who sits at your PC can read your drives, and can press anything on the app's pages. The
  rules above are about other machines, not about other people at your keyboard.
* Anyone on your home network who can read the pairing page can read the second screen's numbers.
  That is the trust boundary the token draws, and it is why **forget all devices** exists.
* A screenshot or a photograph of the pairing page carries the token with it.
* A zip you import is checked, not trusted: it is checked for the things above, and its contents are
  still a file from somewhere else.

## How to report a security problem

Report it privately rather than in a public issue:

* on GitHub, use the repository's **Security** tab → **Report a vulnerability**, or
* by email to `rogersswai@icloud.com`.

Describe what you found and how to reproduce it. Fixes go into the latest version; older versions are
not maintained.
