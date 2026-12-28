#!/usr/bin/env python3
"""Prepare or verify a portable WET Linux installation from the player's disc."""
import argparse
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TOOLS = ROOT / "support/payload/tools"
if HERE != ROOT / "support/payload/linux" or TOOLS.resolve() != TOOLS or not (TOOLS / "portable.py").is_file():
    sys.exit("Restore support/payload from the WET Linux archive.")
sys.path[:0] = [str(HERE), str(TOOLS)]

import install_folder
try:
    selected = install_folder.selected()
    if selected is not None:
        os.environ["WET_DATA"] = str(selected)
except (OSError, ValueError) as error:
    sys.exit(f"WET setup: {error}")

import portable as installer
from portable import BUNDLE, GAME, cancelled, check, digest, local, prepare, wet_shaders
from build_guest import check_elf, compile_guest

HOST = BUNDLE / "WET"
GUEST = GAME / "WET.so"
CACHE = "shaders_spirv.bin"


def package(deep):
    inputs = {}
    for row in local(ROOT / "support/SHA256SUMS").read_text("utf-8").splitlines():
        expected, name = row.split("  ", 1)
        check((ROOT / name).is_relative_to(ROOT), f"Invalid package entry: {name}")
        if name.startswith(("game/", "support/payload/tools/", "support/payload/config/")) or name in (
                "support/payload/linux/build_guest.py", "support/payload/linux/setup.py"):
            check(name not in inputs, f"Duplicate package file {name}.")
            inputs[name] = expected
        if deep or name in inputs:
            cancelled()
            check(digest(ROOT / name) == expected, f"Restore {name} from the WET Linux archive.")
    check({"game/WET", "game/compiler/xex_recomp", "game/compiler/clang++", "game/compiler/ld.lld",
           "game/compiler/config/game.toml", "game/compiler/config/game.overrides", "game/compiler/wet_extract",
           "support/payload/config/disc.sha256", "support/payload/tools/portable_compile.py",
           "support/payload/linux/build_guest.py", "support/payload/linux/setup.py"} <= inputs.keys(),
          "Incomplete Linux archive inventory.")
    check_elf(HOST)
    check(os.access(HOST, os.X_OK), "WET needs execute permission. Extract to a Linux filesystem.")
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode("utf-8")).hexdigest()


def current(record, identity):
    return (record.get("package") == identity and local(GUEST).is_file() and
            record.get("guest") == digest(GUEST))


def run_host(action):
    cancelled()
    result = subprocess.run([HOST, action], cwd=BUNDLE, stdin=subprocess.DEVNULL,
                            env={k: v for k, v in os.environ.items() if k not in ("WET_DIAGNOSTICS", "WET_GITHUB_TOKEN")})
    cancelled()
    check(result.returncode == 0, f"WET {action} failed ({result.returncode}). See {GAME / 'logs'}.")


def shaders():
    print("Preparing Vulkan shaders", flush=True)
    if not installer.inputs_valid():
        # The shared extractor normally requests a hidden Windows console.
        # Linux requires creationflags=0 and runs the native helper directly.
        subprocess.CREATE_NO_WINDOW = 0
        wet_shaders.write_inputs(installer.DATA, installer.INPUTS, helper=local(BUNDLE / "compiler/wet_extract"))
        check(installer.inputs_valid(), "Shader extraction failed. Verify your disc and retry.")
    local(GAME / "cache" / CACHE)
    local(GAME / "logs/shader-preparation.log")
    run_host("--prepare-shaders")
    return {CACHE: installer.cache_info(CACHE)}


def ready(files, identity, deep):
    record = installer.receipt()
    check(not installer.pending_update() and current(record, identity),
          "WET game code is missing or stale. Choose Install.")
    check_elf(GUEST, shared=True)
    check(digest(prepare.DISC / "default.xex") == files["default.xex"][1], "Verify the WET disc in Game files.")
    check(installer.movies_valid() and installer.inputs_valid(), "Restore the PC menus and shaders with Install.")
    cache = record.get("cache")
    check(isinstance(cache, dict) and set(cache) == {CACHE}, "Missing Vulkan shader inventory. Choose Install.")
    size, sha = cache[CACHE]
    path = local(GAME / "cache" / CACHE)
    # Gameplay appends new variants. Verify only the prefix created during installation.
    check(isinstance(size, int) and size > 8 and path.stat().st_size >= size and
          (not deep or digest(path, size) == sha), "Restore the Vulkan shader cache with Install.")
    if deep:
        prepare.installed(files)
        run_host("--check")


def install_disc(path, rows, files):
    # DrvFS can reject RENAME_NOREPLACE on mounted NTFS. A link to the
    # verified staging file also publishes atomically and refuses collisions.
    publish = prepare.dvd.publish_noreplace

    def publish_verified(source, dest):
        try:
            publish(source, dest)
        except OSError as exc:
            if exc.errno not in (errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP):
                raise
            os.link(source, dest, follow_symlinks=False)
            source.unlink()

    prepare.dvd.publish_noreplace = publish_verified
    try:
        prepare.install(path, rows, files)
    finally:
        prepare.dvd.publish_noreplace = publish


def install(files, identity, chosen):
    selected = installer.setup_source(files, identity, chosen, ready, current)
    if selected is None:
        return
    path, rows = selected
    if path != prepare.DISC:
        install_disc(path, rows, files)
    cancelled()
    installer.progress(0.5, "Preparing menus and game code")
    installer.build_movies()
    local(GUEST)
    if current(installer.receipt(), identity) or current(installer.receipt(installer.RESUME), identity):
        print("Reusing verified WET game code", flush=True)
    else:
        compile_guest(BUNDLE, prepare.DISC / "default.xex", GUEST)
        installer.atomic(installer.RESUME, json.dumps({"package": identity, "guest": digest(GUEST)}).encode("ascii"))
    installer.progress(0.75, "Preparing Vulkan shaders")
    cache = shaders()
    run_host("--check")
    settings = local(GAME / "settings.toml")
    if not settings.exists():
        with settings.open("xb") as stream:
            stream.write((TOOLS.parent / "config/windows-defaults.txt").read_bytes())
    record = {"package": identity, "guest": digest(GUEST), "cache": cache}
    installer.atomic(installer.READY, json.dumps(record, indent=2).encode("ascii"))
    local(installer.RESUME).unlink(missing_ok=True)
    if installer.pending_update():
        installer.PENDING.unlink()
    installer.progress(1, "WET is ready")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["verify-source", "prepare", "ready", "verify-files"])
    parser.add_argument("--game", help="WET ISO or extracted disc folder")
    args = parser.parse_args()
    check(installer.ROOT == ROOT and not (BUNDLE / "assets").exists(), "Check the extracted WET folder layout.")
    files = prepare.manifest()
    installer.configure_install()
    with local(GAME / ".wet.lock").open("a") as lock:
        # The launcher keeps the exclusive lock while checking readiness and playing.
        if args.action != "ready":
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("Close WET or wait for setup to finish.") from None
        if args.action == "verify-source":
            installer.source(files, args.game)
            print(f"{prepare.IDENTITY}. Ready to install.")
            return
        deep = args.action == "verify-files"
        identity = package(deep)
        if args.action == "prepare":
            install(files, identity, args.game)
        else:
            ready(files, identity, deep)
    print("WET is ready to play.")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        print(f"WET setup: {error}", file=sys.stderr)
        sys.exit(1)
