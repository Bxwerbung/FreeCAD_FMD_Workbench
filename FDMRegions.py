"""Boolean pattern view: click a region (FDMPlate.region_name nodes), see it in a side panel and change it.
Changes are stored as region overrides of the plate (FDMJob.set_region_overrides) and applied by the
pipeline's "edit" stage (FDMSlicer.apply_overrides)."""
import FreeCAD
import FreeCADGui as Gui
from pivy import coin
from PySide import QtWidgets

import FDMJob
import FDMPlate
import FDMSlicer
from FDMi18n import tr

HIGHLIGHT = (0.45, 0.45, 0.45)  # emissive colour added to the clicked region

_plate = None
_layers = None     # layers of the shown cut view (results of the "edit" stage)
_view = None
_callback = None
_dock = None
_selected = None   # (layer index, region index, picked point, SoMaterial of the node)


def _material(node):
    return next((node.getChild(k) for k in range(node.getNumChildren())
                 if node.getChild(k).isOfType(coin.SoMaterial.getClassTypeId())), None)


def pick_region(root, viewport, position):
    """Nearest region node under the screen position: (layer index, region index, (x, y), node) or None.
    Picks all hits along the ray, so the see-through models in front do not catch the click."""
    action = coin.SoRayPickAction(viewport)
    action.setPoint(position)
    action.setPickAll(True)
    action.apply(root)
    hits = action.getPickedPointList()
    for j in range(hits.getLength()):  # nearest first
        path = hits[j].getPath()
        for k in reversed(range(path.getLength())):
            name = path.getNode(k).getName().getString()
            if name.startswith("fdmregion_"):
                _, i, n = name.split("_")
                p = hits[j].getPoint()
                return int(i), int(n), (p[0], p[1]), path.getNode(k)
    return None


def _clicked(cb):
    event = cb.getEvent()
    if event.getButton() != coin.SoMouseButtonEvent.BUTTON1 or event.getState() != coin.SoButtonEvent.DOWN:
        return
    action = cb.getAction()
    hit = pick_region(action.getPickRoot(), action.getViewportRegion(), event.getPosition())
    if hit is not None:
        i, n, point, node = hit
        select(i, n, point, _material(node))
        cb.setHandled()


def select(layer_index, region_index, point, material=None):
    """Highlight region region_index of layer layer_index and show it in the panel."""
    global _selected
    if _selected and _selected[3] is not None:
        _selected[3].emissiveColor.setValue(0, 0, 0)
    if material is not None:
        material.emissiveColor.setValue(*HIGHLIGHT)
    _selected = (layer_index, region_index, point, material)
    _show_panel()


def _form():
    """Panel content for the selected region: what it is, and editors for what it should be."""
    layer_index, region_index, point, _ = _selected
    layer = _layers[layer_index]
    kind, face, extra = FDMSlicer.layer_regions(layer)[region_index]
    page = QtWidgets.QWidget()
    form = QtWidgets.QFormLayout(page)
    form.addRow(tr("region.layer"), QtWidgets.QLabel(f"{layer_index + 1}  (Z {layer.z:.2f} mm)"))
    area = face.Area
    if kind == "wall":  # the island: its band is what the inner area leaves free
        inside = FDMSlicer.boolean(layer.inner, face, FDMSlicer.AREA_INTERSECTION)
        area -= inside.Area if inside is not None else 0
    form.addRow(tr("region.area"), QtWidgets.QLabel(f"{area:.1f} mm²"))
    if kind == "wall":
        return _wall_form(page, form, layer_index, face, point, extra)
    choices = FDMSlicer.INFILL_KINDS if kind in FDMSlicer.INFILL_KINDS else FDMSlicer.OVERHANG_KINDS
    kinds = QtWidgets.QComboBox()
    kinds.addItems([tr("region." + k) for k in choices])
    kinds.setCurrentIndex(choices.index(kind))
    form.addRow(tr("region.kind"), kinds)
    density = QtWidgets.QDoubleSpinBox()
    density.setRange(0, 100)
    density.setSuffix(" %")
    patterns = QtWidgets.QComboBox()
    patterns.addItems(list(FDMSlicer.PATTERNS))
    own = extra if isinstance(extra, tuple) else None
    process = _process()
    density.setValue(own[0] if own else process.strength.sparse_infill_density)
    pattern = own[1] if own else process.strength.sparse_infill_pattern
    if pattern in FDMSlicer.PATTERNS:
        patterns.setCurrentIndex(list(FDMSlicer.PATTERNS).index(pattern))
    angle = QtWidgets.QDoubleSpinBox()
    angle.setRange(-180, 180)
    angle.setSuffix(" °")
    angle.setValue(extra if kind == "bridge" else 0.0)
    form.addRow(tr("region.density"), density)
    form.addRow(tr("region.pattern"), patterns)
    form.addRow(tr("region.angle"), angle)

    def follow_kind():
        target = choices[kinds.currentIndex()]
        for widget in (density, patterns):
            widget.setEnabled(target == "sparse")
        angle.setEnabled(target == "bridge")

    kinds.currentIndexChanged.connect(follow_kind)
    follow_kind()

    def apply():
        target = choices[kinds.currentIndex()]
        override = {"layer": layer_index, "point": list(point), "from": kind, "kind": target}
        if target == "sparse" and (density.value() != process.strength.sparse_infill_density or own
                                   or list(FDMSlicer.PATTERNS)[patterns.currentIndex()] != pattern):
            override["density"] = density.value()
            override["pattern"] = list(FDMSlicer.PATTERNS)[patterns.currentIndex()]
        if target == "bridge":
            override["angle"] = angle.value()
        _store(_without(layer_index, face) + [override])

    def reset():
        _store(_without(layer_index, face))

    buttons = QtWidgets.QHBoxLayout()
    for key, action in (("region.apply", apply), ("region.reset", reset)):
        button = QtWidgets.QPushButton(tr(key))
        button.clicked.connect(action)
        buttons.addWidget(button)
    form.addRow(buttons)
    return page


def _wall_form(page, form, layer_index, face, point, extra):
    """Wall band: its island's wall count (0 = no walls, the freed band becomes solid infill)."""
    count = QtWidgets.QSpinBox()
    count.setRange(0, 20)
    count.setValue(extra if extra is not None else _process().strength.wall_loops)
    form.addRow(tr("region.kind"), QtWidgets.QLabel(tr("region.wall")))
    form.addRow(tr("region.walls"), count)

    def apply():
        override = {"layer": layer_index, "point": list(point), "from": "wall", "walls": count.value()}
        _store(_without(layer_index, face, "wall") + [override])

    buttons = QtWidgets.QHBoxLayout()
    for key, action in (("region.apply", apply),
                        ("region.reset", lambda: _store(_without(layer_index, face, "wall")))):
        button = QtWidgets.QPushButton(tr(key))
        button.clicked.connect(action)
        buttons.addWidget(button)
    form.addRow(buttons)
    return page


def _without(layer_index, face, kind=None):
    """The plate's overrides except those of layer_index whose point lies in face (and come from kind:
    a wall face is a whole island, the infill overrides on it stay)."""
    def inside(o):
        v = FreeCAD.Vector(o["point"][0], o["point"][1], face.BoundBox.ZMin)
        return o["layer"] == layer_index and (kind is None or o["from"] == kind) and face.isInside(v, 1e-4, True)
    return [o for o in FDMJob.region_overrides(_plate) if not inside(o)]


def _process():
    import FDMGui
    return FDMGui._slice_settings()[1]


def _store(overrides):
    """Save the overrides (the plate's change drops the "edit" stage) and show the edited cut view again."""
    import FDMGui
    import FDMPipeline
    global _selected
    FDMJob.set_region_overrides(_plate, overrides)
    if _selected and _selected[3] is not None:  # its node may be reused in the rebuilt view
        _selected[3].emissiveColor.setValue(0, 0, 0)
    _selected = None
    FDMPipeline.run(_plate, "edit", FDMGui._slice_settings())  # cheap; manual mode would show the old cut
    FDMGui.show_stage_view()


def _show_panel():
    global _dock
    if _dock is None:
        _dock = QtWidgets.QDockWidget(tr("panel.region"))
        _dock.setObjectName("FDM_panel.region")
        import FDMPanel
        FDMPanel.add_dock(_dock)
    old = _dock.widget()
    _dock.setWidget(_form())
    if old is not None:
        old.deleteLater()
    _dock.show()
    _dock.raise_()


def show(plate):
    """Make the regions of the shown cut view clickable (FDMPlate._view_layers) for plate."""
    global _plate, _layers, _view, _callback
    hide()
    if Gui.ActiveDocument is None or FDMPlate._view_layers is None:
        return
    _plate, _layers = plate, FDMPlate._view_layers[1]
    _view = Gui.ActiveDocument.ActiveView
    _callback = _view.addEventCallbackPivy(coin.SoMouseButtonEvent.getClassTypeId(), _clicked)


def hide():
    global _plate, _layers, _view, _callback, _selected
    if _callback is not None:
        try:
            _view.removeEventCallbackPivy(coin.SoMouseButtonEvent.getClassTypeId(), _callback)
        except Exception:
            pass  # view was closed in the meantime
    if _dock is not None:
        _dock.hide()
    _plate = _layers = _view = _callback = _selected = None
