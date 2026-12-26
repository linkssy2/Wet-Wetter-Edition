"""Generate WET's local player HUD movie with native frame timing and history."""
import hashlib
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wet_archive import BLOCK, _pack, _unpack
from wet_menu import ROOT, EQ, NOT, POP, assign, call, function, get, host, long, push, reg, store, when

SOURCE = "558eab856b1292407a291c0f07c9deb9c5b7b106ce9678406ef406ff1b9b748b"
HUD = 0x116D10 - BLOCK  # playerhud3_0 begins in the second chunk of global.lu


def plot():
    # One ASCII character per frame, newest first. Draw in the movie's own
    # stage coordinates, with a 39-pixel range covering 0 to 50 milliseconds.
    trace, points, index = reg(3), reg(4), reg(5)
    x = push(245) + index + push(2) + b"\x0c\x0b"
    y = push(224) + call(points, "charCodeAt", index) + b"\x0b"
    line = call(trace, "lineTo", x, y) + POP + store(5, index + b"\x50")
    line += index + get(points, "length") + b"\x48"
    line += long(0x9D, struct.pack("<h", -len(line) - 5))  # loop while index < length
    draw = call(trace, "clear") + POP + call(trace, "lineStyle", 2, 0xF4DDB6, 100) + POP
    draw += store(5, push(0)) + call(trace, "moveTo", x, y) + POP
    draw += store(5, push(1)) + when(get(points, "length") + push(1) + b"\x67", line)
    return draw


def edge_layout():
    # Shift whole named clips, including their masks and animation. Keep the
    # crosshair, tutorial text, subtitles and pause menu in their own spaces.
    root = push("_root") + b"\x1c"
    tick = store(2, host("hudEdge"))
    change = store(3, reg(2) + get(reg(1), "edge") + b"\x0b")
    change += assign(reg(1), "edge", reg(2))
    # Fit the extended stage before GFx can cull sprites outside 1280x720.
    change += store(5, push(640) + push(640) + reg(2) + b"\x0a\x0d")
    # Keep full-screen fades, grain and hudFilth at scene width. Changing
    # the movie root would cut the vignette off at the old 16:9 boundary.
    scale = reg(5) + push(100) + b"\x0c"
    change += assign(reg(1), "_xscale", scale)
    for name in ("SubtitlesClip", "TutorialPopupHolder", "PopupHolder", "LoadingHolder",
                 "OverFadeTextClip", "OverFadeTextClip2", "CreditTextClip"):
        change += assign(get(root, name), "_xscale", scale)
    change += store(4, get(root, "HudHolder"))
    change += assign(reg(4), "_xscale", scale)
    change += assign(reg(4), "_x", reg(2) + reg(5) + b"\x0c")
    for side, names in (
            (b"\x0b", ("PlayerHealth", "PLoadIcon", "PSaveIcon")),
            (b"\x0a", ("AmmoMeter", "AmmoTotal", "weaponClip", "AmmoPickupMainHolder",
                       "TotalScore", "ScoreModifierClip", "MultiplierClip", "MultiplierTitle", "PunchlineClip"))):
        for name in names:
            change += store(5, get(reg(4), name))
            change += assign(reg(5), "_x", get(reg(5), "_x") + reg(3) + side)
    return tick + when(reg(2) + get(reg(1), "edge") + EQ + NOT, change)


def timing():
    # A child of the HUD movie gets its own enter-frame callback. Leave the
    # root's timeline and its existing game callbacks untouched.
    root = push("_root") + b"\x1c"
    clip = get(root, "wetTiming")
    code = call(root, "createEmptyMovieClip", "wetTiming", call(root, "getNextHighestDepth")) + POP
    code += call(clip, "createEmptyMovieClip", "panel", 1) + POP
    panel = get(clip, "panel")
    code += assign(panel, "_visible", 0)

    # Dry brush edges under the health bar. No button or input handlers.
    def stroke(rgb, alpha, vertices):
        data = call(panel, "beginFill", rgb, alpha) + POP
        for i, (x, y) in enumerate(vertices):
            data += call(panel, "lineTo" if i else "moveTo", x, y) + POP
        return data + call(panel, "endFill") + POP

    code += stroke(0x150E0C, 84, [(94, 122), (159, 120), (150, 122), (277, 118), (274, 127),
                                  (278, 126), (274, 159), (279, 161), (196, 162), (201, 164),
                                  (95, 163), (98, 152), (93, 154), (97, 127), (94, 122)])
    code += stroke(0xC93921, 95, [(95, 122), (101, 121), (97, 161), (93, 165), (95, 122)])
    for y, colour in ((133, 0xD95132), (146, 0xF5A453)):
        code += call(panel, "lineStyle", 1, colour, 65) + POP
        code += call(panel, "moveTo", 102, y) + POP + call(panel, "lineTo", 245, y) + POP
    code += call(panel, "createEmptyMovieClip", "trace", 1) + POP
    fields = [("shade", 102, 97, 24, 0x241C19, ""), ("value", 100, 95, 24, 0xE1CFB4, ""),
              ("slow", 247, 125, 14, 0xFF8856, "33.3"), ("fast", 247, 138, 14, 0xF8D7A0, "16.7")]
    for depth, (field, x, y, size, rgb, label) in enumerate(fields, 2):
        code += call(panel, "createTextField", field, depth, x, y, 32 if label else 220, size + 10) + POP
        text = get(panel, field)
        code += assign(text, "selectable", 0) + assign(text, "embedFonts", 1)
        fmt = push(rgb) + push(size) + push("Tandelle") + push(3) + push("TextFormat") + b"\x40"
        code += call(text, "setNewTextFormat", fmt) + POP
        if label:
            code += assign(text, "text", label)

    # Only rebuild the line when a new packet arrives. Keep the callback on
    # the parent clip so the hidden panel can be re-enabled with F2.
    panel = get(reg(1), "panel")
    code += assign(clip, "edge", 0)
    tick = edge_layout() + store(2, host("fps", 1))
    update = assign(reg(1), "packet", reg(2))
    visible = reg(2) + push("") + EQ + NOT
    update += assign(panel, "_visible", visible)
    paint = store(4, call(reg(2), "split", "|"))
    for field in ("shade", "value"):
        paint += assign(get(panel, field), "text", get(reg(4), 0))
    paint += store(3, get(panel, "trace")) + store(4, get(reg(4), 1))
    update += when(visible, paint + plot())
    tick += when(reg(2) + get(reg(1), "packet") + EQ + NOT, update)
    return code + assign(clip, "onEnterFrame", function(tick)) + b"\0"


def patch_prompt(body):
    # Sprite 529 is _root.PopupHolder. Its buttonNumber is a game action,
    # while PopupCurrentButton is the one-based index into the visible rows.
    code = 0x30156 - 8
    if (struct.unpack_from("<HIHHHI", body, code - 16) != (39 << 6 | 63, 5269, 529, 31, 12 << 6 | 63, 3327)
            or struct.unpack_from("<H", body, code + 0x76F)[0] != 0x66
            or body[code+0x7CD:code+0x7D7] != bytes.fromhex("96 04 00 08 14 08 14 1c 50 1d")):
        raise ValueError("Unexpected WET popup timeline")
    holder = get(reg(1), "PopupHolder")
    owner = get(reg(1), "_parent")
    index = push("currentSetupButton") + b"\x1c"
    button = holder + push("button") + index + b"\x47\x4e"
    focus = assign(owner, "PopupCurrentButton", get(reg(1), "wetIndex"))
    focus += call(owner, "SetFocussedButton") + POP
    accept = call(owner, "PressedAccept") + POP
    bind = assign(button, "wetIndex", index)
    bind += assign(button, "onRollOver", function(focus))
    bind += assign(button, "onRelease", function(focus + accept))
    setup = host("prompt") + POP
    setup += assign(get(holder, "popupBack"), "onRelease", function(call(owner, "PressedCancel") + POP))
    setup += assign(get(holder, "popupAccept"), "onRelease", function(accept))
    # Extend SetButtonInternal and PopupSetupInternal from the end backwards.
    for end, size, patch in ((0x7CD, 0x76F, bind), (0x571, 0x3B1, setup)):
        length, = struct.unpack_from("<H", body, code + size)
        struct.pack_into("<H", body, code + size, length + len(patch))
        body[code + end:code + end] = patch
    for field in (code - 14, code - 4):
        size, = struct.unpack_from("<I", body, field)
        struct.pack_into("<I", body, field, size + len(bind) + len(setup))


def patch_flicker(body):
    # HudHolder's EnterFrame script picks a random alpha and uses it when
    # above 60. Keep the random draw and both original branches, but only
    # take the translucent branch with Film Grain enabled.
    tag = 0x2A8FC - 8
    test = 0x2A96F - 8
    if (struct.unpack_from("<HI", body, tag) != (26 << 6 | 63, 166)
            or body[tag + 12:tag + 22] != b"HudHolder\0"
            or struct.unpack_from("<II", body, tag + 28) != (2, 132)
            or body[test:test + 15] != push(60) + b"\x67\x12\x9d\x02\x00\x14\x00"):
        raise ValueError("Unexpected WET HUD flicker script")
    gate = host("filmGrain") + b"\x10"  # (clipAlpha > 60) && filmGrain
    body[test + 9:test + 9] = gate
    struct.pack_into("<I", body, tag + 2, 166 + len(gate))
    struct.pack_into("<I", body, tag + 32, 132 + len(gate))


def patch_movie(cfx):
    size, = struct.unpack_from("<I", cfx, 4)
    body = bytearray(zlib.decompress(cfx[8:])[:size - 8])
    if cfx[:4] != b"CFX\x09" or size != 0x41EF2 or body[-4:] != b"\x40\0\0\0":
        raise ValueError("Unexpected WET HUD timeline")
    patch_prompt(body)
    patch_flicker(body)
    action = timing()
    # Insert DoAction immediately before the original ShowFrame and End.
    body = body[:-4] + struct.pack("<HI", 12 << 6 | 63, len(action)) + action + body[-4:]
    return cfx[:4] + struct.pack("<I", len(body) + 8) + zlib.compress(body + bytes(-len(body) % 1024), 9)


def patch_chunk(raw):
    asset, kind = struct.unpack_from(">II", raw, HUD)
    pos, length, deps, count = struct.unpack_from(">4I", raw, HUD + 16)
    if (asset, kind, pos, length, deps, count) != (0xD88E9E5B, 0x04D00001, 45, 0x199AB, 0x199D8, 127):
        raise ValueError("Unexpected WET player HUD asset")
    movie = patch_movie(raw[HUD + pos:HUD + pos + length])

    # The movie borders the dependency table. Shift only the table and
    # first texture name into their existing padding. All DDS payloads and
    # all other assets remain at their original guest offsets.
    delta = (max(0, len(movie) - length) + 15) & ~15
    name, n, tex = struct.unpack_from(">3I", raw, HUD + deps)
    if name != deps + count * 28 or name + n + delta > tex:
        raise ValueError("Patched HUD exceeds available movie space")
    start = HUD + deps
    raw[start + delta:HUD + name + n + delta] = raw[start:HUD + name + n]
    struct.pack_into(">I", raw, start + delta, name + delta)
    for i in range(count):
        # Each texture has two references to its own dependency record.
        entry = start + delta + 28 * i + 20
        old = entry - HUD - delta
        if struct.unpack_from(">II", raw, entry) != (old, old):
            raise ValueError("Unexpected WET HUD texture reference")
        struct.pack_into(">II", raw, entry, old + delta, old + delta)
    struct.pack_into(">II", raw, HUD + 20, len(movie), deps + delta)
    raw[HUD + pos:HUD + pos + len(movie)] = movie


def make_archive(data):
    if hashlib.sha256(data).hexdigest() != SOURCE:
        raise ValueError("Unsupported WET global archive")
    offset = 32 + struct.unpack_from(">I", data, 0x40)[0]
    first, size = struct.unpack_from(">II", data, 0x5C)
    start = offset + first
    chunk = _unpack(data[start:start + size], BLOCK)
    patch_chunk(chunk)
    packed = _pack(chunk)
    if _unpack(packed, BLOCK) != chunk:
        raise ValueError("WET HUD did not round-trip")
    header = bytearray(data[:start])
    struct.pack_into(">I", header, 0x60, len(packed))
    return header + packed + data[start + size:]


def main():
    dest = ROOT / "pc/lu0/global.lu"
    result = make_archive((ROOT / "disc/lu0/global.lu").read_bytes())
    if dest.is_file() and dest.read_bytes() == result:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_suffix(".tmp")
    temp.write_bytes(result)
    temp.replace(dest)
    print(f"Built {dest}")


if __name__ == "__main__":
    main()
