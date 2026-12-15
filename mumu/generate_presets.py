"""Build offline WGS84 track presets from the saved OSM API response."""
from pathlib import Path
import json
import math
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
tree = ET.parse(ROOT / 'track-osm-source.xml').getroot()
nodes = {n.attrib['id']: (float(n.attrib['lat']), float(n.attrib['lon']))
         for n in tree.findall('node')}
ways = {w.attrib['id']: [nodes[n.attrib['ref']] for n in w.findall('nd')]
        for w in tree.findall('way')}
presets = []
for name, inner, relation in [('主操场（中心操场）', '1023544700', '13705724'),
                               ('西操场', '1023639997', '13706666')]:
    source = ways[inner][:-1]
    lat0 = sum(p[0] for p in source) / len(source)
    lon0 = sum(p[1] for p in source) / len(source)
    sx, sy = 111195 * math.cos(math.radians(lat0)), 111195
    xy = [((lon - lon0) * sx, (lat - lat0) * sy) for lat, lon in source]
    # Place the line 1.0 m outward from the mapped inner edge, inside the lanes.
    area = sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(xy,xy[1:]+xy[:1]))
    outward = -1 if area > 0 else 1
    shifted = []
    for i, p in enumerate(xy):
        a, b = xy[(i-1) % len(xy)], xy[(i+1) % len(xy)]
        dx, dy = b[0]-a[0], b[1]-a[1]
        norm = math.hypot(dx,dy)
        shifted.append((p[0]-outward*dy/norm, p[1]+outward*dx/norm))
    points = []
    for a,b in zip(shifted, shifted[1:]+shifted[:1]):
        steps = max(1, math.ceil(math.dist(a,b)/5))
        for j in range(steps):
            f = j / steps
            x,y = a[0]+(b[0]-a[0])*f, a[1]+(b[1]-a[1])*f
            points.append([round(lat0+y/sy,8), round(lon0+x/sx,8)])
    length = sum(math.dist(a,b) for a,b in zip(shifted,shifted[1:]+shifted[:1]))
    presets.append(dict(name=name, points=points, length_m=round(length,2),
                        source=f'https://www.openstreetmap.org/relation/{relation}',
                        inner_way=inner, coordinate_system='WGS84', edge_offset_m=1))
    print(f'{name}: {len(points)} points, {length:.2f} m')
examples = ROOT / 'examples'
examples.mkdir(exist_ok=True)
(examples/'hust-presets.json').write_text(json.dumps(presets,ensure_ascii=False,indent=2),encoding='utf8')
java = ['package lab.route.replay;', '', 'import java.util.*;', '', 'final class TrackPresets {',
        '    static final String[] NAMES = {"主操场（中心操场）", "西操场"};',
        '    private static final double[][][] DATA = {']
for preset in presets:
    java.append('        {')
    java += ['            {%.8f, %.8f},' % tuple(p) for p in preset['points']]
    java.append('        },')
    gpx = '<?xml version="1.0" encoding="UTF-8"?><gpx version="1.1" creator="Route Replay Lab" xmlns="http://www.topografix.com/GPX/1/1"><metadata><copyright author="OpenStreetMap contributors"><license>https://opendatacommons.org/licenses/odbl/1-0/</license></copyright></metadata><trk><name>'+preset['name']+'</name><trkseg>'
    gpx += ''.join('<trkpt lat="%.8f" lon="%.8f"/>' % tuple(p) for p in preset['points']+[preset['points'][0]])
    (examples/('hust-main.gpx' if preset is presets[0] else 'hust-west.gpx')).write_text(gpx+'</trkseg></trk></gpx>',encoding='utf8')
java += ['    };','    static List<Route.Point> points(int index) {',
         '        ArrayList<Route.Point> result = new ArrayList<>();',
         '        for (double[] p : DATA[index]) result.add(new Route.Point(p[0], p[1]));',
         '        return result;', '    }', '}']
(ROOT/'src/lab/route/replay/TrackPresets.java').write_text('\n'.join(java)+'\n',encoding='utf8')
