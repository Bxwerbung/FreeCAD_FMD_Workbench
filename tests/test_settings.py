# Start: "C:\MyPrograms\FreeCAD 26.3\bin\FreeCADCmd.exe" tests\test_settings.py
# Settings window on copies of the real JSON files; the real files are only read.
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide import QtWidgets

import fdm_models
import FDMSettings
from fdm_models.filament import FILAMENTS_JSON
from fdm_models.printer import PRINTER_JSON

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

with tempfile.TemporaryDirectory() as d:
    printer_path = shutil.copy(PRINTER_JSON, os.path.join(d, "printer.json"))
    filament_path = shutil.copy(FILAMENTS_JSON, os.path.join(d, "filaments.json"))
    before = fdm_models.load_printers(printer_path)

    def dialog():
        return FDMSettings.SettingsDialog(printer_path=printer_path, filament_path=filament_path)

    # nothing is chosen when the window opens; choosing "printer" shows its edit page
    w = dialog()
    assert w.kind.currentIndex() == 0 and w.page is None
    w.kind.setCurrentIndex(1)
    assert w.page is not None and w.page.list.count() == len(before)

    # copy the first printer, change its width in the form, OK -> one more printer with the new width
    w.page.copy()
    assert w.page.list.currentRow() == len(before)
    spins = [s for s in w.page.scroll.widget().findChildren(QtWidgets.QDoubleSpinBox)
             if s.value() == before[0].dimensions.width]
    spins[0].setValue(300.0)
    w.save()
    after = fdm_models.load_printers(printer_path)
    assert len(after) == len(before) + 1 and after[-1].dimensions.width == 300.0, after[-1]
    assert after[:-1] == before

    # start G-code is a multi-line text field; the text is saved as typed
    w = dialog()
    w.kind.setCurrentIndex(1)
    w.page.scroll.widget().findChildren(QtWidgets.QPlainTextEdit)[0].setPlainText("G28\nG1 Z5")
    w.save()
    assert fdm_models.load_printers(printer_path)[0].start_gcode == "G28\nG1 Z5"

    # Cancel keeps the file as it is
    with open(printer_path, encoding="utf-8") as f:
        saved = f.read()
    w = dialog()
    w.kind.setCurrentIndex(1)
    w.page.new()
    w.reject()
    with open(printer_path, encoding="utf-8") as f:
        assert f.read() == saved

    # filaments: delete down to one, the last one stays
    w = dialog()
    w.kind.setCurrentIndex(2)
    w.page.new()
    for _ in range(w.page.list.count() + 2):  # two more than there are: the last one must stay
        w.page.delete()
    assert w.page.list.count() == 1 and not w.page.delete_button.isEnabled()
    w.save()
    assert len(fdm_models.load_filaments(filament_path)) == 1

print("test_settings: ok")
