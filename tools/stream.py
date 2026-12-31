#!/usr/bin/env python3
"""Keep the game going, alone or for a live stream: session after session, each from the last save, at the console's own speed.

    python -m tools.stream plat6            a new run from rom/states/plat6.ds0 until Ctrl+C (which saves)
    python -m tools.stream                  goes on with the last run, also after a crash
    tools/alone.sh start plat6              the same without a terminal, for a run of days

Show http://127.0.0.1:7795/?stream in OBS. Between two sessions that page says "Back in a moment". When a session ends early:
- a model does not answer (no quota, no network): it waits, for as long as it takes, and loses nothing
- the game is stuck: once more with a new plan, then from one save before, three saves back at most
- the emulator broke: again from the same save
When it reached each place, badge, Pokemon and key item for the first time: python -m brain.landmarks plat
It ends when the game is completed, when nothing helps, or after five hours without a new place, badge, Pokemon or hidden move.
The timesteps of every session add up, also of those that were thrown away.
Env: PACE_FPS (60), SESSION_SECONDS (1800), UNTIL (champion), and those of tools/session.sh. FAST_MODEL=juan-14b starts Juan too.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request

RUN = "logs/stream.json"      # the run that goes on: its saves, its total and how it is doing
SHORT = 150                   # a session that ended this soon (seconds) did not work
ROOM = 5e9                    # stop rather than fill the disk
STALE = 10                    # sessions without anything new before it stops
WAITS = (60, 120, 300, 600, 900)
STUCK = re.compile("stuck at a screen|stopped at a screen")


def next_name(name, taken):
    """plat6 -> plat7, the first one that is free."""
    base, n = re.fullmatch(r"(.*?)(\d*)", name).groups()
    n = int(n or 0) + 1
    while taken(f"{base}{n}"):
        n += 1
    return f"{base}{n}"


def read(path):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return {}


def write(path, d):
    with open(path + ".new", "w") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(path + ".new", path)


class Chain:
    """Which save to go on from, and what to do after each session."""

    def __init__(self, saves, bad=0, back=0, silent=0, idle=0, **_):
        self.saves, self.bad, self.back, self.silent, self.idle = list(saves), bad, back, silent, idle
        self.since = 0                                # failures since it last went back

    def ended(self, name, how, news=True):
        """how: see why(). Returns "go", "plan" (go on with new goals), "wait" or "stop"."""
        if how == "models":                           # nobody's fault: the game itself was fine up to there
            self.saves.append(name)
            self.silent += 1
            return "wait"
        self.silent = 0
        if how == "fine":
            self.saves.append(name)
            self.bad = self.back = self.since = 0
            self.idle = 0 if news else self.idle + 1
            return "stop" if self.idle >= STALE else "plan" if self.idle and self.idle % 3 == 0 else "go"
        self.bad, self.since = self.bad + 1, self.since + 1
        if self.bad >= 10:
            return "stop"
        if self.since >= (2 if how == "stuck" else 4) and len(self.saves) > 1 and self.back < 3:
            self.saves.pop()                          # that save may be the problem
            self.back, self.since = self.back + 1, 0
        return "plan" if how == "stuck" else "again"

    @property
    def last(self):
        return self.saves[-1]

    def dump(self):
        return {"saves": self.saves[-30:], "bad": self.bad, "back": self.back, "silent": self.silent, "idle": self.idle}


def why(code, seconds, saved, log):
    """How a session ended: "reached", "fine" (its time was up), "models" (no answer), "stuck" (in the game) or "fault" (a program broke)."""
    if code == 0:
        return "reached"
    if STUCK.search(log):
        return "stuck"
    if code == 2 and saved:
        return "models"
    return "fault" if not saved or seconds < SHORT or "Traceback" in log else "fine"


def tail(name):
    try:
        return open(f"logs/{name}.log").read()[-4000:]
    except OSError:
        return ""


def anything_new(name, before):
    """Something that was never done before: a place, a badge, a Pokemon or a hidden move."""
    if set(read(f"logs/{name}.json").get("ways") or {}) - set(read(f"logs/{before}.json").get("ways") or {}):
        return True
    try:
        return any('"event": "%s"' % k in x for x in open(f"logs/rec/{name}/events.jsonl") for k in ("badge", "caught", "taught"))
    except OSError:
        return False


def forget_goals(name):
    """The next session keeps its memory but plans all its goals again."""
    d = read(f"logs/{name}.json")
    if d:
        write(f"logs/{name}.json", {**d, "local": [], "big": None})


def juan_ready(env, say=print):
    """With FAST_MODEL=juan or juan-14b: his server is on, and has answered once, because the first answer takes a minute."""
    from brain.juan import JeVError, JuanClient
    name = env.get("FAST_MODEL") or "jev"
    if not name.startswith("juan"):
        return True
    model = "juan-14b" if "14b" in name else "juan-mini-4b"
    for again in (True, False):
        try:
            JuanClient(model=model).ask("ready?", {"q": {"type": "choice", "instructions": "Are you ready?", "criteria": {"yes": "Yes", "no": "No"}}})
            return True
        except JeVError as e:
            if not again:
                say(f"no Juan: {e}", flush=True)
                return False
            say("starting Juan (two or three minutes the first time)", flush=True)
            subprocess.run(["tools/juan.sh", *(["14b"] if "14b" in name else [])], env={"LAYERS": "24", **env}, stdout=subprocess.DEVNULL)        # OBS needs a part of the card


def begin(save):
    """A new run from this save. What was played before it counts, if it is known."""
    if not os.path.exists(f"rom/states/{save}.ds0"):
        raise SystemExit(f"there is no rom/states/{save}.ds0")
    name = re.sub(r"\d*$", "", save)
    if os.path.exists(f"logs/landmarks/{name}.jsonl"):
        raise SystemExit(f"logs/landmarks/{name}.jsonl holds an earlier run called {name}: copy the save to another name")
    write(RUN, {"name": name, "saves": [save], "total": read(f"logs/{save}.json").get("run")})


def more(a, b):
    """The later of two totals of one run."""
    return max((x for x in (a, b) if x), key=lambda x: x["timesteps"], default=None)


def tell(text):
    print(f"{time.strftime('%a %H:%M')} {text}", flush=True)
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-u", "critical", "Pokémon Platinum", text], stderr=subprocess.DEVNULL)


def main():
    if len(sys.argv) > 2 or sys.argv[1:] and sys.argv[1].startswith("-"):
        raise SystemExit(__doc__)
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if sys.argv[1:]:
        begin(sys.argv[1])
    run = read(RUN)
    if not run:
        raise SystemExit("no run to go on with: name a save")
    chain, env = Chain(**run), {"PACE_FPS": "60", **os.environ}
    total = more(run.get("total"), read(f"logs/{run.get('playing')}.json").get("run"))          # a session that a crash cut off counts too
    env["LANDMARKS"] = run.get("name") or re.sub(r"\d*$", "", chain.saves[0])          # logs/landmarks/<name>.jsonl
    seconds, until, stop, helpers = env.get("SESSION_SECONDS", "1800"), env.get("UNTIL", "champion"), [], []
    try:
        urllib.request.urlopen("http://127.0.0.1:7795/", timeout=3).close()
    except OSError:
        helpers.append(subprocess.Popen([sys.executable, "-m", "tools.live"], stdout=subprocess.DEVNULL, start_new_session=True))
    if shutil.which("systemd-inhibit"):
        helpers.append(subprocess.Popen(["systemd-inhibit", "--what=sleep:idle:handle-lid-switch", "--who=Pokemon Platinum", "--why=A long run is going on", "--mode=block", "sleep", "infinity"],
                                        stderr=subprocess.DEVNULL, start_new_session=True))
    signal.signal(signal.SIGINT, lambda *a: stop.append(1))
    signal.signal(signal.SIGTERM, lambda *a: stop.append(1))

    def rest(s):
        t = time.time()
        while time.time() - t < s and not stop:
            time.sleep(.5)
    print("the picture for OBS: http://127.0.0.1:7795/?stream", flush=True)
    while not stop:
        if shutil.disk_usage(".").free < ROOM:
            tell("less than 5 GB of disk left: stopped")
            break
        if not juan_ready(env):
            rest(300)
            continue
        if stop:
            break
        before = chain.last
        name, t = next_name(before, lambda n: os.path.exists(f"rom/states/{n}.ds0") or os.path.exists(f"logs/rec/{n}")), time.time()
        write(RUN, {"name": env["LANDMARKS"], **chain.dump(), "total": total, "playing": name})
        env.pop("RUN_TOTAL", None)
        if total:                                     # also when it goes back to an older save: what was lost counts in the benchmark
            env["RUN_TOTAL"] = json.dumps(total)
        print(f"{time.strftime('%a %H:%M')} {before} -> {name}", flush=True)
        p = subprocess.Popen(["tools/session.sh", before, until, name, seconds], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, start_new_session=True)
        while p.poll() is None:
            if stop == [1]:                           # let it save
                subprocess.run(["pkill", "-INT", "-f", f"brain.agent --resume --state logs/{name}.json"])
                stop.append(2)
            time.sleep(.5)
        saved = os.path.exists(f"rom/states/{name}.ds0") and os.path.exists(f"logs/{name}.json")
        total = more(total, read(f"logs/{name}.json").get("run"))
        if total:
            print(f"  {total['timesteps']:,} timesteps so far, {total['choices']:,} choices", flush=True)
        if stop:
            if saved:
                chain.saves.append(name)
                print(f"saved as {name}", flush=True)
            break
        how = why(p.returncode, time.time() - t, saved, tail(name))
        if how == "reached":
            chain.saves.append(name)
            tell(f"REACHED {until}, saved as {name}, after {total['timesteps'] if total else 0:,} timesteps")
            break
        do = chain.ended(name, how, how == "fine" and anything_new(name, before))
        if how != "fine":
            print(f"  it ended after {time.time() - t:.0f} s ({how}), see logs/{name}.log: goes on from {chain.last}", flush=True)
        if do == "stop":
            tell(f"stopped: {'nothing new for ' + str(chain.idle) + ' sessions' if how == 'fine' else 'nothing helps'}. Last save: {chain.last}")
            break
        if do == "plan":
            forget_goals(chain.last)
        if do == "wait":
            if chain.silent == 3:
                tell("a model does not answer: waiting for it")
            rest(WAITS[min(chain.silent, len(WAITS)) - 1])
        elif how != "fine":
            rest(5 * chain.bad)
    write(RUN, {"name": env["LANDMARKS"], **chain.dump(), "total": total})
    for h in helpers:
        h.terminate()


if __name__ == "__main__":
    main()
