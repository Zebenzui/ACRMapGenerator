"""GUGiK (Poland's Head Office of Geodesy and Cartography) elevation, 1 m: the terrain (NMT) of Poland.

Its WCS gives a window of the national model (EPSG:2180, heights in PL-KRON86-NH) at the size asked for, so only the
area needed is downloaded; for a stage in another CRS it is warped (core/warp.py). The surface model (NMPT), asked the
same way, gives the canopy: sources/canopy/poland_gugik.py. The classified point cloud: sources/pointcloud/poland_gugik.py.

The servers seem to answer only from the EU (connections from elsewhere time out, checked 2026-12-23, #548), and this was
written without reaching them, from how public projects ask them; a stage near Krakow was then made with them by a user
in Poland (2026-12-24, #550). So the three name their servers (HOSTS): used
where they answer, else the worldwide terrain (core/reach.py). A stage file's [terrain] sources goes back to that where
they do: sources = { terrain = "copernicus_dem30" }.

Terms: free of charge, for any purpose; no named licence. https://www.geoportal.gov.pl/en/dane/numeryczny-model-terenu
"""

from __future__ import annotations

import math
import tempfile
import time
from pathlib import Path

import numpy as np
import rasterio
import requests
from pyproj import Transformer
from rasterio.io import MemoryFile

from ...core import warp
from ...core.area import Area
from ...core.registry import USER_AGENT, SourceInfo, register

CRS = "EPSG:2180"  # ETRF2000-PL / CS92
SERVICE = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/"
FILES = "https://opendata.geoportal.gov.pl/"  # the point cloud's files
HOSTS = ("mapy.geoportal.gov.pl", "opendata.geoportal.gov.pl")  # all three sources need both, or none is used
LICENCE = "Free for any use (GUGiK, no named licence)"
ATTRIBUTION = "Główny Urząd Geodezji i Kartografii (GUGiK), geoportal.gov.pl"
PAGE = "https://www.geoportal.gov.pl/en/dane/numeryczny-model-terenu"
ENVELOPE = (14.0, 48.9, 24.3, 55.0)  # WGS84; the border itself: core/borders.py

# (service, coverage, format, the extension GDAL knows it by): the terrain as TIFF, the surface as an ASCII grid. Both in
# KRON86 heights, so that their difference is the height above the ground
NMT = ("NMT/GRID1/WCS/DigitalTerrainModelFormatTIFF", "DTM_PL-KRON86-NH_TIFF", "image/tiff", ".tif")
NMPT = ("NMPT/GRID1/WCS/DigitalSurfaceModel", "DSM_PL-KRON86-NH", "image/x-aaigrid", ".asc")
NATIVE = 1.0  # m: the models' own cell
WINDOW = 2000  # cells a side asked for at once
LOWEST = -500.0  # m: anything lower is the service's "no data"

# The read timeout of each try (s): in Poland the surface model came after 216 s (264 x 264 cells) and 238 s (1544 x 776),
# and once not in 240 s (#550)
READS = (480, 480, 480)
SLOW = 10.0  # s: an answer that took longer is named in the Log
CONNECT = 10  # s: a blocked connection is never refused, it only times out
UNREACHABLE = (
    "Poland's map servers (geoportal.gov.pl) did not answer. They seem to answer only from the EU: "
    "https://github.com/icq4ever/ACRMapGenerator/discussions/548. To build this stage with the worldwide terrain, put "
    'sources = { terrain = "copernicus_dem30" } in the [terrain] table of its stage file'
)


def _asked(params: dict) -> str:
    """What a request asks for, for the Log: the model or the layer, its cells, its box."""
    what = params.get("COVERAGE") or params.get("TYPENAMES") or params.get("REQUEST") or "request"
    size = f" {params['WIDTH']} x {params['HEIGHT']}" if "WIDTH" in params else ""
    box = f" at {params['BBOX']}" if "BBOX" in params else ""
    return f"{what}{size}{box}"


def get(url: str, params: dict) -> bytes:
    """The answer's body, asked again where the server fails; an error it reports (in XML, with status 200) raises. A try
    that fails and a slow answer are printed, with what was asked."""
    err, what = "", _asked(params)
    for n, read in enumerate(READS, 1):
        if n > 1:
            time.sleep(2 * (n - 1))
        start = time.monotonic()
        try:
            r = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=(CONNECT, read))
        except requests.ConnectTimeout as e:
            raise RuntimeError(UNREACHABLE) from e  # asked again it would time out again
        except (requests.ConnectionError, requests.Timeout) as e:
            err = f"{type(e).__name__}: {e}"
        else:
            if r.status_code < 500:
                took = time.monotonic() - start
                if took > SLOW:
                    print(f"  geoportal.gov.pl: {what}: answered in {took:.0f} s (try {n})", flush=True)
                r.raise_for_status()
                if b"ExceptionReport" in r.content[:2000]:
                    raise RuntimeError(f"geoportal.gov.pl refused the request: {r.text[:500]}")
                return r.content
            err = f"HTTP {r.status_code}"
        took = time.monotonic() - start
        print(f"  geoportal.gov.pl: {what}: try {n} of {len(READS)} failed after {took:.0f} s ({err})", flush=True)
    raise RuntimeError(f"geoportal.gov.pl failed after {len(READS)} tries: {what} ({err})")


def to_2180(bbox: tuple[float, float, float, float], crs: str) -> tuple[float, float, float, float]:
    """A bbox in `crs` as an EPSG:2180 one around it (easting first)."""
    if crs == CRS:
        return bbox
    return Transformer.from_crs(crs, CRS, always_xy=True).transform_bounds(*bbox)


def _window(model: tuple[str, str, str, str], x0: float, y1: float, w: int, h: int, cell: float) -> np.ndarray:
    """w x h cells of a model from the corner (x0 west, y1 north), NODATA where it has none."""
    service, coverage, fmt, ext = model
    body = get(
        SERVICE + service,
        {
            "SERVICE": "WCS", "VERSION": "1.0.0", "REQUEST": "GetCoverage", "COVERAGE": coverage, "CRS": CRS,
            "RESPONSE_CRS": CRS, "BBOX": f"{x0},{y1 - h * cell},{x0 + w * cell},{y1}", "WIDTH": w, "HEIGHT": h,
            "FORMAT": fmt,
        },
    )  # fmt: skip
    try:
        with MemoryFile(body, ext=ext) as mem, mem.open() as src:
            a, nodata = src.read(1).astype(np.float32), src.nodata
    except rasterio.errors.RasterioIOError as e:
        raise RuntimeError(f"geoportal.gov.pl sent no grid for {coverage}: {body[:200]!r}") from e
    if a.shape != (h, w):
        raise RuntimeError(f"geoportal.gov.pl sent {a.shape[1]} x {a.shape[0]} cells of {coverage}, not {w} x {h}")
    bad = ~np.isfinite(a) | (a < LOWEST)
    if nodata is not None:
        bad |= a == np.float32(nodata)
    a[bad] = warp.NODATA
    return a


def grid(
    model: tuple[str, str, str, str], bbox: tuple[float, float, float, float], res: float, crs: str, out: Path
) -> Path:
    """Write out: a model over bbox at res m in crs. Asked for at its own cell, or at `res` where that is coarser (the
    vista), on whole cells around the bbox, then put on the stage's grid."""
    cell = max(NATIVE, res)
    minx, miny, maxx, maxy = to_2180(bbox, crs)
    i0, j0 = math.floor(minx / cell) - 2, math.floor(miny / cell) - 2
    i1, j1 = math.ceil(maxx / cell) + 2, math.ceil(maxy / cell) + 2
    a = np.full((j1 - j0, i1 - i0), warp.NODATA, np.float32)
    for r in range(0, a.shape[0], WINDOW):
        for c in range(0, a.shape[1], WINDOW):
            h, w = min(WINDOW, a.shape[0] - r), min(WINDOW, a.shape[1] - c)
            a[r : r + h, c : c + w] = _window(model, (i0 + c) * cell, (j1 - r) * cell, w, h, cell)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        src = Path(tmp) / "src.tif"
        with rasterio.open(
            src, "w", driver="GTiff", width=a.shape[1], height=a.shape[0], count=1, dtype="float32", crs=CRS,
            transform=rasterio.transform.from_origin(i0 * cell, j1 * cell, cell, cell), nodata=warp.NODATA,
        ) as dst:  # fmt: skip
            dst.write(a, 1)
        return warp.write_grid([src], bbox, res, crs, out)


class PolandNmt:
    info = SourceInfo(
        id="pl_gugik_nmt",
        kind="terrain",
        title="GUGiK NMT (Poland, 1 m)",
        res=NATIVE,
        coverage="Poland (the servers seem to answer only from the EU)",
        licence=LICENCE,
        attribution=ATTRIBUTION,
        url=PAGE,
        country="PL",
        envelope=ENVELOPE,
        hosts=HOSTS,
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        out = out_dir / f"{self.info.id}.tif"
        return self.fetch_bbox(area.projected_bbox(), area.resolution, out, area.crs, quiet=False)

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, quiet: bool = True
    ) -> Path:
        if not quiet:
            print(f"GUGiK NMT at {res} m in {crs}")
        return grid(NMT, bbox, res, crs, out)


register(PolandNmt())
