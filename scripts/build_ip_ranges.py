"""Build Canadian IP ranges from DB-IP City Lite CSV and our Census boundaries."""
import csv
import gzip
import ipaddress
import json
import sys
from pathlib import Path
from zipfile import ZipFile

import shapely

root = Path(__file__).resolve().parents[1]
areas = []
with ZipFile(root / 'data/postal-areas.zip') as archive:
    for code, *_ in json.loads(archive.read('index.json')):
        geometry = shapely.from_geojson(b'{"type":"MultiPolygon","coordinates":' + archive.read(code) + b'}')
        areas.append((code, geometry))
tree = shapely.STRtree([geom for _, geom in areas])
locations = {}
ranges = []
with gzip.open(sys.argv[1], 'rt', encoding='utf8', newline='') as data:
    for row in csv.reader(data):
        if row[3] != 'CA':
            continue
        start, end = map(ipaddress.ip_address, row[:2])
        point = tuple(map(float, (row[7], row[6])))
        if point not in locations:
            matches = tree.query(shapely.Point(*point), predicate='within')
            locations[point] = areas[matches[0]][0] if len(matches) == 1 else None
        code = locations[point]
        if code:
            ranges.append((int(start), int(end), code))

ranges.sort()
assert len(ranges) > 1000
assert all(a[1] < b[0] for a, b in zip(ranges, ranges[1:]))
with gzip.open(root / 'data/ca-ip-ranges.csv.gz', 'wt', encoding='ascii', newline='') as out:
    csv.writer(out).writerows(ranges)
print(len(ranges), 'ranges,', len(locations), 'locations')
