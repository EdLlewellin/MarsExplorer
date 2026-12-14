"""Individual CTX retrieval and shared local-resource operations for the Qt workspace."""
from pathlib import Path
import os
import shutil
import subprocess

from PySide6 import QtCore as C, QtGui as G, QtWidgets as W

import marsexplorer.imagery.ctx_resources as ctx
from marsexplorer.gui.panels import combo, Tree


class ResourceActions:
    def setup_resources(self,folder):
        default=ctx.pilot.default_source_dir()
        folder=folder or self.settings.value('ctxFolder',str(default))
        self.library=ctx.Library(self.db,folder)
        self.ctx_files={}
        self.ctx_issues={}
        self.resolved={}

    def resource_actions(self):
        a=self.action
        a('screen','Retrieve CTX at remembered area',self.screen_selected,key='Ctrl+Shift+R')
        a('endscreen','Clear retrieval area and restore layers',self.end_screen)
        a('unlink','Remove from current investigation',self.unlink)
        a('delete','Delete local imagery…',self.delete_resource)
        a('showfile','Show file in Explorer',self.show_file)
        a('folder','Choose CTX source folder…',self.choose_folder)
        a('inventory','CTX source inventory…',self.inventory_dialog)
        a('margins','Hide CTX row-edge zeros on map (estimated)',self.margins,check=True).setChecked(
            self.stack.context.get('CTX edge zeros',False))

    def margins(self):
        self.switch('CTX edge zeros',self.actions['margins'].isChecked())

    def choose_folder(self):
        if self.downloading or self.scanning or self.tabs.count()>1:
            self.log('Wait for inventory and jobs, then close inspectors before switching storage.',True)
            return
        dest=W.QFileDialog.getExistingDirectory(self,'Choose full CTX source storage. Files will stay in place.',
                                                str(self.library.folder))
        if dest and not self.downloading and not self.scanning and self.tabs.count()==1:
            self.settings.setValue('ctxFolder',dest)
            self.library=ctx.Library(self.db,Path(dest))
            self.point_raster=None
            self.refresh()

    def inventory_dialog(self):
        dialog=W.QDialog(self,windowTitle='Individual CTX · source inventory')
        layout=W.QVBoxLayout(dialog)
        layout.addWidget(W.QLabel(str(self.library.folder)))
        listing=Tree(['Acquisition / file','Kind','MiB','Status','Investigations'],[254,120,65,235,200])
        layout.addWidget(listing)
        total=derived=0
        recorded=set()
        for d in self.library.records().values():
            p=self.library.path(d)
            recorded.add(p)
            present=p in self.ctx_files and self.ctx_files[p]['uid']==d['uid']
            if present:
                if d['kind']==ctx.FULL: total+=d['size']
                else: derived+=d['size']
            state=('Managed' if self.ctx_files[p]['managed'] else 'Referenced in place') if present else (
                'Removed' if d.get('removed') else self.ctx_issues.get(p,'Missing'))
            sites=', '.join(sorted(cid for cid,path in self.associations if path==p))
            entry=listing.add(d,[d['pid'],d['kind'],round(d['size']/ctx.MIB,2),state,sites or '—'])
            entry.setToolTip(0,str(p))
        for p,message in self.ctx_issues.items():
            if p not in recorded: listing.add(None,[p.name,'Unverified','—',message,'—'])
        layout.addWidget(W.QLabel(f'Available strips   {total/ctx.MIB:.1f} MiB      Derivatives   {derived/ctx.MIB:.1f} MiB'
                                  '      ·      Double-click for provenance'))
        def details(*args):
            d=listing.key()
            if d:
                dialog.reject()
                self.text('CTX provenance',dict(d,location=str(self.library.path(d))))
        listing.itemDoubleClicked.connect(details)
        change=W.QPushButton('Choose source folder…')
        change.clicked.connect(lambda:(dialog.reject(),self.choose_folder()))
        layout.addWidget(change)
        dialog.resize(920,440)
        dialog.exec()

    def show_file(self):
        path=self.stack.selected
        if path and path.is_file():
            if os.name=='nt': subprocess.Popen(['explorer.exe','/select,',str(path)])
            else: G.QDesktopServices.openUrl(C.QUrl.fromLocalFile(str(path.parent)))

    def unlink(self):
        path=self.stack.selected
        if self.site and (self.site.id,path) in self.associations:
            self.db.detach(self.site.id,self.stack.resources[path])
            self.refresh()
            self.log('Link removed. The stored file and global layer remain available.')

    def delete_resource(self):
        path=self.stack.selected
        if not path: return
        if self.tabs.count()>1 or self.scanning or self.downloading:
            self.log('Close inspectors and wait for resource jobs before removal.',True)
            return
        resource=self.stack.resources[path]
        library=self.library
        def confirm(plan):
            if library!=self.library or self.stack.selected!=path: return
            erase=bool(plan['files'])
            title='Delete permanently?' if erase else 'Remove external reference?'
            message=('Permanent deletion for ALL investigations. No Recycle Bin.' if erase else
                     'Remove this reference for ALL investigations. The external file will remain on disk.')
            message+=f"\n\n{resource.kind} · {resource.identifier}\n{path}\n{plan['bytes']:,} bytes"
            message+='\nInvestigations   '+(', '.join(plan['sites']) or 'None')
            message+='\nRetained derivatives   '+(', '.join(plan['retained_derivatives']) or 'None known')
            if erase: message+='\nFiles to delete\n'+'\n'.join(plan['files'])
            if W.QMessageBox.question(self,title,message,W.QMessageBox.Yes|W.QMessageBox.No,
                                     W.QMessageBox.No)!=W.QMessageBox.Yes: return
            if self.downloading or self.scanning or self.tabs.count()>1: return
            def finish(*args):
                if self.point_raster and self.point_raster.path==path: self.point_raster=None
                self.refresh()
            self.run('Removing resource',lambda:library.remove(resource,plan),finish,onerror=finish,writer=True)
        self.run('Checking dependencies',lambda:library.plan(resource),confirm,writer=True,phase='Checking')

    def ctx_row(self):
        if len(self.chosen)!=1: return None
        row=self.rows.get(self.chosen[0])
        if not row or row.get('instrument')!='CTX': return None
        try: data=ctx.identity(row)
        except ValueError: return None
        if sum(p.instrument=='CTX' and p.identifier==data['pid'] for p in self.links.products)!=1:
            return None
        return row

    def retrieval_form(self,product,archive,availability):
        dialog=W.QDialog(self,windowTitle='Retrieve imagery')
        form=W.QFormLayout(dialog)
        form.addRow('Investigation',W.QLabel(self.site.id))
        form.addRow('Product',W.QLabel(product))
        form.addRow('Archive',W.QLabel(archive))
        form.addRow('Availability',W.QLabel(availability))
        return dialog,form

    def area_options(self,form,maximum):
        remember=W.QCheckBox('Remember this area for subsequent observations')
        remember.setObjectName('rememberArea')
        remember.setToolTip('Reuse the exact centre and requested width for native crops until you change investigation.')
        remember.setChecked(self.roi is not None and self.roi[2]<=maximum)
        keep=W.QCheckBox('Keep current map position and scale')
        keep.setObjectName('keepMapView')
        keep.setToolTip('Show this result temporarily on top. Clear the override from the Imagery menu.')
        keep.setChecked(self.keep_map)
        if self.roi and self.roi[2]>maximum:
            form.addRow(W.QLabel(f'Remembered width {self.roi[2]:,} m exceeds the {maximum:,} m limit.\n'
                                 'Choose a smaller width. Check Remember to replace the saved area.'))
        form.addRow(remember)
        form.addRow(keep)
        return remember,keep

    def accept_area(self,options,centre,width,maximum):
        remember,keep=options
        if centre is not None:
            if remember.isChecked():
                self.roi=(self.site.id,tuple(centre),width)
            elif self.roi and self.roi[2]<=maximum:
                self.roi=None
        self.keep_map=keep.isChecked()
        self.header()
        return self.keep_map

    def show_retrieval(self,path,keep):
        self.screen_path=path if keep else None
        if not keep:
            self.stack.state(path).visible=True
            self.save_layers()
        self.select_layer(path)
        self.layer_list()
        self.header()
        if keep:
            self.tabs.setCurrentIndex(0)
            self.canvas.invalidate()
            self.statusBar().showMessage('Temporary top layer · Imagery → Clear retrieval area and restore layers',6000)
        else:
            self.extent(path)

    def ctx_dialog(self,row,at_point=False):
        data=ctx.identity(row)
        pid=data['pid']
        lib=self.library
        token,cid=self.serial,self.site.id
        matches=[d for d in self.ctx_files.values() if d['kind']==ctx.FULL and
                 d['url']==data['url'] and d['ode']==data['ode']]
        multiple=len(matches)>1
        if multiple:
            choice,ok=W.QInputDialog.getItem(self,'Select CTX representation',pid,
                                             [d['file'] for d in matches],0,False)
            if not ok: return
            matches=[d for d in matches if d['file']==choice]
        local=matches[0] if matches else None
        remote=self.resolved.get(data['url'])
        status='Local full strip' if local else 'Metadata only'
        if remote and not local:
            size=remote['size']
            status=('Remote · byte ranges' if remote['ranges'] else 'No TIFF ranges · native PNG available to try')
            if size: status+=f' · {size/ctx.MIB:.1f} MiB'
        dialog,form=self.retrieval_form(pid,f"ODE {data['ode']}   ·   {data['volume']} EDR → ASU projected TIFF",status)
        if local:
            form.addRow('File',W.QLabel(local['file']))
            form.addRow(W.QLabel('Use Layers → Hide estimated CTX margins for a map-only preview.'))
        if not self.offline:
            viewer=W.QPushButton('Open acquisition in ASU Viewer…')
            viewer.clicked.connect(lambda:G.QDesktopServices.openUrl(C.QUrl(ctx.pilot.asu_page(pid))))
            form.addRow(viewer)
        if not local and not self.offline:
            check=W.QPushButton('Check ASU ranges / full size')
            def probe():
                dialog.reject()
                def done(result):
                    self.resolved[data['url']]=result
                    self.log(pid+' · '+result['diagnostic'])
                    if self.serial==token and self.library==lib: self.populate()
                self.run('Checking ASU · '+pid,lambda:ctx.probe(row),done,writer=True,phase='Checking')
            check.clicked.connect(probe)
            form.addRow(check)
            grid=W.QPushButton('Check native grid / accept current ASU version')
            def check_grid():
                dialog.reject()
                self.run('CTX grid · '+pid,lambda cancel,progress:lib.check_grid(
                    row,ctx.subset.Transfer(cancel,progress)),lambda meta:self.log(
                    f"{pid} · {meta['width']} × {meta['height']} · {meta['scale']:.5g} m/px"),
                    writer=True,cooperative=True,phase='Checking')
            grid.clicked.connect(check_grid)
            form.addRow(grid)
            verify=W.QPushButton('Verify an existing TIFF in the source folder…')
            def verify_file():
                name,_=W.QFileDialog.getOpenFileName(dialog,'Verify against ASU',str(lib.folder),'GeoTIFF (*.tif *.tiff)')
                if not name: return
                dialog.reject()
                self.ctx_job(pid,token,lambda cancel,progress:lib.attach(cid,lib.import_local(row,Path(name),cancel),reused=True))
            verify.clicked.connect(verify_file)
            form.addRow(verify)
        details=W.QPushButton('Source information and diagnostics…')
        details.clicked.connect(lambda:(dialog.reject(),self.text('CTX source',local or remote or data)))
        form.addRow(details)
        if not local and remote and not self.offline:
            download=W.QPushButton('Download and retain full source…')
            def authorise():
                parent=next((p for p in [lib.folder,*lib.folder.parents] if p.exists()),None)
                if not parent:
                    self.log('Storage drive unavailable',True)
                    return
                dest=lib.folder/ctx.pilot_name(data)
                free=shutil.disk_usage(parent).free
                size=remote['size']
                expected=f'{size:,} bytes' if size else 'Unknown'
                message=(f'ASU prj_full · {pid}\n{dest}\nExpected   {expected}\nFree   {free/ctx.MIB:,.0f} MiB'
                         f'\nHard limit   {ctx.LIMIT/ctx.MIB:g} MiB\nRetain for reuse across investigations?')
                if W.QMessageBox.question(dialog,'Authorise full CTX download',message,
                        W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)!=W.QMessageBox.Yes: return
                dialog.reject()
                self.ctx_job(pid,token,lambda cancel,progress:lib.attach(
                    cid,lib.download(row,remote,cancel,progress),reused=False))
            download.clicked.connect(authorise)
            form.addRow(download)
        form.addRow(W.QLabel('Native crop · stored first, then local strip, then bounded ASU PNG.\n'
                             'PNG preserves zeros. Original mask unknown. No automatic full download.'
                             if not self.offline else 'Offline · matching stored crops or verified local strips only.'))
        choices=[('Native crop at reference',self.site.centre)]
        if self.point: choices.append(('Native crop at map point',self.point))
        choices.append(('Native crop at map centre',(self.canvas.x,self.canvas.y)))
        if self.roi:choices.append(('Native crop at remembered area',self.roi[1]))
        for event in self.db.evidence(cid):
            if event['event']=='apparent':
                choices.append((f"Pick · {event['product']} · {event['utc'][:19]}",
                                (event['lon_east'],event['lat_planetocentric'])))
        ranges=remote and remote['ranges'] and not self.offline
        if local or ranges: choices.append(('Decimated overview',None))
        if not local and ranges:
            choices.append(('Versioned range crop at reference',self.site.centre))
        if local: choices.append(('Display and associate full strip','full'))
        mode=combo([name for name,_ in choices])
        mode.setMinimumContentsLength(34)
        if at_point and self.point: mode.setCurrentIndex(1)
        elif self.roi:mode.setCurrentText('Native crop at remembered area')
        amount=W.QSpinBox()
        coords=W.QLabel()
        form.addRow('Request',mode)
        form.addRow('Centre',coords)
        form.addRow('Size',amount)
        if self.point_raster: form.addRow('At map point',W.QLabel(self.point_raster.product))
        options=self.area_options(form,30000)
        def update():
            centre=choices[mode.currentIndex()][1]
            coords.setText(f'{centre[1]:.7f}°, {centre[0]%360:.7f}° E' if isinstance(centre,tuple) else 'Whole strip')
            amount.setEnabled(centre!='full')
            amount.setRange(10,6000 if centre is None else 30000)
            amount.setSuffix(' px maximum side' if centre is None else ' m across')
            amount.setValue(2000 if centre is None else self.roi[2] if self.roi else 5000)
            options[0].setVisible(isinstance(centre,tuple))
        update()
        mode.currentIndexChanged.connect(update)
        self.buttons(dialog,form)
        if not dialog.exec() or self.serial!=token or lib!=self.library: return
        centre=choices[mode.currentIndex()][1]
        size=amount.value()
        offline=self.offline
        standard=centre is not None and not mode.currentText().startswith('Versioned') and not multiple
        def request(cancel,progress):
            if centre=='full': return lib.attach(cid,local,reused=True)
            if standard:
                return lib.native(cid,row,centre,size,cancel,progress,offline=offline)
            return lib.derive(cid,row,local,centre,size,centre is None,remote,cancel)
        keep=self.accept_area(options,centre if isinstance(centre,tuple) else None,size,30000)
        self.ctx_job(pid,token,request,screen=keep)

    def presentation(self):
        c=self.canvas
        return self.serial,self.selection_epoch,self.stack.selected,self.tabs.currentIndex(),c.x,c.y,c.z

    def end_screen(self):
        self.selection_epoch+=1
        self.screen_path=self.roi=None
        self.keep_map=False
        self.layer_list()
        self.canvas.invalidate()
        self.header()

    def screen_selected(self):
        row=self.ctx_row()
        if not row or not self.site: return
        if not self.roi or self.roi[0]!=self.site.id: return
        cid,centre,size=self.roi
        lib,offline=self.library,self.offline
        self.ctx_job(row['product_id'],self.serial,lambda cancel,progress:lib.native(
            cid,row,centre,size,cancel,progress,offline=offline),screen=True)

    def ctx_job(self,pid,token,job,screen=None):
        if screen is None:screen=self.keep_map
        self.selection_epoch+=1
        guard=self.presentation()
        def done(path):
            def display():
                if token!=self.serial or guard!=self.presentation() or path not in self.stack.rasters: return
                self.show_retrieval(path,screen)
            self.refresh(display)
        return self.run('CTX · '+pid,job,done,writer=True,cooperative=True,phase='Checking / processing')
