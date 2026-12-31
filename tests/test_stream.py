import json

from brain.agent import Agent
from tools.stream import RUN, STALE, Chain, anything_new, begin, forget_goals, more, next_name, read, why, write


def test_names_go_on_from_the_last_number():
    assert next_name("plat6", lambda n: n in ("plat7", "plat8")) == "plat9" and next_name("mart", lambda n: False) == "mart1"


def test_it_goes_back_one_save_when_the_game_is_stuck_twice():
    c = Chain(["a"])
    assert c.ended("b", "fine") == "go" and c.last == "b"
    assert c.ended("c", "stuck") == "plan" and c.last == "b"
    assert c.ended("d", "stuck") == "plan" and c.last == "a"
    assert c.ended("e", "fine") == "go" and c.last == "e" and not c.bad


def test_it_never_goes_back_more_than_three_saves_and_then_stops():
    c, said = Chain("abcdefgh"), []
    while "stop" not in said:
        said.append(c.ended("x", "stuck"))
    assert c.last == "e" and len(said) == 10
    c, said = Chain("a"), []
    while "stop" not in said:
        said.append(c.ended("x", "fault"))
    assert c.last == "a" and "plan" not in said


def test_a_silent_model_costs_nothing_however_long_it_takes():
    c = Chain("abc")
    assert {c.ended(f"w{i}", "models") for i in range(50)} == {"wait"} and c.last == "w49" and c.silent == 50 and not c.bad
    assert c.ended("d", "fine") == "go" and not c.silent


def test_it_plans_again_and_then_stops_when_nothing_new_happens():
    c = Chain("a")
    said = [c.ended(str(i), "fine", news=False) for i in range(STALE)]
    assert said[2] == said[5] == "plan" and said[-1] == "stop" and said.count("stop") == 1
    c = Chain("a", idle=STALE - 1)
    assert c.ended("b", "fine", news=True) == "go" and c.idle == 0


def test_why_a_session_ended():
    log = "stopped: {'jev': 9}, 1800 s\nagent exit 1\n"
    assert why(0, 9, True, log) == "reached" and why(1, 1800, True, log) == "fine"
    assert why(1, 1700, True, "stopped: stuck at a screen this code does not know") == "stuck" == why(1, 1700, True, "stopped at a screen I cannot handle yet: overlay 3")
    assert why(2, 5, True, "stopped: claude:opus gave no usable answer") == "models"
    assert why(1, 1700, True, "Traceback (most recent call last)") == why(1, 1700, False, log) == why(1, 20, True, log) == "fault"


def test_a_run_goes_on_after_a_crash_with_everything_counted(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "logs" / "rec" / "b").mkdir(parents=True)
    (tmp_path / "rom" / "states").mkdir(parents=True)
    (tmp_path / "rom" / "states" / "a.ds0").write_text("")
    write("logs/a.json", {"run": {"timesteps": 100}, "ways": {"Town": []}, "local": [1], "big": {"goal": "g"}})
    begin("a")
    run = read(RUN)
    assert Chain(**run).last == "a" and run["total"] == {"timesteps": 100}
    write("logs/b.json", {"run": {"timesteps": 900}, "ways": {"Town": [], "Route 1": []}})
    assert more(run["total"], read("logs/b.json")["run"])["timesteps"] == 900 and more(None, None) is None and read("logs/none.json") == {}
    assert Chain(**{**Chain("ab", idle=4).dump(), "total": None, "playing": "c"}).idle == 4
    assert anything_new("b", "a") and not anything_new("a", "a")
    (tmp_path / "logs" / "rec" / "b" / "events.jsonl").write_text('{"kind": "event", "event": "badge"}\n')
    assert anything_new("b", "b")
    forget_goals("a")
    assert read("logs/a.json")["big"] is None and read("logs/a.json")["ways"] == {"Town": []}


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
