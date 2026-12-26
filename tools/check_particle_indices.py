"""Check WET's four-corners-per-particle vertex fetches in full F3 captures.

Observed inputs are the captured HLSL, constants, draw ranges, stream sizes
and the unmodified guest shader words. Index counts are calculated from
these inputs, not measured GPU reads, hardware counters or a pixel test.
"""
import argparse
from collections import Counter
from pathlib import Path
import re
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed_cache import ROOT, digest, hash64, require
from wet_shaders import INPUT_SHA256


def vertex_fetches(code):
    # ParseControlFlow and EmitExec in sdk/runtime/gpu/shaders.cpp. Two
    # 48-bit control instructions share a slot. Only EXEC's fetch bits
    # distinguish vfetch from unrelated ALU words with the same low bits.
    slots = list(struct.iter_unpack("<III", code))
    limit = len(slots)
    for i in range(2 * limit):
        if i // 2 >= limit:
            break
        x, y, z = slots[i // 2]
        cf = (y >> 16 | z << 16) if i & 1 else (x | (y & 65535) << 32)
        start, count = cf & 4095, (cf >> 12) & 7
        if cf >> 44 not in (1, 2, 3, 4, 5, 6, 13, 14) or not count:
            continue
        limit = min(limit, start)
        for k in range(count):
            if cf >> (16 + 2 * k) & 1:
                w0, w1, _ = slots[start + k]
                if w0 & 31 == 0:
                    yield w0, w1


def library(path):
    require(digest(path) == INPUT_SHA256, "Use the verified WET shader-inputs.dat")
    programs = {}
    with path.open("rb") as file:
        while header := file.read(8):
            stage, size = struct.unpack("<II", header)
            code = file.read(size)
            if stage == 0:
                programs[hash64(code)] = list(vertex_fetches(code))
    return programs


def inspect_shader(path, programs):
    source = path.read_text(encoding="utf-8")
    sites = re.findall(r"float4 fv = VertexFetch\(\d+, (.+)\);", source)
    # Restrict the test to the captured WET billboard path. The guest
    # scales the vertex ID in r0.x by a uniform and stores it in r0.y.
    scale = re.search(r"float4 s1 = r\[0\]\.xxxx;\s+float4 s2 = c\[(\d+)\]\.([xyzw])\2\2\2;"
                      r"[^{}]*float4 vt = xmul\(s1, s2\);[^{}]*r\[0\]\.y = vt\.y;", source)
    if not scale or not any("r[0].y" in expr for expr in sites):
        return None
    match = re.match(r"// Guest microcode ([\da-fA-F]+)", source)
    require(match and int(match[1], 16) in programs, f"Missing guest shader for {path}")
    ops = programs[int(match[1], 16)]
    require(len(ops) == len(sites) and all(
        w0 >> 30 == 1 and (w0 >> 5 & 127) == 0 and not (w1 & 0x40008000)
        for w0, w1 in ops), f"Expected full, unrounded guest fetches from r0.y in {path}")
    require("uint(max(int(round(index)), 0)) * d.y" in source, f"Review changed fetch arithmetic in {path}")
    mode = {"r[0].y": "legacy", "floor(r[0].y)": "fixed"}.get(sites[0])
    require(mode and len(set(sites)) == 1, f"Unexpected particle fetch expression in {path}")
    return match[1], scale[1], "xyzw".index(scale[2]), len(ops), mode


def check(frame, programs, expect):
    if frame.name == "draws.txt":
        frame = frame.parent
    trace = (frame / "draws.txt").read_text(encoding="utf-8")
    shaders, totals, ids = {}, Counter(), []
    print(frame, "draws.txt SHA-256", digest(frame / "draws.txt"))
    for row in re.split(r"(?m)^(?=\d{4,} )", trace):
        draw = re.match(r"(\d+) draw prim 13 count (\d+) .* vs ([\da-fA-F]+) ps ", row)
        if not draw:
            continue
        key = draw[3]
        if key not in shaders:
            shaders[key] = inspect_shader(frame / "shaders" / f"{key}.hlsl", programs)
        if not shaders[key]:
            continue
        guest, reg, lane, fetches, mode = shaders[key]
        label = f"{frame} draw {draw[1]} guest {guest}"
        uniform = re.search(rf"vs c{reg} (.+)", row)
        require(uniform and float(uniform[1].split()[lane]) == 0.25, f"Expected vertex ID * 0.25 at {label}")
        # The host expands each four-vertex quad into six indices. Count
        # distinct input vertices once, regardless of triangle reuse.
        records, remainder = divmod(int(draw[2]), 6)
        n = records * 4
        require(records and not remainder and f"vertices 0 to {n-1} base 0\n" in row,
                f"Unexpected quad range at {label}")
        spans = re.findall(r"vfetch \d+ offset \d+ stride (\d+).*?size (\d+)", row)
        require(len(spans) == fetches and all(int(size) == records * int(stride) > 0 for stride, size in spans),
                f"Expected one stream record per quad at {label}")
        ids.append(draw[1])
        totals[mode] += 1
        totals["vertices"] += n
        for vertex in range(n):
            # HLSL round and Python round both resolve exact ties to even.
            index = vertex * 0.25
            for name, record in (("legacy", round(index)), ("fixed", int(index))):
                totals[name + "_wrong"] += record != vertex // 4
                totals[name + "_outside"] += record >= records
    require(ids, "No matching particle draws. Use a full F3 frame with active effects")
    print(f"  Observed {len(ids)} quad draws between {ids[0]} and {ids[-1]}, {totals['vertices']} vertices")
    print("  Verified unrounded guest fetches at vertex ID * 0.25 for",
          " ".join(sorted({shader[0] for shader in shaders.values() if shader})))
    for name in ("legacy", "fixed"):
        print(f"  Observed {name} HLSL in {totals[name]} draws. Applying it to all draws predicts "
              f"{totals[name + '_wrong']} wrong records including {totals[name + '_outside']} past end")
    require(totals["legacy_outside"] and not totals["fixed_wrong"], "No discriminating particle sample")
    return totals[expect] == len(ids)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frames", nargs="+", type=Path, help="full F3 frame directory or draws.txt")
    parser.add_argument("--inputs", type=Path, default=ROOT / "evidence/portable/recipes/shader-inputs.dat")
    parser.add_argument("--expect", choices=("fixed", "legacy"), default="fixed",
                        help="use legacy only when verifying a known pre-fix negative control")
    args = parser.parse_args()
    try:
        programs = library(args.inputs)
        print(f"Guest input SHA-256 {INPUT_SHA256}. Index counts are calculated, not GPU measurements.")
        results = [check(frame, programs, args.expect) for frame in args.frames]
    except (OSError, ValueError, IndexError, struct.error) as error:
        parser.exit(2, f"INCONCLUSIVE {error}\n")
    print("PASS" if all(results) else "FAIL", "expected", args.expect, "particle fetches throughout")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
