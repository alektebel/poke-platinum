#!/usr/bin/env python3
"""Play from text. Big model: the goal. Light model: 3-6 local goals. Jev: every choice. Code: the walking.

    python -m brain.agent --mission "Get a first Pokemon" --until party:1
"""
import argparse
import json
import os
import re
import sys
import time

from brain import jev_api as jev
from brain.cost import Meter
from brain.diary import Diary
from brain.goals import CHECKS, OUTSIDE, clean_goal, is_done
from brain.llm import BIG, LIGHT, LLM, LLMError
from tools.play import cmd, get

TRUST = ("Trust what characters say in the journal over your memory of the game: your memory of this story is often wrong. "
         "Never invent names of maps or people.")
BIG_SYS = f"""You set the direction for an agent that plays Pokemon Platinum from text. Give ONE big goal: the next milestone
towards the mission, reachable in roughly 10-60 minutes of play, that others will split into steps. {TRUST}
Answer only JSON: {{"goal": str, "why": str, "done": {{...}}}}
{CHECKS}"""
LIGHT_SYS = f"""You split a big goal of Pokemon Platinum into 3 to 6 small local goals, in order, for a fast player that can only:
walk to a place on the current map, go through doors, stairs and exits, talk to people, look at objects, answer menus,
and look for wild Pokemon in tall grass, to catch them with balls from the bag or to gain experience. It cannot buy in shops yet.
The first local goal must be doable right now from the current map. One goal per door or exit on the way.
Keep a previous local goal that is not done yet, unless the journal shows it is no longer needed.
If someone went into a building or asks you to come, follow them in and look for them there, upstairs too.
If a goal inside a building did not help, use its stairs or doors listed under NEVER USED YET before leaving.
If a character stops you on a road, the road stays closed until you do what they said. {TRUST}
Answer only JSON: {{"local_goals": [{{"goal": str, "done": {{...}}}}]}}
{CHECKS}"""
WIN = "Which action is best this turn to win the battle and keep the player's Pokemon healthy?"
CATCH = ("Catching this wild Pokemon is worth more than winning, but balls are few and each miss wastes one. If it faints it is lost. "
         "While an attack leaves it alive and raises the chance of a ball, attack first. Throw a ball when its chance is above 60%, when every attack "
         "may make it faint, or when the player's own Pokemon is about to faint. Which action now?")
LOW = 0.45          # below this Jev's choice is not trusted and the light model is asked to plan again


class Agent:
    def __init__(self, mission, until=None, big=None, light=None, fast=None, say=print, diary=None):
        self.mission, self.until, self.say = mission, until, say
        self.big_llm, self.light_llm = big or LLM(BIG, think=True), light or LLM(LIGHT, think=False)
        self.jev = fast or jev.JeVClient()
        self.diary = diary or Diary()
        self.dex = None               # last Pokedex count
        self.meter = Meter()
        self.big_llm.on_call = lambda *a: self.called("big goal", *a)
        self.light_llm.on_call = lambda *a: self.called("local goals", *a)
        self.big, self.local, self.journal = None, [], []
        self.since = {"talked": [], "heard": []}
        self.tried = {}               # (map, x, z) -> {"n": times, "said": last lines, "end": why}
        self.links = {}               # map -> {place: map it led to}
        self.ways = {}                # map -> every door, stairs and exit seen there
        self.idle = 0                 # decisions since something new happened
        self.seen = set()
        self.replan = "start"
        self.keep = None              # file the run is saved to
        self.stats = {"jev": 0, "light": 0, "big": 0, "low": 0}

    # -- resume ------------------------------------------------------------
    KEEP = ("big", "local", "journal", "since", "links", "ways")

    def save(self, path):
        d = {k: getattr(self, k) for k in self.KEEP}
        d.update(tried=[[*k, v] for k, v in self.tried.items()], seen=sorted(self.seen), journal=self.journal[-200:])
        with open(path + ".tmp", "w") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(path + ".tmp", path)

    def load(self, path):
        d = json.load(open(path))
        for k in self.KEEP:
            setattr(self, k, d.get(k, getattr(self, k)))
        self.tried = {tuple(t[:3]): t[3] for t in d["tried"]}
        self.seen = set(d["seen"])
        self.replan = None if self.local else "resumed"
        cmd({"action": "set_goal", "text": self.big["goal"], "note": self.big["why"]})

    # -- bridge ------------------------------------------------------------
    def view(self):
        for _ in range(40):
            v = json.loads(get("/view", timeout=20))
            if not str(v.get("note", "")).startswith("unreadable"):
                return v
            time.sleep(0.05)
        return v

    def act(self, body, seconds=90):
        cmd(body, timeout=60)
        t0 = time.time()
        while time.time() - t0 < seconds:
            if json.loads(get("/ping"))["controller"] is None:
                v = self.view()
                self.diary.add("action", did=body, result=v["last_result"])
                return v
            time.sleep(0.03)
        cmd({"action": "stop_goal"})
        return self.view()

    def press(self, key, wait=30):
        cmd({"action": "tap", "key": key, "frames": 6})
        cmd({"action": "wait", "frames": wait}, timeout=60)

    def called(self, role, model, usage, seconds, error):
        usd = self.meter.add(role, model, usage, seconds, ok=not error)
        self.diary.add("call", role=role, model=model, usage=usage, seconds=round(seconds, 2), usd=usd, error=error)

    # -- memory of the run -------------------------------------------------
    def note(self, kind, text):
        self.journal.append(f"[{kind}] {text}")
        self.say(f"   {kind}: {text}")
        self.diary.add("event", event=kind, text=text)

    def recent(self, n=14, chars=2600):
        return "\n".join(self.journal[-n:])[-chars:]

    def facts(self, v):
        f = v["field"]
        out = [f"MISSION: {self.mission}", f"PARTY: {json.dumps(v['party']) if v['party'] else 'no Pokemon yet'}"]
        if v.get("pokedex"):
            out.append(f"POKEDEX: {v['pokedex']['caught']} species caught ({', '.join(v['pokedex'].get('have', [])[-60:])}), {v['pokedex']['seen']} seen")
        if v.get("bag") is not None:
            out.append(f"BAG: {json.dumps(v['bag']) if v['bag'] else 'nothing useful'}" + ("" if v["bag"].get("balls") else " (no balls: nothing can be caught)"))
        if f:
            out.append(f"CURRENT MAP: {f['map']['name']}")
            out.append("PLACES ON THIS MAP:\n" + "\n".join(f"- {p['what']} ({p['steps']} steps)" + self.history(f, p) for p in f["places"] if p["steps"] is not None))
        new = self.unused_ways()
        if new:
            out.append("NEVER USED YET:\n" + "\n".join(f"- in {m}: " + ", ".join(w) for m, w in list(new.items())[-6:]))
        if self.links:
            out.append("KNOWN CONNECTIONS:\n" + "\n".join(f"- {a}: " + ", ".join(sorted(set(b.values()))) for a, b in self.links.items()))
        out.append("JOURNAL (newest last):\n" + (self.recent() or "empty"))
        return "\n\n".join(out)

    def history(self, f, p):
        if p["kind"] == "grass":
            return " [walk around in it until a wild Pokemon appears]"
        t = self.tried.get((f["map"]["id"], p["x"], p["z"]))
        if not t:
            return ""
        said = f' and was told: "{t["said"][:140]}"' if t["said"] else ""
        if not t["n"]:
            return " [been there]" if not said else f" [been there{said}]"
        what = "not entered yet: stopped" if p["then"] == "enter" else "already done"
        return f" [{what} {t['n']}x{said}]" + (" [NOTHING NEW LAST TIME]" if t.get("stale") else "")

    # -- planning ----------------------------------------------------------
    def plan(self, v):
        why, self.replan = self.replan, None
        if self.big is None or is_done(self.big["done"], v, self.since):
            if self.big:
                self.note("big goal done", self.big["goal"])
            self.stats["big"] += 1
            facts = self.facts(v)
            self.big = self.big_llm.ask(BIG_SYS, facts, clean_goal)
            self.diary.add("big_goal", goal=self.big, prompt=facts, **self.big_llm.last)
            self.since = {"talked": [], "heard": []}
            cmd({"action": "set_goal", "text": self.big["goal"], "note": self.big["why"]})
            self.say(f"\n## BIG GOAL: {self.big['goal']}  (done when {self.big['done']})")

        def check(d):
            gs = []
            for g in d.get("local_goals", [])[:6]:
                try:
                    gs.append(clean_goal(g))
                except ValueError:
                    if not gs:
                        raise
                    break                # keep the good start: it plans again on the way
            if not gs:
                raise ValueError("local_goals is empty")
            gs = [g for g in gs if not (g["done"]["type"] == "map" and is_done(g["done"], v, self.since) and g is gs[0])]
            return gs or [clean_goal(d["local_goals"][0])]
        self.stats["light"] += 1
        user = f"BIG GOAL: {self.big['goal']} (done when {self.big['done']})\n\n{self.facts(v)}\n\nWHY YOU ARE ASKED NOW: {why}"
        if self.local:
            user += "\nPREVIOUS LOCAL GOALS, keep them if still right:\n" + "\n".join(f"- {g['goal']}" for g in self.local)
        user += "\n\nREAL NAMES OF OUTDOOR MAPS: " + ", ".join(OUTSIDE)
        try:
            self.local = self.light_llm.ask(LIGHT_SYS, user, check)
            self.diary.add("local_goals", why=why, goals=self.local, prompt=user, **self.light_llm.last)
        except LLMError as e:
            self.say(f"-- no new plan: {e}")
            self.local = self.local or [{"goal": self.big["goal"], "why": "", "done": self.big["done"]}]
        self.since = {"talked": [], "heard": []}
        self.say(f"-- local goals ({why}):")
        for g in self.local:
            self.say(f"     - {g['goal']}  {g['done']}")
        self.show_goal()

    def unused_ways(self):
        """Doors, stairs and exits nobody has gone through, by map."""
        out = {}
        for m, ways in self.ways.items():
            left = [w for w in ways if w not in self.links.get(m, {}) and not any(w.endswith(" to " + x) for x in self.seen)]
            if left:
                out[m] = left
        return out

    def show_goal(self):
        if self.local:
            cmd({"action": "set_goal", "level": "phase", "text": self.local[0]["goal"], "note": json.dumps(self.local[0]["done"])})

    # -- Jev ---------------------------------------------------------------
    def choose(self, state, instructions, options, about="answer"):
        self.stats["jev"] += 1
        t0 = time.monotonic()
        a = self.jev.ask(state, {"pick": jev.choice(instructions, options)})["pick"]
        seconds, model, u = time.monotonic() - t0, getattr(self.jev, "model", "?"), getattr(self.jev, "last_usage", {})
        usage = {"in": u.get("input_tokens", u.get("prompt_tokens")), "out": u.get("output_tokens", u.get("completion_tokens"))}
        usd = self.meter.add("choices", model, usage, seconds)
        self.diary.add("choice", about=about, model=model, seconds=round(seconds, 3), usage=usage, usd=usd, question=instructions,
                       options=options, pick=a.choice, confidence=a.confidence, probabilities=a.probabilities, state=state)
        return a.choice, a.confidence

    def context(self):
        return {"big_goal": self.big["goal"] if self.big else self.mission,
                "local_goal": self.local[0]["goal"] if self.local else None,
                "next_local_goals": [g["goal"] for g in self.local[1:3]], "journal": self.recent(8, 1400)}

    # -- one decision ------------------------------------------------------
    def listen(self, doing=""):
        """Run a dialog or scene to its end, answering what it asks. `doing` says where it happened."""
        first = True
        for _ in range(30):
            v = self.act({"action": "talk"})
            r = v["last_result"] or {}
            said = [re.sub(r"\s+", " ", t).strip() for t in r.get("said") or []]
            for t in said:
                if t:
                    self.note("heard" + (f" when going to {doing}" if doing and first else ""), t)
                    first = False
                    self.since["heard"].append(t)
                    if t not in self.seen:
                        self.seen.add(t)
                        self.idle = 0
                        self.replan = self.replan or "someone said something new"
                    elif doing and not self.replan:
                        self.replan = f'going to {doing} only repeated what was heard before: "{t[:160]}". That way is closed for now: do what was said, or try something else'

            if r.get("end") != "question":
                return v, said
            opts = r["menu"]["options"]
            state = {**self.context(), "question": said[-1] if said else "", "party": v["party"]}
            pick, conf = self.choose(state, "The game shows this menu. Which option helps the goal most?",
                                     {f"{i}": o or f"option {i + 1}" for i, o in enumerate(opts)})
            self.note("answered", f"{opts[int(pick)]} ({conf:.2f})")
            self.act({"action": "choose", "index": int(pick)})
        return v, said

    def decide(self, v):
        f = v["field"]
        ps = [p for p in f["places"] if p["steps"] is not None]
        fresh = [p for p in ps if p["kind"] == "grass" or self.tried.get((f["map"]["id"], p["x"], p["z"]), {}).get("n", 0) < 3] or ps
        if not fresh:
            self.replan = "nothing reachable on this map"
            return
        by = {p["label"]: p for p in fresh}
        here = f["map"]["name"]
        self.ways[here] = sorted(set(self.ways.get(here, [])) | {p["what"] for p in ps if p["then"] == "enter"})
        unused = self.unused_ways().get(here, [])
        options = {p["label"]: f"{p['what']}, {p['steps']} steps{self.history(f, p) or (' [never used]' if p['what'] in unused else '')}" for p in fresh}
        # only its own small goal: the big one mentions places that are not next
        state = {"goal": self.local[0]["goal"] if self.local else self.big["goal"], "goal_is_done_when": self.local[0]["done"] if self.local else None,
                 "last_events": self.recent(5, 900), "map_name": f["map"]["name"], "map": f["rows"], "legend": {**f["legend"], "letters": "the places in the options"},
                 "party": [f"{m['species']} L{m['level']} {m['hp']}/{m['max_hp']}" for m in v["party"]]}
        pick, conf = self.choose(state, "Which place should the player go to now to complete the goal? If the goal is in another room, floor or "
                                 "building, choose the door or stairs that lead there. Avoid places marked NOTHING NEW LAST TIME.", options, about="place")
        if conf < LOW and not self.replan and self.idle > 1:
            self.stats["low"] += 1
            self.replan = f"the fast player was unsure ({conf:.2f}) between places"
            self.idle += 1
            return
        p = by[pick]
        self.say(f"  jev: {p['what']} ({p['steps']} steps, confidence {conf:.2f})")
        v2 = self.act({"action": "hunt" if p["kind"] == "grass" else "go_to", "x": p["x"], "z": p["z"], "goal": self.local[0]["goal"] if self.local else p["what"], "goal_note": p["what"]})
        r = v2["last_result"] or {"end": "timeout", "ok": False}
        said, known = [], set(self.seen)
        if r["end"] == "script_started" or v2["script"]:
            if p["then"] == "talk":
                self.since["talked"].append(p["what"])
            v2, said = self.listen(f"{p['what']} in {here}")
        t = self.tried.setdefault((f["map"]["id"], p["x"], p["z"]), {"n": 0, "said": "", "end": ""})
        t["n"] += 1
        t["stale"] = bool(said) and all(x in known for x in said)
        t["end"], t["said"] = r["end"].replace("_", " "), " ".join(said)[:300] or t["said"]
        self.idle += 1
        now = (v2["field"] or {}).get("map", {}).get("name")
        if now and now != here:
            for k in [k for k in self.tried if k[0] != f["map"]["id"]]:
                self.tried[k]["stale"] = False             # things may have changed meanwhile
            self.links.setdefault(here, {})[p["what"]] = now
            self.note("moved", f"{here} -> {now}")
            t["n"] = 0
            if now not in self.seen:
                self.seen.add(now)
                self.idle = 0
                if not self.local[1:]:                     # a plan in progress already expected this map
                    self.replan = self.replan or f"first time in {now}"
        elif not r["ok"]:
            self.note("failed", f"{p['what']}: {r['end'].replace('_', ' ')}")

    def finished(self, v):
        if not self.until:
            return False
        kind, _, x = self.until.partition(":")
        if kind in ("seen", "caught"):
            return bool(v.get("pokedex")) and v["pokedex"][kind] >= int(x)
        return len(v["party"]) >= int(x) if kind == "party" else bool(v["field"]) and v["field"]["map"]["name"].lower() == x.lower()

    def run(self, steps=60, seconds=600):
        cmd({"action": "turbo", "on": True})
        self.until_t = time.time() + seconds
        t0 = time.time()
        for n in range(steps):
            if time.time() - t0 > seconds:
                self.say("time is up")
                break
            if self.big and self.keep:
                self.save(self.keep)
            v = self.view()
            if v["field"]:
                self.seen.add(v["field"]["map"]["name"])
            if v.get("pokedex") and v["pokedex"] != self.dex:
                self.dex = v["pokedex"]
                self.say(f"   pokedex: {self.dex['seen']} seen, {self.dex['caught']} caught")
                self.diary.add("event", event="pokedex", text=f"{self.dex['seen']} seen, {self.dex['caught']} caught", **self.dex)
            if v["app"]:
                if not self.screen(v):
                    self.say(f"stopped at a screen I cannot handle yet: overlay {v['app']['overlay']}")
                    break
                continue
            if self.finished(v) and not v["script"]:
                self.say(f"\nREACHED {self.until} after {n} decisions, {time.time() - t0:.0f} s, {self.stats}")
                return True
            if v["script"] or not v["field"] or v["field"]["busy"]:
                self.listen()
                continue
            while self.local and is_done(self.local[0]["done"], v, self.since):
                self.note("local goal done", self.local.pop(0)["goal"])
                self.idle = 0
                self.show_goal()
            if self.idle >= 5:
                self.replan = f"{self.idle} actions without anything new"
                self.idle = 0
            if self.replan or not self.local or is_done(self.big["done"], v, self.since):
                self.replan = self.replan or "all local goals are done"
                self.plan(v)
                continue
            self.decide(v)
        self.say(f"stopped: {self.stats}, {time.time() - t0:.0f} s")
        return False

    # -- other screens -------------------------------------------------------
    def screen(self, v):
        """Handle the application open on top of the field. False if this one is unknown."""
        if v["app"]["overlay"] == 78:
            pick, conf = self.choose({"mission": self.mission, "journal": self.recent(4, 800)},
                                     "The player may take one of these three Pokemon as the partner for the whole adventure. Which one?",
                                     {"0": "Turtwig, Grass type, sturdy and slow", "1": "Chimchar, Fire type, fast attacker",
                                      "2": "Piplup, Water type, balanced"}, about="starter")
            self.say(f"  jev: starter {pick} (confidence {conf:.2f})")
            v = self.act({"action": "choose_starter", "index": int(pick)})
            self.note("chose", (v["last_result"] or {}).get("starter", "?"))
            self.replan = "the first Pokemon was chosen"
            return True
        if v["app"]["overlay"] == 16:
            return self.battle(v)
        return False

    def battle(self, v):
        """Fight or catch to the end. Jev picks every action; the code reads the screen, works out the chances and touches the buttons."""
        have = set((v.get("pokedex") or {}).get("have", []))
        fainted = lost = False
        self.stats.setdefault("battles", 0)
        self.stats["battles"] += 1
        started = False
        while time.time() < self.until_t:
            b = v["battle"]
            r = v["last_result"] or {}
            if b is None or not b["menu"]:
                v = self.act({"action": "battle", "do": "none"})
            elif b["menu"] == "yes_no":
                pick, conf = self.choose({"battle": self.sides(b), "text": b["text"]},
                                         f"The game asks: {b['asks']}. {b['text'] or ''} What to answer?", {"yes": "Yes", "no": "No"})
                self.say(f"  jev: {b['asks']}? {pick} ({conf:.2f})")
                v = self.act({"action": "battle", "do": pick})
            elif b["menu"] == "party":
                fainted = True
                team = {f"send {i}": f"{m['species']} level {m['level']}, {m['hp']}/{m['max_hp']} HP, moves: {', '.join(x['name'] for x in m['moves'])}"
                        for i, m in enumerate(b["team"]) if m["hp"] and i}
                if not team:
                    self.say(f"no Pokemon to send: {b['team']}")
                    return False
                pick, conf = self.choose(self.sides(b), "The player's Pokemon fainted. Which one goes next against this rival?", team, about="send")
                self.say(f"  jev: {pick} ({conf:.2f})   {team[pick]}")
                v = self.act({"action": "battle", "do": "send", "slot": int(pick[5:])})
            else:
                new = bool(b["foe"]) and b["foe"]["species"] not in have
                catch = bool(b["balls"]) and (new or len(v["party"]) < 2)
                if not started:
                    started = True
                    self.note("battle", f"{b['against']}: {b['me']['species']} L{b['me']['level']} against {b['foe']['species']} L{b['foe']['level']}"
                              + (" (not caught yet)" if new and b["can_run"] else ""))
                pick, conf = self.choose({**self.sides(b), "goal": self.local[0]["goal"] if self.local else self.mission}, CATCH if catch else WIN,
                                         self.battle_options(b, catch), about="move")
                me, foe = b["me"], b["foe"]
                self.say(f"  jev: {pick} ({conf:.2f})   {me['species']} {me['hp']}/{me['max_hp']}  {foe['species']} {foe['hp']}/{foe['max_hp']}")
                v = self.act({"action": "battle", "do": "run"} if pick == "run" else {"action": "battle", "do": pick.split()[0], "slot": int(pick.split()[1])})
            r = v["last_result"] or {}
            for t in r.get("said") or []:
                if not t.startswith("What will"):
                    self.say("     " + t.replace("\n", " "))
                    got = re.search(r"Gotcha!\s+(.+) was caught", t)
                    if got:
                        self.note("caught", got[1].title())
                        self.idle, self.replan = 0, f"{got[1].title()} was caught"
                    lost = lost or "blacked out" in t or "whited out" in t
                    self.diary.add("battle_text", text=t.replace("\n", " "), battle=v["battle"] and self.sides(v["battle"]))
            if r.get("end") in ("over", "app_opened"):
                p = v["party"][0] if v["party"] else None
                self.note("battle ended", f"{p['species']} L{p['level']} has {p['hp']}/{p['max_hp']} HP" if p else "")
                if lost or fainted or p and p["hp"] < p["max_hp"] / 2:       # an easy win changes nothing in the plan
                    self.replan = self.replan or ("the battle was lost" if lost else "a Pokemon fainted" if fainted else "the first Pokemon is low on HP after a battle")
                return True
            if r.get("end") in ("stuck", "timeout", "no_menu"):
                self.say(f"battle control lost: {r}")
                return False
        return True

    @staticmethod
    def sides(b):
        def one(m):
            return {"pokemon": m["species"], "level": m["level"], "types": m["types"], "hp": f"{max(1, round(100 * m['hp'] / m['max_hp'])) if m['hp'] else 0}%",
                    "status": m["status"], "changed_stats": m["changed_stats"]} if m else None
        return {"against": b["against"], "mine": one(b["me"]), "rival": one(b["foe"])}

    @staticmethod
    def takes(m, foe, catch=False):
        if not m.get("takes"):
            return ""
        lo, hi = m["takes"]
        left = 100 * foe["hp"] / foe["max_hp"]
        end = ": makes it faint" if lo >= left else ": may make it faint" if hi >= left else f", leaving about {left - (lo + hi) / 2:.0f}%"
        if catch and hi < left and m.get("then_catch"):
            end += f", and then a ball has {m['then_catch']:.0%} chance"
        return f", takes {lo}-{hi}% of its full HP" + end

    @staticmethod
    def battle_options(b, catch=False):
        out = {}
        for x in b.get("balls", []) if catch else []:
            out[f"ball {x['slot']}"] = f"Throw a {x['name']} ({x['count']} left): {'unknown' if x['chance'] is None else format(x['chance'], '.0%')} chance to catch it now"
        for m in b["me"]["moves"]:
            if m["pp"]:
                hit = {0: "no effect", .25: "very weak", .5: "not very effective", 1: "normal effect", 2: "super effective", 4: "4x effective"}
                out[f"move {m['slot']}"] = (f"{m['name']}: {m['type']} {m['kind']} attack, power {m['power']}, {hit.get(m['effect'], '')} on this rival" + Agent.takes(m, b["foe"], catch)
                                            if m.get("power") else f"{m['name']}: {m.get('type')} status move, does no damage") + f", {m['pp']} uses left"
        if b["can_run"]:
            out["run"] = "Run away from the wild Pokemon"
        return out or {"move 0": "Struggle"}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mission", default="Become the Pokemon League Champion")
    ap.add_argument("--until", help="stop when true: party:<n>, map:<name>, seen:<n> or caught:<n>")
    ap.add_argument("--steps", type=int, default=60)
    ap.add_argument("--seconds", type=int, default=600)
    ap.add_argument("--state", default="logs/agent_state.json", help="where the plan and journal are kept")
    ap.add_argument("--resume", action="store_true", help="go on with the saved plan and journal")
    ap.add_argument("--record", metavar="NAME", help="film the game and keep a diary in logs/rec/NAME")
    ap.add_argument("--from", dest="start", default="?", help="name of the saved game, for the benchmark file")
    a = ap.parse_args()
    os.makedirs("logs", exist_ok=True)
    log = open("logs/agent.log", "a")

    def say(s):
        print(s, flush=True)
        log.write(s + "\n")
        log.flush()
    try:
        folder = a.record and f"logs/rec/{a.record}"
        agent = Agent(a.mission, a.until, say=say, diary=Diary(folder))
        agent.keep = a.state
        if a.resume and os.path.exists(a.state):
            agent.load(a.state)
        if folder:
            cmd({"action": "film", "folder": folder})
        agent.diary.add("start", mission=a.mission, until=a.until, big=BIG, light=LIGHT, resumed=bool(agent.big), goal=agent.big, goals=agent.local)
        t0, frame0 = time.time(), json.loads(get("/ping"))["frame"]
        try:
            ok = agent.run(a.steps, a.seconds)
            v, planners = agent.view(), {**agent.big_llm.used, **agent.light_llm.used}
            with open("logs/benchmark.jsonl", "a") as f:
                f.write(json.dumps({"name": a.record, "t": round(t0), "from": a.start, "until": a.until, "limit": a.seconds, "reached": ok, "big": BIG.split("|")[0],
                                    "light": LIGHT.split("|")[0], "mixed": not set(planners) <= {BIG.split("|")[0], LIGHT.split("|")[0]},
                                    "seconds": round(time.time() - t0, 1), "game_frames": v["frame"] - frame0, "stats": agent.stats,
                                    "pokedex": v.get("pokedex"), "party": v["party"], "cost": agent.meter.total(), "models": agent.meter.table()}) + "\n")
            say(f"cost: {agent.meter.total()}")
            agent.diary.add("end", cost=agent.meter.total(), models=agent.meter.table(), reached=ok, stats=agent.stats, planners={**agent.big_llm.used, **agent.light_llm.used})
        finally:
            if folder:
                say(f"film: {cmd({'action': 'film', 'stop': True}, timeout=60).get('film')}")
        say(f"planners: big goal {agent.big_llm.used}, local goals {agent.light_llm.used}")
        sys.exit(0 if ok else 1)
    except (LLMError, jev.JeVError) as e:
        say(f"stopped: {e}")
        sys.exit(2)


if __name__ == "__main__":
    main()
