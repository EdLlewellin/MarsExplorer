"""Replay only the curated Brief 006 captures. Provider data remains outside Git."""
import io
import json
import os
from pathlib import Path
import struct
import tempfile
from threading import Event
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit,parse_qs

import numpy as np
from PIL import Image
import rasterio
from rasterio.transform import Affine

from marsexplorer.archives import ctx_subset as s
from marsexplorer.imagery import ctx_resources as c
from marsexplorer.core.investigation import Investigations

BASE=Path(os.getenv('MARS_BRIEF006',Path(__file__).resolve().parents[2]/'MarsExplorer_Brief006'))/'fixtures'
PID,VOL,ODE=next(iter(c.PILOT.values()))
ROW=dict(instrument='CTX',product_type='EDR',product_id=PID,observation_id=PID,volume_id=VOL,ode_id=ODE)
POINT=(-123.8481,-3.1969)


def encode(values):
    f=io.BytesIO()
    Image.fromarray(values).save(f,'PNG')
    return f.getvalue()


class Strict(unittest.TestCase):
    def test_limits_and_seam(self):
        self.assertEqual(s.tiles([0,1,1025,10]),[(0,1,1024,10),(1024,1,1,10)])
        for size in ((1,17000),(4001,4000),(0,1)):
            with self.assertRaises(ValueError): s.tiles([0,0,*size])
        mid=np.pi*s.RADIUS
        meta=dict(scale=5,width=100,height=100,x=mid-250,y=0)
        for lon in (-.0001,359.9999):
            self.assertEqual(s.window(meta,(lon,0),100),[38,0,21,10])
        with self.assertRaises(ValueError): s.window(meta,(50,0),10)

    def test_png(self):
        a=np.arange(12,dtype='uint8').reshape(3,4)
        rgb=np.repeat(a[:,:,None],3,axis=2)
        for array in a,rgb:
            np.testing.assert_array_equal(s.png(encode(array),4,3),a)
        rgb[2,1,2]=5
        for bad in [encode(rgb),encode(a)[:-3],b'<html>',encode(a.astype('uint16')),encode(a.T)]:
            with self.assertRaises(ValueError): s.png(bad,4,3)

    def test_http_loopback(self):
        from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
        from threading import Thread
        from urllib.request import urlopen
        from urllib.error import HTTPError
        body=encode(np.arange(12,dtype='uint8').reshape(3,4))
        codes=[503,200,429,200,200,404]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_GET(self):
                code=codes.pop(0)
                self.send_response(code)
                payload=(b'false' if self.path=='/false' else body)
                self.send_header('Content-Type','image/png')
                self.send_header('Content-Length',str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.shutdown)
        def opener(request,timeout):
            response=urlopen(f'http://127.0.0.1:{server.server_port}/'+request.full_url.split('/')[-1],timeout=timeout)
            response.geturl=lambda:request.full_url
            return response
        tx=s.Transfer(opener=opener)
        with patch('marsexplorer.archives.ctx_subset.time.sleep'):
            self.assertEqual(tx.fetch(s.ENDPOINT,'png'),body)
        self.assertEqual((tx.requests,tx.used),(2,len(body)))
        with self.assertRaisesRegex(ValueError,'throttled'): tx.fetch(s.ENDPOINT,'png')
        self.assertEqual(tx.requests,3)
        with self.assertRaises(ValueError): s.png(tx.fetch(s.ENDPOINT+'/false','png'),4,3)
        with self.assertRaises(ValueError): s.Transfer(opener=opener,budget=2).fetch(s.ENDPOINT,'png')
        with self.assertRaises(HTTPError): s.Transfer(opener=opener).fetch(s.ENDPOINT,'png')

    def test_retry(self):
        with patch('time.sleep'),patch('builtins.open',side_effect=TimeoutError) as op:
            tx=s.Transfer(opener=op)
            with self.assertRaises(TimeoutError): tx.fetch(s.ENDPOINT,'png')
            self.assertEqual(tx.requests,2)
        event=Event()
        event.set()
        with self.assertRaises(InterruptedError): s.Transfer(event).check()


@unittest.skipUnless((BASE/'manifest.json').exists(),'Set MARS_BRIEF006 to external fixture package')
class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entries={e['path']:e.get('capture') for e in json.loads(
            (BASE/'manifest.json').read_text())['entries']}

    def stream(self,name):
        f=io.BytesIO((BASE/name).read_bytes())
        f.headers=self.entries[name]['headers']
        return f

    def grid(self,code):
        path=next(p for p in reversed(self.entries) if p.endswith('tiff_prefix_'+code+'.bin'))
        meta=s.Transfer().consume(self.stream(path),'prefix')
        body=(BASE/path).with_name('viewer_'+code+'.xml').read_bytes()
        url=self.entries[path]['url']
        data=dict(url=url,pid=Path(urlsplit(url).path).stem)
        name,w,h=s.viewer(body,data)
        self.assertEqual([w,h],[meta['width'],meta['height']])
        with self.assertRaises(ValueError): s.viewer(body,dict(data,pid='wrong'))
        return dict(meta,url=url,viewer_path=name)

    def tile(self,name):
        params=parse_qs(urlsplit(self.entries[name]['url']).query)
        x,y,w,h=map(int,params['region'][0].split(','))
        return s.png((BASE/name).read_bytes(),w,h),Affine.translation(x,y)

    def test_grids_and_pixels(self):
        for code in ('F22','N06','U07','F04','P02','B21'):
            meta=self.grid(code)
            if code=='B21':
                self.assertEqual(meta['prefix_length'],131072)
                with self.assertRaises(s.More):
                    s.geometry((BASE/'probe4/tiff_prefix_B21.bin').read_bytes(),meta['length'])
                continue
            for suffix in (['centre','offset_rect'] if code=='F22' else ['centre']):
                stem=code+'_'+suffix
                if code in ('F04','P02'):  # Reconstruction only, no independent reference DN.
                    tile,ref='probe4/subset_'+stem+'.png','probe4/derived_'+stem+'.tif'
                else:
                    tile,ref='probe3/subset_'+stem+'_png.png','probe3/local_'+stem+'.tif'
                a,offset=self.tile(tile)
                with rasterio.open(BASE/ref) as src:
                    self.assertEqual(s.GRID,src.crs)
                    self.assertEqual(s.grid(meta).transform*offset,src.transform)
                    np.testing.assert_array_equal(src.read(1),a)

    def test_adjacent(self):
        def tile(kind): return self.tile('probe4/subset_F22_'+kind+'.png')[0]
        self.assertEqual(tile('1024').shape,(1024,1024))
        self.assertIn(0,tile('edge'))
        np.testing.assert_array_equal(np.hstack([tile('left'),tile('right')]),tile('wide'))
        with self.assertRaises(ValueError): tile('decimated')

    def test_bad_fields(self):
        f=self.stream('probe3/tiff_prefix_F22.bin')
        b=f.read()
        length=int(f.headers['Content-Length'])
        fields={struct.unpack_from('<H',b,i)[0]:i for i in range(10,10+12*struct.unpack_from('<H',b,8)[0],12)}
        def off(tag): return struct.unpack_from('<I',b,fields[tag]+8)[0]
        for tail in (6,30,off(34736)+8):
            with self.assertRaises(s.More): s.geometry(b[:tail],length)
        for where,fmt,value in [(fields[258]+8,'H',16),(fields[339]+8,'H',2),(fields[259],'H',258),
                                (fields[324]+4,'I',0),(fields[324]+8,'I',s.CAP),
                                (fields[33550],'H',34264),(fields[339],'H',338),
                                (off(34736)+8,'d',90),(off(34735)+22,'H',2)]:
            changed=bytearray(b)
            struct.pack_into('<'+fmt,changed,where,value)
            with self.assertRaises(ValueError): s.geometry(changed,length)
        with self.assertRaises(ValueError): s.Transfer(budget=4096).consume(self.stream('probe3/tiff_prefix_F22.bin'),'prefix')
        with self.assertRaises(ValueError): c.identity(dict(ROW,observation_id='wrong'))

    def test_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            db=Investigations(root/'test.sqlite',root)
            lib=c.Library(db,root/'empty')
            meta=self.grid('F22')
            self.assertEqual(parse_qs(urlsplit(meta['url']).query),parse_qs(urlsplit(c.identity(ROW)['url']).query))
            def fetch(url,kind):
                if kind=='prefix': return meta
                w,h=map(int,parse_qs(urlsplit(url).query)['tilesize'][0].split(','))
                return encode(np.arange(w*h,dtype='uint8').reshape(h,w))
            tx=s.Transfer()
            tx.discover=lambda data:meta
            tx.fetch=fetch
            def get(size=1500,**kw):
                return lib.native('A',ROW,POINT,size,transfer=tx,**kw)
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(2) as pool:
                calls=[pool.submit(lib.native,cid,ROW,POINT,1500,transfer=tx) for cid in ('A','B')]
                path,second=[f.result() for f in calls]
            self.assertEqual(path,second)
            self.assertEqual({db.evidence(cid)[0]['reused'] for cid in ('A','B')},{False,True})
            with rasterio.open(path) as src:
                self.assertEqual(src.crs,s.GRID)
                self.assertEqual(src.read(1)[0,0],0)
                self.assertIsNone(src.nodata)
                self.assertIn('unknown',json.loads(src.tags()['ctx_provenance'])['validity'])
            self.assertEqual(path,lib.native('B',ROW,POINT,1500,offline=True))
            self.assertEqual(len(lib.records()),1)
            with self.assertRaises(ValueError): lib.native('B',dict(ROW,ode_id='23'),POINT,1500)
            with patch.object(tx,'discover',return_value=dict(meta,length=1)):
                with self.assertRaisesRegex(ValueError,'changed'): get(1100)
            with patch.object(tx,'fetch',side_effect=lambda u,k:dict(meta,length=1) if k=='prefix' else fetch(u,k)):
                with self.assertRaisesRegex(ValueError,'changed'): get(1200)
            event=Event()
            def cancel(path):
                event.set()
                return '0'*64
            with patch.object(c,'digest',side_effect=cancel):
                with self.assertRaises(InterruptedError): get(1000,cancel=event)
            with patch.object(c.os,'link',side_effect=FileExistsError):
                with self.assertRaises(FileExistsError): get(1000)
            with patch.object(db,'link_resource',side_effect=RuntimeError('SQLite error')):
                with self.assertRaises(RuntimeError): get(1000)
            self.assertEqual(len(lib.records()),1)
            self.assertEqual(list(lib.derived.iterdir()),[path])
            self.assertEqual(lib.native('C',ROW,POINT,1500.001,offline=True),path)
