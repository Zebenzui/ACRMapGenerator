"""The 3D view's Ground look (builds/ground_look.py): the classes in the colours the game draws their textures in, from
the builder's own config, a colour for every surface code, and the land cover map as a picture."""

import gzip
import json
from pathlib import Path

import numpy as np
from PIL import Image

from acr_map_generator.builds import ground_look as gl
from acr_map_generator.core.surfaces import OTHER_MESH_MATERIALS, SURFACES
from acr_map_generator.native_terrain_texturing import CHOICES, DEFAULTS, STYLES, land_cover_textures

CONFIG = Path(__file__).resolve().parents[1] / "builder" / "config" / "native-ground.toml"
VISUALS = CONFIG.with_name("visuals.toml")


def test_a_textures_colour_is_its_mean_mixed_with_grey_and_tinted():
    looks = {"T_A": {"mean": [0.2, 0.1, 0.0], "saturation": 0.5, "tint": [2.0, 1.0, 1.0]}}
    grey = 0.2 * 0.2126 + 0.1 * 0.7152
    lin = [(grey + 0.5 * (m - grey)) * t for m, t in zip((0.2, 0.1, 0.0), (2.0, 1.0, 1.0))]
    want = "#" + "".join(f"{round((1.055 * v ** (1 / 2.4) - 0.055) * 255):02x}" for v in lin)
    assert gl.drawn_colour("/Game/X/T_A", looks) == want
    assert gl.drawn_colour("/Game/X/T_GravelOnSoil_00_BC", {}) == gl.FALLBACK["T_GravelOnSoil_00_BC"]
    assert gl.drawn_colour("/Game/X/T_Unknown", {}) == gl.GRASS


def test_every_texture_the_app_offers_has_a_colour_of_its_own():
    """From the builder's [ground_look.*] means, or picked by eye: none falls back to the plain grass."""
    looks = gl._looks(CONFIG)
    textures = {t for by in CHOICES.values() for tex, _ in by.values() for t in tex}
    textures |= {t for s in STYLES for tex, _ in land_cover_textures(s).values() for t in tex}
    plain = {t for t in textures if t.rsplit("/", 1)[-1] not in looks and t.rsplit("/", 1)[-1] not in gl.FALLBACK}
    assert not plain


def test_a_look_has_the_stages_choices_and_a_colour_for_every_code():
    cfg = dict(DEFAULTS, **STYLES["greece"], dirt_slope_deg=30.0)
    got = gl.look(cfg, CONFIG)
    assert set(got["classes"]) == set(CHOICES) and got["dirt_slope_deg"] == 30.0
    assert got["terrain"] == "GRS+" and "GRS+" not in got["codes"]
    codes = {s.code for s in SURFACES.values()} | {c for m, (c, _) in OTHER_MESH_MATERIALS.items() if m != "terrain"}
    assert set(got["codes"]) == codes
    assert got["codes"]["DB0+"] == got["classes"]["verge"]  # the verge, as the builder's codes_verge
    assert got["codes"]["DitchEarth"] == got["classes"]["dirt"]
    assert got["codes"]["TSD+"] == gl.TARMAC and got["codes"]["GM0+"] == gl.GRAVEL
    other = gl.look(dict(DEFAULTS, **STYLES["wales"]), CONFIG)
    assert got["classes"]["verge"] != other["classes"]["verge"]  # pebbles, not gravel on soil


def test_the_land_cover_map_as_a_picture(tmp_path):
    ir = tmp_path / "ir_x"
    folder = ir / "render" / "land_cover"
    folder.mkdir(parents=True)
    grid = np.array([[0, 1], [2, 0], [1, 1]], np.uint8)  # 3 rows (north first), 2 columns
    (folder / "cover.u8.gz").write_bytes(gzip.compress(grid.tobytes()))
    m = {"grid": "cover.u8.gz", "width": 2, "height": 3, "cell_m": 1.0, "min_x": -5.0, "min_z": 10.0,
         "classes": ["", "meadow", "forest"]}  # fmt: skip
    (folder / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    got = gl.cover_image(ir, {"meadow": "#102030", "forest": "#405060"}, tmp_path / "viewer")
    assert got["bounds_xz"] == [-5.0, 10.0, -3.0, 13.0]
    px = np.asarray(Image.open(got["path"]))
    assert px.shape == (3, 2, 4)
    assert tuple(px[0, 1]) == (0x10, 0x20, 0x30, 255) and tuple(px[1, 0]) == (0x40, 0x50, 0x60, 255)
    assert px[0, 0, 3] == 0 and px[1, 1, 3] == 0  # no class: clear
    again = gl.cover_image(ir, {"meadow": "#102030", "forest": "#405060"}, tmp_path / "viewer")
    assert again["path"] == got["path"]
    other = gl.cover_image(ir, {"meadow": "#ffffff", "forest": "#405060"}, tmp_path / "viewer")
    assert other["path"] != got["path"] and not Path(got["path"]).exists()  # another style: a new picture
    assert gl.cover_image(tmp_path / "none", {}, tmp_path / "viewer") is None


def test_the_scene_has_a_ground_look_only_when_the_stage_draws_the_games_textures(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from acr_map_generator.builds import scene3d

    st = SimpleNamespace(area=SimpleNamespace(data_dir=tmp_path / "data"))
    monkeypatch.setattr(scene3d, "terrain_text", lambda _id: "")
    assert scene3d._native_ground("x", st, {}, tmp_path / "ir")["enabled"] is False  # the view can still switch to it
    monkeypatch.setattr(scene3d, "terrain_text", lambda _id: '[native_ground]\nenabled = true\nrock = "lichen"\n')
    got = scene3d._native_ground("x", st, {}, tmp_path / "ir")
    assert got["cover"] is None and got["rock_slope_deg"] == DEFAULTS["rock_slope_deg"] and got["worn"] == []
    assert got["classes"]["rock"] == gl.FALLBACK["T_LichenedRockVclkdculw_B"]
    text = "[native_ground]\nenabled = true\nland_cover = true\n"
    monkeypatch.setattr(scene3d, "terrain_text", lambda _id: text)
    assert scene3d._native_ground("x", st, {}, tmp_path / "ir")["cover"] is None  # no map in the Stage IR


def test_the_edge_is_worn_beside_the_asphalt_looks_that_have_one():
    """The builder's road_edge: in its asphalt looks, not Greece's, and not on gravel. A stretch without a look of its
    own takes the stage's main look (its menu surface) or its kind's."""
    seg = lambda a, b, surface, style: {"from": a, "to": b, "surface": surface, "style": style}  # noqa: E731
    ir = {
        "location": {"surface": "Tarmac"},
        "surface_segments": [
            seg(0, 100, "TarmacSmooth", "tarmac_alsace_dark"),
            seg(100, 150, "TarmacSmooth", "tarmac_montecarlo"),  # runs on: one stretch
            seg(150, 300, "GravelFine", "gravel_fine"),
            seg(300, 400, "TarmacSmooth", "tarmac_greece"),  # Greece's asphalt has no worn edge
            seg(400, 500, "TarmacSmooth", None),  # the main look
            seg(500, 600, "GravelHard", None),  # Hafren's gravel
        ],
    }
    got = gl.worn_edges(ir, "tarmac_alsace", VISUALS)
    assert got["worn"] == [[0, 150], [400, 500]]
    assert set(got["open"]) == {"DitchEarth", "DB0+", "VergeEdge"}
    assert gl.worn_edges(ir, "tarmac_greece", VISUALS)["worn"] == [[0, 150]]
    assert gl.worn_edges({}, None, VISUALS)["worn"] == []
