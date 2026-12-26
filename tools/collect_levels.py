"""Collect private WET D3D12 chapter runs. Review frames before merging with seed_cache.py."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from wet_route import ROUTES
from seed_cache import read_run, require


MENU = ("2300:key:13:180,3700:key:13:180,5500:key:13:210,8200:key:13:210,"
        "10300:key:13:210,13000:key:13:210,15800:key:40:210,17400:key:13:210,"
        "20200:key:13:210,24700:key:13:260,29100:key:13:260,34300:key:13:260,"
        "40400:key:13:250,45200:key:13:235,47700:key:32:185,49400:move:288:34,"
        "51400:click:1:180,53500:move:-572:-78,55000:key:87:950,58300:move:280:55")
SYNC = "9000:start 11700:auto_save 18400:select_difficulty 21600:00005550".split()


def verify(folder, level):
    report = json.loads((folder / "run.json").read_text())
    require(report["options"]["route"] == level, "Unexpected route")
    log = (folder / "logs/wet.log").read_text(errors="replace")
    marker = re.search(r"files: open game:\\lu[01]\\" + re.escape(level.lower()) + r"_loader\.lu\b", log)
    require(marker, f"Missing loader for {level}")
    require(not re.search(r"error: \S|ran out of descriptors|lost the GPU", log), "Check runtime log")
    log = log[marker.end():]
    states = re.findall(r"WET state: ([0-9A-F]+)", log)
    # A short scene can skip into the next map before the first screenshot.
    # Its loader may also prefetch the following archive during this load.
    stage = log.partition("WET state: 00005550")[0]
    active = re.search(r"WET state: (?:00000248|000056D0|00006CE8)", stage)
    require(active and "capture: frame" in stage[active.end():], f"No active frame before leaving {level}")
    require(len(re.findall(r"capture: frame", log)) >= 2, "Insufficient captures")
    _, records = read_run(folder.name)
    return {key: value[1] for key, value in records.items()} | {"states": states}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix")
    parser.add_argument("routes", nargs="+", choices=ROUTES)
    parser.add_argument("--jobs", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--sync-shaders", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]{1,30}", args.prefix) or len(set(args.routes)) != len(args.routes):
        parser.error("Supply a test prefix and distinct routes")
    base = ROOT / "out/tests"
    evidence = ROOT / "evidence" / args.prefix
    evidence.mkdir(exist_ok=True)

    def run(level):
        name = args.prefix + "_" + level
        folder = base / name
        if not args.check:
            cmd = [sys.executable, "-I", "-B", str(ROOT / "tools/smoke.py"), name, "--route", level,
                   "--warm", "--guide", "--seconds", "67", "--events", MENU, "--sync", *SYNC,
                   "--capture", "37", "46", "52", "60", "65"]
            if not args.sync_shaders:
                cmd.append("--async-shaders")
            print(time.strftime("%H:%M:%S"), name, "starting", flush=True)
            with (evidence / (level + ".log")).open("xb") as stream:
                status = subprocess.run(cmd, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT).returncode
            (evidence / (level + ".exit")).write_text(str(status))
            if status:
                print(name, "smoke failed", status, flush=True)
                return False
        try:
            result = verify(folder, level)
            (evidence / (level + ".json")).write_text(json.dumps(result, indent=2))
            print(time.strftime("%H:%M:%S"), name, result, flush=True)
            return True
        except (OSError, ValueError, KeyError) as error:
            print(name, error, flush=True)
            return False

    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(run, args.routes))
    return int(not all(results))


if __name__ == "__main__":
    sys.exit(main())
