# Casa Mendosa Find in Store — SQLite local POC

## Implemented
- Pan or zoom, then choose **Search this area** to update the current bread's stores without moving the map. Changing breads reuses the last searched bounds. **Recenter** repeats the search for the current postal area when one is available.
- `GET /api/stores?sku=MOCK-RD-0001&bbox=-79.6,43.55,-79.2,43.85` accepts west, south, east, north in degrees instead of an FSA. Results include the full match count and up to 50 stores nearest the map centre. Map bounds use the stored coordinates, which are approximate for locations assigned an FSA centroid.
- Numbered pins group nearby results. Select one to zoom in or pick a store when multiple stores have the same coordinates.
- SQLite store master, store–SKU pairings, FSA representative points and snapshot metadata.
- `GET /api/stores?sku=...&fsa=...` reads SQLite in read-only mode; shopper lookup never writes.
- Store FSA is derived from the first three characters of each store's Canadian postal code.
- FSA validation, unsupported-FSA handling, 25 km radius, nearest-first sorting, max 10 results.
- Manual CSV snapshot import with validation before publish and one SQLite transaction. Failed validation/import leaves the previous published snapshot unchanged.
- Duplicate pairings and unknown store IDs are rejected. SKUs remain TEXT, preserving leading zeroes.
- Shopper wording is “Carried at this location”; no live inventory or price claims.

## Store master supplied for this iteration
`data/imports/store-master.csv` is the uploaded `Store master.csv`. It contains 20 records with `store_id`, `retailer_name`, `store_name`, `address`, `city`, `province`, and `postal_code`. The FSA is derived from `postal_code`; it is not manually typed into the store master. The 20 distinct FSAs in this file are listed in `data/imports/store-fsa-list.csv` as a checklist for the reference-data build.

**Important data-quality warning:** all 20 rows are explicitly mock data (`Mock ...`, `MOCK-ST...`, and `Example Street (fictional)`). The importer detects these rows, marks them as demo/unapproved, and requires `--allow-demo-stores` to import them. The API/UI labels them as DEMO and does not provide directions. They are not real retailer locations or verified postal codes.

The mapping file `data/imports/store-product-mapping.csv` has 77 pairings for these 20 store IDs and 9 mock product SKUs. These are not verified manufacturer SKUs.

## FSA reference and distance precision
Download and extract the Statistics Canada Census Forward Sortation Area Boundary File. Install the optional geospatial dependency and derive representative points:

```bash
python -m pip install -r requirements-import.txt
python scripts/build_fsa_centroids.py --input /path/to/FSA-boundaries.shp --output data/imports/fsa-centroids.csv
```

The script defaults to the `CFSAUID` field; use `--fsa-field FIELD` if the downloaded vintage uses another identifier field. It calculates a representative point inside each FSA in EPSG:3347 and outputs WGS84 latitude/longitude.

The importer derives each store's FSA from its postal code and joins it to the FSA reference file. If the store master has no `latitude` and `longitude` columns, the store is assigned its FSA representative point. Distances are then **FSA-centroid estimates**, not exact store distances. For production-quality 25 km filtering and accurate distance ordering, add verified store-level `latitude` and `longitude` columns to the master. The postal code is still used to derive and retain `store_fsa`.

Statistics Canada census FSA geography is a reference approximation and may not match Canada Post's current delivery FSA boundaries exactly. It is not a postal-address validation service.

## Import a complete snapshot
The store master columns required by the importer are:

`store_id,retailer_name,store_name,address,city,province,postal_code`

Optional columns:
- `latitude` and `longitude`: provide both to use verified store-level coordinates.
- `approved_for_shoppers`: set to `true` only after confirming the location is approved for public display.
- `is_demo`: optional explicit demo flag; mock/fictional data is also auto-detected.

The mapping columns are `store_id,sku`; the FSA reference columns are `fsa,latitude,longitude`.

For the supplied mock files, after generating the StatsCan FSA reference:

```bash
python import_data.py --stores data/imports/store-master.csv --mapping data/imports/store-product-mapping.csv --fsas data/imports/fsa-centroids.csv --allow-demo-stores
```

For a verified real store master, include `approved_for_shoppers=true` for each approved row (or use `--approve-stores` only after manually verifying every non-demo location). Do not pass `--allow-demo-stores` for a real shopper-facing import.

Each import is treated as a complete snapshot. Missing store–SKU pairs disappear after successful publish. Any validation or insert failure rolls back and leaves the previous snapshot available. The importer is a local CLI, not a public endpoint.

## Run and test

```bash
python server.py
```

Open http://localhost:8000. Health endpoint: http://localhost:8000/api/health. Example API request after import:

```text
http://localhost:8000/api/stores?sku=MOCK-CM-0001&fsa=L5N
```

The shopper enters the first three characters of their own Canadian postal code. The API returns stores carrying the selected SKU, within 25 km of the shopper FSA reference point, nearest first, with at most 10 results. Distances are marked approximate whenever store-level coordinates are not supplied.

No Shopify, Azure, operational-system, pricing, live inventory, or external geocoding integration is included. Directions links for approved records use the supplied street address.

## Confirm data meaning before real use
This implementation assumes the product mapping is a complete current assortment/ranging snapshot: a missing store–SKU pairing means the product is no longer carried there. Confirm the source represents maintained assortment, not individual deliveries or historical shipments. A delivery record alone does not prove current assortment.

## Interactive store map

With the included SQLite snapshot, run `python server.py` from the project folder and open http://127.0.0.1:8000/. Select the default product, enter L5N and click Find Stores or press Enter. Select a card to focus its marker.

Leaflet 1.9.4 and its license are bundled in `assets/leaflet/`. The initial view shows Toronto. OpenStreetMap tiles require internet access and tile requests reveal the displayed area to the tile provider. SKU and FSA searches remain local. Demo markers may represent approximate postal areas. The store list works without tiles or Leaflet.

Open http://127.0.0.1:8000/test-map.html for browser checks against the demo snapshot. The checks deliberately block external images and simulate a missing Leaflet script, so browser console errors for those resources are expected.

## Optional location suggestions

On supported product pages and Where to Buy, a suggested postal area triggers a store search once the SKU is ready. Changing breads with a valid area refreshes the results. Manual edits cancel pending requests. Enter or Find stores submits a typed area. Locate Me requests permission and searches on a successful match.

### Render IP lookup

On Render the first X-Forwarded-For entry provides a location hint only. Never use it for authentication. The app looks up that address locally in data/ca-ip-ranges.csv.gz. No individual request data is saved. City estimates can differ from a shopper's postal area, particularly for VPNs and mobile networks. Missing matches leave manual search available.

Derived from [DB-IP City Lite](https://db-ip.com/db/download/ip-to-city-lite), December 2026, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The Canadian ranges are mapped to approximate Census postal areas using the boundary file described below. Both widget layouts credit DB-IP. To refresh, download the latest CSV gzip file and run python scripts/build_ip_ranges.py PATH_TO_CSV_GZ with the import dependencies installed. Commit the rebuilt Canadian extract. Updates are manual.

### Optional local GeoLite2 override

From the project directory in PowerShell, install the dependencies and download the gzip archive from [wp-statistics/GeoLite2-City](https://github.com/wp-statistics/GeoLite2-City). This mirror requires no API key. Stop the server before replacing an existing database.

```powershell
python -m pip install -r requirements-import.txt
New-Item -ItemType Directory -Force data/geolocation
curl.exe -fSL https://raw.githubusercontent.com/wp-statistics/GeoLite2-City/HEAD/GeoLite2-City.mmdb.gz -o data/geolocation/GeoLite2-City.mmdb.gz
python -c "import gzip,pathlib; p=pathlib.Path('data/geolocation/GeoLite2-City.mmdb.gz'); p.with_suffix('').write_bytes(gzip.decompress(p.read_bytes()))"
python -c "from geoip2.database import Reader; r=Reader('data/geolocation/GeoLite2-City.mmdb'); print(r.metadata().database_type, r.metadata().build_epoch); r.close()"
```

The last command should print GeoLite2-City and a build timestamp. Both files are excluded from Git. The server only reads the uncompressed file. It never downloads updates.

### Run the demo

Run `python run_demo.py` for a test-IP demo at http://127.0.0.1:8001/ alongside the normal server. The launcher sets the test IP only for its own process. Use the commands below to configure the regular server instead.

```powershell
$env:LOCATOR_TEST_IP = '207.35.133.98'
python server.py
```

Open http://127.0.0.1:8000/ and check http://127.0.0.1:8000/api/location/ip-suggestion for the current result. The database can change. A public IP must resolve to Canada and supply a usable postal code with a published FSA. No city or coordinate fallback is used.

To return to normal mode, stop the process with Ctrl+C and restart in the same shell.

```powershell
Remove-Item Env:LOCATOR_TEST_IP -ErrorAction SilentlyContinue
python server.py
```

Outside Render, local mode uses the socket peer address. This local server listens on loopback, so an unavailable result with reason non_public_ip is expected. Render ignores the test IP override.

### Locate Me and privacy

Use localhost or HTTPS. Only clicking Locate Me requests browser permission. The browser can be more precise than IP location, but neither confirms an FSA. POST /api/location/browser sends latitude and longitude to the locator server (Render for Shopify). The server checks the point against data/postal-areas.zip using Python's standard library. The archive is adapted from Statistics Canada, 2021 Census Forward Sortation Area Boundary File, under the Statistics Canada Open Licence. This adaptation does not constitute an endorsement by Statistics Canada. Rebuild it with python scripts/build_locator_map.py after extracting lfsa000b21a_e.shp and matching sidecars into data/imports and installing requirements-import.txt. Boundaries are simplified with a 15 m tolerance, so suggestions near edges can differ. Ambiguous, unsupported, missing or failed matches leave manual entry available. Census boundaries and device coordinates can differ from postal delivery areas.

The server does not persist coordinates or IP addresses and suppresses HTTP access logs. Both methods check the published SQLite reference table read-only. Neither uses a remote lookup service. Browser position providers are controlled by the browser and OS. Map tiles remain a separate network dependency.

Run `python -m unittest discover -v` and open /test-map.html on the running server for mocked permission and suggestion tests.

### Attribution and maintenance

This product includes GeoLite Data created by MaxMind, available from [MaxMind](https://www.maxmind.com/). Review the [GeoLite EULA](https://www.maxmind.com/en/geolite/eula) and [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) terms for copyrightable data. Retain attribution, identify changes and apply share-alike terms to shared adaptations where applicable. Review redistribution rights before distributing data or deploying a public service. Refresh promptly and destroy superseded copies, including archives, within 30 days of an updated release. Remove all copies immediately on license termination.
