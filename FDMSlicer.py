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
CLOSE_TOLERANCE = 1e-3  # mm; a polyline whose ends are this close counts as closed


@dataclass
class Layer:
    z: float           # top of the layer, where the nozzle prints
    height: float      # layer thickness
    wires: list = field(default_factory=list)  # closed Part.Wire contours (outer boundaries and holes)
    walls: list = field(default_factory=list)  # walls[k] = wires of wall loop k; walls[0] is the outer wall
    inner: object = None  # Part face(s) left inside the walls, for infill and skins (stage 4); None = empty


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
                                  AngularDeflection=0.1)


def contours(mesh, z):
    """Closed contours of mesh in the plane at height z, as Part wires; open polylines are dropped."""
    import Part
    wires = []
    for points in mesh.crossSections([((0, 0, z), (0, 0, 1))], 1e-6, True)[0]:
        if len(points) < 3 or points[0].distanceToPoint(points[-1]) > CLOSE_TOLERANCE:
            continue  # open: the mesh has a hole here (not watertight)
        wires.append(Part.makePolygon(list(points[:-1]) + [points[0]]))
    return wires


def region(wires):
    """Face(s) enclosed by the contours; nesting decides what is a hole (and an island inside a hole)."""
    import Part
    if not wires:
        return None
    return Part.makeFace(wires, "Part::FaceMakerBullseye")


def _area(shape):
    import Path
    area = Path.Area()
    area.add(shape)
    return area


def make_walls(layer, wall_loops, line_width):
    """Fill layer.walls with wall_loops inward loops at line_width and layer.inner with the rest.
    The first loop runs half a line width inside the contour, so the printed line ends on the contour."""
    face = region(layer.wires)
    if face is None or wall_loops < 1:
        layer.inner = face
        return layer
    area = _area(face)
    # one offset per loop, so the outer wall stays apart from the inner ones (other speed in G-code)
    layer.walls = [list(area.makeOffset(offset=-line_width * (k + 0.5)).Wires) for k in range(wall_loops)]
    layer.walls = [loop for loop in layer.walls if loop]  # thin parts: inner loops may vanish
    rest = area.makeOffset(offset=-line_width * wall_loops)  # boundary of what the walls leave free
    layer.inner = region(list(rest.Wires))
    return layer


def slice_plate(plate, quality):
    """All layers of the models on plate; quality is the process's Quality section (layer heights)."""
    links = [o for o in FDMJob.models_folder(plate).Group if getattr(o, "LinkedObject", None) is not None]
    if not links:
        return []
    mesh = Mesh.Mesh()
    for link in links:
        mesh.addMesh(world_mesh(link))
    first = quality.initial_layer_print_height
    layers = []
    for i, top in enumerate(layer_tops(mesh.BoundBox.ZMax, quality.layer_height, first)):
        height = first if i == 0 else quality.layer_height
        # cut in the middle of the layer: never exactly on a flat top or bottom face
        layers.append(Layer(top, height, contours(mesh, top - height / 2)))
    return layers


def slice_process(plate, process):
    """Full pipeline for plate with a process profile; each stage adds to the layers."""
    layers = slice_plate(plate, process.quality)
    for i, layer in enumerate(layers):
        width = process.quality.initial_layer_line_width if i == 0 else process.quality.line_width
        make_walls(layer, process.strength.wall_loops, width)
    return layers
