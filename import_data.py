#!/usr/bin/env python3
"""Validate and atomically publish a complete local store/product/FSA snapshot.

Store-master postal codes determine each store's FSA. If exact store coordinates
are absent, the store is placed at its FSA representative point; distances are
therefore approximate until verified store coordinates are supplied.
"""
import argparse, csv, re, sqlite3, sys, json
from pathlib import Path
from datetime import datetime, timezone

ROOT=Path(__file__).parent
DB=ROOT/'data'/'locator.sqlite3'
PRODUCT_SKUS={str(p.get('sku','')).strip().upper() for p in json.loads((ROOT/'data'/'products.json').read_text(encoding='utf-8'))}
FSA_RE=re.compile(r'^[ABCEGHJ-NPRSTVXY][0-9][ABCEGHJ-NPRSTV-Z]$')
POSTAL_RE=re.compile(r'^[ABCEGHJ-NPRSTVXY][0-9][ABCEGHJ-NPRSTV-Z][ -]?[0-9][ABCEGHJ-NPRSTV-Z][0-9]$',re.I)

def rows(path, required):
    with open(path,newline='',encoding='utf-8-sig') as f:
        r=csv.DictReader(f)
        missing=set(required)-set(r.fieldnames or [])
        if missing: raise ValueError(f'{path}: missing columns {sorted(missing)}')
        return list(r)

def truth(v): return str(v).strip().lower() in {'1','true','yes','y'}
def coord(v,label,limit):
    try: n=float(v)
    except (TypeError,ValueError): raise ValueError(f'{label} must be numeric')
    if not -limit<=n<=limit: raise ValueError(f'{label} out of range')
    return n

def is_synthetic(r):
    blob=' '.join(str(r.get(k,'')) for k in ('store_id','retailer_name','store_name','name','address')).lower()
    return str(r.get('store_id','')).strip().upper().startswith('MOCK-') or any(x in blob for x in ('mock','fictional','example street','synthetic'))

def validate(storefile,mapfile,fsafile,allow_demo,approve_stores):
    ss=rows(storefile,['store_id','retailer_name','store_name','address','city','province','postal_code'])
    mm=rows(mapfile,['store_id','sku']); ff=rows(fsafile,['fsa','latitude','longitude'])
    fsas={}
    for r in ff:
        fsa=r['fsa'].strip().upper()
        if not FSA_RE.fullmatch(fsa): raise ValueError(f'invalid FSA in centroid file: {fsa!r}')
        if fsa in fsas: raise ValueError(f'duplicate FSA: {fsa}')
        fsas[fsa]=(fsa,coord(r['latitude'],fsa+' latitude',90),coord(r['longitude'],fsa+' longitude',180))
    if not fsas: raise ValueError('FSA file is empty; generate it from Statistics Canada boundaries first')
    stores={}
    for r in ss:
        sid=r['store_id'].strip()
        if not sid or sid in stores: raise ValueError(f'blank or duplicate store_id: {sid!r}')
        for field in ('retailer_name','store_name','address','city','province','postal_code'):
            if not r.get(field,'').strip(): raise ValueError(f'{sid}: {field} is required')
        postal=re.sub(r'\s+','',r['postal_code']).upper()
        if not POSTAL_RE.fullmatch(postal): raise ValueError(f'{sid}: invalid Canadian postal-code format: {r["postal_code"]!r}')
        postal=postal[:3]+' '+postal[3:]
        fsa=postal[:3]
        if fsa not in fsas: raise ValueError(f'{sid}: store FSA {fsa} is missing from the imported FSA centroid reference')
        demo=is_synthetic(r) or truth(r.get('is_demo',''))
        explicit_approval='approved_for_shoppers' in r and str(r.get('approved_for_shoppers','')).strip()!=''
        approved=truth(r.get('approved_for_shoppers','')) if explicit_approval else (bool(approve_stores) and not demo)
        if demo and approved: raise ValueError(f'{sid}: synthetic/demo store cannot be approved for shoppers')
        if demo and not allow_demo: raise ValueError(f'{sid} is synthetic/demo data; use --allow-demo-stores for local testing only')
        if not demo and not approved: raise ValueError(f'{sid} is not approved for shoppers; set approved_for_shoppers=true in the CSV or pass --approve-stores after verifying the locations')
        # Exact coordinates are optional. Without them, use the store FSA representative point.
        lat_raw=str(r.get('latitude','')).strip(); lon_raw=str(r.get('longitude','')).strip()
        if bool(lat_raw)!=bool(lon_raw): raise ValueError(f'{sid}: provide both latitude and longitude, or neither')
        if lat_raw:
            lat=coord(lat_raw,sid+' latitude',90); lon=coord(lon_raw,sid+' longitude',180); precision='store_coordinates'
        else:
            _,lat,lon=fsas[fsa]; precision='fsa_centroid_approximation'
        name=r['store_name'].strip()
        address=', '.join(x.strip() for x in (r['address'],r['city'],r['province'],postal) if x.strip())
        stores[sid]=(sid,r['retailer_name'].strip(),name,address,r['city'].strip(),r['province'].strip(),postal,fsa,lat,lon,int(approved),int(demo),precision)
    if not stores: raise ValueError('store master is empty')
    pairs=[]; seen=set()
    for r in mm:
        sid=r['store_id'].strip(); sku=r['sku'].strip().upper()
        if sid not in stores: raise ValueError(f'pairing references unknown store: {sid}')
        if not sku: raise ValueError('blank SKU in mapping')
        if sku not in PRODUCT_SKUS: raise ValueError(f'SKU is not present in the product selector catalogue: {sku}')
        if (sid,sku) in seen: raise ValueError(f'duplicate pairing: {sid} / {sku}')
        seen.add((sid,sku)); pairs.append((sid,sku))
    if not pairs: raise ValueError('mapping file is empty')
    return stores,pairs,fsas

def publish(stores,pairs,fsas):
    DB.parent.mkdir(parents=True,exist_ok=True); c=sqlite3.connect(DB)
    try:
        c.execute('PRAGMA foreign_keys=ON')
        c.executescript('''CREATE TABLE IF NOT EXISTS stores(store_id TEXT PRIMARY KEY,name TEXT NOT NULL,address TEXT NOT NULL,latitude REAL NOT NULL,longitude REAL NOT NULL,approved_for_shoppers INTEGER NOT NULL,is_demo INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS store_products(store_id TEXT NOT NULL REFERENCES stores(store_id) ON DELETE CASCADE,sku TEXT NOT NULL,PRIMARY KEY(store_id,sku));
        CREATE INDEX IF NOT EXISTS idx_pair_sku ON store_products(sku);
        CREATE TABLE IF NOT EXISTS fsa_centroids(fsa TEXT PRIMARY KEY,latitude REAL NOT NULL,longitude REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS publish_info(id INTEGER PRIMARY KEY CHECK(id=1),published_at TEXT NOT NULL,store_count INTEGER NOT NULL,pairing_count INTEGER NOT NULL,fsa_count INTEGER NOT NULL);''')
        existing={r[1] for r in c.execute('PRAGMA table_info(stores)')}
        additions={'retailer_name':'TEXT NOT NULL DEFAULT ""','city':'TEXT NOT NULL DEFAULT ""','province':'TEXT NOT NULL DEFAULT ""','postal_code':'TEXT NOT NULL DEFAULT ""','store_fsa':'TEXT NOT NULL DEFAULT ""','location_precision':'TEXT NOT NULL DEFAULT "legacy"'}
        for col,decl in additions.items():
            if col not in existing: c.execute(f'ALTER TABLE stores ADD COLUMN {col} {decl}')
        c.execute('BEGIN IMMEDIATE')
        c.execute('DELETE FROM store_products'); c.execute('DELETE FROM stores'); c.execute('DELETE FROM fsa_centroids')
        c.executemany('''INSERT INTO stores(store_id,name,address,latitude,longitude,approved_for_shoppers,is_demo,retailer_name,city,province,postal_code,store_fsa,location_precision)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',[(v[0],v[2],v[3],v[8],v[9],v[10],v[11],v[1],v[4],v[5],v[6],v[7],v[12]) for v in stores.values()])
        c.executemany('INSERT INTO store_products VALUES(?,?)',pairs)
        c.executemany('INSERT INTO fsa_centroids VALUES(?,?,?)',fsas.values())
        c.execute('INSERT OR REPLACE INTO publish_info VALUES(1,?,?,?,?)',(datetime.now(timezone.utc).isoformat(),len(stores),len(pairs),len(fsas)))
        c.commit()
    except Exception: c.rollback(); raise
    finally: c.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--stores',required=True,help='Store master CSV with postal_code and store identity fields')
    p.add_argument('--mapping',required=True); p.add_argument('--fsas',required=True)
    p.add_argument('--allow-demo-stores',action='store_true',help='Allow synthetic rows for local testing only')
    p.add_argument('--approve-stores',action='store_true',help='Approve non-demo rows after manual verification')
    a=p.parse_args()
    try:
        s,m,f=validate(a.stores,a.mapping,a.fsas,a.allow_demo_stores,a.approve_stores); publish(s,m,f)
        approx=sum(1 for v in s.values() if v[12]=='fsa_centroid_approximation')
        print(f'Published snapshot: {len(s)} stores, {len(m)} pairings, {len(f)} FSAs; {approx} store locations use approximate FSA centroids')
        if a.allow_demo_stores: print('WARNING: synthetic/demo stores remain unapproved and must not be used as real shopper destinations.')
    except Exception as e: print(f'IMPORT REJECTED — previous snapshot unchanged: {e}',file=sys.stderr); sys.exit(1)
