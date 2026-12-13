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


def segments_of(wires):
    """Contour segments as an (n, 4) array x0, y0, x1, y1 of closed polygon wires."""
    rows = []
    for wire in wires:
        pts = [(v.Point.x, v.Point.y) for v in wire.OrderedVertexes]
        rows += [(*pts[i], *pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    return np.array(rows, dtype=float).reshape(-1, 4)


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


def rasterize(wires, grid):
    """Boolean raster [row, column] of the layer: cell centres inside (even-odd, so holes and islands
    work) plus every cell a contour passes through (conservative: thin walls are not lost)."""
    mask = np.zeros((grid.ny, grid.nx), dtype=bool)
    segs = segments_of(wires)
    if not len(segs):
        return mask
    ax, ay, bx, by = segs.T
    centres_x = grid.x0 + (np.arange(grid.nx) + 0.5) * grid.cell
    for row in range(grid.ny):
        y = grid.y0 + (row + 0.5) * grid.cell
        hit = (ay > y) != (by > y)
        if not hit.any():
            continue
        xs = np.sort(ax[hit] + (y - ay[hit]) * (bx[hit] - ax[hit]) / (by[hit] - ay[hit]))
        mask[row] = np.searchsorted(xs, centres_x) % 2 == 1  # odd number of crossings to the left
    # cells touched by the contour: sample every segment at half a cell
    lengths = np.hypot(bx - ax, by - ay)
    steps = np.maximum(1, np.ceil(lengths / (grid.cell / 2)).astype(int))
    t = np.concatenate([np.linspace(0, 1, s + 1) for s in steps])
    seg = np.repeat(np.arange(len(segs)), steps + 1)
    px = ax[seg] + t * (bx - ax)[seg]
    py = ay[seg] + t * (by - ay)[seg]
    cols = np.clip(((px - grid.x0) / grid.cell).astype(int), 0, grid.nx - 1)
    rows = np.clip(((py - grid.y0) / grid.cell).astype(int), 0, grid.ny - 1)
    mask[rows, cols] = True
    return mask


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


def mask_to_region(mask, grid, z, row0=0, col0=0):
    """Cells of mask (placed at row0, col0 of the grid) as Part face(s) at height z, or None.
    Runs of cells per row become one rectangle each, then Path.Area unites them."""
    if not mask.any():
        return None
    import FreeCAD
    import Part
    import Path
    V = FreeCAD.Vector
    # even-odd fill: the rectangles never overlap; the default non-zero rule gave too much area here
    area = Path.Area(SubjectFill=1)
    for r in np.flatnonzero(mask.any(axis=1)):
        line = np.concatenate([[False], mask[r], [False]])
        edges = np.flatnonzero(line[1:] != line[:-1])  # run starts and ends
        y0 = grid.y0 + (row0 + r) * grid.cell
        y1 = y0 + grid.cell
        for start, stop in zip(edges[::2], edges[1::2]):
            x0 = grid.x0 + (col0 + start) * grid.cell
            x1 = grid.x0 + (col0 + stop) * grid.cell
            area.add(Part.Face(Part.makePolygon([V(x0, y0, z), V(x1, y0, z), V(x1, y1, z), V(x0, y1, z), V(x0, y0, z)])))
    shape = area.getShape()  # faces already (Fill=Auto)
    return shape if not shape.isNull() and shape.Faces else None


def analyse(layers, threshold_angle, cell):
    """Per layer: (overhang region or None, [(bridge region, angle)]).
    A voxel overhangs when the layer below has no material within height / tan(threshold_angle)
    (OrcaSlicer's support_threshold_angle); it floats when nothing is right below it. A floating group
    that rests on material on two opposite sides is a bridge and needs no support."""
    grid = make_grid(layers, cell)
    result = []
    below = None
    for i, layer in enumerate(layers):
        here = rasterize(layer.wires, grid) if grid is not None else None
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
            face = mask_to_region(group, grid, z, rows.start, cols.start)
            if face is not None:
                bridges.append((face, angle))
        result.append((mask_to_region(overhang, grid, z), bridges))
        below = here
    return result
