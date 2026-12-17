import FreeCADGui as Gui
import numpy as np
from pivy import coin

import fdm_models

GRID_STEP = 10  # mm zwischen den Rasterlinien

_node = None   # Grafik-Knoten in der Ansicht, kein Dokument-Objekt
_view = None   # Ansicht, an die der Knoten gehängt wurde
_label = ""   # Name und Nummer der aktiven Druckplatte, als Text unter dem Raster
_size = None   # (Breite, Tiefe) des im Panel gewählten Druckers; None = erster Drucker aus FDM_jsons/printer.json

def load_dimensions():
    """Breite und Tiefe des ersten Druckers, solange im Panel noch keiner gewählt wurde."""
    dims = fdm_models.load_printers()[0].dimensions
    return dims.width, dims.depth

def _grid(w, d):
    # Rasterlinien parallel zur X- und Y-Achse, zentriert im Ursprung, Höhe Z = 0
    points, counts = [], []
    for i in range(int(w // GRID_STEP) + 1):
        x = -w / 2 + i * GRID_STEP
        points += [(x, -d / 2, 0), (x, d / 2, 0)]
        counts.append(2)
    for i in range(int(d // GRID_STEP) + 1):
        y = -d / 2 + i * GRID_STEP
        points += [(-w / 2, y, 0), (w / 2, y, 0)]
        counts.append(2)
    return points, counts

def _build_node(w, d):
    points, counts = _grid(w, d)
    color = coin.SoBaseColor()
    color.rgb.setValue(0.6, 0.6, 0.6)
    coords = coin.SoCoordinate3()
    coords.point.setValues(0, len(points), points)
    lines = coin.SoLineSet()
    lines.numVertices.setValues(0, len(counts), counts)
    sep = coin.SoSeparator()
    sep.addChild(color)
    sep.addChild(coords)
    sep.addChild(lines)
    # text below the front edge of the plate
    pos = coin.SoTranslation()
    pos.translation.setValue(-w / 2, -d / 2 - 15, 0)
    font = coin.SoFont()
    font.size = 16
    text = coin.SoText2()
    text.string = _label
    for child in (pos, font, text):
        sep.addChild(child)
    return sep

def show_plate():
    global _node, _view
    if _node is not None or Gui.ActiveDocument is None:
        return
    _view = Gui.ActiveDocument.ActiveView
    w, d = _size or load_dimensions()
    _node = _build_node(w, d)
    _view.getSceneGraph().addChild(_node)

def hide_plate():
    global _node, _view
    if _node is None:
        return
    try:
        _view.getSceneGraph().removeChild(_node)
    except Exception:
        pass  # Ansicht wurde inzwischen geschlossen
    _node = None
    _view = None

def set_size(w, d):
    """Plattenmaße des gewählten Druckers setzen; eine sichtbare Platte wird sofort neu gezeichnet."""
    global _size
    _size = (w, d)
    if _node is not None:
        hide_plate()
        show_plate()

def set_label(text):
    """Text below the plate grid (active plate name and number); redrawn at once if visible."""
    global _label
    _label = text
    if _node is not None:
        hide_plate()
        show_plate()


# --- 3D toolpath preview: lines as flat tubes, coloured by kind (like a slicer preview) ---

# path kind (FDMSlicer / ;TYPE in the G-code) -> RGB
KIND_COLORS = {
    "outer_wall": (1.0, 0.5, 0.0), "inner_wall": (1.0, 0.85, 0.2),
    "sparse_infill": (0.7, 0.2, 0.2), "solid_infill": (0.6, 0.3, 0.8),
    "bridge": (0.3, 0.5, 1.0), "support": (0.2, 0.8, 0.3),
    "skirt": (0.0, 0.7, 0.7), "brim": (0.0, 0.7, 0.7),
    "ironing": (0.9, 0.5, 0.6), "prime_tower": (0.5, 0.5, 0.35), "travel": (0.6, 0.6, 0.6),
}
TUBE_SIDES = 8  # corners of the flat octagon cross-section


def tube_mesh(points, width, height):
    """Flat tube along points (x, y, z centre line): an octagon of width x height around every point,
    neighbours joined by quads. Returns (coords as (n * TUBE_SIDES, 3) array, quads as (m, 4) index array).
    shortcut: open ends and no mitre at sharp corners; fine at line width scale."""
    import numpy as np
    p = np.asarray(points, dtype=float)
    n = len(p)
    ahead, behind = p[np.minimum(np.arange(n) + 1, n - 1)], p[np.maximum(np.arange(n) - 1, 0)]
    side = np.cross(ahead - behind, (0.0, 0.0, 1.0))  # horizontal, across the line
    length = np.linalg.norm(side, axis=1, keepdims=True)
    side /= np.where(length > 0, length, 1.0)
    angles = np.arange(TUBE_SIDES) * 2 * np.pi / TUBE_SIDES
    ring = (np.cos(angles)[None, :, None] * side[:, None, :] * width / 2
            + np.sin(angles)[None, :, None] * np.array([0.0, 0.0, height / 2]))
    coords = (p[:, None, :] + ring).reshape(-1, 3)
    i, k = np.meshgrid(np.arange(n - 1), np.arange(TUBE_SIDES), indexing="ij")
    i, k = i.ravel(), k.ravel()
    k1 = (k + 1) % TUBE_SIDES
    quads = np.stack([i * TUBE_SIDES + k, i * TUBE_SIDES + k1,
                      (i + 1) * TUBE_SIDES + k1, (i + 1) * TUBE_SIDES + k], axis=1)
    return coords, quads


def _mesh_node(meshes, color):
    """One SoIndexedFaceSet for many (coords, quads) of tube_mesh, in one colour; fewer nodes draw faster."""
    import numpy as np
    coords, faces, offset = [], [], 0
    for c, q in meshes:
        coords.append(c)
        faces.append(np.hstack([q + offset, np.full((len(q), 1), -1)]))
        offset += len(c)
    sep = coin.SoSeparator()
    material = coin.SoMaterial()
    material.diffuseColor.setValue(*color)
    points = coin.SoCoordinate3()
    points.point.setValues(0, offset, np.vstack(coords).tolist() if coords else [])
    faceset = coin.SoIndexedFaceSet()
    index = np.vstack(faces).ravel().tolist() if faces else []
    faceset.coordIndex.setValues(0, len(index), index)
    for child in (material, points, faceset):
        sep.addChild(child)
    return sep


# --- views of the pipeline stages (FDMPipeline): model, cut, sliced, gcode ---
VIEWS = ["model", "cut", "sliced", "gcode"]
CUT_COLORS = {"contour": (0.1, 0.1, 0.1), "sparse": (0.6, 0.8, 1.0), "solid": (0.6, 0.3, 0.8),
              "overhang": (1.0, 0.1, 0.1), "bridge": (0.2, 0.4, 1.0), "wall": (0.55, 0.55, 0.55),
              "empty": (1.0, 1.0, 1.0)}
MODEL_TRANSPARENCY = 70  # models in the cut view: see the layers through them

_switch = None       # SoSwitch in the scene graph; its one child holds the per-layer nodes
_switch_view = None
layer_nodes = []     # one SoSeparator per layer of the shown view, bottom first (for a layer slider, picking)
layer_z = []         # print height (top) of each layer of the shown view, for the slider labels
_layer_switches = []  # one SoSwitch around each layer node: the layer range slider turns them on and off
_view_layers = None  # (name, result, width) of the shown view, for the path scrubber of the sliced view
_scrub = None        # SoSeparator for the partly printed top layer and the nozzle
_moves = {}          # layer index -> print_moves of the sliced view; slider steps must not re-order paths
_built = {}          # view name -> (result, width, offset, shown_colors, layer nodes, layer_z): switching back reuses the nodes
shown_colors = None  # "#RRGGBB" per nozzle while the views show the nozzles, None: the kinds of paths and regions
_model_state = {}    # (document, link name) -> (Visibility, Transparency, Selectable) before the models were changed


def _lines_node(polylines, color):
    points = [p for line in polylines for p in line]
    sep = coin.SoSeparator()
    base = coin.SoBaseColor()
    base.rgb.setValue(*color)
    coords = coin.SoCoordinate3()
    coords.point.setValues(0, len(points), points)
    lines = coin.SoLineSet()
    lines.numVertices.setValues(0, len(polylines), [len(line) for line in polylines])
    for child in (base, coords, lines):
        sep.addChild(child)
    return sep


def trapezoids(rings):
    """Area inside closed rings ((n, 2) point arrays, even-odd: a ring in a ring is a hole) as (m, 4, 2) quads with
    horizontal top and bottom, counter-clockwise. Used instead of OCC's face.tessellate: that needs the faces first
    (slow), and dropped whole regions (tests/data/tessellate_origin_face.brep).
    Every height with a point cuts the area into slabs; in a slab the edges sorted by x bound it pairwise. Slabs
    on top of each other between the same two edges are joined, so there are about as many quads as points."""
    rings = [r for r in rings if len(r) > 2]
    if not rings:
        return np.zeros((0, 4, 2))
    a, b = np.vstack(rings), np.vstack([np.roll(r, -1, axis=0) for r in rings])
    slanted = a[:, 1] != b[:, 1]  # horizontal edges only close slabs
    a, b = a[slanted], b[slanted]
    up = (a[:, 1] < b[:, 1])[:, None]
    low, high = np.where(up, a, b), np.where(up, b, a)
    if not len(low):
        return np.zeros((0, 4, 2))
    slope = (high[:, 0] - low[:, 0]) / (high[:, 1] - low[:, 1])
    ys = np.unique(np.concatenate([low[:, 1], high[:, 1]]))
    first, last = np.searchsorted(ys, low[:, 1]), np.searchsorted(ys, high[:, 1])
    count = last - first
    edge = np.repeat(np.arange(len(low)), count)  # each edge once for every slab it crosses
    slab = np.arange(count.sum()) - np.repeat(np.cumsum(count) - count, count) + np.repeat(first, count)
    middle = low[edge, 0] + slope[edge] * ((ys[slab] + ys[slab + 1]) / 2 - low[edge, 1])
    order = np.lexsort((middle, slab))
    edge, slab = edge[order], slab[order]
    left, right, slab = edge[0::2], edge[1::2], slab[0::2]
    order = np.lexsort((slab, right, left))
    left, right, slab = left[order], right[order], slab[order]
    start = np.flatnonzero(np.r_[True, (left[1:] != left[:-1]) | (right[1:] != right[:-1]) | (slab[1:] != slab[:-1] + 1)])
    end = np.r_[start[1:], len(slab)] - 1
    left, right, y0, y1 = left[start], right[start], ys[slab[start]], ys[slab[end] + 1]

    def corner(edges, y):
        return np.column_stack([low[edges, 0] + slope[edges] * (y - low[edges, 1]), y])
    return np.stack([corner(left, y0), corner(right, y0), corner(right, y1), corner(left, y1)], axis=1)


def _rings(shape):
    """Boundaries of a region (Part shape or None) as point arrays."""
    import FDMGcode
    return [np.array([(p.x, p.y) for p in FDMGcode.wire_points(w)[:-1]])
            for w in (shape.Wires if shape is not None else [])]


def _area_node(rings, z, color, height=0.0):
    """The area inside rings (see trapezoids) at height z in one colour; height > 0: top and bottom of a slab
    reaching height / 2 above and below z (the sides: _sides_node)."""
    quads = trapezoids(rings)
    n = len(quads)
    points, index = [], []
    for dz, order in ((height / 2, [0, 1, 2, 3]), (-height / 2, [3, 2, 1, 0])) if height else ((0.0, [0, 1, 2, 3]),):
        base = len(points) * 4 * n
        points.append(np.column_stack([quads.reshape(-1, 2), np.full(4 * n, z + dz)]))
        index.append(np.column_stack([np.arange(4 * n).reshape(-1, 4)[:, order] + base, np.full(n, -1)]).ravel())
    return _indexed_node(points, index, color)


def _sides_node(layer, color):
    """Side walls of a layer's slab along its contours (inside, the slabs of the regions touch)."""
    z0, z1 = layer.z - layer.height, layer.z
    points, index = [], []
    for ring in layer.rings or []:
        n = len(ring)
        base = sum(len(p) for p in points)
        points.append(np.vstack([np.column_stack([ring, np.full(n, z)]) for z in (z1, z0)]))
        k = np.arange(n)
        quads = np.column_stack([k, k + n, (k + 1) % n + n, (k + 1) % n]) + base
        index.append(np.hstack([quads, np.full((n, 1), -1)]).ravel())
    return _indexed_node(points, index, color)


def _indexed_node(points, index, color):
    """SoSeparator with one colour and an indexed face set of points (list of (n, 3) arrays) and index
    (list of int arrays, -1 ends a polygon)."""
    points = np.vstack(points).tolist() if points else []
    index = np.concatenate(index).tolist() if index else []
    sep = coin.SoSeparator()
    material = coin.SoMaterial()
    material.diffuseColor.setValue(*color)
    coords = coin.SoCoordinate3()
    coords.point.setValues(0, len(points), points)
    faceset = coin.SoIndexedFaceSet()
    faceset.coordIndex.setValues(0, len(index), index)
    for child in (material, coords, faceset):
        sep.addChild(child)
    return sep


def layer_kinds(layer):
    """Paths of a sliced layer grouped by kind: {kind: [wire, ...]} (FDMGcode.layer_kinds)."""
    import FDMGcode
    return FDMGcode.layer_kinds(layer)


REGION_LIFT = 0.01  # mm; overhangs lie on the infill regions, lifted a little so both show and can be clicked
EMPTY_TRANSPARENCY = 0.95  # regions left unprinted: only a hint of colour, but they can still be clicked


def _path_label(kind, nozzle):
    """What paths are grouped and colored by: the number of their nozzle or, without shown_colors, their kind."""
    return kind if shown_colors is None else nozzle


def _label_color(label):
    if isinstance(label, str):
        return KIND_COLORS.get(label, KIND_COLORS["travel"])
    return _rgb(shown_colors[label - 1]) if label <= len(shown_colors) else KIND_COLORS["travel"]


def _rgb(color):
    return tuple(int(color[k:k + 2], 16) / 255 for k in (1, 3, 5))


def region_name(layer_index, region_index):
    """Node name of a cut view region, found again by FDMRegions when it is clicked; region_index "wall" for the
    wall band of all islands in the layer."""
    return f"fdmregion_{layer_index}_{region_index}"


def _cut_layer(layer, index):
    """Contours as lines and every region of FDMSlicer.layer_regions as its own named node (clickable), drawn
    as a slab of the layer's height."""
    import FDMGcode
    import FDMSlicer
    sep = coin.SoSeparator()
    sep.addChild(_lines_node([[tuple(p) for p in FDMGcode.wire_points(w)] for w in layer.wires],
                             CUT_COLORS["contour"]))
    z = layer.z - layer.height / 2
    # wall band: between the contours and the rim of the inner area, as wide as the walls are at each spot
    contours = layer.rings or [np.array([(p.x, p.y) for p in FDMGcode.wire_points(w)[:-1]]) for w in layer.wires]
    if shown_colors is None:
        bands = [(layer, contours, layer.inner, CUT_COLORS["wall"])]
    elif not layer.parts:
        bands = [(layer, contours, layer.inner, _label_color(layer.nozzle))]
    else:
        bands = [(part, part.rings, FDMSlicer.boolean(layer.inner, FDMSlicer.region(part.wires), FDMSlicer.AREA_INTERSECTION),
                  _label_color(n)) for n, part in layer.parts.items()]
    nodes = []
    for part, rings, inner, color in bands:
        sep.addChild(_sides_node(part, color))  # not named: a click goes to the regions
        nodes.append((region_name(index, "wall"), _area_node(rings + _rings(inner), z, color, layer.height)))
    for n, (kind, face, _) in enumerate(FDMSlicer.layer_regions(layer, walls=False)):
        # an empty region is one sheet, no slab: several layers of them must not add up to a solid colour
        node = _area_node(_rings(face), z, CUT_COLORS[kind], 0.0 if kind == "empty" else layer.height)
        if kind == "overhang":
            lift = coin.SoTranslation()
            lift.translation.setValue(0, 0, REGION_LIFT)
            node.insertChild(lift, 0)
        if kind == "empty":
            node.getChild(0).transparency.setValue(EMPTY_TRANSPARENCY)
        nodes.append((region_name(index, n), node))
    for name, node in nodes:
        node.setName(name)
        sep.addChild(node)
    return sep


def _sliced_layer(layer, width):
    import FDMGcode
    sep = coin.SoSeparator()
    import FDMSlicer
    by_label = {}
    for kind, wires in layer_kinds(layer).items():
        for w in wires:
            nozzle = None if shown_colors is None else FDMSlicer.nozzle_of(layer, w, kind)
            by_label.setdefault(_path_label(kind, nozzle), []).append(w)
    for w, nozzle, _ in layer.tower:
        by_label.setdefault(_path_label("prime_tower", nozzle), []).append(w)
    for label, wires in by_label.items():
        tubes = [tube_mesh([tuple(p) for p in FDMGcode.wire_points(w)], width, layer.height) for w in wires]
        sep.addChild(_mesh_node(tubes, _label_color(label)))
    return sep


def _gcode_layer(paths, height, offset):
    dx, dy = offset
    sep = coin.SoSeparator()
    by_label, travels = {}, []
    for kind, width, z, xy, nozzle in paths:
        line = [(x - dx, y - dy, z - height / 2) for x, y in xy]  # G-code z is the top of the layer
        if kind == "travel":
            travels.append(line)
        else:
            by_label.setdefault(_path_label(kind, nozzle), []).append(tube_mesh(line, width, height))
    for label, tubes in by_label.items():
        sep.addChild(_mesh_node(tubes, _label_color(label)))
    if travels:
        sep.addChild(_lines_node(travels, KIND_COLORS["travel"]))
    return sep


_cut_nodes = {}  # _cut_key -> (node, layer): cut view nodes of the last build, the layer keeps the ids valid


def _cut_key(i, layer):
    """Identity of what the cut view draws of layer i: after a region override the pipeline keeps the
    region objects of all other layers, so their nodes are reused instead of tessellated again."""
    # the stage copies get new lists, the wire objects stay: the first one stands for the contours
    ids = [layer.wires[0] if layer.wires else None, layer.sparse, layer.solid, layer.overhang, layer.empty, layer.inner]
    ids += [f for f, _ in layer.bridges] + [c[0] for c in layer.custom]
    return (i, layer.height, shown_colors) + tuple(id(o) for o in ids) + tuple(a for _, a in layer.bridges) + \
        tuple(c[1:] for c in layer.custom) + tuple(sorted(layer.wall_counts.items()))


def _cut_layers(layers):
    global _cut_nodes
    nodes, kept = [], {}
    for i, layer in enumerate(layers):
        key = _cut_key(i, layer)
        node = _cut_nodes[key][0] if key in _cut_nodes else _cut_layer(layer, i)
        kept[key] = (node, layer)
        nodes.append(node)
    _cut_nodes = kept
    return nodes


def _layer_nodes(name, result, width, offset):
    layer_z.clear()
    if name in ("cut", "sliced"):
        layer_z.extend(layer.z for layer in result)
    if name == "cut":
        return _cut_layers(result)
    if name == "sliced":
        return [_sliced_layer(layer, width) for layer in result]
    import FDMGcode
    nodes, below = [], 0.0
    for paths in FDMGcode.read_gcode(result):
        z = max((p[2] for p in paths if p[0] != "travel"), default=below)  # travels go up for a tool change
        nodes.append(_gcode_layer(paths, (z - below) or width / 2, offset))
        layer_z.append(z)
        below = z
    return nodes


def _links(doc=None):
    """Model links on all plates of doc (default: the active document)."""
    import FreeCAD
    import FDMJob
    job = FDMJob.get_job(doc or FreeCAD.ActiveDocument)
    return [o for p in (FDMJob.plates(job) if job else []) for o in FDMJob.models_folder(p).Group
            if getattr(o, "ViewObject", None) is not None]


NOZZLE_MATERIAL = "FDM_NozzleColor"  # node name


def _color_faces(link, colors):
    """Show faces of a model in own colors {"Face6": (r, g, b)}, as see-through as the model; the rest without."""
    vo = link.ViewObject
    alpha = 1 - vo.Transparency / 100
    new = {face: (*color[:3], alpha) for face, color in colors.items()}
    old = vo.getElementColors() if hasattr(link, "FaceNozzles") else {}
    if {f: [round(c, 2) for c in v] for f, v in old.items()} != {f: [round(c, 2) for c in v] for f, v in new.items()}:
        vo.setElementColors(new)


def color_models(colors):
    """Show every model link in all open documents in the color of its nozzle; colors: "#RRGGBB" per nozzle, an
    empty list (or a nozzle the printer does not have) gives the model its own color back.
    An overriding material in the link's scene graph instead of its ShapeAppearance: that one has no effect on
    meshes (FreeCAD 26.3), and this way the document does not count as changed."""
    import FreeCAD
    import FDMJob
    for doc in FreeCAD.listDocuments().values():
        for link in _links(doc):
            _color_faces(link, {f["face"]: _rgb(colors[f["nozzle"] - 1]) for f in FDMJob.face_nozzles(link)
                                if 1 <= f["nozzle"] <= len(colors) and "lost" not in f})
            root, number = link.ViewObject.RootNode, FDMJob.nozzle(link)
            first = root.getChild(0) if root.getNumChildren() else None
            material = first if first is not None and first.getName().getString() == NOZZLE_MATERIAL else None
            if not 1 <= number <= len(colors):
                if material is not None:
                    root.removeChild(material)
                continue
            if material is None:
                material = coin.SoMaterial()
                for field in (material.ambientColor, material.specularColor, material.emissiveColor,
                              material.shininess, material.transparency):
                    field.setIgnored(True)  # only the color: the cut view makes the models see-through
                material.setOverride(True)
                material.setName(NOZZLE_MATERIAL)
                root.insertChild(material, 0)
            material.diffuseColor = _rgb(colors[number - 1])


def _set_models(name):
    """Models visible in the model view, see-through and not selectable in the cut view (clicks go to the
    regions), hidden otherwise; the old state comes back."""
    for link in _links():
        vo = link.ViewObject
        key = link.Document.Name, link.Name
        if key not in _model_state:
            _model_state[key] = _look(vo)
        visibility, transparency, selectable = _model_state[key]
        vo.Visibility = visibility and name in ("model", "cut")
        vo.Transparency = max(transparency, MODEL_TRANSPARENCY) if name == "cut" else transparency
        if hasattr(link, "FaceNozzles"):
            _color_faces(link, vo.getElementColors())
        if hasattr(vo, "Selectable"):
            vo.Selectable = selectable and name != "cut"
        if name == "model":
            del _model_state[key]


def _look(vo):
    return vo.Visibility, vo.Transparency, getattr(vo, "Selectable", True)


def own_look(doc):
    """Give the models of doc the look they have without a stage view, e.g. while saving: else the file keeps them
    hidden for good. Returns a function that puts the look of the view back."""
    def put(looks):
        for vo, (visibility, transparency, selectable) in looks:
            vo.Visibility, vo.Transparency = visibility, transparency
            if hasattr(vo, "Selectable"):
                vo.Selectable = selectable

    changed = [(link.ViewObject, _model_state[doc.Name, link.Name]) for link in _links(doc)
               if (doc.Name, link.Name) in _model_state]
    shown = [(vo, _look(vo)) for vo, _ in changed]
    put(changed)
    return lambda: put(shown)


def forget(doc):
    """doc is being closed: another one with the same names must not get its state."""
    for key in [k for k in _model_state if k[0] == doc.Name]:
        del _model_state[key]


def show_view(name, result=None, width=0.4, offset=(0.0, 0.0), colors=None):
    """Show one stage view: "model" (only the models), "cut" (layers of FDMSlicer.cut_stage),
    "sliced" (layers of path_stage) or "gcode" (text of make_gcode, offset = FDMGcode.origin_offset).
    width: line width for the sliced tubes. result None: the view stays empty.
    colors: "#RRGGBB" per nozzle to color paths and wall bands by nozzle; None: by kind.
    The nodes are kept per view and reused while the pipeline returns the same result object
    (a recomputed stage is a new object, so it is rebuilt)."""
    global _switch, _switch_view, layer_nodes, _layer_switches, _view_layers, _scrub, shown_colors
    hide_view()
    shown_colors = None if colors is None else tuple(colors)
    if Gui.ActiveDocument is None:
        return
    _set_models(name)
    if name == "model" or result is None:
        return
    root = coin.SoSeparator()
    built = _built.get(name)
    if built is not None and built[0] is result and built[1:4] == (width, tuple(offset), shown_colors):
        layer_nodes = built[4]
        layer_z[:] = built[5]
    else:
        layer_nodes = _layer_nodes(name, result, width, offset)
        _built[name] = (result, width, tuple(offset), shown_colors, layer_nodes, list(layer_z))
    _layer_switches = []
    for node in layer_nodes:
        layer_switch = coin.SoSwitch()
        layer_switch.addChild(node)
        layer_switch.whichChild = 0
        _layer_switches.append(layer_switch)
        root.addChild(layer_switch)
    _view_layers = (name, result, width)
    _scrub = coin.SoSeparator()
    root.addChild(_scrub)
    _switch = coin.SoSwitch()
    _switch.addChild(root)
    _switch.whichChild = 0
    _switch_view = Gui.ActiveDocument.ActiveView
    _switch_view.getSceneGraph().addChild(_switch)


def hide_view():
    """Remove the stage view; the models stay as they are (show_view("model") restores them)."""
    global _switch, _switch_view, layer_nodes, _layer_switches, _view_layers, _scrub
    layer_nodes, _layer_switches, _view_layers, _scrub = [], [], None, None
    _moves.clear()
    layer_z.clear()
    if _switch is None:
        return
    try:
        _switch_view.getSceneGraph().removeChild(_switch)
    except Exception:
        pass  # view was closed in the meantime
    _switch = None
    _switch_view = None


# --- layer range and path scrubber (sliders in FDMSliders) ---
NOZZLE_CONE = (4.0, 2.0)       # height, top radius in mm; shortcut: plain shape, take sizes from printer.json later
NOZZLE_BLOCK = (6.0, 4.0)      # heater block cylinder: height, radius
NOZZLE_COLOR = (0.55, 0.55, 0.6)


def set_layer_range(lo, hi):
    """Show only layers lo..hi (indices, inclusive) of the stage view; returns how many are shown."""
    for i, layer_switch in enumerate(_layer_switches):
        layer_switch.whichChild = 0 if lo <= i <= hi else -1
    if _scrub is not None:
        _scrub.removeAllChildren()
    return sum(1 for i in range(len(_layer_switches)) if lo <= i <= hi)


def print_moves(layer, process, first):
    """Extruded paths of a sliced layer in print order (as make_gcode prints them): [(kind, width, [(x, y, z)])];
    with shown_colors the number of the nozzle instead of the kind (_path_label).
    shortcut: each layer starts its nearest-first order from no position, make_gcode from the last layer's end;
    the first path of a layer may differ, carry the end position over if that matters."""
    import FDMGcode
    moves, pos = [], None
    for nozzle, group in [(n, g) for n, groups in FDMGcode.layer_steps(layer, process, first) for g in groups]:
        ordered, pos = FDMGcode.order_group(group, pos, process.quality.seam_position)
        moves += [(_path_label(kind, nozzle), width, [(p.x, p.y, p.z) for p in points]) for points, kind, width, _, _ in ordered]
    return moves


def path_length(moves):
    import math
    return sum(math.dist(a, b) for _, _, pts in moves for a, b in zip(pts, pts[1:]))


def moves_until(moves, length):
    """Moves cut after length mm of printed path, and the point where the nozzle is.
    Returns ([(kind, width, points)], (x, y, z) or None)."""
    import math
    done, left = [], length
    for kind, width, pts in moves:
        part = [pts[0]]
        for a, b in zip(pts, pts[1:]):
            d = math.dist(a, b)
            if d >= left:
                t = left / d if d else 0.0
                part.append(tuple(a[k] + (b[k] - a[k]) * t for k in range(3)))
                done.append((kind, width, part))
                return done, part[-1]
            part.append(b)
            left -= d
        done.append((kind, width, part))
    return done, (moves[-1][2][-1] if moves else None)


def _nozzle_node(point):
    import math
    x, y, z = point
    sep = coin.SoSeparator()
    material = coin.SoMaterial()
    material.diffuseColor.setValue(*NOZZLE_COLOR)
    material.transparency.setValue(0.3)
    sep.addChild(material)
    cone_h, cone_r = NOZZLE_CONE
    block_h, block_r = NOZZLE_BLOCK
    move = coin.SoTranslation()
    move.translation.setValue(x, y, z + cone_h / 2)
    turn = coin.SoRotationXYZ()  # SoCone points to +Y; turn it to point down onto the path
    turn.axis = coin.SoRotationXYZ.X
    turn.angle = -math.pi / 2
    cone = coin.SoCone()
    cone.height, cone.bottomRadius = cone_h, cone_r
    lift = coin.SoTranslation()
    lift.translation.setValue(0, -(cone_h + block_h) / 2, 0)  # after the turn local -Y is up
    block = coin.SoCylinder()
    block.height, block.radius = block_h, block_r
    for child in (move, turn, cone, lift, block):
        sep.addChild(child)
    return sep


def set_progress(layer_index, length, process):
    """Sliced view: draw layer layer_index only up to length mm of its print path, the nozzle at its end.
    length None: the whole layer, no nozzle. Returns the layer's total path length."""
    if _scrub is None or _view_layers is None or _view_layers[0] != "sliced":
        return 0.0
    _scrub.removeAllChildren()
    if not 0 <= layer_index < len(_layer_switches):
        return 0.0
    _, layers, width = _view_layers
    layer = layers[layer_index]
    if layer_index not in _moves:
        moves = print_moves(layer, process, layer_index == 0)
        _moves[layer_index] = (moves, path_length(moves))
    moves, total = _moves[layer_index]
    full = length is None or length >= total
    _layer_switches[layer_index].whichChild = 0 if full else -1
    if full:
        return total
    done, point = moves_until(moves, length)
    by_label = {}
    for label, w, pts in done:
        if len(pts) > 1:
            by_label.setdefault(label, []).append(tube_mesh(pts, w, layer.height))
    for label, tubes in by_label.items():
        _scrub.addChild(_mesh_node(tubes, _label_color(label)))
    if point is not None:
        _scrub.addChild(_nozzle_node(point))
    return total
