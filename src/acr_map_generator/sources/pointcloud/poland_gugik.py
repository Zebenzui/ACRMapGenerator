"""GUGiK classified LiDAR point clouds of Poland, LAZ per map sheet (about 0.5 x 1 km, some smaller).

A WFS lists the sheets: a layer per year of flight, in two services by height system (EVRF2007 since 2018, KRON86 before).
The newest sheet is used, an older one only where the newer leave part of the area uncovered. The files have no spatial
index (not COPC), so a sheet the road comes near is downloaded whole (50-250 MB) into the project's shared cache
(<project>/_cache/lidar/) and read there (core/laz.py). Most are in EPSG:2180, some in a zone of PL-2000: those points are
put into EPSG:2180. Terms, and why it is used only on request: sources/terrain/poland_gugik.py.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import numpy as np
from pyproj import Transformer

from ...core import laz
from ...core.area import Area
from ...core.copc import Points
from ...core.registry import USER_AGENT, SourceInfo, register
from ..terrain.poland_gugik import ATTRIBUTION, CRS, ENVELOPE, LICENCE, SERVICE, get

# newest first: the older service is asked only where the first leaves part of the area uncovered
SERVICES = ("DanePomiaroweLidarEVRF2007/WFS/Skorowidze", "DanePomiaroweLidarKRON86/WFS/Skorowidze")
LAYER = re.compile(r"(?:\w+:)?SkorowidzDanychPomiarowychLIDAR(\d{4})")
FILES = "https://opendata.geoportal.gov.pl/"  # the only place files are taken from
URN = "urn:ogc:def:crs:EPSG::2180"  # written so, northing comes first, in what is asked and in the answer
SYSTEMS = {"PL-1992": 2180, "PL-2000:S5": 2176, "PL-2000:S6": 2177, "PL-2000:S7": 2178, "PL-2000:S8": 2179}
COUNT = 1000  # sheets per answer, the server's most
SQUARE = 5000.0  # m: the index is asked by squares, each kept
STEP = 20.0  # m between the points an older sheet's use is judged on (needed)
WORKERS = 3  # layers asked for at once


def layers(xml: bytes) -> list[str]:
    """The layers of a service (GetCapabilities), the newest year first."""
    names = {(e.text or "").strip() for e in ET.fromstring(xml).iter() if e.tag.rpartition("}")[2] == "Name"}
    return sorted((n for n in names if LAYER.fullmatch(n)), key=lambda n: -int(LAYER.fullmatch(n)[1]))


def sheets(xml: bytes) -> list[dict]:
    """The sheets of an answer: [{"url", "date", "full" (its data fill it), "epsg" (the points' own), "ring" (its outline,
    EPSG:2180, easting first)}]. Raises where the answer does not hold them all."""
    root = ET.fromstring(xml)
    out, found = [], 0
    for member in root.iter():
        if member.tag.rpartition("}")[2] != "member" or not len(member):
            continue
        found += 1
        item = {c.tag.rpartition("}")[2]: c for c in member[0]}

        def text(name: str, item=item) -> str:
            return "".join(item[name].itertext()).strip() if name in item else ""

        url, epsg = text("url_do_pobrania"), SYSTEMS.get(text("uklad_xy"))
        if not url.startswith(FILES) or not url.lower().endswith((".laz", ".las")) or epsg is None:
            print(f"  point cloud: sheet {text('godlo')} left out ({text('uklad_xy') or 'no CRS'}, {url or 'no file'})")
            continue
        geom = item.get("msGeometry")
        pos = next((e for e in geom.iter() if e.tag.endswith("posList")), None) if geom is not None else None
        if pos is None or not pos.text:
            continue
        ring = np.array(pos.text.split(), float).reshape(-1, 2)
        srs = next((e.get("srsName") for e in geom.iter() if e.get("srsName")), URN)
        if srs != CRS:  # "EPSG:2180" as such: easting first
            ring = ring[:, ::-1]
        out.append({"url": url, "date": text("akt_data") or text("akt_rok"), "full": text("czy_ark_wypelniony") != "NIE",
                    "epsg": epsg, "ring": ring.round(2).tolist()})  # fmt: skip
    if root.get("next") or found >= COUNT:
        raise RuntimeError(f"Poland's LiDAR index has more than {found} sheets here: the answer is cut short")
    return out


def _inside(ring: list, p: np.ndarray, slack: float = 1.0) -> np.ndarray:
    """Which of the points p (n x 2) lie in a convex outline, or within `slack` m of it (sheets do not meet to the cm)."""
    r = np.asarray(ring, float)
    if np.allclose(r[0], r[-1]):
        r = r[:-1]
    d = np.roll(r, -1, axis=0) - r
    area = np.sum(r[:, 0] * np.roll(r[:, 1], -1) - np.roll(r[:, 0], -1) * r[:, 1])
    side = d[:, 0] * (p[:, None, 1] - r[:, 1]) - d[:, 1] * (p[:, None, 0] - r[:, 0])
    return np.all(np.sign(area) * side / np.hypot(d[:, 0], d[:, 1]) >= -slack, axis=1)


def _points_over(bbox: tuple[float, float, float, float]) -> np.ndarray:
    xs, ys = (np.arange(lo + STEP / 2, max(hi, lo + STEP), STEP) for lo, hi in ((bbox[0], bbox[2]), (bbox[1], bbox[3])))
    return np.stack(np.meshgrid(xs, ys), axis=-1).reshape(-1, 2)


def needed(found: list[dict], bbox: tuple[float, float, float, float]) -> tuple[list[dict], bool]:
    """The sheets to read over bbox, the newest first: one is left out where newer ones already cover all of it there (a
    sheet its data does not fill covers nothing). And whether they cover the whole bbox."""
    p = _points_over(bbox)
    covered = np.zeros(len(p), bool)
    out = []
    for s in sorted(found, key=lambda s: (s["date"], s["url"]), reverse=True):
        on = _inside(s["ring"], p)
        if (on & ~covered).any():
            out.append(s)
            if s["full"]:
                covered |= on
    return out, bool(covered.all())


class PolandPointCloud:
    info = SourceInfo(
        id="pl_gugik_laz",
        kind="pointcloud",
        title="GUGiK classified LiDAR point cloud (Poland, LAZ per map sheet)",
        coverage="Poland (the servers seem to answer only from the EU)",
        licence=LICENCE,
        attribution=ATTRIBUTION,
        url="https://www.geoportal.gov.pl/en/dane/dane-pomiarowe-lidar",
        country="PL",
        envelope=ENVELOPE,
        crs=CRS,
        density=4.0,  # the least GUGiK states (up to 20 in cities)
        min_density=3.0,  # as Estonia's, stated 4 too and 3.7 along a road (#207); not measured here yet (#550)
        classes=(2, 3, 4, 5, 6),
        on_request=True,
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("the point cloud is read along the road only: process/pointcloud.py")

    @staticmethod
    def _square(service: str, i: int, j: int, cache: Path) -> list[dict]:
        """The sheets of every year that reach into a square, asked for once (kept in cache/gugik/)."""
        kept = cache / "gugik" / f"{service.split('/')[0]}_{i}_{j}.json"
        if kept.exists():
            return json.loads(kept.read_text(encoding="utf-8"))
        url = SERVICE + service
        names = layers(get(url, {"SERVICE": "WFS", "REQUEST": "GetCapabilities"}))
        if not names:
            raise RuntimeError(f"Poland's LiDAR index lists no layer: {url}")
        e, n = i * SQUARE, j * SQUARE

        def ask(name: str) -> list[dict]:
            return sheets(get(url, {
                "SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": name, "SRSNAME": URN,
                "COUNT": COUNT, "BBOX": f"{n:.0f},{e:.0f},{n + SQUARE:.0f},{e + SQUARE:.0f},{URN}",
            }))  # fmt: skip

        with ThreadPoolExecutor(WORKERS) as pool:
            out = [s for got in pool.map(ask, names) for s in got]
        kept.parent.mkdir(parents=True, exist_ok=True)
        tmp = kept.with_suffix(".part")
        tmp.write_text(json.dumps(out), encoding="utf-8")
        tmp.replace(kept)
        return out

    def tiles(self, bbox: tuple[float, float, float, float], cache: Path) -> list[dict]:
        """The sheets to read over an EPSG:2180 bbox: [{"name", "url"}]. The url ends in the sheet's CRS and box
        ("#epsg=2180&box=..."), for read_near."""
        squares = [
            (i, j)
            for i in range(int(bbox[0] // SQUARE), int(bbox[2] // SQUARE) + 1)
            for j in range(int(bbox[1] // SQUARE), int(bbox[3] // SQUARE) + 1)
        ]
        found: dict[str, dict] = {}
        use: list[dict] = []
        for service in SERVICES:
            for i, j in squares:
                found.update((s["url"], s) for s in self._square(service, i, j, cache))
            use, whole = needed(list(found.values()), bbox)
            if whole:
                break
        out = []
        for s in use:
            r = np.asarray(s["ring"])
            box = ",".join(f"{v:.2f}" for v in (*r.min(axis=0), *r.max(axis=0)))
            out.append({"name": s["url"].rpartition("/")[2], "url": f"{s['url']}#epsg={s['epsg']}&box={box}"})
        return out

    def read_near(self, tile_url: str, pts: np.ndarray, band: float, cache: Path) -> tuple[Points, dict]:
        """The sheet's points within `band` m of any of the points (EPSG:2180), downloading the file once when the road
        comes that near its outline."""
        cost = {"chunks": 1, "requests": 0, "bytes": 0, "cached": 0}
        if not self._near(tile_url, pts, band):
            return Points.concat([]), {**cost, "chunks": 0}
        f, got = self._file(tile_url, cache)
        if got:
            cost["requests"], cost["bytes"] = 1, f.stat().st_size
        else:
            cost["cached"] = 1
        own = f"EPSG:{self._about(tile_url)[0]}"
        if own == CRS:
            return laz.near_kept(f, pts, band, cache / "near"), cost
        there = np.column_stack(Transformer.from_crs(CRS, own, always_xy=True).transform(pts[:, 0], pts[:, 1]))
        p = laz.near_kept(f, there, band, cache / "near")
        if len(p.x):
            p.x, p.y = Transformer.from_crs(own, CRS, always_xy=True).transform(p.x, p.y)
        return p, cost

    def download(self, tile_url: str, pts: np.ndarray, band: float, cache: Path) -> bool:
        """The sheet's file into the cache when the road comes within `band` m of its outline (as read_near, without
        reading it); whether it was downloaded now."""
        return self._near(tile_url, pts, band) and self._file(tile_url, cache)[1]

    @staticmethod
    def _about(tile_url: str) -> tuple[int, tuple[float, ...]]:
        """The CRS (EPSG code) and the box tiles() wrote at the end of the url."""
        q = parse_qs(urlsplit(tile_url).fragment)
        return int(q["epsg"][0]), tuple(float(v) for v in q["box"][0].split(","))

    @classmethod
    def _near(cls, tile_url: str, pts: np.ndarray, band: float) -> bool:
        """Whether any of the points is within `band` m of the sheet's box."""
        x0, y0, x1, y1 = cls._about(tile_url)[1]
        dx = np.maximum(np.maximum(x0 - pts[:, 0], pts[:, 0] - x1), 0)
        dy = np.maximum(np.maximum(y0 - pts[:, 1], pts[:, 1] - y1), 0)
        return bool((np.hypot(dx, dy) <= band).any())

    @staticmethod
    def _file(tile_url: str, cache: Path) -> tuple[Path, bool]:
        """The sheet's file in the cache, downloaded once; whether it was downloaded now."""
        url = tile_url.partition("#")[0]
        f = cache / url.rpartition("/")[2]
        if f.exists():
            return f, False
        print(f"  downloading {f.name}", flush=True)
        laz.download(url, f, user_agent=USER_AGENT)
        return f, True


register(PolandPointCloud())
