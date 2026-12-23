"""Whether a country's servers answer from here (core/reach.py): asked once, remembered, told to the Log."""

import threading
import time

import pytest
import requests

from acr_map_generator.core import reach, registry

A, B = "a.example", "b.example"
ASK = reach._ask  # the real one: conftest puts another in its place


@pytest.fixture
def servers(monkeypatch):
    """The hosts that answer (a set to change), and those asked."""
    up, asked = set(), []

    def ask(host):
        asked.append(host)
        return host in up

    monkeypatch.setattr(reach, "_ask", ask)
    return up, asked


def test_one_that_answered_is_not_asked_again(servers):
    up, asked = servers
    up |= {A, B}
    assert reach.known((A, B)) is None
    assert reach.answers((A, B), "Here")
    up.clear()  # down for a day: its Fetch fails, the stage does not turn to coarser data
    assert reach.answers((A, B), "Here")
    assert sorted(asked) == [A, B]
    (line,) = reach.take_lines()
    assert line.startswith("Here: the servers answer")
    assert reach.take_lines() == []


def test_one_that_did_not_is_asked_again_later(servers, monkeypatch):
    up, asked = servers
    up.add(A)
    assert not reach.answers((A, B), "Here")
    assert not reach.answers((A, B), "Here")
    assert sorted(asked) == [A, B]
    assert f"no answer from {B};" in reach.take_lines()[0]
    monkeypatch.setattr(reach, "RETRY_S", 0.0)
    up.add(B)
    assert reach.answers((A, B), "Here")
    assert asked[2:] == [B]


def test_several_at_once_ask_once(monkeypatch):
    asked = []

    def slow(host):
        asked.append(host)
        time.sleep(0.05)
        return False

    monkeypatch.setattr(reach, "_ask", slow)
    threads = [threading.Thread(target=reach.answers, args=((A,), "Here")) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert asked == [A]


def test_any_answer_counts_and_none_does_not(monkeypatch):
    class Answer:
        status_code = 403

        def close(self):
            pass

    monkeypatch.setattr(requests, "get", lambda *a, **kw: Answer())
    assert ASK(A)

    def blocked(*a, **kw):
        raise requests.ConnectTimeout("timed out")

    monkeypatch.setattr(requests, "get", blocked)
    assert not ASK(A)


def test_a_broken_file_is_as_none(servers):
    servers[0].add(A)
    reach._file().parent.mkdir(parents=True)
    reach._file().write_text("{", encoding="utf-8")
    assert reach.answers((A,), "Here")
    assert reach.known((A,)) is True


def test_the_map_asks_only_where_servers_are_asked_first(monkeypatch):
    from acr_map_generator.gui.api import Api

    api = Api()
    monkeypatch.setattr(reach, "_ask", lambda host: True)
    assert api.reach_check(6.0, 45.0) is False  # France: its servers are not asked
    assert api.reach_check(19.97, 49.97) is True
    assert reach.known(registry.get("terrain", "pl_gugik_nmt").info.hosts)
    assert any("the servers answer" in line for line in api.log()["lines"])
    assert api.reach_check(19.97, 49.97) is False  # known now
