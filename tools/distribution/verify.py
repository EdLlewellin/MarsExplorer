"""Exercise the actual unpacked distribution from a fresh working directory."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

folder=Path(sys.argv[1]).resolve()
exe=folder/('MarsExplorer.exe' if os.name=='nt' else 'Contents/MacOS/MarsExplorer'
            if sys.platform=='darwin' else 'MarsExplorer')
env={k:v for k,v in os.environ.items() if k not in
     ('PYTHONHOME','PYTHONPATH','VIRTUAL_ENV','PROJ_LIB','PROJ_DATA','GDAL_DATA','QT_PLUGIN_PATH')}
if sys.platform.startswith('linux'):
    env['QT_QPA_PLATFORM']='offscreen'
with tempfile.TemporaryDirectory() as tmp:
    out=Path(tmp)/'smoke.txt'
    r=subprocess.run([str(exe),'--self-test-online' if '--online' in sys.argv else '--self-test'],
                     cwd=tmp,env=env,timeout=180)
    text=out.read_text(encoding='utf8') if out.exists() else 'Missing test result'
    print(text)
    if r.returncode or not text.rstrip().endswith('PASS'):
        raise SystemExit(1)
