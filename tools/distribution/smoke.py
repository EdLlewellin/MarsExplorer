"""Isolated packaged checks. Only the optional online check contacts an archive."""
from pathlib import Path
import tempfile
import time
import zipfile


def verify(output, online):
    import numpy as np
    import rasterio
    from rasterio.shutil import copy
    from rasterio.transform import from_origin
    from marsexplorer.gui import main_window as qt
    from marsexplorer import paths, VERSION
    from marsexplorer.imagery import raster, bands
    from marsexplorer.core import imagery_export as ex, portable
    import portable_example

    def log(*items):
        print(*items, file=output, flush=True)

    log(VERSION)
    assert paths.GUIDE.read_bytes().startswith(b'%PDF')
    app = qt.application()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        win = qt.Window(root, root/'history.sqlite3', offline=True,
                        cache=root/'ctx', source_dir=root/'sources')
        try:
            win.show()
            win.open_site(win.catalogue['APC075'])
            start = time.monotonic()
            while win.tasks or win.scanning or time.monotonic()-start < 1:
                app.processEvents()
                time.sleep(.01)
                assert time.monotonic()-start < 60
            assert win.site.id == 'APC075' and len(win.records) == 1062
            assert not win.grab().isNull() and not win.windowIcon().pixmap(32,32).isNull()
            log('Qt, icon, Jeanne, catalogue, manual')
            with rasterio.Env() as env:
                assert {'COG','GTiff','ISIS3'} <= env.drivers().keys()
            sample = np.arange(3*128*128, dtype='float32').reshape(3,128,128)
            for driver, ext in [('GTiff','tif'), ('ISIS3','cub')]:
                path = root/('sample.'+ext)
                with rasterio.open(path,'w',driver=driver, width=128,height=128,count=3,
                        dtype='float32', crs='+proj=eqc +R=3396190 +units=m +type=crs',
                        transform=from_origin(-256,256,4,4)) as dest:
                    dest.write(sample)
                    if ext == 'tif':
                        dest.write_mask((sample[0]>0).astype('uint8')*255)
                with rasterio.open(path) as src:
                    assert np.array_equal(src.read(),sample) and src.crs
                    forward,reverse = raster.transforms(src.crs)
                    assert np.allclose(reverse.transform(*forward.transform(1,2)), (1,2))
                    if ext == 'tif':
                        assert bands.masked(src.read(masked=True)).mask[:,0,0].all()
                log(driver, 'three bands and Mars projection')
            copy(root/'sample.tif',root/'cloud.tif',driver='COG')
            with rasterio.open(root/'cloud.tif') as src:
                assert np.array_equal(src.read(),sample)
            log('COG and validity mask')
            portable_example.examples(root/'cases')
            archive = next(p for p in (root/'cases').glob('*.marsinvestigation') if p.stat().st_size>100000)
            _, fingerprint = portable.preview(archive,win.db,win.stack,win.records)
            cid, report = portable.restore(archive,win.db,win.library,win.stack,win.records,fingerprint)
            assert report and (root/'history.sqlite3').is_file()
            log('Portable import and external workspace',cid)
            site = win.db.open_site(raster.free_location(0,180))
            stack = qt.Stack(root)
            assert not stack.refresh(list(raster.all_cached(root)),raster.MapRaster)
            items = ex.select(ex.inventory(win.db,win.library,stack,site))
            assert items
            ex.write(site,items,root/'images.zip')
            with zipfile.ZipFile(root/'images.zip') as z:
                assert 'imagery_inventory.csv' in z.namelist() and z.testzip() is None
            log('Scientific ZIP export')
            if online:
                import requests
                with requests.get(raster.API,timeout=20,stream=True) as response:
                    response.raise_for_status()
                    assert next(response.iter_content(512))
                log('HTTPS USGS STAC')
        finally:
            win.close()
            for pool in (win.pool,win.tile_pool,win.render_pool,win.writers):
                pool.shutdown(wait=True)
            app.processEvents()
    log('PASS')
