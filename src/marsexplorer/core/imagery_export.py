"""One-way scientific imagery export. Inputs are the existing site, Stack and registries."""
import csv
import io
import re
import zipfile
from dataclasses import asdict
from pathlib import Path

import rasterio

from marsexplorer import VERSION
from marsexplorer.archives import bern
from marsexplorer.imagery import ctx_resources as ctx, optical
from . import portable as port
from .model import Product

FULL=('Source',ctx.FULL)
ANGLES=('sun_azimuth_est','sun_elevation_est','ltst_est','ls_est','ls_reported',
        'incidence_reported','emission_reported','phase_reported')
OBS_FIELDS=('instrument','product_id','product_type','observation_id','ode_id','volume_id','utc',
            'time_basis','center_lat','center_lon_e','suspect_center','bern_acquisition',*ANGLES)
NOTICE='Check provider redistribution and attribution terms before sharing. Complete sources may be large.'
README="""MarsExplorer scientific imagery
Extract the entire ZIP. Open files under imagery/ with GDAL or Rasterio. Keep .msk
companions beside their TIFF. A .cub is an attached ISIS3 source with its original
label, mapping and special values. It needs GDAL ISIS3 support. No database is needed.

imagery_inventory.csv contains one row per stored resource. NA and JSON null mean
unavailable or not applicable. provenance.json retains recipes, source versions,
query positions, geometry, picks, validity and display settings. SHA256SUMS.txt
covers every other member. Check from the extraction directory with sha256sum -c
SHA256SUMS.txt. Checksums protect integrity but do not authenticate authorship.

All rasters are UNREGISTERED, with the original stored projection and affine grid.
No alignment to a feature, working reference or catalogue position has been applied.
Geographic positions use planetocentric latitude and east longitude in degrees.
Longitudes can be signed or 0 to 360. Coordinate pairs are longitude, latitude.
Apparent picks are evidence on the named resource. Pixel centres are zero based.
Window order is column, row, width, height. Affine coefficients map pixel corners.
Spacing is projected metres per stored pixel, not necessarily detector resolution.

Native crops retain source grid samples. Overviews are resampled. Stored bytes
include all bands and special pixels. Read per-band masks and NoData independently.
For CaSSIS Float32 also reject nonfinite samples and ISIS special bit patterns
0xff7ffffb through 0xff7fffff. Physical units are unverified. USGS COLOR stores
enhanced false-colour DN. No contrast, channel selection, annotations, mosaic or
estimated margin hiding was applied. ASU PNG subsets have unknown original masks.
Zeros may include padding. A TIFF prefix fingerprint is weak source evidence.

Angles are degrees. Solar azimuth clockwise from north, elevation, local true solar
time (hours) and estimated solar longitude (Ls) refer to the saved query point
and time. Reported incidence, emission, phase and Ls are archive values, often at
image centre. CSV summarises the newest matching saved query. JSON retains each
matching query separately. Do not interpret apparent offsets as measurements.
Stored SHA-256 identifies the selected input. Parent SHA-256 is supplied only
where known. Selecting a crop does not include its parent. Check source rights
and attribution before redistribution.
"""


def observations(queries,r,metadata):
    """Do not borrow angles from a nearby footprint or a different filter product."""
    result=[]
    for q in queries:
        for row in q['rows']:
            product=Product.from_row(row)
            if product.instrument!=r.instrument or product.identifier!=r.identifier:continue
            if r.instrument=='CTX' and (product.ode_id!=r.archive_id or product.collection!='EDR'
                                        or str(row.get('volume_id')).upper()!=r.volume):continue
            if r.instrument=='CaSSIS' and not row.get('bern'):continue
            if metadata.get('ode_id') and product.ode_id!=str(metadata['ode_id']):continue
            parent=product.parent(row)
            if not parent:continue
            lat,lon=q['parameters'][:2]
            result.append(dict(query_utc=q['created'],point_east_north=[lon,lat],
                               acquisition=parent.acquisition,provider='Bern' if row.get('bern') else
                               'PDS label' if row.get('time_basis')=='PDS START_TIME' else 'ODE',
                               **{k:row.get(k) for k in OBS_FIELDS}))
    return sorted(result,key=lambda x:x['query_utc'],reverse=True)


def provider_record(r,m,source):
    """Use only directly identified provider fields when the query is absent."""
    raw=source.get('bern') or m.get('bern') or {}
    if r.instrument=='CaSSIS' and raw.get('Image_ID')==r.identifier:
        return dict(provider='Bern',utc=raw.get('Image_time'),time_basis='Image_time',
                    center_lat=bern.number(raw.get('Latitude')),center_lon_e=bern.number(raw.get('Longitude')),
                    incidence_reported=bern.number(raw.get('Incidence')),emission_reported=bern.number(raw.get('Emission')),
                    phase_reported=bern.number(raw.get('Phase')))
    if r.instrument=='CTX' and m.get('archive_record'):
        return dict(provider='ODE',**{k:m['archive_record'].get(k) for k in OBS_FIELDS})
    label=m.get('label','')
    if r.instrument=='HiRISE' and label:
        def field(name):
            match=re.search(r'^\s*'+name+r'\s*=\s*"?([^"\s]+)',label,re.M)
            return match[1] if match else None
        if field('PRODUCT_ID')==r.identifier:
            return dict(provider='PDS label',utc=field('START_TIME'),time_basis='START_TIME',
                        incidence_reported=bern.number(field('INCIDENCE_ANGLE')),
                        emission_reported=bern.number(field('EMISSION_ANGLE')),
                        phase_reported=bern.number(field('PHASE_ANGLE')),
                        ls_reported=bern.number(field('SOLAR_LONGITUDE')))
    return {}


def companions(path):
    files=[path]
    side=Path(str(path)+'.msk')
    if side.is_file():files.append(side)
    port.require(not Path(str(path)+'.aux.xml').exists(),'External PAM metadata requires review')
    return files


def inventory(db,lib,stack,site,margins=False,cancel=None):
    cid=site.id
    keys,associated,links,detached=port.linked_resources(db,stack,cid)
    queries=port.linked_queries(db,cid)
    events=db.evidence(cid)
    registry={**lib.records(),**optical.Library(db).records()}
    original,mapping,_=db.portable(cid)
    old={mapping.get(v['key'],v['key']):v for v in original.get('resources',[])}
    origin=original.get('origin',{}).get('entry',site.record)
    lon,lat=site.reference or (None,None)
    origin_id=origin['candidate_id']
    position=dict(site_id=cid,origin_id=origin_id,origin='independent' if origin_id.startswith('LOC_') else 'catalogue',
                  original_lon_e=float(origin['longitude_east']),original_lat=float(origin['latitude_north']),
                  reference_lon_e=lon,reference_lat=lat)
    rows=[]
    for k in dict.fromkeys([*stack.settings,*sorted(associated)]):
        if k not in associated or k in detached:continue
        port.check(cancel)
        r=keys.get(k)
        prior=old.get(k,{})
        m=registry.get(k,prior.get('metadata',{}))
        pid=links.get(k) or m.get('pid') or (r and r.identifier) or prior.get('product')
        item=dict(key=k,product=pid,instrument=(r and r.instrument) or m.get('instrument') or
                  ('CTX' if k.startswith('ctx:') else prior.get('instrument')),
                  kind=r.kind if r else m.get('kind',prior.get('kind')),available=False)
        rows.append(item)
        if not r or r.issue or r.identifier!=pid or not r.path.is_file():continue
        try:
            port.safe_key(k)
            if r.uid:
                port.require(m['uid']==k and m['pid']==pid and m['kind']==r.kind and not m.get('removed'))
                library=lib if r.instrument=='CTX' else optical.Library(db)
                port.require(library.path(m)==r.path)
            else:
                m=prior.get('metadata') or port.red_metadata(r.path,pid,events,k)
            files=companions(r.path)
            port.require(all(f.resolve()==f.absolute() for f in files),'Linked file')
            stamps={f:ctx.stamp(f) for f in files}
            with rasterio.open(r.path) as src:
                for value in src.tags().values():
                    port.require(port.clean(value)==value,'Private locator in embedded metadata')
                port.require(set(map(Path,src.files))<=set(files),'Unsupported ancillary file')
                names=list(src.descriptions)
                dimensions=[src.width,src.height]
                spacing=list(src.res)
                port.require(dimensions==list(r.dimensions) and src.crs and src.count<=4)
            obs=observations(queries,r,m)
            source=registry.get(m.get('source'),old.get(m.get('source'),{}).get('metadata',{}))
            provider=provider_record(r,m,source)
            date=(obs[0].get('utc') if obs else None) or provider.get('utc')
            evidence=[port.clean(e) for e in events if e.get('path')==k and e.get('product')==pid
                      and e['event'] in ('retrieve','apparent','associate','register')]
            display=asdict(stack.state(r.path))
            item.update(resource=r,position=position,available=True,stamps=stamps,size=sum(v[0] for v in stamps.values()),
                        dimensions=dimensions,spacing=spacing,bands=names,utc=date,observations=obs,provider_record=provider,
                        metadata=port.clean(m),parent_sha256=m.get('source_sha256') or (None if m.get('source')==k else
                        source.get('sha') or source.get('sha256')),
                        history=evidence,display=display,visible=display['visible'],margins=margins,
                        original_key=prior.get('original',prior).get('key',k))
        except (OSError,ValueError,KeyError,rasterio.errors.RasterioError) as exc:
            item['reason']=str(exc)
    return rows


def select(rows,visible=False):
    return [x for x in rows if x['available'] and (not visible or x['visible'])]


def short_id(item):
    return port.sha(item['key'].encode())[:12]


def filename(item):
    w,h=item['dimensions']
    token=short_id(item)
    ext='cub' if item['kind']=='Source' else 'tif'
    name='_'.join([item['instrument'],item['product'],item['kind'],f'{w}x{h}',token])
    return 'imagery/'+re.sub('[^A-Za-z0-9_-]','_',name)+'.'+ext


def check_files(item):
    port.require({f:ctx.stamp(f) for f in companions(item['resource'].path)}==item['stamps'],
                 'Selected files changed. Refresh the inventory and select again.')


def describe(item,cancel):
    r=item['resource']
    m=item['metadata']
    backend='ctx' if r.instrument=='CTX' else 'optical' if r.uid else 'red'
    check_files(item)
    science=port.science(r.path,cancel)
    port.inspect_staged(dict(item,backend=backend,science=science),r.path,cancel,checked=True)
    if backend=='red':
        port.require(port.supported(r.identifier) and r.instrument=='HiRISE','Unverified RED identity')
    provider={'CTX':'ASU','HiRISE':'USGS','CaSSIS':'University of Bern'}[r.instrument]
    acquisition=re.sub('_(RED|COLOR)$','',r.identifier)
    if item['observations']:acquisition=item['observations'][0]['acquisition']
    return dict(resource_id=item['key'],original_resource_id=item['original_key'],instrument=r.instrument,
                product=r.identifier,acquisition=acquisition,provider=provider,utc=item['utc'],kind=r.kind,
                format='ISIS3' if r.kind=='Source' else 'GeoTIFF',registration='unregistered',
                processing='resampled overview' if r.kind=='Overview' else r.kind,
                source=m,parent_sha256=item['parent_sha256'],science=science,spacing_m=item['spacing'],
                validity=m.get('validity') or ('Per-band masks, NoData and ISIS special pixels' if r.instrument=='CaSSIS'
                                              else 'Stored GDAL band masks and NoData'),
                display=item['display'],hide_estimated_ctx_margins=item['margins'],
                observations=item['observations'],provider_record=item['provider_record'],
                history=[e for e in item['history'] if e['event']!='apparent'],
                picks=[e for e in item['history'] if e['event']=='apparent'],files=[])


def csv_row(record,position):
    g=record['science']
    obs=next(iter(record['observations']),record['provider_record'])
    lon,lat=obs.get('point_east_north',[None,None])
    picks=record['picks']
    pick=picks[0] if len(picks)==1 else {}
    first=record['files'][0]
    units=record['source'].get('units') or ' | '.join(v or 'NA' for v in g['units'])
    if not any(g['units']) and not record['source'].get('units'):units=None
    return dict(filename=first['name'],resource_id=record['resource_id'],instrument=record['instrument'],
                acquisition_id=record['acquisition'],product_id=record['product'],provider=record['provider'],
                acquisition_utc=record['utc'],time_basis=obs.get('time_basis'),geometry_source=obs.get('provider'),
                center_lat=obs.get('center_lat'),center_lon_e=obs.get('center_lon_e'),
                query_lon_e=lon,query_lat=lat,solar_model='Mars24 at query point' if obs.get('ls_est') is not None else None,
                **{k:obs.get(k) for k in ANGLES},spacing_x_m=record['spacing_m'][0],spacing_y_m=record['spacing_m'][1],
                width=g['shape'][2],height=g['shape'][1],band_count=g['shape'][0],
                bands=' | '.join(s or 'NA' for s in g['bands']),dtype=' | '.join(g['dtype']),units=units,
                resource_type=record['kind'],format=record['format'],**position,pick_count=len(picks),
                pick_lon_e=pick.get('lon_east'),pick_lat=pick.get('lat_planetocentric'),
                parent_sha256=record['parent_sha256'],stored_sha256=first['sha256'],exported_sha256=first['sha256'],
                registration=record['registration'])


def metadata(position,records):
    data=dict(schema='org.marsexplorer.scientific-imagery/1',application=VERSION,exported=port.now(),
              position=position,resources=records)
    table=io.StringIO(newline='')
    writer=csv.writer(table)
    for index,record in enumerate(records):
        row=csv_row(record,position)
        if not index:writer.writerow(row)
        writer.writerow('NA' if v is None or v=='' else
                        "'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@'))
                        and not re.fullmatch(r'[+-]?\d+(?:\.\d+)?',v) else v
                        for v in row.values())
    return {'README.txt':README.encode(),'imagery_inventory.csv':table.getvalue().encode(),
            'provenance.json':port.encode(data)}


def write(site,items,destination,overwrite=None,cancel=None,progress=None):
    """Stream original bytes, then independently read back all members before publication."""
    destination=Path(destination)
    port.check(cancel)
    port.require(destination.suffix.lower()=='.zip' and items,'Select imagery and a ZIP destination')
    position=items[0]['position']
    port.require(position['site_id']==site.id and all(item['position']==position for item in items),
                 'Select resources from one investigation')
    total=sum(item['size'] for item in items)
    digests={}
    records=[]
    done=0
    def tick(n):
        nonlocal done
        done+=n
        if progress:progress(done,2*total)
    with port.atomic_zip(destination,total+port.META,overwrite,cancel) as stage:
        with zipfile.ZipFile(stage,'w',allowZip64=True) as z:
            for item in items:
                port.check(cancel)
                record=describe(item,cancel)
                m=item['metadata']
                for path,stamp in item['stamps'].items():
                    primary=path==item['resource'].path
                    name=filename(item)+('' if primary else '.msk')
                    port.require(name not in digests,'Duplicate export name')
                    digest=port.zip_file(z,name,path,stamp[0],cancel,tick)
                    if primary and item['resource'].uid:
                        port.require(digest==m.get('sha',m.get('sha256')),'Stored checksum mismatch')
                    digests[name]=digest
                    record['files'].append(dict(name=name,sha256=digest,bytes=stamp[0]))
                check_files(item)
                records.append(record)
            docs=metadata(position,records)
            for name,raw in docs.items():
                digests[name]=port.sha(raw)
                z.writestr(name,raw)
            sums=''.join(f'{digest}  {name}\n' for name,digest in digests.items()).encode()
            z.writestr('SHA256SUMS.txt',sums)
        with zipfile.ZipFile(stage) as z:
            port.require(z.namelist()==[*digests,'SHA256SUMS.txt'] and z.read('SHA256SUMS.txt')==sums)
            for name,digest in digests.items():
                with z.open(name) as src:
                    h,_=port.transfer(src,cancel=cancel,progress=None if name in docs else tick,limit=z.getinfo(name).file_size)
                    port.require(h==digest,'Archive verification failed')
    return destination
