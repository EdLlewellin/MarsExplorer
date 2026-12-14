"""Archive a native onedir build preserving shared libraries, modes and symlinks."""
import hashlib
from pathlib import Path
import platform
import subprocess
import sys
import zipfile

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root/'src'))
from marsexplorer import VERSION

system = platform.system()
arch = {'amd64':'x86_64','aarch64':'arm64'}.get(platform.machine().lower(), platform.machine().lower())
name = f"MarsExplorer-v{VERSION}-{'macOS' if system=='Darwin' else system}-{arch}"
dist = root/'dist'
folder = dist/('MarsExplorer.app' if system=='Darwin' else 'MarsExplorer')
assert folder.is_dir()
archive = dist/(name + '.zip')
if system=='Darwin':
    subprocess.run(['ditto','-c','-k','--keepParent',str(folder),str(archive)],check=True)
elif system=='Linux':
    import shutil
    for f in ('MarsExplorer.png','desktop-entry.py'):
        shutil.copyfile(root/'tools/distribution'/f,folder/f)
    archive = dist/(name+'.tar.gz')
    subprocess.run(['tar','-czf',archive.name,folder.name],cwd=dist,check=True)
else:
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.rglob('*')):
            if f.is_file():
                z.write(f,f.relative_to(dist).as_posix())
with archive.open('rb') as f:
    digest = hashlib.file_digest(f,'sha256').hexdigest()
archive.with_name(archive.name+'.sha256').write_text(digest+'  '+archive.name+'\n',encoding='ascii')
print(archive.name, digest)
