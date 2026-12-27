"""Run a muted Chapter 1 replay with a portable build's installed guest and assets."""
import argparse
import ctypes as c
from ctypes import wintypes as w
import json
from pathlib import Path
import re
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smoke
import prepare
from portable_compile import stamp_for
from smoke_portable import WRAPPER, layout, read, require
from wet_shaders import INPUT_SHA256
from verify_run import verify


def test_case(name):
    path = smoke.TESTS / name
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,58}", name) and path.resolve() == path, "Unsafe case")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installation", help="smoke_portable.py test case")
    parser.add_argument("name", help="fresh replay case")
    parser.add_argument("--seed", help="independent shader-preparation test case with game/cache")
    parser.add_argument("--repeat", help="start with the cache from a passed replay of this installed pair")
    parser.add_argument("--renderer", choices=("d3d12", "d3d11", "vulkan"), default="d3d12")
    smoke.graphics_options(parser)
    parser.add_argument("--resume", metavar="RUN", help="resume the verified replay checkpoint after maintenance")
    parser.add_argument("--settings", metavar="RUN", help="load PC settings from a passed menu test")
    parser.add_argument("--particles", action="store_true", help="capture full draw traces during the first jumping shot")
    parser.add_argument("--motion", action="store_true", help="sample the Chapter 1 cinematic, jump and landing")
    parser.add_argument("--no-body-motion", action="store_true", help="use Rubi's original animation for comparison")
    options = parser.parse_args()
    if options.resume and options.settings:
        parser.error("Resume uses its own saved bindings")
    if options.particles and options.resume:
        parser.error("Particle captures require the first jumping shot")
    if options.motion and (options.particles or options.resume):
        parser.error("Motion captures use the first fight and presentation-only readback")
    smoke.REPLAY = smoke.ROOT / "out/build/shipping/replay/WET.exe"
    require(smoke.REPLAY.is_file() and smoke.REPLAY.stat().st_mtime_ns >=
            (smoke.REPLAY.parents[1] / "WET.exe").stat().st_mtime_ns, "Build with build.cmd --shipping --replay")
    case, folder = test_case(options.installation), test_case(options.name)
    require(" " not in options.name, "Replay names cannot contain spaces")
    root = case / WRAPPER
    game = root / "game"
    layout(root, managed=(root / "recompdata").is_dir())
    stage = json.loads((case / "stage.json").read_bytes())
    require(stage["manifest"] == smoke.digest(root / "support/SHA256SUMS"), "Changed package manifest")
    require(smoke.digest(game / "WET.exe") + "  game/WET.exe" in read(root / "support/SHA256SUMS").splitlines(),
            "Unexpected installed host")
    require((game / "compiler/work/WET/built.txt").read_text().strip() == stamp_for(game / "WET.exe"),
            "Installer has not finished building the guest")
    # The portable compiler only writes compile.log on failure.
    receipt = json.loads((game / ".wet-ready.json").read_bytes())
    require(receipt["guest"] == smoke.digest(game / "WET.dll"), "Installed guest differs from setup receipt")
    if options.repeat:
        seed = test_case(options.repeat)
        previous = json.loads((seed / "run.json").read_bytes())
        require(previous["status"] == "passed" and previous["options"]["renderer"] == options.renderer
                and previous["archive_sha256"] == stage["sha256"]
                and previous["sha256"]["WET.dll"] == smoke.digest(game / "WET.dll")
                and previous["sha256"]["WET.exe"] == smoke.digest(smoke.REPLAY), "Different replay")
    else:
        seed = test_case(options.seed) / "game" if options.seed else game
        require(smoke.digest(seed / "WET.exe") == smoke.digest(game / "WET.exe"), "Different shader preparation host")
    template = "pc_remap21" if options.resume else "pc_fight21"
    route = json.loads((smoke.TESTS / template / "run.json").read_bytes())["options"]
    # A full-trace pass can still be compiling when a state is first logged.
    # Give the cutscene and the first tutorial time to start accepting input.
    intro = 0
    if options.particles or options.motion:
        intro = 10000 if options.renderer == "d3d12" else 20000
    delay = 6000 if options.renderer == "vulkan" or options.particles or options.motion else 0
    def shift(event):
        at, rest = event.split(":", 1)
        ms = int(at)
        return f"{ms + (intro if ms >= 44000 else 0) + (delay if ms >= 52000 else 0)}:{rest}"
    captures = route["capture"] if options.renderer == "d3d12" else [63.2, 74.5, 81.5]
    if options.particles:
        # Full D3D12 captures can coalesce while the previous dump is being written.
        captures = [60.1, 81.5] if options.renderer == "d3d12" else [59.4, 60.1, 60.8, 81.5]
    events = ",".join(map(shift, route["events"].split(",")))
    offset = (intro + delay) / 1000
    captures = [t + offset for t in captures]
    if options.motion:
        captures = [43.5, 47, 51] + [offset + t / 10 for t in range(579, 642, 3)]
    command = [options.name, "--renderer", options.renderer, "--seconds", str(route["seconds"] + offset),
               "--capture", *map(str, captures), "--sync", *map(shift, route["sync"]),
               "--events", events, "--guide", "--warm",
               "--output-height", str(options.output_height), "--render-percent", str(options.render_percent),
               "--msaa", str(options.msaa), "--aniso", str(options.aniso)]
    if not options.particles:
        command.append("--present-only")
    if options.settings:
        command.extend(["--settings", options.settings])
    args = smoke.options(command)
    if options.resume:
        require(options.renderer == "d3d12", "Use the D3D12 settings replay for resume")
        profile = test_case(options.resume)
        proof = json.loads((case / "maintenance-profile/report.json").read_bytes())
        for name, (_, sha) in proof["protected"].items():
            if name.startswith("game\\hdd\\"):
                require(smoke.digest(root / name) == sha == smoke.digest(profile / Path(name).relative_to("game")),
                        "Changed checkpoint after maintenance")
        args.profile = options.resume
        args.settings = route["settings"]
        args.fps_cap = route["fps_cap"]
    folder.mkdir()
    report = dict(status="failed", options=vars(args), source=str(game), cwd=str(folder), cache_source=str(seed),
                  archive_sha256=stage["sha256"], host_substitution="Muted WET_replay, identical import library")
    try:
        smoke.check(smoke.user.SetThreadDpiAwarenessContext(w.HANDLE(-4)))
        smoke.stage(folder, args, report, game, seed)
        if options.no_body_motion:
            with (folder / "settings.toml").open("a", encoding="ascii") as settings:
                settings.write("body_motion = false\n")
            report["body_motion"] = False
        data = root / "assets"
        if (data / "installed").exists():
            data /= "installed"
        assets = folder / data.relative_to(root)
        for sub in ("disc", "pc/lu0"):
            src = data / sub
            require(src.resolve() == src, "Unexpected asset mount")
            shutil.copytree(src, assets / sub, symlinks=True)
        inputs = Path("pc/shader-inputs.dat")
        source = data / inputs
        require(source.resolve() == source, "Unexpected shader input mount")
        shutil.copyfile(source, assets / inputs)
        require(smoke.digest(assets / inputs) == INPUT_SHA256, "Wrong shader input library")
        report["sha256"][(assets / inputs).relative_to(folder).as_posix()] = INPUT_SHA256
        prepare.installed(prepare.manifest(), folder=assets / "disc")
        from portable import MOVIES
        for name, sha in MOVIES.items():
            require(smoke.digest(assets / "pc/lu0" / name) == sha, f"Wrong {name}")
        smoke.run(folder, args, report)
        log = read(folder / "logs/wet.log")
        require(str(assets / "disc") in log and str(folder / "hdd") in log, "Wrong replay mount")
        require(report["exit"] == 0 and not report.get("forced") and "Exit (0)" in log, "Unclean shutdown")
        if options.repeat:
            files = {"d3d12": ("shaders.bin", "pipelines.bin"), "d3d11": ("shaders_dxbc.bin",),
                     "vulkan": ("shaders_spirv.bin",)}
            for file in files[options.renderer]:
                require(smoke.digest(folder / "cache" / file) == smoke.digest(seed / "cache" / file), f"Changed {file}")
        report["status"] = "passed"
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        (folder / "run.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    verify(options.name, False)
    if options.repeat:
        print("Prepared caches stayed byte-identical during warm replay.")


if __name__ == "__main__":
    main()
