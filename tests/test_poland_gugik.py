"""Poland's GUGiK sources, against answers made here in the servers' format (they cannot be reached from everywhere, #548):
used where they answer; the window of the terrain; the sheets of the point cloud's index."""

import json

import numpy as np
import pytest
import rasterio
import requests
from pyproj import Transformer
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from test_laz import _write_laz

from acr_map_generator.core import reach, registry
from acr_map_generator.core.area import Area
from acr_map_generator.sources.canopy import poland_gugik as chm
from acr_map_generator.sources.pointcloud import poland_gugik as pc
from acr_map_generator.sources.terrain import poland_gugik as pl

PINNED = {"terrain": "pl_gugik_nmt", "canopy": "pl_gugik_chm", "pointcloud": "pl_gugik_laz"}
X, Y = 570_000.0, 240_000.0  # EPSG:2180, south of Krakow


def area(**kw):
    return Area("p", "p", 19.95, 49.95, 19.99, 49.99, "EPSG:2180", 1.0, **kw)


def test_used_where_the_servers_answer(monkeypatch):
    monkeypatch.setattr(reach, "_ask", lambda host: True)
    for kind, provider in PINNED.items():
        assert registry.select(kind, area()).info.id == provider
        assert registry.passed_over(kind, area()) is None
    assert registry.select("terrain", area(sources={"terrain": "copernicus_dem30"})).info.id == "copernicus_dem30"
    assert registry.country_at(19.97, 49.97) == "PL"


def test_the_worldwide_terrain_where_they_do_not():
    assert registry.select("terrain", area()).info.id == "copernicus_dem30"
    assert "do not answer from here" in registry.passed_over("terrain", area())
    for kind in ("canopy", "pointcloud"):
        with pytest.raises(LookupError):
            registry.select(kind, area())
    for kind, provider in PINNED.items():  # named by the stage: taken as it is
        assert registry.select(kind, area(sources=PINNED)).info.id == provider
    berlin = Area("b", "b", 13.3, 52.4, 13.4, 52.5, "EPSG:2180", 1.0, sources=PINNED)
    with pytest.raises(ValueError):
        registry.select("terrain", berlin)


def ground(x, y):
    return 200 + 0.01 * (x - X) + 0.02 * (y - Y)


def wcs(asked):
    """A stand-in for the WCS: the plane `ground`, 10 m more for the surface model; no data east of X + 300."""

    def get(url, params):
        asked.append(params)
        x0, y0, x1, y1 = (float(v) for v in params["BBOX"].split(","))
        w, h = params["WIDTH"], params["HEIGHT"]
        cell = (x1 - x0) / w
        assert cell == pytest.approx((y1 - y0) / h)
        x, y = np.meshgrid(x0 + (np.arange(w) + 0.5) * cell, y1 - (np.arange(h) + 0.5) * cell)
        surface = params["COVERAGE"].startswith("DSM")
        a = np.where(x > X + 300, -9999, ground(x, y) + 10 * surface).astype(np.float32)
        if surface:
            head = f"ncols {w}\nnrows {h}\nxllcorner {x0}\nyllcorner {y0}\ncellsize {cell}\nNODATA_value -9999\n"
            return (head + "\n".join(" ".join(f"{v:.3f}" for v in row) for row in a)).encode()
        with MemoryFile() as mem:
            with mem.open(driver="GTiff", width=w, height=h, count=1, dtype="float32", crs="EPSG:2180",
                          transform=from_origin(x0, y1, cell, cell)) as dst:  # fmt: skip
                dst.write(a, 1)
            return mem.read()

    return get


def cells(path):
    with rasterio.open(path) as src:
        a, t = src.read(1), src.transform
    x, y = np.meshgrid(t.c + (np.arange(a.shape[1]) + 0.5) * t.a, t.f + (np.arange(a.shape[0]) + 0.5) * t.e)
    return a, x, y


@pytest.mark.parametrize("res", [0.5, 1.0, 25.0])
def test_the_terrain_over_a_window(tmp_path, monkeypatch, res):
    asked = []
    monkeypatch.setattr(pl, "get", wcs(asked))
    monkeypatch.setattr(pl, "WINDOW", 150)  # in several requests
    bbox = (X, Y, X + 200, Y + 250)
    a, x, y = cells(registry.get("terrain", "pl_gugik_nmt").fetch_bbox(bbox, res, tmp_path / "t.tif", "EPSG:2180"))
    assert a.shape == (250 / res, 200 / res)
    assert np.abs(a - ground(x, y)).max() < 0.01
    assert len(asked) == (1 if res == 25 else 4)
    assert all(p["WIDTH"] <= 150 and p["HEIGHT"] <= 150 for p in asked)


def test_the_terrain_in_another_crs_and_where_there_is_none(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "get", wcs([]))
    t = Transformer.from_crs("EPSG:2180", "EPSG:32634", always_xy=True)
    e, n = (round(v) for v in t.transform(X + 300, Y + 100))
    f = pl.PolandNmt().fetch_bbox((e - 100, n - 100, e + 100, n + 100), 1.0, tmp_path / "t.tif", "EPSG:32634")
    a, x, y = cells(f)
    x, y = Transformer.from_crs("EPSG:32634", "EPSG:2180", always_xy=True).transform(x, y)
    west, east = x < X + 298, x > X + 302
    assert np.abs(a[west] - ground(x, y)[west]).max() < 0.01
    assert (a[east] == -99999).all() and west.any() and east.any()


def test_the_canopy_is_the_surface_minus_the_ground(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "get", wcs([]))
    f = chm.PolandCanopy().fetch_bbox((X, Y, X + 60, Y + 40), 1.0, tmp_path / "c.tif", "EPSG:2180")
    assert np.allclose(cells(f)[0], 10, atol=0.01)


def test_the_canopy_of_many_tiles_in_one_request(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(pl, "get", wcs(asked))
    boxes = [((X + i * 64 - 2, Y + j * 64 - 2, X + i * 64 + 66, Y + j * 64 + 66), tmp_path / f"{i}_{j}.tif")
             for i in range(3) for j in range(4)]  # fmt: skip
    chm.PolandCanopy().fetch_bboxes(boxes, 1.0, "EPSG:2180")
    assert [p["COVERAGE"][:3] for p in asked] == ["DSM", "DTM"]
    for box, f in boxes:
        a, x, y = cells(f)
        assert a.shape == (68, 68) and np.allclose(a, 10, atol=0.01)
        assert (x.min(), y.min()) == (box[0] + 0.5, box[1] + 0.5)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(f.name for _, f in boxes)  # nothing else left


def test_blocks_stay_within_the_window():
    boxes = [
        ((i * 256.0, j * 256.0, i * 256.0 + 260, j * 256.0 + 260), i * 100 + j) for i in range(2) for j in range(20)
    ]
    got = chm.blocks(boxes, 1990)
    assert sorted(f for _, held in got for _, f in held) == sorted(f for _, f in boxes)
    assert all(b[2] - b[0] <= 1990 and b[3] - b[1] <= 1990 for b, _ in got)
    assert len(got) == 3  # 20 rows of 256 m, both columns together


def test_servers_that_do_not_answer_say_so(monkeypatch):
    calls = []

    def blocked(*a, **kw):
        calls.append(1)
        raise requests.ConnectTimeout("timed out")

    monkeypatch.setattr(requests, "get", blocked)
    with pytest.raises(RuntimeError, match="only from the EU"):
        pl.get("https://example.invalid/", {})
    assert len(calls) == 1  # not waited for again


def test_a_request_without_an_answer_is_asked_again_longer_and_named(monkeypatch, capsys):
    reads = []

    def silent(url, params, headers, timeout):
        reads.append(timeout[1])
        raise requests.ReadTimeout("no answer")

    monkeypatch.setattr(requests, "get", silent)
    monkeypatch.setattr(pl.time, "sleep", lambda s: None)
    params = {"COVERAGE": pl.NMPT[1], "WIDTH": 264, "HEIGHT": 264, "BBOX": "1,2,3,4"}
    with pytest.raises(RuntimeError, match="after 3 tries: DSM_PL-KRON86-NH 264 x 264 at 1,2,3,4"):
        pl.get("https://example.invalid/", params)
    assert reads == [240, 240, 240]
    log = capsys.readouterr().out
    assert "DSM_PL-KRON86-NH" in log and "try 1 of 3 failed" in log and "try 3 of 3 failed" in log


def test_a_slow_answer_is_named(monkeypatch, capsys):
    class Answer:
        status_code, content, text = 200, b"grid", "grid"

        def raise_for_status(self):
            pass

    monkeypatch.setattr(requests, "get", lambda *a, **kw: Answer())
    assert pl.get("https://example.invalid/", {"COVERAGE": "DTM"}) == b"grid"
    assert capsys.readouterr().out == ""
    monkeypatch.setattr(pl, "SLOW", -1.0)
    pl.get("https://example.invalid/", {"COVERAGE": "DTM"})
    assert "DTM: answered in 0 s (try 1)" in capsys.readouterr().out


def sheet(name, x0, y0, x1, y1, date="2022-04-01", system="PL-1992", full="TAK", host=pc.FILES):
    ring = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    return f"""<wfs:member><gugik:SkorowidzDanychPomiarowychLIDAR2022 gml:id="s.{name}">
      <gugik:msGeometry><gml:Polygon srsName="urn:ogc:def:crs:EPSG::2180"><gml:exterior><gml:LinearRing>
        <gml:posList srsDimension="2">{" ".join(f"{n} {e}" for e, n in ring)}</gml:posList>
      </gml:LinearRing></gml:exterior></gml:Polygon></gugik:msGeometry>
      <gugik:godlo>{name}</gugik:godlo><gugik:akt_rok>{date[:4]}</gugik:akt_rok>
      <gugik:akt_data><gml:TimeInstant><gml:timePosition>{date}</gml:timePosition></gml:TimeInstant></gugik:akt_data>
      <gugik:uklad_xy>{system}</gugik:uklad_xy><gugik:czy_ark_wypelniony>{full}</gugik:czy_ark_wypelniony>
      <gugik:url_do_pobrania>{host}NumDaneWys/DanePomiaroweLAZ/1/{name}.laz</gugik:url_do_pobrania>
    </gugik:SkorowidzDanychPomiarowychLIDAR2022></wfs:member>"""


def answer(*members, more=""):
    return (
        '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns:gml="http://www.opengis.net/gml/3.2"'
        f' xmlns:gugik="http://www.gugik.gov.pl" {more}>{"".join(members)}</wfs:FeatureCollection>'
    ).encode()


def test_the_index_easting_first_and_only_its_own_files():
    got = pc.sheets(answer(
        sheet("a", X, Y, X + 1000, Y + 500), sheet("b", X, Y, X + 9, Y + 9, system="PL-2000:S7", full="NIE"),
        sheet("c", X, Y, X + 9, Y + 9, host="https://example.com/"), sheet("d", X, Y, X + 9, Y + 9, system="GUGIK-80"),
    ))  # fmt: skip
    assert [(s["url"].rpartition("/")[2], s["epsg"], s["full"], s["date"]) for s in got] == [
        ("a.laz", 2180, True, "2022-04-01"), ("b.laz", 2178, False, "2022-04-01"),
    ]  # fmt: skip
    assert got[0]["ring"][:3] == [[X, Y], [X + 1000, Y], [X + 1000, Y + 500]]
    assert pc.sheets(answer()) == []
    with pytest.raises(RuntimeError, match="cut short"):
        pc.sheets(answer(sheet("a", X, Y, X + 9, Y + 9), more='next="https://example.invalid/"'))


def test_an_older_sheet_only_where_the_newer_leave_a_gap():
    def s(name, x0, x1, date, full=True):
        ring = [[x0, 0], [x1, 0], [x1, 500], [x0, 500], [x0, 0]]
        return {"url": name, "date": date, "full": full, "epsg": 2180, "ring": ring}

    new, old, far = s("new", 0, 500, "2023-05-01"), s("old", 0, 500, "2012-05-01"), s("far", 500, 1000, "2012-05-01")

    def names(found, bbox):
        use, whole = pc.needed(found, bbox)
        return [x["url"] for x in use], whole

    assert names([old, far, new], (0, 0, 1000, 500)) == (["new", "far"], True)
    assert names([old, far, new], (0, 0, 400, 500)) == (["new"], True)
    assert names([old, new], (0, 0, 1000, 500)) == (["new"], False)
    part = {**new, "full": False}  # its data do not fill it: the older one too
    assert names([old, part], (0, 0, 400, 500)) == (["new", "old"], True)


CAPS = b"""<WFS_Capabilities xmlns="http://www.opengis.net/wfs/2.0"><FeatureTypeList>
<FeatureType><Name>gugik:SkorowidzDanychPomiarowychLIDAR2018</Name></FeatureType>
<FeatureType><Name>gugik:SkorowidzDanychPomiarowychLIDAR2022</Name></FeatureType>
<FeatureType><Name>gugik:Other2022</Name></FeatureType></FeatureTypeList></WFS_Capabilities>"""


def test_the_older_service_is_asked_only_for_a_gap_and_once(tmp_path, monkeypatch):
    asked = []

    def get(url, params):
        asked.append((("KRON86" in url), params.get("TYPENAMES", "caps")))
        if params["REQUEST"] == "GetCapabilities":
            return CAPS
        n, e = (float(v) for v in params["BBOX"].split(",")[:2])
        assert (e, n) == (570_000, 240_000)  # northing first
        if not params["TYPENAMES"].endswith("2022"):
            return answer()
        old = "KRON86" in url
        name, date = ("old", "2012-01-01") if old else ("new", "2022-01-01")
        return answer(sheet(name, X, Y, X + (2000 if old else 1000), Y + 1000, date=date))

    monkeypatch.setattr(pc, "get", get)
    p = pc.PolandPointCloud()
    got = p.tiles((X + 100, Y + 100, X + 900, Y + 900), tmp_path)
    assert [t["name"] for t in got] == ["new.laz"] and len(asked) == 3 and not any(k for k, _ in asked)
    got = p.tiles((X + 100, Y + 100, X + 1900, Y + 900), tmp_path)
    assert [t["name"] for t in got] == ["new.laz", "old.laz"] and len(asked) == 6  # the first service's are kept
    assert p._about(got[1]["url"]) == (2180, (X, Y, X + 2000, Y + 1000))
    p.tiles((X + 100, Y + 100, X + 1900, Y + 900), tmp_path)
    assert len(asked) == 6
    assert len(json.loads(next((tmp_path / "gugik").glob("*EVRF*.json")).read_text())) == 1


@pytest.mark.parametrize("epsg", [2180, 2178])
def test_points_near_the_road_in_the_stage_crs(tmp_path, monkeypatch, epsg):
    """A sheet in a PL-2000 zone too: its points come in EPSG:2180."""
    rng = np.random.default_rng(1)
    n = 5000
    x, y = X + rng.uniform(0, 500, n), Y + rng.uniform(0, 500, n)
    ox, oy = Transformer.from_crs("EPSG:2180", f"EPSG:{epsg}", always_xy=True).transform(x, y)
    downloads = []

    def download(url, out, **kw):
        downloads.append(url)
        _write_laz(out, ox, oy, np.full(n, 210.0), np.full(n, 7), np.full(n, 2, np.uint8), np.full(n, 0x11, np.uint8))
        return out

    monkeypatch.setattr(pc.laz, "download", download)
    url = f"{pc.FILES}a/s.laz#epsg={epsg}&box={X},{Y},{X + 500},{Y + 500}"
    line = np.column_stack([np.arange(X, X + 500, 2.0), np.full(250, Y + 250)])
    p = pc.PolandPointCloud()
    assert not p.download(url, line + [0, 2000], 20, tmp_path) and not downloads  # the road is far from it
    assert p.download(url, line, 20, tmp_path) and downloads == [f"{pc.FILES}a/s.laz"]
    got, cost = p.read_near(url, line, 20, tmp_path)
    assert cost["cached"] == 1 and len(downloads) == 1
    want = np.abs(y - (Y + 250)) < 19.8
    assert want.sum() <= len(got.x) <= (np.abs(y - (Y + 250)) < 20.2).sum()
    assert np.abs(got.y - (Y + 250)).max() < 20.1 and got.x.min() >= X - 0.1 and got.x.max() <= X + 500.1
    assert (got.classification == 2).all() and np.allclose(got.z, 210, atol=0.02)
