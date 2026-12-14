"""The driver's first-recording report (CONTRACT.md §15, C1-C7).

Everything is computed from the recorded files, so it runs with no game open:

    check.bat sessions/<folder>        (or: python -m ingest.check sessions/<folder>)
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

from core.csvio import read_csv, read_raw_stream
from core.session import LAPS_DIR, RAW_CSV, SESSION_JSON, read_json
from laps.split import paused_seconds, split_laps

PAUSE_REPORT_S = 0.5   # below this a standstill cannot be told from a slow corner


def _corr(xs: list[float], ys: list[float]) -> float | None:
    n = min(len(xs), len(ys))
    if n < 10:
        return None
    xs, ys = xs[:n], ys[:n]
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def paused_laps_detail(rows: list[dict], track_length_m: float) -> list[str]:
    """The lap times that cannot match the game's screen, and the paused seconds inside them.

    `t_s` is wall-monotonic (§4 A2), so a pause stays inside `t_s[end] - t_s[start]` (§6) while the
    game's own lap timer stops. Measured on the 2026-11-29 Nordschleife recording: one pause of
    16.525 s inside lap 2 of 4, and none in lap 3, whose time the game's screen confirms to 26 ms.
    """
    nums = [row.get("lap_dist_m") for row in rows if row.get("lap_dist_m") is not None]
    length = track_length_m or (max(nums) if nums else 0.0)
    out: list[str] = []
    for boundary in split_laps(rows, track_length_m):
        lap_rows = rows[boundary.start_idx : boundary.end_idx + 1]
        seconds = paused_seconds(lap_rows, track_length_m=length)
        if seconds >= PAUSE_REPORT_S:
            # `boundary.time_s` is already the driven time: `classify()` subtracts the pause. Printing
            # it as "wall clock" and subtracting the pause again reported 494.573 = 477.787 + 16.786
            # for the 2026-11-29 lap 2, where the truth is 511.360 = 494.573 + 16.786.
            out.append(
                f"lap {boundary.number} ({boundary.type}) {boundary.time_s + seconds:.3f} s of wall "
                f"clock = {boundary.time_s:.3f} s driven + {seconds:.3f} s paused"
            )
    return out


def clock_steps_detail(rows: list[dict], *, gap_s: float = 0.5) -> tuple[list[str], int]:
    """The clock steps in a recording, every one over `gap_s`, and how many of them are stalls.

    **Why this exists** (rig 2026-12-05, the release after v0.3.25): the driver reported a 2–3 s freeze at
    every lap line, and the search the rig was asked for looked at "the biggest clock step in a lap's
    first 10 s". The stall had moved to 11–12 s into the lap, so the measurement found nothing while the
    freeze was in every lap. A check that looks at the whole lap cannot miss it again.

    A step in `t_s` is time the recording does not account for. Two things make one, and the driver
    cares about only the second:

    * **a pause** — the game stood still, this service wrote no row, and the first row after it carries
      `paused_frames` (the source's own frame-count delta). Not a fault: the lap time already excludes it.
    * **a stall** — the car was moving and did not move: the gap's own implied speed (the distance
      between the two rows over the time between them) is a fraction of the speed the car had just
      before it. On the rig's 4 Dec drive that is 3 s for 3 m at 270 km/h; a game that stops, not a
      recorder that lost a frame.

    Returns `(sentences, stalls)`: one sentence per step over `gap_s`, and the number that are stalls.
    """
    out: list[str] = []
    stalls = 0
    known = [row for row in rows if row.get("t_s") is not None]
    length = 0.0
    distances = [row.get("lap_dist_m") for row in known if row.get("lap_dist_m") is not None]
    if distances:
        length = max(distances)
    for before, after in zip(known, known[1:]):
        try:
            step = float(after["t_s"]) - float(before["t_s"])
        except (TypeError, ValueError):
            continue
        if step < gap_s:
            continue
        moved = None
        if before.get("lap_dist_m") is not None and after.get("lap_dist_m") is not None:
            moved = float(after["lap_dist_m"]) - float(before["lap_dist_m"])
            if length > 0 and moved < -0.5 * length:
                moved += length                    # the gap crossed the line: the distance wrapped
        speed = before.get("speed_kmh")
        speed = float(speed) if isinstance(speed, (int, float)) else None
        paused = after.get("paused_frames")
        paused = int(paused) if isinstance(paused, (int, float)) else 0
        where = ("—" if before.get("lap_dist_m") is None
                 else f"{float(before['lap_dist_m']):.0f} m")
        number = before.get("lap")
        lap = f"lap {int(number)} " if isinstance(number, (int, float)) and number else ""
        if paused:
            out.append(f"{lap}{step:.2f} s at {where}: paused ({paused} frame(s) from the game)")
            continue
        implied = None
        if moved is not None and step > 0:
            implied = max(0.0, moved) / step * 3.6       # km/h the car averaged across the gap
        if (speed is not None and speed >= 20.0 and moved is not None
                and implied is not None and implied < 0.25 * speed):
            # the car was doing 20 km/h or more and crossed the gap at less than a quarter of it: the
            # game stopped, or this process was frozen with it. Either way the recording lost the time
            stalls += 1
            # The cause is stated only as far as the rows can carry it: a source that has no pause
            # channel cannot rule a pause out, and this drive (the rig's 11:34 reference) is one — its
            # 16.53 s gap at 1,489 m looks exactly like a frozen game (67 km/h before, 2.5 m across it)
            # and there is no `paused_frames` in the recording to say otherwise.
            unable = before.get("paused_frames") is None and after.get("paused_frames") is None
            out.append(f"{lap}{step:.2f} s at {where}: the game stopped — "
                       f"{speed:.0f} km/h before, {max(0.0, moved):.1f} m across the gap"
                       + ("" if implied is None else f" ({implied:.1f} km/h average)")
                       + (" (no pause channel in this source, so a pause cannot be ruled out)"
                          if unable else ""))
        elif moved is not None:
            out.append(f"{lap}{step:.2f} s at {where}: {max(0.0, moved):.1f} m moved"
                       + (f", {speed:.0f} km/h before" if speed is not None else ""))
        else:
            out.append(f"{lap}{step:.2f} s at {where}: no distance in this source")
    return out, stalls


def _fmt_seconds(value: object) -> str:
    try:
        return f"{float(value):.3f} s"
    except (TypeError, ValueError):
        return "—"


def record_rows(folder: Path) -> list[dict]:
    """Every row of a record-only drive, in lap order, with the `lap` column a stream would carry.

    The rule lives in `laps.read.all_rows` — the Report's section detector needs it too, and one copy
    is one answer. Kept here under its old name because `check` has always named it that.
    """
    from laps.read import all_rows

    return all_rows(folder)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: check.bat <session folder>   (or: python -m ingest.check <session folder>)",
              file=sys.stderr)
        return 2
    folder = Path(argv[0])
    if not (folder / SESSION_JSON).is_file():
        # the likeliest first mistake is dragging the wrong folder onto check.bat; a traceback is
        # not an answer the driver can act on (checked on the rig's own folder layout)
        print(f"{folder} is not a session folder: no {SESSION_JSON} in it", file=sys.stderr)
        print("drag the folder that holds session.json and its rows — "
              "laps\\, or raw.csv.gz on a drive recorded before version 0.3.24", file=sys.stderr)
        return 1
    meta = read_json(folder / SESSION_JSON)
    stream = None
    if (folder / RAW_CSV).is_file():
        try:
            stream = read_raw_stream(folder / RAW_CSV, strict=False)
        except (OSError, EOFError) as exc:
            print(f"cannot read {folder / RAW_CSV}: {exc}")
            return 1
        rows = stream.rows
    else:
        # a drive this build recorded (G55) is one record per lap and has no stream at all: the same
        # rows are read from the laps, in lap order, so every check below still has its data
        rows = record_rows(folder)
    if not rows:
        print("no rows in raw.csv.gz and none in any lap record")
        return 1

    def column(name: str) -> list[float]:
        return [float(r[name]) for r in rows if r.get(name) is not None]

    verdicts: list[tuple[str, str, str]] = []

    def mark(flag: bool) -> str:
        return "CONFIRM" if flag else "SUSPECT"

    # rig F1: how much of raw.csv.gz could be read is said before any number computed from it, so a
    # driver is never shown three laps of a thirteen-lap drive as if the stream had three laps in it.
    # A record-only drive has no stream to be short: its laps are the recording, and the line says so.
    if stream is None:
        from laps.columns import lap_files as _lap_files

        laps_on_disk = len(_lap_files(folder))
        verdicts.append(("F1", mark(True),
                         f"no raw.csv.gz: this drive is one record per lap ({laps_on_disk} lap(s), "
                         f"{len(rows):,} rows read from them)"))
    else:
        verdicts.append(("F1", mark(not stream.damaged),
                         stream.sentence() + (f" — {stream.detail()}" if stream.detail() else "")))

    # C1 identity and lap times
    laps = meta.get("laps", [])
    timed = [l for l in laps if l.get("type") == "timed" and l.get("valid")]
    times = [l["time_s"] for l in timed if isinstance(l.get("time_s"), (int, float))]
    fragments = []
    if len(times) > 1 and max(times) > 0:
        # a "timed" lap under half the longest is a fragment (the 1134 folder types its 25 s in-lap
        # timed/valid); it is not the session's best and saying it is made every comparison lie
        fragments = [l for l in timed if isinstance(l.get("time_s"), (int, float))
                     and l["time_s"] < 0.5 * max(times)]
        timed = [l for l in timed if l not in fragments] or timed
    best = min((l["time_s"] for l in timed), default=None)
    detail = (
        f"game={meta.get('game')} source={meta.get('source')} track={meta.get('track')!r} "
        f"layout={meta.get('layout')!r} car={meta.get('car')!r} class={meta.get('car_class')!r} "
        f"length={meta.get('track_length_m'):.1f} m hz={meta.get('sample_hz'):.2f} "
        f"laps={len(laps)} best={('%.3f s' % best) if best else 'n/a'}"
    )
    if fragments:
        detail += ("; ignored as a fragment: "
                   + ", ".join(f"#{l.get('number')} {_fmt_seconds(l.get('time_s'))}" for l in fragments))
    paused = paused_laps_detail(rows, float(meta.get("track_length_m") or 0.0))
    if paused:
        # §15 C1 asks the driver whether the lap times match the game's own screen. A pause is the one
        # thing that makes them differ, so the line says it before the driver has to report it.
        detail += "; " + "; ".join(paused)
    verdicts.append(("C1", mark(bool(laps)), detail))
    if laps:
        # C1 of the rig's fix list: the driver wants to see the lap list with the reason a lap is
        # invalid, in the same output the driver already sends back — not only on the page.
        listed = []
        for lap in laps:
            part = f"#{lap.get('number')} {lap.get('type')} {_fmt_seconds(lap.get('time_s'))}"
            if not lap.get("valid"):
                part += " invalid"
                reason = str(lap.get("reason") or "").replace("_", " ")
                if reason:
                    part += f" ({reason})"
            listed.append(part)
        # a separate line, not a second "C1": the parsers key on the first two characters
        verdicts.append(("laps", "", " · ".join(listed)))

    # C2 steering sign against yaw direction
    yaw = column("yaw_rate_dps")
    steer = column("steering")
    if len(yaw) == len(steer) and yaw:
        left = [s for y, s in zip(yaw, steer) if y > 5.0]
        right = [s for y, s in zip(yaw, steer) if y < -5.0]
        if left and right:
            left_mean = sum(left) / len(left)
            right_mean = sum(right) / len(right)
            verdicts.append(("C2", mark(left_mean < 0 < right_mean),
                             f"steering while turning left = {left_mean:+.3f}, right = {right_mean:+.3f} "
                             f"(want negative left / positive right)"))
        else:
            verdicts.append(("C2", "SKIP", "no sustained left or right corner in this recording"))
    else:
        verdicts.append(("C2", "SKIP", "this source does not provide steering or yaw_rate"))

    # C3 which axis is up
    spans = {}
    for axis in ("x_m", "y_m", "z_m"):
        values = column(axis)
        spans[axis] = max(values) - min(values) if values else 0.0
    if all(spans.values()):
        up = min(spans, key=spans.get)
        planar = sorted(spans, key=spans.get)[-2:]
        verdicts.append(("C3", mark(up == "y_m"),
                         f"spans x={spans['x_m']:.0f} y={spans['y_m']:.0f} z={spans['z_m']:.0f} m; "
                         f"height looks like {up} (contract wants y_m; map uses {planar[0]}/{planar[1]})"))
    else:
        verdicts.append(("C3", "SKIP", "this source provides no world position"))

    # C4 speed units
    speeds = column("speed_kmh")
    if speeds:
        peak = max(speeds)
        verdicts.append(("C4", mark(40.0 < peak < 450.0), f"peak speed {peak:.1f} km/h (want 40..450; 27.8x would mean m/s, 0.62x mph)"))
    else:
        verdicts.append(("C4", "SKIP", "this source provides no speed"))

    # C5 lap distance
    dist = column("lap_dist_m")
    length = float(meta.get("track_length_m") or 0.0)
    if dist and length > 0:
        backwards = sum(1 for a, b in zip(dist, dist[1:]) if b < a - 0.5 * length)
        expected = max(1, len(laps))  # one wrap per lap crossing, no more
        verdicts.append(("C5", mark(max(dist) <= length + 5 and backwards <= expected),
                         f"distance runs {min(dist):.1f}..{max(dist):.1f} m for a {length:.1f} m lap; "
                         f"{backwards} lap wrap(s) for {len(laps)} lap(s)"))
    else:
        verdicts.append(("C5", "SKIP", "this source provides no lap distance or track length"))

    # C6 the sign test
    ref = column("lat_g")
    if len(speeds) == len(yaw) and speeds and ref:
        _ = ref
        prod = [(s / 3.6) * math.radians(y) for s, y in zip(speeds, yaw)]
        r_lat = _corr(ref, prod)
        dv = [(b - a) for a, b in zip(speeds, speeds[1:])]
        lg = column("long_g")[: len(dv)]
        r_long = _corr(lg, dv)
        # a correlation is blind to a scale error, so also check the magnitude identity:
        # in a corner |lat_g| * 9.81 == speed * |yaw_rate in rad/s|
        ratios = []
        for lg, v, y in zip(ref, speeds, yaw):
            if lg is None or abs(y) < 5.0 or v < 10.0:
                continue
            denominator = (v / 3.6) * abs(math.radians(y))
            if denominator > 0.5:
                ratios.append(abs(lg) * 9.81 / denominator)
        ratios.sort()
        ratio = ratios[len(ratios) // 2] if ratios else None
        if r_lat is None:
            verdicts.append(("C6", "SKIP", "the recording has no variation to test a sign against "
                                            "(constant car, or too few samples)"))
        else:
            ok = (r_lat > 0.5) and (r_long is None or r_long > 0.3)
            ok = ok and (ratio is not None and 0.3 < ratio < 3.0)
            verdicts.append(("C6", mark(bool(ok)),
                             f"corr(lat_g, speed*yaw_rate) = {round(r_lat, 3)} (want > 0.5); "
                             f"corr(long_g, dV/dt) = {'n/a' if r_long is None else round(r_long, 3)} "
                             f"(want > 0.3); |lat_g|*9.81 / (v*|yaw|) = "
                             f"{'n/a' if ratio is None else round(ratio, 2)} (want 0.3..3.0 — outside means a "
                             f"unit is wrong, e.g. rad/s in a deg/s column)."))
    else:
        verdicts.append(("C6", "SKIP", "not enough channels for the sign test"))

    # C7 fuel and gear
    fuel = column("fuel_l")
    gears = column("gear")
    if fuel and gears:
        rose = fuel[-1] > fuel[0] + 0.01
        note = f" — refuelled +{fuel[-1] - fuel[0]:.1f} L (a pit stop is not a fault)" if rose else ""
        verdicts.append(("C7", mark(min(gears) >= -1 and max(gears) <= 12 and not (rose and fuel[-1] < fuel[0] - 1)),
                         f"fuel {fuel[0]:.1f} -> {fuel[-1]:.1f} L; gears {int(min(gears))}..{int(max(gears))}{note}"))
    else:
        verdicts.append(("C7", "SKIP", "this source provides no fuel or gear"))

    # C8 conditions (CONTRACT Appendix C): never a failure, but the driver must see them
    laps = meta.get("laps", [])
    seen = []
    for lap in laps:
        conditions = lap.get("conditions") or {}
        if conditions.get("label"):
            seen.append(conditions)
    if seen:
        labels = sorted({c["label"] for c in seen})
        temps = [c["track_temp_c"] for c in seen if c.get("track_temp_c") is not None]
        rain = max((c.get("rain_max") or 0.0) for c in seen)
        compound = next((c.get("compound") for c in seen if c.get("compound") is not None), None)
        compound_name = None
        channels_file = folder / "channels.json"
        if compound is not None and channels_file.is_file():
            table = (read_json(channels_file).get("compound_codes") or {})
            compound_name = next((name for name, code in table.items() if code == compound), None)
        span = (f"{min(temps):.1f}..{max(temps):.1f} °C" if temps else "not provided")
        detail = (f"conditions {', '.join(labels)}; track temperature {span}; peak rain {rain:.2f}; "
                  f"compound {compound_name or 'unknown'}"
                  + (f" (code {compound})" if compound_name else ""))
        if len(labels) > 1:
            detail += " — the session changed conditions; bests are kept per condition"
        verdicts.append(("C8", "CONFIRM", detail))
    else:
        verdicts.append(("C8", "SKIP", "this source provides no condition channels"))

    # C9 the clock, over the whole lap (rig 2026-12-05)
    steps, stalls = clock_steps_detail(rows)
    worst = 0.0
    for before, after in zip(rows, rows[1:]):
        try:
            worst = max(worst, float(after["t_s"]) - float(before["t_s"]))
        except (KeyError, TypeError, ValueError):
            continue
    # the after-work's own account, from the same file: which arm the drive was and what the worker
    # did. Without this the rig has to open session.json to know whether a folder was an `off` or a
    # `deferred` lap of the A/B, and the two arms are the test.
    stats = meta.get("recorder_stats") or {}
    arm = stats.get("after_work")
    arm_note = ""
    if arm:
        arm_note = (f"; after-work {arm} ({stats.get('after_work_laps', 0)} lap(s) owed, "
                    f"{stats.get('after_work_runs', 0)} run(s)")
        if stats.get("after_work_deferred_s"):
            arm_note += f", up to {float(stats['after_work_deferred_s']):.0f} s deferred"
        arm_note += ")"
    if stalls:
        # a stall is the one thing here the driver must act on: the recording is missing time and the
        # game stopped. Every step is printed below, so the rig's report carries the measurement itself.
        verdicts.append(("C9", "SUSPECT",
                         f"{stalls} stall(s) in {len(laps)} lap(s), worst clock step {worst:.2f} s"
                         + arm_note))
    else:
        verdicts.append(("C9", "CONFIRM",
                         f"no stall in {len(laps)} lap(s); worst clock step {worst:.2f} s" + arm_note))
    for line in steps[:12]:
        # a separate short code, like `laps`: the parsers key on the first two characters, so a second
        # `C9` line would be read as the same check twice
        verdicts.append(("gaps", "", line))
    if len(steps) > 12:
        verdicts.append(("gaps", "", f"... and {len(steps) - 12} more step(s) over 0.5 s"))

    print(f"Sim Coach first-recording check — {folder.name}")
    print("=" * 78)
    for code, status, detail in verdicts:
        print(f"{code}  {status:<7} {detail}".rstrip())
    print("=" * 78)
    suspects = [c for c, status, _ in verdicts if status == "SUSPECT"]
    skipped = [c for c, status, _ in verdicts if status == "SKIP"]
    # the informational lines (`laps`, `gaps`) carry no mark: they are not checks, and counting them
    # made the total say "22/23" where 8 checks were run
    checked = len([c for c, status, _ in verdicts if status]) - len(skipped)
    print(f"{checked - len(suspects)}/{checked} confirmed"
          + (f"; look at {', '.join(suspects)}" if suspects else "")
          + (f"; skipped (not provided by this source): {', '.join(skipped)}" if skipped else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
