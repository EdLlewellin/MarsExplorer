"""Qt thread owns all rows and callbacks. Worker reports are immutable tuples."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from threading import Event
import time
import traceback

from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt,QEvent

from marsexplorer.gui.panels import Tree,panel


@dataclass
class Job:
    label: str
    done: object
    failed: object
    site: str
    writer: bool
    phase: str
    cooperative: bool
    event: Event=field(default_factory=Event)
    started: float=0
    progress: tuple=()
    item: object=None

    def __call__(self,used,total):
        self.phase='Processing' if self.label.startswith(('Portable','Export')) else 'Downloading'
        self.progress=(used,total,time.monotonic())

    def processing(self):
        self.phase='Processing'

    def describe(self):
        if not self.progress: return ''
        used,total,when=self.progress
        if self.label=='Portable inventory':return f'{used} / {total} resources'
        elapsed=when-self.started
        rate=f' · {used/elapsed/1024:,.0f} KiB/s' if elapsed>0 and used else ''
        return f'{used:,}'+(f' / {total:,}' if total else '')+' B'+rate


class Jobs:
    def setup_jobs(self):
        self.tasks={}
        self.writers=ThreadPoolExecutor(1)
        self.queries=ThreadPoolExecutor(1)
        self.job_number=0
        self.busy=W.QPushButton('Activity')
        self.busy.setCursor(Qt.PointingHandCursor)
        self.busy.setStyleSheet('QPushButton {background:#18588e;border-color:#478fc8;color:white;}'
                                'QPushButton:hover {background:#236da8;}')
        self.readout.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Preferred)
        self.readout.setMinimumWidth(0)
        self.statusBar().installEventFilter(self)
        self.busy.clicked.connect(self.show_jobs)
        self.busy.setToolTip('Show jobs and diagnostic log')

    def eventFilter(self,obj,event):
        if (event.type()==QEvent.MouseButtonRelease and obj is self.statusBar()
                and obj.currentMessage() and event.button()==Qt.LeftButton):
            self.show_jobs()
            return True
        return super().eventFilter(obj,event)

    def show_jobs(self):
        self.panel('Activity')
        active=[j.item for f,j in self.tasks.items() if j.item is not None and not f.done()]
        if active:
            self.jobs.setCurrentItem(active[0])
            self.jobs.scrollToItem(active[0])
        self.jobs.setFocus()

    def job_panel(self):
        body,col=panel()
        self.jobs=Tree(['Job / site','State','Transfer'],[170,105,205])
        col.addWidget(self.jobs,2)
        button=W.QPushButton('Cancel selected job')
        button.clicked.connect(self.cancel_selected)
        col.addWidget(button)
        note=W.QLabel('Queued work can be cancelled. Running CTX requests stop at safe checkpoints. Other running calls must finish.')
        note.setWordWrap(True)
        col.addWidget(note)
        col.addWidget(self.activity,1)
        return body

    @property
    def downloading(self):
        return any(j.writer for j in self.tasks.values())

    def cancel_selected(self):
        for f,j in self.tasks.items():
            if j.item is self.jobs.currentItem() and j.item is not None:
                self.cancel_job(f)
                return

    def cancel_job(self,f):
        if f.done(): return
        job=self.tasks[f]
        if f.cancel(): return
        if job.cooperative:
            job.event.set()
        else:
            self.log('This running operation must finish before it can close.',True)

    def run(self,label,fn,done,pool=None,onerror=None,*,writer=False,phase='Processing',cooperative=False):
        site=self.site.id if self.site else ''
        job=Job(label,done,onerror,site,writer,phase,cooperative)
        if label:
            self.job_number+=1
            title=f'{self.job_number}   {label}   {site}'
            job.item=self.jobs.add(self.job_number,[title,'Queued',''])
            self.jobs.scrollToBottom()
            self.log(title+'…')
        def work():
            job.started=time.monotonic()
            return fn(job.event,job) if cooperative else fn()
        future=(pool or (self.writers if writer else self.pool)).submit(work)
        self.tasks[future]=job
        if writer: self.header()
        return future

    def poll(self):
        for f in list(self.tasks):
            if f not in self.tasks: continue  # nested Qt event loop
            job=self.tasks[f]
            if not f.done():
                if job.item is not None and f.running():
                    state='Cancelling' if job.event.is_set() else job.phase
                    job.item.setText(1,state)
                    job.item.setToolTip(1,state)
                    job.item.setText(2,job.describe())
                continue
            self.tasks.pop(f)
            state='Completed'
            try:
                if f.cancelled(): raise InterruptedError('Cancelled before start')
                result=f.result()
                job.done(result)
                if job.label: self.log(job.label+' complete · '+job.site)
            except Exception as exc:
                if job.failed: job.failed()
                if f.cancelled() or isinstance(exc,InterruptedError) and job.event.is_set():
                    state='Cancelled'
                    self.log(job.label+' cancelled · '+job.site)
                else:
                    state='Failed'
                    reason=str(exc) or type(exc).__name__
                    if job.label.startswith('CTX'):
                        reason+=' · Try a smaller crop, check the native grid or use a verified strip.'
                    self.log(f'{job.label or "Background task"} · {job.site} · {reason}',True)
                    if job.item is not None: job.item.setToolTip(1,reason)
                    traceback.print_exc()
            if job.item is not None:
                job.item.setText(1,state)
                if state!='Failed': job.item.setToolTip(1,state)
                job.item.setText(2,job.describe())
                job.item.setToolTip(2,job.describe())
            if job.writer: self.header()
        while self.jobs.topLevelItemCount()>200 and self.jobs.topLevelItem(0).text(1) in (
                'Completed','Cancelled','Failed'):
            self.jobs.takeTopLevelItem(0)
        active=[f for f,j in self.tasks.items() if j.label]
        running=sum(f.running() for f in active)
        status=f'◌ {running} active · {len(active)-running} queued' if active else (
            f'CTX · {len(self.tiles.pending)} tiles' if self.tiles.pending else '●  Ready')
        self.busy.setText('Activity   |   '+('Offline   ' if self.offline else '')+status)
