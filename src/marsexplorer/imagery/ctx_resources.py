"""Individual ASU projected CTX resources. No Qt, mosaic cache or implicit network access."""
from contextlib import closing
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from threading import Lock

import numpy as np
import rasterio
from marsexplorer.archives import ctx_subset as subset
from rasterio.enums import Resampling
from rasterio.windows import Window
from rasterio.transform import Affine

import marsexplorer.archives.ctx_asu as pilot
import marsexplorer.imagery.raster as im
from marsexplorer.core.model import Resource

MIB = 1024**2
LIMIT = 512*MIB
WINDOW_LIMIT = 32*MIB
FULL = 'Full strip'
PID = re.compile(r'[A-Z]\d{2}_\d{6}_\d{4}_[A-Z0-9]{2}_\d{2}[NS]\d{3}[EW]')
# Local pilot fingerprints, checked against ODE and ASU length, first 64 KiB and geometry.
# These are not checksums published by the provider.
PILOT = {
    '7d6d3513e3e6f71aa56e441d60ab7585ea191bcae4bca35e30a7dddc6826708a':
        ('F22_044419_1771_XN_02S124W','MROX_2482','25474707'),
    '264c2e86eaa756e8b9afe71f67eb6aa69eaf84a4028f25c75504a338a46c3ae2':
        ('N06_064568_1770_XN_03S124W','MROX_3641','28670303'),
    '9d1db1af6872ffb1d8071b97239f2bb740a8d4d4bed69441d80ab75c37c1170d':
        ('U07_073537_1769_XN_03S124W','MROX_4210','35867225')
}


def identity(row):
    pid = str(row.get('product_id','')).upper()
    volume = str(row.get('volume_id','')).upper()
    ode = str(row.get('ode_id') or '')
    if (row.get('instrument') != 'CTX' or row.get('product_type') != 'EDR'
            or not PID.fullmatch(pid) or str(row.get('observation_id')).upper()!=pid
            or not re.fullmatch('MROX_[0-9]+',volume) or not ode.isdecimal()):
        raise ValueError('Need one matching CTX EDR, acquisition, ODE ID and MROX volume')
    return info(pid,volume,ode)


def info(pid,volume,ode):
    return dict(pid=pid,volume=volume,ode=ode,url=pilot.asu_url(pid,volume),
                provider='ASU prj_full',archive='ODE CTX EDR')


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def stamp(path):
    s=path.stat()
    return [s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_ino]


def safe(path,folder):
    if (path.parent != folder or path.is_symlink() or path.resolve()!=path.absolute()
            or folder.resolve()!=folder.absolute() or path.is_junction()):
        raise ValueError('Expected a direct, non-linked file in the configured folder')


def check_cancel(cancel):
    if cancel and cancel.is_set():
        raise InterruptedError('Cancelled. No partial source published.')


def validate(src, data, row=None, decode=False, cancel=None):
    if (src.driver!='GTiff' or src.count!=1 or src.dtypes[0] not in ('uint8','uint16','int16')
            or src.transform.a<=0 or src.transform.e>=0 or src.transform.b or src.transform.d
            or src.width*src.height>2_000_000_000 or math.prod(src.block_shapes[0])>16_777_216):
        raise ValueError('Expected a single-band north-up projected CTX GeoTIFF with bounded blocks')
    pilot.source_coordinates(src.crs,0,0)
    for tags in [src.tags(),src.tags(1)]:
        for name,expected in [('product_id',data['pid']),('observation_id',data['pid']),
                              ('volume_id',data['volume']),('instrument','CTX')]:
            if str(tags.get(name,expected)).upper()!=expected:
                raise ValueError('Conflicting CTX metadata for '+name)
    if data.get('kind',FULL)==FULL:
        if not all(1<=x<=30 for x in src.res):
            raise ValueError('Unexpected projected full CTX pixel spacing')
        if row:
            pilot.window_for(src,float(row['center_lat']),float(row['center_lon_e']),1)
    if decode:
        for _,window in src.block_windows(1):
            check_cancel(cancel)
            src.read(1,window=window,masked=True)
    return dict(dimensions=[src.width,src.height],spacing=list(src.res),crs=src.crs.to_wkt(),
                transform=list(src.transform)[:6],bounds=list(src.bounds),dtype=src.dtypes[0],
                mask=[f.name for f in src.mask_flag_enums[0]],nodata=src.nodata,
                scale=src.scales[0],offset=src.offsets[0],blocks=list(src.block_shapes[0]),
                compression=str(src.compression),overviews=src.overviews(1))


def probe(row):
    data=identity(row)
    try:
        remote=pilot.RangeSource(data['url'],budget=WINDOW_LIMIT,timeout=18)
        remote._get(remote.length-1,remote.length-1)
        stable=bool((remote.etag and not remote.etag.startswith('W/')) or remote.last_modified)
        data.update(ranges=stable,size=remote.length,diagnostic='HTTP 206 at both ends' if stable
                    else 'Range access lacks a stable version identifier. Use a full source.')
    except OSError as exc:
        response,size=pilot.open_full_response(data['url'],18)
        with response:
            data.update(ranges=False,size=size,diagnostic=str(exc))
    return data


def pilot_name(data):
    suffix=hashlib.sha256(data['url'].encode()).hexdigest()[:16]
    return data['pid']+'_'+suffix+'.tif'


def transfer(url, dest, expected, cancel, progress, validate_file, limit=LIMIT, timeout=600):
    """The caller has obtained explicit authorisation for this destination and cap."""
    if dest.exists() or dest.is_symlink():
        raise FileExistsError('File already present. Refresh or verify it first.')
    if expected and expected>limit:
        raise ValueError('Advertised size exceeds transfer limit')
    dest.parent.mkdir(parents=True,exist_ok=True)
    safe(dest,dest.parent)
    if shutil.disk_usage(dest.parent).free < (expected or limit)+16*MIB:
        raise OSError('Insufficient free disk space for full source and reserve')
    check_cancel(cancel)
    start=time.monotonic()
    response,length=pilot.open_full_response(url,20)
    tmp=None
    try:
        with response:
            if (length and length>limit) or (expected and length and length!=expected):
                raise ValueError('Source size changed or exceeds limit. Check availability again.')
            total=length or expected
            used=0
            with tempfile.NamedTemporaryFile(dir=dest.parent,suffix='.part',delete=False) as f:
                tmp=Path(f.name)
                while True:
                    check_cancel(cancel)
                    if time.monotonic()-start>timeout: raise TimeoutError('Transfer time limit')
                    part=response.read(min(256*1024,limit-used+1))
                    if not part: break
                    used+=len(part)
                    if used>limit or (total and used>total): raise ValueError('Transfer limit exceeded')
                    f.write(part)
                    progress(used,total)
            if total and used!=total: raise OSError('Incomplete source')
        check_cancel(cancel)
        if hasattr(progress,'processing'): progress.processing()
        result=validate_file(tmp)
        check_cancel(cancel)
        os.link(tmp,dest)  # Same-volume atomic publication, no overwriting a concurrent import.
        return result
    finally:
        if tmp: tmp.unlink(missing_ok=True)


def source_record(path,data,row,managed,cancel=None):
    before=stamp(path)
    with path.open('rb') as f:
        if f.read(4) not in (b'II*\0',b'MM\0*',b'II+\0',b'MM\0+'):
            raise ValueError('Invalid TIFF signature')
    with rasterio.open(path,driver='GTiff') as src:
        if len(src.files)!=1: raise ValueError('Expected a self-contained TIFF without sidecars')
        metadata=validate(src,data,row,True,cancel)
    sha=digest(path)
    if stamp(path)!=before: raise ValueError('Source changed during validation')
    uid='ctx:'+sha
    return dict(data,**metadata,uid=uid,source=uid,sha=sha,kind=FULL,managed=managed)


class Library:
    def __init__(self,db,folder):
        self.db=db
        self.folder=Path(folder).absolute()
        self.derived=db.root/'ctx_derivatives'
        self._native_lock=Lock()
        self.checked={}
        self.unverified={}

    def records(self):
        with closing(self.db.connect()) as db:
            return {uid:json.loads(raw) for uid,raw in db.execute('SELECT uid,metadata FROM ctx_v3')}

    def remember(self,path,data):
        data=dict(data,file=path.name,size=path.stat().st_size)
        if data['managed'] and data['kind']==FULL:
            data['managed_folder']=str(self.folder)
        with closing(self.db.connect()) as db,db:
            db.execute('INSERT OR REPLACE INTO ctx_v3 VALUES (?,?)',
                       (data['uid'],json.dumps(data,allow_nan=False)))
        self.checked[path]=(stamp(path),data['sha'])
        return data

    def path(self,d):
        return (self.folder if d['kind']==FULL else self.derived)/d['file']

    def verify(self,path,d):
        safe(path,self.folder if d['kind']==FULL else self.derived)
        if not path.is_file(): raise FileNotFoundError('Missing file')
        if any(Path(str(path)+s).exists() for s in ('.msk','.aux.xml','.ovr')):
            raise ValueError('Unexpected external TIFF metadata or mask')
        mark=(stamp(path),d['sha'])
        if self.checked.get(path)!=mark:
            if digest(path)!=d['sha']: raise ValueError('Checksum mismatch')
            self.checked[path]=mark

    def inventory(self):
        found,issues={},{}
        records=self.records()
        known=set()
        for d in records.values():
            path=self.path(d)
            known.add(path)
            if d.get('removed'): continue
            try:
                self.verify(path,d)
                if d['kind']==FULL and d.get('managed_folder')!=str(self.folder):
                    d=dict(d,managed=False)
                found[path]=d
            except (OSError,ValueError) as e:
                issues[path]=str(e)
        try:
            sources=list(self.folder.iterdir()) if self.folder.is_dir() else []
        except OSError as e:
            issues[self.folder]=str(e)
            sources=[]
        if sources:
            for path in sources:
                if path in known or path.suffix.lower() not in ('.tif','.tiff'): continue
                try:
                    safe(path,self.folder)
                    mark=stamp(path)
                    prior=self.unverified.get(path)
                    sha=prior[1] if prior and prior[0]==mark else digest(path)
                    self.unverified[path]=(mark,sha)
                    if sha in PILOT and 'ctx:'+sha not in records:
                        data=source_record(path,info(*PILOT[sha]),None,False)
                        found[path]=self.remember(path,data)
                        records[data['uid']]=data
                    else:
                        issues[path]='Unverified or duplicate. Select its CTX record and verify explicitly.'
                except (OSError,ValueError,rasterio.errors.RasterioError) as e:
                    issues[path]=str(e)
        return found,issues

    def import_local(self,row,path,cancel=None):
        safe(path,self.folder)
        data=identity(row)
        response,size=pilot.open_full_response(data['url'],20)
        with response,path.open('rb') as local:
            if not size or size!=path.stat().st_size or response.read(65536)!=local.read(65536):
                raise ValueError('ASU length or TIFF prefix did not match')
        result=source_record(path,data,row,False,cancel)
        check_cancel(cancel)
        previous=self.records().get(result['uid'])
        if previous and (previous['pid']!=data['pid'] or previous['volume']!=data['volume']
                         or previous['ode']!=data['ode'] or not previous.get('removed')):
            raise ValueError('Already recorded or conflicting identity')
        return self.remember(path,result)

    def download(self,row,remote,cancel,progress):
        data=identity(row)
        if data['url']!=remote['url']: raise ValueError('Check this product first')
        for d in self.records().values():
            if d['kind']==FULL and d['url']==data['url'] and not d.get('removed'):
                if d['ode']!=data['ode']: raise ValueError('Conflicting ODE ID')
                if not self.path(d).exists(): continue
                self.verify(self.path(d),d)
                return d
        path=self.folder/pilot_name(data)
        result=transfer(data['url'],path,remote['size'],cancel,progress,
                        lambda tmp:source_record(tmp,data,row,True,cancel))
        return self.remember(path,result)

    def attach(self,cid,d,*,transaction=None,**fields):
        path=self.path(d)
        self.verify(path,d)
        r=Resource(path,'CTX',d['pid'],d['kind'],'',max(d['spacing']),tuple(d['dimensions']),
                   '',d['uid'],d['volume'],d['ode'])
        context=dict(source=d['source'],source_url=d['url'],ode_id=d['ode'],volume=d['volume'],
                     window=d.get('window'),bounds=d['bounds'],spacing=d['spacing'],**fields)
        if transaction is None:
            self.db.associate(cid,r,'retrieve',**context)
        else:
            self.db.link_resource(transaction,cid,r,'retrieve',**context)
        return path

    def check_grid(self,row,transfer):
        """Explicit refresh acknowledges a changed remote grid for subsequent crops."""
        return self._grid(identity(row),transfer,refresh=True)

    def _grid(self,data,transfer,refresh=False):
        meta=transfer.discover(data)
        with closing(self.db.connect()) as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS ctx_grid_v1 (identity TEXT PRIMARY KEY, snapshot TEXT)')
            key=subset.key(data)
            old=db.execute('SELECT snapshot FROM ctx_grid_v1 WHERE identity=?',(key,)).fetchone()
            if old and not refresh and subset.fingerprint(json.loads(old[0]))!=subset.fingerprint(meta):
                raise ValueError('ASU source changed. Check the native grid explicitly before retrying.')
            db.execute('INSERT OR REPLACE INTO ctx_grid_v1 VALUES (?,?)',(key,json.dumps(meta)))
        return meta

    def native(self,cid,row,centre,amount,cancel=None,progress=None,*,transfer=None,offline=False):
        with self._native_lock:
            return self._native(cid,row,centre,amount,cancel,progress,transfer,offline)

    def _native(self,cid,row,centre,amount,cancel,progress,transfer,offline):
        data=identity(row)
        request=dict(centre_signed_east=list(centre),extent=amount,unit='projected metres')
        check_cancel(cancel)
        found,_=self.inventory()
        same=[d for d in found.values() if d['pid']==data['pid']]
        if any(any(d[k]!=data[k] for k in ('volume','ode','url')) for d in same):
            raise ValueError('Conflicting CTX product identity')
        def equivalent(d):
            if d.get('requested')==request: return True
            if not d.get('grid'): return False
            try:
                return subset.window(d['grid'],centre,amount)==d['window']
            except ValueError:
                return False
        matches=[d for d in same if d['kind']=='Native crop' and equivalent(d)]
        check_cancel(cancel)
        if len(matches)>1:
            raise ValueError('Multiple historical versions. Select a specific stored resource.')
        if matches:
            return self.attach(cid,matches[0],reused=True,**request)
        sources=[d for d in same if d['kind']==FULL]
        if len(sources)>1:
            raise ValueError('Select a specific full source version.')
        if sources:
            return self.derive(cid,row,sources[0],centre,amount,cancel=cancel)
        if offline:
            raise ValueError('No matching stored crop or verified local CTX strip. Offline.')
        tx=transfer or subset.Transfer(cancel,progress)
        meta=self._grid(data,tx)
        region=subset.window(meta,centre,amount)
        x,y,w,h=region
        subset.tiles(region)
        self.derived.mkdir(exist_ok=True)
        if shutil.disk_usage(self.derived).free < w*h*2+8*MIB:
            raise OSError('Insufficient space for CTX subset')
        pixels,parts=tx.assemble(meta,region)
        if progress and hasattr(progress,'processing'): progress.processing()
        source=subset.fingerprint(meta)
        pixel_sha=subset.sha(pixels)
        uid='ctx:'+subset.key(['asu-native-png-v1',data,source,region,pixel_sha])
        old=self.records().get(uid)
        check_cancel(cancel)
        if old and not old.get('removed') and self.path(old).exists():
            return self.attach(cid,old,reused=True,**request)
        transform=subset.grid(meta).transform*Affine.translation(x,y)
        dest=self.derived/(data['pid']+'_'+uid[4:]+'.tif')
        safe(dest,self.derived)
        details=dict(data,uid=uid,source=source,kind='Native crop',window=region,resampling='none',
                     requested=request,requesting_site=cid,managed=True,grid=meta,
                     archive_record={k:row[k] for k in ('instrument','product_type','observation_id','product_id',
                         'ode_id','volume_id','utc','center_lat','center_lon_e','map_resolution_raw') if k in row},
                     extent_m=[w*transform.a,-h*transform.e],scalar_sha256=pixel_sha,
                     validity='Original validity mask unknown. All returned DNs including zeros retained.',
                     convention='planetocentric latitude, signed east longitude, zero-based column/row window',
                     transfer=dict(method='asu-native-png-v1',endpoint=subset.ENDPOINT,tiles=parts,
                                   bytes=tx.used,requests=tx.requests,seconds=time.monotonic()-tx.started))
        with tempfile.NamedTemporaryFile(dir=self.derived,suffix='.part',delete=False) as f:
            temp=Path(f.name)
        try:
            with rasterio.open(temp,'w',driver='GTiff',count=1,dtype='uint8',width=w,height=h,
                               crs=subset.GRID,transform=transform,tiled=True,compress='deflate') as out:
                out.write(pixels,1)
                out.update_tags(product_id=data['pid'],instrument='CTX',volume_id=data['volume'],
                                source_url=data['url'],overview='False',ctx_provenance=json.dumps(details))
            with rasterio.open(temp) as test:
                details.update(validate(test,details))
                if (test.transform!=transform or test.crs!=subset.GRID or len(test.files)!=1
                        or test.nodata is not None or not test.read_masks(1).all()
                        or not np.array_equal(test.read(1),pixels)):
                    raise ValueError('Native subset round trip failed')
            details['sha']=digest(temp)
            tx.check()
            check_cancel(cancel)
            os.link(temp,dest)
            try:
                stored=dict(details,file=dest.name,size=dest.stat().st_size)
                with closing(self.db.connect()) as db,db:
                    db.execute('INSERT OR REPLACE INTO ctx_v3 VALUES (?,?)',
                               (uid,json.dumps(stored,allow_nan=False)))
                    self.attach(cid,stored,transaction=db,reused=False,**request)
            except Exception:
                self.checked.pop(dest,None)
                dest.unlink()
                raise
        finally:
            temp.unlink(missing_ok=True)
        return dest

    def derive(self,cid,row,local,centre,amount,overview=False,remote=None,cancel=None):
        data=identity(row)
        if local:
            if any(local[k]!=data[k] for k in ('url','ode','pid')) or local['kind']!=FULL:
                raise ValueError('Different CTX source selected')
            path=self.path(local)
            self.verify(path,local)
            source=local['uid']
            context=rasterio.open(path)
        else:
            if not remote or remote['url']!=data['url'] or not remote['ranges']:
                raise ValueError('No reliable range access. Verify a local TIFF or authorise a full download.')
            reader=pilot.RangeSource(data['url'],budget=WINDOW_LIMIT,timeout=18)
            validator=reader.etag if reader.etag and not reader.etag.startswith('W/') else reader.last_modified
            if not validator or reader.length!=remote['size']:
                raise ValueError('No stable remote version. Use a verified full source.')
            source='remote:'+hashlib.sha256((data['url']+validator+str(reader.length)).encode()).hexdigest()
            data.update(validator=validator,remote_length=reader.length)
            context=rasterio.open('observation.tif',driver='GTiff',opener=reader.opener)
        with context as src:
            check_cancel(cancel)
            validate(src,data,row)
            if not 1<=amount<=100000: raise ValueError('Invalid size')
            if overview:
                window=Window(0,0,src.width,src.height)
                factor=amount/max(src.width,src.height)
                if factor>=1 or amount>6000: raise ValueError('Choose a smaller overview dimension (maximum 6000 px)')
                width,height=[max(1,round(n*factor)) for n in (src.width,src.height)]
            else:
                window,*_=pilot.window_for(src,centre[1],centre[0],amount)
                width,height=int(window.width),int(window.height)
            if width*height>36_000_000: raise ValueError('Choose a smaller window (36 megapixel limit)')
            win=[int(n) for n in window.flatten()]
            kind='Overview' if overview else 'Native crop'
            method='nearest' if overview else 'none'
            signature=json.dumps([source,win,width,height,method,1])
            uid='ctx:'+hashlib.sha256(signature.encode()).hexdigest()
            request=dict(centre_signed_east=None if overview else list(centre),extent=amount,
                         unit='maximum pixels' if overview else 'projected metres')
            old=self.records().get(uid)
            if old and not old.get('removed') and self.path(old).exists():
                return self.attach(cid,old,reused=True,**request)
            self.derived.mkdir(exist_ok=True)
            dest=self.derived/(data['pid']+'_'+uid[4:]+'.tif')
            safe(dest,self.derived)
            transform=src.window_transform(window)*Affine.scale(window.width/width,window.height/height)
            details=dict(data,uid=uid,source=source,kind=kind,window=win,resampling=method,
                         requested=request,requesting_site=cid,managed=True,
                         extent_m=[width*transform.a,-height*transform.e],
                         convention='planetocentric latitude, signed east longitude, zero-based column/row window')
            profile=dict(driver='GTiff',count=1,width=width,height=height,crs=src.crs,
                         transform=transform,dtype=src.dtypes[0],nodata=src.nodata,
                         tiled=True,compress='deflate',blockxsize=256,blockysize=256)
            with tempfile.NamedTemporaryFile(dir=self.derived,suffix='.part',delete=False) as f:
                temp=Path(f.name)
            try:
                any_valid=False
                with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True),rasterio.open(temp,'w',**profile) as out:
                    out.scales=src.scales
                    out.offsets=src.offsets
                    if src.units[0]: out.set_band_unit(1,src.units[0])
                    out.update_tags(product_id=data['pid'],instrument='CTX',source_url=data['url'],
                                    volume_id=data['volume'],overview=str(overview),
                                    ctx_provenance=json.dumps(details))
                    for y in range(0,height,256):
                        check_cancel(cancel)
                        h=min(height-y,256)
                        dest_win=Window(0,y,width,h)
                        sy=window.height/height
                        part=Window(window.col_off,window.row_off+y*sy,window.width,h*sy)
                        kwargs=dict(out_shape=(h,width),resampling=Resampling.nearest) if overview else {}
                        pixels=src.read(1,window=part,**kwargs)
                        mask=src.read_masks(1,window=part,**kwargs)
                        any_valid |= bool(mask.any())
                        out.write(pixels,1,window=dest_win)
                        out.write_mask(mask,window=dest_win)
                if not any_valid: raise ValueError('Window contains no declared valid pixels')
                with rasterio.open(temp) as test:
                    details.update(validate(test,details,decode=True,cancel=cancel))
                    if test.transform!=transform or test.crs!=src.crs or len(test.files)!=1:
                        raise ValueError('Derivative grid or internal mask validation failed')
                details['sha']=digest(temp)
                if not local: details['transfer']=reader.metrics()
                else: self.verify(path,local)
                check_cancel(cancel)
                os.link(temp,dest)
            finally:
                temp.unlink(missing_ok=True)
        return self.attach(cid,self.remember(dest,details),reused=False,**request)

    def plan(self,resource):
        if resource.uid.startswith('opt:'):
            from .optical import Library as Optical
            return Optical(self.db).plan(resource)
        path=resource.path
        records=self.records()
        data=records.get(resource.uid)
        if resource.uid:
            if not data or self.path(data)!=path or data.get('removed') or data['pid']!=resource.identifier:
                raise ValueError('Unrecognised resource')
            self.verify(path,data)
            expected=pilot_name(data) if data['kind']==FULL else data['pid']+'_'+data['uid'][4:]+'.tif'
            if data['managed'] and path.name!=expected: raise ValueError('Unexpected managed file name')
            owned=data['managed'] and (data['kind']!=FULL or data.get('managed_folder')==str(self.folder))
            files=[path] if owned else []
        else:
            if path.resolve()!=path.absolute(): raise ValueError('Linked path not allowed')
            files=im.cache_files(path,self.db.root)
        linked=sorted(cid for cid,_ in self.db.associations({path:resource}))
        children=[r['file'] for r in records.values() if r['source']==resource.uid and
                  r['uid']!=resource.uid and not r.get('removed')]
        return dict(path=str(path),product=resource.identifier,kind=resource.kind,
                    bytes=sum(f.stat().st_size for f in files or [path]),sites=linked,
                    retained_derivatives=children,files=[str(f) for f in files],
                    stamps=[stamp(f) for f in files or [path]])

    def remove(self,resource,confirmed):
        if resource.uid.startswith('opt:'):
            from .optical import Library as Optical
            return Optical(self.db).remove(resource,confirmed)
        if self.plan(resource)!=confirmed:
            raise ValueError('File or associations changed. Review again.')
        # Only remove managed files. Pilot and imported originals are always retained.
        for file in confirmed['files']:
            Path(file).unlink()
        with closing(self.db.connect()) as db,db:
            if resource.uid:
                d=self.records()[resource.uid]
                d['removed']=True
                db.execute('UPDATE ctx_v3 SET metadata=? WHERE uid=?',(json.dumps(d),resource.uid))
            for cid in confirmed['sites']:
                self.db._event(db,cid,'deleted' if confirmed['files'] else 'reference removed',
                               dict(path=resource.key(self.db.root),product=resource.identifier))
