"""Select stored resources for an independent scientific ZIP."""
from copy import deepcopy
from pathlib import Path

from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt

from marsexplorer.core import imagery_export as export
from marsexplorer.gui.map_view import frozen_stack
from marsexplorer.imagery.ctx_resources import stamp


class Selection(W.QDialog):
    def __init__(self,parent,site,rows):
        super().__init__(parent,windowTitle='Export imagery · '+site.id)
        layout=W.QVBoxLayout(self)
        controls=W.QHBoxLayout()
        layout.addLayout(controls)
        for title,visible in [('All visible images',True),('All images in investigation',False)]:
            button=W.QPushButton(title)
            button.clicked.connect(lambda _,v=visible:self.choose(v))
            controls.addWidget(button)
        controls.addStretch()
        self.rows=rows
        self.list=W.QTreeWidget(rootIsDecorated=False,alternatingRowColors=True)
        self.list.setHeaderLabels(['Instrument / product','Resource','Visible','Acquired UTC','Pixels','m/px','Bands','MiB','Resource ID'])
        layout.addWidget(self.list)
        for row in rows:
            ok=row['available']
            kind=row['kind'] or 'Unknown'
            if kind in export.FULL:kind='Complete '+('ISIS3 cube' if kind=='Source' else 'CTX strip')
            values=[(row['instrument'] or '')+'  '+(row['product'] or 'Unknown'),kind]
            if ok:
                values+=['Yes' if row['visible'] else 'No',(row['utc'] or '—')[:10],
                         ' × '.join(map(str,row['dimensions'])),' × '.join(f'{n:.4g}' for n in row['spacing']),
                         ', '.join(row['bands']) if all(row['bands']) else str(len(row['bands'])),
                         f"{row['size']/1024**2:,.3f}",export.short_id(row)]
            else:values[1]='Unavailable · '+kind
            entry=W.QTreeWidgetItem(self.list,values)
            entry.setToolTip(0,row['key']+'\n'+row.get('reason',''))
            entry.setCheckState(0,Qt.Unchecked)
            if not ok:entry.setDisabled(True)
        for i in range(9):self.list.resizeColumnToContents(i)
        self.summary=W.QLabel()
        layout.addWidget(self.summary)
        if not rows:
            layout.addWidget(W.QLabel('No associated imagery. Associate an existing layer with this investigation first.'))
        layout.addWidget(W.QLabel('Original grids · unregistered · no display enhancements or downloads. '
                                  'Complete cubes require ISIS3 support.\n'
                                  'Overviews are resampled. Original validity masks are unknown for ASU PNG subsets.\n'+export.NOTICE,wordWrap=True))
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.Save|W.QDialogButtonBox.Cancel)
        self.save=buttons.button(W.QDialogButtonBox.Save)
        self.save.setText('Save ZIP…')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.list.itemChanged.connect(self.update_count)
        self.choose(True)
        self.resize(1210,490)

    def choose(self,visible):
        keys={r['key'] for r in export.select(self.rows,visible)}
        self.list.blockSignals(True)
        for i,r in enumerate(self.rows):
            self.list.topLevelItem(i).setCheckState(0,Qt.Checked if r['key'] in keys else Qt.Unchecked)
        self.list.blockSignals(False)
        self.update_count()

    def selected(self):
        return [r for i,r in enumerate(self.rows)
                if r['available'] and self.list.topLevelItem(i).checkState(0)==Qt.Checked]

    def update_count(self):
        selected=self.selected()
        size=sum(r['size'] for r in selected)
        complete=sum(r['kind'] in export.FULL for r in selected)
        missing=sum(not r['available'] for r in self.rows)
        self.summary.setText(f'{len(selected)} selected · about {size/1024**2:,.3f} MiB of imagery · '
                             f'{complete} complete sources · {missing} unavailable')
        self.save.setEnabled(bool(selected))


def export_imagery(window):
    site=deepcopy(window.site)
    stack=frozen_stack(window.stack)
    margins=window.actions['margins'].isChecked()
    library=window.library
    serial=window.serial

    def review(rows):
        if window.serial!=serial:return
        dialog=Selection(window,site,rows)
        if not dialog.exec():return
        selected=dialog.selected()
        name,_=W.QFileDialog.getSaveFileName(window,'Export scientific imagery',site.id+'-imagery.zip',
                                             'ZIP archive (*.zip)',options=W.QFileDialog.DontConfirmOverwrite)
        if not name:return
        dest=Path(name if name.lower().endswith('.zip') else name+'.zip')
        before=None
        if dest.exists():
            before=stamp(dest)
            if not window.consent('Replace archive?',f'Replace the existing archive at {dest}?'):return
        window.run('Export imagery · '+site.id,lambda c,p:export.write(site,selected,dest,before,c,p),
                   lambda path:window.log(f'Verified {len(selected)} images in {path}'),writer=True,cooperative=True)

    window.run('Export inventory',lambda c,p:export.inventory(window.db,library,stack,site,margins,c),
               review,writer=True,cooperative=True)
