import math, struct, numpy as np
f32 = np.float32

COLS = ["t_s","lap_dist_m","x_m","y_m","z_m","speed_kmh","throttle","brake","clutch","steering",
 "gear","rpm","max_rpm","lat_g","long_g","yaw_rate_dps",
 "wheel_rps_fl","wheel_rps_fr","wheel_rps_rl","wheel_rps_rr",
 "tyre_temp_fl_c","tyre_temp_fr_c","tyre_temp_rl_c","tyre_temp_rr_c"] + \
 [f"tyre_temp_{c}_{z}_c" for c in ("fl","fr","rl","rr") for z in ("in","mid","out")] + \
 ["tyre_wear_fl","tyre_wear_fr","tyre_wear_rl","tyre_wear_rr","fuel_l","lap_valid"]
assert len(COLS)==42, len(COLS)
print("column count =", len(COLS))

print("\n--- A. rows per lap at various sample rates ---")
for lap_s,label in [(417,"25000 rows @60Hz"),(480,"8:00 lap"),(420,"7:00 lap"),(510,"8:30 lap")]:
    print(f"  lap {lap_s}s ({lap_s//60}:{lap_s%60:02d}) -> " + ", ".join(f"{r} Hz: {int(lap_s*r)}" for r in (60,100,200)))

print("\n--- B. float32 ULP ---")
def ulp(x):
    a=abs(f32(x)); e=math.floor(math.log2(float(a))) if a>0 else -149
    return 2.0**(e-23)
for x in (1.0, 200.0, 20832.0, 25000.0, 1e5, 420.0, 3600.0, 14400.0, 36000.0):
    print(f"  ULP(float32, {x:>9.0f}) = {ulp(x):.6g}")

print("\n--- C. CSV bytes for one 28,800-row lap, 42 cols ---")
row = {"t_s":"417.0167","lap_dist_m":"20831.9727","x_m":"-1423.2714","y_m":"382.9012","z_m":"1120.4471",
 "speed_kmh":"212.47","throttle":"0.9812","brake":"0.0000","clutch":"0.0000","steering":"-0.3421",
 "gear":"6","rpm":"8123.4","max_rpm":"9000.0","lat_g":"1.7732","long_g":"-0.4121","yaw_rate_dps":"23.4712"}
naive = dict(row)
for k in COLS:
    naive.setdefault(k, "0.30000001192092896")
tidy = {}
for k in COLS:
    tidy[k] = naive[k]
def size(d, label):
    line = ",".join(d[c] for c in COLS)+"\n"
    n = len(line)
    print(f"  {label:38s} {n:5d} B/row  x28800 = {n*28800/1e6:6.2f} MB   x25000 = {n*25000/1e6:6.2f} MB")
    return n
# policy 1: Python repr of float32 (17 sig digits)
n1 = size(naive, "float32 repr in CSV (17 digits)")
# policy 2: 4 decimals
p4 = {}
for k in COLS:
    p4[k] = row.get(k,"0.3000")
n2 = size(p4, "%.4f everywhere")
# policy 3: 2 decimals for scalars, 4 for lap_dist
p2 = {}
for k in COLS:
    p2[k] = row.get(k,"0.30")
n3 = size(p2, "%.2f everywhere")
# policy 4: empty cells for the 12 zone columns (SimHub / pcars v6 path)
pe = dict(p2)
for c in ("fl","fr","rl","rr"):
    for z in ("in","mid","out"):
        pe[f"tyre_temp_{c}_{z}_c"]=""
n4 = size(pe, "%.2f + 12 empty zone columns")
print(f"  ratio naive/tidy = {n1/n3:.2f}x")

print("\n--- D. duplicate-row fraction, poll 100 Hz vs write rate ---")
for w in (30,45,60,100,144,200):
    poll=100.0
    dup = max(0.0, 1.0 - w/poll)
    print(f"  write {w:3d} Hz, poll {poll:.0f} Hz -> {dup*100:5.1f}% of polls return a frame already seen"
          + ("   (poll faster than writes)" if w<poll else "   (writes faster than poll: no duplicates, subsampling instead)"))
for w in (30,60,144,200):
    poll=60.0
    dup = max(0.0, 1.0 - w/poll)
    print(f"  write {w:3d} Hz, poll {poll:.0f} Hz -> {dup*100:5.1f}% duplicate rows")

print("\n--- E. measured size of one fully populated lap (via replay.py) ---")
import os, shutil, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import replay as R
full = dict(t_s=417.0167, lap_dist_m=20831.9727, x_m=-1423.271, y_m=382.901, z_m=1120.447,
  speed_kmh=212.471, throttle=0.9812, brake=0.0, clutch=0.0, steering=-0.3421, gear=6,
  rpm=8123.4, max_rpm=9000.0, lat_g=1.7732, long_g=-0.4121, yaw_rate_dps=23.4712,
  fuel_l=42.317, lap_invalidated=False)
for c in R.CORNERS:
    full[f"wheel_rps_{c}"] = 18.2734; full[f"tyre_temp_{c}_c"] = 88.12
    for z in ("in", "mid", "out"):
        full[f"tyre_temp_{c}_{z}_c"] = 91.25
    full[f"tyre_wear_{c}"] = 0.0412
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_sizing")
shutil.rmtree(out, ignore_errors=True)
for lap_s, hz in ((480, 60), (480, 200)):
    n_rows = lap_s * hz
    w = R.LapWriter(os.path.join(out, f"{lap_s}_{hz}"), clock=lambda: 0.0)
    for i in range(n_rows):
        s = dict(full); s["seq"] = 2 * i + 2; s["current_lap"] = 1; s["game_state"] = R.PLAYING
        s["t_s"] = i / hz; s["lap_dist_m"] = 20831.9727 * i / (n_rows - 1)
        w.push(s)
    w.close("lap_boundary")
    p = os.path.join(out, f"{lap_s}_{hz}", "lap_000.csv")
    sz = os.path.getsize(p)
    print(f"  lap {lap_s}s @ {hz:3d} Hz: {n_rows:6d} rows, {sz/1e6:6.2f} MB, {sz/n_rows:6.1f} B/row")
shutil.rmtree(out, ignore_errors=True)
