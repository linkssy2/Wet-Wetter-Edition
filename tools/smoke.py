"""Run the isolated WET replay host on a private Windows desktop by default.

Build first with build.cmd --target WET_replay.
Example: python tools/smoke.py intro01 --seconds 30 --capture 6 16 27
Each run needs a new name. F3 captures guest output before host UI composition.
"""
import argparse
from collections import deque
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import tomllib
import uuid

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "out/build/release"
REPLAY = BUILD / "replay/WET.exe"
TESTS = ROOT / "out/tests"
sys.path.insert(0, str(ROOT / "tools"))
from wet_route import ROUTES, stage_route
user = c.WinDLL("user32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
user.CreateDesktopW.restype = w.HANDLE


class Startup(c.Structure):
    _fields_ = [("cb", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR),
                ("title", w.LPWSTR), ("layout", w.DWORD * 8), ("show", w.WORD),
                ("count", w.WORD), ("handles", w.HANDLE * 4)]


class Process(c.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


def check(value):
    if not value:
        raise c.WinError(c.get_last_error())
    return value


def input_events(spec, seconds):
    events = []
    for token in spec.split(",") if spec else ():
        match = re.fullmatch(r"([0-9]{1,9}):(key|click|move|absolute|cursor|wheel|pad):(-?[0-9]{1,9})(?::(-?[0-9]{1,9}))?", token)
        if not match:
            raise ValueError(f"Invalid event: {token}")
        ms, op, x, y = match.groups()
        ms, x, y = int(ms), int(x), int(y) if y else None
        if op == "pad":
            if y is not None or not 0 <= x < 0x8000000:
                raise ValueError(f"Expected a decimal replay pad state: {token}")
            events.append((ms, op, x, 0))
        elif op in ("key", "click"):
            valid = x in (1, 2, 4, 5, 6) if op == "click" else 1 <= x <= 254
            if not valid or not y or y < 0:
                raise ValueError(f"Expected a decimal VK and positive hold time: {token}")
            events.extend([(ms, op, x, 1), (ms + y, op, x, 0)])
        elif op == "wheel":
            if y is not None or not x or abs(x) > 273:
                raise ValueError(f"Invalid wheel notch count: {token}")
            events.append((ms, op, x, 0))
        else:
            if y is None or (op in ("cursor", "absolute") and not (0 <= x < 1280 and 0 <= y < 720)):
                raise ValueError(f"Expected dx:dy or client x:y within 1280x720: {token}")
            events.append((ms, op, x, y))
    if any(e[0] >= seconds * 1000 for e in events):
        raise ValueError("All events including releases must fall within the run")
    return deque(sorted(events, key=lambda e: e[0]))


def post_event(hwnd, state, op, x, y):
    # Only this replay window receives input. Never move the system pointer.
    point, buttons = state
    if op == "pad":
        msg, wp, lp = 0x8000 + 43, x, 0
    elif op == "move":
        msg, wp, lp = 0x8000 + 42, x, y
    elif op == "key":
        msg, wp = (0x100 if y else 0x101), x
        lp = 1 | user.MapVirtualKeyW(x, 0) << 16 | (0 if y else 0xC0000000)
    else:
        if op == "cursor":
            point = w.POINT(x, y)
            msg, wp = 0x200, buttons
        elif op == "click":
            msg, mask = {1: (0x201, 1), 2: (0x204, 2), 4: (0x207, 16),
                         5: (0x20B, 32), 6: (0x20B, 64)}[x]
            msg += 1 - y
            buttons = buttons | mask if y else buttons & ~mask
            wp = buttons | (max(x - 4, 0) << 16)
        else:
            msg, wp = 0x20A, buttons | ((120 * x & 65535) << 16)
        coords = w.POINT(point.x, point.y)
        if op == "wheel":
            check(user.ClientToScreen(hwnd, c.byref(coords)))
        lp = (coords.x & 65535) | ((coords.y & 65535) << 16)
    check(user.PostMessageW(hwnd, msg, w.WPARAM(wp), w.LPARAM(lp)))
    return point, buttons


def graphics_options(parser):
    parser.add_argument("--output-height", type=int, choices=(720, 1080, 1440), default=720,
                        help="16:9 window height for private renderer tests")
    parser.add_argument("--render-percent", type=int, choices=(50, 75, 100, 125, 150, 200), default=100)
    parser.add_argument("--msaa", type=int, choices=(0, 2, 4), default=0)
    parser.add_argument("--aniso", type=int, choices=(0, 2, 4, 8, 16), default=0)


def options(args):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--seconds", type=float, default=20, help="seconds from window creation")
    parser.add_argument("--sync", nargs="+", default=[], metavar="MS:SCREEN",
                        help="Pause the event and capture schedule at each time until a screen name or 8-digit state appears")
    parser.add_argument("--capture", type=float, nargs="+", default=[], metavar="SECONDS")
    parser.add_argument("--pad", default="", help="start_ms:duration_ms:hex_mask,... Pad buttons plus "
                        "10000 forward, 20000 turn right, 40000 RT, 80000 LT, 100000 aim down, 200000 aim up")
    parser.add_argument("--events", default="", help="ms:key:vk:duration_ms,ms:click:vk:duration_ms,"
                        "ms:move:dx:dy,ms:cursor:x:y,ms:wheel:notches,ms:pad:state (decimal, 0 releases, 1280x720 pixels)")
    parser.add_argument("--renderer", default="d3d12", choices=("d3d11", "d3d12", "vulkan"))
    parser.add_argument("--guide", action="store_true", help="load the Guide with a loopback service only")
    parser.add_argument("--foreground", action="store_true",
                        help="visible normal host with real Windows mouse input and WET-only session metering")
    parser.add_argument("--steps", action="store_true",
                        help="private replay only, accept step1.json, step2.json etc. after the initial schedule")
    parser.add_argument("--level", type=int, default=0, help="foreground game volume in percent (0 to 30)")
    parser.add_argument("--stereo", action="store_true", help="use the game's stereo fold-down instead of auto")
    parser.add_argument("--profile", metavar="RUN", help="copy offline WET saves from an earlier private run")
    parser.add_argument("--settings", metavar="RUN", help="reuse WET PC controls, camera, motion, FPS display and film grain from a passed run")
    parser.add_argument("--fps-cap", type=int, choices=(0, 30, 60, 120), default=60)
    graphics_options(parser)
    parser.add_argument("--warm", action="store_true", help="copy the prepared release cache for this renderer")
    parser.add_argument("--route", choices=ROUTES, help="isolated new game at a story entry, also capture short interludes")
    parser.add_argument("--present-only", action="store_true", help="D3D12 replay screenshot without tracing all draws")
    parser.add_argument("--capture-window", action="store_true",
                        help="also read back the D3D12 replay swap buffer after presentation scaling and UI")
    parser.add_argument("--frame-times", action="store_true", help="log D3D12 replay stalls and synchronous pipeline work")
    parser.add_argument("--upload-stats", action="store_true", help="track D3D12 upload allocations in a private replay")
    parser.add_argument("--audio-recovery", type=int, metavar="SECONDS",
                        help="simulate output loss after the given mixer uptime in a muted private replay")
    parser.add_argument("--async-shaders", action="store_true", help="use asynchronous compilation while collecting")
    parser.add_argument("--textures", action="store_true", help="dump textures into this private run")
    a = parser.parse_args(args)
    if a.frame_times and (a.foreground or a.renderer != "d3d12"):
        parser.error("Frame timing requires a private D3D12 replay")
    if a.upload_stats and a.foreground:
        parser.error("Upload statistics require a private replay")
    if a.audio_recovery is not None and (a.foreground or a.level or not 1 <= a.audio_recovery < a.seconds):
        parser.error("Audio recovery requires a muted private replay and a positive delay shorter than the test")
    if a.output_height != 720 and (a.foreground or ":cursor:" in a.events):
        parser.error("Window cursor and foreground tests expect a 1280x720 client")
    if a.route and (a.profile or a.foreground):
        parser.error("A route needs a new private replay profile")
    if a.present_only and a.foreground:
        parser.error("Only the replay host supports present-only screenshots")
    if a.capture_window and (a.foreground or a.renderer != "d3d12"):
        parser.error("Window readback requires a private D3D12 replay")
    if a.steps and (a.foreground or a.pad):
        parser.error("Interactive steps require private window events only")
    if ":pad:" in a.events and (a.foreground or a.pad):
        parser.error("Timed pad state events require a private replay without --pad")
    if a.foreground and (a.pad or a.seconds > 180 or not 0 <= a.level <= 30):
        parser.error("Foreground checks require window events only, at most 180 seconds and 0 to 30 percent audio")
    if not a.foreground and (a.level or ":absolute:" in a.events):
        parser.error("Absolute Windows input and nonzero volume require --foreground")
    if a.sync and a.pad:
        parser.error("--sync needs the window event path, the replay pad uses its own clock")
    last = -1
    for mark in a.sync:
        if not re.fullmatch(r"[0-9]{1,9}:(?:[a-z_][a-z_0-9]*|[0-9A-F]{8})", mark):
            parser.error("Expected MS:screen_name or MS:00000000")
        ms = int(mark.split(":")[0])
        if not last < ms < a.seconds * 1000:
            parser.error("Sync points must increase and fall within the run")
        last = ms
    for name in (a.name, a.profile, a.settings):
        if name is not None and (not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) or Path(name).is_reserved()):
            parser.error("Use names with letters, digits, underscores or hyphens")
    if not math.isfinite(a.seconds) or a.seconds <= 0 or any(not 0 <= t < a.seconds for t in a.capture):
        parser.error("Capture times must fall inside the positive test duration")
    if a.capture != sorted(set(a.capture)):
        parser.error("Specify capture times in strictly increasing order")
    if a.route and "_" in a.route and a.capture and a.seconds > 33:
        # A prologue can finish on the first skip and switch to another loader.
        a.capture = sorted(set(a.capture) | {26.7, 32.4})
    try:
        input_events(a.events, a.seconds)
    except ValueError as exc:
        parser.error(str(exc))
    for token in a.pad.split(",") if a.pad else ():
        if not re.fullmatch(r"[0-9]{1,9}:[0-9]{1,9}:[0-3]?[0-9a-fA-F]{1,5}", token) or not int(token.split(":")[1]):
            parser.error("Invalid pad sequence, use start_ms:duration_ms:hex_mask,...")
    return a


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def copy_seed(source, relative, folder, hashes):
    path = source / relative
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Missing or redirected seed file: {path}")
    target = folder / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, target)
    hashes[relative.as_posix()] = digest(target)


def copy_profile(name, folder, hashes):
    source = TESTS / name
    if source.resolve() != source:
        raise ValueError("Redirected test run")
    previous = json.loads((source / "run.json").read_text(encoding="utf-8"))
    if Path(previous["cwd"]) != source or previous["options"]["name"] != name or "exit" not in previous:
        raise ValueError("Choose an earlier, completed WET test run")
    # Never copy Guide credentials, account state, caches or controller preferences.
    saves = source / "hdd/hdd/Content/E000000000000001/425307DB/00000001"
    paths = [f for f in saves.glob("*/*") if f.name == ".content" or f.suffix.lower() == ".dat"]
    paths.extend(f for f in (source / "hdd/profile.bin", source / "hdd/achievements.bin") if f.exists())
    if not paths:
        raise ValueError(f"No offline WET profile or saves in {name}")
    for path in paths:
        copy_seed(source, path.relative_to(source), folder, hashes)


def pc_settings(name):
    if not name:
        return ""
    source = TESTS / name
    report, settings = source / "run.json", source / "settings.toml"
    if report.resolve() != report or settings.resolve() != settings:
        raise ValueError("Redirected test settings")
    previous = json.loads(report.read_text(encoding="utf-8"))
    if (Path(previous["cwd"]) != source or previous["options"]["name"] != name or
            previous.get("status") != "passed" or previous.get("exit") != 0):
        raise ValueError("Choose a passed WET run for --settings")
    keys = {"key_" + key for key in ("pause", "moves", "ls", "rs", "lb", "rb", "jump", "slide", "sword",
                                     "interact", "wall_run", "shoot", "forward", "left", "backward", "right")}
    lines = []
    for key, value in tomllib.loads(settings.read_text(encoding="utf-8")).items():
        if key in keys:
            valid = type(value) is int and 1 <= value <= 257
        elif key == "mouse_sensitivity":
            valid = type(value) is int and 5 <= value <= 500
        elif key in ("chest_motion", "butt_motion"):
            valid = type(value) is int and 0 <= value <= 200
        elif key == "fov_percent":
            valid = type(value) is int and 75 <= value <= 150 and value % 5 == 0
        elif key == "reticle_percent":
            valid = type(value) is int and 50 <= value <= 200 and value % 5 == 0
        elif key == "aspect_ratio":
            valid = type(value) is int and 0 <= value <= 3
        elif key in ("mouse_invert_y", "show_fps", "film_grain", "interactable_ragdolls", "forever_ragdolls"):
            valid = type(value) is bool
        else:
            continue
        if not valid:
            raise ValueError(f"Invalid {key} in {settings}")
        lines.append(f"{key} = {json.dumps(value)}\n")
    if not lines:
        raise ValueError(f"No saved WET PC settings in {name}")
    return "".join(lines)


def stage(folder, args, report, build=BUILD, cache_root=None):
    host, guest = build / "WET.exe", build / "WET.dll"
    if guest.stat().st_mtime_ns <= host.stat().st_mtime_ns:
        raise RuntimeError("WET.dll must be newer than WET.exe. Rebuild WET_code.")
    if build != BUILD and (args.foreground or digest(REPLAY.with_suffix(".lib")) != digest(build / "compiler/WET.lib")):
        raise RuntimeError("The private replay host needs the same import library as the installed game.")
    # Compare each replay with the normal host from the same build preset.
    replay_host = REPLAY.parents[1] / "WET.exe"
    if not args.foreground and (not REPLAY.is_file() or REPLAY.stat().st_mtime_ns < replay_host.stat().st_mtime_ns):
        raise RuntimeError("Build the replay host with build.cmd --target WET_replay.")
    for parent in (TESTS, TESTS.parent):
        if (parent / "assets").exists():
            raise RuntimeError(f"Unexpected assets override under {parent}")
    report["release_sha256"] = {path.name: digest(path) for path in (host, guest)}
    main = host if args.foreground else REPLAY
    report["staged_host"] = str(main)
    hashes = report["sha256"] = {}
    for src in [main, *build.glob("*.dll")]:
        dst = folder / src.name
        # The SDK requires a fresh DLL beside this host. Preserve both originals.
        if src == guest:
            shutil.copyfile(src, dst)
        else:
            shutil.copy2(src, dst)
        hashes[src.name] = digest(dst)
    if hashes["WET.dll"] != report["release_sha256"]["WET.dll"]:
        raise RuntimeError("The staged guest differs from the release DLL.")
    if args.foreground and hashes[host.name] != report["release_sha256"][host.name]:
        raise RuntimeError("Staged host differs from release")
    if (b"WET_PAD\0" in (folder / "WET.exe").read_bytes()) == args.foreground or b"WET_PAD\0" in host.read_bytes():
        raise RuntimeError("Expected replay automation only in the isolated host.")
    if args.profile:
        copy_profile(args.profile, folder, hashes)
    if args.route:
        hashes["route/global.lu"] = digest(stage_route(ROOT / "assets/pc/lu0/global.lu", folder, args.route))
    if args.warm:
        # Shader preparation builds pipeline states only on D3D12.
        caches = {"d3d12": ("shaders.bin", "pipelines.bin"), "d3d11": ("shaders_dxbc.bin",),
                  "vulkan": ("shaders_spirv.bin",)}
        for filename in caches[args.renderer]:
            copy_seed(cache_root or build, Path("cache") / filename, folder, hashes)
    (folder / "settings.toml").write_text(f'''display_mode = "windowed"
width = {args.output_height * 16 // 9}
height = {args.output_height}
render_percent = {args.render_percent}
msaa = {args.msaa}
anisotropic_filtering = {args.aniso}
fps_cap = {args.fps_cap}
renderer = "{args.renderer}"
async_shaders = {str(args.async_shaders).lower()}
dump_textures = {str(args.textures).lower()}
texture_dump_format = 0
pause_on_focus_loss = false
master_volume = {args.level}
audio_output = {int(args.stereo)}
player1 = "keyboard"
player2 = "none"
player3 = "none"
player4 = "none"
''' + pc_settings(args.settings), encoding="ascii")


def environment(folder, args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("WET_", "REXLIVELESS_", "XEX_"))}
    env.update(WET_DIAGNOSTICS="1", WET_PAD=args.pad,
               WET_REXLIVELESS=str(int(args.guide)), REXLIVELESS_SERVER="http://127.0.0.1:1396",
               SDL_AUDIO_DRIVER="dummy", XEX_CAPTURE_DIR=str(folder / "captures"))
    if args.foreground:
        del env["SDL_AUDIO_DRIVER"], env["WET_PAD"]
    elif args.route or args.present_only:
        env["WET_PRESENT_ONLY"] = "1"
    if args.capture_window:
        env["WET_VIEW_CAPTURE"] = "1"
    if args.frame_times:
        env["WET_FRAME_TIMES"] = "1"
    if args.upload_stats:
        env["WET_UPLOAD_STATS"] = "1"
    if args.audio_recovery is not None:
        env["WET_AUDIO_RECOVERY"] = str(args.audio_recovery)
    return c.create_unicode_buffer("\0".join(f"{k}={v}" for k, v in sorted(env.items(), key=lambda x: x[0].upper())) + "\0")


def game_window(desktop, pid):
    found = []

    @c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def visit(hwnd, _):
        window = w.HWND(hwnd)
        owner = w.DWORD()
        user.GetWindowThreadProcessId(window, c.byref(owner))
        if owner.value == pid and user.IsWindowVisible(window):
            name = c.create_unicode_buffer(128)
            user.GetClassNameW(window, name, len(name))
            if name.value in ("WET", "#32770"):
                title = c.create_unicode_buffer(256)
                user.GetWindowTextW(window, title, len(title))
                found.append((name.value, window, title.value))
        return True

    # A new desktop can have no windows yet and return FALSE with ERROR_SUCCESS.
    c.set_last_error(0)
    if not user.EnumDesktopWindows(desktop, visit, 0) and c.get_last_error():
        raise c.WinError(c.get_last_error())
    for name, window, title in found:
        if name == "#32770":
            raise RuntimeError(f"Unexpected dialog: {title}")
    return found[0][1] if found else None


def next_step(folder, args, report, elapsed, events):
    steps = report.setdefault("steps", [])
    path = folder / f"step{len(steps) + 1}.json"
    if not path.is_file():
        return False
    if path.resolve() != path or path.stat().st_size > 65536:
        raise ValueError("Invalid step file")
    step = json.loads(path.read_text(encoding="utf-8"))
    if step == {"stop": True}:
        return True
    if not isinstance(step, dict) or not step or step.keys() - {"events", "capture"}:
        raise ValueError("Expected events and/or capture")
    spec = step.get("events", "")
    times = step.get("capture", [])
    if ":absolute:" in spec or times != sorted(set(times)) or any(not 0 <= t < args.seconds - elapsed for t in times):
        raise ValueError("Invalid private step")
    for ms, op, x, y in input_events(spec, args.seconds - elapsed):
        events.append((int(elapsed * 1000) + ms, op, x, y))
    args.capture.extend(elapsed + t for t in times)
    steps.append([elapsed, step])
    print(f"Accepted {path.name} at {elapsed:.3f} s", flush=True)
    return False


def run(folder, args, report):
    events = input_events(args.events, args.seconds)
    marks = deque((int(t) / 1000, name) for t, name in (m.split(":") for m in args.sync))
    offset = 0
    report["sync_waits"] = []
    waiting_since = None
    mouse = w.POINT(640, 360), 0
    desktop_name = "WET-" + uuid.uuid4().hex
    live = None
    if args.foreground:
        from wet_foreground import Foreground
        live = Foreground(report)
        desktop_name = desktop = None
    else:
        desktop = w.HANDLE(check(user.CreateDesktopW(desktop_name, None, None, 0, 0x1FF, None)))
    handle = window = None
    try:
        info = Startup(cb=c.sizeof(Startup), desktop=desktop_name)
        proc = Process()
        check(kernel.CreateProcessW(str(folder / "WET.exe"), None, None, None, False,
                                   subprocess.CREATE_NO_WINDOW | 0x400, environment(folder, args),
                                   str(folder), c.byref(info), c.byref(proc)))
        handle = w.HANDLE(proc.process)
        kernel.CloseHandle(w.HANDLE(proc.thread))
        report.update(pid=proc.pid, desktop=desktop_name)
        print(f"PID {proc.pid} on {desktop_name}", flush=True)
        start = time.monotonic()
        while True:
            wait = 50
            if live:
                live.sample(proc.pid)
            if events and window:
                wait = max(0, min(wait, math.ceil(events[0][0] - (time.monotonic() - ready) * 1000)))
            if kernel.WaitForSingleObject(handle, wait) != 258:
                raise RuntimeError("Game exited before the end of the test")
            current = game_window(desktop, proc.pid)
            if window is None:
                if time.monotonic() - start > 45:
                    raise TimeoutError("No WET window after 45 seconds")
                if not current:
                    continue
                window = current
                ready = time.monotonic()
                report.update(window_after=ready - start, capture_requests=[], input_requests=[])
            if not current or current.value != window.value:
                raise RuntimeError("WET window disappeared")
            elapsed = time.monotonic() - ready
            if live and time.monotonic() - start > args.seconds + 15:
                raise TimeoutError("Foreground run exceeded its time budget")
            # F3 coalesces requests. On cold routes a single capture may have
            # to wait for the first synchronous compilation of a scene.
            if (args.route or args.present_only) and waiting_since is not None:
                frames = list(folder.glob("captures/frame_*/present.bmp"))
                if len(frames) < len(report["capture_requests"]) or any(p.stat().st_size <= 54 for p in frames):
                    if elapsed - waiting_since > 150:
                        raise TimeoutError("Waiting for a rendered route frame")
                    time.sleep(.1)
                    continue
                report["sync_waits"].append(["capture", waiting_since, elapsed - waiting_since])
                ready += elapsed - waiting_since
                elapsed = waiting_since
                waiting_since = None
            if marks and elapsed >= marks[0][0]:
                at, name = marks[0]
                token = f'WET menu: OnEnterScreen("{name}")' if name.islower() else f"WET state: {name}"
                with (folder / "logs/wet.log").open("rb") as log:
                    log.seek(offset)
                    pos = log.read().find(token.encode("ascii"))
                if pos < 0:
                    if elapsed - at > 90:
                        raise TimeoutError(f"Missing {token}")
                    time.sleep(.05)
                    continue
                offset += pos + len(token)
                marks.popleft()
                report["sync_waits"].append([name, at, elapsed - at])
                ready += elapsed - at
                elapsed = at
            if elapsed >= args.seconds:
                if events or marks:
                    raise RuntimeError("Run ended before all input was posted")
                break
            if (args.steps and not events and not marks and len(report["capture_requests"]) == len(args.capture)
                    and next_step(folder, args, report, elapsed, events)):
                break
            while events and events[0][0] <= elapsed * 1000:
                ms, op, x, y = events.popleft()
                if live and op in ("move", "absolute"):
                    live.motion(window, op, x, y)
                else:
                    mouse = post_event(window, mouse, op, x, y)
                report["input_requests"].append([elapsed, ms, op, x, y])
            index = len(report["capture_requests"])
            if index < len(args.capture) and elapsed >= args.capture[index]:
                check(user.PostMessageW(window, 0x100, 0x72, 1))  # F3, process-local
                check(user.PostMessageW(window, 0x101, 0x72, 0xC0000001))
                report["capture_requests"].append(elapsed)
                waiting_since = elapsed
                print(f"F3 at {elapsed:.3f} s", flush=True)
    finally:
        try:
            if handle:
                if kernel.WaitForSingleObject(handle, 0) == 258:
                    owner = w.DWORD()
                    if window:
                        user.GetWindowThreadProcessId(window, c.byref(owner))
                    if owner.value == proc.pid:
                        user.PostMessageW(window, 0x10, 0, 0)  # WM_CLOSE
                    if kernel.WaitForSingleObject(handle, 15000 if owner.value else 2000) == 258:
                        # The process can exit while its window is being torn down.
                        if kernel.TerminateProcess(handle, 124):
                            report["forced"] = True
                            kernel.WaitForSingleObject(handle, 5000)
                        else:
                            error = c.get_last_error()
                            if kernel.WaitForSingleObject(handle, 2000) != 0:
                                raise c.WinError(error)
                code = w.DWORD()
                check(kernel.GetExitCodeProcess(handle, c.byref(code)))
                report["exit"] = code.value
        finally:
            if handle:
                kernel.CloseHandle(handle)
            if desktop:
                user.CloseDesktop(desktop)
            if live:
                live.close()


def main():
    # Match the host's client-pixel coordinates. A DPI-virtualized sender
    # otherwise scales posted clicks again on high-DPI Windows desktops.
    check(user.SetThreadDpiAwarenessContext(w.HANDLE(-4)))
    args = options(sys.argv[1:])
    folder = TESTS / args.name
    if folder.resolve().parent != TESTS:
        raise ValueError("Unexpected test directory")
    folder.mkdir(parents=True, exist_ok=False)
    print(folder, flush=True)
    report = dict(options=vars(args), cwd=str(folder), source=str(BUILD), status="failed")
    try:
        stage(folder, args, report)
        run(folder, args, report)
        if report["exit"] or report.get("forced"):
            raise RuntimeError("Game did not exit normally")
        log = (folder / "logs/wet.log").read_text(errors="replace")
        if "Exit (0)" not in log or re.search(r"present failed|guest trap at|exception [0-9A-F]{8} at|shader compile failed", log, re.I):
            raise RuntimeError("Missing clean shutdown or runtime failure in wet.log")
        frames = list(folder.glob("captures/frame_*/present.bmp"))
        if len(frames) != len(args.capture) or any(path.stat().st_size <= 54 for path in frames):
            raise RuntimeError("Missing guest frame capture")
        if args.capture_window:
            windows = [frame.with_name("window.bmp") for frame in frames]
            if not all(path.is_file() and path.stat().st_size > 54 for path in windows):
                raise RuntimeError("Missing window capture")
            report["window_captures"] = [str(path) for path in windows]
        report["status"] = "passed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        report["logs"] = [str(path) for path in folder.glob("logs/*.log")]
        report["captures"] = [str(path) for path in folder.glob("captures/frame_*/present.bmp")]
        (folder / "run.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f'{report["status"]}, exit {report.get("exit")}, see {folder / "run.json"}')


if __name__ == "__main__":
    main()
