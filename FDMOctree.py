"""Slicer stage 5: overhang and bridge analysis on layer-aligned voxels.

Voxels are exactly one layer high and aligned to the layers, so "the voxel below" is always the
previous layer. Each layer is a numpy raster (the finest octree level); only two layers are in memory
at a time, so the adaptive octree's memory saving does not matter and the flat raster lets numpy and
scipy do the work (an earlier pure-Python quadtree took most of the slicing time).
Plan: docs/slicer_pipeline.md.
"""
import math
from dataclasses import dataclass

import numpy as np
from scipy import ndimage


@dataclass
class Grid:
    x0: float   # left edge of column 0
    y0: float   # front edge of row 0
    cell: float  # cell size in mm
    nx: int
    ny: int


def segments_of(wires, rings=None):
    """Contour segments as an (n, 4) array x0, y0, x1, y1; from the (m, 2) point rings the slicer keeps
    (fast), else read from closed polygon wires."""
    if rings is None:
        rings = [np.array([(v.Point.x, v.Point.y) for v in w.OrderedVertexes]) for w in wires]
    parts = [np.hstack([r, np.roll(r, -1, axis=0)]) for r in rings if len(r)]
    return np.vstack(parts) if parts else np.zeros((0, 4))


def make_grid(layers, cell):
    """One raster frame for all layers, so cells line up between layers; one empty cell of margin."""
    boxes = [w.BoundBox for layer in layers for w in layer.wires]
    if not boxes:
        return None
    x0 = min(b.XMin for b in boxes) - cell
    y0 = min(b.YMin for b in boxes) - cell
    nx = int(math.ceil((max(b.XMax for b in boxes) + cell - x0) / cell)) + 1
    ny = int(math.ceil((max(b.YMax for b in boxes) + cell - y0) / cell)) + 1
    return Grid(x0, y0, cell, nx, ny)


def rasterize(wires, grid, rings=None, strict=False):
    """Boolean raster [row, column] of the layer. Default (conservative, for overhangs): cell centres
    inside (even-odd, so holes and islands work) plus every cell a contour passes through, so thin walls
    are not lost. strict=True (for skins): only inside cells the contour does not touch."""
    inside, touched = _inside_touched(wires, grid, rings)
    return inside & ~touched if strict else inside | touched


def _inside_touched(wires, grid, rings=None):
    """(cells whose centre is inside, cells a contour passes through): both rasters come from these."""
    inside = np.zeros((grid.ny, grid.nx), dtype=bool)
    segs = segments_of(wires, rings)
    if not len(segs):
        return inside, inside.copy()
    ax, ay, bx, by = segs.T
    centres_x = grid.x0 + (np.arange(grid.nx) + 0.5) * grid.cell
    for row in range(grid.ny):
        y = grid.y0 + (row + 0.5) * grid.cell
        hit = (ay > y) != (by > y)
        if not hit.any():
            continue
        xs = np.sort(ax[hit] + (y - ay[hit]) * (bx[hit] - ax[hit]) / (by[hit] - ay[hit]))
        inside[row] = np.searchsorted(xs, centres_x) % 2 == 1  # odd number of crossings to the left
    # cells touched by the contour: sample every segment at half a cell, all segments at once
    steps = np.maximum(1, np.ceil(np.hypot(bx - ax, by - ay) / (grid.cell / 2)).astype(int))
    seg = np.repeat(np.arange(len(segs)), steps + 1)
    first = np.repeat(np.cumsum(steps + 1) - (steps + 1), steps + 1)
    t = (np.arange(len(seg)) - first) / steps[seg]
    cols = np.clip(((ax[seg] + t * (bx - ax)[seg] - grid.x0) / grid.cell).astype(int), 0, grid.nx - 1)
    rows = np.clip(((ay[seg] + t * (by - ay)[seg] - grid.y0) / grid.cell).astype(int), 0, grid.ny - 1)
    touched = np.zeros_like(inside)
    touched[rows, cols] = True
    return inside, touched


class Rasters:
    """Both rasters of every layer, built once on first use; only the most recent ones are kept,
    so a large bed with many layers does not fill the memory."""

    def __init__(self, layers, cell, keep=16):
        self.layers = layers
        self.grid = make_grid(layers, cell)
        self.keep = keep
        self._cache = {}

    def get(self, i):
        """(conservative, strict) raster of layer i; empty rasters outside the layer range."""
        if i not in self._cache:
            layer = self.layers[i] if 0 <= i < len(self.layers) else None
            wires = layer.wires if layer is not None else []
            rings = layer.rings if layer is not None and layer.rings else None
            inside, touched = _inside_touched(wires, self.grid, rings)  # once for both rasters
            self._cache[i] = (inside | touched, inside & ~touched)
            if len(self._cache) > self.keep:
                del self._cache[next(iter(self._cache))]  # oldest first
        return self._cache[i]


def _bridge_angle(below, rows, cols):
    """Print angle across the gap if the floating part (bounding box rows x cols) rests on material
    below on two opposite sides, else None.
    shortcut: checks the four sides of the bounding box only; enough for straight bridges."""
    ny, nx = below.shape
    left = cols.start > 0 and below[rows, cols.start - 1].any()
    right = cols.stop < nx and below[rows, cols.stop].any()
    front = rows.start > 0 and below[rows.start - 1, cols].any()
    back = rows.stop < ny and below[rows.stop, cols].any()
    if left and right and (not (front and back) or cols.stop - cols.start <= rows.stop - rows.start):
        return 0.0   # lines along X span the gap
    if front and back:
        return 90.0  # lines along Y
    return None


def mask_loops(mask):
    """Boundary of a boolean mask as closed loops of lattice points (column, row), interior on the left:
    outer boundaries counter-clockwise, holes clockwise. Straight runs are merged to their corners."""
    from collections import defaultdict
    ny, nx = mask.shape
    p = np.pad(mask, 1)
    out = defaultdict(list)
    # horizontal cell edges at lattice row r between mask rows r-1 and r
    up, down = p[1:, 1:-1], p[:-1, 1:-1]
    for r, c in zip(*np.nonzero(up & ~down)):
        out[(c, r)].append((c + 1, r))
    for r, c in zip(*np.nonzero(down & ~up)):
        out[(c + 1, r)].append((c, r))
    # vertical cell edges at lattice column c between mask columns c-1 and c
    right, left = p[1:-1, 1:], p[1:-1, :-1]
    for r, c in zip(*np.nonzero(right & ~left)):
        out[(c, r + 1)].append((c, r))
    for r, c in zip(*np.nonzero(left & ~right)):
        out[(c, r)].append((c, r + 1))
    loops = []
    while out:
        start = next(iter(out))
        loop, cur = [start], start
        prev = None
        while True:
            ends = out[cur]
            if prev is not None and len(ends) > 1:
                d = (cur[0] - prev[0], cur[1] - prev[1])
                # where cells touch only at a corner, turn left; the loops still share that point (_apart)
                order = [(-d[1], d[0]), d, (d[1], -d[0])]
                ends.sort(key=lambda e: order.index((e[0] - cur[0], e[1] - cur[1])))
            nxt = ends.pop(0)
            if not ends:
                del out[cur]
            prev, cur = cur, nxt
            if cur == start:
                break
            loop.append(cur)
        for part in _split_loop(loop):
            # keep only corners
            pts = np.array(part)
            before = pts - np.roll(pts, 1, axis=0)
            after = np.roll(pts, -1, axis=0) - pts
            corner = (before[:, 0] * after[:, 1] - before[:, 1] * after[:, 0]) != 0
            loops.append(pts[corner])
    return loops


PINCH = 0.005  # mm; corners several loops share are cut off this far (Path.Area: < 0.002 mm still wrong)


def _apart(loops, pinch):
    """Loops as float arrays; at a lattice point that several loops pass (cells or holes touching only at a
    corner) each loop's corner is cut off pinch (in cells) along both edges. Path.Area gets loops that touch
    in a point wrong (fills holes, drops cells), also when they are closer than about 1e-4 mm; apart, it is
    exact up to pinch² / 2 a cut."""
    from collections import Counter
    count = Counter(map(tuple, (p for loop in loops for p in loop)))
    out = []
    for loop in loops:
        loop = loop.astype(float)
        if any(count[tuple(p)] > 1 for p in loop):
            before, after = np.roll(loop, 1, axis=0), np.roll(loop, -1, axis=0)
            pts = []
            for p, a, b in zip(loop, before, after):
                if count[tuple(p)] > 1:
                    pts += [p + pinch * (a - p) / np.hypot(*(a - p)), p + pinch * (b - p) / np.hypot(*(b - p))]
                else:
                    pts.append(p)
            loop = np.array(pts)
        out.append(loop)
    return out


def _split_loop(loop):
    """A loop that passes a lattice point twice (a hole touching the outer boundary at a corner) as
    separate loops; Path.Area fills the hole of such a self-touching wire, at random."""
    parts, stack, seen = [], [], {}
    for p in loop:
        if p in seen:
            i = seen[p]
            parts.append(stack[i:])  # closed from p back to p
            for q in stack[i + 1:]:
                del seen[q]
            del stack[i + 1:]
        else:
            seen[p] = len(stack)
            stack.append(p)
    return parts + [stack]


def mask_to_region(mask, grid, z, row0=0, col0=0):
    """Cells of mask (placed at row0, col0 of the grid) as Part face(s) at height z, or None.
    The boundary is traced directly (mask_loops): Path.Area did not unite many touching cell
    rectangles reliably (too much area with the non-zero rule, too little with even-odd)."""
    import Path
    wires = mask_wires(mask, grid, z, row0, col0)
    if wires is None:
        return None
    area = Path.Area(Fill=1)
    area.add(wires)
    shape = area.getShape()
    return shape if not shape.isNull() and shape.Faces else None


def mask_wires(mask, grid, z, row0=0, col0=0, smooth=False):
    """Boundary of the cells of mask as a compound of closed wires at height z, or None. An Area boolean
    takes it as it is, so building faces first (mask_to_region) is only needed where faces are kept.
    smooth: staircases simplified to one cell's deviation; far fewer corners make later Area booleans
    much faster, but the area is no longer the exact cell count."""
    if not mask.any():
        return None
    import FreeCAD
    import Part
    from FDMSlicer import simplify_ring
    wires = []
    for loop in _apart(mask_loops(mask), PINCH / grid.cell):
        if smooth:
            loop = simplify_ring(loop.astype(float), 1.0)  # in cells; 1 collapses 45° stairs to a line
            x, y = loop.T
            if abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) < 2:  # under one cell: a flat strip
                continue
        pts = [FreeCAD.Vector(grid.x0 + (col0 + c) * grid.cell, grid.y0 + (row0 + r) * grid.cell, z) for c, r in loop]
        wires.append(Part.makePolygon(pts + pts[:1]))
    return Part.Compound(wires) if wires else None


def analyse(layers, threshold_angle, rasters, tick=lambda: None):
    """Per layer: (overhang region or None, [(bridge boundary wires, angle)]).
    A voxel overhangs when the layer below has no material within height / tan(threshold_angle)
    (OrcaSlicer's support_threshold_angle); it floats when nothing is right below it. A floating group
    that rests on material on two opposite sides is a bridge and needs no support."""
    grid = rasters.grid
    cell = grid.cell if grid is not None else 0
    result = []
    below = None
    for i, layer in enumerate(layers):
        tick()
        here = rasters.get(i)[0] if grid is not None else None
        if below is None or here is None:
            result.append((None, []))
            below = here
            continue
        z = layer.z - layer.height / 2
        reach = layer.height / math.tan(math.radians(max(threshold_angle, 1)))
        r = int(math.ceil(reach / cell - 1e-9))
        # shortcut: square neighbourhood, a little generous on the diagonals compared to a round offset
        near = ndimage.binary_dilation(below, structure=np.ones((2 * r + 1, 2 * r + 1), bool)) if r else below
        floating = here & ~below
        overhang = here & ~near
        labels, _ = ndimage.label(floating)  # groups of edge-connected floating cells
        bridges = []
        for k, box in enumerate(ndimage.find_objects(labels), start=1):
            rows, cols = box
            angle = _bridge_angle(below, rows, cols)
            if angle is None:
                continue
            group = labels[box] == k
            overhang[box] &= ~group  # a bridge carries itself, no support
            wires = mask_wires(group, grid, z, rows.start, cols.start)  # only cut with inner, no face needed
            if wires is not None:
                bridges.append((wires, angle))
        result.append((mask_to_region(overhang, grid, z), bridges))
        below = here
    return result
