"""GUGiK canopy height of Poland, 1 m: its surface model (NMPT: tree tops, roofs) minus its terrain model (NMT). Terms, and
why it is used only on request: sources/terrain/poland_gugik.py."""

from __future__ import annotations

import tempfile
from pathlib import Path

from ...core import warp
from ...core.area import Area
from ...core.registry import SourceInfo, register
from ..terrain.poland_gugik import ATTRIBUTION, ENVELOPE, LICENCE, NMPT, NMT, PAGE, grid


class PolandCanopy:
    info = SourceInfo(
        id="pl_gugik_chm",
        kind="canopy",
        title="GUGiK canopy height (Poland, NMPT - NMT, 1 m)",
        coverage="Poland (the servers seem to answer only from the EU)",
        licence=LICENCE,
        attribution=ATTRIBUTION,
        url=PAGE,
        country="PL",
        envelope=ENVELOPE,
        on_request=True,
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("canopy is fetched along the route only: process/canopy.py")

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, quiet: bool = True
    ) -> Path:
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            surface = grid(NMPT, bbox, res, crs, Path(tmp) / "nmpt.tif")
            ground = grid(NMT, bbox, res, crs, Path(tmp) / "nmt.tif")
            return warp.difference(surface, ground, out)


register(PolandCanopy())
