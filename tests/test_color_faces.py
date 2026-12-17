# Start (needs the GUI): "C:\Program Files\FreeCAD 26.3\bin\freecad.exe" tests\test_color_faces.py
# Plan H: the switch "Color face": real clicks in the 3D view, menu, colors shown on the model.
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD
import FreeCADGui as Gui
import Mesh
import Part
from PySide import QtCore, QtGui, QtWidgets

App = FreeCAD  # FreeCAD's own commands use this name
prefs = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/FDM")
old_view = prefs.GetString("View", "")
prefs.SetString("View", "model")
doc = FreeCAD.newDocument("ColorFaces")
V = FreeCAD.Vector


def settle():
    for _ in range(8):
        Gui.updateGui()
        QtWidgets.QApplication.processEvents()


def click(point, entry):
    """Click the model at a 3D point, choose the menu entry with that index (None: no menu may open)."""
    view = Gui.ActiveDocument.ActiveView
    seen = []

    def choose():
        menu = QtWidgets.QApplication.activePopupWidget()
        if menu is not None:
            seen.append([a.text() for a in menu.actions()])
            menu.actions()[entry or 0].trigger()
            menu.close()

    QtCore.QTimer.singleShot(400, choose)
    widget = view.graphicsView().viewport()
    x, y = view.getPointOnViewport(point)
    ratio = widget.devicePixelRatioF()
    pos = QtCore.QPointF(x / ratio, widget.height() - 1 - y / ratio)
    for kind, buttons in ((QtCore.QEvent.MouseMove, QtCore.Qt.NoButton), (QtCore.QEvent.MouseButtonPress, QtCore.Qt.LeftButton),
                          (QtCore.QEvent.MouseButtonRelease, QtCore.Qt.NoButton)):
        button = QtCore.Qt.NoButton if kind == QtCore.QEvent.MouseMove else QtCore.Qt.LeftButton
        event = QtGui.QMouseEvent(kind, pos, QtCore.QPointF(widget.mapToGlobal(pos.toPoint())), button, buttons, QtCore.Qt.NoModifier)
        QtWidgets.QApplication.sendEvent(widget, event)
        settle()
    end = QtCore.QElapsedTimer()
    end.start()
    while end.elapsed() < 700:
        settle()
    assert bool(seen) == (entry is not None), (point, seen)
    return seen


try:
    cube = doc.addObject("Part::Feature", "Cube")
    cube.Shape = Part.makeBox(20, 20, 20)
    group = doc.addObject("App::Part", "Group")
    for x in (0, 20):
        child = doc.addObject("Part::Box", "Child")
        child.Length = child.Width = child.Height = 10
        child.Placement.Base.x = x
        group.addObject(child)
    mesh = doc.addObject("Mesh::Feature", "Net")
    mesh.Mesh = Mesh.createBox(10, 10, 10)
    solid = doc.addObject("PartDesign::Body", "Solid")
    block = solid.newObject("PartDesign::AdditiveBox", "Block")
    block.Length = block.Width = block.Height = 10
    doc.recompute()
    Gui.activateWorkbench("FDM")
    settle()
    import FDMGui
    import FDMJob
    import FDMPlate
    import FDMSelection
    Gui.runCommand("FDM_NewJob")
    plate = FDMGui._plate()
    link, parts, net, body = [FDMJob.add_model(plate, o) for o in (cube, group, mesh, solid)]
    link.Placement = FreeCAD.Placement(V(-40, 0, 0), FreeCAD.Rotation(30, 0, 0))
    parts.Placement.Base = V(10, 0, 0)
    net.Placement.Base = V(50, 0, 0)
    body.Placement.Base = V(0, 30, 0)
    FDMJob.hide_sources()
    doc.recompute()
    settle()
    view = Gui.ActiveDocument.ActiveView
    view.viewTop()
    Gui.SendMsgToActiveView("ViewFit")
    settle()
    colors = [n.color for n in FDMGui._printer().nozzles]
    if len(colors) < 2:  # the chosen printer has one nozzle: use the first one with several
        import fdm_models
        several = next(p for p in fdm_models.load_printers() if len(p.nozzles) > 1)
        FDMGui._printer = lambda: several
        colors = [n.color for n in several.nozzles]

    top = link.Placement.multVec(V(10, 10, 20))
    command = Gui.Command.get("FDM_ColorFace")
    assert command.isActive()
    Gui.runCommand("FDM_ColorFace", 1)
    settle()
    assert FDMSelection.on_pick is not None and all(a.isChecked() for a in command.getAction())
    texts = click(top, 2)  # entry 0: like the model, 1: nozzle 1, 2: nozzle 2
    assert len(texts[0]) == len(colors) + 1, texts
    [saved] = FDMJob.face_nozzles(link)
    assert (saved["face"], saved["nozzle"]) == ("Face6", 2) and abs(saved["point"][2] - 20) < 1e-6, saved
    assert (V(*saved["point"]) - V(10, 10, 20)).Length < 1, saved
    assert not Gui.Selection.getSelection()  # the next click on the same face counts again

    def shown(o):
        return {f: tuple(round(c, 2) for c in v) for f, v in o.ViewObject.getElementColors().items()}

    blue = tuple(round(c, 2) for c in FDMPlate._rgb(colors[1]))
    assert shown(link) == {"Face6": (*blue, 1.0)}, shown(link)
    # a face of the second child of an App::Part
    tip = max((f for f in Part.getShape(parts).Faces if f.CenterOfMass.z > 9.9), key=lambda f: f.CenterOfMass.x).CenterOfMass
    click(tip, 2)
    [inner] = FDMJob.face_nozzles(parts)
    assert (FDMJob.face_shape(parts, inner["face"]).CenterOfMass - tip).Length < 1e-4, inner
    assert shown(parts) == {inner["face"]: (*blue, 1.0)}, shown(parts)
    click(body.Placement.multVec(V(5, 5, 10)), 2)  # a PartDesign body: the number counts in its final shape
    assert [f["face"] for f in FDMJob.face_nozzles(body)] == ["Face6"], FDMJob.face_nozzles(body)
    FDMJob.set_face_nozzle(body, "Face6", None)
    click(V(50, 0, 10), None)  # a mesh has no faces: only a message
    # see-through like the model in the cut view, back again after it
    FDMPlate.show_view("cut")
    assert abs(shown(link)["Face6"][3] - 0.3) < 0.02, shown(link)
    FDMPlate.show_view("model")
    assert shown(link)["Face6"][3] == 1.0
    # moved, saved and opened again: still the same face
    link.Placement.Base.y += 5
    settle()
    path = os.path.join(tempfile.mkdtemp(), "faces.FCStd")
    doc.saveAs(path)
    FreeCAD.closeDocument(doc.Name)
    doc = FreeCAD.openDocument(path)
    settle()
    link = doc.getObject("FDM_ModelLink")
    assert FDMJob.face_nozzles(link) == [saved] and shown(link) == {"Face6": (*blue, 1.0)}, shown(link)
    # the original gets a hole: FreeCAD numbers the faces anew, the color follows
    source = link.LinkedObject
    source.Shape = Part.makeBox(20, 20, 20).cut(Part.makeCylinder(2, 20, V(4, 4, 0)))
    doc.recompute()
    settle()
    [kept] = FDMJob.face_nozzles(link)
    assert abs((link.Placement.inverse().multVec(FDMJob.face_shape(link, kept["face"]).CenterOfMass)).z - 20) < 1e-6, kept
    assert kept["face"] != "Face6" and set(shown(link)) == {kept["face"]}, (kept, shown(link))
    source.Shape = Part.makeCone(10, 0, 20, V(10, 10, 0))  # no such face: no color
    doc.recompute()
    settle()
    assert "lost" in FDMJob.face_nozzles(link)[0] and shown(link) == {}, shown(link)
    source.Shape = Part.makeBox(20, 20, 20)
    doc.recompute()
    settle()
    assert shown(link) == {"Face6": (*blue, 1.0)}, shown(link)
    # back to the color of the model
    view = Gui.ActiveDocument.ActiveView
    view.viewTop()
    Gui.SendMsgToActiveView("ViewFit")
    settle()
    assert FDMSelection.on_pick is not None
    click(link.Placement.multVec(V(10, 10, 20)), 0)
    assert FDMJob.face_nozzles(link) == [] and shown(link) == {}, shown(link)
    # Esc ends picking: a click selects the whole model again
    QtWidgets.QApplication.sendEvent(Gui.getMainWindow(), QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_Escape, QtCore.Qt.NoModifier))
    settle()
    assert FDMSelection.on_pick is None and not any(a.isChecked() for a in command.getAction())
    click(link.Placement.multVec(V(10, 10, 20)), None)
    assert FDMGui.selected_models() == [link]
    # another view and leaving the workbench end it too; the faces lose their color with the workbench
    FDMJob.set_face_nozzle(link, "Face6", 2)
    settle()
    FDMGui.pick_faces(True)
    FDMGui.set_view("cut")
    assert FDMSelection.on_pick is None and not command.isActive()
    FDMGui.set_view("model")
    FDMGui.pick_faces(True)
    Gui.activateWorkbench("PartWorkbench")
    settle()
    assert FDMSelection.on_pick is None and shown(link) == {}, shown(link)
finally:
    prefs.SetString("View", old_view or "model")
    FreeCAD.closeDocument(doc.Name)

print("test_color_faces: ok")
