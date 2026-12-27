"""Test a WET Windows ZIP in a new, muted, private desktop installation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import tomllib
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from smoke_launcher import ROOT, TESTS, digest, kernel, press, run, windows
from release.check_updates import RELEASE, package_name, package_root, release_info
from wet_shaders import INPUT_SHA256


VERSION = release_info(RELEASE)[1]
WRAPPER = package_root(VERSION)
PACKAGE = package_name(VERSION, "Windows")
MEDIA = "Renamed retail disc.iso"
LAYOUT = {"WET Launcher.exe", "Play WET.exe", "recomplauncher.json", "assets", "support", "game"}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def layout(root, managed=False):
    expected = LAYOUT | {"recompdata"} if managed else LAYOUT
    require({p.name for p in root.iterdir()} == expected, "Unexpected install root")
    require(all(p.resolve() == p for p in root.iterdir()), "Redirected install root")


def stage(archive, case, source):
    require(archive.name == PACKAGE, "Expected the versioned Windows ZIP")
    sha = digest(archive)
    require(archive.with_suffix(".zip.sha256").read_text().strip() == sha + "  " + archive.name,
            "Package checksum mismatch")
    root = case / WRAPPER
    case.mkdir()
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        require(len({n.casefold() for n in names}) == len(names), "Duplicate ZIP member")
        for n in names:
            require(n.startswith(WRAPPER + "/") and not any(c in n for c in "\\:")
                    and all(t not in ("", ".", "..") for t in n.split("/")), f"Unexpected ZIP path {n}")
        z.extractall(case)
    layout(root)
    sums = root / "support/SHA256SUMS"
    files = set()
    for line in sums.read_text(encoding="utf-8").splitlines():
        expected, name = line.split("  ", 1)
        path = root / name
        require(path.resolve() == path and path.is_relative_to(root) and path not in files
                and digest(path) == expected, f"File checksum mismatch at {name}")
        files.add(path)
    require(files | {sums} == {p for p in root.rglob("*") if p.is_file()}, "Unexpected package files")
    target = root / "assets" / MEDIA
    require(not target.exists(), "Unexpected disc image in package")
    print(f"Copying {source.name} to {target}", flush=True)
    shutil.copyfile(source, target)
    require(not source.samefile(target) and target.stat().st_nlink == 1 and digest(target) == digest(source),
            "Test ISO must be an independent, exact copy")
    record = dict(archive=str(archive), sha256=sha, manifest=digest(sums), iso_bytes=target.stat().st_size,
                  iso=str(target), hardlinks=target.stat().st_nlink, files=len(files) + 1)
    (case / "stage.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    print("Verified private test files", flush=True)


def read(path):
    return path.read_text(encoding="utf-8-sig", errors="replace") if path.is_file() else ""


def prepared(game):
    ready = game / ".wet-ready.json"
    record = json.loads(ready.read_bytes())
    guest = game / "WET.dll"
    require(digest(guest) == record["guest"], "Guest hash differs from setup receipt")
    assets = game.parent / "assets"
    data = assets / "installed" if (assets / "installed").exists() else assets
    shaders = data / "pc/shader-inputs.dat"
    require(digest(shaders) == INPUT_SHA256, "Unknown local shader input library")
    headers = {"shaders.bin": b"DXIL", "shaders_dxbc.bin": b"DXBC", "shaders_spirv.bin": b"SPRV",
               "pipelines.bin": b"XSP2"}
    require(set(record["cache"]) == set(headers), "Expected all four prepared caches for this D3D12 test GPU")
    for name, (size, sha) in record["cache"].items():
        path = game / "cache" / name
        require(size > 8 and path.stat().st_size >= size, f"Missing setup cache {name}")
        # Playing can append records. Only the initial prepared prefix must stay identical.
        h = hashlib.sha256()
        with path.open("rb") as stream:
            require(stream.read(4) == headers[name], f"Wrong cache format {name}")
            stream.seek(0)
            remaining = size
            while remaining:
                data = stream.read(min(remaining, 1 << 20))
                require(data, f"Truncated cache {name}")
                h.update(data)
                remaining -= len(data)
        require(h.hexdigest() == sha, f"Changed prepared prefix in {name}")
    return dict(guest=record["guest"], mtime=guest.stat().st_mtime_ns, receipt=digest(ready),
                stamp=digest(game / "compiler/work/WET/built.txt"), cache=record["cache"],
                shader_source=INPUT_SHA256, source_bytes=shaders.stat().st_size)


def install(root, report, hwnd, pid, desktop, handle):
    game = root / "game"
    log = root / "support/launcher/setup.log"
    report["setup_log"] = str(log)
    start = time.monotonic()

    def wait_for(label, text, count=1, timeout=1200):
        end = min(start + 1200, time.monotonic() + timeout)
        last = ""
        while time.monotonic() < end:
            tail = read(log)
            latest = tail.strip().splitlines()[-1] if tail.strip() else ""
            if latest != last:
                print(f"{time.monotonic()-start:.1f}s {latest}", flush=True)
                last = latest
            require(kernel.WaitForSingleObject(handle, 100) == 258, "Launcher exited during setup")
            for owner, cls, title, _ in windows(desktop):
                require(cls != "#32770", f"Unexpected dialog {owner}: {title}")
            require("WET setup:" not in tail and "Traceback" not in tail, tail[-600:])
            if tail.count(text) >= count:
                report[label] = round(time.monotonic() - start, 3)
                return tail
            time.sleep(.15)
        raise TimeoutError(f"Timed out waiting for {label}: {read(log)[-600:]}")

    time.sleep(2.5)
    press(hwnd, pid, 13)
    scan = wait_for("verified_at", "Ready to install.", timeout=300)
    time.sleep(1)
    require("Source: " + str(root / "assets" / MEDIA) in scan and "Verifying " + MEDIA + " 100%" in scan,
            "Missing renamed ISO verification")
    require(not any((root / path).exists() for path in ("assets/installed", "assets/disc", "assets/pc", "game/WET.dll",
                "game/.wet-ready.json", "game/cache", "game/settings.toml", "game/hdd")),
            "The first confirmation installed files")
    report["first_enter_scan_only"] = True
    press(hwnd, pid, 13)
    wait_for("confirmed_at", " prepare\n", timeout=45)
    wait_for("extracted_at", "Installing WET 100%")
    wait_for("compiling_at", "Compiling game code")
    wait_for("shader_setup_at", "Preparing shaders")
    setup = wait_for("installed_at", "WET is ready to play.", count=2)
    require("Preparing PC menus and HUD" in setup, "No menu preparation")
    report["prepared"] = prepared(game)
    settings = game / "settings.toml"
    require(settings.read_bytes() == (root / "support/payload/config/windows-defaults.txt").read_bytes(),
            "Installer defaults differ from packaged settings")
    # Mute only this installation. Keep the packaged executables and receipts untouched.
    with settings.open("a", encoding="ascii") as out:
        out.write('\nrenderer = "d3d12"\nmaster_volume = 0\npause_on_focus_loss = false\n'
                  'player1 = "keyboard"\nplayer2 = "none"\nplayer3 = "none"\nplayer4 = "none"\n')
    guard(game)
    time.sleep(.8)
    press(hwnd, pid, 27)
    time.sleep(1.5)
    # Home → Settings → Skip intro logos → Diagnostics → Game language → Home → Play.
    keys = (40, 40, 13, 40, 13, 40, 40, 13)
    if "Game language".encode("utf-16-le") in (root / "WET Launcher.exe").read_bytes():
        keys += (40, 13, 13)  # Auto → English → Français
        report["language_override"] = "fr_FR"
    return keys + (27, 38, 38, 13)


def guard(game):
    config = tomllib.loads(read(game / "settings.toml"))
    require(config.get("master_volume") == 0 and config.get("pause_on_focus_loss") is False
            and config.get("player1") == "keyboard" and all(config.get(f"player{i}") == "none" for i in (2,3,4)),
            "Unexpected controller or audio configuration")


def exercise(case, archive):
    root = case / WRAPPER
    game = root / "game"
    layout(root)
    info = json.loads((case / "stage.json").read_text(encoding="utf-8"))
    require(info["sha256"] == digest(archive) and info["manifest"] == digest(root / "support/SHA256SUMS") and
            info["iso"] == str(root / "assets" / MEDIA), "Wrong private installation")
    require(not (case / "run.json").exists() and not (root / "support/launcher").exists(),
            "Expected fresh, disposable staging")
    report = dict(status="failed", stage=info)
    manager = json.loads((root / "recomplauncher.json").read_text(encoding="utf-8"))["start"]
    require("Play WET.exe" in manager["program"] and manager["args"] == ["launch"] and
            manager["opens"] == "game", "Unexpected manager command")
    try:
        for label, app, args in (("launcher", "WET Launcher.exe", []), ("direct", "Play WET.exe", []),
                                 ("managed", "Play WET.exe", manager["args"])):
            gui = label == "launcher"
            cwd = case / (label + " unrelated cwd")
            cwd.mkdir()
            capture = "cwd-" + label
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
                ("PYTHON", "WET_", "XEX_", "REXLIVELESS_", "SDL_", "PATH", "VIRTUAL_ENV", "RECOMPLAUNCHER"))}
            if label == "managed":
                (root / "recompdata").mkdir(exist_ok=True)
                env.update(RECOMPLAUNCHER="1")  # Reopen the standalone fixture in its original layout.
            env.update(PATH=str(Path(os.environ["SystemRoot"]) / "System32"), SDL_AUDIO_DRIVER="dummy",
                       WET_REXLIVELESS="1", REXLIVELESS_SERVER="http://127.0.0.1:1396", XEX_CAPTURE_DIR=capture)
            result = report[label] = dict(entry=str(root / app), args=args, entry_cwd=str(cwd),
                                           path=env["PATH"], expected_game_cwd=str(game))
            wet = game / "logs/wet.log"
            if not gui:
                guard(game)
                # Deliberately inherit a stale flag. Both shortcuts must clear it.
                env["WET_DIAGNOSTICS"] = "1"
                previous = digest(wet), wet.stat().st_mtime_ns
            print(f"Testing {label} in {cwd}", flush=True)
            run(cwd, game, gui, result, args=args, environment=env, capture_ms=(4000, 9500),
                setup=(lambda *handles: install(root, report, *handles)) if gui else None)
            layout(root, managed=label == "managed")
            guard(game)
            require(prepared(game) == report["prepared"], "Guest, stamp or receipt changed during play")
            result["cache_bytes"] = {n: (game / "cache" / n).stat().st_size for n in report["prepared"]["cache"]}
            require(not (game / capture).exists() and not (game / "captures").exists(), "Shipping F3 capture enabled")
            require("d3d12core.dll" in result["loaded_modules"], "No D3D12 module")
            if not gui:
                require(previous == (digest(wet), wet.stat().st_mtime_ns), f"{label} changed the diagnostics log")
                result["quiet"] = True
                print(label + " passed without logging or captures", flush=True)
                continue
            log = read(wet)
            if wet.is_file():
                shutil.copyfile(wet, case / f"{label}.log")
            if "language_override" in report:
                require(tomllib.loads(read(game / "settings.toml")).get("language") == 4
                        and "global.fr_FR.lu" in log, f"{label} missed the French language override")
            require(not re.search("present failed|guest trap at|lost the GPU|shader compile failed", log, re.I),
                    "Check runtime log")
            for token in ("master_volume = 0", "D3D12 adapter:", "default.xex SHA1 52a5c9f3a56de95584dd835475ff74b4d15e0cda",
                          str(root / "assets/installed/disc"), str(game / "hdd"), "local profile active",
                          "boot: title 425307DB", "Exit (0)"):
                require(token in log, f"Missing diagnostic: {token}")
            movies = result["intro"] = re.findall(r"files: open game:\\movies0\\([^\\\r\n]+\.bik)", log, re.I)
            logos = ["Bethesda_Logo.bik", "A2M_Logo.bik"]
            if gui:
                require(result["launcher_minimized"] and result["launcher_restored"], "Launcher did not restore")
                require(movies[:2] == ["bethsofta2m_legaltext.bik", "VariousLogos.bik"]
                        and not set(logos).intersection(movies), f"Unexpected skipped intro: {movies}")
                prefs = root / "support/launcher/preferences.ini"
                lines = read(prefs).splitlines()
                require("skip_intro=1" in lines, "GUI did not persist Skip intro logos")
                # Reset only the disposable copy after the launcher closes. Both shortcuts
                # should use the original playlist independently of the GUI session.
                prefs.write_bytes(prefs.read_bytes().replace(b"skip_intro=1", b"skip_intro=0"))
            print(label + " passed", flush=True)
        report["status"] = "passed"
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        (case / "run.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="new test folder under out/tests")
    parser.add_argument("--archive", type=Path, default=ROOT / "out/dist" / PACKAGE)
    parser.add_argument("--iso", type=Path)
    parser.add_argument("--stage-only", action="store_true")
    args = parser.parse_args()
    case = TESTS / args.name
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,58}", args.name) and case.resolve() == case
            and case.parent == TESTS, "Unsafe test path")
    if not case.exists():
        source, = [args.iso] if args.iso else list(ROOT.glob("*.iso"))
        stage(args.archive.resolve(), case, source)
    if not args.stage_only:
        exercise(case, args.archive)


if __name__ == "__main__":
    main()
