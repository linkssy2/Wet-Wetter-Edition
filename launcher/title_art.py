"""Read only WET's two verified menu archives. No setup, game code or disk cache."""
import base64
import hashlib
import os
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str((HERE if (HERE / "tools").is_dir() else HERE.parent) / "tools"))
import prepare
from wet_archive import BLOCK, _unpack

MENUS = ("lu0/startmenu.lu", "lu0/global.lu")
# StartScreen_mc uses two 1024² BC1 atlases. PopupHolder uses nine 256² tiles.
TITLE = (0x4C3300, 0x54E300)
PAPER = (0x22BD10, 0x222D10, 0x23CD10, 0x25FD10, 0x256D10, 0x24DD10,
         0x292D10, 0x281D10, 0x270D10)


def read_menus(path, manifest):
    def checked(name, stream, size):
        expected, sha = manifest[name]
        if size != expected:
            raise ValueError(name)
        data = stream.read(size)
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError(name)
        return data

    archives = []
    if path.is_dir():
        for name in MENUS:
            with (path / name).open("rb") as stream:
                archives.append(checked(name, stream, os.fstat(stream.fileno()).st_size))
    else:
        with path.open("rb") as stream:
            total = os.fstat(stream.fileno()).st_size
            rows = {row["path"]: row for row in prepare.dvd.inventory(stream, total)["entries"]
                    if not row["directory"] and row["path"] in MENUS}
            for name in MENUS:
                stream.seek(rows[name]["offset"])
                archives.append(checked(name, stream, rows[name]["size"]))
    return archives


def textures(data, offsets, side):
    # The pinned disc puts every selected texture in full-sized LZX blocks.
    header, _, _, _, count = struct.unpack_from(">5I", data, 0x40)
    sizes = struct.unpack_from(f">{count}I", data, 0x5C)
    first = min(offsets) // BLOCK
    start = 32 + header + sum(sizes[:first])
    raw = bytearray()
    for size in sizes[first:max(offsets) // BLOCK + 1]:
        raw += _unpack(data[start:start + size], BLOCK)
        start += size
    for offset in offsets:
        at = offset - first * BLOCK
        kind = bytes(raw[at + 84:at + 88])
        size = 128 + side * side // {b"DXT1": 2, b"DXT5": 1}[kind]
        if raw[at:at + 4] != b"DDS " or struct.unpack_from("<II", raw, at + 12) != (side, side) or at + size > len(raw):
            raise ValueError("Unexpected WET texture")
        yield raw[at:at + size]


def artwork(paths):
    manifest = prepare.manifest()
    for path in paths:
        try:
            start, popup = read_menus(path, manifest)
            return [*textures(start, TITLE, 1024), *textures(popup, PAPER, 256)]
        except (OSError, KeyError, ValueError, struct.error):
            continue
    return []


if __name__ == "__main__":
    # One line over the existing launcher helper pipe. Keep the player's artwork in memory.
    layers = artwork(map(Path, sys.argv[1:]))
    if layers:
        print(" ".join(base64.b64encode(layer).decode("ascii") for layer in layers))
