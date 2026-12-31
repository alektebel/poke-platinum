from brain.nuzlocke import Nuzlocke, area
from bridge import actions
from bridge.actions import Lead, grid_to


def mon(pid, hp=20, species="Starly", level=5):
    return {"pid": pid, "species": species, "level": level, "hp": hp, "max_hp": 20}


def test_rooms_and_floors_belong_to_their_area():
    assert [area(m) for m in ("Route 202", "Oreburgh Gate 1F", "Jubilife City Mart", "Mt Coronet 2F", "Valley Windworks Outside", None)] == \
        ["Route 202", "Oreburgh Gate", "Jubilife City", "Mt Coronet", "Valley Windworks", "?"]


def test_only_the_first_wild_pokemon_of_an_area():
    n = Nuzlocke()
    assert not n.may_catch("Route 202", "Bidoof", set(), {})                      # no balls yet: the area is not used up
    assert not n.may_catch("Route 202", "Starly", {"Starly"}, {"Poke Ball": 5})   # already have one: does not count
    assert n.may_catch("Route 202", "Bidoof", set(), {"Poke Ball": 5})
    assert not n.may_catch("Route 202", "Shinx", set(), {"Poke Ball": 5})
    assert n.may_catch("Route 203", "Shinx", set(), {"Poke Ball": 5})
    n.caught("Route 203", "Shinx")
    assert "Route 202" not in n.facts([]).split("AREAS USED UP")[1]                # still in that battle: it may be caught
    n.battle_over()
    assert n.areas == {"Route 202": "Bidoof: not caught, lost", "Route 203": "Shinx: caught"} and "Route 202 (Bidoof" in n.facts([])


def test_dead_stays_dead_after_healing_and_the_run_ends():
    n = Nuzlocke()
    assert [m["pid"] for m in n.bury([mon("a", 0), mon("b")], "Route 203", "Zubat L4")] == ["a"]
    healed = [mon("a"), mon("b")]
    assert n.bury(healed, "Jubilife City", "?") == [] and [m["pid"] for m in n.living(healed)] == ["b"] and not n.over
    n.bury([mon("a"), mon("b", 0)], "Route 203", "Kadabra L9")
    assert n.over and n.living(healed) == []


def test_progress_and_reload():
    n = Nuzlocke()
    for m in ("Route 202", "Jubilife City", "Route 201", "Route 203", "Route 202"):
        n.visit(m)
    m = Nuzlocke()
    m.load(n.dump())
    s = m.score([mon("a")], {"badges": 1})
    assert (s["progress"], s["furthest"], s["badges"], s["over"]) == (3, "Route 203", 1, None)


def test_moving_over_the_party_grid():
    def path(at, want):
        out = []
        while not out or out[-1] != "A":
            k = grid_to(at, want)
            out.append(k)
            at = 0 if at > 5 else at + {"UP": -2, "DOWN": 2, "LEFT": -1, "RIGHT": 1, "A": 0}[k]
            assert len(out) < 9
        return out
    assert path(0, 3) == ["DOWN", "RIGHT", "A"] and path(5, 0) == ["LEFT", "UP", "UP", "A"] and path(7, 4) == ["DOWN", "DOWN", "DOWN", "A"]


def test_lead_goes_through_the_menus_and_out(monkeypatch):
    class Game:
        party_, where, at, cur, moved = [{"pid": "a", "species": "Turtwig"}, {"pid": "b", "species": "Shinx"}], "field", 0, 0, 0
        fs = 0x1000

    class Fake:
        torn = False
        fs = Game.fs

        def __init__(self, read): pass
        def party(self): return Game.party_
        def app(self): return {"state": {"list": 1, "menu": 2, "target": 28}[Game.where], "data": 0} if Game.where in ("list", "menu", "target") else None
        def _u32(self, a): return 0 if Game.where == "field" else 0x2000
        def _ok(self, p): return p != 0
        def read(self, a, n): return bytes([Game.at])
        def menu(self, p, bg=None): return {"options": ["POKéDEX", "POKéMON", "EXIT"] if Game.where == "start" else ["SUMMARY", "SWITCH", "CANCEL"], "cursor": Game.cur}

    class App:
        class sensor: _read = None
        keys = []
        def release_all(self): pass
        def hold(self, ks):
            k = ks[0]
            self.keys.append(k)
            if k == "X": Game.where, Game.cur = "start", 0
            elif k in ("DOWN", "UP") and Game.where in ("start", "menu"): Game.cur += 1 if k == "DOWN" else -1
            elif k in ("RIGHT", "LEFT"): Game.at += 1 if k == "RIGHT" else -1
            elif k == "B": Game.where = {"list": "start", "start": "field", "menu": "list"}[Game.where]
            elif Game.where == "start": Game.where = "list"
            elif Game.where == "list": Game.where, Game.cur = "menu", 0
            elif Game.where == "menu": Game.where = "target"
            elif Game.where == "target": Game.where, Game.party_ = "list", Game.party_[::-1]

    monkeypatch.setattr(actions, "Story", Fake)
    c, app = Lead({"pid": "b"}), App()
    monkeypatch.setattr(c, "end", lambda app, ok, end, **k: setattr(c, "result", {"ok": ok, "end": end, **k}) or True)
    for app.frame in range(3000):
        if c.step(app):
            break
    assert c.result == {"ok": True, "end": "first", "species": "Shinx"}
    assert app.keys == ["X", "DOWN", "A", "RIGHT", "A", "DOWN", "A", "LEFT", "A", "B", "B"]


def test_a_battle_follows_the_rules_and_shows_jev_what_was_done():
    import time
    from collections import namedtuple
    from brain.agent import PLAN, Agent
    A = namedtuple("A", "choice confidence probabilities")
    move = {"slot": 0, "name": "Tackle", "pp": 9, "type": "normal", "kind": "physical", "power": 35, "effect": 1, "takes": [20, 30]}
    full = lambda pid, sp, hp: {**mon(pid, hp, sp), "moves": [move], "types": ["Normal"], "status": "ok", "changed_stats": {}, "stats": {}}      # noqa: E731
    team = lambda hp: [full("a", "Turtwig", hp), full("b", "Shinx", 20)]                                     # noqa: E731

    def turn(menu, hp, me=0, **k):
        t = team(hp)
        return {"battle": {"against": "wild Pokemon", "double": False, "text": "", "menu": menu, "asks": None, "can_run": True, "team": t, "me": t[me],
                           "balls": [{"slot": 0, "name": "Poke Ball", "count": 5, "chance": .5}], "foe": full("z", "Bidoof", 16)}, "party": t, "last_result": {}, **k}
    after = turn("command", 0)["party"]
    script = [turn("command", 15), turn("party", 0), turn("command", 0, me=1), {"battle": None, "party": after, "last_result": {"end": "over", "said": ["Gotcha!\nBidoof was caught!"]}}]
    asked, acts = [], []

    class Jev:
        def ask(self, state, q):
            options = list(q["pick"]["criteria"])
            asked.append((state, q["pick"]["instructions"], options))
            return {"pick": A(["move 0", "send b", "ball 0"][len(asked) - 1], 1.0, {})}

    class Planner:
        used, last = {}, {}
        def ask(self, system, user, check):
            assert "CATCHING: ALLOWED" in user and "USED UP, nothing more can be caught there: none" in user
            return check({"plan": "Tackle once, then a ball"})

    a = Agent("m", None, fast=Jev(), say=lambda s: None, nuz=Nuzlocke(), tactics=Planner())
    a.act = lambda body: acts.append(body) or script[len(acts)]
    a.until_t, a.place = time.time() + 9, "Route 202"
    assert a.battle({**script[0], "pokedex": {"have": ["Turtwig"]}})
    assert acts == [{"action": "battle", "do": "move", "slot": 0}, {"action": "battle", "do": "send", "pid": "b"}, {"action": "battle", "do": "ball", "slot": 0}]
    assert asked[0][1] == PLAN and "switch b" in asked[0][2] and asked[1][2] == ["send b"]
    assert "switch a" not in asked[2][2]                                    # the dead one is never offered
    assert list(a.nuz.dead) == ["a"] and a.nuz.areas == {"Route 202": "Bidoof: caught"} and not a.nuz.over


def test_change_before_the_next_rival_never_offers_the_one_already_out():
    import time
    from collections import namedtuple
    from brain.agent import Agent
    A = namedtuple("A", "choice confidence probabilities")
    full = lambda pid, sp: {**mon(pid, 20, sp), "moves": [], "types": ["Normal"], "status": "ok", "changed_stats": {}, "stats": {}}      # noqa: E731
    t = [full("a", "Turtwig"), full("b", "Shinx")]
    turn = lambda menu, asks=None: {"battle": {"against": "trainer", "text": "RIVAL is about to send in CHIMCHAR.", "menu": menu, "asks": asks, "can_run": False, "team": t,     # noqa: E731
                                               "me": t[0], "foe": full("z", "Starly"), "balls": []}, "party": t, "last_result": {}}
    over = {"battle": None, "party": t, "last_result": {"end": "over"}}
    for pick, first, script, want in (("send b", "yes_no", [turn("party"), over], [{"do": "yes"}, {"do": "send", "pid": "b"}]),
                                      ("no", "yes_no", [over], [{"do": "no"}]),
                                      ("no", "party", [over], [{"do": "no"}])):                      # a game saved inside the party screen
        acts, asked = [], []

        class Jev:
            def ask(self, state, q):
                asked.append(list(q["pick"]["criteria"]))
                return {"pick": A(pick, 1.0, {})}
        a = Agent("m", None, fast=Jev(), say=lambda s: None)
        a.act = lambda body: acts.append({k: x for k, x in body.items() if k != "action"}) or script[len(acts) - 1]
        a.until_t = time.time() + 9
        assert a.battle(turn(first, "change Pokemon" if first == "yes_no" else None)) and acts == want and asked == [["no", "send b"]]
