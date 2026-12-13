"""Settings window: edit, add, copy and delete printer and filament presets.

Edits work on copies of the loaded lists; only OK writes the JSON files, Cancel or the X discards them.
"""
import copy

from PySide import QtCore, QtWidgets

import FDMPanel
import FDMPipeline
import fdm_models
from fdm_models.filament import FILAMENT_NUMBERS, FILAMENTS_JSON
from fdm_models.printer import PRINTER_JSON
from FDMi18n import tr

KINDS = ("printer", "filament")  # order of the "what to edit" choice after the empty entry
UNITS = {
    "width": "mm", "depth": "mm", "height": "mm", "diameter": "mm", "filament_diameter": "mm",
    "firstlayer_headbed_tmp": "°C", "firstlayer_nozzle_tmp": "°C",
    "shrinking_x": "%", "shrinking_y": "%", "max_volumetric_flow": "mm³/s",
}


class SettingsDialog(QtWidgets.QDialog):
    def __init__(self, parent=None, printer_path=PRINTER_JSON, filament_path=FILAMENTS_JSON):
        super().__init__(parent)
        self.setWindowTitle(tr("settings.title"))
        self.resize(720, 520)
        self.paths = {"printer": printer_path, "filament": filament_path}
        self.items = {"printer": fdm_models.load_printers(printer_path),
                      "filament": fdm_models.load_filaments(filament_path)}
        self.page = None  # the edit page shown below the choice, None while nothing is chosen

        layout = QtWidgets.QVBoxLayout(self)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(tr("settings.choose")))
        self.kind = QtWidgets.QComboBox()
        self.kind.addItems([tr("settings.none")] + [tr("settings." + k) for k in KINDS])
        row.addWidget(self.kind, 1)
        layout.addLayout(row)
        self.holder = QtWidgets.QVBoxLayout()
        layout.addLayout(self.holder, 1)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.kind.currentIndexChanged.connect(self._choose)
        self._choose(0)

    def _choose(self, i):
        old = self.holder.takeAt(0)
        if old is not None:
            old.widget().deleteLater()
        self.page = _EditPage(self, KINDS[i - 1]) if i else None
        hint = QtWidgets.QLabel(tr("settings.hint"))
        hint.setAlignment(QtCore.Qt.AlignCenter)
        self.holder.addWidget(self.page or hint)

    def save(self):
        fdm_models.save_printers(self.items["printer"], self.paths["printer"])
        fdm_models.save_filaments(self.items["filament"], self.paths["filament"])
        dock = FDMPanel._docks.get("printer")
        if dock is not None:
            dock.reload()  # new names, sizes, nozzles
        FDMPipeline.invalidate()  # plate size or filament may have changed
        self.accept()


class _EditPage(QtWidgets.QWidget):
    """Preset list with New / Copy / Delete on the left, the fields of the chosen preset on the right."""

    def __init__(self, dialog, kind):
        super().__init__()
        self.dialog, self.kind = dialog, kind
        self.items = dialog.items[kind]
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        left = QtWidgets.QVBoxLayout()
        self.list = QtWidgets.QListWidget()
        self.list.addItems([item.name for item in self.items])
        left.addWidget(self.list)
        buttons = QtWidgets.QHBoxLayout()
        self.new_button = QtWidgets.QPushButton(tr("settings.new"))
        self.copy_button = QtWidgets.QPushButton(tr("settings.copy"))
        self.delete_button = QtWidgets.QPushButton(tr("settings.delete"))
        for button in (self.new_button, self.copy_button, self.delete_button):
            buttons.addWidget(button)
        left.addLayout(buttons)
        layout.addLayout(left, 1)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll, 2)

        self.new_button.clicked.connect(self.new)
        self.copy_button.clicked.connect(self.copy)
        self.delete_button.clicked.connect(self.delete)
        self.list.currentRowChanged.connect(self._show)
        self.list.setCurrentRow(0)

    def _add(self, item):
        self.items.append(item)
        self.list.addItem(item.name)
        self.list.setCurrentRow(len(self.items) - 1)

    def new(self):
        cls = fdm_models.Printer if self.kind == "printer" else fdm_models.Filament
        self._add(cls(name=tr("settings.new_name")))

    def copy(self):
        item = copy.deepcopy(self.items[self.list.currentRow()])
        item.name = tr("settings.copy_name", name=item.name)
        self._add(item)

    def delete(self):
        if len(self.items) <= 1:  # the panels need at least one preset
            return
        row = self.list.currentRow()
        del self.items[row]
        self.list.takeItem(row)
        self._show(self.list.currentRow())  # the row number may stay the same, then no signal comes

    def _show(self, row):
        self.delete_button.setEnabled(len(self.items) > 1)
        if row < 0:
            return
        item = self.items[row]

        def renamed():
            self.list.item(row).setText(item.name)
        self.scroll.setWidget(_printer_form(item, renamed, self.dialog.items["filament"])
                              if self.kind == "printer" else _filament_form(item, renamed))


def _filament_form(filament, save):
    positive = [k for k in FILAMENT_NUMBERS if k != "price"]  # same rule as Filament.from_dict
    return FDMPanel._fields_form(filament, save, positive, units=UNITS)


def _printer_form(printer, save, filaments):
    page = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(page)
    filament_names = [""] + [f.name for f in filaments]
    options = {"origin": ["center", "corner"], "default_nozzle": [n.name for n in printer.nozzles],
               "default_filament": filament_names}
    layout.addWidget(FDMPanel._fields_form(printer, save, options=options, units=UNITS))

    dimensions = QtWidgets.QGroupBox(tr("settings.dimensions"))
    QtWidgets.QVBoxLayout(dimensions).addWidget(
        FDMPanel._fields_form(printer.dimensions, save, ("width", "depth", "height"), units=UNITS))
    layout.addWidget(dimensions)

    nozzles = QtWidgets.QVBoxLayout()
    layout.addLayout(nozzles)
    add = QtWidgets.QPushButton(tr("settings.add_nozzle"))
    layout.addWidget(add)
    layout.addStretch()

    def build():
        while nozzles.count():
            nozzles.takeAt(0).widget().deleteLater()
        for i, nozzle in enumerate(printer.nozzles, start=1):
            box = QtWidgets.QGroupBox(tr("panel.nozzle", i=i, name=nozzle.name))
            box_layout = QtWidgets.QVBoxLayout(box)
            # shortcut: color is edited as "#RRGGBB" text; add a color button if typing it gets tedious
            box_layout.addWidget(FDMPanel._fields_form(nozzle, save, ("diameter",),
                                                       {"loaded_filament": filament_names}, UNITS))
            remove = QtWidgets.QPushButton(tr("settings.remove_nozzle"))
            remove.setEnabled(len(printer.nozzles) > 1)  # a printer needs a nozzle
            remove.clicked.connect(lambda _=False, n=nozzle: (printer.nozzles.remove(n), build()))
            box_layout.addWidget(remove)
            nozzles.addWidget(box)

    add.clicked.connect(lambda: (printer.nozzles.append(fdm_models.Nozzle()), build()))
    build()
    return page


_dialog = None


def show_settings():
    """Open the settings window, or bring it to the front when it is open already."""
    global _dialog
    import FreeCADGui as Gui
    if _dialog is not None and _dialog.isVisible():
        _dialog.raise_()
        _dialog.activateWindow()
        return
    if _dialog is not None:
        _dialog.deleteLater()
    _dialog = SettingsDialog(Gui.getMainWindow())  # files read anew: a closed window's edits are gone
    _dialog.show()
