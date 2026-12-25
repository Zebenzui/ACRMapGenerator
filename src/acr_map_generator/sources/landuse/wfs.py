"""A country's land use outlines from a WFS that gives JSON (GeoServer): its module names the service, its layers, the
class of each sort of land (Layer), its licence and area (SourceInfo), and registers the result.

    class Somewhere(WfsLandUse):
        info = SourceInfo(id="xx_map", kind="landuse", ...)
        url, crs = "https://.../wfs", "EPSG:..."
        layers = (Layer("workspace:land", id="gid", kind="sort", classes={"Meadow": "meadow", "Lake": ""}), ...)

Every layer is asked for the square (process/landuse.py), several at once (outlines.py), page by page; a request the
server says it failed is asked a second time.
"""

from __future__ import annotations

from .outlines import Box, LandUseMap, Layer, Service, get

PAGE = 5000  # objects per answer, GeoServer's usual cap


class WfsLandUse(LandUseMap):
    url: str
    crs: str  # the data's own: what is asked for, and the box it is asked by (easting first)
    # s (to connect, to answer) of each try: where the server did not answer in time it is asked again with the next
    timeouts: tuple[tuple[float, float], ...] = ((10, 90),)

    def _service(self, layer: Layer) -> Service:
        return layer.service or self

    def read(self, layer: Layer, box: Box) -> list[dict]:
        out: list[dict] = []
        while True:
            page = self._get({**self._query(layer, box, PAGE), "STARTINDEX": len(out)}, self.timeouts)
            got = page["features"]
            out += got
            if not got or len(out) >= int(page.get("numberMatched") or 0):
                break
        return [
            {
                "id": f"{layer.name}.{f['properties'][layer.id]}" if f["properties"].get(layer.id) else f["id"],
                "layer": layer.name,
                "type": str(f["properties"].get(layer.kind) or ""),
                "geometry": f["geometry"],
            }
            for f in out
            if f.get("geometry")
        ]

    def probe(self, layer: Layer, box: Box, timeout: float) -> None:
        self._get(self._query(layer, box, 1), (timeout,) * len(self.timeouts))["features"]

    def _query(self, layer: Layer, box: Box, count: int) -> dict:
        return {
            "REQUEST": "GetFeature",
            "TYPENAMES": layer.typename,
            "OUTPUTFORMAT": "application/json",
            "SRSNAME": self.crs,
            "BBOX": ",".join(f"{v:.1f}" for v in box) + f",{self.crs}",
            "COUNT": count,
        }

    def _get(self, params: dict, timeouts: tuple) -> dict:
        r = get(self.url, {"SERVICE": "WFS", "VERSION": "2.0.0", **params}, timeouts)
        return r.json()  # an error told with 200 is XML: a ValueError
