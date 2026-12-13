# Start: "C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" tests\test_preview.py
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import FDMPlate

# a straight line of 3 points: 3 octagons, 2 x 8 quads around the 2 segments
coords, quads = FDMPlate.tube_mesh([(0, 0, 0.1), (5, 0, 0.1), (10, 0, 0.1)], 0.4, 0.2)
assert coords.shape == (3 * 8, 3) and quads.shape == (2 * 8, 4), (coords.shape, quads.shape)
assert quads.max() == len(coords) - 1 and quads.min() == 0
# cross-section: line width across (Y), layer height up (Z), centred on the line
assert abs(coords[:, 1].max() - 0.2) < 1e-9 and abs(coords[:, 1].min() + 0.2) < 1e-9
assert abs(coords[:, 2].max() - 0.2) < 1e-9 and abs(coords[:, 2].min()) < 1e-9
assert abs(coords[:, 0].max() - 10) < 1e-9  # no width along the line

node = FDMPlate._mesh_node([(coords, quads), (coords, quads)], FDMPlate.KIND_COLORS["outer_wall"])
assert node.getNumChildren() == 3

print("test_preview: ok")
