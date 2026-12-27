"""Check D3D12 package results against the private chapter sweep one record at a time."""
import argparse
import json
import math
import struct
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed_cache import ROOT, SH, PH, SHADER, PIPELINE, digest, hash64, require

REFERENCE = ROOT / "evidence/ragdoll01/cache/reference"


def wounded_draw(keys):
    # Wounded reuses the gameplay shirt shaders with a triangle list. The
    # only change to its captured D3D12 state is strip_cut (word 18).
    strip = next((key for key in keys if hash64(key) == 0x912524B7547D5478), None)
    require(strip is not None, "Missing WET shirt pipeline")
    triangles = strip[:88] + bytes(4) + strip[92:]
    require(hash64(triangles) == 0xF55DA91992B1A34C and triangles not in keys,
            "Unexpected Wounded outfit pipeline")
    return strip, triangles


def records(stream, shader, stop=None):
    header, layout = (SH, SHADER) if shader else (PH, PIPELINE)
    require(stream.read(8) == header, f"Wrong format in {stream.name}")
    while stop is None or stream.tell() < stop:
        data = stream.read(layout.size)
        if not data and stop is None:
            break
        require(len(data) == layout.size, "Incomplete cache record")
        row = layout.unpack(data)
        if shader:
            size, driver = row[2], 0
        else:
            size, driver = row[1] + row[2], row[3]
            data = layout.pack(row[0], row[1], row[2], 0, row[4])
        require(0 < size < 32 * 1024 * 1024, "Bad shader size")
        pos = stream.tell()
        payload = stream.read(size)
        require(len(payload) == size, "Incomplete shader program")
        if driver:
            require(stream.seek(driver, 1) <= Path(stream.name).stat().st_size, "Truncated driver blob")
        yield row[0], pos, data, payload, driver
    require(stop is None or stream.tell() == stop, "Preparation prefix ends inside a record")


def check(cache, mode, reference=REFERENCE, render_scale=1.0):
    require(math.isfinite(render_scale) and render_scale > 0 and (mode == "prepared" or render_scale == 1.0),
            "Scaled verification requires a positive scale and prepared mode")
    manifest = json.loads((reference / "manifest.json").read_bytes())
    receipt = cache.parent / ".wet-ready.json"
    prefix = json.loads(receipt.read_bytes())["cache"] if mode == "prepared" and receipt.is_file() else {}
    for file, shader, minimum in (("shaders.bin", True, 3074), ("pipelines.bin", False, 3308)):
        setup_count = manifest[file].get("prepared", minimum)
        require(isinstance(setup_count, int) and minimum <= setup_count <= manifest[file]["records"],
                f"Invalid preparation count for {file}")
        baseline = reference / file
        require(digest(baseline) == manifest[file]["sha256"], "Changed starter")
        with baseline.open("rb") as source, (cache / file).open("rb") as actual:
            offsets = {}
            for key, pos, header, payload, driver in records(source, shader):
                require(not driver and key not in offsets, "Unexpected private record")
                offsets[key] = (pos, header)
            require(len(offsets) == manifest[file]["records"], "Starter count mismatch")
            triangles = None
            if not shader and reference == REFERENCE:
                strip, triangles = wounded_draw(offsets)
                pos, header = offsets[strip]
                offsets[triangles] = (pos, triangles + header[len(strip):])
                setup_count += 1
            scaled = set()
            if not shader and render_scale != 1.0:
                # At 1x sampling a scaled scene also needs variants of the
                # prepared draws with nonzero slope bias. Keep all base keys.
                excluded = set(manifest[file]["outside_setup"])
                for key, (pos, header) in list(offsets.items()):
                    slope, = struct.unpack_from("<f", key, 76)
                    if not slope or f"{hash64(key):016x}" in excluded:
                        continue
                    variant = key[:76] + struct.pack("<f", slope * render_scale) + key[80:]
                    if variant == key:
                        continue
                    require(variant not in offsets, "Duplicate scaled draw")
                    offsets[variant] = (pos, variant + header[len(key):])
                    scaled.add(variant)
                setup_count += len(scaled)
            seen = set()
            for key, _, header, payload, _ in records(actual, shader, prefix[file][0] if prefix else None):
                require(key in offsets and key not in seen, f"Unexpected key {key} in {file}")
                pos, original = offsets[key]
                source.seek(pos)
                require(header == original and source.read(len(payload)) == payload, f"Changed bytes for {key} in {file}")
                seen.add(key)
            require(triangles is None or triangles in seen, "Missing Wounded outfit pipeline")
            require(scaled <= seen, "Missing scaled scene draws")
            print(f"{file} {len(seen)}/{len(offsets)} records match the chapter sweep byte for byte")
            if mode == "partial":
                require(len(seen) >= setup_count, "Missing prepared entries")
            else:
                require(len(seen) == (len(offsets) if mode == "played" else setup_count), "Unexpected coverage")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prepared", "partial", "played"])
    parser.add_argument("cache", type=Path)
    parser.add_argument("--reference", type=Path, default=REFERENCE, help="verified private chapter sweep for this translator revision")
    parser.add_argument("--render-scale", type=float, default=1.0, help="1x sampling with scaled slope bias")
    args = parser.parse_args()
    check(args.cache, args.mode, args.reference, args.render_scale)
