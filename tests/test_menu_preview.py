"""7 · Menu's preview (install/menu_preview.py): the values the builder puts in the game's menu, worked out the same way
(builder/tools/acr-additive MenuArt.cs StageRoute, MenuSurfaces.cs, Registry.AddMenu; scripts/gen-ir-spec.ps1)."""

import json

from conftest import fake_stage

from acr_map_generator import install
from acr_map_generator.install import menu_preview as mp


def _ir(
    splits=(), n=101, step=100.0, start=0, finish=100, segments=None, mix=None, geo=None, sources=None, surface="Gravel"
):
    """A Stage IR of n gates step metres apart, start and finish at those gates, splits at those gates."""
    timing = [{"type": "start", "gate": start}, *({"type": "time", "gate": g} for g in splits)]
    timing.append({"type": "finish", "gate": finish})
    d = {
        "name": "Test stage",
        "location": {"name": "Testville, Somewhere", "surface": surface},
        "length_m": (finish - start) * step,
        "coordinates": {"start_geo": geo},
        "centreline": [[0.0, 100.0 + i, 0.0] for i in range(n)],
        "gates": [{"distance": i * step} for i in range(n)],
        "timing": timing,
        "surface_segments": segments or [],
        "sources": sources or {},
    }
    if mix is not None:
        d["surface_mix"] = mix
    return d


def _write(tmp_path, d, name="ir"):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "stage.json").write_text(json.dumps(d), encoding="utf-8")
    return folder


def test_three_splits_or_more_are_all_sectors():
    ends = mp.sector_ends(_ir(splits=(20, 50, 70)))
    assert ends == [2000.0, 5000.0, 7000.0, 10000.0]


def test_fewer_splits_take_the_ones_nearest_a_third_and_two_thirds():
    assert mp.sector_ends(_ir(splits=(30, 60))) == [3000.0, 6000.0, 10000.0]
    # without splits: the gates at 1/3 and 2/3 (Math.Round), measured from the start gate
    assert mp.sector_ends(_ir(start=10, finish=100)) == [3000.0, 6000.0, 9000.0]


def test_one_split_nearest_both_thirds_takes_two_thirds_gate_for_the_second():
    # one split: Near(1/3) and Near(2/3) are both it, so the second is the gate at 2/3
    assert mp.sector_ends(_ir(splits=(40,))) == [4000.0, 6700.0, 10000.0]


def test_each_sector_has_the_kind_of_most_of_it():
    segs = [
        {"from_start_m": 0, "to_start_m": 4000, "surface": "Asphalt"},
        {"from_start_m": 4000, "to_start_m": 10000, "surface": "GravelFine"},
    ]
    d = _ir(splits=(30, 60), segments=segs)
    kinds = mp.sector_kinds(d, mp.sector_ends(d), "Gravel")
    assert kinds == ["Tarmac", "Gravel", "Gravel"]
    assert mp.sector_kinds(_ir(), [1000.0], "Snow") == ["Snow"]  # no stretch: the stage's surface


def test_kind_of_reads_the_material_names_as_the_builder():
    assert mp.kind_of("CobbleStone") == "Tarmac"
    assert mp.kind_of("Concrete") == "Tarmac"
    assert mp.kind_of("IceRough") == "Snow"
    assert mp.kind_of("GravelHard") == "Gravel"


def test_the_split_is_the_stages_own_with_two_kinds_only():
    assert mp.surface_split(_ir(mix={"Gravel": 85, "Tarmac": 15}), "Gravel") == (
        [{"kind": "Gravel", "pct": 85.0}, {"kind": "Tarmac", "pct": 15.0}],
        True,
    )
    assert mp.surface_split(_ir(mix={"Tarmac": 100}), "Tarmac") == ([{"kind": "Tarmac", "pct": 100.0}], False)


def test_the_start_in_degrees_and_minutes():
    assert mp.start_text({"lat": 52.4583, "lon": -3.6833}) == "52°27'N 3°40'W"
    assert mp.start_text({"lat": -33.9, "lon": 151.21}) == "33°54'S 151°12'E"
    assert mp.start_text(None) == ""


def test_the_info_box_is_gen_ir_specs_default():
    d = _ir(sources={"attribution": ["Data A", "Data B"], "credit": "Made with ACR Map Generator."})
    assert mp.description(d) == "Testville, Somewhere. Built from Data A, Data B. Made with ACR Map Generator."
    assert mp.description(_ir()) == "Testville, Somewhere."


def test_the_stage_rounds_as_the_builder(tmp_path):
    d = _ir(splits=(33, 66), geo={"lat": 58.149, "lon": 26.703})
    d["length_m"] = 7493.557
    m = mp.stage_menu(_write(tmp_path, d))
    assert m["length_km"] == 7.494
    assert [s["km"] for s in m["sectors"]] == [3.3, 3.3, 3.4]
    assert m["start"] == "58°08'N 26°42'E"
    assert m["elevation"] == {"min": 100, "max": 200, "start": 100}
    assert mp.stage_menu(tmp_path / "none") is None


def test_the_preview_marks_the_templates_values_and_stages_not_built(tmp_path, monkeypatch):
    a = _write(tmp_path, _ir(mix={"Gravel": 50, "Tarmac": 50}, sources={"attribution": ["X"]}), "a")
    b = _ir(mix={"Gravel": 100})
    b["length_m"] = 30000.0
    b = _write(tmp_path, b, "b")
    folders = {"t_ss1": a, "t_ss2": b, "t_ss3": None}
    monkeypatch.setattr(install.stage_spec, "read_stage", lambda sid: (fake_stage(sid), None))
    monkeypatch.setattr(install.stage_spec, "ir_folder", lambda st: folders[st.name])
    out = mp.preview(
        [("SS1", "t_ss1"), ("SS2", "t_ss2"), ("SS3", "t_ss3")],
        {"id": "t", "name": "Testville, Somewhere"},
        {"country": "EE", "location_row": "AcrMgTestville"},
    )
    loc = out["location"]
    assert loc["name"] == "Testville" and loc["country"] == "EE"
    assert loc["template"] == "Wales" and loc["description"] == "Testville, Somewhere. Built from X."
    # weighted by length: 10 km half and half, 30 km gravel
    assert loc["split"] == [{"kind": "Gravel", "pct": 87.5}, {"kind": "Tarmac", "pct": 12.5}] and loc["split_own"]
    s1, s2, s3 = out["stages"]
    assert s1["acr_id"] == "AcrMgTSS1" and s1["split_own"] and not s2["split_own"]
    # IRs built before the estimate: the templates'
    assert s1["difficulty"] == {"own": False, "level": 7, "template": "Hafren South", "old_ir": True}
    assert loc["difficulty"] == {"own": False, "level": 6, "band": "Medium", "template": "Wales"}
    assert s1["road_width"]["m"] == 4.5
    assert s3["no_ir"] and "sectors" not in s3
    assert "mix" not in s1 and "description" not in s1
    assert out["pictures"]["template"] == ["backdrop", "banner", "lobby", "tile"]


def test_no_stage_built_gives_the_location_without_values(monkeypatch):
    monkeypatch.setattr(install.stage_spec, "read_stage", lambda sid: (fake_stage(sid), None))
    monkeypatch.setattr(install.stage_spec, "ir_folder", lambda st: None)
    out = mp.preview([("SS1", "t_ss1")], {"id": "t", "name": "T"}, {})
    assert out["location"]["description"] == "" and out["location"]["split"] == []
    assert out["stages"][0]["no_ir"]


def test_the_irs_estimates_and_their_mean_for_the_location(tmp_path, monkeypatch):
    a, b = _ir(), _ir()
    a["difficulty"] = {"level": 8, "band": "Hard", "tight_per_km": 3.7}
    b["difficulty"] = {"level": 6, "band": "Medium"}
    folders = {
        "t_ss1": _write(tmp_path, a, "a"),
        "t_ss2": _write(tmp_path, b, "b"),
        "t_ss3": _write(tmp_path, _ir(), "c"),
    }
    monkeypatch.setattr(install.stage_spec, "read_stage", lambda sid: (fake_stage(sid), None))
    monkeypatch.setattr(install.stage_spec, "ir_folder", lambda st: folders[st.name])
    out = mp.preview([("SS1", "t_ss1"), ("SS2", "t_ss2"), ("SS3", "t_ss3")], {"id": "t", "name": "T"}, {})
    s1, _, s3 = out["stages"]
    assert s1["difficulty"] == {"own": True, "level": 8, "band": "Hard", "tight_per_km": 3.7}
    assert s3["difficulty"]["old_ir"] and "estimate" not in s1
    # the mean of the stages that have one, rounded half up: 7
    assert out["location"]["difficulty"] == {"own": True, "level": 7, "band": "Medium", "of": [8, 6]}


def test_the_info_box_is_installs_text_when_there_is_one(tmp_path, monkeypatch):
    folder = _write(tmp_path, _ir(sources={"attribution": ["X"]}))
    monkeypatch.setattr(install.stage_spec, "read_stage", lambda sid: (fake_stage(sid), None))
    monkeypatch.setattr(install.stage_spec, "ir_folder", lambda st: folder)
    text = "A road in the hills. Made by A. Maker. Made with ACR Map Generator. Data: X."
    out = mp.preview([("SS1", "t_ss1")], {"id": "t", "name": "T"}, {"description": text})
    assert out["location"]["description"] == text


def test_a_stage_renamed_since_build_shows_its_name_and_the_built_one(tmp_path, monkeypatch):
    folder = _write(tmp_path, _ir(mix={"Gravel": 100}))
    monkeypatch.setattr(install.stage_spec, "read_stage", lambda sid: (fake_stage(sid), None))
    monkeypatch.setattr(install.stage_spec, "ir_folder", lambda st: folder)
    names = {"t_ss1": "Le Teil", "t_ss2": "Test stage", "t_ss3": "Test", "t_ss4": None}
    monkeypatch.setattr(install.stage_spec, "stage_name", lambda st: names[st.name])
    out = mp.preview(
        [("SS1", "t_ss1"), ("SS2", "t_ss2"), ("SS3", "t_ss3"), ("SS4", "t_ss4")], {"id": "t", "name": "T"}, {}
    )
    s1, s2, s3, s4 = out["stages"]
    assert s1["name"] == "Le Teil" and s1["built_name"] == "Test stage"  # never a stage the project no longer has
    assert s2["name"] == "Test stage" and "built_name" not in s2
    assert s3["built_name"] == "Test stage"  # a name the built one starts with is still another name
    assert "built_name" not in s4  # no stage file: nothing to compare


def test_each_variant_has_its_own_row_and_the_location_the_full_stages(tmp_path, monkeypatch):
    from types import SimpleNamespace as V

    full = _ir(mix={"Gravel": 60, "Tarmac": 40})
    full["difficulty"] = {"level": 6, "band": "Medium", "width_m": 5.24}
    full["variants"] = [
        {"name": "short", "label": "", "reverse": False, "file": "variants/short/stage.json"},
        {"name": "reverse", "label": "Down", "reverse": True, "file": "variants/reverse/stage.json"},
        {"name": "gone", "label": "", "reverse": False, "file": "variants/gone/stage.json"},
    ]
    folder = _write(tmp_path, full)
    for name, built, mix, level in [
        ("short", "Test stage (Short)", {"Gravel": 100}, 4),
        ("reverse", "Test stage (Reverse)", {"Gravel": 50, "Tarmac": 50}, 9),
        ("gone", "Test stage (Gone)", {"Tarmac": 100}, 5),
    ]:
        v = _ir(finish=50, mix=mix)
        v["name"], v["difficulty"] = built, {"level": level, "band": "Medium", "width_m": 4.06}
        (folder / "variants").mkdir(exist_ok=True)
        _write(folder / "variants", v, name)
    monkeypatch.setattr(install.stage_spec, "read_stage", lambda sid: (fake_stage(sid), None))
    monkeypatch.setattr(install.stage_spec, "ir_folder", lambda st: folder)
    saved = {
        "short": V(label="", title="Short", reverse=False),
        "reverse": V(label="Down", title="Reverse", reverse=True),
        "new": V(label="", title="New", reverse=False),
    }
    monkeypatch.setattr(mp, "_saved_variants", lambda st: saved)
    out = mp.preview([("SS1", "t_ss1")], {"id": "t", "name": "T"}, {})
    (s1,) = out["stages"]
    assert s1["road_width"] == {"own": True, "m": 5.2}  # the IR's own, to 0.1 m (MenuRoadWidth.cs)
    short, rev, gone, new = s1["variants"]
    assert (short["variant"], short["name"], short["length_km"], short["difficulty"]["level"]) == (
        "short",
        "Test stage (Short)",
        5.0,
        4,
    )
    assert short["road_width"] == {"own": True, "m": 4.1} and "built_name" not in short
    # the stage mixed: a variant's own split, of one kind too (MenuSurfaces.Of)
    assert short["split"] == [{"kind": "Gravel", "pct": 100.0}] and short["split_own"]
    # its label since the build: the game would list the built name
    assert rev["reverse"] and rev["name"] == "Down" and rev["built_name"] == "Test stage (Reverse)"
    assert gone["removed"] and "title" not in gone  # built, no longer in the stage file
    assert new["no_ir"] and new["name"] == "Test stage (New)"  # in the stage file, not built yet
    # the name 1 · Route's tree gives it, its label or not
    assert (short["title"], rev["title"], new["title"]) == ("Short", "Reverse", "New")
    assert "mix" not in short and "variants" not in short
    # the location's from the full stage alone
    assert out["location"]["difficulty"]["of"] == [6]
    assert out["location"]["split"] == [{"kind": "Gravel", "pct": 60.0}, {"kind": "Tarmac", "pct": 40.0}]


def test_a_variant_of_a_stage_of_one_surface_has_the_templates_split(tmp_path, monkeypatch):
    from types import SimpleNamespace as V

    full = _ir(mix={"Gravel": 100})
    full["variants"] = [{"name": "short", "label": "", "reverse": False, "file": "variants/short/stage.json"}]
    folder = _write(tmp_path, full)
    (folder / "variants").mkdir()
    _write(folder / "variants", _ir(finish=50, mix={"Gravel": 70, "Tarmac": 30}), "short")
    monkeypatch.setattr(install.stage_spec, "read_stage", lambda sid: (fake_stage(sid), None))
    monkeypatch.setattr(install.stage_spec, "ir_folder", lambda st: folder)
    monkeypatch.setattr(mp, "_saved_variants", lambda st: {"short": V(label="", title="Short", reverse=False)})
    (short,) = mp.preview([("SS1", "t_ss1")], {"id": "t", "name": "T"}, {})["stages"][0]["variants"]
    assert short["split"] == [{"kind": "Gravel", "pct": 100.0}] and not short["split_own"]
    assert short["road_width"] == {"own": False, "m": 4.5, "template": "Hafren South"}  # an IR without width_m


def test_renamed_knows_a_part_of_the_stage_by_its_name():
    from acr_map_generator.install import stage_spec

    orig = stage_spec.stage_name
    try:
        stage_spec.stage_name = lambda st: "Le Teil"
        assert stage_spec.renamed("x", "Le Teil") is None
        assert stage_spec.renamed("x", "Le Teil (1.0-3.5 km)") is None  # export/stage_ir.py's part of a stage
        assert stage_spec.renamed("x", "ddf") == "ddf"
        stage_spec.stage_name = lambda st: ""
        assert stage_spec.renamed("x", "ddf") is None
    finally:
        stage_spec.stage_name = orig
