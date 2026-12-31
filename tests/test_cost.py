import json
import types

import pytest

from brain.cost import Meter, price
from brain.llm import LLM


def test_price_counts_cached_tokens_apart():
    assert price("codex:gpt-6.1-sol", {"in": 1_000_000, "cached": 400_000, "out": 100_000}) == pytest.approx(0.6 * 2 + 0.4 * 0.1 + 1.0)
    assert price("jev-1.16.0", {"in": 1_000_000, "out": 500}) == pytest.approx(0.042)
    assert price("claude:opus", {"in": 10, "out": 1, "usd": 0.5}) == 0.5            # it says its own cost
    assert price("claude:opus", {"in": 10, "out": 1}) is None and price("who:knows", {"in": 10}) is None and price("jev-1", {}) is None


def test_meter_adds_up_and_admits_what_it_does_not_know():
    m = Meter()
    m.add("big", "claude:opus", {"in": 10, "out": 1, "usd": 0.5}, 2)
    m.add("big", "claude:opus", {"in": 10, "out": 1, "usd": 0.25}, 3, ok=False)
    m.add("light", "who:knows", {"in": 7, "out": 1}, 1)
    assert m.total() == {"usd": 0.75, "unpriced_calls": 1, "calls": 3, "thinking_seconds": 6}
    r = m.table()[0]
    assert (r["calls"], r["failed"], r["in"], r["usd"]) == (2, 1, 20, 0.75)


def reply(stdout, code=0):
    return lambda cmd, **kw: types.SimpleNamespace(returncode=code, stdout=stdout, stderr="")


def ask(model, stdout):
    llm, calls = LLM(model, False, log=None, run=reply(stdout)), []
    llm.on_call = lambda *a: calls.append(a)
    return llm.ask("s", "u", lambda d: d["n"]), calls


def test_codex_answer_and_usage():
    out = "\n".join(json.dumps(x) for x in ({"type": "thread.started"}, {"type": "item.completed", "item": {"type": "agent_message", "text": '{"n": 4}'}},
                                            {"type": "turn.completed", "usage": {"input_tokens": 100, "cached_input_tokens": 60, "output_tokens": 9}}))
    n, calls = ask("codex:gpt-6.1-sol", out)
    assert n == 4 and calls[0][:2] == ("codex:gpt-6.1-sol", {"in": 100, "cached": 60, "out": 9})


def test_vibe_answer():
    out = json.dumps([{"type": "message", "role": "user", "content": [{"type": "text", "text": "no"}]}, {"type": "reasoning", "text": "hm"},
                      {"type": "message", "role": "assistant", "content": [{"type": "text", "text": '{"n": 5}'}]}])
    assert ask("vibe:mistral-large-4-0", out)[0] == 5


def test_failed_calls_are_metered_too():
    left = ["not json", '{"n": 1}']
    llm = LLM("claude:sonnet", False, log=None, run=lambda cmd, **kw: types.SimpleNamespace(
        returncode=0, stderr="", stdout=json.dumps({"result": left.pop(0), "total_cost_usd": 0.1, "usage": {"input_tokens": 5, "output_tokens": 1}})))
    errors = []
    llm.on_call = lambda model, usage, seconds, error: errors.append((usage["usd"], bool(error)))
    assert llm.ask("s", "u", lambda d: d["n"]) == 1 and errors == [(0.1, True), (0.1, False)]
