"""Public format smoke tests. All samples are generated, not game data."""
import hashlib
from pathlib import Path
import struct
import tempfile
import unittest

from build_p5s_font_overlay import rewrite, rows
from decode_p5s_font import decode
from export_p5s_font import ENTRY, KTID, align
from g1n import Font, FontError
from pack_all_aligned import crypt

def sample_index():
    folder = b"data\0\0\0\0"
    header = struct.pack("<4sIIIII", b"_DRK", 0, 24 + len(folder), 0, 2, 0)
    def row(ktid):
        address = b"1000@80"
        total = ENTRY.size+8+len(address)
        fields = ENTRY.pack(b"IDRK", 0, total, len(address), 128, 0, ktid, 0x786DCD84, 0x320000)
        return (fields + b"\x00" * 8 + address).ljust(align(total,4),b"\x00")
    return header + folder + row(0x00123456) + row(KTID)

class PublicSmoke(unittest.TestCase):
    def test_roundtrip(self):
        for entry in (0, 1, 96, 12345):
            for source in (b"", b"abc", "Тест".encode(), bytes(range(255))):
                self.assertEqual(source, crypt(crypt(source,entry),entry))

    def test_rdb_preserves_other_asset(self):
        orig = sample_index()
        stockname, first = rows(orig)
        self.assertEqual(stockname,b"data")
        new, dirname, header = rewrite(orig, 1575628)
        _, second = rows(new)
        self.assertEqual(dirname,Path("data"))
        self.assertEqual(len(header),56)
        self.assertEqual(struct.unpack_from("<I",header,36)[0],KTID)
        self.assertEqual(orig[first[0][0]:first[0][1]],new[second[0][0]:second[0][1]])
        self.assertEqual(second[1][2][-1] & 0x320000,0)
        self.assertTrue(second[1][2][-1] & 0x10000)
        with self.assertRaises(ValueError):rewrite(new,1575628)

    def test_malformed_font_rejected(self):
        with self.assertRaises(FontError):Font(b"plain text")
        with self.assertRaises(ValueError):rewrite(b"",600)

if __name__ == "__main__":
    unittest.main()

class TextDeltaSmoke(unittest.TestCase):
    def test_patch_reuses_stock_text_and_metadata(self):
        from text_delta import compose, split
        data = bytearray(76)
        struct.pack_into("<III", data, 0, 0x16121900, 1, 12)
        struct.pack_into("<III", data, 64, 0, 5, 23)
        data += b"Keep\0Old\0"
        updated = compose(bytes(data), False, [(1, "Новый")])
        self.assertEqual(split(updated, False)[:2], (["Keep", "Новый"], [struct.pack("<I", 23)]))
        with self.assertRaises(ValueError):
            compose(bytes(data), False, [(0, "Keep")])
