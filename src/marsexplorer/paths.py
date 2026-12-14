"""Installed resources and working storage. Resolving paths does not create files."""
import os
import sys
from pathlib import Path
from importlib.resources import files

CATALOGUE = Path(str(files('marsexplorer.data').joinpath('Mars_Cave_Catalog_corrected.csv')))
GUIDE = (Path(sys._MEIPASS) / 'docs' / 'MarsExplorer_User_Manual.pdf'
         if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2] / 'README.md')


def local_root():
    return Path(os.environ.get('LOCALAPPDATA', Path.home()/'.local'/'share'))/'MarsCaveExplorer'


def legacy_db():
    return local_root()/'observation_index_v4_8b.sqlite3'


def workspace(explicit=None):
    if explicit is not None:
        return Path(explicit).expanduser().resolve()
    root = Path(os.environ.get('MARSEXPLORER_WORKSPACE', Path.home()/'code'/'MarsExplorer-data'/'workspace')).expanduser()
    if not root.is_absolute():
        raise ValueError('MARSEXPLORER_WORKSPACE requires an absolute path')
    return root


def database(root):
    return root/'history.sqlite3'


def source_dir(private=None):
    return (private if private is not None else local_root())/'individual_sources'/'ctx'


def mosaic_cache(private=None):
    if private is not None:
        return private/'ctx'
    if os.name == 'nt':
        return local_root()/'cache'/'ctx'
    return Path(os.environ.get('XDG_CACHE_HOME', Path.home()/'.cache'))/'MarsCaveExplorer'/'ctx'
