"""Boolean pattern view: click a region (FDMPlate.region_name nodes), see it in a side panel and change it.
Changes are stored as region overrides of the plate (FDMJob.set_region_overrides) and applied by the
pipeline's "edit" stage (FDMSlicer.apply_overrides). "Draw sketch" in the panel makes a layer sketch instead
(FDMJob.add_layer_sketch): free shapes drawn in the Sketcher, applied by the same stage."""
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
    """Nearest region node under the screen position: (layer index, region index, (x, y), node) or None;
    region index "wall" for the wall band, whose island is looked up by the caller.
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
                return int(i), n if n == "wall" else int(n), (p[0], p[1]), path.getNode(k)
    return None


def _clicked(cb):
    event = cb.getEvent()
    if event.getButton() != coin.SoMouseButtonEvent.BUTTON1 or event.getState() != coin.SoButtonEvent.DOWN:
        return
    action = cb.getAction()
    hit = pick_region(action.getPickRoot(), action.getViewportRegion(), event.getPosition())
    if hit is not None:
        i, n, point, node = hit
        if n == "wall":  # the islands are only made now: building them for all layers slowed the view down
            n = FDMSlicer.region_at(_layers[i], point[0], point[1], "wall")
            if n is None:
                return  # on the very edge of the contour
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
    old = _override_at(layer_index, face)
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
    layers = _layer_range(form, layer_index, old)

    def follow_kind():
        target = choices[kinds.currentIndex()]
        for widget in (density, patterns):
            widget.setEnabled(target == "sparse")
        angle.setEnabled(target == "bridge")

    kinds.currentIndexChanged.connect(follow_kind)
    follow_kind()

    def apply():
        target = choices[kinds.currentIndex()]
        # an already changed region keeps the kind it had before: the override works on the computed pattern
        override = {**layers(), "point": list(point), "from": old["from"] if old else kind, "kind": target}
        if target == "sparse" and (density.value() != process.strength.sparse_infill_density or own
                                   or list(FDMSlicer.PATTERNS)[patterns.currentIndex()] != pattern):
            override["density"] = density.value()
            override["pattern"] = list(FDMSlicer.PATTERNS)[patterns.currentIndex()]
        if target == "bridge":
            override["angle"] = angle.value()
        _store(_without(layer_index, face) + [override])

    def reset():
        _store(_without(layer_index, face))

    def draw():
        draw_sketch(choices[kinds.currentIndex()], layers(), density.value(), angle.value())

    buttons = QtWidgets.QHBoxLayout()
    for key, action in (("region.apply", apply), ("region.reset", reset), ("region.sketch", draw)):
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
    layers = _layer_range(form, layer_index, _override_at(layer_index, face, "wall"))

    def apply():
        override = {**layers(), "point": list(point), "from": "wall", "walls": count.value()}
        _store(_without(layer_index, face, "wall") + [override])

    buttons = QtWidgets.QHBoxLayout()
    for key, action in (("region.apply", apply),
                        ("region.reset", lambda: _store(_without(layer_index, face, "wall"))),
                        ("region.sketch_no_wall", lambda: draw_sketch("no_wall", layers()))):
        button = QtWidgets.QPushButton(tr(key))
        button.clicked.connect(action)
        buttons.addWidget(button)
    form.addRow(buttons)
    return page


def _layer_range(form, layer_index, override):
    """Rows "from layer" / "to layer" (numbers as shown, from 1), preset to the clicked layer or the range of the
    override already there. Returns a function giving {"layer": i} or {"layer": i, "to": j}."""
    start, end = (override["layer"], override.get("to", override["layer"])) if override else (layer_index, layer_index)
    boxes = []
    for key, value in (("region.from_layer", start), ("region.to_layer", end)):
        box = QtWidgets.QSpinBox()
        box.setRange(1, len(_layers))
        box.setValue(value + 1)
        form.addRow(tr(key), box)
        boxes.append(box)

    def chosen():
        lo, hi = sorted(box.value() - 1 for box in boxes)
        return {"layer": lo, "to": hi} if hi > lo else {"layer": lo}
    return chosen


def _hits(o, layer_index, face, kind=None):
    """Override o applies to layer_index, its point lies in face and it comes from kind (None: any; a wall face
    is a whole island, the infill overrides on it are not its own)."""
    v = FreeCAD.Vector(o["point"][0], o["point"][1], face.BoundBox.ZMin)
    return o["layer"] <= layer_index <= o.get("to", o["layer"]) and (kind is None or o["from"] == kind) \
        and face.isInside(v, 1e-4, True)


def _override_at(layer_index, face, kind=None):
    """Last override that changed the region face of a layer (kind None: an infill or overhang override)."""
    return next((o for o in reversed(FDMJob.region_overrides(_plate)) if _hits(o, layer_index, face, kind)
                 and (kind is not None or o["from"] != "wall")), None)


def _without(layer_index, face, kind=None):
    """The plate's overrides except those of the region face (see _hits)."""
    return [o for o in FDMJob.region_overrides(_plate) if not _hits(o, layer_index, face, kind)]


# --- layer sketches ---

MAX_GUIDE_LINES = 600  # construction lines of the contour; the solver slows down about quadratically above


def _guide(rings):
    """Contour rings simplified until they have at most MAX_GUIDE_LINES points together."""
    tol = FDMSlicer.RESOLUTION
    while sum(len(r) for r in rings) > MAX_GUIDE_LINES and tol < 1:
        tol *= 2
        rings = [FDMSlicer.simplify_ring(r, tol) for r in rings]
    return [[(float(x), float(y)) for x, y in r] for r in rings if len(r) > 2]


def draw_sketch(kind, layers, density=15.0, angle=0.0):
    """New layer sketch of kind for the layers {"layer": i, "to": j} of the shown plate, opened in the Sketcher."""
    first, last = _layers[layers["layer"]], _layers[layers.get("to", layers["layer"])]
    doc = _plate.Document
    doc.openTransaction(tr("region.sketch"))
    sketch = FDMJob.add_layer_sketch(_plate, kind, first.z - first.height, last.z, density, angle,
                                     _guide(_layers[_selected[0]].rings))
    sketch.Label = f"{tr('region.' + kind)} Z {first.z - first.height:.2f}-{last.z:.2f}"
    doc.recompute()
    doc.commitTransaction()
    Gui.ActiveDocument.setEdit(sketch)


def sketch_opened(sketch):
    """The Sketcher workbench has taken over and the FDM workbench removed its views: show plate and cut view
    again below the sketch, up to its top layer. Not clickable, the Sketcher needs the mouse."""
    import FDMGui
    import FDMPipeline
    hide()
    plate = FDMJob.plate_of(sketch)
    stage = FDMPipeline.last_done(plate, "edit") if plate is not None else None
    if stage is None or FDMGui.setting("View") != "cut":
        return
    FDMJob.hide_sources()
    FDMPlate.show_plate()
    layers = FDMPipeline.results[plate.Name][stage]
    FDMPlate.show_view("cut", layers, colors=FDMGui.view_colors())
    for link in FDMPlate._links():  # they would cover the sketch; the next show_view brings them back
        link.ViewObject.Visibility = False
    FDMPlate.set_layer_range(0, sum(layer.z <= sketch.ZTo.Value + 1e-6 for layer in layers) - 1)


def sketch_closed(sketch):
    """Back to the FDM workbench with the sketch applied. Only computes when the pattern is there already."""
    import FDMGui
    import FDMPipeline
    try:
        plate = FDMJob.plate_of(sketch)
    except ReferenceError:  # deleted in the meantime
        return
    if plate is None or Gui.ActiveDocument is None or Gui.ActiveDocument.Document is not sketch.Document:
        return
    sketch.Document.recompute()
    if sketch.ViewObject is not None:
        sketch.ViewObject.Visibility = False  # its regions show in the cut view
    if Gui.activeWorkbench().name() != "FDM":
        Gui.activateWorkbench("FDM")
    if FDMGui.setting("View") == "cut" and "pattern" in FDMPipeline.results.get(plate.Name, {}):
        FDMPipeline.run(plate, "edit", FDMGui._slice_settings())
    FDMGui.show_stage_view()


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
