# Start: "C:\MyPrograms\FreeCAD 26.3\bin\FreeCADCmd.exe" tests\test_regions.py
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD

import FDMJob
import FDMPipeline
import FDMSlicer
from fdm_models.filament import Filament
from fdm_models.printer import Printer
from fdm_models.process import Process

doc = FreeCAD.newDocument("FDMRegionsTest")
path = os.path.join(tempfile.mkdtemp(), "regions.FCStd")
try:
    plate = FDMJob.plates(FDMJob.get_or_create_job(doc))[0]
    box = doc.addObject("Part::Box", "Box")  # 10 mm cube at the origin
    doc.recompute()
    FDMJob.add_model(plate, box)
    doc.recompute()
    settings = (Printer(), Process(), Filament())
    FDMPipeline.install_observer()

    # layer 25 is in the middle: its inside is sparse infill
    cut = FDMPipeline.run(plate, "edit", settings)
    middle = cut[25]
    kinds = [k for k, _, _ in FDMSlicer.layer_regions(middle)]
    assert kinds == ["sparse", "wall"], kinds  # the wall band around the infill is a region too
    c = middle.sparse.Faces[0].CenterOfMass
    assert FDMSlicer.region_at(middle, c.x, c.y, "sparse") == 0
    assert FDMSlicer.region_at(middle, c.x, c.y, "solid") is None
    assert FDMSlicer.region_at(middle, 100, 100, "sparse") is None
    import FDMPlate  # each region is its own named node in the cut view, found again on a click
    node = FDMPlate._cut_layer(middle, 25)
    names = [node.getChild(k).getName().getString() for k in range(node.getNumChildren())]
    assert FDMPlate.region_name(25, 0) in names, names
    sparse_paths = [k for _, k in FDMPipeline.run(plate, "paths", settings)[25].paths]
    assert "solid_infill" not in sparse_paths and "sparse_infill" in sparse_paths

    # sparse -> solid: the edit stage moves the region, the pattern stays, infill becomes solid
    FDMJob.set_region_overrides(plate, [{"layer": 25, "point": [c.x, c.y], "from": "sparse", "kind": "solid"}])
    assert "pattern" in FDMPipeline.results[plate.Name] and "edit" not in FDMPipeline.results[plate.Name]
    edited = FDMPipeline.run(plate, "edit", settings)[25]
    assert edited.sparse is None and edited.solid is not None
    assert FDMPipeline.results[plate.Name]["pattern"][25].sparse is not None  # pattern layers untouched
    kinds = {k for _, k in FDMPipeline.run(plate, "paths", settings)[25].paths}
    assert kinds == {"solid_infill"}, kinds

    # own density: sparse region with 50 % gets more lines than the default 15 %
    FDMJob.set_region_overrides(plate, [{"layer": 25, "point": [c.x, c.y], "from": "sparse", "density": 50}])
    dense = FDMPipeline.run(plate, "paths", settings)[25]
    assert dense.custom and dense.custom[0][1] == 50
    length = lambda layer: sum(w.Length for w, k in layer.paths if k == "sparse_infill")
    assert length(dense) > 2 * length(FDMPipeline.results[plate.Name]["paths"][24]), "denser infill expected"

    # sparse -> bridge with a print angle
    FDMJob.set_region_overrides(plate, [{"layer": 25, "point": [c.x, c.y], "from": "sparse", "kind": "bridge",
                                         "angle": 30.0}])
    bridged = FDMPipeline.run(plate, "edit", settings)[25]
    assert [a for _, a in bridged.bridges] == [30.0]

    # wall band: the ring between contour and inner area; its island can get its own wall count
    FDMJob.set_region_overrides(plate, [])
    base = FDMPipeline.run(plate, "edit", settings)[25]
    band = next(f for k, f, _ in FDMSlicer.layer_regions(base) if k == "wall")
    assert abs(band.Area - 100) < 1e-3, band.Area  # the whole island; the view shows its rim as the band
    loops, w = settings[1].strength.wall_loops, settings[1].quality.line_width
    h = settings[1].quality.layer_height
    side = lambda n: (10 - 2 * (n and FDMSlicer._inner_offset(w, h, n))) ** 2  # inner square left by n walls (Area: ~1e-3 off)
    area = lambda shape: shape.Area if shape is not None else 0
    for n in (1, 0, loops + 2):
        FDMJob.set_region_overrides(plate, [{"layer": 25, "point": [c.x - 4.9, c.y], "from": "wall", "walls": n}])
        layers = FDMPipeline.run(plate, "paths", settings)
        layer = layers[25]
        assert len(layer.walls) == n and len(layers[24].walls) == len(layers[26].walls) == loops, n
        assert abs(area(layer.inner) - side(n)) < 5e-3, (n, area(layer.inner))
        # fewer walls: the freed ring is solid; more walls: the infill shrinks with the inner area
        assert abs(area(layer.solid) - max(0, side(n) - side(loops))) < 5e-3, (n, area(layer.solid))
        assert abs(area(layer.sparse) - min(side(n), side(loops))) < 5e-3, (n, area(layer.sparse))
        walls = [(f.Area, extra) for k, f, extra in FDMSlicer.layer_regions(layer) if k == "wall"]
        assert [extra for _, extra in walls] == [n], walls  # the island stays clickable, also with 0 walls
        assert ("solid_infill" in {k for _, k in layer.paths}) == (n < loops)

    # side panel of a wall band: a wall count field; Apply stores the override for the clicked island
    from PySide import QtWidgets
    import FDMRegions
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    FDMJob.set_region_overrides(plate, [])
    layers = FDMPipeline.run(plate, "edit", settings)
    n = next(k for k, (kind, _, _) in enumerate(FDMSlicer.layer_regions(layers[25])) if kind == "wall")
    stored, point = [], (c.x - 4.9, c.y)
    kept = FDMRegions._layers, FDMRegions._plate, FDMRegions._selected, FDMRegions._store, FDMRegions._process
    FDMRegions._layers, FDMRegions._plate, FDMRegions._selected = layers, plate, (25, n, point, None)
    FDMRegions._store, FDMRegions._process = stored.append, lambda: settings[1]
    try:
        page = FDMRegions._form()
        spin = page.findChild(QtWidgets.QSpinBox)
        assert spin.value() == loops
        spin.setValue(3)
        page.findChildren(QtWidgets.QPushButton)[0].click()  # Apply
    finally:
        (FDMRegions._layers, FDMRegions._plate, FDMRegions._selected, FDMRegions._store,
         FDMRegions._process) = kept
    assert stored == [[{"layer": 25, "point": list(point), "from": "wall", "walls": 3}]], stored
    # resetting the wall count of an island keeps the infill overrides that lie on it
    island = FDMSlicer.layer_regions(layers[25])[n][1]
    infill = {"layer": 25, "point": [c.x, c.y], "from": "sparse", "kind": "solid"}
    FDMJob.set_region_overrides(plate, [infill] + stored[0])
    FDMRegions._plate = plate
    try:
        assert FDMRegions._without(25, island, "wall") == [infill]
        assert FDMRegions._without(25, island) == []
    finally:
        FDMRegions._plate = kept[1]
    FDMJob.set_region_overrides(plate, [{"layer": 25, "point": [c.x, c.y], "from": "sparse", "kind": "bridge",
                                         "angle": 30.0}])

    # overrides survive save and load
    doc.saveAs(path)
    FreeCAD.closeDocument(doc.Name)
    doc = FreeCAD.openDocument(path)
    plate = FDMJob.plates(FDMJob.get_job(doc))[0]
    assert FDMJob.region_overrides(plate)[0]["kind"] == "bridge"

    # sparse -> empty: the region is gone, the layer prints no infill there
    FDMJob.set_region_overrides(plate, [{"layer": 25, "point": [c.x, c.y], "from": "sparse", "kind": "empty"}])
    emptied = FDMPipeline.run(plate, "paths", settings)[25]
    assert [k for k, _, _ in FDMSlicer.layer_regions(emptied)] == ["empty", "wall"]
    assert not {k for _, k in emptied.paths} & {"sparse_infill", "solid_infill", "bridge"}
    # the empty region can be clicked again: the panel offers it with the kind it had before
    FDMRegions._layers, FDMRegions._plate, FDMRegions._selected = [emptied] * 50, plate, (25, 0, (c.x, c.y), None)
    FDMRegions._store, FDMRegions._process, stored = stored.append, lambda: settings[1], stored
    stored.clear()
    try:
        page = FDMRegions._form()
        kinds = page.findChildren(QtWidgets.QComboBox)[0]
        assert kinds.currentIndex() == FDMSlicer.INFILL_KINDS.index("empty")
        kinds.setCurrentIndex(FDMSlicer.INFILL_KINDS.index("solid"))
        page.findChildren(QtWidgets.QPushButton)[0].click()  # Apply
        page.findChildren(QtWidgets.QPushButton)[1].click()  # Reset
    finally:
        (FDMRegions._layers, FDMRegions._plate, FDMRegions._selected, FDMRegions._store,
         FDMRegions._process) = kept
    assert [(o["from"], o["kind"]) for o in stored[0]] == [("sparse", "solid")] and stored[1] == [], stored
finally:
    FDMPipeline.uninstall_observer()
    FDMPipeline.invalidate()
    FreeCAD.closeDocument(doc.Name)

# clicking a region: the see-through model in front of it must not catch the click
from types import SimpleNamespace
from pivy import coin
import FDMRegions
root = coin.SoSeparator()
camera = coin.SoOrthographicCamera()  # looks down -Z from above
camera.position.setValue(0, 0, 50)
camera.height.setValue(20)
camera.nearDistance.setValue(1)
camera.farDistance.setValue(100)
root.addChild(camera)
root.addChild(coin.SoCube())  # stands for the model: 2 mm cube around the origin, top at z = 1
region = coin.SoSeparator()
region.setName("fdmregion_3_1")
size = coin.SoCube()
size.width, size.height, size.depth = 1.0, 1.0, 0.1
region.addChild(size)  # inside the model, below its top face
root.addChild(region)
viewport = coin.SbViewportRegion(100, 100)
hit = FDMRegions.pick_region(root, viewport, coin.SbVec2s(50, 50))
assert hit is not None and hit[:2] == (3, 1) and hit[3].getName().getString() == "fdmregion_3_1", hit
assert FDMRegions.pick_region(root, viewport, coin.SbVec2s(52, 52))[:2] == (3, 1)  # 0.4 mm off centre
assert FDMRegions.pick_region(root, viewport, coin.SbVec2s(54, 54)) is None  # only the model there
assert FDMRegions.pick_region(root, viewport, coin.SbVec2s(5, 5)) is None  # beside everything

# a real cut layer with two islands: a click on the band finds its island, the hole and the gap find nothing;
# drawing must not build the islands (slow)
import Part
V = FreeCAD.Vector
square = lambda x, r: Part.makePolygon([V(x - r, -r, 0.1), V(x + r, -r, 0.1), V(x + r, r, 0.1), V(x - r, r, 0.1),
                                        V(x - r, -r, 0.1)])
layer = FDMSlicer.make_inner(FDMSlicer.Layer(0.2, 0.2, [square(-5, 4), square(-5, 1), square(5, 4)]), 2, 0.5)
layer.sparse = layer.inner
root = coin.SoSeparator()
root.addChild(camera)
root.addChild(FDMPlate._cut_layer(layer, 7))
assert not layer.wall.done, "drawing the cut view must not need the islands"
at = lambda x, y: FDMRegions.pick_region(root, coin.SbViewportRegion(200, 200), coin.SbVec2s(int(100 + 10 * x), int(100 + 10 * y)))
assert at(5, 0)[:2] == (7, 1) or at(5, 0)[:2] == (7, 0), at(5, 0)
assert at(8.5, 0)[:2] == (7, "wall") and at(-8.5, 0)[:2] == (7, "wall") and at(-3.6, 0)[:2] == (7, "wall")
assert at(-5, 0) is None and at(0, 0) is None
selected, select = [], FDMRegions.select
FDMRegions._layers, FDMRegions.select = {7: layer}, lambda i, n, point, material: selected.append((i, n))
try:
    for x in (8.5, -8.5):
        handled = []
        FDMRegions._clicked(SimpleNamespace(
            getEvent=lambda: SimpleNamespace(getButton=lambda: coin.SoMouseButtonEvent.BUTTON1,
                                             getState=lambda: coin.SoButtonEvent.DOWN,
                                             getPosition=lambda: coin.SbVec2s(int(100 + 10 * x), 100)),
            getAction=lambda: SimpleNamespace(getPickRoot=lambda: root,
                                              getViewportRegion=lambda: coin.SbViewportRegion(200, 200)),
            setHandled=lambda: handled.append(1)))
        assert handled
finally:
    FDMRegions._layers, FDMRegions.select = None, select
regions = FDMSlicer.layer_regions(layer)
assert [regions[n][0] for _, n in selected] == ["wall", "wall"]
assert [round(regions[n][1].BoundBox.Center.x) for _, n in selected] == [5, -5], selected
print("test_regions pick: ok")

print("test_regions: ok")
