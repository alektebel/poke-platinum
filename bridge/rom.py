"""Read-only access to files inside the .nds: the terrain of every map block in the game."""
import mmap
import struct

LAND_DATA = "fielddata/land_data/land_data.narc"


class Rom:
    def __init__(self, path):
        self._f = open(path, "rb")
        self.d = mmap.mmap(self._f.fileno(), 0, access=mmap.ACCESS_READ)
        self._files = self._index()
        self._land = self._narc(LAND_DATA)
        self._cache = {}

    def _u32(self, o):
        return struct.unpack_from("<I", self.d, o)[0]

    def _index(self):
        fnt, fat = self._u32(0x40), self._u32(0x48)
        out = {}

        def walk(i, prefix):
            o = fnt + 8 * (i & 0xFFF)
            q, fid = fnt + self._u32(o), struct.unpack_from("<H", self.d, o + 4)[0]
            while self.d[q]:
                n = self.d[q] & 0x7F
                name = self.d[q + 1:q + 1 + n].decode("latin1")
                if self.d[q] & 0x80:
                    walk(struct.unpack_from("<H", self.d, q + 1 + n)[0], prefix + name + "/")
                    q += n + 3
                else:
                    out[prefix + name] = (self._u32(fat + 8 * fid), self._u32(fat + 8 * fid + 4))
                    fid += 1
                    q += n + 1
        walk(0xF000, "")
        return out

    def _narc(self, name):
        """[(start, end)] of every member, as offsets into the ROM."""
        base = self._files[name][0]
        btaf = base + 0x10
        n = self._u32(btaf + 8)
        btnf = btaf + self._u32(btaf + 4)
        gmif = btnf + self._u32(btnf + 4) + 8
        return [(gmif + self._u32(btaf + 12 + 8 * i), gmif + self._u32(btaf + 16 + 8 * i)) for i in range(n)]

    def terrain(self, land_id):
        """32x32 u16 tile attributes of one map block (collision = bit 15, behaviour = low byte)."""
        if land_id not in self._cache:
            if not 0 <= land_id < len(self._land):
                return None
            o = self._land[land_id][0] + 0x10
            self._cache[land_id] = struct.unpack_from("<1024H", self.d, o)
        return self._cache[land_id]

    def member(self, name, i):
        """Bytes of one member of an archive, or None."""
        if name not in self._cache:
            self._cache[name] = self._narc(name) if name in self._files else []
        m = self._cache[name]
        return self.d[m[i][0]:m[i][1]] if 0 <= i < len(m) else None
