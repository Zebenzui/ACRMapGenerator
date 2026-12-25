"""process/tree_cover.py: where the point cloud has a wood, and what of the land cover map it changes."""

import json

import numpy as np
import pytest
from test_land_cover import _at, _box, stage, use  # noqa: F401 - fixtures
from test_laz import _write_laz

from acr_map_generator.core import land_cover, laz, registry
from acr_map_generator.process import ground_classes as gc
from acr_map_generator.process import landuse, tree_cover


def _cloud(path, trees, x=(900, 1300), y=(900, 1200), empty=None, high=8.0):
    """A file with a ground point on a slope each metre of the box, and over `trees` (boxes) a crown `high` m above it; in
    the box `empty` no ground point (what stands there hides it)."""
    gx, gy = (a.ravel() + 0.5 for a in np.meshgrid(np.arange(*x), np.arange(*y)))
    z = gx * 0.3

    def inside(b):
        return (gx > b[0]) & (gx < b[2]) & (gy > b[1]) & (gy < b[3])

    wood = np.any([inside(b) for b in trees], axis=0) if trees else np.zeros(len(gx), bool)
    keep = ~inside(empty) if empty else np.ones(len(gx), bool)
    xs, ys = np.r_[gx[keep], gx[wood]], np.r_[gy[keep], gy[wood]]
    zs, cls = np.r_[z[keep], z[wood] + high], np.r_[np.full(keep.sum(), 2), np.full(wood.sum(), 5)].astype(np.uint8)
    _write_laz(path, xs, ys, zs, np.zeros(len(xs)), cls, np.full(len(xs), 0x11))
    b = bytearray(path.read_bytes())  # the header's bounds, which the test file's writer leaves out
    b[179:227] = np.array([xs.max(), xs.min(), ys.max(), ys.min(), zs.max(), zs.min()], "<f8").tobytes()
    path.write_bytes(bytes(b))
    return path


@pytest.fixture
def cloud(tmp_path, monkeypatch):
    def put(*a, **kw):
        f = _cloud(tmp_path / "a.laz", *a, **kw)
        monkeypatch.setattr(tree_cover, "files", lambda area: [f])
        return f

    return put


def _land(name, *box):
    return (name, {"type": "Polygon", "coordinates": [_box(*box)]})


def _build(st, p, unsure):
    p.may_be_wood = lambda f: f["id"] in unsure
    landuse.fetch_landuse(st)
    return json.loads(gc.build_ground_classes(st).read_text(encoding="utf-8"))


def test_a_wood_where_the_map_is_not_sure(stage, use, cloud):  # noqa: F811
    cloud([(900, 900, 1300, 1000)])
    p = use({
        "scrub": _land("scrub", 900, 900, 1000, 1100),
        "bare": _land("", 1000, 900, 1050, 1100),  # of no class
        "ravine": _land(land_cover.CLEAR, 1050, 900, 1100, 1100),
        "meadow": _land("meadow", 1100, 900, 1150, 1100),  # sure
        "lake": _land(land_cover.CLEAR, 1150, 900, 1200, 1100),  # sure
        "under": _land("scrub", 1200, 900, 1250, 1100),
        "over": _land("meadow", 1200, 900, 1250, 1100),  # sure, on top of one that is not
    })  # fmt: skip
    p.levels = {"over": 1}
    _build(stage, p, {"scrub", "bare", "ravine", "under"})
    for x, wooded, open_ground in (
        (950, "forest", "scrub"), (1025, "forest", ""), (1075, "forest", ""),
        (1125, "meadow", "meadow"), (1175, "", ""), (1225, "meadow", "meadow"),
    ):  # fmt: skip
        assert (_at(stage, x, 950), _at(stage, x, 1050)) == (wooded, open_ground), x
    assert _at(stage, 1275, 950) == ""  # trees where the map has nothing


def test_bare_ground_hides_nothing_below_it(stage, use, cloud):  # noqa: F811
    cloud([(900, 900, 1300, 1000)])
    p = use({"meadow": _land("meadow", 900, 900, 1000, 1100), "bare": _land("", 900, 900, 1000, 1100)})
    p.levels = {"bare": 1}
    _build(stage, p, {"bare"})
    assert _at(stage, 950, 950) == "meadow"


@pytest.mark.parametrize(
    "trees, high",
    [([(945, 945, 951, 951)], 8.0), ([(900, 900, 1300, 1000)], 2.0)],
    ids=["a tree alone", "bushes"],
)
def test_no_wood(stage, use, cloud, trees, high):  # noqa: F811
    cloud(trees, high=high)
    _build(stage, use({"scrub": _land("scrub", 900, 900, 1000, 1100)}), {"scrub"})
    assert _at(stage, 948, 948) == "scrub"


def test_the_map_stands_without_a_point_cloud(stage, use, monkeypatch):  # noqa: F811
    monkeypatch.setattr(tree_cover, "files", lambda area: [])
    meta = _build(stage, use({"scrub": _land("scrub", 900, 900, 1000, 1100)}), {"scrub"})
    assert meta["area_m2"].get("forest") is None and _at(stage, 950, 950) == "scrub"


def test_a_source_that_is_sure_of_all_reads_no_point_cloud(stage, use, monkeypatch):  # noqa: F811
    monkeypatch.setattr(tree_cover, "files", lambda area: pytest.fail("read"))
    use({"scrub": _land("scrub", 900, 900, 1000, 1100)})  # no may_be_wood: France, Estonia
    landuse.fetch_landuse(stage)
    gc.build_ground_classes(stage)


def test_ground_hidden_by_the_trees_is_taken_from_beside_them(cloud):
    line = np.array([[1000.0, 900.0], [1000.0, 1100.0]])
    cloud([(980, 980, 1040, 1040)], empty=(1000, 1000, 1008, 1008))  # a gap the crowns hide: a wood all the same
    w = tree_cover.woods(None, line, 280.0, 256.0, [(3, 3), (3, 4), (4, 3), (4, 4)])
    assert w[3, 3][-1 - (1004 - 768) // 2, (1004 - 768) // 2]
    assert set(w) == {(3, 3), (3, 4), (4, 3), (4, 4)}


def test_a_files_bounds_and_its_points_near_a_line(tmp_path):
    f = _cloud(tmp_path / "a.laz", [])
    assert np.allclose(laz.bounds(f), (900.5, 900.5, 1299.5, 1199.5))
    line = np.array([[1000.0, 1000.0], [1050.0, 1000.0]])
    got, want = laz.near_whole(f, line, 60.0), laz.near(laz.read(f), line, 60.0)
    assert len(got.x) and np.array_equal(got.x, want.x) and np.array_equal(got.z, want.z)
    (tmp_path / "b.laz").write_bytes(b"no")
    with pytest.raises(ValueError):
        laz.bounds(tmp_path / "b.laz")


def test_catalonia_gives_the_files_there_and_downloads_none(tmp_path, monkeypatch):
    from acr_map_generator.core import stage as core_stage
    from acr_map_generator.sources.pointcloud import icgc_lidar

    monkeypatch.setattr(core_stage, "pointcloud_cache", lambda area: tmp_path)
    monkeypatch.setattr(icgc_lidar, "_get", lambda *a: pytest.fail("download"))
    names = [icgc_lidar.FILE.rsplit("/", 1)[1].format(k1=k) for k in ("354560", "355560", "400600")]
    for n in names:
        (tmp_path / n).write_bytes(b"")

    class Here:
        def projected_bbox(self):
            return (354_100.0, 4_560_100.0, 355_100.0, 4_560_900.0)

    p = registry.get("pointcloud", "icgc_lidar_laz")
    assert [f.name for f in p.whole_files(Here())] == names[:2]
