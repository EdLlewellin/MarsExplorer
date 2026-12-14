"""Qt viewport: bounded scientific sampling in a worker, vector overlays on the GUI thread."""
import copy
from dataclasses import dataclass
import math
from types import SimpleNamespace
import time

import numpy as np
from PIL import Image
import rasterio
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt, QPointF, QRectF

import marsexplorer.imagery.raster as im
import marsexplorer.archives.search as archive
import marsexplorer.imagery.ctx_mosaic as ctx
from marsexplorer.core.model import composite


@dataclass(frozen=True)
class View:
    x: float
    y: float
    z: float
    w: int
    h: int

    def at(self, x, y):
        return im.wrap_lon(self.x+(x-self.w/2)/self.z), self.y-(y-self.h/2)/self.z

    def screen(self, lon, lat):
        return QPointF(self.w/2+im.wrap_lon(lon-self.x)*self.z,self.h/2+(self.y-lat)*self.z)


@dataclass
class Frame:
    view: View
    image: G.QImage
    ids: np.ndarray
    samples: list
    source: object
    outlines: list
    footprints: list
    errors: list
    limits: tuple=()

    def cache_bytes(self):
        total=self.image.sizeInBytes()+self.ids.nbytes
        if self.source: total+=self.view.w*self.view.h
        return total+sum(a.nbytes+np.ma.getmask(a).nbytes for *_,a,exact in self.samples)

    def stretch(self,stack):
        # The final owner mask is independent of stretch. Keep the background
        # and untouched layers verbatim, even through holes in overlapping layers.
        out=copy.copy(self)
        out.image=self.image.copy()
        rgb=np.ndarray((self.view.h,self.view.w,3),dtype=np.uint8,buffer=out.image.bits(),
                       strides=(out.image.bytesPerLine(),3,1))
        out.limits=limits(self.samples,stack)
        for i,((r,l,b,t,d,a,exact),bounds) in enumerate(zip(self.samples,out.limits)):
            if self.limits[i]==bounds: continue
            owned=self.ids[t:d,l:b]==i
            if a.ndim==3:
                from marsexplorer.imagery.bands import paint, selected
                paint(rgb[t:d,l:b],a,selected(stack.state(r.path),r),bounds,owned)
                continue
            lo,hi=bounds
            with np.errstate(invalid='ignore',over='ignore'):
                gray=np.clip((a.data-lo)*255/(hi-lo),0,255)
            gray[~owned]=0
            np.copyto(rgb[t:d,l:b],gray.astype('uint8')[:,:,None],where=owned[:,:,None])
        return out

    def pixel(self,x,y):
        x,y=int(x),int(y)
        if 0<=x<self.view.w and 0<=y<self.view.h:
            i=self.ids[y,x]
            if i>=0:
                r,l,_,t,_,a,exact=self.samples[i]
                if a.ndim==3:
                    from marsexplorer.imagery.bands import details
                    return r,details(r,a[:,y-t,x-l]),exact
                return r,float(a[y-t,x-l]),exact
        return None,None,False


def frozen_stack(stack):
    result=copy.copy(stack)
    result.settings={k:copy.copy(v) for k,v in stack.settings.items()}
    result.context=stack.context.copy()
    result.related=stack.related.copy()
    return result


def limits(samples,stack):
    return tuple(stack.state(r.path).limits(r) for r,*_ in samples)


def file_revision(path):
    try:
        st=path.stat()
        return (st.st_ino,st.st_mtime_ns,st.st_size,st.st_ctime_ns)
    except OSError:
        return None

def render(v,stack,base=None,mosaic=None,records=(),inspect=None):
    """Match v4.8b.1 pixel centres, visibility threshold, mask and ownership."""
    w,h=v.w,v.h
    rgb=np.full((h,w,3),(33,37,43),dtype=np.uint8)
    samples,outlines,lines,errors=[],[],[],[]
    source=None
    # Budget all retained planes plus masks, coordinates, paint and scratch.
    remaining=256*1024**2-w*h*16
    def reserve(r,width,height):
        nonlocal remaining
        area=width*height
        multi=getattr(r,'multiband',False)
        cost=area*(len(r.band_names)*(np.dtype(r.dtype).itemsize+1) if multi else 5)
        scratch=(cost+max(2_000_000,4*area)*5 if inspect else
                 min(area,450000)*144+12*1024**2 if multi else area*96)
        if cost+scratch>remaining:
            errors.append(f'{r.product}: viewport memory limit. Reduce window size or hide layers.')
            return False
        remaining-=cost
        return True
    if inspect:
        raster,overlays=inspect
        for r in (raster,*overlays):
            if not reserve(r,w,h):continue
            with rasterio.open(r.path) as src:
                result=im.overlay_samples(src,raster.transform,v.x,v.y,v.z,w,h)
            if result:
                (ys,xs),data=result
                samples.append((r,xs.start,xs.stop,ys.start,ys.stop,data if data.ndim==3 else data.astype('float32'),True))
    else:
        lon=v.x+(np.arange(w)+.5-w/2)/v.z
        lat=v.y-(np.arange(h)+.5-h/2)/v.z
        valid=abs(lat)<=90
        rgb[valid]=(88,70,58)
        if base is not None:
            bh,bw=base.shape[:2]
            x=np.minimum(bw-1,(((lon+180)%360)*bw/360).astype(int))
            y=np.clip(((90-lat)*bh/180).astype(int),0,bh-1)
            rgb[valid]=base[y[valid,None],x[None,:]]
        if mosaic:
            layer,source,_,_=im.ctx_compose(im.ctx_view(v.x,v.y,v.z,w,h),*mosaic)
            canvas=Image.fromarray(rgb)
            canvas.paste(layer,(0,0),layer.getchannel('A'))
            rgb=np.array(canvas)
        for path in reversed(stack.paths()):
            r=stack.rasters[path]
            for ll,bb in r.footprints(v.x):
                sx=w/2+(ll-v.x)*v.z
                sy=h/2-(bb-v.y)*v.z
                if sx.max()<0 or sx.min()>w or sy.max()<0 or sy.min()>h:
                    continue
                outlines.append((path,tuple(zip(sx,sy))))
                if not stack.state(path).visible or not stack.context.get('Cached imagery',True):
                    continue
                if path!=getattr(stack,'screen_path',None) and (
                        min(np.ptp(sx),np.ptp(sy))<10 or max(np.ptp(sx),np.ptp(sy))<36):
                    continue
                l,b=max(0,math.floor(sx.min())),min(w,math.ceil(sx.max())+1)
                t,d=max(0,math.floor(sy.min())),min(h,math.ceil(sy.max())+1)
                if l>=b or t>=d or not reserve(r,b-l,d-t): continue
                try:
                    data,exact=im.map_sample(r,lon[l:b],lat[t:d],stack.context.get('CTX edge zeros',False))
                    samples.append((r,l,b,t,d,data,exact))
                except Exception as exc:
                    errors.append(f'{path.name}: {exc}')
        for key,row in records:
            for coords in archive.projected_rings(row.get('rings',[]),v.x,v.y,v.z,w,h):
                lines.append((key,archive.MAP_COLORS[row['instrument']],coords))
    ids,_=composite(rgb,samples,stack)
    image=G.QImage(rgb.data,w,h,w*3,G.QImage.Format_RGB888).copy()
    return Frame(v,image,ids,samples,source,outlines,lines,errors,limits(samples,stack))


class Tiles:
    """Bound active transfers to four. Only the current viewport can request new work."""
    def __init__(self,window,opts,root):
        self.win,self.opts,self.root=window,opts,root
        self.ram=ctx.RamCache(256*ctx.MiB)
        self.service=self.cache=self.level=None
        self.attempted=False
        self.pending=set()
        self.failed={}
        self.live=self.hits=0
        self.timer=C.QTimer(window,singleShot=True,interval=200)
        self.timer.timeout.connect(self.update)

    def active(self):
        return self.win.enabled('CTX mosaic') and ctx.CIRC/(360*self.win.canvas.z)<=2000

    def retry(self):
        self.failed.clear()
        if not self.service: self.attempted=False
        self.timer.start()

    def update(self):
        if not self.active(): return
        if not self.service:
            if not self.attempted:
                self.attempted=True
                self.win.run('CTX metadata',lambda:ctx.init_service(self.opts,self.root),self.ready)
            return
        v=self.win.canvas.view()
        view=im.ctx_view(v.x,v.y,v.z,v.w,v.h)
        self.level=ctx.choose_level(self.service.levels,view.scale,self.level)
        for k in ctx.desired_keys(view,self.service.levels,self.level,self.ram):
            if len(self.pending)>=4: break
            if k in self.pending or self.ram.get(k) or self.failed.get(k,0)>time.monotonic(): continue
            self.pending.add(k)
            self.win.run('',lambda key=k:ctx.load_tile(self.service,self.cache,key,
                         self.opts.offline,self.opts.simulate),self.arrived,pool=self.win.tile_pool,
                         onerror=lambda key=k:self.pending.discard(key))

    def ready(self,result):
        self.service,self.cache,how=result
        self.win.log('CTX · '+how)
        self.update()

    def arrived(self,result):
        key,image,origin,_,error,_=result
        self.pending.discard(key)
        if image:
            self.ram.put(key,image)
            self.hits+=origin=='disk'
            self.live+=origin=='network'
            self.win.canvas.invalidate(tiles=True)
        else:
            self.failed[key]=time.monotonic()+(300 if origin=='missing' else 30)
            if error: self.win.log(f'CTX {key} · {error}',True)
        if not self.timer.isActive(): self.update()

    def snapshot(self,v):
        if not self.service or not self.active(): return None
        levels=self.service.levels
        view=im.ctx_view(v.x,v.y,v.z,v.w,v.h)
        z=ctx.choose_level(levels,view.scale,self.level)
        images={k:img for i in range(z+1) for k,_ in ctx.tiles_for(view,levels[i],i)
                if (img:=self.ram.get(k))}
        return (levels,z,images) if images else None


class Canvas(W.QWidget):
    def __init__(self,win,raster=None):
        super().__init__()
        self.win,self.raster=win,raster
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.OpenHandCursor)
        self.setMinimumSize(180,110)
        self.x=self.y=0.
        self.z=2.
        self.drag=self.frame=None
        self.revision=self.composition=self.hits=self.misses=self.peak=0
        self.cache_key=self.pending=self.pending_key=None
        self.running=self.dirty=False
        self.overlays=[]
        self.timer=C.QTimer(self,singleShot=True,interval=18)
        self.timer.timeout.connect(self.submit)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.menu)

    def view(self):
        return View(self.x,self.y,self.z,self.width(),self.height())

    def sample_view(self):
        if not self.raster: return self.view()
        dpr=self.devicePixelRatioF()
        return View(self.x,self.y,self.z*dpr,round(self.width()*dpr),round(self.height()*dpr))

    def event(self,e):
        if e.type()==C.QEvent.DevicePixelRatioChange and hasattr(self,'timer'):
            self.invalidate()
        return super().event(e)

    def hideEvent(self,e):
        self.frame=self.pending=None
        self.cache_key=None
        self.revision+=1
        super().hideEvent(e)

    def invalidate(self,tiles=False,stretch=False):
        if not stretch:
            self.revision+=1
            self.cache_key=None
        self.composition+=1
        self.dirty=True
        if not self.running and (not stretch or not self.timer.isActive()):
            self.timer.start(4 if stretch else 18)
        if not stretch: self.update()

    def submit(self):
        if self.running or not self.isVisible(): return
        win=self.win
        v=self.sample_view()
        stack=frozen_stack(win.stack)
        inspector=(self.raster,tuple(self.overlays) if win.actions['overlays'].isChecked() else ()) if self.raster else None
        path=win.screen_path
        if not inspector and path in stack.rasters:
            stack.screen_path=path
            k=stack.key(path)
            stack.settings={k:stack.settings[k],**stack.settings}
            stack.state(path).visible=True
            stack.context['Cached imagery']=True
        rasters=(self.raster,*inspector[1]) if inspector else stack.paint_order()
        def signature():
            return (self.revision,v,self.devicePixelRatioF(),tuple(stack.context.items()),
                    tuple((r.path,id(r),file_revision(r.path),tuple(stack.state(r.path).channels)) for r in rasters))
        key=signature()
        self.running=True
        self.dirty=False
        revision,composition=self.revision,self.composition
        cached=self.frame if self.cache_key==key else None
        if self.pending and self.pending_key==key: cached=self.pending
        self.pending=None
        if cached:
            self.hits+=1
            def work(): return cached.stretch(stack)
        else:
            self.misses+=1
            base=win.base if win.enabled('Viking basemap') else None
            tiles=win.tiles.snapshot(v) if not inspector else None
            records=win.footprints()
            def work(): return render(v,stack,base,tiles,records,inspector)

        def finish(result=None):
            self.running=False
            if result and revision==self.revision and self.isVisible() and v==self.sample_view():
                if key!=signature():
                    self.invalidate()
                    return
                if composition==self.composition:
                    self.frame=result
                    size=result.cache_bytes()
                    self.cache_key=key if size<=128*1024**2 and not result.errors else None
                    if self.cache_key: self.peak=max(self.peak,size)
                    for error in result.errors: win.log(error,True)
                    self.update()
                    if not self.raster: win.sync_view(result)
                elif result.cache_bytes()<=128*1024**2:
                    # Geometry is current. Recompose without displaying the stale stretch.
                    self.pending=result
                    self.pending_key=key
            if self.dirty: self.timer.start(0)
        win.run('',work,finish,pool=win.render_pool,onerror=finish)

    def navigate(self,x,y,z=None):
        self.x,self.y=(x,y) if self.raster else (im.wrap_lon(x),max(-90,min(90,y)))
        if z is not None: self.z=max(.005 if self.raster else .2,min(128 if self.raster else 2e6,z))
        self.invalidate()
        if not self.raster: self.win.tiles.timer.start()

    def fit(self,r=None):
        if self.raster:
            w,h=self.raster.width,self.raster.height
            self.navigate((w-1)/2,(h-1)/2,.95*min(self.width()/w,self.height()/h))
        elif r:
            l,b,t,u=r.bounds
            self.navigate(*r.centre,.87*min(self.width()/max(t-l,1e-12),self.height()/max(u-b,1e-12)))
        else:
            self.navigate(0,0,min(self.width()/360,self.height()/180))

    def xy(self,p):
        if self.raster:
            return self.x+(p.x()-self.width()/2)/self.z,self.y+(p.y()-self.height()/2)/self.z
        return self.view().at(p.x(),p.y())

    def geo(self,p):
        x,y=self.xy(p)
        if self.raster: return im.lonlat_at(self.raster.transform,self.raster.inverse,x,y)
        return x,y

    def zoom(self,factor,p=None):
        p=p or self.rect().center()
        a,b=self.xy(p)
        z=self.z*factor
        if not self.raster: z=max(min(self.width()/360,self.height()/180),z)
        ratio=self.z/z
        self.navigate(a+(self.x-a)*ratio if self.raster else a+im.wrap_lon(self.x-a)*ratio,
                      b+(self.y-b)*ratio,z)

    def resizeEvent(self,e):
        self.invalidate()
        if not self.raster and hasattr(self.win,'tiles'): self.win.tiles.timer.start()

    def showEvent(self,e):
        self.invalidate()

    def wheelEvent(self,e):
        self.zoom(1.4**(e.angleDelta().y()/120),e.position())

    def mousePressEvent(self,e):
        if e.button()==Qt.LeftButton:
            self.drag=(e.position(),self.x,self.y)
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self,e):
        p=e.position()
        if self.drag:
            start,x,y=self.drag
            delta=p-start
            self.navigate(x-delta.x()/self.z,y+delta.y()/self.z*(-1 if self.raster else 1))
        lon,lat=self.geo(QPointF(math.floor(p.x())+.5,math.floor(p.y())+.5))
        r,dn,exact=self.hit(p)
        source='Background'
        if not r and self.raster and self.raster.multiband and self.frame and self.frame.view==self.sample_view():
            # Inspector only. A masked RGB pixel still has inspectable native bands.
            from marsexplorer.imagery.bands import details
            x,y=int(p.x()*self.devicePixelRatioF()),int(p.y()*self.devicePixelRatioF())
            for layer,l,b,t,d,data,exact in self.frame.samples:
                if layer is self.raster and l<=x<b and t<=y<d:
                    r,dn=layer,details(layer,data[:,y-t,x-l])
                    break
        if r:
            quality='overview DN' if r.overview else 'DN' if exact else 'sampled DN'
            if r.multiband:
                col,row=im.pixel_xy(r.transform,r.forward,lon,lat)
                values='  '.join(str(v['name'])+' '+(str(v['stored']) if v['valid'] else str(v['stored'])+' invalid')+
                    (' '+v['special'] if v['special'] else '')+(' '+v['unit'] if v['unit'] else '') for v in dn)
                ix,iy=math.floor(col+.5),math.floor(row+.5)
                meta=getattr(r,'optical',{})
                origin=meta.get('window')
                coord=f'({ix}, {iy})'
                if origin and meta['kind']=='Native crop':
                    coord+=f' source ({ix+origin[0]}, {iy+origin[1]})'
                source=f'{r.product} · {quality} · {coord} · {values}'
            else:
                source=f'{r.product}  ·  {r.res:.4g} m/px  ·  {quality} {dn:g}'
            if hasattr(r,'ctx') and dn==0: source+=' · zero, possible padding'
        elif self.frame and self.frame.view==self.view() and not self.raster:
            source='Viking' if self.win.base is not None and self.win.enabled('Viking basemap') else source
            if self.frame.source and self.rect().contains(p.toPoint()):
                n=self.frame.source.getpixel((int(p.x()),int(p.y())))
                if n: source=f'CTX mosaic  ·  {self.win.tiles.service.levels[n-1].mpp:.4g} m/px'
        scale=(f'{self.z*self.devicePixelRatioF():.3g} physical px/stored px' if self.raster else
               f'{im.MAP_METRES_PER_DEGREE/self.z:.4g} m/logical px (equator)'+
               (f' · ≈ {self.z/r.one_zoom:.3g}×' if r else ''))
        self.win.readout.setToolTip(source)
        self.win.readout.setText(f'{abs(lat):.6f}° {"S" if lat<0 else "N"}   {lon%360:.6f}° E     |     {source}     |     {scale}')

    def hit(self,p):
        if self.frame and self.frame.view==self.sample_view():
            dpr=self.devicePixelRatioF() if self.raster else 1
            return self.frame.pixel(p.x()*dpr,p.y()*dpr)
        return None,None,False

    def mouseReleaseEvent(self,e):
        if not self.drag: return
        p=e.position()
        start,_,_=self.drag
        self.drag=None
        self.setCursor(Qt.OpenHandCursor)
        if (p-start).manhattanLength()>4: return
        if not self.raster:
            for pos,record in reversed(getattr(self,'points',[])):
                if (p-pos).manhattanLength()<8:
                    if self.win.site and self.win.site.id==record['candidate_id']: return
                    menu=W.QMenu(self)
                    menu.addAction('Open investigation · '+record['candidate_id'],
                                   lambda:self.win.open_site(record))
                    menu.exec(self.mapToGlobal(p.toPoint()))
                    return
            for key,line in getattr(self,'lines',[]):
                stroker=G.QPainterPathStroker()
                stroker.setWidth(6)
                if stroker.createStroke(line).contains(p):
                    self.win.pick_product(key)
                    return
        r,_,_=self.hit(p)
        if r: self.win.select_layer(r.path)

    def menu(self,p):
        lon,lat=self.geo(QPointF(math.floor(p.x())+.5,math.floor(p.y())+.5))
        if abs(lat)>90: return
        r,_,_=self.hit(p)
        self.win.point_menu((im.wrap_lon(lon),lat),r,self.mapToGlobal(p))

    def paintEvent(self,event):
        painter=G.QPainter(self)
        try:
            painter.fillRect(self.rect(),G.QColor('#20252c'))
            v=self.view()
            if self.frame:
                f=self.frame.view
                ratio=v.z/f.z
                dx=f.x-v.x if self.raster else im.wrap_lon(f.x-v.x)
                dy=(f.y-v.y) if self.raster else (v.y-f.y)
                dest=QRectF((v.w-f.w*ratio)/2+dx*v.z,(v.h-f.h*ratio)/2+dy*v.z,
                            f.w*ratio,f.h*ratio)
                painter.setRenderHint(G.QPainter.SmoothPixmapTransform,False)
                painter.drawImage(dest,self.frame.image)
            self.decorate(painter,v)
        finally: painter.end()

    def decorate(self,p,v):
        win=self.win
        self.points,self.lines=[],[]
        def label(x,y,text,color='#f2f5fa'):
            p.setPen(G.QColor(color))
            rect=QRectF(x,y,p.fontMetrics().horizontalAdvance(text)+10,20)
            p.fillRect(rect,G.QColor(8,13,19,195))
            p.drawText(rect,Qt.AlignCenter,text)
        def marker(pos,color,text):
            if not self.rect().adjusted(-10,-10,10,10).contains(pos.toPoint()): return
            p.setPen(G.QPen(G.QColor('#111722'),4))
            p.drawEllipse(pos,6,6)
            p.setPen(G.QPen(G.QColor(color),2))
            p.drawEllipse(pos,6,6)
            p.drawLine(pos-QPointF(11,0),pos+QPointF(11,0))
            p.drawLine(pos-QPointF(0,11),pos+QPointF(0,11))
            label(pos.x()+12,pos.y()-20,text,color)
        def screen(location):
            if not self.raster: return v.screen(*location)
            x,y=im.pixel_xy(self.raster.transform,self.raster.forward,*location)
            return QPointF(v.w/2+(x-v.x)*v.z,v.h/2+(y-v.y)*v.z)
        if not self.raster:
            if win.enabled('Coordinate grid'):
                step=im.grid_step(v.z)
                for lon in im.grid_ticks(v.x-v.w/(2*v.z),v.x+v.w/(2*v.z),step):
                    x=v.screen(lon,v.y).x()
                    p.setPen(G.QColor(230,240,255,48)); p.drawLine(int(x),0,int(x),v.h)
                    if x>65 and x<v.w-85: label(x+2,0,im.degree_label(lon,step,True))
                for lat in im.grid_ticks(max(-90,v.y-v.h/(2*v.z)),min(90,v.y+v.h/(2*v.z)),step):
                    y=v.screen(v.x,lat).y()
                    p.setPen(G.QColor(230,240,255,48)); p.drawLine(0,int(y),v.w,int(y))
                    if 10<y<v.h-45: label(0,y,im.degree_label(lat,step))
            if self.frame and self.frame.view==v:
                for key,color,coords in self.frame.footprints:
                    path=G.QPainterPath(QPointF(*coords[:2]))
                    for i in range(2,len(coords),2): path.lineTo(*coords[i:i+2])
                    p.setPen(G.QPen(G.QColor('#ff87cb' if key in win.chosen else color),2,Qt.DashLine))
                    p.drawPath(path)
                    self.lines.append((key,path))
                for path,coords in sorted(self.frame.outlines,key=lambda q:(q[0]==win.stack.selected,q[0] in win.stack.related)):
                    if path not in win.stack.rasters: continue
                    visible=win.stack.state(path).visible
                    color=win.stack.outline(path)
                    if not color and not (visible and win.enabled('Image outlines')): continue
                    poly=G.QPolygonF([QPointF(x,y) for x,y in coords])
                    p.setPen(G.QPen(G.QColor(color or '#73c5db'),2 if color else 1,
                                    Qt.SolidLine if visible and color else Qt.DashLine))
                    if poly.boundingRect().width()<6: p.drawEllipse(poly.boundingRect().center(),4,4)
                    else: p.drawPolyline(poly)
            if win.enabled('Catalogue points'):
                for rec in win.filtered:
                    pos=screen(im.coordinates(rec))
                    if self.rect().contains(pos.toPoint()):
                        self.points.append((pos,rec))
                        p.setPen(G.QPen(G.QColor('#65d4ff'),1.5)); p.drawEllipse(pos,3,3)
                        if win.enabled('Candidate labels'): label(pos.x()+6,pos.y(),rec['candidate_id'])
            if win.enabled('Scale bar') and v.w>200:
                length,size,vertical=im.scale_geometry(v.z,v.y,v.w,v.h)
                a=QPointF(24,v.h-24)
                b=a+(QPointF(0,-size) if vertical else QPointF(size,0))
                for c,width in [('#0c1118',6),('#ffffff',2)]:
                    p.setPen(G.QPen(G.QColor(c),width)); p.drawLine(a,b)
                label(30,v.h-49,f'{length/1000:g} km' if length>=1000 else f'{length:g} m')
        if win.site:
            marker(screen(win.site.original),'#ffda52',win.site.id)
            if win.site.reference: marker(screen(win.site.reference),'#c8a7ff','Reference')
        if win.point: marker(screen(win.point),'#79ff91','Map point')
