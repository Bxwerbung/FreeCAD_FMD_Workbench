"""Slicer stage 3+: G-code text from the sliced layers (FDMSlicer). No GUI, no file dialogs.

Marlin dialect, relative extrusion (M83). Plan: docs/slicer_pipeline.md.
"""
import math

# shortcut: fixed retraction; move it into printer.json once more printers are used
RETRACT_LENGTH = 0.8   # mm of filament
RETRACT_SPEED = 40.0   # mm/s
RETRACT_MIN_TRAVEL = 1.0  # mm; shorter travels inside the part need no retraction
Z_HOP = 0.0
# tool change, read off a file sliced by Flashforge's own slicer (docs/plans/G_nozzle_per_body.md)
CHANGE_RETRACT = 2.0   # mm of filament
CHANGE_LIFT = 0.4      # mm the nozzle goes up for it
CHANGE_TIME = 7.0      # s
STANDBY_DROP = 100.0   # °C a waiting nozzle is kept cooler
PREHEAT_TIME = 20.0    # s before its turn a waiting nozzle is heated again
SEGMENT_DEFLECTION = 0.01  # mm; arcs from offsets are printed as short lines
# cooling and acceleration, OrcaSlicer defaults; shortcut: fixed values, not per filament or printer yet
MIN_LAYER_TIME = 8.0        # s; faster layers are printed slower (slow_down_layer_time)
SLOW_DOWN_MIN_SPEED = 10.0  # mm/s; never slower than this for it (slow_down_min_speed)
FAN_OFF_LAYERS = {"PETG": 3, "PCTG": 3}  # layers without part cooling per filament type (close_fan_the_first_x_layers), else 1
FIRST_LAYER_ACCELERATION = 500.0  # mm/s² (initial_layer_acceleration)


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
    def __init__(self, offset, filaments, process, nozzle=1):
        self.lines = []
        self.times = []     # estimated seconds since the start after each entry of lines
        self.clock = 0.0
        self.filaments = filaments  # one per nozzle
        self.nozzle = nozzle        # number of the nozzle in use, from 1; the G-code counts from T0
        self.changes = []   # (index in lines of the T command, old nozzle, new nozzle, time)
        self.used = {}      # nozzle -> mm of filament printed
        self.fan = False
        self.dx, self.dy = offset
        self.process = process
        self.pos = None  # current XY in plate coordinates
        self.retracted = {}  # nozzle -> mm its filament is pulled back
        self.print_time = 0.0  # seconds spent extruding (the rest of clock is travel, retraction, tool changes)
        self.slow = 1.0        # print moves run this many times slower (minimum layer time)

    def mark(self):
        """State to go back to with back(): to write a layer again, slower."""
        return len(self.lines), len(self.changes), dict(self.__dict__, retracted=dict(self.retracted), used=dict(self.used))

    def back(self, mark):
        lines, changes, state = mark
        del self.lines[lines:], self.times[lines:], self.changes[changes:]
        self.__dict__.update(state)

    @property
    def filament(self):
        return self.filaments[self.nozzle - 1]

    def emit(self, text, seconds=0.0):
        self.lines.append(text)
        self.clock += seconds
        self.times.append(self.clock)

    def xy(self, p):
        return f"X{p.x + self.dx:.3f} Y{p.y + self.dy:.3f}"

    def travel(self, p):
        if self.pos is not None and self.pos.distanceToPoint(p) < 1e-6:
            return
        far = self.pos is None or self.pos.distanceToPoint(p) >= RETRACT_MIN_TRAVEL
        if far:
            self.retract(RETRACT_LENGTH)
        self.go(p)

    def retract(self, length):
        """Pull the filament back to length, if it is not already."""
        missing = length - self.retracted.get(self.nozzle, 0.0)
        if missing > 1e-9:
            self.emit(f"G1 E-{missing:.3f} F{RETRACT_SPEED * 60:.0f}", missing / RETRACT_SPEED)
            self.retracted[self.nozzle] = length

    def go(self, p):
        speed = self.process.speed.travel_speed
        self.emit(f"G0 {self.xy(p)} F{speed * 60:.0f}", self.pos.distanceToPoint(p) / speed if self.pos is not None else 0.0)
        self.pos = p

    def change(self, nozzle, z, point=None):
        """Put on another nozzle above point (the purge on the prime tower; None: right here).
        The printer fetches the head, applies its offset and returns to where it was. The T line must be nothing
        but T and the number: the firmware compares the whole line."""
        self.retract(CHANGE_RETRACT)
        self.emit(f"G1 Z{z + CHANGE_LIFT:.3f} F600")
        if point is not None:
            self.go(point)
        self.changes.append((len(self.lines), self.nozzle, nozzle, self.clock))
        self.emit(f"T{nozzle - 1}", CHANGE_TIME)
        self.nozzle = nozzle
        self.emit(f"M109 S{self.filament.firstlayer_nozzle_tmp:.0f} T{nozzle - 1}")
        self.emit("G90\nM83")  # whatever the printer's own change routine left behind
        if self.fan:
            self.emit("M106 S255")
        if point is not None:
            self.go(point)
        self.emit(f"G1 Z{z:.3f} F600")

    def plan_heat(self, begin):
        """Insert the M104 lines for the nozzles not in use: cooler while waiting, hot again PREHEAT_TIME before
        their turn, off after the last one. begin: index of the first line after the start code."""
        import bisect
        inserts, idle = [], {}
        for index, old, new, time in self.changes:
            temp = self.filaments[new - 1].firstlayer_nozzle_tmp
            since, start = idle.pop(new, (None, 0.0))
            if since is None or time - start > 2 * PREHEAT_TIME:  # a shorter break: it just stays hot
                if since is not None:
                    inserts.append((since, f"M104 S{max(0, temp - STANDBY_DROP):.0f} T{new - 1} ; waiting"))
                at = bisect.bisect_left(self.times, time - PREHEAT_TIME)
                inserts.append((min(index, max(at, begin, (since or 0) + 1)), f"M104 S{temp:.0f} T{new - 1} ; preheat"))
            idle[old] = (index, time)
        inserts += [(index, f"M104 S0 T{n - 1} ; not needed any more") for n, (index, _) in idle.items()
                    if n != self.nozzle]
        for index, text in sorted(inserts, key=lambda e: e[0], reverse=True):
            self.lines.insert(index, text)

    def extrude_path(self, points, width, height, speed, flow=1.0):
        """Print along points (first point = start); travels there first. flow scales the extrusion."""
        self.travel(points[0])
        back = self.retracted.pop(self.nozzle, 0.0)
        if back:
            self.emit(f"G1 E{back:.3f} F{RETRACT_SPEED * 60:.0f}", back / RETRACT_SPEED)
        speed = capped_speed(speed, width, height, self.filament.max_volumetric_flow)
        speed = max(speed / self.slow, min(speed, SLOW_DOWN_MIN_SPEED))
        self.emit(f"G1 F{speed * 60:.0f}")
        for p in points[1:]:
            length = self.pos.distanceToPoint(p)
            if length < 1e-6:
                continue
            e = flow * extrusion(length, width, height, self.filament.filament_diameter)
            self.emit(f"G1 {self.xy(p)} E{e:.5f}", length / speed)
            self.print_time += length / speed
            self.used[self.nozzle] = self.used.get(self.nozzle, 0.0) + e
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
                  "support": "sparse_infill_speed", "prime_tower": "inner_wall_speed", "brim": "initial_layer_speed", "skirt": "initial_layer_speed"}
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


def layer_steps(layer, process, first, edits=None):
    """What each nozzle prints in a layer, in print order: [(nozzle, groups as from layer_groups)]. The first group
    of a nozzle put on in this layer is its purge on the prime tower."""
    import FDMTower
    q = process.quality
    width = q.initial_layer_line_width if first else q.line_width
    speed = _speed("prime_tower", process.speed, first)
    tools = layer.tools or (sorted(FDMTower.tools_of(layer)) if layer.parts else [layer.nozzle])
    steps = []
    for nozzle in tools:
        tower = [[(w, "prime_tower", width, speed, None) for w, n, purge in layer.tower if n == nozzle and purge is p]
                 for p in (True, False)]
        groups = layer_groups(layer, process, first, edits, nozzle if layer.parts else None)
        steps.append((nozzle, [g for g in tower if g] + groups))
    return steps


def layer_groups(layer, process, first, edits=None, nozzle=None):
    """Paths of one layer as groups in print order; each group is a list of (wire, kind, width, speed, edit).
    Order: skirt/brim, inner walls, outer wall (it leans on the inner ones, OrcaSlicer default), then
    infill, skins, bridges, support, ironing. Inside a group the order is free (see order_group).
    edits: {(kind, index): edit dict} of this layer (see FDMJob.path_edits): "delete", "kind", "speed",
    "flow", "seam" [x, y]; edit is that dict or None.
    nozzle: only the paths this nozzle prints (None: all)."""
    import FDMSlicer
    q, s = process.quality, process.speed
    width = q.initial_layer_line_width if first else q.line_width
    by_wire = _edits_by_wire(layer, edits) if edits else {}
    groups = {}

    def add(key, wire, kind):
        e = by_wire.get(id(wire))
        if e and e.get("delete") or nozzle is not None and FDMSlicer.nozzle_of(layer, wire, kind) != nozzle:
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


def make_gcode(layers, process, printer, filaments, edits=None):
    """Complete G-code text for the layers. filaments: one per nozzle of the printer, or a single one for all.
    edits: path edits per layer index, {i: {(kind, index): edit}}."""
    steps = [layer_steps(layer, process, i == 0, (edits or {}).get(i)) for i, layer in enumerate(layers)]
    used = sorted({nozzle for s in steps for nozzle, _ in s}) or [1]
    if not isinstance(filaments, (list, tuple)):
        filaments = [filaments] * max(used[-1], len(printer.nozzles))
    start_nozzle = next((s[0][0] for s in steps if s), 1)
    filament = filaments[start_nozzle - 1]
    values = {"bed": f"{max(filaments[n - 1].firstlayer_headbed_tmp for n in used):.0f}",
              "nozzle": f"{filament.firstlayer_nozzle_tmp:.0f}", "tool": str(start_nozzle - 1),
              # filament feed in mm/min at the filament's max volumetric flow, for purge lines
              "max_e_feed": f"{filament.max_volumetric_flow / (math.pi * filament.filament_diameter ** 2 / 4) * 60:.0f}"}
    w = _Writer(origin_offset(printer), filaments, process, start_nozzle)
    w.emit(f"; generated by FreeCAD FDM workbench, process: {process.name}")
    w.emit(f"; layers: {len(layers)}")
    start = printer.start_gcode
    for key, value in values.items():  # replace, not format: user G-code may contain other braces
        start = start.replace("{" + key + "}", value)
    w.emit(start.rstrip())
    w.emit("G90 ; absolute XYZ\nM83 ; relative extrusion, the paths below need it")
    if len(printer.nozzles) > 1:  # also when the start code names another nozzle; Flashforge's slicer repeats it too
        w.emit(f"T{start_nozzle - 1}")
        w.emit(f"M109 S{values['nozzle']} T{start_nozzle - 1}")
    begin = len(w.lines)
    fan_layer = FAN_OFF_LAYERS.get(getattr(filament, "type", ""), 1)
    for i, layer in enumerate(layers):
        mark, clock, printing = w.mark(), w.clock, w.print_time
        _write_layer(w, i, layer, steps[i], process, fan_layer)
        took, printed = w.clock - clock, w.print_time - printing
        if took < MIN_LAYER_TIME and printed > 0:  # too short to cool down: write it again, slower
            w.back(mark)
            w.slow = (MIN_LAYER_TIME - (took - printed)) / printed
            _write_layer(w, i, layer, steps[i], process, fan_layer)
            w.slow = 1.0
    w.plan_heat(begin)
    w.emit("M106 S0 ; part cooling fan off")
    w.emit(printer.end_gcode.rstrip())
    header = _header(w, layers, printer, filaments) if len(printer.nozzles) > 1 else []
    return "\n".join(header + w.lines) + "\n"


def _write_layer(w, i, layer, steps, process, fan_layer):
    """G-code of layer i into w."""
    w.emit(f";LAYER:{i}")
    w.emit(f"G1 Z{layer.z:.3f} F600")
    if i == 0:
        w.emit(f"M204 S{FIRST_LAYER_ACCELERATION:.0f} ; first layer acceleration")
    elif i == 1:
        w.emit(f"M204 S{process.speed.default_acceleration:.0f}")
    if i == fan_layer:
        w.emit("M106 S255 ; part cooling fan on")
        w.fan = True
    marked = None
    for nozzle, groups in steps:
        if nozzle != w.nozzle:
            purge = next((wire for wire, n, is_purge in layer.tower if is_purge and n == nozzle), None)
            w.change(nozzle, layer.z, wire_points(purge)[0] if purge is not None else None)
        for group in groups:
            ordered, _ = order_group(group, w.pos, process.quality.seam_position)
            for points, kind, width, speed, e in ordered:
                if (kind, width) != marked:  # preview markers like OrcaSlicer / Cura (see read_gcode)
                    w.emit(f";TYPE:{kind}")
                    w.emit(f";WIDTH:{width:.3f}")
                    marked = (kind, width)
                w.extrude_path(points, width, layer.height, speed, (e or {}).get("flow", FLOW.get(kind, 1.0)))


def _header(w, layers, printer, filaments):
    """File header like Flashforge's slicer writes it: which nozzles are used, with filament, color and amount.
    Whether the printer needs it is not known."""
    every = range(1, len(printer.nozzles) + 1)
    used = [n for n in every if w.used.get(n)]
    length = {n: w.used.get(n, 0.0) for n in every}
    volume = {n: length[n] * math.pi * filaments[n - 1].filament_diameter ** 2 / 4 / 1000 for n in every}  # cm³
    grams = {n: volume[n] * filaments[n - 1].density for n in every}
    minutes, seconds = divmod(round(w.clock), 60)

    def row(values):
        return ", ".join(f"{v:.2f}" for v in values)

    lines = ["; HEADER_BLOCK_START", f"; total layer number: {len(layers)}",
             "; filament_density: " + ",".join(f"{filaments[n - 1].density:g}" for n in every),
             "; filament_diameter: " + ",".join(f"{filaments[n - 1].filament_diameter:g}" for n in every),
             f"; max_z_height: {max((layer.z for layer in layers), default=0):.2f}",
             "; filament: " + ",".join(map(str, used)), "; HEADER_BLOCK_END", "",
             "; filament used [mm] = " + row(length.values()), "; filament used [cm3] = " + row(volume.values()),
             "; filament used [g] = " + row(grams.values())]
    lines += [f'; <filament id="{n}" tray_info_idx="" type="{filaments[n - 1].type}" color="{printer.nozzles[n - 1].color}"'
              f' used_m="{length[n] / 1000:.2f}" used_g="{grams[n]:.2f}" />' for n in used]
    return lines + [f"; total filament used [g] = {sum(grams.values()):.2f}", f"; total filament change = {len(w.changes)}",
                    f"; total layers count = {len(layers)}",
                    f"; estimated printing time (normal mode) = {minutes}m {seconds}s", ""]


def read_gcode(text):
    """Toolpaths of G-code made by make_gcode, per layer: [(kind, width, z, [(x, y), ...], nozzle)].
    kind "travel" for moves without extrusion; coordinates as in the file (printer coordinates); nozzle from 1."""
    layers, kind, width, z, pos, nozzle = [], "travel", 0.4, 0.0, None, 1
    for line in text.splitlines():
        if line.startswith(";LAYER:"):
            layers.append([])
        elif line.startswith(";TYPE:"):
            kind = line[6:]
        elif line.startswith(";WIDTH:"):
            width = float(line[7:])
        elif line[:1] == "T" and line[1:].isdigit():
            nozzle = int(line[1:]) + 1
        elif line.startswith(("G0 ", "G1 ")) and layers:
            words = {w[0]: float(w[1:]) for w in line.split(";")[0].split()[1:]}
            z = words.get("Z", z)
            if "X" not in words:
                continue
            new = (words["X"], words["Y"])
            move = kind if words.get("E", 0) > 0 else "travel"
            path = layers[-1][-1] if layers[-1] else None
            if path is None or path[0] != move or path[3][-1] != pos or path[2] != z \
                    or path[4] != nozzle:
                path = (move, width, z, [pos or new], nozzle)
                layers[-1].append(path)
            path[3].append(new)
            pos = new
    return layers
