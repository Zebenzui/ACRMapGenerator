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
from acr_map_generator.install import gamewatch, jobs, needs, play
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
    assert f"-in {jobs.NOT_FITTING}, {jobs.UNTRIED})" in script
    program = (ROOT / "builder" / "tools" / "acr-play" / "Program.cs").read_text(encoding="utf-8")
    assert all(f"return {code};" in program for code in (jobs.NOT_FITTING, jobs.UNTRIED))
    page = (WEB / "play.js").read_text(encoding="utf-8")
    assert f"j.exit_code === {jobs.UNTRIED};" in page and f"j.exit_code === {jobs.NOT_FITTING} " in page
    assert len({c["id"] for c in play.CARS}) == len(play.CARS) == 20


# --- the game's cars ---


def _row(make: str, name: str, year: int, hp: int, drive: str, of: str) -> dict:
    """A row of the game's car table as acr-ref exports it, what the app reads of it."""
    return {
        "Manufacturer": {"Table": "Manufacturers", "Row": make},
        "Name": {"Key": "x", "SourceString": name, "LocalizedString": name},
        "ModelYear": year,
        "Power": hp,
        "WheelDrive": {"Table": "WheelDrives", "Row": drive},
        "Class": {"Table": "CarsClasses", "Row": of},
    }


CLASS = {"historic": "H2", "wrc": "WR20Evo1", "rally2": "Rally4", "groupB": "S", "groupA": "A8_Evo3", "kitCar": "K11"}


def _table() -> dict:
    """The table of the game the known cars are from (CARS), in another order."""
    makes = {v: k for k, v in play.MAKES.items()}
    drives = {v: k for k, v in play.DRIVES.items()}
    return {
        c["id"]: _row(
            makes.get(c["make"], c["make"]), c["name"], c["year"], c["hp"], drives[c["drive"]], CLASS[c["group"]]
        )
        for c in reversed(play.CARS)
    }


def test_the_cars_of_the_game_known_come_out_as_they_are_written_here():
    assert play.cars_of(_table()) == play.CARS


def test_a_car_new_in_the_game_is_listed_whatever_is_not_known_of_it():
    rows = {**_table(), "New": _row("Lada", "Lada VFTS", 1983, 160, "Six", "Z1"), "Bad": {"Name": None}, "None": None}
    new = [c for c in play.cars_of(rows) if c["id"] not in {x["id"] for x in play.CARS}]
    assert new == [
        {"id": "New", "make": "Lada", "name": "VFTS", "year": 1983, "hp": 160, "drive": None, "group": None},
    ]


@pytest.fixture
def table(tmp_path, game, monkeypatch):
    """acr-ref in the work folder, put in its place: writes the table it is given and counts its calls."""
    tool = tmp_path / "work" / "bin" / "acr-ref" / "acr-ref.exe"
    tool.parent.mkdir(parents=True)
    tool.write_bytes(b"")
    t = {"rows": _table(), "build": "100", "calls": 0}

    def export(args, **kw):
        t["calls"] += 1
        if t["rows"] is None:
            raise subprocess.CalledProcessError(2, args)
        Path(args[args.index("--out") + 1]).write_text(json.dumps([{"Rows": t["rows"]}]), encoding="utf-8")

    monkeypatch.setattr(play, "run_text", export)
    monkeypatch.setattr(play.needs, "usmap", lambda g, w: (Path(f"{t['build']}.usmap") if t["build"] else None, True))
    return t


def test_the_cars_are_read_once_for_each_version_of_the_game(table):
    table["rows"]["New"] = _row("Lada", "VFTS", 1983, 160, "Rear", "B2")
    assert "New" not in {c["id"] for c in play.cars()}  # not read yet
    assert "New" in {c["id"] for c in play.read_cars()}
    assert play.read_cars() == play.cars() and table["calls"] == 1
    assert play.clean_choice({"car": "New"})["car"] == "New"
    table["build"] = "101"
    del table["rows"]["New"]
    assert play.read_cars() == play.CARS and table["calls"] == 2


@pytest.mark.parametrize("gone", ["table", "usmap", "tool", "kept"])
def test_cars_that_cannot_be_read_leave_those_there_are(tmp_path, table, gone):
    if gone == "table":
        table["rows"] = None
    elif gone == "usmap":  # after an update, until the mappings of the new version are made
        table["build"] = None
    elif gone == "tool":
        (tmp_path / "work" / "bin" / "acr-ref" / "acr-ref.exe").unlink()
    else:
        table["rows"] = None
        kept = tmp_path / "work" / "acr" / "play" / "cars.json"
        kept.parent.mkdir(parents=True)
        kept.write_text('{"game": "100", "cars": [{"id": "Half"}]}', encoding="utf-8")
    assert play.read_cars() == play.CARS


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
    refused = [sys.executable, "-c", f"import sys; sys.exit({jobs.NOT_FITTING})"]
    monkeypatch.setattr(jobs, "pwsh", lambda *a: refused)
    job = play.play_job("p_ss4", stage, {}, lines.append).start()
    job.wait(30)
    snap = job.snapshot()
    assert (snap["state"], snap["exit_code"], seen["pak"]) == ("done", jobs.NOT_FITTING, None)
    assert any("opened with its menus" in ln for ln in lines)


@windows
def test_an_updated_game_that_still_fits_is_opened_only_when_asked_to_try(tmp_path, game, monkeypatch):
    stage, seen, lines = _put_in(tmp_path), _steps(monkeypatch), []
    record = jobs.pwsh
    monkeypatch.setattr(jobs, "pwsh", lambda *a: [sys.executable, "-c", f"import sys; sys.exit({jobs.UNTRIED})"])
    job = play.play_job("p_ss4", stage, {}, lines.append).start()
    job.wait(30)
    snap = job.snapshot()
    assert (snap["state"], snap["exit_code"], "pak" in seen) == ("done", jobs.UNTRIED, False)
    called = []
    monkeypatch.setattr(jobs, "pwsh", lambda *a: called.append(a) or record(*a[:1]))
    play.play_job("p_ss4", stage, {}, print).plan[0][2]()
    play.play_job("p_ss4", stage, {}, print, try_it=True).plan[0][2]()
    assert ["-Try" in a for a in called] == [False, True]


@windows
def test_a_version_of_the_game_found_good_is_not_asked_about_again(tmp_path, game, monkeypatch):
    stage, seen = _put_in(tmp_path), _steps(monkeypatch)
    play.found_good()  # nothing was made yet
    assert play.versions_found_good() == []
    version = tmp_path / "work" / "acr" / "play" / "version.txt"
    version.parent.mkdir(parents=True)
    for v in ("aa", "aa", "bb"):
        version.write_text(v, encoding="utf-8")
        play.found_good()
    assert play.versions_found_good() == ["aa", "bb"]
    play.play_job("p_ss4", stage, {}, print).plan[0][2]()
    assert seen["args"]["-Accept"] == "aa,bb"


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


@pytest.mark.parametrize("running", [[], [7]])
def test_install_and_play_see_the_same_game(monkeypatch, running):
    monkeypatch.setattr(gamewatch, "pids", lambda: running)
    assert needs.game_running() is bool(running)
