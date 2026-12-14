"""Version 1 portable investigations. A manifest never supplies a destination path."""
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit
import csv
import hashlib
import json
import math
import ntpath
import os
import re
import shutil
import stat
import struct
import tempfile
import uuid
import zipfile

import numpy as np
import rasterio
from rasterio.windows import Window

from marsexplorer import VERSION
from marsexplorer.imagery import ctx_resources as ctx, optical, raster as im
from .investigation import now, point, supported
from .model import Layer, Product, Resource, Stack

MB=1024**2
META=32*MB
MAX_FILES=2048
MAX_BYTES=16*1024*MB
MAX_FILE=4*1024*MB
SHA=r'[a-f0-9]{64}'
SCHEMA='org.marsexplorer.investigation/1'
NOTES='cave_explorer_notes_v4.json'
check=ctx.check_cancel


def require(ok,reason='Invalid portable investigation'):
    if not ok:raise ValueError(reason)


def encode(value):
    return json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False,sort_keys=True).encode()


def unique(items):
    result={}
    for k,v in items:
        require(k not in result,'Duplicate JSON field')
        result[k]=v
    return result


def decode(data):
    return json.loads(data.decode('utf8'),object_pairs_hook=unique)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def transfer(src,dst=None,cancel=None,progress=None,limit=MAX_FILE):
    digest=hashlib.sha256()
    n=0
    while block:=src.read(MB):
        check(cancel)
        n+=len(block)
        require(n<=limit,'File exceeds size limit')
        digest.update(block)
        if dst:dst.write(block)
        if progress:progress(len(block))
    return digest.hexdigest(),n


def file_info(path,cancel=None):
    require(path.is_file() and path.resolve()==path.absolute(),'Expected a regular file without links')
    with path.open('rb') as f:
        h,n=transfer(f,cancel=cancel)
    return dict(sha256=h,bytes=n)


def clean(obj):
    """Retain scientific fields. Local locators and response credentials have no portable meaning."""
    if isinstance(obj,dict):
        return {k:clean(v) for k,v in obj.items() if k.lower() not in
                ('managed_folder','requesting_site','authorization','password','cookie','token','api_key',
                 'managed','stamp','file','checks','companions','tif','png','marked_png')}
    if isinstance(obj,(list,tuple)):return [clean(v) for v in obj]
    if isinstance(obj,str):
        if re.search(r'(?i)(?:[a-z]:[\\/]|\\\\|file:/{2}|/(?:Users|home|tmp|private|var)/)',obj.replace('https://','').replace('http://','')):
            return '[local path removed]'
        if re.search(r'(?i)(?:https?://[^/ ]+@|[?&](?:token|key|access_token|signature|x-amz-\w+)=)',obj):
            return '[private URL removed]'
    return obj


def science(path,cancel=None):
    """Hash raw, band-major rows and GDAL masks independently of file encoding."""
    with path.open('rb') as f:
        head=f.read(65536)
    cube=head.startswith(b'Object = IsisCube')
    if cube:
        label=head.split(b'\0')[0].decode('ascii')
        require('^' not in label and 'IsisCube' in label,'Detached cube references are unsupported')
    else:
        require(head[:4] in (b'II*\0',b'MM\0*',b'II+\0',b'MM\0+'),'Unsupported TIFF signature')
    with rasterio.Env(GDAL_PAM_ENABLED='NO',PROJ_NETWORK='OFF',GDAL_NUM_THREADS='1'), \
            rasterio.open(path,driver='ISIS3' if cube else 'GTiff') as src:
        require(src.crs and 1<=src.count<=4 and src.width*src.height*src.count<=2_000_000_000
                and max(src.shape)<=500000 and set(src.dtypes)<={'uint8','uint16','int16','float32'}
                and all(math.prod(a)<=16777216 for a in src.block_shapes)
                and all(Path(p) in (path,Path(str(path)+'.msk')) for p in src.files),'Unsupported raster layout')
        pixels,masks=hashlib.sha256(),hashlib.sha256()
        step=max(1,min(256,2000000//src.width))
        for i in src.indexes:
            for y in range(0,src.height,step):
                check(cancel)
                w=Window(0,y,src.width,min(step,src.height-y))
                pixels.update(src.read(i,window=w).tobytes())
                masks.update(src.read_masks(i,window=w).tobytes())
        return dict(shape=[src.count,src.height,src.width],dtype=list(src.dtypes),bands=list(src.descriptions),
                    units=list(src.units),scales=list(src.scales),offsets=list(src.offsets),
                    nodata=[str(v) if v is not None and not math.isfinite(v) else v for v in src.nodatavals],
                    affine=list(src.transform)[:6],crs=src.crs.to_wkt(),samples=pixels.hexdigest(),masks=masks.hexdigest())


def red_metadata(path,pid,events,key):
    manifest=path.parent/'manifest.csv'
    info={}
    if manifest.is_file() and manifest.stat().st_size<META:
        with manifest.open(encoding='utf-8-sig',newline='') as f:
            for r in csv.DictReader(f):
                if (r.get('tif') or '').replace('\\','/').split('/')[-1]==path.name:
                    info=clean(r)
    recipe=next(({k:e.get(k) for k in ('centre_signed_east','extent','unit','ode_id')}
                 for e in events if e.get('path')==key and e['event']=='retrieve'),None)
    if not recipe:
        m=re.fullmatch(r'crop_([\d.]+)m_([-\d.]+)_([-\d.]+)_'+pid,path.parent.name)
        if m:recipe=dict(centre_signed_east=[float(m[3]),float(m[2])],extent=float(m[1]),unit='metres')
        m=re.fullmatch(r'overview_(\d+)_'+pid,path.parent.name)
        if m:recipe=dict(centre_signed_east=None,extent=int(m[1]),unit='maximum pixels')
    with rasterio.open(path) as src:
        tags=src.tags()
    return dict(provider='USGS',recipe=recipe,manifest=info,url=tags.get('source_url') or info.get('source_url'),
                window=tags.get('source_window'),source=pid)


@dataclass
class Plan:
    document: dict
    files: dict

    def summary(self):
        d=self.document
        rows=d['resources']
        obs=set()
        for q in d['queries']:
            for r in q['rows']:
                p=Product.from_row(r)
                obs.add(p.parent(r) or p)
        return dict(investigation=d['name'] or d['site']['candidate_id'],identity=d['site']['candidate_id'],
                    variant=d['variant'],observations=len(obs),queries=len(d['queries']),
                    associated=sum(r['associated'] for r in rows),payload_files=len(self.files),
                    archive_files=len(self.files)+2,estimated_bytes=sum(d['files'].values())+len(encode(d))+64+256*(2+len(self.files)),
                    additional_sources=d['include_sources'],warnings=d['warnings'])


def linked_queries(db,cid):
    queries=[]
    with closing(db.connect()) as conn:
        for key,text,failed in conn.execute("""SELECT s.key,s.snapshot,i.failed_refresh FROM queries_v2 q
                 JOIN searches s ON s.key=q.key LEFT JOIN investigation_v1 i ON i.key=q.key WHERE q.target=? ORDER BY s.key""",(cid,)):
            q=json.loads(text)
            if q.pop('portable',False):
                key=q['key']=q.pop('portable_key')
            q['parameters']=json.loads(key)
            q['failed_refresh']=failed or None
            q=clean(q)
            for row in q['rows']:
                if 'source_urls' in row:
                    row['source_urls']=[u for u in row['source_urls'] if trusted_page(u)]
            queries.append(q)
    return queries


def linked_resources(db,stack,cid):
    keys={r.key(db.root):r for r in stack.resources.values()}
    associated={stack.key(p) for t,p in db.associations(stack.resources) if t==cid}
    with closing(db.connect()) as conn:
        links={k:p for k,p in conn.execute('SELECT path,product FROM assets_v2 WHERE target=?',(cid,))}
        detached={k:p for k,p in conn.execute('SELECT path,product FROM removed_v3 WHERE target=?',(cid,))}
    associated.update(links.keys()-detached.keys())
    return keys,associated,links,detached


def collect(db,lib,stack,site,camera,full=False,originals=False,cancel=None,progress=None,catalogue=None):
    cid=site.id
    original,mapping,report=db.portable(cid)
    old={mapping.get(r['key'],r['key']):r for r in original.get('resources',[])}
    name,assessed=db.targets().get(cid,('',False))
    notes=db.root/NOTES
    note=(json.loads(notes.read_text(encoding='utf8')) if notes.exists() else {}).get(cid,original.get('notes'))
    events=db.evidence(cid)
    queries=linked_queries(db,cid)
    keys,associated,links,detached=linked_resources(db,stack,cid)
    optical_lib=optical.Library(db)
    registry={**lib.records(),**optical_lib.records()}
    wanted=set(associated)
    for k in list(associated):
        source=registry.get(k,old.get(k,{}).get('metadata',{})).get('source')
        if source and (source in registry or source in old) and source not in detached:wanted.add(source)
    files={}
    sizes={}
    rows=[]
    warnings=[]
    originals=bool(full and originals)
    for n,k in enumerate(sorted(wanted),1):
        check(cancel)
        if progress:progress(n,len(wanted))
        r=keys.get(k)
        d=registry.get(k)
        prior=old.get(k,{})
        if d:
            backend='ctx' if k.startswith('ctx:') else 'optical'
            metadata=clean(d)
            if d.get('companions'):
                metadata['ancillary']={role:dict(sha256=v['sha256']) for role,v in d['companions'].items()}
        elif r and not r.uid and not r.issue:
            backend='red'
            metadata=red_metadata(r.path,r.identifier,events,k)
            if prior:metadata=prior['metadata']
        else:
            backend=prior.get('backend','unknown')
            metadata=prior.get('metadata',{})
        pid=r.identifier if r and not r.issue else (d or {}).get('pid',prior.get('product',links.get(k)))
        kind=r.kind if r and not r.issue else (d or {}).get('kind',prior.get('kind'))
        instrument=r.instrument if r else prior.get('instrument',(d or {}).get('instrument','CTX' if backend=='ctx' else None))
        entry=dict(key=k,backend=backend,product=pid,instrument=instrument,kind=kind,associated=k in associated,
                   acquisition=re.sub('_(RED|COLOR)$','',pid or ''),metadata=metadata,
                   expected=prior.get('expected',{}).copy(),science=prior.get('science'),included=[])
        rows.append(entry)
        if prior and prior.get('original'):entry['original']=prior['original']
        if not r or r.issue or not r.path.is_file():
            if backend=='unknown' and not pid:
                rows.pop()
                warnings.append(f'Unidentified cache entry excluded · {k}')
                associated.discard(k)
                continue
            warnings.append(f'{pid} · missing or unverified {kind} ({k})')
            continue
        if backend=='ctx':
            lib.verify(r.path,d)
            if d['kind']!=ctx.FULL and d.get('requesting_site') not in (None,cid):
                warnings.append(f'{pid} · embedded CTX provenance retains the original requesting site identifier')

        if backend=='optical':list(optical_lib.files(d))
        if backend=='red' and not metadata.get('recipe'):
            warnings.append(f'{pid} · exact retrieval recipe unavailable')
        if backend=='optical' and metadata['recipe']['input']=='ARP001':
            warnings.append(f'{pid} · registered research file needed for exact local reuse')
        paths={'raster':r.path}
        mask=Path(str(r.path)+'.msk')
        if mask.is_file():paths['mask']=mask
        require(not Path(str(r.path)+'.aux.xml').exists(),'External PAM metadata is unsupported. Resolve before saving.')
        if backend=='optical' and kind=='Source':
            package=r.path.with_name('cubes.tar') if d['managed'] else Path(d.get('companions',{}).get('package',{}).get('path',''))
            if package.is_file():paths['package']=package
        if kind=='Source' and originals and 'package' not in paths:
            warnings.append(f'{pid} · retained cube available without the original package')
        before=ctx.stamp(r.path)
        entry['science']=science(r.path,cancel)
        if prior:
            entry['original']=prior.get('original') or {field:prior.get(field) for field in
                    ('key','metadata','product','kind','expected','science')}
        for role,path in paths.items():
            desc=file_info(path,cancel)
            expected=(d or {}).get('sha',(d or {}).get('sha256')) if role=='raster' else None
            if role=='package':expected=d.get('checks',{}).get(path.name,d.get('companions',{}).get('package',{})).get('sha256')
            require(not expected or desc['sha256']==expected,'Source checksum changed')
            entry['expected'][role]=desc
            if full and (originals or k in associated and role!='package'):
                files[desc['sha256']]=path
                sizes[desc['sha256']]=desc['bytes']
                entry['included'].append(role)
        require(ctx.stamp(r.path)==before,'Raster changed during export')
        if full and k not in associated and not originals:warnings.append(f'{pid} · optional source omitted')
    for r in rows:
        source=r['metadata'].get('source')
        if source and source.startswith(('ctx:','opt:')) and source not in wanted:
            warnings.append(f"{r['product']} · source dependency unavailable or detached")
    layers=[dict(key=k,display=asdict(v)) for k,v in stack.settings.items() if k in associated]
    seen={l['key'] for l in layers}
    for l in original.get('layers',[]):
        k=mapping.get(l['key'],l['key'])
        if k in associated-seen:layers.append(dict(l,key=k))
    origin=original.get('origin') or dict(entry=site.record,independent=cid.startswith('LOC_'),
              catalogue=None if cid.startswith('LOC_') else dict(name='Cushing catalogue' if catalogue else None,
              sha256=file_info(catalogue)['sha256'] if catalogue else None))
    if any(r['associated'] and r['kind'] in (ctx.FULL,'Source') and r['included'] for r in rows):
        warnings.append('Includes complete sources that are themselves associated layers.')
    if clean(note)!=note:warnings.append('A local path or private URL was removed from the notes. Review before sharing.')
    if full:warnings.append('Check provider redistribution and attribution terms before sharing imagery.')
    else:warnings.append('Metadata only. Provider revisions and availability can prevent exact restoration.')
    doc=dict(schema=SCHEMA,application=VERSION,exported=now(),variant='full' if full else 'light',
             include_sources=originals,site=clean(site.record),origin=clean(origin),name=name,assessed=assessed,
             reference=list(site.reference) if site.reference else None,notes=clean(note),queries=queries,
             evidence=clean(events),detached=detached,resources=rows,layers=layers,camera=camera,files=sizes,
             extensions=original.get('extensions',{}),previous_restoration=report or None,warnings=warnings)
    validate(doc)
    return Plan(doc,files)


def location(xy):
    require(isinstance(xy,list) and len(xy)==2 and all(type(v) in (int,float) for v in xy))
    point(*xy)


def safe_key(k):
    require(isinstance(k,str) and len(k)<=1024)
    if re.fullmatch(r'(?:ctx|opt):'+SHA,k):return
    parts=k.split('/')
    require(parts[0] in im.CACHE_NAMES and len(parts)>=3 and k.endswith('.tif')
            and all(re.fullmatch(r'[A-Za-z0-9+_. -]+',s) and s not in ('.','..') for s in parts),'Invalid resource key')


def ctx_row(d):
    return dict(instrument='CTX',product_type='EDR',product_id=d['pid'],observation_id=d['pid'],
                volume_id=d['volume'],ode_id=d['ode'])


def trusted_page(url):
    if not isinstance(url,str) or any(c.isspace() or c in '\\\x00' for c in url):return False
    page=urlsplit(url)
    return (page.scheme in ('http','https') and page.netloc==page.hostname and
            any(page.hostname==s or page.hostname.endswith('.'+s) for s in (
                'uahirise.org','mars.asu.edu','rsl.wustl.edu','nasa.gov','usgs.gov','esa.int',
                'unibe.ch','lpl.arizona.edu','astrogeo-ard.s3-us-west-2.amazonaws.com')))


def validate(d):
    fields="""schema application exported variant include_sources site origin name assessed reference notes queries
              evidence detached resources layers camera files extensions previous_restoration warnings""".split()
    require(set(d)==set(fields),'Unrecognised manifest fields. Optional records belong under extensions.')
    require(all(isinstance(d[k],list) for k in ('queries','resources','layers','evidence','warnings')))
    require(isinstance(d['detached'],dict) and all(isinstance(s,str) for s in d['warnings']))
    require(isinstance(d['application'],str) and isinstance(d['exported'],str))
    require(len(d['resources'])<=MAX_FILES and len(d['queries'])<=4096 and len(d['evidence'])<=100000)
    require(type(d['origin']['independent']) is bool)

    require(d['schema']==SCHEMA,'Unsupported portable schema')
    require(len(encode(d))<=META and d['variant'] in ('full','light'))
    require(not d['include_sources'] or d['variant']=='full')
    require(type(d['include_sources']) is bool and type(d['assessed']) is bool and isinstance(d['extensions'],dict))
    require(isinstance(d['name'],str) and (d['notes'] is None or isinstance(d['notes'],str)))
    for record in (d['site'],d['origin']['entry']):
        require(re.fullmatch(r'[A-Za-z0-9_+-][A-Za-z0-9_.+-]{0,127}',record['candidate_id'])
                and not record['candidate_id'].endswith('.') and not record['candidate_id'].startswith('_portable'))
        require(not ntpath.isreserved(record['candidate_id']))
        east=float(record['longitude_east'])
        lon,lat=point(east,float(record['latitude_north']))
        require(abs(im.wrap_lon(float(record['longitude_signed'])-lon))<1e-5,'Conflicting catalogue longitude')
    if d['reference'] is not None:location(d['reference'])
    if d['camera'] is not None:
        location(d['camera'][:2])
        require(len(d['camera'])==3 and .2<=d['camera'][2]<=2e6)
    require(isinstance(d['files'],dict) and len(d['files'])<=MAX_FILES and
            all(re.fullmatch(SHA,k) and type(n) is int and 0<n<=MAX_FILE for k,n in d['files'].items())
            and sum(d['files'].values())<=MAX_BYTES and (d['variant']=='full' or not d['files']))
    for q in d['queries']:
        lat,lon,radius,inst=q['parameters']
        location([lon,lat])
        require(isinstance(q['rows'],list) and isinstance(q['diagnostics'],list))
        require(q['failed_refresh'] is None or isinstance(q['failed_refresh'],str))
        require(not {'portable','portable_key'} & q.keys())
        require(type(radius) in (int,float) and 0<=radius<=50 and isinstance(inst,list) and all(isinstance(i,str) for i in inst))
        require(json.loads(q['key'])==q['parameters'] and isinstance(q['created'],str))
        for diagnostic in q['diagnostics']:require(isinstance(diagnostic['status'],str))
        if q.get('bern'):
            require(re.fullmatch(SHA,q['bern']['snapshot']) and isinstance(q['bern']['date'],str)
                    and isinstance(q['bern']['last'],str))
        for row in q['rows']:
            require(row['instrument'] in ('CaSSIS','CTX','HiRISE','HRSC','THEMIS') and isinstance(row['coverage'],str))
            require(isinstance(row['product_id'],str) and isinstance(row.get('product_type',''),str))
            hash(Product.from_row(row).parent(row))
            require(isinstance(row.get('source_urls',[]),list))
            for field in ('sun_elevation_est','sun_azimuth_est'):
                require(row.get(field) is None or type(row[field]) in (int,float))
            for ring in row.get('rings',[]):
                for xy in ring:
                    require(len(xy)>=2 and -720<=xy[0]<=720 and -90<=xy[1]<=90)
            for url in row.get('source_urls',[]) or []:
                require(trusted_page(url),'Unsupported external provider link')
            if row.get('bern'):
                require(row['inventory']==q['bern'] and row['product_id']==row['bern']['Image_ID'])
    for e in d['evidence']:
        require(isinstance(e['utc'],str) and isinstance(e['event'],str))
        if e['event']=='apparent':point(e['lon_east'],e['lat_planetocentric'])
    for k,pid in d['detached'].items():
        safe_key(k)
        require(isinstance(pid,str))
    used=set()
    resources={}
    for r in d['resources']:
        k,pid,kind,b,m=r['key'],r['product'],r['kind'],r['backend'],r['metadata']
        safe_key(k)
        require(k not in resources and k not in d['detached'] and type(r['associated']) is bool)
        require(isinstance(m,dict) and isinstance(pid,str) and r['acquisition']==re.sub('_(RED|COLOR)$','',pid))
        resources[k]=r
        require(isinstance(r['expected'],dict) and isinstance(r['included'],list))
        if r['science'] is not None:
            grid=r['science']
            require(re.fullmatch(SHA,grid['samples']) and re.fullmatch(SHA,grid['masks']))
            require(len(grid['shape'])==3 and all(type(a) is int and a>0 for a in grid['shape'])
                    and grid['shape'][0]<=4 and len(grid['affine'])==6 and all(math.isfinite(a) for a in grid['affine']))
        if b=='unknown':
            require(not r['included'] and not m and not r['expected'])
            continue
        require(kind in ('Native crop','Overview','Raster','Source',ctx.FULL))
        if b=='red':
            require(kind in ('Overview','Native crop','Raster'))
            require(supported(pid) and not k.startswith(('ctx:','opt:')) and r['instrument']=='HiRISE')
            require(m.get('url') in (None,'',optical.color_url(pid[:-3]+'COLOR').replace('_COLOR','_RED')),'Untrusted RED URL')
        else:
            require(m['uid']==k and m['pid']==pid and m['kind']==kind and isinstance(m['source'],str))
            if b=='ctx':
                require(k.startswith('ctx:') and r['instrument']=='CTX' and kind in (ctx.FULL,'Native crop','Overview'))
                require(ctx.identity(ctx_row(m))['url']==m['url'],'Untrusted CTX URL')
                require(re.fullmatch(SHA,m['sha']) and m['pid']==m['pid'].upper())
                if kind==ctx.FULL:require(k=='ctx:'+m['sha'] and m['source']==k)
                else:
                    w,h=m['dimensions']
                    if m.get('grid'):
                        require(ctx.subset.fingerprint(m['grid'])==m['source'])
                        identity=['asu-native-png-v1',ctx.identity(ctx_row(m)),m['source'],m['window'],m['scalar_sha256']]
                    else:identity=[m['source'],m['window'],w,h,m['resampling'],1]
                    require(k=='ctx:'+ctx.subset.key(identity),'CTX identity mismatch')
            else:
                require(b=='optical' and k.startswith('opt:') and r['instrument']==m['instrument'])
                require(kind in ('Source','Native crop','Overview') and m['recipe']['product']==pid)
                require(m['recipe']['kind']==kind and m['recipe']['version']==1 and re.fullmatch(SHA,m['sha256']))
                require(m['recipe']['input'] in (m['url'],'ARP001'))
                if m['instrument']=='HiRISE':
                    require(m['url']==optical.color_url(pid) and kind!='Source','Untrusted COLOR URL')
                else:
                    require(m['instrument']=='CaSSIS')
                    if kind=='Source':
                        require(m['url']==optical.cube_url(dict(product_id=pid,bern=m['bern'])) and m['source']==k)
                    else:
                        require(re.fullmatch(r'https://observations\.cassis\.unibe\.ch/stage3/M\d\d/'+re.escape(pid)+r'/cubes\.tar',m['url']))
                require(k=='opt:'+sha(json.dumps([m['recipe'],m['sha256']],sort_keys=True).encode()),'Optical identity mismatch')
        for role,desc in r['expected'].items():
            require(role in ('raster','mask','package') and re.fullmatch(SHA,desc['sha256']) and 0<desc['bytes']<=MAX_FILE)
            if role=='mask':require(b=='red')
            if role=='package':require(kind=='Source' and b=='optical')
            if role=='raster' and b!='red':require(desc['sha256']==m.get('sha',m.get('sha256')))
        require(len(set(r['included']))==len(r['included']))
        if r['included']:
            require('raster' in r['included'] and r['science'] and ('mask' not in r['expected'] or 'mask' in r['included']))
        for role in r['included']:
            desc=r['expected'][role]
            require(d['files'][desc['sha256']]==desc['bytes'])
            used.add(desc['sha256'])
    require(used==set(d['files']),'Unreferenced payload')
    for k,r in resources.items():
        src=r['metadata'].get('source')
        if src in resources and src!=k:
            require(resources[src]['product']==r['product'] and resources[src]['kind'] in ('Source',ctx.FULL))
        if not r['associated']:
            require(any(x['associated'] and x['metadata'].get('source')==k and x['product']==r['product'] for x in resources.values()))
    seen=set()
    for l in d['layers']:
        k=l['key']
        require(k in resources and k not in seen and resources[k]['associated'],'Unknown or duplicate layer')
        seen.add(k)
        v=Layer(**l['display'])
        count=(resources[k]['science'] or {}).get('shape',[16])[0]
        require(type(v.visible) is type(v.linked) is type(v.auto) is bool and
                all(math.isfinite(x) and abs(x)<1e10 for x in (v.low,v.high)) and
                len(v.channels) in (0,1,3) and all(type(i) is int and 1<=i<=count for i in v.channels)
                and len(v.ranges) in (0,len(v.channels) or 3) and
                all(math.isfinite(a) and math.isfinite(b) and a<b for a,b in v.ranges),'Invalid display settings')


def zip_bounds(f):
    f.seek(0,2)
    size=f.tell()
    require(22<=size<=MAX_BYTES+META+4*MB)
    f.seek(-22,2)
    sig,a,b,n,count,length,offset,comment=struct.unpack('<4s4H2IH',f.read(22))
    require(sig==b'PK\x05\x06' and not (a or b or comment) and n==count<=MAX_FILES+2 and length<2*MB)
    if offset==0xffffffff:
        f.seek(-98,2)
        z=f.read(56)
        require(z[:4]==b'PK\x06\x06' and struct.unpack_from('<QQ',z,32)==(count,length))
    f.seek(0)


def verify(path,cancel=None,progress=None,stage=None,expected=None):
    with path.open('rb') as f:
        zip_bounds(f)
        with zipfile.ZipFile(f) as z:
            names=set()
            for info in z.infolist():
                name=info.orig_filename
                require(name==info.filename and name not in names and
                        (name in ('manifest.json','manifest.sha256') or re.fullmatch('objects/'+SHA,name))
                        and info.compress_type==zipfile.ZIP_STORED and not info.flag_bits & 1
                        and stat.S_IFMT(info.external_attr>>16) in (0,stat.S_IFREG)
                        and info.compress_size==info.file_size,'Unsafe or duplicate archive member')
                names.add(name)
            require(z.getinfo('manifest.json').file_size<=META and z.getinfo('manifest.sha256').file_size==64)
            raw=z.read('manifest.json')
            require(sha(raw).encode()==z.read('manifest.sha256') and (not expected or expected==sha(raw)),
                    'Manifest changed or damaged')
            try:
                doc=decode(raw)
                validate(doc)
            except (KeyError,IndexError,TypeError,AttributeError,OverflowError,RecursionError) as exc:
                raise ValueError('Malformed investigation manifest') from exc
            require(names=={'manifest.json','manifest.sha256'}|{'objects/'+h for h in doc['files']})
            total=sum(doc['files'].values())
            if stage:require(shutil.disk_usage(stage).free>total+128*MB,'Insufficient staging space')
            used=0
            def tick(n):
                nonlocal used
                used+=n
                if progress:progress(used,total)
            for h,n in doc['files'].items():
                check(cancel)
                name='objects/'+h
                require(z.getinfo(name).file_size==n)
                with z.open(name) as source:
                    if stage:
                        with (stage/h).open('xb') as out:result=transfer(source,out,cancel,tick,n)
                    else:result=transfer(source,None,cancel,tick,n)
                require(result==(h,n),'Payload checksum mismatch')
            check(cancel)
            return doc,sha(raw)


@contextmanager
def atomic_zip(dest,required,overwrite,cancel):
    dest=Path(dest).absolute()
    require(not dest.is_symlink() and dest.parent.resolve()==dest.parent and dest.parent.is_dir(),
            'Choose an existing destination directory without links')
    if dest.exists():require(overwrite==ctx.stamp(dest),'Existing archive needs explicit replacement consent')
    require(shutil.disk_usage(dest.parent).free>required+8*MB,'Insufficient space for archive')
    with tempfile.NamedTemporaryFile(dir=dest.parent,suffix='.part',delete=False) as temp:
        stage=Path(temp.name)
    try:
        check(cancel)
        yield stage
        check(cancel)
        if overwrite is not None:
            require(dest.exists() and ctx.stamp(dest)==overwrite,'Destination changed during save')
            os.replace(stage,dest)
        else:os.link(stage,dest)
    finally:stage.unlink(missing_ok=True)


def zip_file(archive,name,path,size,cancel,tick):
    with path.open('rb') as inp,archive.open(name,'w',force_zip64=True) as out:
        digest,n=transfer(inp,out,cancel,tick,size)
        require(n==size,'File size changed during export')
        return digest


def write(plan,dest,overwrite=None,cancel=None,progress=None):
    dest=Path(dest).absolute()
    require(dest.suffix.lower()=='.marsinvestigation')
    validate(plan.document)
    raw=encode(plan.document)
    total=sum(plan.document['files'].values())
    done=0
    def tick(n):
        nonlocal done
        done+=n
        if progress:progress(done,2*total)
    with atomic_zip(dest,total+len(raw),overwrite,cancel) as stage:
        with zipfile.ZipFile(stage,'w',allowZip64=True) as z:
            z.writestr('manifest.json',raw)
            z.writestr('manifest.sha256',sha(raw))
            for h,path in plan.files.items():
                n=plan.document['files'][h]
                require(zip_file(z,'objects/'+h,path,n,cancel,tick)==h,'Source changed during export')
        verify(stage,cancel,(lambda used,_:progress(total+used,2*total)) if progress else None,expected=sha(raw))


@contextmanager
def staging(db):
    """Journal even the validation phase. The exclusive marker protects concurrent windows."""
    batch=uuid.uuid4().hex
    stage=db.root/('.portable-'+batch)
    with closing(db.connect()) as conn,conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('INSERT INTO portable_pending_v1 VALUES(?,?)',(batch,'{}'))
        stage.mkdir()
        owner=(stage/'.owner').open('xb')
        lock(owner)
    try:
        yield stage
    finally:
        owner.close()
        recover(db,batch)


def lock(file):
    if os.name=='nt':
        import msvcrt
        msvcrt.locking(file.fileno(),msvcrt.LK_NBLCK,1)
    else:
        import fcntl
        fcntl.flock(file,fcntl.LOCK_EX|fcntl.LOCK_NB)


def recover(db,only=None):
    """Undo unfinished publication, retaining committed files. Only remove our own staging links."""
    with closing(db.connect()) as conn,conn:
        conn.execute('BEGIN IMMEDIATE')
        for batch,text in conn.execute('SELECT batch,plan FROM portable_pending_v1').fetchall():
            if only and only!=batch:continue
            require(re.fullmatch('[0-9a-f]{32}',batch))
            stage=db.root/('.portable-'+batch)
            require(stage.resolve()==stage.absolute() and not stage.is_symlink())
            if (stage/'.owner').exists():
                try:
                    with (stage/'.owner').open('r+b') as owner:lock(owner)
                except OSError:continue
            plan=json.loads(text)
            for src,dest in plan.get('links',[]):
                src,dest=Path(src),Path(dest)
                require(src.parent==dest.parent and src.name.startswith('.import-'+batch+'-'))
                if src.exists() and not src.is_symlink() and src.resolve()==src.absolute():
                    if not plan.get('committed') and dest.exists() and not dest.is_symlink() and src.samefile(dest):
                        dest.unlink()
                    src.unlink()
            if stage.is_dir():shutil.rmtree(stage)
            conn.execute('DELETE FROM portable_pending_v1 WHERE batch=?',(batch,))


def conflict(db,cid,catalogue,document):
    current=next((r for r in catalogue if r['candidate_id']==cid),None)
    if current is not None and current!=document['site']:return True
    if not cid.startswith('LOC_') and current is None:return True
    if cid in db.saved_sites() or cid in db.targets():return True
    notes=db.root/NOTES
    if notes.exists() and cid in json.loads(notes.read_text(encoding='utf8')):return True
    with closing(db.connect()) as conn:
        return any(conn.execute('SELECT 1 FROM '+table+' WHERE target=? LIMIT 1',(cid,)).fetchone()
                   for table in ('assets_v2','removed_v3','queries_v2','evidence_v2','investigation_v1'))


def match(path,r,cancel=None):
    desc=r['expected']
    if 'raster' not in desc:return False
    if file_info(path,cancel)!=desc['raster']:return False
    mask=Path(str(path)+'.msk')
    if mask.exists()!=('mask' in desc):return False
    return not mask.exists() or file_info(mask,cancel)==desc['mask']


def local_matches(stack,document,cancel=None):
    found={}
    for r in document['resources']:
        for path,local in stack.resources.items():
            if local.issue or local.identifier!=r['product'] or local.kind!=r['kind']:continue
            if local.uid and local.uid!=r['key']:continue
            if r['backend']=='unknown':continue
            if not path.is_file() or not match(path,r,cancel):continue
            if local.instrument!=r['instrument']:continue
            if r['backend']=='ctx' and (local.volume!=r['metadata']['volume'] or local.archive_id!=r['metadata']['ode']):continue
            if r['science']!=science(path,cancel):continue
            inspect_staged(r,path,cancel,checked=True)
            found[r['key']]=local
            break
    return found


def preview(path,db,stack,catalogue,cancel=None,progress=None):
    d,fingerprint=verify(path,cancel,progress)
    matches=local_matches(stack,d,cancel)
    cid=d['site']['candidate_id']
    summary=Plan(d,d['files']).summary()
    summary.update(collision=conflict(db,cid,catalogue,d) or any(r.target==cid for r in stack.resources.values()),
                   reuse=len(matches),new_files=sum(len(r['included']) for r in d['resources'] if r['key'] not in matches),
                   unavailable=[r['product'] for r in d['resources'] if r['key'] not in matches and not r['included']],
                   extension_names=list(d['extensions']))
    return summary,fingerprint


def inspect_staged(r,path,cancel,checked=False):
    m=r['metadata']
    if not checked:
        require(match(path,r,cancel),'Mismatched file identity')
        require(science(path,cancel)==r['science'],'Scientific grid, band, samples or mask mismatch')
    with rasterio.open(path) as src:
        tags=src.tags()
        if r['backend']=='ctx':
            actual=ctx.validate(src,m)
            for k in actual:
                require(m[k]==actual[k],'CTX raster metadata mismatch')
            if r['kind']!=ctx.FULL:
                require(tags.get('product_id')==r['product'] and tags.get('source_url')==m['url'])
                embedded=decode(tags['ctx_provenance'].encode())
                if m.get('grid'):require(m['scalar_sha256']==r['science']['samples'])
                for k in ('uid','source','window','pid','kind','url','resampling','requested'):
                    require(m[k]==embedded[k],'CTX provenance mismatch')
        elif r['backend']=='optical':
            require(src.crs.to_wkt()==m['crs'] and list(src.descriptions)==m['bands'] and list(src.transform)==m['transform']
                    and [src.width,src.height]==m['dimensions'] and list(src.scales)==m['scales']
                    and list(src.offsets)==m['offsets'] and src.dtypes[0]==m['dtype'])
            if r['kind']=='Source':
                actual=optical.validate_cube(path,dict(product_id=m['pid'],bern=m['bern']),cancel)
                require(actual['label']==m['label'],'Cube label mismatch')
            else:
                require(tags.get('product_id',tags.get('product'))==m['pid'] and
                        tags.get('source_url',tags.get('source'))==m['url'],'Optical product mismatch')
        else:
            require(src.count==1 and tags.get('product_id',m.get('manifest',{}).get('product_id','')).upper()==r['product'],
                    'RED product mismatch')
            if tags.get('source_url'):require(tags['source_url']==m['url'])
            if 'preview_only' in tags:require((tags['preview_only']=='True')==(r['kind']=='Overview'))


def import_files(db,lib,r,stage,cancel):
    """Return staged files, local key and optional registry insert. Never trust incoming filenames."""
    k,pid,kind,b=r['key'],r['product'],r['kind'],r['backend']
    m=dict(r['metadata'])
    sha256=r['expected']['raster']['sha256']
    directory=stage/uuid.uuid4().hex
    directory.mkdir()
    path=directory/('source.cub' if kind=='Source' else 'image.tif')
    inputs={'raster':path,'mask':Path(str(path)+'.msk'),'package':directory/'cubes.tar'}
    for role in r['included']:
        os.link(stage/r['expected'][role]['sha256'],inputs[role])
    if 'mask' in r['included']:
        with inputs['mask'].open('rb') as f:require(f.read(4) in (b'II*\0',b'MM\0*',b'II+\0',b'MM\0+'))
    inspect_staged(r,path,cancel)
    im.MapRaster(path,centric=b=='ctx')
    if 'package' in r['included']:
        require(shutil.disk_usage(stage).free>optical.EXPANDED+32*MB)
        copy=directory/'checked.cub'
        optical.extract(inputs['package'],pid,copy,cancel)
        require(optical.digest(copy,cancel)==sha256,'Package and cube disagree')
        copy.unlink()
    if b=='red':
        dest=db.root/'crops_v4'/'_portable'/sha(encode([k,r['expected']]))/(pid+'.tif')
        key=dest.relative_to(db.root).as_posix()
        files=[(path,dest)]
        if 'mask' in r['included']:files.append((inputs['mask'],Path(str(dest)+'.msk')))
        with rasterio.open(path) as src:
            if not src.tags().get('product_id') or 'preview_only' not in src.tags():
                with (directory/'manifest.csv').open('w',newline='',encoding='utf8') as f:
                    writer=csv.writer(f)
                    writer.writerow(['tif','product_id','preview_only'])
                    writer.writerow([dest.name,pid,str(kind=='Overview')])
                files.append((directory/'manifest.csv',dest.parent/'manifest.csv'))
        return files,key,None
    if b=='ctx':
        name=ctx.pilot_name(m) if kind==ctx.FULL else pid+'_'+k[4:]+'.tif'
        m.update(file=name,size=path.stat().st_size,managed=True,removed=False)
        if kind==ctx.FULL:m['managed_folder']=str(lib.folder)
        dest=lib.path(m)
        return [(path,dest)],k,('ctx_v3',m)
    m.update(managed=True,file=path.name,removed=False,checks={})
    dest=optical.Library(db).path(m)
    files=[]
    for role in r['included']:
        src=inputs[role]
        m['checks'][src.name]=dict(sha256=r['expected'][role]['sha256'],stamp=ctx.stamp(src))
        files.append((src,dest.with_name(src.name)))
    return files,k,('optical_v1',m)


def save_records(conn,db,d,cid,mapping,report,registrations):
    site=dict(d['site'],candidate_id=cid)
    dump=lambda x:json.dumps(x,allow_nan=False)
    conn.execute('INSERT INTO sites_v2 VALUES(?,?,?)',(cid,dump(site),dump(d['reference']) if d['reference'] else None))
    conn.execute('INSERT INTO target_v1 VALUES(?,?,?)',(cid,d['name'],d['assessed']))
    for q in d['queries']:
        # A private key keeps imported snapshots independent of the live query cache.
        lat,lon,radius,inst=q['parameters']
        key=dump([lat,lon,radius,inst+['Portable '+uuid.uuid4().hex]])
        saved=dict(q,key=key,portable_key=q['key'],portable=True)
        conn.execute('INSERT INTO searches VALUES(?,?,?)',(key,dump(saved),'{}'))
        conn.execute('INSERT INTO investigation_v1 VALUES(?,?,?)',(key,cid,q['failed_refresh']))
        conn.execute('INSERT INTO queries_v2 VALUES(?,?)',(cid,key))
    for table,m in registrations:
        conn.execute('INSERT INTO '+table+' VALUES(?,?)',(m['uid'],dump(m)))
    for r in d['resources']:
        if r['associated']:
            conn.execute('INSERT INTO assets_v2 VALUES(?,?,?)',(cid,mapping[r['key']],r['product']))
    for k,pid in d['detached'].items():
        conn.execute('INSERT INTO removed_v3 VALUES(?,?,?)',(cid,mapping.get(k,k),pid))
    for e in reversed(d['evidence']):
        payload=dict(e)
        event=payload.pop('event')
        utc=payload.pop('utc')
        if 'path' in payload:payload['path']=mapping.get(payload['path'],payload['path'])
        conn.execute('INSERT INTO evidence_v2(utc,target,event,payload) VALUES(?,?,?,?)',(utc,cid,event,dump(payload)))
    layers=[[mapping.get(l['key'],l['key']),l['display']] for l in d['layers']]
    conn.execute('INSERT INTO site_views_v1 VALUES(?,?,?)',(cid,dump(d['camera']),dump(layers)))
    conn.execute('INSERT INTO portable_v1 VALUES(?,?,?,?)',(cid,dump(d),dump(mapping),dump(report)))
    db._event(conn,cid,'portable import',dict(original=d['site']['candidate_id'],exported=d['exported'],restoration=report))


def publish(db,files,commit,cancel,stage):
    batch=stage.name.removeprefix(".portable-")
    links=[]
    for i,(_,dest) in enumerate(files):
        require(dest.resolve()==dest.absolute() and not dest.exists() and not dest.is_symlink(),
                'Destination already exists or is linked. Import into a clean workspace.')
        links.append([str(dest.with_name(f'.import-{batch}-{i}')),str(dest)])
    with closing(db.connect()) as conn,conn:
        require(conn.execute('UPDATE portable_pending_v1 SET plan=? WHERE batch=?',
                             (json.dumps(dict(links=links)),batch)).rowcount==1)
    for (source,_),(temp,target) in zip(files,links):
        check(cancel)
        tmp=Path(temp)
        tmp.parent.mkdir(exist_ok=True,parents=True)
        require(tmp.parent.resolve()==tmp.parent)
        try:os.link(source,tmp)
        except OSError:
            require(shutil.disk_usage(tmp.parent).free>source.stat().st_size+32*MB)
            with source.open('rb') as src,tmp.open('xb') as dst:transfer(src,dst,cancel=cancel)
        os.link(tmp,target)
    with closing(db.connect()) as conn,conn:
        conn.execute('BEGIN IMMEDIATE')
        check(cancel)
        commit(conn)
        check(cancel)
        conn.execute('UPDATE portable_pending_v1 SET plan=? WHERE batch=?',
                     (json.dumps(dict(links=links,committed=True)),batch))


def restore(path,db,lib,stack,catalogue,fingerprint,as_copy=False,cancel=None,progress=None):
    with staging(db) as stage:
        d,_=verify(path,cancel,progress,stage,fingerprint)
        original=d['site']['candidate_id']
        collision=conflict(db,original,catalogue,d) or any(r.target==original for r in stack.resources.values())
        require(not collision or as_copy,'Investigation already exists or catalogue differs. Choose Import as copy.')
        cid='LOC_copy_'+uuid.uuid4().hex if as_copy else original
        mapping={}
        report={}
        files=[]
        registrations=[]
        matches=local_matches(stack,d,cancel)
        for r in d['resources']:
            check(cancel)
            k=r['key']
            mapping[k]=k
            if k in matches:
                mapping[k]=matches[k].key(db.root)
                report[k]='Verified locally'
            elif r['included']:
                items,mapping[k],registration=import_files(db,lib,r,stage,cancel)
                if registration:registrations.append(registration)
                files.extend(items)
                report[k]='Restored exact bytes'
            else:
                require(all(stack.key(p)!=k for p in stack.resources),
                        'Local identity conflicts with the saved version')
                report[k]='Source permission required' if r['kind'] in ('Source',ctx.FULL) else 'Unavailable'
        def commit(conn):
            for table,m in registrations:
                if table=='optical_v1':
                    dest=optical.Library(db).path(m)
                    for name,meta in m['checks'].items():meta['stamp']=ctx.stamp(dest.with_name(name))
            save_records(conn,db,d,cid,mapping,report,registrations)
        publish(db,files,commit,cancel,stage)
        return cid,report


class RedRanges(optical.Ranges):
    budget=32*MB

    def opener(self,path,mode='rb',**kwargs):
        if Path(path).name!='observation.tif':raise FileNotFoundError(path)
        return ctx.pilot.RangeFile(self)

    def read_at(self,start,length):
        end=min(start+length,self.length)
        return b''.join(self.span(i,min(i+2*MB,end)-1) for i in range(start,end,2*MB))


def reproduce(db,lib,stage,r,cid,offline,cancel,progress):
    """Run a single saved request in isolation. Only verified results can enter the workspace."""
    from types import SimpleNamespace
    from .investigation import Investigations
    m,pid,kind=r['metadata'],r['product'],r['kind']
    temp=Investigations(stage/'attempt.sqlite',stage)
    overview=kind=='Overview'
    require(overview or kind=='Native crop','Use Retrieve imagery for a complete source')
    if r['backend']=='red':
        require(not offline and m.get('recipe'),'RED recipe or network unavailable')
        url=optical.color_url(pid[:-3]+'COLOR').replace('_COLOR','_RED')
        remote=RedRanges(url,cancel,progress)
        remote.metadata(pid)
        remote.span(0,15)
        remote.length=remote.identity[1]
        item=SimpleNamespace(id=pid,assets={'image':SimpleNamespace(href=url)})
        size=m['recipe']['extent']
        require(0<size<=(6000 if overview else 30000))
        centre=m['recipe']['centre_signed_east'] or ([0,0] if overview else None)
        location(centre)
        path=im.fetch(item,centre,size,stage,overview,int(size),None,[],opener=remote.opener)
        require(path,'No valid RED pixels')
        return path,dict(m,url=url,version=list(remote.identity),ranges=remote.ranges)
    if r['backend']=='ctx':
        work=ctx.Library(temp,lib.folder)
        row=ctx_row(m)
        source=lib.records().get(m['source'])
        request=m['requested']
        centre,size=request['centre_signed_east'],request['extent']
        if not overview:location(centre)
        if source and not source.get('removed'):
            observation=next((a for q in db.portable(cid)[0]['queries'] for a in q['rows']
                              if a.get('product_id')==pid and str(a.get('ode_id'))==row['ode_id']
                              and a.get('volume_id')==row['volume_id']),m.get('archive_record',{}))
            row.update({k:observation[k] for k in ('center_lat','center_lon_e') if observation.get(k) is not None})
            require('center_lat' in row and 'center_lon_e' in row,'Missing archived CTX centre. Use Retrieve imagery.')
            path=work.derive(cid,row,source,centre,size,overview,cancel=cancel)
        else:
            require(not overview,'Register the verified CTX strip first')
            path=work.native(cid,dict(m.get('archive_record',{}),**row),centre,size,cancel,progress,offline=offline)
    else:
        require(r['backend']=='optical')
        work=optical.Library(temp)
        recipe=m['recipe']
        require(recipe['input']!='ARP001','Register the original research file and recheck locally')
        row=dict(product_id=pid,ode_id=m.get('ode_id'))
        if r['instrument']=='CaSSIS':
            library=optical.Library(db)
            src=library.records().get(m['source'])
            require(src and not src.get('removed') and src['kind']=='Source','Register the saved CaSSIS cube first')
            list(library.files(src))
            path=library.path(src)
            row.update(bern=src['bern'],inventory=src['inventory'])
            source=dict(src,managed=False,file=str(path),checks={path.name:src['checks'][path.name]})
            with closing(temp.connect()) as conn,conn:
                conn.execute('INSERT INTO optical_v1 VALUES (?,?)',(source['uid'],json.dumps(source)))
        path,_=work.acquire(cid,row,kind,recipe['centre'],recipe['metres'],cancel=cancel,progress=progress,offline=offline)
    return path,clean(next(v for v in work.records().values() if work.path(v)==path))


def reconcile(db,lib,stack,cid,key=None,offline=True,cancel=None,progress=None):
    doc,mapping,report=db.portable(cid)
    validate(doc)
    rows={r['key']:r for r in doc['resources']}
    matches=local_matches(stack,doc,cancel)
    files=[]
    registration=None
    changes={}
    evidence={}
    with staging(db) as stage:
        for k in ([key] if key else rows):
            check(cancel)
            r=rows[k]
            current=mapping[k]
            new=current
            if k in matches:
                new=matches[k].key(db.root)
                report[k]='Verified locally'
            elif current!=k and any(local.key(db.root)==current and not local.issue and local.identifier==r['product']
                                      and local.kind==r['kind'] and path.is_file() and science(path,cancel)==r['science']
                                      for path,local in stack.resources.items()):
                report[k]='Equivalent science · different file'
            elif not key:
                report[k]='Source permission required' if r['kind'] in ('Source',ctx.FULL) else 'Unavailable'
            else:
                try:
                    path,m=reproduce(db,lib,stage,r,cid,offline,cancel,progress or (lambda *_:None))
                    actual=science(path,cancel)
                    expected={'raster':file_info(path,cancel)}
                    mask=Path(str(path)+'.msk')
                    if mask.exists():expected['mask']=file_info(mask,cancel)
                    evidence=dict(metadata=m,science=actual,files=expected)
                    exact=match(path,r,cancel) and m.get('uid',k)==k
                    if not r['science']:
                        report[k]='Reconstructed · original identity unverified, result not installed'
                    elif actual!=r['science']:
                        report[k]='Changed samples, validity or geometry · result not installed'
                    elif not exact and m.get('uid')==k:
                        report[k]='Equivalent science · different file under same identity, result not installed'
                    else:
                        candidate=dict(r,key=m.get('uid',k),metadata=m,expected=expected,included=list(expected))
                        for role,desc in expected.items():
                            os.link(path if role=='raster' else mask,stage/desc['sha256'])
                        files,new,registration=import_files(db,lib,candidate,stage,cancel)
                        report[k]='Reproduced exact identity and bytes' if exact else 'Equivalent science · different file'
                except InterruptedError:raise
                except (ValueError,OSError,optical.SourceNeeded) as exc:
                    report[k]='Unavailable · '+clean(str(exc))[:400]
            if new!=current:
                changes[current]=new
                mapping[k]=new
        def commit(conn):
            if registration:
                table,m=registration
                conn.execute('INSERT INTO '+table+' VALUES (?,?)',(m['uid'],json.dumps(m)))
            for old,new in changes.items():
                require(not conn.execute('SELECT 1 FROM removed_v3 WHERE target=? AND path IN (?,?)',(cid,old,new)).fetchone(),
                        'Resource explicitly detached')
                conn.execute('UPDATE assets_v2 SET path=? WHERE target=? AND path=?',(new,cid,old))
            layers,=conn.execute('SELECT layers FROM site_views_v1 WHERE target=?',(cid,)).fetchone()
            updated=[[changes.get(k,k),v] for k,v in json.loads(layers) if k not in changes.values()]
            conn.execute('UPDATE site_views_v1 SET layers=? WHERE target=?',(json.dumps(updated),cid))
            conn.execute('UPDATE portable_v1 SET mapping=?,report=? WHERE target=?',(json.dumps(mapping),json.dumps(report),cid))
            db._event(conn,cid,'portable restoration',dict(resource=key,report=report,attempt=evidence,mapping=mapping))
        publish(db,files,commit,cancel,stage)
    return report,changes
