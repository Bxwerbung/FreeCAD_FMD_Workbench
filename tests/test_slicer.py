# Start: "C:\MyPrograms\FreeCAD 26.3\bin\FreeCADCmd.exe" tests\test_slicer.py
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FreeCAD
import Mesh

import FDMJob
import FDMSlicer
from fdm_models.process import Quality

# layer tops: 10 mm at 0.2 mm -> 50 layers, last top exactly at 10
tops = FDMSlicer.layer_tops(10, 0.2, 0.2)
assert len(tops) == 50 and abs(tops[-1] - 10) < 1e-9, (len(tops), tops[-1])
assert len(FDMSlicer.layer_tops(10, 0.16, 0.2)) == 63  # 0.2 + 62 * 0.16 = 10.12 covers 10
assert FDMSlicer.layer_tops(0.1, 0.2, 0.2) == [0.2]  # thinner than one layer: still one layer

doc = FreeCAD.newDocument("FDMSlicerTest")
try:
    job = FDMJob.get_or_create_job(doc)
    plate = FDMJob.plates(job)[0]
    quality = Quality()  # 0.2 mm layers

    # cube 10 mm: 50 layers, each one 10 x 10 square
    box = doc.addObject("Part::Box", "Box")
    doc.recompute()
    cube = FDMJob.add_model(plate, box)
    doc.recompute()
    layers = FDMSlicer.slice_plate(plate, quality)
    assert len(layers) == 50, len(layers)
    for layer in layers:
        assert len(layer.wires) == 1, (layer.z, len(layer.wires))
        bb = layer.wires[0].BoundBox
        assert abs(bb.XLength - 10) < 1e-3 and abs(bb.YLength - 10) < 1e-3, bb
        assert abs(bb.Center.x) < 1e-3 and abs(bb.Center.y) < 1e-3  # model is centred on the plate
        assert abs(bb.ZMin - (layer.z - layer.height / 2)) < 1e-6  # cut in the middle of the layer

    # tube (cylinder with a hole): outer and inner contour in every layer
    FDMJob.models_folder(plate).removeObject(cube)
    doc.removeObject(cube.Name)
    import Part
    tube = doc.addObject("Part::Feature", "Tube")
    tube.Shape = Part.makeCylinder(10, 5).cut(Part.makeCylinder(4, 5))
    doc.recompute()
    FDMJob.add_model(plate, tube)
    doc.recompute()
    layers = FDMSlicer.slice_plate(plate, quality)
    assert len(layers) == 25, len(layers)
    sizes = sorted(round(w.BoundBox.XLength) for w in layers[10].wires)
    assert sizes == [8, 20], sizes

    # mesh model (STL path) with its own placement and a moved link: contours in world coordinates
    mesh_obj = doc.addObject("Mesh::Feature", "MeshBox")
    mesh_obj.Mesh = Mesh.createBox(4, 4, 2)  # centred on its own origin
    mesh_obj.Placement.Base = FreeCAD.Vector(100, 0, 0)  # ignored: the link's placement wins
    doc.recompute()
    mlink = FDMJob.add_model(plate, mesh_obj)
    mlink.Placement = FreeCAD.Placement(FreeCAD.Vector(30, 0, 1), FreeCAD.Rotation())
    world = FDMSlicer.world_mesh(mlink).BoundBox
    assert abs(world.XMin - 28) < 1e-6 and abs(world.ZMin) < 1e-6, world
    layers = FDMSlicer.slice_plate(plate, quality)
    mesh_wires = [w for w in layers[0].wires if w.BoundBox.Center.x > 20]
    assert len(mesh_wires) == 1 and abs(mesh_wires[0].BoundBox.XLength - 4) < 1e-6, mesh_wires

    # empty plate: no layers
    empty = FDMJob.add_plate(job)
    assert FDMSlicer.slice_plate(empty, quality) == []
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_slicer: ok")

# --- stage 2: walls ---
import Part
V = FreeCAD.Vector


def square(half, z=0.1):
    return Part.makePolygon([V(-half, -half, z), V(half, -half, z), V(half, half, z), V(-half, half, z), V(-half, -half, z)])


def sizes(wires):
    return sorted(round(w.BoundBox.XLength, 3) for w in wires)


# Clipper sliver: two almost equal squares leave a ~0 mm² strip, which the cut view drew filled
# (Benchy chimney top: solid shown inside the hole); boolean drops it
big = Part.Face(square(5))
almost = big.translated(V(1e-4, 0, 0))
assert FDMSlicer.boolean(big, almost, FDMSlicer.AREA_DIFFERENCE) is None
assert abs(FDMSlicer.boolean(big, Part.Face(square(4)), FDMSlicer.AREA_DIFFERENCE).Area - 36) < 1e-6


# 10 mm square, 2 loops at 0.46 mm, 0.2 mm high: the lines squeeze into each other by their round sides, so they
# lie 0.417 apart (OrcaSlicer spacing): outer wall 9.54, inner wall 8.706, free inside 8.289 (half a spacing on)
spacing = FDMSlicer.line_spacing(0.46, 0.2)
assert abs(spacing - (0.46 - 0.2 * (1 - math.pi / 4))) < 1e-9
layer = FDMSlicer.make_walls(FDMSlicer.Layer(0.2, 0.2, [square(5)]), 2, 0.46)
assert [sizes(loop) for loop in layer.walls] == [[9.54], [round(9.54 - 2 * spacing, 3)]], layer.walls
assert abs(layer.inner.BoundBox.XLength - (9.54 - 3 * spacing)) < 1e-3, layer.inner.BoundBox

# square with a hole: walls run around the hole too, the hole grows
layer = FDMSlicer.make_walls(FDMSlicer.Layer(0.2, 0.2, [square(5), square(2)]), 1, 0.46)
assert sizes(layer.walls[0]) == [4.46, 9.54], layer.walls
assert len(layer.inner.Faces) == 1 and len(layer.inner.Faces[0].Wires) == 2

# part thinner than two walls: inner loop vanishes, nothing left for infill
layer = FDMSlicer.make_walls(FDMSlicer.Layer(0.2, 0.2, [square(0.4)]), 2, 0.46)
assert len(layer.walls) == 1 and layer.inner is None, (layer.walls, layer.inner)

# empty layer
layer = FDMSlicer.make_walls(FDMSlicer.Layer(0.2, 0.2, []), 2, 0.46)
assert layer.walls == [] and layer.inner is None

# whole pipeline on a plate: every layer of a 10 mm cube gets 2 walls
from fdm_models.process import Process
doc = FreeCAD.newDocument("FDMSlicerWalls")
try:
    job = FDMJob.get_or_create_job(doc)
    box = doc.addObject("Part::Box", "Box")
    doc.recompute()
    FDMJob.add_model(FDMJob.plates(job)[0], box)
    process = Process()
    process.strength.wall_loops = 2
    layers = FDMSlicer.slice_process(FDMJob.plates(job)[0], process)
    assert len(layers) == 50 and all(len(l.walls) == 2 and l.inner is not None for l in layers)
    # a cube computes its walls once; the other layers take them shifted to their own cut height
    assert layers[0].same is None and all(l.same == 0 for l in layers[1:])
    for l in layers:
        mid_z = l.z - l.height / 2
        assert abs(l.walls[0][0].BoundBox.ZMin - mid_z) < 1e-6 and abs(l.inner.BoundBox.ZMin - mid_z) < 1e-6
    # the outline is built once (layer 0) and shifted up for the same layers, kept for later calls
    assert FDMSlicer.outline(layers, 0) is FDMSlicer.outline(layers, 0)
    reused = FDMSlicer.outline(layers, 30)
    assert abs(reused.Area - 100) < 1e-6 and abs(reused.BoundBox.ZMin - (layers[30].z - layers[30].height / 2)) < 1e-6
    # plain infill comes from two layers below, shifted: same lines at the own height
    lengths = [[round(w.Length, 6) for w, k in layers[i].paths if k == "sparse_infill"] for i in (18, 20)]
    assert lengths[0] and lengths[0] == lengths[1]
    assert all(abs(w.BoundBox.ZMin - (layers[20].z - layers[20].height / 2)) < 1e-6 for w, k in layers[20].paths)
    # the two stages one after the other give the same layers and paths as slice_process
    cut = FDMSlicer.cut_stage(FDMJob.plates(job)[0], process)
    assert len(cut) == 50 and all(l.paths == [] and l.walls == [] and l.inner is not None for l in cut)
    staged = FDMSlicer.path_stage(cut, process)
    assert [len(l.paths) for l in staged] == [len(l.paths) for l in layers]
    assert [len(l.pre) for l in staged] == [len(l.pre) for l in layers]
finally:
    FreeCAD.closeDocument(doc.Name)

# slow taper (radius 10 -> 9.5 over 10 mm, 0.01 mm per layer): reused walls never drift past SAME_CONTOUR
doc = FreeCAD.newDocument("FDMSlicerTaper")
try:
    job = FDMJob.get_or_create_job(doc)
    cone = doc.addObject("Part::Feature", "Cone")
    cone.Shape = Part.makeCone(10, 9.5, 10)
    doc.recompute()
    FDMJob.add_model(FDMJob.plates(job)[0], cone)
    layers = FDMSlicer.cut_walls(FDMSlicer.cut_inner(FDMSlicer.cut_layers(FDMJob.plates(job)[0], process),
                                                     process), process)
    assert any(l.same is not None for l in layers) and sum(l.same is None for l in layers) > 5
    width = process.quality.line_width
    for l in layers:
        gap = (l.wires[0].BoundBox.XLength - l.walls[0][0].BoundBox.XLength) / 2  # contour to outer wall line
        assert abs(gap - width / 2) <= FDMSlicer.SAME_CONTOUR + 1e-3, (l.z, gap)
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_slicer walls: ok")

# --- stage 4: skins and infill ---
doc = FreeCAD.newDocument("FDMSlicerInfill")
try:
    job = FDMJob.get_or_create_job(doc)
    plate = FDMJob.plates(job)[0]
    # step: 20 x 20 x 4 base, 10 x 20 x 4 block on its left half
    step = doc.addObject("Part::Feature", "Step")
    step.Shape = Part.makeBox(20, 20, 4).fuse(Part.makeBox(10, 20, 8))
    doc.recompute()
    FDMJob.add_model(plate, step)
    process = Process()
    process.strength.wall_loops = 2
    process.strength.top_shell_layers = 4
    process.strength.bottom_shell_layers = 4
    process.strength.sparse_infill_density = 20
    process.strength.sparse_infill_pattern = "grid"
    layers = FDMSlicer.slice_process(plate, process)
    assert len(layers) == 40, len(layers)

    def area(face):
        return face.Area if face is not None else 0.0

    for i in range(4):  # bottom skins: everything solid
        assert layers[i].sparse is None and area(layers[i].solid) > 0, i
    for i in range(36, 40):  # top skins of the block
        assert layers[i].sparse is None and area(layers[i].solid) > 0, i
    # layer 10 (z 2.0) in the base: the step top is 10 layers above, so no skin yet
    assert layers[10].solid is None and area(layers[10].sparse) > 0
    # layers 16..19 (just below the step top at z 4): right half solid, left half (block above) sparse
    for i in range(16, 20):
        solid_box = layers[i].solid.BoundBox
        assert solid_box.XMin > -1 and area(layers[i].sparse) > 0, (i, solid_box)  # model centred: step at x > 0
    # layer 25 in the block: sparse only again (material 4 layers below and above everywhere)
    assert layers[25].solid is None

    # sparse density: line length x width / area close to 20 %
    width = process.quality.line_width
    middle = layers[10]
    sparse_len = sum(w.Length for w, kind in middle.paths if kind == "sparse_infill")
    density = sparse_len * width / middle.sparse.Area
    assert 0.15 < density < 0.25, density
    # solid skin: about 100 %
    bottom = layers[2]
    solid_len = sum(w.Length for w, kind in bottom.paths if kind == "solid_infill")
    density = solid_len * width / bottom.solid.Area
    assert 0.85 < density < 1.15, density
    # angles alternate: consecutive skin layers differ
    d0 = [w for w, k in layers[1].paths if k == "solid_infill"][0].Edges[0]
    d1 = [w for w, k in layers[2].paths if k == "solid_infill"][0].Edges[0]
    v0 = d0.Vertexes[-1].Point - d0.Vertexes[0].Point
    v1 = d1.Vertexes[-1].Point - d1.Vertexes[0].Point
    assert abs(v0.normalize().dot(v1.normalize())) < 0.2, (v0, v1)  # about 90° apart
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_slicer infill: ok")

# --- stage 5: overhangs and bridges (octree) ---
import FDMOctree

# voxel raster of a 10 mm square with a 4 mm hole: cell states and covered area
layer = FDMSlicer.Layer(0.2, 0.2, [square(5), square(2)])
grid = FDMOctree.make_grid([layer], 0.25)
mask = FDMOctree.rasterize(layer.wires, grid)


def cell_at(x, y):
    return mask[int((y - grid.y0) / grid.cell), int((x - grid.x0) / grid.cell)]


assert cell_at(-4, -4) and not cell_at(0, 0) and not cell_at(-5.6, 0)  # ring, hole, outside
covered = mask.sum() * grid.cell ** 2
assert 84 <= covered < 84 + 2 * (40 + 16) * grid.cell, covered  # conservative: at most a cell more along the contours
thin = FDMSlicer.Layer(0.2, 0.2, [Part.makePolygon([V(0, 0, 0.1), V(10, 0, 0.1), V(10, 0.05, 0.1), V(0, 0.05, 0.1), V(0, 0, 0.1)])])
assert FDMOctree.rasterize(thin.wires, FDMOctree.make_grid([thin], 0.25)).sum() >= 40  # 0.05 mm wall not lost


def shapes_plate(name, *shapes):
    doc = FreeCAD.newDocument(name)
    job = FDMJob.get_or_create_job(doc)
    obj = doc.addObject("Part::Feature", "Model")
    shape = shapes[0]
    for s in shapes[1:]:
        shape = shape.fuse(s)
    obj.Shape = shape.removeSplitter()
    doc.recompute()
    FDMJob.add_model(FDMJob.plates(job)[0], obj)
    return doc, FDMJob.plates(job)[0]


process = Process()
process.support.support_threshold_angle = 30

# cube: nothing overhangs, no bridges
doc, plate = shapes_plate("FDMCube", Part.makeBox(10, 10, 4))
try:
    layers = FDMSlicer.slice_process(plate, process)
    assert all(l.overhang is None and not l.bridges for l in layers)
finally:
    FreeCAD.closeDocument(doc.Name)

# two pillars with a slab on top: the slab's first layer bridges the gap along X
doc, plate = shapes_plate("FDMBridge", Part.makeBox(5, 10, 4), Part.makeBox(5, 10, 4, V(15, 0, 0)),
                          Part.makeBox(20, 10, 2, V(0, 0, 4)))
try:
    layers = FDMSlicer.slice_process(plate, process)
    first_slab = layers[20]
    assert len(first_slab.bridges) == 1, first_slab.bridges
    face, angle = first_slab.bridges[0]
    assert angle == 0.0 and face.BoundBox.XLength > 9, (angle, face.BoundBox)
    assert first_slab.overhang is None  # the bridge carries itself
    assert any(kind == "bridge" for _, kind in first_slab.paths)
    assert not layers[21].bridges  # the next layer rests on the bridge
finally:
    FreeCAD.closeDocument(doc.Name)

# mushroom: thin stem, wide cap; the cap's first layer overhangs all around, no bridge
doc, plate = shapes_plate("FDMMushroom", Part.makeCylinder(3, 4), Part.makeCylinder(10, 2, V(0, 0, 4)))
try:
    layers = FDMSlicer.slice_process(plate, process)
    cap = layers[20]
    assert cap.overhang is not None and not cap.bridges, cap.bridges
    assert 250 < cap.overhang.Area < 330, cap.overhang.Area  # ring 314 - 28 = 286, cells add a little
    assert layers[21].overhang is None
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_slicer overhangs: ok")

# --- stage 6: support ---
doc, plate = shapes_plate("FDMSupport", Part.makeCylinder(3, 4), Part.makeCylinder(10, 2, V(0, 0, 4)))
try:
    process = Process()
    process.support.enable_support = False
    assert all(l.support is None for l in FDMSlicer.slice_process(plate, process))  # switched off
    process.support.enable_support = True
    layers = FDMSlicer.slice_process(plate, process)
    assert layers[19].support is None  # one empty layer below the cap (top gap)
    for i in (0, 10, 18):  # ring around the stem down to the plate
        s = layers[i].support
        assert s is not None and 230 < s.Area < 300, (i, s and s.Area)
        assert len(s.Faces) == 1 and len(s.Faces[0].Wires) == 2  # ring: outer edge and hole for the stem
        hole = min(s.Faces[0].Wires, key=lambda w: w.BoundBox.XLength)
        assert hole.BoundBox.XLength > 2 * (3 + FDMSlicer.SUPPORT_XY_GAP) - 0.05, hole.BoundBox  # gap to the stem
        assert any(kind == "support" for _, kind in layers[i].paths)
    assert all(l.support is None for l in layers[20:])  # nothing above the overhang
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_slicer support: ok")

# --- stage 7: skirt, brim, ironing ---
doc, plate = shapes_plate("FDMExtras", Part.makeBox(10, 10, 2))
try:
    process = Process()
    process.others.brim_type = "outer_only"
    process.others.brim_width = 2.0
    process.others.skirt_loops = 2
    process.quality.ironing_type = "top"
    width = process.quality.initial_layer_line_width
    layers = FDMSlicer.slice_process(plate, process)
    brim = [w for w, kind in layers[0].pre if kind == "brim"]
    skirt = [w for w, kind in layers[0].pre if kind == "skirt"]
    assert len(brim) == round(2.0 / width), len(brim)  # 4 loops
    assert abs(min(w.BoundBox.XLength for w in brim) - (10 + width)) < 1e-3  # first loop touches the model
    assert len(skirt) == 2
    # skirt starts SKIRT_DISTANCE beyond the last brim loop
    gap = (min(w.BoundBox.XLength for w in skirt) - max(w.BoundBox.XLength for w in brim)) / 2
    assert abs(gap - width - FDMSlicer.SKIRT_DISTANCE) < 1e-3, gap  # centre to centre = gap between edges + one line
    assert not any(l.pre for l in layers[1:])  # only the first layer
    # only the last layer has a top surface; it gets ironing passes 0.1 mm apart
    assert layers[-1].top is not None and all(l.top is None for l in layers[:-1])
    ironing = [w for w, kind in layers[-1].paths if kind == "ironing"]
    assert ironing and sum(w.Length for w in ironing) * FDMSlicer.IRONING_SPACING / layers[-1].top.Area > 0.8
    assert layers[-1].paths[-1][1] == "ironing"  # ironing last
finally:
    FreeCAD.closeDocument(doc.Name)

print("test_slicer extras: ok")

# --- contour simplification ---
import numpy as np
angles = np.linspace(0, 2 * math.pi, 2000, endpoint=False)
circle = np.column_stack([10 * np.cos(angles), 10 * np.sin(angles)])
simple = FDMSlicer.simplify_ring(circle, 0.0125)
assert 50 < len(simple) < 300, len(simple)  # far fewer points ...
mid = (simple + np.roll(simple, -1, axis=0)) / 2  # ... and every chord stays within the tolerance
assert np.all(10 - np.hypot(mid[:, 0], mid[:, 1]) <= 0.0125 + 1e-9)
square_pts = np.array([[0, 0], [5, 0], [10, 0], [10, 10], [0, 10]], float)
assert len(FDMSlicer.simplify_ring(square_pts, 0.01)) == 4  # point on a straight edge goes
print("test_slicer simplify: ok")

# slivers: dropped from a final region, kept (no slow face.Area) in results that feed the next boolean
plate_face = Part.Face(square(5))
sliver = Part.Face(Part.makePolygon([V(10, 0, 0.1), V(20, 0, 0.1), V(20, 0.0005, 0.1), V(10, 0.0005, 0.1), V(10, 0, 0.1)]))
both = Part.Compound([plate_face, sliver])
assert len(FDMSlicer._faces(both).Faces) == 1 and len(FDMSlicer._faces(both, clean=False).Faces) == 2
assert FDMSlicer._faces(Part.Compound([]), clean=False) is None and FDMSlicer._faces(None) is None
print("test_slicer slivers: ok")

# --- mask to region: area must equal the cell count, also for tricky shapes ---
g = FDMOctree.Grid(0.0, 0.0, 0.5, 12, 12)
m = np.zeros((12, 12), bool)
m[1:11, 1:11] = True   # square ...
m[3:9, 3:9] = False    # ... with a hole ...
m[5:7, 5:7] = True     # ... and an island in the hole
m[0, 0] = True         # cell touching the square only at a corner
hole_at_corner = np.array([[1, 1, 1], [1, 0, 1], [0, 1, 1]], bool)  # hole touches the outside at one corner
diagonal = np.array([[1, 1, 0, 1], [1, 0, 1, 1]], bool)  # two islands touching at one corner
randoms = [np.random.default_rng(seed).random((12, 12)) > 0.5 for seed in range(20)]  # Path.Area was wrong on most
for mask in [m, hole_at_corner, diagonal] + randoms:
    reg = FDMOctree.mask_to_region(mask, g, 0.0)
    # shared corners are cut off by PINCH (about 1e-5 mm² each); a lost or filled cell would be 0.25
    assert abs(reg.Area - mask.sum() * 0.25) < 1e-3, (reg.Area, mask.sum() * 0.25)
print("test_slicer mask regions: ok")

# --- cut exactly through a flat face (a step at 8.5 mm, a layer middle): contours stay closed ---
import MeshPart
import Part
step = Part.makeCylinder(10, 8.5).fuse(Part.makeCylinder(5, 3, FreeCAD.Vector(0, 0, 8.5))).removeSplitter()
mesh = MeshPart.meshFromShape(Shape=step, LinearDeflection=0.01, AngularDeflection=0.3)
cut = mesh.crossSections([((0, 0, 8.5), (0, 0, 1))], 1e-6, True)[0]
assert any(p[0].distanceToPoint(p[-1]) > FDMSlicer.CLOSE_TOLERANCE for p in cut)  # the plain cut is broken
wires, rings = FDMSlicer.contours(mesh, 8.5)
reg = FDMSlicer.region(wires)
assert reg is not None and reg.Area > 75, [len(r) for r in rings]  # 314 or 78 mm² (either side), not empty
assert all(abs(w.BoundBox.ZMin - 8.5) < 1e-9 for w in wires)  # contours stay at the asked height
print("test_slicer flat face cut: ok")

# --- a cut whose outer loop runs round twice (Benchy chimney step): cut again, the hole stays open ---
tube = Part.makeCylinder(10, 10).cut(Part.makeCylinder(4, 10))
mesh = MeshPart.meshFromShape(Shape=tube, LinearDeflection=0.01, AngularDeflection=0.3)
cut = mesh.crossSections([((0, 0, 5), (0, 0, 1))], 1e-6, True)[0]
outer = max(cut, key=lambda p: max(q.x for q in p))
twice = [outer[:-1] + outer if p is outer else p for p in cut]
assert FDMSlicer.region(FDMSlicer.contours(mesh, 5, cut)[0]).Faces[0].Wires.__len__() == 2  # plain cut: hole
wires, rings = FDMSlicer.contours(mesh, 5, twice)
reg = FDMSlicer.region(wires)
assert len(reg.Faces) == 1 and len(reg.Faces[0].Wires) == 2, [len(r) for r in rings]
assert abs(reg.Area - math.pi * (100 - 16)) < 1, reg.Area
# when every cut runs round twice, one round of it is kept
xy = np.array([(1, 0), (0, 1), (-1, 0), (0, -1)] * 2, dtype=float)
assert len(FDMSlicer._first_round(xy)) == 4 and len(FDMSlicer._first_round(xy[:4])) == 4
print("test_slicer double round cut: ok")
