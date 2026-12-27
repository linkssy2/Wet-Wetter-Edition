"""Verify a completed private install, manager re-prepare, and non-destructive stale-code detection."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from smoke import TESTS, copy_profile, digest
from smoke_portable import WRAPPER, layout, prepared, require


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", help="completed private smoke_portable.py case")
    parser.add_argument("--profile", help="repeat with a private mission checkpoint after the first maintenance test")
    args = parser.parse_args()
    case = TESTS / args.case
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,58}", args.case) and case.resolve() == case, "Unsafe test path")
    report = json.loads((case / "run.json").read_bytes())
    root = case / WRAPPER
    game = root / "game"
    layout(root, managed=(root / "recompdata").is_dir())
    require(report["status"] == "passed" and report["launcher"]["expected_game_cwd"] == str(game)
            and report["stage"]["manifest"] == digest(root / "support/SHA256SUMS"), "Expected a passed test archive")
    before = prepared(game)
    proof = case / "maintenance"
    if args.profile:
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", args.profile), "Unsafe profile")
        mission = json.loads((TESTS / args.profile / "run.json").read_bytes())
        require(mission["status"] == "passed" and mission["archive_sha256"] == report["stage"]["sha256"]
                and mission["release_sha256"]["WET.dll"] == before["guest"], "Different checkpoint source")
        require(json.loads((proof / "report.json").read_bytes())["after"] == before, "Maintenance state changed")
        require(not any(p.is_file() for p in (game / "hdd").rglob("*")), "Test profile already in use")
        proof = case / "maintenance-profile"
    else:
        require(before == report["prepared"], "Install changed since the test")
    proof.mkdir()
    if args.profile:
        copy_profile(args.profile, game, {})
        require(any((game / "hdd").rglob("CHKPTS.DAT")), "No checkpoint")
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(
           ("RECOMPLAUNCHER", "PYTHON", "PATH", "WET_", "REXLIVELESS_", "XEX_", "SDL_", "VIRTUAL_ENV"))}
    env.update(PATH=str(Path(os.environ["SystemRoot"]) / "System32"), SDL_AUDIO_DRIVER="dummy",
               REXLIVELESS_SERVER="http://127.0.0.1:1396")
    helper = [root / "support/payload/python/python.exe", "-I", "-B", "-u", root / "support/payload/tools/portable.py"]

    def run(name, command, expected=0, marker=None):
        result = subprocess.run(command, cwd=proof, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=900, creationflags=subprocess.CREATE_NO_WINDOW)
        log = result.stdout + result.stderr
        (proof / (name + ".log")).write_bytes(log)
        (proof / (name + ".exit")).write_text(str(result.returncode))
        print(name, result.returncode, log.decode(errors="replace")[-220:], flush=True)
        require(result.returncode == expected and (marker is None or marker in log), f"Unexpected {name} result")

    def protected():
        files = [game / "settings.toml", root / "support/launcher/preferences.ini", game / "WET.dll",
                 game / "compiler/work/WET/built.txt", *(game / "hdd").rglob("*")]
        return {str(p.relative_to(root)): (p.stat().st_mtime_ns, digest(p)) for p in files if p.is_file()}

    saved = protected()
    run("deep", [*helper, "verify-files"])
    # Change only a copied test host timestamp. Always restore it, even if the assertion fails.
    exe = game / "WET.exe"
    require(exe.resolve() == exe and exe.stat().st_nlink == 1, "Unexpected shared host")
    times = exe.stat()
    try:
        os.utime(exe, ns=(times.st_atime_ns, times.st_mtime_ns + 10_000_000_000))
        run("stale", [*helper, "verify-files"], 1, b"missing or stale")
        require(protected() == saved and prepared(game) == before, "Verify rewrote files")
    finally:
        os.utime(exe, ns=(times.st_atime_ns, times.st_mtime_ns))
    run("restored", [*helper, "ready"])
    manifest = json.loads((root / "recomplauncher.json").read_bytes())["prepare"]
    require("Play WET.exe" in manifest["program"] and manifest["keeps_copy"], "Unexpected manager program")
    data = root / "assets"
    if (data / "installed").exists():
        data /= "installed"
    fields = [arg.replace("{input:game}", str(data / "disc")) for arg in manifest["args"]]
    (root / "recompdata").mkdir(exist_ok=True)
    env.update(RECOMPLAUNCHER="1")  # Reopen the standalone fixture in its original layout.
    run("managed", [root / "Play WET.exe", *fields], marker=b"progress 1 Already built")
    run("kept-copy", [root / "Play WET.exe", "prepare"], marker=b"progress 1 Already built")
    run("verified", [*helper, "verify-files"])
    require(protected() == saved, "Warm setup changed the guest, loader stamp, saves or settings")
    layout(root, managed=True)
    after = prepared(game)
    require(after["guest"] == before["guest"] and after["mtime"] == before["mtime"], "Guest rebuilt")
    (proof / "report.json").write_text(json.dumps(dict(before=before, after=after, protected=saved), indent=2))
    print("Verified warm setup, guest reuse, saves and settings.")


if __name__ == "__main__":
    main()
