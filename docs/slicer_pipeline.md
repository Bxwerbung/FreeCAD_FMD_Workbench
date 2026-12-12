# Slicer pipeline idea: coarse-to-fine adaptive voxelization

Status: idea, not implemented yet.

## Approach (octree-style)

1. Start with a coarse grid over the build volume (e.g. 8 mm cells).
2. Classify each cell as empty, full, or mixed (surface crosses it).
3. Subdivide only mixed cells into 8 children; keep empty and full cells as they are.
4. Repeat until the target resolution is reached (e.g. 0.1 mm).

## Classification must be conservative

- SDF: a cell is uniform if |distance(center)| > half the cell diagonal.
- Triangle-box test (meshes): a cell with no intersecting triangle is uniform; its inside/outside state comes from one point test.
- Always check thin features before marking a coarse cell uniform, or thin walls get lost.

## Result

Large uniform regions stay coarse, detail is only refined near surfaces.
Store as an octree or sparse VDB grid and extract per-layer masks at each Z height for slicing.
