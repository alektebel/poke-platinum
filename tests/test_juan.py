import httpx
import pytest

from brain.juan import JuanClient, answer, fast_player
from brain.jev_api import JeVError, choice
from tools.timesteps import walk


def server(best, asked):
    """A llama.cpp server that likes the option whose text is `best`."""
    def reply(request):
        import json
        p = json.loads(request.content)["prompt"]
        options = dict(x.split(") ", 1) for x in p.split("Options:\n")[1].split("<|im_end|>")[0].split("\n"))
        asked.append(options)
        return httpx.Response(200, json={"tokens_evaluated": 9, "completion_probabilities": [{"top_logprobs": [{"token": c, "logprob": -0.1 if t == best else -5.0} for c, t in options.items()]}]})
    return httpx.MockTransport(reply)


def test_a_long_list_is_asked_in_groups_of_ten_that_share_the_first():
    asked = []
    a = JuanClient(transport=server("place 23", asked)).ask({"map": ["#.#"], "goal": "g"}, {"pick": choice("Where?", {f"k{i}": f"place {i}" for i in range(30)})})["pick"]
    assert a.choice == "k23" and len(a.probabilities) == 30 and abs(sum(a.probabilities.values()) - 1) < 1e-9
    assert [len(x) for x in asked] == [10, 10, 10, 3] and all(x["A"] == "place 0" for x in asked)


def test_certainty_is_measured_like_jevs():
    assert answer({"a": 0.0, "b": 0.0}).confidence == 0 and answer({"a": 0.0}).confidence == 1 and answer({"a": 0.0, "b": -99.0}).confidence > .99


def test_a_server_that_is_off_is_said_and_unknown_players_are_refused(monkeypatch):
    def off(request):
        raise httpx.ConnectError("refused")
    with pytest.raises(JeVError, match="juan.sh"):
        JuanClient(transport=httpx.MockTransport(off)).ask({}, {"pick": choice("?", {"a": "x", "b": "y"})})
    monkeypatch.setenv("FAST_MODEL", "pedro")
    with pytest.raises(JeVError):
        fast_player()


def test_timesteps_count_only_actions_and_choices():
    ev = [{"kind": "choice"}, {"kind": "action", "result": {"frames": 600}}, {"kind": "event", "event": "moved", "text": "A -> B"}, {"kind": "call"},
          {"kind": "choice"}, {"kind": "action", "result": {"frames": 60}}, {"kind": "event", "event": "moved", "text": "A -> B"}, {"kind": "event", "event": "caught", "text": "Shinx"}]
    assert walk(ev) == ([("in B", 1, 600), ("caught Shinx", 2, 660)], 2, 660)


def test_the_wrong_juan_is_not_benchmarked_under_the_other_name(monkeypatch):
    c = JuanClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[{"path": "juan-mini-4b-lora-f16.gguf"}])), model="juan-14b")
    with pytest.raises(JeVError, match="14b"):
        c.check()
    c.model = "juan-mini-4b"
    c.check()
