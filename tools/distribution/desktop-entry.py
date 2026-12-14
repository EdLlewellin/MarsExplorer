"""Optional Linux desktop entry for a permanent extracted folder."""
import os
from pathlib import Path

root=Path(__file__).resolve().parent
if any(c in str(root) for c in '\n\r"$`\\%'):
    raise SystemExit('Use a plain directory name without shell characters.')
entry=Path(os.environ.get('XDG_DATA_HOME',Path.home()/'.local/share'))/'applications/MarsExplorer.desktop'
entry.parent.mkdir(parents=True,exist_ok=True)
with entry.open('x',encoding='utf8') as f:
    f.write(f'[Desktop Entry]\nType=Application\nName=MarsExplorer\nExec="{root}/MarsExplorer"\n'
            f'Icon={root}/MarsExplorer.png\nTerminal=false\nCategories=Science;Education;\n')
print(entry)
