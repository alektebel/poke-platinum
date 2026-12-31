#!/usr/bin/env python3
"""Keep the game going for a live stream: session after session, each from the last save, at the console's own speed.

    python -m tools.stream plat6            goes on from rom/states/plat6.ds0 until Ctrl+C (which saves)

Show http://127.0.0.1:7795/?stream in OBS. Between two sessions that page says "Back in a moment". A session that ends early
is started again from its save; after two in a row without progress it goes back one save and lets the planner think again.
It ends when the game is completed. The timesteps of every session add up, also of those that were thrown away.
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

SHORT = 150          # a session that ended this soon (seconds) got stuck
ROOM = 5e9           # stop rather than fill the disk


def next_name(name, taken):
    """plat6 -> plat7, the first one that is free."""
    base, n = re.fullmatch(r"(.*?)(\d*)", name).groups()
    n = int(n or 0) + 1
    while taken(f"{base}{n}"):
        n += 1
    return f"{base}{n}"


class Chain:
    """Which save to go on from."""

    def __init__(self, first):
        self.saves, self.short = [first], 0

    def ended(self, name, seconds, saved):
        """Returns True when the next session should make a new plan."""
        self.short = self.short + 1 if seconds < SHORT or not saved else 0
        if saved and not self.short:
            self.saves.append(name)
        elif self.short >= 2 and len(self.saves) > 1:
            self.saves.pop()                       # that save may be the problem
        elif saved and self.short == 1:
            self.saves.append(name)                # once can be bad luck
        return self.short > 0

    @property
    def last(self):
        return self.saves[-1]


def stuck(name):
    """The agent gave up on a screen it does not know: that save would start on the same screen."""
    try:
        return "stuck at a screen" in open(f"logs/{name}.log").read()[-3000:]
    except OSError:
        return False


def forget_goals(name):
    """The next session keeps its memory but plans its small goals again."""
    path = f"logs/{name}.json"
    if os.path.exists(path):
        d = json.load(open(path))
        d["local"] = []
        with open(path + ".new", "w") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(path + ".new", path)


def used_so_far(name):
    """Timesteps, choices and cost of the whole game up to the end of this session, or None."""
    try:
        return json.load(open(f"logs/{name}.json")).get("run")
    except (OSError, ValueError):
        return None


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


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    chain, env = Chain(sys.argv[1]), {"PACE_FPS": "60", **os.environ}
    seconds, stop, page = env.get("SESSION_SECONDS", "1800"), [], None
    try:
        urllib.request.urlopen("http://127.0.0.1:7795/", timeout=3).close()
    except OSError:
        page = subprocess.Popen([sys.executable, "-m", "tools.live"], stdout=subprocess.DEVNULL, start_new_session=True)
    signal.signal(signal.SIGINT, lambda *a: stop.append(1))
    signal.signal(signal.SIGTERM, lambda *a: stop.append(1))
    print("the picture for OBS: http://127.0.0.1:7795/?stream", flush=True)
    while not stop:
        if shutil.disk_usage(".").free < ROOM:
            print("less than 5 GB of disk left: stopped", flush=True)
            break
        if not juan_ready(env):
            break
        name, t =next_name(chain.last, lambda n: os.path.exists(f"rom/states/{n}.ds0") or os.path.exists(f"logs/rec/{n}")), time.time()
        print(f"{time.strftime('%H:%M')} {chain.last} -> {name}", flush=True)
        p = subprocess.Popen(["tools/session.sh", chain.last, env.get("UNTIL", "champion"), name, seconds], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, start_new_session=True)
        while p.poll() is None:
            if stop == [1]:                        # let it save
                subprocess.run(["pkill", "-INT", "-f", f"brain.agent --resume --state logs/{name}.json"])
                stop.append(2)
            time.sleep(.5)
        saved = os.path.exists(f"rom/states/{name}.ds0") and os.path.exists(f"logs/{name}.json")
        total = used_so_far(name)
        if total:                                  # also when it goes back to an older save: what was lost counts in the benchmark
            env["RUN_TOTAL"] = json.dumps(total)
            print(f"  {total['timesteps']:,} timesteps so far, {total['choices']:,} choices", flush=True)
        if p.returncode == 0 and not stop:
            print(f"REACHED {env.get('UNTIL', 'champion')}: saved as {name}", flush=True)
            break
        if not stop and chain.ended(name, time.time() - t, saved and not stuck(name)):
            forget_goals(chain.last)
            print(f"  it ended after {time.time() - t:.0f} s: see logs/{name}.log", flush=True)
            time.sleep(min(60, 5 * chain.short))
        elif stop and saved:
            print(f"saved as {name}", flush=True)
    if page:
        page.terminate()


if __name__ == "__main__":
    main()
