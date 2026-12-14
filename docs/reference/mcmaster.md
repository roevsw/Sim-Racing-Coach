# McMaster-Carr, studied; and the ledger of every speed suggestion (v0.3.33)

The driver's model is [mcmaster.com](https://www.mcmaster.com) (*"a click must never cost them
time"*, 2026-12-08). This page does two things the release's specification asks for:

* **A4(a)** — it studies the site and its three write-ups, and says for each technique whether Sim
  Coach does it, whether it fits a local single-user app, and what adopting it costs. It also lists
  what the write-ups do **not** mention.
* **A4(e)** — it marks **every** earlier speed suggestion **done / partly / open**, each with the
  number that decides it and the command or fixture behind that number.

Nothing here is a promise of a change: it is the measurement the driver asked for, on the code at
`8eb0f99` (v0.3.33 part two), on a Linux test machine. Where a number is the **rig's**, it says so; where it
is the test machine's, it says on what.

## How this was measured, and what it is not

**The site.** `curl` from the Linux test machine against `www.mcmaster.com` on 2026-12-08 17:58–18:02 UTC: response
headers with `-D`, bodies with `--compressed`, then the HTML, the shell document and the three script
bundles read as text. **This is not a browser session with the developer tools open.** What that costs
is stated in *What could not be verified* at the end: no paint timings, no DevTools waterfall, no live
hover. Every claim below is about bytes and code that were actually downloaded, which is a narrower
and a checkable thing.

**Sim Coach.** A clone of this repo at `8eb0f99`, served for real (`uvicorn`, `127.0.0.1:8791`,
`SIMCOACH_WARM=0`) over a **copy** of `.scratch/j4/rigpool/sessions` — 37 drives, 260 laps — with
`SIMCOACH_STATE_ROOT` pointed at a separate directory, so no page wrote into any other pool or
`$REPO`. Page times are `http.client` wall clock around a real `GET`; the cold figures use a state
root with nothing in it. **The test machine has four cores shared with five other heavy jobs**: the load average is
recorded with every figure in the measurement JSON, and it was 2.5–3.4 during the
cold runs and 12.0 at the end. The rig's own numbers are the ones that decide the driver's machine;
the test machine's decide the *shape* of the cost, which is what a study needs.

**The pool's size, so no number floats free** (`ls`/`du` on the copy): 37 drives, 260 laps, stored as
**2,255.8 MB of `.csv` text *and* 399.0 MB of `.colz` beside it** (this pool kept both), plus 540.7 MB
of `raw.csv.gz`: 3.2 GB in all.

---

# 1. What McMaster-Carr actually does

## 1.1 The document is small, complete, and carries all its CSS

`GET /` → **15,585 B gzip on the wire, 83,931 B of HTML**. Inside it:

| what | measured |
|---|---|
| `<style>` blocks | **1**, and it is **36,437 B** — **43 % of the document** |
| external stylesheets | **0** |
| `<script src>` in the document | **0** — 5 inline blocks, 7,928 B together |
| `<link rel=preload>` | **14**: 10 images, 3 fonts, 1 fetch (the shell) |
| `<link rel=dns-prefetch>` | 3 (`images1.`, `www1.`, `www2.`) |
| `<img>` | 31, of which **1** carries `width`+`height` |
| `<base href="/">` | yes |

So the first paint needs **one request and nothing else**. The document is server-rendered: the
catalog tiles, their `alt` text and the title are in the HTML before any script runs.

The header, which is the half the write-ups skip:

```
cache-control: no-cache
vary: Accept-Encoding
x-check-cacheable: YES            (the day's first HEAD said NO; four later GETs said YES)
x-cache: TCP_HIT from a104-88-70-102.deploy.akamaitechnologies.com (AkamaiGHost/22.7.1)
set-cookie: volver=mv1796676537; domain=.mcmaster.com; path=/; secure
strict-transport-security: max-age=31536000; includeSubDomains
```

The header says two things at once, and both matter:

* **the browser is told never to reuse the document** (`no-cache`);
* **the edge does cache it anyway** (`x-cache: TCP_HIT` / `TCP_MEM_HIT` on repeated requests of the
  same URL; `x-check-cacheable: YES`). Akamai's cache policy is the origin's, not the client's.

That split is the design: *the client is told to revalidate, while the edge keeps its own copy and
answers from it* (`TCP_MEM_HIT`, then `TCP_HIT` on a repeat with the site's own cookie). No page is ever
stale for the browser, and the origin is not asked twice for the same page.

## 1.2 The application arrives after the paint

The document's third inline script does nothing but this, on `DOMContentLoaded`:

```js
xhr.open("GET", "/init/ShellDynamic.aspx?caller_cacheable=true" + useES6);
xhr.send();
```

That shell is **98,795 B** and comes back with `cache-control: private, must-revalidate, max-age=5`.
It is an HTML document whose only job is to carry the app: it **injects**
`<link data-deferred="mcm-init">` and `<script data-deferred="mcm-init">` elements into `<head>`:

```
/mv1796676537/HTTPHandlers/ScriptCombiner/mcm_1040a8812b331e9e7ecd11552df1ecd0.js?files=O5KaKU…&mcmsecr=true
/mv1796676537/HTTPHandlers/ScriptCombiner/mcm_75a82e44de710b20a69066133d51c953.js?files=W5WwWs…&mcmsecr=true
/mv1796676537/HTTPHandlers/ScriptCombiner/mcm_218804145ba0b7b6415952f6996cdc7a.css?files=BHAUAkB…
```

Three things are in those URLs that no write-up mentions:

* the version **is in the path** (`/mv1796676537/`), not in a query — so a proxy or a browser cannot
  strip it, and `immutable` caching is safe;
* `1796676537` is the same token the first response set as the `volver` cookie: **the build stamp is
  handed out as a cookie and then used as the path prefix**, so a build change moves every asset
  address at once;
* `?files=<opaque>` is a **server-side combiner**: the bundle is defined by a file list carried in the
  URL, so the site has one cacheable address per *combination*, generated at runtime
  (`ScriptCombiner`). That is their bundler, and it is on the server.

The shell also declares what the document already carried —
`window.mPageEmbeddedFiles['cmnstyle.css']=1 …` — so the client can tell which CSS it has.

## 1.3 The assets are immutable, and there are 4.3 MB of them

Subresource headers, measured on the logo and a font:

```
cache-control: public,immutable,max-age=31536000
x-cache: TCP_MEM_HIT from a104-88-71-87.deploy.akamaitechnologies.com
```

The three script bundles are **3,848,668 + 301,810 + 139,971 = 4,290,449 B (4.3 MB)** of JavaScript.
This is the fact that turns the usual story around: **McMaster is not fast because it ships little
JavaScript; it is fast because every byte of that JavaScript is fetched once per build and never
again.** The document is 15 kB and uncached; the app is 4.3 MB and cached forever. Two policies, one
for each kind of file.

## 1.4 Where the hover prefetch really is

The word `prefetch` does **not** occur in the document, and a browser check on the home page with
nothing hovered shows no fetch (the rig found exactly that on 2026-12-03). It is in the 3.8 MB bundle,
in the tile component:

```js
Mc({hoverMs: MC, doFetchAhead: p => d(h, p) || (() => {}), handlers: {…}, fetchOnLoad: m})
…
shouldPrefetchTile: n && h < 2        // the first two tiles only
…
cnxnParm: {…, cachePastPage: true}   // and a cache of past pages behind it
```

So the write-ups are **right**, and the way to check it is to read the bundle, not the HTML: a tile
fetches its target after `hoverMs` of rest, the first two tiles fetch on load, and there is a
past-page cache underneath.

## 1.5 The three write-ups, claim by claim

The three sources the v0.3.31 message names:

* Wes Bos, <https://wesbos.com/tip/why-is-this-website-so-fast> — the page text is a 4-item summary
  (*"prefetching HTML, inlined CSS, fixed images, pushstate"*); the detail is in the video, which is
  not text and is not quoted here.
* DEV Community (Shriram Sharma, 2024-10-20) — 8 techniques.
* NashTech (Phat Tran Duy, 2025-10-12) — 8 techniques plus their own guesswork ("likely instruments
  performance metrics").

| the write-ups say | observed on 2026-12-08 | verdict |
|---|---|---|
| server-rendered HTML | content, titles, `alt` text in the document | **confirmed** |
| hover prefetch | `hoverMs` + `doFetchAhead` + first-two-tiles in bundle 0 | **confirmed** (in the bundle, not the HTML) |
| aggressive caching / Akamai caches pre-rendered HTML | `x-cache: TCP_HIT`, `x-check-cacheable: YES` on the document | **confirmed**, *and* the client is told `no-cache` — the split above |
| service workers, "client-side caching" | `navigator.serviceWorker.register('/init/ServiceWorkerJS.aspx', {scope:'./'})` guarded by `shellCachingEnabled && SHELL_VERSION`, plus a "nuclear option" that unregisters every worker and deletes every `caches` entry | **confirmed, and scoped**: it caches **the shell**, not the catalog, and it has a deliberate cache-bust path |
| critical CSS inline, "the rest deferred" | all document CSS in one 36 kB block; the app's 2 CSS bundles are deferred to the shell | **confirmed, and stronger** — the document has *no* external CSS at all |
| preload / preconnect / DNS-prefetch | 14 preloads, 3 `dns-prefetch`, no `preconnect` needed on this page | **confirmed** |
| fixed width and height on image tags so the layout never shifts | **1 of 31 `<img>`** carries `width`+`height` | **contradicted** — the stability comes from the sprite dimensions and the CSS grid, not from the tags |
| "minimal / modular JavaScript, no bloat" | 4.3 MB of JS in 3 bundles | **contradicted as stated** — modular yes, minimal no; it is *cacheable*, which is a different property |
| "optimized for slower devices" | one document + 4.3 MB of immutable JS | **plausible, unverified** — no device was available |

Wes Bos's fourth item, **pushstate**, was found in the shell's first inline script
(`window.history.pushState`, `replaceState`, with a fallback that rewrites old links to `/#path`) —
**confirmed**; and unknown paths (`/screws/`, `/products/screws/`) answer `301` → the same
160,774-character shell, so deep links are resolved by the client, not the server.

## 1.6 What the write-ups do not mention at all

Each of these is in the fetched bytes and in none of the three write-ups:

1. **The two caching policies, side by side.** `no-cache` on the document, `immutable` for a year on
   everything else. "Aggressive caching" is the wrong summary; *"cached exactly once, per build, per
   kind"* is the right one.
2. **The version is a path prefix handed out as a cookie.** `volver=mv1796676537` on the first
   response, `/mv1796676537/…` on every later asset. One build stamp, two uses.
3. **The app is fetched after `DOMContentLoaded`.** The first paint never waits for the framework: the
   shell arrives as a second request and injects its own `<link>`/`<script>`.
4. **A server-side combiner** (`?files=<opaque list>`) — one address per file *combination*, so a
   bundle is a URL, not a build artifact.
5. **A deferred-init convention** (`data-deferred="mcm-init"`) used by links, styles and scripts
   alike, so the shell can carry a whole app and release it in a defined order.
6. **A manifest of what the page already has** (`window.mPageEmbeddedFiles`).
7. **Feature flags travelling in the shell** (`"Search_DisableLlmsForPrefetch":{"Value":true}`), so
   client behaviour changes without a deploy — that is how the prefetch can be switched off.
8. **Their own telemetry on the mechanism**: `Cmn.TrkAct("serviceWorkerRegistration=success",
   "ShellCaching")` and `performance.setResourceTimingBufferSize(2000)`. They measure whether the
   caching they shipped actually took.
9. **`data-mcm-hash-id` on every inline script** — one id per block, the bookkeeping a hash-based CSP
   needs.
10. **Prefetch is capped and delayed**: the first two tiles, after a hover delay, plus a past-page
    cache. It is not "prefetch everything".
11. **4.3 MB of JavaScript.** The write-ups sell the site as lean; it is lean *at the document* and
    enormous *in the cache*.

## 1.7 The lesson, stated so it can be used

Their server answers in 18 ms (the rig's browser measurement, 2026-12-03) because the answer is
already there when the request arrives: the page is rendered from data that exists, then served from
an edge, then never re-fetched by that browser. There is no trick in the browser; there is **no work
on the request path**.

That is one sentence, and it is exactly the sentence Sim Coach fails. §2 measures Sim Coach on the
same axes; §3 compares the two; §4 is the ledger.

---

# 2. Sim Coach measured the same way

Served from `8eb0f99` on the Linux test machine over real HTTP, one page at a time, in this order, with the store
warm and `SIMCOACH_WARM=0`. **Bodies are saved**, and every figure below can be re-made with
`measure/pages.py`, `measure/probe.py` and `measure/fetch_bodies.py` in the study's working directory.

| page | bytes | inline `<style>` | inline `<script>` | external requests | warm, test machine | rig, v0.3.32 |
|---|---|---|---|---|---|---|
| `/` Home | 65,244 | 18,967 (29 %) | 42,865 in 8 blocks | **0** | **0.049 s** | 0.06 s |
| `/history` | 161,455 | 19,591 (12 %) | 44,429 in 10 | **0** | **0.098 s** first, **0.033 s** after | 0.61 s |
| Report tab | 80,078 | 18,967 (24 %) | 44,946 in 10 | **0** | **0.187 s** | 0.87 s |
| Graphs tab | 332,742 | 18,967 (6 %) | 303,157 in 12; biggest block 259,669 B / 31,421 floats | **0** | **0.117 s** | 0.48 s |
| Lines tab | 350,541 | 19,733 (6 %) | 319,355 in 18; `LINES` 1,500 pts × 4 arrays per lap, `GAIN` 1,500 × 6, 153 marks | **0** | **0.185 s** | 0.57 s |
| Session tab | 355,484 | 18,967 (5 %) | 60,968 in 12 | **0** | **0.885 s** | 1.19 s |
| `/session/{id}/ideal` | 153,154 | 0 | 153,137 in 1 block of data | **0** | **0.167 s** | 0.57 s |
| `/api/sessions` | 193,434 | — | — | — | **0.007 s** | 0.388 s |

Against the browser techniques the driver named, Sim Coach is **already at the McMaster end**:

* **server-rendered HTML**: every page is one `HTMLResponse`; there is not one `<script src>`, not one
  `<link>`, not one `<img>` in any of the seven pages measured. Content is in the document.
* **critical CSS inline**: *all* CSS is inline — 19 kB on every page, 5–29 % of the document — and
  there is no external stylesheet to block on. McMaster's 43 % is the same trick with a bigger share.
* **fixed sizes so nothing jumps**: there are no images; the charts are inline SVG with
  `viewBox="0 0 980 520"` and CSS sizing, so nothing reflows when data arrives.
* **preloading**: nothing to preload — no subresource exists at load time.
* **versioned asset addresses**: nothing to version — no static files, no `StaticFiles` mount.

The two rows where Sim Coach is *not* at the McMaster end are the two that cost a click:

| | McMaster | Sim Coach |
|---|---|---|
| transport encoding | gzip/br on the document **and** on every asset | **no `Content-Encoding` on any of the 16 responses**; gzip would make the Lines page 350 kB → 119 kB (2.9×), History 161 → 24 kB (6.6×), Session 355 → 44 kB (8.2×) |
| what a click costs | 0 ms when the edge has the page and the browser has the assets | **a render**: 0.19 s warm, and **56.7 s / 111.3 s cold** |

## 2.1 What a cold page really does here

This is the measurement that matters most, and it corrects the specification's reading of A2. Fresh
state root, `SIMCOACH_WARM=0`, one request each (`measure/probe.py coldsplit`, `measure/cold_history_where.py`):

| page | time | what it wrote | what it spent |
|---|---|---|---|
| `/history` | **56.66 s** (HTTP) / 68.01 s (TestClient, counters) | **37 `verdicts/*.json`, 0.2 MB; not one lap's facts** | 37 × `classify_folder(lean=True)` = **178,852,703 `classify._num` calls**, 288 `classify_lap` |
| Report tab | **111.32 s** | **299 files, 429.0 MB**: 37 `facts.scb` + 260 lap `.colz` + 1 ideal | building every lap of the pool from `raw.csv.gz`/text, on the request |
| Report tab, facts warm, verdicts/ideal absent | **55.67 s** | 38 files: 37 verdicts + 1 ideal | the same verdict work again |

The chain for the History number is `core/serve.py:3787` (`/history`) → `core/verdicts` →
`laps/authority.py:93` `classify_folder(lean=True)` → `laps/read.py:506` `_read_stream`
(**`raw.csv.gz`**) → `laps/classify.py:458` `_Columns.column = [_num(_raw(row, key)) for row in rows]`.

Two consequences the specification does not have:

1. **Cold History's 51 s is verdict-building, not facts-building.** The facts store (and the 429 MB of
   `.colz`) is built by the **Report** page's request. A column-wise facts build alone (the first
   plan) leaves History at ~57 s.
2. **`lean=True` must read `raw.csv.gz`** — the `lap_valid` flips live only there (`laps/read.py:86–100`)
   — so "read the lap's `.colz` instead" is not available to the verdict path as the code stands. The
   fix there is *when* the verdict is made (at save/warm time, in the worker), not *how* it is parsed.

**Why the page computes at all, and why that is deliberate.** `core/session.py:66–90` is the rule:
`stored_ok()` is true only *inside a page render **and** with a live sweep claim*; then the page serves
the stored answer, however old, and marks the row. With **no** sweep it says, in its own words, *"the
page works the answer out exactly as v0.3.31 did, because nothing else will, and a page showing last
version's numbers for ever is worse than a slow one"*. So:

* the 56.7 s is the **no-sweep** branch, and it is the fixture A2 names ("cold History with no sweep");
* "nothing waits on a rebuild" (A1b) is **done** — measured: empty store, a live sweep claim, the same
  History is **0.14 s** (0.08 s again), writes **0 store files**, and says a row is being updated
  (`$REPO/.scratch/v0333/history_claim.py` on the development copy);
* but with a sweep live the work merely *moves*: the driver's machine still spends 297.5 s of warm-up
  for this pool (2,039 s of CPU for the rig's 1,100 laps). **A2 is not "make the page defer"; it is
  "make the answer exist before the page asks"** — at lap-save time, per lap, which is the McMaster
  rule and the only version of it that removes the work instead of relocating it.

## 2.2 Prefetch exists in this tree, and it has a trap

`core/serve_tabs.py:4528` (`prefetch_script`, landed in `0a057dc`, v0.3.33 part one) is in every
rendered page — verified: `fetch(href, {credentials: 'same-origin', cache: 'default'})`, 140 ms
settle, once per address, at most 6, mouse/pen only, nothing on save-data. The guard
`tests/test_facts_version.py::test_every_drive_link_and_every_other_tab_can_be_prepared_before_the_click`
passes.

**The trap**: a prefetch pays for the render *early*. On a warm store that is 0.19 s and the click is
free — the McMaster effect. On a cold store the same hover starts a **55–111 s** render, up to six of
them, on the machine that is recording. Prefetch is not a speed fix; it is a way of spending an
existing render before the click. **It is only as good as the render is cheap.** That is why the first item of
§4.5 is A2 and not the browser.

## 2.3 Memory, honestly

`SIMCOACH_CACHE_MB` default **256 MB** (v0.3.23, `core/memory.py:46`). Measured process footprint on
this pool (`/proc/<pid>/status`, HWM):

* nine warm pages, fresh process, warm store: **372 MB HWM** (the rig reported 776 MB–0.9 GB after a
  few Nordschleife pages on 2026-12-03);
* after the cold build (the Report's 429 MB of `.colz` + all facts): **1.64 GB HWM, 1.01 GB RSS**.

The budget bounds the *caches*; it does not bound the peak of a page that builds the pool.

---

# 3. Technique by technique: does Sim Coach do it, does it fit, what would it cost

"Fits" is judged for **one user, one PC, a loopback window and a phone on the LAN** — no CDN, no
build server, no second machine.

| technique (where it comes from) | Sim Coach today | fits a local app? | cost to adopt |
|---|---|---|---|
| **server-rendered HTML** (driver, all three write-ups) | **done** — one `HTMLResponse` per page, 0 client-built content, 0 `<script src>` | yes, it is what the app is | 0 |
| **all CSS inline** (Wes Bos, DEV, NashTech) | **done** — 18,967–19,733 B per page, 0 external stylesheets | yes | 0 — price is ~19 kB re-sent per navigation, 0.02 ms on loopback |
| **fixed sizes / no layout shift** (driver, DEV, NashTech) | **done** — no `<img>` anywhere; charts are inline SVG with a fixed `viewBox` | yes | 0 |
| **preload / dns-prefetch / preconnect** | **not applicable** — there is no subresource to preload | — | 0; adding hints for files that do not exist would be noise |
| **versioned, immutable subresource addresses** (rig §2, driver) | **not applicable as stated** — no static files at all; the *analogue* is the stored answer's rule version, and that landed this morning (§4, `RULE_VERSION`) | yes, as the store's version, not as asset URLs | 0 today; an asset versioning scheme would version nothing |
| **edge / CDN caching** (DEV, NashTech) | **not applicable** — one machine, loopback | no | — |
| **hover prefetch / next page ready** (driver, Wes Bos, DEV, NashTech) | **done, v0.3.33 part one** (`0a057dc`, `core/serve_tabs.py:4528`), mouse-rest 140 ms, cap 6, tested | **yes, and it is the right shape** | already paid; its value is bounded by the render (§2.2) |
| **fetch the app after the first paint** (not in the write-ups) | **not done and not needed**: with no external JS there is nothing to defer; the page's own 43–319 kB of inline script is parsed with the document | partly — matters only if the script grows | if the JS were split out, ~1 request on loopback; no measured gain |
| **service worker / client cache** (DEV, NashTech) | **not done; not recommended here** — the desktop window is loopback and the phone's live page is a 2 s poll of 22 B | no for the desktop; possibly for the tablet | an asset, a cache-bust path and a new failure mode to hold a page that is already local |
| **compression** (nobody lists it) | **not done** — no `Content-Encoding` on any page | **yes, only on the LAN listener** | one middleware (`starlette.middleware.gzip`, already a dependency); measured gain 2.9–8.2×; 0.0001 s on loopback, real on Wi-Fi |
| **a runtime combiner / build stamp in the path** (not in the write-ups) | **no need** — no assets to combine | no | — |
| **a manifest of what the page already has** (not in the write-ups) | **no need** — nothing to de-duplicate | no | — |
| **feature flags shipped to the client** (not in the write-ups) | absent; every behaviour is a build | not needed for one user | — |
| **their own RUM of the mechanism** (not in the write-ups) | absent; the app has `recorder_stats`, `warm.priority`, `page_waits` — the same idea for the parts that can fail | yes, already the house style | 0 |
| **4.3 MB of cached JS** (the fact behind the write-ups' story) | Sim Coach inlines 43–319 kB per page instead. On loopback that is cheaper; on the tablet it is 10× a cached bundle | — | only worth changing with a measured tablet page-view, which nobody has asked for |

**The one technique that decides Sim Coach is not in the driver's list of six**: *the answer exists
before the request*. McMaster's document is 15 kB because the catalog page was rendered already;
their 4.3 MB of JS is free because it is cached once per build. Sim Coach renders on the request and
computes on the request — and that is the whole of `2026-12-03_speed-analysis.md` §2–§3 and the whole
of A2.

---

# 4. The ledger: every speed suggestion, marked

**States**: *done* = in a build, with a number; *partly* = a mechanism exists but a measured cost
remains; *open* = nothing in the build, or nothing measured. **The number decides it** — every row
names the fixture and the command, and whether the figure is the test machine's or the rig's.

## 4.1 The driver's McMaster list

| item | state | the number that decides it |
|---|---|---|
| **server-rendered HTML** | **done** | 7 pages measured: 0 `<link>`, 0 `<script src>`, 0 `<img>`; content in the document (`measure/fetch_bodies.py`, bodies in `measure/bodies/warmall/`) |
| **hover prefetch** | **done** (v0.3.33 part one, `0a057dc`) | the fetch is in every rendered page; `test_facts_version.py` 9 passed. **Caveat**: the render it pays for is 56.7 s / 111.3 s cold, 0.19 s warm |
| **caching and preloading** | **partly** | nothing to cache or preload (0 subresources) and **no `Content-Encoding`/`ETag`/`Cache-Control` on any of 16 responses**; gzip 2.9×–8.2× unclaimed |
| **critical CSS inline** | **done** | 18,967–19,733 B inline per page, 0 external stylesheets (the McMaster figure is 36,437 B, 43 % of a 84 kB document) |
| **fixed sizes for images and charts** | **done** | no `<img>` at all; every chart is an inline SVG with `viewBox="0 0 980 520"` |
| **"a click must never cost them time"** | **open** | a click costs a render: **0.19 s** warm (Report 0.187, Lines 0.185, Session 0.885), **56.7 s** cold History, **111.3 s** cold Report; McMaster's page is 15 kB of already-rendered HTML |

## 4.2 The 2026-12-03 analysis

| item | state | the number that decides it |
|---|---|---|
| **§3 A** binary column file per lap | **done** (G55) | 260/260 laps in this pool have a `.colz`: **399.0 MB against 2,255.8 MB** of text for the same laps (5.65×); rig's 69 text laps are A6's |
| **§3 B** a lap's facts stored when the lap is saved | **done, and no longer thrown away by an install** | warm-up of the pool 297.5 s; then one rule file's date moved (what an install does) → **19.9 s and 0 of 74 store files rewritten** (`$REPO/.scratch/v0333/install_over_store.py`, the install harness, run on the development copy). Guard `tests/test_facts_version.py`: 9 passed |
| **§3 C** one ideal on disk, updated incrementally | **partly** | a page's sync reads **37 folders and 0 laps** in 0.201 s (`analysis.theory.LAST_SYNC`, `measure/sync_cost.py`); a lap with no facts is *deferred to the sweep*, not measured on the page. Residual: a drive whose declared length changed is rebuilt whole (`_sync_ideal`'s own docstring), and the drivable check's candidate-only rule is not measured here |
| **§3 D** the shell first, heavy parts as separate requests | **partly** | the ideal is its own document (153,154 B, 0.167 s warm); **History and Report are single requests that carry the whole cost** — the cold Report is one 111.3 s response |
| **§3 E** get the next page ready before the click | **done** | prefetch, above |
| **§3 E** versioned static files | **not applicable** | no static files exist: 0 `<link>`, 0 `<script src>`, no `StaticFiles` mount in `core/serve.py`; the version that matters is the answer's rule version, which is §3 B |
| **§3 E** à la McMaster: the *document* never cached, the *assets* never re-fetched | **not applicable today, and not needed** | every page sends **no cache header at all**, so the browser decides for itself — and it costs nothing, because there are no assets to re-fetch; the row would matter only if assets were introduced |
| **§3 F** memory by size, not count | **done** (v0.3.23) | `SIMCOACH_CACHE_MB` default **256 MB**; measured HWM 372 MB after nine warm pages, **1.64 GB after the cold build** (the peak is the build, not the caches) |
| **§4** re-measure the disk on `.colz` | **done here** | 260 laps: 2,255.8 MB text + 399.0 MB `.colz` + 540.7 MB `raw.csv.gz` = 3.2 GB; deleting the text after a verified copy takes this pool to **0.94 GB** |
| **§4** keep the full trace only for laps that matter, thin older laps | **open** | no mechanism and no setting in the tree |
| **§4** a storage line on History + a "thin old drives" button | **open** | `rg -i 'storage\|thin old\|free space' core/serve.py core/serve_tabs.py` → **0** (the 16 hits are `localStorage`) |
| **§5** never compete with the game | **done** (v0.3.25/v0.3.27) | the sweep is its own process with `IDLE_PRIORITY_CLASS \| CREATE_NO_WINDOW \| DETACHED_PROCESS` plus background I/O+memory mode, and files its own priority report (`core/warm.py:335–375`); rig: `warm.priority.page waits 0, stalled 0`. **Not verifiable on the Linux test machine** (Linux has no such classes) |
| **§5** a recorder CPU budget (under 2 % of a core) | **done as a measurement** | 20,545 rows / 482 s of driving through `laps.columns.RecordWriter` at the recorder's own block rule: **0.903 s CPU = 0.19 % of one core**, 43.9 µs/row, 6.6 MB written (`measure/recorder_cost.py`). Scope: the lap writer of the native path; the rig's `lap_write_ms` 1.29–1.40 s is the bulk write at a lap's end and `max_meta_write_ms` 462.7 ms is `session.json` — those two are what a driver can feel |
| **§5** a small memory default | **done** (256 MB) **but** the process peak is 1.64 GB after a pool build | the budget is on caches only |
| **§5** downsampled data for drawing | **done for the page, open in the store read** | Lines ships **1,500 points per lap** per array (`x_m`, `z_m`, `distance_m`, `offset_m`) + 153 marks; Graphs 6 charts over ~1,500 points per channel. The full 6,044-point line is still built per lap on the store read (A3) |
| **§5** measure on a weak machine (2 cores, 4 GB) | **a separate study this release** | not measured here; the test machine is 4 cores shared with five other jobs |

## 4.3 The Rust question

| item | state | the number that decides it |
|---|---|---|
| **§6 Rust**, recorder first | **open — to be measured** | the recorder already measures **0.19 % of one core**; a native rewrite of that buys under 0.2 % |
| **§6 Rust**, the hot spots the profile still names | **open — to be measured** | the profile names **178,852,703 `_num` calls in one cold History** and a 429 MB build on one Report — *avoidable work*, not slow code, exactly as the 2026-12-03 analysis argued |

## 4.4 This release's speed items

| item | state | the number that decides it |
|---|---|---|
| **A1** rule versions, not file dates | **partly — the store half is measured fixed** | install simulation: 19.9 s, **0 of 74** store files rewritten, against 297.5 s for a full warm-up; the rig's page half is 1.03 s first visit (v0.3.32). Loose end from the report: `verdicts` is 3,783 flat JSON files (B3a) — each carries its own `RULE_FILES` fingerprint, so it is *versioned*, not yet *packed* |
| **A2** cold History: build the answer when the lap is saved | **open** | **56.7 s** on this pool (68.0 s instrumented), of which **178,852,703 `_num` calls** build **37 verdicts and 0 facts**; warm History 0.033 s; with a live sweep claim the page is 0.14 s and the work is the sweep's 297.5 s (§2.1) |
| **A3** `decode_line` | **open** | `decode_line` **1,025 ms of the 1,233 ms** a full store read costs (store-formats, the test machine, 717 records); the drawing payload is already downsampled, so the saving is in the store read, not in the page |
| **G54** first page after an install, and the post-install warm-up | **partly** | rig: first page **1.03 s**, warm-up **35.2 min / 2,039 s CPU** for ~1,100 laps (1.85 s/lap); this tree: install simulation rewrites nothing, and a full warm-up of 260 laps costs **297.5 s** (1.14 s/lap) when it does run |

## 4.5 What the numbers say to do, in order

1. **Make the verdict when the drive is saved or warmed, never on `/history`** (A2) — 56.7 s →
   the 0.033 s a warm History already costs. The chain is `core/verdicts` → `classify_folder(lean=True)`
   over `raw.csv.gz`; the facts path is a different page and a different fix.
2. **The same for the Report's facts and verdicts** — 111.3 s on the request path → 0.187 s warm.
   429 MB written by one page request is the same defect with a bigger number.
3. **A3's lazy line** — 1,025 ms of every full store read.
4. **The storage line and thinning** (§4) — 3.2 GB per 37-drive pool, and the driver has already said
   the disk is the reason the driver worries about using the app.
5. **Compression, only on the LAN listener, only if the tablet views pages** — 2.9× on Lines, 6.6× on
   History; nothing on loopback.
6. **Nothing in the browser.** The McMaster techniques are done, or have nothing to apply to. The
   driver's model site is fast for a reason Sim Coach has not yet adopted, and it is not in the HTML.

---

# 5. What could not be verified

* **The site in a browser.** No DevTools waterfall, no paint timings (FCP/LCP/CLS), no live hover, no
  service-worker install. Everything about the site is bytes and code fetched with `curl`, which is why
  §1.5 marks "optimized for slower devices" as unverified and why the prefetch is *confirmed in the
  bundle*, not observed firing.
* **Wes Bos's detail.** His page is a 4-item summary of a video; the underlying claims are quoted from
  the summary and checked against the site, not from the video.
* **The rig's own timings** — they are quoted, not re-measured: the rig's `D:` is a 7,200 rpm
  HDD at 95 % full and the test machine's disk is not, so a cold read here costs microseconds where the rig pays
  a seek. The cold figures here are CPU-and-load-bound; the rig's are I/O-bound.
* **The test machine's load.** Four cores, five other jobs: cold History measured 56.66 s (HTTP) and 68.01 s
  (in-process with counters) at load 3.4; the same page could be faster on a quiet machine. The shape
  (37 `classify_folder` calls, 178.9 M `_num`) does not depend on the load.
* **Windows.** Nothing here was run on Windows. The §4.2 row "never compete with the game" is a
  Windows-only mechanism and is quoted from the rig, not measured here.
* **The phone.** The LAN listener and the live page were not measured; the compression row is an
  argument from page sizes, not a phone measurement.
* **Whether a weaker machine changes the order** — that is a separate study, not this one.

# 6. Where this page came from

The measurement scripts and their raw output were kept outside the repo — they are the evidence for this page, not part
of the app:

* `measure/pages.py`, `measure/probe.py`, `measure/fetch_bodies.py` — the page table, the store writes,
  the bodies.
* `measure/cold_history_where.py` — the 178.9 M call count and the empty facts store.
* `measure/sync_cost.py` — `LAST_SYNC` on a page.
* `measure/recorder_cost.py` — the recorder's 0.19 % of a core.
* `$REPO/.scratch/v0333/install_over_store.py` — the install simulation (the install harness, run on the development copy).
* Raw output: `measure/pages-*.json`, `measure/probe-*.json`, `measure/bodies/warmall/`.
* The rig's numbers: the v0.3.32 rig check of 2026-12-08 and the notes written after it.
* `decode_line` 1,025/1,233 ms: `docs/reference/store-formats.md` (the test machine, 717 records).
