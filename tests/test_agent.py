import json

from brain.agent import Agent
from brain.cost import Meter


def agent():
    a = Agent.__new__(Agent)
    a.nuz, a.meter, a.stats = None, Meter(), {"jev": 0}
    a.links = {"House 1F": {"door to Town": "Town"}}
    a.ways = {"House 1F": ["door to Town", "stairs to House 2F"], "Town": ["door to House 1F", "north exit to Route 201"]}
    a.seen = {"House 1F", "Town", "Hello."}
    return a


def test_unused_ways_lists_only_what_was_never_entered():
    assert agent().unused_ways() == {"House 1F": ["stairs to House 2F"], "Town": ["north exit to Route 201"]}


def test_save_and_load(tmp_path, monkeypatch):
    import brain.agent as mod
    monkeypatch.setattr(mod, "cmd", lambda *a, **k: None)
    a = agent()
    a.big, a.local = {"goal": "g", "why": "", "done": {"type": "healed"}}, [{"goal": "l", "done": {"type": "healed"}}]
    a.journal, a.since, a.tried = ["x"], {"talked": [], "heard": []}, {(1, 2, 3): {"n": 1, "said": "", "end": "ok"}}
    f = str(tmp_path / "s.json")
    a.save(f)
    b = agent()
    b.ways, b.big, b.local, b.journal, b.since = {}, None, [], [], {}
    b.load(f)
    assert (b.ways, b.tried, b.seen, b.local, b.replan) == (a.ways, a.tried, a.seen, a.local, None)
    d = json.load(open(f))                    # a file from before `ways` existed still loads
    del d["ways"]
    json.dump(d, open(f, "w"))
    b.load(f)


def learner(monkeypatch, answer):
    import brain.agent as mod
    monkeypatch.setattr(mod, "get", lambda path: json.dumps({"type": "grass", "kind": "physical", "power": 55, "accuracy": 95}))
    a, asked = agent(), {}
    a.say = lambda *x, **k: None
    a.note = lambda *x, **k: asked.setdefault("note", x)
    a.choose = lambda state, question, options, **k: (asked.update(state=state, options=options), (answer, 0.9))[1]
    return a, asked


TEAM = [{"species": "Turtwig", "pid": "aa", "level": 13, "moves": [{"name": n} for n in ("Tackle", "Withdraw", "Absorb", "Razor Leaf")]}]
WANTS = "Turtwig grew to Lv. 17! Turtwig wants to learn the move Curse. But Turtwig can't learn more than four moves. Make it forget another move?"


def test_new_move_offers_the_four_old_ones_and_keeping_them(monkeypatch):
    a, asked = learner(monkeypatch, "forget 1")
    b = {"me": {"pid": "aa", "types": ["grass"]}}
    assert a.new_move(b, TEAM, WANTS) == "forget 1"
    assert list(asked["options"]) == ["no", "forget 0", "forget 1", "forget 2", "forget 3"]
    assert asked["state"]["new_move"].startswith("Curse: grass") and "Withdraw" in asked["note"][1]


def test_new_move_is_not_learned_when_the_name_was_not_read(monkeypatch):
    a, asked = learner(monkeypatch, "forget 1")
    assert a.new_move({"me": {"pid": "aa", "types": ["grass"]}}, TEAM, "Make it forget another move?") == "no" and not asked


def test_the_watchdog_tries_a_then_b_then_ends_the_session():
    a, keys = agent(), []
    a.note, a.press, a.view, a.ended, a.until_t = lambda *x: None, keys.append, lambda: view, None, 9e9
    view = {"last_result": {"end": "your_turn", "said": ["What?"]}, "party": [{"hp": 5, "level": 9}], "field": None, "battle": None, "script": None, "app": {"overlay": 16}}
    for i in range(24):
        a.watchdog({"action": "battle", "do": "none"}, view)
    assert keys == ["A", "B", "A", "B"] and not a.ended
    a.watchdog({"action": "battle", "do": "none"}, view)
    assert a.ended and a.until_t == 0


def test_the_watchdog_is_quiet_while_anything_changes():
    a, keys = agent(), []
    a.note, a.press, a.ended, a.until_t = lambda *x: None, keys.append, None, 9e9
    for i in range(60):
        a.watchdog({"action": "battle", "do": "move", "slot": 0}, {"last_result": {"end": "your_turn"}, "party": [], "battle": {"text": "?", "foe": {"hp": 60 - i // 4}}})
    assert not keys and not a.ended


def test_a_stuck_session_really_ends(monkeypatch):
    """Through the main loop, on a screen where the same thing happens for ever."""
    import brain.agent as mod
    a, said, turns = agent(), [], []
    stuck = {"last_result": {"end": "app_opened", "said": []}, "party": [], "field": None, "battle": None, "script": None, "app": {"overlay": 16}, "pokedex": None}
    monkeypatch.setattr(mod, "cmd", lambda *x, **k: {})
    a.say, a.note, a.press, a.view, a.enough = said.append, lambda *x: None, lambda *x: None, lambda: stuck, lambda: None
    a.ended, a.keep, a.big, a.stats = None, None, None, {}
    a.screen = lambda v: turns.append(1) or a.watchdog({"action": "battle", "do": "none"}, v) or True
    a.run(steps=500, seconds=60)
    assert len(turns) == 25 and any("stuck at a screen" in x for x in said)
