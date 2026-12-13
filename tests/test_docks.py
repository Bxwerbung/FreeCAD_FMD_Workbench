# Start: "C:\MyPrograms\FreeCAD 26.3\bin\FreeCADCmd.exe" tests\test_docks.py
# FDM docks open as tabs beside FreeCAD's task panel instead of each in its own place.
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide import QtCore, QtWidgets

import FDMPanel

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
gui = FDMPanel.Gui
mw = QtWidgets.QMainWindow()
FDMPanel.Gui = SimpleNamespace(getMainWindow=lambda: mw)
try:
    tasks = QtWidgets.QDockWidget("Tasks")
    tasks.setObjectName("Tasks")  # FreeCAD 1.1's name for the task panel dock
    mw.addDockWidget(QtCore.Qt.RightDockWidgetArea, tasks)
    first, second = QtWidgets.QDockWidget("A"), QtWidgets.QDockWidget("B")
    FDMPanel.add_dock(first)
    FDMPanel.add_dock(second)
    assert set(mw.tabifiedDockWidgets(tasks)) == {first, second}, mw.tabifiedDockWidgets(tasks)

    tasks.setFloating(True)  # a floating task panel is no container: the dock goes to the right side
    third = QtWidgets.QDockWidget("C")
    FDMPanel.add_dock(third)
    assert third not in mw.tabifiedDockWidgets(tasks) and mw.dockWidgetArea(third) == QtCore.Qt.RightDockWidgetArea

    alone = QtWidgets.QMainWindow()  # no task panel at all
    FDMPanel.Gui = SimpleNamespace(getMainWindow=lambda: alone)
    fourth = QtWidgets.QDockWidget("D")
    FDMPanel.add_dock(fourth)
    assert alone.dockWidgetArea(fourth) == QtCore.Qt.RightDockWidgetArea
finally:
    FDMPanel.Gui = gui

# process fields: no 0 layer height, 0.01 mm steps, and the wheel changes a field only after a click
import fdm_models
from PySide import QtGui
process = fdm_models.Process()
saved = []
form = FDMPanel._section_form(process, "quality", lambda: saved.append(1))
first = next(e for e in form.findChildren(QtWidgets.QDoubleSpinBox) if abs(e.value() - 0.2) < 1e-9)
assert first.minimum() > 0 and abs(first.singleStep() - 0.01) < 1e-9, (first.minimum(), first.singleStep())
first.setValue(0)
assert process.quality.layer_height > 0 and process.quality.initial_layer_print_height > 0


def wheel(widget):
    pos = QtCore.QPointF(5, 5)
    event = QtGui.QWheelEvent(pos, widget.mapToGlobal(pos), QtCore.QPoint(0, 0), QtCore.QPoint(0, -120),
                              QtCore.Qt.NoButton, QtCore.Qt.NoModifier, QtCore.Qt.NoScrollPhase, False)
    QtWidgets.QApplication.sendEvent(widget, event)


plain = QtWidgets.QDoubleSpinBox()  # premise: a plain spin box does change on the wheel without focus
plain.setValue(5)
wheel(plain)
assert plain.value() != 5, plain.value()

box = next(e for e in form.findChildren(QtWidgets.QDoubleSpinBox) if e.value() > first.minimum())
before = box.value()
wheel(box)
assert box.value() == before, (before, box.value())  # not focused: the panel scrolls instead
assert box.focusPolicy() == QtCore.Qt.StrongFocus

print("test_docks: ok")
