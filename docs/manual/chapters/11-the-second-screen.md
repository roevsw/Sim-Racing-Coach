# 11. The second screen

The second screen is a read-only page that Sim Coach answers for a tablet, a phone or a monitor
beside the wheel. It shows a few large numbers while you drive: whether the recorder is writing, the
lap you are on, the delta to your ideal lap, the target lap time and the gap to it, the sector you
are in, your last lap and your best lap of this drive. It cannot change anything, and it needs no
second program — it is opened by the same Sim Coach window that records the drive.

## A finished drive on the phone

The same address serves two more pages, for after the drive. **The drive report** (`/report`; click **Drive report on your phone** at the bottom of any page of the app and scan the code that opens) shows the newest finished drive: every lap with the best one marked, the ideal lap, the tips, the corners that cost most, and the speed, throttle and brake of the best lap. **save this report as one file** at its top saves the same page as one HTML file that opens offline (chapter 08). `other drives` at its foot opens an earlier one. **The tips** (`/tips`) are the Report tab's tips (chapter 08). Both work with the game closed.

The first time you open a drive's report it says `the report is being prepared on this PC` and opens by itself a few seconds later. It is worked out beside the window that records, so you may look at a report while you drive.

## What it is for

A tablet on your rig, or a small monitor you can see out of the corner of your eye, answers the three
questions you ask yourself between corners: am I recording, what is my lap, and am I up or down on my
ideal lap. The page is built for that and nothing else: one column, big type, and nothing that appears
only under a mouse pointer, because a touch screen has none.

It is not a second copy of the app. It does not show the map, the lap table, the corners or the
graphs, and there is nothing on it that deletes a lap, imports a drive or ends the session. Those
belong to the app's own window and cannot be reached from a device.

![The second screen's live page during a lap, with its seven standard boxes.](../images/06-tablet-live.png)

*The second screen's live page during a lap, with its seven standard boxes.*

## Starting it

There is nothing to switch on. Every time the app runs, the second screen runs with it, in the same
window, and its address is printed in the console on the line right after the source line:

```
[Sim Coach] second screen: http://192.168.1.50:8787/live?t=…
[Sim Coach]   read-only; on the private network only, and the token above is the key. The page's footer shows the same address as a QR code, and the token is kept on disk so a paired tablet survives a restart.
[Sim Coach]   to hold the screen (https): python -c "from core import second_screen; print(second_screen.make_certificate())" — then start the app again and trust it once per device.
```

The third line is there while the second screen is on plain `http`; "https and the certificate", below, explains it.

The address is this PC's address on your home network. The code after `?t=` is the **token**: the
pairing code the tablet must carry. It is 24 characters — letters, digits, and the two signs `-` and
`_`.

The second screen has its own port, and that port is always the app's own port plus 22:

| the app was started on | the second screen is on |
|---|---|
| 8765 — a normal start | 8787 |
| 8766 — a replay | 8788 |
| 8767 — the SimHub window | 8789 |

If that port is already in use, the app tries the ports after it, twenty ports in all. If none of them can be opened, the
console says so and the app runs without a second screen:

```
[Sim Coach] second screen: not started (no free port between 8787 and 8806 on 0.0.0.0: …)
```

That is not a reason to stop. The recorder, the pages and your drives are unaffected.

To start the app with no second screen at all, pass `--no-second-screen`. It suits a machine whose
firewall cannot be opened, or when you want nothing else listening on this PC.

## The pairing page and the QR code

Every page of the app ends with a footer that reads `contract 1.9 · lap files v1` and, right after
it, three things: a button **Second screen**, a link **Drive report on your phone**, and an openable line that names the second screen with
this PC's address and port, `192.168.1.50:8787`. Open
that line and the QR code appears under it; point the tablet's or phone's camera at it. This is why
you never type an address.


![The page footer with the second-screen fold-out open: this PC's address, the QR code and the link to the pairing page.](../images/10-history-footer-second-screen.png)

*The page footer with the second-screen fold-out open: this PC's address, the QR code and the link to the pairing page.*

The same thing, bigger, is the pairing page. The footer's **look again · what it exposes** link
opens it. (The address the QR code carries opens the live page itself, not the pairing page.) Its
own words:

> **Second screen — read-only**
> look again — this page re-reads this PC's address on every load, and every ten seconds while it is open, so a cable or Wi-Fi change shows up here without a restart.
> Point the tablet's or phone's camera at the code, or open the address below. Both carry this run's token, and both open the small live page; the finished drive is at the drive report.

Below that are the address, the QR code, the section **The drive report on your phone** with a code of its own,
a button **Open a kiosk window** and, when the page is
opened on this PC, a section **Paired devices**. The page also explains how to make the connection
secure — see "https and the certificate", below.

### The token, and forgetting a device

The token is kept in the app's store, the folder `.cache\`, in the file
`.cache\second_screen\token`. Because it is kept, a tablet that
has paired once keeps working after you restart the app, and so does a shortcut or a kiosk window on
your rig. The pairing page says it in one sentence:

> The token in every address above is kept in `.cache/second_screen/token` on this PC, so a tablet that has paired keeps working after a restart.

A kept token needs a way to stop trusting a device, and that is the button **forget all devices** on
the pairing page, on this PC. It makes a new token at once, so
every tablet and phone must scan the code again. The page it comes back to says so:

> All devices forgotten: the token is new, so every tablet and phone must scan again. The address that opened this page is the old one — the links and the code below are the new one.

A window still open on the old address stops working until you reload it from the footer. On a
tablet, the live page's numbers stop changing, and its **connected, paused, error** box (off unless
you tick it under **What to show**) says it in one line: `not allowed: this address's token is not
the app's any more — pair again from the footer`.

The button appears only when the pairing page is opened on this PC through the footer's link, which
uses `127.0.0.1`. A tablet's POST to the same
address is refused, with the sentence:

> forgetting the paired devices is a control on this computer, not on a device: 192.168.1.5 is not this machine, so nothing was changed. Press it on the pairing page in the app's own window.

## The live page and its elements

The address the QR code carries opens `Sim Coach · live`: one column
of large boxes on a dark background, one number per box. Nine boxes are on from the first load and
four more are one tick away. (The picture below predates the two target boxes.)
The names below are the app's own.

| box | from the first load | what it shows |
|---|---|---|
| recording light | on | `recording`, `connected, not recording` or `not recording`, beside a lamp that is red while the recorder is writing |
| current lap | on | `lap 4 · 1:32.500`, and under it the distance into the lap, `0.50 km` |
| delta to the ideal | on | `-0.312`, green while you are ahead of the ideal, red while you are behind, plain within 0.05 s of it |
| target lap | on | your target lap time for this car, track and layout, as `7:28.000`; under it the last completed lap against the target, as `the last lap was 0.512 s under the target` |
| gap to target | on | `-0.412`, green while the projected lap is ahead of the target, red while it is behind, plain within 0.05 s of it; under it the gap in words — `0.412 s ahead of target · projected from the ideal lap` — or why there is no gap |
| the sector being driven | on | `sector 37 of 127`, and under it its two edges, `12.00–12.20 km` |
| last lap | on | `1:33.250`, and under it `lap 3` |
| best lap of this drive | on | the best timed lap of this drive so far, in the same shape |
| the screen | on | the one line about keeping the screen awake — see below |
| the ideal lap | off | the ideal lap's time, and under it `127 sectors` |
| speed | off | `187 km/h` |
| car and track | off | the game, the track and the car as the game names them, for example `AMS2 · Nurburgring_2020 · …`, and the layout under it |
| connected, paused, error | off | `on track`, `paused`, `the game is not running`, `waiting for the game`, or `error: …` with the recorder's own message under it |

The list of switches is under **What to show** at the bottom of the page. Each box has a checkbox
with the same name, and the browser you ticked them in remembers your choice. Set the boxes once
on each device you use.

An address may pin its own set instead: add `&hide=` and the boxes to hide, separated by commas, to
the end of the address, for example `&hide=speed,where`. The names it takes are `light`, `lap`,
`delta`, `target`, `targetgap`, `sector`, `last`, `best`, `ideal`, `speed`, `where` (car and track),
`state` (connected, paused, error) and `screen`. A pinned window shows every box it does not name,
never follows the choice ticked in the browser and never writes back. To keep a monitor beside the
wheel to two numbers, name the rest.

The page asks the app for its numbers once every two seconds. That is the
same rate the app's own live page uses, so a tablet is a second reader of the same clock and never a
faster one.

## The target lap time and the gap to it

A **target** is a lap time you are chasing — `7:28.000` on the Nordschleife, say. You set it on Sim
Coach's own page at `http://127.0.0.1:8765/`: at the bottom, open **Target lap time**. The car, track
and layout boxes are already filled from the drive the page is showing; type the time as
`minutes:seconds`, for example `7:28.000`, and press **Save**. One target is kept for each car,
track and layout, so a different car or track has its own. **Clear** removes the one named in the
three boxes, and unticking **show the target and the gap** keeps the number but hides it from both
screens. The targets live in `target-times.json` in the app's folder, beside
`overlay-settings.json` — never in a drive's `session.json`.

**The gap is a projection.** A target is one number for a whole lap, so during a lap the gap can
only say where the lap is heading: your lap clock now, plus the time the comparison lap needed from
the metre you are on to the line, minus the target. On the second screen the comparison lap is the
ideal lap — the same one the delta above it is measured against. The note under the gap says so:
`0.412 s ahead of target · projected from the ideal lap`. A gap within 0.05 s of the target reads
`on the target`.

The gap is empty, with a sentence saying why, when there is nothing to project from: on the first
lap of a drive (it can be an out lap), between the finish and the start on a layout whose finish is
not its start, when there is no ideal lap yet, or when no lap is in progress. The target time itself
is still shown. When the lap is finished, the finished lap against the target is a fact, not a
projection, and it appears under the target as `the last lap was 0.512 s under the target`.

Neither box changes anything a device can do: they are reads like the rest of the page. They can be
hidden with the checkboxes under **What to show** like every other box.

## Spoken cues

On Sim Coach's own page, at **Voice while driving**, you can let Windows' own voice read three short cues while
you drive. It is off until you press **Turn the voice on**; **Hear the voice now** reads one sentence at once, so you
know that it works and comes out of the right speakers. It says: the lap
time (and the gap to the comparison lap the overlay already uses, or *new best*) when a lap
finishes; whether that lap was under or over your target lap time, when one is set; and one note
when you are back on the track after the pits. A cue waits for a quiet moment — no heavy braking or
turning, not paused and not in the pits — and is dropped if that moment does not come within four
seconds. It is as short as a driver would say it, for example *seven thirty seven point five, point four slower*,
about three and a half seconds; with a target set, the gap to the target comes instead of the gap to the best lap. When
you brake or turn hard for a second before it is finished, it is cut off. With both windows open, the one that reads the game directly speaks and the other stays silent. The lines under the
buttons show what was last said and, if one was left out, why; when the voice does not work, they say so. Voice rate
(−10 slow to 10 fast) and volume (0 to 100) are yours to set. The voice is the one Windows already
has (`System.Speech`): nothing is downloaded and nothing leaves the PC; on a computer without it, the
page says so. The choices are kept in `spoken-cues.json` in the app's folder.

## The delta to the ideal lap

The delta is the difference between your lap clock and the ideal lap's clock at the distance you
have reached. The ideal lap is the same one the Lines and Report pages show: the fastest of each
sector over the laps that may be compared, added up.

These rules decide whether the number appears. When one of them stops it, the note under the
delta says which — it never shows a number it cannot stand behind:

* There is a delta only while the recorder is writing and a lap is under way; otherwise the note
  says `not recording` or `no lap in progress`.
* The delta starts on **lap 2**. The first lap of a drive can be an out-lap, which begins wherever
  the car left the pits, so a delta against the ideal's start would be a big number that means
  nothing. The note says `the first lap of a drive can be an out lap`.
* On a layout whose finish is not its start (chapter 05) there is no delta on the road between them.
  The note says `from the finish to the start: the next lap has not begun`.
* If the drive has no ideal lap of its own yet — its only lap so far is the out-lap — the app uses
  the ideal lap of the most recent earlier drive of the same car and track. That ideal lap is kept for the whole drive, and the app's own
  `/api/second-screen` answer names the drive it came from under `ideal_from`.
* With nothing to compare against, the note says `no ideal lap to compare with yet`. If the ideal
  does not cover the whole track yet it says `the ideal lap does not cover the whole track yet`; if
  it is a sum the app would not print, it says `the ideal lap is not a number the app would print`.
  If the warm-up has not yet built the ideal lap for this track, it says `the ideal lap for this
  track has not been built yet — the start-up sweep builds it, and the delta appears here once it
  has`.
* When the app finds no ideal lap for a drive, it asks again when that drive gains a lap, not on a
  clock. So the page does not repeat the same question every two
  minutes on the lap after the out-lap.

If building the ideal lap took longer than a second and still found none, the note says how many
seconds it took, and that the page asks again after the next lap, at most every two minutes, while
the drive is recording.

## Keeping the screen on

A tablet left alone dims and then sleeps, and a dark screen is no use mid-lap. The live page has a
switch for it: **Keep the screen on**, at the bottom of **What to show**, on from the first load. The box called **the screen** is that switch's display: while the
switch is on, it always shows one line, so you can read what the page really has:

| the line | what it means |
|---|---|
| `screen held — wake lock` | the browser itself is holding the screen — the strongest hold there is |
| `screen held — video clip` | the page's tiny silent clip is playing with sound on; never shown on an iPad or iPhone |
| `tap the page once to keep the screen on` | nothing holds yet: touch the page once |
| `not held — open the https address (the pairing page has the certificate)` | the page is on a plain `http` address, where the browser cannot hold the screen at all |
| `not held — this browser refused the wake lock` | the address is right and the browser said no |

Two facts explain that table. The browser's wake lock is only offered to a secure page — an `https`
address, or `127.0.0.1` on this PC itself; on a plain `http` address the page falls back to its
silent clip. The clip starts muted and only counts once it plays with sound on, which needs one touch
of the page. And on an iPad or an iPhone the page never reports the clip as a hold — there, only
`screen held — wake lock` is real.

So the normal state on a device paired over `https` is `screen held — wake lock`. On a device still
on `http`, tap the page once and read the line again. If it says `not held — open the https address
(the pairing page has the certificate)`, make the certificate — that is the next section.

If a device still sleeps after all that, the last resort is outside the app: lengthen the device's
own screen timeout in its settings.

## https and the certificate

The strongest hold, `screen held — wake lock`, needs an `https` address. Sim Coach can serve one with
a certificate it makes on your PC, and both the pairing page and the console give you the command
while the second screen is still on `http`:

```
python -c "from core import second_screen; print(second_screen.make_certificate())"
```

Run it once, in the app's folder, with the Python the app itself uses — `.venv\Scripts\python.exe`
inside the app folder, if `python` on its own is not found. It does three things:

* it writes `.cache\second_screen\tls\cert.pem` and `.cache\second_screen\tls\key.pem` (and the
  small settings file `simcoach.cnf` beside them), for the names `simcoach.local`, `localhost`,
  `127.0.0.1` and this PC's own private-network addresses, valid for 825 days;
* it reads the certificate back and checks, among other things, that it is valid for at most 825
  days, has a SHA-2 signature, a key of at least 2048 bits and address names in it, and that Sim
  Coach itself can load it — and prints what it found;
* it needs `openssl` on the machine. If there is none, it makes nothing and says so; its message
  points to the `openssl` that Git for Windows installs.

Then **restart the app**. The certificate is looked for at start-up only, and with it in place every
address the app prints and draws as a QR code carries `https`. The console says which of the two this start is; with a
certificate it prints:

```
[Sim Coach]   https: a device trusts this PC's certificate once — on the pairing page, tap the profile (iPad/iPhone) or the .cer (Android), then open the same address again.
```

Each device must trust the certificate once, and the pairing page then shows the steps:

* **iPad / iPhone:** tap **the profile** (or **the .cer**) and allow the download. iPadOS says
  “Profile Downloaded”. Then Settings → General → VPN & Device Management → Sim Coach → Install, and
  then Settings → General → About → Certificate Trust Settings → Sim Coach → full trust.
* **Android:** tap **the .cer**, then Settings → Security → Encryption & credentials → Install a
  certificate → CA certificate, and pick the downloaded file. Chrome may offer to install it
  directly.

Then open the `https` address on the device. Once the certificate is trusted, the browser should show
no warning, and the live page can hold the screen with the browser's own wake lock; the **the
screen** box tells you which hold the device really has.

![The pairing page with a certificate in place.](../images/11-pairing-page.png)

*The pairing page with a certificate in place.*

## On the home screen (Android and iPhone)

The live page can be put on a phone's or tablet's home screen and opened like an app: one icon, the
page in a window of its own without the browser's address bar. Nothing is downloaded and no store
is involved — the phone loads the same page from this PC.

* **Android:** open the https address above in Chrome. With the certificate in place Chrome offers
  **Install app**; the ⋮ menu has **Add to Home screen** either way.
* **iPhone and iPad:** open the address in Safari, tap **Share → Add to Home Screen**.

The name and the icon come from a web app manifest (`/manifest.webmanifest`) and the three icons
(`/icon-192.png`, `/icon-512.png`, `/apple-touch-icon.png`) that the second screen serves beside the
live page, all behind the token like every other address. The icon is the app's own wheel mark. The
manifest's theme colour follows the app's three colour modes through `&theme=white`, `&theme=grey`
or `&theme=dark` on the address (dark, the live page's own palette, is what an address without one
gets).

**What https adds: the offline shell.** On an https listener the page also registers a service
worker (`/sw.js`). The page shell, the manifest, the icons and the wake clip are kept in the
browser's own storage on the device, so the page still opens when the PC is off or on another
network. The lap numbers are never kept — they come from the PC on every poll, and a cached number
would be a stale number shown as live. When the PC cannot be reached the page shows its empty
values (`—`), and the last numbers stay on screen if the page was already open; an address that was
never opened on the device answers with a plain sentence saying the PC is not reachable. On plain
http the shortcut still works from the manifest and the icon, and the offline copy waits for the
certificate.

**A new token.** **Forget all devices** replaces the token. The next load of the live page
registers the worker for the new token, and the worker deletes the old token's cached entries; the
old address answers 401, as it did before. An installed icon still carries the old address: open
the new address from the pairing page and add it to the home screen again (on Android Chrome a
visit to the new address can also update the installed app, because its manifest `id` stays
`/live`).

## A kiosk window on a second monitor

The simplest second screen is the monitor you already own. The footer's **Second screen** button
opens the live page in a window of its own on this PC, from `127.0.0.1`, 520 by 1024 pixels: Chrome
(or Edge, when Chrome is not installed) opens it as an app window, with no tabs and no address bar,
apart from the window the app is in. Drag it onto the second monitor; the monitor has to extend the
Windows desktop, not mirror it. If the window cannot be opened, the reason appears beside the button.

The pairing page does the same when it is open on this PC: a click on the address, on the **small
live page** link or on **Open a kiosk window** opens that window, not a tab. A second click, from
either place, brings the open window to the front and does not open another; if Windows does not
bring it forward, the page says so, and the window is on the taskbar as **Sim Coach · live**. On a
tablet or a phone the address is an ordinary link.

If you run two Sim Coach windows on one PC (chapter 3), their live pages carry the same title, and
the app knows its live window by that title. While one's live window is open, a click in the other
brings that window forward and opens none of its own. Close the open one first to get the other's.

The pairing page also names another way to open the same window: `msedge --app=<address>`. Use the
address the pairing page shows on this PC, the `127.0.0.1` one, and add `&hide=` and the boxes to
hide if that window should show only some of them.

## What a device can see, and what it cannot

The pairing page states the boundary itself, and the app keeps to it:

* it shows the numbers the live page draws — the lap, last, best, the delta to your ideal, the
  sector, speed, and whether the recorder is writing;
* for finished drives it shows the drive report, the tips, and the names of the newest drives;
* there is no address there that deletes a lap, imports a zip or ends a session;
* the home-screen files — the manifest, the three icons and the service worker `/sw.js` — are reads
  like the rest, behind the same token, and the worker never keeps the lap numbers;
* every address needs the token, and every peer outside your private network is refused.

A device that tries anything else is answered with a sentence, not silence:

| what the device did | what it is told |
|---|---|
| asked for an address that does not exist | `the second screen has no /nope. It serves the pairing page, /live, /report, /tips, /api/tips, /api/live/state, /api/second-screen, /wake.mp4, the home-screen manifest, its icons and /sw.js, and nothing else.` |
| sent anything but a read | `the second screen is read-only: POST is not a method it answers. Nothing here deletes, imports or ends a session.` |
| came from outside the private network | `the second screen answers private-network addresses only (this machine, 10/8, 172.16/12, 192.168/16, link-local), and 203.0.113.191 is not one of them` |
| used an old token, or none | `this address needs the token the app printed and showed as a QR code (the address ends in ?t=…). Open the app's own page, and open "second screen" in its footer: the code is there.` |

## If the tablet cannot reach it

Work through these in order. Each has its own answer, and the app prints the evidence.

1. **Is the tablet on the same network as this PC?** A guest Wi-Fi may keep devices apart.
2. **On the PC, open the second screen from the footer.** The pairing page's **small live page** link
   opens the same page on this PC, from `127.0.0.1`. If it opens
   there, the second screen is running and the problem is the network between the two.
3. **Does the app say this PC has no address a tablet can use?** Then the footer reads
   **second screen: no address a tablet can reach**, and it carries one sentence: what is wrong, and
   what to do.

   > This PC has no private-network address (203.0.113.191 is not one), so a tablet or phone cannot reach the second screen — join the Wi-Fi the tablet uses on this PC, then press “look again” (no restart is needed).

   Join that Wi-Fi, then press **look again**. No restart is needed. No QR code is drawn while there
   is no address a tablet could use, because a code pointing at this PC tells the tablet to open
   itself.
4. **Does the page say the token is not the app's any more?** The token was replaced by **forget all
   devices**, or `.cache` was cleared. Scan the code in the app's footer again.
5. **Does the tablet get the sentence about private-network addresses?** The request arrived from an
   address outside the private ranges (10/8, 172.16/12, 192.168/16, link-local) — for example
   through a router forwarding the port from the internet, or a VPN that hands out public
   addresses. The app refuses those on purpose.
6. **Does Windows' firewall let Sim Coach in on your private network?** The second screen listens for
   other devices, so the firewall must allow it there; private networks only is enough. Windows may
   ask about this the first time the second screen starts.
7. **Did the console say `second screen: not started (…)`?** The words in the brackets say why —
   usually every one of its twenty ports was taken by other programs. Close them and start the app
   again; the drive being recorded was never at risk.
