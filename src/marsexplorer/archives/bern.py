"""Immutable external Bern inventory. Only point containment, never raster validity."""
from contextlib import closing
from datetime import UTC, datetime, date
from pathlib import Path
import csv
import hashlib
import json
import re
import sqlite3
import struct
import tarfile
import tempfile

from shapely import Polygon, MultiPolygon, Point, from_wkb
from marsexplorer.archives.ode import sun

LOG='CaSSIS_acquired_observations_log.csv'
SHAPES='CaSSIS_acquired_footprints_coverage.tar'
KNOWN='7c75f757ef48b530d67d3b13168be5798e7d4be3e8706c554172b59cb48b045f'
ID=r'MY\d{2}_\d{6}_\d{3}_[0-3]'


def check(value,message='Unexpected Bern inventory format'):
    if not value:
        raise ValueError(message)


def digest(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def checkpoint(cancel):
    if cancel is not None and cancel.is_set():
        raise InterruptedError('Cancelled')


def coords(s):
    if s in ('na',''):
        return []
    check((s.startswith('POLYGON(') and s.endswith(')')) or
          (s.startswith('POLYGON[') and s.endswith(']')))
    return [tuple(map(float,t.split())) for t in s[9:-2].split(') (')]


def geometry(points):
    """ARP001 closed-ring splitting, including a redundant final seam closure."""
    if not points:
        return None
    check(all(-180<=x<=180 and -90<=y<=90 for x,y in points))
    parts=[]
    while points:
        if len(points)==1 and parts and points[0]==parts[0].exterior.coords[0]:
            break
        j=points.index(points[0],1)
        ring=points[:j+1]
        check(j>=3 and all(abs(x[0]-y[0])<=180 for x,y in zip(ring,ring[1:])))
        parts.append(Polygon(ring))
        points=points[j+1:]
    g=parts[0] if len(parts)==1 else MultiPolygon(parts)
    check(g.is_valid,'Invalid footprint')
    return g


def shape_rows(path):
    # Accept only the measured SHP family, never extract member names.
    files={}
    with tarfile.open(path,'r|*') as archive:
        for m in archive:
            ext=Path(m.name).suffix
            check(m.isfile() and not m.sparse and ext in ('.dbf','.shp','.shx')
                  and m.name==Path(SHAPES).stem+ext and ext not in files and m.size<180_000_000)
            files[ext]=archive.extractfile(m).read()
    db,b,idx=[files[k] for k in ('.dbf','.shp','.shx')]
    n,h,w=struct.unpack_from('<IHH',db,4)
    check(len(idx)==100+n*8 and db[32:40]==b'Image_ID' and db[64:74]==b'Image_time')
    for j in range(n):
        o,length=struct.unpack_from('>ii',idx,100+j*8)
        o*=2
        check(o>=100 and struct.unpack_from('>ii',b,o)==(j+1,length))
        typ,parts,count=struct.unpack_from('<i32xii',b,o+8)
        check((typ,parts)==(5,1) and 2*length==48+count*16 and count<10000)
        r=h+j*w
        check(db[r]==32)
        yield (db[r+1:r+51].strip().decode(),db[r+51:r+101].strip().decode(),
               list(struct.iter_unpack('<dd',b[o+56:o+8+length*2])))


def build(root,log,shapes,snapshot_date,cancel=None):
    folder=Path(root)/'bern'
    folder.mkdir(exist_ok=True)
    hashes=[digest(log),digest(shapes)]
    ident=hashlib.sha256(''.join(hashes).encode()).hexdigest()
    path=folder/(ident+'.sqlite3')
    if path.exists():
        return info(path)
    day=date.fromisoformat(snapshot_date).isoformat()
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        stage=Path(temp)/'index'
        with closing(sqlite3.connect(stage)) as db,db,Path(log).open(encoding='utf-8-sig',newline='') as f:
            db.executescript("""CREATE TABLE metadata(json TEXT);
                CREATE TABLE obs(pid TEXT UNIQUE,raw TEXT,foot BLOB,colour BLOB);
                CREATE TABLE parts(id INTEGER PRIMARY KEY,obs INTEGER);
                CREATE VIRTUAL TABLE boxes USING rtree(id,xmin,xmax,ymin,ymax);""")
            times=[]
            for i,(row,(pid,t,points)) in enumerate(zip(csv.DictReader(f),shape_rows(shapes),strict=True),1):
                checkpoint(cancel)
                check(re.fullmatch(ID,pid) and pid==row['Image_ID'] and t==row['Image_time'])
                datetime.fromisoformat(t)
                times.append(t)
                a=coords(row['Coverage_polygon'])
                check(not a or a==points,'CSV and SHP disagree for '+pid)
                g=geometry(points)
                check(g is not None)
                c=geometry(coords(row['Colour_polygon']))
                db.execute('INSERT INTO obs VALUES(?,?,?,?)',(pid,json.dumps(row),g.wkb,c.wkb if c else None))
                for part in getattr(g,'geoms',[g]):
                    x,y,u,v=part.bounds
                    k=db.execute('INSERT INTO parts(obs) VALUES(?)',(i,)).lastrowid
                    db.execute('INSERT INTO boxes VALUES(?,?,?,?,?)',(k,x,u,y,v))
            check(times and hashes==[digest(log),digest(shapes)],'Empty or changed inventory')
            data=dict(provider='University of Bern',snapshot=ident,date=day,first=min(times),
                      last=max(times),count=len(times),csv_sha256=hashes[0],tar_sha256=hashes[1])
            db.execute('INSERT INTO metadata VALUES(?)',(json.dumps(data),))
        checkpoint(cancel)
        stage.rename(path)
    return data


def info(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as db:
        return json.loads(db.execute('SELECT json FROM metadata').fetchone()[0])


def number(s):
    try:
        v=float(s)
        if -360<=v<=360:
            return v
    except (ValueError,TypeError):
        pass


def lookup(path,lon,lat):
    check(-90<=lat<=90 and -180<=lon<=360,'Invalid coordinates')
    lon=(lon+180)%360-180
    meta=info(path)
    result={}
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as db:
        for x in ([180,-180] if lon==-180 else [lon]):
            point=Point(x,lat)
            for pid,raw,w,c in db.execute("""SELECT pid,raw,foot,colour FROM boxes JOIN parts USING(id)
                    JOIN obs ON obs.rowid=parts.obs WHERE xmin<=? AND xmax>=? AND ymin<=? AND ymax>=?""",
                    (x,x,lat,lat)):
                g=from_wkb(w)
                if not g.covers(point):
                    continue
                r=json.loads(raw)
                utc=datetime.fromisoformat(r['Image_time']).replace(tzinfo=UTC)
                cx,cy=map(number,(r['Longitude'],r['Latitude']))
                suspect=cx is None or cy is None or not g.covers(Point(cx,cy))
                if not suspect and number(r['Incidence']) is not None:
                    suspect=abs(90-sun(utc,cy,cx)['sun_elevation_est']-float(r['Incidence']))>1
                result[pid]=dict(instrument='CaSSIS',product_type='Bern '+r['Img_type'],product_id=pid,
                    observation_id=pid,ode_id='',utc=utc.isoformat(),coverage='Contains target',
                    rings=[list(p.exterior.coords) for p in getattr(g,'geoms',[g])],
                    colour_coverage=from_wkb(c).covers(point) if c else None,
                    incidence_reported=number(r['Incidence']),emission_reported=number(r['Emission']),
                    phase_reported=number(r['Phase']),center_lat=cy,center_lon_e=cx,
                    suspect_center=suspect,missing=[k for k,v in r.items() if v in ('','na',None)],
                    bern=r,inventory=meta,**sun(utc,lat,lon))
    for pid,row in result.items():
        member=pid[-1]
        if member in '12' and row['bern']['Img_type']=='STEREO'+member:
            other=str(3-int(member))
            mate=pid[:-1]+other
            if mate in result and result[mate]['bern']['Img_type']=='STEREO'+other:
                row['stereo_partner']=mate
    return list(result.values())


def reconcile(rows):
    """Keep ODE rows intact. Only reconcile derived filters with corroborating times."""
    known={r['product_id']:r for r in rows if r.get('bern')}
    for r in rows:
        if r.get('instrument')!='CaSSIS' or r.get('product_type')!='DERSC':
            continue
        m=re.fullmatch(r'CAS_DER_('+ID+r')_(PAN|NIR|RED|BLU)_\d+',r['product_id'].upper())
        if not m or m[1] not in known or (r.get('observation_id') or '').upper() not in ('',m[1]):
            continue
        ref=known[m[1]]
        try:
            delta=datetime.fromisoformat(r['utc'])-datetime.fromisoformat(ref['utc'])
        except (KeyError,TypeError,ValueError):
            continue
        if abs(delta.total_seconds())<=60 and m[2] in ref['bern']['Filters'].split('-'):
            r['bern_acquisition']=m[1]
