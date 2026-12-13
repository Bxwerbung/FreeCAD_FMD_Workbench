"""Slicer-style sliders over the 3D view: a two-handle layer range on the right (cut, sliced and G-code views)
and, in the sliced view, a path scrubber at the bottom that moves a nozzle along the top layer (FDMPlate)."""
import FreeCAD
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

import FDMPlate

SCRUB_STEP = 0.1     # mm of print path per scrubber step
PLAY_SPEED = 20.0    # mm of print path per timer tick while playing
PLAY_TICK = 30       # ms between ticks
MARGIN = 12          # px from the view border


class RangeSlider(QtWidgets.QWidget):
    """Vertical slider with a lower and an upper handle; emits rangeChanged(lo, hi) (layer indices)."""
    rangeChanged = QtCore.Signal(int, int)
    HANDLE = 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self.count, self.lo, self.hi, self._drag = 1, 0, 0, None
        self.labels = []  # text per layer, shown next to the handles
        self.setFixedWidth(90)
        self.setFocusPolicy(QtCore.Qt.ClickFocus)

    def set_count(self, count, labels):
        keep = count == self.count  # same slicing: keep the range the user set
        self.count, self.labels = max(count, 1), labels
        if not keep:
            self.lo, self.hi = 0, self.count - 1
        self.update()
        self.rangeChanged.emit(self.lo, self.hi)

    def set_range(self, lo, hi):
        lo, hi = max(0, min(lo, self.count - 1)), max(0, min(hi, self.count - 1))
        if lo > hi:
            lo, hi = (hi, hi) if self._drag == "hi" else (lo, lo)
        if (lo, hi) != (self.lo, self.hi):
            self.lo, self.hi = lo, hi
            self.update()
            self.rangeChanged.emit(lo, hi)

    def _y(self, index):  # bottom layer at the bottom
        top, bottom = self.HANDLE, self.height() - self.HANDLE
        return bottom - (bottom - top) * index / max(self.count - 1, 1)

    def _index(self, y):
        top, bottom = self.HANDLE, self.height() - self.HANDLE
        return round((bottom - y) / max(bottom - top, 1) * (self.count - 1))

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        x = self.width() - 20
        p.setPen(QtGui.QPen(QtGui.QColor(150, 150, 150), 4))
        p.drawLine(x, self._y(0), x, self._y(self.count - 1))
        p.setPen(QtGui.QPen(QtGui.QColor(255, 140, 0), 4))
        p.drawLine(x, self._y(self.lo), x, self._y(self.hi))
        p.setPen(QtGui.QColor(30, 30, 30))
        for index in (self.lo, self.hi):
            y = self._y(index)
            p.setBrush(QtGui.QColor(255, 140, 0))
            p.drawEllipse(QtCore.QPointF(x, y), self.HANDLE / 2, self.HANDLE / 2)
            text = self.labels[index] if index < len(self.labels) else str(index + 1)
            p.drawText(QtCore.QRectF(0, y - 8, x - 10, 16), QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, text)

    def mousePressEvent(self, event):
        index = self._index(event.pos().y())
        # the nearer handle; on a tie the upper one, so a collapsed range can be pulled up again
        self._drag = "hi" if abs(index - self.hi) <= abs(index - self.lo) else "lo"
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag == "hi":
            self.set_range(self.lo, self._index(event.pos().y()))
        elif self._drag == "lo":
            self.set_range(self._index(event.pos().y()), self.hi)

    def mouseReleaseEvent(self, event):
        self._drag = None

    def keyPressEvent(self, event):  # arrows move the upper handle, like in slicers
        step = {QtCore.Qt.Key_Up: 1, QtCore.Qt.Key_Down: -1}.get(event.key())
        if step:
            self.set_range(self.lo, self.hi + step)
        else:
            super().keyPressEvent(event)


class _Overlay(QtCore.QObject):
    """Sliders as children of the 3D view widget, kept at the right and bottom border on resize."""

    def __init__(self, view_widget):
        super().__init__(view_widget)
        self.view_widget = view_widget
        self.process = None
        self.layers = RangeSlider(view_widget)
        self.layers.rangeChanged.connect(self._range_changed)
        self.bar = QtWidgets.QWidget(view_widget)
        row = QtWidgets.QHBoxLayout(self.bar)
        row.setContentsMargins(0, 0, 0, 0)
        self.play = QtWidgets.QToolButton()
        self.play.setText("▶")
        self.play.setCheckable(True)
        self.play.toggled.connect(self._toggle_play)
        self.path = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.path.valueChanged.connect(self._scrubbed)
        row.addWidget(self.play)
        row.addWidget(self.path)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        view_widget.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Resize:
            self.place()
        return False

    def place(self):
        w, h = self.view_widget.width(), self.view_widget.height()
        top, bottom = MARGIN, 2 * MARGIN + 30  # bottom: room for the path scrubber
        prefs = "User parameter:BaseApp/Preferences/"
        if FreeCAD.ParamGet(prefs + "View").GetBool("ShowNaviCube", True):
            cube = FreeCAD.ParamGet(prefs + "NaviCube")
            corner, size = cube.GetInt("CornerNaviCube", 1), cube.GetInt("CubeSize", 132)
            if corner == 1:  # top right (FreeCAD's default): start below the navigation cube
                top += size
            elif corner == 3:  # bottom right: end above it
                bottom = max(bottom, size + MARGIN)
        self.layers.setGeometry(w - self.layers.width() - MARGIN, top, self.layers.width(), max(h - top - bottom, 60))
        self.bar.setGeometry(MARGIN + 60, h - MARGIN - 26, max(w - 2 * MARGIN - 180, 100), 26)

    def _range_changed(self, lo, hi):
        FDMPlate.set_layer_range(lo, hi)
        if self.bar.isVisible():
            total = FDMPlate.set_progress(hi, None, self.process)
            self.path.blockSignals(True)
            self.path.setRange(0, round(total / SCRUB_STEP))
            self.path.setValue(self.path.maximum())  # a new top layer starts fully printed
            self.path.blockSignals(False)

    def _scrubbed(self, value):
        length = None if value >= self.path.maximum() else value * SCRUB_STEP
        FDMPlate.set_progress(self.layers.hi, length, self.process)

    def _toggle_play(self, on):
        self.play.setText("⏸" if on else "▶")
        if on and self.path.value() >= self.path.maximum():
            self.path.setValue(0)
        self.timer.start(PLAY_TICK) if on else self.timer.stop()

    def _tick(self):
        if self.path.value() < self.path.maximum():
            self.path.setValue(self.path.value() + round(PLAY_SPEED / SCRUB_STEP))
        elif self.layers.hi < self.layers.count - 1:
            self.layers.set_range(self.layers.lo, self.layers.hi + 1)
            self.path.setValue(0)
        else:
            self.play.setChecked(False)

    def close(self):
        self.timer.stop()
        self.view_widget.removeEventFilter(self)
        self.layers.deleteLater()
        self.bar.deleteLater()


_overlay = None


def _view_widget():
    area = Gui.getMainWindow().findChild(QtWidgets.QMdiArea)
    sub = area.activeSubWindow() if area else None
    return sub.widget() if sub else None


def show(name, labels, process):
    """Sliders for the view name ("cut", "sliced", "gcode"); labels: text per layer, bottom first.
    process: FDMProcess for the print order of the sliced view's scrubber."""
    global _overlay
    widget = _view_widget()
    if name == "model" or not labels or widget is None:
        hide()
        return
    if _overlay is not None and _overlay.view_widget is not widget:
        hide()
    if _overlay is None:
        _overlay = _Overlay(widget)
    _overlay.process = process
    _overlay.play.setChecked(False)
    _overlay.bar.setVisible(name == "sliced")
    _overlay.layers.show()
    _overlay.place()
    _overlay.layers.set_count(len(labels), labels)


def hide():
    global _overlay
    if _overlay is not None:
        try:
            _overlay.close()
        except RuntimeError:
            pass  # the view was closed and took the widgets with it
        _overlay = None
