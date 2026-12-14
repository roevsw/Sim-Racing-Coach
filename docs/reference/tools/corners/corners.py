"""Corner segmentation on a resampled centreline.

Polyline in ENU metres -> resample 1 m -> heading -> signed curvature ->
hysteresis segmentation -> corner list.  Everything deterministic.
"""
import json
import math

import numpy as np


def load_enu(path='nordschleife_enu.csv'):
    e, n, ids = [], [], []
    with open(path) as f:
        hdr = f.readline()
        for line in f:
            p = line.strip().split(',')
            ids.append(int(p[1]))
            e.append(float(p[4]))
            n.append(float(p[5]))
    return np.array(e), np.array(n), ids


def close_loop(e, n):
    if e[0] != e[-1] or n[0] != n[-1]:
        e = np.append(e, e[0])
        n = np.append(n, n[0])
    return e, n


def resample(e, n, ds=1.0):
    d = np.hypot(np.diff(e), np.diff(n))
    s = np.concatenate([[0.0], np.cumsum(d)])
    L = s[-1]
    su = np.arange(0.0, L, ds)
    eu = np.interp(su, s, e)
    nu = np.interp(su, s, n)
    return eu, nu, su, L


def gaussian_smooth(x, sigma_pts, wrap=True):
    r = int(4 * sigma_pts) + 1
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma_pts) ** 2)
    k /= k.sum()
    if wrap:
        xp = np.concatenate([x[-r:], x, x[:r]])
        y = np.convolve(xp, k, mode='same')
        return y[r:-r]
    y = np.convolve(x, k, mode='same')
    # correct the zero-padding bias at the ends
    norm = np.convolve(np.ones_like(x), k, mode='same')
    return y / norm


def curvature(e, n, smooth_m=20.0, ds=1.0):
    """Signed curvature in rad/m, positive = left turn (counter-clockwise).

    The centreline is a closed loop, so the unwrapped heading gains 2*pi over
    one lap.  Before smoothing it is made periodic (linear term removed) so the
    circular padding does not inject a 2*pi step at the seam; the removed slope
    is added back, so mean(kappa) = 2*pi/L, as it must be for a simple loop.
    """
    de, dn = np.gradient(e), np.gradient(n)
    theta = np.unwrap(np.arctan2(dn, de))
    N = len(theta)
    slope = (theta[-1] - theta[0]) / N          # = 2*pi/N for a simple loop
    theta = theta - slope * np.arange(N)
    theta = gaussian_smooth(theta, smooth_m / ds)
    kappa = np.gradient(theta) / ds + slope / ds
    kappa = gaussian_smooth(kappa, smooth_m / ds)
    return theta, kappa


def segment(kappa, s, kappa_on, kappa_off, min_len, merge_gap, sign):
    """Hysteresis segmentation for one sign (sign=+1 left, -1 right).

    Returns list of dicts with s0, s1, and peak |kappa|.
    """
    k = sign * kappa
    n = len(k)
    mask = k > kappa_off
    # find runs of mask, then grow to kappa_on cores only if the core exists
    runs = []
    i = 0
    while i < n:
        if not mask[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and mask[j + 1]:
            j += 1
        runs.append([i, j])
        i = j + 1
    # handle wrap-around: merge first and last run if they touch the seam
    if len(runs) > 1 and runs[0][0] == 0 and runs[-1][1] == n - 1:
        a = runs.pop()
        b = runs.pop(0)
        runs.insert(0, [a[0] - n, b[1]])
    out = []
    for a, b in runs:
        idx = np.arange(a, b + 1)
        w = idx % n
        if k[w].max() <= kappa_on:
            continue          # never reaches the "definitely a corner" level
        # trim the tail where curvature is below kappa_off already done by mask
        length = (b - a + 1) * (s[1] - s[0])
        out.append({'i0': a, 'i1': b, 's0': a * (s[1] - s[0]), 's1': (b + 1) * (s[1] - s[0]),
                    'len': length, 'kpeak': float(k[w].max()),
                    'apex_s': float(s[w][np.argmax(k[w])])})
    # drop short ones
    out = [c for c in out if c['len'] >= min_len]
    # merge same-sign corners separated by a short gap
    merged = []
    for c in out:
        if merged and (c['s0'] - merged[-1]['s1']) < merge_gap:
            m = merged[-1]
            m['s1'] = c['s1']
            m['len'] = m['s1'] - m['s0']
            if c['kpeak'] > m['kpeak']:
                m['kpeak'], m['apex_s'] = c['kpeak'], c['apex_s']
        else:
            merged.append(dict(c))
    return merged


def detect(e, n, ds=1.0, smooth_m=20.0, kappa_on=1 / 120.0, kappa_off=1 / 250.0,
           min_len=15.0, merge_gap=25.0, radius_floor=3.0):
    """Full pipeline: returns (corner list sorted by s0, theta, kappa, s, L)."""
    e2, n2 = close_loop(e, n)
    eu, nu, su, L = resample(e2, n2, ds)
    theta, kappa = curvature(eu, nu, smooth_m=smooth_m, ds=ds)
    kappa = np.clip(kappa, -1 / radius_floor, 1 / radius_floor)
    left = segment(kappa, su, kappa_on, kappa_off, min_len, merge_gap, +1)
    right = segment(kappa, su, kappa_on, kappa_off, min_len, merge_gap, -1)
    corners = []
    for c in left:
        c['dir'] = 'L'
        corners.append(c)
    for c in right:
        c['dir'] = 'R'
        corners.append(c)
    corners.sort(key=lambda c: c['s0'] % L)
    for i, c in enumerate(corners):
        c['id'] = i + 1
    return corners, theta, kappa, su, L, eu, nu


if __name__ == '__main__':
    e, n, ids = load_enu()
    corners, theta, kappa, su, L, eu, nu = detect(e, n)
    print(f'L = {L:.1f} m, corners = {len(corners)}')
    nl = sum(1 for c in corners if c['dir'] == 'L')
    print(f'left {nl} right {len(corners) - nl}')
    for c in corners:
        print(f"{c['id']:3d} {c['dir']} s={c['s0']:8.1f}..{c['s1']:8.1f} len={c['len']:6.1f} "
              f"R={1/c['kpeak']:7.1f} m apex_s={c['apex_s']:8.1f}")
