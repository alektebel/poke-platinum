import json
import types

import httpx
import pytest

import brain.llm as mod
from brain.llm import LLM, LLMError


def claude(*replies):
    """A stand-in for subprocess.run that answers like `claude -p --output-format json`."""
    calls, left = [], list(replies)

    def run(cmd, input, env, cwd, **kw):
        calls.append({"cmd": cmd, "input": input, "env": env})
        r = left.pop(0)
        bad = isinstance(r, Exception)
        return types.SimpleNamespace(returncode=int(bad), stderr="", stdout=json.dumps({"is_error": bad, "result": str(r)}))
    run.calls = calls
    return run


def qwen(text):
    return httpx.MockTransport(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": text}}]}))


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)


def positive(d):
    if d["n"] < 1:
        raise ValueError("n must be positive")
    return d["n"]


def test_claude_answers_without_tools_or_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    run = claude('Here: {"n": 2}')
    assert LLM("claude:haiku", False, log=None, run=run).ask("sys", "user", positive) == 2
    c = run.calls[0]
    assert "ANTHROPIC_API_KEY" not in c["env"] and c["input"] == "user"
    assert c["cmd"][c["cmd"].index("--tools") + 1] == "" and c["cmd"][c["cmd"].index("--model") + 1] == "haiku"


def test_a_wrong_answer_is_sent_back_with_the_reason():
    run = claude('{"n": 0}', '{"n": 3}')
    assert LLM("claude:haiku", False, log=None, run=run).ask("s", "u", positive) == 3
    assert "n must be positive" in run.calls[1]["input"]


def test_fallback_when_claude_fails():
    run = claude(RuntimeError("limit reached"), RuntimeError("limit reached"))
    llm = LLM("claude:haiku|unlimited:q", False, transport=qwen('{"n": 5}'), log=None, run=run)
    assert llm.ask("s", "u", positive) == 5
    assert llm.used == {"unlimited:q": 1}


def test_nothing_usable_raises_and_paid_routes_are_refused():
    with pytest.raises(LLMError):
        LLM("claude:haiku", False, log=None, run=claude(RuntimeError("x"), RuntimeError("x"))).ask("s", "u", positive)
    with pytest.raises(LLMError, match="unlimited"):
        LLM("claude:opus|public:some-model", False, log=None)
