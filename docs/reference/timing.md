# `t_s` and the sampling clock — what a 60 Hz Windows recorder can honestly claim

All URLs below were fetched on **2026-11-28**;
the fetched copies are in `sources/` (Microsoft Learn markdown variants, `?accept=text/markdown`).

**Scope.** The recorder's own clock and polling discipline: what the canonical column `t_s` means,
which Windows/.NET clock to take it from, how precisely a sample can be dated, how the 60 Hz
sampling promise can be met or broken, and what that leaves us able to claim in analysis.
Deliberately *not* in scope (other documents own them): the `$pcars2$` byte layout and field map
(`ams2-shm.md`), field units and signs (`ams2-units-and-signs.md`), UDP (`udp-fallback.md`), SimHub
(`simhub-as-source.md`), the CSV file contract (`ams2-lap-file-stress-test.md`), SecondMonitor's lap
state machine (`secondmonitor-ams2-connector.md`), corner numbering (`corner-numbering.md`).

**Method.** Every externally checkable statement is a numbered claim with the URL, a verbatim
quotation, a confidence, and what only a real recording on the driver's machine can settle.
All arithmetic is in `numerics.py`; the numbers quoted in §3 are its actual output.
**No Windows machine and no .NET runtime were available** (`command -v dotnet mono csc` → nothing), so
nothing in this document was executed on Windows. The Windows-specific material is documentation
(claims) plus an explicitly-labelled *model* of documented wait behaviour (D4 in §2); the model is
never presented as a measurement.

---

## 0. Bottom line

- `t_s` MUST come from `Stopwatch.GetTimestamp()` divided by `Stopwatch.Frequency`: one monotonic
  session clock, shared by every lap and every pause, written as a 6-decimal text value derived from
  `int64` ticks. Not `DateTime` (0.5–15 ms resolution), not `TickCount` (int32, wraps in 24.9 days),
  not `float32` (a 30 µs grid at 400 s), not the game's lap timer.
- A row is dated by a *sandwich*: `GetTimestamp()` immediately before and after the payload copy. The
  resulting interval is recorded with the row, and that interval — not a guess — is the precision claim.
- One row per **distinct writer frame**, obtained by polling at ~4 ms with a high-resolution waitable
  timer and de-duplicating. A naive `Sleep(1/60 s)` loop is not a 60 Hz recorder: under the documented
  tick quantisation a 16.667 ms request takes two ticks, i.e. 20–32 ms, so a model of the documented rule
  gives 32 Hz and ~53 % of frames (D4).
- Absolute accuracy is set by the crystal (±30–50 ppm ⇒ 20 ms over a 400 s lap), so the lap time itself
  must come from the sim; our clock is good for ordering, for within-lap intervals (50 µs per second) and
  for interpolation.
- Seven measurements close the gaps (§6); ten things could not be verified here and are listed (§5).

---

## 1. Claims

### C1 — The high-resolution managed clock is the Windows performance counter, and `Stopwatch` is a wrapper over it

- **Source:** <https://learn.microsoft.com/en-us/dotnet/api/system.diagnostics.stopwatch>
- **Quote:** "The Stopwatch measures elapsed time by counting timer ticks in the underlying timer mechanism.
  If the installed hardware and operating system support a high-resolution performance counter, then the
  Stopwatch class uses that counter to measure elapsed time." — and, in the same Remarks,
  "the Frequency field and GetTimestamp method can be used in place of the unmanaged Windows APIs
  `QueryPerformanceFrequency` and `QueryPerformanceCounter`."
- **Confidence:** high.
- **Driver must confirm:** from the session log, that `Stopwatch.IsHighResolution` is `true`, and that
  `Stopwatch.Frequency` equals the value their own `QueryPerformanceFrequency` P/Invoke returns. The
  fallback branch of the quotation (no high-resolution counter → *system timer*, i.e. ~10–16 ms) is
  what makes this check worth doing rather than assuming.

### C2 — The tick is `1 / Stopwatch.Frequency`; the frequency is fixed at boot and identical on every processor, so it is read once

- **Source:** <https://learn.microsoft.com/en-us/windows/win32/api/profileapi/nf-profileapi-queryperformancefrequency>
- **Quote:** "The frequency of the performance counter is fixed at system boot and is consistent across
  all processors. Therefore, the frequency need only be queried upon application initialization, and the
  result can be cached."
- **Confidence:** high.
- **Driver must confirm:** the actual number, per machine — it is *not* a constant. Microsoft's own worked
  example on the "Acquiring high-resolution time stamps" page uses 3,125,000 (a 320 ns tick). Many modern
  machines are expected to report 10,000,000 (100 ns), but that expectation is **not** from a fetched
  source — it is exactly the kind of constant this document refuses to assume. Log it; never hard-code it.

### C3 — QPC is monotonic; comparisons across threads carry a ±1 tick ambiguity

- **Source:** <https://learn.microsoft.com/en-us/windows/win32/sysinfo/acquiring-high-resolution-time-stamps>
- **Quote:** "**Is the performance counter monotonic (non-decreasing)?** — Yes. QPC does not go backward."
  and "When you compare performance counter results that are acquired from different threads, consider
  values that differ by ± 1 tick to have an ambiguous ordering."
- **Confidence:** high.
- **Driver must confirm:** a full-session assertion that `t_s` never decreases (cheap, and it is the one
  property the whole lap-file format leans on). If a *writer* thread elsewhere in the game also stamps
  frames, no ordering finer than one tick may be claimed between its stamps and ours.

### C4 — A timestamp's precision is `MAX[resolution, access time]`, and its position inside the call is unknown

- **Source:** <https://learn.microsoft.com/en-us/windows/win32/sysinfo/acquiring-high-resolution-time-stamps>
- **Quote:** "Precision = MAX [ Resolution, AccessTime]" … "If the access time is greater than the
  resolution, don't try to improve the precision by guessing. In other words, it's an error to assume that
  the time stamp is taken precisely in the middle, or at the beginning or the end of the call."
  The page also states the per-call cost: "frequently in the vicinity of 0.8 - 1.0 microseconds" when a
  platform timer is the basis, and "10s of CPU cycles to several hundred CPU cycles" when the TSC is.
  The `QueryPerformanceCounter` reference page states the resolution directly: "Retrieves the current
  value of the performance counter, which is a high resolution (<1µs) time stamp that can be used for
  time-interval measurements."
  (<https://learn.microsoft.com/en-us/windows/win32/api/profileapi/nf-profileapi-queryperformancecounter>)
- **Confidence:** high for the rule; **medium** for any particular machine's access time (it is hardware).
- **Driver must confirm:** the per-call cost, by timing 10⁶ consecutive `Stopwatch.GetTimestamp()` calls
  with the game running. That measured cost is the access time to use in the budget (§3.1) — do not
  borrow Microsoft's numbers.

### C5 — QPC is a *difference* clock: independent of UTC and of administrator/NTP time changes, which is exactly why `t_s` belongs on it

- **Source:** <https://learn.microsoft.com/en-us/windows/win32/sysinfo/acquiring-high-resolution-time-stamps>
- **Quote:** "**Is QPC affected by daylight savings time, leap seconds, time zones, or system time changes
  made by the administrator?** — No. QPC is completely independent of the system time and UTC."
  and "the process of synchronizing the time of an absolute clock can introduce phase and frequency shifts
  that increase the uncertainty of short term time-interval measurements."
- **Confidence:** high.
- **Driver must confirm:** whether their machine runs time synchronisation that could step the wall clock
  mid-session. It cannot move `t_s` (by the quotation), but it *will* move any `DateTime` column, which is
  the argument for keeping wall-clock anchors out of the frame table (D7).

### C6 — The UTC-anchored high-resolution wall clock is `GetSystemTimePreciseAsFileTime`, stated as <1 µs

- **Source:** <https://learn.microsoft.com/en-us/windows/win32/api/sysinfoapi/nf-sysinfoapi-getsystemtimepreciseasfiletime>
- **Quote:** "The **GetSystemTimePreciseAsFileTime** function retrieves the current system date and time
  with the highest possible level of precision (<1us). The retrieved information is in Coordinated
  Universal Time (UTC) format."
- **Confidence:** high for the API's resolution; the *accuracy* of the value is bounded by the machine's
  clock discipline, not by the API.
- **Driver must confirm:** by sampling it at session start and end next to a QPC reading, the driver gets their
  machine's real frequency offset (§3.3) — the number that turns "±ppm on paper" into a measured ms/lap.

### C7 — `DateTime.Now`/`UtcNow` cannot be a timing source

- **Source:** <https://learn.microsoft.com/en-us/dotnet/api/system.datetime.now>
- **Quote:** "The resolution of this property depends on the system timer, which depends on the underlying
  operating system. It tends to be between 0.5 and 15 milliseconds. As a result, repeated calls to the Now
  property in a short time interval, such as in a loop, may return the same value." — and "because of its
  low resolution, it is not suitable for use as a benchmarking tool. A better alternative is to use the
  Stopwatch class."
- **Confidence:** high.
- **Driver must confirm:** nothing. The requirement is simply that no `t_s` derives from it.

### C8 — `GetTickCount64` / `Environment.TickCount` are 10–16 ms clocks, and the 32-bit one wraps every ~24.9 days

- **Sources:** <https://learn.microsoft.com/en-us/windows/win32/api/sysinfoapi/nf-sysinfoapi-gettickcount64>,
  <https://learn.microsoft.com/en-us/dotnet/api/system.environment.tickcount>
- **Quotes:** "The resolution of the **GetTickCount64** function is limited to the resolution of the system
  timer, which is typically in the range of 10 milliseconds to 16 milliseconds." — and "[TickCount]
  increments from zero to Int32.MaxValue for approximately 24.9 days, then jumps to Int32.MinValue".
- **Confidence:** high.
- **Driver must confirm:** nothing; the wrap is a static defect of the 32-bit form, and a 24.9-day
  boundary is reachable by a machine left powered on for 25 days. Both are excluded by C1.

### C9 — Sleep-style waits are quantised to system-clock ticks, so a wait can overshoot by almost a whole tick

- **Sources:** <https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-sleep>,
  <https://learn.microsoft.com/en-us/dotnet/api/system.threading.thread.sleep>
- **Quotes:** "If *dwMilliseconds* is greater than one tick but less than two, the wait can be anywhere
  between one and two ticks, and so on." — and "The actual timeout might not be exactly the specified
  timeout, because the specified timeout will be adjusted to coincide with clock ticks."
- **Confidence:** high.
- **Driver must confirm:** the realised wait distribution on their machine (histogram of 10⁴ waits of
  `1/60 s`), because the default tick is documented as a *range* (C10), not a number.

### C10 — The default system-timer resolution is ~10–16 ms; `timeBeginPeriod` stopped being a global lever in Windows 10 2004; Windows 11 withdraws it from background windows; and it never helped the performance counter anyway

- **Source:** <https://learn.microsoft.com/en-us/windows/win32/api/timeapi/nf-timeapi-timebeginperiod>
- **Quotes:** "Prior to Windows 10, version 2004, this function affects a global Windows setting. For all
  processes Windows uses the lowest value (that is, highest resolution) requested by any process. Starting
  with Windows 10, version 2004, this function no longer affects global timer resolution." — "Starting with
  Windows 11, if a window-owning process becomes fully occluded, minimized, or otherwise invisible or
  inaudible to the end user, Windows does not guarantee a higher resolution than the default system
  resolution." — and "Setting a higher resolution does not improve the accuracy of the high-resolution
  performance counter."
- **Confidence:** high.
- **Driver must confirm:** the Windows build (10 2004 vs 11 behaviour differ) and, empirically, that the
  recorder still meets its row-rate target with the game in the foreground and SimHub/other overlays
  running. The last quotation is the load-bearing one: raising timer resolution is *not* a fix for
  timestamp accuracy, only for wait granularity.

### C11 — A documented high-resolution wait primitive exists for exactly this job

- **Source:** <https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-createwaitabletimerexw>
- **Quote:** "**CREATE_WAITABLE_TIMER_HIGH_RESOLUTION** — 0x00000002 | Creates a high resolution timer. Use
  this value for time-critical situations when short expiration delays on the order of a few milliseconds
  are unacceptable. This value is supported in Windows 10, version 1803, and later."
- **Confidence:** high that the flag exists and is documented for millisecond-scale waits; **unverified**
  what jitter it achieves on the driver's machine with the game running — that must be measured.
- **Driver must confirm:** that the Windows build is 10 version 1803 or later (the documentation's own
  wording; no build number was verified and deliberately none is quoted), that
  `CreateWaitableTimerExW` returns a usable handle with the flag set rather than falling back, and the
  measured expiry-error distribution.

### C12 — MMCSS exists to give a media thread prioritised CPU

- **Source:** <https://learn.microsoft.com/en-us/windows/win32/procthread/multimedia-class-scheduler-service>
- **Quote:** "The Multimedia Class Scheduler service (MMCSS) enables multimedia applications to ensure that
  their time-sensitive processing receives prioritized access to CPU resources." — and "Each thread that is
  performing work related to a particular task calls the **AvSetMmMaxThreadCharacteristics** or
  **AvSetMmThreadCharacteristics** function to inform MMCSS that it is working on that task."
- **Confidence:** high for the mechanism; **low** for a quantified benefit in this workload (not testable
  here, and the game's own threads compete for the same CPUs).
- **Driver must confirm:** whether registering actually reduces missed polls; if it does not, drop it — a
  recorder must not steal CPU from the game it is measuring.

### C13 — Crystal tolerance is the dominant absolute error, and it is a *scale* error, not noise

- **Source:** <https://learn.microsoft.com/en-us/windows/win32/sysinfo/acquiring-high-resolution-time-stamps>
- **Quotes:** "Crystal oscillators that are used in personal computers and servers are typically
  manufactured with a frequency tolerance of ± 30 to 50 parts per million, and rarely, crystals can be off
  by as much as 500 ppm." — and Microsoft's table row "1 hour | ± 36 milliseconds" for ±10 ppm.
- **Confidence:** high for the tolerance range; **medium** that any given machine sits inside it.
- **Driver must confirm:** their machine's actual offset (§3.3). Consequence to accept now: at 50 ppm a 400 s
  lap measured by our clock is off by 20 ms, i.e. ~1.4 m of travel at 250 km/h. Lap times must therefore
  come from the sim, not from `t_s` (D5).

### C14 — QPC rollover is ≥100 years, so `int64` ticks are safe for any session

- **Source:** <https://learn.microsoft.com/en-us/windows/win32/sysinfo/acquiring-high-resolution-time-stamps>
- **Quote:** "**How often does QPC roll over?** — Not less than 100 years from the most recent system boot,
  and potentially longer based on the underlying hardware timer used. For most applications, rollover isn't
  a concern."
- **Confidence:** high.
- **Driver must confirm:** nothing; `numerics.py` §6 shows `int64` covering ≥12,000 years even at 24 MHz.

### C15 — `TimeSpan.TicksPerSecond` is 10,000,000 while `Stopwatch.Frequency` is machine-defined, so the usual conversion bug hides on 10 MHz machines

- **Sources:** <https://learn.microsoft.com/en-us/dotnet/api/system.timespan.tickspersecond>,
  <https://learn.microsoft.com/en-us/dotnet/api/system.diagnostics.stopwatch.frequency>
- **Quotes:** "public const long TicksPerSecond = 10000000;" — and "Gets the frequency of the timer as the
  number of ticks per second."
- **Confidence:** high for both facts; the bug is an inference from them, not a quotation.
- **Driver must confirm:** nothing — but any reviewer of the code should check that seconds are
  `ticks / (double)Stopwatch.Frequency` and never `ticks / (double)TimeSpan.TicksPerSecond`. On a 10 MHz
  machine the wrong formula agrees to the last bit; on a 3,125,000 Hz machine it is wrong by 3.2×.

---

## 2. The design this supports

Seven decisions follow from the claims; each cites the claims it needs. None of them depends on
knowledge of the `$pcars2$` layout, so they can be adopted before the field map of `ams2-shm.md` lands.

### D1 — What `t_s` is

> `t_s` = seconds on **one** monotonic session clock:
> `t_s = (Stopwatch.GetTimestamp() - t_origin) / (double)Stopwatch.Frequency`,
> where `t_origin` is taken at the first successful frame read of the session.

- One clock for the whole session, shared by every lap, every out-lap, every pause. Analysers derive
  a lap's local time by subtracting `t_s` of its first row; no second time base is ever written.
- `t_s` is non-decreasing (C3) and independent of wall-clock changes (C5), so an NTP step or a
  daylight-saving change cannot corrupt a lap file.
- It is written as decimal text with **6 fraction digits**, from the integer tick count (C15).
  Never through `float32`: at `t = 400 s` a float32 rounds to a 3.05e-5 s grid and past two hours to
  0.49 ms (`numerics.py` §1). That would not break a lap — it is still small against a 16.7 ms frame —
  but it silently discards the precision the rest of this document establishes, for no saving at all.
- It never comes from `DateTime` (C7), `Environment.TickCount` (C8), a file timestamp, or the game's
  own lap timer. The game's timer is a *different quantity* and is compared against, not conflated
  with, `t_s` (D5).
- `t_s` is the one column that can never legitimately be empty: a frame we could not date is a frame
  we did not read, and produces no row at all. This is compatible with the frame rule "a missing value
  is empty, never zero" without needing the empty case.

### D2 — How a sample is dated (the sandwich)

Each read is bracketed:

```
t0 = Stopwatch.GetTimestamp()        // before touching the shared block
copy the payload                    // whatever byte range ams2-shm.md's map says
t1 = Stopwatch.GetTimestamp()        // after the copy
```

and the row carries `t_s = (t0 + t1)/2 - t_origin` (in ticks, then to seconds), while the recorder
records the **interval** `[t0, t1]` for that row outside the canonical columns.

Why bracket at all: C4 says the precision of a stamp is `max(resolution, access time)` and that it is
an error to assume the stamp was taken at the beginning, middle or end of the call. Taking stamps on
both sides does not remove that uncertainty — it *bounds* it, and the bound is what gets written
down. The midpoint is a reporting convention that minimises the worst-case error; the honest part is
the recorded width, not the midpoint. The rule to hold to: **the reported time of a row must lie inside the measured
interval `[t0, t1]`, and no row may claim precision finer than that interval's width**.

### D3 — One row per distinct writer frame, not one row per poll

The canonical frame is specified at "~60 Hz". The only robust way to hit a writer's rate without
knowing it is to *poll faster than it and de-duplicate*:

- Poll period ≈ 1/4 to 1/8 of the expected writer period: **4 ms (250 Hz)** for an expected 60 Hz
  writer. Worst-case observation latency is then one poll period; it is a *systematic lag* (every row
  is at most one poll period late), not random noise, which matters for D5.
- Wait primitive: `CreateWaitableTimerExW` with `CREATE_WAITABLE_TIMER_HIGH_RESOLUTION` (C11) for the
  bulk of the wait, then a short spin on `GetTimestamp()` for the last fraction of a millisecond.
  *Do not* rely on `Thread.Sleep`/`Task.Delay` (C9), and do not call `timeBeginPeriod`: it does not
  improve the counter (C10) and costs system-wide power/scheduler behaviour (C10's last quotation).
- Emit a row only when the frame actually changed. The change test needs a marker; see the open
  dependency in §5 items 1–2; the measurement that closes them is §6 item 4. If no counter/checksum exists in the block, compare the consumed bytes and
  use a read-twice-and-compare to detect a torn write — but note that this is a *fallback with a cost
  in poll rate*, not an equivalent solution.
- With this discipline, a naive "sleep 1/60 s" loop is replaced by something whose worst error is
  known in advance, and the realised writer rate falls out of the recording instead of being assumed.

### D4 — Poll-rate arithmetic (the model, and the number that decides the design)

`numerics.py` §3 models the documented rule of C9 ("a request between one and two ticks waits
anywhere between one and two ticks") with the default tick documented in C10/C8 as 10–16 ms:

| default tick | a `Sleep(16.667 ms)` occupies | effective poll rate | rows in a 400 s lap | frames observed vs 24,000 |
|---|---|---|---|---|
| 10.0 ms | 2 ticks = 20.0 ms | 50.0 Hz | 20,000 | 83.3 % |
| 15.625 ms | 2 ticks = 31.25 ms | 32.0 Hz | 12,800 | 53.3 % |
| 16.0 ms | 2 ticks = 32.0 ms | 31.25 Hz | 12,500 | 52.1 % |

This is a model of the documented rule, not a measurement of Windows, and it is the reason not to
build the sampler on `Sleep`: a recorder that "samples at 60 Hz" this way silently halves its own
frame count, and a 25,000-row Nordschleife lap becomes a 12,800-row lap with 2.2 m between rows at
250 km/h (`numerics.py` §2). With C11's high-resolution timer and a 4 ms poll the row rate is set by
the writer, not by the timer, and the model's failure mode disappears.

### D5 — Lap time comes from the sim; `t_s` supplies order, intervals and interpolation

C13 makes the session clock a good *difference* clock with a *scale* error: a crystal at +50 ppm
stretches a 400 s lap to 400.020 s. Because the error is multiplicative, it cancels in differences of
similar intervals (a 1 s delta inside a lap is off by 50 µs; a 1 s difference between two laps by
50 µs) and shows up in absolute lap times (20 ms over a 400 s lap at 50 ppm, `numerics.py` §4). So:

- lap times, sector times and the validity of a lap come from the sim's own timing (which field that
  is, and in what unit, is the business of `ams2-shm.md` and `ams2-units-and-signs.md`);
- `t_s` is used for ordering, for row-to-row intervals, for gaps, and for interpolating a value at a
  given `lap_dist_m` — never for the published lap time;
- the two are reconciled once per lap: `t_s[last] - t_s[first]` should agree with the sim's lap time
  to within one sample period plus drift (±17 ms + ±20 ms for a 400 s lap). A larger disagreement is a
  bug signal about the lap trigger or the frame mapping, not a timing detail.

### D6 — Gaps, pauses and restarts are recorded, never smoothed

`t_s` keeps running across a pause, a menu, a pit stop or a session restart; the recorder never
rebases it. A gap shows up as a large Δ`t_s` between two consecutive rows with no rows in between:

- if `t_s[i] - t_s[i-1] > 3 × nominal frame period` (≈50 ms for a 60 Hz writer), record
  `gap_s = Δt_s` and `gap_frames_est = Δt_s / nominal_period` in the sidecar and mark the row that
  follows the gap;
- no interpolation across the gap, no duplicate `t_s`, no clamping;
- what a gap means for lap validity and out-laps is the contract of `ams2-lap-file-stress-test.md` and
  `secondmonitor-ams2-connector.md`, not this document's; the requirement here is only that the timing layer hands them an unambiguous, monotonic, gap-annotated series.

The reason for "never rebase": a rebase destroys the only invariant the whole file format can rely on
(C3, monotonicity), and it silently transforms a 90 s pause into a plausible-looking 16 ms step.

### D7 — What to log so that `t_s` stays defensible after the fact

Three things, none of them in the canonical columns:

1. **Session header** (once per session): `clock=qpc`, `stopwatch_frequency`,
   `is_high_resolution`, `qpf_pinvoke`, `access_ns_measured`, `poll_period_us`,
   `wait_primitive` (high-resolution waitable timer / spin / sleep), `mmcss` (task name or none),
   `windows_build`, `frame_marker` (counter / checksum / none), `writer_rate_hz_measured`,
   `t_origin_wall_utc` and `t_end_wall_utc` (`GetSystemTimePreciseAsFileTime`), `measured_ppm`.
2. **Per-row sidecar**: the raw `int64` tick value, the sandwich width in ticks, and the frame-marker
   value if one exists. 8 bytes/row of ticks is ~200 kB per 25,000-row lap — cheaper than re-driving
   the lap. It also makes the CSV's `t_s` verifiable by construction: if a conversion bug is ever
   found, the raw ticks are still there.
3. **Session statistics**: polls, rows emitted, duplicate polls, estimated missed frames, the Δt
   histogram (p50/p99/max), and the result of the monotonicity assertion.

The point is not bookkeeping for its own sake: the deliverable's whole claim about `t_s` is "here is
the interval it is inside, and here is how that is known". Without these three, `t_s` is an assertion.

---

## 3. Numeric budget (all figures from `numerics.py`)

### 3.1 Per-row timestamp

| term | value | source |
|---|---|---|
| tick size | `1 / Stopwatch.Frequency` — machine-specific (320 ns in Microsoft's example, 100 ns typical on 10 MHz) | C2 |
| QPC resolution guidance | 1 µs or better | C4 |
| access time | tens–hundreds of CPU cycles (TSC basis) up to 0.8–1.0 µs (platform timer basis) | C4 |
| stamp precision | `max(resolution, access time)`, unknown position inside the call | C4 |
| **per-row uncertainty used** | **≤ 1 µs**, plus the recorded sandwich width | C4, D2 |

One microsecond against a 16.667 ms sample period is 6×10⁻⁵ of a period: timestamping is *not* the
error term that matters. The terms that matter are the next two.

### 3.2 Per-row observation latency

≤ one poll period = 4 ms at 250 Hz (D3). Systematic (a lag), bounded, and recorded, versus the
16.7 ms sample quantum of the frame itself — so it cannot move a row by more than a quarter of a frame,
provided the poll period is kept well below the writer period.

### 3.3 Absolute scale error (crystal)

| offset | 60 s | 400 s lap | 600 s | 1 h |
|---|---|---|---|---|
| 10 ppm | 0.6 ms | 4 ms | 6 ms | 36 ms |
| 30 ppm | 1.8 ms | 12 ms | 18 ms | 108 ms |
| 50 ppm | 3.0 ms | 20 ms | 30 ms | 180 ms |

(`numerics.py` §4; tolerance range and Microsoft's own 1-hour/±36 ms figure from C13.)

At 250 km/h (69.4 m/s) the 50 ppm figure is 1.39 m of travel over a lap — the scale of error that
would make a "derived lap time" fiction if it were published as the lap time (D5).

### 3.4 Float representation

| `t` | float32 ULP | float64 ULP |
|---|---|---|
| 60 s | 3.815e-6 s | 7.1e-15 s |
| 400 s | 3.052e-5 s | 5.7e-14 s |
| 3600 s | 2.441e-4 s | 4.5e-13 s |
| 7200 s | 4.883e-4 s | 9.1e-13 s |

(`numerics.py` §1, IEEE-754 next-representable-value.) float64 is exact enough for days. float32's grid
reaches 0.49 ms at two hours — 1/34 of a 60 Hz frame, so nothing visibly breaks — but at 400 s it is
30 µs, i.e. 30× the 1 µs budget of §3.1, and at two hours it is 16× coarser again than that same 30 µs
grid, so a *within-lap* delta inherits a resolution that degrades with session length. Discarding precision costs nothing to avoid, which is why D1 fixes the storage rule.

### 3.5 Row-rate consequences

| writer rate | dt | rows in 400 s | spacing at 100 km/h | spacing at 250 km/h |
|---|---|---|---|---|
| 60 Hz | 16.667 ms | 24,000 | 0.463 m | 1.157 m |
| 32 Hz | 31.25 ms | 12,800 | 0.868 m | 2.170 m |
| 120 Hz | 8.333 ms | 48,000 | 0.231 m | 0.579 m |

(`numerics.py` §2.) A 20.8 km lap at 25,000 rows averages 0.832 m/row; at 60 Hz that is 416.7 s and a
179.7 km/h average, which is plausible for the Nordschleife. But nothing in this document *depends* on
the writer being 60 Hz — see §5 item 1.

## 4. Normative contract wording (proposed)

These are the sentences proposed for the frame-format specification. They are worded so that they
can be checked against a recording, and each names the claim it rests on.

1. `t_s` MUST be seconds on a single monotonic session clock derived from
   `Stopwatch.GetTimestamp() / Stopwatch.Frequency`. It MUST NOT be derived from `DateTime`,
   `Environment.TickCount`, file timestamps, or the game's own lap timer. *(C1, C2, C3, C5, C7, C8)*
2. `t_s` MUST be non-decreasing for the whole session. It MUST NOT be rebased, clamped, rounded to a
   grid, or reset at a lap boundary, pit stop, pause, or session restart. *(C3, D6)*
3. Implementations MUST write `t_s` as decimal text with at least 6 fraction digits, computed from a
   64-bit integer tick count, which MUST also be retained outside the frame table. No binary
   `float32` intermediate is permitted. *(C15, §3.4)*
4. The first row of a session MUST have `t_s = 0.000000`. Within a session, consecutive rows MUST
   have strictly increasing `t_s`. *(D1, D3)*
5. Every row MUST be inside a recorded observation interval `[t_before, t_after]`, and the recorder
   MUST NOT claim a row time more precise than that interval. *(C4, D2)*
6. The recorder MUST emit at most one row per distinct writer frame; a poll that observes an unchanged
   frame MUST NOT emit a row. *(D3)*
7. The session header MUST record the poll period, the measured writer frame rate, and whether a frame
   marker exists. If the measured rate is outside ±10 % of 60 Hz, or no frame marker exists, the file
   MUST NOT be described as "60 Hz sampling". *(C9, C10, C11, §6 item 4)*
8. A gap greater than 3 nominal frame periods MUST be recorded with `gap_s`; rows MUST NOT be
   interpolated across it and no row MUST carry a fabricated `t_s`. *(D6)*
9. Lap times MUST come from the sim's own lap timing where it exists. Any lap time computed from
   `t_s` MUST be labelled as derived, and MUST NOT be presented as the official time. *(C13, D5)*
10. `t_s` MUST be present in every row. If no frame can be read, no row is written; an empty `t_s` is
    not a legal encoding of a failed read. *(D1)*

---

## 5. What could **not** be verified

Stated plainly, because several of these are load-bearing and only a real recording settles them.

1. **AMS2's actual shared-memory write cadence, and whether every write changes the payload.** No
   Windows, no AMS2, no SimHub were available; nothing on the test machine can observe the writer.
   Consequence: the "~60 Hz" of the frame spec is, from this document's side, an *unverified assumption*. The design in D3 is
   built so that the realised rate is measured rather than assumed, but whether it is 60 Hz, 50 Hz or
   one-per-physics-tick is **unverified**.
   A web search surfaced two *conflicting* third-party statements — an excerpt attributed to the
   official Project CARS forum saying the older `$pcars$` block is "updated every render frame, so this
   really depends on your user settings", and a vendor documentation page asserting 200 Hz for AMS2.
   The forum host did not respond on 2026-11-28 (`curl` connection timeout), so the statement could not
   be read in context, and a vendor page is not a primary source for the game's behaviour. Neither is
   used as a claim anywhere above; they are recorded here only as evidence that the number is genuinely
   unsettled and must be measured (§6 item 4).
2. **Whether `$pcars2$` contains a frame counter, sequence number, or checksum** usable as the change
   marker of D3. That is for the field map of `ams2-shm.md` to answer; it was not attempted here. If
   no marker exists, the fallback (byte comparison + read-twice) is a design, not a verified equivalent.
3. **Any measured number for Windows jitter** with the game running: poll-interval distribution,
   worst-case latency, lost polls under load. The model in §2 (D4) is arithmetic over a documented rule, not
   a measurement. **Unverified until the driver measures it.**
4. **The jitter achievable by `CREATE_WAITABLE_TIMER_HIGH_RESOLUTION`** on the driver's machine. The
   documentation (C11) states the flag exists and is intended for "a few milliseconds" waits; it states
   no accuracy figure. Unverified.
5. **`PeriodicTimer`'s resolution.** The class documentation was fetched; it documents the API and that
   the timer "is intended to be used only by a single consumer at a time", but no resolution
   guarantee could be found. Treated as unknown, hence not used in the design.
6. **The driver's machine constants**: `Stopwatch.Frequency`, `IsHighResolution`, the access time of
   `GetTimestamp`, the crystal's actual ppm, the Windows build. Each is documented as variable; all are
   unverified here and are logged per session instead (D7).
7. **Whether `t_s` from our clock agrees with AMS2's own lap timing** — i.e. whether the sim's lap
   boundary coincides with a frame we can see, and with what lag. Only a recording with a known lap
   time can answer it; D5 gives the test and the tolerance, not the answer.
8. **Whether 60 Hz is sufficient for the intended analyses.** That is an analysis requirement (the
   curvature work of `corner-numbering.md`, tyre-temperature gradients), not a documented fact, and it
   was not tested.
9. **Thread quantum, priority boosting, and the real effect of MMCSS** in this workload. No primary
   source on scheduler quanta was fetched, so no claim is made about them; C12 is
   mechanism-only, and its benefit is unverified.
10. **Whether an elevated/admin process or a different session is ever required** to read the section.
    That is a shared-memory-access question, not a timing one, and outside this document.

---

## 6. What the driver must measure (checklist)

Each item is one measurement, with the number it produces and the claim it closes. Nothing here needs
the recorder to be finished — items 1–2, 5 can be a 30-line console program.

1. **Clock identity.** Log `Stopwatch.Frequency`, `Stopwatch.IsHighResolution`, and
   `QueryPerformanceFrequency` via P/Invoke. Assert equality and `IsHighResolution`. Closes C1, C2,
   §5 item 6.
2. **Access time.** Time 10⁶ `GetTimestamp()` calls with the game running; report ns/call. That number
   replaces Microsoft's 0.8–1.0 µs in the budget. Closes C4.
3. **Soak.** 10 minutes of polling, log `t_s`: assert monotonicity, print the Δt histogram
   (p50/p99/max), count polls. Closes C3, §5 item 3 for that machine.
4. **Writer rate and marker.** Compare polls against changed frames: report the implied writer rate
   and whether a change marker exists. This is the one measurement that decides whether the frame
   format is "60 Hz" at all (§5 items 1–2, contract item 7).
5. **Crystal offset.** `GetSystemTimePreciseAsFileTime` + `GetTimestamp` at the start and end of a
   session of at least an hour; `ppm = (Δwall / Δqpc − 1) × 10⁶`. Expect 30–50 (C13); use it to
   compute the per-lap budget from §3.3 instead of the worst case.
6. **Rate under load.** Repeat item 3 with the game in the foreground, and with SimHub plus any
   overlays running. If the row rate target is not met, that is a finding about the machine, not a
   licence to interpolate (contract item 8).
7. **Reconciliation.** On one flying lap, compare `t_s[last] − t_s[first]` with the sim's reported lap
   time. Agreement within one sample period plus drift (±17 ms + ±20 ms at 400 s) validates the frame
   mapping end to end; a larger difference invalidates either the lap trigger (`secondmonitor-ams2-connector.md`) or the mapping (`ams2-shm.md`)
   before any analysis trusts the file.

---

## 7. Reference sketch (uncompiled — no .NET runtime was available)

Shown for the shape of the loop, not as tested code. It is deliberately short on the parts other
documents own (the byte range, the payload type).

```csharp
// Per session, once:
long origin = Stopwatch.GetTimestamp();
double tickToSec = 1.0 / Stopwatch.Frequency;      // C2, C15  (never TimeSpan.TicksPerSecond)
// header: Stopwatch.Frequency, Stopwatch.IsHighResolution, measured access ns, poll period,
//         wait primitive, frame marker kind, GetSystemTimePreciseAsFileTime anchors   (D7)

var timer = CreateWaitableTimerExW(IntPtr.Zero, null,
                CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS);   // C11

long pollTicks = (long)(0.004 / tickToSec);        // 4 ms -> 250 Hz for an expected 60 Hz writer (D3)
byte[] prev = new byte[N];                         // N = size fixed by ams2-shm.md's map
long next = Stopwatch.GetTimestamp();

while (running)
{
    // wait the bulk of the interval, spin the last ~0.5 ms
    long now = Stopwatch.GetTimestamp();
    if ((next - now) * tickToSec > 0.0005) { SetWaitableTimer(timer, next, ...); WaitForSingleObject(timer, ...); }
    while (Stopwatch.GetTimestamp() < next) { /* spin */ }
    next += pollTicks;

    long t0 = Stopwatch.GetTimestamp();             // D2 sandwich
    bool torn = !TryCopyPayload(cur, prev);         // read twice and compare (fallback, §5 item 2)
    long t1 = Stopwatch.GetTimestamp();
    if (torn || SameAsPrevious(cur)) continue;      // D3: one row per distinct frame

    double t_s = ((t0 + t1) * 0.5 - origin) * tickToSec;   // report with the [t0,t1] width (D2)
    EmitRow(t_s, /* canonical columns come from the payload mapping */);
    Swap(ref cur, ref prev);
}
```

Two things are intentionally absent: no `DateTime`, and no `Sleep(16)`. Those two omissions are the
whole point of the document.

---

## 8. Sources actually fetched (2026-11-28)

Fetched copies (Microsoft Learn "markdown" variant) are in `sources/`.

| # | URL | used for |
|---|---|---|
| 1 | <https://learn.microsoft.com/en-us/windows/win32/sysinfo/acquiring-high-resolution-time-stamps> | C3, C4, C5, C13, C14 |
| 2 | <https://learn.microsoft.com/en-us/windows/win32/api/profileapi/nf-profileapi-queryperformancecounter> | C4 (resolution statement) |
| 3 | <https://learn.microsoft.com/en-us/windows/win32/api/profileapi/nf-profileapi-queryperformancefrequency> | C2 |
| 4 | <https://learn.microsoft.com/en-us/windows/win32/api/sysinfoapi/nf-sysinfoapi-getsystemtimepreciseasfiletime> | C6 |
| 5 | <https://learn.microsoft.com/en-us/windows/win32/api/sysinfoapi/nf-sysinfoapi-gettickcount64> | C8 |
| 6 | <https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-sleep> | C9 |
| 7 | <https://learn.microsoft.com/en-us/windows/win32/api/timeapi/nf-timeapi-timebeginperiod> | C10 |
| 8 | <https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-createwaitabletimerexw> | C11 |
| 9 | <https://learn.microsoft.com/en-us/windows/win32/procthread/multimedia-class-scheduler-service> | C12 |
| 10 | <https://learn.microsoft.com/en-us/dotnet/api/system.diagnostics.stopwatch> | C1 |
| 11 | <https://learn.microsoft.com/en-us/dotnet/api/system.diagnostics.stopwatch.frequency> | C15 |
| 12 | <https://learn.microsoft.com/en-us/dotnet/api/system.diagnostics.stopwatch.ishighresolution> | C1 (fallback branch) |
| 13 | <https://learn.microsoft.com/en-us/dotnet/api/system.diagnostics.stopwatch.elapsedticks> | C15 context |
| 14 | <https://learn.microsoft.com/en-us/dotnet/api/system.diagnostics.stopwatch.gettimestamp> | C1 |
| 15 | <https://learn.microsoft.com/en-us/dotnet/api/system.datetime.now> | C7 |
| 16 | <https://learn.microsoft.com/en-us/dotnet/api/system.environment.tickcount> | C8 |
| 17 | <https://learn.microsoft.com/en-us/dotnet/api/system.threading.thread.sleep> | C9 |
| 18 | <https://learn.microsoft.com/en-us/dotnet/api/system.threading.periodictimer> | §5 item 5 |
| 19 | <https://learn.microsoft.com/en-us/dotnet/api/system.timespan.tickspersecond> | C15 |
