import json

from brain.agent import Agent


def agent():
    a = Agent.__new__(Agent)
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
