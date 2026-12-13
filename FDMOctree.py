"""Slicer stage 5: overhang and bridge analysis on a layer-aligned octree.

Cells are exactly one layer high and aligned to the layers, so the tree is a quadtree per layer
(split in XY only) and "the cell below" is always the previous layer. Only cells the contour crosses
are split; empty and full cells stay coarse. Plan: docs/slicer_pipeline.md.
Pure Python on contour points, no FreeCAD needed except for turning cells into faces.
"""
import math
from collections import deque

EMPTY, FULL, MIXED = 0, 1, 2


def segments_of(wires):
    """Contour segments ((x0, y0), (x1, y1)) of closed polygon wires."""
    segs = []
    for wire in wires:
        pts = [(v.Point.x, v.Point.y) for v in wire.OrderedVertexes]
        segs += [(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    return segs


def inside(x, y, segs):
    """Even-odd point test against all contours of a layer (holes and islands included)."""
    hit = False
    for (x0, y0), (x1, y1) in segs:
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            hit = not hit
    return hit


def _crosses(seg, x0, y0, x1, y1):
    """True if the segment touches the box (conservative: touching counts)."""
    (ax, ay), (bx, by) = seg
    if max(ax, bx) < x0 or min(ax, bx) > x1 or max(ay, by) < y0 or min(ay, by) > y1:
        return False
    dx, dy = bx - ax, by - ay
    sides = [dx * (cy - ay) - dy * (cx - ax) for cx, cy in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    return min(sides) <= 0 <= max(sides)


class Node:
    __slots__ = ("x", "y", "size", "state", "children")

    def __init__(self, x, y, size):
        self.x, self.y, self.size = x, y, size
        self.state = EMPTY
        self.children = None


def build(segs, x, y, size, min_size, all_segs=None):
    """Quadtree over the square (x, y, size): split where the contour crosses, down to min_size."""
    all_segs = segs if all_segs is None else all_segs
    node = Node(x, y, size)
    here = [s for s in segs if _crosses(s, x, y, x + size, y + size)]
    if not here:
        node.state = FULL if inside(x + size / 2, y + size / 2, all_segs) else EMPTY
    elif size <= min_size:
        node.state = MIXED  # contour passes through: counts as material (conservative)
    else:
        half = size / 2
        node.children = [build(here, cx, cy, half, min_size, all_segs)
                         for cx, cy in ((x, y), (x + half, y), (x, y + half), (x + half, y + half))]
        states = {c.state for c in node.children}
        node.state = states.pop() if len(states) == 1 and not any(c.children for c in node.children) else MIXED
        if node.state != MIXED:
            node.children = None  # all four equal: merge back
    return node


def leaves(node):
    if node.children is None:
        yield node
    else:
        for child in node.children:
            yield from leaves(child)


def material_in(node, x0, y0, x1, y1):
    """True if the tree has material (full or mixed) anywhere in the box."""
    if node is None or node.x > x1 or node.y > y1 or node.x + node.size < x0 or node.y + node.size < y0:
        return False
    if node.children is None:
        return node.state != EMPTY
    return any(material_in(c, x0, y0, x1, y1) for c in node.children)


def layer_trees(layers, min_size):
    """One quadtree per layer, all on the same root square so cells line up between layers."""
    boxes = [w.BoundBox for layer in layers for w in layer.wires]
    if not boxes:
        return [None] * len(layers)
    x0, y0 = min(b.XMin for b in boxes), min(b.YMin for b in boxes)
    extent = max(max(b.XMax for b in boxes) - x0, max(b.YMax for b in boxes) - y0)
    size = min_size * 2 ** math.ceil(math.log2(max(extent / min_size, 1)))
    return [build(segments_of(layer.wires), x0, y0, size, min_size) if layer.wires else None
            for layer in layers]


def _components(cells):
    """Groups of touching cells (flood fill over shared edges, also between cells of different size).
    shortcut: compares each cell with all others left (quadratic); index cells in a grid if big overhangs get slow."""
    left = set(range(len(cells)))
    groups = []
    while left:
        queue = deque([left.pop()])
        group = []
        while queue:
            i = queue.popleft()
            group.append(cells[i])
            a = cells[i]
            near = [j for j in left if _touch(a, cells[j])]
            for j in near:
                left.discard(j)
                queue.append(j)
        groups.append(group)
    return groups


def _touch(a, b, eps=1e-9):
    """Cells share part of an edge (not only a corner)."""
    ox = min(a.x + a.size, b.x + b.size) - max(a.x, b.x)
    oy = min(a.y + a.size, b.y + b.size) - max(a.y, b.y)
    return (ox > eps and abs(oy) <= eps) or (oy > eps and abs(ox) <= eps)


def _bridge_angle(group, tree, below):
    """Print angle across the gap if the floating group rests on material on two opposite sides, else None.
    shortcut: checks the four sides of the group's bounding box only; enough for straight bridges."""
    x0 = min(c.x for c in group)
    y0 = min(c.y for c in group)
    x1 = max(c.x + c.size for c in group)
    y1 = max(c.y + c.size for c in group)
    step = min(c.size for c in group)
    left = material_in(below, x0 - step, y0, x0, y1)
    right = material_in(below, x1, y0, x1 + step, y1)
    front = material_in(below, x0, y0 - step, x1, y0)
    back = material_in(below, x0, y1, x1, y1 + step)
    if left and right and (not (front and back) or x1 - x0 <= y1 - y0):
        return 0.0   # lines along X span the gap
    if front and back:
        return 90.0  # lines along Y
    return None


def _check(x, y, size, min_size, below, reach, floating, overhang):
    """Sort the material square (x, y, size) into floating / overhang cells against the layer below.
    A coarse full cell partly above material is split down to min_size where support begins."""
    near = material_in(below, x - reach, y - reach, x + size + reach, y + size + reach)
    if not near:  # nothing below within reach: the whole square overhangs
        cell = Node(x, y, size)
        floating.append(cell)
        overhang.append(cell)
        return
    if size > min_size:
        half = size / 2
        for cx, cy in ((x, y), (x + half, y), (x, y + half), (x + half, y + half)):
            _check(cx, cy, half, min_size, below, reach, floating, overhang)
    elif not material_in(below, x + 1e-9, y + 1e-9, x + size - 1e-9, y + size - 1e-9):
        floating.append(Node(x, y, size))  # nothing right below, but support close enough


def analyse(layers, threshold_angle, min_size):
    """Per layer: overhang cells (need support) and bridges [(cells, angle)].
    A cell overhangs when the layer below has no material within height / tan(threshold_angle)
    (OrcaSlicer's support_threshold_angle); it floats when nothing is right below it."""
    trees = layer_trees(layers, min_size)
    result = []
    for i, (layer, tree) in enumerate(zip(layers, trees)):
        if i == 0 or tree is None:
            result.append(([], []))
            continue
        below = trees[i - 1]
        reach = layer.height / math.tan(math.radians(max(threshold_angle, 1)))
        overhang, floating = [], []
        for cell in leaves(tree):
            if cell.state != EMPTY:
                _check(cell.x, cell.y, cell.size, min_size, below, reach, floating, overhang)
        bridges = []
        bridged = set()
        for group in _components(floating):
            angle = _bridge_angle(group, tree, below)
            if angle is not None:
                bridges.append((group, angle))
                bridged.update(id(c) for c in group)
        overhang = [c for c in overhang if id(c) not in bridged]  # a bridge carries itself, no support
        result.append((overhang, bridges))
    return result


def cells_to_region(cells, z):
    """Union of cells as Part face(s) at height z, or None."""
    if not cells:
        return None
    import FreeCAD
    import Part
    import Path
    V = FreeCAD.Vector
    area = Path.Area()
    for c in cells:
        x0, y0, x1, y1 = c.x, c.y, c.x + c.size, c.y + c.size
        area.add(Part.Face(Part.makePolygon([V(x0, y0, z), V(x1, y0, z), V(x1, y1, z), V(x0, y1, z), V(x0, y0, z)])))
    shape = area.getShape()
    if shape.isNull() or not shape.Wires:
        return None
    return Part.makeFace(list(shape.Wires), "Part::FaceMakerBullseye")
