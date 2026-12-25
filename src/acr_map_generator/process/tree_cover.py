"""Where trees stand close together, from the classified point cloud: for the ground a land cover map is not sure of
(LandUseProvider.may_be_wood), out to the classes' whole band. The canopy step's tiles reach 25 m from the road only.

Only files on the disk are read (the provider's whole_files): the user's own, or what the stage's other steps downloaded.
Nothing is downloaded for this, so where no file is, the map stands as it is."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

from ..core import laz, registry
from ..core.area import Area

CELL = 2.0  # m
VEGETATION = (3, 4, 5)
TREE_H = 3.0  # m above the ground: a tree, as the canopy step has it
AROUND = 11  # cells: the share of trees is that of a square of 22 m, some crowns wide
SHARE = 0.5  # of it under trees: a wood
FILL = 5  # cells: how far a cell without ground points (dense trees) may take its ground from


def files(area: Area) -> list[Path]:
    """The point cloud files on the disk over the stage; [] where its provider keeps none that can be read whole."""
    try:
        pc = registry.select("pointcloud", area)
    except (LookupError, ValueError):
        return []
    return pc.whole_files(area) if hasattr(pc, "whole_files") else []


def woods(area: Area, line: np.ndarray, band: float, tile: float, keys: list[tuple[int, int]]) -> dict:
    """{(ix, iy): bool grid of CELL m cells, north up} of the tiles (tile x tile m) a file has points in: True where
    trees stand close together within `band` m of the line."""
    n = round(tile / CELL)
    west, south = min(k[0] for k in keys) * n, min(k[1] for k in keys) * n  # cells
    wide, high = (max(k[0] for k in keys) + 1) * n - west, (max(k[1] for k in keys) + 1) * n - south
    seen, tree = np.zeros((high, wide), bool), np.zeros((high, wide), bool)  # row 0: the south
    for f in files(area):
        x0, y0, x1, y1 = laz.bounds(f)
        near = line[(line[:, 0] > x0 - band) & (line[:, 0] < x1 + band)
                    & (line[:, 1] > y0 - band) & (line[:, 1] < y1 + band)]  # fmt: skip
        if not len(near):
            continue
        p = laz.near_whole(f, near, band)
        if len(p.x):
            _add(p, west, south, seen, tree)
    if not seen.any():
        return {}
    share = ndi.uniform_filter(tree.astype(np.float32), AROUND) / np.maximum(
        ndi.uniform_filter(seen.astype(np.float32), AROUND), 1e-6
    )
    wood = seen & (share >= SHARE)
    out = {}
    for ix, iy in keys:
        c, r = ix * n - west, iy * n - south
        if seen[r : r + n, c : c + n].any():
            out[ix, iy] = wood[r : r + n, c : c + n][::-1]
    return out


def _add(p, west: int, south: int, seen: np.ndarray, tree: np.ndarray) -> None:
    """One file's points, on the grid."""
    col, row = np.floor(p.x / CELL).astype(np.int64) - west, np.floor(p.y / CELL).astype(np.int64) - south
    ok = (col >= 0) & (col < seen.shape[1]) & (row >= 0) & (row < seen.shape[0])
    veg, ground = ok & np.isin(p.classification, VEGETATION), ok & np.isin(p.classification, laz.GROUND_CLASSES)
    if not ground.any():
        return
    both = veg | ground
    c0, r0 = col[both].min(), row[both].min()
    shape = (int(row[both].max() - r0) + 1, int(col[both].max() - c0) + 1)

    def at(k):
        return (row[k] - r0) * shape[1] + col[k] - c0

    size = shape[0] * shape[1]
    count = np.bincount(at(ground), minlength=size)
    height = np.bincount(at(ground), p.z[ground], minlength=size) / np.maximum(count, 1)
    top = np.full(size, -np.inf)
    np.maximum.at(top, at(veg), p.z[veg])
    count, height, top = count.reshape(shape), height.reshape(shape), top.reshape(shape)
    far, (r, c) = ndi.distance_transform_edt(count == 0, return_indices=True)
    known = far <= FILL
    here = np.s_[r0 : r0 + shape[0], c0 : c0 + shape[1]]
    seen[here] |= known & ((count > 0) | np.isfinite(top))
    tree[here] |= known & (top - height[r, c] >= TREE_H)
