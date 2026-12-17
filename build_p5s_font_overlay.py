"""Build only the optional font overlay, without editing the installed game.

RDB structure reference: Cethleann (MIT), 5ef1df2.
External entry conventions verified against Raytwo/rdb_tool 0.2.2:
https://github.com/Raytwo/rdb_tool/tree/3a3d7898a336077a2c189c225502309c993335c0
"""
import argparse
import hashlib
from pathlib import Path
import struct
import sys

from export_p5s_font import ENTRY, KTID, align, is_magic, locate, safe_relative


def rows(data):
    ok = len(data) >= 24 and is_magic(data[:4], b"KRD_")
    if not ok:
        raise ValueError("Invalid RDB signature")
    start, _, count = struct.unpack_from("<III", data, 8)
    if not 24 <= start <= min(len(data), 4096) or count > len(data) // ENTRY.size:
        raise ValueError("Invalid RDB table bounds")
    folder = data[24:start].split(b"\0", 1)[0].rstrip(b"/\\")
    if folder.lower() != b"data":
        raise ValueError(f"Unexpected font archive data path: {folder!r}")
    pos, entries = start, []
    for _ in range(count):
        fields = ENTRY.unpack_from(data, pos)
        sig, _, size, n, _, _, _, _, _ = fields
        end = pos + align(size, 4)
        if not is_magic(sig, b"KRDI") or not ENTRY.size <= size or n > size - ENTRY.size or end > len(data):
            raise ValueError("Invalid RDB index row")
        entries.append((pos, end, fields))
        pos = end
    return folder, entries


def rewrite(index, g1n_size):
    folder, entries = rows(index)
    matching = [(p, e, f) for p, e, f in entries if f[6] == KTID]
    if len(matching) != 1:
        raise ValueError("Expected exactly one Western font entry")
    pos, old_end, fields = matching[0]
    magic, version, old_size, old_len, expanded, kind, ktid, type_ktid, flags = fields
    if (kind, ktid, type_ktid) != (0, KTID, 0x786DCD84):
        raise ValueError("Unexpected Western font resource type")
    if flags & 0x10000 or not flags & 0x20000:
        raise ValueError("The original RRPreview.rdb is already modified or unsupported")
    extras = index[pos+ENTRY.size:pos+old_size-old_len]
    if len(extras) != 8:
        raise ValueError(f"Unexpected font entry metadata size: {len(extras)}")
    name = index[pos+old_size-old_len:pos+old_size]
    old_off, separator, _ = name.partition(b"@")
    if not separator or not old_off or any(b not in b"0123456789abcdefABCDEF" for b in old_off):
        raise ValueError("Unexpected native font location")
    new_name = old_off + f"@{g1n_size:x}".encode("ascii")
    new_size = ENTRY.size + len(extras) + len(new_name)
    new_flags = flags & ~0x320000 | 0x10000
    new_row = ENTRY.pack(magic, version, new_size, len(new_name), g1n_size, kind, ktid, type_ktid, new_flags) + extras + new_name
    adjusted = index[:pos] + new_row.ljust(align(len(new_row), 4), b"\0") + index[old_end:]
    _, after = rows(adjusted)
    if len(entries) != len(after):
        raise ValueError("Index verification failed")
    for (p, e, f), (p2, e2, f2) in zip(entries, after):
        if f[6] != KTID and index[p:e] != adjusted[p2:e2]:
            raise ValueError("Unexpected non-font entry change")
    header = ENTRY.pack(magic, version, ENTRY.size + len(extras) + g1n_size, g1n_size, g1n_size, kind, ktid, type_ktid, 0)
    return adjusted, safe_relative(folder), header + extras


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game_folder_or_rdb", type=Path)
    parser.add_argument("g1n", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        index = locate(args.game_folder_or_rdb)
        if index.stat().st_size > 32*1024**2:
            raise ValueError("Index too large")
        if not 20 <= args.g1n.stat().st_size <= 24*1024**2:
            raise ValueError("Font size invalid")
        g1n = args.g1n.read_bytes()
        if not is_magic(g1n[:4], b"G1N_") or struct.unpack_from("<I", g1n, 8)[0] != len(g1n):
            raise ValueError("Invalid G1N length/signature")
        patched, relative, header = rewrite(index.read_bytes(), len(g1n))
        args.output.mkdir(exist_ok=False)
        dest = args.output / "update" / "data" / "motor_rsc"
        (dest / relative).mkdir(parents=True)
        (dest / "RRPreview.rdb").write_bytes(patched)
        payload = dest / relative / f"0x{KTID:08x}.file"
        payload.write_bytes(header + g1n)
        if hashlib.sha256(payload.read_bytes()[len(header):]).hexdigest() != hashlib.sha256(g1n).hexdigest():
            raise ValueError("Font read-back failed")
        print("OK: font overlay built; no installed files were changed.")
    except (OSError, ValueError, UnicodeError, struct.error) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
