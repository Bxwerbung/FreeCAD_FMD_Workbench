"""Sliced view: click a path, see the clicked part (line or arc, FDMGcode.path_parts) and change the path in a
side panel. Changes are stored as path edits of the plate (FDMJob.set_path_edits) and applied in the G-code.
A click is resolved by geometry (layer by height, then nearest path and part), not by one node per path:
thousands of nodes per layer would slow the view down."""
import FreeCAD
import FreeCADGui as Gui
import Part
from pivy import coin
from PySide import QtCore, QtWidgets

import FDMGcode
import FDMJob
import FDMPlate
from FDMi18n import tr

MARK_COLOR = (1.0, 1.0, 1.0)
KINDS = [k for k in FDMPlate.KIND_COLORS if k != "travel"]

_plate = None
_view = None
_callback = None
_marks = None     # SoSeparator with the highlight of the clicked part
_dock = None


def pick(layers, visible, point):
    """(layer index, kind, index, wire, part) of the path nearest to point (x, y, z) among the visible layers
    (indices), or None. part is an entry of FDMGcode.path_parts."""
    if not visible:
        return None
    i = min(visible, key=lambda n: abs(_path_z(layers[n]) - point[2]))
    vertex = Part.Vertex(FreeCAD.Vector(*point))
    best = None
    for kind, wires in FDMGcode.layer_kinds(layers[i]).items():
        for n, wire in enumerate(wires):
            d = wire.distToShape(vertex)[0]
            if best is None or d < best[0]:
                best = (d, kind, n, wire)
    if best is None:
        return None
    _, kind, n, wire = best
    part = min(FDMGcode.path_parts(wire), key=lambda p: min(e.distToShape(vertex)[0] for e in p[3]))
    return i, kind, n, wire, part


def _path_z(layer):
    """Height the paths of a layer lie at (the sliced view draws its tubes around them)."""
    return layer.wires[0].BoundBox.ZMin if layer.wires else layer.z


def _sphere(p, radius):
    sep = coin.SoSeparator()
    move = coin.SoTranslation()
    move.translation.setValue(p.x, p.y, p.z)
    ball = coin.SoSphere()
    ball.radius = radius
    sep.addChild(move)
    sep.addChild(ball)
    return sep


def _mark(part, width, height):
    """Highlight one path part: a line only by its two end points, an arc as a bright tube plus its ends."""
    global _marks
    _unmark()
    kind, start, end, edges = part
    _marks = coin.SoSeparator()
    material = coin.SoMaterial()
    material.diffuseColor.setValue(*MARK_COLOR)
    material.emissiveColor.setValue(0.5, 0.5, 0.5)
    _marks.addChild(material)
    for p in (start, end):
        _marks.addChild(_sphere(p, width * 0.8))
    if kind == "arc":
        points = [(p.x, p.y, p.z) for e in edges for p in e.discretize(Deflection=0.01)]
        _marks.addChild(FDMPlate._mesh_node([FDMPlate.tube_mesh(points, width * 1.3, height * 1.3)], MARK_COLOR))
    _view.getSceneGraph().addChild(_marks)


def _unmark():
    global _marks
    if _marks is not None:
        try:
            _view.getSceneGraph().removeChild(_marks)
        except Exception:
            pass
        _marks = None


def _clicked(cb):
    event = cb.getEvent()
    if event.getButton() != coin.SoMouseButtonEvent.BUTTON1 or event.getState() != coin.SoButtonEvent.DOWN:
        return
    picked = cb.getPickedPoint()
    if picked is None or FDMPlate._switch is None or not picked.getPath().containsNode(FDMPlate._switch):
        return
    layers = FDMPlate._view_layers[1]
    visible = [n for n, s in enumerate(FDMPlate._layer_switches) if s.whichChild.getValue() == 0]
    hit = pick(layers, visible, tuple(picked.getPoint()))
    if hit is None:
        return
    _mark(hit[4], FDMPlate._view_layers[2], layers[hit[0]].height)
    _show_panel(hit, tuple(picked.getPoint()))
    cb.setHandled()


def _form(hit, point):
    import FDMGui
    i, kind, n, wire, part = hit
    process = FDMGui._slice_settings()[1]
    others = [e for e in FDMJob.path_edits(_plate) if (e["layer"], e["from"], e["index"]) != (i, kind, n)]
    old = next((e for e in FDMJob.path_edits(_plate) if (e["layer"], e["from"], e["index"]) == (i, kind, n)), {})
    page = QtWidgets.QWidget()
    form = QtWidgets.QFormLayout(page)
    part_kind, start, end, edges = part
    form.addRow(tr("region.layer"), QtWidgets.QLabel(str(i + 1)))
    form.addRow(tr("path.length"), QtWidgets.QLabel(f"{wire.Length:.1f} mm"))
    form.addRow(tr("path.part"), QtWidgets.QLabel(f"{tr('path.' + part_kind)}, {sum(e.Length for e in edges):.2f} mm"))
    if part_kind == "arc":
        c = edges[0].Curve
        form.addRow(tr("path.radius"), QtWidgets.QLabel(f"{c.Radius:.2f} mm"))
        form.addRow(tr("path.center"), QtWidgets.QLabel(f"X {c.Center.x:.2f}  Y {c.Center.y:.2f}"))
    kinds = QtWidgets.QComboBox()
    kinds.addItems([tr("kind." + k) for k in KINDS])
    kinds.setCurrentIndex(KINDS.index(old.get("kind", kind)) if old.get("kind", kind) in KINDS else 0)
    speed = QtWidgets.QDoubleSpinBox()
    speed.setRange(1, 1000)
    speed.setSuffix(" mm/s")
    speed.setValue(old.get("speed") or FDMGcode._speed(kind, process.speed, i == 0))
    flow = QtWidgets.QDoubleSpinBox()
    flow.setRange(0, 5)
    flow.setSingleStep(0.05)
    flow.setValue(old.get("flow", FDMGcode.FLOW.get(kind, 1.0)))
    form.addRow(tr("region.kind"), kinds)
    form.addRow(tr("path.speed"), speed)
    form.addRow(tr("path.flow"), flow)
    name = {"layer": i, "from": kind, "index": n, "point": [point[0], point[1]]}

    def store(edit):
        FDMJob.set_path_edits(_plate, others + ([edit] if edit else []))
        Gui.getMainWindow().statusBar().showMessage("FDM: " + tr("msg.path_saved"))

    def apply():
        edit = dict(name, kind=KINDS[kinds.currentIndex()], speed=speed.value(), flow=flow.value())
        if "seam" in old:
            edit["seam"] = old["seam"]
        store(edit)

    actions = [("region.apply", apply), ("path.delete", lambda: store(dict(name, delete=True))),
               ("region.reset", lambda: store(None))]
    if wire.isClosed():
        actions.insert(1, ("path.seam", lambda: store(dict(old, **name, seam=[point[0], point[1]]))))
    for key, action in actions:
        button = QtWidgets.QPushButton(tr(key))
        button.clicked.connect(action)
        form.addRow(button)
    return page


def _show_panel(hit, point):
    global _dock
    if _dock is None:
        _dock = QtWidgets.QDockWidget(tr("panel.path"))
        _dock.setObjectName("FDM_panel.path")
        Gui.getMainWindow().addDockWidget(QtCore.Qt.RightDockWidgetArea, _dock)
    old = _dock.widget()
    _dock.setWidget(_form(hit, point))
    if old is not None:
        old.deleteLater()
    _dock.show()
    _dock.raise_()


def show(plate):
    """Make the paths of the shown sliced view clickable for plate."""
    global _plate, _view, _callback
    hide()
    if Gui.ActiveDocument is None or FDMPlate._view_layers is None:
        return
    _plate = plate
    _view = Gui.ActiveDocument.ActiveView
    _callback = _view.addEventCallbackPivy(coin.SoMouseButtonEvent.getClassTypeId(), _clicked)


def hide():
    global _plate, _view, _callback
    _unmark()
    if _callback is not None:
        try:
            _view.removeEventCallbackPivy(coin.SoMouseButtonEvent.getClassTypeId(), _callback)
        except Exception:
            pass  # view was closed in the meantime
    if _dock is not None:
        _dock.hide()
    _plate = _view = _callback = None
