"""Standalone CTX streaming pilot for Mars Cave Explorer (v4.6a.1).
NASA Trek equirectangular WMTS; service-advertised matrix geometry, not guessed zoom levels.
Run --self-test for an offline scheduler/render/cache check; --probe for live service diagnostics.
Requires Pillow, numpy and Tk (already available in the Explorer environment).
"""
from __future__ import annotations
from marsexplorer import paths
import argparse, collections, concurrent.futures as cf, csv, hashlib, io, math, os, queue, sys, tempfile, threading, time
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urljoin, quote
from urllib.error import HTTPError
import xml.etree.ElementTree as ET
from PIL import Image
import numpy as np

CAPS = 'https://trek.nasa.gov/tiles/Mars/EQ/CTX_beta01_uncontrolled_5m_Caltech/1.0.0/WMTSCapabilities.xml'
R = 3396190.0
CIRC = 2 * math.pi * R
CC0796 = (-3.19690, -123.84810)
ROOT = paths.workspace()
MiB = 1024**2
RESAMPLE = Image.Resampling.NEAREST


def cache_root():
    return paths.mosaic_cache()


def configure_tk():
    if os.name == 'nt':
        for var, prefix, name in [('TCL_LIBRARY','tcl','init.tcl'),('TK_LIBRARY','tk','tk.tcl')]:
            if not (Path(os.environ.get(var,'__missing__'))/name).is_file():
                for p in sorted((Path(sys.base_prefix)/'tcl').glob(prefix+'[0-9]*'), reverse=True):
                    if (p/name).is_file(): os.environ[var]=str(p); break


def get(url, maxbytes=8*MiB, timeout=12):
    req = Request(url, headers={'User-Agent':'MarsCaveExplorer-CTX-pilot/4.6a.1', 'Accept':'*/*'})
    with urlopen(req, timeout=timeout) as r:
        b = r.read(maxbytes+1)
    if len(b)>maxbytes: raise ValueError('response exceeded size limit')
    return b


def tag(e): return e.tag.split('}')[-1]
def children(e,n): return [c for c in e if tag(c)==n]
def child(e,n): return next((c for c in e if tag(c)==n), None)
def val(e,n, default=None):
    c=child(e,n); return c.text.strip() if c is not None and c.text else default


def matrix_integer(e, name):
    """Accept integer-valued decimal XML fields, never truncate fractions."""
    raw = val(e, name)
    try:
        n = Decimal(raw)
        if not n.is_finite() or n <= 0 or n != n.to_integral_value():
            raise ValueError(f'{name} must be a positive integer; got {raw!r}')
        return int(n)
    except (InvalidOperation, TypeError) as exc:
        raise ValueError(f'{name} must be a positive integer; got {raw!r}') from exc


@dataclass(frozen=True)
class Level:
    id: str
    cols: int
    rows: int
    tw: int
    th: int
    @property
    def worldpx(self): return self.cols*self.tw
    @property
    def mpp(self): return CIRC/self.worldpx

@dataclass(frozen=True)
class Service:
    title: str
    template: str
    style: str
    matrix: str
    layer: str
    levels: tuple[Level,...]
    source: str
    @property
    def signature(self):
        return hashlib.sha256(repr(self).encode()).hexdigest()[:20]
    def url(self,k):
        z,x,y=k; l=self.levels[z]
        parts={'TileMatrixSet':self.matrix,'TileMatrix':l.id,'TileCol':str(x),'TileRow':str(y),'Style':self.style,'style':self.style,'Layer':self.layer,'layer':self.layer}
        url=self.template
        for a,b in parts.items(): url=url.replace('{'+a+'}',quote(b,safe=':'))
        if '{' in url or '}' in url: raise ValueError('unrecognised WMTS URL variable: '+url)
        return url


def parse_caps(data, source):
    root=ET.fromstring(data); contents=next((e for e in root.iter() if tag(e)=='Contents'),None)
    if contents is None: raise ValueError('Not a WMTS capabilities response')
    matrices={val(e,'Identifier'):e for e in children(contents,'TileMatrixSet')}
    errors=[]
    for layer in children(contents,'Layer'):
        lid=val(layer,'Identifier',''); title=val(layer,'Title',lid)
        styles=children(layer,'Style'); style=val(next((s for s in styles if s.attrib.get('isDefault','').lower()=='true'),styles[0] if styles else layer),'Identifier','default') if styles else 'default'
        resources=[r for r in children(layer,'ResourceURL') if r.attrib.get('resourceType','').lower()=='tile' and 'template' in r.attrib and r.attrib.get('format','') in ('image/png','image/jpeg','image/jpg')]
        if not resources: errors.append('no PNG/JPEG REST tile template'); continue
        for link in children(layer,'TileMatrixSetLink'):
            mid=val(link,'TileMatrixSet'); matrix=matrices.get(mid)
            if matrix is None: continue
            levels=[]
            try:
                for m in children(matrix,'TileMatrix'):
                    ident=val(m,'Identifier'); cols,rows,tw,th=[matrix_integer(m,n) for n in ('MatrixWidth','MatrixHeight','TileWidth','TileHeight')]
                    origin=list(map(float,val(m,'TopLeftCorner').split()))
                    # NASA Trek global EQ has 2:1 world, NW corner. Accept angular or metre origins.
                    deg= len(origin)==2 and abs(origin[0]+180)<.01 and abs(origin[1]-90)<.01
                    metres=len(origin)==2 and abs(origin[0]+CIRC/2)<CIRC*.005 and abs(origin[1]-CIRC/4)<CIRC*.005
                    if not (deg or metres): raise ValueError(f'unsupported NW origin {origin}')
                    if cols*tw!=2*rows*th or min(cols,rows,tw,th)<1 or max(tw,th)>2048: raise ValueError('not a global 2:1 tile matrix')
                    levels.append(Level(ident,cols,rows,tw,th))
                levels.sort(key=lambda l:l.worldpx)
                if not levels or any(b.worldpx<=a.worldpx for a,b in zip(levels,levels[1:])): raise ValueError('invalid scale ordering')
                return Service(title,urljoin(source,resources[0].attrib['template']),style,mid,lid,tuple(levels),source)
            except (ValueError,TypeError,AttributeError) as e: errors.append(f'{mid}: {e}')
    raise ValueError('No supported global equirectangular WMTS matrix: '+'; '.join(errors))


class DiskCache:
    """One directory per service signature; file LRU, bounded tile bytes, atomic writes.
    Cache shared between runs, not intended for concurrent application instances.
    """
    def __init__(self, root, limit):
        self.root=Path(root); self.limit=max(0,int(limit)); self.lock=threading.Lock(); self.files={}; self.size=0
        self.root.mkdir(parents=True,exist_ok=True)
        for p in self.root.glob('*/**/*.tile'):
            try:
                s=p.stat(); self.files[p]=(s.st_mtime,s.st_size); self.size+=s.st_size
            except OSError: pass
        self._prune()
    def _prune(self):
        if self.size<=self.limit:return
        for p,(t,n) in sorted(self.files.items(),key=lambda i:i[1][0]):
            if self.size<=self.limit:break
            try:p.unlink(missing_ok=True)
            except OSError:continue
            self.size-=n; self.files.pop(p,None)
    def path(self,sig,key):
        z,x,y=key; return self.root/sig/str(z)/str(y)/(str(x)+'.tile')
    def read(self,sig,key):
        p=self.path(sig,key)
        with self.lock:
            try:
                data=p.read_bytes(); now=time.time(); os.utime(p,(now,now))
            except OSError:return None
            old=self.files.get(p,(0,0))[1]; self.files[p]=(now,len(data)); self.size+=len(data)-old
            return data
    def remove(self,sig,key):
        p=self.path(sig,key)
        with self.lock:
            try:p.unlink(missing_ok=True)
            except OSError:return
            self.size-=self.files.pop(p,(0,0))[1]
    def write(self,sig,key,data):
        if len(data)>self.limit:return
        p=self.path(sig,key)
        with self.lock:
            p.parent.mkdir(parents=True,exist_ok=True)
            fd,tmp=tempfile.mkstemp(prefix='.tile-',dir=p.parent)
            try:
                with os.fdopen(fd,'wb') as f:f.write(data)
                os.replace(tmp,p)
            finally:
                if os.path.exists(tmp):os.unlink(tmp)
            old=self.files.get(p,(0,0))[1]; self.files[p]=(time.time(),len(data)); self.size+=len(data)-old
            self._prune()
    def info(self):
        # Integers are read for approximate display; don't block Tk on filesystem lock.
        return self.size,len(self.files)


class RamCache:
    def __init__(self, limit): self.limit=limit; self.size=0; self.data=collections.OrderedDict()
    def put(self,k,img):
        n=img.width*img.height*len(img.getbands())
        if k in self.data:self.size-=self.data.pop(k)[1]
        if n>self.limit:return
        self.data[k]=(img,n); self.size+=n
        while self.size>self.limit: self.size-=self.data.popitem(last=False)[1][1]
    def get(self,k):
        if k not in self.data:return None
        self.data.move_to_end(k); return self.data[k][0]


def decode(data,l):
    with Image.open(io.BytesIO(data)) as im:
        if im.size!=(l.tw,l.th):raise ValueError(f'tile dimensions {im.size} != {(l.tw,l.th)}')
        im.load(); return im.convert('RGBA' if 'A' in im.getbands() or 'transparency' in im.info else 'RGB')


def load_tile(service,cache,k,offline=False,simulate=False):
    t=time.perf_counter(); l=service.levels[k[0]]; sig=service.signature
    data=cache.read(sig,k)
    if data:
        try:return k,decode(data,l),'disk',time.perf_counter()-t,None, len(data)
        except Exception:cache.remove(sig,k)
    if offline:return k,None,'offline miss',time.perf_counter()-t,None,0
    try:
        if simulate:
            time.sleep(.18+((k[1]+k[2])%4)*.05)
            from PIL import ImageDraw
            x=np.arange(l.tw)[None,:]; y=np.arange(l.th)[:,None]
            wx=(k[1]*l.tw+x)/l.worldpx; wy=(k[2]*l.th+y)/(l.worldpx/2)
            a=np.uint8(np.clip(125+35*np.sin(wx*120)+30*np.cos(wy*100)+25*np.sin((wx+wy)*1900),0,255))
            im=Image.fromarray(a).convert('RGB'); d=ImageDraw.Draw(im); d.rectangle((0,0,l.tw-1,l.th-1),outline='white'); d.text((6,6),f'SIM {k}',fill='white')
            b=io.BytesIO();im.save(b,format='PNG');data=b.getvalue()
        else:data=get(service.url(k),maxbytes=8*MiB)
        im=decode(data,l)
        try:cache.write(sig,k,data)
        except OSError as e: print('Cache write warning:',e,flush=True)
        return k,im,'network' if not simulate else 'simulation',time.perf_counter()-t,None,len(data)
    except HTTPError as e:
        return k,None,'missing' if e.code in (404,410) else 'error',time.perf_counter()-t,f'HTTP {e.code}: {service.url(k)}',0
    except Exception as e:return k,None,'error',time.perf_counter()-t,str(e),0


@dataclass(frozen=True)
class View:
    cx:float # fraction of world longitude width; unwrapped
    cy:float # fraction of world longitude width; latitude y spans 0..0.5
    scale:float # screen pixels per full circumference
    w:int
    h:int
    def bounds(self):return (self.cx-self.w/2/self.scale,self.cy-self.h/2/self.scale,self.cx+self.w/2/self.scale,self.cy+self.h/2/self.scale)
    def screen(self,x,y):return (self.w/2+(x-self.cx)*self.scale,self.h/2+(y-self.cy)*self.scale)
    def world(self,x,y):return (self.cx+(x-self.w/2)/self.scale,self.cy+(y-self.h/2)/self.scale)


def lonlat(x,y):return (90-360*y, ((x*360)%360)-180)
def world(lat,lon):return ((lon+180)%360/360,(90-lat)/360)

def tiles_for(view,level,z):
    x0,y0,x1,y1=view.bounds(); sx=level.cols; sy=2*level.rows
    # list (normalised key, unwrapped tile col) -- no repeated retrieval at seam
    return [((z,x%sx,y),x) for y in range(max(0,math.floor(y0*sy)),min(level.rows,math.ceil(y1*sy))) for x in range(math.floor(x0*sx),math.ceil(x1*sx))]


def choose_level(levels,scale,previous=None):
    # hysteresis around native scale ratio of sqrt(2), with 12% band
    best=min(range(len(levels)),key=lambda i:abs(math.log(levels[i].worldpx/scale)))
    if previous is not None and 0<=previous<len(levels):
        p=levels[previous].worldpx
        if p/1.58<=scale<=p*1.58:return previous
    return best


def draw_tile(frame,view,l,im,x,y):
    # pixel edges calculated consistently across adjacent tiles; crop BEFORE enlargement.
    left,top=view.screen(x/l.cols,y/(2*l.rows)); right,bottom=view.screen((x+1)/l.cols,(y+1)/(2*l.rows))
    a,b,c,d=round(left),round(top),round(right),round(bottom)
    if c<=a or d<=b:return
    A,B,C,D=max(0,a),max(0,b),min(view.w,c),min(view.h,d)
    if C<=A or D<=B:return
    # use rounded edges as common affine anchor, including partial visible tiles
    fx=im.width/(c-a); fy=im.height/(d-b)
    tile=im.transform((C-A,D-B),Image.Transform.AFFINE,(fx,0,(A-a)*fx,0,fy,(B-b)*fy),resample=RESAMPLE)
    if tile.mode=='RGBA':frame.paste(tile,(A,B),tile)
    else:frame.paste(tile,(A,B))


def render(view,levels,z,images,base=None):
    t=time.perf_counter(); frame=Image.new('RGB',(view.w,view.h),(34,39,44))
    if base is not None:
        # base is 2:1 equirectangular image, north up, signed lon
        x0,_,x1,_=view.bounds(); l=Level('base',1,1,base.width,base.height)
        for x in range(math.floor(x0),math.ceil(x1)):draw_tile(frame,view,l,base,x,0)
    used=collections.Counter()
    if levels and z is not None:
        # Paint coarse fallback first, then finer available tiles, including cached children
        for zi in range(z+1):
            for k,x in tiles_for(view,levels[zi],zi):
                if k in images:draw_tile(frame,view,levels[zi],images[k],x,k[2]);used[zi]+=1
    return frame,used,time.perf_counter()-t


def desired_keys(view,levels,z,ram):
    # Coarse immediate context then a parent level then desired tiles; no full pyramid download.
    groups=sorted(set([max(0,z-2),z]))
    out=[]
    for zi in groups:
        l=levels[zi]; pairs=tiles_for(view,l,zi)
        pairs.sort(key=lambda q:( (q[1]+.5)/l.cols-view.cx)**2+((q[0][2]+.5)/(2*l.rows)-view.cy)**2)
        for k,_ in pairs:
            if k not in out:out.append(k)
    return out


def synthetic_service():
    return Service('SIMULATED CTX (not Mars imagery)','https://example.invalid/{TileMatrix}/{TileRow}/{TileCol}.png','default','test','test',tuple(Level(str(z),2**(z+1),2**z,256,256) for z in range(14)),'simulation')


def init_service(args, root):
    cache=DiskCache(root,args.cache_mib*MiB)
    if args.simulate:return synthetic_service(),cache,'simulation'
    p=root/('capabilities_'+hashlib.sha256(args.capabilities.encode()).hexdigest()[:16]+'.xml')
    error=None
    if not args.offline:
        try:
            data=get(args.capabilities)
            try:
                service=parse_caps(data,args.capabilities)
            except Exception as exc:
                rejected=p.with_name(p.stem+'_rejected.xml')
                try:
                    rejected.write_bytes(data)
                except OSError:
                    raise exc
                raise ValueError(f'{exc}. Raw metadata saved to {rejected}') from exc
            try:p.write_bytes(data)
            except OSError:pass
            return service,cache,'live metadata'
        except Exception as e:error=e
    if p.exists():return parse_caps(p.read_bytes(),args.capabilities),cache, f'cached metadata ({error or "offline"})'
    raise RuntimeError(f'WMTS capabilities unavailable: {error or "offline with no metadata cache"}. {args.capabilities}')


def report_service(s):
    print(f'Source: {s.title}\nCapabilities: {s.source}\nMatrix set: {s.matrix}\nTile template: {s.template}',flush=True)
    for i,l in enumerate(s.levels):print(f'  {i:2d} {l.id:>8s}: {l.cols} x {l.rows} tiles, {l.tw} x {l.th} px, {l.mpp:.4f} nominal equatorial m/px',flush=True)


class App:
    def __init__(self,root,args):
        import tkinter as tk
        from tkinter import ttk
        self.tk=tk;self.ttk=ttk;self.root=root;self.args=args
        self.path=Path(args.cache_dir).expanduser() if args.cache_dir else cache_root()
        if args.simulate:self.path=self.path/'simulation'
        self.service=None;self.cache=None;self.ram=RamCache(args.ram_mib*MiB);self.level=None
        self.pool=cf.ThreadPoolExecutor(max_workers=args.workers,thread_name_prefix='ctx-fetch');self.renders=cf.ThreadPoolExecutor(max_workers=1,thread_name_prefix='ctx-render')
        self.init_future=self.pool.submit(init_service,args,self.path);self.inflight={};self.failed={};self.wanted=[];self.render_future=None;self.render_dirty=True;self.serial=0;self.frame=None;self.frame_view=None;self.photo=None;self.closing=False;self.last_nav=time.monotonic();self.last_draw=0;self.err='';self.n_net=0;self.n_disk=0;self.n_error=0;self.n_bytes=0;self.last_fetch=0;self.last_render=0;self.used={};self.session_start=time.monotonic()
        self.cx,self.cy=world(*CC0796);self.scale=CIRC/120.;self.drag=None;self.base=None
        self.points=[('CC0796',*CC0796)]
        try:
            with (paths.CATALOGUE).open(newline='',encoding='utf-8-sig') as f:
                self.points=[(r['candidate_id'],float(r['latitude_north']),float(r['longitude_signed'])) for r in csv.DictReader(f) if r['Cushing2012_bbox_only']=='F']
                if not any(p[0]=='CC0796' for p in self.points):self.points.append(('CC0796',*CC0796))
        except (OSError,KeyError,ValueError):pass
        p=ROOT/'mars_context'/'viking_eq_z2.png'
        if p.exists():
            try:
                im=Image.open(p);im.load()
                if im.width==2*im.height:self.base=im.convert('RGB')
            except Exception:pass
        root.title('Mars Cave Explorer — CTX streaming pilot v4.6a.1'+(' [SIMULATION]' if args.simulate else ''));root.geometry('1250x850');root.minsize(700,460)
        bar=ttk.Frame(root,padding=5);bar.pack(fill='x')
        self.lat=tk.StringVar(value=str(CC0796[0]));self.lon=tk.StringVar(value=str(CC0796[1]));self.off=tk.BooleanVar(value=args.offline);self.markers=tk.BooleanVar(value=True);self.labels=tk.BooleanVar(value=False);self.ctx=tk.BooleanVar(value=True)
        for name,fn in [('Whole Mars',self.whole),('Box F',lambda:self.go(-3.225,-123.85,65)),('CC0796',lambda:self.go(*CC0796,12)),('Finest level',self.finest)]:ttk.Button(bar,text=name,command=fn).pack(side='left',padx=2)
        for name,var in [('Lat',self.lat),('Lon E',self.lon)]:ttk.Label(bar,text=name).pack(side='left',padx=(8,2));ttk.Entry(bar,textvariable=var,width=11).pack(side='left')
        ttk.Button(bar,text='Go',command=self.go_entry).pack(side='left',padx=3)
        opts=ttk.Frame(root,padding=(5,0));opts.pack(fill='x')
        for label,var,fn in [('CTX',self.ctx,self.toggle),('Offline',self.off,self.toggle_offline),('Box F points',self.markers,self.overlay),('Labels',self.labels,self.overlay)]:ttk.Checkbutton(opts,text=label,variable=var,command=fn).pack(side='left',padx=5)
        ttk.Button(opts,text='Retry failed tiles / service',command=self.retry).pack(side='left',padx=5)
        ttk.Button(opts,text='Diagnostics',command=self.diagnostics).pack(side='left',padx=5)
        ttk.Button(opts,text='Open cache folder',command=self.open_cache).pack(side='left',padx=5)
        self.canvas=tk.Canvas(root,bg='#22272c',highlightthickness=0);self.canvas.pack(fill='both',expand=True)
        self.imgid=self.canvas.create_image(0,0,anchor='nw')
        self.status=tk.StringVar(value='Loading WMTS metadata in background…');self.cursor=tk.StringVar(value='Drag to pan • scroll to zoom • right-click to populate coordinates');self.stats=tk.StringVar(value='')
        for var in (self.status,self.cursor,self.stats):ttk.Label(root,textvariable=var,padding=(6,2),anchor='w').pack(fill='x')
        ttk.Label(root,text='Context Camera (CTX): NASA/JPL/MSSS/Murray Lab; NASA Solar System Trek WMTS. Streaming display, not scientific pixel export.',padding=(6,2)).pack(fill='x')
        self.canvas.bind('<Configure>',lambda e:self.nav());self.canvas.bind('<ButtonPress-1>',self.press);self.canvas.bind('<B1-Motion>',self.move);self.canvas.bind('<ButtonRelease-1>',self.release);self.canvas.bind('<MouseWheel>',self.wheel);self.canvas.bind('<Button-4>',lambda e:self.zoom(e.x,e.y,1.35));self.canvas.bind('<Button-5>',lambda e:self.zoom(e.x,e.y,1/1.35));self.canvas.bind('<Motion>',self.motion);self.canvas.bind('<Button-3>',self.right)
        root.bind('<Return>',lambda e:self.go_entry());root.protocol('WM_DELETE_WINDOW',self.close);root.after(25,self.poll)
    def view(self):return View(self.cx,self.cy,self.scale,max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height()))
    def clamp(self):
        v=self.view();self.cx=self.cx%1;self.cy=min(.5,max(0,self.cy));self.scale=min(CIRC/.5,max(v.w/2,self.scale))
    def whole(self):self.cx=.5;self.cy=.25;v=self.view();self.scale=min(v.w,2*v.h)*.98;self.nav()
    def go(self,lat,lon,mpp):self.cx,self.cy=world(lat,lon);self.scale=CIRC/mpp;self.lat.set(f'{lat:.5f}');self.lon.set(f'{lon%360:.5f}');self.nav()
    def go_entry(self):
        from tkinter import messagebox
        try:
            lat=float(self.lat.get());lon=float(self.lon.get())
            if not math.isfinite(lat) or not math.isfinite(lon) or not -90<=lat<=90 or not -180<=lon<=360:raise ValueError('latitude must be −90…90; longitude −180…360')
            self.go(lat,lon,min(CIRC/self.scale,65))
        except ValueError as e:messagebox.showerror('Coordinates',str(e))
    def finest(self):
        if self.service:self.scale=self.service.levels[-1].worldpx;self.nav()
    def press(self,e):self.drag=(e.x,e.y,self.cx,self.cy)
    def move(self,e):
        if self.drag:
            x,y,cx,cy=self.drag;self.cx=cx-(e.x-x)/self.scale;self.cy=cy-(e.y-y)/self.scale;self.nav()
        self.motion(e)
    def release(self,e):self.drag=None;self.last_nav=time.monotonic();self.motion(e)
    def wheel(self,e):
        if e.delta:self.zoom(e.x,e.y,1.35**max(-4,min(4,e.delta/120)))
    def zoom(self,x,y,f):
        v=self.view();wx,wy=v.world(x,y);new=min(CIRC/.5,max(v.w/2,self.scale*f));self.cx=wx-(x-v.w/2)/new;self.cy=wy-(y-v.h/2)/new;self.scale=new;self.nav()
    def right(self,e):
        lat,lon=lonlat(*self.view().world(e.x,e.y))
        if -90<=lat<=90:self.lat.set(f'{lat:.6f}');self.lon.set(f'{lon%360:.6f}');self.overlay()
    def motion(self,e):
        lat,lon=lonlat(*self.view().world(e.x,e.y));source=''
        if self.service and self.ctx.get():
            x,y=self.view().world(e.x,e.y)
            if 0<=y<.5:
                for zi in range(self.level if self.level is not None else 0,-1,-1):
                    l=self.service.levels[zi];k=(zi,int((x%1)*l.cols),int(y*2*l.rows))
                    if k in self.ram.data:source=f' | cached CTX {l.mpp:.2f} m/px';break
        self.cursor.set(f'Lat {lat:.6f}°  Lon {lon%360:.6f}° E ({lon:.6f} signed) | screen {CIRC/self.scale:.2f} equatorial m/px'+source)
    def nav(self):
        self.clamp();self.serial+=1;self.last_nav=time.monotonic();self.render_dirty=True
        # Immediate low-cost preview of the last completed frame; handle longitude wrap.
        v=self.view()
        if self.frame is not None:
            old=self.frame_view;ratio=old.scale/v.scale;dx=(v.cx-old.cx+.5)%1-.5
            ox=old.w/2+dx*old.scale-v.w/2*ratio;oy=old.h/2+(v.cy-old.cy)*old.scale-v.h/2*ratio
            try:self.show(self.frame.transform((v.w,v.h),Image.Transform.AFFINE,(ratio,0,ox,0,ratio,oy),resample=RESAMPLE,fillcolor=(34,39,44)))
            except Exception:pass
        self.overlay()
    def show(self,im):from PIL import ImageTk;self.photo=ImageTk.PhotoImage(im,master=self.root);self.canvas.itemconfigure(self.imgid,image=self.photo)
    def overlay(self):
        c=self.canvas;c.delete('overlay');v=self.view();x0,y0,x1,y1=v.bounds()
        # geographic grid only at wide scales or where no basemap
        if v.scale<10000 and (self.base is None or v.scale<3000):
            for lat in range(-90,91,30):
                y=(90-lat)/360;_,sy=v.screen(0,y)
                if 0<=sy<v.h:c.create_line(0,sy,v.w,sy,fill='#7a858a',dash=(2,5),tags='overlay');c.create_text(4,sy+8,text=f'{lat}°',anchor='w',fill='#dce4e7',tags='overlay')
            for j in range(math.floor(x0*12),math.ceil(x1*12)):
                sx,_=v.screen(j/12,0);c.create_line(sx,0,sx,v.h,fill='#7a858a',dash=(2,5),tags='overlay')
        if self.markers.get():
            for ident,lat,lon in self.points:
                x,y=world(lat,lon);x=v.cx+(x-v.cx+.5)%1-.5;sx,sy=v.screen(x,y)
                if -8<=sx<=v.w+8 and -8<=sy<=v.h+8:
                    color='#ffdb56' if ident=='CC0796' else '#64d9ff';r=5 if ident=='CC0796' else 3
                    c.create_oval(sx-r,sy-r,sx+r,sy+r,outline=color,width=2,tags='overlay')
                    if self.labels.get() or ident=='CC0796':c.create_text(sx+8,sy-8,text=ident,anchor='w',fill=color,tags='overlay')
        try:
            lat,lon=float(self.lat.get()),float(self.lon.get());x,y=world(lat,lon);x=v.cx+(x-v.cx+.5)%1-.5;sx,sy=v.screen(x,y)
            if 0<=sx<v.w and 0<=sy<v.h:
                c.create_line(sx-9,sy,sx+9,sy,fill='#72f79a',tags='overlay');c.create_line(sx,sy-9,sx,sy+9,fill='#72f79a',tags='overlay')
        except ValueError:pass
        mpp=CIRC/v.scale; target=100*mpp; n=10**math.floor(math.log10(max(target,1e-9))); dist=max([a*n for a in (1,2,5) if a*n<=target] or [n/2]);px=dist/mpp
        c.create_line(12,v.h-18,12+px,v.h-18,fill='white',width=3,tags='overlay');c.create_text(12,v.h-23,text=f'{dist/1000:g} km' if dist>=1000 else f'{dist:g} m',anchor='sw',fill='white',tags='overlay')
        c.tag_raise('overlay')
    def toggle(self):self.serial+=1;self.render_dirty=True;self.last_nav=time.monotonic()-1
    def toggle_offline(self):self.failed.clear();self.toggle()
    def retry(self):
        self.failed.clear();self.err='';self.last_nav=time.monotonic()-1
        if self.service is None and self.init_future is None:
            self.args.offline=self.off.get();self.init_future=self.pool.submit(init_service,self.args,self.path)
    def open_cache(self):
        self.path.mkdir(parents=True,exist_ok=True)
        if os.name=='nt':os.startfile(str(self.path))
        else:
            from tkinter import messagebox
            messagebox.showinfo('Cache',str(self.path))
    def diagnostics(self):
        from tkinter import messagebox
        s=self.service;size,n=self.cache.info() if self.cache else (0,0)
        text=f'Cache: {self.path}\n{n} tiles, {size/MiB:.1f} MiB / {self.args.cache_mib:g} MiB\nRAM tile bytes: {self.ram.size/MiB:.1f} MiB\nNetwork/sim: {self.n_net}, disk hits: {self.n_disk}, errors: {self.n_error}\nLast tile: {self.last_fetch*1000:.0f} ms; last composition: {self.last_render*1000:.1f} ms\nLast error: {self.err or "none"}'
        if s:text+=f'\n\n{s.title}\nMatrix: {s.matrix}\nFinest served grid: {s.levels[-1].mpp:.3f} equatorial m/px\n{len(s.levels)} levels\n{ s.source}'
        print(text,flush=True);messagebox.showinfo('Diagnostics',text)
    def submit_render(self,v):
        z=self.level if self.service and self.ctx.get() else None;levels=self.service.levels if z is not None else ()
        imgs={}
        if z is not None:
            for zi in range(z+1):
                for k,_ in tiles_for(v,levels[zi],zi):
                    im=self.ram.get(k)
                    if im is not None:imgs[k]=im
        self.render_view=v;self.render_serial=self.serial;self.render_future=self.renders.submit(render,v,levels,z,imgs,self.base);self.render_dirty=False
    def poll(self):
        if self.closing:return
        now=time.monotonic();v=self.view()
        if self.init_future is not None and self.init_future.done():
            try:
                self.service,self.cache,how=self.init_future.result();report_service(self.service);print('Cache:',self.path,'Metadata:',how,flush=True);self.render_dirty=True
            except Exception as e:self.err=str(e);print('Service error:',e,flush=True)
            self.init_future=None
        for k,f in list(self.inflight.items()):
            if not f.done():continue
            del self.inflight[k]
            try:k,im,kind,elapsed,err,nbytes=f.result()
            except Exception as e:im=None;kind='error';elapsed=0;err=str(e);nbytes=0
            self.last_fetch=elapsed
            if im is not None:
                self.ram.put(k,im);self.n_disk+=kind=='disk';self.n_net+=kind in ('network','simulation');self.n_bytes+=nbytes if kind in ('network','simulation') else 0;self.render_dirty=True
                print(f'{kind:10} {k} {elapsed*1000:6.0f} ms {nbytes/1024:7.1f} KiB',flush=True)
            else:
                self.failed[k]=now+(300 if kind=='missing' else 30 if kind=='error' else 3600);self.n_error+=kind in ('error','missing')
                if err:self.err=err;print(kind,k,err,flush=True)
        if self.service and self.ctx.get():
            z=choose_level(self.service.levels,v.scale,self.level)
            if z!=self.level:self.level=z;self.render_dirty=True
            self.wanted=desired_keys(v,self.service.levels,z,self.ram)
            # Never enqueue beyond worker count; obsolete in-flight jobs may complete, but no backlog.
            if now-self.last_nav>=self.args.debounce/1000 and self.drag is None:
                for k in self.wanted:
                    if len(self.inflight)>=self.args.workers:break
                    if k in self.ram.data or k in self.inflight or self.failed.get(k,0)>now:continue
                    self.inflight[k]=self.pool.submit(load_tile,self.service,self.cache,k,self.off.get(),self.args.simulate)
        else:self.wanted=[]
        if self.render_future is not None and self.render_future.done():
            try:
                frame,used,elapsed=self.render_future.result();self.last_render=elapsed
                if self.render_serial==self.serial:
                    self.frame=frame;self.frame_view=self.render_view;self.used=used;self.show(frame);self.overlay()
                else:self.render_dirty=True
            except Exception as e:self.err=str(e);print('Render error:',e,flush=True)
            self.render_future=None
        if self.render_dirty and self.render_future is None and now-self.last_draw>=.035:
            self.submit_render(v);self.last_draw=now
        if self.init_future is not None:self.status.set('Loading service metadata in background…')
        elif not self.service:self.status.set('Service unavailable — '+self.err[:180]+' | Retry or use --simulate')
        elif not self.ctx.get():self.status.set('CTX hidden — navigation remains active')
        else:
            l=self.service.levels[self.level];wanted=set(k for k,_ in tiles_for(v,l,self.level));loaded=sum(k in self.ram.data for k in wanted);unavailable=sum(self.failed.get(k,0)>now for k in wanted)
            self.status.set(f'{"OFFLINE | " if self.off.get() else ""}{self.service.title} | level {l.id}: {l.mpp:.2f} equatorial m/px | target tiles {loaded}/{len(wanted)} ready, {unavailable} unavailable | {len(self.inflight)} active'+(f' | {self.err[:100]}' if unavailable and self.err else ''))
        size,n=self.cache.info() if self.cache else (0,0)
        self.stats.set(f'RAM {self.ram.size/MiB:.1f} MiB | Disk {size/MiB:.1f}/{self.args.cache_mib:g} MiB ({n} tiles) | Fetch {self.last_fetch*1000:.0f} ms | Render {self.last_render*1000:.1f} ms | Network {self.n_net}, disk hits {self.n_disk}, errors {self.n_error}')
        self.root.after(25,self.poll)
    def close(self):
        self.closing=True;self.pool.shutdown(wait=False,cancel_futures=True);self.renders.shutdown(wait=False,cancel_futures=True);self.root.destroy()


def self_test():
    s=synthetic_service();assert abs(s.levels[-1].mpp-5.0878)<.1
    # Exact service geometry from a fixture (not live metadata).
    xml=b'''<Capabilities xmlns="http://www.opengis.net/wmts/1.0" xmlns:ows="http://www.opengis.net/ows/1.1"><Contents><Layer><ows:Title>Test CTX</ows:Title><ows:Identifier>ctx</ows:Identifier><Style isDefault="true"><ows:Identifier>default</ows:Identifier></Style><TileMatrixSetLink><TileMatrixSet>eq</TileMatrixSet></TileMatrixSetLink><ResourceURL format="image/png" resourceType="tile" template="https://example.invalid/{Style}/{TileMatrixSet}/{TileMatrix}/{TileRow}/{TileCol}.png"/></Layer><TileMatrixSet><ows:Identifier>eq</ows:Identifier><TileMatrix><ows:Identifier>zero</ows:Identifier><TopLeftCorner>-180 90</TopLeftCorner><TileWidth>256</TileWidth><TileHeight>256</TileHeight><MatrixWidth>2</MatrixWidth><MatrixHeight>1</MatrixHeight></TileMatrix></TileMatrixSet></Contents></Capabilities>'''
    q=parse_caps(xml,'https://example.invalid/caps');assert q.url((0,1,0)).endswith('/default/eq/zero/0/1.png')
    decimal_xml=xml.replace(b'<MatrixWidth>2</MatrixWidth>',b'<MatrixWidth>2.0</MatrixWidth>').replace(b'<MatrixHeight>1</MatrixHeight>',b'<MatrixHeight>1.0</MatrixHeight>').replace(b'<TileWidth>256</TileWidth>',b'<TileWidth>256.0</TileWidth>').replace(b'<TileHeight>256</TileHeight>',b'<TileHeight>256.0</TileHeight>')
    assert parse_caps(decimal_xml,'https://example.invalid/caps') == q
    for invalid in (b'2.5',b'NaN',b'Infinity',b'-2',b'0',b'abc'):
        bad=decimal_xml.replace(b'<MatrixWidth>2.0</MatrixWidth>',b'<MatrixWidth>'+invalid+b'</MatrixWidth>')
        try:
            parse_caps(bad,'https://example.invalid/caps')
        except ValueError as exc:
            assert 'MatrixWidth must be a positive integer' in str(exc),str(exc)
        else:
            raise AssertionError(f'Invalid matrix width accepted: {invalid!r}')
    print('PASS integer-valued decimal WMTS dimensions; invalid dimensions rejected')
    print('PASS metadata parsing and URL construction')
    v=View(*world(*CC0796),CIRC/12,1200,800);z=choose_level(s.levels,v.scale);keys=desired_keys(v,s.levels,z,None);assert len(set(keys))==len(keys) and len(keys)<100
    v2=View(.999,.25,4096,1200,800);pairs=tiles_for(v2,s.levels[3],3);assert any(k[1]==0 for k,x in pairs) and any(k[1]==15 for k,x in pairs)
    for lat,lon in [CC0796,(0,179.999),(-45,-180),(80,30)]:a,b=lonlat(*world(lat,lon));assert abs(a-lat)<1e-9 and abs((b-lon+180)%360-180)<1e-9
    print('PASS coordinate roundtrip, seam wrapping, level choice and bounded viewport demand')
    # Exact native tile samples, fallback and transparency.
    l=Level('test',2,1,256,256);v=View(.25,.25,512,256,256);a=np.arange(256,dtype=np.uint8)[None,:].repeat(256,axis=0);im=Image.fromarray(a).convert('RGB');frame,used,dt=render(v,(l,),0,{(0,0,0):im});assert np.array_equal(np.asarray(frame)[:,:,0],a)
    l2=Level('fine',4,2,256,256);fine=Image.new('RGBA',(256,256),(200,200,200,255));fine.putpixel((0,0),(0,0,0,0));frame,used,dt=render(View(.125,.125,1024,256,256),(l,l2),1,{(0,0,0):im,(1,0,0):fine});assert frame.getpixel((0,0))==(0,0,0) and frame.getpixel((1,1))==(200,200,200)
    print('PASS native sampling, finer tile precedence, transparent pixel fallback')
    with tempfile.TemporaryDirectory() as tmp:
        c=DiskCache(Path(tmp),100);c.write('s',(0,0,0),b'x'*60);c.write('s',(0,1,0),b'y'*60);assert c.size==60 and c.read('s',(0,0,0)) is None
        c=DiskCache(Path(tmp)/'sim',4*MiB);k=(2,2,1);r=load_tile(s,c,k,False,True);assert r[1] is not None and r[2]=='simulation';r=load_tile(s,c,k,True,True);assert r[2]=='disk';assert load_tile(s,c,(2,3,1),True,True)[2]=='offline miss'
        ram=RamCache(256*256*3);ram.put(k,r[1]);ram.put((2,3,1),r[1]);assert k not in ram.data
    print('PASS cache persistence, byte-bounded eviction, offline hit/miss, RAM LRU')
    print('Offline component tests passed. No live server or Windows GUI tested.')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--cache-dir');p.add_argument('--cache-mib',type=int,default=2048);p.add_argument('--ram-mib',type=int,default=256);p.add_argument('--workers',type=int,default=4,choices=range(1,9));p.add_argument('--debounce',type=int,default=200);p.add_argument('--capabilities',default=CAPS);p.add_argument('--offline',action='store_true');p.add_argument('--simulate',action='store_true');p.add_argument('--self-test',action='store_true');p.add_argument('--probe',action='store_true');args=p.parse_args()
    if args.cache_mib<0 or args.ram_mib<16 or args.debounce<0:p.error('cache >=0, RAM >=16 MiB and debounce >=0 required')
    if args.self_test:self_test();return
    if args.probe:
        root=Path(args.cache_dir).expanduser() if args.cache_dir else cache_root()
        if args.simulate:root=root/'simulation'
        try:
            s,c,how=init_service(args,root);report_service(s);print('Cache:',root,'Metadata:',how)
            x,y=world(*CC0796)
            for z in sorted(set([max(0,len(s.levels)-4),len(s.levels)-1])):
                l=s.levels[z];k=(z,int(x*l.cols),int(y*2*l.rows));print('Test tile:',k,s.url(k));r=load_tile(s,c,k,args.offline,args.simulate);print(f'{r[2]} | {r[3]*1000:.0f} ms | {r[5]} bytes | {r[4] or "OK"}')
                if r[1] is None:raise RuntimeError('Tile test failed: '+str(r[4]))
        except Exception as e:print('PROBE FAILED:',e,file=sys.stderr);sys.exit(1)
        return
    configure_tk();import tkinter as tk;root=tk.Tk();app=App(root,args);root.mainloop()
if __name__=='__main__':main()
