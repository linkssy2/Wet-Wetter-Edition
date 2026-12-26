"""Check a completed WET Chapter 1 replay. Review the captured pictures separately."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed_cache import BUILD, IMAGE, ROOT, clean, digest, require
from release.check_updates import RELEASE, package_root, release_info


def verify(name, same_cache):
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name), "Expected a test folder name")
    folder = ROOT / "out/tests" / name
    report = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    require(Path(report["cwd"]) == folder and report["status"] == "passed" and
            report["exit"] == 0 and not report.get("forced"), "Replay failed")
    for file in ("WET.exe", "WET.dll"):
        require(report["sha256"][file] == digest(folder / file), f"Changed staged {file}")
    require(report["sha256"]["WET.dll"] == report["release_sha256"]["WET.dll"], "Guest mismatch")
    log = (folder / "logs/wet.log").read_text(errors="replace")
    require(not re.search(r"error: \S|guest trap at|exception [0-9A-F]{8} at", log), "Inspect wet.log errors")
    renderer = report["options"]["renderer"]
    adapter = {"d3d11": "D3D11", "d3d12": "D3D12", "vulkan": "Vulkan"}[renderer]
    for marker in (f"default.xex SHA1 {IMAGE}", "boot: title 425307DB", f"{adapter} adapter:",
                   "A2M_INI: 1889 bytes", "startmenu.lu", "l01_a01_visual.lu", "seq_000a_sfx.xma", "Exit (0)"):
        require(marker in log, f"Missing {marker}")
    action = "read" if report["options"]["profile"] else "write"
    match = re.search(r"CHKPTS\.DAT " + action + r" pos 12 len ([1-9]\d*) n (\d+) bytes", log)
    require(match and match[1] == match[2] and int(match[1]) > 0, f"No complete checkpoint {action}")
    frames = sorted(folder.glob("captures/frame_*/present.bmp"), key=lambda p: int(p.parent.name[6:]))
    require(len(frames) == len(report["options"]["capture"]) >= 2, "Missing frames")
    require(len({digest(p) for p in frames}) >= 2, "All captures are identical")
    print(name, "checkpoint", action, match[1], "bytes,", len(frames), "captures")
    build = Path(report["source"])
    require(build == BUILD or (build.is_relative_to(ROOT / "out/tests") and build.resolve() == build and
            build.name == "game" and build.parent.name in ("WET-Windows", package_root(release_info(RELEASE)[1]))), "Unknown source build")
    matches = all(digest(build / f) == h for f,h in report["release_sha256"].items())
    print("Current source matches recorded pair:", matches)
    if build != BUILD:
        require(matches, "Portable host or guest changed")
    if same_cache:
        require(renderer == "d3d12" and build == BUILD, "Use this comparison for the development D3D12 build")
        require(report["options"]["warm"], "Expected --warm")
        def records(source):
            return clean(*[(source / "cache" / f).read_bytes() for f in ("shaders.bin", "pipelines.bin")])
        for file in ("shaders.bin", "pipelines.bin"):
            require(report["sha256"]["cache/" + file] == digest(BUILD / "cache" / file), "Prepared cache changed")
        before, after = records(BUILD), records(folder)
        for file in before:
            print(file, before[file][1], "prepared,", after[file][1], "after play")
        require(before == after, "Shader or pipeline records changed during play")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--same-cache", action="store_true", help="compare all normalized records against setup")
    args = parser.parse_args()
    try:
        verify(args.name, args.same_cache)
    except (KeyError, ValueError, OSError) as error:
        parser.exit(1, f"Verification failed: {error}\n")
