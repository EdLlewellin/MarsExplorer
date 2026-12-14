"""Portable investigation workflows. All raster IO runs in the serial writer."""
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt

from marsexplorer.core import portable as port
from marsexplorer.core.model import Layer
from marsexplorer.gui.map_view import frozen_stack

FILTER='MarsExplorer investigation (*.marsinvestigation)'


def describe(s):
    lines=[f"{s['investigation']} ({s['identity']})",f"{s['variant'].title()} · {s['observations']} observations in "
           f"{s['queries']} searches · {s['associated']} associated resources",
           f"{s['archive_files']} files including manifest and checksum · about {s['estimated_bytes']/1024**2:,.2f} MiB",
           'Additional retained originals '+('included where available' if s['additional_sources'] else 'excluded')]
    if 'reuse' in s:
        lines.extend([f"Reuse {s['reuse']} verified resources · add {s['new_files']} files",
                      f"{len(s['unavailable'])} unavailable or requiring permission"])
        if s['extension_names']:lines.append('Extensions retained without interpretation · '+', '.join(s['extension_names']))
    return '\n'.join(lines+s['warnings'][:8]+(['Further warnings in details'] if len(s['warnings'])>8 else []))


class PortableActions:
    def camera_position(self):
        return [self.canvas.x,self.canvas.y,self.canvas.z]

    def remember_portable(self):
        if self.normal_stack is not None:
            self.db.save_view(self.site.id,self.camera_position(),[[k,asdict(v)] for k,v in self.stack.settings.items()])

    def leave_portable(self):
        if self.normal_stack is None:return
        self.remember_portable()
        normal,readonly=self.normal_stack
        for k in self.stack.settings:normal.setdefault(k,Layer(False))
        self.stack.settings,self.stack.read_only=normal,readonly
        self.normal_stack=None

    def enter_portable(self):
        camera,layers=self.db.view(self.site.id)
        if layers is None:return
        self.normal_stack=self.stack.settings,self.stack.read_only
        states={k:Layer(**v) for k,v in layers}
        for k in self.stack.settings:states.setdefault(k,Layer(False))
        self.stack.settings=states
        self.stack.read_only=True
        return camera

    def consent(self,title,message,details=''):
        box=W.QMessageBox(self)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.PlainText)
        box.setText(message)
        if details:box.setDetailedText(details)
        box.setStandardButtons(W.QMessageBox.Yes|W.QMessageBox.No)
        box.setDefaultButton(W.QMessageBox.No)
        return box.exec()==W.QMessageBox.Yes

    def portable_save(self):
        dlg=W.QDialog(self,windowTitle='Save portable investigation')
        form=W.QFormLayout(dlg)
        variant=W.QComboBox()
        variant.addItems(['Light · metadata and retrieval recipes','Full · include associated imagery, even hidden layers'])
        form.addRow('Contents',variant)
        sources=W.QCheckBox('Include additional retained originals and packages')
        sources.setEnabled(False)
        variant.currentIndexChanged.connect(lambda i:sources.setEnabled(bool(i)))
        form.addRow(sources)
        form.addRow(W.QLabel('Review notes for personal details before sharing. No downloads will start.'))
        self.buttons(dlg,form)
        if not dlg.exec():return
        site,stack,camera=deepcopy(self.site),frozen_stack(self.stack),self.camera_position()
        full,originals=bool(variant.currentIndex()),sources.isChecked()
        def review(plan):
            s=plan.summary()
            if not self.consent('Review export',describe(s)+'\n\nChoose a destination?', '\n'.join(s['warnings'])):return
            path,_=W.QFileDialog.getSaveFileName(self,'Save investigation',site.id+'.marsinvestigation',FILTER,
                                                  options=W.QFileDialog.DontConfirmOverwrite)
            if not path:return
            dest=Path(path)
            if dest.suffix.lower()!='.marsinvestigation':dest=Path(path+'.marsinvestigation')
            before=None
            if dest.exists():
                before=port.ctx.stamp(dest)
                if not self.consent('Replace archive?',f'Replace the existing archive at {dest}?'):return
            self.run('Portable save',lambda c,p:port.write(plan,dest,before,c,p),
                     lambda _:self.log(f'Verified and saved {dest}'),writer=True,cooperative=True)
        self.run('Portable inventory',lambda c,p:port.collect(self.db,self.library,stack,site,camera,full,originals,
                 c,p,self.catalogue_path),review,writer=True,cooperative=True)

    def portable_open(self):
        name,_=W.QFileDialog.getOpenFileName(self,'Import investigation','',FILTER)
        if not name:return
        path,stack,guard=Path(name),frozen_stack(self.stack),self.presentation()
        def done(result):
            cid,report=result
            def show():
                if guard==self.presentation():self.open_site(self.sites[cid])
                self.text('Restoration · '+cid,report or 'No saved imagery')
            self.refresh(show)
        def review(result):
            s,h=result
            copy=s['collision']
            message=('This identity is in use or differs from the catalogue. Import as a new independent copy '
                     'with the original provenance?' if copy else 'Create this investigation?')
            if self.consent('Review import',describe(s)+'\n\n'+message+'\nNo downloads or replacements.',
                            '\n'.join(s['warnings']+s['unavailable'])):
                current=frozen_stack(self.stack)
                self.run('Portable import',lambda c,p:port.restore(path,self.db,self.library,current,self.records,h,copy,c,p),
                         done,writer=True,cooperative=True)
        self.run('Portable preview',lambda c,p:port.preview(path,self.db,stack,self.records,c,p),
                 review,writer=True,cooperative=True)

    def portable_report(self):
        doc,mapping,report=self.db.portable(self.site.id)
        self.text('Restoration and original investigation',dict(status=report,local_keys=mapping,saved=doc))

    def portable_restore(self):
        cid=self.site.id
        d,mapping,report=self.db.portable(cid)
        choices={'Recheck verified local resources · offline':None}
        for i,r in enumerate(d['resources'],1):
            if r['associated'] and r['kind'] in ('Native crop','Overview'):
                choices[f"{i} · {r['product']} · {r['kind']} · {report[r['key']]}"]=r['key']
        option,ok=W.QInputDialog.getItem(self,'Restore portable imagery',
            'Use Retrieve imagery for complete sources, then recheck locally.\nSelect one saved recipe or check existing files.',
            list(choices),0,False)
        if not ok:return
        key=choices[option]
        if key and not self.consent('Restore one resource',option+'\n'+
                ('Local reconstruction only.' if self.offline else 'Allow one bounded retrieval if needed?')+
                '\nNo full source will be downloaded. A changed result is recorded separately.'):return
        stack,offline=frozen_stack(self.stack),self.offline
        self.remember_portable()
        def ready(result):
            def show():
                if self.site and self.site.id==cid:
                    for old,new in result[1].items():
                        self.stack.settings={new if k==old else k:v for k,v in self.stack.settings.items() if k!=new}
                    self.remember_portable()
                    self.layer_list()
                    self.canvas.invalidate()
                self.text('Restoration · '+cid,result[0])
            self.refresh(show)
        self.run('Portable restoration',lambda c,p:port.reconcile(self.db,self.library,stack,cid,key,offline,c,p),
                 ready,writer=True,cooperative=True)
