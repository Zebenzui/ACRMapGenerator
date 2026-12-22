"""9 · Play (install/play.py, install/gamewatch.py): the session chosen, the stages found in the game, and the start with
its link in ~mods. No game, Steam, PowerShell or builder: what they would do is put in their place."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from acr_map_generator import install
from acr_map_generator.core import paths
from acr_map_generator.install import gamewatch, jobs, play
from acr_map_generator.job import Cancelled

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "acr_map_generator" / "gui" / "web"
windows = pytest.mark.skipif(os.name != "nt", reason="the game is played on Windows only")


@pytest.fixture
def game(tmp_path, monkeypatch):
    """A game folder with ~mods and a work folder; the game closed, nothing missing."""
    root, work = tmp_path / "game", tmp_path / "work"
    for d in (install.mods_dir(root), install.dist_dir(work), install.specs_dir(work)):
        d.mkdir(parents=True)
    monkeypatch.setattr(install.folders, "game_dir", lambda: root)
    monkeypatch.setattr(install.folders, "work_dir", lambda: work)
    monkeypatch.setattr(play.needs, "requirements", lambda: [])
    monkeypatch.setattr(gamewatch, "pids", lambda: [])
    return root


def _put_in(tmp_path, acr: str = "PerafortSS4", weather: str | None = "Greece", listed: bool = True) -> Path:
    """A stage installed as `acr`; returns its folder in the project."""
    stage = tmp_path / "projects" / "perafort" / "ss4"
    ir = stage / "stage_ir" / "perafort_ss4"
    ir.mkdir(parents=True, exist_ok=True)
    work = tmp_path / "work"
    spec = {"Id": acr, "IrDir": str(ir), "Variants": [{"Row": f"{acr}FullForward"}]}
    if weather:
        spec["Weather"] = weather
    (install.specs_dir(work) / f"{acr.lower()}.json").write_text(json.dumps(spec), encoding="utf-8")
    install.container(acr, install.mods_dir(tmp_path / "game")).write_bytes(b"")
    state = install.state_path(work)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"ids": [acr] if listed else []}), encoding="utf-8")
    return stage


# --- the choice ---


def test_a_choice_that_is_not_known_goes_back_to_the_default():
    assert play.clean_choice(None) == play.DEFAULT
    c = play.clean_choice({"stage": 3, "car": "Tractor", "weather": "hail", "hour": "x", "wet": 7, "more": 1})
    assert c == {**play.DEFAULT, "wet": 1.0}
    assert play.clean_choice({"hour": float("nan")})["hour"] == play.DEFAULT["hour"]
    assert play.clean_choice({"hour": 24})["hour"] < 24


def test_the_choice_is_kept_per_project_and_follows_its_folder(tmp_path):
    a, b, moved = (tmp_path / n for n in ("a", "b", "moved"))
    mine = {"stage": "a_ss1", "car": "AudiQuattroGr4", "weather": "storm", "hour": 20.5, "wet": 0.4}
    assert play.write_choice(a, mine) == mine
    assert play.read_choice(a) == mine
    assert play.read_choice(b) == play.DEFAULT
    paths.moved_project(a, moved)
    assert play.read_choice(moved) == mine
    assert play.read_choice(a) == play.DEFAULT


def test_nothing_is_kept_without_a_project():
    assert play.write_choice(None, {"weather": "storm"})["weather"] == "storm"
    assert "play" not in paths.load_settings()


def test_snow_is_offered_where_the_region_has_it():
    assert not set(play.SNOW) & set(play.weathers("Greece"))
    assert set(play.SNOW) <= set(play.weathers("Wales"))
    assert play.weathers(None) == play.weathers("Wales")  # the template's
    assert play.weathers("a region of another version") == play.weathers("Wales")


def test_the_page_has_a_word_for_every_car_group_drive_and_weather():
    for lang in ("en", "es", "ko"):
        words = json.loads((WEB / "locales" / lang / "play.json").read_text(encoding="utf-8"))
        for c in play.CARS:
            assert f"play.group.{c['group']}" in words
            assert f"play.drive.{c['drive']}" in words
        assert all(f"play.weather.{w}" in words for w in play.WEATHERS)
    script = (WEB / "play.js").read_text(encoding="utf-8")
    icons = script[script.index("PLAY_ICONS = {") :].split("};")[0]
    assert set(re.findall(r"(\w+): \"", icons)) == set(play.WEATHERS)


def test_the_script_and_the_app_agree():
    script = (ROOT / "builder" / "scripts" / "play-session.ps1").read_text(encoding="utf-8")
    assert f"'{play.PAK}.utoc'" in script
    assert f"exit {jobs.NOT_CHECKED}" in script
    assert len({c["id"] for c in play.CARS}) == len(play.CARS) == 20


# --- the stages ---


def test_a_stage_is_found_by_its_folder_whatever_its_name(tmp_path, game):
    stage = _put_in(tmp_path)
    found = play.installed(stage, tmp_path / "work", game)
    assert found == {"id": "PerafortSS4", "row": "PerafortSS4FullForward", "weather": "Greece"}
    assert play.installed(stage.parent / "ss1", tmp_path / "work", game) is None


def test_a_stage_with_a_spec_but_not_in_the_game_is_not_installed(tmp_path, game):
    stage = _put_in(tmp_path, listed=False)
    assert play.installed(stage, tmp_path / "work", game) is None
    _put_in(tmp_path)
    install.container("PerafortSS4", install.mods_dir(game)).unlink()
    assert play.installed(stage, tmp_path / "work", game) is None


def test_a_spec_that_cannot_be_read_does_not_stop_the_others(tmp_path, game):
    stage = _put_in(tmp_path)
    (install.specs_dir(tmp_path / "work") / "a.json").write_text("{", encoding="utf-8")
    (install.specs_dir(tmp_path / "work") / "b.json").write_text('{"Id": "B", "Variants": []}', encoding="utf-8")
    assert play.installed(stage, tmp_path / "work", game)["id"] == "PerafortSS4"


def test_a_stage_installed_under_its_old_name_can_be_played(tmp_path, game):
    stage = _put_in(tmp_path)
    rows = {"SS4": {"state": "none", "length_km": 6.1, "weather": "Wales"}, "SS1": {"state": "no_ir"}}
    out = play.states([("SS4", "p_ss4"), ("SS1", "p_ss1")], rows, lambda sid: stage if sid == "p_ss4" else None)
    assert (out["SS4"]["state"], out["SS4"]["old"], out["SS4"]["region"]) == ("installed", True, "Greece")
    assert "heavySnow" not in out["SS4"]["weathers"]
    assert out["SS1"]["state"] == "no_ir" and "old" not in out["SS1"]


# --- the job ---


def _steps(monkeypatch):
    """The steps made: the script's arguments, and what the game was opened with."""
    seen = {}
    monkeypatch.setattr(
        jobs, "pwsh", lambda script, *args: seen.update(script=script, args=dict(zip(args[::2], args[1::2])))
    )
    monkeypatch.setattr(play, "open_game", lambda game, pak, log: seen.update(pak=pak))
    return seen


@windows
def test_a_session_is_prepared_with_what_was_chosen_then_opened(tmp_path, game, monkeypatch):
    stage, seen, lines = _put_in(tmp_path), _steps(monkeypatch), []
    choice = {"car": "AlpineA110", "weather": "heavyRain", "hour": 20.5, "wet": 0.8}
    job = play.play_job("p_ss4", stage, choice, lines.append)
    prepare, open_it = (what for _, _, what in job.plan)
    prepare()
    a = seen["args"]
    assert (a["-Track"], a["-Car"], a["-Weather"]) == ("PerafortSS4FullForward", "AlpineA110", "6")
    assert (a["-Hour"], a["-Wetness"], a["-Snow"]) == ("20.5000", "0.800", "0.000")
    out = Path(a["-Out"])
    out.mkdir(parents=True)
    (out / f"{play.PAK}.utoc").write_bytes(b"")
    open_it()
    assert seen["pak"] == out


@windows
def test_a_changed_game_is_opened_with_its_menus(tmp_path, game, monkeypatch):
    stage, seen, lines = _put_in(tmp_path), _steps(monkeypatch), []
    refused = [sys.executable, "-c", f"import sys; sys.exit({jobs.NOT_CHECKED})"]
    monkeypatch.setattr(jobs, "pwsh", lambda *a: refused)
    job = play.play_job("p_ss4", stage, {}, lines.append).start()
    job.wait(30)
    snap = job.snapshot()
    assert (snap["state"], snap["exit_code"], seen["pak"]) == ("done", jobs.NOT_CHECKED, None)
    assert any("opened with its menus" in ln for ln in lines)


@windows
def test_snow_lies_on_the_road_instead_of_water(tmp_path, game, monkeypatch):
    stage, seen = _put_in(tmp_path, weather=None), _steps(monkeypatch)
    play.play_job("p_ss4", stage, {"weather": "heavySnow", "wet": 0.6}, print).plan[0][2]()
    assert (seen["args"]["-Wetness"], seen["args"]["-Snow"]) == ("0.000", "0.600")


@windows
def test_a_weather_the_region_does_not_have_is_refused(tmp_path, game, monkeypatch):
    stage = _put_in(tmp_path)
    _steps(monkeypatch)
    with pytest.raises(RuntimeError, match="Greece"):
        play.play_job("p_ss4", stage, {"weather": "blizzard"}, print).plan[0][2]()


@windows
@pytest.mark.parametrize("state, says", [("open", "close it first"), ("stuck", "end it first")])
def test_no_second_game(tmp_path, game, monkeypatch, state, says):
    stage = _put_in(tmp_path)
    monkeypatch.setattr(gamewatch, "state", lambda: state)
    with pytest.raises(RuntimeError, match=says):
        play.play_job("p_ss4", stage, {}, print)


@windows
def test_what_is_missing_or_not_installed_is_said_before_the_start(tmp_path, game, monkeypatch):
    with pytest.raises(RuntimeError, match="not in the game"):
        play.play_job("p_ss4", tmp_path / "projects" / "perafort" / "ss4", {}, print)
    reqs = [
        {"key": "blender", "title": "Blender", "ok": False, "detail": "not found"},  # an install's, not a session's
        {"key": "dotnet", "title": ".NET SDK", "ok": False, "detail": "not found"},
    ]
    assert [r["key"] for r in play.missing(reqs)] == ["dotnet"]
    monkeypatch.setattr(play.needs, "requirements", lambda: reqs)
    with pytest.raises(RuntimeError, match="NET SDK"):
        play.play_job("p_ss4", _put_in(tmp_path), {}, print)


# --- the link in ~mods ---


@pytest.fixture
def pak(tmp_path):
    d = tmp_path / "work" / "acr" / "play" / "sessions" / "1"
    d.mkdir(parents=True)
    for ext in ("pak", "ucas", "utoc"):
        (d / f"{play.PAK}.{ext}").write_bytes(b"x")
    return d


@windows
def test_the_link_is_there_while_the_game_opens_and_gone_after(game, pak, monkeypatch):
    link, seen = install.mods_dir(game) / play.LINK, []
    monkeypatch.setattr(play, "launch", lambda: seen.append((link / f"{play.PAK}.utoc").is_file()))
    monkeypatch.setattr(gamewatch, "held_by_game", lambda f: bool(seen))
    play.open_game(game, pak, print)
    assert seen == [True]
    assert not os.path.lexists(link)
    assert len(list(pak.iterdir())) == 3  # what it led to stays


@windows
@pytest.mark.parametrize("ends", ["no steam", "not opened", "cancelled"])
def test_the_link_is_gone_when_the_game_does_not_open(game, pak, monkeypatch, ends):
    def launch():
        if ends == "no steam":
            raise RuntimeError("Steam was not found")

    def cancelled():
        if ends == "cancelled":
            raise Cancelled()

    monkeypatch.setattr(play, "launch", launch)
    monkeypatch.setattr(play, "check_cancelled", cancelled)
    monkeypatch.setattr(play, "OPEN_TIMEOUT_S", 0.1)
    monkeypatch.setattr(gamewatch, "held_by_game", lambda f: False)
    with pytest.raises((RuntimeError, Cancelled)):
        play.open_game(game, pak, print)
    assert list(install.mods_dir(game).iterdir()) == []
    assert len(list(pak.iterdir())) == 3


@windows
def test_another_window_of_the_app_may_take_the_link_out_first(game, pak, monkeypatch):
    monkeypatch.setattr(play, "launch", lambda: None)
    monkeypatch.setattr(gamewatch, "held_by_game", lambda f: play.clean(game) or True)
    play.open_game(game, pak, print)
    assert list(install.mods_dir(game).iterdir()) == []


@windows
def test_a_link_left_behind_is_taken_out_and_nothing_else(game, pak):
    import _winapi

    mods = install.mods_dir(game)
    (mods / "zz_acrmg_s_perafortss4_P.utoc").write_bytes(b"")
    assert play.clean() is False
    _winapi.CreateJunction(str(pak), str(mods / play.LINK))
    assert play.clean() is True
    assert [f.name for f in mods.iterdir()] == ["zz_acrmg_s_perafortss4_P.utoc"]
    assert len(list(pak.iterdir())) == 3


def test_a_folder_of_that_name_with_files_in_it_is_not_deleted(game):
    d = install.mods_dir(game) / play.LINK
    d.mkdir()
    (d / "mine.txt").write_text("x", encoding="utf-8")
    with pytest.raises(OSError):
        play.clean()
    assert (d / "mine.txt").is_file()


# --- the game's process ---


@windows
def test_who_holds_a_file_open(tmp_path, monkeypatch):
    f = tmp_path / "a.pak"
    f.write_bytes(b"x")
    monkeypatch.setattr(gamewatch, "pids", lambda: [os.getpid()])
    assert gamewatch.held_by_game(f) is False
    with f.open("rb"):
        assert gamewatch.held_by_game(f) is True
        monkeypatch.setattr(gamewatch, "pids", lambda: [])
        assert gamewatch.held_by_game(f) is False
    assert gamewatch.held_by_game(tmp_path / "none") is False


@windows
def test_a_game_without_a_window_is_stuck_only_after_a_while(monkeypatch):
    clock, shown, age = [1000.0], {7}, [600.0]
    monkeypatch.setattr(gamewatch, "_windowless", {})
    monkeypatch.setattr(gamewatch.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(gamewatch, "pids", lambda: [7])
    monkeypatch.setattr(gamewatch, "_with_window", lambda: shown)
    monkeypatch.setattr(gamewatch, "_age", lambda pid: age[0])
    assert gamewatch.state() == "open"
    shown.clear()  # closing
    assert gamewatch.state() == "open"
    clock[0] += gamewatch.WINDOWLESS_S + 1
    assert gamewatch.state() == "stuck"
    age[0] = 20.0  # one just started has no window yet
    assert gamewatch.state() == "open"
    age[0] = 600.0
    shown.add(7)  # its window came back
    assert gamewatch.state() == "open"
    monkeypatch.setattr(gamewatch, "pids", lambda: [])
    assert gamewatch.state() == "closed"


@windows
def test_only_a_stuck_game_is_ended(monkeypatch):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        monkeypatch.setattr(gamewatch, "pids", lambda: [p.pid])
        monkeypatch.setattr(gamewatch, "_stuck", lambda running: [])
        assert gamewatch.end_stuck() == 0
        assert p.poll() is None
        monkeypatch.setattr(gamewatch, "_stuck", lambda running: running)
        assert gamewatch.end_stuck() == 1
        assert p.wait(5) == 1
    finally:
        if p.poll() is None:
            p.kill()


@windows
def test_a_stage_not_in_the_game_is_installed_first(tmp_path, game, monkeypatch):
    """Its spec is read once it is there: the session is made with the row the install gave it."""
    seen, done = _steps(monkeypatch), []
    stage = tmp_path / "projects" / "perafort" / "ss4"

    def put_in():
        done.append("install")
        _put_in(tmp_path, acr="AcrMgPerafortSS4")

    install_job = jobs.InstallJob("install", [(None, "install", put_in)], env={"A": "b"}, cwd=tmp_path)
    job = play.play_job("p_ss4", stage, {}, print, install_job)
    job.start()
    job.wait(30)
    assert [s["step"] for s in job.snapshot()["steps"]] == ["install", "prepare", "open"]
    assert job.snapshot()["state"] == "done"
    assert (done, job.env) == (["install"], {"A": "b"})
    assert seen["args"]["-Track"] == "AcrMgPerafortSS4FullForward"
