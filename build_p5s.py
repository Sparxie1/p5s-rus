"""Rebuild P5S RU in a new staging folder using local inputs. Never writes to the game."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import zipfile

from build_p5s_font_overlay import rewrite
from decode_p5s_font import decode
from export_p5s_font import KTID, MAX_RECORD, export, locate
from pack_all_aligned import pack, require
from text_delta import from_delta, read_patch

HERE = Path(__file__).resolve().parent
DONOR_SHA = "eeaf97f8df9d5bb69c8db23f7d2ace61b6e4eeefd99c1a226f0577a0b3a23fe4"
ART_SHA = "6528b47817d9f211346b4d48151f411347271ad646b00e3e6853be5ea772c674"
FONT_SHA = "8895bf912031262664af533d134a51d3d54cdd7d1f4b6197cac0541204126ed5"
TEXT_PATCH_SHA = "e8289e2844aa137655f0ecbdaad2758adeb9b90c6dcf9ca3c7a81b626b80c5ac"
BETA_PAIR = (
    "8464a31a314c232f899ed0dc3e34942711df4d8f7aca1cc93eb20933eeb75605",
    "03c838c6822c6b5ba9ee80aed750ef9c005417608b7fe1b19c81c592c6a326b9",
)

def digest(value):
    return hashlib.sha256(value).hexdigest()

def from_export(path):
    with zipfile.ZipFile(path) as z:
        zi = z.getinfo("font-info.json")
        require(zi.file_size <= 8192, "Invalid font export metadata size.")
        meta = json.loads(z.read(zi))
        name = "49071c1a.record" if "49071c1a.record" in z.namelist() else "49071c1a.g1n"
        zi = z.getinfo(name)
        require(4 <= zi.file_size <= MAX_RECORD, "Invalid font export size.")
        original = z.read(zi)
    require(digest(original) == meta["sha256"], "Font export checksum mismatch.")
    return decode(original, int(meta["index_flags"]))

def make_font(original, donor, manifest):
    # Rendering dependencies are only needed for a real build, not for packing/testing.
    from g1n import Font, RU
    from native import EXPECTED, patch
    require(donor.is_file() and digest(donor.read_bytes()) == DONOR_SHA, "Unknown Arsenal Bold font build.")
    require(digest(original) == EXPECTED, "Unexpected original P5S font. Build not verified.")
    art, _, _, _ = patch(original, donor)
    require(digest(art) == ART_SHA,
            "Font rendering differs from the verified output. Use the tested dependencies.")
    f, a = Font(original), Font(art)
    mapping = manifest["mapping"]
    require(set(mapping) == set(RU) and len(set(mapping.values())) == 66, "Invalid font carrier data.")
    slots = set()
    for ru, codepoint in mapping.items():
        require(len(codepoint) == 1 and len(codepoint.encode("utf-8")) == 2, "Invalid carrier codepoint.")
        target = f.gid(codepoint)
        source = a.gid(ru)
        require(0 < target < f.n and target not in slots and a.valid(source), "Invalid or colliding carrier.")
        require(f.cmap.count(target) == 1, "Cannot modify a shared native slot.")
        at = f.meta + target * 12
        pix = f.tex + target * f.slot
        f.b[at:at+8] = a.met(source)[:8]
        f.b[pix:pix+f.slot] = a.raw(source)
        slots.add(target)
    result = bytes(f.b)
    require(len(original) == len(result) and digest(result) == FONT_SHA, "Final font checksum mismatch.")
    return result

def assemble(game, clean, text_pack, donor, output, font_export=None, *, portable_font=False):
    game, out = game.resolve(), output.resolve()
    require((game / "game.exe").is_file(), "Choose the game folder containing game.exe.")
    require(not out.exists() and not out.is_relative_to(game), "Output must be a new folder outside the game.")
    require(text_pack.stat().st_size <= 8 * 1024**2 and digest(text_pack.read_bytes()) == TEXT_PATCH_SHA,
            "Expected p5s-text-changes.zip from this release.")
    rdb = locate(game)
    require(rdb.stat().st_size <= 32 * 1024**2, "Original RRPreview.rdb is too large.")
    if font_export:
        font = from_export(font_export)
    else:
        with tempfile.TemporaryDirectory(prefix="p5s-ru-font-") as tmp:
            archive = Path(tmp) / "font.zip"
            export(rdb, archive)
            font = from_export(archive)
    manifest = json.loads((HERE / "transport-map.json").read_text(encoding="utf-8"))
    if portable_font:
        from p5s_portable_font import build_portable
        font = build_portable(font, manifest)
    else:
        font = make_font(font, donor, manifest)
    rdb_bytes, resource_dir, wrapper = rewrite(rdb.read_bytes(), len(font))
    require(resource_dir == Path("data") and len(wrapper) == 56 and
            struct.unpack_from("<I", wrapper, 36)[0] == KTID, "Unexpected font wrapper.")
    files = {f.name.lower(): f for f in clean.iterdir() if f.is_file()}
    binary, index = (files[name].read_bytes() for name in ("linkdata.bin", "linkdata.idx"))
    parts, source = from_delta(binary, index, read_patch(text_pack), str.maketrans(manifest["mapping"]))
    pair = pack(binary, index, parts, source)
    require(tuple(map(digest, pair)) == BETA_PAIR, "Final text archive checksum mismatch.")
    stock_hash = digest(rdb.read_bytes())
    components = {
        Path("update/data/pd_ww/LINKDATA.BIN"): pair[0],
        Path("update/data/pd_ww/LINKDATA.IDX"): pair[1],
        Path("update/data/motor_rsc/RRPreview.rdb"): rdb_bytes,
        Path("update/data/motor_rsc/data/0x49071c1a.file"): wrapper + font,
    }
    out.mkdir(parents=True, exist_ok=False)
    for rel, data in components.items():
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        require(digest(p.read_bytes()) == digest(data), f"Output verification failed: {rel}.")
    require(digest(rdb.read_bytes()) == stock_hash, "Input changed unexpectedly while building.")
    return {str(k): digest(v) for k, v in components.items()}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("game", type=Path)
    p.add_argument("--clean", required=True, type=Path)
    p.add_argument("--text", default=HERE / "p5s-text-changes.zip", type=Path)
    fonts = p.add_mutually_exclusive_group(required=True)
    fonts.add_argument("--donor", type=Path)
    fonts.add_argument("--portable-font", action="store_true", help="Compile Cyrillic using the included stdlib-only recipe.")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--font-export", type=Path)
    a = p.parse_args()
    try:
        result = assemble(a.game, a.clean, a.text, a.donor, a.out, a.font_export, portable_font=a.portable_font)
    except (ValueError, KeyError, OSError, ModuleNotFoundError, struct.error, zipfile.BadZipFile) as e:
        p.exit(2, f"ERROR: {e}\n")
    print("OK: a separate overlay was built; game files were not edited.")
    for name, hexdigest in result.items():
        print(f"{hexdigest}  {name}")

if __name__ == "__main__":
    main()
