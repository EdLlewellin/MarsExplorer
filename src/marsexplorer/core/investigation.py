"""Scientific target identity and durable evidence, independent of any widget or viewport."""
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
import json
import math
import re
import requests

import rasterio
from rasterio.windows import Window

import marsexplorer.archives.search as archive
import marsexplorer.imagery.raster as im
from marsexplorer.core.model import Index, Product, Resource


def now():
    return datetime.now(timezone.utc).isoformat()


def point(lon, lat):
    lon, lat = float(lon), float(lat)
    if not math.isfinite(lon) or not -90 <= lat <= 90 or not -180 <= lon <= 360:
        raise ValueError("Expected longitude −180…360° east and latitude −90…90° north")
    return im.wrap_lon(lon), lat


@dataclass
class Site:
    record: dict
    reference: tuple | None = None

    @property
    def id(self):
        return self.record['candidate_id']

    @property
    def original(self):
        return im.coordinates(self.record)

    @property
    def centre(self):
        return self.reference or self.original

    def query(self, radius, instruments, location=None):
        lon, lat = location or self.centre
        return archive.query_key(lat, lon, float(radius), instruments)


class Investigations(Index):
    """Store many-to-many links alongside the existing exact-query cache."""
    def __init__(self, db, root):
        super().__init__(db)
        self.root = Path(root)
        with closing(self.connect()) as conn, conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS portable_v1(
                    target TEXT PRIMARY KEY, document TEXT NOT NULL, mapping TEXT NOT NULL, report TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS portable_pending_v1(
                    batch TEXT PRIMARY KEY, plan TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS site_views_v1(
                    target TEXT PRIMARY KEY, camera TEXT, layers TEXT);
                CREATE TABLE IF NOT EXISTS removed_v3(
                    target TEXT, path TEXT, product TEXT, PRIMARY KEY(target,path,product));
                CREATE TABLE IF NOT EXISTS optical_v1(uid TEXT PRIMARY KEY, metadata TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS ctx_v3(
                    uid TEXT PRIMARY KEY, metadata TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sites_v2(
                    target TEXT PRIMARY KEY, record TEXT NOT NULL, reference TEXT);
                CREATE TABLE IF NOT EXISTS queries_v2(
                    target TEXT, key TEXT, PRIMARY KEY(target,key));
                CREATE TABLE IF NOT EXISTS assets_v2(
                    target TEXT, path TEXT, product TEXT, PRIMARY KEY(target,path));
                CREATE TABLE IF NOT EXISTS evidence_v2(
                    id INTEGER PRIMARY KEY, utc TEXT, target TEXT, event TEXT, payload TEXT);
                INSERT OR IGNORE INTO queries_v2 SELECT target,key FROM investigation_v1
                    WHERE target IS NOT NULL AND target!='';
            """)

        from .portable import recover
        recover(self)

    def portable(self,cid):
        with closing(self.connect()) as db:
            row=db.execute('SELECT document,mapping,report FROM portable_v1 WHERE target=?',(cid,)).fetchone()
        return tuple(json.loads(v) for v in row) if row else ({},{},{})

    def view(self,cid):
        with closing(self.connect()) as db:
            row=db.execute('SELECT camera,layers FROM site_views_v1 WHERE target=?',(cid,)).fetchone()
        return tuple(json.loads(v) if v else None for v in row) if row else (None,None)

    def save_view(self,cid,camera,layers=None):
        with closing(self.connect()) as db,db:
            db.execute("""INSERT INTO site_views_v1 VALUES (?,?,?) ON CONFLICT(target) DO UPDATE
                          SET camera=excluded.camera,layers=coalesce(excluded.layers,site_views_v1.layers)""",
                       (cid,json.dumps(camera,allow_nan=False),json.dumps(layers,allow_nan=False) if layers is not None else None))

    def open_site(self, record):
        cid = record['candidate_id']
        with closing(self.connect()) as db, db:
            db.execute('INSERT OR IGNORE INTO sites_v2 VALUES (?,?,NULL)', (cid,json.dumps(record)))
            ref, = db.execute('SELECT reference FROM sites_v2 WHERE target=?',(cid,)).fetchone()
        return Site(dict(record), tuple(json.loads(ref)) if ref else None)

    def saved_sites(self):
        with closing(self.connect()) as db:
            return {cid:json.loads(record) for cid,record in db.execute('SELECT target,record FROM sites_v2')}

    def set_reference(self, site, location):
        ref = point(*location) if location else None
        with closing(self.connect()) as db, db:
            db.execute('UPDATE sites_v2 SET reference=? WHERE target=?',
                       (json.dumps(ref) if ref else None,site.id))
            self._event(db,site.id,'reference',dict(reference=ref))
        site.reference = ref

    def _event(self, db, target, kind, data):
        db.execute('INSERT INTO evidence_v2(utc,target,event,payload) VALUES (?,?,?,?)',
                   (now(),target,kind,json.dumps(data,allow_nan=False)))

    def evidence(self, cid):
        with closing(self.connect()) as db:
            return [dict(utc=utc,event=kind,**json.loads(data)) for utc,kind,data in
                    db.execute('SELECT utc,event,payload FROM evidence_v2 WHERE target=? ORDER BY id DESC',(cid,))]

    def histories(self, records):
        entries = self.history(records)
        with closing(self.connect()) as db:
            linked = {}
            for cid,key in db.execute('SELECT target,key FROM queries_v2'):
                linked.setdefault(key,set()).add(cid)
        return [replace(e,target=cid) for e in entries for cid in sorted(linked.get(e.key,{e.target}))]

    def search(self, cid, key, refresh=False, offline=False):
        old = self.load(key)
        if old is not None:
            # Retain pre-migration ownership even when a later refresh uses another site.
            with closing(self.connect()) as db, db:
                db.execute('''INSERT OR IGNORE INTO queries_v2
                              SELECT target,key FROM investigation_v1
                              WHERE key=? AND target IS NOT NULL AND target!='' ''',(key,))
        if old is not None and not refresh:
            snap, status = old, 'Saved result'
        else:
            if offline:
                raise ValueError('No saved result available offline for these parameters')
            snap,raw = archive.discover(key)
            if self.save(key,snap,raw,cid):
                status = 'Archive response'
            else:
                status = 'Refresh incomplete. Showing previous complete result.'
                snap = old
        with closing(self.connect()) as db, db:
            db.execute('INSERT OR IGNORE INTO queries_v2 VALUES (?,?)',(cid,key))
        return snap,status

    def find_observations(self,cid,key,refresh,offline,index):
        """Keep ODE cache keys independent of the optional point index."""
        lat,lon,_,instruments=json.loads(key)
        include='CaSSIS' in instruments and index is not None
        if include and offline and self.load(key) is None:
            return self.bern_search(cid,index,(lon,lat)),'Offline · Bern only, no saved ODE query'
        snap,status=self.search(cid,key,refresh,offline)
        if include:
            try:
                snap=self.bern_search(cid,index,(lon,lat),snap)
            except Exception as exc:
                return snap,f'{status} · Bern unavailable ({exc})'
            status+=' + Bern point search'
        elif 'CaSSIS' in instruments:
            status+=' · Select a Bern inventory for CaSSIS retrieval'
        return snap,status

    def bern_search(self,cid,path,location,previous=None):
        from marsexplorer.archives import bern
        lon,lat=point(*location)
        meta=bern.info(path)
        if previous:
            lat,lon,radius,inst=json.loads(previous['key'])
            inst=[i for i in inst if not i.startswith('Bern ')]
        else:
            radius,inst=0,[]
        key=json.dumps([lat,lon,radius,inst+['Bern '+meta['snapshot']]],separators=(',',':'))
        rows=[dict(r) for r in (previous or {}).get('rows',[]) if 'bern' not in r]
        for row in rows:
            row.pop('bern_acquisition',None)
        rows.extend(bern.lookup(path,lon,lat))
        bern.reconcile(rows)
        diagnostics=[d for d in (previous or {}).get('diagnostics',[]) if d.get('source')!='Bern']
        diagnostics.append(dict(source='Bern',status='OK',inventory=meta))
        snap=dict(key=key,created=now(),rows=rows,diagnostics=diagnostics,bern=meta,
                  ode_key=(previous or {}).get('ode_key',(previous or {}).get('key')))
        if not self.save(key,snap,{},cid):
            snap=self.load(key)
        with closing(self.connect()) as db,db:
            db.execute('INSERT OR IGNORE INTO queries_v2 VALUES (?,?)',(cid,key))
        return snap

    def associations(self, resources):
        # Folder identity supplies a legacy association only, never product identity.
        lookup = {(r.key(self.root),r.identifier):r.path for r in resources.values()}
        pairs = {(r.target,r.path) for r in resources.values() if r.target}
        with closing(self.connect()) as db:
            for table,change in [('assets_v2',pairs.add),('removed_v3',pairs.discard)]:
                for target,key,pid in db.execute('SELECT target,path,product FROM '+table):
                    if (key,pid) in lookup:
                        change((target,lookup[key,pid]))
        return pairs

    def detach(self, cid, resource):
        key = resource.key(self.root)
        with closing(self.connect()) as db, db:
            db.execute('INSERT OR IGNORE INTO removed_v3 VALUES (?,?,?)',(cid,key,resource.identifier))
            db.execute('DELETE FROM assets_v2 WHERE target=? AND path=? AND product=?',
                       (cid,key,resource.identifier))
            self._event(db,cid,'remove link',dict(path=key,product=resource.identifier))

    def associate(self, cid, resource, kind='associate', **fields):
        with closing(self.connect()) as db, db:
            self.link_resource(db,cid,resource,kind,**fields)

    def link_resource(self,db,cid,resource,kind,**fields):
        """Join an existing publication transaction."""
        key = resource.key(self.root)
        db.execute('DELETE FROM removed_v3 WHERE target=? AND path=? AND product=?',
                   (cid,key,resource.identifier))
        db.execute('INSERT OR REPLACE INTO assets_v2 VALUES (?,?,?)',(cid,key,resource.identifier))
        self._event(db,cid,kind,dict(path=key,product=resource.identifier,
                    instrument=resource.instrument,kind=resource.kind,**fields))

    def apparent(self, cid, path, location, ctx=None, optical=None, channels=()):
        lon,lat = point(*location)
        raster = im.MapRaster(path,centric=bool(ctx))
        if ctx:
            raster.ctx = ctx
        if optical:
            from marsexplorer.imagery.optical import Library
            library=Library(self)
            if library.path(optical)!=path or library.records().get(optical['uid'])!=optical:
                raise ValueError('Optical resource changed')
            list(library.files(optical))
            raster.optical=optical
        resource = Resource.read(self.root,raster)
        if resource.issue:
            raise ValueError(resource.issue)
        col,row = im.pixel_xy(raster.transform,raster.forward,lon,lat)
        with rasterio.open(path) as src:
            x,y = math.floor(col+.5),math.floor(row+.5)
            if not (0 <= x < src.width and 0 <= y < src.height):
                raise ValueError('Point outside the specified source')
            if optical:
                from marsexplorer.imagery.bands import inspect
                values=inspect(raster,x,y)
                origin=optical.get('window',[0,0])
                native=None if optical['kind']=='Overview' else [x+origin[0],y+origin[1]]
                if not all(values[i-1]['valid'] for i in channels or raster.default_bands):
                    raise ValueError('Invalid selected bands')
            dn = src.read(channels[0] if channels else 1,window=Window(x,y,1,1),masked=True)
            if not dn.count() or not math.isfinite(float(dn[0,0])):
                raise ValueError('No valid source pixel here')
        self.associate(cid,resource,'apparent',observation=resource.identifier.removesuffix('_RED').removesuffix('_COLOR'),
                       **(dict(bands=values,channels=channels,source_pixel=native,sha256=optical['sha256']) if optical else {}),
                       lon_east=lon%360,lat_planetocentric=lat,column=col,row=row,dn=float(dn[0,0]),
                       origin='stored raster, zero-based pixel centres',spacing=raster.res,
                       source_url=(ctx or optical or raster.tags).get('url',raster.tags.get('source_url')),
                       source_uid=(ctx or optical or {}).get('source'))

    def retrieve(self, record, records, pid, centre, size, overview, inventory, offline=False,
                 item=None, archive_row=None):
        """Use a verified existing resource before requesting USGS metadata or pixel data."""
        pid = pid.upper()
        if not supported(pid) or (archive_row and provider_id(archive_row) != pid):
            raise ValueError('Only verified HiRISE RED products can be retrieved')
        if item is not None and item.id.upper()!=pid:
            raise ValueError('STAC item and requested product disagree')
        lon,lat = point(*centre)
        key = f'overview_{size}_{pid}' if overview else f'crop_{size:g}m_{lat:.7f}_{lon:.7f}_{pid}'
        kind = 'Overview' if overview else 'Native crop'
        matches = [r.path for r in inventory if r.identifier==pid and not r.issue and r.kind==kind
                   and r.path.parent.name.upper()==key.upper() and r.path.is_file()]
        if len(matches)>1:
            raise ValueError('Multiple identical requests found. Associate a specific layer explicitly.')
        if matches:
            path,hit = matches[0],True
        else:
            if offline:
                raise ValueError('No verified local match. Offline mode is active.')
            if item is None:
                items = [i for i in im.discover((lon,lat),observation=pid) if i.id.upper()==pid]
                if len(items)!=1:
                    raise ValueError('No unique matching RED asset returned by USGS')
                item = items[0]
            folder = self.root/'crops_v4'/record['candidate_id']/key
            if folder.exists():
                raise ValueError('Unverified existing folder. Refresh the inventory and inspect its provenance.')
            href=item.assets['image'].href
            if not href.startswith('https://'):
                raise ValueError('Expected a secure remote USGS image asset')
            with requests.get(href,headers={'Range':'bytes=0-15'},stream=True,timeout=20) as response:
                if response.status_code!=206 or not response.headers.get('Content-Range','').startswith('bytes 0-15/'):
                    raise ValueError('Server did not confirm byte-range support. Transfer stopped.')
            with rasterio.Env(GDAL_HTTP_TIMEOUT='40'):
                path,hit = im.cached_fetch(item,record,records,(lon,lat),size,overview,size,base=self.root)
        raster = im.MapRaster(path)
        resource = Resource.read(self.root,raster)
        if resource.issue or resource.identifier!=pid or resource.kind!=kind:
            raise ValueError('Stored resource provenance does not match request')
        self.associate(record['candidate_id'],resource,'retrieve',centre_signed_east=[lon,lat],
                       extent=size,unit='maximum pixels' if overview else 'metres',reused=hit,
                       bounds=raster.bounds,dimensions=resource.dimensions,spacing=raster.res,
                       source_url=raster.tags.get('source_url'),ode_id=(archive_row or {}).get('ode_id'))
        return path,hit


def supported(pid):
    return bool(re.fullmatch(r'[A-Z]{3}_\d{6}_\d{4}_RED',pid or ''))


def provider_id(row):
    p = Product.from_row(row)
    if p.instrument=='HiRISE' and supported(p.identifier) and p.parent(row):
        return p.identifier
