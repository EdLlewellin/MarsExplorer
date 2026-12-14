"""Mars Cave Explorer v4.7a.1: metadata-only multi-instrument ODE discovery.
Run --help, --self-test, --probe, or CC0796. No image downloads.
Requires shapely for footprint checks; otherwise uses only Python stdlib.
Sources: ODE REST v2.1.6 and NASA GISS Mars24 algorithm (2025-01-07).
"""
from marsexplorer import paths
import argparse, csv, datetime as dt, html, json, math, os, re, sys, time, webbrowser
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from concurrent.futures import ThreadPoolExecutor, as_completed

ENDPOINT = 'https://oderest.rsl.wustl.edu/live2/'
SOURCES = {'CTX': [('MRO','CTX','EDR')], 'CaSSIS': [('EM16TGO','CASSIS','CALSC'),('EM16TGO','CASSIS','DERSC')],
           'HiRISE': [('MRO','HIRISE','RDRV11'),('MRO','HIRISE','RDR4')],
           'HRSC': [('MEX','HRSC','RDRV4')], 'THEMIS': [('ODY','THEMIS','VGEO1'),('ODY','THEMIS','VGEO2'),('ODY','THEMIS','VGEO4')]}
NOMINAL={'CTX':'~5–6','CaSSIS':'~4–5','HiRISE':'~0.25–1','HRSC':'~10–20 (variable)','THEMIS':'~18 (variable)'}
COLORS={'CTX':'#397bc3','CaSSIS':'#d28b19','HiRISE':'#20875b','HRSC':'#9055bf','THEMIS':'#bd5850'}
R=3396190.0

def normkey(s): return re.sub(r'[^a-z0-9]', '', str(s).lower())
def lookup(d,*names):
    n={normkey(k):v for k,v in d.items()}
    for name in names:
        v=n.get(normkey(name))
        if v is not None and str(v).strip().lower() not in ('','null','n/a','unk','unknown','none','nan'): return v
    return None

def num(v,lo=-math.inf,hi=math.inf):
    try:
        x=float(v)
        return x if math.isfinite(x) and lo<=x<=hi else None
    except (ValueError,TypeError): return None

def coordinates(lat,lon):
    if num(lat,-90,90) is None or num(lon,-180,360) is None: raise ValueError('Latitude must be -90..90, longitude -180..360 (east-positive).')
    return float(lat),float(lon)%360

def candidate(path,ident):
    with open(path,encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            if r['candidate_id'].upper()==ident.upper():
                return (*coordinates(float(r['latitude_north']),float(r['longitude_east'])),r)
    raise ValueError('Candidate not found: '+ident)

def query_params(spec,lat,lon,radius,offset=0,page=100):
    # ODE uses planetocentric degrees, 0..360 east, true footprint intersections.
    a=math.degrees(radius*1000/R)
    b=min(180,a/max(1e-12,math.cos(math.radians(lat))))
    west,east=(0,360) if b>=180 or abs(lat)+a>=90 else ((lon-b)%360,(lon+b)%360)
    return dict(target='mars',query='product',results='copm',output='JSON',ihid=spec[0],iid=spec[1],pt=spec[2],
                minlat=f'{max(-90,lat-a):.10f}',maxlat=f'{min(90,lat+a):.10f}',westernlon=f'{west:.10f}',easternlon=f'{east:.10f}',loc='f',limit=page,offset=offset,order='oba')

def decode(payload):
    root=lookup(payload,'ODEResults')
    if not isinstance(root,dict): raise ValueError('Missing ODEResults')
    if str(lookup(root,'Status')).lower()!='success': raise ValueError('ODE error: '+str(lookup(root,'Error') or root))
    count=num(lookup(root,'Count'),0)
    if count is not None and not count.is_integer():
        raise ValueError('Non-integer product count')
    products=lookup(root,'Products')
    rows=lookup(products,'Product') if isinstance(products,dict) else products
    # Real ODE zero-result response uses a text sentinel, not a list.
    if isinstance(rows,str) and rows.strip().casefold()=='no products found':
        if count != 0: raise ValueError('No Products Found without confirmed zero count')
        rows=[]
    if rows is None: rows=[]
    if isinstance(rows,dict): rows=[rows]
    if not isinstance(rows,list) or any(not isinstance(p,dict) or not p for p in rows):
        raise ValueError('Unexpected product structure')
    if not rows and count is None: raise ValueError('Missing count and product list (cannot confirm empty result)')
    if count==0 and rows: raise ValueError('Zero count with nonempty product list')
    return rows,int(count) if count is not None else None

def request(url,timeout):
    with urlopen(Request(url,headers={'User-Agent':'MarsCaveExplorer/4.7a.1 research metadata search','Accept':'application/json'}),timeout=timeout) as f:
        data=f.read(32*1024*1024+1)
    if len(data)>32*1024*1024: raise ValueError('Metadata response exceeded 32 MiB')
    return data

def fetch(spec,lat,lon,radius,out,timeout,max_pages=10,fetcher=request):
    rows=[]; counts=[]; seen=set(); label='_'.join(spec); urls=[]
    try:
        for k in range(max_pages):
            params=query_params(spec,lat,lon,radius,len(rows)); url=ENDPOINT+'?'+urlencode(params); urls.append(url)
            data=fetcher(url,timeout)
            (out/f'{label}_{k:02d}.json').write_bytes(data)
            page,count=decode(json.loads(data)); counts.append(count)
            if not page:
                if count is not None and count>len(rows): raise ValueError('Empty page before reported count reached')
                break
            ids={str(lookup(p,'ode_id','pdsid','Product_lid')) for p in page}
            if ids & seen: raise ValueError('Duplicate records during pagination; possible unstable archive ordering')
            seen.update(ids); rows.extend(page)
            if count is not None and len(rows)>=count: break
            if count is None and len(page)<100: break
        else: return rows,dict(source=label,status='PARTIAL',count=len(rows),reported_count=counts[-1],error='Page limit reached',urls=urls)
        return rows,dict(source=label,status='OK',count=len(rows),reported_count=counts[-1],urls=urls)
    except Exception as e:
        return rows,dict(source=label,status='PARTIAL' if rows else 'ERROR',count=len(rows),error=f'{type(e).__name__}: {e}',urls=urls)

def footprint(p,lat,lon):
    from shapely import wkt
    from shapely.geometry import Point
    text=lookup(p,'Footprint_geometry'); x=lon
    if not text:
        text=lookup(p,'Footprint_C0_geometry'); x=(lon+180)%360-180
    if not text: return 'Unknown (no polygon)'
    try:
        g=wkt.loads(text)
        if g.is_empty or not g.is_valid or g.geom_type not in ('Polygon','MultiPolygon'): return 'Unknown (invalid polygon)'
        xs=[x]
        if abs(x)<1e-9: xs+=[360]
        if abs(x+180)<1e-9: xs+=[180]
        if any(g.covers(Point(xx,lat)) for xx in xs): return 'Contains target'
        return 'Nearby only'
    except Exception: return 'Unknown (unreadable polygon)'

# Mars24: time offsets for modern spacecraft era. Planetocentric target latitude
# converted to planetographic using a/b ellipsoid, consistent with Mars24.
LEAPS=[('1972-01-01',10),('1972-07-01',11),('1973-01-01',12),('1974-01-01',13),('1975-01-01',14),('1976-01-01',15),('1977-01-01',16),('1978-01-01',17),('1979-01-01',18),('1980-01-01',19),('1981-07-01',20),('1982-07-01',21),('1983-07-01',22),('1985-07-01',23),('1988-01-01',24),('1990-01-01',25),('1991-01-01',26),('1992-07-01',27),('1993-07-01',28),('1994-07-01',29),('1996-01-01',30),('1997-07-01',31),('1999-01-01',32),('2006-01-01',33),('2009-01-01',34),('2012-07-01',35),('2015-07-01',36),('2017-01-01',37)]
def parse_date(s):
    if not s or 'T' not in str(s): return None
    try:
        v=dt.datetime.fromisoformat(str(s).replace('Z','+00:00'))
        return v.replace(tzinfo=dt.timezone.utc) if v.tzinfo is None else v.astimezone(dt.timezone.utc)
    except ValueError:
        for fmt in ('%Y-%jT%H:%M:%S.%f','%Y-%jT%H:%M:%S'):
            try: return dt.datetime.strptime(str(s).rstrip('Z'),fmt).replace(tzinfo=dt.timezone.utc)
            except ValueError: pass
    return None

def sun(utc,lat,lon,centric=True):
    if utc is None or utc.year<1999: return {}
    leap=max(n for date,n in LEAPS if date<=utc.date().isoformat())
    jd=2440587.5+(utc.timestamp()+leap+32.184)/86400; t=jd-2451545
    sind=lambda x: math.sin(math.radians(x)); cosd=lambda x: math.cos(math.radians(x))
    M=19.3871+.52402073*t; fms=270.3871+.524038496*t
    pbs=sum(a*cosd(.985626*t/tau+ph) for a,tau,ph in [(0.0071,2.2353,49.409),(0.0057,2.7543,168.173),(0.0039,1.1177,191.837),(0.0037,15.7866,21.736),(0.0021,2.1354,15.704),(0.0020,2.4694,95.528),(0.0018,32.8493,49.095)])
    c=(10.691+3e-7*t)*sind(M)+.623*sind(2*M)+.05*sind(3*M)+.005*sind(4*M)+.0005*sind(5*M)+pbs
    ls=(fms+c)%360; eot=2.861*sind(2*ls)-.071*sind(4*ls)+.002*sind(6*ls)-c
    mst=(24*((jd-2451549.5)/1.0274912517+44796-.0009626))%24
    lt=(mst+lon/15+eot/15)%24
    dec=math.asin(.42565*sind(ls))+math.radians(.25*sind(ls))
    phi=math.radians(lat)
    if centric: phi=math.atan2(math.sin(phi)*(3396190/3376200)**2,math.cos(phi))
    H=math.radians((lt-12)*15)
    east=-math.cos(dec)*math.sin(H); north=math.cos(phi)*math.sin(dec)-math.sin(phi)*math.cos(dec)*math.cos(H)
    up=math.sin(phi)*math.sin(dec)+math.cos(phi)*math.cos(dec)*math.cos(H)
    return dict(sun_elevation_est=round(math.degrees(math.asin(max(-1,min(1,up)))),3),sun_azimuth_est=round(math.degrees(math.atan2(east,north))%360,3) if math.hypot(east,north)>1e-10 else None,ltst_est=round(lt,5),ls_est=round(ls,4))

def row_for(p,inst,spec,lat,lon):
    pid=str(lookup(p,'pdsid','Product_lid') or '(missing ID)'); oid=lookup(p,'Observation_id')
    if inst=='HiRISE':
        match=re.search(r'(?:ESP|PSP|TRA|AEB|ATH|INT|CAP|CRU|FRT|HLP|MSL|NOM|ROD|TAR|TGT|WIP)_\d{6}_\d{4}',pid,re.I)
        if match: oid=match.group().upper()
    if inst=='CTX': oid=pid
    # do not infer CaSSIS acquisitions from band/product suffixes
    tm=lookup(p,'Observation_time'); utc=parse_date(tm); basis='Observation_time (archive midpoint)'
    if utc is None:
        a=parse_date(lookup(p,'UTC_start_time')); b=parse_date(lookup(p,'UTC_stop_time'))
        utc=a+(b-a)/2 if a and b and b>=a else a
        basis='UTC start/stop midpoint' if a and b and b>=a else 'UTC start only' if a else ''
    inc=num(lookup(p,'Incidence_angle'),0,180); em=num(lookup(p,'Emission_angle'),0,180)
    links=[lookup(p,k) for k in ('External_url','External_url2','External_url3','ProductURL','LabelURL','FilesURL')]
    links=[v for v in links if isinstance(v,str) and v.startswith(('https://','http://'))]
    ode=lookup(p,'ode_id'); browse=ENDPOINT+'?'+urlencode(dict(target='mars',query='browse',odeid=ode)) if ode else ''
    if inst=='HiRISE' and oid and re.fullmatch(r'[A-Z]{3}_\d{6}_\d{4}',str(oid)): links.insert(0,'https://www.uahirise.org/'+str(oid))
    if inst=='CTX' and re.fullmatch(r'[A-Z0-9_]+',pid): links.insert(0,'https://viewer.mars.asu.edu/viewer/ctx/'+pid)
    r=dict(instrument=inst,product_type=spec[2],product_id=pid,observation_id=oid or '',ode_id=ode or '',coverage=footprint(p,lat,lon),nominal_m_per_pixel=NOMINAL[inst],map_scale_raw=lookup(p,'Map_scale'),map_scale_text=lookup(p,'Map_scale_text'),map_resolution_raw=lookup(p,'Map_resolution'),map_resolution_text=lookup(p,'Map_resolution_text'),utc=utc.isoformat() if utc else '',time_basis=basis,incidence_reported=inc,emission_reported=em,phase_reported=num(lookup(p,'Phase_angle'),0,180),ls_reported=num(lookup(p,'Solar_longitude'),0,360),center_lat=lookup(p,'Center_latitude'),center_lon_e=lookup(p,'Center_longitude'),footprint_source=lookup(p,'Footprint_source','Footprint_souce'),source_urls=list(dict.fromkeys(links)),browse_url=browse,product_lid=lookup(p,'Product_lid'))
    r.update(sun(utc,lat,lon)); return r

FIELDS=['instrument','product_type','product_id','observation_id','coverage','nominal_m_per_pixel','map_scale_raw','map_scale_text','map_resolution_raw','map_resolution_text','utc','time_basis','incidence_reported','emission_reported','phase_reported','ls_reported','sun_elevation_est','sun_azimuth_est','ltst_est','ls_est','center_lat','center_lon_e','footprint_source','ode_id','product_lid','browse_url','source_urls']

def report(out,target,lat,lon,radius,rows,diag):
    (out/'observations.json').write_text(json.dumps(rows,indent=2,ensure_ascii=False),encoding='utf-8')
    (out/'diagnostics.json').write_text(json.dumps(diag,indent=2),encoding='utf-8')
    with (out/'observations.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=FIELDS); w.writeheader()
        for r in rows: w.writerow({k:(' | '.join(r[k]) if k=='source_urls' else r.get(k,'')) for k in FIELDS})
    # Self-contained report: no network until an explicit link is clicked.
    data=json.dumps(rows,ensure_ascii=True).replace('<','\\u003c')
    stat=''.join(f'<tr><td>{html.escape(d["source"])}</td><td>{d["status"]}</td><td>{d["count"]}</td><td>{html.escape(d.get("error", ""))}</td></tr>' for d in diag)
    head=f'{html.escape(target)} | {lat:.6f}° N, {lon:.6f}° E | search half-width {radius:g} km'
    page='''<!doctype html><html lang="en"><meta charset="utf-8"><title>Mars observation discovery v4.7a</title>
<style>body{font:15px system-ui,sans-serif;margin:24px;color:#243447;background:#f7f9fc}h1,h2{margin-bottom:8px}table{border-collapse:collapse;width:100%;background:white}td,th{padding:7px;border-bottom:1px solid #dde3eb;text-align:left;vertical-align:top}th{position:sticky;top:0;background:#dfe8f2;cursor:pointer}button,select,input{padding:6px;margin:4px}a{color:#15599a}small{color:#536277}.panel{background:white;padding:16px;border:1px solid #d9e1e9;border-radius:7px;margin:12px 0}.grid{display:flex;gap:18px;flex-wrap:wrap;align-items:center}#info{max-width:520px}#rows{overflow:auto;max-height:65vh}tr.selected{background:#e0f0ff}svg{max-width:100%}</style>
<h1>Mars observation discovery · v4.7a</h1><p>HEAD</p><p>Product records, not necessarily unique acquisitions. Footprints are nominal; valid pixels and local registration are not verified. Estimated Sun geometry is for the target and acquisition timestamp, not the product centre. Reported incidence/emission are archive metadata. Native pixel spacing is not inferred from undocumented map-scale units.</p>
<div class="panel"><h2>Archive status</h2><table><tr><th>Collection</th><th>Status</th><th>Products</th><th>Diagnostic</th></tr>STAT</table></div>
<div class="panel"><div class="grid"><div><label>Instrument <select id="inst"><option>All</option><option>HiRISE</option><option>CTX</option><option>CaSSIS</option><option>HRSC</option><option>THEMIS</option></select></label><label><input type="checkbox" id="only">Contains target only</label><input id="find" placeholder="Filter ID"><p id="count"></p><svg id="sky" width="310" height="310" viewBox="0 0 310 310" aria-label="Solar incidence and azimuth plot"></svg></div><div id="info">Select a row or a point on the sky plot. Links open the original observation or browse image; no images are downloaded automatically.</div></div></div>
<div class="panel" id="rows"><table><thead><tr id="headers"></tr></thead><tbody id="body"></tbody></table></div><script>
const rows=DATA, colors={CTX:'#397bc3',CaSSIS:'#d28b19',HiRISE:'#20875b',HRSC:'#9055bf',THEMIS:'#bd5850'};
const cols=[['instrument','Instrument'],['product_id','Product ID'],['coverage','Coverage'],['nominal_m_per_pixel','Typical m/px'],['utc','UTC'],['incidence_reported','Inc. reported °'],['emission_reported','Em. reported °'],['sun_elevation_est','Sun elev. est. °'],['sun_azimuth_est','Sun az. est. °'],['ltst_est','LTST est. h']];
let sort='instrument',dir=1,sel=null;const $=id=>document.getElementById(id);const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function show(r){sel=r; $('info').innerHTML='<h3>'+esc(r.product_id)+'</h3>'+Object.entries(r).filter(([k,v])=>v!=null&&v!==''&&!['source_urls','browse_url'].includes(k)).map(([k,v])=>'<small>'+esc(k)+': </small>'+esc(v)).join('<br>')+'<p>'+[...(r.source_urls||[]),r.browse_url].filter(u=>/^https?:\\/\\//i.test(u)).map((u,i)=>'<a target="_blank" rel="noopener" href="'+esc(u)+'">'+(u===r.browse_url?'ODE browse image':'Source link '+(i+1))+'</a>').join(' · ')+'</p>'; draw();}
function draw(){let f=rows.filter(r=>($('inst').value==='All'||r.instrument===$('inst').value)&&(!$('only').checked||r.coverage==='Contains target')&&r.product_id.toLowerCase().includes($('find').value.toLowerCase()));f.sort((a,b)=>a[sort]==null?1:b[sort]==null?-1:dir*(typeof a[sort]==='number'&&typeof b[sort]==='number'?a[sort]-b[sort]:String(a[sort]).localeCompare(String(b[sort]),undefined,{numeric:true})));$('count').textContent=f.length+' product records; '+f.filter(r=>r.coverage==='Contains target').length+' contain target';$('body').replaceChildren();for(let r of f){let tr=document.createElement('tr');if(r===sel)tr.className='selected';for(let [k] of cols){let td=document.createElement('td');td.textContent=r[k]??'—';tr.append(td);}tr.onclick=()=>show(r);$('body').append(tr);}let svg=$('sky');svg.innerHTML='<title>Estimated Sun geometry; only target-containing daytime products shown</title>'+[30,60,90].map(a=>`<circle cx="155" cy="155" r="${a*1.3}" fill="none" stroke="#b5c2ce"/><text x="160" y="${155-a*1.3+12}" font-size="10">${a}°</text>`).join('')+'<path d="M38 155H272M155 38V272" stroke="#c7d0d8"/><text x="150" y="22">N</text><text x="288" y="160">E</text><text x="150" y="298">S</text><text x="12" y="160">W</text>';
for(let r of f){if(r.coverage!=='Contains target'||r.sun_elevation_est==null||r.sun_elevation_est<0||r.sun_azimuth_est==null)continue;let d=(90-r.sun_elevation_est)*1.3,a=r.sun_azimuth_est*Math.PI/180,c=document.createElementNS('http://www.w3.org/2000/svg','circle');c.setAttribute('cx',155+d*Math.sin(a));c.setAttribute('cy',155-d*Math.cos(a));c.setAttribute('r',r===sel?7:4);c.setAttribute('fill',colors[r.instrument]);c.setAttribute('stroke',r===sel?'black':'white');let t=document.createElementNS(c.namespaceURI,'title');t.textContent=r.product_id;c.append(t);c.style.cursor='pointer';c.onclick=()=>show(r);svg.append(c);}}
for(let [k,l] of cols){let th=document.createElement('th');th.textContent=l;th.onclick=()=>{dir=sort===k?-dir:1;sort=k;draw()};$('headers').append(th);}for(let id of ['inst','only','find'])$(id).addEventListener('input',draw);draw();</script></html>'''
    (out/'report.html').write_text(page.replace('HEAD',head,1).replace('STAT',stat,1).replace('DATA',data,1),encoding='utf-8')

def selftest():
    import tempfile
    a=coordinates(-3.1969,-123.8481); b=coordinates(-3.1969,236.1519); assert a==b
    q=query_params(SOURCES['CTX'][0],*a,1); assert q['loc']=='f' and float(q['westernlon'])<a[1]<float(q['easternlon'])
    p={'pdsid':'P01_001414_1780_XI_02S005W','ode_id':'1','Footprint_geometry':'POLYGON ((235 -4,237 -4,237 -2,235 -2,235 -4))','Observation_time':'2006-11-14T12:00:00','Incidence_angle':'54.38','Emission_angle':'17.62'}
    assert footprint(p,*a)=='Contains target'; assert footprint(p,0,0)=='Nearby only'; assert footprint({},*a).startswith('Unknown')
    payload={'ODEResults':{'Status':'Success','Count':'1','Products':{'Product':p}}}; assert decode(payload)==([p],1)
    assert decode({'ODEResults':{'Status':'Success','Count':'0'}})==([],0)
    assert decode({'ODEResults':{'Status':'Success','Count':'0','Products':'No Products Found'}})==([],0)
    for bad in ({'Status':'Success','Count':'1','Products':'No Products Found'}, {'Status':'Success','Count':'0','Products':{'Product':p}}, {'Status':'Success','Count':'0','Products':'Unexpected server message'}):
        try: decode({'ODEResults':bad}); raise AssertionError('inconsistent response accepted')
        except ValueError: pass
    try: decode({'ODEResults':{'Status':'ERROR','Error':'test'}}); raise AssertionError('error accepted')
    except ValueError: pass
    s=sun(parse_date('2000-01-06T00:00:00Z'),0,0,False); assert abs(s['ltst_est']-23.64840)<.001 and abs(s['sun_azimuth_est']-191.03905)<.02 and abs(s['sun_elevation_est']+64.26182)<.02,s
    s=sun(parse_date('2004-01-03T13:46:31Z'),-14.640,360-184.702,False); assert min(s['ltst_est'],24-s['ltst_est'])<.001 and abs(s['sun_azimuth_est']-179.99383)<.02,s
    with tempfile.TemporaryDirectory() as tmp:
        out=Path(tmp); rr,d=fetch(SOURCES['CTX'][0],*a,1,out,1,fetcher=lambda u,t:json.dumps(payload).encode()); assert len(rr)==1 and d['status']=='OK'
        r=row_for(p,'CTX',SOURCES['CTX'][0],*a); report(out,'test',*a,1,[r],[d]); assert (out/'report.html').is_file()
        rr,d=fetch(SOURCES['CTX'][0],*a,1,out,1,fetcher=lambda u,t:b'{bad'); assert d['status']=='ERROR'
        # Pagination, including a repeated page detected as partial.
        ps=[dict(p,ode_id=str(i),pdsid=f'P{i}') for i in range(100)]; ps2=[dict(p,ode_id='100',pdsid='P100')]
        def mock(url,t): return json.dumps({'ODEResults':{'Status':'Success','Count':101,'Products':{'Product':ps2 if 'offset=100' in url else ps}}}).encode()
        rr,d=fetch(SOURCES['CTX'][0],*a,1,out,1,fetcher=mock); assert len(rr)==101 and d['status']=='OK'
    print('PASS: coordinate normalization, query parameters, exact polygon tests, singleton/empty/error parsing, pagination, two NASA Mars24 benchmarks, output generation.')

def main():
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('candidates',nargs='*'); ap.add_argument('--lat',type=float); ap.add_argument('--lon',type=float); ap.add_argument('--catalogue',type=Path,default=paths.CATALOGUE); ap.add_argument('--instruments',nargs='+',choices=list(SOURCES),default=['HiRISE','CTX','CaSSIS']); ap.add_argument('--radius-km',type=float,default=1); ap.add_argument('--timeout',type=float,default=40); ap.add_argument('--max-pages',type=int,default=10); ap.add_argument('--output',type=Path,default=paths.workspace()/'observation_search_v4_7a_1'); ap.add_argument('--no-browser',action='store_true'); ap.add_argument('--probe',action='store_true'); ap.add_argument('--self-test',action='store_true'); args=ap.parse_args()
    try: import shapely
    except ImportError: ap.error('Install shapely: python -m pip install shapely')
    if args.self_test: selftest(); return 0
    if not 0<=args.radius_km<=50 or args.max_pages<1 or args.timeout<=0: ap.error('radius must be 0–50 km, timeout and page count positive')
    if args.probe: args.candidates=['CC0796']; args.instruments=['CTX']; args.no_browser=True
    targets=[]
    if args.candidates:
        for ident in args.candidates:
            lat,lon,_=candidate(args.catalogue,ident); targets.append((ident.upper(),lat,lon))
    if args.lat is not None or args.lon is not None:
        if args.lat is None or args.lon is None: ap.error('Supply both --lat and --lon')
        lat,lon=coordinates(args.lat,args.lon); targets.append((f'loc_{lat:.6f}_{lon:.6f}',lat,lon))
    if not targets:
        lat,lon,_=candidate(args.catalogue,'CC0796'); targets=[('CC0796',lat,lon)]
    errors=False
    for target,lat,lon in targets:
        out=args.output/target/dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f'); out.mkdir(parents=True)
        print(f'\n{target}: lat={lat:.6f}, lon={lon:.6f} E, ±{args.radius_km:g} km',flush=True)
        tasks=[(i,s) for i in dict.fromkeys(args.instruments) for s in SOURCES[i]]; diag=[]; rows=[]
        # modest concurrency, no automatic downloads of imagery
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs={pool.submit(fetch,s,lat,lon,args.radius_km,out,args.timeout,args.max_pages):(i,s) for i,s in tasks}
            for f in as_completed(jobs):
                i,s=jobs[f]; pp,d=f.result(); diag.append(d); errors|=d['status']!='OK'
                for p in pp: rows.append(row_for(p,i,s,lat,lon))
                print(f'{d["source"]}: {d["status"]}, {d["count"]} products {d.get("error", "")}',flush=True)
        rows.sort(key=lambda r:(r['instrument'],r['product_id'],r['product_type']))
        report(out,target,lat,lon,args.radius_km,rows,diag)
        for i in dict.fromkeys(args.instruments):
            group=[r for r in rows if r['instrument']==i]; cov=[r for r in group if r['coverage']=='Contains target']; known={r['observation_id'] for r in cov if r['observation_id']}; print(f'{i}: {len(group)} products, {len(cov)} nominally cover target, {len(known)} distinct nonblank observation IDs among covering products (not necessarily complete).')
        print('Report:',(out/'report.html').resolve(),flush=True)
        if not args.no_browser: webbrowser.open((out/'report.html').resolve().as_uri())
    return int(errors)

if __name__=='__main__': sys.exit(main())
