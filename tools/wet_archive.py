"""Read WET's menu movies and rebuild local .lu overlays.

The 20-bit LZX reader follows sdk/runtime/xex/lzx.cpp. The menu archives have
independent chunks, no reference dictionary and no Intel call translation.
"""
from array import array
from itertools import accumulate
from pathlib import Path
import struct
import sys

BLOCK = 0x100000
FRAME = 0x8000


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _decode(data, target):
    def words_at(pos):
        words = array("H", data[pos:] + bytes(4 + ((len(data) - pos) % 2)))
        if sys.byteorder != "little":
            words.byteswap()
        return words

    words = words_at(0)
    origin = bit = 0

    def read(n):
        nonlocal bit
        i, shift = divmod(bit, 16)
        code = (words[i] << 32 | words[i + 1] << 16 | words[i + 2]) >> (48 - shift - n)
        bit += n
        return code & ((1 << n) - 1)

    def huffman(lengths):
        top = max(lengths)
        lut = []
        for n in range(1, top + 1):
            for sym, length in enumerate(lengths):
                if length == n:
                    lut.extend([(sym, n)] * (1 << (top - n)))
            _check(len(lut) <= 1 << top, "oversubscribed LZX tree")

        def get():
            nonlocal bit
            i = bit >> 4
            code = (words[i] << 16 | words[i + 1]) >> (32 - (bit & 15) - top)
            sym, used = lut[code & ((1 << top) - 1)]
            bit += used
            return sym
        return get

    def read_lengths(lengths, start, end):
        pre = huffman([read(4) for _ in range(20)])
        while start < end:
            code = pre()
            if code == 17:
                n, val = 4 + read(4), 0
            elif code == 18:
                n, val = 20 + read(5), 0
            else:
                n = 1
                if code == 19:
                    n, code = 4 + read(1), pre()
                _check(code <= 16, "invalid LZX length code")
                val = (lengths[start] - code) % 17
            _check(start + n <= end, "invalid LZX length run")
            lengths[start:start + n] = [val] * n
            start += n

    main_lengths = [0] * (256 + 42 * 8)
    other_lengths = [0] * 249
    offsets = [1, 1, 1]
    extra = [max(0, min(17, (i - 2) // 2)) for i in range(42)]
    bases = [0] + list(accumulate(1 << x for x in extra))
    result = bytearray()
    _check(not read(1), "unexpected LZX translation flag")
    while len(result) < target:
        kind = read(3)
        size = read(24)
        end = len(result) + size
        _check(kind in (1, 2, 3) and size and end <= target, "invalid LZX block")
        if kind == 3:
            at = origin + (bit // 16 + 1) * 2
            _check(at + 12 + size <= len(data), "truncated LZX raw block")
            offsets = list(struct.unpack_from("<III", data, at))
            at += 12
            result += data[at:at + size]
            # Xbox framing resumes immediately after odd-sized raw data.
            origin = at + size
            words = words_at(origin)
            bit = 0
            continue
        if kind == 2:
            aligned = huffman([read(3) for _ in range(8)])
        read_lengths(main_lengths, 0, 256)
        read_lengths(main_lengths, 256, len(main_lengths))
        main = huffman(main_lengths)
        read_lengths(other_lengths, 0, len(other_lengths))
        other = huffman(other_lengths)
        while len(result) < end:
            s = main()
            before = len(result)
            if s < 256:
                result.append(s)
            else:
                slot, match = divmod(s - 256, 8)
                if match == 7:
                    match += other()
                match += 2
                if slot < 3:
                    offsets[0], offsets[slot] = offsets[slot], offsets[0]
                else:
                    n = extra[slot]
                    delta = (read(n - 3) << 3) + aligned() if kind == 2 and n >= 3 else read(n)
                    offsets = [bases[slot] + delta - 2, *offsets[:2]]
                off = offsets[0]
                _check(0 < off <= before and before + match <= end, "invalid LZX match")
                chunk = result[before - off:before - off + match]
                result += (chunk * ((match + off - 1) // off))[:match]
            if before >> 15 != len(result) >> 15:
                bit = (bit + 15) & ~15
    _check(bit <= (len(data) - origin) * 8, "truncated LZX stream")
    return result


def _unpack(block, size):
    pos = 0
    stream = bytearray()
    for at in range(0, size, FRAME):
        if at + FRAME >= size:
            _check(block[pos:pos + 3] == struct.pack(">BH", 255, size - at),
                   "invalid final LZX frame")
            pos += 3
        n = int.from_bytes(block[pos:pos + 2], "big")
        pos += 2
        _check(n and pos + n <= len(block) - 5, "invalid LZX frame")
        stream += block[pos:pos + n]
        pos += n
    _check(block[pos:] == bytes(5), "invalid LZX trailer")
    try:
        return _decode(stream, size)
    except IndexError as exc:
        raise ValueError("invalid LZX bitstream") from exc


def _pack(raw, literal_frames=2):
    # Leave room for framing in a 1 MiB input buffer. Encode trailing frames
    # as literals with a one-bit zero. Menus need two frames, scripts more.
    split = BLOCK - literal_frames * FRAME if len(raw) == BLOCK else len(raw)
    header = 3 << 28 | split << 4
    prefix = struct.pack("<HHIII", header >> 16, header & 65535, 1, 1, 1)
    packed = bytearray()
    for pos in range(0, len(raw), FRAME):
        frame = raw[pos:pos + FRAME]
        if pos < split:
            body = prefix + frame if pos == 0 else frame
        else:
            bits = ""
            if pos == split:
                # Type 1, then three trees. Pretree symbols 0,8,9,16 have
                # equal widths and encode initial lengths 0,9,8,1.
                pre = "".join("0010" if i in (0, 8, 9, 16) else "0000" for i in range(20))
                bits = "001" + f"{len(raw) - split:024b}"
                bits += pre + "11" + "01" * 254 + "10"
                bits += pre + "00" * (42 * 8)
                bits += pre + "11" * 2 + "00" * 247
            codes = ["0"] + [f"{257 + x:09b}" for x in range(1, 255)] + ["10000000"]
            bits += "".join(codes[b] for b in frame)
            bits += "0" * (-len(bits) % 16)
            body = array("H", (int(bits[i:i + 16], 2) for i in range(0, len(bits), 16)))
            if sys.byteorder != "little":
                body.byteswap()
            body = body.tobytes()
        if pos + FRAME >= len(raw):
            packed += struct.pack(">BH", 255, len(frame))
        packed += struct.pack(">H", len(body)) + body
    packed += bytes(5)
    _check(len(packed) <= BLOCK, "packed menu chunk exceeds 1 MiB")
    return packed


def _load(path):
    data = path.read_bytes()
    _check(len(data) >= 0x90 and data[:4] == b"\x03x36", "not an Xbox WET archive")
    hdr, kind, total, unit, count, table, repeat = struct.unpack_from(">7I", data, 0x40)
    start = 0x20 + hdr
    _check(kind == 2 and unit == BLOCK and table == 0x3C and count == repeat
           and count == (total + BLOCK - 1) // BLOCK and count in (4, 11, 26)
           and 0x5C + count * 4 + 24 <= start <= len(data), "unsupported WET menu layout")
    sizes = struct.unpack_from(f">{count}I", data, 0x5C)
    _check(min(sizes) >= 10 and sum(sizes) + start == len(data), "invalid WET chunk sizes")
    # Extra Content stores its movie first, followed by six other assets.
    extra = count == 26
    index = start - 24 * (7 if extra else 1)
    if extra:
        _check(start == 0x178 and total == 0x193521A and
               struct.unpack_from(">I", data, index - 8)[0] == 7, "unexpected Extra Content layout")
    asset, tag, _, length, record = struct.unpack_from(">5I", data, index)
    if extra:
        _check((asset, record, length) == (0x261E374B, 0, 0x192C480), "unsupported Extra Content asset")
    else:
        _check((asset, record) in ((0x3C053CCF, 0x1D300), (0x349EEA0F, 0))
               and record + length == total, "unsupported WET menu asset")
    _check(tag == 0x04D00001, "unsupported WET menu type")
    first = _unpack(data[start:start + sizes[0]], BLOCK)
    _check(first[record:record + 8] == data[index:index + 8], "menu asset ID mismatch")
    offset, size, deps = struct.unpack_from(">3I", first, record + 16)
    last_at = (count - 1) * BLOCK
    _check(42 < deps < BLOCK - record and size >= 8 and
           ((offset == (46 if extra else 42) and offset + size <= deps) or
            (not extra and last_at <= record + offset <= total - size)), "invalid CFX range")
    return data, start, sizes, total - last_at, first, record, record + offset, size


def read_movie(path: Path) -> bytes:
    """Return the original compressed Scaleform movie, including its CFX header."""
    data, _, sizes, tail, first, _, at, size = _load(path)
    block = first if at < BLOCK else _unpack(data[-sizes[-1]:], tail)
    movie = bytes(block[at % BLOCK:at % BLOCK + size])
    _check(movie.startswith(b"CFX"), "missing CFX signature")
    return movie


def write_movie(path: Path, cfx: bytes, dest: Path):
    """Write a separate overlay file. Preserve all texture and dependency offsets."""
    _check(path.resolve() != dest.resolve() and not (dest.exists() and path.samefile(dest)),
           "the overlay must be separate from the source")
    _check(cfx.startswith(b"CFX") and len(cfx) >= 8, "expected a compressed CFX movie")
    data, start, sizes, tail, first, record, at, size = _load(path)
    extra = len(sizes) == 26
    _check(at == record + (46 if extra else 42) and first[at:at + 3] == b"CFX", "expected the original menu")
    _check(not extra or len(cfx) <= size, "Extra Content movie exceeds original space")
    header = bytearray(data[:start])
    last = data[-sizes[-1]:]
    if len(cfx) <= size:
        first[at:at + len(cfx)] = cfx
    else:
        # The movie is the final asset. Extend only it and leave all internal
        # texture references intact. The chunk table need not grow.
        raw = _unpack(last, tail)
        raw += bytes(-len(raw) % 128)
        at = (len(sizes) - 1) * BLOCK + len(raw)
        _check(len(raw) + len(cfx) <= BLOCK, "CFX exceeds the final menu chunk")
        raw += cfx
        raw += bytes(-len(raw) % 128)
        total = (len(sizes) - 1) * BLOCK + len(raw)
        struct.pack_into(">I", header, 0x48, total)
        struct.pack_into(">I", header, start - 12, total - record)
        last = _pack(raw)
        struct.pack_into(">I", header, 0x5C + 4 * (len(sizes) - 1), len(last))
    struct.pack_into(">II", first, record + 16, at - record, len(cfx))
    packed = _pack(first)
    struct.pack_into(">I", header, 0x5C, len(packed))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(header + packed + data[start + sizes[0]:-sizes[-1]] + last)
