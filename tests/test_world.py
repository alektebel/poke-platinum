"""Walking rules on small hand-made maps."""
import pytest

from bridge.world import BEHAVIOR, LEDGE, World

CODE = {".": 0, "#": 0x8000, '"': next(k for k, v in BEHAVIOR.items() if v == "TALL_GRASS")}
CODE["v"] = 0x8000 | min(LEDGE["down"])
CODE["<"] = 0x8000 | min(LEDGE["left"])


def world(rows, people=()):
    w = World.__new__(World)
    at = {(x, z): c for z, r in enumerate(rows) for x, c in enumerate(r)}
    w.player = next(p for p, c in at.items() if c == "@")
    w.attr = lambda x, z: CODE.get(at.get((x, z), "#"), 0)
    w.header = lambda x, z: 1
    w.map_id = 1
    w.objects = [{"x": x, "z": z} for x, z in people]
    w._solid = set(people)
    w.warps, w.signs = [], []
    return w


def steps(w, goal):
    s = w.reach()
    return s[goal][0] if goal in s else None


def test_straight_line_and_wall():
    assert steps(world(["@...."]), (4, 0)) == 4
    assert steps(world(["@.#..", "#.#..", "#...."]), (4, 0)) == 8
    assert steps(world(["@.#.."]), (4, 0)) is None


def test_ledges_are_one_way():
    down = ["@", "v", "."]
    assert steps(world(down), (0, 2)) == 1          # the jump is one move
    assert steps(world([".", "v", "@"]), (0, 0)) is None


def test_people_block_the_way():
    rows = ["@..", "..."]
    assert steps(world(rows), (2, 0)) == 2
    assert steps(world(rows, [(1, 0)]), (2, 0)) == 4


def test_route_gives_the_same_length_as_reach():
    w = world(["@.#..", "..#..", "....."])
    s = w.reach()
    assert len(World.route(s, (4, 0))) == s[(4, 0)][0]
