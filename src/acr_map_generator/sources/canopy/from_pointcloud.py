"""Canopy height made from the point cloud, where no canopy height model covers the stage (Catalonia, the rest of Spain) or
its server fails (process/canopy.py): the highest vegetation point of each cell above the ground of the cell (the ground
points' mean height); a cell with ground and no vegetation is 0. Only the vegetation classes: a bridge deck, a roof or a wire over
the road is not a tree (on Viladrau the C-25 viaduct over a hairpin read as 10 m of canopy, so the road's edges there
were taken from the terrain under the bridge instead of the imagery).

Read along the route and the side roads only (process/canopy.py gives the points and the band), from the point cloud
provider's own files and cache (<project>/_cache/lidar/: the point cloud step reads the same files and the points kept
near the line, core/laz.near_kept). Cells without ground points (under dense trees) take the nearest cell's ground,
up to GROUND_FILL_M away; cells without any point stay empty (NaN).

Registered last: a country's canopy height model, where there is one, is chosen first (core/registry.select). Its
licence and attribution are the point cloud's (for_area).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import numpy as np

from ...core import registry
from ...core.area import Area
from ...core.laz import GROUND_CLASSES
from ...core.registry import SourceInfo, register

VEGETATION = (3, 4, 5)  # ASPRS low, medium and high vegetation: the only points taken as the canopy
MIN_DENSITY = 4.0  # points/m²: a 1 m cell needs a few points to tell a crown from a gap
GROUND_FILL_M = 6.0  # m: how far a cell's ground may come from (dense trees leave cells without ground points)


def _pointcloud(area: Area):
    """The point cloud provider over the area, if its points carry the ground and the vegetation and are dense enough."""
    try:
        pc = registry.select("pointcloud", area)
    except (LookupError, ValueError):
        return None
    cls = set(pc.info.classes)
    dense = not pc.info.density or pc.info.density >= MIN_DENSITY
    if 2 in cls and cls & set(VEGETATION) and dense and hasattr(pc, "read_near"):
        return pc
    return None


class PointcloudCanopy:
    info = SourceInfo(
        id="pointcloud_chm",
        kind="canopy",
        title="Canopy height from the classified point cloud (highest point above the ground, 1 m)",
        coverage="wherever a classified point cloud is (ground and vegetation classes)",
        licence="as the point cloud's",
        attribution="as the point cloud's",
    )

    def covers(self, area: Area) -> bool:
        return _pointcloud(area) is not None

    def state(self, area: Area) -> list[str] | None:
        """The user's own files the point cloud is read from (Spain), or None: one added makes the step out of date."""
        state = getattr(_pointcloud(area), "state", None)
        return state(area) if state else None

    def for_area(self, area: Area):
        """This provider with the point cloud's licence, attribution and page (for the manifest and the credits)."""
        pc = _pointcloud(area)
        info = dataclasses.replace(
            pc.info,
            id=self.info.id,
            kind="canopy",
            title=f"Canopy height from {pc.info.title}",
            density=0.0,
            classes=(),
        )
        return type("PointcloudCanopyFor", (), {"info": info})()

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("canopy is fetched along the route only: process/canopy.py")

    def fetch_tiles(self, area: Area, keys: list[tuple[int, int]], near: np.ndarray, band: float, res: float,
                    tile: float, overlap: float, out_dir: Path) -> list[Path]:  # fmt: skip
        """The canopy tiles `keys` (tile x tile m, `overlap` m more on each side, `res` m cells) written into out_dir as
        tile_<ix>_<iy>.tif, from the point cloud's points within `band` m of `near` (the route and side roads sampled)."""
        import rasterio
        from rasterio.transform import from_origin
        from scipy import ndimage

        from ...core.stage import pointcloud_cache

        pc = _pointcloud(area)
        cache = pointcloud_cache(area)
        size = tile + 2 * overlap
        n = int(round(size / res))
        top = {k: np.full((n, n), -np.inf) for k in keys}  # the highest vegetation point of each cell
        gsum = {k: np.zeros((n, n)) for k in keys}  # the ground points' heights, summed, and their count
        gcnt = {k: np.zeros((n, n)) for k in keys}
        lo, hi = near.min(axis=0) - band, near.max(axis=0) + band
        files = pc.tiles((lo[0], lo[1], hi[0], hi[1]), cache)
        for i, t in enumerate(files, 1):
            p, _ = pc.read_near(t["url"], near, band, cache)
            print(f"  canopy from the point cloud: {t['name']} ({i}/{len(files)}), {len(p.x):,} points", flush=True)
            if not len(p.x):
                continue
            veg = np.isin(p.classification, VEGETATION)
            ground = np.isin(p.classification, GROUND_CLASSES)
            for ix, iy in keys:
                x0, y1 = ix * tile - overlap, (iy + 1) * tile + overlap
                col = np.floor((p.x - x0) / res).astype(np.int64)
                row = np.floor((y1 - p.y) / res).astype(np.int64)
                inside = (col >= 0) & (col < n) & (row >= 0) & (row < n)
                if not inside.any():
                    continue
                k = inside & veg
                np.maximum.at(top[(ix, iy)].reshape(-1), row[k] * n + col[k], p.z[k])
                k = inside & ground
                idx = row[k] * n + col[k]
                gsum[(ix, iy)].reshape(-1)[:] += np.bincount(idx, p.z[k], minlength=n * n)
                gcnt[(ix, iy)].reshape(-1)[:] += np.bincount(idx, minlength=n * n)
        out = []
        fill = int(np.ceil(GROUND_FILL_M / res))
        for ix, iy in keys:
            has = gcnt[(ix, iy)] > 0
            g = np.where(has, gsum[(ix, iy)] / np.maximum(gcnt[(ix, iy)], 1), np.nan)
            if has.any() and not has.all():  # the nearest cell's ground, near enough
                dist, (r, c) = ndimage.distance_transform_edt(~has, return_indices=True)
                g = np.where(dist <= fill, g[r, c], np.nan)
            s = top[(ix, iy)]
            h = np.where(np.isfinite(s), s - g, 0.0)  # no vegetation: bare (where there is a ground)
            h = np.where(np.isfinite(g) & (np.isfinite(s) | has), np.maximum(h, 0.0), np.nan).astype(np.float32)
            f = out_dir / f"tile_{ix}_{iy}.tif"
            with rasterio.open(
                f, "w", driver="GTiff", width=n, height=n, count=1, dtype="float32", crs=area.crs,
                transform=from_origin(ix * tile - overlap, (iy + 1) * tile + overlap, res, res), nodata=np.nan,
                compress="deflate",
            ) as dst:  # fmt: skip
                dst.write(h, 1)
            out.append(f)
        return out


register(PointcloudCanopy())
