import pytest

from brain.agent import Agent
from brain.goals import clean_check, is_done
from bridge import actions
from bridge import shop as S
from bridge.actions import Buy

STOCK = [{"id": 4, "name": "Poke Ball", "price": 200}, {"id": 17, "name": "Potion", "price": 300}, {"id": 18, "name": "Antidote", "price": 100}]


def play(monkeypatch, body, stock=STOCK):
    """A small copy of the shop's menus: what each key does in each state."""
    class G:
        state, cur, line, n, bag, keys = S.CONTEXT, 0, 0, 1, {}, []

    class Story:
        def __init__(self, read): pass
        def _u32(self, a): return 1
        def menu(self, p): return {"options": ["BUY", "SELL", "SEE YA!"] if G.state == S.CONTEXT else ["YES", "NO"], "cursor": G.cur}

    class Shop:
        def __init__(self, s, rom=None): self.at = None if G.state is None else 0
        state = property(lambda self: G.state)
        def items(self): return stock
        def cursor(self): return G.line
        def amount(self): return G.n

    class App:
        class sensor: _read = None
        def release_all(self): pass
        def hold(self, ks):
            k = ks[0]
            G.keys.append(k)
            if G.state == S.CONTEXT: G.state, G.line = (S.BYE, 0) if k == "B" else (S.BUY, 0)
            elif G.state == S.BYE: G.state = None
            elif G.state == S.BUY:
                if k == "B": G.state = S.CONTEXT
                elif k == "A": G.state, G.n = S.QUANTITY, 1
                else: G.line += 1 if k == "DOWN" else -1
            elif G.state == S.QUANTITY:
                if k == "A": G.state, G.cur = S.CONFIRM, 0
                else: G.n += {"UP": 1, "DOWN": -1, "RIGHT": 10, "LEFT": -10}[k]
            elif G.state == S.CONFIRM: G.bag[stock[G.line]["id"]], G.state = G.n, S.THANKS
            elif G.state == S.THANKS: G.state = S.PAID
            elif G.state == S.PAID: G.state = S.BUY

    monkeypatch.setattr(actions, "Story", Story)
    monkeypatch.setattr(actions, "Shop", Shop)
    c, app = Buy(body), App()
    monkeypatch.setattr(c, "end", lambda app, ok, end, **k: setattr(c, "result", {"ok": ok, "end": end, **k}) or True)
    for app.frame in range(9000):
        if c.step(app):
            return G, c.result
    raise AssertionError("never ended")


def test_buys_the_list_and_leaves(monkeypatch):
    g, r = play(monkeypatch, {"items": [{"id": 17, "count": 13}, {"id": 4, "count": 2}]})
    assert g.bag == {17: 13, 4: 2} and r == {"ok": True, "end": "left the shop", "bought": [(17, 13), (4, 2)], "left": []}
    assert g.keys.count("RIGHT") == 1 and g.keys[-3:] == ["B", "B", "B"]


def test_an_empty_list_only_leaves(monkeypatch):
    g, r = play(monkeypatch, {"items": []})
    assert g.keys == ["B", "B"] and r["ok"] and not g.bag


def test_the_shopping_list_must_fit_the_money():
    asked = []

    class Planner:
        used, last = {}, {}

        def ask(self, system, user, check):
            asked.append(user)
            with pytest.raises(ValueError, match="only 3000"):
                check({"buy": [{"item": "Potion", "count": 11}]})
            with pytest.raises(ValueError, match="not for sale"):
                check({"buy": [{"item": "Master Ball", "count": 1}]})
            return check({"buy": [{"item": "Potion", "count": 5}, {"item": "Antidote", "count": 0}], "why": "the Gym"})
    a = Agent("m", None, fast=object(), light=Planner(), say=lambda s: None)
    acts = []
    a.act = lambda body, seconds: acts.append(body) or {"last_result": {"bought": [[17, 5]]}}
    a.shopping({"shop": {"items": STOCK}, "trainer": {"money": 3000, "badges": 0}, "party": [], "field": None, "bag": {}, "pokedex": None})
    assert acts == [{"action": "buy", "items": [{"id": 17, "name": "Potion", "count": 5}]}] and "MONEY: 3000" in asked[0] and "[bought] 5 Potion" in a.journal[-1]


def test_goal_for_an_item():
    c = clean_check({"type": "item", "item": "poke ball", "at_least": 3})
    assert is_done(c, {"bag": {"balls": {"Poke Ball": 3}}}, {}) and not is_done(c, {"bag": None}, {})
