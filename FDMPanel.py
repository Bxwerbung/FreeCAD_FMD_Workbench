import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

import FDMGui
import fdm_models
import FDMPlate
import FDMi18n
from FDMi18n import tr

class _NozzleGrid(QtWidgets.QWidget):
    """Düsen-Boxen untereinander; zwei nebeneinander, sobald die Breite für zwei reicht."""

    def __init__(self):
        super().__init__()
        self._grid = QtWidgets.QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._boxes = []
        self._cols = 0

    def add_box(self, box):
        self._boxes.append(box)
        self._arrange(1, force=True)
        # sonst gibt das Raster in zwei Spalten die doppelte Mindestbreite vor und die Leiste lässt sich nicht mehr unter die Schwelle ziehen
        self.setMinimumWidth(max(b.minimumSizeHint().width() for b in self._boxes))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self._boxes:
            return
        # sizeHint statt aktueller Breite, sonst springt das Layout beim Strecken hin und her
        need = 2 * max(b.sizeHint().width() for b in self._boxes) + self._grid.spacing()
        self._arrange(2 if event.size().width() >= need else 1)

    def _arrange(self, cols, force=False):
        if cols == self._cols and not force:
            return
        self._cols = cols
        for box in self._boxes:
            self._grid.removeWidget(box)
        for i, box in enumerate(self._boxes):
            self._grid.addWidget(box, i // cols, i % cols)
        self._grid.setColumnStretch(0, 1)
        self._grid.setColumnStretch(1, 1 if cols == 2 else 0)

class _Dock(QtWidgets.QDockWidget):
    """Seitenleiste, deren Seite make_page(index) baut; beim Sprachwechsel wird sie neu gebaut."""

    def __init__(self, title_key, make_page):
        super().__init__(tr(title_key))
        self.setObjectName("FDM_" + title_key)  # eindeutiger Name, damit Qt die Lage der Leiste speichern kann
        self._title_key = title_key
        self._make_page = make_page
        self.setWidget(_scroll(make_page(0)))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QtCore.QEvent.LanguageChange:
            FDMi18n.reset()
            self.setWindowTitle(tr(self._title_key))
            old = self.widget()
            index = old.widget().property("index")  # gewählten Eintrag beibehalten
            self.setWidget(_scroll(self._make_page(index or 0)))
            old.deleteLater()  # setWidget löscht das alte Widget nicht selbst
            # erst nach FreeCADs eigenem Sprachwechsel, der sonst die alten Befehlstexte wieder setzt
            QtCore.QTimer.singleShot(0, FDMGui.retranslate)


def _scroll(page):
    # Scrollbereich: sonst gibt der Inhalt die Mindesthöhe vor und die Leiste lässt sich nicht kleiner ziehen
    scroll = QtWidgets.QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(page)
    return scroll


def _selector_page(label, names, index, make_view):
    """Seite mit Auswahlliste; darunter nur die Ansicht des gewählten Eintrags.
    Ein QStackedWidget wäre immer so hoch wie der größte Eintrag."""
    page = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(page)
    layout.addWidget(QtWidgets.QLabel(label))
    box = QtWidgets.QComboBox()
    box.addItems(names)
    layout.addWidget(box)
    holder = QtWidgets.QVBoxLayout()
    layout.addLayout(holder)
    layout.addStretch()

    def show(i):
        old = holder.takeAt(0)
        if old is not None:
            old.widget().deleteLater()
        holder.addWidget(make_view(i))
        page.setProperty("index", i)

    index = min(index, len(names) - 1)
    box.setCurrentIndex(index)
    box.currentIndexChanged.connect(show)
    show(index)
    return page


def _printer_page(index):
    printers = fdm_models.load_printers()
    filaments = fdm_models.load_filaments()

    def view(i):
        FDMPlate.set_size(printers[i].dimensions.width, printers[i].dimensions.depth)
        return _nozzle_grid(printers[i], filaments)

    return _selector_page(tr("panel.printer"), [p.name for p in printers], index, view)


def _process_page(index):
    processes = fdm_models.load_processes()
    return _selector_page(tr("panel.process"), [p.name for p in processes], index,
                          lambda i: _process_view(processes[i]))


def _nozzle_grid(printer, filaments):
    # eine Box je Düse, mit dem Filament, das in ihr geladen ist
    nozzle_grid = _NozzleGrid()
    for i, nozzle in enumerate(printer.nozzles, start=1):
        box = QtWidgets.QGroupBox(tr("panel.nozzle", i=i, name=nozzle.name))
        box_layout = QtWidgets.QFormLayout(box)
        box_layout.addRow(tr("panel.diameter"), QtWidgets.QLabel(f"{nozzle.diameter} mm"))
        nozzle_filament = QtWidgets.QComboBox()
        nozzle_filament.addItems([f.name for f in filaments])
        nozzle_filament.setCurrentText(nozzle.loaded_filament)
        box_layout.addRow(tr("panel.filament"), nozzle_filament)
        # derselbe Farbknopf wie in FreeCADs Darstellungs-Dialog
        color_button = Gui.UiLoader().createWidget("Gui::ColorButton")
        color_button.setProperty("color", QtGui.QColor(nozzle.color))
        box_layout.addRow(tr("panel.color"), color_button)
        nozzle_grid.add_box(box)
    return nozzle_grid


def _process_view(process):
    """Je Abschnitt eine Box mit den Werten des Profils (nur Anzeige)."""
    view = QtWidgets.QWidget()
    view_layout = QtWidgets.QVBoxLayout(view)
    view_layout.setContentsMargins(0, 0, 0, 0)
    for section, values in process.sections():
        box = QtWidgets.QGroupBox(tr("process." + section))
        form = QtWidgets.QFormLayout(box)
        for key, value in values.items():
            # shortcut: Schlüssel werden als OrcaSlicer-Namen angezeigt, nicht übersetzt
            form.addRow(key, QtWidgets.QLabel(str(value)))
        view_layout.addWidget(box)
    return view


# Schlüssel -> (Titel-Schlüssel in lang/*.json, Seitenbauer)
PANELS = {
    "printer": ("panel.title", _printer_page),
    "process": ("panel.process_title", _process_page),
}
_docks = {}  # Schlüssel -> _Dock; einmal gebaut, danach nur ein- und ausgeblendet


def show_panel(key=None):
    """Eine Leiste (key) oder alle zeigen; auch nachdem sie mit dem X geschlossen wurde."""
    for k in [key] if key else PANELS:
        if k not in _docks:
            title_key, make_page = PANELS[k]
            _docks[k] = _Dock(title_key, make_page)
            Gui.getMainWindow().addDockWidget(QtCore.Qt.RightDockWidgetArea, _docks[k])
        _docks[k].show()
        _docks[k].raise_()


def hide_panel():
    for dock in _docks.values():
        dock.hide()
