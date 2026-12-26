"""Prepare private D3D12 starter files from a successful tools/smoke.py run."""
import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import struct
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "out/build/release"
OUT = ROOT / "assets/pc/starter"
IMAGE = "52a5c9f3a56de95584dd835475ff74b4d15e0cda"
SHADER = struct.Struct("<QQII")
PIPELINE = struct.Struct("<96sIIII")
SH = struct.pack("<4sI", b"DXIL", 2)
PH = struct.pack("<4sI", b"XSP2", PIPELINE.size)


def require(condition, error):
    if not condition:
        raise ValueError(error)


def hash64(data):
    """gpu::Hash64 with seed zero, sdk/runtime/gpu/compiler.cpp."""
    mul, mask = 0x9E3779B97F4A7C15, (1 << 64) - 1
    h = len(data) * mul & mask
    end = len(data) & ~7
    for word, in struct.iter_unpack("<Q", memoryview(data)[:end]):
        h = (h ^ word) * mul & mask
        h ^= h >> 29
    h = (h ^ int.from_bytes(data[end:], "little")) * mul & mask
    return h ^ (h >> 32)


def stage(code):
    require(len(code) >= 32 and code[:4] == b"DXBC", "Invalid DXBC header")
    version, size, count = struct.unpack_from("<III", code, 20)
    end = 32 + count * 4
    require(version == 1 and end <= size == len(code), "Invalid DXBC size")
    result = None
    for offset, in struct.iter_unpack("<I", code[32:end]):
        require(end <= offset <= size - 8, "Invalid DXBC chunk offset")
        tag, length = struct.unpack_from("<4sI", code, offset)
        require(offset + 8 + length <= size, "Incomplete DXBC chunk")
        if tag == b"DXIL":
            require(result is None and length >= 24, "Invalid DXIL program")
            model, result, words, magic, _, start, size_bc = struct.unpack_from("<HHI4sIII", code, offset + 8)
            require(model == 0x60 and result in (0, 1), "Expected a PS or VS 6.0 shader")
            require(length == words * 4 and magic == b"DXIL" and start >= 16 and size_bc >= 4
                    and 8 + start + size_bc <= length and code[offset+16+start:offset+20+start] == b"BC\xc0\xde",
                    "Invalid DXIL bitcode range")
    require(result is not None, "Missing DXIL program")
    return result


@lru_cache(maxsize=8192)
def shader_identity(code):
    # A chapter sweep repeatedly checks the same bytecode. Key by the full
    # immutable program so a different payload still gets its own validation.
    return hash64(code), stage(code)


def clean(shaders, pipelines):
    require(shaders.startswith(SH) and pipelines.startswith(PH), "Incompatible cache header")
    records, dxil, states = {}, {}, {}
    at = len(SH)
    while at < len(shaders):
        require(at + SHADER.size <= len(shaders), "Truncated shader record")
        key, _, size, checksum = SHADER.unpack_from(shaders, at)
        end = at + SHADER.size + size
        require(end <= len(shaders), "Truncated shader")
        code = shaders[at + SHADER.size:end]
        identity, shader_stage = shader_identity(code)
        require(identity & 0xFFFFFFFF == checksum, "Shader checksum mismatch")
        entry = shader_stage, code
        require(dxil.setdefault(identity, entry) == entry, "Conflicting DXIL identity")
        record = shaders[at:end]
        require(records.setdefault(key, record) == record, "Conflicting shader key")
        at = end
    at = len(PH)
    while at < len(pipelines):
        require(at + PIPELINE.size <= len(pipelines), "Truncated pipeline record")
        key, vs, ps, blob, reserved = PIPELINE.unpack_from(pipelines, at)
        at += PIPELINE.size
        end = at + vs + ps
        require(end + blob <= len(pipelines) and not reserved and not any(key[-4:]), "Invalid pipeline record")
        vertex, pixel = struct.unpack_from("<QQ", key)
        require(dxil.get(vertex) == (1, pipelines[at:at+vs]), "Vertex shader mismatch")
        require((not pixel and not ps) or dxil.get(pixel) == (0, pipelines[at+vs:end]), "Pixel shader mismatch")
        # Only DXIL and pipeline state survive. Never retain driver bytes, even on duplicate draws.
        record = PIPELINE.pack(key, vs, ps, 0, 0) + pipelines[at:end]
        require(states.setdefault(key, record) == record, "Conflicting pipeline key")
        at = end + blob
    require(records and states, "Empty D3D12 cache")
    return {"shaders.bin": (SH + b"".join(records[k] for k in sorted(records)), len(records)),
            "pipelines.bin": (PH + b"".join(states[k] for k in sorted(states)), len(states))}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_run(name):
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) and not Path(name).is_reserved(), "Invalid smoke run name")
    run = ROOT / "out/tests" / name
    require(run.resolve() == run, "Redirected smoke folder")
    report = json.loads((run / "run.json").read_text(encoding="utf-8"))
    require(Path(report["cwd"]) == run and Path(report["source"]) == BUILD and report["options"]["name"] == name,
            "Unexpected smoke run location")
    guest = report["sha256"]["WET.dll"]
    require(guest == digest(run / "WET.dll") == digest(BUILD / "WET.dll"), f"{name}: WET.dll hash mismatch")
    require(report["status"] == "passed" and report["exit"] == 0 and not report.get("forced"),
            f"{name}: smoke run did not finish cleanly")
    log = (run / "logs/wet.log").read_text(errors="replace")
    require(report["options"]["renderer"] == "d3d12" and "D3D12 adapter:" in log
            and f"default.xex SHA1 {IMAGE}" in log, "Expected WET base-disc D3D12 log")
    require("Exit (0)" in log and not re.search(r"present failed|guest trap at|exception [0-9A-F]{8} at|shader compile failed", log, re.I),
            "Unclean runtime log, inspect wet.log before collecting shaders")
    cache = run / "cache"
    return guest, clean((cache / "shaders.bin").read_bytes(), (cache / "pipelines.bin").read_bytes())


def prepare(name, check, also=()):
    guest, output = read_run(name)
    manifest = {"run": name, "image_sha1": IMAGE, "guest_sha256": guest, "driver_bytes": 0}
    if also:
        manifest["also"] = also
    for extra in also:
        other, records = read_run(extra)
        require(guest == other, "Cannot merge different guest builds")
        # Both inputs have been checked and stripped. Recheck the combined
        # records to catch conflicting keys before replacing either file.
        output = clean(*(output[f][0] + records[f][0][len(header):]
                         for f, header in (("shaders.bin", SH), ("pipelines.bin", PH))))
    for filename, (data, count) in output.items():
        manifest[filename] = {"records": count, "bytes": len(data), "hash64": f"0x{hash64(data):016x}",
                              "sha256": hashlib.sha256(data).hexdigest()}
    text = json.dumps(manifest, indent=2)
    if not check:
        require(OUT.resolve() == OUT, "Redirected starter folder")
        OUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=OUT) as folder:
            temp = Path(folder)
            for filename, (data, _) in output.items():
                (temp / filename).write_bytes(data)
                require(digest(temp / filename) == manifest[filename]["sha256"], "Staging checksum mismatch")
            (temp / "manifest.json").write_text(text + "\n", encoding="utf-8")
            for filename in (*output, "manifest.json"):
                (temp / filename).replace(OUT / filename)
    print(text)


def self_test():
    code = struct.pack("<4s16xIIII4sIHHI4sIII4s", b"DXBC", 1, 72, 1, 36, b"DXIL", 28,
                       0x60, 1, 7, b"DXIL", 0x100, 16, 4, b"BC\xc0\xde")
    shader = SHADER.pack(1, 2, len(code), hash64(code) & 0xFFFFFFFF) + code
    key = struct.pack("<Q88x", hash64(code))
    pipeline = PIPELINE.pack(key, len(code), 0, 7, 0) + code + b"PRIVATE"
    s, p = SH + shader, PH + pipeline
    result = clean(s + shader, p + pipeline)
    require(result["shaders.bin"] == (s, 1) and result["pipelines.bin"] ==
            (PH + PIPELINE.pack(key, len(code), 0, 0, 0) + code, 1), "Leaked driver bytes or duplicates")
    malformed = code[:-4] + b"junk"
    invalid = SH + SHADER.pack(1, 2, len(code), hash64(malformed) & 0xFFFFFFFF) + malformed
    for bad in [(s[1:], p), (s, p[1:]), (s[:-1], p), (s, p[:-1]), (s[:-1] + b"x", p), (invalid, p),
                (s, p[:-8] + b"xPRIVATE"), (s, p + b"x"), (SH, PH)]:
        try:
            clean(*bad)
        except ValueError:
            continue
        raise AssertionError("Accepted a malformed cache")
    print("Driver stripping, deduplication and nine malformed cache checks passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", nargs="?", help="completed D3D12 smoke run under out/tests")
    parser.add_argument("--also", action="append", default=[], metavar="RUN",
                        help="merge another verified route from the same guest")
    parser.add_argument("--check", action="store_true", help="report only, leave assets untouched")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
    elif not args.name:
        parser.error("Specify a smoke run name")
    else:
        try:
            prepare(args.name, args.check, args.also)
        except (OSError, ValueError, KeyError, TypeError) as error:
            parser.exit(1, f"Cannot prepare WET starter cache: {error}\n")
