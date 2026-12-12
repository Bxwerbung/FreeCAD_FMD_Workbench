# Slicer pipeline

Status: idea, not implemented yet.

## Architecture: hybrid

Two representations with separate jobs:

1. **Exact contours for toolpaths.** Per layer, `shape.slice(FreeCAD.Vector(0, 0, 1), z)` on the exact
   B-rep, sampled at mid-layer height (`z + layer_height / 2`). Walls, infill and G-code are built from
   these contours. No rasterization, so no staircase edges and no loss of dimensional accuracy.
2. **Octree for analysis.** Answers *where* something special is needed: overhangs, bridges,
   top/bottom skins, support. 3D neighbourhood makes these lookups simple ("look at the voxel below").
3. **Transfer.** Analysis results are mapped per layer as regions onto the exact contours
   (e.g. "bridge speed here", "support here"). Toolpaths always come from the exact contours.

Why not voxels for everything: binary masks at 0.1 mm are too coarse for dimensional accuracy
(slicers work in micrometres) and need re-vectorization. Why not contours for everything: overhang/bridge
detection via polygon booleans between layers (PrusaSlicer/OrcaSlicer style) works but is more complex
and error-prone than neighbour lookups.

## Octree: coarse-to-fine adaptive voxelization

1. Start with a coarse grid over the build volume (e.g. 8 mm cells).
2. Classify each cell as empty, full, or mixed (surface crosses it).
3. Subdivide only mixed cells; keep empty and full cells as they are.
4. Repeat until the target resolution is reached (e.g. 0.1 mm in XY).

**Z aligned to layers.** Cell height in Z equals the layer height and cells are aligned to the layers,
so "the voxel below" is always exactly the previous layer. Refinement happens in XY only
(quadtree split per layer slab instead of 8 children).

Memory: a full 0.1 mm grid over 220 x 220 x 250 mm would be ~12 billion cells, so refining only near
surfaces is mandatory. Overhangs, bridges and skins only occur at surfaces, where the tree is fine anyway.

### Classification must be conservative

- SDF: a cell is uniform if |distance(center)| > half the cell diagonal. Only valid for a true
  distance (Lipschitz 1); an approximate SDF breaks this bound.
- Triangle-box test (meshes): a cell with no intersecting triangle is uniform; its inside/outside state
  comes from one point test. The point test needs a watertight mesh; for meshes with holes use the
  generalized winding number.
- Thin walls only get lost with point sampling; both tests above are already conservative.
- Store distance values, not only full/empty, so contours can be interpolated (marching squares)
  instead of read off as stairs where they are needed.

## Analysis on the octree

- **Overhang:** full voxel with empty below. The angle follows from the neighbours below.
  Limitation: at 0.2 mm layers a 45° overhang is only 0.2 mm offset per layer (2 cells at 0.1 mm),
  so angles are coarse (40° vs 50° differ by barely a cell). Good enough for support yes/no.
- **Bridge:** connected region of floating voxels in a layer (flood fill) whose boundary rests on full
  voxels on at least two sides.
- **Top/bottom skin:** voxel with empty space within the next N layers above (top) or below (bottom),
  N from `top_shell_layers` / `bottom_shell_layers`.
- **Support:** walk down from overhang voxels until the plate or the model is hit.

## Remaining pipeline steps

After contours and analysis:

1. Contours -> walls (inward offsets, `wall_loops`, `line_width`)
2. Infill, top and bottom skins
3. Support structures
4. Path ordering and travel moves
5. G-code with the values from `FDM_jsons/process.json`
