"""Build the Nordschleife corner reference table.

Single entry point: OSM relation 38566 -> ordered centreline -> named sections
+ geometric corners -> nordschleife_corners.json

Run:  python3 build.py
Inputs: rel38566.json (OSM API /api/0.6/relation/38566/full.json)
"""
import csv
import hashlib
import json
import math
import datetime

import numpy as np

import corners as C

R = 6378137.0
F = 1 / 298.257223563
E2 = F * (2 - F)


def ecef(lat, lon, h=0.0):
    la, lo = math.radians(lat), math.radians(lon)
    n = R / math.sqrt(1 - E2 * math.sin(la) ** 2)
    return ((n + h) * math.cos(la) * math.cos(lo),
            (n + h) * math.cos(la) * math.sin(lo),
            (n * (1 - E2) + h) * math.sin(la))


def enu_maker(lat0, lon0):
    x0, y0, z0 = ecef(lat0, lon0)
    la, lo = math.radians(lat0), math.radians(lon0)
    sl, cl, so, co = math.sin(la), math.cos(la), math.sin(lo), math.cos(lo)

    def conv(lat, lon):
        x, y, z = ecef(lat, lon)
        dx, dy, dz = x - x0, y - y0, z - z0
        return (-so * dx + co * dy, -sl * co * dx - sl * so * dy + cl * dz)
    return conv


def assemble():
    d = json.load(open('rel38566.json'))
    nodes = {e['id']: (e['lat'], e['lon']) for e in d['elements'] if e['type'] == 'node'}
    ways = {e['id']: list(e['nodes']) for e in d['elements'] if e['type'] == 'way'}
    tags = {e['id']: e.get('tags', {}) for e in d['elements'] if e['type'] == 'way'}
    rel = [e for e in d['elements'] if e['type'] == 'relation'][0]
    order = [m['ref'] for m in rel['members'] if m['type'] == 'way']

    # chain the ordered member ways into one closed ring (see assemble.py)
    remaining = list(order)
    chain = list(ways[remaining.pop(0)])
    while remaining:
        end = chain[-1]
        for wid in remaining:
            w = ways[wid]
            if w[0] == end:
                chain.extend(w[1:])
                remaining.remove(wid)
                break
            if w[-1] == end:
                chain.extend(w[::-1][1:])
                remaining.remove(wid)
                break
        else:
            raise AssertionError(f'chain broken, {len(remaining)} ways left')
    ring = chain
    assert ring[0] == ring[-1], 'ring way is not closed'

    lat0 = sum(nodes[n][0] for n in ring) / len(ring)
    lon0 = sum(nodes[n][1] for n in ring) / len(ring)
    conv = enu_maker(lat0, lon0)
    xy = {n: conv(*nodes[n]) for n in ring}

    s_at = [0.0]
    for a, b in zip(ring[:-1], ring[1:]):
        s_at.append(s_at[-1] + math.hypot(xy[b][0] - xy[a][0], xy[b][1] - xy[a][1]))
    L = s_at[-1]

    # named sections: each sub-section way says which part of the ring it is
    idx = {n: i for i, n in enumerate(ring)}
    sections = []
    for wid in order:
        w = ways[wid]
        if len(w) < 2:
            continue
        if w[0] not in idx or w[-1] not in idx:
            continue
        i0, i1 = idx[w[0]], idx[w[-1]]
        if i0 > i1:
            i0, i1 = i1, i0
        if i1 - i0 < 1:
            continue
        sections.append({'way': wid, 'name': tags[wid].get('name', ''),
                         's0': s_at[i0], 's1': s_at[i1]})
    # keep only named sections and merge consecutive ways of the same name
    # (OSM splits a named section across several ways, e.g. Breidscheid x3)
    named_secs = [x for x in sections if x['name']]
    named_secs.sort(key=lambda x: x['s0'])
    merged = []
    for x in named_secs:
        if merged and merged[-1]['name'] == x['name'] and x['s0'] - merged[-1]['s1'] < 1.0:
            merged[-1]['s1'] = x['s1']
        else:
            merged.append(dict(x))
    sections = merged
    return ring, nodes, xy, s_at, L, sections, conv, lat0, lon0


def geometry_hash(xy, ring, quantum=1.0):
    """Layout hash: invariant to start point, traversal direction and rotation,
    sensitive to any real change of shape.  Points are quantised then sorted."""
    pts = sorted({(round(xy[n][0] / quantum), round(xy[n][1] / quantum)) for n in ring})
    h = hashlib.sha256()
    for p in pts:
        h.update(f'{p[0]},{p[1]};'.encode())
    return h.hexdigest()


def main():
    ring, nodes, xy, s_at, L, sections, conv, lat0, lon0 = assemble()
    e = np.array([xy[n][0] for n in ring])
    n_ = np.array([xy[n][1] for n in ring])
    print(f'ring vertices {len(ring)}  L={L:.1f} m  origin ({lat0:.7f},{lon0:.7f})')
    print(f'sections: {len(sections)}  named: {sum(1 for s in sections if s["name"])}')

    # geometric corners at the reference parameter set
    PAR = dict(ds=1.0, smooth_m=20.0, kappa_on=1 / 150.0, kappa_off=1 / 300.0,
               min_len=15.0, merge_gap=25.0)
    gcorners, theta, kappa, su, Lr, eu, nu = C.detect(e, n_, **PAR)
    print(f'geometric corners at 1/150 -> {len(gcorners)}')

    # match each geometric corner to a named section (by apex)
    for c in gcorners:
        apex = c['apex_s']
        hit = [s for s in sections if s['name'] and s['s0'] <= apex <= s['s1']]
        c['section'] = hit[0]['name'] if hit else None

    # Karussell anchor from the OSM POI node, stored as a fixed coordinate
    KAR_LAT, KAR_LON = 50.371919, 6.98599
    ke, kn = conv(KAR_LAT, KAR_LON)
    dmin = np.hypot(eu - ke, nu - kn)
    i = int(np.argmin(dmin))
    kar_s = float(su[i])
    print(f'Karussell POI -> s={kar_s:.1f} m (lateral {dmin[i]:.1f} m), '
          f'kappa={kappa[i]:+.5f} R={1/abs(kappa[i]):.1f} dir={"L" if kappa[i] > 0 else "R"}')

    table = {
        'schema': 'simcoach.corner-table/1',
        'game': 'AMS2',
        'track': 'Nuerburgring Nordschleife',
        'layout_id': 'nordschleife-20832',
        'layout_hash': geometry_hash(xy, ring),
        'direction': 'forward',
        'length_m': round(L, 1),
        'official_length_m': 20832,
        'provenance': {
            'source': 'OpenStreetMap relation 38566 (route=road, name=Nuerburgring Nordschleife)',
            'url': 'https://api.openstreetmap.org/api/0.6/relation/38566/full.json',
            'osm_relation': 38566,
            'licence': 'ODbL 1.0',
            'retrieved': datetime.date.today().isoformat(),
            'enu_origin': {'lat': round(lat0, 7), 'lon': round(lon0, 7)},
        },
        'params': PAR,
        'anchor': {
            'name': 'Caracciola-Karussell apex',
            'osm_node': 305793147,
            'lat': KAR_LAT, 'lon': KAR_LON,
            's_m': round(kar_s, 1),
            'note': 'arc-length s is measured from OSM ring node %d; the offset to '
                    'the game lap_dist_m origin is measured once from a real lap '
                    '(see origin_shift_m)' % ring[0],
        },
        'origin_shift_m': None,
        'sections': [{'name': s['name'], 's0_m': round(s['s0'], 1), 's1_m': round(s['s1'], 1)}
                     for s in sections],
        'corners': [{
            'num': c['id'],
            'dir': c['dir'],
            's0_m': round(c['s0'], 1),
            's1_m': round(c['s1'], 1),
            'apex_s_m': round(c['apex_s'], 1),
            'r_min_m': round(1 / c['kpeak'], 1),
            'section': c['section'],
        } for c in gcorners],
    }
    with open('nordschleife_corners.json', 'w') as f:
        json.dump(table, f, indent=1)
    print('hash', table['layout_hash'][:16], '-> nordschleife_corners.json')

    # match quality against named sections
    named = [c for c in gcorners if c['section']]
    print(f'geometric corners inside a named section: {len(named)}/{len(gcorners)}')
    for want in ['Karussell', 'Schwalbenschwanz', 'Mini-Karussell', 'Brünnchen',
                 'Pflanzgarten', 'Bergwerk', 'Aremberg', 'Flugplatz']:
        sec = next((s for s in sections if s['name'] == want), None)
        if not sec:
            continue
        ins = [c for c in gcorners if sec['s0'] <= c['apex_s'] <= sec['s1']]
        print(f'  {want:18s} section {sec["s0"]:7.0f}..{sec["s1"]:7.0f} '
              f'-> {len(ins)} corner(s) '
              + ' '.join(f'{c["dir"]}@{c["apex_s"]:.0f}/R{1/c["kpeak"]:.0f}' for c in ins))


if __name__ == '__main__':
    main()
