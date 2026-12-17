# Start: "C:\MyPrograms\FreeCAD 26.3\bin\FreeCADCmd.exe" tests\test_preview.py
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FDMPlate

# a straight line of 3 points: 3 octagons, 2 x 8 quads around the 2 segments
coords, quads = FDMPlate.tube_mesh([(0, 0, 0.1), (5, 0, 0.1), (10, 0, 0.1)], 0.4, 0.2)
assert coords.shape == (3 * 8, 3) and quads.shape == (2 * 8, 4), (coords.shape, quads.shape)
assert quads.max() == len(coords) - 1 and quads.min() == 0
# cross-section: line width across (Y), layer height up (Z), centred on the line
assert abs(coords[:, 1].max() - 0.2) < 1e-9 and abs(coords[:, 1].min() + 0.2) < 1e-9
assert abs(coords[:, 2].max() - 0.2) < 1e-9 and abs(coords[:, 2].min()) < 1e-9
assert abs(coords[:, 0].max() - 10) < 1e-9  # no width along the line

node = FDMPlate._mesh_node([(coords, quads), (coords, quads)], FDMPlate.KIND_COLORS["outer_wall"])
assert node.getNumChildren() == 3

# a sliced layer grouped by kind: outer wall = first loop, the others inner walls, then pre and paths
import FreeCAD
import Part
import FDMSlicer
V = FreeCAD.Vector
square = Part.makePolygon([V(-5, -5, 0.1), V(5, -5, 0.1), V(5, 5, 0.1), V(-5, 5, 0.1), V(-5, -5, 0.1)])
layer = FDMSlicer.make_walls(FDMSlicer.Layer(0.2, 0.2, [square]), 3, 0.4)
layer.pre = [(square, "skirt")]
layer.paths = [(square, "sparse_infill"), (square, "sparse_infill")]
kinds = FDMPlate.layer_kinds(layer)
assert {k: len(v) for k, v in kinds.items()} == {"skirt": 1, "sparse_infill": 2, "outer_wall": 1, "inner_wall": 2}, kinds
assert set(kinds) <= set(FDMPlate.KIND_COLORS)

# every view builds one node per layer from the pipeline results of a 10 mm cube
import FDMJob
import FDMPipeline
from fdm_models.filament import Filament
from fdm_models.printer import Printer
from fdm_models.process import Process
doc = FreeCAD.newDocument("FDMPreviewTest")
try:
    plate = FDMJob.plates(FDMJob.get_or_create_job(doc))[0]
    box = doc.addObject("Part::Box", "Box")
    doc.recompute()
    FDMJob.add_model(plate, box)
    doc.recompute()
    settings = (Printer(), Process(), Filament())
    for view, stage in (("cut", "edit"), ("sliced", "paths"), ("gcode", "gcode")):
        nodes = FDMPlate._layer_nodes(view, FDMPipeline.run(plate, stage, settings), 0.42, (0, 0))
        assert len(nodes) == 50 and all(n.getNumChildren() > 0 for n in nodes), (view, len(nodes))

    # every drawn region triangle lies flat in its layer, also for a face OCC tessellates with a stray
    # node at the origin (Benchy, exact mode: a triangle from the cabin window down to the plate)
    def drawn_z(node):
        coords, faceset = node.getChild(1), node.getChild(2)
        return {round(coords.point[k][2], 6) for k in faceset.coordIndex if k >= 0}

    def polygon_sizes(node):
        sizes, size = set(), 0
        for k in node.getChild(2).coordIndex:
            sizes, size = (sizes | {size}, 0) if k == -1 else (sizes, size + 1)
        return sizes

    for layer in FDMPipeline.run(plate, "edit", settings):
        for kind, face, _ in FDMSlicer.layer_regions(layer):
            assert drawn_z(FDMPlate._faces_node([face], (1, 1, 1))) == {round(layer.z - layer.height / 2, 6)}, kind
            # the cut view draws each region as a slab from the layer's bottom to its top
            slab = FDMPlate._faces_node([face], (1, 1, 1), layer.height)
            assert drawn_z(slab) == {round(layer.z - layer.height, 6), round(layer.z, 6)}, kind
            assert polygon_sizes(slab) == {3}, kind
        sides = FDMPlate._sides_node(layer, (1, 1, 1))  # closed along the contours by quads
        assert drawn_z(sides) == {round(layer.z - layer.height, 6), round(layer.z, 6)}
        assert polygon_sizes(sides) == {4}
    stray = Part.read(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data",
                                   "tessellate_origin_face.brep")).Faces[0]
    assert any(v.z < 1 for v in stray.tessellate(0.05)[0])  # OCC still adds the stray node
    assert drawn_z(FDMPlate._faces_node([stray], (1, 1, 1))) == {23.5}

    # switching views: the nodes of a view are reused while the result stays the same object
    from types import SimpleNamespace
    from pivy import coin
    scene = coin.SoSeparator()
    gui = FDMPlate.Gui
    FDMPlate.Gui = SimpleNamespace(ActiveDocument=SimpleNamespace(
        ActiveView=SimpleNamespace(getSceneGraph=lambda: scene)))
    try:
        cut = FDMPipeline.run(plate, "edit", settings)
        FDMPlate.show_view("cut", cut, 0.42)
        first, z = FDMPlate.layer_nodes, list(FDMPlate.layer_z)
        FDMPlate.show_view("gcode", FDMPipeline.run(plate, "gcode", settings), 0.42)
        FDMPlate.show_view("cut", cut, 0.42)
        assert FDMPlate.layer_nodes is first and FDMPlate.layer_z == z  # reused, not rebuilt
        FDMPlate.show_view("cut", list(cut), 0.42)
        assert FDMPlate.layer_nodes is not first  # another result: built again
        assert scene.getNumChildren() == 1  # the old view was removed
        # a region override: only the changed layer's node is built again, the others are reused
        b = cut[25].sparse.BoundBox
        FDMJob.set_region_overrides(plate, [{"layer": 25, "point": [b.Center.x, b.Center.y], "from": "sparse",
                                             "kind": "solid"}])
        FDMPipeline.invalidate(plate, "edit")
        FDMPlate.show_view("cut", FDMPipeline.run(plate, "edit", settings), 0.42)
        changed = [k for k, (a, n) in enumerate(zip(first, FDMPlate.layer_nodes)) if a is not n]
        assert changed == [25], changed
        FDMJob.set_region_overrides(plate, [])
    finally:
        FDMPlate.hide_view()
        FDMPlate.Gui = gui
finally:
    FDMPipeline.invalidate()
    FreeCAD.closeDocument(doc.Name)

# cut view: models see-through and not selectable (clicks go to the regions); the model view restores them
from types import SimpleNamespace
vo = SimpleNamespace(Visibility=True, Transparency=0, Selectable=True)
links = FDMPlate._links
FDMPlate._links = lambda: [SimpleNamespace(Name="Link", ViewObject=vo)]
try:
    FDMPlate._set_models("cut")
    assert vo.Visibility and vo.Transparency == FDMPlate.MODEL_TRANSPARENCY and not vo.Selectable
    FDMPlate._set_models("gcode")
    assert not vo.Visibility and vo.Selectable
    FDMPlate._set_models("model")
    assert (vo.Visibility, vo.Transparency, vo.Selectable) == (True, 0, True)
finally:
    FDMPlate._links = links

print("test_preview: ok")
