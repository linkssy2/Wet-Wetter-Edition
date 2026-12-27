"""Compile this installation's verified WET disc into a Linux x86-64 guest."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from portable_compile import UNITS, XEX_SHA1, XEX_SHA256, _check_cancel, check_translation, compile_order


# Ubuntu 22.04 ships Python 3.10. The shared installer uses the 3.11 file helper.
if not hasattr(hashlib, "file_digest"):
    def file_digest(stream, algorithm):
        digest = hashlib.new(algorithm)
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        return digest
    hashlib.file_digest = file_digest


def check_elf(path, *, shared=False):
    with path.open("rb") as stream:
        header = stream.read(20)
    if (header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\x3e\0"
            or header[16:18] not in ((b"\x03\0",) if shared else (b"\x02\0", b"\x03\0"))):
        raise ValueError(f"Invalid Linux x86-64 binary {path.name}.")


def compile_guest(game: Path, xex: Path, dest: Path):
    kit = game / "compiler"
    for path in (kit / "xex_recomp", kit / "clang++", kit / "ld.lld"):
        if path.resolve() != path or not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError(f"Restore {path} and ensure it has execute permission.")
        check_elf(path)
    if xex.stat().st_size != 22364160 or hashlib.sha256(xex.read_bytes()).hexdigest() != XEX_SHA256:
        raise ValueError("Expected WET's supported base disc default.xex.")
    log = dest.parent / "logs/compile.log"
    if log.resolve() != log:
        raise ValueError("Redirected WET compiler log.")
    with TemporaryDirectory(dir=dest.parent, prefix=".wet-build-") as temp:
        work = Path(temp)

        def run(label, args):
            _check_cancel()
            result = subprocess.run(args, cwd=work, env={"TMPDIR": temp, "PATH": str(kit)},
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if result.returncode:
                log.parent.mkdir(parents=True, exist_ok=True)
                failure = work / (label + ".log")
                failure.write_bytes(f"{label} exited {result.returncode}\n".encode() + result.stdout)
                failure.replace(log)
                raise RuntimeError(f"{label} failed ({result.returncode}). See {log}.")
            _check_cancel()

        print("Translating the WET disc", flush=True)
        run("XEXRecomp", [kit / "xex_recomp", kit / "config/game.toml", xex, ".", "--xdk", kit / "xdk"])
        with (work / "ppc_func_mapping.cpp").open("rb") as mapping:
            if (b"PPCEntryPoint = 0x8303B668u;" not in mapping.read(1024)
                    or XEX_SHA1 not in (work / "image_sha1.cpp").read_text("ascii")
                    or (work / "overrides.txt").read_text("ascii") != (kit / "config/game.overrides").read_text("ascii")):
                raise ValueError("The translated image does not match the WET runtime.")
        check_translation(work)

        include = kit / "include"
        flags = [kit / "clang++", "-std=c++20", "-O2", "-march=x86-64-v2", "-ffp-contract=off",
                 "-fno-math-errno", "-fno-strict-aliasing", "-fPIC", "-fno-exceptions", "-fno-rtti",
                 "-DNDEBUG", "-w", "-nostdinc", "-nostdinc++", "-isystem", include / "freestanding", "-I", include]
        (work / "build.h").write_text('#include "exports.h"\n#include "ppc_recomp_shared.h"\n', "ascii")
        run("Compiler setup", [*flags, "-x", "c++-header", "build.h", "-o", "build.pch"])

        def compile_unit(unit):
            run(unit, [*flags, "-include-pch", "build.pch", "-c", unit + ".cpp", "-o", unit + ".o"])

        pool = ThreadPoolExecutor(max_workers=min(10, os.cpu_count() or 1))
        try:
            jobs = [pool.submit(compile_unit, unit) for unit in compile_order(work)]
            for done, task in enumerate(as_completed(jobs), 1):
                task.result()
                step = done * 20 // len(UNITS)
                if step != (done - 1) * 20 // len(UNITS):
                    print(f"Compiling WET {step * 5}%", flush=True)
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
        run("Link", [kit / "ld.lld", "-shared", "-o", "WET.so", *(name + ".o" for name in UNITS)])
        module = work / "WET.so"
        check_elf(module, shared=True)
        _check_cancel()
        module.replace(dest)
