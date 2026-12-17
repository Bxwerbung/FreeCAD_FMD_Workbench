import dataclasses

import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

import FDMPipeline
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

    def reload(self):
        """Seite neu bauen, z. B. nach Sprachwechsel oder geänderten Presets."""
        old = self.widget()
        index = old.widget().property("index")  # gewählten Eintrag beibehalten
        self.setWidget(_scroll(self._make_page(index or 0)))
        old.deleteLater()  # setWidget löscht das alte Widget nicht selbst

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QtCore.QEvent.LanguageChange:
            FDMi18n.reset()
            self.setWindowTitle(tr(self._title_key))
            self.reload()
            # erst nach FreeCADs eigenem Sprachwechsel, der sonst die alten Befehlstexte wieder setzt
            import FDMGui  # here, not at the top: FDMGui registers commands, which fails without a GUI (tests)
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
        FDMPipeline.invalidate()  # another printer: sliced results no longer fit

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
        def save():
            fdm_models.save_printers(printers)
            FDMPipeline.notify()  # the models show the nozzle colors
        return _nozzle_grid(printers[i], filaments, save)

    return _selector_page(tr("panel.printer"), [p.name for p in printers], index, view)


def _process_page(index):
    """Oben die Kategorien als Reiter, darunter Profil-Auswahl und nur die Felder der gewählten Kategorie."""
    processes = fdm_models.load_processes()
    sections = [name for name, _ in processes[0].sections()]

    page = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(page)
    tabs = QtWidgets.QTabBar()
    tabs.setExpanding(False)
    tabs.setUsesScrollButtons(True)  # schmale Leiste: Pfeile statt abgeschnittener Reiter
    for name in sections:
        tabs.addTab(tr("process." + name))
    layout.addWidget(tabs)

    layout.addWidget(QtWidgets.QLabel(tr("panel.process")))
    box = QtWidgets.QComboBox()
    box.addItems([p.name for p in processes])
    layout.addWidget(box)
    holder = QtWidgets.QVBoxLayout()
    layout.addLayout(holder)
    layout.addStretch()

    def show(*_):
        old = holder.takeAt(0)
        if old is not None:
            old.widget().deleteLater()
        i = box.currentIndex()
        holder.addWidget(_section_form(processes[i], sections[tabs.currentIndex()],
                                       lambda: fdm_models.save_processes(processes)))
        page.setProperty("index", i)
        # no invalidate: FDMPipeline.run compares the settings and redoes only the stages a change affects

    box.setCurrentIndex(min(index, len(processes) - 1))
    box.currentIndexChanged.connect(show)
    tabs.currentChanged.connect(show)
    show()
    return page


def _wheel_only_when_focused(cls):
    """cls that ignores the mouse wheel until clicked: scrolling the panel over a field used to change
    its value (a 0.20 mm layer height became 0 in one wheel step) and saved it at once."""
    class Editor(cls):
        def __init__(self):
            super().__init__()
            self.setFocusPolicy(QtCore.Qt.StrongFocus)  # the wheel alone does not give focus

        def wheelEvent(self, event):
            if self.hasFocus():
                super().wheelEvent(event)
            else:
                event.ignore()  # goes on to the scroll area, which scrolls
    return Editor


_SpinBox = _wheel_only_when_focused(QtWidgets.QSpinBox)
_DoubleSpinBox = _wheel_only_when_focused(QtWidgets.QDoubleSpinBox)
_ComboBox = _wheel_only_when_focused(QtWidgets.QComboBox)


def _section_form(process, section, save):
    """Eingabefelder einer Kategorie; jede Änderung geht ins Profil und wird sofort mit save() gespeichert."""
    obj = getattr(process, section)
    return _fields_form(obj, save, type(obj).POSITIVE, fdm_models.OPTIONS)


def _fields_form(obj, save, positive=(), options=None, units=None):
    """Eingabefelder für die einfachen Felder (bool, int, float, str) der Dataclass obj; jede Änderung
    geht in obj und ruft save(). positive: Zahlen, die > 0 sein müssen; options / units: Schlüssel -> Auswahlliste / Einheit."""
    form_widget = QtWidgets.QWidget()
    form = QtWidgets.QFormLayout(form_widget)
    form.setContentsMargins(0, 0, 0, 0)
    for f in dataclasses.fields(obj):
        key, value = f.name, getattr(obj, f.name)
        unit = (fdm_models.UNITS if units is None else units).get(key, "")
        def store(v, k=key):
            setattr(obj, k, v)
            save()
        if isinstance(value, bool):  # vor int prüfen: bool ist in Python auch ein int
            editor = QtWidgets.QCheckBox()
            editor.setChecked(value)
            editor.toggled.connect(store)
        elif isinstance(value, int):
            editor = _SpinBox()
            editor.setRange(0, 10000)
            editor.setValue(value)
            editor.valueChanged.connect(store)
        elif isinstance(value, float):
            editor = _DoubleSpinBox()
            fine = unit in ("mm", "")  # lengths and plain numbers (density 1.24) need two decimals
            editor.setDecimals(2 if fine else 1)
            step = 0.01 if fine else 1.0
            editor.setSingleStep(step)
            editor.setRange(step if key in positive else 0, 100000)
            editor.setValue(value)
            editor.valueChanged.connect(store)
        elif isinstance(value, str) and key in (options or {}):
            editor = _ComboBox()
            editor.setEditable(True)  # auch Werte außerhalb der Liste erlaubt
            editor.addItems(options[key])
            editor.setCurrentText(value)
            editor.currentTextChanged.connect(store)
        elif isinstance(value, str) and f.metadata.get("multiline"):
            editor = QtWidgets.QPlainTextEdit(value)
            editor.setMinimumHeight(120)
            editor.textChanged.connect(lambda e=editor, k=key: store(e.toPlainText(), k))
        elif isinstance(value, str):
            editor = QtWidgets.QLineEdit(value)
            editor.textChanged.connect(store)
        else:
            continue  # Listen und verschachtelte Objekte baut der Aufrufer selbst
        if unit:
            editor.setSuffix(" " + unit)
        # shortcut: Schlüssel werden als OrcaSlicer-Namen angezeigt, nicht übersetzt
        form.addRow(key, editor)
    return form_widget


def _nozzle_grid(printer, filaments, save):
    """Eine Box je Düse mit geladenem Filament und Farbe; jede Änderung geht in die Düse und ruft save()."""
    nozzle_grid = _NozzleGrid()
    for i, nozzle in enumerate(printer.nozzles, start=1):
        box = QtWidgets.QGroupBox(tr("panel.nozzle", i=i, name=nozzle.name))
        box_layout = QtWidgets.QFormLayout(box)
        box_layout.addRow(tr("panel.diameter"), QtWidgets.QLabel(f"{nozzle.diameter} mm"))
        nozzle_filament = _ComboBox()
        nozzle_filament.addItems([f.name for f in filaments])
        nozzle_filament.setCurrentText(nozzle.loaded_filament)
        def store_filament(name, n=nozzle):
            n.loaded_filament = name
            save()
        nozzle_filament.currentTextChanged.connect(store_filament)
        box_layout.addRow(tr("panel.filament"), nozzle_filament)
        # derselbe Farbknopf wie in FreeCADs Darstellungs-Dialog
        color_button = Gui.UiLoader().createWidget("Gui::ColorButton")
        color_button.setProperty("color", QtGui.QColor(nozzle.color))
        def store_color(n=nozzle, button=color_button):
            n.color = button.property("color").name().upper()
            save()
        color_button.changed.connect(lambda store=store_color: store())
        box_layout.addRow(tr("panel.color"), color_button)
        nozzle_grid.add_box(box)
    return nozzle_grid


# Schlüssel -> (Titel-Schlüssel in lang/*.json, Seitenbauer)
PANELS = {
    "printer": ("panel.title", _printer_page),
    "process": ("panel.process_title", _process_page),
}
_docks = {}  # Schlüssel -> _Dock; einmal gebaut, danach nur ein- und ausgeblendet


def add_dock(dock):
    """Put a new FDM dock into the main window as a tab beside FreeCAD's task panel (one container
    instead of a window each); on the right when there is no docked task panel."""
    mw = Gui.getMainWindow()
    mw.addDockWidget(QtCore.Qt.RightDockWidgetArea, dock)
    # "Tasks" in FreeCAD 1.1 (checked in the GUI), "Std_TaskView" in newer sources
    tasks = mw.findChild(QtWidgets.QDockWidget, "Tasks") or mw.findChild(QtWidgets.QDockWidget, "Std_TaskView")
    if tasks is not None and not tasks.isFloating():
        mw.tabifyDockWidget(tasks, dock)


def show_panel(key=None):
    """Eine Leiste (key) oder alle zeigen; auch nachdem sie mit dem X geschlossen wurde."""
    for k in [key] if key else PANELS:
        if k not in _docks:
            title_key, make_page = PANELS[k]
            _docks[k] = _Dock(title_key, make_page)
            add_dock(_docks[k])
        _docks[k].show()
        _docks[k].raise_()


def selected_index(key):
    """Index of the entry chosen in panel key ("printer", "process"); 0 while the panel was never built."""
    dock = _docks.get(key)
    return (dock.widget().widget().property("index") or 0) if dock else 0


def hide_panel():
    for dock in _docks.values():
        dock.hide()
