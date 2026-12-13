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

print("test_docks: ok")
