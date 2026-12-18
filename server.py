from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from contextlib import closing
import ipaddress
import gzip
from bisect import bisect_right
from functools import lru_cache
from zipfile import ZipFile, BadZipFile
from urllib.parse import urlparse,parse_qs,quote_plus
import json,math,re,sqlite3,os
ROOT=Path(__file__).parent; DB=ROOT/'data'/'locator.sqlite3'
PRODUCTS=json.loads((ROOT/'data'/'products.json').read_text(encoding='utf-8'))
FSA_RE=re.compile(r'^[A-Z][0-9][A-Z]$'); RADIUS_KM=25; MAX_RESULTS=10
AREA_LIMIT = 50
def haversine(a,b,c,d):
    r=6371.0088; p1,p2=math.radians(a),math.radians(c); dp=math.radians(c-a); dl=math.radians(d-b)
    x=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2*r*math.asin(math.sqrt(x))
def connect_readonly():
    if not DB.exists(): raise RuntimeError('Local locator database has not been imported.')
    return sqlite3.connect(f'file:{DB}?mode=ro',uri=True,timeout=5)
MMDB = ROOT / 'data/geolocation/GeoLite2-City.mmdb'
BOUNDARIES = ROOT / 'data/postal-areas.zip'


def suggestion(source, demo=False, *, fsa=None, reason=None):
    if fsa:
        if not FSA_RE.fullmatch(fsa):
            reason = 'invalid_fsa'
        else:
            try:
                with closing(connect_readonly()) as db:
                    if not db.execute('SELECT 1 FROM fsa_centroids WHERE fsa=?', (fsa,)).fetchone():
                        reason = 'unsupported_fsa'
            except (RuntimeError, sqlite3.Error):
                reason = 'reference_unavailable'
    result = dict(source=source, is_demo=demo, is_confirmed=False,
                  status='unavailable' if reason else 'suggested', fsa=None if reason else fsa)
    if reason:
        result['reason'] = reason
    return result


IP_RANGES = ROOT / 'data/ca-ip-ranges.csv.gz'


@lru_cache(maxsize=1)
def canadian_ranges():
    # Cache the public dataset only, never individual visitor lookups.
    with gzip.open(IP_RANGES, 'rt', encoding='ascii') as data:
        return tuple((int(start), int(end), code)
                     for start, end, code in (line.strip().split(',') for line in data))


def visitor_address(peer, headers):
    # Only use forwarding information behind Render, for approximate location only.
    if os.getenv('RENDER') == 'true':
        return headers.get('X-Forwarded-For', '').split(',')[0].strip()
    return peer


def city_suggestion(address, demo):
    try:
        ranges = canadian_ranges()
    except (OSError, EOFError, ValueError):
        return suggestion('ip', demo, reason='database_unreadable')
    number = int(address)
    index = bisect_right(ranges, number, key=lambda row: row[0]) - 1
    if index < 0 or number > ranges[index][1]:
        return suggestion('ip', demo, reason='ip_not_found')
    result = suggestion('ip', demo, fsa=ranges[index][2])
    result['provider'] = 'db-ip'
    return result


def ip_suggestion(remote):
    configured = '' if os.getenv('RENDER') == 'true' else os.getenv('LOCATOR_TEST_IP', '').strip()

    def unavailable(reason):
        return suggestion('ip', bool(configured), reason=reason)

    try:
        address = ipaddress.ip_address(configured or remote)
    except ValueError:
        return unavailable('invalid_ip')
    if not address.is_global or address.is_multicast or address.is_reserved or address.is_loopback or address.is_private:
        return unavailable('non_public_ip')
    if os.getenv('RENDER') == 'true' or (not MMDB.is_file() and IP_RANGES.is_file()):
        return city_suggestion(address, bool(configured))
    if not MMDB.is_file():
        return unavailable('database_missing')
    try:
        from geoip2.database import Reader
        from geoip2.errors import AddressNotFoundError
    except ImportError:
        return unavailable('reader_unavailable')
    try:
        with Reader(str(MMDB)) as reader:
            record = reader.city(str(address))
        if record.country.iso_code != 'CA':
            return unavailable('non_canadian')
        postal = (record.postal.code or '').strip()
        if not postal:
            return unavailable('postal_missing')
        return suggestion('ip', bool(configured), fsa=postal[:3].upper())
    except AddressNotFoundError:
        return unavailable('ip_not_found')
    except Exception:
        # A corrupt optional database must not interrupt manual searches.
        return unavailable('database_unreadable')


def browser_suggestion(data):
    if not isinstance(data, dict):
        return suggestion('browser', reason='invalid_coordinates')
    lat, lon = data.get('latitude'), data.get('longitude')
    if not all(type(v) in (int, float) and -limit <= v <= limit
               for v, limit in [(lat, 90), (lon, 180)]):
        return suggestion('browser', reason='invalid_coordinates')
    if not (-142 <= lon <= -51 and 41 <= lat <= 84):
        return suggestion('browser', reason='outside_coverage')
    try:
        matches = set()
        with ZipFile(BOUNDARIES) as archive:
            for fsa, west, south, east, north in json.loads(archive.read('index.json')):
                if west <= lon <= east and south <= lat <= north:
                    polygons = json.loads(archive.read(fsa))
                    if any(inside_polygon(lon, lat, polygon) for polygon in polygons):
                        matches.add(fsa)
        if len(matches) == 1:
            return suggestion('browser', fsa=matches.pop())
        return suggestion('browser', reason='no_unique_boundary')
    except (OSError, BadZipFile, ValueError, KeyError):
        return suggestion('browser', reason='boundaries_unavailable')


def inside_polygon(x, y, rings):
    # Count crossings of an eastward ray. Interior rings cancel the outer ring.
    inside = False
    for ring in rings:
        x1, y1 = ring[-1]
        for x2, y2 in ring:
            if (y1 > y) != (y2 > y):
                crossing = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                if x < crossing:
                    inside = not inside
            x1, y1 = x2, y2
    return inside


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        path = urlparse(self.path).path
        if path in {'/api/products', '/api/stores', '/api/location/browser', '/api/location/ip-suggestion'}:
            self.send_header('Vary', 'Origin')
            origin = self.headers.get('Origin')
            allowed = os.getenv(
                'SHOPIFY_ORIGINS',
                'https://casamendosa.ca,https://www.casamendosa.ca,https://cuavgy-sx.myshopify.com',
            )
            if origin and origin in {item.strip().rstrip('/') for item in allowed.split(',')}:
                self.send_header('Access-Control-Allow-Origin', origin)
                if self.command == 'OPTIONS':
                    self.send_header('Access-Control-Allow-Methods', 'POST')
                    self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        super().end_headers()

    def do_OPTIONS(self):
        if urlparse(self.path).path != '/api/location/browser':
            return self.send_error(404)
        self.send_response(204)
        self.end_headers()

    def __init__(self,*args,**kwargs): super().__init__(*args,directory=str(ROOT),**kwargs)
    def json(self,status,data):
        body=json.dumps(data).encode(); self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Content-Length',str(len(body))); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(body)
    def log_message(self, *args):
        # SimpleHTTPRequestHandler otherwise logs the client IP and full URL.
        pass

    def send_head(self):
        # Only serve the POC frontend, never the database, imports or directory indexes.
        target = Path(self.translate_path(self.path)).resolve()
        if not (target.parent == ROOT and target.name in {'index.html', 'styles.css', 'app.js', 'test-map.html'}
                or target.is_relative_to(ROOT / 'assets') and target.is_file()):
            return self.send_error(404)
        return super().send_head()

    def do_POST(self):
        if urlparse(self.path).path != '/api/location/browser':
            return self.send_error(404)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 512 or self.headers.get_content_type() != 'application/json':
                raise ValueError
            data = json.loads(self.rfile.read(length))
        except ValueError:
            return self.json(400, suggestion('browser', reason='invalid_request'))
        return self.json(200, browser_suggestion(data))

    def do_GET(self):
        path=urlparse(self.path).path
        if path=='/api/location/ip-suggestion': return self.json(200,ip_suggestion(visitor_address(self.client_address[0], self.headers)))
        if path=='/api/products': return self.json(200,PRODUCTS)
        if path=='/api/stores': return self.lookup()
        if path=='/api/health':
            try:
                c=connect_readonly(); row=c.execute('SELECT published_at,store_count,pairing_count,fsa_count FROM publish_info WHERE id=1').fetchone(); c.close()
                if not row: return self.json(503,{'error':'not_published','message':'No snapshot has been published.'})
                return self.json(200,{'status':'ok','published_at':row[0],'stores':row[1],'pairings':row[2],'fsas':row[3]})
            except Exception as e: return self.json(503,{'error':'database_unavailable','message':str(e)})
        if path=='/': self.path='/index.html'
        return super().do_GET()
    def lookup(self):
        q = parse_qs(urlparse(self.path).query, keep_blank_values=True)
        sku = q.get('sku', [''])[0].strip().upper()
        fsa = q.get('fsa', [''])[0].strip().upper()
        if not sku:
            return self.json(400, {'error':'invalid_product','message':'Choose a product before searching.'})
        bounds = None
        if 'bbox' in q:
            try:
                west, south, east, north = map(float, q['bbox'][0].split(','))
                if ('fsa' in q or len(q['bbox']) != 1 or
                        not (-180 <= west < east <= 180 and -90 < south < north < 90)):
                    raise ValueError
            except ValueError:
                return self.json(400, {'error':'invalid_bounds','message':'Choose a valid map area.'})
            bounds = (south, north, west, east)
            # Leaflet's Web Mercator centre is midway in projected space.
            mid_y = sum(math.asinh(math.tan(math.radians(v))) for v in (south, north)) / 2
            origin = (math.degrees(math.atan(math.sinh(mid_y))), (west + east) / 2)
        elif not FSA_RE.fullmatch(fsa):
            return self.json(400,{'error':'invalid_fsa','message':'Enter a valid Canadian FSA, such as L5N.'})
        try:
            with closing(connect_readonly()) as c:
                c.row_factory = sqlite3.Row
                if not bounds:
                    point = c.execute('SELECT latitude,longitude FROM fsa_centroids WHERE fsa=?',(fsa,)).fetchone()
                    if point is None:
                        return self.json(422,{'error':'unsupported_fsa','message':f'{fsa} is not in the local FSA reference data.'})
                    origin = tuple(point)
                query = """SELECT s.* FROM stores s JOIN store_products p ON p.store_id=s.store_id
                           WHERE p.sku=? AND (s.approved_for_shoppers=1 OR s.is_demo=1)"""
                if bounds:
                    query += ' AND s.latitude BETWEEN ? AND ? AND s.longitude BETWEEN ? AND ?'
                rows = c.execute(query, (sku, *(bounds or ()))).fetchall()
                published = c.execute('SELECT published_at FROM publish_info WHERE id=1').fetchone()
            found=[]
            for row in rows:
                km=haversine(*origin,row['latitude'],row['longitude'])
                if bounds or km<=RADIUS_KM:
                    demo=bool(row['is_demo'] and not row['approved_for_shoppers'])
                    found.append({'store_id':row['store_id'],'name':row['name'],'retailer_name':row['retailer_name'],'latitude': row['latitude'],'longitude': row['longitude'],'address':row['address'],'postal_code':row['postal_code'],'store_fsa':row['store_fsa'],'distance_km':round(km,1),'distance_is_approximate':row['location_precision']=='fsa_centroid_approximation','directions_url':None if demo else 'https://www.google.com/maps/search/?api=1&query='+quote_plus(row['address']),'demo_only':demo})
            found.sort(key=lambda x:(x['distance_km'], x['store_id']))
            if bounds:
                stores = found[:AREA_LIMIT]
                return self.json(200, {
                    'status': 'ok' if stores else 'no_results',
                    'stores': stores, 'total': len(found), 'limit': AREA_LIMIT,
                    'distance_method': 'map_center', 'center': origin,
                    'demo_data': any(item['demo_only'] for item in stores)
                })
            found = found[:MAX_RESULTS]
            if not found: return self.json(200,{'status':'no_results','message':f'No nearby locations carrying this product were found within {RADIUS_KM} km.','stores':[],'fsa':fsa,'center':list(origin)})
            return self.json(200,{'status':'ok','stores':found,'fsa':fsa,'radius_km':RADIUS_KM,'published_at':published[0] if published else None,'demo_data':any(s['demo_only'] for s in found),'distance_method':'FSA centroid estimate; store-level coordinates are more precise' if any(s['distance_is_approximate'] for s in found) else 'store coordinates'})
        except sqlite3.Error: return self.json(503,{'error':'database_error','message':'The local store data could not be read. Please try again.'})
        except Exception: return self.json(503,{'error':'lookup_error','message':'The local store lookup is unavailable. Please try again.'})
if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("HOST", "127.0.0.1")

    print(f"Server running at {host}:{port}")

    ThreadingHTTPServer(
        (host, port),
        Handler
    ).serve_forever()
