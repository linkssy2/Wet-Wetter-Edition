"""Build private Xbox 360 WET menu overrides from the verified game disc."""
import hashlib
from pathlib import Path
import struct
import sys
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wet_archive import read_movie, write_movie

ROOT = Path(__file__).resolve().parents[1] / "assets"
MOVIES = {
    "startmenu": "6de44a79ab643acba4aa4b6c023a5ad4c2374a5ccc27b37afd469a2a81b47877",
    "pausemenu": "51efdbecf7fb90f52352c75971f5fc6a03b1ce8253b471a688ea624700df2dcc",
    "extracontent": "666dd11347cb7ddf828992f33363d58de99fec6b935e734adfb2997ec1a6f5d4",
}

# AVM1 instructions for the title's existing CMenu and CMenuItem classes.
POP, NOT, EQ = b"\x17", b"\x12", b"\x49"


def u16(n):
    return struct.pack("<H", n)


def long(op, data):
    return bytes([op]) + u16(len(data)) + data


def push(v):
    if isinstance(v, bytes):
        return v
    if isinstance(v, str):
        return long(0x96, b"\0" + v.encode("ascii") + b"\0")
    return long(0x96, b"\7" + struct.pack("<i", v))


def reg(n):
    return long(0x96, bytes([4, n]))


def store(n, expression):
    return expression + long(0x87, bytes([n])) + POP


def get(obj, *path):
    return obj + b"".join(push(key) + b"\x4e" for key in path)


def assign(obj, key, value):
    return obj + push(key) + push(value) + b"\x4f"


def call(obj, name, *args):
    return b"".join(push(a) for a in reversed(args)) + push(len(args)) + obj + push(name) + b"\x52"


def host(op, *args):
    api = get(push("flash") + b"\x1c", "external", "ExternalInterface")
    return call(api, "call", "wetPC", op, *args)


def when(test, code):
    return test + NOT + long(0x9D, struct.pack("<h", len(code))) + code


def function(body):
    # DefineFunction2, no arguments, r1=this, r2..5 are locals.
    return long(0x8E, b"\0\0\0\x06\x29\0" + u16(len(body))) + body


def option_sliders(menu):
    # Mirror CMenu.init's attachMovie call without registering another menu
    # with the gamepad. Only the first two rows can switch to a slider.
    holder = get(menu, "menuItemHolder_mc")
    install = b""
    for i in range(2):
        row = get(menu, "buttons", i)
        name = f"wetSlider{i}"
        props = (push("_x") + push(100) + push("_y") + get(row, "_y") +
                 push("idx") + push(i) + push("btnSelected") + push(0) +
                 push("btnIdentifier") + push("TenStepsButton_mc") +
                 push("_parentMenu") + menu + push("_visible") + push(0) +
                 push(7) + b"\x43")
        install += assign(menu, f"wetRow{i}", row)
        install += assign(menu, name, call(holder, "attachMovie", "TenStepsButton_mc", name,
                                           call(holder, "getNextHighestDepth"), props))
    return install


def refresh(pause):
    menu, status, button, label, level = map(reg, (1, 2, 3, 4, 5))
    title = get(menu, "_parent", "title_mc", "caption_txt") if pause else get(menu, "title_txt")
    text = get(button, "caption_txt")
    # Restore all five real buttons before moving focus out of a shorter page.
    paint = b""
    for i in (3, 4):
        paint += assign(get(menu, "buttons"), i, get(menu, f"wetRow{i}"))
    # 1 repaints without moving focus. 2..6 select row 0..4.
    paint += when(status + push(1) + b"\x67", call(menu, "setButtonFocus", status + push(2) + b"\x0b") + POP)
    paint += store(4, host("title"))
    paint += when(label + push("") + EQ, store(4, get(menu, "wetTitle")))
    paint += assign(title, "text", label)
    for i in range(5):
        if i < 2:
            row, slider = get(menu, f"wetRow{i}"), get(menu, f"wetSlider{i}")
            paint += store(5, host("slider", i))
            active = level + push(-1) + b"\x67"
            paint += assign(row, "_visible", active + NOT) + assign(slider, "_visible", active)
            paint += store(3, row)
            paint += when(active, store(3, slider) + assign(slider, "wetLevel", level))
            paint += assign(get(menu, "buttons"), i, button)
            paint += assign(button, "btnSelected", get(menu, "currentFocus") + push(i) + EQ)
        else:
            paint += store(3, get(menu, "buttons", i))
        paint += store(4, host("label", i))
        if i >= 3:
            paint += assign(button, "_visible", label + push("") + EQ + NOT)
        if pause and i == 3:
            secondary = get(button, "caption02_txt")
            paint += assign(secondary, "text", "")
            paint += when(label + push("") + EQ, assign(secondary, "text", get(button, "wetSecond")))
        paint += when(label + push("") + EQ, store(4, get(button, "wetLabel")))
        paint += assign(text, "text", label)
        paint += call(button, "enable", "init") + POP
        if i == 3:
            paint += when(get(button, "wetDisabled") + host("storage", i) + b"\x10",
                          call(button, "disable", "init") + POP)
    # CMenu.focusPrevNextButton wraps using buttons.length. Hidden movie
    # clips must also leave that array for keyboard and controller navigation.
    paint += assign(get(menu, "buttons"), "length", host("rows"))
    tick = store(2, host("tick", get(menu, "currentFocus"), int(pause)))
    tick += when(status, paint)
    return function(tick)


def patch_options(code, pause):
    # Offsets are relative to the DoInitAction program, after its sprite id.
    # Insert into the Xbox branch only. Rebase the PS3 jump and enclosing
    # functions/class guards, leaving original screen transitions intact.
    data = bytearray(code)

    def extend(pos, delta):
        size, = struct.unpack_from("<H", data, pos)
        struct.pack_into("<H", data, pos, size + delta)

    if pause:
        outer, body, end, jump, array, select = 0x3FC, 0x46C, 0x6ED, 0x52A, 0x571, 0x973
        struct.pack_into("<i", data, array + 10, 12)
        struct.pack_into("<i", data, array + 17, 60)
    else:
        outer, body, end, jump, array, select = 0x3BB, 0x42B, 0x5E4, 0x4CD, 0x4E8, 0x758
        struct.pack_into("<i", data, array + 17, 92)
    if (data[outer], data[jump], data[array], data[end], data[select]) != (0x9D, 0x99, 0x96, 0x4F, 0x96):
        raise ValueError("Unexpected WET options program")
    extra = call(reg(4 if pause else 3), "push", "$$SharedMenu_controlslayout") + POP
    if pause:
        extra += call(reg(3), "push", "MenuPauseButton_mc") + POP
    menu = get(reg(1), "menu_mc")
    title = get(reg(1), "title_mc", "caption_txt") if pause else get(menu, "title_txt")
    install = assign(menu, "wetTitle", get(title, "text"))
    for i in range(5):
        button = get(menu, "buttons", i)
        if i >= 3:
            install += assign(menu, f"wetRow{i}", button)
        install += assign(button, "wetLabel", get(button, "caption_txt", "text"))
        if i == 3:
            install += assign(button, "wetDisabled", get(button, "btnDisabled"))
            if pause:
                install += assign(button, "wetSecond", get(button, "caption02_txt", "text"))
    install += option_sliders(menu)
    install += host("init") + POP + assign(menu, "onEnterFrame", refresh(pause))
    # The stock transition switch consumes r3 (AV, gameplay, controls or
    # storage). Restore the parent category for _defaultFocus on return.
    switch = select + 0x40
    if data[switch:switch+9] != bytes.fromhex("96 02 00 04 04 87 01 00 00"):
        raise ValueError("Unexpected WET options selection switch")
    data[switch+4] = 3
    handled = call(reg(1), "playSound", "menu_select") + POP + long(0x96, b"\x03") + b"\x3e"
    route = store(3, host("select", reg(4))) + when(reg(3) + push(99) + EQ, handled)
    route += store(4, push(3)) + when(reg(3) + push(0) + EQ, store(4, push(1)))
    activate = when(get(reg(1), "isActivated"), route)
    extend(outer + 3, len(extra) + len(install) + len(activate))
    extend(body - 2, len(extra) + len(install))
    extend(jump + 3, len(extra))
    extend(select - 2, len(activate))
    data[select:select] = activate
    data[end:end] = install
    data[array:array] = extra
    return data


def slider_handlers():
    """Drive the stock ten-step sliders through their normal callbacks."""
    item = reg(1)
    menu = get(item, "_parentMenu")
    idx = get(item, "idx")
    dx = get(item, "_xmouse") + get(item, "wetOrigin") + b"\x0b"
    drag = b""
    for step, event in ((10, "onMenuIncrease"), (-10, "onMenuDecrease")):
        crossed = dx + push(step) + (b"\x67" if step > 0 else b"\x48")
        advance = assign(item, "wetMoved", 1)
        advance += assign(item, "wetOrigin", get(item, "wetOrigin") + push(step) + b"\x47")
        advance += call(menu, "broadcastMessage", event, get(menu, "buttonCaptions", idx), item, idx) + POP
        drag += when(crossed, advance)
    begin = assign(item, "wetMoved", 0) + assign(item, "wetOrigin", get(item, "_xmouse"))
    begin += assign(item, "onEnterFrame", function(drag))
    finish = assign(item, "onEnterFrame", long(0x96, b"\x03"))
    release = finish + when(get(item, "wetMoved") + NOT, call(item, "wetClick") + POP)
    install = assign(item, "wetClick", get(item, "onRelease"))
    install += assign(item, "onPress", function(begin))
    install += assign(item, "onRelease", function(release))
    install += assign(item, "onReleaseOutside", function(finish))
    # CMenu calls enable() on focus changes too. Reapply the arrow bounds
    # on custom sliders only. Stock A/V owns its own control levels.
    level = get(item, "wetLevel")
    # Use the bar's own bounds, including the angle and scale of the menu.
    # A press on either arrow steps once. A bar press or drag sets the level.
    bounds = reg(2)
    measure = store(2, call(get(item, "tenSteps_normal_mc"), "getBounds", item))
    offset = get(item, "_xmouse") + get(bounds, "xMin") + b"\x0b"
    width = get(bounds, "xMax") + get(bounds, "xMin") + b"\x0b"
    fraction = offset + width + b"\x0d"
    slide = measure + host("slide", idx, fraction) + POP
    press = measure + store(3, fraction)
    press += when(reg(3) + push(0) + b"\x48", host("adjust", idx, -1) + POP)
    press += when(reg(3) + push(1) + b"\x67", host("adjust", idx, 1) + POP)
    inside = reg(3) + push(0) + b"\x48" + NOT + reg(3) + push(1) + b"\x67" + NOT + b"\x10"
    press += when(inside, host("slide", idx, reg(3)) + POP + assign(item, "onEnterFrame", function(slide)))
    custom = call(item, "setControlLevel", level) + POP
    custom += assign(item, "onPress", function(press)) + assign(item, "onRelease", function(finish))
    install += when(level + long(0x96, b"\x03") + EQ + NOT, custom)
    return when(get(item, "tenSteps_normal_mc"), install)


def patch_quit(body):
    # CMainMenuScreen. Reuse the angled Navigate footer and its embedded font
    # so all four carousel animations and the Resume shortcut stay intact.
    tag = 0x943F9
    start = tag + 8
    if (struct.unpack_from("<HI", body, tag) != (59 << 6 | 63, 0x1102)
            or body[start + 0x512:start + 0x517] != bytes.fromhex("9d0200e70b")
            or body[start + 0xD1F:start + 0xD24] != bytes.fromhex("9d0200b603")
            or struct.unpack_from("<H", body, start + 0x580)[0] != 0x159):
        raise ValueError("Unexpected WET main menu")
    screen = reg(1)
    nav = get(screen, "navigate_mc")
    quit = get(screen, "wetQuit")
    text = get(quit, "caption_txt")

    def caption(clip, label):
        field = get(clip, "caption_txt")
        return assign(field, "text", label) + call(field, "setImageSubstitutions", get(screen, "textSubstitutions")) + POP

    normal = caption(quit, "QUIT TO DESKTOP [Yg]")
    install = call(nav, "duplicateMovieClip", "wetQuit", call(screen, "getNextHighestDepth")) + POP
    install += assign(quit, "_x", 490) + assign(quit, "_y", 583)
    install += assign(text, "_x", -228) + assign(text, "_width", 230)
    install += assign(screen, "wetNavigate", get(nav, "caption_txt", "text")) + normal
    for event, color in (("onRollOver", 0xF4DDB6), ("onRollOut", 0x58736A)):
        install += assign(quit, event, function(assign(get(reg(1), "caption_txt"), "textColor", color)))

    # Y (F or a footer click) arms the button. Only another Y confirms.
    # Consume the cancel press before it can trigger a carousel action.
    done = long(0x96, b"\x03") + b"\x3e"
    armed = get(screen, "wetConfirmQuit")
    arm = assign(screen, "wetConfirmQuit", 1) + caption(quit, "CONFIRM QUIT [Yb]") + caption(nav, "CANCEL [Bg]")
    cancel = assign(screen, "wetConfirmQuit", 0) + normal + caption(nav, get(screen, "wetNavigate"))
    select = when(armed, host("quit") + POP + done)
    select += call(screen, "playSound", "menu_select") + POP + arm + done
    route = when(reg(4) + push("Y") + EQ, select) + when(armed, cancel + done)
    for pos, patch, fields in ((0xD24, route, (0xD0B, 0xD22)), (0x6C9, install, (0x580,))):
        for offset in (*fields, 0x515):
            at = start + offset
            struct.pack_into("<H", body, at, struct.unpack_from("<H", body, at)[0] + len(patch))
        body[start + pos:start + pos] = patch
    struct.pack_into("<I", body, tag + 2, 0x1102 + len(install) + len(route))


def patch_chapters(body):
    # The retail main carousel already opens Challenge Mode. Preserve the
    # Boneyard flag and the game's normal chapter names, scores and launch.
    # UpdateChapterSelectionStats already supplies GetLastLevelNumber() - 1.
    tag, modes = 0x7A913, 0x7CA56
    if (struct.unpack_from("<HI", body, tag) != (12 << 6 | 63, 0x4477)
            or body[modes:modes+16] != bytes.fromhex("96 0D 00 08 31 04 05 08 32 04 04 07 02 00 00 00")):
        raise ValueError("Unexpected WET Point Count program")
    # UpdateChallengesModes: pointscount_locked = false instead of register 4.
    body[modes+9:modes+11] = b"\x05\x00"


def patch_mix(body, pause):
    # WET already has a four-row Music / Voice / SFX / Subtitles layout.
    # Select it only inside this class so Film Scratch doesn't appear as
    # a second, conflicting video toggle under Audio. Leave game mode alone.
    if pause:
        start, refs = 0x86D82 + 8, (0x664, 0xD7D, 0x10C7, 0x1471, 0x181F)
        expected = bytes.fromhex("9604000401080b4e960200080c4e12")
    else:
        start, refs = 0x91AEA + 8, (0x696, 0xD49, 0x1093, 0x143D, 0x17EB)
        expected = bytes.fromhex("9604000401080d4e960200080e4e12")
    for offset in refs:
        at = start + offset
        if body[at:at + 18] != expected + b"\x9d\x02\x00":
            raise ValueError("Unexpected WET audio menu")
        # Consume the predicate as usual and fall through on either outcome.
        struct.pack_into("<h", body, at + 18, 0)


def hover_handler(row):
    return assign(row, "onRollOver", function(
        when(get(reg(1), "btnDisabled") + NOT,
             call(get(reg(1), "_parentMenu"), "setButtonFocus", get(reg(1), "idx")) + POP)))


def outfit_handlers():
    # The unused OutfitScreen_mc has empty preview frames and no Back button.
    # Keep CExtraScreen's artwork, prompts, native CMenu and active pointer.
    screen, index, equipped = reg(1), reg(3), reg(4)
    menu = get(screen, "menu_mc")
    title = get(menu, "title_txt")
    rows = get(menu, "buttons")
    active = get(screen, "wetOutfits")
    last = get(screen, "wetLast")
    done = long(0x96, b"\x03") + b"\x3e"

    # Preserve the localized captions and signed-out Achievements state.
    enter = store(4, host("outfit")) + assign(screen, "wetOutfits", 1)
    enter += assign(screen, "wetTitle", get(title, "text"))
    enter += assign(title, "text", call(screen, "getString", "$$FrontEndMenu_outfits"))
    enter += assign(screen, "wetDisabled", get(rows, 2, "btnDisabled"))
    enter += assign(screen, "wetLast", get(rows, 4)) + assign(last, "_visible", 0)
    enter += assign(rows, "length", 4)
    leave = assign(screen, "wetOutfits", 0) + assign(title, "text", get(screen, "wetTitle"))
    leave += assign(rows, 4, last) + assign(last, "_visible", 1)
    leave += assign(get(rows, 2), "btnDisabled", get(screen, "wetDisabled"))
    paint = b""
    # Match the dormant outfit IDs in COutfitScreen, including the row that
    # was disabled in the prototype. Only accept changes on explicit select.
    for i, name in enumerate(("DEFAULT", "TORTURED", "WORKOUT", "WOUNDED")):
        row = get(rows, i)
        field = get(row, "caption_txt")
        enter += assign(row, "wetLabel", get(field, "text"))
        leave += assign(field, "text", get(row, "wetLabel"))
        paint += assign(field, "text", name)
        paint += when(equipped + push(i) + EQ, assign(field, "text", name + " - EQUIPPED"))
        paint += call(row, "enable", "init") + POP
    change = when(active, store(4, host("setOutfit", index)))
    change += when(active + NOT, enter) + paint
    change += call(menu, "setButtonFocus", equipped) + POP
    change += call(screen, "playSound", "menu_select") + POP + done
    leave += call(menu, "setButtonFocus", 4) + POP + done
    return when(active + index + push(4) + EQ + b"\x11", change), when(active, leave)


def patch_extra(body):
    tag = 0x7EC4C
    start = tag + 8
    code = body[start:start + 0xAAB]
    if (struct.unpack_from("<HI", body, tag) != (59 << 6 | 63, 0xAAD) or
            code[0x39E:0x3A3] != b"\x9d\x02\x00\x06\x07" or
            code[0x4B5:0x4C6] != bytes.fromhex("96 0d 00 08 0f 08 1c 08 10 08 11 07 04 00 00 00 42") or
            code[0x64D:0x654] != u16(0x63) + reg(3) or
            code[0x763:0x768] != bytes.fromhex("9d 02 00 4f 02") or
            code[0xA27:0xA2C] != bytes.fromhex("99 02 00 59 00")):
        raise ValueError("Unexpected WET Extra Content class")
    # InitArray pops captions in reverse. Push Outfits first to append row
    # five after Credits and center the taller list in the Xbox branch.
    code[0x4C1] = 5
    code[0x4DC] = 57
    select, back = outfit_handlers()
    # Rebase enclosing functions and branches across each insertion. Back
    # enters the new handler only after the game's B/BACK/CIRCLE test.
    for pos, patch, fields in (
            (0xA2C, back, (0x9E0, 0x9F7, 0xA2A)),
            (0x768, select, (0x74F, 0x766)),
            (0x64F, hover_handler(reg(2)), (0x64D,)),
            (0x4B5, push("$$FrontEndMenu_outfits"), (0x40C, 0x4B3))):
        for field in (*fields, 0x3A1):
            length, = struct.unpack_from("<H", code, field)
            struct.pack_into("<H", code, field, length + len(patch))
        code[pos:pos] = patch
    body[start:start + 0xAAB] = code
    struct.pack_into("<I", body, tag + 2, len(code) + 2)
    # A smaller deflate buffer keeps the movie within its original record.
    obj = zlib.compressobj(9, memLevel=7)
    packed = obj.compress(body[8:] + bytes((8 - len(body)) % 1024)) + obj.flush()
    return body[:4] + struct.pack("<I", len(body)) + packed


def patch_movie(cfx, pause, extra=False):
    if cfx[:4] != b"CFX\x08":
        raise ValueError("Unexpected Scaleform version")
    size, = struct.unpack_from("<I", cfx, 4)
    body = bytearray(cfx[:8] + zlib.decompress(cfx[8:]))[:size]
    if extra:
        return patch_extra(body)
    patch_mix(body, pause)
    # Enable hover on CMenuItem and CPauseMenuItem. Both already own the
    # click handler. Follow their parent CMenu's normal focus animation.
    hover = hover_handler(reg(1))
    hover += slider_handlers()
    for at, outer, fn, end in ((0x8ED5E if pause else 0x9B237, 0x315, 0x799, 0xD17),
                               (0x8D062 if pause else 0x9953B, 0x382, 0x763, 0xC0F)):
        start = at + 8
        if body[start + outer] != 0x9D or body[start + end] != 0x4F:
            raise ValueError("Unexpected menu item program")
        for pos, fmt in ((at + 2, "<I"), (start + outer + 3, "<H"), (start + fn - 2, "<H")):
            struct.pack_into(fmt, body, pos, struct.unpack_from(fmt, body, pos)[0] + len(hover))
        body[start + end:start + end] = hover
    if not pause:
        patch_quit(body)
    tag = 0x8618B if pause else 0x9359D
    header, length = struct.unpack_from("<HI", body, tag)
    if header != (59 << 6 | 63) or length != (0xBB9 if pause else 0x9EE):
        raise ValueError("Missing WET options class")
    code = patch_options(body[tag + 8:tag + 6 + length], pause)
    body[tag + 8:tag + 6 + length] = code
    struct.pack_into("<I", body, tag + 2, len(code) + 2)
    if not pause:
        patch_chapters(body)
    return cfx[:4] + struct.pack("<I", len(body)) + zlib.compress(body[8:] + bytes((8 - len(body)) % 1024), 9)


def main(root=ROOT, output=None):
    for name, sha in MOVIES.items():
        src = root / "disc/lu0" / (name + ".lu")
        dest = (output or root / "pc/lu0") / src.name
        if hashlib.sha256(src.read_bytes()).hexdigest() != sha:
            raise ValueError(f"Unsupported WET archive: {src}")
        movie = patch_movie(read_movie(src), name == "pausemenu", name == "extracontent")
        if dest.is_file() and read_movie(dest) == movie:
            continue
        temp = dest.with_suffix(".tmp")
        write_movie(src, movie, temp)
        if read_movie(temp) != movie:
            raise ValueError(f"Menu did not round-trip: {temp}")
        temp.replace(dest)
        print(f"Built {dest}")


if __name__ == "__main__":
    main()
