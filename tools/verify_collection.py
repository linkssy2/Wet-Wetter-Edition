"""Compare prepared WET D3D12 records with the portable starter and optional replays."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed_cache import BUILD, IMAGE, OUT, PH, PIPELINE, ROOT, SH, SHADER, clean, digest, require


def index(cache):
    files = ("shaders.bin", "pipelines.bin")
    source = (cache / f for f in files)
    checked = clean(*(p.read_bytes() for p in source))
    records = {}
    programs = set()
    for filename, header, layout in zip(files, (SH, PH), (SHADER, PIPELINE)):
        data, count = checked[filename]
        at = len(header)
        table = records[filename] = {}
        while at < len(data):
            key, *fields = layout.unpack_from(data, at)
            n = fields[1] if layout is SHADER else fields[0] + fields[1]
            end = at + layout.size + n
            table[key] = hashlib.sha256(data[at:end]).digest()
            if layout is SHADER:
                programs.add(hashlib.sha256(data[at + layout.size:end]).digest())
            at = end
        require(len(table) == count and at == len(data), f"Invalid index for {filename}")
    print(cache, len(records[files[0]]), "shader variants,", len(programs), "unique programs,",
          len(records[files[1]]), "pipeline states")
    return records


def compare(want, cache, exact=False):
    actual = index(cache)
    for name, expected in want.items():
        missing = expected.items() - actual[name].items()
        extra = actual[name].items() - expected.items()
        print(name, len(missing), "missing,", len(extra), "additional")
        require(not missing and (not exact or not extra), f"Mismatch in {cache / name}")
    return actual


def check_sources(want, receipts):
    # Historical sweeps can predate a relink. Check against their own collecting
    # DLL and never use this audit to export records across different builds.
    routes = set()
    runs = 0
    for path in receipts:
        receipt = json.loads(path.read_bytes())
        require(receipt["image_sha1"] == IMAGE and not receipt["driver_bytes"], "Unexpected source receipt")
        for name in [receipt["run"], *receipt.get("also", [])]:
            require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name), "Invalid source run")
            folder = ROOT / "out/tests" / name
            require(folder.resolve() == folder, "Redirected run")
            report = json.loads((folder / "run.json").read_bytes())
            require(report["status"] == "passed" and report["exit"] == 0 and not report.get("forced")
                    and report["options"]["renderer"] == "d3d12" and Path(report["cwd"]) == folder
                    and report["sha256"]["WET.dll"] == receipt["guest_sha256"] == digest(folder / "WET.dll"),
                    f"Check source run {name}")
            for file, entries in index(folder / "cache").items():
                require(entries.items() <= want[file].items(), f"Missing records from {name}/{file}")
            if route := report["options"].get("route"):
                routes.add(route)
            runs += 1
    print(runs, "source runs fully included,", len(routes), "distinct routes", sorted(routes))


def verify():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh", type=Path, help="unplayed cache directory prepared from empty")
    parser.add_argument("--replay", action="append", default=[], help="require exact warm replay reuse")
    parser.add_argument("--sources", type=Path, nargs="+", help="verify inclusion of runs from prior seed receipts")
    args = parser.parse_args()
    manifest = json.loads((OUT / "manifest.json").read_bytes())
    require(manifest["image_sha1"] == IMAGE and manifest["driver_bytes"] == 0, "Unexpected image or driver data")
    want = index(OUT)
    for name, values in want.items():
        entry = manifest[name]
        require(len(values) == entry["records"] and entry["bytes"] == (OUT / name).stat().st_size
                and entry["sha256"] == digest(OUT / name), f"Starter manifest mismatch for {name}")
    if args.fresh:
        compare(want, args.fresh, exact=True)
    prepared = compare(want, BUILD / "cache")
    if args.sources:
        check_sources(want, args.sources)
    for name in args.replay:
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name), "Expected a test folder name")
        folder = ROOT / "out/tests" / name
        require(folder.resolve() == folder, "Expected private test folder")
        report = json.loads((folder / "run.json").read_bytes())
        require(report["status"] == "passed" and not report.get("forced") and report["exit"] == 0
                and report["options"]["warm"] and report["options"]["renderer"] == "d3d12"
                and Path(report["cwd"]) == folder, "Expected clean, warm D3D12 replay")
        log = (folder / "logs/wet.log").read_text(errors="replace")
        require(f"default.xex SHA1 {IMAGE}" in log and "D3D12 adapter:" in log and "Exit (0)" in log
                and not re.search(r"error: \S|ran out of descriptors|lost the GPU", log), "Check runtime log")
        for file in ("WET.exe", "WET.dll"):
            require(digest(BUILD / file) == report["release_sha256"][file], "Different release")
            require(digest(folder / file) == report["sha256"][file], "Staged binary changed")
        require(report["sha256"]["WET.dll"] == report["release_sha256"]["WET.dll"], "Guest mismatch")
        for file in want:
            require(report["sha256"]["cache/" + file] == digest(BUILD / "cache" / file), "Different cache")
        compare(prepared, folder / "cache", exact=True)


if __name__ == "__main__":
    try:
        verify()
    except (OSError, KeyError, ValueError, struct.error) as exc:
        sys.exit(str(exc))
