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
