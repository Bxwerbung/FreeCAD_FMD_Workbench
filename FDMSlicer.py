"""Slicer stage 1: cut the models of a build plate into layers of closed contours.

One path for all models: shapes are tessellated finely, then every model is sliced as a mesh.
Plan and later stages: docs/slicer_pipeline.md.
"""
import math
from dataclasses import dataclass, field

import FreeCAD
import Mesh

import FDMJob

MESH_DEFLECTION = 0.01  # mm; shapes are tessellated this finely before slicing, below printer accuracy
# rad; the linear deflection already bounds the error, a fine angle only adds triangles on small rounds
# (Benchy: 0.1 gave 440k triangles, 0.3 gives 76k, slicing about 3 times faster)
MESH_ANGLE = 0.3
CLOSE_TOLERANCE = 1e-3  # mm; a polyline whose ends are this close counts as closed
CUT_SHIFT = 1e-3  # mm; a cut through a flat face is redone this much higher or lower (far below printing)
RASTER_MEMORY = 200_000_000  # bytes; voxel rasters of all layers are kept when they fit (two bool rasters a layer)
RESOLUTION = 0.0125  # mm; contours are simplified to this deviation (OrcaSlicer's "resolution" default)


class SliceError(Exception):
    """Slicing is not possible; the message is for the user."""


@dataclass
class Layer:
    z: float           # top of the layer, where the nozzle prints
    height: float      # layer thickness
    wires: list = field(default_factory=list)  # closed Part.Wire contours (outer boundaries and holes)
    rings: list = field(default_factory=list)  # the same contours as (n, 2) numpy point arrays (fast rasters)
    walls: list = field(default_factory=list)  # walls[k] = wires of wall loop k; walls[0] is the outer wall
    inner: object = None  # Part face(s) left inside the walls, for infill and skins (stage 4); None = empty
    solid: object = None   # part of inner printed solid (top and bottom skins)
    sparse: object = None  # part of inner printed with the sparse infill pattern
    paths: list = field(default_factory=list)  # (wire, kind) printed after the walls; kind names the speed
    overhang: object = None  # region that needs support below it (stage 5, used by stage 6)
    bridges: list = field(default_factory=list)  # (region, print angle) spanning a gap (stage 5)
    support: object = None  # support region printed in this layer (stage 6)
    top: object = None  # part of inner with nothing above it: the visible top surface (ironing)
    pre: list = field(default_factory=list)  # (wire, kind) printed before the walls: skirt, brim (stage 7)
    custom: list = field(default_factory=list)  # (face, density %, pattern): sparse regions with own settings
    same: int = None  # index of an earlier layer with the same contours whose inner and walls this one reuses
    outline: object = None  # region(wires), built once by outline() for the later stages; None = not built yet
    wall: object = None  # _Lazy region(wires), shared by the stage copies: outline() and the islands a
    # click on the wall band of the cut view selects
    wall_counts: dict = field(default_factory=dict)  # island index in outline() -> own wall count (edit stage)
    no_wall: object = None  # part of the wall band that gets no walls (edit stage, set_no_wall)
    empty: object = None  # part of inner left unprinted by hand (edit stage); kept so it can be clicked again
    nozzle: int = 1  # first nozzle used on the plate: prints everything that is in none of the parts
    # nozzle -> Layer with the wires and rings of its models; only when the plate uses several nozzles. wires and
    # rings above are then the outline of all of them together: skins, overhangs and support do not see the colors,
    # inner area and walls are made per part. Shared by the stage copies, never changed after slice_plate.
    parts: dict = field(default_factory=dict)
    tools: list = field(default_factory=list)  # nozzles in print order (FDMTower); empty: only self.nozzle
    tower: list = field(default_factory=list)  # (wire, nozzle, purge after a change?) of the prime tower (FDMTower)
    thin: list = field(default_factory=list)  # nozzles whose part here is too narrow for a wall (make_walls)


def layer_tops(top, layer_height, first_layer_height):
    """Top Z of every layer from the plate up to top (model height); the last layer may stick out a little."""
    count = 1 + max(0, math.ceil((top - first_layer_height) / layer_height - 1e-6))
    return [first_layer_height + i * layer_height for i in range(count)]


def world_mesh(link):
    """Model of a plate link as a mesh in world coordinates (link placement applied)."""
    source = link.LinkedObject
    if hasattr(source, "Mesh"):
        mesh = source.Mesh.copy()
        mesh.Placement = link.Placement  # the link's placement replaces the original's
        return Mesh.Mesh(mesh.Topology)  # Topology has the placed points; drop the placement
    import MeshPart
    import Part
    return MeshPart.meshFromShape(Shape=Part.getShape(link), LinearDeflection=MESH_DEFLECTION,
                                  AngularDeflection=MESH_ANGLE)


FACE_OUT = 0.1  # mm a face_body sticks out of its model, so no slivers of the model's color stay on the surface


def face_body(face, depth):
    """Closed mesh of the layer under a (placed) face, depth mm into the model: the triangles of the face moved along
    the normals of their corners. Not makeOffsetShape: that fails on spheres, so on every rounded corner."""
    import MeshPart
    import numpy as np
    points, triangles = MeshPart.meshFromShape(Shape=face, LinearDeflection=MESH_DEFLECTION,
                                               AngularDeflection=MESH_ANGLE).Topology
    p, t = np.array([tuple(v) for v in points]), np.array(triangles)
    across = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
    normals = np.zeros_like(p)
    for k in range(3):
        np.add.at(normals, t[:, k], across)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    edges = {(a, b) for tri in t.tolist() for a, b in zip(tri, tri[1:] + tri[:1])}
    rim = [(a, b) for a, b in edges if (b, a) not in edges]
    n = len(p)  # corners 0..n-1 outside, n..2n-1 inside
    facets = np.array(t.tolist() + (t[:, ::-1] + n).tolist()
                      + [f for a, b in rim for f in ((b, a, a + n), (b, a + n, b + n))])
    corners = np.vstack([p + FACE_OUT * normals, p - depth * normals])
    return Mesh.Mesh(corners[facets].reshape(-1, 3).tolist())


def _simplify(xy, tol):
    """Douglas-Peucker on an open polyline (n, 2): keeps the points needed to stay within tol."""
    import numpy as np
    keep = np.zeros(len(xy), dtype=bool)
    keep[[0, -1]] = True
    stack = [(0, len(xy) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        d = xy[b] - xy[a]
        rel = xy[a + 1:b] - xy[a]
        norm = math.hypot(d[0], d[1])
        dist = np.abs(d[0] * rel[:, 1] - d[1] * rel[:, 0]) / norm if norm > 0 else np.hypot(rel[:, 0], rel[:, 1])
        k = int(np.argmax(dist))
        if dist[k] > tol:
            k += a + 1
            keep[k] = True
            stack += [(a, k), (k, b)]
    return xy[keep]


def simplify_ring(xy, tol=RESOLUTION):
    """Closed ring (n, 2) without repeated end point, simplified to tol: split at the point farthest
    from the start, simplify both halves."""
    import numpy as np
    if len(xy) < 4:
        return xy
    far = int(np.argmax(np.hypot(*(xy - xy[0]).T)))
    first = _simplify(xy[:far + 1], tol)
    second = _simplify(np.vstack([xy[far:], xy[:1]]), tol)
    return np.vstack([first, second[1:-1]])


def _first_round(xy):
    """Points of a closed polyline up to where it comes back to its start; all of them if it never does."""
    import numpy as np
    back = np.flatnonzero(np.abs(xy[1:] - xy[0]).max(axis=1) < 1e-4)
    return xy[:back[0] + 1] if len(back) else xy


def contours(mesh, z, cut=None):
    """Closed contours of mesh in the plane at height z: (Part wires, (n, 2) point arrays).
    cut: mesh.crossSections result for z when already made (all layers in one call is much faster).
    Open polylines are dropped. A plane lying exactly in a flat face of the mesh cuts it into open pieces,
    or into a loop running round twice (a step in a chimney: Path.Area then fills the hole inside), so then
    the cut is redone a tiny bit higher or lower (the contours still go to z)."""
    import numpy as np
    import Part

    def bad(p):
        if len(p) < 3 or p[0].distanceToPoint(p[-1]) > CLOSE_TOLERANCE:
            return True
        xy = np.array([(q.x, q.y) for q in p[:-1]])
        return len(_first_round(xy)) < len(xy)

    best = None
    for dz in (0.0, CUT_SHIFT, -CUT_SHIFT):
        if dz or cut is None:
            cut = mesh.crossSections([((0, 0, z + dz), (0, 0, 1))], 1e-6, True)[0]
        count = sum(1 for p in cut if bad(p))
        if best is None or count < best[0]:
            best = (count, cut)
        if not count:
            break
    wires, rings = [], []
    for points in best[1]:
        if len(points) < 3 or points[0].distanceToPoint(points[-1]) > CLOSE_TOLERANCE:
            continue  # still open: the mesh has a hole here (not watertight)
        # still running round twice: one round of it; fewer points: every later step is faster
        ring = simplify_ring(_first_round(np.array([(p.x, p.y) for p in points[:-1]])))
        if len(ring) < 3:
            continue
        # mesh points are float32: put them exactly on z, or Path.Area treats the contour as non-planar
        flat = [FreeCAD.Vector(x, y, z) for x, y in ring]
        wires.append(Part.makePolygon(flat + flat[:1]))
        rings.append(ring)
    return wires, rings


def region(wires):
    """Face(s) enclosed by the contours; nesting decides what is a hole (and an island inside a hole)."""
    import Part
    import Path
    if not wires:
        return None
    # Path.Area nests the wires into faces with holes (Reorient) much faster than Part.makeFace
    area = Path.Area(Fill=1)
    area.add(Part.Compound(wires))
    return _faces(area.getShape())


def outline(layers, i):
    """region(layers[i].wires), built on first use and kept on the layer (exact skins, overhangs, support
    and brim all need it; Benchy exact: 9 s in find_overhangs_exact alone); a layer with the same
    contours (layer.same) shifts its source's outline up instead. After the pattern stage it is layer.wall,
    which the stage copies share, so it is made once per slicing."""
    layer = layers[i]
    if layer.wall is not None and not layer.parts:  # with parts layer.wall has a face per color, see islands
        return layer.wall.get()
    if layer.outline is None:
        source = layers[layer.same] if layer.same is not None else None
        if source is not None and source.outline is not None:
            layer.outline = source.outline.translated(_shift(source, layer))
        else:
            layer.outline = region(layer.wires)
    return layer.outline


def islands(layers, i):
    """Faces a wall count belongs to, numbered as in Layer.wall_counts: the islands of outline(), with several
    nozzles those of every part on its own."""
    layer = layers[i]
    return (layer.wall.get() if layer.parts and layer.wall is not None else outline(layers, i)).Faces


def _joined(shapes):
    """The faces of several regions as one region, without uniting them; None when empty."""
    import Part
    faces = [f for shape in shapes if shape is not None for f in shape.Faces]
    return Part.Compound(faces) if faces else None


MIN_FACE_AREA = 0.01  # mm²; far below one line width squared, nothing printable is lost


def _faces(shape, clean=True):
    """Area result as region: Area already returns faces for face input (Fill=Auto); rebuilding them with
    makeFace cost most of the slicing time. None when empty.
    Clipper leaves slivers of about zero area where two boundaries almost coincide; the cut view's
    triangulation fills them (an open hole drawn as solid), so they are dropped.
    clean=False keeps them: for results that only feed the next boolean, as face.Area is the slow part
    (Benchy exact: 10-18 s); the final region is cleaned."""
    import Part
    if shape is None or shape.isNull():
        return None
    if not clean:
        return shape if shape.Faces else None
    faces = [f for f in shape.Faces if abs(f.Area) >= MIN_FACE_AREA]
    if len(faces) == len(shape.Faces):
        return shape if faces else None
    return Part.Compound(faces) if faces else None


def _area(shape):
    import Path
    area = Path.Area()
    area.add(shape)
    return area


class _Lazy:
    """Value made on first get() and kept; shallow layer copies (FDMPipeline) share it, so the stages
    after the pattern compute it at most once."""

    def __init__(self, make):
        self.make, self.done, self.value = make, False, None

    def get(self):
        if not self.done:
            self.value, self.done = self.make(), True
        return self.value


def line_spacing(width, height):
    """Distance between the centres of two touching lines: they squeeze into each other by their round sides
    (Slic3r / OrcaSlicer spacing; FDMGcode.line_area gives them that cross-section)."""
    return width - height * (1 - math.pi / 4)


def _inner_offset(width, height, wall_loops):
    """How far the infill region starts inside the contour: outer wall centre at width / 2, the others one
    spacing further each, and half a spacing behind the last."""
    return width / 2 + (wall_loops - 0.5) * line_spacing(width, height)


def make_inner(layer, wall_loops, line_width):
    """layer.inner: what wall_loops walls at line_width leave free inside the contours, and layer.wall: the
    contour region, made on demand (pattern stage). A wall band as its own face (contours and inner
    boundaries in one Area) cost ~10 s on the Benchy plus its triangles; the cut view draws the band
    from the contours and the rim of layer.inner (FDMPlate._cut_layer)."""
    layer.wall = None
    if layer.parts:
        made = [make_inner(Layer(p.z, p.height, p.wires, p.rings), wall_loops, line_width) for p in layer.parts.values()]
        layer.inner = _joined(m.inner for m in made)
        layer.wall = _Lazy(lambda: _joined(m.wall.get() for m in made if m.wall is not None))
        return layer
    if not layer.wires or wall_loops < 1:
        layer.inner = region(layer.wires)
        layer.wall = _Lazy(lambda inner=layer.inner: inner) if layer.wires else None
        return layer
    import Part
    import Path
    area = Path.Area(Fill=1)
    area.add(Part.Compound(layer.wires))
    layer.inner = _faces(area.makeOffset(offset=-_inner_offset(line_width, layer.height, wall_loops)))
    layer.wall = _Lazy(lambda wires=layer.wires: region(wires))
    return layer


def make_walls(layer, wall_loops, line_width, inner=True):
    """Fill layer.walls with wall_loops inward loops at line_width and (inner) layer.inner with the rest.
    The first loop runs half a line width inside the contour, so the printed line ends on the contour."""
    if layer.parts:
        made = {n: make_walls(Layer(p.z, p.height, p.wires, p.rings), wall_loops, line_width, inner)
                for n, p in layer.parts.items()}
        layer.walls = _merge_loops(m.walls for m in made.values())
        layer.thin = [n for n, m in made.items() if wall_loops > 0 and not m.walls]
        if inner:
            layer.inner = _joined(m.inner for m in made.values())
        return layer
    if not layer.wires or wall_loops < 1:
        layer.walls = []
        if inner:
            layer.inner = region(layer.wires)
        return layer
    import numpy as np
    import Part
    import Path
    import FDMOctree
    # offsets straight from the contours: the same loops as from region()'s faces in half the time
    area = Path.Area(Fill=1)
    area.add(Part.Compound(layer.wires))
    spacing = line_spacing(line_width, layer.height)
    loops = area.makeOffset(offset=-line_width / 2, extra_pass=wall_loops - 1, stepover=-spacing)
    # sort the loops by their distance to the contour: loop k runs line_width / 2 + k spacings inside;
    # the outer wall (k = 0) gets its own speed in the G-code
    segs = FDMOctree.segments_of(layer.wires, layer.rings or None)
    a, d = segs[:, :2], segs[:, 2:] - segs[:, :2]
    length2 = np.maximum((d * d).sum(axis=1), 1e-12)
    layer.walls = [[] for _ in range(wall_loops)]
    for wire in loops.Wires:
        start = wire.discretize(Number=2)[0]  # wire.Vertexes wraps all ~300 vertices of a layer: 4x slower
        p = np.array([start.x, start.y])
        t = np.clip(((p - a) * d).sum(axis=1) / length2, 0, 1)
        dist = np.hypot(*(a + t[:, None] * d - p).T).min()
        layer.walls[min(wall_loops - 1, max(0, round((dist - line_width / 2) / spacing)))].append(wire)
    layer.walls = [loop for loop in layer.walls if loop]  # thin parts: inner loops may vanish
    if inner:
        layer.inner = _faces(area.makeOffset(offset=-_inner_offset(line_width, layer.height, wall_loops)))  # what the walls leave free
    return layer


def _merge_loops(parts):
    """Wall loops of separate pieces as one list: loop k holds the loops k of all pieces."""
    walls = []
    for part in parts:
        walls += [[] for _ in range(len(part) - len(walls))]
        for k, loop in enumerate(part):
            walls[k] += loop
    return walls


class _Progress:
    """FreeCAD's own progress bar (status bar in the GUI, console in freecadcmd) for one stage."""

    def __init__(self, key, steps):
        from FDMi18n import tr
        self.bar = FreeCAD.Base.ProgressIndicator()
        self.bar.start(tr("progress.slicing", stage=tr(key)), max(int(steps), 1))

    def tick(self):
        self.bar.next()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.bar.stop()


def _none():
    pass


def slice_plate(plate, quality, tick=_none):
    """All layers of the models on plate; quality is the process's Quality section (layer heights)."""
    links = FDMJob.plate_links(plate)
    if not links:
        return []
    nozzles = [FDMJob.nozzle(link) for link in links]
    faces = [_face_bodies(link) for link in links]
    bodies = [world_mesh(link) for link in links]
    mesh = Mesh.Mesh()
    for body in bodies:
        mesh.addMesh(body)
    first = quality.initial_layer_print_height
    layers = []
    tops = layer_tops(mesh.BoundBox.ZMax, quality.layer_height, first)
    heights = [first if i == 0 else quality.layer_height for i in range(len(tops))]
    # cut in the middle of each layer: never exactly on a flat top or bottom face;
    # one crossSections call for all planes (Benchy: 1 s instead of 18 s for 240 single calls)
    mids = [top - height / 2 for top, height in zip(tops, heights)]
    planes = [((0, 0, z), (0, 0, 1)) for z in mids]
    if len(set(nozzles)) > 1 or any(faces):
        def cut_all(body):
            return body, body.crossSections(planes, 1e-6, True)

        models = [(n, cut_all(body), [(m, cut_all(b), name) for m, b, name in own])
                  for n, body, own in zip(nozzles, bodies, faces)]
        printed = set()  # names of the colored faces found in some layer
        for i, (top, height, z) in enumerate(zip(tops, heights, mids)):
            tick()
            regions = []
            for n, (body, cut), own in models:
                model = region(contours(body, z, cut[i])[0])
                regions.append((n, model))
                by_nozzle = {}
                for m, (b, c), name in own:
                    under = region(contours(b, z, c[i])[0])
                    if under is not None:
                        by_nozzle.setdefault(m, []).append((under, name))
                for m, found in by_nozzle.items():
                    color = _face_region([under for under, _ in found], model)
                    regions.append((m, color))
                    printed |= {name for under, name in found if name not in printed
                                and boolean(under, color, AREA_INTERSECTION) is not None}
            layers.append(_layer_of_parts(top, height, min(nozzles), regions))
        missing = [name for own in faces for _, _, name in own if name not in printed]
        if missing:
            from FDMi18n import tr
            FreeCAD.Console.PrintWarning("FDM: " + tr("msg.thin_face", faces=", ".join(missing)) + "\n")
        return layers
    cuts = mesh.crossSections(planes, 1e-6, True)
    for top, height, z, cut in zip(tops, heights, mids, cuts):
        tick()
        wires, rings = contours(mesh, z, cut)
        layers.append(Layer(top, height, wires, rings, nozzle=nozzles[0]))
    return layers


# mm; parts of different nozzles closer than twice this count as touching: two bodies sharing a curved face are
# tessellated and simplified on their own, so their contours differ by up to 2 * (MESH_DEFLECTION + RESOLUTION)
PART_GAP = 0.025


def _face_bodies(link):
    """[(nozzle, face_body, name for messages)] of the faces of a model that another nozzle prints."""
    # looked up here too: the original may have changed right before
    wanted = [f for f in FDMJob.located_faces(link) if f["nozzle"] != FDMJob.nozzle(link)]
    lost = sum("lost" in f for f in wanted)
    if lost:
        from FDMi18n import tr
        FreeCAD.Console.PrintWarning("FDM: " + tr("msg.faces_lost", model=link.Label, count=lost) + "\n")
    return [(f["nozzle"], face_body(FDMJob.face_shape(link, f["face"]), link.FaceDepth.Value), f"{link.Label} {f['face']}")
            for f in wanted if "lost" not in f]


FACE_MIN = 0.5  # mm; strips of a colored face narrower than this stay with the model: no wall would fit in


def _face_region(colors, model):
    """Area inside model of the regions colors (faces of one nozzle) without strips narrower than FACE_MIN, they
    would become holes in the print; corners stay sharp. Joined first: neighbours may be wide enough together."""
    color = None
    for c in colors:
        color = boolean(color, _grown(c, CUT_OVER, clean=False), AREA_UNION)
    color = boolean(color, model, AREA_INTERSECTION)
    wide = _grown(color, -FACE_MIN / 2)
    return boolean(_grown(wide, FACE_MIN), color, AREA_INTERSECTION)


# mm a part is grown before it is cut out of another: with edges exactly on each other Path.Area sometimes returns
# a hole touching the border and fills it again. Far below PART_GAP, so the two still count as touching.
CUT_OVER = 0.002


def _boxes_meet(a, b):
    """Bounding boxes of two regions (or wires) of one layer overlap in XY. Not BoundBox.intersect: it also compares Z, and
    flat boxes at the same height miss each other by a rounding error."""
    a, b = a.BoundBox, b.BoundBox
    return a.XMin < b.XMax and b.XMin < a.XMax and a.YMin < b.YMax and b.YMin < a.YMax


def _layer_of_parts(top, height, nozzle, bodies):
    """Layer of a plate with several nozzles; bodies: [(nozzle, region or None)] in the order of the models folder.
    Where bodies of different nozzles overlap, the later one gets the area."""
    z = top - height / 2
    regions = {}
    for n, face in bodies:
        if face is None:
            continue
        for other in [m for m in regions if m != n]:
            if regions[other] is not None and _boxes_meet(regions[other], face):
                regions[other] = boolean(regions[other], _grown(face, CUT_OVER, clean=False), AREA_DIFFERENCE)
        regions[n] = boolean(regions.get(n), face, AREA_UNION)
    layer = Layer(top, height, nozzle=nozzle)
    for n in sorted(regions):
        if regions[n] is not None:
            layer.parts[n] = Layer(top, height, *_contours_of(regions[n], z), nozzle=n)
    if len(layer.parts) == 1:
        part = next(iter(layer.parts.values()))
        layer.wires, layer.rings = part.wires, part.rings
    elif layer.parts:
        # closing (grow, shrink back) joins touching parts, else the gap between them would count as a side
        # of the model and get skins and overhangs
        grown = _grown(_joined(regions.values()), PART_GAP, clean=False)
        layer.wires, layer.rings = _contours_of(_grown(grown, -PART_GAP), z)
    return layer


def _contours_of(shape, z):
    """(wires, rings) of a region like contours() makes them: simplified polygons exactly at height z."""
    import numpy as np
    import Part
    wires, rings = [], []
    for wire in shape.Wires:
        points = wire.discretize(Deflection=RESOLUTION / 2)
        if points[0].distanceToPoint(points[-1]) < 1e-6:
            points.pop()
        ring = simplify_ring(np.array([(p.x, p.y) for p in points]))
        if len(ring) < 3:
            continue
        flat = [FreeCAD.Vector(x, y, z) for x, y in ring]
        wires.append(Part.makePolygon(flat + flat[:1]))
        rings.append(ring)
    return wires, rings


def nozzle_of(layer, wire, kind):
    """Nozzle that prints a path of layer: that of the part it runs in; support, skirt and brim (and anything
    outside the parts) get the first nozzle of the plate.
    shortcut: decided by the middle of the longest edge; infill only reaches into other parts with its ends."""
    import numpy as np
    if not layer.parts or kind in ("support", "skirt", "brim"):
        return layer.nozzle
    edge = max(wire.Edges, key=lambda e: e.Length)
    p = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
    for n, part in layer.parts.items():
        crossings = 0
        for a in part.rings:  # even-odd: holes are rings of their own
            b = np.roll(a, -1, axis=0)
            over = (a[:, 1] > p.y) != (b[:, 1] > p.y)
            a, b = a[over], b[over]
            crossings += int((a[:, 0] + (p.y - a[:, 1]) / (b[:, 1] - a[:, 1]) * (b[:, 0] - a[:, 0]) > p.x).sum())
        if crossings % 2:
            return n
    return layer.nozzle


def slice_process(plate, process, voxel=True):
    """Full pipeline for plate with a process profile; each stage adds to the layers.
    voxel: skins and overhangs on the voxel raster (fast) or exact with Area booleans (see cut_analyse)."""
    return path_stage(cut_stage(plate, process, voxel), process)


def _widths(layers, process):
    return [process.quality.initial_layer_line_width if i == 0 else process.quality.line_width
            for i in range(len(layers))]


def cut_layers(plate, process):
    """Contours of all layers (first fine stage, see FDMPipeline.STAGES)."""
    links = FDMJob.plate_links(plate)
    height = max((FDMJob._bound_box(link).ZMax for link in links), default=0)
    with _Progress("progress.layers", height / process.quality.layer_height + 1) as bar:
        return slice_plate(plate, process.quality, bar.tick)


def _shift(below, layer):
    """Vector from the cut height of layer below to that of layer."""
    return FreeCAD.Vector(0, 0, (layer.z - layer.height / 2) - (below.z - below.height / 2))


def cut_inner(layers, process):
    """Inner area of all layers (pattern stage); a layer with the same contours (within SAME_CONTOUR) as the
    one its predecessor took its inner area from reuses it, shifted up: a prismatic part computes it once.
    Compared with that source layer, not the one below, so a slow taper cannot drift away step by step."""
    widths = _widths(layers, process)
    with _Progress("progress.inner", len(layers)) as bar:
        for i, (layer, width) in enumerate(zip(layers, widths)):
            bar.tick()
            layer.same = None
            if i:
                j = layers[i - 1].same if layers[i - 1].same is not None else i - 1
                source = layers[j]
                if widths[j] == width and _same_contours(layer, source):
                    shift = _shift(source, layer)
                    layer.inner = None if source.inner is None else source.inner.translated(shift)
                    layer.wall = None if source.wall is None else \
                        _Lazy(lambda band=source.wall, shift=shift: _moved(band.get(), shift))
                    layer.same = j
                    continue
            make_inner(layer, process.strength.wall_loops, width)
    return layers


def _same_contours(a, b):
    """Layers a and b have the same contours (within SAME_CONTOUR), also those of every nozzle."""
    return bool(a.rings) and len(a.rings) == len(b.rings) and _close_rings(a.rings, b.rings) \
        and _close_rings(b.rings, a.rings) and a.parts.keys() == b.parts.keys() \
        and all(_same_contours(part, b.parts[n]) for n, part in a.parts.items())


def _moved(shape, shift):
    return None if shape is None else shape.translated(shift)


def cut_walls(layers, process, only=None):
    """Wall loops of all layers (only: of these layer indices, the others keep theirs), after the pattern is
    edited; a layer with the same contours (cut_inner) takes its source's loops shifted up, unless one of
    them has islands with their own wall count (wall_counts)."""
    widths = _widths(layers, process)
    with _Progress("progress.walls", len(layers)) as bar:
        for i, (layer, width) in enumerate(zip(layers, widths)):
            bar.tick()
            if only is not None and i not in only:
                continue
            if layer.wall_counts:
                _island_walls(layers, i, process.strength.wall_loops, width)
            elif layer.same is not None and layer.no_wall is None and not layers[layer.same].wall_counts \
                    and layers[layer.same].no_wall is None:
                source = layers[layer.same]
                layer.walls = [[w.translated(_shift(source, layer)) for w in loop] for loop in source.walls]
            else:
                make_walls(layer, process.strength.wall_loops, width, inner=False)
            if layer.no_wall is not None:
                _clip_walls(layer, width)
    _warn_thin(layers)
    return layers


def _warn_thin(layers):
    """Tell which colors are too narrow for a wall somewhere and are missing there."""
    from FDMi18n import tr
    first = {}
    for layer in layers:
        for n in layer.thin:
            first.setdefault(n, layer.z)
    for n, z in first.items():
        FreeCAD.Console.PrintWarning("FDM: " + tr("msg.thin_part", i=n, z=f"{z:.2f}") + "\n")


def _clip_walls(layer, width):
    """Cut the wall loops where layer.no_wall is; what is left of a cut loop are open wires. The lines end half a
    width before the area, so their round ends touch the infill there. Loops it does not reach stay as they are."""
    import Part
    grown = _grown(layer.no_wall, width / 2)
    walls = []
    for loop in layer.walls:
        kept = []
        for wire in loop:
            face = _at(grown, wire.BoundBox.ZMin)
            if not _boxes_meet(wire, face):
                kept.append(wire)
                continue
            rest = wire.cut(face)  # OCC keeps the arcs; Path.Area would treat the loop as a filled polygon
            if abs(rest.Length - wire.Length) < 1e-6:
                kept.append(wire)
                continue
            pieces = [Part.Wire(edges) for edges in Part.sortEdges(rest.Edges)] if rest.Edges else []
            kept += [w for w in pieces if w.Length >= width]  # shorter ones are only a blob
        walls.append(kept)
    while walls and not walls[-1]:
        walls.pop()
    layer.walls = walls  # an emptied outer loop keeps its place: walls[0] is the outer wall


def _island_walls(layers, i, wall_loops, width):
    """Wall loops of layer i island by island: the islands of wall_counts with their own count, the others
    together with wall_loops; every island keeps closed loops."""
    layer = layers[i]
    faces = islands(layers, i)
    if layer.parts:  # one by one: together, touching islands of two nozzles would become one
        groups = [(f.Wires, layer.wall_counts.get(k, wall_loops)) for k, f in enumerate(faces)]
    else:
        groups = [([w for k, f in enumerate(faces) if k not in layer.wall_counts for w in f.Wires], wall_loops)]
        groups += [(faces[k].Wires, n) for k, n in layer.wall_counts.items() if k < len(faces)]
    layer.walls = _merge_loops(make_walls(Layer(layer.z, layer.height, wires), n, width, inner=False).walls
                               for wires, n in groups)


def _cut_out(layer, face):
    """Take face out of every infill region of layer."""
    for kind in ("sparse", "solid", "top", "empty"):
        setattr(layer, kind, boolean(getattr(layer, kind), face, AREA_DIFFERENCE))
    layer.custom = [(f, d, p) for f, d, p in ((boolean(f, face, AREA_DIFFERENCE), d, p) for f, d, p in layer.custom)
                    if f is not None]
    layer.bridges = [(f, a) for f, a in ((boolean(f, face, AREA_DIFFERENCE), a) for f, a in layer.bridges)
                     if f is not None]


def set_wall_count(layers, i, point, n, width):
    """Island of layer i that contains point gets n walls: its inner area and the infill regions
    follow. What fewer walls leave free becomes solid infill; what more walls take is cut out of every region."""
    layer = layers[i]
    faces = islands(layers, i)
    k = next((k for k, f in enumerate(faces)
              if f.isInside(FreeCAD.Vector(point[0], point[1], f.BoundBox.ZMin), 1e-4, True)), None)
    if k is None:
        return
    island = faces[k]
    new_inner = make_inner(Layer(layer.z, layer.height, island.Wires), n, width).inner
    old_inner = boolean(layer.inner, island, AREA_INTERSECTION)
    taken, freed = boolean(old_inner, new_inner, AREA_DIFFERENCE), boolean(new_inner, old_inner, AREA_DIFFERENCE)
    if taken is not None:
        _cut_out(layer, taken)
    layer.solid = boolean(layer.solid, freed, AREA_UNION)
    layer.inner = boolean(boolean(layer.inner, island, AREA_DIFFERENCE), new_inner, AREA_UNION)
    layer.wall_counts = {**layer.wall_counts, k: n}  # a new dict: the stage before keeps its own


def set_no_wall(layers, i, face):
    """The part of layer i's wall band inside face gets no walls and becomes solid infill; the rest of face is
    ignored. Call it after set_wall_count, which takes the inner area for closed walls around the island."""
    layer = layers[i]
    island = outline(layers, i)
    if island is None or face is None:
        return
    band = boolean(island, layer.inner, AREA_DIFFERENCE)
    free = boolean(band, _at(face, island.BoundBox.ZMin), AREA_INTERSECTION)
    if free is None:
        return
    layer.no_wall = boolean(layer.no_wall, free, AREA_UNION)
    layer.solid = boolean(layer.solid, free, AREA_UNION)
    layer.inner = boolean(layer.inner, free, AREA_UNION)


def cut_analyse(layers, process, voxel=True):
    """Skins and overhangs/bridges: from the voxel rasters (voxel, fast) or exact with Area booleans."""
    import FDMOctree
    if not voxel:
        # voxels only as a pre-filter: layers they show fully covered need no Area boolean
        rasters = FDMOctree.Rasters(layers, process.quality.line_width / 2,
                                    keep=process.strength.top_shell_layers + process.strength.bottom_shell_layers + 4)
        with _Progress("progress.skins", len(layers)) as bar:
            split_infill_exact(layers, process.strength.top_shell_layers, process.strength.bottom_shell_layers,
                               bar.tick, rasters)
        with _Progress("progress.overhangs", len(layers)) as bar:
            find_overhangs_exact(layers, process.support.support_threshold_angle, process.quality.line_width,
                                 bar.tick)
        return layers
    # voxels of half a line width: finer than anything the nozzle can print separately
    rasters = FDMOctree.Rasters(layers, process.quality.line_width / 2,
                                keep=process.strength.top_shell_layers + process.strength.bottom_shell_layers + 4)
    grid = rasters.grid
    if grid is not None and 2 * grid.nx * grid.ny * len(layers) <= RASTER_MEMORY:
        rasters.keep = len(layers)  # all fit: the overhang pass reuses the skin pass's rasters
    with _Progress("progress.skins", len(layers)) as bar:
        split_infill(layers, process.strength.top_shell_layers, process.strength.bottom_shell_layers, rasters, bar.tick)
    with _Progress("progress.overhangs", len(layers)) as bar:
        find_overhangs(layers, process.support.support_threshold_angle, rasters, bar.tick)
    return layers


def cut_stage(plate, process, voxel=True):
    """Contours and pattern of all layers: inner area, skins and overhangs/bridges ("Boolean pattern" view).
    The wall loops follow in path_stage, after the pattern may have been edited."""
    return cut_analyse(cut_inner(cut_layers(plate, process), process), process, voxel)


def _plain(layer):
    """Infill of layer depends only on its inner area: all sparse, no skins, bridges or own settings."""
    return layer.inner is not None and layer.sparse is layer.inner and layer.solid is None \
        and not layer.bridges and not layer.custom and not layer.wall_counts


def path_infill(layers, process, only=None):
    """Infill of all layers (only: of these layer indices, the others keep their paths); a plain layer whose
    walls come from the same source as the plain layer two below (same angle) takes that layer's infill
    shifted up."""
    with _Progress("progress.infill", len(layers)) as bar:
        for i, (layer, width) in enumerate(zip(layers, _widths(layers, process))):
            bar.tick()
            if only is not None and i not in only:
                continue
            if i >= 2 and _plain(layer) and _plain(layers[i - 2]) and layer.same is not None \
                    and layer.same in (layers[i - 2].same, i - 2):
                shift = _shift(layers[i - 2], layer)
                layer.paths = [(w.translated(shift), kind) for w, kind in layers[i - 2].paths]
                continue
            make_infill(layer, i, process.strength, width)
    return layers


def path_support(layers, process):
    if process.support.enable_support:
        with _Progress("progress.support", len(layers)) as bar:
            make_support(layers, process.quality.line_width, bar.tick)
    return layers


def path_extras(layers, process, dimensions=None):
    """Skirt/brim, ironing and, with several nozzles, their order and the prime tower on a plate of dimensions
    (fdm_models.Dimensions, None: the default size)."""
    make_skirt_brim(layers, process.others, process.quality.initial_layer_line_width)
    make_ironing(layers, process.quality.ironing_type, process.quality.line_width)
    import FDMTower
    import fdm_models
    return FDMTower.add(layers, process, dimensions or fdm_models.Dimensions())


def path_stage(layers, process):
    """Walls, infill, support, skirt/brim and ironing on the layers of cut_stage; changes them in place."""
    return path_extras(path_support(path_infill(cut_walls(layers, process), process), process), process)


# --- stage 4: skins and infill ---

AREA_UNION, AREA_DIFFERENCE, AREA_INTERSECTION = 0, 1, 2
POCKET_ZIGZAG, POCKET_LINE, POCKET_GRID, POCKET_TRIANGLE = 1, 5, 6, 7
MIN_SPARSE_AREA = 15.0  # mm²; smaller sparse islands are printed solid (OrcaSlicer minimum_sparse_infill_area)
INFILL_WALL_OVERLAP = 0.15  # share of the line width the infill reaches into the walls (OrcaSlicer default)
# process.json pattern name -> (Path.Area pocket mode, angle alternates per layer)
# shortcut: gyroid, honeycomb, lightning, ... fall back to zigzag; add them as own generators when needed
PATTERNS = {"crosshatch": (POCKET_ZIGZAG, True), "zig-zag": (POCKET_ZIGZAG, True),
            "rectilinear": (POCKET_ZIGZAG, True), "line": (POCKET_LINE, True),
            "grid": (POCKET_GRID, False), "triangles": (POCKET_TRIANGLE, False)}
_line_factor = {}  # pocket mode -> line length x stepover / area, measured once


def boolean(a, b, op, clean=True):
    """2D boolean of two regions (faces or None) as a region; one pair per Area, chains give wrong results.
    clean: see _faces."""
    if a is None:
        return b if op == AREA_UNION else None
    if b is None:
        return None if op == AREA_INTERSECTION else a
    area = _area(a)
    area.add(b, op=op)
    return _faces(area.getShape(), clean)


def split_infill(layers, top_layers, bottom_layers, rasters, tick=_none):
    """Split every layer's inner area into solid (skins) and sparse infill.
    A spot is solid when one of the next top_layers above or bottom_layers below has no material there
    (OrcaSlicer: discover_vertical_shells); beyond the first and last layer there is none.
    Decided on the voxel rasters (an AND of the neighbours, 2 Area operations per layer instead of 9);
    strict rasters count contour cells as empty, so near a boundary the spot rather becomes solid."""
    import numpy as np
    import FDMOctree
    grid = rasters.grid
    root = [layer.same if layer.same is not None else k for k, layer in enumerate(layers)]  # walls source
    for i, layer in enumerate(layers):
        tick()
        layer.sparse = layer.solid = layer.top = None
        if layer.inner is None or grid is None:
            continue
        window = [i + k for k in range(1, top_layers + 1)] + [i - k for k in range(1, bottom_layers + 1)]
        if all(0 <= j < len(layers) and root[j] == root[i] for j in window + [i + 1]):
            layer.sparse = layer.inner  # the neighbours have the same contours (cut_inner): no skin, no top
            continue
        z = layer.z - layer.height / 2
        own = rasters.get(i)[1]
        covered = own.copy()
        for j in window:
            covered &= rasters.get(j)[1]
            if not covered.any():
                break
        # inner lies at least one wall (> a cell diagonal) inside the contour, so it is within the strict
        # raster: when the neighbours cover all of it, everything is sparse without any Area boolean
        if np.array_equal(covered, own):
            layer.sparse = layer.inner
        else:
            covered_region = FDMOctree.mask_wires(covered, grid, z, smooth=True)
            layer.sparse = boolean(layer.inner, covered_region, AREA_INTERSECTION)
            layer.solid = boolean(layer.inner, covered_region, AREA_DIFFERENCE)
        uncovered = own & ~rasters.get(i + 1)[1]  # nothing (surely) above: visible top; strict, as above
        if uncovered.any():
            layer.top = boolean(layer.inner, FDMOctree.mask_wires(uncovered, grid, z, smooth=True), AREA_INTERSECTION)
    return layers


SAME_CONTOUR = 0.05  # mm; contours this close count as equal (far below a wall, so inner is still covered)


def _close_rings(a, b, tol=SAME_CONTOUR):
    """Every point of the rings a lies within tol of the contour b. Mesh cuts of a straight part differ
    a little between layers (slanted triangles, another start point), so exact equality never holds."""
    import numpy as np
    import FDMOctree
    points = np.vstack(a)
    lo, hi = points.min(axis=0), points.max(axis=0)
    segs = FDMOctree.segments_of(None, b)
    s0, d = segs[:, :2], segs[:, 2:] - segs[:, :2]
    if np.abs(lo - segs[:, :2].min(axis=0)).max() > tol or np.abs(hi - segs[:, :2].max(axis=0)).max() > tol:
        return False  # cheap check first: the bounding boxes differ
    length2 = np.maximum((d * d).sum(axis=1), 1e-12)
    for chunk in np.array_split(points, max(1, len(points) * len(segs) // 1_000_000)):  # bounded memory
        rel = chunk[:, None, :] - s0[None]
        t = np.clip((rel * d[None]).sum(axis=2) / length2, 0, 1)
        dist2 = ((rel - t[..., None] * d[None]) ** 2).sum(axis=2).min(axis=1)
        if dist2.max() > tol * tol:
            return False
    return True


def split_infill_exact(layers, top_layers, bottom_layers, tick=_none, rasters=None):
    """split_infill without voxels: the neighbour layers' regions intersected with Area booleans.
    Exact at the contours, but up to top_layers + bottom_layers Area operations per layer (slow);
    neighbours with the same contours are skipped, so straight parts of a model cost almost nothing.
    rasters (FDMOctree.Rasters) skip the booleans of layers whose inner area only touches cells that are
    strictly inside every neighbour: then the neighbours cover all of it (no skin, no top).
    shortcut: the contour raster samples every half cell, so a neighbour cutting a cell corner by
    < a quarter cell (0.05 mm) can be missed; below SAME_CONTOUR, refine the sampling if that ever matters."""
    import numpy as np
    import FDMOctree
    def neighbour(j, z):  # outline made on first use: layers whose neighbours are all the same never need one
        return _at(outline(layers, j), z) if 0 <= j < len(layers) else None

    def same(i, j):
        """Layer j has the same contours as layer i, so it covers all of i's inner area."""
        a, b = layers[i].rings, layers[j].rings if 0 <= j < len(layers) else None
        return bool(a) and bool(b) and len(a) == len(b) and _close_rings(a, b) and _close_rings(b, a)

    for i, layer in enumerate(layers):
        tick()
        layer.sparse = layer.solid = layer.top = None
        if layer.inner is None:
            continue
        window = [i + k for k in range(1, top_layers + 1)] + [i - k for k in range(1, bottom_layers + 1)]
        others = [j for j in window + [i + 1] if not same(i, j)]
        if others and rasters is not None and rasters.grid is not None:
            # every cell inner touches; discretized, as the offset's arcs bulge beyond their end points
            rings = [np.array([(v.x, v.y) for v in w.discretize(Deflection=0.01)]) for w in layer.inner.Wires]
            cells = FDMOctree.rasterize(None, rasters.grid, rings)
            if not any((cells & ~rasters.get(j)[1]).any() for j in others):
                layer.sparse = layer.inner
                continue
        z = layer.z - layer.height / 2  # Area only combines coplanar shapes
        covered = layer.inner
        for j in window:
            if j not in others:
                continue
            covered = boolean(covered, neighbour(j, z), AREA_INTERSECTION, clean=False)
            if covered is None:
                break
        layer.sparse = covered if covered is layer.inner else _faces(covered)
        layer.solid = None if covered is layer.inner else boolean(layer.inner, covered, AREA_DIFFERENCE)
        if i + 1 in others:
            layer.top = boolean(layer.inner, neighbour(i + 1, z), AREA_DIFFERENCE)
    return layers


BRIDGE_PROBE = 0.5  # mm; strip beside a floating face that is checked for material below (exact bridges)


def _rect(x0, y0, x1, y1, z):
    import Part
    V = FreeCAD.Vector
    return Part.Face(Part.makePolygon([V(x0, y0, z), V(x1, y0, z), V(x1, y1, z), V(x0, y1, z), V(x0, y0, z)]))


def _bridge_angle_exact(face, below, z):
    """Print angle across the gap if face rests on below on two opposite sides of its bounding box, else None.
    Same rule as FDMOctree._bridge_angle (shortcut: bounding box sides only; enough for straight bridges)."""
    b, d = face.BoundBox, BRIDGE_PROBE

    def rests(x0, y0, x1, y1):
        return boolean(below, _rect(x0, y0, x1, y1, z), AREA_INTERSECTION) is not None

    left, right = rests(b.XMin - d, b.YMin, b.XMin, b.YMax), rests(b.XMax, b.YMin, b.XMax + d, b.YMax)
    front, back = rests(b.XMin, b.YMin - d, b.XMax, b.YMin), rests(b.XMin, b.YMax, b.XMax, b.YMax + d)
    if left and right and (not (front and back) or b.XLength <= b.YLength):
        return 0.0
    if front and back:
        return 90.0
    return None


def find_overhangs_exact(layers, threshold_angle, line_width, tick=_none):
    """find_overhangs without voxels: overhang = region minus the layer below grown by height / tan(angle);
    floating faces (nothing right below) resting on two opposite sides are bridges and need no support."""
    regions = [outline(layers, i) for i in range(len(layers))]
    for i, layer in enumerate(layers):
        tick()
        layer.overhang, layer.bridges = None, []
        if i == 0 or regions[i] is None:
            continue
        z = layer.z - layer.height / 2
        below = _at(regions[i - 1], z)
        reach = layer.height / math.tan(math.radians(max(threshold_angle, 1)))
        overhang = boolean(regions[i], _grown(below, reach, clean=False) if below is not None else None,
                           AREA_DIFFERENCE, clean=False)
        floating = boolean(regions[i], below, AREA_DIFFERENCE, clean=False)  # its slivers fail the area test below
        for face in floating.Faces if floating is not None else []:
            if face.Area < line_width ** 2:  # slivers along slanted walls, not a gap to bridge
                continue
            angle = _bridge_angle_exact(face, below, z) if below is not None else None
            if angle is None:
                continue
            overhang = boolean(overhang, face, AREA_DIFFERENCE, clean=False)
            inside = boolean(layer.inner, face, AREA_INTERSECTION)
            if inside is not None:
                layer.bridges.append((inside, angle))
        layer.overhang = _faces(overhang)
        _cut_bridges(layer)
    return layers


def _factor(mode):
    """Line length x stepover / area for a pocket mode, measured on a square (grid draws 2 directions, ...)."""
    if mode not in _line_factor:
        import Part
        V = FreeCAD.Vector
        size, step = 100.0, 5.0
        square = Part.Face(Part.makePolygon([V(0, 0, 0), V(size, 0, 0), V(size, size, 0), V(0, size, 0), V(0, 0, 0)]))
        lines = _area(square).makePocket(mode=mode, tool_radius=0.01, stepover=step, angle=45)
        _line_factor[mode] = lines.Length * step / (size * size)
    return _line_factor[mode]


def fill(face, mode, density, width, angle, height=0.0):
    """Toolpath wires filling face with lines of width at density (0..1); height: layer thickness, the lines
    then lie one line_spacing apart at 100 % (0: one width, for support and ironing)."""
    if face is None or density <= 0:
        return []
    stepover = _factor(mode) * (line_spacing(width, height) if height else width) / min(density, 1.0)
    lines = _area(face).makePocket(mode=mode, tool_radius=width / 2, stepover=stepover, angle=angle,
                                   extra_offset=-INFILL_WALL_OVERLAP * width)
    return list(lines.Wires)


def find_overhangs(layers, threshold_angle, rasters, tick=_none):
    """Stage 5: fill layer.overhang and layer.bridges from the voxel analysis (FDMOctree)."""
    import FDMOctree
    analysis = FDMOctree.analyse(layers, threshold_angle, rasters, tick)
    for layer, (overhang, bridges) in zip(layers, analysis):
        layer.overhang = overhang
        layer.bridges = []
        for region_, angle in bridges:
            face = boolean(layer.inner, region_, AREA_INTERSECTION)
            if face is not None:
                layer.bridges.append((face, angle))
        _cut_bridges(layer)
    return layers


def _cut_bridges(layer):
    """Take the bridges out of the solid and sparse regions, so the cut view shows each spot once
    (it drew both on top of each other) and a click picks one region."""
    for face, _ in layer.bridges:
        layer.solid = boolean(layer.solid, face, AREA_DIFFERENCE)
        layer.sparse = boolean(layer.sparse, face, AREA_DIFFERENCE)


def make_infill(layer, index, strength, width):
    """layer.paths for solid skins (100 %) and sparse infill, angles turning by 90° per layer."""
    import Part
    turn = 90 if index % 2 else 0
    mode, alternate = PATTERNS.get(strength.sparse_infill_pattern, (POCKET_ZIGZAG, True))
    sparse_angle = 45 + (turn if alternate else 0)
    layer.paths = []
    split = _part_splitter(layer)

    def add(kind, shape, mode, density, width, angle):
        for face in split(shape):
            if kind == "sparse_infill" and face is not None:  # OrcaSlicer: islands too small for a pattern get solid
                small = [f for f in face.Faces if f.Area < MIN_SPARSE_AREA]
                for f in small:
                    layer.paths += [(w, "solid_infill") for w in fill(f, POCKET_ZIGZAG, 1.0, width, 45 + turn, layer.height)]
                if small:
                    rest = [f for f in face.Faces if f.Area >= MIN_SPARSE_AREA]
                    face = Part.Compound(rest) if rest else None
            layer.paths += [(w, kind) for w in fill(face, mode, density, width, angle, layer.height)]

    for face, angle in layer.bridges:  # bridges first, straight across the gap (already cut out: _cut_bridges)
        add("bridge", face, POCKET_ZIGZAG, 1.0, width, angle)
    add("solid_infill", layer.solid, POCKET_ZIGZAG, 1.0, width, 45 + turn)
    add("sparse_infill", layer.sparse, mode, strength.sparse_infill_density / 100, width, sparse_angle)
    for face, density, pattern in layer.custom:  # region overrides (apply_overrides)
        mode, alternate = PATTERNS.get(pattern, (POCKET_ZIGZAG, True))
        add("sparse_infill", face, mode, density / 100, width, 45 + (turn if alternate else 0))
    return layer


def _part_splitter(layer):
    """Function that cuts an infill region of layer into one region per nozzle. Walls keep the regions of two nozzles
    apart, so it only has to cut where there are none: the area without walls, or no walls at all."""
    walled = layer.no_wall is None and layer.walls and 0 not in layer.wall_counts.values()
    if len(layer.parts) < 2 or walled:
        return lambda shape: [shape]
    parts = [region(part.wires) for part in layer.parts.values()]
    return lambda shape: [boolean(shape, part, AREA_INTERSECTION) for part in parts]


# --- region overrides: the user changes single regions of the cut view (FDMRegions) ---

INFILL_KINDS = ["sparse", "solid", "bridge", "empty"]  # infill regions can become one another, or be left out
OVERHANG_KINDS = ["overhang", "none"]         # an overhang can be told to need no support


def layer_regions(layer, walls=True):
    """Selectable regions of a cut layer: [(kind, face, extra)]; extra = print angle of a bridge,
    (density, pattern) of a sparse region with own settings, own wall count of a wall band, else None.
    A wall entry is a whole island (the infill regions lie on it; the cut view shows its rim). They come last and
    are slow to make the first time (region()); walls=False leaves them out."""
    out = []
    for kind in ("sparse", "solid", "empty"):
        shape = getattr(layer, kind)
        out += [(kind, f, None) for f in (shape.Faces if shape is not None else [])]
    out += [("sparse", f, (density, pattern)) for f, density, pattern in layer.custom]
    out += [("bridge", f, angle) for face, angle in layer.bridges for f in face.Faces]
    if layer.overhang is not None:
        out += [("overhang", f, None) for f in layer.overhang.Faces]
    band = layer.wall.get() if walls and layer.wall is not None else None
    out += [("wall", f, layer.wall_counts.get(k)) for k, f in enumerate(band.Faces if band is not None else [])]
    return out


def region_at(layer, x, y, kind):
    """Index in layer_regions of the region of kind that contains (x, y), else None."""
    for n, (k, face, _) in enumerate(layer_regions(layer)):
        if k == kind and face.isInside(FreeCAD.Vector(x, y, face.BoundBox.ZMin), 1e-4, True):
            return n
    return None


def apply_overrides(layers, overrides, process=None):
    """Change regions as the overrides say; each override is a dict with "layer", "point" [x, y], "from" (kind
    clicked) and optional "to" (last layer, when it applies to more layers than "layer"), "kind", "density", "pattern", "angle", or "walls" (own wall count of the island of
    a clicked wall band; needs process for the line width). Changes the layers in place.
    shortcut: an override whose point no longer lies in a region of its kind (geometry changed) is skipped."""
    widths = _widths(layers, process) if process is not None else None
    for o, i in [(o, i) for o in overrides for i in override_layers(layers, o)]:
        layer = layers[i]
        if o["from"] == "wall":
            if widths is not None and "walls" in o:
                set_wall_count(layers, i, o["point"], o["walls"], widths[i])
            continue
        n = region_at(layer, o["point"][0], o["point"][1], o["from"])
        if n is None:
            continue
        kind, face, extra = layer_regions(layer)[n]
        # take the region out of where it is now
        if kind == "bridge":
            layer.bridges = [(boolean(b, face, AREA_DIFFERENCE), a) for b, a in layer.bridges]
            layer.bridges = [(b, a) for b, a in layer.bridges if b is not None]
        elif kind == "sparse" and isinstance(extra, tuple):
            layer.custom = [c for c in layer.custom if c[0] is not face]
        else:
            setattr(layer, kind, boolean(getattr(layer, kind), face, AREA_DIFFERENCE))
        # and put it where the override wants it
        target = o.get("kind", kind)
        if target == "bridge":
            layer.bridges.append((face, o.get("angle", extra if kind == "bridge" else 0.0)))
        elif target == "sparse" and ("density" in o or "pattern" in o or isinstance(extra, tuple)):
            density, pattern = extra if isinstance(extra, tuple) else (None, None)
            layer.custom.append((face, o.get("density", density if density is not None else 15.0),
                                 o.get("pattern", pattern or "crosshatch")))
        elif target in ("sparse", "solid", "empty", "overhang"):
            setattr(layer, target, boolean(getattr(layer, target), face, AREA_UNION))
        # "none": an overhang left out, so no support grows under it
    return layers


def override_layers(layers, o):
    """Indices of the layers a region override ("layer" to "to") or a layer sketch ("z" [from, to]) applies to."""
    if "z" in o:  # by the middle of the layer, so a range drawn for other layer heights still fits
        return [i for i, layer in enumerate(layers) if o["z"][0] <= layer.z - layer.height / 2 <= o["z"][1]]
    return range(max(0, o["layer"]), min(len(layers), o.get("to", o["layer"]) + 1))


def apply_sketches(layers, sketches, process):
    """Layer sketches (FDMJob.sketch_regions) on top of the region overrides, in place. "no_wall" goes first, so
    the infill kinds can use the freed band; they only act inside the inner area, the walls stay closed there.
    "overhang" adds an area that gets support, "none" takes the overhang (and its support) away."""
    import Part
    for s in sorted(sketches, key=lambda s: s["kind"] != "no_wall"):
        shape = Part.Shape()
        shape.importBrepFromString(s["brep"])
        if shape.BoundBox.ZLength > 1e-6:
            FreeCAD.Console.PrintWarning(f"FDM: layer sketch {s['sketch']} is tilted, skipped\n")
            continue
        profile = region(shape.Wires)
        for i in override_layers(layers, s) if profile is not None else []:
            layer, kind = layers[i], s["kind"]
            face = _at(profile, layer.z - layer.height / 2)
            if kind == "no_wall":
                set_no_wall(layers, i, face)
            elif kind == "overhang":
                layer.overhang = boolean(layer.overhang, boolean(outline(layers, i), face, AREA_INTERSECTION), AREA_UNION)
            elif kind == "none":
                layer.overhang = boolean(layer.overhang, face, AREA_DIFFERENCE)
            else:
                _set_infill(layer, boolean(layer.inner, face, AREA_INTERSECTION), s, process.strength)
    return layers


def _set_infill(layer, part, s, strength):
    """Make part (inside layer.inner) the infill kind of sketch s: sparse, solid, bridge or empty."""
    if part is None:
        return
    top = layer.top
    _cut_out(layer, part)
    if s["kind"] == "solid":
        layer.top = top  # still a smooth top surface to iron
        layer.solid = boolean(layer.solid, part, AREA_UNION)
    elif s["kind"] == "empty":
        layer.empty = boolean(layer.empty, part, AREA_UNION)
    elif s["kind"] == "bridge":
        layer.bridges.append((part, s["angle"]))
    elif s["kind"] == "sparse" and abs(s["density"] - strength.sparse_infill_density) > 1e-6:
        layer.custom.append((part, s["density"], strength.sparse_infill_pattern))
    elif s["kind"] == "sparse":
        layer.sparse = boolean(layer.sparse, part, AREA_UNION)


# --- stage 6: support ---

# shortcut: OrcaSlicer defaults, not in process.json yet; move them there when they need tuning
SUPPORT_XY_GAP = 0.35     # mm between support and model sides (support_object_xy_distance)
SUPPORT_TOP_GAP_LAYERS = 1  # empty layers between support top and the overhang (support_top_z_distance)
SUPPORT_SPACING = 2.5     # mm between support lines (support_base_pattern_spacing)


def _at(face, z):
    """face moved to height z; Path.Area only combines coplanar shapes."""
    return None if face is None else face.translated(FreeCAD.Vector(0, 0, z - face.BoundBox.ZMin))


def _grown(face, distance, clean=True):
    """face grown outwards by distance, or None. clean: see _faces."""
    if face is None:
        return None
    shape = _area(face).makeOffset(offset=distance)
    return _faces(shape, clean)


def make_support(layers, line_width, tick=_none):
    """layer.support: region under overhangs, walked down to the plate (or onto the model), kept
    SUPPORT_XY_GAP away from the model and SUPPORT_TOP_GAP_LAYERS below the overhang.
    shortcut: 'normal' support only, no tree support, no interface layers; add them as own steps."""
    carry = None
    for j in reversed(range(len(layers))):
        tick()
        layer = layers[j]
        z = layer.z - layer.height / 2
        source = j + 1 + SUPPORT_TOP_GAP_LAYERS
        if source < len(layers):
            carry = boolean(_at(carry, z), _at(layers[source].overhang, z), AREA_UNION, clean=False)
        else:
            carry = _at(carry, z)
        blocked = _grown(outline(layers, j), SUPPORT_XY_GAP, clean=False)
        layer.support = boolean(carry, blocked, AREA_DIFFERENCE)
        carry = layer.support
        if layer.support is not None:
            lines = fill(layer.support, POCKET_ZIGZAG, line_width / SUPPORT_SPACING, line_width, 0)
            layer.paths += [(w, "support") for w in lines]
    return layers


# --- stage 7: extras ---

# shortcut: OrcaSlicer defaults, not in process.json yet
SKIRT_DISTANCE = 2.0     # mm between skirt and model or brim (skirt_distance)
IRONING_SPACING = 0.1    # mm between ironing passes (ironing_spacing)


def _outer_only(face):
    """face without its holes."""
    import Part
    return Part.makeFace([f.OuterWire for f in face.Faces], "Part::FaceMakerBullseye")


def make_skirt_brim(layers, others, width):
    """First layer: brim loops around the model and skirt loops around everything, printed before the walls.
    shortcut: inner_only brims (inside holes) are printed like outer_and_inner."""
    if not layers or not layers[0].wires:
        return layers
    first = layers[0]
    base = outline(layers, 0)
    brim_base = _outer_only(base) if others.brim_type in ("auto_brim", "outer_only") else base
    brim_loops = 0 if others.brim_type == "no_brim" else max(1, round(others.brim_width / width))
    area = _area(brim_base)
    for k in range(brim_loops):
        first.pre += [(w, "brim") for w in area.makeOffset(offset=width * (k + 0.5)).Wires]
    skirt_area = _area(_outer_only(base))
    start = brim_loops * width + SKIRT_DISTANCE
    for k in range(others.skirt_loops):
        first.pre += [(w, "skirt") for w in skirt_area.makeOffset(offset=start + width * (k + 0.5)).Wires]
    return layers


def make_ironing(layers, ironing_type, width):
    """Ironing passes over the top surfaces ('top', 'solid'), or only over the last layer ('topmost').
    shortcut: 'solid' irons the top surfaces only, like 'top'."""
    if ironing_type == "no ironing":
        return layers
    chosen = layers[-1:] if ironing_type == "topmost" else layers
    for i, layer in enumerate(chosen):
        angle = 0 if i % 2 else 90  # across the top skin lines, which run at 45° / 135°
        layer.paths += [(w, "ironing") for w in fill(layer.top, POCKET_ZIGZAG, 1.0, IRONING_SPACING, angle)]
    return layers
