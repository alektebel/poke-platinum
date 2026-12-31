"""The rules of a Nuzlocke, kept by the code so that no model can bend them.

- A Pokemon that faints is dead: it never fights again, even after the Pokemon Center revives it.
- Only the first wild Pokemon of each area may be caught, from the moment there are balls. A species that is
  already caught does not count as the first one.
- The run is over when no living Pokemon is left, or when a battle is lost.
"""
import re

# the story's areas in order: how far a run got is the last one it reached
STORY = ("Route 202", "Jubilife City", "Route 203", "Oreburgh Gate", "Oreburgh City", "Oreburgh Mine", "Route 204", "Floaroma Town",
         "Valley Windworks", "Route 205", "Eterna Forest", "Eterna City", "Route 206", "Route 207", "Route 208", "Hearthome City", "Route 209",
         "Solaceon Town", "Route 210", "Route 215", "Veilstone City", "Route 214", "Pastoria City", "Celestic Town", "Canalave City",
         "Snowpoint City", "Sunyshore City", "Victory Road", "Pokemon League")
AREA = re.compile(r"Route \d+|Mt Coronet|Victory Road|Valley Windworks|Oreburgh (?:Gate|Mine)|Lake \w+|Verity Lakefront|Eterna Forest|Pokemon League|\w+ (?:Town|City)")
NOW = "in battle now, it may be caught"
RULES = ("NUZLOCKE RULES: a Pokemon that faints is dead for good; only the first wild Pokemon of each area can be caught; the run is over when no living "
         "Pokemon is left. The score is how far the run gets. So heal in time, train in safe places, and do not enter hard battles unprepared.")


def area(map_name):
    m = AREA.match(map_name or "")
    return m[0] if m else map_name or "?"


class Nuzlocke:
    def __init__(self):
        self.areas = {}             # area -> what became of its first wild Pokemon
        self.dead = {}              # pid -> {"species", "level", "area", "by"}
        self.reached = []           # areas of STORY, in the order they were reached
        self.over = None            # why the run ended

    def dump(self):
        return dict(self.__dict__)

    def load(self, d):
        self.__dict__.update(d or {})

    def visit(self, map_name):
        a = area(map_name)
        if a in STORY and a not in self.reached:
            self.reached.append(a)

    def may_catch(self, map_name, species, have, balls):
        """Called once when a wild battle starts: is this the Pokemon of this area?"""
        a = area(map_name)
        if a in self.areas or species in have or not balls:
            return False
        self.areas[a] = f"{species}: {NOW}"
        return True

    def battle_over(self):
        """The Pokemon of an area that was not caught in its battle is lost."""
        for a, x in self.areas.items():
            self.areas[a] = x.replace(NOW, "not caught, lost")

    def caught(self, map_name, species):
        self.areas[area(map_name)] = f"{species}: caught"

    def bury(self, team, map_name, by):
        """Marks the fainted ones; returns those that died now."""
        new = [m for m in team if not m["hp"] and m.get("pid") not in self.dead]
        for m in new:
            self.dead[m["pid"]] = {"species": m["species"], "level": m["level"], "area": area(map_name), "by": by}
        if team and not self.living(team):
            self.over = self.over or "no living Pokemon left"
        return new

    def living(self, team):
        return [m for m in team if m["hp"] and m.get("pid") not in self.dead]

    def progress(self):
        return max((STORY.index(a) + 1 for a in self.reached), default=0)

    def facts(self, party):
        living = [f"{m['species']} level {m['level']} ({m['hp']}/{m['max_hp']} HP)" for m in self.living(party)]
        return "\n".join((RULES, "ALIVE: " + (", ".join(living) or "none"),
                          "DEAD: " + (", ".join(f"{d['species']} level {d['level']} in {d['area']}" for d in self.dead.values()) or "none"),
                          "AREAS USED UP, nothing more can be caught there: " + (", ".join(f"{a} ({x})" for a, x in self.areas.items() if NOW not in x) or "none")))

    def score(self, party, trainer=None):
        n = self.progress()
        return {"progress": n, "furthest": STORY[n - 1] if n else None, "badges": (trainer or {}).get("badges", 0), "over": self.over,
                "deaths": list(self.dead.values()), "alive": [f"{m['species']} L{m['level']}" for m in self.living(party)], "areas": self.areas}
