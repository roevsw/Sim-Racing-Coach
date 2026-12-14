"""Corrected failure-mode experiments (supersedes the E1/E4 in experiments.py).

D1  direction test on F(i) vs F(-i): forward vs reversed hypothesis
D2  origin+scale recovery from a simulated lap whose s-origin is really shifted
D3  runtime assignment by table interval lookup, error budget
D4  apex spacing (how close can two corners be)
"""
import json
import math

import numpy as np

import corners as C
import build as B
import experiments as X

PAR = dict(ds=1.0, smooth_m=20.0, kappa_on=1 / 150.0, kappa_off=1 / 300.0,
           min_len=15.0, merge_gap=25.0)


def main():
    ring, xy, e, n, s_at, L, sections = X.load()
    ref = X.detect(e, n)
    su_r, ka_r, L_r = X.signed_curv_profile(e, n)
    out = {}

    # ---- D4 apex spacing --------------------------------------------------
    apex = np.array([c['apex_s'] for c in ref['corners']])
    gap = np.diff(np.append(apex, apex[0] + L_r))
    print(f'D4 apex spacing: min {gap.min():.0f} m, p10 {np.percentile(gap,10):.0f} m, '
          f'median {np.median(gap):.0f} m, max {gap.max():.0f} m')
    i = int(np.argmin(gap))
    print(f'   closest pair: corner {i+1} apex {apex[i]:.0f} -> corner '
          f'{(i+1)%len(apex)+1} apex {apex[(i+1)%len(apex)]:.0f}  ({gap[i]:.0f} m)')
    out['D4'] = {'min_apex_gap_m': round(float(gap.min()), 1),
                 'median_apex_gap_m': round(float(np.median(gap)), 1)}

    # ---- D1 direction test ------------------------------------------------
    # simulate a lap of the track driven in the SAME direction, other line,
    # other world frame, sampled as a driver would (0.8 m spacing)
    ve, vn = X.smooth_path(e, n, 15.0)
    ve, vn = ve[:-1], vn[:-1]
    ve, vn = X.similarity(ve, vn, 37.0, 0.999, 1e5, -4e4)
    su_v, ka_v, L_v = X.signed_curv_profile(ve, vn)
    grid = np.arange(0, L_v, 0.8)
    k_lap = np.interp(grid, su_v, ka_v)

    # forward hypothesis: k_lap(s) = + k_tab(s + shift)
    # reversed hypothesis: k_lap(s) = - k_tab(-s + shift)   (i.e. table traversed backwards)
    shifts = np.arange(0, L_r, 2.0)
    best_f = max((X.corr(np.interp((grid + sh) % L_r, su_r, ka_r), k_lap), sh) for sh in shifts)
    tab_rev = np.interp((-grid + 0) % L_r, su_r, ka_r)
    best_r = max((X.corr(np.interp((grid + sh) % L_r, su_r[::-1][::-1], ka_r) * 0 - 
                         np.interp(((-grid) + sh) % L_r, su_r, ka_r), k_lap), sh) for sh in shifts)
    print(f'\nD1 direction test: forward best corr {best_f[0]:+.3f} at shift {best_f[1]:.0f} m; '
          f'reversed best corr {best_r[0]:+.3f} at shift {best_r[1]:.0f} m')
    print(f'   margin {best_f[0] - best_r[0]:+.3f} -> direction is '
          f'{"FORWARD" if best_f[0] > best_r[0] else "REVERSED"}, '
          f'decision is unambiguous when margin > 0.5')
    out['D1'] = {'forward_corr': round(best_f[0], 3), 'forward_shift_m': float(best_f[1]),
                 'reversed_corr': round(best_r[0], 3), 'reversed_shift_m': float(best_r[1])}

    # same test on a genuinely reversed lap: must invert the verdict
    su_b, ka_b, L_b = X.signed_curv_profile(e[::-1], n[::-1])
    grid_b = np.arange(0, L_b, 0.8)
    k_back = np.interp(grid_b, su_b, ka_b)
    bf = max((X.corr(np.interp((grid_b + sh) % L_r, su_r, ka_r), k_back), sh) for sh in shifts)
    br = max((X.corr(-np.interp(((-grid_b) + sh) % L_r, su_r, ka_r), k_back), sh) for sh in shifts)
    print(f'   control (reversed lap): forward {bf[0]:+.3f}, reversed {br[0]:+.3f} -> '
          f'{"FORWARD" if bf[0] > br[0] else "REVERSED"}')
    out['D1']['control_reversed_lap'] = {'forward_corr': round(bf[0], 3),
                                        'reversed_corr': round(br[0], 3)}

    # ---- D2 origin + scale recovery --------------------------------------
    SHIFT = 1234.0
    # lap whose own s=0 sits at physical s=SHIFT: roll the sample grid
    k_lap_shifted = np.interp((grid + SHIFT) % L_v, su_v, ka_v)
    best, bs = None, -2
    for sh in shifts:
        r = X.corr(np.interp((grid + sh) % L_r, su_r, ka_r), k_lap_shifted)
        if r > bs:
            bs, best = r, sh
    err = (best - SHIFT + L_r / 2) % L_r - L_r / 2
    print(f'\nD2 origin recovery: true {SHIFT:.0f} m, recovered {best:.0f} m, '
          f'error {err:+.0f} m, corr {bs:+.3f}')
    out['D2'] = {'true_shift_m': SHIFT, 'recovered_shift_m': float(best),
                 'error_m': round(float(err), 1), 'corr': round(bs, 3)}

    # ---- D3 interval assignment ------------------------------------------
    # runtime assignment is a pure table lookup in calibrated lap distance:
    #   u = (lap_dist_m - origin_shift_m) * scale     (mod L_table)
    #   corner_id = k  iff  s0_k <= u < s1_k   else 0
    scale = L / 20832.0            # table metres per game metre
    corners = ref['corners']
    bounds = [(c['s0'], c['s1'], c['id']) for c in corners]

    def assign(u):
        u = u % L
        for s0, s1, cid in bounds:
            if s0 <= u < s1:
                return cid
        return 0

    # the same lap, its own arc length, translated into "game lap_dist" via the
    # scale factor above; measure how many rows land in a different corner than
    # the reference lap does at the same fraction of the lap
    frac = np.linspace(0, 1, 20000, endpoint=False)
    u_ref = frac * 20832.0
    u_lap = frac * 20832.0 * (L_v / L_r)   # the other driver's lap is shorter
    a_ref = np.array([assign(u * scale) for u in u_ref])
    a_lap = np.array([assign(u * scale) for u in u_lap])
    agree = float((a_ref == a_lap).mean())
    drift = (20832.0 - L) * scale           # drift if the official length is trusted
    print(f'\nD3 interval assignment: lap-to-table length ratio {L_v/L_r:.5f}')
    print(f'   rows reassigned when the scale is off by that ratio: {(1-agree)*100:.2f}%')
    print(f'   drift by the end of a lap if the official length is used as the '
          f'table length: {abs(20832.0 - L):.1f} m (scale {scale:.5f}); '
          f'min apex spacing is {gap.min():.0f} m')
    out['D3'] = {'length_ratio': round(float(L_v / L_r), 5),
                 'rows_reassigned': round(1 - agree, 4),
                 'drift_official_length_m': round(abs(20832.0 - L), 1),
                 'scale_used': round(scale, 5),
                 'min_apex_gap_m': round(float(gap.min()), 1)}

    json.dump(out, open('experiments2.json', 'w'), indent=1)
    print('\n-> experiments2.json')


if __name__ == '__main__':
    main()
