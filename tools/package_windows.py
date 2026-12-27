"""Stage and verify the private Windows candidate from the WET shipping build."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools/release"))
from check_updates import RELEASE, package_name, package_root, parse_release, release_info
from install_update import REQUIRED, owned
from portable_compile import XEX_SHA1, check_translation

VERSION = release_info(RELEASE)[1]
NAME = package_root(VERSION)
ARCHIVE = package_name(VERSION, "Windows")
SUMS = "support/SHA256SUMS"
PAYLOAD = "support/payload"
APPS = ("WET Launcher.exe", "Play WET.exe")
TOOLS = ("portable", "portable_compile", "prepare", "xdvdfs", "wet_menu", "wet_archive", "wet_hud", "wet_shaders")
PROGRAMS = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
CRT = PROGRAMS / "Microsoft Visual Studio/2022/BuildTools/VC/Redist/MSVC/14.44.35112/x64/Microsoft.VC143.CRT"
PYTHON = ROOT.parent / "Bodycount/out/launcher/python"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def release_metadata(manager, standalone):
    # Different JSON readers can disagree on which of two repo fields wins.
    def unique(pairs):
        fields = dict(pairs)
        require(len(fields) == len(pairs), "Duplicate key in release metadata")
        return fields

    manifest = json.loads(manager.read_text(encoding="utf-8"), object_pairs_hook=unique)
    require(isinstance(manifest, dict), "Invalid RecompLauncher manifest")
    release = standalone.read_text(encoding="utf-8")
    json.loads(release, object_pairs_hook=unique)
    try:
        info = parse_release(release)
    except ValueError as exc:
        raise ValueError("Invalid release.json repo or version") from exc
    require(info, "Invalid updater release metadata")
    if info[0] is None:
        require("repo" not in manifest, "Private RecompLauncher manifest must omit repo")
    else:
        require(manifest.get("repo") == info[0], "RecompLauncher repo must match release.json")
    return manifest, info


def check_manager(manifest):
    # The catalog can read either archive first. Both must describe both entry points.
    programs = [NAME + "-Linux-x86_64.AppImage", APPS[1], PAYLOAD + "/linux/recomplauncher.sh"]
    for action, args in (("prepare", ["prepare", "--game={input:game}"]), ("start", ["launch"])):
        require(manifest[action]["program"] == programs and manifest[action]["args"] == args,
                f"Unexpected RecompLauncher {action} command")
    require(manifest["prepare"]["done"] == ["{data}/.wet-ready.json"] and
            manifest["prepare"]["keeps_copy"] is True, "Wrong setup marker or retained copy policy")
    require(manifest["start"]["opens"] == "game", "RecompLauncher must start WET directly")


def check_host(data):
    require("--prepare-shaders".encode("utf-16-le") in data, "Expected the normal host with shader preparation")
    require(XEX_SHA1.encode("ascii") + b"\0" in data, "Wrong WET disc identity in shipping host")
    for flag in ("WET_PAD", "BODYCOUNT_VERIFY_SYNC", "REXLIVELESS_LOOPBACK_SLOT", "WET_VIEW_CAPTURE", "WET_FRAME_TIMES", "XEX_CAPTURE_DIR"):
        require(flag.encode() not in data and flag.encode("utf-16-le") not in data,
                f"Development switch {flag} in shipping WET.exe")


def check_scene_pipelines(data, header):
    # The Windows compiler emits the sorted table used by std::binary_search
    # as contiguous little-endian keys. A stale game_info.obj loses new draws.
    keys = [int(key, 16) for key in re.findall(r"0x([0-9a-fA-F]{16})ULL", header)]
    require(keys and keys == sorted(set(keys)), "Invalid WET scene pipeline table")
    require(b"".join(key.to_bytes(8, "little") for key in keys) in data,
            "Stale WET scene pipelines. Rebuild game_info.cpp before packaging.")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def python_files():
    # Pin the isolated ._pth file, CPython, its standard library and DLLs including zlib.
    files = sorted(p.relative_to(PYTHON).as_posix() for p in PYTHON.rglob("*")
                   if p.is_file() and "__pycache__" not in p.parts)
    pin = hashlib.sha256()
    for name in files:
        pin.update(name.encode() + b"\0" + bytes.fromhex(digest(PYTHON / name)))
    require(pin.hexdigest() == "c007bf37e1326798fe88e99e2528820d661c6cd8a9b684b2d27bb1bfe61cff55",
            f"Missing or changed CPython 3.12.10 kit in {PYTHON}")
    for name in files:
        if name not in {"Lib/__hello__.py", "Lib/pdb.py", "Lib/bdb.py", "Lib/pickletools.py",
                        "Lib/profile.py", "Lib/cProfile.py", "Lib/pstats.py", "Lib/trace.py",
                        "Lib/tracemalloc.py", "Lib/imaplib.py", "Lib/poplib.py", "Lib/mailbox.py",
                        "Lib/smtplib.py", "Lib/http/server.py"}:
            yield f"{PAYLOAD}/python/{name}", PYTHON / name


def notices(build):
    yield "KawaiiPhysics.txt", ROOT / "licenses/KawaiiPhysics.txt"
    yield "Python-Dependencies.txt", ROOT / "licenses/Python-Dependencies.txt"
    for name in ("LICENSE", "THIRD_PARTY.txt"):
        yield "XEXRecomp/" + name, ROOT / "sdk" / name
    for name in ("assets/fonts/OFL.txt", "assets/gamerpics/README.md", "assets/keys/LICENSE.txt",
                 "third_party/stb/LICENSE.txt", "third_party/nlohmann/LICENSE.MIT"):
        yield "RexLiveless/" + name, ROOT / "third_party/rexliveless" / name
    for name in ("imgui-src/LICENSE.txt", "sdl3-src/LICENSE.txt", "vulkan_headers-src/LICENSE.md",
                 "vulkan_headers-src/LICENSES/Apache-2.0.txt", "vulkan_headers-src/LICENSES/MIT.txt"):
        yield name, ROOT.parent / "Crackdown/out/build/release/_deps" / name
    deps = ROOT.parent / "Condemned 2/.deps"
    yield "tomlplusplus/LICENSE", deps / "tomlplusplus/LICENSE"
    for name in ("LICENSE-LLVM.txt", "LICENSE-MIT.txt", "LICENSE-MS.txt"):
        yield "DXC/" + name, deps / "dxc-1.8.2505.1" / name
    for name in ("sdk_license.rtf", "sdk_third_party_notices.rtf"):
        yield "Windows-SDK/" + name, PROGRAMS / "Windows Kits/10/Licenses/10.0.26100.0" / name
    yield "FFmpeg-LICENSE.txt", build / "FFmpeg-LICENSE.txt"
    yield "GPL-3.0.txt", ROOT / "licenses/GPL-3.0.txt"


def inputs(build, kit):
    cache = (build / "CMakeCache.txt").read_text(encoding="utf-8").splitlines()
    require("WET_SHIPPING:BOOL=ON" in cache and "CMAKE_BUILD_TYPE:STRING=Release" in cache,
            "Use a Release build configured with WET_SHIPPING=ON")
    check_translation(build / "generated/game")
    manifest, info = release_metadata(ROOT / "recomplauncher.json", ROOT / "tools/release/release.json")
    print(f"Windows {info[1]}, feed {info[0] or 'unconfigured'}")
    check_manager(manifest)
    for name in APPS:
        yield name, build / "launcher" / name
    yield "recomplauncher.json", ROOT / "recomplauncher.json"
    yield "assets/SETUP.txt", ROOT / "tools/release/SETUP.txt"
    yield "support/Read me.md", ROOT / "tools/release/Read me.md"
    for name in ("release.json", "check_updates.py", "install_update.py"):
        yield f"{PAYLOAD}/{name}", ROOT / "tools/release" / name
    for name in ("wet.cur", "wet.ico", "title_art.py"):
        yield f"{PAYLOAD}/{name}", ROOT / "launcher" / name
    for name in ("config/disc.sha256", "config/windows-defaults.txt", *(f"tools/{t}.py" for t in TOOLS)):
        yield f"{PAYLOAD}/{name}", ROOT / name
    for name in ("WET.exe", "avcodec-62.dll", "avutil-60.dll", "swresample-6.dll", "dxcompiler.dll", "dxil.dll"):
        yield "game/" + name, build / name
    yield "game/msvcp140_atomic_wait.dll", CRT / "msvcp140_atomic_wait.dll"
    for name in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        yield "game/" + name, CRT / name
        yield "game/compiler/" + name, CRT / name
    for name, ref in (("config/game.toml", ROOT / "config/game.toml"),
                      ("config/game.overrides", build / "generated/game/overrides.txt"),
                      ("xdk/7978/layout.toml", ROOT / "sdk/xdk/7978/layout.toml")):
        require(digest(kit / name) == digest(ref), f"Stale compiler file {kit / name}")
        yield "game/compiler/" + name, kit / name
    for name in ("WET.lib", "xex_recomp.exe", "wet_extract.exe", "clang.exe", "lld-link.exe", "LLVM-LICENSE.txt",
                 "include/cpu/ppc_context.h", "include/cpu/ppc_ops.h", "include/cpu/ppc_vmx.h"):
        yield "game/compiler/" + name, kit / name
    for name in ("cmath", "csetjmp", "cstdint", "cstring", "limits", "type_traits"):
        yield "game/compiler/include/freestanding/" + name, kit / "include/freestanding" / name
    for name, source in notices(build):
        yield "support/licenses/" + name, source
    yield from python_files()


def checked(build, kit):
    files = {}
    seen = {SUMS.casefold()}
    for name, path in inputs(build, kit):
        require(name.casefold() not in seen and ":" not in name and "\\" not in name and
                not any(part in ("", ".", "..") for part in name.split("/")), f"Unsafe package name {name}")
        seen.add(name.casefold())
        require(path.is_file() and path.resolve(strict=True) == path.absolute(), f"Missing or redirected input {path}")
        require(path.stat().st_size or name.startswith(PAYLOAD + "/python/Lib/"), f"Empty input {path}")
        if name.endswith((".exe", ".dll", ".pyd", ".lib")):
            data = path.read_bytes()
            if not name.endswith(".lib"):
                require(data.startswith(b"MZ"), f"Invalid binary {path}")
            # Preserve vendor-signed binaries. Reject local build paths in every binary,
            # and reject any absolute CodeView paths in executables built here.
            for encoding in ("utf-8", "utf-16-le"):
                require(all(p.encode(encoding) not in data for path in (ROOT.parent, Path.home())
                            for p in (str(path), path.as_posix())), f"Embedded local path in {name}")
            if name in (*APPS, "game/WET.exe", "game/compiler/xex_recomp.exe", "game/compiler/wet_extract.exe"):
                require(not re.search(rb"RSDS.{20}[a-zA-Z]:[\\/]", data, re.S), f"Embedded PDB path in {name}")
            if name == "game/WET.exe":
                check_host(data)
                check_scene_pipelines(data, (ROOT / "src/common/msaa_recipes.h").read_text("ascii"))
            if name in APPS:
                disc = ROOT / "config/disc.sha256"
                require(digest(disc).encode("utf-16-le") in data and disc.read_bytes() not in data,
                        f"Rebuild {name} with the pinned shared disc manifest")
                for dev in ("prepare.cmd", "build.cmd", ".cache\\", "Programs\\Python", "WET_TEST", "WET_PAD", "out\\build\\release"):
                    require(dev.encode("utf-16-le") not in data, f"Development code {dev} in {name}")
                require("portable.py".encode("utf-16-le") in data, f"Rebuild the portable launcher {name}")
            if name == APPS[0]:
                require("install_update.py".encode("utf-16-le") in data, "Rebuild the update-enabled launcher")
        require(owned(name), f"Updater does not own {name}")
        files[name] = path
    require(REQUIRED <= files.keys(), "Incomplete updater inventory")
    return dict(sorted(files.items()))


def sums(hashes):
    return "".join(f"{sha}  {name}\n" for name, sha in hashes.items()).encode("utf-8")


def verify(output, hashes):
    stage = output / NAME
    archive = output / ARCHIVE
    sha = digest(archive)
    require(archive.with_suffix(".zip.sha256").read_bytes() == sums({archive.name: sha}), "ZIP checksum mismatch")
    expected = hashes | {SUMS: hashlib.sha256(sums(hashes)).hexdigest()}
    directories = {p.as_posix() for name in expected for p in Path(name).parents if p != Path(".")}
    require(stage.is_dir() and stage.resolve() == stage.absolute(), f"Missing or redirected stage {stage}")
    require({p.relative_to(stage).as_posix() for p in stage.rglob("*")} == set(expected) | directories,
            "Staged directory has missing or extra entries")
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        require(len(names) == len(expected) and set(names) == {f"{NAME}/{name}" for name in expected},
                "ZIP has an incorrect wrapper, missing, extra or duplicate entries")
        for name, value in expected.items():
            path = stage / name
            require(path.resolve(strict=True) == path.absolute() and digest(path) == value,
                    f"Staged file differs from source: {name}")
            with z.open(f"{NAME}/{name}") as stream:
                require(hashlib.file_digest(stream, "sha256").hexdigest() == value, f"ZIP mismatch: {name}")
    release_metadata(stage / "recomplauncher.json", stage / PAYLOAD / "release.json")
    print(f"Verified {len(expected)} files in {stage} and {archive}\nSHA-256 {sha}")


def package(output, files, hashes):
    output.mkdir(parents=True, exist_ok=True)
    targets = (NAME, ARCHIVE, ARCHIVE + ".sha256")
    require(not any(os.path.lexists(output / p) for p in targets), "Candidate exists. Choose a fresh --output directory.")
    with tempfile.TemporaryDirectory(prefix=".wet-stage-", dir=output) as folder:
        tmp = Path(folder)
        stage = tmp / NAME
        for name, path in files.items():
            dest = stage / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
        (stage / SUMS).write_bytes(sums(hashes))
        archive = tmp / targets[1]
        with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
            for name in (*files, SUMS):
                z.write(stage / name, f"{NAME}/{name}")
        (tmp / targets[2]).write_bytes(sums({archive.name: digest(archive)}))
        verify(tmp, hashes)
        for name in targets:
            (tmp / name).rename(output / name)
    print(f"Staged under {output}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, default=ROOT / "out/build/shipping")
    p.add_argument("--compiler", type=Path, help="default: <build>/compiler")
    p.add_argument("--output", type=Path, default=ROOT / "out/dist", help="parent directory for the candidate")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="validate inputs without staging")
    mode.add_argument("--verify", action="store_true", help="check an existing folder and ZIP against the inputs")
    args = p.parse_args()
    try:
        files = checked(args.build, args.compiler or args.build / "compiler")
        print(f"Checked {len(files)} package inputs", flush=True)
        if args.check:
            return
        hashes = {name: digest(path) for name, path in files.items()}
        if args.verify:
            verify(args.output, hashes)
        else:
            package(args.output, files, hashes)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
