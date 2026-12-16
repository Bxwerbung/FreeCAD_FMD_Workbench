"""Slicer stage 3+: G-code text from the sliced layers (FDMSlicer). No GUI, no file dialogs.

Marlin dialect, relative extrusion (M83). Plan: docs/slicer_pipeline.md.
"""
import math

# shortcut: fixed retraction; move it into printer.json once more printers are used
RETRACT_LENGTH = 0.8   # mm of filament
RETRACT_SPEED = 40.0   # mm/s
RETRACT_MIN_TRAVEL = 1.0  # mm; shorter travels inside the part need no retraction
Z_HOP = 0.0
SEGMENT_DEFLECTION = 0.01  # mm; arcs from offsets are printed as short lines


def line_area(width, height):
    """Cross-section of a printed line: rectangle with round ends (Slic3r / OrcaSlicer formula)."""
    return (width - height) * height + math.pi * height * height / 4


def extrusion(length, width, height, filament_diameter):
    """Filament length (E) for a printed line of this length, width and height."""
    filament_area = math.pi * filament_diameter * filament_diameter / 4
    return length * line_area(width, height) / filament_area


def capped_speed(speed, width, height, max_volumetric_flow):
    """Speed in mm/s, lowered so the hotend can melt enough plastic (mm³/s)."""
    if max_volumetric_flow <= 0:
        return speed
    return min(speed, max_volumetric_flow / line_area(width, height))


def origin_offset(printer):
    """Shift from plate coordinates (centre = 0, 0) to printer coordinates."""
    if printer.origin == "center":
        return 0.0, 0.0
    return printer.dimensions.width / 2, printer.dimensions.depth / 2


class _Writer:
    def __init__(self, offset, filament, process):
        self.lines = []
        self.dx, self.dy = offset
        self.filament = filament
        self.process = process
        self.pos = None  # current XY in plate coordinates
        self.retracted = False

    def emit(self, text):
        self.lines.append(text)

    def xy(self, p):
        return f"X{p.x + self.dx:.3f} Y{p.y + self.dy:.3f}"

    def travel(self, p):
        if self.pos is not None and self.pos.distanceToPoint(p) < 1e-6:
            return
        far = self.pos is None or self.pos.distanceToPoint(p) >= RETRACT_MIN_TRAVEL
        if far and not self.retracted:
            self.emit(f"G1 E-{RETRACT_LENGTH:.3f} F{RETRACT_SPEED * 60:.0f}")
            self.retracted = True
        self.emit(f"G0 {self.xy(p)} F{self.process.speed.travel_speed * 60:.0f}")
        self.pos = p

    def extrude_path(self, points, width, height, speed, flow=1.0):
        """Print along points (first point = start); travels there first. flow scales the extrusion."""
        self.travel(points[0])
        if self.retracted:
            self.emit(f"G1 E{RETRACT_LENGTH:.3f} F{RETRACT_SPEED * 60:.0f}")
            self.retracted = False
        speed = capped_speed(speed, width, height, self.filament.max_volumetric_flow)
        self.emit(f"G1 F{speed * 60:.0f}")
        for p in points[1:]:
            length = self.pos.distanceToPoint(p)
            if length < 1e-6:
                continue
            e = flow * extrusion(length, width, height, self.filament.filament_diameter)
            self.emit(f"G1 {self.xy(p)} E{e:.5f}")
            self.pos = p


def wire_points(wire):
    """Points along a wire in order; closed wires end on their start point."""
    points = wire.discretize(Deflection=SEGMENT_DEFLECTION)
    if wire.isClosed() and points[0].distanceToPoint(points[-1]) > 1e-6:
        points.append(points[0])
    return points


def path_parts(wire, tolerance=1e-6):
    """Parts of a path as the user sees them: [("line" | "arc", start, end, [edges])] in wire order.
    Straight edges (also slanted ones) running on in the same direction are one part; every arc (circle edge
    from the Area offsets) is its own part."""
    parts = []
    for edge in wire.OrderedEdges:
        start, end = edge.Vertexes[0].Point, edge.Vertexes[-1].Point
        if edge.Orientation == "Reversed":
            start, end = end, start
        if edge.Curve.TypeId in ("Part::GeomLine", "Part::GeomLineSegment"):
            if parts and parts[-1][0] == "line":
                a, b = parts[-1][1], parts[-1][2]
                if (b - a).cross(end - start).Length <= tolerance * max((b - a).Length * (end - start).Length, 1)                         and (b - a).dot(end - start) > 0 and b.distanceToPoint(start) <= 1e-6:
                    parts[-1] = ("line", a, end, parts[-1][3] + [edge])
                    continue
            parts.append(("line", start, end, [edge]))
        else:
            parts.append(("arc", start, end, [edge]))
    return parts


# kinds without an own speed in process.json -> speed field used instead
SPEED_FALLBACK = {"solid_infill": "inner_wall_speed", "bridge": "outer_wall_speed",
                  "support": "sparse_infill_speed", "brim": "initial_layer_speed", "skirt": "initial_layer_speed"}
IRONING_SPEED = 30.0  # mm/s; shortcut: OrcaSlicer default, not in process.json yet
FLOW = {"ironing": 0.1}  # extrusion factor per kind; ironing only smooths the surface


def _speed(kind, s, first):
    if first:
        return s.initial_layer_speed
    if kind == "ironing":
        return IRONING_SPEED
    return getattr(s, kind + "_speed", None) or getattr(s, SPEED_FALLBACK.get(kind, "inner_wall_speed"))


def layer_kinds(layer):
    """Paths of a sliced layer (FDMSlicer.Layer) grouped by kind: {kind: [wire, ...]}.
    (kind, index in this list) names a path for path edits (FDMPaths)."""
    kinds = {}
    for wire, kind in layer.pre + layer.paths:
        kinds.setdefault(kind, []).append(wire)
    for k, loop in enumerate(layer.walls):
        kinds.setdefault("outer_wall" if k == 0 else "inner_wall", []).extend(loop)
    return kinds


EDIT_REACH = 1.0  # mm; a path edit only applies while its clicked point is this close to the path


def _edits_by_wire(layer, edits):
    """{id(wire): edit} for the edits of one layer ({(kind, index): edit}) whose point still lies on the path.
    shortcut: paths are named by kind and index; after re-slicing an edit is dropped unless its point fits."""
    import FreeCAD
    import Part
    out = {}
    for kind, wires in layer_kinds(layer).items():
        for n, wire in enumerate(wires):
            e = edits.get((kind, n))
            if e is None:
                continue
            point = e.get("point")
            if point and wire.distToShape(Part.Vertex(FreeCAD.Vector(point[0], point[1], wire.BoundBox.ZMin)))[0] > EDIT_REACH:
                continue
            out[id(wire)] = e
    return out


def layer_groups(layer, process, first, edits=None):
    """Paths of one layer as groups in print order; each group is a list of (wire, kind, width, speed, edit).
    Order: skirt/brim, inner walls, outer wall (it leans on the inner ones, OrcaSlicer default), then
    infill, skins, bridges, support, ironing. Inside a group the order is free (see order_group).
    edits: {(kind, index): edit dict} of this layer (see FDMJob.path_edits): "delete", "kind", "speed",
    "flow", "seam" [x, y]; edit is that dict or None."""
    q, s = process.quality, process.speed
    width = q.initial_layer_line_width if first else q.line_width
    by_wire = _edits_by_wire(layer, edits) if edits else {}
    groups = {}

    def add(key, wire, kind):
        e = by_wire.get(id(wire))
        if e and e.get("delete"):
            return
        kind = (e or {}).get("kind", kind)
        speed = (e or {}).get("speed") or _speed(kind, s, first)
        groups.setdefault(key, []).append((wire, kind, width, speed, e))

    for wire, kind in layer.pre:
        add(kind, wire, kind)
    for k in reversed(range(len(layer.walls))):
        for w in layer.walls[k]:
            add(f"wall{k}", w, "outer_wall" if k == 0 else "inner_wall")
    for wire, kind in layer.paths:
        add(kind, wire, kind)
    return list(groups.values())


def _seam_index(points, seam, pos):
    """Start vertex of a closed loop: back (max Y) for aligned/back, nearest to pos, or random.
    seam as (x, y): the vertex nearest to that point (a seam set by hand)."""
    ring = points[:-1]
    if isinstance(seam, (list, tuple)):
        return min(range(len(ring)), key=lambda i: (ring[i].x - seam[0]) ** 2 + (ring[i].y - seam[1]) ** 2)
    if seam == "nearest" and pos is not None:
        return min(range(len(ring)), key=lambda i: ring[i].distanceToPoint(pos))
    if seam == "random":
        import random
        return random.randrange(len(ring))
    return max(range(len(ring)), key=lambda i: (round(ring[i].y, 3), -ring[i].x))


def order_group(group, pos, seam):
    """Greedy nearest-first order of one group: closed loops start at their seam, open lines may run backwards.
    Returns [(points, kind, width, speed, edit)] and the end position."""
    items = [(wire_points(w), kind, width, speed, w.isClosed(), e) for w, kind, width, speed, e in group]
    ordered = []
    while items:
        best, best_d, best_pts = None, None, None
        for n, (pts, _, _, _, closed, e) in enumerate(items):
            if closed:
                k = _seam_index(pts, (e or {}).get("seam") or seam, pos)
                candidates = [pts[k:-1] + pts[:k] + [pts[k]]]
            else:
                candidates = [pts, pts[::-1]]
            for c in candidates:
                d = 0.0 if pos is None else c[0].distanceToPoint(pos)
                if best_d is None or d < best_d:
                    best, best_d, best_pts = n, d, c
        _, kind, width, speed, _, e = items.pop(best)
        ordered.append((best_pts, kind, width, speed, e))
        pos = best_pts[-1]
    return ordered, pos


def make_gcode(layers, process, printer, filament, edits=None):
    """Complete G-code text for the layers. edits: path edits per layer index, {i: {(kind, index): edit}}."""
    temps = {"bed": f"{filament.firstlayer_headbed_tmp:.0f}", "nozzle": f"{filament.firstlayer_nozzle_tmp:.0f}",
             # filament feed in mm/min at the filament's max volumetric flow, for purge lines
             "max_e_feed": f"{filament.max_volumetric_flow / (math.pi * filament.filament_diameter ** 2 / 4) * 60:.0f}"}
    w = _Writer(origin_offset(printer), filament, process)
    w.emit(f"; generated by FreeCAD FDM workbench, process: {process.name}")
    w.emit(f"; layers: {len(layers)}")
    start = printer.start_gcode
    for key, value in temps.items():  # replace, not format: user G-code may contain other braces
        start = start.replace("{" + key + "}", value)
    w.emit(start.rstrip())
    w.emit("G90 ; absolute XYZ\nM83 ; relative extrusion, the paths below need it")
    for i, layer in enumerate(layers):
        w.emit(f";LAYER:{i}")
        w.emit(f"G1 Z{layer.z:.3f} F600")
        if i == 1:
            w.emit("M106 S255 ; part cooling fan on from the second layer")
        marked = None
        for group in layer_groups(layer, process, i == 0, (edits or {}).get(i)):
            ordered, _ = order_group(group, w.pos, process.quality.seam_position)
            for points, kind, width, speed, e in ordered:
                if (kind, width) != marked:  # preview markers like OrcaSlicer / Cura (see read_gcode)
                    w.emit(f";TYPE:{kind}")
                    w.emit(f";WIDTH:{width:.3f}")
                    marked = (kind, width)
                w.extrude_path(points, width, layer.height, speed, (e or {}).get("flow", FLOW.get(kind, 1.0)))
    w.emit(printer.end_gcode.rstrip())
    return "\n".join(w.lines) + "\n"


def read_gcode(text):
    """Toolpaths of G-code made by make_gcode, per layer: [(kind, width, z, [(x, y), ...])].
    kind "travel" for moves without extrusion; coordinates as in the file (printer coordinates)."""
    layers, kind, width, z, pos = [], "travel", 0.4, 0.0, None
    for line in text.splitlines():
        if line.startswith(";LAYER:"):
            layers.append([])
        elif line.startswith(";TYPE:"):
            kind = line[6:]
        elif line.startswith(";WIDTH:"):
            width = float(line[7:])
        elif line.startswith(("G0 ", "G1 ")) and layers:
            words = {w[0]: float(w[1:]) for w in line.split(";")[0].split()[1:]}
            z = words.get("Z", z)
            if "X" not in words:
                continue
            new = (words["X"], words["Y"])
            move = kind if words.get("E", 0) > 0 else "travel"
            path = layers[-1][-1] if layers[-1] else None
            if path is None or path[0] != move or path[3][-1] != pos or path[2] != z:
                path = (move, width, z, [pos or new])
                layers[-1].append(path)
            path[3].append(new)
            pos = new
    return layers
