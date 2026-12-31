#!/usr/bin/env python3
"""Watch a game live in the browser: the real screen, the text that is read, the goals and every decision.

    python -m tools.live            then open http://127.0.0.1:7795

It follows the newest session in logs/rec/ and the game on PLATINUM_PORT (7790). It only reads, so it can start and stop at any time.
"""
import glob
import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock

from tools.play import get

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bridge", "web")
MIME = {".html": "text/html; charset=utf-8", ".woff2": "font/woff2"}
NAMES = {"opus": "Claude Opus", "sonnet": "Claude Sonnet", "gpt-6.1-sol": "GPT-6.1 Sol", "gpt-6-luna": "GPT-6 Luna", "mistral-large-4-0": "Mistral Large",
         "juan-14b": "Juan 14B", "juan-mini-4b": "Juan 4B", "random": "Chance", "qwen4-35b": "Qwen 4 35B", "qwen-3.8-27b": "Qwen 3.8 27B"}
STATS = ("Max. HP", "Attack", "Defense", "Speed", "Sp. Atk", "Sp. Def")
QUIET = ("pokedex", "local goal done", "big goal done")          # shown elsewhere on the page


def whole(text):
    """A goal that was cut at its size limit, without the broken last sentence."""
    text = (text or "").strip()
    end = max(text.rfind(x) for x in ".!?")
    return text if not text or text[-1] in ".!?)”\"" or end < 40 else text[:end + 1]


def model_name(m):
    """claude:opus|unlimited:qwen/x -> Claude Opus"""
    m = re.split(r"[:/]", (m or "?").split("|")[0])[-1]
    return "Jev" if m.startswith("jev") else NAMES.get(m, m)


class Session:
    """Folds events.jsonl, as it grows, into what the page shows."""

    def __init__(self, folder):
        self.folder, self.pos, self.rest = folder, 0, ""
        self.s = {"name": os.path.basename(folder), "mission": None, "big": None, "goals": [], "why": None, "plan": None, "place": None, "choice": None,
                  "log": [], "usd": 0.0, "choices": 0, "plans": 0, "started": None, "asking": None, "ended": False, "models": {}, "timesteps": 0}

    def read(self):
        with open(os.path.join(self.folder, "events.jsonl")) as f:
            f.seek(self.pos)
            text = self.rest + f.read()
            self.pos = f.tell()
        *lines, self.rest = text.split("\n")                       # the last line may be half written
        for x in lines:
            if x.strip():
                self.add(json.loads(x))
        return self.s

    def log(self, e, kind, text):
        if not re.search(r"[^\W\d_]{2}", text) or " ".join(text.split()) in STATS:         # the level-up screen, piece by piece
            return
        self.s["log"] = (self.s["log"] + [{"n": e["n"], "kind": kind, "text": " ".join(text.split())[:260]}])[-40:]

    def add(self, e):
        s, k = self.s, e["kind"]
        s["usd"] += e.get("usd") or 0
        if k in ("big_goal", "local_goals", "battle_plan", "shopping", "choice", "end"):
            s["asking"] = None
        if k == "start":
            s.update(mission=e["mission"], started=e["t"], models={"big": model_name(e["big"]), "light": model_name(e["light"]), "battle": model_name(e.get("battle")), "fast": model_name(e.get("fast") or "jev")},
                     goals=[{"text": g["goal"], "done": False} for g in e.get("goals") or []])
            run = e.get("run") or {}                                # what the sessions before this one used
            s.update(timesteps=run.get("timesteps", 0), choices=run.get("choices", 0), usd=run.get("usd", 0.0))
            s["big"] = whole(e["goal"]["goal"] if isinstance(e.get("goal"), dict) else e.get("goal"))
        elif k == "asking":
            s["asking"] = e["role"]
        elif k == "call":
            s["plans"] += 1
        elif k == "big_goal":
            s["big"], s["models"]["big"] = whole(e["goal"]["goal"]), model_name(e.get("model"))
        elif k == "local_goals":
            s["goals"], s["why"] = [{"text": g["goal"], "done": False} for g in e["goals"]], e.get("why")
            s["models"]["light"] = model_name(e.get("model"))
        elif k == "action":
            s["timesteps"] = e.get("total") or s["timesteps"] + ((e.get("result") or {}).get("frames") or 0)
        elif k == "battle_plan":
            s["plan"] = e["plan"]
        elif k == "choice":
            s["choices"] += 1
            p = e.get("probabilities") or {}
            opts = sorted(e["options"].items(), key=lambda o: -p.get(o[0], o[0] == e["pick"]))
            s["choice"] = {"n": e["n"], "about": e["about"], "pick": e["pick"], "confidence": e["confidence"], "seconds": e["seconds"], "count": len(opts),
                           "options": [{"key": key, "text": text, "p": p.get(key)} for key, text in opts[:6]]}
        elif k == "battle_text":
            self.log(e, "battle", e["text"])
        elif k == "event":
            name = e["event"]
            if name == "local goal done":
                for g in s["goals"]:
                    if not g["done"]:
                        g["done"] = True
                        break
            if name == "moved":
                s["place"] = e["text"].split(" -> ")[-1]
            if name == "battle ended":
                s["plan"] = None
            if name not in QUIET:
                self.log(e, "said" if name.startswith("heard") else name, e["text"])
        elif k == "end":
            s["ended"] = True


class Live:
    def __init__(self, root="logs/rec"):
        self.root, self.session, self.lock, self.good = root, None, Lock(), None

    def state(self):
        with self.lock:
            files = glob.glob(os.path.join(self.root, "*", "events.jsonl"))
            if files:
                folder = os.path.dirname(max(files, key=os.path.getmtime))
                if not self.session or self.session.folder != folder:
                    self.session = Session(folder)
                session = self.session.read()
            else:
                session = None
        try:
            for _ in range(5):
                view = json.loads(get("/view", timeout=5))
                if not str(view.get("note", "")).startswith("unreadable"):
                    self.good = view
                    break
                time.sleep(.02)
            else:
                view = self.good or view                     # rather a moment old than half written
        except Exception:
            view = None
        return {"view": view, "session": session}


def handler(live):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, kind, data):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?")[0]
            try:
                if path == "/data":
                    return self.send(200, "application/json", json.dumps(live.state()).encode())
                if path == "/screen":
                    return self.send(200, "image/png", get("/screen?part=both", timeout=5))
                f = os.path.normpath(os.path.join(WEB, "live.html" if path == "/" else path.lstrip("/")))
                if f.startswith(WEB + os.sep) and os.path.isfile(f):
                    return self.send(200, MIME.get(os.path.splitext(f)[1], "application/octet-stream"), open(f, "rb").read())
                self.send(404, "text/plain", b"not here")
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:
                self.send(503, "text/plain", str(e).encode())
    return H


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 7795
    print(f"watch at http://127.0.0.1:{port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), handler(Live())).serve_forever()
