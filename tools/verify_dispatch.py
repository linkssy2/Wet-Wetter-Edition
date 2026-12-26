"""Check WET's Lua jump buffers, four local bctr tables and shader descriptor tail call."""
from hashlib import sha256
from pathlib import Path
import re
import struct
import tomllib

if not __debug__:
    raise SystemExit("Run without -O to keep assertions enabled")
root = Path(__file__).resolve().parents[1]
game = tomllib.loads((root / "config/game.toml").read_text())
out = root / game["xex"]["out"]
image = (root / "evidence/image.bin").read_bytes()  # xex_symbols --image assets/disc/default.xex
assert sha256(image).hexdigest() == "1f86c53282cf5efadb931274177a309533fe2528a29189f25db3c3b42c27149c"
base, entry = struct.unpack_from("<II", image)
assert (base, entry) == (0x82000000, game["xex"]["entry"])
mapping = (out / "ppc_func_mapping.cpp").read_bytes()
mapped = {int(a, 16) for a in re.findall(rb"\{0x([A-F0-9]{8})u, sub_\1, __imp__sub_\1\}", mapping)}
configured = {s["at"]: set(s["targets"]) for s in game["switch"]}


def read(va, fmt="I"):
    return struct.unpack_from(">" + fmt, image, 8 + va - base)


def address(high, low):
    assert high >> 16 == 0x3D80 and low >> 16 == 0x398C  # lis r12,hi then addi r12,r12,lo
    return ((high & 0xFFFF) << 16) + ((low & 0xFFFF) ^ 0x8000) - 0x8000


# Lua's protected call must resume the host frame after guest longjmp.
for site, symbol, target in ((0x82D5796C, "Crt_SetJmp", 0x831C2B50), (0x82D583E0, "Crt_LongJmp", 0x831C2E20)):
    assert game["symbols"][symbol] == target and target in mapped
    assert read(site)[0] == (0x48000001 | (target - site))
    assert f"#define SUB_{symbol} sub_{target:08X}" in (out / "image_symbols.h").read_text()
assert read(0x831C2E00, "3I") == (0x90030134, 0x90830130, 0xF8230090)  # LR, CR, SP
assert read(0x831C30F0, "4I") == (0x80A70134, 0x80870130, 0x7CA803A6, 0xE8270090)
assert any(b"setjmp(jump_82D5796C)" in p.read_bytes() for p in out.glob("ppc_recomp.*.cpp"))
print("Lua protected-call branch targets, saved LR/CR/SP and host setjmp verified.")

# Unsigned cmpli cr6 and its guard. The first function checks the limit again on the back edge.
assert read(0x82F784C0, "2I") == (0x2B0A001C, 0x4099ECD4)
assert read(0x83234F40)[0] == 0x557DA73E  # r29 is four bits
assert read(0x832C3AA0)[0] == 0x48008520  # out-of-range case jumps over the table
tables = [
    # bctr, parent .pdata range, compare, branch, instruction, index register
    (0x82F771C0, 0x82F77030, 0x82F78668, 0x82F770AC, 0x82F770C4, 0x41991404, 10),
    (0x830C73A0, 0x830C6E98, 0x830C7460, 0x830C7318, 0x830C7320, 0x419900BC, 9),
    (0x8323527C, 0x83234B58, 0x83235290, 0x83234F44, 0x83234F48, 0x41990078, 29),
    (0x832C3AC8, 0x832C3208, 0x832CC890, 0x832C3A98, 0x832C3A9C, 0x40990008, 11),
]
for pc, start, end, cmp, guard, branch, index in tables:
    limit = read(cmp)[0]
    assert limit >> 16 == (0x2B00 | index) and read(guard)[0] == branch
    count = (limit & 0xFFFF) + 1
    ins = list(read(pc - 36, "10I"))
    ins.remove(0x60000000)  # nop position varies
    ins.remove(0x5400083C | index << 21)  # slwi r0,index,1
    assert ins[2] == 0x7C0C022E  # lhzx r0,r12,r0, unsigned big-endian halfword
    assert ins[5:] == [0x7D8C0214, 0x7D8903A6, 0x4E800420]  # add, mtctr, bctr
    table, origin = address(*ins[:2]), address(*ins[3:5])
    targets = {origin + d for d in read(table, f"{count}H")}
    assert start in mapped and all(start <= a < end and a % 4 == 0 for a in targets)
    assert configured[pc] == targets, hex(pc)
    print(f"{pc:08X}  table {table:08X}  base {origin:08X}  {count} entries  {len(targets)} labels")

# The wrapper forwards r4 as a descriptor index. Three callers supply constants, six depend on guest state.
assert read(0x83310ECC, "4I") == (0x7C7F1B78, 0x7CA32B78, 0x80BF0000, 0x4801A591)
assert read(0x8332B468, "7I") == (0x3D608242, 0x1D44000C, 0x396B0F30, 0x396B0008,
                                 0x7D6A582E, 0x7D6903A6, 0x4E800420)
assert 0x8332B480 not in configured
callers = {  # bl -> last write to r4
    0x833025F0: (0x833025E8, 0x809D0050), 0x833026E8: (0x833026E0, 0x809C0000),
    0x833117E8: (0x833117E0, 0x7FC4F378), 0x833119EC: (0x833119DC, 0x3880000B),
    0x8331E590: (0x8331E58C, 0x809EFC70), 0x8332BCC4: (0x8332BCB4, 0x38800000),
    0x8332BE7C: (0x8332BE6C, 0x38800000), 0x83339BDC: (0x83339BD4, 0x7F84E378),
    0x83339D50: (0x83339D44, 0x7EC4B378),
}
for pc, (write, word) in callers.items():
    assert read(write)[0] == word and read(pc)[0] == 0x48000001 | ((0x83310EB8 - pc) & 0x03FFFFFC)
records = [read(0x82420F30 + i * 12, "3I") for i in range(48)]
assert read(0x82420F30 + 48 * 12, "15s") == (b"e:\\xenon\\mar09\\",)
assert [i for i, (_, _, t) in enumerate(records) if not t] == [4]
assert read(records[4][0], "3s") == (b"EI\0",)
functions = {t for _, _, t in records if t}
assert len(functions) == 16 and functions | {0x83310EB8, 0x8332B468} <= mapped

# Inspect emitted control flow too. Partition boundaries may change after regenerating.
sites = {pc for pc, *_ in tables} | {0x8332B480}
seen, calls = set(), set()
for i in range(game["xex"]["partitions"]):
    data = (out / f"ppc_recomp.{i}.cpp").read_bytes()
    if b"bl 0x83310EB8" in data:
        calls.update(int(pc, 16) for pc in re.findall(rb"// ([0-9A-F]{8}) bl 0x83310EB8", data))
    for pc in sites:
        marker = f"// {pc:08X} bcctr 20, 0".encode()
        if marker not in data:
            continue
        seen.add(pc)
        for body in data.split(marker)[1:]:
            first = body.strip().split(b"\n", 1)[0]
            if pc == 0x8332B480:
                assert b"return ppc_jump_ctr(ctx, base)" in first
                continue
            assert first.startswith(b"switch ("), hex(pc)
            cases = body.split(b"default:", 1)[0]
            jumps = re.findall(rb"case 0x([A-F0-9]{8})u: [^\n]*goto loc_\1;", cases)
            assert {int(a, 16) for a in jumps} == configured[pc], hex(pc)
assert seen == sites and calls == callers.keys()
print("Four local switches verified. 8332B480 has 16 mapped functions, EI null, six dynamic caller indices.")
