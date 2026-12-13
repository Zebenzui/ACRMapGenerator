"""Terrain from a stage's explicitly configured local GeoTIFF files.

Files stay in place. Lexicographic absolute-path order decides which valid pixel wins in overlaps;
core.warp handles reprojection and mosaicking onto the stage grid.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import rasterio
from pyproj import CRS
from pyproj.exceptions import CRSError
from rasterio.warp import transform, transform_bounds

from ...core import warp
from ...core.area import Area
from ...core.registry import SourceInfo, register


class LocalGeoTiff:
    def __init__(self, area: Area | None = None):
        self._area = area
        self._inventory_key = None
        self._inventory_cache: list[dict] = []

    def for_area(self, area: Area) -> LocalGeoTiff:
        """Return a request-scoped instance: registry providers themselves are shared across stages/threads."""
        return LocalGeoTiff(area)

    info = SourceInfo(
        id="local_geotiff",
        kind="terrain",
        title="Local GeoTIFF terrain",
        res=0.0,  # source grids can vary; params() and provenance() report their actual resolutions
        coverage="Files explicitly configured in the stage",
        licence="User supplied",
        attribution="User supplied terrain data",
    )

    def covers(self, area: Area) -> bool:
        # A local library must never be selected as a worldwide fallback for another project.
        return area.sources.get("terrain") == self.info.id and self.info.id in area.provider_options

    def _options(self, area: Area) -> dict:
        opts = area.provider_options.get(self.info.id)
        if not opts:
            raise ValueError("terrain source local_geotiff requires [terrain.local_geotiff] configuration")
        return opts

    def _paths(self, area: Area) -> list[Path]:
        opts = self._options(area)
        paths = {Path(p).resolve() for p in opts.get("files", [])}
        targets = [Path(p).resolve() for p in opts.get("paths", [])]
        if opts.get("directory") is not None:
            targets.append(Path(opts["directory"]).resolve())
        pattern = opts.get("pattern", "*.tif")
        patterns = ("*.tif", "*.tiff") if pattern == "*.tif" else (pattern,)
        missing_targets = []
        for target in targets:
            if target.is_file():
                paths.add(target)
            elif target.is_dir():
                for glob in patterns:
                    matches = target.rglob(glob) if opts.get("recursive", False) else target.glob(glob)
                    paths.update(path.resolve() for path in matches if path.is_file())
            else:
                missing_targets.append(target)
        if missing_targets:
            raise FileNotFoundError("local terrain path(s) do not exist: " + ", ".join(map(str, missing_targets)))
        missing = sorted(p for p in paths if not p.is_file())
        if missing:
            raise FileNotFoundError("local GeoTIFF file(s) do not exist: " + ", ".join(map(str, missing)))
        if not paths:
            raise FileNotFoundError("no GeoTIFF files found in the configured local terrain library")
        return sorted(paths, key=lambda p: str(p).casefold())

    @staticmethod
    def _inspect(path: Path, target_crs: str) -> dict:
        try:
            with rasterio.open(path) as src:
                if src.crs is None:
                    raise ValueError("missing CRS")
                source_crs = CRS.from_user_input(src.crs)
                if src.count != 1:
                    raise ValueError(f"expected one elevation band, found {src.count}")
                bounds = transform_bounds(src.crs, target_crs, *src.bounds, densify_pts=21)
                # Measure one horizontal and vertical source pixel in the working CRS at the raster centre.
                row, col = src.height / 2, src.width / 2
                x, y = src.transform @ (col, row)
                x2, y2 = src.transform @ (col + 1, row + 1)
                xs, ys = transform(src.crs, target_crs, [x, x2], [y, y2])
                resolution = (float(np.hypot(xs[1] - xs[0], ys[1] - ys[0]))) / np.sqrt(2)
                if not np.isfinite(resolution) or resolution <= 0:
                    raise ValueError("could not determine a positive source resolution")
                return {
                    "path": path,
                    "bounds": tuple(float(v) for v in bounds),
                    "crs": source_crs.to_string(),
                    "resolution_m": resolution,
                    "nodata": src.nodata,
                    "units": src.units[0] if src.units else None,
                    "width": src.width,
                    "height": src.height,
                }
        except (rasterio.errors.RasterioError, OSError, ValueError, CRSError) as e:
            raise ValueError(f"invalid local terrain GeoTIFF {path}: {e}") from None

    def _inventory(self, area: Area) -> list[dict]:
        paths = self._paths(area)
        stat_info = {path: path.stat() for path in paths}
        stats = tuple((path, stat_info[path].st_size, stat_info[path].st_mtime_ns) for path in paths)
        key = (area.crs, stats)
        if key != self._inventory_key:
            self._inventory_cache = [self._inspect(path, area.crs) for path in paths]
            self._inventory_key = key
        return self._inventory_cache

    def _intersections(self, area: Area, bbox: tuple[float, float, float, float]) -> list[dict]:
        minx, miny, maxx, maxy = bbox
        found = []
        inventory = self._inventory(area)
        for meta in inventory:
            left, bottom, right, top = meta["bounds"]
            if left < maxx and right > minx and bottom < maxy and top > miny:
                found.append(meta)
        if not found:
            available_bounds = (
                min(src["bounds"][0] for src in inventory),
                min(src["bounds"][1] for src in inventory),
                max(src["bounds"][2] for src in inventory),
                max(src["bounds"][3] for src in inventory),
            )
            entries = [f"{src['path']} ({src['crs']}, {src['resolution_m']:.3g} m)" for src in inventory[:8]]
            if len(inventory) > len(entries):
                entries.append(f"... and {len(inventory) - len(entries)} more")
            raise RuntimeError(
                f"local GeoTIFF terrain has no coverage for bbox {tuple(round(v, 3) for v in bbox)} "
                f"in {area.crs}; available extent {tuple(round(v, 3) for v in available_bounds)}, "
                f"checked {len(inventory)} file(s): {'; '.join(entries)}"
            )
        return found

    def fetch(self, area: Area, out_dir: Path) -> Path:
        out = out_dir / f"{self.info.id}.tif"
        return self.fetch_grid(area, area.projected_bbox(), area.resolution, out, quiet=False)

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, quiet: bool = True
    ) -> Path:
        if self._area is None:
            raise ValueError("local_geotiff fetch_bbox requires a provider selected for a configured stage")
        try:
            requested_crs = CRS.from_user_input(crs)
            stage_crs = CRS.from_user_input(self._area.crs)
        except CRSError as e:
            raise ValueError(f"invalid requested terrain CRS {crs!r}: {e}") from None
        if requested_crs != stage_crs:
            raise ValueError(f"requested CRS {crs} differs from stage CRS {self._area.crs}")
        return self.fetch_grid(self._area, bbox, res, out, quiet=quiet)

    def fetch_grid(
        self, area: Area, bbox: tuple[float, float, float, float], res: float, out: Path, quiet: bool = True
    ) -> Path:
        sources = self._intersections(area, bbox)
        if res <= 0:
            raise ValueError(f"requested terrain resolution must be positive, got {res}")
        declared_units = self._options(area).get("units", "unknown").strip().casefold()
        for src in sources:
            units = (src["units"] or declared_units).strip().casefold()
            if units not in {"m", "meter", "meters", "metre", "metres"}:
                raise ValueError(
                    f"local terrain source {src['path']} declares units {units or 'unknown'!r}; "
                    "the terrain pipeline expects metres and does not convert units"
                )
        try:
            warp.write_grid([s["path"] for s in sources], bbox, res, area.crs, out)
            with rasterio.open(out) as dst:
                data = dst.read(1, masked=True)
                gap_mask = np.ma.getmaskarray(data)
                gaps = int(gap_mask.sum())
                transform = dst.transform
        except Exception:
            out.unlink(missing_ok=True)
            raise
        if gaps:
            out.unlink(missing_ok=True)
            total = data.size
            rows, cols = np.where(gap_mask)
            gap_bbox = (
                transform.c + int(cols.min()) * transform.a,
                transform.f + (int(rows.max()) + 1) * transform.e,
                transform.c + (int(cols.max()) + 1) * transform.a,
                transform.f + int(rows.min()) * transform.e,
            )
            names = "; ".join(f"{src['path']} ({src['resolution_m']:.3g} m)" for src in sources)
            effective = max(src["resolution_m"] for src in sources)
            raise RuntimeError(
                f"local GeoTIFF terrain has incomplete NoData coverage for bbox {tuple(round(v, 3) for v in bbox)} "
                f"in {area.crs} at {res:g} m: {gaps:,} of {total:,} cells are empty; "
                f"gap extent: {tuple(round(v, 3) for v in gap_bbox)}; selected file(s): {names}; "
                f"coarsest source resolution: {effective:.3g} m. "
                "No elevations were invented."
            )
        if not out.exists():
            raise RuntimeError(f"local GeoTIFF terrain produced no output for bbox {bbox}")
        if not quiet:
            eff = ", ".join(f"{s['path'].name}: {s['resolution_m']:.3g} m" for s in sources)
            print(f"Local GeoTIFF terrain at {res:g} m in {area.crs}; source resolution(s): {eff}")
        return out

    def params(self, area: Area) -> dict:
        """Inputs included in all terrain step fingerprints, including corridor and vista caches."""
        opts = self._options(area)
        fingerprint = opts.get("fingerprint", "metadata")
        items = []
        inventory = {item["path"]: item for item in self._inventory(area)}
        for path, meta in inventory.items():
            stat = path.stat()
            item = {"path": str(path), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
            if fingerprint == "sha256":
                digest = hashlib.sha256()
                with path.open("rb") as source:
                    for block in iter(lambda: source.read(1024 * 1024), b""):
                        digest.update(block)
                item["sha256"] = digest.hexdigest()
            item.update(
                {
                    "crs": meta["crs"],
                    "resolution_m": round(meta["resolution_m"], 6),
                    "nodata": meta["nodata"],
                    "units": meta["units"],
                }
            )
            items.append(item)
        return {
            "root": str(opts.get("root") or ""),
            "paths": [str(path) for path in opts.get("paths", [])],
            "recursive": opts.get("recursive", False),
            "directory": str(opts.get("directory") or ""),
            "pattern": opts.get("pattern", "*.tif"),
            "files": items,
            "vertical_reference": opts.get("vertical_reference", "unknown") or "unknown",
            "units": opts.get("units", "unknown"),
            "source": opts.get("source", ""),
            "product_date": opts.get("product_date", ""),
            "product_coverage": opts.get("product_coverage", ""),
            "licence": opts.get("licence", ""),
            "attribution": opts.get("attribution", ""),
            "fingerprint": fingerprint,
        }

    def provenance(
        self, area: Area, bbox: tuple[float, float, float, float] | list[tuple[float, float, float, float]]
    ) -> dict:
        """Manifest metadata for the exact local source tiles used by a terrain layer."""
        bboxes = [bbox] if isinstance(bbox, tuple) and len(bbox) == 4 else bbox
        sources = {src["path"]: src for requested in bboxes for src in self._intersections(area, requested)}
        ordered_sources = [sources[path] for path in sorted(sources, key=lambda p: str(p).casefold())]
        return {
            "sources": [
                {
                    "path": str(src["path"]),
                    "crs": src["crs"],
                    "resolution_m": round(src["resolution_m"], 6),
                    "nodata": src["nodata"],
                    "units": src["units"] or self._options(area).get("units", "unknown"),
                }
                for src in ordered_sources
            ],
            "effective_resolution_m": round(max(src["resolution_m"] for src in ordered_sources), 6),
            "source_metadata": {
                "source": self._options(area).get("source", "") or None,
                "product_date": self._options(area).get("product_date", "") or None,
                "product_coverage": self._options(area).get("product_coverage", "") or None,
                "vertical_reference": self._options(area).get("vertical_reference", "unknown") or "unknown",
                "units": self._options(area).get("units", "unknown"),
                "licence": self._options(area).get("licence", "") or None,
                "attribution": self._options(area).get("attribution", "") or None,
            },
        }


register(LocalGeoTiff())
