import struct

from brain.agent import Agent
from bridge.battle import CHART, effect
from bridge.story import TYPES, _crypt, pokemon


def test_type_chart():
    assert effect("Fire", ["Grass"]) == 2
    assert effect("Grass", ["Fire"]) == .5
    assert effect("Electric", ["Ground", "Water"]) == 0
    assert effect("Water", ["Rock", "Ground"]) == 4
    assert effect("Normal", ["Normal", "Normal"]) == 1          # one type is stored twice
    assert set(CHART) <= set(TYPES) and all(set(v) <= set(TYPES) for v in CHART.values())
    n = sum(len(v) for v in CHART.values())
    assert n == 110, n


def options(**kw):
    foe = {"species": "Chimchar", "types": ["Fire"]}
    moves = [{"slot": 0, "name": "Tackle", "type": "Normal", "kind": "physical", "power": 35, "effect": 1.0, "pp": 3},
             {"slot": 1, "name": "Withdraw", "type": "Water", "kind": "status", "power": 0, "pp": 0}]
    return Agent.battle_options({"me": {"moves": moves}, "foe": foe, "can_run": False, **kw})


def test_battle_options():
    assert list(options()) == ["move 0"]                          # no uses left: not offered
    assert list(options(can_run=True)) == ["move 0", "run"]


def encrypted(pid, sp, level, hp, mx):
    order = "ABCD ABDC ACBD ACDB ADBC ADCB BACD BADC BCAD BCDA BDAC BDCA CABD CADB CBAD CBDA CDAB CDBA DABC DACB DBAC DBCA DCAB DCBA".split()[((pid >> 13) & 31) % 24]
    block = {c: bytearray(32) for c in "ABCD"}
    struct.pack_into("<H", block["A"], 0, sp)
    struct.pack_into("<4H4B", block["B"], 0, 33, 110, 0, 0, 35, 40, 0, 0)
    box = b"".join(bytes(block[c]) for c in order)
    check = sum(struct.unpack("<64H", box)) & 0xFFFF
    tail = bytearray(100)
    struct.pack_into("<IBBHH", tail, 0, 0, level, 0, hp, mx)
    return struct.pack("<IHH", pid, 0, check) + _crypt(box, check) + _crypt(bytes(tail), pid)


def test_pokemon_decryption_for_every_block_order():
    for k in range(32):
        raw = encrypted(0x1234 | k << 13, 387, 6, 17, 22)
        m = pokemon(raw)
        assert (m["species"], m["level"], m["hp"], m["max_hp"]) == ("Turtwig", 6, 17, 22)
        assert m["moves"] == [{"name": "Tackle", "pp": 35}, {"name": "Withdraw", "pp": 40}]
    broken = bytearray(raw)
    broken[20] ^= 1
    assert pokemon(bytes(broken)) is None
