import struct

import pytest

from brain.agent import Agent
from brain.goals import clean_check, is_done
from bridge.actions import pacing
from bridge.battle import BAG, BALLS_POCKET, CLOSE, HP_POCKET, ITEMS, NO, PARTY, SHIFT, USE, catch_chance, damage
from bridge.story import POCKETS, pocket
from bridge.world import DIRS, GRASS
from tests.test_controllers import play


def test_throwing_a_ball_goes_through_the_bag(monkeypatch):
    steps = [("command", 1, "What?"), (None, 0, "What?", "bag"), (None, 0, "What?", "pocket"), (None, 0, "What?", "use"), (None, 0, "What?", "busy")]

    def game(app):
        n = len(app.touched)
        if n < 4:
            return steps[n]
        return (None, 0, "JEV used one Ball!") if len(app.held) < 3 else ("command", 1, "What?")
    app, r = play(monkeypatch, {"do": "ball", "slot": 2}, game)
    assert app.touched == [BAG, BALLS_POCKET, ITEMS[2], USE] and r["end"] == "your_turn" and "JEV used one Ball!" in r["said"]


def test_after_a_catch_the_page_closes_with_a_and_no_nickname_is_given(monkeypatch):
    def game(app):
        if len(app.held) < 3:
            return None, 0, "Gotcha! BIDOOF was caught!" if not app.held else "BIDOOF's data was added to the Pokedex."
        return ("yes_no", 13, "Would you like to give a nickname to it?") if not app.touched else None
    app, r = play(monkeypatch, {"do": "none"}, game)
    assert set(app.held) == {"A"} and app.touched == [NO] and r["end"] == "over"


def test_the_next_pokemon_is_asked_for_and_sent(monkeypatch):
    app, r = play(monkeypatch, {"do": "none"}, lambda a: (None, 0, "", "party"))
    assert r["end"] == "your_turn" and r["menu"] == "party" and not app.touched
    app, r = play(monkeypatch, {"do": "send", "pid": "bb"}, lambda a: [(None, 0, "", "party"), (None, 0, "", "shift"), ("command", 1, "What?")][len(a.touched)])
    assert app.touched == [PARTY[1], SHIFT] and r["end"] == "your_turn"


def test_a_bag_left_open_is_closed(monkeypatch):
    app, r = play(monkeypatch, {"do": "none"}, lambda a: (None, 0, "", "pocket") if not a.touched else ("command", 1, "What?"))
    assert app.touched == [CLOSE] and r["end"] == "your_turn"


def test_catch_chance():
    assert catch_chance(255, 18, 18) == pytest.approx(1 / 3, abs=.01)           # easy species, full HP, Poke Ball
    assert catch_chance(255, 1, 18) > .999 and catch_chance(3, 100, 100, ball=255) == 1
    assert catch_chance(45, 9, 18) < catch_chance(45, 2, 18) < catch_chance(45, 2, 18, "asleep")
    assert catch_chance(3, 300, 300) < .02


def test_damage_range():
    lo, hi = damage(7, 35, 14, 10, 1)
    assert 1 <= lo <= hi <= 8 and damage(50, 80, 100, 100, 2)[1] > damage(50, 80, 100, 100, 1)[1]


def test_pocket():
    raw = struct.pack("<30H", 4, 5, 0, 0, 3, 2, *[0] * 24)
    assert [(i["slot"], i["name"], i["count"]) for i in pocket(raw)] == [(0, "Poke Ball", 5), (2, "Great Ball", 2)]
    assert POCKETS["battle_items"][0] + POCKETS["battle_items"][1] == 476


def battle(hp=12, takes=(20, 30)):
    move = {"slot": 0, "name": "Tackle", "type": "Normal", "kind": "physical", "power": 35, "effect": 1.0, "pp": 3, "takes": list(takes), "then_catch": .7}
    return {"me": {"moves": [move]}, "foe": {"species": "Starly", "hp": hp, "max_hp": 20}, "can_run": True, "balls": [{"slot": 0, "name": "Poke Ball", "count": 5, "chance": .48}]}


def test_options_when_catching():
    o = Agent.battle_options(battle(), True)
    assert list(o) == ["ball 0", "move 0", "run"] and "48% chance" in o["ball 0"] and "leaving about 35%" in o["move 0"] and "then a ball has 70% chance" in o["move 0"]
    assert "may make it faint" in Agent.battle_options(battle(5), True)["move 0"] and ": makes it faint" in Agent.battle_options(battle(2), True)["move 0"]
    assert "ball 0" not in Agent.battle_options(battle())


def test_goals_about_catching():
    v = {"pokedex": {"seen": 5, "caught": 2}, "bag": {"balls": {"Poke Ball": 3}}, "party": []}
    since = {"talked": [], "heard": []}
    assert is_done(clean_check({"type": "caught", "at_least": 2}), v, since) and not is_done(clean_check({"type": "caught", "at_least": 3}), v, since)
    assert is_done(clean_check({"type": "balls", "at_least": 3}), v, since) and not is_done(clean_check({"type": "balls", "at_least": 1}), {}, since)


class Ground:
    map_id = 1

    def __init__(self, rows):
        self.rows = rows

    def attr(self, x, z):
        return min(GRASS) if self.rows[z][x] == "g" else 0

    def header(self, x, z):
        return 1

    def step(self, x, z, d):
        n = x + DIRS[d][0], z + DIRS[d][1]
        return n if 0 <= n[1] < len(self.rows) and 0 <= n[0] < len(self.rows[0]) and self.rows[n[1]][n[0]] != "#" else None


def test_pacing_prefers_two_tiles_of_grass():
    w = Ground(["g.#", "..g", "..g"])
    seen = {(x, z): (x + z, None, None) for z in range(3) for x in range(3) if w.rows[z][x] != "#"}
    assert pacing(w, seen)[0] == (2, 1) and pacing(w, seen)[2] == (2, 2)
    w = Ground(["g.", ".."])
    assert pacing(w, {(0, 0): (0, None, None), (1, 0): (1, None, None)}) == ((0, 0), "right", (1, 0))
    assert pacing(Ground([".."]), {(0, 0): (0, None, None), (1, 0): (1, None, None)}) is None


def test_no_in_the_party_screen_closes_it_and_reads_on(monkeypatch):
    app, r = play(monkeypatch, {"do": "no"}, lambda a: [(None, 0, "", "party"), ("command", 1, "RIVAL sent out CHIMCHAR!")][min(len(a.touched), 1)])
    assert app.touched == [CLOSE] and r["ok"] and r["end"] == "your_turn"


def test_a_potion_goes_through_the_hp_pocket_to_the_right_pokemon(monkeypatch):
    steps = [("command", 1, "What?"), (None, 0, "", "bag"), (None, 0, "", "pocket"), (None, 0, "", "use"), (None, 0, "", "party"), ("command", 1, "TURTWIG had its HP restored.")]
    app, r = play(monkeypatch, {"do": "heal", "item": 17, "pid": "bb"}, lambda a: steps[min(len(a.touched), 5)])
    assert app.touched == [BAG, HP_POCKET, ITEMS[1], USE, PARTY[1]] and r["ok"] and r["end"] == "your_turn"


def test_potions_are_offered_only_when_hp_is_missing():
    from brain.agent import Agent
    b = lambda hp: {"balls": [], "heals": [{"id": 17, "name": "Potion", "count": 3, "restores": 20}], "can_run": False, "foe": {"hp": 9, "max_hp": 9},      # noqa: E731
                    "me": {"species": "Turtwig", "hp": hp, "max_hp": 31, "moves": []}}
    assert "heal 17" not in Agent.battle_options(b(24)) and "from 9/31 to 29/31" in Agent.battle_options(b(9))["heal 17"]
