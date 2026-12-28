"""Build the verified private Linux input for package_appimage.py without any player or disc files."""
import argparse
from contextlib import nullcontext
import gzip
import hashlib
import io
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_windows import NAME, ROOT, TOOLS, PAYLOAD, SUMS, XEX_SHA1, check_manager, notices, release_metadata, require, sums
sys.path.insert(0, str(ROOT / "linux"))
import update_layout

BUILD = ROOT / "out/build/linux-native"
OUTPUT = ROOT / "out/dist-linux" / (NAME + ".tar.gz")
MTIME = 1609459200
DEPS = ROOT.parent / "Crackdown/.deps/native-linux"
LIB = Path("/usr/lib/x86_64-linux-gnu")
LAUNCHER = PAYLOAD + "/linux"
SCRIPTS = update_layout.SCRIPTS
PROGRAMS = update_layout.PROGRAMS


def relocated(path, temp):
    # Keep the system tools untouched. RPATH covers indirect LLVM dependencies too.
    target = temp / path.name
    shutil.copyfile(path, target)
    subprocess.run(["patchelf", "--force-rpath", "--set-rpath", "$ORIGIN/../lib", target], check=True)
    return target


def runtime(build, temp):
    yield "WET", build / "WET"
    for tool in ("xex_recomp", "wet_extract"):
        yield "compiler/" + tool, build / "compiler" / tool
    for tool in ("clang++", "ld.lld"):
        yield "compiler/" + tool, relocated(Path("/usr/bin") / (tool + "-22"), temp)
    for name in ("libavcodec.so.62", "libavutil.so.60", "libdxcompiler.so", "libFAudio.so.0",
                 "libstb.so.0", "libSDL2-2.0.so.0"):
        yield "lib/" + name, build / "lib" / name
    for name in ("libclang-cpp.so.22.1", "libLLVM.so.22.1", "libffi.so.8", "libedit.so.2", "libz3.so.4",
                 "libz.so.1", "libzstd.so.1", "libxml2.so.2", "libtinfo.so.6", "libbsd.so.0", "libicuuc.so.70",
                 "liblzma.so.5", "libmd.so.0", "libicudata.so.70", "libcrypto.so.3", "libpng16.so.16",
                 "libatomic.so.1"):
        yield "lib/" + name, (LIB / name).resolve(strict=True)


def licenses(build):
    for name, path in notices(build):
        if name.startswith(("XEXRecomp/", "RexLiveless/", "imgui-src/", "sdl3-src/", "vulkan_headers-src/",
                            "KawaiiPhysics.txt")):
            yield name, path
    yield "tomlplusplus/LICENSE", ROOT.parent / "Crackdown/out/build/release/_deps/tomlplusplus-src/LICENSE"
    yield "SDL2/LICENSE.txt", Path("/usr/local/share/licenses/SDL2/LICENSE.txt")
    for name in ("LICENSE-LLVM.txt", "LICENSE-MS.txt"):
        yield "DXC/" + name, DEPS / "dxc-1.8.2505.1" / name
    for name in ("COPYING.LGPLv2.1", "LICENSE.md"):
        yield "FFmpeg/" + name, DEPS / "ffmpeg" / name
    for package in ("clang-22", "lld-22", "libclang-cpp22", "libllvm22", "libffi8", "libedit2", "libz3-4",
                    "zlib1g", "libzstd1", "libxml2", "libtinfo6", "libbsd0", "libicu70", "liblzma5", "libmd0",
                    "libssl3", "libpng16-16", "libatomic1", "libfaudio0", "libstb0"):
        yield f"native/{package}.copyright", (Path("/usr/share/doc") / package / "copyright").resolve(strict=True)


def icon():
    # The same launcher glyph as Windows. No title artwork is shipped.
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    image = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(ROOT / "launcher/wet.ico"), 256, 256, False)
    return image.save_to_bufferv("png", [], [])[1]


def inputs(build, temp):
    release = ROOT / "tools/release/release.json"
    manager, info = release_metadata(ROOT / "recomplauncher.json", release)
    require(info[0] in (None, "linkssy2/Wet-Wetter-Edition") and manager["name"] == "Wet: Wetter Edition",
            "Unexpected Linux release identity")
    check_manager(manager)
    yield "recomplauncher.json", ROOT / "recomplauncher.json"
    yield "WET.sh", ROOT / "linux/WET.sh"
    yield "Play WET.sh", ROOT / "linux/Play WET.sh"
    yield "support/Read me.md", ROOT / "linux/README.md"
    yield "assets/SETUP.txt", (b"Open the AppImage and select your ISO or default.xex in Game files.\n"
                               b"Setup keeps assets/installed under the writable WET data folder.\n"
                               b"Choose Install and keep your original media backed up.\n")
    yield "game/linux/wet.cur", ROOT / "launcher/wet.cur"
    yield "game/linux/WET.png", icon()
    for name in ("frontend.py", "setup.py", "build_guest.py", "recomplauncher.sh", "language.py", "update_layout.py",
                 "install_folder.py"):
        yield LAUNCHER + "/" + name, ROOT / "linux" / name
    yield PAYLOAD + "/release.json", release
    for name in ("check_updates.py", "install_update.py"):
        yield PAYLOAD + "/" + name, release.parent / name
    yield PAYLOAD + "/title_art.py", ROOT / "launcher/title_art.py"
    for name in ("config/disc.sha256", "config/windows-defaults.txt", *(f"tools/{t}.py" for t in TOOLS)):
        yield PAYLOAD + "/" + name, ROOT / name
    yield "game/compiler/include/exports.h", ROOT / "linux/guest/exports.h"
    for name in ("ppc_context.h", "ppc_ops.h", "ppc_vmx.h"):
        yield "game/compiler/include/cpu/" + name, ROOT / "sdk/runtime/cpu" / name
    for name in ("cmath", "csetjmp", "cstdint", "cstring", "limits", "type_traits"):
        base = "linux/guest" if name == "csetjmp" else "sdk/runtime/cpu"
        yield "game/compiler/include/freestanding/" + name, ROOT / base / "freestanding" / name
    yield "game/compiler/xdk/7978/layout.toml", ROOT / "sdk/xdk/7978/layout.toml"
    yield "game/compiler/config/game.toml", ROOT / "config/game.toml"
    overrides = (ROOT / "out/build/shipping/generated/game/overrides.txt").read_bytes()
    require(re.fullmatch(rb"(?:[0-9a-f]{8}\r?\n)+", overrides), "Invalid host overrides")
    yield "game/compiler/config/game.overrides", overrides
    for name, path in runtime(build, temp):
        yield "game/" + name, path
    for name, path in licenses(build):
        yield "support/licenses/" + name, path


def checked(build, temp):
    symbols = subprocess.check_output(["nm", "-D", "--defined-only", build / "WET"])
    require(b" SDL_" not in symbols, "Static SDL3 exports would conflict with FAudio's SDL2")
    seen = {SUMS.casefold()}
    for name, source in inputs(build, temp):
        require(name.casefold() not in seen and "\\" not in name and ":" not in name and
                not any(part in ("", ".", "..") for part in name.split("/")), f"Unsafe or duplicate path {name}")
        seen.add(name.casefold())
        require(update_layout.owned(name), f"Updater cannot replace {name}")
        require((not name.startswith("assets/") or name == "assets/SETUP.txt")
                and not name.endswith((".iso", ".xex", ".lu", ".bin", ".log", ".DAT", ".dll", "/WET.so"))
                and not set(name.split("/")) & {"hdd", "cache", "logs", "work"}, f"Private data in {name}")
        if isinstance(source, bytes):
            data = source
        else:
            require(source.is_file() and source.resolve() == source.absolute(), f"Missing or linked input {source}")
            data = source.read_bytes()
        require(data, f"Empty input {name}")
        if name in SCRIPTS:
            data = data.replace(b"\r\n", b"\n")
            require(data.startswith(b"#!/bin/sh\n") and b"\r" not in data, f"Invalid script {name}")
        if name in PROGRAMS or name.startswith("game/lib/"):
            require(data.startswith(b"\x7fELF\x02\x01") and data[18:20] == b"\x3e\0", f"Invalid ELF {name}")
            require(str(ROOT.parent).encode() not in data, f"Local build path in {name}")
        if name == "game/WET":
            require(all(key in data for key in (b"WET.so\0", b"--prepare-shaders\0", XEX_SHA1.encode())),
                    "Expected the native WET host with shader preparation")
            require(not any(key in data for key in (b"WET_PAD", b"WET_FRAME_TIMES", b"WET_VIEW_CAPTURE", b"XEX_CAPTURE_DIR")),
                    "Replay switches in shipping host")
        yield name, data
    require(all(name.casefold() in seen for name in update_layout.REQUIRED), "Incomplete Linux release")


def verify(archive, hashes, *, unpack_to=None):
    require({name.split("/", 1)[0] for name in hashes} ==
            {"WET.sh", "Play WET.sh", "recomplauncher.json", "assets", "game", "support"},
            "Expected the six-entry Linux layout")
    expected = dict(hashes)
    expected[SUMS] = hashlib.sha256(sums(hashes)).hexdigest()
    with archive.open("rb") as raw:
        require(raw.read(8) == b"\x1f\x8b\x08" + bytes(5), "Unexpected gzip header")
        raw.seek(0)
        with gzip.GzipFile(fileobj=raw, mode="rb") as gz, tarfile.open(fileobj=gz, mode="r:") as tar:
            for entry in tar:
                folder, _, name = entry.name.partition("/")
                require(folder == NAME and name in expected and entry.type == tarfile.REGTYPE
                        and entry.mode == update_layout.mode(name) and entry.mtime == MTIME
                        and entry.uid == entry.gid == 0 and not (entry.uname or entry.gname or entry.linkname)
                        and not entry.pax_headers and entry.offset_data == entry.offset + tarfile.BLOCKSIZE,
                        f"Unexpected tar entry {entry.name}")
                target = unpack_to / name if unpack_to else None
                if target:
                    require(target.resolve() == target and target.is_relative_to(unpack_to),
                            f"Invalid AppImage path {name}")
                    target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(entry) as member, (target.open("xb") if target else nullcontext()) as output:
                    digest = hashlib.sha256()
                    for block in iter(lambda: member.read(1024 * 1024), b""):
                        digest.update(block)
                        if output:
                            output.write(block)
                    if target:
                        target.chmod(entry.mode)
                    require(digest.hexdigest() == expected.pop(name), f"Changed tar member {name}")
            # Read through the gzip trailer to validate its CRC, including the tar end markers.
            end = tar.offset + 2 * tarfile.BLOCKSIZE
            padding = end + (-end % tarfile.RECORDSIZE) - gz.tell()
            require(padding >= tarfile.BLOCKSIZE and gz.read(padding + 1) == bytes(padding),
                    "Invalid tar end markers or trailing data")
    require(not expected, "Incomplete Linux archive")
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    require(archive.with_suffix(".gz.sha256").read_bytes() == sums({archive.name: sha}), "Wrong archive digest")
    print(f"Verified {len(hashes) + 1} files, SHA-256 {sha}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=BUILD)
    parser.add_argument("--output", type=Path, default=OUTPUT, help="Linux tar.gz path or output directory")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true", help="Check inputs only")
    action.add_argument("--verify", action="store_true", help="Verify the tar.gz against current inputs")
    args = parser.parse_args()
    output = args.output.absolute()
    if not output.name.endswith(".tar.gz"):
        require(output.suffix != ".zip", "Use a .tar.gz path or an output directory")
        output = output / OUTPUT.name
    require(output.name == OUTPUT.name, f"Expected {OUTPUT.name}")
    build = args.build.absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        temp = Path(folder)
        files = checked(build, temp)
        if args.check or args.verify:
            hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files}
            print("Checked Linux package inputs", len(hashes))
            if args.verify:
                verify(output, hashes)
            return
        archive = temp / output.name
        require(not any(p.exists() or p.is_symlink() for p in (output, output.with_suffix(".gz.sha256"))),
                "Package exists. Choose a fresh --output directory.")
        with (archive.open("xb") as raw,
              gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0, compresslevel=3) as gz,
              tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tar):
            def add(name, data):
                entry = tarfile.TarInfo(f"{NAME}/{name}")
                entry.mode = update_layout.mode(name)
                entry.size = len(data)
                entry.mtime = MTIME
                tar.addfile(entry, io.BytesIO(data))
                return hashlib.sha256(data).hexdigest()

            hashes = {name: add(name, data) for name, data in files}
            add(SUMS, sums(hashes))
        checksum = archive.with_suffix(".gz.sha256")
        checksum.write_bytes(sums({archive.name: hashlib.sha256(archive.read_bytes()).hexdigest()}))
        verify(archive, hashes)
        archive.rename(output)
        checksum.rename(output.with_suffix(".gz.sha256"))
        print(output, output.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
