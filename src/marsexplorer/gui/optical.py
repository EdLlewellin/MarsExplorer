"""Qt entry points for offline discovery and multi-band imagery."""
import json
import shutil
from pathlib import Path
from PySide6 import QtWidgets as W
from marsexplorer.archives import bern


class OpticalActions:
    def inventory_path(self):
        key=self.settings.value('bernSnapshot','')
        if key and len(key)==64 and all(c in '0123456789abcdef' for c in key):
            return self.root/'bern'/(key+'.sqlite3')

    def bern_setup(self):
        token=self.serial
        previous=self.snapshot
        folder=self.root/'bern'
        options={'Import CSV and matching footprint TAR…':None}
        for path in folder.glob('*.sqlite3'):
            m=bern.info(path)
            options[f"{m['date']} · {m['count']:,} records · through {m['last'][:10]} · {path.stem[:12]}"]=m
        def use(m):
            self.settings.setValue('bernSnapshot',m['snapshot'])
            self.log(f"Selected Bern {m['date']} · {m['count']:,} observations")
            self.text('Bern inventory · footprint coverage only',m)
            if token==self.serial and self.site and previous and 'CaSSIS' in json.loads(previous['key'])[3]:
                self.merge_bern(self.inventory_path(),self.site.centre,previous)
            else:
                self.populate()
        if len(options)>1:
            label,ok=W.QInputDialog.getItem(self,'Bern CaSSIS','Select offline inventory',list(options),1,False)
            if not ok:return
            if options[label]:return use(options[label])
        start=Path.home()/'Downloads'
        name,_=W.QFileDialog.getOpenFileName(self,'Bern observation log',str(start/bern.LOG),'CSV (*.csv)')
        if not name:return
        log=Path(name)
        tar=log.with_name(bern.SHAPES)
        if not tar.is_file():
            name,_=W.QFileDialog.getOpenFileName(self,'Matching footprint TAR',str(log.parent),'TAR (*.tar)')
            if not name:return
            tar=Path(name)
        day,ok=W.QInputDialog.getText(self,'Bern snapshot','Provider snapshot date (YYYY-MM-DD)',
                                      text='')
        if ok:
            self.run('Index Bern inventory',lambda cancel,progress:bern.build(self.root,log,tar,day,cancel),
                     use,writer=True,cooperative=True)

    def bern_search(self):
        path=self.inventory_path()
        if not path or not path.is_file():
            self.bern_setup()
            return
        if not self.site:return
        m=bern.info(path)
        choices={'Investigation reference':(self.site.centre,None)}
        if self.point:choices['Temporary map point']=(self.point,None)
        if self.snapshot and not self.snapshot.get('portable'):
            lat,lon,*_=json.loads(self.snapshot['key'])
            choices['Displayed query centre · include its saved ODE rows']=((lon,lat),self.snapshot)
        choice,ok=W.QInputDialog.getItem(self,'Offline CaSSIS',
            f"Bern {m['date']} · {m['first'][:10]} to {m['last'][:10]}\nPoint containment only. Raster validity unknown.",
            list(choices),len(choices)-1,False)
        if not ok:return
        self.merge_bern(path,*choices[choice])

    def merge_bern(self,path,point,previous):
        cid=self.site.id
        self.serial+=1
        token=self.serial
        def ready(snap):
            if self.serial==token:
                self.snapshot=snap
                self.populate()
            self.refresh()
        self.run('Bern point search',lambda:self.db.bern_search(cid,path,point,previous),ready,pool=self.queries)


    def setup_bands(self,col):
        self.syncing=False
        self.multi=W.QGroupBox('Stored bands · display stretch')
        grid=W.QGridLayout(self.multi)
        col.addWidget(self.multi)
        self.mode_band=W.QComboBox()
        self.mode_band.addItems(['Single band','Enhanced false colour','Custom RGB'])
        grid.addWidget(self.mode_band,0,0,1,3)
        self.controls=[]
        for i in range(3):
            box=W.QComboBox()
            grid.addWidget(box,i+1,0)
            row=[box]
            for j,title in enumerate(('Low','High'),1):
                spin=W.QDoubleSpinBox()
                spin.setDecimals(8)
                spin.setRange(-1e10,1e10)
                spin.setKeyboardTracking(False)
                spin.setMinimumWidth(55)
                spin.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Fixed)
                spin.setToolTip(title+' · stored value')
                spin.valueChanged.connect(lambda _,k=i:self.band_change('range',k))
                grid.addWidget(spin,i+1,j)
                row.append(spin)
            self.controls.append(row)
            box.currentIndexChanged.connect(lambda _:self.band_change('band'))
        self.band_auto=W.QCheckBox('Auto')
        self.linked=W.QCheckBox('Linked')
        reset=W.QPushButton('Reset')
        for j,w in enumerate((self.band_auto,self.linked,reset)):
            grid.addWidget(w,4,j)
            grid.setColumnStretch(j,1)
        self.mode_band.currentIndexChanged.connect(lambda _:self.band_change('mode'))
        self.band_auto.clicked.connect(lambda:self.band_change('auto'))
        self.linked.clicked.connect(lambda:self.band_change('link'))
        reset.clicked.connect(lambda:self.band_change('reset'))
        self.multi.hide()

    def sync_bands(self,r,state):
        from marsexplorer.imagery.bands import selected
        channels=selected(state,r)
        self.syncing=True
        try:
            self.mode_band.setCurrentIndex(0 if len(channels)==1 else 1 if channels==r.default_bands and
                                            getattr(self,'custom_path',None)!=r.path else 2)
            self.mode_band.model().item(1).setEnabled(len(r.default_bands)==3)
            self.linked.setChecked(state.linked)
            self.band_auto.setChecked(not state.ranges)
            for i,(box,lo,hi) in enumerate(self.controls):
                for w in (box,lo,hi):w.setVisible(i<len(channels))
                if i>=len(channels):continue
                box.clear()
                box.addItems([('RGB'[i]+' · ' if len(channels)>1 else '')+n for n in r.band_names])
                box.setCurrentIndex(channels[i]-1)
                bounds=state.ranges[i] if state.ranges else r.band_limits[channels[i]-1]
                for w,v in zip((lo,hi),bounds):
                    w.setSingleStep(max(1e-8,(bounds[1]-bounds[0])/100))
                    w.setValue(v)
                    w.setEnabled(bool(state.ranges))
        finally:self.syncing=False

    def band_change(self,action,index=0):
        if self.syncing:return
        path=self.stack.selected
        r=self.stack.rasters.get(path)
        if not getattr(r,'multiband',False):return
        from marsexplorer.imagery.bands import selected
        state=self.stack.state(path)
        before=selected(state,r)
        if action in ('reset','mode','band'):
            self.custom_path=path if action=='mode' and self.mode_band.currentIndex()==2 else None
        if action=='reset':
            state.channels=state.ranges=()
            state.linked=False
        elif action=='mode':
            state.channels=((before[0],),r.default_bands,(1,2,min(3,len(r.band_names))))[self.mode_band.currentIndex()]
            state.ranges=()
        elif action=='band':
            state.channels=tuple(box.currentIndex()+1 for box,*_ in self.controls[:len(before)])
            state.ranges=()
        else:
            state.linked=self.linked.isChecked()
            pairs=tuple((a.value(),b.value()) for _,a,b in self.controls[:len(before)])
            if state.linked:pairs=(pairs[index],)*len(before)
            if self.band_auto.isChecked():state.ranges=()
            elif all(a<b for a,b in pairs):state.ranges=pairs
            else:self.statusBar().showMessage('High must exceed low',3000)
        self.sync_bands(r,state)
        self.save_stretch.start()
        for i in range(self.tabs.count()):
            self.tabs.widget(i).invalidate(stretch=before==selected(state,r))

    def optical_row(self):
        import re
        from marsexplorer.imagery.optical import COLOR
        from marsexplorer.core.model import Product
        if not self.chosen:return
        rows=[self.rows[k] for k in self.chosen]
        if all(r['instrument']=='CaSSIS' for r in rows):
            ids={r['product_id'] if r.get('bern') else r.get('bern_acquisition') for r in rows}
            if len(ids)!=1 or None in ids:return
            matches=[r for r in self.links.products.values() if r.get('bern') and r['product_id'] in ids]
            return matches[0] if len(matches)==1 else None
        if len(rows)!=1:return
        row=rows[0]
        if not row:return
        p=Product.from_row(row)
        if sum((q.instrument,q.identifier)==(p.instrument,p.identifier) for q in self.links.products)!=1:return
        if (p.instrument=='HiRISE' and re.fullmatch(COLOR,p.identifier) and
                               p.parent(row) and row.get('utc') and p.ode_id):
            return row

    def color_id(self):
        import re
        from marsexplorer.imagery.optical import COLOR
        value,ok=W.QInputDialog.getText(self,'USGS HiRISE COLOR','Exact product ID including _COLOR')
        if not ok:return
        pid=value.strip().upper()
        if not re.fullmatch(COLOR,pid):
            self.log('Expected a full product ID such as PSP_005770_1745_COLOR',True)
            return
        self.optical_dialog(dict(product_id=pid,instrument='HiRISE'))

    def optical_dialog(self,row,at_point=False):
        import os
        from marsexplorer.imagery import optical as op
        cid=self.site.id
        pid=row['product_id'].upper()
        cass=bool(row.get('bern'))
        lib=op.Library(self.db)
        research=Path(os.getenv('MARS_RESEARCH',Path(__file__).resolve().parents[4]/'MarsExplorer-archive-research'))
        records=[d for d in lib.records().values() if d['pid']==pid and not d.get('removed')]
        sources=[d for d in records if d['kind']=='Source']
        choices={}
        if cass:
            if pid in op.FIXTURES and (not sources or not lib.path(sources[0]).is_file()):
                choices['Register retained ARP cube · reference only']='local'
            start=research/('ARP002' if pid.startswith('MY35') else 'ARP001')/'raw'/(pid+'.cubeit.cub')
            archive='University of Bern · CaSSIS stage3 · '+' / '.join(row['bern']['Filters'].split('-'))
            status='Local cube' if sources else 'Full package required for new windows'
        else:
            if pid in op.FIXTURES:choices['Register retained ARP001 window · reference only']='local'
            start=research/'ARP001'/('second_APC075_COLOR.tif' if '004847' in pid else 'APC075_COLOR.tif')
            archive='USGS HiRISE COLOR · uncontrolled · enhanced false colour'
            status='Stored windows or bounded remote reads'
        choices['Native crop · stored grid']='Native crop'
        choices['Decimated overview']='Overview'
        if cass:choices['Full projected cube']='Source'
        if self.offline:status='Offline · local files only'
        if records:status+=f' · {len(records)} registered'
        dlg,form=self.retrieval_form(pid,archive,status)
        if cass:
            coverage={True:'Inside colour footprint · pixel validity unconfirmed',
                      False:'Outside colour footprint · try PAN or another single band',
                      None:'Colour coverage unknown'}
            form.addRow('Query point',W.QLabel(coverage[row.get('colour_coverage')]))
        points={'Investigation reference':self.site.centre}
        if self.point:points['Temporary map point']=self.point
        points['Map centre']=(self.canvas.x,self.canvas.y)
        if self.roi:points['Remembered area']=self.roi[1]
        for i,e in enumerate(self.db.evidence(cid)):
            if e['event']=='apparent' and e['product']==pid:
                points[f"Pick {i+1} · {e['utc']}"]=((e['lon_east']+180)%360-180,e['lat_planetocentric'])
        mode=W.QComboBox()
        mode.addItems(list(choices))
        pos=W.QComboBox()
        pos.addItems(list(points))
        size=W.QSpinBox()
        # 64 MiB native payload cap at the verified 4 m Bern spacing.
        channels=len(row['bern']['Filters'].split('-')) if cass else 3
        maximum=8*int((64*op.MIB/(channels*4))**.5/2) if cass else 2000
        size.setRange(10,maximum)
        size.setValue(self.roi[2] if self.roi and self.roi[2]<=maximum else 5000 if cass else 250)
        size.setSuffix(' m across')
        coords=W.QLabel()
        note=W.QLabel()
        note.setWordWrap(True)
        note.setMinimumWidth(390)
        form.addRow('Request',mode)
        form.addRow('Centre',pos)
        form.addRow('Coordinates',coords)
        form.addRow('Size',size)
        pan=W.QCheckBox('Open new imagery in PAN · single band')
        if cass and 'PAN' in row['bern']['Filters'].split('-'):
            pan.setChecked(row.get('colour_coverage') is False)
            pan.setToolTip('Use a single band when colour coverage is incomplete. Saved layers keep their display settings.')
            form.addRow(pan)
        form.addRow(note)
        options=self.area_options(form,maximum)
        def change():
            kind=choices[mode.currentText()]
            options[0].setVisible(kind=='Native crop')
            for w in (pos,coords,size):form.setRowVisible(w,kind=='Native crop')
            lon,lat=points[pos.currentText()]
            coords.setText(f'{lat:.7f}°, {lon%360:.7f}° E')
            if kind=='local':
                text='Choose an existing research file. It will be verified and referenced in place.'
            elif cass and sources:
                text='Use the stored cube. No download required.'
            elif self.offline:
                text='Only an exact saved request can be reused. For a new window, register a source or reopen online.'
            elif cass:
                text=('A saved window is reused first. Otherwise Bern supplies a complete compressed cube. '
                      'A smaller crop saves local output space but downloads the same package. '
                      f'You will see the size before deciding whether to download (limit {op.LIMIT//op.MIB} MiB).')
            else:
                text='Reuse a saved window or request USGS tiles. Smaller crops can reduce the transfer (32 MiB limit).'
            if cass and kind=='Native crop':
                text+=f'\nAbout {round(size.value()/4)} pixels across at 4 m spacing before clipping. Maximum {maximum:,} m. Start wide to locate offset features.'
            note.setText(text)
        mode.currentIndexChanged.connect(change)
        pos.currentIndexChanged.connect(change)
        size.valueChanged.connect(change)
        if at_point or self.roi:
            mode.setCurrentIndex(list(choices.values()).index('Native crop'))
        if at_point and self.point:pos.setCurrentIndex(1)
        elif self.roi:pos.setCurrentText('Remembered area')
        change()
        self.buttons(dlg,form)
        if not dlg.exec():return
        action=choices[mode.currentText()]
        centre=points[pos.currentText()]
        amount=size.value()
        single=pan.isChecked()
        keep=self.accept_area(options,centre if action=='Native crop' else None,amount,maximum)
        self.selection_epoch+=1
        guard=self.presentation()
        def done(result):
            if isinstance(result,dict):
                if self.presentation()!=guard:return
                if 'error' in result:
                    self.log(result['error'],True)
                    W.QMessageBox.warning(self,'CaSSIS source unavailable',result['error'])
                    return
                meta=result
                needed=op.required_space(meta)
                free=shutil.disk_usage(self.root).free
                request=f'{amount} m crop at {centre[1]:.7f}°, {centre[0]%360:.7f}° E' if action=='Native crop' else action
                message=(f"{cid} · {pid}\n{request}\n\n"
                         f"Download   {meta['size']/op.MIB:.1f} MiB ({meta['size']:,} bytes)\n"
                         f"Extracted cube   {meta['expanded']/op.MIB:.1f} MiB\n"
                         f"Free space   {free/op.MIB:,.0f} MiB · need {needed/op.MIB:,.0f} MiB including reserve\n\n"
                         f"All crop widths require this full download. Keep both files for reuse under {lib.folder}?\n"
                         f"Redistribution terms unconfirmed.\n{meta['url']}")
                if free<needed:
                    W.QMessageBox.warning(self,'Insufficient disk space',message)
                elif W.QMessageBox.question(self,'Download complete Bern package?',message,
                        W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)==W.QMessageBox.Yes:
                    if self.presentation()==guard:start_job(action,approved=meta)
                return
            path,hit=result
            self.log(('Reused ' if hit else 'Verified ')+pid+' for '+cid)
            def display():
                if self.presentation()==guard and path in self.stack.rasters:
                    state=self.stack.state(path)
                    names=self.stack.rasters[path].band_names
                    if single and not hit and 'PAN' in names and not state.channels and not state.ranges:
                        state.channels=(names.index('PAN')+1,)
                    self.save_layers()
                    self.show_retrieval(path,keep)
            self.refresh(display)
        def start_job(kind,external=None,approved=None):
            def work(cancel,job):
                if approved:
                    source=lib.acquire(cid,row,'Source',approved=approved,cancel=cancel,progress=job,offline=self.offline)
                    if kind=='Source':return source
                try:
                    return lib.acquire(cid,row,kind,centre,amount,external=external,
                                       cancel=cancel,progress=job,offline=self.offline)
                except op.SourceNeeded:
                    if self.offline:return dict(error='No matching window or verified cube. Register a retained cube or reopen online.')
                    if approved:raise
                    try:
                        meta=op.probe(self.root,row)
                    except Exception as exc:
                        return dict(error=str(exc))
                    op.check_cancel(cancel)
                    return meta
            self.run(pid+' · '+kind,work,done,writer=True,cooperative=True,
                     onerror=self.refresh if approved else None)
        if action=='local':
            name,_=W.QFileDialog.getOpenFileName(self,'Select verified research file',str(start),
                                                   'ISIS (*.cub)' if cass else 'USGS (*.tif)')
            if name:start_job('Source' if cass else 'Native crop',external=Path(name))
        else:start_job(action)
