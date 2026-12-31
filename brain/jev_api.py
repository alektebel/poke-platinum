"""JEV API client — System 1 fast, type-safe decisions.

Wire contract: POST https://api.typesafe.ai/v1/systemone
  body: {"model": "jev-latest", "state": <string|object|array>, "questions": {id: {type, instructions, criteria}}}
  resp: {"model", "answers": {id: {type, noul|choice|score, probabilities?, confidence?}}, "usage"}

(copied from alektebel/jev-mindustry)
Auth: Bearer token from env JEV_API or JEV_TOKEN (override base with JEV_API_BASE, model with JEV_MODEL).
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import httpx

DEFAULT_BASE = "https://api.typesafe.ai"
DEFAULT_MODEL = "jev-1.16.0"      # pinned: the confidence gates were set against it
MAX_QUESTIONS = 5


class JeVError(Exception):
    def __init__(self, message: str, code: Optional[int] = None):
        super().__init__(message)
        self.code = code


@dataclass
class NoulAnswer:
    probability: float  # 0..1 toward "yes"

    @property
    def yes(self) -> bool:
        return self.probability >= 0.5

    @property
    def confidence(self) -> float:
        # extremity: 0.5 -> no conviction, 1.0 -> total conviction either way
        return abs(self.probability - 0.5) * 2.0


@dataclass
class ChoiceAnswer:
    choice: str
    probabilities: dict = field(default_factory=dict)
    confidence: float = 0.0


@dataclass
class ScoreAnswer:
    score: float
    legend: dict = field(default_factory=dict)
    probabilities: dict = field(default_factory=dict)
    confidence: float = 0.0


# ---- question builders ------------------------------------------------------

def noul(instructions, true=None, false=None) -> dict:
    q = {"type": "noul", "instructions": instructions}
    if true is not None or false is not None:
        q["criteria"] = {k: v for k, v in (("true", true), ("false", false)) if v is not None}
    return q


def choice(instructions, criteria: dict) -> dict:
    return {"type": "choice", "instructions": instructions, "criteria": criteria}


def score(instructions, criteria: list) -> dict:
    return {"type": "score", "instructions": instructions, "criteria": criteria}


# ---- policy gate ------------------------------------------------------------

GATE_EXECUTE, GATE_VERIFY, GATE_ESCALATE = "execute", "verify", "escalate"


def gate(answer, high: float = 0.90, low: float = 0.60) -> str:
    """Map a JEV answer to an action policy via its confidence."""
    return gate_conf(answer.confidence, high, low)


def gate_conf(confidence: float, high: float = 0.90, low: float = 0.60) -> str:
    if confidence >= high:
        return GATE_EXECUTE
    if confidence >= low:
        return GATE_VERIFY
    return GATE_ESCALATE


# ---- state handling ---------------------------------------------------------

def state_digest(state) -> str:
    raw = json.dumps(state, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def compact_state(state, max_chars: int = 9000):
    """JEV state must stay small: JSON-dump, truncate if needed."""
    raw = json.dumps(state, sort_keys=True, separators=(",", ":"), default=str)
    if len(raw) <= max_chars:
        return state
    return raw[:max_chars] + "…[truncated]"


# ---- client ------------------------------------------------------------------

class JeVClient:
    def __init__(
        self,
        api_key: Optional[str] = None,
        base: Optional[str] = None,
        model: Optional[str] = None,
        log_path: Optional[str] = "logs/decisions.jsonl",
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.api_key = (api_key or os.environ.get("JEV_API") or os.environ.get("JEV_TOKEN") or "").strip()
        if not self.api_key:
            raise JeVError("JEV_API or JEV_TOKEN env var not set (TypeSafe direct key); use MockJeVClient for offline runs")
        self.base = (base or os.environ.get("JEV_API_BASE") or DEFAULT_BASE).rstrip("/")
        self.model = model or os.environ.get("JEV_MODEL") or DEFAULT_MODEL
        self.log_path = log_path
        self._http = httpx.Client(transport=transport)

    def ask(self, state, questions: dict, timeout: float = 10.0, max_retries: int = 3) -> dict:
        """Evaluate 1..5 typed questions against one shared state. Returns {id: Answer}."""
        if not 1 <= len(questions) <= MAX_QUESTIONS:
            raise JeVError(f"JEV supports 1-{MAX_QUESTIONS} questions per call, got {len(questions)}")
        payload = {"model": self.model, "state": compact_state(state), "questions": questions}
        t0 = time.monotonic()
        err = None
        for attempt in range(max_retries + 1):
            try:
                resp = self._http.post(
                    f"{self.base}/v1/systemone",
                    headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                    json=payload,
                    timeout=timeout,
                )
            except httpx.HTTPError as e:
                err = f"network: {e}"
                time.sleep(0.3 * 2**attempt)
                continue
            if resp.status_code in (429, 529):
                err = f"rate_limited/overloaded ({resp.status_code})"
                time.sleep(0.3 * 2**attempt)
                continue
            if resp.status_code == 401:
                raise JeVError("authentication failed: check JEV_API key", code=401)
            if resp.status_code == 422:
                raise JeVError(f"request failed validation: {resp.text[:300]}", code=422)
            resp.raise_for_status()
            reply = resp.json()
            self.last_usage = reply.get("usage") or {}
            answers = _parse_answers(reply.get("answers", {}))
            self._log(questions, answers, time.monotonic() - t0, state)
            return answers
        raise JeVError(f"JEV unavailable after retries: {err}")

    def _log(self, questions, answers, latency_s, state) -> None:
        if not self.log_path:
            return
        os.makedirs(os.path.dirname(self.log_path) or ".", exist_ok=True)
        entry = {
            "t": time.time(),
            "mode": "jev",
            "model": self.model,
            "latency_ms": round(latency_s * 1000, 1),
            "state_digest": state_digest(state),
            "questions": {k: q.get("type") for k, q in questions.items()},
            "answers": {k: _answer_to_dict(a) for k, a in answers.items()},
        }
        with open(self.log_path, "a") as f:
            f.write(json.dumps(entry, default=str) + "\n")


def _parse_answers(raw: dict) -> dict:
    out = {}
    for key, a in raw.items():
        typ = a.get("type")
        if typ == "noul":
            out[key] = NoulAnswer(probability=float(a["noul"]))
        elif typ == "choice":
            probs = {k: float(v) for k, v in (a.get("probabilities") or {}).items()}
            out[key] = ChoiceAnswer(choice=a["choice"], probabilities=probs, confidence=float(a.get("confidence", probs.get(a["choice"], 0.0))))
        elif typ == "score":
            out[key] = ScoreAnswer(
                score=float(a["score"]),
                legend=a.get("legend") or {},
                probabilities={k: float(v) for k, v in (a.get("probabilities") or {}).items()},
                confidence=float(a.get("confidence", 0.0)),
            )
        else:
            raise JeVError(f"unknown JEV answer type: {typ!r} for question {key!r}")
    return out


def _answer_to_dict(a) -> dict:
    if isinstance(a, NoulAnswer):
        return {"type": "noul", "noul": a.probability, "confidence": a.confidence}
    if isinstance(a, ChoiceAnswer):
        return {"type": "choice", "choice": a.choice, "probabilities": a.probabilities, "confidence": a.confidence}
    if isinstance(a, ScoreAnswer):
        return {"type": "score", "score": a.score, "probabilities": a.probabilities, "confidence": a.confidence}
    return {"type": "unknown"}


# ---- mock (offline dev/tests) --------------------------------------------------

class MockJeVClient:
    """Drop-in JeVClient. `answers` maps a question-id substring to a callable or fixed
    (question_dict -> answer) so tests can script specific verdicts."""

    def __init__(self, answers: Optional[dict] = None, latency: float = 0.0):
        self.answers = answers or {}
        self.latency = latency
        self.calls: list = []
        self.log_path = None

    def ask(self, state, questions: dict, timeout: float = 10.0, max_retries: int = 3) -> dict:
        if self.latency:
            time.sleep(self.latency)
        out = {}
        for key, q in questions.items():
            ans = None
            for match, fn in self.answers.items():
                if match in key:
                    ans = fn(state, q) if callable(fn) else fn
                    break
            if ans is None:
                ans = _mock_default(key, q, state)
            out[key] = ans
        self.calls.append({"state": state, "questions": questions, "answers": out})
        return out


def _mock_default(key: str, q: dict, state) -> object:
    """Heuristic defaults: first criterion wins choices, strong yes for validity noul."""
    typ = q.get("type")
    if typ == "noul":
        return NoulAnswer(0.95)
    if typ == "choice":
        first = next(iter(q.get("criteria", {})), "?")
        return ChoiceAnswer(choice=first, probabilities={first: 0.95}, confidence=0.95)
    if typ == "score":
        levels = q.get("criteria") or []
        return ScoreAnswer(score=0.0, legend={str(i): l for i, l in enumerate(levels)}, probabilities={"0": 1.0}, confidence=0.95)
    raise JeVError(f"mock: unknown question type {typ}")
