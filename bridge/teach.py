"""Hidden moves: which machines are in the bag, who can learn them, and the walk through the menus to teach one.

Layout of the bag screen: BagController and BagContext of the game (applications/bag/defs.h, bag_context.h of the decompilation).
"""
import struct

from bridge.actions import PARTY_CURSOR, Reported, grid_to, step_to
from bridge.battle import SPECIES_DATA
from bridge.story import NAMES, Story, move

HIDDEN = {420: 15, 421: 19, 422: 57, 423: 70, 424: 432, 425: 249, 426: 127, 427: 431}      # item: move, HM01 to HM08
MACHINES = 3                                                                               # number of that pocket in the bag screen
BAG_SCREEN, BAG_CONTEXT, LEARNSET = 84, 0xC4, 0x1C
LIST, ACTION, RUNNING = 1, 4, 13                    # states of the bag screen: choose an item, USE or CANCEL, its messages
WHO = 21                                            # state of the party screen: "Teach which Pokemon?"
NUMBER = {name: int(i) for i, name in NAMES["species"].items()}


def can_learn(rom, species, item):
    d = rom.member(SPECIES_DATA, NUMBER.get(species, 0)) if rom else None
    bit = item - 328                                # TM01 is item 328 and bit 0; the HMs follow the 92 TMs
    return bool(d) and bool(struct.unpack_from("<4I", d, LEARNSET)[bit // 32] >> bit % 32 & 1)


def hidden_moves(story, rom):
    """[{"item", "move", "known_by", "can_learn"}] for each HM in the bag."""
    party, out = story.party(), []
    for i in (story.bag() or {}).get("machines", []):
        if i["id"] in HIDDEN:
            name = move(HIDDEN[i["id"]])
            out.append({"item": i["id"], "move": name, "known_by": [m["species"] for m in party if any(x["name"] == name for x in m["moves"])],
                        "can_learn": [{"pid": m["pid"], "species": m["species"], "level": m["level"], "free": 4 - len(m["moves"])} for m in party if can_learn(rom, m["species"], i["id"])]})
    return out


class Teach(Reported):
    """X, BAG, TMs & HMs, the machine, USE, the Pokemon, and out again: {"item", "pid"}. Only for one with a free place for the move."""
    name = "teach"

    def __init__(self, body):
        super().__init__(body)
        self.item, self.pid = int(body["item"]), str(body["pid"])
        self.cool, self.free, self.leave = 0, 0, False

    def step(self, app):
        self.ticks += 1
        if self.ticks > 7000:
            return self.end(app, False, "timeout")
        self.leave = self.leave or self.ticks > 4000                 # something is wrong: close the menus
        if self.cool:
            self.cool -= 1
            if self.cool == 14:
                app.release_all()
            return False
        s = Story(app.sensor._read)
        party = s.party()
        if s.torn:
            return False
        slot = next((i for i, m in enumerate(party) if m["pid"] == self.pid), None)
        what = move(HIDDEN.get(self.item, 0))
        knows = slot is not None and any(x["name"] == what for x in party[slot]["moves"])
        if self.ticks == 1 and (slot is None or self.item not in HIDDEN or len(party[slot]["moves"]) > 3 and not knows):
            return self.end(app, False, "cannot_learn")
        key = self.key(s, s.app(), slot, knows or self.leave or slot is None)
        if key == "done":
            self.free += 1
            return self.end(app, knows, "learned" if knows else "not_learned", move=what, species=party[slot]["species"] if slot is not None else None) if self.free > 30 else False
        self.free = 0
        if key:
            app.hold([key])
            self.cool = 20
        return False

    def key(self, s, a, slot, out):
        """The next key to press, "done", or None to wait."""
        if a and a["overlay"] == BAG_SCREEN:
            if a["state"] == LIST:
                return "B" if out else self.in_bag(s, s._u32(a["data"] + BAG_CONTEXT))
            return ("B" if out else "A") if a["state"] in (ACTION, RUNNING) else None
        if a:                                                        # the party screen
            return ("B" if out else grid_to(s.read(a["data"] + PARTY_CURSOR, 1)[0], slot)) if a["state"] == WHO else "B" if out else "A"
        t = s._u32(s.fs + 0x10)
        if not s._ok(t):
            return "done" if out else "X"
        env = s._u32(t + 12)
        m = s.menu(s._u32(env + 0x20)) if s._ok(env) else None
        if not m:
            return None
        want = next((i for i, o in enumerate(m["options"]) if o.upper() == "BAG"), None)
        return "B" if out or want is None else step_to(m["cursor"], want)

    def in_bag(self, s, c):
        if not s._ok(c):
            return None
        b = s.read(c, 101)
        at = 4 + 12 * b[100] if b[100] < 8 else 4
        cursor, scroll, kind = struct.unpack_from("<HHB", b, at + 4)
        if kind != MACHINES:
            return "RIGHT"
        slot = next((i["slot"] for i in s.bag()["machines"] if i["id"] == self.item), None)
        return "B" if slot is None else step_to(cursor + scroll - 1, slot)
