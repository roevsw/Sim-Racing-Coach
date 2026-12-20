# The second screen: a tablet, a phone, a kiosk window on the rig, and a SimHub DDU — built in v0.3.30

The driver's wish after the v0.3.28 check (item 3):
*"showing the page on a tablet, a phone, or a DDU / telemetry screen on the rig … propose ways, with
reasons … **Condition: it must not load the PC with more processes or slow it down.**"* The proposals
were written in the previous release, and after the v0.3.29 check the driver approved the
recommendation and asked for **all the ways built, the others kept documented**
(the notes on the v0.3.29 rig check, item 7):

- **A** — a read-only page on a tablet or phone, served by the app's own process: a second listener,
  GET routes only, a token minted at start, the address and a QR code shown in the app, private
  network only, and nothing that deletes, imports or ends a session reachable through it.
- **the small-screen live page** — one column, big type, no hover, polling `/api/live/state`; current
  lap, last, best, delta to the ideal, the sector being driven, a big recording light; every element
  individually hideable, the choice kept.
- **E1** — a second monitor or small screen on the rig showing that page in a kiosk window, with a
  one-click way to open it from the app.
- **C** — SimHub's own Dash Studio for a real DDU: no code, a how-to.

This document is now the **reference for what was built**, then the how-to for C, then the other
options kept on record, then **exactly what the rig must measure**. The full security check stays with
the driver at the end (their decision); §3 says what there is to check.

---

## 0. Bottom line

| | what it costs | what it shows |
| --- | --- | --- |
| **A. tablet / phone** | **0 new processes**, **1 new thread** (it sleeps in the selector until a packet arrives), a **684-byte** poll every 2 s | the small live page: lap, last, best, delta to the ideal, sector, recording light, and four more the driver can switch on |
| **the live page** | 9.7 kB once, then one 2 s poll; never a heavy tab | six big numbers in one column, readable from a tablet at arm's length |
| **E1. kiosk window on the rig** | no process that stays with the app: on the driver's click the app starts the browser once, with `--app=` (§6), and the window is the browser's (the same cost as the tab the driver already keeps open) | the same page, chromeless, on a second monitor |
| **C. SimHub DDU** | nothing at all for Sim Coach — SimHub already runs | SimHub's telemetry widgets (fuel, temps, delta), on a real DDU or the same tablet |

Measured on the development copy (Linux, one drive, a tablet-shaped poll), not on the rig — §8 is what the rig
must show instead: page **9 686 B**, poll **684 B** and **0.24 ms** of CPU (the route's own work,
without the socket, is **0.014 ms**), **+1 thread** and **0 processes**.

**What v0.3.31 changed, and where it is written down:** the address is told the truth about (§2.1 — no
QR for `127.0.0.1`, one sentence when there is no private address, "look again" and a page that looks by
itself); the token is kept on disk with **forget all devices** as a POST, this-computer-only control (§1);
and `/api/second-screen` carries the poll's own cost (§3).

**What v0.3.32 changed:** the page **stopped claiming to hold the screen** (§2.2). It printed *"held by a
muted looping video — plain http is enough"* while both of the rig's devices went dark, so that sentence is
gone: the page now shows only what it can prove (`navigator.wakeLock`'s sentinel) — **one line asking for the one
touch** that makes a clip count when it cannot, and (since v0.3.35) **one line naming the hold** while one works. And the secure context that
`navigator.wakeLock` needs can now be made: the listener serves **https** when there is a certificate,
`make_certificate` is the one command that writes it, and `GET /setup.crt` hands it to a device so it can be
trusted once (§2.3).

**What v0.3.34 changed: a certificate a device accepts, and a page that reports what really holds the
screen.** Three faults of v0.3.33, all three found on the rig on 2026-12-08:

* **the certificate was one iOS refuses.** It asked for **10 years**, and iOS refuses any TLS server
  certificate valid for more than **825 days** — including one from a root the driver installed themselves —
  as well as one without `extendedKeyUsage serverAuth`. §2.3 now follows Apple's own published rules, and
  the file is **read back** against them (`certificate_report`) instead of the command being trusted;
* **the trust step had nothing to act on.** `/setup.crt` served PEM and iPadOS *displayed* it: no profile
  prompt, no "Profile Downloaded", nothing under Settings → General → VPN & Device Management. The listener
  now serves the same certificate in the three forms the three devices want — **PEM** (`/setup.crt`),
  **DER** (`/setup.cer`) and an **Apple profile** (`/setup.mobileconfig`) — and the pairing page names each
  device's own steps;
* **the page hid its line on a tap.** `keepDraw` wrote nothing whenever the driver had touched the page,
  whether or not playback ever started, so a device that refused the clip looked exactly like one holding
  the screen. The `screen` row is now decided by the **mechanism** — a wake-lock sentinel held, the clip
  **playing unmuted**, or nothing — and the same answer rides the poll (`?hold=`), so
  `/api/second-screen` reports it under `hold` without asking the driver to look at a screen.

With a certificate **https is the second screen's normal way**: it is the scheme of every address the app
prints, of the QR code and of the kiosk window (the certificate carries `127.0.0.1` and `localhost` for
that), and the clip is only the **fallback** where there is no certificate.

**What v0.3.35 changed: the certificate is judged by the listener, and the page never stops asking.**

* **the app's own certificate was refused by Python on Windows.** The rig's `make_certificate` produced a
  file `openssl x509 -text` read happily and `ssl.SSLContext.load_cert_chain` refused
  (`[X509V3: INVALID_CERTIFICATE]`), so a fresh install had no https at all. The request is now made from
  a **configuration file of the app's own** (`-config`, written beside the certificate): `openssl req`
  otherwise reads the machine's `openssl.cnf`, and a machine whose `[req] x509_extensions` names its own
  extensions adds them to the certificate — measured here, a `nameConstraints` and a Netscape comment
  beside the four the app asks for, and a name constraint can make a device refuse the certificate. The
  file is then judged by **the call the listener makes**, `load_cert_chain`, and `answer["ok"]` is false
  with the platform's own words in `load_error` if Python will not take it. **This machine is Linux**: the
  Windows rejection itself is not reproduced here, and the rig's next run is the evidence for it;
* **a lost wake lock is asked for again** — on the sentinel's own `release`, on `visibilitychange` back to
  visible, and on the poll's tick. The rig's iPad lost its lock about 20 s in and the page never asked;
* **a clip is never a hold on iPadOS/iPhoneOS** — the rig's iPad reported `clip` for five minutes while it
  slept, and the page now tells an iPad (five touch points, a "Macintosh" agent) from a Mac (none);
* **the listener answers with the newest report** — a report now carries a sequence number, because two
  reports inside one Windows timer tick (15.625 ms) have the same `time.monotonic()` and the listener had
  answered the rig with an older device's `wake lock` where the newer said `clip`;
* **the `screen` row says what holds it** — `screen held — wake lock` / `screen held — video clip`, one
  line, always (RIG-STEPS step 5 asks for exactly that).

## 1. What A is, and how it is built

`core/second_screen.py` opens a second TCP port **in the app's own process** and answers a route table
written out by hand:

```
GET  /                    the pairing page: the address, the QR code, the kiosk button, and what is exposed
GET  /pair                the same page, and it re-reads the address on every load
GET  /live                the small-screen live page               (core/live_page.py)
GET  /report              a finished drive's report               (core/phone_report.py, 0.4.3)
GET  /tips, /api/tips     a finished drive's tips, as a page and as JSON (core/tips_page.py, 0.4.4)
GET  /manifest.webmanifest, /sw.js, /icon-192.png, /icon-512.png, /apple-touch-icon.png
                          the home-screen files                   (core/phone_app.py, 0.4.4)
GET  /api/live/state      the poll: the live numbers, trimmed      (never the heavy tabs)
                          and `?hold=` — what the page says holds its screen (v0.3.34)
GET  /api/second-screen   the address, the port, the poll's own cost (v0.3.31) and `hold` (v0.3.34)
GET  /wake.mp4            the 2 292-byte clip "Keep the screen on" plays (v0.3.31, audio added v0.3.33)
GET  /setup.crt           the certificate as PEM, for `openssl` and Android's file picker (v0.3.32)
GET  /setup.cer           the same certificate as DER: the install prompt, and iPadOS's `.cer` (v0.3.34)
GET  /setup.mobileconfig  an Apple profile that installs it as a root (v0.3.34)
POST /forget              mints a new token: POST, this computer only, the token required (v0.3.31)
POST /window              opens the live page in a window of its own on this PC: POST, this computer
                          only, the token required (2026-12-15, §6)
```

Everything else is a **404 with a sentence**. Any method other than GET or HEAD is a **405 with a
sentence** — `POST /api/session/end`, `/api/sessions/{id}/delete`, `/api/sessions/import` and
`/api/sessions/{id}/laps/delete` are addresses of the app's own window (`core.serve.app`), and this
listener never sees that app object. `tests/test_second_screen.py` reads the app's POST routes out of
`core.serve.app` and offers each one to the listener: every one is refused, and none of them is in the
listener's own table.

**Why not a second `uvicorn` server in the same loop, or the app mounted on another address?** A second
`uvicorn.Server` in the same event loop installs its own SIGINT/SIGTERM handlers
(`Server.capture_signals`), so Ctrl+C would stop the display and leave the recorder running — the wrong
half. Mounting the app's router on a second bind publishes the write routes, which is exactly what the
driver asked not to happen. So the listener is `asyncio.start_server` with a dict of GET routes, in its
own thread, with its own loop: a slow route stalls the display and nothing else.

**The token, kept on disk (v0.3.31, the driver's item 2c).** 24 URL-safe characters from
`secrets.token_urlsafe(18)`, compared with `secrets.compare_digest` on every route including the pairing
page. Without it, `/live` and `/api/live/state` answer **401** with a sentence saying where the token is,
before the route is even looked up — an unauthenticated address cannot learn which addresses exist.

In v0.3.30 it was minted at every start, so the rig's tablet had to scan the code again after every PC
restart. It is now kept in **`.cache/second_screen/token`** beside the warm claims and the ideal records
of the same install, written atomically (a sibling and `os.replace`, so a kill test cannot leave half a
token) with mode **0600** where the platform has file modes. Two consequences, both deliberate:

* **A paired device survives a restart.** The address on the tablet keeps working, and so does a kiosk
  window's shortcut.
* **There is a way to stop trusting a device.** Paired devices are forgotten by the **forget all
  devices** button on the pairing page (opened on the PC): it mints a new token, writes it, and says so
  on the page that comes back. It is `POST /forget` — **POST**, because a GET could be sent by a link, a
  bookmark or an `<img>` and would then lock the driver out by accident; **loopback only**, because the
  control belongs to the machine the token belongs to (a tablet gets 403 and a sentence, and a forgotten
  device must not be able to un-forget itself); and it needs the current token like every other route.

**Why keeping the token is safe for a read-only, private-peers-only listener.** The token was never what
keeps the internet out — the peer rule is: the rig's `python.exe` is Allow on the **Public** firewall
profile, and `203.0.113.191` still answered **403**. The token's job is to stop *another device on the
home network* reading the telemetry, and that job is unchanged. What persistence costs: a token that
leaks off the LAN stays valid across restarts until the button is pressed, where before it died with the
process. The file is in the driver's own `.cache` with the rest of the app's state, so a person who can
read it can already read `sessions/`. If the driver would rather have a token that dies with the
process, `start_in_process(persist_token=False)` is the whole change — and then paired devices need the
code again after every start, which is the v0.3.30 behaviour the driver asked to be rid of.

**Private peers only.** The peer check is `ipaddress`, not a string prefix: loopback, 10/8, 172.16/12,
192.168/16, link-local (169.254/16, fe80::/10) and IPv6 unique-local (fc00::/7) are answered; everything
else — a public address, a documentation range, a multicast one, a host name, an empty peer — gets a
**403** naming the address and the rule. It is checked *before* the token, so a stranger's guess never
reaches the compare. `192.168.1.5.evil.example` is not an address and is refused like any other.

**The address and the QR.** `main()` prints the address a tablet can use, and the app's page footer
carries two controls: **"Second screen"** (one click → an app window with the live page, E1, §6) and
**"second screen <address>"**, a `<details>` that opens to the **QR code itself** — drawn as one SVG
`<path>`, no dependency, no font, no image, and drawn once per **address** (3.8 ms) rather than on every
page, so a machine that changes network cannot keep showing the symbol of an address it has left. The
same symbol is on the pairing page, bigger and with the list of what it exposes. So the driver never types
an IP: the code is in the app's own window, or one click away.

**And when there is no address at all, it says so** — see §2.1. That was the rig's v0.3.30 finding: the
footer and the QR said `http://127.0.0.1:8787/live?t=…` on a PC whose only address was public, and the
driver scanned it and typed it on the tablet and nothing happened. There is **no QR for `127.0.0.1` any
more**, anywhere in the app: a symbol is an instruction to scan, and on a tablet the loopback address is
the tablet itself. `127.0.0.1` appears only as the target of the two controls that run *on this PC* (the
kiosk button and the pairing page link).

## 2. Using it

1. Start the app as usual (`start.bat`). The console prints, after the source line:

   ```
   [Sim Coach] second screen: http://192.168.1.50:8787/live?t=…
   [Sim Coach]   read-only; on the private network only, and the token above is the key. The page's
                 footer shows the same address as a QR code, and the token is kept on disk so a paired
                 tablet survives a restart.
   ```

   On a PC with **no private address** the same two lines become the sentence instead, and no address
   that a tablet cannot use is ever printed (§2.1):

   ```
   [Sim Coach] second screen: This PC has no private-network address (203.0.113.191 is not one), so a
                 tablet or phone cannot reach the second screen — join the Wi-Fi the tablet uses on this
                 PC, then press "look again" (no restart is needed).
   [Sim Coach]   this PC can still open it: http://127.0.0.1:8787/live?t=…
   ```

   The port is the app's own + 20: `8765` → **8787**, a replay's `8766` → **8788**, so two instances
   never fight over it. If it is taken, the listener scans twenty more; if none binds, the app says so
   and runs without it (a display is never worth losing the recording).
2. On the laptop, open **"second screen 192.168.…"** in the page footer: the QR code is there. Scan it
   with the tablet, or type the address from the pairing page the link below it opens.
3. On the tablet: the page asks for nothing, shows six numbers, starts polling, and holds the screen
   **if it can prove it is holding it** (the `screen` row always shows one line: `screen held — wake
   lock` while a sentinel is held, `screen held — video clip` where a clip counts, and otherwise what is
   missing; §2.2 for why, §2.3 for the certificate that gives the real hold).
   **"What to show"** at the bottom of the page is the element list and the keep-awake switch.
4. `--no-second-screen` starts the app without a listener (a measurement run, or a machine where the
   firewall cannot be opened).
5. A paired device **keeps working after a restart** (§1); **forget all devices** on the pairing page is
   how it stops working.

**Trouble.** If the tablet cannot reach the address: (a) is the tablet on the same Wi-Fi, and is that
Wi-Fi *not* a guest network (guest networks isolate devices)? (b) has Windows' firewall allowed the
port **on the private network**? `http://127.0.0.1:8787/live?t=…` on the laptop proves the listener is up
and the problem is the network, exactly as SimHub's own troubleshooting page puts it. (c) a VPN or a
second subnet between Wi-Fi and Ethernet will do it too. The listener refuses anything that is not a
private address, so a router that forwards the port from outside fails closed with the sentence.

## 2.1 The address on a PC that has no private one (the rig, 2026-12-07)

**What the rig did.** Ethernet was **203.0.113.191 — a public address**, network profile **Public**, with
no home router in between; Windows Firewall had `python.exe` inbound Allow on Public, and the listener
answered that public address with a **403**, which is the peer rule doing its job. The app had nothing to
say about any of it: the footer and the QR said `http://127.0.0.1:8787/live?t=…`, the driver scanned it
and typed it on the tablet, and nothing worked. It worked only once the driver **joined the PC to the home Wi-Fi
as well** (192.168.1.155) — and, because v0.3.30 looked the address up once and drew the QR once, the driver had
to **restart both windows** for the footer to change.

**What the app does now, in the same order the driver hit it.**

1. **No QR for an address a tablet cannot use.** `tablet_address()` is empty when the machine has no
   RFC1918/ULA address, and then `qr_markup()` returns nothing at all — in the footer *and* on the pairing
   page. `169.254.x` (what Windows gives an adapter with no DHCP) does not count either.
2. **One sentence in the footer**, the same one on the pairing page and in the console:
   > This PC has no private-network address (203.0.113.191 is not one), so a tablet or phone cannot reach
   > the second screen — join the Wi-Fi the tablet uses on this PC, then press "look again" (no restart is
   > needed).
   What is wrong (no private address, and which address is not one), and what to do (join the Wi-Fi, then
   look again).
3. **"Look again", and it looks by itself.** The footer's link opens `/pair`, which re-reads the machine's
   addresses on **every load**; while the pairing page is open its script asks
   `/api/second-screen?fresh=1` every **10 s** and reloads only when the list actually changed. Joining the
   Wi-Fi is therefore enough — **no restart**, which is the difference between this release and the last one.
   The footer's own text is re-read on every page load (cached for at most `ADDRESS_TTL_S` = 30 s), so
   reloading an app page is the other half.
4. **The console says it too**, instead of printing a loopback URL as if a tablet could open it.

**The driver's workaround, written down** (the driver had to do it by hand on the rig, so it belongs here): on the
PC, **join the same Wi-Fi the tablet is on** — Windows' network flyout → the home network → Connect, and
answer **Yes** to "make this PC discoverable" so the profile is **Private**, not Public. Then check
`ipconfig` shows a `192.168.x.x` (or `10.x`) address on that adapter, and press **look again** in the app's
footer: the address and the QR appear there without restarting the app. If it still shows the public
address, the Wi-Fi adapter is not being used for the route — "Network & internet → Advanced network
settings → Adapter options" is where Windows' metric order is, and a cable with a public address can
outrank the Wi-Fi. Disconnecting the cable is the quick test.

## 2.2 Keep the screen on (the rig's sleeping tablet and phone, item 2b)

**What the rig did.** The tablet and the phone slept after a few minutes, so the page could not be watched
through a drive — *"the app is being seen as a normal webpage"*. There was no keep-awake of any kind, and
the obvious API does not help on this LAN: **`navigator.wakeLock` needs a secure context**, and
`http://192.168.1.155:8787` is not one. Safari and Chrome both hide it there, so a page that only asked for
it would hold nothing on the rig, and v0.3.31's answer — a muted looping video, announced as *"kept on"* —
was a claim the page could not keep.

**The three ways, with what each costs.**

| way | works on plain `http`? | what it costs | verdict |
| --- | --- | --- | --- |
| **NoSleep: a looping, inline `<video>` with an audio track** | **yes** — no secure context needed, on Android and iOS | 2 292 bytes fetched once per page load (`/wake.mp4`, cacheable), one `<video>` element in the DOM, **unmuted after the first touch** (its AAC track is silence — a muted, audio-less clip is what failed on both of the rig's devices), and the page must keep it *playing*: a `pause()`, a hidden element or a backgrounded tab loses the hold, which is why the page re-plays it on `pause`/`ended`/`stalled` and on a watchdog | **built (v0.3.33)** |
| an installable **PWA** | **no** — a service worker and installability both need a secure context, so on `http://192.168.x.x` it is the same wall as `wakeLock` | a manifest, icons and a service worker, for nothing on this LAN | not used |
| a **local HTTPS certificate** | it *creates* the secure context instead of avoiding it | a self-signed certificate `make_certificate` writes (§2.3) — 825 days, `CA:TRUE`, `serverAuth`, SAN with this PC's address — each device installing it **once** (`/setup.mobileconfig` on iPad/iPhone, `/setup.cer` on Android, and the one trust switch iOS keeps for a hand-installed root), `https` in every address, QR and kiosk window, TLS in the listener's own socket, and a warning page only on a device that has not trusted it yet | **built in v0.3.32, rebuilt in v0.3.34** — the only one of the three that gives the real `wakeLock`, and a PWA later |

**How it behaves (v0.3.35: one line, always).** "Keep the screen on" is a
switch in **"What to show"**, **on by default**, remembered in the browser under `simcoach.live.keep`. The
`screen` row always shows **one line** — what holds the screen, or what is missing — and the row is hidden
only when the switch is off (v0.3.32–v0.3.34 hid it while a hold worked, and RIG-STEPS step 5 asks the
driver to read "wake lock" off the tablet, which a hidden row cannot show):

| what the page shows | when |
| --- | --- |
| `screen held — wake lock` | a `navigator.wakeLock` sentinel is held — a fact about the screen itself |
| `screen held — video clip` | the clip is **playing unmuted** (a `play()` has resolved, and the element is not muted, not paused, not ended), the state a platform counts — **never on an iPad or iPhone**: the rig's iPad reported exactly this for five minutes while it slept (v0.3.35) |
| `tap the page once to keep the screen on` | nothing holds yet and the driver has not touched the page: a browser only autoplays media muted, so the one touch is what makes the clip count |
| `not held — open the https address (the pairing page has the certificate)` | a touch has happened and the clip still is not playing, on a page that is **not** a secure context: the wake lock cannot exist there at all, and §2.3 is the way out |
| `not held — this browser refused the wake lock` | the same, on an **https** page: the context is right and the browser said no |
| nothing, and the switch reads off | the driver turned the hold off |

**The tap was v0.3.33's fault, in the rig's own words** (2026-12-08): *"the page hides the warning after one
tap whether or not playback started"*. A tap is a gesture; a hold is media playing, or a sentinel. So the
page's answer is computed from `holder`/`wakeSentinel`/the video element's own `muted`/`paused`/`ended`, and
that answer is also what it sends to the listener (`holdState()` → `?hold=`), so the rig reads it from
`/api/second-screen` instead of asking the driver to describe a screen (§8 item 9).

**v0.3.33 (the rig's B6b): the clip was the fault, and it is fixed.** The driver's words: *"this is a bad
design … timeout is stupid non working waste of time"* — and the driver is right that the answer was in the page,
not in their device. The cause was read out of **NoSleep.js's own source** (v0.12.0, 2026-12-08), not its
README: its fallback clip **carries an audio track** (`mp4a`/`soun` in its mp4, `A_VORBIS` in its webm), it
plays **unmuted**, and its README requires the call **inside a user gesture**. Ours was a 1 619-byte clip
with **no audio track** (`ffprobe`: one h264 stream, 16×16, 1 fps), played muted, started with no gesture —
three reasons for a platform not to see playback, and the rig's phone and iPad behaved exactly so: *"the
page is not registered as a video"*. The clip now carries a **silent AAC track** (2 292 B), the first touch
unmutes it (the track is silence), the page re-plays it after `pause`/`ended`/`stalled` and on a watchdog
that rides the poll's own tick, and the mechanism sentence is gone with no device setting in its place. No
sentence describes a mechanism; no sentence claims a hold the page cannot prove. The page never uses
`alert`/`confirm`/`prompt` and adds no request per poll. The re-arm is `visibilitychange` —
a backgrounded tab, the screen going off and the app being switched away all release the lock, and a screen
that has gone dark sends no touch — with `pointerdown`/`touchstart` kept for a browser that wants a gesture
to stand behind the first `request()`.

**The device settings, which the page never asks for and which are only the last resort** (a browser that
refuses both the wake lock and playback; the app's job is to hold the screen, not the driver's):

* **iPad / iPhone:** Settings → **Display & Brightness** → **Auto-Lock** → **Never** (or 5 minutes, the
  longest fixed choice) while the page is on screen. Guided Access (Settings → Accessibility → Guided
  Access) keeps the page in front as well.
* **Android tablet / phone:** Settings → **Display** → **Screen timeout** → the longest, and turn on
  **Stay awake while charging** (Developer options on some devices) when the tablet lives on a charger
  beside the rig.
* Both: turn **off** battery saver and any "adaptive battery" for the browser, and keep the page in the
  **foreground** — a tab in the background is a tab both platforms are allowed to sleep.

## 2.3 The certificate: the one command, and what changes when there is one

`navigator.wakeLock` needs a **secure context**, and `http://192.168.1.155:8787` is not one. v0.3.32 makes
the context instead of working around it: with a certificate in place the listener serves **https on the
same port**, every address it prints carries the scheme, and the live page's `screen` row goes away because
the lock is really held.

**Making it — once per PC, from the folder Sim Coach was installed into, with no arguments:**

```
python -c "from core import second_screen; print(second_screen.make_certificate())"
```

That one command is also printed in the console at every start while the listener is on http, so nobody has
to find this page first. With no argument it reads **this PC's own addresses** (the ones the pairing page
prints) and puts them in the certificate; a list can be passed instead if the machine has several.

* it writes `.cache\second_screen\tls\cert.pem` and `key.pem` — a **self-signed** certificate, and every
  line of it is a rule a device enforces:
  * **825 days** — iOS refuses a TLS server certificate valid for longer, **including one from a root the
    driver installed themselves** (Apple: *"TLS server certificates must have a validity period of 825 days or
    fewer"*, and *"connections to TLS servers violating these new requirements will fail"*). v0.3.33 asked
    for 3650, and that is the certificate the iPad would not trust. Asking for more is **clamped** to 825 and
    the answer says `clamped: true`;
  * **`basicConstraints critical, CA:TRUE`** — a device only installs a certificate as a root if it says it
    is one, and Android's "install a CA certificate" refuses one that does not;
  * **`keyUsage critical, digitalSignature, keyEncipherment, keyCertSign`** and **`extendedKeyUsage
    serverAuth`** — Apple requires the serverAuth OID on any certificate issued after 2019-07-01;
  * **subject alternative names** `simcoach.local`, `localhost`, `127.0.0.1` and **this PC's addresses** —
    Apple does not trust a CommonName, and a device checks the address the driver actually opened. The two
    loopback names are what lets the **kiosk window on this PC** stay on https with no warning;
  * **sha256** and an RSA key of 2048 bits;
* the answer carries `report` — the certificate **read back** with `ssl`'s decoder and `openssl x509 -text`
  and checked against those rules (`ok`, `problems`, `days`, `names`, `signature`, `ca`, `server_auth`,
  `key_usage`). A certificate the command would not accept is a failure, not a file;
* it needs **`openssl` on `PATH`** (Git for Windows ships one; Windows 11 itself does not). Without it the
  command says so in one sentence and changes nothing: the listener stays on plain http and the clip is the
  fallback;
* **nothing in the app calls it.** It is not on any page's path, it runs when you ask, and it runs `openssl`
  with `CREATE_NO_WINDOW` — so running it while AMS2 is up cannot put a console window in front of the game;
* **restart the app.** The certificate is looked for at start-up only (`cert.pem` and `key.pem`, both or
  neither), and a test never picks up one it did not ask for. Every address the app then prints, and the QR
  code, carry **https**; with no certificate they carry http and the clip is the fallback.

**Trusting it once per device — the pairing page has the link for each device.** The three forms are the
same certificate:

| route | what it is | which device wants it |
| --- | --- | --- |
| `GET /setup.mobileconfig` | an Apple configuration profile with a `com.apple.security.root` payload | **iPad / iPhone** |
| `GET /setup.cer` | the certificate as DER, `application/x-x509-ca-cert` | **iPad / iPhone** (the same install, as a plain certificate) and **Android** |
| `GET /setup.crt` | the certificate as PEM | `openssl`, Android's file picker, this PC |

* **iPad / iPhone:** open the **https** address, tap **the profile** on the pairing page (or let the address
  bar open `/setup.mobileconfig`), and allow the download. iPadOS answers **"Profile Downloaded"** — that
  is the signal v0.3.33 never produced, because PEM is *shown* and not installed. Then **Settings → General
  → VPN & Device Management → Sim Coach → Install**, and then **Settings → General → About → Certificate
  Trust Settings → Sim Coach → full trust**. A root installed by hand is never trusted for TLS until that
  last switch is on; the two steps are Apple's, and the first one is the only way to get the second.
* **Android:** tap **the .cer** on the pairing page (or open `/setup.cer`), then **Settings → Security →
  Encryption & credentials → Install a certificate → CA certificate**, and pick the downloaded file.
  Android 11+ hides this one level deeper: **Settings → Security → More security settings → Encryption &
  credentials → Install a certificate**. Chrome may offer to install it directly from the download. The
  certificate goes into the **user** store, which is the store a browser reads — an app that insists on the
  system store is not this page.
* Then open the **https** address the app prints, or re-scan the QR: the code carries the scheme too. There
  is no warning page after this, which is the difference between a secure context that works and one that
  only works after being walked past.

**What to expect after that.** `GET /api/second-screen` reads `secure_context: true`, and its `hold` object
says what the device's page last reported (`wake lock`, `clip`, `""` or `null` before the first poll).
The live page's `screen` row is **hidden** while a hold is proven, and shows one line naming what is missing
when it is not. A device that has not trusted the certificate yet still gets the warning page, and — as the
rig measured on 2026-12-08 — the page past that warning is a secure context, so `wakeLock` can work there
too; trusting the certificate is what removes the warning, not what enables the lock. Nothing here is
claimed for a device the development copy does not have: **step 9 of §8 is the measurement, and it is the rig's.**

## 3. What is exposed, and what is not

**Exposed** (the poll's own keys, which is all the listener ever reads): whether the recorder is writing,
connected, paused, in the pit; the current session's folder name; the recorder's message and error; the
game, track, layout, car and class; the current lap's number, clock, distance and sector; the last lap
and the best lap of the drive; the ideal lap's time, sector count and whether it is complete/trusted;
the delta and a note saying why there is none; speed; the condition label; the element list and the poll
interval.

The poll also carries its own cost (v0.3.31, item 2d): `poll_last_s`, `poll_total_s`, `poll_max_s`,
`polls`, `poll_bytes_last`, `poll_bytes_total`, with `poll_note` saying in one line that these are the
listener's own wall clock — from the end of the request head to the answer being built — and not the
tablet's round trip.

**Two pages about finished drives** (0.4.4): `/report` and `/tips` (`/api/tips` as JSON). They show a drive's
car, track, date, laps, ideal lap, costliest corners, the best lap's speed, throttle and brake, and its tips,
and they list the newest finished drives by name. The report is built in a process of its own
(`core.phone_report_worker`) and kept in `.cache/phone-report/`. The home-screen files (`/manifest.webmanifest`,
`/sw.js`, three icons) carry no drive data.

**Not exposed**, by construction: the laps' rows, the map's outline, any file path, the warm-up's state — and **nothing writable**, with one deliberate
exception. There is no address here that deletes a lap, imports a zip, ends a session or changes a
setting. The token is in the address on purpose (a QR code has to carry it); anyone on the private
network who has the pairing page has it, and that is the trust boundary — the driver's final
security check is about the home network, not about this route table.

**The two exceptions are `POST /forget` and `POST /window`.** `/forget` (§1) replaces the token and
answers with the pairing page. `/window` (§6, 2026-12-15) opens the listener's own `127.0.0.1` live page
in a window of its own on this PC, or brings that window forward. Neither can do anything else; each
answers only this computer, needs the token, and is a POST. The test that walks every POST route of
`core.serve.app` still passes unchanged, and a test for each asserts its shape: GET/HEAD/PUT/DELETE →
405 with `Allow: POST`, a tablet's POST → 403, a wrong token → 401.

## 4. The small live page

One column, `clamp()` type, `tabular-nums`, **no `:hover` rule anywhere** (a touch screen reports a tap
as a hover, and a value that only appears under the pointer cannot be read while driving), one request
per poll and never a heavy tab.

| element | what it says | default |
| --- | --- | --- |
| `light` | a big lamp and "recording" / "connected, not recording" / "not recording" | on |
| `lap` | "lap 4 · 1:32.500" and the distance into the lap | on |
| `delta` | the delta to the ideal, green when ahead, red when behind, and the note when there is none | on |
| `sector` | "sector 37 of 127" and its two edges in km | on |
| `last` | the last timed lap of this drive | on |
| `best` | the best timed lap of this drive so far | on |
| `ideal` | the ideal lap's time and sector count | off |
| `speed` | km/h | off |
| `where` | game · track · car | off |
| `state` | connected / paused / error, and the recorder's own message | off |
| `screen` | whether the page can hold the screen: **hidden** while a wake lock is held, one line naming the device setting when it cannot (v0.3.32) | **on** |

**"Offer many elements, and let the driver hide what they do not want"** (their standing rule): each one
is a `<section>` with a checkbox in **"What to show"**, the set of hidden keys is kept in the browser's
`localStorage` under `simcoach.live.hidden` — one key for every screen the driver opens, so hiding "speed" on
the tablet hides it on the DDU too. An address may carry `?hide=speed,where` to pin a set for that one
window (the kiosk window then does not follow the laptop's choice, and never writes back).

**The one control that is not an element is "Keep the screen on"** (§2.2). It lives in the same
"What to show" panel, on by default, remembered under `simcoach.live.keep`; the `screen` element is its
*display*, so hiding the line never stops the hold and turning the hold off never hides the line.

## 5. The delta to the ideal, and when it is not shown

The reference is the same ideal lap the Lines and Report pages quote (`ideal_overlay.ideal_lap` →
`analysis.theory`): its own 200 m sectors, in order, with their times. The delta is the driver's lap
clock minus the ideal's clock **at the same distance**, interpolated between the sector edges — so it is
a **sector-scale** number (the page says "sector n of N" beside it) and not a per-metre one.

- It is drawn from **lap 2**: the first lap of a drive can be an out lap, which starts wherever the car
  left the pits, and a delta against the ideal's start would be a big number that means nothing.
- It is not drawn while the ideal lap is incomplete (a sector never measured) or untrusted (a sum the app
  would not print) — the note says which.
- **The load promise, in two numbers.** A build is never asked for on a poll — only when a lap
  finishes — and it is asked for **only once the track's ideal already exists**: `pool_is_warm` reads
  `analysis/theory`'s own stored record and opens the gate when it holds another drive of the same car,
  track and layout. The start-up sweep builds that record, so the display waits for it instead of
  building it. Measured here: the **cold** build of a track nobody has built is **85.6 s** on the
  37-drive rig-shaped pool (`.scratch/j4/rigpool/sessions`) and **7.3 s** on the eight-drive
  a pool of eight converted drives; a build once the record exists is **0.09–0.15 s**. The rig measured
  23.2 s inside a Lines page. The gate is what keeps the 85.6 s off the recording process.
- **What is still possible, and is measured.** The first build for a drive the record has never seen
  pays for *that drive's* laps: 0.3 s per 25 km lap on the rig, and **7.5 s** measured here in the worst
  case (a drive from a pool the record had never read, re-chaining 38 drives). So every build is
  **timed**: one over `IDEAL_BUDGET_S` (1.0 s) is used, but the next one is put on a two-minute clock,
  and the page says why ("the ideal lap took 7.5 s to build on this machine, so this page asks again at
  most every two minutes"). The worst case is therefore one slow build per drive, then one per two
  minutes, and the pool the driver actually has — warm from the sweep — answers in 0.1 s.

Checked against real laps in a pool of eight converted drives: the 11:34 Nordschleife drive, best lap
452.860 s, ideal 440.732 s — at 6.35 km **+4.030 s**, at 12.69 km **+6.843 s**, at 19.04 km **+9.565 s**,
and at the end **+12.150 s** (the lap clock minus the ideal's own total is 12.128 s; the 0.022 s is the
last sector's edge, 25 388 m against the declared length). That is the arithmetic of a real drive, not a
synthetic one.

## 6. E1 — a kiosk window on the rig's second monitor

**From the app:** the page footer's **"Second screen"** button posts to `/api/second-screen/open`, and
the app starts Chrome (or Edge, when Chrome is not installed) with
`--app=<live address> --window-size=520,1024` — an **app window**: a window of its own, apart from the
app's, with no tab strip and no address bar, sized for a phone, which can be moved to any monitor. It is
the driver's own browser and profile, so a certificate already trusted there stays trusted. A live window
that is already open is brought to the front instead of a second one opening, and a new one is given its
size when it appears: a browser that is already running ignored `--window-size` (measured on the rig:
1705 × 1372) and did not remember a size set from outside. "In front" is asked of Windows afterwards
(`GetForegroundWindow`); when Windows did not bring the window forward, the control says so and names the
taskbar. The app knows its live window by its title, `Sim Coach · live` with no browser name after it, so
it cannot tell which listener a window belongs to: with two apps on one PC (the native window and the
SimHub one), a click in one while the other's live window is open brings that window forward. The route is a POST, so only the app's own
page on this PC can ask (`request_refusal`), and it opens this run's own `127.0.0.1` live address, never
an address the request names. When it cannot — the second screen is not running, or neither browser is
installed — the reason is said beside the button and nothing opens in its place.

**From the pairing page, on this PC:** a click on an address, on the **small live page** link or on
**Open a kiosk window** opens the same app window. This is the way the rig's driver opened the second
screen — the footer's fold-out, the pairing page, the address — and the address was a plain link, so the
live page became one more tab of the browser window the app is in. For a loopback peer the page marks
those links and its script posts to the listener's `/window` instead: the second of the listener's two
routes that are not a read (§3), with the same three locks as `/forget` — a POST, from this machine, with the
token — and it can only start this PC's browser on the listener's own `127.0.0.1` live address. A refusal
is said on the page, and nothing opens in its place.

**From the pairing page, on a tablet or a phone:** the addresses are plain links, which is right there.
The **Open a kiosk window** button opens
`window.open(<live address>, '_blank', 'popup,width=520,height=1024')`; the target is `'_blank'` and not
a name, because a named target is reused wherever the browser finds that name.

**A truly chromeless kiosk** (Edge's app mode — no address bar, no tabs):

```
msedge --app="http://127.0.0.1:8787/live?t=<the token>&hide=speed,where"
```

`--app=` opens a window with no browser chrome; `127.0.0.1` is used because the kiosk is on the same
machine, and the listener answers loopback like any other private address. A shortcut with that command
(e.g. on the taskbar) makes it permanent. If Edge asks whether to allow the port, allow it on the
**private** network only. The `?hide=` pin keeps a kiosk window to the elements that screen is for.

**Second monitor:** Windows `Win+P` → *Extend*, drag the window over, `F11` or the app window's
maximise. Nothing in the app needs to know the monitor exists.

## 7. C — SimHub's own Dash Studio for a real DDU (no code)

SimHub already runs on this rig for AMS2, and it can serve **its own** dashboards to a tablet, a phone, a
remote browser or a DDU. It costs Sim Coach nothing at all: no process, no thread, no memory, no port.

**The how-to:**

1. In SimHub, open **Dash Studio** → the **mobile access helper** (the wiki's "instructions available in
   dash studio"), or **Settings** for the web port. The **web server is on by default** and listens on
   **8888** (8889 is also opened).
2. On the PC, open `http://127.0.0.1:8888` — the dash list appears if the server is running. That is the
   same check that separates "SimHub is not serving" from "the network is in the way".
3. Allow the port in Windows' firewall on the **private** network (SimHub opens this at install; other
   firewalls and antivirus suites have their own rules).
4. On the tablet or phone, open `http://<PC address>:8888` in **Chrome (Android) or Safari (iOS)** — not
   `https`, not a guest Wi-Fi, no VPN, no Wi-Fi repeater. Pick a dashboard; it runs full screen with no
   app installed.
5. For a **real DDU** (GRID DDU5, Ascher, …): plug it in, let SimHub create the device profile, and choose
   the dashboard for it under **My devices → Main dashboard**. DDU firmware and profiles come from the
   device maker; SimHub is the tool that knows those devices.
6. A weak tablet: Dash Studio's **data update control** slows the data it sends to what the device really
   renders (the wiki's own answer to a lagging dashboard).

**What C does not do:** it cannot show Sim Coach's page or the ideal line. It shows SimHub's telemetry.
A is for *the page*, C is for *a DDU*, and they sit beside each other on the same tablet if the driver
wants both.

## 8. What the rig must measure (the driver's §6, unchanged and now with a built A)

All of it in PowerShell on the rig, with the app running and AMS2 in a session. The process id is the
Python that owns the port:

```powershell
$sc = (Get-NetTCPConnection -LocalPort 8787 -State Listen).OwningProcess
$sc = (Get-NetTCPConnection -LocalPort 8765 -State Listen).OwningProcess   # the app's own, for the pair
Get-Process -Id $sc | Select-Object Id, ProcessName,
    @{n='WorkingSetMB';e={[math]::Round($_.WorkingSet64/1MB,1)}},
    @{n='Threads';e={$_.Threads.Count}}, @{n='Handles';e={$_.HandleCount}}
```

1. **Before and after a tablet connects.** Run that three times: (a) app just started, **no tablet**;
   (b) tablet on the live page for 60 s; (c) tablet closed. What must hold: **Threads goes up by at most
   1** against an app built without the second screen (start once with `--no-second-screen` to get the
   baseline), **WorkingSet moves by less than a few MB**, and **the tablet connecting adds no thread**.
   That last number is the one the condition is about: the listener's one thread exists before any
   device does.
2. **Per-poll CPU.** Sample the process's total CPU over a minute with the tablet polling:

   ```powershell
   $a = (Get-Process -Id $sc).TotalProcessorTime
   Start-Sleep -Seconds 60
   $b = (Get-Process -Id $sc).TotalProcessorTime
   "CPU seconds in 60 s: " + ($b - $a).TotalSeconds
   ```

   then do it again with the tablet closed. The difference is what 30 polls cost; on the development copy one
   poll is **0.24 ms** including the socket (the route alone 0.014 ms), so 30 polls should be **under
   0.01 s** — i.e. below the noise of the recorder itself. What the rig must show: the two numbers are
   the same to the measurement's resolution.
3. **The poll's size.** The live page's own poll is visible in Edge's DevTools → Network
   (`/api/live/state`, 684 bytes here). It must stay under 2 kB; the app's own answer is 2 264 B because
   it carries the map's outline, which this one does not.
4. **The first poll.** Cold, the first poll used to cost **119 ms** on the development copy — that was
   `import fastapi` inside the handler; `start()` now warms it. The rig must show the first poll is not
   distinguishable from the rest.
5. **The firewall.** That `http://127.0.0.1:8787/live?t=…` works on the PC and `http://<PC IP>:8787/…`
   works on the tablet, with the rule on **Private** only. Then the negative check the driver's security
   pass wants: a peer outside the private network gets the 403 sentence (the repository's test proves the
   rule; the rig proves the firewall).
6. **The kiosk window** (`msedge --app=…`): its own working set, and whether Windows puts it on the
   second monitor where it was left.
7. **C:** SimHub's working set and CPU with a dashboard open on the tablet — the one option whose cost is
   entirely in another process.
8. **The address, on the machine that caused it** (v0.3.31 item 2a). With the cable in and the Wi-Fi off,
   the footer must read **"second screen: no address a tablet can reach"**, carry **the sentence** (with
   `203.0.113.191` named in it), carry **no QR at all**, and the console must print the same sentence
   instead of a loopback URL. Then join the Wi-Fi **without restarting the app** and press **look again**:
   the address and the QR must appear on the pairing page within ten seconds, and a reload of an app page
   must show the same address in the footer. There must be no `127.0.0.1` in either place except the
   kiosk button's and the pairing link's own target.
9. **"Keep the screen on"** (v0.3.31 item 2b, rebuilt in v0.3.32, v0.3.33 and again in v0.3.34). On the
   **Android tablet** and on the **iPad/iPhone**, open `/live` and **leave the device's own settings alone**
   — normal Auto-Lock / Screen timeout. **The primary route is now https** (§2.3): make the certificate,
   trust it once on the device, restart the app, open the **https** address. `/api/second-screen` must read
   `secure_context: true`, the `screen` row must be **gone**, and the display must stay awake for ten
   minutes untouched. Read `/api/second-screen` again **while** the device sits there: `hold.by` must be
   `wake lock` (or `clip` where the browser withheld the lock), `hold.holds_screen` must be `true`, and
   `hold.devices` must name that device's own address with an `age_s` of about two seconds — that is the
   report the page sends in its own poll, and the one number the driver does not have to supply.
   **The fallback** is the clip on plain http, where the page shows `tap the page once to keep the screen
   on`: touch it once, and the row must go away **only if the clip really started playing unmuted**. If the
   touch leaves the line up, that is the truth and not a fault: it says which of the two things is missing
   ("open the https address" on http, "this browser refused the wake lock" on https). **A page must never
   say it is holding the screen when it cannot know**: no sentence about muted videos, no "kept on", and
   **no hiding the line on a tap alone** — that was v0.3.33's fault, reported here by the rig on 2026-12-08.
   If the row shows the line while the screen stays on, or the row is gone while the screen sleeps, that is
   a finding to report with the device, the browser and the `hold` object it reported.
10. **The token survives a restart** (v0.3.31 item 2c). Pair the tablet, stop the app, start it again: the
    **same** address must still open the page (no new scan). Then press **forget all devices** on the
    pairing page: the tablet's next poll must be **401** ("not allowed: this address's token is not the
    app's any more"), and the new code on the pairing page must pair it again. `.cache\second_screen\token`
    must exist, and `Get-Acl` must show it readable by the driver's account alone.
11. **The poll's own cost** (v0.3.31 item 2d). With the tablet polling, read
    `http://127.0.0.1:8787/api/second-screen?t=…` in Edge and record `polls`, `poll_last_s`,
    `poll_total_s`, `poll_max_s`, `poll_bytes_last`. What must hold: `poll_last_s` is **a few
    milliseconds or less** (0.24 ms per poll measured on the development copy, socket included), `poll_total_s`
    grows by about that per poll, `poll_bytes_last` is **under 2 kB**, and `poll_max_s` is the outlier to
    explain — the poll that built the ideal lap is the one that shows up there, and it must not appear on
    two polls in a row.

12. **The certificate a device accepts** (v0.3.34). On the PC, run the one command and read its `report`:
    `days` must be **825**, `names` must carry `simcoach.local`, `127.0.0.1` **and** the PC's address that
    the tablet opens, and `signature` must be `sha256WithRSAEncryption`. `openssl x509 -in
    .cache\second_screen\tls\cert.pem -noout -text` must show `CA:TRUE`, the four key-usage bits and
    `TLS Web Server Authentication` — and on the PC, `https://127.0.0.1:8787/live?t=…` must open with **no
    warning** (the certificate covers `127.0.0.1`, which is what the kiosk window uses). Then, per device:
    the **profile** download must produce iPadOS's "Profile Downloaded" and an entry under Settings →
    General → VPN & Device Management; after **Install** and **full trust**, the https address must open
    with **no warning page at all**; on **Android**, the `.cer` must install under Settings → Security →
    Encryption & credentials → Install a certificate → CA certificate and the https address must open with
    no warning. What must be reported, per device: the warning appears / does not, and `hold.by` from
    `/api/second-screen`. This is the one measurement the development copy cannot make: it has no Android device,
    no iPad, and no browser at all.

## 9. The other options, kept on record

| option | new processes | new threads | CPU on the rig | shows Sim Coach? | verdict |
| --- | --- | --- | --- | --- | --- |
| **A. app's read-only LAN view** (built) | **0** | 1, idle in the selector | 0.24 ms per poll, measured | **yes** | shipped |
| **B. a tiny companion server** | +1 | +1 | ~0 at rest | yes (a copy of the data) | the fallback if the driver's security check refuses a LAN listener; ~4–25 MB and a second thing to start/stop |
| **C. SimHub Dash Studio** | 0 (SimHub already runs) | 0 | SimHub's own | no — telemetry | documented above (§7) |
| **D. DashPanel / Sim Dashboard / iRaceDash** | +1 each (their PC server) | +1–2 | their own | no | duplicates C on this rig; none reads Sim Coach |
| **E1. second monitor + kiosk browser** | 0 for the app | 0 | one more page render, once | **yes** | shipped (§6) |
| **E2. a real DDU** | 0 for the app | 0 | SimHub's own | no | documented under C |
| **F. SecondMonitor on another PC** | 0 on the rig | 0 | 0 | no | A already serves another PC's browser with no software on it |

## 10. Sources

- **SimHub wiki, "Troubleshoot Dashstudio Web access"**
  (<https://raw.githubusercontent.com/wiki/SHWotever/SimHub/Troubleshoot-Dashstudio-Web-access.md>,
  fetched 2026-12-07): the dashboards are served from SimHub's own web server, **8888** by default with
  8889 also opened, the server is on by default and configurable in SimHub's settings, `http` not
  `https`, same LAN, the firewall must allow it, `http://127.0.0.1:8888` on the PC separates a server
  fault from a network fault, iOS 10 / Android 5 or newer recommended, and **data update control** slows
  the data for a weak device.
- **simracingcockpit.gg, "SimHub Setup"** (<https://simracingcockpit.gg/simhub-setup/>, fetched
  2026-12-07, secondary): names the **mobile access helper** in Dash Studio as the place the address
  comes from, and confirms the `http`/same-network/firewall failure points — with the same advice to try
  `127.0.0.1:8888` on the PC first.
- **Apple, "Requirements for trusted certificates in iOS 13 and macOS 10.15"**
  (<https://support.apple.com/en-us/103769>, fetched **2026-12-09** — v0.3.34): *"All TLS server
  certificates must comply"* with RSA ≥ 2048, a SHA-2 signature and *"the DNS name of the server in the
  Subject Alternative Name … DNS names in the CommonName … are no longer trusted"*; and for one issued
  after **July 1, 2019**, an ExtendedKeyUsage containing **id-kp-serverAuth** and *"a validity period of
  **825 days or fewer**"*. *"Connections to TLS servers violating these new requirements will fail."*
  The 398-day public rule has a carve-out for a user-added root; this one does not, and a private root's leaf
  at **826 days is refused** — measured by someone else with a binary search
  (<https://www.michalspacek.com/validity-period-of-https-certificates-issued-from-a-user-added-ca-is-essentially-2-years>)
  and confirmed by an Apple engineer in its forums. That is why `MAX_TLS_DAYS = 825` and why a request for
  3650 is **clamped**.
- **Apple, "Distribute certificates to Apple devices" / "About manually installed profiles"**
  (the `.mobileconfig` route; Apple's own instruction, echoed by GSA's FPKI how-to
  <https://www.idmanagement.gov/implement/trust-fcpca/>, fetched 2026-12-09): on iOS a certificate installed
  from a profile or an intranet page *"is not trusted for TLS until the user enables it under Certificate
  Trust Settings"* — which is the second half of §2.3's iPad steps, and the reason a `.cer`/`.mobileconfig`
  is needed at all rather than the PEM v0.3.33 served.
- **mitmproxy's own Android how-to** (<https://github.com/mitmproxy/mitmproxy/blob/main/docs/src/content/howto/install-system-trusted-ca-android.md>,
  fetched 2026-12-09) and its caveat that a **user**-installed CA is enough *"for a browser"* while apps
  since Android 7 ignore it: that is why §2.3's Android path is Settings → Security → Encryption &
  credentials → Install a certificate → **CA certificate**, in the user store, and why the listener's page
  (a browser page) does not need root.
- The rest of the options' sources are the ones last release's proposal note listed (iRaceDash's help page,
  SecondMonitor, Sim Dashboard, DashPanel, the iRacing dashboard precedent); nothing in them changed.

## 11. What the development copy measured, and what it cannot

Measured here (Linux, one drive replayed into the recorder at 2×, the app started the way `start.bat`
starts it — `python3 -m core.serve`):

* **cost against the app running, two instances of the same app side by side**, one with
  `--no-second-screen` and one without: **10 threads → 11**, and **RSS 271 916 kB → 272 024 kB**
  (+108 kB, 0.04 %). The extra thread is the one that waits in the selector.
* **load while recording**: over 20 s of the same replay, the app used **0.370 s of CPU with a tablet
  polling every 2 s and 0.370 s without it** — identical to the resolution of the measurement (ten polls
  are 2.4 ms, 0.6 % of the 370 ms), while the recorder kept writing at the same rate (2 529 and 2 398
  frames per 30 s, inside the replay's own jitter).
* the page 9 686 B; the poll 684 B, 0.24 ms of CPU with the socket and 0.014 ms without.
* the QR decodes back to its text for all 40 (version 1–10 × level L/M/Q/H) symbols with a real decoder
  (`tests/test_second_screen.py -k decodes_back`).
* the ideal's cold build **85.6 s** on `.scratch/j4/rigpool/sessions` (37 drives) and 7.3 s on
  a pool of eight converted drives; 0.09–0.15 s once the record exists; the worst single build
  measured after that was 7.5 s, and it is what `IDEAL_BUDGET_S` and the two-minute retry exist for.

**v0.3.31, measured on the development copy (Linux test machine, Python 3.12.14, no browser and no tablet):**

* the footer with a private address: `second screen 10.0.2.15:8787`, one `<svg>` whose `aria-label`
  carries that address, and the "look again" link. With no private address
  (`address_report` → `{"private": [], "other": ["203.0.113.191"]}`, the rig's case): **no `<svg>` at
  all**, the summary `second screen: no address a tablet can reach`, and the one sentence naming
  `203.0.113.191`; the same page for a loopback peer still carries the kiosk button.
* the QR is keyed by the address it encodes: two different addresses give two different symbols, the same
  address twice gives the *same* object back (3.8 ms once, not per render), and no address gives `""`.
* `/wake.mp4`: **2 292 B** since v0.3.33 (1 619 B before it), `video/mp4`,
  `Cache-Control: private, max-age=3600`, 401 without the token; **two streams**: h264 16×16 at 1 fps for
  2 s and a **silent AAC** track — the audio track is the fix, because a platform counts media and not an
  element (NoSleep.js's own clip carries one too). It round-trips through `ffmpeg -v error -i wake.mp4 -f
  null -` here, and its boxes are `ftyp` at 4, `moov` at 36, `mdat` at 886 (the faststart layout a tablet
  starts playing before it has all of it).
* the live page: **17 837 bytes over the socket**, body **15 158 characters** — the body budget in
  `tests/test_live_page.py` was raised to 16 000 **on purpose** in v0.3.33, and this is the reason: the
  screen-hold fix is 2.4 kB of script (the first-touch unlock, the unmute, the re-play on
  `pause`/`ended`/`stalled`, the watchdog on the poll's tick), and the clip itself is a separate request.
  One `<script>` block, no `:hover`, no native dialog, no second timer (`setInterval` is still absent by
  test), and the page gate (`installer/script_check.py`) reports nothing.
* the keep-awake script **executed** in `quickjs` against a stub DOM (v0.3.33): a clip that plays **muted**
  still shows the one line — `tap the page once to keep the screen on`, under 80 characters and naming no
  device setting — and `keepUnlock()` (the first touch) unmutes it and takes the row away; with a
  `wakeLock.request()` that resolves the row is **hidden** and both texts are empty; when the sentinel's
  `release` fires the row returns with the one line; a hidden page asks for the lock again on
  `visibilitychange`; the switch off pauses the clip and stores `0`, and a reload with `0` stored comes
  back unchecked and saying nothing.
* the token on disk: written at start, mode **0600**, re-read by a second `SecondScreen` on the same file
  (**same token**, so the paired address still answers 200), a corrupt file minted instead of refused, and
  `start_in_process(port=0)` — what every test uses — writes **nothing**.
* `POST /forget` from `127.0.0.1`: 200, a new token in the file and in the page, the old token **401**,
  the new one **200**, "All devices forgotten" on the page; from `192.168.1.5`: **403** and the token
  unchanged; by GET/HEAD/PUT/DELETE: **405**, `Allow: POST`, the token unchanged.
* `facts()`: `polls`, `poll_last_s` (**0.1–1 ms** on the test machine for a hand-fed state), `poll_total_s`,
  `poll_max_s`, `poll_bytes_last`, `poll_bytes_total`, `token_on_disk`, `tablet_url`, `other_addresses`.

**v0.3.34, measured on the development copy (Linux test machine, Python 3.12.14, OpenSSL 3.6.4, no browser, no tablet):**

* `make_certificate()` with no argument, from `core/second_screen.py`: **825 days**,
  `sha256WithRSAEncryption`, an RSA-2048 key, `basicConstraints critical CA:TRUE`, `keyUsage critical`
  `Digital Signature, Key Encipherment, Certificate Sign`, `TLS Web Server Authentication`, and SAN
  `DNS:simcoach.local, DNS:localhost, IP:127.0.0.1, IP:<this PC>` — read back by `certificate_report` with
  `problems == []`. `make_certificate(days=3650)` answers `days: 825, days_asked: 3650, clamped: True`.
  The same report run on a certificate made by **v0.3.33's own command** (`openssl req -x509 … -days 3650`,
  no extensions) answers `ok: False` with *"it is valid for 3650 days"*, *"it carries no subject
  alternative name"* and *"extendedKeyUsage does not name serverAuth"* (`openssl` in the test machine's version
  adds `CA:TRUE` itself, which is why that one extension is not among the problems here and was on the
  rig's OpenSSL build);
* the three routes: `/setup.crt` **PEM, `application/x-x509-ca-cert`**, `/setup.cer` **DER, 870 B,
  `application/x-x509-ca-cert`, `filename="simcoach.cer"`**, `/setup.mobileconfig` **2 581 B,
  `application/x-apple-aspen-config`**, a `Configuration` profile whose one payload is
  `com.apple.security.root` carrying the same DER; the same certificate gives byte-identical profile bytes
  twice (the identifiers are its own SHA-256); with no certificate all three are **404**, and with the wrong
  token **401**;
* the hold report: `/api/live/state?hold=wake%20lock` → `/api/second-screen` reads
  `hold.by = "wake lock"`, `holds_screen: true`, `hold.peer`, `hold.devices`; `hold=clip` → `"clip"`;
  `hold=` → `""` with `holds_screen: false`; an unknown word → `""`; a report older than
  `HOLD_STALE_S` (**6 s**, three polls) → `by: None`, `fresh: false`;
* the live page: body **15 970 characters** (v0.3.33: 15 158 — the +812 B is the hold state and the two
  true lines; the 16 000 budget in `tests/test_live_page.py` was **not** raised). The page's own script,
  executed against a stub DOM in `quickjs`: a muted clip playing → the `screen` row shows the tap line; a
  touch that **unmutes it and starts playback** → the row is hidden; a touch where `play()` **fails** → the
  row stays, with `HTTPS_LINE` (`REFUSED_LINE` when `isSecureContext`); a held wake-lock sentinel → hidden,
  and the sentinel's `release` → the line comes back; the poll's URL carries `&hold=` with `""`, `wake
  lock` and `clip` as those three states are reached;
* `/api/second-screen` is **1 664 B** with the `hold` object (1 564 B without), and the poll is unchanged at
  **640 B** for the hand-fed state — the hold travels as a query parameter, so a second screen costs the
  same one request per poll it cost before.

**Not** measured, and not claimed: anything on Windows. The listener's bind, the firewall prompt, the
`msedge --app=` window's own memory, SimHub's cost with a dashboard open, and whether the rig's Edge
remembers the popup window's monitor are all §8's questions, and the development copy cannot answer one of them.
**Nor anything on an iPad, an iPhone or an Android device** — whether iPadOS says "Profile Downloaded",
whether the trust switch removes the warning, and whether the screen then stays awake are §8 items 9 and 12:
the test machine has no browser, no tablet and no phone.
**Nor anything on a tablet or a phone:** whether iOS or Android actually holds the screen for a muted
looping 16×16 clip is exactly §8 item 9, and the test machine has no browser at all. The page's *decision*
is executed; the device's *behaviour* is the rig's to report.
