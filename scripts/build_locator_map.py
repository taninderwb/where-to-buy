"""Build the portable locator map from Statistics Canada 2021 Census FSA boundaries."""
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

import geopandas as gpd
import shapely
from shapely.geometry import mapping

ROOT = Path(__file__).resolve().parents[1]
source = ROOT / "data/imports/lfsa000b21a_e.shp"
rows = gpd.read_file(source)
# Reduce coastline detail in metres before converting to browser coordinates.
# Simplify each island separately to avoid quadratic comparisons across
# thousands of disconnected Arctic islands in the same postal area.
parts, owners = shapely.get_parts(rows.geometry.to_numpy(), return_index=True)
parts = shapely.simplify(parts, 15, preserve_topology=True)
rows.geometry = shapely.multipolygons(parts, indices=owners)
rows = rows.to_crs(4326)
index = []
with ZipFile(ROOT / "data/postal-areas.zip", "w", ZIP_DEFLATED) as archive:
    for row in rows.itertuples():
        fsa = row.CFSAUID.strip().upper()
        shape = mapping(row.geometry)
        polygons = shape["coordinates"]
        if shape["type"] == "Polygon":
            polygons = [polygons]
        else:
            assert shape["type"] == "MultiPolygon"
        rings = [[[[round(x, 6), round(y, 6)] for x, y in ring] for ring in poly] for poly in polygons]
        index.append([fsa, *row.geometry.bounds])
        archive.writestr(fsa, json.dumps(rings, separators=(",", ":")))
    archive.writestr("index.json", json.dumps(index))
print(len(index), "areas")
