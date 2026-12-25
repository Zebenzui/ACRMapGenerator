"""A project's file opened while the app is open: the window that is open takes it (gui/handover.py)."""

import sys
from types import SimpleNamespace

import pytest

from acr_map_generator.gui import handover


class Page:
    """A window whose page answers with these, one for each time it is asked."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def evaluate_js(self, code):
        self.asked.append(code)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


@pytest.fixture
def pipe(monkeypatch, tmp_path):
    if sys.platform != "win32":
        pytest.skip("a named pipe: Windows only")
    monkeypatch.setenv("ACRMG_HOME", str(tmp_path))  # its own, not that of an app open on this PC


def test_without_an_app_open_the_file_is_opened_here(pipe):
    assert not handover.hand_over("a.acrmg")


def test_the_app_open_takes_one_file_after_another(pipe, tmp_path):
    got = []
    handover.listen(lambda f: got.append(f) or True)
    files = [str(tmp_path / "Côte 한글" / "p.acrmg"), str(tmp_path / "b" / "b.acrmg")]
    assert [handover.hand_over(f) for f in files] == [True, True]
    assert got == files
    handover.listen(lambda f: False)  # a second window: the first one still takes them
    assert handover.hand_over(files[0]) and got[-1] == files[0]


def test_an_app_that_is_closing_does_not_take_it(pipe):
    api = SimpleNamespace(_window=object(), _closed=True)
    handover.listen(handover.taker(api))
    assert not handover.hand_over("a.acrmg")


def test_the_project_open_already_only_comes_to_the_front(monkeypatch, tmp_path):
    front, opened = [], []
    monkeypatch.setattr(handover, "to_front", front.append)
    monkeypatch.setattr(handover, "open_in_page", lambda api, f: opened.append(f))
    monkeypatch.setattr(
        handover.threading, "Thread", lambda target, args, daemon: SimpleNamespace(start=lambda: target(*args))
    )
    here = tmp_path / "here"
    api = SimpleNamespace(_window="w", _session=SimpleNamespace(save_path=here / "here.acrmg"))
    take = handover.taker(api)
    assert take(str(here / "here.acrmg")) and front == ["w"] and not opened
    other = str(tmp_path / "other" / "other.acrmg")
    assert take(other) and front == ["w", "w"] and opened == [other]


def test_a_page_still_loading_is_asked_again():
    page = Page(RuntimeError("not loaded"), False, True)
    assert handover.open_in_page(SimpleNamespace(_window=page), 'C:\\a "b"\\p.acrmg')
    assert len(page.asked) == 3 and 'openHanded("C:\\\\a \\"b\\"\\\\p.acrmg")' in page.asked[-1]
