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
from urllib.parse import quote

from brain.cost import Meter
from brain.diary import Diary
from brain.goals import CHECKS, OUTSIDE, clean_goal, is_done
from brain.juan import fast_player
from brain.landmarks import Landmarks
from brain.llm import BATTLE, BIG, LIGHT, LLM, LLMError
from brain.nuzlocke import Nuzlocke
from tools.play import cmd, get

TRUST = ("Trust what characters say in the journal over your memory of the game: your memory of this story is often wrong. "
         "Never invent names of maps or people.")
BIG_SYS = f"""You set the direction for an agent that plays Pokemon Platinum from text. Give ONE big goal: the next milestone
towards the mission, reachable in roughly 10-60 minutes of play, that others will split into steps. {TRUST}
Answer only JSON: {{"goal": str, "why": str, "done": {{...}}}}
{CHECKS}"""
LIGHT_SYS = f"""You split a big goal of Pokemon Platinum into 3 to 6 small local goals, in order, for a fast player that can only:
walk to a place on the current map, go through doors, stairs and exits, talk to people, look at objects, answer menus,
and look for wild Pokemon in tall grass, to catch them with balls from the bag or to gain experience. It can buy in a Poke Mart: go in and talk to a clerk
behind the counter; what to buy is decided there, with the prices in sight. It can use potions in battle.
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
NUZ = (" In this run a Pokemon that faints is dead for good, so keeping it alive comes first. Take the safest useful action.")
# measured on 14 situations: with the plan first and what was already done, Jev follows it 14 of 14 times, against 11 with the full battle state
PLAN = ("Which action does the battle plan order now? Follow the plan exactly, minding its HP limits and what was already done. "
        "Only if the plan does not cover this moment, take the safest useful action.")
BATTLE_SYS = """You are the tactician of a Nuzlocke run of Pokemon Platinum. A fast player will play this battle turn by turn with your plan in sight;
it cannot ask you anything. Say which action to repeat, at which HP to change Pokemon or run, and when to throw a ball if catching is possible.
Use only the actions listed. Moves are judged by the damage given. Never risk a faint for experience. At most 60 words, plain and concrete.
Answer only JSON: {"plan": str}"""
SHOP_SYS = """You do the shopping in Pokemon Platinum. You get the goals, party, bag, money and what this clerk sells with prices.
Choose what helps most until the next town: usually healing items for hard battles, and balls if new Pokemon are wanted. Keep some money.
Buy nothing if nothing is useful. The total must not be above the money.
Answer only JSON: {"buy": [{"item": "<exact name>", "count": int}], "why": str}"""
HIDDEN_USE = {"Rock Smash": "breaks cracked rocks", "Cut": "cuts small trees", "Surf": "crosses water", "Strength": "pushes boulders", "Fly": "flies to a town already seen",
              "Defog": "clears thick fog", "Waterfall": "climbs waterfalls", "Rock Climb": "climbs rocky walls"}
LOW = 0.45          # below this Jev's choice is not trusted and the light model is asked to plan again


class Agent:
    def __init__(self, mission, until=None, big=None, light=None, fast=None, say=print, diary=None,
                 nuz=None, tactics=None, game_minutes=None, usd=None):
        self.mission, self.until, self.say = mission, until, say
        self.big_llm, self.light_llm = big or LLM(BIG, think=True), light or LLM(LIGHT, think=False)
        self.jev = fast or fast_player()
        self.diary = diary or Diary()
        self.dex = None               # last Pokedex count
        self.meter = Meter()
        self.nuz, self.game_minutes, self.usd = nuz, game_minutes, usd
        self.battle_llm = tactics or LLM(BATTLE, think=False)
        self.battle_llm.on_call = lambda *a: self.called("battle plans", *a)
        self.place, self.ended, self.stuck_leads, self.lessons = "?", None, set(), {}
        self.who = getattr(self.jev, "model", "jev").split("-")[0]
        self.played = 0             # frames used by actions; the game also runs while a model thinks, and that does not count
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

    who, badges, played, until, lost = "jev", None, 0, None, 0
    marks = Landmarks()           # records nothing until a run has a name
    WAY_OUT = ("B", "B", "B", "A", "B", "B", "B", "START", "A", "B", "B", "A", "B", "B")      # on an unknown screen, one after another
    before = {"timesteps": 0, "choices": 0, "usd": 0.0, "players": []}      # of the sessions that this one goes on from

    # -- resume ------------------------------------------------------------
    KEEP = ("big", "local", "journal", "since", "links", "ways")

    def save(self, path):
        d = {k: getattr(self, k) for k in self.KEEP}
        if self.nuz:
            d["nuzlocke"] = self.nuz.dump()
        d["run"] = self.totals()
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
        self.before = {**self.before, **(d.get("run") or {})}
        if self.nuz:
            self.nuz.load(d.get("nuzlocke"))
        self.replan = None if self.local else "resumed"
        if self.big:
            cmd({"action": "set_goal", "text": self.big["goal"], "note": self.big["why"]})

    def totals(self):
        """Of the whole game so far. A timestep is one frame of the console (60 a second) used by an action: thinking is free, so a slow model loses nothing."""
        b = self.before
        return {"timesteps": b["timesteps"] + self.played, "choices": b["choices"] + self.stats["jev"], "usd": round(b["usd"] + self.meter.total()["usd"], 6),
                "players": sorted({*b["players"], *([self.who] if self.stats["jev"] else [])})}

    # -- bridge ------------------------------------------------------------
    def view(self):
        for _ in range(40):
            v = json.loads(get("/view", timeout=20))
            if not str(v.get("note", "")).startswith("unreadable"):
                return v
            time.sleep(0.05)
        return v

    def act(self, body, seconds=90):
        frame0 = json.loads(get("/ping")).get("frame")
        cmd(body, timeout=60)
        t0 = time.time()
        while time.time() - t0 < seconds:
            if json.loads(get("/ping"))["controller"] is None:
                v = self.view()
                self.played += (v["last_result"] or {}).get("frames") or 0
                self.diary.add("action", did=body, result=v["last_result"], total=self.totals()["timesteps"])
                return self.watchdog(body, v)
            time.sleep(0.03)
        cmd({"action": "stop_goal"})
        frames = (json.loads(get("/ping")).get("frame") or 0) - (frame0 or 0)          # an action that never ended used its time too
        self.played += frames
        self.diary.add("action", did=body, result={"ok": False, "end": "timeout", "frames": frames}, total=self.totals()["timesteps"])
        return self.view()

    same = (None, 0)

    def watchdog(self, body, v):
        """The same kind of action with the same end, and nothing changed in the game: a screen this code does not know. Try A, then B, then give up."""
        r, b, f = v.get("last_result") or {}, v.get("battle") or {}, v.get("field") or {}
        now = json.dumps([body.get("action"), body.get("do"), r.get("end"), r.get("said"), v.get("app"), (v.get("script") or {}).get("text"), b.get("text"),
                          (b.get("foe") or {}).get("hp"), [(m["hp"], m["level"]) for m in v.get("party") or []], (f.get("map") or {}).get("id"), f.get("player")], sort_keys=True, default=str)
        self.same = (now, self.same[1] + 1 if now == self.same[0] else 1)
        n = self.same[1]
        if n in (8, 12, 16, 20):
            key = "A" if n in (8, 16) else "B"
            self.note("stuck", f"the same thing {n} times: pressing {key}")
            self.press(key)
            return self.view()
        if n >= 25:
            self.note("stuck", "nothing helps: this session ends")
            self.ended, self.until_t = "stopped: stuck at a screen this code does not know", 0
        return v

    def press(self, key, wait=30):
        cmd({"action": "tap", "key": key, "frames": 6})
        cmd({"action": "wait", "frames": wait}, timeout=60)
        self.played += 6 + wait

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
        party = [{k: x for k, x in m.items() if k != "pid"} for m in v["party"]]
        out = [f"MISSION: {self.mission}", f"PARTY: {json.dumps(party) if party else 'no Pokemon yet'}"]
        if self.nuz:
            out.insert(1, self.nuz.facts(v["party"]))
        if v.get("pokedex"):
            out.append(f"POKEDEX: {v['pokedex']['caught']} species caught ({', '.join(v['pokedex'].get('have', [])[-60:])}), {v['pokedex']['seen']} seen")
        if v.get("bag") is not None:
            out.append(f"BAG: {json.dumps(v['bag']) if v['bag'] else 'nothing useful'}" + ("" if v["bag"].get("balls") else " (no balls: nothing can be caught)"))
        if v.get("hidden"):
            out.append("HIDDEN MOVES:\n" + "\n".join(f"- {h['move']} ({HIDDEN_USE.get(h['move'], 'outside battle')}): " + (f"{', '.join(h['known_by'])} knows it: stand before the thing, examine it and answer yes" if h["known_by"]
                       else "nobody in the party can learn it: another species is needed" if not h["can_learn"] else "not taught yet, the code does it by itself when someone has a free place for it") for h in v["hidden"]))
        if v.get("trainer"):
            out.append(f"MONEY: {v['trainer']['money']}, BADGES: {v['trainer']['badges']}")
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
            self.diary.add("asking", role="big")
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
        self.diary.add("asking", role="light")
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

            if r.get("end") == "shop" and v.get("shop"):
                self.shopping(v)
                continue
            if r.get("end") != "question":
                return v, said
            opts = r["menu"]["options"]
            state = {**self.context(), "question": said[-1] if said else "", "party": v["party"]}
            pick, conf = self.choose(state, "The game shows this menu. Which option helps the goal most?",
                                     {f"{i}": o or f"option {i + 1}" for i, o in enumerate(opts)})
            self.note("answered", f"{opts[int(pick)]} ({conf:.2f})")
            self.act({"action": "choose", "index": int(pick)})
        return v, said

    def shopping(self, v):
        items, money = {i["name"]: i for i in v["shop"]["items"]}, (v.get("trainer") or {}).get("money", 0)
        user = self.facts(v) + "\n\nSMALL GOALS: " + "; ".join(g["goal"] for g in self.local) + f"\nMONEY: {money}\nFOR SALE: " + ", ".join(f"{n} {i['price']}" for n, i in items.items())

        def check(d):
            buy = []
            for x in d.get("buy") or []:
                if x.get("item") not in items:
                    raise ValueError(f"{x.get('item')!r} is not for sale here")
                if int(x.get("count", 0)) > 0:
                    buy.append({"id": items[x["item"]]["id"], "name": x["item"], "count": min(99, int(x["count"]))})
            total = sum(items[b["name"]]["price"] * b["count"] for b in buy)
            if total > money:
                raise ValueError(f"that costs {total}, but there is only {money}")
            return {"buy": buy, "why": str(d.get("why", ""))[:300]}
        self.diary.add("asking", role="light")
        try:
            plan = self.light_llm.ask(SHOP_SYS, user, check)
        except LLMError as e:
            self.say(f"  no shopping list: {e}")
            plan = {"buy": [], "why": "no answer"}
        self.diary.add("shopping", plan=plan, prompt=user, **self.light_llm.last)
        v = self.act({"action": "buy", "items": plan["buy"]}, seconds=300)
        r = v["last_result"] or {}
        names = {b["id"]: b["name"] for b in plan["buy"]}
        self.idle = 0
        self.note("bought", ", ".join(f"{n} {names.get(i, i)}" for i, n in r.get("bought") or []) or f"nothing ({plan['why'][:80]})")
        self.replan = self.replan or "the shopping is done"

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
        self.say(f"  {self.who}: {p['what']} ({p['steps']} steps, confidence {conf:.2f})")
        v2 = self.act({"action": "hunt" if p["kind"] == "grass" else "go_to", "x": p["x"], "z": p["z"], "goal": self.local[0]["goal"] if self.local else p["what"], "goal_note": p["what"]})
        r = v2["last_result"] or {"end": "timeout", "ok": False}
        said, known = [], set(self.seen)
        if r["end"] == "script_started" or v2["script"]:
            if p["then"] == "talk":
                self.since["talked"].append(p["what"])
            v2, said = self.listen(f"{p['what']} in {here}")
        t = self.tried.setdefault((f["map"]["id"], p["x"], p["z"]), {"n": 0, "said": "", "end": ""})
        # a battle on the way says nothing about the place itself: after three of them a door would look closed
        if not (r["end"] == "app_opened" or p["then"] == "enter" and v2.get("battle")):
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
        if kind == "balls":
            return sum(((v.get("bag") or {}).get("balls") or {}).values()) >= int(x)
        if kind in ("seen", "caught"):
            return bool(v.get("pokedex")) and v["pokedex"][kind] >= int(x)
        if kind == "badges":
            return (v.get("trainer") or {}).get("badges", 0) >= int(x)
        if kind == "champion":
            return bool((v.get("trainer") or {}).get("champion"))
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
                self.place = v["field"]["map"]["name"]
                self.seen.add(self.place)
                if self.nuz:
                    self.nuz.visit(self.place)
            self.ended = self.ended or self.enough()          # the watchdog may have ended it already
            if self.ended:
                self.say(self.ended)
                break
            if v.get("pokedex") and v["pokedex"] != self.dex:
                self.dex = v["pokedex"]
                self.say(f"   pokedex: {self.dex['seen']} seen, {self.dex['caught']} caught")
                self.diary.add("event", event="pokedex", text=f"{self.dex['seen']} seen, {self.dex['caught']} caught", **self.dex)
            self.marks.look(v)
            if v.get("trainer") and v["trainer"]["badges"] != self.badges:
                if self.badges is not None:
                    self.note("badge", f"{v['trainer']['badges']} of 8, after {self.totals()['timesteps']:,} timesteps")
                self.badges = v["trainer"]["badges"]
            if self.until == "champion" and self.finished(v):          # the credits may be on: do not wait for a free moment
                self.note("champion", f"THE GAME IS COMPLETED after {self.totals()['timesteps']:,} timesteps")
                return True
            if v["app"]:
                if self.screen(v):
                    self.lost = 0
                elif self.lost >= len(self.WAY_OUT):
                    self.say(f"stopped at a screen I cannot handle yet: overlay {v['app']['overlay']}")
                    break
                else:
                    if not self.lost:
                        self.note("stuck", f"a screen this code does not know (overlay {v['app']['overlay']}): looking for the way out")
                    self.press(self.WAY_OUT[self.lost], wait=60)
                    self.lost += 1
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
            if self.living_first(v) or self.teach_hidden(v):
                continue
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
            self.say(f"  {self.who}: starter {pick} (confidence {conf:.2f})")
            v = self.act({"action": "choose_starter", "index": int(pick)})
            self.note("chose", (v["last_result"] or {}).get("starter", "?"))
            self.replan = "the first Pokemon was chosen"
            return True
        if v["app"]["overlay"] == 16:
            return self.battle(v)
        return False

    def able(self, team, out=None):
        """The ones that may fight: not fainted, not dead by the rules, not the one already out."""
        return [m for m in team if m["hp"] and m["pid"] != out and not (self.nuz and m["pid"] in self.nuz.dead)]

    def bury(self, team, by):
        for m in self.nuz.bury(team, self.place, by) if self.nuz else []:
            self.note("DEAD", f"{m['species']} L{m['level']}, killed by {by} in {self.place}")

    @staticmethod
    def about(m):
        return f"{m['species']} level {m['level']}, {m['hp']}/{m['max_hp']} HP, moves: {', '.join(x['name'] for x in m['moves'])}"

    def battle_plan(self, b, options, why, done=(), catch=False):
        """The tested model says how to fight; Jev then plays the turns with its words in sight."""
        me = {k: b["me"][k] for k in ("species", "level", "types", "hp", "max_hp", "status", "changed_stats")}
        user = "\n\n".join((self.nuz.facts(b["team"]), f"PLACE: {self.place}", f"GOAL: {self.local[0]['goal'] if self.local else self.mission}",
                            "CATCHING: " + ("ALLOWED, this is the only Pokemon that can ever be caught in this area. A bigger team is worth a lot" if catch else "not possible in this battle"),
                            f"BATTLE against a {b['against']}: {json.dumps({'mine': me, 'rival': self.sides(b)['rival']}, ensure_ascii=False)}",
                            "ACTIONS NOW:\n" + "\n".join(f"- {x}" for x in options.values()), f"DONE SO FAR IN THIS BATTLE: {', '.join(done) or 'nothing yet'}", f"WHY YOU ARE ASKED: {why}"))

        def check(d):
            if not str(d.get("plan", "")).strip():
                raise ValueError("plan is empty")
            return str(d["plan"]).strip()[:500]
        self.stats["plans"] = self.stats.get("plans", 0) + 1
        self.diary.add("asking", role="battle")
        try:
            plan = self.battle_llm.ask(BATTLE_SYS, user, check)
        except LLMError as e:
            self.say(f"  no battle plan: {e}")
            return None
        self.diary.add("battle_plan", plan=plan, why=why, prompt=user, **self.battle_llm.last)
        self.say(f"  battle plan ({why}): {plan}")
        return plan

    def battle(self, v):
        """Fight or catch to the end. Jev picks every action; the code reads the screen, works out the chances and touches the buttons."""
        self.stats["battles"] = self.stats.get("battles", 0) + 1
        have, nuz = set((v.get("pokedex") or {}).get("have", [])), self.nuz
        demo = started = fainted = lost = allowed = low = False
        plan, mine, hp, worst, team, foe_name, done, plans, want = None, None, None, 0, [], "?", [], 0, None
        heard, gave_up = [], False
        while time.time() < self.until_t:
            b = v["battle"]
            demo = demo or bool(b and b.get("demo"))
            team = b["team"] if b and b["team"] and not demo else team
            if b and b["foe"]:
                foe_name = f"{b['foe']['species']} L{b['foe']['level']}"
            if b is None or not b["menu"]:
                v = self.act({"action": "battle", "do": "none"})
            elif b["menu"] == "yes_no" and b["asks"] == "change Pokemon" or b["menu"] == "party" and b["me"] and b["me"]["hp"] and not want:
                out = b["me"]
                options = {"no": "Keep " + self.about(out), **{f"send {m['pid']}": "Change to " + self.about(m) for m in self.able(team, out["pid"])}}
                state = {"text": b["text"], "fighting_now": self.about(out), **({"battle_plan": plan} if plan else {})}
                pick, conf = self.choose(state, "The rival is about to send its next Pokemon, named in the text. Which Pokemon should fight it? A much lower level "
                                         "loses; types matter when levels are close.", options, about="send") if len(options) > 1 else ("no", 1.0)
                self.say(f"  {self.who}: next rival ({conf:.2f})   {options[pick]}")
                want = pick[5:] if pick != "no" else None
                v = self.act({"action": "battle", **({"do": "no"} if not want else {"do": "yes"} if b["menu"] == "yes_no" else {"do": "send", "pid": want})})
            elif b["menu"] == "yes_no" and (b["asks"] or "").startswith("forget an old move"):
                pick = self.new_move(b, team, " ".join(heard[-12:]))
                gave_up = pick == "no"
                v = self.act({"action": "battle", **({"do": "no"} if gave_up else {"do": "forget", "slot": int(pick[7:])})})
            elif b["menu"] == "yes_no" and gave_up and (b["asks"] or "").startswith("give up"):
                gave_up, v = False, self.act({"action": "battle", "do": "yes"})
            elif b["menu"] == "yes_no":
                state = {"battle": self.sides(b), "text": b["text"], **({"battle_plan": plan} if plan else {})}
                pick, conf = self.choose(state, f"The game asks: {b['asks']}. {b['text'] or ''} What to answer?", {"yes": "Yes", "no": "No"})
                self.say(f"  {self.who}: {b['asks']}? {pick} ({conf:.2f})")
                v = self.act({"action": "battle", "do": pick})
            elif b["menu"] == "party" and want and b["me"] and b["me"]["hp"]:
                pid, want = want, None
                v = self.act({"action": "battle", "do": "send", "pid": pid})
            elif b["menu"] == "party":
                fainted, want = True, None
                done.append("a Pokemon fainted")
                self.bury(team, foe_name)
                options = {f"send {m['pid']}": self.about(m) for m in self.able(team)}
                if not options:
                    self.say("no Pokemon left that may fight")
                    return bool(nuz)
                pick, conf = self.choose({**self.sides(b), **({"battle_plan": plan} if plan else {})},
                                         "The player's Pokemon fainted. Which one goes next against this rival?", options, about="send")
                self.say(f"  {self.who}: next ({conf:.2f})   {options[pick]}")
                v = self.act({"action": "battle", "do": "send", "pid": pick[5:]})
            else:
                me, foe = b["me"], b["foe"]
                if not started:
                    started = True
                    new = foe["species"] not in have
                    wild = b["against"] != "trainer"
                    allowed = wild and (nuz.may_catch(self.place, foe["species"], have, b["balls"]) if nuz else new or len(v["party"]) < 2)
                    self.note("battle", f"{b['against']}: {me['species']} L{me['level']} against {foe['species']} L{foe['level']}"
                              + ((" (the one Pokemon to catch in this area)" if nuz else " (not caught yet)" if new else "") if allowed else ""))
                changed = mine not in (None, me["pid"])
                if changed or hp is None:
                    worst = 0
                elif me["hp"] < hp:
                    worst = max(worst, round(100 * (hp - me["hp"]) / me["max_hp"]))
                mine, hp = me["pid"], me["hp"]
                catch = bool(allowed and b["balls"])
                options, state, ask = self.battle_options(b, catch), {**self.sides(b), "goal": self.local[0]["goal"] if self.local else self.mission}, CATCH if catch else WIN
                if worst:
                    state["hardest_hit_taken"] = f"{worst}% of the player's full HP"
                if nuz:
                    changes = {f"switch {m['pid']}": f"Change to {self.about(m)}. The rival attacks it as it comes in" for m in self.able(team, me["pid"])}
                    if me["pid"] in nuz.dead:
                        if not changes and not b["can_run"]:
                            nuz.over = "no living Pokemon left"
                            return True
                        options = changes or {"run": "Run away"}
                    options = {**options, **changes}
                    weak = me["hp"] < .35 * me["max_hp"] and not low
                    low = low or weak
                    why = ("a hard battle starts" if plan is None and (not wild or catch or foe["level"] >= me["level"] - 1 or me["hp"] < me["max_hp"] / 2)
                           else "another Pokemon of yours is fighting now" if plan and changed else "your Pokemon is low on HP" if weak else None)
                    if why and len(options) > 1 and plans < 6:
                        new_plan, plans = self.battle_plan(b, options, why, done, catch), plans + 1
                        plan, done = new_plan or plan, [] if new_plan else done
                    if plan:
                        pct = lambda m: f"{m['species']} {m['hp']}/{m['max_hp']} HP ({round(100 * m['hp'] / m['max_hp'])}%), status {m['status']}"      # noqa: E731
                        state, ask = {"battle_plan": plan, "done_so_far": done or "nothing yet", "now": f"{pct(me)} against {pct(foe)}",
                                      "hardest_hit_taken": f"{worst}% of its full HP"}, PLAN
                    else:
                        ask += NUZ
                pick, conf = self.choose(state, ask, options, about="move") if len(options) > 1 else (next(iter(options)), 1.0)
                self.say(f"  {self.who}: {pick} ({conf:.2f})   {me['species']} {me['hp']}/{me['max_hp']}  {foe['species']} {foe['hp']}/{foe['max_hp']}")
                do, _, arg = pick.partition(" ")
                done.append({"ball": "threw a ball: it missed", "run": "tried to run: it failed", "switch": f"changed from {me['species']} to another", "heal": "healed with an item"}.get(do)
                            or next((m["name"] for m in me["moves"] if str(m["slot"]) == arg), pick))
                v = self.act({"action": "battle", "do": do, **({"pid": arg} if do == "switch" else {"item": int(arg), "pid": me["pid"]} if do == "heal" else {"slot": int(arg)} if arg else {})})
            r = v["last_result"] or {}
            for t in r.get("said") or []:
                heard.append(" ".join(t.split()))
                if not t.startswith("What will"):
                    self.say("     " + t.replace("\n", " "))
                    got = re.search(r"Gotcha!\s+(.+) was caught", t)
                    if got and not demo:
                        name = foe_name.rsplit(" L", 1)[0]
                        self.note("caught", name)
                        self.idle, self.replan = 0, f"{name} was caught"
                        if nuz:
                            nuz.caught(self.place, name)
                    lost = lost or bool(re.search(r"(black|whit)ed\s+out", t))
                    self.diary.add("battle_text", text=t.replace("\n", " "), battle=v["battle"] and self.sides(v["battle"]))
            if r.get("end") in ("over", "app_opened"):
                p = v["party"][0] if v["party"] else None
                self.note("battle ended", f"{p['species']} L{p['level']} has {p['hp']}/{p['max_hp']} HP" if p else "")
                if nuz:
                    nuz.battle_over()
                self.bury([{**m, "hp": 0} for m in team] if lost else v["party"], foe_name)      # after a defeat the game heals them at once
                if lost:
                    self.marks.defeat(foe_name or "?", place=self.place)
                if nuz and lost:
                    nuz.over = f"lost the battle against {foe_name}"
                if lost or fainted or p and p["hp"] < p["max_hp"] / 2:       # an easy win changes nothing in the plan
                    self.replan = self.replan or ("the battle was lost" if lost else "a Pokemon fainted" if fainted else "the first Pokemon is low on HP after a battle")
                return True
            if r.get("end") in ("stuck", "timeout", "no_menu"):
                self.say(f"battle control lost: {r}")
                return False
        return True

    def new_move(self, b, team, text):
        """Which of its four moves a Pokemon forgets for a new one: "forget <slot>", or "no" to stay as it is."""
        who, name = (re.findall(r"([^.!?]+?) wants to learn the move (.+?)\.", text) or [("", "")])[-1]
        mon = next((m for m in team if m["species"].lower() == who.strip().lower()), None) or next((m for m in team if b["me"] and m["pid"] == b["me"]["pid"]), None)

        def about(n):
            try:
                m = json.loads(get("/move?name=" + quote(n)))
            except Exception:
                return n
            return f"{n}: {m['type']} " + (f"{m['kind']} attack, power {m['power']}, accuracy {m.get('accuracy') or 'sure'}" if m.get("power") else "status move, does no damage")
        if not mon or not name or len(mon["moves"]) < 4:
            return "no"
        types = b["me"]["types"] if b["me"] and b["me"]["pid"] == mon["pid"] else "unknown"
        options = {"no": f"Keep the four moves and do not learn {about(name)}", **{f"forget {i}": f"Forget {about(m['name'])}" for i, m in enumerate(mon["moves"])}}
        pick, conf = self.choose({"pokemon": mon["species"], "types": types, "level": mon["level"], "new_move": about(name)},
                                 f"{mon['species']} can learn {name} but only knows four moves at a time. What should it do? Strong attacks, best of its own type or of "
                                 "types it does not cover yet, win battles. Weak, repeated or status moves matter less.", options, about="new move")
        self.say(f"  {self.who}: {name}? ({conf:.2f})   {options[pick]}")
        self.note("new move", f"{mon['species']}: {options[pick]}" if pick == "no" else f"{mon['species']} forgets {mon['moves'][int(pick[7:])]['name']} for {name}")
        return pick

    def living_first(self, v):
        """The game sends the first Pokemon out, so a dead one must not be there."""
        party = v["party"]
        if not self.nuz or len(party) < 2 or self.able(party[:1]) or party[0]["pid"] in self.stuck_leads:
            return False
        best = max(self.able(party), key=lambda m: (m["level"], m["hp"]), default=None)
        if not best:
            return False
        r = self.act({"action": "lead", "pid": best["pid"]})["last_result"] or {}
        if not r.get("ok"):
            self.stuck_leads.add(party[0]["pid"])
        self.note("party", f"{best['species']} goes first now" if r.get("ok") else f"could not change who goes first: {r.get('end')}")
        return True

    def teach_hidden(self, v):
        """An HM that nobody knows yet: the fast player says who learns it, the code goes through the menus."""
        for h in v.get("hidden") or []:
            able = {m["pid"]: m for m in h["can_learn"] if m["free"] > 0}
            if h["known_by"] or self.lessons.get(h["item"], 0) > 1 or not able:
                continue
            self.lessons[h["item"]] = self.lessons.get(h["item"], 0) + 1
            pick, _ = self.choose({"party": [self.about(m) for m in v["party"]], "hidden_move": f"{h['move']}: {HIDDEN_USE.get(h['move'], '')}. It cannot be forgotten later."},
                                  f"Who should learn {h['move']}? Better one that is not needed for fighting, so the fighters keep room for strong moves.",
                                  {p: f"{m['species']} level {m['level']}, {m['free']} free places for moves" for p, m in able.items()}, about="teach")
            r = self.act({"action": "teach", "item": h["item"], "pid": pick})["last_result"] or {}
            if not r.get("ok"):
                self.note("failed", f"teaching {h['move']} to {able[pick]['species']}: {r.get('end')}")
                return True
            self.note("taught", f"{able[pick]['species']} knows {h['move']} now: it {HIDDEN_USE.get(h['move'], 'works outside battle')}")
            self.marks.add("taught", f"{h['move']} to {able[pick]['species']}", place=getattr(self, "place", None))
            for t in self.tried.values():                  # what was closed may be open with it
                t["n"], t["stale"] = 0, False
            self.replan = f"{able[pick]['species']} learned {h['move']}"
            return True
        return False

    def enough(self):
        """Why the session must stop now, or None."""
        if self.nuz and self.nuz.over:
            return f"NUZLOCKE OVER: {self.nuz.over}"
        if self.game_minutes and self.played > self.game_minutes * 3600:
            return f"{self.game_minutes} minutes of game time are up"
        if self.usd and self.meter.total()["usd"] > self.usd:
            return f"the budget of ${self.usd} is spent"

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
        me = b["me"]
        for h in sorted(b.get("heals") or [], key=lambda h: h["restores"])[:3]:
            if me["hp"] and me["max_hp"] - me["hp"] >= min(h["restores"], .4 * me["max_hp"]):
                out[f"heal {h['id']}"] = (f"Use a {h['name']} ({h['count']} left): {me['species']} goes from {me['hp']}/{me['max_hp']} to "
                                          f"{min(me['max_hp'], me['hp'] + h['restores'])}/{me['max_hp']} HP. The rival attacks meanwhile")
        if b["can_run"]:
            out["run"] = "Run away from the wild Pokemon"
        return out or {"move 0": "Struggle"}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mission")
    ap.add_argument("--until", help="stop when true: party:<n>, map:<name>, seen:<n>, caught:<n>, balls:<n>, badges:<n> or champion")
    ap.add_argument("--steps", type=int, default=60)
    ap.add_argument("--seconds", type=int, default=600)
    ap.add_argument("--state", default="logs/agent_state.json", help="where the plan and journal are kept")
    ap.add_argument("--resume", action="store_true", help="go on with the saved plan and journal")
    ap.add_argument("--record", metavar="NAME", help="film the game and keep a diary in logs/rec/NAME")
    ap.add_argument("--from", dest="start", default="?", help="name of the saved game, for the benchmark file")
    ap.add_argument("--nuzlocke", action="store_true", help="fainted is dead, one catch per area, and a battle plan for the hard battles")
    ap.add_argument("--game-minutes", type=float, help="stop after so much time inside the game, without the time that models think")
    ap.add_argument("--usd", type=float, help="stop when the calls cost this much at list price")
    a = ap.parse_args()
    a.mission = a.mission or ("Get as far as possible in the story, towards the Pokemon League, without losing Pokemon" if a.nuzlocke else "Become the Pokemon League Champion")
    os.makedirs("logs", exist_ok=True)
    log = open("logs/agent.log", "a")

    def say(s):
        print(s, flush=True)
        log.write(s + "\n")
        log.flush()
    try:
        folder = a.record and f"logs/rec/{a.record}"
        agent = Agent(a.mission, None if a.until == "-" else a.until, say=say, diary=Diary(folder), nuz=Nuzlocke() if a.nuzlocke else None, game_minutes=a.game_minutes, usd=a.usd)
        agent.keep = a.state
        if a.resume and os.path.exists(a.state):
            agent.load(a.state)
        if os.environ.get("RUN_TOTAL"):              # the stream went back to an older save: what was lost still counts
            agent.before = {**agent.before, **json.loads(os.environ["RUN_TOTAL"])}
        agent.marks = Landmarks(os.environ.get("LANDMARKS"), agent.totals, {"fast": agent.jev.model, "big": BIG, "light": LIGHT})
        if folder:
            cmd({"action": "film", "folder": folder})
        agent.diary.add("start", mission=a.mission, until=a.until, fast=agent.jev.model, big=BIG, light=LIGHT, battle=BATTLE if a.nuzlocke else None, resumed=bool(agent.big), goal=agent.big, goals=agent.local, run=agent.before)
        t0, frame0 = time.time(), json.loads(get("/ping"))["frame"]
        try:
            ok = agent.run(a.steps, a.seconds)
            v, planners = agent.view(), {**agent.big_llm.used, **agent.light_llm.used, **agent.battle_llm.used}
            models = {m.split("|")[0] for m in (BIG, LIGHT, BATTLE)}
            with open("logs/benchmark.jsonl", "a") as f:
                f.write(json.dumps({"name": a.record, "t": round(t0), "from": a.start, "until": a.until, "limit": a.seconds, "reached": ok, "fast": agent.jev.model, "played": agent.played, "run": agent.totals(), "big": BIG.split("|")[0],
                                    "light": LIGHT.split("|")[0], "mixed": not set(planners) <= models, "ended": agent.ended,
                                    "nuzlocke": agent.nuz and {**agent.nuz.score(v["party"], v.get("trainer")), "model": BATTLE.split("|")[0], "game_minutes": a.game_minutes, "played_minutes": round(agent.played / 3600, 1)},
                                    "seconds": round(time.time() - t0, 1), "game_frames": v["frame"] - frame0, "stats": agent.stats,
                                    "pokedex": v.get("pokedex"), "party": v["party"], "cost": agent.meter.total(), "models": agent.meter.table()}) + "\n")
            if agent.nuz:
                say(f"nuzlocke: {json.dumps(agent.nuz.score(v['party'], v.get('trainer')), ensure_ascii=False)}")
            say(f"cost: {agent.meter.total()}")
            agent.diary.add("end", cost=agent.meter.total(), models=agent.meter.table(), reached=ok, stats=agent.stats, planners={**agent.big_llm.used, **agent.light_llm.used})
        finally:
            if agent.big:
                agent.save(a.state)                  # with the timesteps of the last action
            if folder:
                say(f"film: {cmd({'action': 'film', 'stop': True}, timeout=60).get('film')}")
        say(f"planners: big goal {agent.big_llm.used}, local goals {agent.light_llm.used}")
        sys.exit(0 if ok else 1)
    except (LLMError, jev.JeVError) as e:
        say(f"stopped: {e}")
        sys.exit(2)


if __name__ == "__main__":
    main()
