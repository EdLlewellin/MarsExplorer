"""Render the original Qt site emblem. Run from the project root."""
import io
from pathlib import Path
import sys
from PIL import Image
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QBuffer, QIODevice
sys.path.insert(0, str(Path('src').resolve()))
from marsexplorer.gui.panels import icon

app = QApplication([])
data = QBuffer()
data.open(QIODevice.WriteOnly)
assert icon('site', 1024).pixmap(1024, 1024).toImage().save(data, 'PNG')
image = Image.open(io.BytesIO(bytes(data.data())))
for ext in ['png', 'ico', 'icns']:
    image.save(Path(__file__).with_name('MarsExplorer.' + ext))
