"""The benchmark of a whole game: timesteps that add up over sessions, hidden moves, and how the end is noticed."""
import json
import struct

import brain.agent as mod
from bridge.story import FLAGS_AT, GAME_COMPLETED, Story
from bridge.teach import HIDDEN, LIST, WHO, Teach, can_learn
from tests.test_agent import agent
from tools import live


def fresh():
    a = agent()
    a.big, a.local, a.journal, a.since, a.tried = None, [], [], {}, {}
    return a


def quiet(a):
    a.say, a.note, a.notes = lambda *x: None, lambda k, t: a.notes.append((k, t)), []
    a.diary = type("D", (), {"add": lambda self, kind, **k: a.notes.append((kind, k))})()
    return a


def test_timesteps_add_up_over_sessions(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "cmd", lambda *a, **k: None)
    f, a = str(tmp_path / "s.json"), fresh()
    a.played, a.stats, a.who = 1000, {"jev": 7}, "jev"
    a.save(f)
    b = fresh()
    b.load(f)
    b.played, b.stats, b.who = 500, {"jev": 3}, "juan"
    assert b.totals() == {"timesteps": 1500, "choices": 10, "usd": 0, "players": ["jev", "juan"]}
    b.save(f)
    c = fresh()
    c.load(f)
    assert c.totals()["timesteps"] == 1500 and agent().totals()["timesteps"] == 0      # and nothing is shared between agents


def test_an_action_that_never_ends_still_counts(monkeypatch):
    frames = iter([100, 100, 7300])
    monkeypatch.setattr(mod, "get", lambda path, **k: json.dumps({"frame": next(frames), "controller": "go_to"}))
    monkeypatch.setattr(mod, "cmd", lambda *a, **k: None)
    clock = iter([0, 1])
    monkeypatch.setattr(mod.time, "time", lambda: next(clock, 99))
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    a = quiet(agent())
    a.view = lambda: {}
    a.act({"action": "go_to"})
    assert a.played == 7200 and a.notes[-1][1]["total"] == 7200


def test_the_end_of_the_game_and_badges():
    a = agent()
    a.until = "champion"
    assert not a.finished({"trainer": {"badges": 8, "champion": False}}) and not a.finished({"trainer": None}) and a.finished({"trainer": {"badges": 8, "champion": True}})
    a.until = "badges:2"
    assert a.finished({"trainer": {"badges": 2}}) and not a.finished({"trainer": {"badges": 1}})


def test_the_story_flag_is_read_from_its_own_bit():
    s, on = Story.__new__(Story), bytearray(940)
    on[FLAGS_AT + GAME_COMPLETED // 8] = 1 << GAME_COMPLETED % 8
    s.entry, s.read = lambda i: (0, 948), lambda a, n: bytes(on[a:a + n])
    assert s.flag(GAME_COMPLETED) and not s.flag(GAME_COMPLETED - 1) and not s.flag(GAME_COMPLETED + 1)


def test_the_live_page_goes_on_counting_from_the_sessions_before(tmp_path):
    ev = [{"kind": "start", "mission": "m", "t": 0, "big": "claude:opus", "light": "claude:sonnet", "fast": "juan-14b", "run": {"timesteps": 1000, "choices": 5, "usd": 1.5}},
          {"kind": "action", "result": {"frames": 60}, "total": 1060}, {"kind": "choice", "n": 1, "about": "place", "pick": "A", "options": {"A": "x"}, "confidence": 1, "seconds": 1}]
    (tmp_path / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in ev))
    s = live.Session(str(tmp_path)).read()
    assert (s["timesteps"], s["choices"], s["usd"], s["models"]["fast"]) == (1060, 6, 1.5, "Juan 14B")
    assert live.model_name("jev-1") == "Jev"


class Rom:
    def member(self, name, i):
        bit = 425 - 328                                                    # HM06
        return bytes(28) + struct.pack("<4I", *[1 << bit % 32 if k == bit // 32 else 0 for k in range(4)])


def test_who_can_learn_comes_from_the_games_own_table():
    assert can_learn(Rom(), "Bidoof", 425) and not can_learn(Rom(), "Bidoof", 420) and set(HIDDEN) == set(range(420, 428))


def test_the_way_through_the_menus_and_out_again():
    t, s = Teach({"item": 425, "pid": "aa"}), Story.__new__(Story)
    pocket, at, party = [3], [2], [0]                                      # the bag opens on the TMs, on the second line; the party on the first
    ctx = lambda: bytes(4) + bytes(12 * pocket[0]) + struct.pack("<IHHBBH", 0, at[0], 0, pocket[0], 5, 0) + bytes(96 - 12 * pocket[0] - 12) + bytes([pocket[0]])      # noqa: E731
    s._ok, s._u32 = lambda p: bool(p), lambda p: 1
    s.read = lambda a, n: bytes([party[0]]) if n == 1 else ctx()
    s.bag = lambda: {"machines": [{"slot": 0, "id": 354}, {"slot": 1, "id": 403}, {"slot": 2, "id": 425}]}
    bag = lambda state: {"overlay": 84, "state": state, "data": 1000}      # noqa: E731
    assert t.key(s, bag(LIST), 2, False) == "DOWN"
    at[0] = 3
    assert t.key(s, bag(LIST), 2, False) == "A" and t.key(s, bag(4), 2, False) == "A" and t.key(s, bag(LIST), 2, True) == "B"
    pocket[0] = 0
    assert t.key(s, bag(LIST), 2, False) == "RIGHT"
    who = {"overlay": 0xFFFFFFFF, "state": WHO, "data": 1000}
    assert t.key(s, who, 2, False) == "DOWN" and t.key(s, who, 0, False) == "A" and t.key(s, who, 0, True) == "B"


def test_the_fast_player_says_who_learns_it_and_closed_ways_open_again():
    a, asked = quiet(agent()), {}
    a.lessons, a.replan, a.tried = {}, None, {(1, 2, 3): {"n": 3, "stale": True}}
    a.about = lambda m: m["species"]
    a.choose = lambda state, q, options, **k: (asked.update(options), ("bb", 1.0))[1]
    a.act = lambda body: {"last_result": {"ok": True, **asked.setdefault("did", body)}}
    h = {"item": 425, "move": "Rock Smash", "known_by": [], "can_learn": [{"pid": "aa", "species": "Turtwig", "level": 18, "free": 0}, {"pid": "bb", "species": "Bidoof", "level": 3, "free": 3}]}
    assert a.teach_hidden({"party": [], "hidden": [h]})
    assert asked["did"] == {"action": "teach", "item": 425, "pid": "bb"} and "aa" not in asked and a.tried[(1, 2, 3)] == {"n": 0, "stale": False} and a.replan
    assert not a.teach_hidden({"party": [], "hidden": [{**h, "known_by": ["Bidoof"]}]}) and not a.teach_hidden({"party": []})


def test_a_pokemon_is_read_right_while_the_game_opens_it():
    from bridge.story import SHUFFLE, _crypt, pokemon
    pid = 0x1234ABCD
    blocks = {"A": struct.pack("<H", 399) + bytes(30), "B": struct.pack("<4H", 33, 249, 0, 0) + bytes([35, 15, 0, 0]) + bytes(20), "C": bytes(32), "D": bytes(32)}
    box = b"".join(blocks[c] for c in SHUFFLE[((pid >> 13) & 31) % 24])
    tail = struct.pack("<IBBHH", 0, 3, 0, 16, 16) + bytes(90)
    total = sum(struct.unpack("<64H", box)) & 0xFFFF
    for flags in (0, 3):
        for b in (box, _crypt(box, total)):
            for t in (tail, _crypt(tail, pid)):
                m = pokemon(struct.pack("<IHH", pid, flags, total) + b + t)
                assert (m["species"], m["level"], m["hp"], len(m["moves"])) == ("Bidoof", 3, 16, 2)
    half = _crypt(tail, pid)[:6] + tail[6:]                                # stopped in the middle: nothing is right, so read again
    s = Story.__new__(Story)
    raw = struct.pack("<II", 6, 1) + struct.pack("<IHH", pid, 0, total) + _crypt(box, total) + half
    s.read = lambda a, n: raw[a:a + n]
    assert s.mons(0) == [] and s.torn


def test_the_live_page_never_shows_a_half_read_view(monkeypatch, tmp_path):
    views = [{"party": ["good"]}] + [{"note": "unreadable: x", "party": ["bad"]}] * 5
    monkeypatch.setattr(live, "get", lambda *a, **k: json.dumps(views.pop(0)))
    page = live.Live(str(tmp_path))
    assert page.state()["view"]["party"] == ["good"] and page.state()["view"]["party"] == ["good"] and not views


def test_an_unknown_screen_is_left_if_there_is_a_way_out(monkeypatch):
    """Through the main loop: the third key closes it; a screen that nothing closes ends the session."""
    monkeypatch.setattr(mod, "cmd", lambda *a, **k: {})
    for closes, ended in ((3, False), (99, True)):
        a, keys, said = quiet(agent()), [], []
        a.say, a.ended, a.keep, a.big, a.enough, a.until, a.dex = said.append, None, None, None, lambda: None, "party:1", None
        a.press = lambda key, wait: keys.append(key)
        a.screen = lambda v: False
        a.view = lambda: {"app": None if len(keys) >= closes else {"overlay": 5}, "field": None, "script": None, "party": ["one"], "trainer": None}
        assert a.run(steps=100, seconds=60) is not ended
        assert any("stopped at a screen" in x for x in said) is ended and len(keys) == (len(a.WAY_OUT) if ended else 3)
