"""MarsExplorer Qt Widgets desktop."""
from marsexplorer import VERSION, paths
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path
from types import SimpleNamespace
import sys
from marsexplorer.gui.jobs import Jobs

import numpy as np
from PIL import Image
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt

import marsexplorer.archives.search as archive
import marsexplorer.imagery.raster as im
import marsexplorer.imagery.ctx_mosaic as ctx
from marsexplorer.gui.resource_actions import ResourceActions
from marsexplorer.core.model import Product, Relationships, Stack, summary, progress
from marsexplorer.core.investigation import Investigations, point, provider_id, supported
from marsexplorer.gui.panels import STYLE, Tree, Layers, Sun, panel, tool, combo, icon
from marsexplorer.gui.map_view import Canvas, Tiles, frozen_stack

LEFT,RIGHT,BOTTOM=Qt.LeftDockWidgetArea,Qt.RightDockWidgetArea,Qt.BottomDockWidgetArea


from marsexplorer.gui.optical import OpticalActions


from marsexplorer.gui.portable import PortableActions
from marsexplorer.gui.imagery_export import export_imagery


class Window(Jobs,PortableActions,ResourceActions,OpticalActions,W.QMainWindow):
    def __init__(self,root=None,db=None,offline=False,simulate=False,catalogue=None,cache=None,source_dir=None):
        super().__init__()
        self.setWindowTitle('MarsExplorer  v'+VERSION+('   ·   SIMULATED CTX' if simulate else ''))
        self.application_title=self.windowTitle()
        self.setWindowIcon(icon('site'))
        self.setDockOptions(self.dockOptions() | W.QMainWindow.GroupedDragging)
        self.root=paths.workspace(root)
        self.root.mkdir(parents=True,exist_ok=True)
        self.settings=C.QSettings(str(self.root/'cave_explorer_qt.ini'),C.QSettings.IniFormat)
        self.db=Investigations(db or paths.database(self.root),self.root)
        self.setup_resources(source_dir or self.settings.value('ctxFolder') or (paths.source_dir(self.root) if db or self.root!=paths.workspace() else None))
        self.catalogue_path=Path(catalogue or paths.CATALOGUE)
        self.records=im.load_catalogue(self.catalogue_path)
        self.normal_stack=None
        self.catalogue={r['candidate_id']:r for r in self.records}
        self.offline=offline
        self.stack=Stack(self.root)
        self.base=self.site=self.point=self.point_raster=self.snapshot=self.product=None
        self.chosen=[]
        self.rows={}
        self.filtered=[]
        self.indices={}
        self.entries=[]
        self.targets={}
        self.associations=set()
        self.activity=W.QPlainTextEdit(readOnly=True)
        self.activity.setMaximumBlockCount(1000)
        self.pool=ThreadPoolExecutor(3)
        self.tile_pool=ThreadPoolExecutor(4)
        self.render_pool=ThreadPoolExecutor(2)
        self.selection_epoch=0
        self.last_choice=None
        self.pending_displays=[]
        self.screen_path=self.roi=None
        self.keep_map=False
        self.serial=self.scan_id=0
        self.active_queries=set()
        self.layer_signature=None
        self.scanning=False
        self.preset_state=None
        self.docks={}
        self.actions={}
        self.tabs=W.QTabWidget()
        self.tabs.setTabsClosable(True)
        self.canvas=Canvas(self)
        self.tabs.addTab(self.canvas,'Map')
        self.tabs.tabBar().setTabButton(0,W.QTabBar.RightSide,None)
        self.tabs.setTabBarAutoHide(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.setCentralWidget(self.tabs)
        opts=SimpleNamespace(offline=offline,simulate=simulate,cache_mib=2048,capabilities=ctx.CAPS)
        self.tiles=Tiles(self,opts,Path(cache or ctx.cache_root())/('simulation' if simulate else ''))
        self.readout=W.QLabel('Move over imagery for source and pixel values')
        self.setup_jobs()
        self.statusBar().addWidget(self.readout,1)
        self.statusBar().addPermanentWidget(self.busy)
        self.build_actions()
        self.resource_actions()
        self.build_panels()
        self.menus()
        self.setDockNestingEnabled(True)
        self.setTabPosition(Qt.AllDockWidgetAreas,W.QTabWidget.North)
        self.setCorner(Qt.BottomLeftCorner,LEFT)
        self.setCorner(Qt.BottomRightCorner,RIGHT)
        size=W.QApplication.primaryScreen().availableGeometry()
        self.resize(min(1500,size.width()-48),min(920,size.height()-70))
        self.preset()
        self.restore()
        self.timer=C.QTimer(self,interval=10)
        self.timer.timeout.connect(self.poll)
        self.timer.start()
        self.refresh()
        self.load_base()
        self.header()
        app=W.QApplication.instance()
        app.screenRemoved.connect(self.recover)
        app.screenAdded.connect(self.recover)
        for screen in app.screens(): screen.availableGeometryChanged.connect(self.recover)
        C.QTimer.singleShot(100,self.initial_view)

    def initial_view(self):
        if not self.site: self.canvas.fit()
        self.recover()

    def log(self,text,error=False):
        self.activity.appendPlainText(C.QTime.currentTime().toString('HH:mm:ss')+'   '+('ERROR   ' if error else '')+text)
        if error:
            self.statusBar().setStyleSheet('color:#ff978c')
            self.statusBar().showMessage(text,9000)
        else:
            self.statusBar().setStyleSheet('')
            self.statusBar().showMessage(text,2500)

    def action(self,name,title,fn,symbol=None,key=None,check=False):
        act=G.QAction(title,self)
        if symbol: act.setIcon(icon(symbol))
        if key: act.setShortcut(key)
        act.setToolTip(title+('   '+key if key else ''))
        act.setCheckable(check)
        act.triggered.connect(lambda checked=False:fn())
        self.actions[name]=act
        self.addAction(act)
        return act

    def build_actions(self):
        a=self.action
        a('export_imagery','Export imagery…',lambda:export_imagery(self))
        a('portable_save','Save portable investigation…',self.portable_save)
        a('portable_open','Import portable investigation…',self.portable_open)
        a('portable_restore','Restore portable imagery…',self.portable_restore)
        a('portable_report','Portable investigation report…',self.portable_report)
        a('bern','Find Bern CaSSIS…',self.bern_search)
        a('snapshot','Bern inventory…',self.bern_setup)
        a('world','Whole Mars / Fit raster',lambda:self.current().fit(),'world','Home')
        a('in','Zoom in',lambda:self.current().zoom(1.5),'plus','+')
        a('out','Zoom out',lambda:self.current().zoom(1/1.5),'minus','-')
        a('one','1:1   Native pixels',self.native,None,'1')
        a('rename','Rename investigation…',self.rename_site)
        a('target','Go to investigation',self.go_site,'target','T')
        a('goto','Go to…',self.goto,'pin','Ctrl+G')
        a('centrepoint','Centre on map point',self.centre_point,None,'G')
        a('overlays','Show compatible crops in overview inspectors',self.toggle_overlays,check=True).setChecked(
            self.settings.value('inspectorCrops',True,type=bool))
        a('find','Find observations',self.search,'search','Ctrl+F')
        a('refresh','Refresh query',lambda:self.search(refresh=True))
        a('retrieve','Retrieve imagery…',self.retrieve,'download','Ctrl+R')
        a('sun','Sun',lambda:self.panel('Sun geometry'),'sun')
        a('history','History',lambda:self.panel('History'),'history','Ctrl+H')
        a('notes','Notes…',self.notes,None,'Ctrl+N')
        a('evidence','Investigation record',self.evidence)
        a('resetref','Use original position',lambda:self.reference(None))
        a('new','Start investigation at coordinates…',lambda:self.goto(True))
        a('mode','Map mode',self.map_mode,'map','F10',True)
        a('properties','Properties',self.properties,'layout','Ctrl+I')
        a('discovery','Discovery',self.preset,None,'Ctrl+1')
        a('examine','Examination',lambda:self.preset(True),None,'Ctrl+2')
        a('reset','Reset workspace layout',self.preset)
        a('usgs','Independent USGS RED search…',self.usgs)
        a('color','USGS COLOR by product ID…',self.color_id)
        a('scan','Refresh inventory',self.refresh,None,'F5')
        a('manage','Manage imagery cache…',self.manage)
        a('diagnostics','Query diagnostics',self.diagnostics)
        a('base','Get Viking basemap',lambda:self.load_base(True))
        a('retry','Retry CTX',self.tiles.retry)
        a('info','CTX diagnostics',self.ctx_info)
        a('up','↑',lambda:self.move_layer(-1),None,'Alt+Up')
        a('down','↓',lambda:self.move_layer(1),None,'Alt+Down')
        self.actions['up'].setToolTip('Move layer up · Alt+Up')
        self.actions['down'].setToolTip('Move layer down · Alt+Down')
        a('sort','Finest first',self.finest)
        a('inspect','Inspect raster',self.inspect,None,'Ctrl+E')
        a('extent','Zoom to extent',self.extent)
        a('link','Associate with investigation',self.associate)
        a('reveal','Reveal observation',self.reveal)
        a('related','Show linked layers',self.show_related,'layers')
        a('source','Source page',self.source)
        a('crop','Crop selected product here…',lambda:self.retrieve(True))
        a('apparent','Save apparent feature position…',self.apparent)
        a('ref','Set investigation reference here…',lambda:self.reference(self.point))
        a('near','Find observations near this point',lambda:self.search(location=self.point))
        a('start','Start new investigation here',lambda:self.open_site(im.free_location(*reversed(self.point))))
        a('copy','Copy coordinates',lambda:W.QApplication.clipboard().setText(f'{self.point[1]:.8f}, {self.point[0]%360:.8f} E'))
        a('guide','Workspace guide',lambda:G.QDesktopServices.openUrl(C.QUrl.fromLocalFile(str(paths.GUIDE))))
        a('quit','Exit',self.close,None,'Ctrl+Q')
        self.banner,row=panel(False,8)
        self.banner.setObjectName('banner')
        logo=W.QLabel()
        logo.setPixmap(icon('site').pixmap(32,32))
        row.addWidget(logo)
        row.addSpacing(8)
        kicker=W.QLabel('INVESTIGATION')
        kicker.setObjectName('kicker')
        row.addWidget(kicker)
        self.title=W.QLabel(textFormat=Qt.PlainText)
        self.title.setObjectName('site')
        row.addWidget(self.title)
        row.addStretch()
        self.brief=W.QLabel()
        self.brief.setObjectName('brief')
        self.brief.setMinimumWidth(0)
        self.brief.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Preferred)
        self.brief.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        row.addWidget(self.brief,8)
        row.addSpacing(12)
        row.addWidget(tool(self.actions['rename']))
        row.addWidget(tool(self.actions['notes']))
        for widget in [self.banner,None]:
            bar=W.QToolBar()
            bar.setObjectName('Navigation' if widget is None else 'Investigation')
            bar.setMovable(False)
            bar.setFloatable(False)
            bar.setContextMenuPolicy(Qt.PreventContextMenu)
            self.addToolBar(bar)
            if widget:
                bar.addWidget(widget)
                self.addToolBarBreak()
        bar.setIconSize(C.QSize(19,19))
        for name in 'world in out one target goto | find retrieve sun history * properties mode'.split():
            if name=='|': bar.addSeparator()
            elif name=='*':
                spacer=W.QWidget()
                spacer.setSizePolicy(W.QSizePolicy.Expanding,W.QSizePolicy.Preferred)
                bar.addWidget(spacer)
            else:
                b=tool(self.actions[name],name in ('world','in','out','target','properties'))
                if name=='one': b.setText('1:1')
                if name=='find': b.setObjectName('primary')
                bar.addWidget(b)

    def menu(self,parent,names):
        for name in names.split():
            if name=='|': parent.addSeparator()
            else: parent.addAction(self.actions[name])
        return parent

    def menus(self):
        add=self.menuBar().addMenu
        self.menu(add('File'),'new notes | quit')
        view=add('View')
        for dock in self.docks.values(): view.addAction(dock.toggleViewAction())
        self.menu(view,'| mode discovery examine reset | world one target goto centrepoint | overlays margins')
        self.menu(add('Investigation'),'new history rename notes evidence resetref | portable_save portable_open portable_restore portable_report | export_imagery | find refresh diagnostics')
        self.menu(add('Imagery'),'bern snapshot | retrieve screen endscreen usgs color source | extent inspect link unlink reveal showfile delete | inventory folder | base scan manage')
        self.menu(add('Tools'),'properties sun info retry')
        self.menu(add('Help'),'guide')

    def dock(self,name,widget,area):
        dock=W.QDockWidget(name,self)
        dock.setObjectName(name)
        dock.setWidget(widget)
        dock.setMinimumSize(135,90)
        self.addDockWidget(area,dock)
        self.docks[name]=dock
        return dock

    def panel(self,name):
        if self.preset_state is not None: self.map_mode()
        self.docks[name].show()
        self.docks[name].raise_()

    def preset(self,examine=False):
        if self.preset_state is not None: self.map_mode()
        for name,d in self.docks.items():
            d.setFloating(False)
            self.removeDockWidget(d)
            self.addDockWidget(LEFT if name in ('Catalogue','History','Layers') else
                               BOTTOM if name=='Observations' else RIGHT,d)
            d.show()
        cat,hist,layers,obs,props,sun,activity=self.docks.values()
        self.splitDockWidget(cat,layers,Qt.Vertical)
        self.tabifyDockWidget(cat,hist)
        cat.raise_()
        obs.raise_()
        self.tabifyDockWidget(props,activity)
        props.raise_()
        for d in (activity,sun): d.hide()
        if examine:
            cat.hide(); hist.hide(); obs.hide()
        else: props.hide()
        self.resizeDocks([layers,props],[342,310],Qt.Horizontal)
        self.resizeDocks([cat,layers],[315,300],Qt.Vertical)
        self.resizeDocks([obs],[max(240,int(self.height()*.31))],Qt.Vertical)

    def map_mode(self):
        if self.preset_state is None:
            self.preset_state=self.saveState()
            self.tabs.setCurrentIndex(0)
            for dock in self.docks.values():
                dock.hide()
                dock.toggleViewAction().setEnabled(False)
            self.tabs.tabBar().hide()
            self.brief.hide()
        else:
            self.restoreState(self.preset_state)
            self.preset_state=None
            for dock in self.docks.values(): dock.toggleViewAction().setEnabled(True)
            self.tabs.tabBar().setVisible(self.tabs.count()>1)
            self.brief.show()
            self.recover()
        self.actions['mode'].setChecked(self.preset_state is not None)

    def restore(self):
        if self.settings.contains('layout') and self.settings.contains('geometry'):
            self.restoreGeometry(self.settings.value('geometry'))
            if not self.restoreState(self.settings.value('layout')): self.preset()
        self.recover()

    def recover(self,*args):
        screens=[s.availableGeometry() for s in W.QApplication.screens()]
        for widget in [self,*[d for d in self.docks.values() if d.isFloating()]]:
            rect=widget.frameGeometry()
            if screens and not any(s.contains(rect.center()) and s.top()<=rect.top()+10 for s in screens):
                s=screens[0]
                widget.resize(min(s.width()-50,widget.width()),min(s.height()-60,widget.height()))
                widget.move(s.left()+20,s.top()+25)

    def closeEvent(self,e):
        if self.downloading or any(j.label.startswith('ODE') for j in self.tasks.values()):
            self.log('Wait for the current archive operation to finish before closing.',True)
            e.ignore()
            return
        if self.save_stretch.isActive():
            self.save_stretch.stop()
            self.save_layers()
        self.remember_portable()
        self.settings.setValue('geometry',self.saveGeometry())
        self.settings.setValue('layout',self.preset_state or self.saveState())
        self.settings.sync()
        if self.settings.status()!=C.QSettings.NoError:
            self.log('Unable to persist the workspace layout.',True)
        self.timer.stop()
        for n in range(self.tabs.count()): self.tabs.widget(n).timer.stop()
        self.tiles.timer.stop()
        for pool in (self.writers,self.queries,self.pool,self.render_pool,self.tile_pool):
            pool.shutdown(wait=False,cancel_futures=True)
        e.accept()


    def build_panels(self):
        body,col=panel()
        self.filter=W.QLineEdit(placeholderText='Search ID, name, comment or type…',clearButtonEnabled=True)
        col.addWidget(self.filter)
        self.filter.textChanged.connect(self.filter_list)
        line,row=panel(False,0)
        col.addWidget(line)
        self.typ=combo(['All types']+sorted({r['type'] for r in self.records}))
        self.stage=combo(['All states','Unsearched','Empty','Products','Incomplete','Local','Assessed'])
        self.priority=combo(['Priority','0','1','2','3'])
        self.box=combo(['2012 box',*'ABCDEFGHI'])
        for box in (self.typ,self.stage,self.priority,self.box):
            box.currentIndexChanged.connect(self.filter_list)
            box.setMinimumContentsLength(3)
            row.addWidget(box,1)
        self.cat=Tree(['ID','Type','Search','Products','Local'],[68,45,80,63,45])
        self.cat.header().setStretchLastSection(True)
        self.cat.itemDoubleClicked.connect(lambda item,_:self.open_site(self.catalogue[item.data(0,Qt.UserRole)]))
        self.cat.setToolTip('Double-click to open an investigation. Right-click for the catalogue record.')
        self.cat.setContextMenuPolicy(Qt.CustomContextMenu)
        self.cat.customContextMenuRequested.connect(self.catalogue_menu)
        col.addWidget(self.cat,1)
        line,row=panel(False,0)
        self.count=W.QLabel()
        row.addWidget(self.count,1)
        open_btn=W.QPushButton('Open investigation')
        open_btn.clicked.connect(self.open_catalogue)
        row.addWidget(open_btn)
        col.addWidget(line)
        self.dock('Catalogue',body,LEFT)

        body,col=panel()
        self.history=Tree(['Investigation','Saved UTC','Products','Status','Local','Lat','Lon E','± km','Instruments'],[116,142,65,112,48,90,90,55,170])
        self.history_filter=W.QLineEdit(placeholderText='Search ID or name…',clearButtonEnabled=True)
        self.history_filter.textChanged.connect(self.filter_history)
        col.addWidget(self.history_filter)
        self.history.setContextMenuPolicy(Qt.CustomContextMenu)
        self.history.customContextMenuRequested.connect(self.history_menu)
        self.history.itemDoubleClicked.connect(lambda item,_:self.reopen(item.data(0,Qt.UserRole)))
        col.addWidget(self.history,1)
        reopen=W.QPushButton('Reopen selected investigation')
        reopen.clicked.connect(lambda:self.reopen(self.history.key()))
        col.addWidget(reopen)
        self.dock('History',body,LEFT)

        body,col=panel()
        line,row=panel(False,0)
        self.scope=combo(['All imagery','Investigation','Map view','Linked layers'])
        self.scope.setMinimumContentsLength(10)
        self.scope.currentIndexChanged.connect(self.layer_list)
        row.addWidget(self.scope,1)
        for name,label in [('up','↑'),('down','↓'),('sort','Finest first')]:
            b=tool(self.actions[name]); b.setText(label)
            row.addWidget(b)
        col.addWidget(line)
        self.layers=Layers()
        self.layers.itemChanged.connect(self.visibility)
        self.layers.itemSelectionChanged.connect(self.layer_changed)
        self.layers.cleared.connect(lambda:self.select_layer(None))
        self.layers.itemDoubleClicked.connect(lambda item:self.extent(item.data(Qt.UserRole)))
        self.layers.reordered.connect(self.reorder)
        self.context(self.layers,'extent one inspect source properties | up down sort | reveal link unlink showfile delete | scan manage')
        col.addWidget(self.layers,1)
        self.switches={}
        checks=W.QGridLayout()
        checks.setContentsMargins(2,1,2,2)
        for i,(name,short) in enumerate([('CTX mosaic','CTX mosaic'),('Viking basemap','Viking'),
                ('Cached imagery','Local imagery'),('Image outlines','Outlines'),
                ('Catalogue points','Catalogue'),('Candidate labels','Labels'),
                ('Coordinate grid','Grid'),('Scale bar','Scale')]):
            check=W.QCheckBox(short)
            check.setChecked(self.enabled(name))
            check.toggled.connect(lambda checked,k=name:self.switch(k,checked))
            checks.addWidget(check,i//2,i%2)
            self.switches[name]=check
        edge=W.QCheckBox('Hide estimated CTX margins')
        edge.setToolTip('Map only · hide runs of zeros from each CTX row edge. May hide real darkness. Inspector and files are unchanged.')
        edge.setChecked(self.actions['margins'].isChecked())
        edge.clicked.connect(self.actions['margins'].trigger)
        self.actions['margins'].toggled.connect(edge.setChecked)
        checks.addWidget(edge,4,0,1,2)
        self.switches['CTX edge zeros']=edge
        col.addLayout(checks)
        self.dock('Layers',body,LEFT)

        body,col=panel()
        line,row=panel(False,0)
        self.instruments={}
        for name in archive.INSTRUMENTS:
            check=W.QCheckBox(name)
            check.setChecked(name in archive.INSTRUMENTS[:3])
            row.addWidget(check)
            self.instruments[name]=check
        self.radius=W.QDoubleSpinBox(minimum=0,maximum=50,value=1,suffix=' km',prefix='± ')
        self.radius.setDecimals(6)
        row.addWidget(self.radius)
        row.addWidget(tool(self.actions['find'],True))
        row.addWidget(tool(self.actions['refresh']))
        row.addStretch()
        self.coverage=combo(['All coverage','Contains target','Nearby only','Unknown'])
        self.coverage.currentIndexChanged.connect(self.populate)
        self.foot=combo(['Selected footprints','All footprints','No footprints'])
        self.foot.currentIndexChanged.connect(lambda:self.canvas.invalidate())
        for box in (self.coverage,self.foot):
            box.setMinimumContentsLength(12)
            row.addWidget(box)
        col.addWidget(line)
        self.obs=Tree(['Instrument / acquisition / product','Local imagery','Coverage','m/px*','UTC date',
                       'Incidence','Emission','Sun az.','Sun el.','Type'],[312,176,112,86,100,82,77,76,76,100],True)
        self.obs.header().setToolTip('* Nominal instrument range on products. Stored map spacing on local files. See Properties for raw archive fields.')
        self.sort_col=0
        self.desc=False
        self.obs.header().sectionClicked.connect(self.sort)
        self.obs.itemSelectionChanged.connect(self.obs_changed)
        self.obs.itemDoubleClicked.connect(self.obs_double)
        self.context(self.obs,'retrieve crop | properties source related | inspect extent one link unlink showfile delete')
        col.addWidget(self.obs,1)
        self.query_status=W.QLabel('Open an investigation to discover observations.')
        self.query_status.setObjectName('muted')
        self.query_status.setMinimumWidth(0)
        self.query_status.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Preferred)
        col.addWidget(self.query_status)
        self.dock('Observations',body,BOTTOM)

        body,col=panel()
        self.meta=W.QPlainTextEdit(readOnly=True)
        self.meta.setMinimumSize(120,80)
        col.addWidget(self.meta,1)
        self.contrast=W.QGroupBox('Layer contrast  ·  stored DN')
        form=W.QFormLayout(self.contrast)
        self.auto=W.QCheckBox('Automatic stretch')
        form.addRow(self.auto)
        self.low,self.high=[W.QSlider(Qt.Horizontal) for _ in range(2)]
        self.readouts={}
        for name,slider in [('Black',self.low),('White',self.high)]:
            row=W.QHBoxLayout()
            slider.setAccessibleName(name+' DN')
            slider.setMinimumWidth(110)
            slider.setPageStep(10)
            row.addWidget(slider,1)
            value=W.QPushButton()
            value.setMinimumWidth(62)
            value.setToolTip('Click to enter an exact '+name.lower()+' DN')
            value.clicked.connect(lambda _,s=slider:self.exact_dn(s))
            row.addWidget(value)
            self.readouts[slider]=value
            form.addRow(name,row)
            slider.sliderReleased.connect(self.finish_stretch)
            slider.valueChanged.connect(lambda v,s=slider:self.set_dn(s,v))
        self.auto.toggled.connect(self.adjust)
        self.save_stretch=C.QTimer(self,singleShot=True,interval=180)
        self.save_stretch.timeout.connect(self.save_layers)
        col.addWidget(self.contrast)
        self.contrast.hide()
        self.setup_bands(col)
        self.dock('Properties',body,RIGHT)
        self.sun=Sun(self)
        self.dock('Sun geometry',self.sun,RIGHT)
        self.dock('Activity',self.job_panel(),RIGHT)

    def context(self,widget,names):
        widget.setContextMenuPolicy(Qt.CustomContextMenu)
        def show(pos):
            item=widget.itemAt(pos)
            if item:
                widget.setCurrentItem(item)
                actions=names
                if widget is self.obs and self.obs.key() not in self.daughters:
                    actions='retrieve crop | properties source related'
                menu=self.menu(W.QMenu(self),actions)
                if 'inspect' in actions:
                    ids=self.associated(self.stack.selected)
                    menu.addAction(f'Associated investigations ({len(ids)})',
                                   lambda:self.choose_associated(ids)).setEnabled(bool(ids))
                menu.exec(widget.viewport().mapToGlobal(pos))
        widget.customContextMenuRequested.connect(show)

    def enabled(self,name):
        return self.stack.context.get(name,name not in ('Candidate labels','Coordinate grid'))

    def switch(self,name,checked):
        self.stack.context[name]=checked
        self.changed()
        if name=='CTX mosaic': self.tiles.timer.start()
        if name=='Viking basemap' and checked and self.base is None: self.load_base()

    def save_layers(self):
        self.remember_portable()
        self.stack.save()
        if self.stack.error: self.log(self.stack.error,True)

    def changed(self):
        self.save_layers()
        self.layer_list()
        for n in range(self.tabs.count()): self.tabs.widget(n).invalidate()

    def load_base(self,force=False):
        path=self.root/'mars_context'/'viking_eq_z2.png'
        if not self.enabled('Viking basemap') and not force: return
        if self.offline and (not path.exists() or force): return
        def read():
            if force or not path.exists(): im.fetch_context_map(path)
            with Image.open(path) as image: return np.array(image.convert('RGB'))
        def ready(array):
            self.base=array
            self.canvas.invalidate()
        self.run('Viking',read,ready,writer=True)

    def refresh(self,after=None):
        if after: self.pending_displays.append(after)
        self.scan_id+=1
        token=self.scan_id
        self.scanning=True
        old=frozen_stack(self.stack)
        library=self.library
        def scan():
            # Discovery reads metadata off-thread. Merge with current user settings on delivery.
            old.read_only=True
            found,issues=library.inventory()
            from marsexplorer.imagery.optical import Library
            optical,errors=Library(self.db).inventory()
            errors+=old.refresh([*im.all_cached(self.root),*found,*optical],im.MapRaster,found,optical)
            return errors,self.db.histories(self.records),self.db.targets(),self.db.associations(old.resources),self.db.saved_sites(),found,issues
        def ready(data):
            if token!=self.scan_id: return
            self.scanning=False
            errors,self.entries,self.targets,self.associations,self.sites,self.ctx_files,self.ctx_issues=data
            for message in errors: self.log(message,True)
            s=self.stack
            s.rasters,s.resources=old.rasters,old.resources
            new={k:v for k,v in old.settings.items() if k not in s.settings}
            if new:
                s.settings={**new,**s.settings}
                s.save()
            if s.error: self.log(s.error,True)
            if s.selected not in s.rasters: s.selected=None
            if self.screen_path and self.screen_path not in s.rasters: self.end_screen()
            s.related.intersection_update(s.rasters)
            self.history_list()
            self.populate()
            self.layer_list()
            self.canvas.invalidate()
            self.header()
            callbacks,self.pending_displays=self.pending_displays,[]
            for callback in callbacks: callback()
        def failed():
            if token==self.scan_id:
                self.scanning=False
                self.pending_displays.clear()
        self.run('Reading inventory',scan,ready,onerror=failed,writer=True,phase='Checking')

    def display_name(self,cid):
        if not cid: return 'Unassigned'
        label=self.targets.get(cid,('',False))[0] or ('Jeanne' if cid=='APC075' else '')
        if label and cid.startswith('LOC_'): return label+' — '+cid
        return cid+(' — '+label if label else '')

    def rename_site(self,cid=None):
        cid=cid or self.site.id
        label,ok=W.QInputDialog.getText(self,'Rename investigation',cid+'   ·   Clear to restore default',
                                        text=self.targets.get(cid,('',False))[0])
        if ok:
            if cid not in self.db.saved_sites() and cid in self.catalogue:
                self.db.open_site(self.catalogue[cid])
            self.db.edit_target(cid,label=label)
            self.targets=self.db.targets()
            self.history_list()
            self.header()
            self.refresh()

    def filter_history(self):
        q=self.history_filter.text().strip().casefold()
        for n in range(self.history.topLevelItemCount()):
            item=self.history.topLevelItem(n)
            item.setHidden(q not in item.text(0).casefold())

    def history_menu(self,pos):
        item=self.history.itemAt(pos)
        if not item: return
        key=item.data(0,Qt.UserRole)
        cid=key if isinstance(key,str) else self.entries[key].target
        if not cid: return
        menu=W.QMenu(self)
        menu.addAction('Rename investigation…',lambda:self.rename_site(cid))
        menu.exec(self.history.viewport().mapToGlobal(pos))

    def associated(self,path):
        return sorted(cid for cid,p in self.associations if p==path)

    def choose_associated(self,ids):
        dialog=W.QDialog(self,windowTitle='Associated investigations')
        layout=W.QVBoxLayout(dialog)
        search=W.QLineEdit(placeholderText='Search ID or name…')
        layout.addWidget(search)
        listing=W.QListWidget()
        layout.addWidget(listing)
        for cid in ids:
            listing.addItem(self.display_name(cid)+('   (current)' if self.site and self.site.id==cid else ''))
        def narrow(q):
            for i in range(listing.count()):
                item=listing.item(i)
                item.setHidden(q.strip().casefold() not in item.text().casefold())
            listing.setCurrentRow(next((i for i in range(listing.count()) if not listing.item(i).isHidden()),-1))
        search.textChanged.connect(narrow)
        narrow('')
        listing.itemDoubleClicked.connect(dialog.accept)
        btn=W.QPushButton('Open here')
        btn.clicked.connect(dialog.accept)
        layout.addWidget(btn)
        dialog.resize(410,300)
        if dialog.exec() and listing.currentRow()>=0:
            self.open_associated(ids[listing.currentRow()])

    def open_associated(self,cid):
        record=self.catalogue.get(cid) or self.sites.get(cid)
        if record:
            self.open_site(record,keep_view=True)
        else:
            self.log('No saved position for '+cid,True)

    def history_list(self):
        self.history.clear()
        self.by_site=defaultdict(list)
        self.counts=Counter(cid for cid,path in self.associations)
        for i,e in enumerate(self.entries):
            lat,lon,radius,inst=json.loads(e.key)
            self.by_site[e.target].append(e)
            title=self.display_name(e.target)
            self.history.add(i,[title,e.created[:19].replace('T',' '),len(e.products),e.status,
                                self.counts[e.target],lat,lon,radius,', '.join(i for i in inst if not i.startswith('Portable '))])
        for cid in self.sites.keys()-self.by_site.keys():
            self.history.add(cid,[self.display_name(cid),'—','—','Unsearched',self.counts[cid]])
        # Size from actual glyphs at this display scale. Keep long names and
        # coordinate IDs accessible by scrolling and tooltip.
        ids={*self.targets,'APC075',*self.sites}
        for tree in (self.cat,self.history):
            fm=tree.fontMetrics()
            width=max(fm.horizontalAdvance(self.display_name(cid)+' ✓') for cid in ids
                      if tree is self.history or not cid.startswith('LOC_'))
            tree.setColumnWidth(0,max(tree.columnWidth(0),min(width+18,36*fm.averageCharWidth())))
        self.filter_history()
        self.filter_list()

    def filter_list(self):
        if not hasattr(self,'by_site'): return
        self.filtered=[]
        self.cat.clear()
        q=self.filter.text().strip().casefold()
        for r in self.records:
            cid=r['candidate_id']
            if q and q not in f"{self.display_name(cid)} {r['comment']} {r['type']}".casefold(): continue
            if self.typ.currentIndex() and r['type']!=self.typ.currentText(): continue
            if self.priority.currentIndex() and r['priority']!=self.priority.currentText(): continue
            if self.box.currentIndex() and self.box.currentText() not in r['Cushing2012_bbox_only'].split(';'): continue
            status,n=progress(self.by_site[cid])
            local=self.counts[cid]
            assessed=self.targets.get(cid,('',False))[1]
            if self.stage.currentIndex() and self.stage.currentText() not in (status,'Local' if local else '', 'Assessed' if assessed else ''): continue
            self.filtered.append(r)
            item=self.cat.add(cid,[self.display_name(cid)+(' ✓' if assessed else ''),r['type'],status,n or '—',local or '—'])
            item.setToolTip(0,self.display_name(cid)+'\n'+r['comment'])
            if self.site and self.site.id==cid: self.cat.setCurrentItem(item)
        self.count.setText(f'{len(self.filtered):,} candidates')
        self.canvas.update()

    def catalogue_menu(self,pos):
        item=self.cat.itemAt(pos)
        if item is None: return
        rec=self.catalogue[item.data(0,Qt.UserRole)]
        menu=W.QMenu(self)
        menu.addAction('Open investigation',lambda:self.open_site(rec))
        menu.addAction('Open and find observations',lambda:(self.open_site(rec),self.search()))
        menu.addAction('Catalogue details',lambda:self.text('Catalogue record',rec))
        menu.exec(self.cat.viewport().mapToGlobal(pos))

    def open_catalogue(self):
        if self.cat.key(): self.open_site(self.catalogue[self.cat.key()])

    def header(self):
        cid=self.site.id if self.site else ''
        if cid:
            name,assessed=self.targets.get(cid,('',False))
            self.title.setTextFormat(Qt.PlainText)
            self.title.setText(self.display_name(cid))
            lon,lat=self.site.centre
            label='Reference' if self.site.reference else 'Location' if cid.startswith('LOC_') else 'Catalogue'
            n=len(self.snapshot['rows']) if self.snapshot else 0
            count=sum(k==cid for k,p in self.associations)
            self.brief.setText(f'{label}   {abs(lat):.5f}° {"S" if lat<0 else "N"}, {lon%360:.5f}° E     |     {n} products     |     {count} local rasters     |     '+('Assessed' if assessed else 'Not assessed'))
        else:
            self.title.setText('No active investigation')
            self.brief.setText('Double-click a catalogue entry or start a free investigation')
        self.title.setToolTip(self.title.text())
        self.setWindowTitle(self.application_title+('    ·    '+self.title.text() if cid else ''))
        self.brief.setToolTip(self.brief.text())
        path=self.stack.selected
        valid=bool(self.product and (supported(self.product) or self.ctx_row() or self.optical_row()))
        removing=any(j.label=='Removing resource' for j in self.tasks.values())
        self.actions['unlink'].setEnabled((cid,path) in self.associations and not removing)
        self.actions['showfile'].setEnabled(bool(path))
        self.actions['delete'].setEnabled(bool(path and not self.downloading))
        external=path in self.ctx_files and not self.ctx_files[path]['managed']
        if path and hasattr(self.stack.rasters[path],'optical'):
            external=not self.stack.rasters[path].optical['managed']
        self.actions['delete'].setText('Remove external reference…' if external else 'Delete local imagery…')
        for key in 'target rename find notes evidence usgs color'.split(): self.actions[key].setEnabled(bool(cid))
        for key in 'inspect extent up down reveal'.split(): self.actions[key].setEnabled(bool(path))
        self.actions['centrepoint'].setEnabled(self.point is not None)
        self.actions['link'].setEnabled(bool(cid and path and not removing))
        idle=not self.downloading and not self.scanning
        self.actions['export_imagery'].setEnabled(bool(cid and idle))
        self.actions['portable_save'].setEnabled(bool(cid and idle))
        self.actions['portable_open'].setEnabled(idle)
        self.actions['portable_restore'].setEnabled(idle and self.normal_stack is not None)
        self.actions['portable_report'].setEnabled(self.normal_stack is not None)
        self.actions['resetref'].setEnabled(bool(cid and self.site.reference))
        self.actions['refresh'].setEnabled(bool(cid and self.snapshot and not self.snapshot.get('portable') and (not self.snapshot.get('bern') or self.snapshot.get('ode_key')) and not self.offline))
        self.actions['source'].setEnabled(len(self.chosen)==1)
        self.actions['related'].setEnabled(bool(self.stack.related))
        self.actions['retrieve'].setEnabled(bool(cid and valid))
        self.actions['crop'].setEnabled(bool(cid and valid and self.point))
        self.actions['screen'].setEnabled(bool(cid and self.roi and self.ctx_row()))
        self.actions['endscreen'].setEnabled(bool(self.roi or self.screen_path or self.keep_map))
        self.actions['apparent'].setEnabled(bool(cid and self.point and self.point_raster))
        for key in ('near','ref'): self.actions[key].setEnabled(bool(cid and self.point))
        self.actions['base'].setEnabled(not self.offline)
        self.actions['usgs'].setEnabled(bool(cid and not self.offline))
        self.actions['retrieve'].setToolTip('Retrieve '+self.product if valid else
            'Select a verified Bern, HiRISE or CTX EDR product.')

    def open_site(self,record,entry=None,keep_view=False):
        self.end_screen()
        self.serial+=1
        self.leave_portable()
        self.site=self.db.open_site(record)
        camera=self.enter_portable()
        self.control_key=None
        self.point=self.point_raster=self.snapshot=self.product=None
        self.stack.selected=None
        self.stack.related.clear()
        self.chosen=[]
        self.indices={}
        with C.QSignalBlocker(self.obs): self.obs.clear()
        if not keep_view:
            if camera:self.canvas.navigate(*camera)
            else:self.go_site()
        cid=self.site.id
        if entry is None: entry=next((e for e in self.entries if e.target==cid),None)
        if entry:
            self.load_snapshot(entry.key)
        else:
            self.populate()
        self.header()
        opening=self.serial
        def reopen_latest():
            if self.serial==opening and entry is None and not self.snapshot and self.site.id==cid:
                match=next((e for e in self.entries if e.target==cid),None)
                if match: self.load_snapshot(match.key)
        self.refresh(reopen_latest)

    def reopen(self,key):
        if key is None: return
        if isinstance(key,str): self.open_site(self.sites[key]);return
        e=self.entries[key]
        lat,lon,*_=json.loads(e.key)
        self.open_site(self.catalogue.get(e.target) or self.sites.get(e.target) or im.free_location(lat,lon),e)

    def load_snapshot(self,key):
        self.serial+=1
        token=self.serial
        def done(snap):
            if token==self.serial:
                self.snapshot=snap
                self.populate()
        self.run('Saved query',lambda:self.db.load(key),done)

    def goto(self,new=False):
        picked=self.point is not None and not new
        x,y=self.point if picked else (self.canvas.x,self.canvas.y)
        value,ok=W.QInputDialog.getText(self,'New investigation' if new else 'Go to',
            ('Map point · edit to go elsewhere\n' if picked else '')+
            'Planetocentric latitude, longitude east (degrees)',text=f'{y:.9f}, {x%360:.9f}')
        if ok and picked and value==f'{y:.9f}, {x%360:.9f}':
            self.centre_point()
            return
        if not ok: return
        try:
            lat,lon=map(float,value.replace(',',' ').split())
            dest=point(lon,lat)
        except ValueError as exc:
            self.log(str(exc),True); return
        if new: self.open_site(im.free_location(lat,lon))
        else: self.navigate(dest)

    def navigate(self,location):
        self.tabs.setCurrentIndex(0)
        self.canvas.navigate(*location,max(self.canvas.z,1000))

    def centre_point(self):
        if self.point is not None:
            self.tabs.setCurrentIndex(0)
            self.canvas.navigate(*self.point)

    def go_site(self):
        if self.site: self.navigate(self.site.centre)

    def reference(self,location):
        if location and W.QMessageBox.question(self,'Working reference',
                f'Use {location[1]:.7f}°, {location[0]%360:.7f}° E for {self.site.id}? Catalogue coordinates stay unchanged.')!=W.QMessageBox.Yes: return
        self.db.set_reference(self.site,location)
        self.header()
        self.canvas.update()

    def point_menu(self,location,raster,pos):
        self.selection_epoch+=1
        self.point,self.point_raster=location,raster
        self.header()
        self.canvas.update()
        self.current().update()
        menu=W.QMenu(self)
        menu.addSection(f'{location[1]:.6f}° N   {location[0]%360:.6f}° E')
        menu.addAction('Selected · '+(self.product or 'No supported product')).setEnabled(False)
        menu.addAction('Under cursor · '+(raster.product if raster else 'Context')).setEnabled(False)
        self.menu(menu,'crop apparent ref near | centrepoint start copy')
        self.show_point_menu(menu,pos)

    def show_point_menu(self,menu,pos):
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(pos)


    def search(self,refresh=False,location=None):
        if not self.site: return
        inst=[k for k,check in self.instruments.items() if check.isChecked()]
        if not inst:
            self.log('Select an instrument.',True); return
        key=(self.snapshot.get('ode_key') or self.snapshot['key']) if refresh else self.site.query(self.radius.value(),inst,location)
        index=self.inventory_path()
        if refresh and self.snapshot.get('bern'):
            index=self.root/'bern'/(self.snapshot['bern']['snapshot']+'.sqlite3')
        if self.snapshot and json.loads(self.snapshot['key'])==json.loads(key):
            key=self.snapshot['key']
        if key in self.active_queries:
            self.log('This exact query is already in progress.');return
        self.active_queries.add(key)
        self.serial+=1
        token=self.serial
        cid=self.site.id
        def result(pair):
            self.active_queries.discard(key)
            snap,status=pair
            if self.serial==token:
                self.snapshot=snap
                self.populate()
                self.query_status.setText(status+'   ·   '+self.query_status.text())
                self.query_status.setToolTip(self.query_status.text())
            self.log(status)
            self.refresh()
        if self.preset_state is None: self.panel('Observations')
        self.run('Find observations · '+cid,lambda:self.db.find_observations(cid,key,refresh,self.offline,index),result,pool=self.queries,phase='Checking',onerror=lambda:self.active_queries.discard(key))

    def sort(self,col):
        self.desc=not self.desc if self.sort_col==col else False
        self.sort_col=col
        self.populate()

    def populate(self):
        if not hasattr(self,'obs'): return
        prior=self.obs.key()
        opened={k for k,item in self.indices.items() if item.treeWidget() and item.isExpanded()}
        index=self.inventory_path()
        self.actions['bern'].setText('Find Bern CaSSIS…' if index and index.is_file() else 'Set up CaSSIS…')
        all_rows=(self.snapshot or {}).get('rows',[])
        self.links=Relationships(all_rows,self.stack.resources.values())
        if self.snapshot:
            lat,lon,radius,inst=json.loads(self.snapshot['key'])
            if getattr(self,'control_key',None)!=self.snapshot['key']:
                if not self.snapshot.get('bern') or self.snapshot.get('ode_key'):
                    for k,c in self.instruments.items(): c.setChecked(k in inst)
                    self.radius.setValue(radius)
                self.control_key=self.snapshot['key']
            bad=[d for d in self.snapshot['diagnostics'] if d['status']!='OK']
            sources=[name for name in inst if not name.startswith(('Bern ','Portable '))]
            scope=f"ODE ±{radius:g} km · {', '.join(sources)}" if sources else ''
            if self.snapshot.get('bern'):
                m=self.snapshot['bern']
                scope+=(' · ' if scope else '')+f"Bern {m['date']} · point footprints through {m['last'][:10]}"
            self.query_status.setText(f'{len(all_rows)} products · {abs(lat):.6f}° {"S" if lat<0 else "N"}, {lon%360:.6f}° E · '+
                                      scope+(' · INCOMPLETE' if bad else ' · '+self.snapshot['created'][:19]+' UTC'))
        else: self.query_status.setText('No saved query displayed. Select instruments and Find observations.')
        self.query_status.setToolTip(self.query_status.text())
        self.rows={}
        self.indices={}
        self.nodes={}
        self.daughters={}
        keys=['product_id','local','coverage','map_scale_raw','utc','incidence_reported',
              'emission_reported','sun_azimuth_est','sun_elevation_est','product_type']
        def field(r,key):
            if key=='local': return len(self.links.children.get(Product.from_row(r),[]))
            if key=='map_scale_raw': return r.get('nominal_m_per_pixel')
            if key=='utc': return str(r.get('utc') or '—')[:10]
            return r.get(key)
        def fmt(value):
            if value is None or value=='': return '—'
            return f'{value:.2f}' if isinstance(value,float) else str(value)
        def sort_key(r):
            value=field(r,keys[self.sort_col])
            try: return (0,float(value))
            except (ValueError,TypeError): return (1,str(value or ''))
        def insert(key,values,children,parent=None):
            item=self.obs.add(key,values,parent)
            self.nodes[key]=children
            self.indices[key]=item
            return item
        def local(resource,parent,products,detail):
            key='file:'+self.stack.key(resource.path)
            self.daughters[key]=resource.path
            associated=self.site and (self.site.id,resource.path) in self.associations
            status='Associated' if associated else 'Local only'
            label=resource.label
            if resource.instrument=='CTX' and resource.kind=='Overview': label+=' (resampled)'
            item=insert(key,[label,status if products else detail,resource.target,f'{resource.spacing:.5g}'],products,parent)
            item.setToolTip(0,self.stack.key(resource.path))
            item.setForeground(0,G.QBrush(G.QColor('#9fdbff')))
        rows=[r for r in self.links.products.values() if not self.coverage.currentIndex()
              or r['coverage'].startswith(self.coverage.currentText())]
        rows.sort(key=sort_key,reverse=self.desc)
        with C.QSignalBlocker(self.obs):
            self.obs.clear()
            for group,products in self.links.groups(rows).items():
                parent=None
                if len(products)>1:
                    common=[fmt(field(next(iter(products.values())),k)) if len({str(field(r,k)) for r in products.values()})==1
                            else 'Varies' for k in keys[2:]]
                    common[2]=common[2][:10]
                    parent=insert(repr(group),[group.instrument+'   '+group.acquisition,
                        summary(self.links.resources(products)),*common],[repr(p) for p in products])
                for p,row in products.items():
                    key=repr(p)
                    self.rows[key]=row
                    items=self.links.resources([p])
                    values=[fmt(field(row,k)) for k in keys[2:]]
                    values[2]=values[2][:10]
                    availability=summary(items)
                    if p.instrument=='CaSSIS' and not items:
                        availability=('Bern cube' if row.get('bern') else 'Via Bern' if row.get('bern_acquisition')
                                      else 'ODE metadata only')
                    if p.instrument=='CTX' and not items:
                        availability='Remote resolved' if any(d['pid']==p.identifier for d in self.resolved.values()) else 'Metadata only'
                    item=insert(key,[('' if parent else p.instrument+'   ')+row['product_id'],
                                     availability,*values],[key],parent)
                    for r in items: local(r,item,[key],r.path.parent.name)
            if self.links.unlinked:
                parent=insert('unlinked',['Outside query / unlinked',len(self.links.unlinked)],[])
                for path,reason in self.links.unlinked.items():
                    local(self.stack.resources[path],parent,[],reason)
            for key in opened:
                if key in self.indices: self.indices[key].setExpanded(True)
            if prior in self.indices: self.obs.setCurrentItem(self.indices[prior])
        self.obs_changed()

    def obs_changed(self):
        key=self.obs.key()
        if self.last_choice!=key:
            self.selection_epoch+=1
            self.last_choice=key
        self.chosen=self.nodes.get(key,[])
        self.stack.related={r.path for r in self.links.resources(
            [Product.from_row(self.rows[k]) for k in self.chosen])}
        if key in self.daughters:
            path=self.daughters[key]
            self.stack.selected=path
            self.stack.related.add(path)
            if path not in self.layer_paths(): self.scope.setCurrentIndex(0)
            r=self.stack.resources[path]
            self.product=None if r.issue else r.identifier
        else:
            row=self.rows.get(key)
            self.product=provider_id(row) if row else None
            if self.product and sum(provider_id(r)==self.product for r in self.links.products.values())!=1:
                self.product=None
        ctx_record=self.ctx_row()
        if ctx_record: self.product=ctx_record['product_id'].upper()
        elif self.optical_row(): self.product=self.optical_row()['product_id'].upper()
        elif self.product and not supported(self.product): self.product=None
        if key and not self.product and self.chosen and self.rows[self.chosen[0]]['instrument']=='CaSSIS':
            self.statusBar().showMessage('No verified Bern cube match. Check the inventory and point coverage in Properties.',6000)
        elif key and not self.product:
            self.statusBar().showMessage('Retrieval requires one verified Bern, HiRISE or CTX EDR product.',5000)
        self.layer_list()
        self.sun.update()
        self.update_properties()
        self.header()
        self.canvas.invalidate()

    def pick_product(self,key):
        if key in self.indices:
            item=self.indices[key]
            if item.parent(): item.parent().setExpanded(True)
            self.obs.setCurrentItem(item)
            item.setSelected(True)
            self.obs.scrollToItem(item)

    def obs_double(self,item,col):
        key=item.data(0,Qt.UserRole)
        if key in self.daughters: self.extent(self.daughters[key])
        elif item.childCount(): item.setExpanded(not item.isExpanded())
        else: self.properties()

    def footprints(self):
        if self.foot.currentIndex()==2: return []
        keys=self.rows if self.foot.currentIndex()==1 else self.chosen
        return [(key,self.rows[key]) for key in keys if key in self.rows]

    def layer_paths(self):
        mode=self.scope.currentIndex()
        subset=None
        if mode==1: subset={p for cid,p in self.associations if self.site and cid==self.site.id}
        if mode==2: subset=getattr(self,'in_view',set())
        if mode==3: subset=self.stack.related
        return self.stack.paths(subset)

    def sync_view(self,frame):
        self.in_view={path for path,_ in frame.outlines}
        if self.scope.currentIndex()==2: self.layer_list()

    def layer_list(self):
        s=self.stack
        ranks={p:i for i,p in enumerate(s.paths(),1)}
        signature=[(p,ranks[p],s.state(p).visible,s.resources[p],p==self.screen_path) for p in self.layer_paths()]
        with C.QSignalBlocker(self.layers):
            if signature==self.layer_signature:
                selected=next((i for i,(p,*_) in enumerate(signature) if p==s.selected),-1)
                self.layers.setCurrentRow(selected)
                return
            self.layer_signature=signature
            scroll=self.layers.verticalScrollBar().value()
            self.layers.clear()
            ranks={p:i for i,p in enumerate(s.paths(),1)}
            for p in self.layer_paths():
                r=s.resources[p]
                size=f'{r.dimensions[0]*r.spacing:.0f} m' if r.kind=='Native crop' else f'{max(r.dimensions)} px'
                label=('CTX '+r.identifier[:3]+' · '+('Resampled overview' if r.kind=='Overview' else r.kind)) if r.instrument=='CTX' else r.kind
                if r.uid.startswith('opt:'):label=r.identifier+' · '+label
                if p==self.screen_path: label='TEMPORARY TOP · '+label
                item=W.QListWidgetItem(f'#{ranks[p]}   {label}  ·  {size}     {r.spacing:.4g} m/px',self.layers)
                item.setToolTip((r.issue or r.identifier)+'\n'+s.key(p))
                item.setData(Qt.UserRole,p)
                item.setCheckState(Qt.Checked if s.state(p).visible else Qt.Unchecked)
                item.setFlags(item.flags() & ~Qt.ItemIsDropEnabled)
                if p==s.selected: self.layers.setCurrentItem(item)
            self.layers.verticalScrollBar().setValue(scroll)

    def layer_changed(self):
        items=self.layers.selectedItems()
        if items: self.select_layer(items[0].data(Qt.UserRole))

    def select_layer(self,path):
        if path is not None and path not in self.stack.rasters: return
        self.stack.selected=path
        if path is None:
            self.obs.clearSelection()
            self.obs_changed()
            return
        key='file:'+self.stack.key(path)
        if key not in self.indices: self.coverage.setCurrentIndex(0)
        if key in self.indices:
            self.pick_product(key)
            self.obs_changed()

    def visibility(self,item):
        self.stack.state(item.data(Qt.UserRole)).visible=item.checkState()==Qt.Checked
        self.save_layers()
        self.layer_signature=None
        self.canvas.invalidate()

    def move_layer(self,step):
        self.stack.move(self.stack.selected,step,set(self.layer_paths()))
        self.changed()

    def reorder(self,paths):
        self.layer_signature=None
        if set(paths)!=set(self.layer_paths()): self.layer_list();return
        keys=iter(self.stack.key(p) for p in paths)
        subset={self.stack.key(p) for p in paths}
        settings=self.stack.settings
        order=[next(keys) if k in subset else k for k in settings]
        self.stack.settings={k:settings[k] for k in order}
        self.changed()

    def finest(self):
        self.stack.sort_resolution()
        self.changed()

    def show_related(self):
        self.scope.setCurrentIndex(3)
        self.panel('Layers')

    def reveal(self):
        path=self.stack.selected
        self.select_layer(path)
        if path in self.links.links:
            self.panel('Observations')
        else:
            resource=self.stack.resources[path]
            choices=[i for i,e in enumerate(self.entries) if not resource.issue and
                     sum(p.instrument==resource.instrument and p.identifier==resource.identifier for p in e.products)==1]
            if not choices: self.properties(); return
            self.panel('History')
            for i in choices:
                self.history.topLevelItem(i).setBackground(0,G.QColor('#176778'))
            self.history.scrollToItem(self.history.topLevelItem(choices[0]))
            self.log('Matching saved queries highlighted. Open one explicitly to change investigation.')

    def associate(self):
        r=self.stack.resources[self.stack.selected]
        self.db.associate(self.site.id,r)
        self.refresh()
        self.log('Linked existing resource to '+self.site.id)

    def properties(self):
        self.update_properties()
        self.panel('Properties')

    def update_properties(self):
        path=self.stack.selected
        parts=[]
        if self.site: parts.append('Investigation   '+self.site.id)
        if path:
            r=self.stack.resources[path]
            parts.extend(['SELECTED LAYER',r.issue or r.identifier,r.label,self.stack.key(path)])
            if path in self.ctx_files:
                data=self.ctx_files[path]
                parts.extend([str(path),'ASU prj_full · '+data['volume'],
                              'Associated' if self.site and (self.site.id,path) in self.associations else 'Available locally',
                              'Zero DN may include unmarked edge padding. Inspect the original before interpreting.',
                              json.dumps(data,indent=2)])
            state=self.stack.state(path)
            with C.QSignalBlocker(self.auto): self.auto.setChecked(state.auto)
            self.sync_contrast(state)
        multi=bool(path and self.stack.rasters[path].multiband)
        self.contrast.setVisible(bool(path and not multi))
        self.multi.setVisible(multi)
        if multi:
            raster=self.stack.rasters[path]
            self.sync_bands(raster,state)
            parts.append('Valid display requires all selected bands. Single-band mode uses its own mask.')
            parts.extend([str(path),json.dumps(getattr(raster,'optical',{}),indent=2)])
        for key in self.chosen:
            r=self.rows[key]
            if r.get('instrument')=='CaSSIS' and not r.get('bern'):
                if r.get('bern_acquisition'):
                    parts.append('Retrieve imagery uses the matching Bern stack · '+r['bern_acquisition'])
                elif not (self.snapshot or {}).get('bern'):
                    parts.append('ODE metadata only. Choose Imagery → Bern inventory and run Find observations with CaSSIS selected.')
                else:
                    parts.append('No confirmed Bern match at this query point. ODE searches an area. Bern tests point containment and archive identity.')
            if r.get('bern'):
                parts.extend(['Bern footprint only · target Sun estimated separately from centre angles',
                              'Colour footprint: '+str(r['colour_coverage']), 'Stereo partner here: '+str(r.get('stereo_partner','none')),
                              'Suspect centre: '+str(r['suspect_center']), 'Missing: '+', '.join(r['missing']),
                              json.dumps(r['bern'],indent=2)])
            parts.extend(['\nARCHIVE PRODUCT',r['product_id'],r['instrument'],r['coverage']])
            for k in ('utc','incidence_reported','emission_reported','sun_azimuth_est','sun_elevation_est','map_scale_raw','map_resolution_raw','nominal_m_per_pixel','ode_id','product_type','volume_id'):
                parts.append(f'{k.replace("_"," ").capitalize()}   {r[k] if r.get(k) is not None else "—"}')
        if not self.chosen and self.site: parts.append(json.dumps(self.site.record,indent=2,ensure_ascii=False))
        self.meta.setPlainText('\n'.join(parts))

    def sync_contrast(self,state):
        # Preserve fractional manual settings until that specific handle moves.
        for slider,dn in ((self.low,state.low),(self.high,state.high)):
            with C.QSignalBlocker(slider):
                byte=self.ctx_files.get(self.stack.selected,{}).get('dtype')=='uint8'
                slider.setRange(min(0,int(state.low)),max(255 if byte else 1023,int(state.high)))
                slider.setValue(round(dn))
            self.readouts[slider].setText(f'{dn:.2f}'.rstrip('0').rstrip('.'))
            self.readouts[slider].setEnabled(not state.auto)
            slider.setEnabled(not state.auto)

    def exact_dn(self,slider):
        path=self.stack.selected
        if not path: return
        state=self.stack.state(path)
        low=slider is self.low
        dn,ok=W.QInputDialog.getDouble(self,'Manual stretch',slider.accessibleName(),
            state.low if low else state.high,-1e9 if low else state.low+1,
            state.high-1 if low else 1e9,2)
        if ok and self.stack.selected==path: self.set_dn(slider,dn)

    def set_dn(self,slider,dn):
        if not self.stack.selected: return
        state=self.stack.state(self.stack.selected)
        if state.auto: return
        if slider is self.low: state.low=min(dn,state.high-1)
        else: state.high=max(dn,state.low+1)
        self.sync_contrast(state)
        self.save_stretch.start()
        c=self.current()
        if c and (c.running or not c.frame or any(r.path==self.stack.selected for r,*_ in c.frame.samples)):
            c.invalidate(stretch=True)

    def finish_stretch(self):
        if self.save_stretch.isActive():
            self.save_stretch.stop()
            self.save_layers()
        c=self.current()
        if c.dirty and not c.running: c.timer.start(0)

    def adjust(self):
        if not self.stack.selected: return
        state=self.stack.state(self.stack.selected)
        state.auto=self.auto.isChecked()
        self.sync_contrast(state)
        self.save_layers()
        self.current().invalidate(stretch=True)

    def source(self):
        if len(self.chosen)!=1: return
        row=self.rows[self.chosen[0]]
        urls=row.get('source_urls',[])
        if urls and urls[0].startswith(('https://','http://')):
            G.QDesktopServices.openUrl(C.QUrl(urls[0]))
        else: self.text('Product metadata',row)

    def current(self):
        return self.tabs.currentWidget()

    def native(self):
        c=self.current()
        if c.raster: c.navigate(c.x,c.y,1/c.devicePixelRatioF())
        elif self.stack.selected:
            r=self.stack.rasters[self.stack.selected]
            x,y=im.pixel_xy(r.transform,r.forward,c.x,c.y)
            centre=(c.x,c.y) if -.5<=x<r.width-.5 and -.5<=y<r.height-.5 else r.centre
            c.navigate(*centre,r.one_zoom)
            self.log(f'Stored {r.res:.5g} m/px · map ≈ {c.z/r.one_zoom:.3g}× (logical pixels)')
        else: self.log('Select a local raster first.')

    def extent(self,path=None):
        r=self.stack.rasters.get(path or self.stack.selected)
        if r:
            self.tabs.setCurrentIndex(0)
            self.canvas.fit(r)

    def toggle_overlays(self):
        self.settings.setValue('inspectorCrops',self.actions['overlays'].isChecked())
        for n in range(1,self.tabs.count()): self.tabs.widget(n).invalidate()

    def inspect(self):
        path=self.stack.selected
        if not path: return
        if self.preset_state is not None: self.map_mode()
        for n in range(1,self.tabs.count()):
            if self.tabs.widget(n).raster.path==path:
                self.tabs.setCurrentIndex(n);return
        r=self.stack.rasters[path]
        canvas=Canvas(self,r)
        self.tabs.addTab(canvas,self.stack.resources[path].kind+' · '+r.product)
        self.tabs.setCurrentWidget(canvas)
        C.QTimer.singleShot(0,canvas.fit)
        if r.overview:
            paths=tuple(self.stack.paths())
            def overlays(result):
                canvas.overlays=[self.stack.rasters[p] for p in result if p in self.stack.rasters]
                canvas.invalidate()
            self.run('Compatible crops',lambda:im.compatible_crops(path,paths),overlays)

    def close_tab(self,n):
        if n:
            widget=self.tabs.widget(n)
            self.tabs.removeTab(n)
            widget.timer.stop()
            widget.hide()


    def retrieve(self,at_point=False,item=None):
        if not self.site: return
        if not item and self.optical_row():
            return self.optical_dialog(self.optical_row(),at_point)
        if not item and self.ctx_row():
            self.ctx_dialog(self.ctx_row(),at_point)
            return
        pid=item.id.upper() if item else self.product
        if not supported(pid):
            self.log('Only verified HiRISE RED products support retrieval.',True);return
        dialog,form=self.retrieval_form(pid,'USGS HiRISE RED','Saved windows only' if self.offline else
                                        'Reuse a matching window or read from the remote image')
        choices={'Native crop at reference':self.site.centre,'Decimated full overview':None}
        if self.point:choices['Native crop at map point']=self.point
        choices['Native crop at map centre']=(self.canvas.x,self.canvas.y)
        if self.roi:choices['Native crop at remembered area']=self.roi[1]
        mode=combo(list(choices))
        mode.setMinimumContentsLength(28)
        if at_point and self.point:mode.setCurrentText('Native crop at map point')
        elif self.roi:mode.setCurrentText('Native crop at remembered area')
        form.addRow('Request',mode)
        coords=W.QLabel()
        form.addRow('Centre',coords)
        if self.point:
            form.addRow('Under map point',W.QLabel(self.point_raster.product if self.point_raster else 'Context / unknown'))
        amount=W.QSpinBox()
        form.addRow('Size',amount)
        options=self.area_options(form,5000)
        def update():
            centre=choices[mode.currentText()]
            overview=centre is None
            options[0].setVisible(not overview)
            amount.setRange(10,8000 if overview else 5000)
            amount.setValue(4000 if overview else self.roi[2] if self.roi and self.roi[2]<=5000 else 500)
            amount.setSuffix(' px maximum side' if overview else ' m across')
            coords.setText('Whole observation' if overview else f'{centre[1]:.7f}°, {centre[0]%360:.7f}° E')
        mode.currentIndexChanged.connect(update)
        update()
        self.buttons(dialog,form)
        if not dialog.exec(): return
        centre=choices[mode.currentText()]
        keep=self.accept_area(options,centre,amount.value(),5000)
        self.download(pid,centre or self.site.centre,amount.value(),centre is None,item,keep)

    def download(self,pid,centre,amount,overview,item=None,keep=False):
        record=self.site.record
        self.selection_epoch+=1
        guard=self.presentation()
        row=self.rows[self.chosen[0]] if not item and len(self.chosen)==1 else None
        def done(result):
            path,hit=result
            self.log(('Reused ' if hit else 'Retrieved ')+self.stack.key(path)+' for '+record['candidate_id'])
            def display():
                if guard==self.presentation() and path in self.stack.rasters:
                    self.show_retrieval(path,keep)
            self.refresh(display)
        def retrieve():
            # Re-read potential matches after preceding publications in the writer queue.
            from marsexplorer.core.model import Resource
            inventory=[]
            for path in im.all_cached(self.root):
                if path.parent.name.upper().endswith('_'+pid.upper()):
                    inventory.append(Resource.read(self.root,im.MapRaster(path)))
            return self.db.retrieve(record,self.records,pid,centre,amount,overview,inventory,self.offline,item,row)
        self.run('HiRISE · '+pid,retrieve,done,writer=True,phase='Running GDAL / reuse')

    def apparent(self):
        r=self.point_raster
        cid=self.site.id
        location=self.point
        if W.QMessageBox.question(self,'Save observation-specific position',
                f'{cid}  ·  {r.product}\n{self.stack.key(r.path)}\n{location[1]:.7f}°, {location[0]%360:.7f}° E\n'
                'Save this apparent position? The working reference stays unchanged.')==W.QMessageBox.Yes:
            metadata=getattr(r,'ctx',None)
            optical=getattr(r,'optical',None)
            channels=tuple(self.stack.state(r.path).channels or r.default_bands) if optical else ()
            self.run('Saving apparent position',lambda:self.db.apparent(cid,r.path,location,metadata,optical,channels),lambda _:self.refresh(),writer=True)

    def usgs(self):
        if self.offline:
            self.log('Independent USGS search requires a network connection.',True);return
        ident,ok=W.QInputDialog.getText(self,'USGS HiRISE','Observation ID, or leave empty for a search near the reference')
        if not ok: return
        ident=ident.strip().upper().removesuffix('_RED')
        if ident and not supported(ident+'_RED'):
            self.log('Enter an observation ID such as PSP_003647_1745.',True);return
        token,centre=self.serial,self.site.centre
        def result(data):
            items,report,*_=data
            self.log('\n'.join(report))
            if token!=self.serial: return
            if not items:
                self.text('USGS search','\n'.join(report));return
            value,ok=W.QInputDialog.getItem(self,'USGS results','Select RED asset',[i.id for i in items],0,False)
            if ok: self.retrieve(item=next(i for i in items if i.id==value))
        self.run('USGS search',lambda:im.location_search(centre,observation=ident or None),result,writer=True,phase='Checking')

    def buttons(self,dialog,form):
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.Ok|W.QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

    def notes(self):
        path=self.root/'cave_explorer_notes_v4.json'
        try:
            content=json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
            if not isinstance(content,dict): raise ValueError('Unexpected notes format')
        except (ValueError,OSError) as exc:
            self.log(f'Cannot read notes: {exc}',True); return
        cid=self.site.id
        dialog=W.QDialog(self,windowTitle='Investigation · '+cid)
        form=W.QFormLayout(dialog)
        name,assessed=self.targets.get(cid,('',False))
        label=W.QLineEdit(name)
        form.addRow('Investigation name',label)
        review=W.QCheckBox('Assessed by me',checked=assessed)
        form.addRow(review)
        note=W.QPlainTextEdit()
        note.setPlainText(content.get(cid,self.db.portable(cid)[0].get('notes') or ''))
        form.addRow(note)
        self.buttons(dialog,form)
        if dialog.exec():
            try:
                latest=json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
                if latest.get(cid)!=content.get(cid): raise ValueError('Notes changed in another window. Reopen notes.')
                latest[cid]=note.toPlainText()
                temp=path.with_suffix('.tmp')
                temp.write_text(json.dumps(latest,indent=2,ensure_ascii=False),encoding='utf8')
                temp.replace(path)
                self.db.edit_target(cid,label=label.text(),assessed=review.isChecked())
                self.refresh()
            except (OSError,ValueError) as exc: self.log(str(exc),True)

    def text(self,title,data):
        dialog=W.QDialog(self,windowTitle=title)
        layout=W.QVBoxLayout(dialog)
        field=W.QPlainTextEdit(readOnly=True)
        field.setPlainText(data if isinstance(data,str) else json.dumps(data,indent=2,ensure_ascii=False))
        layout.addWidget(field)
        dialog.resize(650,485)
        dialog.show()

    def evidence(self):
        cid=self.site.id
        legacy=self.root/'refined_positions_v4.csv'
        prior=[]
        if legacy.exists():
            with legacy.open(encoding='utf-8-sig',newline='') as f:
                prior=[r for r in csv.DictReader(f) if r.get('candidate_id')==cid]
        from marsexplorer.imagery.optical import Library
        events=self.db.evidence(cid)
        available={r.key(self.root) for r in self.stack.resources.values()}
        for event in events:
            if 'path' in event: event['available_now']=event['path'] in available
        self.text('Investigation record · '+cid,dict(original=self.site.record,
            reference_signed_east=self.site.reference,events=events,legacy_positions=prior,optical=Library(self.db).manifest(cid,self.stack)))

    def diagnostics(self):
        self.text('Archive query',dict(index=str(self.db.path),query=(self.snapshot or {}).get('key'),
            diagnostics=(self.snapshot or {}).get('diagnostics'),selected=[self.rows[k] for k in self.chosen]))

    def ctx_info(self):
        self.text('CTX diagnostics',dict(cache=str(self.tiles.root),disk_hits=self.tiles.hits,
            network=self.tiles.live,failed_keys=[str(k) for k in self.tiles.failed],
            pending=len(self.tiles.pending),offline=self.tiles.opts.offline,limit_MiB=self.tiles.opts.cache_mib))

    def manage(self):
        dialog=W.QDialog(self,windowTitle='Local imagery cache')
        layout=W.QVBoxLayout(dialog)
        listing=Tree(['Resource','Stored m/px','MB','File location'],[260,110,90,550])
        layout.addWidget(listing)
        for path,r in self.stack.resources.items():
            try: size=f'{path.stat().st_size/1e6:.1f}'
            except OSError: size='Missing'
            listing.add(path,[r.kind+' · '+r.identifier,f'{r.spacing:.5g}',size,str(path)])
        row,buttons=panel(False)
        layout.addWidget(row)
        for name in ('extent','inspect','link','unlink','showfile'):
            button=W.QPushButton(self.actions[name].text())
            button.clicked.connect(lambda _,n=name:(self.select_layer(listing.key()),dialog.accept(),
                                   self.actions[n].trigger()) if listing.key() else None)
            buttons.addWidget(button)
        delete=W.QPushButton('Delete / remove reference…')
        def remove():
            path=listing.key()
            if path:
                self.select_layer(path)
                dialog.accept()
                self.delete_resource()
        delete.clicked.connect(remove)
        buttons.addWidget(delete)
        dialog.resize(1090,470)
        dialog.exec()


def application():
    app=W.QApplication.instance() or W.QApplication(sys.argv[:1])
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    return app


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version',action='version',version='MarsExplorer v'+VERSION)
    parser.add_argument('--candidate')
    parser.add_argument('--catalogue',type=Path)
    parser.add_argument('--offline',action='store_true',help='Use saved imagery and queries only')
    parser.add_argument('--ctx-simulate',action='store_true')
    parser.add_argument('--ctx-cache-dir',type=Path)
    parser.add_argument('--ctx-source-dir',type=Path,help='Persistent ASU full strip directory')
    parser.add_argument('--workspace',type=Path,help='Separate data folder including a private archive index')
    args=parser.parse_args()
    if not args.workspace and paths.legacy_db().exists() and not paths.database(paths.workspace()).exists():
        parser.error('Existing v4.8c archive detected. Migrate it before first use or specify --workspace for isolated data.')
    app=application()
    win=Window(args.workspace,paths.database(paths.workspace(args.workspace)) if args.workspace else None,
               args.offline,args.ctx_simulate,args.catalogue,args.ctx_cache_dir or
               paths.mosaic_cache(paths.workspace(args.workspace) if args.workspace else None),args.ctx_source_dir)
    win.show()
    if args.candidate:
        record=win.catalogue[args.candidate]
        win.open_site(record)
    sys.exit(app.exec())


if __name__=='__main__':
    main()
