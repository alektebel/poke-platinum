import json

from brain.agent import Agent


def agent():
    a = Agent.__new__(Agent)
    a.nuz = None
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
