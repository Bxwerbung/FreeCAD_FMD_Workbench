import FreeCADGui as Gui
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


# --- slice preview: contours of all layers as lines, also pure graphics ---
_layers_node = None
_layers_view = None


def show_layers(layers):
    """Draw the toolpaths of the given FDMSlicer layers (walls, else contours); replaces an earlier preview."""
    global _layers_node, _layers_view
    hide_layers()
    if Gui.ActiveDocument is None:
        return
    points, counts = [], []
    for layer in layers:
        walls = [w for loop in layer.walls for w in loop]
        for wire in [w for w, _ in layer.pre] + walls + [w for w, _ in layer.paths] or layer.wires:
            ring = wire.discretize(Deflection=0.01)  # Area offsets contain arcs, vertices alone would cut corners
            points += [(p.x, p.y, p.z) for p in ring]
            counts.append(len(ring))
    color = coin.SoBaseColor()
    color.rgb.setValue(1.0, 0.55, 0.0)
    coords = coin.SoCoordinate3()
    coords.point.setValues(0, len(points), points)
    lines = coin.SoLineSet()
    lines.numVertices.setValues(0, len(counts), counts)
    _layers_node = coin.SoSeparator()
    for child in (color, coords, lines):
        _layers_node.addChild(child)
    _layers_view = Gui.ActiveDocument.ActiveView
    _layers_view.getSceneGraph().addChild(_layers_node)


def hide_layers():
    global _layers_node, _layers_view
    if _layers_node is None:
        return
    try:
        _layers_view.getSceneGraph().removeChild(_layers_node)
    except Exception:
        pass  # view was closed in the meantime
    _layers_node = None
    _layers_view = None


# --- 3D toolpath preview: lines as flat tubes, coloured by kind (like a slicer preview) ---

# path kind (FDMSlicer / ;TYPE in the G-code) -> RGB
KIND_COLORS = {
    "outer_wall": (1.0, 0.5, 0.0), "inner_wall": (1.0, 0.85, 0.2),
    "sparse_infill": (0.7, 0.2, 0.2), "solid_infill": (0.6, 0.3, 0.8),
    "bridge": (0.3, 0.5, 1.0), "support": (0.2, 0.8, 0.3),
    "skirt": (0.0, 0.7, 0.7), "brim": (0.0, 0.7, 0.7),
    "ironing": (0.9, 0.5, 0.6), "travel": (0.6, 0.6, 0.6),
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
