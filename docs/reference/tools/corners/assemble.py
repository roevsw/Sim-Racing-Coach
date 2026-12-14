"""Assemble OSM relation 38566 (Nuerburgring Nordschleife) into one ordered polyline.

Input : rel38566.json  (api.openstreetmap.org /api/0.6/relation/38566/full.json)
Output: nordschleife_enu.csv  columns: idx,node_id,lat,lon,east_m,north_m,cum_m
        assemble_report.txt
"""
import json
import math
import sys

R = 6378137.0
F = 1 / 298.257223563
E2 = F * (2 - F)


def geodetic_to_ecef(lat, lon, h=0.0):
    la, lo = math.radians(lat), math.radians(lon)
    n = R / math.sqrt(1 - E2 * math.sin(la) ** 2)
    x = (n + h) * math.cos(la) * math.cos(lo)
    y = (n + h) * math.cos(la) * math.sin(lo)
    z = (n * (1 - E2) + h) * math.sin(la)
    return x, y, z


def make_enu(lat0, lon0):
    x0, y0, z0 = geodetic_to_ecef(lat0, lon0)
    la, lo = math.radians(lat0), math.radians(lon0)
    sl, cl, so, co = math.sin(la), math.cos(la), math.sin(lo), math.cos(lo)

    def conv(lat, lon):
        x, y, z = geodetic_to_ecef(lat, lon)
        dx, dy, dz = x - x0, y - y0, z - z0
        e = -so * dx + co * dy
        n = -sl * co * dx - sl * so * dy + cl * dz
        u = cl * co * dx + cl * so * dy + sl * dz
        return e, n, u

    return conv


def main():
    d = json.load(open('rel38566.json'))
    nodes = {e['id']: (e['lat'], e['lon']) for e in d['elements'] if e['type'] == 'node'}
    ways = {e['id']: list(e['nodes']) for e in d['elements'] if e['type'] == 'way'}
    rel = [e for e in d['elements'] if e['type'] == 'relation'][0]
    order = [m['ref'] for m in rel['members'] if m['type'] == 'way']

    remaining = list(order)
    chain = list(ways[remaining.pop(0)])
    log = [f'ways in relation: {len(order)}, nodes: {len(nodes)}']
    flips = 0
    gaps = []
    while remaining:
        end = chain[-1]
        best = None
        for wid in remaining:
            w = ways[wid]
            if w[0] == end:
                best = (wid, w, False)
                break
            if w[-1] == end:
                best = (wid, w, True)
                break
        if best is None:
            # find nearest connexion by coordinates
            lat_e, lon_e = nodes[end]
            cand = []
            for wid in remaining:
                for k in (0, -1):
                    lat, lon = nodes[ways[wid][k]]
                    dm = math.hypot((lat - lat_e) * 111320, (lon - lon_e) * 111320 * math.cos(math.radians(lat_e)))
                    cand.append((dm, wid, k == -1))
            cand.sort()
            dm, wid, rev = cand[0]
            gaps.append((wid, dm))
            best = (wid, ways[wid], rev)
        wid, w, rev = best
        remaining.remove(wid)
        if rev:
            w = w[::-1]
            flips += 1
        chain.extend(w[1:])

    log.append(f'flipped ways: {flips}')
    log.append(f'discontinuities (nearest-join): {len(gaps)} {gaps[:10]}')
    # drop consecutive duplicate node ids
    seq = [chain[0]]
    for n in chain[1:]:
        if n != seq[-1]:
            seq.append(n)
    log.append(f'polyline vertices: {len(seq)}')
    closed = seq[0] == seq[-1]
    log.append(f'first node {seq[0]} last node {seq[-1]} closed={closed}')

    lat0 = sum(nodes[n][0] for n in seq) / len(seq)
    lon0 = sum(nodes[n][1] for n in seq) / len(seq)
    conv = make_enu(lat0, lon0)
    log.append(f'ENU origin lat0={lat0:.7f} lon0={lon0:.7f}')

    rows = []
    cum = 0.0
    prev = None
    for i, n in enumerate(seq):
        lat, lon = nodes[n]
        e, nn, u = conv(lat, lon)
        if prev is not None:
            cum += math.hypot(e - prev[0], nn - prev[1])
        prev = (e, nn)
        rows.append((i, n, lat, lon, e, nn, u, cum))
    log.append(f'total 2D length (m): {cum:.1f}')

    with open('nordschleife_enu.csv', 'w') as f:
        f.write('idx,node_id,lat,lon,east_m,north_m,up_m,cum_m\n')
        for r in rows:
            f.write(f'{r[0]},{r[1]},{r[2]:.8f},{r[3]:.8f},{r[4]:.3f},{r[5]:.3f},{r[6]:.3f},{r[7]:.2f}\n')
    open('assemble_report.txt', 'w').write('\n'.join(log) + '\n')
    print('\n'.join(log))


main()
