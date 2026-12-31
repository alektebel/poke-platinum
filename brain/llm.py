"""System 2 models: a big one that sets the goal and a light one that splits it.

A model name says who answers:
- `claude:opus`, `claude:sonnet`...  Claude Code without a screen (`claude -p`), on the plan it is logged in with
- `codex:gpt-6.1-sol`...             Codex without a screen (`codex exec`), read-only, on its ChatGPT login
- `vibe:mistral-large-4-0`...        Mistral Vibe without a screen, on its login
- `unlimited:...`                    QDivZero, OpenAI-compatible; only its flat-rate routes are allowed

`a|b` asks b when a fails. Requests go one at a time. None of them gets tools: the game's text goes in, JSON comes out.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time

import httpx

BASE = os.environ.get("LLM_BASE_URL", "https://api.qdiv0.com/v1")
BIG = os.environ.get("BIG_MODEL", "claude:opus|unlimited:qwen/qwen4-35b")
LIGHT = os.environ.get("LIGHT_MODEL", "claude:sonnet|unlimited:qwen/qwen-3.8-27b")
BATTLE = os.environ.get("BATTLE_MODEL", BIG)          # writes the battle plans of a Nuzlocke
# an API key in the environment would be billed apart from the plan
PAID_KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY", "MISTRAL_API_KEY")


class LLMError(Exception):
    pass


def read_json(raw):
    raw = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.S)
    a, b = raw.find("{"), raw.rfind("}")
    if a < 0 or b < a:
        raise LLMError(f"no JSON in reply: {raw[:120]!r}")
    try:
        return json.loads(raw[a:b + 1])
    except ValueError as e:
        raise LLMError(f"bad JSON: {e}") from e


# -- one answer: (text, {"in": tokens, "cached": of those, "out": tokens, "usd": only if the program says it}) ------
def http_reply(model, think, messages, client):
    body = {"model": model, "messages": messages, "max_tokens": 6000, "response_format": {"type": "json_object"}}
    if not think:
        body["reasoning_effort"] = "none"
    key = (os.environ.get("LLM_API_KEY") or os.environ.get("QDIV_key") or "").strip()
    r = client.post(f"{BASE}/chat/completions", json=body, headers={"Authorization": f"Bearer {key}"})
    if r.status_code != 200:
        raise LLMError(f"HTTP {r.status_code}: {r.text[:200]}")
    d = r.json()
    u = d.get("usage") or {}
    return d["choices"][0]["message"].get("content") or "", {
        "in": u.get("prompt_tokens"), "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0, "out": u.get("completion_tokens")}


def as_text(messages):
    text = messages[1]["content"]
    for m in messages[2:]:
        text += f"\n\n[{'YOUR LAST REPLY' if m['role'] == 'assistant' else 'PROBLEM'}]\n{m['content']}"
    return text


def program(name):
    return shutil.which(name) or os.path.expanduser(f"~/.local/bin/{name}")


def call(run, cmd, text, cwd):
    env = {k: v for k, v in os.environ.items() if k not in PAID_KEYS}
    try:
        return run(cmd, input=text, capture_output=True, text=True, timeout=150, cwd=cwd, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise LLMError(f"{os.path.basename(cmd[0])}: {type(e).__name__}") from e


def claude_reply(model, messages, run=subprocess.run):
    """No tools, no settings, skills or memory, nothing saved."""
    with tempfile.TemporaryDirectory() as empty:
        r = call(run, [program("claude"), "-p", "--model", model, "--system-prompt", messages[0]["content"], "--tools", "", "--safe-mode",
                       "--strict-mcp-config", "--no-session-persistence", "--output-format", "json"], as_text(messages), empty)
    try:
        d = json.loads(r.stdout)
    except ValueError:
        raise LLMError(f"claude -p exit {r.returncode}: {(r.stderr or r.stdout)[:200]}") from None
    if d.get("is_error") or r.returncode:
        raise LLMError(f"claude -p: {str(d.get('result'))[:200]}")
    u = d.get("usage") or {}
    cached = u.get("cache_read_input_tokens") or 0
    return d.get("result") or "", {"in": (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0) + cached,
                                   "cached": cached, "out": u.get("output_tokens"), "usd": d.get("total_cost_usd")}


NO_TOOLS = "\n\nAnswer straight away. Do not run commands or use tools: everything you need is in the message."


def codex_reply(model, messages, run=subprocess.run):
    """Read-only sandbox in an empty folder, nothing saved."""
    with tempfile.TemporaryDirectory() as empty:
        r = call(run, [program("codex"), "exec", "--json", "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral", "-m", model, "-"],
                 messages[0]["content"] + NO_TOOLS + "\n\n" + as_text(messages), empty)
    text, usage, error = "", {}, ""
    for line in r.stdout.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") == "item.completed" and e["item"].get("type") == "agent_message":
            text = e["item"].get("text") or text
        elif e.get("type") == "turn.completed":
            usage = e.get("usage") or {}
        elif e.get("type") in ("error", "turn.failed"):
            error = str(e.get("message") or e.get("error"))
    if r.returncode or not text:
        raise LLMError(f"codex exit {r.returncode}: {(error or r.stderr)[-200:]}")
    return text, {"in": usage.get("input_tokens"), "cached": usage.get("cached_input_tokens") or 0, "out": usage.get("output_tokens")}


def vibe_reply(model, messages, run=subprocess.run):
    """Headless Vibe refuses every tool call by itself; the extra turns let it answer after such a refusal."""
    with tempfile.TemporaryDirectory() as empty:
        for name, text in (("system.txt", messages[0]["content"] + NO_TOOLS), ("prompt.txt", as_text(messages))):
            with open(os.path.join(empty, name), "w") as f:
                f.write(text)
        os.mkdir(os.path.join(empty, "work"))
        r = call(run, [program("vibe"), "-p", "--prompt-file", "../prompt.txt", "--system-prompt-file", "../system.txt", "--model", model,
                       "--enabled-tools", "none", "--max-turns", "3", "--output", "json", "--output-dir", "../out"], "", os.path.join(empty, "work"))
        try:
            usage = json.load(open(os.path.join(empty, "out", "export.json"))).get("usage") or {}
        except (OSError, ValueError):
            usage = {}
    try:
        said = [m for m in json.loads(r.stdout) if m.get("type") == "message" and m.get("role") == "assistant"]
        content = said[-1]["content"]
        text = content if isinstance(content, str) else "".join(c.get("text") or "" for c in content if c.get("type") == "text")
    except (ValueError, LookupError, TypeError, AttributeError):
        raise LLMError(f"vibe exit {r.returncode}: {(r.stderr or r.stdout)[-200:]}") from None
    return text, {"in": usage.get("input_tokens"), "cached": usage.get("cached_input_tokens") or 0, "out": usage.get("output_tokens")}


PROGRAMS = {"claude": claude_reply, "codex": codex_reply, "vibe": vibe_reply}


class LLM:
    def __init__(self, model, think, transport=None, log="logs/llm.jsonl", run=subprocess.run):
        self.models = model.split("|")
        for m in self.models:
            if m.split(":")[0] not in PROGRAMS and "qdiv0.com" in BASE and not m.startswith("unlimited:"):
                raise LLMError(f"{m}: only unlimited: routes are allowed on QDivZero")
        self.think, self.log, self.run = think, log, run
        self.http = httpx.Client(transport=transport, timeout=180)
        self.used = {}                # model -> answers given
        self.last = {}                # the last usable answer: model, seconds, raw
        self.on_call = None           # told about every call, failed ones too: (model, usage, seconds, error)

    def ask(self, system, user, check, tries=3):
        """JSON answer that passes `check` (which returns the cleaned value or raises ValueError)."""
        errors = []
        for m in self.models:
            try:
                return self._ask(m, system, user, check, tries)
            except LLMError as e:
                errors.append(str(e))
        raise LLMError("; ".join(errors))

    def _ask(self, model, system, user, check, tries):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        kind, _, name = model.partition(":")
        err = None
        for i in range(tries):
            t0 = time.monotonic()
            raw, usage = "", {}
            try:
                raw, usage = PROGRAMS[kind](name, messages, self.run) if kind in PROGRAMS else http_reply(model, self.think, messages, self.http)
                out = check(read_json(raw))
                self._log(model, user, raw, time.monotonic() - t0, None, usage)
                self.used[model] = self.used.get(model, 0) + 1
                self.last = {"model": model, "seconds": round(time.monotonic() - t0, 2), "raw": raw}
                return out
            except (LLMError, ValueError, KeyError, TypeError, AttributeError, httpx.HTTPError) as e:
                err = f"{type(e).__name__}: {e}"
                self._log(model, user, raw, time.monotonic() - t0, err, usage)
                if raw:
                    messages = messages[:2] + [{"role": "assistant", "content": raw},
                                               {"role": "user", "content": f"That was not usable: {e}. Send the corrected JSON only."}]
                elif i + 1 < tries:
                    if kind in PROGRAMS and i:
                        break                 # not logged in, out of quota...: the next model answers
                    time.sleep(1.5 * 2 ** i)
        raise LLMError(f"{model} gave no usable answer: {err}")

    def _log(self, model, user, raw, seconds, err, usage):
        if self.on_call:
            self.on_call(model, usage, seconds, err)
        if self.log:
            os.makedirs(os.path.dirname(self.log) or ".", exist_ok=True)
            with open(self.log, "a") as f:
                f.write(json.dumps({"t": time.time(), "model": model, "s": round(seconds, 2), "user": user, "raw": raw, "error": err,
                                    "usage": usage}, ensure_ascii=False) + "\n")
