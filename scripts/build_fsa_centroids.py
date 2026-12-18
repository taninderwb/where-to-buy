#!/usr/bin/env python3
"""Derive representative points from a Statistics Canada Census FSA boundary shapefile."""
import argparse, csv, os
import geopandas as gpd
p=argparse.ArgumentParser(); p.add_argument('--input',required=True); p.add_argument('--output',default='data/imports/fsa-centroids.csv'); p.add_argument('--fsa-field',default='CFSAUID'); a=p.parse_args()
gdf=gpd.read_file(a.input)
if a.fsa_field not in gdf.columns: raise SystemExit(f"Field {a.fsa_field!r} not found; fields: {list(gdf.columns)}")
projected=gdf.to_crs('EPSG:3347'); points=gpd.GeoSeries(projected.geometry.representative_point(),crs=projected.crs).to_crs('EPSG:4326')
os.makedirs(os.path.dirname(a.output) or '.',exist_ok=True)
with open(a.output,'w',newline='',encoding='utf-8') as f:
    w=csv.writer(f); w.writerow(['fsa','latitude','longitude'])
    for fsa,pt in zip(gdf[a.fsa_field],points):
        if fsa and pt is not None and not pt.is_empty: w.writerow([str(fsa).strip().upper(),f'{pt.y:.7f}',f'{pt.x:.7f}'])
print(f'Wrote {len(gdf)} representative FSA points to {a.output}')
