"""Shared Mars geometry, HiRISE retrieval, native sampling and CTX composition."""
import csv
from datetime import datetime, timezone
import math
from marsexplorer import paths
from pathlib import Path
import re
import shutil
import tempfile
from marsexplorer.core.model import Resource

ROOT = paths.workspace()
API = 'https://stac.astrogeology.usgs.gov/api/'
COLLECTION = 'mro_hirise_uncontrolled_observations'


def load_catalogue(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def coordinates(record):
    return float(record['longitude_signed']), float(record['latitude_north'])


def boxes(lon, lat, size):
    dy = (size/2+500)/59160
    dx = min(180, dy/max(0.001, math.cos(math.radians(lat))))
    a,b = max(-90,lat-dy), min(90,lat+dy)
    if dx>=180: return [[-180,a,180,b]]
    if lon-dx < -180:
        return [[-180,a,lon+dx,b],[lon-dx+360,a,180,b]]
    if lon+dx > 180:
        return [[lon-dx,a,180,b],[-180,a,lon+dx-360,b]]
    return [[lon-dx,a,lon+dx,b]]


class CentricTransform:
    """Wrap projected CTX transforms whose geographic latitude is planetographic."""
    def __init__(self, tx, ratio, inverse):
        self.tx,self.ratio,self.inverse=tx,ratio,inverse

    def latitude(self,lat):
        import numpy as np
        a=np.deg2rad(lat)
        return np.rad2deg(np.arctan2(self.ratio*np.sin(a),np.cos(a)))

    def transform(self,x,y):
        if self.inverse:
            lon,graphic=self.tx.transform(x,y)
            return lon,self.latitude(graphic)
        return self.tx.transform(x,self.latitude(y))


def transforms(crs,centric=False):
    from pyproj import CRS, Transformer
    crs = CRS.from_user_input(crs)
    forward=Transformer.from_crs(crs.geodetic_crs, crs, always_xy=True)
    inverse=Transformer.from_crs(crs, crs.geodetic_crs, always_xy=True)
    if centric:
        e=crs.geodetic_crs.ellipsoid
        ratio=(e.semi_major_metre/e.semi_minor_metre)**2
        if ratio!=1:
            return CentricTransform(forward,ratio,False),CentricTransform(inverse,1/ratio,True)
    return forward,inverse


def pixel_xy(transform, forward, lon, lat):
    x,y = forward.transform(lon,lat)
    col,row = ~transform * (x,y)
    return col-.5,row-.5  # matplotlib imshow centres are integer coordinates


def lonlat_at(transform, inverse, col, row):
    x,y = transform * (col+.5,row+.5)
    lon,lat = inverse.transform(x,y)
    return (lon+180)%360-180, lat


def stretch(data):
    import numpy as np
    valid = data.compressed()
    if not valid.size:
        raise ValueError('No valid pixels')
    lo,hi = np.percentile(valid,[1,99]); hi=max(hi,lo+1)
    gray = np.clip((data.astype('float32').filled(lo)-lo)*255/(hi-lo),0,255).astype('uint8')
    return gray, float(lo), float(hi)


def labelled_png(gray, path, transform, crs, candidate, records):
    """Separate display copy; never modify raw PNG or TIFF."""
    from PIL import Image, ImageDraw, ImageFont
    import math
    image = Image.fromarray(gray).convert('RGB')
    d = ImageDraw.Draw(image)
    w,h = image.size
    try:
        font = ImageFont.truetype('DejaVuSans.ttf', max(14,round(min(w,h)/90)))
    except OSError:
        font = ImageFont.load_default()
    forward,_ = transforms(crs)
    arm = max(12,round(min(w,h)/100))
    for r in records:
        lon,lat=coordinates(r)
        col,row=pixel_xy(transform,forward,lon,lat)
        if not (0<=col<w and 0<=row<h): continue
        main=r['candidate_id']==candidate
        color='#ffcf40' if main else '#52e4ff'
        line=max(2,arm//8)
        d.line((col-arm,row,col-arm/3,row),fill=color,width=line)
        d.line((col+arm/3,row,col+arm,row),fill=color,width=line)
        d.line((col,row-arm,col,row-arm/3),fill=color,width=line)
        d.line((col,row+arm/3,col,row+arm),fill=color,width=line)
        d.text((col+arm+3,row+arm),r['candidate_id'],fill=color,font=font,stroke_width=2,stroke_fill='black')
    # Bar uses projected metres, not a geodesic distance.
    px=math.hypot(transform.a,transform.d)
    target=w*px/5
    base=10**math.floor(math.log10(target))
    metres=max(v*base for v in (.1,.2,.5,1,2,5) if v*base<=target)
    length=metres/px
    margin=max(20,arm); y=h-2*margin; x=margin
    d.line((x,y,x+length,y),fill='white',width=max(3,arm//5))
    for xx in (x,x+length): d.line((xx,y-arm/3,xx,y+arm/3),fill='white',width=3)
    d.text((x,y-arm*1.5),f'{metres:g} m (map)',fill='white',font=font,stroke_width=2,stroke_fill='black')
    image.save(path)


def native_window(src,centre,size,require_centre=False):
    """Common projected crop, clipped at the stored grid boundary."""
    from rasterio.windows import Window
    x,y=transforms(src.crs)[0].transform(*centre)
    if not all(map(math.isfinite,(x,y))):raise ValueError('Invalid projected coordinates')
    row,col=src.index(x,y)
    if require_centre and not (0<=col<src.width and 0<=row<src.height):
        raise ValueError('Centre outside raster. Try a full overview.')
    hx,hy=(math.ceil(size/2/abs(s)) for s in src.res)
    l,r=max(0,col-hx),min(src.width,col+hx)
    t,b=max(0,row-hy),min(src.height,row+hy)
    if l>=r or t>=b:return None
    return Window(l,t,r-l,b-t)


def fetch(item, centre, size, output, overview, max_side, candidate, records, *, opener=None):
    import numpy as np
    import rasterio
    from rasterio.windows import Window
    from rasterio.enums import Resampling
    from affine import Affine
    from PIL import Image
    href=item.assets['image'].href
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', AWS_NO_SIGN_REQUEST='YES', CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif,.tiff'):
        with (rasterio.open('observation.tif',driver='GTiff',opener=opener) if opener else rasterio.open(href)) as src:
            forward,_=transforms(src.crs)
            x,y=forward.transform(*centre)
            if not all(map(math.isfinite,(x,y))): raise ValueError('Invalid projected coordinates')
            row,col=src.index(x,y)
            if overview:
                ratio=min(1,max_side/max(src.width,src.height))
                w,h=max(1,round(src.width*ratio)),max(1,round(src.height*ratio))
                # GDAL can use stored COG overviews, limiting transfer volume.
                data=src.read(1,out_shape=(h,w),masked=True,resampling=Resampling.average)
                transform=src.transform*Affine.scale(src.width/w,src.height/h)
            else:
                win=native_window(src,centre,size)
                if win is None:
                    print('  No raster overlap'); return None
                if opener and win.width*win.height>36_000_000:raise ValueError('RED window exceeds 36 megapixels')
                data=src.read(1,window=win,masked=True)
                transform=src.window_transform(win)
            if not data.count(): print('  No valid pixels'); return None
            gray,lo,hi=stretch(data)
            stem=item.id+('_overview' if overview else '')
            tif=output/(stem+'.tif'); png=output/(stem+'.png')
            marked=output/(stem+'_marked.png')
            profile=dict(driver='GTiff',height=data.shape[0],width=data.shape[1],count=1,dtype=src.dtypes[0],crs=src.crs,transform=transform,nodata=src.nodata,compress='deflate')
            with rasterio.open(tif,'w',**profile) as dst:
                dst.write(data.filled(src.nodata if src.nodata is not None else 0),1)
                dst.write_mask((~np.ma.getmaskarray(data)).astype('uint8')*255)
                dst.scales=(src.scales[0],); dst.offsets=(src.offsets[0],)
                dst.update_tags(source_url=href,product_id=item.id,preview_only=str(overview),source_x_m=str(src.res[0]),source_y_m=str(src.res[1]))
            if opener:return tif
            Image.fromarray(gray).save(png)
            labelled_png(gray,marked,transform,src.crs,candidate['candidate_id'],records if any(r['candidate_id']==candidate['candidate_id'] for r in records) else [candidate,*records])
            c,r=pixel_xy(transform,forward,*coordinates(candidate))
            ci,ri=math.floor(c+.5),math.floor(r+.5)
            point_valid=bool(0<=ci<data.shape[1] and 0<=ri<data.shape[0] and not np.ma.getmaskarray(data)[ri,ci])
            dx,dy=math.hypot(transform.a,transform.d),math.hypot(transform.b,transform.e)
            print(f'  {data.shape[1]} x {data.shape[0]} pixels; {dx:.4f}, {dy:.4f} map m/pixel; source {src.res}')
            print(f'  Catalogue position (column,row): {c:.1f}, {r:.1f}; valid: {point_valid}; stretch {lo:g} to {hi:g}')
            return dict(product_id=item.id,source_url=href,tif=str(tif),png=str(png),marked_png=str(marked),overview=overview,source_x_m=src.res[0],source_y_m=src.res[1],pixel_x_m=dx,pixel_y_m=dy,width=data.shape[1],height=data.shape[0],candidate_column=c,candidate_row=r,candidate_pixel_valid=point_valid,centre_lon=centre[0],centre_lat=centre[1],stretch_min=lo,stretch_max=hi)


def viewport_gray(values, invalid, cx, cy, zoom, width, height, lo, hi):
    """Render only visible screen pixels, nearest-neighbour; source pixel centres are integers."""
    import numpy as np
    xs=np.floor(cx+(np.arange(width)+.5-width/2)/zoom+.5).astype('int64')
    ys=np.floor(cy+(np.arange(height)+.5-height/2)/zoom+.5).astype('int64')
    valid_x=(xs>=0)&(xs<values.shape[1]); valid_y=(ys>=0)&(ys<values.shape[0])
    ix=np.flatnonzero(valid_x); iy=np.flatnonzero(valid_y)
    result=np.full((height,width),30,dtype='uint8')
    if ix.size and iy.size:
        src=np.ix_(ys[iy],xs[ix]); dest=np.ix_(iy,ix)
        sample=values[src].astype('float32')
        g=np.clip((sample-lo)*(255/max(hi-lo,1e-6)),0,255).astype('uint8')
        g[invalid[src]]=30
        result[dest]=g
    return result


def raster_identity(src, path):
    _,pid,kind,issue=Resource.provenance(path,src.tags())
    return (None if issue else pid),kind=='Overview'


def compatible_crops(base_path, paths):
    """Only finer rasters from the identical observation on the same north-up CRS."""
    import rasterio
    from rasterio.coords import disjoint_bounds
    out=[]
    with rasterio.open(base_path) as base:
        product,overview=raster_identity(base,base_path)
        if not product or not overview or not base.crs or base.transform.b or base.transform.d or base.transform.a<=0 or base.transform.e>=0:
            return out
        for path in paths:
            if path.resolve()==base_path.resolve(): continue
            try:
                with rasterio.open(path) as src:
                    ident,preview=raster_identity(src,path)
                    if (ident!=product or preview or Resource.provenance(path,src.tags())[2]!='Native crop' or src.crs!=base.crs or src.transform.b or src.transform.d
                        or src.transform.a<=0 or src.transform.e>=0 or src.res[0]>=base.res[0]
                        or src.res[1]>=base.res[1] or disjoint_bounds(base.bounds,src.bounds)):
                        continue
                    out.append((path,src.res[0]*src.res[1]))
            except (OSError,ValueError,rasterio.errors.RasterioError): continue
    # Coarser first, finer last; equal resolution uses newer crop last.
    return [p for p,_ in sorted(out,key=lambda q:(-q[1],q[0].stat().st_mtime,str(q[0])))]


def overlay_samples(src, base_transform, cx, cy, zoom, width, height, band=None):
    """Map screen pixel centres into a same-CRS, north-up source crop.
    Read only the relevant part; decimate using GDAL when zoomed out.
    Return destination rectangle and masked samples, or None.
    """
    import numpy as np
    from rasterio.windows import Window
    from rasterio.enums import Resampling
    if band is None and src.count>1:
        from .bands import masked
        planes=[]
        for i in src.indexes:
            result=overlay_samples(src,base_transform,cx,cy,zoom,width,height,i)
            if result is None:return None
            region,data=result
            planes.append(data)
        return region,masked(np.ma.stack(planes))
    t=src.transform
    x= (base_transform.c+base_transform.a*(cx+(np.arange(width)+.5-width/2)/zoom+.5)-t.c)/t.a
    y= (base_transform.f+base_transform.e*(cy+(np.arange(height)+.5-height/2)/zoom+.5)-t.f)/t.e
    ix=np.flatnonzero((x>=0)&(x<src.width)); iy=np.flatnonzero((y>=0)&(y<src.height))
    if not ix.size or not iy.size: return None
    xx=x[ix]; yy=y[iy]; sx=base_transform.a/t.a/zoom; sy=base_transform.e/t.e/zoom
    # A bounded integer read gives exactly the required source pixels when
    # zoomed in. At overview scales use a floating GDAL sampling window for
    # the interior and handle edge samples separately via clipping.
    cols=np.floor(xx).astype(int); rows=np.floor(yy).astype(int)
    l,r=cols.min(),cols.max()+1; top,bot=rows.min(),rows.max()+1
    if (r-l)*(bot-top)<=max(2_000_000,4*len(ix)*len(iy)):
        a=src.read(band or 1,window=Window(l,top,r-l,bot-top),masked=True)
        data=a[np.ix_(rows-top,cols-l)]
    else:
        # Read in strips, aligning sample centres exactly. The float window
        # may extend half a screen pixel past a crop edge; clip edge samples
        # to separate one-pixel strips so no boundless resampling is needed.
        data=np.ma.masked_all((len(iy),len(ix)),dtype=src.dtypes[0])
        def groups(v,step,limit):
            good=np.flatnonzero((v-step/2>=0)&(v+step/2<=limit))
            if good.size:
                a,b=good[0],good[-1]+1
                return [(i,i+1,float(math.floor(v[i])),1.) for i in range(a)]+[(a,b,float(v[a]-step/2),float((b-a)*step))]+[(i,i+1,float(math.floor(v[i])),1.) for i in range(b,len(v))]
            return [(i,i+1,float(math.floor(v[i])),1.) for i in range(len(v))]
        for a,b,x0,ww in groups(xx,sx,src.width):
            for c,d,y0,hh in groups(yy,sy,src.height):
                data[c:d,a:b]=src.read(band or 1,window=Window(x0,y0,ww,hh),out_shape=(d-c,b-a),masked=True,resampling=Resampling.nearest)
    return (slice(iy[0],iy[-1]+1),slice(ix[0],ix[-1]+1)),data


def discover(centre, size=1500, observation=None, report=None, radius_m=None):
    """Search the archive; optional diagnostic lines report raw and retained counts.

    radius_m is a half-width in map metres (not a strict circular distance).
    The original search uses half crop width plus 500 m.
    """
    from pystac_client import Client
    def log(message):
        print(message, flush=True)
        if report is not None: report.append(message)
    client=Client.open(API)
    if observation:
        product=re.sub(r'_RED$','',observation.upper())+'_RED'
        queries=[dict(ids=[product])]
    else:
        search_size=size if radius_m is None else 2*(radius_m-500)
        queries=[dict(bbox=b) for b in boxes(*centre,search_size)]
    items={}
    for q in queries:
        log(f'STAC query: {q}')
        raw=list(client.search(collections=[COLLECTION],**q).items())
        red=[i for i in raw if i.id.upper().endswith('_RED') and 'image' in i.assets]
        log(f'  Archive returned {len(raw)} item(s); {len(red)} usable RED product(s).')
        items.update({i.id:i for i in red})
    def order(i):
        try: g=float(i.properties.get('gsd') or math.inf)
        except (ValueError,TypeError): g=math.inf
        return g,i.id
    result=sorted(items.values(),key=order)
    if result: log('  RED IDs: '+', '.join(i.id for i in result))
    return result


def location_search(centre, size=1500, observation=None):
    """Keep standard v4 query; if empty, widen to a 5 km half-width."""
    report=[]
    radius=size/2+500
    message=f'Search centre: lat {centre[1]:.7f}, signed east lon {centre[0]:.7f}'
    print(message,flush=True); report.append(message)
    items=discover(centre,size=size,observation=observation,report=report)
    widened=False
    if not items and not observation:
        widened=True; radius=max(radius,5000)
        message=f'No usable RED products in initial window; retrying with ±{radius:g} m half-width.'
        print(message,flush=True); report.append(message)
        items=discover(centre,size=size,report=report,radius_m=radius)
    return items,report,radius,widened


def cached_fetch(item, candidate, records, centre, size, overview, max_side, base=ROOT):
    """Use request-specific folders; publish only complete, successful downloads."""
    product=item.id
    if not re.fullmatch(r'[A-Za-z0-9_-]+',product): raise ValueError('Invalid product ID')
    if overview: key=f'overview_{max_side}_{product}'
    else: key=f'crop_{size:g}m_{centre[1]:.7f}_{centre[0]:.7f}_{product}'
    parent=base/'crops_v4'/candidate['candidate_id']; parent.mkdir(parents=True,exist_ok=True)
    folder=parent/key
    tif=folder/(product+('_overview' if overview else '')+'.tif')
    if tif.is_file() and (folder/'manifest.csv').is_file():
        import rasterio
        try:
            with rasterio.open(tif) as src:
                if src.width and src.height: return tif,True
        except Exception: pass
    staging=Path(tempfile.mkdtemp(prefix='.partial_',dir=parent))
    try:
        result=fetch(item,centre,size,staging,overview,max_side,candidate,records)
        if result is None: raise ValueError('No valid raster data in requested crop; try an overview or another observation.')
        for key2 in ('tif','png','marked_png'):
            result[key2]=str(folder/Path(result[key2]).name)
        with open(staging/'manifest.csv','w',newline='',encoding='utf-8') as f:
            writer=csv.DictWriter(f,fieldnames=list(result)); writer.writeheader(); writer.writerow(result)
        if folder.exists():
            # Keep an incomplete older folder rather than overwrite its contents.
            folder.rename(folder.with_name(folder.name+'.old_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')))
        staging.rename(folder)
        return tif,False
    finally:
        if staging.exists(): shutil.rmtree(staging,ignore_errors=True)


def local_images(candidate_id, base=ROOT):
    out=[]
    for name in CACHE_NAMES:
        folder=base/name/candidate_id
        if folder.exists():
            out.extend(p for p in folder.rglob('*.tif') if not any(part.startswith('.partial_') for part in p.parts) and p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(folder.resolve()))
    return sorted(out,key=lambda p:(-p.stat().st_mtime,str(p)))


CACHE_NAMES=('crops_v4','crops_v3','crops_v2','crops')

def cache_files(path, base=ROOT):
    """Only exact companions of a selected cache TIFF; never follow symlinks outside cache."""
    path=Path(path)
    if path.suffix.lower()!='.tif' or not path.is_file(): raise ValueError('Select an existing cached TIFF.')
    relative=path.resolve().relative_to(base.resolve())
    if len(relative.parts)<3 or relative.parts[0] not in CACHE_NAMES or path.is_symlink():
        raise ValueError('File is outside managed cache.')
    options=[path,path.with_suffix('.png'),path.with_name(path.stem+'_marked.png'),
             Path(str(path)+'.msk'),Path(str(path)+'.aux.xml'),Path(str(path)+'.ovr')]
    return [p for p in options if p.is_file() and not p.is_symlink() and p.resolve().parent==path.resolve().parent]


def free_location(lat,lon):
    lat,lon=float(lat),float(lon)
    if not math.isfinite(lat) or not math.isfinite(lon) or not -90<=lat<=90 or not -180<=lon<=360:
        raise ValueError('Latitude must be −90 to 90; east longitude −180 to 360 degrees.')
    lat=round(lat,7); lon=round((lon+180)%360-180,7)
    if lon>=180: lon=-180.
    if lat==0: lat=0.
    if lon==0: lon=0.
    ident=f'LOC_{lat:+.7f}_{lon:+.7f}'
    return dict(candidate_id=ident,latitude_north=str(lat),longitude_signed=str(lon),longitude_east=str(lon%360),type='Free location',priority='—',comment='User-defined search point; not a catalogue entry.')


# Global context viewer. Geographic coordinates are planetocentric degrees,
# displayed in a simple cylindrical map. Never interpret screen degrees as
# precise ground distances away from the equator.
MAP_METRES_PER_DEGREE=math.pi*3396190/180
def nice_floor(value):
    """Largest 1, 2 or 5 times a power of ten not exceeding value."""
    if not math.isfinite(value) or value <= 0: raise ValueError('Positive finite scale required')
    base=10**math.floor(math.log10(value))
    return max(k*base for k in (.1,.2,.5,1,2,5) if k*base<=value)


def grid_step(z):
    """Choose angular spacing near 120 screen pixels; use conventional large intervals."""
    target=120/z
    if target>=1:
        return min((1,2,5,10,15,20,30,45,60,90,120,180),key=lambda x:abs(math.log(x/target)))
    base=10**math.floor(math.log10(target))
    return min((base,2*base,5*base,10*base),key=lambda x:abs(math.log(x/target)))


def grid_ticks(lo,hi,step):
    return (i*step for i in range(math.ceil(lo/step-1e-9),math.floor(hi/step+1e-9)+1))


def degree_label(value,step,longitude=False):
    digits=max(0,-math.floor(math.log10(step)+1e-10))
    if longitude:
        value=round(value%360,digits)%360
        return f'{value:.{digits}f}°E'
    value=round(value,digits)
    return f'{abs(value):.{digits}f}°'+('N' if value>0 else 'S' if value<0 else '')


def scale_geometry(z,latitude,w,h):
    """Spherical Mars distance along central parallel; near poles use N-S scale."""
    cosine=max(0.,math.cos(math.radians(latitude)))
    vertical=cosine<0.1
    mpp=MAP_METRES_PER_DEGREE/z*(1 if vertical else cosine)
    pixels=max(1.,min(150.,(h if vertical else w)*.20))
    length=nice_floor(pixels*mpp)
    return length,length/mpp,vertical


BASEMAP_URL='https://trek.nasa.gov/tiles/Mars/EQ/Mars_Viking_MDIM21_ClrMosaic_global_232m/1.0.0/default/default028mm/{z}/{y}/{x}.jpg'


def all_cached(base=ROOT):
    out=[]
    for name in CACHE_NAMES:
        folder=base/name
        if not folder.is_dir(): continue
        for p in folder.rglob('*.tif'):
            if not any(part.startswith('.partial_') for part in p.parts) and p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(folder.resolve()): out.append(p)
    return sorted(set(out),key=str)


def fetch_context_map(path, level=2):
    """Assemble a small global Viking mosaic from NASA Trek EQ tiles.
    Write only a complete mosaic; network failure leaves the graticule usable.
    """
    from urllib.request import urlopen, Request
    from io import BytesIO
    from concurrent.futures import ThreadPoolExecutor
    from PIL import Image
    nx,ny=2**(level+1),2**level
    def tile(xy):
        x,y=xy
        url=BASEMAP_URL.format(z=level,x=x,y=y)
        with urlopen(Request(url,headers={'User-Agent':'MarsCaveExplorer/4.3'}),timeout=20) as response:
            raw=response.read(3_000_000)
        with Image.open(BytesIO(raw)) as image:
            im=image.convert('RGB')
        if im.size!=(256,256): raise ValueError(f'Unexpected tile size {im.size} at {x},{y}')
        return x,y,im
    mosaic=Image.new('RGB',(256*nx,256*ny))
    with ThreadPoolExecutor(max_workers=4) as pool:
        for x,y,im in pool.map(tile,[(x,y) for y in range(ny) for x in range(nx)]): mosaic.paste(im,(256*x,256*y))
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp'); mosaic.save(tmp,format='PNG'); tmp.replace(path)
    return path


def wrap_lon(lon): return (lon+180)%360-180


class MapRaster:
    """Metadata only; local rasters are opened briefly for viewport reads."""
    def __init__(self,path,centric=False):
        import numpy as np
        import rasterio
        self.path=Path(path)
        with rasterio.open(path) as src:
            if not src.crs: raise ValueError('Raster has no CRS')
            from .bands import describe
            describe(self,src)
            self.tags=src.tags()
            self.product,self.overview=raster_identity(src,path)
            if not self.product: self.product='Unverified'
            self.forward,self.inverse=transforms(src.crs,centric)
            self.transform=src.transform; self.width=src.width; self.height=src.height
            self.res=max(src.res); self.mtime=path.stat().st_mtime
            # Densify all four edges; useful for non-equatorial projections.
            a=np.linspace(0,1,65); c=np.r_[a*src.width,np.full(65,src.width),(1-a)*src.width,np.zeros(65)]; r=np.r_[np.zeros(65),a*src.height,np.full(65,src.height),(1-a)*src.height]
            x,y=src.transform*(c,r); lon,lat=self.inverse.transform(x,y)
            x0,y0=src.transform*(src.width/2,src.height/2); lon0,lat0=self.inverse.transform(x0,y0)
            lon=lon0+(np.asarray(lon)-lon0+180)%360-180; lat=np.asarray(lat)
            if not np.all(np.isfinite(lon)) or not np.all(np.isfinite(lat)): raise ValueError('Nonfinite raster footprint')
            self.lon=lon; self.lat=lat; self.centre=(wrap_lon(lon0),lat0)
            self.bounds=(float(lon.min()),float(lat.min()),float(lon.max()),float(lat.max()))
            # Approximate degrees per raster pixel for fit and 1:1 zoom.
            # At high latitudes the two geographic axes have different scale.
            xx,yy=src.transform*(src.width/2+1,src.height/2); ll,bb=self.inverse.transform(xx,yy)
            xxx,yyy=src.transform*(src.width/2,src.height/2+1); lll,bbb=self.inverse.transform(xxx,yyy)
            self.deg_pixel=max(math.hypot(wrap_lon(ll-lon0),bb-lat0),math.hypot(wrap_lon(lll-lon0),bbb-lat0),1e-10)
            self.one_zoom=1/min(max(math.hypot(wrap_lon(ll-lon0),bb-lat0),1e-10),max(math.hypot(wrap_lon(lll-lon0),bbb-lat0),1e-10))
            self.lo=self.hi=None
        # Most cache generations already store the percentile stretch in the
        # manifest. Avoid reading every large image when indexing the cache.
        manifest=self.path.parent/'manifest.csv'
        try:
            with manifest.open(encoding='utf-8-sig',newline='') as f:
                for row in csv.DictReader(f):
                    if row.get('product_id')==self.product and row.get('stretch_min') and row.get('stretch_max'):
                        lo,hi=float(row['stretch_min']),float(row['stretch_max'])
                        if math.isfinite(lo) and math.isfinite(hi) and hi>lo: self.lo,self.hi=lo,hi; break
        except (OSError,ValueError): pass

    def contrast(self):
        if self.lo is None:
            import numpy as np
            import rasterio
            with rasterio.open(self.path) as src:
                sample=src.read(1,out_shape=(min(400,src.height),min(400,src.width)),masked=True).compressed()
            sample=sample[np.isfinite(sample)]
            self.lo,self.hi=map(float,np.percentile(sample,[1,99])) if sample.size else (0.,1023.)
            self.hi=max(self.hi,self.lo+1)
        return self.lo,self.hi

    def footprints(self,cx):
        """Copies adjacent to the centre; works across the longitude seam."""
        mid=(self.bounds[0]+self.bounds[2])/2
        shift=360*round((cx-mid)/360)
        for q in (shift-360,shift,shift+360): yield self.lon+q,self.lat


def row_edges(layer,src):
    """Optional map-only heuristic. Keep interior zeros and every stored pixel intact."""
    import numpy as np
    from rasterio.windows import Window
    if not hasattr(layer,'edges'):
        if src.width>100000 or src.height>1000000: raise ValueError('Unsupported row mask dimensions')
        left=np.empty(src.height,dtype=int)
        right=np.empty_like(left)
        step=max(1,min(256,2000000//src.width))
        for y in range(0,src.height,step):
            n=min(step,src.height-y)
            nonzero=src.read(1,window=Window(0,y,src.width,n))!=0
            left[y:y+n]=np.argmax(nonzero,axis=1)
            right[y:y+n]=np.where(nonzero.any(axis=1),src.width-np.argmax(nonzero[:,::-1],axis=1),0)
        layer.edges=left,right
    return layer.edges


def map_sample(layer,lon,lat,hide_edges=False):
    """Sample a screen subrectangle in geographic coordinates. Exact nearest
    source pixels for small windows; bounded nearest-neighbour decimation for
    zoomed-out views only. Mask all points outside the raster and NoData.
    """
    import numpy as np
    import rasterio
    from rasterio.windows import Window
    from rasterio.enums import Resampling
    if getattr(layer,'multiband',False) and len(lon)*len(lat)>450000:
        # Bound projection, indexing and masked read scratch separately from retained planes.
        out=np.ma.masked_all((len(layer.band_names),len(lat),len(lon)),dtype=layer.dtype)
        step=max(1,450000//len(lon))
        exact=True
        for i in range(0,len(lat),step):
            part,precise=map_sample(layer,lon,lat[i:i+step])
            out[:,i:i+step]=part
            exact &= precise
        return out,exact
    ll,bb=np.meshgrid((np.asarray(lon)+180)%360-180,lat)
    x,y=layer.forward.transform(ll,bb)
    c,r=~layer.transform*(x,y)
    valid=np.isfinite(c)&np.isfinite(r)&(c>=0)&(r>=0)&(c<layer.width)&(r<layer.height)&(np.abs(bb)<=90)
    multi=getattr(layer,'multiband',False)
    shape=(len(layer.band_names),*ll.shape) if multi else ll.shape
    out=np.ma.masked_all(shape,dtype=layer.dtype if multi else 'float32')
    if not valid.any(): return out,True
    cols=np.floor(c[valid]).astype(int); rows=np.floor(r[valid]).astype(int)
    l,t=int(cols.min()),int(rows.min()); w,h=int(cols.max()-l+1),int(rows.max()-t+1)
    exact=w*h<=max(2_000_000,4*ll.size)
    with rasterio.open(layer.path) as src:
        if multi:
            from .bands import masked
            factor=min(1,math.sqrt(2_000_000/(w*h)))
            ww,hh=max(1,int(w*factor)),max(1,int(h*factor))
            yy=np.minimum(hh-1,((r[valid]-t)*hh/h).astype(int))
            xx=np.minimum(ww-1,((c[valid]-l)*ww/w).astype(int))
            for i in src.indexes:
                a=src.read(i,window=Window(l,t,w,h),out_shape=(hh,ww),masked=True,
                           resampling=Resampling.nearest)
                out[i-1][valid]=masked(a[yy,xx])
            return out,factor==1
        if exact:
            a=src.read(1,window=Window(l,t,w,h),masked=True); values=a[rows-t,cols-l]
        else:
            # Bound memory even for a long thin strip. At detailed scales
            # exact branch is used; no resampling is stored back to disk.
            factor=min(1,math.sqrt(max(2_000_000,4*ll.size)/(w*h)))
            ww,hh=max(1,int(w*factor)),max(1,int(h*factor))
            a=src.read(1,window=Window(l,t,w,h),out_shape=(hh,ww),masked=True,resampling=Resampling.nearest)
            values=a[np.minimum(hh-1,((r[valid]-t)*hh/h).astype(int)),np.minimum(ww-1,((c[valid]-l)*ww/w).astype(int))]
        if hide_edges and hasattr(layer,'ctx'):
            left,right=row_edges(layer,src)
            values=np.ma.masked_where((values.data==0)&((cols<left[rows])|(cols>=right[rows])),values)
    out[valid]=values
    return out,exact


# CTX integration: use the validated standalone pilot as the WMTS/cache backend.
# The standalone viewer loads Tk only when launched explicitly.
import time
import marsexplorer.imagery.ctx_mosaic as ctx_backend


def ctx_view(lon, lat, pixels_per_degree, width, height):
    return ctx_backend.View((lon+180)/360, (90-lat)/360,
                            pixels_per_degree*360, width, height)


def ctx_compose(view, levels, z, images):
    """Transparent, viewport-sized CTX layer and per-pixel source-level map.
    The worker owns these images. Tk never runs here. Coarse tiles first.
    """
    from PIL import Image
    t=time.perf_counter()
    frame=Image.new('RGBA',(view.w,view.h)); source=Image.new('L',frame.size)
    used=set()
    for zi in range(z+1):
        l=levels[zi]
        for k,x in ctx_backend.tiles_for(view,l,zi):
            im=images.get(k)
            if im is None: continue
            y=k[2]
            a,b=map(round,view.screen(x/l.cols,y/(2*l.rows)))
            c,d=map(round,view.screen((x+1)/l.cols,(y+1)/(2*l.rows)))
            A,B,C,D=max(0,a),max(0,b),min(view.w,c),min(view.h,d)
            if C<=A or D<=B: continue
            fx,fy=im.width/(c-a),im.height/(d-b)
            tile=im.transform((C-A,D-B),Image.Transform.AFFINE,
                (fx,0,(A-a)*fx,0,fy,(B-b)*fy),resample=ctx_backend.RESAMPLE).convert('RGBA')
            alpha=tile.getchannel('A')
            if not alpha.getbbox(): continue
            frame.alpha_composite(tile,(A,B))
            # Nonzero alpha identifies the finest contributing display tile.
            source.paste(zi+1,(A,B,C,D),alpha.point(lambda p:255 if p else 0))
            used.add(zi)
    return frame,source,used,time.perf_counter()-t
