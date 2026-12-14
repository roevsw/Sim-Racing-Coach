"""Cross-validate OSM arc length against the German Wikipedia section table
(kilometre marks measured from T13 = 0.000 km), then write the final table.

Input: wiki_sections.csv  (name,km) typed from de.wikipedia 'Nordschleife'
Output: alignment.json, nordschleife_corners.json (rewritten with km columns)
"""
import json
import csv

import numpy as np

import build as B
import corners as C


def load_wiki(path='wiki_sections.csv'):
    rows = []
    for line in open(path):
        name, km = line.rsplit(',', 1)
        rows.append((name.strip(), float(km)))
    return rows


def main():
    ring, nodes, xy, s_at, L, sections, conv, lat0, lon0 = B.assemble()
    e = np.array([xy[n][0] for n in ring])
    n_ = np.array([xy[n][1] for n in ring])

    wiki = load_wiki()
    # map each wiki name to the OSM named section start (arc length s0)
    osm = {s['name']: s['s0'] for s in sections}
    pairs, missing = [], []
    for name, km in wiki:
        key = name.replace('Ausfahrt Breidscheid', 'Breidscheid').replace('Ex-Mühle', 'Exmühle')
        key = key.replace('Caracciola-Karussell', 'Karussell')
        if key in osm:
            pairs.append((key, km * 1000.0, osm[key]))
        else:
            missing.append(name)
    print(f'wiki sections {len(wiki)}, matched to OSM {len(pairs)}, missing {missing}')

    km = np.array([p[1] for p in pairs])
    s = np.array([p[2] for p in pairs])
    # circular offset: the relation start is not the official start, so the
    # difference wraps.  offset = circular mean of (official_m - osm_s) mod L.
    d = (km - s) % L
    ang = 2 * np.pi * d / L
    off = (np.arctan2(np.sin(ang).mean(), np.cos(ang).mean()) % (2 * np.pi)) / (2 * np.pi) * L
    resid = ((km - (s + off) + L / 2) % L) - L / 2
    print(f'circular offset: official_m = osm_s + {off:.1f}  '
          f'(residual RMS {resid.std():.1f} m, max |r| {np.abs(resid).max():.1f} m)')
    for (name, k, ss), r in sorted(zip(pairs, resid), key=lambda z: -abs(z[1]))[:8]:
        print(f'   {name:22s} wiki {k:8.0f}  osm {ss:8.0f}  resid {r:+7.0f}')
    print(f'   ... {len(resid)-8} more within {np.abs(np.sort(np.abs(resid))[-9]):.0f} m')
    # slope test on the residuals: d(resid)/d(official distance)
    u = (s + off) % L
    A = np.vstack([np.ones_like(u), u]).T
    coef, *_ = np.linalg.lstsq(A, resid, rcond=None)
    print(f'slope of residual vs distance: {coef[1]:+.2e} m/m '
          f'-> {abs(coef[1])*20832:.0f} m over a lap (0 would be a perfect scale)')
    a, b = off, 1.0 + coef[1]

    # the OSM arc length of the official origin (official 0 m)
    s_origin = (0.0 - a) / b
    print(f'\nofficial 0 m sits at OSM s = {-off % L:.0f} m '
          f'(OSM T13 section starts at {osm.get("T13"):.0f} m)')
    print(f'table length {L:.1f} m vs official 20832 m; '
          f'measured scale {b:.5f} (official m per OSM m)')

    out = {
        'n_sections_wiki': len(wiki),
        'n_matched': len(pairs),
        'missing_in_osm': missing,
        'fit': {'offset_m': round(float(off), 1), 'slope': round(float(b), 6),
                'residual_rms_m': round(float(resid.std()), 1),
                'residual_max_m': round(float(np.abs(resid).max()), 1)},
        'osm_s_of_official_origin_m': round(float(s_origin), 1),
        'table_length_m': round(L, 1),
        'official_length_m': 20832,
    }
    json.dump(out, open('alignment.json', 'w'), indent=1)

    # ---- rewrite the table with official-distance columns ----------------
    PAR = dict(ds=1.0, smooth_m=20.0, kappa_on=1 / 150.0, kappa_off=1 / 300.0,
               min_len=15.0, merge_gap=25.0)
    gcorners, theta, kappa, su, Lr, eu, nu = C.detect(e, n_, **PAR)

    def to_official(s_osm):
        return (a + b * s_osm) % 20832.0

    for c in gcorners:
        apex = c['apex_s']
        hit = [x for x in sections if x['s0'] <= apex <= x['s1']]
        c['section'] = hit[0]['name'] if hit else None

    # number corners from the official origin (T13), not from the OSM seam
    for c in gcorners:
        c['official_s'] = to_official(c['apex_s'])
    gcorners.sort(key=lambda c: c['official_s'])
    for i, c in enumerate(gcorners):
        c['num'] = i + 1

    KAR_LAT, KAR_LON = 50.371919, 6.98599
    ke, kn = conv(KAR_LAT, KAR_LON)
    i = int(np.argmin(np.hypot(eu - ke, nu - kn)))

    table = {
        'schema': 'simcoach.corner-table/1',
        'game': 'AMS2',
        'track': 'Nuerburgring Nordschleife',
        'layout_id': 'nordschleife-20832',
        'layout_hash': B.geometry_hash(xy, ring),
        'direction': 'forward',
        'length_m': round(L, 1),
        'official_length_m': 20832,
        'provenance': {
            'source': 'OpenStreetMap relation 38566 (route=road, Nuerburgring Nordschleife)',
            'url': 'https://api.openstreetmap.org/api/0.6/relation/38566/full.json',
            'licence': 'ODbL 1.0',
            'calibration': 'de.wikipedia Nordschleife section table, 30 km marks',
        },
        'params': PAR,
        'calibration': {
            'official_m_from_osm_s': {'intercept': round(float(a), 1), 'slope': round(float(b), 6)},
            'residual_rms_m': round(float(resid.std()), 1),
            'residual_max_m': round(float(np.abs(resid).max()), 1),
        },
        'anchor': {
            'name': 'Caracciola-Karussell',
            'osm_node': 305793147,
            's_osm_m': round(float(su[i]), 1),
            'official_m': round(float(to_official(su[i])), 1),
            'wiki_km': 12040,
        },
        'sections': [{'name': x['name'],
                      's_osm_m': round(x['s0'], 1),
                      'official_m': round(float(to_official(x['s0'])), 1)}
                     for x in sections],
        'corners': [{
            'num': c['num'],
            'corner_id': f'NS{int(round(to_official(c["apex_s"]) )):05d}' + c['dir'],
            'dir': c['dir'],
            'apex_official_m': round(float(c['official_s']), 1),
            's0_official_m': round(float(to_official(c['s0'])), 1),
            's1_official_m': round(float(to_official(c['s1'])), 1),
            'r_min_m': round(1 / c['kpeak'], 1),
            'section': c['section'],
        } for c in gcorners],
    }
    json.dump(table, open('nordschleife_corners.json', 'w'), indent=1)
    print(f'\n-> nordschleife_corners.json: {len(table["corners"])} corners numbered '
          f'from the official origin; first: {table["corners"][0]["corner_id"]} '
          f'({table["corners"][0]["section"]}), last: {table["corners"][-1]["corner_id"]} '
          f'({table["corners"][-1]["section"]})')


if __name__ == '__main__':
    main()
