"""The 3D view's Ground look: the stage's [native_ground] drawn in plain colours over the Stage IR's terrain, where
the game draws its own tiling textures (native_terrain_texturing.py, the builder's NativeGround.cs).

The view colours the terrain as the builder sorts it, triangle by triangle: by its surface code (the verge, ditches,
the road), else by its slope (dirt, rock), else by the land cover map (with land_cover), else grass. Each class's
colour is the one the game draws its texture in: the texture's mean colour, mixed with grey by its saturation and
multiplied by its tint ([ground_look.*] in the builder's config/native-ground.toml). A texture without an entry there
takes a colour picked by eye (FALLBACK). Plain colours, no game texture: where each class goes, not how it looks up
close. The builder's patches of a class's textures and its smooth borders are not drawn.

Beside a road whose look has a worn edge ([textured.<style>] road_edge in the builder's config/visuals.toml: its
asphalt looks), the builder draws the verge, the edge strip and the unlined ditches (road_edge_open_codes) as the ground
around them, the asphalt worn into it: the view colours them as the terrain there (worn_edges).
"""

from __future__ import annotations

import gzip
import json
import re
import tomllib
from functools import cache
from pathlib import Path

import numpy as np

from ..core.surfaces import OTHER_MESH_MATERIALS, SURFACES
from ..native_terrain_texturing import CHOICES, land_cover_textures, nearest_style

# the colours of textures without a [ground_look.*] mean in the builder's config (sRGB, by eye from the game)
FALLBACK = {
    "T_Rock_Surface_rmshykp0_2K_D": "#7f7a72",
    "T_LichenedRockVclkdculw_B": "#77736a",
    "T_GravelOnSoil_00_BC": "#8c8273",
    "T_PebblesSoilGrit_BC": "#a69a86",
}
GRASS = "#5c5c2d"  # any other texture: the default grass's colour
# the road and the linings, by surface code (what is not the terrain): their colours in the view
TARMAC, GRAVEL, SNOW, CONCRETE, PAINT = "#5b5c5f", "#978b77", "#e6ebef", "#a8aaac", "#e4e4e4"


# the builder's road_edge_open_codes, when its config/visuals.toml cannot be read
OPEN_CODES = ("DitchEarth", "DB0+", "VergeEdge")
# a stretch without a look of its own: its kind's (stage_spec.AUTO_STYLE; the menu surface's: the stage's main look)
AUTO_STYLE = {"Tarmac": "tarmac", "Gravel": "gravel_hard", "Snow": "gravel_hard"}


def _builder_config(name: str = "native-ground.toml") -> Path:
    from ..install.folders import BUILDER

    return BUILDER / "config" / name


@cache
def _edge_styles(path: Path) -> tuple[frozenset[str], tuple[str, ...]]:
    """The road styles with a worn edge ([textured.<style>] road_edge) and the codes drawn as the ground beside them
    ([textured] road_edge_open_codes), from the builder's config/visuals.toml; none of the styles when it cannot be
    read. Read line by line, as export/scenery.by_reference: the builder's TOML is its own, not tomllib's."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return frozenset(), OPEN_CODES
    table, styles, codes = None, set(), OPEN_CODES
    for line in lines:
        if m := re.match(r"\s*\[([^\]]+)\]", line):
            table = m.group(1).strip()
        elif table and table.startswith("textured.") and re.match(r"\s*road_edge\s*=\s*\"[^\"]+\"", line):
            styles.add(table.removeprefix("textured."))
        elif table == "textured" and (m := re.match(r"\s*road_edge_open_codes\s*=\s*\[([^\]]*)\]", line)):
            codes = tuple(re.findall(r'"([^"]+)"', m.group(1)))
    return frozenset(styles), codes


def worn_edges(ir: dict, main_style: str | None, visuals: Path | None = None) -> dict:
    """Where the road's edge is worn into the ground (a Stage IR's surface_segments, each with its look's style): `worn`
    [[from, to], ...] on the line's distances (the gates' scale), and `open`, the codes drawn as the ground there.
    main_style: the stage's main look (stage_spec.road_style), for the stretches of the menu surface without one."""
    styles, codes = _edge_styles(visuals or _builder_config("visuals.toml"))
    surface = (ir.get("location") or {}).get("surface")
    worn = []
    for seg in ir.get("surface_segments", []):
        info = SURFACES.get(seg.get("surface"))
        kind = info.category if info else None
        style = seg.get("style") or (main_style if kind == surface else None) or AUTO_STYLE.get(kind)
        if style in styles:
            if worn and abs(worn[-1][1] - seg["from"]) < 1e-6:
                worn[-1][1] = seg["to"]
            else:
                worn.append([seg["from"], seg["to"]])
    return {"worn": worn, "open": list(codes)}


@cache
def _looks(path: Path) -> dict[str, dict]:
    """The builder's [ground_look.<texture>] entries, {} when its config cannot be read."""
    try:
        return tomllib.loads(path.read_text(encoding="utf-8")).get("ground_look", {})
    except (OSError, ValueError):
        return {}


def _srgb(lin: np.ndarray) -> str:
    c = np.clip(lin, 0.0, 1.0)
    s = np.where(c <= 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055)
    return "#" + "".join(f"{round(float(v) * 255):02x}" for v in s)


def drawn_colour(texture: str, looks: dict[str, dict]) -> str:
    """The colour (sRGB hex) the game draws a texture (its /Game/ path) in: its mean mixed with grey by its saturation,
    times its tint; FALLBACK (or GRASS) without a mean."""
    name = texture.rsplit("/", 1)[-1]
    look = looks.get(name)
    if not look or "mean" not in look:
        return FALLBACK.get(name, GRASS)
    mean = np.asarray(look["mean"], dtype=float)
    grey = float(mean @ (0.2126, 0.7152, 0.0722))
    lin = (grey + float(look.get("saturation", 1.0)) * (mean - grey)) * np.asarray(look.get("tint", (1, 1, 1)), float)
    return _srgb(lin)


def _mixed(textures: tuple[str, ...], looks: dict[str, dict]) -> str:
    """One colour for a class's textures: their colours averaged (the builder lays them in patches)."""
    rgb = np.array([[int(c[i : i + 2], 16) for i in (1, 3, 5)] for c in (drawn_colour(t, looks) for t in textures)])
    return "#" + "".join(f"{round(float(v)):02x}" for v in rgb.mean(axis=0))


def code_colours(classes: dict[str, str]) -> dict[str, str]:
    """The colour of every collision code but the terrain's: the road by its kind, the verge and the linings as the
    builder draws them (the verge class for DB0+, the strip and the gravel ditches; dirt for the earth and dirt
    ditches; rock for bare rock)."""
    out = {}
    for s in SURFACES.values():
        out[s.code] = (
            classes["grass"] if s.name.startswith("Grass") else {"Tarmac": TARMAC, "Snow": SNOW}.get(s.category, GRAVEL)
        )
    for m, (code, _) in OTHER_MESH_MATERIALS.items():
        if m == "terrain":
            continue
        if m in ("verge", "verge_edge", "ditch_gravel"):
            out[code] = classes["verge"]
        elif m.startswith("ditch_concrete"):
            out[code] = CONCRETE
        elif m.startswith(("ditch_dirt", "ditch_earth")):
            out[code] = classes["dirt"]
        elif m == "ground_rock":
            out[code] = classes["rock"]
        elif m == "road_line":
            out[code] = PAINT
    return out


def look(cfg: dict, config: Path | None = None) -> dict:
    """The colours and rules of a [native_ground] (every key, as native_terrain_texturing.read gives): `classes`
    {grass, dirt, rock, verge: colour}, `cover` {land cover class: colour}, the slopes, `codes` {surface code: colour},
    `terrain` (the terrain's code)."""
    looks = _looks(config or _builder_config())
    classes = {c: _mixed(CHOICES[c][cfg[c]][0], looks) for c in CHOICES}
    cover = {k: _mixed(tex, looks) for k, (tex, _) in land_cover_textures(nearest_style(cfg)).items()}
    return {
        "classes": classes,
        "cover": cover,
        "dirt_slope_deg": cfg["dirt_slope_deg"],
        "rock_slope_deg": cfg["rock_slope_deg"],
        "codes": code_colours(classes),
        "terrain": OTHER_MESH_MATERIALS["terrain"][0],
    }


def cover_image(ir_dir: Path, colours: dict[str, str], out_dir: Path) -> dict | None:
    """The Stage IR's land cover map (render/land_cover/) as an RGBA PNG in out_dir, each class in its colour, clear
    where there is none (north up: the first row at min_z); its path and bounds_xz. Its name holds the map's and the
    colours' hash, so a new build or another style makes a new one. None without a map."""
    import hashlib

    from PIL import Image

    folder = ir_dir / "render" / "land_cover"
    try:
        m = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        grid = np.frombuffer(gzip.decompress((folder / m["grid"]).read_bytes()), np.uint8)
    except (OSError, ValueError, KeyError):
        return None
    w, h, cell = int(m["width"]), int(m["height"]), float(m["cell_m"])
    grid = grid.reshape(h, w)
    lut = np.zeros((256, 4), np.uint8)
    for k, name in enumerate(m["classes"]):
        if name in colours:
            c = colours[name]
            lut[k] = (int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16), 255)
    key = hashlib.sha256(grid.tobytes() + json.dumps(colours, sort_keys=True).encode()).hexdigest()[:12]
    out = out_dir / f"{ir_dir.name}_cover_{key}.png"
    if not out.is_file():
        out_dir.mkdir(parents=True, exist_ok=True)
        for old in out_dir.glob(f"{ir_dir.name}_cover_*.png"):
            old.unlink()
        Image.fromarray(lut[grid], "RGBA").save(out)
    x0, z0 = float(m["min_x"]), float(m["min_z"])
    return {"path": str(out), "bounds_xz": [x0, z0, x0 + w * cell, z0 + h * cell]}
