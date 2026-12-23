"""Spain's PNOA-LiDAR tiles (sources/pointcloud/spain_pnoa.py): their names, the order file, the order's downloads, and the
stage read from the folder of downloaded data. No network: the site's answers are made here."""

import html
import json
import re

import numpy as np
import pytest
import requests
from pyproj import Transformer
from test_laz import _write_laz

from acr_map_generator.core import laz, paths, registry
from acr_map_generator.core.area import Area
from acr_map_generator.sources.pointcloud import spain_pnoa as es

NAME = "PNOA_2023_VAL_738-4461_H30_NPC02.laz"
JNLP = """<?xml version="1.0"?><jnlp spec="1.0+"><application-desc main-class="descargascdd.CnigCDD">
<argument>EN</argument>
<argument>ABCD123456789</argument></application-desc></jnlp>"""


@pytest.fixture(autouse=True)
def work(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "work_dir", lambda: tmp_path / "work")
    es.folder().mkdir(parents=True)


def area(crs="EPSG:25830"):
    return Area("p", "p", -0.198, 40.259, -0.190, 40.264, crs, 1.0)


def test_a_name_gives_the_north_west_corner():
    t = es.parse(NAME)
    assert t.box == (738_000, 4_460_000, 739_000, 4_461_000)  # as the points of the real file lie
    assert (t.year, t.zone, t.npc, t.file) == (2023, 30, 2, NAME)
    assert es.parse("PNOA-2023-VAL-738-4461-H30-NPC02.laz") == t  # as the site lists it
    assert es.parse("PNOA_2023_VAL_738-4461_H30_NPC02.laz.part") is None


def test_the_squares_near_a_road():
    pts = np.array([(738_100.0, 4_460_500.0), (738_900.0, 4_460_500.0)])
    assert es.squares(pts, 50, 30) == {(30, 738, 4461)}
    assert es.squares(pts, 150, 30) == {(30, 737, 4461), (30, 738, 4461), (30, 739, 4461)}


def test_the_order_page_asks_for_a_point_in_each_square():
    page = es.order_page({(30, 738, 4461), (30, 739, 4462)})
    fields = {k: html.unescape(v) for k, v in re.findall(r'name="(\w+)" value="([^"]*)"', page)}
    assert fields["codSerie"] == "LIDA3"
    feats = json.loads(fields["coordenadas"])["features"]
    t = Transformer.from_crs("EPSG:4326", "EPSG:25830", always_xy=True)
    x, y = t.transform(*np.mean(feats[0]["geometry"]["coordinates"][0][:4], axis=0))
    assert (x, y) == pytest.approx((738_500, 4_460_500), abs=1)
    assert len(feats) == 2


def test_the_order_file(tmp_path):
    f = tmp_path / "descarga.jnlp"
    f.write_text(JNLP, encoding="utf-8")
    assert es.read_order(f) == "ABCD123456789"
    f.write_text(JNLP.replace("descargascdd", "other"), encoding="utf-8")
    with pytest.raises(ValueError):
        es.read_order(f)


def test_an_orders_tiles_that_are_missing_are_downloaded(tmp_path, monkeypatch):
    order = tmp_path / "descarga.jnlp"
    order.write_text(JNLP, encoding="utf-8")
    at = "http://files.cnig.es/x/"
    lines = [
        f"{at}{NAME}|49.67|1",
        f"{at}PNOA_2023_VAL_739-4461_H30_NPC02.laz|60.88|2",
        f"{at}PNOA_2023_VAL_228-4462_H31_NPC02.laz|49.55|3",
        "http://elsewhere.example/PNOA_2023_VAL_737-4461_H30_NPC02.laz|1|4",
        "http://evilcnig.es/PNOA_2023_VAL_736-4461_H30_NPC02.laz|1|5",
        f"{at}map.pdf|1|6",
    ]

    class Answer:
        text = "\n".join(lines)

        def raise_for_status(self):
            pass

    asked = []
    monkeypatch.setattr(requests, "get", lambda url, params, **kw: asked.append(params) or Answer())
    body = {"b": b"LASF"}

    def download(url, out, **kw):
        out.write_bytes(body["b"])
        return out

    monkeypatch.setattr(laz, "download", download)
    (es.folder() / NAME).write_bytes(b"LASF")
    wanted = {(30, 738, 4461), (30, 739, 4461)}
    assert [f.name for f in es.fetch_order(order, wanted, lambda s: None)] == ["PNOA_2023_VAL_739-4461_H30_NPC02.laz"]
    assert asked == [{"codLicencia": "ABCD123456789"}]
    assert es.fetch_order(order, wanted, lambda s: None) == []
    body["b"] = b"<htm"
    with pytest.raises(RuntimeError, match="something else"):
        es.fetch_order(order, None, lambda s: None)
    assert len(es.have()) == 2  # what was no tile is not kept
    assert "elsewhere" not in str(es.listing("ABCD123456789"))
    assert not any(t.km_e in (736, 737) for t in es.listing("ABCD123456789"))


def test_a_stage_there_uses_the_folders_tiles(tmp_path):
    with pytest.raises(LookupError):
        registry.select("pointcloud", area())
    (es.folder() / "PNOA_2023_VAL_738-4461_H31_NPC02.laz").write_bytes(b"")  # the same numbers in another zone
    with pytest.raises(LookupError):
        registry.select("pointcloud", area())
    rng = np.random.default_rng(1)
    x, y = 738_000 + rng.uniform(0, 1000, 5000), 4_460_000 + rng.uniform(0, 1000, 5000)
    _write_laz(es.folder() / NAME, x, y, np.full(5000, 600.0), 500, 2, 0x11)
    (es.folder() / NAME.replace("NPC02", "NPC01").replace("2023", "2024")).write_bytes(b"")  # not gone over
    p = registry.select("pointcloud", area())
    assert p.info.id == "es_pnoa_laz_h30"
    assert p.state(area()) == [NAME]
    (tile,) = p.tiles((738_100, 4_460_100, 738_900, 4_460_900), tmp_path)
    pts = np.array([(738_500.0, 4_460_500.0)])
    got, cost = p.read_near(tile["url"], pts, 100, tmp_path)
    assert len(got.x) == int((np.hypot(x - 738_500, y - 4_460_500) <= 100).sum()) == pytest.approx(157, abs=40)
    assert cost["requests"] == 0
    assert not len(p.read_near(tile["url"], pts + 5000, 100, tmp_path)[0].x)
