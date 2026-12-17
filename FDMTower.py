"""Order of the nozzles in every layer and the prime tower they purge on after a change. No GUI.

Plan and the tool change of the Creator 5 Pro: docs/plans/G_nozzle_per_body.md.
"""
import math

import FreeCAD

import FDMSlicer

PURGE_VOLUME = 30.0  # mm³ after every change (Flashforge profile: prime_volume)
TOWER_GAP = 3.0      # mm between the tower's brim and anything else on the plate
TOWER_BRIM = 3.0     # mm
EDGE = 5.0           # mm the brim stays away from the edge of the plate
SPARSE = 3.0         # mm between the lines that carry the purge lines of the layers above
# height of the tower -> least depth in mm, so it does not tip over
# shortcut: estimated, not measured; raise the depths if a tall tower wobbles
MIN_DEPTH = ((5, 100, 250), (5, 20, 40))


def tools_of(layer):
    """Numbers of the nozzles that print something in layer."""
    import FDMGcode
    return {FDMSlicer.nozzle_of(layer, w, kind) for kind, wires in FDMGcode.layer_kinds(layer).items() for w in wires}


def add(layers, process, dimensions):
    """Fill layer.tools (nozzles in print order) and layer.tower on plates with several nozzles.
    Every layer starts with the nozzle the last one ended with: one change less per layer."""
    if not any(layer.parts for layer in layers):
        return layers
    before, changes = None, []  # changes: per layer the nozzles that are put on, in order
    for layer in layers:
        used = tools_of(layer)
        layer.tools = ([before] if before in used else []) + sorted(used - {before})
        changes.append([n for k, n in enumerate(layer.tools) if k or before not in (None, n)])
        before = layer.tools[-1] if layer.tools else before
    if process.multimaterial.enable_prime_tower and any(changes):
        _build(layers, changes, process, dimensions)
    return layers


def _build(layers, changes, process, dimensions):
    import numpy as np
    import FDMGcode
    q = process.quality
    count = 1 + max(i for i, c in enumerate(changes) if c)  # layers up to the last change
    line = q.line_width
    width = max(process.multimaterial.prime_tower_width, 10.0)
    per_line = FDMGcode.line_area(line, q.layer_height) * (width - 2 * line)
    slot = math.ceil(PURGE_VOLUME / per_line) * line  # depth of one purge
    depth = max(max(map(len, changes)) * slot + 2 * line, float(np.interp(layers[count - 1].z, *MIN_DEPTH)))
    x0, y0 = _place(layers, width, depth, dimensions)
    x1, y1 = x0 + width, y0 + depth

    for i, layer in enumerate(layers[:count]):
        z = layer.z - layer.height / 2
        w = q.initial_layer_line_width if i == 0 else line
        if not layer.tools:  # nothing else to print in this layer, the tower still has to grow
            layer.tools = [next((l.tools[-1] for l in reversed(layers[:i]) if l.tools), layer.nozzle)]
        y = y0 + w
        for n in changes[i]:
            rows = [y + (k + 0.5) * w for k in range(max(1, int(slot / w + 1e-6)))]
            layer.tower.append((_zigzag(rows, x0 + w, x1 - w, z), n, True))
            y += slot
        base = [_rectangle(x0 + w / 2, y0 + w / 2, x1 - w / 2, y1 - w / 2, z)]
        if y1 - w - y > w:  # rest of the area: lines across, closed on the plate
            step = w if i == 0 else SPARSE
            n = max(2, int((width - 2 * w) / step))
            rows = [x0 + w + (k + 0.5) * (width - 2 * w) / n for k in range(n)]
            base.append(_zigzag(rows, y, y1 - w, z, turned=True))
        if i == 0:
            for k in range(round(TOWER_BRIM / w)):
                d = (k + 0.5) * w
                base.append(_rectangle(x0 - d, y0 - d, x1 + d, y1 + d, z))
        layer.tower += [(wire, layer.tools[0], False) for wire in base]


def _zigzag(rows, a, b, z, turned=False):
    """One open wire running from a to b and back along the rows (rows: Y values; turned: X values)."""
    import Part
    points = []
    for k, row in enumerate(rows):
        for t in ((a, b) if k % 2 == 0 else (b, a)):
            points.append(FreeCAD.Vector(row, t, z) if turned else FreeCAD.Vector(t, row, z))
    return Part.makePolygon(points)


def _rectangle(x0, y0, x1, y1, z):
    import Part
    return Part.makePolygon([FreeCAD.Vector(x, y, z) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))])


def _place(layers, width, depth, dimensions):
    """Front left corner of a free spot for the tower: as far back as possible, there nearest to the models.
    shortcut: models count as their bounding boxes, the tower never goes into a hole or a corner of an L."""
    import numpy as np
    boxes = [(*r.min(axis=0), *r.max(axis=0)) for layer in layers for r in layer.rings]
    shapes = [w for layer in layers for w, _ in layer.pre] + [l.support for l in layers if l.support is not None]
    boxes += [(b.XMin, b.YMin, b.XMax, b.YMax) for b in (s.BoundBox for s in shapes)]
    boxes = np.unique(np.round(np.array(boxes), 2), axis=0)
    middle = (boxes[:, 0].min() + boxes[:, 2].max()) / 2
    rim = TOWER_BRIM + EDGE
    xs = np.arange(-dimensions.width / 2 + rim, dimensions.width / 2 - rim - width + 1e-6, 2.0)
    ys = np.arange(dimensions.depth / 2 - rim - depth, -dimensions.depth / 2 + rim - 1e-6, -2.0)
    gap = TOWER_BRIM + TOWER_GAP
    for y in ys:
        for x in sorted(xs, key=lambda x: abs(x + width / 2 - middle)):
            if not ((boxes[:, 0] < x + width + gap) & (boxes[:, 2] > x - gap)
                    & (boxes[:, 1] < y + depth + gap) & (boxes[:, 3] > y - gap)).any():
                return float(x), float(y)
    from FDMi18n import tr
    raise FDMSlicer.SliceError(tr("msg.no_tower", width=f"{width:.0f}", depth=f"{depth:.0f}"))
