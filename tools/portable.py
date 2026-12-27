"""WET Windows installer. Shared by the graphical launcher and RecompLauncher."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import prepare
from portable_compile import compile_guest, stamp_for
import wet_hud
import wet_menu
import wet_shaders

def storage(root):
    """Keep the packaged runtime read-only when a launcher supplies a data folder."""
    folder = os.getenv("RECOMPLAUNCHER_DATA") or os.getenv("WET_DATA")
    if not folder:
        return root / "game", root / "assets"
    game = Path(folder)
    # A library can live on a mounted drive. Resolve its parent, then check
    # the data folder itself and every installation output for redirects.
    if game.is_absolute() and ".." not in game.parts:
        game = Path(os.path.realpath(game.parent)) / game.name
    return game, game / "assets"


ROOT = TOOLS.parents[2]
BUNDLE = ROOT / "game"
GAME, ASSETS = storage(ROOT)
HOST = BUNDLE / "WET.exe"
GUEST = GAME / "WET.dll"
STAMP = GAME / "compiler/work/WET/built.txt"
READY = GAME / ".wet-ready.json"
RESUME = GAME / ".wet-compiled.json"
PENDING = ROOT / "support/.prepare-required"
DATA = ASSETS / "installed"
PC = DATA / "pc/lu0"
INPUTS = DATA / "pc/shader-inputs.dat"
MOVIES = {
    "global.lu": "87e29dcfb151d0c3b3d0983e6c868321d37c7bf0e8e31cc412153458d7340b6d",
    "pausemenu.lu": "59c2f83edb0e97a39938437972a65588b859ecdc762c4536649a49a48c0b9ea3",
    "extracontent.lu": "9454201f86f162bfe4955673f390f22b05ee5890fa7e61fa831d38d8d726a059",
    "startmenu.lu": "a8c7bfbb4ee88f7f3dec8b932deff314fbb6bd1348dbe8cd76aebe50d502a997",
}
SHADERS = {"shaders.bin": b"DXIL", "shaders_dxbc.bin": b"DXBC", "shaders_spirv.bin": b"SPRV"}
PIPELINES = "pipelines.bin"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def cancelled():
    signal = os.getenv("WET_CANCEL_FILE")
    if signal and Path(signal).exists():
        raise InterruptedError("Setup cancelled. Verified files can be reused.")


def local(path):
    check(path.resolve() == path and (path.is_relative_to(ROOT) or path.is_relative_to(GAME)),
          f"Redirected installation path: {path}")
    return path


def ensure_storage(root, game, assets):
    if game == root / "game" and assets == root / "assets":
        return
    check(game.is_absolute() and game.parent != game and game.resolve() == game and not root.is_relative_to(game) and
          not any(game.is_relative_to(root / name) for name in ("game", "support", "assets")),
          "Choose an absolute, separate WET data folder without redirects.")
    for name in ("assets", "launcher", "logs", "cache", "hdd", "settings.toml", ".wet.lock"):
        path = game / name
        check(path.resolve() == path, f"Redirected WET data path: {path}")
    assets.mkdir(parents=True, exist_ok=True)


def pending_update():
    # Only WET's standalone updater owns the package's preparation marker.
    return (os.environ.get("RECOMPLAUNCHER") != "1" and os.environ.get("WET_APPIMAGE") != "1"
            and local(PENDING).exists())


def configure_install():
    """Use one data root for the disc and generated assets, including repairs."""
    global DATA, PC, INPUTS
    ensure_storage(ROOT, GAME, ASSETS)
    DATA = local(ASSETS / "installed")
    if (ASSETS == ROOT / "assets" and not DATA.exists() and local(ASSETS / "disc/default.xex").is_file()
            and (local(READY).is_file() or local(ASSETS / "pc/shader-inputs.dat").is_file())):
        DATA = ASSETS
    prepare.DISC = local(DATA / "disc")
    PC = local(DATA / "pc/lu0")
    INPUTS = local(DATA / "pc/shader-inputs.dat")
    return DATA


def digest(path, limit=None):
    with local(path).open("rb") as stream:
        if limit is None:
            return hashlib.file_digest(stream, "sha256").hexdigest()
        h = hashlib.sha256()
        while limit > 0:
            chunk = stream.read(min(limit, 1024 * 1024))
            check(chunk, f"Incomplete file: {path.name}")
            h.update(chunk)
            limit -= len(chunk)
        return h.hexdigest()


def atomic(path, data):
    local(path).parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as temp:
        new = Path(temp) / "new"
        new.write_bytes(data)
        new.replace(path)


def package(deep):
    manifest = local(ROOT / "support/SHA256SUMS")
    rows = {}
    for line in manifest.read_text(encoding="utf-8").splitlines():
        expected, name = line.split("  ", 1)
        check((ROOT / name).is_relative_to(ROOT), f"Invalid package entry: {name}")
        check(name not in rows, f"Duplicate package entry: {name}")
        rows[name] = expected
    check({"game/WET.exe", "game/compiler/WET.lib", "game/compiler/config/game.toml",
           "game/compiler/wet_extract.exe", "support/payload/tools/wet_shaders.py",
           "support/payload/tools/portable_compile.py"} <= rows.keys(), "Incomplete package inventory.")
    # A launcher or release-notes update leaves the verified guest usable.
    # Keep this set in sync with install_update.plan.
    inputs = {}
    for name, expected in rows.items():
        if name.startswith(("game/", "support/payload/tools/", "support/payload/config/")):
            inputs[name] = expected
        if deep or name in inputs:
            cancelled()
            check(digest(ROOT / name) == expected, f"Restore {name} from the original ZIP.")
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode("utf-8")).hexdigest()


def source(files, chosen):
    if chosen is not None:
        check(chosen.strip(), "Select a WET ISO or an extracted disc folder.")
        candidates = [Path(chosen).resolve(strict=True)]
    else:
        candidates = sorted(p for p in ASSETS.iterdir() if p.suffix.lower() == ".iso" and p.is_file())
        if not candidates:
            folders = [ASSETS, *ASSETS.iterdir()]
            if DATA != ASSETS and DATA.exists():
                folders = [prepare.DISC, *(p for p in folders if p not in (DATA, ASSETS / "disc"))]
            candidates = [p for p in folders if (p / "default.xex").is_file()]
    matches, errors = [], []
    for path in candidates:
        cancelled()
        try:
            if path.is_dir():
                prepare.installed(files, folder=path)
                matches.append((path, None))
            else:
                matches.append((path, prepare.verify_iso(path, files)))
        except InterruptedError:
            raise
        except (ValueError, OSError) as error:
            errors.append(f"{path.name}: {error}")
    check(matches, "\n".join(errors) or "Place your WET ISO in assets or select an extracted disc folder.")
    check(len(matches) == 1, "Multiple verified WET discs. Select one in Game files.")
    print(f"Source: {matches[0][0]}")
    return matches[0]


def progress(amount, message):
    if os.environ.get("RECOMPLAUNCHER") == "1":
        print(f"progress {amount} {message}", flush=True)


def setup_source(files, identity, chosen, ready, current):
    """Both managed launchers accept a new pick or rebuild from the retained disc."""
    if os.environ.get("RECOMPLAUNCHER") != "1":
        return source(files, chosen)
    progress(0, "Checking WET files")
    selected = None
    if chosen is not None:
        # Never silently accept a different pick just because a prior build exists.
        try:
            selected = source(files, chosen)
        except InterruptedError:
            raise
        except (OSError, ValueError) as error:
            reason = " ".join(str(error).splitlines())
            print(f"wrong-input game Choose the {prepare.IDENTITY} base disc. {reason}", flush=True)
            raise
    if local(READY).is_file():
        try:
            ready(files, identity, True)
        except (FileNotFoundError, ValueError, KeyError, TypeError):
            pass  # Repair missing, stale or damaged outputs below.
        else:
            progress(1, "Already built")
            return None
    if selected is None:
        retained = prepare.DISC if (prepare.DISC / "default.xex").is_file() else None
        selected = source(files, str(retained) if retained else None)
    cancelled()
    # A killed setup must not leave prepare.done pointing at a partial build.
    if READY.is_file():
        if current(receipt(), identity):
            READY.replace(local(RESUME))
        else:
            READY.unlink()
    progress(0.25, "Installing verified disc files")
    return selected


def movies_valid():
    return all(local(PC / name).is_file() and digest(PC / name) == sha for name, sha in MOVIES.items())


def build_movies():
    if movies_valid():
        return
    print("Preparing PC menus and HUD")
    local(PC).mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=PC) as temp:
        stage = Path(temp)
        wet_menu.main(DATA, stage)
        (stage / "global.lu").write_bytes(wet_hud.make_archive((prepare.DISC / "lu0/global.lu").read_bytes()))
        for name, sha in MOVIES.items():
            check(digest(stage / name) == sha, f"Generated {name} differs from the verified PC menu.")
        cancelled()
        for name in MOVIES:
            (stage / name).replace(local(PC / name))


def receipt(path=None):
    try:
        value = json.loads(local(path or READY).read_bytes())
        return value if isinstance(value, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, UnicodeError):
        return {}


def current(record, identity):
    return (record.get("package") == identity and local(GUEST).is_file() and
            record.get("guest") == digest(GUEST) and local(STAMP).is_file() and
            STAMP.read_bytes() == (stamp_for(HOST) + "\n").encode("ascii"))


def inputs_valid():
    return local(INPUTS).is_file() and digest(INPUTS) == wet_shaders.INPUT_SHA256


def cache_info(name):
    path = local(GAME / "cache" / name)
    size = path.stat().st_size
    pipeline = name == PIPELINES
    layout = struct.Struct("<96sIIII" if pipeline else "<QQII")
    expected = struct.pack("<4sI", SHADERS.get(name, b"XSP2"), layout.size if pipeline else 2)
    keys = set()
    with path.open("rb") as stream:
        check(stream.read(8) == expected, f"Invalid cache header in {name}.")
        while stream.tell() < size:
            raw = stream.read(layout.size)
            check(len(raw) == layout.size, f"Truncated record in {name}.")
            fields = layout.unpack(raw)
            length = sum(fields[1:4]) if pipeline else fields[2]
            check(length and stream.seek(length, 1) <= size, f"Truncated program in {name}.")
            # Extra MSAA entries from a previous play session must not mask
            # missing single-sample recipes in the installation.
            if not pipeline or struct.unpack_from("<I", fields[0], 36)[0] == 1:
                keys.add(fields[0])
    check(len(keys) >= (6909 if pipeline else 5897), f"Incomplete cache in {name}.")
    print(f"Prepared {len(keys)} entries in {name}.")
    return [size, digest(path)]


def shaders():
    print("Preparing shaders and local pipelines", flush=True)
    if not inputs_valid():
        wet_shaders.write_inputs(DATA, INPUTS, helper=local(BUNDLE / "compiler/wet_extract.exe"))
        check(inputs_valid(), "Shader source extraction failed. Verify your disc and retry.")
    cancelled()
    for name in (*SHADERS, PIPELINES):
        local(GAME / "cache" / name)
    env = {k: v for k, v in os.environ.items() if k not in ("WET_DIAGNOSTICS", "WET_GITHUB_TOKEN")}
    with subprocess.Popen([HOST, "--prepare-shaders"], cwd=BUNDLE, env=env,
                          stdout=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        for line in proc.stdout:
            print(line.rstrip(), flush=True)
    cancelled()
    check(proc.returncode in (0, 2), f"Shader preparation failed. Check {GAME / 'logs/shader-preparation.log'} and retry.")
    records = {name: cache_info(name) for name in SHADERS}
    if proc.returncode == 0:
        records[PIPELINES] = cache_info(PIPELINES)
    else:
        print("D3D12 pipeline preloading unavailable. Using local shaders and on-demand pipeline creation.")
    return records


def ready(files, identity, deep):
    check(not pending_update(), "Choose Prepare in WET Launcher to finish the update.")
    record = receipt()
    check(current(record, identity), "WET game code is missing or stale. Run Install again.")
    check(digest(prepare.DISC / "default.xex") == files["default.xex"][1], "Verify the WET disc in Game files.")
    check(movies_valid(), "PC menus or HUD are missing or damaged. Run Install again.")
    check(inputs_valid(), "WET shader inputs are missing or damaged. Run Install again.")
    if deep:
        prepare.installed(files)
    # Normal play appends shaders. Check the setup prefix, allowing new draws.
    cache = record.get("cache")
    check(isinstance(cache, dict) and set(cache) in (set(SHADERS), {*SHADERS, PIPELINES}),
          "Missing shader inventory. Run Install again.")
    for name, (size, sha) in cache.items():
        path = local(GAME / "cache" / name)
        check(isinstance(size, int) and size > 8 and path.stat().st_size >= size and
              (not deep or digest(path, size) == sha), f"Restore {name} by running Install again.")


def install(files, identity, chosen):
    selected = setup_source(files, identity, chosen, ready, current)
    if selected is None:
        return
    path, rows = selected
    if path != prepare.DISC:
        prepare.install(path, rows, files)
    cancelled()
    progress(0.5, "Preparing menus and game code")
    build_movies()
    stamp = stamp_for(HOST)
    if current(receipt(), identity) or current(receipt(RESUME), identity):
        print("Reusing verified WET game code")
    else:
        print("Compiling game code from your WET disc")
        compile_guest(ROOT, prepare.DISC / "default.xex", local(GUEST))
        atomic(STAMP, (stamp + "\n").encode("ascii"))
        # Keep this separate from readiness until every cache has been verified.
        atomic(RESUME, json.dumps({"package": identity, "guest": digest(GUEST)}).encode("ascii"))
    cancelled()
    progress(0.75, "Preparing shaders and local pipelines")
    cache = shaders()
    cancelled()
    check(stamp == stamp_for(HOST), "WET changed during installation. Retry setup.")
    settings = local(GAME / "settings.toml")
    if not settings.exists():
        with settings.open("xb") as output:
            output.write((TOOLS.parent / "config/windows-defaults.txt").read_bytes())
    record = {"package": identity, "guest": digest(GUEST), "cache": cache}
    atomic(READY, json.dumps(record, indent=2).encode("ascii"))
    local(RESUME).unlink(missing_ok=True)
    if pending_update():
        PENDING.unlink()
    progress(1, "WET is ready")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["verify-source", "prepare", "ready", "verify-files"])
    parser.add_argument("--game")
    args = parser.parse_args()
    check(TOOLS == ROOT / "support/payload/tools", "Run the portable installer from the extracted WET package.")
    check(not (BUNDLE / "assets").exists(), "Move the extra game/assets folder before continuing.")
    configure_install()
    files = prepare.manifest()
    if args.action == "verify-source":
        source(files, args.game)
        print(f"{prepare.IDENTITY}. Ready to install.")
        return
    identity = package(args.action == "verify-files")
    if args.action == "prepare":
        install(files, identity, args.game)
    else:
        ready(files, identity, args.action == "verify-files")
    print("WET is ready to play.")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        print(f"WET setup: {error}", file=sys.stderr)
        sys.exit(1)
