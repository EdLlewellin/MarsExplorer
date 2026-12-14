"""Acquisitions, archive records and local resources. No display or network dependencies."""
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
import csv
import json
import math
import re
import sqlite3
import tempfile
from contextlib import closing


@dataclass(frozen=True)
class Observation:
    instrument: str
    acquisition: str


@dataclass(frozen=True)
class Product:
    instrument: str
    identifier: str
    collection: str
    ode_id: str

    @classmethod
    def from_row(cls, row):
        return cls(row['instrument'], row['product_id'].strip().upper(),
                   row.get('product_type', ''), str(row.get('ode_id') or ''))

    def parent(self, row):
        reported = str(row.get('observation_id') or '').strip().upper()
        if reported in ('UNKNOWN', 'N/A', 'NULL', 'NONE', 'UNK', '(MISSING ID)'):
            reported = ''
        if self.instrument == 'CaSSIS' and row.get('bern_acquisition'):
            reported = row['bern_acquisition']
        if self.instrument == 'CTX' and reported and reported != self.identifier:
            return None
        if self.instrument == 'HiRISE':
            match = re.fullmatch(r'([A-Z]{3}_\d{6}_\d{4})_(RED|COLOR)', self.identifier)
            if match:
                if reported and reported != match[1]:
                    return None
                reported = match[1]
        return Observation(self.instrument, reported) if reported else None


@dataclass(frozen=True)
class Resource:
    path: Path
    instrument: str
    identifier: str
    kind: str
    target: str
    spacing: float
    dimensions: tuple
    issue: str = ''
    uid: str = ''
    volume: str = ''
    archive_id: str = ''

    def key(self, root):
        return self.uid or self.path.relative_to(root).as_posix()

    @property
    def label(self):
        w, h = self.dimensions
        return f'{self.kind} · {w}×{h} px · {self.spacing:.5g} m/px'

    @staticmethod
    def provenance(path, meta):
        manifest = path.parent / 'manifest.csv'
        records = []
        issue = ''
        try:
            if manifest.exists():
                with manifest.open(encoding='utf-8-sig', newline='') as f:
                    for row in csv.DictReader(f):
                        if (row.get('tif') or '').replace('\\', '/').split('/')[-1] == path.name:
                            records.append(row)
        except (OSError, UnicodeError, csv.Error):
            issue = 'Unreadable manifest'
        sources = [meta, *records]
        ids = {r['product_id'].strip().upper() for r in sources if r.get('product_id')}
        instruments = {r['instrument'].strip().upper() for r in sources if r.get('instrument')}
        flags = {str(r[k]).lower() for r in sources for k in ('preview_only', 'overview') if r.get(k)}
        pid = next(iter(ids)) if len(ids) == 1 else ''
        if not pid or len(instruments) > 1 or len(flags) > 1:
            issue = 'Conflicting metadata' if ids else 'Missing product metadata'
        # Only the exact USGS HiRISE RED product convention is supported today.
        if re.fullmatch(r'[A-Z]{3}_\d{6}_\d{4}_RED', pid) and instruments <= {'HIRISE'}:
            instrument = 'HiRISE'
        else:
            instrument = ''
            issue = issue or 'Unsupported or uncertain product'
        kind = {'true': 'Overview', 'false': 'Native crop'}.get(next(iter(flags), ''), 'Raster')
        if len(flags) > 1:
            kind = 'Raster'
        return instrument, pid, kind, issue

    @classmethod
    def read(cls, root, raster):
        path = raster.path
        if hasattr(raster,'optical'):
            data=raster.optical
            return cls(path,data['instrument'],data['pid'],data['kind'],'',raster.res,
                       (raster.width,raster.height),'',data['uid'])
        if hasattr(raster, 'ctx'):
            data = raster.ctx
            return cls(path, 'CTX', data['pid'], data['kind'], '', raster.res,
                       (raster.width, raster.height), '', data['uid'], data['volume'], data['ode'])
        instrument, pid, kind, issue = cls.provenance(path, raster.tags)
        target=path.relative_to(root).parts[1]
        return cls(path, instrument, pid, kind, '' if target=='_portable' else target,
                   raster.res, (raster.width, raster.height), issue)


class Relationships:
    """Resolve against all records before filtering. Never choose among competing products."""
    def __init__(self, rows, resources):
        self.products = {Product.from_row(r): r for r in rows}
        self.parents = {p: p.parent(r) for p, r in self.products.items()}
        self.children = defaultdict(list)
        self.links = {}
        self.unlinked = {}
        by_id = defaultdict(list)
        for product in self.products:
            by_id[product.instrument, product.identifier].append(product)
        for resource in resources:
            matches = by_id[resource.instrument, resource.identifier]
            if resource.instrument == 'CTX':
                matches = [p for p in matches if p.collection == 'EDR' and self.parents[p]
                           and p.ode_id == resource.archive_id
                           and str(self.products[p].get('volume_id')).upper() == resource.volume]
            if resource.issue or len(matches) != 1:
                self.unlinked[resource.path] = resource.issue or (
                    'Multiple matches' if matches else 'Outside current search')
            else:
                self.children[matches[0]].append(resource)
                self.links[resource.path] = matches[0]

    def groups(self, ordered_rows):
        groups = defaultdict(dict)
        for row in ordered_rows:
            p = Product.from_row(row)
            groups[self.parents[p] or p][p] = row
        return groups

    def resources(self, products):
        return [r for p in products for r in self.children.get(p, ())]


def summary(resources):
    counts = Counter(r.kind for r in resources)
    return ', '.join(f'{n} {k.lower()}{"s" if n != 1 else ""}' for k, n in sorted(counts.items())) or 'None linked'


@dataclass
class Layer:
    visible: bool = True
    auto: bool = True
    low: float = 500
    high: float = 800

    channels: tuple = ()
    ranges: tuple = ()
    linked: bool = False

    def limits(self, raster):
        if getattr(raster,'multiband',False):
            from marsexplorer.imagery.bands import limits
            return limits(self,raster)
        return raster.contrast() if self.auto else (self.low, max(self.low + 1, self.high))


class Stack:
    """Top first. Keep unavailable entries dormant so temporary removal loses no settings."""
    def __init__(self, root):
        self.root = Path(root)
        self.file = self.root / 'cave_explorer_layers_v1.json'
        self.settings = {}
        self.rasters = {}
        self.resources = {}
        self.context = {}
        self.selected = None
        self.related = set()
        self.error = ''
        self.read_only = False
        try:
            if self.file.exists():
                data = json.loads(self.file.read_text(encoding='utf8'))
                if data['version'] != 1:
                    raise ValueError('Unknown layer settings version')
                settings = {k: Layer(**v) for k, v in data['layers']}
                for layer in settings.values():
                    if not (type(layer.visible) is type(layer.auto) is bool and
                            math.isfinite(layer.low) and math.isfinite(layer.high) and
                            type(layer.linked) is bool and len(layer.channels) in (0,1,3) and
                            all(type(i) is int and 1<=i<=16 for i in layer.channels) and
                            (not layer.ranges or len(layer.ranges) in (1,3) and
                             all(math.isfinite(a) and math.isfinite(b) and a<b for a,b in layer.ranges))):
                        raise ValueError('Invalid layer settings')
                self.context = dict(data['context'])
                self.settings = settings
            else:
                old = self.root / 'cave_explorer_map_hidden_v4_3.json'
                if old.exists():
                    hidden = json.loads(old.read_text(encoding='utf8'))
                    if not isinstance(hidden, list):
                        raise ValueError('Invalid legacy visibility list')
                    self.settings = {k.replace('\\', '/'): Layer(False) for k in hidden}
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            self.error = f'Layer settings read-only: {exc}'
            self.read_only = True

    def key(self, path):
        r = self.resources.get(path)
        return r.key(self.root) if r else path.relative_to(self.root).as_posix()

    def save(self):
        if self.read_only:
            return
        data = dict(version=1, layers=[(k, asdict(v)) for k, v in self.settings.items()],
                    context=self.context)
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf8', dir=self.root,
                                             prefix='cave_explorer_layers_', suffix='.tmp',
                                             delete=False) as f:
                json.dump(data, f, allow_nan=False, indent=2)
            Path(f.name).replace(self.file)
            self.error = ''
        except OSError as exc:
            self.error = f'Layer settings unsaved: {exc}'

    def refresh(self, paths, loader, ctx=None, optical=None):
        rasters, resources, errors = {}, {}, []
        for path in dict.fromkeys(paths):
            try:
                raster = self.rasters.get(path)
                if ctx and path in ctx:
                    if (raster is None or getattr(raster,'ctx',None)!=ctx[path]
                            or raster.mtime!=path.stat().st_mtime):
                        raster = loader(path, centric=True)
                    raster.ctx = ctx[path]
                    raster.product = raster.ctx['pid']
                    raster.overview = raster.ctx['kind'] == 'Overview'
                if raster is None or raster.mtime != path.stat().st_mtime:
                    raster = loader(path)
                if optical and path in optical:
                    raster.optical=optical[path]
                    raster.product=raster.optical['pid']
                    raster.overview=raster.optical['kind']=='Overview'
                if getattr(raster,'multiband',False):
                    from marsexplorer.imagery.bands import auto_limits
                    auto_limits(raster)
                    state=self.settings.get(Resource.read(self.root,raster).key(self.root))
                    if state and state.channels and (len(state.channels) not in (1,3) or
                            any(not 1<=i<=len(raster.band_names) for i in state.channels)):
                        raise ValueError('Invalid stored channels')
                resources[path] = Resource.read(self.root, raster)
                rasters[path] = raster
            except Exception as exc:
                errors.append(f'{path.name}: {exc}')
        self.rasters, self.resources = rasters, resources
        if self.selected not in rasters:
            self.selected = None
        self.related.intersection_update(rasters)
        new = sorted((p for p in rasters if self.key(p) not in self.settings),
                     key=lambda p: (rasters[p].res, -rasters[p].mtime, str(p)))
        if new:
            self.settings = {**{self.key(p): (Layer(False, True, 0, 255)
                                         if resources[p].instrument == 'CTX' else
                                         Layer(visible=resources[p].kind!='Source')) for p in new}, **self.settings}
            self.save()
        return errors

    def paths(self, subset=None):
        known = {self.key(p): p for p in self.rasters}
        return [known[k] for k in self.settings if k in known and (subset is None or known[k] in subset)]

    def state(self, path):
        return self.settings[self.key(path)]

    def move(self, path, step, subset=None):
        paths = self.paths(subset)
        if path not in paths:
            return
        j = paths.index(path) + step
        if 0 <= j < len(paths):
            keys = list(self.settings)
            k = self.key(path)
            dest = keys.index(self.key(paths[j]))
            keys.remove(k)
            keys.insert(dest, k)
            self.settings = {k: self.settings[k] for k in keys}
            self.save()

    def sort_resolution(self):
        ordered = sorted(self.paths(), key=lambda p: self.rasters[p].res)
        active = {self.key(p) for p in ordered}
        self.settings = {**{self.key(p): self.state(p) for p in ordered},
                         **{k: v for k, v in self.settings.items() if k not in active}}
        self.save()

    def outline(self, path):
        if path == self.selected:
            return '#ffdc52'
        if path in self.related:
            return '#00ffff'

    def paint_order(self):
        return [self.rasters[p] for p in reversed(self.paths()) if self.state(p).visible]


def composite(rgb, samples, stack):
    """Colour and source ID are assigned under exactly the same validity mask."""
    import numpy as np
    ids = np.full(rgb.shape[:2], -1, dtype='int32')
    shown = []
    for raster, x0, x1, y0, y1, data, exact in samples:
        if data.ndim==3:
            from marsexplorer.imagery.bands import paint, selected
            state=stack.state(raster.path)
            valid=paint(rgb[y0:y1,x0:x1],data,selected(state,raster),state.limits(raster))
            ids[y0:y1,x0:x1][valid]=len(shown)
            shown.append(raster)
            continue
        valid = ~np.ma.getmaskarray(data) & np.isfinite(data.data)
        lo, hi = stack.state(raster.path).limits(raster)
        gray = np.clip((data.data[valid] - lo) * 255 / (hi - lo), 0, 255).astype('uint8')
        rgb[y0:y1, x0:x1][valid] = gray[:, None]
        ids[y0:y1, x0:x1][valid] = len(shown)
        shown.append(raster)
    return ids, shown



def complete(snapshot):
    diagnostics = snapshot['diagnostics']
    return bool(diagnostics) and all(d['status'] == 'OK' for d in diagnostics)


@dataclass
class Investigation:
    key: str
    target: str
    created: str
    products: set
    incomplete: bool
    failed_refresh: str = ''

    @property
    def status(self):
        if self.failed_refresh:
            return 'Saved · refresh failed'
        return progress([self])[0]


def progress(entries):
    products = {p for entry in entries for p in entry.products}
    if not entries:
        return 'Unsearched', 0
    if any(e.incomplete or e.failed_refresh for e in entries):
        return 'Incomplete', len(products)
    return ('Products' if products else 'Empty'), len(products)


class Index:
    """Keep v4.8b query keys and raw payloads intact. Extra state is optional for old rows."""
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS searches (key TEXT PRIMARY KEY, snapshot TEXT NOT NULL, raw TEXT NOT NULL)')
            db.execute("CREATE TABLE IF NOT EXISTS investigation_v1 (key TEXT PRIMARY KEY, target TEXT, failed_refresh TEXT)")

            db.execute("""CREATE TABLE IF NOT EXISTS target_v1
                          (target TEXT PRIMARY KEY, label TEXT, assessed INTEGER DEFAULT 0)""")

    def targets(self):
        with closing(self.connect()) as db:
            return {target: (label, bool(assessed)) for target, label, assessed in
                    db.execute('SELECT target,label,assessed FROM target_v1')}

    def edit_target(self, target, *, label=None, assessed=None):
        with closing(self.connect()) as db, db:
            if label is not None and not target.startswith('LOC_'):
                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not any(db.execute(f'SELECT 1 FROM {table} WHERE target=?',(target,)).fetchone()
                           for table in ('sites_v2','investigation_v1','queries_v2','target_v1') if table in tables):
                    raise ValueError('Open the investigation before naming it')
            db.execute("INSERT OR IGNORE INTO target_v1 (target,label) VALUES (?, '')", (target,))
            if label is not None:
                db.execute('UPDATE target_v1 SET label=? WHERE target=?', (label.strip(),target))
            if assessed is not None:
                db.execute('UPDATE target_v1 SET assessed=? WHERE target=?', (bool(assessed),target))

    def connect(self):
        return sqlite3.connect(self.path, timeout=2)

    def load(self, key):
        with closing(self.connect()) as db:
            row = db.execute('SELECT snapshot FROM searches WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def save(self, key, snapshot, raw, target=None):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('SELECT snapshot FROM searches WHERE key=?', (key,)).fetchone()
            if old and complete(json.loads(old[0])) and not complete(snapshot):
                db.execute('''INSERT INTO investigation_v1 VALUES (?,?,?)
                           ON CONFLICT(key) DO UPDATE SET failed_refresh=excluded.failed_refresh''',
                           (key, target, snapshot.get('created', 'failed')))
                return False
            db.execute('INSERT OR REPLACE INTO searches VALUES (?,?,?)',
                       (key, json.dumps(snapshot, allow_nan=False), json.dumps(raw)))
            db.execute("INSERT OR REPLACE INTO investigation_v1 VALUES (?,?,'')", (key, target))
        return True

    def history(self, catalogue):
        positions = defaultdict(list)
        for r in catalogue:
            positions[round(float(r['latitude_north']), 8),
                      round(float(r['longitude_east']) % 360, 8)].append(r['candidate_id'])
        entries = []
        with closing(self.connect()) as db:
            for key, text, target, failed in db.execute(
                    'SELECT key,snapshot,target,failed_refresh FROM searches LEFT JOIN investigation_v1 USING(key)'):
                lat, lon, radius, instruments = json.loads(key)
                choices = positions[lat, round(lon % 360, 8)]
                if not target and len(choices) == 1:
                    target = choices[0]
                if target not in choices and not (target or '').startswith('LOC_'):
                    target = ''
                snap = json.loads(text)
                entries.append(Investigation(key, target, snap.get('created', ''),
                                             {Product.from_row(r) for r in snap['rows']},
                                             not complete(snap), failed or ''))
        return sorted(entries, key=lambda e: e.created, reverse=True)
