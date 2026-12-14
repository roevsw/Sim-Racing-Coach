import os, sys, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import replay as R

def snap(seq, lap, t, dist, gs=R.PLAYING, inv=False, **kw):
    d = dict(seq=seq, current_lap=lap, t_s=t, lap_dist_m=dist, game_state=gs,
             lap_invalidated=inv, speed_kmh=100.0, gear=4, rpm=6000.0,
             x_m=-1423.271, y_m=382.901, z_m=1120.447)
    d.update(kw); return d

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_testout")

def new(d="run"):
    import shutil
    path = os.path.join(OUT, d)
    shutil.rmtree(path, ignore_errors=True)
    return R.LapWriter(path, clock=lambda: 0.0)

def p(*a):
    return os.path.join(OUT, *a)

fails = []
def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("   " + detail) if detail and not cond else ""))
    if not cond: fails.append(name)

# T1 torn read (odd sequence number) is rejected
w = new("t1"); w.push(snap(3, 1, 1.000, 10.0))
check("T1 odd mSequenceNumber rejected", w.rows == 0 and ("torn_read", 3) in w.events)

# T2 same sequence number twice = one row
w = new("t2")
for s in (2, 2, 4, 4, 4, 6): w.push(snap(s, 1, 1.0, 10.0 + s))
check("T2 duplicate frame dropped", w.rows == 3, f"rows={w.rows}")

# T3 paused / in-menu rows not written
w = new("t3")
w.push(snap(2, 1, 1.0, 10.0))
w.push(snap(4, 1, 1.1, 12.0, gs=3))   # GAME_INGAME_PAUSED
w.push(snap(6, 1, 1.2, 14.0, gs=4))   # GAME_INGAME_INMENU_TIME_TICKING
w.push(snap(8, 1, 1.3, 16.0))
check("T3 non-playing states produce no rows", w.rows == 2, f"rows={w.rows}")

# T4 a distance wrap (spin/reverse) does NOT split the lap; a lap change does
w = new("t4")
w.push(snap(2, 1, 1.0, 20831.0)); w.push(snap(4, 1, 1.1, 20830.2))  # went backwards
w.push(snap(6, 2, 1.2, 0.4))                                         # real lap boundary
check("T4 wrap is not a lap split, mCurrentLap is",
      w.lap_index == 1 and w.lap == 2 and w.rows == 1 and
      [e for e in w.events if e[0] == "lap_boundary"] is not None and
      not any(e[0] == "wrap_split" for e in w.events))

# T5 lap_valid backfilled at close: live flag flips true late, whole lap is 0
w = new("t5")
for i, s in enumerate(range(2, 20, 2)):
    w.push(snap(s, 1, 1.0 + i * 0.01, i * 5.0, inv=(i >= 5)))
w.close("lap_boundary")
rows = open(p('t5', 'lap_000.csv')).read().strip().split("\n")[1:]
_COLS = open(p('t5', 'lap_000.csv')).readline().strip().split(",")
_LVID = _COLS.index("lap_valid")
check("T5 lap_valid backfilled to 0 on every row",
      len(rows) == 9 and all(r.split(",")[_LVID] == "0" for r in rows),
      rows[0].split(",")[_LVID] if rows else "no rows")

# T6 missing channel -> empty, never 0
w = new("t6"); w.push(snap(2, 1, 1.0, 10.0, fuel_l=None, lat_g=None))
row = w.buf[0].rstrip(",").split(",")
check("T6 absent channel is empty (not 0)",
      row[13] == "" and row[40] == "" and row[41] in ("0", "1"),
      f"lat_g={row[13]!r} fuel_l={row[40]!r} lap_valid={row[41]!r}")

# T7 restart closes the file and starts a new lap index
w = new("t7")
w.push(snap(2, 1, 1.0, 10.0)); w.push(snap(4, 1, 1.1, 20.0))
w.push(snap(6, 1, 0.0, 0.0, gs=R.RESTARTING))
check("T7 restart closes lap file", w.lap_index == 1 and os.path.exists(p('t7', 'lap_000.csv')))

# T8 fixed-width rows -> lap_valid reachable at a constant offset
w = new("t8")
for i, s in enumerate(range(2, 40, 2)): w.push(snap(s, 1, 1.0 + i * 0.01, i * 7.0))
w.close("lap_boundary")
lines = open(p('t8', 'lap_000.csv')).read().strip().split("\n")[1:]
check("T8 lap_valid is a single integer cell of a fixed width",
      all(l.split(",")[_LVID] in ("0", "1") and len(l.split(",")) == len(_COLS) for l in lines))

# T9 a full Nordschleife lap: 28,800 rows @ 60 Hz for 8:00
w = new("t9")
for i in range(28800):
    w.push(snap(2 * i + 2, 1, i / 60.0, 20832.0 * i / 28800))
n = w.rows
w.close("lap_boundary")
sz = os.path.getsize(p('t9', 'lap_000.csv'))
check("T9 28,800-row lap writes one file", n == 28800, f"rows={n}")
print(f"       one 8:00 lap @60 Hz = {n} rows, {sz/1e6:.2f} MB, {sz/n:.0f} B/row")
print("\n%d failure(s)" % len(fails))
sys.exit(1 if fails else 0)
