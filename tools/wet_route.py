"""Stage a single WET story entry for the isolated shader replay."""
from hashlib import sha256
import struct

from wet_archive import BLOCK, _pack, _unpack


# Constant pool entries 26..48 of gameflowconstants.lua on the base disc.
ROUTES = ("L01 L02 L02_Epilogue L03 L04_prologue L04 L05 L05_Epilogue L07_Prologue "
          "L07 L03_FB_L07 L08 L08_Epilogue L09_Prologue L09 L03_FB_L09 L10 L11 "
          "L12 L12_Epilogue L14_Prologue L14 L14_Epilogue").split()


def stage_route(source, folder, level):
    data = source.read_bytes()
    if sha256(data).hexdigest() not in {
        "640977c0aa24f6dc2b25c2eea4c1a8b70331864d8d72fa42589b124328c7c33d",
        "3127e819c40488afeecffa0859fde07e3b4db7fee591f4b2268bc7bb9cfd6a4d",
        "4b61f7f69ddadb05649d20cb79b391ea776f788e86d92f0c647f8978084a0b7f",
        "87e29dcfb151d0c3b3d0983e6c868321d37c7bf0e8e31cc412153458d7340b6d",
    }:
        raise ValueError("Unknown WET global archive")
    sizes = struct.unpack_from(">5I", data, 0x5C)
    start = 32 + struct.unpack_from(">I", data, 0x40)[0] + sum(sizes[:3])
    end = start + sizes[3]
    raw = _unpack(data[start:end], BLOCK)
    # Change only the successor of FIRST_LEVEL in the replay copy. The
    # original new-game callback resolves the loader, mode and save path.
    offset = 0x3D2A4C + 4 * 41 - 3 * BLOCK
    if raw[offset-4:offset+8] != bytes.fromhex("4600c100 81800600 c3008001"):
        raise ValueError("Unexpected FIRST_LEVEL initializer")
    struct.pack_into("<I", raw, offset, 0x81 | ((26 + ROUTES.index(level)) << 14))
    packed = _pack(raw, literal_frames=8)
    if _unpack(packed, BLOCK) != raw:
        raise ValueError("Route failed LZX round-trip")
    header = bytearray(data[:start])
    struct.pack_into(">I", header, 0x5C + 3 * 4, len(packed))
    path = folder / "route/global.lu"
    path.parent.mkdir()
    with path.open("xb") as out:
        out.write(header + packed + data[end:])
    return path
