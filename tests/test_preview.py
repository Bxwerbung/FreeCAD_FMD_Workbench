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

# areas as trapezoids: even-odd, so a ring in a ring is a hole and an island in it is filled again
import math
import numpy as np


def quad_area(q):
    """Sum of the signed areas: also wrong when quads are turned over."""
    x, y = q[:, :, 0], q[:, :, 1]
    return float((x * np.roll(y, -1, axis=1) - np.roll(x, -1, axis=1) * y).sum() / 2)


def covers(q, x, y):
    """How many quads contain the point."""
    e = np.roll(q, -1, axis=1) - q
    return int(((e[:, :, 0] * (y - q[:, :, 1]) - e[:, :, 1] * (x - q[:, :, 0])) >= 0).all(axis=1).sum())


box_ring = lambda r, x=0.0: np.array([(x - r, -r), (x + r, -r), (x + r, r), (x - r, r)], dtype=float)
circle = lambda r, n=90: np.array([(r * math.cos(t), r * math.sin(t)) for t in np.arange(n) * 2 * math.pi / n])
polygon = lambda r, n=90: n / 2 * r * r * math.sin(2 * math.pi / n)
assert len(FDMPlate.trapezoids([box_ring(5)])) == 1 and quad_area(FDMPlate.trapezoids([box_ring(5)])) == 100
ring = FDMPlate.trapezoids([circle(5), circle(3)[::-1], circle(1)])  # direction of the rings does not matter
assert abs(quad_area(ring) - (polygon(5) - polygon(3) + polygon(1))) < 1e-9
assert [covers(ring, x, 0.013) for x in (0, 2, 4, 6)] == [1, 0, 1, 0]
comb = np.array([(0, 0), (9, 0), (9, 5), (6, 5), (6, 1), (3, 1), (3, 5), (0, 5)], dtype=float)  # concave, level edges
assert quad_area(FDMPlate.trapezoids([comb])) == 33 and covers(FDMPlate.trapezoids([comb]), 4.5, 3) == 0
turned = comb @ np.array([(math.cos(0.3), math.sin(0.3)), (-math.sin(0.3), math.cos(0.3))])
assert abs(quad_area(FDMPlate.trapezoids([turned])) - 33) < 1e-9
assert len(FDMPlate.trapezoids([])) == len(FDMPlate.trapezoids([np.zeros((2, 2))])) == 0
# the same ring twice (no walls left) is nothing
assert abs(quad_area(FDMPlate.trapezoids([box_ring(5), box_ring(5)]))) < 1e-12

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

    # every region is drawn flat in its layer and with its full area
    def drawn_z(node):
        coords, faceset = node.getChild(1), node.getChild(2)
        return {round(coords.point[k][2], 6) for k in faceset.coordIndex if k >= 0}

    def polygon_sizes(node):
        sizes, size = set(), 0
        for k in node.getChild(2).coordIndex:
            sizes, size = (sizes | {size}, 0) if k == -1 else (sizes, size + 1)
        return sizes

    def drawn_area(node):
        """Area of the upward facing polygons (the top of a slab)."""
        c, total, polygon_ = node.getChild(1), 0.0, []
        points = [tuple(p) for p in c.point.getValues()]
        for k in node.getChild(2).coordIndex:
            if k >= 0:
                polygon_.append(points[k])
                continue
            total += max(0.0, sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(polygon_, polygon_[1:] + polygon_[:1])) / 2)
            polygon_ = []
        return total

    def named(node, name):
        return next((node.getChild(k) for k in range(node.getNumChildren())
                     if node.getChild(k).getName().getString() == name), None)

    for i, layer in enumerate(FDMPipeline.run(plate, "edit", settings)):
        z0, z1 = round(layer.z - layer.height, 6), round(layer.z, 6)
        node = FDMPlate._cut_layer(layer, i)
        for n, (kind, face, _) in enumerate(FDMSlicer.layer_regions(layer, walls=False)):
            assert drawn_z(FDMPlate._area_node(FDMPlate._rings(face), z1, (1, 1, 1))) == {z1}, kind
            # the cut view draws each region as a slab from the layer's bottom to its top
            slab = named(node, FDMPlate.region_name(i, n))
            assert drawn_z(slab) == {z0, z1} and polygon_sizes(slab) == {4}, kind
            assert abs(drawn_area(slab) - face.Area) < 1e-3, kind
        # the wall band is the ring between contour and inner area, not a slab below the infill
        band = named(node, FDMPlate.region_name(i, "wall"))
        assert drawn_z(band) == {z0, z1} and abs(drawn_area(band) - (100 - layer.inner.Area)) < 1e-3, i
        sides = FDMPlate._sides_node(layer, (1, 1, 1))  # closed along the contours by quads
        assert drawn_z(sides) == {z0, z1}
        assert polygon_sizes(sides) == {4}
    # a region OCC tessellates with a stray node at the origin (all its triangles were lost) is drawn completely
    stray = Part.read(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data",
                                   "tessellate_origin_face.brep")).Faces[0]
    assert any(v.z < 1 for v in stray.tessellate(0.05)[0])  # OCC still adds the stray node
    node = FDMPlate._area_node(FDMPlate._rings(stray), 23.5, (1, 1, 1))
    assert drawn_z(node) == {23.5} and abs(drawn_area(node) - stray.Area) < 1e-3, (drawn_area(node), stray.Area)
    # thin part without inner area: the whole part is wall, nothing sticks out of it
    thin = FDMSlicer.make_inner(FDMSlicer.Layer(0.2, 0.2, [Part.makePolygon(
        [V(0, 0, 0.1), V(8, 0, 0.1), V(8, 0.6, 0.1), V(0, 0.6, 0.1), V(0, 0, 0.1)])]), 2, 0.46)
    node = FDMPlate._cut_layer(thin, 0)  # kept: Coin frees the children with their parent
    assert thin.inner is None and abs(drawn_area(named(node, "fdmregion_0_wall")) - 4.8) < 1e-6
    # an empty region shows no grey: the band stays the band, the region itself is nearly see-through
    FDMJob.set_region_overrides(plate, [{"layer": 25, "point": [0, 0], "from": "sparse", "kind": "empty"}])
    FDMPipeline.invalidate(plate, "edit")
    emptied = FDMPipeline.run(plate, "edit", settings)[25]
    node = FDMPlate._cut_layer(emptied, 25)
    assert abs(drawn_area(named(node, "fdmregion_25_wall")) - (100 - emptied.inner.Area)) < 1e-3
    assert [k for k, _, _ in FDMSlicer.layer_regions(emptied, walls=False)] == ["empty"]
    assert named(node, "fdmregion_25_0").getChild(0).transparency[0] > 0.8
    FDMJob.set_region_overrides(plate, [])
    FDMPipeline.invalidate(plate, "edit")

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
FDMPlate._links = lambda: [SimpleNamespace(Name="Link", Document=SimpleNamespace(Name="Doc"), ViewObject=vo)]
try:
    FDMPlate._set_models("cut")
    assert vo.Visibility and vo.Transparency == FDMPlate.MODEL_TRANSPARENCY and not vo.Selectable
    FDMPlate._set_models("gcode")
    assert not vo.Visibility and vo.Selectable
    FDMPlate._set_models("model")
    assert (vo.Visibility, vo.Transparency, vo.Selectable) == (True, 0, True)
finally:
    FDMPlate._links = links

# models in the color of their nozzle: one overriding material first in the link's scene graph
from pivy import coin
roots = [coin.SoSeparator() for _ in range(2)]
models = [SimpleNamespace(Nozzle=n, LinkedObject=None, ViewObject=SimpleNamespace(RootNode=r, Transparency=0)) for n, r in zip((2, 5), roots)]
doc = FreeCAD.newDocument("Colors")
FDMPlate._links = lambda d: models if d is doc else []
try:
    FDMPlate.color_models(["#FF0000", "#0000FF"])
    FDMPlate.color_models(["#FF0000", "#00FF00"])  # again: changes the color, adds no second material
    assert roots[0].getNumChildren() == 1 and roots[1].getNumChildren() == 0  # nozzle 5 does not exist
    assert roots[0].getChild(0).diffuseColor[0].getValue() == (0, 1, 0)
    FDMPlate.color_models([])
    assert roots[0].getNumChildren() == 0
finally:
    FDMPlate._links = links
    FreeCAD.closeDocument(doc.Name)

print("test_preview: ok")
