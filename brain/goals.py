"""Goals the code can check, so no model decides by itself that something is finished."""
import re

from bridge.world import NAMES

MAPS = {v.lower(): v for v in NAMES["maps"].values()}
ITEMS = {v.lower().replace("é", "e"): v for v in NAMES["items"].values()}
OUTSIDE = sorted({m for m in MAPS.values() if re.fullmatch(r"(Route \d+|[A-Z]\w+ (Town|City)|Lake \w+|Verity Lakefront|Eterna Forest|Oreburgh (Gate|Mine)|Mt Coronet|Victory Road|Pokemon League)", m)},
                 key=lambda m: (m.split()[0] == "Route", int(m.split()[1]) if m.startswith("Route ") else 0, m))


def near_names(name, n=5):
    words = set(re.findall(r"[a-z]+", name.lower())) - {"the", "of", "s"}
    ranked = sorted(MAPS.values(), key=lambda m: -len(words & set(re.findall(r"[a-z]+", m.lower()))))
    return [m for m in ranked[:n] if words & set(re.findall(r"[a-z]+", m.lower()))]


CHECKS = """"done" must be exactly one of:
- {"type": "map", "map": "<exact map name>"}  the player is in that map
- {"type": "party", "at_least": <n>}  the party has at least n Pokemon
- {"type": "talked", "to": "<words from a person's or object's description on this map>"}
- {"type": "heard", "text": "<one word or short phrase that the dialog will contain>"}
- {"type": "healed"}  the whole party has full HP
- {"type": "caught", "at_least": <n>}  the Pokedex has at least n species caught, over the whole game
- {"type": "balls", "at_least": <n>}  the bag has at least n balls
- {"type": "item", "item": "<exact item name>", "at_least": <n>}  the bag has at least n of that item"""


def clean_check(d):
    t = (d or {}).get("type")
    if t == "map":
        name = MAPS.get(str(d.get("map", "")).strip().lower())
        if not name:
            raise ValueError(f"unknown map {d.get('map')!r}; real names: {near_names(str(d.get('map', '')))}")
        return {"type": t, "map": name}
    if t == "party":
        return {"type": t, "at_least": max(1, min(6, int(d.get("at_least", 1))))}
    if t in ("caught", "balls"):
        return {"type": t, "at_least": max(1, min(493 if t == "caught" else 999, int(d.get("at_least", 1))))}
    if t == "talked" and str(d.get("to", "")).strip():
        return {"type": t, "to": str(d["to"]).strip()}
    if t == "heard" and str(d.get("text", "")).strip():
        return {"type": t, "text": str(d["text"]).strip()}
    if t == "healed":
        return {"type": t}
    if t == "item":
        name = ITEMS.get(str(d.get("item", "")).strip().lower().replace("é", "e"))
        if not name:
            raise ValueError(f"unknown item {d.get('item')!r}")
        return {"type": t, "item": name, "at_least": max(1, min(99, int(d.get("at_least", 1))))}
    raise ValueError(f"unknown check {d!r}")


def clean_goal(d):
    if not isinstance(d, dict) or not str(d.get("goal", "")).strip():
        raise ValueError('each goal needs "goal" text and "done"')
    return {"goal": str(d["goal"]).strip()[:300], "why": str(d.get("why", ""))[:300], "done": clean_check(d.get("done"))}


def is_done(check, view, since):
    """`since`: what happened after the goal was set: {"talked": [...], "heard": [...]}."""
    t = check["type"]
    f, party = view.get("field"), view.get("party") or []
    if t == "map":
        return bool(f) and f["map"]["name"] == check["map"]
    if t == "party":
        return len(party) >= check["at_least"]
    if t == "caught":
        return bool(view.get("pokedex")) and view["pokedex"]["caught"] >= check["at_least"]
    if t == "balls":
        return sum(((view.get("bag") or {}).get("balls") or {}).values()) >= check["at_least"]
    if t == "item":
        return sum((p or {}).get(check["item"], 0) for p in (view.get("bag") or {}).values()) >= check["at_least"]
    if t == "talked":
        return any(check["to"].lower() in x.lower() or x.lower() in check["to"].lower() for x in since["talked"])
    if t == "heard":
        return any(check["text"].lower() in x.lower() for x in since["heard"])
    if t == "healed":
        return bool(party) and all(m["hp"] == m["max_hp"] for m in party)
    return False
