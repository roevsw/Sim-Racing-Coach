# 08. The Report

The Report is the page you read first after a drive. It lists every lap with its time and how far off your best it was, says in one line what happened on each lap, and then takes one lap apart: which corners cost you the time, what you did differently in them, and what your ideal lap would have been. This chapter explains every part of it and what each number means.

![The Report tab.](../../media/report.png)

*The Report tab.*

The picture is the top half of the Report of a drive: the all-time best line and the drive's details, the lap table, and the start of the section about where the time went on one lap — the findings for that lap and the sentence that adds up.

![Report: where the time went on one lap — the findings, the sentence that adds up, the three corners that cost most, the ideal lap and the opened corner table.](../images/08-corners.png)

*Report: where the time went on one lap — the findings, the sentence that adds up, the three corners that cost most, the ideal lap and the opened corner table.*

## Save the Report as one file

Under the line with the drive's date and car, at the top of the Report, is **Save this report as one file**. Click it and the browser saves one `.html` file, named after the drive and the lap — for example `sim-coach-report-2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2-lap-7.html`. That is the lap the page is showing: the slowest valid timed lap when you opened the Report without picking one, or the lap you clicked.

The file holds the whole report in itself: a sentence saying which drive and which lap it is, the best lap and the ideal lap (labelled estimated), the tips, every lap with the best lap marked and its gap to it, the corners that cost most for the lap in view, and the speed, throttle and brake chart of the best lap. Its stylesheet, its colours and its drawing are inside the file; it has no address to the app and no link to anything, so it opens on any phone or computer with no connection and reads the same.

The file carries the app's three colour modes: the three squares in the top right switch between white, light grey and dark. Where the browser lets a saved file keep a setting, the mode you chose is remembered the next time you open it; where it does not, the file opens in white and the squares still work for as long as the page is open.

The file is saved by your browser, where you choose; Sim Coach sends nothing anywhere. The drive report on the second screen (chapter 11) has the same link, **save this report as one file**, and saves the same file for a phone. A drive with no slower timed lap still saves: the file says so where the corners would be, and the laps, the ideal lap and the chart are there as always.

## The top of the Report

Everything above the lap table is a short line or two about the drive you have open. Read them once; they tell you what the numbers below are being compared with. From the top, directly under the tabs: the all-time best line, the line saying which lap time you are reading, then the grey line with the drive's details and any notes under it. Each is described below.

### The drive's details

One grey line carries the drive's date and time as recorded, the car, the game, and the number of the reference lap, in this order:

`2026-11-29T16:03:00Z · Formula HiTech Gen1 · AMS2 · reference lap 12 · ← this run`. The last item is a link: `← this run` takes you back to the front page of this window.

### The reference lap

`reference lap 12` names the lap every other lap is measured against: the quickest complete timed lap the game did not invalidate, measured with any pause inside the lap taken out. The reference lap's own row in the table reads `+0.000` against itself, and it is where the corner work starts — the corners are found on the reference lap, so corner number 3 is the same corner on every lap of the drive.

A drive with no such lap falls back to its quickest complete lap that is not an in-lap, and then to its quickest complete lap of any kind, so the reference can be an out-lap when that is all there is. The `★`, which answers a different question, is then empty: it is only ever given to a valid timed lap. And a drive in which the recording stood still or jumped inside every lap has no reference: the details line reads `reference lap —`, and a note says `no complete lap to use as a reference` with the technical reason in brackets.

### The all-time best line

When Sim Coach knows an all-time best for this car, this track and this layout, a line appears under the tabs:

`★★ all-time best 1:45.957, 29 Nov 16:03 lap 8 · dry · compare all conditions`. In order, the line gives:

* the best lap ever recorded in this car, track and layout, as a lap time;
* the date it was driven, as a link — click it and that lap's Report opens;
* `lap 8`, the lap in its own drive;
* the weather the lap was recorded in — `dry`, `damp`, `wet`, `snow`, `mixed` or `unknown`;
* a switch that widens or narrows the comparison.

The switch is worth knowing. Sim Coach keeps an all-time best per car, track, layout, weather and temperature band, so by default the line names a lap driven in the same conditions as yours. Click `compare all conditions` and the app looks at every condition instead; the link then reads `same conditions only` and clicking it puts you back.

If the two sides' weather cannot be compared, the line says so in brackets after the lap number: `conditions unknown` when either side never reported any weather, or `different conditions` when both are known and they differ. In that case the weather word is left out, so that one line never names a weather and denies the comparison at the same time.

### Which lap time you are reading

A drive recorded from Automobilista 2's shared memory carries the game's own lap time beside Sim Coach's measurement. The two are close but not identical, so the Report tells you which one each row shows:

`Lap times — lap 3: the game’s own time; lap 4: the app’s measurement (the game said lap 4 41.512 s); lap 5: the app’s measurement (the game gave none).`. The rule behind it:

* where the game's time agrees with the app's measurement to within half a second, the game's time is the time on every page, and the app's own measurement is kept beside it;
* where the two disagree by more than that, the app's measurement is the time, and the game's number is still written beside it;
* a lap the game never gave a time for shows the app's measurement, and the line says the game gave none.

The line appears only when the drive has at least one lap with a game time in it. A drive recorded through SimHub, or one recorded before the app kept the game's time, shows no such line at all.

### The notes

A drive can bring one or more grey lines under the details. They are the app saying something about the drive as a whole rather than about a lap. Two of them you may meet:

* a line about corner names. On a track Sim Coach has no corner-name table for, it reads `corner names: no corner-name table is anchored on AMS2/Manual Ring/GP; known: …` and then a technical list of the tracks it can name. The corners on this Report are then numbered `T1`, `T2` and so on. The corner breakdown on the Graphs tab (chapter 09) uses the same numbers; only the Graphs tab's jump buttons are then named after the detected stretches of the track, `S01`, `S02` and so on.
* a line saying the recording is not whole: `the stream is damaged after 1234.567 s: 123,456 rows read, 22,139,763 bytes unreadable — a gzip member starts at byte 98,765,432 of 120,905,195 and cannot be inflated. The 14 lap(s) here come from the recorded lap list.`. In plain words: part of the raw recording could not be read, and the laps you see were taken from the drive's own lap list instead. Read the laps, but treat the fine detail with care.



## Tips

Above the lap table stand up to three tips: what to do differently, at which corner, what it cost and on which laps, for example `Brake earlier at Eschbach 1 and release the pedal smoothly. (0.19 s · lap 6)`. They are worked out on your PC from the mistakes already found in the drive, by fixed rules, so the same drive always gives the same tips. Only findings the app is fairly sure of, and that cost more than 0.02 s, become a tip. A drive without one shows no tips at all.

A tip names a mistake the app recognised. Time can also be lost without one: the table **Every corner on this lap** has every corner, and the largest loss there need not have a tip.

Click a corner's name in **Every corner on this lap** and the same place shows one sentence for that corner, or `nothing clear at this corner in this drive.` **hide tips** removes the whole part, and **show tips** brings it back.

## The lap table

The first block is a table headed `Laps` with the columns `lap`, `type`, `time`, `vs best`, `vs all-time best`, `validity` and `what happened`. There is one row per lap the drive recorded, newest first.

Every row is a lap the recording lists — including a lap whose file could not be read, which gets a row of its own rather than a gap in the table.

### lap

The lap's number. Click it and the Report rebuilds with that lap in the lower half, so you can inspect any lap of the drive without leaving the tab. A row that has nothing to open — a lap with no file — shows a plain number that is not a link.

A `★` after the number marks the lap to chase: the best valid timed lap of the drive. It is the same star the tick boxes carry on Graphs and Lines.

### type

`timed`, `out`, `in` or `link`. A timed lap is a lap Sim Coach times and counts. An out-lap starts in the pits and an in-lap ends there; neither is compared with a timed lap, because both include the pit lane. A link is the road from the finish to the start on a layout where they are two places (chapter 05); it is not a lap and is never compared.

### time

The lap time in seconds, to the thousandth. This is the recorded lap time — the number History prints too.

Where the lap's own recorded rows say something different, a grey note sits under the number rather than being added to it. A lap whose recording stood still for a while reads, say, `the recording paused for 16.8 s inside this lap` underneath, and the number above stays the lap time. The same happens for a lap cut short by a restart: the note says how much of the lap the rows hold.

### vs best

The gap to the reference lap, in seconds, signed: `+0.412` means four hundred and twelve thousandths slower than the reference, `-0.031` means quicker than it, and `+0.000` is the reference lap itself.

Two things are worth knowing about this column. It is measured on the recorded rows' own clock, with any pause inside the lap taken out, which is the only clock that can be lined up with distance — so a lap with a pause can read a gap that does not follow from the two lap times beside it, and the note under the time says so. And an out-lap or an in-lap has no gap at all: its cell reads `—`.

There is no gap anywhere in the column until the drive has a valid timed lap: every cell reads `—`.

### vs all-time best

The gap to the best lap ever recorded in this car, track and layout, on the same clock and by the same rule as `vs best`, so the two columns subtract. A lap that beat the all-time best reads a negative number followed by `PB`, and so does the lap that holds it, which reads `+0.000 PB`. A lap with nothing to compare — an out-lap, a lap with no rows, a part lap — reads `—` rather than zero.

Where a comparison is withheld, the dash carries its reason in brackets, so a dash is never mistaken for an unreadable lap. Where a lap's conditions differ from the record's, the cell says so in grey after the number.

### validity

`valid`, or the reason the lap does not count. The reasons read as sentences, not codes:

* `valid`;
* `invalid – track limits`;
* `invalid – crashed (inferred)`;
* `invalid – crashed, restarted`;
* `invalid – restart`;
* `invalid – pit entry`, `invalid – pit exit`, `invalid – warm-up / out-lap`;
* `invalid – the game invalidated this lap`;
* `invalid – paused (the recording stood still for 171 s)`;
* `validity not known`, for a lap nothing states the game's verdict about;
* `not a lap – from the finish to the start`, for a link.

A lap whose file could not be read still shows its own validity here; the `what happened` column says that the file could not be used. Only a lap file that the drive's own lap list does not name at all gets `unreadable` in this column.

The same sentence is printed by History and by every other page, because all of them ask one place for it. So an invalid lap reads the same wherever you meet it.

### what happened

One line about the lap. It can be:

* the one sentence explaining why the lap is not a normal timed lap — the same sentence the Session tab's `why` column prints for a valid lap;
* when there is nothing to explain, the findings of the lap, worst first, at most three, with the app's confidence in front: `high ran wide at Roggia`, `medium locked a wheel at 2151 m`. On a lap whose validity column gives a reason, the findings are listed in track order instead, and `+4 more` says how many did not fit;
* for a lap whose file holds nothing the app can use, `the file holds no usable rows, so nothing is compared for it`, after the lap's own sentence when it has one;
* for a lap file the lap list does not name, `could not be read —` and the app's sentence about the file, with the number of rows in it.

The words for a finding are yours, not the detector's: `ran wide`, `cut in`, `understeered`, `slid`, `locked a wheel`, `spun a wheel`, `braked late`, `braked early`, `shifted early`, `held a gear too long`, `overlapped throttle and brake`, `sawed at the wheel`, `coasted before braking`, `coasted before the throttle`, `ran a slow apex`, `spiked the brake`, `crashed`.

`high`, `medium` and `low` say how sure the app is; a finding it is not sure about is still shown here, and the list further down this page uses only the confident ones.

A finding is only shown when it is worth a line. An offset from the clean lap's line appears only when it cost time; a lock-up or a spin appears even at zero cost, because its proof is not a time difference.

### Rows you may see at the edges

* **An out-lap or in-lap** keeps its row and shows `—` for every gap. It is usually valid, though a pit lap can still be refused — `invalid – pit exit` or `invalid – pit entry`.
* **A link** keeps its row, greyed, with `—` for every gap and nothing in the last column. Its number opens one sentence: there is nothing to compare it with.
* **An invalid lap** keeps its row, greyed, with its reason in the validity column. It is not removed by the app unless you press Hide invalid.
* **A lap with no file** gets a row with its recorded time (`—` when none was recorded), `—` in both gap columns, and the app's sentence in `what happened` — usually `no rows on disk for this lap: the recorded verdict is reported and nothing is compared`. Its lap number is not a link.
* **A lap whose file could not be read** gets a row with its own validity and, in the last column, `the file holds no usable rows, so nothing is compared for it`. Only a lap file the lap list does not name reads `unreadable` in the validity column.

## Where the time went

Under the lap table the Report takes one lap apart. The heading names both laps: `Where the time went — lap 1 vs lap 2`, and the first of the two is the lap being inspected.

### Which lap is inspected

When you open the Report without choosing a lap, the app inspects the slowest valid timed lap, and says so: `the slowest valid timed lap; click a lap number above to inspect another.`. That is deliberate — the most useful lap to read is your worst clean one, not a crash and not the best.

Click any lap number in the table to inspect that lap instead. If you click the reference lap's number, the lower half has nothing to compare it with and says `No corner analysis for this lap.`

### What happened on this lap

Then comes a short list under the words `What happened on this lap:`, with one bullet per finding. A bullet is the finding in bold, then the app's plain-English cause, then what it cost in brackets:

`Ran wide at Bergwerk — 3.4 m outside the clean lap's line from 13292 to 13322 m (mean 3.3 m): the line ran wide (+0.09 s)`

Only the confident findings are listed — `high` and `medium`, never `low` — and never more than four. They are the ones worth reading before you look at any table.

The cost in brackets is the time the finding accounts for, measured between the same two places on both laps. On a lap whose validity column gives a reason, or whose recording stood still or jumped, the costs are left out of this list, the findings come in track order, and a sentence says so.

### The sentence that adds up

Under the list of findings (or under the grey notes below the heading, when there are no confident findings) comes a sentence with three numbers:

`Lap 1 is +0.873 s against lap 2: +0.921 s inside the corners and -0.048 s on the straights between them · the two add up to the lap (residual 0.0 s)`. It says:

* how much slower (or quicker) the inspected lap was than the reference lap, over the part of the lap both laps recorded;
* how much of that was lost inside the corners;
* how much was lost on the straights between them — including the run out of a corner and the two ends of the lap;
* how far the two add up. `residual 0.0 s` is the arithmetic checking itself: the corner losses and the straights account for the whole gap.

This is the sentence to trust when a single corner looks wrong: if the corners and the straights add up to the lap, no time has been lost in the arithmetic.

### The corners that cost most

Under the sentence there is a numbered list of three corners, worst first:

`1. T1 (108 m): +0.214 s in the corner — brakes 12 m later; apex 4 km/h slower`. Each line gives the corner, where it is on the lap in metres, how much time it cost in the corner itself, and then what the app measured as different. When the run out of the corner also cost or gained time, that amount follows the corner's own, for example `+0.214 s in the corner, +0.041 s on the way out`.



The three are chosen by the time they cost, counting the run out of the corner as well as the corner itself. The same list, with the same order, opens the Lines tab on its worst corner.

### Measured against this drive, or the all-time best

When the drive has an all-time best, a line under the list lets you change what the corners are measured against:

`measured against: ★ this drive · ★★ all-time best (PB 1:45.957, 29 Nov 16:03)`. One of the two is in bold — the one in use — and the other is a link. Clicking it rebuilds the page measured against the other lap, and the corners are then the corners where you lost time to the best lap ever driven in this car, track and layout rather than to your own best of the day.

When the comparison is against a lap from another drive, the list may be replaced by a sentence saying why it cannot be made, and the corners measured against your own drive are shown instead.

A friend's lap chosen as the reference on the Graphs or Lines tab (chapter 07) is not used by the Report: the Report's reference lap and this switch stay as they are, measured against your own drive and the all-time best.

### The ideal lap

Under the corners, the Report quotes the drive's ideal lap:

`your ideal lap is 1:42.013 — estimated from the best of each 200 m sector, 172 of 172, across 3 drives (41 laps); it is not a lap you drove; your best lap is 1:42.640, so 0.627 s is there`. Read it in three parts:

* the number, and what it is made of: the quickest 200 m sector of the track, taken from every lap that may be compared with this drive, added up;
* `it is not a lap you drove` — nobody has driven this lap; it is a sum of pieces of other laps;
* what it is worth: how much quicker it is than your own best lap, or how much your best lap has given away.

The section may also say `… of 172` with fewer than 172 sectors used: then some sectors of the track were never measured. The app still quotes the sum it has, and the sentence says it is not a whole lap. If the sectors do not add up to something the evidence supports, the line begins `your ideal lap cannot be quoted:` and gives the reason. Chapter 07 explains where the sector grid that the sum is built from can be seen.

## Every corner on this lap

The last block is folded away. Its summary reads `every corner on this lap (73), worst first`, and clicking it opens the full table. The three corners above are the message; this table is for the corner you want to check.

### The columns

`corner`, `at`, `in corner`, `after`, `brake`, `apex`, `exit`, `what was done differently`.

* **corner** — the corner's name where the track is named (`Hatzenbach`), otherwise its number (`T14`), followed in grey by the detected stretch of the track it lies in (`S03`) when there is one.
* **at** — where the corner is, in metres from the start line. For a named corner this is the distance the name stands for, not where this lap happened to start turning in.
* **in corner** — the time lost inside the corner itself, signed.
* **after** — the time lost on the way out of the corner, up to the next one.
* **brake** — where this lap's braking began for the corner, in metres, inside the corner's own braking zone.
* **apex** — this lap's lowest speed through the corner, in km/h.
* **exit** — this lap's speed at the corner's exit, in km/h.
* **what was done differently** — the differences the app measured, in plain words.

Only differences big enough to matter are named: a gear or more at the apex, five metres or more at the braking point, three km/h or more at the apex or the exit. So an empty last column means you did this corner the same way as the reference, not that the app found nothing to say.

The words you will meet in that column are:

* `1 gear lower at the apex`, `2 gears higher at the apex`;
* `in neutral at the apex` — this lap was out of gear at the apex where the reference was in gear; the brief zero during a gear change is read through first and does not cause this;
* `brakes 12 m later`, `brakes 8 m earlier`;
* `apex 4 km/h faster`, `apex 6 km/h slower`;
* `exit 3 km/h faster`, `exit 5 km/h slower`;
* `never got back on the throttle`.

### The dash in the brake column

A `—` in the brake column is not a missing number. The note at the foot of the table says exactly what it means: `“—” in the brake column: no brake application of this lap inside the best lap's braking zone — the corner was taken on a lift, or the pedal was already down before the best lap turned in.`.

In other words: you got through that corner without braking inside the zone where the reference lap brakes. That is usually a good sign in a fast corner and a sign of a lift in a slow one.

### Why a corner is called T4, or Hatzenbach

Sim Coach names corners only where it has a corner-name table for the game, track and layout. There are tables for three tracks: Imola, Monza and the Nordschleife 24-hour layout. On any other track every corner is a number: `T1`, `T2`, and so on, in the order they are met on the lap.

A named corner keeps its name at its own place on the track, which is why the `at` column of a named corner can differ by a few metres from where this lap turned in.

## Reading the Report in practice

A way through the page that works:

1. Read the `validity` column first. A lap that is not valid is practice, not pace, and the corner numbers of an invalid lap are shown so the lap can be read but are not numbers to chase.
2. Look at `what happened` for each lap you would have called clean. A `high` finding on a lap you thought was tidy is the most useful line on the page.
3. Read `vs best` on your slowest valid lap. That is the lap the lower half of the page already has open.
4. Read the sentence that adds up: it separates the time you lost in the corners from the time you lost on the straights. If most of the gap is on the straights, no corner is your problem.
5. Work the three ranked corners, worst first. Each line names the corner, what it cost and what was different.
6. Open `every corner on this lap` only when you want to check one corner. The three above it are the coaching.

## When the Report cannot show something

* `No timed lap to compare against the best yet.` — the drive has no valid timed lap other than the reference, so there is nothing to take apart. The lap table above is still complete.
* `an out- or in-lap is not compared corner by corner: it includes the pit lane, which no flying lap has` — you clicked the number of an out-lap or an in-lap. The lap table still shows it.
* `lap 7: invalid – pit entry. Its corners are shown so the lap can be read, but the lap is not pace: do not chase these numbers.` — you clicked an invalid lap on purpose; the lap's own validity sentence stands after its number. The corners are there; the advice is not to copy them.


* `lap 7 could not be read` — and the app's sentence about the file. `Nothing is compared for it; the other laps above are untouched.`.
* `No corner analysis for this lap.` — no corner comparison was made for this lap: it is the reference lap itself, or the recording stood still or jumped inside it, or the comparison failed, in which case a technical reason follows the sentence.
* `The recording stalled or jumped inside this lap, so the time costs are not meaningful; the findings are in track order.` — the findings of this lap are listed in track order instead of by cost, and without their costs. Read them as places to look at, not as a ranking.

* `the numbers on this page are the stored ones — the background pass is updating this drive` — the drive's analysis is being rebuilt. Read it, then come back for the rebuilt numbers.
* `the analysis failed (…) — the laps are listed from session.json and nothing is claimed about their corners` — the app could not make the analysis at all. The lap table is still there, from the drive's own record; the corner work is not. The brackets hold the technical detail of the failure, which is worth copying into a problem report.

None of these means your drive is lost. They mean the Report has nothing to say about a part of it, and says so in words rather than by leaving a blank.
