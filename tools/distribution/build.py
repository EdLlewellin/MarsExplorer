"""Build a native folder bundle from the repository root in a fresh environment."""
import importlib.metadata as md
import os
from pathlib import Path
import shutil
import subprocess
import sys

here = Path(__file__).resolve().parent
root = here.parents[1]
os.chdir(root)
notices = Path('build/notices')
notices.mkdir(parents=True, exist_ok=True)
for d in md.distributions():
    name = d.name
    if name.lower() in {'pip','marsexplorer'}:
        continue
    for f in d.files or []:
        if '..' in f.parts or ('licenses' not in f.parts and not any(f.name.lower().startswith(n) for n in
                ('license','licence','copying','notice','copyright','authors'))) or f.suffix in ('.py','.pyc'):
            continue
        target = notices / name / f
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(d.locate_file(f), target)
    (notices/name).mkdir(exist_ok=True)
    (notices/name/'version.txt').write_text(f'{name} {d.version}\n', encoding='utf8')
for license_file in (Path(sys.base_prefix)/'LICENSE.txt',Path(os.__file__).parent/'LICENSE.txt'):
    if license_file.exists():
        shutil.copyfile(license_file, notices/'Python.txt')
        break

cmd = [sys.executable,'-m','PyInstaller','--noconfirm','--windowed','--onedir',
       '--noupx','--name','MarsExplorer','--specpath','build','--paths','src',
       '--paths','tools/validation','--exclude-module','tkinter',
       '--collect-all','rasterio',
       '--collect-data','certifi','--collect-data','pyproj',
       '--collect-submodules','pystac','--collect-submodules','pystac_client',
       '--collect-submodules','shapely','--recursive-copy-metadata','pystac-client']
if sys.platform == 'darwin':
    cmd += ['--icon',str(here/'MarsExplorer.icns'),'--osx-bundle-identifier','com.github.EdLlewellin.MarsExplorer']
elif sys.platform == 'win32':
    cmd += ['--icon',str(here/'MarsExplorer.ico')]
    for name in ['rasterio','shapely','pyproj']:
        folder = Path(md.distribution(name).locate_file(name+'.libs'))
        if folder.exists():
            cmd += ['--add-binary',str(folder)+':'+folder.name]
for src,dest in [('docs/MarsExplorer_User_Manual.pdf','docs'),('docs/DATA_SOURCES.md','docs'),
                 ('docs/INSTALLATION.md','docs'),('docs/PORTABLE.md','docs'),
                 ('tools/distribution/licenses','tools/distribution/licenses'),('LICENSE','.'),('THIRD_PARTY.md','.'),('build/notices','notices'),
                 ('src/marsexplorer/data/Mars_Cave_Catalog_corrected.csv','marsexplorer/data')]:
    cmd += ['--add-data',str(Path(src).resolve())+':'+dest]
subprocess.run(cmd+[str(here/'desktop.py')],check=True)
