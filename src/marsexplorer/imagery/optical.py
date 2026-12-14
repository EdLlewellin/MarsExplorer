"""Validated optical inputs. No network on scan, registration or local derivation."""
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
import time
import zlib

import numpy as np
import rasterio
from rasterio.windows import Window
import requests

from marsexplorer.archives import bern
from marsexplorer.core.model import Resource
from . import raster as im
from .ctx_resources import stamp, safe, check_cancel, MIB

LIMIT=192*MIB
PREFIX=16384
EXPANDED=950*MIB
COLOR=r'[A-Z]{3}_\d{6}_\d{4}_COLOR'
BANDS=('NIR','RED','BLUE-GREEN')
FIXTURES={
    'PSP_005770_1745_COLOR':'14026a8a1ce7793812212352a943dc8cf2d0787255945e537568a11af4801da8',
    'PSP_004847_1745_COLOR':'5d472d41203598342e74ee50a4fe5f0a280046099e33c0d0c5571ee6803d591b',
    'MY34_001925_187_0':'d689628a9f51389bb7170a90795742f14c0c46a9a990d44c7ea21e3ce56f3094',
    'MY34_003697_003_1':'de961f49b3719a28c8a96e786597540fbd994ddab4fde43c65758d1c6883f8d8',
    'MY35_014165_353_0':'31966829e9c3ce06c1f53362a05e831e0cc1675f207855b981e2a2e140d1dc84'}


class SourceNeeded(ValueError):
    """No verified cube or matching stored derivative is available."""


def require(test,message='Unexpected scientific source or format'):
    if not test:raise ValueError(message)


def digest(path,cancel=None):
    h=hashlib.sha256()
    with path.open('rb') as f:
        while chunk:=f.read(MIB):
            check_cancel(cancel)
            h.update(chunk)
    return h.hexdigest()


def cube_url(row):
    pid=row['product_id']
    b=row['bern']
    require(re.fullmatch(bern.ID,pid) and pid==b['Image_ID'])
    require(re.fullmatch('M0[0-9]{2}',b['MTP']),'Unknown MTP path convention')
    return f"https://observations.cassis.unibe.ch/stage3/M{b['MTP'][2:]}/{pid}/cubes.tar"


def color_url(pid):
    require(re.fullmatch(COLOR,pid))
    return f'https://astrogeo-ard.s3-us-west-2.amazonaws.com/mars/mro/hirise/uncontrolled/{pid}/{pid}.tif'


def verify_inventory(root,row):
    import sqlite3
    meta=row['inventory']
    require(re.fullmatch('[a-f0-9]{64}',meta['snapshot']))
    path=root/'bern'/(meta['snapshot']+'.sqlite3')
    require(bern.info(path)==meta,'Bern index metadata mismatch')
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as conn:
        record=conn.execute('SELECT raw FROM obs WHERE pid=?',(row['product_id'],)).fetchone()
        require(record and json.loads(record[0])==row['bern'],'Inventory row changed')


def cube_member(header,pid):
    member=tarfile.TarInfo.frombuf(header,'ascii','strict')
    require(member.type in (tarfile.REGTYPE,tarfile.AREGTYPE) and not member.linkname
            and member.name==pid+'.cubeit.cub' and member.size>0,'Unsafe or wrong cube member')
    require(member.size<=EXPANDED,f'Cube expands to {member.size/MIB:.1f} MiB, above the {EXPANDED//MIB} MiB limit. '
            'A smaller local crop cannot reduce the required source.')
    return member


def probe(root,row):
    verify_inventory(root,row)
    url=cube_url(row)
    with requests.get(url,headers={'Range':f'bytes=0-{PREFIX-1}','Accept-Encoding':'identity'},
                      allow_redirects=False,stream=True,timeout=(8,20)) as r:
        match=re.fullmatch(rf'bytes 0-{PREFIX-1}/(\d+)',r.headers.get('Content-Range',''))
        require(r.status_code==206 and match and not r.headers.get('Content-Encoding'),'Unconfirmed Bern range')
        size=int(match[1])
        require(PREFIX<size<=LIMIT,f'Bern package is {size/MIB:.1f} MiB. Transfer limit is {LIMIT//MIB} MiB. '
                'Bern requires the complete package even for a small crop. Try another observation.')
        header=zlib.decompressobj(31).decompress(r.raw.read(PREFIX),512)
        member=cube_member(header,row['product_id'])
        return dict(url=url,size=size,expanded=member.size,etag=r.headers.get('ETag'))


def required_space(meta):
    require(0<meta['expanded']<=EXPANDED)
    return meta['size']+meta['expanded']+128*MIB


def download(row,approved,dest,cancel,progress):
    require(approved['url']==cube_url(row) and 2<approved['size']<=LIMIT)
    require(shutil.disk_usage(dest.parent).free>required_space(approved),'Insufficient disk space')
    check_cancel(cancel)
    start=time.monotonic()
    with requests.get(approved['url'],headers={'Accept-Encoding':'identity'},allow_redirects=False,
                      stream=True,timeout=(8,25)) as r:
        require(r.status_code==200 and int(r.headers.get('Content-Length',0))==approved['size']
                and r.headers.get('ETag')==approved['etag'] and not r.headers.get('Content-Encoding'),
                'Package changed after confirmation')
        with dest.open('xb') as f:
            for chunk in r.raw.stream(128*1024):
                check_cancel(cancel)
                require(time.monotonic()-start<600 and f.tell()+len(chunk)<=approved['size'],'Transfer limit')
                f.write(chunk)
                progress(f.tell(),approved['size'])
            require(f.tell()==approved['size'],'Incomplete package')
    progress.processing()


def extract(package,pid,dest,cancel=None,expected=None):
    """Only one plain regular member. Never follow archive paths or parse extended headers."""
    require(package.stat().st_size<=LIMIT)
    check_cancel(cancel)
    with gzip.open(package,'rb') as src:
        member=cube_member(src.read(512),pid)
        require(expected is None or member.size==expected,'Expanded cube size changed')
        left=member.size
        with dest.open('xb') as f:
            while left:
                check_cancel(cancel)
                chunk=src.read(min(left,MIB))
                require(chunk,'Truncated cube')
                f.write(chunk)
                left-=len(chunk)
        tail=src.read(MIB+1)
        require(1024<=len(tail)<=MIB and not any(tail),'Unexpected extra archive contents')


PACKAGES={
    'MY34_001925_187_0':'2c5e9bdb53ebf37442de551eb302dfa1da055585932235b929452c3f271dc573',
    'MY34_003697_003_1':'c2fcd0b58a17ffe7ef57cb74791c6331445f2aebbbef62af4b828de4c4539c64',
    'MY35_014165_353_0':'b6cafb18995de865d1443ecd5e7899e7e482494f294f3c0b52eff7c094919644'}


def companions(path,pid,cancel):
    """Ancillary references only. The embedded Mapping group defines this raster."""
    stem='Jpm' if pid.startswith('MY35') else pid
    files={}
    package=path.with_name(stem+'.tar')
    if package.is_file() and package.stat().st_size<=LIMIT and digest(package,cancel)==PACKAGES[pid]:
        files['package']=dict(path=str(package),sha256=PACKAGES[pid],managed=False)
    for suffix in ('.map','.binned.map','.lbl'):
        file=path.parent.parent/(stem+suffix)
        if file.is_file() and file.stat().st_size<=65536 and not file.is_symlink():
            files[suffix]=dict(path=str(file),sha256=digest(file),managed=False,role='adjacent research file')
    return files


def validate_cube(path,row,cancel):
    with path.open('rb') as f:
        label=f.read(65536).split(b'\0')[0].decode()
    def field(name):
        values=set(re.findall(r'^\s*'+name+r'\s*=\s*([^\s]+)',label,re.M))
        require(len(values)==1,'Ambiguous or missing '+name)
        return values.pop()
    pid=row['product_id']
    require(field('ObservationId')==pid==row['bern']['Image_ID'] and
            field('StartTime')==row['bern']['Image_time'] and field('FileName').startswith(pid+'_')
            and field('UniqueIdentifier').isdigit(),'Bern and embedded cube identity differ')
    require(field('ProjectionName')=='Equirectangular' and field('LatitudeType')=='Planetocentric'
            and field('LongitudeDirection')=='PositiveEast' and float(field('CenterLongitude'))==180)
    require(field('TargetName')=='Mars' and field('ProducerId')=='UBE' and
            field('ProductId').startswith('M'+row['bern']['MTP'][2:]) and
            3376000<=float(field('EquatorialRadius'))==float(field('PolarRadius'))<=3396190 and
            float(field('PixelResolution'))==4 and field('Type')=='Real' and
            field('Format')=='Tile' and 0<int(field('TileSamples'))<=2048 and
            0<int(field('TileLines'))<=2048 and '^Core' not in label and '^Data' not in label)
    wave=re.search(r'^\s*Center\s*=\s*\(([^)]+)\)\s*<nm>',label,re.M)
    wavelengths=list(map(float,wave[1].split(','))) if wave else None
    with rasterio.open(path,driver='ISIS3') as src:
        require(src.files==[str(path)] and src.transform.a==4 and src.transform.e==-4
                and src.transform.b==src.transform.d==0 and src.nodata is not None
                and (not wavelengths or len(wavelengths)==src.count))
        require(src.crs and src.res==(4,4) and 2<=src.count<=4 and src.width*src.height*src.count*4<=EXPANDED
                and set(src.dtypes)=={'float32'} and set(src.scales)=={1} and set(src.offsets)=={0}
                and len(set(src.descriptions))==src.count
                and set(src.descriptions)==set(row['bern']['Filters'].split('-'))<=set(('RED','PAN','NIR','BLU')))
        for y in range(0,src.height,128):
            check_cancel(cancel)
            src.read(window=Window(0,y,src.width,min(128,src.height-y)))
    return dict(label=label,wavelengths_nm=wavelengths,unique_identifier=field('UniqueIdentifier'),
                units='Unverified · projected 4 m stored grid, detector sampling differs')


def region(src,centre,size):
    require(0<size<=30000)
    win=im.native_window(src,centre,size,require_centre=True)
    require(win.width*win.height*src.count*4<=64*MIB,'Reduce crop size or use an overview')
    return win


def store(path,pid,url,data,masks,transform,crs,scales,offsets,nodata,names,overview):
    require(masks.any(),'No valid samples in window')
    with rasterio.open(path,'w',driver='GTiff',width=data.shape[2],height=data.shape[1],count=len(data),
                       dtype=data.dtype,transform=transform,crs=crs,nodata=nodata,tiled=True,compress='deflate') as dst:
        dst.write(data)
        dst.descriptions=names
        dst.scales=scales
        dst.offsets=offsets
        dst.update_tags(product_id=pid,source_url=url,preview_only=str(overview))
    with rasterio.open(path) as dst:
        require(dst.transform==transform and dst.crs==crs and dst.scales==scales and dst.offsets==offsets
                and dst.descriptions==names and np.array_equal(dst.read_masks(),masks)
                and np.array_equal(dst.read().view('u1'),data.view('u1')),'Grid, samples or band masks changed')


def derive(src_path,dest,pid,url,centre,size,overview,cancel):
    with rasterio.open(src_path) as src:
        if overview:
            win=Window(0,0,src.width,src.height)
            factor=min(1,1536/max(src.width,src.height))
            shape=(src.count,max(1,round(src.height*factor)),max(1,round(src.width*factor)))
        else:
            win=region(src,centre,size)
            shape=(src.count,win.height,win.width)
        tx=src.window_transform(win)*rasterio.Affine.scale(win.width/shape[2],win.height/shape[1])
        data=src.read(window=win,out_shape=shape)
        check_cancel(cancel)
        masks=src.read_masks(window=win,out_shape=shape)
        store(dest,pid,url,data,masks,tx,src.crs,src.scales,src.offsets,src.nodata,src.descriptions,overview)
        return dict(window=win.flatten(),resampling='nearest' if overview else 'none')



class Ranges:
    """Exact USGS COG ranges pinned to one strong ETag and length."""
    def __init__(self,url,cancel,progress):
        self.url,self.cancel,self.progress=url,cancel,progress
        self.identity=None
        self.ranges=[]
        self.used=0
        self.start=time.monotonic()

    def get(self,url,span=None):
        check_cancel(self.cancel)
        require(time.monotonic()-self.start<240,'USGS deadline')
        headers={'Accept-Encoding':'identity'}
        limit=MIB
        if span:
            a,b=span
            limit=b-a+1
            require(0<limit<=2*MIB and len(self.ranges)<48 and self.used+limit<=32*MIB,'Reduce COLOR window')
            headers['Range']=f'bytes={a}-{b}'
            if self.identity:headers['If-Match']=self.identity[0]
        with requests.get(url,headers=headers,timeout=(8,20),stream=True,allow_redirects=False) as r:
            require(not r.headers.get('Content-Encoding'))
            if span:
                tag=r.headers.get('ETag','')
                match=re.fullmatch(f'bytes {a}-{b}/([0-9]+)',r.headers.get('Content-Range',''))
                require(r.status_code==206 and tag.startswith('"') and match and int(match[1])>b,'Range refused')
                identity=(tag,int(match[1]))
                require(self.identity in (None,identity),'COG changed')
                self.identity=identity
            else:require(r.status_code==200,'USGS metadata unavailable')
            data=r.raw.read(limit+1)
            require(len(data)==limit if span else 0<len(data)<=limit,'Unexpected response size')
            if span:
                self.used+=limit
                self.progress(self.used,None)
                self.ranges.append((a,b,hashlib.sha256(data).hexdigest()))
            return data

    def metadata(self,pid):
        endpoint=im.API+'collections/'+im.COLLECTION+'/items/'+pid
        item=json.loads(self.get(endpoint))
        label_url=self.url[:-4]+'.LBL'
        require(item['id']==pid and item['collection']==im.COLLECTION and
                item['assets']['image']['href']==self.url and item['assets']['pds_label']['href']==label_url,
                'USGS asset identity mismatch')
        return self.get(label_url).decode('ascii')

    def span(self,a,b):
        return self.get(self.url,(a,b))


def color(remote,pid,dest,centre,size,overview,cancel):
    url=color_url(pid)
    label=remote.metadata(pid)
    def field(key):
        matches=re.findall(r'^\s*'+key+r'\s*=\s*([^\r\n]+)',label,re.M)
        require(len(matches)==1,'Missing or ambiguous PDS '+key)
        return matches[0].strip()
    require(field('PRODUCT_ID')=='"'+pid+'"' and
            field('FILTER_NAME').replace(' ','')=='("NEAR-INFRARED","RED","BLUE-GREEN")')
    codes=['CORE_NULL','CORE_LOW_REPR_SATURATION','CORE_LOW_INSTR_SATURATION',
           'CORE_HIGH_INSTR_SATURATION','CORE_HIGH_REPR_SATURATION']
    require([int(field(k)) for k in codes]==[0,1,2,1022,1023])
    head=remote.span(0,524287)
    require(head[:4] in (b'II*\0',b'II+\0'))
    with rasterio.io.MemoryFile(head) as mem,mem.open(driver='GTiff') as full:
        require(full.crs and full.count==3 and full.scales==(float(field('SCALING_FACTOR')),)*3
                and full.offsets==(float(field('OFFSET')),)*3 and full.tags(ns='IMAGE_STRUCTURE').get('LAYOUT')=='COG')
        opt={}
        if overview:
            levels=[i for i,n in enumerate(full.overviews(1)) if max(full.shape)/n<=2048]
            require(levels,'No suitable stored overview')
            opt['overview_level']=levels[0]
        with mem.open(driver='GTiff',**opt) as d:
            structure=d.tags(ns='IMAGE_STRUCTURE')
            require(d.count==3 and d.block_shapes==[(512,512)]*3 and set(d.dtypes)=={'uint16'}
                    and d.nodata==0 and d.crs==full.crs and d.transform.a>0 and d.transform.e<0
                    and d.transform.b==d.transform.d==0
                    and all(flags==[rasterio.enums.MaskFlags.nodata] for flags in d.mask_flag_enums)
                    and (structure.get('PREDICTOR'),structure.get('COMPRESSION'),structure.get('INTERLEAVE'))
                    ==('2','DEFLATE','PIXEL'))
            win=Window(0,0,d.width,d.height) if overview else region(d,centre,size)
            x,y,w,h=win.flatten()
            require(w*h<=5_000_000)
            data=np.empty((h,w,3),'uint16')
            for j in range(y//512,(y+h-1)//512+1):
                for i in range(x//512,(x+w-1)//512+1):
                    check_cancel(cancel)
                    off,n=[int(d.get_tag_item(f'BLOCK_{k}_{i}_{j}','TIFF',bidx=1)) for k in ('OFFSET','SIZE')]
                    require(off>0 and 0<n<=2*MIB)
                    blob=head[off:off+n] if off+n<=len(head) else remote.span(off,off+n-1)
                    decoder=zlib.decompressobj()
                    raw=decoder.decompress(blob,512*512*6+1)
                    require(decoder.eof and not decoder.unused_data and len(raw)==512*512*6)
                    tile=np.frombuffer(raw,'<u2').reshape(512,512,3).cumsum(axis=1,dtype='uint16')
                    u,v=i*512-x,j*512-y
                    a,b,c,e=max(0,u),max(0,v),min(w,u+512),min(h,v+512)
                    data[b:e,a:c]=tile[b-v:e-v,a-u:c-u]
            data=np.ascontiguousarray(data.transpose(2,0,1))
            store(dest,pid,url,data,(data!=0).astype('uint8')*255,d.window_transform(win),
                  d.crs,full.scales,full.offsets,0,BANDS,overview)
            return dict(window=win.flatten(),level=opt,label=label,remote=remote.identity,
                        ranges=remote.ranges,original_shape=full.shape,original_transform=list(full.transform),
                        wavelengths_nm=[float(x) for x in re.findall(r'[0-9.]+',field('CENTER_FILTER_WAVELENGTH'))])



class Library:
    def __init__(self,db):
        self.db=db
        self.folder=db.root/'optical'

    def records(self):
        with closing(self.db.connect()) as conn:
            return {k:json.loads(s) for k,s in conn.execute('SELECT uid,metadata FROM optical_v1')}

    def path(self,d):
        require(re.fullmatch('opt:[a-f0-9]{64}',d['uid']))
        if not d['managed']:
            path=Path(d['file'])
            require(path.is_absolute() and not path.is_relative_to(self.folder))
            return path
        folder=self.folder/d['uid'][4:]
        name='source.cub' if d['kind']=='Source' else 'image.tif'
        path=folder/name
        safe(path,folder)
        return path

    def files(self,d):
        path=self.path(d)
        for name,meta in d['checks'].items():
            require(name==path.name or (d['managed'] and d['kind']=='Source' and name=='cubes.tar'))
            file=path.with_name(name)
            safe(file,path.parent)
            revision=stamp(file)
            if revision!=meta['stamp']:
                require(revision[0]==meta['stamp'][0] and digest(file)==meta['sha256'] and stamp(file)==revision,
                        'File changed since verification, recheck original')
            yield file
        require(path.name in d['checks'])
        for suffix in ('.aux.xml','.msk','.ovr'):
            require(not Path(str(path)+suffix).exists(),'Unexpected raster sidecar')

    def inventory(self):
        found,errors={},[]
        for d in self.records().values():
            if d.get('removed'):continue
            try:
                list(self.files(d))
                found[self.path(d)]=d
            except Exception as e:errors.append(d['pid']+' · '+str(e))
        return found,errors

    def plan(self,r):
        records=self.records()
        d=records[r.uid]
        require(not d.get('removed') and self.path(d)==r.path and d['pid']==r.identifier)
        files=list(self.files(d))
        return dict(path=str(r.path),product=r.identifier,kind=r.kind,
                    bytes=sum(p.stat().st_size for p in files),
                    sites=sorted(cid for cid,_ in self.db.associations({r.path:r})),
                    retained_derivatives=[v['uid'] for v in records.values() if v['source']==r.uid
                                          and v['uid']!=r.uid and not v.get('removed')],
                    files=list(map(str,files)) if d['managed'] else [],stamps=list(map(stamp,files)))

    def remove(self,r,confirmed):
        require(self.plan(r)==confirmed,'Changed removal plan')
        d=self.records()[r.uid]
        with closing(self.db.connect()) as conn,conn:
            d['removed']=True
            conn.execute('UPDATE optical_v1 SET metadata=? WHERE uid=?',(json.dumps(d),r.uid))
            for cid in confirmed['sites']:
                conn.execute('DELETE FROM assets_v2 WHERE target=? AND path=?',(cid,r.uid))
                self.db._event(conn,cid,'deleted' if d['managed'] else 'reference removed',
                               dict(path=r.uid,product=r.identifier))
            for name in confirmed['files']:Path(name).unlink()
            if d['managed'] and not any(r.path.parent.iterdir()):r.path.parent.rmdir()

    def manifest(self,cid,stack):
        from dataclasses import asdict
        records=self.records()
        with closing(self.db.connect()) as conn:
            keys={k for k, in conn.execute('SELECT path FROM assets_v2 WHERE target=?',(cid,)) if k in records}
        refs=keys|{records[k]['source'] for k in keys}
        return [dict(records[k],associated=k in keys,display=asdict(stack.settings[k]) if k in stack.settings else None)
                for k in sorted(refs) if k in records]

    def acquire(self,cid,row,kind,centre=None,size=None,*,external=None,approved=None,
                cancel=None,progress=None,offline=False):
        check_cancel(cancel)
        pid=row['product_id'].upper()
        cass=bool(row.get('bern'))
        url=cube_url(row) if cass else color_url(pid)
        require(kind in ('Source','Native crop','Overview') and (cass or kind!='Source'))
        require(not external or kind==('Source' if cass else 'Native crop'))
        if kind!='Native crop' or external:centre=size=None
        else:
            require(centre and -180<=centre[0]<=360 and -90<=centre[1]<=90 and 0<size<=30000)
            centre=(im.wrap_lon(centre[0]),centre[1])
        recipe=dict(product=pid,kind=kind,centre=list(centre) if centre else None,metres=size,
                    input='ARP001' if external and not cass else url,version=1)
        records=self.records()
        def link(conn,d,hit):
            path=self.path(d)
            r=Resource(path,d['instrument'],pid,kind,'',d['spacing'],tuple(d['dimensions']),uid=d['uid'])
            self.db.link_resource(conn,cid,r,'retrieve',recipe=recipe,reused=hit,sha256=d['sha256'])
            return path,hit
        for d in records.values():
            if not d.get('removed') and d['recipe']==recipe:
                if external and not d['managed'] and not self.path(d).exists():
                    # Re-register a moved, independently fingerprinted research original.
                    require(d['sha256']==FIXTURES.get(pid))
                    continue
                list(self.files(d))
                if external:require(digest(external,cancel)==d['sha256'],'Different scientific source')
                if cass and kind=='Source':
                    require(d['bern']['Image_time']==row['bern']['Image_time'] and
                            set(d['bands'])==set(row['bern']['Filters'].split('-')),'Bern metadata conflict')
                check_cancel(cancel)
                with closing(self.db.connect()) as conn,conn:return link(conn,d,True)
        self.folder.mkdir(exist_ok=True)
        require(self.folder.resolve()==self.folder.absolute())
        with tempfile.TemporaryDirectory(dir=self.folder) as temp:
            stage=Path(temp)/'bundle'
            stage.mkdir()
            path=external or stage/('source.cub' if kind=='Source' else 'image.tif')
            source=None
            package=None
            if external:
                safe(path,path.parent)
                require(not path.is_relative_to(self.folder) and pid in FIXTURES)
                before=stamp(path)
                require(digest(path,cancel)==FIXTURES[pid],'Unverified ARP file')
                require(not any(Path(str(path)+suffix).exists() for suffix in ('.aux.xml','.msk','.ovr')),
                        'Unexpected raster sidecar')
            if kind=='Source':
                if not external:
                    if not approved:raise SourceNeeded('Explicit approval required')
                    require(not offline,'Offline')
                    verify_inventory(self.db.root,row)
                    package=stage/'cubes.tar'
                    download(row,approved,package,cancel,progress)
                    extract(package,pid,path,cancel,approved['expanded'])
                extra=validate_cube(path,row,cancel)
                if package and pid in PACKAGES:
                    require(digest(package,cancel)==PACKAGES[pid],'Retained Bern package revision differs')
                if external:extra.update(companions=companions(path,pid,cancel))
                extra.update(approval=approved,inventory=row['inventory'],bern=row['bern'])
            elif cass:
                sources=[v for v in records.values() if v['pid']==pid and v['kind']=='Source' and not v.get('removed')]
                if not sources:raise SourceNeeded('Register one verified source first')
                require(len(sources)==1,'Ambiguous source')
                source=sources[0]
                list(self.files(source))
                extra=derive(self.path(source),path,pid,url,centre,size,kind=='Overview',cancel)
                list(self.files(source))
                extra.update(source_sha256=source['sha256'],wavelengths_nm=source['wavelengths_nm'],inventory=source['inventory'],units=source['units'])
            elif external:
                with rasterio.open(path) as src:
                    require(src.tags()['product']==pid and src.tags()['source']==url and src.descriptions==BANDS)
                    win=list(map(int,re.findall(r'\d+',src.tags()['window'])))
                    require(len(win)==4 and win[2:]==[src.width,src.height])
                    extra=dict(window=win,wavelengths_nm=[900,700,500],validation='ARP001 SHA-256')
            else:
                require(not offline,'Offline and no matching stored window')
                extra=color(Ranges(url,cancel,progress),pid,path,centre,size,kind=='Overview',cancel)
            with rasterio.open(path) as src:
                extra.update(crs=src.crs.to_wkt(),transform=list(src.transform),dimensions=[src.width,src.height],
                             spacing=max(src.res),bands=src.descriptions,scales=src.scales,offsets=src.offsets,
                             dtype=src.dtypes[0],nodata=src.nodata)
            if not cass:extra.update(units='Stored USGS DN · enhanced false colour',ode_id=row.get('ode_id'))
            sha=digest(path,cancel) if not external else FIXTURES[pid]
            if external:require(stamp(path)==before)
            uid='opt:'+hashlib.sha256(json.dumps([recipe,sha],sort_keys=True).encode()).hexdigest()
            d=dict(uid=uid,sha256=sha,managed=not external,file=str(path) if external else path.name,
                   pid=pid,instrument='CaSSIS' if cass else 'HiRISE',kind=kind,recipe=recipe,
                   url=url,source=source['uid'] if source else uid,**extra)
            checks={path.name:dict(sha256=sha,stamp=stamp(path))}
            if package:checks[package.name]=dict(sha256=digest(package,cancel),stamp=stamp(package))
            d['checks']=checks
            if external:list(self.files(d))
            check_cancel(cancel)
            final=self.path(d)
            published=False
            try:
                if not external:
                    require(not final.parent.exists(),'Resource destination occupied')
                    stage.rename(final.parent)
                    published=True
                list(self.files(d))
                with closing(self.db.connect()) as conn,conn:
                    conn.execute('INSERT OR REPLACE INTO optical_v1 VALUES (?,?)',(uid,json.dumps(d)))
                    check_cancel(cancel)
                    return link(conn,d,False)
            except BaseException:
                if published:final.parent.rename(stage)
                raise
