"""Juan, an open model that answers with one token, in the place of Jev: same questions, same kind of answer.

It runs on this computer with llama.cpp (tools/juan.sh, or tools/juan.sh 14b for the bigger one). Juan can choose between ten options at most, so longer lists go in groups that
share their first option as a yardstick, which is what its author does too. Models: https://huggingface.co/sergiogmn/juan-mini-4b and juan-14b
"""
import json
import math
import os
import random

import httpx

from brain.jev_api import ChoiceAnswer, JeVClient, JeVError

LETTERS = "ABCDEFGHIJ"
SYSTEM = "You are a decision engine. Reply with exactly one token from the allowed options."
HEAT = {"juan-mini-4b": 1.6408, "juan-14b": 1.7386}      # the temperatures its author fitted for choices: they make the percentages honest, never change the pick


def as_text(state):
    if not isinstance(state, dict):
        return str(state)
    out = []
    for k, v in state.items():
        v = "\n" + "\n".join(v) if k == "map" else v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
        out.append(f"{k}: {v}")
    return "\n".join(out)


def certainty(p, n):
    """Jev's measure: 0 when all options are equal, 1 when it is sure."""
    return max(0.0, (n * p - 1) / (n - 1)) if n > 1 else 1.0


def answer(score, heat=HEAT["juan-mini-4b"]):
    """{option: log probability} -> ChoiceAnswer"""
    top = max(score.values())
    w = {k: math.exp((v - top) / heat) for k, v in score.items()}
    p = {k: v / sum(w.values()) for k, v in w.items()}
    pick = max(score, key=score.get)
    return ChoiceAnswer(choice=pick, probabilities=p, confidence=certainty(p[pick], len(p)))


class JuanClient:
    def __init__(self, base=None, model="juan-mini-4b", transport=None):
        self.base, self.model, self.last_usage = (base or os.environ.get("JUAN_URL") or "http://127.0.0.1:8095").rstrip("/"), model, {}
        self._http = httpx.Client(transport=transport)
        if not transport:
            self.check()

    def check(self):
        """The server must be running the Juan that was asked for, or a benchmark would name the wrong one."""
        try:
            on = self._http.get(f"{self.base}/lora-adapters", timeout=10).text
        except httpx.HTTPError as e:
            raise JeVError(f"Juan does not answer at {self.base} (start it with tools/juan.sh): {e}")
        if self.model not in on:
            raise JeVError(f"the server at {self.base} is not running {self.model}: start it with tools/juan.sh{' 14b' if '14b' in self.model else ''}")

    def letters(self, prompt, n):
        """Log probability of each of the first n letters as the next token."""
        text = f"<|im_start|>system\n{SYSTEM}<|im_end|>\n<|im_start|>user\n{prompt}<|im_end|>\n<|im_start|>assistant\n"
        try:
            r = self._http.post(f"{self.base}/completion", json={"prompt": text, "n_predict": 1, "temperature": 0, "n_probs": 60, "cache_prompt": True}, timeout=120)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise JeVError(f"Juan does not answer at {self.base} (start it with tools/juan.sh): {e}")
        d, found = r.json(), {}
        self.last_usage["input_tokens"] += d.get("tokens_evaluated") or 0
        self.last_usage["output_tokens"] += 1
        for x in d["completion_probabilities"][0]["top_logprobs"]:
            found.setdefault(x["token"].strip(), x["logprob"])
        low = min(found.values()) - 1
        return [found.get(c, low) for c in LETTERS[:n]]

    def ask(self, state, questions, **_):
        self.last_usage, out = {"input_tokens": 0, "output_tokens": 0}, {}
        for name, q in questions.items():
            if q["type"] != "choice":
                raise JeVError("Juan is only asked to choose here")
            keys, score = list(q["criteria"]), {}
            first, rest = keys[0], keys[1:]
            for i in range(0, len(rest), 9):
                group = [first] + rest[i:i + 9]
                got = self.letters(f"Context: {as_text(state)}\n\nQuestion: {q['instructions']}\nOptions:\n" + "\n".join(f"{c}) {q['criteria'][k]}" for c, k in zip(LETTERS, group)), len(group))
                score.update({k: v - got[0] for k, v in zip(group, got)})
            out[name] = answer(score or {first: 0.0}, HEAT[self.model])
        return out


class RandomClient:
    """Picks anything. What this one reaches is luck and the planners' work, not the player's."""
    model, last_usage = "random", {"input_tokens": 0, "output_tokens": 0}

    def ask(self, state, questions, **_):
        return {n: ChoiceAnswer(choice=random.choice(list(q["criteria"])), probabilities={k: 1 / len(q["criteria"]) for k in q["criteria"]}, confidence=1.0) for n, q in questions.items()}


def fast_player():
    name = os.environ.get("FAST_MODEL") or "jev"
    try:
        return {"jev": JeVClient, "juan": JuanClient, "juan-14b": lambda: JuanClient(model="juan-14b"), "random": RandomClient}[name]()
    except KeyError:
        raise JeVError(f"FAST_MODEL is jev, juan, juan-14b or random, not {name!r}")
