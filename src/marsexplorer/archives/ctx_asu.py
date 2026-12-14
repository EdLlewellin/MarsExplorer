"""Mars Cave Explorer v4.7b.1: individual-observation retrieval pilot.
No changes to the main explorer. Default remote CTX reads are bounded HTTP range reads.
Explicit --size-check or --full-download supports non-range servers.
CaSSIS: local derived PDS4 XML+data or explicitly supplied remote PDS4 label.
Requires rasterio >=1.4, pyproj, numpy, Pillow. See --help / --self-test.
"""
from __future__ import annotations
from marsexplorer import paths
import argparse, csv, io, json, math, re, sys, time, tempfile, threading, os, hashlib
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urljoin
from urllib.request import Request, urlopen
from html.parser import HTMLParser

ROOT=paths.workspace()
PILOT={
 'F22_044419_1771_XN_02S124W':'mrox_2482',
 'U07_073537_1769_XN_03S124W':'mrox_4210',
 'N06_064568_1770_XN_03S124W':'mrox_3641',
}
USER_AGENT='MarsCaveExplorer/4.7b.1 research pilot'
MIB=1024**2

class RangeSource:
    """Bounded, shared, fixed-block cache; no unbounded download fallback."""
    def __init__(self,url,budget=96*MIB,timeout=25,block=256*1024,cache=32*MIB):
        self.url=url; self.budget=budget; self.timeout=timeout; self.block=block
        self.maxblocks=max(1,cache//block); self.blocks=OrderedDict(); self.bytes=0; self.requests=0
        self.length=None; self.etag=None; self.last_modified=None; self.final_url=None
        self.started=time.monotonic(); self.deadline=self.started+max(120,timeout*6)
        self._get(0,0)
    def _get(self,start,end):
        n=end-start+1
        if self.bytes+n>self.budget: raise OSError(f'HTTP transfer budget ({self.budget/MIB:g} MiB) exceeded; no full-file fallback')
        if time.monotonic()>self.deadline: raise OSError('Remote source time budget exceeded')
        headers={'User-Agent':USER_AGENT,'Range':f'bytes={start}-{end}','Accept-Encoding':'identity'}
        if self.etag and not self.etag.startswith('W/'): headers['If-Range']=self.etag
        elif self.last_modified: headers['If-Range']=self.last_modified
        self.requests+=1
        with urlopen(Request(self.url,headers=headers),timeout=self.timeout) as r:
            cr=r.headers.get('Content-Range',''); m=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',cr.strip(),re.I)
            if r.status!=206 or not m: raise OSError(f'Server did not honour byte range: HTTP {r.status}, Content-Range={cr!r}; full download refused')
            a,b,total=map(int,m.groups())
            if (a,b)!=(start,end) or total<=end or (self.length is not None and total!=self.length): raise OSError(f'Unexpected Content-Range {cr}')
            if r.headers.get('Content-Encoding','identity').lower()!='identity': raise OSError('Unexpected content encoding')
            etag=r.headers.get('ETag'); lm=r.headers.get('Last-Modified')
            if self.etag and etag and etag!=self.etag: raise OSError('Source ETag changed')
            if self.last_modified and lm and lm!=self.last_modified: raise OSError('Source modified during read')
            # Read at most the requested bytes (+ one for validation).
            data=r.read(n+1); self.bytes+=len(data)
            if len(data)!=n: raise OSError(f'Incorrect range length {len(data)} vs {n}')
            self.length=total; self.etag=etag or self.etag; self.last_modified=lm or self.last_modified; self.final_url=r.geturl()
            return data
    def read_at(self,pos,n):
        n=min(n,max(0,self.length-pos)); parts=[]
        while n:
            k=pos//self.block; start=k*self.block; offset=pos-start
            if k not in self.blocks:
                self.blocks[k]=self._get(start,min(self.length,start+self.block)-1)
                while len(self.blocks)>self.maxblocks: self.blocks.popitem(last=False)
            self.blocks.move_to_end(k); b=self.blocks[k]; count=min(n,len(b)-offset)
            if count<=0: raise OSError('Short block')
            parts.append(b[offset:offset+count]); pos+=count; n-=count
        return b''.join(parts)
    def opener(self,path,mode='rb',**kwargs):
        if str(path).replace('\\','/').split('/')[-1]!='observation.tif': raise FileNotFoundError(path)
        return RangeFile(self)
    def metrics(self):
        return dict(http_bytes=self.bytes,http_requests=self.requests,remote_file_bytes=self.length,etag=self.etag,last_modified=self.last_modified,final_url=self.final_url,seconds=round(time.monotonic()-self.started,3))

class RangeFile(io.RawIOBase):
    def __init__(self,source): super().__init__(); self.source=source; self.pos=0
    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos
    def seek(self,offset,whence=0):
        new=offset+(0 if whence==0 else self.pos if whence==1 else self.source.length if whence==2 else 0)
        if whence not in (0,1,2) or new<0: raise ValueError('Invalid seek')
        self.pos=new; return new
    def read(self,size=-1):
        n=max(0,self.source.length-self.pos) if size is None or size<0 else size
        # Guard large single allocations even if much of the data is cached.
        if min(n,max(0,self.source.length-self.pos))>self.source.budget: raise OSError('Unbounded read refused')
        data=self.source.read_at(self.pos,n); self.pos+=len(data); return data
    def readinto(self,b):
        data=self.read(len(b)); b[:len(data)]=data; return len(data)

class Links(HTMLParser):
    def __init__(self): super().__init__(); self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            href=dict(attrs).get('href');
            if href: self.links.append(href)

def asu_page(pid): return 'https://viewer.mars.asu.edu/viewer/ctx/'+pid

def asu_url(pid,volume):
    if not re.fullmatch(r'[A-Z0-9_]+',pid) or not re.fullmatch(r'mrox_\d+',volume.lower()): raise ValueError('Invalid CTX product ID or volume')
    name=pid+'.tiff'
    return 'https://image.mars.asu.edu/stream/'+name+'?'+urlencode({'image':f'/mars/images/ctx/{volume.lower()}/prj_full/{name}'})

def resolve_page(pid,timeout):
    page=asu_page(pid)
    with urlopen(Request(page,headers={'User-Agent':USER_AGENT}),timeout=timeout) as r: data=r.read(4*MIB+1)
    if len(data)>4*MIB: raise ValueError('Page too large')
    parser=Links(); parser.feed(data.decode('utf-8',errors='replace'))
    for href in parser.links:
        u=urljoin(page,href); p=urlsplit(u)
        if p.hostname=='image.mars.asu.edu' and pid.lower() in u.lower() and 'prj_full' in u.lower() and '.tiff' in u.lower(): return u.replace('http://','https://',1)
    raise ValueError('Full-resolution projected TIFF link not found; use --volume or --local')

def catalogue_point(path,pid):
    with path.open(encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            if r['candidate_id'].upper()==pid.upper(): return float(r['latitude_north']),float(r['longitude_east'])%360
    raise ValueError('Unknown candidate: '+pid)

def source_coordinates(crs,lat,lon):
    from pyproj import CRS, Transformer
    c=CRS.from_user_input(crs); g=c.geodetic_crs
    if not c.is_projected or not g: raise ValueError('Source needs an explicit projected Mars CRS (not an unprojected browse image)')
    a,b=g.ellipsoid.semi_major_metre,g.ellipsoid.semi_minor_metre
    if not 3.3e6<a<3.5e6 or not 3.3e6<b<3.5e6: raise ValueError('Source ellipsoid is not recognisably Mars')
    if any(abs(ax.unit_conversion_factor-1)>1e-9 for ax in c.axis_info[:2]): raise ValueError('Projected CRS must use metres')
    # Standard geographic CRS on an ellipsoid uses planetographic latitude.
    # On a spherical projected Mars product this is identical to planetocentric.
    lat_g=math.degrees(math.atan2(a*a*math.sin(math.radians(lat)),b*b*math.cos(math.radians(lat))))
    tx=Transformer.from_crs(g,c,always_xy=True)
    return tx,lat_g, (lon+180)%360-180, ('spherical' if abs(a-b)<1 else 'centric to graphic on CRS ellipsoid; verify product label')

def window_for(src,lat,lon,size):
    from rasterio.windows import Window
    tx,lat_g,lon_s,method=source_coordinates(src.crs,lat,lon)
    x,y=tx.transform(lon_s,lat_g)
    if not all(map(math.isfinite,(x,y))): raise ValueError('Projection failed')
    col,row=~src.transform*(x,y)
    dx=math.hypot(src.transform.a,src.transform.d);dy=math.hypot(src.transform.b,src.transform.e)
    if not min(dx,dy)>0: raise ValueError('Invalid affine transform')
    # Projected metres, not exact ground distances. No interpolation.
    l=max(0,math.floor(col-size/(2*dx)));r=min(src.width,math.ceil(col+size/(2*dx)))
    t=max(0,math.floor(row-size/(2*dy)));b=min(src.height,math.ceil(row+size/(2*dy)))
    if r<=l or b<=t: raise ValueError(f'No crop overlap; source point col={col:.1f}, row={row:.1f}')
    return Window(l,t,r-l,b-t),col,row,dx,dy,method

def crop(src,lat,lon,size,band,out,ident,source,probe=False):
    import numpy as np
    import rasterio
    from PIL import Image,ImageDraw
    if src.crs is None or src.transform.is_identity: raise ValueError('Missing embedded georeferencing; do not infer it from footprint')
    if not 1<=band<=src.count: raise ValueError('Invalid band')
    win,col,row,dx,dy,method=window_for(src,lat,lon,size)
    if win.width*win.height>25_000_000: raise ValueError('Crop exceeds 25 million pixels; reduce --size')
    data=src.read(band,window=win,masked=True); mask=np.ma.getmaskarray(data)|~np.isfinite(data.data)
    data=np.ma.array(data.data,mask=mask)
    if not data.count(): raise ValueError('No valid image pixels in requested crop')
    c=col-win.col_off; r=row-win.row_off
    valid=bool(0<=c<data.shape[1] and 0<=r<data.shape[0] and not mask[int(r),int(c)])
    lo,hi=map(float,np.percentile(data.compressed(),[1,99])); hi=max(hi,lo+1e-9)
    gray=np.clip((data.astype('float32').filled(lo)-lo)*255/(hi-lo),0,255).astype('uint8');gray[mask]=0
    info=dict(product_id=ident,source=source,driver=src.driver,source_width=src.width,source_height=src.height,source_bands=src.count,source_dtype=src.dtypes[band-1],source_block_shapes=[list(x) for x in src.block_shapes],source_overviews=src.overviews(band),source_crs=src.crs.to_wkt(),source_transform=list(src.transform),latitude_method=method,lat=lat,lon_e=lon%360,requested_size_map_m=size,band=band,pixel_x_map_m=dx,pixel_y_map_m=dy,width=data.shape[1],height=data.shape[0],crop_window=list(win.flatten()),target_column_corner=c,target_row_corner=r,target_pixel_valid=valid,valid_fraction=float(data.count()/data.size),stretch_min=lo,stretch_max=hi,source_scale=src.scales[band-1],source_offset=src.offsets[band-1])
    if probe:return info
    out.mkdir(parents=True,exist_ok=True)
    tif=out/(ident+'.tif'); png=out/(ident+'.png'); marked=out/(ident+'_marked.png')
    profile=dict(driver='GTiff',width=data.shape[1],height=data.shape[0],count=1,dtype=data.dtype,transform=src.window_transform(win),crs=src.crs,nodata=src.nodatavals[band-1],compress='deflate')
    with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True):
        with rasterio.open(tif,'w',**profile) as dst:
            dst.write(data.filled(src.nodatavals[band-1] if src.nodatavals[band-1] is not None else 0),1);dst.write_mask((~mask).astype('uint8')*255)
            dst.scales=(src.scales[band-1],);dst.offsets=(src.offsets[band-1],);dst.update_tags(product_id=ident,source_url=source,source_band=str(band),source_pixel_x_m=str(dx),source_pixel_y_m=str(dy),latitude_method=method)
    Image.fromarray(gray).save(png); im=Image.fromarray(gray).convert('RGB');d=ImageDraw.Draw(im)
    if 0<=c<im.width and 0<=r<im.height:
        # Affine gives pixel-corner coordinates; draw on pixel centres.
        c-=.5;r-=.5; arm=max(8,min(30,im.width//25)); gap=3
        for q in [(c-arm,r,c-gap,r),(c+gap,r,c+arm,r),(c,r-arm,c,r-gap),(c,r+gap,c,r+arm)]:d.line(q,fill='yellow',width=2)
    d.text((6,5),ident,fill='white',stroke_width=1,stroke_fill='black');im.save(marked)
    info.update(tif=str(tif),png=str(png),marked_png=str(marked));return info

def inspect_source(ident,source,lat,lon,args,out,source_label=None):
    import rasterio
    start=time.monotonic();remote=None
    try:
        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR' if source.startswith('https://') else 'FALSE'):
            if source.startswith(('https://','http://')):
                if not source.startswith('https://'):raise ValueError('Remote URLs must use HTTPS')
                if tuple(map(int,rasterio.__version__.split('.')[:2]))<(1,4): raise ValueError('Remote reads require Rasterio >=1.4')
                remote=RangeSource(source,int(args.budget_mib*MIB),args.timeout)
                cm=rasterio.open('observation.tif',opener=remote.opener)
            else: cm=rasterio.open(source)
            with cm as src:
                info=crop(src,lat,lon,min(args.size,400) if args.probe else args.size,args.band,out,ident,source_label or source,args.probe)
        info.update(status='OK',elapsed_seconds=round(time.monotonic()-start,3))
    except Exception as e: info=dict(product_id=ident,source=source,status='ERROR',error=f'{type(e).__name__}: {e}',elapsed_seconds=round(time.monotonic()-start,3))
    if remote:info.update(remote.metrics())
    return info


def default_source_dir():
    return paths.source_dir()

def open_full_response(url,timeout):
    if urlsplit(url).scheme!='https': raise ValueError('HTTPS required for full source retrieval')
    r=urlopen(Request(url,headers={'User-Agent':USER_AGENT,'Accept-Encoding':'identity'}),timeout=timeout)
    try:
        if urlsplit(r.geturl()).scheme!='https' or r.status!=200: raise OSError('Unexpected full-file response')
        if r.headers.get('Content-Encoding','identity').lower()!='identity': raise OSError('Unexpected content encoding')
        if 'html' in r.headers.get('Content-Type','').lower(): raise OSError('Server returned HTML, not a TIFF')
        value=r.headers.get('Content-Length'); length=int(value) if value is not None else None
        if length is not None and length<=0: raise OSError('Invalid Content-Length')
        return r,length
    except Exception:
        r.close(); raise

def source_size(ident,url,args):
    # GET headers only: do not depend on HEAD being implemented consistently.
    try:
        r,length=open_full_response(url,args.timeout)
        with r:
            return dict(product_id=ident,source=url,status='OK',remote_file_bytes=length,
                        content_type=r.headers.get('Content-Type'),accept_ranges=r.headers.get('Accept-Ranges'),
                        final_url=r.geturl(),http_body_bytes_read=0)
    except Exception as e: return dict(product_id=ident,source=url,status='ERROR',error=f'{type(e).__name__}: {e}')

def full_source_fetch(ident,url,lat,lon,args,out):
    import rasterio
    started=time.monotonic(); used=0; length=None; cached=False; dest=None; tmp=None
    try:
        cache=args.source_dir; cache.mkdir(parents=True,exist_ok=True)
        key=hashlib.sha256(url.encode()).hexdigest()[:16]
        dest=cache/f'{ident}_{key}.tif'
        budget=int(args.full_limit_mib*MIB)
        if dest.exists():
            with rasterio.open(dest) as src:
                if src.driver!='GTiff': raise ValueError('Cached source is not a TIFF; remove it and retry')
            cached=True; length=dest.stat().st_size
        else:
            response,length=open_full_response(url,args.timeout)
            with response:
                if length is not None and length>budget: raise OSError(f'Advertised source size {length/MIB:.1f} MiB exceeds explicit {args.full_limit_mib:g} MiB limit')
                print(f'  Full source: {length/MIB:.1f} MiB' if length is not None else '  Full source: unknown length (hard transfer limit applies)',flush=True)
                with tempfile.NamedTemporaryFile(dir=cache,prefix=ident+'_',suffix='.part',delete=False) as f:
                    tmp=Path(f.name); last=0
                    while True:
                        if time.monotonic()-started>args.full_timeout: raise OSError('Full source time limit exceeded')
                        b=response.read(min(256*1024,budget-used+1))
                        if not b: break
                        used+=len(b)
                        if used>budget: raise OSError('Full source transfer limit exceeded')
                        if length is not None and used>length: raise OSError('Received more data than advertised')
                        f.write(b)
                        if used-last>=16*MIB:
                            print(f'  Downloaded {used/MIB:.1f} MiB',flush=True); last=used
                if length is not None and used!=length: raise OSError('Incomplete download')
                with tmp.open('rb') as f:
                    if f.read(4) not in (b'II\x2a\x00',b'MM\x00\x2a',b'II\x2b\x00',b'MM\x00\x2b'): raise ValueError('Response is not a TIFF')
                with rasterio.open(tmp) as src:
                    if src.driver!='GTiff' or src.width<=0 or src.height<=0: raise ValueError('Invalid TIFF')
                os.replace(tmp,dest); tmp=None
        info=inspect_source(ident,str(dest),lat,lon,args,out,source_label=url)
        info['source']=url
    except Exception as e:
        info=dict(product_id=ident,source=url,status='ERROR',error=f'{type(e).__name__}: {e}')
    finally:
        if tmp is not None: tmp.unlink(missing_ok=True)
    info.update(full_download_bytes=used,advertised_file_bytes=length,source_cache_hit=cached,
                source_cache_file=str(dest) if dest is not None and dest.exists() else None,
                elapsed_seconds=round(time.monotonic()-started,3))
    return info

def pds4_fetch(ident,url,lat,lon,args,out):
    """Explicit, bounded transfer of a derived PDS4 product. No footprint-derived georeferencing."""
    import xml.etree.ElementTree as ET
    from urllib.parse import unquote,quote
    used=0; files=[]; start=time.monotonic()
    def download(u,dest,limit):
        nonlocal used
        if urlsplit(u).scheme!='https':raise ValueError('PDS4 downloads require HTTPS')
        remaining=min(limit,int(args.budget_mib*MIB)-used)
        if remaining<=0:raise OSError('PDS4 transfer budget exhausted')
        with urlopen(Request(u,headers={'User-Agent':USER_AGENT,'Accept-Encoding':'identity'}),timeout=args.timeout) as r:
            if urlsplit(r.geturl()).scheme!='https':raise OSError('Non-HTTPS redirect')
            length=r.headers.get('Content-Length')
            if length and int(length)>remaining:raise OSError(f'PDS4 file exceeds remaining budget: {length} bytes')
            with dest.open('wb') as f:
                n=0
                while True:
                    if time.monotonic()-start>max(120,args.timeout*12):raise OSError('PDS4 transfer time budget exceeded')
                    b=r.read(min(256*1024,remaining-n+1))
                    if not b:break
                    n+=len(b);used+=len(b)
                    if n>remaining:raise OSError('PDS4 transfer budget exceeded')
                    f.write(b)
        files.append(dict(url=u,bytes=n))
        return r.geturl()
    try:
        if not urlsplit(url).path.lower().endswith('.xml'):raise ValueError('Supply the URL of a derived science XML label, not a browse image or raw framelet')
        with tempfile.TemporaryDirectory(prefix='mars_pds4_') as tmp:
            directory=Path(tmp); name=unquote(urlsplit(url).path.rsplit('/',1)[-1]);
            if not re.fullmatch(r'[A-Za-z0-9_.-]+\.xml',name,re.I):raise ValueError('Unexpected label filename')
            label=directory/name;final=download(url,label,4*MIB)
            root=ET.parse(label).getroot()
            names=[]
            for element in root.iter():
                if element.tag.split('}')[-1].startswith('File_Area_Observational'):
                    for child in element.iter():
                        if child.tag.split('}')[-1]=='file_name' and child.text:names.append(child.text.strip())
            names=list(dict.fromkeys(names))
            if not names or len(names)>8 or not any(n.lower().endswith(('.dat','.img','.tif','.tiff')) for n in names):raise ValueError('No supported observational raster file in PDS4 label')
            for n in names:
                if not re.fullmatch(r'[A-Za-z0-9_.-]+',n) or n in ('.','..') or n==name:raise ValueError('Unsafe or unexpected detached filename')
                download(urljoin(final,quote(n)),directory/n,int(args.budget_mib*MIB))
            info=inspect_source(ident,str(label),lat,lon,args,out,source_label=url)
            info['source']=url
    except Exception as e:info=dict(product_id=ident,source=url,status='ERROR',error=f'{type(e).__name__}: {e}')
    info.update(pds4_download_bytes=used,pds4_files=files,elapsed_seconds=round(time.monotonic()-start,3));return info

def self_test():
    import numpy as np, rasterio
    from rasterio.transform import from_origin
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    from types import SimpleNamespace
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp);tif=p/'test.tif'; a=np.arange(512*512,dtype=np.uint32).reshape(512,512)%65535;a=a.astype('uint16')
        crs='+proj=eqc +lat_ts=0 +lon_0=0 +R=3396190 +units=m +no_defs'
        x=3396190*math.radians(-123.8481);y=3396190*math.radians(-3.1969)
        with rasterio.open(tif,'w',driver='GTiff',width=512,height=512,count=1,dtype='uint16',crs=crs,transform=from_origin(x-1536,y+1536,6,6),tiled=True,blockxsize=128,blockysize=128) as dst:dst.write(a,1)
        args=SimpleNamespace(size=600,band=1,probe=False,budget_mib=8,timeout=5)
        d=inspect_source('local',str(tif),-3.1969,236.1519,args,p/'local');assert d['status']=='OK',d
        with rasterio.open(d['tif']) as src: np.testing.assert_array_equal(src.read(1),a[int(d['crop_window'][1]):int(d['crop_window'][1]+d['height']),int(d['crop_window'][0]):int(d['crop_window'][0]+d['width'])])
        raw=tif.read_bytes()
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_GET(self):
                m=re.fullmatch(r'bytes=(\d+)-(\d+)',self.headers.get('Range',''))
                if not m or self.path=='/ignore':self.send_response(200);self.end_headers();return
                l,r=map(int,m.groups()); self.send_response(206);self.send_header('Content-Range',f'bytes {l}-{r}/{len(raw)}');self.send_header('Content-Length',str(r-l+1));self.end_headers();self.wfile.write(raw[l:r+1])
        srv=ThreadingHTTPServer(('127.0.0.1',0),Handler); th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
        try:
            url=f'http://127.0.0.1:{srv.server_port}/raster'
            rr=RangeSource(url,8*MIB,5,block=16384)
            with rasterio.open('observation.tif',opener=rr.opener) as src:
                remote=crop(src,-3.1969,236.1519,600,1,p/'remote','remote',url)
            with rasterio.open(remote['tif']) as r, rasterio.open(d['tif']) as l:np.testing.assert_array_equal(r.read(1),l.read(1));assert r.transform==l.transform
            try:RangeSource(url.replace('/raster','/ignore'),8*MIB,5);raise AssertionError('Ignored range accepted')
            except OSError:pass
            try:RangeSource(url,1,5).read_at(0,2);raise AssertionError('Budget exceeded')
            except OSError:pass
            print('PASS local and remote synthetic crop, georeferencing, range refusal, byte budget; remote bytes',rr.bytes,'of',len(raw))
        finally:srv.shutdown();srv.server_close()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('candidate',nargs='?',default='CC0796');p.add_argument('--catalogue',type=Path,default=paths.CATALOGUE);p.add_argument('--lat',type=float);p.add_argument('--lon',type=float)
    p.add_argument('--observation',action='append',help='Full CTX product ID; repeat for multiple');p.add_argument('--volume',help='ASU mrox volume, one --observation only');p.add_argument('--local',action='append',default=[],metavar='ID=PATH',help='Local projected TIFF / CaSSIS derived PDS4 XML with its data file');p.add_argument('--url',action='append',default=[],metavar='ID=HTTPS_URL',help='Explicit projected TIFF URL');p.add_argument('--pds4',action='append',default=[],metavar='ID=HTTPS_XML_URL',help='Explicit bounded transfer of derived PDS4 label and detached data (experimental CaSSIS route)');p.add_argument('--size',type=float,default=3000,help='Crop width in projected metres');p.add_argument('--band',type=int,default=1);p.add_argument('--budget-mib',type=float,default=96,help='Per-source HTTP range byte budget');p.add_argument('--timeout',type=float,default=25);p.add_argument('--probe',action='store_true',help='Read metadata and a small native crop without writing images');p.add_argument('--self-test',action='store_true');p.add_argument('--output',type=Path,default=ROOT/'individual_observations_v4_7b_1')
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--size-check',action='store_true',help='Read full-file GET headers only, no image body or crop')
    mode.add_argument('--full-download',action='store_true',help='Explicitly permit whole TIFF download to local source storage')
    p.add_argument('--source-dir',type=Path,default=default_source_dir(),help='Persistent full-source directory, outside OneDrive by default; manual deletion')
    p.add_argument('--full-limit-mib',type=float,default=512,help='Hard per-source full-download limit (MiB), independent of range budget')
    p.add_argument('--full-timeout',type=float,default=600,help='Full-source transfer time limit in seconds (plus at most one blocking read timeout)')
    a=p.parse_args()
    if not all(math.isfinite(v) and v>0 for v in (a.full_limit_mib,a.full_timeout)):p.error('Full-download limits must be positive finite values')
    if a.size_check and (a.probe or a.local or a.pds4):p.error('--size-check applies to remote TIFF sources only; do not combine with --probe, --local or --pds4')
    if a.self_test:self_test();return
    if (a.lat is None)!=(a.lon is None):p.error('Supply both --lat and --lon')
    if not all(math.isfinite(v) and v>0 for v in (a.size,a.budget_mib,a.timeout)):p.error('Size, budget and timeout must be positive finite values')
    lat,lon=catalogue_point(a.catalogue,a.candidate) if a.lat is None else (a.lat,a.lon)
    if not (-90<=lat<=90 and -180<=lon<=360):p.error('Latitude -90..90, longitude -180..360 E')
    target=a.candidate if a.lat is None else f'loc_{lat:.6f}_{lon%360:.6f}'
    if not re.fullmatch(r'[A-Za-z0-9_.-]+',target):p.error('Invalid target ID')
    from datetime import datetime,timezone
    out=a.output/target/datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f');out.mkdir(parents=True)
    sources=[]; results=[]
    if a.volume and len(a.observation or [])!=1:p.error('--volume requires one --observation')
    ids=a.observation if a.observation else ([] if a.local or a.url or a.pds4 else list(PILOT))
    for ident in ids:
        try:
            volume=a.volume or PILOT.get(ident); source=asu_url(ident,volume) if volume else resolve_page(ident,a.timeout)
            sources.append((ident,source))
        except Exception as e:results.append(dict(product_id=ident,status='ERROR',error=f'{type(e).__name__}: {e}'))
    for entry in a.local+a.url:
        if '=' not in entry:p.error('Use ID=PATH or ID=HTTPS_URL')
        ident,source=entry.split('=',1);sources.append((ident,source))
    if len(set(i for i,s in sources))!=len(sources):p.error('Duplicate source IDs')
    pds_ids=set()
    for entry in a.pds4:
        if '=' not in entry:p.error('Use ID=HTTPS_XML_URL')
        ident,source=entry.split('=',1)
        if any(i==ident for i,_ in sources):p.error('Duplicate source ID')
        pds_ids.add(ident);sources.append((ident,source))
    for ident,source in sources:
        if not re.fullmatch(r'[A-Za-z0-9_-]+',ident):p.error('Invalid product ID')
        print(f'\n{ident}: {source}',flush=True)
        if a.size_check:
            result=source_size(ident,source,a);results.append(result)
            if result['status']=='OK':
                n=result['remote_file_bytes'];print(f'  Advertised source size: {n/MIB:.1f} MiB' if n is not None else '  Advertised source size: unknown',flush=True)
                print(f"  Content-Type={result['content_type']}; Accept-Ranges={result['accept_ranges']}")
            else:print('  ERROR',result['error'])
            continue
        if ident in pds_ids:result=pds4_fetch(ident,source,lat,lon,a,out)
        elif a.full_download and source.startswith('https://'):result=full_source_fetch(ident,source,lat,lon,a,out)
        else:result=inspect_source(ident,source,lat,lon,a,out)
        results.append(result)
        if result['status']=='OK': print(f"  OK {result['width']} x {result['height']}; {result['pixel_x_map_m']:.3f} x {result['pixel_y_map_m']:.3f} map m/px; target valid={result['target_pixel_valid']}; valid fraction={result['valid_fraction']:.3f}")
        else:print('  ERROR',result['error'])
        if 'http_bytes' in result:print(f"  HTTP: {result['http_bytes']/MIB:.2f} MiB / {result['remote_file_bytes']/MIB:.2f} MiB full source, {result['http_requests']} requests; {result['elapsed_seconds']} s")
        if 'full_download_bytes' in result:print(f"  Full transfer: {result['full_download_bytes']/MIB:.2f} MiB; cache hit={result['source_cache_hit']}; source={result['source_cache_file']}")
        if 'pds4_download_bytes' in result:print(f"  PDS4 transfer: {result['pds4_download_bytes']/MIB:.2f} MiB")
    (out/'diagnostics.json').write_text(json.dumps(dict(target=target,latitude=lat,longitude_e=lon%360,probe=a.probe,size_check=a.size_check,full_download=a.full_download,results=results),indent=2,default=str),encoding='utf-8')
    print('\nResults:',out,flush=True)
    if any(r['status']!='OK' for r in results):sys.exit(1)

if __name__=='__main__':main()
