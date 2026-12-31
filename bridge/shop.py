"""A Poke Mart's buying screen, read from the field task that runs it (struct ShopMenu of the game)."""
import struct

from bridge.story import NAMES, PLAYER_ENTRY

ITEM_DATA = "itemtool/itemdata/pl_item_data.narc"
# offsets in ShopMenu
LIST, CHOICES, TRAINER, ITEMS, COUNT, STATE, AMOUNT = 0x78, 0x80, 0x20C, 0x22C, 0x230, 0x233, 0x248
LIST_POS = 0x2C                                     # in ListMenu: first line shown, then the line of the cursor
CONTEXT, BUY, QUANTITY, CONFIRM, THANKS, PAID, GIFT, BYE = 1, 4, 6, 8, 9, 10, 11, 20      # states that wait for the player


class Shop:
    def __init__(self, story, rom=None):
        self.s, self.rom, self.at = story, rom, None
        me, _ = story.entry(PLAYER_ENTRY) if story.fs else (None, 0)
        t = story._u32(story.fs + 0x10) if me else 0
        for _ in range(6):
            if not story._ok(t):
                break
            env = story._u32(t + 12)
            if story._ok(env) and story._u32(env + TRAINER) == me + 4 and story.read(env + STATE, 1)[0] <= 20:
                self.at = env
                break
            t = story._u32(t)

    @property
    def state(self):
        return self.s.read(self.at + STATE, 1)[0]

    def items(self):
        """[{"id", "name", "price"}] in the order of the list. The price file skips the 22 unused numbers before 135."""
        n = self.s.read(self.at + COUNT, 1)[0]
        ids = struct.unpack(f"<{n}H", self.s.read(self.s._u32(self.at + ITEMS), 2 * n))
        return [{"id": i, "name": NAMES["items"].get(str(i), f"item {i}"), "price": struct.unpack_from("<H", self.rom.member(ITEM_DATA, i - 22 if i > 134 else i))[0] if self.rom else None} for i in ids]

    def cursor(self):
        a, b = struct.unpack("<HH", self.s.read(self.s._u32(self.at + LIST) + LIST_POS, 4))
        return a + b

    def amount(self):
        return struct.unpack("<h", self.s.read(self.at + AMOUNT, 2))[0]

    def view(self):
        return {"state": self.state, "items": self.items()}
