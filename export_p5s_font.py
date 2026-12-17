"""Read-only export of one Persona 5 Strikers PC font resource; Python 3.8+.

RDB layout reference: neptuwunium/Cethleann, 5ef1df2, MIT.
This exports the original record for offline font work, not an installer.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import zipfile

KTID = 0x49071C1A
MAX_RECORD = 18 * 1024**2
ENTRY = struct.Struct("<4sIQQQIIII")
ADDRESS = re.compile(rb"([0-9a-f]+)@([0-9a-f]+)(?:#([0-9a-f]+))?(?:&([0-9a-f]+))?(?:\?(.+))?", re.I)


def align(n, step):
    return (n + step - 1) & -step


def read_at(stream, offset, length):
    stream.seek(offset)
    data = stream.read(length)
    if len(data) != length:
        raise ValueError(f"Truncated input at offset {offset:#x}")
    return data


def is_magic(value, expected):
    return value in (expected, expected[::-1])


def header_at(s, pos, limit):
    fields = ENTRY.unpack(read_at(s, pos, ENTRY.size))
    magic, _, size, content, _, _, ktid, _, flags = fields
    if not is_magic(magic, b"KRDI") or not ENTRY.size <= size <= limit - pos or content > size - ENTRY.size:
        raise ValueError(f"Invalid record header at offset {pos:#x}")
    return size, content, ktid, flags


def safe_relative(value):
    parts = value.decode("utf-8").replace("\\", "/").split("/")
    if not parts or any(not p or p in (".", "..") or ":" in p for p in parts):
        raise ValueError("Invalid relative path in RDB")
    return Path(*parts)


def index_entry(path):
    limit = path.stat().st_size
    with path.open("rb") as s:
        magic, _, start, _, count, _ = struct.unpack("<4sIIIII", read_at(s, 0, 24))
        if not is_magic(magic, b"KRD_") or not 24 <= start <= min(limit, 4096) or count > limit // ENTRY.size:
            raise ValueError("Not a recognized RRPreview.rdb")
        folder = read_at(s, 24, start - 24).split(b"\0", 1)[0].rstrip(b"/\\")
        root = path.parent / safe_relative(folder) if folder else path.parent
        pos = start
        for _ in range(count):
            total, length, ktid, flags = header_at(s, pos, limit)
            if ktid == KTID:
                address = read_at(s, pos + total - length, length).split(b"\0", 1)[0]
                return root, pos, flags, address
            pos += align(total, 4)
    raise ValueError(f"Font ID {KTID:08x} not in {path.name}")


def package_record(index):
    rdx = index.with_suffix(".rdx")
    if not rdx.is_file():
        return None
    if rdx.stat().st_size > 1024**2 or rdx.stat().st_size % 8:
        raise ValueError("Invalid RDX size")
    for _, _, group in struct.iter_unpack("<HHI", rdx.read_bytes()):
        path = index.parent / f"0x{group:08x}.fdata"
        if not path.is_file():
            continue
        limit = path.stat().st_size
        with path.open("rb") as s:
            magic, _, pos, _ = struct.unpack("<4sIII", read_at(s, 0, 16))
            if not is_magic(magic, b"KRDP") or not 16 <= pos <= limit:
                continue
            while pos + ENTRY.size <= limit:
                try:
                    total, _, ktid, _ = header_at(s, pos, limit)
                except ValueError:
                    break
                if ktid == KTID:
                    return path, pos, total
                pos = align(pos + total, 16)
    return None


def locate(path):
    if path.name.lower() == "rrpreview.rdb" and path.is_file():
        return path
    for folder in (path / "data" / "motor_rsc", path / "motor_rsc", path):
        if (folder / "RRPreview.rdb").is_file():
            return folder / "RRPreview.rdb"
    raise FileNotFoundError("RRPreview.rdb not found; pass the Steam game's folder or exact RRPreview.rdb path")


def export(index, output):
    folder, index_pos, flags, address = index_entry(index)
    result = package_record(index)
    if result:
        source, offset, length = result
    else:
        match = ADDRESS.fullmatch(address)
        if not match and not flags & 0x10000:
            raise ValueError(f"Unsupported font address: {address!r}")
        offset, length, bin_id, part, external = match.groups() if match else (None,) * 5
        offset, length = [int(x, 16) if x is not None else None for x in (offset, length)]
        suffix = (str(int(bin_id, 16)) if bin_id else "") + ("_" + str(int(part, 16)) if part else "")
        if external or flags & 0x10000:
            rel = safe_relative(external) if external else Path(f"0x{KTID:08x}.file")
            if suffix and external:
                rel = rel.with_name(rel.name + suffix)
            source = next((p for p in (folder / rel, index.parent / rel) if p.is_file()), None)
            if source is None:
                raise FileNotFoundError(f"Missing font resource: {rel.name}")
            if offset is None:
                offset, length = 0, source.stat().st_size
        else:
            source = index.with_name(index.name + ".bin" + suffix)
    if offset is None or length is None or not 4 <= length <= MAX_RECORD or offset + length > source.stat().st_size:
        raise ValueError("Font record size/offset is invalid or too large")
    with source.open("rb") as s:
        record = read_at(s, offset, length)
    if is_magic(record[:4], b"KRDI"):
        _, _, total, content, unpacked, _, ktid, _, stored_flags = ENTRY.unpack_from(record)
        if ktid != KTID or not ENTRY.size <= total <= len(record) or content > total - ENTRY.size:
            raise ValueError("Record is not the expected font")
        record = record[:total]
        member_name = "49071c1a.record"
    elif is_magic(record[:4], b"G1N_"):
        total = content = unpacked = len(record)
        stored_flags = 0
        member_name = "49071c1a.g1n"
    else:
        raise ValueError(f"Unrecognized font record signature: {record[:4]!r}")
    meta = dict(resource=f"{KTID:08x}", archive=index.name, member=source.name,
                offset=offset, index_offset=index_pos, bytes=total, content_bytes=content,
                expanded_bytes=unpacked, index_flags=flags, record_flags=stored_flags,
                sha256=hashlib.sha256(record).hexdigest())
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(member_name, record)
        z.writestr("font-info.json", json.dumps(meta, indent=2))
    print(f"OK: font {KTID:08x} only ({len(record):,} bytes). Saved {output.name}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game_folder_or_rdb", type=Path)
    parser.add_argument("--out", type=Path, default=Path("P5S-font-input.zip"))
    args = parser.parse_args()
    try:
        export(locate(args.game_folder_or_rdb), args.out)
    except (OSError, ValueError, UnicodeError, struct.error) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
