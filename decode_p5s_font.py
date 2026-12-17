"""Decode the single font record exported with export_p5s_font.py.

Reference for the PC RDB format and XOR shift: Cethleann (MIT), 5ef1df2.
"""
import argparse
import hashlib
from pathlib import Path
import struct
import zipfile
import zlib
import json

from export_p5s_font import ENTRY, KTID, MAX_RECORD, is_magic


def step(n):
    n ^= (n << 13) & 0xFFFFFFFF
    n ^= n >> 17
    return n ^ ((n << 5) & 0xFFFFFFFF)


def unmask(data, key):
    state = key
    out = bytearray(len(data))
    for i, b in enumerate(data):
        out[i] = b ^ (state & 255)
        state = step(state)
    return out


def chunks(payload, encrypted=False):
    key = (~KTID) & 0xFFFFFFFF
    for _ in range(max(1, (KTID & 255) >> 5)):
        key = step(key)
    offset = 0
    while offset + 4 <= len(payload):
        header = payload[offset:offset+4]
        if encrypted:
            header = unmask(header, key)
        length, = struct.unpack("<I", header)
        offset += 4
        if not length:
            if any(payload[offset:]):
                raise ValueError("Nonzero trailer in chunk stream")
            return
        if length > len(payload) - offset:
            raise ValueError("Compressed chunk out of bounds")
        block = payload[offset:offset+length]
        yield unmask(block, key) if encrypted else block
        offset += length
    if offset != len(payload):
        raise ValueError("Truncated chunk header")


def decode(record, index_flags):
    if is_magic(record[:4], b"G1N_"):
        return record
    magic, _, total, content, expected, _, ktid, _, _ = ENTRY.unpack_from(record)
    if not is_magic(magic, b"KRDI") or ktid != KTID or total != len(record) or not 1 <= content <= total - ENTRY.size:
        raise ValueError("Unexpected RDB record")
    if not 4 <= expected <= 24 * 1024**2:
        raise ValueError("Unexpected decompressed font size")
    payload = record[-content:]
    if index_flags & 0x100000:
        result = bytearray()
        for block in chunks(payload, bool(index_flags & 0x200000)):
            frame = zlib.decompressobj()
            result.extend(frame.decompress(block, expected - len(result) + 1))
            if len(result) > expected or not frame.eof or frame.unused_data:
                raise ValueError("Invalid zlib chunk")
        payload = bytes(result)
    elif index_flags & 0x200000:
        raise ValueError("Unexpected compression mode")
    if len(payload) != expected or not is_magic(payload[:4], b"G1N_"):
        raise ValueError(f"Not a complete G1N: size {len(payload)} vs {expected}, magic {payload[:4]!r}")
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with zipfile.ZipFile(args.export) as contents:
        if contents.getinfo("font-info.json").file_size > 8192:
            raise ValueError("Metadata too large")
        meta = json.loads(contents.read("font-info.json"))
        member = "49071c1a.record" if "49071c1a.record" in contents.namelist() else "49071c1a.g1n"
        if contents.getinfo(member).file_size > MAX_RECORD:
            raise ValueError("Record too large")
        record = contents.read(member)
    if hashlib.sha256(record).hexdigest() != meta["sha256"]:
        raise ValueError("Record checksum mismatch")
    payload = decode(record, int(meta["index_flags"]))
    with args.output.open("xb") as dst:
        dst.write(payload)
    print(f"OK: verified G1N, {len(payload):,} bytes")


if __name__ == "__main__":
    main()
