"""Fail-closed adapter for the observed ASU prj_full grid and native PNG service."""
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
from http.client import IncompleteRead
import io
import json
import math
import struct
import time
import zlib
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener

import numpy as np
from PIL import Image
from rasterio.crs import CRS
from rasterio.transform import Affine

from . import ctx_asu

MIB = 1 << 20
CAP = MIB
START = 65536
TILE = 1024
RADIUS = 3396190
GRID = CRS.from_string('+proj=eqc +lon_0=180 +R=3396190 +units=m +type=crs')
ENDPOINT = 'https://image.mars.asu.edu/subset'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def key(data):
    return sha(json.dumps(data, sort_keys=True, allow_nan=False).encode())


class More(ValueError):
    """More of the same bounded stream is required."""


def geometry(buf, length):
    """Validate the primary IFD, including its tile index. Never decode unseen IFDs."""
    def need(end):
        require(0 < end <= min(length, CAP), 'Invalid TIFF offset or metadata exceeds 1 MiB')
        if end > len(buf):
            raise More('Incomplete TIFF metadata')

    need(8)
    order = {b'II':'<', b'MM':'>'}.get(bytes(buf[:2]))
    require(order, 'Invalid TIFF byte order')
    def read(fmt, off):
        need(off + struct.calcsize(order + fmt))
        return struct.unpack_from(order + fmt, buf, off)
    magic, first = read('HI', 2)
    require(magic == 42 and first == 8, 'Expected classic ASU TIFF with primary IFD at 8')
    n, = read('H', first)
    require(1 <= n <= 32, 'Invalid IFD count')
    end = first+2+12*n+4
    need(end)
    following, = read('I', end-4)
    require(following == 0 or end <= following <= length-6, 'Invalid next IFD')
    # Allow only observed, unsigned 8-bit tiled Deflate sources.
    fixed = {258:8,259:8,262:1,274:1,277:1,284:1,317:1,322:256,323:256,339:1}
    layout = {tag:(3,1) for tag in fixed}
    layout.update({256:(3,1),257:(3,1),324:(4,None),325:(4,None),
                   33550:(12,3),33922:(12,6),34735:(3,88),34736:(12,8),
                   34737:(2,105),42113:(2,25)})
    tags, spans = {}, []
    for i in range(n):
        entry = first+2+12*i
        tag, kind, count, offset = read('HHII', entry)
        require(tag not in tags and tag in layout, f'Duplicate or unsupported TIFF tag {tag}')
        typ, size = layout[tag]
        require(typ == kind and 0 < count <= CAP//4 and (size is None or count == size),
                f'Invalid TIFF type/count for {tag}')
        fmt = {2:'s',3:'H',4:'I',12:'d'}[kind]
        fmt = str(count)+fmt
        width = struct.calcsize(order+fmt)
        if width <= 4:
            offset = entry+8
        else:
            require(offset >= end and offset%2 == 0, 'Invalid tag offset')
            spans.append((offset,offset+width))
        tags[tag] = read(fmt,offset)
    require(set(layout)-set(tags) <= {274,42113}, 'Missing required TIFF tags')
    for tag, value in fixed.items():
        require(tags.get(tag,(1,)) == (value,), f'Unsupported TIFF value for {tag}')
    w,h = tags[256][0],tags[257][0]
    require(w and h and len(tags[324]) == len(tags[325]) == ((w+255)//256)*((h+255)//256),
            'Incorrect tile index')
    # Tile bytes are not fetched. Validate their ranges against the advertised file.
    for start, size in zip(tags[324],tags[325]):
        require(start >= end and 0 < size <= MIB and start+size <= length, 'Invalid tile extent')
        spans.append((start,start+size))
    spans.sort()
    require(all(a[1] <= b[0] for a,b in zip(spans,spans[1:])), 'Overlapping TIFF fields')
    require(not following or all(not a <= following < b for a,b in spans), 'Overlapping next IFD')
    if following and following < len(buf):
        raise ValueError('Unexpected additional directory in prefix')
    keys = tags[34735]
    require(keys[:4] == (1,1,0,20) and keys[-4:] == (0,0,0,0), 'Unsupported GeoKeyDirectory')
    direct = {1024:1,1025:1,2048:32767,2050:32767,2054:9102,2056:32767,
              3072:32767,3074:32767,3075:17,3076:9001}
    expected = {k:(0,1,v) for k,v in direct.items()}
    expected.update({1026:(34737,23,0),2049:(34737,81,23)})
    for i,k in enumerate((3089,3088,3078,3082,3083,2057,2058,2061)):
        expected[k]=(34736,1,i)
    require({keys[i]:keys[i+1:i+4] for i in range(4,84,4)} == expected and
            tags[34736] == (0,180,0,0,0,RADIUS,RADIUS,0) and
            tags[34737][0] == b'SimpleCylindrical Mars|GCS Name = GCS_Mars|Datum = D_Mars|Ellipsoid = Mars|Primem = Reference_Meridian||\0',
            'Unsupported ASU GeoKeys, origin, projection or ellipsoid')
    raw = tags.get(42113,(b'',))[0]
    require(raw in (b'',b'-3.40282265508890445e+38\0'), 'Unsupported NoData semantics')
    s,sy,sz = tags[33550]
    i,j,k,x,y,z = tags[33922]
    require(1 <= s == sy <= 30 and (i,j,k,sz,z)==(0,0,0,0,0) and
            abs(x)<=2*math.pi*RADIUS and abs(y)<=math.pi*RADIUS/2,
            'Invalid pixel scale or tie point')
    return dict(width=w,height=h,scale=s,x=x,y=y,raw_nodata=raw.rstrip(b'\0').decode(),
                crs=GRID.to_wkt(),next_ifd=following,geokeys=list(keys),doubles=list(tags[34736]),
                sample='unsigned 8-bit MINISBLACK',pixel='Area',orientation='top-left')


def grid(meta):
    s=meta['scale']
    return SimpleNamespace(width=meta['width'],height=meta['height'],crs=GRID,
                           transform=Affine(s,0,meta['x'],0,-s,meta['y']))


def window(meta, centre, metres):
    src=grid(meta)
    lon,lat=centre
    require(-180<=lon<=360 and -90<=lat<=90 and 1<=metres<=100000, 'Invalid CTX request')
    # Express the unique longitude copy about the strip centre, including seam crossings.
    period=2*math.pi*RADIUS
    x=math.radians(lon-180)*RADIUS
    mid=meta['x']+src.width*meta['scale']/2
    shift=round((mid-x)/period)
    x+=shift*period
    require(src.width*meta['scale']+metres < period, 'Ambiguous longitude wrap')
    tx,graphic,signed,_=ctx_asu.source_coordinates(src.crs,lat,lon)
    projected,_=tx.transform(signed,graphic)
    wrap=round((x-projected)/period)
    if wrap:
        src.transform=Affine.translation(-wrap*period,0)*src.transform
    return [int(n) for n in ctx_asu.window_for(src,lat,lon,metres)[0].flatten()]


class Viewer(HTMLParser):
    def __init__(self):
        super().__init__()
        self.views=[]
        self.links=[]

    def handle_starttag(self,tag,attrs):
        d=dict(attrs)
        if 'data-path' in d and '/subset?' in d['data-path']:
            require(len(attrs)==len(d), 'Duplicate viewer attributes')
            self.views.append(d)
        if tag=='a' and '/prj_full/' in (d.get('href') or ''):
            self.links.append(d['href'])


def viewer(body, data):
    parser=Viewer()
    parser.feed(body.decode('utf8'))
    parser.close()
    require(len(parser.views)==1, 'Expected one ASU viewer source')
    d=parser.views[0]
    path=parse_qs(urlsplit(data['url']).query)['image'][0]
    require(d['data-path']==ENDPOINT+'?image='+path+'&format=JPEG' and d.get('data-rotate')=='0'
            and set(parser.links)=={'https://image.mars.asu.edu/stream/'+data['pid']+'.tiff?image='+path},
            'Viewer acquisition, volume or orientation mismatch')
    return path,int(d.get('data-width','0')),int(d.get('data-height','0'))


def tiles(region):
    x,y,w,h=region
    require(min(x,y)>=0 and min(w,h)>0 and w*h<=16_000_000 and
            math.ceil(w/TILE)*math.ceil(h/TILE)<=16,
            'Subset exceeds 16 tiles or 16 MP. Reduce size or use a verified full strip.')
    return [(x+i,y+j,min(TILE,w-i),min(TILE,h-j))
            for j in range(0,h,TILE) for i in range(0,w,TILE)]


def png(body,w,h):
    # ASU appends a single LF outside IEND in the captured responses.
    if body.endswith(b'\n'): body=body[:-1]
    require(0<w<=TILE and 0<h<=TILE and body.startswith(b'\x89PNG\r\n\x1a\n')
            and body.endswith(b'\0\0\0\0IEND\xaeB\x60\x82'), 'Incomplete or invalid PNG')
    require(body[8:16]==b'\0\0\0\rIHDR' and body[16:24]==struct.pack('>II',w,h)
            and body[24:29] in (bytes([8,0,0,0,0]),bytes([8,2,0,0,0])), 'Unsupported PNG size or encoding')
    pos=33
    compressed=bytearray()
    while pos<len(body)-12:
        require(body[pos+4:pos+8]==b'IDAT','Unexpected PNG chunk')
        size=int.from_bytes(body[pos:pos+4],'big')
        compressed.extend(body[pos+8:pos+8+size])
        pos+=12+size
    require(pos==len(body)-12,'Invalid PNG boundary')
    # Pillow can recover pixels even from a stream missing the zlib trailer.
    decoder=zlib.decompressobj()
    expected=h*(1+w*(3 if body[25]==2 else 1))
    try:
        decoded=decoder.decompress(compressed,expected+1)
    except zlib.error as exc:
        raise ValueError('Invalid PNG stream') from exc
    require(len(decoded)==expected and decoder.eof and not decoder.unused_data,'Incomplete PNG stream')
    with Image.open(io.BytesIO(body)) as image:
        require(image.mode in ('L','RGB') and 'transparency' not in image.info and
                not getattr(image,'is_animated',False), 'Unsupported PNG channels')
        image.verify()
    with Image.open(io.BytesIO(body)) as image:
        a=np.asarray(image)
    if a.ndim==3:
        require(np.array_equal(a[:,:,0],a[:,:,1]) and np.array_equal(a[:,:,0],a[:,:,2]),
                'RGB channels differ')
        a=a[:,:,0]
    return np.ascontiguousarray(a)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


class Transfer:
    """Sequential application-body accounting across metadata, tiles and retries."""
    def __init__(self,cancel=None,progress=None,budget=32*MIB,seconds=240,opener=None):
        self.cancel=cancel
        self.progress=progress
        self.budget=budget
        self.started=time.monotonic()
        self.deadline=self.started+seconds
        self.used=self.requests=0
        self.open=opener or build_opener(NoRedirect()).open

    def check(self):
        if self.cancel and self.cancel.is_set():
            raise InterruptedError('CTX request cancelled')
        if time.monotonic()>=self.deadline:
            raise TimeoutError('CTX operation deadline reached')

    def fetch(self,url,kind):
        parsed=urlsplit(url)
        host='viewer.mars.asu.edu' if kind=='viewer' else 'image.mars.asu.edu'
        require(parsed.scheme=='https' and parsed.netloc==host,'Unexpected ASU endpoint')
        for attempt in range(2):
            self.check()
            require(self.used<self.budget,'Application byte budget exceeded')
            self.requests+=1
            try:
                request=Request(url,headers={'User-Agent':ctx_asu.USER_AGENT,'Accept-Encoding':'identity'})
                with self.open(request,timeout=min(60,self.deadline-time.monotonic())) as response:
                    require(response.status==200 and response.geturl()==url,'Unexpected ASU response')
                    return self.consume(response,kind)
            except HTTPError as exc:
                exc.close()
                if exc.code==429: raise ValueError('ASU throttled requests. Stop and try later.') from exc
                if attempt or exc.code not in (502,503,504) or exc.headers.get('Retry-After'): raise
            except (TimeoutError,ConnectionError,IncompleteRead,URLError) as exc:
                if attempt or isinstance(exc,URLError) and not isinstance(exc.reason,(TimeoutError,ConnectionError)):
                    raise
            self.check()
            time.sleep(.5)

    def consume(self,r,kind):
        headers=r.headers
        require(headers.get('Content-Encoding','identity').lower()=='identity','Encoded ASU body')
        lengths=headers.get_all('Content-Length',[]) if hasattr(headers,'get_all') else []
        require(len(lengths)<=1 and not (lengths and headers.get('Transfer-Encoding')),
                'Ambiguous ASU transfer length')
        length=int(headers.get('Content-Length','0'))
        mime=headers.get('Content-Type','').split(';')[0].lower()
        prefix=kind=='prefix'
        limit={'viewer':2*MIB,'prefix':CAP,'png':4*MIB}[kind]
        if prefix:
            require(START<length<=0xffffffff,'Missing or unsupported TIFF length')
        else:
            require(mime==('image/png' if kind=='png' else 'text/html'),'Unexpected ASU content type')
            require(0<=length<=min(limit,self.budget-self.used),'Application byte budget exceeded')
        buf=bytearray()
        goal=START if prefix else length or limit
        while True:
            self.check()
            remaining=min(goal-len(buf),self.budget-self.used)
            require(remaining>0,'Application byte budget exceeded or incomplete response')
            try:
                block=r.read1(min(32768,remaining))
            except IncompleteRead as exc:
                self.used+=len(exc.partial)
                raise
            if block:
                buf.extend(block)
                self.used+=len(block)
                if self.progress: self.progress(self.used,None)
                if len(buf)<goal: continue
            self.check()
            if prefix:
                if len(buf)!=goal: raise IncompleteRead(b'')
                try:
                    meta=geometry(buf,length)
                except More:
                    goal=min(goal*2,CAP)
                    continue
                return dict(meta,length=length,prefix_length=len(buf),prefix_sha256=sha(buf),
                            etag=headers.get('ETag'),modified=headers.get('Last-Modified'))
            if length and len(buf)!=length: raise IncompleteRead(b'')
            require(length or len(buf)<limit,'Unbounded ASU body')
            return bytes(buf)

    def discover(self,data):
        self.check()
        path,w,h=viewer(self.fetch(ctx_asu.asu_page(data['pid']),'viewer'),data)
        meta=self.fetch(data['url'],'prefix')
        require((w,h)==(meta['width'],meta['height']),'Viewer and TIFF dimensions differ')
        return dict(meta,viewer_path=path,viewer_dimensions=[w,h],url=data['url'],
                    checked=datetime.now(timezone.utc).isoformat())

    def assemble(self,meta,region):
        x,y,w,h=region
        parts=tiles(region)
        require(x+w<=meta['width'] and y+h<=meta['height'],'Outside source')
        a=np.empty((h,w),dtype='uint8')
        receipts=[]
        for i,j,n,m in parts:
            self.check()
            params=dict(image=meta['viewer_path'],format='PNG',tilesize=f'{n},{m}',
                        region=f'{i},{j},{n},{m}',w=meta['width'],h=meta['height'])
            body=self.fetch(ENDPOINT+'?'+urlencode(params),'png')
            a[j-y:j-y+m,i-x:i-x+n]=png(body,n,m)
            receipts.append(dict(region=[i,j,n,m],bytes=len(body),sha256=sha(body)))
        after=self.fetch(meta['url'],'prefix')
        require(all(meta[k]==v for k,v in after.items()),'ASU source changed during extraction. Recheck availability.')
        self.check()
        return a,receipts


def fingerprint(meta):
    return 'asu-prefix:'+key({k:v for k,v in meta.items() if k!='checked'})
