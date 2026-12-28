"""Build a local WET guest DLL from the supported disc and the Windows compiler kit."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


XEX_SHA256 = "55160c0ff325e8bca46c879126920ef4e108aeedd1a90d71fc373545b4c5bd9a"
XEX_SHA1 = "52a5c9f3a56de95584dd835475ff74b4d15e0cda"
UNITS = ("ppc_func_mapping", *(f"ppc_recomp.{n}" for n in range(128)))
# Pinned to WET's base disc, overrides and translator. Recheck both builds after a codegen change.
TRANSLATION_SHA256 = "0c206611a9ac2d14d5b35609c91bcfa810b40d63e36f1a5db2a1121021e97cd7"


def check_translation(work: Path) -> None:
    # A valid entry point alone can hide a damaged host binding or a different guest function.
    digest = hashlib.sha256()
    for name in ("host_bodies.cpp", "ppc_recomp_shared.h", "exports.def", *(n + ".cpp" for n in UNITS)):
        with (work / name).open("rb") as stream:
            digest.update(hashlib.file_digest(stream, "sha256").digest())
    if digest.hexdigest() != TRANSLATION_SHA256:
        raise ValueError("WET translation did not match the verified build. Retry setup before playing.")


def compile_order(work: Path):
    # Keep the link order stable, but start the largest translation units first.
    return sorted(UNITS, key=lambda unit: (work / (unit + ".cpp")).stat().st_size, reverse=True)


def stamp_for(host: Path) -> str:
    """Match sdk/runtime/app/game_code.cpp StampFor for the base disc."""
    info = host.stat()
    filetime = info.st_mtime_ns // 100 + 116444736000000000
    return f"{info.st_size} {filetime} {XEX_SHA1}"


def _check_cancel():
    signal = os.environ.get("WET_CANCEL_FILE")
    if signal and Path(signal).exists():
        raise InterruptedError("WET game code preparation cancelled.")


def compile_guest(root: Path, xex: Path, dest: Path) -> None:
    """Publish only a complete DLL at dest. The installer commits the host stamp."""
    _check_cancel()
    root = root.resolve()
    game = root / "game" if (root / "game").is_dir() else root
    kit = game / "compiler"
    dest = dest.absolute()
    log = dest.parent / "logs/compile.log"
    if log.resolve() != log:
        raise ValueError("Redirected WET compiler log.")
    if xex.stat().st_size != 22364160 or hashlib.sha256(xex.read_bytes()).hexdigest() != XEX_SHA256:
        raise ValueError("Expected WET's supported base disc default.xex.")
    if dest.resolve() == xex.resolve() or dest.resolve().is_relative_to(kit.resolve()):
        raise ValueError("Choose a DLL destination outside the compiler kit and disc image.")
    for name in ("xex_recomp.exe", "clang.exe", "lld-link.exe", "WET.lib", "config/game.toml",
                 "config/game.overrides", "xdk/7978/layout.toml"):
        path = kit / name
        if not path.is_file() or path.resolve() != path:
            raise FileNotFoundError(f"Restore game/compiler/{name} from the WET package.")

    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".wet-build-", dir=dest.parent) as folder:
        work = Path(folder)
        # No Visual Studio installation, system compiler headers or global linker options.
        env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "NUMBER_OF_PROCESSORS")
               if key in os.environ}
        env.update(TEMP=folder, TMP=folder, PATH=str(kit))

        def run(label, args):
            _check_cancel()
            result = subprocess.run(args, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                log.parent.mkdir(parents=True, exist_ok=True)
                with log.open("ab") as output:
                    output.write(f"{label} exited {result.returncode}\n".encode() + result.stdout)
                raise RuntimeError(f"{label} failed ({result.returncode}). See {log}.")
            _check_cancel()

        # The translator reads narrow argv. Keep the user's install path in the wide working directory.
        source = xex.resolve()
        if source.is_relative_to(work.parent):
            source = Path("..") / source.relative_to(work.parent)
        run("XEXRecomp", [kit / "xex_recomp.exe", kit / "config/game.toml", source,
                          ".", "--xdk", kit / "xdk"])
        with (work / "ppc_func_mapping.cpp").open("rb") as mapping:
            if (b"PPCEntryPoint = 0x8303B668u;" not in mapping.read(1024)
                    or XEX_SHA1 not in (work / "image_sha1.cpp").read_text("ascii")
                    or (work / "overrides.txt").read_bytes() != (kit / "config/game.overrides").read_bytes()):
                raise ValueError("The translated image does not match the WET runtime.")
        check_translation(work)
        include = kit / "include"
        cc = [kit / "clang.exe", "-target", "x86_64-pc-windows-msvc", "-fms-compatibility-version=19.40",
              "-std=c++20", "-O2", "-march=x86-64-v2", "-ffp-contract=off", "-fno-math-errno",
              "-mno-stack-arg-probe", "-fno-strict-aliasing", "-DNDEBUG", "-DPPC_GAME_CODE",
              "-nostdinc", "-nostdinc++", "-w", "-mllvm", "-inline-threshold=500",
              "-isystem", include / "freestanding", "-I", include]
        (work / "build.h").write_text('#include "ppc_recomp_shared.h"\n', encoding="ascii")
        run("Compiler setup", [*cc, "-x", "c++-header", "build.h", "-o", "build.pch"])

        def compile_unit(name):
            run(name, [*cc, "-include-pch", "build.pch", "-c", name + ".cpp", "-o", name + ".obj"])

        pool = ThreadPoolExecutor(max_workers=min(12, os.cpu_count() or 1))
        try:
            jobs = [pool.submit(compile_unit, unit) for unit in compile_order(work)]
            for done, task in enumerate(as_completed(jobs), 1):
                task.result()
                _check_cancel()
                step = done * 20 // len(UNITS)
                if step != (done - 1) * 20 // len(UNITS):
                    print(f"Compiling WET {step * 5}%", flush=True)
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
        run("Link", [kit / "lld-link.exe", "/dll", "/noentry", "/nodefaultlib", "/machine:x64",
                     "/opt:noicf", "/def:exports.def", "/implib:code.lib", "/out:WET.dll",
                     kit / "WET.lib", *(name + ".obj" for name in UNITS)])
        dll = work / "WET.dll"
        if b"WET.exe\0" not in dll.read_bytes():
            raise ValueError("Generated DLL does not import the WET host.")
        _check_cancel()
        dll.replace(dest)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "xex", "dest"):
        parser.add_argument(name, type=Path)
    options = parser.parse_args()
    compile_guest(options.root, options.xex, options.dest)
