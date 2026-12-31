import json

from tools.live import Session, model_name


def test_model_names():
    assert [model_name(m) for m in ("claude:opus|unlimited:qwen/x", "codex:gpt-6.1-sol", "unlimited:qwen/new-model", None)] == ["Claude Opus", "GPT-6.1 Sol", "new-model", "?"]


def test_a_session_is_followed_while_it_is_written(tmp_path):
    f = open(tmp_path / "events.jsonl", "w")

    def write(*events, cut=0):
        text = "".join(json.dumps(e) + "\n" for e in events)
        f.write(text[:len(text) - cut])
        f.flush()
        return text[len(text) - cut:]
    s = Session(str(tmp_path))
    write({"n": 1, "t": 5, "kind": "start", "mission": "m", "big": "claude:opus", "light": "claude:sonnet", "goal": None, "goals": []}, {"n": 2, "kind": "asking", "role": "light"})
    assert s.read()["asking"] == "light"
    write({"n": 3, "kind": "local_goals", "why": "start", "model": "claude:sonnet", "goals": [{"goal": "a"}, {"goal": "b"}]}, {"n": 4, "kind": "event", "event": "local goal done", "text": "a"})
    got = s.read()
    assert got["asking"] is None and [g["done"] for g in got["goals"]] == [True, False]
    rest = write({"n": 5, "kind": "choice", "about": "place", "pick": "B", "confidence": .9, "seconds": .2, "usd": .01, "options": {"A": "x", "B": "y"}, "probabilities": {"A": .1, "B": .9}}, cut=9)
    assert s.read()["choice"] is None                    # half a line waits for its end
    f.write(rest)
    f.flush()
    c = s.read()["choice"]
    assert [o["key"] for o in c["options"]] == ["B", "A"] and s.s["usd"] == .01
    write({"n": 6, "kind": "event", "event": "moved", "text": "Town -> Route 1"})
    assert s.read()["place"] == "Route 1" and s.s["log"][-1]["kind"] == "moved"


def test_a_goal_cut_at_its_limit_ends_with_a_whole_sentence():
    from tools.live import whole
    assert whole("Get the team ready in Oreburgh City and find the Gym. Then talk to Barry and") == "Get the team ready in Oreburgh City and find the Gym."
    assert whole("Reach Oreburgh City") == "Reach Oreburgh City" and whole(None) == ""
