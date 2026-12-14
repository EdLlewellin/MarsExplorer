"""Small reusable Qt Widgets for the MarsExplorer workspace."""
import math
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt, QPointF

STYLE="""
QMainWindow, QWidget {background:#171d25;color:#e5ebf2;font:9pt "Segoe UI";}
QMenuBar, QMenu, QMenuBar::item {background:#1a212b;}
QMenuBar::item {padding:4px 10px;}
QMenu {border:1px solid #455465;padding:4px;}
QMenu::item {padding:6px 24px;}
QMenu::item:selected,QMenuBar::item:selected {background:#195c91;}
QMenu::separator {height:1px;background:#354352;margin:4px;}
QWidget:disabled, QMenu::item:disabled {color:#748396;}
QToolBar {border:0;border-bottom:1px solid #384656;spacing:4px;padding:4px;background:#1b222b;}
QToolBar::separator {width:1px;background:#3c4857;margin:4px;}
QToolButton, QPushButton {padding:5px 8px;border:1px solid #3d4e60;border-radius:4px;background:#25303c;}
QToolBar QToolButton {background:transparent;border:1px solid transparent;padding:5px 9px;}
QToolButton:hover,QPushButton:hover {background:#32465c;border-color:#587590;}
QToolButton:checked,QPushButton:checked {background:#124673;border-color:#378bd2;}
QToolButton#primary {background:#18588e;border-color:#3279b1;}
QToolButton#primary:hover {background:#236da8;}
QToolButton::menu-indicator {image:none;}
QFrame#banner {background:#131a22;border-bottom:1px solid #334050;}
QFrame#banner QLabel {background:transparent;}
QLabel#site {font:600 13pt "Segoe UI";color:#f2f7fc;}
QLabel#kicker {font:600 8pt "Segoe UI";color:#96b1ca;letter-spacing:1px;}
QLabel#brief {color:#bdcbd9;font:10pt "Segoe UI";}
QLabel#muted {color:#9babbe;}
QDockWidget {font-weight:600;border:1px solid #394653;}
QDockWidget::title {background:#252f3b;padding:6px 8px;}
QDockWidget::float-button,QDockWidget::close-button {background:#8998a9;border-radius:3px;}
QMainWindow::separator {background:#34404d;width:4px;height:4px;}
QMainWindow::separator:hover {background:#4499d5;}
QSlider::groove:horizontal {height:5px;background:#485865;border-radius:2px;}
QSlider::sub-page:horizontal {background:#429ae2;border-radius:2px;}
QSlider::handle:horizontal {width:13px;margin:-5px 0;background:#dfefff;border-radius:6px;}
QSlider::handle:horizontal:hover {background:#72c5ff;}
QSlider::handle:horizontal:disabled,QSlider::sub-page:horizontal:disabled {background:#687782;}
QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox,QTextEdit,QPlainTextEdit {
 background:#222c37;border:1px solid #425264;border-radius:4px;padding:4px 5px;selection-background-color:#145e9e;}
QTreeView,QListWidget,QTableView {background:#171e27;alternate-background-color:#1b232d;
 border:0;outline:0;selection-background-color:#125990;selection-color:white;}
QTreeView::item,QListWidget::item {padding:4px 3px;border-bottom:1px solid #26303c;}
QTreeView::item:selected,QListWidget::item:selected {background:#125990;color:white;}
QTreeView::item:hover:!selected,QListWidget::item:hover:!selected {background:#25384a;}
QHeaderView::section {background:#202a35;color:#bbcadd;border:0;border-bottom:1px solid #405061;
 padding:5px 4px;font-weight:600;}
QTabBar::tab {padding:6px 15px;background:#1b232e;border-bottom:2px solid #283646;}
QTabBar::tab:selected {background:#243342;border-bottom:2px solid #4faaff;color:white;}
QTabWidget::pane {border:0;}
QStatusBar {background:#161c24;border-top:1px solid #384657;}
QStatusBar::item {border:0;}
QScrollBar {background:#1b232c;border:0;}
QScrollBar:vertical {width:12px;}
QScrollBar:horizontal {height:12px;}
QScrollBar::handle {background:#465769;border-radius:4px;min-height:15px;min-width:15px;}
QScrollBar::add-line,QScrollBar::sub-line {width:0;height:0;}
QToolTip {color:#eef4fc;background:#26384b;border:1px solid #536982;padding:4px;}
"""


def icon(name, pixels=48):
    pix=G.QPixmap(pixels,pixels)
    pix.fill(Qt.transparent)
    p=G.QPainter(pix)
    p.setRenderHint(G.QPainter.Antialiasing)
    p.scale(pixels/24,pixels/24)
    p.setPen(G.QPen(G.QColor('#dce9f7'),1.8,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
    if name in ('plus','minus','search'):
        p.drawEllipse(3,3,13,13); p.drawLine(14,14,21,21)
        if name!='search': p.drawLine(6,10,13,10)
        if name=='plus': p.drawLine(10,6,10,13)
    elif name in ('target','world'):
        p.drawEllipse(3,3,18,18)
        if name=='world': p.drawEllipse(8,3,8,18); p.drawLine(3,12,21,12)
        else:
            p.drawEllipse(10,10,4,4)
            for _ in range(4):
                p.drawLine(12,1,12,6);p.translate(12,12);p.rotate(90);p.translate(-12,-12)
    elif name=='map':
        for _ in range(4):
            p.drawLine(3,3,9,3);p.drawLine(3,3,3,9);p.translate(12,12);p.rotate(90);p.translate(-12,-12)
    elif name=='sun':
        p.drawEllipse(7,7,10,10)
        for _ in range(8):
            p.drawLine(12,2,12,4);p.translate(12,12);p.rotate(45);p.translate(-12,-12)
    elif name=='history':
        p.drawEllipse(3,3,18,18);p.drawLine(12,6,12,12);p.drawLine(12,12,16,14)
    elif name=='download':
        p.drawLine(12,2,12,15);p.drawLine(7,10,12,15);p.drawLine(17,10,12,15)
        p.drawLine(3,15,3,20);p.drawLine(3,20,21,20);p.drawLine(21,20,21,15)
    elif name=='pin':
        p.drawEllipse(5,2,14,14);p.drawEllipse(10,7,4,4);p.drawLine(7,14,12,22);p.drawLine(17,14,12,22)
    elif name=='layers':
        p.drawPolygon(G.QPolygonF([QPointF(2,7),QPointF(12,2),QPointF(22,7),QPointF(12,12)]))
        for y in (12,17): p.drawLine(2,y,12,y+5);p.drawLine(12,y+5,22,y)
    elif name=='site':
        p.setPen(Qt.NoPen)
        gradient=G.QRadialGradient(8,6,18)
        gradient.setColorAt(0,G.QColor('#f1aa6b'))
        gradient.setColorAt(.65,G.QColor('#c45b38'))
        gradient.setColorAt(1,G.QColor('#69342c'))
        p.setBrush(gradient);p.drawEllipse(1,1,22,22)
        p.setBrush(G.QColor('#73302565'))
        p.drawEllipse(6,13,8,4);p.drawEllipse(13,6,6,3)
    else:
        p.drawRect(3,4,18,16);p.drawLine(9,4,9,20);p.drawLine(9,14,21,14)
    p.end()
    pix.setDevicePixelRatio(2 if pixels==48 else 1)
    return G.QIcon(pix)


def panel(vertical=True,margin=4):
    widget=W.QWidget()
    layout=(W.QVBoxLayout if vertical else W.QHBoxLayout)(widget)
    layout.setContentsMargins(margin,margin,margin,margin)
    layout.setSpacing(4)
    return widget,layout


def tool(action,small=False):
    button=W.QToolButton()
    button.setDefaultAction(action)
    button.setToolButtonStyle(Qt.ToolButtonIconOnly if small else Qt.ToolButtonTextBesideIcon)
    return button


def combo(values):
    box=W.QComboBox()
    box.addItems(values)
    box.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(5)
    return box


class Tree(W.QTreeWidget):
    def __init__(self,labels,widths,nested=False):
        super().__init__()
        self.setColumnCount(len(labels))
        self.setHeaderLabels(labels)
        self.setRootIsDecorated(nested)
        self.setExpandsOnDoubleClick(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.setIndentation(16)
        self.header().setStretchLastSection(False)
        self.header().setSectionsClickable(True)
        for i,w in enumerate(widths): self.setColumnWidth(i,w)
        self.setHorizontalScrollMode(self.ScrollMode.ScrollPerPixel)
        self.setMinimumSize(100,50)

    def add(self,key,values,parent=None):
        item=W.QTreeWidgetItem(parent or self,[str(v) for v in values])
        item.setData(0,Qt.UserRole,key)
        for i,value in enumerate(values): item.setToolTip(i,str(value))
        return item

    def key(self):
        items=self.selectedItems()
        return items[0].data(0,Qt.UserRole) if items else None


class Layers(W.QListWidget):
    reordered=C.Signal(object)
    cleared=C.Signal()
    def __init__(self):
        super().__init__()
        self.setDragDropMode(self.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setMinimumSize(100,55)
        self.setAlternatingRowColors(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def dropEvent(self,e):
        with C.QSignalBlocker(self):
            super().dropEvent(e)
        self.reordered.emit([self.item(n).data(Qt.UserRole) for n in range(self.count())])

    def keyPressEvent(self,e):
        if e.key()==Qt.Key_Escape: self.cleared.emit()
        else: super().keyPressEvent(e)

    def mousePressEvent(self,e):
        item=self.itemAt(e.pos())
        self.was_selected=item and item.isSelected() and e.button()==Qt.LeftButton
        self.press=e.pos()
        self.pressed_check=bool(item and e.pos().x()<24 and e.button()==Qt.LeftButton)
        if self.pressed_check:
            item.setCheckState(Qt.Unchecked if item.checkState()==Qt.Checked else Qt.Checked)
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self,e):
        if getattr(self,'pressed_check',False):
            self.pressed_check=False
            return
        if getattr(self,'was_selected',False) and e.pos().x()>=24 and (e.pos()-self.press).manhattanLength()<4:
            self.cleared.emit()
        else: super().mouseReleaseEvent(e)


class Sun(W.QWidget):
    def __init__(self,win):
        super().__init__()
        self.win=win
        self.hits=[]
        self.setMinimumSize(150,130)
        self.setToolTip('Azimuth clockwise from north. Zenith at centre. Click to select a product.')

    def paintEvent(self,e):
        p=G.QPainter(self)
        p.setRenderHint(G.QPainter.Antialiasing)
        x,y=self.width()/2,self.height()/2
        r=min(x,y)-20
        p.setPen(G.QColor('#526276'))
        for frac in (1/3,2/3,1): p.drawEllipse(QPointF(x,y),r*frac,r*frac)
        for text,dx,dy in [('N',0,-1),('E',1,0),('S',0,1),('W',-1,0)]:
            p.setPen(G.QColor('#526276'))
            p.drawLine(QPointF(x,y),QPointF(x+r*dx,y+r*dy))
            p.setPen(G.QColor('#e2ebf4'))
            p.drawText(QPointF(x+(r+12)*dx-4,y+(r+12)*dy+4),text)
        self.hits=[]
        seen=set()
        for key in sorted(self.win.rows,key=lambda k:(k not in self.win.chosen,'bern' not in self.win.rows[k])):
            row=self.win.rows[key]
            az,el=row.get('sun_azimuth_est'),row.get('sun_elevation_est')
            if az is None or el is None or not 0<=el<=90 or row['coverage']!='Contains target': continue
            if row['instrument']=='CaSSIS':
                acquisition=row.get('bern_acquisition') or row.get('observation_id')
                if acquisition and ('CaSSIS',acquisition) in seen:continue
                seen.add(('CaSSIS',acquisition))
            elif row['instrument']=='HiRISE' and row.get('utc'):
                from marsexplorer.core.model import Product
                parent=Product.from_row(row).parent(row)
                if parent and parent in seen:continue
                seen.add(parent)
            a=math.radians(az)
            d=r*(90-el)/90
            pos=QPointF(x+d*math.sin(a),y-d*math.cos(a))
            selected=key in self.win.chosen
            p.setBrush(G.QColor('#ffce54' if selected else '#59b2f5'))
            p.setPen(G.QColor('#161b22'))
            size=6 if selected else 4
            p.drawEllipse(pos,size,size)
            self.hits.append((pos,key))
        p.end()

    def mousePressEvent(self,e):
        hits=sorted(((pos-e.position()).manhattanLength(),key) for pos,key in self.hits)
        if hits and hits[0][0]<10:
            keys=[k for d,k in hits if d==hits[0][0]]
            current=self.win.obs.key()
            self.win.pick_product(keys[(keys.index(current)+1)%len(keys)] if current in keys else keys[0])
