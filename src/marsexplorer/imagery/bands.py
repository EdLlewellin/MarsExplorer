"""Scientific band-major samples, independent validity and disposable RGB."""
import numpy as np
import rasterio
from rasterio.windows import Window

SPECIAL={0xff7ffffb:'NULL',0xff7ffffc:'LRS',0xff7ffffd:'LIS',0xff7ffffe:'HIS',0xff7fffff:'HRS'}
COLOR_CODES={0:'NULL',1:'LRS',2:'LIS',1022:'HIS',1023:'HRS'}


def masked(data):
    valid=~np.ma.getmaskarray(data) & np.isfinite(data.data)
    if data.dtype==np.float32:
        valid &= data.data.view('uint32')<0xff7ffffb
    return np.ma.array(data.data,mask=~valid,copy=False)


def describe(raster,src):
    raster.band_names=tuple(v or f'Band {i}' for i,v in enumerate(src.descriptions,1))
    raster.scales=src.scales
    raster.offsets=src.offsets
    raster.units=src.units
    raster.dtype=src.dtypes[0]
    raster.multiband=src.count>1
    if not raster.multiband:return
    if src.count>16:raise ValueError('Unsupported number of bands')
    names=raster.band_names
    blue='BLU' if 'BLU' in names else 'BLUE-GREEN'
    raster.default_bands=tuple(names.index(k)+1 for k in ('NIR','RED',blue)) if (
        'NIR' in names and 'RED' in names and blue in names) else (1,)
    raster.band_limits=None


def auto_limits(raster):
    if raster.band_limits is None:
        with rasterio.open(raster.path) as src:
            data=masked(src.read(out_shape=(src.count,min(320,src.height),min(320,src.width)),masked=True))
        result=[]
        for band in data:
            v=band.compressed()
            lo,hi=map(float,np.percentile(v,[1,99])) if v.size else (0.,1.)
            result.append((lo,hi if hi>lo else lo+1))
        raster.band_limits=tuple(result)
    return raster.band_limits


def selected(state,raster):
    return tuple(state.channels or raster.default_bands)


def limits(state,raster):
    channels=selected(state,raster)
    if state.ranges and len(state.ranges)==len(channels):
        return tuple(tuple(pair) for pair in state.ranges)
    values=auto_limits(raster)
    return tuple(values[i-1] for i in channels)


def paint(rgb,data,channels,stretch,owned=None):
    """The same channel mask governs paint and ownership. Limit scratch to strips."""
    valid=np.ones(data.shape[1:],dtype=bool) if owned is None else owned
    if owned is None:
        for i in channels:valid &= ~np.ma.getmaskarray(data[i-1])
    for j,(i,(lo,hi)) in enumerate(zip(channels,stretch)):
        for y in range(0,len(valid),128):
            sl=slice(y,y+128)
            m=valid[sl]
            values=data.data[i-1,sl][m].astype('float64')
            gray=np.clip((values-lo)*255/(hi-lo),0,255).astype('uint8')
            if len(channels)==1:rgb[sl][m]=gray[:,None]
            else:rgb[sl,:,j][m]=gray
    return valid


def details(raster,pixel):
    result=[]
    wave=getattr(raster,'optical',{}).get('wavelengths_nm') or []
    for i,(name,v) in enumerate(zip(raster.band_names,pixel.data)):
        code=SPECIAL.get(int(np.float32(v).view('uint32'))) if raster.dtype=='float32' else COLOR_CODES.get(int(v))
        result.append(dict(name=name,wavelength_nm=wave[i] if i<len(wave) else None,stored=v.item() if np.isfinite(v) else str(v),
                           valid=not bool(np.ma.getmaskarray(pixel)[i]),special=code,
                           unit=raster.units[i],scale=raster.scales[i],offset=raster.offsets[i]))
    return result


def inspect(raster,x,y):
    with rasterio.open(raster.path) as src:
        if not 0<=x<src.width or not 0<=y<src.height:raise ValueError('Pixel outside source')
        return details(raster,masked(src.read(window=Window(x,y,1,1),masked=True))[:,0,0])
