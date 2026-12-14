"""ODE query, snapshot and footprint operations shared by both frontends."""
import datetime as dt
import json, math, os, tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import marsexplorer.archives.ode as ode

INSTRUMENTS=('HiRISE','CTX','CaSSIS','HRSC','THEMIS')
MAP_COLORS={'HiRISE':'#86f0b5','CTX':'#6bbaff','CaSSIS':'#ffc16b','HRSC':'#d0a5ff','THEMIS':'#ff9696'}

def query_key(lat,lon,radius,instruments):
    lat,lon=ode.coordinates(lat,lon)
    return json.dumps([round(lat,8),round(lon,8),round(radius,6),[i for i in INSTRUMENTS if i in instruments]],separators=(',',':'))

def rings_for(product):
    from shapely import wkt
    for field in ('Footprint_C0_geometry','Footprint_geometry'):
        val=ode.lookup(product,field)
        if not val: continue
        try:
            g=wkt.loads(val)
            if g.is_empty or not g.is_valid or g.geom_type not in ('Polygon','MultiPolygon'): continue
            polygons=[g] if g.geom_type=='Polygon' else list(g.geoms)
            rings=[]
            for p in polygons:
                for r in (p.exterior,*p.interiors):
                    ring=[[float(x),float(y)] for x,y,*_ in r.coords]
                    if all(math.isfinite(x) and math.isfinite(y) and -90<=y<=90 for x,y in ring): rings.append(ring)
            return rings
        except Exception: continue
    return []


def discover(key,fetcher=None):
    lat,lon,radius,instruments=json.loads(key); rows=[]; diagnostics=[]
    tasks=[(i,s) for i in instruments for s in ode.SOURCES[i]]
    with tempfile.TemporaryDirectory(prefix='mars_ode_') as tmp:
        out=Path(tmp)
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs={pool.submit(ode.fetch,s,lat,lon,radius,out,40,10,**({'fetcher':fetcher} if fetcher else {})):(i,s) for i,s in tasks}
            for f in as_completed(jobs):
                i,s=jobs[f]; products,d=f.result(); diagnostics.append(d)
                for p in products:
                    try:
                        r=ode.row_for(p,i,s,lat,lon); r['rings']=rings_for(p); r['volume_id']=ode.lookup(p,'PDSVolume_Id'); rows.append(r)
                    except Exception as exc:
                        d['status']='PARTIAL'; d['error']=str(d.get('error',''))+'; product parse: '+str(exc)
        raw={p.name:p.read_text(encoding='utf-8',errors='replace') for p in out.glob('*.json')}
    rows.sort(key=lambda r:(r['instrument'],r['product_id'],r['product_type'],str(r['ode_id'])))
    diagnostics.sort(key=lambda d:d['source'])
    return dict(key=key,created=dt.datetime.now(dt.timezone.utc).isoformat(),rows=rows,diagnostics=diagnostics),raw


def projected_rings(rings,cx,cy,z,w,h):
    """Use continuous longitude within each ring; preserve explicit seam segments.
    Clip lines to the viewport before passing coordinates to Tk.
    """
    from shapely.geometry import LineString, box
    clip=box(cx-w/(2*z),cy-h/(2*z),cx+w/(2*z),cy+h/(2*z))
    for ring in rings:
        if len(ring)<2: continue
        # ODE provides seam-split polygons; keep their native continuity,
        # translating the whole ring, not wrapping each vertex independently.
        centre=(min(p[0] for p in ring)+max(p[0] for p in ring))/2
        shift=360*round((cx-centre)/360)
        xmin,ymin,xmax,ymax=clip.bounds
        if max(p[1] for p in ring)<ymin or min(p[1] for p in ring)>ymax: continue
        low=min(p[0] for p in ring); high=max(p[0] for p in ring)
        for off in (shift-360,shift,shift+360):
            if high+off<xmin or low+off>xmax: continue
            try: g=LineString([(x+off,y) for x,y in ring]).intersection(clip)
            except Exception: continue
            lines=[g] if g.geom_type=='LineString' else list(g.geoms) if hasattr(g,'geoms') else []
            for line in lines:
                if line.geom_type=='LineString' and not line.is_empty:
                    yield [v for x,y in line.coords for v in (w/2+(x-cx)*z,h/2-(y-cy)*z)]
