# The overlay's formulas — what each form means, and what it does with no value

The Dash Studio overlays in `simhub/overlay/` are JSON whose visible behaviour is a set of strings
that SimHub evaluates. This page is the catalogue of those strings: the forms the files are written
in, what the driver sees for each, and — the part that v0.4.0 got wrong twice — what happens when the
value the formula reads is not there.

The catalogue is not prose alone. Every form below is a function in `tools/overlay/formulas.py`, every
row of the table is a test case in `tests/test_overlay_expressions.py`, and the dialect those tests
evaluate the formulas with is `tools/overlay/ncalc.py`:

```
python -m pytest tests/test_overlay_expressions.py        # what every formula in every file shows
python tools/overlay/ncalc.py --check "simhub/overlay/Sim Coach overlay.djson"   # the same, printed for reading
python tools/overlay/ncalc.py "if(isnull([SimCoachOverlay.BrakeInM]), null, format(round([SimCoachOverlay.BrakeInM], 0), '0') + ' m')"
```

# 1. The three rules the rig paid for

**v0.4.0's two defects, and the state that hid them.** Both were in an element whose value was not
there yet, which is the one state nobody photographs on the rig:

| the file said | what it meant | why it looked right | the fix |
| --- | --- | --- | --- |
| `isnull([BrakeInM], null)` bound to **Visible** | the *value*, not a yes or a no | with a distance present it is a number, and a number reads as "show" | `!isnull([BrakeInM])` |
| `if([CornerDirection] = 'L', '◄', '►')` | always `►` | a left-hander does draw an arrow | `[CornerDirection] = 'left'` |

The first is the whole reason `isnull` has to be read carefully: **one argument asks, two arguments
replace.** `isnull(x)` is a yes/no — "is this unknown?". `isnull(x, fallback)` is a coalesce — "this,
or else that". They look like the same function and mean different things, and both are in the shipped
files, correctly, in different places:

```
isnull([DataCorePlugin.GameData.NewData.SpeedKmh], null)    -- a value: the speed, or nothing
!isnull([SimCoachOverlay.BrakeInM])                         -- a yes/no: is there a distance?
```

**The second rule: numbers are null when unknown, words are the word `unknown`.** The plugin decides
which, before the overlay ever sees it (`simhub/OverlaySnapshot.cs`, `simhub/OverlayText.cs`):

* `Number()`, `Whole()` and `Flag()` return `null` when Sim Coach has nothing — those are the values
  tested with `!isnull([X])`;
* `Word()` returns `OverlayText.Unknown`, the string `"unknown"`, and **never a null** — so `!isnull`
  on a word is always true, and the word's presence test is the sentinel comparison:
  `isnull([X], 'unknown') != 'unknown'`.

Bind `!isnull` to a word's `Visible` and the element is drawn for ever, saying `unknown` in the middle
of the screen. That is the third defect waiting to happen, and nothing in the file says which kind of
value a name is — which is why `tools/overlay/samples.py` records the kind of every name the plugin
publishes, and the test checks that list against the C# `Attach(...)` calls.

**The third rule: a word is compared with the word that arrives.** `analysis/names.py` normalises a
corner table's handedness to `"left"` or `"right"` (`_direction`: `if text in {"l", "left"} return
"left"`), and `core/overlay_feed.py` sends that field as `direction`. The arrow compares `'left'`.

# 2. The dialect

`tools/overlay/ncalc.py` reads the subset of SimHub's NCalc the overlays use. It is not SimHub's
NCalc; it is written from the shipped files and from the expressions in the driver's own SimHub 9.13
overlay (its sources came from the driver as a zip with `simhub-kit/` inside it, and the SimHUD
`.djson` beside it).

| in the dialect | meaning |
| --- | --- |
| `[Name.With.Dots]` | one value, as the dashboard names it: `[SimCoachOverlay.DeltaBest]`, `[DataCorePlugin.GameData.NewData.Gear]` |
| `'text'` | a string; no escape for an apostrophe, and none is needed |
| `true` `false` `null` | the three constants |
| `+ - * / %` | arithmetic; `+` joins only when the left side is a string — see the rule below |
| `= == != <> < <= > >=` | comparison; `=` and `<>` are NCalc's spellings and are used in the shipped files |
| `and or && \|\| ! not` | logic; `!` binds tightest, `and` before `or` |
| `isnull(a)` / `isnull(a, b)` | is it unknown / this or else that — the distinction above |
| `if(c, a, b)` | choose; only the chosen branch is evaluated |
| `round(x, n)` | .NET `Math.Round`: a tie goes to the even digit |
| `abs`, `min`, `max` | as named; `min`/`max` take any number of arguments |
| `format(x, pattern)` | .NET custom number formatting: `''`, `'0'`, `'0.0'`, `'0.00'`, `'+0.00;-0.00'` |
| `blink(name, periodMs, value)` | a flash: SimHub alternates `value` on the period. Modelled here as `value`; the alternation is SimHub's |

**The `+` rule, and the fault it explains.** SimHub evaluates formulas with its own fork of NCalc
(`SHWotever/ncalc`, the fork its wiki links to). Its `+` is not C#'s: it is
`if (left is string) String.Concat(left, right); else Numbers.Add(left, right);`, and
`Numbers.Add` reads a string operand with `Decimal.Parse`. So `'a' + 1` joins to `"a1"`, `1 + '2'`
is `3`, and `round(x, 0) + ' m'` throws .NET's `FormatException: Input string was not in a correct
format.` on the unit word. That is the exception SimHub logged for the texts bound to `BrakeInM`,
`CornerToEntryM` and `CornerEntryKmh` — the three shipped formulas that had a number on the left of
`+` and a unit word on the right — and why each text stopped for 30 s: the formula was tried again
after the timeout, threw again while its value was present, and was logged again. The unit forms now
format the number to words before joining the unit (`format(round(x, 0), '0') + ' m'`), so the left
side of `+` is a string. `tools/overlay/ncalc.py` raises `NumberFormatError` for the other shape;
`tools/overlay/expr.py` raises `FormulaError` with the same words.

Refused by name, with the reason, rather than silently given a value: `changed`, `inertia`,
`isincreasing`, `repeatindex`, `in`, `right`, `toshorttime`, `secondstotimespan`, `timespantoseconds`,
`pow`, `exp`, `log`, `prop`, `contains`, `startswith` — all of them real SimHub functions, none of them
used by these overlays, and each one a way to be wrong quietly if it were guessed at. Two expressions
in the driver's own HUD are JavaScript (`var … ; return …`) and `$prop(...)` is not a value here.

**Where this could differ from SimHub, and why no form depends on it.** `if` is lazy here *and* every
function returns nothing for nothing, so a form gives the same answer either way. Arithmetic on an
unknown value gives nothing rather than throwing. A tie in `round` and a tie in `format` break in
different directions in .NET (to even, and away from zero), and that is implemented as such; no form
rounds a distance or a speed at exactly .5. The last digit of a raw `double` turned into text is .NET
Framework's own business, and no `Text` binding returns a raw double — the test refuses one.

# 3. The catalogue

Every row is `formulas.<function>`; "with the value" and "with no value" are what the binding shows,
evaluated by the test in both states.

| form | binds | with the value | with no value | what it means |
| --- | --- | --- | --- | --- |
| a number, or nothing (`value_or_nothing`) | `Text` | `45.6` | *(nothing)* | the value the plugin sent, and the empty string when it sent none |
| a whole number and a unit (`number_with_unit`) | `Text` | `46 m` | *(nothing)* | the distance rounded to whole metres |
| a whole number with the unit in its label (`rounded_number`) | `Text` | `46` | *(nothing)* | whole metres, the unit written once in the label beside it |
| the speed, rounded, with no decimal point (`whole_number`) | `Text` | `87` | *(nothing)* | whole km/h, so a paused game's last digit cannot flicker |
| a number the binding formats (`value_or_nothing` + `FormatString`) | `Text` | `-1.23` | *(nothing)* | the raw gap, signed and rounded by `+0.00;-0.00` |
| a fixed word (`fixed_word`) | `Text` | `BRAKE IN` | `BRAKE IN` | a label: a constant, drawn whatever the state of the world is |
| is the value there (`is_known`) | `Visible` | shown | hidden | a number's or a flag's yes/no |
| is the word known (`word_is_known`) | `Visible` | shown | hidden | a word's yes/no: hidden while the plugin is still sending the sentinel |
| is the flag on (`flag_is_on`) | `Visible` | shown | hidden | a switch: shown while true, hidden when false *or* unknown |
| a prefix and a value (`prefix_and_value`) | `Text` | `=>3` | *(nothing)* | the arrow and the gear, and nothing at all when there is no hint |
| which way the corner turns (`arrow_towards`) | `Text` | `◄` | *(nothing)* | a left arrow for a left-hander — the word compared is `'left'` |
| the word itself, sentinel and all (`value_or_nothing`) | `Text` | `brake late, turn in` | `unknown` | a word as it comes — only ever behind a words test |
| metres to the entry, then to the exit (`distance_to_corner`) | `Text` | `120 m` | *(nothing)* | one distance from a long way out to the exit |
| metres to the exit once inside the corner (same) | `Text` | `210 m` | *(nothing)* | the entry distance is negative inside, so the exit is shown |
| a rail as long as the gap (`delta_rail_width`) | `Width` | 132 | 4 | the size of the gap, 4 px at nil and full at the limit |
| a rail that fills as the corner comes (`brake_rail_width`) | `Width` | 178.176 | 4 | empty at the braking point, full 150 m before it |
| a flash on a flag that is on (`flash_while`) | `Visible` | shown | hidden | SimHub alternates it; the test proves the data, not the timing |
| SimHub's own blink switch (`blink_value`) | `BlinkEnabled` | `1` | `0` | the element flashes while this is not zero; a missing flag reads as zero |
| is the pit limiter on (`flag_is_on`) | `Visible` | shown | hidden | SimHub's own switch: shown while it is on |
| a value, or zero when it is not there (`value_or_zero`) | `Value`, `CurrentValue` | `84` | `0` | SimHub's pedal or speed as a number for a gauge or a chart: zero when the game sends nothing |
| a pedal's bar (`pedal_bar_width`) | `Width` | `126` | `2` | SimHub's pedal as a length: a 2 px sliver at rest, full at 100 % |
| where on the LED ramp the car is (`led_stage`) | `FillColor` | `0.4` | `0` | the map's dots, in steps of the game's rev limit: white under 80 %, blue from 80 %, yellow from 88 % |
| the pit lane's two colours (`led_stage`) | `FillColor` | `1.4` | `1.4` | in the pit lane the same dots alternate between the blue and the yellow stop |
| the red LED is lit (`led_shift_now`) | `Visible` | shown | hidden | from 95 % of the rev limit, and never in the pit lane |
| the red LED flashes (`blink_switch` of `led_over_limit`) | `BlinkEnabled` | `1` | `0` | at the rev limit and above; below it the red LED is steady |

The pedal-bar form (`Width`) is the one the v0.4.1 strip used; since v0.4.2 the strip's bars are
SimHub's own `LinearGaugeItem` (`tools/overlay/strip.py`), whose `Value` is the pedal itself through
`value_or_zero`, and its five lines are `ChartItem`s whose `CurrentValue` is the same form. The
18-column speed trace was removed with its `pixel_or` form: no dashboard drew it, and the feed and
the plugin no longer publish it.

**Two ways to flash, both of them in the driver's own HUD.** `blink(Redline, 250, <condition>)` inside a
formula, bound there to a colour; and `BlinkEnabled` with a 0/1 formula, which flashes the whole
element — the driver's HUD does that three times, on `Flag_Checkered`, `iRacing_Flags_Furled` and
`CarSettings_FuelAlertActive`. Either route reads the same data underneath, and either way the period
is SimHub's. `blink_value`'s row is the one place the two-argument `isnull` is the *right* form:
`isnull([X], 0)` means "the flag, or zero", and zero is exactly "off" for a switch. It is still the
wrong shape for `Visible`, where "off" and "unknown" are different states.

# 4. What each element shows

The known state is `tools/overlay/samples.py`'s `KNOWN`: Sim Coach live and recording, the car 120.4 m
from a left-hander's entry, 1.234 s ahead of the reference. The expressions themselves are judged in
six states of the world by `tests/test_overlay_expressions.py`; the meanings of the corner card's
elements are pinned by `tests/test_overlay_design.py`, and the strip's by
`tests/test_overlay_trace.py`.

| file | element | binds | shows | why |
| --- | --- | --- | --- | --- |
| tower | `speed` | `Text` | `87` | whole km/h: a paused game's last digit cannot flicker |
| tower | `gear` | `Text` | `3` | SimHub's own gear, as it comes; it flashes red at the rev limit or on a gear that did not take |
| tower | `gear cue` | `Text` | `=>3` | the hint is the coach's rule, prefixed, and only when all four of its gates hold |
| tower | `corner arrow` | `Text` | `◄` | the word compared is `'left'` |
| tower | `corner name` | `Text` | `Adenauer Forst` | a word, behind a words test |
| tower | `corner distance` | `Text` | `120 m` | approaching: metres to the entry; inside: to the exit |
| tower | `corner speed` | `Text` | `89 km/h` | the reference's entry speed, rounded |
| tower | `delta label` | `Text` | `VS BEST` | the label over the gap, full opacity at its small size |
| tower | `delta` | `Text` | `-1.23` | signed and rounded by the binding's `FormatString` |
| tower | `delta bar` | `Width` | 281 at full | the size of the gap, 2 px at nil and full at the limit |
| tower | `brake label` | `Text` | `BRAKE` | a label, not a value |
| tower | `brake distance` | `Text` | `46 m` | the reference lap's braking point, rounded |
| tower | `brake bar` | `Width` | 281 at full | fills as the braking point comes closer, in the last 150 m |
| tower | `pit name` | `Text` | `PIT LANE` / `PIT BOX` | SimHub's own pit flags; empty and hidden when it does not know |
| tower | `pit limiter` | `Text`, `TextColor` | `LIMITER ON` amber / `LIMITER OFF` red | SimHub's `PitLimiterOn`; the word flashes while the limiter is on (`BlinkEnabled`) and holds still when it is off |
| tower | `state` | `Text` | *(nothing)* | live and recording: nothing to say; otherwise the plugin's sentence or `NOT RECORDING` / `SIM COACH CLOSED` |
| strip | `clutch bar`, `brake bar`, `throttle bar` | `Value` | `0`–`100` | SimHub's own pedals as `LinearGaugeItem` bars, vertical, in the pedals' colours |
| strip | `reference speed line` | `CurrentValue`, `Visible` | `241.5` km/h | the reference lap's speed at the car's own metre (`ReferenceSpeedKmh`), violet, hidden with no reference lap |
| strip | `speed line` | `CurrentValue` | `252.4` km/h | SimHub's own speed, white, 0 to 320 km/h |
| strip | `clutch line`, `brake line`, `throttle line` | `CurrentValue` | 0–100 | the same pedals as `ChartItem` lines over the speed lines, in the bars' colours |
| map | `Track001` … `Track216` | `Left`, `Top`, `Visible`, `FillColor` | an LED per outline dot | placed by Sim Coach's `MapDot<n>X`/`MapDot<n>Y`; colour from `led_stage`, a red LED over it from 95 % of the rev limit |
| map | `Ghost`, `Live` | `Left`, `Top`, `Visible` | two dots on the outline | the ghost violet, the car white, both with a black rim; hidden when Sim Coach has no pixel |

**The strip draws no text.** Its eight items are three SimHub `LinearGaugeItem` bars and five
`ChartItem` lines, written by `tools/overlay/strip.py` and described in `simhub/README.md`; every
binding is `value_or_zero` (or `is_known` on the reference line's `Visible`), so the whole file is
rows of the catalogue above. `Top` is a binding the map overlay uses on its dots and the driver's own
HUD uses on its charts and dial.

**The map's LEDs are the same machinery, with a colour binding.** `Sim Coach map.djson` binds each
outline dot's `FillColor` in **mode 4** — SimHub's colour fade, which the driver's own HUD uses 30
times — and drives it with `led_stage`: one number that is exactly one of three stops (white, blue,
yellow), stepped by the share of the game's rev limit (80 % and 88 %), never a value between them. Red
is not on that ramp: it is a second, plain-red ellipse over the same dot, shown from 95 % of the limit
(`led_shift_now`) and flashing at the limit and above, through `BlinkEnabled` bound to
`blink_switch(led_over_limit())`. So the colours cost one expression per dot and two items, and the
flash's timing is SimHub's, as it is for every other flash in these files. What the colours look like
is `tools/overlay/map_proof.py`, which draws them from the file's own stops.

**The corner card's guard when the plugin is not loaded.** Its guard is
`isnull([IsLive], true) = false`: with the plugin not loaded at all it reads `true`, says nothing, and
leaves speed, gear and no notice. The strip has no line of words at all.

# 5. Adding an element, or a form

1. If the value is new on the Sim Coach side, it has to be attached by the plugin
   (`simhub/SimCoachOverlay.cs`, `Attach("Name", …)`) and recorded in
   `tools/overlay/samples.py` with its kind — a `number`, a `flag` or a `word`. The test compares that
   list with the C# `Attach(...)` calls and fails if they disagree, because a name the plugin does not
   publish reads as null for ever and its element never appears.
2. Write the formula as a `formulas.py` function, not as a literal in the generator. If it is a new
   shape, add a row to `formulas.FORMS` with what it shows with the value and with none.
3. `test_every_shipped_formula_is_a_form_from_the_catalogue` will name any formula that is not one of
   the catalogue's forms. An expression written once, by hand, goes in that test's `BESPOKE` set with a
   reason and a meaning-table row — the sentence about Sim Coach itself and the three braking windows
   are the only two there today.
4. Add the element's meaning to the `MEANING` table: what it shows in a named state, and why.
5. Run the deck: `python -m pytest tests/test_overlay_expressions.py`.

# 6. What these checks cannot tell you

That SimHub evaluates a formula the way `tools/overlay/ncalc.py` does. The dialect is written from the
files, from the driver's own overlay and from the source of the NCalc fork SimHub's wiki links to
(`SHWotever/ncalc`) — which is where the `+` rule comes from — but SimHub's own assembly has not been
read here. A drive with the regenerated card installed and SimHub's log open is what confirms the
three unit texts draw their number and unit with no `Input string was not in a correct format.` line.
Nor can these checks tell you that an element is where it looks right, that a font is legible, that a
flash really alternates at the period it was given, or that a pit flag from AMS2 is set when the car
is in the pit lane. Those are rig steps, in `RIG-STEPS.md`, and this page is what the rig's numbers
are compared against.
