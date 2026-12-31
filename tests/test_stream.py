import json

from brain.agent import Agent
from tools.stream import Chain, next_name


def test_names_go_on_from_the_last_number():
    assert next_name("plat6", lambda n: n in ("plat7", "plat8")) == "plat9" and next_name("mart", lambda n: False) == "mart1"


def test_it_goes_back_one_save_after_two_short_sessions():
    c = Chain("a")
    assert not c.ended("b", 1800, True) and c.last == "b"
    assert c.ended("c", 20, True) and c.last == "c"
    assert c.ended("d", 20, True) and c.last == "b"
    assert not c.ended("e", 1800, True) and c.last == "e" and c.short == 0


def test_the_first_save_is_never_thrown_away():
    c = Chain("a")
    for n in "bcdef":
        c.ended(n, 5, False)
    assert c.last == "a"


def walk(monkeypatch, end, battle):
    """One decision to walk to a door that ends like that; returns how often the door counts as tried."""
    a = Agent.__new__(Agent)
    a.tried, a.ways, a.links, a.local, a.big, a.journal, a.seen, a.replan, a.idle, a.nuz = {}, {}, {}, [{"goal": "g", "done": None}], None, [], set(), None, 0, None
    a.stats, a.since = {"low": 0}, {"talked": [], "heard": []}
    door = {"label": "A", "what": "door to X", "steps": 3, "x": 1, "z": 2, "kind": "door", "then": "enter"}
    field = {"map": {"id": 9, "name": "Cave"}, "places": [door], "rows": [], "legend": {}}
    a.say = a.note = lambda *x, **k: None
    a.recent = lambda *x: ""
    a.choose = lambda *x, **k: ("A", 1.0)
    a.act = lambda body, **k: {"last_result": {"end": end, "ok": end == "arrived"}, "field": None if battle else field, "script": None, "battle": battle, "party": []}
    a.decide({"field": field, "party": []})
    return a.tried[(9, 1, 2)]["n"]


def test_a_battle_on_the_way_does_not_close_a_door(monkeypatch):
    assert walk(monkeypatch, "app_opened", {"menu": "command"}) == 0
    assert walk(monkeypatch, "blocked", None) == 1


def test_obs_setup_adds_its_own_files_only_once_and_holds_no_key(tmp_path, monkeypatch):
    import pytest

    import tools.obs_setup as mod
    monkeypatch.setattr(mod.sys, "argv", ["x", str(tmp_path)])
    mod.main()
    p = tmp_path / "basic" / "profiles" / "Platinum"
    assert json.loads((p / "service.json").read_text())["settings"]["key"] == ""
    s = json.loads((tmp_path / "basic" / "scenes" / "Platinum.json").read_text())
    assert [x["id"] for x in s["sources"]] == ["browser_source", "scene"] and s["sources"][0]["settings"]["css"] == ""      # OBS would make the page see-through
    with pytest.raises(SystemExit):
        mod.main()


def test_a_session_that_ends_stuck_is_not_played_on(tmp_path, monkeypatch):
    from tools.stream import stuck
    monkeypatch.chdir(tmp_path)
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "b.log").write_text("...\nstopped: stuck at a screen this code does not know\nagent exit 1\n")
    (tmp_path / "logs" / "c.log").write_text("stopped: {'jev': 9}, 1800 s\nagent exit 1\n")
    assert stuck("b") and not stuck("c") and not stuck("none")
    c = Chain("a")
    assert c.ended("b", 1700, saved=not stuck("b")) and c.last == "a"      # also when it got stuck after a long time
