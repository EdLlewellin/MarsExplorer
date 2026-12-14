"""Create small, clearly marked offline training examples. No catalogue or network access."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import rasterio
from rasterio.transform import from_origin

from marsexplorer.core.investigation import Investigations
from marsexplorer.core.model import Stack
from marsexplorer.core import portable
from marsexplorer.imagery import raster as im, ctx_resources as ctx


def examples(directory):
    directory.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory() as tmp:
        root=Path(tmp).resolve()
        db=Investigations(root/'history.sqlite3',root)
        site=db.open_site(im.free_location(0,180))
        cid=site.id
        db.edit_target(cid,label='Synthetic example · shadow and mask',assessed=True)
        db.set_reference(site,(-179.99995,0))
        (root/portable.NOTES).write_text(json.dumps({cid:'Synthetic data for testing only. The darker circle and masked diagonal are artificial. No provider product exists.'}))
        pid='SYN_000001_0000_RED'
        key=site.query(1,['HiRISE'])
        row=dict(product_id=pid,observation_id=pid[:-4],instrument='HiRISE',product_type='Synthetic',
                 coverage='Contains target',rings=[],sun_azimuth_est=None,sun_elevation_est=None)
        db.save(key,dict(key=key,created=portable.now(),rows=[row],diagnostics=[
            dict(status='Incomplete',message='Training data only')]),{},cid)
        db.search(cid,key,offline=True)
        path=root/'crops_v4'/cid/'synthetic'/(pid+'.tif')
        path.parent.mkdir(parents=True)
        y,x=np.mgrid[-256:256,-256:256]
        data=(1400+130*np.cos((x-y)/37)+60*np.sin(y/18)+np.random.default_rng(8).normal(0,25,x.shape))
        data[x*x+y*y<75**2]*=.3
        with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=False),rasterio.open(path,'w',driver='GTiff',
                crs='+proj=eqc +lon_0=180 +R=3396190 +units=m +type=crs',transform=from_origin(-256,256,1,1),
                width=512,height=512,count=1,dtype='uint16',compress='deflate') as out:
            out.write(data.astype('uint16'),1)
            out.write_mask((abs(x-y-165)>10).astype('uint8')*255)
            out.update_tags(product_id=pid,preview_only='False',synthetic='True')
        stack=Stack(root)
        assert not stack.refresh([path],im.MapRaster)
        db.associate(cid,stack.resources[path])
        db.apparent(cid,path,site.reference)
        for full in (False,True):
            variant='full' if full else 'light'
            archive=directory/('Synthetic-'+variant+'.marsinvestigation')
            start=perf_counter()
            plan=portable.collect(db,ctx.Library(db,root/'sources'),stack,site,[-180,0,75000],full)
            portable.write(plan,archive)
            exported=perf_counter()
            dest=root/variant
            dest.mkdir()
            receiver=Investigations(dest/'history.sqlite3',dest)
            layers=Stack(dest)
            _,fingerprint=portable.preview(archive,receiver,layers,[])
            restored,report=portable.restore(archive,receiver,ctx.Library(receiver,dest/'sources'),layers,[],fingerprint)
            assert restored==cid
            print(variant,archive.stat().st_size,'bytes · export %.3f s · preview + import %.3f s'%
                  (exported-start,perf_counter()-exported),list(report.values()))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination',type=Path)
    examples(parser.parse_args().destination.resolve())
