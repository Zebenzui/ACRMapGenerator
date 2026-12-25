"""The CNIG's download centre (Spain): the finest data of the country, given to a person only (#63, discussion #547).
The app downloads nothing there. It says which files a stage needs and opens the site's search at them; the user
downloads them on the site and puts them in folder(), where the providers read them:
- the 50 cm terrain (terrain/spain_mdt50.py), which a stage must have all along its road (lacks): a road cannot be made
  from the 5 m model, wider than the road in a cell;
- the classified point cloud (pointcloud/spain_pnoa.py).
Both are of the 3rd LiDAR coverage (2022-2025)."""

from __future__ import annotations

import itertools
import json
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import quote, urlencode

import numpy as np
from pyproj import Transformer

from ..core import downloaded, registry
from ..core.area import Area
from ..core.crs import stage_crs

SITE = "https://centrodedescargas.cnig.es/CentroDescargas/"
POINTS, TERRAIN = "LIDA3", "MDT01"  # the site's codes of "LiDAR - 3ª Cobertura" and "MDT50 cm - 3ª cobertura"
STEP = 25.0  # m between the points of the road looked at
MOST = 8  # places to a link: Windows opens links of about 2000 characters at most


def folder() -> Path:
    return downloaded.folder("Spain (CNIG)")


def needs(line: list[tuple[float, float]], around: float, far: float) -> dict | None:
    """What a stage's line (lon, lat) needs from the site: None where the app has the country's finest data by itself
    (outside Spain, Catalonia). Else {"terrain", "points"}, each {"share": of the road that has its files in the folder
    (0-1), "places": [(lon, lat)] to search the missing ones at}, and for the points "missing": the tiles' names, as far
    as they are known. around: m of terrain either side of the road; far: m of points."""
    from .pointcloud import spain_pnoa
    from .terrain import spain_mdt, spain_mdt50

    if len(line) < 2:
        return None
    ll = np.asarray(line, float)[:, :2]
    crs = stage_crs(*ll[0], "ES")
    lo, hi = ll.min(axis=0), ll.max(axis=0)
    area = Area("needs", "", *lo, *hi, crs, 1.0)
    ours = {spain_mdt.SpainMdt.info.id, spain_mdt50.SpainMdt50.info.id}
    try:
        if registry.select("terrain", area).info.id not in ours:
            return None
    except LookupError:
        return None
    xy = np.column_stack(Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform(ll[:, 0], ll[:, 1]))
    back = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
    at = np.arange(0, s[-1] + STEP, STEP).clip(max=s[-1])
    pts = np.column_stack([np.interp(at, s, xy[:, k]) for k in (0, 1)])

    # terrain: each point of the road and the corners of the square around it on a sheet
    boxes = [b for _, b in spain_mdt50.boxes((*(pts.min(axis=0) - around), *(pts.max(axis=0) + around)), crs)]
    corners = np.array([(0, 0), *itertools.product((-around, around), repeat=2)])
    square = pts[:, None] + corners  # points x 5 x 2
    on = np.zeros(square.shape[:2], bool)
    for b in boxes:
        on |= (square >= b[:2]).all(axis=2) & (square <= b[2:]).all(axis=2)
    asked = {
        (int(x // 2000), int(y // 2000)): (x, y) for x, y in square[~on]
    }  # one to 2 x 2 km: a sheet is about 3.6 x 2.3
    out = {"terrain": {"share": float(on.all(axis=1).mean()), "places": _lonlat(asked.values(), back)}}

    zone = next(z for z, c in spain_pnoa.CRS.items() if c == crs)
    want, have = spain_pnoa.squares(pts, far, zone), spain_pnoa.have()
    missing = sorted(want - have.keys())
    out["points"] = {
        "share": (len(want) - len(missing)) / len(want),  # 1 of 5 is 0.2: 1 - 4/5 is a hair less, shown as 19%
        "places": _lonlat([((e + 0.5) * 1000, (n - 0.5) * 1000) for _, e, n in missing], back),
        "missing": [f"{e}-{n}-H{z}" for z, e, n in missing],
    }
    return out


def lacks(line: list[tuple[float, float]], around: float, sources: dict[str, str]) -> float | None:
    """The share (0-1) of a stage's road without the 50 cm terrain it must have, or None: all of it is there, the app has
    the country's finest by itself, or the stage file names its own terrain ([terrain] sources)."""
    if sources.get("terrain") or (need := needs(line, around, around)) is None:
        return None
    share = need["terrain"]["share"]
    return 1 - share if share < 1 else None


def _lonlat(xy: Iterable[tuple[float, float]], back: Transformer) -> list[tuple[float, float]]:
    return [back.transform(x, y) for x, y in xy]


def links(series: str, places: Iterable[tuple[float, float]]) -> list[str]:
    """Links that open the site's search of a product at these places (lon, lat), MOST to a link."""
    places = list(places)
    return [_link(series, places[i : i + MOST]) for i in range(0, len(places), MOST)]


def _link(series: str, places: list[tuple[float, float]]) -> str:
    feats = []
    for lon, lat in places:
        d = 1e-4  # about 10 m: a small triangle, so that the neighbours are not listed
        ring = [[lon - d, lat - d], [lon + d, lat - d], [lon, lat + d], [lon - d, lat - d]]
        ring = [[round(x, 4), round(y, 4)] for x, y in ring]
        feats.append({"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [ring]}})
    fields = {
        "coordenadas": json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")),
        "codSerie": series,
        "unProducto": "true",
    }
    return f"{SITE}resultados-busqueda-shape?{urlencode(fields, quote_via=quote, safe=',:')}"
