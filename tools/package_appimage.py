"""Wrap the verified native Linux tarball in a type-2 AppImage. No network access."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_linux import MTIME, NAME, OUTPUT, ROOT, SUMS, check_manager, release_metadata, require, sums, update_layout, verify
from install_update import digest

IMAGE = NAME + "-Linux-x86_64.AppImage"
# AppImage/type2-runtime, continuous build fedfad51acc2860b2916a1eef32ba4a500ff31ef.
RUNTIME_SHA = "617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46"
LICENSE_SHA = "aa154fc9070614bbe7921f89db11efd1dba7a1f3a41685958110e2230f9c0ca1"
DESKTOP = b"""[Desktop Entry]
Type=Application
Name=Wet: Wetter Edition
Exec=AppRun
Icon=wet
Categories=Game;ActionGame;
Terminal=false
"""
APPRUN = b"""#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export APPDIR="$here" WET_APPIMAGE=1
if [ -n "${RECOMPLAUNCHER_DATA:-}" ]; then
    WET_DATA=$RECOMPLAUNCHER_DATA
elif [ -z "${WET_DATA:-}" ]; then
    case "${XDG_DATA_HOME:-}" in
        /*) WET_DATA="$XDG_DATA_HOME/Wet-Wetter-Edition" ;;
        *) WET_DATA="${HOME:?Set HOME or WET_DATA}/.local/share/Wet-Wetter-Edition" ;;
    esac
fi
case "$WET_DATA" in
    /*) export WET_DATA ;;
    *) echo "Choose an absolute WET data folder." >&2; exit 2 ;;
esac
case "${1:-}" in
    prepare|launch) exec "$here/support/payload/linux/recomplauncher.sh" "$@" ;;
    *) exec "$here/WET.sh" "$@" ;;
esac
"""


def unpack(archive, folder):
    require(archive.name == OUTPUT.name, f"Expected {OUTPUT.name}")
    # Only the local packager's archive and matching sidecar may be used as inputs.
    sidecar = archive.with_suffix(".gz.sha256")
    require(sidecar.read_bytes() == sums({archive.name: digest(archive)}), "Linux archive checksum mismatch")
    with tarfile.open(archive, "r:gz") as tar:
        entry = tar.getmember(f"{NAME}/{SUMS}")
        require(entry.type == tarfile.REGTYPE and entry.size <= 1024 * 1024, "Invalid Linux inventory")
        rows = tar.extractfile(entry).read().decode().splitlines()
    hashes = {}
    for line in rows:
        value, _, name = line.partition("  ")
        require(re.fullmatch("[a-f0-9]{64}", value) and name not in hashes and update_layout.owned(name)
                and not set(name.split("/")) & {"", ".", ".."} and "\\" not in name, f"Invalid inventory entry {name}")
        hashes[name] = value
    require(update_layout.REQUIRED <= hashes.keys(), "Incomplete Linux inventory")
    verify(archive, hashes, unpack_to=folder)
    hashes[SUMS] = digest(folder / SUMS)
    return hashes


def validate_profile(folder, hashes):
    manifest, _ = release_metadata(folder / "recomplauncher.json", folder / "support/payload/release.json")
    check_manager(manifest)
    require(all(manifest[key]["program"][0] == IMAGE for key in ("prepare", "start")),
            "Rebuild the Linux tarball with the AppImage entry point first")
    require(hashes["recomplauncher.json"] == digest(ROOT / "recomplauncher.json"), "Stale launcher profile")


def metadata(folder, hashes, deps):
    runtime = (deps / "runtime-x86_64").read_bytes()
    license_text = (deps / "appimage-license.txt").read_bytes()
    require(hashlib.sha256(runtime).hexdigest() == RUNTIME_SHA and
            hashlib.sha256(license_text).hexdigest() == LICENSE_SHA, "Unexpected AppImage runtime or license")
    icon = (folder / "game/linux/WET.png").read_bytes()
    for name, data in {"AppRun": APPRUN, "wet.desktop": DESKTOP, "wet.png": icon,
                       ".DirIcon": icon, "support/licenses/AppImage.txt": license_text}.items():
        target = folder / name
        require(name not in hashes, f"Duplicate AppImage metadata {name}")
        target.write_bytes(data)
        target.chmod(0o755 if name == "AppRun" else 0o644)
        hashes[name] = hashlib.sha256(data).hexdigest()
    return runtime


def build(folder, image, runtime):
    payload = image.parent / "payload.squashfs"
    subprocess.run(["mksquashfs", folder, payload, "-noappend", "-all-root", "-no-xattrs",
                    "-all-time", str(MTIME), "-mkfs-time", str(MTIME), "-processors", "2", "-no-progress",
                    "-comp", "zstd", "-Xcompression-level", "8"], check=True)
    with image.open("xb") as output, payload.open("rb") as data:
        output.write(runtime)
        shutil.copyfileobj(data, output)
    image.chmod(0o755)


def check_image(image, runtime, hashes):
    with image.open("rb") as stream:
        require(stream.read(len(runtime)) == runtime and stream.read(4) == b"hsqs", "Invalid AppImage header")
    work = image.parent
    offset = subprocess.check_output([image, "--appimage-offset"], cwd=work, timeout=15)
    require(int(offset) == len(runtime), "Incorrect AppImage SquashFS offset")
    subprocess.run([image, "--appimage-extract"], cwd=work, stdout=subprocess.DEVNULL, check=True, timeout=120)
    app = work / "squashfs-root"
    actual = {}
    for path in app.rglob("*"):
        require(not path.is_symlink() and (path.is_file() or path.is_dir()), f"Unexpected image entry {path}")
        if path.is_file():
            name = path.relative_to(app).as_posix()
            expected = 0o755 if name == "AppRun" else update_layout.mode(name)
            require(path.stat().st_mode & 0o7777 == expected, f"Unexpected permissions for {name}")
            actual[name] = digest(path)
    require(actual == hashes, "Extracted image differs from the verified package")
    # Test the actual unpacked launcher from another directory, with APPIMAGE unset.
    env = {"PATH": "/usr/bin:/bin", "HOME": str(work), "APPDIR": str(app), "RECOMPLAUNCHER": "1",
           "RECOMPLAUNCHER_DATA": str(app / "recompdata")}
    for action, marker in (("prepare", b"--game"), ("launch", b"--play")):
        output = subprocess.check_output([app / "AppRun", action, "--help"], env=env, cwd=work, timeout=20)
        require(marker in output, f"Incorrect {action} command")
    print(f"Verified AppImage runtime and {len(actual)} extracted files including both launcher commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=OUTPUT)
    parser.add_argument("--output", type=Path, help="Output directory (default: beside the tarball)")
    parser.add_argument("--runtime-dir", type=Path, default=ROOT / "out/appimage-deps",
                        help="Directory containing the pinned runtime-x86_64 and appimage-license.txt")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    archive = args.archive.resolve(strict=True)
    output = (args.output or archive.parent).absolute() / IMAGE
    checksum = output.with_suffix(".AppImage.sha256")
    if not args.verify:
        require(not any(os.path.lexists(p) for p in (output, checksum)), "Use a fresh AppImage destination")
    # Linux scratch storage preserves POSIX modes even when the project is on a Windows volume.
    with tempfile.TemporaryDirectory(prefix="wet-appimage-") as tmp:
        folder = Path(tmp).resolve() / "WET AppDir"
        folder.mkdir()
        hashes = unpack(archive, folder)
        validate_profile(folder, hashes)
        runtime = metadata(folder, hashes, args.runtime_dir)
        image = folder.parent / IMAGE
        if args.verify:
            shutil.copyfile(output, image)
            image.chmod(0o755)
            require(checksum.read_bytes() == sums({IMAGE: digest(image)}), "AppImage checksum mismatch")
        else:
            build(folder, image, runtime)
        check_image(image, runtime, hashes)
        sha = digest(image)
        if not args.verify:
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("xb") as target, image.open("rb") as stream:
                shutil.copyfileobj(stream, target)
            output.chmod(0o755)
            require(digest(output) == sha, "AppImage output copy failed verification")
            with checksum.open("xb") as target:
                target.write(sums({IMAGE: sha}))
        print(output, image.stat().st_size, "bytes, SHA-256", sha)


if __name__ == "__main__":
    main()
